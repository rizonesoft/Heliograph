using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Xunit;

namespace Heliograph.Console.Parity;

/// <summary>The generated dictionaries, as WPF reads them, against the tokens, as this test reads them.</summary>
public sealed class TokenTests
{
    private static JsonElement Tokens()
    {
        var design = Environment.GetEnvironmentVariable("HELIO_CONSOLE_DESIGN");
        Assert.NotNull(design);
        return JsonDocument.Parse(File.ReadAllBytes(Path.Combine(design, "tokens.json"))).RootElement;
    }

    private static ResourceDictionary Load(string theme)
    {
        var all = new ResourceDictionary();
        foreach (var name in new[] { "Shared", theme })
        {
            var uri = new Uri($"/Heliograph.Console;component/Themes/Generated/Tokens.{name}.xaml", UriKind.Relative);
            all.MergedDictionaries.Add((ResourceDictionary)Application.LoadComponent(uri));
        }
        return all;
    }

    private static Color Read(string value)
    {
        if (value[0] == '#')
        {
            return Color.FromRgb(Convert.ToByte(value[1..3], 16), Convert.ToByte(value[3..5], 16), Convert.ToByte(value[5..7], 16));
        }
        var parts = value["rgba(".Length..^1].Split(',');
        var alpha = decimal.Parse(parts[3], CultureInfo.InvariantCulture);  // the tokens are decimal numbers, and a double can end on the other side of a half
        return Color.FromArgb((byte)Math.Round(alpha * 255, MidpointRounding.AwayFromZero), byte.Parse(parts[0]), byte.Parse(parts[1]), byte.Parse(parts[2]));
    }

    /// <summary>The one name of a number. A decimal holds each number whole that the generator lets through.</summary>
    private static string Name(JsonElement number) => number.GetDecimal() is var value && value == 0 ? "0" : value.ToString("0." + new string('#', 28), CultureInfo.InvariantCulture);

    [Fact]
    public void A_number_has_one_name()
    {
        using var file = typeof(TokenTests).Assembly.GetManifestResourceStream("number-names.json")!;
        var names = JsonDocument.Parse(file).RootElement.GetProperty("names").EnumerateObject().ToList();
        Assert.NotEmpty(names);
        Assert.All(names, one => Assert.Equal(one.Value.GetString(), Name(JsonDocument.Parse(one.Name).RootElement)));
    }

    [Theory]
    [InlineData("0.7", 179)]
    [InlineData("0.1", 26)]
    [InlineData("0.14", 36)]
    public void An_alpha_rounds_up_from_the_half(string alpha, int expected) => Assert.Equal(expected, Read($"rgba(1,2,3,{alpha})").A);

    /// <summary>What each key has to hold, worked out from the tokens here.</summary>
    private static Dictionary<string, object> Expected(string theme)
    {
        var (tokens, all) = (Tokens(), new Dictionary<string, object>());
        void Paint(string name, string value)
        {
            all.Add($"Color.{name}", Read(value));
            all.Add($"Brush.{name}", new SolidColorBrush(Read(value)));
        }
        foreach (var one in tokens.GetProperty("size").EnumerateObject()) { all.Add($"Size.{one.Name}", one.Value.GetDouble()); }
        foreach (var one in tokens.GetProperty("space").EnumerateArray()) { all.Add($"Space.{Name(one)}", one.GetDouble()); }
        foreach (var one in tokens.GetProperty("radius").EnumerateObject()) { all.Add($"Radius.{one.Name}", new CornerRadius(one.Value.GetDouble())); }
        foreach (var one in tokens.GetProperty("motion").EnumerateObject())
        {
            if (one.Name != "reduced_motion") { all.Add($"Motion.{one.Name}", one.Value.GetDouble()); }
        }
        foreach (var one in tokens.GetProperty("font").EnumerateObject()) { all.Add($"Font.{one.Name}", new FontFamily(Families(tokens, one.Name))); }
        foreach (var one in tokens.GetProperty("type").EnumerateObject())
        {
            all.Add($"Text.{one.Name}", one.Value);
            var size = one.Value.GetProperty("size").GetDouble();
            if (one.Value.TryGetProperty("letter_spacing_em", out var spacing)) { all.Add($"Text.{one.Name}.LetterSpacing", spacing.GetDouble() * size); }
            if (one.Value.TryGetProperty("case", out var letters)) { all.Add($"Text.{one.Name}.Case", letters.GetString()!); }
        }
        foreach (var group in tokens.GetProperty("color").EnumerateObject())
        {
            if (group.Name is "light" or "dark" && group.Name != theme) { continue; }
            var prefix = group.Name is "shared" or "light" or "dark" ? "" : $"{group.Name}.";
            foreach (var one in group.Value.EnumerateObject())
            {
                switch (one.Value.ValueKind)
                {
                    case JsonValueKind.Number: all.Add($"Opacity.{one.Name}", one.Value.GetDouble()); break;
                    case JsonValueKind.Object: Paint(one.Name, one.Value.GetProperty(theme).GetString()!); break;
                    default: Paint(prefix + one.Name, one.Value.GetString()!); break;
                }
            }
        }
        return all;
    }

    private static string Families(JsonElement tokens, string font) =>
        string.Join(", ", tokens.GetProperty("font").GetProperty(font).EnumerateArray().Select(family => family.GetString()));

    [Theory]
    [InlineData("Light")]
    [InlineData("Dark")]
    public void Every_key_is_its_token(string theme) => Sta.Run(() =>
    {
        var (found, expected) = (Load(theme), Expected(theme.ToLowerInvariant()));
        var keys = found.MergedDictionaries.SelectMany(one => one.Keys.Cast<string>()).ToList();
        Assert.Equal(expected.Keys.Order(StringComparer.Ordinal), keys.Order(StringComparer.Ordinal));
        foreach (var (key, value) in expected)
        {
            switch (value)
            {
                case JsonElement style: Check(Assert.IsType<Style>(found[key]), style); break;
                case SolidColorBrush brush: Assert.Equal(brush.Color, Assert.IsType<SolidColorBrush>(found[key]).Color); break;
                case FontFamily family: Assert.Equal(family.Source, Assert.IsType<FontFamily>(found[key]).Source); break;
                case double number: Assert.Equal(number, Assert.IsType<double>(found[key]), 1e-12); break;
                default: Assert.Equal(value, found[key]); break;
            }
        }
    });

    private static void Check(Style style, JsonElement token)
    {
        var text = new TextBlock { Style = style };
        var size = token.GetProperty("size").GetDouble();
        Assert.Equal(Families(Tokens(), token.TryGetProperty("font", out var font) ? font.GetString()! : "ui"), text.FontFamily.Source);
        Assert.Equal(size, text.FontSize);
        Assert.Equal(token.GetProperty("weight").GetInt32(), text.FontWeight.ToOpenTypeWeight());
        if (token.TryGetProperty("line_height", out var height)) { Assert.Equal(height.GetDouble() * size, text.LineHeight, 1e-12); }
        else { Assert.True(double.IsNaN(text.LineHeight)); }
    }
}
