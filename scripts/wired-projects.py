#!/usr/bin/env python3
"""Verify that every wired project runs the installed Heliograph hook and sees stale-first, oldest-first order."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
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

STORE_TAMPER_RE = re.compile(
    r"(?:^|[\s;&|])(?:HELIO_STORE=|HELIO_DEFAULT_STORE=|--store(?:=|\s)|unset\s+[^;&|]*HELIO_(?:DEFAULT_)?STORE\b|env\s+[^;&|]*-u\s+HELIO_(?:DEFAULT_)?STORE\b)"
)
HELIO_HOOK_RE = re.compile(r"""helio["']?\s+hook\s+claude(?:\s|$|[;&|])""")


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


def run_in_pgrp(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    timeout: float = 15.0,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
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
                cmd = item.get("command")
                if item.get("type") == "command" and not isinstance(cmd, str):
                    return [], [], settings_env, f"malformed hooks.{event} command: expected string"
                if not isinstance(cmd, str):
                    continue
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


def resolve_hook_executable(cmd: str | None, project_dir: Path, env: dict[str, str]) -> tuple[str | None, dict[str, str], str | None]:
    probe_env = env.copy()
    if cmd is None:
        exe = shutil.which("helio", path=probe_env.get("PATH"))
        return exe, probe_env, (None if exe else "helio executable not found on PATH")

    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError as exc:
        return None, probe_env, f"cannot parse hook command: {exc}"

    segments: list[list[str]] = []
    cur: list[str] = []
    for tok in tokens:
        if tok in (";", "&&", "||", "|"):
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(tok)
    if cur:
        segments.append(cur)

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
        if len(rest) >= 3 and rest[1] == "hook" and rest[2] == "claude":
            exe_tok = _expand_vars(rest[0], project_dir, seg_env)
            if os.path.basename(exe_tok) != "helio":
                return None, seg_env, "cannot establish helio executable identity"
            if "/" in exe_tok:
                resolved = str((project_dir / exe_tok).resolve()) if not Path(exe_tok).is_absolute() else exe_tok
                if not Path(resolved).is_file():
                    return None, seg_env, f"helio executable missing: {resolved}"
                return resolved, seg_env, None
            exe = shutil.which(exe_tok, path=seg_env.get("PATH"))
            return exe, seg_env, (None if exe else "helio executable not found in hook PATH")
        if len(rest) >= 2 and os.path.basename(rest[0]).startswith("python") and rest[1].endswith("heliograph_inbox.py"):
            script_path = Path(_expand_vars(rest[1], project_dir, seg_env))
            if not script_path.is_absolute():
                script_path = (project_dir / script_path).resolve()
            if not script_path.is_file():
                return None, seg_env, "heliograph_inbox.py script missing"
            exe = shutil.which("helio", path=seg_env.get("PATH"))
            return exe, seg_env, (None if exe else "helio executable not found in hook PATH")

    return None, probe_env, "cannot establish helio executable identity"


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

    for reg in helio_hooks:
        if STORE_TAMPER_RE.search(reg.command):
            return ProjectResult(
                str(project_dir), wired, event_names, "null", "FAIL",
                f"hook {reg.event} redirects or clears store",
            )

    with tempfile.TemporaryDirectory(prefix="helio-wired-probe-") as tmp:
        store_dir = Path(tmp) / "store"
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
        for event, cmd in invocations:
            exe, hook_env, exe_err = resolve_hook_executable(cmd, project_dir, env)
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
            try:
                if cmd is not None:
                    proc = run_in_pgrp(["sh", "-c", cmd], cwd=project_dir, env=env, input_text=payload, timeout=15.0)
                else:
                    proc = run_in_pgrp([exe, "hook", "claude"], cwd=project_dir, env=hook_env, input_text=payload, timeout=15.0)
            except subprocess.TimeoutExpired:
                return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", f"{event}: hook timed out")
            except (OSError, subprocess.SubprocessError) as exc:
                return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", f"{event}: hook failed: {exc}")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roots", nargs="+", type=Path, default=DEFAULT_ROOTS, help="Root folders to scan")
    parser.add_argument("--expected-version", default=EXPECTED_VERSION, help="Expected `helio version` output")
    parser.add_argument("--helio", default=None, help="Path to helio binary used to seed scratch stores")
    parser.add_argument("--report", type=Path, default=None, help="Optional Markdown report path")
    args = parser.parse_args(argv)

    seed_helio = args.helio or shutil.which("helio")
    if not seed_helio:
        print("wired-projects: helio not found on PATH", file=sys.stderr)
        return 1

    results, _ = discover_and_probe(args.roots, seed_helio, args.expected_version)
    active = [r for r in results if r.status == "ok"]
    deferred = [r for r in results if r.status == "deferred-to-s34"]
    failed = [r for r in results if not r.ok]

    for r in results:
        suffix = f" ({r.detail})" if r.detail else ""
        print(f"{r.path} | wired={r.wired} | events={r.events} | version={r.version} | order={r.status}{suffix}")

    if args.report:
        home_str = str(Path.home())
        lines = [
            "# Wired projects rollout verification",
            "",
            f"- Expected version: `{args.expected_version}`",
            f"- Totals: {len(results)} checked ({len(active)} passed, {len(deferred)} deferred to §34, {len(failed)} failed).",
            "",
            "| Project | Wired | Events | Version | Result |",
            "|---|---|---|---|---|",
        ]
        for r in results:
            disp = "~" + r.path[len(home_str):] if r.path.startswith(home_str + "/") else r.path
            res = r.status if not r.detail else f"{r.status}: {r.detail}"
            lines.append(f"| `{disp}` | {r.wired} | {r.events} | `{r.version}` | {res} |")
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if not active and not failed:
        print("wired-projects: no active wired projects discovered", file=sys.stderr)
        return 1

    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
