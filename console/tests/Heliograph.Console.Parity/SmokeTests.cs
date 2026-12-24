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
    public async Task Wpf_has_one_thread()
    {
        var (threads, inside, most) = (new HashSet<int>(), 0, 0);
        await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => Task.Run(() => Sta.Run(() =>
        {
            most = Math.Max(most, Interlocked.Increment(ref inside));
            threads.Add(Environment.CurrentManagedThreadId);
            Thread.Sleep(20);
            Interlocked.Decrement(ref inside);
        }))));
        Assert.Equal((1, 1), (threads.Count, most));
        Assert.Equal("handed on", Assert.Throws<InvalidOperationException>(() => Sta.Run(() => throw new InvalidOperationException("handed on"))).Message);
    }

    [Fact]
    public void Finds_the_design()
    {
        var design = Environment.GetEnvironmentVariable("HELIO_CONSOLE_DESIGN");
        Assert.NotNull(design);
        using var states = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(design, "console", "states.json")));
        Assert.NotEqual(JsonValueKind.Null, states.RootElement.ValueKind);
    }
}
