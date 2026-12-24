using System;

namespace Heliograph.Console.Themes;

/// <summary>Whether Windows draws programs dark. <c>Changed</c> comes on any thread.</summary>
public interface IAppModeSource
{
    bool IsDark { get; }

    event Action? Changed;
}
