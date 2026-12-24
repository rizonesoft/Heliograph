using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace Heliograph.Console.Themes;

/// <summary>
/// The app mode of this user's Windows, followed while the console runs. Windows signals an event when a value of the
/// key is set, which needs no window and no waiting thread.
/// </summary>
public sealed class WindowsAppMode : IAppModeSource, IDisposable
{
    private const string Personalize = @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
    private const uint LastSet = 0x4;
    private const uint AnyThread = 0x10000000;  // else the watch ends with the thread of the pool that asked for it
    private static readonly TimeSpan Again = TimeSpan.FromSeconds(2);

    private readonly Lock _turn = new();
    private readonly string _name;
    private readonly AutoResetEvent _signal = new(false);
    private RegistryKey? _key;
    private RegisteredWaitHandle? _wait;
    private bool _over;

    public WindowsAppMode() : this(Personalize) { }

    internal WindowsAppMode(string key)
    {
        _name = key;
        lock (_turn) { Follow(); }
    }

    public bool IsDark { get; private set; }

    /// <summary>Comes on a thread of the pool, and <c>Dispose</c> waits for it, so a handler never waits for the one that disposes.</summary>
    public event Action? Changed;

    public void Dispose()
    {
        lock (_turn)
        {
            if (_over) { return; }
            _over = true;
            _wait?.Unregister(null);
            _key?.Dispose();
            _signal.Dispose();
        }
    }

    private void Look()
    {
        lock (_turn)
        {
            if (_over) { return; }
            _wait?.Unregister(null);
            var before = IsDark;
            Follow();
            if (IsDark != before) { Changed?.Invoke(); }  // in the turn, so that Dispose ends after it and nothing comes later
        }
    }

    /// <summary>Asks for the next change, then reads, so that none falls between the two. What cannot be watched is tried again.</summary>
    private void Follow()
    {
        var watched = Watch();
        IsDark = Read() ?? IsDark;
        _wait = ThreadPool.RegisterWaitForSingleObject(_signal, (_, _) => Look(), null, watched ? Timeout.InfiniteTimeSpan : Again, executeOnlyOnce: true);
    }

    private bool Watch()
    {
        for (var fresh = false; ; fresh = true)
        {
            try { _key ??= Registry.CurrentUser.OpenSubKey(_name); }
            catch (Exception error) when (Refused(error)) { return false; }
            if (_key is null) { return false; }
            if (RegNotifyChangeKeyValue(_key.Handle, false, LastSet | AnyThread, _signal.SafeWaitHandle, true) == 0) { return true; }
            _key.Dispose();  // of a key that was deleted; another of its name can be there already
            _key = null;
            if (fresh) { return false; }
        }
    }

    /// <summary>Only the number 0 is dark; Windows itself draws light when there is no value. Null when it cannot be read now.</summary>
    private bool? Read()
    {
        try
        {
            if (_key is not null) { return _key.GetValue("AppsUseLightTheme") is 0; }
            using var key = Registry.CurrentUser.OpenSubKey(_name);
            return key?.GetValue("AppsUseLightTheme") is 0;
        }
        catch (Exception error) when (Refused(error)) { return null; }
    }

    private static bool Refused(Exception error) => error is IOException or SecurityException or UnauthorizedAccessException;

    [DllImport("advapi32.dll")]
    private static extern int RegNotifyChangeKeyValue(SafeRegistryHandle key, bool subtree, uint filter, SafeWaitHandle signal, bool asynchronous);
}
