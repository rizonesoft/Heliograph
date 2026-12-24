using System.Text.Json;
using System.Text.Json.Serialization;

namespace Heliograph.Console.Core.Store;

// What helio prints, field for field (engine/helio.c, engine/feed.c). A property that may be null is null in a reply that ended well too.

[JsonConverter(typeof(Word<MessageKind>))]
public enum MessageKind { Request, Handoff, Headsup, Finding, Answer }

[JsonConverter(typeof(Word<Urgency>))]
public enum Urgency { Now, Next, Whenever }

[JsonConverter(typeof(Word<JobState>))]
public enum JobState { Open, Taken, Done, Refused }

[JsonConverter(typeof(Word<StepKind>))]
public enum StepKind { Sent, Taken, Released, Landed, Done, Refused }

/// <summary>The program and the wiring that it writes.</summary>
public sealed record HelioVersion
{
    public required string Version { get; init; }
    public required int Wiring { get; init; }
}

public sealed record LaneInfo
{
    public required string Lane { get; init; }
    public required IReadOnlyList<SessionInfo> Sessions { get; init => field = value.Whole("sessions"); }
    public required int Unread { get; init; }
    public required int Now { get; init; }
    public required int Open { get; init; }
    public required int Silent { get; init; }
    public required int Overdue { get; init; }
}

public sealed record SessionInfo
{
    /// <summary>Empty for a caller that gave no name.</summary>
    public required string Session { get; init; }
    public required string Agent { get; init; }
    public required IReadOnlyList<string> Hosts { get; init => field = value.Whole("hosts"); }
    public required string Repository { get; init; }
    public required bool Live { get; init; }

    /// <summary>Null for a session that was never heard.</summary>
    [JsonConverter(typeof(TimeOrNone))]
    public required DateTimeOffset? Last { get; init; }
}

/// <summary>A message as it was sent.</summary>
public record PostInfo
{
    public required string Id { get; init; }
    public required DateTimeOffset Time { get; init; }
    public required string From { get; init; }
    public required string To { get; init; }
    public required string ForSession { get; init; }
    public required string Repository { get; init; }
    public required MessageKind Kind { get; init; }
    public required string About { get; init; }
    public required Urgency Urgency { get; init; }
    public required string Re { get; init; }
    public required DateTimeOffset? Due { get; init; }
    public required string Subject { get; init; }
    public required string Body { get; init; }
}

/// <summary>A message of the operator's log, with what became of it.</summary>
public sealed record MessageInfo : PostInfo
{
    public required bool BodyCut { get; init; }
    public required bool Archived { get; init; }

    /// <summary>Null where nobody reads, as in the operator's log.</summary>
    public required bool? Seen { get; init; }
    public required bool Overdue { get; init; }
    public required bool Silent { get; init; }
    public required bool Stale { get; init; }
    public required string? SilentTarget { get; init; }
    public required IReadOnlyList<ReaderTarget> SeenBy { get; init => field = value.Whole("seen_by"); }
    public required IReadOnlyList<ReaderTarget> UnreadTargets { get; init => field = value.Whole("unread_targets"); }

    /// <summary>Null for a message that asks for no work.</summary>
    [JsonIgnore]
    public JobInfo? Job { get; init; }
}

/// <summary>What a request or a handoff has beside its message.</summary>
public sealed record JobInfo
{
    public required JobState State { get; init; }
    public required string? Taker { get; init; }
    public required string? ClosedBy { get; init; }
    public required bool Withdrawn { get; init; }

    /// <summary>The session that took it.</summary>
    public required string? Session { get; init; }
    public required IReadOnlyList<string> Landed { get; init => field = value.Whole("landed"); }
    public required IReadOnlyList<JobStep> Steps { get; init => field = value.Whole("steps"); }
    public required bool Damaged { get; init; }
}

public sealed record JobStep
{
    public required int N { get; init; }
    public required StepKind What { get; init; }
    public required string Lane { get; init; }
    public required string Session { get; init; }
    public required DateTimeOffset Time { get; init; }

    /// <summary>Empty unless something landed.</summary>
    public required string Commit { get; init; }
}

/// <summary>A lane, or one session of it, that has read a message or has yet to.</summary>
public sealed record ReaderTarget
{
    public required string Lane { get; init; }
    public required string Session { get; init; }
}

/// <summary>The changes since a cursor, and the cursor for the next call.</summary>
public sealed record FeedInfo(IReadOnlyList<Change> Changes, ulong Next);

/// <summary>One change. The same identity is the same change, given again. The time is in microseconds since 1970.</summary>
public sealed record Change(string Identity, ulong Time, ChangeDetail Detail);

public abstract record ChangeDetail;

public sealed record Posted(PostInfo Post) : ChangeDetail;

public sealed record Stepped : ChangeDetail
{
    public required string Id { get; init; }
    public required int Link { get; init; }
    public required StepKind What { get; init; }
    public required string Lane { get; init; }
    public required string Session { get; init; }
    public required DateTimeOffset Time { get; init; }
}

public sealed record Landed : ChangeDetail
{
    public required string Id { get; init; }
    public required StepKind What { get; init; }
    public required string Lane { get; init; }
    public required string Session { get; init; }
    public required DateTimeOffset Time { get; init; }
    public required string Commit { get; init; }
}

public sealed record SeenBy : ChangeDetail
{
    public required string Id { get; init; }
    public required string Lane { get; init; }
    public required string Session { get; init; }
    public required string SessionKey { get; init; }
}

public sealed record FellSilent : ChangeDetail
{
    public required string Id { get; init; }
    public required string Lane { get; init; }
    public required string Session { get; init; }
    public required DateTimeOffset Time { get; init; }

    /// <summary>The session that a message was for, and not the one that took the job.</summary>
    public required bool Target { get; init; }
}

public sealed record Working : ChangeDetail
{
    public required string Lane { get; init; }
    public required string Paths { get; init; }
    public required DateTimeOffset Time { get; init; }
}

public sealed record Overlap : ChangeDetail
{
    public required IReadOnlyList<string> Lanes { get; init => field = value.Whole("lanes"); }
    public required string Paths { get; init; }
    public required DateTimeOffset Time { get; init; }
}

/// <summary>A value of an enum as helio writes it: its name in small letters, and nothing else.</summary>
internal sealed class Word<T> : JsonConverter<T> where T : struct, Enum
{
    private static readonly Dictionary<string, T> Known = Enum.GetValues<T>().ToDictionary(one => one.ToString().ToLowerInvariant());

    public override T Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options) =>
        reader.TokenType == JsonTokenType.String && Known.TryGetValue(reader.GetString()!, out var value) ? value : throw new JsonException();

    public override void Write(Utf8JsonWriter writer, T value, JsonSerializerOptions options) => writer.WriteStringValue(value.ToString().ToLowerInvariant());
}

/// <summary>A time, or null for the empty text that helio writes where there is none.</summary>
internal sealed class TimeOrNone : JsonConverter<DateTimeOffset?>
{
    public override bool HandleNull => true;

    public override DateTimeOffset? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options) => reader.TokenType switch
    {
        JsonTokenType.String when reader.ValueTextEquals("") => null,
        JsonTokenType.String when reader.TryGetDateTimeOffset(out var time) => time,
        _ => throw new JsonException(),
    };

    public override void Write(Utf8JsonWriter writer, DateTimeOffset? value, JsonSerializerOptions options)
    {
        if (value is { } time) { writer.WriteStringValue(time); } else { writer.WriteStringValue(""); }
    }
}

internal static class Lists
{
    /// <summary>The same list, unless it holds a null: the kind of a property says nothing about what stands in its list.</summary>
    public static IReadOnlyList<T> Whole<T>(this IReadOnlyList<T> list, string field) where T : class =>
        list is not null && list.Contains(null) ? throw new JsonException($"null is no value in '{field}'") : list!;
}
