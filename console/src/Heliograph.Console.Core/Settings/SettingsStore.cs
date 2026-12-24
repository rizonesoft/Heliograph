using System.Diagnostics;
using System.Text.Json.Nodes;

namespace Heliograph.Console.Core.Settings;

public enum SettingsState
{
    Fine,

    /// <summary>The file was no settings file. It is kept as <c>console.json.damaged</c>.</summary>
    Damaged,

    /// <summary>A newer console wrote the file. It is left as it is.</summary>
    Newer,

    /// <summary>The file is there and cannot be read, or not be put aside.</summary>
    Unreadable,

    /// <summary>Another console held the lock for too long.</summary>
    Busy,

    /// <summary>A save broke off. The old file is whole.</summary>
    Failed,

    /// <summary>The new file is in its place, but it cannot be read again or does not hold what was saved.</summary>
    Unproven,
}

/// <summary>What happened to the file, for the log and the window. A file never makes the store throw.</summary>
public sealed record SettingsNote(SettingsState State, string Path, string? Reason = null);

public sealed record Loaded(ConsoleSettings Settings, SettingsNote Note);

public sealed record Saved(bool Done, SettingsNote Note);

/// <summary>The steps on the disk, so that a test can break one of them.</summary>
internal sealed record FileSteps(Func<string, FileStream> Create, Func<string, byte[]> Read, Action<string, string> Move)
{
    public static readonly FileSteps Real = new(
        path => new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None),
        path =>
        {
            using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
            if (file.Length > SettingsJson.Most) { throw new DamagedException($"it is larger than {SettingsJson.Most} bytes"); }
            var content = new byte[file.Length];
            file.ReadExactly(content);
            return content;
        },
        (from, to) => File.Move(from, to, overwrite: true));
}

/// <summary>
/// Keeps the settings in one file. Whoever reads or writes it holds <c>console.json.lock</c>, so two consoles take turns,
/// and what is there is always one whole file of one of them.
/// </summary>
public sealed class SettingsStore
{
    internal static readonly TimeSpan Patience = TimeSpan.FromSeconds(2);

    private readonly string _path;
    private readonly FileSteps _steps;
    private SettingsNote? _refusal;

    public SettingsStore(string path) : this(path, FileSteps.Real) { }

    internal SettingsStore(string path, FileSteps steps)
    {
        (_path, _steps) = (Path.GetFullPath(path), steps);
        _refusal = new SettingsNote(SettingsState.Unreadable, _path, "it was not loaded yet");
    }

    public static string Default => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Heliograph", "console.json");

    /// <summary>Loads, and decides the watched folders when nobody has yet. Without a home they are asked for at the next start.</summary>
    public Loaded Start(Func<FirstHome?> home)
    {
        var loaded = Load();
        if (loaded.Settings.WatchedFolders is not null || home() is not { } at || !at.Path.StartsWith('/') || at.Distribution.Length == 0) { return loaded; }
        var settings = loaded.Settings with { WatchedFolders = [new WatchedFolder(FolderHost.Wsl, at.Distribution, at.Path.TrimEnd('/') + "/impossible")] };
        if (_refusal is not null) { return new Loaded(settings, loaded.Note); }
        var saved = Save(settings);
        return new Loaded(settings, saved.Done && loaded.Note.State != SettingsState.Fine ? loaded.Note : saved.Note);
    }

    public Loaded Load()
    {
        var note = Held(() =>
        {
            var (settings, _, found) = Look();
            return (settings, found);
        }, out ConsoleSettings? read);
        _refusal = note.State is SettingsState.Fine or SettingsState.Damaged ? null : note;
        return new Loaded(read ?? new ConsoleSettings(), note);
    }

    /// <summary>Saves the settings as a whole. Refuses while the file holds settings that this store has not read or cannot read.</summary>
    public Saved Save(ConsoleSettings settings)
    {
        if (_refusal is not null) { return new Saved(false, _refusal); }
        var note = Held(() =>
        {
            var (_, root, found) = Look();  // it can have changed since the load
            return root is null ? (false, found) : Write(settings, root) is { } failed ? (false, failed) : (true, found);
        }, out bool done);
        return new Saved(done, note);
    }

    /// <summary>What the file holds now; the object is null when it may not be written over.</summary>
    private (ConsoleSettings? Settings, JsonObject? Root, SettingsNote Note) Look()
    {
        try
        {
            var root = SettingsJson.Parse(_steps.Read(_path));
            var version = SettingsJson.VersionOf(root);
            return version != SettingsJson.Version
                ? (null, null, Note(SettingsState.Newer, $"schema_version is {version}, and this console knows {SettingsJson.Version}"))
                : (SettingsJson.Read(root), root, Fine);
        }
        catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            return (new ConsoleSettings(), [], Fine);
        }
        catch (Exception error) when (OfTheDisk(error))
        {
            return (null, null, Note(SettingsState.Unreadable, error.Message));
        }
        catch (DamagedException damage)
        {
            try
            {
                _steps.Move(_path, _path + ".damaged");
                return (new ConsoleSettings(), [], Note(SettingsState.Damaged, damage.Message));
            }
            catch (Exception error) when (OfTheDisk(error))
            {
                return (null, null, Note(SettingsState.Unreadable, $"{damage.Message}, and it cannot be put aside: {error.Message}"));
            }
        }
    }

    private SettingsNote? Write(ConsoleSettings settings, JsonObject root)
    {
        byte[] content;
        try { content = SettingsJson.Write(settings, root); }
        catch (DamagedException error) { return Note(SettingsState.Failed, $"the settings cannot be saved: {error.Message}"); }
        var (temporary, moved) = ($"{_path}.{Guid.NewGuid():N}.tmp", false);
        try
        {
            foreach (var left in Directory.EnumerateFiles(Path.GetDirectoryName(_path)!, Path.GetFileName(_path) + ".*.tmp").Where(IsOurs)) { File.Delete(left); }
            using (var file = _steps.Create(temporary))
            {
                file.Write(content, 0, content.Length);
                file.Flush(flushToDisk: true);
            }
            if (!_steps.Read(temporary).AsSpan().SequenceEqual(content)) { return Note(SettingsState.Failed, "the new file does not hold what was written"); }
            _steps.Move(temporary, _path);
            moved = true;
            return _steps.Read(_path).AsSpan().SequenceEqual(content) ? null : Note(SettingsState.Unproven, "the file does not hold what was saved");
        }
        catch (Exception error) when (OfTheDisk(error) || error is DamagedException)
        {
            return Note(moved ? SettingsState.Unproven : SettingsState.Failed, error.Message);
        }
        finally
        {
            try { File.Delete(temporary); }
            catch (Exception error) when (OfTheDisk(error)) { }  // the next save removes it
        }
    }

    /// <summary>Whether this is a temporary file that a store made: <c>console.json.</c>, 32 digits of a GUID, <c>.tmp</c>.</summary>
    private bool IsOurs(string file) => Path.GetFileName(file)[(Path.GetFileName(_path).Length + 1)..^4] is { Length: 32 } name && Guid.TryParseExact(name, "N", out _);

    /// <summary>Does the work while no other console does any.</summary>
    private SettingsNote Held<T>(Func<(T, SettingsNote)> work, out T? result)
    {
        var waited = Stopwatch.StartNew();
        while (true)
        {
            FileStream held;
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
                held = new FileStream(_path + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            }
            catch (IOException error) when ((error.HResult & 0xFFFF) is 32 or 33)  // another one has it open
            {
                if (waited.Elapsed < Patience)
                {
                    Thread.Sleep(20);
                    continue;
                }
                result = default;
                return Note(SettingsState.Busy, "another console holds it");
            }
            catch (Exception error) when (OfTheDisk(error))
            {
                result = default;
                return Note(SettingsState.Unreadable, error.Message);
            }
            using (held)
            {
                (result, var note) = work();
                return note;
            }
        }
    }

    private SettingsNote Fine => Note(SettingsState.Fine);

    internal SettingsNote Note(SettingsState state, string? reason = null) => new(state, _path, reason);

    private static bool OfTheDisk(Exception error) => error is IOException or UnauthorizedAccessException;
}
