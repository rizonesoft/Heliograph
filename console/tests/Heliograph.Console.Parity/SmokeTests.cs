using System.IO;
using System.Text.Json;
using System.Windows.Controls;
using Xunit;

namespace Heliograph.Console.Parity;

public sealed class SmokeTests
{
    [Fact]
    public void Runs_on_sta() => Sta.Run(() =>
    {
        Assert.Equal(ApartmentState.STA, Thread.CurrentThread.GetApartmentState());
        Assert.Equal("made", new Button { Content = "made" }.Content);
    });

    [Fact]
    public void Finds_the_design()
    {
        var design = Environment.GetEnvironmentVariable("HELIO_CONSOLE_DESIGN");
        Assert.NotNull(design);
        using var states = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(design, "console", "states.json")));
        Assert.NotEqual(JsonValueKind.Null, states.RootElement.ValueKind);
    }
}
