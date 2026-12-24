# Review findings: D02 T01 §6

## Plan self-check:

1. Yes: each item names a test that fails on the broken form: a part that saves an old state, a dictionary found by its place, a change of Windows that is not followed or followed once, a theme applied after the window.
2. Yes: each choice comes to Light or Dark; a value of Windows that is missing or no number is light; a save that is not done keeps the choice for this run and returns the note of §5.
3. None known. The first plan let each part save the settings for itself, which undoes what another part changed; `LiveSettings` holds them now.
4. Read today: `design/SPEC.md` ("Themes"), the design's part 5, D02 T01 §4, §5, §11 and §12 and D02 T03 §1, which use the service or the settings.
5. Checked: `Themes/Generated/Tokens.{Shared,Light,Dark}.xaml` and `Settings/SettingsStore.cs` exist; `LiveSettings.cs`, `ThemeService.cs`, `IAppModeSource.cs`, `WindowsAppMode.cs`, `ThemeTests.cs` and `LiveSettingsTests.cs` are new. `App.xaml` has a `StartupUri` today.
6. Nothing sets a theme today; the window shows without the generated dictionaries.
7. A missing key, a missing value, a text in place of a number, a value set to what it was, a change during the start and one after the end each have a stated answer.
8. Windows signals on a thread of the pool; every change of the theme is made on the window's thread. Changes of the settings take turns in one process; two consoles take turns through the lock of §5.
9. The service is WPF and runs on Windows through §2; `LiveSettings` is plain .NET.
10. It writes `console.json` through §5 and nothing else. The tests use a folder of their own in `%TEMP%` and a key of their own below `HKCU\Software`, both removed after them; the owner's own theme is never changed.
11. Yes, each item has one action, a path, a falsifiable `Done when:` and a cheaper substitute.
12. Yes: the failed save, the damaged file and the missing registry value are in the items; choosing another theme is the way back.
13. Yes, all four parts are stated.

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T15:31:38Z
- Candidate: 31a50004e4210122f92a843c41adba9aeb168e07
- Effort: medium
- Lenses: plan
- Lines: 22
- Digest: 6da0ee3645d7962e

1. **P1.** A refused startup load can prevent saving for the entire session. Path: another console holds the settings lock at startup, releases it, and the owner changes the theme. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:247,257` and `console/src/Heliograph.Console.Core/Settings/SettingsStore.cs:85-99`. `Save` continues refusing until a successful `Load`. Require `LiveSettings` to reload safely, preserve pending changes without overwriting unread settings, and prove recovery with a fresh store after the lock clears.

2. **P1.** Windows notifications can overwrite a subsequent manual choice. Path: Windows changes app mode and queues a notification just before the owner selects Light or Dark. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:243,259`. Testing notifications received after manual selection misses notifications already queued. Require the dispatcher callback to recheck the current choice, reject obsolete notifications and test both orderings, including returning to System.

3. **P2.** The registry watcher has no recovery contract. Path: the personalization key is absent at startup, disappears during monitoring, is recreated, or temporarily refuses access. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:243,248,259` and `design/SPEC.md:35`. A permanent Light fallback passes the missing-key test. Extend the threat model and implementation to cover read and notification failures, re-establish monitoring, and test recovery without restarting.

4. **P2.** The persisted-choice test permits saving the effective theme instead of System. Path: the owner selects System while Windows is dark, then restarts after Windows becomes light. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:260` and `design/SPEC.md:35-36`. Require fresh-store read-back for all three choices, first-start System, and a System restart under the opposite Windows mode. Verify Windows notifications never persist a resolved Light or Dark choice.

5. **P2.** The real startup path can remain disconnected while the tests pass. Path: the owner launches the installed console with a saved Dark preference. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:250,260` and `console/src/Heliograph.Console/App.xaml:4`. Preparing a second start in a test does not prove production startup invokes the service before constructing the window. Exercise the production initialization path with an isolated store and assert the resources at window construction.

6. **P2.** The dictionary test can pass with broken Light rendering or stale existing controls. Path: the owner switches an already open console from Dark to Light. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:254,258` and `design/SPEC.md:37`. Require the same existing `DynamicResource` element to render both token colours across repeated transitions, verify both WPF modes, and preserve shared and unrelated dictionaries.

7. **P2.** The settings holder is not required at every production write. Path: the owner changes theme, removes a watched folder and closes the window. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:247,257,375` and `todo/02-console/TODO-03-console-implementations.md:77-78`. The later sections still specify direct store operations. Require those consumers to use the same `LiveSettings` instance and prove the combined values survive reopening.

8. **P2.** Theme persistence can freeze the window during contention. Path: the owner switches themes while another console holds the settings lock. Evidence: traced `todo/02-console/TODO-01-console-foundation.md:247,254,260,395` and `console/src/Heliograph.Console.Core/Settings/SettingsStore.cs:58,97-105`. Against Windows Terminal as the strongest alternative, require immediate visual application, responsive dispatcher operation during persistence, ordered saves and a test with the lock held that verifies the latest choice survives recovery.

9. **P3.** The registry assertion conflates raw values and effective modes. `todo/02-console/TODO-01-console-foundation.md:259` expects observation of `1`, text and absence while suppressing unchanged events. Specify separate assertions for raw registry handling and effective-mode notifications, including the exact production key, DWORD interpretation and fallback.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention

- Planned: gap 1 a file held at the start is loaded again by the next save, with the changes of the run put on it, and a test in 92d1126
- Planned: gap 2 what Windows told before a choice counts for nothing after it, with a test of a change that waits behind each choice in 92d1126
- Planned: gap 3 a key that cannot be watched is tried every 2 s, a refused read keeps the last answer, and a test makes, deletes, refuses and allows it in 92d1126
- Planned: gap 4 all three choices are read back with Windows in the other mode, and a change of Windows writes no file in 92d1126
- Planned: gap 5 the real App begins through App.Begin, with a test of the brush at the moment the window is made in 92d1126
- Planned: gap 6 one element is drawn in both themes by turns, with ThemeMode and a foreign dictionary checked in 92d1126
- Planned: gap 7 the placement and the folders save through the one LiveSettings, named in both sections with a combined read-back in 92d1126
- Planned: gap 8 the file is written off the window's thread, one save at a time, with a test that holds the lock in 92d1126
- Planned: gap 9 reading the raw value and telling a changed mode are two tests, with the key, the type and the fallback stated in 92d1126

## Round 1: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T15:46:15Z
- Candidate: c7ba2767a99a53b1a6ec3fd42a6dcbcae2b1c40c
- Effort: medium
- Lenses: adversarial, integration, source-defect, consistency, quality, optimization
- Lines: 44
- Digest: 91588a781bb19f2e

## adversarial: needs-attention

1. **P2.** A registry notification can fire after disposal. `console/src/Heliograph.Console/Themes/WindowsAppMode.cs:63` invokes `Changed` outside the lock protecting disposal.  
   Path: Windows changes the app mode while the console shuts down.  
   Evidence: traced. Pause `Look()` after line 62, let `Dispose()` complete at lines 41-51, then resume line 63. Subscribers receive a notification after disposal. The test at `ThemeTests.cs:328-331` exercises only changes initiated after disposal.

## integration: needs-attention

2. **P2.** Recovery silently loses the damaged-file diagnostic. `console/src/Heliograph.Console.Core/Settings/LiveSettings.cs:60-69` accepts a `Damaged` reload but returns only the subsequent save result.  
   Path: A damaged `console.json` is locked by another console during startup. Release the lock and change the theme.  
   Evidence: traced. `SettingsStore.cs:131-132` moves the damaged file aside. The subsequent save sees an absent file at `SettingsStore.cs:119-122` and returns `Fine`. `App.xaml.cs:27` retains the original `Busy` note, and `Reread` carries no diagnostic. Neither consumer can report the damage required by §5 and §7.

3. **P2.** Shutdown can abandon the last settings change. `console/src/Heliograph.Console/App.xaml.cs:43` ignores the result of the five-second settlement timeout.  
   Path: Another console holds the settings lock during startup and intermittently during recovery. The owner changes the theme again while the first save is underway, then closes the window.  
   Evidence: traced. `LiveSettings.cs:38-39,57-69` serializes a recovery load, its save and a queued save. Each store operation can independently wait two seconds (`SettingsStore.cs:58`). Three successful operations can exceed five seconds. Shutdown then proceeds with the final write outstanding.

## source-defect: approve

No additional findings.

## consistency: approve

No additional findings.

## quality: needs-attention

4. **P2.** The required fixed-Dark isolation test is missing. `console/tests/Heliograph.Console.Parity/ThemeTests.cs:155-161` tests Windows notifications with explicit Light, then returns directly to System.  
   Path: The owner selects Dark and Windows subsequently switches to light mode.  
   Evidence: traced. Introduce a regression that follows Windows whenever the choice is Dark and a fresh Windows notification arrives. `System_follows_app_mode` never exercises that sequence. The queued-notification test at lines 170-189 covers a different ordering. §6 explicitly requires both fixed choices to remain unchanged.

5. **P3.** The concurrent settings test ignores synchronization failure. `console/tests/Heliograph.Console.Tests/LiveSettingsTests.cs:59` discards the Boolean returned by `Barrier.SignalAndWait`. Delay one worker beyond the timeout and the other continues without the intended synchronization. The final-value assertions cannot establish that the 50 rounds overlapped as intended.

## optimization: needs-attention

6. **P3.** Unreadable settings retain every change indefinitely. `console/src/Heliograph.Console.Core/Settings/LiveSettings.cs:35,61-65` accumulates delegates until a successful reload. Start with a newer-schema file, repeatedly switch themes and leave that file unchanged. Every failed reload retains every preceding delegate, although only the latest theme choice is needed. No measured performance threshold is established for this path.

LENS adversarial: findings
LENS integration: findings
LENS source-defect: clean
LENS consistency: clean
LENS quality: findings
LENS optimization: findings
HIGHEST: P2
OVERALL: needs-attention

## Writer note: what was done after the first round

1. A change of Windows is told inside the turn that `Dispose` takes too, so nothing comes after the end (`Nothing_is_told_after_the_end`).
2. The save that reads a damaged file for the first time returns that note, as a store does that found it at the start (`A_damaged_file_held_at_the_start_is_told`).
3. At most two saves can be on their way, one that runs and one for all that came since; `A_change_does_not_wait_for_the_file` counts them. The wait at the end is as long as their three waits for another console and 4 s for the disk, in one constant beside the reason.
4. `System_follows_app_mode` goes on with Dark chosen and Windows turning light, then back to System.
5. The barrier's answer is asserted.
6. Not changed: while a file stays unreadable each change of the owner is kept, which is one small object, about 100 bytes, for each click. Ten thousand clicks in one run are about 1 MB. A bound would have to drop or merge changes, which is what the list is there to prevent.

Found while building: WPF asks for `OnStartup` when an `Application` is made, not when it is run. The first form of the tests therefore started the real console with the owner's settings and a window, about a dozen times. It read the settings, wrote none, and left an empty lock file, which is removed. The tests use `Quiet` now, the real `App` without its start.

## Writer note: the checkpoint

`bosun run -- python3 tools/console_build.py --test` in a checkout of its own at `91285d20be73c45de81b4e667164a5c39dd6428a`, on Windows: 70 passed, 0 failed, 0 skipped, exit 0. The copies named in the check below were built and run one by one or in groups that touch different tests, before that commit; none of them is in the tree.

## Done-when check:

- Candidate: 91285d20be73c45de81b4e667164a5c39dd6428a
1. [PASS] Write `LiveSettings` -> `Parts_do_not_undo_each_other`, `A_failed_save_keeps_the_choice`, `A_change_does_not_wait_for_the_file`, `A_file_held_at_the_start_is_read_later`, `A_damaged_file_held_at_the_start_is_told` and `A_newer_file_is_never_written`; `python3 tools/console_build.py --test` on this commit, 70 passed, 0 failed, 0 skipped -> passed; copies without the turn, with a save on the caller's thread, without the second load, without the changes put on it, with a save for each change and without the note of damage each fail one of them
2. [PASS] Write `ThemeService` -> `Apply_swaps_dictionary`; `python3 tools/console_build.py --test` on this commit, 70 passed, 0 failed, 0 skipped -> passed; a copy that finds its dictionary by place fails it
3. [PASS] Read the Windows app mode -> `System_follows_app_mode`, `A_choice_outlives_what_Windows_told_before`, `The_registry_is_read`, `The_registry_is_followed`, `Nothing_is_told_after_the_end` and `The_registry_is_found_again`; `python3 tools/console_build.py --test` on this commit, 70 passed, 0 failed, 0 skipped -> passed; copies that do not subscribe, that draw what Windows told whatever the choice, that take each number but 1 for dark, that do not try again and that tell outside the turn each fail one of them
4. [PASS] Save the choice through `LiveSettings` -> `Choice_is_kept`, `The_window_comes_after_the_theme` and `A_theme_that_could_not_be_read_at_the_start_is_drawn_later`; `python3 tools/console_build.py --test` on this commit, 70 passed, 0 failed, 0 skipped -> passed; copies that make the window first, that have a `StartupUri`, that keep the drawn theme in place of System and that do not hear of a later read each fail one of them

## Completion review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T16:09:49Z
- Candidate: 91285d20be73c45de81b4e667164a5c39dd6428a
- Effort: low
- Lenses: plan-delivery, record, excellence
- Lines: 45
- Digest: d4828dd2404e592b

## Part 1. Completeness

1. **present** Shared settings ownership, serialized background saves and recovery after a failed save. `LiveSettings.cs:21-80`, `LiveSettingsTests.Parts_do_not_undo_each_other`, `A_failed_save_keeps_the_choice`.
2. **present** Light, Dark and System application, dictionary replacement, WPF synchronization and change notifications. `ThemeService.cs:18-79`, `ThemeTests.Apply_swaps_dictionary`.
3. **present** Registry interpretation, live monitoring, disappearance, permission recovery and disposal. `WindowsAppMode.cs:31-100`, `ThemeTests.The_registry_is_found_again`, `Nothing_is_told_after_the_end`.
4. **present** Concurrent Windows notifications and owner choices. `ThemeTests.cs:129-197`.
5. **present** Default System choice, persistence, reversal and startup before window construction. `App.xaml.cs:23-43`, `ThemeTests.cs:199-283`.
6. **present** Temporary-file replacement and read-back through §5. `SettingsStore.cs:145-158`.
7. **missing-in-scope, P2** The one-second requirement is tested separately from the actual WPF update. The registry test times the notification, while the dispatcher test waits without a deadline. Neither establishes the promised time to the updated brush.
8. **missing-in-scope, P3** The candidate record does not establish the required full-suite result or subscription-removal negative test. The checkpoint remains unverified.
9. **missing-out-of-scope, P3** The user-facing theme selector, keyboard operation, accessible names and System explanation belong to the already planned D02 T01 §12.
10. **missing-out-of-scope, P3** Visible feedback when a theme cannot be saved belongs to the console shell and theme selector. `ThemeService.cs:38-44` returns the result, but the candidate provides no user-facing consumer.

## Part 2. Excellence

COMPETITOR: Windows Terminal 1.22

Windows Terminal supports application appearance settings and configurable themes through its settings interface and JSON configuration. [Microsoft appearance documentation](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/appearance)

1. **in-scope, P3** Demonstrable switching speed. Establish a measured registry-to-render result within 1,000 ms using the real WPF dispatcher and generated brush.
2. **out-of-scope, P3** Direct interaction. Deliver §12 with one-click selection from the visible title strip and complete keyboard selection without opening a settings dialog.
3. **out-of-scope, P3** Recovery feedback. Explain a failed save once, retain the active appearance and confirm persistence after the next successful save.
4. **out-of-scope, P3** Accessibility and polish. Verify all three choices with keyboard navigation and screen-reader names, selected state and the effective System appearance.

System requires zero configuration steps. I could not establish comparative startup speed, damaged-file recovery speed, contrast, scaling or reduced-motion behavior from this candidate. I inspected the pinned source and tests without executing the Windows suite.

## Gap list

1. **P2.** End-to-end theme switching deadline is unproved. `missing-in-scope`  
   Class: theme-switch-deadline  
   Path: Windows changes its app appearance while the console follows System.  
   Evidence: traced `ThemeTests.cs:144-151,316-329` and `ThemeService.cs:55-63`. A delayed dispatcher update can pass both tests even when the visible brush changes after one second.
2. **P3.** Required full-suite and negative-test evidence is absent from the candidate record. `missing-in-scope` See `TODO-01-console-foundation.md:264` and `docs/reviews/02-console/D02-T01-s6.md`.
3. **P3.** User-facing selection and accessible operation remain pending in D02 T01 §12. `missing-out-of-scope`
4. **P3.** Failed-save feedback has no visible consumer in the console shell. `missing-out-of-scope`
5. **P3.** Switching speed lacks a measured registry-to-render result within 1,000 ms. `in-scope`
6. **P3.** One-click and keyboard theme selection remain pending in §12. `out-of-scope`
7. **P3.** Save failure and subsequent recovery need visible confirmation. `out-of-scope`
8. **P3.** Screen-reader selection state and effective System appearance need user-facing verification in §12. `out-of-scope`

LENS plan-delivery: findings  
LENS record: findings  
LENS excellence: findings  
HIGHEST: P2  
COMPLETION: gaps

- Implemented: gap 1, one test goes from the registry value through `WindowsAppMode`, `ThemeService` and the dispatcher to the brush of an element, six changes, each within a second, in c165b5a at console/tests/Heliograph.Console.Parity/ThemeTests.cs:178; `python3 tools/console_build.py --test` -> 71 passed, 0 failed, 0 skipped
- Implemented: gap 2, the checkpoint stands in this file, and a copy without the subscription ends `System_follows_app_mode`, `A_change_of_Windows_is_drawn_within_a_second` and `Choice_is_kept` with a failure each, in c165b5a at docs/reviews/02-console/D02-T01-s6.md:130; `python3 tools/console_build.py --test` -> 71 passed, 0 failed, 0 skipped
- Implemented: gap 5, measured from the registry to the element: 21, 17, 19, 20, 18 and 19 ms on this PC, in c165b5a at console/tests/Heliograph.Console.Parity/ThemeTests.cs:178; `Heliograph.Console.Parity.exe -method "*within_a_second"` -> 1 passed

- Filed: D02 T01 §12 because gaps 3, 4, 6, 7 and 8 are the switch itself, which that section builds: the choice that could not be kept, the keyboard and the names for a screen reader are items there

## Reconciliation review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T16:20:54Z
- Candidate: c165b5aa5deaa11c0fb071bdb721b24b1c02a983
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 31
- Digest: c478f97f1be9dc94

1. **open, P2.** The deadline test can accept a late theme change. (recurring: completion, reconciliation 1)
   
   Class: theme-switch-deadline
   
   Path: Windows changes its appearance while the console follows System and the UI dispatcher is busy applying the theme.
   
   Evidence: traced `console/tests/Heliograph.Console.Parity/ThemeTests.cs:197-203` and `console/tests/Heliograph.Console.Parity/Sta.cs:26`. The loop checks elapsed time before synchronously invoking the dispatcher. That invocation can return after one second with the correct brush, and the assertion checks only its colour. The writer's evidence at `docs/reviews/02-console/D02-T01-s6.md:199` demonstrates fast successful runs but does not close this failure path. Assert the elapsed time at observation as well as the colour.

2. **closed.** Full-suite and subscription-removal evidence is recorded at `docs/reviews/02-console/D02-T01-s6.md:130-138` and `docs/reviews/02-console/D02-T01-s6.md:200`. The supplied candidate results confirm 71 passes and the expected negative-test failures.

3. **closed.** User-facing selection and accessibility are filed at `docs/reviews/02-console/D02-T01-s6.md:203` against the resolving §12 contract at `todo/02-console/TODO-01-console-foundation.md:398-402`.

4. **closed.** Failed-save feedback is filed at `docs/reviews/02-console/D02-T01-s6.md:203` and explicitly owned by `todo/02-console/TODO-01-console-foundation.md:401`.

5. **closed.** Six registry-to-element measurements of 17 to 21 ms are recorded at `docs/reviews/02-console/D02-T01-s6.md:201`, using `console/tests/Heliograph.Console.Parity/ThemeTests.cs:178-203`. Gap 1 separately covers deadline enforcement.

6. **closed.** Direct selection and keyboard operation are filed at `docs/reviews/02-console/D02-T01-s6.md:203` and covered by `todo/02-console/TODO-01-console-foundation.md:398-402`.

7. **closed.** Save failure and recovery feedback are filed at `docs/reviews/02-console/D02-T01-s6.md:203`, with the recovery condition specified at `todo/02-console/TODO-01-console-foundation.md:401`.

8. **closed.** Accessible names, selection state and effective System appearance are filed at `docs/reviews/02-console/D02-T01-s6.md:203` and covered by `todo/02-console/TODO-01-console-foundation.md:399-402`.

The §6 contract is unchanged. The repair changes no production code. Windows execution results were supplied, not independently rerun.

LENS adversarial: findings
LENS integration: clean
LENS plan-delivery: findings
LENS record: clean
HIGHEST: P2
RECURRING: 2
RECONCILIATION: gaps

- Implemented: gap 1, the time is taken on the window's own thread at the moment the brush is seen and must be within a second, so a wait for that thread counts, in c00b676 at console/tests/Heliograph.Console.Parity/ThemeTests.cs:203; `python3 tools/console_build.py --test` -> 71 passed, 0 failed, 0 skipped

## Reconciliation review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T16:25:19Z
- Candidate: c00b6765b746752e689ee9fbcca8cea2a70cdefa
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 27
- Digest: bcf7ce4247112ffa

1. **closed.** The one-second deadline now includes dispatcher delay.  
   Class: theme-switch-deadline  
   `console/tests/Heliograph.Console.Parity/ThemeTests.cs:194-203` measures elapsed time immediately after observing the brush on the window thread and asserts the one-second limit. Both supplied 1.2-second delay mutations fail. The resolving record is at `docs/reviews/02-console/D02-T01-s6.md:248`.

2. **closed.** Full-suite and subscription-removal evidence is recorded at `docs/reviews/02-console/D02-T01-s6.md:130-140` and `docs/reviews/02-console/D02-T01-s6.md:200`.

3. **closed.** Selection and accessibility are filed at `docs/reviews/02-console/D02-T01-s6.md:203` and owned by `todo/02-console/TODO-01-console-foundation.md:398-402`. §12 resolves successfully.

4. **closed.** Visible failed-save feedback is filed at `docs/reviews/02-console/D02-T01-s6.md:203` and explicitly required at `todo/02-console/TODO-01-console-foundation.md:401`.

5. **closed.** Six registry-to-brush measurements of 17 to 21 ms are recorded at `docs/reviews/02-console/D02-T01-s6.md:201`. The repaired assertion enforces the deadline at `console/tests/Heliograph.Console.Parity/ThemeTests.cs:203`.

6. **closed.** Direct selection and keyboard operation are filed at `docs/reviews/02-console/D02-T01-s6.md:203` and covered by `todo/02-console/TODO-01-console-foundation.md:398-402`.

7. **closed.** Save failure and subsequent recovery feedback are filed at `docs/reviews/02-console/D02-T01-s6.md:203` and covered by `todo/02-console/TODO-01-console-foundation.md:401`.

8. **closed.** Accessible names, selected state and effective System appearance are filed at `docs/reviews/02-console/D02-T01-s6.md:203` and covered by `todo/02-console/TODO-01-console-foundation.md:399-402`.

The §6 contract remains unchanged. The accompanying tmux repair preserves permission-error handling and adds regression coverage for a disappearing session at `scripts/tests/test_run.py:4359-4377`. No new regression identified. Windows execution evidence was supplied, not independently rerun.

LENS adversarial: clean
LENS integration: clean
LENS plan-delivery: clean
LENS record: clean
HIGHEST: none
RECURRING: none
RECONCILIATION: complete
