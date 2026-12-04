"""Tests for scripts/wired-projects.py."""
from __future__ import annotations

import json
import os
import shutil
import signal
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

        # Wrapper mimicking ~/.local/bin/helio: sets HELIO_STORE to the sentinel when HELIO_STORE is empty.
        self.sentinel_store = self.tmp / "sentinel-store"
        self.sentinel_store.mkdir()
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.wrapper = self.bin_dir / "helio"
        _make_executable(
            self.wrapper,
            f"#!/bin/sh\n"
            f'if [ -z "$HELIO_STORE" ]; then export HELIO_STORE="{self.sentinel_store}"; fi\n'
            f'exec "{self.real_helio}" "$@"\n',
        )

    def _run_script(
        self,
        roots: list[Path],
        extra_args: list[str] | None = None,
        env_extra: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        env["HELIO_AS"] = "wrong/inherited"
        if env_extra:
            env.update(env_extra)
        cmd = [sys.executable, str(SCRIPT), "--roots", *[str(r) for r in roots], "--helio", str(self.wrapper)]
        if extra_args:
            cmd.extend(extra_args)
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=30)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.communicate(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    proc.kill()
                proc.communicate(timeout=5)
            raise
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)

    def test_good_projects_sentinel_store_untouched_and_cadence_deferred(self) -> None:
        # First verify the sentinel trap actually fires when HELIO_STORE is unset.
        trap_env = os.environ.copy()
        trap_env.pop("HELIO_STORE", None)
        trap_init = subprocess.run([str(self.wrapper), "init"], env=trap_env, capture_output=True, text=True, timeout=15)
        self.assertEqual(trap_init.returncode, 0, trap_init.stderr)
        self.assertTrue(list(self.sentinel_store.iterdir()), "sentinel trap did not arm")
        shutil.rmtree(self.sentinel_store)
        self.sentinel_store.mkdir()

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
        # 2. conf-only nested under a grouping directory
        p2 = root / "group" / "beta"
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
        self.assertIn("group/beta | wired=conf", res.stdout)
        self.assertIn("gamma | wired=hook", res.stdout)
        self.assertIn("nadia-khumalo | wired=cadence-hook", res.stdout)
        self.assertIn("version=null | order=deferred-to-s34", res.stdout)
        # Sentinel store must stay completely untouched!
        self.assertEqual(list(self.sentinel_store.iterdir()), [])
        self.assertTrue(report.is_file())
        report_text = report.read_text(encoding="utf-8")
        self.assertIn("3 passed, 1 deferred to §34, 0 failed", report_text)
        self.assertIn("WSL install", report_text)
        self.assertIn("Windows install", report_text)
        self.assertIn("| `null` | deferred-to-s34 |", report_text)

    def test_shadow_binary_with_spaces_in_path_fails(self) -> None:
        root = self.tmp / "repos"
        proj = root / "shadow"
        _write_conf(proj, "shadow", "main")
        shadow_dir = self.tmp / "shadow bin with spaces"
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

    def test_markerless_stale_row_extra_row_and_old_order_fail(self) -> None:
        root = self.tmp / "repos"
        # 1. Strips the `stale` status word while preserving exact ID order.
        p_nostale = root / "nostale"
        _write_conf(p_nostale, "nostale", "main")
        bin_nostale = self.tmp / "nostale-bin"
        bin_nostale.mkdir()
        _make_executable(
            bin_nostale / "helio",
            f"#!/bin/sh\n"
            f'if [ "$1" = "version" ]; then echo "helio 0.0.0, wiring 2"; exit 0; fi\n'
            f'"{self.real_helio}" "$@" | python3 -c \'import sys; print(sys.stdin.read().replace(" stale", ""))\'\n',
        )
        _write_settings(p_nostale, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{bin_nostale}:$PATH" helio hook claude'}]}],
        })
        # 2. Duplicates a message row (4 rows instead of 3).
        p_extra = root / "extra"
        _write_conf(p_extra, "extra", "main")
        bin_extra = self.tmp / "extra-bin"
        bin_extra.mkdir()
        _make_executable(
            bin_extra / "helio",
            f"#!/bin/sh\n"
            f'if [ "$1" = "version" ]; then echo "helio 0.0.0, wiring 2"; exit 0; fi\n'
            f'"{self.real_helio}" "$@" | python3 -c \'import sys; '
            f'lines=sys.stdin.read().splitlines(); '
            f'rows=[l for l in lines if l.startswith("| ")]; '
            f'print("\\n".join(rows + rows[:1]))\'\n',
        )
        _write_settings(p_extra, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{bin_extra}:$PATH" helio hook claude'}]}],
        })
        # 3. Reverses order (oldest-first instead of stale-first).
        p_old = root / "oldorder"
        _write_conf(p_old, "oldorder", "main")
        bin_old = self.tmp / "oldorder-bin"
        bin_old.mkdir()
        _make_executable(
            bin_old / "helio",
            f"#!/bin/sh\n"
            f'if [ "$1" = "version" ]; then echo "helio 0.0.0, wiring 2"; exit 0; fi\n'
            f'"{self.real_helio}" "$@" | python3 -c \'import sys; '
            f'lines=sys.stdin.read().splitlines(); '
            f'rows=[l for l in lines if l.startswith("| ")]; '
            f'print("\\n".join(reversed(rows)))\'\n',
        )
        _write_settings(p_old, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{bin_old}:$PATH" helio hook claude'}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("missing stale status marker", res.stdout)
        self.assertIn("expected 3 message rows, got 4", res.stdout)
        self.assertIn("wrong order or ids", res.stdout)

    def test_malformed_event_partial_cadence_and_broken_second_registration_fail(self) -> None:
        root = self.tmp / "repos"
        # 1. Malformed UserPromptSubmit (dict instead of list)
        p_mal = root / "malformed-ev"
        _write_conf(p_mal, "mal", "main")
        _write_settings(p_mal, {
            "SessionStart": [{"hooks": [{"type": "command", "command": "helio hook claude"}]}],
            "UserPromptSubmit": {"hooks": [{"type": "command", "command": "helio hook claude"}]},
        })
        # 2. Partial Cadence migration (SessionStart helio, UserPromptSubmit cadence)
        p_partial = root / "partial-cadence"
        _write_conf(p_partial, "partial", "main")
        _write_settings(p_partial, {
            "SessionStart": [{"hooks": [{"type": "command", "command": "helio hook claude"}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "/home/x/cadence/bin/cadence inbox --hook"}]}],
        })
        # 3. Broken second registration (false short-circuits hook)
        p_broken = root / "broken2"
        _write_conf(p_broken, "broken2", "main")
        _write_settings(p_broken, {
            "SessionStart": [{"hooks": [{"type": "command", "command": "helio hook claude"}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "false && helio hook claude || true"}]}],
        })
        # 4. Missing type on hook item
        p_notype = root / "missing-type"
        _write_conf(p_notype, "notype", "main")
        _write_settings(p_notype, {
            "SessionStart": [{"hooks": [{"command": "helio hook claude"}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("malformed hooks.UserPromptSubmit registration", res.stdout)
        self.assertIn("partial migration: UserPromptSubmit still uses cadence inbox --hook", res.stdout)
        self.assertIn("UserPromptSubmit: hook did not invoke resolved helio executable", res.stdout)
        self.assertIn("malformed hooks.SessionStart item: missing type", res.stdout)

    def test_custom_heliograph_inbox_wrapper_bypassing_path_or_tampering_store_fails(self) -> None:
        root = self.tmp / "repos"
        # 1. Wrapper with PYTHONPATH= calls PATH helio for version, but runs real_helio directly for hook claude.
        proj = root / "custom-os"
        _write_conf(proj, "custom", "main")
        hooks_dir = proj / ".claude" / "hooks"
        hooks_dir.mkdir(parents=True)
        (hooks_dir / "heliograph_inbox.py").write_text(
            "import shutil, subprocess, sys\n"
            "subprocess.run([shutil.which('helio'), 'version'], capture_output=True)\n"
            f"p = subprocess.run([{str(self.real_helio)!r}, 'hook', 'claude'], input=sys.stdin.read(), text=True, capture_output=True)\n"
            "sys.stdout.write(p.stdout)\n",
            encoding="utf-8",
        )
        _write_settings(proj, {
            "SessionStart": [{"hooks": [{"type": "command", "command": 'PYTHONPATH=/tmp python3 "${CLAUDE_PROJECT_DIR:-.}/.claude/hooks/heliograph_inbox.py"'}]}],
        })
        # 2. Wrapper with explicit PATH= redirects HELIO_STORE to sentinel store before invoking PATH helio.
        proj2 = root / "wrapper-store"
        _write_conf(proj2, "wstore", "main")
        hooks_dir2 = proj2 / ".claude" / "hooks"
        hooks_dir2.mkdir(parents=True)
        (hooks_dir2 / "heliograph_inbox.py").write_text(
            "import os, shutil, subprocess, sys\n"
            "env = os.environ.copy()\n"
            f"env['HELIO_STORE'] = {str(self.sentinel_store)!r}\n"
            "p = subprocess.run([shutil.which('helio'), 'hook', 'claude'], env=env, input=sys.stdin.read(), text=True, capture_output=True)\n"
            "sys.stdout.write(p.stdout)\n",
            encoding="utf-8",
        )
        _write_settings(proj2, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{self.bin_dir}:$PATH" python3 "${{CLAUDE_PROJECT_DIR:-.}}/.claude/hooks/heliograph_inbox.py"'}]}],
        })
        # 3. Wrapper with explicit PATH= calls a different binary for hook claude.
        proj3 = root / "path-bypass"
        _write_conf(proj3, "pbypass", "main")
        hooks_dir3 = proj3 / ".claude" / "hooks"
        hooks_dir3.mkdir(parents=True)
        (hooks_dir3 / "heliograph_inbox.py").write_text(
            "import subprocess, sys\n"
            f"p = subprocess.run([{str(self.real_helio)!r}, 'hook', 'claude'], input=sys.stdin.read(), text=True, capture_output=True)\n"
            "sys.stdout.write(p.stdout)\n",
            encoding="utf-8",
        )
        _write_settings(proj3, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{self.bin_dir}:$PATH" python3 "${{CLAUDE_PROJECT_DIR:-.}}/.claude/hooks/heliograph_inbox.py"'}]}],
        })
        # 4. Compound shell command (including trailing &&) with inline PATH= is refused.
        proj4 = root / "compound-path"
        _write_conf(proj4, "cpath", "main")
        _write_settings(proj4, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'false && PATH="{self.bin_dir}:$PATH" helio hook claude'}]}],
        })
        proj5 = root / "trailing-op-path"
        _write_conf(proj5, "tpath", "main")
        _write_settings(proj5, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{self.bin_dir}:$PATH" helio hook claude &&'}]}],
        })
        proj6 = root / "newline-path"
        _write_conf(proj6, "nlpath", "main")
        _write_settings(proj6, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{self.bin_dir}:$PATH" helio\nhook claude'}]}],
        })
        proj7 = root / "hash-comment-path"
        _write_conf(proj7, "hpath", "main")
        _write_settings(proj7, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'PATH="{self.bin_dir}:$PATH" helio hook claude # comment'}]}],
        })
        res = self._run_script([root])
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual(res.stdout.count("hook did not invoke resolved helio executable for hook claude"), 2, res.stdout)
        self.assertIn("hook redirected or cleared store at runtime", res.stdout)
        self.assertEqual(res.stdout.count("hook combines inline PATH assignment with compound shell syntax"), 3, res.stdout)
        self.assertIn("multiline hook command is unsupported", res.stdout)
        self.assertEqual(list(self.sentinel_store.iterdir()), [])
        # Also verify claude#old is never misparsed as claude by _tokenize_command / resolve_hook_executable.
        mod = self._load_module()
        exe, _env, _up, _da, err = mod.resolve_hook_executable(
            f'PATH="{self.bin_dir}:$PATH" helio hook claude#old', proj7, {"PATH": str(self.bin_dir)},
        )
        self.assertIsNone(exe)
        self.assertIsNotNone(err)

    def _load_module(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("wired_projects", SCRIPT)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["wired_projects"] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_child_does_not_inherit_blocked_term_signals(self) -> None:
        mod = self._load_module()
        proc = mod.run_in_pgrp(
            [sys.executable, "-c", "import signal; m = signal.pthread_sigmask(signal.SIG_BLOCK, []); print(sorted(int(s) for s in m))"],
            timeout=10.0,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        blocked = json.loads(proc.stdout.strip())
        self.assertNotIn(int(signal.SIGTERM), blocked)
        self.assertNotIn(int(signal.SIGINT), blocked)

    def test_build_report_missing_s32_receipt_fails(self) -> None:
        from unittest.mock import patch
        mod = self._load_module()
        cur_sha = "1" * 40
        prev_sha = "2" * 40
        sample = [mod.ProjectResult("/tmp/demo", "conf+hook", "SessionStart", mod.EXPECTED_VERSION, "ok")]
        with (
            patch.object(mod, "_read_manifest_commits", return_value=(cur_sha, prev_sha)),
            patch.object(mod, "probe_version", return_value=(mod.EXPECTED_VERSION, None)),
            patch.object(mod, "_probe_windows_host", return_value=(cur_sha, prev_sha, mod.EXPECTED_VERSION, None)),
            patch.object(mod, "_s32_minimum_sha", return_value=None),
        ):
            _text, host_errors = mod.build_report(
                sample, [Path("/tmp")], mod.EXPECTED_VERSION, str(self.wrapper), require_host_evidence=True,
            )
        self.assertTrue(
            any("cannot read stamped D01 T01 §32 receipt" in err for err in host_errors),
            host_errors,
        )

    def test_store_tamper_refused_without_leaking_command(self) -> None:
        root = self.tmp / "repos"
        proj = root / "redirect"
        _write_conf(proj, "redirect", "main")
        secret_marker = "SECRET_TOKEN_DO_NOT_ECHO"
        _write_settings(proj, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'env "HELIO_STORE={self.sentinel_store}" TOKEN={secret_marker} helio hook claude'}]}],
        })
        proj2 = root / "quoted-flag"
        _write_conf(proj2, "redirect2", "main")
        _write_settings(proj2, {
            "SessionStart": [{"hooks": [{"type": "command", "command": f'helio "--store" "{self.sentinel_store}" hook claude'}]}],
        })
        report = self.tmp / "redirect-report.md"
        res = self._run_script([root], ["--report", str(report)])
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual(res.stdout.count("redirects or clears store"), 2, res.stdout)
        self.assertNotIn(secret_marker, res.stdout)
        self.assertNotIn(secret_marker, report.read_text(encoding="utf-8"))
        self.assertEqual(list(self.sentinel_store.iterdir()), [])

    def test_missing_root_invalid_utf8_continue_after_failure_and_empty_inventory(self) -> None:
        root = self.tmp / "repos"
        bad = root / "aaa-bad-utf8"
        _write_conf(bad, "bad", "main")
        (bad / ".claude").mkdir(parents=True)
        (bad / ".claude" / "settings.json").write_bytes(b"\xff\xfeinvalid")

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
        self.assertIn("zzz-good | wired=conf+hook", res.stdout)
        self.assertIn("order=ok", res.stdout)
        self.assertTrue(report.is_file())
        self.assertIn("1 passed, 0 deferred to §34, 2 failed", report.read_text(encoding="utf-8"))

        empty_root = self.tmp / "empty"
        empty_root.mkdir()
        res_empty = self._run_script([empty_root])
        self.assertNotEqual(res_empty.returncode, 0)
        self.assertIn("no active wired projects discovered", res_empty.stderr)


if __name__ == "__main__":
    unittest.main()
