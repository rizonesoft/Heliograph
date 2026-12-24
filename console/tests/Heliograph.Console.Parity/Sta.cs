using System.Runtime.ExceptionServices;
using System.Windows.Threading;

namespace Heliograph.Console.Parity;

/// <summary>WPF asks for an STA thread, and the threads that run tests are none.</summary>
public static class Sta
{
    /// <summary>Runs the body on an STA thread of its own and hands on what it throws.</summary>
    public static void Run(Action body)
    {
        ExceptionDispatchInfo? thrown = null;
        var thread = new Thread(() =>
        {
            try { body(); }
            catch (Exception error) { thrown = ExceptionDispatchInfo.Capture(error); }
            finally { Dispatcher.CurrentDispatcher.InvokeShutdown(); }
        })
        { IsBackground = true };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        thrown?.Throw();
    }
}
