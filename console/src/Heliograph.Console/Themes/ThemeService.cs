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

    /// <summary>Applies the kept choice at once. Belongs to the thread of the application.</summary>
    public ThemeService(Application application, IAppModeSource windows, LiveSettings settings)
    {
        (_application, _windows, _settings) = (application, windows, settings);
        _application.Resources.MergedDictionaries.Add(Load("Shared"));
        Choice = settings.Current.Theme;
        Draw(Now());
        _windows.Changed += Follow;
        _settings.Reread += Follow;
        Update();  // Windows can have changed before it was followed
    }

    public ThemeChoice Choice { get; private set; }

    /// <summary>Light or Dark, whatever the choice.</summary>
    public ThemeChoice Effective { get; private set; }

    /// <summary>The choice or what it comes to is another one now.</summary>
    public event Action? Changed;

    /// <summary>Draws the choice at once and keeps it. The task says what became of the save; null when the choice was there already.</summary>
    public Task<Saved>? Apply(ThemeChoice choice)
    {
        _application.Dispatcher.VerifyAccess();
        if (choice == Choice) { return null; }
        var saved = _settings.Change(old => old with { Theme = choice });
        Update();
        return saved;
    }

    public void Dispose()
    {
        _windows.Changed -= Follow;
        _settings.Reread -= Follow;
    }

    private ThemeChoice Now() => Choice != ThemeChoice.System ? Choice : _windows.IsDark ? ThemeChoice.Dark : ThemeChoice.Light;

    private void Follow() => _application.Dispatcher.BeginInvoke(Update, DispatcherPriority.Normal);

    /// <summary>Goes by the choice and the mode of this moment, whatever was told before.</summary>
    private void Update()
    {
        var before = (Choice, Effective);
        Choice = _settings.Current.Theme;
        if (Now() is var now && now != Effective) { Draw(now); }
        if (before != (Choice, Effective)) { Changed?.Invoke(); }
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
