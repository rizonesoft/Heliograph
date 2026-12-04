"""Tests for scripts/wired-projects.py."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wired-projects.py"


def _helio_bin() -> Path:
    build = os.environ.get("IMPOSSIBLE_BUILD")
    if build:
        candidate = Path(build) / "linux" / "helio"
        if candidate.is_file():
            return candidate
    found = shutil.which("helio")
    if not found:
        raise RuntimeError("helio binary not found")
    return Path(found)


def _make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _write_settings(project: Path, hooks: dict, env: dict | None = None) -> None:
    settings_dir = project / ".claude"
    settings_dir.mkdir(parents=True, exist_ok=True)
    payload: dict = {"hooks": hooks}
    if env is not None:
        payload["env"] = env
    (settings_dir / "settings.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _write_conf(project: Path, proj: str = "demo", lane: str = "main") -> None:
    project.mkdir(parents=True, exist_ok=True)
    (project / "helio.conf").write_text(f"project: {proj}\nlane: {lane}\n", encoding="utf-8")


@unittest.skipIf(os.name == "nt", "wired-projects.py probes POSIX hooks in WSL")
class TestWiredProjects(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-wired-projects-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.real_helio = _helio_bin()

        # Wrapper mimicking ~/.local/bin/helio: supplies a sentinel default store when HELIO_STORE is unset.
        self.sentinel_store = self.tmp / "sentinel-store"
        self.sentinel_store.mkdir()
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.wrapper = self.bin_dir / "helio"
        _make_executable(
            self.wrapper,
            f"#!/bin/sh\n"
            f'if [ -z "$HELIO_STORE" ]; then export HELIO_DEFAULT_STORE="{self.sentinel_store}"; fi\n'
            f'exec "{self.real_helio}" "$@"\n',
        )

    def _run_script(self, roots: list[Path], extra_args: list[str] | None = None, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        env["HELIO_AS"] = "wrong/inherited"
        if env_extra:
            env.update(env_extra)
        cmd = [sys.executable, str(SCRIPT), "--roots", *[str(r) for r in roots], "--helio", str(self.wrapper)]
        if extra_args:
            cmd.extend(extra_args)
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)

    def test_good_projects_sentinel_store_untouched_and_cadence_deferred(self) -> None:
        root = self.tmp / "repos"
        root.mkdir()
        # 1. conf+hook with both SessionStart and UserPromptSubmit
        p1 = root / "alpha"
        _write_conf(p1, "alpha", "apps")
        hook_cmd = "command -v helio >/dev/null 2>&1 && timeout 3 helio hook claude || true"
        _write_settings(p1, {
            "SessionStart": [{"hooks": [{"type": "command", "command": hook_cmd}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": hook_cmd}]}],
        })
        # 2. conf-only
        p2 = root / "beta"
        _write_conf(p2, "beta", "main")
        # 3. hook-only with settings.env.HELIO_AS (post-s34 Cadence shape) and a sentinel HELIO_STORE in settings.env
        p3 = root / "gamma"
        p3.mkdir()
        _write_settings(
            p3,
            {"SessionStart": [{"hooks": [{"type": "command", "command": "helio hook claude"}]}]},
            env={"HELIO_AS": "cadence/gamma", "HELIO_STORE": str(self.sentinel_store)},
        )
        # 4. nested cadence/agents/* with cadence inbox --hook -> deferred-to-s34
        cadence_root = self.tmp / "cadence"
        agent = cadence_root / "agents" / "nadia-khumalo"
        agent.mkdir(parents=True)
        _write_settings(
            agent,
            {"SessionStart": [{"hooks": [{"type": "command", "command": "/home/x/cadence/bin/cadence inbox --hook"}]}]},
            env={"HELIO_AS": "cadence/nadia-khumalo", "HELIO_STORE": str(self.sentinel_store)},
        )

        report = self.tmp / "rollout.md"
        res = self._run_script([root, cadence_root], ["--report", str(report)])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("alpha | wired=conf+hook", res.stdout)
        self.assertIn("beta | wired=conf", res.stdout)
        self.assertIn("gamma | wired=hook", res.stdout)
        self.assertIn("nadia-khumalo | wired=cadence-hook", res.stdout)
        self.assertIn("order=deferred-to-s34", res.stdout)
        # Sentinel store must stay completely untouched!
        self.assertEqual(list(self.sentinel_store.iterdir()), [])
        self.assertTrue(report.is_file())
        self.assertIn("3 passed, 1 deferred to §34, 0 failed", report.read_text(encoding="utf-8"))

    def test_shadow_binary_wrong_version_fails(self) -> None:
        root = self.tmp / "repos"
        proj = root / "shadow"
        _write_conf(proj, "shadow", "main")
        shadow_dir = self.tmp / "shadow-bin"
        shadow_dir.mkdir()
        shadow_helio = shadow_dir / "helio"
        _make_executable(
            shadow_helio,
            f"#!/bin/sh\n"
            f'if [ "$1" = "version" ]; then echo "helio 0.0.0, wiring 1"; exit 0; fi\n'
            f'exec "{self.real_helio}" "$@"\n',
        )
        _write_settings(proj, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'"{shadow_helio}" hook claude'}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("version mismatch", res.stdout)

    def test_old_order_binary_fails(self) -> None:
        root = self.tmp / "repos"
        proj = root / "oldorder"
        _write_conf(proj, "oldorder", "main")
        fake_dir = self.tmp / "oldorder-bin"
        fake_dir.mkdir()
        fake_helio = fake_dir / "helio"
        # Emits right version, but reverses message rows so oldest-first appears instead of stale-first.
        _make_executable(
            fake_helio,
            f"#!/bin/sh\n"
            f'if [ "$1" = "version" ]; then echo "helio 0.0.0, wiring 2"; exit 0; fi\n'
            f'"{self.real_helio}" "$@" | python3 -c \'import sys; '
            f'lines=sys.stdin.read().splitlines(); '
            f'rows=[l for l in lines if l.startswith("| ")]; '
            f'print("\\n".join(reversed(rows)))\'\n',
        )
        _write_settings(proj, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{fake_dir}:$PATH" helio hook claude'}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("wrong order", res.stdout)

    def test_broken_second_registration_and_empty_masked_output_fail(self) -> None:
        root = self.tmp / "repos"
        proj = root / "broken2"
        _write_conf(proj, "broken2", "main")
        _write_settings(proj, {
            "SessionStart": [{"hooks": [{"type": "command", "command": "helio hook claude"}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "false && helio hook claude || true"}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("UserPromptSubmit: empty hook output", res.stdout)

    def test_store_redirect_in_hook_refused(self) -> None:
        root = self.tmp / "repos"
        proj = root / "redirect"
        _write_conf(proj, "redirect", "main")
        _write_settings(proj, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f"HELIO_STORE={self.sentinel_store} helio hook claude"}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("redirects store", res.stdout)
        self.assertEqual(list(self.sentinel_store.iterdir()), [])

    def test_missing_root_malformed_settings_continue_after_failure_and_empty_inventory(self) -> None:
        root = self.tmp / "repos"
        bad = root / "aaa-bad"
        _write_conf(bad, "bad", "main")
        (bad / ".claude").mkdir(parents=True)
        (bad / ".claude" / "settings.json").write_text("{not valid json", encoding="utf-8")

        good = root / "zzz-good"
        _write_conf(good, "good", "main")
        _write_settings(good, {
            "SessionStart": [{"hooks": [{"type": "command", "command": "helio hook claude"}]}],
        })
        missing_root = self.tmp / "does-not-exist"
        report = self.tmp / "fail-report.md"

        res = self._run_script([missing_root, root], ["--report", str(report)])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("requested root missing", res.stdout)
        self.assertIn("malformed or unreadable settings.json", res.stdout)
        # Continued scanning after both failures and proved zzz-good!
        self.assertIn("zzz-good | wired=conf+hook", res.stdout)
        self.assertIn("order=ok", res.stdout)
        # Report was still written on failure!
        self.assertTrue(report.is_file())
        self.assertIn("1 passed, 0 deferred to §34, 2 failed", report.read_text(encoding="utf-8"))

        # Empty inventory fails.
        empty_root = self.tmp / "empty"
        empty_root.mkdir()
        res_empty = self._run_script([empty_root])
        self.assertNotEqual(res_empty.returncode, 0)
        self.assertIn("no active wired projects discovered", res_empty.stderr)


if __name__ == "__main__":
    unittest.main()
