# The Windows side of tools/console_build.py. It makes the run's folder and owns it from its first moment: it says `ready`,
# the tool copies the sources in and sends one byte, and at the end, or as soon as the tool's end of standard input closes,
# the folder goes.
# It runs `dotnet` in a job object, so no process of a build outlives the build: the job is ended when the build ends, when
# the time is up, when that input closes, and by Windows itself when this script is killed.
param(
    [Parameter(Mandatory)][string]$Run,
    [Parameter(Mandatory)][string]$Dotnet,
    [ValidateSet('', 'all', 'parity')][string]$Test = '',  # which tests to run after the build
    [string]$Filter = '',  # the tool lets no character through that cmd would read inside quotes
    [int]$LimitSeconds = 900,
    [int]$EndSeconds = 30,
    [int]$HoldSeconds = 0  # for a test: how long the first process waits before it is let go
)
$ErrorActionPreference = 'Stop'

Add-Type @'
using System;
using System.Runtime.InteropServices;

public sealed class Job
{
    [DllImport("kernel32", SetLastError = true)] static extern IntPtr CreateJobObjectW(IntPtr security, IntPtr name);
    [DllImport("kernel32", SetLastError = true)] static extern bool SetInformationJobObject(IntPtr job, int what, byte[] data, int size);
    [DllImport("kernel32", SetLastError = true)] static extern bool QueryInformationJobObject(IntPtr job, int what, byte[] data, int size, IntPtr used);
    [DllImport("kernel32", SetLastError = true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32", SetLastError = true)] static extern bool TerminateJobObject(IntPtr job, uint code);

    readonly IntPtr job;

    static void Check(bool done) { if (!done) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error()); }

    public Job()
    {
        job = CreateJobObjectW(IntPtr.Zero, IntPtr.Zero);
        Check(job != IntPtr.Zero);
        var limits = new byte[144]; // JOBOBJECT_EXTENDED_LIMIT_INFORMATION of a 64-bit process; LimitFlags is at 16
        BitConverter.GetBytes(0x2000).CopyTo(limits, 16); // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        Check(SetInformationJobObject(job, 9, limits, limits.Length));
    }

    public void Add(IntPtr process) { Check(AssignProcessToJobObject(job, process)); }

    public void End() { Check(TerminateJobObject(job, 1)); }

    public int Count()
    {
        var counts = new byte[48]; // JOBOBJECT_BASIC_ACCOUNTING_INFORMATION; ActiveProcesses is at 40
        Check(QueryInformationJobObject(job, 1, counts, counts.Length, IntPtr.Zero));
        return BitConverter.ToInt32(counts, 40);
    }
}
'@

$job = New-Object Job
$clock = [Diagnostics.Stopwatch]::StartNew()
$tool = [Console]::OpenStandardInput()

function Say([string]$line) { [Console]::Out.WriteLine($line); [Console]::Out.Flush() }

# Runs dotnet with these arguments in console\ and gives its exit code, or `limit` or `stopped`.
function Invoke-Dotnet([string]$arguments, [string]$log) {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = Join-Path $env:SystemRoot 'System32\cmd.exe'
    # cmd waits for a line and only then starts dotnet; the end of the input, when this script dies first, is a failure of set
    $start.Arguments = "/d /s /c `"set /p go= && `"$Dotnet`" $arguments >> `"..\$log`" 2>&1`""
    $start.WorkingDirectory = Join-Path $Run 'console'
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.EnvironmentVariables['HELIO_CONSOLE_DESIGN'] = Join-Path $Run 'design'
    $start.EnvironmentVariables['HELIO_CONSOLE_PARITY_OUT'] = Join-Path $Run 'parity-out'
    $process = [Diagnostics.Process]::Start($start)
    if ($HoldSeconds) { Say "waiting $($process.Id)"; Start-Sleep $HoldSeconds }
    $job.Add($process.Handle)
    $process.StandardInput.WriteLine('go')
    $process.StandardInput.Close()
    while (-not $process.WaitForExit(200)) {
        if ($closed.IsCompleted) { return 'stopped' }
        if ($clock.Elapsed.TotalSeconds -ge $LimitSeconds) { return 'limit' }
    }
    return $process.ExitCode
}

[void](New-Item -ItemType Directory -Path $Run)  # an error when it is there already: then it is not ours
$step, $code = 'sdk', 'stopped'
Say 'ready'
$go = $tool.Read((New-Object byte[] 1), 0, 1)
$closed = $tool.ReadAsync((New-Object byte[] 1), 0, 1)  # it ends when the tool closes its end or dies
if ($go) { $code = Invoke-Dotnet '--version' 'sdk.log' }
if ("$code" -eq '0' -and (Get-Content (Join-Path $Run 'sdk.log') -Raw) -match '^11\.0\.') {
    $step = 'build'
    $code = Invoke-Dotnet 'build Heliograph.Console.sln -c Release -m:2 --disable-build-servers -p:RestoreLockedMode=true' 'build.log'
}
if ($step -eq 'build' -and "$code" -eq '0' -and $Test) {
    $step, $codes = 'test', @()
    $which = if ($Filter) { " --filter `"$Filter`"" } else { '' }
    foreach ($project in $(if ($Test -eq 'all') { 'Tests' }), 'Parity' | Where-Object { $_ }) {  # one after the other, each with results of its own
        $code = Invoke-Dotnet "test --project tests\Heliograph.Console.$project\Heliograph.Console.$project.csproj -c Release --no-build --no-progress --no-ansi --report-xunit-trx --results-directory ..\results\$project$which" 'test.log'
        if ($code -in 'limit', 'stopped') { break }
        $codes += $code
    }
    if ($codes -and $code -notin 'limit', 'stopped') { $code = $codes -join ',' }
}
$job.End()
$ending = [Diagnostics.Stopwatch]::StartNew()
while ($ending.Elapsed.TotalSeconds -lt $EndSeconds -and $job.Count() -gt 0) { Start-Sleep -Milliseconds 50 }
if ($ending.Elapsed.TotalSeconds -ge $EndSeconds) { $step = 'alive' }
Say "$step $code"

[void]$closed.Wait()  # the tool copies what it needs, then closes its end
for ($try = 1; $try -le 10; $try++) {
    try { Remove-Item -LiteralPath $Run -Recurse -Force; exit 0 } catch { $why = $_.Exception.Message; Start-Sleep -Milliseconds 300 }
}
Say "left $why"
