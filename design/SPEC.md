# Heliograph Console: design contract

The Heliograph Console is a WPF program on .NET 11 for Windows that shows the messages and jobs moving between Heliograph lanes, and the folders where Heliograph is set up. This file is the contract for building it one to one with its design. Approved by the owner on 2026-11-30 from the design canvas `Heliograph Console: three WPF directions` (claude.ai artifact `HZzFyNidSMqJffXZzK7M85`), board "Chosen". Revised the same day after the first independent review (`docs/reviews/02-console/console-plan-authoring.md`).

## What binds

The design is held in this repository and nothing here depends on the canvas staying online.

| Source | What it binds |
| --- | --- |
| `design/console/reference/<state>.png` | The pixels of each state: the acceptance image of the parity tests |
| `design/console/reference/<state>.json` | Each parity element's box, colours, border, fonts drawn and whole text |
| `design/console/states.json` | The 27 states, and the actions (by parity id) that reach each one from the start |
| `design/console/fixture.json` | The sample data every state shows: lanes, messages, log, folders and implementations |
| `design/tokens.json` | Every colour, font, type style, space, radius, size and motion value |
| This file | Behaviour, copy, data rules, refusal and error paths, and the parity test method |
| `design/console/source/*.dc.html` | The design source the references are rendered from; read it for any detail above |

When two sources disagree, the reference image and its JSON win for what is drawn, and this file wins for what a control does. A change to the design is made in the source, the references are rendered again with `tools/design_reference.py`, checked with its `--check`, and committed with them; the console never moves away from a reference on its own.

The wiring versions in the fixture (`v2`, `v3`) are sample values. The console shows the numbers `helio version` and `helio setup --check` report; the first release writes wiring 2.

`design/console/source/explorations/` holds the three directions the owner compared (Signal Map, Switchboard, Relay Desk). They are history and bind nothing.

## Units, fonts and window

- One CSS pixel of the design is one WPF device-independent pixel. The references are taken at 96 DPI (scale 100%), and the parity tests render at 96 DPI.
- The UI font is `Segoe UI` (semibold drawn from Segoe UI Semibold, bold from Segoe UI Bold), then `Selawik`; the code font is `Cascadia Code`, then `Cascadia Mono`, then `Consolas`. Each reference element records the fonts its text was really drawn with (`fonts_used`). Text set in the code font is listed in "Copy" below.
- The window opens at 1440 by 940, has a minimum of 1100 by 720, and remembers its size and position. Layout is fluid: the navigation keeps its width (272 to 300) and the content takes the rest, as the source's flex rules say. Parity is measured at 1440 by 940 (Messages) and 1440 by 1000 (Implementations), the reference viewports; a state taller than its viewport is compared at its full height.
- The window draws its own title strip (40 high) with Minimize, Maximize and Close (46 by 40 each) and keeps the system caption behaviour: drag to move, double click to maximize, snap layouts on Maximize hover (the Maximize button answers `HTMAXBUTTON`). The hit-test answers are tested without input; drag and snap themselves are checked by the operator.

## Themes

- The title strip of every page holds the theme switch: Light, Dark and System (`title.theme.light`, `title.theme.dark`, `title.theme.system`), a segmented group 28 high with a sun, moon and monitor icon. The pressed button is filled with `primary` and its text is `on-primary`.
- System follows the Windows app mode (`AppsUseLightTheme`) and changes with it while the console runs, with no restart. Beside the switch, System shows `Following Windows: light` or `Following Windows: dark`; Light and Dark show nothing there.
- The choice is kept in the settings file and read back at the next start. The first start uses System.
- Each theme is one resource dictionary generated from `design/tokens.json` (`color.light` or `color.dark` with `color.shared`). The navigation pane and the signal map are navy in both themes (`shared.nav`, `shared.map`).

## Shell

- Navigation (`nav`), left: header (Heliograph mark, `Heliograph`, `Console`), then on Messages the search field, `All lanes` and the lanes grouped `WINDOWS` and `WSL`, then the `Implementations` link with its badge; on Implementations the `Messages` and `Implementations` items. At the bottom, the store card (`nav.store`).
- `Implementations` on the Messages page and `Messages` on the Implementations page switch pages in the same window, keeping each page's selection; the first visit to Implementations starts a scan.
- Title strip: breadcrumb (`Console / <lane>` or `Console / Implementations`), theme switch, window buttons.
- Status bar on Messages (`status`), 28 high: `Latest` and the newest log event in the code font, and on the right `Tray: <n> unread, <m> NOW`.
- Selection in a list is shown by the `selected` fill and, in the navigation, a 3 by 20 bar in `selection-bar` at the left edge.
- Closing the window keeps the console in the tray; Quit in the tray menu ends it.

## Messages page

### Lanes in the navigation

- One item per lane `helio lanes` reports, grouped by the host of its sessions (`WINDOWS`, then `WSL`; a lane with sessions on both is listed under WSL; a lane with no session under WSL). Each item: agent avatar (letter C, X or A in the agent colour), lane name, project, sessions line (`claude · WSL + codex · WSL`), a SILENT triangle when a job of it is silent for its sender or owner, and the unread badge.
- The unread badge is the engine's count for the lane (its address, its project's `all`, a path it owns, a message for one of its sessions, within the repository scope the message names), never counted in the console. It is `badge-unread`, or `badge-now` when one of them is NOW. No badge at zero.
- `All lanes` shows every message; its badge is the sum of all unread.
- Clicking a lane selects it: the breadcrumb, map, tabs, list and reader follow. The selection is kept in settings.
- `Search everything` filters the lanes and the list by lane name, subject, body, id and path as you type; Escape clears it. An empty result shows `Nothing here.` in the list.
- Before the first good read, the lane list shows `Waiting for the store.`; while the store is stale every badge (navigation and map) is drawn in `nav-text-2` with no number change until a good read.

### Signal map

- A navy pane (`map`) titled `Signal map`, with the hint `<lane> and the lanes it talks to; the rest are faded.` or, for All lanes, `Every lane, and the store between them.`, and on the right `Every message is a file in the store. A beam is one that landed in the last 10 minutes.`
- Inside a 900 by 250 drawing: `WINDOWS` lanes as pins on the left, `WSL` lanes on the right, the store hub (`map.store`, 112 round, the Heliograph mark, `Store`, `<n> messages`) in the middle, and a dashed seam above and below the hub.
- Pins (`map.pin.<lane>`, 190 by 40, rows 52 apart, centred on y 125): avatar, lane and project, SILENT triangle, unread badge. Clicking a pin selects that lane.
- One Bezier line per lane from its pin to the hub. Width: 2 plus the number of messages it sent or received in the last hour, at most 8. A line in the selected message's route takes its kind colour (`map-kind`) at 0.9; others are `map-line-idle` at 0.35; lanes the selected lane never exchanged a message with are faded to 0.12 and their pins to 0.45.
- Beams: when a message file lands, an 18 px dash in `beam-out` runs along the sender's line toward the hub, and one in `beam-in` along each receiver's line away from it, for 1.9 s, repeating while the message is less than 10 minutes old. Several messages on one line within 500 ms make one beam. A WPF dash is measured in stroke widths, so the 4 px beam uses the dash array 4.5 80. With Windows animations turned off, and in the parity tests, a beam is drawn still at the start of its line.
- At scale, per side: with more than 4 pins the pins become compact (30 high, avatar 22, rows 34 apart); at most 6 pins fit a side. Past 6, lanes with no message in the last hour, no unread and no silent job fold into one `+<n> quiet lanes` pin; if still past 6, lanes of one project fold into one `<project> · <n> lanes` pin that opens in place; if still past 6, the last pin is `+<n> more`, which opens a list of the rest. No two pins ever overlap.

### Tabs, list and log

- Tabs (`tabs.inbox`, `tabs.sent`, `tabs.jobs`, `tabs.log`) with counts: Inbox (messages to the lane), Sent (from it), Jobs (requests and handoffs to or from it), Log (events naming it). For All lanes, every message, and every event.
- A list row (`list.row.<short id>`, 58 high): unread dot, the other lane's avatar, the other lane (code font, `to <address>` on Sent), the subject (bold when unread), the first line of the body, then NOW, the job state and the kind as chips, and the time. The newest is first. Clicking selects it for the reader.
- The log (`log`) lists events newest first: time, event chip and the text in the code font. send, take, release, done, refuse, landed, working, overlap and silent come from the engine's change feed (`helio feed`); held is written by the console when a read of the store is held. Event colours are the `event-*` tokens.

### Reader

- `reader.subject`, then the kind, urgency (`NOW` in `now-chip`, `Next`, `Whenever`) and state chips, the from card (`reader.from`: avatar, sender, `to <address>`, time), the body (`reader.body`, code font, as written), the job chain when it is a job (`reader.chain`, from the message's `steps`: `step <n>`, a dot in the state colour on the last step, label, who, time), and `Id` and `About`.
- `Answer` (`reader.answer`) opens the composer (`composer`): `Answer to <sender>`, a text box (`composer.text`), `Cancel` and `Send answer`. Send is disabled while the text is empty. Send runs `helio answer <id> "Re: <subject>"` (the subject kept as it is when it already starts with `Re: `) with the text as the body, as the selected lane (as `impossible/owner`, the operator, for All lanes), through `helio.exe` with an argument list, never a shell, and shows `Answer sent to <sender> as <lane>.` (`reader.note`). A refusal or failure shows helio's own message from its JSON reply in the note and keeps the text.
- `Mark seen` (`reader.seen`) runs `helio show <id>` once for each unread target the engine names for the message in the current view (`--as <lane>`, and `--session <session>` for a message for one session), then shows `Marked seen for <lanes>.`; the badges and dots change only when the next read shows the marks. When nothing is unread it reads `Seen` and is disabled.
- `Copy id` (`reader.copy`) puts the id on the clipboard, reads `Copied` and shows `Copied <id>.` in the note, until another message is selected. A clipboard held by another program shows `The clipboard is in use; try again.`
- Reading a message in the console never marks it seen: only Mark seen does.

## Implementations page

- Header: `Implementations` (`impl.title`), the line `Every folder where Heliograph is set up, how each agent there is wired to it, and whether that wiring is current.`, `Scan now` (`impl.scan`) and `Add Heliograph to a folder` (`impl.add`).
- Watched folders (`folders`): one chip per folder (`folders.chip.<key>`: host, path, `<n> repositories, <m> with Heliograph`, remove). A watched folder is kept as its host, its WSL distribution for a WSL folder, and its absolute path; `~` is resolved to the distribution's home when the folder is added. `+ Add folder` (`folders.add`) turns into a field (`folders.input`), `Watch` (`folders.confirm`, disabled while empty) and `Cancel`. A path with a drive letter is Windows, any other WSL in the default distribution. A folder that does not exist is refused with `That folder does not exist.`, one already watched with `Already watched.` `Watch for new folders` (`folders.watch`) rescans when a folder appears under a watched one. The list is kept in settings.
- The scan checks each watched folder itself and each folder directly under it that holds a `.git` folder or file (a linked worktree or submodule) or a `helio.conf`, once each even when watched folders overlap.
- Filters (`filters.all`, `old`, `partial`, `edited`, `none`, `current`) with counts over every scanned folder, folded ones included, and `Upgrade all <n> old` (`impl.upgradeAll`) when any is old.
- A folder's status: `none` without `helio.conf`; `old` when any point is old (an edited point beside it is left alone by the upgrade); `edited` when no point is old and one was changed by hand; `partial` when an agent is not wired; else `current`.
- The table: one row per folder (`row.<key>`) with folder, host, lane (`not set up` when none), and for Claude, Codex and Antigravity a wiring chip (`v<n>`, `v<n> old`, `unversioned`, `edited`, `not wired`) and `<n> live` or `no session`; at the right, `v<n> current`, `Upgrade to v<n>` (`row.<key>.upgrade`), `Wire <n> more` (`row.<key>.wire`), `Edited by hand` (`row.<key>.edited`, no action: the owner decides) or `Add Heliograph` (`row.<key>.add`).
- Under All and Current, the first three current folders are rows and the rest fold into `<n> more current implementations in <folder>.` with `Show all` (`impl.showAll`), which lists them as chips, and `Hide`.
- Expanding a row (`row.<key>.expand`) lists its wiring points (`row.<key>.points`): agent, file, what it does, and its state; files that mention helio but that setup does not write show `mentions helio` and carry no version. Under them, the live session line.
- The upgrade dialog (`dialog.upgrade`): `Upgrade <name> from <old> to v<n>`, the folder and `runs helio setup --upgrade on that folder`, one line per file with its agent and lines added and removed, the diff of the first file, the commit box (`Commit the change on each repository's main branch`, off each time the dialog opens), `Cancel` and `Upgrade <n> files`. Upgrade all lists every file of every old folder; each folder is upgraded on its own and one that fails leaves the others done.
- The add dialog (`dialog.add`): folder field and `Browse`, what was found there, Project, Lane and Repository name, the three agents with what each wiring does, `FILES IT WRITES` with new or merged per file, the commit box, `Cancel` and `Add Heliograph` (disabled with no folder). `Wire <n> more` opens it for that folder with only the missing agents ticked and the identity read only.
- Commit: before setup runs, the console asks git on the folder's host whether any file setup will touch has uncommitted changes; if so the commit box is disabled with `<file> has uncommitted changes; commit it yourself.` A commit adds and commits only the files setup reports written, on `main`, with `heliograph: wiring <n>`, and shows git's refusal as it is.
- After any setup result, success, refusal or failure, the folder is checked again and its row redrawn from that check. A note (`impl.toast`) says `Upgraded <n> folder(s) to v<n>; the changes are not committed.`, `... and committed on main.`, `Heliograph added; the changes are not committed.`, or helio's or git's own refusal.
- The navigation badge reads `<n> old`, or `all current`.

## Data and truth

- The console reads the store only through `helio` with `--json`, and wires folders only through `helio setup`. It never reads or writes a store file or a wiring file itself, so the engine stays the one owner of the store format, the one-taker rule, the unread rules and the wiring templates.
- It runs `helio.exe` of the Windows install (`%LOCALAPPDATA%\Heliograph`) directly with an argument list and no shell, and the store that `helio.store` beside it names, from a neutral working folder with `HELIO_AS` and `HELIO_SESSION` cleared for operator reads.
- Counts, unread marks, SILENT and job states are taken from the latest read and never counted up inside the console.
- Refresh: a folder watcher on the store is a hint only (a read 250 ms after a change); every 2 s the console reads `helio lanes` and the change feed from its cursor (which overlaps the previous read, every change upserted by its identity); every 60 s it reads everything and replaces what it shows. Session liveness comes from the engine.
- Freshness: the store card says `Store OK, checked <time>`. When a read fails (exit 3, a held folder, helio missing), it says `Stale since <time>, retrying` in `silent`, the badges turn grey, and nothing shows a number the console cannot stand behind.
- Times show in local time; hovering a time shows it in UTC.

## Parity ids

Every element marked `data-parity="<id>"` in the design source carries `AutomationProperties.AutomationId="<id>"` in the console, with the same box. Ids with `<lane>`, `<key>` or `<short id>` take the lane id, the folder key (`row.<id>` uses the implementation id of the fixture) or the part of the message id after the dash. The full list per state is the `elements` object of its reference JSON.

## Visual parity tests

- The parity tests build each page's root element (never a shown window), load `design/console/fixture.json` through the fixture data source with its fixed clock, set the theme and the Windows app mode the state names, apply the state's actions through UI Automation patterns on each named element's AutomationPeer (Invoke, Toggle, SelectionItem, and Value for `["set", id, text]`), never simulated input, freeze beams at the start of their lines, and render with `RenderTargetBitmap` at 96 DPI at the reference size.
- No test shows a window, takes focus, moves the mouse or sends a key, so a test run never interrupts the person at the machine.
- For each state the test compares:
  - Geometry: every element of the reference JSON is found by AutomationId, and its box in the render is within 2 px of the reference in x, y, width and height.
  - Style: background, foreground and border colours within 6 per channel of the reference JSON; font family (the reference's `fonts_used` where it has them), size and weight equal.
  - Text: equal in whole, after joining whitespace.
  - Pixels: per element box, at most 3% of pixels differ by more than 24 per channel (text drawn by another engine differs at its edges); over the whole image, at most 2%. These limits are calibrated once against real controls (D02 T01 §13); a change to them is recorded here with its evidence.
- A failing state writes the render, the reference and a difference image to the scratch folder and names the elements that failed.

## Copy

All copy is in the source and the references, and is used as written. Text in the code font: lane addresses and ids, paths and file names, the store path, times in lists and the log, message bodies, the diff, and the breadcrumb lane.

## Out of scope for this contract

Take, Release, Done and Refuse are not in the console; jobs are worked from the terminal. The console has no settings page beyond the theme switch and watched folders. Messages are not composed except as an answer.
