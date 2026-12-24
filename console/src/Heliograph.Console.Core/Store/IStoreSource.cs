namespace Heliograph.Console.Core.Store;

/// <summary>All that the console shows of a store, read at one time.</summary>
public sealed record StoreSnapshot(HelioVersion Helio, IReadOnlyList<LaneInfo> Lanes, IReadOnlyList<MessageInfo> Messages);

/// <summary>Where the console's data comes from. Nothing it gives is guessed: a read that failed has a reason and no value.</summary>
public interface IStoreSource
{
    Task<Reading<StoreSnapshot>> Snapshot(CancellationToken stop = default);

    Task<Reading<IReadOnlyList<LaneInfo>>> Lanes(CancellationToken stop = default);

    /// <summary>The changes after a time in microseconds since 1970, oldest first. Some come again in the next call.</summary>
    Task<Reading<FeedInfo>> Changes(ulong since, CancellationToken stop = default);
}
