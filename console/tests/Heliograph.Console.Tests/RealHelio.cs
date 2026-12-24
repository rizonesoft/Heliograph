using Heliograph.Console.Core.Helio;
using Xunit;

namespace Heliograph.Console.Tests;

internal static class RealHelio
{
    /// <summary>A copy of the real helio in this folder, beside a helio.store of the test, never the owner's. Skips where there is no helio.</summary>
    public static HelioInstall Beside(string storeFile, string folder)
    {
        var program = Environment.GetEnvironmentVariable("HELIO_CONSOLE_HELIO") is { Length: > 0 } named ? named : HelioInstall.Default.Program;
        Assert.SkipUnless(File.Exists(program), $"there is no helio at {program}");
        var copy = Path.Combine(Directory.CreateDirectory(Path.Combine(folder, "real")).FullName, "helio.exe");
        File.Copy(program, copy, overwrite: true);
        File.WriteAllText(Path.Combine(folder, "real", "helio.store"), storeFile);
        return new HelioInstall(copy);
    }
}
