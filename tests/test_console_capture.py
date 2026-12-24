"""D02 T01 §7: a captured reply is the ending that its name says, or the old capture stays."""
import copy
import io
import json
import sys
import tempfile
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
        cases += [("nothing", {name: one for name, one in self.kept.items() if name != "nothing"})]
        for at, (name, kept) in enumerate(cases):
            with self.subTest(at=at, name=name):
                code, said, file = self.capture(kept)
                self.assertEqual((1, "before"), (code, file))
                self.assertIn(f"as asked for {name}; nothing was written", said)

    def test_a_capture_that_breaks_off_leaves_nothing(self):
        def breaks(store):
            raise RuntimeError("helio is gone")
        with self.assertRaises(RuntimeError):
            self.capture(breaks)


if __name__ == "__main__":
    unittest.main()
