using System.Windows.Threading;

namespace Heliograph.Console.Parity;

/// <summary>
/// The one STA thread on which every test uses WPF. The threads that run tests are not STA, and two STA threads that begin
/// with WPF at the same time can wait for each other without end, since WPF sets itself up once for the whole process.
/// </summary>
public static class Sta
{
    private static readonly Lazy<Dispatcher> Wpf = new(() =>
    {
        var ready = new TaskCompletionSource<Dispatcher>();
        var thread = new Thread(() =>
        {
            ready.SetResult(Dispatcher.CurrentDispatcher);
            Dispatcher.Run();
        })
        { IsBackground = true, Name = "WPF" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        return ready.Task.GetAwaiter().GetResult();
    });

    /// <summary>Runs the body there, one body at a time, and hands on what it throws.</summary>
    public static void Run(Action body) => Wpf.Value.Invoke(body);
}

/// <summary>A process has one Application, so the tests that begin the console run one after the other, across their classes.</summary>
internal static class TheApplication
{
    public const string Name = "the one application";
}
