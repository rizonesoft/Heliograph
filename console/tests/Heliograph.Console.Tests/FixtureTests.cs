using System.Text.Json;
using System.Text.RegularExpressions;
using Heliograph.Console.Core.Store;
using Xunit;

namespace Heliograph.Console.Tests;

public sealed class FixtureTests
{
    private static readonly FixtureSource Fixture = new();

    private static readonly StoreSnapshot Snapshot = Fixture.Snapshot().Result.Value!;

    private static JsonElement Design(string file) =>
        JsonDocument.Parse(File.ReadAllText(Path.Combine(Environment.GetEnvironmentVariable("HELIO_CONSOLE_DESIGN")!, "console", file))).RootElement;

    private static LaneInfo Lane(string name) => Snapshot.Lanes.Single(one => one.Lane.EndsWith("/" + name, StringComparison.Ordinal));

    private static MessageInfo Message(string end) => Snapshot.Messages.Single(one => one.Id.EndsWith("-" + end, StringComparison.Ordinal));

    private static string Told(IEnumerable<ReaderTarget> targets) => string.Join(' ', targets.Select(one => one.Lane.Split('/')[1]));

    private static string Second(DateTimeOffset time) => time.ToString("HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture);

    private static async Task<FeedInfo> Changes(ulong since) => (await Fixture.Changes(since, TestContext.Current.CancellationToken)).Value!;

    [Fact]
    public void Clock_stands_at_the_design()
    {
        Assert.Equal(new DateTimeOffset(2026, 11, 30, 13, 4, 0, TimeSpan.FromHours(2)), Fixture.Clock.GetLocalNow());
        Assert.Equal((TimeSpan.FromHours(2), "SAST"), (Fixture.Clock.GetLocalNow().Offset, Fixture.Clock.LocalTimeZone.StandardName));
        Assert.Equal(Fixture.Clock.GetUtcNow(), Fixture.Clock.GetUtcNow());
        Assert.Equal(new DateTimeOffset(2026, 11, 30, 13, 3, 0, TimeSpan.FromHours(2)), Fixture.Checked);
        Assert.Equal("~/impossible/Heliograph-signals", Fixture.Store);
        Assert.Equal(new HelioVersion { Version = "0.0.0", Wiring = 3 }, Snapshot.Helio);
    }

    [Fact]
    public async Task A_caller_who_stops_gets_nothing()
    {
        var over = new CancellationToken(canceled: true);
        foreach (var read in new Func<Task>[] { () => Fixture.Snapshot(over), () => Fixture.Lanes(over), () => Fixture.Changes(0, over) }) { await Assert.ThrowsAnyAsync<OperationCanceledException>(read); }
    }

    [Fact]
    public void Counts_match_design()
    {
        Assert.Equal(
            [("impossible/owner", 3, 0, 0, 1), ("impossible/plans", 1, 0, 0, 0), ("impossible/main", 2, 1, 1, 0), ("impossible/brand", 1, 0, 0, 1), ("impossible/apps", 2, 0, 0, 0), ("os/neon-a", 0, 0, 0, 0)],
            Snapshot.Lanes.Select(one => (one.Lane, one.Unread, one.Now, one.Open, one.Silent)));
        Assert.Equal(["claude linux", "codex linux"], Lane("apps").Sessions.Select(one => $"{one.Session} {string.Join(' ', one.Hosts)}"));
        Assert.Equal(["antigravity windows"], Lane("plans").Sessions.Select(one => $"{one.Agent} {string.Join(' ', one.Hosts)}"));

        // The badges as the design draws them: the last number in the text of a lane, none for 0.
        var drawn = Design(Path.Combine("reference", "messages-light.json")).GetProperty("elements").EnumerateObject()
            .Where(one => one.Name.StartsWith("nav.lane.", StringComparison.Ordinal))
            .ToDictionary(one => one.Name["nav.lane.".Length..], one => one.Value.GetProperty("text").GetString()!);
        Assert.All(Snapshot.Lanes, one =>
        {
            var text = drawn.Single(lane => one.Lane.Split('/')[1].Split('-')[0] == lane.Key).Value;
            var number = Regex.Match(text, @"(\d+)$");
            Assert.Equal(one.Unread, number.Success ? int.Parse(number.Value, System.Globalization.CultureInfo.InvariantCulture) : 0);
        });
    }

    [Fact]
    public void Reader_marks_match_design()
    {
        Assert.Equal(("", "owner plans brand apps", "impossible/all"), (Told(Message("0b5e93").SeenBy), Told(Message("0b5e93").UnreadTargets), Message("0b5e93").To));
        Assert.Equal(("apps", "", "impossible/apps"), (Told(Message("7c09d1").SeenBy), Told(Message("7c09d1").UnreadTargets), Message("7c09d1").To));
        Assert.Equal(("plans", "main", "impossible/plans"), (Told(Message("f02c11").SeenBy), Told(Message("f02c11").UnreadTargets), Message("f02c11").To));
        Assert.Equal(("main", "", "impossible/main"), (Told(Message("17be6d").SeenBy), Told(Message("17be6d").UnreadTargets), Message("17be6d").To));
    }

    [Fact]
    public void Chains_match_design()
    {
        static string Chain(string end) => string.Join("; ", Message(end).Job!.Steps.Select(one => $"{one.N} {one.What} {one.Lane} {one.Session} {Second(one.Time)} {one.Commit}".TrimEnd()));

        Assert.Equal("0 Sent impossible/owner claude 12:43:40; 1 Taken os/neon-a codex 12:44:02; 2 Landed os/neon-a codex 12:47:55 4be19a2; 3 Done os/neon-a codex 12:48:31", Chain("5d3b18"));
        Assert.Equal("0 Sent impossible/brand claude 10:39:12; 1 Taken impossible/apps codex 10:41:30", Chain("c8f0a2"));
        Assert.Equal("0 Sent impossible/main codex 12:26:02; 1 Refused impossible/plans antigravity 12:27:18", Chain("f02c11"));
        var (done, silent, refused, open) = (Message("5d3b18").Job!, Message("c8f0a2"), Message("f02c11").Job!, Message("a41f2e").Job!);
        Assert.Equal((JobState.Done, "os/neon-a", "os/neon-a", "codex"), (done.State, done.Taker, done.ClosedBy, done.Session));
        Assert.Equal(["4be19a2"], done.Landed);
        Assert.Equal((JobState.Taken, true, "impossible/apps", "codex", null), (silent.Job!.State, silent.Silent, silent.Job.Taker, silent.Job.Session, silent.Job.ClosedBy));
        Assert.Equal((JobState.Refused, null, "impossible/plans"), (refused.State, refused.Taker, refused.ClosedBy));
        Assert.Equal((JobState.Open, null, null), (open.State, open.Taker, open.ClosedBy));
        Assert.Equal(["10:39:12", "12:33:09", "13:02:41"], new[] { "c8f0a2", "17be6d", "3be7a0" }.Select(end => Second(Message(end).Time)));
        Assert.Equal(5, Snapshot.Messages.Count(one => one.Job is null));
    }

    [Fact]
    public async Task Every_log_line_has_its_record()
    {
        var changes = (await Changes(0)).Changes;
        // What each record says, in the words of the design's log.
        var said = Snapshot.Messages.Select(one => (Second(one.Time), "send", one.Id[^6..], one.From))
            .Concat(Snapshot.Messages.Where(one => one.Job is not null).SelectMany(one => one.Job!.Steps.Skip(1).Select(step =>
                (Second(step.Time), step.What switch { StepKind.Taken => "take", StepKind.Refused => "refuse", _ => step.What.ToString().ToLowerInvariant() }, one.Id[^6..], step.Lane))))
            .Concat(changes.Select(one => one.Detail switch
            {
                Working work => (Second(work.Time), "working", work.Paths, work.Lane),
                Overlap both => (Second(both.Time), "overlap", both.Paths, string.Join(" and ", both.Lanes)),
                FellSilent silent => (Second(silent.Time), "silent", $"({silent.Session} ", silent.Lane),
                _ => throw new InvalidOperationException(one.Identity),
            }))
            .Concat(Fixture.Held.Select(one => (Second(one.Time), "held", one.Reason, "Windows")))
            .ToHashSet();
        var lines = Design("fixture.json").GetProperty("log").EnumerateArray().ToList();
        Assert.Equal(18, lines.Count);
        Assert.All(lines, line =>
        {
            var text = line.GetProperty("text").GetString()!;
            var (time, _, what, who) = Assert.Single(said, one => one.Item1 == line.GetProperty("time").GetString() && one.Item2 == line.GetProperty("ev").GetString());
            Assert.NotNull(time);
            Assert.Contains(what, text, StringComparison.Ordinal);
            Assert.Contains(who, text, StringComparison.Ordinal);
        });
        Assert.Equal("send 10:39:12, take 10:41:30", string.Join(", ", said.Where(one => lines.All(line => line.GetProperty("time").GetString() != one.Item1)).Select(one => $"{one.Item2} {one.Item1}")));
        var silence = Assert.IsType<FellSilent>(changes[0].Detail);
        Assert.Equal((Message("c8f0a2").Id, "impossible/apps", "codex", false, "12:52:00"), (silence.Id, silence.Lane, silence.Session, silence.Target, Second(silence.Time)));
    }

    [Fact]
    public async Task Changes_are_newer_than_the_cursor()
    {
        var all = await Changes(0);
        Assert.Equal(["silent", "overlap", "working"], all.Changes.Select(one => one.Identity.Split(':')[0]));
        ulong[] times = [.. all.Changes.Select(one => one.Time)];
        Assert.Equal(1796035920000000ul, times[0]);  // 12:52 in SAST
        Assert.Equal(times[2] - 120_000_000, all.Next);
        Assert.Equal(times[1..], (await Changes(times[0])).Changes.Select(one => one.Time));
        var last = await Changes(times[2] - 1);
        Assert.Equal((all.Changes[2], times[2] - 120_000_000), (Assert.Single(last.Changes), last.Next));  // before the cursor that was asked for
        var none = await Changes(times[2]);
        Assert.Equal((0, times[2]), (none.Changes.Count, none.Next));
    }
}
