using System.IO;
using System.Windows;
using Heliograph.Console.Core.Store;
using Heliograph.Console.Shell;
using Xunit;

namespace Heliograph.Console.Parity;

[Collection(TheApplication.Name)]
public sealed class FixtureTests
{
    [Theory]
    [InlineData(true, "--demo")]
    [InlineData(true, "--demo", "--demo")]
    [InlineData(true, "other", "--demo")]
    [InlineData(false)]
    [InlineData(false, "--dem")]
    [InlineData(false, "demo", "--Demo")]
    public void Demo_is_labelled(bool demo, params string[] arguments) => Sta.Run(() =>
    {
        var folder = Directory.CreateTempSubdirectory("helio console demo ").FullName;
        try
        {
            Assert.False(File.Exists(Path.Combine(AppContext.BaseDirectory, "helio.exe")));
            var application = (ThemeTests.Quiet)ThemeTests.Bare();
            var shown = new List<Window>();
            (application.Place, application.Show) = (Path.Combine(folder, "console.json"), shown.Add);
            application.Start(arguments);
            var window = Assert.Single(shown);
            Assert.Same(application.MainWindow, window);
            Assert.Equal(demo ? "Heliograph (Sample data)" : "Heliograph", window.Title);
            Assert.Equal(demo, application.Runner is null);
            if (demo)
            {
                Assert.Equal(10, Assert.IsType<FixtureSource>(application.Source).Snapshot(TestContext.Current.CancellationToken).Result.Value!.Messages.Count);
                Assert.Equal(new DateTime(2026, 11, 30, 13, 4, 0), application.Clock.GetLocalNow().DateTime);
            }
            else
            {
                Assert.IsType<HelioSource>(application.Source);
                Assert.Same(TimeProvider.System, application.Clock);
            }
            window.Close();
            application.Leave();
            Assert.Null(application.Left);
        }
        finally
        {
            ThemeTests.Bare();
            Directory.Delete(folder, recursive: true);
        }
    });
}
