"""The Codex runner's session control in `scripts/codex-runner.sh`, against a fake tmux: exact targets, and a stop or
status that tells a dead session from a tmux it could not ask."""

import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "codex-runner.sh"

# Answers has-session and kill-session the way tmux does for the state in FAKE_TMUX, and logs every call.
FAKE_TMUX = textwrap.dedent('''\
    #!/bin/sh
    echo "$*" >> "$FAKE_TMUX_LOG"
    case "$FAKE_TMUX:$3" in
      alive:has-session|alive:kill-session|killfail:has-session|foreign:has-session) exit 0 ;;
      alive:display-message|killfail:display-message|foreign:display-message) echo '$7'; exit 0 ;;
      alive:show-environment|killfail:show-environment)
        if [ "$6" = CODEX_RUNNER_ON_CALL ]; then echo "CODEX_RUNNER_ON_CALL=$FAKE_ON_CALL"; exit 0; fi
        echo "CODEX_RUNNER_ROOT=$CODEX_RUNNER_ROOT"; exit 0 ;;
      foreign:show-environment) echo "-CODEX_RUNNER_ROOT"; exit 1 ;;
      dead:has-session) echo "can't find session: x" >&2; exit 1 ;;
      noserver:has-session) echo "no server running on /tmp/tmux-1000/default" >&2; exit 1 ;;
      refused:has-session) echo "error connecting to /tmp/tmux-1000/default (Permission denied)" >&2; exit 1 ;;
      *) exit 1 ;;
    esac
''')


class SessionControl(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.root = self.dir.resolve()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, check=True)
        (self.root / "scripts").mkdir()
        self.script = self.root / "scripts" / SCRIPT.name
        self.script.write_bytes(SCRIPT.read_bytes())
        (self.dir / "bin").mkdir()
        fake = self.dir / "bin" / "tmux"
        fake.write_text(FAKE_TMUX)
        fake.chmod(0o755)
        self.log = self.dir / "calls"

    def run_runner(self, state, *args, path=None):
        env = dict(os.environ, FAKE_TMUX=state, FAKE_TMUX_LOG=str(self.log),
                   PATH=path if path is not None else f"{self.dir / 'bin'}:{os.environ['PATH']}",
                   CODEX_RUNNER_SESSION="impossible-heliograph-codex", CODEX_RUNNER_ROOT=str(self.root))
        proc = subprocess.Popen(["bash", str(self.script), *args], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)  # the whole tree, never only bash
            proc.communicate()
            raise
        return proc.returncode, out, err

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_stop_kills_the_exact_session_only(self):
        code, out, _ = self.run_runner("alive", "stop")
        self.assertEqual(code, 0)
        self.assertIn("the Codex runner stopped", out)
        self.assertEqual([c.split(" ", 2)[2] for c in self.calls()],
                         ["has-session -t =impossible-heliograph-codex",
                          "display-message -p -t =impossible-heliograph-codex: #{session_id}",
                          "show-environment -t $7 CODEX_RUNNER_ROOT", "kill-session -t $7"])

    def test_a_session_of_the_same_name_that_is_not_the_runners_is_left_alone(self):
        for action in ("stop", "status", "start", "attach"):
            with self.subTest(action=action):
                code, out, err = self.run_runner("foreign", action)
                self.assertEqual(code, 1, (out, err))
                self.assertNotIn("kill-session", self.log.read_text())
        code, out, err = self.run_runner("foreign", "stop")
        self.assertIn("is not this runner's", err)

    def test_the_on_call_service_stops_only_a_session_it_started(self):
        with unittest.mock.patch.dict(os.environ, CODEX_RUNNER_ON_CALL="1", FAKE_ON_CALL=""):
            self.assertEqual(self.run_runner("alive", "stop")[0], 1)
            self.assertEqual(self.run_runner("alive", "start")[0], 1)         # never adopts a live session
            self.assertNotIn("on call", self.run_runner("alive", "status")[1])
            self.assertNotIn("kill-session", self.log.read_text())
        with unittest.mock.patch.dict(os.environ, CODEX_RUNNER_ON_CALL="1", FAKE_ON_CALL="1"):
            self.assertIn("started: on call", self.run_runner("alive", "status")[1])
            self.assertEqual(self.run_runner("alive", "stop")[0], 0)
            self.assertIn("kill-session", self.log.read_text())

    def test_stop_of_a_dead_session_says_so(self):
        for state in ("dead", "noserver"):
            with self.subTest(state=state):
                code, out, _ = self.run_runner(state, "stop")
                self.assertEqual((code, out.strip()), (0, "the Codex runner is not running (impossible-heliograph-codex)"))

    def test_stop_fails_when_tmux_cannot_be_asked_or_refuses_the_kill(self):
        for state in ("refused", "killfail"):
            with self.subTest(state=state):
                code, out, err = self.run_runner(state, "stop")
                self.assertEqual(code, 1)
                self.assertNotIn("stopped", out)
                self.assertNotIn("not running", out)
                self.assertTrue(err.strip())

    def test_stop_and_status_fail_without_tmux(self):
        # A tmux that is not there: the shell answers 127 and the runner must not read that as a dead session.
        (self.dir / "bin" / "tmux").write_text("#!/bin/sh\necho 'tmux: command not found' >&2\nexit 127\n")
        for action in ("stop", "status"):
            with self.subTest(action=action):
                code, out, err = self.run_runner("alive", action)
                self.assertEqual(code, 1, (out, err))
                self.assertIn("could not ask tmux", err)

    def test_status_reports_alive_and_dead(self):
        for state, line in (("alive", "session: alive (impossible-heliograph-codex)"),
                            ("dead", "session: dead (impossible-heliograph-codex)")):
            with self.subTest(state=state):
                code, out, err = self.run_runner(state, "status")
                self.assertEqual(code, 0, err)
                self.assertIn(line, out)
        code, out, _ = self.run_runner("refused", "status")
        self.assertEqual(code, 1)
        self.assertNotIn("session:", out)


class MainCheckout(unittest.TestCase):
    """Start runs on main, preserves unfinished work and excludes concurrent writers."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name).resolve()
        (self.dir / "bin").mkdir()
        fake = self.dir / "bin" / "tmux"
        fake.write_text(r"""#!/bin/sh
echo "$*" >> "$FAKE_TMUX_LOG"
case "$3" in
  has-session)
    if [ "$FAKE_TMUX" = campaign ] && [ "$5" = "=sdk-run" ]; then exit 0; fi
    echo "can't find session" >&2; exit 1 ;;
  list-panes)
    case "$FAKE_TMUX" in
      independent|second)
        printf 'runner-test\tcodex\t%s\t9999999\t%s\t%%42\n' "$FAKE_ROOT" "$FAKE_ROOT"
        if [ "$FAKE_TMUX" = second ]; then
          printf 'sdk-second\tcodex\t%s/docs\t9999998\t\t%%43\n' "$FAKE_ROOT"
        fi ;;
      self|peer)
        printf 'runner-test\tcodex\t%s\t%s\t%s\t%%42\n' "$FAKE_ROOT" "$FAKE_PARENT" "$FAKE_ROOT"
        if [ "$FAKE_TMUX" = peer ]; then
          printf 'runner-test\tclaude\t%s\t%s\t%s\t%%43\n' "$FAKE_ROOT" "$$" "$FAKE_ROOT"
        fi ;;
      writer) printf 'sdk-claude\tclaude\t%s/docs\t1\t\t%%44\n' "$FAKE_ROOT" ;;
      runner) printf 'runner-second\tcodex\t%s\t1\t\t%%44\n' "$FAKE_ROOT" ;;
      other) printf 'sibling\tclaude\t%s-other\t1\t\t%%44\nshell\tbash\t%s\t2\t\t%%45\n' "$FAKE_ROOT" "$FAKE_ROOT" ;;
      broken) echo "Permission denied" >&2; exit 1 ;;
    esac ;;
  new-session) if [ "$FAKE_TMUX" != noid ]; then echo '$42'; fi ;;
  attach) [ "$5" = '$42' ] ;;
esac
""")
        fake.chmod(0o755)
        self.log = self.dir / "calls"
        git = lambda *a, cwd=self.dir: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        self.git = git
        git("init", "-q", "-b", "main", "--bare", "origin.git")
        git("clone", "-q", "origin.git", "SDK")
        self.repo = self.dir / "SDK"
        (self.repo / "scripts").mkdir()
        (self.repo / "docs").mkdir()
        (self.repo / "scripts/codex-runner.sh").write_text(SCRIPT.read_text())
        (self.repo / "docs/codex-runner-prompt.md").write_text("brief\n")
        (self.repo / "scripts/lib").mkdir()
        (self.repo / "scripts/lib/unattended.py").write_bytes((SCRIPT.parent / "lib/unattended.py").read_bytes())
        (self.repo / ".gitignore").write_text("build/\n__pycache__/\n")
        git("add", "-A", cwd=self.repo)
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init", cwd=self.repo)
        git("push", "-q", "origin", "HEAD:main", cwd=self.repo)

    def start(self, state="dead", cwd=None, action="start"):
        env = dict(os.environ, PATH=f"{self.dir / 'bin'}:{os.environ['PATH']}", FAKE_TMUX_LOG=str(self.log),
                   CODEX_RUNNER_SESSION="runner-test", TMUX_PANE="%42", CODEX_RUNNER_WORKTREE=str(self.dir / "stale"),
                   FAKE_TMUX=state, FAKE_ROOT=str(self.repo), CODEX_RUNNER_ON_CALL="")
        env.update(getattr(self, "extra", {}))
        command = ["bash", "scripts/codex-runner.sh", action]
        if state in ("self", "peer", "outside"):
            parent = self.dir / "bin/codex"
            parent.symlink_to("/bin/bash")
            command = [parent, "-c", 'export FAKE_PARENT=$$; "$@"; exit $?', "codex", *command]
        proc = subprocess.Popen(command, cwd=cwd or self.repo, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                start_new_session=True)
        try:
            out, err = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
        return proc.returncode, out + err

    def calls(self):
        return self.log.read_text() if self.log.exists() else ""

    def advance_origin(self):
        peer = self.dir / "peer"
        self.git("clone", "-q", "-b", "main", "origin.git", peer)
        (peer / "remote").write_text("new")
        self.git("add", "remote", cwd=peer)
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "advance", cwd=peer)
        self.git("push", "-q", "origin", "main", cwd=peer)

    def test_shortcut_starts_in_main_without_creating_a_checkout(self):
        from unittest.mock import patch
        fake = self.dir / "bin"
        tools = {
            "powershell.exe": r"""case "$*" in
              *wt.exe*) echo wt.exe ;;
              *Desktop*) echo Desktop ;;
              *LocalApplicationData*) echo AppData ;;
              *CreateShortcut*) printf '%s' "$SC_ARGS" > "$FAKE_TMUX_LOG" ;;
              *) exit 1 ;;
            esac""",
            "wslpath": 'echo "$FAKE_ROOT/build/icon"',
            "python3": 'for out in "$@"; do :; done; echo icon > "$out"',
        }
        for name, body in tools.items():
            path = fake / name
            path.write_text("#!/bin/sh\n" + body + "\n")
            path.chmod(0o755)
        with patch.dict(os.environ, WSL_DISTRO_NAME="Ubuntu"):
            code, output = self.start(action="install")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.calls(), f'--title "Impossible Heliograph Codex runner" wsl.exe -d Ubuntu --cd "{self.repo}" '
                         '-- env "CODEX_RUNNER_SESSION=runner-test" bash -l scripts/codex-runner.sh start')
        self.assertEqual(self.git("worktree", "list", cwd=self.repo).stdout.count(b"\n"), 1)

    def test_start_fast_forwards_main_and_attaches_to_exact_new_session(self):
        self.advance_origin()
        code, output = self.start()
        self.assertEqual(code, 0, output)
        self.assertTrue((self.repo / "remote").exists())
        self.assertEqual(self.git("branch", "--show-current", cwd=self.repo).stdout, b"main\n")
        self.assertIn(f"-c {self.repo} ", self.calls())
        self.assertIn(f"-e CODEX_RUNNER_ROOT={self.repo}", self.calls())
        # The runner's commands run in its own session, not a shared app-server's environment (2026-12-13).
        self.assertIn("exec codex --no-daemon ", self.calls())
        self.assertIn("-e CODEX_RUNNER_SESSION=runner-test", self.calls())
        self.assertIn("-e HELIO_AS=impossible/heliograph", self.calls())
        self.assertNotIn(str(self.dir / "stale"), self.calls())
        self.assertIn("attach -t $42", self.calls())
        self.assertEqual(self.git("worktree", "list", cwd=self.repo).stdout.count(b"\n"), 1)

    def test_on_call_start_is_detached_and_told_to_work_requests_only(self):
        self.extra = {"CODEX_RUNNER_ON_CALL": "1"}
        code, output = self.start()
        self.assertEqual(code, 0, output)
        self.assertIn("-e CODEX_RUNNER_ON_CALL=1", self.calls())
        self.assertIn("work the open Heliograph requests only", self.calls())
        self.assertNotIn("attach", self.calls())

    def test_on_call_start_resumes_no_unfinished_work(self):
        self.extra = {"CODEX_RUNNER_ON_CALL": "1"}
        (self.repo / "half").write_text("done")
        code, output = self.start()
        self.assertEqual(code, 1, output)
        self.assertNotIn("new-session", self.calls())

    def test_a_logbook_left_behind_blocks_no_start(self):
        (self.repo / "docs/phase-runs").mkdir(parents=True)
        (self.repo / "docs/phase-runs/2026-12-15-phase-2.md").write_text("log")
        self.advance_origin()
        for extra in ({}, {"CODEX_RUNNER_ON_CALL": "1"}):
            self.extra = extra
            code, output = self.start()
            self.assertEqual(code, 0, output)
        self.assertTrue((self.repo / "remote").exists())
        self.assertEqual((self.repo / "docs/phase-runs/2026-12-15-phase-2.md").read_text(), "log")

    def test_on_call_start_looks_for_writers_again_after_the_fetch(self):
        self.extra = {"CODEX_RUNNER_ON_CALL": "1"}
        self.start()
        self.assertEqual(self.calls().count("list-panes"), 2)

    def test_an_ordinary_start_is_not_on_call_and_records_its_pane(self):
        code, output = self.start()
        self.assertEqual(code, 0, output)
        self.assertIn("and work as it says.'", self.calls())
        self.assertNotIn("CODEX_RUNNER_ON_CALL=1", self.calls())
        self.assertIn("set-environment -t $42 -F IMPOSSIBLE_OS_WRITER_PANE #{pane_id}", self.calls())

    def test_free_starts_nothing_and_fails_beside_a_writer(self):
        self.assertEqual(self.start(action="free")[0], 0)
        self.assertEqual(self.start("writer", action="free")[0], 1)
        self.assertNotIn("new-session", self.calls())

    def test_runner_excludes_its_own_pane_and_process(self):
        code, output = self.start("self")
        self.assertEqual(code, 0, output)

    def test_own_session_without_a_shared_pane_ancestor_is_ignored(self):
        code, output = self.start("independent")
        self.assertEqual(code, 0, output)
        self.assertIn("attach -t $42", self.calls())

    def test_second_writer_is_named_when_own_session_is_present(self):
        code, output = self.start("second")
        self.assertNotEqual(code, 0, output)
        self.assertIn("Writer session sdk-second", output)
        self.assertNotIn("new-session", self.calls())

    def test_runner_excludes_its_own_process_outside_tmux(self):
        code, output = self.start("outside")
        self.assertEqual(code, 0, output)

    def test_another_pane_in_the_same_session_is_a_writer(self):
        code, output = self.start("peer")
        self.assertNotEqual(code, 0)
        self.assertIn("Writer session runner-test", output)

    def test_writer_in_subdirectory_is_named_before_updating_main(self):
        self.advance_origin()
        code, output = self.start("writer")
        self.assertNotEqual(code, 0)
        self.assertIn("sdk-claude", output)
        self.assertNotIn("new-session", self.calls())
        self.assertFalse((self.repo / "remote").exists())

    def test_another_runner_name_cannot_share_main(self):
        code, output = self.start("runner")
        self.assertNotEqual(code, 0)
        self.assertIn("runner-second", output)
        self.assertNotIn("new-session", self.calls())

    def test_unattended_writer_is_named(self):
        import json
        (self.repo / "build").mkdir()
        (self.repo / "build/unattended-launch.json").write_text(json.dumps(
            dict(tmux_session="sdk-run", session="sdk-123", started="now", agent="agy", pid=7)))
        code, output = self.start("campaign")
        self.assertNotEqual(code, 0)
        self.assertIn("sdk-run", output)
        self.assertNotIn("new-session", self.calls())

    def test_missing_new_id_never_attaches_to_another_session(self):
        code, output = self.start("noid")
        self.assertNotEqual(code, 0, output)
        self.assertNotIn("attach -t", self.calls())

    def test_writer_outside_tmux_is_named(self):
        writer = self.dir / "bin/claude"
        writer.symlink_to(sys.executable)  # not to `sleep`: that of newer Ubuntu refuses to run under another name
        process = subprocess.Popen([writer, "-c", "import time; time.sleep(30)"], cwd=self.repo / "docs", start_new_session=True)
        try:
            code, output = self.start()
            self.assertNotEqual(code, 0)
            self.assertIn(f"claude (PID {process.pid})", output)
            self.assertNotIn("new-session", self.calls())
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()

    def test_unreadable_session_list_is_refused(self):
        code, output = self.start("broken")
        self.assertNotEqual(code, 0)
        self.assertNotIn("new-session", self.calls())
        self.assertIn("Permission denied", output)

    def test_unrelated_writer_and_idle_shell_are_left_alone(self):
        code, output = self.start("other")
        self.assertEqual(code, 0, output)
        self.assertIn("attach -t $42", self.calls())

    def test_wrong_branch_or_detached_head_is_refused(self):
        for args in (["switch", "-qc", "dev"], ["switch", "-q", "--detach"]):
            self.git(*args, cwd=self.repo)
            code, output = self.start()
            self.assertNotEqual(code, 0, output)
            self.assertIn("main", output)
            self.assertNotIn("new-session", self.calls())

    def test_secondary_checkout_cannot_redirect_the_runner(self):
        other = self.dir / "Review"
        self.git("worktree", "add", "-q", "--detach", str(other), "origin/main", cwd=self.repo)
        code, output = self.start(cwd=other)
        self.assertNotEqual(code, 0, output)
        self.assertNotIn("new-session", self.calls())

    def test_dirty_main_is_refused_before_fast_forward(self):
        self.advance_origin()
        for name in ("untracked", "docs/codex-runner-prompt.md"):
            with self.subTest(name=name):
                path = self.repo / name
                path.write_text("local work")
                code, output = self.start()
                self.assertNotEqual(code, 0, output)
                self.assertIn("dirty", output)
                self.assertNotIn("new-session", self.calls())
                self.assertEqual(path.read_text(), "local work")
                self.assertFalse((self.repo / "remote").exists())
                if name == "untracked":
                    path.unlink()

    def test_diverged_main_is_refused_and_kept(self):
        self.advance_origin()
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "--allow-empty", "-qm", "local", cwd=self.repo)
        local = self.git("rev-parse", "HEAD", cwd=self.repo).stdout
        code, output = self.start()
        self.assertNotEqual(code, 0, output)
        self.assertIn("diverged", output)
        self.assertNotIn("new-session", self.calls())
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo).stdout, local)

    def test_local_commits_resume_only_for_an_active_row(self):
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "--allow-empty", "-qm", "local", cwd=self.repo)
        local = self.git("rev-parse", "HEAD", cwd=self.repo).stdout
        code, output = self.start()
        self.assertNotEqual(code, 0, output)
        self.assertIn("ahead", output)
        self.assertNotIn("new-session", self.calls())
        marker = self.repo / ".git/codex-runner-row"
        marker.write_text("D01 T01 §2")
        code, output = self.start()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo).stdout, local)
        self.assertEqual(marker.read_text(), "D01 T01 §2")
        self.assertIn("attach -t $42", self.calls())

    def test_unsaved_work_resumes_only_for_an_active_row(self):
        # 2026-12-16: a runner stopped inside a row with an uncommitted review, and no start could resume it.
        self.advance_origin()
        work = self.repo / "docs/codex-runner-prompt.md"
        work.write_text("unfinished row")
        (self.repo / ".git/codex-runner-row").write_text("D01 T02 §1")
        code, output = self.start()
        self.assertEqual(code, 0, output)
        self.assertIn("new-session", self.calls())
        self.assertEqual(work.read_text(), "unfinished row")
        self.assertFalse((self.repo / "remote").exists(), "main moved under unsaved work")


if __name__ == "__main__":
    unittest.main()
