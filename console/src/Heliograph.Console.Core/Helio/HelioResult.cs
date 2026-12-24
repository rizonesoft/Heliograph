namespace Heliograph.Console.Core.Helio;

public enum HelioState
{
    Ok,

    /// <summary>There is nothing to tell (exit 1). The reply is there all the same.</summary>
    Nothing,

    /// <summary>helio did not do it, and says why (exit 2).</summary>
    Refused,

    /// <summary>Something failed or is damaged, helio did not start or answer in time, or its answer was no answer.</summary>
    Failed,

    /// <summary>Another program holds a folder of the store. It can work at the next try.</summary>
    Held,

    /// <summary>There is no helio where it is installed.</summary>
    Missing,
}

/// <summary>What came of one call. The reply is the JSON text of helio, also beside a failure; empty when there was none.</summary>
public sealed record HelioResult(HelioState State, string Reply, string? Reason, int? Exit);

/// <summary>One call. The words are the command and what belongs to it, never an identity or <c>--json</c>.</summary>
public sealed record HelioCall(params string[] Words)
{
    /// <summary>What a person typed, such as a subject. It goes last, where helio takes nothing for an option.</summary>
    public string? Text { get; init; }

    /// <summary>What helio reads from its standard input: the text of a message. It stands in no log.</summary>
    public string? Body { get; init; }

    /// <summary>Who asks, as <c>project/lane</c>. Null for a read of the operator, who has no lane.</summary>
    public string? Lane { get; init; }

    public string? Session { get; init; }

    internal List<string> Arguments()
    {
        List<string> all = [.. Words, "--json"];
        if (Lane is not null) { all.AddRange(["--as", Lane]); }
        if (Session is not null) { all.AddRange(["--session", Session]); }
        if (Text is not null) { all.AddRange(["--", Text]); }
        return all;
    }
}
