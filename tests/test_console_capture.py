"""D02 T01 §7: a captured reply is the ending that its name says, or the old capture stays."""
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
        (self.root / "helio.exe").touch()
        (self.root / "temp").mkdir()

    def capture(self, kept):
        """The tool with these replies in place of helio's: its exit, its words and what stands in the file."""
        said, target = io.StringIO(), self.root / "captured" / "refusals.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text("before", encoding="utf-8")
        with mock.patch.object(console_capture, "CAPTURED", target.parent), mock.patch.object(console_capture, "windows_folder", lambda name: self.root / "temp"), \
                mock.patch.object(console_capture, "windows", str), mock.patch.object(console_capture, "refusals", kept if callable(kept) else lambda store: kept), \
                redirect_stderr(said), redirect_stdout(said):
            code = console_capture.main(["--refusals", "--helio", str(self.root / "helio.exe")])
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
                self.assertIn(f"as asked for {name}; nothing was written", said)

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


class ConsoleRunner(unittest.TestCase):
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
