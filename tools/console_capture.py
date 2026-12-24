#!/usr/bin/env python3
"""Captures what the real helio says, for the tests of the console.

    python3 tools/console_capture.py --refusals [--helio PATH]   one reply of each way a call can end

It works on a store of its own in the Windows folder for temporary files and removes it. The replies go to
console/tests/Heliograph.Console.Tests/Captured/refusals.json, each with its arguments, exit code and text as helio.exe
wrote it, only the times and ids of the run in it. PATH is a helio.exe; without it that of the Windows install.
"""
from __future__ import annotations

import argparse
import json
import contextlib
import os
import select
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPTURED = ROOT / "console" / "tests" / "Heliograph.Console.Tests" / "Captured"
LIMIT = 60
# Opens a file so that nobody else can, says so, and lets go when its input ends.
HOLD = "$f=[IO.File]::Open($args[0],'Open','Read','None'); [Console]::Out.WriteLine('held'); [void][Console]::In.ReadLine(); $f.Dispose()"


def said(command: list[str]) -> str:
    return subprocess.run(command, cwd="/mnt/c", capture_output=True, text=True, timeout=LIMIT, check=True).stdout.strip()


def windows_folder(name: str) -> Path:
    return Path(said(["wslpath", "-u", said(["powershell.exe", "-NoProfile", "-Command", f"[Console]::Out.Write($env:{name})"])]))


def windows(path: Path) -> str:
    return said(["wslpath", "-w", str(path)])


class Store:
    def __init__(self, helio: Path, folder: Path):
        self.helio, self.folder = helio, folder
        folder.mkdir()  # wslpath names only what is there
        self.name = windows(folder)

    def run(self, *words: str, body: str = "", store: bool = True) -> dict:
        arguments = [*words, "--json"]
        env = {key: value for key, value in os.environ.items() if key not in ("HELIO_AS", "HELIO_SESSION", "HELIO_STORE")}
        ran = subprocess.run([str(self.helio), *arguments, *(["--store", self.name] if store else [])], cwd="/mnt/c", env=env,
                             input=body.encode(), capture_output=True, timeout=LIMIT)
        return {"arguments": arguments, "exit": ran.returncode, "reply": ran.stdout.decode()}


def quoted(text: str) -> str:
    """One word of PowerShell that is this text and nothing else."""
    return "'" + "".join(sign * 2 if sign in "'\u2018\u2019\u201a\u201b" else sign for sign in text) + "'"


@contextlib.contextmanager
def holding(command: list[str]):
    """While this command holds a file: from its word `held` to the end of its input."""
    holder = subprocess.Popen(command, cwd="/", stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        if not select.select([holder.stdout], [], [], LIMIT)[0] or holder.stdout.readline().strip() != b"held":
            raise SystemExit("console_capture: the message could not be held")
        yield
    finally:
        try:
            holder.communicate(timeout=LIMIT)
        except subprocess.TimeoutExpired:
            holder.kill()
            holder.communicate()


def refusals(store: Store) -> dict[str, dict]:
    kept = {"ok": store.run("version", store=False)}
    store.run("init")
    kept["nothing"] = store.run("inbox", "--as", "demo/web")
    store.run("tell", "demo/web", "A subject", "--as", "demo/api", body="A body.\n")
    kept["refused"] = store.run("show", "0")
    post, = (store.folder / "messages").glob("*.post")
    whole = post.read_bytes()
    with holding(["powershell.exe", "-NoProfile", "-Command", f"& {{{HOLD}}} {quoted(windows(post))}"]):
        kept["held"] = store.run("lanes")
    post.write_bytes(b"broken")
    kept["damaged"] = store.run("lanes")
    post.write_bytes(whole)
    return kept


HELD = "a store folder is held by another program; try again"
# The exit of each ending, and what its reply has to say: held and damaged both end with 3, and a refusal looks like another.
ENDINGS = {
    "ok": (0, lambda reply: "error" not in reply and reply["version"] and reply["wiring"]),
    "nothing": (1, lambda reply: "error" not in reply and reply["messages"] == []),
    "refused": (2, lambda reply: reply["code"] == 2 and reply["error"].startswith("say who you are")),
    "damaged": (3, lambda reply: reply["code"] == 3 and reply["damaged"] is True and reply["error"] != HELD and len(reply["lanes"]) == 2),
    "held": (3, lambda reply: reply["code"] == 3 and reply["held"] is True and reply["error"] == HELD and len(reply["lanes"]) == 2),
}


def wrong(kept: dict[str, dict]) -> list[str]:
    """The endings that are not what their name says."""
    def errs(reply: dict) -> bool:
        return isinstance(reply["error"], str) and reply["error"] != ""

    found = []
    for name, (code, says) in ENDINGS.items():
        try:
            right = kept[name]["exit"] == code and says(reply := json.loads(kept[name]["reply"])) and (code < 2 or errs(reply))
        except (AttributeError, KeyError, TypeError, ValueError):
            right = False
        if not right:
            found.append(name)
    return found


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--refusals", action="store_true", required=True)
    parser.add_argument("--helio", type=Path)
    given = parser.parse_args(arguments)
    helio = (given.helio or windows_folder("LOCALAPPDATA") / "Heliograph" / "helio.exe").resolve()
    if not helio.is_file():
        print(f"console_capture: there is no {helio}", file=sys.stderr)
        return 2
    scratch = Path(tempfile.mkdtemp(prefix="helio-capture-", dir=windows_folder("TEMP")))
    try:
        kept = refusals(Store(helio, scratch / "store"))
    finally:
        shutil.rmtree(scratch)
    if bad := wrong(kept):
        print(f"console_capture: helio did not end as asked for {', '.join(bad)}; nothing was written", file=sys.stderr)
        return 1
    CAPTURED.mkdir(parents=True, exist_ok=True)
    target = CAPTURED / "refusals.json"
    fresh = target.with_suffix(".tmp")
    fresh.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(fresh, target)
    print(f"captured: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
