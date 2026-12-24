---
schema_version: 1
id: console-implementations
domain: 02-console
status: active
title: "TODO-03 -- Console Implementations page"
---

# TODO-03 -- Console Implementations page

> **Goal:** The Implementations page is built one to one with `design/console/reference/impl-*`: watched folders, a scan that finds every folder with Heliograph and how each agent there is wired, filters, wiring points, the upgrade and add dialogs acting through `helio setup`, the optional commit, and the navigation badge, each proven off screen against its reference states.

> **Current state:** Measured 2026-11-30 at `17c7844`. Nothing of the page exists. Its design is `design/console/source/Implementations.dc.html`, rendered into 15 `impl-*` states in `design/console/reference/`, with the sample folders and implementations in `design/console/fixture.json`. Real wiring today: 49 folders under `~/impossible` and 3 under `D:\GitHub` (Isotone, Office, Recto) carry `helio.conf`, the Claude hooks and the `AGENTS.md` rule, with no version line. `helio setup` is planned in `todo/01-heliograph/TODO-02-console-feeds.md` §8 to §12; the window, settings, runner and harness in `todo/02-console/TODO-01-console-foundation.md`.

## Inputs

- `design/SPEC.md`: "Implementations page", "Data and truth", "Parity ids", "Visual parity tests", "Copy".
- `design/console/source/Implementations.dc.html` (layout, copy, every dialog), `design/console/reference/impl-*.png` and `*.json`, `design/console/states.json`, `design/tokens.json`.
- `docs/specs/2026-11-30-heliograph-console-design.md`: "Decisions" (commit off by default), "Console data flow" (scanner, commits, WSL paths).
- -> XREF: D01 T02 §9 -- `helio setup --check` JSON is what the scanner reads.
- -> XREF: D01 T02 §11 -- `helio setup` is what the add dialog runs.
- -> XREF: D01 T02 §12 -- `helio setup --upgrade` is what the upgrade dialog runs.
- -> XREF: D02 T01 §13 -- the parity harness every surface section here proves itself with.

## Outcome

- The owner adds and removes watched folders; the console scans each and every folder one level below it, at start, on Scan now, and when a new folder appears.
- The table shows each folder's lane and each agent's wiring and live sessions, filtered by state, with the wiring points of a row on demand.
- Upgrade, Upgrade all, Add Heliograph and Wire more act through `helio setup`, show what they will write first, optionally commit on the folder's main branch, and read the row again after.
- The navigation badge counts old implementations.
- `ImplementationsParityTests` passes all 15 `impl-*` states.

**Adjacency:** list=applicable @ D02 T03 §6; document=not-applicable (nothing is printed or filed); settings=applicable @ D02 T03 §1; reporting=applicable @ D02 T03 §7; notifications=applicable @ D02 T03 §15; permissions=applicable @ D02 T03 §11; audit=applicable @ D02 T03 §8; exchange=not-applicable (folders and wiring are not imported or exported); reverse=applicable @ D02 T03 §1

**Adjacency rationale:** The table is the list and the filter counts are the report. Watched folders are settings, and removing one reverses adding it; setup itself is undone with git, which is why commit is off by default. A commit refused by git, or a setup refused by helio, is shown as it is (§11, §15). Wiring points name every file and its state, which is the trail (§8).

## Implementation Order

| Order | Section | Deliverable | Depends On | Status |
| ----- | ------- | ----------- | ---------- | ------ |
| 1 | §1 | Watched folders and their chips | D02 T01 §5, D02 T01 §11 | [ ] |
| 2 | §2 | Add a watched folder inline | §1 | [ ] |
| 3 | §3 | Folder scanner over setup check | §1, D01 T02 §9, D02 T01 §7 | [ ] |
| 4 | §4 | Watch for new folders | §3 | [ ] |
| 5 | §5 | Scan now and last scan | §3 | [ ] |
| 6 | §6 | Implementations table and agent chips | §3 | [ ] |
| 7 | §7 | Filters with counts | §6 | [ ] |
| 8 | §8 | Wiring points of a row | §6 | [ ] |
| 9 | §9 | Upgrade dialog | §8, D01 T02 §12 | [ ] |
| 10 | §10 | Upgrade all old implementations | §9 | [ ] |
| 11 | §11 | Commit after setup | §9 | [ ] |
| 12 | §12 | Add Heliograph dialog | §6, D01 T02 §11 | [ ] |
| 13 | §13 | Wire missing agents | §12 | [ ] |
| 14 | §14 | Show all current implementations | §6 | [ ] |
| 15 | §15 | Result note and navigation badge | §9, §12 | [ ] |
| 16 | §16 | Implementations parity states | §2, §4, §5, §7, §10, §11, §13, §14, §15, D02 T01 §13 | [ ] |

## 1. Watched folders and their chips

The folders the console scans, shown as chips with host, path and counts, each removable, kept in settings.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-light.png`, `impl-dark.png` (elements `folders`, `folders.chip.*`, `folders.remove.*`, `folders.watch`), `design/SPEC.md` "Implementations page"
**Job:** Say where the console should look for implementations.
**Treatment:** A wrapping `ItemsControl` of chip templates; remove as an icon button named `Stop watching <path>` for UI Automation.
**Chrome:** The Watched folders card under the page header.

**Build order:**

1. Model. Done when: `WatchedFoldersViewModel` reads `ConsoleSettings.WatchedFolders` and gives chips with host, path and `<n> repositories, <m> with Heliograph` from the last scan.
2. Remove. Done when: removing a chip saves settings at once and drops its rows from the table.

- [ ] Write `WatchedFoldersViewModel` in `console/src/Heliograph.Console/Implementations/` with chip keys made as the source does (path lower-cased, runs of other characters to `-`). Done when: `FoldersTests.Keys_match_reference` gets `impossible`, `d-github` and `clients` from the fixture. Cheaper substitute: index keys, which change on removal.
- [ ] Build `Implementations/FolderChips.xaml` with AutomationIds `folders`, `folders.chip.<key>`, `folders.remove.<key>`, `folders.watch`. Done when: the boxes match `impl-light.json`. Cheaper substitute: a ListBox with default items.
- [ ] Save on remove through the one `LiveSettings` (D02 T01 §6), which reads back what it wrote. Done when: `FoldersTests.Remove_saves_and_reads_back` changes the theme, removes a folder and moves the window in one run, and a fresh store finds all three. Cheaper substitute: saving on exit only.
- [ ] Call `SettingsStore.Start` (D02 T01 §5) in place of `Load` in `App.Begin` (D02 T01 §6), which hands the result to `LiveSettings`, with the home of the default WSL distribution as §2 reads it. Done when: `FoldersTests.First_start_watches_impossible` starts with a fake distribution whose home is `/home/u`, finds the one chip, and finds it again at a second start without WSL. Cheaper substitute: an empty page at the first start.
- [ ] Commit: `console: watched folders`

**Test checkpoint:** `python3 tools/console_build.py --test --filter FoldersTests` exits 0, and `Remove_saves_and_reads_back` fails when the save is skipped.

## 2. Add a watched folder inline

`+ Add folder` turns into a field with Watch and Cancel; a path with a drive letter is Windows, any other WSL; a missing folder is refused in the field.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-add-folder-light.png` (elements `folders.add`, `folders.input`, `folders.confirm`, `folders.cancel`), `design/SPEC.md` "Implementations page"
**Job:** Add a place to look, without a dialog.
**Treatment:** The chip slot swaps to a `TextBox` and two buttons; Watch disabled while empty.
**Chrome:** At the end of the chip row.

**Build order:**

1. Enter. Done when: `+ Add folder` shows the field focused; Watch is disabled while it is empty; Cancel restores the button.
2. Check and add. Done when: Watch resolves a WSL path in the default distribution (`~` to that distribution's home through `wsl.exe -d <distro> -e sh -c 'printf %s "$HOME"'`), checks the folder exists on its host, stores host, distribution and absolute path, saves, and scans it; a missing one shows `That folder does not exist.` under the field.

- [ ] Write `AddFolderViewModel` with host detection (`^[A-Za-z]:` is Windows). Done when: `AddFolderTests.Host_from_path` passes. Cheaper substitute: asking the host.
- [ ] Check existence through `IFolderProbe` (a Windows directory check, or `\\wsl.localhost\<distro>\<absolute path>` for WSL), with the default distribution read once per session (`wsl.exe -l -q`, the first entry marked default by `wsl.exe -l -v`). Done when: `AddFolderTests.Missing_folder_is_refused` and `AddFolderTests.Tilde_resolves_in_its_distribution` pass with a fake probe and two distributions. Cheaper substitute: adding without checking, or keeping `~` unresolved.
- [ ] Refuse a duplicate (`Already watched.`). Done when: `AddFolderTests.Duplicate_is_refused` passes. Cheaper substitute: two chips for one folder.
- [ ] Build the inline field in `FolderChips.xaml` with the AutomationIds above. Done when: `impl-add-folder-light` boxes match. Cheaper substitute: a folder picker dialog only.
- [ ] Commit: `console: add a watched folder`

**Test checkpoint:** `python3 tools/console_build.py --test --filter AddFolderTests` exits 0, and `Missing_folder_is_refused` fails when the probe is not called.

## 3. Folder scanner over setup check

The scanner finds every folder one level under each watched folder (and the folder itself) and runs `helio setup --check --json` on each, in parallel up to four at a time.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** no

**Build order:**

1. Find. Done when: `FolderScanner` in `console/src/Heliograph.Console.Core/Wiring/` checks each watched folder itself and each folder directly under it holding a `.git` folder or file (a linked worktree or submodule) or a `helio.conf`, skipping hidden folders, each real folder once even when watched folders overlap.
2. Check. Done when: each candidate becomes an `ImplementationInfo` read from the check JSON (status, identity, agents, points, references, upgrade, diff), with failures kept per folder.

- [ ] Write the candidate walk with `IFolderProbe`, WSL folders as `\\wsl.localhost\<distro>\<absolute path>` from their stored distribution. Done when: `ScannerTests.Finds_root_worktree_and_conf_folders` passes on a temporary tree with a `.git` file and a watched folder that is itself a repository, and `ScannerTests.Overlapping_roots_scan_once` passes. Cheaper substitute: scanning only folders with a `.git` folder, which misses worktrees and the root.
- [ ] Run `helio setup --check <folder> --json` through the runner with at most four at once. Done when: `ScannerTests.Bounded_parallel_checks` sees no more than four at once with a slow scripted runner. Cheaper substitute: unbounded parallel processes.
- [ ] Give `FixtureSource` (D02 T01 §9) the folders, implementations and last scan of `design/console/fixture.json` as these records. Done when: `ScannerTests.Fixture_gives_the_records` reads three folders, nine implementations, the 38 current ones and the scan of 13:20 over 62 folders. Cheaper substitute: a second sample for this page.
- [ ] Read the JSON into `ImplementationInfo` and `WiringPoint` records, one failed folder showing its error in its row and not stopping the scan. Done when: `ScannerTests.One_failure_keeps_the_rest` passes. Cheaper substitute: aborting the scan.
- [ ] Capture real check JSON for a current, old, partial and unwired scratch folder with `tools/console_capture.py --setup` and read it. Done when: `ScannerTests.Reads_captured_checks` passes. Cheaper substitute: hand-written JSON.
- [ ] Commit: `console: scan folders through helio setup --check`

**Test checkpoint:** `python3 tools/console_build.py --test --filter ScannerTests` exits 0, and `One_failure_keeps_the_rest` fails when a failure throws.

## 4. Watch for new folders

With the box ticked, a new folder under a watched folder is scanned when it appears.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-light.png` (element `folders.watch`), `design/SPEC.md` "Implementations page"
**Job:** Have a new repository show up without remembering to scan.
**Treatment:** A `CheckBox` bound to `ConsoleSettings.WatchNewFolders`.
**Chrome:** In the Watched folders card header.

**Build order:**

1. Watch. Done when: a `FileSystemWatcher` per watched folder (directories only, no subtree) raises a scan of the new folder 2 s after it appears.
2. Fall back. Done when: a WSL folder, where the watcher may miss events, is also compared every 60 s against its last listing.

- [ ] Write `NewFolderWatcher` with the watcher and the 60 s listing compare. Done when: `WatchTests.New_folder_is_scanned` and `WatchTests.Missed_event_is_caught_by_listing` pass with fakes. Cheaper substitute: the watcher alone.
- [ ] Bind the box, save on change, and stop watching when unticked. Done when: `WatchTests.Untick_stops_watching` passes. Cheaper substitute: none.
- [ ] Commit: `console: watch for new folders`

**Test checkpoint:** `python3 tools/console_build.py --test --filter WatchTests` exits 0, and `Missed_event_is_caught_by_listing` fails without the listing compare.

## 5. Scan now and last scan

Scan now runs a full scan, reads `Scanning...` and is disabled meanwhile; the store card shows the last scan time and folder count.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-light.png` (elements `impl.scan`, `nav.store`), `design/SPEC.md` "Implementations page"
**Job:** Check again after changing a folder by hand.
**Treatment:** An outlined button with the refresh glyph from the source.
**Chrome:** In the page header beside Add Heliograph to a folder.

**Build order:**

1. Scan. Done when: Scan now runs `FolderScanner` over every watched folder, shows `Scanning...` disabled, and restores itself after.
2. Report. Done when: the store card reads `Last scan <time>, <n> folders` and the note says `Scan finished: <n> folders, <m> new.`

- [ ] Bind `ScanCommand` with CanExecute false while scanning. Done when: `ScanTests.Disabled_while_scanning` passes. Cheaper substitute: allowing overlapping scans.
- [ ] Set the store card line and the result note. Done when: `ScanTests.Card_and_note_after_scan` passes with the fixed clock. Cheaper substitute: none.
- [ ] Build the button with AutomationId `impl.scan`. Done when: its box matches `impl-light.json`. Cheaper substitute: none.
- [ ] Commit: `console: scan now`

**Test checkpoint:** `python3 tools/console_build.py --test --filter ScanTests` exits 0, and `Disabled_while_scanning` fails when CanExecute ignores the scan.

## 6. Implementations table and agent chips

One row per folder: name, host, path, lane, a wiring chip and live sessions for Claude, Codex and Antigravity, and the action at the right.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-light.png`, `impl-dark.png` (elements `table`, `row.*`, `row.*.upgrade`, `row.*.wire`, `row.*.add`), `design/SPEC.md` "Implementations page"
**Job:** See which folders are current, old, partly wired or not set up, and what each agent there has.
**Treatment:** A grid of rows with the source's columns (`2.2fr 1.2fr 1fr 1fr 1fr 180px`), chips coloured from `wiring-*` tokens.
**Chrome:** The table card under the filters.

**Build order:**

1. Rows. Done when: `ImplementationTableViewModel` gives a row per scanned folder in the fixture order (old, partial, edited, current, none), each agent's chip text (`v<n>`, `v<n> old`, `unversioned`, `edited`, `not wired`) and live sessions from `helio lanes` matched by repository.
2. Actions. Done when: the right cell is `v<n> current`, `Upgrade to v<n>`, `Wire <n> more`, `Edited by hand` (no action) or `Add Heliograph` by status, each with its AutomationId.

- [ ] Write the view model with sessions matched to a folder by the `repository` of each session in `helio lanes`. Done when: `TableTests.Rows_match_fixture` reads the nine fixture rows with their chips and live counts, Brand reading `edited` and `Edited by hand`. Cheaper substitute: no live counts, or an edited folder shown as current.
- [ ] Build `Implementations/ImplementationTable.xaml` with `table`, `row.<id>` and the action AutomationIds. Done when: the boxes match `impl-light.json`. Cheaper substitute: a DataGrid with default look.
- [ ] Give each action button its accessible name (`Upgrade <name> from <old> to v<n>`, `Wire <agents> in <name>`). Done when: `TableTests.Action_names` passes. Cheaper substitute: the visible text only.
- [ ] Commit: `console: implementations table`

**Test checkpoint:** `python3 tools/console_build.py --test --filter TableTests` exits 0, and `Rows_match_fixture` fails when an unversioned folder reads `v1 old`.

## 7. Filters with counts

All, Old, Partly wired, Not set up and Current, each with its count; Upgrade all appears when any is old.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-light.png`, `impl-filter-old-light.png` (elements `filters`, `filters.*`, `impl.upgradeAll`), `design/SPEC.md` "Implementations page"
**Job:** Narrow the table to what needs work.
**Treatment:** Pill toggle buttons in a tab list.
**Chrome:** Between the Watched folders card and the table.

**Build order:**

1. Count and filter. Done when: `FilterViewModel` counts each status and filters the rows.
2. Draw. Done when: the pills match the references; the selected one has the `selected` fill and `accent` border.

- [ ] Write `FilterViewModel` counting every scanned folder, folded ones included. Done when: `FilterTests.Counts_match_fixture` reads All 47, Old 2, Partly wired 1, Edited 1, Not set up 2 and Current 41, as `impl-light.json` shows. Cheaper substitute: counting only the rows drawn.
- [ ] Build the pills with AutomationIds `filters.all`, `filters.old`, `filters.partial`, `filters.edited`, `filters.none`, `filters.current` and SelectionItem peers. Done when: the harness reaches `impl-filter-old-light` and `impl-filter-current-light`. Cheaper substitute: a ComboBox.
- [ ] Show `Upgrade all <n> old` only when n is above 0. Done when: `FilterTests.Upgrade_all_hidden_at_zero` passes. Cheaper substitute: a disabled button.
- [ ] Commit: `console: implementation filters`

**Test checkpoint:** `python3 tools/console_build.py --test --filter FilterTests` exits 0, and `Counts_match_fixture` fails when partial counts as old.

## 8. Wiring points of a row

Expanding a row lists its wiring points (agent, file, what it does, state) and references, and the live session line.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-light.png` (SDK expanded), `impl-collapsed-light.png`, `impl-edited-light.png` (elements `row.*.expand`, `row.*.points`, `row.brand.edited`), `design/SPEC.md` "Implementations page"
**Job:** See exactly which file is old or missing, and which files only mention helio.
**Treatment:** An expander chevron (rotating 90 degrees) and an inset card with a four-column grid.
**Chrome:** Under the row it belongs to.

**Build order:**

1. Points. Done when: the card lists every point of the check JSON and every reference as `mentions helio`, then `<n> live session(s) in this folder right now; an upgrade waits for none of them, since it only rewrites wiring files.` or `No live sessions in this folder.`
2. Expand. Done when: the SDK row starts expanded with the fixture, as the reference shows, and the chevron toggles it.

- [ ] Write `WiringPointsViewModel`. Done when: `PointsTests.Sdk_points_match_fixture` reads seven points with three references. Cheaper substitute: points without references.
- [ ] Build the card and chevron with AutomationIds `row.<id>.expand` (Toggle pattern) and `row.<id>.points`. Done when: `impl-collapsed-light` is reached and its boxes match. Cheaper substitute: a tooltip.
- [ ] Commit: `console: wiring points of a folder`

**Test checkpoint:** `python3 tools/console_build.py --test --filter PointsTests` exits 0, and `Sdk_points_match_fixture` fails when references are dropped.

## 9. Upgrade dialog

The upgrade dialog shows each file with lines added and removed and the first file's diff, then runs `helio setup --upgrade` and reads the row again.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-upgrade-dark.png`, `impl-upgraded-light.png` (elements `dialog.upgrade`, `dialog.upgrade.confirm`, `dialog.upgrade.cancel`), `design/SPEC.md` "Implementations page"
**Job:** Bring an old folder to the current wiring, knowing exactly what changes.
**Treatment:** An in-window modal overlay on the `scrim` (not a separate window, so the harness can render it), width 620, radius 12.
**Chrome:** Centred over the page.

**Build order:**

1. Show. Done when: `UpgradeDialogViewModel` fills the title `Upgrade <name> from <old> to v<n>`, the folder line, the files from the check's `upgrade` list and its `diff`.
2. Act. Done when: Upgrade <n> files runs `helio setup --upgrade <folder> --json`, rescans the folder after any outcome (success, refusal, failure or timeout), closes on success and passes the result to the note of §15; Cancel and Escape close with nothing run.

- [ ] Write `UpgradeDialogViewModel`. Done when: `UpgradeTests.Sdk_dialog_matches_fixture` reads two files and the `helio.conf` diff. Cheaper substitute: a confirm box without the files.
- [ ] Build `Implementations/UpgradeDialog.xaml` as an overlay with AutomationIds above, the diff in the code font with `+` and `-` lines in `diff-plus` and `diff-minus`. Done when: `impl-upgrade-dark` boxes match. Cheaper substitute: a `MessageBox`.
- [ ] Run the upgrade, rescan that folder whatever the outcome, and keep the dialog open with helio's refusal, its `left` files named, on failure. Done when: `UpgradeTests.Refusal_stays_in_dialog` and `UpgradeTests.Timeout_rescans` pass. Cheaper substitute: closing on failure, or trusting the old row after an unclear end.
- [ ] Trap focus in the overlay and close on Escape. Done when: `UpgradeTests.Escape_closes_without_running` passes. Cheaper substitute: none.
- [ ] Commit: `console: upgrade a folder's wiring`

**Test checkpoint:** `python3 tools/console_build.py --test --filter UpgradeTests` exits 0, and `Refusal_stays_in_dialog` fails when the dialog closes on refusal.

## 10. Upgrade all old implementations

Upgrade all lists every file of every old folder, upgrades each folder on its own, and reports how many succeeded.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-upgrade-all-light.png` (elements `impl.upgradeAll`, `dialog.upgrade`), `design/SPEC.md` "Implementations page"
**Job:** Bring every old folder current at once.
**Treatment:** The upgrade dialog of §9 with the title `Upgrade <n> old implementations to v<n>` and the line `Each folder is upgraded on its own; one that fails leaves the others done.`
**Chrome:** Centred over the page.

**Build order:**

1. List. Done when: the dialog lists every file of every old folder with the folder name as its agent column.
2. Act. Done when: each folder runs in turn; the note says how many were upgraded and names any that failed with helio's refusal.

- [ ] Extend `UpgradeDialogViewModel` with the all form. Done when: `UpgradeAllTests.Lists_every_file` reads four files for the fixture's two old folders. Cheaper substitute: the first folder only.
- [ ] Run folders one at a time and keep going after a failure. Done when: `UpgradeAllTests.One_failure_leaves_others_done` passes. Cheaper substitute: stopping at the first failure.
- [ ] Commit: `console: upgrade all old implementations`

**Test checkpoint:** `python3 tools/console_build.py --test --filter UpgradeAllTests` exits 0, and `One_failure_leaves_others_done` fails when the loop stops on failure.

## 11. Commit after setup

The commit box (off by default) commits exactly the files setup reported written on the folder's main branch, through git on the folder's host, and shows git's refusal as it is.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-upgrade-dark.png`, `impl-add-browsed-dark.png` (the commit box), `design/SPEC.md` "Implementations page"
**Job:** Finish the change in one step when the owner wants it committed.
**Treatment:** A `CheckBox` in both dialogs, unchecked each time a dialog opens.
**Chrome:** Above the dialog buttons.

**Build order:**

1. Guard before setup. Done when: before running setup, `GitCommitter.CanCommit(folder, files)` asks git whether any file setup will touch has staged or unstaged changes, or the folder is off `main` or mid-merge, and the dialog disables the box with the reason (`<file> has uncommitted changes; commit it yourself.`).
2. Commit only setup's change. Done when: with the box ticked, `git add -- <files>` and `git commit -m "heliograph: wiring <n>" -- <files>` run with the files setup reports written, through `git.exe` for a Windows folder and `wsl.exe -d <distro> -e git` for a WSL one, and every other staged or unstaged change is left as it was.

- [ ] Write `GitCommitter` in Core behind `IGit`, with `CanCommit` (`git status --porcelain -- <files>`, `git rev-parse --abbrev-ref HEAD`, the merge check). Done when: `CommitTests.Dirty_file_disables_commit`, `CommitTests.Refuses_off_main` and `CommitTests.Refuses_during_merge` pass with a fake git. Cheaper substitute: committing whole files that already held the owner's edits.
- [ ] Commit only the written files with a pathspec, on the folder's own host and distribution. Done when: `CommitTests.Only_setup_change_is_committed` passes on a real temporary repository with another file staged and another unstaged, both left as they were, and `CommitTests.Wsl_commit_uses_the_folder_distribution` sees `-d <distro>` in the call. Cheaper substitute: `git commit -a`, or `wsl.exe -e git` in whatever distribution is default.
- [ ] Reset the box to unticked whenever a dialog opens. Done when: `CommitTests.Box_starts_unticked` passes. Cheaper substitute: remembering the last choice, which the owner decided against.
- [ ] Commit: `console: commit the files setup wrote, when asked`

**Test checkpoint:** `python3 tools/console_build.py --test --filter CommitTests` exits 0, and `Only_setup_change_is_committed` fails when the pathspec is dropped.

## 12. Add Heliograph dialog

The add dialog: folder with Browse, what was found there, project, lane and repository name, the three agents, the files it writes, the commit box, and Add Heliograph running `helio setup`.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-add-empty-light.png`, `impl-add-browsed-dark.png`, `impl-added-light.png` (elements `dialog.add`, `dialog.add.folder`, `dialog.add.browse`, `dialog.add.confirm`, `dialog.add.cancel`), `design/SPEC.md` "Implementations page"
**Job:** Set Heliograph up in a folder that lacks it, choosing which agents to wire.
**Treatment:** An in-window modal overlay, width 660; Browse opens the Windows folder picker (`OpenFolderDialog`).
**Chrome:** Centred over the page.

**Build order:**

1. Fill. Done when: opening from a row fills the folder, what was found (from the check), project and lane (from `helio.conf` if any, else the last used), and repository name (the folder name, lower-cased); opening from the header starts empty with Add Heliograph disabled.
2. Act. Done when: Add Heliograph runs `helio setup <folder> --project <p> --lane <l> --repository <r> --agents <ticked> --json`, rescans the folder after any outcome, and passes the result to the note; a refusal stays in the dialog with helio's reason and the files it left.

- [ ] Write `AddDialogViewModel` with the files list from the ticked agents (`helio.conf`; `.claude/settings.json` new or merge 2 hooks; `AGENTS.md` new or add 1 line, for Codex or Antigravity). Done when: `AddTests.Files_follow_agents` passes. Cheaper substitute: a static list.
- [ ] Use `OpenFolderDialog` behind `IFolderPicker`, then check the folder as §2 does. Done when: `AddTests.Browse_fills_and_checks` passes with a fake picker. Cheaper substitute: a text field only.
- [ ] Validate project, lane and repository with the engine's rules before running (letters, digits and dashes) and show helio's refusal if it still refuses. Done when: `AddTests.Bad_lane_is_refused_in_dialog` passes. Cheaper substitute: none.
- [ ] Build `Implementations/AddDialog.xaml` with the AutomationIds above and labelled fields. Done when: `impl-add-browsed-dark` boxes match. Cheaper substitute: none.
- [ ] Commit: `console: add Heliograph to a folder`

**Test checkpoint:** `python3 tools/console_build.py --test --filter AddTests` exits 0, and `Files_follow_agents` fails when AGENTS.md is listed for Claude alone.

## 13. Wire missing agents

A partly wired row offers `Wire <n> more`, opening the add dialog for that folder with only the missing agents ticked.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-wire-light.png` (elements `row.plans.wire`, `dialog.add`), `design/SPEC.md` "Implementations page"
**Job:** Finish a folder that only some agents can use.
**Treatment:** The add dialog of §12, prefilled.
**Chrome:** Centred over the page.

**Build order:**

1. Prefill. Done when: the dialog opens with the folder's identity read only and only the missing agents ticked.
2. Act. Done when: Add Heliograph writes only what is missing and the row reads current after the rescan.

- [ ] Open `AddDialogViewModel` in its wire form from the row. Done when: `WireTests.Only_missing_agents_ticked` passes for Plans (Codex and Antigravity). Cheaper substitute: all agents ticked.
- [ ] Make project, lane and repository read only in the wire form. Done when: `WireTests.Identity_is_read_only` passes. Cheaper substitute: editable fields that helio would refuse.
- [ ] Commit: `console: wire the missing agents of a folder`

**Test checkpoint:** `python3 tools/console_build.py --test --filter WireTests` exits 0, and `Only_missing_agents_ticked` fails when Claude is ticked for Plans.

## 14. Show all current implementations

Current folders past the first ones collapse into a line with Show all, which lists them as chips, and Hide.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-show-all-light.png` (element `impl.showAll`), `design/SPEC.md` "Implementations page"
**Job:** Keep the table about what needs work while still listing every implementation.
**Treatment:** A text button and a wrapping list of chips with `v<n>` in `wiring-current`.
**Chrome:** Under the table rows.

**Build order:**

1. Split. Done when: under All and Current the first three current folders are rows and the rest fold into `<n> more current implementations in <folder>.`, every non-current folder stays a row, and the filter counts include the folded ones.
2. Expand. Done when: Show all lists the folded ones as chips with their `v<n>` and reads Hide.

- [ ] Write the fold rule in `ImplementationTableViewModel`, keeping each folded folder's full identity (path, lane, wiring) for its chip and for search. Done when: `ShowAllTests.Folds_beyond_three_current` passes with the fixture's three rows and 38 folded, under All and Current. Cheaper substitute: folding names only.
- [ ] Build the line, button (`impl.showAll`, Toggle pattern) and chips. Done when: `impl-show-all-light` boxes match. Cheaper substitute: none.
- [ ] Commit: `console: show all current implementations`

**Test checkpoint:** `python3 tools/console_build.py --test --filter ShowAllTests` exits 0, and `Folds_beyond_three_current` fails when non-current rows are folded.

## 15. Result note and navigation badge

After a scan, upgrade, add or commit, one note under the table says what happened; the navigation badge reads `<n> old` or `all current`.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-upgraded-light.png`, `impl-added-light.png` (elements `impl.toast`, `nav.implementations`), `design/SPEC.md` "Implementations page"
**Job:** Know the result of an action, and that something is old, from any page.
**Treatment:** A `selected`-filled note with `role` status (LiveSetting Polite); the badge as in the Messages navigation.
**Chrome:** Under the table; the badge on the Implementations navigation item of both pages.

**Build order:**

1. Note. Done when: `ResultNoteViewModel` shows `Upgraded <n> folder(s) to v<n>; the changes are not committed.`, `... and committed on main.`, `Heliograph added; the changes are not committed.`, git's or helio's refusal, or the scan result, replacing the previous note.
2. Badge. Done when: the badge on both pages counts old implementations from the last scan.

- [ ] Write `ResultNoteViewModel` with the texts above from the action results. Done when: `NoteTests.Texts_match_contract` passes for each result. Cheaper substitute: a generic `Done`.
- [ ] Announce the note to UI Automation (`AutomationProperties.LiveSetting` Polite). Done when: `NoteTests.Note_is_live` passes. Cheaper substitute: none.
- [ ] Bind the badge (`<n> old` or `all current`) on `nav.implementations` in both pages. Done when: `NoteTests.Badge_counts_old` reads `2 old`, then `1 old` after the fixture SDK upgrade. Cheaper substitute: counting on the Implementations page only.
- [ ] Commit: `console: result note and implementations badge`

**Test checkpoint:** `python3 tools/console_build.py --test --filter NoteTests` exits 0, and `Badge_counts_old` fails when the badge reads before the rescan.

## 16. Implementations parity states

All 15 `impl-*` states of `design/console/states.json` pass the off-screen parity harness, so the page is one to one with its design.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/impl-*.png` and `*.json` (15 states), `design/SPEC.md` "Visual parity tests"
**Job:** Prove the page and its dialogs are the design, in every state, without a person looking.
**Treatment:** `ImplementationsParityTests`, one case per state, through the harness of D02 T01 §13, with fixture scan and fake helio setup results so actions complete off line.
**Chrome:** None: rendered off screen.

**Build order:**

1. Run every state. Done when: `ImplementationsParityTests` reads the `impl-*` states and renders each with its actions, the fixture standing in for scan, setup and git.
2. Pass. Done when: every state passes geometry, style, text and pixels, and a failure leaves its images in `parity-out/`.

- [ ] Write `ImplementationsParityTests` as a theory over the `impl-*` ids. Done when: 15 cases are discovered. Cheaper substitute: a hand-picked subset.
- [ ] Give the fixture source scripted results for upgrade, add and scan that turn rows current as the design does (`effective` in the source). Done when: `impl-upgraded-light` and `impl-added-light` reach their reference rows. Cheaper substitute: rendering only states with no action.
- [ ] Fix every failing element at its owning control until all pass, never by changing a reference. Done when: `python3 tools/console_build.py --parity --filter ImplementationsParityTests` exits 0. Cheaper substitute: loosening a threshold.
- [ ] Run the design check of `docs/design-check-prompt.md` on the 15 renders against the references, and fix its findings. Done when: it ends `DESIGN: clean`. Cheaper substitute: none.
- [ ] Commit: `console: Implementations page matches its design`

**Test checkpoint:** `python3 tools/console_build.py --parity --filter ImplementationsParityTests` exits 0 with 15 passing, and fails when the upgrade button is the primary blue.

## Verification

- `python3 tools/console_build.py --test` and `--parity` exit 0, and the 15 implementations states pass.
- On the real machine, the installed console lists the folders under `~/impossible` and `D:\GitHub` with their wiring, upgrades a scratch copy of a wired folder to current through `helio setup --upgrade`, adds Heliograph to a scratch git folder, commits only when the box is ticked, and the badge counts what is old.
- `python3 scripts/todo-graph.py validate` and `python3 scripts/todo-graph.py plan --check` pass.
