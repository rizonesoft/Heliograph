using System.Text;
using System.Text.Json.Nodes;
using Heliograph.Console.Core.Settings;
using Xunit;

namespace Heliograph.Console.Tests;

public sealed class SettingsTests : IDisposable
{
    private static readonly ConsoleSettings Full = new()
    {
        Theme = ThemeChoice.Dark,
        WatchedFolders = [new(FolderHost.Wsl, "Ubuntu", "/home/u/impossible"), new(FolderHost.Windows, null, @"D:\Öfen & Co")],
        WatchNewFolders = false,
        SelectedLane = "impossible/heliograph",
        WindowPlacement = new(-1200.5, 40, 1280, 800, true),
    };

    private readonly string _folder = Path.Combine(Path.GetTempPath(), $"helio console settings {Guid.NewGuid():N}");

    private string File_ => Path.Combine(_folder, "Heliograph", "console.json");

    public void Dispose()
    {
        if (Directory.Exists(_folder)) { Directory.Delete(_folder, recursive: true); }
    }

    /// <summary>The files beside the settings, without the lock.</summary>
    private string[] Files() => [.. Directory.GetFiles(Path.GetDirectoryName(File_)!).Select(one => Path.GetFileName(one)).Where(one => one != "console.json.lock").Order(StringComparer.Ordinal)];

    private SettingsStore Store(FileSteps? steps = null)
    {
        var store = new SettingsStore(File_, steps ?? FileSteps.Real);
        store.Load();
        return store;
    }

    private byte[] Put(string text) => Put(Encoding.UTF8.GetBytes(text));

    private byte[] Put(byte[] content)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(File_)!);
        File.WriteAllBytes(File_, content);
        return content;
    }

    private static void Same(ConsoleSettings expected, ConsoleSettings found)
    {
        Assert.Equal(expected.WatchedFolders, found.WatchedFolders);
        Assert.Equal(expected with { WatchedFolders = null }, found with { WatchedFolders = null });
    }

    [Fact]
    public void Defaults_match_the_contract()
    {
        var loaded = new SettingsStore(File_).Load();
        Assert.Equal(SettingsState.Fine, loaded.Note.State);
        Assert.Equal(new ConsoleSettings { Theme = ThemeChoice.System, WatchedFolders = null, WatchNewFolders = true, SelectedLane = null, WindowPlacement = null }, loaded.Settings);
        Assert.Null(new SettingsStore(File_).Start(() => null).Settings.WatchedFolders);
        Assert.False(File.Exists(File_));  // so it is asked for again

        Assert.Equal([new WatchedFolder(FolderHost.Wsl, "Ubuntu", "/home/u/impossible")], new SettingsStore(File_).Start(() => new("Ubuntu", "/home/u")).Settings.WatchedFolders);
        Assert.Equal([new WatchedFolder(FolderHost.Wsl, "Ubuntu", "/home/u/impossible")], new SettingsStore(File_).Start(() => new("Debian", "/home/other")).Settings.WatchedFolders);

        Assert.True(Store().Save(new ConsoleSettings { WatchedFolders = [] }).Done);
        Assert.Equal([], new SettingsStore(File_).Start(() => new("Ubuntu", "/home/u")).Settings.WatchedFolders);
        Assert.Equal(Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA")!, "Heliograph", "console.json"), SettingsStore.Default);
    }

    [Fact]
    public void First_save_creates()
    {
        Assert.False(Directory.Exists(_folder));
        var saved = Store().Save(Full);
        Assert.True(saved.Done, saved.Note.ToString());
        Assert.Equal(["console.json"], Files());
    }

    /// <summary>A file on the disk of which a test can spoil or break a step.</summary>
    private sealed class Spied(string path, Func<byte[], byte[]>? written = null, Action? flushed = null) : FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None)
    {
        public override void Write(byte[] array, int offset, int count) => base.Write(written?.Invoke(array[offset..(offset + count)]) ?? array, offset, count);

        public override void Flush(bool flushToDisk)
        {
            base.Flush(flushToDisk);
            if (flushToDisk) { flushed?.Invoke(); }
        }
    }

    [Fact]
    public void Save_reads_back()
    {
        var store = Store();
        Assert.True(store.Save(Full).Done);
        Same(Full, new SettingsStore(File_).Load().Settings);
        Assert.True(store.Save(new ConsoleSettings()).Done);  // and each value goes back to nothing
        Same(new ConsoleSettings(), new SettingsStore(File_).Load().Settings);

        var old = File.ReadAllBytes(File_);
        var spoiled = Store(FileSteps.Real with { Create = path => new Spied(path, content => { content[5] ^= 1; return content; }) }).Save(Full);
        Assert.Equal((false, SettingsState.Failed), (spoiled.Done, spoiled.Note.State));
        Assert.Equal(old, File.ReadAllBytes(File_));
        Assert.Equal(["console.json"], Files());
        FileStream? held = null;
        foreach (var after in new Action<string>[] { to => File.AppendAllText(to, " "), to => held = new FileStream(to, FileMode.Open, FileAccess.Read, FileShare.None) })
        {
            var late = Store(FileSteps.Real with
            {
                Move = (from, to) =>
                {
                    FileSteps.Real.Move(from, to);
                    after(to);
                },
            }).Save(Full);
            Assert.Equal((false, SettingsState.Unproven), (late.Done, late.Note.State));
            Assert.NotEmpty(late.Note.Reason!);
        }
        held!.Dispose();
        Same(Full, new SettingsStore(File_).Load().Settings);
    }

    /// <summary>What the next load would call damaged, or read as something else, is not saved.</summary>
    [Fact]
    public void What_cannot_be_loaded_is_not_saved()
    {
        var store = Store();
        Assert.True(store.Save(Full).Done);
        var old = File.ReadAllBytes(File_);
        ConsoleSettings[] wrong =
        [
            Full with { WindowPlacement = new(0, 0, 0, 800, false) },
            Full with { WindowPlacement = new(double.NaN, 0, 10, 10, false) },
            Full with { WindowPlacement = new(0, double.NegativeInfinity, 10, 10, false) },
            Full with { WatchedFolders = [new(FolderHost.Windows, null, "x")] },
            Full with { WatchedFolders = [new(FolderHost.Wsl, null, "/home/u")] },
            Full with { Theme = (ThemeChoice)7 },
            Full with { SelectedLane = "\ud800" },
            Full with { SelectedLane = new string('x', 1 << 20) },
        ];
        foreach (var settings in wrong)
        {
            var saved = store.Save(settings);
            Assert.Equal((false, SettingsState.Failed), (saved.Done, saved.Note.State));
            Assert.NotEmpty(saved.Note.Reason!);
            Assert.Equal(old, File.ReadAllBytes(File_));
        }
        Assert.True(store.Save(Full).Done);
    }

    [Fact]
    public void Interrupted_save_keeps_old_file()
    {
        var full = new IOException("There is not enough space on the disk.");
        var (broken, flushed) = (false, 0);
        void Break() { if (broken) { throw full; } }
        FileSteps[] all =
        [
            FileSteps.Real with { Create = path => { Break(); return FileSteps.Real.Create(path); } },
            FileSteps.Real with { Create = path => new Spied(path, content => { Break(); return content; }) },
            FileSteps.Real with { Create = path => new Spied(path, flushed: () => { flushed++; Break(); }) },
            FileSteps.Real with { Read = path => { if (path != File_) { Break(); } return FileSteps.Real.Read(path); } },
            FileSteps.Real with { Move = (from, to) => { Break(); FileSteps.Real.Move(from, to); } },
        ];
        foreach (var steps in all)
        {
            broken = false;
            var store = Store(steps);
            Assert.True(store.Save(Full).Done);
            var old = File.ReadAllBytes(File_);
            broken = true;
            var saved = store.Save(new ConsoleSettings());
            Assert.Equal((false, new SettingsNote(SettingsState.Failed, File_, full.Message)), (saved.Done, saved.Note));
            Assert.Equal(old, File.ReadAllBytes(File_));
            Assert.Equal(["console.json"], Files());
            broken = false;
            Assert.True(store.Save(new ConsoleSettings()).Done);  // the same store, once there is space again
            Same(new ConsoleSettings(), new SettingsStore(File_).Load().Settings);
        }
        Assert.Equal(3, flushed);  // each save goes to the disk, not only to Windows
    }

    [Fact]
    public void Only_our_left_files_go()
    {
        Assert.True(Store().Save(Full).Done);
        string[] others = ["console.log", "console.json.bak", "console.json.backup.tmp", "console.json.0123.tmp", "helio.store", $"other.json.{Guid.NewGuid():N}.tmp"];
        foreach (var name in others.Append($"console.json.{Guid.NewGuid():N}.tmp")) { File.WriteAllText(Path.Combine(Path.GetDirectoryName(File_)!, name), name); }
        Assert.True(Store().Save(new ConsoleSettings()).Done);
        Assert.Equal(others.Append("console.json").Order(StringComparer.Ordinal), Files());
    }

    [Fact]
    public async Task Two_at_once()
    {
        ConsoleSettings Of(string lane, int at) => Full with { SelectedLane = $"{lane}/{at}", WatchNewFolders = lane == "one", WatchedFolders = [new(FolderHost.Wsl, lane, $"/home/{lane}/{at}")], WindowPlacement = new(at, at, 100 + at, 100, lane == "one") };
        using var together = new Barrier(2);
        var both = await Task.WhenAll(new[] { "one", "two" }.Select(lane => Task.Factory.StartNew(() =>
        {
            var store = Store();
            return Enumerable.Range(0, 50).Select(at =>
            {
                together.SignalAndWait(TimeSpan.FromSeconds(30));  // each pair of saves begins at the same moment
                return store.Save(Of(lane, at));
            }).ToList();
        }, TaskCreationOptions.LongRunning)));
        Assert.All(both.SelectMany(one => one), saved => Assert.True(saved.Done, saved.Note.ToString()));
        Assert.Equal(["console.json"], Files());
        var last = new SettingsStore(File_).Load();
        Assert.Equal(SettingsState.Fine, last.Note.State);
        Same(Of(last.Settings.SelectedLane!.Split('/')[0], 49), last.Settings);
    }

    [Fact]
    public void A_held_lock_is_busy()
    {
        var (store, late) = (Store(), new SettingsStore(File_));
        Assert.True(store.Save(Full).Done);
        var old = File.ReadAllBytes(File_);
        using (new FileStream(File_ + ".lock", FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            var clock = System.Diagnostics.Stopwatch.StartNew();
            Assert.Equal(SettingsState.Busy, store.Save(new ConsoleSettings()).Note.State);
            Assert.InRange(clock.Elapsed.TotalSeconds, 2, 4);
            Assert.Equal(old, File.ReadAllBytes(File_));
            Assert.Equal(SettingsState.Busy, late.Load().Note.State);
        }
        Assert.Equal((false, SettingsState.Busy), (late.Save(new ConsoleSettings()).Done, late.Save(new ConsoleSettings()).Note.State));  // it still has not seen what is there
        Assert.Equal(old, File.ReadAllBytes(File_));
        Same(Full, late.Load().Settings);
        Assert.True(late.Save(Full).Done);
        Assert.True(store.Save(new ConsoleSettings()).Done);
    }

    public static TheoryData<string, string> Damage => new()
    {
        { "empty", "" },
        { "cut", """{"schema_version": 1, "theme": "da""" },
        { "a list", "[]" },
        { "no version", "{}" },
        { "a text for the version", """{"schema_version": "1"}""" },
        { "version 0", """{"schema_version": 0}""" },
        { "a key twice", """{"schema_version": 1, "theme": "dark", "theme": "light"}""" },
        { "a theme nobody knows", """{"schema_version": 1, "theme": "sepia"}""" },
        { "nothing for a theme", """{"schema_version": 1, "theme": null}""" },
        { "nothing for a flag", """{"schema_version": 1, "watch_new_folders": null}""" },
        { "a version with a fraction", """{"schema_version": 1.5}""" },
        { "a server without a share", """{"schema_version": 1, "watched_folders": [{"host": "windows", "path": "\\\\server"}]}""" },
        { "a number for a theme", """{"schema_version": 1, "theme": 1}""" },
        { "no list of folders", """{"schema_version": 1, "watched_folders": {}}""" },
        { "a folder without a path", """{"schema_version": 1, "watched_folders": [{"host": "windows"}]}""" },
        { "a path that is not absolute", """{"schema_version": 1, "watched_folders": [{"host": "wsl", "distribution": "Ubuntu", "path": "~/impossible"}]}""" },
        { "a WSL folder without a distribution", """{"schema_version": 1, "watched_folders": [{"host": "wsl", "path": "/home/u"}]}""" },
        { "a Windows folder with one", """{"schema_version": 1, "watched_folders": [{"host": "windows", "distribution": "Ubuntu", "path": "D:\\x"}]}""" },
        { "a text for a flag", """{"schema_version": 1, "watch_new_folders": "yes"}""" },
        { "a text for a width", """{"schema_version": 1, "window_placement": {"left": 0, "top": 0, "width": "9", "height": 9, "maximized": false}}""" },
        { "a width without end", """{"schema_version": 1, "window_placement": {"left": 0, "top": 0, "width": 1e999, "height": 9, "maximized": false}}""" },
        { "a bad folder among good ones", """{"schema_version": 1, "watched_folders": [{"host": "windows", "path": "D:\\x"}, {"host": "windows", "path": "x"}, 5]}""" },
        { "a width of nothing", """{"schema_version": 1, "window_placement": {"left": 0, "top": 0, "width": 0, "height": 9, "maximized": false}}""" },
        { "a place too far", """{"schema_version": 1, "window_placement": {"left": -100001, "top": 0, "width": 9, "height": 9, "maximized": false}}""" },
        { "too large", """{"schema_version": 1}""" + new string(' ', (1 << 20) + 1 - 21) },
        { "half a character", """{"schema_version": 1, "selected_lane": "\ud800"}""" },
        { "no UTF-8", "\u00ff" },
    };

    [Theory]
    [MemberData(nameof(Damage))]
    public void Damaged_file_is_kept_aside(string what, string text)
    {
        var content = Put(what == "no UTF-8" ? [(byte)'"', 0xFF, (byte)'"'] : Encoding.UTF8.GetBytes(text));
        Directory.CreateDirectory(Path.GetDirectoryName(File_)!);
        File.WriteAllText(File_ + ".damaged", "an older one");
        var store = new SettingsStore(File_);
        var loaded = store.Load();
        Assert.Equal(SettingsState.Damaged, loaded.Note.State);
        Assert.NotEmpty(loaded.Note.Reason!);
        Same(new ConsoleSettings(), loaded.Settings);
        Assert.Equal(["console.json.damaged"], Files());
        Assert.Equal(content, File.ReadAllBytes(File_ + ".damaged"));
        Assert.True(store.Save(Full).Done);
        Same(Full, new SettingsStore(File_).Load().Settings);
    }

    [Fact]
    public void A_damaged_file_that_cannot_be_put_aside_stays()
    {
        var content = Put("{");
        File.WriteAllText(File_ + ".damaged", "an older one");
        var store = new SettingsStore(File_);
        using (new FileStream(File_ + ".damaged", FileMode.Open, FileAccess.Read, FileShare.None))
        {
            var note = store.Load().Note;
            Assert.Equal(SettingsState.Unreadable, note.State);
            Assert.Contains("cannot be put aside", note.Reason);
            Assert.False(store.Save(Full).Done);
            Assert.Equal(content, File.ReadAllBytes(File_));
        }
        Assert.False(store.Save(Full).Done);
        Assert.Equal(SettingsState.Damaged, store.Load().Note.State);
        Assert.Equal(content, File.ReadAllBytes(File_ + ".damaged"));
        Assert.True(store.Save(Full).Done);
    }

    [Fact]
    public async Task Another_console_is_not_moved_away()
    {
        var content = Put("{");
        Task<Saved>? other = null;
        var first = new SettingsStore(File_, FileSteps.Real with
        {
            Read = path =>
            {
                var read = FileSteps.Real.Read(path);
                other = Task.Run(() => Store().Save(Full));
                Assert.False(other.Wait(300));  // it waits for its turn
                return read;
            },
        });
        Assert.Equal(SettingsState.Damaged, first.Load().Note.State);
        Assert.True((await other!).Done);
        Same(Full, new SettingsStore(File_).Load().Settings);
        Assert.Equal(content, File.ReadAllBytes(File_ + ".damaged"));
    }

    [Fact]
    public void No_folder_no_settings()
    {
        Directory.CreateDirectory(_folder);
        File.WriteAllText(Path.GetDirectoryName(File_)!, "a file where the folder belongs");
        var store = new SettingsStore(File_);
        var loaded = store.Start(() => new("Ubuntu", "/home/u"));
        Assert.Equal(SettingsState.Unreadable, loaded.Note.State);
        Assert.NotEmpty(loaded.Note.Reason!);
        Assert.Equal("/home/u/impossible", loaded.Settings.WatchedFolders![0].Path);  // the console works all the same
        Assert.False(store.Save(Full).Done);
    }

    [Fact]
    public void Unknown_keys_are_kept()
    {
        const string Later = """{"a":[1,2.50,"ü",null,true]}""";
        Put("\uFEFF" + $$$"""
            {"later": {{{Later}}}, "schema_version": 1, "theme": "light",
             "watched_folders": [{"host": "windows", "path": "D:\\twice", "of": "the first"}, {"host": "windows", "path": "D:\\twice", "of": "the second"}, {"host": "windows", "path": "D:\\gone", "later": 1}, {"host": "windows", "path": "D:\\kept", "later": {{{Later}}}}],
             "window_placement": {"left": 1, "top": 2, "width": 3, "height": 4, "maximized": false, "later": {{{Later}}}}}
            """);  // with the mark that Notepad can write
        var store = new SettingsStore(File_);
        var loaded = store.Load();
        Assert.Equal((SettingsState.Fine, ThemeChoice.Light), (loaded.Note.State, loaded.Settings.Theme));
        var changed = loaded.Settings with { Theme = ThemeChoice.Dark, WatchedFolders = [new(FolderHost.Windows, null, @"D:\new"), loaded.Settings.WatchedFolders![3], .. loaded.Settings.WatchedFolders.Take(2)], WindowPlacement = new(5, 6, 7, 8, true) };
        Assert.True(store.Save(changed).Done);
        Same(changed, new SettingsStore(File_).Load().Settings);
        var root = JsonNode.Parse(File.ReadAllText(File_))!;
        foreach (var place in new[] { root, root["watched_folders"]![1]!, root["window_placement"]! })
        {
            Assert.Equal(Later, place["later"]!.ToJsonString(new() { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
        }
        Assert.Null(root["watched_folders"]![0]!["later"]);
        Assert.Equal(["the first", "the second"], root["watched_folders"]!.AsArray().Skip(2).Select(one => one!["of"]!.GetValue<string>()));
    }

    [Fact]
    public void Many_folders_are_saved_in_time()
    {
        var many = Full with { WatchedFolders = [.. Enumerable.Range(0, 9000).Select(at => new WatchedFolder(FolderHost.Windows, null, $@"D:\{at}"))] };
        var store = Store();
        Assert.True(store.Save(many).Done);
        var clock = System.Diagnostics.Stopwatch.StartNew();
        Assert.True(store.Save(many with { Theme = ThemeChoice.Light }).Done);
        Assert.InRange(clock.Elapsed.TotalSeconds, 0, 1.5);  // another console waits 2 s for its turn
    }

    [Fact]
    public void Newer_file_is_not_overwritten()
    {
        var before = Store();
        Assert.True(before.Save(Full).Done);
        Put("""{"schema_version": 99999999999999999999}""");
        Assert.Equal(SettingsState.Newer, new SettingsStore(File_).Load().Note.State);
        var newer = Put("""{"schema_version": 2, "theme": ["of a later form"]}""");
        var after = new SettingsStore(File_);
        var loaded = after.Start(() => new("Ubuntu", "/home/u"));
        Assert.Equal(SettingsState.Newer, loaded.Note.State);
        Assert.Equal(ThemeChoice.System, loaded.Settings.Theme);
        foreach (var store in new[] { before, after })  // one of them loaded before the newer file came
        {
            var saved = store.Save(Full);
            Assert.Equal((false, SettingsState.Newer), (saved.Done, saved.Note.State));
        }
        Assert.Equal(newer, File.ReadAllBytes(File_));
        Assert.Equal(["console.json"], Files());
    }

    [Fact]
    public void Unreadable_file_is_left_alone()
    {
        Assert.True(Store().Save(Full).Done);
        var old = File.ReadAllBytes(File_);
        var store = new SettingsStore(File_);
        Assert.False(store.Save(new ConsoleSettings()).Done);  // nothing was loaded yet
        using (new FileStream(File_, FileMode.Open, FileAccess.Read, FileShare.None))
        {
            Assert.Equal(SettingsState.Unreadable, store.Load().Note.State);
        }
        Assert.Equal(SettingsState.Unreadable, store.Save(new ConsoleSettings()).Note.State);  // it still has not seen them
        Assert.Equal(old, File.ReadAllBytes(File_));
        Assert.Equal(["console.json"], Files());
        store.Load();
        Assert.True(store.Save(new ConsoleSettings()).Done);
    }
}
