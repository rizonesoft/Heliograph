using System.Diagnostics;
using Heliograph.Console.Core.Settings;
using Xunit;

namespace Heliograph.Console.Tests;

public sealed class LiveSettingsTests : IDisposable
{
    private readonly string _folder = Directory.CreateTempSubdirectory("helio console live ").FullName;

    private string File_ => Path.Combine(_folder, "console.json");

    public void Dispose() => Directory.Delete(_folder, recursive: true);

    private LiveSettings Live(FileSteps? steps = null)
    {
        var store = new SettingsStore(File_, steps ?? FileSteps.Real);
        return new LiveSettings(store, store.Load());
    }

    private ConsoleSettings Kept()
    {
        var loaded = new SettingsStore(File_).Load();
        Assert.Equal(SettingsState.Fine, loaded.Note.State);
        return loaded.Settings;
    }

    /// <summary>What another console does while it works on the file.</summary>
    private FileStream Lock() => new(File_ + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);

    [Fact]
    public async Task Parts_do_not_undo_each_other()
    {
        var live = Live();
        Assert.True((await live.Change(old => old with { Theme = ThemeChoice.Dark })).Done);
        Assert.True((await live.Change(old => old with { SelectedLane = "a/b" })).Done);
        Assert.Equal((ThemeChoice.Dark, "a/b"), (Kept().Theme, Kept().SelectedLane));

        Task<Task<Saved>>? other = null;
        var first = live.Change(old =>
        {
            other = Task.Factory.StartNew(() => live.Change(now => now with { WatchNewFolders = false }), CancellationToken.None, TaskCreationOptions.None, TaskScheduler.Default);
            Assert.False(other.Wait(300));  // it waits for its turn, or it would be undone here
            return old with { SelectedLane = "c/d" };
        });
        Assert.True((await first).Done);
        Assert.True((await await other!).Done);
        Assert.Equal((false, "c/d"), (Kept().WatchNewFolders, Kept().SelectedLane));

        using var together = new Barrier(2);
        await Task.WhenAll(new Func<ConsoleSettings, int, ConsoleSettings>[]
        {
            (old, at) => old with { SelectedLane = $"lane/{at}" },
            (old, at) => old with { WindowPlacement = new(at, at, 100, 100, false) },
        }.Select(part => Task.Factory.StartNew(() =>
        {
            for (var at = 0; at < 50; at++)
            {
                Assert.True(together.SignalAndWait(TimeSpan.FromSeconds(30)), "the two did not meet");
                var round = at;
                live.Change(old => part(old, round));
            }
        }, TaskCreationOptions.LongRunning)));
        Assert.True(live.Settle());
        foreach (var found in new[] { live.Current, Kept() })
        {
            Assert.Equal((ThemeChoice.Dark, "lane/49", new WindowPlacement(49, 49, 100, 100, false)), (found.Theme, found.SelectedLane, found.WindowPlacement));
        }
    }

    [Fact]
    public async Task A_failed_save_keeps_the_choice()
    {
        var full = true;
        var live = Live(FileSteps.Real with { Move = (from, to) => { if (full) { throw new IOException("There is not enough space on the disk."); } FileSteps.Real.Move(from, to); } });
        var saved = await live.Change(old => old with { Theme = ThemeChoice.Dark });
        Assert.Equal((false, SettingsState.Failed), (saved.Done, saved.Note.State));
        Assert.Equal(ThemeChoice.Dark, live.Current.Theme);
        Assert.Equal(ThemeChoice.System, Kept().Theme);
        full = false;
        Assert.True((await live.Change(old => old with { SelectedLane = "a/b" })).Done);
        Assert.Equal((ThemeChoice.Dark, "a/b"), (Kept().Theme, Kept().SelectedLane));
    }

    [Fact]
    public void A_change_does_not_wait_for_the_file()
    {
        var writes = 0;
        var live = Live(FileSteps.Real with { Create = path => { writes++; return FileSteps.Real.Create(path); } });
        using (Lock())
        {
            var took = Stopwatch.StartNew();
            foreach (var theme in new[] { ThemeChoice.Dark, ThemeChoice.Light, ThemeChoice.Dark })
            {
                live.Change(old => old with { Theme = theme });
                Assert.Equal(theme, live.Current.Theme);
            }
            Assert.InRange(took.ElapsedMilliseconds, 0, 100);
            Assert.False(live.Settle(TimeSpan.FromMilliseconds(100)));
        }
        Assert.True(live.Settle());
        Assert.Equal(ThemeChoice.Dark, Kept().Theme);
        Assert.InRange(writes, 1, 2);  // one that ran and one for all that came since, which bounds the wait at the end
    }

    [Fact]
    public async Task A_file_held_at_the_start_is_read_later()
    {
        await Live().Change(_ => new ConsoleSettings { Theme = ThemeChoice.Dark, SelectedLane = "a/b", WatchNewFolders = false });
        var (told, live) = (0, (LiveSettings?)null);
        using (Lock()) { live = Live(); }
        live.Reread += () => told++;
        Assert.Equal(ThemeChoice.System, live.Current.Theme);
        Assert.True((await live.Change(old => old with { SelectedLane = "c/d" })).Done);
        foreach (var found in new[] { live.Current, Kept() })
        {
            Assert.Equal((ThemeChoice.Dark, "c/d", false), (found.Theme, found.SelectedLane, found.WatchNewFolders));
        }
        Assert.True((await live.Change(old => old with { WatchNewFolders = true })).Done);
        Assert.Equal((1, true), (told, Kept().WatchNewFolders));
    }

    [Fact]
    public async Task A_damaged_file_held_at_the_start_is_told()
    {
        File.WriteAllText(File_, "{");
        LiveSettings live;
        using (Lock()) { live = Live(); }
        var saved = await live.Change(old => old with { Theme = ThemeChoice.Dark });
        Assert.Equal((true, SettingsState.Damaged, ThemeChoice.Dark), (saved.Done, saved.Note.State, Kept().Theme));
        Assert.Equal("{", File.ReadAllText(File_ + ".damaged"));
        Assert.Equal(SettingsState.Fine, (await live.Change(old => old with { SelectedLane = "a/b" })).Note.State);
    }

    [Fact]
    public async Task A_newer_file_is_never_written()
    {
        const string newer = """{"schema_version":2,"theme":"plaid"}""";
        File.WriteAllText(File_, newer);
        var live = Live();
        var saved = await live.Change(old => old with { Theme = ThemeChoice.Dark });
        Assert.Equal((false, SettingsState.Newer, ThemeChoice.Dark), (saved.Done, saved.Note.State, live.Current.Theme));
        Assert.Equal(newer, File.ReadAllText(File_));
    }
}
