---
schema_version: 1
id: console-foundation
domain: 02-console
status: active
title: "TODO-01 -- Console foundation"
---

# TODO-01 -- Console foundation

> **Goal:** A WPF program on .NET 11 builds and tests from WSL, draws its window shell in Light, Dark and System exactly as `design/SPEC.md` says, reads the store only through `helio --json` with a refresh loop that stays true, keeps its settings safely, installs beside `helio`, and has an off-screen parity harness that compares any page with `design/console/reference` without showing a window or taking input.

> **Current state:** Measured 2026-11-30 at `17c7844`. There is no `console/` folder and no C# in the repository. The .NET SDK 11.0.100 is installed on Windows (`dotnet.exe --list-sdks`) and reached from WSL; the repository lives on WSL's disk. The design, its 25 reference states, the fixture and the tokens are in `design/` (`design/SPEC.md`, `design/tokens.json`, `design/console/`). `.conclave/design-lint.json` runs the strict design lint on `console/src` from the pre-commit hook. CI (`.github/workflows/build.yml`) builds the C program on Linux and Windows only.

## Inputs

- `design/SPEC.md`: "Units, fonts and window", "Themes", "Shell", "Data and truth", "Parity ids" and "Visual parity tests".
- `design/tokens.json` (every colour, font and size), `design/console/states.json`, `design/console/fixture.json`, `design/console/reference/*.png` and `*.json`.
- `docs/specs/2026-11-30-heliograph-console-design.md`: "Parts", "Console data flow", "Build, test and install".
- `tools/install.py` (the Windows install `--windows`), `.github/workflows/build.yml`, `scripts/design-lint.py`.
- -> XREF: D01 T02 §1 -- `helio version --json` is read by the readers here.
- -> XREF: D01 T02 §25 -- `lanes` and the operator log answer from Windows within the 10 s that the refresh loop (§10) gives a call.
- -> XREF: D02 T02 §15 -- the messages parity tests use the harness built here.
- -> XREF: D02 T03 §16 -- the implementations parity tests use the harness built here.

## Outcome

- `python3 tools/console_build.py --test` builds and runs every console test on Windows from WSL and exits 0, in CI too.
- The console opens in its window shell with the navigation, title strip and theme switch, in Light, Dark and System, with System following Windows live, and keeps the choice.
- The console reads `helio version`, `lanes`, `log --all` and `feed --since` into one snapshot, refreshed every 2 s and fully every 60 s, and shows when it is stale.
- `ShellParityTests` renders the shell off screen and matches the shell elements of `messages-light`, `messages-dark` and `impl-light`.
- `python3 tools/install.py --console` installs the console with a Start menu shortcut, and `--console --remove` removes both.

**Adjacency:** list=not-applicable (this file draws no list; the lane and message lists are D02 T02); document=not-applicable (nothing is carried or printed); settings=applicable @ D02 T01 §5; reporting=not-applicable (no report here); notifications=not-applicable (the tray belongs to D02 T02); permissions=not-applicable (a local program for the owner of the machine; helio applies its own rules); audit=applicable @ D02 T01 §7; exchange=not-applicable (settings are not imported or exported); reverse=applicable @ D02 T01 §14

**Adjacency rationale:** The settings file is the only state the console owns (§5); every other value is read from helio. The helio runner records every call it makes and its exit for diagnosis (§7). The install can be removed (§14).

## Implementation Order

| Order | Section | Deliverable | Depends On | Status |
| ----- | ------- | ----------- | ---------- | ------ |
| 1 | §1 | Console solution built from WSL | -- | [x] |
| 2 | §2 | Console tests run from WSL | §1 | [x] |
| 3 | §3 | Console build and tests in CI | §2 | [ ] |
| 4 | §4 | Theme dictionaries generated from the tokens | §2 | [x] |
| 5 | §5 | Settings file with atomic write and read-back | §2 | [x] |
| 6 | §6 | Theme service for Light, Dark and System | §4, §5 | [x] |
| 7 | §7 | Helio runner with limits and exit mapping | §2 | [x] |
| 8 | §8 | Readers of real helio JSON | §7, D01 T02 §4, D01 T02 §5, D01 T02 §6 | [x] |
| 9 | §9 | Fixture data source with a fixed clock | §8 | [x] |
| 10 | §10 | Store refresh loop and freshness | §8, D01 T02 §25, D01 T02 §26 | [ ] |
| 11 | §11 | Window shell and navigation frame | §6, §9, §10 | [ ] |
| 12 | §12 | Theme switch in the title strip | §11 | [ ] |
| 13 | §13 | Off-screen parity harness | §9, §11 | [ ] |
| 14 | §14 | Console install and Start menu shortcut | §2 | [ ] |
| 15 | §15 | Operator check of drag, snap and tray | §11, §14 | [ ] |

## 1. Console solution built from WSL

> **Started:** 2026-12-24T08:16Z

**Corrected 2026-12-24:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-24T08:12Z; its review chain is kept as `docs/reviews/02-console/D02-T01-s1-chain1.md`.

The console is C# and must build with the Windows .NET 11 SDK while the repository stays on WSL's disk, from one command an unattended run can call.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: WSL with Python 3.12 or newer, `powershell.exe` 5.1 (part of every Windows) and the .NET SDK 11; the tool names the one that is missing and stops. Concurrent writers: any number of runs, of this checkout and of others, since each has a folder of its own and shares nothing but the package cache of NuGet, which guards itself; a file edited while it is copied is built as it was read. Hostile or special filesystem objects: a link among the sources is refused; programs of the same user that plant links in the run's folder are outside, since they can change the sources as well. Input origin: the sources of this checkout and the packages that its lock files name by hash.

**Corrected 2026-12-24 (plan review):** the plan had one build folder that every run used again. The review showed what that costs: an old program passing for a new one, sources that a copy by time and size leaves old, a folder to be owned, locked and repaired. So nothing is used again:

- **The run's folder** is `Heliograph-console-<16 random hex digits>` in the Windows `%TEMP%`, made with an exclusive `mkdir`. The sources are copied into it whole (7 MB today), without `bin/` and `obj/`. No lock, marker or record is needed, because no other run knows the folder. It is removed when the Windows processes have ended. After a crash of Windows it stays, and holds nothing but a copy.
- **The Windows side** is `tools/console_build.ps1`, started by its full path before anything is copied. **Corrected 2026-12-24 (round 1):** it makes the run's folder itself and so owns it from its first moment; the tool copies the sources in when the script says so, and a tool that dies while it copies leaves nothing. It makes a job object with `KILL_ON_JOB_CLOSE`, puts a waiting `cmd.exe` into it and only then lets that start `dotnet.exe`, so every process of the build belongs to the job from its first moment; the `cmd.exe` goes on only when it reads a line (`set /p go= && ...`), so one whose script dies before that ends without starting anything. The job ends when the build ends, after 15 minutes, when the tool's end of standard input closes (an interrupt and a killed tool alike) and, by the kernel, when the script itself is killed. The script waits until the job counts no process, then removes the folder; a tree that does not end in 30 s is exit 3 and says so.
- **The build** is one command, started in the copied `console/` so that its `global.json` chooses the SDK: `dotnet build Heliograph.Console.sln -c Release -m:2 --disable-build-servers -p:RestoreLockedMode=true`. Without build servers no process of it serves another build or is served by one, and every restore of it is a locked one.
- **What comes back** goes to a new folder of the scratch folder (`paths.scratch` of `.conclave/local.toml` or `.private/local.toml`, else the temporary folder): `build.log`, whole, and `program/`, the output of this build, copied under another name and renamed when it is whole. Whole means that `Heliograph.Console.exe`, `.dll`, `.deps.json`, `.runtimeconfig.json` and `Heliograph.Console.Core.dll` are there and not empty; anything less is exit 3. The tool prints both paths last.
- **Exit codes:** 0 built; 1 `dotnet` ended with any other code than 0, with its errors, at most 20 lines, on standard error; 2 refused before a build was started (Python older than 3.12, a tool that is missing or does not answer from WSL, no SDK 11); 3 anything that broke off after that (a copy, a full disk, a time limit, which it names, a missing program, a log that cannot be written). Each has one line on standard error that names the file or the program. The run's folder that cannot be removed, because another program holds a file in it, is a warning and changes no exit code.

**Build order:**

1. Lay out the solution. Done when: `console/Heliograph.Console.sln` holds `src/Heliograph.Console.Core` (net11.0) and `src/Heliograph.Console` (net11.0-windows, WPF), with shared settings in `console/Directory.Build.props`; §2 adds its two test projects.
2. Build it from WSL. Done when: `bosun run -- python3 tools/console_build.py` builds the whole solution in Release with at most 2 workers and exits as stated above.

- [x] Write `console/Directory.Build.props` with `Nullable` enable, `TreatWarningsAsErrors` true, `LangVersion` latest, `Deterministic` true and `RestorePackagesWithLockFile` true (requirements of this section), and `console/global.json` that asks for SDK 11.0.100 with `rollForward` `latestFeature`, so a newer 11.0 serves and a newer major alone does not. Done when: `ConsoleBuild.test_the_projects` reads the four settings, `UseWPF`, `UseWindowsForms` and the target of each project as `dotnet msbuild -getProperty` evaluates them, finds both projects in the solution, and `dotnet --version` in a folder whose `global.json` asks for SDK 12 is refused with exit 2; `ConsoleBuild.test_a_warning_fails_the_build` puts an unused variable into a copy of the sources and the tool exits 1 naming its file and code. Cheaper substitute: per-project settings that drift.
- [x] Create `console/src/Heliograph.Console.Core/Heliograph.Console.Core.csproj` targeting `net11.0`, which cannot use WPF. Done when: `ConsoleBuild.test_the_build` finds `Heliograph.Console.Core.dll` in the output, and `test_core_has_no_desktop` reads the target from the project and finds the desktop framework in no file that the build of the core wrote. Cheaper substitute: one WPF project for everything, which cannot be unit tested without WPF.
- [x] Create `console/src/Heliograph.Console/Heliograph.Console.csproj` targeting `net11.0-windows` with `UseWPF` and `UseWindowsForms` (for the tray icon), a reference to the core, `App.xaml` and an empty `Shell/MainWindow.xaml`, and the Heliograph icon from `brand/icon.ico`. No test shows the window. Done when: `ConsoleBuild.test_the_build` finds `Heliograph.Console.exe` as a program without a console, the bytes of the icon in it, the page of the window and the start page that `App.xaml` names in `Heliograph.Console.dll` (**corrected 2026-12-24:** an `App.xaml` without resources compiles to code and has no page), and the desktop framework 11.0 in its `runtimeconfig.json`. Cheaper substitute: none.
- [x] Commit `packages.lock.json` of each project and restore with `--locked-mode`, here and in every later section that adds a package. Done when: `ConsoleBuild.test_a_package_outside_the_lock_is_refused` adds a package to a copy of a project and the tool exits 1 with `NU1004`, with the lock file of the copy unchanged. Cheaper substitute: a restore that takes what it finds.
- [x] Write `tools/console_build.py` as stated above. Done when: `ConsoleBuild.test_the_build` runs it on a copy of the checkout and with a Windows folder that both have a space in their names, reads the two printed paths back, and finds no run folder left; a build that `dotnet` calls a success but that wrote no program is exit 3 (`test_a_success_without_a_program`, with a fake that writes nothing and one that leaves out one file). Cheaper substitute: building over the `\\wsl.localhost` share, which is slow and unreliable for restore.
- [x] Refuse and fail as stated above. Done when: `ConsoleBuild.test_refusals_and_failures` in `tests/test_console_build.py` makes each happen and compares exit code and line: no `powershell.exe`, no `wslpath`, no `dotnet.exe`, an older Python, settings that name no path, no SDK 11, a link among the sources or in their place (2 each); a Windows folder that cannot be written, a source that cannot be read, a scratch folder that cannot be written, and a copy back that fails half way, which leaves no `program/` (3 each); a run folder held open by another program (a warning, exit 0); a tree that outlives its limit, made with a limit of 0 (3); more than 20 errors (1, with 20 lines and the full log). Cheaper substitute: a Python traceback.
- [x] Write `tools/console_build.ps1` as stated above (global rule: a child never outlives its test). Done when: `ConsoleBuild.test_no_process_is_left` runs it with a fake `dotnet` that starts a child and writes both process ids, and in each of six cases finds neither id with its start time in Windows afterwards and the folder gone: the time limit (exit 3, naming it), an interrupt of the tool, the tool killed with signal 9, the script killed with `taskkill.exe` (there the folder may stay), a parent that ends with 0 while its child goes on, and the script killed before it let the `cmd.exe` go, where the fake never starts; `test_two_builds` ends one of two that overlap and the other goes on to its end. Cheaper substitute: `taskkill.exe` on the WSL interop process id, which can hit an unrelated Windows process or none.
- [x] Add `bin/` and `obj/` to `.gitignore`. Done when: `git check-ignore` names `console/src/Heliograph.Console/bin/x` and `obj/x`. Cheaper substitute: none.
- [x] Commit: `console: solution that builds on Windows from WSL`

**Test checkpoint:** `bosun run -- python3 tools/console_build.py` exits 0, and `bosun run -- python3 -m unittest tests.test_console_build` passes (the tool itself never asks for a place in the queue), failing when the script lets the job go and leaves the child.

> **Verified:** 2026-12-24 | §1 | 7504d1bf45e217db70c4f70bfd503c810dee2782
> **Review:** `docs/reviews/d02-t01-s1.json`

## 2. Console tests run from WSL

> **Started:** 2026-12-24T10:18Z

Every later section proves itself with the console's own tests, so the tool of §1 must run them on Windows with a filter and bring results and failure images back to WSL.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** As in §1, which this extends: the same run folder, job object, time limit and clean-up hold for the tests, so concurrent runs share nothing and a hanging test is ended with every process it started. Input origin: besides the sources, the filter that the caller types; it reaches `cmd.exe`, so any character outside letters, digits, space and `._~=!&|()*,+-` is refused before anything starts. Hostile or special filesystem objects: the results and images are read from the run's folder, which only this run's processes write; a link among them is refused as among the sources.

**Corrected 2026-12-24 (measured with SDK 11.0.101 and xunit.v3 4.0.4):** `dotnet test --logger trx` is the way of VSTest, which this SDK refuses for a project on the Microsoft Testing Platform. So `console/global.json` names that platform as the runner, the only test package is `xunit.v3`, and the results come from `--report-xunit-trx`. Measured exit codes of `dotnet test`: 0 all passed, 2 a test failed, 8 no test ran; a filter that matches in one project of two is 0.

- **The run:** after the build of §1, in the same job and under the same limit, for each test project, one after the other, `dotnet test --project <project> -c Release --no-build --no-progress --no-ansi --report-xunit-trx --results-directory ..\results\<Tests|Parity> [--filter "<expr>"]`; `--parity` runs the parity project only. **Corrected 2026-12-24 (round 1):** one call for the whole solution puts files without a project's name into one folder, so a missing file could not be told from a double one. The filter is the one of VSTest (`FullyQualifiedName~Name`, with `&`, `|`, `!` and brackets), which the platform reads. `console/tests/xunit.runner.json`, which both projects copy beside their program, sets `maxParallelThreads` to 2, so no more than two tests run at once.
- **What comes back** beside the program and `build.log`: `test.log`, whole, `results/` with the TRX files, and `parity-out/` when a test wrote into it. They come back whatever the tests said, a failed run first of all, and before the exit code is decided. A link among them is refused, with exit 3, and its target is not copied. The tests learn both folders from the environment: `HELIO_CONSOLE_DESIGN` is the copied `design/`, `HELIO_CONSOLE_PARITY_OUT` the folder for images.
- **What it prints:** one line for each failed test, at most 20, with its name; then `tests: <n> passed, <n> failed, <n> skipped`, added up from the TRX files; then the folder of the results. Exit codes are those of §1. 1: a failed test, a filter that matches none, and any other code than 0 from `dotnet test` (8, no test ran, counts when every project of the run says it), also when every TRX file says passed. 3: a run that `dotnet` calls a success whose results are not whole, which means one TRX file in the folder of each test project of the run, readable as XML, with counters that agree with the results in it, and none with a failure; the line names the file or what is missing. The same holds for results that cannot be copied.

**Build order:**

1. Add the test projects. Done when: `console/tests/Heliograph.Console.Tests` (xUnit v3, net11.0) and `console/tests/Heliograph.Console.Parity` (xUnit v3, net11.0-windows, WPF) build in the solution.
2. Run them. Done when: `bosun run -- python3 tools/console_build.py --test` exits 0 and prints `tests: 3 passed, 0 failed, 0 skipped`.

- [x] Name the runner in `console/global.json` and create `console/tests/Heliograph.Console.Tests/Heliograph.Console.Tests.csproj` with `xunit.v3`, its lock file and a reference to the core, with a first `SmokeTests.Core_builds` that loads the core. Done when: `ConsoleTests.test_the_tests` in `tests/test_console_build.py` finds it passed in the TRX files that came back. Cheaper substitute: none.
- [x] Create `console/tests/Heliograph.Console.Parity/Heliograph.Console.Parity.csproj` with `xunit.v3`, its lock file and a reference to the WPF project, and `Sta.Run`, which runs the body of a test on an STA thread of its own and hands on what it throws. Done when: `Parity.SmokeTests.Runs_on_sta` makes a WPF `Button` there and asserts `ApartmentState.STA`, and `ConsoleTests.test_a_failing_parity_test` puts a test into a copy that writes two images into nested folders and then fails an assertion inside `Sta.Run`: exit 1, its name and its message in the TRX file, both images byte for byte, `test.log` whole, and no run folder left. Cheaper substitute: a WPF test on the pool thread, which throws.
- [x] Add `--test`, `--parity` and `--filter` to `tools/console_build.py` and the second step to `tools/console_build.ps1`, as stated above. Done when: `ConsoleTests.test_the_tests` compares the printed counts with the TRX files; `test_a_failing_test` breaks `Core_builds` in a copy, gets exit 1 and its name and not the whole log; `test_mixed_results` runs 25 failing, 3 skipped and the passing tests, and compares the exact counts, the 20 names, the results folder and the whole log; `test_the_filter` runs one of the tests with `&` and brackets in the filter, gets exit 1 for one that matches none and exit 2, before anything starts, for one with `"` or `%`; `test_parity_alone` runs the parity project only; `test_two_at_once` has eight test classes in a copy of both projects write when each began and ended, and finds two at once and never three. Cheaper substitute: printing the whole log, which floods the terminal.
- [x] Believe a run only when its exit code and its results agree, as stated above. Done when: `ConsoleTests.test_results_that_are_not_whole`, with a fake `dotnet` that builds a program and writes what each case asks for, gets exit 1 for a code of 2 and for one of 134 with TRX files that say passed, and exit 3 with a line that names the cause for a success with one file missing, an empty one, a cut one, one that cannot be read, one that holds a failure, a full disk while the results are copied, a linked image and a linked folder, whose target is not copied; the run folder is gone each time. Cheaper substitute: the exit code alone, or the files alone.
- [x] End a hanging test like a hanging build. Done when: `ConsoleTests.test_a_hanging_test` puts a test that starts a child and sleeps into a copy, and the tool exits 3 at its limit with neither process left and no run folder. Cheaper substitute: the timeout of the test platform, which leaves the child.
- [x] Set `HELIO_CONSOLE_DESIGN` and `HELIO_CONSOLE_PARITY_OUT` for the tests, so that they find references without a relative climb. Done when: `Parity.SmokeTests.Finds_the_design` reads `console/states.json` through the first, and `ConsoleTests.test_a_failing_parity_test` gets the images that a test wrote into the second. Cheaper substitute: `../../../..` paths, which break in CI.
- [x] Name the console's build and test commands in the "This repository" list of `AGENTS.md` (`bosun run -- python3 tools/console_build.py --test`, `--parity` and `--filter`). Done when: `ConsoleTests.test_agents_know_the_commands` finds one line there with that command and all three options, and each of the three in the tool's own `--help`. Cheaper substitute: leaving agents to find the tool.
- [x] Commit: `console: unit and parity test projects run from WSL`

**Test checkpoint:** `bosun run -- python3 tools/console_build.py --test` exits 0 with three passing tests, and `bosun run -- python3 -m unittest tests.test_console_build` passes, failing when the exit code of `dotnet test` is not read and, apart from that, when the TRX files are not.

> **Verified:** 2026-12-24 | §2 | 5fe2868077dce69b86542e1efe5ef3f51cf7a783
> **Review:** `docs/reviews/d02-t01-s2.json`

## 3. Console build and tests in CI

The console is built and tested on every push, on the Windows runner the C program already uses.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no

**Build order:**

1. Add a job. Done when: `.github/workflows/build.yml` has a `console` job on `windows-latest` that sets up .NET 11 and runs `dotnet test console/Heliograph.Console.sln -c Release`.
2. Keep evidence. Done when: the job uploads the TRX results and any parity failure images as an artifact on failure.

- [ ] Add the `console` job with `actions/setup-dotnet` pinned to `11.0.x` and `HELIO_CONSOLE_DESIGN` set to the checkout's `design` folder and `HELIO_CONSOLE_HELIO` to the `helio.exe` that the job builds (§7), so that no test is skipped. Done when: the job is green on a push. Cheaper substitute: running only `build`, which never runs a parity test.
- [ ] Install Cascadia Code (OFL) from its GitHub release in a first step and check that `segoeui.ttf`, `seguisb.ttf` and `segoeuib.ttf` are present (Segoe UI ships with every Windows image), failing with the missing file named. Done when: the step passes on `windows-latest` and names the fonts in the job summary. Cheaper substitute: letting a missing font fail parity with an unclear diff, or skipping parity in CI.
- [ ] Run `python3 tools/console_tokens.py --check` in the job before the tests, since it calls `dotnet` itself and so passes the check of the build tool (§4). Done when: a run with one generated brush edited by hand is red at that step. Cheaper substitute: the tests in WPF, which see a wrong value and not a stale file.
- [ ] Upload `TestResults/` and `parity-out/` with `actions/upload-artifact` when the job fails. Done when: a deliberately failing run shows the artifact. Cheaper substitute: none.
- [ ] Commit: `ci: build and test the console`

**Test checkpoint:** `python3 scripts/ci_status.py` reports the `console` job green on the section's commit.

## 4. Theme dictionaries generated from the tokens

> **Started:** 2026-12-24T11:54Z

Every colour, font, size, space, radius and motion value that the console draws with comes from `design/tokens.json`; the XAML dictionaries are generated so they cannot drift.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: any with Python 3.12 for the generator; the proof in WPF runs through §2. Input origin: `design/tokens.json` of this checkout, which can be wrong but is not hostile; what the generator does not know is refused by name and never left out in silence. Concurrent writers: two generators write the same bytes, each through a temporary file of its own and `os.replace`; an interrupted one leaves whole files, of which some may be old, and `--check` says so. Hostile or special filesystem objects: outside, as in §1 for the sources.

**Corrected 2026-12-24 (tokens read whole):** the plan spoke of colours, type, sizes, spaces, radii and fonts. The file also holds motion values, a colour that differs by theme inside `shared` (`nav`), groups of colours (`nav-avatar`, `map-kind`), an opacity (`kind-chip-alpha`), and letter spacing, upper case and line height in the type styles. So each has a stated place:

- **Where:** `Tokens.Shared.xaml` holds what is the same in both themes. `Tokens.Light.xaml` and `Tokens.Dark.xaml` hold the same keys as each other, which are the colours of `color.light` and `color.dark` and each `shared` colour that has two values. A key in one theme only, or in shared and a theme, is refused.
- **Keys:** `Color.<name>` and `Brush.<name>` for a colour (`rgba(r,g,b,a)` as `#AARRGGBB`, the alpha rounded to the nearest of 255), `Color.<group>.<name>` for a group, `Opacity.<name>`, `Font.<name>`, `Text.<name>` for a style of `TextBlock` with family, size (pixels), weight and, where the token has one, a line height, `Space.<n>`, `Radius.<name>` (`CornerRadius`), `Size.<name>` and `Motion.<name>` (`sys:Double`). WPF has no property for letter spacing or case, so they are `Text.<name>.LetterSpacing` (pixels) and `Text.<name>.Case` for the control that draws them.
- **Type, worked out:** a style without `font` uses `font.ui`; the families stand in the order of the token, so the first that is installed is drawn. `line_height` and `letter_spacing_em` are parts of the font size, and what is generated is their product with it: `mono` is 12 with 1.6, so `LineHeight` 19.2; `caps` is 11 with 0.12, so `Text.caps.LetterSpacing` 1.32.
- **Not generated:** `schema_version`, `about` and `motion.reduced_motion`, which are words for people. Every other group, or a value of another form, ends the generator with exit 2 and the token's path, and writes nothing. So does a name that stands twice in one group of the JSON, at any depth, of which an ordinary reader keeps the last without a word.
- **Files that fail:** a tokens file that cannot be read, a generated file that is there and cannot be read (`--check`), and a folder, a temporary file, a write, a close or a replacement that fails (a full disk, a program of Windows that holds the file) are exit 3 with the file named. The files of the checkout stay whole, the temporary file goes, and running the generator again repairs it. A generated file that is missing is a difference, exit 1.
- **WPF on one thread (found 2026-12-24):** `Sta.Run` of §2 gave each test an STA thread of its own; 2 of 8 runs of the parity project then waited without end, with two threads in WPF's first use at once. `Sta` now has one STA thread for the process, and every body runs there, one at a time (`SmokeTests.Wpf_has_one_thread`); 40 of 40 runs end.
- **What is checked is what is built:** the build checks the checkout before it starts Windows, and then the copy in the run's folder before it lets the build go; a difference in either is exit 2.

**Build order:**

1. Generate. Done when: `python3 tools/console_tokens.py` writes the three files in `console/src/Heliograph.Console/Themes/Generated/` from `design/tokens.json`.
2. Guard. Done when: `python3 tools/console_tokens.py --check` exits 1 and names each token whose generated value differs, and `tools/console_build.py` refuses to build then.

- [x] Write `tools/console_tokens.py` as stated above, with a notice in each file that it is generated and by what. Done when: `ConsoleTokens.test_every_token_is_generated` in `tests/test_console_tokens.py` walks `design/tokens.json` itself, finds each value under its key exactly once with the expected text, and finds no key beside them; it fails when one colour, one size or one line height is dropped from the generator. Cheaper substitute: hand-written XAML.
- [x] Refuse what is not known. Done when: `ConsoleTokens.test_what_is_refused` gets exit 2, the token's path and unchanged files for a new group, a colour of another form, an rgba value out of range, a text where a number belongs, a key in one theme only, a key both in shared and in a theme, a style that names no font of the file, a file that is no JSON, and a name twice in the outermost group, in a style and in a colour group; the numbers of the two worked examples above are compared as written there. Cheaper substitute: leaving it out of the XAML.
- [x] Write through a temporary file and `os.replace`. Done when: `ConsoleTokens.test_atomic_write` breaks, one after the other, the making of the folder, the temporary file, the write, the close and the replacement of the second file, and each time finds the three files whole, no temporary file and exit 3 with the file named, and after it a run that repairs all three; a tokens file and, with `--check`, a generated file that may not be read are exit 3 too. Cheaper substitute: direct writes.
- [x] Add `--check`, which writes nothing, and call it in `tools/console_build.py` before anything starts. Done when: `ConsoleTokens.test_the_check` changes one token in a copy, edits one generated brush in another, takes one file away in a third and adds a line to one in a fourth, and gets exit 1 with the key or the file named each time; `ConsoleTokens.test_the_build_asks` gets exit 2 from the build of such a copy, with the same words and no run folder; `ConsoleBuild.test_the_copy_is_checked` changes a token between the first check and the copying, and gets exit 2 with the token named and no build started; the small checkouts of `tests/test_console_build.py` get the tokens and the generated files, and that whole module still passes. Cheaper substitute: a check that only a person runs.
- [x] Load the dictionaries in WPF. Done when: `Parity.TokenTests` loads Shared with Light and Shared with Dark on an STA thread, takes every key of both out, and compares its type and value with `design/tokens.json` as C# reads it: colours, brushes, opacity, fonts, spaces, radii, sizes, motion with its value below zero, letter spacing and case; each style is put on a `TextBlock` and read back from there; a key that no token stands for fails it. Cheaper substitute: XAML that was never parsed.
- [x] Commit: `console: theme dictionaries generated from design tokens`

**Test checkpoint:** `python3 -m unittest tests.test_console_tokens` passes, `python3 tools/console_tokens.py --check` exits 0, and `bosun run -- python3 tools/console_build.py --test` and `bosun run -- python3 -m unittest tests.test_console_build` pass; the check exits 1 after editing one generated brush by hand.

> **Verified:** 2026-12-24 | §4 | 50ac4b13795d5d090c2289ba98b94d476302a4d8
> **Review:** `docs/reviews/d02-t01-s4.json`

## 5. Settings file with atomic write and read-back

> **Started:** 2026-12-24T14:01Z

The console's own state (theme, watched folders, watch flag, selected lane, window placement) lives in one file that survives a crash.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: Windows; the store is plain .NET with no Windows call, and its tests run through §2. Input origin: `console.json`, which a person can edit and a crash or a full disk can cut short: any content is possible, and none may stop the console from starting. Concurrent writers: two consoles, or a console and a test, which take turns through a lock file beside it (`console.json.lock`, opened for one alone, waited for at most 2 s). Hostile or special filesystem objects: outside, since whoever can write in `%LOCALAPPDATA%\Heliograph` can also replace the console there.

**Corrected 2026-12-24 (read against the SPEC and the sections after it):**

- **First start:** the store does not call WSL. `WatchedFolders` is null while nobody has decided it, and the store's `Start(home)` fills it from the home that a function handed in gives (`FirstHome`: distribution and absolute path); D02 T03 §1 hands in the real one, which is the one D02 T03 §2 describes. If WSL gives no answer the list stays null and is asked for again at the next start; an empty list is the owner's own choice and stays empty.
- **Read-back:** the bytes of the temporary file are flushed to the disk and read back before the move, so a write that went wrong never replaces a whole file, and the file is read once more after the move, under the same lock. A failure before the move is `failed`, and the old file is whole. A failure after it, when the file cannot be read again or does not hold the saved bytes, is `unproven`: the old file is replaced, `Done` is false, and the next save tries again.
- **What went wrong is returned:** §7 comes after this section and needs nothing of it, so `Load` and `Save` return what happened (`SettingsNote`: fine, damaged, newer, unreadable, busy, failed, unproven, with the path and the reason) and never throw for a file. §7 writes each note that is not `fine` in its log, and §11 keeps the setting for the running window when a save is not `Done` and tries again at the next change.
- **A file that is there and cannot be read** (held, no right) is not damaged: defaults are used, nothing is moved, and `Save` refuses until a load has succeeded, since it would replace settings nobody has seen. The same holds after a load that found the lock taken: that the lock is free again does not permit a save, a load does. It holds before the first load too.
- **One hold for the whole step:** a load holds the lock while it reads, judges and moves a damaged file aside, and a save while it reads what is there and replaces it, so no console moves away what another has just written.
- **Limits:** a file over 1 MiB is damaged, and is not read whole to find that out; a save that would be larger is `failed`. `schema_version` is a whole number from 1. A folder is `windows` with a path of a drive or a share and no distribution, or `wsl` with a distribution and a path from `/`. The places of a window are finite numbers within 100000 of 0, and its width and height are from 1.
- **Damaged:** no JSON, no object, a name twice, or a value outside these limits. A list of values counts as damaged when one of them is. The file moves to `console.json.damaged`, over an older one, so that one is kept and they do not pile up. If the move fails, the note says so and `Save` refuses.
- **Newer:** a `schema_version` above 1 gives defaults for this run and `Save` refuses. It is looked at again under the lock at each save, since a newer console can have written meanwhile.
- **Unknown keys** of version 1 are read past and written back as they were, at the top, in the window placement and in each folder that is still watched, so an older build of the same version does not drop them.
- **Two consoles:** the last save wins as a whole; nothing is merged. A temporary file that a crash left behind is removed at the next save, which is safe under the lock.

**Build order:**

1. Model and store. Done when: `ConsoleSettings` and `SettingsStore` in `console/src/Heliograph.Console.Core/Settings/` load and save the file they are given, and `SettingsStore.Default` is `%LOCALAPPDATA%\Heliograph\console.json`.
2. Prove safety. Done when: a save writes a temporary file, reads it back, moves it over the old one and reads that; a damaged file loads defaults and is kept as `console.json.damaged`.

- [x] Define `ConsoleSettings` (`Theme` Light, Dark or System; `WatchedFolders` list of host, WSL distribution and absolute path, or null; `WatchNewFolders`; `SelectedLane`; `WindowPlacement` with left, top, width, height and maximized) with System, null and true as its defaults (SPEC "Themes", "Implementations page"). Done when: `SettingsTests.Defaults_match_the_contract` passes, and with a home of `/home/u` in the distribution `Ubuntu` the first start gives the one folder WSL, `Ubuntu`, `/home/u/impossible`; another start with another home still gives that folder; without a home it stays null and is asked for again; an empty list stays empty; and `SettingsStore.Default` is the path under the local application data of Windows, which no test writes to. Cheaper substitute: storing `~/impossible` unresolved, which another distribution reads differently.
- [x] Save under the lock: a uniquely named temporary file beside it (`console.json.<guid>.tmp`), flushed to the disk, read back and compared, then `File.Move(tmp, path, overwrite: true)`, which both creates the file on first save and replaces it after, then read once more. Done when: from an empty settings folder `SettingsTests.First_save_creates` and `SettingsTests.Save_reads_back` (every value of the model; a writer that spoils one byte is `failed` with the old file whole; a file that is changed or held after the move is `unproven`) pass; `SettingsTests.Interrupted_save_keeps_old_file` breaks the making of the temporary file, the write, the flush, the read-back and the move, and each time finds the old file whole, no temporary file, the note `failed`, and a save after it that works; a temporary file that a crash left goes at the next save, and other files in the folder stay; `SettingsTests.Two_at_once` saves 50 times from each of two stores on two threads and finds one whole file of one of them, no temporary file, and no save failed; `SettingsTests.A_held_lock_is_busy` gets `busy` after 2 s and before 4 s, and after a busy load finds a save refused until a load has worked; `SettingsTests.No_folder_no_settings` finds `unreadable` where the folder cannot be made. Cheaper substitute: `File.Replace`, which fails when the file does not exist yet, or `File.WriteAllText` on the real file.
- [x] Load a damaged file as defaults after moving it to `console.json.damaged`, with the note `damaged`. Done when: `SettingsTests.Damaged_file_is_kept_aside` passes for an empty file, cut JSON, a list, no version, a version that is a text, a theme nobody knows, a folder without a path, a WSL folder without a distribution, a placement with a text for its width, and bytes that are no UTF-8, a relative path, a bad folder among good ones, a width without end, and a file of 1 MiB and one byte, each found again byte for byte in the file beside it, and a save after it works; a second damaged file replaces the first. `SettingsTests.A_damaged_file_that_cannot_be_put_aside_stays` holds `console.json.damaged` open and finds the bytes in place, the reason returned, the save refused, and all of it right after the hold ends; `SettingsTests.Another_console_is_not_moved_away` lets a second store load and save between the reading and the moving of the first, and finds the settings of the second whole. Cheaper substitute: throwing on start, which locks the owner out.
- [x] Keep what is not ours: unknown keys of version 1, a newer file and one that cannot be read. Done when: `SettingsTests.Unknown_keys_are_kept` finds them with their values and types after another setting was saved, at the top, in a folder and in the placement, `SettingsTests.Newer_file_is_not_overwritten` finds the bytes unchanged after a load and a save, also when the newer file came after the load, and `SettingsTests.Unreadable_file_is_left_alone` finds a held file unchanged, in its place, and the save refused. Cheaper substitute: writing over a newer console's settings.
- [x] Commit: `console: settings with atomic save and read-back`

**Test checkpoint:** `bosun run -- python3 tools/console_build.py --test --filter SettingsTests` exits 0, and `Save_reads_back` fails when the read-back is removed and the writer corrupts the file.

> **Verified:** 2026-12-24 | §5 | 11e65cd65c81be1cb7ce22faf5a4f969cd87cb77
> **Review:** `docs/reviews/d02-t01-s5.json`

## 6. Theme service for Light, Dark and System

> **Started:** 2026-12-24T16:26Z

**Corrected 2026-12-24:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-24T14:59Z; its review chain is kept as `docs/reviews/02-console/D02-T01-s6-chain1.md`. The first plan review read a commit later than the one with the `Started:` line, with repairs of other parts between them. The second item also names the test from the registry to the drawn element, which the completion review asked for.

The theme is applied to the whole window at once, and System follows the Windows app mode while the console runs.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: Windows 10 1809 and later. Input origin: the registry value `AppsUseLightTheme` of this user, which can be missing, of another type or go away while it is watched, and `console.json` through §5. Concurrent writers: Windows changes the value at any moment and tells it on another thread; the owner changes the choice on the window's thread, where every change of the theme is made. Hostile or special filesystem objects: outside, as in §5.

**Corrected 2026-12-24 (read against §5, §11 and §12):**

- **One holder of the settings:** the theme, the placement (§11) and the folders (D02 T03 §1) each change one part of one file that is saved as a whole. `LiveSettings` in the core holds the settings of the running console. `Change` takes a function from the old settings to the new and applies it at once; the file is written after it, off the window's thread and one save at a time, since the store waits up to 2 s for another console. The task it returns tells what the store said. A choice holds for the run also when its save is not `Done`, and the next save writes it.
- **A file that could not be read at the start** (another console held it) must not block every later save, which §5 refuses until a load. The next save loads it again, puts the changes of this run on what it holds, saves that, and tells that the settings were read, so the theme that was kept is drawn.
- **Following Windows:** the source watches the registry key itself (`RegNotifyChangeKeyValue`), which Windows signals when a value is set. `SystemEvents` would need a hidden window and could be proved only by changing the owner's own theme; the watch is proved on a key of the test's own. The number 0 is dark; 1, any other number, another type and no value are light, which is what Windows draws then. A key that cannot be read keeps the last answer. While the key cannot be watched (it is missing at the start, was deleted, or refuses to be read) it is tried again every 2 s, so no restart is needed. What Windows told before a choice counts for nothing after it: the handler looks at the choice and the mode of that moment.
- **`ThemeMode` of WPF** puts dictionaries of its own into `Application.Resources`, so the service finds its own by reference and never by place, and sets Light or Dark, never System, which would follow Windows a second time.
- **At start:** `App.Begin` makes the settings, the theme and then the window, in place of `StartupUri`; `OnStartup` calls it with the real file, the real registry and the real window. At the end the console waits for the last save.
- **What became of a save** (after the second plan review): `LiveSettings.Storage` holds what stands in the file, as far as this run has read or written it, and the note of the last save when it failed; `Stored` tells that a save ended. Every save writes all of the settings, so any later save that works also keeps a theme that could not be kept before. `ThemeService.Unsaved` is that note when the owner chose a theme in this run that the file does not hold, and null otherwise, also when only another part could not be saved; it goes by the choice and the storage of that moment, so an older answer says nothing about a newer choice. Choosing the unsaved theme again saves it again and draws nothing.
- **At the end** `App.OnExit` stops following and waits for the last save, at most three waits for another console and 4 s for the disk. `Settle` returns null when the file holds everything, else the note of the save that failed, or one that says the save did not end in that time. `App.Left` keeps that note; §7 writes it in the log.
- **Two deadlines:** a change of a key that is watched is drawn within a second. A key that could not be watched is tried again after 2 s, so its mode is drawn within 3 s of the moment it can be read.

**Build order:**

1. Apply a theme. Done when: `ThemeService.Apply(ThemeChoice)` swaps the generated Light or Dark dictionary into `Application.Resources` and sets WPF's `ThemeMode` to match.
2. Follow Windows. Done when: with System, a change of `AppsUseLightTheme` swaps the dictionary within a second, or within 3 s when its key could not be watched before.

- [x] Write `LiveSettings` in `console/src/Heliograph.Console.Core/Settings/LiveSettings.cs` with `Current`, `Change`, `Reread` and `Settle`. Done when: `LiveSettingsTests.Parts_do_not_undo_each_other` changes two parts one after the other, one in the middle of the other, and from two threads 50 times each, and a fresh store finds both each time; `LiveSettingsTests.A_failed_save_keeps_the_choice` finds the new value in `Current`, the note returned, and both changes in the file after the next save that works; `LiveSettingsTests.A_change_does_not_wait_for_the_file` holds the lock, makes three changes in under 100 ms together, and after its release finds the last in a fresh store; `LiveSettingsTests.A_file_held_at_the_start_is_read_later` starts with the lock held, changes one part after its release, and a fresh store finds that part and the others as they were in the file, with `Reread` told once. Cheaper substitute: each part loading and saving the file for itself.
- [x] Write `ThemeService` in `console/src/Heliograph.Console/Themes/ThemeService.cs` with `Choice`, `Effective` (Light or Dark), `Apply` and `Changed`, with the shared dictionary put in once and the theme's one replaced. Done when: `ThemeTests.Apply_swaps_dictionary` (parity project, STA, a real `Application`) finds one element with a `DynamicResource` drawn in `color.dark.bg` and `color.light.bg` of the tokens by turns through ten changes, `ThemeMode` Dark and Light with it, one shared and one theme dictionary and a foreign one untouched at the end, and `Changed` raised once for each change of `Choice` or `Effective` and not for a choice that is there already. Cheaper substitute: per-control triggers on a theme flag.
- [x] Read the Windows app mode through an `IAppModeSource` with a registry implementation, `WindowsAppMode`, and a fixed one for tests. Done when: `ThemeTests.System_follows_app_mode` flips the fixed source from another thread and finds `Effective` and the brush flipped on the window's thread, and unchanged with Light or Dark chosen; `ThemeTests.A_choice_outlives_what_Windows_told_before` has a change of Windows wait behind the choice of Light, of Dark and of System, and finds the choice drawn each time; `ThemeTests.The_registry_is_read` finds dark for the number 0 alone, and light for 1, 2, the text `0`, no value and no key; `ThemeTests.The_registry_is_followed` uses a key of its own below `HKCU\Software`, removed after it, sees each change of the mode within a second, no event for a value that leaves the mode as it is, and none after `Dispose`; `ThemeTests.A_change_of_Windows_is_drawn_within_a_second` changes that key six times and finds the brush of an element of the window changed, seen within a second each time, a wait for the window's thread included; `ThemeTests.The_registry_is_found_again` starts without the key, makes, deletes and makes it again, then refuses to have it read at another start and allows it, and sees the mode of each within 5 s. Cheaper substitute: reading the registry once at start.
- [x] Save the choice through `LiveSettings` and apply the saved one at start before the window is made. Done when: `ThemeTests.Choice_is_kept` finds, for each of the three choices, a second start from the same file, with Windows in the other mode, with that choice and its brush, System at a first start, and no file written by a change of Windows; `ThemeTests.The_window_comes_after_the_theme` runs `App.Begin` of the real `App`, which has no `StartupUri`, with a kept Dark, and finds its brush at the moment the window is made; a damaged file starts with System and the note of §5. Cheaper substitute: applying after show, which flashes the wrong theme.
- [x] Tell what became of a save with `LiveSettings.Storage`, `LiveSettings.Stored` and `ThemeService.Unsaved`, part of what `Changed` tells. Done when: `ThemeTests.An_unsaved_choice_is_told_until_it_is_kept` chooses Dark with the settings file held and finds it drawn, `Unsaved` with the state `Busy` and `Changed` for it; after the release a change of the lane alone clears it with one more `Changed`, and the file holds Dark; a lane that could not be saved is no unsaved theme; and a save of Dark that fails after Light was chosen, which the file holds already, leaves none. Cheaper substitute: the task of `Apply` alone, which hears nothing of a later save.
- [x] Save an unsaved choice again when it is chosen again. Done when: `ThemeTests.An_unsaved_choice_can_be_chosen_again` finds the task of the second `Apply` done, the same dictionary object as before, `Changed` raised once, when `Unsaved` goes, and null from a third `Apply`. Cheaper substitute: a change of another setting.
- [x] Wait for the last save in `App.OnExit` and keep its note in `App.Left`. Done when: `ThemeTests.The_end_waits_for_the_last_save` chooses Dark while another console holds the file for 300 ms more, runs the real `OnExit`, and finds the save ended when that returns, `Left` null and Dark in a fresh store; with the file held on, `Left` has the state `Busy`; and `LiveSettingsTests.A_save_that_does_not_end_is_told` finds the note `Failed` with the time waited for a disk that does not answer. Cheaper substitute: a test that waits by itself.
- [x] Draw what a key says that was found again. Done when: `ThemeTests.A_key_that_comes_back_is_drawn_within_three_seconds` deletes the key and makes it again with the other mode, three times, 100 ms after the console has drawn light for the missing one, and finds the element drawn within 3 s each time. Cheaper substitute: the event alone.
- [x] Commit: `console: Light, Dark and System themes`

**Test checkpoint:** `bosun run -- python3 tools/console_build.py --test` exits 0 with `ThemeTests` and `LiveSettingsTests`, and `System_follows_app_mode` fails when the change event is not subscribed.

> **Verified:** 2026-12-24 | §6 | 860def05e395559723ecccb293ad6cfb2cb8d0ed
> **Review:** `docs/reviews/d02-t01-s6.json`

## 7. Helio runner with limits and exit mapping

> **Started:** 2026-12-24T16:52Z

Every read and action goes through `helio`, so one runner owns finding it, calling it, bounding it and reading its exit.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: Windows; the runner is plain .NET and runs the `helio.exe` of the Windows install and no other. Input origin: what the owner types (a subject, a text) and what other lanes wrote, which comes back in replies and lane names, so any character is possible and none may become an option or a second command. `helio.store` is written by the installer and can be missing, cut or replaced during an install. Concurrent writers: calls run side by side, two consoles write one log, and an install can replace `helio.exe` between two calls. Hostile or special filesystem objects: outside, as in §5; the folder is the user's own.

**Corrected 2026-12-24 (measured on the installed `helio.exe` and read against §5, §6, §8 and §10):**

- **The store** is helio's own matter: `helio.exe` reads the `helio.store` beside it, takes only one whole path with its line end, and says with exit 2 or 3 and a reason when that file is missing, cut or no store, and tries no other (measured). A second reader in the console could differ from it and name another store. So the runner names none, and clears `HELIO_AS`, `HELIO_SESSION`, `HELIO_STORE`, `HELIO_DEFAULT_STORE` and `HELIO_DEFAULT_STORE_HEX`, which would go before that file, and `CODEX_THREAD_ID`, `ANTIGRAVITY_CONVERSATION_ID` and `CLAUDE_CODE_SESSION_ID`, from which helio takes a session: a console that an agent started would act as that agent (corrected after the round). `HELIO_CACHE` stays.
- **The order of the arguments** is the command and its words, `--json`, `--as`, `--session`, and then `--` with the free text, since helio reads a subject such as `--store x` as an option otherwise. A word or text that holds a NUL is refused before the call: Windows cuts the command line there.
- **Not on the window's thread:** starting a program takes tens of milliseconds, so all of a call runs on the pool, and calls run beside each other.
- **Input and both outputs run at once,** or a helio that writes before it has read would wait for ever. Standard error is always read to its end and its first 64 Ki characters are kept. A reply over 64 Mi characters ends the program and gives `Failed`. A helio that refuses before it has read the body closes its input early: its reply counts.
- **How a call can fail to start:** no program, or one that goes between the look and the start, is `Missing`; one that Windows refuses or that is no program is `Failed` with the words of Windows. An install can replace it at any time, so nothing of it is remembered between calls. A caller who cancels gets the cancellation, before the start or after it, and the program is ended.
- **A failure beside a reply:** the exit decides. helio can print a good reply and then fail to write what belongs to it, and a damaged or held part of the store gives a reply with an error in it: the result has the failure and keeps the reply. Held is the reason `a store folder is held by another program; try again` with exit 3. helio starts no program of its own today; the tree is ended all the same.
- **The log** stands beside the settings file. Whoever writes a line has the file alone; others try again for up to 50 ms and then drop theirs. A log that cannot be written changes no result and holds up neither a call nor the end of the console. Each line has the state, the exit, the time, the words and the reason. A subject stands in it, the text of a message never. `LiveSettings.Stored` gets the note of the save, since a damaged file that was held at the start is told by a save that works.

**Build order:**

1. Find and call helio. Done when: `HelioRunner` finds the Windows install's `%LOCALAPPDATA%\Heliograph\helio.exe`, which knows the store of that install (`helio.store` beside it, written by `tools/win_install.py`), and runs it directly with an argument list, an optional identity (`--as`, `--session`), an optional body on standard input, and `--json`, from a neutral working folder without the variables of a session.
2. Bound and map. Done when: a call over 10 s is stopped with its whole process tree, and the JSON reply on standard output with exits 0, 1, 2 and 3 maps to `Ok`, `Nothing`, `Refused` and `Failed`, with the reply's `error` as the reason and the held-folder reason mapped to `Held`.

- [x] Write `HelioRunner`, `HelioCall`, `HelioInstall` and `HelioResult` in `console/src/Heliograph.Console.Core/Helio/` using `ProcessStartInfo.ArgumentList` with `CreateNoWindow` and redirected streams, never a shell (cmd.exe would read an argument's quotes and `&` as its own). Done when: `HelioRunnerTests.Arguments_round_trip` sends a subject holding `" & % ^ | < >`, one that is `--store x`, an empty one, one that ends in `\` and one with Afrikaans, Greek and an emoji, each with a body of 64 KiB, through a fake `helio.exe` (`console/tests/Heliograph.Console.FakeHelio`, which writes 256 KiB to each output, then echoes its arguments, input, folder and the names of its variables as JSON), and finds the exact list of arguments in the order above, the body, the neutral folder and `HELIO_CACHE` alone of the variables the test sets, and `tests/test_console_capture.py` finds every other variable that the engine reads among the cleared ones; `HelioRunnerTests.Text_is_no_option` sends the subject `--store x` through the real helio into a store of its own and reads that subject and the sender back; `HelioRunnerTests.A_nul_is_refused` finds no program started. Cheaper substitute: a shell string, which breaks on spaces and metacharacters.
- [x] Run a call off the caller's thread and beside others. Done when: `HelioRunnerTests.A_call_leaves_its_thread_at_once` holds two calls at the moment of their start until both callers have their task back and both starts were reached, with the caller a thread that has a `SynchronizationContext` and then waits without serving it. Cheaper substitute: a measured time, which a busy PC makes red.
- [x] Stop the tree on timeout with `Process.Kill(entireProcessTree: true)` and report `Failed("helio did not answer in 10 s")`. Done when: `HelioRunnerTests.Timeout_kills_tree` finds that reason with the limit of the test, no result before the limit and one within 5 s after it, and neither the fake nor its child 5 s later, for a fake that starts a child and sleeps at most 60 s, both holding the output open; `HelioRunnerTests.A_cancelled_call_ends` finds the cancellation and both gone, and no program started when it was cancelled before; and `HelioRunnerTests.A_reply_without_end_is_cut` finds its reason and the fake gone well before the time limit. Cheaper substitute: killing the direct child.
- [x] Map the exit and the JSON reply to a state. Done when: `HelioRunnerTests.Reply_envelope_maps` covers ok, nothing, refused, damaged and held using replies captured from the real helio (`tools/console_capture.py --refusals`), with the reply kept beside the damaged and the held one, and from the fake a good reply followed by exit 3 (`Failed` with the reply kept), a cut reply, no reply with and without words on standard error, and an unknown exit; and `HelioRunnerTests.An_early_refusal_counts` finds the refusal of a fake that ends without reading a body of 4 MiB. Cheaper substitute: reading standard error, where a `--json` refusal never is, or trusting the reply alone.
- [x] Write `tools/console_capture.py --refusals`, which makes a store of its own in the Windows folder for temporary files, brings the real `helio.exe` to each of the five endings and writes them to `console/tests/Heliograph.Console.Tests/Captured/refusals.json`. Done when: a run writes the five, and `tests/test_console_capture.py` finds that a set with a wrong exit, a held one in place of the damaged one, the other way round, an error where none belongs or none where one does is refused by name with exit 1, the old file whole and the temporary folder gone. Cheaper substitute: replies written by hand, or the exits alone, which are 3 for both held and damaged.
- [x] Call `version` with `--json` alone (no store, no identity), since `helio version` refuses every other option (D01 T02 §1). Done when: `HelioRunnerTests.Version_takes_json_alone` finds exactly `version --json` in the fake, and `HelioRunnerTests.The_real_version_is_read` reads `version` and `wiring` with exit 0 from the program that `HELIO_CONSOLE_HELIO` names to the test, else the installed one, and is reported as skipped without either; no code outside the tests reads that variable. Cheaper substitute: the store on every call, which makes every version read exit 2.
- [x] Report helio not found as `Missing` with the paths looked at, and one that does not start as `Failed`. Done when: `HelioRunnerTests.Missing_names_paths` finds `%LOCALAPPDATA%\Heliograph\helio.exe` as the default whatever stands in `PATH`, and with one runner `Missing` with the path, then `Ok` after a program is put there, `Missing` for one deleted at the moment of the start, and `Failed` for a file that is no program; and `HelioRunnerTests.A_cut_store_file_reaches_no_store` copies the real helio beside a `helio.store` without its line end, whose path is a real store, and finds `Failed` with the reason of helio. Cheaper substitute: an exception dialog.
- [x] Keep the last 200 calls (arguments without bodies, exit, time taken, reason) in a ring for diagnosis, written to `console.log` beside the settings file (`%LOCALAPPDATA%\Heliograph\console.log`) at most 1 MiB, rotated once. Done when: `HelioRunnerTests.Calls_are_logged_and_bounded` makes calls with a body that end well, refused, missing and out of time, and finds one line for each with its words, state, exit, time and reason and no word of the body, a line break in a subject written as `\n`, and the last 200 of 250 in their order; `HelioRunnerTests.Two_consoles_write_one_log` has two processes write 3,000 lines each with a low limit, and finds every line whole, those of each process in their order, two files at most and neither over the limit; and `HelioRunnerTests.A_log_that_cannot_be_written_changes_nothing` holds the file, and puts a folder in its place, and finds the result of a call unchanged, the line in the ring, the write over within a second, and lines again after the release. Cheaper substitute: unbounded logging.
- [x] Write each `SettingsNote` that is not `fine` (§5) in the same log, with its state, path and reason, from the start, from `LiveSettings.Stored` and from `App.Left` at the end (§6). Done when: `HelioRunnerTests.Settings_notes_are_logged` finds one line for a damaged file, one for a save that failed, exactly one for a damaged file that was held at the start and read by a save that works, and none for a save that worked; and `ThemeTests.A_lost_setting_stands_in_the_log` starts the real `App` with a damaged file, ends it with the file held, and finds the lines of the start, the save and the end in the log beside the settings, and the tests of §6 hold with the new event. Cheaper substitute: a setting that is lost without a trace.
- [x] Commit: `console: one bounded runner for every helio call`

**Test checkpoint:** `bosun run -- python3 tools/console_build.py --test` exits 0 with `HelioRunnerTests`, and `Timeout_kills_tree` fails when `entireProcessTree` is false.

> **Verified:** 2026-12-25 | §7 | 965e8dccfaa7981d7d756edd60e98b52e3458d9a
> **Review:** `docs/reviews/d02-t01-s7.json`

## 8. Readers of real helio JSON

> **Started:** 2026-12-24T17:33Z

The console's models are read from what helio really prints, proven against output captured from a real store.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: Windows; the readers are plain .NET, and the capture tool runs from WSL and calls `helio.exe`. Input origin: replies of the installed `helio.exe`, whose subjects, texts, paths and names other lanes wrote, so any character is possible; an older or newer helio can leave out a field, add one or change its kind. The runner of §7 bounds a reply at 64 Mi characters. Concurrent writers: none; a reader keeps nothing. Hostile or special filesystem objects: outside; the readers open no file, and the capture works in a new folder of its own.

**Corrected 2026-12-24 (measured on a scratch store with sessions, a silent taker, an overdue job, paths and an overlap):**

- **The capture is one file,** `reads.json`, with the arguments, the exit and the text of the reply of `version`, `lanes`, `log --all` and `feed`, in the form of the `refusals.json` of §7, which stays that section's. One file is replaced by one move, so a full disk, a held file or an end in the middle leaves the old capture whole, and the next run repairs what is left. `log --since` does not exist: `log --all` gives all and `feed` the changes.
- **`seen_by` and `unread_targets` stand in the log,** not in `lanes`: the broken form that the checkpoint names belongs to `Reads_captured_log`.
- **The names of the tests** are `HelioReaderTests`: `ReaderTests` is the message reader's in D02 T02 §12.
- **What the feed holds** is seven kinds: `post`, `step`, `landed`, `seen`, `silent`, `working` and `overlap`. A silent taker, a silent addressee, an overdue job and an overlap come only from sessions in folders with a `helio.conf` (`silent: 1`) and a wait of a minute, so the capture has two such folders and waits once for all.
- **What may be null** in a reply that ended well: `due`, `taker`, `closed_by`, `session` and `silent_target`, and `seen`, which is null in every message of the operator's log, since nobody reads it there: null is no reader, false is not seen. A reply without any lane, message or change ends with exit 1 and an empty list, which is a good reading of nothing; the feed's `next` stands in it too. `state`, `landed`, `steps`, `seen_by` and `unread_targets` are null only in a reply that failed (exit 3), which the refresh loop never reads. So a null there is refused, never read as an empty list, which would say that nothing is unread. A session that was never heard has an empty `last`, which is no time.
- **What is tolerated** is a field that the console does not know. A field that is missing, of another kind, twice in one object, a null in a list, an unknown kind, state or urgency, and a text that is no JSON are refused with the place in the reply (`$.messages[3].seen_by`) and the kind that belongs there, never with the text of a message. A refusal is a value with its reason, not an exception, since §10 shows it as stale.
- **The version** that the console knows is a constant beside the reader. A test compares it with `app.json`, so that a raise of the version is a look at the readers. An older helio is read; what it lacks is refused by name.

**Build order:**

1. Capture real output. Done when: `python3 tools/console_capture.py --reads` seeds a scratch store with a real `helio.exe` and writes `console/tests/Heliograph.Console.Tests/Captured/reads.json`.
2. Read it. Done when: `HelioReader.Version`, `Lanes`, `Log` and `Feed` in `console/src/Heliograph.Console.Core/Store/HelioReader.cs` read their replies of `reads.json` into `HelioVersion`, `LaneInfo`, `SessionInfo`, `MessageInfo`, `JobInfo`, `JobStep`, `ReaderTarget` and `Change` records.
3. Refuse what is wrong. Done when: every required field, taken out of its captured reply one at a time, is refused by its name.

- [x] Give `tools/console_capture.py` the choice `--reads`, which makes two folders with a `helio.conf` of one minute's silence, announces two sessions that work on one path, sends a request, a handoff, a heads-up, a finding and an answer, takes, lands and finishes a job, refuses one, withdraws one, takes and releases one, leaves one open past its due time, one with a silent taker and one for a session that falls silent, marks one seen by two sessions, waits until the minute is over, and saves the reply of `version`, `lanes`, `log --all` and `feed`. Done when: `python3 tools/console_capture.py --reads` exits 0 within two minutes and leaves no folder of its own. Cheaper substitute: hand-written JSON, which proves nothing about helio.
- [x] Check in `reads_wrong` of `tools/console_capture.py`, before anything is written, that each reply ended with 0 and has no `error`, and that together they hold all four job states, a withdrawn and a released job, a silent taker and a silent addressee, the landed commit, all five message kinds, all seven change kinds, an overdue and a silent job and a session on `windows`, and write nothing when one is missing. Done when: `tests/test_console_capture.py` finds each of them named when it is taken out of the kept capture, and a reply with another exit or an error beside its good records, with the old file as it was; a move that fails ends with the name of the file, leaves the old one and no other, and the next run writes it. Cheaper substitute: a capture that lost a case unseen.
- [x] Write the records in `console/src/Heliograph.Console.Core/Store/HelioRecords.cs` and `HelioReader` with `System.Text.Json` source generation, returning `Reading<T>` with the value or the reason. Done when: `HelioReaderTests.Reads_captured_version`, `Reads_captured_lanes` and `Reads_captured_log` pass on values of the capture, among them the sessions, their hosts and counts, `seen_by` with its two sessions, `unread_targets`, `urgency`, `due`, `silent` and `overdue`. Cheaper substitute: `dynamic` reads that fail late.
- [x] Give a request and a handoff their `JobInfo` (`state`, `taker`, `closed_by`, `withdrawn`, `session`, `landed`, `steps`) and every other kind none. Done when: `HelioReaderTests.Reads_job_states` finds open, taken, done, refused, the landed commit, a withdrawn job among the refused, a chain of sent, taken, landed and done and one of sent, taken and released, each with its lanes and sessions, and no `JobInfo` for a heads-up; a job without `steps` is refused by that name. Cheaper substitute: subject and body only.
- [x] Read each change of the feed with its identity, its time in microseconds and the record of its kind, and the cursor `next`. Done when: `HelioReaderTests.Reads_feed_changes` finds every kind by its identity with its own fields, both silences by their `target`, the exact microseconds and the exact `next` of the capture; `HelioReaderTests.A_cursor_is_whole` refuses a `next` that is missing, negative, a fraction or over 64 bits, and `HelioReaderTests.Nothing_is_a_good_reading` reads empty lists and keeps the cursor. Cheaper substitute: a change as raw JSON, which fails in a view.
- [x] Refuse a reply that is not what the reader knows, with the place in it. Done when: `HelioReaderTests.What_is_missing_is_named` takes each required field out of each captured reply in turn and finds it in the reason with the place of its record, and `HelioReaderTests.What_is_wrong_is_refused` covers null, another kind of value, a field twice, a null in a list, an unknown kind, state, urgency and change, an empty reply, a cut one and one that is a list; the same fault in two records names the right one; no reason holds the text of a message; a field nobody knows changes nothing. Cheaper substitute: defaults such as 0 unread for what is missing.
- [x] Say of a newer helio `helio <v> is newer than this console` in the reason and refuse a version that is no version. Done when: `HelioReaderTests.Newer_helio_is_reported` passes for a newer first, second and third number, `0.0.10` against `0.0.9` among them, with exactly that reason, an older one is read, `1.2`, `1.2.x` and an empty one are refused, and `tests/test_console_capture.py` finds the known version equal to that of `app.json`. Cheaper substitute: none.
- [x] Read a store that the real `helio.exe` made in the test. Done when: `HelioReaderTests.Reads_the_real_helio` sends a job through `HelioRunner`, with quotes, a backslash, lines and letters beyond ASCII in its subject and text, and finds its id, subject, text, sender and addressee in the log and in the change of that identity, and one open job at the addressee's lane, so a change of helio's replies fails here and not in the owner's window. Cheaper substitute: the captured files alone, which grow old.
- [x] Commit: `console: models read from real helio output`

**Test checkpoint:** `python3 -m unittest tests.test_console_capture` and `python3 tools/console_build.py --test --filter HelioReaderTests` exit 0 with nothing skipped, and `Reads_captured_log` fails when `seen_by` is read from the wrong key.

> **Verified:** 2026-12-25 | §8 | 0673800a528a09363672594875f8f1c643aecbf4
> **Review:** `docs/reviews/d02-t01-s8.json`

## 9. Fixture data source with a fixed clock

> **Started:** 2026-12-24T17:50Z

The parity tests must draw exactly the design's data; a fixture source reads `design/console/fixture.json` behind the same interface the live source implements.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no
**Threat model:** Platforms: Windows; the sources are plain .NET. Input origin: the live source gets the replies of helio through §7 and §8, with any text of other lanes in them; the fixture is built into the program from the repository's own file, so no other file can be read in its place. The one argument is `--demo`, which whoever starts the console gives. Concurrent writers: an install or a lane can change the store between the calls of one read, and calls of one source run side by side. Hostile or special filesystem objects: none; no path is opened.

**Corrected 2026-12-24 (read against `design/console/fixture.json`, §8, §10, §11 and D02 T02 and T03):**

- **The clock** is .NET's `TimeProvider`, which gives the time, the zone and the timers of §10 in one and needs no interface of ours; `FixedClock` is one that stands still. The live clock is `TimeProvider.System`.
- **A source answers** with a `Reading<T>` of §8, which gets the `HelioState` of the call: §10 tells a held folder from other failures. It gives the whole snapshot (version, lanes, log), the lanes alone and the changes since a cursor, which is all that §10 asks for. `version` is read first, and a newer helio ends the read there; `lanes` and the log then run side by side. An empty store is a good reading. One call that fails makes the whole snapshot fail, with its state and a reason that names the call (`helio lanes: ...`); what the other one gave is not handed on, and a good reply with a failing exit is a failure (§7).
- **The place of the store** is known to helio alone (§7), and no reply gives it. D01 T02 §26 adds it to `lanes`, and §10, which watches that folder, reads it from there. The fixture has its own, beside the time of its last good read: 13:03, a minute before its clock.
- **What the fixture says otherwise than helio:** a job `silent` is a taken job whose taker is silent, and its last line (`SILENT since 10:52`) is a change of the feed, not a step; `Landed 4be19a2` is a step with a commit; times are SAST without a date; a time without seconds gets those of its `send` line. `f02c11` is unread by its sender although it is closed, which helio never says: the fixture keeps it, since the design counts it. `toLabel` of `17be6d` names the path that it was sent to, which helio resolves and does not keep: the source gives the lane, as the live one does, and D02 T02 §8 settles the label.
- **The counts of a lane** come from the messages of the fixture (`unreadBy`, `urgency`, `state`, `alertFor`), as helio counts them from its marks.
- **The held line of the log** is an event of the console itself (§10), which the source gives beside the snapshot.
- **Folders, implementations and the last scan** have no records before D02 T03 §3, which adds them to this source.
- **In the demo** the console makes no runner, so nothing that is pressed there can reach the real store.

**Build order:**

1. Define the source. Done when: `IStoreSource` has a live implementation over the runner and a fixture implementation, and both give the same records.
2. Read the fixture. Done when: `FixtureSource` gives lanes, messages, changes, the held event and the store's path of the fixture, and `FixedClock` reads 13:04 SAST on 2026-11-30.
3. Label it. Done when: `--demo` is the only way to it in the program, and the window says so.

- [x] Write `IStoreSource` and `StoreSnapshot` in `console/src/Heliograph.Console.Core/Store/IStoreSource.cs` and `HelioSource` over `HelioRunner` in `HelioSource.cs`, and give `Reading<T>` its `HelioState`. Done when: `SourceTests.Live_source_reads_all` reads a store that the real `helio.exe` made, and `SourceTests.Failures_keep_their_state` finds held, damaged, refused, missing and a reply that cannot be read each with its state and a reason that names the call, once with the lanes failing and once with the log, no snapshot in any of them, a good reply with exit 3 refused, an empty store read, and no call after a newer version. Cheaper substitute: view models calling the runner.
- [x] Write `FixedClock` in `console/src/Heliograph.Console.Core/Store/FixedClock.cs`. Done when: `FixtureTests.Clock_stands_at_the_design` finds the fixture's last good read at 13:03 and reads 2026-11-30 13:04 with +02:00 as the local time, twice the same, on a PC of any zone. Cheaper substitute: `DateTime.Now` in a view.
- [x] Write `FixtureSource` in `console/src/Heliograph.Console.Core/Store/FixtureSource.cs` with the fixture as a resource of the program, mapping lanes and messages (`unreadBy` to `unread_targets`, and its complement over the lanes of the message to `seen_by`). Done when: `FixtureTests.Counts_match_design` finds apps 2, main 2 (one NOW), owner 3, plans 1, brand 1 and neon-a 0 unread and the silent job at brand and owner, and reads the same badges out of `design/console/reference/messages-light.json`; and `FixtureTests.Reader_marks_match_design` finds the names in `seen_by` and `unread_targets` of the message to all (nobody, all four), of the taken handoff (apps, nobody) and of the refused job (plans, its sender main). Cheaper substitute: a second hand-made sample.
- [x] Map the chains to steps and the `working`, `overlap`, `silent` and `held` lines of the log to changes and the held event. Done when: `FixtureTests.Every_log_line_has_its_record` finds each of the 18 lines in a message, a step, a change or the held event, at its second, and `FixtureTests.Chains_match_design` reads the lane, session, kind and second of each step of the four steps of `5d3b18` with the commit, the two of the silent job, the two of the refused one, and the silence of `c8f0a2` at 12:52:00 with its lane and session. A message without a chain has the second of its `send` line, and the silent job, which has no such line, that of its chain. Cheaper substitute: the text of the log lines alone.
- [x] Answer `Changes(since)` of the fixture as helio does. Done when: `FixtureTests.Changes_are_newer_than_the_cursor` gets the silence, the overlap and the paths in this order from 0, the last two after the time of the first, the last one a microsecond before it, and none after it; `next` is the time of the newest one less 120 seconds, also where that is before `since`, and `since` itself where nothing is given. Cheaper substitute: all of them each time, which draws a beam for ever.
- [x] Start with the fixture on `--demo` alone in `App.OnStartup`, with `Sample data` in the title of the window until §11 has its own strip. Done when: `FixtureTests.Demo_is_labelled` starts the console with a program folder that has no helio, finds the fixture as the source, its clock as the console's, `Sample data` in the title and no runner, also with `--demo` twice or beside another argument, and with no argument or another one alone the live source, the clock of the system, the plain title and a runner. Cheaper substitute: a hidden switch.
- [x] Commit: `console: fixture source with the design's data and clock`

**Test checkpoint:** `python3 tools/console_build.py --test` exits 0 with nothing skipped, and `Counts_match_design` fails when seen marks are not applied.

> **Verified:** 2026-12-25 | §9 | 52d378759c0964260aa5926e5b6fc79a2703f3ae
> **Review:** `docs/reviews/d02-t01-s9.json`

## 10. Store refresh loop and freshness

What the console shows must stay true: the watcher is a hint, the 2 s poll and the 60 s full read are the truth, and a failed read shows as stale.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no

**Build order:**

1. Loop. Done when: `RefreshLoop` reads `version`, `lanes` and the operator `log --all` at start, then every 2 s `feed --since <cursor>` (the reply's `next`, plus `lanes` on local/NTFS stores or on watcher/feed-lane-change/60 s ticks over WSL2 9p), every 60 s everything, and 250 ms after a store watcher event.
2. Freshness. Done when: `Freshness` is `Ok(checked at)` after a good read and `Stale(since)` after any failed one, until a good read.

- [ ] Write `RefreshLoop` in `console/src/Heliograph.Console.Core/Refresh/` with an injectable timer and clock, upserting each feed change into the snapshot by its identity (a repeated change replaces, never duplicates) and replacing the snapshot whole on a full read. Done when: `RefreshTests.Feed_upserts_by_identity_and_full_replaces` passes with a scripted runner that repeats a change, delivers a late post and a seen mark on an old message. Cheaper substitute: appending changes, or counting from events in the console.
- [ ] Take as the first cursor the time before the first snapshot was begun, less the 120 seconds that helio gives again, and never one that is later. Done when: `RefreshTests.Nothing_is_lost_at_the_start` sends a message while the first snapshot is read, after its lanes and before its log and the other way round, and finds it in the counts and the messages after the next tick. Cheaper substitute: a first cursor of the end of the read, which loses what came during it.
- [ ] Read `store` of `helio lanes` (D01 T02 §26) into the snapshot, and take from it the folder to watch and whether it lies in WSL. Done when: `RefreshTests.Store_comes_from_helio` finds the watched folder and the pace of `lanes` following the reply, for a local and a `\\wsl.localhost` store. Cheaper substitute: a second reader of `helio.store`, which could name another store.
- [ ] Debounce watcher events (250 ms) and never let a watcher event replace the 2 s poll. Done when: `RefreshTests.Watcher_is_a_hint` sees one read for ten events and still polls with no events. Cheaper substitute: watcher only.
- [ ] Mark stale on `Failed`, `Held`, `Missing` or a reader refusal, keeping the last snapshot and its time, and record each `Held` as a console `held` event for the log. Expose one `Freshness` every view binds its counts to; before the first good read it is `Waiting`. Done when: `RefreshTests.Failure_marks_stale_and_keeps_snapshot`, `RefreshTests.First_read_failure_is_waiting` and `RefreshTests.Recovery_clears_stale` pass. Cheaper substitute: clearing the screen, or showing old numbers as fresh.
- [ ] Never run two reads at once; a tick during a read is skipped. Done when: `RefreshTests.No_overlapping_reads` passes with a slow scripted runner. Cheaper substitute: none.
- [ ] Keep Windows 2 s refresh under 600 ms on WSL2 9p stores (where full-store `lanes` hits a ~1.8 to 2.2 s 9p read floor on ~255 unique live files while `feed` takes ~163 ms) by running `feed` on 2 s ticks and refreshing `lanes` on 60 s full reads, watcher ticks, or when a `feed` change touches lane state. Done when: `RefreshTests` proves 2 s ticks stay under 600 ms on WSL2 9p paths AND includes a missed-watcher test verifying both 2 s poll latency and that a session announcement or liveness expiry without a watcher event becomes visible on the next 60 s full refresh. Cheaper substitute: running full `lanes` on every 2 s tick over 9p or omitting the missed-watcher freshness test.
- [ ] Measure what a full read costs the console at the largest reply that `HelioReader` accepts: its time and its peak memory in the process of the console, beside `jq --stream` on the same reply. Done when: all four numbers stand in the section's review record, and a full read keeps the window's thread free (`RefreshTests.A_large_reply_blocks_nobody`); reading as a stream becomes a section of its own only if the numbers ask for it. Cheaper substitute: a stream reader written on suspicion.
- [ ] Commit: `console: refresh loop that stays true and shows when stale`

**Test checkpoint:** `python3 tools/console_build.py --test --filter RefreshTests` exits 0, and `Failure_marks_stale_and_keeps_snapshot` fails when a failure leaves Freshness Ok.

## 11. Window shell and navigation frame

The window: own title strip with breadcrumb and window buttons, the navy navigation with header and store card, the content area and the status bar, per page.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-dark.png`, `impl-light.png` and their JSON (elements `nav`, `nav.store`, `status`), `design/SPEC.md` "Units, fonts and window" and "Shell"
**Job:** The owner opens the console and sees where they are (page, lane) and whether the store was read.
**Treatment:** WPF with `WindowChrome`, the generated token dictionaries, Segoe UI Variable Text and Cascadia Code, no third-party controls.
**Chrome:** The console window only: own title strip 40 high, Minimize, Maximize and Close 46 by 40, system caption behaviour kept.

**Build order:**

1. Draw the frame. Done when: `MainWindow` hosts `NavPane` (272 to 300 wide), `TitleStrip`, the page area and, on Messages, `StatusBar`, laid out as the reference boxes.
2. Behave like a window. Done when: drag, double click to maximize, snap layouts on Maximize hover, and the saved placement restore work.

- [ ] Set `WindowChrome` on `console/src/Heliograph.Console/Shell/MainWindow.xaml` with `CaptionHeight` 40 and the three buttons marked `WindowChrome.IsHitTestVisibleInChrome`, and answer `WM_NCHITTEST` through `ShellHitTest.Answer(point)`: `HTMAXBUTTON` over Maximize, `HTCAPTION` over the strip's empty part, `HTCLIENT` over controls. Done when: `ShellTests.Hit_test_answers` checks points over each part with no window shown and no input. Cheaper substitute: `WindowStyle=None` with a drag handler, which loses snap layouts.
- [ ] Switch pages with `Implementations` and `Messages` in the navigation through `NavigateCommand`, keeping each page's selection and starting a scan on the first visit to Implementations. Done when: `ShellTests.Navigation_round_trip` invokes both items through their peers from the application root and finds the lane selection kept and one scan started. Cheaper substitute: two separate windows.
- [ ] Build `Shell/NavPane.xaml` with the header (mark from `brand/icon/icon-24.svg` converted to a XAML `DrawingImage`, `Heliograph`, `Console`) and the store card bound to Freshness (`Store OK, checked <time>` or `Stale since <time>, retrying`), with AutomationIds `nav` and `nav.store`. Done when: `ShellTests.Shell_boxes_match_reference` arranges the shell at 1440 by 940 and finds `nav`, `nav.store` and `status` within 2 px of `design/console/reference/messages-light.json`. Cheaper substitute: a PNG of the mark, which blurs at 125%.
- [ ] Build `Shell/TitleStrip.xaml` with the breadcrumb (`Console / <lane>` with the lane in the code font), the window buttons and, in the demo of §9, `Sample data` beside the breadcrumb. Done when: the breadcrumb text equals the reference, and `Sample data` stands in the strip with `--demo` and nowhere without it. Cheaper substitute: the system title bar.
- [ ] Build `Shell/StatusBar.xaml` (`status`) with `Latest` and the newest log line, and `Tray: <n> unread, <m> NOW`, bound to the snapshot. Done when: its box and text match `messages-light.json`. Cheaper substitute: none.
- [ ] Enforce the 1100 by 720 minimum and restore the saved placement on a visible monitor. Done when: `ShellTests.Placement_off_screen_is_reset` passes. Cheaper substitute: none.
- [ ] Save the placement through the `LiveSettings` of `App.Begin` (§6), never a store of its own, when the window closes: its normal bounds, also while it is maximized, and whether it is. Done when: `ShellTests.Placement_is_kept` closes and opens with a store of its own each time and finds the same bounds and state and a theme chosen in the same run, and a save that is not `Done` is logged and does not stop the closing. Cheaper substitute: restoring what nothing ever saved.
- [ ] Commit: `console: window shell, navigation frame and status bar`

**Test checkpoint:** `python3 tools/console_build.py --parity --filter ShellTests` exits 0, and `Shell_boxes_match_reference` fails when the navigation is 280 wide.

## 12. Theme switch in the title strip

The Light, Dark and System switch on every page, with the note that says what System follows.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-dark.png`, `messages-system-dark.png` (elements `title.theme`, `title.theme.light`, `title.theme.dark`, `title.theme.system`), `design/SPEC.md` "Themes"
**Job:** The owner picks how the console looks, or lets it follow Windows.
**Treatment:** A segmented group of three `RadioButton`s styled from the tokens, sun, moon and monitor icons as `Path` geometry taken from the source.
**Chrome:** In the title strip, left of the window buttons; the note `Following Windows: light` or `dark` beside it only for System.

**Build order:**

1. Draw. Done when: the group matches the reference boxes, the pressed one filled `primary` with `on-primary` text.
2. Act. Done when: choosing one applies it through `ThemeService` at once and keeps it.

- [ ] Build `Shell/ThemeSwitch.xaml` with AutomationIds `title.theme.light`, `title.theme.dark`, `title.theme.system`, icons copied from the `ICON` paths of `design/console/source/Console.dc.html`. Done when: the boxes are within 2 px of `messages-light.json`. Cheaper substitute: a ComboBox.
- [ ] Bind the note to `ThemeService.Choice` and `Effective`. Done when: it reads `Following Windows: dark` in `messages-system-dark` and is empty in `messages-dark`. Cheaper substitute: always showing the note.
- [ ] Expose Toggle on each button's AutomationPeer so the harness can press it without input. Done when: `ThemeSwitchTests.Toggle_pattern_applies_theme` passes. Cheaper substitute: a click handler only.
- [ ] Say when a choice could not be kept, in the place of the note, from `ThemeService.Unsaved` (§6), and save it again when its button is pressed again. Done when: `ThemeSwitchTests.An_unsaved_choice_is_told` holds the settings file, chooses Dark, finds it drawn and `Dark is not saved yet` with the reason in its tooltip, and finds the text gone after the next save that works. Cheaper substitute: a line in the log alone.
- [ ] Name the group and its buttons for a screen reader and let the arrow keys move the choice. Done when: `ThemeSwitchTests.Keyboard_and_names` finds through UI Automation the names `Theme`, `Light`, `Dark` and `System`, one selected, the note as the help text of System, and the selection moved by the pattern in the order of the arrows. Cheaper substitute: icons without names.
- [ ] Commit: `console: Light, Dark and System switch`

**Test checkpoint:** `python3 tools/console_build.py --test --filter ThemeSwitchTests` exits 0, and fails when the Toggle pattern does not call `ThemeService.Apply`.

## 13. Off-screen parity harness

The harness renders a page's root element off screen with the fixture, reaches a state by invoking named elements through UI Automation, and compares geometry, style, text and pixels with the reference, as `design/SPEC.md` "Visual parity tests" says, without ever showing a window or taking input.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no

**Build order:**

1. Render. Done when: `ParityRenderer.Render(page, state)` builds the page's root `UserControl` with `FixtureSource` and `FixedClock`, sets the theme and app mode of the state, applies its actions, freezes beams, and returns a 96 DPI `RenderTargetBitmap` of the reference size.
2. Compare. Done when: `ParityComparer.Compare(render, reference)` returns every failing element with its reason, and writes render, reference and difference images to `parity-out/<state>/` on failure.

- [ ] Write `ParityRenderer` in `console/tests/Heliograph.Console.Parity/Harness/`: `Measure` and `Arrange` the root at the viewport, then at its desired height for full-page states, with no `Window` and no `Show`. Done when: `HarnessTests.Never_creates_a_window` asserts `Application.Current.Windows.Count == 0` after a render. Cheaper substitute: a hidden shown window, which can take focus.
- [ ] Apply actions by AutomationId: find the element, get its AutomationPeer, and call `IInvokeProvider.Invoke`, `IToggleProvider.Toggle` or `ISelectionItemProvider.Select`, then run the dispatcher to idle. Done when: `HarnessTests.Actions_use_patterns_not_input` passes and the harness references no `Mouse`, `Keyboard` or `SendInput` (asserted by a source scan in the test). Cheaper substitute: raising Click events, which skips commands' CanExecute.
- [ ] Read each reference element by AutomationId and compare its bounds (`TransformToAncestor`) within 2 px. Done when: `HarnessTests.Geometry_off_by_three_fails` fails a control moved 3 px and passes one moved 2 px. Cheaper substitute: whole-image diff only.
- [ ] Compare background, foreground and border colours within 6 per channel, and font size and weight exactly and family against the reference's `fonts_used` (Segoe UI, Segoe UI Semibold, Cascadia Code), reading them from the element and the `TextBlock`s inside it. Done when: `HarnessTests.Wrong_brush_fails` and `HarnessTests.Fallback_font_fails` pass. Cheaper substitute: comparing declared family names, which a fallback passes.
- [ ] Compare whole text after joining whitespace, and pixels: per element box at most 3% over 24 per channel, whole image at most 2%. Done when: `HarnessTests.Pixel_thresholds` passes on synthetic images at and over each limit. Cheaper substitute: an exact pixel match, which fails on glyph edges between engines.
- [ ] Calibrate the pixel limits once on real controls: render `nav.lane.apps`, `reader.answer`, `reader.body` and `list.row.3be7a0` from `messages-light` in WPF, measure their differing-pixel share against the reference, and keep the SPEC limits if every one passes with margin, else record new limits with the measurements under "Visual parity tests" in `design/SPEC.md` in this section's commit. Done when: the measurements are in the section's run notes and `HarnessTests.Calibrated_controls_pass` passes. Cheaper substitute: limits chosen on synthetic images only.
- [ ] Freeze beams and animations by `Timeline.DesiredFrameRate` and the map's `Animate` false, drawing each beam at the start of its line (SPEC "Signal map"). Done when: two renders of one state are pixel identical. Cheaper substitute: waiting for an animation frame.
- [ ] Add `ShellParityTests` comparing the shell elements (`nav`, `nav.store`, `status`, `title.theme.*`) of `messages-light`, `messages-dark` and `impl-light`. Done when: they pass, and fail when the navigation brush is the light `surface`. Cheaper substitute: none.
- [ ] Commit: `console: off-screen parity harness`

**Test checkpoint:** `python3 tools/console_build.py --parity --filter HarnessTests` exits 0, and `Never_creates_a_window` fails when the renderer calls `Show`.

## 14. Console install and Start menu shortcut

The console installs beside the Windows helio, from the same installer, and can be removed.

**Phase:** 6
**Needs:** dotnet-windows
**Surface:** no

**Build order:**

1. Publish. Done when: `python3 tools/console_build.py --publish` produces a framework-dependent `Heliograph.Console.exe` folder on the Windows disk.
2. Install and remove. Done when: `python3 tools/install.py --console` copies it to `%LOCALAPPDATA%\Heliograph\console\`, adds a Start menu shortcut named `Heliograph Console`, and `--console --remove` removes both.

- [ ] Add `--publish` to `tools/console_build.py` running `dotnet.exe publish -c Release` for the WPF project. Done when: the folder holds the exe and its dlls. Cheaper substitute: copying `bin/Release`.
- [ ] Add `--console` and `--console --remove` to `tools/install.py`, keeping the previous console folder as `console.previous` for `--back`. Done when: `InstallConsole.test_install_and_remove` in `tests/test_install.py` passes with a fake publish folder. Cheaper substitute: no way back.
- [ ] Create the shortcut with the existing Windows shortcut helper used by `.conclave/launchers.json` (`scripts/lib/launchers.py`), never starting the console during the test (`CREATE_NO_WINDOW` on every console child). Done when: the test finds the `.lnk` and no process was started. Cheaper substitute: starting the app to check it, which opens a window.
- [ ] Add the console to the phase install (`python3 tools/install.py --phase <n>`) for phases 5 and 6. Done when: `--phase 5 --status` lists the console. Cheaper substitute: a separate manual step.
- [ ] Give the console's own shortcut a task `Open with sample data` on its right-click list, as a `JumpTask` with `--demo` in `console/src/Heliograph.Console/App.xaml`, and say so in `README.md`. Done when: a parity test finds that one task with its name and argument, never written to the desktop by the test, and `DocsMatchProgram` finds it in the README. Cheaper substitute: a second shortcut in the Start menu, which puts sample data a slip away from the real one, or the README alone, which leaves a command to type.
- [ ] Commit: `install: the console beside helio, with a Start menu shortcut`

**Test checkpoint:** `python3 -m unittest tests.test_install` passes, and `InstallConsole.test_install_and_remove` fails when `--remove` leaves the shortcut.

## 15. Operator check of drag, snap and tray

What needs a person's hands is checked by the operator once, on the installed console, because no unattended run may move the mouse or send a key.

**Phase:** 99
**Needs:** operator
**Surface:** yes
**Fidelity:** `design/SPEC.md` "Units, fonts and window" and "Shell"
**Job:** Confirm the window behaves like any Windows window and the tray works.
**Treatment:** The installed console, by hand.
**Chrome:** The console window and the notification area.

**Build order:**

1. Check by hand. Done when: the operator drags the window by its title strip, double-clicks it to maximize, opens snap layouts by hovering Maximize, and closes to the tray and quits from it.
2. Record. Done when: the result is written under this section with the date and the installed commit.

- [ ] Drag, maximize by double click, and open snap layouts by hovering Maximize on the console installed by D02 T01 §14. Done when: each works and is recorded with the date. Cheaper substitute: none.
- [ ] Close the window and find the console in the tray, open it again from the tray, and quit from the tray menu. Done when: each works and is recorded. Cheaper substitute: none.
- [ ] Commit: `console: operator check of window and tray recorded`

**Test checkpoint:** `python3 scripts/todo-graph.py validate` exits 0 with this section's record present under it.

## Verification

- `python3 tools/console_build.py --test` and `--parity` exit 0 on the last commit, and the CI `console` job is green.
- `python3 tools/console_tokens.py --check` and `python3 scripts/design-lint.py` exit 0.
- The installed console opens, switches between Light, Dark and System, follows a Windows app mode change under System, shows `Store OK, checked <time>`, and shows `Stale since <time>, retrying` while helio is renamed away.
- `python3 scripts/todo-graph.py validate` and `python3 scripts/todo-graph.py plan --check` pass.
