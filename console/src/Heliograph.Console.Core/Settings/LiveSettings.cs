using System.Globalization;

namespace Heliograph.Console.Core.Settings;

/// <summary>
/// What the file holds, as far as this run has read or written it (null while that is not known), and why the last
/// save was not done (null when it was, and while another one is on its way, which writes all of the settings).
/// </summary>
public sealed record Storage(ConsoleSettings? Kept, SettingsNote? Failure);

/// <summary>
/// The settings of the running console. Every part of it changes them here, since the file is saved as a whole and a
/// part that saved its own copy would undo what another part has changed.
/// </summary>
public sealed class LiveSettings
{
    /// <summary>
    /// The longest that saves can be on their way: one that runs, which may load first, and one that stands for all that
    /// was asked for since. That is three waits for another console, and time for the disk.
    /// </summary>
    private static readonly TimeSpan Longest = (3 * SettingsStore.Patience) + TimeSpan.FromSeconds(4);

    private readonly Lock _turn = new();
    private readonly SettingsStore _store;
    private List<Func<ConsoleSettings, ConsoleSettings>>? _unread;  // the changes of this run while the file was not read yet
    private Task<Saved>? _next;  // a save that has not begun
    private Task _last = Task.CompletedTask;

    public LiveSettings(SettingsStore store, Loaded loaded)
    {
        (_store, Current) = (store, loaded.Settings);
        var read = loaded.Note.State is SettingsState.Fine or SettingsState.Damaged;
        if (!read) { _unread = []; }
        Storage = new Storage(read ? loaded.Settings : null, null);
    }

    public ConsoleSettings Current { get; private set; }

    public Storage Storage { get; private set; }

    /// <summary>
    /// A save ended with this note, which a damaged file has also when the save was done. <c>Storage</c> says what holds now.
    /// Comes on any thread.
    /// </summary>
    public event Action<SettingsNote>? Stored;

    /// <summary>A file that could not be read before was read, and <c>Current</c> holds what it held. Comes on any thread.</summary>
    public event Action? Reread;

    /// <summary>
    /// Changes the settings at once and saves them behind the caller, who may be the thread of the window: the store can
    /// wait for another console. A choice holds for this run also when it could not be saved; the next save writes it.
    /// </summary>
    public Task<Saved> Change(Func<ConsoleSettings, ConsoleSettings> change)
    {
        lock (_turn)
        {
            Current = change(Current);
            _unread?.Add(change);
            Storage = Storage with { Failure = null };
            if (_next is null)
            {
                _next = _last.ContinueWith(_ => Save(), CancellationToken.None, TaskContinuationOptions.None, TaskScheduler.Default);
                _last = _next;
            }
            return _next;
        }
    }

    /// <summary>Waits for the saves that were asked for. Null when the last one was done, else why it was not.</summary>
    public SettingsNote? Settle() => Settle(Longest);

    internal SettingsNote? Settle(TimeSpan patience)
    {
        Task last;
        lock (_turn) { last = _last; }
        return Task.WaitAny([last], patience) == 0
            ? Storage.Failure
            : _store.Note(SettingsState.Failed, string.Create(CultureInfo.InvariantCulture, $"the last save did not end in {patience.TotalSeconds:0.#} s"));
    }

    private Saved Save()
    {
        var (saved, kept) = Write();
        lock (_turn) { Storage = new Storage(kept, saved.Done || _next is not null ? null : saved.Note); }
        Stored?.Invoke(saved.Note);
        return saved;
    }

    /// <summary>Saves what holds now, and gives what the file is known to hold after it.</summary>
    private (Saved Saved, ConsoleSettings? Kept) Write()
    {
        var kept = Storage.Kept;
        ConsoleSettings now;
        bool unread;
        SettingsNote? damaged = null;
        lock (_turn) { (_next, now, unread) = (null, Current, _unread is not null); }
        if (unread)
        {
            var loaded = _store.Load();
            if (loaded.Note.State is not (SettingsState.Fine or SettingsState.Damaged)) { return (new Saved(false, loaded.Note), kept); }
            kept = loaded.Settings;
            if (loaded.Note.State == SettingsState.Damaged) { damaged = loaded.Note; }
            lock (_turn)
            {
                Current = now = _unread!.Aggregate(loaded.Settings, (settings, change) => change(settings));
                _unread = null;
            }
            Reread?.Invoke();
        }
        var saved = _store.Save(now);
        if (!saved.Done) { return (saved, saved.Note.State == SettingsState.Unproven ? null : kept); }  // then the new file is there, and nobody has seen what it holds
        return (damaged is null ? saved : saved with { Note = damaged }, now);  // the save finds no damaged file any more, and says nothing of it
    }
}
