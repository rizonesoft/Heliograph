"""Shared code of the unattended kit: the run profile loader, the launch lock and claim, and the window flag every
process the kit starts carries; the ship counter comes with D02 T02 §8.

The preflight (`scripts/unattended-preflight.py`) and the launcher (`scripts/unattended-run.py`) import it.
It holds no project name: the project's own settings live in `.conclave/unattended.json` (the run profile).
"""
from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

SCHEMA_VERSION = 1
PROFILE = ".conclave/unattended.json"
AGENTS = ("claude", "codex", "agy")
# Each agent's own effort values: Claude Code `--effort`, Codex `model_reasoning_effort`, and Antigravity's model-name
# suffix `-<effort>` (`agy models`, 1.5.20: agy rejects `--effort` for suffixed models; D02 T02 §6).
EFFORTS = {"claude": ("low", "medium", "high", "xhigh", "max"), "codex": ("minimal", "low", "medium", "high", "xhigh"),
           "agy": ("low", "medium", "high", "xhigh", "max")}
NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,40}")
WHOLE = ("min_disk_gb", "min_ram_gb", "tick_seconds", "idle_minutes", "stall_hours")
KEYS = {"schema_version", "name", "agent", "model", "effort", "prompt_file", "branch", "skip_permissions", "tools",
        "preflight", *WHOLE}
MUST_SET = ("name", "model", "effort")
# Optional: the other agents this profile can start the run on (`start --agent`), each with its own model and effort,
# and `stall_minutes` (default 8) for a live `agy` dirty-tree stall nudge.
OPTIONAL = ("runners", "stall_minutes")
DEFAULT_STALL_MINUTES = 8
RUNNER_KEYS = {"model", "effort"}


def windowless() -> int:
    """The creation flag every process the kit starts carries: no console window of its own on Windows (a console
    child of a parent with none opens one over the operator's work), and nothing elsewhere."""
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class ProfileError(ValueError):
    """A run profile the launcher cannot run, named with the file and the key."""


MODEL_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/@+\[\]-]{0,127}\Z")
MODEL_CONTEXT_SUFFIX = re.compile(r"\[[0-9]+[kKmM]\]\Z")
MODEL_ALIASES = frozenset({
    "opus", "sonnet", "haiku", "claude", "gemini", "agy", "codex",
    "gpt", "o1", "o3", "o4", "default", "auto", "latest",
})
# Claude Code's own names for the newest model of a tier. A claude runner may name one, so a new model needs no edit in
# any project: `resolve_model` turns it into the exact id when a run starts, and only that id is launched and recorded.
CLAUDE_TIERS = ("opus", "sonnet", "haiku", "fable")
MODEL_MOVING_SUFFIXES = ("-latest", ":latest", "/latest", "-current", "-default", "-auto")


def is_agy_orchestrator(model: object) -> bool:
    """Antigravity Orchestrator models manage effort internally across phases and reject `--effort`."""
    return (isinstance(model, str) and not any(c.isspace() for c in model) and "\0" not in model
            and (model == "gemini-pro-orchestrator"
                 or (model.startswith("gemini-pro-orchestrator-") and model != "gemini-pro-orchestrator-")))


def is_claude_tier(agent: object, model: object) -> bool:
    """A claude runner that names a tier (`opus`), not an exact model: it runs on the newest model of that tier."""
    return agent == "claude" and model in CLAUDE_TIERS


def of_tier(tier: str, model: object) -> bool:
    """Whether an exact id belongs to a tier: `claude-opus-5-6` is an `opus`."""
    return isinstance(model, str) and bool(re.fullmatch(rf"claude-{tier}-[0-9]+(-[0-9]+)*(\[[0-9]+[kKmM]\])?", model))


def resolve_model(tier: str) -> str:
    """The exact model the installed Claude Code runs for a tier, from the model its answer to one short prompt was
    billed to: the CLI has no command that names it, and the answer changes with the CLI's version. Raises ProfileError
    when it cannot be told, so no run is ever recorded under a moving name."""
    def fault(what: str) -> ProfileError:
        return ProfileError(f"which model '{tier}' is cannot be told ({what}); check 'claude -p --model {tier}', or name "
                            f"an exact model id in {PROFILE}")

    try:
        done = subprocess.run(["claude", "-p", "--safe-mode", "--model", tier, "--effort", "low", "--tools", "",
                               "--no-session-persistence", "--output-format", "json", "Reply OK"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=90, cwd=tempfile.gettempdir(), creationflags=windowless())
    except (OSError, subprocess.SubprocessError) as exc:
        raise fault(str(exc)) from None
    try:
        answer = json.loads(done.stdout)
        found = [name for name in answer["modelUsage"] if of_tier(tier, name)]
    except (ValueError, KeyError, TypeError):
        raise fault(f"exit {done.returncode}, no usable answer") from None
    if done.returncode != 0 or answer.get("is_error") or len(found) != 1:
        raise fault(f"exit {done.returncode}, models {', '.join(answer['modelUsage']) or 'none'}")
    return found[0]


def load_profile(root, *, strict_model: bool = True) -> dict:
    """The run profile, every key checked: a fault names `.conclave/unattended.json` and the key, never a default.
    `strict_model=False` allows supervising or stopping an already-marked pre-upgrade run whose profile used an alias."""
    root = Path(root)
    path = root / PROFILE

    def fault(key: str, what: str) -> ProfileError:
        return ProfileError(f"{PROFILE}: {key}: {what}")

    def check_model(where: str, agent: str, model: object) -> str:
        if isinstance(model, str) and "\0" in model:
            raise fault(where, "must not contain a NUL character")
        if not isinstance(model, str) or not model.strip():
            raise fault(where, "must be a non-empty string")
        if any(c.isspace() for c in model):
            raise fault(where, "must not contain whitespace")
        if model == "gemini-pro-orchestrator-":
            raise fault(where, "gemini-pro-orchestrator- needs a non-empty suffix")
        if strict_model and not is_claude_tier(agent, model):
            if not MODEL_ID_RE.fullmatch(model):
                raise fault(where, f"must be an ASCII model id of at most 128 characters (got {model!r})")
            base = MODEL_CONTEXT_SUFFIX.sub("", model)
            low = base.lower()
            if (not base or "[" in base or "]" in base or low in MODEL_ALIASES
                    or any(low.endswith(sfx) for sfx in MODEL_MOVING_SUFFIXES)
                    or not ("-" in base or any(c.isdigit() for c in base))):
                raise fault(where, f"must be an exact non-moving model id, not alias/selector {model!r}")
        return model

    def check_effort(where: str, agent: str, model: str, effort: object) -> None:
        if isinstance(effort, str) and "\0" in effort:
            raise fault(where, "must not contain a NUL character")
        if agent == "agy" and is_agy_orchestrator(model):
            if effort is not None:
                raise fault(where, f"must be null for {model}, which manages its own effort and rejects --effort")
            return
        efforts = EFFORTS[agent]
        if effort not in efforts:
            if not isinstance(effort, str) or not effort.strip():
                if effort is not None:
                    raise fault(where, "must be a non-empty string")
            raise fault(where, f"must be one of {', '.join(efforts)} for {agent}")
        if agent == "agy" and not (model.endswith(f"-{effort}") and len(model) > len(effort) + 1):
            raise fault(
                where,
                f"does not match model {model!r} (Antigravity carries the effort in the model name, e.g. ...-{effort})",
            )

    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise ProfileError(f"{PROFILE}: missing; install the unattended kit or write the run profile") from None
    except (OSError, ValueError, RecursionError) as exc:
        raise ProfileError(f"{PROFILE}: not readable as UTF-8 JSON ({exc})") from None
    if not isinstance(data, dict):
        raise ProfileError(f"{PROFILE}: the profile must be a JSON object")
    unknown = sorted(set(data) - KEYS - set(OPTIONAL))
    if unknown:
        raise fault(unknown[0], "is not a run profile key")
    missing = sorted(KEYS - set(data))
    if missing:
        raise fault(missing[0], "is required")
    if data["schema_version"] != SCHEMA_VERSION or isinstance(data["schema_version"], bool):
        raise fault("schema_version", f"must be {SCHEMA_VERSION}")
    orchestrator_intent = (
        data["agent"] == "agy" and isinstance(data["model"], str)
        and (data["model"].strip() == "gemini-pro-orchestrator"
             or data["model"].strip().startswith("gemini-pro-orchestrator-")))
    must_set = ("name", "model") if orchestrator_intent else MUST_SET
    unset = [key for key in must_set if data[key] is None]
    if unset:
        raise fault(unset[0], f"is null in the profile; set {', '.join(unset)} for this project")
    # A NUL cannot reach a program's arguments or a file name: refuse it here, not as a ValueError at launch.
    for key in ("model", "effort", "branch", "prompt_file"):
        if isinstance(data[key], str) and "\0" in data[key]:
            raise fault(key, "must not contain a NUL character")
    if not isinstance(data["name"], str) or not NAME.fullmatch(data["name"]):
        raise fault("name", "must match [a-z0-9][a-z0-9-]{1,40}")
    if data["agent"] not in AGENTS:
        raise fault("agent", f"must be one of {', '.join(AGENTS)}")
    check_model("model", data["agent"], data["model"])
    check_effort("effort", data["agent"], data["model"], data["effort"])
    if not isinstance(data["branch"], str) or not data["branch"].strip():
        raise fault("branch", "must be a non-empty string")
    if not isinstance(data["skip_permissions"], bool):
        raise fault("skip_permissions", "must be true or false")
    for key in WHOLE:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise fault(key, "must be a whole number above 0")
    if "stall_minutes" in data:
        stall_val = data["stall_minutes"]
        if isinstance(stall_val, bool) or not isinstance(stall_val, int) or stall_val <= 0:
            raise fault("stall_minutes", "must be a whole number above 0")
    tools = data["tools"]
    if not isinstance(tools, list) or not all(isinstance(t, str) and t and "\0" not in t for t in tools):
        raise fault("tools", "must be a list of command names")
    prompt = data["prompt_file"]
    parts = prompt.replace("\\", "/").split("/") if isinstance(prompt, str) else []
    if (not isinstance(prompt, str) or not prompt or os.path.isabs(prompt) or prompt.startswith(("/", "\\"))
            or re.match(r"^[A-Za-z]:", prompt) or ".." in parts):
        raise fault("prompt_file", "must be a path inside the repository")
    target = (root / prompt).resolve()
    if not target.is_relative_to(root.resolve()):
        raise fault("prompt_file", f"{prompt} leads outside the repository")
    if not target.is_file():
        raise fault("prompt_file", f"{prompt} does not exist or is not a file")
    try:
        target.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise fault("prompt_file", f"{prompt} is not readable as UTF-8 ({exc})") from None
    runners = data.get("runners", {})
    if not isinstance(runners, dict):
        raise fault("runners", "must be an object of agent to model and effort")
    for agent, runner in runners.items():
        where = f"runners.{agent}"
        if agent not in AGENTS:
            raise fault(where, f"is not an agent: one of {', '.join(AGENTS)}")
        if agent == data["agent"]:
            raise fault(where, "is the profile's own agent, whose model and effort are the profile's")
        if not isinstance(runner, dict) or set(runner) != RUNNER_KEYS:
            raise fault(where, "needs exactly model and effort")
        model = check_model(f"{where}.model", agent, runner["model"])
        check_effort(f"{where}.effort", agent, model, runner["effort"])
    if not isinstance(data["preflight"], list):
        raise fault("preflight", "must be a list of checks")
    for index, check in enumerate(data["preflight"]):
        where = f"preflight[{index}]"
        if not isinstance(check, dict) or set(check) != {"name", "command", "timeout_seconds"}:
            raise fault(where, "needs exactly name, command and timeout_seconds")
        if not isinstance(check["name"], str) or not check["name"]:
            raise fault(f"{where}.name", "must be a non-empty string")
        command = check["command"]
        if (not isinstance(command, list) or not command or not all(isinstance(c, str) for c in command)
                or not command[0].strip() or any("\0" in c for c in command)):
            raise fault(f"{where}.command", "must be a list of strings that starts with a program")
        timeout = check["timeout_seconds"]
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
            raise fault(f"{where}.timeout_seconds", "must be a whole number above 0")
    return data


def runner(profile: dict, agent: str | None) -> dict:
    """The profile as it runs on `agent` (`start --agent`): its own agent with its own model and effort, or one of its
    `runners` with that runner's. Raises ProfileError naming the agent when the profile has no runner for it."""
    if agent is None or agent == profile["agent"]:
        return profile
    found = profile.get("runners", {}).get(agent)
    if found is None:
        raise ProfileError(f"{PROFILE}: runners.{agent}: the profile names no runner for {agent}; add its model and "
                           "effort under runners")
    return {**profile, "agent": agent, "model": found["model"], "effort": found["effort"]}


# The ship counter (D02 T02 §8). A section ships when its Implementation Order row turns `[x]`, which only the todo
# kit's stamp does; what a row is belongs to the todo kit (`ROW` in scripts/lib/todo_graph.py), so it is read from
# there, not copied.
TODO_GRAPH = "todo_graph.py"  # beside this file: the todo kit installs it in scripts/lib/


class ShipCountError(RuntimeError):
    """Ships that cannot be counted: git could not answer, or the todo kit's row pattern is not installed."""


_ROW = None


def _row_pattern():
    global _ROW
    if _ROW is None:
        import importlib.util
        import sys

        path = Path(__file__).resolve().parent / TODO_GRAPH
        name = f"unattended_todo_graph_{abs(hash(str(path)))}"
        spec = importlib.util.spec_from_file_location(name, path)
        if not path.is_file() or spec is None or spec.loader is None:
            raise ShipCountError(f"scripts/lib/{TODO_GRAPH} is missing: the unattended kit needs the todo kit")
        module = importlib.util.module_from_spec(spec)
        # Its dataclasses look their module up by name while it loads, so it is registered first (the importlib
        # recipe), and taken out again if it fails.
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
            _ROW = module.ROW
        except Exception as exc:  # any failure to load it is a count that cannot be made, named
            sys.modules.pop(name, None)
            raise ShipCountError(f"scripts/lib/{TODO_GRAPH} could not be loaded ({type(exc).__name__}: {exc})") \
                from None
    return _ROW


# A TODO file, by the todo kit's tree shape (todo/README.md, "Tree shape"): `todo/<NN-domain>/TODO-NN-<name>.md`. Its
# README, index, plan and templates hold rows of the same shape that ship nothing.
TODO_FILE = re.compile(r"todo/[0-9]{2}-[^/]+/TODO-[0-9]{2}-[^/]+\.md")
ORDER_TABLE = re.compile(r"^## Implementation Order[ \t]*\r?\n(.*?)(?=^## |\Z)", re.M | re.S)


def _unquote(name: str) -> str | None:
    """A path as git prints it, unquoting git's C-style quoting (`"todo/02-caf\303\251/..."`), which it keeps for a
    name with a control character even with core.quotePath off."""
    if not (name.startswith('"') and name.endswith('"')):
        return name
    import codecs

    try:
        return codecs.escape_decode(name[1:-1].encode("ascii", "backslashreplace"))[0].decode("utf-8")
    except (UnicodeDecodeError, ValueError):
        return None


def order_table(text: str) -> dict[int, str]:
    """The rows of the file's own Implementation Order table, section number to status (`" "` or `"x"`). A row of
    the same shape anywhere else (a section's body, an example) is not in it."""
    table = ORDER_TABLE.search(text or "")
    row = _row_pattern()
    found = {}
    for line in table.group(1).splitlines() if table else ():
        match = row.match(line.rstrip("\r"))
        if match:
            found[int(match.group(2))] = match.group(5)
    return found


def ships_in_commit(old_text: str, new_text: str) -> int:
    """Rows a commit turns from `[ ]` to `[x]` in one TODO file's Implementation Order table, the table read whole
    before and after the commit (Impossible OS `ship_count.py`, which read the diff: a diff pairs lines, not rows, so
    an example line that becomes the table row hides the ship). A row that only appears, already `[x]` (a file added
    or moved), is not a ship."""
    before, after = order_table(old_text), order_table(new_text)
    return sum(1 for number, status in after.items() if status == "x" and before.get(number, "x") != "x")


def _git(root, *args: str, timeout: int = 60) -> str:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace", creationflags=windowless())
    except (OSError, subprocess.SubprocessError) as exc:
        raise ShipCountError(f"git {args[0]} could not run ({exc})") from None
    if done.returncode != 0:
        raise ShipCountError(f"git {args[0]} failed: {(done.stderr or '').strip()[:200]}")
    return done.stdout


def _file_at(root, commit: str | None, path: str) -> str:
    """The file's text at `commit`, or empty when it is not in that commit (a file the commit added or removed, or no
    commit: the parent of a root commit). A read that fails raises ShipCountError, so the count waits for the next
    tick instead of reading the file as absent and moving past its ship."""
    if commit is None:
        return ""
    if not _git(root, "ls-tree", "--name-only", "-z", commit, "--", path).strip("\0"):
        return ""
    return _git(root, "show", f"{commit}:{path}")


def ships_along(root, old: str, new: str) -> list[tuple[str, int, int]]:
    """(commit, committer time, rows shipped) for each first-parent commit from `old` (excluded) to `new` that ships
    a row, in order: each TODO file the commit changed, its table at the commit against its table at the first
    parent. Never the working tree, and never the two endpoints alone, which miss a section reopened and shipped
    again inside the range."""
    _row_pattern()  # a project without the todo kit is refused even over a range with nothing in it
    # core.quotePath off: a non-ASCII TODO path arrives as itself (a path git still quotes is unquoted).
    out = _git(root, "-c", "core.quotePath=false", "log", "--first-parent", "--reverse", "--diff-merges=first-parent",
               "--name-only", "--format=%x00%H %ct %P", f"{old}..{new}", "--", "todo")
    found = []
    for chunk in out.split("\0")[1:]:
        head, _, names = chunk.partition("\n")
        sha, when, *parents = head.split()
        shipped = 0
        for name in filter(None, names.splitlines()):
            path = _unquote(name)
            if path and TODO_FILE.fullmatch(path):
                shipped += ships_in_commit(_file_at(root, parents[0] if parents else None, path),
                                           _file_at(root, sha, path))
        if shipped:
            found.append((sha, int(when), shipped))
    return found


def ships_between(root, old: str, new: str) -> int:
    """The sections shipped from `old` to `new`, commit by commit (`ships_along`)."""
    return sum(count for _sha, _when, count in ships_along(root, old, new))

def head_commit(root) -> str:
    return _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()


def is_ancestor(root, older: str, newer: str) -> bool:
    try:
        done = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", older, newer],
                              capture_output=True, timeout=60, creationflags=windowless())
    except (OSError, subprocess.SubprocessError) as exc:
        raise ShipCountError(f"git merge-base could not run ({exc})") from None
    if done.returncode not in (0, 1):
        raise ShipCountError(f"git merge-base failed: {done.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return done.returncode == 0


# The launch lock and claim (D02 T02 §4). Two launches at once would start two agents on one tree: the lock is held
# for the launch, and the claim names the run it started, so a later launch can tell a live run from a dead one.
LAUNCH_LOCK = "build/unattended-launch.lock"
CLAIM = "build/unattended-launch.json"
CLAIM_KEYS = ("session", "tmux_session", "pid", "agent", "started")
# What tmux says when it can confirm a session does not exist; anything else it says is a lookup that failed.
# A missing server socket (`error connecting to ... (No such file or directory)`) means no server, so no session; a
# socket that cannot be reached for another reason (permission) stays unknown.
TMUX_ABSENT = ("can't find session", "no server running", "session not found", "(no such file or directory)")
# What a client hears whose server went away under it, before it answered.
TMUX_EXITED = "server exited"


class LaunchError(RuntimeError):
    """A launch or clear this run must not make, named with the file that says why."""


@contextlib.contextmanager
def launch_lock(root, wait: float = 0.0):
    """Hold `build/unattended-launch.lock` exclusively. With no `wait` it is taken without waiting: a second launch
    while the first holds it is refused naming the lock. With `wait` it is tried again until that many seconds have
    passed, for a caller that must not be refused by a holder's brief write (the heartbeat takes it for each tick's
    records), and refused the same way after that. The kernel releases it when the holder exits, however it exits.
    The run lives in tmux, on Linux and in WSL (flock); on Windows, where the kit's tick tests run, its first byte is
    locked instead (msvcrt.locking)."""
    path = Path(root) / LAUNCH_LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    locked = False
    deadline = time.monotonic() + wait
    try:
        while not locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except (BlockingIOError, PermissionError, OSError) as exc:
                if not (isinstance(exc, (BlockingIOError, PermissionError)) or getattr(exc, "errno", None) in (13, 36)):
                    raise
                if time.monotonic() >= deadline:
                    raise LaunchError(f"{LAUNCH_LOCK} is held: another launch is under way") from None
                time.sleep(0.05)
        yield path
    finally:
        if locked and os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        handle.close()


def write_atomic(path: Path, text: str) -> None:
    """Write `text` to `path` through a temporary file in its folder, flushed to disk, and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass  # the replace already moved it
        raise


def write_claim(root, session: str, pid: int, agent: str, tmux_session: str, started: str | None = None) -> dict:
    """Write `build/unattended-launch.json` naming the run this launch started (the agent's session id, the tmux
    session the launcher started it in, `<name>-run` in §5, the pid, the agent, the UTC start and the tmux socket),
    through a temporary file and os.replace, and return it. A launch writes it while holding `launch_lock`."""
    claim = {"session": session, "tmux_session": tmux_session, "pid": pid, "agent": agent,
             "started": started or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "tmux_socket": tmux_socket_path()}
    write_atomic(Path(root) / CLAIM, json.dumps(claim, indent=2) + "\n")
    return claim


# Every run lives on this named tmux server (`tmux -L`), never the operator's default one: another project's test
# removed the default socket file under a live server on 2026-11-30, and a default server is also what any stray
# `tmux kill-server` or a server started on a vacated path reaches. A label of its own keeps the run out of all three.
TMUX_SOCKET = "conclave-unattended"


def tmux_command(*args: str) -> list[str]:
    """The argv of a tmux command on the runs' own server."""
    return ["tmux", "-L", TMUX_SOCKET, *args]


def ask_tmux(*args: str) -> subprocess.CompletedProcess:
    """Run one tmux command on the runs' own server. A server ends with its last session, and a client that reaches it
    in that moment hears `server exited unexpectedly`: no answer, so the command is run again, a few times, and the
    next one hears that no server runs, or the new server. One that never answers keeps those words, an unknown."""
    for wait in (0.05, 0.1, 0.2, 0.4, None):
        done = subprocess.run(tmux_command(*args), capture_output=True, text=True, timeout=30,
                              creationflags=windowless())
        if wait is None or done.returncode <= 0 or TMUX_EXITED not in (done.stderr or "").lower():
            return done
        time.sleep(wait)


def _has_session(name: str) -> bool | None:
    try:
        done = ask_tmux("has-session", "-t", f"={name}")
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0:
        return True
    said = (done.stderr or "").lower()
    return False if any(phrase in said for phrase in TMUX_ABSENT) else None


def tmux_socket_path(environ=None) -> str:
    """The socket `tmux -L TMUX_SOCKET` uses, resolved as tmux resolves it: the real path of $TMUX_TMPDIR (or /tmp),
    then tmux-<uid>/<label>. $TMUX does not apply to a server named with -L."""
    environ = os.environ if environ is None else environ
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return os.path.join(os.path.realpath(environ.get("TMUX_TMPDIR") or "/tmp"), f"tmux-{uid}", TMUX_SOCKET)


def tmux_session_exists(name: str) -> bool | None:
    """True when tmux has a session called exactly `name`, False when tmux says it has none, and None when tmux
    could not be asked (not installed, timed out, a server it cannot reach): an unknown is never an absence.

    The session is looked up on the runs' own server (TMUX_SOCKET). An absence is believed only when at most one
    server of this user listens on its socket path. A socket file removed under a live server (a /tmp cleaner, or a
    test, as on 2026-11-30, when a heartbeat then killed a healthy agent) is recreated by telling that server
    (SIGUSR1) and asked again; a path two servers claim, or a /proc that cannot say, is an unknown."""
    live = _has_session(name)
    if live is not False or os.name == "nt":
        return live
    socket = tmux_socket_path()
    servers = _listening_servers(socket)
    if servers is None or len(servers) > 1:
        return None
    if servers:
        # The one server on the path; its socket restored if it was gone (or by another caller meanwhile). The first
        # answer may predate that repair, so the session is asked again.
        if not os.path.exists(socket) and not restore_tmux_socket(socket, servers):
            return None
        live = _has_session(name)
    return live


def _listening_servers(socket: str) -> list[int] | None:
    """The pids of this user's tmux servers listening on `socket`, found even after its file was removed: the kernel
    keeps a bound path in /proc/net/unix while a server holds the socket open. None when /proc cannot say: the
    socket table cannot be read, or a listener on that path cannot be matched to a process."""
    try:
        rows = Path("/proc/net/unix").read_bytes().splitlines()[1:]
    except OSError:
        return None
    wanted = os.fsencode(socket)
    inodes = set()
    for row in rows:
        fields = row.split(None, 7)  # the path is the last field and may hold spaces
        if len(fields) == 8 and fields[7] == wanted and fields[3] == b"00010000":  # __SO_ACCEPTCON: listening
            inodes.add(f"socket:[{int(fields[6])}]")
    found: dict[str, int] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return None
    for entry in entries:
        if not inodes - set(found):
            break
        if not entry.isdigit():
            continue
        try:
            if os.stat(f"/proc/{entry}").st_uid != os.getuid():
                continue
            if not Path(f"/proc/{entry}/comm").read_bytes().startswith(b"tmux"):
                continue
            fds = os.listdir(f"/proc/{entry}/fd")
        except OSError:
            continue  # ended while being read: not a server that listens now
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{entry}/fd/{fd}")
            except OSError:
                continue  # that descriptor closed meanwhile; the others are still read
            if target in inodes:
                found[target] = int(entry)
    if inodes - set(found):
        return None  # a listener on this path whose process could not be found
    return sorted(set(found.values()))


def restore_tmux_socket(socket: str, servers: list[int], wait: float = 3.0) -> bool:
    """Tell the one tmux server listening on `socket`, whose file is gone, to recreate it (SIGUSR1), and wait up to
    `wait` seconds for the file. The server is held by a pidfd and checked to be that listener again before the
    signal, so a pid reused meanwhile is never signalled. True when the socket is back."""
    if len(servers) != 1:
        return False
    try:
        handle = os.pidfd_open(servers[0])
    except OSError:
        return False
    try:
        if _listening_servers(socket) != servers:
            return False
        signal.pidfd_send_signal(handle, signal.SIGUSR1)
    except OSError:
        return False
    finally:
        os.close(handle)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if os.path.exists(socket):
            return True
        time.sleep(0.1)
    return False


def read_claim(root, session_exists=tmux_session_exists) -> tuple[dict | None, bool | None, str]:
    """(claim, live, reason). Live is True when the claim's tmux session exists, False when it is stale (its session
    is gone, or the file is not JSON or lacks a key) and None when tmux could not say. No claim is (None, False)."""
    path = Path(root) / CLAIM
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, False, "no launch claim"
    except OSError as exc:  # it exists but cannot be read: a live run's claim may be behind it
        return None, None, f"{CLAIM} exists but cannot be read ({exc.strerror or exc}): whether its run is live " \
                           "cannot be told"
    try:
        claim = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return None, False, f"{CLAIM} is not readable JSON ({exc}): stale"
    if not isinstance(claim, dict):
        return None, False, f"{CLAIM} is not a JSON object: stale"
    missing = [key for key in CLAIM_KEYS if key not in claim]
    if missing:
        return claim, False, f"{CLAIM} lacks {', '.join(missing)}: stale"
    if not isinstance(claim["tmux_session"], str) or not claim["tmux_session"]:
        return claim, False, f"{CLAIM} names no tmux session: stale"
    if claim.get("tmux_socket") != tmux_socket_path():
        return claim, None, (f"session {claim['session']} in tmux session {claim['tmux_session']} lives on another "
                             f"tmux server ({claim.get('tmux_socket') or 'the default one, from an older kit'}): "
                             "whether it is live cannot be told")
    exists = session_exists(claim["tmux_session"])
    if exists is None:
        return claim, None, (f"whether tmux session {claim['tmux_session']} of session {claim['session']} is live "
                             "cannot be told: tmux could not be asked")
    if exists:
        return claim, True, f"session {claim['session']} is live in tmux session {claim['tmux_session']}"
    return claim, False, f"tmux session {claim['tmux_session']} is gone: stale"


def clear_claim(root, session: str, session_exists=tmux_session_exists, lock_held: bool = False) -> str:
    """Remove the claim when it is stale or belongs to `session`, the run being stopped. It runs under the launch lock
    every launch holds while it writes its claim (`lock_held` when the caller already holds it), so no claim can be
    written while one is being cleared. A live claim of another session, one whose liveness is unknown, and one that
    changed after it was read are left in place and refused."""
    if not lock_held:
        with launch_lock(root):
            return clear_claim(root, session, session_exists, lock_held=True)
    path = Path(root) / CLAIM
    try:
        seen = path.read_bytes()
    except FileNotFoundError:
        return "no launch claim"
    except OSError as exc:
        raise LaunchError(f"{CLAIM} is left in place: it cannot be read ({exc.strerror or exc})") from None
    claim, live, reason = read_claim(root, session_exists)
    owner = claim.get("session") if isinstance(claim, dict) else None
    if live is None and owner != session:  # the stopping run's own claim is its to clear, whatever tmux can say
        raise LaunchError(f"{CLAIM} is left in place: {reason}")
    if live and owner != session:
        raise LaunchError(f"{CLAIM} belongs to live session {owner} (tmux session {claim.get('tmux_session')}); "
                          f"it is not {session}'s to clear")
    try:
        if path.read_bytes() != seen:
            raise LaunchError(f"{CLAIM} changed after it was read; the new claim is left in place")
        path.unlink()
    except FileNotFoundError:
        return "no launch claim"
    return f"cleared ({reason})" if not live else f"cleared (session {session} stopped)"
