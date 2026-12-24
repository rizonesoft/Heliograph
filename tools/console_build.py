#!/usr/bin/env python3
"""Build the console (console/) with the .NET SDK of Windows, from WSL.

Usage:
    python3 tools/console_build.py

Each run copies console/, design/ and brand/ into a new folder in the Windows %TEMP%, builds there and removes it, so
nothing of an earlier run can pass for this one. tools/console_build.ps1 holds the Windows processes and ends them all.
The full log and the program come back to a new folder in the scratch folder; both paths are printed last.

Exit codes: 0 built, 1 the build has errors, 2 refused before a build was started, 3 something broke off after that.
A full build waits its turn: bosun run -- python3 tools/console_build.py
"""
from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".conclave"))
from local_settings import LocalSettingsError, read_local_settings  # noqa: E402

SOURCES = ("console", "design", "brand")
OUTPUT = "console/src/Heliograph.Console/bin/Release/net11.0-windows"
PROGRAM = ("Heliograph.Console.exe", "Heliograph.Console.dll", "Heliograph.Console.deps.json",
           "Heliograph.Console.runtimeconfig.json", "Heliograph.Console.Core.dll")
LIMIT = 15 * 60  # seconds for one build
SLACK = 30  # seconds that the script has to start and to remove the folder
MOST_ERRORS = 20


class Stop(Exception):
    def __init__(self, code: int, line: str):
        super().__init__(line)
        self.code = code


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
    if sys.version_info < (3, 12):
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
    try:
        named = read_local_settings(ROOT).get("paths", {}).get("scratch")
    except LocalSettingsError as error:
        raise Stop(2, str(error)) from error
    return Path(named or tempfile.gettempdir())


def copy_sources(root: Path, run: Path) -> None:
    for name in SOURCES:
        for folder, folders, files in os.walk(root / name, onerror=_raise):
            here = Path(folder)
            folders[:] = [f for f in folders if f not in ("bin", "obj")]
            for entry in (*folders, *files):
                if not stat.S_ISDIR(mode := (here / entry).lstat().st_mode) and not stat.S_ISREG(mode):
                    raise Stop(2, f"{(here / entry).relative_to(root)} is a link or no plain file, and is not followed")
            to = run / here.relative_to(root)
            to.mkdir()
            for entry in files:
                shutil.copyfile(here / entry, to / entry)


def _raise(error: OSError):
    raise error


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


def build(root: Path = ROOT, *, temp: Path | None = None, scratch: Path | None = None, dotnet: str | None = None,
          limit: int = LIMIT, end: int = 30) -> tuple[Path, Path]:
    """Builds the sources of root; gives the program's folder and the log. temp, dotnet, limit and end are for the tests."""
    found = tools()
    temp = temp or windows_temp(found)
    name = f"Heliograph-console-{secrets.token_hex(8)}"
    run, helper = temp / name, None
    out = (scratch or scratch_folder()) / name
    steps = out / "steps.txt"
    try:
        out.mkdir(parents=True)
    except OSError as error:
        raise Stop(3, f"the scratch folder cannot be written: {error}") from error
    try:
        run.mkdir()
        copy_sources(root, run)
        shutil.copyfile(Path(__file__).with_suffix(".ps1"), run / "console_build.ps1")

        def windows(path) -> str:
            return answer([found["wslpath"], "-w", str(path)])

        # A session of its own: an interrupt reaches this program alone, which then closes the pipe that the script watches.
        # The script speaks into a file: WSL ends a Windows program whose output nobody reads any more, and when this program
        # is killed the script still has to remove the folder.
        with steps.open("wb") as spoken:
            helper = subprocess.Popen(
                [found["powershell.exe"], "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", windows(run / "console_build.ps1"),
                 "-Run", windows(run), "-Dotnet", windows(dotnet or found["dotnet.exe"]), "-LimitSeconds", str(limit), "-EndSeconds", str(end)],
                stdin=subprocess.PIPE, stdout=spoken, stderr=spoken, cwd=temp, start_new_session=True)
        most = time.monotonic() + limit + end + SLACK  # the script keeps its own limits; this one is for a script that hangs
        while helper.poll() is None and b"\n" not in steps.read_bytes() and time.monotonic() < most:
            time.sleep(0.1)
        said = steps.read_bytes().decode("utf-8", "replace").partition("\n")[0].split()
        for log in ("sdk.log", "build.log"):
            if (run / log).is_file():
                shutil.copyfile(run / log, out / log)
        log = out / "build.log"
        match said:
            case ["build", "0"]:
                return take_program(run, out), log
            case ["build", code] if code.lstrip("-").isdigit():
                raise Stop(1, "\n".join([*errors_in(log), f"the build failed (dotnet exit {code}): {log}"]))
            case ["sdk", code] if code.lstrip("-").isdigit():
                raise Stop(2, f"dotnet.exe finds no SDK 11.0, which console/global.json asks for: {out / 'sdk.log'}")
            case [_, "limit"]:
                raise Stop(3, f"the build took longer than {limit} s and was ended: {out}")
            case ["alive", _]:
                raise Stop(3, f"processes of the build did not end within {end} s: {run}")
            case _:
                raise Stop(3, f"the Windows side of the build stopped: {' '.join(said) or 'it said nothing'}")
    except (OSError, shutil.Error) as error:
        raise Stop(3, f"the build broke off: {error}") from error
    except KeyboardInterrupt:
        raise Stop(3, "the build was interrupted") from None
    finally:
        clear(helper, run)
        steps.unlink(missing_ok=True)
        if out.is_dir() and not any(out.iterdir()):
            out.rmdir()  # nothing came back


def clear(helper: subprocess.Popen | None, run: Path) -> None:
    """The script removes the run's folder; without one, or when it was killed, this does."""
    if helper:
        if not helper.stdin.closed:
            helper.stdin.close()
        try:
            helper.wait(SLACK)
        except subprocess.TimeoutExpired:  # WSL waits for every Windows process that still holds the script's output
            helper.kill()
            helper.wait()
    if run.is_dir():
        shutil.rmtree(run, ignore_errors=True)
    if run.exists():
        print(f"console_build: warning: another program holds a file in {run}, which stays", file=sys.stderr)


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    try:
        program, log = build()
    except Stop as stop:
        *more, last = str(stop).split("\n")
        print(*more, f"console_build: {last}", sep="\n", file=sys.stderr)
        return stop.code
    print(f"program: {program}\nlog: {log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
