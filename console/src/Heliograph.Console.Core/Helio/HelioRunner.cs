using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace Heliograph.Console.Core.Helio;

/// <summary>
/// Calls helio, and is the only one that does. A call runs off the caller's thread, from a folder that is no checkout and
/// without what a session set for its own helio, and is over within its limit with all that it started.
/// </summary>
public sealed class HelioRunner(HelioInstall install, HelioLog log, TimeSpan? limit = null)
{
    private const string HeldReason = "a store folder is held by another program; try again";
    private const int MostOfComplaint = 1 << 16;
    private const int NoFile = 2, NoFolder = 3;  // the words of Windows for a program that is not there
    // The last three name an agent's session, which helio takes for the caller's: an agent can start the console.
    private static readonly string[] OfASession =
    [
        "HELIO_AS", "HELIO_SESSION", "HELIO_STORE", "HELIO_DEFAULT_STORE", "HELIO_DEFAULT_STORE_HEX",
        "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID", "CLAUDE_CODE_SESSION_ID",
    ];

    private readonly TimeSpan _limit = limit ?? TimeSpan.FromSeconds(10);

    /// <summary>Characters of a reply. A test sets a smaller number.</summary>
    internal int MostOfReply { get; init; } = 64 << 20;

    /// <summary>Starts the program. A test puts itself between the look and the start.</summary>
    internal Func<ProcessStartInfo, Process?> Start { get; init; } = Process.Start;

    /// <summary>Never throws for what helio or Windows does; a cancelled call ends as cancelled.</summary>
    public Task<HelioResult> Run(HelioCall call, CancellationToken stop = default) => Task.Run(async () =>
    {
        var (took, arguments) = (Stopwatch.StartNew(), call.Arguments());
        try
        {
            var result = await Run(arguments, call.Body, stop).ConfigureAwait(false);
            log.Call(arguments, result, took.Elapsed);
            return result;
        }
        catch (OperationCanceledException)
        {
            log.Cancelled(arguments, took.Elapsed);
            throw;
        }
    }, stop);

    private async Task<HelioResult> Run(List<string> arguments, string? body, CancellationToken stop)
    {
        if (arguments.Exists(word => word.Contains('\0'))) { return new(HelioState.Refused, "", "a word with a NUL cannot be handed to a program", null); }
        if (!File.Exists(install.Program)) { return Missing(); }
        var start = new ProcessStartInfo(install.Program, arguments)
        {
            WorkingDirectory = Environment.SystemDirectory,  // inside a checkout helio takes the lane of its helio.conf
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = new UTF8Encoding(false),
            StandardErrorEncoding = new UTF8Encoding(false),
        };
        foreach (var name in OfASession) { start.Environment.Remove(name); }

        using var late = new CancellationTokenSource(_limit);
        using var both = CancellationTokenSource.CreateLinkedTokenSource(stop, late.Token);
        var over = both.Token;
        var starting = Task.Run(() =>
        {
            over.ThrowIfCancellationRequested();  // ending a program does not undo what it did
            return Start(start)!;
        }, over);
        Process process;
        try { process = await starting.WaitAsync(over).ConfigureAwait(false); }
        catch (OperationCanceledException)  // Windows can hold a start, as for a file that it wants to ask the owner about
        {
            _ = starting.ContinueWith(started => { using (started.Result) { End(started.Result); } }, CancellationToken.None, TaskContinuationOptions.OnlyOnRanToCompletion, TaskScheduler.Default);
            stop.ThrowIfCancellationRequested();
            return OutOfTime();
        }
        catch (Win32Exception error)
        {
            return error.NativeErrorCode is NoFile or NoFolder ? Missing() : new(HelioState.Failed, "", $"{install.Program} did not start: {error.Message}", null);
        }
        using (process)
        {
            try
            {
                // All at once: a program that writes before it has read would wait for ever for one that does them in turn.
                var said = Read(process, process.StandardOutput, MostOfReply, endsIt: true, over);
                var complained = Read(process, process.StandardError, MostOfComplaint, endsIt: false, over);
                await Task.WhenAll(said, complained, Tell(process, body, over), process.WaitForExitAsync(over)).WaitAsync(over).ConfigureAwait(false);
                return await said.ConfigureAwait(false) is { } reply
                    ? Judge(process.ExitCode, reply, (await complained.ConfigureAwait(false))!)
                    : new(HelioState.Failed, "", string.Create(CultureInfo.InvariantCulture, $"helio's reply is longer than {MostOfReply} characters"), null);
            }
            catch (OperationCanceledException) when (!stop.IsCancellationRequested)
            {
                return OutOfTime();
            }
            finally { End(process); }
        }
    }

    private HelioResult OutOfTime() => new(HelioState.Failed, "", string.Create(CultureInfo.InvariantCulture, $"helio did not answer in {_limit.TotalSeconds:0.#} s"), null);

    private HelioResult Missing() => new(HelioState.Missing, "", $"there is no helio at {install.Program}", null);

    /// <summary>Ends helio and all that it started, when it is still there.</summary>
    private static void End(Process process)
    {
        try { process.Kill(entireProcessTree: true); }
        catch (Exception error) when (error is InvalidOperationException or Win32Exception or AggregateException) { }  // it is over
    }

    private static async Task Tell(Process process, string? body, CancellationToken stop)
    {
        try
        {
            await using (process.StandardInput.ConfigureAwait(false)) { await process.StandardInput.WriteAsync(body.AsMemory(), stop).ConfigureAwait(false); }
        }
        catch (IOException) { }  // helio ended before it had read all of it; its reply says why
    }

    /// <summary>Reads to the end and keeps the first <c>most</c> characters. Null when a longer text ends the program.</summary>
    private static async Task<string?> Read(Process process, StreamReader from, int most, bool endsIt, CancellationToken stop)
    {
        var (all, piece) = (new StringBuilder(), new char[1 << 14]);
        while (await from.ReadAsync(piece, stop).ConfigureAwait(false) is > 0 and var count)
        {
            if (all.Length + count > most && endsIt)
            {
                End(process);
                return null;
            }
            all.Append(piece, 0, Math.Min(count, most - all.Length));
        }
        return all.ToString();
    }

    /// <summary>
    /// The exit decides, since helio can print a good reply and then fail. With <c>--json</c> it says everything on standard
    /// output, a refusal too, so standard error counts only when nothing stands there.
    /// </summary>
    private static HelioResult Judge(int exit, string said, string complained)
    {
        if (Error(said) is not (true, var error))
        {
            var words = complained.Trim();
            return said.Length > 0 ? new(HelioState.Failed, "", "helio's reply is not whole", exit)
                : words.Length > 0 ? new(exit == 2 ? HelioState.Refused : HelioState.Failed, "", words, exit)
                : new(HelioState.Failed, "", $"helio said nothing, exit {exit}", exit);
        }
        return exit switch
        {
            0 when error is null => new(HelioState.Ok, said, null, exit),
            1 when error is null => new(HelioState.Nothing, said, null, exit),
            2 => new(HelioState.Refused, said, error ?? "helio refused and did not say why", exit),
            3 when error == HeldReason => new(HelioState.Held, said, error, exit),
            _ => new(HelioState.Failed, said, error ?? $"helio failed beside its reply, exit {exit}", exit),
        };
    }

    /// <summary>Whether this is a whole reply, and the error that stands in it.</summary>
    private static (bool Whole, string? Error) Error(string said)
    {
        try
        {
            using var reply = JsonDocument.Parse(said);
            if (reply.RootElement.ValueKind != JsonValueKind.Object) { return (false, null); }
            return (true, reply.RootElement.TryGetProperty("error", out var error) ? error.ToString() : null);
        }
        catch (JsonException) { return (false, null); }
    }
}
