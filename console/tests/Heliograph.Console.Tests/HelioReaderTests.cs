using System.Text.Json;
using System.Text.Json.Nodes;
using Heliograph.Console.Core.Helio;
using Heliograph.Console.Core.Store;
using Xunit;

namespace Heliograph.Console.Tests;

public sealed class HelioReaderTests
{
    private static readonly JsonElement Captured = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "Captured", "reads.json"))).RootElement;

    /// <summary>The reply as helio.exe wrote it, by tools/console_capture.py --reads.</summary>
    private static string Reply(string name) => Captured.GetProperty(name).GetProperty("reply").GetString()!;

    /// <summary>The reason for which a reply is refused, or null when it is read.</summary>
    private static string? Refusal(string name, string reply) => name switch
    {
        "version" => HelioReader.Version(reply).Reason,
        "lanes" => HelioReader.Lanes(reply).Reason,
        "log" => HelioReader.Log(reply).Reason,
        "feed" => HelioReader.Feed(reply).Reason,
        _ => throw new ArgumentOutOfRangeException(nameof(name)),
    };

    public static TheoryData<string> Names => ["version", "lanes", "log", "feed"];

    private static T Good<T>(Reading<T> reading) where T : class
    {
        Assert.Null(reading.Reason);
        Assert.Equal(HelioState.Ok, reading.State);
        Assert.True(reading.Read);
        return reading.Value;
    }

    private static MessageInfo Message(string subject) => Assert.Single(Good(HelioReader.Log(Reply("log"))), one => one.Subject == subject);

    private static JobInfo Job(string subject) => Message(subject).Job ?? throw new InvalidOperationException($"{subject} is no job");

    private static string Told(IEnumerable<ReaderTarget> targets) => string.Join(", ", targets.Select(one => $"{one.Lane} {one.Session}".TrimEnd()));

    [Fact]
    public void Reads_captured_version() => Assert.Equal(new HelioVersion { Version = "0.0.0", Wiring = 2 }, Good(HelioReader.Version(Reply("version"))));

    [Fact]
    public void Reads_captured_lanes()
    {
        var lanes = Good(HelioReader.Lanes(Reply("lanes")));
        Assert.Equal(
            [("demo/api", 3, 2, 0, 1, 1), ("demo/owner", 1, 0, 0, 2, 1), ("demo/web", 3, 0, 3, 0, 1)],
            lanes.Select(one => (one.Lane, one.Unread, one.Now, one.Open, one.Silent, one.Overdue)));
        Assert.Equal(
            [("s1", "claude", "windows", "app", false), ("w1", "codex", "windows", "app", false), ("w2", "claude", "windows", "app", false)],
            lanes.SelectMany(one => one.Sessions).Select(one => (one.Session, one.Agent, string.Join(' ', one.Hosts), one.Repository, one.Live)));
        var raw = Assert.IsType<string>(JsonNode.Parse(Reply("lanes"))!["lanes"]![0]!["sessions"]![0]!["last"]!.GetValue<string>());
        Assert.Equal(raw, lanes[0].Sessions[0].Last!.Value.ToString("yyyy-MM-ddTHH:mm:ssZ", System.Globalization.CultureInfo.InvariantCulture));
    }

    [Fact]
    public void A_session_never_heard_has_no_time()
    {
        var reply = JsonNode.Parse(Reply("lanes"))!;
        reply["lanes"]![0]!["sessions"]![0]!["last"] = "";
        Assert.Null(Good(HelioReader.Lanes(reply.ToJsonString()))[0].Sessions[0].Last);
    }

    [Fact]
    public void Reads_captured_log()
    {
        var log = Good(HelioReader.Log(Reply("log")));
        Assert.Equal(11, log.Count);
        Assert.All(log, one => Assert.Null(one.Seen));  // the operator is no reader
        Assert.All(log, one => Assert.False(one.Archived || one.BodyCut));
        Assert.Equal("demo/web w1, demo/web w2", Told(Message("A break at noon").SeenBy));
        Assert.Equal("demo/owner", Told(Message("A break at noon").UnreadTargets));
        Assert.Equal("demo/web w1", Told(Message("Only for you").UnreadTargets));
        Assert.Equal((MessageKind.Headsup, Urgency.Whenever, "demo/all"), (Message("A break at noon").Kind, Message("A break at noon").Urgency, Message("A break at noon").To));
        Assert.Equal((MessageKind.Finding, Urgency.Now, "It takes 3 s: d\u00e9j\u00e0 vu.\n"), (Message("A slow call").Kind, Message("A slow call").Urgency, Message("A slow call").Body));
        Assert.Equal((MessageKind.Answer, Message("Build the page").Id, "See \"page\" in C:\\web.\n"), (Message("It is built").Kind, Message("It is built").Re, Message("It is built").Body));
        Assert.Equal((MessageKind.Handoff, Urgency.Next, "src/web"), (Message("The page").Kind, Message("The page").Urgency, Message("The page").About));
        Assert.Equal(["Within a minute"], log.Where(one => one.Overdue).Select(one => one.Subject));
        Assert.Equal(["The style"], log.Where(one => one.Silent).Select(one => one.Subject));
        var late = Message("Within a minute");
        Assert.InRange((late.Due!.Value - late.Time).TotalSeconds, 60, 61);
        Assert.Null(Message("The style").Due);
    }

    [Fact]
    public void Reads_job_states()
    {
        string Chain(string subject) => string.Join(", ", Job(subject).Steps.Select(one => $"{one.N} {one.What} {one.Lane} {one.Session}".TrimEnd()));

        var done = Job("Build the page");
        Assert.Equal((JobState.Done, "demo/web", "demo/web", "w1"), (done.State, done.Taker, done.ClosedBy, done.Session));
        Assert.Equal("0123456789abcdef0123456789abcdef01234567", Assert.Single(done.Landed));
        Assert.Equal("0 Sent demo/api, 1 Taken demo/web w1, 2 Landed demo/web w1, 3 Done demo/web w1", Chain("Build the page"));
        Assert.Equal(["", "", done.Landed[0], ""], done.Steps.Select(one => one.Commit));
        Assert.Equal((JobState.Refused, false, "demo/web"), (Job("Drop the table").State, Job("Drop the table").Withdrawn, Job("Drop the table").ClosedBy));
        Assert.Equal((JobState.Refused, true, "demo/api"), (Job("Look again").State, Job("Look again").Withdrawn, Job("Look again").ClosedBy));
        Assert.Equal((JobState.Open, null, null), (Job("The page").State, Job("The page").Taker, Job("The page").Session));
        Assert.Equal("0 Sent demo/api, 1 Taken demo/web w1, 2 Released demo/web w1", Chain("The page"));
        Assert.Equal((JobState.Taken, "demo/web", "w1"), (Job("The style").State, Job("The style").Taker, Job("The style").Session));
        Assert.All(["A break at noon", "A slow call", "It is built"], subject => Assert.Null(Message(subject).Job));
        Assert.All(Good(HelioReader.Log(Reply("log"))), one => Assert.False(one.Job is { Damaged: true }));
    }

    [Fact]
    public void Reads_feed_changes()
    {
        var (raw, feed) = (JsonNode.Parse(Reply("feed"))!, Good(HelioReader.Feed(Reply("feed"))));
        Assert.Equal(raw["next"]!.GetValue<ulong>(), feed.Next);
        Assert.InRange(feed.Next, 1ul << 50, 1ul << 52);  // microseconds since 1970
        Assert.Equal(raw["changes"]!.AsArray().Select(one => (one!["identity"]!.GetValue<string>(), one["time"]!.GetValue<ulong>())), feed.Changes.Select(one => (one.Identity, one.Time)));

        T Of<T>(string identity) where T : ChangeDetail => Assert.IsType<T>(Assert.Single(feed.Changes, one => one.Identity.StartsWith(identity, StringComparison.Ordinal)).Detail);

        var (done, note, taken, mine) = (Message("Build the page"), Message("A break at noon"), Message("The style"), Message("Only for you"));
        var post = Of<Posted>($"post:{done.Id}").Post;
        Assert.Equal((done.Id, done.Time, done.From, done.To, done.Kind, done.Subject, done.Body), (post.Id, post.Time, post.From, post.To, post.Kind, post.Subject, post.Body));
        var step = Of<Stepped>($"step:{done.Id}:1");
        Assert.Equal((done.Id, 1, StepKind.Done, "demo/web", "w1", done.Job!.Steps[3].Time), (step.Id, step.Link, step.What, step.Lane, step.Session, step.Time));
        var landed = Of<Landed>($"landed:{done.Id}:");
        Assert.Equal((done.Id, StepKind.Landed, "demo/web", "w1", done.Job.Landed[0]), (landed.Id, landed.What, landed.Lane, landed.Session, landed.Commit));
        var seen = feed.Changes.Select(one => one.Detail).OfType<SeenBy>().Where(one => one.Id == note.Id).ToList();
        Assert.Equal(["w1", "w2"], seen.Select(one => one.Session).Order());
        Assert.All(seen, one => Assert.Equal(("demo/web", 32), (one.Lane, one.SessionKey.Length)));
        var (taker, addressee) = (Of<FellSilent>($"silent:{taken.Id}:"), Of<FellSilent>($"silent:{mine.Id}:"));
        Assert.Equal((taken.Id, "demo/web", "w1", false), (taker.Id, taker.Lane, taker.Session, taker.Target));
        Assert.Equal((mine.Id, "demo/web", "w1", true), (addressee.Id, addressee.Lane, addressee.Session, addressee.Target));
        var working = Of<Working>("working:demo/api:");
        Assert.Equal(("demo/api", "src/api"), (working.Lane, working.Paths));
        var overlap = Of<Overlap>("overlap:");
        Assert.Equal("demo/api demo/web src/api/page.c", $"{string.Join(' ', overlap.Lanes)} {overlap.Paths}");
    }

    [Theory]
    [InlineData("-1")]
    [InlineData("1.5")]
    [InlineData("18446744073709551616")]
    [InlineData("\"1\"")]
    [InlineData("null")]
    public void A_cursor_is_whole(string next)
    {
        var refused = HelioReader.Feed($"{{\"changes\":[],\"next\":{next}}}");
        Assert.Equal((false, HelioState.Failed), (refused.Read, refused.State));
        Assert.StartsWith("the reply of helio feed cannot be read: $.next: ", refused.Reason, StringComparison.Ordinal);
    }

    [Fact]
    public void Nothing_is_a_good_reading()
    {
        Assert.Empty(Good(HelioReader.Lanes("{\"lanes\":[]}")));
        Assert.Empty(Good(HelioReader.Log("{\"messages\":[]}")));
        var feed = Good(HelioReader.Feed("{\"changes\":[],\"next\":18446744073709551615}"));
        Assert.Empty(feed.Changes);
        Assert.Equal(ulong.MaxValue, feed.Next);
    }

    /// <summary>Every object in a reply.</summary>
    private static IEnumerable<JsonObject> Objects(JsonNode? node) => node switch
    {
        JsonObject one => [one, .. one.ToList().SelectMany(field => Objects(field.Value))],
        JsonArray list => list.SelectMany(Objects),
        _ => [],
    };

    /// <summary>The reply with one field of one object changed, for each field of each object in it.</summary>
    private static IEnumerable<(string Place, string Field, string Reply)> Broken(string name, Action<JsonObject, string> change)
    {
        var fields = Objects(JsonNode.Parse(Reply(name))).SelectMany((one, at) => one.Select(field => (at, field.Key))).ToList();
        foreach (var (at, field) in fields)
        {
            var reply = JsonNode.Parse(Reply(name))!;
            var one = Objects(reply).ElementAt(at);
            change(one, field);
            yield return (one.GetPath(), field, reply.ToJsonString());
        }
    }

    [Theory]
    [MemberData(nameof(Names))]
    public void What_is_missing_is_named(string name)
    {
        Assert.All(Broken(name, (one, field) => one.Remove(field)), broken =>
        {
            var reason = Refusal(name, broken.Reply);
            Assert.NotNull(reason);
            Assert.StartsWith($"the reply of helio {name} cannot be read: {broken.Place}: ", reason, StringComparison.Ordinal);
            Assert.Contains($"'{broken.Field}'", reason, StringComparison.Ordinal);
        });
    }

    private static readonly string[] MayBeNull = ["due", "taker", "closed_by", "session", "silent_target", "seen"];

    [Theory]
    [MemberData(nameof(Names))]
    public void What_is_wrong_is_refused(string name)
    {
        Assert.All(Broken(name, (one, field) => one[field] = null), broken =>
        {
            var reason = Refusal(name, broken.Reply);
            // Of the sessions only that of a job, which stands in the message itself.
            if (MayBeNull.Contains(broken.Field) && (broken.Field != "session" || broken.Place.LastIndexOf('.') == 1)) { Assert.Null(reason); }
            else { Assert.StartsWith($"the reply of helio {name} cannot be read: {broken.Place}.{broken.Field}: ", reason, StringComparison.Ordinal); }
        });
        Assert.All(Broken(name, (one, field) => one[field] = field != "seen" && (one[field] is null || one[field]!.GetValueKind() == JsonValueKind.String) ? 5 : "SECRET"), broken =>
        {
            var reason = Refusal(name, broken.Reply);
            Assert.NotNull(reason);
            Assert.Contains($"{broken.Place}.{broken.Field}: ", reason, StringComparison.Ordinal);
            Assert.DoesNotContain("SECRET", reason, StringComparison.Ordinal);
        });
        Assert.All(Broken(name, (one, field) => one[field + "_new"] = new JsonArray(null, 1)), broken => Assert.Null(Refusal(name, broken.Reply)));
        Assert.All(["", " ", "{", "[]", "null", "5", Reply(name)[..^2], Reply(name) + "{}"], reply => Assert.StartsWith($"the reply of helio {name} cannot be read: ", Refusal(name, reply), StringComparison.Ordinal));
    }

    [Theory]
    [InlineData("log", "\"kind\":\"handoff\"", "\"kind\":\"parcel\"", "$.messages[4].kind: ")]
    [InlineData("log", "\"kind\":\"handoff\"", "\"kind\":\"Handoff\"", "$.messages[4].kind: ")]
    [InlineData("log", "\"kind\":\"handoff\"", "\"kind\":\"handoff, request\"", "$.messages[4].kind: ")]
    [InlineData("log", "\"urgency\":\"whenever\"", "\"urgency\":\"soon\"", "$.messages[8].urgency: ")]
    [InlineData("log", "\"state\":\"taken\"", "\"state\":\"kept\"", "$.messages[5].state: ")]
    [InlineData("log", "\"what\":\"released\"", "\"what\":\"dropped\"", "$.messages[4].steps[2].what: ")]
    [InlineData("feed", "\"kind\":\"overlap\"", "\"kind\":\"collision\"", "].kind: this console knows no such change")]
    [InlineData("lanes", "\"hosts\":[\"windows\"]", "\"hosts\":[null]", "$.lanes[0].sessions[0]: null is no value in 'hosts'")]
    [InlineData("lanes", "{\"lanes\":[", "{\"lanes\":[null,", "$: null is no value in 'lanes'")]
    [InlineData("log", "{\"messages\":[", "{\"messages\":[null,", "$.messages[0]: null is no value here")]
    [InlineData("log", "\"steps\":[", "\"steps\":[null,", "$.messages[1]: null is no value in 'steps'")]
    [InlineData("log", "\"landed\":[", "\"landed\":[null,", "$.messages[1]: null is no value in 'landed'")]
    [InlineData("log", "\"seen_by\":[", "\"seen_by\":[null", "$.messages[0]: null is no value in 'seen_by'")]
    [InlineData("log", "\"unread_targets\":[", "\"unread_targets\":[null,", "$.messages[0]: null is no value in 'unread_targets'")]
    [InlineData("feed", "\"lanes\":[", "\"lanes\":[null,", ".payload: null is no value in 'lanes'")]
    [InlineData("feed", "{\"changes\":[", "{\"changes\":[null,", "$.changes[0]: null is no value here")]
    [InlineData("lanes", "\"sessions\":[", "\"sessions\":[null,", "$.lanes[0]: null is no value in 'sessions'")]
    [InlineData("lanes", "\"unread\":1", "\"unread\":1,\"unread\":1", "$.lanes[1].unread: ")]
    [InlineData("lanes", "\"unread\":1", "\"unread\":1.5", "$.lanes[1].unread: ")]
    public void A_word_nobody_knows_is_refused(string name, string there, string instead, string place)
    {
        var (reply, at) = (Reply(name), Reply(name).IndexOf(there, StringComparison.Ordinal));
        Assert.True(at >= 0, $"the capture has no {there}");
        Assert.Contains(place, Refusal(name, string.Concat(reply.AsSpan(0, at), instead, reply.AsSpan(at + there.Length))), StringComparison.Ordinal);
    }

    [Fact]
    public void Newer_helio_is_reported()
    {
        static string Of(string version) => $"{{\"version\":{JsonSerializer.Serialize(version)},\"wiring\":2}}";
        var known = Version.Parse(HelioReader.Known);
        foreach (var newer in new[] { new Version(known.Major + 1, 0, 0), new(known.Major, known.Minor + 1, 0), new(known.Major, known.Minor, known.Build + 1), new(known.Major, known.Minor, known.Build + 10) })
        {
            var reading = HelioReader.Version(Of(newer.ToString()));
            Assert.Equal((null, $"helio {newer} is newer than this console"), (reading.Value, reading.Reason));
        }
        Assert.Equal("helio 9.0.0 is newer than this console", HelioReader.Version("{\"version\":\"9.0.0\"}").Reason);  // before what it lacks
        Assert.All(["", "1.2", "1.2.x", "1.2.3.4", "01.2.3", " 1.2.3", "-1.0.0", "99999999999.0.0"], wrong => Assert.Equal("the reply of helio version cannot be read: $.version: it is no version of three numbers", HelioReader.Version(Of(wrong)).Reason));
    }

    [Fact]
    public void An_older_helio_is_read()
    {
        Assert.Equal("0.0.9", Good(HelioReader.Version("{\"version\":\"0.0.9\",\"wiring\":1}", new Version(0, 0, 10))).Version);
        Assert.Equal("helio 0.0.10 is newer than this console", HelioReader.Version("{\"version\":\"0.0.10\",\"wiring\":1}", new Version(0, 0, 9)).Reason);
    }

    [Fact]
    public async Task Reads_the_real_helio()
    {
        const string subject = "Say \"hi\" in C:\\a \u00e9\u0416\ud83d\udef0", body = "One \\ two\n\t\"three\" \u6f22\u5b57\n";
        var folder = Directory.CreateTempSubdirectory("helio console reader ").FullName;
        try
        {
            var runner = new HelioRunner(RealHelio.Beside(Path.Combine(folder, "store") + "\n", folder), new HelioLog(Path.Combine(folder, "console.log")), TimeSpan.FromSeconds(30));
            async Task<string> Say(HelioCall call)
            {
                var result = await runner.Run(call, TestContext.Current.CancellationToken);
                Assert.Equal((HelioState.Ok, null), (result.State, result.Reason));
                return result.Reply;
            }

            await Say(new("init"));
            var id = JsonNode.Parse(await Say(new("ask", "demo/web") { Text = subject, Body = body, Lane = "demo/api", Session = "s1" }))!["id"]!.GetValue<string>();
            Assert.Equal(HelioReader.Known, Good(HelioReader.Version(await Say(new("version")))).Version);
            var message = Assert.Single(Good(HelioReader.Log(await Say(new("log", "--all")))));
            Assert.Equal((id, subject, body, "demo/api", "demo/web", JobState.Open), (message.Id, message.Subject, message.Body, message.From, message.To, message.Job?.State));
            var post = Assert.IsType<Posted>(Assert.Single(Good(HelioReader.Feed(await Say(new("feed")))).Changes, one => one.Identity == $"post:{id}").Detail).Post;
            Assert.Equal((id, subject, body, "demo/api", "demo/web"), (post.Id, post.Subject, post.Body, post.From, post.To));
            var lanes = Good(HelioReader.Lanes(await Say(new("lanes"))));
            Assert.Equal((1, 1), Assert.Single(lanes, one => one.Lane == "demo/web") is var web ? (web.Open, web.Unread) : default);
            Assert.Equal(["s1"], lanes.Single(one => one.Lane == "demo/api").Sessions.Select(one => one.Session));
        }
        finally { Directory.Delete(folder, recursive: true); }
    }
}
