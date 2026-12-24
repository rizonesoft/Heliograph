using System;
using System.IO;
using System.Linq;
using System.Windows;
using Heliograph.Console.Core.Helio;
using Heliograph.Console.Core.Settings;
using Heliograph.Console.Core.Store;
using Heliograph.Console.Shell;
using Heliograph.Console.Themes;

namespace Heliograph.Console;

public partial class App : Application
{
    private WindowsAppMode? _windows;
    private ThemeService? _theme;

    /// <summary>The settings file of this start. A test gives its own.</summary>
    internal string Place { get; set; } = SettingsStore.Default;

    /// <summary>Puts the window on the screen. A test never does.</summary>
    internal Action<Window> Show { get; set; } = window => window.Show();

    /// <summary>The settings that every part of the console changes.</summary>
    internal LiveSettings? Settings { get; private set; }

    internal ThemeService? Theme => _theme;

    /// <summary>What the console did, beside its settings.</summary>
    internal HelioLog? Log { get; private set; }

    /// <summary>Where the views get their data.</summary>
    internal IStoreSource? Source { get; private set; }

    /// <summary>The time that the views show and count from.</summary>
    internal TimeProvider Clock { get; private set; } = TimeProvider.System;

    /// <summary>What changes the owner's store. Null in the demo, so that nothing pressed there can reach it.</summary>
    internal HelioRunner? Runner { get; private set; }

    /// <summary>What came of reading the settings file.</summary>
    internal SettingsNote? Note { get; private set; }

    /// <summary>Why the last save was not done when the console ended, null when the file holds everything.</summary>
    internal SettingsNote? Left { get; private set; }

    /// <summary>Reads the settings, draws the kept theme and only then makes the window, so it is never seen in another one.</summary>
    internal Window Begin(string settings, IAppModeSource windows, Func<Window> window, string[] arguments)
    {
        var store = new SettingsStore(settings);
        var loaded = store.Load();
        (Settings, Note) = (new LiveSettings(store, loaded), loaded.Note);
        var log = Log = new HelioLog(Path.Combine(Path.GetDirectoryName(settings)!, "console.log"));
        log.Settings("start", Note);
        Settings.Stored += note => log.Settings("save", note);
        _theme = new ThemeService(this, windows, Settings);
        var demo = arguments.Contains("--demo", StringComparer.Ordinal);
        if (demo)
        {
            var sample = new FixtureSource();
            (Source, Clock, Runner) = (sample, sample.Clock, null);
        }
        else
        {
            Runner = new HelioRunner(HelioInstall.Default, log);
            (Source, Clock) = (new HelioSource(Runner), TimeProvider.System);
        }
        MainWindow = window();
        if (demo) { MainWindow.Title = $"{MainWindow.Title} (Sample data)"; }
        return MainWindow;
    }

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        _windows = new WindowsAppMode();
        Show(Begin(Place, _windows, () => new MainWindow(), e.Args));
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _theme?.Dispose();
        _windows?.Dispose();
        Left = Settings?.Settle();  // the last choice is on its way to the file
        Log?.Settings("end", Left);
        base.OnExit(e);
    }
}
