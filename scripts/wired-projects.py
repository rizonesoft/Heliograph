#!/usr/bin/env python3
"""Verify that every wired project runs the installed Heliograph hook and sees stale-first, oldest-first order."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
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

STORE_REDIRECT_RE = re.compile(r"(?:^|[\s;&|])(?:HELIO_STORE=|HELIO_DEFAULT_STORE=|--store(?:=|\s))")
HELIO_HOOK_RE = re.compile(r"""helio["']?\s+hook\s+claude""")
HELIO_EXEC_RE = re.compile(r"""(?:^|[\s;&|])(?:timeout\s+\S+\s+)?(["']?)([^\s"'&|;]*helio)\1(?=\s+hook\s+claude(?:\s|$|[;&|]))""")
PATH_ASSIGN_RE = re.compile(r"""(?:^|[\s;&|])PATH=(?:"([^"]*)"|'([^']*)'|([^\s;&|]+))""")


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


def parse_helio_conf(conf_path: Path) -> tuple[str | None, str | None]:
    project = None
    lane = None
    for raw in conf_path.read_text(encoding="utf-8", errors="replace").splitlines():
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
    return None, f"helio.conf missing project/lane in {conf_path}"


def extract_hooks(settings_path: Path) -> tuple[list[HookRegistration], list[HookRegistration], dict[str, str], str | None]:
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [], [], {}, f"malformed or unreadable settings.json: {exc}"
    if not isinstance(data, dict):
        return [], [], {}, "settings.json root is not an object"
    raw_env = data.get("env")
    settings_env: dict[str, str] = {}
    if isinstance(raw_env, dict):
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
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            subhooks = entry.get("hooks")
            if not isinstance(subhooks, list):
                continue
            for item in subhooks:
                if not isinstance(item, dict):
                    continue
                cmd = item.get("command")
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


def resolve_hook_helio_version(cmd: str | None, project_dir: Path, env: dict[str, str]) -> tuple[str, str | None]:
    probe_env = env.copy()
    if cmd:
        path_match = PATH_ASSIGN_RE.search(cmd)
        if path_match:
            raw_path = path_match.group(1) or path_match.group(2) or path_match.group(3) or ""
            expanded = raw_path.replace("$PATH", probe_env.get("PATH", "")).replace("${PATH}", probe_env.get("PATH", ""))
            probe_env["PATH"] = expanded

        exec_match = HELIO_EXEC_RE.search(cmd)
        if exec_match:
            token = exec_match.group(2)
            token = token.replace("${CLAUDE_PROJECT_DIR:-.}", str(project_dir))
            token = token.replace("$CLAUDE_PROJECT_DIR", str(project_dir))
            if "/" in token:
                exe = str((project_dir / token).resolve()) if not Path(token).is_absolute() else token
            else:
                exe = shutil.which(token, path=probe_env.get("PATH"))
        else:
            exe = shutil.which("helio", path=probe_env.get("PATH"))
    else:
        exe = shutil.which("helio", path=probe_env.get("PATH"))

    if not exe:
        return "", "helio executable not found in hook PATH"
    try:
        proc = subprocess.run(
            [exe, "version"],
            cwd=str(project_dir),
            env=probe_env,
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return "", f"helio version failed for {exe}: {exc}"
    out = proc.stdout.strip()
    if proc.returncode != 0:
        err = proc.stderr.strip() or f"exit {proc.returncode}"
        return out, f"{exe} version exited {proc.returncode}: {err}"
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


def seed_scratch_store(seed_helio: str, store_dir: Path, target_lane: str, env: dict[str, str]) -> tuple[tuple[str, str, str] | None, str | None]:
    init_p = subprocess.run(
        [seed_helio, "init"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        stdin=subprocess.DEVNULL,
    )
    if init_p.returncode != 0:
        return None, f"seed init failed ({init_p.returncode}): {init_p.stderr.strip()}"

    def send(args: list[str], body: str) -> tuple[str | None, str | None]:
        proc = subprocess.run(
            [seed_helio, *args, "--as", "probe/sender"],
            input=body,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return None, f"seed {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}"
        mid = proc.stdout.strip()
        if not mid:
            return None, f"seed {' '.join(args)} returned empty id"
        return mid, None

    fresh1, err = send(["tell", target_lane, "probe older fresh"], "older fresh body\n")
    if err or not fresh1:
        return None, err
    time.sleep(0.002)
    stale, err = send(["ask", target_lane, "probe overdue stale", "--due", "0"], "overdue stale body\n")
    if err or not stale:
        return None, err
    time.sleep(0.002)
    fresh2, err = send(["tell", target_lane, "probe newer fresh"], "newer fresh body\n")
    if err or not fresh2:
        return None, err
    return (fresh1, stale, fresh2), None


def verify_hook_output(stdout: str, fresh1: str, stale: str, fresh2: str) -> str | None:
    context = extract_context(stdout)
    if not context.strip():
        return "empty hook output"
    lines = context.splitlines()
    positions: dict[str, tuple[int, str]] = {}
    for idx, line in enumerate(lines):
        for mid in (stale, fresh1, fresh2):
            if mid in line and mid not in positions:
                positions[mid] = (idx, line)
    missing = [mid for mid in (stale, fresh1, fresh2) if mid not in positions]
    if missing:
        return f"missing seeded id(s): {', '.join(missing)}"
    pos_stale, line_stale = positions[stale]
    pos_fresh1, line_fresh1 = positions[fresh1]
    pos_fresh2, line_fresh2 = positions[fresh2]
    if not (pos_stale < pos_fresh1 < pos_fresh2):
        return f"wrong order (stale@{pos_stale}, fresh1@{pos_fresh1}, fresh2@{pos_fresh2})"
    if "stale" not in line_stale.lower():
        return f"stale row missing stale marker: {line_stale.strip()}"
    if "stale" in line_fresh1.lower() or "stale" in line_fresh2.lower():
        return "fresh row unexpectedly marked stale"
    return None


def probe_project(
    project_dir: Path,
    has_conf: bool,
    helio_hooks: list[HookRegistration],
    settings_env: dict[str, str],
    seed_helio: str,
    expected_version: str,
) -> ProjectResult:
    wired = "conf+hook" if (has_conf and helio_hooks) else ("hook" if helio_hooks else "conf")
    event_names = ",".join(h.event for h in helio_hooks) if helio_hooks else "conf-default"

    target_lane: str | None = None
    if has_conf:
        target_lane, conf_err = parse_helio_conf(project_dir / "helio.conf")
        if conf_err or not target_lane:
            return ProjectResult(str(project_dir), wired, event_names, "", "FAIL", conf_err or "invalid helio.conf")
    elif settings_env.get("HELIO_AS"):
        target_lane = settings_env["HELIO_AS"]
    else:
        return ProjectResult(str(project_dir), wired, event_names, "", "FAIL", "hook without helio.conf or env.HELIO_AS")

    for reg in helio_hooks:
        if STORE_REDIRECT_RE.search(reg.command):
            return ProjectResult(
                str(project_dir), wired, event_names, "", "FAIL",
                f"hook {reg.event} redirects store: {reg.command}",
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
        seeded, seed_err = seed_scratch_store(seed_helio, store_dir, target_lane, env)
        if seed_err or not seeded:
            return ProjectResult(str(project_dir), wired, event_names, "", "FAIL", seed_err or "seed failed")
        fresh1, stale, fresh2 = seeded

        invocations: list[tuple[str, str | None]] = (
            [(reg.event, reg.command) for reg in helio_hooks]
            if helio_hooks
            else [("SessionStart", None)]
        )
        seen_versions: list[str] = []
        for event, cmd in invocations:
            ver, ver_err = resolve_hook_helio_version(cmd, project_dir, env)
            if ver_err:
                return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", f"{event}: {ver_err}")
            if ver != expected_version:
                return ProjectResult(
                    str(project_dir), wired, event_names, ver, "FAIL",
                    f"{event}: version mismatch (got {ver!r}, expected {expected_version!r})",
                )
            seen_versions.append(ver)

            payload = json.dumps({
                "hook_event_name": event,
                "session_id": f"wired-probe-{event}",
                "cwd": str(project_dir),
            })
            if cmd is not None:
                proc = subprocess.run(
                    ["sh", "-c", cmd],
                    input=payload,
                    cwd=str(project_dir),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
            else:
                exe = shutil.which("helio", path=env.get("PATH"))
                if not exe:
                    return ProjectResult(str(project_dir), wired, event_names, ver, "FAIL", "helio not on PATH")
                proc = subprocess.run(
                    [exe, "hook", "claude"],
                    input=payload,
                    cwd=str(project_dir),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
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


def discover_and_probe(roots: list[Path], seed_helio: str, expected_version: str) -> tuple[list[ProjectResult], int]:
    results: list[ProjectResult] = []
    seen_dirs: set[Path] = set()
    root_errors = 0

    for root in roots:
        if not root.exists() or not root.is_dir():
            results.append(ProjectResult(str(root), "root", "-", "", "FAIL", "requested root missing or unreadable"))
            root_errors += 1
            continue
        try:
            children = sorted(p for p in root.iterdir() if p.is_dir())
        except OSError as exc:
            results.append(ProjectResult(str(root), "root", "-", "", "FAIL", f"cannot list root: {exc}"))
            root_errors += 1
            continue

        candidates: list[Path] = []
        if (root / "helio.conf").is_file() or (root / ".claude" / "settings.json").is_file():
            candidates.append(root)
        if (root / "agents").is_dir():
            try:
                candidates.extend(sorted(p for p in (root / "agents").iterdir() if p.is_dir()))
            except OSError as exc:
                results.append(ProjectResult(str(root / "agents"), "root", "-", "", "FAIL", f"cannot list agents: {exc}"))
                root_errors += 1
        candidates.extend(children)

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
                    results.append(ProjectResult(str(folder), "settings", "-", "", "FAIL", parse_err))
                    continue
            if has_conf or helio_hooks:
                results.append(probe_project(folder, has_conf, helio_hooks, settings_env, seed_helio, expected_version))
            elif cadence_hooks:
                ev = ",".join(h.event for h in cadence_hooks)
                results.append(ProjectResult(str(folder), "cadence-hook", ev, "-", "deferred-to-s34"))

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
        print(f"{r.path} | wired={r.wired} | events={r.events} | version={r.version or '-'} | order={r.status}{suffix}")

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
            lines.append(f"| `{disp}` | {r.wired} | {r.events} | `{r.version or '-'}` | {res} |")
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if not active and not failed:
        print("wired-projects: no active wired projects discovered", file=sys.stderr)
        return 1

    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
