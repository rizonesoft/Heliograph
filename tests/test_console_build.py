"""D02 T01 §1 and §2: the console builds and is tested with the .NET SDK of Windows from WSL, and nothing of a run outlives it."""
import ast
import contextlib
import errno
import io
import json
import os
import re
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as xml
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import console_build  # noqa: E402
import console_tokens  # noqa: E402

CORE, WPF = "console/src/Heliograph.Console.Core", "console/src/Heliograph.Console"
HERE = all(shutil.which(name) for name in ("wslpath", "cmd.exe", "powershell.exe", "dotnet.exe"))


def powershell(command, timeout=60):
    """What these words of PowerShell print. A command that fails is an error here, and never an empty answer."""
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", f"$ErrorActionPreference = 'Stop'; {command}; 'asked and answered'"],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, cwd="/mnt/c")
    said, end, _ = r.stdout.decode("utf-8", "replace").replace("\r", "").rpartition("asked and answered")
    if r.returncode or not end:
        raise AssertionError(f"PowerShell gave no answer: {r.stdout + r.stderr}")
    return said.strip()


def windows(path):
    return subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.windows_temp = console_build.windows_temp(console_build.tools())

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="helio console ")  # a space in every path of these tests
        self.addCleanup(folder.cleanup)
        self.here = Path(folder.name)
        self.scratch = self.here / "scratch"
        self.temp = self.windows_temp / f"helio console test {secrets.token_hex(4)}"
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp, True)

    def checkout(self, name="check out"):
        root = self.here / name
        for part in console_build.SOURCES:
            shutil.copytree(ROOT / part, root / part, ignore=shutil.ignore_patterns("bin", "obj"))
        return root

    def bare(self):
        """A checkout with one file in each folder, for a dotnet that is not one."""
        root = self.here / "bare"
        for part in console_build.SOURCES:
            (root / part).mkdir(parents=True)
            (root / part / "file.txt").write_text("text")
        for part in ("design/tokens.json", console_tokens.FOLDER):  # the build asks for the theme files first
            (root / part).parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree if (ROOT / part).is_dir() else shutil.copyfile)(ROOT / part, root / part)
        return root

    def fake(self, body):
        """A dotnet that says it is SDK 11 and then runs these lines of PowerShell; $here is the folder of its files, and
        what the tool asked of dotnet stands in HELIO_ASKED."""
        (self.temp / "core").mkdir(exist_ok=True)
        (self.temp / "fake.ps1").write_text(f"$ErrorActionPreference = 'Stop'\n$here = '{windows(self.temp)}'\n{body}\n")
        path = self.temp / "fake.cmd"
        path.write_text('@if "%1"=="--version" (echo 11.0.100& exit /b 0)\r\n@set "HELIO_ASKED=%*"\r\n@powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0fake.ps1"\r\n')
        return str(path)

    def build(self, root, **more):
        """The result of one build: its exit code and what it says."""
        try:
            built = console_build.build(root, temp=self.temp, scratch=self.scratch, **more)
        except console_build.Stop as stop:
            return stop.code, str(stop)
        return 0, (built if more.get("tests") else (built.program, built.log))

    def command(self, *words):
        """The command as a person runs it, with the folder of this test for %TEMP%. It ends with everything it started."""
        env = {**os.environ, "TEMP": str(self.temp), "WSLENV": "TEMP/p", "TMPDIR": str(self.here)}
        tool = subprocess.Popen([sys.executable, str(ROOT / "tools/console_build.py"), *words], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        try:
            out, err = tool.communicate(timeout=300)
        except BaseException:
            tool.kill()  # the Windows side sees it, ends its processes and removes the folder
            tool.communicate()
            until = time.monotonic() + 60
            while self.runs() and time.monotonic() < until:
                time.sleep(0.2)
            self.assertEqual(self.runs(), [])
            raise
        return tool.returncode, out, err

    def runs(self):
        return [p.name for p in self.temp.glob("Heliograph-console-*")]

    # A fake that starts a child, writes who the two and the script are, and goes on for five minutes.
    CHILD = """
$child = Start-Process powershell.exe -ArgumentList '-NoProfile', '-Command', 'Start-Sleep 300' -NoNewWindow -PassThru
$me = Get-Process -Id $PID
$shell = (Get-CimInstance Win32_Process -Filter "ProcessId=$PID").ParentProcessId
$script = (Get-CimInstance Win32_Process -Filter "ProcessId=$shell").ParentProcessId
"$PID $($me.StartTime.Ticks) $($child.Id) $($child.StartTime.Ticks) $script" | Set-Content -Encoding ascii "$here\\part.txt"
Rename-Item "$here\\part.txt" 'ids.txt'
"""

    def ids(self):
        path = self.temp / "ids.txt"
        for _ in range(1200):
            if path.is_file():
                me, mine, child, its, script = path.read_text().split()
                self.addCleanup(self.end, [(me, mine), (child, its)])
                return [(me, mine), (child, its)], script
            time.sleep(0.1)
        self.fail("the fake did not start")

    @staticmethod
    def end(processes):
        """Nothing a test starts outlives it, also when the build that should have ended it does not."""
        powershell("; ".join(f"Get-Process -Id {pid} -ErrorAction SilentlyContinue | Where-Object {{ $_.StartTime.Ticks -eq {ticks} }} | Stop-Process -Force" for pid, ticks in processes))

    def left(self, processes, wait=20):
        """Which of these processes, by id and start time, still run after a while."""
        until = time.monotonic() + wait
        while True:
            alive = [p for p in processes if powershell(f"Get-Process | Where-Object Id -eq {p[0]} | ForEach-Object {{ $_.StartTime.Ticks }}") == p[1]]
            if not alive or time.monotonic() > until:
                return alive

    def started(self, root, dotnet):
        """The tool in a process of its own, which a test can end. A shell that starts the tests in the background has them
        ignore an interrupt, and so would the tool, as it should; here it is one that a person started."""
        code = f"import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); sys.path.insert(0, {str(ROOT / 'tools')!r}); import console_build as c\nfrom pathlib import Path as P\n" \
               f"try: c.build(P({str(root)!r}), temp=P({str(self.temp)!r}), scratch=P({str(self.scratch)!r}), dotnet={dotnet!r})\n" \
               "except c.Stop as stop: print(stop); sys.exit(stop.code)"
        process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process


@unittest.skipUnless(HERE, "the console is built in WSL with the .NET SDK of Windows")
class ConsoleBuild(Case):
    def test_the_build(self):
        root = self.checkout()
        (root / WPF / "obj").mkdir()
        (root / WPF / "obj/stale.cs").write_text("this is no C#")
        code, said = self.build(root)
        self.assertEqual(code, 0, said)
        program, log = said
        self.assertIn("Build succeeded", log.read_text(errors="replace"))
        self.assertEqual(sorted(set(console_build.PROGRAM) - {p.name for p in program.iterdir()}), [])
        self.assertEqual(self.runs(), [])
        core = (program / "Heliograph.Console.Core.dll").read_bytes()
        self.assertIn(b"System.Runtime", core)  # the names of what it needs are in it
        self.assertEqual([n for n in (b"PresentationFramework", b"PresentationCore", b"WindowsBase", b"System.Windows") if n in core], [])
        exe = (program / "Heliograph.Console.exe").read_bytes()
        self.assertEqual(struct.unpack_from("<H", exe, struct.unpack_from("<I", exe, 0x3C)[0] + 24 + 68)[0], 2)  # no console window
        icon = (ROOT / "brand/icon.ico").read_bytes()
        size, offset = struct.unpack_from("<II", icon, 6 + 8)
        self.assertIn(icon[offset:offset + size], exe)
        library = (program / "Heliograph.Console.dll").read_bytes()
        self.assertIn("shell/mainwindow.baml".encode("utf-16-le"), library)  # the window's page
        self.assertNotIn("Shell/MainWindow.xaml".encode("utf-16-le"), library)  # App.xaml opens no window: App.OnStartup does, after the theme
        needs = {f["name"]: f["version"] for f in json.loads((program / "Heliograph.Console.runtimeconfig.json").read_text())["runtimeOptions"]["frameworks"]}
        self.assertTrue(needs["Microsoft.WindowsDesktop.App"].startswith("11.0"), needs)

    def test_the_command(self):
        """The command as a person runs it: two paths last, and both lead to what they say."""
        code, out, err = self.command()
        self.assertEqual(code, 0, err)
        program, log = (Path(re.fullmatch(name + ": (.*)", line).group(1)) for name, line in zip(("program", "log"), out.splitlines()[-2:], strict=True))
        self.assertTrue((program / "Heliograph.Console.exe").is_file() and log.is_file())
        r = subprocess.run([sys.executable, str(ROOT / "tools/console_build.py")], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual((r.returncode, r.stdout, len(r.stderr.splitlines())), (2, "", 1), r.stderr)

    def test_the_projects(self):
        root = self.checkout()
        solution = (root / "console/Heliograph.Console.sln").read_text()
        for project, target, desktop in ((CORE, "net11.0", ""), (WPF, "net11.0-windows", "true")):
            name = Path(project).name
            self.assertIn(f'"src\\{name}\\{name}.csproj"', solution)
            guid = re.search(rf'"{re.escape(name)}\.csproj"|"{re.escape(name)}", "[^"]*", "(\{{[^"]*\}})"', solution).group(1)
            self.assertIn(f"{guid}.Release|Any CPU.Build.0 = Release|Any CPU", solution)
            asked = "TargetFramework,Nullable,TreatWarningsAsErrors,LangVersion,Deterministic,RestorePackagesWithLockFile,UseWPF,UseWindowsForms"
            # through the tool, whose job ends what a hanging SDK would leave
            self.build(root, dotnet=self.fake(f"& dotnet.exe msbuild src/{name}/{name}.csproj -p:Configuration=Release '-getProperty:{asked}' | Set-Content \"$here\\said.json\""))
            found = json.loads((self.temp / "said.json").read_text(encoding="utf-8-sig"))["Properties"]
            self.assertEqual([found[p].lower() for p in asked.split(",")], [target, "enable", "true", "latest", "true", "true", desktop, desktop], name)
        (root / "console/global.json").write_text('{"sdk": {"version": "12.0.100", "rollForward": "latestFeature"}}')
        code, said = self.build(root)
        self.assertEqual((code, "chose no SDK 11.0" in said), (2, True), said)
        newer = self.temp / "newer.cmd"  # where an SDK 12 is there, it answers, and is refused all the same
        newer.write_text("@echo 12.0.100\r\n")
        self.assertEqual(self.build(self.bare(), dotnet=str(newer)), (2, "dotnet.exe chose no SDK 11.0: 12.0.100"))
        self.assertEqual(self.runs(), [])

    def test_core_has_no_desktop(self):
        """The core needs the plain framework alone, and its target makes the SDK refuse the desktop in it."""
        root = self.checkout()
        name = Path(CORE).name
        self.build(root, dotnet=self.fake(f"& dotnet.exe build src/{name}/{name}.csproj -c Release --disable-build-servers -p:RestoreLockedMode=true\n"
                                          f"Copy-Item -Recurse src/{name}/bin, src/{name}/obj \"$here\\core\""))
        frameworks = json.loads((self.temp / "core/obj/project.assets.json").read_text(encoding="utf-8-sig"))["project"]["frameworks"]
        self.assertEqual([list(f["frameworkReferences"]) for f in frameworks.values()], [["Microsoft.NETCore.App"]])
        written = [p for p in (self.temp / "core").rglob("*") if p.is_file()]
        self.assertLessEqual({f"{name}.dll", f"{name}.pdb", f"{name}.deps.json", "project.assets.json", f"{name}.csproj.nuget.g.props"}, {p.name for p in written})
        desktop = ("Microsoft.WindowsDesktop", "PresentationFramework", "PresentationCore", "System.Windows.Forms")
        self.assertEqual([(p.name, n) for p in written for n in desktop if n.encode() in (b := p.read_bytes()) or n.encode("utf-16-le") in b], [])
        project = root / CORE / "Heliograph.Console.Core.csproj"
        project.write_text(project.read_text().replace("<ImplicitUsings>", "<UseWPF>true</UseWPF>\n    <ImplicitUsings>"))
        code, said = self.build(root)
        self.assertEqual((code, "NETSDK1136" in said), (1, True), said)

    def test_a_warning_fails_the_build(self):
        root = self.checkout()
        (root / CORE / "Unused.cs").write_text("static class Unused { static void Look() { int never; } }\n")
        code, said = self.build(root)
        self.assertEqual((code, "Unused.cs" in said, "CS0168" in said), (1, True, True), said)
        self.assertEqual(self.runs(), [])

    def test_a_package_outside_the_lock_is_refused(self):
        root = self.checkout()
        project = root / CORE / "Heliograph.Console.Core.csproj"
        project.write_text(project.read_text().replace("</Project>", '<ItemGroup><PackageReference Include="Newtonsoft.Json" Version="13.0.3" /></ItemGroup></Project>'))
        before = (root / CORE / "packages.lock.json").read_bytes()
        dotnet = self.fake(f"cmd /d /c \"dotnet.exe $env:HELIO_ASKED\"\n$code = $LASTEXITCODE\nCopy-Item '{CORE.removeprefix('console/')}/packages.lock.json' $here\nexit $code")
        code, said = self.build(root, dotnet=dotnet)  # the real build, as the tool asks for it, and then the lock file that it read
        self.assertEqual((code, "NU1004" in said), (1, True), said)
        self.assertEqual((self.temp / "packages.lock.json").read_bytes(), before)
        self.assertEqual((root / CORE / "packages.lock.json").read_bytes(), before)

    def test_many_errors_are_cut_to_twenty_lines(self):
        root = self.checkout()
        (root / CORE / "Many.cs").write_text("static class Many\n{\n" + "".join(f'    static int n{i} = "x";\n' for i in range(25)) + "}\n")
        code, said = self.build(root)
        lines = said.splitlines()
        self.assertEqual((code, len(lines)), (1, console_build.MOST_ERRORS + 1), said)
        self.assertTrue(all("CS0029" in line for line in lines[:-1]), said)
        log = Path(lines[-1].split("): ", 1)[1]).read_text(errors="replace")
        self.assertEqual({int(n) for n in re.findall(r"Many\.cs\((\d+),", log)}, set(range(3, 28)))

    def test_a_success_without_a_program(self):
        output = console_build.OUTPUT.removeprefix("console/").replace("/", "\\")
        for without in (*console_build.PROGRAM, None):
            names = [] if without is None else [n for n in console_build.PROGRAM if n != without]
            made = "".join(f"Set-Content '{output}\\{n}' 'x'\n" for n in names)
            code, said = self.build(self.bare(), dotnet=self.fake(f"[void](New-Item -ItemType Directory '{output}')\n{made}exit 0" if without else "exit 0"))
            with self.subTest(without=without):
                self.assertEqual((code, "wrote no " + (without or console_build.PROGRAM[0]) in said), (3, True), said)
                self.assertEqual((self.runs(), list(self.scratch.glob("*/program*"))), ([], []))
            shutil.rmtree(self.here / "bare")

    def test_refusals_and_failures(self):
        which = shutil.which
        for name in ("wslpath", "cmd.exe", "powershell.exe", "dotnet.exe"):
            with self.subTest(missing=name), mock.patch.object(console_build.shutil, "which", lambda n, gone=name: None if n == gone else which(n)):
                code, said = self.build(ROOT)
                self.assertEqual((code, said.startswith(name + " is not on PATH")), (2, True), said)
        with self.subTest("an older Python"), mock.patch.object(console_build.sys, "version_info", (3, 11)):
            self.assertEqual(self.build(ROOT), (2, "Python 3.12 or newer is needed"))
        with self.subTest("Windows does not answer"), mock.patch.object(console_build.shutil, "which", lambda n: "/usr/bin/false" if n == "cmd.exe" else which(n)):
            with self.assertRaises(console_build.Stop) as caught:
                console_build.windows_temp(console_build.tools())
            self.assertEqual((caught.exception.code, "does not answer from WSL" in str(caught.exception)), (2, True))
        root = self.bare()
        with self.subTest("a link among the sources"):
            (root / "design/link").symlink_to("/etc/hostname")
            code, said = self.build(root)
            self.assertEqual((code, "design/link is a link" in said), (2, True), said)
            (root / "design/link").unlink()
        for part in console_build.SOURCES:
            with self.subTest("a source folder that is a link", part=part):
                (root / part).rename(self.here / "elsewhere")
                (root / part).symlink_to(self.here / "elsewhere")
                self.assertEqual(self.build(root), (2, f"{part} is a link or no folder, and is not followed"))
                (root / part).unlink()
                (self.here / "elsewhere").rename(root / part)
        for paths in (1, {"scratch": 42}):
            with self.subTest("settings that name no path", paths=paths), mock.patch.dict(sys.modules):
                sys.path.insert(0, str(ROOT / ".conclave"))
                self.addCleanup(sys.path.remove, str(ROOT / ".conclave"))
                import local_settings
                with mock.patch.object(local_settings, "read_local_settings", lambda root, paths=paths: {"paths": paths}), self.assertRaises(console_build.Stop) as caught:
                    console_build.scratch_folder()
                self.assertEqual((caught.exception.code, str(caught.exception)), (2, "paths.scratch in the local settings is no path"))
        with self.subTest("a folder of that name that is not ours"), mock.patch.object(console_build.secrets, "token_hex", lambda n: "taken"):
            (self.temp / "Heliograph-console-taken").mkdir()
            (self.temp / "Heliograph-console-taken/theirs.txt").write_text("theirs")
            code, said = self.build(root)
            self.assertEqual((code, "did not start in" in said), (3, True), said)
            self.assertEqual((self.temp / "Heliograph-console-taken/theirs.txt").read_text(), "theirs")
            shutil.rmtree(self.temp / "Heliograph-console-taken")
        with self.subTest("the scratch folder is the Windows one"):
            with self.assertRaises(console_build.Stop) as caught:
                console_build.build(root, temp=self.temp, scratch=self.temp, dotnet=self.fake("exit 7"))
            self.assertEqual((caught.exception.code, "dotnet exit 7" in str(caught.exception)), (1, True))
            for made in self.temp.glob("console-build-*"):
                shutil.rmtree(made)
        with self.subTest("a source that cannot be read"):
            (root / "design/file.txt").chmod(0)
            code, said = self.build(root)
            self.assertEqual((code, "design/file.txt" in said), (3, True), said)
            (root / "design/file.txt").chmod(0o644)
        with self.subTest("no Windows folder"):
            with self.assertRaises(console_build.Stop) as caught:
                console_build.build(root, temp=self.temp / "gone", scratch=self.scratch)
            self.assertEqual((caught.exception.code, "gone" in str(caught.exception)), (3, True))
        with self.subTest("no scratch folder"):
            (self.here / "file").write_text("")
            with self.assertRaises(console_build.Stop) as caught:
                console_build.build(root, temp=self.temp, scratch=self.here / "file")
            self.assertEqual((caught.exception.code, str(self.here / "file") in str(caught.exception)), (3, True))
        self.assertEqual((self.runs(), list(self.scratch.glob("*"))), ([], []))

        output = console_build.OUTPUT.removeprefix("console/").replace("/", "\\")
        good = self.fake(f"[void](New-Item -ItemType Directory '{output}')\n" + "".join(f"Set-Content '{output}\\{n}' 'x'\n" for n in console_build.PROGRAM) + "exit 0")
        with self.subTest("a full disk while the program comes back"):
            real, copied = shutil.copyfile, []

            def full(source, target, **more):
                if "program.part" in str(target):
                    if copied:
                        raise OSError(errno.ENOSPC, "No space left on device", str(target))
                    copied.append(target)
                return real(source, target, **more)

            with mock.patch.object(console_build.shutil, "copyfile", full):
                code, said = self.build(root, dotnet=good)
            self.assertEqual((code, "No space left" in said, len(copied)), (3, True, 1), said)
            self.assertEqual((self.runs(), list(self.scratch.glob("*/program*"))), ([], []))
        with self.subTest("processes that outlive their limit"):
            code, said = self.build(root, dotnet=good, end=0)
            self.assertEqual((code, "did not end within 0 s" in said), (3, True), said)
        with self.subTest("a success whose log is gone"):
            # the log is open while the fake runs, so what is asked for is what the tool does when it is not there
            real = Path.is_file
            with mock.patch.object(console_build.Path, "is_file", lambda p: p.name != "build.log" and real(p)):
                self.assertEqual(self.build(root, dotnet=good), (3, "the build wrote no build.log"))
        with self.subTest("and the same build works"):
            self.assertEqual(self.build(root, dotnet=good)[0], 0)

    def test_the_copy_is_checked(self):
        """A token that changes between the first check and the copying does not get into a program with the old theme."""
        root, real = self.checkout(), console_build.copy_sources

        def changed(source, run):
            path = source / "design/tokens.json"
            path.write_text(path.read_text().replace('"badge": 22', '"badge": 23'))
            real(source, run)

        with mock.patch.object(console_build, "copy_sources", changed):
            code, said = self.build(root, dotnet=self.fake("Set-Content \"$here\\started.txt\" 'x'\nexit 0"))
        self.assertEqual((code, said.splitlines()[0]), (2, "Tokens.Shared.xaml: Size.badge is not what the tokens say"), said)
        self.assertEqual((self.runs(), (self.temp / "started.txt").exists()), ([], False))

    def test_a_held_folder_is_a_warning(self):
        output = console_build.OUTPUT.removeprefix("console/").replace("/", "\\")
        dotnet = self.fake("(Get-Location).Path | Set-Content -Encoding ascii \"$here\\part.txt\"\nRename-Item \"$here\\part.txt\" 'where.txt'\n"
                           "while (-not (Test-Path \"$here\\go.txt\")) { Start-Sleep -Milliseconds 50 }\n"
                           f"[void](New-Item -ItemType Directory '{output}')\n" + "".join(f"Set-Content '{output}\\{n}' 'x'\n" for n in console_build.PROGRAM) + "exit 0")
        result, said = [], io.StringIO()
        with contextlib.redirect_stderr(said):
            tool = threading.Thread(target=lambda: result.append(self.build(self.bare(), dotnet=dotnet)))
            tool.start()
            until = time.monotonic() + 60
            while not (self.temp / "where.txt").is_file() and time.monotonic() < until:
                time.sleep(0.1)
            held = (self.temp / "where.txt").read_text().strip() + "\\file.txt"
            holder = subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", f"$f = [IO.File]::Open('{held}', 'Open', 'Read', 'None'); 'held'; [void][Console]::In.ReadLine()"],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd="/mnt/c")
            try:
                self.assertEqual(holder.stdout.readline().strip(), b"held")
                (self.temp / "go.txt").write_text("")
                tool.join(90)
            finally:
                holder.communicate(b"\n", timeout=30)
        self.assertEqual(result[0][0], 0, result)
        self.assertIn("another program holds a file in", said.getvalue())

    def test_no_process_is_left(self):
        root = self.bare()
        endless = self.CHILD + "Start-Sleep 300"

        def again():
            for name in ("ids.txt", "go.txt"):
                (self.temp / name).unlink(missing_ok=True)

        with self.subTest("the time limit"):
            result = []
            tool = threading.Thread(target=lambda: result.append(self.build(root, dotnet=self.fake(endless), limit=12)))
            tool.start()
            processes, _ = self.ids()
            tool.join(90)
            self.assertEqual((result[0][0], "longer than 12 s" in result[0][1]), (3, True), result)
            self.assertEqual((self.left(processes, 0), self.runs()), ([], []))
        for how in (signal.SIGINT, signal.SIGKILL):
            again()
            with self.subTest(how=how):
                process = self.started(root, self.fake(endless))
                processes, _ = self.ids()
                self.assertEqual(self.left(processes, 0), processes)  # they run
                process.send_signal(how)
                said = process.communicate(timeout=60)[0].decode()
                self.assertEqual((process.returncode, "interrupted" in said), (3, True) if how == signal.SIGINT else (-9, False), said)
                self.assertEqual(self.left(processes), [])
                until = time.monotonic() + 20
                while self.runs() and time.monotonic() < until:
                    time.sleep(0.2)
                self.assertEqual(self.runs(), [])
        again()
        with self.subTest("the script killed"):
            result = []
            tool = threading.Thread(target=lambda: result.append(self.build(root, dotnet=self.fake(endless))))
            tool.start()
            processes, script = self.ids()
            subprocess.run(["taskkill.exe", "/F", "/PID", script], capture_output=True, cwd="/mnt/c", timeout=30)
            tool.join(60)
            self.assertEqual((result[0][0], "the Windows side of the build stopped" in result[0][1]), (3, True), result)
            self.assertEqual(self.left(processes), [])
        again()
        with self.subTest("a parent that ends before its child"):
            code, said = self.build(root, dotnet=self.fake(self.CHILD + "exit 0"))
            processes, _ = self.ids()
            self.assertEqual((code, "wrote no" in said), (3, True), said)
            self.assertEqual((self.left(processes, 0), self.runs()), ([], []))

    def test_a_tool_killed_while_it_copies_leaves_nothing(self):
        root = self.bare()
        code = f"import sys, time; sys.path.insert(0, {str(ROOT / 'tools')!r}); import console_build as c\nfrom pathlib import Path as P\n" \
               "real = c.shutil.copyfile\ndef slow(a, b): real(a, b); print('copied', flush=True); time.sleep(60)\n" \
               f"c.shutil.copyfile = slow\nc.build(P({str(root)!r}), temp=P({str(self.temp)!r}), scratch=P({str(self.scratch)!r}))"
        process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        try:
            self.assertEqual(process.stdout.readline(), b"copied\n")
            self.assertEqual(len(self.runs()), 1)
        finally:
            process.kill()
            process.communicate(timeout=30)
        until = time.monotonic() + 20
        while self.runs() and time.monotonic() < until:
            time.sleep(0.2)
        self.assertEqual(self.runs(), [])

    def test_an_older_python_is_told_so(self):
        """The file is read by Python 3.8 and says what it needs before it imports what that one lacks."""
        path = ROOT / "tools/console_build.py"
        ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 8))
        r = subprocess.run([sys.executable, "-c", "from tools import console_build"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))  # and it is loaded as a module of the repository too
        code = f"import runpy, sys; sys.version_info = (3, 10); sys.modules['tomllib'] = None; sys.argv = ['console_build.py']; runpy.run_path({str(path)!r}, run_name='__main__')"
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (2, "console_build: Python 3.12 or newer is needed\n"))

    def test_nothing_starts_when_the_script_dies_first(self):
        run = self.temp / "Heliograph-console-held"
        dotnet = self.temp / "early.cmd"
        dotnet.write_text('@echo started> "%~dp0started.txt"\r\n')
        script = subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", windows(ROOT / "tools/console_build.ps1"), "-Run", windows(run),
                                   "-Dotnet", windows(dotnet), "-HoldSeconds", "120"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd="/mnt/c")
        try:
            self.assertEqual(script.stdout.readline().strip(), b"ready")
            (run / "console").mkdir()
            script.stdin.write(b"g")
            script.stdin.flush()
            word, waiting = script.stdout.readline().split()
            self.assertEqual(word, b"waiting")
            started, parent = powershell(f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={int(waiting)}'; \"$((Get-Process -Id {int(waiting)}).StartTime.Ticks) $($p.ParentProcessId)\"").split()
            subprocess.run(["taskkill.exe", "/F", "/PID", parent], capture_output=True, cwd="/mnt/c", timeout=30)
            self.assertEqual(self.left([(waiting.decode(), started)]), [])
        finally:
            script.communicate(timeout=30)
        self.assertFalse((self.temp / "started.txt").exists())

    def test_two_builds(self):
        """The one is killed with a real build done and its processes alive, while the other compiles; the other goes on to its end."""
        root = self.checkout()
        real = "& dotnet.exe build Heliograph.Console.sln -c Release -m:2 --disable-build-servers -p:RestoreLockedMode=true\nif ($LASTEXITCODE) { exit $LASTEXITCODE }\n"
        first = self.started(root, self.fake(real + self.CHILD + "Start-Sleep 300"))
        processes, _ = self.ids()
        self.assertEqual(len(self.runs()), 1)
        result = []
        second = threading.Thread(target=lambda: result.append(self.build(root)))
        second.start()
        until = time.monotonic() + 60
        while len(list(self.temp.glob(f"*/{WPF}/obj/Release"))) < 2:
            self.assertLess(time.monotonic(), until, "the second build did not begin to compile")
        self.assertEqual((self.left(processes, 0), result), (processes, []))  # both are at work
        first.kill()
        second.join(300)
        self.assertEqual(result[0][0], 0, result)
        self.assertEqual(self.left(processes), [])

    def test_the_outputs_are_ignored(self):
        for name in ("bin/x", "obj/x"):
            self.assertEqual(subprocess.run(["git", "check-ignore", "-q", f"{WPF}/{name}"], cwd=ROOT).returncode, 0, name)


@unittest.skipUnless(HERE, "the console is tested in WSL with the .NET SDK of Windows")
class ConsoleTests(Case):
    TESTS, PARITY = "console/tests/Heliograph.Console.Tests", "console/tests/Heliograph.Console.Parity"
    # The suite grows with each section. These tests count with the smoke tests alone, named by a filter.
    ONLY = "FullyQualifiedName~SmokeTests|FullyQualifiedName~"
    SMOKE = {"Heliograph.Console.Tests.SmokeTests.Core_builds", "Heliograph.Console.Parity.SmokeTests.Runs_on_sta",
               "Heliograph.Console.Parity.SmokeTests.Finds_the_design", "Heliograph.Console.Parity.SmokeTests.Wpf_has_one_thread"}
    ALL, OF_PARITY = len(SMOKE), sum(".Parity." in name for name in SMOKE)

    def run_tests(self, root, tests="all", **more):
        return self.build(root, tests=tests, **more)

    def folder(self):
        """The one folder that came back."""
        found = list(self.scratch.glob("console-build-*"))
        self.assertEqual(len(found), 1)
        return found[0]

    @staticmethod
    def results(folder):
        return {one.get("testName"): one for file in folder.glob("*/*.trx") for one in xml.parse(file).getroot().iterfind("{*}Results/{*}UnitTestResult")}

    @contextlib.contextmanager
    def whole_log(self, *ends):
        """The log that comes back is the one of Windows, byte for byte, and holds for each project, in this order, its
        opening and its summary; `ends` has a project and the word of its summary."""
        copy, there = shutil.copyfile, []

        def seen(source, target, **more):
            if Path(source).name == "test.log":
                there.append(Path(source).read_bytes())
            return copy(source, target, **more)

        with mock.patch.object(console_build.shutil, "copyfile", seen):
            yield
        back = (self.folder() / "test.log").read_bytes()
        self.assertEqual([back], there)
        marks = re.findall(r"^(?:Running tests from \S.*?\\([\w.]+)\.dll|Test run summary: (\w+)!)", back.decode("utf-8", "replace"), re.M)
        self.assertEqual([a or b for a, b in marks], [word for end in ends for word in end])

    def test_the_tests(self):
        code, out, err = self.command("--test")
        self.assertEqual(code, 0, err)
        said = dict(line.split(": ", 1) for line in out.splitlines())
        self.assertEqual(list(said), ["program", "log", "tests", "results"])
        found = self.results(Path(said["results"]))
        self.assertLessEqual(self.SMOKE | {f'Heliograph.Console.Parity.TokenTests.Every_key_is_its_token(theme: "{t}")' for t in ("Light", "Dark")}, set(found))
        self.assertEqual({one.get("outcome") for one in found.values()}, {"Passed"})
        self.assertEqual(said["tests"], f"{len(found)} passed, 0 failed, 0 skipped")

    def test_a_failing_test(self):
        root = self.checkout()
        smoke = root / self.TESTS / "SmokeTests.cs"
        smoke.write_text(smoke.read_text().replace('Assert.Equal("Heliograph.Console.Core"', 'Assert.Equal("Another"'))
        code, said = self.run_tests(root, only=self.ONLY + "SmokeTests")
        lines = said.splitlines()
        self.assertEqual((code, lines[:-1]), (1, ["failed: Heliograph.Console.Tests.SmokeTests.Core_builds", f"tests: {self.ALL - 1} passed, 1 failed, 0 skipped"]), said)
        self.assertIn(str(self.folder() / "results"), lines[-1])
        self.assertEqual(self.runs(), [])

    def test_a_failing_parity_test(self):
        root = self.checkout()
        (root / self.PARITY / "Broken.cs").write_text("""using System.IO;
using Xunit;
namespace Heliograph.Console.Parity;
public sealed class Broken
{
    [Fact] public void Differs() => Sta.Run(() =>
    {
        var images = Path.Combine(Environment.GetEnvironmentVariable("HELIO_CONSOLE_PARITY_OUT")!, "impl-light", "deep");
        Directory.CreateDirectory(images);
        File.WriteAllBytes(Path.Combine(images, "render.png"), [0, 13, 10, 26, 255]);
        File.WriteAllBytes(Path.Combine(images, "..", "reference.png"), [1, 2]);
        Assert.Fail("the lane list differs");
    });
}
""")
        with self.whole_log(("Heliograph.Console.Parity", "Failed")):
            code, said = self.run_tests(root, "parity", only=self.ONLY + "Broken")
        self.assertEqual((code, said.splitlines()[:2]), (1, ["failed: Heliograph.Console.Parity.Broken.Differs", f"tests: {self.OF_PARITY} passed, 1 failed, 0 skipped"]), said)
        folder = self.folder()
        found = {p.relative_to(folder / "parity-out").as_posix(): p.read_bytes() for p in (folder / "parity-out").rglob("*") if p.is_file()}
        self.assertEqual(found, {"impl-light/deep/render.png": bytes([0, 13, 10, 26, 255]), "impl-light/reference.png": bytes([1, 2])})
        self.assertIn("the lane list differs", "".join(self.results(folder / "results")["Heliograph.Console.Parity.Broken.Differs"].itertext()))
        log = [line.strip() for line in (folder / "test.log").read_text(errors="replace").splitlines() if line.strip()]
        self.assertTrue(log[0].startswith("Running tests from "), log[0])
        self.assertTrue(log[-1].startswith("Test run completed with non-success exit code: 2"), log[-1])
        for line in ("the lane list differs", "Test run summary: Failed!", f"total: {self.OF_PARITY + 1}", "failed: 1", f"succeeded: {self.OF_PARITY}"):
            self.assertIn(line, log)
        self.assertEqual(self.runs(), [])

    def test_mixed_results(self):
        root = self.checkout()
        (root / self.TESTS / "Mixed.cs").write_text("using Xunit;\nnamespace Heliograph.Console.Tests;\npublic sealed class Mixed\n{\n" + "".join(
            f'    [Fact] public void Fails{i:02}() => Assert.Fail("no {i:02}");\n' for i in range(25)) + "".join(
            f'    [Fact(Skip = "later")] public void Later{i}() {{ }}\n' for i in range(3)) + "}\n")
        with self.whole_log(("Heliograph.Console.Tests", "Failed"), ("Heliograph.Console.Parity", "Passed")):
            code, said = self.run_tests(root, only=self.ONLY + "Mixed")
        *names, counts, last = said.splitlines()
        self.assertEqual((code, counts), (1, f"tests: {self.ALL} passed, 25 failed, 3 skipped"), said)
        self.assertEqual((len(names), len(set(names))), (20, 20))
        self.assertTrue(all(re.fullmatch(r"failed: Heliograph\.Console\.Tests\.Mixed\.Fails\d\d", name) for name in names), names)
        self.assertTrue(last.endswith(f": {self.folder() / 'results'}"), last)
        log = (self.folder() / "test.log").read_text(errors="replace")
        self.assertEqual([i for i in range(25) if f"no {i:02}" not in log], [])

    def test_the_filter(self):
        root = self.checkout()
        code, built = self.run_tests(root, only="FullyQualifiedName~SmokeTests&(FullyQualifiedName~Core_builds|FullyQualifiedName~NoTestHasThisName)")
        self.assertEqual((code, built.summary), (0, "tests: 1 passed, 0 failed, 0 skipped"), built)
        self.assertEqual(set(self.results(built.results)), {"Heliograph.Console.Tests.SmokeTests.Core_builds"})
        code, said = self.run_tests(root, only="FullyQualifiedName~NoTestHasThisName")
        counts, last = said.splitlines()
        self.assertEqual((code, counts), (1, "tests: 0 passed, 0 failed, 0 skipped"), said)
        self.assertTrue(last.startswith("no test ran, so the filter names none") and last.endswith("/results"), last)
        shutil.rmtree(self.scratch)
        for bad in ('a"b', "a%TEMP%", "a^b", "a>b", "a<b", "-Run", "a\nb", "\u00e9"):
            with self.subTest(bad=bad):
                code, said = self.run_tests(root, only=bad)
                self.assertEqual((code, said.startswith("a filter has letters")), (2, True), said)
        self.assertEqual((self.runs(), self.scratch.exists()), ([], False))
        for words in (["--filter", "a"], ["--test", "--filter", ""], ["--test", "--parity"]):
            r = subprocess.run([sys.executable, str(ROOT / "tools/console_build.py"), *words], capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (2, ""), words)

    def test_parity_alone(self):
        code, built = self.run_tests(self.checkout(), "parity")
        found = set(self.results(built.results))
        self.assertEqual((code, built.summary), (0, f"tests: {len(found)} passed, 0 failed, 0 skipped"), built)
        self.assertLessEqual({name for name in self.SMOKE if ".Parity." in name}, found)
        self.assertEqual([name for name in found if ".Parity." not in name], [])

    def test_two_at_once(self):
        root = self.checkout()
        for project in (self.TESTS, self.PARITY):
            (root / project / "Busy.cs").write_text(f"using System.IO;\nusing Xunit;\nnamespace {Path(project).name};\n" + "".join(f"""public sealed class Busy{i}
{{
    [Fact] public void Works()
    {{
        var began = DateTime.UtcNow.Ticks;
        Thread.Sleep(500);
        var folder = Environment.GetEnvironmentVariable("HELIO_CONSOLE_PARITY_OUT")!;
        Directory.CreateDirectory(folder);
        File.WriteAllText(Path.Combine(folder, $"{{GetType().FullName}}.txt"), $"{{began}} {{DateTime.UtcNow.Ticks}}");
    }}
}}
""" for i in range(8)))
        code, built = self.run_tests(root, only="FullyQualifiedName~Busy")
        self.assertEqual(code, 0, built)
        spans = [tuple(map(int, p.read_text().split())) for p in (self.folder() / "parity-out").iterdir()]
        self.assertEqual(len(spans), 16)
        self.assertEqual(max(sum(began <= moment < ended for began, ended in spans) for moment, _ in spans), 2)

    def test_results_that_are_not_whole(self):
        output = console_build.OUTPUT.removeprefix("console/").replace("/", "\\")
        program = "".join(f"Set-Content '{output}\\{n}' 'x'\n" for n in console_build.PROGRAM)
        kept = "<TestRun xmlns='http://microsoft.com/schemas/VisualStudio/TeamTest/2010'><Results><UnitTestResult testName='{0}' outcome='{1}'/></Results>" \
               "<ResultSummary><Counters total='{2}' passed='{3}' failed='{4}'/></ResultSummary></TestRun>"
        def trx(project, *what, name="1.trx", cut=None):
            return f'Set-Content ..\\results\\{project}\\{name} "{kept.format(*what)[:cut]}"\n'

        one, two = trx("Tests", "One", "Passed", 1, 1, 0), trx("Parity", "Two", "Passed", 1, 1, 0)
        outside = self.temp / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("not for the results")
        root = self.bare()
        out = "[void](New-Item -ItemType Directory ..\\parity-out)\n"

        def run(body):
            # dotnet is asked three times: to build, and for each project; the body stands for both and is run with the second
            return self.run_tests(root, dotnet=self.fake(f"if ($env:HELIO_ASKED -like 'build*') {{\n[void](New-Item -ItemType Directory '{output}')\n{program}exit 0 }}\n"
                                                      f"if ($env:HELIO_ASKED -like '*Tests.csproj*') {{ exit 0 }}\n"
                                                      f"[void](New-Item -ItemType Directory ..\\results\\Tests, ..\\results\\Parity)\n{body}"))

        self.assertEqual(run(one + two + "exit 0")[0], 0)
        for why, code, words, body in (
                ("a code of 2 and nothing failed", 1, "no test says that it failed, and the run did (dotnet exit 2", one + two + "exit 2"),
                ("a test host that died", 1, "(dotnet exit 134", one + two + "exit 134"),
                ("one file missing", 3, "Parity holds 0 files of results and not one", one),
                ("two files of one project and none of the other", 3, "Tests holds 2 files of results and not one", one + trx("Tests", "One", "Passed", 1, 1, 0, name="2.trx")),
                ("no results", 3, "Tests holds 0 files of results and not one", ""),
                ("an empty file", 3, "Parity/1.trx cannot be read", one + "[void](New-Item ..\\results\\Parity\\1.trx)\n"),
                ("a cut file", 3, "Parity/1.trx cannot be read", one + trx("Parity", "Two", "Passed", 1, 1, 0, cut=-30)),
                ("a file without its counters", 3, "Parity/1.trx cannot be read", one + "Set-Content ..\\results\\Parity\\1.trx '<TestRun/>'\n"),
                ("a file that counts more than it holds", 3, "counts other results than it holds", one + trx("Parity", "Two", "Passed", 7, 7, 0)),
                ("a file that counts a failure it does not hold", 3, "counts other results than it holds", one + trx("Parity", "Two", "Passed", 1, 1, 1)),
                ("a file that nobody may read", 3, "1.trx", one + two + "[void](icacls ..\\results\\Parity\\1.trx /deny \"$($env:USERNAME):(RD)\")\n"),
                ("a failure in a success", 3, "called the run a success and Two failed", one + trx("Parity", "Two", "Failed", 1, 0, 1)),
                ("an image that is a second name of another file", 3, "parity-out/image.png is a link", one + two + out + f"[void](New-Item -ItemType HardLink ..\\parity-out\\image.png -Target '{windows(outside)}\\secret.txt')\n"),
                ("a linked folder", 3, "parity-out/linked is a link", one + two + out + f"cmd /d /c \"mklink /J ..\\parity-out\\linked \"\"{windows(outside)}\"\"\"\n"),
                ("a linked folder in the place of the images", 3, "parity-out is a link", one + two + f"cmd /d /c \"mklink /J ..\\parity-out \"\"{windows(outside)}\"\"\"\n")):
            shutil.rmtree(self.scratch, True)
            with self.subTest(why):
                found, said = run(body)
                self.assertEqual((found, words in str(said)), (code, True), said)
                self.assertEqual((self.runs(), list(self.scratch.rglob("secret.txt"))), ([], []))
                self.assertEqual((outside / "secret.txt").read_text(), "not for the results")
        with self.subTest("a linked image"):
            shutil.rmtree(self.scratch, True)
            real = console_build.copy_tree

            def linked(top, name, *more, **others):
                if name == "parity-out":
                    (top / name / "image.png").symlink_to(outside / "secret.txt")
                return real(top, name, *more, **others)

            with mock.patch.object(console_build, "copy_tree", linked):
                code, said = run(one + two + out)
            self.assertEqual((code, "parity-out/image.png is a link" in str(said), list(self.scratch.rglob("image.png")), self.runs()), (3, True, [], []), said)
        with self.subTest("an image that is gone while it is copied"):
            copy = shutil.copyfile

            def gone(source, target, **more):
                if source.name == "image.png":
                    raise FileNotFoundError(errno.ENOENT, "No such file or directory", str(source))
                return copy(source, target, **more)

            with mock.patch.object(console_build.shutil, "copyfile", gone):
                code, said = run(one + two + out + "Set-Content ..\\parity-out\\image.png 'x'\n")
            self.assertEqual((code, "image.png" in str(said), self.runs()), (3, True, []), said)
        with self.subTest("images that cannot be looked at"):
            look = Path.lstat

            def refused(path):
                if path.name == "parity-out":
                    raise PermissionError(errno.EACCES, "Permission denied", str(path))
                return look(path)

            with mock.patch.object(console_build.Path, "lstat", refused):
                code, said = run(one + two + out)
            self.assertEqual((code, "parity-out" in str(said), self.runs()), (3, True, []), said)
        with self.subTest("a full disk while the results are copied"):
            copy = shutil.copyfile

            def full(source, target, **more):
                if str(target).endswith("Parity/1.trx"):
                    raise OSError(errno.ENOSPC, "No space left on device", str(target))
                return copy(source, target, **more)

            with mock.patch.object(console_build.shutil, "copyfile", full):
                code, said = run(one + two)
            self.assertEqual((code, "No space left" in str(said), self.runs()), (3, True, []), said)

    def test_a_hanging_test(self):
        root = self.checkout()
        (root / self.TESTS / "Hangs.cs").write_text("""using System.Diagnostics;
using Xunit;
namespace Heliograph.Console.Tests;
public sealed class Hangs
{
    [Fact] public void Forever()
    {
        var child = Process.Start(new ProcessStartInfo("powershell.exe", "-NoProfile -Command Start-Sleep 300") { CreateNoWindow = true })!;
        var me = Process.GetCurrentProcess();
        File.WriteAllText(@"HERE\\part.txt", $"{me.Id} {me.StartTime.Ticks} {child.Id} {child.StartTime.Ticks} 0");
        File.Move(@"HERE\\part.txt", @"HERE\\ids.txt");
        Thread.Sleep(300_000);
    }
}
""".replace("HERE", windows(self.temp)))
        result = []
        tool = threading.Thread(target=lambda: result.append(self.run_tests(root, only="FullyQualifiedName~Forever", limit=60)))
        tool.start()
        processes, _ = self.ids()
        self.assertEqual(self.left(processes, 0), processes)
        tool.join(120)
        self.assertEqual((result[0][0], "longer than 60 s" in result[0][1]), (3, True), result)
        self.assertEqual((self.left(processes, 0), self.runs()), ([], []))

    def test_only_tests_are_found(self):
        """A helper whose name begins with test would be run as one."""
        for case in (ConsoleBuild, ConsoleTests):
            for name in unittest.defaultTestLoader.getTestCaseNames(case):
                self.assertEqual((name[:5], getattr(case, name).__code__.co_argcount), ("test_", 1), name)

    def test_agents_know_the_commands(self):
        lines = [line for line in (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines() if "bosun run -- python3 tools/console_build.py --test" in line]
        self.assertEqual(len(lines), 1)
        words = subprocess.run([sys.executable, str(ROOT / "tools/console_build.py"), "--help"], capture_output=True, text=True, timeout=60).stdout.split()
        for option in ("--test", "--parity", "--filter"):
            self.assertTrue(re.search(rf"`[^`]*{option}\b", lines[0]) and option in words, option)


if __name__ == "__main__":
    unittest.main()
