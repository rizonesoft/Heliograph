namespace Heliograph.Console.Core.Helio;

/// <summary>
/// The helio of the Windows install. It knows its store by itself, from the <c>helio.store</c> beside it, and refuses with a
/// reason when that names none, so nothing here reads that file a second time.
/// </summary>
public sealed record HelioInstall(string Program)
{
    public static HelioInstall Default => new(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Heliograph", "helio.exe"));
}
