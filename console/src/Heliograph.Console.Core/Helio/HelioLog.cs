using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;
using Heliograph.Console.Core.Settings;

namespace Heliograph.Console.Core.Helio;

/// <summary>
/// What the console did, for whoever looks for a fault: the last calls in memory, and every line in a file that starts over
/// at its limit and keeps the one before. The text of a message never stands in it. A line that cannot be written is
/// dropped, since a log changes no result and holds nobody up.
/// </summary>
public sealed class HelioLog(string path, int most = 1 << 20)
{
    private const int Kept = 200;
    private const int MostOfReason = 1000, MostOfWords = 4000;  // so that no line is near the limit of the file, whatever a person pasted
    private static readonly TimeSpan Patience = TimeSpan.FromMilliseconds(50);

    private readonly Lock _ring = new(), _file = new();
    private readonly Queue<string> _last = new();

    /// <summary>The last calls, the oldest first.</summary>
    public IReadOnlyList<string> Last { get { lock (_ring) { return [.. _last]; } } }

    public void Call(IEnumerable<string> arguments, HelioResult result, TimeSpan took)
    {
        Call($"{result.State} exit {result.Exit?.ToString(CultureInfo.InvariantCulture) ?? "none"}", arguments, took, result.Reason);
    }

    /// <summary>A call that the console gave up. What helio had done by then is not known.</summary>
    public void Cancelled(IEnumerable<string> arguments, TimeSpan took) => Call("Cancelled exit none", arguments, took, null);

    private void Call(string ending, IEnumerable<string> arguments, TimeSpan took, string? reason)
    {
        var line = Line(string.Create(CultureInfo.InvariantCulture, $"helio {ending} {took.TotalMilliseconds:F0} ms {Words(arguments)}"), reason);
        lock (_ring)
        {
            _last.Enqueue(line);
            if (_last.Count > Kept) { _last.Dequeue(); }
        }
        Write(line);
    }

    /// <summary>Writes what became of the settings at the start, a save or the end, and nothing when that is fine.</summary>
    public void Settings(string when, SettingsNote? note)
    {
        if (note is null or { State: SettingsState.Fine }) { return; }
        Write(Line($"settings at the {when} {note.State} {Quoted(note.Path, MostOfWords)}", note.Reason));
    }

    private static string Line(string what, string? reason) =>
        $"{DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture)} {what}{(reason is null ? "" : $" because {Quoted(reason, MostOfReason)}")}";

    private static string Words(IEnumerable<string> arguments)
    {
        var said = new StringBuilder();
        foreach (var word in arguments)
        {
            if (said.Length >= MostOfWords) { return said.Append(" ...").ToString(); }
            said.Append(said.Length > 0 ? " " : "").Append(Quoted(word, MostOfWords - said.Length));
        }
        return said.ToString();
    }

    // As JSON, so that a line stays one line whatever a subject or a path holds. One that is longer than that, as it is
    // written, ends at a whole letter, and three dots after its quote say so.
    private static string Quoted(string word, int most)
    {
        var kept = word.Length > most ? word[..most] : word;
        var whole = JsonSerializer.Serialize(kept);
        if (kept.Length == word.Length && whole.Length <= most + 2) { return whole; }
        var text = new StringBuilder();
        foreach (var letter in kept.EnumerateRunes())
        {
            var next = JsonSerializer.Serialize(letter.ToString())[1..^1];
            if (text.Length + next.Length > most) { break; }
            text.Append(next);
        }
        return $"\"{text}\"...";
    }

    private void Write(string line)
    {
        var waited = Stopwatch.StartNew();
        if (!_file.TryEnter(Patience)) { return; }  // the wait for the others of this console counts too
        try { Write(Encoding.UTF8.GetBytes(line + "\n"), waited); }
        finally { _file.Exit(); }
    }

    private void Write(byte[] bytes, Stopwatch waited)
    {
        while (true)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                // Alone while it writes: two consoles have one log. Whoever finds it full moves it away under the open file.
                using var file = new FileStream(path, FileMode.OpenOrCreate, FileAccess.Write, FileShare.Read | FileShare.Delete);
                if (file.Length > 0 && file.Length + bytes.Length > most)
                {
                    File.Move(path, path + ".1", overwrite: true);
                    continue;
                }
                file.Seek(0, SeekOrigin.End);
                file.Write(bytes);
                return;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                if (waited.Elapsed >= Patience) { return; }
                Thread.Sleep(5);
            }
        }
    }
}
