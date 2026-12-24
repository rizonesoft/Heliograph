using System.Diagnostics.CodeAnalysis;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.Json.Serialization.Metadata;

namespace Heliograph.Console.Core.Store;

/// <summary>What a reply says, or why it says nothing that this console can show.</summary>
public sealed record Reading<T>(T? Value, string? Reason) where T : class
{
    [MemberNotNullWhen(true, nameof(Value))]
    [MemberNotNullWhen(false, nameof(Reason))]
    public bool Read => Value is not null;
}

/// <summary>
/// Reads the replies of helio that ended well. A field that nobody knows is passed over; anything else that is not as
/// helio writes it is refused with its place, since a guess such as no unread messages would look like the truth.
/// </summary>
public static class HelioReader
{
    /// <summary>The version of helio that these records were read against, that of app.json.</summary>
    public const string Known = "0.0.0";

    public static Reading<HelioVersion> Version(string reply) => Version(reply, System.Version.Parse(Known));

    internal static Reading<HelioVersion> Version(string reply, Version known) => Read("version", reply, root =>
    {
        if (root.ValueKind == JsonValueKind.Object && root.TryGetProperty("version", out var version) && version.ValueKind == JsonValueKind.String)
        {
            var given = version.GetString()!;
            if (!System.Version.TryParse(given, out var number) || number.Build < 0 || number.Revision >= 0 || number.ToString() != given)
            {
                throw new JsonException("$.version: it is no version of three numbers");
            }
            // Before the rest: what else a newer one says may be new too.
            if (number > known) { throw new NewerException($"helio {given} is newer than this console"); }
        }
        return As(root, "$", HelioJson.Default.HelioVersion);
    });

    public static Reading<IReadOnlyList<LaneInfo>> Lanes(string reply) => Read("lanes", reply, root => As(root, "$", HelioJson.Default.LanesReply).Lanes);

    /// <summary>The operator's log: every message of the store.</summary>
    public static Reading<IReadOnlyList<MessageInfo>> Log(string reply) => Read<IReadOnlyList<MessageInfo>>("log", reply, root =>
        [.. As(root, "$", HelioJson.Default.LogReply).Messages.Select((one, at) =>
        {
            var message = As(one, $"$.messages[{at}]", HelioJson.Default.MessageInfo);
            return message.Kind is MessageKind.Request or MessageKind.Handoff ? message with { Job = As(one, $"$.messages[{at}]", HelioJson.Default.JobInfo) } : message;
        })]);

    public static Reading<FeedInfo> Feed(string reply) => Read("feed", reply, root =>
    {
        var feed = As(root, "$", HelioJson.Default.FeedReply);
        return new FeedInfo([.. feed.Changes.Select((one, at) => ChangeOf(As(one, $"$.changes[{at}]", HelioJson.Default.ChangeReply), $"$.changes[{at}]"))], feed.Next);
    });

    private static Change ChangeOf(ChangeReply change, string place)
    {
        var (payload, at) = (change.Payload, place + ".payload");
        return new(change.Identity, change.Time, change.Kind switch
        {
            "post" => new Posted(As(payload, at, HelioJson.Default.PostInfo)),
            "step" => As(payload, at, HelioJson.Default.Stepped),
            "landed" => As(payload, at, HelioJson.Default.Landed),
            "seen" => As(payload, at, HelioJson.Default.SeenBy),
            "silent" => As(payload, at, HelioJson.Default.FellSilent),
            "working" => As(payload, at, HelioJson.Default.Working),
            "overlap" => As(payload, at, HelioJson.Default.Overlap),
            _ => throw new JsonException($"{place}.kind: this console knows no such change"),
        });
    }

    private static Reading<T> Read<T>(string command, string reply, Func<JsonElement, T> from) where T : class
    {
        try
        {
            using var document = JsonDocument.Parse(reply, new JsonDocumentOptions { AllowDuplicateProperties = false });
            NoNullInLists(document.RootElement, "$");
            return new(from(document.RootElement), null);
        }
        catch (NewerException newer) { return new(null, newer.Message); }
        catch (Exception error) when (error is JsonException or InvalidOperationException) { return new(null, $"the reply of helio {command} cannot be read: {Short(error.Message)}"); }
    }

    /// <summary>One record at its place in the reply. The words of the error name fields and kinds, never a value.</summary>
    private static T As<T>(JsonElement element, string place, JsonTypeInfo<T> kind) where T : class
    {
        try { return element.Deserialize(kind) ?? throw new JsonException("null is no value here"); }
        catch (JsonException error) { throw new JsonException($"{place}{error.Path?.TrimStart('$')}: {Short(error.Message)}"); }
    }

    private static string Short(string message)
    {
        var end = message.IndexOf(" Path: ", StringComparison.Ordinal);
        return end < 0 ? message : message[..end];
    }

    /// <summary>The kinds of the records say nothing about null in a list, and helio writes none.</summary>
    private static void NoNullInLists(JsonElement element, string place)
    {
        if (element.ValueKind == JsonValueKind.Object)
        {
            foreach (var one in element.EnumerateObject()) { if (one.Value.ValueKind is JsonValueKind.Object or JsonValueKind.Array) { NoNullInLists(one.Value, $"{place}.{one.Name}"); } }
        }
        else if (element.ValueKind == JsonValueKind.Array)
        {
            var at = 0;
            foreach (var one in element.EnumerateArray())
            {
                if (one.ValueKind == JsonValueKind.Null) { throw new JsonException($"{place}[{at}]: null is no value here"); }
                NoNullInLists(one, $"{place}[{at++}]");
            }
        }
    }

    private sealed class NewerException(string message) : Exception(message);
}

internal sealed record LanesReply
{
    public required IReadOnlyList<LaneInfo> Lanes { get; init; }
}

internal sealed record LogReply
{
    public required IReadOnlyList<JsonElement> Messages { get; init; }
}

internal sealed record FeedReply
{
    public required IReadOnlyList<JsonElement> Changes { get; init; }
    public required ulong Next { get; init; }
}

internal sealed record ChangeReply
{
    public required string Identity { get; init; }
    public required string Kind { get; init; }
    public required ulong Time { get; init; }
    public required JsonElement Payload { get; init; }
}

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower, RespectNullableAnnotations = true, GenerationMode = JsonSourceGenerationMode.Metadata)]
[JsonSerializable(typeof(HelioVersion))]
[JsonSerializable(typeof(LanesReply))]
[JsonSerializable(typeof(LogReply))]
[JsonSerializable(typeof(MessageInfo))]
[JsonSerializable(typeof(JobInfo))]
[JsonSerializable(typeof(FeedReply))]
[JsonSerializable(typeof(ChangeReply))]
[JsonSerializable(typeof(PostInfo))]
[JsonSerializable(typeof(Stepped))]
[JsonSerializable(typeof(Landed))]
[JsonSerializable(typeof(SeenBy))]
[JsonSerializable(typeof(FellSilent))]
[JsonSerializable(typeof(Working))]
[JsonSerializable(typeof(Overlap))]
internal sealed partial class HelioJson : JsonSerializerContext;
