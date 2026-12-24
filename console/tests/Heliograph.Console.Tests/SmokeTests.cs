using System.Reflection;
using Xunit;

namespace Heliograph.Console.Tests;

public sealed class SmokeTests
{
    [Fact]
    public void Core_builds() => Assert.Equal("Heliograph.Console.Core", Assembly.Load("Heliograph.Console.Core").GetName().Name);
}
