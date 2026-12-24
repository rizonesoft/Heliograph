"""D02 T01 §1: the console builds with the .NET SDK of Windows from WSL, and nothing of a build outlives it."""
import contextlib
import errno
import io
import json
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
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import console_build  # noqa: E402

CORE, WPF = "console/src/Heliograph.Console.Core", "console/src/Heliograph.Console"
HERE = all(shutil.which(name) for name in ("wslpath", "cmd.exe", "powershell.exe", "dotnet.exe"))


def powershell(command, timeout=60):
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=timeout, cwd="/mnt/c").stdout.decode("utf-8", "replace").replace("\r", "").strip()


def windows(path):
    return subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(HERE, "the console is built in WSL with the .NET SDK of Windows")
class ConsoleBuild(unittest.TestCase):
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
        return root

    def fake(self, body):
        """A dotnet that says it is SDK 11 and then runs these lines of PowerShell; $here is the folder of its files."""
        (self.temp / "fake.ps1").write_text(f"$ErrorActionPreference = 'Stop'\n$here = '{windows(self.temp)}'\n{body}\n")
        path = self.temp / "fake.cmd"
        path.write_text('@if "%1"=="--version" (echo 11.0.100& exit /b 0)\r\n@powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0fake.ps1"\r\n')
        return str(path)

    def build(self, root, **more):
        """The result of one build: its exit code and what it says."""
        try:
            program, log = console_build.build(root, temp=self.temp, scratch=self.scratch, **more)
        except console_build.Stop as stop:
            return stop.code, str(stop)
        return 0, (program, log)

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
        for _ in range(600):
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
            alive = [p for p in processes if powershell(f"(Get-Process -Id {p[0]} -ErrorAction SilentlyContinue).StartTime.Ticks") == p[1]]
            if not alive or time.monotonic() > until:
                return alive

    def started(self, root, dotnet):
        """The tool in a process of its own, which a test can end."""
        code = f"import sys; sys.path.insert(0, {str(ROOT / 'tools')!r}); import console_build as c\nfrom pathlib import Path as P\n" \
               f"try: c.build(P({str(root)!r}), temp=P({str(self.temp)!r}), scratch=P({str(self.scratch)!r}), dotnet={dotnet!r})\n" \
               "except c.Stop as stop: print(stop); sys.exit(stop.code)"
        process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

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
        exe = (program / "Heliograph.Console.exe").read_bytes()
        self.assertEqual(struct.unpack_from("<H", exe, struct.unpack_from("<I", exe, 0x3C)[0] + 24 + 68)[0], 2)  # no console window
        icon = (ROOT / "brand/icon.ico").read_bytes()
        size, offset = struct.unpack_from("<II", icon, 6 + 8)
        self.assertIn(icon[offset:offset + size], exe)
        library = (program / "Heliograph.Console.dll").read_bytes()
        self.assertIn("shell/mainwindow.baml".encode("utf-16-le"), library)  # the window's page
        self.assertIn("Shell/MainWindow.xaml".encode("utf-16-le"), library)  # App.xaml, which has no page while it holds no resources, opens it
        needs = {f["name"]: f["version"] for f in json.loads((program / "Heliograph.Console.runtimeconfig.json").read_text())["runtimeOptions"]["frameworks"]}
        self.assertTrue(needs["Microsoft.WindowsDesktop.App"].startswith("11.0"), needs)

    def test_the_command(self):
        """The command as a person runs it: two paths last, and both lead to what they say."""
        r = subprocess.run([sys.executable, str(ROOT / "tools/console_build.py")], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        program, log = (Path(re.fullmatch(name + ": (.*)", line).group(1)) for name, line in zip(("program", "log"), r.stdout.splitlines()[-2:], strict=True))
        self.addCleanup(shutil.rmtree, program.parent, True)
        self.assertTrue((program / "Heliograph.Console.exe").is_file() and log.is_file())
        r = subprocess.run([sys.executable, str(ROOT / "tools/console_build.py")], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual((r.returncode, r.stdout, len(r.stderr.splitlines())), (2, "", 1), r.stderr)

    def test_the_projects(self):
        run = self.temp / "projects"
        root = self.checkout()
        run.mkdir()
        console_build.copy_sources(root, run)
        solution = (root / "console/Heliograph.Console.sln").read_text()
        for project, target, desktop in ((CORE, "net11.0", ""), (WPF, "net11.0-windows", "true")):
            name = Path(project).name
            self.assertIn(f'"src\\{name}\\{name}.csproj"', solution)
            guid = re.search(rf'"{re.escape(name)}\.csproj"|"{re.escape(name)}", "[^"]*", "(\{{[^"]*\}})"', solution).group(1)
            self.assertIn(f"{guid}.Release|Any CPU.Build.0 = Release|Any CPU", solution)
            asked = "TargetFramework,Nullable,TreatWarningsAsErrors,LangVersion,Deterministic,RestorePackagesWithLockFile,UseWPF,UseWindowsForms"
            r = subprocess.run(["dotnet.exe", "msbuild", f"src/{name}/{name}.csproj", "-p:Configuration=Release", f"-getProperty:{asked}"], cwd=run / "console",
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
            found = json.loads(r.stdout)["Properties"]
            self.assertEqual([found[p].lower() for p in asked.split(",")], [target, "enable", "true", "latest", "true", "true", desktop, desktop], name)
        (root / "console/global.json").write_text('{"sdk": {"version": "12.0.100", "rollForward": "latestFeature"}}')
        code, said = self.build(root)
        self.assertEqual((code, "no SDK 11.0" in said), (2, True), said)
        self.assertEqual(self.runs(), [])

    def test_core_has_no_desktop(self):
        """The target of the core is no Windows one, so the SDK itself refuses the desktop in it."""
        root = self.checkout()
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
        code, said = self.build(root)
        self.assertEqual((code, "NU1004" in said), (1, True), said)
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
        with self.subTest("and the same build works"):
            self.assertEqual(self.build(root, dotnet=good)[0], 0)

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

    def test_nothing_starts_when_the_script_dies_first(self):
        run = self.temp / "Heliograph-console-held"
        (run / "console").mkdir(parents=True)
        dotnet = self.temp / "early.cmd"
        dotnet.write_text('@echo started> "%~dp0started.txt"\r\n')
        script = subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", windows(ROOT / "tools/console_build.ps1"), "-Run", windows(run),
                                   "-Dotnet", windows(dotnet), "-HoldSeconds", "120"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd="/mnt/c")
        try:
            word, waiting = script.stdout.readline().split()
            self.assertEqual(word, b"waiting")
            started, parent = powershell(f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={int(waiting)}'; \"$((Get-Process -Id {int(waiting)}).StartTime.Ticks) $($p.ParentProcessId)\"").split()
            subprocess.run(["taskkill.exe", "/F", "/PID", parent], capture_output=True, cwd="/mnt/c", timeout=30)
            self.assertEqual(self.left([(waiting.decode(), started)]), [])
        finally:
            script.communicate(timeout=30)
        self.assertFalse((self.temp / "started.txt").exists())

    def test_two_builds(self):
        """Two real builds overlap; the one that is ended takes nothing from the other."""
        root, results = self.checkout(), {}
        ended = threading.Thread(target=lambda: results.update(ended=self.build(root, limit=4)))
        whole = threading.Thread(target=lambda: results.update(whole=self.build(root)))
        for t in (ended, whole):
            t.start()
        for t in (ended, whole):
            t.join(300)
        self.assertEqual((results["ended"][0], results["whole"][0]), (3, 0), results)
        self.assertEqual(self.runs(), [])

    def test_the_outputs_are_ignored(self):
        for name in ("bin/x", "obj/x"):
            self.assertEqual(subprocess.run(["git", "check-ignore", "-q", f"{WPF}/{name}"], cwd=ROOT).returncode, 0, name)


if __name__ == "__main__":
    unittest.main()
