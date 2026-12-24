#!/usr/bin/env python3
"""Captures what the real helio says, for the tests of the console.

    python3 tools/console_capture.py --refusals [--helio PATH]   one reply of each way a call can end
    python3 tools/console_capture.py --reads [--helio PATH]      what the console reads, of a store with every case in it

It works on a store of its own in the Windows folder for temporary files and removes it; --reads waits a minute, since
only time makes a job overdue and a session silent. The replies go to refusals.json or reads.json in
console/tests/Heliograph.Console.Tests/Captured, each with its arguments, exit code and text as helio.exe wrote it, only
the times and ids of the run in it. PATH is a helio.exe; without it that of the Windows install.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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

    def run(self, *words: str, body: str = "", store: bool = True, cwd: str | Path = "/mnt/c") -> dict:
        arguments = [*words, "--json"]
        env = {key: value for key, value in os.environ.items() if key not in ("HELIO_AS", "HELIO_SESSION", "HELIO_STORE")}
        ran = subprocess.run([str(self.helio), *arguments, *(["--store", self.name] if store else [])], cwd=cwd, env=env,
                             input=body.encode(), capture_output=True, timeout=LIMIT)
        return {"arguments": arguments, "exit": ran.returncode, "reply": ran.stdout.decode()}


def quoted(text: str) -> str:
    """One word of PowerShell that is this text and nothing else."""
    return "'" + "".join(sign * 2 if sign in "'\u2018\u2019\u201a\u201b" else sign for sign in text) + "'"


@contextlib.contextmanager
def holding(command: list[str]):
    """While this command holds a file: from its word `held` to the end of its input."""
    holder = subprocess.Popen(command, cwd="/", stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    late = threading.Timer(LIMIT, holder.kill)  # its end is the end of the line that is waited for
    late.start()
    try:
        held = holder.stdout.readline().strip() == b"held"
        late.cancel()
        if not held:
            raise SystemExit("console_capture: the message could not be held")
        yield
    finally:
        late.cancel()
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


class Side:
    """A folder whose helio.conf names a lane and falls silent after a minute."""

    def __init__(self, store: Store, lane: str):
        self.store, self.folder = store, store.folder.parent / lane
        self.folder.mkdir()
        (self.folder / "helio.conf").write_text(f"project: demo\nlane: {lane}\nrepository: app\nsilent: 1\n", encoding="utf-8")

    def run(self, session: str, *words: str, body: str = "") -> str:
        """The id in the reply, when there is one."""
        ran = self.store.run(*words, "--session", session, body=body, cwd=self.folder)
        if ran["exit"] != 0:
            raise SystemExit(f"console_capture: helio {words[0]} ended with {ran['exit']}: {ran['reply']}")
        return json.loads(ran["reply"]).get("id", "")


COMMIT = "0123456789abcdef0123456789abcdef01234567"


def reads(store: Store) -> dict[str, dict]:
    store.run("init")
    api, web = Side(store, "api"), Side(store, "web")
    api.run("s1", "hello", "claude")
    web.run("w1", "hello", "codex")
    web.run("w2", "hello", "claude")
    api.run("s1", "working", "src/api")
    web.run("w1", "working", "src/api/page.c")
    done, refused, withdrawn = (api.run("s1", "ask", "demo/web", subject, body=f"{subject}, please.\n") for subject in ("Build the page", "Drop the table", "Look again"))
    released, taken = (api.run("s1", "hand", "demo/web", subject, "--about", "src/web", body="It is yours.\n") for subject in ("The page", "The style"))
    for job in (done, released, taken):
        web.run("w1", "take", job)
    web.run("w1", "landed", done, COMMIT)
    web.run("w1", "done", done, "it is there")
    web.run("w2", "refuse", refused, "it holds data")
    api.run("s1", "withdraw", withdrawn)
    web.run("w1", "release", released)
    web.run("w1", "answer", done, "It is built", body="See \"page\" in C:\\web.\n")
    web.run("w2", "find", "demo/api", "A slow call", "--now", body="It takes 3 s: d\u00e9j\u00e0 vu.\n")
    note = api.run("s1", "tell", "demo/all", "A break at noon", "--whenever", body="Until one.\n")
    for session in ("w1", "w2"):
        web.run(session, "show", note)
    api.run("s1", "ask", "demo/web", "Within a minute", "--due", "1", body="Now.\n")
    api.run("s1", "ask", "demo/web", "Only for you", "--for-session", "w1", body="You know it.\n")
    time.sleep(MINUTE)
    return {"version": store.run("version", store=False), "lanes": store.run("lanes"), "log": store.run("log", "--all"), "feed": store.run("feed")}


MINUTE = 63  # the times of helio are whole seconds


def cases(kept: dict[str, dict]) -> dict[str, bool]:
    """What the replies of the console's reads have to hold, by name, and whether it is there."""
    said = {name: json.loads(kept[name]["reply"]) for name in ("version", "lanes", "log", "feed")}
    messages, changes = said["log"]["messages"], said["feed"]["changes"]
    jobs = [one for one in messages if one["kind"] in ("request", "handoff")]
    steps = [[step["what"] for step in one["steps"]] for one in jobs]
    found = {f"{name} ended well": kept[name]["exit"] == 0 and "error" not in said[name] for name in said}
    found |= {f"a {kind} message": any(one["kind"] == kind for one in messages) for kind in ("request", "handoff", "headsup", "finding", "answer")}
    found |= {f"a {urgency} message": any(one["urgency"] == urgency for one in messages) for urgency in ("now", "next", "whenever")}
    found |= {f"a job {state}": any(one["state"] == state and not one["withdrawn"] for one in jobs) for state in ("open", "taken", "done", "refused")}
    found |= {f"a change {kind}": any(one["kind"] == kind for one in changes) for kind in ("post", "step", "seen", "silent", "working", "overlap")}
    return found | {
        "a version": bool(said["version"]["version"]),
        "a job withdrawn": any(one["withdrawn"] for one in jobs),
        "a job released": ["sent", "taken", "released"] in steps,
        "a landed commit": any(one["landed"] == [COMMIT] and [step["commit"] for step in one["steps"]] == ["", "", COMMIT, ""] for one in jobs),
        "a landed change": [one["payload"]["commit"] for one in changes if one["kind"] == "landed"] == [COMMIT],
        "an overdue job": any(one["overdue"] for one in jobs),
        "a silent taker": any(one["silent"] for one in jobs) and any(one["kind"] == "silent" and not one["payload"]["target"] for one in changes),
        "a silent addressee": any(one["kind"] == "silent" and one["payload"]["target"] for one in changes),
        "two readers of one message": any(len(one["seen_by"]) == 2 for one in messages),
        "a reader still to come": any(one["unread_targets"] for one in messages),
        "a session on windows": any("windows" in one["hosts"] for lane in said["lanes"]["lanes"] for one in lane["sessions"]),
    }


def reads_wrong(kept: dict[str, dict]) -> list[str]:
    """The cases that the replies do not hold."""
    try:
        return [name for name, there in cases(kept).items() if not there]
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        return [f"a reply that can be read ({type(error).__name__}: {error})"]


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--refusals", action="store_true")
    what.add_argument("--reads", action="store_true")
    parser.add_argument("--helio", type=Path)
    given = parser.parse_args(arguments)
    helio = (given.helio or windows_folder("LOCALAPPDATA") / "Heliograph" / "helio.exe").resolve()
    if not helio.is_file():
        print(f"console_capture: there is no {helio}", file=sys.stderr)
        return 2
    scratch = Path(tempfile.mkdtemp(prefix="helio-capture-", dir=windows_folder("TEMP")))
    try:
        store = Store(helio, scratch / "store")
        kept = refusals(store) if given.refusals else reads(store)
    finally:
        shutil.rmtree(scratch)
    if bad := wrong(kept) if given.refusals else reads_wrong(kept):
        print(f"console_capture: helio's replies are not as asked for: {', '.join(bad)}; nothing was written", file=sys.stderr)
        return 1
    CAPTURED.mkdir(parents=True, exist_ok=True)
    target = CAPTURED / ("refusals.json" if given.refusals else "reads.json")
    fresh = target.with_suffix(".tmp")
    try:
        fresh.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        os.replace(fresh, target)
    except OSError as error:
        print(f"console_capture: {target} stays as it was: {error}", file=sys.stderr)
        return 1
    finally:
        fresh.unlink(missing_ok=True)
    print(f"captured: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
