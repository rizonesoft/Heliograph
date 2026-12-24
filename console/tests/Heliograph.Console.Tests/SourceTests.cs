using System.Collections.Concurrent;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.Versioning;
using System.Text.Json;
using Heliograph.Console.Core.Helio;
using Heliograph.Console.Core.Store;
using Xunit;

namespace Heliograph.Console.Tests;

[SupportedOSPlatform("windows")]
public sealed class SourceTests : IDisposable
{
    private const string Version = """{"version":"0.0.0","wiring":2}""", NoLanes = """{"lanes":[]}""", NoLog = """{"messages":[]}""";

    private const int Gone = -1;  // an install took the program away since the call before

    private readonly string _folder = Directory.CreateTempSubdirectory("helio console source ").FullName;
    private readonly ConcurrentQueue<string> _asked = [];

    public void Dispose() => Directory.Delete(_folder, recursive: true);

    private static CancellationToken Stop => TestContext.Current.CancellationToken;

    private HelioLog Log => new(Path.Combine(_folder, "console.log"));

    /// <summary>A source over the fake helio, which answers each command with an exit and a reply.</summary>
    private HelioSource Scripted(params (string Command, int Exit, string Reply)[] script) => new(new HelioRunner(HelioRunnerTests.Fake, Log)
    {
        Start = start =>
        {
            var command = start.ArgumentList[0];
            _asked.Enqueue(string.Join(' ', start.ArgumentList));
            var (_, exit, reply) = script.Single(one => one.Command == command);
            if (exit == Gone) { throw new Win32Exception(2); }
            start.ArgumentList.Clear();
            foreach (var word in new[] { "reply", $"{exit}", reply, "" }) { start.ArgumentList.Add(word); }
            return Process.Start(start);
        },
    });

    private static (int Exit, string Reply) Ending(string name)
    {
        var one = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "Captured", "refusals.json"))).RootElement.GetProperty(name);
        return (one.GetProperty("exit").GetInt32(), one.GetProperty("reply").GetString()!);
    }

    [Fact]
    public async Task Live_source_reads_all()
    {
        var runner = new HelioRunner(RealHelio.Beside(Path.Combine(_folder, "store") + "\n", _folder), Log, TimeSpan.FromSeconds(30));
        Assert.Equal(HelioState.Ok, (await runner.Run(new("init"), Stop)).State);
        var source = new HelioSource(runner);
        var empty = await source.Snapshot(Stop);
        Assert.Equal((HelioState.Ok, null), (empty.State, empty.Reason));
        Assert.Equal((0, 0), (empty.Value!.Lanes.Count, empty.Value.Messages.Count));

        Assert.Equal(HelioState.Ok, (await runner.Run(new("ask", "demo/web") { Text = "One", Body = "A body.\n", Lane = "demo/api" }, Stop)).State);
        var whole = (await source.Snapshot(Stop)).Value!;
        var message = Assert.Single(whole.Messages);
        Assert.Equal(("0.0.0", "One", JobState.Open), (whole.Helio.Version, message.Subject, message.Job!.State));
        Assert.Equal(1, whole.Lanes.Single(one => one.Lane == "demo/web").Open);
        Assert.Equal(whole.Lanes.Select(one => one.Lane), (await source.Lanes(Stop)).Value!.Select(one => one.Lane));

        var changes = (await source.Changes(0, Stop)).Value!;
        var post = Assert.Single(changes.Changes, one => one.Identity == $"post:{message.Id}");
        Assert.Equal((changes.Changes.Max(one => one.Time) - 120_000_000), changes.Next);
        var after = await source.Changes(changes.Changes.Max(one => one.Time), Stop);
        Assert.Equal((HelioState.Ok, 0), (after.State, after.Value!.Changes.Count));
        Assert.True(post.Time > changes.Next);
    }

    [Fact]
    public async Task Failures_keep_their_state()
    {
        var (held, damaged, refused) = (Ending("held"), Ending("damaged"), Ending("refused"));
        foreach (var command in new[] { "lanes", "log" })
        {
            foreach (var (exit, reply, state, reason) in new[]
            {
                (held.Exit, held.Reply, HelioState.Held, $"helio {command}: a store folder is held by another program; try again"),
                (damaged.Exit, damaged.Reply, HelioState.Failed, $"helio {command}: the message has no body"),
                (refused.Exit, refused.Reply, HelioState.Refused, $"helio {command}: say who you are: --as project/lane or HELIO_AS"),
                (3, command == "lanes" ? NoLanes : NoLog, HelioState.Failed, $"helio {command}: helio failed beside its reply, exit 3"),
                (Gone, "", HelioState.Missing, $"helio {command}: "),
                (0, "{}", HelioState.Failed, $"the reply of helio {command} cannot be read: "),
            })
            {
                var source = Scripted(("version", 0, Version), command == "lanes" ? ("lanes", exit, reply) : ("lanes", 1, NoLanes), command == "log" ? ("log", exit, reply) : ("log", 1, NoLog));
                var reading = await source.Snapshot(Stop);
                Assert.Equal((null, state), (reading.Value, reading.State));
                Assert.StartsWith(reason, reading.Reason, StringComparison.Ordinal);
            }
        }
        var both = await Scripted(("version", 0, Version), ("lanes", damaged.Exit, damaged.Reply), ("log", held.Exit, held.Reply)).Snapshot(Stop);
        Assert.Equal((HelioState.Held, "helio log: a store folder is held by another program; try again"), (both.State, both.Reason));
        both = await Scripted(("version", 0, Version), ("lanes", held.Exit, held.Reply), ("log", damaged.Exit, damaged.Reply)).Snapshot(Stop);
        Assert.Equal((HelioState.Held, "helio lanes: a store folder is held by another program; try again"), (both.State, both.Reason));
        both = await Scripted(("version", 0, Version), ("lanes", damaged.Exit, damaged.Reply), ("log", refused.Exit, refused.Reply)).Snapshot(Stop);
        Assert.Equal((HelioState.Failed, "helio lanes: the message has no body"), (both.State, both.Reason));

        _asked.Clear();
        var whole = await Scripted(("version", 0, Version), ("lanes", 1, NoLanes), ("log", 1, NoLog)).Snapshot(Stop);
        Assert.Equal((true, HelioState.Ok, null), (whole.Read, whole.State, whole.Reason));
        Assert.Equal(["lanes --json", "log --all --json", "version --json"], _asked.Order(StringComparer.Ordinal));

        _asked.Clear();
        var newer = await Scripted(("version", 0, """{"version":"9.0.0","wiring":9}""")).Snapshot(Stop);
        Assert.Equal((null, HelioState.Failed, "helio 9.0.0 is newer than this console"), (newer.Value, newer.State, newer.Reason));
        Assert.Equal(["version --json"], _asked);

        var missing = await new HelioSource(new HelioRunner(new(Path.Combine(_folder, "none", "helio.exe")), Log)).Snapshot(Stop);
        Assert.Equal((null, HelioState.Missing), (missing.Value, missing.State));
        Assert.StartsWith("helio version: ", missing.Reason, StringComparison.Ordinal);

        var feed = await Scripted(("feed", held.Exit, held.Reply)).Changes(18446744073709551615, Stop);
        Assert.Equal((null, HelioState.Held), (feed.Value, feed.State));
        Assert.Contains("feed --since 18446744073709551615 --json", _asked);
    }
}
