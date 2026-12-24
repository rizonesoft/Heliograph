using System;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Threading;
using Heliograph.Console.Core.Settings;

namespace Heliograph.Console.Themes;

/// <summary>The theme of the whole program: the choice, what it comes to, and the generated dictionary that goes with it.</summary>
public sealed class ThemeService : IDisposable
{
    private readonly Application _application;
    private readonly IAppModeSource _windows;
    private readonly LiveSettings _settings;
    private ResourceDictionary? _theme;
    private bool _chosen;  // by the owner, in this run
    private bool _over;

    /// <summary>Applies the kept choice at once. Belongs to the thread of the application.</summary>
    public ThemeService(Application application, IAppModeSource windows, LiveSettings settings)
    {
        (_application, _windows, _settings) = (application, windows, settings);
        _application.Resources.MergedDictionaries.Add(Load("Shared"));
        Choice = settings.Current.Theme;
        Draw(Now());
        _windows.Changed += Follow;
        _settings.Reread += Follow;
        _settings.Stored += Follow;
        Update();  // Windows can have changed before it was followed
    }

    public ThemeChoice Choice { get; private set; }

    /// <summary>Light or Dark, whatever the choice.</summary>
    public ThemeChoice Effective { get; private set; }

    /// <summary>Why the choice of this run is not in the file, null when it is and while a save is on its way.</summary>
    public SettingsNote? Unsaved { get; private set; }

    /// <summary>The choice, what it comes to or what became of its save is another one now.</summary>
    public event Action? Changed;

    /// <summary>Draws the choice at once and keeps it. The task says what became of the save; null when the choice was there already and kept.</summary>
    public Task<Saved>? Apply(ThemeChoice choice)
    {
        _application.Dispatcher.VerifyAccess();
        if (choice == Choice && Unsaved is null) { return null; }
        _chosen = true;
        var saved = _settings.Change(old => old with { Theme = choice });
        Update();
        return saved;
    }

    /// <summary>Nothing is drawn or told after it, also not what already waits for the thread of the application.</summary>
    public void Dispose()
    {
        _over = true;
        _windows.Changed -= Follow;
        _settings.Reread -= Follow;
        _settings.Stored -= Follow;
    }

    private ThemeChoice Now() => Choice != ThemeChoice.System ? Choice : _windows.IsDark ? ThemeChoice.Dark : ThemeChoice.Light;

    private void Follow(SettingsNote _) => Follow();

    private void Follow() => _application.Dispatcher.BeginInvoke(Update, DispatcherPriority.Normal);

    /// <summary>Goes by the choice and the mode of this moment, whatever was told before.</summary>
    private void Update()
    {
        if (_over) { return; }
        var before = (Choice, Effective, Unsaved);
        Choice = _settings.Current.Theme;
        if (Now() is var now && now != Effective) { Draw(now); }
        var storage = _settings.Storage;
        Unsaved = _chosen && storage.Kept?.Theme != Choice ? storage.Failure : null;
        if (before != (Choice, Effective, Unsaved)) { Changed?.Invoke(); }
    }

    private void Draw(ThemeChoice theme)
    {
        // WPF keeps dictionaries of its own in the same list, so ours is found by itself and never by its place.
        var (all, next) = (_application.Resources.MergedDictionaries, Load(theme.ToString()));
        if (_theme is not null && all.IndexOf(_theme) is >= 0 and var at) { all[at] = next; }
        else { all.Add(next); }
        (_theme, Effective) = (next, theme);
#pragma warning disable WPF0001 // ThemeMode is marked as one that can still change
        _application.ThemeMode = theme == ThemeChoice.Dark ? ThemeMode.Dark : ThemeMode.Light;
#pragma warning restore WPF0001
    }

    private static ResourceDictionary Load(string name) =>
        (ResourceDictionary)Application.LoadComponent(new Uri($"/Heliograph.Console;component/Themes/Generated/Tokens.{name}.xaml", UriKind.Relative));
}
