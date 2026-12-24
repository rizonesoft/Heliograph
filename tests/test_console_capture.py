"""D02 T01 §7 and §8: a captured reply is what its name says, or the old capture stays."""
import copy
import io
import json
import re
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import console_capture  # noqa: E402


class ConsoleCapture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.kept = json.loads((console_capture.CAPTURED / "refusals.json").read_text(encoding="utf-8"))
        self.reads = json.loads((console_capture.CAPTURED / "reads.json").read_text(encoding="utf-8"))
        (self.root / "helio.exe").touch()
        (self.root / "temp").mkdir()

    def capture(self, kept, what="refusals"):
        """The tool with these replies in place of helio's: its exit, its words and what stands in the file."""
        said, target = io.StringIO(), self.root / "captured" / f"{what}.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text("before", encoding="utf-8")
        with mock.patch.object(console_capture, "CAPTURED", target.parent), mock.patch.object(console_capture, "windows_folder", lambda name: self.root / "temp"), \
                mock.patch.object(console_capture, "windows", str), mock.patch.object(console_capture, what, kept if callable(kept) else lambda store: kept), \
                redirect_stderr(said), redirect_stdout(said):
            code = console_capture.main([f"--{what}", "--helio", str(self.root / "helio.exe")])
        self.assertEqual([target], list(target.parent.iterdir()), "a file of the capture is left")
        return code, said.getvalue(), target.read_text(encoding="utf-8")

    def tearDown(self):
        self.assertEqual([], list((self.root / "temp").iterdir()), "the store of the capture is still there")

    def test_the_kept_capture_is_right(self):
        code, _, file = self.capture(self.kept)
        self.assertEqual((0, self.kept), (code, json.loads(file)))

    def test_a_wrong_ending_is_named_and_leaves_the_old_file(self):
        def reply(name, change):
            kept = copy.deepcopy(self.kept)
            new = json.loads(kept[name]["reply"])
            change(new)
            kept[name]["reply"] = json.dumps(new)
            return kept

        cases = [(name, {**self.kept, name: {**self.kept[name], "exit": 9}}) for name in console_capture.ENDINGS]
        cases += [(name, {**self.kept, name: {**self.kept[name], "reply": ""}}) for name in console_capture.ENDINGS]
        cases += [("damaged", {**self.kept, "damaged": self.kept["held"]}), ("held", {**self.kept, "held": self.kept["damaged"]})]
        cases += [(name, reply(name, lambda new: new.update(error="odd"))) for name in console_capture.ENDINGS if name != "damaged"]
        cases += [(name, reply(name, lambda new: new.pop("error"))) for name in ("refused", "held", "damaged")]
        cases += [(name, reply(name, lambda new, error=error: new.update(error=error))) for name in ("refused", "held", "damaged") for error in (None, "", 3)]
        cases += [("nothing", {name: one for name, one in self.kept.items() if name != "nothing"})]
        for at, (name, kept) in enumerate(cases):
            with self.subTest(at=at, name=name):
                code, said, file = self.capture(kept)
                self.assertEqual((1, "before"), (code, file))
                self.assertIn(f"as asked for: {name}; nothing was written", said)

    def test_the_kept_reads_hold_every_case(self):
        code, _, file = self.capture(self.reads, "reads")
        self.assertEqual((0, self.reads), (code, json.loads(file)))

    def test_a_case_that_is_gone_is_named_and_leaves_the_old_file(self):
        def without(name, change):
            kept = copy.deepcopy(self.reads)
            new = json.loads(kept[name]["reply"])
            change(new)
            kept[name]["reply"] = json.dumps(new)
            return kept

        def messages(gone):
            return without("log", lambda log: log.update(messages=[one for one in log["messages"] if not gone(one)]))

        def changes(gone):
            return without("feed", lambda feed: feed.update(changes=[one for one in feed["changes"] if not gone(one)]))

        def each(change):
            return without("log", lambda log: [change(one) for one in log["messages"]])

        def steps(one):
            return [step["what"] for step in one.get("steps", [])]

        gone = {f"a {kind} message": messages(lambda one, kind=kind: one["kind"] == kind) for kind in ("request", "handoff", "headsup", "finding", "answer")}
        gone |= {f"a {urgency} message": messages(lambda one, urgency=urgency: one["urgency"] == urgency) for urgency in ("now", "next", "whenever")}
        gone |= {f"a job {state}": messages(lambda one, state=state: one.get("state") == state and not one["withdrawn"]) for state in ("open", "taken", "done", "refused")}
        gone |= {f"a change {kind}": changes(lambda one, kind=kind: one["kind"] == kind) for kind in ("post", "step", "seen", "silent", "working", "overlap")}
        gone |= {f"{name} ended well": {**self.reads, name: {**self.reads[name], "exit": 3}} for name in self.reads}
        gone |= {
            "a version": without("version", lambda one: one.update(version="")),
            "a job withdrawn": messages(lambda one: one.get("withdrawn")),
            "a job released": messages(lambda one: "released" in steps(one)),
            "a landed commit": messages(lambda one: "landed" in steps(one)),
            "a landed change": changes(lambda one: one["kind"] == "landed"),
            "an overdue job": messages(lambda one: one["overdue"]),
            "a silent taker": messages(lambda one: one["silent"]),
            "a silent addressee": changes(lambda one: one["kind"] == "silent" and one["payload"]["target"]),
            "two readers of one message": each(lambda one: one.update(seen_by=one["seen_by"][:1])),
            "a reader still to come": each(lambda one: one.update(unread_targets=[])),
            "a session on windows": without("lanes", lambda one: [session.update(hosts=["linux"]) for lane in one["lanes"] for session in lane["sessions"]]),
        }
        self.assertEqual(set(console_capture.cases(self.reads)), set(gone))
        for name, kept in gone.items():
            with self.subTest(case=name):
                code, said, file = self.capture(kept, "reads")
                self.assertEqual((1, "before"), (code, file))
                self.assertIn(name, said)
        for name in self.reads:
            with self.subTest(error=name):
                code, said, file = self.capture(without(name, lambda one: one.update(error="late")), "reads")
                self.assertEqual((1, "before"), (code, file))
                self.assertIn(f"{name} ended well", said)
        others = {"a landed change": without("feed", lambda feed: [one["payload"].update(commit="0" * 40) for one in feed["changes"] if one["kind"] == "landed"]),
                  "a landed commit": each(lambda one: one.get("landed") and one.update(landed="missing"))}
        for name, kept in others.items():
            with self.subTest(other=name):
                self.assertIn(name, self.capture(kept, "reads")[1])
        for kept in ({}, {**self.reads, "log": {**self.reads["log"], "reply": "{"}}, {**self.reads, "log": {**self.reads["log"], "reply": "[]"}}):
            self.assertEqual((1, "before"), self.capture(kept, "reads")[::2])

    def test_a_move_that_fails_leaves_the_old_file(self):
        with mock.patch.object(console_capture.os, "replace", side_effect=OSError("the file is held")):
            code, said, file = self.capture(self.reads, "reads")
        self.assertEqual((1, "before"), (code, file))
        self.assertIn("reads.json stays as it was: the file is held", said)
        self.assertEqual(0, self.capture(self.reads, "reads")[0])

    def test_the_holder_is_waited_for_and_ended(self):
        for body, limit in (("time.sleep(30)", 0.5), ("print('other')", 5)):
            with self.subTest(body=body), mock.patch.object(console_capture, "LIMIT", limit), self.assertRaises(SystemExit):
                began = time.monotonic()
                try:
                    with console_capture.holding([sys.executable, "-c", f"import time; {body}"]):
                        self.fail("nothing was held")
                finally:
                    self.assertLess(time.monotonic() - began, 10)
        with console_capture.holding([sys.executable, "-c", "print('held', flush=True); __import__('sys').stdin.read()"]):
            pass

    def test_a_path_is_one_word_of_powershell(self):
        self.assertEqual("'C:\\\\O''Brien\\\\x'", console_capture.quoted("C:\\\\O'Brien\\\\x"))
        self.assertEqual("'a\u2019\u2019b; $c'", console_capture.quoted("a\u2019b; $c"))

    def test_a_capture_that_breaks_off_leaves_nothing(self):
        def breaks(store):
            raise RuntimeError("helio is gone")
        with self.assertRaises(RuntimeError):
            self.capture(breaks)


class ConsoleAndProgram(unittest.TestCase):
    def test_the_console_knows_this_version(self):
        """A raise of the version is a look at the readers: what helio prints may have changed with it."""
        reader = (ROOT / "console/src/Heliograph.Console.Core/Store/HelioReader.cs").read_text(encoding="utf-8")
        self.assertEqual(json.loads((ROOT / "app.json").read_text(encoding="utf-8"))["version"], re.search(r'string Known = "([^"]*)"', reader)[1])

    def test_every_variable_that_names_a_caller_or_a_store_is_cleared(self):
        """helio takes the session of an agent from its environment, and an agent can start the console."""
        engine = "".join(file.read_text(encoding="utf-8") for file in sorted((ROOT / "engine").glob("*.c")))
        read = set(re.findall(r'\b(?:p_env|p_env_checked|env_nonempty)\("(\w+)"', engine))
        read |= {name for names in re.findall(r"vars\[\] = \{([^}]*)\}", engine) for name in re.findall(r'"(\w+)"', names)}
        runner = (ROOT / "console/src/Heliograph.Console.Core/Helio/HelioRunner.cs").read_text(encoding="utf-8")
        cleared = set(re.findall(r'"(\w+)"', re.search(r"OfASession =\s*\[([^]]*)\]", runner)[1]))
        self.assertLess({"HELIO_AS", "CLAUDE_CODE_SESSION_ID"}, read)
        self.assertEqual(read - {"HELIO_CACHE"}, cleared)


if __name__ == "__main__":
    unittest.main()
