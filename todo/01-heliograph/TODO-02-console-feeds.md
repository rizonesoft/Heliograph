---
schema_version: 1
id: console-feeds
domain: 01-heliograph
status: active
title: "TODO-02 -- Console feeds and setup in the engine"
---

# TODO-02 -- Console feeds and setup in the engine

> **Goal:** `helio` gives the Heliograph Console everything it shows and does, so the console never reads a store file or a wiring file itself: the program and wiring version, every lane with its sessions, hosts and counts, job steps and unread targets, a change feed that stays true across hosts, and `helio setup` to check, add and upgrade Heliograph's wiring in any folder without ever overwriting a person's edit or writing outside the folder.

> **Current state:** Measured 2026-11-30 at `17c7844`. There is no version command (`app.json` holds `0.0.0`). `helio.conf` refuses any line but project, lane, repository, silent and path (the `helio.conf` loop in `engine/place.c`). Session records (`format_session`, `place_parse_session`, `place_each_session` in `engine/place.c`) hold time, order, agent, repository and session, and `end: yes`, which marks a complete record on every write, not an ended session; they name no host. `helio log --json` (`json_message` in `engine/helio.c`) gives one `seen` for the caller and the job's current state, taker and landed commits, with no step history and no `--since`; errors come back inside the JSON reply as `error` and `code` (the `fail` and reply code near the top of `engine/helio.c`). The engine writes JSON (`engine/json.c`) but cannot read it. Nothing wires a folder: 47 folders under `~/impossible` and 3 under `D:\GitHub` carry `helio.conf`, the Claude hooks (94 entries, one form) and the `AGENTS.md` rule (42, one form), with no version anywhere.

## Inputs

- `docs/specs/2026-11-30-heliograph-console-design.md`: "Decisions" and "Engine additions" govern every section.
- `design/SPEC.md`: "Lanes in the navigation", "Reader", "Implementations page" and "Data and truth" say what the console reads and writes through these commands.
- `docs/specs/2026-11-23-heliograph-design.md`: the store, sessions, reader rules and the one-taker rule that must not move.
- `engine/helio.c` (commands, `json_message`, `may_see`, `show`), `engine/place.c` (`helio.conf`, sessions), `engine/store.c` (posts, steps, seen marks), `engine/json.c`, `src/plat_linux.c` and `src/plat_windows.c` (the only system calls), `tests/test_helio.py` (every proof, `DocsMatchProgram` among them).
- `docs/reviews/02-console/console-plan-authoring.md`: the review whose findings shaped §4 to §6 and §10 to §12.
- -> XREF: D02 T01 §8 -- the console reads `version`, `lanes`, the operator log and `feed` JSON written here.
- -> XREF: D02 T02 §11 -- Mark seen uses `unread_targets` and reads the marks back.
- -> XREF: D02 T03 §3 -- the scanner runs `helio setup --check` on each folder.
- -> XREF: D02 T03 §9 -- the upgrade dialog runs `helio setup --upgrade`.
- -> XREF: D02 T03 §12 -- the add dialog runs `helio setup` with the chosen agents.

## Outcome

- `helio version --json` names the program version and the wiring version it writes.
- `helio lanes --json` lists every lane with its sessions (agent, hosts, repository, live) and its unread, NOW, open, silent and overdue counts by the engine's reader rules.
- The operator's `helio log --all --json` gives each message `seen_by`, `unread_targets` and, for a job, `steps`, writing no seen mark; `helio feed --json --since <cursor>` gives every change since a cursor in one envelope, overlapping so no late change is lost.
- `helio setup --check <folder> --json` classifies every point and the folder (current, old, partial, edited, none); `helio setup` adds what is missing and `helio setup --upgrade` rewrites old points, refusing before writing, never writing outside the folder or over a concurrent or hand edit, and finishing on a second run what an interrupted one left.
- The `wiring:` parser is installed on both hosts (phase 4 closeout) before any writer exists (phase 5).

**Adjacency:** list=applicable @ D01 T02 §4; document=not-applicable (the commands give JSON to a program and text to a terminal, nothing a person files); settings=applicable @ D01 T02 §2; reporting=applicable @ D01 T02 §4; notifications=not-applicable (no new notice: the console shows the counts these commands report); permissions=applicable @ D01 T02 §10; audit=applicable @ D01 T02 §6; exchange=applicable @ D01 T02 §5; reverse=not-applicable (setup writes plain files in a folder under git and never commits; git restores them)

**Adjacency rationale:** `helio lanes` is the list of lanes and the report of their counts, so the console never counts. The one new setting is the `wiring:` line, read in §2. Containment and conflict refusal are the permission rule of setup (§10). The feed is the trail of every change (§6), and the operator log is the exchange form (§5). Setup never commits, so git is the undo.

## Implementation Order

| Order | Section | Deliverable | Depends On | Status |
| ----- | ------- | ----------- | ---------- | ------ |
| 1 | §1 | Program and wiring version command | -- | [x] |
| 2 | §2 | A wiring line accepted in helio.conf | §1 | [x] |
| 3 | §3 | Hosts recorded in session records | -- | [x] |
| 4 | §4 | Lanes with sessions and counts | §3 | [x] |
| 5 | §5 | Steps, seen marks and unread targets in the operator log | -- | [x] |
| 6 | §6 | Change feed since a cursor | §5 | [x] |
| 7 | §7 | JSON reader with its own check program | -- | [x] |
| 8 | §8 | Wiring templates and point classifier | §1, §2, §7 | [x] |
| 9 | §9 | Setup check of a folder | §8 | [x] |
| 10 | §10 | Contained, conflict-safe wiring writes | §9 | [x] |
| 11 | §11 | Setup that adds missing wiring | §10 | [ ] |
| 12 | §12 | Setup upgrade of old wiring | §11 | [ ] |
| 13 | §13 | Feeds and setup docs reconciled | §4, §6, §12 | [ ] |
| 14 | §14 | Unbounded zero-padded wiring token | §2 | [x] |
| 15 | §15 | Inbox and hook: open requests first | -- | [x] |
| 16 | §16 | Blocking inbox wait and session delivery ack | §15 | [ ] |
| 17 | §17 | Claude Code mod: wake on new work and message pane | §16 | [ ] |

## 1. Program and wiring version command

> **Started:** 2026-11-30T13:55:00Z

The console shows the program version and compares each folder's wiring with the version the installed program writes, so both must come from the program. Today the version lives only in `app.json`.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Give the build the version and the wiring number. Done when: `HELIO_VERSION` (from `app.json`) and `HELIO_WIRING` (2) are compile definitions of every target in `CMakeLists.txt`.
2. Add and document `helio version`. Done when: text and `--json` forms print both values, and the help table, `README.md` and the design's command table list it so `DocsMatchProgram` passes.

- [x] Read `version` from `app.json` in `CMakeLists.txt` with `file(READ)` and `string(JSON ...)` and pass it as `HELIO_VERSION`, with `HELIO_WIRING=2` beside it (spec "Engine additions": wiring 1 is every folder wired before the line existed). Done when: `build.ninja` shows both definitions on the Windows `helio` and `racer` targets and on both native `cc` commands (`add_linux_program`), `app.json` is a configure dependency, and in a scratch copy changing only `app.json`'s version and rebuilding the existing build folder makes both `helio` programs report the new version. Cheaper substitute: a version string typed into `engine/helio.c`, which drifts from `app.json`. **Corrected 2026-11-30 (plan review):** a build log of one program proved one of four compilations.
- [x] Add the `version` row to the command table in `engine/helio.c` and its runner, printing `helio <version>, wiring <n>` and, with `--json`, the reply object with `version` and `wiring`. Done when: `helio version --json` gives `"version": "0.0.0"` and `"wiring": 2`. Cheaper substitute: answering `--version` only, which no `--json` reader can use.
- [x] Answer `version` before anything that reads the folder or the store: `parse` in `engine/helio.c` skips the `helio.conf` lookup for it and `run` answers it first, before the selector checks, the store and any announcement. Done when: `Version.test_version_reads_no_folder_and_writes_nothing` sees exit 0 and the exact line from a folder with a malformed `helio.conf`, with no store named, and with `HELIO_AS` and `HELIO_STORE` naming an initialized store whose files hash the same before and after. Cheaper substitute: answering after `place_open`, so a broken `helio.conf` hides which program is installed. (Plan review P1.) **Corrected 2026-11-30 (Round 1):** it answers before the session variables are resolved too, and the refusal reads `version takes no option but --json`, since it does take `--json`.
- [x] Refuse `--as`, `--store` and every other option but `--json` on `version` with exit 2 (`version takes no option but --json`), as `summary` refuses a lane; `HELIO_AS` and `HELIO_STORE` in the environment are ignored, since a version needs neither. Done when: `helio version --as os/main` and `helio version --store <folder>` exit 2 with that refusal, and `version` exits 0 with `HELIO_AS` set; `Version.test_version_refuses_options_and_words` runs a table of `--as`, `--store`, `--session`, `--for-session`, `--key`, `--due`, `--about`, `--kind`, `--lane`, `--all`, `--now`, `--whenever`, each before and after the command word, plus an extra word (`version takes no words`), checking exit 2 and the text reason, and with `--json` the parsed `error` and numeric `code` 2; an unknown option keeps the program-wide `there is no such option` refusal. Cheaper substitute: ignoring options, which hides a typo. **Corrected 2026-11-30:** said "as `help` does"; `help` accepts `--as` and `--store` (it announces the session, `run` in `engine/helio.c`), so the refusal follows `summary`'s lane refusal instead, and `DocsMatchProgram.run_signature` runs `version` without the harness's `--store`.
- [x] Add `helio version` to the command table of `README.md` and of `docs/specs/2026-11-23-heliograph-design.md`, matching the help line. Done when: `DocsMatchProgram` passes. Cheaper substitute: leaving docs to a later section, which fails this section's full build.
- [x] Prove it in `Version.test_version_names_program_and_wiring` of `tests/test_helio.py`, reading the version from `app.json`, with separate assertions on the real program: exit 0 and exactly `helio <version>, wiring <n>` with nothing on standard error, and with `--json` one JSON object whose `version` is a string and `wiring` an integer and nothing else. Done when: the test passes, and fails when `HELIO_WIRING` is changed to 3 without changing the test.
- [x] Record how the console calls it: `version` takes `--json` alone, never the store the runner passes to other calls, in item 1 of "Console data flow" in `docs/specs/2026-11-30-heliograph-console-design.md` and as a micro-step of D02 T01 §7 with a real-program test. Done when: both say so and `validate` passes. Cheaper substitute: none (a runner that passes the store gets exit 2 on every version read). (Plan review P2.)
- [x] Commit: `version: helio names its version and the wiring it writes`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `Version.test_version_names_program_and_wiring` fails with the `version` row removed.

> **Verified:** 2026-12-05 | §1 | 1960adf9ef57105ec445901b80bbfd8e5bdb8cea
> **Review:** `docs/reviews/d01-t02-s1.json`

## 2. A wiring line accepted in helio.conf

> **Started:** 2026-12-05T19:31:00Z

`helio setup` stamps `wiring: <n>` into `helio.conf` (owner decision 2026-11-30). Every older program refuses an unknown line as damage, so the parser ships here in phase 4 and its closeout installs it on both hosts before phase 5 adds any writer.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Accept the line. Done when: `wiring: <n>` with n from 1 to `HELIO_WIRING` is read into the place, and any other value refuses with the line number.
2. Leave routing untouched, and document. Done when: a `helio.conf` with the line routes and scopes as without it, and the design's `helio.conf` description names the key.

- [x] Parse `wiring:` in the `helio.conf` loop of `engine/place.c` into a new `wiring` field of `place` (initialized to `0` when absent so absent `0`, `wiring: 1` and `wiring: 2` are distinct), refusing a missing, zero, non-numeric, overflowing, trailing-token or too-large value with `format_line_error` and `wiring must be a whole number from 1 to <n>` (using `HELIO_WIRING`). Done when: `racer --place-wiring` calls real `place_open` and reports `wiring=0` (absent), `wiring=1`, and `wiring=2` (failing if only the `p->wiring` assignment is removed); `Places.test_wiring_line_is_read` seeds an addressed message and sees `helio inbox` exit 0 naming its ID for `wiring: 1` and `wiring: 2` (and exit 1 on an empty inbox), and exit 2 with the exact `helio.conf line <L>: wiring must be a whole number from 1 to 2` diagnostic in both text and `--json` (`error` and numeric `code` 2) for `wiring:` (empty), `wiring: 0`, `wiring: x`, `wiring: 3`, `wiring: 18446744073709551617`, and `wiring: 2 extra`. Cheaper substitute: skipping unknown lines, which would accept every typo, or validating without storing `p->wiring`. **Corrected 2026-12-05:** said "exit 3"; `parse` in `engine/helio.c` returns `fail(o.why, 2)` (exit 2) for every `place_open` refusal, matching `Places.test_a_wrong_helio_conf_is_refused`. **Corrected 2026-12-05 (plan review):** added direct `place_open` field check (`racer --place-wiring`), seeded message for exit 0, exact line/range text and JSON refusal checks, and uint64 wraparound (`2^64 + 1`) refusal.
- [x] Add `wiring` to the "expected project, lane, repository, silent or path" message in `engine/place.c` (so it reads `expected project, lane, repository, silent, wiring or path`). Done when: an unknown key names all six keys. Cheaper substitute: none.
- [x] Prove routing, repository scope and silence threshold unchanged in `Places.test_wiring_line_changes_no_routing`: run the two-repository routing fixture (`repository: repo-a` and `repo-b`, owned path and unowned path) with and without `wiring: 2` comparing both `to:` and `repository:`, and put `wiring: 2` after `silent: 60` verifying both `racer --place-wiring` reports `silent=60` and the clock-controlled silence alert does not fire at 30 minutes and fires at 61 minutes. Done when: the test passes, and fails if the parser assigns `wiring` to `silent_minutes`. **Corrected 2026-12-05 (plan review):** expanded from default fixture alone to two-repository scope plus `silent: 60` followed by `wiring: 2` with clock-controlled silence check.
- [x] Describe `wiring:` where `docs/specs/2026-11-23-heliograph-design.md` and `README.md` describe `helio.conf`, stating the accepted range (`1` to `2`), that an absent stamp means unversioned wiring 1, and that both hosts need the reader installed before setup writes the stamp; assert these in `DocsMatchProgram`. Done when: `DocsMatchProgram` passes and checks all three facts in both files. Cheaper substitute: none. **Corrected 2026-12-05 (plan review):** added explicit `DocsMatchProgram` assertions for range, absent meaning, and install order.
- [x] Commit: `place: helio.conf accepts a wiring line`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `Places.test_wiring_line_is_read` fails both when the `wiring:` branch is removed and when only the `p->wiring` assignment is removed from `engine/place.c`.

> **Verified:** 2026-12-05 | §2 | d23e5a60791eb2497f0ebc680bf46164cf29933a
> **Review:** `docs/reviews/d01-t02-s2.json`

## 3. Hosts recorded in session records

> **Started:** 2026-12-06T00:58Z

**Corrected 2026-12-06:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-05T20:32:00Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s3-chain1.md`.

The signal map puts each lane on the Windows or the WSL side by where its sessions run, and the session record does not say.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Name the host in the platform layer. Done when: `p_host()` in `engine/plat.h` returns `windows` from `src/plat_windows.c` and `linux` from `src/plat_linux.c`.
2. Record it. Done when: every session record written carries `host:`, a record merged from both hosts keeps both (across keys and across generation updates of one key), and a record from before this section reads with no host.

- [x] Declare `const char *p_host(void)` in `engine/plat.h` and define it in `src/plat_windows.c` (`"windows"`) and `src/plat_linux.c` (`"linux"`). Done when: both builds link with zero warnings and a fresh process proves each executable records its own host. Cheaper substitute: an `#ifdef _WIN32` in the engine, which breaks its rule of no system knowledge.
- [x] Write `host: <name>` lines in `format_session` of `engine/place.c` (preserving any existing hosts on generation updates in `publish_session_key` and adding `p_host()`), read `host:` in `place_parse_session` into a `hosts` bitmask field of `session_info` (`PLACE_HOST_LINUX`, `PLACE_HOST_WINDOWS`, rejecting bare `host:`, empty `host: `, and any unknown `host:` value as damaged), and union the bitmasks in `merge_record` (`place_session`) and `place_session_repo` (only across the requested repository's own eligible records, never borrowing another repository's host). Extend `print_one_session` in `tests/racer.c` to print `\thosts=<linux,windows|linux|windows|>` for `--read-session` and `--list-sessions`, and add `--read-session-repo <store> <lane> <session> <repo>`. Done when: `Sessions.test_a_session_names_its_host` runs `helio hello`, reads back the exact lane/session/hosts via fresh `racer --read-session` (`linux` on Linux/WSL, `windows` on Windows), and asserts bare `host:`, `host: `, and `host: macos` all fail as damaged. Cheaper substitute: a host guessed from the repository path, or overwriting existing hosts on a same-key generation update. **Corrected 2026-12-05 (plan review):** specified `print_one_session` + `--read-session-repo` read-back contract, scoped `place_session_repo` non-leakage, and rejection of bare `host:` / empty `host: ` / unknown values.
- [x] Prove both union paths independently and prove both hosts in `Sessions.test_hosts_union_across_hosts`: (a) same-key union with a forced CAS retry collision (`hello-create`/`hello-retry`, real WSL+Windows `helio` and `racer.exe` on WSL, verifying the single surviving generation holds both `linux,windows`), (b) cross-key union across two distinct repository keys (each carrying exactly one different host) verified through `racer --list-sessions` (`place_each_session`) returning one named row with `linux,windows`, (c) scoped `place_session_repo` read-back returning `linux` for repo A, `windows` for repo B, and `linux,windows` for unscoped `place_session`, and (d) an unnamed session announcement (`helio hello codex` with no `--session` in a configured repo) verified through `--list-sessions` and `--read-session-repo` with empty `session`, matching `repository`, and exact native host. Done when: both `python3 ../SDK/tools/app_build.py .` (WSL-native, where the real WSL+Windows cross-host case MUST run and not skip) and `python3 ../SDK/tools/prove.py .` (committed tree on Windows) exit 0, and removing either the same-key union or the `merge_record` union fails its respective assertion. Cheaper substitute: proving Linux only, or one assertion that cannot distinguish same-key from cross-key union. **Corrected 2026-12-05 (plan review):** separated same-key CAS union, cross-key `place_each_session` union, and `place_session_repo` isolation, and required both WSL-native `app_build.py` and Windows `prove.py` after commit. **Corrected 2026-12-06 (chain 2 plan review):** added unnamed-session `--list-sessions` and `--read-session-repo` host assertions.
- [x] Prove backward compatibility and the mixed-version rollout boundary in `Sessions.test_a_record_without_host_still_reads`: (a) pre-§3 key-value and legacy timestamp-only session records read back with exit 0, matching identity (including empty `session` on timestamp-only), and empty `hosts=` via `racer --read-session`, (b) document the mixed-version rollout boundary in `docs/specs/2026-11-30-heliograph-console-design.md` (an un-upgraded writer drops `host:` on a same-key refresh leaving empty hosts read without damage, the next upgraded refresh restores its own host, and both hosts upgrade together at Phase 4 closeout), and (c) prove the new-writer -> old-writer -> new-reader -> new-writer recovery sequence (plus a one-time live compatibility run against the installed Phase 3 `helio` `7cc9bec` recorded in the commit/review notes, since the installed binary upgrades at Phase 4 closeout). Done when: the test passes for both legacy formats and the rollout sequence, and `docs/specs/2026-11-30-heliograph-console-design.md` documents the boundary. Cheaper substitute: none. **Corrected 2026-12-05 (plan review):** replaced `helio check` with fresh `racer --read-session` read-back assertions and specified + tested the mixed-version rollout boundary. **Corrected 2026-12-06 (chain 2 plan review):** documented rollout boundary in `docs/specs/2026-11-30-heliograph-console-design.md` and recorded live pre-§3 binary compatibility check.
- [x] Commit: `sessions: a session record names its host`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` (WSL-native, running the real cross-host test without skipping) and `python3 ../SDK/tools/prove.py .` (on the committed tree) both exit 0, and `Sessions.test_a_session_names_its_host` fails with the `host:` write removed.

> **Verified:** 2026-12-06 | §3 | f1c8e71991901a570d1fe9942d6a255f604af1e6
> **Review:** `docs/reviews/d01-t02-s3.json`

## 4. Lanes with sessions and counts

> **Started:** 2026-12-06T02:51Z

The console's badges, SILENT marks, sessions lines and map positions come from one call, counted where the seen marks and reader rules are, so the console never counts.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Add `helio lanes` as an operator command like `summary` (no lane). Done when: with `--as`, `HELIO_AS`, or a folder `helio.conf` lane it exits 2, writes nothing to the store, and without a lane lists every lane that has a session record or a live message.
2. Give each lane its sessions and counts by the engine's reader rules. Done when: the JSON matches the shape below for a store seeded with lane, `all`, path, one-session and repository-scoped messages, seen marks, a silent and an overdue job.

- [x] Add the `lanes` row and read-only runner to `engine/helio.c` (added to `structured[]` in both `run` and `reply_key_for`), refusing any lane identity (`--as`, `HELIO_AS`, or `helio.conf` lane) with exit 2 (`lanes is the operator's command: it takes no lane`) like `summary`, updating `help_text`, `README.md`, `docs/specs/2026-11-23-heliograph-design.md`, and `DocsMatchProgram.run_signature` (`me=None` for `"lanes"`). Done when: `helio lanes --as os/main`, `HELIO_AS=os/main helio lanes`, and `helio lanes` inside a configured repo all exit 2 with the exact text and parsed JSON `error` and numeric `code` 2, an empty store returns exit 1 (`{"lanes":[]}` with `--json`, empty stdout in text), store file names and contents are identical before and after each refusal and a successful neutral `helio lanes` call with the day's snapshot absent, and `DocsMatchProgram` passes. Cheaper substitute: running it as a lane, which would scope it to one project. **Corrected 2026-12-06:** specified exact refusal message, both `structured[]` lists, read-only snapshot-absent proof, empty-store exit 1 (`{"lanes":[]}`), and `DocsMatchProgram.run_signature` update.
- [x] Collect the complete lane set in pass 1 before counting in pass 2: gather lanes from `place_each_session` of `engine/place.c` and from all live messages (`from`, `to`, job `by`/`taker`/`closer`, excluding `project/all`, plus both `<from_proj>/owner` and `<to_proj>/owner` whenever a job has a silent or overdue alert and `<to_proj>/owner` when a targeted-session alert is silent) in `engine/store.c`, one entry per `project/lane` in lexicographical order, skipping concurrently archived messages (`S_REFUSED`, no phantom lane or count), setting `damaged: true` with exit 3 and reason on damaged messages/sessions/thresholds while preserving healthy lanes, and returning exit 3 with the held reason (`held: true` in JSON) on a held folder. Done when: a lane that only received a message is listed with `sessions: []`, `project/all` never appears as a lane, both posting orders (broadcast before and after recipient's first appearance) and both previously unseen cross-project owners count accurately (counting once when sender and owner are the same lane), and `Lanes.test_damage_hold_and_archive_race` proves healthy+damaged, held-folder, and concurrently-archived behavior. Cheaper substitute: single-pass counting or sessions only, which drops early broadcasts, unseen owners, or lanes nobody has opened yet. **Corrected 2026-12-06 (plan review):** required two-pass complete lane discovery, both project owners for cross-project alerts, and discriminating damage/held/archive-race tests.
- [x] Count `unread`, `now`, `open`, `silent`, and `overdue` per lane in pass 2 with the engine's reader and inbox rules: `unread` counts live non-jobs and `OPEN` jobs eligible for the lane (`lane_is_for`, repository-specific membership lookup via `place_lane_sessions_repo` when `m->repository` is non-empty independently of the displayed merged session row, `for_session` target `(lane, for_session)` else untargeted lane/broadcast, `may_see`) whose seen mark is absent (for untargeted messages, either lane-level `seen.<proj>+<lane>` or any session-level `seen.<proj>+<lane>+<32-hex>` of that lane clears it for that lane alone; for `--for-session` messages, only the exact target session mark clears it); `now` counts the subset of `unread` with `urgency == "now"`; `open` counts eligible `OPEN` jobs; `silent` counts silent taken jobs (`watch_classify_job`) for sender/owner (`same(from, lane) || owns(lane, m)`, once per message/lane) plus targeted-session silent alerts (`dest_owns` matching `into_inbox`: non-job checks `!target_seen && !alert_seen && watch_classify_session_silent`, `OPEN` job checks `!alert_seen(now.links) && watch_classify_session_silent` from `now.links > 0 ? now.when : message_time(m)`); `overdue` counts overdue `OPEN`/`TAKEN` jobs for sender/owner, eligible `OPEN` target, or current taker (once per message/lane). Done when: `Lanes.test_counts_follow_reader_rules` seeds direct, `project/all`, `path:`-routed, `--for-session`, multi-repo (session in A and B with B latest, B-only lane, two sessions in A counting once), NOW, named-session `show --session s9` on lane-wide and broadcast messages, target `show` / owner `show` / take / release alert lifecycle, silent, and overdue cases and reads the exact counts. Cheaper substitute: counting by lane address alone or checking only `(lane, "")` seen marks, which miscounts targeted, scoped, and named-session-read messages. **Corrected 2026-12-06 (plan review):** added named-session seen-mark clearing for untargeted messages, repository-specific membership lookup via `place_lane_sessions_repo`, and exact targeted-session alert lifecycle (`target show`, `owner show`, `take`, `release`).
- [x] Write each lane as `{"lane", "sessions": [{"session", "agent", "hosts", "repository", "live", "last"}], "unread", "now", "open", "silent", "overdue"}` inside `{"lanes": [...]}`, with `agent` using explicit `agent` else `found_agent` else `""`, `hosts` as a JSON string array (`[]`, `["linux"]`, `["windows"]`, `["linux","windows"]`), `last` as ISO-8601 UTC from `place_session_repo_when(info, "")`, and `live` true when `last > 0 && (clock_now <= last || (clock_now - last) < silent_us)` using `place_silent_us` for the lane's project (default 120 minutes), whatever `end: yes` says (it marks a complete record). Done when: `Lanes.test_liveness_from_newest_sign_of_life` asserts the complete JSON row (exact `session`, `agent`, `hosts`, `repository`, `live`, and UTC `last`) for fresh, exact-boundary expired (`clock_now - last == silent_us`), refreshed, future-clock (`clock_now < last`), multi-key (latest repository != newest heartbeat), explicit/inferred/unknown agent, hostless legacy, and custom `silent:` threshold cases through the real writer. Cheaper substitute: reading `end: yes` as ended, which marks every session ended. **Corrected 2026-12-06 (plan review):** required full JSON row assertions including exact UTC `last`, multi-key repo/heartbeat split, explicit/inferred/unknown agents, hostless legacy, and future-clock liveness.
- [x] Give a text form with one line per lane (`<lane>  <unread> unread  <open> open  <silent> silent`). Done when: `Lanes.test_lanes_text_form` asserts exact stdout, exit 0, and empty stderr for two sorted lanes with distinct nonzero `unread`, `open`, and `silent` counts. Cheaper substitute: JSON only, which a person at a terminal cannot read. **Corrected 2026-12-06 (plan review):** required exact stdout, exit 0, and empty stderr for two sorted lanes with distinct nonzero counts.
- [x] Commit: `lanes: every lane with its sessions and counts`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `Lanes.test_counts_follow_reader_rules` fails when `for_session` is ignored in the count.

> **Verified:** 2026-12-06 | §4 | 22234cdbefcfb4f6125b6f9e91554c8070fdef75
> **Review:** `docs/reviews/d01-t02-s4.json`

## 5. Steps, seen marks and unread targets in the operator log

> **Started:** 2026-12-06T08:57Z

The reader shows a job's whole chain, and Mark seen needs to know exactly which lane and session a message is unread for; today the log gives only the current state and the caller's own `seen`.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Read history and marks without writing. Done when: the operator's `helio log --all --json` (no lane, run from a folder with no `helio.conf`, `HELIO_AS` unset) gives `seen_by` and `unread_targets` per message and `steps` on jobs (omitted on non-jobs), for live, archived, and interrupted-retry recovered messages, and writes no file.
2. Keep the scoped log as it is. Done when: `log --all` with `--as`, `HELIO_AS`, an inferred repository lane, or a project-only `helio.conf` omits the operator fields and behaves as today, and the existing `ProjectIsolation` and `JsonReading` tests pass unchanged.

- [x] Give each job `steps: [{"n", "what", "lane", "session", "time", "commit"}]` read from its chain and landed marks in `engine/store.c` and `engine/archive.c` (`sent` at `n: 0` from the post with `session: ""` since posts do not record the sender's session, then chain links `0000..links-1` in exact link order preserving transition order even under same-second or backwards clocks, with `landed` marks sorted by `(time, commit)` placed after the latest non-terminal link with `time <= landed.time` and before `done`/`refused` on ties, assigned sequential `n`), honoring `m->archived || now.from_archive` so live posts with archived terminal chains read the authoritative archived chain and merge archived+live landed marks (`steps: null` with `damaged: true` and exit 3 on a damaged chain/landed mark; omitted on non-jobs). Done when: `OperatorLog.test_steps_of_a_done_job` asserts exact `n`, `what`, `lane`, `session`, `time`, and `commit` for live, archived, and interrupted-retry recovered jobs, covering `sent`, same-second `taken`/`released`/`taken`, backwards clock, multiple `landed` commits, owner-initiated `released`, `done`, `refused`, and key absence on a note. Cheaper substitute: the current state only, or sorting chain links by timestamp. **Corrected 2026-12-06 (plan review):** preserved link order for chain transitions, defined `landed` placement and `sent` `session: ""`, added interrupted-retry recovery state, and specified job-only key presence.
- [x] Add `store_seen_marks(store *, const char *id, text *marks)` in `engine/store.c` and `engine/store.h` reading and validating every live and archived lane and session seen mark, never an owner's alert mark (the `~` form), deduplicated and sorted across live and archive; resolve each `<32-hex>` session hash against known sessions for that lane (from `place_each_session`, `m->for_session`, and job steps, falling back to the 32-hex hash if unannounced) and write them as `seen_by: [{"lane", "session"}]` (`[]` when healthy and empty; `null` with exit 3 on an unreadable/damaged mark). Done when: `OperatorLog.test_seen_by_lists_each_mark_once` asserts exact `seen_by` arrays for lane marks, resolved named-session marks, unannounced-session 32-hex hash fallback, deduplicated live+archive marks, archived-only marks on a recovered live post, and exclusion of a real seeded owner alert mark. Cheaper substitute: reading marks in the console, which would duplicate the store format. **Corrected 2026-12-06 (plan review):** added unannounced-session fallback, live+archive dedup, real seeded owner alert exclusion, and `null`+exit 3 on unreadable mark.
- [x] Write `unread_targets: [{"lane", "session"}]`, the readers the message is still unread for by the rules of §4 (two-pass complete lane discovery across `place_each_session` and all live messages, `may_see`, `lane_is_for`, repository-specific membership via `place_lane_sessions_repo`, exact `(lane, for_session)` mark for targeted messages, lane-or-any-session mark for untargeted messages; `[]` for archived messages and non-`OPEN` jobs; `null` with exit 3 when job state, seen marks, or audience/session discovery fails while preserving healthy rows). Also allow `helio show <id> --as <lane> [--session <s>]` from a neutral folder (`!o->here.found`) to mark a repository-scoped message seen when `place_lane_sessions_repo` verifies `lane` has a session in `m.repository`, and note this in D02 T02 §11. Done when: `OperatorLog.test_unread_targets_follow_reader_rules` asserts complete `unread_targets` and `seen_by` arrays before and after a single acknowledgement (verifying an untouched eligible reader remains, an excluded/wrong-repo lane never appears, a mismatched session does not clear a targeted message, broadcast-before-first-appearance and two-repo lanes work, and neutral-folder `helio show` marks a repo-scoped target seen for a verified repo member only), and `OperatorLog.test_partial_failure_and_archive_race` proves exit 3 with `null` fields on a truncated link, an unreadable seen mark, and a damaged session record, plus a paused log/archive race where `into_log` records `emitted` only after appending a complete row so the concurrently archived job appears exactly once with its complete chain and marks. Cheaper substitute: a lane list, recording `emitted` before `log_row` appends, or collapsing unreadable state into `[]`. **Corrected 2026-12-06 (plan review):** added neutral-folder verified repo-scoped `show`, `into_log` archive-race fix, `null` failure semantics with exit 3, and full before/after target assertions.
- [x] Add these fields only to the operator form (`helio log --all --json` with no `--as`, no `HELIO_AS`, and no `helio.conf`), skip `first_call_snapshot` in `run()` for the operator form so it writes nothing even when the day's snapshot is absent, and prove it writes nothing by hashing store file names and contents before and after. Done when: `OperatorLog.test_operator_log_writes_nothing` proves store invariance with the day's snapshot absent and proves field absence separately for explicit `--as`, inherited `HELIO_AS`, inferred repository lane, and project-only `helio.conf` (also asserting a foreign-project row is absent), and `ProjectIsolation` and `JsonReading` pass unchanged. Cheaper substitute: changing `seen`, or checking only an empty caller lane. **Corrected 2026-12-06 (plan review):** added separate checks for all four scoped forms including project-only `helio.conf` foreign-row exclusion.
- [x] Describe the operator `helio log --all --json` invocation and its `steps` (jobs only, `sent` has `session: ""`), `seen_by`, and `unread_targets` fields (including `[]` vs `null` on failure) beside `helio summary` and `helio lanes` under `## Commands` in `README.md`. Done when: `DocsMatchProgram` passes and checks that `README.md` documents the operator invocation, job-only `steps`, `seen_by`, `unread_targets`, and `null` on unreadable state. Cheaper substitute: none. **Corrected 2026-12-06 (plan review):** required substantive documentation assertions beyond keyword presence.
- [x] Commit: `log: the operator's log gives steps, seen marks and unread targets`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `OperatorLog.test_unread_targets_follow_reader_rules` fails when targets are computed by lane address alone.

> **Verified:** 2026-12-06 | §5 | ab2475a906c1ec62d631b873eb8f0664234274a4
> **Review:** `docs/reviews/d01-t02-s5.json`

## 6. Change feed since a cursor

> **Started:** 2026-12-06T21:12Z

**Corrected 2026-12-06:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-06T18:20Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s6-chain2.md`.

**Corrected 2026-12-06:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-06T10:40Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s6-chain1.md`.

The console polls every 2 s. A message id cannot be the cursor (steps and seen marks get no new id, and a post from the other host can land after a newer one), so the feed returns every change since a time cursor, overlapping, each with its identity.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Add `helio feed --json --since <cursor>`. Done when: it gives posts, job steps, landed marks, seen marks, working and overlap records and silent records newer than the cursor, oldest first by `(time, identity)`, each with an immutable `identity` (`post:<id>`, `step:<id>:<link>`, `landed:<id>:<commit>`, `seen:<id>:<lane>[:<hash32>]`, `working:<lane>:<time>:<hash8>`, `overlap:<lane_a>:<lane_b>:<time>:<hash8>`, `silent:<id>:<silent_at>`), its `kind`, its `time` (microseconds) and its `payload`, in the reply object with `changes` and `next`.
2. Stay true and fast. Done when: `next` is 2 minutes behind the newest change (`newest > 120s ? newest - 120s : 0`, or `cursor` on empty/partial-failure reads), so a change written late by the other host still appears in a later read; an unchanged poll on a copy of the live store has median < 300 ms on WSL (`lanes` + `feed`), < 300 ms on Windows (`feed` via `\\wsl.localhost\`), and < 600 ms on Windows NTFS (`lanes` + `feed`), while Windows WSL2 9p combined `lanes` + `feed` is measured and its 2 s console refresh split is owned by `D02 T01 §10` (because full-store `helio lanes` from `D01 T02 §4` reads ~255 unique live files across the WSL2 9p redirector floor of ~1.8 to 2.2 s).

- [x] Add the read-only operator `feed` row (`helio feed [--since <us>]`, refusing `--as`, `HELIO_AS`, or `helio.conf` lane with exit 2 `feed is the operator's command: it takes no lane`, skipping `first_call_snapshot` and `announce_best_effort`, added to `structured[]` in both `run` and `reply_key_for` and `--since` added to `valued[]` in `json_flag`, `reply_key_for`, and `parse`), `--since` parsing (unsigned 64-bit integer microseconds, refusing empty/missing/non-digit/negative/overflow with exit 2 `--since must be a time in microseconds` and refusing `--since` on other commands with exit 2 `--since is only for feed`), and its help, `README.md`, design, and `DocsMatchProgram` rows (`PLACEHOLDERS["<us>"] = "0"`, `"feed"` in operator `me=None`, and `[--since <us>]` stripped in `counts()`). Done when: `Feed.test_since_refuses_a_bad_cursor` checks `--since` before and after `feed`, missing/max-uint64/overflow/bad values, `--since` on other commands, all three lane-identity refusals (text and JSON), exact text rows on populated/empty stores, store invariance after a **successful** first poll of the day with `summary/` absent, and `DocsMatchProgram` passes. Cheaper substitute: accepting any text, or updating only one option parser. **Corrected 2026-12-06 (plan review):** added all three option parsers, `--since` placement, max-uint64, text output, successful-poll read-only proof, and `DocsMatchProgram` harness updates.
- [x] Add `p_list_times`, `p_dir_list_times`, and `p_read_head` in `engine/plat.h`, `src/plat_linux.c`, and `src/plat_windows.c`; persist deterministic immutable `working`/`overlap` events in `feed/` from `watch_working` (flushing any prior `working/<lane>` declaration into its deterministic `feed/<when>-<lane>-<hash8>.working` file before overwriting `working/<lane>`, with `after-working-file` pause hook so an interruption between `working/<lane>` and `record_feed_working` never loses history when a second declaration runs), immutable targeted-post markers (`feed/<id>.target`, with content-free `feed/<id>.pending` pre-marker for keyed sends) and non-target markers (`feed/<id>.nt`), plus immutable take/end span markers (`feed/<id>.take.<kkkk>`, `feed/<id>.end.<kkkk>`, `feed/<id>.seen_at`, `feed/.seeded2`) from `store.c`, `archive.c`, `watch.c`, and `helio.c` (`init`/`hello`/`working`/`announce_best_effort`), and archived-seen events (`feed/<id>.aseen.<hash16>`) from `store_seen_archived` (avoiding `SetFileTime` which is not in Tier 0) so history never disappears between polls; once seeded (`feed/.seeded2`), unchanged polls open zero old `.post` bodies and zero old `.target` markers when no session or gap can cross silence (while unindexed `.post` files lacking both `.target` and `.nt`, on a frozen pre-upgrade store or during a two-host mixed-writer upgrade with `.seeded2` present, use a bounded `<= 4096`-byte header-only `p_read_head` scan so targeted-message silence is never dropped and post bodies up to `MOST_FILE` are never read); open `messages/` via `p_dir_open` + `p_dir_list_times` and continue to `feed/`, `working/`, and `archive/<YYYY-MM>/` when `messages/` is held so independently readable history survives partial failures; use the durable internal `time:` timestamp consistently for `step` and `landed` events across both live and archived reads so archiving never changes a row or drops it across a subsecond cursor. Expose `HELIO_TEST_HOOKS` read logging (`--log-reads <path>` logging `<bytes>\t<path>` in `tests/racer.c`) and `--now` mtime alignment. Done when: `Feed.test_reads_only_new_files`, `Feed.test_chain2_plan_regressions`, and `Feed.test_chain3_plan_regressions` prove via `--log-reads` (with positive control) zero old `.post` opens and zero old `.target` opens on a seeded store, `<= 4096` bytes per unindexed `.post` on a frozen pre-upgrade store with 16 KB bodies, mixed-writer targeted silence with `.seeded2` present, identical `step`/`landed` rows before and after archive across subsecond cursors, interrupted `after-working-file` recovery across two declarations, all 7 change kinds, delayed keyed retry, archived-only seen mark, interrupted move dedup, ordinary archive move producing no fake event, and symlink/junction containment refusal. Cheaper substitute: filtering after reading every file, mutable working files alone, or path-based archive reads. **Corrected 2026-12-06 (chain 3 plan review):** added durable `step`/`landed` timestamps across archive, deterministic `working` preservation before overwrite, `.nt` markers for two-host mixed-writer recovery, `p_read_head` 4096-byte header bound, `.target` silence-window skip, and `messages/` partial-failure continuation.
- [x] Return the overlap: sort `changes` oldest first by `(time, identity)` with strict `event_time > cursor` (an event at `== cursor` is excluded), set `next` to `newest > 120s ? newest - 120s : 0` (zero floor when `newest <= 120s`), and keep repeated changes carrying the same immutable `identity`. Changes arriving outside the 2-minute overlap (`id_us <= cursor` and `mtime_us <= cursor`) are excluded by strict `> cursor` on incremental polls and recovered by full replay (`helio feed --since 0`, reconstructing all transient `feed/` history plus live/archived state) or the console's 60 s full `lanes`/`log --all` refresh for current state. Done when: `Feed.test_late_post_from_other_host_is_seen`, `Feed.test_identities_are_stable`, and `Feed.test_chain3_plan_regressions` assert exact ordered rows, exact numeric `next`, zero floor, subsecond `== cursor` exclusion, `(time, identity)` tie-breaking, late post within 2 minutes appearing on the next read, late posts at exact `next` and `next - 1` excluded on `--since next` and recovered on `--since 0`, and identical identities across polls, late landed marks, and later session resolutions. Cheaper substitute: `next` equal to the newest time or constant `0`. **Corrected 2026-12-06 (chain 3 plan review):** documented and tested exact `next` and `next - 1` late-arrival recovery via `--since 0`.
- [x] Answer exit 1 with `{"changes": [], "next": <cursor>}` when nothing is newer, and exit 3 with `{"changes": [...], "next": <cursor>, "damaged"|"held": true, "error": ..., "code": 3}` on partial failure (preserving healthy changes from independently readable folders such as `feed/` and `archive/` even when `messages/` is held, and keeping `next == cursor` so a retry after release/repair recovers the missed event). Done when: `Feed.test_nothing_new_keeps_the_envelope` and `Feed.test_chain3_plan_regressions` prove empty exit 1 envelope, damaged-file exit 3 with healthy rows preserved and retry-safe `next == cursor` recovering after repair, and Windows held-folder exit 3 on BOTH `archive/` and `messages/` with `held: true`, independently readable rows preserved, and recovery after release. Cheaper substitute: a bare `[]`, returning early before reading `feed/`/`archive/`, or advancing `next` past an unread file. **Corrected 2026-12-06 (chain 3 plan review):** required preserving `feed/` and `archive/` rows when `messages/` is held on Windows.
- [x] Measure 20 unchanged polls (using the returned `next` cursor) on a steady-state seeded copy of the live store from WSL (`lanes` + `feed` and `feed` alone), from Windows via native `helio.exe` on an NTFS copy (`lanes` + `feed` and `feed` alone), and from Windows via native `helio.exe` on the WSL 9p path (`feed` alone and `lanes` + `feed`), and record all medians with their tested commit in the section's run notes. Done when: WSL `lanes` + `feed` median < 300 ms (measured 26.6 ms; `feed` alone 2.6 ms), Windows native 9p `feed` median < 300 ms (measured 188.0 ms via `\\wsl.localhost\`), Windows native NTFS `lanes` + `feed` median < 600 ms (measured 558.0 ms; `feed` alone 39.5 ms), and Windows 9p `lanes` + `feed` median recorded (3,070.9 ms due to full-store `helio lanes` reading ~255 unique live files across the WSL2 9p redirector floor; 2 s refresh split filed in `D02 T01 §10`). Cheaper substitute: assuming it is fast or measuring combined Windows time alone. **Corrected 2026-12-06 (chain 3 plan review):** added explicit Windows NTFS 20-poll procedure and recorded all six medians on tested commit `9545dba` (WSL `feed` 2.6 ms, WSL `lanes` + `feed` 26.6 ms, Windows native NTFS `feed` 39.5 ms, Windows native NTFS `lanes` + `feed` 558.0 ms, Windows native 9p `feed` 188.0 ms, Windows 9p `lanes` + `feed` 3,070.9 ms).
- [x] Commit: `feed: every change since a cursor, with identities`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, `python3 ../SDK/tools/prove.py .` passes native Windows `Feed` tests (including held-archive recovery of a real archived event and archive-junction refusal), and `Feed.test_late_post_from_other_host_is_seen` fails when `next` is the newest time.

> **Verified:** 2026-12-07 | §6 | 024b8b4cf9ccc5cf7d6b69220cfadd80b50f8ba1
> **Review:** `docs/reviews/d01-t02-s6.json`

## 7. JSON reader with its own check program

> **Started:** 2026-12-07T01:23Z

`helio setup` merges two hooks into a `.claude/settings.json` that may hold anything else, so the engine must read JSON, keep what it does not know, and write it back; it is proven directly, before any command uses it.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Read and write JSON. Done when: `json_read` and `json_tree_write` in `engine/jsonread.c` parse and write objects, arrays, strings, numbers (kept as their text, no floating point), true, false and null, refusing anything else with a line number.
2. Prove it directly. Done when: `tests/jsonread_check.c`, built by `CMakeLists.txt` as a test program, reads a file and writes it back, and `JsonRead` tests drive it.

- [x] Add `engine/jsonread.c` and `engine/jsonread.h` (`json_node`, `json_read`, `json_tree_write`, `json_tree_free`) to `CORE` in `CMakeLists.txt`. Done when: both programs build. Cheaper substitute: string search in the file, which breaks on any other layout.
- [x] Add `tests/jsonread_check.c` as a test-only program that round-trips a file. Done when: `JsonRead.test_round_trip_keeps_unknown_keys_and_order` passes on a real `.claude/settings.json` copied from `~/impossible/Calculator`. Cheaper substitute: testing through `setup --check`, which does not exist yet and never writes.
- [x] Keep numbers as their text and refuse depth over 64 and input over 1 MiB. Done when: `JsonRead.test_numbers_round_trip_as_text` (`1.0`, `1e3`, `-0`) and `JsonRead.test_refuses_deep_and_huge` pass. Cheaper substitute: parsing numbers to integers, which changes `1.0`.
- [x] Refuse a byte order mark, a comment or a trailing comma with `not JSON (line <n>)`. Done when: `JsonRead.test_refuses_comments_and_trailing_commas` sees the text. Cheaper substitute: guessing, which can lose a person's settings.
- [x] Commit: `jsonread: read and rewrite a JSON settings file`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `JsonRead.test_numbers_round_trip_as_text` fails when numbers are printed from integers.

> **Verified:** 2026-12-07 | §7 | 8a9653d5954328e1cf2cfdce84dfc6f37a6b100b
> **Review:** `docs/reviews/d01-t02-s7.json`

## 8. Wiring templates and point classifier

> **Started:** 2026-12-07T09:42Z

**Corrected 2026-12-07:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-07T02:11Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s8-chain1.md`.

Every wiring point has an exact text per wiring version; a point's version is the newest whose template it equals, and it is current, old, edited or missing. Files that mention helio and are not wiring points are references.

**Phase:** 4
**Needs:** none
**Surface:** no

**Build order:**

1. Hold the templates. Done when: `engine/wiring.c` holds, for wiring 1 and 2, the `helio.conf` lines, the two Claude hook entries and the `AGENTS.md` rule line, the hook and rule identical in both (measured 2026-11-30: one form each in every wired folder).
2. Classify. Done when: `wiring_classify` gives each point current, old with its version, edited, or missing, deterministically when templates of several versions are equal.

- [x] Write the templates in `engine/wiring.c` and `engine/wiring.h` (hook command `command -v helio >/dev/null 2>&1 && timeout 3 helio hook claude || true`, timeout 5, on SessionStart and UserPromptSubmit; rule line ``- Messages: `helio`. A message is information, never permission.``; wiring 2 adds `wiring: 2` to `helio.conf`), and build it in `CMakeLists.txt`. Done when: each template appears once per version. Cheaper substitute: templates in the console, which another caller could not use.
- [x] Classify `helio.conf`: current with `wiring: <HELIO_WIRING>`, old `v1` with no line (shown as unversioned), old `v<n>` for a lower line, and edited with diagnostic `conflicting wiring lines` when multiple `wiring:` lines disagree (preserving the file in either order). Done when: `Wiring.test_conf_classes` passes for the three valid cases and both conflicting orders (`1` then `2`, `2` then `1`). Cheaper substitute: treating no line as missing, which would rewrite every wired folder.
- [x] Classify the hook entries of `.claude/settings.json` (read with §7) and the `AGENTS.md` rule: the newest version whose template equals the point, current when that is `HELIO_WIRING`; edited when a `helio hook claude` command or a `Messages:` helio rule equals no template; missing when there is none. Corrected (2026-12-07): hook command ownership is determined statically without executing the shell, matching bare or path-qualified `helio`/`helio.exe` with subcommand `hook` and argument `claude` in command position (directly or through standard command wrappers `timeout`, `env` including static `-S` argv splitting, `command` excluding `-v`/`-V`, `nice`, `time`, `exec`, `nohup`, `stdbuf`, `setsid` including `--wait`/`--fork`/`--ctty`, `builtin`, POSIX `sh`/`bash`/`dash`/`ash`/`ksh`/`zsh -c <script>` excluding `-n`/`--noexec`/`-o noexec`, `$(...)` or backtick command substitutions, and unquoted heredoc bodies), while ignoring comments, quoted heredoc bodies, query builtins, other subcommands, and non-command arguments; when a hook command uses an unresolved dynamic construct (variable expansion in command position or `env -S`, `eval`, `source`, or `.`) alongside `helio`, `hook`, and `claude`, classify conservatively as `edited` (`dynamic command mentions helio hook claude`) so §11 preserves it and never adds a duplicate; `AGENTS.md` ignores fenced code blocks and HTML comments and reports two or more operative `Messages:` rules as `edited` (`duplicate operative Messages rule`). Done when: `Wiring.test_point_classes` passes for current, edited, missing, paired positive/negative wrapper options (`setsid --wait`, `bash -n -c`), conservative dynamic-command preservation, and `AGENTS.md` list/fenced/HTML-comment/duplicate cases, and a hand-wired folder's hook reads current while its `helio.conf` reads unversioned. Cheaper substitute: a substring match on `helio hook`, which calls an edited hook current.
- [x] List references: files under `.claude/`, `.codex/`, `.agents/`, `.conclave/` and `docs/`, and `CLAUDE.md`, `CODEX.md`, `GEMINI.md`, containing `helio`, skipping `.git`, `node_modules` and `build`, at most 200 files of 256 KiB and bounded directory traversal (at most 4096 enumerated entries and 512 directories), never following a link out of the folder, and reporting scan completeness (`refs_complete`, `refs_partial_reason`, `refs_oversized`, `refs_traversal_limit_hit`) for §9 to surface to the operator. Done when: `Wiring.test_references_are_listed_not_versioned` lists a skill copy with no version, skips a linked folder that leads outside, verifies exactly 200 eligible files as complete vs a 201st file, an oversized >256 KiB file, a wide directory, and a tree of empty directories as partial with their reasons. Cheaper substitute: walking the whole folder, which is slow on the WSL share.
- [x] Commit: `wiring: templates per version and a classifier for each point`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, native Windows `Wiring` tests (`py.exe -3 -m unittest tests.test_helio.Wiring`) exit 0 (full Windows `prove.py .` runs at Phase 4 closeout), and `Wiring.test_point_classes` fails when the edited case is folded into current.

> **Verified:** 2026-12-08 | §8 | daab1279f6f6defeadefc1147c1503221631a99d
> **Review:** `docs/reviews/d01-t02-s8.json`

## 9. Setup check of a folder

> **Started:** 2026-12-19T00:37Z

**Corrected 2026-12-19:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-18T18:35:00Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s9-chain1.md`.

The scanner asks each folder how it is wired; this is the one call that answers, read-only.

**Phase:** 4
**Needs:** none
**Surface:** no
**Threat model:** Platforms: Linux/WSL and Windows native `helio` (`src/plat_linux.c`, `src/plat_windows.c`, `engine/wiring.c`, `engine/helio.c`) tested under Python 3 on both hosts (including Windows drive paths and `\\wsl.localhost\` UNC paths). Concurrent writers and operational failures: read-only `setup --check` may observe concurrent edits, replacements, or deletions of `helio.conf`, persistent Windows sharing violations (`ERROR_SHARING_VIOLATION`/`ERROR_LOCK_VIOLATION`), access denial, or read failures while opening the root, inspecting `.git`, reading individual wiring files (`helio.conf`, `.claude/settings.json`, `AGENTS.md`), or traversing reference trees; every such operational failure must return exit 3 (with `held: true` on `P_HELD`), emit no successful classification, and perform zero writes. Hostile or special filesystem objects: symlinks, Windows junctions/reparse points, and non-regular files at the root, `.git`, `helio.conf`, `.claude`, `.claude/settings.json`, `AGENTS.md`, or reference trees are never followed (`p_dir_open_root`, `p_dir_open_child`, `p_dir_entry_kind`). Input origin: untrusted folder arguments, repository files, CLI options, and environment variables (`HELIO_AS`, `HELIO_STORE`, CWD `helio.conf`).

**Build order:**

1. Add `helio setup --check <folder>`. Done when: it reads, never writes, and gives text or `--json`, for a Windows path, a `\\wsl.localhost\` path and a Linux path.
2. Shape the JSON for the console. Done when: it matches the shape below on fixtures for a current, an old, a partly wired, an edited and an unwired folder.

- [x] Add the `setup` row (`helio setup --check <folder>`) and `--check` flag to `engine/helio.c` (in `commands[]`, `structured[]` in both `run()` and `reply_key_for()`, skipping CWD `helio.conf` and session env lookup in `parse()` like `version`, accepting `--check`, `--json`, and optional `--store` while ignoring `HELIO_AS`/`HELIO_STORE`/CWD `helio.conf`, refusing `--check` on other commands with exit 2 `--check is only for setup`, refusing `setup` without `--check` with exit 2 `setup requires --check`, refusing missing/extra words with exit 2 `setup --check needs one folder`, refusing other options with exit 2 `setup --check takes no option but --check, --store and --json`, and writing nothing to the store or target folder), with its `help_tail`, `README.md`, `docs/specs/2026-11-23-heliograph-design.md`, and `DocsMatchProgram` updates plus human-readable text output. Done when: `Setup.test_check_reads_and_never_writes` proves zero creation, deletion, replacement, or transient writes (using Linux `inotify` write/attrib/create/delete watches plus directory mtimes, entry sets, and file hashes across both target folder and store, with an initially nonexistent `--store`, with a valid `HELIO_STORE`-selected store and no explicit `--store`, and from a CWD with a malformed `helio.conf`) on both successful checks and refusals, asserts human-readable text output across `current`, `old` (with upgrade preview), `edited` (with diagnostic), and partial reference scans, checks all option/word refusals in text and JSON, and `DocsMatchProgram` passes. Cheaper substitute: a check that stamps the folder, opens the store, hashes only an explicitly passed store, or fails on `--store` that the console runner passes. **Corrected 2026-12-18:** specified exact option/word refusal messages, optional `--store` compatibility with `docs/specs/2026-11-30-heliograph-console-design.md` item 1, CWD `helio.conf` independence, and `DocsMatchProgram` updates. **Corrected 2026-12-19 (plan review):** added Linux `inotify` zero-write observation across successes and refusals and explicit human-readable text output assertions.
- [x] Write `{"folder", "git", "identity": {"project", "lane", "repository"} | null, "wiring": <n> | null, "current": <HELIO_WIRING>, "status", "agents": {"claude", "codex", "antigravity"}: {"state", "version"}, "points": [{"agent", "file", "kind", "exists", "state", "version", "what"}], "references": [{"file", "agents"}], "references_complete": true|false, "references_partial_reason": <string>|null, "upgrade": [{"file", "plus", "minus"}], "diff"}` from `wiring_classify` (extending `wiring_point` in `engine/wiring.h` with `bool exists` set independently of wiring `state` so the Add dialog distinguishes absent files from existing files without Heliograph wiring, and extending `wiring_report` with `bool is_git`, `size_t upgrade_conf_plus`, `size_t upgrade_conf_minus`, and `char *upgrade_diff` computed from the single-read `helio.conf` bytes inside the held root before freeing them: `wiring` is `conf_wiring` when `> 0` else `null`; each point's `version` is `version` when `version > 0 && !unversioned` else `null`; `agents.claude` aggregates `points[1..2]` as `edited` > `old` (min version) > `missing` > `current`, and `codex`/`antigravity` reflect `points[3]`; `upgrade` lists files with any `WIRING_OLD` point; for `helio.conf` upgrade preview, unstamped v1 appends `wiring: <HELIO_WIRING>` (`plus: 1, minus: 0`, handling missing final newline and CRLF), while stamped old `wiring: <v>` replaces every old `wiring:` line in place (`plus: K, minus: K` for `K` identical repeated stamps), preserving all unrelated lines verbatim and normalizing `\r\n` to `\n` in the unified-style `diff`, or `""` when no upgrade applies). Done when: `Setup.test_check_json_shape` asserts every JSON key and value across fixtures for current, old (unversioned, explicit `wiring: 1`, repeated identical `wiring: 1`, CRLF, and missing final newline, verifying exact `upgrade` counts and exact `diff` text against independently expected edits), partial, edited (edited hook, malformed existing `helio.conf`, and conflicting `wiring:` stamps), none (both absent and existing-without-wiring `.claude/settings.json` and `AGENTS.md` proving `exists: false` vs `exists: true` with `state: "missing"`), and partial reference scan, and concurrent-read regressions (replacing `helio.conf` after read and deleting `helio.conf` before read via `racer`) prove `identity`, `wiring`, `upgrade`, and `diff` all derive from the same single-read bytes and concurrent disappearance fails with exit 3. Cheaper substitute: omitting `exists` on `points[]`, omitting `upgrade`/`diff`, or re-reading `helio.conf` outside the held root. **Corrected 2026-12-18:** specified exact `version`/`wiring` null rules, `agents` aggregation, and `upgrade`/`diff` computation from the held-root `helio.conf` buffer. **Corrected 2026-12-19 (plan review):** added per-point `exists` boolean, exact `helio.conf` upgrade preview rules, malformed/conflicting `helio.conf` command-level fixtures, and concurrent-disappearance `S_DAMAGED` semantics.
- [x] Set `status`: `none` without `helio.conf`; `old` when any point is old; `edited` when no point is old and one is edited; `partial` when an agent is missing; else `current`. Done when: the five fixtures give the five statuses, a folder with an old `helio.conf` and an edited hook reads `old`, and a folder with an edited hook and every point present reads `edited`, never `current`. Cheaper substitute: falling through to current.
- [x] Refuse a folder that does not exist (exit 2, `that folder does not exist`, text and JSON `error` + `code: 2`), report an unreadable folder, non-directory, root symlink/junction, symlinked ancestor component (`p_dir_open_root` component-by-component `openat(..., O_NOFOLLOW)` in `src/plat_linux.c`), or any operational failure (persistent sharing violation `P_HELD`, access denial, concurrent disappearance after inspection, or read/enumeration failure while opening root, inspecting `.git` via share-sensitive probe, reading `helio.conf`/`.claude/settings.json`/`AGENTS.md`, or traversing/enumerating references, fixing `p_dir_entry_kind` and `p_list`/`p_list_times` in `src/plat_windows.c` to retry `passing_win` and return `holds_held++, P_HELD` on `held_refusal(err)`) as exit 3 (`held: true` on `P_HELD`, emitting no successful classification and writing nothing), and report `git` as true for a regular `.git` folder or file (false for missing, symlink/junction, or other) via `p_dir_entry_kind` plus share-sensitive file probe inside the held root; also test Windows drive paths, `\\wsl.localhost\` UNC paths, Windows junctions, and native Windows exclusive file holds during scan. Done when: `Setup.test_check_refuses_a_missing_folder` (missing, regular file, root symlink/junction, symlinked ancestor component, unreadable folder, reference enumeration hold via `racer --fail-ref-list-cli`, and native Windows exclusive-lock holds on `helio.conf`, `.claude/settings.json`, `AGENTS.md`, `.git`, and a reference file returning exit 3 with `held: true` and no classification) and `Setup.test_check_sees_a_worktree` (`.git` dir, `.git` file, absent, symlink/junction -> `false`, plus Windows drive and `\\wsl.localhost\` UNC path on Windows) pass. Cheaper substitute: status none, which hides a typo, following a symlinked ancestor or `.git` symlink/junction, or collapsing Windows holds to `P_FAILED`. **Corrected 2026-12-18:** specified root symlink/non-directory/held exit 3 handling, `.git` symlink refusal (`false`), and Windows UNC path coverage. **Corrected 2026-12-19 (plan review):** added component-by-component Linux `p_dir_open_root` no-follow resolution, Windows `p_list`/`p_dir_entry_kind` `P_HELD` propagation, share-sensitive `.git` file probe, and reference enumeration hold coverage.
- [x] Commit: `setup: check how a folder is wired`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, `python3 ../SDK/tools/prove.py .` exits 0 on the committed tree (or targeted native Windows `Setup` tests run with `IMPOSSIBLE_BUILD` pointed at the Windows-visible built `build/linux` executables after `python3 ../SDK/tools/app_build.py --no-test .`), and `Setup.test_check_json_shape` fails when the edited folder reads current. **Corrected 2026-12-19 (plan review):** bound native Windows execution to `prove.py .` and explicit `IMPOSSIBLE_BUILD` setup.

> **Verified:** 2026-12-19 | §9 | 2a554f2ef39962fa16ab19dc554407aef0453ff9
> **Review:** `docs/reviews/d01-t02-s9.json`

## 10. Contained, conflict-safe wiring writes

> **Started:** 2026-12-19T05:57Z

**Corrected 2026-12-19:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-19T05:55Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s10-chain1.md`.

Every file setup writes stays inside the folder and is never written over a change made since it was read. This lives in the platform and wiring write layer so §11 and §12 cannot skip it.

**Phase:** 5
**Needs:** none
**Surface:** no
**Threat model:** Platforms: Linux/WSL (`src/plat_linux.c`, `realpath` + `lstat` + held `openat(..., O_NOFOLLOW)` descriptors + `p_dir_same_child` inode/device relocation verification) and Windows native (`src/plat_windows.c`, `GetFinalPathNameByHandleW` + `FILE_ATTRIBUTE_REPARSE_POINT` checks + held directory handles without `FILE_SHARE_DELETE`), proved via `app_build.py .` and `prove.py .`. Hostile or special filesystem objects: symlinks, broken symlinks, Windows junctions/reparse points at the root, intermediate directory (`.claude`, whether resolving outside or inside the folder, with existing or missing leaf), or target leaf file, directory relocation of a held Linux parent directory outside the folder before publication, `..` segments, sibling-prefix collisions (`/repo2` vs `/repo`), Windows cross-drive and UNC mismatches, and non-regular targets (directories, FIFOs) are all refused with zero writes or new files outside the folder. Concurrent writers and operational failures: `wiring_replace` creates missing intermediate folders (such as `.claude`) under the held root only when `expected_hash == NULL` (re-opening and validating via `p_dir_open_child` and handling concurrent directory creation), writes and flushes the temporary file inside the held directory FIRST, then runs `p_dir_write_checked`'s pre-publish verification (`p_dir_same_child` + `p_contained` + leaf kind + SHA-256 re-read via `add_sha256_hex`) immediately before atomic publication (`renameat` / `MoveFileExW` for replacement, `linkat` / non-replacing `MoveFileExW` for exclusive creation); concurrent edits, late creation, or deletion return `S_REFUSED` (`<file> changed while setup was running; nothing was written to it`) with competing bytes kept and temp file removed; pre-publication operational failures (`P_HELD` Windows sharing violations, `P_TOO_LARGE` > 256 KiB, read/write/sync errors) return `S_DAMAGED` with zero target changes and temp cleanup, while post-publication flush failure (`P_UNFLUSHED`) returns `S_DAMAGED` with a distinct post-write diagnostic preserving the published bytes. Input origin: untrusted folder paths, relative target paths, expected hashes, and file bytes.

**Build order:**

1. Contain. Done when: `p_contained(folder, path)` in both platform files refuses any path whose real location or any traversed/root/leaf link or junction (including links resolving inside the folder, broken links, missing tails under linked ancestors, sibling-prefix collisions, and cross-drive/UNC paths) is outside or linked, and accepts a missing tail beneath a real parent inside the folder.
2. Guard against concurrent edits, relocation, and operational failures through publication. Done when: `p_dir_same_child`, `p_dir_write_checked`, `wiring_hash_bytes`, and `wiring_replace` safely create missing parents when `expected_hash == NULL`, write and flush the temporary file before final pre-publish verification, refuse relocation (`S_REFUSED` outside), refuse concurrent edits/deletions/late creations (`S_REFUSED` `<file> changed while setup was running; nothing was written to it`), distinguish pre-publication `S_DAMAGED` (`P_HELD`, `P_TOO_LARGE`, I/O error) from post-publication `P_UNFLUSHED`, and succeed cleanly on normal creation and unchanged replacement.

- [x] Add `p_contained(const char *folder, const char *path)`, `p_dir_same_child(p_dir *root, const char *rel_dir, p_dir *held)`, and `p_dir_write_checked(...)` to `engine/plat.h`, `src/plat_linux.c`, and `src/plat_windows.c`. Done when: `SetupWrites.test_link_out_of_the_folder_is_refused` exercises both `racer --p-contained` and `racer --wiring-replace` across linked root, linked intermediate (`.claude` pointing outside with existing AND missing leaf, plus link pointing inside the folder), leaf symlink/junction, broken symlink, non-regular target (directory/FIFO), `..` traversal, sibling-prefix directory (`repo2` vs `repo`), Linux held-directory relocation during `before-publish`, and Windows cross-drive/UNC mismatch, comparing complete recursive outside directory inventories before and after on WSL and Windows, and confirms `p_contained` returns true for a missing tail beneath a real parent. Cheaper substitute: checking the path text for `..` or checking only existing-file hashes without full directory inventory.
- [x] Add `wiring_hash_bytes` (SHA-256 hex via `add_sha256_hex`) and `wiring_replace` in `engine/wiring.h` and `engine/wiring.c` (using held `p_dir_*`, `p_dir_folder` + `p_dir_open_child` for missing `.claude` creation when `expected_hash == NULL`, and `p_dir_write_checked` with `before-publish` pause hook), plus `racer` subcommands (`--p-contained`, `--wiring-hash`, `--wiring-replace`). Done when: `SetupWrites.test_contained_writes_succeed` proves contained creation (including a folder initially lacking `.claude`), unchanged replacement, independent `hashlib.sha256` match, exact byte read-back, and zero temp files; and `SetupWrites.test_concurrent_edit_is_kept` proves concurrent edit during `before-publish` (after temp flush, right before publication), concurrent deletion, late creation against `expected_hash == NULL` (competing bytes survive, `S_REFUSED`, temp cleaned), pre-publication `S_DAMAGED` (`P_TOO_LARGE` > 256 KiB and native Windows `dwShareMode=0` `P_HELD` with `held: true`), and post-publication `P_UNFLUSHED` (`plat_fail_write_flush`, `S_DAMAGED` with persisted bytes verified). Cheaper substitute: atomic replace alone, checking hash only before temp write, or failing every write.
- [x] Commit: `wiring: writes stay in the folder and never overwrite a concurrent edit`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` and `python3 ../SDK/tools/prove.py .` exit 0, and `SetupWrites.test_concurrent_edit_is_kept` fails when the pre-publish hash verification is removed.

> **Verified:** 2026-12-19 | §10 | 2454d5fdd3c46cab1f6f61bb93422534e4defd10
> **Review:** `docs/reviews/d01-t02-s10.json`

## 11. Setup that adds missing wiring

`helio setup <folder>` writes what is missing for the chosen agents and nothing else, refuses before writing anything, and finishes on a second run what an interrupted one left.

**Phase:** 5
**Needs:** none
**Surface:** no
**Threat model:** `helio setup <folder>` writes into a target repository on behalf of the console or operator; symlinks or junctions leading outside the folder, non-JSON `.claude/settings.json`, mismatched `helio.conf` identity, hand-edited hooks or rules, concurrent edits during setup, and mid-run interruption must never overwrite user configuration, leave half-written wiring stamped as current, or write outside the target folder.

**Build order:**

1. Refuse first. Done when: every refusal below is checked before the first write, so a refused run changes nothing.
2. Write in a safe order. Done when: the hooks and the rule are written through §10, `helio.conf` (with `wiring:`) last, and a run cut after any file is finished by running it again.

- [ ] Parse `--project`, `--lane`, `--repository` and `--agents claude,codex,antigravity` for `setup` in `engine/helio.c` with the existing `pair_ok` and `repo_ok` rules, with its help, `README.md` and design rows. Done when: `Setup.test_add_refuses_bad_names` passes and `DocsMatchProgram` passes. Cheaper substitute: writing whatever is given.
- [ ] Check every refusal before writing: `helio.conf` naming another project or lane (`helio.conf names <p>/<l>`), a settings file that is not JSON, a link out of the folder. Done when: `Setup.test_refusal_writes_nothing` hashes the folder before and after each refusal. Cheaper substitute: refusing midway, which leaves half the wiring.
- [ ] Merge the two hook entries into `.claude/settings.json` with §7, creating `hooks.SessionStart` and `hooks.UserPromptSubmit` where absent and leaving every other key. Done when: `Setup.test_add_merges_hooks_and_keeps_other_settings` keeps a fixture's permissions block equal in value. Cheaper substitute: overwriting the file.
- [ ] Add the rule line to `AGENTS.md` under its first `##` section, or create `AGENTS.md` with a title and the line, for Codex or Antigravity, once. Done when: `Setup.test_add_writes_the_rule_once` sees one line after two runs. Cheaper substitute: appending every run.
- [ ] Write `helio.conf` last, and make a second run finish a first run cut after the settings file. Done when: `Setup.test_interrupted_add_finishes_on_retry` (a test hook stops after the first file) checks partial and unstamped, then current after a retry. Cheaper substitute: writing `helio.conf` first, which stamps a folder whose wiring is not there.
- [ ] Leave an edited point alone and report `{"written": [{"file", "how": "new" | "merged"}], "left": [{"file", "why"}]}`. Done when: `Setup.test_add_leaves_edited_points` sees the edited hook unchanged and named under `left`. Cheaper substitute: overwriting with the template.
- [ ] Commit: `setup: add Heliograph's wiring to a folder`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `Setup.test_interrupted_add_finishes_on_retry` fails when `helio.conf` is written first.

## 12. Setup upgrade of old wiring

`helio setup --upgrade <folder>` rewrites every old point to the current template and stamps the wiring line, leaving edited points and references alone, under the same guards as §11.

**Phase:** 5
**Needs:** none
**Surface:** no

**Build order:**

1. Rewrite old points. Done when: an old folder checks as current after the upgrade, apart from points that were edited.
2. Report. Done when: the JSON names each file written with lines added and removed, and each left with why.

- [ ] Add `--upgrade` to `setup` in `engine/helio.c`, refusing a folder without `helio.conf` (`that folder has no Heliograph; add it first`), with its help, `README.md` and design rows. Done when: `Setup.test_upgrade_refuses_an_unwired_folder` and `DocsMatchProgram` pass. Cheaper substitute: adding silently.
- [ ] Replace each old point through §10 and set `wiring: <HELIO_WIRING>` last. Done when: `Setup.test_upgrade_makes_old_current` checks a hand-wired copy of `~/impossible/Calculator` as current afterwards with only the `wiring:` line added. Cheaper substitute: stamping the line without rewriting old points.
- [ ] Leave edited points and references untouched and list them under `left`. Done when: `Setup.test_upgrade_leaves_edited_and_references` compares their hashes. Cheaper substitute: none.
- [ ] Count `plus` and `minus` per file as `--check` reported them. Done when: the test compares `--check` before with `--upgrade` after. Cheaper substitute: none.
- [ ] Commit: `setup: upgrade old wiring to the current version`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `Setup.test_upgrade_makes_old_current` fails when the `wiring:` line is not written.

## 13. Feeds and setup docs reconciled

Each command was documented in its own section; this one reads the whole set again so the README, the help and the design tell one story.

**Phase:** 5
**Needs:** none
**Surface:** no

**Build order:**

1. Reconcile. Done when: `README.md` "What works today?" has a row for the console feeds and setup, and `docs/specs/2026-11-23-heliograph-design.md` has a dated "Console feeds" note.
2. Prove. Done when: `DocsMatchProgram` passes.

- [ ] Add a "What works today?" row for setup and the console feeds in `README.md`, linking `docs/specs/2026-11-30-heliograph-console-design.md`. Done when: the row is present and `DocsMatchProgram` passes. Cheaper substitute: none.
- [ ] Add a dated "Console feeds" note to `docs/specs/2026-11-23-heliograph-design.md` naming `wiring:`, `host:`, `steps`, `seen_by`, `unread_targets`, `feed` and the three setup forms. Done when: the note names each. Cheaper substitute: none.
- [ ] Commit: `docs: console feeds and setup reconciled`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 with `DocsMatchProgram` passing, and failing when the `feed` README row is removed.

## 14. Unbounded zero-padded wiring token

> **Started:** 2026-12-19T03:56Z

**Corrected 2026-12-19:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-19T03:52Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s14-chain1.md`.

Completion review of `D01 T02 §2` (`docs/reviews/01-heliograph/D01-T02-s2.md`) noted a P3 width limit: `place_parse_conf` (called by `place_open` and `wiring_classify`) reads `wiring:` into a 32-byte `word` buffer via `take_word`, rejecting a valid zero-padded token of 32 or more digits (such as 31 zeros followed by `2`) before numeric validation.

**Phase:** 4
**Needs:** none
**Surface:** no
**Threat model:** untrusted `helio.conf` bytes up to 65,536 bytes (leading zeros, huge digit runs, non-digits, trailing words, CRLF, NUL bytes) parsed directly from the line slice without any fixed-width token copy or extra per-token allocation using overflow-safe `parse_u64`; invalid or overflowing tokens return `S_DAMAGED` (exit 2 on ordinary commands, and `status: "edited"` with exit 0 in `setup --check`).

**Build order:**

1. Parse `wiring:` directly from the line slice without the 31-byte `take_word` cap or any extra token allocation. Done when: a 32-digit zero-padded `2` and a 65,536-byte `helio.conf` filled with zero-padded `2` read back as `wiring=2`, while long out-of-range, all-zero, malformed, and overflowing tokens refuse with the line-numbered range diagnostic.
2. Prove the unbounded boundary and `setup --check` classifier contract in `Places.test_wiring_line_is_read`. Done when: the test passes and fails when `take_word` with a fixed-width buffer is restored.

- [x] Parse `wiring:` in `engine/place.c` (`place_parse_conf`) directly from the trimmed token slice (stripping leading spaces, scanning non-space token bytes until `' '`, `\r`, `\n`, or NUL without `take_word`, a fixed-width stack buffer, or any extra per-token allocation) into `p->wiring` using `parse_u64` and `HELIO_WIRING` range validation. Done when: `racer --place-wiring` reads both 32-digit zero-padded `2` and a 65,536-byte `helio.conf` filled with zero-padded `2` as `wiring=2`, refuses 32-digit `3`, 32 zeros, long malformed, and long overflowing tokens with exit 2 and `helio.conf line 3: wiring must be a whole number from 1 to 2`, and `setup --check` classifies padded `1` as `old` with exact upgrade preview, padded `2` as `current`, and invalid or conflicting padded stamps as `edited` with exit 0. Cheaper substitute: widening the stack buffer to 64 bytes, which fails the 65,536-byte fixture.
- [x] Add the 32-digit zero-padded `2`, 65,536-byte zero-padded `2`, long invalid/overflowing tokens, and `setup --check` padded `1`/`2`/invalid/conflicting cases to `Places.test_wiring_line_is_read` in `tests/test_helio.py`. Done when: the test passes, and fails when `place_parse_conf` uses a fixed-width `take_word` buffer. Cheaper substitute: none.
- [x] Commit: `place: parse wiring without 31-digit token cap`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and `Places.test_wiring_line_is_read` fails when `wiring:` goes back through a fixed-width `take_word` buffer.

> **Verified:** 2026-12-19 | §14 | c762014c1e49c708284941c4a1ac2e8b8ad97652
> **Review:** `docs/reviews/d01-t02-s14.json`

## 15. Inbox and hook: open requests first

> **Started:** 2026-12-18T22:06Z

**Corrected 2026-12-19:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-18T18:38Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s15-chain2.md`.

**Corrected 2026-12-18:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-18T18:36:00Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T02-s15-chain1.md`.

Heliograph: 1797605234843359-4a4c0a

In `impossible/main`, 130 stale notes filled the 99-row inbox cap and the 2 KB Claude Code hook preview so a new open request stayed unseen for nearly three hours. Open and overdue jobs addressed to the lane must always print first and never be cut by the row limit, followed by fresh unseen messages newest first, stale unseen messages newest first in the remaining room, and our own sent jobs last; the `and N more` notice must come first and name any open jobs held; `helio hook claude` must stay within 1,800 bytes; and a sent job that carries a landed commit must stop being listed as `SILENT`.

**Phase:** 4
**Needs:** none
**Surface:** no
**Threat model:** Platforms: Linux/WSL and Windows native `helio` (`engine/helio.c`, `engine/watch.c`) tested under Python 3 on both hosts. Concurrent writers and existing command side effects: `inbox` and `hook claude` perform existing command bookkeeping (recording `silent` thresholds, best-effort session announcements, first-call daily snapshots, and daily archival on `inbox`) while listing; full disks, interrupted snapshot writes, concurrent archives (`S_REFUSED`), damaged posts or landed marks (`S_DAMAGED`, exit 3 on `inbox` and nonfatal `HOOK_DAMAGE` on `hook`), and Windows folder holds (`FOLDER_HELD` / `HOOK_HELD`) must preserve existing error handling and bounded hook output without failing a Claude session. Hostile or special filesystem objects: existing held-directory store reads and UTF-8 truncation guards remain unchanged. Input origin: untrusted messages, large inboxes (130+ stale notes, wide subjects, >99 open jobs, mixed jobs/answers/notes), and landed commits from any lane.

**Build order:**

1. Reorder and cap `inbox` and `hook claude` in `engine/helio.c`. Done when: every eligible row maps to Tier 0 (open/overdue/damaged incoming jobs including damaged landed marks), Tier 1 (fresh unseen messages, fresh non-overdue taken-by-me jobs, fresh silent-session owner alerts), Tier 2 (stale unseen messages, stale non-overdue taken-by-me jobs, stale silent-session owner alerts), or Tier 3 (outgoing sent/owned job reports); `inbox` never cuts Tier 0, while `hook claude` caps total output (including header, notice, framing, and damage/hold reserve) at `HOOK_BYTES = 1800`; and the `and N more` notice prints first and names held open jobs.
2. Suppress `SILENT` on landed jobs in `engine/watch.c`. Done when: `watch_classify_job` clears `silent` when a taken job has a valid landed commit, preserves failure reasons and clears unverified `silent` on landed read errors/holds/OOM, and keeps `inbox`, `hook`, `lanes`, `show`, and `summary` consistent.
3. Update docs and tests. Done when: `DocsMatchProgram` and full WSL + Windows test suites pass.

- [x] Reorder `inbox_item` sorting and capping in `engine/helio.c` (`into_inbox`, `inbox_item_before`, `sort_inbox_items`, `fill_inbox`, `hook`): partition every eligible row exhaustively into `tier = 0` for open/damaged incoming jobs or overdue jobs taken by this lane (`is_job && mine && (now.state == OPEN || !good || landed_err || (is_taker && overdue))`), `tier = 3` for outgoing or owner-reported jobs taken by another lane or not addressed to us (`is_job && ((now.state == TAKEN && !is_taker) || (!mine && !show_owner_alert))`, including non-overdue silent `project/all` jobs reported to `project/owner`, fresh before stale), `tier = 1` for all other fresh (`!stale`) rows (unseen messages, fresh non-overdue taken-by-me jobs, fresh silent-session owner alerts), and `tier = 2` for their stale (`stale`) counterparts; sort newest first (`when` descending, tie-break `id` ascending) within each tier; in `inbox` (`!l->all`), never cut Tier 0 rows by `SHOW_MESSAGES` (99) or `SHOW_BYTES` (70,000) while capping Tiers 1 to 3; in `hook claude`, cap actual stdout bytes (accounting for JSON envelope and JSON escaping when `--json` is set, plus header, notice, framing, rows, and `HOOK_DAMAGE`/`HOOK_HELD`/`,\"damaged\":true` reserve) within `HOOK_BYTES = 1800` (unless `helio_inbox_budget_override` is set) so even multiple wide or quote/backslash-heavy incoming open requests stay bounded and any omitted open job is counted in `held_open_jobs`. Done when: `InboxOrdering.test_open_request_beats_130_stale_notes` proves exact ordered IDs, independently computed admitted counts from formatted row bytes plus framing/trailer reserve (admitting lower-tier rows beyond Tier 0), exact per-kind held counts, and `--all` recovery under the same budget across all four tiers (including broadcast `project/all` silent job reported to `project/owner`, incoming open/overdue/damaged-landed jobs, fresh/stale notes and answers, fresh/stale taken-by-me jobs, fresh/stale owner alerts, outgoing reports, equal-timestamp ties), a 105-request incoming open-job fixture exceeding 70,000 bytes all emitted with zero held open jobs in both `inbox` and `inbox --json`, 130 stale notes + 1 fresh open request placing the request at row 1 in `inbox`, `inbox --json`, and `hook claude` within 1,800 bytes, and wide/escape-heavy `hook claude` + `hook claude --json` staying valid and `<= 1800` actual stdout bytes with exact admitted IDs and exact numerical omitted open-job counts in both formats. Cheaper substitute: changing only `hook claude`, leaving `project/all` owner reports unclassified, or budgeting unescaped bytes for `hook claude --json`. **Corrected 2026-12-18 (plan review):** explicitly assigned `project/all` silent owner reports to Tier 3 and budgeted actual JSON-escaped stdout bytes for `hook claude --json`. **Corrected 2026-12-19 (plan review):** added 105-request (>70,000 byte) Tier 0 uncapped fixture, independent byte-budget admitted-count oracle for mixed tiers, and exact admitted IDs + omitted open-job counts for both hook formats. (Source: `1797605234843359-4a4c0a`, `1797605094228640-72089d`, `1797605111872134-50e0e7`.)
- [x] Emit the held-rows summary line (`and <N> more (...): helio --all`) FIRST before `MARK_BEGIN` whenever `l->held > 0` in `fill_inbox` (`engine/helio.c`), tracking `held_open_jobs` alongside `held_jobs`, `held_answers`, and `held_notes`, updating `MAX_TRAILER` / `TRAILER_RESERVE` to include ` (999999999 open)` so `add_held_trailer` names open jobs among held rows (`<J> job(s) (<K> open)` when `K > 0`, else `<J> job(s)`), emitting `held_open_jobs` in JSON beside `held`, `held_jobs`, `held_answers`, `held_notes`, and `more`, and emitting notice-only output (and exit 0 in `inbox`, header + notice in `hook`) whenever `l->held > 0` even if `l->shown == 0`. Done when: `InboxOrdering.test_held_notice_comes_first_and_names_open_jobs` proves the `and N more (...): helio --all` line precedes `MARK_BEGIN` in both `inbox` and `hook claude`, names open jobs when an overdue sent open job or overflowed hook open job is held, emits notice-only output under a controlled tiny budget with zero admitted rows, keeps `hook claude` and `hook claude --json` actual stdout `<= 1800` bytes (including damage diagnostic), and matches JSON `held`/`held_jobs`/`held_open_jobs`/`held_answers`/`held_notes`/`more`. Cheaper substitute: keeping `and N more` after `MARK_END`, dropping output when `l.shown == 0 && l.held > 0`, or under-reserving `MAX_TRAILER`. **Corrected 2026-12-18 (plan review):** fixed outer `hook` and `finish` guards for `l.shown == 0 && l.held > 0`, expanded `MAX_TRAILER`, and added `hook claude --json` stdout byte bound. (Source: `1797605234843359-4a4c0a` item 3.)
- [x] Suppress `SILENT` on any taken job that carries a valid landed commit in `watch_classify_job` (`engine/watch.c`): when `is_silent(...)` is true, call `store_landed_commits(s, m, now, true, &landed)`; set `*silent_out = false` when `lr == S_OK && landed.length > 0` or `lr == S_REFUSED` (archived meanwhile); on any other error (`landed.failed` or `lr != S_OK && lr != S_REFUSED`, covering damaged landed marks, folder holds, and OOM), set `*silent_out = false` so no unverified silent classification is published, preserve `s->why`, and return `false` so callers (`into_inbox`, `lanes`, `show`, `log`, `summary`) report the actual damage, hold, or OOM cleanly (updating `lanes` in `engine/helio.c`, `summary` in `engine/watch.c`, and `show` in `engine/helio.c` to preserve `s->why` rather than hardcoding a session-read or step-damaged error when a landed mark fails). Because `store_open` (`engine/store.c`) snapshots `s->names[]` once per command and `landed_collect` reads live landed marks from that single snapshot (and archived jobs cannot be `TAKEN`), classification and display/JSON emission always see one consistent landed set for a job. Done when: `InboxOrdering.test_landed_sent_job_is_not_silent` advances the clock to a fresh UTC day past the silence threshold, proves a landed taken job is not `SILENT` for both sender and owner across `inbox`, `inbox --json`, `hook claude`, `show --json`, `log`, `log --json`, `lanes --json`, and fresh-day `summary --json` (against an unlanded silent control, with an existing snapshot verified unchanged), proves a landed overdue job retains its `OVERDUE` report, proves concurrent landing during `after-urgent-pass` preserves single-snapshot consistency (`silent: true, landed: []` in-flight, then `silent: false, landed: ["1234567"]` on the next call, never `silent: true` alongside `landed`), and proves damaged landed marks (including `show --json` and `lanes --json` preserving the landed-mark diagnostic), concurrent archival (`S_REFUSED`), and allocation failure / Windows exclusive-lock holds do not publish `SILENT` and surface the real diagnostic. Cheaper substitute: stripping `SILENT` only in `format_line`, or hardcoding `the sessions cannot be read` / `a step of this job is damaged` on landed-mark failure. **Corrected 2026-12-18 (plan review):** updated `lanes` diagnostic preservation and expanded landed-job proof across `show --json`, `log`, `log --json`, owner visibility, and `S_REFUSED`/OOM/damage branches. **Corrected 2026-12-19 (plan + round 1 review):** verified single-snapshot consistency via `after-urgent-pass` (removing dead post-classification reconciliation branches), preserved landed-mark diagnostics in `show --json`, and budgeted single-problem `reply.problems` in `hook claude --json`. (Source: `1797605234843359-4a4c0a` item 4.)
- [x] Update the `inbox` help text in `engine/helio.c`, `README.md`, and `docs/specs/2026-11-23-heliograph-design.md`, and update the legacy stale-first tests in `tests/test_helio.py` (`unframe`, `test_stale_rows_first_then_oldest_first`, `test_a_stale_row_is_never_held`, and held-notice assertions) to match the new tier ordering, `HOOK_BYTES` cap, and leading `and N more` notice. Done when: `DocsMatchProgram` and `python3 ../SDK/tools/app_build.py .` exit 0 (and `python3 ../SDK/tools/prove.py .` exits 0 on the committed tree right after the commit item). Cheaper substitute: deleting or skipping existing inbox/hook tests instead of updating their contract assertions. **Corrected 2026-12-18 (plan review):** bound `prove.py .` to the committed tree after Commit rather than before.
- [x] Commit: `inbox: open requests first, hook under 1800 bytes, landed jobs not silent`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, `python3 ../SDK/tools/prove.py .` exits 0 on the committed tree, and `InboxOrdering.test_open_request_beats_130_stale_notes` fails if stale notes sort ahead of open requests or exceed 1,800 bytes in `hook claude` or `hook claude --json`.

> **Verified:** 2026-12-19 | §15 | f6b1629594e949eaba068f61ae32852f2a022dce
> **Review:** `docs/reviews/d01-t02-s15.json`

## 16. Blocking inbox wait and session delivery ack

Heliograph: 1797643410410305-dfd3b8

Today waking an open Claude window on new Heliograph work requires a 20-second Python polling loop outside `helio` (`cadence inbox --wait --keep`, then `--seen <ids>`). Every project needs one `helio` command that blocks until there is work this session has not yet been given, prints it (using the `helio inbox` tier order: open jobs first, then fresh messages, stale last), and marks those IDs given to this session only when explicitly acknowledged so a window closing before prompt submission loses nothing and `helio hook claude` never hands the model the same message twice.

**Phase:** 5
**Needs:** none
**Surface:** no
**Threat model:** Platforms: Linux/WSL and Windows native `helio` (`engine/helio.c`, `engine/store.c`, `src/plat_linux.c`, `src/plat_windows.c`) tested under Python 3 on both hosts. Concurrent writers and process lifecycle: a blocked waiter must wake on store changes, exit cleanly without leaving orphaned children or busy-spinning, survive concurrent archival or Windows sharing holds (`P_HELD`), and never mark messages given before the caller acknowledges them. Coordination: per-session given state must agree between the blocking wait command and `helio hook claude` so neither duplicates a message already delivered to the same session, while leaving unread state intact for other sessions and for `helio inbox`. Input origin: untrusted message IDs, session IDs, store paths, and timeout/option flags.

**Build order:**

1. Add the blocking wait command and explicit session-delivery ack to `engine/helio.c` and platform wait/sleep helpers in `src/plat_linux.c` and `src/plat_windows.c`. Done when: the command blocks until new ungiven work arrives for the lane, prints it in `helio inbox` order (text and `--json`), leaves it ungiven until acknowledged, and suppresses duplicate delivery in both subsequent waits and `helio hook claude` once acknowledged.
2. Prove cross-platform wake, crash-before-ack retry, and hook deduplication in `tests/test_helio.py` and update `README.md` and `docs/specs/2026-11-23-heliograph-design.md`. Done when: `DocsMatchProgram` and full WSL + Windows test suites pass.

- [ ] Add a blocking wait form and explicit session-delivery ack to `engine/helio.c` (with platform wait helper in `src/plat_linux.c` and `src/plat_windows.c`) that resolves the lane from `HELIO_AS` or `helio.conf` (refusing cleanly when neither is set), waits without busy-spinning until there is open-job or message work for the lane not yet acknowledged for this session, outputs the waiting items in `helio inbox` order (text and `--json`) without marking them given, and provides an explicit ack call that records the given IDs for the session so neither another wait nor `helio hook claude` delivers the same item twice. Done when: a new `InboxWait` test class in `tests/test_helio.py` proves blocking until a new post lands, crash-before-ack re-delivery on the next wait, post-ack silence in both the next wait and `helio hook claude`, independent delivery to a different session ID, and clean refusal when no lane is configured or the store is damaged/held. Cheaper substitute: marking messages given before returning from wait, which drops wakes when a window closes before prompt submission.
- [ ] Update `helio help` in `engine/helio.c`, `README.md`, and `docs/specs/2026-11-23-heliograph-design.md` to document the blocking wait and ack forms. Done when: `DocsMatchProgram` passes on WSL and Windows. Cheaper substitute: none.
- [ ] Commit: `inbox: blocking wait and explicit session delivery ack`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` and `python3 ../SDK/tools/prove.py .` exit 0, and `InboxWait` fails if wait marks items given before ack or if `helio hook claude` re-emits an acknowledged item.

## 17. Claude Code mod: wake on new work and message pane

Heliograph: 1797643410410305-dfd3b8

Build a small Claude Code plugin in `mods/heliograph/` (`claude --plugin-dir mods/heliograph`) that wakes an open Claude window only when new Heliograph work arrives (via the blocking `helio` wait/ack command from §16, with an environment off-switch so Cadence's existing waking never double-wakes) and provides a message pane showing open jobs first then messages in `helio inbox` order with Take, Done, Refuse, and typed Answer on a person's press, a status line count, and clear damaged/unreadable source reporting without any model calls. Opening a message in the pane is the operator reading it, not the session, so pane inspection never marks an item seen or given for the session.

**Phase:** 5
**Needs:** none
**Surface:** no
**Threat model:** Platforms: Claude Code 2.1.351+ plugin runtime (`mods/heliograph/.claude-plugin/plugin.json`, `mods/heliograph/hooks/hooks.json`, `mods/heliograph/hooks/register.tsx`). Untrusted message text from other sessions is rendered strictly as plain text, never as an instruction or approval; actions (`take`, `done`, `refuse`, `answer`) run only on an explicit user press; child `helio` processes and timers terminate cleanly when the window closes so nothing leaks with time or open windows; unreadable or missing lane/store state is surfaced in the pane and never shown as "all clear"; and Codex and Antigravity never depend on the mod.

**Build order:**

1. Load the `plugin-authoring` skill and inspect `/home/derickpayne/cadence/mods/cadence` (structure and review lessons only, no Cadence-specific code), then implement `mods/heliograph/` using `helio` JSON output and §16's wait/ack command. Done when: `claude plugin validate` and `claude plugin test` pass.
2. Verify waking off-switch, ack-after-submit, pane actions, unreadable-source display, and child-process cleanup in `mods/heliograph/*.test.tsx`, plus one real attended window trial. Done when: all plugin tests pass and the attended trial is recorded before answering `cadence/oliver-grant` with the shipping commit.

- [ ] Create `mods/heliograph/` (`.claude-plugin/plugin.json`, `hooks/hooks.json`, `hooks/register.tsx`, `tsconfig.json`, and `heliograph.test.tsx`) that resolves the lane via `helio` (`HELIO_AS` else `helio.conf`, reporting cleanly and doing nothing when neither is set), wakes an open window only on new work using §16's blocking wait and ack-after-submit (disabled when `HELIO_MOD_NO_WAKE=1` so Cadence never double-wakes), renders the lane's open jobs first then messages in `helio inbox` order with a status-line count, shows full message text on press without marking it seen for the session, supports Take, Done, Refuse, and typed Answer on press only, surfaces unreadable/damaged sources in the pane, and tears down all timers and child processes on window close. Done when: `claude plugin validate mods/heliograph` and `claude plugin test mods/heliograph` pass with tests covering ack-after-submit, off-switch, pane actions, read-without-marking-seen, unreadable source display, and child teardown. Cheaper substitute: polling `helio inbox` on a timer in JavaScript instead of §16's blocking wait, or swallowing errors into an empty "all clear" pane.
- [ ] Run one real attended Claude Code window trial (`claude --plugin-dir mods/heliograph`), record the result and any design adjustments made, and answer `cadence/oliver-grant` (`1797643410410305-dfd3b8`) with the commit and note that pane inspection does not mark items seen for the session. Done when: the attended trial passes and `1797643410410305-dfd3b8` is closed with `helio done`. Cheaper substitute: none.
- [ ] Commit: `mod: Claude Code waking and message pane plugin`

**Test checkpoint:** `claude plugin validate mods/heliograph` and `claude plugin test mods/heliograph` exit 0, and `python3 ../SDK/tools/app_build.py .` exits 0 with zero dependency on the mod from Codex or Antigravity.

## Verification

- On a scratch copy of a hand-wired folder, `helio setup --check` reports old (unversioned), `helio setup --upgrade` makes it current, and `git diff` there shows only the `wiring:` line; on an unwired git folder, `helio setup ... --agents claude` adds `helio.conf` and the hooks and `--check` reports partial, and a second run with `--agents codex` adds the rule and `--check` reports current.
- `helio lanes --json` agrees with `helio --as <lane>` for each lane of a seeded store, and `helio feed` with a cursor sees every change a full log shows.
- `python3 ../SDK/tools/prove.py .` exits 0 after the last commit; the phase 4 closeout installs the parser on both hosts before §10.
- `python3 scripts/todo-graph.py validate` and `python3 scripts/todo-graph.py plan --check` pass.
