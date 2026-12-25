#!/usr/bin/env python3
"""Start, show, attach to and stop an unattended agent run held in tmux.

    python3 scripts/unattended-run.py start [--ships N] [--no-heartbeat]   take the launch lock, run the preflight,
                                                 start (or resume) the run, and its heartbeat unless --no-heartbeat;
                                                 --ships N ends the run once it has shipped N sections
    python3 scripts/unattended-run.py status     whether the run is live, its session, start, guard, health and stall
    python3 scripts/unattended-run.py attach [--watch]   attach to the run's tmux session (--watch: read-only, no
                                                         typing into the run and no scrolling its history)
    python3 scripts/unattended-run.py stop       end the guard, the tmux sessions and the whole process group
    python3 scripts/unattended-run.py heartbeat [--once]   nudge an idle run; record a dead one as ended (start runs it)
    python3 scripts/unattended-run.py shortcut [--agent A] [--dir D] [--remove]   a desktop entry that starts the run

The run lives in the detached tmux session `<name>-run` (the profile's `name`), so it outlives the terminal that
started it. `build/unattended-run.json` (the run marker) names the run: its agent session, its tmux sessions and its
process group. A run never restarts itself (owner decision 2026-11-12): only the operator's `start` starts one, and
`stop`, a crash or a reboot ends it. The heartbeat nudges a live run and records a dead one as ended, stopping all it
started. An operator's `start` that finds a marker left without a heartbeat continues that agent session.
The heartbeat also counts the sections the run ships (rows turned `[x]`, commit by commit), writes
`build/unattended-health.json` every tick, ends a bounded run at its limit, and writes
`build/unattended-needs-operator.md` when nothing has shipped for `stall_hours`.
`status` and `stop` follow the marker, so a profile changed during a run cannot strand it. Linux and WSL only (tmux).
Standard library only.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import locale
import os
from pathlib import Path
import re
import select
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import uuid

HERE = Path(__file__).resolve().parent
# Loading the kit's own modules must not write __pycache__ into the project: that dirties the tree the preflight
# checks, and a launch would refuse itself.
sys.dont_write_bytecode = True
MARKER = "build/unattended-run.json"
# `session` is the run's tag (CONCLAVE_UNATTENDED_TAG, the claim's session, and Claude Code's own --session-id);
# `agent_session` is the agent's own session id: the tag for Claude Code, and for Codex and Antigravity, which choose
# their own, the id the run's guard records (None until then).
# `start_commit` and `run_started` are the run's baseline (HEAD and the time of its fresh start, both kept by a resume,
# where `started` is the resume's own time and `started_commit` the HEAD it found) and `ship_limit` its bound (`start --ships N`, None when unbounded).
MARKER_KEYS = ("session", "agent_session", "tmux_session", "heartbeat_session", "agent", "model",
               "writer", "writer_model", "pgid", "started", "resumed", "start_commit", "run_started",
               "ship_limit", "tmux_socket", "started_commit")
# Keys a marker written before them lacks, read as unknown: the agent session before D02 T02 §6, the baseline and the
# bound before D02 T02 §8 (such a run is unbounded, and the heartbeat's first look is its baseline), the model before
# D00 T06 §2, and writer/writer_model before D00 T06 §8.
# `started_commit` before 2026-12-23. The socket before 2026-11-30 (None: the operator's default tmux server, where the kit then ran its runs).
LEGACY_KEYS = ("agent_session", "model", "writer", "writer_model", "start_commit", "run_started", "ship_limit",
               "tmux_socket", "started_commit")
GUARD = "build/claude-campaign-guard.json"
HEALTH = "build/unattended-health.json"  # written by the heartbeat on every tick
# What unattended-shortcut.ps1 last wrote (D02 T02 §12): its arguments, for -Refresh, and each link's command, which
# `status` compares with the current one, so a link a kit update left behind is named.
SHORTCUTS = "build/unattended-shortcuts.json"
REFRESH = "pwsh scripts/unattended-shortcut.ps1 -Refresh"
SHORTCUT_WRITE = ("pwsh scripts/unattended-shortcut.ps1 -Distro <distro> -Icon <the project's icon> "
                  "-ShortcutDir '<folder>', once for each folder the links are in,")
NEEDS_OPERATOR = "build/unattended-needs-operator.md"  # the stall notice: nothing has shipped for stall_hours
HEARTBEAT_STATE = "build/unattended-heartbeat.json"
ENDED = "build/claude-campaign-ended.json"  # written by campaign_guard.py end: how the last run ended
FINISHED = 10  # the heartbeat's exit status when the run is over: stopped, ended by its agent, or dead
# What one attempt to end a run came to: over; not yet (kept for the next tick); or the marker now names the run the
# operator started or resumed since, which the heartbeat goes on supervising.
OVER, RETRY, REPLACED = "over", "retry", "replaced"
FALLBACK_TICK_SECONDS = 300  # the template's tick, used while the profile cannot be read mid-run
NUDGE_PROMPT = ("The unattended run looks idle. Continue with process-plan: pick up the open section in the run file "
                "and keep going. Never ask the operator a question.")
HISTORY_LIMIT = 50000
# An attached client that can type holds off the heartbeat's nudge only while its operator has typed (or scrolled)
# within this long: a window left open on a desk is not an operator at work, and a stalled run behind it still gets
# nudged.
ATTENDED_SECONDS = 15 * 60
INSIDE = "CONCLAVE_UNATTENDED_RUN"  # set inside the run, so a run cannot stop itself
AUTOMATION = "CONCLAVE_AUTOMATION"  # set by the automations kit for a scheduled task: no run starts under it
HAVE_ENV = "CONCLAVE_HAVE"
ROOT_ENV = "CONCLAVE_UNATTENDED_ROOT"
REMOTE = "CONCLAVE_UNATTENDED_REMOTE"  # set on a command another machine sent: it runs here, never sent on again
LOCAL_SETTINGS = ".conclave/local.toml"
UNATTENDED_STRIPPED_NEEDS = frozenset({"attended", "production"})


def _resolved_root(root: Path) -> str:
    return str(root.resolve())


def sanitize_conclave_have(raw: str | None) -> str:
    """Strip attended and production capabilities from a comma-separated CONCLAVE_HAVE value while preserving all others."""
    if not raw:
        return ""
    kept = [
        token.strip()
        for token in raw.split(",")
        if token.strip() and token.strip().lower() not in UNATTENDED_STRIPPED_NEEDS
    ]
    return ",".join(kept)


def _tmux_global_env(var: str) -> str | None:
    """Read `var` from the tmux server's global environment when a server is running, else None.
    Raises `RunError` if tmux fails unexpectedly (for example on timeout) rather than silently dropping capabilities."""
    if os.name == "nt":
        return None
    shown = tmux("show-environment", "-g", var)
    if shown.returncode != 0:
        detail = (shown.stderr or shown.stdout or "").lower()
        if shown.returncode == 1 and any(
            msg in detail for msg in ("no server running", "can't find", "unknown variable", "no such file", "error connecting")
        ):
            return None
        raise RunError(f"could not read tmux global {var}: {(shown.stderr or shown.stdout).strip()[-200:] or f'exit {shown.returncode}'}")
    line = shown.stdout.strip()
    if not line or line.startswith("-") or "=" not in line:
        return None
    return line.partition("=")[2]


def effective_conclave_have(env: dict[str, str] | None = None) -> str:
    """Compute the sanitized CONCLAVE_HAVE for an unattended child: shell value wins when present (including ''),
    otherwise fall back to sanitizing the tmux server's global CONCLAVE_HAVE so valid server capabilities survive."""
    source = os.environ if env is None else env
    if HAVE_ENV in source:
        return sanitize_conclave_have(source[HAVE_ENV])
    return sanitize_conclave_have(_tmux_global_env(HAVE_ENV))
# Every process of a run carries this in its environment (inherited even by one that starts its own session, such as
# a reviewer the dispatcher detaches), so a stop or a resume finds and ends the whole run, not only its group.
TAG = "CONCLAVE_UNATTENDED_TAG"
WRITER_MODEL_ENV = "CONCLAVE_WRITER_MODEL"
# The preflight's own checks (git, the guard self-test, Codex trust), on top of the profile's checks' own timeouts.
PREFLIGHT_SLACK_SECONDS = 900
STOP_GRACE_SECONDS = 10
# How long a process or group sent SIGKILL is waited for: a process dies only once it leaves uninterruptible I/O, and
# a killed group leader stays in its group until tmux reaps it. (The resume refused on 2026-11-12 was the second: the
# group was not waited for at all; see end_run_processes.)
KILL_WAIT_SECONDS = 30
# How long `stop` tries to record the run's end (state, health, notice) itself before handing it to the heartbeat.
STOP_RECORD_SECONDS = 10
# How long `stop` waits for the launch lock: the heartbeat holds it for a moment to write each tick's records, and a
# stop that met that write was refused (CI red on 2026-11-14 and 2026-11-16, test_an_ordinary_start_runs_one_heartbeat
# _and_stop_removes_it). A launch that holds it longer still refuses the stop.
STOP_LOCK_WAIT_SECONDS = 5
# The run `stop` ended, kept in the heartbeat's tmux session environment (memory, no disk): the heartbeat records
# that end when `stop` could not, and keeps trying until the disk takes it.
STOPPED = "CONCLAVE_UNATTENDED_STOPPED"
STOPPED_WRITER = "CONCLAVE_UNATTENDED_STOPPED_WRITER"
STOPPED_MODEL = "CONCLAVE_UNATTENDED_STOPPED_MODEL"
STOP_REASON = "stopped by the operator"
# How long a started or resumed agent must stay up to count as started.
STARTUP_SECONDS = float(os.environ.get("CONCLAVE_STARTUP_GRACE") or 10)
CLAUDE_DISALLOWED = "AskUserQuestion,EnterPlanMode,ExitPlanMode"
RESUME_PROMPT = ("Resume the unattended run where it stopped: run process-plan, pick up the open section in the run "
                 "file, and keep going. Never ask the operator a question.")


class RunError(RuntimeError):
    """A launcher step that cannot go ahead, said in one line."""


class UsageError(RunError):
    """A start the operator asked for in a form that cannot be run (exit 2), said with what to do instead."""


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lib = _load("unattended_lib", HERE / "lib" / "unattended.py")


def tmux(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    try:
        done = lib.ask_tmux(*args)
    except (OSError, subprocess.SubprocessError) as exc:
        if check:
            raise RunError(f"tmux {args[0]} could not run: {exc}") from None
        return subprocess.CompletedProcess(lib.tmux_command(*args), -1, stdout="", stderr=str(exc))
    if check and done.returncode != 0:
        raise RunError(f"tmux {args[0]} failed: {(done.stderr or done.stdout).strip()[-300:]}")
    return done


def names(profile: dict) -> tuple[str, str]:
    """The run's tmux session and the heartbeat's (D02 T02 §7), from the profile."""
    return f"{profile['name']}-run", f"{profile['name']}-heartbeat"


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_marker(root: Path) -> tuple[dict | None, str | None]:
    """(marker, problem): the run marker checked against its schema; no marker is (None, None), and one that cannot
    be read or does not hold the schema is (None, why)."""
    path = root / MARKER
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        return None, f"{MARKER} cannot be read ({exc})"
    if isinstance(data, dict) and set(MARKER_KEYS) - set(LEGACY_KEYS) <= set(data) <= set(MARKER_KEYS):
        has_writer = "writer" in data
        has_writer_model = "writer_model" in data
        if has_writer != has_writer_model:
            return None, f"{MARKER} must hold both writer and writer_model or neither"
        if has_writer:
            if not (isinstance(data["writer"], str) and data["writer"] and not any(c.isspace() for c in data["writer"])):
                return None, f"{MARKER} holds a writer that is not a writer name"
            if not (isinstance(data["writer_model"], str) and data["writer_model"]
                    and not any(c.isspace() for c in data["writer_model"])):
                return None, f"{MARKER} holds a writer_model that is not a model id"
            if data["writer"] != data.get("agent"):
                return None, f"{MARKER} writer {data['writer']!r} disagrees with agent {data.get('agent')!r}"
            if data["writer_model"] != data.get("model"):
                return None, f"{MARKER} writer_model {data['writer_model']!r} disagrees with model {data.get('model')!r}"
        if "agent_session" not in data:
            # Before D02 T02 §6 the tag was Claude Code's session and the only agent was Claude.
            data = {**data, "agent_session": data.get("session") if data.get("agent") == "claude" else None}
        data = {**{key: None for key in LEGACY_KEYS}, **data}
        if not has_writer:
            data["writer"] = data["agent"]
            data["writer_model"] = data["model"]
    if not isinstance(data, dict) or set(data) != set(MARKER_KEYS):
        return None, f"{MARKER} does not hold {', '.join(MARKER_KEYS)}"
    if data["start_commit"] is not None and not (isinstance(data["start_commit"], str)
                                                 and re.fullmatch(r"[0-9a-f]{40}", data["start_commit"])):
        return None, f"{MARKER} holds a start commit that is not a commit id"
    if data["run_started"] is not None and not isinstance(data["run_started"], str):
        return None, f"{MARKER} holds a run start that is not a time"
    limit = data["ship_limit"]
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0):
        return None, f"{MARKER} holds a ship limit that is not a whole number above 0"
    if not all(isinstance(data[k], str) and data[k] for k in ("session", "tmux_session", "heartbeat_session")):
        return None, f"{MARKER} names no session"
    if not isinstance(data["pgid"], int) or isinstance(data["pgid"], bool) or data["pgid"] <= 1:
        return None, f"{MARKER} holds no process group"
    if data["agent_session"] is not None and not (isinstance(data["agent_session"], str) and data["agent_session"]):
        return None, f"{MARKER} holds an agent session that is not a session id"
    if data["model"] is not None and not (isinstance(data["model"], str) and data["model"] and not any(c.isspace() for c in data["model"])):
        return None, f"{MARKER} holds a model that is not a model id"
    return data, None


def owned_guard(root: Path, marker: dict | None) -> dict | None:
    """The guard when it is this run's: it carries the run's tag, or names the run's agent session."""
    guard = read_json(root / GUARD)
    if not guard or not marker:
        return None
    if guard.get("launch_tag") == marker["session"]:
        return guard
    if marker.get("agent_session") and str(guard.get("session_id")) == marker["agent_session"]:
        return guard
    return None


def agent_command(root: Path, profile: dict, tag: str, resume_id: str | None) -> list[str]:
    """The agent's command line, built from the profile and the flags each installed CLI's own help confirms
    (kits/unattended/README.md). A fresh start gets the seed prompt; a resume (`resume_id`, the agent's own session)
    gets a short resume prompt."""
    agent, model, effort, skip = profile["agent"], profile["model"], profile["effort"], profile["skip_permissions"]
    prompt = RESUME_PROMPT if resume_id else (root / profile["prompt_file"]).read_text(encoding="utf-8")
    if agent == "claude":
        if not isinstance(effort, str) or not effort.strip():
            raise RunError("agent 'claude' requires a non-empty effort")
        # --disallowedTools takes a list, which would swallow the prompt: the options end with `--`.
        argv = ["claude", "--model", model, "--effort", effort]
        argv += ["--resume", resume_id] if resume_id else ["--session-id", tag]
        argv += ["--disallowedTools", CLAUDE_DISALLOWED]
        if skip:
            argv.append("--dangerously-skip-permissions")
        return argv + ["--", prompt]
    if agent == "codex":
        if not isinstance(effort, str) or not effort.strip():
            raise RunError("agent 'codex' requires a non-empty effort")
        # Codex has no --effort: -c overrides config.toml's model_reasoning_effort (a TOML string). It chooses its own
        # session id, so a fresh start names none; `codex resume [SESSION_ID] [PROMPT]` continues one.
        options = ["-m", model, "-c", f'model_reasoning_effort="{effort}"']
        if skip:
            options.append("--dangerously-bypass-approvals-and-sandbox")
        if resume_id:
            return ["codex", "resume", *options, "--", resume_id, prompt]
        return ["codex", *options, "--", prompt]
    if agent == "agy":
        # Antigravity's flags take `--name=value`; --prompt-interactive runs the prompt and keeps the session open.
        # Checked on agy 1.5.20: plain models carry their effort in the model name (`-<effort>`) and reject --effort,
        # and Orchestrator models manage effort internally (effort must be null). Never pass --effort to agy.
        if lib.is_agy_orchestrator(model):
            if effort is not None:
                raise RunError(f"model {model!r} manages its own effort and rejects --effort")
        elif not isinstance(effort, str) or not effort.strip():
            raise RunError(f"model {model!r} on 'agy' requires a non-empty effort")
        argv = ["agy", f"--model={model}"]
        if resume_id:
            argv.append(f"--conversation={resume_id}")
        if skip:
            argv.append("--dangerously-skip-permissions")
        return argv + [f"--prompt-interactive={prompt}"]
    raise RunError(f"agent {agent!r} has no launch command")


def run_preflight(root: Path, resume_session: str | None, profile: dict, out) -> int:
    """Run the preflight in its own process group, given as long as its profile checks may take plus its own checks,
    and end the whole group when it overruns or the launcher is interrupted. Each of its lines is printed as it comes:
    a profile check may be a build of minutes, and a window that shows nothing until then reads as a start that hung."""
    # The preflight checks the run on the agent chosen (its CLI, version and Stop hook), not the profile's default.
    args = [sys.executable, str(HERE / "unattended-preflight.py"), "--root", str(root), "--agent", profile["agent"]]
    if resume_session:
        args += ["--resume-session", resume_session]
    limit = PREFLIGHT_SLACK_SECONDS + sum(check["timeout_seconds"] for check in profile["preflight"])
    # Its profile checks run in sessions of their own, outside its group: the tag reaches them all.
    tag = f"preflight-{uuid.uuid4()}"
    hung = []  # the launcher's window closed: the checks run in sessions its hangup does not reach, so they are ended here
    previous = signal.getsignal(signal.SIGHUP) if hasattr(signal, "SIGHUP") else None
    if previous == signal.SIG_DFL:
        signal.signal(signal.SIGHUP, lambda *_: hung.append(True))
    sanitized_have = effective_conclave_have()
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True,
                            env={**os.environ, INSIDE: "1", TAG: tag, HAVE_ENV: sanitized_have},
                            creationflags=lib.windowless())
    deadline = time.monotonic() + limit
    spoken = locale.getpreferredencoding(False)  # the preflight's own output encoding
    pending, overran, spoke = b"", False, []

    def say(line: str) -> None:
        spoke.append(line)
        print(line, file=out, flush=True)

    try:
        with proc.stdout as pipe:
            while True:
                left = deadline - time.monotonic()  # read each time: a pipe that always has more holds no one past it
                if left <= 0:
                    overran = True
                    break
                if hung:
                    raise SystemExit(129)
                if not select.select([pipe], [], [], min(left, 0.5))[0]:
                    continue
                chunk = os.read(pipe.fileno(), 65536)
                if not chunk:
                    break
                *lines, pending = (pending + chunk).split(b"\n")
                for line in lines:
                    say(line.decode(spoken, "replace").rstrip())
            if pending:
                say(pending.decode(spoken, "replace").rstrip())
        if not overran:
            try:
                proc.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                overran = True
    except BaseException:
        _end_preflight(proc, tag)
        raise
    finally:
        if previous == signal.SIG_DFL and hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, previous)
    if overran or hung:
        _end_preflight(proc, tag)
    if hung:  # it arrived as the preflight ended: the operator who closed the window starts nothing
        raise SystemExit(129)
    if overran:
        say(f"FAIL preflight: ran past {limit}s; it and its checks were ended")
    code = 1 if overran else proc.returncode
    if code:
        keep_start_failure(root, "; ".join([line for line in spoke if line.startswith("FAIL")] or spoke[-1:]
                                           or ["the preflight failed without a word"]))
    return code


def _end_preflight(proc: subprocess.Popen, tag: str) -> None:
    proc.kill()
    proc.wait()  # reaped first: its group counts as alive until then, and the end below would wait for it
    end_run_processes(tag, proc.pid, grace=0)


def _alive(name: str) -> bool | None:
    return lib.tmux_session_exists(name)


def _parse_created_ref(stdout: str) -> tuple[str, str] | None:
    for line in stdout.splitlines():
        parts = line.strip().split("\t")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].startswith("$") and parts[1][1:].isdigit():
            return parts[0], parts[1]
    return None


def _tmux_session_id(name: str) -> tuple[str, tuple[str, str] | None, str | None]:
    """Resolve a tmux session name to its server-scoped `(server_pid, $N)` identity.
    Returns ('absent', None, None), ('present', (server_pid, sid), None), or ('error', None, reason)."""
    listed = tmux("list-sessions", "-F", "#{pid}\t#{session_name}\t#{session_id}")
    if listed.returncode < 0:
        err = (listed.stderr or listed.stdout or "").strip()
        return "error", None, err or f"tmux list-sessions could not run (exit {listed.returncode})"
    if listed.returncode != 0:
        err = (listed.stderr or listed.stdout or "").strip()
        low = err.lower()
        if ("permission denied" not in low and "operation not permitted" not in low
                and ("no server running" in low or "no sessions" in low or "no such file or directory" in low)):
            return "absent", None, None
        return "error", None, err or f"tmux list-sessions exited {listed.returncode}"
    for raw in listed.stdout.splitlines():
        parts = raw.split("\t")
        if len(parts) < 3:
            continue
        server_pid, sid = parts[0].strip(), parts[-1].strip()
        sess_name = "\t".join(parts[1:-1])
        if sess_name == name and server_pid.isdigit() and sid.startswith("$") and sid[1:].isdigit():
            return "present", (server_pid, sid), None
    return "absent", None, None


def _says_session_gone(err: str) -> bool:
    """Whether tmux says that the session or its whole server ended, in the words of any of its commands:
    `show-environment` says "no such session" where `kill-session` says "can't find session"."""
    low = err.lower()
    return ("permission denied" not in low and "operation not permitted" not in low
            and any(gone in low for gone in ("can't find session", "no such session", "no server running", "no such file or directory")))


def _inspect_session(name: str) -> tuple[str, tuple[str, str] | None, str | None]:
    """Inspect a tmux session by name and read its CONCLAVE_UNATTENDED_ROOT using its immutable session_id.
    Returns ('absent', None, None), ('present', (server_pid, sid), recorded_root_or_none), or ('error', ref, reason)."""
    state, ref, reason = _tmux_session_id(name)
    if state != "present" or not ref:
        return state, ref, reason
    _server_pid, sid = ref
    shown = tmux("show-environment", "-t", sid, ROOT_ENV)
    if shown.returncode < 0:
        err = (shown.stderr or shown.stdout or "").strip()
        return "error", ref, err or f"tmux show-environment could not run (exit {shown.returncode})"
    if shown.returncode == 0:
        line = shown.stdout.rstrip("\r\n")
        prefix = f"{ROOT_ENV}="
        if line.startswith(prefix):
            val = line[len(prefix):]
            return "present", ref, (val or None)
        if line == f"-{ROOT_ENV}":
            return "present", ref, None
        return "error", ref, f"unexpected show-environment output: {line!r}"
    err = (shown.stderr or shown.stdout or "").strip()
    if "unknown variable" in err.lower():
        return "present", ref, None
    if _says_session_gone(err):
        return "absent", None, None
    return "error", ref, err or f"tmux show-environment exited {shown.returncode}"


def _tmux_guarded_kill(ref: tuple[str, str], name: str, out) -> bool:
    """Kill tmux session `sid` only if the tmux server PID still matches `server_pid`.
    Returns True if killed or already gone (including server restart); False if kill failed while session may survive."""
    server_pid, sid = ref
    res = tmux("if-shell", "-F", f"#{{==:#{{pid}},{server_pid}}}",
               f"kill-session -t {sid}", "display-message -p __SERVER_MISMATCH__")
    if res.returncode < 0:
        err = (res.stderr or res.stdout or "").strip()
        print(f"stop: failed to kill tmux session {name} ({sid}): {err or f'exit {res.returncode}'}", file=out)
        return False
    if res.returncode == 0:
        return True
    err = (res.stderr or res.stdout or "").strip()
    if _says_session_gone(err):
        return True
    print(f"stop: failed to kill tmux session {name} ({sid}): {err or f'exit {res.returncode}'}", file=out)
    return False


def _tmux_guarded_setenv(ref: tuple[str, str], var: str, value: str) -> bool:
    """Set `var=value` on tmux session `sid` only if the tmux server PID still matches `server_pid`."""
    server_pid, sid = ref
    res = tmux("if-shell", "-F", f"#{{==:#{{pid}},{server_pid}}}",
               f"set-environment -t {sid} {var} {shlex.quote(value)}", "display-message -p __SERVER_MISMATCH__")
    return res.returncode == 0 and "__SERVER_MISMATCH__" not in res.stdout


def _publish_stopped_env(ref: tuple[str, str], stopped: str, writer: str | None = None,
                         model: str | None = None) -> str | None:
    """Publish stop metadata first and STOPPED last on `ref`. Returns None on success, or the failed var name."""
    writes: list[tuple[str, str]] = []
    if writer:
        writes.append((STOPPED_WRITER, writer))
    if model:
        writes.append((STOPPED_MODEL, model))
    writes.append((STOPPED, stopped))
    for var, val in writes:
        if not _tmux_guarded_setenv(ref, var, val):
            return var
    return None


def _pane_pids(session_id: str) -> list[int]:
    listed = tmux("list-panes", "-s", "-t", session_id, "-F", "#{pane_pid}")
    if listed.returncode != 0:
        return []
    pids = []
    for line in listed.stdout.splitlines():
        tok = line.strip()
        if tok.isdigit():
            pids.append(int(tok))
    return pids


def _legacy_run_session_owned(session_id: str, marker: dict) -> bool:
    """Independent evidence tying an untagged pre-upgrade run session to `marker` via its unique process tag."""
    session = marker.get("session")
    if not session:
        return False
    needle = f"{TAG}={session}".encode()
    for pid in _pane_pids(session_id):
        try:
            env = Path(f"/proc/{pid}/environ").read_bytes()
        except OSError:
            continue
        if needle in env.split(b"\0"):
            return True
    return False


def _legacy_heartbeat_owned(session_id: str, expected_root: str) -> bool:
    """Independent evidence tying an untagged pre-upgrade heartbeat session to `expected_root`."""
    for pid in _pane_pids(session_id):
        try:
            argv = [a.decode("utf-8", errors="replace")
                    for a in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if a]
        except OSError:
            continue
        if not any(Path(arg).name == "unattended-run.py" for arg in argv):
            continue
        for idx, arg in enumerate(argv):
            if arg == "--root" and idx + 1 < len(argv):
                try:
                    if str(Path(argv[idx + 1]).resolve()) == expected_root:
                        return True
                except OSError:
                    if argv[idx + 1] == expected_root:
                        return True
    return False


def _check_session_ownership(name: str, root: Path, *, marker: dict | None,
                             role: str) -> tuple[str, tuple[str, str] | None, str | None]:
    """Verify whether tmux session `name` belongs to `root` before mutating or killing it.
    Returns ('absent', None, None), ('owned', (server_pid, sid), None), or ('refused', ref, reason)."""
    expected = _resolved_root(root)
    state, ref, detail = _inspect_session(name)
    if state == "absent":
        return "absent", None, None
    if state == "error":
        return "refused", ref, f"could not verify checkout ownership of tmux session {name} ({detail})"
    recorded = detail
    if recorded == expected:
        return "owned", ref, None
    if recorded is not None:
        return "refused", ref, f"tmux session {name} belongs to another checkout ({recorded}), not {expected}"
    if marker is not None and ref is not None:
        _server_pid, sid = ref
        if role == "run" and _legacy_run_session_owned(sid, marker):
            return "owned", ref, None
        if role == "heartbeat" and _legacy_heartbeat_owned(sid, expected):
            return "owned", ref, None
    return "refused", ref, f"tmux session {name} has no {ROOT_ENV} tag matching {expected}"


def run_alive(marker: dict, name: str | None = None) -> bool | None:
    """Whether the marked run's tmux session `name` (its run session by default) is live, asked only of the server
    the run was started on. A run on another server (one an older kit started on the default server, or a start
    under another TMUX_TMPDIR) is an unknown here, never an absence: tmux's word from the wrong server must not end
    it."""
    if marker.get("tmux_socket") != lib.tmux_socket_path():
        return None
    return _alive(name or marker["tmux_session"])


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _same_uid(pid_str: str) -> bool:
    """True when `/proc/<pid_str>` is owned by the current user (or on platforms without `os.getuid`)."""
    uid_fn = getattr(os, "getuid", None)
    if uid_fn is None:
        return True
    try:
        return os.stat(f"/proc/{pid_str}").st_uid == uid_fn()
    except OSError:
        return False


def _pid_pgid(pid: int) -> int | None:
    """Process group ID of `pid` via `os.getpgid`, or None when unavailable or gone."""
    getpgid = getattr(os, "getpgid", None)
    if getpgid is None:
        return None
    try:
        return getpgid(pid)
    except OSError:
        return None


def _pid_owned(pid: int, session: str) -> bool:
    """True when `pid` is owned by the current user and its `/proc/<pid>/environ` carries `TAG=<session>`."""
    pid_str = str(pid)
    if not _same_uid(pid_str):
        return False
    needle = f"{TAG}={session}".encode()
    try:
        return needle in Path(f"/proc/{pid_str}/environ").read_bytes().split(b"\0")
    except OSError:
        return False


def _tagged_status(session: str) -> tuple[list[int], str | None]:
    """Processes of this user carrying `TAG=<session>`, plus an error string if `/proc` cannot be listed."""
    needle = f"{TAG}={session}".encode()
    found = []
    try:
        entries = os.listdir("/proc")
    except OSError as exc:
        return found, f"/proc cannot be listed ({exc})"
    for entry in entries:
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        if not _same_uid(entry):
            continue
        try:
            with open(f"/proc/{entry}/environ", "rb") as handle:
                if needle in handle.read().split(b"\0"):
                    found.append(int(entry))
        except OSError:
            continue  # it ended while being read, or is not readable
    return found, None


def tagged(session: str) -> list[int]:
    """The processes of this user whose environment carries this run's tag, read from /proc (empty where /proc cannot say)."""
    return _tagged_status(session)[0]


def _boot_time() -> float | None:
    """When this system booted, in seconds since the epoch, read from /proc/stat; None where unavailable."""
    try:
        return next(float(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                    if line.startswith("btime "))
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def _pgid_cleanup_status(marker: dict) -> tuple[int | None, str | None]:
    """Verify whether `marker`'s process group still belongs to this run.

    Returns `(pgid, None)` when proven owned by this run and user, `(None, None)` when proven stale/recycled/invalid or
    absent with no tagged same-UID member, and `(None, reason)` when `/proc` cannot be listed to verify ownership.
    """
    boot = _boot_time()
    started = _epoch(marker.get("started"))
    if boot is not None and started is not None and started < boot:
        return None, None
    pgid = marker.get("pgid")
    session = marker.get("session")
    if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 0:
        return None, None
    if not isinstance(session, str) or not session:
        return None, None
    getpgrp = getattr(os, "getpgrp", None)
    if getpgrp is not None and pgid == getpgrp():
        return None, None
    needle = f"{TAG}={session}".encode()
    try:
        env = Path(f"/proc/{pgid}/environ").read_bytes()
    except OSError:
        # Leader exited or its environ is unreadable (e.g. non-dumpable/foreign recycled leader): fail closed unless a
        # live, readable, same-UID member of `pgid` proves ownership with this run's tag.
        try:
            entries = os.listdir("/proc")
        except OSError as exc:
            return None, f"/proc cannot be listed ({exc})"
        for entry in entries:
            if not entry.isdigit() or int(entry) == os.getpid():
                continue
            if _pid_pgid(int(entry)) != pgid:
                continue
            if not _same_uid(entry):
                continue
            try:
                member_env = Path(f"/proc/{entry}/environ").read_bytes()
            except OSError:
                continue
            if needle in member_env.split(b"\0"):
                return pgid, None
        return None, None
    if needle in env.split(b"\0") and _same_uid(str(pgid)):
        return pgid, None
    return None, None


def _pgid_for_cleanup(marker: dict) -> int | None:
    """The marker's process group when proven to belong to this run and user, or None otherwise."""
    return _pgid_cleanup_status(marker)[0]


def _started_at(pid: str) -> float | None:
    """When process `pid` started, in seconds since the epoch, read from /proc; None where /proc cannot say."""
    try:
        ticks = int(Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace").rpartition(")")[2]
                    .split()[19])
    except (OSError, ValueError, IndexError):
        return None
    boot = _boot_time()
    return (boot + ticks / os.sysconf("SC_CLK_TCK")) if boot is not None else None


def processes_gone(session: str, pgid: int | None, started: str) -> bool:
    """True only when /proc proves the run over: its process group is gone and no process of this user carries its
    tag. A process of this user whose environment cannot be read (one that is not dumpable, such as `op` or
    ssh-agent) could carry the tag only if it started after the run did; such a process, or a /proc that cannot be
    listed, leaves the answer False, so the run is never ended on a guess."""
    if pgid and _group_alive(pgid):
        return False
    try:
        since = datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() - 1
        entries = os.listdir("/proc")
    except (OSError, ValueError, TypeError):
        return False
    needle = f"{TAG}={session}".encode()
    for entry in entries:
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            if os.stat(f"/proc/{entry}").st_uid != os.getuid():
                continue  # another user's process cannot carry this run's tag
            with open(f"/proc/{entry}/environ", "rb") as handle:
                if needle in handle.read().split(b"\0"):
                    return False
        except (FileNotFoundError, ProcessLookupError):
            continue  # it ended while being read
        except OSError:
            began = _started_at(entry)
            if began is None or began >= since:
                return False  # unreadable, and it may be one of the run's own
    return True


def describe(pids: list[int]) -> str:
    """Each pid with its command, kernel state and parent, read from /proc, so a process that outlives SIGKILL is
    named, not only numbered (a CI runner showed one, 2026-11-13)."""
    parts = []
    for pid in pids:
        try:
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            fields = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                          if ":" in line)
            parts.append(f"{pid} ({command.strip()[:120] or '?'}; state {fields.get('State', '?').strip()}; "
                         f"parent {fields.get('PPid', '?').strip()})")
        except OSError:
            parts.append(f"{pid} (ended since)")
    return ", ".join(parts)


def end_run_processes(session: str, pgid: int | None, grace: float = STOP_GRACE_SECONDS,
                      *, marker: dict | None = None) -> list[int]:
    """End the run's process group and every process tagged with its session: wait up to `grace` for them to go
    (tmux has already sent its hangup), then SIGKILL what is left. Returns the pids still alive afterwards.
    When `marker` is supplied, process-group and `/proc` tagged-process ownership are verified before waiting and
    re-verified immediately before `SIGKILL`; an unreadable `/proc` raises `RunError` without signalling so callers
    retain the marker."""
    def _current_tagged() -> list[int]:
        if marker is not None:
            pids, err = _tagged_status(session)
            if err:
                raise RunError(f"process ownership cannot be verified ({err}); no signal sent and {MARKER} is kept")
            return pids
        return tagged(session)

    if marker is not None:
        pgid, verify_err = _pgid_cleanup_status(marker)
        if verify_err:
            raise RunError(f"process ownership cannot be verified ({verify_err}); no signal sent and {MARKER} is kept")
        _current_tagged()
    deadline = time.monotonic() + grace
    while (_current_tagged() or (pgid and _group_alive(pgid))) and time.monotonic() < deadline:
        time.sleep(0.2)
    if marker is not None and pgid is not None:
        pgid, verify_err = _pgid_cleanup_status(marker)
        if verify_err:
            raise RunError(f"process ownership cannot be verified ({verify_err}); no signal sent and {MARKER} is kept")
    if pgid and _group_alive(pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # the group ended at the last moment
    for pid in _current_tagged():
        if marker is not None and not _pid_owned(pid, session):
            continue  # PID exited or was recycled before SIGKILL
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # it ended at the last moment
    # SIGKILL lands only once a process leaves uninterruptible I/O (slow under load, as on WSL's /mnt), so the wait
    # after it is KILL_WAIT_SECONDS whatever the polite wait was; a killed process cannot do more work meanwhile.
    deadline = time.monotonic() + max(grace, KILL_WAIT_SECONDS)
    # The group too: a killed leader stays in it until its parent (tmux) reaps it, a moment after the kill; read as
    # alive at once, it made a clean stop or resume report a survivor (CI and WSL, 2026-11-13).
    while (_current_tagged() or (pgid and _group_alive(pgid))) and time.monotonic() < deadline:
        time.sleep(0.2)
    return _current_tagged() + ([pgid] if pgid and _group_alive(pgid) else [])


def _without_menus(run_session: str) -> None:
    """Give the run's session a key table of its own: the server's root table without its mouse menus, whose Kill and
    Respawn rows ended a run of six hours from a right click made to paste (2026-11-24). The operator's other sessions
    keep the menus, and the prefix keys still detach. A copy left by an earlier run is replaced."""
    table = f"{run_session}-keys"  # this session's own: a second run's start never touches a live run's table
    keys = tmux("list-keys", "-T", "root", check=True).stdout.splitlines()
    kept = [line.replace("-T root", f"-T {table}", 1) for line in keys
            if not ("display-menu" in line and re.search(r"-T root\s+\S*Mouse", line))]
    tmux("unbind-key", "-a", "-q", "-T", table)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".tmux") as source:
        source.write("\n".join(kept) + "\n")
        source.flush()
        tmux("source-file", source.name, check=True)
    tmux("set-option", "-t", f"={run_session}:", "key-table", table, check=True)


_LAST_LAUNCHED_REF: dict[str, tuple[str, str]] = {}


def _launch(root: Path, run_session: str, argv: list[str], session: str, writer_model: str | None = None) -> int:
    """Start `argv` as the only window of the detached tmux session `run_session`, with a 50,000-line history (tmux
    applies history-limit to new windows only, so a placeholder window is replaced), inside the repository and with
    the inside-the-run variable set, and see that it stays up for the startup check. Returns the agent's pid, which
    leads its own process group. On any failure the session and the group are ended and RunError says why."""
    sanitized_have = effective_conclave_have()
    resolved = _resolved_root(root)
    created = tmux("new-session", "-d", "-P", "-F", "#{pid}\t#{session_id}", "-s", run_session, "-n", "boot",
                   "-e", f"{INSIDE}=1", "-e", f"{HAVE_ENV}={sanitized_have}",
                   "-e", f"{ROOT_ENV}={resolved}",
                   "-c", str(root), "sleep 30", check=True)
    created_ref = _parse_created_ref(created.stdout)
    if created_ref is not None:
        _LAST_LAUNCHED_REF[session] = created_ref
    else:
        _LAST_LAUNCHED_REF.pop(session, None)
    pid = None
    try:
        # Pin session-level environment so any subsequent window created in run_session also inherits the sanitized
        # CONCLAVE_HAVE and CONCLAVE_UNATTENDED_RUN=1 rather than the tmux server's global environment.
        tmux("set-environment", "-t", f"={run_session}", INSIDE, "1", check=True)
        tmux("set-environment", "-t", f"={run_session}", HAVE_ENV, sanitized_have, check=True)
        # A session target ending in ":" (the exact name, then its current window): set-option and new-window
        # resolve -t through a pane, and a bare "=name" names no pane in tmux 3.6.
        tmux("set-option", "-t", f"={run_session}:", "history-limit", str(HISTORY_LIMIT), check=True)
        # The mouse on, so an attached window scrolls the history with the wheel and selects with a drag.
        tmux("set-option", "-t", f"={run_session}:", "mouse", "on", check=True)
        _without_menus(run_session)
        # The agent's window opens on a placeholder, keeps its pane on exit, and only then is the agent respawned into
        # it: an agent that exits at once is still there to read, not a window that vanished before the option was set.
        tmux("new-window", "-d", "-t", f"={run_session}:", "-n", "agent", "-c", str(root), "sleep 30", check=True)
        target = f"={run_session}:agent"
        tmux("set-option", "-w", "-t", target, "remain-on-exit", "on", check=True)  # for the startup check only
        env_args = ["-e", f"{INSIDE}=1", "-e", f"{TAG}={session}", "-e", f"{HAVE_ENV}={sanitized_have}"]
        if writer_model:
            env_args += ["-e", f"{WRITER_MODEL_ENV}={writer_model}"]
        tmux("respawn-pane", "-k", "-t", target, "-c", str(root), *env_args,
             "exec " + shlex.join(argv), check=True)
        tmux("kill-window", "-t", f"={run_session}:boot", check=True)
        pid = int(tmux("display-message", "-p", "-t", target, "#{pane_pid}", check=True).stdout.strip())
        deadline = time.monotonic() + STARTUP_SECONDS
        while time.monotonic() < deadline:
            dead = tmux("display-message", "-p", "-t", target, "#{pane_dead} #{pane_dead_status}").stdout.split()
            if dead and dead[0] == "1":
                # The agent's own last words, from the pane's history (a dead pane's screen holds only tmux's own
                # `Pane is dead (...)` line, which is left out).
                history = tmux("capture-pane", "-p", "-J", "-S", "-200", "-t", target).stdout
                shown = [line for line in history.strip().splitlines()
                         if line.strip() and not line.startswith("Pane is dead")]
                last = shown[-1][-200:] if shown else "no output"
                raise RunError(f"the agent exited {dead[1] if len(dead) > 1 else '?'} within "
                               f"{STARTUP_SECONDS:g}s of starting: {last}")
            time.sleep(0.2)
        tmux("set-option", "-w", "-t", target, "remain-on-exit", "off", check=True)
        return pid
    except BaseException:
        if created_ref is not None:
            _tmux_guarded_kill(created_ref, run_session, sys.stderr)
        else:
            st, ref, _ = _check_session_ownership(run_session, root, marker=None, role="run")
            if st == "owned" and ref:
                _tmux_guarded_kill(ref, run_session, sys.stderr)
        end_run_processes(session, pid, grace=2)
        raise


# Set once a start has brought the project's kits up to date, so the start it re-runs on the new code does not again.
KITS_CHECKED = "CONCLAVE_KITS_CHECKED"
# Where the SDK's .private/global/deploy.py records its checkout on this machine (read with SDK_POINTER_ENV, for tests).
SDK_POINTER = Path.home() / ".conclave" / "config" / "sdk.json"
SDK_POINTER_ENV = "CONCLAVE_SDK_POINTER"


PULL_SECONDS = 180


def catch_up(root: Path, out) -> bool:
    """Every start works on what was pushed: bring this checkout up to it, and say whether that moved it. Only this
    project's own checkout, on the profile's branch, with no run marked in it; anything else is left for the preflight
    to refuse. Under the launch lock, so the tree never moves under another start.

    A start of this machine's own (`_catch_up_here`) also leaves alone a tree with unsaved work, and a server that does
    not answer never stops it."""
    if not os.environ.get(REMOTE):
        return False if os.environ.get(KITS_CHECKED) else _catch_up_here(root, out)
    branch = lib.load_profile(root)["branch"]

    def git(*args: str) -> str:
        try:
            done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=PULL_SECONDS,
                                  stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                                  creationflags=lib.windowless())
        except subprocess.TimeoutExpired:
            raise RunError(f"git {args[0]} did not finish in {PULL_SECONDS}s, so the run was not started") from None
        if done.returncode != 0:
            raise RunError(f"git {args[0]} failed, so the run was not started: {(done.stderr or '').strip()[-300:]}")
        return done.stdout.strip()

    with lib.launch_lock(root):
        if (root / MARKER).exists() or Path(git("rev-parse", "--show-toplevel")).resolve() != root \
                or git("rev-parse", "--abbrev-ref", "HEAD") != branch:
            return False
        before = git("rev-parse", "HEAD")
        git("pull", "--ff-only", "--quiet")
        moved = git("rev-parse", "HEAD") != before
    if moved:
        print("start: this checkout was brought up to what was pushed", file=out, flush=True)
    return moved


def _catch_up_here(root: Path, out) -> bool:
    """2026-12-24: one commit of a scheduled check stood on GitHub, and a start from the desktop said so only after 16
    minutes of kit tests. So it is brought in before them, and where it cannot be, the start is refused at once."""
    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=PULL_SECONDS,
                                  stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                                  creationflags=lib.windowless())
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    def ours() -> str | None:
        """The commit this checkout stands at, or None when it may not be moved."""
        if (root / MARKER).exists() or git("rev-parse", "--show-toplevel") != str(root) \
                or git("rev-parse", "--abbrev-ref", "HEAD") != lib.load_profile(root)["branch"] \
                or not git("rev-parse", "--abbrev-ref", "@{u}") \
                or git("status", "--porcelain", "--untracked-files=all") != "":
            return None
        return git("rev-parse", "HEAD")

    with lib.launch_lock(root):
        before = ours()
        if before is None:
            return False
        if git("fetch", "--quiet") is None:
            print("start: GitHub did not answer, so this start works on what is here", file=out, flush=True)
            return False
        behind, ahead = git("rev-list", "--count", "HEAD..@{u}"), git("rev-list", "--count", "@{u}..HEAD")
        if behind in (None, "0"):
            return False
        if ahead != "0":
            raise RunError(f"{behind} commit(s) stand on {git('rev-parse', '--abbrev-ref', '@{u}')} and {ahead} only "
                           "here: bring them together first (git pull --rebase); nothing was started")
        pushed = git("rev-parse", "@{u}")
        if ours() != before:  # the lock holds other starts back, not somebody who works here during the fetch
            raise RunError("this checkout was changed while GitHub was read; nothing was started")
        # Without the flag git overwrites, unsaid, a file it ignores here and a pushed commit now holds.
        if git("merge", "--ff-only", "--no-overwrite-ignore", "--quiet", pushed or "@{u}") is None:
            raise RunError(f"{behind} pushed commit(s) could not be brought in (git merge --ff-only "
                           "--no-overwrite-ignore @{u} says why); nothing was started")
    print(f"start: {behind} pushed commit(s) brought in", file=out, flush=True)
    return True


def update_kits(root: Path, out) -> bool:
    """Bring every kit this project has up to date before a fresh start, through the SDK's `forge.py fleet-update`:
    each kit whose files are still standard is updated, tested and committed; one the project fine-tuned, or whose
    tests fail, is left as it was and named. It never blocks a start: whatever goes wrong is said and the run starts
    on the kits it has. True when a kit was committed, so the start runs again on the new code. A marked run (a resume)
    keeps the kits it ran with, unless its session is already gone and its own agent ended it."""
    if os.environ.get(KITS_CHECKED):
        return False
    if (root / MARKER).exists():
        marked, problem = read_marker(root)
        if problem or not marked or run_alive(marked) is not False or _read_finished(root, marked)[0] is not True:
            print("kits: not updated: a run is marked, and a resume keeps the kits it ran with", file=out, flush=True)
            return False
    pointer = Path(os.environ.get(SDK_POINTER_ENV) or SDK_POINTER)
    try:
        forge = Path(json.loads(pointer.read_text(encoding="utf-8"))["path"]) / "forge.py"
    except (OSError, ValueError, KeyError, TypeError):
        print(f"kits: not updated: no Conclave-SDK pointer at {pointer} (the SDK's .private/global/deploy.py writes it)",
              file=out, flush=True)
        return False
    if not forge.is_file():
        print(f"kits: not updated: {forge} is not there (run the SDK's .private/global/deploy.py again)", file=out, flush=True)
        return False
    print("kits: bringing this project's kits up to date (forge.py fleet-update); a kit with updates is tested first",
          file=out, flush=True)
    committed = False
    try:
        # A session of its own: a window closed mid-update must not cut it off between its write and its commit or undo.
        proc = subprocess.Popen([sys.executable, str(forge), "fleet-update", str(root)], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True,
                                creationflags=lib.windowless())
        def said(line: str) -> None:
            nonlocal committed
            try:
                found = json.loads(line)
            except ValueError:
                if line.strip():
                    print(f"kits: {line.rstrip()}", file=out, flush=True)
                return
            committed |= found.get("outcome") == "committed"
            print(f"kits: {found.get('kit')}: {found.get('outcome')}"
                  + (f" ({found['detail']})" if found.get("detail") else ""), file=out, flush=True)

        # Read until the updater exits, not until its pipe closes: a process it left behind may hold the pipe.
        pending = b""
        with proc.stdout as pipe:
            while True:
                ended = proc.poll() is not None
                if select.select([pipe], [], [], 0.5)[0]:
                    chunk = os.read(pipe.fileno(), 65536)
                    if chunk:
                        *lines, pending = (pending + chunk).split(b"\n")
                        for line in lines:
                            said(line.decode("utf-8", "replace"))
                        continue
                    break  # the pipe closed
                if ended:
                    break
        if pending:
            said(pending.decode("utf-8", "replace"))
        proc.wait()
    except OSError as exc:
        print(f"kits: not updated: fleet-update could not run ({exc})", file=out, flush=True)
    return committed


def exact_model(profile: dict, out) -> dict:
    """The profile with a tier (`opus`) replaced by the exact model it is now, for a fresh session."""
    if not lib.is_claude_tier(profile["agent"], profile["model"]):
        return profile
    try:
        exact = lib.resolve_model(profile["model"])
    except lib.ProfileError as exc:
        raise RunError(f"{exc}; nothing was started") from None
    print(f"start: {profile['model']} is {exact} on this Claude Code", file=out)
    return {**profile, "model": exact}


def start(root: Path, out=None, supervise: bool = True, ships: int | None = None, agent: str | None = None,
          argv: list[str] | None = None) -> int:
    """Start the run, as the operator asked. `supervise` launches the heartbeat in its own tmux session when it is not
    running. `ships` bounds a fresh run to that many sections shipped; a resume keeps the run's own bound. Nothing
    calls this but the operator: no heartbeat, unit or task restarts a run."""
    out = out or sys.stdout
    task = os.environ.get(AUTOMATION)
    if task:
        # The automations kit marks every process a scheduled task runs; however the task reached this launcher, a
        # run starts only when its operator starts it (owner decision 2026-11-12, D02 T02 §9).
        raise UsageError(f"start refused: it came from the scheduled task {task} ({AUTOMATION} is set), and a run "
                         "starts only when its operator starts it")
    if catch_up(root, out) and argv is not None:  # the launcher itself may have moved: go on with the new one
        os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve()), *argv], dict(os.environ))
    if update_kits(root, out) and argv is not None:
        # The launcher itself may be new: the start goes on in a fresh process on the code just committed. `argv`
        # is this start's own command line (main passes it; a start called in process has none and goes on here).
        print("kits: updated; starting again on the new code", file=out, flush=True)
        os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve()), *argv],
                  {**os.environ, KITS_CHECKED: "1"})
    base = lib.load_profile(root)
    try:
        profile = lib.runner(base, agent)  # `--agent`: one of the profile's runners, with its model and effort
    except lib.ProfileError as exc:
        raise UsageError(str(exc)) from None
    run_session, heartbeat = names(profile)
    with lib.launch_lock(root):
        marker, problem = read_marker(root)
        if problem:
            raise RunError(f"{problem}: stop the run (or remove {MARKER}) before starting another")
        if marker:
            run_session, heartbeat = marker["tmux_session"], marker["heartbeat_session"]
        wanted = profile
        if (marker and marker["writer"] == "claude" and lib.is_claude_tier(profile["agent"], profile["model"])
                and lib.of_tier(profile["model"], marker.get("writer_model"))):
            # A profile that names a tier (`opus`) continues a run on the exact model it started with, also when a
            # newer one is out: one writer model per run. The next fresh run takes the newest.
            profile = {**profile, "model": marker["writer_model"]}
        live = run_alive(marker) if marker else _alive(run_session)
        if live is None and marker and marker.get("tmux_socket") != lib.tmux_socket_path():
            raise RunError(f"run {marker['session']} lives on another tmux server "
                           f"({marker.get('tmux_socket') or 'the default one, from an older kit'}); nothing was "
                           f"ended: stop it with 'python3 scripts/unattended-run.py stop', which ends it by its process group")
        if live is None:
            raise RunError(f"whether tmux session {run_session} is running cannot be told: tmux could not be asked")
        if live:
            if marker and (
                marker["writer"] != profile["agent"]
                or (marker.get("writer_model") is not None and marker["writer_model"] != profile["model"])
            ):
                raise RunError(
                    f"tmux session {run_session} is already running (writer {marker['writer']!r}, model "
                    f"{marker['writer_model']!r}); attach with 'python3 scripts/unattended-run.py attach', or stop it "
                    f"('python3 scripts/unattended-run.py stop') before starting a new campaign with "
                    f"{profile['agent']!r} model {profile['model']!r}"
                )
            raise RunError(f"tmux session {run_session} is already running: attach with "
                           "'python3 scripts/unattended-run.py attach', or stop it first")
        if marker:
            finished, ended_doc, owned_guard_doc, ended_problem = _read_finished(root, marker)
            if ended_problem:
                raise RunError(f"whether previous run {marker['session']} ended cannot be told ({ended_problem}); "
                               "retry or stop the run")
            if finished:
                # Its own agent already ended this run (build/claude-campaign-ended.json), and the machine or tmux
                # stopped before the heartbeat's next tick removed the marker. Retire it (recording its end in health
                # and heartbeat state and preserving its end record) so start launches a fresh run instead of resuming
                # an ended session whose first heartbeat tick would immediately kill it.
                left = end_run_processes(marker["session"], None, grace=2, marker=marker)
                if left:
                    raise RunError(f"the previous run's processes {describe(left)} are still running after SIGKILL")
                _end_finished_guard(root, owned_guard_doc, out)
                retired_reason = (STOP_REASON if marker.get("tmux_socket") == lib.tmux_socket_path()
                                  and _stopped_in_heartbeat(marker["heartbeat_session"]) == marker["session"]
                                  else "the run ended itself")
                try:
                    _record_end(root, marker["session"], retired_reason, time.time(), out,
                                writer=marker.get("writer"), writer_model=marker.get("writer_model"))
                except OSError as exc:
                    raise RunError(f"previous run {marker['session']} could not be retired ({exc}); {MARKER} is kept") \
                        from None
                lib.clear_claim(root, marker["session"], lock_held=True)
                (root / MARKER).unlink(missing_ok=True)
                why = (ended_doc or {}).get("reason") or "ended"
                print(f"start: previous run {marker['session']} already ended ({why}); starting a fresh session",
                      file=out)
                prev_session = marker["tmux_session"]
                marker = None
                profile = wanted
                run_session, heartbeat = names(profile)
                if run_session != prev_session:
                    live = _alive(run_session)
                    if live is None:
                        raise RunError(f"whether tmux session {run_session} is running cannot be told: tmux could not "
                                       "be asked")
                    if live:
                        raise RunError(f"tmux session {run_session} is already running: attach with "
                                       "'python3 scripts/unattended-run.py attach', or stop it first")
        old = marker
        # The bound belongs to the run: a resume keeps it, and only the heartbeat enforces it (run.sh:91).
        kept = old["ship_limit"] if old else None
        if old and ships is not None and ships != kept:
            own = f"is bounded to {kept} section(s)" if kept else "has no ship limit"
            raise UsageError(f"run {old['session']} {own}; a resume keeps the run's own bound: stop the run to start "
                             "one with another")
        limit = kept if old else ships
        if limit is not None and not supervise:
            raise UsageError(f"a run bounded to {limit} section(s) needs its heartbeat, which enforces the bound: "
                             "start it without --no-heartbeat")
        if old and (
            old["writer"] != profile["agent"]
            or (old.get("writer_model") is not None and old["writer_model"] != profile["model"])
        ):
            raise RunError(
                f"run {old['session']} used writer {old['writer']!r} model {old['writer_model']!r}, but the profile "
                f"now names writer {profile['agent']!r} model {profile['model']!r}; stop the run "
                "('python3 scripts/unattended-run.py stop') to start a new campaign with another model"
            )
        prev_marker_bytes = None
        if old and (root / MARKER).is_file():
            try:
                prev_marker_bytes = (root / MARKER).read_bytes()
            except OSError as exc:
                raise RunError(f"{MARKER} could not be snapshotted before resume ({exc}); nothing was started") from None
        if marker:
            # The tmux session is gone, but that does not prove its processes are: a crashed run's leftovers are
            # ended before anything starts in its place.
            left = end_run_processes(marker["session"], None, grace=2, marker=marker)
            if left:
                raise RunError(f"the previous run's processes {describe(left)} are still running after SIGKILL")
        # The agent session to resume: Claude Code's is the tag; Codex's and Antigravity's is what the run's guard
        # records, and without one (the agent died before it took the guard) the run starts fresh.
        guard = owned_guard(root, old)
        resume = (old["agent_session"] or (str(guard["session_id"]) if guard else None)) if old else None
        if old and resume and (old.get("writer_model") is None
                               or lib.is_claude_tier(old["writer"], old["writer_model"])):
            # Pre-D00-T06-s2 marker recorded no model, and an older kit recorded a tier (`opus`), which names no model
            # either: do not attribute an unknown-model session to the current profile.
            print(f"start: the crashed run's marker recorded no {'exact ' if old.get('writer_model') else ''}model; its session is not resumed under "
                  f"{profile['model']}, and a fresh session starts", file=out)
            resume = None
        code = run_preflight(root, old["session"] if old else None, profile, out)
        if code != 0:
            print("start: the preflight refused the run (FAIL lines above); nothing was started", file=out)
            return 1
        profile = exact_model(profile, out)
        started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            head = lib.head_commit(root)
        except lib.ShipCountError as exc:
            raise RunError(f"the run's start commit cannot be read ({exc})") from None
        session = agent_session = pid = None
        if supervise:
            hb_state, _hb_ref, hb_reason = _check_session_ownership(heartbeat, root, marker=old, role="heartbeat")
            if hb_state == "refused":
                raise RunError(f"cannot start supervised run: {hb_reason}")
        if old and not resume:
            _end_old_guard(root, old, out)  # nothing to resume: the crashed run's guard is ended before a fresh start
        if resume:
            try:
                pid = _launch(root, run_session, agent_command(root, profile, old["session"], resume),
                              old["session"], writer_model=profile["model"])
                session, agent_session = old["session"], resume
            except RunError as exc:
                print(f"start: the resume of session {resume} did not stay up ({exc}); starting a fresh session",
                      file=out)
                profile = exact_model(wanted, out)  # a fresh session takes the newest model of its tier
                _end_old_guard(root, old, out)
                _LAST_LAUNCHED_REF.pop(old["session"], None)
        if session is None:
            session = str(uuid.uuid4())
            agent_session = session if profile["agent"] == "claude" else None
            pid = _launch(root, run_session, agent_command(root, profile, session, None),
                          session, writer_model=profile["model"])
        created_ref = _LAST_LAUNCHED_REF.pop(session, None)
        resumed = session == (old["session"] if old else None)
        marker = {"session": session, "agent_session": agent_session, "tmux_session": run_session,
                  "heartbeat_session": heartbeat, "agent": profile["agent"], "model": profile["model"],
                  "writer": profile["agent"], "writer_model": profile["model"],
                  "pgid": pid, "started": started,
                  "resumed": resumed, "tmux_socket": lib.tmux_socket_path(),
                  # A resume keeps the run's baseline (a run marked before D02 T02 §8 keeps having none); a fresh
                  # session, a fallback included, starts its own.
                  "start_commit": old["start_commit"] if resumed else head,
                  "run_started": old["run_started"] if resumed else started, "ship_limit": limit,
                  "started_commit": head}
        try:
            lib.write_atomic(root / MARKER, json.dumps(marker, indent=2) + "\n")
            lib.write_claim(root, session, pid, profile["agent"], run_session, started=started)
            if read_marker(root)[0] != marker:
                raise OSError(f"{MARKER} did not read back as written")
        except OSError as exc:
            if created_ref is not None:
                _tmux_guarded_kill(created_ref, run_session, out)
            else:
                st, ref, _ = _check_session_ownership(run_session, root, marker=None, role="run")
                if st == "owned" and ref:
                    _tmux_guarded_kill(ref, run_session, out)
            end_run_processes(session, pid, grace=2)
            if prev_marker_bytes is not None:
                try:
                    lib.write_atomic(root / MARKER, prev_marker_bytes.decode("utf-8"))
                except OSError as restore_exc:
                    print(f"start: previous marker could not be restored ({restore_exc}); kept on disk", file=out)
            else:
                (root / MARKER).unlink(missing_ok=True)
            lib.clear_claim(root, session, lock_held=True)
            raise RunError(f"the run's state could not be written ({exc}); the run was ended") from None
        if supervise:
            if not _launch_heartbeat(root, heartbeat, out, marker=marker):
                killed = True
                if created_ref is not None:
                    killed = _tmux_guarded_kill(created_ref, run_session, out)
                else:
                    st, ref, _ = _check_session_ownership(run_session, root, marker=marker, role="run")
                    if st == "owned" and ref:
                        killed = _tmux_guarded_kill(ref, run_session, out)
                left = end_run_processes(session, pid, grace=2)
                if killed and not left:
                    lib.clear_claim(root, session, lock_held=True)
                    (root / MARKER).unlink(missing_ok=True)
                    raise RunError(f"heartbeat supervision failed for {heartbeat}; the newly launched run was stopped")
                raise RunError(f"heartbeat supervision failed for {heartbeat} and rollback left survivors "
                               f"(killed={killed}, processes={describe(left) if left else 'none'}); "
                               f"{MARKER} and the claim are kept for retry")
        if not resumed:
            _clear_stall_notice(root, out, reason="a fresh run started")
    print(f"start: {'resumed' if marker['resumed'] else 'started'} session {session} in tmux session "
          f"{run_session} (attach: python3 scripts/unattended-run.py attach)", file=out)
    return 0


def _launch_heartbeat(root: Path, heartbeat: str, out, stopped: str | None = None,
                      stopped_writer: str | None = None, stopped_model: str | None = None,
                      marker: dict | None = None) -> bool:
    """The heartbeat runs in its own detached tmux session, one per run: a second start leaves a live one alone.
    `stopped` names a run `stop` ended without recording it, for the heartbeat to record.
    Returns True when the heartbeat is running and owned by `root` (and all recovery vars delivered), False otherwise."""
    hb_state, hb_ref, hb_reason = _check_session_ownership(heartbeat, root, marker=marker, role="heartbeat")
    if hb_state == "refused":
        print(f"{'stop' if stopped else 'start'}: refused to use heartbeat session: {hb_reason}", file=out)
        return False
    if hb_state == "owned" and hb_ref:
        if stopped:
            failed_var = _publish_stopped_env(hb_ref, stopped, writer=stopped_writer, model=stopped_model)
            if failed_var is not None:
                print(f"stop: failed to write {failed_var} to heartbeat session {heartbeat}", file=out)
                return False
        return True
    sanitized_have = effective_conclave_have()
    resolved = _resolved_root(root)
    command = shlex.join([sys.executable, str(HERE / "unattended-run.py"), "--root", str(root), "heartbeat"])
    extra = ["-e", f"{INSIDE}=1", "-e", f"{HAVE_ENV}={sanitized_have}", "-e", f"{ROOT_ENV}={resolved}"]
    if stopped and stopped_writer:
        extra += ["-e", f"{STOPPED_WRITER}={stopped_writer}"]
    if stopped and stopped_model:
        extra += ["-e", f"{STOPPED_MODEL}={stopped_model}"]
    if stopped:
        extra += ["-e", f"{STOPPED}={stopped}"]
    try:
        tmux("new-session", "-d", "-s", heartbeat, *extra, "-c", str(root), "exec " + command, check=True)
    except RunError as exc:
        print(f"{'stop' if stopped else 'start'}: could not start heartbeat {heartbeat}: {exc}", file=out)
        return False
    print(f"{'stop' if stopped else 'start'}: heartbeat running in tmux session {heartbeat}", file=out)
    return True


def _tmux_session_env(var: str) -> str | None:
    if not os.environ.get("TMUX"):
        return None
    shown = tmux("show-environment", var)
    value = shown.stdout.strip().partition("=")[2] if shown.returncode == 0 else ""
    return value or None


def handoff_pending(root: Path) -> str | None:
    """The run `stop` handed its unrecorded end to this heartbeat, while its state does not yet hold that end."""
    stopped = stopped_run()
    last = read_json(root / HEARTBEAT_STATE) or {}
    if not stopped or (last.get("session") == stopped and (last.get("ended") or {}).get("reason") == STOP_REASON):
        return None
    return stopped


def _stopped_in_heartbeat(heartbeat_session: str) -> str | None:
    """The run `stop` flagged in `heartbeat_session`'s tmux environment, None when the session or variable is confirmed
    absent, or raises RunError when tmux could not be asked."""
    shown = tmux("show-environment", "-t", f"={heartbeat_session}", STOPPED)
    if shown.returncode == 0:
        return shown.stdout.strip().partition("=")[2] or None
    said = (shown.stderr or "").lower()
    if "unknown variable" in said or any(phrase in said for phrase in lib.TMUX_ABSENT):
        return None
    raise RunError(f"whether tmux session {heartbeat_session} carries a stop flag cannot be told: "
                   f"{(shown.stderr or shown.stdout).strip()[-200:] or f'exit {shown.returncode}'}")


def stopped_run() -> str | None:
    """The run `stop` ended and left for this heartbeat to record, from its own tmux session's environment."""
    if not os.environ.get("TMUX"):
        return None
    shown = tmux("show-environment", STOPPED)
    value = shown.stdout.strip().partition("=")[2] if shown.returncode == 0 else ""
    return value or None


def read_state(root: Path, tag: str | None) -> dict:
    """The heartbeat's state for the run tagged `tag`; a state left by another run is not carried over."""
    state = read_json(root / HEARTBEAT_STATE) or {}
    if state.get("session") != tag:
        state = {}
    return {"session": tag, **{key: state.get(key) for key in STATE_KEYS}}


# The heartbeat's state for its run: the nudge throttle and the last error (§7); the one ship count the health file,
# the limit and the stall clock all read (`base`, the commit it counts from; `ships`; `counted`, the last commit
# counted; `last_ship`), the run's start and bound as last seen, the stall notice's throttle, what
# the stall clock counts from (`stall_clock`: the start, when it began, the last ship, the time and whether it is a ship's) and whether it was alive.
STATE_KEYS = ("last_nudge", "last_error", "ended", "base", "ships", "counted", "last_ship", "run_started",
              "ship_limit", "stall_notice_at", "stall_clock", "alive", "writer", "writer_model", "agy_stall_episode", "stall_nudges")
STALL_PROMPT = ("Nothing has shipped for hours. Before more section work, find out why from git log, the gate log and "
                "the test artifacts. Fix the cause in the layer that owns it, or record it and move to another "
                "section. Never ask the operator a question.")
AGY_STALL_PROMPT = ("The Gemini session looks stalled with uncommitted work. Continue with process-plan: inspect git "
                    "status, finish or commit the open section work, and keep going. Never ask the operator a question.")
ECHO_WINDOW_SECONDS = 5


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(stamp: str | None) -> float | None:
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() if stamp \
            else None
    except (TypeError, ValueError):
        return None


def count_ships(root: Path, marker: dict, state: dict, now: float) -> None:
    """Advance the run's one ship count to HEAD, counting only the commits after the last one counted. A run marked
    before D02 T02 §8 has no start commit: the heartbeat's first look (HEAD then, and the marker's `started`) is its
    baseline. The count starts again from the baseline when the state is missing or history was rewritten under it."""
    head = lib.head_commit(root)
    if marker["start_commit"]:
        base, run_started = marker["start_commit"], marker["run_started"]
    else:
        base = state.get("base") or head
        run_started = state.get("run_started") or marker["started"]
    state["run_started"], state["ship_limit"] = run_started, marker["ship_limit"]
    if state.get("base") != base or not state.get("counted") or not lib.is_ancestor(root, state["counted"], head):
        state.update(base=base, ships=0, counted=base, last_ship=None)
    if state["counted"] == head:
        return
    for sha, when, shipped in lib.ships_along(root, state["counted"], head):
        state["ships"] += shipped
        state["last_ship"] = {"commit": sha, "at": _iso(when)}
    state["counted"] = head


def health_of(state: dict, now: float) -> dict:
    """The health file's contents, from the run's state alone, so the ended run's last write needs no marker.
    `hours_since_ship` is by the clock, the time a resumed run was down included: the stall is _stall's to judge."""
    since = _epoch((state.get("last_ship") or {}).get("at")) or _epoch(state.get("run_started"))
    return {"alive": bool(state.get("alive")), "run": state.get("session"), "writer": state.get("writer"),
            "writer_model": state.get("writer_model"), "ships": state.get("ships") or 0,
            "ship_limit": state.get("ship_limit"), "last_ship": state.get("last_ship"),
            "hours_since_ship": round((now - since) / 3600, 2) if since is not None else None,
            "last_nudge": _iso(state["last_nudge"]) if state.get("last_nudge") else None, "updated": _iso(now)}


def _stall_clock(root: Path, marker: dict, state: dict, now: float) -> tuple[float, bool]:
    """Since when nothing has shipped, and whether that is a ship's time rather than the start's. Which ships are new,
    git says and no clock: those not already in the commit this start or resume found (`started_commit`). The time is
    worked out when the start or the last ship changes, never past now, and then kept in the heartbeat's state."""
    last, clock = state.get("last_ship") or {}, state.get("stall_clock")
    clock = clock if isinstance(clock, dict) else {}
    commit, stamp, known = last.get("commit"), _epoch(last.get("at")), clock.get("ship")
    times = [clock.get(key) for key in ("began", "since")]
    same_start = clock.get("start") == marker["started"] and all(isinstance(t, (int, float)) for t in times)
    if same_start:  # a clock set back while the run lives moves both back with it, once
        clock.update(began=min(clock["began"], now), since=min(clock["since"], now))
        if commit == known:
            return clock["since"], clock.get("shipped") is True
    began = min(clock["began"] if same_start else
                _epoch(marker["started"]) or _epoch(state.get("run_started")) or now, now)
    since, shipped = began, False
    try:
        if commit is None or stamp is None:
            new = False
        elif marker["started_commit"]:
            new = not lib.is_ancestor(root, commit, marker["started_commit"])
        else:  # a run started before the marker held it: a ship counted before this start is not new
            new = same_start or (commit != known and stamp <= now)
    except lib.ShipCountError as exc:
        state["last_error"] = f"git cannot tell whether {commit} shipped since the start ({exc}); its time decides"
        new = stamp > began
    if new and min(stamp, now) > began:
        since, shipped = min(stamp, now), True
    state["stall_clock"] = {"start": marker["started"], "began": began, "ship": commit, "since": since,
                            "shipped": shipped}
    return since, shipped


def _stall(root: Path, marker: dict, state: dict, profile: dict, now: float, out) -> bool:
    """Whether the run has shipped nothing for stall_hours, counted from its last ship or, when that is later, from its
    last start or resume (the marker's `started`): the time it was down is no stall. A stalled run gets
    the stall notice, at most once per stall_hours (its throttle in the run's own state, moved only by a notice
    written); a run that is not stalled has its own notice removed. A write or removal that fails is recorded and tried
    again next tick."""
    last = state.get("last_ship")
    since, shipped_since = _stall_clock(root, marker, state, now)
    after_resume = bool(marker["resumed"]) and not shipped_since
    hours = (now - since) / 3600
    limit = profile["stall_hours"]
    if hours < limit:
        notice = root / NEEDS_OPERATOR
        try:
            if notice.exists() and f"Run: {state['session']}\n" in notice.read_text(encoding="utf-8"):
                notice.unlink()
                why = f"is within stall_hours ({limit})"
                if since > (state.get("stall_notice_at") or now):  # with the state lost, no cause is claimed
                    why = "was resumed" if after_resume else "shipped"
                print(f"heartbeat: run {state['session']} {why}; the stall notice is removed", file=out)
            state["stall_notice_at"] = None
        except OSError as exc:
            state["last_error"] = f"the stall notice could not be removed ({exc}); tried again next tick"
        return False
    if state.get("stall_notice_at") and now - state["stall_notice_at"] < limit * 3600:
        return True
    shipped = f"the last ship was {last['commit']} at {last['at']}" if last else \
        f"nothing has shipped since the run started at {state.get('run_started')}"
    period = f"{hours:.1f} hours" + (" since the run was resumed" if after_resume else "")
    resumed = f" at {_iso(since)}" if after_resume else ""
    text = (f"# Nothing has shipped for {period}\n\nRun: {state['session']}\n\n"
            "The unattended run is alive, but "
            f"no section has shipped for {period}{resumed} (stall_hours is {limit}): {shipped}. Read the run file, "
            "git log and the gate logs, then attach (`python3 scripts/unattended-run.py attach`) or stop the run.\n")
    try:
        lib.write_atomic(root / NEEDS_OPERATOR, text)
        state["stall_notice_at"] = now
        print(f"heartbeat: nothing has shipped for {period}; {NEEDS_OPERATOR} written", file=out)
    except OSError as exc:
        state["last_error"] = f"the stall notice could not be written ({exc}); tried again next tick"
        print(f"heartbeat: {state['last_error']}", file=out)
    return True


def _clear_stall_notice(root: Path, out, reason: str) -> None:
    notice = root / NEEDS_OPERATOR
    try:
        if notice.exists():
            notice.unlink()
            print(f"start: the previous run's stall notice is removed ({reason})", file=out)
    except OSError as exc:
        print(f"start: the previous run's stall notice could not be removed ({exc})", file=out)


def _read_finished(root: Path, marker: dict) -> tuple[bool | None, dict | None, dict | None, str | None]:
    """(finished, ended, owned_guard_doc, problem): True when the run's own agent ended it (the guard's end record
    names the run's tag or its agent session, and no live guard owned by this run holds a different run_id), False when
    it did not, and None with `problem` when `ENDED` or a relevant `GUARD` exists but cannot be read or parsed."""
    try:
        raw = (root / ENDED).read_text(encoding="utf-8")
    except FileNotFoundError:
        return False, None, None, None
    except (OSError, UnicodeDecodeError) as exc:
        return None, None, None, f"{ENDED} cannot be read ({exc})"
    try:
        ended = json.loads(raw)
    except ValueError as exc:
        return None, None, None, f"{ENDED} is not valid JSON ({exc})"
    if not isinstance(ended, dict):
        return None, None, None, f"{ENDED} is not a JSON object"
    agent_session = marker.get("agent_session")
    tag_matches = ended.get("launch_tag") == marker["session"]
    if agent_session and not (tag_matches or ended.get("session_id") == agent_session):
        return False, None, None, None
    if not agent_session and not tag_matches and not ended.get("session_id"):
        return False, None, None, None
    try:
        parsed = json.loads((root / GUARD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        guard_data = None
    except (OSError, ValueError) as exc:
        return None, ended, None, f"{GUARD} cannot be read ({exc})"
    else:
        if not isinstance(parsed, dict):
            return None, ended, None, f"{GUARD} is not a JSON object"
        guard_data = parsed
    if (not agent_session and guard_data and guard_data.get("launch_tag") == marker["session"]
            and guard_data.get("session_id")):
        agent_session = str(guard_data["session_id"])
    matches = tag_matches or bool(agent_session and ended.get("session_id") == agent_session)
    if not matches:
        return False, None, None, None
    if guard_data is None:
        return True, ended, None, None
    owned = guard_data.get("launch_tag") == marker["session"] or bool(
        agent_session and str(guard_data.get("session_id")) == agent_session)
    if owned and (not ended.get("run_id") or guard_data.get("run_id") != ended.get("run_id")):
        return False, None, None, None
    return True, ended, (guard_data if owned else None), None


def run_finished(root: Path, marker: dict) -> bool:
    """Whether the run's own agent ended it: the guard's end record names the run's tag or its agent session, and no
    live guard owned by this run holds a different run_id. A guard that is merely absent proves nothing (the agent may
    not have taken it yet); an unreadable guard or end record defers teardown to the next tick."""
    return _read_finished(root, marker)[0] is True


def _nudge(root: Path, run_session: str, profile: dict, state: dict, now: float, out,
           prompt: str = NUDGE_PROMPT) -> None:
    """Prompt a run whose window has shown nothing for idle_minutes, at most once per idle_minutes, unless an
    operator is at work: attached with a client that can type and active within ATTENDED_SECONDS (a read-only
    watcher, or a window left open and untouched, does not count). A nudge counts only when
    tmux answered the client query and accepted the prompt. A stalled run gets the stall prompt (§8)."""
    idle = profile["idle_minutes"] * 60
    target = f"={run_session}:agent"
    shown = tmux("display-message", "-p", "-t", target, "#{window_activity}")
    activity = shown.stdout.strip()
    if shown.returncode != 0 or not activity.isdigit():
        state["last_error"] = f"tmux could not say when {run_session} was last active"
        return
    if now - int(activity) < idle or (state.get("last_nudge") and now - state["last_nudge"] < idle):
        return
    clients = tmux("list-clients", "-t", f"={run_session}", "-F", "#{client_readonly} #{client_activity}")
    if clients.returncode != 0:
        state["last_error"] = f"tmux could not list the clients of {run_session}; no nudge sent"
        return
    if any(attended(line, now) for line in clients.stdout.splitlines()):
        return  # an operator is attached and typing
    typed = tmux("send-keys", "-t", target, "-l", prompt)
    entered = tmux("send-keys", "-t", target, "Enter") if typed.returncode == 0 else typed
    if entered.returncode != 0:
        state["last_error"] = f"tmux did not take the nudge for {run_session}: {(entered.stderr or '').strip()}"
        return
    state["last_nudge"], state["last_error"] = now, None
    print(f"heartbeat: nudged {run_session} after {int(now - int(activity))}s without activity", file=out)
    note_resumption(root, out)


def attended(client: str, now: float) -> bool:
    """Whether one `list-clients` line ("<readonly> <activity>") is an operator at work: a client that can type and
    was used within ATTENDED_SECONDS. A writable client whose activity tmux did not give counts as attended."""
    fields = client.split()
    if not fields or fields[0] != "0":
        return False
    return len(fields) < 2 or not fields[1].isdigit() or now - int(fields[1]) < ATTENDED_SECONDS


def note_resumption(root: Path, out, observed: dict | None = None) -> None:
    """A nudge is a heartbeat resumption: the guard's stall breaker counts it (`heartbeat-still`), and ends the run
    as a stall after enough of them with no change to the tree (process-plan's heartbeat contract)."""
    marker, _ = read_marker(root)
    if observed is not None and marker != observed:
        return
    guard = owned_guard(root, observed if observed is not None else marker)
    if not guard:
        return
    done = subprocess.run([sys.executable, str(HERE / "campaign_guard.py"), "heartbeat-still", "--session",
                           str(guard.get("session_id")), "--root", str(root)], capture_output=True, text=True,
                          timeout=120, creationflags=lib.windowless())
    said = (done.stdout or done.stderr).strip().splitlines()
    print(f"heartbeat: {said[-1][-200:] if said else f'heartbeat-still exited {done.returncode}'}", file=out)


def _is_link(path: Path) -> bool:
    """True when `path` is a symlink or Windows junction."""
    if path.is_symlink():
        return True
    is_junc = getattr(path, "is_junction", None)
    if callable(is_junc):
        try:
            return bool(is_junc())
        except OSError:
            return False
    return False


def _safe_contained_file(root: Path, rel: str) -> Path | None:
    """Return `root / rel` when `rel` is a relative path inside `root` crossing no symlink or junction, else None."""
    if not isinstance(rel, str) or not rel.strip() or "\0" in rel:
        return None
    norm = rel.replace("\\", "/")
    if os.path.isabs(rel) or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return None
    parts = [p for p in norm.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        return None
    cur = root
    if _is_link(cur):
        return None
    for part in parts:
        cur = cur / part
        if _is_link(cur):
            return None
    try:
        resolved = cur.resolve()
        root_resolved = root.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(root_resolved):
        return None
    return cur


def _probe_agent_pane(run_session: str) -> tuple[str | None, bool | None, int | None, str | None]:
    """Return `(pane_id, pane_dead, window_activity, error)` for `={run_session}:agent`."""
    shown = tmux("display-message", "-p", "-t", f"={run_session}:agent", "#{pane_id} #{pane_dead} #{window_activity}")
    if shown.returncode != 0:
        return None, None, None, f"tmux could not inspect agent pane of {run_session}"
    parts = shown.stdout.strip().split()
    if len(parts) != 3 or not parts[0] or parts[1] not in ("0", "1") or not parts[2].isdigit():
        return None, None, None, f"tmux returned unreadable pane state for {run_session}: {shown.stdout.strip()!r}"
    return parts[0], parts[1] == "1", int(parts[2]), None


def _line_hashes(lines: list[str]) -> list[str]:
    """Compact per-line hashes (8 hex chars each) for suffix-invariant pane comparison."""
    return [hashlib.sha256(ln.encode("utf-8")).hexdigest()[:8] for ln in lines]


def _capture_pane_snapshot(pane_id: str) -> tuple[dict | None, str | None]:
    """Capture the pane's full joined scrollback (`capture-pane -p -J -S -`) and return `(snapshot, error)`.
    `snapshot` holds `text` (in-memory only), `line_count`, `pane_hash`, `line_hashes` (up to the last 250 non-blank
    lines for suffix-invariant echo checks), and `prompt_counts`."""
    cap = tmux("capture-pane", "-p", "-J", "-S", "-", "-t", pane_id)
    if cap.returncode != 0:
        detail = (cap.stderr or cap.stdout).strip()[-200:] or f"exit {cap.returncode}"
        return None, f"tmux capture-pane failed for {pane_id} ({detail})"
    text = cap.stdout
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    digest = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
    prompt_counts = {p: text.count(p) for p in (AGY_STALL_PROMPT, STALL_PROMPT, NUDGE_PROMPT)}
    return {
        "text": text,
        "line_count": len(lines),
        "pane_hash": digest,
        "line_hashes": _line_hashes(lines[-250:]),
        "prompt_counts": prompt_counts,
    }, None


def _non_bookkeeping_diff_lines(root: Path, rel_path: str) -> tuple[list[str] | None, str | None]:
    """Return `(non_bookkeeping_diff_lines, error)` across unstaged and staged diffs of `rel_path`."""
    found: list[str] = []
    for extra in ([], ["--cached"]):
        try:
            done = subprocess.run(
                ["git", "-C", str(root), "diff", "--unified=0", *extra, "--", rel_path],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, creationflags=lib.windowless(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"git diff failed for {rel_path} ({exc})"
        if done.returncode != 0:
            detail = (done.stderr or done.stdout).strip()[-200:] or f"exit {done.returncode}"
            return None, f"git diff failed for {rel_path} ({detail})"
        for line in done.stdout.splitlines():
            if not line or line.startswith(("diff ", "index ", "--- ", "+++ ", "@@ ", "\\ ")):
                continue
            if line[0] in ("+", "-"):
                body = line[1:]
                if body.strip() and not body.startswith("- bookkeeping:"):
                    found.append(line)
    return found, None


def _git_non_bookkeeping_dirty(root: Path, run_file_rel: str | None) -> tuple[list[str], str | None, str | None]:
    """Return `(dirty_files, dirty_signature, error)` ignoring bookkeeping-only diffs in `run_file_rel`."""
    try:
        st = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain=v1", "--untracked-files=all"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=lib.windowless(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], None, f"git status failed ({exc})"
    if st.returncode != 0:
        return [], None, f"git status failed ({(st.stderr or st.stdout).strip()[-200:] or f'exit {st.returncode}'})"
    run_norm = run_file_rel.replace("\\", "/") if isinstance(run_file_rel, str) else None
    dirty_files: list[str] = []
    sig_parts: list[str] = []
    for raw in st.stdout.splitlines():
        if len(raw) < 4:
            continue
        code = raw[:2]
        path_part = raw[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        if path_part.startswith('"') and path_part.endswith('"'):
            path_part = path_part[1:-1]
        rel = path_part.replace("\\", "/")
        if not rel:
            continue
        if run_norm and rel == run_norm:
            if code == "??":
                candidate = _safe_contained_file(root, rel)
                if candidate is None or not candidate.is_file():
                    return [], None, f"unreadable untracked run_file {rel}"
                try:
                    lines = [ln for ln in candidate.read_bytes().decode("utf-8").splitlines()
                             if ln.strip() and not ln.startswith("- bookkeeping:")]
                except (OSError, UnicodeDecodeError) as exc:
                    return [], None, f"unreadable untracked run_file {rel} ({exc})"
                if not lines:
                    continue
                dirty_files.append(rel)
                diff_hash = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
                sig_parts.append(f"run:{rel}:diff={diff_hash}")
                continue
            diff_lines, diff_err = _non_bookkeeping_diff_lines(root, rel)
            if diff_err is not None:
                return [], None, diff_err
            if not diff_lines:
                continue
            dirty_files.append(rel)
            # Hash only non-bookkeeping diff lines (ignoring M  vs MM) so heartbeat appends never alter dirty_sig.
            diff_hash = hashlib.sha256("\n".join(diff_lines).encode("utf-8")).hexdigest()[:16]
            sig_parts.append(f"run:{rel}:diff={diff_hash}")
            continue
        dirty_files.append(rel)
        stat_tag = "missing"
        candidate = _safe_contained_file(root, rel)
        if candidate is not None:
            try:
                info = candidate.stat()
                stat_tag = f"{info.st_size}:{info.st_mtime_ns}"
            except OSError:
                stat_tag = "unreadable"
        sig_parts.append(f"{code}:{rel}:{stat_tag}")
    try:
        head_proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, creationflags=lib.windowless(),
        )
        head = head_proc.stdout.strip() if head_proc.returncode == 0 else "unborn"
    except (OSError, subprocess.SubprocessError):
        head = "unborn"
    digest = hashlib.sha256("\n".join(sorted(sig_parts)).encode("utf-8")).hexdigest()[:16]
    return sorted(set(dirty_files)), f"{head}:{digest}", None


def agy_stall_state(root: Path, run_session: str, now: float, *, run_file_rel: str | None = None) -> dict:
    """Compute output silence, pane liveness/id, full-history pane snapshot, and non-bookkeeping dirty-tree state."""
    pane_id, pane_dead, activity, pane_err = _probe_agent_pane(run_session)
    if pane_err:
        return {"dead": None, "pane_id": None, "activity": None, "silence_seconds": None,
                "silence_minutes": None, "dirty_files": [], "dirty_sig": None, "pane_hash": None,
                "pane_snapshot": None, "error": pane_err}
    silence_seconds = max(0, int(now) - activity)
    silence_minutes = round(silence_seconds / 60, 2)
    if pane_dead:
        return {"dead": True, "pane_id": pane_id, "activity": activity, "silence_seconds": silence_seconds,
                "silence_minutes": silence_minutes, "dirty_files": [], "dirty_sig": None, "pane_hash": None,
                "pane_snapshot": None, "error": None}
    snapshot, cap_err = _capture_pane_snapshot(pane_id)
    if cap_err:
        return {"dead": False, "pane_id": pane_id, "activity": activity, "silence_seconds": silence_seconds,
                "silence_minutes": silence_minutes, "dirty_files": [], "dirty_sig": None, "pane_hash": None,
                "pane_snapshot": None, "error": cap_err}
    dirty_files, dirty_sig, git_err = _git_non_bookkeeping_dirty(root, run_file_rel)
    if git_err:
        return {"dead": False, "pane_id": pane_id, "activity": activity, "silence_seconds": silence_seconds,
                "silence_minutes": silence_minutes, "dirty_files": [], "dirty_sig": None,
                "pane_hash": snapshot["pane_hash"], "pane_snapshot": snapshot, "error": git_err}
    return {"dead": False, "pane_id": pane_id, "activity": activity, "silence_seconds": silence_seconds,
            "silence_minutes": silence_minutes, "dirty_files": dirty_files, "dirty_sig": dirty_sig,
            "pane_hash": snapshot["pane_hash"], "pane_snapshot": snapshot, "error": None}


def _write_all_fd(fd: int, payload: bytes) -> None:
    """Write every byte of `payload` to `fd`, raising OSError on zero-byte or failed writes."""
    view = memoryview(payload)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError("short write: os.write returned 0 bytes")
        view = view[written:]


def _append_contained_line(root: Path, rel: str, tag: str, entry_line: str) -> tuple[bool, str | None]:
    """Append `entry_line` to `root / rel` via a containment-verified `O_APPEND` handle (no parent symlink swap, no
    clobbering concurrent edits), skipping only if the complete `entry_line` is already present."""
    target = _safe_contained_file(root, rel)
    if target is None:
        return False, f"refusing unsafe run_file {rel!r} in {GUARD}"
    parts = [p for p in rel.replace("\\", "/").split("/") if p]
    if os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_fd = None
        try:
            dir_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            for part in parts[:-1]:
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
                os.close(dir_fd)
                dir_fd = nxt
            fd = os.open(parts[-1], os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW, dir_fd=dir_fd)
            try:
                raw = os.pread(fd, 16 * 1024 * 1024, 0) if hasattr(os, "pread") else Path(target).read_bytes()
                text = raw.decode("utf-8")
                if any(ln == entry_line for ln in text.splitlines()):
                    return True, None
                prefix = b"" if (not raw or raw.endswith(b"\n")) else b"\n"
                _write_all_fd(fd, prefix + (entry_line + "\n").encode("utf-8"))
                return True, None
            finally:
                os.close(fd)
        except FileNotFoundError:
            return False, f"run_file {rel!r} does not exist"
        except (OSError, UnicodeDecodeError) as exc:
            return False, f"refusing unsafe or unreadable run_file {rel!r} ({exc})"
        finally:
            if dir_fd is not None:
                os.close(dir_fd)
    # Windows fallback (re-checked under launch_lock).
    if not target.is_file():
        return False, f"run_file {rel!r} does not exist"
    try:
        raw = target.read_bytes()
        text = raw.decode("utf-8")
        if any(ln == entry_line for ln in text.splitlines()):
            return True, None
        prefix = b"" if (not raw or raw.endswith(b"\n")) else b"\n"
        with open(target, "ab") as fh:
            fh.write(prefix + (entry_line + "\n").encode("utf-8"))
        return True, None
    except (OSError, UnicodeDecodeError) as exc:
        return False, f"run_file {rel!r} could not be written ({exc})"


def _append_run_file_nudge(root: Path, marker: dict, episode: dict) -> tuple[bool, str | None]:
    """Append one idempotent `- bookkeeping: agy stall nudge [episode=<id>] ...` line to the owned guard's run file."""
    try:
        with lib.launch_lock(root):
            current, unreadable = read_marker(root)
            if unreadable or current != marker:
                return False, None
            guard = owned_guard(root, marker)
            if not guard:
                return False, None
            run_file = guard.get("run_file")
            if not isinstance(run_file, str) or not run_file.strip():
                return False, None
            tag = f"[episode={episode['id']}]"
            files_preview = ", ".join(episode["dirty_files"][:5])
            if len(episode["dirty_files"]) > 5:
                files_preview += f" (+{len(episode['dirty_files']) - 5} more)"
            entry_line = (f"- bookkeeping: agy stall nudge {tag} {episode['at']}: silent {episode['silence_minutes']}m "
                          f"with {len(episode['dirty_files'])} dirty file(s): {files_preview}")
            return _append_contained_line(root, run_file, tag, entry_line)
    except lib.LaunchError as exc:
        return False, f"launch lock busy during run_file log ({exc})"


def _flush_pending_agy_log(root: Path, marker: dict, state: dict, out) -> None:
    """Retry logging every unlogged delivered `agy` stall nudge without resending any prompt."""
    nudges = state.get("stall_nudges")
    if not isinstance(nudges, list):
        return
    ep = state.get("agy_stall_episode")
    for item in nudges:
        if not isinstance(item, dict) or item.get("logged"):
            continue
        ok, err = _append_run_file_nudge(root, marker, item)
        if ok:
            item["logged"] = True
            if isinstance(ep, dict) and ep.get("id") == item.get("id"):
                ep["logged"] = True
            if state.get("last_error") and "run_file" in str(state["last_error"]):
                state["last_error"] = None
        elif err:
            state["last_error"] = err
            print(f"heartbeat: {err}", file=out)
            break


def _same_agy_episode(prev: object, probe: dict) -> bool:
    """Whether `probe` belongs to the same already-claimed/delivered `agy` stall episode as `prev`.

    Compares the current capture against the post-send baseline (`post_pane_hash`, `post_line_count`) recorded
    immediately after `send-keys` completes, plus `window_activity` against `activity_after`. Because the post-send
    baseline already reflects any prompt echo, line wrap, static status row below the input, or scrollback eviction
    caused by our own prompt, no prompt-stripping heuristic is needed on delivered nudges: any subsequent change in
    `(pane_hash, line_count)` or any activity past `activity_after + ECHO_WINDOW_SECONDS` rearms the stall. When
    `post_pane_hash` is absent or still equals `pane_hash` (e.g. `attempted`/`partial` crash recovery or no-echo
    terminals), falls back to exact pre-send comparison plus bounded prompt stripping within `ECHO_WINDOW_SECONDS`."""
    if not isinstance(prev, dict) or prev.get("status") not in ("attempted", "partial", "delivered"):
        return False
    if prev.get("dirty_sig") != probe["dirty_sig"]:
        return False
    snap = probe.get("pane_snapshot")
    after = prev.get("activity_after")
    if isinstance(snap, dict):
        prev_hash = prev.get("pane_hash")
        prev_lines = prev.get("line_count")
        post_hash = prev.get("post_pane_hash")
        post_lines = prev.get("post_line_count")
        # 1. Post-send baseline captured with visible echo/change: exact match against post-send snapshot.
        if post_hash is not None and post_lines is not None and (post_hash != prev_hash or post_lines != prev_lines):
            if after is not None and probe["activity"] > after + ECHO_WINDOW_SECONDS:
                return False
            return snap["pane_hash"] == post_hash and snap["line_count"] == post_lines
        # 2. Byte-identical to pre-send capture (no visible prompt echo): rearm on any post-send activity advancement.
        if prev_hash is not None and prev_lines is not None and snap["pane_hash"] == prev_hash and snap["line_count"] == prev_lines:
            if after is not None and probe["activity"] > after:
                return False
            return True
        # 3. Fallback when post-send baseline was not yet captured (e.g. `attempted`/`partial` or async echo).
        if after is not None and probe["activity"] > after + ECHO_WINDOW_SECONDS:
            return False
        prompt = prev.get("prompt")
        prev_hashes = prev.get("line_hashes")
        if isinstance(prompt, str) and prompt and prompt in snap["text"] and isinstance(prev_hashes, list):
            before_p, after_p = snap["text"].rsplit(prompt, 1)
            after_lines = [ln.strip() for ln in after_p.splitlines() if ln.strip()]
            stripped_lines = [ln.strip() for ln in (before_p + after_p).splitlines() if ln.strip()]
            if after_lines:
                stripped_hash = hashlib.sha256("\n".join(stripped_lines).encode("utf-8")).hexdigest()[:16]
                return prev_hash is not None and prev_lines is not None and len(stripped_lines) == prev_lines and stripped_hash == prev_hash
            if prev_lines is not None and len(stripped_lines) > prev_lines:
                return False
            cur_hashes = _line_hashes(stripped_lines[-250:])
            if not cur_hashes:
                return True
            if len(cur_hashes) <= len(prev_hashes) and prev_hashes[-len(cur_hashes):] == cur_hashes:
                return True
            return False
        if prev_hash is not None:
            return snap["pane_hash"] == prev_hash
    return after is None or probe["activity"] <= after + ECHO_WINDOW_SECONDS


def _send_claimed_prompt(root: Path, run_session: str, state: dict, now: float,
                         pane_id: str, prompt: str, episode: dict, prev_ep: object) -> bool:
    """Persist pre-send `attempted` claim, send `-l` + `Enter` to verified `pane_id`, and record `delivered`,
    `partial`, or `failed` outcome with post-send pane baseline. Must be called while holding `launch_lock(root)`."""
    state["agy_stall_episode"] = episode
    try:
        lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")
    except OSError as exc:
        state["agy_stall_episode"] = prev_ep
        state["last_error"] = f"{HEARTBEAT_STATE} could not persist stall claim ({exc}); no nudge sent"
        return False
    typed = tmux("send-keys", "-t", pane_id, "-l", prompt)
    if typed.returncode != 0:
        episode["status"] = "failed"
        state["last_error"] = f"tmux did not take the nudge for {run_session}: {(typed.stderr or '').strip()}"
        try:
            lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")
        except OSError as exc:
            state["last_error"] = f"{state['last_error']}; {HEARTBEAT_STATE} write failed ({exc})"
        return False
    entered = tmux("send-keys", "-t", pane_id, "Enter")
    if entered.returncode != 0:
        episode["status"] = "partial"
        state["last_error"] = f"tmux typed nudge but Enter failed for {run_session}: {(entered.stderr or '').strip()}"
        try:
            lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")
        except OSError as exc:
            state["last_error"] = f"{state['last_error']}; {HEARTBEAT_STATE} write failed ({exc})"
        return False
    post_snap, _ = _capture_pane_snapshot(pane_id)
    if post_snap is not None:
        episode["post_pane_hash"] = post_snap["pane_hash"]
        episode["post_line_count"] = post_snap["line_count"]
    _, _, post_act, _ = _probe_agent_pane(run_session)
    episode["activity_after"] = max(int(now), post_act or int(now))
    episode["status"] = "delivered"
    state["last_nudge"], state["last_error"] = now, None
    return True


def _locked_nudge_pane(root: Path, marker: dict, profile: dict, state: dict, now: float, out,
                       probe: dict, prompt: str) -> None:
    """Send an `idle_minutes`-gated prompt (`STALL_PROMPT` or `NUDGE_PROMPT`) to a verified live `agy` pane using the
    same locked ownership check and pre-send persisted claim as `_agy_stall_nudge`."""
    idle = profile["idle_minutes"] * 60
    if state.get("last_nudge") and now - state["last_nudge"] < idle:
        return
    if _same_agy_episode(state.get("agy_stall_episode"), probe) and (state.get("agy_stall_episode") or {}).get("status") in ("attempted", "partial"):
        return
    run_session = marker["tmux_session"]
    clients = tmux("list-clients", "-t", f"={run_session}", "-F", "#{client_readonly} #{client_activity}")
    if clients.returncode != 0:
        state["last_error"] = f"tmux could not list the clients of {run_session}; no nudge sent"
        return
    if any(attended(line, now) for line in clients.stdout.splitlines()):
        return
    sent_silence = None
    try:
        with lib.launch_lock(root):
            current, unreadable = read_marker(root)
            if unreadable or current != marker:
                return
            persisted = read_state(root, marker["session"])
            if persisted.get("last_nudge") and now - persisted["last_nudge"] < idle:
                state["last_nudge"] = persisted["last_nudge"]
                return
            if _same_agy_episode(persisted.get("agy_stall_episode"), probe) and (persisted.get("agy_stall_episode") or {}).get("status") in ("attempted", "partial"):
                state["agy_stall_episode"] = persisted.get("agy_stall_episode")
                return
            cur_pane, pane_dead, activity, pane_err = _probe_agent_pane(run_session)
            if pane_err:
                state["last_error"] = pane_err
                return
            if pane_dead or cur_pane != probe["pane_id"] or now - activity < idle:
                return
            snap = probe.get("pane_snapshot") or {}
            episode = {
                "id": uuid.uuid4().hex[:12],
                "dirty_sig": probe["dirty_sig"],
                "dirty_files": list(probe["dirty_files"]),
                "silence_minutes": round(max(0, int(now) - activity) / 60, 2),
                "activity_before": activity,
                "activity_after": int(now),
                "pane_hash": probe.get("pane_hash"),
                "line_count": snap.get("line_count"),
                "line_hashes": snap.get("line_hashes"),
                "prompt": prompt,
                "prompt_count_before": (snap.get("prompt_counts") or {}).get(prompt, 0),
                "status": "attempted",
                "at": _iso(now),
                "logged": True,
            }
            if not _send_claimed_prompt(root, run_session, state, now, cur_pane, prompt, episode, state.get("agy_stall_episode")):
                return
            sent_silence = int(now - activity)
            try:
                lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")
            except OSError as exc:
                state["last_error"] = f"{HEARTBEAT_STATE} post-nudge write failed ({exc}); retried on next tick"
    except lib.LaunchError as exc:
        state["last_error"] = f"launch lock busy during nudge ({exc}); tried again next tick"
        return
    if sent_silence is not None:
        print(f"heartbeat: nudged {run_session} after {sent_silence}s without activity", file=out)
        note_resumption(root, out, observed=marker)


def _agy_stall_nudge(root: Path, marker: dict, profile: dict, state: dict, now: float, out, probe: dict) -> None:
    """Send at most one resume prompt per dirty-tree stall episode to a verified live `agy` pane under `launch_lock`."""
    limit_seconds = profile.get("stall_minutes", lib.DEFAULT_STALL_MINUTES) * 60
    if probe["silence_seconds"] < limit_seconds or not probe["dirty_files"]:
        return
    if _same_agy_episode(state.get("agy_stall_episode"), probe):
        return
    run_session = marker["tmux_session"]
    clients = tmux("list-clients", "-t", f"={run_session}", "-F", "#{client_readonly} #{client_activity}")
    if clients.returncode != 0:
        state["last_error"] = f"tmux could not list the clients of {run_session}; no nudge sent"
        return
    if any(attended(line, now) for line in clients.stdout.splitlines()):
        return
    delivered_ep = None
    try:
        with lib.launch_lock(root):
            current, unreadable = read_marker(root)
            if unreadable or current != marker:
                return
            # Re-read persisted state under the lock so an overlapping heartbeat never double-claims one episode.
            persisted = read_state(root, marker["session"])
            if _same_agy_episode(persisted.get("agy_stall_episode"), probe):
                state["agy_stall_episode"] = persisted.get("agy_stall_episode")
                if persisted.get("stall_nudges") is not None:
                    state["stall_nudges"] = persisted.get("stall_nudges")
                return
            pane_id, pane_dead, activity, pane_err = _probe_agent_pane(run_session)
            if pane_err:
                state["last_error"] = pane_err
                return
            if pane_dead or pane_id != probe["pane_id"] or max(0, int(now) - activity) < limit_seconds:
                return
            snap = probe.get("pane_snapshot") or {}
            episode = {
                "id": uuid.uuid4().hex[:12],
                "dirty_sig": probe["dirty_sig"],
                "dirty_files": list(probe["dirty_files"]),
                "silence_minutes": round(max(0, int(now) - activity) / 60, 2),
                "activity_before": activity,
                "activity_after": int(now),
                "pane_hash": probe.get("pane_hash"),
                "line_count": snap.get("line_count"),
                "line_hashes": snap.get("line_hashes"),
                "prompt": AGY_STALL_PROMPT,
                "prompt_count_before": (snap.get("prompt_counts") or {}).get(AGY_STALL_PROMPT, 0),
                "status": "attempted",
                "at": _iso(now),
                "logged": False,
            }
            if not _send_claimed_prompt(root, run_session, state, now, pane_id, AGY_STALL_PROMPT, episode,
                                        state.get("agy_stall_episode")):
                return
            nudges = list(persisted.get("stall_nudges") or state.get("stall_nudges") or [])
            nudges.append({"id": episode["id"], "at": episode["at"],
                           "silence_minutes": episode["silence_minutes"],
                           "dirty_files": episode["dirty_files"], "logged": False})
            state["stall_nudges"] = nudges
            delivered_ep = episode
            try:
                lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")
            except OSError as exc:
                state["last_error"] = f"{HEARTBEAT_STATE} post-nudge write failed ({exc}); retried on next tick"
    except lib.LaunchError as exc:
        state["last_error"] = f"launch lock busy during stall nudge ({exc}); tried again next tick"
        return
    if delivered_ep is not None:
        _flush_pending_agy_log(root, marker, state, out)
        print(f"heartbeat: nudged stalled agy session {run_session} after {delivered_ep['silence_minutes']}m "
              f"with {len(delivered_ep['dirty_files'])} dirty file(s)", file=out)
        note_resumption(root, out, observed=marker)


def _merge_persisted_agy_state(root: Path, state: dict) -> None:
    """Merge newer persisted `agy_stall_episode`, `stall_nudges`, and `last_nudge` into `state` under `launch_lock`
    so an earlier-reading overlapping heartbeat never erases a newer claim or delivery record."""
    on_disk = read_state(root, state.get("session"))
    if on_disk.get("last_nudge") is not None:
        if state.get("last_nudge") is None or on_disk["last_nudge"] > state["last_nudge"]:
            state["last_nudge"] = on_disk["last_nudge"]
    disk_nudges = on_disk.get("stall_nudges") or []
    mem_nudges = state.get("stall_nudges") or []
    if disk_nudges or mem_nudges:
        merged: list[dict] = []
        by_id: dict[str, dict] = {}
        for item in [*disk_nudges, *mem_nudges]:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            eid = item["id"]
            if eid in by_id:
                if item.get("logged"):
                    by_id[eid]["logged"] = True
            else:
                copy_item = dict(item)
                by_id[eid] = copy_item
                merged.append(copy_item)
        state["stall_nudges"] = merged
    disk_ep = on_disk.get("agy_stall_episode")
    mem_ep = state.get("agy_stall_episode")
    if isinstance(disk_ep, dict):
        if not isinstance(mem_ep, dict):
            state["agy_stall_episode"] = disk_ep
        elif disk_ep.get("id") == mem_ep.get("id"):
            rank = {"attempted": 0, "failed": 1, "partial": 2, "delivered": 3}
            if rank.get(disk_ep.get("status"), -1) > rank.get(mem_ep.get("status"), -1):
                state["agy_stall_episode"] = disk_ep
            elif disk_ep.get("logged") and not mem_ep.get("logged"):
                mem_ep["logged"] = True
        elif (disk_ep.get("at") or "") > (mem_ep.get("at") or ""):
            state["agy_stall_episode"] = disk_ep


def end_run(root: Path, observed: dict, reason: str, state: dict, now: float, out, gone: bool = False,
            finished: bool = False, dead_pane: bool = False) -> str:
    """Record the run `observed` as ended, under the launch lock and only while the marker still is `observed` (its
    whole record: a resume keeps the tag but starts a new process group, so the tag alone cannot tell the runs apart),
    and, for a run seen dead (`gone`), only while tmux still says its session is gone, and, for a run seen ended by
    its agent (`finished`), only while `run_finished` still holds. Stop its tmux session, every
    process tagged with it and its group, end its own guard, then clear the run's claim and only then its marker.
    OVER when the run is over; REPLACED when the marker names the operator's newer run, which is left alone; RETRY
    when any step failed or the lock is held, keeping the marker for the next tick to try again."""
    try:
        with lib.launch_lock(root):
            marker, _ = read_marker(root)
            if marker != observed:
                print(f"heartbeat: run {observed['session']} (process group {observed['pgid']}) is no longer the "
                      "marked run; the operator's current run is not touched", file=out)
                return REPLACED
            if gone and run_alive(marker) is not False:
                state["last_error"] = (f"tmux session {marker['tmux_session']} is not confirmed gone under the launch "
                                       "lock; nothing ended, looked at again next tick")
                print(f"heartbeat: {state['last_error']}", file=out)
                return RETRY
            if dead_pane:
                _, pane_dead, _, pane_err = _probe_agent_pane(marker["tmux_session"])
                if pane_err or pane_dead is not True:
                    state["last_error"] = (f"agent pane of {marker['tmux_session']} is not confirmed dead under the "
                                           "launch lock; nothing ended, looked at again next tick")
                    print(f"heartbeat: {state['last_error']}", file=out)
                    return RETRY
            finished_guard = None
            if finished:
                finished_ok, _, finished_guard, _ = _read_finished(root, marker)
                if finished_ok is not True:
                    state["last_error"] = (f"run {marker['session']} is no longer finished under the launch lock; "
                                           "nothing ended, looked at again next tick")
                    print(f"heartbeat: {state['last_error']}", file=out)
                    return RETRY
            if marker.get("tmux_socket") == lib.tmux_socket_path():
                tmux("kill-session", "-t", f"={marker['tmux_session']}")
            left = end_run_processes(marker["session"], None, marker=marker)
            guard = finished_guard if finished else owned_guard(root, marker)
            failed = None
            if guard:
                done = _end_guard(root, str(guard.get("session_id")),
                                  run_id=guard.get("run_id") if finished else None)
                if done.returncode != 0:
                    failed = f"its guard did not end ({(done.stdout or done.stderr).strip()[-200:]})"
            if left:
                failed = f"processes {describe(left)} outlived SIGKILL" + (f"; {failed}" if failed else "")
            if failed:
                raise RunError(failed)
            # The claim before the marker: while the marker stays, the next tick finds the run and finishes this.
            lib.clear_claim(root, marker["session"], lock_held=True)
            (root / MARKER).unlink(missing_ok=True)
    except (RunError, lib.LaunchError, OSError, subprocess.SubprocessError) as exc:
        why = str(exc) if isinstance(exc, RunError) else f"{type(exc).__name__}: {exc}"
        state["last_error"] = f"run {observed['session']} could not be ended: {why}; tried again next tick"
        print(f"heartbeat: {state['last_error']}", file=out)
        return RETRY
    writer = observed.get("writer") or observed.get("agent")
    writer_model = observed.get("writer_model") or observed.get("model")
    state["writer"] = writer
    state["writer_model"] = writer_model
    state["ended"] = {"reason": reason, "at": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "writer": writer, "writer_model": writer_model}
    state["last_error"] = None
    print(f"heartbeat: run {observed['session']} (writer {writer}, model {writer_model}) ended ({reason}); "
          "nothing restarts it, and the heartbeat stops", file=out)
    return OVER


def tick(root: Path, now: float, state: dict, out=None) -> int:
    """One heartbeat tick: FINISHED when the run is over, 0 otherwise. `state` is updated in place. A dead run is
    recorded as ended, never restarted (owner decision 2026-11-12)."""
    out = out or sys.stdout
    profile = lib.load_profile(root, strict_model=False)
    marker, problem = read_marker(root)
    if problem:
        # A marker that is there but cannot be read (a failing disk, a write in flight) names a run this tick cannot
        # identify: nothing is nudged or ended, and the next tick looks again (completion review of D02 T02 §7).
        state["last_error"] = f"{problem}; the run is not touched, looked at again next tick"
        print(f"heartbeat: {state['last_error']}", file=out)
        return 0
    if marker is None:
        print("heartbeat: no run marker; the heartbeat stops", file=out)
        return FINISHED
    state["writer"] = marker.get("writer") or marker.get("agent")
    state["writer_model"] = marker.get("writer_model") or marker.get("model")
    try:
        count_ships(root, marker, state, now)
    except lib.ShipCountError as exc:  # the count waits for the next tick; supervision does not
        state["last_error"] = f"ships could not be counted ({exc}); counted again next tick"
        print(f"heartbeat: {state['last_error']}", file=out)
    finished, _, _, finished_problem = _read_finished(root, marker)
    if finished_problem:
        state["last_error"] = (f"whether run {marker['session']} ended cannot be told ({finished_problem}); "
                               "looked at again next tick")
        print(f"heartbeat: {state['last_error']}", file=out)
        return 0
    if finished:
        # A guard `stop` ended is the operator's stop, not the run ending itself: recorded as anything else, the
        # stop's hand-off reads as unrecorded and the heartbeat outlived the stop by a tick (2026-11-18). The stop's
        # flag in this heartbeat's session says so; the guard's end reason cannot, since the heartbeat's own cleanup
        # ends a guard as operator-stop too.
        stopped = stopped_run() == marker["session"]
        return _ended(root, marker, STOP_REASON if stopped else "the run ended itself", state, now, out,
                      finished=True)
    if marker["ship_limit"] and (state.get("ships") or 0) >= marker["ship_limit"]:
        print(f"heartbeat: run {marker['session']} shipped {state['ships']} of its {marker['ship_limit']} section(s)",
              file=out)
        return _ended(root, marker, "the ship limit was reached", state, now, out)
    live = run_alive(marker)
    if live is None:
        # tmux cannot say (a socket it cannot reach or restore), but the run's own processes can: with its process
        # group and every process tagged with it gone, the run is over whatever tmux would answer.
        if processes_gone(marker["session"], marker["pgid"], marker["started"]):
            return _ended(root, marker, "its processes are gone", state, now, out)
        state["last_error"] = "tmux could not be asked whether the run is alive"
        return 0
    if not live:
        reason = STOP_REASON if stopped_run() == marker["session"] else "its session is gone"
        return _ended(root, marker, reason, state, now, out, gone=True)
    state["alive"] = True
    _flush_pending_agy_log(root, marker, state, out)
    stalled = _stall(root, marker, state, profile, now, out)
    if state.get("writer") == "agy":
        guard = owned_guard(root, marker)
        run_file_rel = guard.get("run_file") if isinstance(guard, dict) else None
        probe = agy_stall_state(root, marker["tmux_session"], now, run_file_rel=run_file_rel)
        if probe["error"]:
            state["last_error"] = probe["error"]
            return 0
        if probe["dead"] is True:
            return _ended(root, marker, "its agent pane ended", state, now, out, dead_pane=True)
        if stalled:
            _locked_nudge_pane(root, marker, profile, state, now, out, probe, STALL_PROMPT)
        elif probe["dirty_files"]:
            _agy_stall_nudge(root, marker, profile, state, now, out, probe)
        else:
            _locked_nudge_pane(root, marker, profile, state, now, out, probe, NUDGE_PROMPT)
    else:
        _nudge(root, marker["tmux_session"], profile, state, now, out, STALL_PROMPT if stalled else NUDGE_PROMPT)
    return 0


def _ended(root: Path, marker: dict, reason: str, state: dict, now: float, out, gone: bool = False,
           finished: bool = False, dead_pane: bool = False) -> int:
    """FINISHED once the run is ended (its last health then says it is not alive, and its stall notice, which says it
    is alive, goes), 0 while the cleanup waits."""
    extra = {"dead_pane": True} if dead_pane else {}
    if end_run(root, marker, reason, state, now, out, gone=gone, finished=finished, **extra) != OVER:
        return 0
    state["alive"] = False
    remove_own_notice(root, marker["session"], out)
    return FINISHED


def remove_own_notice(root: Path, tag: str | None, out, strict: bool = False) -> None:
    """Remove the stall notice when it is this run's: an ended run is no longer the live run it describes. A notice
    of another run is left alone. A removal that fails is said, and with `strict` raised, so the caller keeps the
    run's end pending and tries again."""
    notice = root / NEEDS_OPERATOR
    try:
        if tag and notice.exists() and f"Run: {tag}\n" in notice.read_text(encoding="utf-8"):
            notice.unlink()
            print(f"unattended-run: run {tag} ended; its stall notice is removed", file=out)
    except OSError as exc:
        print(f"unattended-run: the stall notice of run {tag} could not be removed ({exc})", file=out)
        if strict:
            raise


def _record_end(root: Path, tag: str, reason: str, now: float, out, writer: str | None = None,
                writer_model: str | None = None) -> None:
    """Record a run's end where the heartbeat would have: health says not alive, the run's stall notice is removed
    strictly, and heartbeat state holds the end record. Raises OSError when any step fails so callers keep the marker."""
    state = read_state(root, tag)
    rec_writer = writer if writer is not None else state.get("writer")
    rec_model = writer_model if writer_model is not None else state.get("writer_model")
    state.update(
        writer=rec_writer,
        writer_model=rec_model,
        ended={"reason": reason, "at": _iso(now), "writer": rec_writer, "writer_model": rec_model},
        alive=False,
    )
    # The state last: its end record says the whole record landed, which is what a heartbeat left to finish it reads.
    lib.write_atomic(root / HEALTH, json.dumps(health_of(state, now), indent=2) + "\n")
    remove_own_notice(root, tag, out, strict=True)
    lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")


def record_stop(root: Path, tag: str, now: float, out, writer: str | None = None,
                writer_model: str | None = None) -> None:
    """The operator's stop, recorded where the heartbeat would have: the run's state says it ended, its health says it
    is not alive and its stall notice goes (the heartbeat was stopped first, so it cannot). Raises OSError when any of
    it fails, so `stop` keeps the run's marker and a second stop records it."""
    _record_end(root, tag, STOP_REASON, now, out, writer=writer, writer_model=writer_model)


def heartbeat(root: Path, once: bool = False, clock=time.time, sleep=time.sleep, out=None) -> int:
    """Tick every tick_seconds until the run is over. The state is read back from its file on every tick (a heartbeat
    started again carries it on) and kept in memory while a write fails; it writes that file, the health file and the
    stall notice, and nothing else. A tick
    that fails (tmux, the guard, the disk, a profile edited mid-run) is recorded and tried again: supervision of a live
    run never ends on an error. `--once` exits 1 on such a failure. A run's ended record whose write fails is kept and
    written again every tick until it lands (under `--once` too), and the heartbeat stops only then and only once the
    marker reads as absent; a run the operator starts meanwhile is supervised instead. With no run to supervise, the
    heartbeat writes nothing, so the last run's record stays as it was."""
    out = out or sys.stdout
    unsaved, pending, seconds, tag = None, False, FALLBACK_TICK_SECONDS, None
    while True:
        marker, problem = read_marker(root)
        if pending and marker is not None:
            print(f"heartbeat: run {unsaved['session']} ended ({unsaved['ended']['reason']}) and its record could not "
                  "be written; the operator's new run is supervised now", file=out)
            unsaved, pending = None, False
        if marker is None and not problem and not pending:
            stopped = handoff_pending(root)
            if not stopped:
                print("heartbeat: no run marker; the heartbeat stops", file=out)
                return FINISHED
            # `stop` ended this run but could not record it: the heartbeat does, until it lands.
            unsaved, pending, tag = read_state(root, stopped), True, stopped
            rec_writer = _tmux_session_env(STOPPED_WRITER) or unsaved.get("writer")
            rec_model = _tmux_session_env(STOPPED_MODEL) or unsaved.get("writer_model")
            unsaved.update(
                writer=rec_writer,
                writer_model=rec_model,
                ended={"reason": STOP_REASON, "at": _iso(clock()), "writer": rec_writer, "writer_model": rec_model},
                alive=False,
            )
            print(f"heartbeat: run {stopped} was stopped by the operator; recording its end", file=out)
        written = None
        if pending:
            # The run is over and its record is still in memory: only the write is left. While the marker cannot be
            # read, a run the operator started may be behind it, so the heartbeat does not stop yet.
            code = 0 if problem else FINISHED
        else:
            # An unreadable marker keeps the run's own state (the last tag seen, or the one the state file names): it
            # is the same run until the marker says otherwise.
            if marker:
                tag = marker["session"]
            elif problem:
                tag = tag or (read_json(root / HEARTBEAT_STATE) or {}).get("session")
            else:
                tag = None
            state = unsaved if unsaved and unsaved.get("session") == tag else read_state(root, tag)
            try:
                code = tick(root, clock(), state, out)
            except (RunError, lib.ProfileError, lib.LaunchError, OSError, subprocess.SubprocessError) as exc:
                code = 1 if once else 0
                state["last_error"] = f"the tick failed ({type(exc).__name__}: {exc}); tried again next tick"
                print(f"heartbeat: {state['last_error']}", file=out)
            unsaved = state
        try:
            # Under the launch lock, and only while the marker still names this state's run (or the state is the
            # heartbeat's own ended run): a tick that saw the run alive must not write over the record `stop` made
            # meanwhile (reconciliation 3 of D02 T02 §8).
            with lib.launch_lock(root):
                current, unreadable = read_marker(root)
                own = bool(unsaved.get("ended")) or bool(current and current["session"] == unsaved.get("session"))
                if unreadable and not own:
                    raise lib.LaunchError(f"{unreadable}; written next tick")
                if own:
                    _merge_persisted_agy_state(root, unsaved)
                    lib.write_atomic(root / HEARTBEAT_STATE, json.dumps(unsaved, indent=2) + "\n")
                    written = HEALTH
                    lib.write_atomic(root / HEALTH, json.dumps(health_of(unsaved, clock()), indent=2) + "\n")
                    if code == FINISHED and unsaved.get("ended"):
                        written = NEEDS_OPERATOR
                        remove_own_notice(root, unsaved["session"], out, strict=True)  # the end is whole only then
                else:
                    print(f"heartbeat: run {unsaved.get('session')} is no longer the marked run; its records are "
                          "the operator's now, and this tick's are not written", file=out)
            unsaved, pending = None, False
        except lib.LaunchError as exc:  # another launch or a stop holds the lock: the state waits in memory
            pending = (pending or code == FINISHED) and bool(unsaved.get("ended"))
            print(f"heartbeat: {exc}; the state is written next tick", file=out)
        except OSError as exc:  # a full or failing disk must not end the supervision of the run, or lose its end
            failed = written or HEARTBEAT_STATE
            unsaved["last_error"] = f"{failed} could not be written or removed ({exc}); tried again next tick"
            pending = (pending or code == FINISHED) and bool(unsaved.get("ended"))
            print(f"heartbeat: {failed} could not be written ({exc.strerror or exc}); kept in memory"
                  + ("; written again next tick" if pending else ""), file=out)
        if not pending and (once or code == FINISHED):
            # A stop may have handed its end over while this tick ran (it found no marker): take it before stopping
            # (reconciliation 4 of D02 T02 §8).
            if code != FINISHED or not handoff_pending(root):
                return code
        try:
            seconds = lib.load_profile(root)["tick_seconds"]
        except lib.ProfileError as exc:
            print(f"heartbeat: {exc}; the last tick of {seconds}s is kept", file=out or sys.stdout)
        sleep(seconds)


def _end_finished_guard(root: Path, guard: dict | None, out) -> None:
    """Remove an already-identified guard left behind by an interrupted `campaign_guard.py end`, without re-reading
    the guard through `read_json` (which would turn a transient I/O error into None and drop the guard) and without
    deleting `ENDED` (which `campaign_guard.py end` preserves under its lock). Passing `run_id` ensures a replacement
    guard acquired for another run id is never ended."""
    if not guard:
        return
    owner = str(guard.get("session_id"))
    done = _end_guard(root, owner, run_id=guard.get("run_id"))
    said = (done.stdout or done.stderr).strip()[-300:]
    if done.returncode != 0:
        raise RunError(f"the ended run's guard (session {owner}) could not be ended ({said}); nothing was "
                       f"started, and {MARKER} still names that run")
    print(f"start: the ended run's interrupted guard ended: {said}", file=out)


def _end_old_guard(root: Path, old: dict, out) -> None:
    """A fresh session cannot take the crashed run's guard, so the launcher ends it, as the operator would, with the
    guard's own session id. If it cannot, nothing fresh starts: the marker still names the crashed run."""
    guard = owned_guard(root, old)
    if guard:
        owner = str(guard.get("session_id"))
        done = _end_guard(root, owner)
        said = (done.stdout or done.stderr).strip()[-300:]
        if done.returncode != 0:
            raise RunError(f"the crashed run's guard (session {owner}) could not be ended ({said}); nothing was "
                           f"started, and {MARKER} still names that run")
        # The guard's end record says how a run's own agent ended it; this end is the launcher's, so its record goes,
        # or a heartbeat would read a recovery that failed as a run that finished.
        ended = read_json(root / ENDED)
        if ended and ended.get("run_id") == guard.get("run_id") and ended.get("reason") == "operator-stop":
            (root / ENDED).unlink(missing_ok=True)
        print(f"start: the crashed run's guard ended: {said}", file=out)


def _end_guard(root: Path, session: str, run_id: str | None = None) -> subprocess.CompletedProcess:
    argv = [sys.executable, str(HERE / "campaign_guard.py"), "end", "--session", session,
            "--reason", "operator-stop", "--root", str(root)]
    if run_id:
        argv += ["--run-id", str(run_id)]
    return subprocess.run(argv, capture_output=True, text=True, timeout=120, creationflags=lib.windowless())


def status(root: Path, out=None) -> int:
    out = out or sys.stdout
    profile = lib.load_profile(root, strict_model=False)
    marker, problem = read_marker(root)
    run_session, heartbeat = (marker["tmux_session"], marker["heartbeat_session"]) if marker else names(profile)

    def state(name):
        live = run_alive(marker, name) if marker else _alive(name)
        return "unknown (tmux could not be asked)" if live is None else "live" if live else "stopped"
    print(f"run: {state(run_session)} (tmux session {run_session})", file=out)
    print(f"marker: {problem}" if problem else f"marker: {'present' if marker else 'none'}", file=out)
    print(f"session: {marker['session'] if marker else 'none'}", file=out)
    print(f"started: {marker['started'] if marker else 'never'}", file=out)
    beat = read_json(root / HEARTBEAT_STATE)
    health = read_json(root / HEALTH)
    if marker:
        rec_writer, rec_model = marker.get("writer"), marker.get("writer_model")
    elif beat:
        rec_writer, rec_model = beat.get("writer"), beat.get("writer_model")
    elif health:
        rec_writer, rec_model = health.get("writer"), health.get("writer_model")
    else:
        rec_writer, rec_model = None, None
    print(f"writer: {rec_writer or 'none'}", file=out)
    print(f"writer_model: {rec_model or 'none'}", file=out)
    print(f"heartbeat: {state(heartbeat)} (tmux session {heartbeat})", file=out)
    guard = read_json(root / GUARD)
    print(f"guard: phase {guard.get('phase')}, run {guard.get('run_id')}, session {guard.get('session_id')}"
          if guard else "guard: none", file=out)
    print(f"heartbeat state: {json.dumps(beat, sort_keys=True)}" if beat else "heartbeat state: none", file=out)
    nudges = (beat or {}).get("stall_nudges") or []
    ep = (beat or {}).get("agy_stall_episode")
    if nudges or (isinstance(ep, dict) and ep.get("status") in ("attempted", "partial", "failed")):
        extra = ""
        if isinstance(ep, dict) and ep.get("status") in ("attempted", "partial", "failed"):
            extra = f" (latest episode {ep.get('id')}: {ep.get('status')})"
        print(f"stall nudges: {len(nudges)}{extra}", file=out)
    print(f"health: {json.dumps(health, sort_keys=True)}" if health else "health: none", file=out)
    try:
        notice = (root / NEEDS_OPERATOR).read_text(encoding="utf-8")
    except FileNotFoundError:
        notice = None
    except OSError as exc:
        notice = f"{NEEDS_OPERATOR} cannot be read ({exc})"
    print(f"needs operator:\n{notice.rstrip()}" if notice else "needs operator: no", file=out)
    if not os.environ.get(REMOTE):  # the links and their record are on the machine that asked, which adds this line
        print(f"shortcuts: {shortcut_state(root)}", file=out)
    return 0


def link_command(kind) -> str | None:
    """The command a Windows link of `kind` (a runner, `watch` or `stop`) runs now, or None for a kind there is none."""
    if kind == "watch":
        return watch_command()
    if kind == "stop":
        return stop_command()
    return start_command(kind) if kind in lib.AGENTS else None


# The shape of a shortcut record, exactly as unattended-shortcut.ps1's Save-Sets writes it: every key in its own case,
# every value non-empty text, a list holding items of its one element's shape (D02 T02 §12; the script holds the same).
SHORTCUT_RECORD_SHAPE = {"sets": [{"written": "", "links": [{"label": "", "kind": "", "command": ""}],
                                 "args": {"Distro": "", "Icon": "", "Project": "", "ShortcutDir": "", "IconDir": ""}}]}


def fits_shape(value, shape) -> bool:
    if isinstance(shape, dict):
        return isinstance(value, dict) and all(key in value and fits_shape(value[key], part)
                                               for key, part in shape.items())
    if isinstance(shape, list):
        return isinstance(value, list) and all(fits_shape(item, shape[0]) for item in value)
    return isinstance(value, str) and bool(value)


def unique_keys(pairs):
    """An object of a shortcut record, refused when a key repeats (in any case): PowerShell refuses such a file."""
    keys = [key.lower() for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("a key repeats")
    return dict(pairs)


def _no_constant(name):
    """NaN and Infinity, which Python's json takes and strict JSON does not."""
    raise ValueError(f"{name} is not JSON")


def shortcut_sets(text: str) -> list | None:
    """The sets of a shortcut record, read by its shape (SHORTCUT_RECORD_SHAPE). None for anything else (empty, blank,
    `null`, a list, a key in another case, a field missing or of another type): a damaged record, never an empty one."""
    try:
        data = json.loads(text, object_pairs_hook=unique_keys, parse_constant=_no_constant) if text.strip() else None
    except ValueError:
        return None
    return data["sets"] if fits_shape(data, SHORTCUT_RECORD_SHAPE) else None


SHORTCUT_DAMAGED, SHORTCUT_BUSY = 3, 4  # `shortcut-record`'s exits: the file is not a record; it cannot be opened now


def read_shortcut_record(path: Path) -> tuple[list | None, str, int]:
    """(sets, why, exit): the record's sets, read from its bytes as one reader for every caller (status here, and
    unattended-shortcut.ps1 through `shortcut-record`): strict UTF-8 (a byte order mark allowed), strict JSON, the
    writer's shape. No file is no sets. A file that is not such a record is (None, why, SHORTCUT_DAMAGED), and one
    that cannot be opened now (another program holds it) is (None, why, SHORTCUT_BUSY): it may be sound, so it is
    never taken as damaged (D02 T02 §12: reconciliations 1, 7, 9 to 14)."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return [], "", 0
    except OSError as exc:
        return None, f"it cannot be opened now ({exc.strerror or exc})", SHORTCUT_BUSY
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return None, f"it is not UTF-8 ({exc.reason} at byte {exc.start})", SHORTCUT_DAMAGED
    sets = shortcut_sets(text)
    if sets is None:
        return None, "it is not a record of sets as unattended-shortcut.ps1 writes them", SHORTCUT_DAMAGED
    return sets, "", 0


def shortcut_record(path: Path, out=None) -> int:
    """`shortcut-record <file>`: the record's sets as JSON on one line (exit 0), or why it cannot be read: exit 3 for
    a file that is not a record, 4 for one that cannot be opened now. For unattended-shortcut.ps1, so the script and
    status read a record with one reader."""
    out = out or sys.stdout
    sets, why, code = read_shortcut_record(path)
    if sets is None:
        print(why, file=out)
        return code
    print(json.dumps({"sets": sets}), file=out)  # ASCII only (ensure_ascii), whatever the console's code page
    return 0


def shortcut_state(root: Path) -> str:
    """What `status` says of the Windows links unattended-shortcut.ps1 recorded, one set per desktop folder: none,
    current, or each one whose command is no longer the current one (a kit update changed it after it was written),
    with the re-run. It reads the record, not the links (which only Windows can read: `-Check` does)."""
    path = root / SHORTCUTS
    if not path.exists():
        return "none recorded"
    sets, why, code = read_shortcut_record(path)
    if code == SHORTCUT_BUSY:
        return f"{SHORTCUTS} cannot be read ({why}); look again once nothing holds it"
    if sets is None:
        return f"{SHORTCUTS} cannot be read ({why}); move it aside and run {SHORTCUT_WRITE} on Windows"
    links = [(entry, link) for entry in sets for link in entry["links"]]
    if not links:
        return f"{SHORTCUTS} names no links; run {REFRESH} on Windows"
    stale = []
    for entry, link in links:
        kind = link.get("kind") if isinstance(link, dict) else None
        command = link_command(kind)
        if command is not None and link.get("command") == command:
            continue
        label = str(link.get("label")) if isinstance(link, dict) else repr(link)
        folder = (entry.get("args") or {}).get("ShortcutDir")
        stale.append(f"{label} (in {folder}, written {entry.get('written')})" if len(sets) > 1 else label)
    written = ", ".join(str(entry.get("written")) for entry in sets)
    if stale:
        return (f"stale: {', '.join(stale)}: recorded before the current commands; run {REFRESH} on Windows"
                + (" with -ShortcutDir for each folder" if len(sets) > 1 else f" (written {written})"))
    return (f"current as recorded ({len(links)} written {written}; pwsh scripts/unattended-shortcut.ps1 -Check "
            "reads the links themselves)")


class Unfailing:
    """A stream that drops what it cannot write (a closed terminal, a broken pipe) instead of raising."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text: str) -> int:
        try:
            return self.stream.write(text)
        except (OSError, ValueError):
            return len(text)

    def flush(self) -> None:
        try:
            self.stream.flush()
        except (OSError, ValueError):
            pass


def attach_command(run_session: str, watch: bool) -> list[str]:
    return lib.tmux_command("attach-session", *(["-r"] if watch else []), "-t", f"={run_session}")


def attach(root: Path, watch: bool) -> int:
    marker, _ = read_marker(root)
    run_session = marker["tmux_session"] if marker else names(lib.load_profile(root))[0]
    if (run_alive(marker) if marker else _alive(run_session)) is not True:
        raise RunError(f"tmux session {run_session} is not running on this kit's tmux server")
    argv = attach_command(run_session, watch)
    os.execvp(argv[0], argv)
    return 0  # not reached: the launcher becomes the tmux client


def stop(root: Path, out=None) -> int:
    out = out or sys.stdout
    if os.environ.get(INSIDE) == "1":
        print(f"stop: refused inside the run ({INSIDE}=1): a run does not stop itself; stop it from a terminal",
              file=out)
        return 2
    profile = lib.load_profile(root, strict_model=False)
    with lib.launch_lock(root, wait=STOP_LOCK_WAIT_SECONDS):
        marker, problem = read_marker(root)
        if problem:
            print(f"stop: {problem}; stopping the profile's sessions", file=out)
        run_session, heartbeat = (marker["tmux_session"], marker["heartbeat_session"]) if marker else names(profile)
        session = marker["session"] if marker else None
        same_server = not marker or marker.get("tmux_socket") == lib.tmux_socket_path()
        run_state, run_ref, run_reason = ("absent", None, None)
        hb_state, hb_ref, hb_reason = ("absent", None, None)
        if same_server:
            run_state, run_ref, run_reason = _check_session_ownership(run_session, root, marker=marker, role="run")
            hb_state, hb_ref, hb_reason = _check_session_ownership(heartbeat, root, marker=marker, role="heartbeat")
            if run_state == "refused":
                print(f"stop: refused: {run_reason}", file=out)
                if hb_state == "refused":
                    print(f"stop: refused: {hb_reason}", file=out)
                return 1
            if hb_state == "refused":
                print(f"stop: refused to touch heartbeat session: {hb_reason}", file=out)
        guard = read_json(root / GUARD)
        mine = owned_guard(root, marker)
        guard_failed = False
        if mine:
            done = _end_guard(root, str(mine.get("session_id")))
            guard_failed = done.returncode != 0
            print(f"stop: guard {'not ended' if guard_failed else 'ended'}: "
                  f"{(done.stdout or done.stderr).strip()[-300:]}", file=out)
        elif guard:
            print(f"stop: the guard belongs to session {guard.get('session_id')}, not this run's; left in place",
                  file=out)
        run_kill_failed = False
        hb_kill_failed = False
        if same_server:
            if session and hb_state == "owned" and hb_ref:
                # Said first, in tmux's memory (metadata before STOPPED): if this stop cannot record the end, the
                # heartbeat that stays records it with full writer/model attribution.
                _publish_stopped_env(hb_ref, session,
                                     writer=marker.get("writer") if marker else None,
                                     model=marker.get("writer_model") if marker else None)
            if run_state == "owned" and run_ref:
                if not _tmux_guarded_kill(run_ref, run_session, out):
                    run_kill_failed = True
            if not session and hb_state == "owned" and hb_ref:
                if not _tmux_guarded_kill(hb_ref, heartbeat, out):
                    hb_kill_failed = True
        left = end_run_processes(session, None, marker=marker) if marker else []
        if run_kill_failed:
            print(f"stop: tmux session {run_session} could not be killed; {MARKER} and the claim are kept", file=out)
            return 1
        if left:
            print(f"stop: processes {describe(left)} are still running after SIGKILL; {MARKER} and the claim are kept",
                  file=out)
            return 1
        if guard_failed:
            print(f"stop: the run's guard was not ended; {MARKER} and the claim are kept, so a second stop can "
                  "end it", file=out)
            return 1
        recorded = True
        if session:
            deadline = time.monotonic() + STOP_RECORD_SECONDS
            while True:
                try:
                    record_stop(root, session, time.time(), out,
                                writer=marker.get("writer") if marker else None,
                                writer_model=marker.get("writer_model") if marker else None)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        recorded, failure = False, exc
                        break
                    time.sleep(1)
            if recorded:
                print(f"stop: claim {lib.clear_claim(root, session, lock_held=True)}", file=out)
        if recorded:
            if marker or (hb_state != "refused" and not hb_kill_failed):
                # The marker goes once the stop is recorded (or unmarked cleanup had no refused/failed heartbeat).
                (root / MARKER).unlink(missing_ok=True)
            if same_server and session and hb_state == "owned" and hb_ref:
                if not _tmux_guarded_kill(hb_ref, heartbeat, out):
                    hb_kill_failed = True
        else:
            # The heartbeat owns the end it could not record: it keeps trying until the disk takes it, then stops.
            handed = _launch_heartbeat(root, heartbeat, out, stopped=session,
                                       stopped_writer=marker.get("writer") if marker else None,
                                       stopped_model=marker.get("writer_model") if marker else None,
                                       marker=marker)
            if not handed:
                print(f"stop: the run's end could not be recorded in {STOP_RECORD_SECONDS}s ({failure}), and "
                      f"heartbeat handoff was refused; {MARKER} and the claim are kept for retry", file=out)
                return 1
            print(f"stop: claim {lib.clear_claim(root, session, lock_held=True)}", file=out)
            (root / MARKER).unlink(missing_ok=True)
            print(f"stop: the run's end could not be recorded in {STOP_RECORD_SECONDS}s ({failure}); the heartbeat "
                  f"(tmux session {heartbeat}) records it once the disk takes it", file=out)
        if hb_kill_failed:
            print(f"stop: completed local cleanup for {session or 'unmarked checkout'}, but failed to kill "
                  f"heartbeat session {heartbeat}", file=out)
            return 1
        if hb_state == "refused":
            print(f"stop: completed local cleanup for {session or 'unmarked checkout'}, but left foreign/unverified "
                  f"heartbeat session {heartbeat} untouched", file=out)
            return 1
    if marker:
        print(f"stop: run {session} (writer {marker.get('writer')}, model {marker.get('writer_model')}) stopped",
              file=out)
    else:
        print(f"stop: run {session or 'with no marker'} stopped", file=out)
    return 0


# The desktop entries `shortcut` writes (D02 T02 §10), one per runner: the name each runner's launcher carries.
RUNNER_LABEL = {"claude": "Claude", "codex": "Codex", "agy": "Gemini"}
DESKTOP_MARK = "X-Conclave-Project"


# A window whose run failed waits for Enter so that the reason can be read, and closes by itself after 10 minutes, so
# that nobody finds a desk full of dead windows. The wait ends well either way: Windows Terminal keeps the tab of a
# command that failed. A refused start's reason stays in START_FAILED.
CLOSES = "Press Enter to close. It closes by itself in 10 minutes."
WAIT = "read -r -t 600 _ || true"
START_FAILED = "build/unattended-start-failed.txt"


def keep_start_failure(root: Path, why: str) -> None:
    """The reason a start was refused, where it can be read after its window closed. A folder that cannot be written
    (a drive gone, a full disk) leaves the printed reason alone."""
    try:
        (root / START_FAILED).parent.mkdir(exist_ok=True)
        lib.write_atomic(root / START_FAILED, f"{time.strftime('%Y-%m-%d %H:%M:%S')} {why}\n")
    except OSError:
        pass


def forget_start_failure(root: Path) -> None:
    """A new start: the reason of an older refusal goes. One that cannot be removed never holds the start up."""
    try:
        (root / START_FAILED).unlink(missing_ok=True)
    except OSError:
        pass


def start_command(agent: str) -> str:
    """The shell command every launcher of the run runs in the project (the Linux entry here, the Windows shortcut
    through wsl.exe): start the run on `agent`, then attach to it with keyboard and mouse (a run already going is
    just attached, its start refused); when there is no run to attach to, say so and wait for Enter."""
    return (f"python3 scripts/unattended-run.py start --agent {agent}; "
            "python3 scripts/unattended-run.py attach || "
            f"{{ echo 'The run did not start: the reason is above. {CLOSES}'; {WAIT}; }}")


def watch_command() -> str:
    """The shell command the Windows "Watch run" shortcut runs in the project: attach with keyboard and mouse (detach
    with Ctrl-b d, and the window closes); when there is no run to watch, say so and wait for Enter."""
    return ("python3 scripts/unattended-run.py attach || "
            f"{{ echo 'There is no run to watch: the reason is above. {CLOSES}'; {WAIT}; }}")


def stop_command() -> str:
    """The shell command the Windows "Stop run" shortcut runs in the project: ask first, stop only on `y`, and keep
    the outcome on screen until Enter."""
    # No double quote: the Windows command line between PowerShell and wsl.exe strips them.
    return ("read -r -p 'Stop the unattended run? Type y and press Enter: ' answer; "
            "case $answer in y) python3 scripts/unattended-run.py stop;; *) echo 'Not stopped.';; esac; "
            f"echo '{CLOSES}'; {WAIT}")


def desktop_entry(root: Path, profile: dict, agent: str) -> str:
    """A desktop entry that opens a terminal in the project and starts the run on `agent`; on a failure it says so and
    waits for Enter, so the reason stays on screen. The project path is the entry's `Path`, never part of `Exec`,
    so no character in it needs quoting."""
    label = f"{profile['name']} {RUNNER_LABEL[agent]} campaign"
    command = start_command(agent)
    return ("[Desktop Entry]\nType=Application\n"
            f"Name={label}\nComment=Start the {profile['name']} unattended run on {RUNNER_LABEL[agent]}\n"
            f"Path={root}\nExec=bash -lc \"{command}\"\nTerminal=true\n{DESKTOP_MARK}={root}\n")


def shortcut(root: Path, agent: str | None, folder: Path | None, remove: bool, out=None) -> int:
    """Write the project's desktop entry for `agent` (the profile's own by default), or with `remove` delete every
    entry this project wrote, found by its mark whatever the profile now says."""
    out = out or sys.stdout
    folder = folder or Path.home() / ".local" / "share" / "applications"
    if remove:
        removed = 0
        for path in sorted(folder.glob("*-campaign.desktop")) if folder.is_dir() else []:
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if f"\n{DESKTOP_MARK}={root}\n" in text:
                path.unlink()
                removed += 1
                print(f"shortcut: removed {path}", file=out)
        print(f"shortcut: {removed} entr{'y' if removed == 1 else 'ies'} of {root} removed", file=out)
        return 0
    try:
        profile = lib.runner(lib.load_profile(root), agent)
    except lib.ProfileError as exc:
        raise UsageError(str(exc)) from None
    path = folder / f"{profile['name']}-{profile['agent']}-campaign.desktop"
    lib.write_atomic(path, desktop_entry(root, profile, profile["agent"]))
    print(f"shortcut: wrote {path}", file=out)
    return 0


def _ship_limit(text: str) -> int:
    """`--ships N`: a whole number above 0."""
    if not re.fullmatch(r"[0-9]+", text or "") or int(text) <= 0:
        raise argparse.ArgumentTypeError(f"must be a whole number above 0, got {text!r}")
    return int(text)


def run_host(root: Path) -> tuple[str, str] | None:
    """(ssh destination, folder there) when this project's runs live on another machine: `[unattended] host` in
    .conclave/local.toml, and `root` when the folder there has another path. None when they live here. The setting is
    this machine's own (git ignores the file), so the machine it names has none and runs them itself."""
    if os.environ.get(REMOTE):
        return None
    path = root / LOCAL_SETTINGS
    try:
        import tomllib
        table = tomllib.loads(path.read_text(encoding="utf-8")).get("unattended")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise UsageError(f"{LOCAL_SETTINGS} cannot be read ({exc}), so where the run lives is unknown") from None
    if table is None:
        return None
    host = table.get("host") if isinstance(table, dict) else table
    if host is None:
        return None
    folder = table.get("root", str(root)) if isinstance(table, dict) else None
    # A leading dash would be read by ssh as an option.
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9_][\w.@-]*", host):
        raise UsageError(f"{LOCAL_SETTINGS}: [unattended] host is not an ssh destination such as \"me@server\"")
    if not isinstance(folder, str) or not folder.startswith("/"):
        raise UsageError(f"{LOCAL_SETTINGS}: [unattended] root is not a full path on {host}")
    return host, folder


def unsent(root: Path) -> str | None:
    """The work in this checkout that a run on another machine would not have, None when there is none or git cannot
    say: the start goes on either way."""
    def lines(*args: str) -> int:
        try:
            done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30,
                                  creationflags=lib.windowless())
        except (OSError, subprocess.TimeoutExpired):
            return 0
        return len(done.stdout.splitlines()) if done.returncode == 0 else 0

    commits, files = lines("rev-list", "@{upstream}..HEAD"), lines("status", "--porcelain")
    return f"{commits} commit(s) not pushed and {files} file(s) not committed" if commits or files else None


def send(root: Path, host: str, folder: str, command: str, argv: list[str]) -> int:
    """Run one of the operator's commands on the machine the run lives on, in its own terminal, and return its exit
    code."""
    if command == "start":
        task = os.environ.get(AUTOMATION)
        if task:
            raise UsageError(f"start refused: it came from the scheduled task {task} ({AUTOMATION} is set), and a run "
                             "starts only when its operator starts it")
        if (root / MARKER).exists():
            raise UsageError(f"start refused: a run is still marked on this machine ({MARKER}), and this project's runs "
                             f"live on {host}: stop it here first, with {REMOTE}=1 before the stop command")
        if left := unsent(root):
            print(f"unattended-run: this machine's copy has {left}: the run on {host} works without them",
                  file=sys.stderr, flush=True)
    if command == "stop" and os.environ.get(INSIDE) == "1":
        raise UsageError(f"stop refused inside the run ({INSIDE}=1): a run does not stop itself")
    script = f"cd {shlex.quote(folder)} && {REMOTE}=1 exec python3 scripts/unattended-run.py {shlex.join(argv)}"
    terminal = ["-t"] if sys.stdin is not None and sys.stdin.isatty() else []
    # The alive messages end a connection that died without a word, after a minute.
    code = subprocess.run(["ssh", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
                           *terminal, host, f"bash -lc {shlex.quote(script)}"], creationflags=lib.windowless()).returncode
    if code == 255:  # ssh's own failure, never the launcher's
        why = f"{host} could not be reached, or the connection to it was lost; a run there goes on without it"
        print(f"unattended-run: {why}", file=sys.stderr)
        if command == "start":
            keep_start_failure(root, why)
    elif command == "status":
        print(f"host: {host} ({folder})\nshortcuts: {shortcut_state(root)}", flush=True)
    return code


def build_parser() -> argparse.ArgumentParser:
    """The launcher's command line, which docs/unattended-run.md's examples are checked against."""
    parser = argparse.ArgumentParser(description="Start, show, attach to and stop an unattended agent run.")
    parser.add_argument("--root", default=str(HERE.parent), help="the repository (default: this script's)")
    sub = parser.add_subparsers(dest="command", required=True)
    start_parser = sub.add_parser("start")
    start_parser.add_argument("--no-heartbeat", action="store_true", help="start the run without its heartbeat")
    start_parser.add_argument("--agent", choices=lib.AGENTS,
                              help="start the run on this agent: the profile's own, or one of its runners")
    start_parser.add_argument("--ships", type=_ship_limit, metavar="N",
                              help="end the run once it has shipped N sections (the heartbeat enforces it)")
    sub.add_parser("status")
    attach_parser = sub.add_parser("attach")
    attach_parser.add_argument("--watch", action="store_true",
                               help="attach read-only: no typing into the run and no scrolling its history")
    sub.add_parser("stop")
    shortcut_parser = sub.add_parser("shortcut")
    shortcut_parser.add_argument("--agent", choices=lib.AGENTS, help="the runner (default: the profile's own agent)")
    shortcut_parser.add_argument("--dir", help="where to write it (default: ~/.local/share/applications)")
    shortcut_parser.add_argument("--remove", action="store_true", help="remove this project's entries")
    record_parser = sub.add_parser("shortcut-record", help="read the Windows links' record (for the shortcut script)")
    record_parser.add_argument("file")
    beat_parser = sub.add_parser("heartbeat")
    beat_parser.add_argument("--once", action="store_true", help="one tick, then exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "shortcut-record":  # the one command Windows runs: the shortcut script's reader
        return shortcut_record(Path(args.file))
    if os.name == "nt":
        print("unattended-run: the run lives in tmux, on Linux and in WSL: run this in WSL", file=sys.stderr)
        return 1
    root = Path(args.root).resolve()
    if args.command == "start":
        forget_start_failure(root)
    try:
        if args.command in ("start", "status", "attach", "stop") and (away := run_host(root)):
            words = sys.argv[1:] if argv is None else list(argv)
            return send(root, *away, args.command, words[words.index(args.command):])
        if args.command == "start":
            return start(root, supervise=not args.no_heartbeat, ships=args.ships, agent=args.agent,
                         argv=sys.argv[1:] if argv is None else list(argv))
        if args.command == "status":
            return status(root)
        if args.command == "attach":
            return attach(root, args.watch)
        if args.command == "heartbeat":
            return heartbeat(root, once=args.once)
        if args.command == "shortcut":
            return shortcut(root, args.agent, Path(args.dir).resolve() if args.dir else None, args.remove)
        # The operator's stop finishes whatever happens to its window: the Stop shortcut's window closed mid-stop hung
        # it up after the guard ended and before the marker went (2026-11-18), and the heartbeat finished it a tick
        # later. A hangup is ignored, and a terminal gone under a print drops the print, not the stop.
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        sys.stdout, sys.stderr = Unfailing(sys.stdout), Unfailing(sys.stderr)
        return stop(root)
    except (UsageError, RunError, lib.ProfileError, lib.LaunchError) as exc:
        print(f"unattended-run: {exc}", file=sys.stderr)
        if args.command == "start":
            keep_start_failure(root, str(exc))
        return 2 if isinstance(exc, UsageError) else 1


if __name__ == "__main__":
    sys.exit(main())
