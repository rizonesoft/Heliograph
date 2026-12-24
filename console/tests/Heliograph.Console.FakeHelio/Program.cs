// A helio.exe for the tests of the runner. Its first word says how it behaves; all that it writes and all its waits are bounded.
using System.Collections;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;
using Heliograph.Console.Core.Helio;

using var output = Console.OpenStandardOutput();
using var complaint = Console.OpenStandardError();
void Say(Stream to, string text) => to.Write(Encoding.UTF8.GetBytes(text));

switch (args.FirstOrDefault())
{
    case "reply":  // <exit> <output> <error>
        Say(output, args[2]);
        Say(complaint, args[3]);
        return int.Parse(args[1], CultureInfo.InvariantCulture);
    case "hang":  // <file>: writes the ids of itself and of a child there; both hold the output open
        using (var child = Process.Start(new ProcessStartInfo(Environment.ProcessPath!, ["sleep"]) { UseShellExecute = false })!)
        {
            File.WriteAllText(args[1] + ".new", $"{Environment.ProcessId} {child.Id}");
            File.Move(args[1] + ".new", args[1]);
        }
        Thread.Sleep(TimeSpan.FromSeconds(60));
        return 0;
    case "sleep":
        Thread.Sleep(TimeSpan.FromSeconds(60));
        return 0;
    case "endless":
        for (var at = 0; at < 1024; at++) { Say(output, new string(' ', 1 << 14)); }
        Thread.Sleep(TimeSpan.FromSeconds(60));
        return 0;
    case "log":  // <file> <limit> <name> <lines> <when to begin, in ticks>
        var log = new HelioLog(args[1], int.Parse(args[2], CultureInfo.InvariantCulture));
        SpinWait.SpinUntil(() => DateTime.UtcNow.Ticks >= long.Parse(args[5], CultureInfo.InvariantCulture), TimeSpan.FromSeconds(20));
        for (var at = 0; at < int.Parse(args[4], CultureInfo.InvariantCulture); at++) { log.Call([args[3], $"{at}"], new(HelioState.Ok, "", null, 0), TimeSpan.Zero); }
        return 0;
    default:  // says what it was given, after more than a pipe holds on both outputs
        Say(output, new string(' ', 1 << 18));
        Say(complaint, new string('x', 1 << 18));
        using (var input = Console.OpenStandardInput())
        using (var body = new StreamReader(input, new UTF8Encoding(false, throwOnInvalidBytes: true)))
        {
            var variables = Environment.GetEnvironmentVariables().Cast<DictionaryEntry>().Select(one => (string)one.Key).Where(name => name.StartsWith("HELIO_", StringComparison.Ordinal));
            Say(output, JsonSerializer.Serialize(new { args, body = body.ReadToEnd(), folder = Environment.CurrentDirectory, variables }));
        }
        return 0;
}
