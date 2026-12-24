using System.Globalization;
using Heliograph.Console.Core.Helio;

namespace Heliograph.Console.Core.Store;

/// <summary>The owner's store, read through helio.</summary>
public sealed class HelioSource(HelioRunner runner) : IStoreSource
{
    public async Task<Reading<StoreSnapshot>> Snapshot(CancellationToken stop = default)
    {
        // First, and alone: the replies of a newer helio are not for these readers.
        var helio = await Read(new("version"), HelioReader.Version, stop).ConfigureAwait(false);
        if (!helio.Read) { return new(null, helio.Reason, helio.State); }
        var (reading, logging) = (Lanes(stop), Read(new("log", "--all"), HelioReader.Log, stop));
        await Task.WhenAll(reading, logging).ConfigureAwait(false);
        var (lanes, log) = (await reading.ConfigureAwait(false), await logging.ConfigureAwait(false));
        if (lanes.Read && log.Read) { return new(new(helio.Value, lanes.Value, log.Value), null, HelioState.Ok); }
        // Half a snapshot would show old and new numbers as one. A held folder is told first: the console logs each.
        var (reason, state) = lanes.Read || (!log.Read && log.State == HelioState.Held) ? (log.Reason, log.State) : (lanes.Reason, lanes.State);
        return new(null, reason, state);
    }

    public Task<Reading<IReadOnlyList<LaneInfo>>> Lanes(CancellationToken stop = default) => Read(new("lanes"), HelioReader.Lanes, stop);

    public Task<Reading<FeedInfo>> Changes(ulong since, CancellationToken stop = default) =>
        Read(new("feed", "--since", since.ToString(CultureInfo.InvariantCulture)), HelioReader.Feed, stop);

    private async Task<Reading<T>> Read<T>(HelioCall call, Func<string, Reading<T>> reader, CancellationToken stop) where T : class
    {
        var result = await runner.Run(call, stop).ConfigureAwait(false);
        // Nothing is an empty list in a whole reply. Beside any other end stands at most a part of one.
        return result.State is HelioState.Ok or HelioState.Nothing ? reader(result.Reply) : new(null, $"helio {call.Words[0]}: {result.Reason}", result.State);
    }
}
