#!/usr/bin/env python3
"""Write the console's XAML dictionaries from design/tokens.json.

Usage:
    python3 tools/console_tokens.py            write Tokens.Shared.xaml, Tokens.Light.xaml and Tokens.Dark.xaml
    python3 tools/console_tokens.py --check    write nothing; name each value that differs

Exit codes: 0 written, or nothing differs; 1 something differs (--check); 2 a token that this program does not know or
that cannot be right, named by its path; 3 a file cannot be read or written, and running it again repairs what is old.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parent.parent
TOKENS = "design/tokens.json"
FOLDER = "console/src/Heliograph.Console/Themes/Generated"
NOTICE = "Generated from design/tokens.json by tools/console_tokens.py. Do not edit: change the token and run it again."
OPEN = ('<ResourceDictionary xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"\n'
        '                    xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"\n'
        '                    xmlns:sys="clr-namespace:System;assembly=System.Runtime">\n')
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class Refused(Exception):
    """A token that cannot be generated, by its path."""


class Group(dict):
    """An object of the JSON that knows which of its names stand in it twice; a plain dict keeps the last without a word."""

    def __init__(self, pairs):
        super().__init__(pairs)
        names = [name for name, _ in pairs]
        self.twice = sorted({name for name in names if names.count(name) > 1})


def look_for_twice(path: str, value) -> None:
    if isinstance(value, Group):
        for name in value.twice:
            raise Refused(f"{path}{name} is there twice")
        for name, one in value.items():
            look_for_twice(f"{path}{name}.", one)
    elif isinstance(value, list):
        for at, one in enumerate(value):
            look_for_twice(f"{path}{at}.", one)


def number(path: str, value, least: float = 0, most: float = 10_000) -> str:
    """The one name of a number, with nothing rounded: read_tokens gives a fraction as a Decimal.

    What passes here has at most 5 digits before the point and 20 after it, so a decimal of .NET holds it whole too, and
    the console can give it the same name. console/tests/number-names.json holds both sides to that.
    """
    if type(value) not in (int, Decimal) or not Decimal(value).is_finite() or not least <= value <= most:
        raise Refused(f"{path} is no number from {least:g} to {most:g}: {value}")
    plain = Decimal(value)
    if -plain.as_tuple().exponent > 20:
        raise Refused(f"{path} has more than 20 decimals")
    said = f"{plain:f}" if plain else "0"  # and not -0
    return said.rstrip("0").rstrip(".") if "." in said else said


def colour(path: str, value) -> str:
    if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        return "#FF" + value[1:].upper()
    if isinstance(value, str) and (m := re.fullmatch(r"rgba\(([0-9]{1,3}),([0-9]{1,3}),([0-9]{1,3}),([01](?:\.[0-9]+)?)\)", value)):
        red, green, blue, alpha = *map(int, m.groups()[:3]), Decimal(number(path, Decimal(m[4]), 0, 1))
        if max(red, green, blue) <= 255:
            return f"#{int(alpha * 255 + Decimal('0.5')):02X}{red:02X}{green:02X}{blue:02X}"
    raise Refused(f"{path} is no colour (#RRGGBB or rgba(r,g,b,a)): {value!r}")


def words(path: str, value) -> None:
    """What is written for people is not generated, so it may not hold anything else."""
    if not isinstance(value, str):
        raise Refused(f"{path} is no text: {value!r}")


def members(path: str, value) -> list[tuple[str, object]]:
    if not isinstance(value, dict) or not value:
        raise Refused(f"{path} is no group of tokens")
    for name in value:
        if not NAME.fullmatch(name.replace("_", "-")):
            raise Refused(f"{path}.{name} is no name for a token")
    return list(value.items())


def generate(tokens: dict) -> dict[str, dict[str, str]]:
    """For each file its elements by key."""
    shared, light, dark = {}, {}, {}

    def put(into: dict, path: str, key: str, element: str) -> None:
        if key in into:
            raise Refused(f"{path} is there twice, as {key}")
        into[key] = element

    def double(into: dict, path: str, key: str, value, least: float = 0, most: float = 10_000) -> None:
        put(into, path, key, f'<sys:Double x:Key="{key}">{number(path, value, least, most)}</sys:Double>')

    def paint(into: dict, path: str, name: str, value) -> None:
        put(into, path, f"Color.{name}", f'<Color x:Key="Color.{name}">{colour(path, value)}</Color>')
        put(into, path, f"Brush.{name}", f'<SolidColorBrush x:Key="Brush.{name}" Color="{colour(path, value)}" />')

    if not isinstance(tokens, dict):
        raise Refused("the file is no group of tokens")
    groups = {"schema_version", "about", "font", "type", "space", "radius", "size", "motion", "color"}
    if set(tokens) != groups:
        raise Refused(f"{', '.join(sorted(set(tokens) ^ groups))}: not one of the groups that are generated, or missing")
    if type(tokens["schema_version"]) is not int or tokens["schema_version"] != 1:
        raise Refused(f"schema_version is not 1: {tokens['schema_version']!r}")
    words("about", tokens["about"])

    fonts = {}
    for name, families in members("font", tokens["font"]):
        if not isinstance(families, list) or not families or not all(isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9 ]+", f) for f in families):
            raise Refused(f"font.{name} is no list of font families: {families!r}")
        fonts[name] = ", ".join(families)
        put(shared, f"font.{name}", f"Font.{name}", f'<FontFamily x:Key="Font.{name}">{fonts[name]}</FontFamily>')

    for name, style in members("type", tokens["type"]):
        path = f"type.{name}"
        known = {"size", "weight", "font", "line_height", "letter_spacing_em", "case"}
        for part, _ in members(path, style):
            if part not in known:
                raise Refused(f"{path}.{part} is not generated")
        if not isinstance(style.get("font", "ui"), str) or style.get("font", "ui") not in fonts:
            raise Refused(f"{path}.font names no font of the file: {style.get('font', 'ui')!r}")
        size = number(f"{path}.size", style.get("size"), 1, 200)
        weight = style.get("weight")
        if type(weight) is not int or weight not in range(100, 1000, 100):
            raise Refused(f"{path}.weight is no weight from 100 to 900: {weight!r}")
        setters = [("FontFamily", fonts[style.get("font", "ui")]), ("FontSize", size), ("FontWeight", str(weight))]
        if "line_height" in style:
            number(f"{path}.line_height", style["line_height"], 0.5, 5)
            setters += [("LineHeight", number(path, style["line_height"] * style["size"])), ("LineStackingStrategy", "BlockLineHeight")]
        body = "".join(f'\n    <Setter Property="{of}" Value={quoteattr(to)} />' for of, to in setters)
        put(shared, path, f"Text.{name}", f'<Style x:Key="Text.{name}" TargetType="TextBlock">{body}\n  </Style>')
        if "letter_spacing_em" in style:
            number(f"{path}.letter_spacing_em", style["letter_spacing_em"], 0, 2)
            double(shared, f"{path}.letter_spacing_em", f"Text.{name}.LetterSpacing", style["letter_spacing_em"] * style["size"])
        if "case" in style:
            if style["case"] != "upper":
                raise Refused(f"{path}.case is not upper: {style['case']!r}")
            put(shared, f"{path}.case", f"Text.{name}.Case", f'<sys:String x:Key="Text.{name}.Case">upper</sys:String>')

    if not isinstance(tokens["space"], list) or not tokens["space"]:
        raise Refused("space is no list of numbers")
    for at, value in enumerate(tokens["space"]):
        double(shared, f"space[{at}]", f"Space.{number(f'space[{at}]', value)}", value)
    for name, value in members("radius", tokens["radius"]):
        put(shared, f"radius.{name}", f"Radius.{name}", f'<CornerRadius x:Key="Radius.{name}">{number(f"radius.{name}", value)}</CornerRadius>')
    for name, value in members("size", tokens["size"]):
        double(shared, f"size.{name}", f"Size.{name}", value)
    for name, value in members("motion", tokens["motion"]):
        if name == "reduced_motion":
            words("motion.reduced_motion", value)
        else:
            double(shared, f"motion.{name}", f"Motion.{name}", value, -10_000)

    colours = dict(members("color", tokens["color"]))
    for theme, into in (("light", light), ("dark", dark)):
        for name, value in members(f"color.{theme}", colours.pop(theme, None)):
            path = f"color.{theme}.{name}"
            if name.endswith("-alpha"):
                double(into, path, f"Opacity.{name}", value, 0, 1)
            else:
                paint(into, path, name, value)
    for name, value in members("color.shared", colours.pop("shared", None)):
        path = f"color.shared.{name}"
        if isinstance(value, dict):
            if set(value) != {"light", "dark"}:
                raise Refused(f"{path} has not one value for light and one for dark")
            paint(light, f"{path}.light", name, value["light"])
            paint(dark, f"{path}.dark", name, value["dark"])
        else:
            paint(shared, path, name, value)
    for group, value in colours.items():
        for name, one in members(f"color.{group}", value):
            paint(shared, f"color.{group}.{name}", f"{group}.{name}", one)

    for key in sorted(set(light) ^ set(dark)):
        raise Refused(f"{key} is in one theme only")
    for key in sorted(set(light) & set(shared)):
        raise Refused(f"{key} is both shared and in a theme")
    return {"Tokens.Shared.xaml": shared, "Tokens.Light.xaml": light, "Tokens.Dark.xaml": dark}


def text(elements: dict[str, str]) -> str:
    return f"<!-- {escape(NOTICE)} -->\n{OPEN}" + "".join(f"  {element}\n" for element in elements.values()) + "</ResourceDictionary>\n"


def read(root: Path) -> dict[str, dict[str, str]]:
    path = root / TOKENS
    try:
        content = path.read_bytes()
    except OSError as error:
        raise OSError(f"{path} cannot be read: {error}") from error
    try:
        tokens = json.loads(content.decode("utf-8"), object_pairs_hook=Group, parse_float=Decimal)
        look_for_twice("", tokens)
        return generate(tokens)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Refused(f"{path} is no JSON: {error}") from error
    except Refused as error:
        raise Refused(f"{path}: {error}") from None


def differences(root: Path = ROOT) -> list[str]:
    """What the generated files of root say otherwise than its tokens, a line for each key."""
    found = []
    for name, elements in read(root).items():
        path = root / FOLDER / name
        try:
            there = path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            found.append(f"{name} is missing")
            continue
        except UnicodeDecodeError:
            found.append(f"{name} is no text")
            continue
        except OSError as error:
            raise OSError(f"{path} cannot be read: {error}") from error
        if there == text(elements):
            continue
        blocks = {}  # an editor of Windows can have changed every line end, which is no other value
        for block in re.split(r"\n(?=  <[^/])", there.replace("\r\n", "\n").partition(">\n")[2]):
            if m := re.search(r'x:Key="([^"]*)"', block):
                blocks[m[1]] = block.replace("</ResourceDictionary>", "").strip()
        wrong = [key for key in {**elements, **blocks} if elements.get(key) != blocks.get(key)]
        found += [f"{name}: {key} is not what the tokens say" for key in wrong] or [f"{name} holds something that the tokens do not say"]
    return found


def write(root: Path = ROOT) -> None:
    made = {name: text(elements) for name, elements in read(root).items()}  # all of them before the first is written
    folder = root / FOLDER
    for name, content in made.items():
        temporary = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(prefix=f".{name}.", dir=folder)
            with os.fdopen(handle, "wb") as file:
                file.write(content.encode("utf-8"))
            os.chmod(temporary, 0o644)
            os.replace(temporary, folder / name)
        except OSError as error:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
            raise OSError(f"{folder / name} cannot be written: {error}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, usage=argparse.SUPPRESS, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="write nothing; name each value that differs")
    try:
        if not parser.parse_args().check:
            write()
            return 0
        found = differences()
    except (Refused, OSError) as error:
        print(f"console_tokens: {error}", file=sys.stderr)
        return 2 if isinstance(error, Refused) else 3
    for line in found:
        print(f"console_tokens: {line}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
