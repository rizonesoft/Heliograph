using System.Diagnostics;
using System.Runtime.Versioning;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Heliograph.Console.Core.Helio;
using Heliograph.Console.Core.Settings;
using Xunit;

namespace Heliograph.Console.Tests;

[SupportedOSPlatform("windows")]
public sealed class HelioRunnerTests : IDisposable
{
    private const string Hard = "\" & % ^ | < > %PATH% \\\"";

    private readonly string _folder = Directory.CreateTempSubdirectory("helio console runner ").FullName;
    private readonly HelioLog _log;

    // What a session, and a person, can have set where the console starts. No name of a real store or lane.
    private static readonly string[] OfASession =
    [
        "HELIO_AS", "HELIO_SESSION", "HELIO_STORE", "HELIO_DEFAULT_STORE", "HELIO_DEFAULT_STORE_HEX",
        "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID", "CLAUDE_CODE_SESSION_ID",
    ];

    private readonly Dictionary<string, string?> _before = [];

    public HelioRunnerTests()
    {
        _log = new HelioLog(LogFile);
        foreach (var name in OfASession) { Set(name, "wrong/lane"); }
        Set("HELIO_CACHE", "off");
    }

    private void Set(string name, string value)
    {
        _before[name] = Environment.GetEnvironmentVariable(name);
        Environment.SetEnvironmentVariable(name, value);
    }

    private string LogFile => Path.Combine(_folder, "console.log");

    public void Dispose()
    {
        foreach (var (name, value) in _before) { Environment.SetEnvironmentVariable(name, value); }
        Directory.Delete(_folder, recursive: true);
    }

    private static CancellationToken Stop => TestContext.Current.CancellationToken;

    /// <summary>The folder of the fake helio, built beside these tests in the same way.</summary>
    private static string FakeFolder
    {
        get
        {
            var framework = new DirectoryInfo(AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar));
            return Path.GetFullPath(Path.Combine(framework.FullName, "..", "..", "..", "..", "Heliograph.Console.FakeHelio", "bin", framework.Parent!.Name, framework.Name));
        }
    }

    internal static HelioInstall Fake => new(Path.Combine(FakeFolder, "helio.exe"));

    private HelioRunner Runner(HelioInstall? install = null, double seconds = 30) => new(install ?? Fake, _log, TimeSpan.FromSeconds(seconds));

    private HelioInstall Real(string storeFile) => RealHelio.Beside(storeFile, _folder);

    private static JsonElement Json(string reply)
    {
        using var read = JsonDocument.Parse(reply);
        return read.RootElement.Clone();
    }

    private static string[] Words(JsonElement list) => [.. list.EnumerateArray().Select(one => one.GetString()!)];

    [Fact]
    public async Task Arguments_round_trip()
    {
        const string more = "Môre, Ωμέγα 🛰️";
        var body = string.Concat(Enumerable.Repeat(Hard + "\r\n" + more + "\n", 2000));
        Assert.InRange(Encoding.UTF8.GetByteCount(body), 1 << 16, 1 << 18);
        foreach (var text in new[] { Hard, "--store x", "", "ends in \\", more })
        {
            var result = await Runner().Run(new HelioCall("tell", "p/a") { Text = text, Body = body, Lane = "p/b", Session = "s 1" }, Stop);
            Assert.Equal((HelioState.Ok, null, 0), (result.State, result.Reason, result.Exit));
            var found = Json(result.Reply);
            Assert.Equal(["tell", "p/a", "--json", "--as", "p/b", "--session", "s 1", "--", text], Words(found.GetProperty("args")));
            Assert.Equal(body, found.GetProperty("body").GetString());
            Assert.Equal(Environment.SystemDirectory, found.GetProperty("folder").GetString(), ignoreCase: true);
            var variables = Words(found.GetProperty("variables"));
            Assert.Empty(variables.Intersect(OfASession, StringComparer.OrdinalIgnoreCase));
            Assert.Contains("HELIO_CACHE", variables);
        }
    }

    [Fact]
    public async Task Text_is_no_option()
    {
        var runner = Runner(Real(Path.Combine(_folder, "store") + "\n"));
        Assert.Equal(HelioState.Ok, (await runner.Run(new("init"), Stop)).State);
        var sent = await runner.Run(new HelioCall("tell", "demo/web") { Text = "--store x", Body = "A body.\n", Lane = "demo/api" }, Stop);
        Assert.Equal((HelioState.Ok, null), (sent.State, sent.Reason));
        var message = Json((await runner.Run(new HelioCall("inbox") { Lane = "demo/web" }, Stop)).Reply).GetProperty("messages")[0];
        Assert.Equal(("--store x", "demo/api"), (message.GetProperty("subject").GetString(), message.GetProperty("from").GetString()));
        var lanes = Json((await runner.Run(new("lanes"), Stop)).Reply).GetProperty("lanes").EnumerateArray();
        Assert.All(lanes.SelectMany(lane => lane.GetProperty("sessions").EnumerateArray()), session => Assert.Equal("", session.GetProperty("session").GetString()));
    }

    [Fact]
    public async Task A_nul_is_refused()
    {
        var started = 0;
        var runner = new HelioRunner(Fake, _log) { Start = start => { started++; return Process.Start(start); } };
        foreach (var call in new[] { new HelioCall("tell", "p/a") { Text = "a\0b" }, new HelioCall("tell\0", "p/a") })
        {
            var result = await runner.Run(call, Stop);
            Assert.Equal((HelioState.Refused, "a word with a NUL cannot be handed to a program"), (result.State, result.Reason));
        }
        Assert.Equal(0, started);
    }

    /// <summary>The thread of a window that is busy: nothing that is handed to it runs.</summary>
    private sealed class Busy : SynchronizationContext
    {
        public override void Post(SendOrPostCallback d, object? state) { }

        public override void Send(SendOrPostCallback d, object? state) { }
    }

    [Fact]
    public void A_call_leaves_its_thread_at_once()
    {
        using CountdownEvent back = new(2), starting = new(2);
        var together = 0;
        var runner = new HelioRunner(Fake, _log)
        {
            Start = start =>
            {
                starting.Signal();
                if (back.Wait(TimeSpan.FromSeconds(20)) && starting.Wait(TimeSpan.FromSeconds(20))) { Interlocked.Increment(ref together); }
                return Process.Start(start);
            },
        };
        var ended = 0;
        var callers = Enumerable.Range(0, 2).Select(_ => new Thread(() =>
        {
            SynchronizationContext.SetSynchronizationContext(new Busy());
            var call = runner.Run(new("version"));
            back.Signal();
            if (call.Wait(TimeSpan.FromSeconds(30)) && call.Result.State == HelioState.Ok) { Interlocked.Increment(ref ended); }
        })).ToList();
        callers.ForEach(caller => caller.Start());
        callers.ForEach(caller => caller.Join());
        Assert.Equal((2, 2), (together, ended));
    }

    private static bool Gone(int process)
    {
        try
        {
            using var found = Process.GetProcessById(process);
            return found.HasExited || found.ProcessName != "helio";
        }
        catch (ArgumentException) { return true; }
    }

    private static async Task<int[]> Started(string file)
    {
        var waited = Stopwatch.StartNew();
        while (!File.Exists(file))
        {
            Assert.InRange(waited.Elapsed.TotalSeconds, 0, 20);
            await Task.Delay(20, Stop);
        }
        return [.. File.ReadAllText(file).Split(' ').Select(int.Parse)];
    }

    private static async Task Ends(params int[] processes)
    {
        for (var waited = Stopwatch.StartNew(); !processes.All(Gone); await Task.Delay(20, Stop)) { Assert.True(waited.Elapsed.TotalSeconds < 5, "a process of the call is still there"); }
    }

    [Fact]
    public async Task Timeout_kills_tree()
    {
        var file = Path.Combine(_folder, "ids");
        var took = Stopwatch.StartNew();
        var result = await Runner(seconds: 4).Run(new("hang", file), Stop);
        Assert.Equal((HelioState.Failed, "helio did not answer in 4 s", null), (result.State, result.Reason, result.Exit));
        Assert.InRange(took.Elapsed.TotalSeconds, 3.9, 9);
        var processes = await Started(file);
        Assert.Equal(2, processes.Length);
        await Ends(processes);
    }

    [Fact]
    public async Task A_start_that_hangs_is_over_in_time()
    {
        using var asked = new ManualResetEventSlim();
        var started = new TaskCompletionSource<int>();
        var runner = new HelioRunner(Fake, _log, TimeSpan.FromSeconds(1))
        {
            Start = start =>
            {
                asked.Wait(TimeSpan.FromSeconds(30));
                var late = Process.Start(start)!;
                started.SetResult(late.Id);
                return late;
            },
        };
        var result = await runner.Run(new("sleep"), Stop).WaitAsync(TimeSpan.FromSeconds(10), Stop);
        Assert.Equal((HelioState.Failed, "helio did not answer in 1 s"), (result.State, result.Reason));
        asked.Set();
        await Ends(await started.Task.WaitAsync(TimeSpan.FromSeconds(10), Stop));
    }

    [Fact]
    public async Task What_is_over_is_not_started()
    {
        var started = 0;
        var runner = new HelioRunner(Fake, _log, TimeSpan.Zero) { Start = start => { Interlocked.Increment(ref started); return Process.Start(start); } };
        for (var at = 0; at < 20; at++) { Assert.Equal((HelioState.Failed, "helio did not answer in 0 s"), await runner.Run(new("version"), Stop) is var result ? (result.State, result.Reason) : default); }
        await Task.Delay(300, Stop);  // for a start that would still be on its way
        Assert.Equal(0, started);
    }

    [Fact]
    public async Task A_cancelled_call_ends()
    {
        var file = Path.Combine(_folder, "ids");
        using var stop = new CancellationTokenSource();
        var call = Runner().Run(new("hang", file), stop.Token);
        var processes = await Started(file);
        stop.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => call);
        await Ends(processes);
        Assert.Matches("""Z helio Cancelled exit none \d+ ms "hang" ".*" "--json"$""", Assert.Single(_log.Last));
        Assert.Equal(_log.Last, Lines(LogFile));
        var started = 0;
        var runner = new HelioRunner(Fake, _log) { Start = start => { started++; return Process.Start(start); } };
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => runner.Run(new("version"), stop.Token));
        Assert.Equal(0, started);
    }

    [Fact]
    public async Task A_reply_without_end_is_cut()
    {
        var id = 0;
        var runner = new HelioRunner(Fake, _log, TimeSpan.FromSeconds(40))
        {
            MostOfReply = 1 << 20,
            Start = start =>
            {
                var fake = Process.Start(start)!;
                id = fake.Id;
                return fake;
            },
        };
        var took = Stopwatch.StartNew();
        var result = await runner.Run(new("endless"), Stop);
        Assert.Equal((HelioState.Failed, "helio's reply is longer than 1048576 characters"), (result.State, result.Reason));
        Assert.InRange(took.Elapsed.TotalSeconds, 0, 20);
        Assert.NotEqual(0, id);
        await Ends(id);
    }

    [Fact]
    public async Task Reply_envelope_maps()
    {
        var captured = Json(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "Captured", "refusals.json")));
        foreach (var (name, state, reason) in new (string, HelioState, string?)[]
        {
            ("ok", HelioState.Ok, null),
            ("nothing", HelioState.Nothing, null),
            ("refused", HelioState.Refused, "say who you are: --as project/lane or HELIO_AS"),
            ("damaged", HelioState.Failed, "the message has no body"),
            ("held", HelioState.Held, "a store folder is held by another program; try again"),
        })
        {
            var (reply, exit) = (captured.GetProperty(name).GetProperty("reply").GetString()!, captured.GetProperty(name).GetProperty("exit").GetInt32());
            Assert.Equal(new HelioResult(state, reply, reason, exit), await Runner().Run(new("reply", $"{exit}", reply, "words on the other output"), Stop));
        }
        foreach (var (exit, said, complained, state, kept, reason) in new (int, string, string, HelioState, string, string)[]
        {
            (3, """{"id":"1"}""", "", HelioState.Failed, """{"id":"1"}""", "helio failed beside its reply, exit 3"),
            (0, """{"error":"odd"}""", "", HelioState.Failed, """{"error":"odd"}""", "odd"),
            (0, """{"id":""", "", HelioState.Failed, "", "helio's reply is not whole"),
            (0, "[1]", "", HelioState.Failed, "", "helio's reply is not whole"),
            (2, "", "helio: no\n", HelioState.Refused, "", "helio: no"),
            (3, "", "helio: no\n", HelioState.Failed, "", "helio: no"),
            (0, "", "", HelioState.Failed, "", "helio said nothing, exit 0"),
            (77, """{"id":"1"}""", "", HelioState.Failed, """{"id":"1"}""", "helio failed beside its reply, exit 77"),
        })
        {
            Assert.Equal(new HelioResult(state, kept, reason, exit), await Runner().Run(new("reply", $"{exit}", said, complained), Stop));
        }
    }

    [Fact]
    public async Task An_early_refusal_counts()
    {
        var result = await Runner().Run(new HelioCall("reply", "2", """{"error":"no","code":2}""", "") { Body = new string('a', 4 << 20) }, Stop);
        Assert.Equal((HelioState.Refused, "no", 2), (result.State, result.Reason, result.Exit));
    }

    [Fact]
    public async Task Version_takes_json_alone()
    {
        var result = await Runner().Run(new("version"), Stop);
        Assert.Equal(["version", "--json"], Words(Json(result.Reply).GetProperty("args")));
    }

    [Fact]
    public async Task The_real_version_is_read()
    {
        var result = await Runner(Real("no store")).Run(new("version"), Stop);
        Assert.Equal((HelioState.Ok, 0), (result.State, result.Exit));
        Assert.NotEqual("", Json(result.Reply).GetProperty("version").GetString());
        Assert.True(Json(result.Reply).TryGetProperty("wiring", out _));
    }

    [Fact]
    public async Task Missing_names_paths()
    {
        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        Assert.Equal(Path.Combine(local, "Heliograph", "helio.exe"), HelioInstall.Default.Program);

        var folder = Directory.CreateDirectory(Path.Combine(_folder, "install")).FullName;
        var program = Path.Combine(folder, "helio.exe");
        var before = Environment.GetEnvironmentVariable("PATH");
        Environment.SetEnvironmentVariable("PATH", FakeFolder + ";" + before);  // a helio.exe that nobody installed
        try
        {
            var runner = Runner(new HelioInstall(program));
            var missing = new HelioResult(HelioState.Missing, "", $"there is no helio at {program}", null);
            Assert.Equal(missing, await runner.Run(new("version"), Stop));
            foreach (var file in Directory.EnumerateFiles(FakeFolder)) { File.Copy(file, Path.Combine(folder, Path.GetFileName(file))); }
            Assert.Equal(HelioState.Ok, (await runner.Run(new("version"), Stop)).State);

            // Not a file that is no program: Windows asks the owner about that in a window, and the start waits for the answer.
            var (denied, rules) = (new FileInfo(program), new FileInfo(program).GetAccessControl());
            rules.AddAccessRule(new FileSystemAccessRule(WindowsIdentity.GetCurrent().User!, FileSystemRights.ExecuteFile, AccessControlType.Deny));
            denied.SetAccessControl(rules);
            var refused = await runner.Run(new("version"), Stop);
            Assert.Equal((HelioState.Failed, null), (refused.State, refused.Exit));
            Assert.StartsWith($"{program} did not start: ", refused.Reason);

            var late = new HelioRunner(new HelioInstall(program), _log) { Start = start => { File.Delete(program); return Process.Start(start); } };
            Assert.Equal(missing, await late.Run(new("version"), Stop));
        }
        finally { Environment.SetEnvironmentVariable("PATH", before); }
    }

    [Fact]
    public async Task A_cut_store_file_reaches_no_store()
    {
        var store = Path.Combine(_folder, "store");
        Assert.Equal(HelioState.Ok, (await Runner(Real(store + "\n")).Run(new("init"), Stop)).State);
        Assert.Equal(HelioState.Nothing, (await Runner(Real(store + "\n")).Run(new("lanes"), Stop)).State);
        var cut = await Runner(Real(store)).Run(new("lanes"), Stop);
        Assert.Equal(HelioState.Failed, cut.State);
        Assert.StartsWith("helio.store beside helio.exe does not name a store", cut.Reason);
    }

    private static string[] Lines(string file)
    {
        using var read = new StreamReader(new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete));
        return read.ReadToEnd().Split('\n', StringSplitOptions.RemoveEmptyEntries);
    }

    [Fact]
    public async Task Calls_are_logged_and_bounded()
    {
        const string secret = "words of a body";
        await Runner().Run(new HelioCall("tell", "p/a") { Text = "two\nlines", Body = secret }, Stop);
        await Runner().Run(new HelioCall("reply", "2", """{"error":"not\nso"}""", "") { Body = secret }, Stop);
        await Runner(new HelioInstall(Path.Combine(_folder, "none.exe"))).Run(new HelioCall("inbox") { Body = secret }, Stop);
        await Runner(seconds: 1).Run(new HelioCall("sleep") { Body = secret }, Stop);
        var lines = Lines(LogFile);
        Assert.Equal(lines, _log.Last);
        Assert.Equal(4, lines.Length);
        Assert.DoesNotContain(secret, string.Concat(lines));
        Assert.Matches("""^\d{4}-\d\d-\d\dT[\d:.]+Z helio Ok exit 0 \d+ ms "tell" "p/a" "--json" "--" "two\\nlines"$""", lines[0]);
        Assert.Matches("""Z helio Refused exit 2 \d+ ms "reply" .* because "not\\nso"$""", lines[1]);
        Assert.Matches("""Z helio Missing exit none \d+ ms "inbox" "--json" because "there is no helio at .*none\.exe"$""", lines[2]);
        Assert.Matches("""Z helio Failed exit none \d{4} ms "sleep" "--json" because "helio did not answer in 1 s"$""", lines[3]);

        for (var at = 0; at < 250; at++) { _log.Call([$"{at}"], new(HelioState.Ok, "", null, 0), TimeSpan.Zero); }
        Assert.Equal(Enumerable.Range(50, 200).Select(at => $"\"{at}\""), _log.Last.Select(line => line.Split(' ')[^1]));
    }

    [Fact]
    public async Task What_was_pasted_does_not_fill_the_log()
    {
        const int limit = 30_000;
        var log = new HelioLog(LogFile, limit);
        var refused = await new HelioRunner(Fake, log, TimeSpan.FromSeconds(30)).Run(new("tell", "p/a") { Text = new string('a', 40_000) }, Stop);  // more than Windows starts a program with
        Assert.Equal(HelioState.Failed, refused.State);
        Assert.StartsWith($"{Fake.Program} did not start: ", refused.Reason, StringComparison.Ordinal);
        log.Call([.. Enumerable.Repeat(new string('\u00e9', 100_000), 3)], new(HelioState.Refused, "", new string('\u00e9', 100_000), 2), TimeSpan.Zero);
        log.Call([new string('a', 3990) + "\U0001F600 and more"], new(HelioState.Ok, "", null, 0), TimeSpan.Zero);  // the limit lies within the letter
        log.Settings("start", new(SettingsState.Damaged, new string('\u00e9', 100_000), "why"));
        var files = Directory.GetFiles(_folder, "console.log*").Order().ToList();
        Assert.All(files, file => Assert.InRange(new FileInfo(file).Length, 1, limit));
        var lines = files.OrderDescending().SelectMany(Lines).ToList();
        Assert.Equal(4, lines.Count);
        Assert.Matches("""Z helio Failed exit none \d+ ms "tell" "p/a" "--json" "--" "a{3900,4000}"\.\.\. because ".* did not start: """, lines[0]);
        Assert.Matches("""Z helio Refused exit 2 0 ms "(\\u00E9){666}"\.\.\. \.\.\. because "(\\u00E9){166}"\.\.\.$""", lines[1]);
        Assert.Matches("""Z helio Ok exit 0 0 ms "a{3990}"\.\.\.$""", lines[2]);
        Assert.Matches("""Z settings at the start Damaged "(\\u00E9){666}"\.\.\. because "why"$""", lines[3]);
        Assert.All(lines, line => Assert.DoesNotMatch("""["\\]""", Regex.Replace(line, """"("(?:[^"\\]|\\u[0-9A-F]{4}|\\[^u])*")"""", "")));  // every quote is closed and every escape whole
    }

    [Fact]
    public async Task Two_consoles_write_one_log()
    {
        const int limit = 200_000, each = 3000;
        var begin = DateTime.UtcNow.AddSeconds(2).Ticks;  // both at one moment, however long each takes to start
        var names = new[] { "one", new string('a', 150) };  // so that a line over another one leaves a rest of it
        async Task Console(string name)
        {
            using var other = Process.Start(new ProcessStartInfo(Fake.Program, ["log", LogFile, $"{limit}", name, $"{each}", $"{begin}"]) { UseShellExecute = false, CreateNoWindow = true })!;
            try { await other.WaitForExitAsync(Stop).WaitAsync(TimeSpan.FromSeconds(60), Stop); }
            finally { if (!other.HasExited) { other.Kill(entireProcessTree: true); } }
            Assert.Equal(0, other.ExitCode);
        }
        await Task.WhenAll(Console(names[0]), Console(names[1]));
        var files = Directory.GetFiles(_folder).Order().ToList();
        Assert.Equal([LogFile, LogFile + ".1"], files);
        Assert.All(files, file => Assert.InRange(new FileInfo(file).Length, 1, limit));
        var lines = Lines(LogFile + ".1").Concat(Lines(LogFile)).ToList();
        Assert.All(lines, line => Assert.Matches("""^\d{4}-\d\d-\d\dT[\d:.]+Z helio Ok exit 0 0 ms "(one|a{150})" "\d+"$""", line));
        foreach (var name in names)
        {
            var numbers = lines.Where(line => line.Contains($"\"{name}\"")).Select(line => int.Parse(line.Split('"')[^2])).ToList();
            Assert.NotEmpty(numbers);
            Assert.Equal(numbers.Order().Distinct(), numbers);
        }
        Assert.InRange(lines.Count, limit / 250, 2 * each);
    }

    [Fact]
    public async Task A_log_that_cannot_be_written_changes_nothing()
    {
        async Task Calls()
        {
            var before = _log.Last.Count;
            Assert.Equal(HelioState.Ok, (await Runner().Run(new("version"), Stop)).State);
            Assert.Equal(before + 1, _log.Last.Count);
            var took = Stopwatch.StartNew();
            _log.Settings("end", new SettingsNote(SettingsState.Failed, "a", "b"));
            Assert.InRange(took.Elapsed.TotalSeconds, 0, 1);
        }
        using (new FileStream(LogFile, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None)) { await Calls(); }
        Assert.Equal(0, new FileInfo(LogFile).Length);
        File.Delete(LogFile);
        Directory.CreateDirectory(LogFile);
        await Calls();
        Directory.Delete(LogFile);
        await Calls();
        Assert.Equal(2, Lines(LogFile).Length);
    }

    [Fact]
    public void Many_lines_wait_no_longer_than_one()
    {
        using var held = new FileStream(LogFile, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
        using var together = new Barrier(100);
        var longest = 0L;
        var writers = Enumerable.Range(0, 100).Select(_ => new Thread(() =>
        {
            together.SignalAndWait(TimeSpan.FromSeconds(20));
            var took = Stopwatch.StartNew();
            _log.Settings("end", new SettingsNote(SettingsState.Failed, "a", "b"));
            lock (together) { longest = Math.Max(longest, took.ElapsedMilliseconds); }
        })).ToList();
        writers.ForEach(writer => writer.Start());
        writers.ForEach(writer => writer.Join());
        Assert.InRange(longest, 0, 2000);  // one after the other they would take 5 s
    }

    [Fact]
    public async Task Settings_notes_are_logged()
    {
        var file = Path.Combine(_folder, "console.json");
        var full = false;
        LiveSettings Live()
        {
            var store = new SettingsStore(file, FileSteps.Real with { Move = (from, to) => { if (full) { throw new IOException("There is not enough space on the disk."); } FileSteps.Real.Move(from, to); } });
            var loaded = store.Load();
            _log.Settings("start", loaded.Note);
            var live = new LiveSettings(store, loaded);
            live.Stored += note => _log.Settings("save", note);
            return live;
        }
        File.WriteAllText(file, "{");
        var live = Live();
        await live.Change(old => old with { SelectedLane = "a/b" });
        full = true;
        await live.Change(old => old with { SelectedLane = "c/d" });
        full = false;
        _log.Settings("end", live.Settle());
        var lines = Lines(LogFile);
        Assert.Equal(3, lines.Length);  // the save that worked says nothing
        Assert.Contains($"Z settings at the start Damaged {JsonSerializer.Serialize(file)} because ", lines[0]);
        Assert.EndsWith($"Z settings at the save Failed {JsonSerializer.Serialize(file)} because \"There is not enough space on the disk.\"", lines[1]);
        Assert.Contains("Z settings at the end Failed ", lines[2]);

        File.Delete(LogFile);
        File.WriteAllText(file, "{");
        using (new FileStream(file + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None)) { live = Live(); }
        Assert.True((await live.Change(old => old with { SelectedLane = "e/f" })).Done);
        Assert.True((await live.Change(old => old with { SelectedLane = "g/h" })).Done);
        _log.Settings("end", live.Settle());
        lines = Lines(LogFile);
        Assert.Equal(2, lines.Length);
        Assert.Contains("Z settings at the start Busy ", lines[0]);
        Assert.Contains("Z settings at the save Damaged ", lines[1]);
    }
}
