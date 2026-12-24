---
schema_version: 1
id: console-messages
domain: 02-console
status: active
title: "TODO-02 -- Console Messages page"
---

# TODO-02 -- Console Messages page

> **Goal:** The Messages page is built one to one with `design/console/reference/messages-*`: lanes with badges in the navigation, the signal map with its beams and its behaviour at scale, the tabs, list and log, the reader with Answer, Mark seen and Copy id, the status bar, and the tray icon, each proven off screen against its reference states.

> **Current state:** Measured 2026-11-30 at `17c7844`. Nothing of the page exists. Its design is `design/console/source/Console.dc.html`, rendered into 12 `messages-*` states in `design/console/reference/`, with the sample data in `design/console/fixture.json`. The foundation (window shell, themes, runner, readers, refresh loop, fixture source, parity harness) is planned in `todo/02-console/TODO-01-console-foundation.md`; `helio lanes`, the operator log (steps, seen marks, unread targets) and `helio feed` are planned in `todo/01-heliograph/TODO-02-console-feeds.md`.

## Inputs

- `design/SPEC.md`: "Messages page" (every subsection), "Data and truth", "Parity ids", "Visual parity tests", "Copy".
- `design/console/source/Console.dc.html` (layout, copy, the `ICON` paths), `design/console/reference/messages-*.png` and `*.json`, `design/console/states.json`, `design/tokens.json`.
- `docs/specs/2026-11-30-heliograph-console-design.md`: "Console data flow".
- -> XREF: D02 T01 §13 -- the parity harness every surface section here proves itself with.
- -> XREF: D01 T02 §5 -- `seen_by` drives the unread dots and Mark seen's read-back.

## Outcome

- The navigation lists every lane under WINDOWS or WSL with its avatar, sessions, SILENT mark and unread badge, plus All lanes and search.
- The signal map draws pins, hub, lines and routes as the references show, moves a beam for every message that lands, and stays readable with many lanes.
- Inbox, Sent, Jobs and Log show the lane's messages and events; the reader shows one message and its job chain.
- Answer sends through `helio answer`, Mark seen through `helio show`, and Copy id copies; each result shows in the reader's note.
- The status bar and tray show the newest event and the unread totals; a NOW message raises a toast.
- `MessagesParityTests` passes all 12 `messages-*` states.

**Adjacency:** list=applicable @ D02 T02 §7; document=not-applicable (nothing is printed or filed; Copy id is the one way out); settings=applicable @ D02 T02 §1; reporting=applicable @ D02 T02 §8; notifications=applicable @ D02 T02 §14; permissions=not-applicable (the operator's own console; helio refuses what a lane may not do, and the refusal is shown, D02 T02 §10); audit=applicable @ D02 T02 §8; exchange=not-applicable (no import or export); reverse=not-applicable (a sent answer and a seen mark are permanent in the engine by design)

**Adjacency rationale:** The message list is the list (§7) and the log is the report and the trail (§8). The selected lane is the one setting this page adds, kept in settings (§1). The tray toast for NOW is the notice (§14). An answer and a seen mark cannot be taken back in Heliograph, which the SPEC keeps; Answer shows its text before sending and Mark seen names the lanes it marks.

## Implementation Order

| Order | Section | Deliverable | Depends On | Status |
| ----- | ------- | ----------- | ---------- | ------ |
| 1 | §1 | Lanes in the navigation with badges | D02 T01 §10, D02 T01 §11 | [ ] |
| 2 | §2 | Search everything | §1 | [ ] |
| 3 | §3 | Signal map layout and routes | §1 | [ ] |
| 4 | §4 | Signal map beams | §3 | [ ] |
| 5 | §5 | Signal map at scale | §3 | [ ] |
| 6 | §6 | Tabs with counts | §1 | [ ] |
| 7 | §7 | Message rows for Inbox, Sent and Jobs | §6 | [ ] |
| 8 | §8 | Log tab | §6 | [ ] |
| 9 | §9 | Reader of one message | §7, D01 T02 §26 | [ ] |
| 10 | §10 | Answer composer | §9 | [ ] |
| 11 | §11 | Mark seen | §9 | [ ] |
| 12 | §12 | Copy id | §9 | [ ] |
| 13 | §13 | Status bar line and tray totals | §1 | [ ] |
| 14 | §14 | Tray icon and NOW toast | §13 | [ ] |
| 15 | §15 | Messages parity states | §2, §4, §5, §8, §10, §11, §12, §14, D02 T01 §13 | [ ] |

## 1. Lanes in the navigation with badges

The navigation's lane list: All lanes, then lanes grouped WINDOWS and WSL, each with avatar, name, project, sessions, SILENT mark and unread badge; selecting one drives the page.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-owner-dark.png`, `messages-all-lanes-light.png` (elements `nav.all`, `nav.lane.*`), `design/SPEC.md` "Lanes in the navigation"
**Job:** See at a glance which lane has something waiting, how urgent, and whether a job went silent, and pick one.
**Treatment:** A `ListBox` with a custom item template and group headers styled from the tokens; badges as `Border` with `CornerRadius` 11.
**Chrome:** Inside the navigation pane between the search field and the Implementations link.

**Build order:**

1. Model. Done when: `LaneListViewModel` builds groups from the snapshot: WINDOWS then WSL (a lane with sessions on both under WSL), lanes in fixture order within a group, All lanes first.
2. Draw and select. Done when: items match the reference boxes and colours, and selecting one sets the page's lane and keeps it in settings.

- [ ] Write `LaneListViewModel` in `console/src/Heliograph.Console/Messages/` from `LaneInfo` (sessions line `claude · WSL + codex · WSL`, unread, NOW, SILENT for the sender or owner of a silent job). Done when: `LaneListTests.Groups_and_counts_match_fixture` passes against `FixtureSource`. Cheaper substitute: counting unread from messages in the view model.
- [ ] Build `Messages/LaneList.xaml` with AutomationIds `nav.all` and `nav.lane.<lane id>`, avatar letters C, X, A in the `nav-avatar` colours, the SILENT triangle path from the source, and the badge in `badge-unread` or `badge-now`, hidden at zero. Done when: the boxes of `nav.lane.*` in `messages-light.json` are met within 2 px in a layout test. Cheaper substitute: an emoji or text warning sign.
- [ ] Show the selection with the `nav-selected` fill and the 3 by 20 `selection-bar`. Done when: `messages-owner-dark` selection colours are met. Cheaper substitute: the default ListBox highlight.
- [ ] Sum All lanes' badge over every lane. Done when: it reads 9 with the fixture. Cheaper substitute: none.
- [ ] Keep the selected lane in `ConsoleSettings.SelectedLane` and restore it, falling back to All lanes when it is gone. Done when: `LaneListTests.Selection_is_kept_and_falls_back` passes. Cheaper substitute: always starting on the first lane.
- [ ] Expose SelectionItem on each item's AutomationPeer. Done when: the harness selects `nav.lane.owner` in `messages-owner-dark`. Cheaper substitute: none.
- [ ] Bind every badge to `Freshness`: `Waiting` shows `Waiting for the store.` in place of the lanes, `Stale` draws the badges in `nav-text-2` with their last numbers, and a good read restores them. Done when: `LaneListTests.Stale_greys_badges_and_recovers` and `LaneListTests.Waiting_before_first_read` pass with a scripted refresh. Cheaper substitute: greying the store card only.
- [ ] Commit: `console: lanes in the navigation with badges`

**Test checkpoint:** `python3 tools/console_build.py --test --filter LaneListTests` exits 0, and `Groups_and_counts_match_fixture` fails when NOW is taken from the newest message instead of the unread ones.

## 2. Search everything

The search field filters lanes and the list by lane, subject, body, id and path as you type.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png` (element `nav.search`), `design/SPEC.md` "Lanes in the navigation"
**Job:** Find a message or a lane by any word of it without scrolling.
**Treatment:** A `TextBox` with the search glyph, placeholder `Search everything`, styled from the tokens.
**Chrome:** In the navigation under the header.

**Build order:**

1. Filter. Done when: a query keeps lanes whose name contains it, and list rows whose lane, subject, body, id or about contains it, case-insensitive.
2. Clear. Done when: Escape clears the field and the filter, and an empty result shows `Nothing here.`

- [ ] Build `Shell/SearchBox.xaml` (`nav.search`) with the placeholder and glyph from the source. Done when: its box and colours match `messages-light.json`. Cheaper substitute: an unstyled TextBox.
- [ ] Apply the query in `LaneListViewModel` and the list view model of §7 through one `SearchFilter` in Core. Done when: `SearchTests.Matches_lane_subject_body_id_and_about` passes. Cheaper substitute: subject only.
- [ ] Match the note of each step too (`note` in `steps`, D01 T02 §26), so that why a job was refused or closed is found by typing a word of it. Done when: `SearchTests.Matches_the_note_of_a_step` types a word that stands only in the note of a refusal and finds that job alone. Cheaper substitute: the subject and body alone, which hold no reason.
- [ ] Handle Escape and the empty result text. Done when: `SearchTests.Escape_clears_and_empty_shows_nothing_here` passes. Cheaper substitute: none.
- [ ] Commit: `console: search everything`

**Test checkpoint:** `python3 tools/console_build.py --test --filter SearchTests` exits 0, and fails when the body is left out of the match.

## 3. Signal map layout and routes

The map's static drawing: the navy pane, title and hints, WINDOWS and WSL pins, the store hub, the seam, one Bezier line per lane, the selected message's route in its kind colour, and fading of lanes that never talked to the selected one.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-owner-dark.png`, `messages-all-lanes-light.png` (elements `map`, `map.store`, `map.pin.*`), `design/SPEC.md` "Signal map"
**Job:** See who talks to whom through the store, and which lanes matter for the one selected.
**Treatment:** A `Canvas` of 900 by 250 centred in the pane; pins as templated `Button`s; lines as `Path` with `BezierSegment` from `MapLayout` in Core.
**Chrome:** The navy `map` pane under the title strip, the same in both themes.

**Build order:**

1. Lay out. Done when: `MapLayout` in `console/src/Heliograph.Console.Core/Map/` gives pin boxes and line paths for any lane set: Windows pins at x 0, WSL pins at x 710, rows 52 apart centred on y 125, lines from the pin edge to the hub edge with control points at x 300 and 600 (source `Console.dc.html`).
2. Style. Done when: line width, colour and opacity, and pin opacity follow `design/SPEC.md` "Signal map" for the selected lane and message.

- [ ] Write `MapLayout` with the geometry of the source's `links` and `pins`. Done when: `MapLayoutTests.Fixture_pins_match_reference` matches the six `map.pin.*` boxes of `messages-light.json` (offset by the pane origin). Cheaper substitute: hand-placed pins.
- [ ] Build `Messages/SignalMap.xaml` (`map`, `map.store`, `map.pin.<lane>`) with the title `Signal map`, both hints, `WINDOWS` and `WSL` labels, the seam and the hub (mark, `Store`, `<n> messages`). Done when: the static parts match `messages-light` within the parity limits. Cheaper substitute: an image of the map.
- [ ] Set width (2 plus messages in the last hour, at most 8), colour (`map-kind` of the selected message on its route at 0.9, else `map-line-idle` at 0.35) and fading (0.12 lines, 0.45 pins) from `MapStyle` in Core. Done when: `MapLayoutTests.Route_and_fade_follow_selection` passes. Cheaper substitute: one colour for every line.
- [ ] Select a lane by a pin (Invoke pattern). Done when: invoking `map.pin.owner` gives the `messages-owner-dark` hint text. Cheaper substitute: pins that only look clickable.
- [ ] Grey the pin badges with the navigation's while `Freshness` is stale. Done when: `MapLayoutTests.Stale_greys_pin_badges` passes. Cheaper substitute: none.
- [ ] Commit: `console: signal map layout and routes`

**Test checkpoint:** `python3 tools/console_build.py --test --filter MapLayoutTests` exits 0, and `Fixture_pins_match_reference` fails when WSL pins are placed at x 700.

## 4. Signal map beams

A beam runs out along the sender's line and in along each receiver's line for every message less than 10 minutes old, merged when they come together, and still when animations are off.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png` (beams drawn still at line starts), `design/SPEC.md` "Signal map", `design/tokens.json` `motion`
**Job:** Feel the movement: see a message land and travel without reading a list.
**Treatment:** A second `Path` per line, 4 thick, with `StrokeDashArray` 4.5 80 (WPF dashes are in stroke widths: 18 px and 320 px) and a `DoubleAnimation` on `StrokeDashOffset`, 1.9 s, in `beam-out` or `beam-in`.
**Chrome:** Inside the map, over the lines.

**Build order:**

1. Decide which lines beam. Done when: `BeamPlan` in Core returns, for the snapshot and the clock, out and in beams per lane for messages newer than 10 minutes, at most one per line per 500 ms.
2. Animate. Done when: beams run when Windows animations are on and are drawn still at the line start when off (`SystemParameters.ClientAreaAnimation`) and in tests.

- [ ] Write `BeamPlan` with the 10-minute window and the 500 ms merge (tokens `motion`). Done when: `BeamTests.Recent_messages_beam_out_and_in` passes with the fixture clock (owner out, apps in, main out, all four `impossible/all` lanes in). Cheaper substitute: beaming every message ever sent.
- [ ] Start a beam when the refresh loop adds a message, keyed by message id so a full read does not restart it. Done when: `BeamTests.Full_read_does_not_restart_beams` passes. Cheaper substitute: restarting on every snapshot.
- [ ] Honour `SystemParameters.ClientAreaAnimation` and the harness's freeze. Done when: `BeamTests.Animations_off_draws_still` passes and measures the still dash at 18 px along its line. Cheaper substitute: always animating, or a dash array in pixels, which WPF draws 72 px long.
- [ ] Commit: `console: beams for messages that land`

**Test checkpoint:** `python3 tools/console_build.py --test --filter BeamTests` exits 0, and `Recent_messages_beam_out_and_in` fails when the window is 1 minute.

## 5. Signal map at scale

With many lanes the map stays readable and nothing overlaps: pins turn compact past 4 a side, at most 6 fit a side, and lanes fold into quiet, project and more pins in that order.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/SPEC.md` "Signal map" (at scale), `design/tokens.json` `size` (`map-pin-compact-height`, `map-row-compact`, `map-pins-per-side`), the pin style of `design/console/reference/messages-light.png`
**Job:** Keep the map useful when 50 folders and dozens of lanes are talking.
**Treatment:** The pin template in a compact form (30 high, avatar 22) at rows 34 apart; folded pins read `+<n> quiet lanes`, `<project> · <n> lanes` or `+<n> more`.
**Chrome:** Inside the map.

**Build order:**

1. Fit. Done when: `MapGrouping` in Core gives at most 6 pins a side, compact past 4, folding quiet lanes first, then projects, then the rest into `+<n> more`.
2. Open. Done when: a project pin expands in place and `+<n> more` opens a list of its lanes, each selectable.

- [ ] Write `MapGrouping` with the three folds in order (quiet: no message in the last hour, no unread, no silent job). Done when: `MapScaleTests.Folds_in_order` passes on generated snapshots of 1 to 40 lanes a side. Cheaper substitute: a scroll bar on the map.
- [ ] Lay out compact pins at 34 px rows centred on y 125, so 6 pins span 204 px inside the 250 px drawing. Done when: `MapScaleTests.No_overlap_and_in_bounds` asserts no two pin boxes intersect and every box is inside the drawing for 1 to 12 lanes a side. Cheaper substitute: 40 px pins at 34 px rows, which overlap.
- [ ] Expand a project pin in place and open `+<n> more` as a list, both through the Invoke pattern. Done when: `MapScaleTests.Projects_expand_and_more_lists` selects a lane from each. Cheaper substitute: a fixed top six.
- [ ] Commit: `console: signal map at scale`

**Test checkpoint:** `python3 tools/console_build.py --test --filter MapScaleTests` exits 0, and `No_overlap_and_in_bounds` fails when compact rows are 30 apart with 40 high pins.

## 6. Tabs with counts

Inbox, Sent, Jobs and Log with counts for the selected lane or for all lanes.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-job-light.png`, `messages-sent-light.png`, `messages-log-light.png` (elements `tabs`, `tabs.*`), `design/SPEC.md` "Tabs, list and log"
**Job:** Switch between what came in, what went out, the jobs, and the log.
**Treatment:** A `TabControl` restyled as the source's underline tabs with count pills.
**Chrome:** Under the map.

**Build order:**

1. Count. Done when: `TabsViewModel` counts Inbox (to the lane), Sent (from it), Jobs (requests and handoffs to or from it) and Log (events naming it); for All lanes every message and event.
2. Draw. Done when: the tabs match the reference boxes; the selected one is semibold with an `accent` underline 2 high.

- [ ] Write `TabsViewModel`. Done when: `TabsTests.Counts_match_fixture` reads 4, 3, 3 and 9 for apps. Cheaper substitute: counting only loaded rows.
- [ ] Build `Messages/Tabs.xaml` with AutomationIds `tabs`, `tabs.inbox`, `tabs.sent`, `tabs.jobs`, `tabs.log`. Done when: the boxes match `messages-light.json`. Cheaper substitute: the default TabControl look.
- [ ] Expose SelectionItem on each tab. Done when: the harness reaches `messages-log-light`. Cheaper substitute: none.
- [ ] Commit: `console: message tabs with counts`

**Test checkpoint:** `python3 tools/console_build.py --test --filter TabsTests` exits 0, and `Counts_match_fixture` fails when Jobs counts heads-ups.

## 7. Message rows for Inbox, Sent and Jobs

The list of messages, newest first, each row with unread dot, avatar, lane, subject, first body line, NOW, state and kind chips and time.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-sent-light.png`, `messages-job-light.png` (elements `list`, `list.row.*`), `design/SPEC.md` "Tabs, list and log"
**Job:** Scan what is waiting and open one.
**Treatment:** A virtualizing `ListBox` with the row template; chips as `Border`s with the kind colour at the theme's chip alpha.
**Chrome:** The left card under the tabs.

**Build order:**

1. Rows. Done when: `MessageListViewModel` gives rows for the tab and lane: the other lane (`to <address>` on Sent), bold subject when unread for the lane, the first body line, chips, time.
2. Select. Done when: selecting a row sets the reader's message; the first row is selected when the lane or tab changes.

- [ ] Write `MessageListViewModel` in `console/src/Heliograph.Console/Messages/`. Done when: `MessageListTests.Rows_match_fixture` reads the four apps Inbox rows in the reference order with their chips. Cheaper substitute: rows without the job state.
- [ ] Build `Messages/MessageList.xaml` (`list`, `list.row.<short id>`) with virtualization on. Done when: the row boxes match `messages-light.json` and 5,000 rows scroll without a frame over 50 ms in `MessageListTests.Virtualizes`. Cheaper substitute: an ItemsControl without virtualization.
- [ ] Select the first row on lane or tab change and keep a selection that is still in the list. Done when: `MessageListTests.Selection_rules` passes. Cheaper substitute: none.
- [ ] Commit: `console: message rows`

**Test checkpoint:** `python3 tools/console_build.py --test --filter MessageListTests` exits 0, and `Rows_match_fixture` fails when rows are sorted oldest first.

## 8. Log tab

Every event newest first, with its event chip and text in the code font, for the lane or all lanes.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-log-light.png` (element `log`), `design/SPEC.md` "Tabs, list and log"
**Job:** See what happened in the store and in what order, including holds and overlaps.
**Treatment:** A virtualizing list with fixed time and chip columns, event colours from the tokens.
**Chrome:** In place of the message list when Log is selected.

**Build order:**

1. Events. Done when: `LogViewModel` builds events from the feed and the operator log (send, take, release, done, refuse, landed, working, overlap, silent) and from the refresh loop's own `held` events, with their text.
2. Draw. Done when: the tab matches `messages-log-light`.

- [ ] Write `LogViewModel` mapping posts and `steps` to send, take, release, landed, done and refuse rows, working and silent changes to their rows, and the refresh loop's `held` events to held rows. Done when: `LogTests.Events_match_fixture` reads the nine apps events and `LogTests.Events_from_captured_feed` reads the captured feed of D02 T01 §8. A message sent to a path names the lane it went to: helio resolves the path when it sends and keeps the lane alone (found in D02 T01 §9), so the line of `17be6d` in the design's source and fixture changes to `impossible/main` and its references are rendered again with `tools/design_reference.py`. Cheaper substitute: messages only, or a `show` call per job, which marks it seen.
- [ ] Build `Messages/LogView.xaml` (`log`). Done when: its box and first rows match `messages-log-light.json`. Cheaper substitute: none.
- [ ] Commit: `console: log tab`

**Test checkpoint:** `python3 tools/console_build.py --test --filter LogTests` exits 0, and `Events_match_fixture` fails when held events are dropped.

## 9. Reader of one message

The reader: subject, kind, urgency and state chips, the from card, the body as written, the job chain, id and about, and the action row.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png`, `messages-job-light.png`, `messages-owner-dark.png` (elements `reader`, `reader.subject`, `reader.from`, `reader.body`, `reader.chain`), `design/SPEC.md` "Reader"
**Job:** Read one message fully, and see where its job stands.
**Treatment:** A `ScrollViewer` card with `TextBlock`s; the body in the code font with `TextWrapping` and selection on.
**Chrome:** The right card under the tabs.

**Build order:**

1. Content. Done when: `ReaderViewModel` gives every field of the selected message and its job chain (`step <n>`, label, who, time, last dot in the state colour).
2. Draw. Done when: the reader matches the references for a heads-up and a job.

- [ ] Write `ReaderViewModel`, drawing the job chain from the message's `steps`, with the note of a step after its name (`Refused: one file per deliverable`), which D01 T02 §26 gives and `JobStep` reads from then on. Done when: `ReaderTests.Job_chain_matches_fixture` reads the chain of 5d3b18 with four steps and the done colour, and `ReaderTests.Chain_from_captured_steps` reads a captured done job. Cheaper substitute: the subject and body only.
- [ ] Build `Messages/Reader.xaml` with AutomationIds `reader`, `reader.subject`, `reader.from`, `reader.body`, `reader.chain`, and times with a UTC tooltip. Done when: the boxes match `messages-light.json` and `messages-job-light.json`. Cheaper substitute: none.
- [ ] Show `Nothing here.` when no message is selected. Done when: `ReaderTests.Empty_state` passes. Cheaper substitute: a blank card.
- [ ] Commit: `console: message reader`

**Test checkpoint:** `python3 tools/console_build.py --test --filter ReaderTests` exits 0, and `Job_chain_matches_fixture` fails when the last dot uses the accent colour.

## 10. Answer composer

Answer opens a composer; Send runs `helio answer` as the selected lane and reports the result in the reader's note.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-answer-dark.png`, `messages-answer-sent-light.png` (elements `reader.answer`, `composer`, `composer.text`, `composer.send`, `composer.cancel`, `reader.note`), `design/SPEC.md` "Reader"
**Job:** Reply to a lane without opening a terminal.
**Treatment:** A card with a label, a multi-line `TextBox` in the code font, Cancel and Send answer.
**Chrome:** Inside the reader, above the action row.

**Build order:**

1. Compose. Done when: Answer shows the composer; Send is disabled while the text is empty; Cancel hides it and keeps nothing.
2. Send. Done when: Send runs `helio answer <id> "Re: <subject>" --json` (the subject kept when it already starts with `Re: `) through the runner's argument list with the text on standard input, as the lane (as `impossible/owner` for All lanes), and shows `Answer sent to <sender> as <lane>.` or helio's refusal from its reply, keeping the text on failure.

- [ ] Write `ComposerViewModel` with `AnswerCommand`, `SendCommand` and `CancelCommand`. Done when: `ComposerTests.Send_disabled_when_empty` passes. Cheaper substitute: always enabled.
- [ ] Call the runner with the identity and body. Done when: `ComposerTests.Sends_through_helio_answer` sees the arguments `answer`, the id, `Re: <subject>`, `--as <lane>` and the body on standard input with a scripted runner, and `ComposerTests.Subject_with_metacharacters_round_trips` sends `Re: "a & b" 100%` unchanged through the fake `helio.exe` of D02 T01 §7. Cheaper substitute: writing a message file, or a shell string.
- [ ] Show success and refusal in `reader.note`, keeping the text on refusal. Done when: `ComposerTests.Refusal_keeps_text` passes. Cheaper substitute: a message box.
- [ ] Build `Messages/Composer.xaml` with the AutomationIds above. Done when: `messages-answer-dark` boxes match. Cheaper substitute: none.
- [ ] Commit: `console: answer a message`

**Test checkpoint:** `python3 tools/console_build.py --test --filter ComposerTests` exits 0, and `Sends_through_helio_answer` fails when the body is passed as an argument.

## 11. Mark seen

Mark seen runs `helio show` as each lane the message is unread for in the view; the badges change only when the next read shows the mark.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-seen-light.png` (elements `reader.seen`, `reader.note`, `nav.lane.apps`), `design/SPEC.md` "Reader"
**Job:** Clear a message from a lane's count without opening a terminal.
**Treatment:** An outlined button that reads `Seen` and disables when nothing is unread.
**Chrome:** In the reader's action row.

**Build order:**

1. Mark. Done when: `SeenCommand` runs `helio show <id> --json --as <lane>` (with `--session <session>` for a session target) from its neutral working folder once for each of the message's `unread_targets` in the current view (relying on D01 T02 §5's neutral-folder `show` verifying repository membership from store sessions for repository-scoped messages), and reports `Marked seen for <lanes>.`
2. Read back. Done when: the dot and badge change only after the refresh loop's next read shows the lane in `seen_by`.

- [ ] Write `SeenCommand` with its targets from `unread_targets` (those of the selected lane, or all of them for All lanes). Done when: `SeenTests.Targets_follow_view` passes, including a one-session message marked with `--session`. Cheaper substitute: a lane-only `show`, which can succeed without writing the session's mark.
- [ ] Request an immediate refresh after the calls and keep the old counts until it lands. Done when: `SeenTests.Badge_waits_for_read_back` passes with a scripted runner whose second read shows the mark. Cheaper substitute: decrementing the badge locally.
- [ ] Read `Seen` and disable when no target is unread. Done when: `SeenTests.Disabled_when_seen` passes. Cheaper substitute: none.
- [ ] Commit: `console: mark a message seen`

**Test checkpoint:** `python3 tools/console_build.py --test --filter SeenTests` exits 0, and `Badge_waits_for_read_back` fails when the badge drops before the read.

## 12. Copy id

Copy id puts the message id on the clipboard and reads Copied until another message is selected.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-copied-light.png` (elements `reader.copy`, `reader.note`), `design/SPEC.md` "Reader"
**Job:** Take an id to a terminal command.
**Treatment:** An outlined button.
**Chrome:** In the reader's action row.

**Build order:**

1. Copy. Done when: `CopyCommand` sets the clipboard through an `IClipboard` (system and test implementations), the button reads `Copied`, and the note reads `Copied <id>.`
2. Reset. Done when: the label returns to `Copy id` and the note clears when another message is selected.

- [ ] Write `CopyCommand` and `IClipboard`, retrying a busy clipboard three times 50 ms apart and reporting `The clipboard is in use; try again.` after. Done when: `CopyTests.Busy_clipboard_is_reported` passes. Cheaper substitute: `Clipboard.SetText` unguarded, which throws when another program holds it.
- [ ] Reset the label and note on selection change. Done when: `CopyTests.Label_and_note_reset` passes, after `CopyTests.Label_and_note_after_copy` reads `Copied` and `Copied <id>.`. Cheaper substitute: none.
- [ ] Commit: `console: copy a message id`

**Test checkpoint:** `python3 tools/console_build.py --test --filter CopyTests` exits 0, and `Busy_clipboard_is_reported` fails without the retry.

## 13. Status bar line and tray totals

The status bar shows the newest event and the unread and NOW totals, from the snapshot.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-light.png` (element `status`), `design/SPEC.md` "Shell"
**Job:** Know what just happened and how much waits, from anywhere on the page.
**Treatment:** The status bar of D02 T01 §11 with bound text.
**Chrome:** The bottom of the Messages page.

**Build order:**

1. Bind. Done when: `StatusViewModel` gives `Latest <time> <event>` and `Tray: <n> unread, <m> NOW` from the snapshot.
2. Prove. Done when: the text equals the reference.

- [ ] Write `StatusViewModel`. Done when: `StatusTests.Text_matches_reference` reads the reference's status text exactly. Cheaper substitute: none.
- [ ] Grey the totals while stale. Done when: `StatusTests.Stale_greys_totals` passes. Cheaper substitute: showing stale numbers as fresh.
- [ ] Commit: `console: status bar line and totals`

**Test checkpoint:** `python3 tools/console_build.py --test --filter StatusTests` exits 0, and `Stale_greys_totals` fails when stale is ignored.

## 14. Tray icon and NOW toast

A tray icon carries the unread total and raises a toast for each new NOW message; clicking either opens the console on that message.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/SPEC.md` "Shell" (`Tray: <n> unread, <m> NOW`), the mark in `brand/icon.ico`
**Job:** Notice an urgent message while the console is in the background.
**Treatment:** `System.Windows.Forms.NotifyIcon` with the Heliograph icon and a tooltip; `ShowBalloonTip` for NOW, shown by Windows as a toast.
**Chrome:** The Windows notification area.

**Build order:**

1. Icon. Done when: `TrayIcon` shows the mark with tooltip `Heliograph: <n> unread, <m> NOW`, and Open and Quit in its menu.
2. Toast. Done when: each NOW message that newly arrives raises one toast `NOW from <lane>: <subject>`; clicking it opens the console with that message selected.

- [ ] Write `Tray/TrayIcon.cs` behind `ITrayHost` so tests use a fake. Done when: `TrayTests.Tooltip_follows_totals` passes. Cheaper substitute: none.
- [ ] Raise one toast per new NOW message id, never for ones already shown or present at start. Done when: `TrayTests.Now_toast_once_per_message` passes. Cheaper substitute: a toast on every refresh.
- [ ] Open and select on toast click, and close to tray on window close with Quit in the tray menu. Done when: `TrayTests.Toast_click_selects_message` passes with the fake host. Cheaper substitute: quitting on close, which stops toasts.
- [ ] Commit: `console: tray icon and NOW toast`

**Test checkpoint:** `python3 tools/console_build.py --test --filter TrayTests` exits 0, and `Now_toast_once_per_message` fails when shown ids are not remembered.

## 15. Messages parity states

All 12 `messages-*` states of `design/console/states.json` pass the off-screen parity harness, so the page is one to one with its design.

**Phase:** 7
**Needs:** dotnet-windows
**Surface:** yes
**Fidelity:** `design/console/reference/messages-*.png` and `*.json` (12 states), `design/SPEC.md` "Visual parity tests"
**Job:** Prove the page is the design, in every state, without a person looking.
**Treatment:** `MessagesParityTests`, one test case per state, through the harness of D02 T01 §13.
**Chrome:** None: rendered off screen.

**Build order:**

1. Run every state. Done when: `MessagesParityTests` reads the `messages-*` states from `states.json` and renders each with its actions.
2. Pass. Done when: every state passes geometry, style, text and pixels, and a failure leaves its images in `parity-out/`.

- [ ] Write `MessagesParityTests` as a theory over the `messages-*` ids of `design/console/states.json`. Done when: 12 cases are discovered. Cheaper substitute: a hand-picked subset.
- [ ] Fix every failing element at its owning control until all pass, never by changing a reference. Done when: `python3 tools/console_build.py --parity --filter MessagesParityTests` exits 0. Cheaper substitute: loosening a threshold.
- [ ] Run the design check of `docs/design-check-prompt.md` on the 12 renders against the references, and fix its findings. Done when: it ends `DESIGN: clean`. Cheaper substitute: none.
- [ ] Commit: `console: Messages page matches its design`

**Test checkpoint:** `python3 tools/console_build.py --parity --filter MessagesParityTests` exits 0 with 12 passing, and fails when the reader's body font is Segoe UI.

## Verification

- `python3 tools/console_build.py --test` and `--parity` exit 0, and the 12 messages states pass.
- On the live store, the installed console shows the same unread counts per lane as `helio lanes`, a new message sent with `helio tell` beams within 3 s, Answer and Mark seen act through helio and read back, and a NOW message raises one toast.
- `python3 scripts/todo-graph.py validate` and `python3 scripts/todo-graph.py plan --check` pass.
