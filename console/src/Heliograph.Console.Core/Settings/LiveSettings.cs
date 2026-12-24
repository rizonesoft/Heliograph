namespace Heliograph.Console.Core.Settings;

/// <summary>
/// The settings of the running console. Every part of it changes them here, since the file is saved as a whole and a
/// part that saved its own copy would undo what another part has changed.
/// </summary>
public sealed class LiveSettings
{
    private readonly Lock _turn = new();
    private readonly SettingsStore _store;
    private List<Func<ConsoleSettings, ConsoleSettings>>? _unread;  // the changes of this run while the file was not read yet
    private Task<Saved>? _next;  // a save that has not begun
    private Task _last = Task.CompletedTask;

    public LiveSettings(SettingsStore store, Loaded loaded)
    {
        (_store, Current) = (store, loaded.Settings);
        if (loaded.Note.State is not (SettingsState.Fine or SettingsState.Damaged)) { _unread = []; }
    }

    public ConsoleSettings Current { get; private set; }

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
            if (_next is null)
            {
                _next = _last.ContinueWith(_ => Save(), CancellationToken.None, TaskContinuationOptions.None, TaskScheduler.Default);
                _last = _next;
            }
            return _next;
        }
    }

    /// <summary>Waits for the saves that were asked for. False when they are not over by then.</summary>
    public bool Settle(TimeSpan patience)
    {
        Task last;
        lock (_turn) { last = _last; }
        return Task.WaitAny([last], patience) == 0;
    }

    private Saved Save()
    {
        ConsoleSettings now;
        bool unread;
        lock (_turn) { (_next, now, unread) = (null, Current, _unread is not null); }
        if (unread)
        {
            var loaded = _store.Load();
            if (loaded.Note.State is not (SettingsState.Fine or SettingsState.Damaged)) { return new Saved(false, loaded.Note); }
            lock (_turn)
            {
                Current = now = _unread!.Aggregate(loaded.Settings, (settings, change) => change(settings));
                _unread = null;
            }
            Reread?.Invoke();
        }
        return _store.Save(now);
    }
}
