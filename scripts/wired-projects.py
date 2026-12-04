#!/usr/bin/env python3
"""Verify that every wired project runs the installed Heliograph hook and sees stale-first, oldest-first order."""
from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

EXPECTED_VERSION = "helio 0.0.0, wiring 2"
DEFAULT_ROOTS = [
    Path.home() / "impossible",
    Path.home() / "www",
    Path.home() / "projects",
    Path("/mnt/d/GitHub"),
    Path.home() / "cadence",
]

PRUNE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "build",
    "dist",
    "target",
    "__pycache__",
    ".pytest_cache",
    "vendor",
    ".cache",
    "lost+found",
}
MAX_WALK_DEPTH = 3
PR_SET_PDEATHSIG = 1

HELIO_HOOK_RE = re.compile(r"""helio["']?\s+(?:[^;&|]*\s+)?hook\s+claude(?:\s|$|[;&|])""")

_ACTIVE_CHILD_PGIDS: set[int] = set()


def _kill_active_children() -> None:
    for pgid in list(_ACTIVE_CHILD_PGIDS):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass
    _ACTIVE_CHILD_PGIDS.clear()


def _handle_termination(signum: int, _frame) -> None:
    _kill_active_children()
    raise SystemExit(128 + signum)


@dataclass
class HookRegistration:
    event: str
    command: str


@dataclass
class ProjectResult:
    path: str
    wired: str
    events: str
    version: str
    status: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status in ("ok", "deferred-to-s34")


def _child_setup(parent_pid: int, orig_mask: set[int]):
    def setup() -> None:
        os.setsid()
        try:
            ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
        except (OSError, AttributeError):
            pass
        if os.getppid() != parent_pid:
            os._exit(1)
        signal.pthread_sigmask(signal.SIG_SETMASK, orig_mask)
    return setup


def run_in_pgrp(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    timeout: float = 15.0,
) -> subprocess.CompletedProcess[str]:
    term_sigs = {signal.SIGTERM, signal.SIGINT}
    orig_mask = signal.pthread_sigmask(signal.SIG_BLOCK, term_sigs)
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            preexec_fn=_child_setup(os.getpid(), orig_mask),
        )
        _ACTIVE_CHILD_PGIDS.add(proc.pid)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, orig_mask)
    try:
        stdout, stderr = proc.communicate(input=input_text, timeout=timeout)
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        try:
            proc.communicate(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        raise
    finally:
        _ACTIVE_CHILD_PGIDS.discard(proc.pid)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def parse_helio_conf(conf_path: Path) -> tuple[str | None, str | None]:
    try:
        raw_text = conf_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"unreadable helio.conf: {exc}"
    project = None
    lane = None
    for raw in raw_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip().lower()
        v = v.strip()
        if k == "project":
            project = v
        elif k == "lane":
            lane = v
    if project and lane:
        return f"{project}/{lane}", None
    return None, "helio.conf missing project/lane"


def extract_hooks(settings_path: Path) -> tuple[list[HookRegistration], list[HookRegistration], dict[str, str], str | None]:
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], [], {}, f"malformed or unreadable settings.json: {exc}"
    if not isinstance(data, dict):
        return [], [], {}, "settings.json root is not an object"
    raw_env = data.get("env")
    settings_env: dict[str, str] = {}
    if raw_env is not None:
        if not isinstance(raw_env, dict):
            return [], [], {}, "settings.json env field is not an object"
        for k, v in raw_env.items():
            if isinstance(k, str) and isinstance(v, str):
                settings_env[k] = v
    hooks_obj = data.get("hooks")
    if hooks_obj is None:
        return [], [], settings_env, None
    if not isinstance(hooks_obj, dict):
        return [], [], settings_env, "settings.json hooks field is not an object"

    helio_hooks: list[HookRegistration] = []
    cadence_hooks: list[HookRegistration] = []
    for event, entries in hooks_obj.items():
        if not isinstance(entries, list):
            return [], [], settings_env, f"malformed hooks.{event} registration: expected list"
        for entry in entries:
            if not isinstance(entry, dict):
                return [], [], settings_env, f"malformed hooks.{event} entry: expected object"
            subhooks = entry.get("hooks")
            if not isinstance(subhooks, list):
                return [], [], settings_env, f"malformed hooks.{event}.hooks: expected list"
            for item in subhooks:
                if not isinstance(item, dict):
                    return [], [], settings_env, f"malformed hooks.{event} item: expected object"
                hook_type = item.get("type")
                cmd = item.get("command")
                if not isinstance(hook_type, str) or not hook_type:
                    return [], [], settings_env, f"malformed hooks.{event} item: missing type"
                if "command" in item and hook_type != "command":
                    return [], [], settings_env, f"malformed hooks.{event} item: command requires type=command"
                if hook_type == "command":
                    if not isinstance(cmd, str) or not cmd.strip():
                        return [], [], settings_env, f"malformed hooks.{event} command: expected non-empty string"
                    if HELIO_HOOK_RE.search(cmd) or "heliograph_inbox.py" in cmd:
                        helio_hooks.append(HookRegistration(event=str(event), command=cmd))
                    elif "cadence inbox --hook" in cmd:
                        cadence_hooks.append(HookRegistration(event=str(event), command=cmd))
    return helio_hooks, cadence_hooks, settings_env, None


def clean_probe_env(store_dir: Path, project_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    for var in (
        "HELIO_AS",
        "HELIO_SESSION",
        "HELIO_DEFAULT_STORE",
        "CLAUDE_CODE_SESSION_ID",
        "CODEX_THREAD_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
    ):
        env.pop(var, None)
    env["HELIO_STORE"] = str(store_dir)
    env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    return env


def _expand_vars(token: str, project_dir: Path, env: dict[str, str]) -> str:
    out = token.replace("${CLAUDE_PROJECT_DIR:-.}", str(project_dir))
    out = out.replace("$CLAUDE_PROJECT_DIR", str(project_dir))
    out = out.replace("${PATH}", env.get("PATH", "")).replace("$PATH", env.get("PATH", ""))
    return out


def _tokenize_command(cmd: str) -> tuple[list[list[str]] | None, bool, str | None]:
    if "\n" in cmd or "\r" in cmd:
        return None, True, "multiline hook command is unsupported"
    if "`" in cmd or "$(" in cmd:
        return None, True, "hook command uses unsupported command substitution"
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|<>()")
        lex.commenters = ""
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError as exc:
        return None, True, f"cannot parse hook command: {exc}"

    segments: list[list[str]] = []
    cur: list[str] = []
    has_operator = False
    for tok in tokens:
        if tok in (";", "&&", "||", "|", "&", "<", ">", ">>", "(", ")", "{", "}") or tok.startswith("#"):
            has_operator = True
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(tok)
    if cur:
        segments.append(cur)
    return segments, has_operator, None


def check_store_isolation(segments: list[list[str]]) -> str | None:
    for seg in segments:
        if seg and seg[0] in ("eval", "sh", "bash", "dash", "zsh"):
            return "hook uses nested shell or eval"
        for tok in seg:
            if tok == "--store" or tok.startswith("--store="):
                return "hook redirects or clears store"
            if tok in ("HELIO_STORE", "HELIO_DEFAULT_STORE"):
                return "hook redirects or clears store"
            if tok.startswith("HELIO_STORE=") or tok.startswith("HELIO_DEFAULT_STORE="):
                return "hook redirects or clears store"
    return None


def resolve_hook_executable(
    cmd: str | None,
    project_dir: Path,
    env: dict[str, str],
) -> tuple[str | None, dict[str, str], bool, list[str] | None, str | None]:
    """Return (resolved_exe, hook_env, uses_path_lookup, direct_argv_if_path_assigned, error)."""
    probe_env = env.copy()
    if cmd is None:
        exe = shutil.which("helio", path=probe_env.get("PATH"))
        return exe, probe_env, True, None, (None if exe else "helio executable not found on PATH")

    segments, has_operator, tok_err = _tokenize_command(cmd)
    if tok_err or segments is None:
        return None, probe_env, False, None, tok_err
    iso_err = check_store_isolation(segments)
    if iso_err:
        return None, probe_env, False, None, iso_err

    assigns_path = any(
        tok.startswith("PATH=")
        for seg in segments
        for tok in seg
    )
    cmd_check = cmd.replace("${CLAUDE_PROJECT_DIR:-.}", "").replace("${PATH}", "")
    if assigns_path and (
        has_operator
        or len(segments) != 1
        or any(ch in cmd_check for ch in ("#", "*", "?", "[", "]", "~", "(", ")", "{", "}", ";", "&", "|", "<", ">"))
    ):
        return None, probe_env, False, None, "hook combines inline PATH assignment with compound shell syntax"

    for seg in segments:
        idx = 0
        seg_env = probe_env.copy()
        while idx < len(seg) and "=" in seg[idx] and not seg[idx].startswith("="):
            k, v = seg[idx].split("=", 1)
            if k.isidentifier():
                seg_env[k] = _expand_vars(v, project_dir, seg_env)
                idx += 1
            else:
                break
        rest = seg[idx:]
        if not rest:
            continue
        if rest[0] == "timeout" and len(rest) >= 3:
            rest = rest[2:]
        if len(rest) == 3 and rest[1] == "hook" and rest[2] == "claude":
            exe_tok = _expand_vars(rest[0], project_dir, seg_env)
            if os.path.basename(exe_tok) != "helio":
                return None, seg_env, False, None, "cannot establish helio executable identity"
            if "/" in exe_tok:
                resolved = str((project_dir / exe_tok).resolve()) if not Path(exe_tok).is_absolute() else exe_tok
                if not Path(resolved).is_file():
                    return None, seg_env, False, None, f"helio executable missing: {resolved}"
                return resolved, seg_env, False, None, None
            exe = shutil.which(exe_tok, path=seg_env.get("PATH"))
            direct = [exe_tok, "hook", "claude"] if assigns_path else None
            return exe, seg_env, True, direct, (None if exe else "helio executable not found in hook PATH")
        if len(rest) == 2 and os.path.basename(rest[0]).startswith("python") and rest[1].endswith("heliograph_inbox.py"):
            script_path = Path(_expand_vars(rest[1], project_dir, seg_env))
            if not script_path.is_absolute():
                script_path = (project_dir / script_path).resolve()
            if not script_path.is_file():
                return None, seg_env, False, None, "heliograph_inbox.py script missing"
            exe = shutil.which("helio", path=seg_env.get("PATH"))
            direct = [rest[0], str(script_path)] if assigns_path else None
            return exe, seg_env, True, direct, (None if exe else "helio executable not found in hook PATH")

    return None, probe_env, False, None, "cannot establish helio executable identity"


def probe_version(exe: str, project_dir: Path, env: dict[str, str]) -> tuple[str, str | None]:
    try:
        proc = run_in_pgrp([exe, "version"], cwd=project_dir, env=env, timeout=10.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return "", f"helio version failed: {exc}"
    out = proc.stdout.strip()
    if proc.returncode != 0:
        err = proc.stderr.strip() or f"exit {proc.returncode}"
        return out, f"helio version exited {proc.returncode}: {err}"
    return out, None


def extract_context(stdout: str) -> str:
    text = stdout.strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return stdout
    if isinstance(parsed, dict):
        hso = parsed.get("hookSpecificOutput")
        if isinstance(hso, dict) and isinstance(hso.get("additionalContext"), str):
            return hso["additionalContext"]
        if isinstance(parsed.get("context"), str):
            return parsed["context"]
    return stdout


def seed_scratch_store(seed_helio: str, target_lane: str, env: dict[str, str]) -> tuple[tuple[str, str, str] | None, str | None]:
    try:
        init_p = run_in_pgrp([seed_helio, "init"], env=env, timeout=15.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"seed init failed: {exc}"
    if init_p.returncode != 0:
        return None, f"seed init failed ({init_p.returncode}): {init_p.stderr.strip()}"

    def send(args: list[str], body: str) -> tuple[str | None, str | None]:
        try:
            proc = run_in_pgrp([seed_helio, *args, "--as", "probe/sender"], env=env, input_text=body, timeout=15.0)
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"seed {' '.join(args)} failed: {exc}"
        if proc.returncode != 0:
            return None, f"seed {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}"
        mid = proc.stdout.strip()
        if not mid:
            return None, f"seed {' '.join(args)} returned empty id"
        return mid, None

    fresh1, err = send(["tell", target_lane, "probe older item"], "older body\n")
    if err or not fresh1:
        return None, err
    time.sleep(0.002)
    stale, err = send(["ask", target_lane, "probe overdue item", "--due", "0"], "overdue body\n")
    if err or not stale:
        return None, err
    time.sleep(0.002)
    fresh2, err = send(["tell", target_lane, "probe newer item"], "newer body\n")
    if err or not fresh2:
        return None, err
    return (fresh1, stale, fresh2), None


def verify_hook_output(stdout: str, fresh1: str, stale: str, fresh2: str) -> str | None:
    context = extract_context(stdout)
    if not context.strip():
        return "empty hook output"
    rows = [line for line in context.splitlines() if line.startswith("| ")]
    if len(rows) != 3:
        return f"expected 3 message rows, got {len(rows)}"

    row_ids: list[str] = []
    status_fields: list[str] = []
    for row in rows:
        body = row[2:].strip()
        parts = body.split("  ")
        if len(parts) < 4:
            return f"unexpected row format: {row.strip()}"
        row_ids.append(parts[0].strip())
        rest = "  ".join(parts[3:])
        status_part = rest.split(":", 1)[0]
        status_fields.append(status_part.lower())

    expected_ids = [stale, fresh1, fresh2]
    if row_ids != expected_ids:
        return f"wrong order or ids (got {row_ids}, expected {expected_ids})"
    if "stale" not in status_fields[0]:
        return f"stale row missing stale status marker: {status_fields[0]!r}"
    if "stale" in status_fields[1] or "stale" in status_fields[2]:
        return "fresh row unexpectedly marked stale"
    return None


def _make_trace_shim(tmp_dir: Path, real_exe: str, expected_store: Path, marker: Path) -> Path:
    shim_dir = tmp_dir / "trace-bin"
    shim_dir.mkdir(exist_ok=True)
    shim = shim_dir / "helio"
    shim.write_text(
        "#!/bin/sh\n"
        f"if [ \"$HELIO_STORE\" != {shlex.quote(str(expected_store))} ]; then\n"
        f"  printf 'BAD_STORE\\n' >> {shlex.quote(str(marker))}\n"
        "  exit 97\n"
        "fi\n"
        "for arg in \"$@\"; do\n"
        "  case \"$arg\" in\n"
        "    --store|--store=*)\n"
        f"      printf 'BAD_STORE\\n' >> {shlex.quote(str(marker))}\n"
        "      exit 97\n"
        "      ;;\n"
        "  esac\n"
        "done\n"
        f"printf 'CALL:%s:%s\\n' {shlex.quote(real_exe)} \"$*\" >> {shlex.quote(str(marker))}\n"
        f"exec {shlex.quote(real_exe)} \"$@\"\n",
        encoding="utf-8",
    )
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return shim_dir


def probe_project(
    project_dir: Path,
    has_conf: bool,
    helio_hooks: list[HookRegistration],
    cadence_hooks: list[HookRegistration],
    settings_env: dict[str, str],
    seed_helio: str,
    expected_version: str,
) -> ProjectResult:
    wired = "conf+hook" if (has_conf and helio_hooks) else ("hook" if helio_hooks else "conf")
    all_events = [h.event for h in helio_hooks] + [f"{h.event}:cadence" for h in cadence_hooks]
    event_names = ",".join(all_events) if all_events else "conf-default"

    if cadence_hooks:
        cad_ev = ",".join(h.event for h in cadence_hooks)
        return ProjectResult(
            str(project_dir), wired, event_names, "null", "FAIL",
            f"partial migration: {cad_ev} still uses cadence inbox --hook",
        )

    target_lane: str | None = None
    if has_conf:
        target_lane, conf_err = parse_helio_conf(project_dir / "helio.conf")
        if conf_err or not target_lane:
            return ProjectResult(str(project_dir), wired, event_names, "null", "FAIL", conf_err or "invalid helio.conf")
    elif settings_env.get("HELIO_AS"):
        target_lane = settings_env["HELIO_AS"]
    else:
        return ProjectResult(str(project_dir), wired, event_names, "null", "FAIL", "hook without helio.conf or env.HELIO_AS")

    with tempfile.TemporaryDirectory(prefix="helio-wired-probe-") as tmp:
        tmp_path = Path(tmp)
        store_dir = tmp_path / "store"
        store_dir.mkdir()
        env = clean_probe_env(store_dir, project_dir)
        for k, v in settings_env.items():
            if k not in ("HELIO_STORE", "HELIO_DEFAULT_STORE", "HELIO_AS", "HELIO_SESSION"):
                env[k] = v
        if not has_conf and settings_env.get("HELIO_AS"):
            env["HELIO_AS"] = settings_env["HELIO_AS"]

        seeded, seed_err = seed_scratch_store(seed_helio, target_lane, env)
        if seed_err or not seeded:
            return ProjectResult(str(project_dir), wired, event_names, "null", "FAIL", seed_err or "seed failed")
        fresh1, stale, fresh2 = seeded

        invocations: list[tuple[str, str | None]] = (
            [(reg.event, reg.command) for reg in helio_hooks]
            if helio_hooks
            else [("SessionStart", None)]
        )
        seen_versions: list[str] = []
        for idx, (event, cmd) in enumerate(invocations):
            exe, hook_env, uses_path, direct_argv, exe_err = resolve_hook_executable(cmd, project_dir, env)
            if exe_err or not exe:
                return ProjectResult(str(project_dir), wired, event_names, "null", "FAIL", f"{event}: {exe_err}")
            ver, ver_err = probe_version(exe, project_dir, hook_env)
            if ver_err:
                return ProjectResult(str(project_dir), wired, event_names, ver or "null", "FAIL", f"{event}: {ver_err}")
            if ver != expected_version:
                return ProjectResult(
                    str(project_dir), wired, event_names, ver or "null", "FAIL",
                    f"{event}: version mismatch (got {ver!r}, expected {expected_version!r})",
                )
            seen_versions.append(ver)

            payload = json.dumps({
                "hook_event_name": event,
                "session_id": f"wired-probe-{event}",
                "cwd": str(project_dir),
            })
            exec_env = hook_env.copy() if direct_argv is not None else env.copy()
            trace_marker: Path | None = None
            if cmd is not None and uses_path:
                trace_marker = tmp_path / f"trace-{idx}.txt"
                shim_dir = _make_trace_shim(tmp_path, exe, store_dir, trace_marker)
                exec_env["PATH"] = f"{shim_dir}:{exec_env.get('PATH', '')}"

            try:
                if direct_argv is not None:
                    proc = run_in_pgrp(direct_argv, cwd=project_dir, env=exec_env, input_text=payload, timeout=15.0)
                elif cmd is not None:
                    proc = run_in_pgrp(["sh", "-c", cmd], cwd=project_dir, env=exec_env, input_text=payload, timeout=15.0)
                else:
                    proc = run_in_pgrp([exe, "hook", "claude"], cwd=project_dir, env=hook_env, input_text=payload, timeout=15.0)
            except subprocess.TimeoutExpired:
                return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", f"{event}: hook timed out")
            except (OSError, subprocess.SubprocessError) as exc:
                return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", f"{event}: hook failed: {exc}")
            if trace_marker is not None:
                trace_lines = (
                    trace_marker.read_text(encoding="utf-8").splitlines()
                    if trace_marker.is_file()
                    else []
                )
                if "BAD_STORE" in trace_lines:
                    return ProjectResult(
                        str(project_dir), wired, event_names, ver, "FAIL",
                        f"{event}: hook redirected or cleared store at runtime",
                    )
                expected_call = f"CALL:{exe}:hook claude"
                if expected_call not in trace_lines:
                    return ProjectResult(
                        str(project_dir), wired, event_names, ver, "FAIL",
                        f"{event}: hook did not invoke resolved helio executable for hook claude",
                    )
            if proc.returncode != 0:
                return ProjectResult(
                    str(project_dir), wired, event_names, ver, "FAIL",
                    f"{event}: hook exited {proc.returncode}: {proc.stderr.strip()}",
                )
            order_err = verify_hook_output(proc.stdout, fresh1, stale, fresh2)
            if order_err:
                return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", f"{event}: {order_err}")

        return ProjectResult(str(project_dir), wired, event_names, seen_versions[0], "ok")


def walk_candidates(root: Path) -> tuple[list[Path], list[ProjectResult]]:
    candidates: list[Path] = []
    errors: list[ProjectResult] = []

    def onerror(exc: OSError) -> None:
        bad = getattr(exc, "filename", None) or str(root)
        errors.append(ProjectResult(str(bad), "root", "null", "null", "FAIL", f"cannot list folder: {exc}"))

    root_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=onerror):
        current = Path(dirpath)
        depth = len(current.parts) - root_depth
        has_conf = "helio.conf" in filenames
        has_settings = (current / ".claude" / "settings.json").exists()
        if has_conf or has_settings:
            candidates.append(current)
        if depth >= MAX_WALK_DEPTH:
            dirnames[:] = []
        else:
            dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS and not d.startswith("."))
    return candidates, errors


def discover_and_probe(roots: list[Path], seed_helio: str, expected_version: str) -> tuple[list[ProjectResult], int]:
    results: list[ProjectResult] = []
    seen_dirs: set[Path] = set()
    root_errors = 0

    for root in roots:
        if not root.exists() or not root.is_dir():
            results.append(ProjectResult(str(root), "root", "null", "null", "FAIL", "requested root missing or unreadable"))
            root_errors += 1
            continue
        candidates, walk_errs = walk_candidates(root)
        results.extend(walk_errs)
        root_errors += len(walk_errs)

        for folder in candidates:
            resolved = folder.resolve()
            if resolved in seen_dirs:
                continue
            seen_dirs.add(resolved)
            has_conf = (folder / "helio.conf").is_file()
            settings = folder / ".claude" / "settings.json"
            helio_hooks: list[HookRegistration] = []
            cadence_hooks: list[HookRegistration] = []
            settings_env: dict[str, str] = {}
            if settings.exists():
                helio_hooks, cadence_hooks, settings_env, parse_err = extract_hooks(settings)
                if parse_err:
                    results.append(ProjectResult(str(folder), "settings", "null", "null", "FAIL", parse_err))
                    continue
            if has_conf or helio_hooks:
                results.append(
                    probe_project(folder, has_conf, helio_hooks, cadence_hooks, settings_env, seed_helio, expected_version)
                )
            elif cadence_hooks:
                ev = ",".join(h.event for h in cadence_hooks)
                results.append(ProjectResult(str(folder), "cadence-hook", ev, "null", "deferred-to-s34"))

    return results, root_errors


def _read_manifest_commits(path: Path) -> tuple[str | None, str | None]:
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None
    cur = data.get("current", {}).get("commit") if isinstance(data.get("current"), dict) else None
    prev = data.get("previous", {}).get("commit") if isinstance(data.get("previous"), dict) else None
    return (cur if isinstance(cur, str) else None), (prev if isinstance(prev, str) else None)


def _probe_windows_host() -> tuple[str | None, str | None, str | None, str | None]:
    """Return (current_commit, previous_commit, win_version, error) for the active Windows user."""
    if not shutil.which("powershell.exe"):
        return None, None, None, "powershell.exe not available"
    try:
        ps = run_in_pgrp(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "$m = Join-Path $env:LOCALAPPDATA 'Heliograph\\installed.win.json'; "
                "Write-Output ('MANIFEST:' + $m); "
                "if (Test-Path $m) { Get-Content -Raw $m }",
            ],
            timeout=20.0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, None, None, f"windows manifest query failed: {exc}"
    if ps.returncode != 0:
        return None, None, None, f"windows manifest query exited {ps.returncode}"
    lines = ps.stdout.splitlines()
    json_lines: list[str] = []
    seen_header = False
    for line in lines:
        if line.startswith("MANIFEST:"):
            seen_header = True
            continue
        if seen_header:
            json_lines.append(line)
    if not json_lines:
        return None, None, None, "windows installed.win.json missing"
    try:
        data = json.loads("\n".join(json_lines))
    except json.JSONDecodeError as exc:
        return None, None, None, f"windows installed.win.json malformed: {exc}"
    cur = data.get("current", {}).get("commit") if isinstance(data.get("current"), dict) else None
    prev = data.get("previous", {}).get("commit") if isinstance(data.get("previous"), dict) else None

    try:
        ver_p = run_in_pgrp(
            ["powershell.exe", "-NoProfile", "-Command", "helio version"],
            timeout=20.0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return cur, prev, None, f"windows helio version failed: {exc}"
    win_ver = None
    for line in reversed(ver_p.stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("helio "):
            win_ver = stripped
            break
    if ver_p.returncode != 0 or not win_ver:
        return cur, prev, win_ver, "windows helio version failed"
    return cur, prev, win_ver, None


def _s32_minimum_sha() -> str | None:
    receipt = Path(__file__).resolve().parents[1] / "docs" / "reviews" / "d01-t01-s32.json"
    if not receipt.is_file():
        return None
    try:
        data = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    sha = data.get("implementation_sha")
    return sha if isinstance(sha, str) and len(sha) == 40 else None


def _is_ancestor(ancestor: str, descendant: str) -> bool:
    repo = Path(__file__).resolve().parents[1]
    proc = run_in_pgrp(["git", "-C", str(repo), "merge-base", "--is-ancestor", ancestor, descendant], timeout=10.0)
    return proc.returncode == 0


def build_report(
    results: list[ProjectResult],
    roots: list[Path],
    expected_version: str,
    seed_helio: str,
    require_host_evidence: bool,
    expect_commit: str | None = None,
    expect_previous: str | None = None,
) -> tuple[str, list[str]]:
    active = [r for r in results if r.status == "ok"]
    deferred = [r for r in results if r.status == "deferred-to-s34"]
    failed = [r for r in results if not r.ok]
    home_str = str(Path.home())
    today = datetime.date.today().isoformat()
    host_errors: list[str] = []

    wsl_manifest = Path.home() / "impossible" / "bin" / "installed.json"
    wsl_cur, wsl_prev = _read_manifest_commits(wsl_manifest)
    wsl_ver, wsl_ver_err = probe_version(seed_helio, Path.cwd(), os.environ.copy())

    win_cur = win_prev = win_ver = None
    win_err: str | None = None
    if require_host_evidence:
        win_cur, win_prev, win_ver, win_err = _probe_windows_host()
        if not wsl_cur or not wsl_prev:
            host_errors.append("WSL install manifest missing current or previous commit")
        if wsl_ver_err or wsl_ver != expected_version:
            host_errors.append(f"WSL helio version mismatch: {wsl_ver!r}")
        if win_err or not win_cur or not win_prev:
            host_errors.append(win_err or "Windows install manifest missing current or previous commit")
        if win_ver != expected_version:
            host_errors.append(f"Windows helio version mismatch: {win_ver!r}")
        if wsl_cur and win_cur and wsl_cur != win_cur:
            host_errors.append(f"WSL ({wsl_cur}) and Windows ({win_cur}) current commits differ")
        if wsl_prev and win_prev and wsl_prev != win_prev:
            host_errors.append(f"WSL ({wsl_prev}) and Windows ({win_prev}) previous commits differ")
        if wsl_cur and wsl_prev and wsl_cur == wsl_prev:
            host_errors.append(f"rollback previous commit equals current commit ({wsl_cur})")
        s32_sha = _s32_minimum_sha()
        if not s32_sha:
            host_errors.append("cannot read stamped D01 T01 §32 receipt (docs/reviews/d01-t01-s32.json)")
        elif wsl_cur and not _is_ancestor(s32_sha, wsl_cur):
            host_errors.append(f"installed commit {wsl_cur} does not include stamped D01 T01 §32 ({s32_sha})")
        if expect_commit and (wsl_cur != expect_commit or win_cur != expect_commit):
            host_errors.append(f"installed commit mismatch (wsl={wsl_cur}, win={win_cur}, expected={expect_commit})")
        if expect_previous and (wsl_prev != expect_previous or win_prev != expect_previous):
            host_errors.append(f"previous commit mismatch (wsl={wsl_prev}, win={win_prev}, expected={expect_previous})")

    root_labels = [
        "~" + str(r)[len(home_str):] if str(r).startswith(home_str + "/") else str(r)
        for r in roots
    ]

    lines = [
        f"# D01 T01 §33 rollout verification ({today})",
        "",
        f"- Expected version: `{expected_version}`.",
        f"- WSL install (`~/impossible/bin/installed.json`): `current.commit` = `{wsl_cur or 'null'}`, `previous.commit` = `{wsl_prev or 'null'}`, `helio version` = `{wsl_ver or 'null'}`.",
        f"- Windows install (`%LOCALAPPDATA%\\Heliograph\\installed.win.json`): `current.commit` = `{win_cur or 'null'}`, `previous.commit` = `{win_prev or 'null'}`, `helio version` = `{win_ver or 'null'}`.",
        f"- Scanned roots: {', '.join(f'`{label}`' for label in root_labels)} (pruned recursive walk to depth {MAX_WALK_DEPTH}). Rows marked `cadence-hook` / `deferred-to-s34` use `cadence inbox --hook` until `D01 T01 §34` switches Cadence back to `helio hook claude`.",
        f"- Totals: {len(results)} checked ({len(active)} passed, {len(deferred)} deferred to §34, {len(failed)} failed).",
        "",
        "| Project | Wired | Events | Version | Result |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        disp = "~" + r.path[len(home_str):] if r.path.startswith(home_str + "/") else r.path
        res = r.status if not r.detail else f"{r.status}: {r.detail}"
        lines.append(f"| `{disp}` | {r.wired} | {r.events} | `{r.version}` | {res} |")
    return "\n".join(lines) + "\n", host_errors


def main(argv: list[str] | None = None) -> int:
    signal.signal(signal.SIGTERM, _handle_termination)
    signal.signal(signal.SIGINT, _handle_termination)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roots", nargs="+", type=Path, default=None, help="Root folders to scan")
    parser.add_argument("--expected-version", default=EXPECTED_VERSION, help="Expected `helio version` output")
    parser.add_argument("--helio", default=None, help="Path to helio binary used to seed scratch stores")
    parser.add_argument("--report", type=Path, default=None, help="Optional Markdown report path")
    parser.add_argument("--expect-commit", default=None, help="Require both hosts' current.commit to match this SHA")
    parser.add_argument("--expect-previous", default=None, help="Require both hosts' previous.commit to match this SHA")
    args = parser.parse_args(argv)

    using_default_roots = args.roots is None
    roots = DEFAULT_ROOTS if using_default_roots else args.roots

    seed_helio = args.helio or shutil.which("helio")
    if not seed_helio:
        print("wired-projects: helio not found on PATH", file=sys.stderr)
        return 1

    results, _ = discover_and_probe(roots, seed_helio, args.expected_version)
    active = [r for r in results if r.status == "ok"]
    failed = [r for r in results if not r.ok]

    for r in results:
        suffix = f" ({r.detail})" if r.detail else ""
        print(f"{r.path} | wired={r.wired} | events={r.events} | version={r.version} | order={r.status}{suffix}")

    host_errors: list[str] = []
    if args.report:
        report_text, host_errors = build_report(
            results,
            roots,
            args.expected_version,
            seed_helio,
            require_host_evidence=using_default_roots,
            expect_commit=args.expect_commit,
            expect_previous=args.expect_previous,
        )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report_text, encoding="utf-8")
        for err in host_errors:
            print(f"wired-projects: host evidence error: {err}", file=sys.stderr)

    if not active and not failed:
        print("wired-projects: no active wired projects discovered", file=sys.stderr)
        return 1

    return 0 if (not failed and not host_errors) else 1


if __name__ == "__main__":
    raise SystemExit(main())
