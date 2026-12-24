using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Heliograph.Console.Core.Helio;

namespace Heliograph.Console.Core.Store;

/// <summary>A read that a held store folder stopped, as the console saw it.</summary>
public sealed record HeldEvent(DateTimeOffset Time, string Reason);

/// <summary>The sample data of the design (design/console/fixture.json), as helio would give it. For the parity tests and the demo alone.</summary>
public sealed partial class FixtureSource : IStoreSource
{
    private const ulong Overlap = 120_000_000;  // the microseconds that helio's feed gives again (engine/feed.c)

    private readonly Fixture _fixture;
    private readonly Dictionary<string, string> _names;
    private readonly DateTimeOffset _now;
    private readonly StoreSnapshot _snapshot;
    private readonly IReadOnlyList<Change> _changes;

    public FixtureSource()
    {
        using var stream = typeof(FixtureSource).Assembly.GetManifestResourceStream("fixture.json")!;
        _fixture = JsonSerializer.Deserialize(stream, FixtureJson.Default.Fixture)!;
        _names = _fixture.Lanes.ToDictionary(one => one.Id, one => $"{one.Project}/{one.Name}");
        _now = At(_fixture.Clock.Local);
        Clock = new FixedClock(_now, _fixture.Clock.Zone);
        Checked = At(_fixture.Store.Checked);
        Held = [.. Lines("held").Select(line => new HeldEvent(At(line.Time), line.Text))];
        _changes = [.. Lines("working").Select(Paths).Concat(Lines("overlap").Select(Both)).Concat(Lines("silent").Select(Silence)).OrderBy(one => one.Time)];
        _snapshot = new(new() { Version = _fixture.Store.HelioVersion, Wiring = _fixture.Store.WiringCurrent }, [.. _fixture.Lanes.Select(Lane)], [.. _fixture.Messages.Select(Message)]);
    }

    public TimeProvider Clock { get; }

    public string Store => _fixture.Store.Path;

    /// <summary>When the store was last read.</summary>
    public DateTimeOffset Checked { get; }

    public IReadOnlyList<HeldEvent> Held { get; }

    public Task<Reading<StoreSnapshot>> Snapshot(CancellationToken stop = default) => Good(_snapshot, stop);

    public Task<Reading<IReadOnlyList<LaneInfo>>> Lanes(CancellationToken stop = default) => Good(_snapshot.Lanes, stop);

    public Task<Reading<FeedInfo>> Changes(ulong since, CancellationToken stop = default)
    {
        var newer = _changes.Where(one => one.Time > since).ToList();
        return Good(new FeedInfo(newer, newer.Count == 0 ? since : newer[^1].Time - Overlap), stop);
    }

    private static Task<Reading<T>> Good<T>(T value, CancellationToken stop) where T : class =>
        stop.IsCancellationRequested ? Task.FromCanceled<Reading<T>>(stop) : Task.FromResult(new Reading<T>(value, null, HelioState.Ok));

    private DateTimeOffset At(string time) => new(
        DateOnly.ParseExact(_fixture.Clock.Date, "yyyy-MM-dd", CultureInfo.InvariantCulture).ToDateTime(TimeOnly.Parse(time, CultureInfo.InvariantCulture)),
        TimeSpan.FromMinutes(_fixture.Clock.UtcOffsetMinutes));

    private static ulong Micros(DateTimeOffset time) => (ulong)(time - DateTimeOffset.UnixEpoch).Ticks / TimeSpan.TicksPerMicrosecond;

    private IEnumerable<FixtureLine> Lines(string kind) => _fixture.Log.Where(one => one.Ev == kind);

    private LaneInfo Lane(FixtureLane lane)
    {
        var unread = _fixture.Messages.Where(one => one.UnreadBy.Contains(lane.Id)).ToList();
        return new()
        {
            Lane = _names[lane.Id],
            Sessions = [.. lane.Sessions.Select(one => one.Split(" · ")).Select(one => new SessionInfo
            {
                Session = one[0],
                Agent = one[0],
                Hosts = [one[1] == "WSL" ? "linux" : "windows"],
                Repository = "",
                Live = true,
                Last = _now,
            })],
            Unread = unread.Count,
            Now = unread.Count(one => one.Urgency == Urgency.Now),
            Open = _fixture.Messages.Count(one => one.State == "open" && one.To.Contains(lane.Id)),
            Silent = _fixture.Messages.Count(one => one.AlertFor.Contains(lane.Id)),
            Overdue = 0,
        };
    }

    private MessageInfo Message(FixtureMessage one)
    {
        var steps = one.Chain.Where(step => !step.Label.StartsWith("SILENT", StringComparison.Ordinal)).Select(Step).ToList();
        var sent = steps.Count > 0 ? steps[0].Time : At(Lines("send").Single(line => line.Text.EndsWith("  " + Short(one.Id), StringComparison.Ordinal)).Time);
        return new()
        {
            Id = one.Id,
            Time = sent,
            From = _names[one.From],
            To = one.ToLabel.StartsWith("path:", StringComparison.Ordinal) ? _names[one.To[0]] : one.ToLabel,  // helio keeps the lane that the path led to
            ForSession = "",
            Repository = "",
            Kind = one.Kind,
            About = one.About ?? "",
            Urgency = one.Urgency,
            Re = "",
            Due = null,
            Subject = one.Subject,
            Body = one.Body,
            BodyCut = false,
            Archived = false,
            Seen = null,
            Overdue = false,
            Silent = one.State == "silent",
            Stale = false,
            SilentTarget = null,
            SeenBy = Readers(one.To.Except(one.UnreadBy)),
            UnreadTargets = Readers(one.UnreadBy),
            Job = one.State is null ? null : Job(one.State, steps),
        };
    }

    private static JobInfo Job(string state, List<JobStep> steps)
    {
        var (taken, last) = (steps.Find(step => step.What == StepKind.Taken), steps[^1]);
        return new()
        {
            State = state switch { "open" => JobState.Open, "done" => JobState.Done, "refused" => JobState.Refused, _ => JobState.Taken },
            Taker = taken?.Lane,
            ClosedBy = last.What is StepKind.Done or StepKind.Refused ? last.Lane : null,
            Withdrawn = false,
            Session = taken?.Session,
            Landed = [.. steps.Select(step => step.Commit).Where(commit => commit.Length > 0)],
            Steps = steps,
            Damaged = false,
        };
    }

    /// <summary>A line such as <c>Landed 4be19a2</c>, <c>os/neon-a · codex · WSL</c>, <c>12:47:55</c>.</summary>
    private JobStep Step(FixtureStep step, int at)
    {
        var (label, who) = (step.Label.Split([' ', ':'], 2), step.Who.Split(" · "));
        var what = Enum.Parse<StepKind>(label[0]);
        return new() { N = at, What = what, Lane = who[0], Session = who[1], Time = At(step.Time), Commit = what == StepKind.Landed ? label[1] : "" };
    }

    private IReadOnlyList<ReaderTarget> Readers(IEnumerable<string> lanes) => [.. lanes.Select(one => new ReaderTarget { Lane = _names[one], Session = "" })];

    private static string Short(string id) => id[(id.LastIndexOf('-') + 1)..];

    private Change Paths(FixtureLine line)
    {
        var (said, at) = (WorkingLine().Match(line.Text), At(line.Time));
        return new($"working:{said.Groups["lane"]}:{Micros(at)}", Micros(at), new Working { Lane = said.Groups["lane"].Value, Paths = said.Groups["paths"].Value, Time = at });
    }

    private Change Both(FixtureLine line)
    {
        var (said, at) = (OverlapLine().Match(line.Text), At(line.Time));
        var (one, other) = (said.Groups["one"].Value, said.Groups["other"].Value);
        return new($"overlap:{one}:{other}:{Micros(at)}", Micros(at), new Overlap { Lanes = [one, other], Paths = said.Groups["paths"].Value, Time = at });
    }

    private Change Silence(FixtureLine line)
    {
        var (said, at) = (SilentLine().Match(line.Text), At(line.Time));
        var id = _fixture.Messages.Single(one => Short(one.Id) == said.Groups["id"].Value).Id;
        return new($"silent:{id}:{Micros(at)}", Micros(at), new FellSilent { Id = id, Lane = said.Groups["lane"].Value, Session = said.Groups["session"].Value, Time = at, Target = false });
    }

    [GeneratedRegex("^(?<lane>\\S+) touches (?<paths>.+)$")]
    private static partial Regex WorkingLine();

    [GeneratedRegex("^(?<one>\\S+) and (?<other>\\S+) both touch (?<paths>.+)$")]
    private static partial Regex OverlapLine();

    [GeneratedRegex(@"^(?<id>\w+): (?<lane>\S+) \((?<session>\w+) · \w+\) silent for ")]
    private static partial Regex SilentLine();
}

internal sealed record Fixture(FixtureClock Clock, FixtureStore Store, IReadOnlyList<FixtureLane> Lanes, IReadOnlyList<FixtureMessage> Messages, IReadOnlyList<FixtureLine> Log);

internal sealed record FixtureClock(string Local, string Zone, int UtcOffsetMinutes, string Date);

internal sealed record FixtureStore(string Path, string Checked, string HelioVersion, int WiringCurrent);

internal sealed record FixtureLane(string Id, string Project, string Name, IReadOnlyList<string> Sessions);

internal sealed record FixtureStep(string Label, string Who, string Time);

internal sealed record FixtureLine(string Time, string Ev, string Text);

internal sealed record FixtureMessage(
    string Id, string From, IReadOnlyList<string> To, [property: JsonPropertyName("toLabel")] string ToLabel, MessageKind Kind, Urgency Urgency, string? State,
    [property: JsonPropertyName("unreadBy")] IReadOnlyList<string> UnreadBy, string Subject, string? About, string Body, IReadOnlyList<FixtureStep> Chain)
{
    /// <summary>The lanes that are told of the silence.</summary>
    [JsonPropertyName("alertFor")]
    public IReadOnlyList<string> AlertFor { get; init; } = [];
}

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower, RespectNullableAnnotations = true, RespectRequiredConstructorParameters = true, GenerationMode = JsonSourceGenerationMode.Metadata)]
[JsonSerializable(typeof(Fixture))]
internal sealed partial class FixtureJson : JsonSerializerContext;
