"""Tests of `scripts/unattended-run.py`: start, resume, status, attach and stop a run held in tmux.

They run real tmux on a private server (TMUX_TMPDIR in a temporary folder), never the operator's own sessions, a
real preflight against a seeded project, and a stub `claude` that records its arguments and starts a child.
"""
from __future__ import annotations

import importlib.util
import io
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

SCRIPTS = Path(__file__).resolve().parents[1]
TEMPLATES = SCRIPTS.parent
# The SDK's own tree: the kit's templates in Conclave-SDK (kits/unattended/templates beside forge.py), never a project
# that happens to sit in folders of those names.
IN_KIT = (TEMPLATES.name == "templates" and TEMPLATES.parent.name == "unattended"
          and TEMPLATES.parent.parent.name == "kits" and (TEMPLATES.parent.parent.parent / "forge.py").is_file())
TODO = TEMPLATES.parent.parent / "todo" / "templates" if IN_KIT else TEMPLATES
PROJECT = TEMPLATES  # an installed project; in the SDK every agent is installed
AGENT_FOLDERS = {"agy": ".agents", "claude": ".claude", "codex": ".codex"}


def installed_agents(kit: str) -> frozenset[str]:
    """The agents whose copies of `kit` this tree holds: all three in the SDK's templates; in an installed project
    the `kits.<kit>.agents` that forge wrote to its `.conclave/kits.json`. A missing or invalid record is an error,
    never an empty set, which would pass every copy check while checking nothing."""
    if IN_KIT:
        return frozenset(AGENT_FOLDERS)
    record = PROJECT / ".conclave" / "kits.json"
    try:
        agents = json.loads(record.read_text(encoding="utf-8"))["kits"][kit]["agents"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"{record}: no agents recorded for the {kit} kit ({exc!r}): "
                           f"run `python forge.py record <project> {kit}` from Conclave-SDK") from exc
    if (not isinstance(agents, list) or not agents or not all(isinstance(a, str) for a in agents)
            or agents != sorted(set(agents)) or not set(agents) <= set(AGENT_FOLDERS)):
        raise RuntimeError(f"{record}: kits.{kit}.agents is {agents!r}, not a sorted list of distinct names from "
                           f"{sorted(AGENT_FOLDERS)}: "
                           f"run `python forge.py record <project> {kit}` from Conclave-SDK")
    return frozenset(agents)


HOOK_AGENTS = installed_agents("todo")  # the runners' hook copies are the todo kit's
HOOK_FILE = {"claude": ".claude/settings.json", "agy": ".agents/hooks.json", "codex": ".codex/hooks.json"}


def runners(*agents):
    """The runners a RunTest case starts (default claude): its setUp seeds their hooks, and skips the case when the
    todo kit is not installed here for one of them."""
    def mark(test):
        test.runners = agents
        return test
    return mark
HAS_TMUX = os.name == "posix" and shutil.which("tmux") is not None
needs_tmux = unittest.skipUnless(HAS_TMUX, "the run lives in tmux: Linux or WSL with tmux installed")

PROFILE = {"schema_version": 1, "name": "demo", "agent": "claude", "model": "claude-opus-5-5", "effort": "high",
           "prompt_file": "docs/unattended-prompt.md", "branch": "main", "skip_permissions": True, "tools": [],
           "min_disk_gb": 1, "min_ram_gb": 1, "tick_seconds": 300, "idle_minutes": 45, "stall_hours": 6,
           "preflight": []}
PROMPT = "Run the plan to the end.\n"
# The stub agent: records its arguments, starts a child that ignores SIGHUP (as a detached tool would, so only the
# process-group kill ends it), then waits. With STUB_RESUME_FAILS set, a --resume exits at once.
STUB = '''#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time
NAME = os.path.basename(sys.argv[0])
if sys.argv[1:] == ["--version"]:
    print(os.environ.get("STUB_VERSION") or {"claude": "2.1.322 (Claude Code)", "codex": "codex-cli 0.166.0", "agy": "1.5.5"}[NAME])
    sys.exit(0)
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps({"cli": NAME, "argv": sys.argv[1:], "inside": os.environ.get("CONCLAVE_UNATTENDED_RUN"),
                          "tag": os.environ.get("CONCLAVE_UNATTENDED_TAG")}) + "\\n")
RESUMING = any(a in ("--resume", "resume") or a.startswith("--conversation=") for a in sys.argv[1:])
if os.environ.get("STUB_RESUME_FAILS") and RESUMING:
    sys.exit(1)
if os.environ.get("STUB_EXIT"):
    print("stub agent: cannot start", flush=True)
    sys.exit(3)
# The first child scrubs its environment, as some tools do, so it carries no run tag: only the process-group kill
# reaches it. The second leaves the group by starting its own session: only the tag reaches it.
child = subprocess.Popen([sys.executable, "-c",
                          "import signal, time; signal.signal(signal.SIGHUP, signal.SIG_IGN); time.sleep(300)"],
                         env={"PATH": os.environ.get("PATH", "")})
open(os.environ["STUB_CHILD"], "w").write(str(child.pid))
# A second child in its own session, as the review dispatcher detaches its reviewers: outside the agent's group.
detached = subprocess.Popen([sys.executable, "-c",
                             "import signal, time; signal.signal(signal.SIGHUP, signal.SIG_IGN); time.sleep(300)"],
                            start_new_session=True)
open(os.environ["STUB_CHILD"] + ".detached", "w").write(str(detached.pid))
signal.signal(signal.SIGHUP, signal.SIG_IGN)
if os.environ.get("STUB_ECHO"):
    for line in sys.stdin:
        with open(os.environ["STUB_ECHO"], "a") as echo:
            echo.write(line)
time.sleep(300)
'''


TABLE = ("# TODO-01 -- Demo\n\n## Implementation Order\n\n| Order | § | Deliverable | Depends On | Done |\n"
         "| ----- | - | ----------- | ---------- | ---- |\n| 1 | §2 | Second | none | {s2} |\n| 2 | §1 | First | none | {s1} |\n")


def windowless():
    """No console window of its own for any process a test starts on Windows (a console child of a parent with
    none opens one over the owner's work: 2026-11-12, launcher tests flashed 5 to 10); 0 elsewhere."""
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=60,
                          creationflags=windowless())


def kill_pidfd(handle):
    """SIGKILL the process a pidfd holds, if it still runs."""
    try:
        signal.pidfd_send_signal(handle, signal.SIGKILL)
    except ProcessLookupError:
        pass  # already gone


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def load_run_module():
    spec = importlib.util.spec_from_file_location("unattended_run", SCRIPTS / "unattended-run.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AttachCommandTest(unittest.TestCase):
    def test_each_form(self):
        run = load_run_module()
        self.assertEqual(run.attach_command("demo-run", False), [*TMUX, "attach-session", "-t", "=demo-run"])
        self.assertEqual(run.attach_command("demo-run", True), [*TMUX, "attach-session", "-r", "-t", "=demo-run"])


class CommandTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")

    def test_the_claude_command_from_the_profile(self):
        run = load_run_module()
        for skip in (True, False):
            with self.subTest(skip_permissions=skip):
                argv = run.agent_command(self.root, {**PROFILE, "skip_permissions": skip}, "sid-1", None)
                expected = ["claude", "--model", "claude-opus-5-5", "--effort", "high", "--session-id", "sid-1",
                            "--disallowedTools", "AskUserQuestion,EnterPlanMode,ExitPlanMode",
                            *(["--dangerously-skip-permissions"] if skip else []), "--", PROMPT]
                self.assertEqual(argv, expected)
        resumed = run.agent_command(self.root, PROFILE, "sid-1", "sid-1")
        self.assertEqual(resumed[:7], ["claude", "--model", "claude-opus-5-5", "--effort", "high", "--resume",
                                       "sid-1"])
        self.assertEqual(resumed[-2:], ["--", run.RESUME_PROMPT])
        self.assertNotIn("--session-id", resumed)

    CLAUDE_ONLY = ("--session-id", "--resume", "--disallowedTools", "--effort", "--dangerously-skip-permissions")

    def test_the_codex_command_from_the_profile(self):
        run = load_run_module()
        codex = {**PROFILE, "agent": "codex", "model": "gpt-6.2-astra", "effort": "xhigh"}
        for skip in (True, False):
            with self.subTest(skip_permissions=skip):
                profile = {**codex, "skip_permissions": skip}
                bypass = ["--dangerously-bypass-approvals-and-sandbox"] if skip else []
                options = ["-m", "gpt-6.2-astra", "-c", 'model_reasoning_effort="xhigh"', *bypass]
                self.assertEqual(run.agent_command(self.root, profile, "tag-1", None), ["codex", *options, "--", PROMPT])
                self.assertEqual(run.agent_command(self.root, profile, "tag-1", "thread-9"),
                                 ["codex", "resume", *options, "--", "thread-9", run.RESUME_PROMPT])
                for argv in (run.agent_command(self.root, profile, "tag-1", None),
                             run.agent_command(self.root, profile, "tag-1", "thread-9")):
                    self.assertFalse([a for a in argv if a in self.CLAUDE_ONLY], argv)
                    self.assertNotIn("tag-1", argv, "Codex chooses its own session id")

    def test_the_antigravity_command_from_the_profile(self):
        run = load_run_module()
        for model, effort in (("gemini-4-neon-medium", "medium"), ("gemini-4-argon-max", "max")):
            agy = {**PROFILE, "agent": "agy", "model": model, "effort": effort}
            for skip in (True, False):
                with self.subTest(model=model, effort=effort, skip_permissions=skip):
                    profile = {**agy, "skip_permissions": skip}
                    bypass = ["--dangerously-skip-permissions"] if skip else []
                    fresh = run.agent_command(self.root, profile, "tag-1", None)
                    self.assertEqual(fresh,
                                     ["agy", f"--model={model}", *bypass,
                                      f"--prompt-interactive={PROMPT}"])
                    self.assertFalse([a for a in fresh if a.startswith("--effort")], fresh)
                    resumed = run.agent_command(self.root, profile, "tag-1", "conv-7")
                    self.assertEqual(resumed,
                                     ["agy", f"--model={model}", "--conversation=conv-7", *bypass,
                                      f"--prompt-interactive={run.RESUME_PROMPT}"])
                    self.assertFalse([a for a in resumed if a.startswith("--effort")], resumed)

    def test_the_antigravity_orchestrator_command_omits_effort_and_guards_invalid_efforts(self):
        run = load_run_module()
        for model in ("gemini-pro-orchestrator", "gemini-pro-orchestrator-preview"):
            for skip in (True, False):
                with self.subTest(model=model, skip_permissions=skip):
                    profile = {**PROFILE, "agent": "agy", "model": model, "effort": None, "skip_permissions": skip}
                    bypass = ["--dangerously-skip-permissions"] if skip else []
                    fresh = run.agent_command(self.root, profile, "tag-1", None)
                    self.assertEqual(fresh, ["agy", f"--model={model}", *bypass, f"--prompt-interactive={PROMPT}"])
                    self.assertFalse([a for a in fresh if a.startswith("--effort")], fresh)
                    resumed = run.agent_command(self.root, profile, "tag-1", "conv-7")
                    self.assertEqual(resumed, ["agy", f"--model={model}", "--conversation=conv-7", *bypass,
                                               f"--prompt-interactive={run.RESUME_PROMPT}"])
                    self.assertFalse([a for a in resumed if a.startswith("--effort")], resumed)
        for bad in ({**PROFILE, "agent": "claude", "effort": None},
                    {**PROFILE, "agent": "codex", "model": "gpt-6.2-astra", "effort": None},
                    {**PROFILE, "agent": "agy", "model": "gemini-4-argon-max", "effort": None},
                    {**PROFILE, "agent": "agy", "model": "gemini-pro-orchestrator", "effort": "medium"}):
            with self.subTest(agent=bad["agent"], model=bad["model"], effort=bad["effort"]):
                with self.assertRaises(run.RunError):
                    run.agent_command(self.root, bad, "tag-1", None)


# The runs' own tmux server (lib TMUX_SOCKET), inside each test's private TMUX_TMPDIR.
TMUX = ["tmux", "-L", "conclave-unattended"]


RUNNER_CLIS = ("claude", "codex", "agy")


# The host's own tmux and unattended-run markers: a suite started inside a run (CONCLAVE_UNATTENDED_RUN=1, as an
# unattended session runs it) must not hand them to the runs it starts, or every stop is refused as a run stopping
# itself.
HOST_MARKERS = ("TMUX", "CONCLAVE_UNATTENDED_RUN", "CONCLAVE_UNATTENDED_TAG", "CONCLAVE_UNATTENDED_ROOT")


def host_env(environ=None):
    """The host environment without the markers in HOST_MARKERS."""
    return {k: v for k, v in (os.environ if environ is None else environ).items() if k not in HOST_MARKERS}


def host_path_without_runners(path=None):
    """The host's PATH without the folders that hold a real runner CLI, so the launcher under test can only ever
    start the stubs: a test that removes a stub must find no runner, never the host's own."""
    folders = (os.environ["PATH"] if path is None else path).split(os.pathsep)
    kept = [folder for folder in folders
            if folder and not any(os.path.exists(os.path.join(folder, cli)) for cli in RUNNER_CLIS)]
    return os.pathsep.join(kept)


@needs_tmux
class RunTest(unittest.TestCase):
    def setUp(self):
        self.runners = getattr(getattr(self, self._testMethodName), "runners", ("claude",))
        missing = sorted(set(self.runners) - HOOK_AGENTS)
        if missing:
            self.skipTest(f"the todo kit is not installed for {', '.join(missing)} here")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.root = base / "repo"
        self.bin = base / "bin"
        self.bin.mkdir()
        for cli in ("claude", "codex", "agy"):
            stub = self.bin / cli
            stub.write_text(STUB, encoding="utf-8")
            stub.chmod(0o755)
        self.log = base / "stub.jsonl"
        self.child_file = base / "child.pid"
        tmux_dir = base / "tmux"
        tmux_dir.mkdir()
        self.env = {**host_env(),
                    "PATH": f"{self.bin}{os.pathsep}{host_path_without_runners()}", "TMUX_TMPDIR": str(tmux_dir),
                    "STUB_LOG": str(self.log), "STUB_CHILD": str(self.child_file), "CONCLAVE_STARTUP_GRACE": "2",
                    # Never this machine's real SDK: the kit update at start has tests of its own below.
                    "CONCLAVE_KITS_CHECKED": "1", "CONCLAVE_SDK_POINTER": str(base / "no-sdk.json")}
        patch = unittest.mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.end_everything)
        for rel in ("scripts/lib/unattended.py", "scripts/unattended-preflight.py", "scripts/unattended-run.py"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(TEMPLATES / rel, self.root / rel)
        for rel in ("scripts/campaign_guard.py", "scripts/codex-campaign-hook.py", "scripts/codex-hook-trust.py",
                    "scripts/lib/todo_graph.py", *(HOOK_FILE[agent] for agent in self.runners)):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(TODO / rel, self.root / rel)
        (self.root / ".conclave").mkdir()
        self.write_profile()
        (self.root / "docs").mkdir()
        (self.root / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")
        (self.root / ".gitignore").write_text("build/\n", encoding="utf-8")
        self.todo = self.root / "todo" / "02-demo" / "TODO-01-demo.md"
        self.todo.parent.mkdir(parents=True)
        self.todo.write_text(TABLE.format(s1="[ ]", s2="[ ]"), encoding="utf-8")
        for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                     ["config", "commit.gpgsign", "false"], ["add", "-A"], ["commit", "-qm", "fixture"]):
            git(self.root, *args)

    def write_profile(self, **changes):
        (self.root / ".conclave" / "unattended.json").write_text(json.dumps({**PROFILE, **changes}),
                                                                 encoding="utf-8")

    def end_everything(self):
        for server in (TMUX, ["tmux"]):  # the runs' own server and the private default one a test may start
            subprocess.run([*server, "kill-server"], capture_output=True, timeout=30, creationflags=windowless())
        for path in (self.child_file, Path(str(self.child_file) + ".detached")):  # all a system without /proc can name
            if path.exists() and not Path("/proc/self/environ").exists():
                try:
                    os.kill(int(path.read_text()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass  # already gone
        deadline = time.monotonic() + 15
        while self.end_leftovers() and time.monotonic() < deadline:  # again: one may start a child as it is ended
            time.sleep(0.05)

    def end_leftovers(self):
        """SIGKILL every process this test started that still runs, and say how many there were: an agent and its
        children ignore the SIGHUP of a closed server, and a second start overwrites the file that names the first
        one's child. All carry this test's own `bin` folder on their PATH."""
        mine, found = os.fsencode(str(self.bin)), 0
        for entry in Path("/proc").glob("[0-9]*"):
            if int(entry.name) == os.getpid():
                continue
            try:
                handle = os.pidfd_open(int(entry.name))  # held before the look, so a reused number is never hit
            except OSError:
                continue  # it ended meanwhile
            try:
                values = (entry / "environ").read_bytes().split(b"\0")
                if any(value.startswith(b"PATH=") and mine in value[5:].split(b":") for value in values):
                    found += 1
                    kill_pidfd(handle)
            except OSError:
                pass  # it ended meanwhile, or belongs to another user
            finally:
                os.close(handle)
        return found

    @unittest.skipUnless(Path("/proc/self/environ").exists(), "needs /proc")
    def test_a_test_leaves_no_process_behind(self):
        # 2026-12-24: nine stub agents of finished tests still slept on a machine full of runs.
        children, agents = [], []
        for number in (1, 2):  # the second start overwrites the first one's child file
            agents.append(subprocess.Popen([str(self.bin / "claude")], env=self.env, start_new_session=True,
                                           stdin=subprocess.DEVNULL, creationflags=windowless()))
            self.addCleanup(agents[-1].wait, 30)
            detached, deadline = Path(str(self.child_file) + ".detached"), time.monotonic() + 15
            while not (detached.exists() and detached.read_text()) and time.monotonic() < deadline:
                time.sleep(0.05)
            children += [int(self.child_file.read_text()), int(detached.read_text())]
            if number == 1:
                self.child_file.unlink()
                detached.unlink()
        self.end_everything()
        self.assertEqual([agent.wait(30) for agent in agents], [-signal.SIGKILL] * 2)
        self.assertEqual(self.end_leftovers(), 0)
        self.assertEqual(len(set(children)), 4)
        for pid in children:  # its new parent may still have to collect it
            state = Path(f"/proc/{pid}/stat")
            self.assertTrue(not state.exists() or state.read_text().rsplit(")", 1)[1].split()[0] == "Z", pid)

    def launcher(self, *args, env=None, heartbeat=False):
        # These tests drive one start at a time; the heartbeat's own tests (HeartbeatRunTest) leave it running.
        if args[:1] == ("start",) and not heartbeat:
            args = (*args, "--no-heartbeat")
        return subprocess.run([sys.executable, str(self.root / "scripts" / "unattended-run.py"), *args],
                              capture_output=True, text=True, timeout=600, env=env or self.env,
                              creationflags=windowless())

    def tmux_has(self, name):
        return subprocess.run([*TMUX, "has-session", "-t", f"={name}"], capture_output=True,
                              timeout=30, creationflags=windowless()).returncode == 0

    def calls(self, at_least=1):
        """The stub's recorded calls, once it has made `at_least` of them: the agent starts after the launcher returns."""
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
            if len(lines) >= at_least:
                break
            time.sleep(0.1)
        return [json.loads(line) for line in lines]

    def acquire(self, session, tag=None):
        (self.root / "docs" / "phase-runs").mkdir(parents=True, exist_ok=True)
        run_file = self.root / "docs" / "phase-runs" / "run.md"
        if not run_file.exists():  # a run file is committed, as process-plan commits it
            run_file.write_text("# Run\n", encoding="utf-8")
            git(self.root, "add", "-A")
            git(self.root, "commit", "-qm", "run file")
        done = subprocess.run([sys.executable, str(self.root / "scripts" / "campaign_guard.py"), "acquire",
                               "--session", session, "--phase", "2", "--run-file", "docs/phase-runs/run.md",
                               "--cron-id", "job-1", "--generation", "g1", "--root", str(self.root)],
                              capture_output=True, text=True, timeout=60,
                              env={**self.env, **({"CONCLAVE_UNATTENDED_TAG": tag} if tag else {})},
                              creationflags=windowless())
        self.assertEqual(done.returncode, 0, done.stderr)

    def guard(self):
        path = self.root / "build" / "claude-campaign-guard.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def run_module(self):
        spec = importlib.util.spec_from_file_location("installed_run", self.root / "scripts" / "unattended-run.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        prior = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec.loader.exec_module(module)
        finally:
            sys.dont_write_bytecode = prior
        return module

    def marker(self):
        return json.loads((self.root / "build" / "unattended-run.json").read_text(encoding="utf-8"))

    def wait_child(self, detached=False):
        path = Path(str(self.child_file) + ".detached") if detached else self.child_file
        deadline = time.monotonic() + 15
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        return int(path.read_text())

    def wait_gone(self, pid, seconds=15):
        deadline = time.monotonic() + seconds
        while not gone(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        return gone(pid)

    def test_start_runs_the_agent_in_tmux_that_outlives_the_launcher(self):
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS profile", done.stdout)
        # The launcher has exited; the run is still there.
        self.assertTrue(self.tmux_has("demo-run"))
        marker = self.marker()
        claim = json.loads((self.root / "build" / "unattended-launch.json").read_text(encoding="utf-8"))
        self.assertEqual((marker["tmux_session"], marker["agent"], marker["resumed"]), ("demo-run", "claude", False))
        self.assertEqual((claim["session"], claim["tmux_session"], claim["pid"]),
                         (marker["session"], "demo-run", marker["pgid"]))
        call = self.calls()[0]
        self.assertEqual(call["argv"][call["argv"].index("--session-id") + 1], marker["session"])
        self.assertEqual(call["argv"][-1], PROMPT)
        self.assertEqual(call["inside"], "1")
        limit = subprocess.run([*TMUX, "show-options", "-v", "-t", "=demo-run:", "history-limit"],
                               capture_output=True, text=True, timeout=30, creationflags=windowless()).stdout.strip()
        self.assertEqual(limit, "50000")
        mouse = subprocess.run([*TMUX, "show-options", "-v", "-t", "=demo-run:", "mouse"],
                               capture_output=True, text=True, timeout=30, creationflags=windowless()).stdout.strip()
        self.assertEqual(mouse, "on", "an attached window could not scroll with the wheel")
        again = self.launcher("start")
        self.assertEqual(again.returncode, 1)
        self.assertIn("already running", again.stderr)

    @runners("codex")
    def test_an_agent_cli_older_than_the_recorded_flags_starts_nothing(self):
        # Completion review of D02 T02 §6: the version refusal was tested in the preflight alone.
        self.use_codex()
        done = self.launcher("start", env={**self.env, "STUB_VERSION": "codex-cli 0.150.1"})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("FAIL version codex: 0.150.1, older than 0.166.0", done.stdout)
        self.assertIn("nothing was started", done.stdout)
        self.assertFalse(self.log.exists(), "the agent was started")
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_a_failed_preflight_starts_nothing(self):
        (self.root / "dirty.txt").write_text("x", encoding="utf-8")
        done = self.launcher("start")
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAIL git-clean", done.stdout)
        self.assertIn("nothing was started", done.stdout)
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_a_dead_run_is_resumed_and_a_resume_that_fails_starts_fresh(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()["session"]
        self.calls(1)  # the agent has started before its session is killed
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((self.marker()["session"], self.marker()["resumed"]), (first, True))
        resumed = self.calls(2)[-1]["argv"]
        self.assertEqual(resumed[resumed.index("--resume") + 1], first)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        env = {**self.env, "STUB_RESUME_FAILS": "1"}
        done = self.launcher("start", env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("did not stay up (the agent exited 1", done.stdout)
        self.assertIn("starting a fresh session", done.stdout)
        fresh = self.marker()
        self.assertNotEqual(fresh["session"], first)
        self.assertFalse(fresh["resumed"])
        calls = self.calls(4)  # the first start, the resume, the failed resume and the fresh start
        self.assertEqual(len(calls), 4, [c["argv"][4:6] for c in calls])
        self.assertIn("--resume", calls[2]["argv"])
        self.assertEqual(calls[3]["argv"][calls[3]["argv"].index("--session-id") + 1], fresh["session"])

    def test_status_for_a_live_and_a_stopped_run(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        lines = dict(line.split(": ", 1) for line in self.launcher("status").stdout.splitlines())
        self.assertTrue(lines["run"].startswith("live"))
        self.assertEqual(lines["session"], self.marker()["session"])
        self.assertEqual(lines["guard"], "none")
        self.assertEqual(lines["health"], "none")
        self.assert_stopped()
        lines = dict(line.split(": ", 1) for line in self.launcher("status").stdout.splitlines())
        self.assertTrue(lines["run"].startswith("stopped"))
        self.assertEqual(lines["session"], "none")

    def test_a_stop_whose_window_closes_still_finishes(self):
        # 2026-11-18: the Stop shortcut's window was closed mid-stop; the stop died after ending the guard and left
        # the marker and the heartbeat. Here its output goes nowhere from the start and it is hung up mid-stop.
        self.assertEqual(self.launcher("start").returncode, 0)
        self.acquire(self.marker()["session"])
        subprocess.run([*TMUX, "new-session", "-d", "-s", "demo-heartbeat",
                        "-e", f"CONCLAVE_UNATTENDED_ROOT={self.root.resolve()}", "sleep 300"],
                       check=True, timeout=30, creationflags=windowless())
        stopping = subprocess.Popen([sys.executable, str(self.root / "scripts" / "unattended-run.py"), "stop"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env,
                                    creationflags=windowless())
        stopping.stdout.close()
        stopping.stderr.close()
        ended = self.root / "build" / "claude-campaign-ended.json"
        deadline = time.monotonic() + 60
        while not ended.exists() and stopping.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        if stopping.poll() is None:
            stopping.send_signal(signal.SIGHUP)
        stopping.wait(timeout=120)
        self.assertFalse((self.root / "build" / "unattended-run.json").exists(), "the stop left the run's marker")
        self.assertFalse((self.root / "build" / "claude-campaign-guard.json").exists(), "the stop left the guard")
        self.assertFalse(self.tmux_has("demo-heartbeat"), "the stop left the heartbeat")
        self.assertFalse(self.tmux_has("demo-run"))

    def test_stop_ends_the_guard_the_sessions_and_the_whole_group(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        session = self.marker()["session"]
        child = self.wait_child()
        detached = self.wait_child(detached=True)
        self.acquire(session)
        subprocess.run([*TMUX, "new-session", "-d", "-s", "demo-heartbeat",
                        "-e", f"CONCLAVE_UNATTENDED_ROOT={self.root.resolve()}", "sleep 300"],
                       check=True, timeout=30, creationflags=windowless())
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("guard ended", done.stdout)
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertFalse(self.tmux_has("demo-heartbeat"))
        deadline = time.monotonic() + 15
        while not gone(child) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(gone(child), "the agent's child outlived the stop")
        self.assertTrue(self.wait_gone(detached), "a child in its own session outlived the stop")
        for rel in ("build/claude-campaign-guard.json", "build/unattended-run.json", "build/unattended-launch.json"):
            self.assertFalse((self.root / rel).exists(), rel)

    def test_a_resume_ends_the_crashed_runs_leftovers_first(self):
        # Round 1 of D02 T02 §5: the old processes survived a lost tmux session and ran beside the resumed agent.
        self.assertEqual(self.launcher("start").returncode, 0)
        old_child, old_detached = self.wait_child(), self.wait_child(detached=True)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        time.sleep(0.5)
        self.assertFalse(gone(old_child), "the stub's child should outlive the tmux session (it ignores SIGHUP)")
        self.child_file.unlink()
        Path(str(self.child_file) + ".detached").unlink()
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.wait_gone(old_child), "the crashed run's child ran on beside the resumed run")
        self.assertTrue(self.wait_gone(old_detached), "the crashed run's detached child ran on")

    def test_a_guard_that_does_not_end_keeps_the_runs_state(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        self.acquire(self.marker()["session"])
        run = self.run_module()
        refused = subprocess.CompletedProcess([], 2, stdout="", stderr="campaign-guard: the guard lock timed out")
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(run, "_end_guard", return_value=refused):
            self.assertEqual(run.stop(self.root, out), 1)
        self.assertIn("guard not ended", out.getvalue())
        self.assertTrue((self.root / "build" / "unattended-run.json").exists(), "the marker was dropped")
        self.assertTrue((self.root / "build" / "unattended-launch.json").exists(), "the claim was dropped")
        done = self.launcher("stop")  # the second stop finds the session again and ends the guard
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNone(self.guard())

    def test_a_preflight_that_overruns_is_ended_with_its_children(self):
        # Round 1 of D02 T02 §5: a fixed 900 s limit killed the preflight alone and raised TimeoutExpired.
        run = self.run_module()
        fake = Path(self._tmp.name) / "fake-scripts"
        fake.mkdir()
        pid_file = Path(self._tmp.name) / "preflight-child.pid"
        (fake / "unattended-preflight.py").write_text(
            "import subprocess, sys, time\n"
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            f"open({str(pid_file)!r}, 'w').write(str(c.pid))\n"
            "print('PASS profile: slow', flush=True)\n"
            "time.sleep(120)\n", encoding="utf-8")
        with unittest.mock.patch.object(run, "HERE", fake), \
                unittest.mock.patch.object(run, "PREFLIGHT_SLACK_SECONDS", 2):
            out = __import__("io").StringIO()
            code = run.run_preflight(self.root, None, PROFILE, out)
        report = out.getvalue()
        self.assertEqual(code, 1)
        self.assertIn("PASS profile: slow", report)
        self.assertIn("FAIL preflight: ran past 2s", report)
        self.assertTrue(self.wait_gone(int(pid_file.read_text())), "the preflight's child outlived it")
        limit_profile = {**PROFILE, "preflight": [{"name": "build", "command": ["true"], "timeout_seconds": 1800}]}
        with unittest.mock.patch.object(run.subprocess, "Popen", side_effect=RuntimeError("stop here")) as popen:
            with self.assertRaises(RuntimeError):
                run.run_preflight(self.root, None, limit_profile, __import__("io").StringIO())
        self.assertEqual(popen.call_count, 1)

    def test_the_preflights_lines_show_as_they_come(self):
        # 2026-11-24: Impossible SDK's preflight takes 65 s (its build), and `start` printed nothing until it ended, so
        # the campaign shortcut looked like a blank window and was closed before the run started.
        run = self.run_module()
        go = Path(self._tmp.name) / "go"
        self.write_profile(preflight=[{"name": "build", "timeout_seconds": 60, "command": [
            sys.executable, "-c", f"import os, time\nwhile not os.path.exists({str(go)!r}): time.sleep(0.1)"]}])  # ended by its 60 s limit
        git(self.root, "commit", "-qam", "a check that waits for the test")
        proc = subprocess.Popen([sys.executable, str(self.root / "scripts" / "unattended-run.py"), "start",
                                 "--no-heartbeat"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                env=self.env, start_new_session=True, creationflags=windowless())
        # Ctrl+C, which the launcher answers by ending the preflight and its check, each in a session of its own.
        stop = __import__("threading").Timer(120, lambda: os.killpg(proc.pid, signal.SIGINT))
        stop.start()
        try:
            seen = []
            # Until the check is announced: the build's own line cannot come before `go`, so a launcher that holds the
            # report back reaches the check's 60 s timeout instead, and its first line is already too late.
            started = time.monotonic()
            for line in proc.stdout:
                seen.append(line.rstrip())
                if line.startswith("RUN check build"):
                    break
            waited = time.monotonic() - started
            self.assertLess(waited, 45, seen)
            self.assertEqual(seen[-1], "RUN check build: up to 60s")
            self.assertTrue(any(line.startswith("PASS profile") for line in seen), seen)
            go.write_text("", encoding="utf-8")
            rest = proc.stdout.read()
            self.assertEqual(proc.wait(timeout=60), 0, rest)
            self.assertIn("PASS check build: exit 0", rest)
        finally:
            stop.cancel()
            go.write_text("", encoding="utf-8")  # whatever failed, the check ends with the test
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
                try:
                    proc.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            proc.stdout.close()

    def end_pid(self, pid_file):
        try:
            os.kill(int(pid_file.read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass  # never written, or already gone

    def test_a_preflight_that_never_stops_writing_is_ended_at_the_limit(self):
        # Review of the streaming change: a pipe that always has more to read kept the limit from being looked at.
        run = self.run_module()
        fake = Path(self._tmp.name) / "fake-scripts"
        fake.mkdir()
        (fake / "unattended-preflight.py").write_text(
            "import time\nend = time.monotonic() + 20\n"
            "while time.monotonic() < end: print('x' * 4000, flush=True)\n", encoding="utf-8")
        out = unittest.mock.Mock()
        out.flush.side_effect = lambda: time.sleep(0.005)  # slower than the writer, so the pipe is never empty
        started = time.monotonic()
        with unittest.mock.patch.object(run, "HERE", fake), \
                unittest.mock.patch.object(run, "PREFLIGHT_SLACK_SECONDS", 2):
            code = run.run_preflight(self.root, None, PROFILE, out)
        self.assertEqual(code, 1)
        self.assertLess(time.monotonic() - started, 15)

    def test_a_preflight_whose_child_holds_its_pipe_is_ended_at_the_limit(self):
        # Review of the streaming change: a reader that waits for the pipe's end waits for whoever holds it, not only
        # for the preflight, which has exited here.
        run = self.run_module()
        fake = Path(self._tmp.name) / "fake-scripts"
        fake.mkdir()
        pid_file = Path(self._tmp.name) / "holder.pid"
        (fake / "unattended-preflight.py").write_text(
            "import subprocess, sys\n"
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], start_new_session=True)\n"
            f"open({str(pid_file)!r}, 'w').write(str(c.pid))\n"
            "print('PASS profile: done', flush=True)\n", encoding="utf-8")
        self.addCleanup(lambda: self.end_pid(pid_file))
        out = __import__("io").StringIO()
        started = time.monotonic()
        with unittest.mock.patch.object(run, "HERE", fake), \
                unittest.mock.patch.object(run, "PREFLIGHT_SLACK_SECONDS", 2):
            code = run.run_preflight(self.root, None, PROFILE, out)
        self.assertEqual(code, 1, out.getvalue())
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual(out.getvalue().splitlines(),
                         ["PASS profile: done", "FAIL preflight: ran past 2s; it and its checks were ended"])
        self.assertTrue(self.wait_gone(int(pid_file.read_text())), "the pipe's holder outlived the preflight")

    def test_a_fallback_whose_old_guard_cannot_be_ended_starts_nothing(self):
        # Completion review of D02 T02 §5: the fresh session started anyway and the marker lost its owner.
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()["session"]
        self.calls(1)
        self.acquire(first)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        run = self.run_module()
        refused = subprocess.CompletedProcess([], 2, stdout="", stderr="campaign-guard: the guard lock timed out")
        with unittest.mock.patch.dict(os.environ, {"STUB_RESUME_FAILS": "1"}), \
                unittest.mock.patch.object(run, "_end_guard", return_value=refused):
            with self.assertRaises(run.RunError) as caught:
                run.start(self.root, out=io.StringIO(), supervise=False)
        self.assertIn("could not be ended", str(caught.exception))
        self.assertFalse(self.tmux_has("demo-run"), "a fresh session started beside the crashed run's guard")
        self.assertEqual(self.marker()["session"], first, "the marker lost the crashed session")
        self.assertEqual(self.guard()["session_id"], first)

    def test_a_cancelled_preflight_ends_its_detached_profile_check(self):
        # Completion review of D02 T02 §5: profile checks run in sessions of their own, outside the preflight's group.
        pids = Path(self._tmp.name) / "check.pids"
        check = ("import os, subprocess, sys, time; "
                 "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)']); "
                 f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}'); time.sleep(300)")
        profile = {**PROFILE, "preflight": [{"name": "build", "command": [sys.executable, "-c", check],
                                             "timeout_seconds": 60}]}
        self.write_profile(**profile)
        git(self.root, "commit", "-qam", "a slow check")
        run = self.run_module()
        with unittest.mock.patch.object(run, "PREFLIGHT_SLACK_SECONDS", -50):  # a 10 s limit, under the check's 60
            out = __import__("io").StringIO()
            code = run.run_preflight(self.root, None, profile, out)
        self.assertEqual(code, 1)
        self.assertIn("FAIL preflight: ran past 10s", out.getvalue())
        check_pid, child_pid = (int(p) for p in pids.read_text().split())
        self.assertTrue(self.wait_gone(check_pid), "the detached profile check outlived its preflight")
        self.assertTrue(self.wait_gone(child_pid), "the profile check's child outlived its preflight")
    def test_a_right_click_in_the_runs_window_cannot_end_the_run(self):
        # 2026-11-24: a right click made to paste opened tmux's pane menu, and its Kill row ended a six-hour run.
        import fcntl, pty, select, struct, termios  # POSIX only, as this class's tmux is
        self.assertEqual(self.launcher("start").returncode, 0)
        pid, fd = pty.fork()
        if pid == 0:
            os.environ.update(TERM="xterm-256color")
            os.execvp("tmux", [*TMUX, "attach-session", "-t", "=demo-run"])
        shown = b""

        def read(seconds):
            nonlocal shown
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if select.select([fd], [], [], 0.05)[0]:
                    try:
                        shown += os.read(fd, 65536)
                    except OSError:
                        return
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
            deadline = time.monotonic() + 15
            while b"\x1b[?1006h" not in shown and time.monotonic() < deadline:
                read(0.2)
            self.assertIn(b"\x1b[?1006h", shown, "the client did not attach with the mouse on")
            os.write(fd, b"\x1b[<2;20;10M")  # the right button pressed, and held while X picks the menu's Kill
            read(0.5)
            os.write(fd, b"X")
            read(1)
            self.assertTrue(self.tmux_has("demo-run"), "a right click and X ended the run")
            self.assertNotIn(b"Kill", shown)
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)

    def test_start_hung_up_ends_the_preflight_and_its_detached_children(self):
        pids = Path(self._tmp.name) / "hup.pids"
        check = ("import os, subprocess, sys, time; "
                 "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)']); "
                 f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}'); time.sleep(300)")
        self.write_profile(preflight=[{"name": "build", "command": [sys.executable, "-c", check],
                                       "timeout_seconds": 120}])
        git(self.root, "commit", "-qam", "a slow check")
        proc = subprocess.Popen([sys.executable, str(self.root / "scripts" / "unattended-run.py"), "start"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.env,
                                creationflags=windowless())
        try:
            deadline = time.monotonic() + 30
            while not (pids.exists() and len(pids.read_text().split()) == 2) and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertTrue(pids.exists(), "the preflight check did not start")
            proc.send_signal(signal.SIGHUP)
            proc.wait(timeout=30)
            for child in pids.read_text().split():
                self.assertTrue(self.wait_gone(int(child)), "a preflight check outlived the hung-up start")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for child in pids.read_text().split() if pids.exists() else []:
                try:
                    os.kill(int(child), signal.SIGKILL)
                except ProcessLookupError:
                    pass  # ended, as it should be

    def test_an_agent_that_exits_at_once_is_reported_and_leaves_nothing(self):
        done = self.launcher("start", env={**self.env, "STUB_EXIT": "1"})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("the agent exited 3", done.stderr)
        self.assertIn("stub agent: cannot start", done.stderr)
        self.assertFalse(self.tmux_has("demo-run"))
        for rel in ("build/unattended-run.json", "build/unattended-launch.json"):
            self.assertFalse((self.root / rel).exists(), rel)

    def test_a_state_write_that_fails_ends_the_run_it_started(self):
        run = self.run_module()
        with unittest.mock.patch.object(run.lib, "write_claim", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(run.RunError) as caught:
                run.start(self.root, out=io.StringIO(), supervise=False)
        self.assertIn("could not be written", str(caught.exception))
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertTrue(gone(self.wait_child()), "the started agent's child outlived the failed start")
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_a_tmux_failure_leaves_no_session(self):
        run = self.run_module()
        real = run.tmux

        def failing(*args, check=False):
            if args[0] == "new-window":
                raise run.RunError("tmux new-window failed: injected")
            return real(*args, check=check)
        with unittest.mock.patch.object(run, "tmux", failing):
            with self.assertRaises(run.RunError):
                run.start(self.root, out=io.StringIO(), supervise=False)
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_a_resume_keeps_the_crashed_runs_guard_and_a_fresh_start_ends_it(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()["session"]
        self.calls(1)
        self.acquire(first)  # the crashed run held its guard
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS campaign-guard", done.stdout)
        self.assertEqual(self.guard()["session_id"], first, "the resumed run keeps its guard")
        self.calls(2)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start", env={**self.env, "STUB_RESUME_FAILS": "1"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("the crashed run's guard ended", done.stdout)
        self.assertIsNone(self.guard(), "a fresh session cannot take the crashed one's guard, so it was ended")
        self.assertNotEqual(self.marker()["session"], first)

    def test_stop_under_the_lock_once_then_a_no_op(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        holder = subprocess.Popen([sys.executable, "-c", (
            "import importlib.util, time\n"
            f"spec = importlib.util.spec_from_file_location('u', {str(self.root / 'scripts/lib/unattended.py')!r})\n"
            "u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)\n"
            f"with u.launch_lock({str(self.root)!r}):\n"
            "    print('held', flush=True); time.sleep(60)\n")], stdout=subprocess.PIPE, text=True,
            creationflags=windowless())
        self.assertEqual(holder.stdout.readline().strip(), "held")
        refused = self.launcher("stop")
        holder.kill()
        holder.wait()
        holder.stdout.close()
        self.assertEqual(refused.returncode, 1)
        self.assertIn("unattended-launch.lock", refused.stderr)
        self.assertTrue(self.tmux_has("demo-run"), "a stop beside a launch must change nothing")
        self.assert_stopped()
        again = self.launcher("stop")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("with no marker", again.stdout)

    def test_a_stop_waits_out_a_brief_hold_of_the_launch_lock(self):
        # The heartbeat holds the launch lock for a moment on every tick; a stop that met it was refused (CI red on
        # 2026-11-14 and 2026-11-16 in test_an_ordinary_start_runs_one_heartbeat_and_stop_removes_it).
        self.assertEqual(self.launcher("start").returncode, 0)
        holder = subprocess.Popen([sys.executable, "-c", (
            "import importlib.util, time\n"
            f"spec = importlib.util.spec_from_file_location('u', {str(self.root / 'scripts/lib/unattended.py')!r})\n"
            "u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)\n"
            f"with u.launch_lock({str(self.root)!r}):\n"
            "    print('held', flush=True); time.sleep(1)\n")], stdout=subprocess.PIPE, text=True,
            creationflags=windowless())
        self.addCleanup(lambda: (holder.kill(), holder.wait(), holder.stdout.close()))
        self.assertEqual(holder.stdout.readline().strip(), "held")
        self.assert_stopped()
        self.assertTrue(self.wait_session_gone("demo-run"), "the stop that waited for the lock ended the run")

    def test_stop_keeps_another_sessions_guard_and_follows_the_marker_over_a_renamed_profile(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        self.acquire("someone-else")
        self.write_profile(name="renamed")
        git(self.root, "commit", "-qam", "rename")
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("belongs to session someone-else", done.stdout)
        self.assertEqual(self.guard()["session_id"], "someone-else")
        self.assertFalse(self.tmux_has("demo-run"), "stop followed the profile's new name, not the run's")

    def test_status_shows_the_recorded_values_and_an_unknown_state(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.acquire(marker["session"])
        lines = dict(line.split(": ", 1) for line in self.launcher("status").stdout.splitlines())
        self.assertEqual(lines["started"], marker["started"])
        guard = self.guard()
        self.assertEqual(lines["guard"], f"phase 2, run {guard['run_id']}, session {marker['session']}")
        run = self.run_module()
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(run.lib, "tmux_session_exists", return_value=None):
            run.status(self.root, out)
        self.assertIn("run: unknown (tmux could not be asked)", out.getvalue())

    def test_attach_to_an_absent_session_is_refused(self):
        done = self.launcher("attach", "--watch")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not running", done.stderr)

    def use_codex(self):
        self.write_profile(agent="codex", model="gpt-6.2-astra", effort="xhigh")  # setUp seeded its hook
        # Codex's approval of the hook goes through its app-server, which test_codex_hook.py drives against a stub
        # server; here the trust script reports the hook trusted, as it does once Codex has approved it.
        (self.root / "scripts" / "codex-hook-trust.py").write_text(
            "print('codex-hook-trust: trusted: .codex/hooks.json:stop:0:0')\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "a codex run")

    @runners("codex")
    def test_a_codex_run_is_tagged_resumed_by_its_guards_session_and_stopped(self):
        # D02 T02 §6: Codex chooses its own session id; the guard it acquires carries the run's tag.
        self.use_codex()
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.assertIsNone(marker["agent_session"])
        first = self.calls(1)[0]
        self.assertEqual((first["cli"], first["tag"]), ("codex", marker["session"]))
        self.acquire("codex-thread-1", tag=marker["session"])  # the hook inside the run, with Codex's own id
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        resumed = self.calls(2)[-1]["argv"]
        self.assertEqual(resumed[:2], ["resume", "-m"])
        self.assertEqual(resumed[resumed.index("--") + 1], "codex-thread-1")
        self.assertEqual((self.marker()["session"], self.marker()["agent_session"]), (marker["session"],
                                                                                       "codex-thread-1"))
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("guard ended", done.stdout)
        self.assertIsNone(self.guard())

    @runners("codex")
    def test_a_codex_run_without_a_guard_starts_fresh_and_leaves_another_runs_guard(self):
        self.use_codex()
        self.assertEqual(self.launcher("start").returncode, 0)
        tag = self.marker()["session"]
        self.calls(1)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start")  # the agent died before it took a guard: nothing to resume
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        fresh = self.calls(2)[-1]["argv"]
        self.assertNotEqual(fresh[0], "resume")
        self.assertNotEqual(self.marker()["session"], tag)
        self.acquire("someone-else", tag="another-run")
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.guard()["session_id"], "someone-else", "stop ended another run's guard")

    def test_a_marker_from_before_agent_session_still_stops_its_run(self):
        # Round 1 of D02 T02 §6: a §5 marker (no agent_session) became unreadable, and stop lost the run's group.
        self.assertEqual(self.launcher("start").returncode, 0)
        child = self.wait_child()
        path = self.root / "build" / "unattended-run.json"
        old = json.loads(path.read_text(encoding="utf-8"))
        del old["agent_session"]
        path.write_text(json.dumps(old), encoding="utf-8")
        marker, problem = self.run_module().read_marker(self.root)
        self.assertIsNone(problem)
        self.assertEqual(marker["agent_session"], old["session"])
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.wait_gone(child), "stop lost the old marker's process group")

    def test_a_recovery_that_fails_is_not_read_as_a_run_that_ended(self):
        # Round 1 of D02 T02 §7: the launcher's own guard end left an end record, and the heartbeat then stopped.
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()["session"]
        self.calls(1)
        self.acquire(first)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start", env={**self.env, "STUB_RESUME_FAILS": "1", "STUB_EXIT": "1"})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)  # the resume and the fresh start both fail
        self.assertIn("the crashed run's guard ended", done.stdout)
        run = self.run_module()
        marker, _ = run.read_marker(self.root)
        self.assertEqual(marker["session"], first, "the failed recovery lost the run")
        self.assertFalse(run.run_finished(self.root, marker), "a failed recovery reads as a run that ended")
    @runners("claude", "codex")
    def test_a_run_whose_profile_changed_agent_starts_that_agent_fresh(self):
        # Round 1 of D02 T02 §6 + D00 T06 §8 (one writer model per campaign): changing agent/model on a crashed run
        # refuses resume and never runs `codex resume <first>`; stopping first lets the new agent start fresh.
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()["session"]
        self.calls(1)
        self.acquire(first)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        self.use_codex()
        refused = self.launcher("start")
        self.assertNotEqual(refused.returncode, 0, refused.stdout + refused.stderr)
        self.assertIn("used writer 'claude'", refused.stdout + refused.stderr)
        self.assertIn("stop", refused.stdout + refused.stderr)
        self.assertEqual(self.marker()["session"], first)
        self.assertEqual(self.launcher("stop").returncode, 0)
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        call = self.calls(2)[-1]
        self.assertEqual(call["cli"], "codex")
        self.assertNotIn("resume", call["argv"])
        self.assertNotIn(first, call["argv"])
        self.assertIsNone(self.guard())
    def test_no_real_runner_cli_is_within_reach_of_the_launcher(self):
        # Found 2026-11-13 on a host with a real agy: a test that removed its stub started the real one.
        for cli in ("claude", "codex", "agy"):
            self.assertEqual(shutil.which(cli), str(self.bin / cli))
            (self.bin / cli).unlink()
            self.assertIsNone(shutil.which(cli), f"a real {cli} is on the launcher's PATH")
        for tool in ("git", "tmux"):
            self.assertIsNotNone(shutil.which(tool), tool)

    def with_runners(self):
        """A profile with a runner for each non-default runner the case declares (setUp seeded their hooks)."""
        settings = {"agy": {"model": "gemini-4-neon-medium", "effort": "medium"},
                    "codex": {"model": "gpt-6.2-astra", "effort": "xhigh"}}
        chosen = [agent for agent in self.runners if agent in settings]
        self.write_profile(runners={agent: settings[agent] for agent in chosen})
        if "codex" in chosen:
            (self.root / "scripts" / "codex-hook-trust.py").write_text(
                "print('codex-hook-trust: trusted: .codex/hooks.json:stop:0:0')\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "the runners")

    @runners("agy")
    def test_start_on_the_agy_runner_uses_its_model_and_no_effort(self):
        # D02 T02 §10: the shortcut of each runner starts the run with --agent.
        self.with_runners()
        done = self.launcher("start", "--agent", "agy")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS version agy", done.stdout)
        call = self.calls(1)[0]
        self.assertEqual((call["cli"], call["argv"][:1]), ("agy", ["--model=gemini-4-neon-medium"]))
        self.assertFalse([a for a in call["argv"] if a.startswith("--effort")], call["argv"])
        self.assertEqual(self.marker()["agent"], "agy")
        self.assert_stopped()

    @runners("codex")
    def test_start_on_the_codex_runner_uses_its_model_and_effort(self):
        self.with_runners()
        done = self.launcher("start", "--agent", "codex")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        call = self.calls(1)[0]
        self.assertEqual(call["cli"], "codex")
        self.assertIn("gpt-6.2-astra", call["argv"])
        self.assertIn('model_reasoning_effort="xhigh"', call["argv"])
        self.assertEqual(self.marker()["agent"], "codex")
        self.assert_stopped()

    @runners("agy")
    def test_the_preflight_checks_the_chosen_runner(self):
        self.with_runners()
        (self.bin / "agy").unlink()  # every other runner's stub is ready; the chosen one is not
        done = self.launcher("start", "--agent", "agy")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("FAIL tool agy", done.stdout)
        self.assertFalse(self.log.exists(), "an agent started past a failed preflight")

    @runners()  # refused before any preflight: no runner's hook is needed
    def test_an_agent_the_profile_names_no_runner_for_is_refused(self):
        done = self.launcher("start", "--agent", "codex")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("runners.codex: the profile names no runner for codex", done.stderr)
        self.assertFalse(self.log.exists())

    @runners("agy")
    def test_an_antigravity_run_starts_with_its_prompt(self):
        self.write_profile(agent="agy", model="gemini-4-argon-high", effort="high")
        git(self.root, "commit", "-qam", "an antigravity run")
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        call = self.calls(1)[0]
        self.assertEqual(call["cli"], "agy")
        self.assertFalse([a for a in call["argv"] if a.startswith("--effort")], call["argv"])
        self.assertEqual(call["argv"][-1], f"--prompt-interactive={PROMPT}")

    @runners("agy")
    def test_orchestrator_top_level_and_runner_profiles_start_and_resume_without_effort(self):
        self.write_profile(agent="agy", model="gemini-pro-orchestrator", effort="medium")
        git(self.root, "commit", "-qam", "invalid top-level orchestrator effort")
        bad = self.launcher("start")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("manages its own effort and rejects --effort", bad.stderr)
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertFalse(self.log.exists())

        self.write_profile(runners={"agy": {"model": "gemini-pro-orchestrator", "effort": "medium"}})
        git(self.root, "commit", "-qam", "invalid runner orchestrator effort")
        bad_runner = self.launcher("start", "--agent", "agy")
        self.assertEqual(bad_runner.returncode, 1, bad_runner.stdout + bad_runner.stderr)
        self.assertIn("manages its own effort and rejects --effort", bad_runner.stderr)
        self.assertFalse(self.log.exists())

        self.write_profile(agent="agy", model="gemini-pro-orchestrator", effort=None)
        git(self.root, "commit", "-qam", "valid top-level orchestrator")
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS profile", done.stdout)
        self.assertIn("PASS version agy", done.stdout)
        call = self.calls(1)[0]
        self.assertEqual(call["cli"], "agy")
        self.assertIn("--model=gemini-pro-orchestrator", call["argv"])
        self.assertFalse([a for a in call["argv"] if a.startswith("--effort")], call["argv"])
        self.assertEqual(call["argv"][-1], f"--prompt-interactive={PROMPT}")

        first_tag = self.marker()["session"]
        self.acquire("conv-orch-1", tag=first_tag)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        resumed = self.launcher("start")
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertTrue(self.marker()["resumed"])
        call2 = self.calls(2)[-1]
        self.assertEqual(call2["cli"], "agy")
        self.assertIn("--model=gemini-pro-orchestrator", call2["argv"])
        self.assertIn("--conversation=conv-orch-1", call2["argv"])
        self.assertFalse([a for a in call2["argv"] if a.startswith("--effort")], call2["argv"])
        self.assertEqual(call2["argv"][-1], f"--prompt-interactive={self.run_module().RESUME_PROMPT}")
        self.assert_stopped()

        self.write_profile(runners={"agy": {"model": "gemini-pro-orchestrator-preview", "effort": None}})
        git(self.root, "commit", "-qam", "valid orchestrator runner")
        runner_done = self.launcher("start", "--agent", "agy")
        self.assertEqual(runner_done.returncode, 0, runner_done.stdout + runner_done.stderr)
        self.assertIn("PASS profile", runner_done.stdout)
        self.assertIn("PASS version agy", runner_done.stdout)
        call3 = self.calls(3)[-1]
        self.assertEqual(call3["cli"], "agy")
        self.assertIn("--model=gemini-pro-orchestrator-preview", call3["argv"])
        self.assertFalse([a for a in call3["argv"] if a.startswith("--effort")], call3["argv"])
        self.assertEqual(self.marker()["agent"], "agy")
        self.assert_stopped()



    def test_a_crashed_runs_unfinished_edit_survives_its_resume(self):
        # Plan review of D02 T02 §7: the clean-tree check refused to resume a run killed mid-edit.
        self.assertEqual(self.launcher("start").returncode, 0)
        self.calls(1)
        edited = self.root / "docs" / "unattended-prompt.md"
        edited.write_text(PROMPT + "An edit the run had not committed.\n", encoding="utf-8")
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("kept for the resumed run", done.stdout)
        self.assertTrue(self.marker()["resumed"])
        self.assertIn("An edit the run had not committed.", edited.read_text(encoding="utf-8"))

    def assert_stopped(self):
        """A stop that must succeed. A failure shows what the launcher said: CI went red on 2026-11-14 on a bare
        exit code 1 here, in a test that passes on every rerun, with nothing to say which refusal it was."""
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def heartbeat_cli(self, *args):
        return subprocess.run([sys.executable, str(self.root / "scripts" / "unattended-run.py"), "heartbeat", *args],
                              capture_output=True, text=True, timeout=300, env=self.env, creationflags=windowless())


    def wait_session_gone(self, name, seconds=30):
        deadline = time.monotonic() + seconds
        while self.tmux_has(name) and time.monotonic() < deadline:
            time.sleep(0.2)
        return not self.tmux_has(name)





    def idle_tmux(self, run, idle, now_of):
        """tmux as the run sees it, except that its window reports `idle` seconds without activity."""
        real = run.tmux

        def tmux(*args, check=False):
            if args[0] == "display-message" and "#{window_activity}" in args:
                return subprocess.CompletedProcess(args, 0, stdout=f"{int(now_of() - idle)}\n", stderr="")
            return real(*args, check=check)
        return tmux

    def test_an_ordinary_start_runs_one_heartbeat_and_stop_removes_it(self):
        done = self.launcher("start", heartbeat=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("heartbeat running in tmux session demo-heartbeat", done.stdout)
        self.assertEqual(self.launcher("start", heartbeat=True).returncode, 1)  # already running: no second one
        sessions = subprocess.run([*TMUX, "ls", "-F", "#{session_name}"], capture_output=True, text=True,
                                  timeout=30, creationflags=windowless()).stdout.split()
        self.assertEqual(sorted(sessions), ["demo-heartbeat", "demo-run"])
        self.assert_stopped()
        self.assertFalse(self.tmux_has("demo-heartbeat"))

    def test_a_killed_run_is_recorded_as_ended_and_never_restarted(self):
        # Owner decision 2026-11-12: a crash ends a run; the heartbeat stops what it started and restarts nothing.
        self.write_profile(tick_seconds=1)
        git(self.root, "commit", "-qam", "a one-second tick")
        self.assertEqual(self.launcher("start", heartbeat=True).returncode, 0)
        marker = self.marker()
        child, detached = self.wait_child(), self.wait_child(detached=True)
        self.acquire(marker["session"], tag=marker["session"])
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        self.assertTrue(self.wait_session_gone("demo-heartbeat"), "the heartbeat did not end with its dead run")
        time.sleep(3)
        self.assertEqual(len(self.calls(1)), 1, "the dead run was started again")
        self.assertFalse(self.tmux_has("demo-run"))
        self.assertTrue(self.wait_gone(child) and self.wait_gone(detached), "the dead run's processes kept running")
        self.assertIsNone(self.guard(), "the dead run's guard was left held")
        for rel in ("build/unattended-run.json", "build/unattended-launch.json"):
            self.assertFalse((self.root / rel).exists(), rel)
        state = json.loads((self.root / "build" / "unattended-heartbeat.json").read_text(encoding="utf-8"))
        self.assertEqual(state["ended"]["reason"], "its session is gone")
        done = self.launcher("start")  # only the operator starts a run, and this one starts fresh
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotEqual(self.marker()["session"], marker["session"])
        self.assertIn("--session-id", self.calls(2)[-1]["argv"])

    def test_nothing_resumes_a_dead_session_or_a_crashed_agent_over_twenty_ticks(self):
        # D02 T02 §9: a run never restarts itself (owner decision 2026-11-12).
        for how in ("its tmux session is killed", "its agent crashes"):
            with self.subTest(how):
                self.end_everything()
                self.log.unlink(missing_ok=True)
                self.assertEqual(self.launcher("start").returncode, 0)
                marker = self.marker()
                self.calls(1)
                if how == "its agent crashes":
                    os.killpg(marker["pgid"], signal.SIGKILL)  # the pane closes with it, and so does the session
                else:
                    subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
                self.assertTrue(self.wait_session_gone("demo-run"))
                run = self.run_module()
                codes = []
                for i in range(20):
                    state = run.read_state(self.root, marker["session"])
                    codes.append(run.tick(self.root, 1_000_000.0 + i * 300, state, __import__("io").StringIO()))
                time.sleep(2)
                self.assertEqual(len(self.calls(1)), 1, "the dead run was started again")
                self.assertEqual(codes, [run.FINISHED] * 20)
                self.assertFalse(self.tmux_has("demo-run"))
                self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def fake_sdk(self, outcome):
        """A Conclave-SDK pointer to a forge.py that logs its call and reports `outcome` for one kit. A committed
        outcome really changes the project's launcher (it then says so as it starts) and commits it, as an update
        of the unattended kit would."""
        sdk = Path(self._tmp.name) / "sdk"
        sdk.mkdir(exist_ok=True)
        calls = sdk / "calls.log"
        (sdk / "forge.py").write_text(
            "import json, pathlib, subprocess, sys\n"
            f"open({str(calls)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "root = pathlib.Path(sys.argv[-1])\n"
            f"if {outcome!r} == 'committed':\n"
            "    launcher = root / 'scripts' / 'unattended-run.py'\n"
            "    head = 'def main(argv: list[str] | None = None) -> int:\\n'\n"
            "    launcher.write_text(launcher.read_text().replace(head, head + '    print(\"new launcher code\", "
            "flush=True)\\n'))\n"
            "    subprocess.run(['git', 'commit', '-qam', 'kits: unattended'], cwd=root, check=True)\n"
            f"print(json.dumps({{'project': sys.argv[-1], 'kit': 'unattended', 'outcome': {outcome!r}, "
            "'detail': 'abc kits: unattended'}))\n", encoding="utf-8")
        pointer = sdk / "sdk.json"
        pointer.write_text(json.dumps({"path": str(sdk)}), encoding="utf-8")
        env = {k: v for k, v in self.env.items() if k != "CONCLAVE_KITS_CHECKED"}
        return {**env, "CONCLAVE_SDK_POINTER": str(pointer)}, calls

    def test_a_start_brings_the_kits_up_to_date_and_starts_again_on_the_new_code(self):
        env, calls = self.fake_sdk("committed")
        done = self.launcher("start", env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("kits: unattended: committed (abc kits: unattended)", done.stdout)
        self.assertIn("kits: updated; starting again on the new code", done.stdout)
        self.assertIn("new launcher code", done.stdout)  # the start went on in the updated launcher
        self.assertEqual(calls.read_text().splitlines(), [f"fleet-update {self.root}"])  # once: the new start skips it
        self.assertTrue(self.tmux_has("demo-run"))
        self.assertEqual(len(self.calls(1)), 1)

    def test_a_kit_that_cannot_update_never_blocks_a_start(self):
        for outcome in ("skipped", "failed"):
            with self.subTest(outcome):
                self.end_everything()
                (self.root / "build" / "unattended-run.json").unlink(missing_ok=True)
                env, calls = self.fake_sdk(outcome)
                done = self.launcher("start", env=env)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn(f"kits: unattended: {outcome}", done.stdout)
                self.assertNotIn("starting again", done.stdout)
                self.assertTrue(self.tmux_has("demo-run"))
        done_env = {k: v for k, v in self.env.items() if k != "CONCLAVE_KITS_CHECKED"}
        self.end_everything()
        (self.root / "build" / "unattended-run.json").unlink(missing_ok=True)
        done = self.launcher("start", env=done_env)  # no SDK pointer on this machine
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("kits: not updated: no Conclave-SDK pointer", done.stdout)

    def test_a_live_run_whose_tmux_socket_file_was_removed_is_not_ended(self):
        # 2026-11-30: another project's test deleted the operator's default tmux socket file under a live server;
        # the heartbeat read "no server" as the run gone and SIGKILLed a healthy agent.
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        child = self.wait_child()
        socket = Path(os.environ["TMUX_TMPDIR"]) / f"tmux-{os.getuid()}" / TMUX[-1]
        self.assertTrue(socket.exists(), socket)
        server = os.pidfd_open(int(subprocess.run([*TMUX, "display-message", "-p", "#{pid}"], capture_output=True,
                                                  text=True, timeout=30, creationflags=windowless()).stdout))
        self.addCleanup(os.close, server)
        # A failure below may leave the socket missing, where teardown's kill-server cannot reach the server; the
        # pidfd names that server even if its pid is reused.
        self.addCleanup(kill_pidfd, server)
        socket.unlink()
        run = self.run_module()
        state = run.read_state(self.root, marker["session"])
        self.assertEqual(run.tick(self.root, 1_000_000.0, state, __import__("io").StringIO()), 0)
        self.assertTrue(state["alive"])
        self.assertTrue(socket.exists(), "the server was not told to recreate its socket")
        self.assertTrue(self.tmux_has("demo-run"))
        self.assertFalse(gone(child), "the live run's agent was killed")
        self.assertTrue((self.root / "build" / "unattended-run.json").exists())

    def test_the_default_tmux_server_and_its_socket_cannot_reach_a_run(self):
        # The class behind 2026-11-30: whatever happens to the operator's default tmux server (its socket file
        # removed, `tmux kill-server`, a new server on the vacated path), the run on its own server lives on.
        subprocess.run(["tmux", "new-session", "-d", "-s", "operator", "sleep 300"], check=True, timeout=30,
                       creationflags=windowless())
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        child = self.wait_child()
        default = Path(os.environ["TMUX_TMPDIR"]) / f"tmux-{os.getuid()}" / "default"
        operator = os.pidfd_open(int(subprocess.run(["tmux", "display-message", "-p", "#{pid}"], capture_output=True,
                                                    text=True, timeout=30, creationflags=windowless()).stdout))
        self.addCleanup(os.close, operator)
        self.addCleanup(kill_pidfd, operator)  # unlinked below, so no kill-server reaches it
        default.unlink()
        subprocess.run(["tmux", "new-session", "-d", "-s", "demo-run", "sleep 300"], check=True, timeout=30,
                       creationflags=windowless())  # a stranger's server on the vacated path, a same-named session
        subprocess.run(["tmux", "kill-server"], capture_output=True, timeout=30, creationflags=windowless())
        run = self.run_module()
        state = run.read_state(self.root, marker["session"])
        self.assertEqual(run.tick(self.root, 1_000_000.0, state, __import__("io").StringIO()), 0)
        self.assertTrue(state["alive"])
        self.assertTrue(self.tmux_has("demo-run"))
        self.assertFalse(gone(child), "the run was killed")

    def test_a_run_whose_processes_are_gone_ends_while_tmux_cannot_say(self):
        # The other side of the 2026-11-30 fix: a tmux that answers only "unknown" never holds a dead run open.
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.calls(1)
        os.killpg(marker["pgid"], signal.SIGKILL)
        self.assertTrue(self.wait_session_gone("demo-run"))
        for pid in (self.wait_child(), self.wait_child(detached=True)):
            gone(pid) or os.kill(pid, signal.SIGKILL)
            self.assertTrue(self.wait_gone(pid))
        run = self.run_module()
        state = run.read_state(self.root, marker["session"])
        # This host's own unreadable processes (op, ssh-agent) are read as older than the run, so the assertion does
        # not hang on what else runs here; a newer one is test_an_unreadable_newer_process_keeps_a_run_open.
        with unittest.mock.patch.object(run, "_alive", return_value=None), \
                unittest.mock.patch.object(run, "_started_at", return_value=0.0):
            self.assertEqual(run.tick(self.root, 1_000_000.0, state, __import__("io").StringIO()), run.FINISHED)
        self.assertEqual(state["ended"]["reason"], "its processes are gone")
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_an_unreadable_newer_process_keeps_a_run_open(self):
        run = self.run_module()
        started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        code = ("import ctypes, sys, time; ctypes.CDLL(None).prctl(4, 0, 0, 0, 0); print('ready', flush=True); "
                "time.sleep(60)")  # PR_SET_DUMPABLE 0: its environment can no longer be read, as with op or ssh-agent
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                                 env={**os.environ, run.TAG: "someone-else"}, creationflags=windowless())
        self.addCleanup(lambda: (child.kill(), child.wait(), child.stdout.close()))
        self.assertEqual(child.stdout.readline().strip(), "ready")
        with self.assertRaises(PermissionError):
            Path(f"/proc/{child.pid}/environ").read_bytes()
        self.assertFalse(run.processes_gone("demo-session", None, started), "a process that may be the run's was "
                         "ignored")
        old = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertTrue(run.processes_gone("demo-session", None, old), "a process older than the run held it open")

    def test_a_run_on_another_tmux_server_is_never_ended_on_this_ones_word(self):
        # A marker an older kit wrote (its run on the default server) or one from another TMUX_TMPDIR.
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        child = self.wait_child()
        for socket in (None, "/elsewhere/tmux-1000/conclave-unattended"):
            with self.subTest(socket=socket):
                legacy = {k: v for k, v in marker.items() if k != "tmux_socket"} if socket is None else \
                    {**marker, "tmux_socket": socket}
                (self.root / "build" / "unattended-run.json").write_text(json.dumps(legacy), encoding="utf-8")
                run = self.run_module()
                self.assertIsNone(run.run_alive(run.read_marker(self.root)[0]))
                done = self.launcher("start")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("lives on another tmux server", done.stdout + done.stderr)
                state = run.read_state(self.root, marker["session"])
                self.assertEqual(run.tick(self.root, 1_000_000.0, state, __import__("io").StringIO()), 0)
                self.assertFalse(gone(child), "a run on another server was killed")

    def test_heartbeat_once_on_a_killed_run_records_it_ended_with_10(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        self.calls(1)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        once = self.heartbeat_cli("--once")
        self.assertEqual(once.returncode, 10, once.stdout + once.stderr)
        self.assertIn("ended (its session is gone); nothing restarts it", once.stdout)
        self.assertEqual(len(self.calls(1)), 1)
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_the_heartbeat_ends_with_10_when_the_marker_goes_and_its_session_closes(self):
        self.write_profile(tick_seconds=1)
        git(self.root, "commit", "-qam", "a one-second tick")
        self.assertEqual(self.launcher("start", heartbeat=True).returncode, 0)
        (self.root / "build" / "unattended-run.json").unlink()
        self.assertTrue(self.wait_session_gone("demo-heartbeat"), "the heartbeat outlived the run's marker")
        once = self.heartbeat_cli("--once")
        self.assertEqual(once.returncode, 10, once.stdout + once.stderr)
        self.assertIn("no run marker; the heartbeat stops", once.stdout)

    def test_a_run_that_ends_itself_is_stopped_with_everything_it_started(self):
        self.write_profile(tick_seconds=1)
        git(self.root, "commit", "-qam", "a one-second tick")
        self.assertEqual(self.launcher("start", heartbeat=True).returncode, 0)
        marker = self.marker()
        child, detached = self.wait_child(), self.wait_child(detached=True)
        self.acquire(marker["session"], tag=marker["session"])
        rid = self.guard()["run_id"]
        run_file = self.root / "docs" / "phase-runs" / "run.md"
        run_file.write_text(f"# Run\n\nPARKED 2026-11-12T00:00:00Z run={rid} nothing runnable\n", encoding="utf-8")
        ended = subprocess.run([sys.executable, str(self.root / "scripts" / "campaign_guard.py"), "end", "--session",
                                marker["session"], "--reason", "park", "--root", str(self.root)],
                               capture_output=True, text=True, timeout=60, env=self.env, creationflags=windowless())
        self.assertEqual(ended.returncode, 0, ended.stderr)  # the run's own agent ends it
        self.assertTrue(self.wait_session_gone("demo-heartbeat"), "the heartbeat outlived the run's own end")
        self.assertFalse(self.tmux_has("demo-run"), "the finished run's agent kept running")
        self.assertTrue(self.wait_gone(child) and self.wait_gone(detached), "the finished run's processes kept running")
        for rel in ("build/unattended-run.json", "build/unattended-launch.json"):
            self.assertFalse((self.root / rel).exists(), rel)

    def test_a_cleanup_never_touches_the_operators_next_run(self):
        # Plan review of D02 T02 §7 (re-plan): an operator's start between the heartbeat's look and its cleanup.
        self.assertEqual(self.launcher("start").returncode, 0)
        old = self.marker()
        self.calls(1)
        self.assert_stopped()
        self.assertEqual(self.launcher("start").returncode, 0)
        new = self.marker()
        self.acquire(new["session"], tag=new["session"])
        run = self.run_module()
        out, state = __import__("io").StringIO(), run.read_state(self.root, old["session"])
        self.assertEqual(run.end_run(self.root, old, "its session is gone", state, 0.0, out, gone=True), run.REPLACED)
        self.assertIn("is no longer the marked run", out.getvalue())
        self.assertTrue(self.tmux_has("demo-run"))
        self.assertEqual(self.marker()["session"], new["session"])
        self.assertTrue((self.root / "build" / "unattended-launch.json").exists())
        self.assertEqual(self.guard()["launch_tag"], new["session"])

    def test_a_cleanup_never_touches_the_operators_resume_of_the_same_run(self):
        # Round 1 of D02 T02 §7: a resume keeps the run's tag, so the tag alone named the resumed run as the dead one.
        self.assertEqual(self.launcher("start").returncode, 0)
        self.calls(1)
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30,
                       creationflags=windowless())  # the agent crashes
        dead = self.marker()  # what the heartbeat saw before the operator's start
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        resumed = self.marker()
        self.assertEqual((resumed["session"], resumed["resumed"]), (dead["session"], True))
        self.assertNotEqual(resumed["pgid"], dead["pgid"])
        run = self.run_module()
        out, state = __import__("io").StringIO(), run.read_state(self.root, dead["session"])
        self.assertEqual(run.end_run(self.root, dead, "its session is gone", state, 0.0, out, gone=True), run.REPLACED)
        self.assertTrue(self.tmux_has("demo-run"), "the resumed run's session was ended")
        self.assertTrue(run._group_alive(resumed["pgid"]), "the resumed run's process group was ended")
        self.assertEqual(self.marker(), resumed)
        self.assertTrue((self.root / "build" / "unattended-launch.json").exists())

    def test_a_session_seen_dead_but_not_confirmed_gone_under_the_lock_is_not_ended(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        run = self.run_module()
        for answer in (True, None):  # back again, or tmux cannot say
            with self.subTest(alive=answer):
                out, state = __import__("io").StringIO(), run.read_state(self.root, marker["session"])
                with unittest.mock.patch.object(run, "_alive", return_value=answer):
                    self.assertEqual(run.end_run(self.root, marker, "its session is gone", state, 0.0, out, gone=True),
                                     run.RETRY)
                self.assertIn("not confirmed gone", state["last_error"])
                self.assertTrue(self.tmux_has("demo-run"))
                self.assertEqual(self.marker(), marker)

    def test_a_cleanup_that_fails_keeps_the_run_recorded_for_the_next_tick(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.acquire(marker["session"], tag=marker["session"])
        run = self.run_module()
        refused = subprocess.CompletedProcess([], 2, stdout="", stderr="campaign-guard: the guard lock timed out")
        # In this order: the guard is still held for the first three, and the fourth really ends it. The third is an
        # operator's start holding the launch lock (round 1, P2).
        cases = ((unittest.mock.patch.object(run, "_end_guard", return_value=refused), "its guard did not end", True),
                 (unittest.mock.patch.object(run, "_end_guard", side_effect=subprocess.TimeoutExpired("end", 120)),
                  "TimeoutExpired", True),
                 (run.lib.launch_lock(self.root), "is held: another launch is under way", True),
                 (unittest.mock.patch.object(run, "end_run_processes", return_value=[4242]), "outlived SIGKILL", True),
                 # The claim cannot be cleared (round 1, P2): the marker stays, so the next tick finds the run again.
                 (unittest.mock.patch.object(run.lib, "clear_claim",
                                             side_effect=run.lib.LaunchError("tmux could not be asked")),
                  "tmux could not be asked", True))
        for patch, why, claim_kept in cases:
            with self.subTest(why=why):
                out, state = __import__("io").StringIO(), run.read_state(self.root, marker["session"])
                with patch:
                    self.assertEqual(run.end_run(self.root, marker, "its session is gone", state, 0.0, out), run.RETRY)
                self.assertIn(why, state["last_error"])
                self.assertIsNone(state["ended"])
                self.assertTrue((self.root / "build" / "unattended-run.json").exists(), "the marker was dropped")
                self.assertEqual((self.root / "build" / "unattended-launch.json").exists(), claim_kept)
        out, state = __import__("io").StringIO(), run.read_state(self.root, marker["session"])
        self.assertEqual(run.end_run(self.root, marker, "its session is gone", state, 0.0, out), run.OVER)  # retried
        self.assertIsNone(self.guard())
        for rel in ("build/unattended-run.json", "build/unattended-launch.json"):
            self.assertFalse((self.root / rel).exists(), rel)

    def test_a_nudge_reaches_the_runs_pane(self):
        echo = Path(self._tmp.name) / "typed.txt"
        self.assertEqual(self.launcher("start", env={**self.env, "STUB_ECHO": str(echo)}).returncode, 0)
        self.calls(1)
        time.sleep(1)
        run = self.run_module()
        now = 1_000_000.0
        state = run.read_state(self.root, self.marker()["session"])
        with unittest.mock.patch.object(run, "tmux", self.idle_tmux(run, PROFILE["idle_minutes"] * 60, lambda: now)):
            self.assertEqual(run.tick(self.root, now, state, __import__("io").StringIO()), 0)
        self.assertEqual(state["last_nudge"], now)
        deadline = time.monotonic() + 15
        while not (echo.exists() and run.NUDGE_PROMPT in echo.read_text(encoding="utf-8")) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertIn(run.NUDGE_PROMPT, echo.read_text(encoding="utf-8"), "the nudge never reached the pane")

    def test_fifty_ticks_with_nudges_write_only_the_heartbeat_state(self):
        # The run's own state files exist first, as in a real run (the Stop hook writes the guard's state file).
        self.write_profile(stall_hours=24)  # fifty ticks span more than the profile's own limit
        git(self.root, "commit", "-qam", "a longer stall limit")
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.calls(1)
        self.acquire(marker["session"], tag=marker["session"])
        (self.root / "build" / "claude-campaign-state.json").write_text("{}", encoding="utf-8")
        before = {p.name for p in (self.root / "build").iterdir()}
        run = self.run_module()
        idle = PROFILE["idle_minutes"] * 60
        clock = {"now": 1_000_000.0}
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(run, "tmux", self.idle_tmux(run, idle, lambda: clock["now"])):
            for i in range(50):
                state = run.read_state(self.root, marker["session"])
                self.assertEqual(run.tick(self.root, clock["now"], state, out), 0, out.getvalue()[-1500:])
                run.lib.write_atomic(self.root / "build" / "unattended-heartbeat.json", json.dumps(state))
                clock["now"] += idle if i % 5 == 4 else 1  # a nudge every fifth tick
        self.assertGreaterEqual(out.getvalue().count("heartbeat: nudged"), 8)
        self.assertIn("heartbeat-still", out.getvalue())
        after = {p.name for p in (self.root / "build").iterdir()}
        self.assertEqual(after - before, {"unattended-heartbeat.json"}, "the heartbeat wrote more than its state")

    def test_an_idle_run_that_never_progresses_ends_as_a_stall(self):
        # The guard's stall breaker counts each nudge (heartbeat-still); with no change to the tree its second trip
        # ends the run as a stall, and the heartbeat then stops the run and itself.
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.calls(1)
        self.acquire(marker["session"], tag=marker["session"])
        run = self.run_module()
        idle = PROFILE["idle_minutes"] * 60
        clock = {"now": 1_000_000.0}
        out, codes = __import__("io").StringIO(), []
        state = run.read_state(self.root, marker["session"])
        with unittest.mock.patch.object(run, "tmux", self.idle_tmux(run, idle, lambda: clock["now"])):
            for _ in range(20):
                codes.append(run.tick(self.root, clock["now"], state, out))
                if codes[-1] == run.FINISHED:
                    break
                clock["now"] += idle
        self.assertEqual(codes[-1], run.FINISHED, out.getvalue()[-1500:])
        ended = json.loads((self.root / "build" / "claude-campaign-ended.json").read_text(encoding="utf-8"))
        self.assertEqual((ended["reason"], ended["launch_tag"]), ("stall", marker["session"]))
        self.assertFalse(self.tmux_has("demo-run"), "the stalled run kept running")
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def stamp_row(self, message="stamp §1"):
        self.todo.write_text(TABLE.format(s1="[x]", s2="[ ]"), encoding="utf-8")
        git(self.root, "commit", "-qam", message)

    def test_a_fresh_start_records_its_baseline(self):
        head = git(self.root, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self.launcher("start").returncode, 0)
        marker = self.marker()
        self.assertEqual(marker["started_commit"], marker["start_commit"])
        self.assertEqual((marker["start_commit"], marker["run_started"], marker["ship_limit"]),
                         (head, marker["started"], None))

    def test_a_bounded_run_ends_when_it_reaches_its_limit(self):
        self.write_profile(tick_seconds=1)
        git(self.root, "commit", "-qam", "a one-second tick")
        done = self.launcher("start", "--ships", "1", heartbeat=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.marker()["ship_limit"], 1)
        self.calls(1)
        self.stamp_row()
        self.assertTrue(self.wait_session_gone("demo-heartbeat"), "the heartbeat outlived the run's limit")
        self.assertFalse(self.tmux_has("demo-run"))
        for rel in ("build/unattended-run.json", "build/unattended-launch.json"):
            self.assertFalse((self.root / rel).exists(), rel)
        health = json.loads((self.root / "build" / "unattended-health.json").read_text(encoding="utf-8"))
        self.assertEqual((health["alive"], health["ships"], health["ship_limit"]), (False, 1, 1))
        state = json.loads((self.root / "build" / "unattended-heartbeat.json").read_text(encoding="utf-8"))
        self.assertEqual(state["ended"]["reason"], "the ship limit was reached")

    def test_ship_limits_that_cannot_be_run_are_refused(self):
        for value in ("0", "-1", "x", "1.5"):
            with self.subTest(ships=value):
                done = self.launcher("start", "--ships", value, heartbeat=True)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn("whole number above 0", done.stderr)
        done = self.launcher("start", "--ships", "1")  # the helper adds --no-heartbeat
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("needs its heartbeat", done.stderr)
        self.assertFalse(self.log.exists(), "an agent started for a run that could not be bounded")
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_a_resume_keeps_the_runs_bound_and_baseline(self):
        self.assertEqual(self.launcher("start", "--ships", "2", heartbeat=True).returncode, 0)
        self.calls(1)
        before = self.marker()
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-heartbeat"], timeout=30, creationflags=windowless())
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        self.stamp_row()  # HEAD moves: the resume still counts from the run's own start
        done = self.launcher("start")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("needs its heartbeat", done.stderr)
        done = self.launcher("start", "--ships", "3", heartbeat=True)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("is bounded to 2 section(s)", done.stderr)
        self.assertEqual(len(self.calls(1)), 1, "a refused resume started an agent")
        done = self.launcher("start", heartbeat=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        after = self.marker()
        self.assertTrue(after["resumed"])
        self.assertEqual(after["started_commit"], git(self.root, "rev-parse", "HEAD").stdout.strip())
        self.assertEqual({k: after[k] for k in ("start_commit", "run_started", "ship_limit")},
                         {k: before[k] for k in ("start_commit", "run_started", "ship_limit")})

    def test_a_fresh_start_removes_another_runs_stall_notice_and_a_resume_keeps_it(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        self.calls(1)
        notice = self.root / "build" / "unattended-needs-operator.md"
        notice.write_text(f"# Nothing has shipped\n\nRun: {self.marker()['session']}\n", encoding="utf-8")
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.marker()["resumed"])
        self.assertTrue(notice.exists(), "a resume removed its own run's notice")
        old = self.marker()["session"]
        self.assert_stopped()
        self.assertFalse(notice.exists(), "stop left the stopped run's notice")
        # A notice a failed removal left behind, as from a run that ended while the disk was failing.
        notice.write_text(f"# Nothing has shipped\n\nRun: {old}\n", encoding="utf-8")
        done = self.launcher("start")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(notice.exists(), "a fresh run kept the previous run's notice")
        self.assertIn("stall notice is removed (a fresh run started)", done.stdout)

    def test_stop_records_the_end_where_the_heartbeat_would_have(self):
        # Round 1 of D02 T02 §8: stop ended the heartbeat first, so the health file said alive indefinitely.
        self.assertEqual(self.launcher("start").returncode, 0)
        tag = self.marker()["session"]
        build = self.root / "build"
        (build / "unattended-health.json").write_text(json.dumps({"alive": True, "run": tag}), encoding="utf-8")
        (build / "unattended-needs-operator.md").write_text(f"# Nothing has shipped\n\nRun: {tag}\n", encoding="utf-8")
        done = self.launcher("stop")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        health = json.loads((build / "unattended-health.json").read_text(encoding="utf-8"))
        self.assertEqual((health["alive"], health["run"]), (False, tag))
        state = json.loads((build / "unattended-heartbeat.json").read_text(encoding="utf-8"))
        self.assertEqual(state["ended"]["reason"], "stopped by the operator")
        self.assertFalse((build / "unattended-needs-operator.md").exists(), "the stopped run's notice was left")

    def test_a_stop_that_cannot_record_its_end_hands_it_to_the_heartbeat(self):
        # Completion review and reconciliations of D02 T02 §8: a stop on a full disk left health saying alive, and
        # only another command could fix it. The heartbeat now owns the end: it records it once the disk takes it.
        self.write_profile(tick_seconds=1)  # a running heartbeat looks again on its next tick
        git(self.root, "commit", "-qam", "a one-second tick")
        for running in (True, False):
            with self.subTest(heartbeat_running=running):
                self.end_everything()
                self.log.unlink(missing_ok=True)
                build = self.root / "build"
                for name in ("unattended-heartbeat.json", "unattended-health.json"):
                    (build / name).unlink(missing_ok=True)
                self.assertEqual(self.launcher("start", heartbeat=running).returncode, 0)
                tag = self.marker()["session"]
                (build / "unattended-health.json").write_text(json.dumps({"alive": True, "run": tag}), encoding="utf-8")
                run = self.run_module()
                real = run.lib.write_atomic

                def health_fails(path, text):
                    if path.name == "unattended-health.json":
                        raise OSError(28, "No space left on device")
                    return real(path, text)
                out = __import__("io").StringIO()
                # Only this process's writes fail; the heartbeat's own process writes once it gets the end.
                with unittest.mock.patch.object(run.lib, "write_atomic", health_fails), \
                        unittest.mock.patch.object(run, "STOP_RECORD_SECONDS", 1):
                    self.assertEqual(run.stop(self.root, out), 0, out.getvalue())
                self.assertIn("records it once the disk takes it", out.getvalue())
                self.assertFalse((build / "unattended-run.json").exists(), "a later start would resume a stopped run")
                self.assertFalse(self.tmux_has("demo-run"))
                self.assertTrue(self.wait_session_gone("demo-heartbeat"), "the heartbeat never finished the end")
                health = json.loads((build / "unattended-health.json").read_text(encoding="utf-8"))
                self.assertEqual((health["alive"], health["run"]), (False, tag))
                state = json.loads((build / "unattended-heartbeat.json").read_text(encoding="utf-8"))
                self.assertEqual(state["ended"]["reason"], "stopped by the operator")

    def test_a_stop_records_its_end_once_the_disk_takes_it(self):
        # Reconciliation 1 of D02 T02 §8: recovery needed a second stop; stop now retries its own record.
        self.assertEqual(self.launcher("start").returncode, 0)
        run = self.run_module()
        real, failures = run.lib.write_atomic, []

        def full_twice(path, text):
            if path.name == "unattended-health.json" and len(failures) < 2:
                failures.append(path)
                raise OSError(28, "No space left on device")
            return real(path, text)
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(run.lib, "write_atomic", full_twice):
            self.assertEqual(run.stop(self.root, out), 0, out.getvalue())
        self.assertEqual(len(failures), 2)
        health = json.loads((self.root / "build" / "unattended-health.json").read_text(encoding="utf-8"))
        self.assertIs(health["alive"], False)
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())

    def test_the_stall_nudge_reaches_the_runs_pane(self):
        echo = Path(self._tmp.name) / "typed.txt"
        self.assertEqual(self.launcher("start", env={**self.env, "STUB_ECHO": str(echo)}).returncode, 0)
        self.calls(1)
        run = self.run_module()
        now = time.time()
        marker = {**self.marker(), "started": run._iso(now - 7 * 3600),
                  "run_started": run._iso(now - 7 * 3600)}  # started, and nothing shipped, for seven hours
        (self.root / "build" / "unattended-run.json").write_text(json.dumps(marker), encoding="utf-8")
        state = run.read_state(self.root, marker["session"])
        with unittest.mock.patch.object(run, "tmux", self.idle_tmux(run, PROFILE["idle_minutes"] * 60, lambda: now)):
            self.assertEqual(run.tick(self.root, now, state, __import__("io").StringIO()), 0)
        self.assertTrue((self.root / "build" / "unattended-needs-operator.md").exists())
        deadline = time.monotonic() + 15
        while not (echo.exists() and run.STALL_PROMPT in echo.read_text(encoding="utf-8")) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertIn(run.STALL_PROMPT, echo.read_text(encoding="utf-8"), "the stall nudge never reached the pane")

    def test_a_run_cannot_stop_itself(self):
        self.assertEqual(self.launcher("start").returncode, 0)
        done = self.launcher("stop", env={**self.env, "CONCLAVE_UNATTENDED_RUN": "1"})
        self.assertEqual(done.returncode, 2)
        self.assertIn("refused inside the run", done.stdout)
        self.assertTrue(self.tmux_has("demo-run"))
        self.assertTrue((self.root / "build" / "unattended-run.json").exists())

    @runners("agy")
    def test_start_after_agent_ended_run_before_heartbeat_tick_starts_fresh_and_survives_heartbeat(self):
        # Found 2026-12-02: an agent ended its guard cleanly (writing claude-campaign-ended.json), then tmux died
        # (reboot) before the heartbeat's next tick removed unattended-run.json. The next `start` resumed the ended
        # session with the same tag and agent_session, and the heartbeat's first tick killed it immediately.
        self.with_runners()
        done = self.launcher("start", "--agent", "agy", "--ships", "2", heartbeat=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        first = self.marker()
        self.calls(1)
        self.acquire("conv-agy-1", tag=first["session"])
        # Crash once and resume so the marker holds agent_session as in a multi-day run.
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-heartbeat"], timeout=30, creationflags=windowless())
        resumed = self.launcher("start", "--agent", "agy", heartbeat=True)
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertEqual(self.marker()["agent_session"], "conv-agy-1")
        # Agent ends its guard cleanly, then the machine reboots before any heartbeat tick removes the marker.
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-heartbeat"], timeout=30, creationflags=windowless())
        end = subprocess.run([sys.executable, str(self.root / "scripts" / "campaign_guard.py"), "end",
                              "--session", "conv-agy-1", "--reason", "operator-stop", "--root", str(self.root)],
                             capture_output=True, text=True, timeout=60, env=self.env, creationflags=windowless())
        self.assertEqual(end.returncode, 0, end.stdout + end.stderr)
        notice = self.root / "build" / "unattended-needs-operator.md"
        notice.write_text(f"# Stalled\n\nRun: {first['session']}\n", encoding="utf-8")
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        # Starting again with a different --ships limit must retire the finished run and start fresh, never resume it.
        restarted = self.launcher("start", "--agent", "agy", "--ships", "5", heartbeat=True)
        self.assertEqual(restarted.returncode, 0, restarted.stdout + restarted.stderr)
        self.assertIn("already ended (operator-stop); starting a fresh session", restarted.stdout)
        fresh = self.marker()
        self.assertFalse(fresh["resumed"])
        self.assertNotEqual(fresh["session"], first["session"])
        self.assertIsNone(fresh["agent_session"])
        self.assertEqual(fresh["ship_limit"], 5)
        self.assertFalse(notice.exists(), "the ended run's stall notice was not cleared")
        call = self.calls(3)[-1]
        self.assertEqual(call["cli"], "agy")
        self.assertFalse([a for a in call["argv"] if a.startswith("--conversation=")], call["argv"])
        # Heartbeat tick must keep the fresh run alive rather than killing it on the old run's end record.
        beat = self.heartbeat_cli("--once")
        self.assertEqual(beat.returncode, 0, beat.stdout + beat.stderr)
        self.assertTrue(self.tmux_has("demo-run"), "heartbeat killed the fresh run on the prior run's end record")
        self.assertEqual(self.marker()["session"], fresh["session"])
        self.assert_stopped()

    def test_start_after_interrupted_guard_end_clears_guard_and_starts_fresh(self):
        # When campaign_guard.py end wrote claude-campaign-ended.json and died before unlinking the guard, run_finished
        # is still True (matching run_id). The next start must end that interrupted guard while preserving the original
        # end record so an interrupted retirement still retires on retry instead of resuming the ended session.
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()
        self.calls(1)
        self.acquire(first["session"], tag=first["session"])
        guard = self.guard()
        ended_path = self.root / "build" / "claude-campaign-ended.json"
        original_ended = {"run_id": guard["run_id"], "session_id": first["session"],
                          "launch_tag": first["session"], "reason": "park", "at": "2026-12-02T06:12:04Z"}
        ended_path.write_text(json.dumps(original_ended), encoding="utf-8")
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        # Interrupt retirement after guard cleanup and before unlinking the marker: the preserved end record keeps the
        # retry on the fresh-start path instead of resuming the ended Claude session. Also ensure retirement passes the
        # guard already read by _read_finished without re-reading via owned_guard (which swallows transient I/O errors).
        run = self.run_module()
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(run, "owned_guard", side_effect=AssertionError("must not re-read guard")), \
                unittest.mock.patch.object(run.lib, "clear_claim", side_effect=run.lib.LaunchError("interrupted")):
            with self.assertRaises(run.lib.LaunchError):
                run.start(self.root, out=out, supervise=False)
        self.assertIsNone(self.guard())
        self.assertEqual(json.loads(ended_path.read_text(encoding="utf-8")), original_ended)
        self.assertTrue((self.root / "build" / "unattended-run.json").exists())
        restarted = self.launcher("start")
        self.assertEqual(restarted.returncode, 0, restarted.stdout + restarted.stderr)
        self.assertIn("already ended (park); starting a fresh session", restarted.stdout)
        self.assertEqual(json.loads(ended_path.read_text(encoding="utf-8")), original_ended)
        fresh = self.marker()
        self.assertFalse(fresh["resumed"])
        self.assertNotEqual(fresh["session"], first["session"])
        self.assertIsNone(self.guard())
        self.assert_stopped()

    def test_start_refuses_unreadable_end_record_and_records_retired_health_and_strict_notice(self):
        # Round 1 review findings: an unreadable claude-campaign-ended.json must refuse start instead of resuming an
        # ended session; an undeletable stall notice must abort retirement keeping the marker; and a retirement whose
        # subsequent preflight fails must still leave health/heartbeat state recording the ended run as not alive.
        self.assertEqual(self.launcher("start").returncode, 0)
        first = self.marker()
        self.calls(1)
        run = self.run_module()
        # Simulate a live healthy tick so health/state currently say alive=True for the prior run.
        state = run.read_state(self.root, first["session"])
        state["alive"] = True
        run.lib.write_atomic(self.root / run.HEARTBEAT_STATE, json.dumps(state, indent=2) + "\n")
        run.lib.write_atomic(self.root / run.HEALTH, json.dumps(run.health_of(state, time.time()), indent=2) + "\n")
        notice = self.root / "build" / "unattended-needs-operator.md"
        notice.write_text(f"# Stalled\n\nRun: {first['session']}\n", encoding="utf-8")
        subprocess.run([*TMUX, "kill-session", "-t", "=demo-run"], timeout=30, creationflags=windowless())
        ended_path = self.root / "build" / "claude-campaign-ended.json"
        # 1. Corrupt/unreadable end record must refuse start rather than resuming.
        ended_path.write_text("{broken", encoding="utf-8")
        bad = self.launcher("start")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("cannot be told", bad.stderr)
        self.assertEqual(self.marker()["session"], first["session"])
        # 2. Valid end record with JSON null in guard must refuse start rather than treating null as absent.
        ended_path.write_text(
            json.dumps({"run_id": "r1", "session_id": first["session"], "launch_tag": first["session"],
                        "reason": "operator-stop", "at": "2026-12-02T06:12:04Z"}),
            encoding="utf-8")
        guard_path = self.root / "build" / "claude-campaign-guard.json"
        guard_path.write_text("null", encoding="utf-8")
        null_guard = self.launcher("start")
        self.assertEqual(null_guard.returncode, 1, null_guard.stdout + null_guard.stderr)
        self.assertIn("is not a JSON object", null_guard.stderr)
        self.assertEqual(self.marker()["session"], first["session"])
        guard_path.unlink()
        # 3. Valid end record with undeletable stall notice exercises strict=True inside remove_own_notice and keeps marker.
        real_unlink = Path.unlink

        def deny_notice(path, *args, **kwargs):
            if path == notice:
                raise PermissionError("busy")
            return real_unlink(path, *args, **kwargs)

        with unittest.mock.patch.object(Path, "unlink", deny_notice):
            with self.assertRaises(run.RunError) as ctx:
                run.start(self.root, out=__import__("io").StringIO(), supervise=False)
        self.assertIn("could not be retired", str(ctx.exception))
        self.assertTrue((self.root / "build" / "unattended-run.json").exists())
        self.assertTrue(notice.exists())
        # 4. Once notice can be removed, even if preflight then fails (dirty tree), retirement records alive=False
        # and reads an operator-stop flag directly from the real tmux heartbeat session.
        (self.root / "docs" / "unattended-prompt.md").write_text(PROMPT + "dirty\n", encoding="utf-8")
        subprocess.run([*TMUX, "new-session", "-d", "-s", "demo-heartbeat", "sleep 60"],
                       timeout=30, check=True, creationflags=windowless())
        self.addCleanup(lambda: subprocess.run([*TMUX, "kill-session", "-t", "=demo-heartbeat"],
                                               timeout=30, creationflags=windowless()))
        subprocess.run([*TMUX, "set-environment", "-t", "=demo-heartbeat", run.STOPPED, first["session"]],
                       timeout=30, check=True, creationflags=windowless())
        failed_preflight = self.launcher("start")
        self.assertEqual(failed_preflight.returncode, 1, failed_preflight.stdout + failed_preflight.stderr)
        self.assertIn("already ended (operator-stop)", failed_preflight.stdout)
        self.assertFalse((self.root / "build" / "unattended-run.json").exists())
        self.assertFalse(notice.exists())
        health = json.loads((self.root / "build" / "unattended-health.json").read_text(encoding="utf-8"))
        self.assertEqual((health["alive"], health["run"]), (False, first["session"]))
        saved = json.loads((self.root / "build" / "unattended-heartbeat.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["alive"], saved["ended"]["reason"]), (False, run.STOP_REASON))


class HeartbeatTickTest(unittest.TestCase):
    """The heartbeat's decisions, with an injected clock and tmux answers, on any system."""

    def setUp(self):
        self.enterContext(unittest.mock.patch.dict(os.environ, host_env(), clear=True))
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / ".conclave").mkdir()
        (self.root / "docs").mkdir()
        (self.root / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")
        (self.root / ".conclave" / "unattended.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        self.run = load_run_module()
        self.marker = {"session": "tag-1", "agent_session": "tag-1", "tmux_session": "demo-run",
                       "heartbeat_session": "demo-heartbeat", "agent": "claude", "pgid": 4242,
                       "started": "2026-11-12T00:00:00Z", "resumed": False,
                       "tmux_socket": self.run.lib.tmux_socket_path()}  # a run on this kit's server
        (self.root / "build").mkdir()
        (self.root / "build" / "unattended-run.json").write_text(json.dumps(self.marker), encoding="utf-8")
        self.alive = True
        self.ended = []
        self.out = __import__("io").StringIO()

        self.real_end_run = self.run.end_run

        def end_run(root, observed, reason, state, now, out, gone=False, finished=False):
            # What the real end_run leaves behind once a run is over: its end in the state, no marker.
            self.ended.append(reason)
            state["ended"] = {"reason": reason, "at": "2026-11-12T00:00:00Z"}
            (root / "build" / "unattended-run.json").unlink()
            return self.run.OVER
        # No repository here: the ship count has tests of its own (HeartbeatShipsTest).
        for name, value in (("_alive", lambda name: self.alive), ("end_run", end_run),
                            ("count_ships", lambda root, marker, state, now: None)):
            patch = unittest.mock.patch.object(self.run, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def tick(self, now, state):
        return self.run.tick(self.root, now, state, self.out)

    def state(self):
        return self.run.read_state(self.root, "tag-1")

    def test_stop_on_another_server_marker_does_not_kill_current_servers_tmux_sessions(self):
        for socket in (None, "/elsewhere/tmux-1000/conclave-unattended"):
            with self.subTest(socket=socket):
                other = {k: v for k, v in self.marker.items() if k != "tmux_socket"} if socket is None else \
                    {**self.marker, "tmux_socket": socket}
                (self.root / "build" / "unattended-run.json").write_text(json.dumps(other), encoding="utf-8")
                tmux_calls = []
                with unittest.mock.patch.object(self.run, "tmux", side_effect=lambda *a: tmux_calls.append(a)), \
                        unittest.mock.patch.object(self.run, "end_run_processes", return_value=[]):
                    out = __import__("io").StringIO()
                    self.assertEqual(self.run.stop(self.root, out), 0, out.getvalue())
                self.assertEqual(tmux_calls, [], "stop sent tmux commands to the wrong server")

    def test_end_run_on_another_server_marker_does_not_kill_current_servers_tmux_session(self):
        for socket in (None, "/elsewhere/tmux-1000/conclave-unattended"):
            with self.subTest(socket=socket):
                other = {k: v for k, v in self.marker.items() if k != "tmux_socket"} if socket is None else \
                    {**self.marker, "tmux_socket": socket}
                (self.root / "build" / "unattended-run.json").write_text(json.dumps(other), encoding="utf-8")
                tmux_calls = []
                state = self.run.read_state(self.root, other["session"])
                with unittest.mock.patch.object(self.run, "tmux", side_effect=lambda *a: tmux_calls.append(a)), \
                        unittest.mock.patch.object(self.run, "end_run_processes", return_value=[]), \
                        unittest.mock.patch.object(self.run, "owned_guard", return_value=None):
                    out = __import__("io").StringIO()
                    self.assertEqual(self.run.end_run(self.root, other, "its processes are gone", state, 1.0, out),
                                     self.run.OVER, out.getvalue())
                self.assertEqual(tmux_calls, [], "end_run sent tmux kill-session to the wrong server")

    def test_a_dead_run_is_ended_not_restarted(self):
        self.alive = False
        with unittest.mock.patch.object(self.run, "start", side_effect=AssertionError("the run was restarted")):
            self.assertEqual(self.tick(0.0, self.state()), self.run.FINISHED)
        self.assertEqual(self.ended, ["its session is gone"])

    def test_a_cleanup_that_fails_is_tried_again_on_the_next_tick(self):
        self.alive = False
        for outcome in (self.run.RETRY, self.run.REPLACED):  # a replaced run is supervised on, not finished
            with self.subTest(outcome=outcome), unittest.mock.patch.object(self.run, "end_run", return_value=outcome):
                self.assertEqual(self.tick(0.0, self.state()), 0)

    def test_a_tick_that_fails_is_recorded_and_supervision_goes_on(self):
        # Round 1 of D02 T02 §7: a held launch lock or a guard timeout ended the heartbeat with the run still marked.
        failures = [self.run.lib.LaunchError("build/unattended-launch.lock is held"),
                    subprocess.TimeoutExpired("campaign_guard.py", 120), OSError(5, "Input/output error")]
        sleeps = []

        def stop_after(seconds):
            sleeps.append(seconds)
            if len(sleeps) == len(failures):
                raise StopIteration
        with unittest.mock.patch.object(self.run, "tick", side_effect=failures):
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: 0.0, sleep=stop_after, out=self.out)
        self.assertEqual(self.out.getvalue().count("the tick failed"), 3)
        self.assertIn("Input/output error", self.state()["last_error"])
        with unittest.mock.patch.object(self.run, "tick", side_effect=failures[0]):
            self.assertEqual(self.run.heartbeat(self.root, once=True, out=self.out), 1)

    def test_a_profile_broken_mid_run_keeps_the_last_tick(self):
        sleeps = []

        def stop_after_two(seconds):
            sleeps.append(seconds)
            (self.root / ".conclave" / "unattended.json").write_text("{not json", encoding="utf-8")
            if len(sleeps) == 2:
                raise StopIteration
        with unittest.mock.patch.object(self.run, "_nudge"):
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: 0.0, sleep=stop_after_two, out=self.out)
        self.assertEqual(sleeps, [PROFILE["tick_seconds"]] * 2)
        self.assertIn("the last tick of", self.out.getvalue())

    def flaky_writes(self, failures):
        """write_atomic failing its first `failures` calls with a full disk, then writing."""
        real, calls = self.run.lib.write_atomic, []

        def write(path, text):
            calls.append(path)
            if len(calls) <= failures:
                raise OSError(28, "No space left on device")
            return real(path, text)
        return unittest.mock.patch.object(self.run.lib, "write_atomic", write)

    def saved(self):
        return json.loads((self.root / "build" / "unattended-heartbeat.json").read_text(encoding="utf-8"))

    def test_an_ended_record_whose_write_fails_is_written_again_before_the_heartbeat_stops(self):
        # Completion review of D02 T02 §7: the loop exited 10 with the record only in memory, and lost it.
        self.alive = False
        sleeps = []
        with self.flaky_writes(2):
            code = self.run.heartbeat(self.root, clock=lambda: 0.0, sleep=sleeps.append, out=self.out)
        self.assertEqual((code, len(sleeps), self.ended), (self.run.FINISHED, 2, ["its session is gone"]))
        self.assertEqual(self.saved()["ended"]["reason"], "its session is gone")
        self.assertIn("written again next tick", self.out.getvalue())

    def test_a_run_started_while_an_ended_record_waits_is_supervised(self):
        self.alive = False
        sleeps = []

        def operator_starts(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 1:  # the operator starts a new run while the old record is unwritten
                self.alive = True
                (self.root / "build" / "unattended-run.json").write_text(
                    json.dumps({**self.marker, "session": "tag-2", "agent_session": "tag-2", "pgid": 4343}),
                    encoding="utf-8")
            else:
                raise StopIteration
        with self.flaky_writes(1), unittest.mock.patch.object(self.run, "_nudge") as nudged:
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: 0.0, sleep=operator_starts, out=self.out)
        self.assertIn("the operator's new run is supervised now", self.out.getvalue())
        self.assertEqual((nudged.call_count, self.saved()["session"]), (1, "tag-2"))

    def test_an_unreadable_marker_while_an_ended_record_waits_keeps_the_record(self):
        # Reconciliation 1 of D02 T02 §7: an I/O error on the marker dropped the record still to be written.
        self.alive = False
        marker, sleeps = self.root / "build" / "unattended-run.json", []

        def flaky_marker(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 1:
                marker.write_text('{"session": ', encoding="utf-8")  # cannot be read for a moment
            elif len(sleeps) == 2:
                marker.unlink()  # reads again: no run
            else:
                raise StopIteration
        with self.flaky_writes(2):
            code = self.run.heartbeat(self.root, clock=lambda: 0.0, sleep=flaky_marker, out=self.out)
        self.assertEqual((code, len(sleeps)), (self.run.FINISHED, 2))
        self.assertEqual(self.saved()["ended"]["reason"], "its session is gone")
        self.assertNotIn("the operator's new run is supervised now", self.out.getvalue())

    def test_heartbeat_once_writes_an_ended_record_again_until_it_lands(self):
        self.alive = False
        sleeps = []
        with self.flaky_writes(1):
            self.assertEqual(self.run.heartbeat(self.root, once=True, clock=lambda: 0.0, sleep=sleeps.append,
                                                out=self.out), self.run.FINISHED)
        self.assertEqual((len(sleeps), self.saved()["ended"]["reason"]), (1, "its session is gone"))

    def test_with_no_run_the_last_runs_record_is_left_as_it_was(self):
        record = self.root / "build" / "unattended-heartbeat.json"
        record.write_text(json.dumps({"session": "tag-1", "last_nudge": None, "last_error": None,
                                      "ended": {"reason": "its session is gone", "at": "2026-11-12T00:00:00Z"}}),
                          encoding="utf-8")
        before = record.read_bytes()
        (self.root / "build" / "unattended-run.json").unlink()
        self.assertEqual(self.run.heartbeat(self.root, once=True, out=self.out), self.run.FINISHED)
        self.assertEqual(record.read_bytes(), before, "a heartbeat with no run overwrote the last run's record")

    def test_an_unreadable_marker_is_looked_at_again_and_the_runs_state_kept(self):
        # Completion review of D02 T02 §7: a marker that could not be read ended supervision like an absent one.
        marker = self.root / "build" / "unattended-run.json"
        good = marker.read_text(encoding="utf-8")
        (self.root / "build" / "unattended-heartbeat.json").write_text(
            json.dumps({"session": "tag-1", "last_nudge": 500.0, "last_error": None, "ended": None}), encoding="utf-8")
        marker.write_text('{"session": "tag-1", "half": ', encoding="utf-8")  # a write in flight
        with unittest.mock.patch.object(self.run, "_nudge", side_effect=AssertionError("nudged an unread run")):
            self.assertEqual(self.tick(0.0, self.state()), 0)
        self.assertEqual(self.ended, [])
        sleeps = []

        def readable_again(seconds):
            sleeps.append(seconds)
            marker.write_text(good, encoding="utf-8")
            if len(sleeps) == 2:
                raise StopIteration
        marker.write_text('{"session": "tag-1", "half": ', encoding="utf-8")
        with unittest.mock.patch.object(self.run, "_nudge") as nudged:
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: 0.0, sleep=readable_again, out=self.out)
        self.assertIn("the run is not touched, looked at again next tick", self.out.getvalue())
        self.assertEqual(nudged.call_count, 1, "the run was not supervised once its marker read again")
        self.assertEqual((self.saved()["session"], self.saved()["last_nudge"]), ("tag-1", 500.0))

    def test_a_run_its_agent_ended_is_finished_and_another_runs_end_is_not(self):
        (self.root / "build" / "claude-campaign-ended.json").write_text(
            json.dumps({"launch_tag": "other-run", "session_id": "other", "reason": "park"}), encoding="utf-8")
        with unittest.mock.patch.object(self.run, "_nudge"):
            self.assertEqual(self.tick(0.0, self.state()), 0, "another run's end ended this one")
        (self.root / "build" / "claude-campaign-ended.json").write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "reason": "closeout"}), encoding="utf-8")
        self.assertEqual(self.tick(1.0, self.state()), self.run.FINISHED)
        self.assertEqual(self.ended, ["the run ended itself"])

    def test_update_kits_proceeds_for_finished_marker_and_skips_crashed_or_live_marker(self):
        missing_pointer = self.root / "build" / "no-sdk.json"
        env = {**os.environ, self.run.SDK_POINTER_ENV: str(missing_pointer)}
        env.pop(self.run.KITS_CHECKED, None)
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            # A crashed run (no end record) keeps its kits for resume.
            out = __import__("io").StringIO()
            with unittest.mock.patch.object(self.run, "run_alive", return_value=False):
                self.assertFalse(self.run.update_kits(self.root, out))
            self.assertIn("a run is marked, and a resume keeps the kits it ran with", out.getvalue())
            # A finished run whose tmux session is still live also skips kit updates.
            (self.root / "build" / "claude-campaign-ended.json").write_text(
                json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "reason": "operator-stop"}),
                encoding="utf-8")
            out = __import__("io").StringIO()
            with unittest.mock.patch.object(self.run, "run_alive", return_value=True):
                self.assertFalse(self.run.update_kits(self.root, out))
            self.assertIn("a run is marked, and a resume keeps the kits it ran with", out.getvalue())
            # A dead run whose agent already ended it proceeds to the SDK pointer check (fresh start).
            out = __import__("io").StringIO()
            with unittest.mock.patch.object(self.run, "run_alive", return_value=False):
                self.assertFalse(self.run.update_kits(self.root, out))
            self.assertIn("no Conclave-SDK pointer", out.getvalue())

    def test_a_live_guard_with_a_newer_run_id_supersedes_a_stale_end_record(self):
        # A stale end record from an earlier phase (same launch_tag/session, older run_id) must not kill a live guard
        # for a newer run_id; an interrupted end (same run_id on both files) still reads as finished; an unreadable
        # guard defers teardown to the next tick.
        (self.root / "build" / "claude-campaign-ended.json").write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "oldrun111111", "reason": "park"}),
            encoding="utf-8")
        guard_path = self.root / "build" / "claude-campaign-guard.json"
        guard_path.write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "newrun222222"}),
            encoding="utf-8")
        with unittest.mock.patch.object(self.run, "_nudge"):
            self.assertFalse(self.run.run_finished(self.root, self.marker))
            self.assertEqual(self.tick(0.0, self.state()), 0)
        self.assertEqual(self.ended, [])
        guard_path.write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "oldrun111111"}),
            encoding="utf-8")
        self.assertTrue(self.run.run_finished(self.root, self.marker))
        guard_path.write_text("{broken", encoding="utf-8")
        self.assertFalse(self.run.run_finished(self.root, self.marker))
        guard_path.write_text("null", encoding="utf-8")
        self.assertEqual(self.run._read_finished(self.root, self.marker)[0], None)
        self.assertFalse(self.run.run_finished(self.root, self.marker))

    def test_heartbeat_retiring_interrupted_end_preserves_original_end_record(self):
        # Round 2 integration finding: when the heartbeat retires an interrupted park end before start runs,
        # campaign_guard.py end --reason operator-stop preserves the original park record and timestamp.
        guard_mod = importlib.util.module_from_spec(
            importlib.util.spec_from_file_location("campaign_guard_hb_test", TODO / "scripts" / "campaign_guard.py"))
        guard_mod.__spec__.loader.exec_module(guard_mod)
        with unittest.mock.patch.dict(os.environ, {"CONCLAVE_UNATTENDED_TAG": "tag-1"}):
            guard_mod.acquire(str(self.root), "tag-1", 8, "docs/phase-runs/phase-8.md", "job-2", scope="plan")
        rid = guard_mod.read_guard(str(self.root))["run_id"]
        ended_path = self.root / "build" / "claude-campaign-ended.json"
        original = {"run_id": rid, "session_id": "tag-1", "launch_tag": "tag-1",
                    "reason": "park", "at": "2026-12-02T06:12:04Z"}
        ended_path.write_text(json.dumps(original), encoding="utf-8")
        observed, _ = self.run.read_marker(self.root)
        with unittest.mock.patch.object(self.run, "HERE", TODO / "scripts"), \
                unittest.mock.patch.object(self.run, "owned_guard", side_effect=AssertionError("must not re-read guard")), \
                unittest.mock.patch.object(self.run, "tmux",
                                           return_value=subprocess.CompletedProcess(["tmux"], 1, "", "no server running")), \
                unittest.mock.patch.object(self.run, "end_run_processes", return_value=[]):
            outcome = self.real_end_run(self.root, observed, "the run ended itself", self.state(), 1.0,
                                        self.out, finished=True)
        self.assertEqual(outcome, self.run.OVER)
        self.assertIsNone(guard_mod.read_guard(str(self.root)))
        self.assertEqual(json.loads(ended_path.read_text(encoding="utf-8")), original)

    def test_pgid_for_cleanup_skips_pre_boot_pgid_and_stopped_in_heartbeat_refuses_tmux_error(self):
        # Round 4 & 5 findings: a marker from before system boot or with a live recycled group leader must not SIGKILL
        # an unrelated PGID (including through `stop`), tick must defer on unreadable ENDED, and a transient tmux
        # failure querying the stop flag must raise RunError instead of mapping to None.
        marker = {**self.marker, "started": "2026-12-02T06:00:00Z", "pgid": 4321}
        boot_after = self.run._epoch("2026-12-02T06:14:00Z")
        boot_before = self.run._epoch("2026-12-02T05:00:00Z")
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=boot_after):
            self.assertIsNone(self.run._pgid_for_cleanup(marker))
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=boot_before), \
                unittest.mock.patch.object(self.run, "_same_uid", return_value=True), \
                unittest.mock.patch.object(self.run.os, "listdir", return_value=[]):
            # Unreadable or absent /proc/<pgid>/environ with no tagged group member fails closed.
            with unittest.mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
                self.assertIsNone(self.run._pgid_for_cleanup(marker))
            # Same-boot recycled leader: live /proc/<pgid>/environ without our tag returns None.
            with unittest.mock.patch.object(Path, "read_bytes", return_value=b"HOME=/root\0"):
                self.assertIsNone(self.run._pgid_for_cleanup(marker))
            with unittest.mock.patch.object(Path, "read_bytes",
                                            return_value=f"{self.run.TAG}={marker['session']}\0".encode()):
                self.assertEqual(self.run._pgid_for_cleanup(marker), 4321)
        # Entry-point check: `stop` passes None (not raw marker["pgid"]) for a pre-boot marker.
        (self.root / "build" / "unattended-run.json").write_text(json.dumps(marker), encoding="utf-8")
        seen_pgids = []
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=boot_after), \
                unittest.mock.patch.object(self.run, "_alive", return_value=False), \
                unittest.mock.patch.object(self.run, "tmux",
                                           return_value=subprocess.CompletedProcess(["tmux"], 1, "", "no server running")), \
                unittest.mock.patch.object(self.run, "end_run_processes",
                                           side_effect=lambda _s, pgid, **_kw: seen_pgids.append(pgid) or []):
            self.assertEqual(self.run.stop(self.root, out=__import__("io").StringIO()), 0)
        self.assertEqual(seen_pgids, [None])
        # Heartbeat tick defers when ENDED exists but is unreadable instead of removing marker on gone session.
        (self.root / "build" / "unattended-run.json").write_text(json.dumps(self.marker), encoding="utf-8")
        (self.root / "build" / "claude-campaign-ended.json").write_text("{broken", encoding="utf-8")
        self.alive = False
        state = self.state()
        self.assertEqual(self.tick(1.0, state), 0)
        self.assertEqual(self.ended, [])
        self.assertIn("cannot be told", state["last_error"])
        with unittest.mock.patch.object(self.run, "tmux",
                                        return_value=subprocess.CompletedProcess(["tmux"], 1, "", "unknown variable")):
            self.assertIsNone(self.run._stopped_in_heartbeat("demo-heartbeat"))
        with unittest.mock.patch.object(self.run, "tmux",
                                        return_value=subprocess.CompletedProcess(["tmux"], 1, "", "can't find session")):
            self.assertIsNone(self.run._stopped_in_heartbeat("demo-heartbeat"))
        with unittest.mock.patch.object(self.run, "tmux",
                                        return_value=subprocess.CompletedProcess(["tmux"], 1, "", "permission denied")):
            with self.assertRaises(self.run.RunError):
                self.run._stopped_in_heartbeat("demo-heartbeat")

    def test_end_run_aborts_teardown_if_acquire_lands_before_kill(self):
        (self.root / "build" / "claude-campaign-ended.json").write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "oldrun111111", "reason": "park"}),
            encoding="utf-8")
        (self.root / "build" / "claude-campaign-guard.json").write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "newrun222222"}),
            encoding="utf-8")
        observed, _ = self.run.read_marker(self.root)
        with unittest.mock.patch.object(self.run, "tmux") as mock_tmux:
            outcome = self.real_end_run(self.root, observed, "the run ended itself", self.state(), 1.0,
                                        self.out, finished=True)
        self.assertEqual(outcome, self.run.RETRY)
        self.assertIn("no longer finished under the launch lock", self.out.getvalue())
        mock_tmux.assert_not_called()

    def test_acquire_clears_only_superseded_end_records(self):
        ended = self.root / "build" / "claude-campaign-ended.json"
        guard_mod = importlib.util.module_from_spec(
            importlib.util.spec_from_file_location("campaign_guard_test", TODO / "scripts" / "campaign_guard.py"))
        guard_mod.__spec__.loader.exec_module(guard_mod)
        # An unrelated session's end record stays intact.
        ended.write_text(
            json.dumps({"launch_tag": "other-tag", "session_id": "other-session", "run_id": "other111111",
                        "reason": "park"}),
            encoding="utf-8")
        guard_mod.acquire(str(self.root), "tag-1", 8, "docs/phase-runs/phase-8.md", "job-2", scope="plan")
        self.assertTrue(ended.exists(), "acquire deleted another session's end record")
        # A matching interrupted-end run_id stays intact on a same-run re-point.
        rid = guard_mod.read_guard(str(self.root))["run_id"]
        ended.write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": rid, "reason": "park"}),
            encoding="utf-8")
        guard_mod.acquire(str(self.root), "tag-1", 8, "docs/phase-runs/phase-8.md", "job-3", scope="plan")
        self.assertTrue(ended.exists(), "acquire erased a matching interrupted-end record")
        # A superseded end record (same session, different run_id) is cleared.
        ended.write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "oldrun111111", "reason": "park"}),
            encoding="utf-8")
        guard_mod.acquire(str(self.root), "tag-1", 9, "docs/phase-runs/phase-9.md", "job-4", scope="plan")
        self.assertFalse(ended.exists(), "acquire left a superseded end record beside the live guard")
        # A transient unlink error after committing the guard does not fail acquire.
        ended.write_text(
            json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "run_id": "oldrun222222", "reason": "park"}),
            encoding="utf-8")
        real_unlink = os.unlink
        def deny_ended(path):
            if str(path).endswith("claude-campaign-ended.json"):
                raise PermissionError("locked")
            return real_unlink(path)
        with unittest.mock.patch.object(guard_mod.os, "unlink", side_effect=deny_ended):
            out = guard_mod.acquire(str(self.root), "tag-1", 10, "docs/phase-runs/phase-10.md", "job-5", scope="plan")
        self.assertIn("acquire: guard re-pointed", out)

    def test_a_guard_ended_by_stop_is_recorded_as_the_operators_stop(self):
        # The guard reads operator-stop either way: the heartbeat's own cleanup ends it so too. Only the stop's flag
        # in the heartbeat's session tells the operator's stop apart.
        ended = self.root / "build" / "claude-campaign-ended.json"
        for flag, reason in (("tag-1", self.run.STOP_REASON), (None, "the run ended itself"),
                             ("tag-0", "the run ended itself")):
            with self.subTest(flag=flag):
                ended.write_text(json.dumps({"launch_tag": "tag-1", "session_id": "tag-1", "reason": "operator-stop"}),
                                 encoding="utf-8")
                (self.root / "build" / "unattended-run.json").write_text(json.dumps(self.marker), encoding="utf-8")
                self.ended.clear()
                with unittest.mock.patch.object(self.run, "stopped_run", return_value=flag):
                    self.assertEqual(self.tick(0.0, self.state()), self.run.FINISHED)
                self.assertEqual(self.ended, [reason])

    def test_a_run_that_never_took_its_guard_is_not_finished(self):
        with unittest.mock.patch.object(self.run, "_nudge"):
            self.assertEqual(self.tick(0.0, self.state()), 0)
        self.assertEqual(self.ended, [])

    def test_no_marker_ends_the_heartbeat(self):
        (self.root / "build" / "unattended-run.json").unlink()
        self.assertEqual(self.tick(0.0, self.state()), self.run.FINISHED)

    def test_the_state_is_the_runs_own_and_is_read_back(self):
        saved = {"session": "tag-1", "last_nudge": 500.0, "last_error": None, "ended": None}
        (self.root / "build" / "unattended-heartbeat.json").write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(self.run.read_state(self.root, "tag-1")["last_nudge"], 500.0)
        fresh = self.run.read_state(self.root, "tag-2")
        self.assertEqual((fresh["session"], fresh["last_nudge"]), ("tag-2", None), "a new run inherited the state")

    def test_a_state_write_that_fails_keeps_supervising_with_the_state_in_memory(self):
        clock = iter([0.0, 100.0, 200.0])
        sleeps, calls = [], []
        real = self.run.lib.write_atomic

        def flaky(path, text):
            calls.append(1)
            if len(calls) <= 2:
                raise OSError(28, "No space left on device")
            return real(path, text)

        def stop_after_three(_seconds):
            sleeps.append(1)
            if len(sleeps) == 3:
                raise StopIteration
        with unittest.mock.patch.object(self.run.lib, "write_atomic", flaky), \
                unittest.mock.patch.object(self.run, "_nudge"):
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: next(clock), sleep=stop_after_three, out=self.out)
        self.assertIn("could not be written (No space left on device); kept in memory", self.out.getvalue())
        self.assertTrue((self.root / "build" / "unattended-heartbeat.json").exists(), "no write ever succeeded")

    def nudge(self, activity_age, clients, state=None, now=10_000.0, fail=None):
        sent = []

        def tmux(*args, check=False):
            ok = 1 if fail == args[0] else 0
            if args[0] == "display-message":
                return subprocess.CompletedProcess(args, ok, stdout=f"{int(now - activity_age)}\n", stderr="")
            if args[0] == "list-clients":
                # The lines below answer exactly this query: the stub fails a format that no longer asks for them.
                self.assertEqual(args[1:], ("-t", "=demo-run", "-F", "#{client_readonly} #{client_activity}"))
                return subprocess.CompletedProcess(args, ok, stdout="".join(f"{c}\n" for c in clients), stderr="")
            if args[0] == "send-keys":
                sent.append(args)
                return subprocess.CompletedProcess(args, ok, stdout="", stderr="no such pane" if ok else "")
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        state = state if state is not None else self.state()
        with unittest.mock.patch.object(self.run, "tmux", tmux), \
                unittest.mock.patch.object(self.run, "note_resumption") as noted:
            self.tick(now, state)
        return sent, state, noted.call_count

    def test_an_idle_run_is_nudged_and_counted_and_an_active_one_is_not(self):
        idle = PROFILE["idle_minutes"] * 60
        sent, state, noted = self.nudge(idle, [])
        self.assertEqual(sent[0][-1], self.run.NUDGE_PROMPT)
        self.assertEqual((state["last_nudge"], noted), (10_000.0, 1))
        self.assertEqual(self.nudge(idle - 1, [])[0], [])

    def test_an_operator_typing_suppresses_the_nudge_and_a_watcher_or_an_idle_window_does_not(self):
        idle, now, held = PROFILE["idle_minutes"] * 60, 10_000.0, self.run.ATTENDED_SECONDS
        self.assertEqual(self.nudge(idle, [f"0 {int(now - 60)}"])[0], [], "a nudge went to an operator typing")
        self.assertEqual(self.nudge(idle, ["0"])[0], [], "a writable client of unknown activity was nudged over")
        self.assertTrue(self.nudge(idle, [f"1 {int(now)}"])[0], "a read-only watcher suppressed the nudge")
        self.assertTrue(self.nudge(idle, [f"0 {int(now - held)}"])[0], "a window left open suppressed the nudge")
        self.assertTrue(self.nudge(idle, [f"0 {int(now - held - 1)}"])[0], "a window idle past 15 minutes held it off")
        self.assertEqual(self.nudge(idle, [f"0 {int(now - held + 1)}"])[0], [],
                         "a client used inside 15 minutes was nudged over")
        self.assertEqual(self.nudge(idle, [f"1 {int(now)}", f"0 {int(now - held)}", f"0 {int(now - 60)}"])[0], [],
                         "one writable client in use among others did not hold the nudge off")
        self.assertTrue(self.nudge(idle, [f"1 {int(now)}", f"0 {int(now - held)}"])[0],
                        "a watcher and an idle window held the nudge off")

    def test_a_nudge_is_sent_at_most_once_per_idle_minutes_across_a_reload(self):
        idle = PROFILE["idle_minutes"] * 60
        _sent, state, _ = self.nudge(idle, [], now=10_000.0)
        (self.root / "build" / "unattended-heartbeat.json").write_text(json.dumps(state), encoding="utf-8")
        reloaded = self.state()
        self.assertEqual(self.nudge(idle * 3, [], state=reloaded, now=10_000.0 + idle - 1)[0], [])
        self.assertTrue(self.nudge(idle * 3, [], state=reloaded, now=10_000.0 + idle)[0])

    def test_a_failed_tmux_query_or_send_is_not_counted_as_a_nudge(self):
        idle = PROFILE["idle_minutes"] * 60
        for failing in ("display-message", "list-clients", "send-keys"):
            with self.subTest(failing=failing):
                _sent, state, noted = self.nudge(idle, [], fail=failing)
                self.assertIsNone(state["last_nudge"])
                self.assertEqual(noted, 0)
                self.assertTrue(state["last_error"])


T0 = 1_700_000_000  # the fixture's first commit time; the tests' clocks count from it


class HeartbeatShipsTest(unittest.TestCase):
    """The heartbeat's one ship count, its health file, the ship limit and the stall notice (D02 T02 §8), over a real
    repository with injected clocks and tmux answers, on any system."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "repo"
        for rel, source in (("scripts/unattended-run.py", TEMPLATES / "scripts" / "unattended-run.py"),
                            ("scripts/lib/unattended.py", TEMPLATES / "scripts" / "lib" / "unattended.py"),
                            ("scripts/lib/todo_graph.py", TODO / "scripts" / "lib" / "todo_graph.py")):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, self.root / rel)
        (self.root / ".conclave").mkdir()
        self.write_profile()
        (self.root / "docs").mkdir()
        (self.root / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")
        (self.root / ".gitignore").write_text("build/\n", encoding="utf-8")
        self.todo = self.root / "todo" / "02-demo" / "TODO-01-demo.md"
        self.todo.parent.mkdir(parents=True)
        for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                     ["config", "commit.gpgsign", "false"]):
            git(self.root, *args)
        self.base = self.commit("[ ]", "[ ]", "fixture", T0)
        spec = importlib.util.spec_from_file_location("ships_run", self.root / "scripts" / "unattended-run.py")
        self.run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.run)
        self.marker = {"session": "tag-1", "agent_session": "tag-1", "tmux_session": "demo-run",
                       "heartbeat_session": "demo-heartbeat", "agent": "claude", "pgid": 4242,
                       "started": self.run._iso(T0), "resumed": False, "start_commit": self.base,
                       "run_started": self.run._iso(T0), "ship_limit": None,
                       "started_commit": self.base, "tmux_socket": self.run.lib.tmux_socket_path()}  # a run on this kit's server
        self.write_marker()
        self.alive, self.ended, self.out = True, [], __import__("io").StringIO()

        def end_run(root, observed, reason, state, now, out, gone=False, finished=False):
            self.ended.append(reason)
            state["ended"] = {"reason": reason, "at": self.run._iso(now)}
            (root / "build" / "unattended-run.json").unlink()
            return self.run.OVER
        self.nudge = unittest.mock.MagicMock()
        for name, value in (("_alive", lambda name: self.alive), ("end_run", end_run), ("_nudge", self.nudge)):
            patch = unittest.mock.patch.object(self.run, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write_profile(self, **changes):
        (self.root / ".conclave" / "unattended.json").write_text(json.dumps({**PROFILE, **changes}), encoding="utf-8")

    def write_marker(self, **changes):
        (self.root / "build").mkdir(exist_ok=True)
        if "started" in changes:  # a start or a resume records the HEAD it finds
            changes.setdefault("started_commit", git(self.root, "rev-parse", "HEAD").stdout.strip())
        (self.root / "build" / "unattended-run.json").write_text(json.dumps({**self.marker, **changes}),
                                                                 encoding="utf-8")

    def commit(self, s1, s2, message, when):
        self.todo.write_text(TABLE.format(s1=s1, s2=s2), encoding="utf-8")
        git(self.root, "add", "-A")
        env = {**os.environ, "GIT_COMMITTER_DATE": f"@{when} +0000", "GIT_AUTHOR_DATE": f"@{when} +0000"}
        subprocess.run(["git", "commit", "-qm", message], cwd=self.root, check=True, capture_output=True, timeout=60,
                       env=env, creationflags=windowless())
        return git(self.root, "rev-parse", "HEAD").stdout.strip()

    def state(self, tag="tag-1"):
        return self.run.read_state(self.root, tag)

    def tick(self, now, state):
        return self.run.tick(self.root, now, state, self.out)

    def file(self, rel):
        path = self.root / rel
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def test_the_count_advances_by_new_commits_only_and_survives_a_reload(self):
        state = self.state()
        self.tick(T0 + 10, state)
        self.assertEqual((state["ships"], state["counted"], state["last_ship"]), (0, self.base, None))
        self.commit("[x]", "[ ]", "stamp §1", T0 + 100)
        second = self.commit("[x]", "[x]", "stamp §2", T0 + 200)  # two ships between two ticks
        self.tick(T0 + 300, state)
        self.assertEqual((state["ships"], state["counted"]), (2, second))
        self.assertEqual(state["last_ship"], {"commit": second, "at": self.run._iso(T0 + 200)})
        self.run.lib.write_atomic(self.root / "build" / "unattended-heartbeat.json", json.dumps(state))
        reloaded = self.state()
        with unittest.mock.patch.object(self.run.lib, "ships_along", wraps=self.run.lib.ships_along) as along:
            self.tick(T0 + 400, reloaded)
        self.assertEqual((reloaded["ships"], along.call_count), (2, 0), "a reload counted a commit again")
        (self.root / "build" / "unattended-heartbeat.json").unlink()
        fresh = self.state()
        self.tick(T0 + 500, fresh)
        self.assertEqual(fresh["ships"], 2, "the count was not rebuilt from the run's start commit")

    def test_a_git_read_that_fails_is_counted_again_not_read_as_absent(self):
        # Reconciliation 1 of D02 T02 §8: a failed `git show` read as a missing file, and the ship was passed for good.
        state = self.state()
        self.tick(T0 + 10, state)
        shipped = self.commit("[x]", "[ ]", "stamp §1", T0 + 100)
        real, failed = self.run.lib._git, []

        def flaky(root, *args, **kwargs):
            if args[:1] == ("show",) and not failed:
                failed.append(args)
                raise self.run.lib.ShipCountError("git show failed: error: unable to read (I/O error)")
            return real(root, *args, **kwargs)
        with unittest.mock.patch.object(self.run.lib, "_git", flaky):
            self.tick(T0 + 200, state)
        self.assertEqual((state["ships"], state["counted"]), (0, self.base), "the unread commit was counted past")
        self.assertIn("ships could not be counted", state["last_error"])
        self.tick(T0 + 300, state)
        self.assertEqual((state["ships"], state["counted"]), (1, shipped))

    def test_a_failed_state_write_counts_no_commit_twice(self):
        real, calls = self.run.lib.write_atomic, []

        def flaky(path, text):
            calls.append(path.name)
            if calls.count("unattended-heartbeat.json") == 1:
                raise OSError(28, "No space left on device")
            return real(path, text)
        sleeps = []

        def ship_then_stop(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 1:
                self.commit("[x]", "[x]", "stamp §2", T0 + 200)
            else:
                raise StopIteration
        self.commit("[x]", "[ ]", "stamp §1", T0 + 100)
        with unittest.mock.patch.object(self.run.lib, "write_atomic", flaky):
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: T0 + 300, sleep=ship_then_stop, out=self.out)
        self.assertEqual(self.file("build/unattended-heartbeat.json")["ships"], 2)
        self.assertEqual(self.file("build/unattended-health.json")["ships"], 2)

    def test_the_health_file_holds_exact_values_before_and_after_a_ship(self):
        self.assertEqual(self.run.heartbeat(self.root, once=True, clock=lambda: T0 + 3600, out=self.out), 0)
        self.assertEqual(self.file("build/unattended-health.json"),
                         {"alive": True, "run": "tag-1", "writer": "claude", "writer_model": None, "ships": 0,
                          "ship_limit": None, "last_ship": None, "hours_since_ship": 1.0, "last_nudge": None,
                          "updated": self.run._iso(T0 + 3600)})
        shipped = self.commit("[x]", "[ ]", "stamp §1", T0 + 7200)
        self.run.heartbeat(self.root, once=True, clock=lambda: T0 + 9000, out=self.out)
        health = self.file("build/unattended-health.json")
        self.assertEqual((health["ships"], health["hours_since_ship"]), (1, 0.5))
        self.assertEqual(health["last_ship"], {"commit": shipped, "at": self.run._iso(T0 + 7200)})

    def test_a_resume_before_the_first_ship_keeps_the_health_clock(self):
        self.write_marker(started=self.run._iso(T0 + 5000), resumed=True)  # `started` is the resume's own time
        self.run.heartbeat(self.root, once=True, clock=lambda: T0 + 7200, out=self.out)
        self.assertEqual(self.file("build/unattended-health.json")["hours_since_ship"], 2.0)

    def test_the_ended_runs_health_says_not_alive_after_a_failed_write(self):
        self.alive = False
        real, failed = self.run.lib.write_atomic, []

        def health_fails_once(path, text):
            if path.name == "unattended-health.json" and not failed:
                failed.append(1)
                raise OSError(28, "No space left on device")
            return real(path, text)
        sleeps = []
        with unittest.mock.patch.object(self.run.lib, "write_atomic", health_fails_once):
            code = self.run.heartbeat(self.root, clock=lambda: T0 + 60, sleep=sleeps.append, out=self.out)
        self.assertEqual((code, len(sleeps)), (self.run.FINISHED, 1))
        self.assertIs(self.file("build/unattended-health.json")["alive"], False)

    def test_a_legacy_marker_is_counted_from_the_heartbeats_first_look(self):
        legacy = {k: v for k, v in self.marker.items() if k not in ("start_commit", "run_started", "ship_limit")}
        (self.root / "build" / "unattended-run.json").write_text(json.dumps(legacy), encoding="utf-8")
        before = self.commit("[x]", "[ ]", "stamped before the heartbeat looked", T0 + 100)
        state = self.state()
        self.tick(T0 + 200, state)
        self.assertEqual((state["base"], state["ships"], state["run_started"]), (before, 0, self.run._iso(T0)))
        self.commit("[x]", "[x]", "stamp §2", T0 + 300)
        self.tick(T0 + 400, state)
        self.assertEqual(state["ships"], 1)
        self.assertEqual(self.run.read_marker(self.root)[0]["ship_limit"], None, "a legacy run is unbounded")

    def test_a_bounded_run_is_ended_when_it_reaches_its_limit(self):
        self.write_marker(ship_limit=2)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 100)
        state = self.state()
        self.assertEqual(self.tick(T0 + 200, state), 0)
        self.commit("[x]", "[x]", "stamp §2", T0 + 300)
        self.assertEqual(self.tick(T0 + 400, state), self.run.FINISHED)
        self.assertEqual(self.ended, ["the ship limit was reached"])
        self.assertIs(state["alive"], False)

    def notice(self):
        path = self.root / "build" / "unattended-needs-operator.md"
        return path.read_text(encoding="utf-8") if path.exists() else None

    def test_a_run_ended_at_its_limit_leaves_no_stall_notice(self):
        # Round 1 of D02 T02 §8: the limit's end returned before the notice could go, and status kept showing it.
        self.write_marker(ship_limit=1)
        state = self.state()
        self.tick(T0 + 6 * 3600, state)
        self.assertIsNotNone(self.notice())
        self.commit("[x]", "[ ]", "stamp §1", T0 + 6 * 3600 + 30)
        self.assertEqual(self.tick(T0 + 6 * 3600 + 60, state), self.run.FINISHED)
        self.assertIsNone(self.notice(), "the ended run's stall notice was left")

    def test_the_stall_notice_is_written_once_per_stall_hours_and_the_stall_nudge_sent(self):
        state = self.state()
        self.tick(T0 + 6 * 3600 - 60, state)
        self.assertIsNone(self.notice())
        self.assertEqual(self.nudge.call_args.args[-1], self.run.NUDGE_PROMPT)
        self.tick(T0 + 6 * 3600, state)
        first = self.notice()
        self.assertIn("Run: tag-1\n", first)
        self.assertIn("nothing has shipped since the run started", first)
        self.assertEqual(self.nudge.call_args.args[-1], self.run.STALL_PROMPT)
        self.run.lib.write_atomic(self.root / "build" / "unattended-heartbeat.json", json.dumps(state))
        reloaded = self.state()
        with unittest.mock.patch.object(self.run.lib, "write_atomic", wraps=self.run.lib.write_atomic) as writes:
            self.tick(T0 + 7 * 3600, reloaded)
        self.assertEqual([c.args[0].name for c in writes.call_args_list], [], "the notice was written again")
        self.assertEqual(self.nudge.call_args.args[-1], self.run.STALL_PROMPT)
        shipped = self.commit("[x]", "[ ]", "stamp §1", T0 + 8 * 3600)
        self.tick(T0 + 8 * 3600 + 60, reloaded)
        self.assertIsNone(self.notice(), "the notice outlived the next ship")
        self.assertEqual(reloaded["last_ship"]["commit"], shipped)

    def test_an_ended_runs_notice_whose_removal_fails_is_removed_on_the_next_tick(self):
        # Completion review of D02 T02 §8: the removal failed once and nothing tried it again.
        self.write_marker(ship_limit=1)
        state = self.state()
        self.tick(T0 + 6 * 3600, state)
        self.run.lib.write_atomic(self.root / "build" / "unattended-heartbeat.json", json.dumps(state))
        self.commit("[x]", "[ ]", "stamp §1", T0 + 6 * 3600 + 30)
        real, failures = Path.unlink, []

        def unlink(path, *args, **kwargs):
            if path.name == "unattended-needs-operator.md" and len(failures) < 2:
                failures.append(path)
                raise OSError(5, "Input/output error")
            return real(path, *args, **kwargs)
        sleeps = []
        with unittest.mock.patch.object(Path, "unlink", unlink):
            code = self.run.heartbeat(self.root, clock=lambda: T0 + 6 * 3600 + 60, sleep=sleeps.append, out=self.out)
        self.assertEqual((code, len(sleeps), len(failures)), (self.run.FINISHED, 1, 2))
        self.assertIsNone(self.notice(), "the ended run's notice outlived the retry")
        self.assertIs(self.file("build/unattended-health.json")["alive"], False)

    def test_a_tick_that_saw_the_run_alive_never_writes_over_a_stop(self):
        # Reconciliation 3 of D02 T02 §8: a heartbeat that observed the live run wrote its snapshot after `stop` had
        # recorded the end, leaving health alive and no end record, with nothing left to retry.
        real_tick, sleeps = self.run.tick, []

        def tick_then_stop(root, now, state, out=None):
            code = real_tick(root, now, state, out)  # the heartbeat sees the run alive
            self.run.record_stop(root, "tag-1", now, self.out)  # the operator's stop lands before its write
            (root / "build" / "unattended-run.json").unlink()
            return code

        def stop_after_one(seconds):
            sleeps.append(seconds)
            raise StopIteration
        with unittest.mock.patch.object(self.run, "tick", tick_then_stop):
            with self.assertRaises(StopIteration):
                self.run.heartbeat(self.root, clock=lambda: T0 + 60, sleep=stop_after_one, out=self.out)
        self.assertIs(self.file("build/unattended-health.json")["alive"], False, "a stale tick overwrote the stop")
        self.assertEqual(self.file("build/unattended-heartbeat.json")["ended"]["reason"], "stopped by the operator")

    def test_a_stop_handed_over_while_a_tick_ran_is_recorded_before_the_heartbeat_stops(self):
        # Reconciliation 4 of D02 T02 §8: the loop read the marker, stop removed it and handed its end over, the tick
        # found no marker, and the heartbeat exited without the record.
        real_tick, handed = self.run.tick, []

        def stop_hands_over_mid_tick(root, now, state, out=None):
            if not handed:
                handed.append(1)
                (root / "build" / "unattended-run.json").unlink()  # the record failed; the marker went anyway
            return real_tick(root, now, state, out)
        sleeps = []
        with unittest.mock.patch.object(self.run, "tick", stop_hands_over_mid_tick), \
                unittest.mock.patch.object(self.run, "stopped_run", lambda: "tag-1"):
            code = self.run.heartbeat(self.root, clock=lambda: T0 + 60, sleep=sleeps.append, out=self.out)
        self.assertEqual((code, len(sleeps)), (self.run.FINISHED, 1))
        self.assertIs(self.file("build/unattended-health.json")["alive"], False)
        self.assertEqual(self.file("build/unattended-heartbeat.json")["ended"]["reason"], "stopped by the operator")

    def test_a_held_launch_lock_keeps_an_ended_runs_record_pending(self):
        self.alive = False
        held = self.run.lib.launch_lock(self.root)
        sleeps = []

        def release_after_one(seconds):
            sleeps.append(seconds)
            held.__exit__(None, None, None)
        held.__enter__()
        code = self.run.heartbeat(self.root, once=True, clock=lambda: T0 + 60, sleep=release_after_one, out=self.out)
        self.assertEqual((code, len(sleeps)), (self.run.FINISHED, 1))
        self.assertEqual(self.file("build/unattended-heartbeat.json")["ended"]["reason"], "its session is gone")

    def test_a_shorter_stall_hours_and_a_failed_notice_write(self):
        self.write_profile(stall_hours=3)
        state = self.state()
        real, failed = self.run.lib.write_atomic, []

        def notice_fails_once(path, text):
            if path.name == "unattended-needs-operator.md" and not failed:
                failed.append(1)
                raise OSError(28, "No space left on device")
            return real(path, text)
        with unittest.mock.patch.object(self.run.lib, "write_atomic", notice_fails_once):
            self.tick(T0 + 3 * 3600, state)
        self.assertIsNone(self.notice())
        self.assertIn("the stall notice could not be written", state["last_error"])
        self.assertIsNone(state["stall_notice_at"], "a failed write moved the throttle")
        self.tick(T0 + 3 * 3600 + 60, state)
        self.assertIn("stall_hours is 3", self.notice())

    def test_a_resumed_runs_downtime_is_not_a_stall(self):
        # A run resumed 15 hours after its last ship got a stall notice on its first tick (2026-12-23).
        for shipped in (False, True):
            with self.subTest(shipped_before_the_stop=shipped):
                if shipped:
                    self.commit("[x]", "[ ]", "stamp §1", T0 + 600)
                resumed = T0 + 600 + 15 * 3600
                self.write_marker(started=self.run._iso(resumed), resumed=True)
                self.nudge.reset_mock()
                state = self.state()
                self.tick(resumed + 60, state)
                self.assertIsNone(self.notice(), "the time the run was down was counted as a stall")
                self.assertEqual(self.nudge.call_args.args[-1], self.run.NUDGE_PROMPT)
                self.assertGreaterEqual(self.run.health_of(state, resumed + 60)["hours_since_ship"], 15)
                self.tick(resumed + 6 * 3600, state)
                self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())
                self.assertEqual(self.nudge.call_args.args[-1], self.run.STALL_PROMPT)
                self.assertIn(f"since the run was resumed at {self.run._iso(resumed)}", self.notice())
                (self.root / "build" / "unattended-needs-operator.md").unlink()

    def test_a_ship_stamped_in_the_future_counts_from_when_it_was_seen(self):
        state = self.state()
        self.tick(T0 + 3600, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 30 * 3600)
        self.tick(T0 + 2 * 3600, state)
        self.tick(T0 + 8 * 3600 - 60, state)
        self.assertIsNone(self.notice())
        self.tick(T0 + 8 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours\n", self.notice())
        self.tick(T0 + 30 * 3600 + 60, state)  # its stamp has come: still no new work
        self.assertIsNotNone(self.notice())
        self.assertNotIn("the stall notice is removed", self.out.getvalue())

    def test_a_start_or_a_resume_stamped_in_the_future_counts_from_when_it_was_seen(self):
        for resumed in (False, True):
            with self.subTest(resumed=resumed):
                self.write_marker(started=self.run._iso(T0 + 15 * 3600), resumed=resumed)
                state = self.state()
                self.tick(T0, state)
                self.assertIsNone(self.notice())
                self.tick(T0 + 6 * 3600, state)
                self.assertIn("# Nothing has shipped for 6.0 hours", self.notice())
                (self.root / "build" / "unattended-needs-operator.md").unlink()

    def test_a_resume_keeps_when_a_ship_stamped_in_the_future_was_seen(self):
        state = self.state()
        self.commit("[x]", "[ ]", "stamp §1", T0 + 30 * 3600)
        self.tick(T0, state)
        resumed = T0 + 15 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 300, state)
        self.assertIsNone(self.notice())
        self.tick(resumed + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())

    def test_lost_state_does_not_restart_the_clock_for_a_ship_stamped_in_the_future(self):
        self.commit("[x]", "[ ]", "stamp §1", T0 + 60 * 3600)
        resumed = T0 + 15 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 6 * 3600, self.state())
        self.assertIsNotNone(self.notice())
        self.tick(resumed + 6 * 3600 + 60, self.state())  # its memory is gone: the same ship, not a new one
        self.assertIsNotNone(self.notice())

    def test_a_ship_stamped_in_the_future_and_first_seen_after_a_resume_buys_no_time(self):
        state = self.state()
        self.tick(T0, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 60 * 3600)  # the run dies before a heartbeat sees it
        resumed = T0 + 15 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 300, state)
        self.assertIsNone(self.notice())
        self.tick(resumed + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())

    def test_a_clock_corrected_backwards_before_a_resume_keeps_the_resume_as_the_start(self):
        state = self.state()
        self.commit("[x]", "[ ]", "stamp §1", T0 + 18 * 3600)
        self.tick(T0 + 18 * 3600 + 60, state)
        resumed = T0 + 15 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 300, state)
        self.tick(resumed + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())

    def test_a_ship_counted_before_a_resume_never_counts_after_it(self):
        state = self.state()
        self.commit("[x]", "[ ]", "stamp §1", T0 + 18 * 3600)
        self.tick(T0 + 18 * 3600 + 60, state)
        resumed = T0 + 15 * 3600  # the clock was corrected backwards, and the first heartbeat came late
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 4 * 3600, state)
        self.tick(resumed + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())

    def test_a_ship_from_before_a_resume_never_counts_however_late_it_is_first_seen(self):
        state = self.state()
        self.tick(T0, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 18 * 3600)  # the run dies before a heartbeat sees it
        resumed = T0 + 15 * 3600  # the clock was corrected backwards, and the first heartbeat came late
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 4 * 3600, state)
        self.tick(resumed + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())

    def test_a_later_commit_amended_never_makes_an_old_ship_new(self):
        state = self.state()
        self.commit("[x]", "[ ]", "stamp §1", T0 + 18 * 3600)
        resumed = T0 + 15 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        git(self.root, "commit", "-q", "--allow-empty", "-m", "notes")
        self.tick(resumed + 60, state)
        git(self.root, "commit", "-q", "--allow-empty", "--amend", "-m", "notes, reworded")
        self.tick(resumed + 4 * 3600, state)
        self.tick(resumed + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours since the run was resumed\n", self.notice())

    def test_an_amended_later_commit_never_moves_a_ship_already_counted(self):
        state = self.state()
        self.tick(T0 + 60, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 8 * 3600)
        self.tick(T0 + 2 * 3600, state)
        git(self.root, "commit", "-q", "--allow-empty", "-m", "notes")
        self.tick(T0 + 8 * 3600, state)
        self.assertIsNotNone(self.notice())
        git(self.root, "commit", "-q", "--allow-empty", "--amend", "-m", "notes, reworded")
        self.tick(T0 + 8 * 3600 + 60, state)
        self.assertIsNotNone(self.notice(), "an old ship took the notice away")

    def test_a_ship_stamped_ahead_and_found_on_the_first_look_counts_from_then(self):
        resumed = T0 + 15 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.commit("[x]", "[ ]", "stamp §1", resumed + 9 * 3600)
        state = self.state()
        self.tick(resumed + 5 * 3600, state)
        self.tick(resumed + 7 * 3600, state)
        self.assertIsNone(self.notice())
        self.tick(resumed + 11 * 3600, state)
        self.assertIsNotNone(self.notice())

    def test_a_ship_git_cannot_place_is_asked_about_again(self):
        state = self.state()
        self.tick(T0 + 60, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 5 * 3600)
        with unittest.mock.patch.object(self.run.lib, "is_ancestor",
                                        side_effect=[True, self.run.lib.ShipCountError("busy")]):
            self.tick(T0 + 5 * 3600 + 60, state)
        self.tick(T0 + 5 * 3600 + 120, state)
        self.tick(T0 + 7 * 3600, state)
        self.assertIsNone(self.notice(), "the ship was never counted")

    def test_no_alarm_rises_on_a_ship_git_cannot_place(self):
        state = self.state()
        self.tick(T0 + 60, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 5 * 3600)
        with unittest.mock.patch.object(self.run.lib, "is_ancestor",
                                        side_effect=[True, self.run.lib.ShipCountError("busy")]):
            self.tick(T0 + 6 * 3600, state)
        self.assertIsNone(self.notice())
        self.tick(T0 + 11 * 3600, state)
        self.assertIsNotNone(self.notice())

    def test_a_start_commit_git_has_lost_silences_no_alarm(self):
        self.commit("[x]", "[ ]", "stamp §1", T0 + 600)
        self.write_marker(started=self.run._iso(T0 + 3600), resumed=True, started_commit="0" * 40)
        state = self.state()
        self.tick(T0 + 2 * 3600, state)
        self.assertIn("git cannot tell", state["last_error"])
        self.tick(T0 + 7 * 3600, state)
        self.assertIsNotNone(self.notice())

    def test_a_clock_set_back_under_a_live_run_delays_no_alarm(self):
        state = self.state()
        self.tick(T0 + 60, state)
        back = T0 - 15 * 3600
        self.tick(back, state)
        self.tick(back + 6 * 3600, state)
        self.assertIsNotNone(self.notice())

    def test_history_rewritten_back_to_an_earlier_ship_counts_from_that_one(self):
        state = self.state()
        self.commit("[x]", "[ ]", "stamp §1", T0 + 3600)
        self.tick(T0 + 3600 + 60, state)
        self.commit("[x]", "[x]", "stamp §2", T0 + 5 * 3600)
        self.tick(T0 + 5 * 3600 + 60, state)
        git(self.root, "reset", "--hard", "-q", "HEAD~1")
        self.tick(T0 + 7 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours\n", self.notice())

    def test_a_ship_rewritten_out_of_history_buys_no_time(self):
        state = self.state()
        base = git(self.root, "rev-parse", "HEAD")
        self.commit("[x]", "[ ]", "stamp §1", T0 + 5 * 3600)
        self.tick(T0 + 5 * 3600 + 60, state)
        git(self.root, "reset", "--hard", "-q", (base.stdout if hasattr(base, "stdout") else base).strip())
        self.tick(T0 + 6 * 3600, state)
        self.assertIn("# Nothing has shipped for 6.0 hours\n", self.notice())

    def test_a_damaged_stall_clock_is_read_afresh(self):
        started = self.run._iso(T0)
        for damaged in ("x", [], {}, {"start": started}, {"start": started, "since": "soon"}, {"start": started, "since": T0}, {"start": 5, "since": T0}):
            with self.subTest(damaged=damaged):
                self.tick(T0 + 6 * 3600, {**self.state(), "stall_clock": damaged})
                self.assertIsNotNone(self.notice())
                (self.root / "build" / "unattended-needs-operator.md").unlink()

    def test_a_notice_that_could_not_be_removed_keeps_its_reason(self):
        state = self.state()
        self.tick(T0 + 6 * 3600, state)
        self.commit("[x]", "[ ]", "stamp §1", T0 + 6 * 3600 + 30)
        with unittest.mock.patch.object(Path, "unlink", side_effect=OSError(16, "busy")):
            self.tick(T0 + 6 * 3600 + 60, state)
        self.assertIsNotNone(self.notice())
        self.tick(T0 + 6 * 3600 + 120, state)
        self.assertIsNone(self.notice())
        self.assertIn("run tag-1 shipped; the stall notice is removed", self.out.getvalue())

    def test_what_the_stall_clock_counts_from_survives_a_heartbeat_restart(self):
        self.write_marker(started=self.run._iso(T0 + 15 * 3600))
        state = self.state()
        self.tick(T0, state)
        self.run.lib.write_atomic(self.root / "build" / "unattended-heartbeat.json", json.dumps(state))
        self.tick(T0 + 6 * 3600, self.state())
        self.assertIn("# Nothing has shipped for 6.0 hours", self.notice())

    def test_a_removed_notice_claims_no_cause_when_the_state_was_lost(self):
        self.commit("[x]", "[ ]", "stamp §1", T0 + 600)
        self.tick(T0 + 8 * 3600, self.state())
        self.assertIsNotNone(self.notice())
        resumed = T0 + 20 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 60, self.state())  # a fresh state: the crash came before it was written
        self.assertIsNone(self.notice())
        self.assertIn("run tag-1 is within stall_hours (6); the stall notice is removed", self.out.getvalue())

    def test_the_log_says_why_a_stall_notice_was_removed(self):
        state = self.state()
        self.tick(T0 + 6 * 3600, state)
        resumed = T0 + 20 * 3600
        self.write_marker(started=self.run._iso(resumed), resumed=True)
        self.tick(resumed + 60, state)
        self.assertIsNone(self.notice())
        self.assertIn("run tag-1 was resumed; the stall notice is removed", self.out.getvalue())
        self.assertNotIn("shipped; the stall notice", self.out.getvalue())
        self.tick(resumed + 6 * 3600, state)
        self.commit("[x]", "[ ]", "stamp §1", resumed + 6 * 3600 + 30)
        self.tick(resumed + 6 * 3600 + 60, state)
        self.assertIsNone(self.notice())
        self.assertIn("run tag-1 shipped; the stall notice is removed", self.out.getvalue())
        self.tick(resumed + 12 * 3600 + 60, state)
        self.write_profile(stall_hours=9)
        self.tick(resumed + 12 * 3600 + 120, state)
        self.assertIsNone(self.notice())
        self.assertIn("run tag-1 is within stall_hours (9); the stall notice is removed", self.out.getvalue())

    def test_another_runs_notice_is_not_removed_by_this_run(self):
        self.run.lib.write_atomic(self.root / "build" / "unattended-needs-operator.md", "# x\n\nRun: tag-0\n")
        self.tick(T0 + 60, self.state())
        self.assertIn("Run: tag-0", self.notice())

    def test_status_shows_the_stall_notice(self):
        state = self.state()
        self.tick(T0 + 6 * 3600, state)
        out = __import__("io").StringIO()
        self.run.status(self.root, out)
        self.assertIn("needs operator:\n# Nothing has shipped for 6.0 hours", out.getvalue())


DAMAGED_RECORDS = ["", '[{"sets": []}]', "   \n", "null", "[]", "{}", '{"sets": 1}', '{"sets": [1]}',
                   '{"sets": [{"links": []}]}',
                   '{"sets": [{"args": {"ShortcutDir": ""}, "links": []}]}',
                   '{"sets": [{"args": {"ShortcutDir": "C:\\\\d"}, "links": 1}]}']


def record_variants(record):
    """(label, record) for each way a record can differ from what the shortcut writer writes: every key dropped or in
    another case, every value of another type, every text empty (D02 T02 §12's class of damaged records)."""
    import copy

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                yield f"{path}.{key} dropped", lambda r, k=key: r.pop(k), path
                yield f"{path}.{key} as {key.swapcase()}", lambda r, k=key: r.__setitem__(k.swapcase(), r.pop(k)), path
                yield f"{path}.{key} of another type", lambda r, k=key, v=value: r.__setitem__(
                    k, 1 if not isinstance(v, int) else "1"), path
                yield from walk(value, f"{path}.{key}")
        elif isinstance(node, list) and node:
            yield from walk(node[0], f"{path}[0]")
        elif isinstance(node, str):
            yield f"{path} empty", None, path

    def at(root, path):
        node = root
        for part in path.replace("[0]", ".[0]").split(".")[1:]:
            node = node[0] if part == "[0]" else node[part]
        return node

    for label, change, path in walk(record, "$"):
        damaged = copy.deepcopy(record)
        if change is None:  # an empty text: set where it is held
            parent_path, _, key = path.rpartition(".")
            at(damaged, parent_path)[key] = ""
        else:
            change(at(damaged, path))
        yield label, damaged


def lenient_files(record):
    """(label, text) for each file a lenient JSON parser takes and strict JSON refuses, made from `record` (D02 T02
    §12, reconciliation 11: the readers must agree on the file, not only on its fields)."""
    text = json.dumps(record)
    first = next(iter(record["sets"][0]["args"]))
    yield "a trailing comma in an object", text[:-1] + ",}"
    yield "a trailing comma in a list", text.replace("]", ",]", 1)
    yield "a line comment", "// written by hand\n" + text
    yield "a block comment", "/* x */" + text
    yield "a single-quoted string", text.replace('"Ubuntu"', "'Ubuntu'", 1)
    yield "an unquoted key", text.replace('"sets"', "sets", 1)
    yield "NaN", text[:-1] + ', "n": NaN}'
    yield "a repeated key", text[:-1] + ', "sets": []}'
    yield "a key repeated in another case", text.replace(f'"{first}"', f'"{first.lower()}": "x", "{first}"', 1)


def damaged_bytes(record):
    """(label, bytes) for each file whose bytes are not strict UTF-8 although its text looks like `record` (D02 T02
    §12, reconciliation 12: a replacement character hid a damaged byte from the script's own decoder)."""
    text = json.dumps(record).encode("utf-8")
    at = text.index(b'"Ubuntu"') + 2
    yield "a byte that is not UTF-8", text[:at] + b"\xff" + text[at:]
    yield "a cut UTF-8 sequence", text[:at] + b"\xc3" + text[at:]
    yield "an overlong encoding", text[:at] + b"\xc0\xaf" + text[at:]
    yield "an encoded surrogate", text[:at] + b"\xed\xa0\x80" + text[at:]
    yield "UTF-16", json.dumps(record).encode("utf-16")


class ShortcutStateTest(unittest.TestCase):
    """`status` names a Windows link whose recorded command is not the current one (D02 T02 §12): seen 2026-11-18,
    links written before the writable-attach fix kept `attach --watch`, so the operator's window ignored every key."""

    def setUp(self):
        self.run = load_run_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def record(self, *sets):
        self.run.lib.write_atomic(self.root / self.run.SHORTCUTS, json.dumps({"sets": [
            {"written": when, "args": {"Distro": "Ubuntu", "Icon": "C:\\brand.png", "Project": "C:\\demo",
                                       "ShortcutDir": folder, "IconDir": "C:\\icons"}, "links": links}
            for folder, when, links in sets]}))

    def current(self):
        return [{"label": "Demo Claude campaign", "kind": "claude", "command": self.run.start_command("claude")},
                {"label": "Demo - Watch run", "kind": "watch", "command": self.run.watch_command()},
                {"label": "Demo - Stop run", "kind": "stop", "command": self.run.stop_command()}]

    def test_no_record_current_links_and_a_stale_one(self):
        self.assertEqual(self.run.shortcut_state(self.root), "none recorded")
        self.record(("C:\\desk", "2026-11-18T10:54:00Z", self.current()))
        said = self.run.shortcut_state(self.root)
        self.assertTrue(said.startswith("current as recorded (3 written 2026-11-18T10:54:00Z;"), said)
        self.assertIn("-Check", said)
        links = self.current()
        links[0]["command"] = ("python3 scripts/unattended-run.py start --agent claude; "
                               "python3 scripts/unattended-run.py attach --watch")
        self.record(("C:\\desk", "2026-11-18T10:54:00Z", links))
        said = self.run.shortcut_state(self.root)
        self.assertTrue(said.startswith("stale: Demo Claude campaign: recorded before the current commands"), said)
        self.assertNotIn("Watch run", said)
        self.assertIn("pwsh scripts/unattended-shortcut.ps1 -Refresh", said)

    def test_two_folders_are_judged_apart(self):
        old = self.current()
        old[2]["command"] = "python3 scripts/unattended-run.py stop"
        self.record(("C:\\desk", "2026-11-18T10:54:00Z", self.current()), ("D:\\other", "2026-11-17T09:00:00Z", old))
        said = self.run.shortcut_state(self.root)
        self.assertTrue(said.startswith("stale: Demo - Stop run (in D:\\other, written 2026-11-17T09:00:00Z):"), said)
        self.assertIn("with -ShortcutDir for each folder", said)

    def test_a_link_of_a_kind_there_is_no_command_for_is_stale(self):
        gone = {"label": "Demo Gone campaign", "kind": "gone", "command": "x"}
        self.record(("C:\\desk", "w", self.current() + [gone]))
        self.assertTrue(self.run.shortcut_state(self.root).startswith("stale: Demo Gone campaign"))

    def test_a_link_of_the_wrong_shape_makes_the_record_damaged(self):
        # Round 1 of D02 T02 §12's review: a link with no kind read as current. A link the writer would not write is
        # now a damaged record, never a current one.
        for links in ([{}], [{"label": "x", "kind": None, "command": None}], ["text"]):
            with self.subTest(links=links):
                self.record(("C:\\desk", "w", links))
                self.assertTrue(self.run.shortcut_state(self.root).startswith(f"{self.run.SHORTCUTS} cannot be read"))

    def test_a_file_that_is_not_strict_utf8_is_damaged(self):
        (self.root / "build").mkdir(exist_ok=True)
        whole = {"sets": [{"written": "w", "args": {"Distro": "Ubuntu", "Icon": "i", "Project": "p",
                                                     "ShortcutDir": "C:\\desk", "IconDir": "c"},
                           "links": self.current()}]}
        for label, data in damaged_bytes(whole):
            with self.subTest(label):
                (self.root / self.run.SHORTCUTS).write_bytes(data)
                self.assertTrue(self.run.shortcut_state(self.root).startswith(f"{self.run.SHORTCUTS} cannot be read"))
                out = __import__("io").StringIO()
                self.assertEqual(self.run.shortcut_record(self.root / self.run.SHORTCUTS, out), 3)
        (self.root / self.run.SHORTCUTS).write_bytes(b"\xef\xbb\xbf" + json.dumps(whole).encode("utf-8"))
        out = __import__("io").StringIO()
        self.assertEqual(self.run.shortcut_record(self.root / self.run.SHORTCUTS, out), 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue()), whole)

    def test_a_file_strict_json_refuses_is_damaged(self):
        (self.root / "build").mkdir(exist_ok=True)
        whole = {"sets": [{"written": "w", "args": {"Distro": "Ubuntu", "Icon": "i", "Project": "p",
                                                     "ShortcutDir": "C:\\desk", "IconDir": "c"},
                           "links": self.current()}]}
        for label, text in lenient_files(whole):
            with self.subTest(label):
                (self.root / self.run.SHORTCUTS).write_text(text, encoding="utf-8")
                self.assertTrue(self.run.shortcut_state(self.root).startswith(f"{self.run.SHORTCUTS} cannot be read"))

    def test_every_field_the_writer_writes_is_required_in_its_own_case_and_type(self):
        # The class, generated from the writer's shape (reconciliations 1, 7, 9 and 10): each field dropped, its key
        # in another case, or its value of another type makes the record damaged.
        (self.root / "build").mkdir(exist_ok=True)
        whole = {"sets": [{"written": "w", "args": {"Distro": "Ubuntu", "Icon": "i", "Project": "p",
                                                     "ShortcutDir": "C:\\desk", "IconDir": "c"},
                           "links": self.current()}]}
        (self.root / self.run.SHORTCUTS).write_text(json.dumps(whole), encoding="utf-8")
        self.assertTrue(self.run.shortcut_state(self.root).startswith("current as recorded"))
        variants = list(record_variants(whole))
        self.assertGreaterEqual(len(variants), 40)
        for label, damaged in variants:
            with self.subTest(label):
                (self.root / self.run.SHORTCUTS).write_text(json.dumps(damaged), encoding="utf-8")
                self.assertTrue(self.run.shortcut_state(self.root).startswith(f"{self.run.SHORTCUTS} cannot be read"))

    def test_every_damaged_record_is_said_to_be_one(self):
        # The class (reconciliations 1, 7 and 8): status reads the record by the shape the script and forge read it by.
        (self.root / "build").mkdir(exist_ok=True)
        for text in DAMAGED_RECORDS:
            with self.subTest(record=text):
                (self.root / self.run.SHORTCUTS).write_text(text, encoding="utf-8")
                said = self.run.shortcut_state(self.root)
                self.assertTrue(said.startswith(f"{self.run.SHORTCUTS} cannot be read"), said)
                self.assertIn("move it aside", said)
                self.assertIn("-ShortcutDir '<folder>', once for each folder", said)

    def test_a_record_that_cannot_be_opened_now_is_never_called_damaged(self):
        # Reconciliation 14: a record another program held read as damaged, so the advice was to move a sound one.
        self.record(("C:\\desk", "w", self.current()))
        with unittest.mock.patch.object(Path, "read_bytes", side_effect=PermissionError(13, "Permission denied")):
            out = __import__("io").StringIO()
            self.assertEqual(self.run.shortcut_record(self.root / self.run.SHORTCUTS, out), self.run.SHORTCUT_BUSY)
            self.assertIn("it cannot be opened now (Permission denied)", out.getvalue())
            said = self.run.shortcut_state(self.root)
        self.assertIn("look again once nothing holds it", said)
        self.assertNotIn("move it aside", said)

    def test_an_unreadable_record_says_so(self):
        (self.root / "build").mkdir()
        (self.root / self.run.SHORTCUTS).write_text("{", encoding="utf-8")
        self.assertIn("cannot be read", self.run.shortcut_state(self.root))
        self.record()
        self.assertIn("names no links", self.run.shortcut_state(self.root))
        self.record(("C:\\desk", "w", []))
        self.assertIn("names no links", self.run.shortcut_state(self.root))

    def test_status_prints_the_shortcut_state(self):
        (self.root / ".conclave").mkdir()
        self.run.lib.write_atomic(self.root / ".conclave/unattended.json", json.dumps(PROFILE))
        self.run.lib.write_atomic(self.root / PROFILE["prompt_file"], "Process the plan.\n")
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(self.run, "_alive", return_value=False):
            self.run.status(self.root, out)
        self.assertIn("\nshortcuts: none recorded\n", out.getvalue())


class KillWaitTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(signal, "SIGKILL"), "SIGKILL is POSIX")
    def test_a_killed_process_slow_to_die_is_waited_for(self):
        # 2026-11-12, WSL under load: a crashed run's child took over 10 s to die after SIGKILL (its I/O on /mnt had
        # to finish first), and the operator's resume was refused. A simulated clock: it dies 20 s after the kill.
        run = load_run_module()
        clock, killed = {"now": 0.0}, {}

        def tagged(_session):
            return [] if "at" in killed and clock["now"] - killed["at"] >= 20 else [4242]

        def sleep(seconds):
            clock["now"] += seconds
        with unittest.mock.patch.object(run, "tagged", tagged), \
                unittest.mock.patch.object(run.os, "kill", lambda pid, sig: killed.setdefault("at", clock["now"])), \
                unittest.mock.patch.object(run.time, "monotonic", lambda: clock["now"]), \
                unittest.mock.patch.object(run.time, "sleep", sleep):
            self.assertEqual(run.end_run_processes("tag-1", None, grace=2), [])
        self.assertIn("at", killed, "the process was never sent SIGKILL")

    @unittest.skipUnless(hasattr(signal, "SIGKILL"), "SIGKILL is POSIX")
    def test_a_killed_group_leader_not_yet_reaped_is_waited_for(self):
        # 2026-11-13, CI and WSL: the group was read once, right after SIGKILL, while its killed leader waited to be
        # reaped, so a clean stop or resume reported a survivor. Simulated clock: the group goes 2 s after the kill.
        run = load_run_module()
        clock, killed = {"now": 0.0}, {}

        def group_alive(_pgid):
            return not ("at" in killed and clock["now"] - killed["at"] >= 2)

        def sleep(seconds):
            clock["now"] += seconds
        with unittest.mock.patch.object(run, "tagged", lambda _session: []), \
                unittest.mock.patch.object(run, "_group_alive", group_alive), \
                unittest.mock.patch.object(run.os, "killpg", lambda pgid, sig: killed.setdefault("at", clock["now"])), \
                unittest.mock.patch.object(run.time, "monotonic", lambda: clock["now"]), \
                unittest.mock.patch.object(run.time, "sleep", sleep):
            self.assertEqual(run.end_run_processes("tag-1", 4242, grace=2), [])


# Each call is one line of the report, so a launcher that runs the script twice (start, then watch) is seen whole.
STUB_LAUNCHER = '''import json, os, sys
with open(os.environ["STUB_REPORT"], "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\\n")
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
'''


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "a desktop entry is Linux's, and its command bash's")
class DesktopEntryTest(unittest.TestCase):
    """D02 T02 §10: the entry `shortcut` writes is run as a desktop runs it: its Exec, from its Path."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.project = base / "My Proj's"  # a space and a quote
        (self.project / ".conclave").mkdir(parents=True)
        (self.project / "docs").mkdir()
        (self.project / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")
        (self.project / ".conclave" / "unattended.json").write_text(json.dumps(
            {**PROFILE, "runners": {"agy": {"model": "gemini-4-neon-medium", "effort": "medium"}}}), encoding="utf-8")
        self.apps = base / "applications"
        self.report = base / "report.json"
        self.run = load_run_module()

    def activate(self, entry, exit_code=0):
        """Run the entry's Exec from its Path, the way a desktop runs a Terminal=true entry, with Enter typed."""
        fields = dict(line.split("=", 1) for line in entry.read_text(encoding="utf-8").splitlines() if "=" in line)
        scripts = Path(fields["Path"]) / "scripts"
        scripts.mkdir(exist_ok=True)
        (scripts / "unattended-run.py").write_text(STUB_LAUNCHER, encoding="utf-8")
        return subprocess.run(__import__("shlex").split(fields["Exec"]), cwd=fields["Path"], input="\n",
                              capture_output=True, text=True, timeout=60, creationflags=windowless(),
                              env={**os.environ, "STUB_REPORT": str(self.report), "STUB_EXIT": str(exit_code)})

    def test_the_entry_starts_the_run_on_its_runner_from_the_project(self):
        out = __import__("io").StringIO()
        self.assertEqual(self.run.shortcut(self.project, "agy", self.apps, False, out), 0)
        entry = self.apps / "demo-agy-campaign.desktop"
        fields = dict(line.split("=", 1) for line in entry.read_text(encoding="utf-8").splitlines() if "=" in line)
        self.assertEqual((fields["Name"], fields["Terminal"], fields["Path"]), ("demo Gemini campaign", "true",
                                                                               str(self.project)))
        done = self.activate(entry)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        got = [json.loads(line) for line in self.report.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(g["argv"], Path(g["cwd"])) for g in got],
                         [(["start", "--agent", "agy"], self.project), (["attach"], self.project)])

    def test_a_failed_start_says_so_and_waits_for_enter(self):
        self.run.shortcut(self.project, None, self.apps, False, __import__("io").StringIO())
        entry = self.apps / "demo-claude-campaign.desktop"
        fields = dict(line.split("=", 1) for line in entry.read_text(encoding="utf-8").splitlines() if "=" in line)
        (Path(fields["Path"]) / "scripts").mkdir(exist_ok=True)
        (Path(fields["Path"]) / "scripts" / "unattended-run.py").write_text(STUB_LAUNCHER, encoding="utf-8")
        waiting = subprocess.Popen(__import__("shlex").split(fields["Exec"]), cwd=fields["Path"], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=windowless(),
                                   env={**os.environ, "STUB_REPORT": str(self.report), "STUB_EXIT": "1"})
        self.addCleanup(lambda: waiting.poll() is None and waiting.kill())
        time.sleep(2)
        self.assertIsNone(waiting.poll(), "the terminal closed without waiting for Enter")
        out, _ = waiting.communicate("\n", timeout=60)  # Enter: it closes
        self.assertIn("The run did not start: the reason is above. Press Enter to close.", out)
        self.assertEqual(waiting.returncode, 0)

    def test_remove_takes_this_projects_entries_only(self):
        for agent in ("claude", "agy"):
            self.run.shortcut(self.project, agent, self.apps, False, __import__("io").StringIO())
        other = self.apps / "other-claude-campaign.desktop"
        other.write_text("[Desktop Entry]\nX-Conclave-Project=/elsewhere\n", encoding="utf-8")
        (self.project / ".conclave" / "unattended.json").write_text("{broken", encoding="utf-8")  # the profile changed
        self.assertEqual(self.run.shortcut(self.project, None, self.apps, True, __import__("io").StringIO()), 0)
        self.assertEqual([p.name for p in self.apps.iterdir()], ["other-claude-campaign.desktop"])

    def test_a_runner_the_profile_lacks_is_refused(self):
        with self.assertRaisesRegex(self.run.UsageError, "no runner for codex"):
            self.run.shortcut(self.project, "codex", self.apps, False, __import__("io").StringIO())


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "the Windows shortcuts' commands are bash's, in WSL")
class ControlCommandTest(unittest.TestCase):
    """The commands the Windows "Watch run" and "Stop run" shortcuts run in the project, run in bash as WSL runs
    them."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        (self.project / "scripts").mkdir()
        (self.project / "scripts" / "unattended-run.py").write_text(STUB_LAUNCHER, encoding="utf-8")
        self.report = self.project / "report.json"
        self.run = load_run_module()

    def bash(self, command, typed, exit_code=0):
        return subprocess.run(["bash", "-lc", command], cwd=self.project, input=typed, capture_output=True, text=True,
                              timeout=60, creationflags=windowless(),
                              env={**os.environ, "STUB_REPORT": str(self.report), "STUB_EXIT": str(exit_code)})

    def called(self):
        lines = self.report.read_text(encoding="utf-8").splitlines() if self.report.exists() else []
        return [json.loads(line)["argv"] for line in lines] or None

    def test_start_starts_then_attaches_and_a_run_already_going_is_attached(self):
        # The start is refused when a run is already going (exit 1), and the attach still opens on it. It attaches
        # writable: a read-only tmux client takes no keys or mouse but detach, not even a scroll (2026-11-18).
        for start_exit in (0, 1):
            with self.subTest(start_exit=start_exit):
                self.report.unlink(missing_ok=True)
                command = self.run.start_command("claude").replace(
                    "python3 scripts/unattended-run.py start",
                    f"STUB_EXIT={start_exit} python3 scripts/unattended-run.py start", 1)
                done = self.bash(command, "")
                self.assertEqual((done.returncode, self.called()),
                                 (0, [["start", "--agent", "claude"], ["attach"]]), done.stdout + done.stderr)
                self.assertNotIn("Press Enter", done.stdout)

    def test_a_start_with_nothing_to_attach_to_says_so_and_waits_for_enter(self):
        done = self.bash(self.run.start_command("claude"), "\n", exit_code=1)
        self.assertEqual(self.called(), [["start", "--agent", "claude"], ["attach"]])
        self.assertIn("The run did not start: the reason is above. Press Enter to close.", done.stdout)
        self.assertEqual(done.returncode, 0)

    def test_the_window_of_a_failed_run_closes_by_itself(self):
        # Derick, 2026-12-25: windows of failed runs stayed on the desktop until somebody pressed Enter in each.
        for command in (self.run.start_command("claude"), self.run.watch_command(), self.run.stop_command()):
            with self.subTest(command=command):
                self.assertIn("read -r -t 600 _", command)
                shell = subprocess.Popen(["bash", "-lc", command.replace("-t 600", "-t 1")], cwd=self.project,
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=windowless(),
                                         env={**os.environ, "STUB_REPORT": str(self.report), "STUB_EXIT": "1"})
                self.addCleanup(shell.stdin.close)
                self.addCleanup(lambda s=shell: s.poll() is None and s.kill())
                if command == self.run.stop_command():
                    shell.stdin.write(b"n\n")
                    shell.stdin.flush()
                # Nobody types and the terminal stays open: it ends, and well, or Windows Terminal keeps the tab.
                self.assertEqual(shell.wait(timeout=30), 0)

    def test_a_refused_start_leaves_its_reason_in_a_file_until_the_next_start(self):
        kept = self.project / self.run.START_FAILED
        with unittest.mock.patch.object(self.run, "run_host", return_value=None), \
                unittest.mock.patch.object(self.run, "start", side_effect=self.run.RunError("no room")), \
                unittest.mock.patch.object(sys, "stderr", __import__("io").StringIO()):
            self.assertEqual(self.run.main(["--root", str(self.project), "start"]), 1)
        self.assertRegex(kept.read_text(encoding="utf-8"), r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d no room\n$")
        with unittest.mock.patch.object(self.run, "run_host", return_value=None), \
                unittest.mock.patch.object(self.run, "start", return_value=0):
            self.assertEqual(self.run.main(["--root", str(self.project), "start"]), 0)
        self.assertFalse(kept.exists(), "a run that starts leaves the reason of an older refusal behind")

    def test_a_reason_file_that_cannot_be_removed_does_not_stop_a_start(self):
        (self.project / self.run.START_FAILED).mkdir(parents=True)
        with unittest.mock.patch.object(self.run, "run_host", return_value=None), \
                unittest.mock.patch.object(self.run, "start", return_value=0) as start:
            self.assertEqual(self.run.main(["--root", str(self.project), "start"]), 0)
        start.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "the run lives on Linux and in WSL")
    def test_a_refused_preflight_leaves_its_fail_lines_in_the_file(self):
        script = self.project / "refuses.py"
        script.write_text("print('PASS git'); print('FAIL room: 2 GB free'); print('FAIL agent: too old'); raise SystemExit(1)")
        real = subprocess.Popen  # window-exempt: a mock wrapper; the script under test passes its own flags
        with unittest.mock.patch.object(self.run.subprocess, "Popen",
                                        lambda args, **kw: real([sys.executable, str(script)], **kw)), \
                unittest.mock.patch.object(self.run, "effective_conclave_have", return_value=""):
            code = self.run.run_preflight(self.project, None, {"agent": "claude", "preflight": []}, __import__("io").StringIO())
        self.assertEqual(code, 1)
        self.assertIn(" FAIL room: 2 GB free; FAIL agent: too old\n",
                      (self.project / self.run.START_FAILED).read_text(encoding="utf-8"))

    def test_watch_attaches_with_keyboard_and_mouse(self):
        done = self.bash(self.run.watch_command(), "")
        self.assertEqual((done.returncode, self.called()), (0, [["attach"]]), done.stdout + done.stderr)
        self.assertNotIn("Press Enter", done.stdout)

    def test_watch_with_no_run_says_so_and_waits_for_enter(self):
        done = self.bash(self.run.watch_command(), "\n", exit_code=1)
        self.assertIn("There is no run to watch: the reason is above. Press Enter to close.", done.stdout)
        self.assertEqual(done.returncode, 0)

    def test_stop_asks_first_and_stops_only_on_y(self):
        for typed, argv in (("y\n\n", [["stop"]]), ("n\n\n", None), ("\n\n", None), ("yes\n\n", None)):
            with self.subTest(typed=typed):
                self.report.unlink(missing_ok=True)
                done = self.bash(self.run.stop_command(), typed)
                self.assertEqual((done.returncode, self.called()), (0, argv), done.stdout + done.stderr)
                self.assertIn("Press Enter to close.", done.stdout)
                if argv is None:
                    self.assertIn("Not stopped.", done.stdout)


class ScheduledStartTest(unittest.TestCase):
    def test_a_start_from_a_scheduled_task_is_refused_however_it_was_reached(self):
        # D02 T02 §9: the automations kit marks every process a scheduled task runs; the launcher owns the refusal.
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.dict(os.environ, {"CONCLAVE_AUTOMATION": "demo-nightly"}), \
                unittest.mock.patch.object(run.lib, "load_profile", side_effect=AssertionError("it went on")):
            with self.assertRaisesRegex(run.UsageError, "scheduled task demo-nightly .*operator starts it"):
                run.start(Path(tmp))


@unittest.skipUnless(os.name == "posix", "the commands are Linux's and WSL's: Windows is told to use WSL")
class RunHostTest(unittest.TestCase):
    """A project whose run lives on another machine (`[unattended] host` in .conclave/local.toml): the same commands,
    so its desktop shortcuts too, reach the run there and start nothing here."""

    def setUp(self):
        self.run_module = load_run_module()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "demo project"
        (self.root / ".conclave").mkdir(parents=True)
        self.settings('[unattended]\nhost = "me@server"\n')

    def settings(self, text):
        (self.root / ".conclave" / "local.toml").write_text(text, encoding="utf-8")

    def sent(self, *argv, code=0, env=None):
        """(exit code, stderr, the ssh commands sent) of one command line."""
        calls = []

        def ssh(command, **_):
            if command[0] != "ssh":  # git, asked what is not pushed: nothing to say in a folder that is no repository
                return subprocess.CompletedProcess(command, 128, "", "")
            calls.append(command)
            return subprocess.CompletedProcess(command, code)

        clean = {k: v for k, v in os.environ.items()
                 if k not in ("CONCLAVE_AUTOMATION", "CONCLAVE_UNATTENDED_RUN", "CONCLAVE_UNATTENDED_REMOTE")}
        with unittest.mock.patch.object(self.run_module.subprocess, "run", ssh), \
                unittest.mock.patch.dict(os.environ, {**clean, **(env or {})}, clear=True), \
                unittest.mock.patch.object(self.run_module.sys, "stderr", io.StringIO()) as err:
            return self.run_module.main(["--root", str(self.root), *argv]), err.getvalue(), calls

    def test_each_command_runs_in_the_same_folder_there_and_gives_its_exit_code(self):
        for argv in (["start", "--agent", "agy", "--ships", "2"], ["attach", "--watch"], ["status"], ["stop"]):
            with self.subTest(argv):
                code, _, calls = self.sent(*argv, code=3)
                self.assertEqual((code, len(calls)), (3, 1))
                self.assertEqual((calls[0][0], calls[0][-2]), ("ssh", "me@server"))
                shell = shlex.split(calls[0][-1])
                self.assertEqual(shell[:2], ["bash", "-lc"])
                self.assertIn(f"cd {shlex.quote(str(self.root.resolve()))} && ", shell[2])
                self.assertTrue(shell[2].endswith("python3 scripts/unattended-run.py " + " ".join(argv)), shell[2])

    def test_a_folder_of_its_own_there(self):
        self.settings('[unattended]\nhost = "server"\nroot = "/srv/demo"\n')
        self.assertIn("cd /srv/demo && ", shlex.split(self.sent("status")[2][0][-1])[2])

    def test_the_machine_the_run_lives_on_runs_it_itself(self):
        with unittest.mock.patch.object(self.run_module, "status", return_value=0) as status:
            self.assertEqual(self.sent("status", env={"CONCLAVE_UNATTENDED_REMOTE": "1"})[::2], (0, []))
            self.settings('[vault]\nname = "x"\n')
            self.assertEqual(self.sent("status")[::2], (0, []))
            (self.root / ".conclave" / "local.toml").unlink()
            self.assertEqual(self.sent("status")[::2], (0, []))
        self.assertEqual(status.call_count, 3)

    def test_no_start_goes_out_from_a_scheduled_task_or_beside_a_run_marked_here(self):
        code, err, calls = self.sent("start", env={"CONCLAVE_AUTOMATION": "nightly"})
        self.assertEqual((code, calls), (2, []))
        self.assertIn("scheduled task nightly", err)
        (self.root / "build").mkdir(exist_ok=True)  # the refusal above left its reason there
        (self.root / self.run_module.MARKER).write_text("{}", encoding="utf-8")
        code, err, calls = self.sent("start")
        self.assertEqual((code, calls), (2, []))
        self.assertIn("a run is still marked on this machine", err)

    def test_a_start_that_was_sent_works_on_what_was_pushed_and_never_moves_a_run_s_tree(self):
        run = self.run_module
        base = Path(self.root.parent)
        origin, here, other = base / "origin", base / "here", base / "other"
        git(base, "init", "-q", "--bare", "-b", "main", str(origin))
        for clone in (here, other):
            git(base, "clone", "-q", str(origin), str(clone))
            git(clone, "config", "user.name", "t")
            git(clone, "config", "user.email", "t@example.com")
            git(clone, "checkout", "-q", "-B", "main")
            if clone == here:
                git(here, "commit", "-q", "--allow-empty", "-m", "one")
                git(here, "push", "-q", "-u", "origin", "main")
        git(other, "pull", "-q", "origin", "main")

        def push():
            git(other, "commit", "-q", "--allow-empty", "-m", "more")
            git(other, "push", "-q", "origin", "main")

        def head(clone):
            return git(clone, "rev-parse", "HEAD").stdout

        def caught_up(env):
            with unittest.mock.patch.dict(os.environ, env), \
                    unittest.mock.patch.object(run.lib, "load_profile", return_value={"branch": "main"}):
                return run.catch_up(here.resolve(), io.StringIO())

        push()
        self.assertTrue(caught_up({"CONCLAVE_UNATTENDED_REMOTE": "1"}))
        self.assertEqual(head(here), head(other))
        self.assertFalse(caught_up({"CONCLAVE_UNATTENDED_REMOTE": "1"}))
        push()
        (here / run.MARKER).write_text("{}", encoding="utf-8")
        self.assertFalse(caught_up({"CONCLAVE_UNATTENDED_REMOTE": "1"}))
        (here / run.MARKER).unlink()
        git(here, "checkout", "-q", "-b", "side")
        self.assertFalse(caught_up({"CONCLAVE_UNATTENDED_REMOTE": "1"}))
        self.assertNotEqual(head(here), head(other))

    def test_a_start_of_this_machine_brings_in_what_was_pushed_before_the_kits(self):
        """2026-12-24: Wallpapers tested its kits for 16 minutes, and only then said that it was one commit behind."""
        run, base = self.run_module, Path(self.root.parent)
        origin, here, other = base / "origin", base / "here", base / "other"
        git(base, "init", "-q", "--bare", "-b", "main", str(origin))
        for clone in (here, other):
            git(base, "clone", "-q", str(origin), str(clone))
            git(clone, "config", "user.name", "t")
            git(clone, "config", "user.email", "t@example.com")
            git(clone, "checkout", "-q", "-B", "main")
            if clone == here:
                (here / ".gitignore").write_text("build/\n", encoding="utf-8")  # as in every project: the launch lock is there
                git(here, "add", ".gitignore")
                git(here, "commit", "-q", "-m", "one")
                git(here, "push", "-q", "-u", "origin", "main")
        git(other, "pull", "-q", "origin", "main")
        out = io.StringIO()

        def push():
            git(other, "commit", "-q", "--allow-empty", "-m", "more")
            git(other, "push", "-q", "origin", "main")

        def level():
            return git(here, "rev-parse", "HEAD").stdout == git(other, "rev-parse", "HEAD").stdout

        def caught_up(**env):
            with unittest.mock.patch.dict(os.environ, {"CONCLAVE_UNATTENDED_REMOTE": "", run.KITS_CHECKED: "", **env}), \
                    unittest.mock.patch.object(run.lib, "load_profile", return_value={"branch": "main"}):
                return run.catch_up(here.resolve(), out)

        self.assertFalse(caught_up())
        push()
        self.assertFalse(caught_up(**{run.KITS_CHECKED: "1"}))  # the kits were just tested on this tree
        (here / "unsaved.txt").write_text("x", encoding="utf-8")
        git(here, "config", "status.showUntrackedFiles", "no")
        self.assertFalse(caught_up())  # somebody's work is never moved: the preflight names it
        (here / "unsaved.txt").unlink()
        (here / run.MARKER).parent.mkdir(exist_ok=True)
        self.assertFalse(level())
        self.assertTrue(caught_up())
        self.assertTrue(level())
        (here / "build" / "own.txt").write_text("mine", encoding="utf-8")  # ignored here, and now pushed by another
        (other / "build").mkdir()
        (other / "build" / "own.txt").write_text("theirs", encoding="utf-8")
        git(other, "add", "-f", "build/own.txt")
        push()
        with self.assertRaisesRegex(run.RunError, "could not be brought in"):
            caught_up()
        self.assertEqual((here / "build" / "own.txt").read_text(encoding="utf-8"), "mine")
        (here / "build" / "own.txt").unlink()
        real = subprocess.run  # window-exempt: a mock wrapper; the script under test passes its own flags

        def edited(args, *rest, **kept):
            if "fetch" in args:
                (here / "draft.txt").write_text("begun during the fetch", encoding="utf-8")
            return real(args, *rest, **kept)

        with unittest.mock.patch.object(run.subprocess, "run", side_effect=edited), \
                self.assertRaisesRegex(run.RunError, "changed while GitHub was read"):
            caught_up()
        (here / "draft.txt").unlink()
        self.assertFalse(level())
        git(here, "commit", "-q", "--allow-empty", "-m", "mine")
        with self.assertRaisesRegex(run.RunError, "1 commit.s. stand on origin/main and 1 only here"):
            caught_up()
        shutil.move(origin, base / "gone")
        self.assertFalse(caught_up())
        self.assertIn("GitHub did not answer", out.getvalue())

    def test_a_start_names_the_work_here_that_the_run_there_will_not_have(self):
        run, origin = self.run_module, self.root.parent / "origin"
        git(self.root.parent, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "t")
        git(self.root, "config", "user.email", "t@example.com")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "one")
        git(self.root, "remote", "add", "origin", str(origin))
        git(self.root, "push", "-q", "-u", "origin", "main")
        self.assertIsNone(run.unsent(self.root))
        git(self.root, "commit", "-q", "--allow-empty", "-m", "two")
        (self.root / "new.txt").write_text("x", encoding="utf-8")
        self.assertEqual(run.unsent(self.root), "1 commit(s) not pushed and 1 file(s) not committed")
        with unittest.mock.patch.object(run, "unsent", return_value="work"):
            code, err, calls = self.sent("start")
        self.assertEqual((code, len(calls)), (0, 1))
        self.assertIn("has work: the run on me@server works without them", err)

    def test_a_run_does_not_stop_itself_through_the_host(self):
        self.assertEqual(self.sent("stop", env={"CONCLAVE_UNATTENDED_RUN": "1"})[::2], (2, []))

    def test_settings_that_cannot_be_used_start_nothing(self):
        for text in ("[unattended\n", "[unattended]\nhost = 3\n", '[unattended]\nhost = "-oProxyCommand=x"\n',
                     '[unattended]\nhost = "s"\nroot = "relative"\n'):
            with self.subTest(text):
                self.settings(text)
                code, err, calls = self.sent("start")
                self.assertEqual((code, calls), (2, []))
                self.assertIn("local.toml", err)

    def test_a_host_that_cannot_be_reached_is_said(self):
        code, err, _ = self.sent("attach", code=255)
        self.assertEqual(code, 255)
        self.assertIn("me@server could not be reached", err)
        self.assertEqual(self.sent("start", code=255)[0], 255)
        kept = (self.root / self.run_module.START_FAILED).read_text(encoding="utf-8")
        self.assertIn("me@server could not be reached", kept, "a start's window can say why")


class DescribeTest(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir("/proc/self"), "/proc is Linux's")
    def test_a_surviving_process_is_named_with_its_command_state_and_parent(self):
        run = load_run_module()
        said = run.describe([os.getpid(), 2 ** 22 + 1])
        self.assertRegex(said, rf"^{os.getpid()} \(.*python.*; state \S+ .*; parent {os.getppid()}\), ")
        self.assertTrue(said.endswith(f"{2 ** 22 + 1} (ended since)"))


class WindowsTest(unittest.TestCase):
    def test_windows_is_told_to_use_wsl(self):
        run = load_run_module()
        with unittest.mock.patch.object(run.os, "name", "nt"), \
                unittest.mock.patch.object(run.sys, "stderr", new_callable=lambda: __import__("io").StringIO()) as err:
            self.assertEqual(run.main(["status"]), 1)
        self.assertIn("run this in WSL", err.getvalue())



class HostEnvTest(unittest.TestCase):
    def test_a_suite_run_inside_a_run_does_not_leak_its_markers(self):
        env = host_env({"PATH": "/bin", "TMUX": "x", "CONCLAVE_UNATTENDED_RUN": "1", "CONCLAVE_UNATTENDED_TAG": "t"})
        self.assertEqual(env, {"PATH": "/bin"})


class WriterModelLaunchAndResumeTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(unittest.mock.patch.dict(os.environ, host_env(), clear=True))

    def _make_root(self, tmp, model="claude-opus-4-6"):
        root = Path(tmp)
        (root / ".conclave").mkdir(parents=True, exist_ok=True)
        (root / "build").mkdir(parents=True, exist_ok=True)
        (root / "prompt.md").write_text("go\n", encoding="utf-8")
        profile = {
            "schema_version": 1, "name": "demo", "agent": "claude", "model": model, "effort": "medium",
            "prompt_file": "prompt.md", "branch": "main", "skip_permissions": True, "tools": [],
            "min_disk_gb": 1, "min_ram_gb": 1, "idle_minutes": 10, "stall_hours": 6,
            "tick_seconds": 300, "preflight": [],
        }
        (root / ".conclave" / "unattended.json").write_text(json.dumps(profile), encoding="utf-8")
        return root

    def test_launch_exports_conclave_writer_model_in_tmux_argv(self):
        run = load_run_module()
        tmux_calls = []

        def fake_tmux(*args, check=False):
            tmux_calls.append(args)
            if args[:2] == ("list-keys", "-T"):
                return subprocess.CompletedProcess(args, 0, "", "")
            if args[:2] == ("display-message", "-p") and "#{pane_pid}" in args:
                return subprocess.CompletedProcess(args, 0, "4242\n", "")
            if args[:2] == ("display-message", "-p") and "#{pane_dead}" in args[3]:
                return subprocess.CompletedProcess(args, 0, "0 0\n", "")
            return subprocess.CompletedProcess(args, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(run, "tmux", side_effect=fake_tmux), \
                unittest.mock.patch.object(run, "STARTUP_SECONDS", 0):
            pid = run._launch(Path(tmp), "demo-run", ["claude", "--model", "claude-opus-4-6"], "sess-1",
                              writer_model="claude-opus-4-6")
        self.assertEqual(pid, 4242)
        respawn = next(c for c in tmux_calls if c and c[0] == "respawn-pane")
        self.assertIn("CONCLAVE_WRITER_MODEL=claude-opus-4-6", respawn)

    def test_fresh_resume_mismatch_refusal_legacy_marker_and_fallback(self):
        import contextlib
        import io
        run = load_run_module()
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp, model="claude-opus-4-6")
            launched = []
            cleaned = []

            def fake_launch(_root, _sess, argv, tag, writer_model=None):
                launched.append((argv, tag, writer_model))
                return 2000 + len(launched)

            base_patches = [
                unittest.mock.patch.object(run, "_alive", return_value=False),
                unittest.mock.patch.object(run, "run_alive", return_value=False),
                unittest.mock.patch.object(run, "end_run_processes", side_effect=lambda *a, **kw: cleaned.append(a) or []),
                unittest.mock.patch.object(run, "run_preflight", return_value=0),
                unittest.mock.patch.object(run, "update_kits", return_value=False),
                unittest.mock.patch.object(run.lib, "head_commit", return_value=sha),
                unittest.mock.patch.object(run.lib, "write_claim", return_value=None),
                unittest.mock.patch.object(run.lib, "launch_lock", return_value=contextlib.nullcontext()),
                unittest.mock.patch.object(run, "_end_old_guard", return_value=None),
                unittest.mock.patch.object(run, "_launch", side_effect=fake_launch),
            ]
            with contextlib.ExitStack() as stack:
                for p in base_patches:
                    stack.enter_context(p)
                # 1. Fresh start records model and exports it.
                out = io.StringIO()
                self.assertEqual(run.start(root, supervise=False, out=out), 0)
                m1 = run.read_marker(root)[0]
                self.assertEqual(m1["model"], "claude-opus-4-6")
                self.assertEqual(launched[-1][2], "claude-opus-4-6")

                # 2. Matching resume keeps session and exports model.
                self.assertEqual(run.start(root, supervise=False, out=io.StringIO()), 0)
                m2 = run.read_marker(root)[0]
                self.assertTrue(m2["resumed"])
                self.assertEqual(m2["session"], m1["session"])
                self.assertEqual(m2["model"], "claude-opus-4-6")

                # 3. Mismatched profile model refuses BEFORE cleanup and BEFORE launch, leaving marker untouched.
                before_bytes = (root / run.MARKER).read_bytes()
                cleaned.clear()
                launched.clear()
                self._make_root(tmp, model="claude-sonnet-4-6")
                with self.assertRaisesRegex(run.RunError, "used writer 'claude' model 'claude-opus-4-6'.*'claude-sonnet-4-6'"):
                    run.start(root, supervise=False, out=io.StringIO())
                self.assertEqual(cleaned, [])
                self.assertEqual(launched, [])
                self.assertEqual((root / run.MARKER).read_bytes(), before_bytes)

                # 4. Legacy marker without `model` (pre-D00-T06-s2) transitions cleanly to a fresh session (never resuming old).
                self._make_root(tmp, model="claude-opus-4-6")
                legacy = {k: v for k, v in m1.items() if k not in ("model", "writer", "writer_model")}
                (root / run.MARKER).write_text(json.dumps(legacy), encoding="utf-8")
                out_leg = io.StringIO()
                self.assertEqual(run.start(root, supervise=False, out=out_leg), 0)
                m_leg = run.read_marker(root)[0]
                self.assertFalse(m_leg["resumed"])
                self.assertNotEqual(m_leg["session"], m1["session"])
                self.assertEqual(m_leg["model"], "claude-opus-4-6")
                self.assertIn("marker recorded no model", out_leg.getvalue())

            # 5. Resume failure fallback starts a fresh session with model recorded and exported.
            calls = [0]

            def fail_once(_root, _sess, argv, tag, writer_model=None):
                calls[0] += 1
                if calls[0] == 1:
                    raise run.RunError("died on resume")
                return 3000

            with contextlib.ExitStack() as stack:
                for p in base_patches[:-1]:
                    stack.enter_context(p)
                stack.enter_context(unittest.mock.patch.object(run, "_launch", side_effect=fail_once))
                out_fb = io.StringIO()
                self.assertEqual(run.start(root, supervise=False, out=out_fb), 0)
                m_fb = run.read_marker(root)[0]
                self.assertFalse(m_fb["resumed"])
                self.assertEqual(m_fb["model"], "claude-opus-4-6")
                self.assertEqual(calls[0], 2)

    def test_stop_and_tick_keep_working_for_pre_upgrade_alias_profile_while_start_refuses(self):
        import contextlib
        import io
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp, model="claude-latest")
            with self.assertRaisesRegex(run.lib.ProfileError, "exact non-moving model id"):
                run.start(root, supervise=False, out=io.StringIO())
            # Heartbeat tick and stop both accept pre-upgrade alias profiles via strict_model=False.
            self.assertEqual(run.tick(root, 0.0, {}, out=io.StringIO()), run.FINISHED)
            with contextlib.ExitStack() as stack:
                stack.enter_context(unittest.mock.patch.object(run.lib, "launch_lock", return_value=contextlib.nullcontext()))
                stack.enter_context(unittest.mock.patch.object(run, "_alive", return_value=False))
                stack.enter_context(unittest.mock.patch.object(run, "tmux", return_value=subprocess.CompletedProcess([], 0, "", "")))
                self.assertEqual(run.stop(root, out=io.StringIO()), 0)


class ConclaveHaveSanitizationTest(unittest.TestCase):
    """D06 T04 §5: unattended launch boundaries strip attended and production from CONCLAVE_HAVE."""

    def test_conclave_have_sanitize_precedence_and_all_launch_boundaries(self):
        import io
        run = load_run_module()
        # 1. Pure sanitization: mixed case, whitespace, empty fields, restricted-only, and None/empty
        self.assertEqual(run.sanitize_conclave_have("network,attended,production"), "network")
        self.assertEqual(run.sanitize_conclave_have(" attended , windows-host , PRODUCTION , , network "), "windows-host,network")
        self.assertEqual(run.sanitize_conclave_have("attended,production"), "")
        self.assertEqual(run.sanitize_conclave_have("ATTENDED, Production "), "")
        self.assertEqual(run.sanitize_conclave_have(""), "")
        self.assertEqual(run.sanitize_conclave_have(None), "")

        # 2. Precedence: shell value wins when present (including explicit ""), else fallback to tmux global env
        with unittest.mock.patch.object(run, "_tmux_global_env", return_value="network,production"):
            self.assertEqual(run.effective_conclave_have({}), "network")
            self.assertEqual(run.effective_conclave_have({"CONCLAVE_HAVE": ""}), "")
            self.assertEqual(run.effective_conclave_have({"CONCLAVE_HAVE": "windows-host,attended"}), "windows-host")
            self.assertEqual(run.effective_conclave_have({"CONCLAVE_HAVE": "attended,production"}), "")

        # 2b. A timed-out/failed tmux show-environment lookup raises RunError instead of silently dropping capabilities
        with (
            unittest.mock.patch.object(os, "name", "posix"),
            unittest.mock.patch.object(run, "tmux", return_value=subprocess.CompletedProcess([], -1, "", "timed out")),
            self.assertRaises(run.RunError),
        ):
            run.effective_conclave_have({})
        with (
            unittest.mock.patch.object(os, "name", "posix"),
            unittest.mock.patch.object(run, "tmux", return_value=subprocess.CompletedProcess([], 1, "", "unknown variable: CONCLAVE_HAVE")),
        ):
            self.assertEqual(run.effective_conclave_have({}), "")

        # 3. All three launch boundaries (_launch, run_preflight, _launch_heartbeat) pass CONCLAVE_UNATTENDED_RUN=1
        #    and sanitized CONCLAVE_HAVE (including explicit empty "" override when restricted-only) without mutating os.environ.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for raw_env, expected_have in (
                (" attended , network , PRODUCTION , , windows-host ", "network,windows-host"),
                ("attended,production", ""),
            ):
                with self.subTest(raw_env=raw_env):
                    tmux_calls: list[tuple[str, ...]] = []

                    def fake_tmux(*args, check=False):
                        tmux_calls.append(args)
                        if args and args[0] == "display-message" and "#{pane_pid}" in args:
                            return subprocess.CompletedProcess(args, 0, "4321\n", "")
                        if args and args[0] == "display-message" and "#{pane_dead}" in args:
                            return subprocess.CompletedProcess(args, 0, "0 0\n", "")
                        if args and args[0] == "list-keys":
                            return subprocess.CompletedProcess(args, 0, "", "")
                        return subprocess.CompletedProcess(args, 0, "", "")

                    captured_popen_env: list[dict[str, str]] = []

                    class FakeProc:
                        returncode = 0
                        def __init__(self, args, **kwargs):
                            captured_popen_env.append(dict(kwargs["env"]))
                            r_fd, w_fd = os.pipe()
                            os.close(w_fd)
                            self.stdout = os.fdopen(r_fd, "rb")
                        def wait(self, timeout=None):
                            return 0
                        def poll(self):
                            return 0

                    before_inside = os.environ.get("CONCLAVE_UNATTENDED_RUN")
                    with (
                        unittest.mock.patch.dict(os.environ, {"CONCLAVE_HAVE": raw_env}, clear=False),
                        unittest.mock.patch.object(run, "tmux", side_effect=fake_tmux),
                        unittest.mock.patch.object(run, "STARTUP_SECONDS", 0.0),
                        unittest.mock.patch.object(run, "_alive", return_value=False),
                        unittest.mock.patch.object(subprocess, "Popen", side_effect=FakeProc),
                        unittest.mock.patch.object(run.select, "select", side_effect=lambda r, w, x, t=None: (r, [], [])),
                    ):
                        # (a) _launch
                        run._launch(root, "demo-run", ["true"], "sess-1", writer_model="claude-opus-5-5")
                        new_sess = [c for c in tmux_calls if c and c[0] == "new-session"][0]
                        self.assertIn(f"CONCLAVE_HAVE={expected_have}", new_sess)
                        self.assertIn("CONCLAVE_UNATTENDED_RUN=1", new_sess)
                        set_envs = [c for c in tmux_calls if c and c[0] == "set-environment"]
                        self.assertIn(("set-environment", "-t", "=demo-run", "CONCLAVE_HAVE", expected_have), set_envs)
                        self.assertIn(("set-environment", "-t", "=demo-run", "CONCLAVE_UNATTENDED_RUN", "1"), set_envs)
                        respawn = [c for c in tmux_calls if c and c[0] == "respawn-pane"][0]
                        self.assertIn(f"CONCLAVE_HAVE={expected_have}", respawn)
                        self.assertIn("CONCLAVE_UNATTENDED_RUN=1", respawn)

                        # (b) run_preflight
                        profile = {**PROFILE, "preflight": []}
                        run.run_preflight(root, None, profile, io.StringIO())
                        self.assertEqual(captured_popen_env[-1]["CONCLAVE_HAVE"], expected_have)
                        self.assertEqual(captured_popen_env[-1]["CONCLAVE_UNATTENDED_RUN"], "1")

                        # (c) _launch_heartbeat
                        tmux_calls.clear()
                        run._launch_heartbeat(root, "demo-heartbeat", io.StringIO())
                        hb_new = [c for c in tmux_calls if c and c[0] == "new-session"][0]
                        self.assertIn(f"CONCLAVE_HAVE={expected_have}", hb_new)
                        self.assertIn("CONCLAVE_UNATTENDED_RUN=1", hb_new)
                        hb_sets = [c for c in tmux_calls if c and c[0] == "set-environment"]
                        self.assertEqual(hb_sets, [], "heartbeat sets session env atomically via new-session -e")

                        # Caller's own os.environ was not mutated (operator can still stop from launching shell)
                        self.assertEqual(os.environ.get("CONCLAVE_HAVE"), raw_env)
                        self.assertEqual(os.environ.get("CONCLAVE_UNATTENDED_RUN"), before_inside)

    @needs_tmux
    def test_conclave_have_stripped_in_real_tmux_writer_fresh_window_and_preflight(self):
        """Real Linux/WSL tmux test: server global CONCLAVE_HAVE=network,production with unset shell var
        yields CONCLAVE_HAVE=network and CONCLAVE_UNATTENDED_RUN=1 in both writer pane and a fresh second window."""
        import io
        import shlex
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            tmux_dir = Path(tmp) / "tmux"
            tmux_dir.mkdir(mode=0o700)
            writer_out = Path(tmp) / "writer-env.json"
            win2_out = Path(tmp) / "win2-env.json"
            dump_py = (
                "import json, os, sys, time; "
                "t = sys.argv[1] + '.tmp'; "
                "open(t, 'w').write(json.dumps({'have': os.environ.get('CONCLAVE_HAVE'), "
                "'inside': os.environ.get('CONCLAVE_UNATTENDED_RUN')})); "
                "os.replace(t, sys.argv[1]); "
                "time.sleep(30)"
            )
            env_patch = {"TMUX_TMPDIR": str(tmux_dir)}
            with (
                unittest.mock.patch.dict(os.environ, env_patch, clear=False),
                unittest.mock.patch.object(run, "STARTUP_SECONDS", 0.4),
            ):
                os.environ.pop("CONCLAVE_HAVE", None)
                try:
                    # Boot isolated tmux server and plant global CONCLAVE_HAVE=network,production
                    run.tmux("new-session", "-d", "-s", "seed-srv", "sleep 30", check=True)
                    run.tmux("set-environment", "-g", "CONCLAVE_HAVE", "network,production", check=True)

                    run._launch(root, "demo-run", [sys.executable, "-c", dump_py, str(writer_out)], "sess-tmux")
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline and not writer_out.is_file():
                        time.sleep(0.05)
                    self.assertTrue(writer_out.is_file(), "writer pane must dump its env")
                    w_env = json.loads(writer_out.read_text(encoding="utf-8"))
                    self.assertEqual(w_env["have"], "network")
                    self.assertEqual(w_env["inside"], "1")

                    # A fresh second window in demo-run must also inherit the sanitized session env, NOT server global!
                    run.tmux("new-window", "-d", "-t", "=demo-run:", "-n", "extra",
                             "exec " + shlex.join([sys.executable, "-c", dump_py, str(win2_out)]), check=True)
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline and not win2_out.is_file():
                        time.sleep(0.05)
                    self.assertTrue(win2_out.is_file(), "second window must dump its env")
                    w2_env = json.loads(win2_out.read_text(encoding="utf-8"))
                    self.assertEqual(w2_env["have"], "network")
                    self.assertEqual(w2_env["inside"], "1")

                    # Real preflight child re-injection: a project preflight check that re-injects CONCLAVE_HAVE=production
                    # inherits CONCLAVE_UNATTENDED_RUN=1 through unattended-preflight.py and cannot regain production!
                    pf_out = Path(tmp) / "preflight-reinject.json"
                    todo_lib = TODO / "scripts" / "lib"
                    pf_script = Path(tmp) / "check_reinject.py"
                    pf_script.write_text(
                        "import json, os, sys\n"
                        f"sys.path.insert(0, {str(todo_lib)!r})\n"
                        "import todo_graph\n"
                        "os.environ['CONCLAVE_HAVE'] = 'network,production,ATTENDED'\n"
                        "have = sorted(todo_graph.session_needs(os.getcwd()))\n"
                        f"open({str(pf_out)!r}, 'w').write(json.dumps({{'inside': os.environ.get('CONCLAVE_UNATTENDED_RUN'), 'have': have}}))\n",
                        encoding="utf-8",
                    )
                    (root / "todo").mkdir(exist_ok=True)
                    (root / "todo" / "plan.json").write_text(
                        json.dumps({"needs": ["windows-host", "arm64-host", "owner-decision", "network", "production", "attended"]}),
                        encoding="utf-8",
                    )
                    (root / "docs").mkdir(exist_ok=True)
                    (root / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")
                    (root / ".conclave").mkdir(exist_ok=True)
                    pf_profile = {
                        **PROFILE,
                        "preflight": [{"name": "reinject", "command": [sys.executable, str(pf_script)], "timeout_seconds": 30}],
                    }
                    (root / ".conclave" / "unattended.json").write_text(json.dumps(pf_profile), encoding="utf-8")
                    pf_buf = io.StringIO()
                    run.run_preflight(root, None, pf_profile, pf_buf)
                    self.assertTrue(pf_out.is_file(), f"preflight check must execute and record its env: {pf_buf.getvalue()}")
                    pf_data = json.loads(pf_out.read_text(encoding="utf-8"))
                    self.assertEqual(pf_data["inside"], "1")
                    self.assertIn("network", pf_data["have"])
                    self.assertEqual({v.lower() for v in pf_data["have"]} & {"attended", "production"}, set())
                finally:
                    run.tmux("kill-server")


class StopCheckoutScope(unittest.TestCase):
    """D06 T04 §9: tag started tmux sessions with resolved checkout root and scope stop/recovery by session_id."""

    def setUp(self):
        self.enterContext(unittest.mock.patch.dict(os.environ, host_env(), clear=True))

    def _seed_checkout(self, base: Path, name: str, profile_name: str = "demo") -> Path:
        root = base / name
        (root / ".conclave").mkdir(parents=True, exist_ok=True)
        (root / "build").mkdir(parents=True, exist_ok=True)
        (root / "docs").mkdir(parents=True, exist_ok=True)
        (root / "docs" / "unattended-prompt.md").write_text(PROMPT, encoding="utf-8")
        (root / ".conclave" / "unattended.json").write_text(
            json.dumps({**PROFILE, "name": profile_name}), encoding="utf-8"
        )
        return root

    def _fake_tmux(self, sessions: dict[str, dict]):
        """Stateful fake tmux supporting list-sessions (with server pid), show-environment, list-panes, and if-shell -F."""
        calls: list[tuple[str, ...]] = []

        def fake(*args: str, check: bool = False) -> subprocess.CompletedProcess:
            calls.append(args)
            cmd = args[0] if args else ""
            cur_pid = str(sessions.get("__server_pid__", "9001"))
            if cmd == "list-sessions":
                if sessions.get("__list_error__"):
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr=sessions["__list_error__"])
                live = [(k, v) for k, v in sessions.items() if not k.startswith("__")]
                if not live:
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr="no server running on /tmp/tmux")
                lines = [f"{cur_pid}\t{k}\t{v['id']}" for k, v in live]
                return subprocess.CompletedProcess(args, 0, stdout="\n".join(lines) + "\n", stderr="")
            if cmd == "show-environment":
                target = args[2] if len(args) > 3 and args[1] == "-t" else ""
                var = args[-1]
                entry = next((v for k, v in sessions.items() if not k.startswith("__") and v["id"] == target), None)
                if entry is None:
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"can't find session: {target}")
                if entry.get("env_error"):
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr=entry["env_error"])
                if var in entry.get("env", {}):
                    val = entry["env"][var]
                    if val is None:
                        return subprocess.CompletedProcess(args, 0, stdout=f"-{var}\n", stderr="")
                    return subprocess.CompletedProcess(args, 0, stdout=f"{var}={val}\n", stderr="")
                return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"unknown variable: {var}")
            if cmd == "list-panes":
                target = args[args.index("-t") + 1] if "-t" in args else ""
                entry = next((v for k, v in sessions.items() if not k.startswith("__") and v["id"] == target), None)
                if entry is None:
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"can't find session: {target}")
                pids = entry.get("pids", [])
                return subprocess.CompletedProcess(args, 0, stdout="\n".join(str(p) for p in pids) + ("\n" if pids else ""), stderr="")
            if cmd == "if-shell" and len(args) >= 4 and args[1] == "-F":
                cond, action = args[2], args[3]
                expected_pid = cond.split(",", 1)[1].rstrip("}") if "," in cond else ""
                if expected_pid != cur_pid:
                    return subprocess.CompletedProcess(args, 0, stdout="__SERVER_MISMATCH__\n", stderr="")
                parts = __import__("shlex").split(action)
                if parts and parts[0] == "set-environment" and len(parts) >= 5:
                    target, var, val = parts[2], parts[3], parts[4]
                    entry = next((v for k, v in sessions.items() if not k.startswith("__") and v["id"] == target), None)
                    if entry is None:
                        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"can't find session: {target}")
                    if var in entry.get("setenv_fail", ()):
                        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"can't find session: {target}")
                    entry.setdefault("env", {})[var] = val
                    entry.setdefault("setenv_order", []).append(var)
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
                if parts and parts[0] == "kill-session" and len(parts) >= 3:
                    target = parts[2]
                    found = next((k for k, v in sessions.items() if not k.startswith("__") and v["id"] == target), None)
                    if found is None:
                        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"can't find session: {target}")
                    if sessions[found].get("kill_error"):
                        return subprocess.CompletedProcess(args, 1, stdout="", stderr=sessions[found]["kill_error"])
                    del sessions[found]
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        return fake, calls

    def test_launch_and_heartbeat_tag_single_creation_time_root_env(self):
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = self._seed_checkout(Path(tmp), "checkout-a")
            expected = str(root.resolve())
            calls: list[tuple[str, ...]] = []

            def fake_tmux(*args: str, check: bool = False):
                calls.append(args)
                if args and args[0] == "list-sessions":
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr="no server running")
                if args and args[0] == "display-message":
                    fmt = args[-1]
                    if "pane_pid" in fmt:
                        return subprocess.CompletedProcess(args, 0, stdout="12345\n", stderr="")
                    return subprocess.CompletedProcess(args, 0, stdout="0\n", stderr="")
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

            with unittest.mock.patch.object(run, "tmux", side_effect=fake_tmux), \
                    unittest.mock.patch.object(run, "_without_menus"), \
                    unittest.mock.patch.object(run.time, "sleep"):
                run._launch(root, "demo-run", ["echo", "ok"], "sid-1")
                buf = io.StringIO()
                self.assertTrue(run._launch_heartbeat(root, "demo-heartbeat", buf))

            new_run = next(c for c in calls if c[0] == "new-session" and "demo-run" in c)
            new_hb = next(c for c in calls if c[0] == "new-session" and "demo-heartbeat" in c)
            self.assertIn(f"CONCLAVE_UNATTENDED_ROOT={expected}", new_run)
            self.assertIn(f"CONCLAVE_UNATTENDED_ROOT={expected}", new_hb)
            root_set_envs = [c for c in calls if c[0] == "set-environment" and run.ROOT_ENV in c]
            self.assertEqual(root_set_envs, [], "ROOT_ENV should use creation-time -e without redundant set-environment")

    def test_stop_checkout_unmarked_foreign_vs_same_checkout_and_absent_noop(self):
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            root_a = self._seed_checkout(Path(tmp), "checkout-a")
            root_b = self._seed_checkout(Path(tmp), "checkout-b")
            expected_a = str(root_a.resolve())
            sessions = {
                "demo-run": {"id": "$0", "env": {run.ROOT_ENV: expected_a}},
                "demo-heartbeat": {"id": "$1", "env": {run.ROOT_ENV: expected_a}},
            }
            fake, calls = self._fake_tmux(sessions)
            with unittest.mock.patch.object(run, "tmux", side_effect=fake):
                buf_b = io.StringIO()
                rc_b = run.stop(root_b, out=buf_b)
                self.assertEqual(rc_b, 1, buf_b.getvalue())
                self.assertIn("refused", buf_b.getvalue())
                self.assertIn("demo-run", sessions)
                self.assertIn("demo-heartbeat", sessions)
                self.assertEqual([c for c in calls if c[0] == "if-shell"], [])

                # Same checkout A (unmarked) kills both by server-guarded immutable session_id.
                buf_a = io.StringIO()
                rc_a = run.stop(root_a, out=buf_a)
                self.assertEqual(rc_a, 0, buf_a.getvalue())
                self.assertNotIn("demo-run", sessions)
                self.assertNotIn("demo-heartbeat", sessions)
                kills = [c for c in calls if c[0] == "if-shell" and "kill-session" in c[3]]
                self.assertTrue(any("kill-session -t $0" in c[3] for c in kills), kills)
                self.assertTrue(any("kill-session -t $1" in c[3] for c in kills), kills)

                # Confirmed absent is a no-op with zero kill attempts.
                calls.clear()
                buf_noop = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf_noop), 0, buf_noop.getvalue())
                self.assertEqual([c for c in calls if c[0] == "if-shell"], [])

    def test_stop_checkout_untagged_permission_denied_and_legacy_marked_requires_process_tag(self):
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            root_a = self._seed_checkout(Path(tmp), "checkout-a")
            # 1. Untagged session under unmarked stop fails closed.
            for env_map in ({}, {run.ROOT_ENV: None}):
                sessions = {"demo-run": {"id": "$4", "env": dict(env_map)}}
                fake, calls = self._fake_tmux(sessions)
                with unittest.mock.patch.object(run, "tmux", side_effect=fake):
                    buf = io.StringIO()
                    self.assertEqual(run.stop(root_a, out=buf), 1, buf.getvalue())
                    self.assertIn("demo-run", sessions)
                    self.assertEqual([c for c in calls if c[0] == "if-shell"], [])

            marker = {
                "session": "sid-legacy", "agent_session": "sid-legacy",
                "tmux_session": "demo-run", "heartbeat_session": "demo-heartbeat",
                "agent": "claude", "model": "claude-opus-5-5", "writer": "claude",
                "writer_model": "claude-opus-5-5", "pgid": 4242, "started": "2026-12-07T00:00:00Z",
                "resumed": 0, "start_commit": "0" * 40, "run_started": "2026-12-07T00:00:00Z",
                "ship_limit": None, "tmux_socket": run.lib.tmux_socket_path(),
            }
            (root_a / run.MARKER).write_text(json.dumps(marker), encoding="utf-8")
            (root_a / run.GUARD).write_text(json.dumps({"session_id": "sid-legacy"}), encoding="utf-8")

            # 2. Permission-denied connection diagnostic at list-sessions fails closed (never treated as absent).
            sessions_perm = {"__list_error__": "failed to connect to server (Permission denied)"}
            fake_perm, _ = self._fake_tmux(sessions_perm)
            with unittest.mock.patch.object(run, "tmux", side_effect=fake_perm), \
                    unittest.mock.patch.object(run, "_end_guard") as mock_guard, \
                    unittest.mock.patch.object(run, "end_run_processes") as mock_endp:
                buf = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf), 1, buf.getvalue())
                mock_guard.assert_not_called()
                mock_endp.assert_not_called()
                self.assertTrue((root_a / run.MARKER).exists())

            # 3. Matching recycled PID with foreign tag or unreadable /proc/<pid>/environ fails closed.
            sessions_recycled = {"demo-run": {"id": "$6", "env": {}, "pids": [4242]}}
            fake_r, _ = self._fake_tmux(sessions_recycled)
            orig_read_bytes = Path.read_bytes
            for proc_behavior in ("foreign", "error"):
                def read_recycled_proc(p: Path, _mode=proc_behavior):
                    if str(p).replace("\\", "/") == "/proc/4242/environ":
                        if _mode == "error":
                            raise OSError("unreadable")
                        return b"CONCLAVE_UNATTENDED_TAG=other-session\0"
                    return orig_read_bytes(p)

                with unittest.mock.patch.object(run, "tmux", side_effect=fake_r), \
                        unittest.mock.patch.object(run, "_end_guard") as mock_guard, \
                        unittest.mock.patch.object(Path, "read_bytes", autospec=True, side_effect=read_recycled_proc):
                    buf = io.StringIO()
                    self.assertEqual(run.stop(root_a, out=buf), 1, buf.getvalue())
                    mock_guard.assert_not_called()
                    self.assertIn("demo-run", sessions_recycled)

            # 4. Genuine legacy untagged session carrying CONCLAVE_UNATTENDED_TAG=sid-legacy succeeds.
            sessions_leg = {"demo-run": {"id": "$7", "env": {}, "pids": [4242]}}
            fake_leg, calls_leg = self._fake_tmux(sessions_leg)

            def read_leg_proc(p: Path):
                if str(p).replace("\\", "/") == "/proc/4242/environ":
                    return b"CONCLAVE_UNATTENDED_TAG=sid-legacy\0"
                return orig_read_bytes(p)

            with unittest.mock.patch.object(run, "tmux", side_effect=fake_leg), \
                    unittest.mock.patch.object(Path, "read_bytes", autospec=True, side_effect=read_leg_proc), \
                    unittest.mock.patch.object(run, "_end_guard",
                                               return_value=subprocess.CompletedProcess([], 0, stdout="ended", stderr="")), \
                    unittest.mock.patch.object(run, "end_run_processes", return_value=[]), \
                    unittest.mock.patch.object(run, "record_stop"), \
                    unittest.mock.patch.object(run.lib, "clear_claim", return_value="cleared"):
                buf = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf), 0, buf.getvalue())
                self.assertNotIn("demo-run", sessions_leg)
                self.assertTrue(any("kill-session -t $7" in c[3] for c in calls_leg if c[0] == "if-shell"))

    def test_stop_checkout_toctou_server_restart_kill_failures_recovery_writes_and_start_refusal(self):
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            root_a = self._seed_checkout(Path(tmp), "checkout-a")
            root_b = self._seed_checkout(Path(tmp), "checkout-b")
            expected_a, expected_b = str(root_a.resolve()), str(root_b.resolve())

            # 1. Server-restart TOCTOU reusing BOTH socket AND session ID $0 with a new server PID -> replacement survives.
            sessions = {"__server_pid__": "9001", "demo-run": {"id": "$0", "env": {run.ROOT_ENV: expected_a}}}
            base_fake, _ = self._fake_tmux(sessions)

            def server_restart_tmux(*args: str, check: bool = False):
                if args and args[0] == "if-shell" and sessions["__server_pid__"] == "9001":
                    sessions["__server_pid__"] = "9999"
                    sessions["demo-run"] = {"id": "$0", "env": {run.ROOT_ENV: expected_b}}
                return base_fake(*args, check=check)

            with unittest.mock.patch.object(run, "tmux", side_effect=server_restart_tmux):
                buf = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf), 0, buf.getvalue())
                self.assertEqual(sessions["demo-run"]["env"][run.ROOT_ENV], expected_b,
                                 "replacement session $0 on restarted server must survive untouched")

            # 2. Failed run kill and failed heartbeat kill independently return nonzero and name surviving target.
            sessions_k1 = {"demo-run": {"id": "$1", "env": {run.ROOT_ENV: expected_a}, "kill_error": "busy"}}
            fake_k1, _ = self._fake_tmux(sessions_k1)
            with unittest.mock.patch.object(run, "tmux", side_effect=fake_k1):
                buf = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf), 1, buf.getvalue())
                self.assertIn("demo-run", buf.getvalue())
            sessions_k2 = {"demo-heartbeat": {"id": "$2", "env": {run.ROOT_ENV: expected_a}, "kill_error": "busy"}}
            fake_k2, _ = self._fake_tmux(sessions_k2)
            with unittest.mock.patch.object(run, "tmux", side_effect=fake_k2):
                buf = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf), 1, buf.getvalue())
                self.assertIn("demo-heartbeat", buf.getvalue())

            # 3. Disk-full recovery: failing ANY of the 3 set-environment writes keeps MARKER and claim, and STOPPED is last.
            marker = {
                "session": "sid-rec", "agent_session": "sid-rec",
                "tmux_session": "demo-run", "heartbeat_session": "demo-heartbeat",
                "agent": "claude", "model": "claude-opus-5-5", "writer": "claude",
                "writer_model": "claude-opus-5-5", "pgid": 5555, "started": "2026-12-07T00:00:00Z",
                "resumed": 0, "start_commit": "0" * 40, "run_started": "2026-12-07T00:00:00Z",
                "ship_limit": None, "tmux_socket": run.lib.tmux_socket_path(),
            }
            for fail_var in (run.STOPPED_WRITER, run.STOPPED_MODEL, run.STOPPED):
                (root_a / run.MARKER).write_text(json.dumps(marker), encoding="utf-8")
                sessions_wf = {
                    "demo-run": {"id": "$13", "env": {run.ROOT_ENV: expected_a}},
                    "demo-heartbeat": {"id": "$14", "env": {run.ROOT_ENV: expected_a}, "setenv_fail": (fail_var,)},
                }
                fake_wf, _ = self._fake_tmux(sessions_wf)
                with unittest.mock.patch.object(run, "tmux", side_effect=fake_wf), \
                        unittest.mock.patch.object(run, "end_run_processes", return_value=[]), \
                        unittest.mock.patch.object(run, "STOP_RECORD_SECONDS", 0), \
                        unittest.mock.patch.object(run, "record_stop", side_effect=OSError("disk full")), \
                        unittest.mock.patch.object(run.lib, "clear_claim") as mock_clear:
                    buf = io.StringIO()
                    self.assertEqual(run.stop(root_a, out=buf), 1, f"expected 1 when {fail_var} fails: {buf.getvalue()}")
                    self.assertTrue((root_a / run.MARKER).exists(), f"MARKER must survive {fail_var} failure")
                    mock_clear.assert_not_called()

            # Happy disk-full recovery publishes metadata before STOPPED across the full sequence (never premature STOPPED).
            (root_a / run.MARKER).write_text(json.dumps(marker), encoding="utf-8")
            sessions_ok = {
                "demo-run": {"id": "$15", "env": {run.ROOT_ENV: expected_a}},
                "demo-heartbeat": {"id": "$16", "env": {run.ROOT_ENV: expected_a}},
            }
            fake_ok, _ = self._fake_tmux(sessions_ok)
            with unittest.mock.patch.object(run, "tmux", side_effect=fake_ok), \
                    unittest.mock.patch.object(run, "end_run_processes", return_value=[]), \
                    unittest.mock.patch.object(run, "STOP_RECORD_SECONDS", 0), \
                    unittest.mock.patch.object(run, "record_stop", side_effect=OSError("disk full")), \
                    unittest.mock.patch.object(run.lib, "clear_claim", return_value="cleared"):
                buf = io.StringIO()
                self.assertEqual(run.stop(root_a, out=buf), 0, buf.getvalue())
                order = sessions_ok["demo-heartbeat"]["setenv_order"]
                self.assertEqual(order, [run.STOPPED_WRITER, run.STOPPED_MODEL, run.STOPPED,
                                         run.STOPPED_WRITER, run.STOPPED_MODEL, run.STOPPED])

            # 4. Missing tmux executable (returncode=-1 with No such file or directory) fails closed on list and kill.
            missing_proc = subprocess.CompletedProcess(["tmux"], -1, stdout="", stderr="[Errno 2] No such file or directory: 'tmux'")
            with unittest.mock.patch.object(run, "tmux", return_value=missing_proc):
                self.assertEqual(run._tmux_session_id("demo-run")[0], "error")
                self.assertFalse(run._tmux_guarded_kill(("9001", "$0"), "demo-run", io.StringIO()))

            # 5. Supervised start from checkout B refuses when checkout A still owns demo-heartbeat.
            sessions_st = {"demo-heartbeat": {"id": "$30", "env": {run.ROOT_ENV: expected_a}}}
            fake_st, _ = self._fake_tmux(sessions_st)
            with unittest.mock.patch.object(run, "tmux", side_effect=fake_st), \
                    unittest.mock.patch.object(run, "_alive", return_value=False), \
                    unittest.mock.patch.object(run, "run_preflight", return_value=0), \
                    unittest.mock.patch.object(run.lib, "head_commit", return_value="0" * 40), \
                    unittest.mock.patch.object(run, "_launch") as mock_launch:
                with self.assertRaises(run.RunError) as ctx:
                    run.start(root_b, supervise=True, out=io.StringIO())
                self.assertIn("cannot start supervised run", str(ctx.exception))
                mock_launch.assert_not_called()

            # 6. Supervised start: heartbeat creation RunError triggers rollback, keeping MARKER when survivors remain.
            sessions_hb_fail = {}
            base_hb_fail, _ = self._fake_tmux(sessions_hb_fail)

            def fake_launch_ref(_root, _rs, _argv, _sess, writer_model=None):
                sessions_hb_fail["demo-run"] = {"id": "$40", "env": {run.ROOT_ENV: expected_b}}
                run._LAST_LAUNCHED_REF[_sess] = ("9001", "$40")
                return 7777

            def hb_new_fail(*args: str, check: bool = False):
                if args and args[0] == "new-session" and "demo-heartbeat" in args:
                    raise run.RunError("duplicate session: demo-heartbeat")
                return base_hb_fail(*args, check=check)

            with unittest.mock.patch.object(run, "tmux", side_effect=hb_new_fail), \
                    unittest.mock.patch.object(run, "_alive", return_value=False), \
                    unittest.mock.patch.object(run, "run_preflight", return_value=0), \
                    unittest.mock.patch.object(run.lib, "head_commit", return_value="0" * 40), \
                    unittest.mock.patch.object(run, "_launch", side_effect=fake_launch_ref), \
                    unittest.mock.patch.object(run, "end_run_processes", return_value=[7777]):
                with self.assertRaises(run.RunError) as ctx:
                    run.start(root_b, supervise=True, out=io.StringIO())
                self.assertIn("survivors", str(ctx.exception))
                self.assertTrue((root_b / run.MARKER).exists(), "MARKER must be kept when rollback leaves survivors")
                self.assertNotIn("demo-run", sessions_hb_fail)

            # 7. _launch startup failure uses captured (server_pid, sid) so a replacement server's session survives.
            sessions_boot = {"__server_pid__": "9001"}
            base_boot, boot_calls = self._fake_tmux(sessions_boot)

            def boot_fail_tmux(*args: str, check: bool = False):
                if args and args[0] == "new-session":
                    sessions_boot["demo-run"] = {"id": "$0", "env": {run.ROOT_ENV: expected_a}}
                    return subprocess.CompletedProcess(args, 0, stdout="9001\t$0\n", stderr="")
                if args and args[0] == "set-option":
                    sessions_boot["__server_pid__"] = "9999"
                    sessions_boot["demo-run"] = {"id": "$0", "env": {run.ROOT_ENV: expected_b}}
                    raise run.RunError("simulated startup failure")
                return base_boot(*args, check=check)

            with unittest.mock.patch.object(run, "tmux", side_effect=boot_fail_tmux), \
                    unittest.mock.patch.object(run, "end_run_processes", return_value=[]):
                with self.assertRaises(run.RunError):
                    run._launch(root_a, "demo-run", ["echo", "ok"], "sid-boot")
                self.assertEqual(sessions_boot["demo-run"]["env"][run.ROOT_ENV], expected_b,
                                 "startup rollback must not kill replacement server's session $0")

    def test_a_session_whose_server_exits_under_the_question_is_absent(self):
        run = load_run_module()
        replies = [subprocess.CompletedProcess(["tmux"], 1, "", said)
                   for said in ("server exited unexpectedly\n", "no server running on /tmp/tmux-1000/default\n")]
        with unittest.mock.patch.object(run.lib.time, "sleep"), \
                unittest.mock.patch.object(run.lib.subprocess, "run", side_effect=replies):
            self.assertEqual(run._inspect_session("demo-run"), ("absent", None, None))

    @unittest.skipUnless(shutil.which("tmux") is not None and sys.platform != "win32", "live tmux test requires POSIX tmux")
    def test_a_session_that_ends_while_it_is_inspected_is_absent(self):
        """Red on GitHub 2026-12-24 (run 51614101031): the heartbeat ended between the two questions, and stop refused."""
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.dict(os.environ, {"TMUX_TMPDIR": tmp}):
            real = run.tmux
            try:
                for name in ("demo-first", "demo-other"):
                    self.assertEqual(real("new-session", "-d", "-s", name, "sleep 60").returncode, 0)

                def ends_between(*args, **more):
                    if args[0] == "show-environment":
                        self.assertEqual(real("kill-session", "-t", "=demo-first").returncode, 0)
                    return real(*args, **more)

                with unittest.mock.patch.object(run, "tmux", ends_between):
                    self.assertEqual(run._inspect_session("demo-first"), ("absent", None, None))
            finally:
                real("kill-server")

    @unittest.skipUnless(shutil.which("tmux") is not None and sys.platform != "win32", "live tmux test requires POSIX tmux")
    def test_stop_checkout_live_tmux_production_launch_and_trailing_space_and_refusal(self):
        run = load_run_module()
        with tempfile.TemporaryDirectory() as tmp:
            tmux_dir = Path(tmp) / "tmux"
            tmux_dir.mkdir()
            root_a = self._seed_checkout(Path(tmp), "checkout-a ")
            root_b = self._seed_checkout(Path(tmp), "checkout-b")
            link_a = Path(tmp) / "link-a"
            link_a.symlink_to(root_a)
            expected_a = str(root_a.resolve())
            with unittest.mock.patch.dict(os.environ, {"TMUX_TMPDIR": str(tmux_dir)}):
                try:
                    run._launch(root_a, "demo-run", [sys.executable, "-c", "import time; time.sleep(60)"], "sid-live")
                    hb_buf = io.StringIO()
                    self.assertTrue(run._launch_heartbeat(root_a, "demo-heartbeat", hb_buf))
                    st_r, ref_r, rec_r = run._inspect_session("demo-run")
                    st_h, ref_h, rec_h = run._inspect_session("demo-heartbeat")
                    self.assertEqual((st_r, rec_r), ("present", expected_a))
                    self.assertEqual((st_h, rec_h), ("present", expected_a))
                    self.assertTrue(ref_r and ref_r[0].isdigit() and ref_r[1].startswith("$"))
                    self.assertTrue(ref_h and ref_h[0].isdigit() and ref_h[1].startswith("$"))

                    buf_b = io.StringIO()
                    self.assertEqual(run.stop(root_b, out=buf_b), 1, buf_b.getvalue())
                    self.assertEqual(run._inspect_session("demo-run")[0], "present")
                    self.assertEqual(run._inspect_session("demo-heartbeat")[0], "present")

                    buf_a = io.StringIO()
                    self.assertEqual(run.stop(link_a, out=buf_a), 0, buf_a.getvalue())
                    self.assertEqual(run._inspect_session("demo-run")[0], "absent")
                    self.assertEqual(run._inspect_session("demo-heartbeat")[0], "absent")
                finally:
                    run.tmux("kill-server")


class PgidCleanupTests(unittest.TestCase):
    """Fail-closed /proc ownership verification for _pgid_for_cleanup and end_run_processes (D06 T04 §13)."""

    def setUp(self):
        self.run = load_run_module()
        self.marker = {"session": "run-s13", "pgid": 4321, "started": "2026-12-07T06:00:00Z"}
        self.boot_before = self.run._epoch("2026-12-07T05:00:00Z")

    def test_unreadable_leader_recycled_pgid_returns_none_and_sends_no_signal(self):
        # /proc/4321/environ raises PermissionError; /proc has only wrong-group and untagged processes.
        tag_bytes = f"{self.run.TAG}={self.marker['session']}\0".encode()

        def fake_read(path_self):
            text = str(path_self).replace("\\", "/")
            if text == "/proc/4321/environ":
                raise PermissionError("non-dumpable recycled leader")
            if text == "/proc/5000/environ":
                return tag_bytes  # tagged process in a DIFFERENT pgid
            if text == "/proc/5001/environ":
                return b"HOME=/tmp\0"  # untagged process in same pgid
            raise FileNotFoundError(text)

        def fake_pgid(pid):
            return {5000: 9999, 5001: 4321}.get(pid)

        killed = []
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                unittest.mock.patch.object(self.run.os, "listdir", return_value=["4321", "5000", "5001"]), \
                unittest.mock.patch.object(self.run, "_pid_pgid", side_effect=fake_pgid), \
                unittest.mock.patch.object(self.run, "_same_uid", return_value=True), \
                unittest.mock.patch.object(Path, "read_bytes", fake_read), \
                unittest.mock.patch.object(self.run, "_tagged_status", return_value=([], None)), \
                unittest.mock.patch.object(self.run, "_group_alive", return_value=True), \
                unittest.mock.patch.object(self.run.os, "killpg", side_effect=lambda p, s: killed.append((p, s)), create=True):
            self.assertIsNone(self.run._pgid_for_cleanup(self.marker))
            self.assertEqual(self.run.end_run_processes(self.marker["session"], None, grace=0, marker=self.marker), [])
        self.assertEqual(killed, [])

    def test_exited_leader_with_live_same_uid_tagged_child_returns_pgid(self):
        # Leader 4321 exited (FileNotFoundError); /proc has a disappearing entry, wrong-pgid decoy,
        # wrong-UID decoy, and a valid same-UID tagged child 5004 in pgid 4321.
        tag_bytes = f"{self.run.TAG}={self.marker['session']}\0".encode()

        def fake_read(path_self):
            text = str(path_self).replace("\\", "/")
            if text in ("/proc/4321/environ", "/proc/5001/environ"):
                raise FileNotFoundError(text)
            if text in ("/proc/5002/environ", "/proc/5003/environ", "/proc/5004/environ"):
                return tag_bytes
            raise FileNotFoundError(text)

        def fake_pgid(pid):
            return {5001: None, 5002: 8888, 5003: 4321, 5004: 4321}.get(pid)

        def fake_same_uid(pid_str):
            return pid_str != "5003"

        killed = []
        alive_calls = [0]

        def fake_group_alive(_pgid):
            alive_calls[0] += 1
            return alive_calls[0] <= 2

        # Sole wrong-UID tagged member in pgid 4321 (leader exited) must fail closed.
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                unittest.mock.patch.object(self.run.os, "listdir", return_value=["5003"]), \
                unittest.mock.patch.object(self.run, "_pid_pgid", side_effect=fake_pgid), \
                unittest.mock.patch.object(self.run, "_same_uid", side_effect=fake_same_uid), \
                unittest.mock.patch.object(Path, "read_bytes", fake_read):
            self.assertIsNone(self.run._pgid_for_cleanup(self.marker))

        sigkill = getattr(self.run.signal, "SIGKILL", 9)
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                unittest.mock.patch.object(self.run.os, "listdir", return_value=["5001", "5002", "5003", "5004"]), \
                unittest.mock.patch.object(self.run, "_pid_pgid", side_effect=fake_pgid), \
                unittest.mock.patch.object(self.run, "_same_uid", side_effect=fake_same_uid), \
                unittest.mock.patch.object(Path, "read_bytes", fake_read), \
                unittest.mock.patch.object(self.run, "_tagged_status", return_value=([], None)), \
                unittest.mock.patch.object(self.run, "_group_alive", side_effect=fake_group_alive), \
                unittest.mock.patch.object(self.run.signal, "SIGKILL", sigkill, create=True), \
                unittest.mock.patch.object(self.run.os, "killpg", side_effect=lambda p, s: killed.append((p, s)), create=True):
            self.assertEqual(self.run._pgid_for_cleanup(self.marker), 4321)
            left = self.run.end_run_processes(self.marker["session"], 4321, grace=0, marker=self.marker)
            self.assertEqual(left, [])
        self.assertEqual(killed, [(4321, sigkill)])

    def test_pgid_same_uid_enforced_on_leader_and_tagged_pid_paths(self):
        tag_bytes = f"{self.run.TAG}={self.marker['session']}\0".encode()
        killed_pg, killed_pid = [], []
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                unittest.mock.patch.object(self.run, "_same_uid", return_value=False), \
                unittest.mock.patch.object(self.run.os, "listdir", return_value=["4321", "6000"]), \
                unittest.mock.patch.object(Path, "read_bytes", return_value=tag_bytes), \
                unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=tag_bytes)), \
                unittest.mock.patch.object(self.run, "_group_alive", return_value=True), \
                unittest.mock.patch.object(self.run.os, "killpg", side_effect=lambda p, s: killed_pg.append((p, s)), create=True), \
                unittest.mock.patch.object(self.run.os, "kill", side_effect=lambda p, s: killed_pid.append((p, s))):
            self.assertIsNone(self.run._pgid_for_cleanup(self.marker))
            self.assertEqual(self.run.tagged(self.marker["session"]), [])
            self.assertEqual(self.run.end_run_processes(self.marker["session"], None, grace=0, marker=self.marker), [])
        self.assertEqual(killed_pg, [])
        self.assertEqual(killed_pid, [])

    def test_pgid_unreadable_proc_retains_marker_and_sends_no_signal_in_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "build").mkdir(parents=True)
            marker = {
                "session": "run-s13", "agent_session": "run-s13", "tmux_session": "demo-run",
                "heartbeat_session": "demo-heartbeat", "tmux_socket": "/tmp/sock",
                "agent": "claude", "model": "claude-opus-5-5", "writer": "claude",
                "writer_model": "claude-opus-5-5", "pgid": 4321, "started": "2026-12-07T06:00:00Z",
                "resumed": 0, "start_commit": "0" * 40, "run_started": "2026-12-07T06:00:00Z",
                "ship_limit": None,
            }
            marker_path = root / self.run.MARKER
            marker_path.write_text(json.dumps(marker), encoding="utf-8")
            (root / "build" / "claude-campaign-ended.json").write_text(
                json.dumps({"reason": "finished", "session_id": "run-s13"}), encoding="utf-8")
            killed_pg, killed_pid = [], []
            with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                    unittest.mock.patch.object(self.run.lib, "load_profile",
                                               return_value={"agent": "claude", "model": "claude-opus-5-5", "name": "demo"}), \
                    unittest.mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")), \
                    unittest.mock.patch.object(self.run.os, "listdir", side_effect=PermissionError("/proc blocked")), \
                    unittest.mock.patch.object(self.run, "_alive", return_value=False), \
                    unittest.mock.patch.object(self.run, "_read_finished", return_value=(True, {"reason": "finished"}, None, None)), \
                    unittest.mock.patch.object(self.run.lib, "tmux_socket_path", return_value="/tmp/sock"), \
                    unittest.mock.patch.object(self.run.lib, "clear_claim") as mock_clear, \
                    unittest.mock.patch.object(self.run.os, "killpg", side_effect=lambda p, s: killed_pg.append((p, s)), create=True), \
                    unittest.mock.patch.object(self.run.os, "kill", side_effect=lambda p, s: killed_pid.append((p, s))):
                with self.assertRaisesRegex(self.run.RunError, "cannot be verified"):
                    self.run.start(root, out=io.StringIO())
            self.assertTrue(marker_path.is_file(), "marker must be retained when /proc cannot be listed")
            mock_clear.assert_not_called()
            self.assertEqual(killed_pg, [])
            self.assertEqual(killed_pid, [])

    def test_pgid_ownership_lost_during_grace_period_withholds_sigkill(self):
        # First ownership check (before grace) returns (4321, None); second check (right before SIGKILL) returns (None, None).
        checks = iter([(4321, None), (None, None)])
        killed = []
        with unittest.mock.patch.object(self.run, "_pgid_cleanup_status", side_effect=lambda _m: next(checks)), \
                unittest.mock.patch.object(self.run, "_tagged_status", return_value=([], None)), \
                unittest.mock.patch.object(self.run, "_group_alive", return_value=True), \
                unittest.mock.patch.object(self.run.os, "killpg", side_effect=lambda p, s: killed.append((p, s)), create=True):
            self.assertEqual(self.run.end_run_processes(self.marker["session"], 4321, grace=0, marker=self.marker), [])
        self.assertEqual(killed, [])

    def test_pgid_recycled_tagged_pid_and_unreadable_proc_with_untagged_leader(self):
        # 1. Tagged PID recycled between collection and SIGKILL: _pid_owned returns False, so os.kill is not called.
        killed_pid = []
        sigkill = getattr(self.run.signal, "SIGKILL", 9)
        tagged_calls = iter([([6100], None), ([6100], None), ([6100], None), ([], None), ([], None)])
        with unittest.mock.patch.object(self.run, "_pgid_cleanup_status", return_value=(None, None)), \
                unittest.mock.patch.object(self.run, "_tagged_status", side_effect=lambda _s: next(tagged_calls, ([], None))), \
                unittest.mock.patch.object(self.run, "_pid_owned", return_value=False), \
                unittest.mock.patch.object(self.run.signal, "SIGKILL", sigkill, create=True), \
                unittest.mock.patch.object(self.run.os, "kill", side_effect=lambda p, s: killed_pid.append((p, s))):
            self.assertEqual(self.run.end_run_processes(self.marker["session"], None, grace=0, marker=self.marker), [])
        self.assertEqual(killed_pid, [])

        # 2. Readable untagged leader + PermissionError on os.listdir("/proc"): raises RunError instead of returning [].
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                unittest.mock.patch.object(Path, "read_bytes", return_value=b"HOME=/root\0"), \
                unittest.mock.patch.object(self.run.os, "listdir", side_effect=PermissionError("/proc blocked")):
            with self.assertRaisesRegex(self.run.RunError, "cannot be verified"):
                self.run.end_run_processes(self.marker["session"], None, grace=0, marker=self.marker)

    def test_invalid_and_self_pgid_markers_refused_with_no_signal(self):
        self_pgrp = os.getpgrp() if hasattr(os, "getpgrp") else 7777
        cases = [
            {"session": "run-s13", "started": "2026-12-07T06:00:00Z"},
            {"session": "run-s13", "pgid": True, "started": "2026-12-07T06:00:00Z"},
            {"session": "run-s13", "pgid": False, "started": "2026-12-07T06:00:00Z"},
            {"session": "run-s13", "pgid": 0, "started": "2026-12-07T06:00:00Z"},
            {"session": "run-s13", "pgid": -5, "started": "2026-12-07T06:00:00Z"},
            {"session": "run-s13", "pgid": self_pgrp, "started": "2026-12-07T06:00:00Z"},
            {"session": "", "pgid": 4321, "started": "2026-12-07T06:00:00Z"},
            {"pgid": 4321, "started": "2026-12-07T06:00:00Z"},
        ]
        killed = []
        with unittest.mock.patch.object(self.run, "_boot_time", return_value=self.boot_before), \
                unittest.mock.patch.object(self.run.os, "getpgrp", return_value=self_pgrp, create=True), \
                unittest.mock.patch.object(self.run, "_tagged_status", return_value=([], None)), \
                unittest.mock.patch.object(self.run, "_group_alive", return_value=True), \
                unittest.mock.patch.object(self.run.os, "killpg", side_effect=lambda p, s: killed.append((p, s)), create=True):
            for bad_marker in cases:
                with self.subTest(marker=bad_marker):
                    self.assertIsNone(self.run._pgid_for_cleanup(bad_marker))
                    self.assertEqual(self.run.end_run_processes(bad_marker.get("session", ""), None, grace=0, marker=bad_marker), [])
        self.assertEqual(killed, [])

    @unittest.skipUnless(os.name == "posix" and Path("/proc").is_dir(), "live /proc process-group test on Linux/WSL")
    def test_pgid_live_posix_exited_leader_with_tagged_child_cleans_up(self):
        # Spawn a new process group whose leader spawns a tagged child holding an exit-on-EOF pipe,
        # opens os.pidfd_open(c.pid) while c is its unwaited child (zero PID-recycle window), transfers
        # that pidfd over SCM_RIGHTS to this test, and exits.
        import array
        import select
        import socket
        session = f"live-s13-{os.getpid()}"
        started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        env = dict(os.environ, **{self.run.TAG: session})
        parent_sock, child_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        pipe_r, pipe_w = os.pipe()
        os.set_inheritable(child_sock.fileno(), True)
        os.set_inheritable(pipe_r, True)
        code = (
            "import array, os, select, socket, subprocess, sys; "
            "sock_fd, rfd = int(sys.argv[1]), int(sys.argv[2]); "
            "c = subprocess.Popen([sys.executable, '-c', "
            "'import select, sys; select.select([int(sys.argv[1])], [], [], 60)', str(rfd)], "
            "pass_fds=(rfd,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL); "
            "os.close(rfd); "
            "pfd = os.pidfd_open(c.pid); "
            "s = socket.socket(fileno=sock_fd); "
            "s.sendmsg([f'{os.getpgrp()} {c.pid}'.encode()], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [pfd]))]); "
            "os.close(pfd); s.close()"
        )
        leader = subprocess.Popen(
            [sys.executable, "-c", code, str(child_sock.fileno()), str(pipe_r)],
            pass_fds=(child_sock.fileno(), pipe_r),
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            start_new_session=True, env=env,
            creationflags=windowless(),
        )
        child_sock.close()
        os.close(pipe_r)
        child_fd = None
        try:
            parent_sock.settimeout(15.0)
            fds = array.array("i")
            msg, ancdata, _flags, _addr = parent_sock.recvmsg(256, socket.CMSG_SPACE(fds.itemsize))
            for cmsg_level, cmsg_type, cmsg_data in ancdata:
                if cmsg_level == socket.SOL_SOCKET and cmsg_type == socket.SCM_RIGHTS:
                    fds.frombytes(cmsg_data[:len(cmsg_data) - (len(cmsg_data) % fds.itemsize)])
            self.assertEqual(len(fds), 1, "leader did not transfer child pidfd")
            child_fd = fds[0]
            _, err = leader.communicate(timeout=15)
            self.assertEqual(leader.returncode, 0, err)
            pgid_s, _child_s = msg.decode().strip().split()
            pgid = int(pgid_s)
            self.assertEqual(select.select([child_fd], [], [], 0)[0], [], "child must be alive before cleanup")
            self.assertFalse(Path(f"/proc/{pgid}").exists(), "leader should have exited")
            marker = {"session": session, "pgid": pgid, "started": started}
            self.assertEqual(self.run._pgid_for_cleanup(marker), pgid)
            left = self.run.end_run_processes(session, None, grace=0.2, marker=marker)
            self.assertEqual(left, [])
            # Independently confirm the kernel observed this exact child terminate before teardown runs.
            self.assertEqual(select.select([child_fd], [], [], 2.0)[0], [child_fd],
                             "child process did not terminate during end_run_processes")
        finally:
            parent_sock.close()
            os.close(pipe_w)  # EOF immediately wakes and exits the child even if setup was interrupted before recvmsg
            if child_fd is not None:
                try:
                    if not select.select([child_fd], [], [], 0)[0]:
                        signal.pidfd_send_signal(child_fd, signal.SIGKILL)
                except OSError:
                    pass
                finally:
                    os.close(child_fd)
            if leader.poll() is None:
                leader.kill()
            try:
                leader.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass


if __name__ == "__main__":
    unittest.main()
