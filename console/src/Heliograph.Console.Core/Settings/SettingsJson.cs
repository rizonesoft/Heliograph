using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Heliograph.Console.Core.Settings;

/// <summary>The file holds something that no console of this version writes.</summary>
internal sealed class DamagedException(string reason) : Exception(reason);

/// <summary>Settings as the text of <c>console.json</c> and back.</summary>
internal static partial class SettingsJson
{
    public const string Version = "1";

    /// <summary>The most bytes of a file; a console writes some hundreds.</summary>
    public const int Most = 1 << 20;

    private const double Far = 100_000;

    private static readonly JsonSerializerOptions Written = new() { WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    /// <summary>The object in the file, with every key in it, ours or not.</summary>
    public static JsonObject Parse(byte[] content)
    {
        try
        {
            var text = new UTF8Encoding(false, true).GetString(content).TrimStart('\uFEFF');
            var root = JsonNode.Parse(text, null, new JsonDocumentOptions { AllowDuplicateProperties = false }) as JsonObject ?? throw new DamagedException("it holds no object");
            root.ToJsonString(Written);  // what cannot be written again would stop every save
            return root;
        }
        catch (Exception error) when (error is JsonException or DecoderFallbackException or InvalidOperationException or ArgumentException)
        {
            throw new DamagedException($"it is no JSON: {error.Message}");
        }
    }

    /// <summary>The version as it is written, since a newer one can be a number of any size.</summary>
    public static string VersionOf(JsonObject root) =>
        root["schema_version"] is { } value && value.ToJsonString() is var version && WholeNumber().IsMatch(version) ? version : throw new DamagedException("schema_version is no whole number from 1");

    public static ConsoleSettings Read(JsonObject root)
    {
        var none = new ConsoleSettings();
        return new ConsoleSettings
        {
            Theme = root.TryGetPropertyValue("theme", out var theme) ? Name<ThemeChoice>(theme, "theme") : none.Theme,
            WatchedFolders = root["watched_folders"] switch
            {
                null => null,
                JsonArray folders => [.. folders.Select(Folder)],
                _ => throw new DamagedException("watched_folders is no list"),
            },
            WatchNewFolders = root.TryGetPropertyValue("watch_new_folders", out var watch) ? Yes(watch, "watch_new_folders") : none.WatchNewFolders,
            SelectedLane = root["selected_lane"] is { } lane ? Text(lane, "selected_lane") : null,
            WindowPlacement = root["window_placement"] is { } placement ? Placement(placement) : null,
        };
    }

    /// <summary>
    /// Puts the settings into the object of the file, which keeps the keys that this version does not know. What comes out
    /// is read again here, so nothing is ever saved that the next load would call damaged or would read as something else.
    /// </summary>
    public static byte[] Write(ConsoleSettings settings, JsonObject root)
    {
        byte[] content;
        try
        {
            Put(settings, root);
            content = new UTF8Encoding(false).GetBytes(root.ToJsonString(Written) + "\n");
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException)
        {
            throw new DamagedException(error.Message);
        }
        if (content.Length > Most) { throw new DamagedException($"they are larger than {Most} bytes"); }
        var file = Parse(content);
        var again = Read(file);
        if (VersionOf(file) != Version || again with { WatchedFolders = null } != settings with { WatchedFolders = null } || !(again.WatchedFolders ?? []).SequenceEqual(settings.WatchedFolders ?? []))
        {
            throw new DamagedException("they would be read as something else");
        }
        return content;
    }

    private static void Put(ConsoleSettings settings, JsonObject root)
    {
        root["schema_version"] = JsonNode.Parse(Version);
        root["theme"] = settings.Theme.ToString().ToLowerInvariant();
        // One folder can stand there twice, each with keys of its own, so each entry is used once.
        var before = (root["watched_folders"] as JsonArray ?? []).Select((node, at) => (Folder: Folder(node, at), Node: node!))
            .GroupBy(one => one.Folder, one => one.Node).ToDictionary(one => one.Key, one => new Queue<JsonNode>(one));
        root["watched_folders"] = settings.WatchedFolders is null ? null : new JsonArray([.. settings.WatchedFolders.Select(one =>
        {
            var folder = before.TryGetValue(one, out var old) && old.TryDequeue(out var node) ? node.DeepClone().AsObject() : [];
            folder["host"] = one.Host.ToString().ToLowerInvariant();
            folder["distribution"] = one.Distribution;
            folder["path"] = one.Path;
            return folder;
        })]);
        root["watch_new_folders"] = settings.WatchNewFolders;
        root["selected_lane"] = settings.SelectedLane;
        if (settings.WindowPlacement is { } at)
        {
            var placement = root["window_placement"] as JsonObject;
            if (placement is null) { root["window_placement"] = placement = []; }
            placement["left"] = at.Left;
            placement["top"] = at.Top;
            placement["width"] = at.Width;
            placement["height"] = at.Height;
            placement["maximized"] = at.Maximized;
        }
        else { root["window_placement"] = null; }
    }

    private static WatchedFolder Folder(JsonNode? node, int at)
    {
        var name = $"watched_folders[{at}]";
        var folder = node as JsonObject ?? throw new DamagedException($"{name} is no object");
        var host = Name<FolderHost>(folder["host"], $"{name}.host");
        var path = Text(folder["path"], $"{name}.path");
        var distribution = folder["distribution"] is { } one ? Text(one, $"{name}.distribution") : null;
        var absolute = host == FolderHost.Wsl ? path.StartsWith('/') : DriveOrShare().IsMatch(path);
        if (!absolute) { throw new DamagedException($"{name}.path is not absolute"); }
        if (host == FolderHost.Wsl != !string.IsNullOrEmpty(distribution)) { throw new DamagedException($"{name}.distribution does not go with its host"); }
        return new WatchedFolder(host, distribution, path);
    }

    [GeneratedRegex(@"^[1-9][0-9]*\z")]
    private static partial Regex WholeNumber();

    [GeneratedRegex(@"^([A-Za-z]:[\\/]|\\\\[^\\/]+\\[^\\/]+)")]
    private static partial Regex DriveOrShare();

    private static WindowPlacement Placement(JsonNode node)
    {
        var at = node as JsonObject ?? throw new DamagedException("window_placement is no object");
        double Number(string key, double least = -Far) =>
            at[key] is JsonValue value && value.TryGetValue(out double number) && number >= least && number <= Far ? number : throw new DamagedException($"window_placement.{key} is no such number");
        return new WindowPlacement(Number("left"), Number("top"), Number("width", 1), Number("height", 1), Yes(at["maximized"], "window_placement.maximized"));
    }

    private static string Text(JsonNode? node, string name) =>
        node is JsonValue value && value.TryGetValue(out string? text) ? text : throw new DamagedException($"{name} is no text");

    private static bool Yes(JsonNode? node, string name) =>
        node is JsonValue value && value.TryGetValue(out bool yes) ? yes : throw new DamagedException($"{name} is neither true nor false");

    private static T Name<T>(JsonNode? node, string name) where T : struct, Enum
    {
        var text = Text(node, name);
        foreach (var one in Enum.GetValues<T>())
        {
            if (one.ToString().ToLowerInvariant() == text) { return one; }
        }
        throw new DamagedException($"{name} is not known: {text}");
    }
}
