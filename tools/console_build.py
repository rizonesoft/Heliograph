#!/usr/bin/env python3
"""Build the console (console/) with the .NET SDK of Windows, from WSL, and run its tests there.

Usage:
    python3 tools/console_build.py                       build
    python3 tools/console_build.py --test                build and run every test
    python3 tools/console_build.py --parity              build and run the parity tests alone
    python3 tools/console_build.py --test --filter EXPR  the tests that EXPR names, as in FullyQualifiedName~Smoke

Each run copies console/, design/ and brand/ into a new folder in the Windows %TEMP%, builds there and removes it, so
nothing of an earlier run can pass for this one. tools/console_build.ps1 holds the Windows processes and ends them all.
The logs and the program, the results of the tests (results/) and the images they wrote (parity-out/) come back to a new
folder in the scratch folder; the paths are printed last.

Exit codes: 0 built and passed, 1 the build has errors or a test failed or no test ran, 2 refused before a build was
started, 3 something broke off after that. A full build waits its turn: bosun run -- python3 tools/console_build.py
"""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as xml
from dataclasses import dataclass
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:  # also when this file is loaded from elsewhere
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import console_tokens  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

SOURCES = ("console", "design", "brand")
OUTPUT = "console/src/Heliograph.Console/bin/Release/net11.0-windows"
PROGRAM = ("Heliograph.Console.exe", "Heliograph.Console.dll", "Heliograph.Console.deps.json",
           "Heliograph.Console.runtimeconfig.json", "Heliograph.Console.Core.dll")
LIMIT = 15 * 60  # seconds for one build
SLACK = 30  # seconds that the script has to start and to remove the folder
MOST_ERRORS = 20
PROJECTS = {"all": ("Tests", "Parity"), "parity": ("Parity",)}  # each writes one file of results, also when no test of it ran
FILTER = re.compile(r"[\w ._~=!&|()*,+][\w ._~=!&|()*,+-]*", re.ASCII)  # what cmd leaves alone inside quotes


class Stop(Exception):
    def __init__(self, code: int, line: str):
        super().__init__(line)
        self.code = code


@dataclass
class Built:
    program: Path
    log: Path
    results: Path | None = None
    summary: str = ""


def answer(command: list[str], encoding="utf-8", cwd=None) -> str:
    """What a small helper of WSL or Windows says on standard output."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Stop(2, f"{Path(command[0]).name} does not answer from WSL: {error}") from error
    said = done.stdout.decode(encoding, "replace").strip()
    if done.returncode or not said:
        raise Stop(2, f"{Path(command[0]).name} does not answer from WSL (exit {done.returncode})")
    return said


def tools() -> dict[str, str]:
    if sys.version_info < (3, 12):  # before anything that an older one lacks is imported
        raise Stop(2, "Python 3.12 or newer is needed")
    found = {name: shutil.which(name) for name in ("wslpath", "cmd.exe", "powershell.exe", "dotnet.exe")}
    for name, path in found.items():
        if not path:
            raise Stop(2, f"{name} is not on PATH: the console is built in WSL with the .NET SDK 11 of Windows")
    return found


def windows_temp(found: dict[str, str]) -> Path:
    # /u: UTF-16, so that a user name outside the code page of the console is read right; cmd wants a Windows folder
    said = answer([found["cmd.exe"], "/d", "/u", "/c", "echo %TEMP%"], "utf-16-le", Path(found["cmd.exe"]).parent)
    return Path(answer([found["wslpath"], "-u", said]))


def scratch_folder() -> Path:
    sys.path.insert(0, str(ROOT / ".conclave"))
    from local_settings import LocalSettingsError, read_local_settings
    try:
        paths = read_local_settings(ROOT).get("paths", {})
    except LocalSettingsError as error:
        raise Stop(2, str(error)) from error
    named = paths.get("scratch", "") if isinstance(paths, dict) else None
    if not isinstance(named, str):
        raise Stop(2, "paths.scratch in the local settings is no path")
    return Path(named or tempfile.gettempdir())


def copy_sources(root: Path, run: Path) -> None:
    for name in SOURCES:
        copy_tree(root, name, run, 2, ("bin", "obj"))


def copy_tree(root: Path, name: str, into: Path, code: int, without: tuple[str, ...] = (), names: int | None = None) -> None:
    """Copies the folder of this name; a link in it or in its place is refused with this exit code, and with `names` so is
    a file that has more names than that."""
    if not stat.S_ISDIR((root / name).lstat().st_mode):
        raise Stop(code, f"{name} is a link or no folder, and is not followed")
    for folder, folders, files in os.walk(root / name, onerror=_raise):
        here = Path(folder)
        folders[:] = [f for f in folders if f not in without]
        for entry in (*folders, *files):
            at = (here / entry).lstat()
            if not stat.S_ISDIR(at.st_mode) and (not stat.S_ISREG(at.st_mode) or names and at.st_nlink > names):
                raise Stop(code, f"{(here / entry).relative_to(root)} is a link or no plain file, and is not followed")
        to = into / here.relative_to(root)
        to.mkdir()
        for entry in files:
            shutil.copyfile(here / entry, to / entry)


def _raise(error: OSError):
    raise error


def check_theme(root: Path) -> None:
    try:
        old = console_tokens.differences(root)
    except console_tokens.Refused as error:
        raise Stop(2, str(error)) from error
    except OSError as error:
        raise Stop(3, str(error)) from error
    if old:
        raise Stop(2, "\n".join([*old[:MOST_ERRORS], f"the theme files in {root} are not made from its tokens: run python3 tools/console_tokens.py"]))


def errors_in(log: Path) -> list[str]:
    lines = [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    found = list(dict.fromkeys(line for line in lines if re.search(r"\berror\b[^:]*:", line)))
    return (found or lines[-MOST_ERRORS:])[:MOST_ERRORS]


def take_program(run: Path, out: Path) -> Path:
    built = run / OUTPUT
    for name in PROGRAM:
        if not (built / name).is_file() or not (built / name).stat().st_size:
            raise Stop(3, f"the build said success and wrote no {name}")
    part = out / "program.part"
    try:
        shutil.copytree(built, part, copy_function=shutil.copyfile)
        part.rename(out / "program")
    except (OSError, shutil.Error):
        shutil.rmtree(part, ignore_errors=True)
        raise
    return out / "program"


def judge(results: Path, log: Path, codes: list[str], tests: str) -> str:
    """The counts of a run that passed. Exit codes and files have to agree, project by project, or it is a Stop."""
    counts, failed, broken = {"Passed": 0, "Failed": 0, "NotExecuted": 0}, [], ""
    for project in PROJECTS[tests]:
        files = sorted((results / project).glob("*.trx"))
        if len(files) != 1:
            broken = broken or f"{results / project} holds {len(files)} files of results and not one"
        for file in files:
            try:
                tree = xml.parse(file).getroot()
                found = [(one.get("testName"), one.get("outcome")) for one in tree.iterfind("{*}Results/{*}UnitTestResult")]
                said = [int(tree.find("{*}ResultSummary/{*}Counters").get(name)) for name in ("total", "passed", "failed")]
            except (xml.ParseError, AttributeError, TypeError, ValueError) as error:
                broken = broken or f"{file} cannot be read: {error}"
                continue
            outcomes = [outcome for _, outcome in found]
            if said != [len(found), outcomes.count("Passed"), outcomes.count("Failed")] or not set(outcomes) <= set(counts):
                broken = broken or f"{file} counts other results than it holds"
            for name, outcome in found:
                counts[outcome] = counts.get(outcome, 0) + 1
                if outcome == "Failed":
                    failed.append(f"failed: {name}")
    summary = f"tests: {counts['Passed']} passed, {counts['Failed']} failed, {counts['NotExecuted']} skipped"
    bad = [code for code in codes if code not in ("0", "8")]  # 8: no test of this project ran, which a filter may want
    if bad or all(code == "8" for code in codes):
        why = "no test ran, so the filter names none" if not bad else "tests failed" if failed else "no test says that it failed, and the run did"
        raise Stop(1, "\n".join([*failed[:MOST_ERRORS], summary, f"{why} (dotnet exit {(bad or codes)[0]}, {log}): {results}"]))
    if failed:
        raise Stop(3, f"dotnet called the run a success and {failed[0].removeprefix('failed: ')} failed: {results}")
    if broken:
        raise Stop(3, broken)
    return summary


def build(root: Path = ROOT, *, tests: str = "", only: str = "", temp: Path | None = None, scratch: Path | None = None, dotnet: str | None = None,
          limit: int = LIMIT, end: int = 30) -> Built:
    """Builds the sources of root and runs `all` or the `parity` tests, or `only` those that a filter names.
    temp, dotnet, limit and end are for the tests of this file."""
    if only and not FILTER.fullmatch(only):
        raise Stop(2, "a filter has letters, digits, spaces and ._~=!&|()*,+- alone, and does not begin with -")
    check_theme(root)
    found = tools()
    temp = temp or windows_temp(found)
    name = secrets.token_hex(8)
    run, out = temp / f"Heliograph-console-{name}", (scratch or scratch_folder()) / f"console-build-{name}"
    try:
        out.mkdir(parents=True)
    except OSError as error:
        raise Stop(3, f"the scratch folder cannot be written: {error}") from error
    steps, helper, ours = out / "steps.txt", None, False

    def windows(path) -> str:
        return answer([found["wslpath"], "-w", str(path)])

    def step(number: int, seconds: int) -> list[str]:
        """The words of this line of the script, or none when it ends or hangs without saying it."""
        until = time.monotonic() + seconds
        while True:
            over = helper.poll() is not None or time.monotonic() > until
            lines = steps.read_bytes().decode("utf-8", "replace").split("\n")
            if len(lines) > number:
                return lines[number - 1].split()
            if over:
                return []
            time.sleep(0.1)

    try:
        # A session of its own: an interrupt reaches this program alone, which then closes the pipe that the script watches.
        # The script speaks into a file: WSL ends a Windows program whose output nobody reads any more, and when this program
        # is killed the script still has to remove the folder.
        with steps.open("wb") as spoken:
            helper = subprocess.Popen(
                [found["powershell.exe"], "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", windows(Path(__file__).resolve().with_suffix(".ps1")),
                 "-Run", f"{windows(temp)}\\{run.name}", "-Dotnet", windows(dotnet or found["dotnet.exe"]), "-LimitSeconds", str(limit), "-EndSeconds", str(end),
                 *(["-Test", tests] if tests else []), *(["-Filter", only] if only else [])],
                stdin=subprocess.PIPE, stdout=spoken, stderr=spoken, cwd=temp, start_new_session=True)
        ours = step(1, SLACK) == ["ready"]
        if not ours:
            raise Stop(3, f"the Windows side of the build did not start in {run}: {first_words(steps)}")
        copy_sources(root, run)
        check_theme(run)  # the copy is what is built, and the checkout can have changed meanwhile
        helper.stdin.write(b"g")
        helper.stdin.flush()
        said = step(2, limit + end + SLACK)
        for log in ("sdk.log", "build.log", "test.log"):
            if (run / log).is_file():
                shutil.copyfile(run / log, out / log)
        log = out / "build.log"
        what, code = said if len(said) == 2 else ("", "")
        if what == "alive":
            raise Stop(3, f"processes of the build did not end within {end} s: {run}")
        if code == "limit":
            raise Stop(3, f"the build took longer than {limit} s and was ended: {out}")
        if what == "sdk" and code != "stopped":
            raise Stop(2, f"dotnet.exe chose no SDK 11.0: {first_words(out / 'sdk.log')}")
        if what not in ("build", "test") or code == "stopped":
            raise Stop(3, f"the Windows side of the build stopped: {' '.join(said) or 'it said nothing'}")
        if not log.is_file():
            raise Stop(3, f"the build wrote no {log.name}")
        if what == "build" and code != "0":
            raise Stop(1, "\n".join([*errors_in(log), f"the build failed (dotnet exit {code}): {log}"]))
        for name in ("results", "parity-out") if tests else ():
            try:
                (run / name).lstat()
            except FileNotFoundError:  # and no other error: a folder that cannot be looked at is not a missing one
                continue
            copy_tree(run, name, out, 3, names=1)
        program = take_program(run, out)
        if not tests:
            return Built(program, log)
        if what != "test" or not (out / "test.log").is_file():
            raise Stop(3, f"the tests did not run: {out}")
        return Built(program, log, out / "results", judge(out / "results", out / "test.log", code.split(","), tests))
    except (OSError, shutil.Error) as error:
        raise Stop(3, f"the build broke off: {error}") from error
    except KeyboardInterrupt:
        raise Stop(3, "the build was interrupted") from None
    finally:
        clear(helper, run if ours else None)
        steps.unlink(missing_ok=True)
        if not any(out.iterdir()):
            out.rmdir()  # nothing came back


def first_words(path: Path) -> str:
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n") if path.is_file() else []
    return next((line.strip() for line in lines if line.strip()), "it said nothing")


def clear(helper: subprocess.Popen | None, run: Path | None) -> None:
    """The script removes the run's folder; when it was killed, this does."""
    if helper:
        with contextlib.suppress(OSError):  # a script that is gone takes no more input
            helper.stdin.close()
        try:
            helper.wait(SLACK)
        except subprocess.TimeoutExpired:  # WSL waits for every Windows process that still holds the script's output
            helper.kill()
            helper.wait()
    if run and run.is_dir():
        shutil.rmtree(run, ignore_errors=True)
    if run and run.exists():
        print(f"console_build: warning: another program holds a file in {run}, which stays", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, usage=argparse.SUPPRESS, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--test", action="store_const", const="all", dest="tests", default="", help="run every test after the build")
    which.add_argument("--parity", action="store_const", const="parity", dest="tests", help="run the parity tests alone after the build")
    parser.add_argument("--filter", metavar="EXPR", help="run the tests that this names, by the filter of dotnet test")
    asked = parser.parse_args()
    if asked.filter is not None and not (asked.tests and asked.filter):
        parser.error("--filter needs an expression, and --test or --parity")
    try:
        built = build(tests=asked.tests, only=asked.filter or "")
    except Stop as stop:
        *more, last = str(stop).split("\n")
        print(*more, f"console_build: {last}", sep="\n", file=sys.stderr)
        return stop.code
    print(f"program: {built.program}\nlog: {built.log}")
    if built.results:
        print(f"{built.summary}\nresults: {built.results}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
