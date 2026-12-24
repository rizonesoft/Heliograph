using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using Heliograph.Console.Core.Settings;
using Heliograph.Console.Themes;
using Microsoft.Win32;
using Xunit;

namespace Heliograph.Console.Parity;

#pragma warning disable WPF0001 // ThemeMode is marked as one that can still change

[Collection(TheApplication.Name)]
public sealed class ThemeTests : IDisposable
{
    private readonly string _folder = Directory.CreateTempSubdirectory("helio console theme ").FullName;
    private readonly FixedMode _windows = new();

    private string File_ => Path.Combine(_folder, "console.json");

    /// <summary>
    /// The real App without its start. WPF asks for OnStartup when an Application is made, not when it is run, and that of
    /// App opens the owner's console: their settings, their Windows and a window on their screen.
    /// </summary>
    internal sealed class Quiet : App
    {
        protected override void OnStartup(StartupEventArgs e) { }

        /// <summary>The start that a person makes with these words after the name of the program. WPF reads them from the process.</summary>
        public void Start(string[] words)
        {
            var asked = (StartupEventArgs)Activator.CreateInstance(typeof(StartupEventArgs), nonPublic: true)!;
            typeof(StartupEventArgs).GetField("_args", BindingFlags.Instance | BindingFlags.NonPublic)!.SetValue(asked, words);
            base.OnStartup(asked);
        }

        /// <summary>What WPF calls when the console ends. The process has one Application, so a test cannot end it.</summary>
        public void Leave() => OnExit(null!);
    }

    /// <summary>The one application that a process can have, empty again for each test.</summary>
    internal static App Bare()
    {
        var application = Application.Current as App ?? new Quiet { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        application.ThemeMode = ThemeMode.None;
        application.Resources.MergedDictionaries.Clear();
        return application;
    }

    public void Dispose()
    {
        Sta.Run(() => Bare());
        Directory.Delete(_folder, recursive: true);
    }

    internal sealed class FixedMode : IAppModeSource
    {
        public bool IsDark { get; private set; }

        public event Action? Changed;

        public bool IsFollowed => Changed is not null;

        public void Set(bool dark)
        {
            IsDark = dark;
            Changed?.Invoke();
        }
    }

    /// <summary>The console as it starts, with a window that is never shown.</summary>
    private App Begun()
    {
        var application = Bare();
        application.Begin(File_, _windows, () => new Window(), []).Close();
        return application;
    }

    /// <summary>The end of a run: nothing follows any more and the last save is over.</summary>
    private static void Ended(App application)
    {
        application.Theme!.Dispose();
        Assert.Null(application.Settings!.Settle());
    }

    /// <summary>Runs on the thread of WPF after all that was asked for there before.</summary>
    private static void Later(Action body) => Application.Current.Dispatcher.Invoke(body, DispatcherPriority.ContextIdle, TestContext.Current.CancellationToken);

    private static Color Token(string theme, string name)
    {
        var design = Environment.GetEnvironmentVariable("HELIO_CONSOLE_DESIGN")!;
        using var tokens = JsonDocument.Parse(File.ReadAllText(Path.Combine(design, "tokens.json")));
        return (Color)ColorConverter.ConvertFromString(tokens.RootElement.GetProperty("color").GetProperty(theme).GetProperty(name).GetString()!);
    }

    private static Color Drawn(FrameworkElement element) => ((SolidColorBrush)element.GetValue(Panel.BackgroundProperty)).Color;

    private static Color Background(App application) => ((SolidColorBrush)application.FindResource("Brush.bg")).Color;

    [Fact]
    public void Apply_swaps_dictionary() => Sta.Run(() =>
    {
        var application = Bare();
        var foreign = new ResourceDictionary { ["Foreign"] = "kept" };
        application.Resources.MergedDictionaries.Add(foreign);
        application.Begin(File_, _windows, () => new Window(), []).Close();
        var theme = application.Theme!;
        var changes = 0;
        theme.Changed += () => changes++;
        Assert.Equal((ThemeChoice.System, ThemeChoice.Light, ThemeMode.Light), (theme.Choice, theme.Effective, application.ThemeMode));
        var panel = new Grid();
        panel.SetResourceReference(Panel.BackgroundProperty, "Brush.bg");
        var window = new Window { Content = panel };  // never shown; WPF tells a new resource only to what stands in a window
        Assert.Equal(Token("light", "bg"), Drawn(panel));

        for (var at = 1; at <= 10; at++)
        {
            var (choice, name, mode) = at % 2 == 1 ? (ThemeChoice.Dark, "dark", ThemeMode.Dark) : (ThemeChoice.Light, "light", ThemeMode.Light);
            Assert.NotNull(theme.Apply(choice));
            Assert.Equal((choice, choice, mode, at), (theme.Choice, theme.Effective, application.ThemeMode, changes));
            Assert.Equal((Token(name, "bg"), Token(name, "bg")), (Drawn(panel), Background(application)));
            Assert.Null(theme.Apply(choice));
            Assert.Equal(at, changes);
        }
        theme.Apply(ThemeChoice.System);  // another choice that comes to the same
        Assert.Equal((11, ThemeChoice.Light), (changes, theme.Effective));
        var all = application.Resources.MergedDictionaries;
        Assert.Equal((1, 1), (all.Count(one => one.Contains("Brush.bg")), all.Count(one => one.Contains("Size.badge"))));
        Assert.Equal((1, "kept"), (all.Count(one => one == foreign), application.FindResource("Foreign")));
        window.Close();
        Ended(application);
    });

    [Fact]
    public void System_follows_app_mode()
    {
        ThemeService? theme = null;
        Grid? panel = null;
        Window? window = null;
        var (changes, thread) = (0, 0);
        Sta.Run(() =>
        {
            theme = Begun().Theme!;
            theme.Changed += () => (changes, thread) = (changes + 1, Environment.CurrentManagedThreadId);
            panel = new Grid();
            panel.SetResourceReference(Panel.BackgroundProperty, "Brush.bg");
            window = new Window { Content = panel };  // never shown
        });
        var wpf = window!.Dispatcher;
        void Finds(ThemeChoice effective, int after) => wpf.Invoke(() =>
        {
            Assert.Equal((effective, after), (theme!.Effective, changes));
            Assert.Equal(Token(effective.ToString().ToLowerInvariant(), "bg"), Drawn(panel!));
            Assert.True(after == 0 || thread == Environment.CurrentManagedThreadId);
        }, DispatcherPriority.ContextIdle);  // after all that was asked for before
        Finds(ThemeChoice.Light, 0);
        _windows.Set(dark: true);  // on the thread of the test, which is not the one of WPF
        Finds(ThemeChoice.Dark, 1);
        _windows.Set(dark: true);
        Finds(ThemeChoice.Dark, 1);
        Sta.Run(() => theme!.Apply(ThemeChoice.Light));
        Finds(ThemeChoice.Light, 2);
        _windows.Set(dark: false);
        _windows.Set(dark: true);
        Finds(ThemeChoice.Light, 2);
        Sta.Run(() => theme!.Apply(ThemeChoice.Dark));
        Finds(ThemeChoice.Dark, 3);
        _windows.Set(dark: false);
        Finds(ThemeChoice.Dark, 3);
        Sta.Run(() => theme!.Apply(ThemeChoice.System));
        Finds(ThemeChoice.Light, 4);
        _windows.Set(dark: true);
        Finds(ThemeChoice.Dark, 5);
        Sta.Run(() =>
        {
            window.Close();
            Ended((App)Application.Current);
        });
        Assert.False(_windows.IsFollowed);
    }

    [Fact]
    public void A_change_of_Windows_is_drawn_within_a_second() => WithKey(name =>
    {
        using var key = Registry.CurrentUser.CreateSubKey(name);
        key.SetValue("AppsUseLightTheme", 1);
        using var windows = new WindowsAppMode(name);
        Window? window = null;
        Grid? panel = null;
        Sta.Run(() =>
        {
            var application = Bare();
            application.Begin(File_, windows, () => window = new Window { Content = panel = new Grid() }, []);  // never shown
            panel!.SetResourceReference(Panel.BackgroundProperty, "Brush.bg");
        });
        for (var at = 0; at < 6; at++)
        {
            var (value, wanted) = at % 2 == 0 ? (0, Token("dark", "bg")) : (1, Token("light", "bg"));
            var took = Stopwatch.StartNew();
            key.SetValue("AppsUseLightTheme", value);
            Draws(panel!, wanted, took, seconds: 1);
        }
        Sta.Run(() =>
        {
            window!.Close();
            Ended((App)Application.Current);
        });
    });

    /// <summary>Waits until the element is drawn in the colour, and judges the time at which that was seen.</summary>
    private static void Draws(FrameworkElement element, Color wanted, Stopwatch took, int seconds)
    {
        var (found, seen) = (default(Color), TimeSpan.Zero);
        while (found != wanted && seen < TimeSpan.FromSeconds(seconds + 4))
        {
            Sta.Run(() => (found, seen) = (Drawn(element), took.Elapsed));  // the time at which it was seen, also after a wait for this thread
            Thread.Sleep(1);
        }
        Assert.Equal(wanted, found);
        Assert.InRange(seen, TimeSpan.Zero, TimeSpan.FromSeconds(seconds));
        TestContext.Current.TestOutputHelper?.WriteLine($"{seen.TotalMilliseconds:F0} ms");
    }

    [Fact]
    public void A_key_that_comes_back_is_drawn_within_three_seconds() => WithKey(name =>
    {
        void Make()
        {
            using var key = Registry.CurrentUser.CreateSubKey(name);
            key.SetValue("AppsUseLightTheme", 0);
        }
        Make();
        using var windows = new WindowsAppMode(name);
        Window? window = null;
        Grid? panel = null;
        Sta.Run(() =>
        {
            Bare().Begin(File_, windows, () => window = new Window { Content = panel = new Grid() }, []);  // never shown
            panel!.SetResourceReference(Panel.BackgroundProperty, "Brush.bg");
        });
        for (var at = 0; at < 3; at++)
        {
            var took = Stopwatch.StartNew();
            Registry.CurrentUser.DeleteSubKeyTree(name);
            Draws(panel!, Token("light", "bg"), took, seconds: 1);
            Thread.Sleep(100);
            took.Restart();
            Make();
            Draws(panel!, Token("dark", "bg"), took, seconds: 3);
        }
        Sta.Run(() =>
        {
            window!.Close();
            Ended((App)Application.Current);
        });
    });

    /// <summary>What another console does while it works on the settings.</summary>
    private FileStream Held() => new(File_ + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);

    [Fact]
    public async Task An_unsaved_choice_is_told_until_it_is_kept()
    {
        File.WriteAllText(File_, """{"schema_version":1,"theme":"light"}""");
        App? application = null;
        Task<Saved>? saved = null;
        var changes = 0;
        void Finds(ThemeChoice choice, SettingsState? unsaved, int after) => Later(() => Assert.Equal((choice, unsaved, after), (application!.Theme!.Choice, application.Theme.Unsaved?.State, changes)));
        Sta.Run(() =>
        {
            application = Begun();
            application.Theme!.Changed += () => changes++;
        });
        using (Held())
        {
            await application!.Settings!.Change(old => old with { SelectedLane = "a/b" });
            Finds(ThemeChoice.Light, null, 0);  // the lane was not saved, the theme stands in the file
            Sta.Run(() => saved = application.Theme!.Apply(ThemeChoice.Dark));
            Finds(ThemeChoice.Dark, null, 1);
            await saved!;
            Finds(ThemeChoice.Dark, SettingsState.Busy, 2);
            Sta.Run(() => Assert.Equal((ThemeChoice.Dark, Token("dark", "bg")), (application.Theme!.Effective, Background(application))));
            Sta.Run(() => saved = application.Theme!.Apply(ThemeChoice.Light));
            Finds(ThemeChoice.Light, null, 3);
            await saved!;
            Finds(ThemeChoice.Light, null, 3);  // it was not saved, and the file holds it already
            Sta.Run(() => saved = application.Theme!.Apply(ThemeChoice.Dark));
            Finds(ThemeChoice.Dark, null, 4);  // the last answer was about another choice
            await saved!;
            Finds(ThemeChoice.Dark, SettingsState.Busy, 5);
            Task<Saved>? later = null;
            Sta.Run(() => saved = application.Theme!.Apply(ThemeChoice.Dark));
            Finds(ThemeChoice.Dark, null, 6);
            Thread.Sleep(200);  // the save of Dark waits for the file by now
            Sta.Run(() => later = application.Theme!.Apply(ThemeChoice.System));
            Assert.False((await saved!).Done);
            Assert.False(later!.IsCompleted);
            Finds(ThemeChoice.System, null, 7);  // the answer that came is about Dark
            await later;
            Finds(ThemeChoice.System, SettingsState.Busy, 8);
            Sta.Run(() => saved = application.Theme!.Apply(ThemeChoice.Dark));
            await saved!;
            Finds(ThemeChoice.Dark, SettingsState.Busy, 10);
        }
        Assert.True((await application.Settings.Change(old => old with { SelectedLane = "c/d" })).Done);
        Finds(ThemeChoice.Dark, null, 11);
        Assert.Equal((ThemeChoice.Dark, "c/d"), (Fresh().Theme, Fresh().SelectedLane));
        Sta.Run(() => Ended(application));
    }

    private ConsoleSettings Fresh() => new SettingsStore(File_).Load().Settings;

    [Fact]
    public async Task What_the_file_holds_is_not_guessed()
    {
        File.WriteAllText(File_, """{"schema_version":1,"theme":"light"}""");
        var (seen, unseen) = (false, false);
        var store = new SettingsStore(File_, FileSteps.Real with
        {
            Move = (from, to) =>
            {
                FileSteps.Real.Move(from, to);
                unseen = !seen;
            },
            Read = path => unseen && path == File_ ? throw new IOException("The process cannot access the file.") : FileSteps.Real.Read(path),
        });
        var live = new LiveSettings(store, store.Load());
        ThemeService? theme = null;
        Task<Saved>? saved = null;
        Sta.Run(() =>
        {
            theme = new ThemeService(Bare(), _windows, live);
            saved = theme.Apply(ThemeChoice.Dark);
        });
        Assert.Equal(SettingsState.Unproven, (await saved!).Note.State);  // Dark stands in the file, and was not read again
        using (Held())
        {
            Sta.Run(() => saved = theme!.Apply(ThemeChoice.Light));
            Assert.Equal(SettingsState.Busy, (await saved!).Note.State);
            Later(() => Assert.Equal(SettingsState.Busy, theme!.Unsaved?.State));
        }
        (seen, unseen) = (true, false);
        Sta.Run(() => saved = theme!.Apply(ThemeChoice.Light));
        Assert.True((await saved!).Done);
        Assert.Equal(ThemeChoice.Light, Fresh().Theme);
        Sta.Run(theme!.Dispose);
    }

    [Fact]
    public void Nothing_is_drawn_after_the_end()
    {
        App? application = null;
        var changes = 0;
        Sta.Run(() =>
        {
            application = Begun();
            application.Theme!.Changed += () => changes++;
            _windows.Set(dark: true);  // stands in the queue of this thread
            Ended(application);
        });
        Later(() => Assert.Equal((0, Token("light", "bg")), (changes, Background(application!))));
    }

    [Fact]
    public async Task An_unsaved_choice_can_be_chosen_again()
    {
        App? application = null;
        Task<Saved>? saved = null;
        var changes = 0;
        ResourceDictionary Theme() => application!.Resources.MergedDictionaries.Single(one => one.Contains("Brush.bg"));
        using (Held())
        {
            Sta.Run(() =>
            {
                application = Begun();
                saved = application.Theme!.Apply(ThemeChoice.Dark);
            });
            await saved!;
        }
        Later(() =>
        {
            Assert.Equal(SettingsState.Busy, application!.Theme!.Unsaved!.State);
            application.Theme.Changed += () => changes++;
            var before = Theme();
            saved = application.Theme.Apply(ThemeChoice.Dark);
            Assert.Same(before, Theme());
        });
        Assert.True((await saved!).Done);
        Later(() =>
        {
            Assert.Equal((null, 1), (application!.Theme!.Unsaved, changes));
            Assert.Null(application.Theme.Apply(ThemeChoice.Dark));
            Ended(application);
        });
        Assert.Equal(ThemeChoice.Dark, Fresh().Theme);
    }

    [Fact]
    public void A_lost_setting_stands_in_the_log()
    {
        File.WriteAllText(File_, "{");
        FileStream? held = null;
        Sta.Run(() =>
        {
            var application = (Quiet)Begun();
            held = Held();
            application.Theme!.Apply(ThemeChoice.Dark);
            application.Leave();
        });
        held!.Dispose();
        var lines = File.ReadAllLines(Path.Combine(_folder, "console.log"));
        Assert.Equal(3, lines.Length);
        Assert.Contains("settings at the start Damaged", lines[0]);
        Assert.Contains("settings at the save Busy", lines[1]);
        Assert.Contains("settings at the end Busy", lines[2]);
    }

    [Fact]
    public void The_end_waits_for_the_last_save()
    {
        foreach (var (choice, released) in new[] { (ThemeChoice.Dark, true), (ThemeChoice.Light, false) })
        {
            var held = Held();
            using var release = new Timer(_ => { if (released) { held.Dispose(); } }, null, Timeout.Infinite, Timeout.Infinite);
            Sta.Run(() =>
            {
                var application = (Quiet)Begun();
                var saved = application.Theme!.Apply(choice)!;
                release.Change(300, Timeout.Infinite);
                application.Leave();
                Assert.True(saved.IsCompleted, "the console ended with a save on its way");
                Assert.Equal(released ? null : SettingsState.Busy, application.Left?.State);
                Assert.False(_windows.IsFollowed);
            });
            held.Dispose();
            Assert.Equal(ThemeChoice.Dark, Fresh().Theme);
        }
    }

    [Theory]
    [InlineData(ThemeChoice.Light, false)]
    [InlineData(ThemeChoice.Dark, true)]
    [InlineData(ThemeChoice.System, true)]
    public void A_choice_outlives_what_Windows_told_before(ThemeChoice choice, bool dark)
    {
        App? application = null;
        Sta.Run(() =>
        {
            application = Begun();
            application.Theme!.Apply(choice == ThemeChoice.Dark ? ThemeChoice.Light : ThemeChoice.Dark);
            _windows.Set(choice != ThemeChoice.Dark);  // what it told stands in the queue of this thread behind the choice
            application.Theme.Apply(choice);
        });
        Later(() =>
        {
            Assert.Equal((choice, dark ? ThemeChoice.Dark : ThemeChoice.Light), (application!.Theme!.Choice, application.Theme.Effective));
            Assert.Equal(Token(dark ? "dark" : "light", "bg"), Background(application));
            Ended(application);
        });
    }

    [Fact]
    public void Choice_is_kept()
    {
        Sta.Run(() =>
        {
            var first = Begun();
            Assert.Equal(ThemeChoice.System, first.Theme!.Choice);
            _windows.Set(dark: true);
        });
        Later(() =>
        {
            Assert.Equal(ThemeChoice.Dark, ((App)Application.Current).Theme!.Effective);
            Ended((App)Application.Current);
        });
        Assert.False(File.Exists(File_), "a change of Windows is no choice of the owner");

        foreach (var (choice, dark) in new[] { (ThemeChoice.Light, true), (ThemeChoice.Dark, false), (ThemeChoice.System, false), (ThemeChoice.System, true) })
        {
            _windows.Set(!dark);
            Sta.Run(() =>
            {
                var run = Begun();
                run.Theme!.Apply(choice);
                Ended(run);
            });
            _windows.Set(dark);
            Sta.Run(() =>
            {
                var next = Begun();
                var drawn = choice == ThemeChoice.Dark || (choice == ThemeChoice.System && dark) ? ThemeChoice.Dark : ThemeChoice.Light;
                Assert.Equal((choice, drawn, SettingsState.Fine), (next.Theme!.Choice, next.Theme.Effective, next.Note!.State));
                Assert.Equal(Token(drawn.ToString().ToLowerInvariant(), "bg"), Background(next));
                Ended(next);
            });
        }
        File.WriteAllText(File_, "{");
        Sta.Run(() =>
        {
            var damaged = Begun();
            Assert.Equal((ThemeChoice.System, SettingsState.Damaged), (damaged.Theme!.Choice, damaged.Note!.State));
            Ended(damaged);
        });
    }

    [Fact]
    public void The_window_comes_after_the_theme()
    {
        File.WriteAllText(File_, """{"schema_version":1,"theme":"dark"}""");
        Sta.Run(() => Bare());
        Later(() =>  // the start that WPF asked for is over by now, so an address that App.xaml sets opens nothing here
        {
            typeof(App).GetMethod("InitializeComponent")?.Invoke(Application.Current, null);  // as Main does, when App.xaml has anything to load
            Assert.Null(Application.Current.StartupUri);  // WPF would make that window without a word to the theme
            var application = Bare();
            Color? found = null;
            var window = application.Begin(File_, _windows, () =>
            {
                found = Background(application);
                return new Window();
            }, []);
            Assert.Equal((Token("dark", "bg"), window), (found, application.MainWindow));
            window.Close();
            Ended(application);
        });
    }

    [Fact]
    public async Task A_theme_that_could_not_be_read_at_the_start_is_drawn_later()
    {
        File.WriteAllText(File_, """{"schema_version":1,"theme":"dark"}""");
        App? application = null;
        using (new FileStream(File_ + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
        {
            Sta.Run(() => application = Begun());
            Assert.False((await application!.Settings!.Change(old => old with { WatchNewFolders = false })).Done);
            Later(() => Assert.Null(application.Theme!.Unsaved));  // the owner chose none
        }
        Later(() =>
        {
            Assert.Equal((ThemeChoice.Light, SettingsState.Busy), (application!.Theme!.Effective, application.Note!.State));
            application.Settings!.Change(old => old with { SelectedLane = "a/b" });
            Assert.Null(application.Settings.Settle());
        });
        Later(() =>
        {
            Assert.Equal((ThemeChoice.Dark, ThemeChoice.Dark), (application!.Theme!.Choice, application.Theme.Effective));
            Ended(application);
        });
    }

    /// <summary>A key for one test, never the one of the owner's own theme.</summary>
    private static void WithKey(Action<string> body)
    {
        var name = $@"Software\Heliograph Console Test {Guid.NewGuid():N}";
        try { body(name); }
        finally { Registry.CurrentUser.DeleteSubKeyTree(name, throwOnMissingSubKey: false); }
    }

    private static void Sees(BlockingCollection<bool> seen, bool dark, int seconds)
    {
        Assert.True(seen.TryTake(out var found, TimeSpan.FromSeconds(seconds)), $"no event within {seconds} s");
        Assert.Equal(dark, found);
    }

    [Fact]
    public void The_registry_is_read() => WithKey(name =>
    {
        bool Dark()
        {
            using var mode = new WindowsAppMode(name);
            return mode.IsDark;
        }
        Assert.False(Dark());
        using var key = Registry.CurrentUser.CreateSubKey(name);
        Assert.False(Dark());
        foreach (var (value, dark) in new (object, bool)[] { (0, true), (1, false), (2, false), ("0", false), (0, true) })
        {
            key.SetValue("AppsUseLightTheme", value);
            Assert.Equal(dark, Dark());
        }
    });

    [Fact]
    public void The_registry_is_followed() => WithKey(name =>
    {
        using var key = Registry.CurrentUser.CreateSubKey(name);
        using var seen = new BlockingCollection<bool>();
        var mode = new WindowsAppMode(name);
        mode.Changed += () => seen.Add(mode.IsDark);
        for (var at = 0; at < 3; at++)
        {
            key.SetValue("AppsUseLightTheme", 0);
            Sees(seen, dark: true, seconds: 1);
            if (at == 0) { key.SetValue("AppsUseLightTheme", 1); }
            else if (at == 1) { key.SetValue("AppsUseLightTheme", "0"); }
            else { key.DeleteValue("AppsUseLightTheme"); }
            Sees(seen, dark: false, seconds: 1);
        }
        key.SetValue("AppsUseLightTheme", 1);
        key.SetValue("Another", 1);
        Assert.False(seen.TryTake(out _, 300, TestContext.Current.CancellationToken));
        mode.Dispose();
        mode.Dispose();
        key.SetValue("AppsUseLightTheme", 0);
        Assert.False(seen.TryTake(out _, 300, TestContext.Current.CancellationToken));
    });

    [Fact]
    public void Nothing_is_told_after_the_end() => WithKey(name =>
    {
        using var key = Registry.CurrentUser.CreateSubKey(name);
        var mode = new WindowsAppMode(name);
        using ManualResetEventSlim telling = new(), told = new();
        mode.Changed += () =>
        {
            telling.Set();
            told.Wait(TimeSpan.FromSeconds(10));
        };
        key.SetValue("AppsUseLightTheme", 0);
        Assert.True(telling.Wait(TimeSpan.FromSeconds(5), TestContext.Current.CancellationToken));
        var end = Task.Run(mode.Dispose, TestContext.Current.CancellationToken);
        Assert.False(end.Wait(300, TestContext.Current.CancellationToken), "the end did not wait for what was being told");
        told.Set();
        Assert.True(end.Wait(TimeSpan.FromSeconds(5), TestContext.Current.CancellationToken));
    });

    [Fact]
    public void The_registry_is_found_again() => WithKey(name =>
    {
        using var seen = new BlockingCollection<bool>();
        void Make(object value)
        {
            using var key = Registry.CurrentUser.CreateSubKey(name);
            key.SetValue("AppsUseLightTheme", value);
        }
        using (var mode = new WindowsAppMode(name))
        {
            mode.Changed += () => seen.Add(mode.IsDark);
            for (var at = 0; at < 2; at++)
            {
                Make(0);
                Sees(seen, dark: true, seconds: 5);
                Registry.CurrentUser.DeleteSubKeyTree(name);
                Sees(seen, dark: false, seconds: 5);
            }
        }
        Make(0);
        var refused = new RegistryAccessRule(WindowsIdentity.GetCurrent().User!, RegistryRights.QueryValues | RegistryRights.Notify, AccessControlType.Deny);
        void Rule(Action<RegistrySecurity> change)
        {
            using var key = Registry.CurrentUser.OpenSubKey(name, RegistryKeyPermissionCheck.ReadWriteSubTree, RegistryRights.ReadPermissions | RegistryRights.ChangePermissions)!;
            var rules = key.GetAccessControl(AccessControlSections.Access);
            change(rules);
            key.SetAccessControl(rules);
        }
        Rule(rules => rules.AddAccessRule(refused));
        try
        {
            using var mode = new WindowsAppMode(name);
            mode.Changed += () => seen.Add(mode.IsDark);
            Assert.False(mode.IsDark);
            Assert.False(seen.TryTake(out _, 300, TestContext.Current.CancellationToken));
            Rule(rules => rules.RemoveAccessRuleSpecific(refused));
            Sees(seen, dark: true, seconds: 5);
            Make(1);
            Sees(seen, dark: false, seconds: 1);
        }
        finally { Rule(rules => rules.RemoveAccessRuleSpecific(refused)); }
    });
}
