namespace Heliograph.Console.Core.Store;

/// <summary>A clock that stands still, with the zone of its time on every PC.</summary>
public sealed class FixedClock(DateTimeOffset now, string zone) : TimeProvider
{
    public override TimeZoneInfo LocalTimeZone { get; } = TimeZoneInfo.CreateCustomTimeZone(zone, now.Offset, zone, zone);

    public override DateTimeOffset GetUtcNow() => now.ToUniversalTime();
}
