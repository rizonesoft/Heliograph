"""D00 T06 §10: stall nudge for a live Gemini (agy) session."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]


def load_run_module():
    spec = importlib.util.spec_from_file_location("unattended_run_agy_stall_test", SCRIPTS_DIR / "unattended-run.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class AgyStallNudgeTests(unittest.TestCase):
    def setUp(self):
        self.run = load_run_module()
        self.lib = self.run.lib
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".conclave").mkdir(parents=True, exist_ok=True)
        (self.root / "build").mkdir(parents=True, exist_ok=True)
        (self.root / "docs/phase-runs").mkdir(parents=True, exist_ok=True)
        self._init_git()

    def tearDown(self):
        self.tmp.cleanup()

    def _git(self, *args):
        done = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8",
            timeout=30, creationflags=self.lib.windowless(),
        )
        self.assertEqual(done.returncode, 0, f"git {args} failed: {done.stderr}")
        return done.stdout.strip()

    def _init_git(self):
        self._git("init", "-b", "main")
        self._git("config", "user.name", "Test")
        self._git("config", "user.email", "test@example.com")
        (self.root / ".gitignore").write_text("build/\n", encoding="utf-8")
        (self.root / "work.txt").write_text("base\n", encoding="utf-8")
        (self.root / "prompt.md").write_text("go\n", encoding="utf-8")
        (self.root / "docs/phase-runs/2026-12-03-phase-0.md").write_text(
            "# Phase 0\n\n## Critical events\n\n- started\n\n## Lessons\n", encoding="utf-8")
        self._git("add", ".gitignore", "work.txt", "prompt.md", "docs/phase-runs/2026-12-03-phase-0.md")
        self._git("commit", "-m", "initial")
        self.head = self._git("rev-parse", "HEAD")

    def write_profile(self, *, agent="agy", model="gemini-4-neon-medium", effort="medium",
                      idle_minutes=45, stall_hours=6, stall_minutes=None, commit_profile=False):
        (self.root / "prompt.md").write_text("go\n", encoding="utf-8")
        profile = {
            "schema_version": 1,
            "name": "demo",
            "agent": agent,
            "model": model,
            "effort": effort,
            "prompt_file": "prompt.md",
            "branch": "main",
            "skip_permissions": False,
            "tools": [],
            "min_disk_gb": 1,
            "min_ram_gb": 1,
            "idle_minutes": idle_minutes,
            "stall_hours": stall_hours,
            "tick_seconds": 300,
            "preflight": [],
        }
        if stall_minutes is not None:
            profile["stall_minutes"] = stall_minutes
        (self.root / self.lib.PROFILE).write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
        if commit_profile:
            self._git("add", self.lib.PROFILE)
            self._git("commit", "-m", "profile")
            self.head = self._git("rev-parse", "HEAD")
        return profile

    def write_marker(self, *, session="tag-1", agent="agy", model="gemini-4-neon-medium"):
        marker = {
            "session": session,
            "agent_session": "conv-1",
            "tmux_session": "demo-run",
            "heartbeat_session": "demo-heartbeat",
            "agent": agent,
            "model": model,
            "writer": agent,
            "writer_model": model,
            "pgid": 4321,
            "started": "2026-12-03T08:00:00Z",
            "resumed": None,
            "start_commit": self.head,
            "run_started": "2026-12-03T08:00:00Z",
            "ship_limit": None,
            "tmux_socket": self.lib.tmux_socket_path(),
        }
        (self.root / self.run.MARKER).write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
        return marker

    def write_guard(self, *, launch_tag="tag-1", session_id="conv-1",
                    run_file="docs/phase-runs/2026-12-03-phase-0.md"):
        guard = {
            "launch_tag": launch_tag,
            "session_id": session_id,
            "phase": 0,
            "run_id": "run-1",
            "run_file": run_file,
        }
        (self.root / self.run.GUARD).write_text(json.dumps(guard, indent=2) + "\n", encoding="utf-8")
        return guard

    @staticmethod
    def _ok(stdout=""):
        return subprocess.CompletedProcess(["tmux"], 0, stdout=stdout, stderr="")

    @staticmethod
    def _fail(stderr="err"):
        return subprocess.CompletedProcess(["tmux"], 1, stdout="", stderr=stderr)

    def test_profile_stall_minutes_validation(self):
        # Absent is accepted (defaults to 8).
        self.write_profile()
        p = self.lib.load_profile(self.root)
        self.assertNotIn("stall_minutes", p)
        self.assertEqual(p.get("stall_minutes", self.lib.DEFAULT_STALL_MINUTES), 8)
        # Positive integer override accepted.
        self.write_profile(stall_minutes=5)
        self.assertEqual(self.lib.load_profile(self.root)["stall_minutes"], 5)
        # Rejected types / bounds.
        for bad in (0, -1, True, False, 1.5, "8"):
            with self.subTest(bad=bad):
                self.write_profile(stall_minutes=bad)
                with self.assertRaises(self.lib.ProfileError) as ctx:
                    self.lib.load_profile(self.root)
                self.assertIn("stall_minutes", str(ctx.exception))

    def test_silence_dirty_tree_bookkeeping_filter_and_one_nudge_per_stall_across_reload(self):
        self.write_profile(idle_minutes=45, stall_hours=6, commit_profile=True)
        self.write_marker()
        self.write_guard()

        # Bookkeeping-only diff in run_file must NOT count as dirty uncommitted agent work.
        run_path = self.root / "docs/phase-runs/2026-12-03-phase-0.md"
        run_path.write_text(
            run_path.read_text(encoding="utf-8").replace("- started\n", "- started\n- bookkeeping: note\n"),
            encoding="utf-8",
        )
        t0 = 1764750000
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(f"%1 0 {t0}")):
            clean_probe = self.run.agy_stall_state(
                self.root, "demo-run", t0 + 600, run_file_rel="docs/phase-runs/2026-12-03-phase-0.md"
            )
        self.assertEqual(clean_probe["silence_minutes"], 10.0)
        self.assertEqual(clean_probe["dirty_files"], [])

        # Real uncommitted change triggers dirty detection.
        (self.root / "work.txt").write_text("edited\n", encoding="utf-8")
        sends = []
        pane_activity = [t0]
        clients_out = ["1 0\n"]  # read-only watcher must NOT suppress nudge

        def fake_tmux(*args, **kwargs):
            if args[0] == "display-message":
                fmt = args[-1]
                if "#{pane_id}" in fmt:
                    return self._ok(f"%1 0 {pane_activity[0]}")
                return self._ok(str(pane_activity[0]))
            if args[0] == "list-clients":
                return self._ok(clients_out[0])
            if args[0] == "send-keys":
                sends.append(args)
                # Simulate prompt echo advancing window_activity by 1 second (or even 10s delayed echo)!
                pane_activity[0] = current_now[0] + 10
                if args[-1] != "Enter":
                    pane_lines.append(args[-1])
                return self._ok("")
            if args[0] == "capture-pane":
                return self._ok("\n".join(pane_lines) + "\n")
            return self._ok("")

        pane_lines = ["Gemini working on section..."]
        current_now = [t0 + 9 * 60]  # 9m > default 8m
        out = io.StringIO()
        with (
            unittest.mock.patch.object(self.run, "tmux", side_effect=fake_tmux),
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            # Tick 1 via heartbeat(once=True): sends 1 nudge (-l + Enter) to verified pane %1.
            rc1 = self.run.heartbeat(self.root, once=True, clock=lambda: current_now[0], out=out)
            self.assertEqual(rc1, 0)
            self.assertEqual(len(sends), 2)
            self.assertEqual(sends[0][2], "%1")
            self.assertIn(self.run.AGY_STALL_PROMPT, sends[0])

            # Tick 2 after reload (even after delayed +10s prompt echo and another 10m pass): ZERO new sends!
            current_now[0] += 10 * 60
            rc2 = self.run.heartbeat(self.root, once=True, clock=lambda: current_now[0], out=out)
            self.assertEqual(rc2, 0)
            self.assertEqual(len(sends), 2)

            # Genuine Gemini output arrives (even within 1s!) -> pane content changes, then stalls 9m -> 2nd nudge!
            pane_lines.append("Running unit tests...")
            pane_activity[0] = current_now[0] + 1
            current_now[0] = pane_activity[0] + 9 * 60
            rc3 = self.run.heartbeat(self.root, once=True, clock=lambda: current_now[0], out=out)
            self.assertEqual(rc3, 0)
            self.assertEqual(len(sends), 4)

            # Verify run file has exactly 2 distinct bookkeeping stall-nudge entries and status reports 2 nudges.
            run_text = run_path.read_text(encoding="utf-8")
            self.assertEqual(run_text.count("- bookkeeping: agy stall nudge [episode="), 2)
            status_out = io.StringIO()
            self.run.status(self.root, out=status_out)
            self.assertIn("stall nudges: 2", status_out.getvalue())

    def test_dead_session_dead_pane_replacement_and_indeterminate_probe(self):
        self.write_profile()
        self.write_marker()
        self.write_guard()
        (self.root / "work.txt").write_text("dirty\n", encoding="utf-8")
        t0 = 1764750000

        # 1. Dead tmux session: zero agent launches, zero sends, run recorded as ended.
        sends = []
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=False),
            unittest.mock.patch.object(self.run, "end_run_processes", return_value=[]),
            unittest.mock.patch.object(self.run, "_end_guard", return_value=self._ok("ended")),
            unittest.mock.patch.object(self.run, "tmux", side_effect=lambda *a, **kw: sends.append(a) or self._ok("")),
            unittest.mock.patch.object(self.run, "start", side_effect=AssertionError("must never launch agent")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            out = io.StringIO()
            rc = self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 600, out=out)
            self.assertEqual(rc, self.run.FINISHED)
            self.assertFalse(any(a[0] == "send-keys" for a in sends))
            st = json.loads((self.root / self.run.HEARTBEAT_STATE).read_text(encoding="utf-8"))
            self.assertEqual(st["ended"]["reason"], "its session is gone")

        # 2. Dead pane inside a live tmux session: confirmed under lock, zero sends, recorded as ended.
        self.write_marker(session="tag-2")
        self.write_guard(launch_tag="tag-2")
        sends.clear()

        def dead_pane_tmux(*args, **kwargs):
            sends.append(args)
            if args[0] == "display-message":
                return self._ok(f"%9 1 {t0}")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "end_run_processes", return_value=[]),
            unittest.mock.patch.object(self.run, "_end_guard", return_value=self._ok("ended")),
            unittest.mock.patch.object(self.run, "tmux", side_effect=dead_pane_tmux),
            unittest.mock.patch.object(self.run, "start", side_effect=AssertionError("must never launch agent")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            out = io.StringIO()
            rc = self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 600, out=out)
            self.assertEqual(rc, self.run.FINISHED)
            self.assertFalse(any(a[0] == "send-keys" for a in sends))
            st = json.loads((self.root / self.run.HEARTBEAT_STATE).read_text(encoding="utf-8"))
            self.assertEqual(st["ended"]["reason"], "its agent pane ended")

        # 3. Indeterminate tmux probe: zero sends, run NOT ended.
        self.write_marker(session="tag-3")
        sends.clear()
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=lambda *a, **kw: sends.append(a) or self._fail("err")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            out = io.StringIO()
            rc = self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 600, out=out)
            self.assertEqual(rc, 0)
            self.assertFalse(any(a[0] == "send-keys" for a in sends))
            self.assertTrue((self.root / self.run.MARKER).exists())

        # 4. Operator replaces run A with run B before locked send: ZERO keys sent to B.
        self.write_marker(session="tag-A")
        sends.clear()
        entered_lock = [False]

        @contextlib.contextmanager
        def swap_marker_on_lock(_root):
            if not entered_lock[0]:
                entered_lock[0] = True
                self.write_marker(session="tag-B")
            yield

        def live_tmux(*args, **kwargs):
            sends.append(args)
            if args[0] == "display-message":
                return self._ok(f"%5 0 {t0}")
            if args[0] == "list-clients":
                return self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=live_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", side_effect=swap_marker_on_lock),
        ):
            out = io.StringIO()
            state = self.run.read_state(self.root, "tag-A")
            self.run.tick(self.root, t0 + 600, state, out)
            self.assertFalse(any(a[0] == "send-keys" for a in sends))

    def test_partial_send_failed_persist_idempotent_log_and_unsafe_run_file(self):
        self.write_profile(stall_minutes=5, idle_minutes=20)
        self.write_marker()
        self.write_guard()
        (self.root / "work.txt").write_text("dirty\n", encoding="utf-8")
        t0 = 1764750000

        # 1. Failed pre-send persistence sends ZERO keys.
        sends = []

        def ok_tmux(*args, **kwargs):
            sends.append(args)
            if args[0] == "display-message":
                return self._ok(f"%2 0 {t0}")
            if args[0] == "list-clients":
                return self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=ok_tmux),
            unittest.mock.patch.object(self.lib, "write_atomic", side_effect=OSError("disk full")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            state = self.run.read_state(self.root, "tag-1")
            self.run.tick(self.root, t0 + 400, state, io.StringIO())
            self.assertFalse(any(a[0] == "send-keys" for a in sends))
            self.assertIn("could not persist stall claim", state["last_error"])

        # 2. Partial send (-l succeeds, Enter fails): NOT counted in stall_nudges, does NOT resend, reported in status.
        sends.clear()

        def partial_tmux(*args, **kwargs):
            sends.append(args)
            if args[0] == "display-message":
                return self._ok(f"%2 0 {t0}")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "send-keys" and args[-1] == "Enter":
                return self._fail("enter failed")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=partial_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 400, out=io.StringIO())
            self.assertEqual(len([a for a in sends if a[0] == "send-keys"]), 2)
            # Next tick does NOT resend!
            self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 800, out=io.StringIO())
            self.assertEqual(len([a for a in sends if a[0] == "send-keys"]), 2)
            status_out = io.StringIO()
            self.run.status(self.root, out=status_out)
            self.assertIn("stall nudges: 0 (latest episode ", status_out.getvalue())
            self.assertIn(": partial)", status_out.getvalue())

        # 3. Idempotent run-file retry: if run_file append landed before state save, retry logs ZERO duplicates.
        ep = {"id": "ep-abc123", "at": "2026-12-03T08:10:00Z", "silence_minutes": 9.0,
              "dirty_files": ["work.txt"], "status": "delivered", "logged": False}
        ok1, err1 = self.run._append_run_file_nudge(self.root, self.run.read_marker(self.root)[0], ep)
        self.assertTrue(ok1, err1)
        ok2, err2 = self.run._append_run_file_nudge(self.root, self.run.read_marker(self.root)[0], ep)
        self.assertTrue(ok2, err2)
        run_text = (self.root / "docs/phase-runs/2026-12-03-phase-0.md").read_text(encoding="utf-8")
        self.assertEqual(run_text.count("[episode=ep-abc123]"), 1)

        # 4. Stale guard (different launch_tag and session_id) and escaping/symlinked run_file refuse without writing.
        self.write_guard(launch_tag="other-run", session_id="conv-other")
        ok_stale, err_stale = self.run._append_run_file_nudge(
            self.root, self.run.read_marker(self.root)[0], {**ep, "id": "ep-stale"}
        )
        self.assertFalse(ok_stale)
        self.assertIsNone(err_stale)
        self.write_guard(launch_tag="tag-1", run_file="../escape.md")
        ok_esc, err_esc = self.run._append_run_file_nudge(
            self.root, self.run.read_marker(self.root)[0], {**ep, "id": "ep-esc"}
        )
        self.assertFalse(ok_esc)
        self.assertIn("refusing unsafe run_file", err_esc)

    def test_threshold_precedence_attended_client_git_failure_and_non_agy_control(self):
        # 1. stall_minutes > idle_minutes on dirty agy tree: idle_minutes must NOT preempt stall_minutes!
        self.write_profile(stall_minutes=15, idle_minutes=5)
        self.write_marker()
        (self.root / "work.txt").write_text("dirty\n", encoding="utf-8")
        t0 = 1764750000
        sends = []

        def make_tmux(clients_str=""):
            def _fn(*args, **kwargs):
                if args[0] == "display-message":
                    return self._ok(f"%3 0 {t0}" if "#{pane_id}" in args[-1] else str(t0))
                if args[0] == "list-clients":
                    return self._ok(clients_str)
                if args[0] == "send-keys":
                    sends.append(args)
                    return self._ok("")
                return self._ok("")
            return _fn

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=make_tmux()),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            # At 10m (> idle_minutes=5, < stall_minutes=15): ZERO sends!
            state = self.run.read_state(self.root, "tag-1")
            self.run.tick(self.root, t0 + 10 * 60, state, io.StringIO())
            self.assertEqual(sends, [])
            # At 16m (>= stall_minutes=15): sends AGY_STALL_PROMPT!
            self.run.tick(self.root, t0 + 16 * 60, state, io.StringIO())
            self.assertEqual(len(sends), 2)
            self.assertIn(self.run.AGY_STALL_PROMPT, sends[0])

        # 2. Attended writable client suppresses stall nudge.
        sends.clear()
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=make_tmux(f"0 {t0 + 15 * 60}\n")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            state = self.run.read_state(self.root, "tag-1")
            self.run.tick(self.root, t0 + 16 * 60, state, io.StringIO())
            self.assertEqual(sends, [])

        # 3. Git status failure produces zero sends and sets last_error.
        sends.clear()
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=make_tmux()),
            unittest.mock.patch.object(self.run, "_git_non_bookkeeping_dirty", return_value=([], None, "git failed")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            state = self.run.read_state(self.root, "tag-1")
            self.run.tick(self.root, t0 + 60 * 60, state, io.StringIO())
            self.assertEqual(sends, [])
            self.assertEqual(state["last_error"], "git failed")

        # 4. Non-agy writer (claude) uses ordinary idle_minutes NUDGE_PROMPT (unchanged).
        self.write_profile(agent="claude", model="claude-opus-4-6", effort="medium", stall_minutes=15, idle_minutes=5)
        self.write_marker(session="tag-c", agent="claude", model="claude-opus-4-6")
        sends.clear()
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=make_tmux()),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            state = self.run.read_state(self.root, "tag-c")
            self.run.tick(self.root, t0 + 6 * 60, state, io.StringIO())
            self.assertEqual(len(sends), 2)
            self.assertIn(self.run.NUDGE_PROMPT, sends[0])

    def test_round1_boundaries_attempted_reload_symlink_parent_pending_logs_and_overlap(self):
        self.write_profile(stall_minutes=5, idle_minutes=10, commit_profile=True)
        self.write_marker(session="tag-r1")
        self.write_guard(launch_tag="tag-r1")
        run_path = self.root / "docs/phase-runs/2026-12-03-phase-0.md"
        # Substantive edit in run_file + subsequent bookkeeping append must keep dirty_sig identical!
        run_path.write_text(
            run_path.read_text(encoding="utf-8").replace("- started\n", "- started\n- shipped D00 T06 s1\n"),
            encoding="utf-8",
        )
        t0 = 1764750000
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(f"%1 0 {t0}")):
            p1 = self.run.agy_stall_state(self.root, "demo-run", t0 + 400, run_file_rel="docs/phase-runs/2026-12-03-phase-0.md")
        run_path.write_text(
            run_path.read_text(encoding="utf-8") + "- bookkeeping: agy stall nudge [episode=x1] 2026-12-03T08:10:00Z\n",
            encoding="utf-8",
        )
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(f"%1 0 {t0}")):
            p2 = self.run.agy_stall_state(self.root, "demo-run", t0 + 400, run_file_rel="docs/phase-runs/2026-12-03-phase-0.md")
        self.assertEqual(p1["dirty_sig"], p2["dirty_sig"])

        # 1. Restart after persisted `attempted` claim and before typing: ZERO sends, status reports `: attempted`.
        sends = []

        def fake_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {t0}")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "capture-pane":
                return self._ok("idle pane\n")
            if args[0] == "send-keys":
                sends.append(args)
                return self._ok("")
            return self._ok("")

        with unittest.mock.patch.object(self.run, "tmux", side_effect=fake_tmux):
            probe = self.run.agy_stall_state(self.root, "demo-run", t0 + 400, run_file_rel="docs/phase-runs/2026-12-03-phase-0.md")
        attempted_state = self.run.read_state(self.root, "tag-r1")
        attempted_state["agy_stall_episode"] = {
            "id": "ep-att-1", "dirty_sig": probe["dirty_sig"], "dirty_files": probe["dirty_files"],
            "silence_minutes": 6.67, "activity_before": t0, "activity_after": t0 + 400,
            "pane_hash": probe["pane_hash"], "status": "attempted", "at": "2026-12-03T08:10:00Z", "logged": False,
        }
        (self.root / self.run.HEARTBEAT_STATE).write_text(json.dumps(attempted_state) + "\n", encoding="utf-8")
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=fake_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 500, out=io.StringIO())
            self.assertEqual(sends, [])
            st_out = io.StringIO()
            self.run.status(self.root, out=st_out)
            self.assertIn("stall nudges: 0 (latest episode ep-att-1: attempted)", st_out.getvalue())

        # 2. Overlapping heartbeat with stale in-memory state sees persisted claim inside launch_lock -> ZERO sends.
        stale_mem_state = self.run.read_state(self.root, "tag-r1")
        stale_mem_state["agy_stall_episode"] = None
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=fake_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.tick(self.root, t0 + 500, stale_mem_state, io.StringIO())
            self.assertEqual(sends, [])
            self.assertEqual(stale_mem_state["agy_stall_episode"]["id"], "ep-att-1")

        # 3. Earlier pending log entry in `stall_nudges` survives a later episode and flushes without duplicates.
        multi_state = self.run.read_state(self.root, "tag-r1")
        multi_state["stall_nudges"] = [
            {"id": "ep-old", "at": "2026-12-03T08:05:00Z", "silence_minutes": 8.0, "dirty_files": ["work.txt"], "logged": False},
            {"id": "ep-new", "at": "2026-12-03T08:20:00Z", "silence_minutes": 9.0, "dirty_files": ["work.txt"], "logged": False},
        ]
        marker = self.run.read_marker(self.root)[0]
        with unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext):
            self.run._flush_pending_agy_log(self.root, marker, multi_state, io.StringIO())
            # Simulate crash before state saved logged=True and retry flush: still exactly 1 entry per episode!
            multi_state["stall_nudges"][0]["logged"] = False
            self.run._flush_pending_agy_log(self.root, marker, multi_state, io.StringIO())
        text_after = run_path.read_text(encoding="utf-8")
        self.assertEqual(text_after.count("[episode=ep-old]"), 1)
        self.assertEqual(text_after.count("[episode=ep-new]"), 1)

        # 4. Symlinked parent directory for run_file refuses without modifying outside file.
        outside_dir = Path(self.tmp.name) / "outside_dir"
        outside_dir.mkdir(exist_ok=True)
        outside_file = outside_dir / "target.md"
        outside_file.write_text("do not touch\n", encoding="utf-8")
        link_parent = self.root / "docs/linked-runs"
        try:
            link_parent.symlink_to(outside_dir, target_is_directory=True)
            linked_real = True
        except OSError:
            linked_real = False
        self.write_guard(launch_tag="tag-r1", run_file="docs/linked-runs/target.md")
        ep_sym = {"id": "ep-sym", "at": "2026-12-03T08:30:00Z", "silence_minutes": 8.0, "dirty_files": ["work.txt"]}
        if linked_real:
            with unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext):
                ok_s, err_s = self.run._append_run_file_nudge(self.root, marker, ep_sym)
            self.assertFalse(ok_s)
            self.assertIn("refusing unsafe run_file", err_s)
            self.assertEqual(outside_file.read_text(encoding="utf-8"), "do not touch\n")
        else:
            with (
                unittest.mock.patch.object(self.run, "_is_link", side_effect=lambda p: Path(p) == link_parent),
                unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
            ):
                ok_s, err_s = self.run._append_run_file_nudge(self.root, marker, ep_sym)
            self.assertFalse(ok_s)
            self.assertIn("refusing unsafe run_file", err_s)
            self.assertEqual(outside_file.read_text(encoding="utf-8"), "do not touch\n")

        # 5. Failed git diff on run_file propagates error and sends ZERO keys.
        self.write_guard(launch_tag="tag-r1", run_file="docs/phase-runs/2026-12-03-phase-0.md")
        sends.clear()
        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=fake_tmux),
            unittest.mock.patch.object(self.run, "_non_bookkeeping_diff_lines", return_value=(None, "git diff timed out")),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            st_diff = self.run.read_state(self.root, "tag-r1")
            self.run.tick(self.root, t0 + 600, st_diff, io.StringIO())
            self.assertEqual(sends, [])
            self.assertEqual(st_diff["last_error"], "git diff timed out")

        # 6. Clean-tree Gemini replacement: run A replaced by run B before locked send -> ZERO keys sent to B.
        self._git("checkout", "--", "docs/phase-runs/2026-12-03-phase-0.md")
        self.write_marker(session="tag-clean-A")
        sends.clear()
        swapped = [False]

        @contextlib.contextmanager
        def swap_clean(_root):
            if not swapped[0]:
                swapped[0] = True
                self.write_marker(session="tag-clean-B")
            yield

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=fake_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", side_effect=swap_clean),
        ):
            st_clean = self.run.read_state(self.root, "tag-clean-A")
            self.run.tick(self.root, t0 + 20 * 60, st_clean, io.StringIO())
            self.assertEqual(sends, [])

    def test_round2_fixes_capture_fail_outer_merge_staged_untracked_partial_and_short_write(self):
        self.write_profile(stall_minutes=5, idle_minutes=10, commit_profile=True)
        self.write_marker(session="tag-r2")
        self.write_guard(launch_tag="tag-r2")
        run_path = self.root / "docs/phase-runs/2026-12-03-phase-0.md"
        t0 = 1764750000

        # 1. capture-pane failure propagates error and sends ZERO keys.
        (self.root / "work.txt").write_text("dirty\n", encoding="utf-8")
        sends = []

        def cap_fail_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {t0}")
            if args[0] == "capture-pane":
                return self._fail("capture error")
            if args[0] == "send-keys":
                sends.append(args)
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=cap_fail_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            st = self.run.read_state(self.root, "tag-r2")
            self.run.tick(self.root, t0 + 600, st, io.StringIO())
            self.assertEqual(sends, [])
            self.assertIn("capture-pane failed", st["last_error"])

        # 2. Outer heartbeat save merges newer persisted episode & stall_nudges from an overlapping heartbeat.
        older_state = self.run.read_state(self.root, "tag-r2")
        newer_state = self.run.read_state(self.root, "tag-r2")
        newer_state["last_nudge"] = t0 + 400
        newer_state["agy_stall_episode"] = {
            "id": "ep-overlap", "status": "delivered", "at": "2026-12-03T08:10:00Z", "logged": True,
        }
        newer_state["stall_nudges"] = [
            {"id": "ep-overlap", "at": "2026-12-03T08:10:00Z", "silence_minutes": 6.0, "dirty_files": ["work.txt"], "logged": True}
        ]
        (self.root / self.run.HEARTBEAT_STATE).write_text(json.dumps(newer_state) + "\n", encoding="utf-8")
        self.run._merge_persisted_agy_state(self.root, older_state)
        self.assertEqual(older_state["agy_stall_episode"]["id"], "ep-overlap")
        self.assertEqual([n["id"] for n in older_state["stall_nudges"]], ["ep-overlap"])
        self.assertEqual(older_state["last_nudge"], t0 + 400)

        # 3. Staged `M ` -> `MM` and untracked `??` run_file bookkeeping append preserve identical dirty_sig.
        self._git("checkout", "--", "work.txt")
        run_path.write_text(run_path.read_text(encoding="utf-8") + "- shipped D00 T06 s9\n", encoding="utf-8")
        self._git("add", "docs/phase-runs/2026-12-03-phase-0.md")
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(f"%1 0 {t0}")):
            sig_staged = self.run._git_non_bookkeeping_dirty(self.root, "docs/phase-runs/2026-12-03-phase-0.md")[1]
        run_path.write_text(run_path.read_text(encoding="utf-8") + "- bookkeeping: agy stall nudge [episode=m1]\n", encoding="utf-8")
        sig_mm = self.run._git_non_bookkeeping_dirty(self.root, "docs/phase-runs/2026-12-03-phase-0.md")[1]
        self.assertEqual(sig_staged, sig_mm)
        # Untracked run_file with substantive line + bookkeeping append keeps identical dirty_sig.
        untracked = self.root / "docs/phase-runs/2026-12-03-phase-1.md"
        untracked.write_text("# Phase 1\n\n- real event\n", encoding="utf-8")
        sig_u1 = self.run._git_non_bookkeeping_dirty(self.root, "docs/phase-runs/2026-12-03-phase-1.md")[1]
        untracked.write_text(untracked.read_text(encoding="utf-8") + "- bookkeeping: agy stall nudge [episode=u1]\n", encoding="utf-8")
        sig_u2 = self.run._git_non_bookkeeping_dirty(self.root, "docs/phase-runs/2026-12-03-phase-1.md")[1]
        self.assertEqual(sig_u1, sig_u2)
        untracked.unlink()
        # New untracked directory containing ONLY a bookkeeping-only run file reports clean tree (--untracked-files=all).
        new_dir_run = self.root / "docs/new-runs/2026-12-03-phase-9.md"
        new_dir_run.parent.mkdir(parents=True, exist_ok=True)
        new_dir_run.write_text("- bookkeeping: heartbeat resumed 2026-12-03T10:00Z\n", encoding="utf-8")
        self._git("reset", "HEAD", "--", "docs/phase-runs/2026-12-03-phase-0.md")
        self._git("checkout", "--", "docs/phase-runs/2026-12-03-phase-0.md")
        dirty_new, _, err_new = self.run._git_non_bookkeeping_dirty(self.root, "docs/new-runs/2026-12-03-phase-9.md")
        self.assertIsNone(err_new)
        self.assertEqual(dirty_new, [])
        new_dir_run.unlink()
        new_dir_run.parent.rmdir()

        # 4. Clean-tree _locked_nudge_pane partial send persists `partial` and suppresses resend on next tick.
        (self.root / self.run.HEARTBEAT_STATE).unlink(missing_ok=True)
        sends.clear()

        def partial_clean_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {t0}")
            if args[0] == "capture-pane":
                return self._ok("clean screen\n")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "send-keys":
                sends.append(args)
                return self._fail("enter fail") if args[-1] == "Enter" else self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=partial_clean_tmux),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 15 * 60, out=io.StringIO())
            self.assertEqual(len(sends), 2)
            self.run.heartbeat(self.root, once=True, clock=lambda: t0 + 30 * 60, out=io.StringIO())
            self.assertEqual(len(sends), 2)

        # 5. Truncated partial line containing `[episode=...]` does NOT suppress retry; _write_all_fd loops on short writes.
        full_line = "- bookkeeping: agy stall nudge [episode=short1] 2026-12-03T08:10:00Z: silent 8.0m with 1 dirty file(s): work.txt"
        run_path.write_text(run_path.read_text(encoding="utf-8") + "- bookkeeping: agy stall nudge [episode=short1] trunc\n", encoding="utf-8")
        ok_rec, err_rec = self.run._append_contained_line(self.root, "docs/phase-runs/2026-12-03-phase-0.md", "[episode=short1]", full_line)
        self.assertTrue(ok_rec, err_rec)
        self.assertIn(full_line, run_path.read_text(encoding="utf-8").splitlines())
        chunks = []

        def short_os_write(_fd, data):
            b = bytes(data)
            n = min(4, len(b))
            chunks.append(b[:n])
            return n

        with unittest.mock.patch("os.write", side_effect=short_os_write):
            self.run._write_all_fd(1, b"hello world!")
        self.assertEqual(b"".join(chunks), b"hello world!")

        # 6. Sparse 40 nonblank lines among 200 rows scrolled by echo alone sends ZERO second nudges,
        # and 50 identical `retrying` lines + 1 genuine `retrying` line after echo DOES rearm!
        (self.root / self.run.HEARTBEAT_STATE).unlink(missing_ok=True)
        (self.root / "work.txt").write_text("dirty-scroll\n", encoding="utf-8")
        # 40 nonblank lines interleaved with 160 blank rows (200 rows total).
        sparse_history = []
        for i in range(1, 41):
            sparse_history.append(f"nonblank {i}")
            sparse_history.extend(["", "", "", ""])
        scroll_sends = []
        scroll_activity = [t0]
        scroll_now = [t0 + 6 * 60]

        def scroll_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {scroll_activity[0]}")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "capture-pane":
                # Simulate bounded scrollback eviction when echo pushes top row off!
                return self._ok("\n".join(sparse_history[-200:]) + "\n")
            if args[0] == "send-keys":
                scroll_sends.append(args)
                if args[-1] != "Enter":
                    sparse_history.append(args[-1])
                scroll_activity[0] = scroll_now[0] + 10
                return self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=scroll_tmux),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: scroll_now[0], out=io.StringIO())
            self.assertEqual(len(scroll_sends), 2)
            # Echo evicted `nonblank 1` past the 200-row cap; second eligible tick must send NOTHING!
            scroll_now[0] += 10 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: scroll_now[0], out=io.StringIO())
            self.assertEqual(len(scroll_sends), 2)

        # 7. 50 identical `retrying` lines + prompt echo + 1 genuine `retrying` line rearms and sends 2nd nudge!
        (self.root / self.run.HEARTBEAT_STATE).unlink(missing_ok=True)
        rep_history = ["starting"] + ["retrying"] * 50
        rep_sends = []
        rep_activity = [t0]
        rep_now = [t0 + 6 * 60]

        def rep_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {rep_activity[0]}")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "capture-pane":
                return self._ok("\n".join(rep_history) + "\n")
            if args[0] == "send-keys":
                rep_sends.append(args)
                if args[-1] != "Enter":
                    rep_history.append(args[-1])
                rep_activity[0] = rep_now[0] + 1
                return self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=rep_tmux),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: rep_now[0], out=io.StringIO())
            self.assertEqual(len(rep_sends), 2)
            # Genuine identical `retrying` line appears after the prompt -> rearms and sends 2nd nudge!
            rep_history.append("retrying")
            rep_activity[0] = rep_now[0] + 5
            rep_now[0] = rep_activity[0] + 6 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: rep_now[0], out=io.StringIO())
            self.assertEqual(len(rep_sends), 4)
            # Prompt 2 echoed with NO new line after it -> ZERO 3rd nudge!
            rep_now[0] += 10 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: rep_now[0], out=io.StringIO())
            self.assertEqual(len(rep_sends), 4)

        # 8. Reconciliation 3 capped fixes:
        # (a) Evicting an older prompt at row 0 while echoing the new prompt at row 199 stays same episode.
        evict_before = [self.run.AGY_STALL_PROMPT] + ["retrying"] * 199
        evict_after = ["retrying"] * 199 + [self.run.AGY_STALL_PROMPT]
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok("\n".join(evict_before) + "\n")):
            snap_b, _ = self.run._capture_pane_snapshot("%1")
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok("\n".join(evict_after) + "\n")):
            snap_a, _ = self.run._capture_pane_snapshot("%1")
        prev_evict = {
            "status": "delivered", "dirty_sig": "sig1", "prompt": self.run.AGY_STALL_PROMPT,
            "pane_hash": snap_b["pane_hash"], "line_count": snap_b["line_count"],
            "line_hashes": snap_b["line_hashes"], "activity_after": t0 + 400,
        }
        self.assertTrue(self.run._same_agy_episode(prev_evict, {"dirty_sig": "sig1", "pane_snapshot": snap_a, "activity": t0 + 401}))

        # (b) Static status line below input (`["input", "status"]` -> `["input " + prompt, "status"]`) stays same episode.
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok("input\nstatus\n")):
            snap_sb, _ = self.run._capture_pane_snapshot("%1")
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(f"input {self.run.AGY_STALL_PROMPT}\nstatus\n")):
            snap_sa, _ = self.run._capture_pane_snapshot("%1")
        prev_stat = {
            "status": "delivered", "dirty_sig": "sig1", "prompt": self.run.AGY_STALL_PROMPT,
            "pane_hash": snap_sb["pane_hash"], "line_count": snap_sb["line_count"],
            "line_hashes": snap_sb["line_hashes"], "activity_after": t0 + 400,
        }
        self.assertTrue(self.run._same_agy_episode(prev_stat, {"dirty_sig": "sig1", "pane_snapshot": snap_sa, "activity": t0 + 401}))

        # (c) Saturated 200-row identical `retrying` pane with no prompt echo rearms even 2s after send (activity > after).
        sat_text = "\n".join(["retrying"] * 200) + "\n"
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(sat_text)):
            snap_sat, _ = self.run._capture_pane_snapshot("%1")
        prev_sat = {
            "status": "delivered", "dirty_sig": "sig1", "prompt": self.run.AGY_STALL_PROMPT,
            "pane_hash": snap_sat["pane_hash"], "line_count": snap_sat["line_count"],
            "line_hashes": snap_sat["line_hashes"], "activity_after": t0 + 400,
        }
        self.assertTrue(self.run._same_agy_episode(prev_sat, {"dirty_sig": "sig1", "pane_snapshot": snap_sat, "activity": t0 + 400}))
        self.assertFalse(self.run._same_agy_episode(prev_sat, {"dirty_sig": "sig1", "pane_snapshot": snap_sat, "activity": t0 + 402}))

        # (d) 250 identical `retrying` rows + prompt echo + 1 genuine `retrying` row rearms (growth detected before tail cap).
        r250_before = "\n".join(["retrying"] * 250) + "\n"
        r250_after = "\n".join(["retrying"] * 250 + [self.run.AGY_STALL_PROMPT, "retrying"]) + "\n"
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(r250_before)):
            snap_250b, _ = self.run._capture_pane_snapshot("%1")
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(r250_after)):
            snap_250a, _ = self.run._capture_pane_snapshot("%1")
        prev_250 = {
            "status": "delivered", "dirty_sig": "sig1", "prompt": self.run.AGY_STALL_PROMPT,
            "pane_hash": snap_250b["pane_hash"], "line_count": snap_250b["line_count"],
            "line_hashes": snap_250b["line_hashes"], "activity_after": t0 + 400,
        }
        self.assertFalse(self.run._same_agy_episode(prev_250, {"dirty_sig": "sig1", "pane_snapshot": snap_250a, "activity": t0 + 410}))

        # (e) Unchanged historical prompt in scrollback (`["starting", prompt, "work"]`) with no new echo stays same episode.
        hist_text = f"starting\n{self.run.AGY_STALL_PROMPT}\nwork\n"
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(hist_text)):
            snap_hb, _ = self.run._capture_pane_snapshot("%1")
        prev_hist = {
            "status": "delivered", "dirty_sig": "sig1", "prompt": self.run.AGY_STALL_PROMPT,
            "pane_hash": snap_hb["pane_hash"], "line_count": snap_hb["line_count"],
            "line_hashes": snap_hb["line_hashes"], "activity_after": t0 + 400,
        }
        self.assertTrue(self.run._same_agy_episode(prev_hist, {"dirty_sig": "sig1", "pane_snapshot": snap_hb, "activity": t0 + 400}))

        # (f) Saturated 250 `retrying` -> 248 `retrying` + prompt + 1 genuine `retrying` (2 rows evicted) rearms!
        ev_retry_after = "\n".join(["retrying"] * 248 + [self.run.AGY_STALL_PROMPT, "retrying"]) + "\n"
        with unittest.mock.patch.object(self.run, "tmux", return_value=self._ok(ev_retry_after)):
            snap_ev_retry, _ = self.run._capture_pane_snapshot("%1")
        self.assertFalse(self.run._same_agy_episode(prev_250, {"dirty_sig": "sig1", "pane_snapshot": snap_ev_retry, "activity": t0 + 410}))

        # 9. Post-send baseline redesign (reconciliation 6):
        # (a) Echo above a static status row evicts `old` from full 250-row scrollback (`old + 248 retrying + status`
        #     -> `248 retrying + prompt + status`): no second nudge until genuine output appears.
        (self.root / self.run.HEARTBEAT_STATE).unlink(missing_ok=True)
        stat_history = ["old"] + ["retrying"] * 248 + ["status"]
        stat_sends = []
        stat_activity = [t0]
        stat_now = [t0 + 6 * 60]

        def stat_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {stat_activity[0]}")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "capture-pane":
                return self._ok("\n".join(stat_history[-250:]) + "\n")
            if args[0] == "send-keys":
                stat_sends.append(args)
                if args[-1] != "Enter":
                    # Insert prompt above static status bar, evicting `old` at row 0.
                    stat_history.insert(-1, args[-1])
                    del stat_history[:-250]
                stat_activity[0] = stat_now[0]
                return self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=stat_tmux),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: stat_now[0], out=io.StringIO())
            self.assertEqual(len(stat_sends), 2)
            # Echo evicted `old` above unchanged `status` row -> still same episode, ZERO 2nd nudge!
            stat_now[0] += 10 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: stat_now[0], out=io.StringIO())
            self.assertEqual(len(stat_sends), 2)
            # Genuine retry line above `status` (`247 retrying + prompt + retrying + status`) -> rearms even at same activity!
            stat_history.insert(-1, "retrying")
            del stat_history[:-250]
            stat_now[0] += 10 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: stat_now[0], out=io.StringIO())
            self.assertEqual(len(stat_sends), 4)

        # (b) Full 250 `retrying` -> echo -> `249 retrying + prompt` -> genuine `retrying` below prompt (`248 retrying +
        #     prompt + retrying`) rearms end-to-end even when `window_activity` did not advance!
        (self.root / self.run.HEARTBEAT_STATE).unlink(missing_ok=True)
        full_history = ["retrying"] * 250
        full_sends = []
        full_activity = [t0]
        full_now = [t0 + 6 * 60]

        def full_tmux(*args, **kwargs):
            if args[0] == "display-message":
                return self._ok(f"%1 0 {full_activity[0]}")
            if args[0] == "list-clients":
                return self._ok("")
            if args[0] == "capture-pane":
                return self._ok("\n".join(full_history[-250:]) + "\n")
            if args[0] == "send-keys":
                full_sends.append(args)
                if args[-1] != "Enter":
                    full_history.append(args[-1])
                    del full_history[:-250]
                full_activity[0] = full_now[0]
                return self._ok("")
            return self._ok("")

        with (
            unittest.mock.patch.object(self.run, "run_alive", return_value=True),
            unittest.mock.patch.object(self.run, "tmux", side_effect=full_tmux),
            unittest.mock.patch.object(self.run, "note_resumption"),
            unittest.mock.patch.object(self.lib, "launch_lock", contextlib.nullcontext),
        ):
            self.run.heartbeat(self.root, once=True, clock=lambda: full_now[0], out=io.StringIO())
            self.assertEqual(len(full_sends), 2)
            # Echo-only stays quiet:
            full_now[0] += 10 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: full_now[0], out=io.StringIO())
            self.assertEqual(len(full_sends), 2)
            # Genuine `retrying` below prompt evicts 2nd row -> differs from post_pane_hash -> rearms!
            full_history.append("retrying")
            del full_history[:-250]
            full_now[0] += 10 * 60
            self.run.heartbeat(self.root, once=True, clock=lambda: full_now[0], out=io.StringIO())
            self.assertEqual(len(full_sends), 4)


if __name__ == "__main__":
    unittest.main()
