"""D02 T01 §4: every token of the design reaches the console's XAML, and nothing else does."""
import copy
import errno
import functools
import json
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as xml
from decimal import Decimal
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import console_build  # noqa: E402
import console_tokens  # noqa: E402

FILES = ("Tokens.Shared.xaml", "Tokens.Light.xaml", "Tokens.Dark.xaml")
KEY = "{http://schemas.microsoft.com/winfx/2006/xaml}Key"


read = functools.partial(json.loads, parse_float=Decimal)  # numbers as they are written


class ConsoleTokens(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.tokens = read((ROOT / "design/tokens.json").read_text(encoding="utf-8"))
        (self.root / "design").mkdir()
        self.put(self.tokens)

    def put(self, tokens):
        (self.root / "design/tokens.json").write_text(tokens if isinstance(tokens, str) else json.dumps(tokens, default=float), encoding="utf-8")

    def files(self, root=None):
        folder = (root or self.root) / console_tokens.FOLDER
        return {p.name: p.read_bytes() for p in sorted(folder.iterdir())} if folder.is_dir() else {}

    def run_tool(self, *words):
        """The command on the copy: its exit code and what it says."""
        code = f"import sys; sys.path.insert(0, {str(ROOT / 'tools')!r}); import console_tokens as c; from pathlib import Path\n" \
               f"c.write.__defaults__ = c.differences.__defaults__ = (Path({str(self.root)!r}),); sys.argv[1:] = {list(words)!r}; sys.exit(c.main())"
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout, "")
        return r.returncode, r.stderr

    @staticmethod
    def expected(tokens):
        """What each file has to hold, worked out here and not by the generator."""
        shared, light, dark = {}, {}, {}

        def plain(number):
            whole = Decimal(number) if isinstance(number, int) else number
            return str(int(whole)) if whole == int(whole) else format(whole, "f").rstrip("0")

        def paint(into, name, value):
            if value.startswith("rgba"):
                *rgb, alpha = re.findall(r"[\d.]+", value)
                value = "#" + "".join(f"{n:02X}" for n in (int(Decimal(alpha) * 255 + Decimal("0.5")), *map(int, rgb)))
            else:
                value = "#FF" + value[1:].upper()
            into[f"Color.{name}"] = into[f"Brush.{name}"] = value

        for name, families in tokens["font"].items():
            shared[f"Font.{name}"] = ", ".join(families)
        for name, style in tokens["type"].items():
            here = {"FontFamily": ", ".join(tokens["font"][style.get("font", "ui")]), "FontSize": plain(style["size"]), "FontWeight": str(style["weight"])}
            if "line_height" in style:
                here |= {"LineHeight": plain(style["size"] * style["line_height"]), "LineStackingStrategy": "BlockLineHeight"}
            shared[f"Text.{name}"] = here
            if "letter_spacing_em" in style:
                shared[f"Text.{name}.LetterSpacing"] = plain(style["size"] * style["letter_spacing_em"])
            if "case" in style:
                shared[f"Text.{name}.Case"] = style["case"]
        shared |= {f"Space.{plain(n)}": plain(n) for n in tokens["space"]}
        for group, word in (("radius", "Radius"), ("size", "Size"), ("motion", "Motion")):
            shared |= {f"{word}.{name}": plain(value) for name, value in tokens[group].items() if name != "reduced_motion"}
        for group, values in tokens["color"].items():
            for name, value in values.items():
                if name == "kind-chip-alpha":
                    {"light": light, "dark": dark}[group]["Opacity.kind-chip-alpha"] = plain(value)
                elif isinstance(value, dict):
                    paint(light, name, value["light"])
                    paint(dark, name, value["dark"])
                elif group in ("shared", "light", "dark"):
                    paint({"shared": shared, "light": light, "dark": dark}[group], name, value)
                else:
                    paint(shared, f"{group}.{name}", value)
        return dict(zip(FILES, (shared, light, dark), strict=True))

    @staticmethod
    def held(content):
        found = []
        for one in xml.fromstring(content):
            kind = one.tag.partition("}")[2]
            value = {s.get("Property"): s.get("Value") for s in one} if kind == "Style" else one.get("Color") if kind == "SolidColorBrush" else one.text
            found.append((one.get(KEY), kind, value))
        return found

    def test_every_token_is_generated(self):
        self.assertEqual(self.run_tool(), (0, ""))
        expected = self.expected(self.tokens)
        kinds = {"Color": "Color", "Brush": "SolidColorBrush", "Opacity": "Double", "Font": "FontFamily", "Space": "Double", "Radius": "CornerRadius",
                 "Size": "Double", "Motion": "Double"}
        files = self.files()
        self.assertEqual(sorted(files), sorted(FILES))
        for name, content in files.items():
            held = self.held(content)
            self.assertEqual(len(held), len({key for key, _, _ in held}), name)
            self.assertEqual({key: value for key, _, value in held}, expected[name])
            for key, kind, _ in held:
                word, *_, last = key.split(".")
                self.assertEqual(kind, kinds.get(word) or {"LetterSpacing": "Double", "Case": "String"}.get(last, "Style"), key)
            self.assertIn(b"tools/console_tokens.py. Do not edit", content.splitlines()[0])
        self.assertEqual(set(expected[FILES[1]]), set(expected[FILES[2]]))
        self.assertEqual(self.files(ROOT), files)  # the ones that are committed

    def test_a_number_has_one_name(self):
        """Every way to write a number gives the name that the shared table has for it; the proof in WPF reads the same table."""
        table = json.loads((ROOT / "console/tests/number-names.json").read_text(encoding="utf-8"))
        text = json.dumps(self.tokens, default=float)
        for written, name in table["names"].items():
            with self.subTest(written=written):
                self.put(re.sub(r'"space": \[[^]]*\]', f'"space": [{written}]', text))
                console_tokens.write(self.root)
                content = self.files()[FILES[0]].decode()
                self.assertEqual(re.findall(r'<sys:Double x:Key="Space\.(.*?)">(.*?)<', content), [(name, name)])
        for written in table["refused"]:
            with self.subTest(refused=written):
                self.put(re.sub(r'"space": \[[^]]*\]', f'"space": [{written}]', text))
                with self.assertRaisesRegex(console_tokens.Refused, r"space\[0\]"):
                    console_tokens.differences(self.root)

    def test_numbers_are_as_they_are_written(self):
        """A number of another form is the same number, and one that differs in its last place is another."""
        console_tokens.write(self.root)
        text = json.dumps(self.tokens, default=float)
        self.put(text.replace('"badge": 22', '"badge": 2.2e1'))
        self.assertEqual(console_tokens.differences(self.root), [])
        for alpha, said in (("0.7", b"#B3"), ("0.1", b"#1A"), ("0.69999999999999999999", b"#B2"), ("1.0", b"#FF")):  # 0.7 and 0.1 are half ways
            with self.subTest(alpha=alpha):
                self.put(text.replace("rgba(182,245,255,0.14)", f"rgba(182,245,255,{alpha})"))
                console_tokens.write(self.root)
                self.assertIn(b'"Color.nav-border">' + said + b"B6F5FF<", self.files()[FILES[0]])
        self.put(text)
        console_tokens.write(self.root)
        self.put(text.replace('"badge": 22', '"badge": 22.0000004'))
        self.assertEqual(console_tokens.differences(self.root), [f"{FILES[0]}: Size.badge is not what the tokens say"])
        console_tokens.write(self.root)
        self.assertIn(b'<sys:Double x:Key="Size.badge">22.0000004</sys:Double>', self.files()[FILES[0]])

    def test_a_token_left_out_is_found(self):
        """The test above fails when the generator drops a colour, a size or a line height."""
        real = console_tokens.generate
        for key in ("Brush.nav-item", "Size.nav-item", "Text.mono"):
            def without(tokens, key=key):
                made = real(tokens)
                shared = made[FILES[0]]
                if key == "Text.mono":
                    shared[key] = re.sub(r'\n    <Setter Property="LineHeight"[^\n]*', "", shared[key])
                else:
                    del shared[key]
                return made
            with self.subTest(key), mock.patch.object(console_tokens, "generate", without):
                console_tokens.write(self.root)
                held = {k: v for k, _, v in self.held(self.files()[FILES[0]])}
                self.assertNotEqual(held, self.expected(self.tokens)[FILES[0]])

    def test_what_is_refused(self):
        self.assertEqual(self.run_tool()[0], 0)
        before = self.files()

        def change(where, value):
            tokens = copy.deepcopy(self.tokens)
            *path, last = where
            at = tokens
            for part in path:
                at = at[part]
            if value is None:
                del at[last]
            else:
                at[last] = value
            return tokens

        for why, tokens, words in (
                ("a new group", change(["shadow"], {"a": 1}), "shadow"),
                ("a group that is gone", change(["motion"], None), "motion"),
                ("a new part of a style", change(["type", "body", "style"], "italic"), "type.body.style"),
                ("a colour of another form", change(["color", "light", "scrim"], "navy"), "color.light.scrim"),
                ("a channel out of range", change(["color", "shared", "nav-border"], "rgba(256,0,0,0.5)"), "color.shared.nav-border"),
                ("an alpha just out of range", change(["color", "shared", "nav-border"], "rgba(1,0,0,1.0000000000000001)"), "color.shared.nav-border"),
                ("an alpha without end", change(["color", "shared", "nav-border"], "rgba(1,0,0,0." + "3" * 21 + ")"), "color.shared.nav-border"),
                ("an alpha out of range", change(["color", "shared", "nav-border"], "rgba(1,0,0,1.5)"), "color.shared.nav-border"),
                ("a text for a number", change(["size", "badge"], "22"), "size.badge"),
                ("a yes for a number", change(["size", "badge"], True), "size.badge"),
                ("a radius below zero", change(["radius", "chip"], -1), "radius.chip"),
                ("a weight that is none", change(["type", "body", "weight"], 450), "type.body.weight"),
                ("another case", change(["type", "caps", "case"], "lower"), "type.caps.case"),
                ("a font that is none", change(["type", "body", "font"], "serif"), "type.body.font"),
                ("a font with markup", change(["font", "ui"], ["Segoe <UI>"]), "font.ui"),
                ("a name with markup", change(["size", 'a"b'], 1), 'size.a"b'),
                ("a space twice in two ways", json.dumps(self.tokens, default=float).replace('"space": [2, ', '"space": [2, 2.0, '), "space[1] is there twice"),
                ("a space below zero", change(["space"], [-2]), "space[0]"),
                ("a space twice", change(["space"], [2, 4, 2]), "space[2] is there twice"),
                ("a key in one theme", change(["color", "dark", "scrim"], None), "scrim is in one theme only"),
                ("a key shared and in the themes", change(["color", "shared", "scrim"], "#000000"), "scrim is both shared and in a theme"),
                ("one value of two", change(["color", "shared", "nav"], {"light": "#000000"}), "color.shared.nav"),
                ("another version", change(["schema_version"], 2), "schema_version"),
                ("something else where words belong", change(["about"], {"shadow": 1}), ": about"),
                ("settings where words belong", change(["motion", "reduced_motion"], {"duration": 30}), "motion.reduced_motion"),
                ("a yes for the version", change(["schema_version"], True), "schema_version"),
                ("a list for a font", change(["type", "body", "font"], ["ui"]), "type.body.font"),
                ("a number that is none", change(["size", "badge"], float("nan")), "size.badge"),
                ("a number without end", change(["size", "badge"], 1e-30), "size.badge"),
                ("a group twice", json.dumps(self.tokens, default=float)[:-1] + ', "size": {}}', ": size is there twice"),
                ("a part of a style twice", json.dumps(self.tokens, default=float).replace('"caption": {', '"caption": {"size": 9, '), "type.caption.size is there twice"),
                ("a colour twice", json.dumps(self.tokens, default=float).replace('"scrim": ', '"scrim": "#000000", "scrim": ', 1), "color.light.scrim is there twice"),
                ("no JSON", "{", "is no JSON"),
                ("a list", "[]", "no group of tokens")):
            with self.subTest(why):
                self.put(tokens)
                code, said = self.run_tool()
                self.assertEqual((code, words in said, said.count("\n")), (2, True, 1), said)
                self.assertEqual(self.files(), before)
        (self.root / "design/tokens.json").unlink()
        code, said = self.run_tool()
        self.assertEqual((code, "tokens.json cannot be read" in said, self.files() == before), (3, True, True), said)

    def test_the_worked_examples(self):
        console_tokens.write(self.root)
        held = {key: value for key, _, value in self.held(self.files()[FILES[0]])}
        self.assertEqual((held["Text.mono"]["LineHeight"], held["Text.caps.LetterSpacing"], held["Text.body"]["FontFamily"]), ("19.2", "1.32", "Segoe UI, Selawik"))
        self.assertEqual((held["Brush.nav-border"], held["Motion.beam_in_delay_seconds"]), ("#24B6F5FF", "-0.9"))

    def test_atomic_write(self):
        """Whichever step of the second file fails, every file stays whole, and running it again repairs them all."""
        os_ = console_tokens.os
        folder = self.root / console_tokens.FOLDER
        full = OSError(errno.ENOSPC, "No space left on device")

        class Broken:
            """A file of which one step fails; the real one is closed all the same."""

            def __init__(self, file, step):
                self.file, self.step = file, step

            def __enter__(self):
                return self

            def write(self, content):
                self.file.write(content[:10] if self.step == "write" else content)
                if self.step == "write":
                    raise full

            def __exit__(self, *_):
                self.file.close()
                if self.step == "close":
                    raise full

        for step in ("mkdir", "mkstemp", "write", "close", "replace"):
            self.put(self.tokens)
            console_tokens.write(self.root)
            old = self.files()
            tokens = copy.deepcopy(self.tokens)
            tokens["color"]["shared"]["nav-item"] = tokens["color"]["light"]["scrim"] = tokens["color"]["dark"]["scrim"] = "#010203"
            self.put(tokens)
            calls = []

            def second(real, broken=None, calls=calls):
                """The real step for the first file and the broken one for the second."""
                def call(*a, **k):
                    calls.append(a)
                    if len(calls) == 2:
                        if broken:
                            return broken(real(*a, **k))
                        raise full
                    return real(*a, **k)
                return call

            where = {"mkdir": (Path, "mkdir", None), "mkstemp": (console_tokens.tempfile, "mkstemp", None), "replace": (os_, "replace", None)}
            of, name, broken = where.get(step, (os_, "fdopen", lambda file, step=step: Broken(file, step)))
            with self.subTest(step), mock.patch.object(of, name, second(getattr(of, name), broken)):
                with self.assertRaises(OSError) as caught:
                    console_tokens.write(self.root)
                self.assertIn(f"{FILES[1]} cannot be written", str(caught.exception))
                now = self.files()
                self.assertEqual(sorted(now), sorted(FILES))  # and no temporary file
                self.assertNotEqual(now[FILES[0]], old[FILES[0]])
                self.assertEqual((now[FILES[1]], now[FILES[2]]), (old[FILES[1]], old[FILES[2]]))
            for content in self.files().values():
                xml.fromstring(content)
            console_tokens.write(self.root)
            self.assertEqual(console_tokens.differences(self.root), [])
        for path, words in ((folder / FILES[2], ["--check"]), (self.root / "design/tokens.json", [])):
            with self.subTest("a file that cannot be read", path=path.name):  # a folder in its place, which no system reads
                aside = path.rename(self.root / "aside")
                path.mkdir()
                code, said = self.run_tool(*words)
                path.rmdir()
                aside.rename(path)
                self.assertEqual((code, f"{path} cannot be read" in said, said.count("\n")), (3, True, 1), said)
        for name in FILES:
            (folder / name).unlink()
        folder.rmdir()
        folder.write_text("a file in its place")
        code, said = self.run_tool()
        self.assertEqual((code, "cannot be written" in said, said.count("\n")), (3, True, 1), said)

    def broken_copies(self):
        """Each way in which the generated files and the tokens can part, with the words that name it."""
        folder = self.root / console_tokens.FOLDER

        def token():
            self.put({**self.tokens, "size": {**self.tokens["size"], "badge": 23}})

        def brush():
            path = folder / FILES[2]
            path.write_bytes(re.sub(rb'(<SolidColorBrush x:Key="Brush.scrim" Color=")[^"]*', rb"\1#FF000000", path.read_bytes()))

        def gone():
            (folder / FILES[1]).unlink()

        def more():
            path = folder / FILES[0]
            path.write_bytes(path.read_bytes().replace(b"</ResourceDictionary>", b'  <sys:Double x:Key="Size.mine">1</sys:Double>\n</ResourceDictionary>'))

        def line():
            path = folder / FILES[0]
            path.write_bytes(path.read_bytes() + b"\n")

        def editor():
            brush()
            path = folder / FILES[2]
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

        def ends():
            path = folder / FILES[0]
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

        for change, words in ((token, "Size.badge"), (brush, "Brush.scrim"), (gone, f"{FILES[1]} is missing"), (more, "Size.mine"), (line, FILES[0]), (editor, "Brush.scrim"), (ends, FILES[0])):
            self.put(self.tokens)
            console_tokens.write(self.root)
            change()
            yield change.__name__, words

    def test_the_check(self):
        console_tokens.write(self.root)
        self.assertEqual(self.run_tool("--check"), (0, ""))
        for why, words in self.broken_copies():
            with self.subTest(why):
                before = self.files()
                code, said = self.run_tool("--check")
                self.assertEqual((code, words in said, said.count("\n")), (1, True, 1), said)
                self.assertEqual(self.files(), before)

    def test_the_build_asks(self):
        """The build refuses before it looks for Windows, so this holds on every machine."""
        scratch = self.root / "scratch"
        for why, words in self.broken_copies():
            with self.subTest(why), mock.patch.object(console_build, "tools", side_effect=AssertionError("it went on")), \
                    self.assertRaises(console_build.Stop) as caught:
                console_build.build(self.root, temp=self.root, scratch=scratch)
            self.assertEqual((caught.exception.code, words in str(caught.exception), scratch.exists()), (2, True, False), str(caught.exception))
        self.put("{")
        with self.assertRaises(console_build.Stop) as caught:
            console_build.build(self.root, temp=self.root, scratch=scratch)
        self.assertEqual((caught.exception.code, "is no JSON" in str(caught.exception)), (2, True))


if __name__ == "__main__":
    unittest.main()
