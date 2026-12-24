# Review findings: D02 T01 §1

## Plan self-check:

1. Yes: a warning, a WPF use in the core, a program that is missing, each refusal, a second run and a child left behind each have a named test that fails on the broken form.
2. Yes: exit 2 for a refusal with nothing changed, 3 for a copy that broke off, a build past its time and a missing program, 1 for a build that failed, each with one line and, for a build, its errors.
3. The section wrote outside the repository without a lock, an owner's mark or a word on a broken copy. It states them now.
4. Read today: `dotnet.exe` answers 11.0.101 (11.0.100 is installed too), `pwsh.exe`, `powershell.exe`, `rsync` and `wslpath` are there, and `cmd.exe /c echo %LOCALAPPDATA%` answers from WSL.
5. Checked at `d5c1ccb`: `brand/icon.ico`, `design/` and `.gitignore` exist; `console/`, `tools/console_build.py`, `tools/console_build.ps1` and `tests/test_console_build.py` are new and said to be.
6. Nothing is installed yet and no earlier build folder exists. `helio` and its build are not touched.
7. A foreign, linked or unmarked build folder, a link among the sources, a missing or older `dotnet.exe` and a run outside WSL each have a stated answer.
8. Yes: `flock` in the checkout, held until the Windows tree has ended, and a test that holds it from another process.
9. The tool runs in WSL alone and says so elsewhere; CI calls `dotnet` itself (§3). Paths go through `wslpath`; the tree is ended on the Windows side by its Windows ids.
10. Yes: links and junctions are refused before anything is written, and nothing outside the marked folder is touched.
11. Yes, each item has one action, a path, a falsifiable `Done when:` and a cheaper substitute.
12. Yes, refusals are an item of their own; the next run repairs a copy that broke off.
13. Yes, all four parts are stated.

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T08:14:37Z
- Candidate: a9bc4b05845c9910fef369201de5c1be947daa74
- Effort: medium
- Lenses: plan
- Lines: 34
- Digest: eb42b7c9cbc27e55

1. **P1.** A previous executable can satisfy a failed build proof. **Lines 71, 81, 83, 88.** Path: A developer builds successfully, then runs a build that returns success without producing the requested executable. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:71,81`. The tool preserves `bin/` and checks only for executable existence. Require proof that the requested Release target produced a valid output for the current invocation, including a regression with a pre-existing executable and a successful stub build.

2. **P1.** Incremental copying can silently build obsolete sources. **Lines 72, 82, 88.** Path: A developer replaces a source with different content of the same size and modification time, including through a timestamp-preserving copy. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:72,82`. The prescribed `rsync -a --delete` uses size and modification time for its default quick check. Require content-sensitive synchronization and prove that an equal-size, equal-time replacement reaches the compiler and changes the build result.

3. **P1.** Destination ownership does not protect the directories being synchronized. **Lines 66, 68, 71, 82, 83.** Path: A Windows user redirects a build subdirectory through a junction, or a previous tool creates a link beneath the marked build folder. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:66,71,82`. The root marker and root junction check leave the three synchronization destinations and their descendants unchecked before destructive synchronization. Extend the threat model and refusal tests to cover redirected destination components, including a foreign sentinel that must survive `--delete`.

4. **P1.** Abrupt termination can release the lock before Windows stops writing. **Lines 66, 70, 84, 88.** Path: An unattended runner kills Python and immediately retries while PowerShell is still detecting stdin closure and terminating the Windows build. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:70,84`. Kernel release of Python's lock and asynchronous Windows cleanup are separate events. Require exclusion through confirmed Windows tree termination, including an immediate-restart regression after forcibly killing the orchestrator.

5. **P1.** Interrupted marker creation can permanently strand the build folder. **Lines 66, 71, 72, 83.** Path: A disk fills or the process dies while writing the first ownership marker. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:71-72`. A partial marker makes the next run refuse its own nonempty folder. Add atomic ownership initialization, safe recovery for interrupted initialization, and explicit tests for truncated writes, disk-full errors and subsequent retry without touching foreign contents.

6. **P1.** The lifecycle test does not prove cancellation or abnormal termination. **Lines 84, 88.** Path: An operator interrupts a build, the orchestrator dies, or the Windows parent exits while descendants remain. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:84,88`. The specified fake exercises only timeout with a sleeping parent. Add separate interrupt, orchestrator-death and surviving-descendant cases, verify termination by process identity, and fail explicitly when tree cleanup cannot be confirmed.

7. **P2.** The declared package trust boundary has no implementation. **Lines 66, 76-84.** Path: Restore resolves dependencies on a fresh machine or after the package cache changes. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:66,76-84,103-104,122`. The threat model relies on lock files, but no step creates them, enforces locked restore or assigns that responsibility to the later package-adding section. Specify lock-file ownership, locked restore locally and in CI, and a dependency-drift refusal test.

8. **P2.** The Windows launch path is incomplete. **Lines 77, 82, 84.** Path: A developer runs the command from a fresh checkout whose Windows build folder does not exist. Evidence: traced `docs/specs/2026-11-30-heliograph-console-design.md:63` and `todo/02-console/TODO-01-console-foundation.md:77,82,84`. Only three directories are copied, excluding `tools/console_build.ps1`, and the solution resides below `console/`. Specify how PowerShell receives the script, its working directory, the explicit solution target and path quoting. Prove a clean build from a checkout and Windows profile containing spaces.

9. **P2.** Supported platform and prerequisite refusals are incomplete. **Lines 64, 66, 82-84.** Path: A WSL1 installation, unsupported Python, missing `rsync`, unavailable Windows interop, missing PowerShell, or a machine with multiple .NET SDKs runs the command. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:64,66,82-84`. The refusal list checks only WSL and .NET presence against a narrower platform contract. Require capability checks, actual SDK 11 selection, PowerShell 7 and 5.1 coverage, and matching diagnostic and exit-code tests.

10. **P2.** Common I/O failures have no consistent recovery contract. **Lines 66, 70-72, 82-84.** Path: Windows locks a destination file, scratch storage fills, or a directory, lock, marker or log cannot be opened. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:66,72,82-83`. The specified copy failure covers `rsync` only. Define failure diagnostics and exits for the remaining operations, preserve the original failure when logging also fails, and test retry after releasing a real file lock.

11. **P2.** The refusal and exit-code contracts contradict the build pipeline. **Lines 71-72, 77, 83.** Path: A first run encounters an existing empty directory, a copy fails halfway, or the compiler returns a nonzero code other than 1. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:71-72,77,83`. Resolve whether an empty unmarked directory can be claimed, distinguish preflight refusals from failures after mutation, and define whether compiler exits are propagated or normalized. Assert each resulting contract independently.

12. **P2.** The project checks can pass with an incomplete solution. **Lines 76, 79-81, 88.** Path: A project is omitted from the solution, Core inherits a desktop reference, or the WPF project builds without the intended application resources. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:76,79-81` and `docs/specs/2026-11-30-heliograph-console-design.md:27-36`. Require solution membership, evaluated target frameworks and shared properties, Core's effective references, the application-to-Core reference, executable output type, compiled application and window resources, and embedded icon verification. A warning test, source-text search and executable existence check cannot establish those properties.

13. **P2.** The checkpoint omits required observable build behaviour. **Lines 82-85, 88.** Path: A build succeeds with an empty log, prints an unusable program path, floods stderr on failure, or leaves deleted sources in the mirror. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:82-85,88`. Add assertions for printed paths and their read-back, complete scratch logging, the 20-line diagnostic limit, deletion and preservation semantics, and ignored output directories. Exercise actual source removal and compiler failure through the public command.

14. **P2.** The prescribed build invocation omits the repository's resource controls. **Lines 77, 82, 88.** Path: An unattended agent executes the checkpoint while another repository is building. Evidence: traced `AGENTS.md:13` and `todo/02-console/TODO-01-console-foundation.md:77,82,88`. Specify `bosun run -- python3 tools/console_build.py` for full builds and constrain build parallelism to two workers. Preserve the targeted-test exception.

15. **P3.** The shared compiler-settings citation is inaccurate. **Line 79.** `docs/specs/2026-11-30-heliograph-console-design.md:24-36` defines the project layout and separation of responsibilities, but does not prescribe the four compiler settings. Identify them as section requirements or cite their actual governing source.

LENS plan: findings  
HIGHEST: P1  
PLAN: gaps  
OVERALL: needs-attention

## Writer note: how the gaps of the plan review were settled

The build folder that lived on between runs was behind gaps 1 to 5, 10 and 11. The section has none any more: each run makes a new folder, copies the sources whole and removes it, and a job object of Windows holds every process of the build (gap 6). Lock files with a locked restore (7), the way the script is started and paths with spaces (8), the tools it needs (9), exit codes (11), what the output must hold (12), the printed paths, the log and the 20 lines (13), the queue and two workers (14) and the source of the four settings (15) are stated in the section now.
