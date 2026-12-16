"""D00 T06 §8: one writer model per unattended campaign.

Verifies that unattended-run.py records `writer` and `writer_model` in the run file, refuses resumes whose
recorded writer or model differs from the launch profile (leaving the marker untouched and naming `stop`),
preserves the campaign pin across failed resume persistence, handles legacy markers, and reports the campaign's
writer and model across `end_run`, `stop`, retired-run cleanup, `health`, `heartbeat` state, and `status`.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
import unittest.mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]


def load_run_module():
    spec = importlib.util.spec_from_file_location("unattended_run_writer_model_test", SCRIPTS_DIR / "unattended-run.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class OneWriterModelPerCampaignTests(unittest.TestCase):
    def setUp(self):
        self.run = load_run_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".conclave").mkdir(parents=True, exist_ok=True)
        (self.root / "build").mkdir(parents=True, exist_ok=True)
        self.sha = "a" * 40

    def tearDown(self):
        self.tmp.cleanup()

    def write_profile(self, agent="claude", model="claude-opus-4-6", effort="medium", runners=None):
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
            "idle_minutes": 10,
            "stall_hours": 4,
            "tick_seconds": 300,
            "preflight": [],
        }
        if runners is not None:
            profile["runners"] = runners
        (self.root / ".conclave" / "unattended.json").write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")

    def _base_patches(self, launched, cleaned, preflights, live=False):
        def fake_launch(_root, _sess, argv, tag, writer_model=None):
            launched.append((argv, tag, writer_model))
            return 3000 + len(launched)

        def fake_preflight(*a, **kw):
            preflights.append(a)
            return 0

        return [
            unittest.mock.patch.object(self.run, "_alive", return_value=live),
            unittest.mock.patch.object(self.run, "run_alive", return_value=live),
            unittest.mock.patch.object(self.run, "end_run_processes", side_effect=lambda *a, **kw: cleaned.append(a) or []),
            unittest.mock.patch.object(self.run, "run_preflight", side_effect=fake_preflight),
            unittest.mock.patch.object(self.run, "update_kits", return_value=False),
            unittest.mock.patch.object(self.run.lib, "head_commit", return_value=self.sha),
            unittest.mock.patch.object(self.run.lib, "write_claim", return_value=None),
            unittest.mock.patch.object(self.run.lib, "clear_claim", return_value="cleared"),
            unittest.mock.patch.object(self.run.lib, "launch_lock", return_value=contextlib.nullcontext()),
            unittest.mock.patch.object(self.run, "_end_old_guard", return_value=None),
            unittest.mock.patch.object(self.run, "_launch", side_effect=fake_launch),
            unittest.mock.patch.object(self.run, "tmux", return_value=unittest.mock.Mock(returncode=0, stdout="", stderr="")),
        ]

    def test_start_writes_writer_and_writer_model_and_read_marker_validates_schema(self):
        self.write_profile(agent="agy", model="gemini-4-neon-medium", effort="medium")
        launched, cleaned, preflights = [], [], []
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights):
                stack.enter_context(p)
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)

        raw = json.loads((self.root / self.run.MARKER).read_text(encoding="utf-8"))
        self.assertEqual(raw["writer"], "agy")
        self.assertEqual(raw["writer_model"], "gemini-4-neon-medium")
        marker, problem = self.run.read_marker(self.root)
        self.assertIsNone(problem)
        self.assertEqual(marker["writer"], "agy")
        self.assertEqual(marker["writer_model"], "gemini-4-neon-medium")

        # Corrupted marker cases: one-sided pair, explicit null, whitespace, and disagreement with agent/model.
        bad_cases = [
            ({k: v for k, v in raw.items() if k != "writer"}, "both writer and writer_model"),
            ({k: v for k, v in raw.items() if k != "writer_model"}, "both writer and writer_model"),
            ({**raw, "writer": None}, "not a writer name"),
            ({**raw, "writer_model": None}, "not a model id"),
            ({**raw, "writer_model": "gemini 4"}, "not a model id"),
            ({**raw, "writer": "claude"}, "disagrees with agent"),
            ({**raw, "writer_model": "claude-opus-4-6"}, "disagrees with model"),
        ]
        for mutated, expected_msg in bad_cases:
            (self.root / self.run.MARKER).write_text(json.dumps(mutated), encoding="utf-8")
            m, err = self.run.read_marker(self.root)
            self.assertIsNone(m)
            self.assertIn(expected_msg, err)

    def test_mismatch_refusal_same_agent_cross_agent_live_finished_and_stop_route(self):
        self.write_profile(
            agent="claude",
            model="claude-opus-4-6",
            effort="medium",
            runners={
                "agy": {"model": "gemini-4-neon-medium", "effort": "medium"},
            },
        )
        launched, cleaned, preflights = [], [], []
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)
            first_marker = self.run.read_marker(self.root)[0]
            marker_bytes = (self.root / self.run.MARKER).read_bytes()

            # 1. Same-agent model mismatch refuses before cleanup, preflight, or launch, leaving marker unchanged.
            launched.clear()
            cleaned.clear()
            preflights.clear()
            self.write_profile(agent="claude", model="claude-sonnet-4-6", effort="medium")
            with self.assertRaisesRegex(
                self.run.RunError,
                "used writer 'claude' model 'claude-opus-4-6'.*'claude-sonnet-4-6'.*unattended-run\\.py stop",
            ):
                self.run.start(self.root, supervise=False, out=io.StringIO())
            self.assertEqual(cleaned, [])
            self.assertEqual(preflights, [])
            self.assertEqual(launched, [])
            self.assertEqual((self.root / self.run.MARKER).read_bytes(), marker_bytes)

            # 2. Cross-agent mismatch refuses before cleanup, preflight, or launch, leaving marker unchanged.
            self.write_profile(
                agent="claude",
                model="claude-opus-4-6",
                effort="medium",
                runners={
                    "agy": {"model": "gemini-4-neon-medium", "effort": "medium"},
                },
            )
            with self.assertRaisesRegex(
                self.run.RunError,
                "used writer 'claude' model 'claude-opus-4-6'.*writer 'agy' model 'gemini-4-neon-medium'.*stop",
            ):
                self.run.start(self.root, supervise=False, agent="agy", out=io.StringIO())
            self.assertEqual(cleaned, [])
            self.assertEqual(preflights, [])
            self.assertEqual(launched, [])
            self.assertEqual((self.root / self.run.MARKER).read_bytes(), marker_bytes)

        # 3. Live campaign with mismatched launch model refuses with both identities and stop route.
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=True):
                stack.enter_context(p)
            with self.assertRaisesRegex(
                self.run.RunError,
                "already running \\(writer 'claude', model 'claude-opus-4-6'\\).*unattended-run\\.py stop.*'agy' model 'gemini-4-neon-medium'",
            ):
                self.run.start(self.root, supervise=False, agent="agy", out=io.StringIO())

        # 4. Advertised stop -> start route records stop with old writer/model and starts a distinct campaign session.
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            stop_out = io.StringIO()
            self.assertEqual(self.run.stop(self.root, out=stop_out), 0)
            self.assertIn("writer claude, model claude-opus-4-6", stop_out.getvalue())
            beat_after_stop = json.loads((self.root / self.run.HEARTBEAT_STATE).read_text(encoding="utf-8"))
            health_after_stop = json.loads((self.root / self.run.HEALTH).read_text(encoding="utf-8"))
            self.assertEqual(beat_after_stop["writer"], "claude")
            self.assertEqual(beat_after_stop["writer_model"], "claude-opus-4-6")
            self.assertEqual(beat_after_stop["ended"]["writer"], "claude")
            self.assertEqual(beat_after_stop["ended"]["writer_model"], "claude-opus-4-6")
            self.assertEqual(health_after_stop["writer"], "claude")
            self.assertEqual(health_after_stop["writer_model"], "claude-opus-4-6")

            self.assertEqual(self.run.start(self.root, supervise=False, agent="agy", out=io.StringIO()), 0)
            second_marker = self.run.read_marker(self.root)[0]
            self.assertNotEqual(second_marker["session"], first_marker["session"])
            self.assertEqual(second_marker["writer"], "agy")
            self.assertEqual(second_marker["writer_model"], "gemini-4-neon-medium")

        # 5. Finished campaign with leftover marker retires cleanly (recording old model) and allows new model campaign.
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            stack.enter_context(
                unittest.mock.patch.object(
                    self.run, "_read_finished", return_value=(True, {"reason": "plan-done"}, None, None)
                )
            )
            self.assertEqual(self.run.start(self.root, supervise=False, agent="claude", out=io.StringIO()), 0)
            third_marker = self.run.read_marker(self.root)[0]
            self.assertNotEqual(third_marker["session"], second_marker["session"])
            self.assertEqual(third_marker["writer"], "claude")
            self.assertEqual(third_marker["writer_model"], "claude-opus-4-6")
            beat_retired = json.loads((self.root / self.run.HEARTBEAT_STATE).read_text(encoding="utf-8"))
            self.assertEqual(beat_retired["ended"]["writer"], "agy")
            self.assertEqual(beat_retired["ended"]["writer_model"], "gemini-4-neon-medium")

    def test_failed_resume_persistence_preserves_previous_model_pin(self):
        self.write_profile(agent="claude", model="claude-opus-4-6", effort="medium")
        launched, cleaned, preflights = [], [], []
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)
            orig_bytes = (self.root / self.run.MARKER).read_bytes()

        # Inject write_claim OSError during a matching resume: previous marker must be restored, never unlinked.
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            stack.enter_context(unittest.mock.patch.object(self.run.lib, "write_claim", side_effect=OSError("disk full")))
            with self.assertRaisesRegex(self.run.RunError, "disk full"):
                self.run.start(self.root, supervise=False, out=io.StringIO())
        self.assertEqual((self.root / self.run.MARKER).read_bytes(), orig_bytes)

        # Retry with a different model MUST still refuse before cleanup or launch.
        self.write_profile(agent="claude", model="claude-sonnet-4-6", effort="medium")
        launched.clear()
        cleaned.clear()
        preflights.clear()
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            with self.assertRaisesRegex(self.run.RunError, "used writer 'claude' model 'claude-opus-4-6'"):
                self.run.start(self.root, supervise=False, out=io.StringIO())
            self.assertEqual(cleaned, [])
            self.assertEqual(preflights, [])
            self.assertEqual(launched, [])

    def test_legacy_markers_upgrade_on_matching_resume_and_start_fresh_when_unknown(self):
        self.write_profile(agent="claude", model="claude-opus-4-6", effort="medium")
        launched, cleaned, preflights = [], [], []
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)
            m1 = self.run.read_marker(self.root)[0]

            # Shape A: pre-§8 marker (has agent + model, lacks writer + writer_model).
            pre_s8 = {k: v for k, v in m1.items() if k not in ("writer", "writer_model")}
            (self.root / self.run.MARKER).write_text(json.dumps(pre_s8), encoding="utf-8")
            pre_s8_bytes = (self.root / self.run.MARKER).read_bytes()

            # Pre-§8 mismatch refusal (same-agent model mismatch and cross-agent mismatch) leaves marker unchanged.
            launched.clear()
            cleaned.clear()
            preflights.clear()
            self.write_profile(agent="claude", model="claude-sonnet-4-6", effort="medium")
            with self.assertRaisesRegex(self.run.RunError, "used writer 'claude' model 'claude-opus-4-6'.*'claude-sonnet-4-6'"):
                self.run.start(self.root, supervise=False, out=io.StringIO())
            self.assertEqual((cleaned, preflights, launched), ([], [], []))
            self.assertEqual((self.root / self.run.MARKER).read_bytes(), pre_s8_bytes)

            self.write_profile(agent="claude", model="claude-opus-4-6", effort="medium",
                               runners={"agy": {"model": "gemini-4-neon-medium", "effort": "medium"}})
            with self.assertRaisesRegex(self.run.RunError, "used writer 'claude' model 'claude-opus-4-6'.*writer 'agy'"):
                self.run.start(self.root, supervise=False, agent="agy", out=io.StringIO())
            self.assertEqual((cleaned, preflights, launched), ([], [], []))
            self.assertEqual((self.root / self.run.MARKER).read_bytes(), pre_s8_bytes)

            # Matching resume upgrades pre-§8 marker in place.
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)
            upgraded = json.loads((self.root / self.run.MARKER).read_text(encoding="utf-8"))
            self.assertTrue(upgraded["resumed"])
            self.assertEqual(upgraded["session"], m1["session"])
            self.assertEqual(upgraded["writer"], "claude")
            self.assertEqual(upgraded["writer_model"], "claude-opus-4-6")

            # Shape B: pre-§2 marker (lacks model, writer, writer_model).
            pre_s2 = {k: v for k, v in m1.items() if k not in ("model", "writer", "writer_model")}
            (self.root / self.run.MARKER).write_text(json.dumps(pre_s2), encoding="utf-8")
            pre_s2_bytes = (self.root / self.run.MARKER).read_bytes()

            # Pre-§2 cross-agent mismatch STILL refuses before cleanup/launch (writer is known even without model).
            launched.clear()
            cleaned.clear()
            preflights.clear()
            with self.assertRaisesRegex(self.run.RunError, "used writer 'claude'.*writer 'agy'"):
                self.run.start(self.root, supervise=False, agent="agy", out=io.StringIO())
            self.assertEqual((cleaned, preflights, launched), ([], [], []))
            self.assertEqual((self.root / self.run.MARKER).read_bytes(), pre_s2_bytes)

            # Pre-§2 same-agent start never resumes unknown-model session under new model; starts fresh.
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)
            fresh = json.loads((self.root / self.run.MARKER).read_text(encoding="utf-8"))
            self.assertFalse(fresh["resumed"])
            self.assertNotEqual(fresh["session"], m1["session"])
            self.assertEqual(fresh["writer"], "claude")
            self.assertEqual(fresh["writer_model"], "claude-opus-4-6")

    def test_final_report_heartbeat_and_status_report_exact_campaign_model(self):
        self.write_profile(agent="agy", model="gemini-4-neon-medium", effort="medium")
        launched, cleaned, preflights = [], [], []
        with contextlib.ExitStack() as stack:
            for p in self._base_patches(launched, cleaned, preflights, live=False):
                stack.enter_context(p)
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)

            # Change profile before querying status: live status must still report the marker's recorded model.
            self.write_profile(agent="claude", model="claude-opus-4-6", effort="medium")
            status_live = io.StringIO()
            self.assertEqual(self.run.status(self.root, out=status_live), 0)
            self.assertIn("writer: agy", status_live.getvalue())
            self.assertIn("writer_model: gemini-4-neon-medium", status_live.getvalue())

            # Drive the real heartbeat(once=True) entry point on a dead run with no pre-seeded state.
            hb_out = io.StringIO()
            stack.enter_context(unittest.mock.patch.object(self.run.lib, "is_ancestor", return_value=True))
            stack.enter_context(unittest.mock.patch.object(self.run.lib, "ships_along", return_value=[]))
            rc = self.run.heartbeat(self.root, once=True, clock=lambda: 1800000000.0, sleep=lambda _s: None, out=hb_out)
            self.assertEqual(rc, self.run.FINISHED)
            self.assertIn("writer agy, model gemini-4-neon-medium", hb_out.getvalue())

            # Assert the exact files written by heartbeat() itself (not hand-serialized by the test).
            state_disk = json.loads((self.root / self.run.HEARTBEAT_STATE).read_text(encoding="utf-8"))
            health_disk = json.loads((self.root / self.run.HEALTH).read_text(encoding="utf-8"))
            self.assertEqual(state_disk["writer"], "agy")
            self.assertEqual(state_disk["writer_model"], "gemini-4-neon-medium")
            self.assertEqual(state_disk["ended"]["writer"], "agy")
            self.assertEqual(state_disk["ended"]["writer_model"], "gemini-4-neon-medium")
            self.assertEqual(health_disk["writer"], "agy")
            self.assertEqual(health_disk["writer_model"], "gemini-4-neon-medium")

            # After marker removal, status still reports the ended campaign's writer and model (not the new profile).
            self.assertFalse((self.root / self.run.MARKER).exists())
            status_ended = io.StringIO()
            self.assertEqual(self.run.status(self.root, out=status_ended), 0)
            self.assertIn("writer: agy", status_ended.getvalue())
            self.assertIn("writer_model: gemini-4-neon-medium", status_ended.getvalue())

            # Mixed-record case: a current pre-§2 marker (known writer, unknown model) beside stale heartbeat/health
            # from another campaign must NOT attribute the older campaign's model to the current writer.
            self.write_profile(agent="claude", model="claude-opus-4-6", effort="medium")
            self.assertEqual(self.run.start(self.root, supervise=False, out=io.StringIO()), 0)
            live_m = self.run.read_marker(self.root)[0]
            pre_s2 = {k: v for k, v in live_m.items() if k not in ("model", "writer", "writer_model")}
            (self.root / self.run.MARKER).write_text(json.dumps(pre_s2), encoding="utf-8")
            status_mixed = io.StringIO()
            self.assertEqual(self.run.status(self.root, out=status_mixed), 0)
            self.assertIn("writer: claude", status_mixed.getvalue())
            self.assertIn("writer_model: none", status_mixed.getvalue())
            self.assertNotIn("writer_model: gemini-4-neon-medium", status_mixed.getvalue())


if __name__ == "__main__":
    unittest.main()
