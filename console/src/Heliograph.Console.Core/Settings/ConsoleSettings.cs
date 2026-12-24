namespace Heliograph.Console.Core.Settings;

public enum ThemeChoice { System, Light, Dark }

public enum FolderHost { Windows, Wsl }

/// <summary>A folder whose repositories the console shows. A WSL folder names its distribution; the path is absolute there.</summary>
public sealed record WatchedFolder(FolderHost Host, string? Distribution, string Path);

public sealed record WindowPlacement(double Left, double Top, double Width, double Height, bool Maximized);

/// <summary>The home of the default WSL distribution, of which the first start watches the folder <c>impossible</c>.</summary>
public sealed record FirstHome(string Distribution, string Path);

/// <summary>All that the console keeps for itself; everything else is read from helio.</summary>
public sealed record ConsoleSettings
{
    public ThemeChoice Theme { get; init; } = ThemeChoice.System;

    /// <summary>Null while nobody has decided it, which an empty list is not.</summary>
    public IReadOnlyList<WatchedFolder>? WatchedFolders { get; init; }

    public bool WatchNewFolders { get; init; } = true;

    public string? SelectedLane { get; init; }

    public WindowPlacement? WindowPlacement { get; init; }
}
