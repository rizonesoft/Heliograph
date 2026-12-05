---
schema_version: 1
id: heliograph
domain: 01-heliograph
status: done
title: "TODO-01 -- Heliograph"
---

# TODO-01 -- Heliograph

> **Goal:** Heliograph does all that its approved design says: the store stays small, a silent taker is reported, every command can be read by a script, and a driver can use it as its queue.

> **Current state:** Measured 2026-11-24 at `438d434`. Messages, jobs with one taker, routing to the lane that owns a path, the Claude hook, overdue jobs, overlap warnings and the daily summary work and are tested in `tests/test_helio.py`; they get no section here. Missing: archiving (`engine/store.c` says "archive it" and there is no such command), expiry, sign-of-life reports, messages for one session, project privacy in `log` and `show`, fixed marks around inbox and log lines, a mark for landed work, an unowned path sent to its repository only, `--json`, `hello`, `summary`, and `take` without an id. There is no installer: the two programs in `~/ImpossibleOS/bin`, `helio.cmd` there and the wrapper in `~/.local/bin` were copied by hand, no folder with `helio` is on Windows' `PATH`, and nothing records which commit is installed. The design's command list also differs from the program's. `tools/mail.py`, which the design says to remove, is in neither this repository, Impossible SDK nor the history of the local Impossible OS clone.

## Inputs

- `docs/specs/2026-11-23-heliograph-design.md`: the approved design; each item names the heading it comes from.
- `engine/store.c`: messages, steps and keys (§1, §2, §3, §4, §6, §8). `engine/watch.c`: overdue work and the summary (§3, §5). `engine/place.c`: sessions (§4, §5, §6). `engine/helio.c`: commands and output (all).
- Impossible SDK `tools/app_build.py` and `tools/prove.py`: what builds and proves a commit (§15, §17). Its `08-release` file plans packages for released programs; §15 and §16 install from a checkout and end when such a package replaces them.
- `src/plat_linux.c`, `src/plat_windows.c`: the only files that call a system (§2).

## Outcome

- A closed job and a seen heads-up leave the working store by month, and can still be shown and answered.
- No job is taken twice and no keyed message is sent twice because of archiving, raced from Windows and WSL.
- A silent taker reaches the sender and the owner, and the job stays with its taker until someone releases it.
- One command builds, tests and installs Heliograph, and one removes it; after each phase the installed program is the tested one, and the one before it can be put back.
- Every command has a `--json` form, and `helio take --kind request --lane neon-a --json` takes one job.

**Adjacency:** list=applicable @ D01 T01 §7; document=not-applicable (messages are read in a terminal or by a script); settings=applicable @ D01 T01 §5; reporting=applicable @ D01 T01 §10; notifications=applicable @ D01 T01 §5; permissions=applicable @ D01 T01 §7; audit=applicable @ D01 T01 §3; exchange=applicable @ D01 T01 §10; reverse=applicable @ D01 T01 §5

**Adjacency rationale:** The log is the list and is kept inside a project by §7. The only new setting is how long silence lasts, read in §5. JSON (§10) is the report and the exchange form; nothing is imported. Archived steps stay readable in §3, which keeps the trail. The installer keeps the program before it and can remove everything it made (§15). The reverse of a take is `release`, which exists and which §5 proves still works after a silent report; archiving has no undo because an archived message still opens by its id.

## Implementation Order

| Order | Section | Deliverable | Depends On | Status |
| ----- | ------- | ----------- | ---------- | ------ |
| 1 | §1 | Steps that notice an archived job | -- | [x] |
| 2 | §2 | Move a closed message to its month | §1 | [x] |
| 3 | §3 | Read, answer and repeat archived messages | §2 | [x] |
| 4 | §4 | Sessions announced by every call | -- | [x] |
| 5 | §5 | Report of a silent taker | §4 | [x] |
| 6 | §6 | Messages for one session | §5 | [x] |
| 7 | §7 | Projects kept apart in log and show | -- | [x] |
| 8 | §8 | Mark for landed work | §2 | [x] |
| 9 | §9 | Fixed marks around every shown message | §7 | [x] |
| 10 | §10 | JSON writer and one reply per call | §3, §5, §6, §8, §9 | [x] |
| 11 | §11 | Take the next job as a queue | §10, §22 | [x] |
| 12 | §12 | Expiry of seen heads-ups and findings | §3, §4 | [x] |
| 13 | §13 | Design and help that match the program | §11, §12, §14, §21, §23 | [x] |
| 14 | §14 | Unowned paths kept to their repository | §4, §6 | [x] |
| 15 | §15 | Quick installer | -- | [x] |
| 16 | §16 | Installer for Windows sessions | §15 | [x] |
| 17 | §17 | Installed program replaced after a tested phase | §15, §16 | [x] |
| 18 | §18 | Session tie and listing tests held to their result | §14 | [x] |
| 19 | §19 | Archive paths opened without following a swapped folder | §3 | [x] |
| 20 | §20 | Windows launches from WSL that survive an interop timeout | §17 | [x] |
| 21 | §21 | JSON for the inbox, log, show and check | §10 | [x] |
| 22 | §22 | JSON for sending, job changes, archive and working | §10, §21 | [x] |
| 23 | §23 | Summary command read from the day's snapshot | §10 | [x] |
| 24 | §24 | Folder holds that outlast a busy Windows host | -- | [x] |
| 25 | §25 | A held archive folder named as held | §24 | [x] |
| 26 | §26 | File reads and moves that outlast a busy Windows host | §24 | [x] |
| 27 | §27 | Lock test cleanup and the §26 run record | §26 | [x] |
| 28 | §28 | Lock helper proofs of release order and closed pipes | §27 | [x] |
| 29 | §29 | Lock helper release bound under repeated interrupts | §28 | [x] |
| 30 | §30 | Agent named by the session variable that names the session | §4 | [x] |
| 31 | §31 | Stale work named stale in the inbox | §5 | [x] |
| 32 | §32 | Inbox of 99 rows, stale first, then oldest first | §31 | [x] |
| 33 | §33 | New inbox installed and proven in every wired project | §32, §17 | [x] |
| 34 | §34 | Cadence back on the Heliograph hook | §33 | [x] |
| 35 | §35 | Secret marks matched only at a word start | -- | [x] |
| 36 | §36 | Daily archive that says why it failed | -- | [x] |
| 37 | §37 | Daily archive slot given back after a failure | §36 | [x] |
| 38 | §38 | Archive batches read in time linear in the store | §37 | [x] |
| 39 | §39 | Sending refusals that say what is wrong | -- | [x] |
| 40 | §40 | Message times that are real calendar dates | -- | [x] |
| 41 | §41 | Session-variable README note and legacy inference docs | §30 | [x] |
| 42 | §42 | Orphan .pub cleanup and closing-barrier doc note | §37, §38 | [x] |

## 1. Steps that notice an archived job

> **Started:** 2026-11-24T19:09Z

**Corrected 2026-11-24:** Incorporated all seven Plan review findings (`docs/reviews/01-heliograph/D01-T01-s01.md`): (1) Build `p_remove` first (before `change_job`), implementing durable file removal + parent-folder flush in `src/plat_linux.c` (`unlink` + `settle` via `fsync(dir_fd)`, tolerating `EINVAL`/`ENOTSUP`) and `src/plat_windows.c` (`DeleteFileW` with transient sharing retry + parent-folder `CreateFileW(FILE_FLAG_BACKUP_SEMANTICS)`/`FlushFileBuffers`, tolerating `ERROR_ACCESS_DENIED`/`ERROR_INVALID_FUNCTION`/`ERROR_NOT_SUPPORTED`/`ERROR_INVALID_PARAMETER`, returning `P_MISSING` on `ERROR_FILE_NOT_FOUND`/`ERROR_PATH_NOT_FOUND` and `P_FAILED` on other errors); exercise both Linux and Windows binaries on existing-file deletion, neighbor preservation, `P_MISSING` on repeat, and observable `P_FAILED` on flush/directory failure. (2) In `store_job`, check the live `<id>.post` via a fresh `live_post` read BEFORE `gap()` decides missing-step damage AND at the full-chain (`MOST_LINKS`) return; distinguish proven `P_MISSING` (`S_REFUSED`, `"it was archived"`, exit 2) from read/IO errors (`P_FAILED`/`P_TOO_LARGE` -> `S_DAMAGED`, exit 3), testing with a populated `store_open` snapshot plus a control where the live post exists and a genuine link gap still exits 3. (3) In `change_job`, remove the newly created step ONLY when THIS call created it (`make` returned `S_OK`, never on `P_EXISTS` collision) AND `live_post` returned proven `P_MISSING` (`S_REFUSED`); treat `p_remove` returning `P_OK` or `P_MISSING` as clean (`S_REFUSED`, `"it was archived"`), and surface any `live_post` IO error or `p_remove` `P_FAILED` as `S_DAMAGED` (exit 3) without deleting a live step; crash-after-link-publication orphan sweep using `archive/<year-month>/<id>.post` is explicitly owned by `§2`. (4) Preserve the distinct `S_REFUSED` (`"it was archived"`) result through all callers (`engine/helio.c`: `show`, `into_inbox`, `into_log`, `line`, hook; `engine/watch.c`: `watch_summary`): direct `show` exits 2 with `"it was archived"` and skips `.seen.*`, while live listings/hooks/summary skip concurrently archived messages without printing `"damaged"`, exiting 3, or counting damage. (5) Apply the same post-write second-look + `p_remove` rollback to `store_seen` so a recipient racing archive removal never leaves an orphan `.seen.*` file. (6) Add two independently synchronized pause points in `tests/racer.c` (using a pure C callback on `struct store` that is `NULL` in production): one before `store_job`'s second look (verifying `S_REFUSED` `"it was archived"` with populated `store_open`), and one between `store_job` and `add_link` plus verification that the link was created and then removed (leaving `messages/` empty), plus a paused `store_seen` race test and exact result/reason checks so reverting either guard fails its corresponding test.

Archiving removes files that `store_job` reads one by one. A reader that holds the post while the steps go away would see an open job and take it again. The rule: archiving removes the post first, and whoever reads or makes a step looks for the post again afterwards.

**Phase:** 1
**Needs:** none
**Surface:** no

**Build order:**

1. Add `p_remove` to `engine/plat.h`, `src/plat_linux.c`, and `src/plat_windows.c`. Done when: both platform binaries remove an existing file, preserve a neighbor, return `P_MISSING` on repeat, and return `P_FAILED` when delete or required flush fails.
2. Add the live-post second look and rollback guards to `store_job`, `change_job`, and `store_seen` in `engine/store.c`, and preserve `S_REFUSED` (`"it was archived"`) through callers in `engine/helio.c` and `engine/watch.c`. Done when: a removed post never reads open or damaged, no orphan link or seen mark survives, and IO/flush errors surface as exit 3.
3. Cover both independent pause points, populated `store_open` snapshots, seen-mark races, error/collision preservation, and `p_remove` in `tests/racer.c` and `tests/test_helio.py`. Done when: each test fails when its corresponding guard is reverted.

- [x] Look for the live post again at the end of the chain in `store_job` of `engine/store.c` (design, "How is nothing lost or done twice?"). Done when: a removed post gives "it was archived" and exit code 2, never open. Cheaper substitute: waiting a day before archiving.
- [x] Look again after a step is made in `change_job` of `engine/store.c`, and remove the step this call made when the post is gone. Done when: no step without a post is left and the call is refused. Cheaper substitute: looking only before.
- [x] Add `p_remove` to `engine/plat.h`, `src/plat_linux.c` and `src/plat_windows.c`, removing one file and flushing its folder. Done when: a missing file gives `P_MISSING` on both systems. Cheaper substitute: a removal that ignores failure.
- [x] Pause a racer between reading and writing a step in `tests/racer.c`, remove the post and steps meanwhile, and let it go on. Done when: `tests/test_helio.py` sees a refusal and an empty folder, and fails with either second look removed. Cheaper substitute: a test without the pause.
- [x] Commit: `store: steps notice an archived job`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-24 | §1 | b671912bc78b1d68e4a800a14d0fc1615cc5c4b1
> **Review:** `docs/reviews/d01-t01-s1.json`

## 2. Move a closed message to its month

> **Started:** 2026-11-25T00:39Z

**Corrected 2026-11-25:** re-planned with `todo-graph.py replan` (original build began 2026-11-24T19:55Z; prior review chain kept as `docs/reviews/01-heliograph/D01-T01-s2-chain1.md`) to resolve three mutually exclusive demands raised across Reconciliation 5 and 6: (a) Windows UNC/9p directory flush (`\\wsl.localhost\...`): Microsoft's `P9Rdr` kernel redirector unconditionally returns `ERROR_INVALID_FUNCTION`/`ERROR_NOT_SUPPORTED` for `FlushFileBuffers` on directory handles while strictly supporting `FlushFileBuffers` on file handles; therefore directory flushes are strictly enforced on Linux and local Windows NTFS, while on Windows UNC/9p redirector paths `CreateFileW` directory-open checks and file-handle `FlushFileBuffers` (`p_write` + `p_sync` on every archive copy) are strictly enforced and live sources are preserved on any file write/flush or directory-open error so Windows `helio archive` works on the designated WSL store. (b) Lock-free daily 200-job cap: `archive_daily` uses 10 immutable exclusive-create slots (`summary/<YYYY-MM-DD>.slot.0` .. `.slot.9`, 20 jobs each, honoring legacy `.claiming` debits) plus per-slot `.done.<k>` completion files and publishes `summary/<YYYY-MM-DD>.archived` on exhaustion, all 10 `.done.<k>` complete, or stale-slot recovery (`>= 60s` without a lock file), propagating any I/O error as exit 3. (c) Cross-host 1,000-round race on the designated WSL store (`\\wsl.localhost\...`): Windows + WSL archivers move 1,000 distinct eligible jobs across 1,000+ single-message rounds while Windows + WSL concurrent readers run 1,000+ rounds until both archivers finish, verifying `store_open`, full parsed readability of all 20 live controls, 100% presence of all 1,000 eligible IDs across `messages/` and `archive/<month>/`, and full parsed readability of a rotating window of 10 eligible IDs per round, alongside Windows + WSL takers confirming zero duplicate takes and zero missing messages.

**Corrected 2026-11-24:** Incorporated `§1` plan review finding 2 and all ten `§2` Plan review findings (`docs/reviews/01-heliograph/D01-T01-s2-chain1.md`): (1) Late `.seen.*` preservation: during orphan sweep, copy any valid live `<id>.seen.*` (`"seen\n"`) to `archive/<year-month>/` (durable write + byte-compare on `P_EXISTS`) BEFORE removing the live mark so a `show` racing post removal never loses its seen mark. (2) Safe recovery invariant: orphan cleanup runs ONLY when live `messages/<id>.post` is proven `P_MISSING` AND `archive/<year-month>/<id>.post` + its archived chain validate to a terminal state (`DONE` or `REFUSED`); while live `.post` exists, resume copying and preserve all live files on any conflict; `store_check` distinguishes an interrupted archive (validated archived terminal chain) from genuine damage (missing step or unarchived orphan exits 3). (3) Durable directory creation and copy publication: flush parent and new directories in `p_folder` on Linux and Windows, add `p_sync` to flush an existing identical archive copy before deleting any live source (closing the `P_UNFLUSHED` retry window), and never remove live sources on write/flush error (exit 3). (4) Keyed-send safety before activation: `store_post` checks `archive/<year-month>/<id>.post` on keyed retries so retrying an archived keyed message returns the original ID without creating a new live post or allowing a second take (tested across post removal and after cleanup). (5) Eligibility contract: only jobs (`request`/`handoff`) in `DONE` or `REFUSED` with `now.when <= now` and `now - now.when >= 30 days` move, to `archive/<YYYY-MM>/` derived from the ID's creation timestamp; non-job messages stay live pending `§12`; tested at `30d-1s`, `30d`, future `when`, and cross-month creation vs closure. (6) Daily 200-message auto-archive trigger: first `inbox` of the day after `watch_summary` checks `summary/<YYYY-MM-DD>.archived`, archives up to 200 eligible messages, and writes `summary/<YYYY-MM-DD>.archived` on completion so hook-first, simultaneous inboxes, interruption resume, same-day skip, next-day re-trigger, and explicit `helio archive` drain all work deterministically. (7) Overfull-store recovery: `helio archive` enumerates `messages/` in bounded batches without tripping `MOST_NAMES` in `store_open`, draining an overfull store back to normal access while preserving ineligible jobs and `key.*` reservations. (8) Manual `helio archive` CLI contract: runs without `--as`, refuses extra args with exit 2, archives healthy eligible neighbors in mixed batches while naming damaged IDs and exiting 3 on any damage/conflict/IO error, exits 1 when zero eligible messages exist, and exits 0 when at least one eligible message was archived or moved by a concurrent peer. (9) Cross-host race test: runs on WSL against Windows without skipping, racing real archivers, takers, and readers across 1000 rounds and verifying every eligible closed job moved with its complete terminal chain while live controls had zero duplicate takes and zero missing messages. (10) Build order: add `engine/archive.h` and `engine/archive.c` to `CMakeLists.txt` and wire `helio archive` before running interruption and race tests through the production path.

A job done or refused for 30 days moves to `archive/<year-month>`. The month comes from the message's own id, so the place needs no index. `helio archive` does it, and the first inbox of the day does at most 200.

**Phase:** 1
**Needs:** wsl-windows-interop
**Surface:** no

**Build order:**

1. Add `p_sync` and durable `p_folder` flush to `engine/plat.h`, `src/plat_linux.c`, and `src/plat_windows.c`; write `engine/archive.h` and `engine/archive.c`, add them to `CMakeLists.txt`, wire `store_post` archived-key lookup and `store_check` interrupted-archive recognition in `engine/store.c`, and wire `helio archive` plus the daily 200-message inbox trigger in `engine/helio.c`. Done when: a closed job's files move durably to its month and are gone from `messages`, keyed retries are safe, and overfull stores drain.
2. Cut it off at every point (checking `helio check` before retry), test late `.seen.*` preservation, eligibility boundaries, daily 200-message trigger, conflicts, IO/flush errors, overfull recovery, and race Windows + WSL archivers, takers, and readers across 1000 rounds in `tests/test_helio.py`. Done when: a second run finishes every cut cleanly with nothing lost, zero duplicate takes, and zero missing messages.

- [x] Copy the post, steps and seen marks to `archive/<year-month>/` in `engine/archive.c`, each complete or not at all, before anything is removed (design, "How is nothing lost or done twice?"). Done when: the copies equal the originals byte for byte. Cheaper substitute: moving files one at a time.
- [x] Remove the post, then the seen marks, then the steps from last to first in `engine/archive.c`. Done when: a kill at any moment leaves a store that `helio check` can tell from damage and the next run finishes. Cheaper substitute: any order.
- [x] Refuse an open, taken or damaged job in `engine/archive.c`. Done when: none of the three is moved and a damaged one is named. Cheaper substitute: skipping silently.
- [x] Refuse to replace a copy that differs in `engine/archive.c`. Done when: a planted different copy gives exit code 3 and both stay. Cheaper substitute: replacing it.
- [x] Add `archive` to the commands in `engine/helio.c`, and 200 messages after the daily summary. Done when: two runs at once move each message once and both exit 0. Cheaper substitute: a lock file.
- [x] Race archivers with takers and readers from Windows and WSL in `tests/test_helio.py`. Done when: no job has two takers and no message is missing in 1000 rounds. Cheaper substitute: one system.
- [x] Commit: `archive: closed jobs move to their month`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §2 | 8f9752acd0ec10475197ed6b416d1698e43a4a40
> **Review:** `docs/reviews/d01-t01-s2.json`

## 3. Read, answer and repeat archived messages

> **Started:** 2026-11-25T04:36Z

**Corrected 2026-11-25:** Incorporated all eight Plan review findings (`docs/reviews/01-heliograph/D01-T01-s3.md`): (1) Archived `show` seen marks: when `helio show <id>` reads an archived message (`m.archived`) addressed to `me`, it persists the seen mark directly to `archive/<YYYY-MM>/<id>.seen.<me>` (never `messages/`), exiting 0 on first and repeated reads with zero live files created; if a live `show` races a real archiver between reads, it falls back to the archive copy (while preserving §1's exit-2 refusal when no archive copy exists). (2) Separate explicit-ID vs live-scan lookups: `store_message` resolves live `messages/` first and falls back to `archive/<YYYY-MM>/` ONLY on proven `P_MISSING` (setting `m.archived = true`, preserving exit 2 for invalid/unknown IDs and exit 3 for read/parse errors), while `store_message_live` stays live-only for `every()` (`inbox`, plain `log`), `watch_summary`, and the live loop of `store_check`. (3) Complete archived chain replay and refusal safety: `store_job` replays the complete chain from `m->archived ? archive/<YYYY-MM>/ : messages/`, asserting exact terminal state (`done`/`refused`) and actor across multi-step chains (`taken`/`released`/`taken`/`done|refused`), rejecting broken/incomplete archive-only chains as `S_DAMAGED` (exit 3), and `store_take`/`store_release`/`store_end` refuse archived IDs with exit 2 (`"it was archived"`) leaving both `messages/` and `archive/` untouched. (4) Interrupted-move handling: `log --all` deduplicates IDs present in both `messages/` and `archive/<YYYY-MM>/` so each message appears once with its complete state; `store_check` accepts a byte-identical in-progress archive copy alongside a live post, flags a conflicting copy as damage, and reports an incomplete archive-only job as damaged. (5) Archive validation contract in `store_check`: performs full structural and content-rule validation on every archived file (truncated/corrupted posts, body-length/header mismatches, month-folder vs ID-timestamp mismatches, missing/gapped/invalid/non-terminal job steps, orphan links/seen marks, malformed seen marks, unexpected files/folders, conflicting in-progress copies, and unreadable files, naming the offending file/ID and exiting 3); same-length payload edits that remain structurally valid cannot be detected without external checksums, which the stored plain-text format does not carry. (6) `answer` verification: asserts one new live reply in `messages/` with exact `to`, `subject`, `body`, and `re` equal to the archived ID, readable by the original sender in a fresh process, and verifies unknown/unreadable parents create no reply. (7) Keyed repeat at capacity: `store_post` checks an existing `--key` reservation (live or archived) BEFORE enforcing the live-store admission limit (`store_max_names / 2`), so an exact repeat returns its original ID at capacity, a conflicting repeat refuses, and a genuinely new send remains subject to the limit. (8) `log --all` traversal: wired via `o->all`, emits live rows plus archived months newest-month-first using bounded per-month batch traversal (unbounded by `store_open`'s `MOST_NAMES`), keeps plain `log` live-only, exits 1 on an empty/new store before `archive/` exists, and prints healthy rows while exiting 3 on a damaged/unreadable month.

An archived message must still be found by its id. Without this a keyed send repeated after archiving would make the message again, because `store_post` sees no post.

**Phase:** 1
**Needs:** none
**Surface:** no

**Build order:**

1. Let `engine/store.c` look in the month that the id names. Done when: `show` and `answer` work on an archived id.
2. Cover repeats in `tests/test_helio.py`. Done when: a repeated key makes nothing new.

- [x] Read an archived message in `store_message` of `engine/store.c`, kept apart from the live look of §1. Done when: `helio show` gives the same text before and after archiving. Cheaper substitute: "there is no such message".
- [x] Read an archived job's steps in `store_job` of `engine/store.c`. Done when: its line still names who closed it. Cheaper substitute: "closed" alone.
- [x] Give the first id for a repeated key in `store_post` of `engine/store.c` when its message is archived. Done when: the repeat prints the first id and `messages` gains no file. Cheaper substitute: removing the key when archiving.
- [x] Refuse take, release, done and refuse on an archived id in `engine/store.c`. Done when: each exits 2 and says it is archived. Cheaper substitute: exit code 3.
- [x] Show archived messages with `log --all` in `engine/helio.c`, newest month first. Done when: a test of two months lists both in order. Cheaper substitute: the live store only.
- [x] Examine archived files in `store_check` of `engine/store.c`. Done when: a byte changed in an archived file is reported. Cheaper substitute: trusting the archive. **Corrected 2026-11-25:** validates structural and content-rule damage across archived posts, steps, seen marks, and month folders (same-length valid-payload edits require external checksums not carried by the plain-text format; see decision in `docs/phase-runs/2026-11-24-phase-1.md`).
- [x] Commit: `archive: still found by its id`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §3 | 9093c2f9aa6e806af45ebde1b1708ca5be282602
> **Review:** `docs/reviews/d01-t01-s3.json`

## 4. Sessions announced by every call

> **Started:** 2026-11-25T06:28Z

Only the Claude hook announces a session, and it records a time alone. Codex and Antigravity never hook, so they look silent. Every call that names its lane becomes a sign of life, and `helio hello` records agent and repository. **Corrected 2026-11-25:** Plan, Round 1, Completion, and Reconciliation reviews (`docs/reviews/01-heliograph/D01-T01-s4.md`) clarified and redesigned per-session updates: replace lock files entirely with lock-free monotonic CAS generation files (`<base>` for seq 0, `<base>~<seq>` for seq >= 1) created atomically via `p_create_excl` (retrying on `P_EXISTS` with merged `agent` and monotonic `time`, sweeping the superseded generation best-effort, and grouping by highest generation in `place_session`/`place_each_session`) so there are zero lock files, zero stale-lock recovery races, zero lock timeouts, a single atomic publication point (pre-publish failures leave prior metadata untouched; post-publish `P_UNFLUSHED` reports exit 3 with explicit un-flushed wording), and read-error propagation in `place_each_session` and `place_busy`; resolve integration session IDs from `HELIO_SESSION`, else the single set integration env var (`CODEX_THREAD_ID`, `ANTIGRAVITY_CONVERSATION_ID`, `CLAUDE_CODE_SESSION_ID`), else a deterministic `nested-<16-hex>` hash of all set integration vars (failing on allocation error) so nested siblings stay distinct while every command in one child agrees; read strict one-token `repository: <name>` from `helio.conf` (leaving it empty outside a configured repository); announce best-effort across `help` (when store and lane are available), `init` (after creation), `archive`, and valid `hook` (continuing delivery on warning); validate `<agent>` and `session_ok` (1..64 bytes unchanged by `clean`) before `store_open`; validate complete named-session filenames in enumeration; and exercise `place_session`/`place_each_session` through the C test harness with a 512-byte read cap.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Widen the file in `engine/place.c`. Done when: an old file with a time alone is still read.
2. Call it from `engine/helio.c`. Done when: each command changes the time.

- [x] Record time, agent, repository and session in `place_hello` of `engine/place.c` (design, "How does it find the reader?"). Done when: each is read back and an old file still counts. Cheaper substitute: the time alone.
- [x] Keep one file for each session of a lane in `engine/place.c`. Done when: two sessions of one lane do not overwrite each other. Cheaper substitute: one for the lane.
- [x] Add `hello <agent>` to the commands in `engine/helio.c`, and use it in the hook. Done when: an unknown agent exits 2 and the three known ones are stored. Cheaper substitute: the hook only.
- [x] Announce the lane on every other call in `engine/helio.c` without failing it. Done when: an unwritable `sessions` leaves the command's exit code unchanged and says why. Cheaper substitute: ignoring it.
- [x] Commit: `sessions: every call is a sign of life`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §4 | 5da8c72349bd58f046552c217fe829bc925152e4
> **Review:** `docs/reviews/d01-t01-s4.json`

## 5. Report of a silent taker

> **Started:** 2026-11-25T11:27Z

A job taken by a lane that has gone quiet is reported even when it has no due time. It is never handed on by itself. **Corrected 2026-11-25:** Plan review (`docs/reviews/01-heliograph/D01-T01-s5.md`) clarified: initialize silence thresholds and lazy session loading in shared `fill_inbox` so `hook claude` and `inbox` behave identically; load sessions lazily with an explicit failure state (`SESS_FAILED`) only when a relevant `TAKEN` job needs classification so unreadable sessions never break unrelated exit codes or fabricate false `SILENT` labels; persist each repository's configured `silent:` threshold per project (`<store>/silent/<project>`, overridden by live `helio.conf` for its own project, defaulting to 120 minutes; an edit to `silent:` in `helio.conf` becomes shared-store-authoritative on the next `helio` call in that repository, synced by `place_record_silent` before reporting and summary) so shared-store summaries and out-of-repo readers use each job's project threshold regardless of first-caller order; accept positive integers up to the checked `uint64_t` conversion bound (`UINT64_MAX / 60000000` minutes); refresh the calling session before `watch_summary` on `inbox`/`hook` so a returning taker clears its own alert; and list overdue+silent jobs under both `Overdue` and `Silent` (excluding them from `Taken`) in the daily summary.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Decide silence in `engine/watch.c`. Done when: it is a pure function of the sessions, the job and the clock.
2. Show it in `engine/helio.c`. Done when: the sender and the owner see it and others do not.

- [x] Write `is_silent` in `engine/watch.c` from the taker's session, else its lane (design, "How is nothing lost or done twice?"). Done when: a table of times and sessions passes. Cheaper substitute: the age of the take.
- [x] Read `silent: <minutes>` from `helio.conf` in `engine/place.c`, 120 when absent. Done when: a wrong value is refused with its line. Cheaper substitute: a fixed time.
- [x] Return a silent job to its sender and the owner in `into_inbox` of `engine/helio.c`, marked SILENT. Done when: both see it, a stranger does not and the taker keeps it. Cheaper substitute: the owner alone.
- [x] Add a Silent part to the summary in `engine/watch.c`. Done when: the count and the job are there. Cheaper substitute: counting it as Taken.
- [x] Release a silent job and take it again in `tests/test_helio.py`. Done when: only `helio release` frees it. Cheaper substitute: a release by itself.
- [x] Commit: `watch: a silent taker is reported`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §5 | 34e4b9735c265e86c084d2f1cc0647732272c95b
> **Review:** `docs/reviews/d01-t01-s5.json`

## 6. Messages for one session

> **Started:** 2026-11-25T12:36Z

The design lets a message be for a session, not only a lane. `--for-session <name>` adds it to the reader. **Corrected 2026-11-25:** Plan review (`docs/reviews/01-heliograph/D01-T01-s6.md`) and Round 1 review clarified: validate `seen.*` filenames through one shared `store_valid_seen_event` grammar in `store_check`, `archive.c` (admission, recovery, sweep, and archive check), using `seen.<proj>+<lane>`, `seen.<proj>+<lane>+<32-hex-sha256-128>`, and lane-wide owner alert ack `seen.<proj>+<lane>~alert[NNNN]` (with exact byte-length payload checks and existing-mark verification on `P_EXISTS`); refuse `--for-session` containing secrets in `store_post` and refuse literal or `path:`-resolved `/all` in `store_post` (before key reservation) and `store_parse_post`; block mismatched or unnamed sessions on the addressed lane from refusing self-addressed or owner-addressed targeted jobs in `objection` and replay; acknowledge silent-session owner alerts on successful `helio show <id>` only when an alert is currently outstanding (keyed by release generation `links`), using a lane-wide `~alert` mark scoped to the destination project's owner without hiding the message from the target or clearing independent overdue reporting; distinguish absent/seen/error in live-disk `store_was_seen` (suppressing escalation on read error); measure silence from send time (or release time for reopened jobs); document both `--session` and `--for-session` roles in `help` and display `(for <session>)` in `show`/listings; and update both installed WSL and Windows binaries together via `tools/install.py --phase 2` before any caller sends a targeted `--for-session` post or any named caller runs `show` against a shared store (legacy posts remain fully compatible).

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Add the field in `engine/store.c`. Done when: a message without it is read as before.
2. Use it in `is_for` of `engine/store.c`. Done when: the other sessions of the lane do not see it.

- [x] Write and read `for:` in `store_post` and `store_message` of `engine/store.c` (design, "What does a message hold?"). Done when: old messages pass `helio check` and a bad name is refused. Cheaper substitute: a name in the subject.
- [x] Compare the session in `is_for` and `objection` of `engine/store.c`. Done when: another session of the lane neither sees nor takes it. Cheaper substitute: hiding it in the inbox alone.
- [x] Mark it seen for a session in `store_seen` of `engine/store.c`. Done when: one session's look does not hide another's message. Cheaper substitute: one mark for the lane.
- [x] Show it to the owner when the session is silent in `engine/helio.c`. Done when: it appears once for the owner after the time of §5. Cheaper substitute: it waits unseen.
- [x] Commit: `messages: for one session`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §6 | 761a76efa0ac63be8ed968b3f1db6b6a707e5424
> **Review:** `docs/reviews/d01-t01-s6.json`

## 7. Projects kept apart in log and show

> **Started:** 2026-11-25T13:57Z

The design says a session sees only its own project's messages and those sent to it by name. Today `log` prints every project and `show` opens any id. **Corrected 2026-11-25:** Plan review (`docs/reviews/01-heliograph/D01-T01-s7.md`) clarified: enforce `may_see` in `change_job` (`take`, `release`, `done`, `refuse`) immediately after loading the post so foreign IDs return the exact missing-message refusal (`there is no such message`) without disclosing state; reject explicitly empty or malformed `--as` / `HELIO_AS` (including present-but-empty `HELIO_AS=""`) and fail closed on lane allocation failure in `log` so a scoped call can never silently widen to owner all-project mode; require `--as` or `--all` for `log` outside a configured repository while keeping both named-lane and project-only `helio.conf` checkouts scoped to their project under both `log` and `log --all` (walking ancestors via `p_cwd` to the exact POSIX, Windows drive, or UNC share root with fail-closed error handling); pass a visibility predicate into `archive_every` before archived chain replay so foreign damaged archived chains cannot affect a scoped caller; scope `watch_classify_job` / `watch_classify_session_silent` session reads to the exact taker session (`place_session`) for named takes and taker lane (`place_lane_sessions`) for sessionless takes so unrelated unreadable session files never mark a visible `log` damaged; keep `inbox`'s automatic `archive_daily` error message generic (no foreign IDs on stderr; detailed report stays on explicit `helio archive`), noting that `summary/<day>.md` remains a persisted store-wide owner report; check `may_see` at the top of each `show` rendering pass (including concurrent-archive fallback) and in `into_inbox`; update `help` and `README.md`; and verify exact `(rc, stdout, stderr)` missing-ID equivalence and zero message-state side effects (no reply, key reservation, job step, seen mark, or alert ack; `§4` session announcements still run) across live and archived foreign IDs.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Write one rule in `engine/store.c`. Done when: it decides from the message and the lane alone.
2. Use it in `engine/helio.c`. Done when: a same-project sibling can read a session-targeted message through `log` and `show`, while `inbox` and `hook` withhold it and its read leaves the target's unread state intact.

- [x] Write `may_see` in `engine/store.c`: the project of either side, or sent to this lane (design, "How does it find the reader?"). Done when: a table of both sides passes. Cheaper substitute: the receiving side alone.
- [x] Keep to it in `log`, `show` and `answer` of `engine/helio.c`. Done when: a stranger's id exits 2 with the words of a missing one. Cheaper substitute: a warning.
- [x] Show every project with `log --all` when no lane is named outside a configured repository in `engine/helio.c`, for the owner's terminal. Done when: a call with a lane or inside a configured checkout stays inside its project. Cheaper substitute: no way to see all.
- [x] Commit: `messages: projects stay apart`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §7 | 36dc2566ca3068ea62fc0d9b3cc07c8c442fa3cd
> **Review:** `docs/reviews/d01-t01-s7.json`

## 8. Mark for landed work

> **Started:** 2026-11-25T16:23Z

A linked commit marks a job landed and closes nothing. The engine starts no program, so the caller gives the commit. **Corrected 2026-11-25:** Plan and Round 1 reviews (`docs/reviews/01-heliograph/D01-T01-s8.md`) clarified: dispatch `landed` explicitly to `store_landed` (never falling through to `store_end`); validate commit syntax (7 to 64 hex digits, normalized to lowercase) and session syntax in CLI before `store_open` as well as in `store_landed`; enforce `wrong_dest_session` precedence before sender/owner overrides so session-targeted jobs cannot be marked by a wrong/empty sibling session; treat atomic `make_ex` publication after pre-check authorization as final and immutable (no post-hoc rollback that could erase another caller's acknowledged mark), call `p_sync` on `P_EXISTS` repeats so an unflushed prior publication is durably flushed before exit 0, and promote any concurrently archived published mark via `archive_promote_landed` (`copy_durable` + live removal, returning exit 0) so an acknowledged mark always survives and an exit-2 refusal (before `make_ex`) never introduces an archived mark; merge both archived and live landed marks in `store_landed_commits` and `archive_every` so duplicate-post and interrupted-archive states never hide an acknowledged commit; load landed marks after visibility/eligibility checks, propagate read/flush/OOM errors as exit 3, bound inbox/hook commit display so one heavily marked job never overflows the 2,000-byte budget, and include landed marks in all archive orphan, sweep, and check paths.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Write the mark in `engine/store.c`. Done when: it is made once and read back.
2. Show it in `engine/helio.c`. Done when: the state of the job is unchanged.

- [x] Make `<id>.landed.<commit>` in `engine/store.c` for 7 to 64 hexadecimal digits (design, "Not goals"). Done when: a repeat changes nothing and other text exits 2. Cheaper substitute: a note on the job.
- [x] Add `landed <id> <commit>` to the commands in `engine/helio.c` for the taker, the sender and the owner. Done when: a stranger is refused and the job stays open or taken. Cheaper substitute: closing the job.
- [x] Show the commit in `line` of `engine/helio.c`, and examine the mark in `store_check` of `engine/store.c`. Done when: a damaged mark is reported. Cheaper substitute: `show` alone.
- [x] Move the mark with its message in `engine/archive.c`. Done when: an archived job still names its commit. Cheaper substitute: dropping it.
- [x] Commit: `jobs: a commit marks them landed`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §8 | 3eb564fd010360898f86137fe69d3fc7aeee91d1
> **Review:** `docs/reviews/d01-t01-s8.json`

## 9. Fixed marks around every shown message

> **Started:** 2026-11-25T17:30Z

`show` puts a bar before each line. The inbox, the log and the hook print a sender's subject with no closing mark. **Corrected 2026-11-25:** Plan review (`docs/reviews/01-heliograph/D01-T01-s9.md`) clarified: emit `| \n` for `show`'s blank separator line so every interior line between the fixed opening and closing marks strictly starts with `| `; derive exact overhead from the emitted literals (`MARK_BEGIN` 108 bytes, `MARK_END` 32 bytes, `HOOK_DAMAGE` 64 bytes, `TRAILER_RESERVE` 32 bytes, plus exact hook header length) so even the largest `hook` output with maximum-length lane, held trailer, and damage notice stays `<= 2,000` bytes; use one `emit_log_row` path for live and archived log rows that opens on the first formatted row, checks both mark writes, stops after any write error, and exits 3; accumulate `damaged += every(...)` across all three urgency passes in `fill_inbox`; put `MARK_END` inside `show`'s checked buffer before seen-state writes; and test literal mark subjects/bodies, archive-only `log --all`, damage-only hook, and byte-cutoff boundary in `FixedMarks`.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Print the marks in `engine/helio.c`. Done when: each listing begins and ends with one.
2. Try to forge them in `tests/test_helio.py`. Done when: no subject or body can.

- [x] Print one opening and one closing mark in `inbox`, `whole_log`, `show` and `hook` of `engine/helio.c` (design, "How does it reach the reader?"). Done when: each output has both, and an empty inbox prints nothing. Cheaper substitute: the opening mark alone.
- [x] Start each line of a message with a bar in `engine/helio.c`. Done when: a subject that spells the closing mark stays behind its bar. Cheaper substitute: refusing such subjects.
- [x] Count the marks in the 2,000 characters in `fill_inbox` of `engine/helio.c`. Done when: the largest hook output is 2,000 characters or fewer. Cheaper substitute: counting messages alone.
- [x] Commit: `output: fixed marks around messages`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-25 | §9 | 124fad2bfbaebd3f02eab670f55a37c5e0ab5334
> **Review:** `docs/reviews/d01-t01-s9.json`

## 10. JSON writer and one reply per call

> **Started:** 2026-11-27T13:40:00Z

A script must not parse lines meant for people. This section builds the writer and the one rule every command keeps: with `--json` a call gives exactly one JSON value. The commands' own shapes are `D01 T01 §21` (reading), `D01 T01 §22` (sending and changing) and `D01 T01 §23` (summary).

**Corrected 2026-11-27 (plan review, `docs/reviews/01-heliograph/D01-T01-s10.md`):** the section was "JSON output on every command" with the reading, changing and summary commands in it. The plan review found twelve gaps that make each of those its own feature (bounded inbox, visibility, read-back of each change, the summary snapshot and overlap count), so they moved to `§21`, `§22` and `§23` and this section keeps the writer, the one-reply rule, the flag, errors, `help` and `hook`.

**Contract:** with `--json` anywhere among a call's words (before or after the command, never as the value of an option that takes one, such as `--about --json`) the call prints exactly one JSON value and a newline on stdout and nothing on stderr, also when it is refused while its words are read or its `helio.conf` is bad. Exit codes stay 0 done, 1 nothing, 2 refused, 3 damaged (design, "Commands"). A call that did part of its work and then failed gives one value holding both: its result fields and `"error": <text>, "code": <exit code>` (and `"problems": [<text>...]` where it found several), never a result followed by a second value. A failed write of the reply exits 3 and does not acknowledge what it did not print (no seen mark for an unread message). Text is UTF-8; a byte sequence that is not UTF-8 becomes U+FFFD; the engine still uses no floating point or system call (`AGENTS.md`). `helio help --json` gives `{"help": <text>}`; `helio hook claude --json` gives `{"context": <text or null>}`, and without the flag the hook's installed output is unchanged.

**Corrected 2026-11-27 (build):** until `§21`, `§22` and `§23` give each command its fields, a command's reply holds what it would print as `"text"`, with `"warnings"`, `"error"` and `"code"` beside it; `help` uses `"help"` and the hook `"context"`. Two cases of the contract: `show` writes its reply before its seen mark (so nothing is marked seen unprinted), and a seen mark that then fails shows in the exit code alone; the hook's damage is `"damaged": true`, since the hook's exit code stays 0 and an `"error"` with `"code": 3` would contradict it.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Write `engine/json.c` and wire it into the build. Done when: the encoder's output parses in Python to the exact strings given.
2. One reply per call in `engine/helio.c`. Done when: every error and partial result path gives one value.

- [x] Write `engine/json.h` and `engine/json.c` (object, array, string, number, boolean, null into a `text`) and add `engine/json.c` to `CORE` in `CMakeLists.txt`. Done when: both hosts build it with `-Werror`.
- [x] Escape strings in `engine/json.c`: `"`, `\`, control characters as `\u00XX`, and any byte sequence that is not UTF-8 (truncated, overlong, a surrogate, past U+10FFFF) as U+FFFD. Done when: a racer entry point in `tests/racer.c` encodes given bytes and a test in `tests/test_helio.py` decodes stdout strictly as UTF-8 and finds the exact expected strings for ASCII, quotes, backslashes, newlines, valid two- to four-byte text, each invalid kind, and 10000 random byte strings (each compared with Python's own decoding with `errors="replace"`). Cheaper substitute: checking only that the output parses.
- [x] Recognize `--json` for the whole call in the word reader of `engine/helio.c`, before any refusal, without taking it from an option's value. Done when: `helio show --bad --json`, `helio --json show`, a missing option value and a bad `helio.conf` each give one error value, and `--about --json` keeps `--json` as the paths. Cheaper substitute: the flag only after the command.
- [x] Route every reply through one writer in `engine/helio.c`: `fail` and every partial-result path add `"error"` and `"code"` to the call's one value. Done when: a test runs each path that today prints and then fails (an inbox with a damaged job beside readable messages, a session announcement failing after a send, `show` failing to write its seen mark after printing) and the whole stdout is one JSON value, stderr is empty, and the exit code is the old one. Cheaper substitute: checking only the exit code.
- [x] Refuse to acknowledge what was not printed: a failed write of the JSON reply exits 3 and writes no seen mark. Done when: a test with stdout closed early (`SIGPIPE` ignored, as `eebea74` does) leaves the message unseen for the next inbox.
- [x] Give `help` and `hook` their JSON forms in `engine/helio.c`. Done when: `helio help --json` parses to the help text, `helio hook claude --json` gives `{"context": ...}` for messages, `null` for none and an error value for a damaged store, and the hook without `--json` prints what it printed before (byte-compared).
- [x] Commit: `output: one JSON reply per call`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, and the tests fail with the escaping, the whole-call flag or the one-writer rule removed.

> **Verified:** 2026-11-27 | §10 | 64889159168b9f027fcc3f951d38c7bca35afdb8
> **Review:** `docs/reviews/d01-t01-s10.json`

## 11. Take the next job as a queue

> **Started:** 2026-11-28T00:59:19Z

The Gemini driver's queue is `helio take --kind request --lane neon-a --json`. It takes the most urgent, then oldest, open job of that kind.

**Corrected 2026-11-28 (plan review, `docs/reviews/01-heliograph/D01-T01-s11.md`):** the items now name the two forms of `take`, who the worker is with `--lane`, eligibility by the direct take's rules, the order, which failures let the queue try the next job, the reply and the empty queue's `null`, and a race that proves the loser moves on in the same call.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Choose and take in `engine/helio.c`. Done when: a job someone else took first is passed over for the next.
2. Race it in `tests/test_helio.py`. Done when: each job has one taker.

- [x] Accept two forms of `take` in `parse` of `engine/helio.c`: `take <id>` as now, and `take --kind <request|handoff> [--lane <lane>]` with no id (design, "How does it reach the reader?"); and teach both readers that run before `parse` (`json_flag`, `command_word`) that `--kind` and `--lane` take a value. Done when: the driver's exact `helio take --kind request --lane neon-a --json` takes a known request; bare `take`, an id with selectors, `--kind` or `--lane` without a value, a kind that is not a job, and selectors on another command each exit 2 and leave every job unchanged; options before and after the verb work; and `--lane --json` keeps `--json` as the lane's value. Cheaper substitute: `--as` alone.
- [x] Make the worker `<project>/<lane>` from `--lane` and the project of `helio.conf`: refused (exit 2) without a configured project, with an invalid lane, or with a `--as` naming another lane; `--lane` is explicit and wins over an inherited `HELIO_AS`, as `--as` does. Done when: `show --json` names `os/neon-a` as the taker with a conflicting `HELIO_AS`, and each refusal leaves the jobs unchanged.
- [x] Choose among the open jobs of that kind the worker may take, by the same rules as a direct take (`is_for` with the whole actor: recipient, broadcast, session and repository), most urgent first (`now`, `next`, `whenever`), then oldest by send time (`message_time`, not the last step), and claim each through `store_take` with the whole actor. Done when: a mixed store with direct, broadcast, cross-project, foreign, session- and repository-scoped jobs gives only the eligible ones, in order, for each kind (both kinds, three urgencies, two send times in one urgency, an older released job before a newer open one); ineligible jobs keep their chains; and a queue of only ineligible jobs reveals no id or state.
- [x] Try the next job only after a lost race (the job is no longer open: taken, closed or archived by another meanwhile); damage stops with exit 3 and a refusal for any other reason stops with exit 2, both naming the job and claiming nothing more; exit 1 only when every eligible job was tried. Done when: two queue calls contending for the same first job (held at the `write` pause) end with the loser holding the second in that same call; a damaged eligible chain gives exit 3 with another eligible job left open; and a failure after this call's step was published gives that failure with the second job left open. Cheaper substitute: giving up at the first lost race.
- [x] Reply with the job this call took: `--json` `{"id", "state", "taker", "closed_by"}` from its committed step (as `D01 T01 §22`), text mode the id and a newline. Done when: the reply equals `show --json` for those fields, a peer stepping in at the `after-write` pause does not change it, the claiming session can release and take it again, and a sibling session cannot finish it.
- [x] Give an empty queue exit 1 and `null` with `--json` (stdout exactly `null` and a newline, stderr empty); a warning of the call (a failed session announcement) turns it into `{"id": null, "warnings": [...]}`, still one value. Teach the reply writer in `engine/helio.c` a top-level `null`. Done when: a drained queue gives exactly `null\n` and exit 1, and with the announcement failing it gives the object with the warning and exit 1.
- [x] Race 8 queue drivers (`take --kind request --lane ...`) from Windows and WSL over one store of 100 jobs in `tests/test_helio.py`. Done when: both systems took at least one, the returned ids are the 100 seeded exactly once, and each persisted take names the driver that returned it. Cheaper substitute: one system, or ids handed to each racer in advance.
- [x] Declare the need `heliograph-queue` in `app.json`: the OS Neon driver uses `helio take` in place of its own queue folder (design, "Limits"). Done when: it is on main in the form `AGENTS.md` gives. Cheaper substitute: editing the OS repository.
- [x] Commit: `jobs: take the next one`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-28 | §11 | 21669c7fdccd6e2479b7da7b557a5ca80961a684
> **Review:** `docs/reviews/d01-t01-s11.json`

## 12. Expiry of seen heads-ups and findings

> **Started:** 2026-11-27T19:27Z

**Corrected 2026-11-27:** re-planned with `todo-graph.py replan`; the build first began at 2026-11-27T18:10:04Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s12-chain1.md`.

Seen heads-ups, findings and answers stay in the working store for ever. They leave it 30 days after they were sent, once all who should see them have.

**Corrected 2026-11-27 (validation against `engine/archive.c`, `engine/place.c`, `engine/watch.c`, before the first build; built in `D01-T01-s12-chain1.md`):** the section named only the decision. The archiver has no path for a message that is not a job: `copy_and_unlink_post` returns at `!is_job`, and its crash recovery and `archive_is_clean_remnant` read `archive_has_terminal_job`, which calls an archived heads-up damage, so a move cut short would leave a store `helio check` calls damaged. The items below add the move, its recovery and its check. Two facts changed the rules: a session record keeps only its newest heartbeat (`place_session_repo_when`), so "a sign of life in those 30 days" is read as a heartbeat at or after the message was sent, which never lets a lane that came back late lose a message it has not seen; and seen marks are per session (`seen.<lane>` or `seen.<lane>+<hash>`), so a lane has seen a message when any of its marks exists, and a message for one session needs that session's mark. A lane's owner alert mark (`~alert`) is not the reader seeing it. A message for `project/all` that no lane has seen is unseen, never expired by an empty audience. Already true and kept: archived non-job messages are read by `show`, answered, found by a keyed repeat (`store_post` reads `archive_read_message`), listed by `log --all` (`archive_every`) and checked (`archive_check`), all from `D01 T01 §3`.

**Corrected 2026-11-27 (plan review, now `docs/reviews/01-heliograph/D01-T01-s12-chain1.md`):** the decision is made again on each attempt and is final only when the live post is removed; inputs that cannot be read are damage, not a decision; a repository message uses the heartbeat in that repository; the readers' marks, the exact 30-day boundary, the race and restart contents and the held count are each proven on one store. `D01 T01 §23` carries the count as `held_unseen` in its JSON.

**Corrected 2026-11-27 (re-plan after `docs/reviews/01-heliograph/D01-T01-s12-chain1.md`):** the items for `project/all` and the move said a lane with "a heartbeat at or after its sending" holds the message, with no point in time. Round 1 then asked that a lane returning while the archiver waits keep it, the completion that one returning just before the removal keep it, and Reconciliation 1 both that one returning just after the archiver's last read keep it (finding 1) and that nothing be put back after the removal (new finding): with no lock no build meets both. The design says only that seen heads-ups and findings expire ("Not goals"); the 30 days and who should see a message are this section's rule, and the items now take the audience at one observable moment: the archiver's last listing of `sessions/` before the removal. A lane whose heartbeat record is not in that listing is after the cutoff, and nothing is put back after the removal. The heartbeats are still read at or after the sending, not inside a 30-day window, because a session record keeps only its newest heartbeat.

**Corrected 2026-11-27 (Round 1 of the re-plan, finding 1):** "as the listing finds them" read as the listed generation of a record; a record is read when the listing reaches it, and a lane that announced itself after the listing found its key is counted by what is read, which holds the message (the safe side). The item now says so.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Decide expiry in `engine/archive.c`. Done when: it is a pure function of the message, its seen marks, the sessions and the clock.
2. Move, recover and check an expired message in `engine/archive.c` and `engine/store.c`. Done when: a cut at every pause leaves a store `helio check` passes and the next run finishes.
3. Count what is held in `engine/watch.c` and cover it all in `tests/test_helio.py`. Done when: an unseen message never expires.

- [x] Write `archive_expiry` in `engine/archive.c` (declared in `engine/archive.h`): from a heads-up, finding or answer, the names of its seen marks, the heartbeats of the lanes it is for and the clock it returns not yet (the clock is before the id's time plus 30 days, a future id included), held (someone who should see it has not) or ready (design, "Not goals"). It never reads the store. Done when: a racer entry point in `tests/racer.c` gives each answer one tick before, exactly at and one tick after 30 days and for a future id, for each of the three kinds, with no store open. Cheaper substitute: age alone.
- [x] Decide the readers in `archive_expiry`: a lane message is seen when any mark of that lane exists (`seen.<lane>` or `seen.<lane>+<hash>`); a message for one session only by that session's mark; an owner alert mark (`~alert`) never counts. Done when: one message with real persisted marks from `show` is held with only the owner's alert mark, held with only a sibling session's or the bare lane's mark when it is for one session, ready with the target session's mark, and a lane-wide message is ready with a named session's mark. Cheaper substitute: three unrelated fixtures.
- [x] Hold a `project/all` message in `archive_expiry` until every other lane of the project with a heartbeat at or after its sending, as the archiver's last listing of `sessions/` before it removes the post finds them, has seen it, and while no lane has; for a message that names a repository, the heartbeat in that repository (`place_lane_sessions_repo`, never the merged row of `place_each_session`). A lane in that listing counts by the record the listing reads for it, and a lane the listing does not find is after the cutoff: the message is moved and still opens by its id. Done when: one unseeing live lane holds it, a lane with no heartbeat since does not, an unseen one is held, a session that worked in repository A after sending and then moved to B still holds an A message it has not read, a lane active only in B does not, and a lane that announces itself inside the archiver's last listing (paused at `sessions-after-list`) or after it is not waited for: `archive` exits 0, the archive holds the post and marks byte for byte, no live post is left, the lane's inbox does not list it, and `show <id>` and `log --all` find it; a heartbeat published at `after-remove-post` leaves the next run's move final; a lane listed with a record from before the sending that announces itself while the listing reads is counted by the new record and holds it; and a read acknowledged before the last listing is counted in the same run. Cheaper substitute: the first reader ends it.
- [x] Gather the inputs in `engine/archive.c` and `engine/watch.c` before deciding: a seen mark that cannot be read or is damaged, or a sessions listing that fails part way (`P_FAILED` after some records), is damage and no decision. Done when: with one heartbeat record damaged, and separately with one seen mark of an old message damaged, the message stays live, `helio archive` names it and exits 3, the first inbox of the day saves no summary, and after repair the next run decides with the whole audience and the saved summary is correct. Cheaper substitute: deciding on what was read.
- [x] Move a ready message in `copy_and_unlink_post` of `engine/archive.c`: validate its seen marks, copy the post and every seen mark durably, remove the post, then sweep late seen marks, as a closed job is moved. The decision is made again on every attempt from the live and archived marks and the heartbeats, the last time just before the post is removed, and is final at the removal: nothing is put back after it. An archived copy beside a live post is an unfinished move, never proof, and stays while the message is held. Done when: at the boundary a read message is in `archive/<year-month>/` byte for byte and gone from `messages`; `show`, `answer` and a keyed repeat still find it under its id; a lane that announces itself after the post was copied and before the last listing keeps the post live and in its inbox, also when the archiver was cut at `before-unlink-post` and retried; both `helio archive` and the first inbox of the day move it. Cheaper substitute: deleting it.
- [x] Recognize a finished move of a non-job in `engine/archive.c` (`archive_has_closed`: a terminal job, or an archived non-job post with its live post gone, used by the recovery branch of `copy_and_unlink_post`, `sweep_item_tail` and `archive_is_clean_remnant`), keeping `archive_has_terminal_job` for jobs. A late seen mark is swept to the archive; a step or landed mark of a non-job is damage, named and kept. Done when: a kill at each pause of the move, `before-unlink-post` included, leaves `helio check` exit 0 and the next `helio archive` finishes it; a failed flush of an archive copy exits 3 naming the message with its live files unchanged, and the next run without the failure finishes the move; a reader writing a second seen mark and a keyed sender retrying while the post moves end with the post and every acknowledged mark in the archive byte for byte, no live copy, the original keyed id and one `log --all` row; a live seen mark with no post and no archived copy, and a `.link.0000` or a `.landed.<commit>` beside an archived heads-up, are named damage by `check` and `archive` and kept. Cheaper substitute: treating any orphan mark as clean.
- [x] Keep an unseen message and count it in `watch_summary` of `engine/watch.c` with `archive_expiry`: a `Held unseen` part lists the ids of messages at or over 30 days that are held, with their count. Done when: with held, ready and young messages together the day's summary lists exactly the held ids and their count (zero and two cases), the held one is still in the inbox of the lane that has not seen it, and the saved summary reads back unchanged after that lane then reads it. Cheaper substitute: deleting it.
- [x] Commit: `archive: seen messages expire`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-27 | §12 | 9cf12fe584ef2a4011c212f45bb7d958c68c4c95
> **Review:** `docs/reviews/d01-t01-s12.json`

## 13. Design and help that match the program

> **Started:** 2026-11-28T17:25Z

**Corrected 2026-11-28:** re-planned with `todo-graph.py replan`; the build first began at 2026-11-28T08:50:58Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s13-chain1.md`.

The design lists `send` where the program has `hand` and `find`, and still lists removing `tools/mail.py` as a step. Help, `README.md` and design are made to say the same.

**Corrected 2026-11-28 (plan review, `docs/reviews/01-heliograph/D01-T01-s13.md`):** the items now cover the help's own command list, valid signatures and runnable examples, where the store is, the README's status, limits and archive rules, the framed inbox example, what exit 3 after a stored change means, and checks that fail on each of those, not only on a command name.

**Corrected 2026-11-28 (re-plan; first chain kept as `docs/reviews/01-heliograph/D01-T01-s13-chain1.md`):** the walkthrough item did not say in which shell it holds, and reconciliations asked for it on Windows through Git Bash, which rewrites paths it hands to a Windows program (measured: an apostrophe dropped, a path with a space and an apostrophe not converted), while each repair found a new Git Bash case; the item now names WSL, the documented shell, and Windows proves the same commands natively. The comparison item now names the program's usage table, the parser's options and `post()` routing as its sources, so a synchronized edit of every document is still checked against the program.

**Corrected 2026-11-28 (plan review of the re-plan, `docs/reviews/01-heliograph/D01-T01-s13.md`):** the probe sits at the executable boundary, the lost-receipt recovery uses the call's own identity for both queue forms, the automatic archive is the first inbox of the day, the walkthrough checks each command's exit and taker on both hosts, options are compared with their value placeholders and `answer` shows `[options]`, and the store location is proven by a real install.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Correct the help in `engine/helio.c`, `docs/specs/2026-11-23-heliograph-design.md` and `README.md`. Done when: each command and signature they name runs.
2. Compare them in `tests/test_helio.py`. Done when: a command in one and not the other fails.

- [x] List every command the dispatcher of `engine/helio.c` accepts in its help, with the words it takes: the inbox (bare and `inbox`), `log`, `check`, `show <id>`, `take <id>`, `take --kind <request|handoff> [--lane <lane>]`, `release`, `done`, `refuse`, `hook claude`, `answer`, `working`, `ask`, `hand`, `tell`, `find`, `hello`, `landed`, `archive`, `init`, `summary` and `help`. Done when: `helio help` names each, and each signature it shows runs (exit 0 or 1) in a prepared store.
- [x] Correct `docs/specs/2026-11-23-heliograph-design.md`, with a dated note: the command list with valid signatures (`hook claude`, not `hook <agent> <event>`; `hand` and `find` beside `ask` and `tell`; `summary`), where the store is (the installer's default beside the checkout, its `--store`, and `HELIO_STORE` or `--store` on a call; `tools/install.py`), the `mail` folder import and the `tools/mail.py` removal step marked as dropped and done, and that exit 3 can follow a change already stored, so a caller inspects with `show <id>` before it retries (a keyed send repeats safely; a queue call is not retried blind). Done when: every command, file and path it names exists or is said to be generated (the daily snapshot) or external (the OS roadmap step), and an install into a differently named parent puts the store where it says.
- [x] Make `README.md` true of the program: the Status table (JSON and taking the next job shipped), the `silent: <minutes>` setting and its 120-minute default, the display limit in bytes (5 messages, 2,000 bytes), the archive (a closed job 30 days after it closed; a heads-up, finding or answer 30 days after it was sent once those it is for have seen it; `archive/<YYYY-MM>` by the month of the message's id; at most 200 a day by the first inbox of the UTC day, or `helio archive`; an archived message still opens with `show <id>`), the walkthrough's inbox output with its fixed marks and `| ` lines, the exit 3 guidance as in the design, a lost queue receipt found with `helio log --json --as <the identity the call used>` for both queue forms, and where the store is on each host (the WSL wrapper sets `HELIO_STORE`; the Windows launcher gives `HELIO_DEFAULT_STORE`). Done when: a queue claim whose receipt cannot be written, with a second eligible job present, is found by that log and the second job stays open; an install into a differently named parent writes and reads back a message through its wrapper in the documented store; in WSL, the walkthrough's documented shell ("Quick start"), the walkthrough run by bash as written, with every way it can start `helio` (a call, `env`, `command`) reaching a probe executable first on `PATH` that refuses a store outside the test's home before anything is written (an outside sentinel folder stays unchanged), equals a real run with the id and time normalized and each command's exit (the first take 0, the competing take 2) and the persisted taker; on Windows the same sequence runs against the Windows program directly with the returned id, with the same exits and taker.
- [x] Compare in `tests/test_helio.py`: the usage lines of the dispatcher's own table in `engine/helio.c` (which the help prints) against the command reference of `README.md` and the design's command list, every option `parse()` accepts against all three with its value placeholder where it takes one, and `[options]` on every command the dispatcher routes to `post()` (`answer` included, a targeted answer read back with its session). Done when: a command planted in one of them, and one removed from all three, each fail it; a wrong signature (`hook <agent> <event>`), a wrong unit (characters for bytes), a wrong archive month rule, a planned mark on a shipped row, the `mail` import promise and the `tools/mail.py` removal step each fail it on its own; and the queue example runs in a checkout with `helio.conf`: a claim exits 0, a drained queue exits 1 with `null`, a refused call exits 2. Cheaper substitute: reading them.
- [x] Commit: `docs: the design matches the program`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-28 | §13 | ef1470accc1b6859d834da713edbd5129da270b1
> **Review:** `docs/reviews/d01-t01-s13.json`

## 14. Unowned paths kept to their repository

> **Started:** 2026-11-25T18:06Z

A path that no lane owns goes to whoever works in that repository, and to the owner when nobody is there (design, "How does it find the reader?"). Today `reader` in `engine/helio.c` sends it to the whole project when any lane of the project was seen in the last half hour, and a test asks for that. **Corrected 2026-11-25:** Plan review (`docs/reviews/01-heliograph/D01-T01-s14.md`) clarified: pass the selected `repository` from `reader` through `post` into `store_post` (keeping empty for direct addresses, explicit `/all`, and `answer`); pass the dispatch `actor` (carrying `here.repository`) into `hook` and use designated initializers for all `actor` literals; enforce repository identity for taker authority in `objection`, `landed_objection`, replay (`store_apply_step`), and `watch.c` `is_silent` liveness while preserving independent sender and owner powers from any checkout; use one shared `repo_ok` validator (`word` and not `"all"`) across `helio.conf` and persistence; display `(in <repo>)` in `format_line` and `watch_summary`; update `helio.conf`, `README.md`, and the §4 legacy-session fixture; rollout boundary: update both WSL and Windows installed binaries together via `tools/install.py --phase 2` before emitting `repository:`-scoped posts to a shared store.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Store the repository as the reader in `engine/store.c`. Done when: a message without it is read as before.
2. Send and show it in `engine/helio.c`. Done when: the three cases of the design are tested.

- [x] Read `repository: <name>` from `helio.conf` in `place_open` of `engine/place.c`: the name is the identity, so Windows and WSL agree on one checkout. Done when: both spell it alike, two repositories of one project differ, a path is refused, and without the line an unowned path goes to the project as before. Cheaper substitute: the name of the folder.
- [x] Write and read `repository:` in `store_post` and `store_message` of `engine/store.c`, beside the reader of §6. Done when: old messages pass `helio check`. Cheaper substitute: one message for each lane.
- [x] Write the actor's repository into each step in `add_link` and read it in `store_job` of `engine/store.c`, as the session is. Done when: `helio check` accepts a take after its session has ended, a step without it still counts for a message without a repository, and one that names another repository is damage. Cheaper substitute: checking the live actor alone.
- [x] Give the repository from the sessions of §4 in `place_busy` of `engine/place.c`, in place of one yes or no for the project. Done when: a lane seen only in another repository of the project does not count. Cheaper substitute: the project.
- [x] Choose the reader in `reader` of `engine/helio.c`: the lane that owns the path, else this repository, else the owner. Done when: each of the three is chosen in a test. Cheaper substitute: the owner whenever no lane owns it.
- [x] Compare the actor's repository in `is_for` and `objection` of `engine/store.c`. Done when: two lanes of the repository both see the one job and one of them takes it, and a lane of another repository neither sees nor takes it. Cheaper substitute: hiding it in the inbox alone.
- [x] Replace `test_an_unowned_path_goes_to_whoever_works_there` in `tests/test_helio.py` with the three cases, its lane announced from inside the repository. Done when: it fails with the old `reader`. Cheaper substitute: keeping the project-wide expectation.
- [x] Commit: `routing: an unowned path stays in its repository`

**Test checkpoint:** `python3 ../ImpossibleSDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted. **Corrected 2026-11-26:** Impossible SDK's folder is now `SDK` (051e1c9), so the command is `python3 ../SDK/tools/app_build.py .`.

> **Verified:** 2026-11-26 | §14 | 5f18e62b045e2a163d4579daecd1c281cf94a615
> **Review:** `docs/reviews/d01-t01-s14.json`

## 15. Quick installer

> **Started:** 2026-11-24T00:49Z

**Corrected 2026-11-24:** re-planned with `todo-graph.py replan`; the build first began at 2026-11-23T23:17:30Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s15-chain1.md`. Clarified the journal schema contract: `tools/install.py` is first introduced in this section and writes `schema_version: 2` journals with explicit `pre_wrappers` for `install` and `--back` (while accepting `schema_version` 1 or 2 for `staging` and `--remove`), refusing unrecognized/incomplete `schema_version: 1` install/back journals with exit code 2 rather than attempting impossible migration of unshipped pre-release draft journals that never persisted overwritten wrapper stores.

One command takes a checkout to a working `helio` in WSL. It records what it installed, so that §17 can compare and go back.

**Corrected 2026-11-24:** Added the external-file safety contract (exclusive lock, durable in-progress journal, ownership check before replacing or deleting external files, journal removal rule, and failure/stop recovery) before plan review because `tools/install.py` writes and removes files outside the repository. Updated after plan review (`docs/reviews/01-heliograph/D01-T01-s15-chain1.md`): added legacy-install adoption and reserved-name collision refusal, destination-bound wrapper ownership with a serialized wrapper lock, zero-gap `os.replace` with defer-on-busy instead of rename-away-first (which created an availability gap), full-set crash recovery across install/back/remove, previous-generation provenance and hash verification on `--back`, explicit `Heliograph-signals` default store and override precedence with spaced-path shell tests, nonrecursive fixture-checkout test boundary with missing-SDK clone coverage, dirty-tree tracking in `installed.json`, live-binary verification and exit codes in `--status` plus idempotent `--remove`, and routed the obsolete `mail` folder design note to `D01 T01 §13`. Updated after chain-2 plan review (`docs/reviews/01-heliograph/D01-T01-s15.md`): added refusal of cross-destination wrapper takeover, exact wrapper content and `previous` backup hash verification in `--status`, build-time source-drift refusal, clean-home login-shell `PATH` test, nonrecursive real-checkout pinned-SDK install test, non-skipping WSL Windows-interop proof, partial legacy-pair refusal, retirement of outgoing third wrappers on successive `--wrapper` changes, and structured `OSError` / pending-recovery CLI diagnostics.

**Phase:** 0
**Needs:** none
**Surface:** no

**Build order:**

1. Write `tools/install.py`. Done when: a clean home has a working `helio` after one command.
2. Cover it in `tests/test_install.py`. Done when: a home in a temporary folder is installed, replaced, put back and removed, with crash, lock, ownership and store-override checks.

- [x] Find Impossible SDK beside the checkout in `tools/install.py`, or clone it there (`HELIO_SDK_URL` override for tests), then build and test with its `tools/app_build.py`. Done when: an isolated fixture-checkout test proves both a missing-SDK clone and a real build/install, and a failed test installs nothing and leaves an existing installation intact without recursing through SDK test discovery. Cheaper substitute: `--no-test`.
- [x] Guard external writes in `tools/install.py` with ordered exclusive locks (`<to>/.install.lock` then `<wrapper_dir>/.helio-install.lock`), an atomically written durable journal (`<to>/install.journal.json`, fsynced with its parent directories) removed only after `installed.json` commits (or `--remove` completes), and full-set recovery on failure, stop, or retry. Done when: concurrent runs to the same or different destinations serialize safely, and interrupting install, `--back`, or `--remove` at any publication boundary recovers both binaries, rollback pair, wrapper target, manifest and store to a consistent hash-verified state. Cheaper substitute: writing without locks or a journal.
- [x] Verify ownership of every reserved path (`helio`, `helio.exe`, `helio.old`, `helio.exe.old`, `installed.json`, `install.journal.json`) before mutating `<to>` in `tools/install.py`. Done when: an existing legacy manual installation with no `installed.json` is adopted with `previous.commit = "legacy"`, and any unrelated file or symlink at any reserved name is refused with exit code 2 before changing anything. Cheaper substitute: overwriting existing files blindly.
- [x] Publish `helio` and `helio.exe` to the program folder in `tools/install.py` (`--to`, `bin` beside the checkout when absent) via temp-file, fsync, atomic `os.replace` and directory fsync, deferring with rollback and exit code 3 if the host refuses `os.replace` on an in-use executable. Done when: a call made during replacement gets the old or the new program, never none, verified with a real held Windows `helio.exe` and a second caller. Cheaper substitute: copying over or renaming away first.
- [x] Keep the previous pair as `helio.old` and `helio.exe.old`, and write `installed.json` with `current` and `previous` provenance (`commit`, `dirty`, `installed_at`, `helio_sha256`, `helio_exe_sha256`, `store`, `wrapper`) in `tools/install.py`. Done when: both live and previous hashes and dirty working-tree state are recorded and read back, and `--status` never reports a dirty build as clean `HEAD`. Cheaper substitute: a printed line or a single commit without dirty/previous metadata.
- [x] Make the default store (`Heliograph-signals` beside the checkout, or `--store`) when absent and install a destination-bound wrapper in `~/.local/bin/helio` (carrying `# Managed by Heliograph installer` and `# target=<to>`) executing the native WSL binary with `--store` > `HELIO_STORE` > default store precedence in `tools/install.py`. Done when: an existing store keeps every byte, an unowned file or symlink at the wrapper path is refused and named, and a fresh shell test with spaces in paths forwards arguments and exit status to each selected store. Cheaper substitute: replacing any wrapper or ignoring overrides.
- [x] Add `--status`, `--back` and `--remove` to `tools/install.py`. Done when: `--status` hashes both live binaries and reports exit 0 (healthy), 1 (absent), or 3 (partial/mismatched, naming each file); `--back` verifies both `previous` backups against recorded hashes before swapping and updating `installed.json` (refusing first-install or corrupt backups with live files untouched); and `--remove` is idempotent, deletes only installer-owned files, removes the wrapper only if `# target=` matches `<to>`, and leaves the store and unrelated files untouched. Cheaper substitute: deleting by hand or trusting `installed.json` without hashing live files.
- [x] Put the one install command plus `--status`, `--back`, `--remove` and `--to` usage in the Quick start of `README.md`. Done when: it is the command `tests/test_install.py` runs. Cheaper substitute: the steps as they are.
- [x] Harden edge cases from chain-2 plan review in `tools/install.py` and `tests/test_install.py`: refuse cross-destination wrapper takeover; verify exact wrapper content/store and `previous` backup hashes in `--status`; refuse publication on build-time source drift; refuse partial legacy binary pairs naming the missing partner; retire outgoing third wrappers on successive `--wrapper` changes; report structured exit-3 diagnostics for `OSError` and failed recovery; and add clean-home login-shell `PATH`, nonrecursive real-checkout pinned-SDK install, and non-skipping WSL Windows-interop tests. Done when: every new regression passes and fails when its production guard is reverted. Cheaper substitute: skipping real-SDK or partial-pair checks.
- [x] Commit: `install: one command`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-24 | §15 | 5b154710504fe1b194428f4d0a9cb65c466571a7
> **Review:** `docs/reviews/d01-t01-s15.json`

## 16. Installer for Windows sessions

> **Started:** 2026-11-24T03:00Z

**Corrected 2026-11-24:** re-planned with `todo-graph.py replan` (Chain 2); the build first began at 2026-11-24T01:48Z; its prior review chain is kept as `docs/reviews/01-heliograph/D01-T01-s16-chain1.md`. Chain 2 fixes the final two defects (using `HELIO_DEFAULT_STORE` in `engine/helio.c` so the offline-WSL diagnostic applies only to the installed default store with zero batch argv parsing, and pre-recording retired digests in the journal before recovery renames) and drops unshipped pre-stamp draft `list[str]` compatibility so `retired` is always a `dict[str, str]` mapping filename to verified SHA-256 digest and `helio_cmd_text` is persisted for rollback.

A Windows session has no `helio` on its `PATH`, so its hook finds nothing. The installer gives it one that uses the store in WSL. It is worked on in WSL: the Windows half runs through Windows' own Python, as `tools/prove.py` of Impossible SDK does.

**Corrected 2026-11-24:** Added the external-file and Windows-registry safety contract before plan review because `tools/install.py --windows` mutates `%LOCALAPPDATA%\Heliograph` and `HKCU\Environment\Path`. Updated after Chain 1 plan review (`docs/reviews/01-heliograph/D01-T01-s16-chain1.md`) and Chain 2 plan review (`docs/reviews/01-heliograph/D01-T01-s16.md`): place `helio.cmd` and companion Git Bash shim `helio` in `<win_to>` (on `PATH`) and `helio.exe` in `<win_to>\bin\helio.exe` (not on `PATH`) so bare `helio` never bypasses `helio.cmd` via `PATHEXT` and `.claude/settings.json` hooks work in Git Bash; persist `path_added` and surgical `Path` ownership preferring the exact recorded literal entry over user-added `%...%` spellings; detect and report when an earlier `helio` on `PATH` shadows `<win_to>\helio.cmd` in both install and status; verify ownership of every reserved path (`helio.cmd`, `helio`, `installed.win.json`, `install.win.journal.json`, `bin\helio.exe`, `bin\helio.exe.old`, tracked `.retired` copies); guard with ordered external destination and registry locks (`%LOCALAPPDATA%\Heliograph-locks\.dest-<hash>.lock`, `.reg-<hash>.lock`) and durable `install.win.journal.json` using distinct retirement suffixes for publication (`.retired`) vs recovery (`.rec.retired`); initialize new Windows `--store` paths during install before publishing; bind WSL `--windows` handoff to the tested `app_build.py` snapshot by SHA-256; support `--windows --status`, `--windows --back` (exercised through CLI), and `--windows --remove`; implement `--store` > `HELIO_STORE` > `HELIO_DEFAULT_STORE` precedence in `engine/helio.c` with unreachable-WSL diagnostic only when the installed default store is selected; add Windows-native `TestWindowsInstaller` (executed by `prove.py`), WSL handoff tests (including no-override install, `--back` CLI, and real `.claude/settings.json` hook execution in Git Bash), and document Windows install/status/back/remove in `README.md`.

**Phase:** 0
**Needs:** none
**Surface:** no

**Build order:**

1. Write the Windows half of `tools/install.py` (WSL handoff + Windows-native install/status/back/remove). Done when: bare `helio check` works in a fresh Windows terminal.
2. Cover it in `tests/test_install.py` (`TestWindowsInstaller` on Windows + WSL handoff in `TestQuickInstaller`) with isolated temp folders and an isolated registry key (`--reg-key`). Done when: it runs on Windows through `tools/prove.py`.

- [x] Build and snapshot `helio.exe` in WSL via `ensure_sdk_and_build` and hand its path, SHA-256, provenance and `\\wsl.localhost\<distro>` store path to Windows Python (`tools/install.py --windows`), installing `helio.exe` to `%LOCALAPPDATA%\Heliograph\bin\helio.exe` with `bin\helio.exe.old` rollback backup, lock + durable journal + ownership checks, renaming a busy live `helio.exe` to a tracked `.retired` file swept on the next install/remove (or deferring with exit 3 if locked). Done when: a held running `helio.exe` is replaced cleanly, the next install removes the retired copy, a failed build leaves the live install untouched, and interrupted install/back/remove recovers cleanly. Cheaper substitute: running from WSL's disk or skipping hash/ownership checks.
- [x] Write `%LOCALAPPDATA%\Heliograph\helio.cmd` (keeping `bin\helio.exe` off `PATH`) with `--store` > `HELIO_STORE` > default `\\wsl.localhost\<distro>` store precedence, argument/stdin/exit-status forwarding, and exit 3 naming WSL/distro when the selected default WSL store cannot be reached (without blocking a reachable `--store` or `HELIO_STORE` override). Done when: bare `helio` from `cmd.exe` and `powershell.exe` outside the install folder reads a message sent in WSL, respects overrides and spaces, and reports exit 3 for an unreachable default store without creating an alternate store. Cheaper substitute: placing `helio.exe` beside `helio.cmd` on `PATH` or an empty inbox.
- [x] Add `<win_to>` to the user's `Path` once in `tools/install.py` (under a shared registry lock), preserving every other entry and its registry kind (`REG_SZ`/`REG_EXPAND_SZ`, leaving `%...%` unexpanded), persisting `path_added`, and broadcasting `WM_SETTINGCHANGE`. Done when: a second install changes nothing and skips broadcast, a pre-existing equivalent entry sets `path_added=false`, and an entry with `%` stays unexpanded. Cheaper substitute: `setx`, which cuts a long `PATH`.
- [x] Support `--windows --status`, `--windows --back`, and `--windows --remove` in `tools/install.py`, undoing only the installer-owned `Path` entry on `--remove` (preserving intervening edits) and removing `<win_to>` only when empty of unrelated files. Done when: `--status` verifies live/backup hashes, `helio.cmd` bytes, `Path` and store; `--back` restores the previous binary/store and refuses corrupt/missing backups; and `--remove` restores `Path` surgically and removes owned files while preserving unrelated files. Cheaper substitute: leaving `Path` or deleting blindly.
- [x] Document the Windows install, `--status`, `--back`, and `--remove` commands in `README.md` Quick start and cover them in `TestWindowsInstaller` (executed by `prove.py`) plus WSL handoff tests in `tests/test_install.py`. Done when: `prove.py` executes all Windows tests natively with zero skips on the new class and `app_build.py` passes in WSL. Cheaper substitute: skipping Windows tests or omitting docs.
- [x] Commit: `install: Windows sessions`

**Test checkpoint:** `python3 ../SDK/tools/prove.py .` exits 0 after the commit and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-24 | §16 | 7a376e422268ee520a6afa025688585d6350bd5d
> **Review:** `docs/reviews/d01-t01-s16.json`

## 17. Installed program replaced after a tested phase

> **Started:** 2026-11-24T13:44Z

**Corrected 2026-11-24:** re-planned with `todo-graph.py replan` (Chain 2); the build first began at 2026-11-24T04:31Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s17-chain1.md`. Clarified the shipped `schema_version: 2` phase-journal contract and incorporated all Chain 2 plan-review findings (`docs/reviews/01-heliograph/D01-T01-s17.md`): `tools/phase_install.py` is first introduced in this section, so `phase.journal.json` accepts only `schema_version: 2` with `managed_by: "heliograph-phase-installer"` and all required bound fields (`tx_id`, `proved_wsl_sha`, `proved_win_sha`, `win_store`, paths, booleans), refusing any unshipped pre-stamp draft (`schema_version: 1`) or missing-`win_store` / foreign / incomplete record with exit code 2 (leaving journal, marker, and both installations untouched). Every Windows publication and rollback requires an active `.phase-active.json` lock-token marker matching `tx_id` (enforced atomically inside Windows' destination lock via `--phase-tx` with `require_active=True`); terminal states (`notifying` on success and `rolled_back` on rollback) are persisted durably before releasing `.phase-active.json`; repeated retries against a missing-marker refusal consistently refuse with exit 3 and preserve `phase.journal.json` without retiring it; failed-phase rollback (`A -> B -> failed C`) restores BOTH `current=B` AND `previous=A` (binaries + manifest `previous`) on both WSL and Windows so a subsequent ordinary `--back` still restores `A`; recovery checks healthy Windows status (`0` existing, `1` absent) before treating Windows as restored; remote `origin/main` verification uses a single atomic `git ls-remote origin refs/heads/main` call; `process-plan/SKILL.md` (all three copies) and `docs/unattended-prompt.md` check for closed phases missing their `Installed commit:` record before advancing or declaring `plan-done` (with restart tests covering both pre-install and post-install/pre-receipt crashes); `tests/test_install.py` adds a nonrecursive fixture run through the real pinned SDK `app_build.py` and `prove.py` verifying installed digests against the captured pair; and backward store compatibility compiles and exercises genuine historical pre-Phase-0 binaries for BOTH WSL (`helio`) and Windows (`helio.exe`), verifying original message IDs, completed job state, and keyed-send deduplication through the restored Windows entry point.

When a phase is closed and everything is tested, the program that the sessions use becomes the tested one, without anybody asking. It is never replaced by anything else.

**Corrected 2026-11-24:** Added the external-file safety and rollback contract before plan review, and updated after Chain 1 plan review (`docs/reviews/01-heliograph/D01-T01-s17-chain1.md`): declare `§16` dependency and `wsl-windows-interop` Need (with probe in `todo/plan.json`) and refuse unavailable interop before any mutation; define `--win-to` (default `%LOCALAPPDATA%\Heliograph`, accepting Windows paths including spaces, combined with WSL `--to` in `--phase` mode and refused with incompatible modes); require a recognized non-empty phase with every section verified in `todo-graph.py query plan` AND a committed `## Closeout` without an open `PARKED` state in `docs/phase-runs/*-phase-<n>.md`; bind one commit across `HEAD`, authoritative `git ls-remote origin refs/heads/main` tip, build, proof, snapshots, and both installed manifests, rechecking clean tree and `origin/main` before publication; capture `build/linux/linux/helio` and `build/linux/helio.exe` into a read-only isolated snapshot directory after `app_build.py` (verifying `test_windows_and_linux_take_each_job_once` ran and passed without skipping), verify `prove.py` passes AND run Windows unittest verification against the captured snapshot digests while also verifying `build/linux/` binary digests and `st_mtime_ns` did not change across `prove.py`; guard cross-host replacement with `<to>/.phase.lock` and a durable `<to>/phase.journal.json` recording pre-transaction state for both hosts, which hosts actually changed (skipping already-current healthy hosts to preserve distinct `previous` generations on retry), and `phase_state` (`acquiring`, `planned`, `wsl_done`, `both_done`, `notifying`, `rolling_back`, `rolled_back`) so crashes between hosts or during rollback resume cleanly; verify both live installations against the proved digests plus fresh-shell `helio check` on the real store (without `HELIO_STORE`) and an isolated cross-OS `ask`/`take`/`done`/`show`/`check` roundtrip, rolling back only changed hosts (`--back` plus pre-phase `previous` generation restoration, or `--remove` on first install) and exiting 3 on any fault; send one idempotent `helio tell impossible/all` with stable sender `--as impossible/apps`, `--key install-phase-<n>-<commit>`, and noninteractive stdin body only after verification succeeds (retrying only notification when resuming from `notifying`); update `AGENTS.md`, `docs/unattended-prompt.md`, and all three `process-phase/SKILL.md` and `process-plan/SKILL.md` copies with the post-closeout-push phase-install step, pending-install restart check, and separate run-file commit; and test all refusal, crash/rollback, retry, backward-compatibility (distinct historical WSL and Windows binaries reading a populated store and preserving keyed sends), and nonrecursive real-SDK fixture-checkout end-to-end paths in `tests/test_install.py`.

**Phase:** 0
**Needs:** wsl-windows-interop
**Surface:** no

**Build order:**

1. Write the conditions, proved-snapshot proof binding, durable cross-host phase transaction, fresh-shell verification with rollback, `--win-to` CLI contract, and idempotent notification in `tools/install.py --phase <n>`. Done when: each unmet condition refuses and says which, and a planted verification or mid-transaction fault restores changed hosts and exits 3.
2. Add the phase-end step to `AGENTS.md`, `docs/unattended-prompt.md`, and the `process-phase` skills, and cover all conditions, cross-host recovery, retry idempotence, backward store compatibility, and nonrecursive fixture-checkout end-to-end proof in `tests/test_install.py`. Done when: attended and unattended runs both reach it and `app_build.py` passes.

- [x] Refuse in `tools/install.py --phase` unless `scripts/todo-graph.py query plan` shows every section of the phase verified. Done when: one open section refuses. Cheaper substitute: the run's word.
- [x] Refuse unless the tree is clean, `HEAD` is on `origin/main`, `app_build.py` passes in WSL with the race against Windows run and not skipped, and `prove.py` passes, in `tools/install.py --phase`. Done when: each is planted and refuses with the installed program untouched. Cheaper substitute: a passing build.
- [x] Install the programs that were proved, by their SHA-256 taken before the proof, in `tools/install.py --phase`. Done when: a program rebuilt after the proof is refused. Cheaper substitute: building again.
- [x] Try both installed programs after the replacement in `tools/install.py --phase`: `helio check` on the real store, then send, take and finish between Windows and WSL in a store of its own. Done when: a planted fault puts the program before it back and exits 3. Cheaper substitute: `helio help`.
- [x] Run the program before it on a store the new one wrote, in `tests/test_install.py`. Done when: `helio check` passes, so that going back loses nothing. Cheaper substitute: trusting the format.
- [x] Add the step to the end of a phase in `AGENTS.md` and `docs/unattended-prompt.md`: run it after the closeout, record the commit in the run file, and heal a refusal as any red gate. Done when: both name the one command. Cheaper substitute: a note in `README.md`.
- [x] Tell the other lanes with `helio tell impossible/all` from `tools/install.py --phase`, keyed by the commit. Done when: a repeat sends nothing new. Cheaper substitute: silence.
- [x] Commit: `install: after a tested phase`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the new tests fail when their production change is reverted.

> **Verified:** 2026-11-24 | §17 | bad7ff6ca4483ebfa1f78a397b98fef5a9729cd8
> **Review:** `docs/reviews/d01-t01-s17.json`

## 18. Session tie and listing tests held to their result

> **Started:** 2026-11-27T08:20:00Z

Filed 2026-11-26 from the last reconciliation of `D01 T01 §14` (`docs/reviews/01-heliograph/D01-T01-s14.md`, gaps 25 and 40, both P3). §14 breaks an exact tie between two named agents (same agent order, same agent time) on the repository name, but its regression forces only equal agent orders, so removing that last tie-break leaves the test passing whenever the two naming times differ. The one-row listing assertion parses the racer's output without checking its exit code, so a listing that prints the expected row and then fails would pass.

**Phase:** 2
**Needs:** none
**Surface:** no

**Build order:**

1. Force an exact tie in `tests/test_helio.py` and assert its winner. Done when: removing the repository-name tie-break in `merge_record` of `engine/place.c` makes it fail.
2. Check the listing's exit code. Done when: a listing that fails after printing is refused by the test.

- [x] Write one record per repository for one named session in `tests/test_helio.py` (`RepositoryRouting`), with equal `time:`, `order:`, `agent-order:` and `agent-time:` and a different agent each, then read the session with `--read-session`. Place each tied record in turn in the key an older build wrote under the session's name (`<lane>+<hex>`, which `place_session` reads before it lists the repository keys) and the rest in repository keys, so the reader merges the winner first in one case and after the others in another on every filesystem, over two-name and three-name sets. Done when: the agent and repository of the repository name that sorts last are read in every case. Cheaper substitute: equal agent orders alone, or one name pair in whatever order the folder lists it.
  **Corrected 2026-11-27:** said to observe the merge order with `os.listdir`; a name-sorted listing (NTFS on `windows-latest`) only ever lists the winner last, and a separate scan is no evidence of the reader's own order (round 1 findings 1 and 2, `docs/reviews/01-heliograph/D01-T01-s18.md`).
  **Corrected 2026-11-27:** said equal `order:`, `agent-order:` and `agent-time:` only and "the same after a refresh" for both fields. The repository tie-break in `merge_record` (`engine/place.c`) is reached only when `time:` ties too, and a refresh writes `order:` one past the highest (`publish_session_key`), so its repository is the latest by design; only the agent (kept by agent order and agent time) must hold. One name pair alone can pass without the tie-break when the folder lists the winning key first.
- [x] After the tie, refresh the session without naming an agent (`helio inbox --session`) in each repository in turn. Done when: after **each** refresh the command succeeds, the read session names the refreshed repository and the winning agent, and the refreshed key's stored `order:` rose (so a refresh that wrote nothing cannot pass, also in the repository that already won). Cheaper substitute: one read after all refreshes.
  **Corrected 2026-11-27:** split from the first item and made per refresh with a stored-order check (plan review finding 3, `docs/reviews/01-heliograph/D01-T01-s18.md`); the two mutations split per field (finding 2); listing order observed rather than assumed (finding 1); checkpoint names the real mutations (finding 4).
- [x] Prove each tie-break separately: build once with the repository-name comparison removed from the `latest` choice in `merge_record` of `engine/place.c`, and once with it removed from the agent choice only, and run the case on each. Done when: the first fails on its repository assertion, the second on its agent assertion, and the case passes on the section's commit, all three results in the commit body.
- [x] Check the exit code of `--list-sessions` before its rows are parsed in `test_a_merged_session_never_lends_another_keys_time_to_a_repository` of `tests/test_helio.py`. Done when: the test asserts exit 0 and fails when the racer is made to return 3 after printing.
- [x] Commit: `tests: an exact agent tie and the session listing are held to their result`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 on the section's commit; the new case fails with the repository comparison removed from the `latest` choice and, separately, with it removed from the agent choice in `merge_record`; and the listing case fails when `--list-sessions` in `tests/racer.c` returns 3 after printing its rows.
**Corrected 2026-11-27:** said the new tests fail "when their production change is reverted", but §18 changes tests only (plan review finding 4).

> **Verified:** 2026-11-27 | §18 | a0dcccdd758e5d89c269f5c4cd0a88ccba6ca8bb
> **Review:** `docs/reviews/d01-t01-s18.json`

## 19. Archive paths opened without following a swapped folder

> **Started:** 2026-11-27T09:25:00Z

Filed 2026-11-27 from the Astra review round 2 of `b9388b0` (P2, pre-existing, recorded with the `a9d9505` fix for the archive folder created meanwhile). `check_arch_dirs` in `engine/archive.c` checks `archive/` and `archive/<month>/` once, and some entry points skip it (`archive_read_landed_one` reads by path directly, `archive_check` starts by listing `archive/`), then every reader, writer and lister of archive files (`archive_read_message`, `archive_read_job_ex`, `archive_write_seen`, the copy in `copy_and_unlink_post`, `archive_promote_landed` for `helio landed`, `archive_every` and `archive_check` among them) builds the path again with `arch_path` or `arch_dir` and opens it. The scope is that mechanism, not a list of callers: no filesystem operation under `archive/` (creating the month folder with `p_folder`, opening, listing, renaming or removing) acts on a rebuilt full path; each is done relative to a held `archive/` or `archive/<month>/` folder. A program with write access to the store that swaps either folder for a symlink between the check and the open sends the read or the write outside the store, because `lstat` and `O_NOFOLLOW` in `p_read` of `src/plat_linux.c` guard only the last component, and `GetFileAttributesW` in `src/plat_windows.c` checks only the folder it names.

**Phase:** 2
**Needs:** wsl-windows-interop
**Surface:** no

**Scope:** containment. A program with write access to the store can already change or remove any file in it, so the guarantee is that no read, write, listing or folder creation under `archive/` follows a symlink, junction or other reparse point out of the store folder, and that nothing is reported as written when it was not. On Windows a held folder cannot be moved, so each operation stays in the store. On Linux a folder moved elsewhere while one operation holds it keeps that operation's write wherever the mover put it: the mover already holds those files and chose the place, and the next operation opens the path afresh. **Corrected 2026-11-27 (round 1, finding 4):** said no operation "reaches outside the store folder", which a held Linux descriptor cannot promise against a folder renamed out of the store while held. Keeping a job reachable at `archive/<month>/` against such a writer moving folders is not promised (it could delete the job just as well). **Decision 2026-11-27:** taken as the industry-standard boundary for a store shared by trusted local programs (plan review findings 1 and 2, `docs/reviews/01-heliograph/D01-T01-s19.md`); reversing it means a journal for every archive move and seen mark, a new section of its own, cost high. The held folder lives in Heliograph's platform layer beside its other store primitives: every Windows call it needs is already tier 0 in Impossible SDK's `abi/tiers.json`, so nothing is asked of the SDK (moving it there later: medium).

**Build order:**

1. Open archive files relative to a held folder on Linux. Done when: a folder swapped for a symlink after the check is never followed: the read uses the original held folder or is refused.
2. Open archive files relative to a held folder handle on Windows. Done when: a folder swapped for a reparse point after the check is never followed: the read uses the original held folder or is refused.
3. Prove both with a paused swap. Done when: the regression fails on the path-based opens and passes on the held ones.

- [x] Add a held folder to `engine/plat.h`: `p_dir`, opened by `p_dir_open(root, rel, &dir)` for `archive` or `archive/<month>` under the store folder, closed by `p_dir_close`, with `p_dir_read`, `p_dir_write`, `p_dir_remove`, `p_dir_sync`, `p_dir_list` and `p_dir_folder` (a folder made inside it) acting on a name inside it. Linux: each folder of `rel` opened from the one before with `openat(..., O_DIRECTORY | O_NOFOLLOW)` starting at the store folder, then every operation through `openat` (with `O_NOFOLLOW`), `renameat`, `linkat`, `unlinkat`, `mkdirat` and `fstatat` on the held descriptor, the path calls becoming the same code at `AT_FDCWD`. Windows: each folder of `rel` opened with `FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT`, `FILE_LIST_DIRECTORY` access and no `FILE_SHARE_DELETE`, so it cannot be renamed or removed while held, and refused when it is a reparse point; each file inside it is opened with `FILE_FLAG_OPEN_REPARSE_POINT` and without `FILE_SHARE_DELETE`, refused when it is a reparse point, and read, flushed or checked through that handle (Heliograph's own calls in `src/plat_windows.c`, not the SDK's path-based `im_read`). Done when: `src/plat_linux.c` and `src/plat_windows.c` both build it, a symlink (Linux) or junction or file symlink (Windows) as either folder or as the final file returns `P_FAILED`, and a missing one `P_MISSING`.
  **Corrected 2026-11-27 (build):** named `openat2` with `RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS` and also `p_dir_create_excl`, `p_dir_claim_remove` and `p_dir_mtime`. The per-folder `O_NOFOLLOW` walk refuses a link in any folder of `rel` as `openat2` would, on every kernel and with no fallback to keep; the archive creates, renames away and reads the times of live and summary files only, so those three calls had no caller and were not built.
  **Corrected 2026-11-27:** said "opens `archive/<month>/` as a held folder (`O_DIRECTORY | O_NOFOLLOW` per component on Linux, `FILE_FLAG_OPEN_REPARSE_POINT` with a reparse-point refusal on Windows) and reads, writes and lists names inside it". The operations are named; `openat2` refuses a symlink anywhere below the store in one call; the Windows hold denies `FILE_SHARE_DELETE` (without which a held handle does not stop a rename) and covers the final file, which `im_read` opens by path following a reparse point (plan review finding 3). Over `\\wsl.localhost` a Linux symlink is a reparse point Windows cannot traverse (probed 2026-11-27: attributes `0x400`, reads `ENOENT`), so the Windows hold matters on a local NTFS store.
- [x] Replace `arch_path` and `arch_dir` in `engine/archive.c` with names inside a held folder, so every archive read, write, copy, promotion, seen mark and listing (`helio show`, `seen`, `archive`, `landed`, `log --all`, `check`), including the listings of `archive/` itself in `archive_every` and `archive_check`, goes through it. Done when: `grep -nw 'arch_path\|arch_dir' engine/archive.c` prints nothing, `archive/` is listed only through `p_dir_list`, a missing month folder is made with `p_dir_folder` in the held `archive/` folder, and the build passes.
- [x] Add the pauses where the engine holds and uses a folder, named in `tests/racer.c`: `arch-held` after `p_dir_open` of the month folder and before its first read, `arch-root-held` after `p_dir_open` of `archive/` and before it is listed, `before-arch-copy`, `before-landed-promote` and `before-arch-seen` before those writes, and `before-make-month` between making `archive/` and the month folder in `ensure_archive_month`. Done when: each is reached by the command that uses it, shown by its `paused.<stage>` file, in the tests below.
- [x] Test the read (`tests/test_helio.py`, `ArchiveSwapLinux`): archive a job, pause `show` of it at `arch-held`, swap `archive/` (and, separately, `archive/<month>/`) for a symlink to an outside folder holding a valid post of the same id with another subject, resume, with Linux inotify (`OutsideWatch`) on the outside folders. Done when: no open, listing or read of anything outside is seen, `show` exits 0 or 3 and never prints the planted subject, and a fresh `show` after the swap is undone prints the original. Cheaper substitute: a swap of `archive/<month>/` only, or exit 3 without the watch.
  **Corrected 2026-11-27 (build):** required exit 0. A folder is held for one operation (each `arch_*` call in `engine/archive.c`), so after a swap the next operation of the same command is refused and `show` exits 3; containment (**Scope**) promises refusal, not completion. The watch proves what exit 0 was meant to: the planted post is never opened, which exit 3 alone could not show (plan review finding 6).
- [x] Test the root listings: pause `log --all` and `check` at `arch-root-held`, swap `archive/` for a symlink to an outside folder holding a distinguishable month with a valid job, resume; and the same commands with no swap as a control; on Windows a junction in place of `archive/` with a month only the outside folder has. Done when: no listing outside is seen by the watch, neither prints the planted job or month, both control runs succeed (`log --all` listing the real job), and `check`'s root listing reverted to a path listing fails on Windows.
  **Corrected 2026-11-27 (build):** said each listing reverted alone fails its test. On Linux a path listing of `archive` already opens its one folder below the store with `O_NOFOLLOW` and refuses the link, so no Linux test can tell the two apart; on Windows `check` names the months it lists and fails on the outside month, but `log --all` only counts the months it then refuses, so its path listing learns outside names without printing any and no test observes it. That one stays proved by the code (`arch_list` in `archive_every`) and the review.
- [x] Test the writes: pause `helio archive` at `before-arch-copy`, `helio landed` at `before-landed-promote`, `seen` of an archived message at `before-arch-seen`, swap the month folder for a symlink to an outside folder, resume. Done when: no file or folder outside the store is read, written, listed or created, each command either exits 0 with its file read back in a fresh command from the held folder (the folder renamed away) or exits 3 with the live source kept, and a retry after the symlink is removed succeeds (for a refused landed promotion, the next `helio archive`, which carries a live landed mark of an archived job across; `landed` itself refuses an archived job).
- [x] Test the month creation: archive the first job of a month with no folder yet, pause at `before-make-month`, swap `archive/` for a symlink to an outside folder, resume. Done when: the month folder never appears outside the store, and the job is in the store, live or in the held folder.
- [x] Prove each test catches its bug: build with the held opens replaced by the old path opens (the same pauses kept) and run the tests. Done when: each fails on its behavioral assertion after reaching its pause and resuming, and passes on the section's commit, both results in the commit body.
  **Corrected 2026-11-27:** said each test "fails on the parent commit", which has none of the pauses and would only time out (plan review finding 6); the read test now requires the original message (exit 0) instead of "or exits 3", which could not show the planted post was never read; root listings and `seen` are covered (findings 2 and 4); the `p_dir_same` item added earlier today is struck, out of scope under **Scope** (finding 1).
- [x] Prove the Windows hold on a local NTFS store (the store in the Windows temporary folder): a junction already in place of `archive/` or `archive/<month>/`, and a file symlink in place of the post, are refused; a rename of the held folder attempted while a command is paused gets a sharing violation, the command resumes and exits 0, and the rename succeeds after it ends. Done when: these tests pass on Windows through `prove.py` run on the committed candidate and on `windows-latest` in the `Build` run of that same pushed commit.
  **Corrected 2026-11-27:** said "through `prove.py` with a junction in place of `archive/`"; `prove.py` runs Windows against the WSL disk, where a junction cannot be made, and builds only committed work, so the tests use an NTFS temporary store and run after the commit (findings 5 and 7).
- [x] Commit: `archive: a folder swapped after its check is never followed`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 on the section's commit; each swap test fails with the held opens replaced by path opens; `python3 ../SDK/tools/prove.py .` prints `proved on Windows` for that commit and its `Build` run is green on both hosts.

> **Verified:** 2026-11-27 | §19 | 4116baf0aaeb58a5fbfcdb669150c3922f7e362a
> **Review:** `docs/reviews/d01-t01-s19.json`

## 20. Windows launches from WSL that survive an interop timeout

> **Started:** 2026-11-27T11:50:00Z

Filed 2026-11-27 from the `D01 T01 §18` and `§19` gate runs: 3 of 6 `python3 ../SDK/tools/app_build.py .` runs that day failed only because a Windows program started from WSL never ran, its stderr `<3>WSL (<pid> - ) ERROR: UtilAcceptVsock:281: accept4 failed 110` (WSL's interop relay timing out, `ETIMEDOUT`, under host load with several agent runs). The launches are `_run` and `_run_win_cli` in `tools/phase_install.py`, `run_windows_from_wsl` in `tools/install.py`, and the `python.exe` calls in `tests/test_install.py`. The same failure hits `tools/install.py --phase` on the operator's machine, where it rolls a phase back for a reason that is not the build. The fix owns one launcher that recognizes exactly that failure and starts the program again, and only for a call that is safe to repeat.

**Phase:** 2
**Needs:** wsl-windows-interop
**Surface:** no

**Decision 2026-11-27 (plan review finding 4):** the launcher is Heliograph's (`tools/win_launch.py`), because which calls may be repeated is decided by the idempotence of Heliograph's own installer steps, and no Impossible SDK tool has failed on the relay (every `prove.py` run on 2026-11-27 passed). `relay_timed_out` is the part a second program could use; it moves to Impossible SDK when one needs it (cost: low, one module and its tests). Coverage is the WSL-to-Windows boundary: a Windows program started by Python running in WSL. A child started by a Windows Python (`cmd.exe` inside a `-c` helper) never crosses the relay and is out of scope.

**Build order:**

1. One launcher for Windows programs from WSL. Done when: every launch in `tools/` goes through it.
2. Repeat only the interop failure. Done when: a launch whose stderr is the relay timeout and nothing else is started again, at most 3 times, and any other failure is returned at once.
3. The tests use it too. Done when: no Windows program started from WSL in `tests/test_install.py` bypasses it, and one-shot fixture steps stay single-start.

- [x] Add `tools/win_launch.py`: `relay_timed_out(result)` true only when the exit code is 1, stdout is empty and stderr, decoded when bytes, is exactly one line matching `^<3>WSL \(\d+ - \S*\) ERROR: UtilAcceptVsock:\d+: accept4 failed 110\s*$`; and `run_windows(argv, *, repeatable, check=False, forward=False, run=subprocess.run, sleep=time.sleep, **run_args)`, which always captures both streams, starts the program again after 0.5 s, 1 s and 2 s only while `repeatable` and the result matches, then applies `check` (raising `CalledProcessError` with the last output) and, with `forward`, writes the last stdout and stderr to its own streams once. Done when: it is loaded by file path (`importlib.util.spec_from_file_location` from `Path(__file__)`) by `tools/install.py` and `tools/phase_install.py`, works from an unrelated working directory, and keeps bytes or text as `run_args` ask. Cheaper substitute: repeating every failed launch.
- [x] Test the predicate and the timing in `tests/test_install.py` with an injected `run` and `sleep`. Done when: two relay results then success give 3 starts and sleeps `[0.5, 1]`; four relay results give 4 starts, sleeps `[0.5, 1, 2]` and the last exit code and both streams; one start each for a relay line with nonempty stdout, with exit code 2, with text before or after the line, for any other stderr, and with `repeatable=False`; no sleep after success, refusal or exhaustion; `check=True` raises only after the repeats with the last output; matching works for bytes and text.
- [x] Route the Windows launches of `tools/phase_install.py` through `run_windows` with `repeatable` given: true for `_probe_win_state`, every `_win_phase_marker_call` action (`begin`, `end`, `recover`, `snapshot_prev`, `restore_prev`, each idempotent for one transaction id in `tools/win_install.py`, the same stdin passed on each start), and `helio check` and `helio show` through `_run_clean_win_helio`; false for the smoke `helio ask`, `_run_win_cli` installs, `--back`, `--remove` and the Windows unittest run against the snapshot (a whole suite sets up and changes state). Done when: no `subprocess.run` in `tools/phase_install.py` starts `python.exe` outside `run_windows`.
- [x] Route `run_windows_from_wsl` in `tools/install.py` the same way: `--status` repeatable with `forward=True` so the operator sees its report once, on the stream it was written to, and its exit code; `--back`, `--remove` and the install single-start, also forwarded. Done when: an operator's `install.py --windows --status` prints the same as before.
- [x] Test the policy through the real call paths in `tests/test_install.py`: inject the relay result at the `run` seam for `_probe_win_state`, each marker action, `_run_clean_win_helio` (`check`, `show`, the smoke `ask`), `_run_win_cli` (install, back, remove) and `run_windows_from_wsl` (`--status`, install). Done when: each repeatable call starts the number of times its injected results require and each other call starts once and returns the relay failure, a retried `restore_prev` gets the identical stdin each time, and `--status` prints its final report exactly once; reversing any one call's `repeatable` fails a test.
- [x] Route the direct Windows launches from WSL of `tests/test_install.py` through `run_windows` (not those of `TestWindowsInstaller`, which runs on Windows, where a child never crosses the relay): probes and reads repeatable; fixture steps with a stable identity (the Windows temporary folder named from the test's id, made with `exist_ok`) repeatable; every other state-changing step (crash injection, planted files, installs) `repeatable=False`. The `Popen` launches that hold a Windows file or a held program alive (`test_held_windows_exe_concurrent_caller_during_publication`) keep their own lifetime and readiness checks and are listed in a comment as single-start. Done when: a scan of the file's `subprocess.run` and `check_output` calls finds no Windows program started from WSL outside `run_windows`, and each call names `repeatable`.
- [x] Ship the module with the installer: every fixture that copies `tools/install.py` into a standalone checkout copies `tools/win_launch.py` too. Done when: the standalone installer tests pass and a fixture without the module fails with a message that names it.
  **Corrected 2026-11-27 (build):** the repeat policy lives in the launching functions, not at their call sites: `_run_clean_win_helio` repeats `check` and `show` only, `_run_win_cli` `--status` only, and the snapshot unittest run is `_run_snapshot_proof`, started once, so each policy is one place a test can reach. The two Windows temporary folders the tests made with `mkdtemp` now take a name made in WSL and `exist_ok`, so they are repeatable.
  **Corrected 2026-11-27 (plan review, `docs/reviews/01-heliograph/D01-T01-s20.md`):** findings 1 to 9 folded in: forwarding for `--status` (1), `check` applied after the repeats and bytes or text kept (2), one-shot test fixtures single-start unless given a stable identity (3), the SDK decision and the snapshot proof classified (4), coverage defined at the WSL-to-Windows boundary with `Popen` named (5), policy tested through the real call paths (6), the exact predicate tested (7), loading by file path and shipping with fixtures (8), delays recorded (9).
- [x] Commit: `install: a Windows launch the WSL relay timed out is started again`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0; the predicate, timing and policy tests fail with the repeat removed and with any one call's `repeatable` reversed.

> **Verified:** 2026-11-27 | §20 | 12e35c188b362c11a192602b8895bb447eacad13
> **Review:** `docs/reviews/d01-t01-s20.json`

## 21. JSON for the inbox, log, show and check

> **Started:** 2026-11-27T20:38:48Z

**Corrected 2026-11-27 (validation against `engine/store.h`):** `due` is stored as microseconds (`message.due`), not as time text; the item writes it as a UTC time.

Filed 2026-11-27 from the `D01 T01 §10` plan review (findings 2, 3, 4 for `check`, 8 for the job fields, 11). A script reading the inbox must see what a person sees, no more and no less, and learn what it did not get.

**Corrected 2026-11-27 (plan review, `docs/reviews/01-heliograph/D01-T01-s21.md`):** the items now say who the reader is in `log` and which mark `seen` reads (archived and owner alert included), how a damaged job reads (no guessed state), each cause of `silent`, the budget unit (the text inbox's rows, so `held` matches), that the replay keeps taker, taker's session and closer apart, `landed` as an array, `due` to the microsecond, one `problems` array for `check`, and the move of the `§10` tests off `text`.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. The replay and a message object in `engine/store.c` and `engine/helio.c`. Done when: every stored field and the job fields read back as stored.
2. The four reading commands. Done when: each returns exactly the rows a person would see and acknowledges the same way.

- [x] Keep who took a job, under which session, and who closed it in the replay of `engine/store.c` (`job.taker`, `job.taker_session`, `job.closer` beside `job.by`), for live and archived chains: the taker is the lane of the take that is in force (cleared by a release), the closer the lane of the done or refuse step. Done when: a test reads them for open, taken, taken then released, done, refused without a take, taken then released then refused by another lane, and a take without a session closed by a named session, live and archived. Cheaper substitute: copying `job.by` into both.
- [x] Write a message as `{"id", "time", "from", "to", "for_session", "repository", "kind", "about", "urgency", "re", "due", "subject", "body", "archived"}` in `engine/helio.c`: `due` the stored microseconds as a UTC time to the microsecond (`2027-01-15T08:00:00.000001Z`) or `null`, empty text fields as `""`. For a request or handoff add `"state"`, `"taker"`, `"closed_by"`, `"session"` (the taker's session) as text or `null`, and `"landed"` as an array of every normalized commit (`[]` for none), never the inbox's shortened list. Done when: a test reads each field equal to the stored post and steps for every job of the item above, with three landed commits in the inbox, `show` and `log --all`, and a `--due` with a fractional second read back to the microsecond. Cheaper substitute: the inbox line as a string.
- [x] Mark a job whose steps or landed marks cannot be read as `"damaged": true` with `state`, `taker`, `closed_by`, `session` and `landed` all `null`, never a guessed `open`, and give the call's one reply exit 3 with `error` and `code`. Done when: an inbox, `log` and `show` with one damaged job beside a readable message return the readable one whole, the damaged one with only those nulls, and exit 3.
- [x] Give each row the reader's state: `"seen"` is this reader's own mark (its session's mark when it names one, the lane's when not; for an archived message the archived mark), `null` for a call with no reader (`log --all` outside a checkout and without `--as`); `show` gives the state before its own acknowledgment. Pass the whole reader (lane and session) to `whole_log` in `engine/helio.c`, apart from its visibility scope. An owner's alert mark is not `seen`: an owner-alert row carries `"silent_target": <the session>`. Done when: two sessions of one lane where one opened a heads-up get `true` and `false` in `log`; an anonymous `log --all` gets `null`; a second `show` and `log --all` after archiving read `true`; an owner opening a silent-target alert first leaves the target's `seen` `false` and the owner's row gone from the owner's next inbox.
- [x] Give the inbox row its warnings with their cause: `"overdue"` for a job past its due time, `"silent"` for a job whose taker stopped (`watch_classify_job`) or a row shown to an owner because its target session went silent (a heads-up, or an open job from its sending or its last release), with `"silent_target"` naming that session. Done when: a test asserts each flag for each cause and recipient (sender, owner, target), a live-session control with both `false`, and the flags after a release.
- [x] Print the inbox as `{"messages": [...], "held": <count>, "more": <bool>}`: the rows are exactly the text inbox's (the same 5-row and 2,000-byte rule over the text lines, urgent first), so `held` equals the text trailer's count and `more` is `held > 0`; each body is cut at 2,000 bytes on a UTF-8 boundary with `"body_cut": true` and read whole with `show`; metadata is never cut. `--all` gives every row with whole bodies; an empty inbox gives `{"messages": [], "held": 0, "more": false}` and exit 1. Done when: mixed-urgency messages come back in the text order with exact ids, `held` and `more` match the text trailer, a 16 KiB multibyte body is cut on a boundary and whole through `show` and `--all`, and the empty inbox reads exactly as above.
- [x] Print `log` as `{"messages": [...]}` and `show` as one message object, through the same visibility and seen-mark paths as the text forms. Done when: with two projects in one store and two sessions in one lane, the exact ids returned match the text forms, a message outside the reader's view is refused the same as a missing one, an id live and archived at once appears once, and `show` marks it seen for the next inbox.
- [x] Print `check` as `{"ok": <bool>, "problems": [<text>...]}` with one `problems` array holding every live and archive problem (the reply writer adds no second one): exit 0 with `{"ok": true, "problems": []}` exactly for a clean store, exit 3 with `ok` `false`, every problem, `error` and `code` for a damaged one. Done when: a clean store reads exactly so; one live and one archive damage give both problems, `error`, `code` 3 and empty stderr, and decoding with a duplicate-key check finds none.
- [x] Move the tests that read `v["text"]` for the inbox, `show` and `log` in `tests/test_helio.py` (from `D01 T01 §10`) to the structured fields, keeping their checks of partial results, warnings, exit codes and acknowledgment. Done when: no test reads `text` for those commands and each still fails with its own production change reverted.
- [x] Commit: `output: JSON for reading`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the tests fail with any field, the budget or the visibility path removed.

> **Verified:** 2026-11-28 | §21 | c73623edc8461688e1714e42b62dc22f75a388c4
> **Review:** `docs/reviews/d01-t01-s21.json`

## 22. JSON for sending, job changes, archive and working

> **Started:** 2026-11-27T22:45:48Z

Filed 2026-11-27 from the `D01 T01 §10` plan review (findings 4 for `archive`, 5 for `working`, 8). Every change a script makes is answered with what the store now holds, not an echo of its words.

**Corrected 2026-11-27 (plan review, `docs/reviews/01-heliograph/D01-T01-s22.md`):** the items now keep a foreign id's refusal equal to a missing one's, read each change back from the step this call wrote, prove the landed array fresh and the send id by opening its post, give `working` and `archive` a partial-result value and one `problems` array, define `hello`, `init` and `paths`, move the `§10` send test off `text`, and the section depends on `D01 T01 §21`, whose message fields it compares with.

**Corrected 2026-11-27 (build):** a full store at notification is a refusal (`the store is full`, exit 2) in text mode, not damage; the `working` item said exit 3 and now says the text mode's exit, so JSON and text agree (design, "Commands": 2 refused, 3 damaged).

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. The send and job-change replies. Done when: each value is read back from the store after the change.
2. `archive` and `working`. Done when: their partial and overlap results are one value.

- [x] Reply `{"id": <id>}` for `ask`, `hand`, `tell`, `find` and `answer` in `engine/helio.c`, the id of the stored message, and move the `D01 T01 §10` test that reads `v["text"]` after a send (`tests/test_helio.py`, the failed session announcement) to `id`, keeping its exit, warning, single-value and empty-stderr checks. Done when: for each verb the post opened by the returned id has the expected kind, sender, destination and body, and an answer's post has `re` equal to the asked id; an identical keyed retry returns the first id live and after archiving and stores nothing new; a conflicting keyed retry exits 2 with no `id` and leaves the first post as it was.
- [x] Reply `{"id", "state", "taker", "closed_by"}` for `take`, `release`, `done` and `refuse`, read from the job's step chain after this call's own step (the step it wrote: a peer's later step is not described). Done when: each command's reply has the expected transition (take: `taken` with the taker; release: `open` with `taker` `null`; done: `done`; refuse with and without a take, and by a lane other than the taker: `refused` with `closed_by`), those four fields equal a following `show --json`, and a peer stepping in at the `after-write` pause does not change the reply.
- [x] Refuse a job change as `{"error", "code"}` alone for an id the caller cannot see, exactly as for a missing one (no job fields), and for a visible job whose change is refused add `"state"` (its state as it stands) beside the reason, with the step chain unchanged; a non-job gives the refusal without job fields, and a chain that cannot be read gives exit 3 with no guessed state. Done when: a foreign and a missing id give equal replies, a visible refused change names its exact state and leaves the chain's files unchanged, and the non-job and damaged cases read as above.
- [x] Reply `{"id", "commit", "landed"}` for `landed`: the normalized commit and every commit now on the job, read after the write from the marks as they are then (live and archived), with the new commit exactly once. Done when: an uppercase commit comes back lowercase; a third commit returns all three, equal to `show --json`; a `landed` refused on an archived job exits 2 and leaves the archive unchanged; and a mark published while an archiver moves the job is in the reply and in the archived `show`.
- [x] Reply `{"lane", "agent", "repository", "session"}` for `hello`, read back from the record the call wrote for that lane, repository and session (`session` `""` when none is named), and `{"store": <absolute folder>}` for `init`. Done when: one named session announcing itself from two repositories gets each repository's record; a refused `hello` leaves the record as it was; a fresh call opens the returned store; a repeated `init` exits 0 with the same store; and an `init` where `messages` cannot be made exits 3 with no `store`.
- [x] Reply `{"lane", "paths", "overlaps": [{"lane", "path"}...]}` for `working`: `paths` the stored declaration as an array of normalized paths (forward slashes), `overlaps` one entry per other lane and matching stored path (the more specific path for a directory match), current declarations of this project only. A notification or peer read that fails after the declaration is stored gives the same value with `error` and `code`, stderr empty. Done when: several paths with Windows separators read back normalized; two peers and a directory match give the exact entries; a replaced declaration gives `[]`; expired, own and other-project declarations are absent; a repeat keeps the existing notice without a second; the peer's inbox and the caller's stored declaration are each checked; a full store at notification gives one value with the stored declaration, the overlap and the exit text mode gives (2, a refusal); and a refusal before the write leaves the earlier declaration.
- [x] Reply `{"archived": <count>, "problems": [<text>...]}` for `archive` with one `problems` array (the reply writer adds no second one): `archived` the posts this call moved, the exit from the archive result (0 when it or a peer moved one, 1 when none was eligible, 3 with any problem and `error` and `code`). Done when: two archivers racing on one job both exit 0 with counts summing to one; an uncontended empty run gives `{"archived": 0, "problems": []}` and exit 1; a batch with one healthy and two damaged jobs gives both ids as two entries, the healthy post moved on disk and counted, exit 3, empty stderr and no duplicate key; and a missing store gives exit 3 with `problems` naming it.
- [x] Commit: `output: JSON for changes`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the tests fail with any reply replaced by an echo of the call's words.

> **Verified:** 2026-11-28 | §22 | 87c8e0547a06caf6e9c364bd6ac79bc0e031eb90
> **Review:** `docs/reviews/d01-t01-s22.json`

## 23. Summary command read from the day's snapshot

> **Started:** 2026-11-28T03:06:28Z

Filed 2026-11-27 from the `D01 T01 §10` plan review (findings 5 for the overlap count, 6). The design lists `helio summary` and a daily overlap count (design, "How does it watch?"); `summary/<day>.md` is written by the first inbox of the day and has no overlap count.

**Corrected 2026-11-28 (plan review, `docs/reviews/01-heliograph/D01-T01-s23.md`):** the items now make the first call of the day write the snapshot, as the design says (not only the inbox), define what an overlap counts and when, make the file self-describing so a cut-short or earlier-format file is told apart, make `summary` the operator's command (the snapshot holds every project), print it between the fixed marks, return the file that won a race, and say what deferral, failure and a large file give.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. The snapshot and its overlap count in `engine/watch.c`. Done when: the first call of the day writes a complete, self-describing file with a known overlap counted.
2. The command. Done when: it prints the day's saved snapshot, never a recount.

- [x] Write the day's snapshot from the first call of the UTC day that opens the store (design, "How does it watch?"), whatever the command, before that call's own change, in `engine/helio.c` and `engine/watch.c`: one clock instant names the file and is used for its header and every classification. Done when: a `take` that is the day's first call leaves a snapshot that shows the job open; the test that relied on changes before the first snapshot (`tests/test_helio.py`, the summary test of `Watching`) and `README.md` say the first call; a first call that crosses UTC midnight writes one day's file whose header and rows agree, and the next day gets its own.
- [x] Add an "Overlaps" part to `watch_summary` in `engine/watch.c`: the number of pairs of lanes of one project whose `working` declarations live at the snapshot instant (the four-hour lifetime) share a path, a path matching itself or a folder holding it by whole components; evaluated once, posting no notice. A missing `working` folder is zero; a declaration that cannot be read defers the snapshot (no file) like a liveness failure. Done when: zero, one pair, three lanes on one path (three pairs), a lane declaring a folder and its child, `ui/` against `uix/` (no overlap), the same path in two projects (none), and a declaration on each side of its expiry each give their exact count; no peer gets a notice; an unreadable declaration after a valid match saves no file and a repaired retry saves the full count.
- [x] Make the snapshot self-describing in `engine/watch.c`: a `Format: 2` line after the header, every part present with its count (zero included), a `Damaged: <n>` line always, and a final `End of summary.` line; the reader in `engine/helio.c` refuses a format 2 file without its end line or with a part missing as cut short (exit 3), and reads a file without a `Format` line as a legacy snapshot of the earlier writer with `"overlaps": null`, its bytes kept. Done when: a file cut at each line boundary (the whole `Damaged` line included) gives exit 3 in both modes, and a file written in the earlier seven-part format reads in both modes with its bytes unchanged.
- [x] Add `summary` to the commands in `engine/helio.c` as the operator's command: it runs only with no lane (no `--as`, no `HELIO_AS`, no lane from `helio.conf`) and is refused with exit 2 for any lane, giving no row and no count, because the snapshot holds every project (design, "How does it find the reader?": a session sees only its own project; "How does it reach the reader?": the owner reads the daily summary). It reads an existing snapshot before the live store is opened, and opens the store only to write a missing one. Done when: with two private projects in one store, an explicit lane and a lane from a checkout are refused in both modes with nothing of either project in the output, the operator outside a checkout reads the whole snapshot, and an intact snapshot is read with the live `messages` listing failing.
- [x] Print the saved snapshot as text between the fixed marks, each line behind `| ` as `show` prints a message (design, "How does it reach the reader?"), and with `--json` `{"day", "at", "format", "overdue", "silent", "open", "taken", "done", "refused", "held_unseen", "overlaps", "damaged"}`: `day` the UTC day, `at` the snapshot instant, each count an integer from its part's heading (not the listed rows), `overlaps` `null` for a legacy file. A snapshot that reports damage is a readable report (exit 0, `damaged` its count); exit 3 only when the file cannot be read or is cut short. Done when: a snapshot with distinct counts in every part (one over the 100 listed rows) reads back exactly in JSON; an empty store's snapshot gives zeros; after a job closes later in the day both modes still give the morning's counts and the file is unchanged; an instruction-shaped subject appears only behind `| ` between the marks.
- [x] Return the snapshot that was saved when two calls race to write it: a caller whose write finds the file already made reads and returns that file. Done when: two `summary` calls, and a `summary` against an inbox and against a hook, held apart at a pause between their scans and their writes with a job changed between, each return the bytes or values of the file on disk.
- [x] Report a day whose snapshot was deferred as exit 1 `{"day", "deferred": true}` (text: the reason on stderr), keeping no file, so a later call that day writes it; a read, write or flush failure is exit 3 with the error and the file actually left on disk is handled by the next call. Done when: a deferral by an unreadable seen mark and one by a liveness failure each give that value and no file, and a repaired retry the same day writes and reads it; a failed write and a failed flush each give exit 3, and the next call reads or rewrites the file correctly.
- [x] Read a snapshot of up to the store's largest (every held id of a full store, `MOST_NAMES` names) in `engine/helio.c` and `engine/watch.c` with one bound shared by writer and reader. Done when: a writer-made snapshot over 1 MiB of held ids reads back in both modes.
- [x] List `summary` and its JSON in the help of `engine/helio.c` and the command reference in `README.md`, saying it is the operator's. Done when: both name it.
- [x] Commit: `summary: the day's snapshot as a command`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and the tests fail when `summary` recounts the store instead of reading the file.

> **Verified:** 2026-11-28 | §23 | 324ac41f32d715dc096d341f8eea0598ac63a822
> **Review:** `docs/reviews/d01-t01-s23.json`

## 24. Folder holds that outlast a busy Windows host

> **Started:** 2026-11-30T00:35:07Z

Filed 2026-11-27 from the CI status read after `D01 T01 §12`: `Archive.test_archive_folder_created_meanwhile_is_never_damage` in `tests/test_helio.py` failed on `windows-latest` in runs 45968137029 (`ba04e6e`), 45980481541 (`e4d12ba`) and 46056710133 (`ed48458`), about one run in ten, each with `racer: damage in round N, last refused hold error 32`. `passing_win` in `src/plat_windows.c` retries a sharing, lock or access-denied refusal 50 times 4 ms apart, so a folder held a little over 200 ms by another process (the test's renamer, or an indexer or antivirus on a real host) reads as damage. The bound belongs in time, not in a count of tries. Seen again 2026-11-28 in `Archive.test_windows_and_linux_archive_race_1000_rounds` (WSL `app_build.py` of `D01 T01 §23`'s round fixes, load average 13): the Windows archiver got `an archive copy cannot be written` for three jobs while the other archiver's first-call snapshot listed the archive months; it passed 3 of 3 alone.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Corrected 2026-11-30:** after the plan review (`docs/reviews/01-heliograph/D01-T01-s24.md`): the budget is measured with `QueryPerformanceCounter`, since `GetTickCount64` is outside the SDK's Tier 0 imports; the budget is proven by a probe that reports tries and elapsed time, not by two exit codes; the hold is a Windows racer adapter and the hold tests are Windows only; each take uses a fresh job and reads its state back; the diagnostics are forced once and checked; the WSL race test is run and its archive-copy failure is told apart (a folder hold refused, or a publication refused inside the SDK's `im_write`, whose own count-bound retry is filed as `§26`); the proof is of the implementation commit and is recorded in a later commit. The earlier checklist asked for `GetTickCount64`, a 500 ms and a 3 s take exit code, a message with tries only, and twenty runs quoted in the implementation commit's body.

**Build order:**

1. Bound the retry by time in `src/plat_windows.c`. Done when: the retry probe gives a refusal time of 2 s to 2.5 s for each admitted error and one try for any other.
2. Hold a folder from the Windows racer and prove the hold path. Done when: a hold of 500 ms is waited out and one of 3 s fails after the budget, by the probe and by `helio take`.
3. Prove it on Windows and WSL. Done when: the implementation commit is proved, the flaky test passes 20 runs in a row on Windows, and the WSL race test is run 5 times with every failure attributed by its per-call count of folder holds given up, recorded in a later commit.

- [x] Replace the attempt count in `passing_win` of `src/plat_windows.c` with a budget of 2000 ms from the first refusal, measured by `QueryPerformanceCounter` and `QueryPerformanceFrequency` (Tier 0), sleeping 4 ms between tries and giving up when the budget has passed on waking, for `ERROR_SHARING_VIOLATION`, `ERROR_LOCK_VIOLATION` and `ERROR_ACCESS_DENIED` only. Done when: every caller of `passing_win` passes its own start, zeroed before its loop, and no caller retries past the budget. Cheaper substitute: raising the count.
- [x] Add the test hook `plat_retry_probe` in `src/plat_windows.c` (under `HELIO_TEST_HOOKS`) that runs `passing_win` against an operation always refused with a given error and reports its tries and milliseconds, reached through `racer --retry-probe <error>` in `tests/racer_windows.c`. Done when: `tests/test_helio.py` on Windows gets, for errors 32, 33 and 5, more than one try and 2000 to 2500 ms, and for error 2 one try and under 50 ms. Cheaper substitute: asserting only exit codes.
- [x] Keep the last hold's diagnostics in the test hooks `plat_last_hold_error`, `plat_last_hold_tries` and `plat_last_hold_ms`, cleared at the start of each `p_dir_open` and set by a hold that met a refusal: on Windows by `hold_folder` in `src/plat_windows.c` (its refused tries and the milliseconds from the first refusal, whether it then succeeded or failed), on Linux by `p_dir_open` in `src/plat_linux.c` (the errno, 1 try, 0 ms, since Linux never retries). Done when: `racer --hold-probe <root> <rel>...` prints the result and the three values of each call, in one process, so a value left from an earlier call shows. Cheaper substitute: values left from an earlier call.
  **Corrected 2026-11-30 (Round 1):** a refused Linux root open is a refused hold too, and the probe takes several folders in one process; the hooks also keep, across calls, how many holds were refused and given up and what the last given up met (`plat_holds_refused`, `plat_holds_given_up`, `plat_given_up_*`).
- [x] Add `racer --hold <folder> <ms> <marker>` in `tests/racer_windows.c` that opens the folder with `DELETE` access (as a rename in progress does, so an open that does not share delete is refused), writes `<marker>` once the hold is in place, and closes it after the given milliseconds; `tests/racer_linux.c` answers it with exit 104. Done when: the Windows racer holds a folder for the time asked and the Linux racer builds unchanged. Cheaper substitute: only rerunning the flaky test.
- [x] Prove the hold path with the probe in `tests/test_helio.py`, Windows only. Done when: a 500 ms hold of a store's `archive/` gives `P_OK` with error 32 and more than one try; a 3 s hold gives `P_FAILED` with error 32, more than one try and 2000 to 2500 ms, returned while the holder still runs; and on Linux a symlink in place of `archive/` gives `P_FAILED` with `ENOTDIR`, 1 try and 0 ms.
  **Corrected 2026-11-30:** said `ELOOP`; `openat` with `O_DIRECTORY | O_NOFOLLOW` refuses a symlink as `ENOTDIR` on Linux (the comment at `p_dir_open` in `src/plat_linux.c` names both).
- [x] Prove `helio take` under a hold in `tests/test_helio.py`, Windows only, with a fresh open job for each case, run through `racer --hold-count` so the call reports the holds it met. Done when: the short-hold take met a refused hold and gave none up, the long-hold take gave one up, and under a 500 ms hold of `archive/` the take exits 0 and `helio show --json` reads the job taken by its taker; under a 3 s hold the take exits 3 with the store's `an archived job cannot be read` (`engine/store.c`), the job reads back still open after the holder exits, and the same take then exits 0 and reads back taken.
- [x] Print the last hold's error, tries and milliseconds in the `--terminal-loop` damage message of `tests/racer.c`. Done when: a terminal loop run on Windows against a 3 s hold of `archive/` exits 9 and its message names error 32, more than one try and at least 2000 ms.
- [x] Print the last hold's error, tries and milliseconds beside the reason of an `--archive-loop` failure in `tests/racer.c`, so an archive-copy failure says whether a folder hold was given up in that call (its count of holds given up above 0, with the last one's error, tries and time) or no folder hold failed and the refusal was another step, such as the publication inside the SDK's `im_write`. Done when: an archive loop run on Windows against a 10 s hold of `archive/` fails and its message names at least one hold given up, error 32, more than one try and at least 2000 ms.
  **Corrected 2026-11-30:** said a 3 s hold; an archive waits on the hold at more than one step (the day's snapshot lists `archive/` first), so a 3 s hold is waited out and the move succeeds, as it should.
- [x] Commit the build as `plat: a folder hold waits out a busy Windows host`. Done when: `git log` shows it with the gate results of the build in its body.
- [x] Prove the implementation commit with `python3 ../SDK/tools/prove.py .`, then run `Archive.test_archive_folder_created_meanwhile_is_never_damage` 20 times in a row with Windows' Python against the programs that proof built, with the environment `prove.py` gives it (`IMPOSSIBLE_BUILD`, `IMPOSSIBLE_SDK_DIR`), and run `Archive.test_windows_and_linux_archive_race_1000_rounds` 5 times from WSL. Done when: the proof exits 0, 20 of 20 pass, the five race runs are recorded with every failure attributed from its message, and the results with the proved commit are recorded in the run file and the findings file in a later commit.
  **Corrected 2026-11-30:** the race test passed 4 of 5 on `a5db366`; run 3 failed with three `an archive copy cannot be written` from the Windows archiver and `last hold error 0 after 0 refused tries over 0 ms`. That diagnostic read the last hold only, which a later successful open in the same call clears, so the failed stage of those three copies is undetermined: a folder hold given up and then cleared, or another step such as the publication inside the SDK's `im_write`. **Corrected 2026-11-30 (Round 1):** the archive loop now counts the holds given up in each call; the five runs repeated on `d7ef5a1` passed 5 of 5, and the twenty Windows runs are repeated on the same build. `§26` owns the SDK's count-bound retry on its own evidence (`src/file.c` `passing`), not on run 3.
- [x] Run the negative control: rebuild with `passing_win` put back to 50 tries (not committed) and run the 3 s probe test on Windows. Done when: it fails on the refusal time, and the file is restored byte for byte, recorded with the proof.
- [x] Commit: `run: D01 T01 §24 proved on Windows and WSL`

**Test checkpoint:** `python3 ../SDK/tools/prove.py .` exits 0 on the implementation commit, the twenty Windows runs pass, the five WSL race runs pass or each failure is attributed by its count of holds given up (a failure with none given up is owed by `§26`), and the 3 s probe test fails against a rebuild with `passing_win` put back to 50 tries.

> **Verified:** 2026-11-30 | §24 | 546b764c25814c4dc24c3c695221d569ff52770f
> **Review:** `docs/reviews/d01-t01-s24.json`

## 25. A held archive folder named as held

> **Started:** 2026-11-30T02:29:49Z

Filed 2026-11-30 while planning `§24`: when `hold_folder` in `src/plat_windows.c` gives up on a folder another program holds past its time budget, `arch_hold` in `engine/archive.c` reports `the archive folder is not a real directory`, and `helio take` replaces that with `an archived job cannot be read`. Both read as damage to an operator, though nothing is damaged and a retry later succeeds. The reason belongs to the platform layer, which alone knows the refusal was a hold, and the store keeps it on its way to the reply.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Corrected 2026-11-30:** before its plan review: the held result reaches the operator through every archive check, not only `take`: `store_job` (read by `show` and the inbox), `change_job` before and after its write (`take`, `release`, `done`, `refuse`), `store_landed` and its `settle_archived_landed`, and the `archive` command's `archive folder cannot be created` (`ensure_archive_month`). The earlier checklist named `take` only. `ERROR_ACCESS_DENIED` stays a failure, not a hold, since a permission refuses the same way.

**Corrected 2026-11-30 (plan review, `docs/reviews/01-heliograph/D01-T01-s25.md`):** one mechanism, not a fix per message. The platform returns `P_HELD` and counts each hold it gives up as held in the process (`p_holds_held`); the reply layer (`fail` in `engine/helio.c`), the hook, the day's snapshot and the daily archive read that count, so every failure a hold caused in a call (a read before or after a write, a listing, an archive move) is named as a hold, and the snapshot is deferred instead of saved with false damage. Decision, recorded in the run file: when a hold and real damage meet in one call, the reply names the hold; the retry after it is released reports the damage. The earlier checklist threaded a reason through `archive_has_terminal_job` and named only `take`, `show`, `landed` and `archive`.

**Build order:**

1. Return and count a held result in the platform. Done when: `p_dir_open` and `p_dir_folder` give `P_HELD` for a folder held past the budget on a sharing or lock refusal, `P_FAILED` for access denied, a link or a file, `P_MISSING` for a missing one, and `p_holds_held` counts each `P_HELD`.
2. Name the hold in every reply of a call that met one. Done when: `take`, `release`, `done`, `refuse`, `landed`, `show`, the inbox, `log --all`, `check`, `archive`, the daily archive and the hook, in text and JSON, give the hold reason for a held `archive/` or month folder, and a junction still gives damage.
3. Keep the day's snapshot true. Done when: a first call of the day under a hold writes no snapshot, and the next call after the release saves one with the job open and nothing damaged.

- [x] Add `P_HELD` after `P_UNFLUSHED` to `p_result` in `engine/plat.h` and return it from `hold_folder` and `p_dir_folder` in `src/plat_windows.c` when the budget ran out on `ERROR_SHARING_VIOLATION` or `ERROR_LOCK_VIOLATION`, judged by one function `held_refusal`. Done when: `racer --hold-probe` on `archive/` held 3 s by `racer --hold` prints result 6 with error 32; `racer --dir folder` making a folder inside a held one gives 6; a junction gives 4 and a missing folder 2; the Linux platform never returns 6. Cheaper substitute: matching the error text in the store.
- [x] Print the classification of `held_refusal` in `racer --retry-probe` (`tests/racer_windows.c`). Done when: errors 32 and 33 are classed held and errors 5 and 2 are not.
- [x] Count each `P_HELD` a call's holds return in `p_holds_held` (`engine/plat.h`, `src/plat_windows.c`; 0 on Linux), outside the test hooks. Done when: `racer --hold-count` reports it beside the holds given up.
- [x] Give `the archive folder is held by another program; try again` (`ARCHIVE_HELD`, `engine/archive.h`) from `archive_read_message` in `engine/archive.c` for `P_HELD`. Done when: a held folder gives that reason and a link still gives `the archive folder is not a real directory`.
- [x] Report a failed read of an archive copy that already exists as `an archive copy cannot be read`, not `archive copy differs from live file`, in `copy_durable_ex` of `engine/archive.c`, with a pause `arch-exists` between the existing copy and its read. Done when: an archive move paused there, its month folder then held 3 s, reports the read failure (and, through `fail`, the hold) and never `differs`. Cheaper substitute: the same message for both.
- [x] Name the hold in `fail` of `engine/helio.c`: a code-3 failure in a call during which `p_holds_held` grew gives `ARCHIVE_HELD` as its text and its JSON `error`, with the original reason kept in JSON `problems`, except `the output cannot be written`. Done when: the command tests below give the hold reason and no damage wording. Cheaper substitute: rewording each call site.
- [x] Give exit 3 through `fail`, not exit 2 `it was archived`, when the JSON `show` of `engine/helio.c` cannot read the archived copy it falls back to, and leave a row's `damaged` false when the call met a hold. Done when: `helio show` of a live and of an archived job under a hold exits 3 with the hold reason in text and JSON, and writes no seen mark.
- [x] Print `Heliograph: the archive is held by another program; try again.` (`HOOK_HELD`, no longer than `HOOK_DAMAGE`, whose bytes the hook's budget reserves) instead of `HOOK_DAMAGE` from the hook in `engine/helio.c` when its listing met a hold, keeping the hook's exit code, and give `held: true` in its JSON reply. Done when: the hook under a hold of `archive/` prints that line and exits as it does without the hold.
  **Corrected 2026-11-30:** said `the archive folder is held by another program; the next call tries again.`, 86 bytes; the hook's 2,000-byte budget reserves the 64 bytes of `HOOK_DAMAGE` exactly (`FixedMarks.test_budget_counts_marks_header_trailer_and_damage_strictly`), so the held notice is 63.
- [x] Defer the day's snapshot in `engine/watch.c` when `p_holds_held` grew during its scan: exit 1 `{"day", "deferred": true}` with the hold reason, no file. Done when: the first call of a day under a hold of `archive/` keeps no snapshot, and the next call after the release saves one whose `summary --json` reads the open job open and `damaged` 0.
- [x] Update in place the `§24` tests in `tests/test_helio.py` that assert the old results: `test_a_long_hold_fails_after_the_budget` gives `(6, 32)`, and `test_a_take_refused_by_a_long_hold_leaves_the_job_open` gives the hold reason, each keeping its timing, refused-hold count, holder-liveness, read-back and retry checks. Done when: both pass with the new results and fail against `P_FAILED` for a hold.
- [x] Prove `take` under a hold after its write (`racer --pause-cli after-write`, the hold started at the pause) in text and in JSON, each with its own hold. Done when: each exits 3 with the hold reason, the job reads back open after the release, and the retry takes it with exactly one new step.
- [x] Prove `landed` under a hold before and after its mark (`after-landed`). Done when: each exits 3 with the hold reason, and after the release the job carries exactly the one mark the retry writes.
  **Corrected 2026-11-30 (Round 1):** held after its write, the mark is already published (`store_landed` writes it before the archive check) and stays, and the retry settles that mark; held before, there is none until the retry writes it. The test checks the marks before and after the retry.
- [x] Prove `release`, `done` and `refuse` of a taken job under a hold of `archive/`. Done when: each exits 3 with the hold reason, the job keeps its state, and each retry makes its one change.
- [x] Prove the inbox, `log --all` and `check` under a hold of `archive/` and of a month folder, in text and JSON, and with a genuinely damaged entry beside the hold. Done when: each exits 3 with the hold reason and lists the readable rows, and after the release the damaged entry alone is reported as damage.
- [x] Prove `helio archive` and the daily archive of the inbox under a 10 s hold of `archive/`. Done when: each exits 3 with the hold reason, the job stays in `messages/`, and the next run after the release moves it with its marks.
- [x] Keep a junction in place of `archive/` as the negative control for `take` and `archive`. Done when: both still exit 3 with damage wording and `p_holds_held` 0.
- [x] Stop a call's later holds from waiting again once one of its holds was held: `p_holds_call` (`engine/plat.h`) starts a call from `helio_paused` in `engine/helio.c` and each round of the racer's archive loop, and `hold_folder` and `p_dir_folder` in `src/plat_windows.c` then try a sharing or lock refusal once. Done when: an inbox of eight jobs under one held `archive/` exits 3 naming the hold in under 6 s, and the next call waits again and reads them. Cheaper substitute: a shorter budget.
  **Corrected 2026-11-30:** added during the build: without it a listing waits 2 s on each job under one held folder, so an inbox of fifty jobs would take over a minute and outlast the hold it reports.
- [x] Show a job whose state could not be read because of a hold as ` unread (archive folder held)` in text and with `state` null and `damaged` false in JSON (`format_line` and the row writer in `engine/helio.c`). Done when: `show` of a live job under a hold gives no state and no damage in either mode.
  **Corrected 2026-11-30:** added during the build: the rows of `show`, the inbox and the hook said ` damaged`, and a first fix that cleared the row's damage showed the live job as `open`, a guess.
- [x] Commit: `archive: a held archive folder is named as held`

**Corrected 2026-11-30 (Round 1, `docs/reviews/01-heliograph/D01-T01-s25.md`):** the reason is `a store folder is held by another program; try again` (`FOLDER_HELD`), since `summary/` is held the same way; the hook's notice is `Heliograph: a store folder is held by another program.`; a held error keeps its own reason in JSON `problems` even when it is the only one; a failure to write the output outranks the hold in text and JSON alike; `check` reports a held archive or month as held, never `not a real directory`; a daily archive stopped by a hold gives its slot back; a `summary --json` deferred by a hold gives the reason in `warnings`, the `{"day", "deferred"}` value unchanged. Every earlier mention of `the archive folder is held by another program; try again` or `ARCHIVE_HELD` reads as this one.

**Test checkpoint:** `python3 ../SDK/tools/prove.py .` exits 0, the WSL `app_build.py` exits 0, and the held-folder take test fails when `hold_folder` returns `P_FAILED` for a hold.

> **Verified:** 2026-11-30 | §25 | 072f0bd5cbf258d7b191cad1a0542a875757be33
> **Review:** `docs/reviews/d01-t01-s25.json`

## 26. File reads and moves that outlast a busy Windows host

> **Started:** 2026-11-30T04:58:08Z

Filed 2026-11-30 from the plan review of `§24`: the pinned Impossible SDK's `passing` in `src/file.c` retries a sharing, lock or access-denied refusal 50 times 4 ms apart in `im_read` and in the move that publishes `im_write`, the same count-bound wait `§24` replaces in `passing_win`. Heliograph's `p_write`, `p_read` and `p_dir_write` in `src/plat_windows.c` reach it, so a file held a little over 200 ms by an indexer or antivirus fails a write or read (50 sleeps took 727 to 751 ms on this host, `§24`). The fix belongs in the SDK, through `python3 ../SDK/tools/contribute.py`, and Heliograph takes it by its pin.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Corrected 2026-11-30:** before its plan review, against the SDK as it is: not on the SDK's work list (`../SDK/todo/`, no section names `passing` or a held file) nor on its `main` (`origin/main` `src/file.c` still counts 50 tries). The SDK tests file functions through fixture programs in `tests/fixtures/` listed in its `CMakeLists.txt` and run on Windows by `tests/test_seed.py` (`Samples`), and every public function's comment in `include/impossible/file.h` and its page `docs/guide/text-and-files.md` are checked by `python3 tools/site/build.py --check`. The budget is the same as `§24`: 2 s from the first refusal by `QueryPerformanceCounter` (Tier 0), no further try once the budget ran out while asleep.

**Corrected 2026-11-30 (plan review, `docs/reviews/01-heliograph/D01-T01-s26.md`):** a byte-range lock refuses `ReadFile` after the open succeeded, and `take_all` in the SDK's `src/file.c` then fails at once, so the wait covers a locked read too, at the position it reached; the proofs check the bytes read and published, the original kept on a failure, the `.part` removed, a retry after the release, the non-replacing publication the archive uses (`IM_EXISTS` at once when the name is taken), access denied, a missing file at once, and that each short-hold case met the hold; the SDK's own Windows tests run on the final SDK commit, with the 50-try control on a separate rebuild; the SDK change is committed and reviewed with a prompt and a record before `finish`. The wait is up to 2 s from the first refusal, which on this host replaces about 750 ms. The earlier checklist proved a no-sharing hold of a read and a replacing write by result and time only.

**Build order:**

1. Bound the SDK's retry by time, opens, moves and locked reads alike. Done when: the SDK's own Windows tests show each held case waited out, each held past the budget failing in 2 s to 2.5 s with nothing lost, and the cases that are no hold answered at once.
2. Take the SDK change by its pin. Done when: `sdk.json` names the contributed commit, the SDK's Windows tests pass on that commit, Heliograph's proof passes on it, and the WSL race test passes 5 of 5.

- [x] Look for the change on the SDK's work list and its `main` before contributing. Done when: the run file records whether it is listed or already there. Neither: recorded in the run file on 2026-11-30.
- [x] Replace the attempt count in `passing` of the SDK's `src/file.c` with a budget of up to 2000 ms from the first refusal measured by `QueryPerformanceCounter`, giving up when the budget ran out during a sleep, in a folder from `python3 ../SDK/tools/contribute.py start`. Done when: every caller (`im_read`'s open, the move of `im_write`) passes its own wait, zeroed before its loop. Cheaper substitute: raising the count.
- [x] Retry a `ReadFile` refused with `ERROR_LOCK_VIOLATION` in `take_all` of the SDK's `src/file.c` within the same wait, at the position it reached. Done when: a read of a 1 MiB file with a range past its first part locked by another process returns every byte once, in order, after the lock is released.
- [x] Add the SDK fixture `tests/fixtures/held_file.c` (a Tier 0 console program in the SDK's `CMakeLists.txt`): it opens the file with no sharing, starts a thread that closes that handle after a given time, then reads or writes it through `im_read` or `im_write` (replacing or not) and prints the result, the milliseconds taken and a digest of the bytes read. Done when: it builds with the SDK and passes its Tier 0 import check. Cheaper substitute: rerunning Heliograph's race test only.
- [x] Prove the open and the move in the SDK's `tests/test_seed.py` on native Windows (a WSL store path cannot hold a file against another open), with distinct old and new payloads. Done when: under a 500 ms hold the read returns the old bytes and the replacing write publishes the new ones (read back independently), each after at least 450 ms; under a 3 s hold each fails in 2000 to 2500 ms, the write leaving the old bytes and no `.part`, and each retried after the release succeeds.
  **Corrected 2026-11-30 (Round 1):** the two SDK reviews asked opposite things of the native wall-clock bounds (tight bounds a scheduler can break; loose bounds that cannot prove the wait), so the bounds moved to the controlled fixture `tests/fixtures/file_wait.c`, where `FileWait` counts every try: 500 tries and none after 2 s, refused until a release and then read. The native `HeldFiles` keep a real hold end to end: the short hold of 1 s waited out with the right bytes, the long hold failing in at least 2 s and at most 4 s (a gross overrun only) while still held, the old bytes kept, no `.part`, and both the read and the write retried after the release (`2698a1e`).
- [x] Prove the locked read in the SDK's `tests/test_seed.py` on native Windows, the lock taken by the test with `msvcrt.locking` over a range past the first part. Done when: released after 1 s the read returns the whole file once and in order; held past the budget it fails in 2000 to 2500 ms.
  **Corrected 2026-11-30 (Round 1):** the refused reads and the place a read resumes are proved by `FileWait` (a simulated lock refused 250 times, then every byte once); the native case proves a real lock of another process waited out (the reader started before the unlock is timed, and reaped on any exit), at most 4 s past the budget.
- [x] Prove the cases that are no hold in the SDK's `tests/test_seed.py`. Done when: a non-replacing write to a free name publishes once, and to a name another writer took returns `IM_EXISTS` in under 100 ms with the winner's bytes kept; a replacing write onto a read-only file (access denied) fails in 2000 to 2500 ms with the file kept; a read of a missing file returns `IM_MISSING` in under 50 ms.
  **Corrected 2026-11-30 (Round 1):** "not waited for" is proved as no sleep in `FileWait` (a taken name, 0 sleeps; a missing file, one open and 0 sleeps), not by elapsed time, which a flush or a lookup can take.
- [x] Say in the comments of `im_read` and `im_write` in the SDK's `include/impossible/file.h` and in `docs/guide/text-and-files.md` that a file another program holds or locks is waited out for up to 2 s from the first refusal, and that a non-replacing write to a taken name returns `IM_EXISTS` at once. Done when: both read back with that promise and `python3 tools/site/build.py --check` passes in the SDK folder.
- [x] Commit the SDK change in the contribution folder. Done when: its `git log` shows it on top of the commit `start` gave, with a clean tree.
- [x] Have Codex review the SDK change there with a prompt naming the SDK candidate and the changed paths: `python3 scripts/review-dispatch.py --writer claude --kind round --candidate <SDK commit> --prompt <prompt> --record <the SDK's docs/reviews findings file>`. Done when: the round is recorded and committed in the SDK folder and every finding is fixed in a further SDK commit or answered in a writer note.
- [x] Finish the contribution with `python3 ../SDK/tools/contribute.py finish <folder>` from this folder. Done when: it reports the SDK commit pushed and `sdk.json` names it.
- [x] Run the SDK's held-file tests on the pinned SDK commit with Windows' Python (a separate checkout of that commit, built with the SDK's own build), and the 50-try control on a separate rebuild of it. Done when: every held-file test runs without a skip and passes on the pinned commit, recorded with its SHA, and against the 50-try count the long-hold cases of the read and the write fail on their timing.
- [x] Retry a read refused by a range lock in `p_dir_read` of `src/plat_windows.c`, which reads an archived message through the held folder's own handle and so never reaches the SDK's retry, within one wait shared with `open_inside`. Done when: `helio show --json` of an archived job whose post is locked by another process for 1 s reads it whole, and locked past the wait exits 3; without the retry the 1 s case fails.
  **Corrected 2026-11-30:** added from Round 1: the SDK's retry covers `p_read` and `p_write`, not the folder-held reads Heliograph does itself.
- [x] Commit: `sdk: file reads and moves wait out a busy Windows host`

**Corrected 2026-11-30 (build):** the SDK change landed as `da77f6b` (seven commits from `cb046c4`, six Codex rounds recorded in the SDK's `docs/reviews/contributions/heliograph-file-wait.md`, the last `OVERALL: approve`). Beside the black-box `HeldFiles`, a second fixture `tests/fixtures/file_wait.c` builds `src/file.c` with a controlled clock, `Sleep`, `CreateFileW`, `ReadFile` and `GetLastError`, so `FileWait` counts every try: 500 tries for a hold through the wait and none after 2 s, 251 opens for one released at 1 s, a simulated range lock refused 250 times and then read whole, one wait across the open and the read. The short-hold elapsed bounds of the black-box tests were dropped for those counts. `im_write`'s temporary file is unchanged: its older problems (a leftover blocking the next write with the same unique part; the name reached again between the close and the rename) were found in review, two fixes for them each brought a new defect and were withdrawn, and they are filed in the SDK's `todo/findings.md`.

**Test checkpoint:** `python3 ../SDK/tools/prove.py .` exits 0 on the new pin, the SDK's held-file tests pass on the pinned SDK commit and fail against the 50-try count, and `Archive.test_windows_and_linux_archive_race_1000_rounds` passes 5 of 5 from WSL on the new pin.

> **Verified:** 2026-11-30 | §26 | 11e212896a4d614ee74b1a976b3adacd44e19fbe
> **Review:** `docs/reviews/d01-t01-s26.json`

## 27. Lock test cleanup and the §26 run record

> **Started:** 2026-11-30T06:47:15Z

Filed 2026-11-30 from reconciliation 2 of `§26` (`docs/reviews/01-heliograph/D01-T01-s26.md`, findings 3 and 4, both P3): in `HeldFolders.test_a_locked_archived_message_is_read_once_released` (`tests/test_helio.py`) a timer whose `start()` failed is still joined in the cleanup, which raises `RuntimeError: cannot join thread before it is started` over the failure that matters; and the phase run file credits `5cced35` with reaping the reader on any exit, which `27038d8` completed.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Build order:**

1. Join only a started timer. Done when: a timer that never started leaves the test's own failure as the one reported.
2. Correct the record. Done when: the run file names `27038d8` for the cleanup from the reader's start.

- [x] Cancel and join the unlock timer in `test_a_locked_archived_message_is_read_once_released` of `tests/test_helio.py` only when it started (a started flag), its scenario moved into a helper the regression below shares. Done when: the test still passes both cases. Cheaper substitute: catching every exception in the cleanup.
- [x] Add the regression `test_a_timer_that_never_started_leaves_its_own_error` in `tests/test_helio.py` (Windows): the helper with `threading.Timer.start` raising a distinctive error. Done when: that error is the one raised, the reader had exited (reaped) before the unlock ran, and the same byte range locks again through a fresh handle afterwards; the regression fails on the cleanup before this section (`RuntimeError: cannot join thread before it is started`).
  **Corrected 2026-11-30 (plan review):** the checkpoint alone could not show the reader reaped before the lock went; a committed regression observes the order and the released range.
- [x] Correct the `§26` completion-gap line of `docs/phase-runs/2026-11-27-phase-3.md` with a dated note that the reader's cleanup from its start came in `27038d8`. Done when: the line and the findings file agree.
- [x] Commit: `test: the lock test joins only a started timer; the §26 record names its commits`

**Test checkpoint:** on Windows `test_a_locked_archived_message_is_read_once_released` and `test_a_timer_that_never_started_leaves_its_own_error` pass, and the regression fails against the cleanup before this section.

> **Verified:** 2026-11-30 | §27 | 0a82391d8bc9c472bac2518017ba6135be0de554
> **Review:** `docs/reviews/d01-t01-s27.json`

## 28. Lock helper proofs of release order and closed pipes

> **Started:** 2026-11-30T06:58:30Z

Filed 2026-11-30 from the completion review of `§27` (`docs/reviews/01-heliograph/D01-T01-s27.md`, gaps 1 and 2, both P3): in `locked_show` of `tests/test_helio.py`, an interrupted wait for the reader still releases the range (the inner `finally`) before the reader is known to be gone; and the regression does not check that the reader's pipes were closed.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Build order:**

1. Release the range only after the reader is gone. Done when: an interrupted wait leaves the range held until the reader is reaped, or reaps it first.
2. Prove the pipes closed. Done when: the regression fails when the `Popen` context manager is removed.

- [x] Release a range still held at cleanup in `locked_show` of `tests/test_helio.py` only once the reader has exited, killing and reaping it again when the first cleanup wait was interrupted; the timed release that lets a live reader succeed stays as it is. Done when: a new regression whose first cleanup `wait` raises (the call recorded as reached) sees the reader reaped before the first actual unlock, keeps the timer-start error as the one raised, and fails against the cleanup before this section for unlocking before the reap; the timed (exit 0) and sustained (exit 3) cases still pass. Cheaper substitute: releasing it whatever the reap did.
  **Corrected 2026-11-30 (plan review):** said "only once the reader has exited" for every release, which would break the timed release the read test needs; the rule is for a range still held at cleanup, and the proof is a case that interrupts the cleanup wait.
- [x] Check in `test_a_timer_that_never_started_leaves_its_own_error` that the reader's standard output and error were closed after the helper raised. Done when: the regression fails with the `Popen` context manager removed.
- [x] Commit: `test: the lock helper releases the range after the reader and closes its pipes`

**Test checkpoint:** `python.exe -B -m unittest discover -s tests -k test_a_locked_archived_message -k test_a_timer_that_never_started -k test_an_interrupted_cleanup_wait` on Windows passes; the pipe check fails with the context manager removed, and the interrupted-wait case fails against the cleanup before this section.

> **Verified:** 2026-11-30 | §28 | a3374978ff2d5c1c7c0230a227b3f6b5567c2246
> **Review:** `docs/reviews/d01-t01-s28.json`

## 29. Lock helper release bound under repeated interrupts

> **Started:** 2026-11-30T07:15:26Z

Filed 2026-11-30 from reconciliation 1 of `§28` (`docs/reviews/01-heliograph/D01-T01-s28.md`, both P3): in `locked_show` of `tests/test_helio.py`, (1) when every fallback reap fails the descriptor's close releases the range while the reader may still run, and the regression does not reach that path; (2) a `KeyboardInterrupt` during a fallback wait skips the close, so the test process keeps the descriptor and the lock. No cleanup can promise the order against interrupts without end, so the helper states its bound and keeps its close.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Corrected 2026-11-30 (plan review, `docs/reviews/01-heliograph/D01-T01-s29.md`):** the bound is for a range still held when cleanup begins (the timed release that lets a live reader succeed is unchanged); an interrupt during a fallback reap is kept until the remaining bounded attempts and the close are done, then raised; the proofs count the fallback attempts and see the descriptor closed; the checkpoint names each test and carries its build environment. The earlier checklist promised five attempts and a close in a `finally` that one interrupt would cut to one.

**Build order:**

1. State the bound. Done when: a range still held when cleanup begins is released only after the reader exited, unless five fallback reaps in a row were cut short, recorded either way.
2. Keep the close and the interrupt. Done when: an interrupt during a fallback reap is raised after the remaining attempts and the close.

- [x] Make up to five fallback reaps in `locked_show` of `tests/test_helio.py` when the reader is not yet reaped after the cleanup and `Popen`'s exit, each recorded as `fallback`, then record `closed <exited>` and close the descriptor, recorded as `descriptor closed`; say in its docstring that a range still held is released before the reader is seen to exit only after five cut-short reaps. Done when: `test_the_lock_helper_releases_after_five_cut_reaps` (every wait cut) sees five `fallback`, `closed False`, `descriptor closed` and the range free; `test_the_lock_helper_reaps_on_the_fifth_fallback` (four fallbacks cut) sees five `fallback`, `waited`, `closed True`; and `test_a_locked_archived_message_is_read_once_released` (the timed release) still passes. Cheaper substitute: an unbounded loop.
- [x] Keep an interrupt raised during a fallback reap of `locked_show` until the remaining attempts and the close are done, then raise it. Done when: `test_an_interrupt_during_a_fallback_is_raised_after_the_close` (the first fallback raises `KeyboardInterrupt`) sees it raised, a second `fallback` that reaps, `closed True`, `descriptor closed` and the range free. Cheaper substitute: catching `BaseException` and swallowing the interrupt.
- [x] Commit: `test: the lock helper states its release bound and always closes`

**Test checkpoint:** after `python3 ../SDK/tools/app_build.py . --no-test`, from WSL: `cd /mnt/c/Windows/Temp && IMPOSSIBLE_BUILD="$(wslpath -w ~/impossible/Heliograph/build/linux)" IMPOSSIBLE_SDK_DIR="$(wslpath -w ~/impossible/SDK)" PYTHONPATH="$(wslpath -w ~/impossible/Heliograph/tests)" WSLENV=IMPOSSIBLE_BUILD:IMPOSSIBLE_SDK_DIR:PYTHONPATH python.exe -B -m unittest test_helio.HeldFolders.test_the_lock_helper_releases_after_five_cut_reaps test_helio.HeldFolders.test_the_lock_helper_reaps_on_the_fifth_fallback test_helio.HeldFolders.test_an_interrupt_during_a_fallback_is_raised_after_the_close test_helio.HeldFolders.test_a_locked_archived_message_is_read_once_released` exits 0, and a missing name fails it.

> **Verified:** 2026-11-30 | §29 | 5608abf07fb219028345f26ccf135887b77fc6ed
> **Review:** `docs/reviews/d01-t01-s29.json`

## 30. Agent named by the session variable that names the session

> **Started:** 2026-12-04T11:21Z

**Corrected 2026-12-04:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-04T10:08Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s30-chain1.md`. Storing an inferred agent in `agent:` with `agent-order: 0` and `agent-found: yes` collided with pre-upgrade binaries that copy `agent:` and `agent-order: 0` while dropping unknown lines, making a mixed-version refreshed inferred record byte-identical to a pre-upgrade refreshed legacy explicit record. Redesign: store inferred agents in separate `found-agent:` and `found-agent-time:` fields while leaving `agent:` empty until an explicit `hello` or `hook claude` names one; `place_session` and `merge_record` keep explicit `agent` precedence unchanged across all legacy and current records and fall back to `found-agent` only when no key of the session has an explicit `agent`. An older binary refreshing an inferred key now sees empty `agent:`, drops the unknown `found-agent:` line, and can never forge a competing explicit agent. Plan review fixes (2026-12-04, `docs/reviews/01-heliograph/D01-T01-s30.md`): (1) remove cross-repository `fd` suppression in `place_hello` so `beta` stores `found-agent: antigravity` while lookup and listing still return `codex`; (2) translate any existing `agent-found: yes` record on read into `found_agent` / `found_agent_when` (clearing `agent`) and rewrite in the new format on refresh (records whose `agent-found: yes` was already stripped by an older binary remain indistinguishable and explicit); (3) merge two inferred agents by `found_agent_when` with deterministic repository tie-break and test refreshing the older key keeps the winner; (4) test `p_env_checked` failure under two integration variables via `HELIO_TEST_HOOKS` (`--fail-env`) asserting OOM failure and no session published; (5) seed `hook claude` with an inferred `codex` generation and verify both `found-agent` and `found-agent-time` are cleared and absent after refresh; (6) fix call site citation to `engine/helio.c:1606`; (7) assert the design paragraph text in `test_help_and_readme_name_agent_found_from_session_variable`.

Filed 2026-11-30 from an operator question (does Heliograph work completely with Antigravity?). The design has sessions announce their agent with `helio hello`, "run by a hook" (design, "How does it find the reader?"), but only Claude has a hook: Codex and Antigravity run `helio` between sections and never `hello`, so their sessions are recorded with an empty `agent:`. Measured 2026-11-30 in the live store: 30 session records, 21 `agent: claude`, 9 empty and none `antigravity`, one of the empty ones a real Antigravity conversation (`1722fcd3...`, repository `impossiblesdk`); reproduced in a scratch store with the installed `helio` (`ANTIGRAVITY_CONVERSATION_ID=agy-1` and `agy-2` recorded empty, `CLAUDE_CODE_SESSION_ID=claude-1` recorded `claude` only through `helio hook claude`). `parse` in `engine/helio.c` already takes the session name from exactly one of `CODEX_THREAD_ID`, `ANTIGRAVITY_CONVERSATION_ID` and `CLAUDE_CODE_SESSION_ID`; the variable that names the session also names its agent. An agent found this way is weaker than a named one: it fills only an empty agent, and a session's merged agent still follows the last `helio hello` (or `hook claude`) in any of its repositories. Messages between Claude and Antigravity sessions already work both ways (proved the same day in the scratch store: `ask --for-session`, inbox, `answer`, and the Claude hook); this section changes only who a session is recorded as.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Find the agent where the session is found. Done when: a call whose session came from exactly one integration variable carries that variable's agent, and every other call carries none; an OOM env read fails without publishing a session.
2. Record it in `found-agent:` below any explicit `agent:`. Done when: `place_hello` does not suppress `found` across repositories, an empty key (fresh or existing) writes `agent:` empty with `found-agent:` and `found-agent-time:` equal to the write's time, bare refresh preserves `found-agent` and `found-agent-time` (and preserves explicit `agent`, `agent-order`, `agent-time` verbatim), explicit `hello` or `hook claude` writes `agent:` and clears `found-agent:`/`found-agent-time:`, legacy `agent-found: yes` records translate to `found_agent` on read and rewrite on refresh, and `merge_record` / `place_session` return explicit `agent` whenever any key has one and otherwise the winning `found-agent` by `found_agent_when` then repository name.
3. Say so. Done when: the design, the README and the help describe the found agent and tests assert the rendered text of all three.

- [x] Keep the agent of the one integration variable that named the session in `parse` of `engine/helio.c`, as a new `found_agent` in `options` (`CODEX_THREAD_ID` gives `codex`, `ANTIGRAVITY_CONVERSATION_ID` gives `antigravity`, `CLAUDE_CODE_SESSION_ID` gives `claude`), left empty when `--session` or `HELIO_SESSION` names the session (even with an integration variable set) or two or more variables are set, using `p_env_checked` so OOM fails instead of falling through. Done when: `Sessions.test_a_session_named_by_its_variable_records_its_agent` sees `antigravity`, `codex` and `claude` from `read_session` after a bare `helio inbox` under each variable alone, sees an existing empty-agent key (created via `--session`) acquire the found agent on a later bare call under the integration variable alone, sees the selected ID with an empty agent under `HELIO_SESSION` with an integration variable set, under `--session` with an integration variable set, and with two integration variables set, and proves via `--fail-env` in `tests/racer.c` that a failed read of one populated integration variable exits non-zero with `out of memory` and publishes no session generation. Cheaper substitute: adding `helio hello antigravity` to the unattended prompt, which misses attended sessions and every other prompt.
- [x] Add `found_agent` and `found_agent_when` to `session_info` in `engine/place.h` (replacing `agent_found`), remove cross-repository `fd` suppression in `place_hello`, and keep `found` on `place_hello` in `engine/place.h`, `engine/place.c`, `announce_session` in `engine/helio.c`, and the direct `hello` call at `engine/helio.c:1606`; in `format_session` and `place_parse_session` persist and parse `found-agent:` and `found-agent-time:` while keeping `agent:` empty for inferred-only keys (and translate any legacy `agent-found: yes` record into `found_agent`/`found_agent_when` with `agent` cleared, rewriting it on refresh); in `publish_session_key` keep explicit `agent`, `agent-order`, `agent-time` verbatim on bare refresh, write `found-agent:` and `found-agent-time:` equal to `now` when the key holds neither an explicit `agent` nor an existing `found-agent` (preserving them on bare refresh), and clear `found-agent` when an explicit `hello` or `hook claude` writes `agent:`. Done when: the test inspects the actual session generation file on disk and sees `agent:` empty, `found-agent: antigravity`, and `found-agent-time` equal to that generation's `time`, then sees a subsequent bare call advance `time` while keeping `found-agent` and `found-agent-time` unchanged; sees an inferred record upgraded by `helio hello codex --json` (returning `agent: "codex"`) keep `codex` with `found-agent` and `found-agent-time` absent after a later bare inbox; and sees a legacy `agent-found: yes` record read as inferred and rewritten to `found-agent:` on refresh. Cheaper substitute: storing the inferred agent in `agent:`, which an older binary copies as an explicit agent on refresh.
- [x] Merge explicit `agent` and inferred `found_agent` separately in `merge_record` of `engine/place.c` (merging `found_agent` by `found_agent_when` then `name_order` on repository) and resolve `out->agent` in `place_session` (and in `read_session_key` for sessionless keys) to the merged explicit `agent` when any key has one, falling back to the merged `found_agent` only when no key has an explicit `agent`. Done when: `Sessions.test_a_named_agent_outranks_a_found_one` proves (a) current-format `hello codex` in `alpha` outranks inferred `antigravity` in `beta` while `beta` stores `found-agent: antigravity` and `found-agent-time:`, (b) legacy `agent-time`-only `codex`, pre-upgrade refreshed `agent-order: 0` `codex`, and a still-marked legacy `agent-found: yes` record all behave as specified even after an older binary strips unknown `found-agent:` lines on `beta` and before/after refreshing `alpha`, (c) two legacy explicit records with `agent-order: 0` preserve the later naming after a bare refresh of the earlier key, and (d) two inferred agents in different repositories choose by `found_agent_when` (tie-broken by repository name) and refreshing the older key does not change the winner, in both `read_session` and `list_sessions`; and fails when `found-agent:` is written into `agent:` or when `merge_record` lets `found_agent` override `agent`. Cheaper substitute: none, this is the rule that keeps `hello` meaningful across upgrades.
- [x] Leave the Claude hook and `helio hello` naming their agent as before in `run` of `engine/helio.c`. Done when: the existing `hello` and hook tests in `tests/test_helio.py` pass unchanged, and a new check seeding an inferred `codex` generation then running `helio hook claude` with only `CODEX_THREAD_ID` set verifies that `hook claude` and a subsequent bare refresh leave explicit `claude`, preserve its `agent-order` and `agent-time`, and leave both `found-agent` and `found-agent-time` absent (with its own negative check). Cheaper substitute: none.
- [x] Correct `docs/specs/2026-11-23-heliograph-design.md`, "How does it find the reader?", with a dated note: a session named by an integration variable is recorded as that agent until `helio hello` or `helio hook claude` names another. Done when: the paragraph names the three variables, their agents, `hook claude` as an explicit naming path, and the precedence. Cheaper substitute: none.
- [x] Say the same in `README.md` (the `helio hello` row of the command table and the "Silent takers" row, each within 120 chars) and in the `hello` line of the help table in `engine/helio.c`, kept within the test that compares help with the command reference. Done when: `tests/test_helio.py` help comparison passes and asserts the rendered `hello` description, both named README rows, and the design paragraph describe the three variables, explicit `hello`/`hook claude`, and ordinary-call inference. Cheaper substitute: none.
- [x] Commit: `sessions: the variable that names a session names its agent`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 on the section's commit, and each new test fails with its production change reverted (found agent ignored for the first, `found_agent` overriding explicit `agent` in `merge_record` or `found-agent` written into `agent:` for the second, and keeping `found-agent` on explicit write failing the hook upgrade check).

> **Verified:** 2026-12-04 | §30 | 5b1e16fc32a80c2eb88cda627147770ea954736f
> **Review:** `docs/reviews/d01-t01-s30.json`

## 31. Stale work named stale in the inbox

> **Started:** 2026-12-04T12:44Z

**Corrected 2026-12-04 (plan review, `docs/reviews/01-heliograph/D01-T01-s31.md`):** Incorporated all seven findings: (1) require confirmed state before emitting `stale` (successful `store_job` replay for jobs and successful `store_was_seen` for direct recipients; failed/held reads keep existing error/damage reporting and never emit `stale`), tested on text, `--json`, and `hook claude`; (2) add a direct classifier harness (`--check-stale` in `tests/racer.c`) to test `watch_classify_stale` on `DONE` and `REFUSED` jobs with expired due and old send times; (3) test exact boundary equality (fresh at exact due time, 3 days, 7 days; stale 1 us past) using the persisted take time (`job.when`, whole seconds) and test take/release/retake transitions on an old open job; (4) assert ID-specific `stale` on `headsup`, `finding`, `answer`, and `OPEN` job, plus aged targeted message owner-alert ack and target `show`; (5) assert `hook claude` framed row by ID and parsed JSON Boolean `True`/`False` (always emitted on `json_message`, matching `overdue` and `silent`); (6) extend `Archive.test_stale_does_not_archive` to cover stale `OPEN` and stale `TAKEN` jobs read back in the inbox after `helio archive`; (7) put the dated design note under `## How does it reach the reader?` (`docs/specs/2026-11-23-heliograph-design.md:45`) and assert the rendered inbox help, README, and design note name overdue, 7 days since take, and 3 days since send.

Filed 2026-12-04 from Derick's order (Rizonetech Cadence, Marcus Steyn's jobs `947cf6`, `09aa7e` and `e2ce9a` in the Cadence Heliograph store). The inbox showed the same items from 29 November all morning and hid four of the day's messages, so work reached nobody for over an hour. Derick, 11:22: "the 5 line limit should be a 99 line limit with stale entries priority first and then oldest first". Heliograph already names two late states, `overdue` (a job past its `--due`, `watch_classify_job` in `engine/watch.c`) and `silent` (a taker gone quiet, §5); it has no "stale". Stale is defined here as: a job past its `--due` (overdue); a job taken more than 7 days ago and not done or refused (`job.when` of the take, `engine/store.h`, persisted to whole seconds); an open job or an unopened heads-up, finding or answer sent more than 3 days ago. A stale row is marked `stale` in text and `"stale":true` (JSON Boolean `true`, `false` when fresh) in `--json`. Nothing about staleness archives or hides anything: archiving still moves only closed jobs and seen messages (§2, §12).

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Decide staleness in one place. Done when: `watch_classify_stale` in `engine/watch.c` answers stale or not from the message, its confirmed job state (or NULL for non-jobs) and `clock_now`, with direct harness proof for terminal states and exact boundaries.
2. Show it. Done when: a confirmed stale text/hook row carries ` stale` and its JSON row carries Boolean `"stale":true` (`false` when fresh or unconfirmed), and failed job/seen reads never emit `stale`.
3. Say so. Done when: the design (`## How does it reach the reader?`), README and inbox help define stale and tests assert all three.

- [x] Add `watch_classify_stale` to `engine/watch.c` and `engine/watch.h` (with constants `STALE_TAKEN_DAYS = 7` and `STALE_UNSEEN_DAYS = 3`): true strictly past `--due` for an `OPEN` or `TAKEN` job, strictly past 7 days from the persisted `TAKEN` `job.when` (whole seconds), or strictly past 3 days from `message_time(m)` for an `OPEN` job or unseen non-job message; false at exact equality, for future-dated messages, for `DONE`/`REFUSED` jobs, and when `is_job(m)` has `now == NULL`. Done when: `Watching.test_stale_is_overdue_long_taken_or_long_unopened` (using `run_at` fixed clocks plus `--check-stale` in `tests/racer.c`) proves exact-equality fresh and +1 us stale for all three rules, future-dated fresh, `DONE`/`REFUSED` false directly in the classifier, and an old open job transitioning stale (open) -> fresh (taken) -> stale (released) -> fresh (retaken). Cheaper substitute: reusing `overdue` alone, which misses an open job nobody took and an answer nobody opened.
- [x] Call `watch_classify_stale` from `into_inbox` in `engine/helio.c` only for confirmed state (`good` true for jobs; `store_was_seen` returning `S_OK` for direct non-job recipients, setting `good = false` so `stale = false` on read error while keeping existing error/damage reporting) and carry `stale` into `format_line` (`" stale"`) and `row` / `json_message` (`json_put_bool(o, "stale", r->stale)`). Done when: `Messages.test_a_stale_row_says_stale` verifies ID-specific ` stale` in text and `hook claude` and parsed JSON Boolean `True`/`False` for `headsup`, `finding`, `answer`, and `OPEN` job; verifies an aged targeted message stays stale for the target after owner-alert ack and disappears after target `show`; and verifies a failed job replay or failed seen-mark read never emits `stale` in text, `--json`, or `hook claude` while preserving error/damage reporting. Cheaper substitute: none.
- [x] Keep staleness out of archiving in `engine/archive.c`. Done when: `Archive.test_stale_does_not_archive` shows an unseen 40-day-old answer, a stale `OPEN` job, and a stale `TAKEN` job all remain live in `messages/` and appear in the eligible recipient's inbox after `helio archive`, while a seen 40-day-old non-job still archives as §12 says. Cheaper substitute: none.
- [x] Define stale in `docs/specs/2026-11-23-heliograph-design.md` (dated note under `## How does it reach the reader?`), in `README.md` (keeping table rows within 120 chars), and in the `inbox` line of `commands[]` in `engine/helio.c`. Done when: `DocsMatchProgram` passes and a test asserts the rendered `inbox` help, README, and dated design note all state overdue, 7 days since take, and 3 days since send. Cheaper substitute: none.
- [x] Commit: `inbox: stale work named stale`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0, `test_stale_is_overdue_long_taken_or_long_unopened` fails with `watch_classify_stale` returning false or classifying `DONE`/`REFUSED` stale, and `test_a_stale_row_says_stale` fails if `stale` is omitted on any kind or emitted on a failed read.

> **Verified:** 2026-12-04 | §31 | 16473be89f091a0be01c4b7b7e417f401d294aaf
> **Review:** `docs/reviews/d01-t01-s31.json`

## 32. Inbox of 99 rows, stale first, then oldest first

> **Started:** 2026-12-04T14:35Z

**Corrected 2026-12-04 (plan review 2, `docs/reviews/01-heliograph/D01-T01-s32.md`):** Folded all six remaining gaps: (1) distinguish byte exhaustion, count exhaustion, and mixed admission by testing <99 stale rows exceeding a controlled budget plus 1 fresh row (fresh held), 98 short stale + 2 short fresh (admits 1st fresh, holds 2nd), and 120 stale + fresh (>99); (2) on OOM after a successful append, set both `l->out.failed` and `l->damaged`, clean up current and gathered allocations, and test via `racer` that CLI exits 3 with no partial list (text/JSON) and hook exits 0 with `HOOK_DAMAGE` and no partial list; (3) size `SHOW_BYTES = 70000` to fit 99 maximum-width fresh rows (32/32 lanes, 64-char session/repo, 2x64-char landed, 120-char subject, `NOW`) plus max hook header, marks, grouped trailer, and `HOOK_DAMAGE`, and port the exact equality/+1 byte boundary test using a controlled `racer` budget; (4) rewrite `Messages.test_the_inbox_is_short_and_urgent_first` (`tests/test_helio.py:206-213`) to assert all 7 rows in chronological order with no trailer while keeping its `--all` check; (5) assert absence of `held`, `held_jobs`, `held_answers`, `held_notes`, and `more` on `log --json` and independent per-kind counts on mixed held inboxes; (6) give the equal-timestamp tie pair the lower ID in the later urgency pass (`whenever` `<ts>-000001` vs `now` `<ts>-ffffff`) to discriminate ID order from gather order.

**Corrected 2026-12-04 (plan review, `docs/reviews/01-heliograph/D01-T01-s32.md`):** Incorporated all eight findings: (1) keep a separate `JSON_BODY_BYTES = 2000` constant for JSON body truncation (`body_cut` and UTF-8 cut boundary) so raising `SHOW_BYTES` does not disable JSON body cutting; (2) define exact overflow semantics: stale rows always emit and consume count and byte budget, and fresh rows emit only while `shown < SHOW_MESSAGES` and byte budget remains (with underflow-safe arithmetic), tested on a mixed store crossing both count and byte limits on text, `--json`, and `hook claude`; (3) define `inbox_item` ownership (owned `id`, `line`, `json` built only when `l->json`, `when`, `stale`, `held_kind`) with full cleanup on every exit path, single-candidate discard on `S_REFUSED` keeping earlier/later items, and fatal OOM cleanup (CLI exit 3, hook nonblocking); (4) size `SHOW_BYTES` to fit 99 wide rows plus marks, trailer, hook header, and `HOOK_DAMAGE`, derive `TRAILER_RESERVE` from the exact max grouped trailer string with `_Static_assert`, and port the byte-boundary test; (5) keep the urgency passes and `after-urgent-pass` pause in `fill_inbox` while gathering into one list and sorting once, preserving the transient-damage hook test; (6) assert exact `held_jobs`, `held_answers`, `held_notes`, `held`, and `more` on mixed held, empty, and `--all` inboxes while preserving `log --json`; (7) test equal-timestamp tie-breaking by ID across urgencies and newer-overdue-job ahead of older-fresh-note, plus 10-older-items shown and 99-older-items held with `--all` revealing the new answer; (8) extend `DocsMatchProgram` and help tests to assert fresh cap, stale-first/oldest-first order, stale-never-held exception, and grouped trailer.

Filed 2026-12-04 with §31 (same order from Derick). Today `fill_inbox` in `engine/helio.c` walks the store in three urgency passes and `into_inbox` decides each row at once against `SHOW_MESSAGES = 5` and `SHOW_BYTES = 2000` (`engine/helio.c:501`), so the first five items found, oldest first, fill the list and the trailer says only "and N more: helio --all". Wanted: up to 99 fresh rows within `SHOW_BYTES`, every stale row first (oldest first), then every other row oldest first; a stale row is never held (stale rows always emit and consume count and byte budget, and fresh rows emit only while capacity remains); the trailer names what is held by kind ("and 7 more (2 jobs, 5 answers): helio --all"). The hook (`hook` in `engine/helio.c`) and `--json` read the same list, while JSON body truncation keeps its own `JSON_BODY_BYTES = 2000` limit. A 2026-12-04 draft that gathered rows per urgency pass and sorted them before the cap was stopped before review; it is in no commit and is not a base for this section. Mind the hook's cost: 99 rows of about 200 bytes is about 20 KB of context on every prompt; `SHOW_BYTES` rises to fit 99 wide rows plus the full hook envelope and the section measures the real size.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Gather, then order. Done when: `into_inbox` appends each kept row (`inbox_item` with owned `id`, `line`, optional `json`, `when`, `stale`, `held_kind`) across the passes (keeping `after-urgent-pass`), freeing properly on `S_REFUSED` and OOM, and one step orders the list stale first, then oldest first by `message_time`, ties by `id`.
2. Cap and budget. Done when: stale rows always emit (consuming count and bytes with underflow-safe budget math), fresh rows emit up to `SHOW_MESSAGES = 99` and `l->budget` (`SHOW_BYTES` sized for 99 wide rows plus full hook envelope), JSON body cutting uses `JSON_BODY_BYTES = 2000`, and held fresh rows are counted by kind.
3. Trailer and JSON. Done when: the trailer names held jobs, answers and notes with exact `_Static_assert`-checked `TRAILER_RESERVE`, and `--json` gives the same rows, `held`, `held_jobs`, `held_answers`, `held_notes`, and `more`.
4. Docs. Done when: design, README and help describe the order, the cap, the stale exception, and the grouped trailer, verified by `DocsMatchProgram` and help tests.

- [x] Make `into_inbox` in `engine/helio.c` append each kept row (`inbox_item` owning `line`, `json` built only when `l->json`, owned `id`, `message_time`, `stale`, `held_kind`) to a list in `listing` across the existing passes (keeping `after-urgent-pass`), freeing the current candidate on `S_REFUSED` without discarding earlier/later items and freeing all gathered buffers on every exit and OOM path (CLI exits 3 with no partial list, hook stays nonblocking); keep `JSON_BODY_BYTES = 2000` separate from `SHOW_BYTES` for JSON `body_cut`. Done when: existing inbox, transient-damage (`after-urgent-pass`), and JSON body-cut tests pass, and an archived-meanwhile race after an already-gathered row keeps earlier and later live rows. Cheaper substitute: sorting inside each urgency pass only, which keeps a fresh urgent row above a stale ordinary one.
- [x] Order the gathered list in `fill_inbox`: stale before fresh, then oldest first by `message_time`, ties by owned `id`, with an in-engine merge sort (the engine calls no system function, so no `qsort`). Done when: `Messages.test_stale_rows_first_then_oldest_first` sends fixed-clock fresh and stale rows across every kind and urgency including equal-timestamp ties and a newer overdue job ahead of an older fresh note and reads them back in exact ID order. Cheaper substitute: none.
- [x] Set `SHOW_MESSAGES = 99` and raise `SHOW_BYTES` to fit 99 wide rows plus marks, trailer, hook header, and `HOOK_DAMAGE`; emit all stale rows first (consuming count and bytes with underflow-safe budget checks) and emit fresh rows only while `shown < SHOW_MESSAGES` and byte budget remains. Done when: `Messages.test_the_inbox_shows_99_rows` shows 99 of 120 fresh rows with `and 21 more (21 notes): helio --all`, `Messages.test_a_stale_row_is_never_held` shows all 120 stale rows and proves a mixed store whose stale rows exceed both count and byte limits emits all stale rows and zero fresh rows on text, `--json`, and `hook claude`, and the byte-boundary test at `tests/test_helio.py:8357` passes against the updated constants. Cheaper substitute: none.
- [x] Count held fresh rows by kind (`request`/`handoff` as job, `answer` as answer, `headsup`/`finding` as note) and write the trailer `and N more (J jobs, A answers, K notes): helio --all`, naming only kinds with a count, singular for one; derive `TRAILER_RESERVE` from the exact max grouped trailer string with `_Static_assert` alongside the hook notice check. Done when: `Messages.test_the_trailer_names_what_is_held` reads the exact trailer for 1 job held, for 2 answers and 1 note held, and for all three kinds mixed, and `unframe` in `tests/test_helio.py` accepts the new trailer. Cheaper substitute: the old "and N more" line, which hides what kind of work waits.
- [x] Give `--json` the same rows, `held`, `held_jobs`, `held_answers`, `held_notes`, and `more` in `finish` (only when `l->with_held`, preserving `log --json`). Done when: `JsonReading.test_the_inbox_keeps_the_text_rows_held_and_cut_bodies` is updated to the new order, preserves multibyte/stray-continuation `body_cut` at 2,000 bytes, verifies mixed held counts (`held_jobs`, `held_answers`, `held_notes`, sum == `held`, `more`), zeros on empty and `--all` inboxes, and matching text/JSON IDs. Cheaper substitute: none.
- [x] Prove a new answer is never hidden behind ten older unseen items, and that 99 older fresh items hold it with `--all` revealing it. Done when: `Messages.test_a_new_answer_shows_behind_ten_older_unseen_items` lists all 11 with the new one last, and with 99 older fresh rows holds the new answer (`and 1 more (1 answer): helio --all`) while `--all` shows all 100. Cheaper substitute: none.
- [x] Measure the hook's size at 99 wide rows and record it. Done when: the section's commit message names the fixture and exact byte size of a full 99-row hook output and a test asserts all 99 IDs and actual output length `<= SHOW_BYTES`. Cheaper substitute: none.
- [x] Rewrite the order, cap, stale-never-held exception, and grouped trailer in `docs/specs/2026-11-23-heliograph-design.md` (dated note), `README.md` (limits prose and framed inbox example), and the `inbox` help line in `engine/helio.c`. Done when: `DocsMatchProgram` and the help/docs tests pass and assert the fresh cap, stale-first/oldest-first order, stale exception, and grouped trailer while keeping the README walkthrough reproducible. Cheaper substitute: none.
- [x] Commit: `inbox: 99 rows, stale first, then oldest first`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0; `test_stale_rows_first_then_oldest_first` fails with the order step removed and `test_a_stale_row_is_never_held` fails with stale rows held like any other.

> **Verified:** 2026-12-04 | §32 | 121d2308f9b64cb2fdbedb34bb8f73cc5d4c59e1
> **Review:** `docs/reviews/d01-t01-s32.json`

## 33. New inbox installed and proven in every wired project

> **Started:** 2026-12-04T18:33Z

**Corrected 2026-12-04 (plan review, `docs/reviews/01-heliograph/D01-T01-s33.md`):** Folded all six findings: (1) use `HELIO_STORE` (not `HELIOGRAPH_STORE`) for store init, seeding, and hook execution, clear inherited `HELIO_AS`, refuse hooks that redirect `HELIO_STORE`/`--store`, and test through a wrapper with a sentinel store verified untouched; (2) seed older fresh message first, open `--due 0` job second, and newer fresh message third (waiting past the due tick so the job is overdue and strictly newer than the first fresh note), require exit 0 on every seed command, and match the three returned IDs in exact order `[stale, fresh1, fresh2]` with the `stale` marker; (3) read both live manifests before installing, skip any host already verified at the clean candidate so a retry never overwrites `previous.commit` (`a662755532b4a36b4231b87c6e8a8c6e4f3ac673`), and verify both `current.commit` and `previous.commit` afterward alongside `--status` and `helio version`; (4) fail incomplete scans (missing/unreadable requested roots, unreadable/malformed settings, empty inventory), continue scanning all projects after a failure, and explicitly inventory `~/cadence/agents/*` with `cadence inbox --hook` as `deferred-to-s34`; (5) bind the reported version to the actual executable reached by each project's hook, test every configured inbox event (`SessionStart`, `UserPromptSubmit`), reject exit-0 empty output, and test shadow binary, broken second registration, and empty-output masking; (6) write the full rollout table even on failure, keep §33 open until `scripts/wired-projects.py` exits 0, and record candidate SHA, both hosts' `current`/`previous` SHAs, version outputs, and discovery totals in `docs/reviews/01-heliograph/D01-T01-s33-rollout.md`.

**Corrected 2026-12-04 (pre-build fact-check):** (1) `helio version` prints `helio 0.0.0, wiring 2` (not a git commit SHA); the installed commit SHA and rollback readiness (`previous`) are verified by `python3 tools/install.py --status` and `python3 tools/install.py --windows --status`, while `helio version` on both WSL and Windows confirms the new binary responds instead of the old `a662755` refusal (`there is no such command`); (2) `tools/install.py --phase 3` requires Phase 3 closeout (which follows §34 to §41), so §33 installs the §32-stamped `main` commit on WSL and Windows with `python3 tools/install.py` and `python3 tools/install.py --windows`, preserving the previous `a662755` install for `--back`; (3) `~/impossible/OS` and its lane worktrees (`impossible-os-lane-1..3`, `impossible-os-split`) wire `.claude/hooks/heliograph_inbox.py` (which invokes `helio hook claude`), and `~/cadence/agents/*` currently wire `cadence inbox --hook` until §34 switches them back, so `scripts/wired-projects.py` scans both `helio.conf` and `.claude/settings.json` hooks (including `~/cadence/agents/*`), executes each project's configured hook commands against an isolated scratch store (`HELIO_STORE`), and verifies both `helio version` and exact stale-first then oldest-first order.

Filed 2026-12-04 with §31 (Derick: "remember the rollout everywhere"). Every project wires the same program: `helio hook claude` in `.claude/settings.json` (or the Conclave SDK's `command -v helio ... helio hook claude` form, or `OS`'s `.claude/hooks/heliograph_inbox.py`) and a `helio.conf`, with `helio` reached through `~/.local/bin/helio`, which runs `~/impossible/bin/helio` (§15, §17). Measured 2026-12-04: 49 Impossible folders (`44` app/SDK/OS/Plans repos plus `4` OS lane worktrees), 6 in `~/www`, 7 in `~/projects`, 16 in `/mnt/d/GitHub` (including Conclave SDK), and Rizonetech Cadence (`~/cadence`, its own store `~/.local/share/cadence/signals`, 13 agents switching back to `helio hook claude` in §34). The Conclave SDK has no Heliograph kit: its todo kit README only says Heliograph installs its own hook per project, so no kit changes. Installing the tested build once reaches all of them; this section installs it and proves each one reads the new order. Found 2026-12-04 (bug scan): the installed `~/impossible/bin/helio` is a 30 November build (`a662755`), older than `main`; `helio version`, which `main` has, answers "there is no such command", so agents run code the repository no longer has until this section installs.

**Phase:** 3
**Needs:** wsl-windows-interop
**Surface:** no

**Build order:**

1. Install. Done when: `python3 tools/install.py` and `python3 tools/install.py --windows` install the §32-containing commit on WSL and Windows (skipping any host already at that commit so `previous` is never overwritten), both manifests report `current.commit == <candidate>` and `previous.commit == a662755532b4a36b4231b87c6e8a8c6e4f3ac673`, `--status` and `--windows --status` exit 0, and `helio version` on both hosts prints `helio 0.0.0, wiring 2`.
2. Prove each project. Done when: `scripts/wired-projects.py` scans every requested root (failing on missing roots, malformed settings, or empty inventory, and explicitly listing Cadence `cadence inbox --hook` agents as `deferred-to-s34`), seeds `HELIO_STORE` with `[fresh1, stale(--due 0), fresh2]`, runs every configured inbox hook registration (`SessionStart`, `UserPromptSubmit`) with `HELIO_AS` cleared, verifies the actual reached binary's `helio version` and exact `[stale, fresh1, fresh2]` order with `stale` marker, and is covered by `tests/test_wired_projects.py`.
3. Record. Done when: `scripts/wired-projects.py` exits 0 and `docs/reviews/01-heliograph/D01-T01-s33-rollout.md` records the candidate SHA, both hosts' verified `current` and `previous` SHAs, version outputs, discovery totals, and every project's passing row.

- [x] Install the §32-containing commit with `python3 tools/install.py` and `python3 tools/install.py --windows` (checking each manifest first so a retry never overwrites `previous.commit`). Done when: `tools/install.py --status` and `tools/install.py --windows --status` both name that commit with `status: ok`, both manifests preserve `previous.commit == a662755532b4a36b4231b87c6e8a8c6e4f3ac673` for `--back`, and `helio version` on both WSL and Windows prints `helio 0.0.0, wiring 2`. Cheaper substitute: copying the binary by hand, which §17 exists to prevent.
- [x] Write `scripts/wired-projects.py` (with `--roots` support for tests) that finds every folder under `~/impossible`, `~/www`, `~/projects`, `/mnt/d/GitHub` and `~/cadence` (including `~/cadence/agents/*`) with a `helio.conf` or a `.claude/settings.json` hook (`helio hook claude`, `heliograph_inbox.py`, or Cadence's `cadence inbox --hook` reported as `deferred-to-s34`), seeds an isolated `HELIO_STORE` scratch store with older fresh note, overdue `--due 0` job, and newer fresh note for that project's lane, runs every configured inbox event registration with `HELIO_AS` cleared, and verifies both the actual reached `helio` binary's version and exact `[stale, fresh1, fresh2]` order with `stale` marker, plus unit tests in `tests/test_wired_projects.py` (sentinel store untouched, shadow binary, broken second registration, empty exit-0 output, missing root, malformed settings, nested Cadence agents, continue-after-failure). Done when: it prints one line per project and exits non-zero on any failure. Cheaper substitute: checking the binary alone, which misses a project whose hook names another `helio`.
- [x] Run `python3 scripts/wired-projects.py` and record the result (candidate SHA, both hosts' `current`/`previous` SHAs, version outputs, discovery totals, and full project table) in `docs/reviews/01-heliograph/D01-T01-s33-rollout.md`. Done when: `scripts/wired-projects.py` exits 0 with every active wired project passing and Cadence agents explicitly listed as `deferred-to-s34`. Cheaper substitute: none.
- [x] Commit: `install: the new inbox in every wired project`

**Test checkpoint:** `python3 scripts/wired-projects.py` and `python3 -m unittest tests/test_wired_projects.py` exit 0 after the install.

> **Verified:** 2026-12-04 | §33 | a31d518e943af5f46edda7a84ac6546b828f245e
> **Review:** `docs/reviews/d01-t01-s33.json`

## 34. Cadence back on the Heliograph hook

> **Started:** 2026-12-04T19:56Z

**Corrected 2026-12-04 (plan review, `docs/reviews/01-heliograph/D01-T01-s34.md`):** Folded all eight findings: (1) replace removed public `line()` with a private `_wait_line(m)` formatter used only by `wait()` (printing ID, time, sender/recipient, kind/state, stale/NOW markers, and subject) and move the stale-marker test to `wait()` output; (2) parse shown IDs directly from the exact successfully printed `helio` stdout lines (never from a second `pending()` call or slice) and record them for both ordinary `cadence inbox` and `cadence inbox --all`, with tests proving an arrival between reads and a held fresh row are both delivered by the next wait; (3) define and test `cadence inbox` CLI behavior for clean empty (rc 0, empty stdout/stderr), failure/refusal (non-zero, stderr preserved, nothing announced), and partial damage (rc 3, healthy stdout + stderr preserved, only printed IDs announced); (4) document in `rules/platform-claude.md` and `README.md` that native `helio hook claude` does not write Cadence's `--wait` state file (only explicit `cadence inbox` and prior waits record shown IDs), test `hook -> wait -> second wait`, and move the unwritable-state regression to `cli.main(["inbox"])`; (5) test explicit `stale: True` on a future timestamp and `stale: False` on an old timestamp to prove Heliograph's `stale` boolean is honored ahead of the field-absent fallback; (6) align `rules/team.md`, `README.md`, and the real-store lifecycle test with native `helio` behavior (stale rows never held, up to 99 fresh rows, taken jobs stay visible to their taker in `cadence inbox` until `done`/`refuse` while leaving `pending()` for waits, and `cadence show` removes answers/notes); (7) verify all 13 generated Cadence Claude settings against `roster.json` (lane, Cadence store, fixed session, both `helio hook claude` events, and `active --mark session`) and confirm `python3 scripts/wired-projects.py` reports all 13 passing with 0 deferred; (8) include the Cadence commit SHA in the `helio ask cadence/marcus-steyn` review job and read back the returned job ID from `~/.local/share/cadence/signals` to verify sender, recipient, and SHA.

**Corrected 2026-12-04 (pre-build fact-check):** (1) Commit `ae64aa2` in `~/cadence` already updated `rules/team.md`, `rules/platform-claude.md`, and `README.md` to "stale first, then oldest first, up to 99", while `README.md:55` still mentions `cadence inbox --hook`, `tests/test_presence.py:63` and `tests/test_handoff.py:255` still assert `cadence inbox --hook`, and `tests/test_handoff.py:113` still has a "newest first" comment; (2) `helio inbox` (default) displays both open jobs and jobs taken by `me` (hiding a job once `done`/`refuse`, and hiding an answer once `show`n), so `handoff.inbox()` delegates directly to `helio` while `pending()` (used by `cadence inbox --wait`) continues filtering to open jobs and unseen non-jobs and reading Heliograph's own `stale` boolean from `helio --all --json` (falling back to overdue/3-day calculation only when `stale` is absent in a mock), and `_inbox_cli` records exact printed IDs so `cadence inbox --wait` skips what `cadence inbox` already printed; (3) `cadence hand` requires `--from <slug>` from `roster.json`, so to avoid spoofing another Cadence agent's identity, the review job for Marcus Steyn is posted honestly from `impossible/apps` into Cadence's store (`~/.local/share/cadence/signals`) with `helio ask cadence/marcus-steyn ... --as impossible/apps` (and `python3 scripts/wired-projects.py` is re-run afterward to verify all 13 Cadence Claude agents now pass as active `wired=hook` rows with 0 deferred).

Filed 2026-12-04 with §31. While Heliograph's inbox hid new work, Rizonetech Cadence (`~/cadence`, commit `0205a60`, updated in `ae64aa2`) built its own inbox from `helio --all --json` and wired its Claude agents' hook to `cadence inbox --hook` (`cadence/gen.py`, `cadence/handoff.py`, both marked `WORKAROUND: helio lists oldest first, caps at 5, expires nothing (09aa7e)`). Once §33 has installed the new inbox, Cadence goes back to `helio hook claude` and keeps only what is its own: `cadence inbox --wait` printing unhandled work that arrived between two waits (it remembers what it showed in `~/.local/share/cadence/inbox/<slug>.json`), and `cadence show` marking seen through `helio show`. The change is in the Cadence repository and follows its `AGENTS.md`: work on `main`, `bin/cadence gen` regenerates the agents' settings, `.venv/bin/python -m pytest -q` before the commit, and Marcus Steyn reviews it.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Hook. Done when: Cadence's generated Claude settings run `helio hook claude` again (with each agent's roster lane, Cadence store, fixed session, and `active --mark session` verified) and `python3 scripts/wired-projects.py` verifies all 13 Cadence agents as active `ok` rows with 0 deferred.
2. Inbox. Done when: `cadence inbox` prints `helio` inbox output directly (propagating clean empty, failure/refusal, and partial-damage exit 3 + stderr cleanly, and recording exact printed IDs for `--wait`), and `render`, `line`, `hook`, `hook_view`, and `--hook` with their `WORKAROUND` comments are gone.
3. Wait. Done when: `cadence inbox --wait` formats new rows with `_wait_line`, honors Heliograph's `stale` boolean from `helio --all --json` (with fallback for minimal mocks), delivers arrivals between reads and held fresh rows, and passes the between-waits negative control.

- [x] Put `helio hook claude` back in `render_claude_settings` of `~/cadence/cadence/gen.py`, drop its `WORKAROUND` comment and run `bin/cadence gen`. Done when: `tests/test_gen.py::test_claude_agents_get_heliograph_hook`, `tests/test_presence.py::test_generated_settings_record_his_prompts`, and `tests/test_handoff.py` assert `helio hook claude` plus each Claude agent's roster lane, store, fixed session, and `active --mark session`, and every `agents/*/.claude/settings.json` names `helio hook claude`. Cheaper substitute: none.
- [x] Make `inbox` in `~/cadence/cadence/handoff.py` delegate directly to `helio` (handling clean empty, refusal/failure, and partial-damage exit 3 + stderr, and recording exact printed IDs from stdout for both default and `--all` without a second read), and remove `render`, `line`, `hook`, `hook_view`, and the `--hook` option with their `WORKAROUND` comments. Done when: `cadence inbox` matches `helio inbox` on stdout/stderr/exit contract, unwritable state is tested on `cli.main(["inbox"])`, arrivals between reads and held fresh rows are delivered by `--wait`, and no `WORKAROUND: helio lists oldest first` remains in `~/cadence`. Cheaper substitute: none.
- [x] Keep `wait`, `pending`, `announced` and `announce` in `~/cadence/cadence/handoff.py` with private `_wait_line`, honoring Heliograph's `stale` boolean from `helio --all --json` (verified with opposite-timestamp `stale: True`/`stale: False` rows plus a field-absent fallback case), and keep `tests/test_handoff.py::test_answer_between_two_waits_is_reported_at_the_next_wait` plus a `hook -> wait -> second wait` test. Done when: the Cadence suite passes and the between-waits test fails with `wait` taking a fresh baseline instead of the remembered list. Cheaper substitute: none.
- [x] Update `~/cadence/rules/team.md`, `~/cadence/rules/platform-claude.md`, `~/cadence/README.md`, and `~/cadence/tests/test_handoff.py` to match native `helio` (stale rows never held, up to 99 fresh rows, taken jobs visible to taker until `done`/`refuse` while leaving `pending()`, native `helio hook claude` not writing `--wait` state, zero "newest first" or `cadence inbox --hook`), then regenerate with `bin/cadence gen`. Done when: `bin/cadence gen --check` exits 0 and generated instructions match. Cheaper substitute: none.
- [x] Commit in `~/cadence`: `inbox: back on helio hook claude (Heliograph D01 T01 §32)`, post a review job naming that commit SHA to `cadence/marcus-steyn` in `~/.local/share/cadence/signals` from `impossible/apps` (`helio ask`), read back the returned job ID to verify sender, recipient, and SHA, and verify `python3 scripts/wired-projects.py` exits 0 with all 13 Cadence agents passing and 0 deferred. Done when: `git -C ~/cadence log --oneline -1` shows the commit, the read-back job matches, and all 13 Cadence agents pass `wired-projects.py`.
- [x] Commit: `todo: Cadence back on the Heliograph hook`

**Test checkpoint:** `cd ~/cadence && .venv/bin/python -m pytest -q` exits 0 on the Cadence commit, and `python3 scripts/wired-projects.py` exits 0 with all 13 Cadence agents passing and 0 deferred.

> **Verified:** 2026-12-04 | §34 | 7a725d442e2079b6a30ad8a712a4a0bf4e9f37a5
> **Review:** `docs/reviews/d01-t01-s34.json`

## 35. Secret marks matched only at a word start

> **Started:** 2026-12-04T20:31Z

Found 2026-12-04 in a bug scan for Derick (reproduced in a scratch store). `secret` in `engine/store.c` (lines 568 to 585) looks for each mark (`sk-`, `ops_`, `AKIA`, `ghp_` and the rest) at every position, so a mark inside a word counts: `task-management-system-for-everyone` (subject, `store_post`, `store.c:706`) and the done note `finished: ask-the-user-for-confirmation-before-deploy` (`store.c:830`) are refused with "this looks like it contains a secret" / "the note looks like it contains a secret". Words ending in `sk-` (task, ask, disk, risk, desk, mask) are common in subjects, notes and path slugs; `other_lane` in `engine/watch.c` (lines 292 to 325) posts overlap heads-ups through `store_post` and hits the same check.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Match at a word start. Done when: a mark counts only at the start of the text or after a character that is not a letter, digit, `_` or `-`.
2. Prove both ways. Done when: real-looking keys are still refused and the reported words pass.

- [x] In `secret` of `engine/store.c`, skip a mark whose preceding character is a letter, digit, `_` or `-` (the `-----BEGIN ` mark keeps its own rule). Done when: `Messages.test_words_ending_in_sk_are_not_secrets` sends the subject `task-management-system-for-everyone`, the done note `finished: ask-the-user-for-confirmation-before-deploy`, and subjects with `A`, `7`, `_`, and `-` immediately before `sk-` plus 24 tail characters with exit 0, and refuses a subject containing an embedded lookalike followed by a standalone key with exit 2. Cheaper substitute: shortening the mark list, which lets real keys through.
- [x] Keep every real-key case refused. Done when: `Messages.test_keys_are_still_refused` refuses `sk-` + 24 characters, `ghp_` + 30, `AKIA` + 16 at the start of a subject, after a space, after `=` and after `:`, refuses a PEM private key after a space, after `=`, after `:`, embedded after a word char (`key-----BEGIN PRIVATE KEY-----`), and at offset 0 of a body (and at offset 0 of a subject directly through `store_post`, with the CLI parser's leading-`--` option refusal asserted separately), each with exit 2 and the exact expected refusal message. Cheaper substitute: none.
- [x] Prove `helio working` with a path slug ending in `sk-` posts its overlap heads-up. Done when: `Watching.test_an_overlap_on_a_risk_path_is_sent` passes. Cheaper substitute: none.
- [x] Commit: `store: secret marks only at a word start`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and `test_words_ending_in_sk_are_not_secrets` fails with the word-start check removed.

> **Verified:** 2026-12-04 | §35 | 3097545651a02f577618035feb94d3082171472c
> **Review:** `docs/reviews/d01-t01-s35.json`

## 36. Daily archive that says why it failed

> **Started:** 2026-12-04T21:26Z

Found 2026-12-04 in a bug scan for Derick (reproduced with one bad `.post` file). The first inbox of the day runs `archive_daily`; on failure `engine/helio.c` (lines 1858 to 1865) frees the report `drep` unread and prints only "helio: daily archive failed", and the inbox exits 3. One damaged old message makes every first inbox of the day exit 3 with no cause. §7 keeps foreign ids off stderr, so the reason must name the cause without another project's ids.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Say the cause. Done when: the failure line names the kind of failure (damaged message, held folder, write error, unreadable archive metadata, out of memory) via an allocation-independent `archive_fail_kind` and points at `helio archive` and `helio check` for the detail, with no foreign ids.

- [x] Carry an allocation-independent `archive_fail_kind` out of `archive_daily` / `archive_store` in `engine/archive.c` and map it in `engine/helio.c` to one fixed, ID-free line naming the failure kind and both `helio archive` and `helio check`, keeping §7's rule that no other project's id reaches stderr; for a hold observed during the daily archive call itself, emit one held line carrying `FOLDER_HELD` and both recovery commands. Done when: `Archive.test_the_daily_archive_says_why_it_failed` covers a damaged foreign `.post`, a lone archive write error (after `helio summary`), an unreadable metadata marker, an allocation failure (OOM), and a held archive folder, reading the exact failure kind, `helio archive`, `helio check`, and no foreign id on stderr. Cheaper substitute: printing the whole report, which leaks other projects' ids.
- [x] Give the same reason in `--json` (`problems`, emitted even when the daily archive failure is the lone error, while preserving `error == FOLDER_HELD` on a held folder). Done when: the same test reads it from `problems` in the JSON reply for every failure kind including a lone write failure on an otherwise healthy inbox. Cheaper substitute: none.
- [x] Commit: `archive: the daily archive says why it failed`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0.

> **Verified:** 2026-12-05 | §36 | 780cf53460cad9b8a31adefe8ce9030eb22c01f8
> **Review:** `docs/reviews/d01-t01-s36.json`

## 37. Daily archive slot given back after a failure

> **Started:** 2026-12-05T03:31Z

**Corrected 2026-12-05:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-05T00:41Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s37-chain2.md`. Clarified the UTC-midnight rollover boundary (neither Win32 `MoveFileExW` nor POSIX `rename` supports a kernel deadline-gated rename syscall, so the 2-instruction user-space-to-syscall preemption window is an OS boundary rather than a software defect; user-space checks `day_end` before claim, before unlink, and before every `rename`/`MoveFileExW` attempt and retry via `p_claim_remove` returning `P_EXPIRED`, plus yesterday's incomplete-slot spillover reserve keeps `daily_budget` in `[190..200]` without multi-day accumulation) and switched `.archived` publication to a kernel-atomic monotonic `summary/<day>.closing.<gen>` / `.closing.<gen>.void` + `p_move_excl` barrier with universal `p_sync(.archived)` checks.

**Corrected 2026-12-05:** re-planned with `todo-graph.py replan`; the build first began at 2026-12-04T23:37Z; its review chain is kept as `docs/reviews/01-heliograph/D01-T01-s37-chain1.md`. Simplified to single-owner exclusive slots without peer reclamation (peers never delete or reclaim another owner's expired slot, eliminating ABA/fence-vs-rename contradictions while preserving both the 200-job ceiling and automatic zero-spend slot return).

Found 2026-12-04 in a bug scan for Derick (reproduced: three inbox calls left `slot.0`, `slot.1` and `slot.2`). `archive_daily` in `engine/archive.c` (about lines 1630 to 1660) gives a claimed slot back only on a hold failure; a damaged result keeps the slot with no `.done` and stops, so each failing first inbox burns one of the ten 20-job slots and the day's 200-job budget is gone after ten calls. A batch can also run past the 60-second slot staleness (see §38), so a peer may publish `.archived` early (suspected). **Corrected 2026-12-05:** after §36, the daily slot claim, release, and 60-second staleness logic lives in `archive_daily_ex` at `engine/archive.c`.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Give back only unspent failed slots, never reclaiming another owner's slot, and honor UTC midnight and same-day upgrades. Done when: a claimed `.slot.<k>` (`<now>\n`, exclusive `p_create_excl`) sets `ctl.spent = true` in memory immediately before attempting any live-post unlink (`remove_post_exclusive`), restores `ctl.spent = was_spent` when `remove_post_exclusive` returns `P_MISSING` (peer won the unlink) or `P_EXPIRED` (deadline reached before rename), stops the batch and charges the removal on any ambiguous unlink failure (`P_FAILED`/`P_UNFLUSHED`), removes `.slot.<k>` on `S_DAMAGED`, `P_UNFLUSHED` claim, final-heartbeat failure, or `.done.<k>` write failure only when `!ctl.spent` (removing `.done.<k>` first if `P_UNFLUSHED` and only releasing `.slot.<k>` if `.done.<k>` is gone, surfacing `p_remove` failure via `set_fail_kind_cleanup`), checks `min(day_end, last_beat + 60s)` before claim, before unlink (`slot_ctl_before_unlink`), and before every `rename`/`MoveFileExW` attempt and retry (`p_claim_remove` returning `P_EXPIRED`), reserves 1 post per incomplete yesterday slot (`daily_budget` in `[190..200]` without multi-day accumulation; arbitrary multi-day OS kernel preemption strictly between user-space `p_now()` and the `rename`/`MoveFileExW` syscall is an OS boundary outside user-space control), honors legacy `.claiming`, `<ts> 0\n`/`<ts> 1\n`, and pre-existing voided generations read-only, verifies `.archived` durability via `p_sync` on every observation path (rolling back `.archived` on `P_UNFLUSHED` when writable and surfacing write/sync errors if rollback fails), and enforces the 200-post UTC-day ceiling across all normal, failing, concurrent, and single-midnight-rollover runs.
2. Refresh live slots (including during directory enumeration), fence expired owners against `.archived`, and publish `.archived` through a kernel-atomic monotonic `.closing.<gen>` barrier. Done when: `slot_ctl_beat` atomically refreshes `.slot.<k>` (`<now>\n`) every 15 seconds while the batch runs (including inside `gather_batch` enumeration callbacks), stops before any further unlink, tail-sweep removal, or `.done.<k>` write if `after - prev_beat >= 60s`, `now >= day_end`, `summary/<day>.archived` already exists (synced via `p_sync`), or renewal write fails, and `.archived` publication acquires monotonic `summary/<day>.closing.<gen>` (where `closing_probe` always unlinks any surviving `.closing.<gen>` before skipping a `.closing.<gen>.void` generation, revoking the old publisher's `p_move_excl` before any claimant is admitted), verifies all 10 slots `[start_slot..10)` (including pre-existing active generations) even when `exhausted` is true, and publishes via `p_move_excl(closing.<gen>, .archived)` while claimants check `.closing.<gen>` then `.archived` in reverse order after `p_create_excl`.

- [x] In `archive_daily_ex`, `archive_store_ex` (`engine/archive.c`), and `p_claim_remove` (`engine/plat.h`, `src/plat_linux.c`, `src/plat_windows.c`), keep `.slot.<k>` (`<now>\n`, strict overflow-checked `parse_slot_file` accepting `<ts>\n` and `<ts> 0|1\n`) exclusive with no peer reclamation, clean up `.slot.<k>` on `P_UNFLUSHED` initial claim, set `ctl.spent = true` immediately before any `remove_post_exclusive` call and restore `was_spent` on `P_MISSING` or `P_EXPIRED` (charging and stopping the batch on ambiguous unlink failure), remove `.slot.<k>` on `S_DAMAGED`, final-heartbeat failure, or `.done.<k>` failure only when `!ctl.spent` (removing `.done.<k>` first on `P_UNFLUSHED` before releasing `.slot.<k>`, surfacing `p_remove` failure via `set_fail_kind_cleanup`), check `min(day_end, last_beat + 60s)` before claim, before unlink, and before every `rename`/`MoveFileExW` attempt and retry (`P_EXPIRED`), reserve 1 post per incomplete yesterday slot (`daily_budget` in `[190..200]`, with OS kernel preemption between `p_now()` and `rename`/`MoveFileExW` documented as an OS boundary), verify `.archived` durability via `p_sync` on every observation path (rolling back `.archived` on `P_UNFLUSHED` when writable and failing on persistent sync error if rollback fails), and honor pre-existing `.claiming` and voided generations read-only. Done when: `Archive.test_a_failed_daily_slot_is_given_back` verifies (a) three failing inboxes on a damaged message each emit the diagnostic and leave no `.slot.*`, `.done.0`, or `.archived`, and same-day repair reuses `slot.0`, archives an eligible post, and writes readable `.done.0`; (b) repeated same-day retries over >200 eligible posts plus a damaged post sorted first (and an ambiguous unlink failure) never exceed 200 distinct IDs removed from `messages/`, and a peer-removed `P_MISSING` post followed by a damaged post restores `was_spent` and returns `slot.0`; (c) injected `p_remove` failure surfaces `write error` and remaining slots continue cleanly; (d) `.done` write failure, zero-spend `P_UNFLUSHED` initial claim, zero-spend `P_UNFLUSHED` `.done`, spent `P_UNFLUSHED` `.done`, and surviving `.archived` under flush failure preserve spent slots, recover unspent slots without orphaned `.done`, and never return false `S_OK`; (e) UTC midnight rollover stops before unlink (`before-remove-post`) and on entry to `p_claim_remove` (`before-claim-remove` returning `P_EXPIRED`), and yesterday-only incomplete-slot reserve deducts 1 post per incomplete yesterday slot without accumulating older days; and (f) old-format `<ts> 1\n` and pre-existing live `.slot.0.1` (with `.debit.0 == void\n`) are honored read-only. Cheaper substitute: unconditionally deleting `.slot.<k>` on `S_DAMAGED`, which double-spends the 200-job daily allowance.
- [x] Pass `archive_slot_ctl` from `archive_daily_ex` into `archive_store_ex`, `gather_batch`, and `sweep_item_tail` so `slot_ctl_beat` atomically refreshes `summary/<YYYY-MM-DD>.slot.<k>` via `p_write(..., true, ...)` whenever `p_now()` advances at least 15 seconds (including during directory enumeration), aborts the batch on renewal failure (`S_DAMAGED`) or lease/day/marker stop (`after - prev_beat >= 60s`, `now >= day_end`, or `summary/<day>.archived` present and synced, checked before every unlink, tail-sweep removal, and `.done.<k>` write, releasing an unspent slot on final-heartbeat failure or pre-`.archived` expiry), and publish `.archived` via monotonic `summary/<day>.closing.<gen>` (where `closing_probe` always unlinks any surviving `.closing.<gen>` before advancing past `.closing.<gen>.void`, revoking any suspended publisher's `p_move_excl` before admitting a claimant) and kernel-atomic `p_move_excl(closing.<gen>, .archived)` after scanning all 10 slots `[start_slot..10)` (with claimants checking `.closing.<gen>` then `.archived` in reverse order after `p_create_excl`); keep `--now-step` chained to `--pause-cli` in `tests/racer.c`. Done when: `Archive.test_a_long_batch_keeps_its_slot` proves (a) a progressing batch past 60s renews its `.slot.9` timestamp on disk (compared against its exact `after-slot-claim` timestamp) and prevents a peer (with `slot.0..8` done) from publishing `.archived` early while allowing publication at the exact 60s boundary for a terminated owner; (b) a live owner paused mid-batch (`before-remove-post`, `after-remove-post`, `before-remove-link`, `during-slot-beat` crossing `prev_beat + 60s`, and when a peer publishes `.archived` before the next check) stops without further mutations; (c) an `exhausted` peer with a free slot does not publish `.archived` while another owner is paused before its tail sweep; (d) injected heartbeat failure (before debit, after debit, and on final heartbeat of an empty store) aborts with exit 3 (`write error`), releasing an unspent slot and preserving a spent slot; and (e) a fresh `.closing.0` barrier blocks claimants without stranding slots, a stale `>= 60s` `.closing.0` is automatically retired via `.closing.0.void` + unlink (even if `.closing.0.void` already exists while `.closing.0` survives), and the next ordinary inbox recovers and publishes `.archived` via `.closing.1`. Cheaper substitute: raising the 60 seconds, which only moves the race.
- [x] Commit: `archive: a failed daily slot is given back`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0.

> **Verified:** 2026-12-05 | §37 | 095406b8fd035c95d059147bc0fcb285002e125b
> **Review:** `docs/reviews/d01-t01-s37.json`

## 38. Archive batches read in time linear in the store

> **Started:** 2026-12-05T05:40Z

**Corrected 2026-12-05:** Incorporated all seven Plan review findings (`docs/reviews/01-heliograph/D01-T01-s38.md`): (1) Single-pass `dir_snap` (in-engine flat string arena + `size_t *offs` sorted by `(id, ev)` with in-engine heapsort, no `qsort`) groups each ID's `.post`, `.link.*`, `.seen.*`, `.landed.*`, and `.post.*.part` contiguously before slicing into bounded `batch_cap` (2048, or `archive_batch_size` under `HELIO_TEST_HOOKS`) batches, sweeping known tails per batch and reconciling late post-snapshot marks in one end-of-run `p_list(msg_dir)` matched by binary search on sorted moved IDs; tested with interleaved filenames across a forced small `--batch-size` boundary plus a racing late `.seen.*` mark with full read-back and live cleanup verification. (2) Keep the existing `p_list`/`arch_list` platform boundary (which already distinguishes exhaustion `P_OK` from read error `P_FAILED` and closes directory handles on every exit in `src/plat_linux.c:373` and `src/plat_windows.c:649`), propagating any `p_list` failure (initial or final late-tail scan) as `S_DAMAGED` (exit 3 on manual archive; preserving `§37` slot accounting and leaving `.archived` unpublished on daily archive so a retry finishes), tested via injected post-batch `--fail-list-after-cli`. (3) Apply the same single-pass `dir_snap` + in-engine heapsort + bounded `batch_cap` cursor to `archive_check` (`engine/archive.c:3604`, `3624`) and `archive_every` (`engine/archive.c:3356`, `3373`), testing a multi-batch archive month with a damaged chain in the last batch and asserting bounded enumeration work plus the damage diagnostic. (4) Eliminate per-broadcast `relist_live_marks` (`engine/archive.c:1108`) and `archived_marks` (`engine/archive.c:946`) inside `last_decision` (`engine/archive.c:1130`) by starting from `first` and using direct O(1) `p_read`/`arch_read` probes for any uncovered lane's bare and session seen marks, including `/all` broadcasts in the work-bound test while preserving refusal to unlink when the audience grows. (5) Share one lazily built `dir_snap` + advancing cursor across all slots of a single `archive_daily_ex` invocation (plus one end-of-invocation late-tail `p_list`), preserving `§37` heartbeat renewal (`slot_ctl_beat` during snapshot listing and cursor walk) and the 200-job daily ceiling, and test bounded traversal across multiple slots past ineligible messages. (6) Unify the timing criterion (`<= 2.5x` wall time and `<= 2.1x` directory entries for 40,000 vs 20,000 valid store files with proportionally scaled eligible backlogs of 20 vs 40 moved messages, timing `helio archive` alone and asserting exit 0 and exact eligible IDs moved) and add a deterministic directory-entry counter (`--count-list-cli` in `tests/racer.c`) proving bounded linear enumeration across `archive`, daily `inbox`, `/all` broadcasts, and `check`. (7) Updated source coordinates (`engine/archive.c:846`, `873`, `1833`, `3604`, `3624`, `1108`, `946`).

Found 2026-12-04 in a bug scan for Derick (measured: 20,000 files 3.3 s, 40,000 files 12.7 s). Each 2048-id batch of `helio archive` re-lists the whole `messages/` folder, and `gather_batch` in `engine/archive.c` (lines 846 to 885, max-scan at 873, loop at 1833) checks every name against the batch with a linear `list_contains` and a max-scan, so the time grows with the square of the store; a store at its 250,000-name admission limit would take minutes. `archive_daily`, `last_decision` on broadcasts (lines 1108 and 946), `archive_every`, and `archive_check` (lines 3604 and 3624) pay the same scan.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Single-pass sorted snapshot and bounded-batch cursor for `archive_store_ex`, `archive_daily_ex`, `archive_check`, and `archive_every`, plus direct O(1) broadcast mark probes in `last_decision`. Done when: `helio archive`, daily `helio inbox` across slots, `helio check`, and `helio log --all` each list a directory once into an in-engine heapsorted `dir_snap` (no `qsort`), walk it in bounded `batch_cap` batches with one end-of-run late-tail `p_list` matched by binary search, propagate any `p_list` failure cleanly, and probe uncovered broadcast lanes without per-broadcast directory scans.
2. Measure and bound enumeration work deterministically. Done when: `Archive.test_archive_time_grows_linearly` verifies exit 0, exact moved IDs, `<= 2.5x` wall time, and `<= 2.1x` directory-entry visits for 40,000 vs 20,000 valid store files (mixing ineligible messages that force full 10-batch and 20-batch scans with eligible messages that move without `fsync` masking traversal), and deterministic `--count-list-cli` entry bounds pass for multi-batch `archive`, multi-slot daily `inbox`, `/all` broadcasts, and multi-batch `check` (plus post-batch `p_list` failure and interleaved/late-mark regressions).

- [x] Replace `list_contains`, `gather_batch`, `gather_arch_post_batch`, and `gather_arch_check_batch` in `engine/archive.c` with an in-engine heapsorted `dir_snap` (no `qsort`) + bounded `batch_cap` cursor + single end-of-run late-tail `p_list` with binary search, share one `dir_snap` + cursor across slots in `archive_daily_ex`, and replace per-broadcast `relist_live_marks`/`archived_marks` in `last_decision` with direct O(1) `p_read`/`arch_read` probes, keeping the bounded batch of §2 and `§37` slot/heartbeat/error invariants. Done when: existing archive tests pass unchanged, plus targeted regressions verify (a) interleaved filenames across a forced small `--batch-size` boundary and a racing late `.seen.*` mark read back cleanly with live cleanup, (b) injected post-batch `p_list` failure (`--fail-list-after-cli`) exits 3 on manual archive and preserves `§37` slot accounting without publishing `.archived` on daily archive while a clean retry finishes, (c) multi-batch `helio check` detects a damaged chain in the last batch with bounded `arch_list` entries, (d) `/all` broadcasts stay bounded and still refuse to unlink when the audience grows, and (e) multi-slot daily `inbox` past ineligible messages stays bounded across slots with `§37` heartbeat renewal and the 200-job ceiling. Cheaper substitute: a larger batch, which keeps the square growth.
- [x] Add timing and deterministic enumeration-bound tests in `tests/test_helio.py` (with `--count-list-cli` and `--fail-list-after-cli` in `tests/racer.c`, `src/plat_linux.c`, `src/plat_windows.c`). Done when: `Archive.test_archive_time_grows_linearly` times `helio archive` alone on 20,000 and 40,000 valid store files in scratch stores (forcing full 10-batch and 20-batch scans and moving eligible messages placed at the end), verifies exit 0 and exact eligible IDs moved in both, and finds the second run at most 2.5 times the first in wall time and at most 2.1 times in directory entries visited, while deterministic `--count-list-cli` bounds verify linear directory-entry visits across multi-batch `archive`, multi-slot daily `inbox`, `/all` broadcasts, and multi-batch `check`. Cheaper substitute: none.
- [x] Commit: `archive: batches read in linear time`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0.

> **Verified:** 2026-12-05 | §38 | 6d3bd4070537afb3f14f1f0540e8957df6bebe87
> **Review:** `docs/reviews/d01-t01-s38.json`

## 39. Sending refusals that say what is wrong

> **Started:** 2026-12-05T09:21Z

Found 2026-12-04 in a bug scan for Derick (each reproduced). Three refusals mislead the sender: `--due` checks `minutes > 1000000` before adding the digit (`engine/helio.c:1434-1440`), so `--due 9999999` is accepted and `--due 99999999` is refused with "--due is a number of minutes", which is untrue; a subject that starts with `--` (for example `---`) is read as an option (`starts(args[i], "--")`, `engine/helio.c:261`) and refused with "there is no such option", with no `--` to end the options (and pre-scans `json_flag` at `1987` and `command_word` at `2000` also need to handle `--`, while preserving `--` as data when consumed as a valued option's argument); and the subject, about, and body byte limits (`len(m->subject) > 120 || len(m->about) > 1000 || len(m->body) > MOST_BODY` at `engine/store.c:729`, plus `p_input(MOST_BODY)` at `engine/helio.c:1432`) share the generic "the message is too long", so a 61-character `é` subject does not tell the sender which limit it crossed.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. `--due`. Done when: the limit is checked after each digit without `uint64_t` overflow (while still checking every character is a digit) and the refusal names the limit.
2. `--`. Done when: `--` ends the options in `parse`, `json_flag`, and `command_word` (selecting the immediate post-`--` word as command word while still letting valued options consume `--` as their value), so a later word starting with `--` (including `---` or `--json`) is positional, and a standalone `--` entry is documented in `helio help`, `README.md`, and `docs/specs/2026-11-23-heliograph-design.md`.
3. Subject, about, and body byte limits. Done when: `engine/store.c:729` and `engine/helio.c:1432` name the exact field and byte limit ("the subject is over 120 bytes", "the --about list is over 1000 bytes", "the body is over 16384 bytes"), exact-boundary values succeed and round-trip intact, and stdin read failures still return exit 3.

- [x] In `engine/helio.c`, track `due_flag`, check every character of `--due` is a digit (refusing empty `--due ""` and any non-digit such as `--due 1x` or `--due 99999999x` with "--due is a number of minutes"), check the `1000000` cap after adding each digit without `uint64_t` overflow, and refuse over the limit with "--due is at most 1000000 minutes". Done when: `Jobs.test_due_has_one_limit` verifies `--due 1000000` at a fixed clock stores a deadline exactly 1,000,000 minutes later on `show --json`, refuses `--due 1000001`, `--due 9999999`, `--due 99999999`, and `--due 18446744073709551616` (uint64 wrap-to-zero) with exit 2 and "--due is at most 1000000 minutes", refuses `--due 1x`, `--due 99999999x`, and `--due ""` with exit 2 and "--due is a number of minutes", confirms no ID is printed and store message IDs are unchanged after every refusal, and verifies `--json` refusal shape (`error` and `code == 2`). Cheaper substitute: none.
- [x] Accept `--` as the end of options in `parse`, `json_flag`, and `command_word` of `engine/helio.c` (preserving `--` as an option value when a valued option precedes it), and list a standalone `--` entry in `helio help`, `README.md`, and `docs/specs/2026-11-23-heliograph-design.md`. Done when: `Messages.test_a_subject_after_double_dash_may_start_with_dashes` passes `--store` and `--as` before `--` with a nonempty stdin body, sends `ask os/apps -- "---"` and `ask os/apps -- "--json"` with exit 0 and reads back literal subjects `---` and `--json` via `show`, verifies `--key --` consumes `--` as the key value without ending options, verifies `helio --json -- check extra` returns exit 2 with `ok: false` and the arity problem while `helio --json -- --unknown check` does not misidentify `check`, and `DocsMatchProgram` asserts a standalone `--` end-of-options entry in `help`, `README.md`, and `design`. Cheaper substitute: none.
- [x] Refuse a long subject in `engine/store.c` with "the subject is over 120 bytes", a long `--about` list with "the --about list is over 1000 bytes", and an over-limit body in both `engine/store.c` and `engine/helio.c` with "the body is over 16384 bytes" (preserving exit 3 and "the message cannot be read from standard input" for stdin read failures). Done when: `Messages.test_a_long_subject_names_its_limit` verifies exit 2, exact diagnostic, no ID printed, unchanged store message IDs, and `--json` error/`code == 2` for a 61-character `é` subject (122 bytes), a 1001-byte `--about`, and a 16385-byte CLI stdin body; verifies direct `store_post` via `racer` returns `S_REFUSED` with "the body is over 16384 bytes" for a 16385-byte body; verifies an exact-boundary message (60 `é` subject = 120 bytes, 1000-byte `--about`, 16384-byte body) succeeds with exit 0 and reads back intact on `show --json`; and verifies a stdin read failure retains exit 3 and its read-error diagnostic. Cheaper substitute: none.
- [x] Commit: `send: refusals that say what is wrong`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0.

> **Verified:** 2026-12-05 | §39 | ae2718faaaf94f18a4ee026e471d3e4ba6695db1
> **Review:** `docs/reviews/d01-t01-s39.json`

## 40. Message times that are real calendar dates

> **Started:** 2026-12-05T09:49Z

Found 2026-12-04 in a bug scan for Derick (low impact: only `helio` writes these files). `read_time` in `engine/base.c` accepts any day up to 31 in any month and seconds up to 60 (even though `add_time` at `engine/base.c:72` emits seconds `00..59`), so `2026-02-31T00:00:00Z` reads as 3 March and `23:59:60Z` rolls into the next minute. It validates message times and job steps in `store_parse_post` and `store_apply_step`, and `helio check` should call such a file damaged.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Check the day against its month and cap seconds at `59`. Done when: `read_time` refuses any day past the month's Gregorian length (including 30/31-day months and 4/100/400 leap-year rules) and refuses second `60`, while accepting valid month ends, leap days, and `23:59:59Z`.

- [x] Check the day against the Gregorian month length (February 29 only when `y % 4 == 0 && (y % 100 != 0 || y % 400 == 0)`) and require seconds `00..59` (`part[5] > 59`) in `read_time` of `engine/base.c`. Done when: `Damage.test_an_impossible_date_is_damage` starts from a clean store (`helio check` exit 0), mutates only the `time:` line of a `.post` and checks that impossible dates (`2026-02-31T00:00:00Z`, `2026-02-29T00:00:00Z`, `2100-02-29T00:00:00Z`, `2026-04-31T00:00:00Z`, `2026-01-31T23:59:60Z`) each cause `helio check` to exit 3 and name that message ID while valid boundary dates (`2028-02-29T00:00:00Z`, `2000-02-29T23:59:59Z`, `2026-04-30T23:59:59Z`, `2026-01-31T23:59:59Z`) each pass `helio check` (exit 0) and read cleanly via `helio show`, and does the same isolated timestamp-mutation round-trip on a taken job's `.link.0000` (failing with exit 3 naming the job ID on `2026-02-29T00:00:00Z` and `2026-01-31T23:59:60Z`, and passing cleanly when restored). Cheaper substitute: none.
- [x] Commit: `base: message times are real calendar dates`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0.

> **Verified:** 2026-12-05 | §40 | 23632a963456046194816399f6ec76d1c3b30791
> **Review:** `docs/reviews/d01-t01-s40.json`

## 41. Session-variable README note and legacy inference docs

> **Started:** 2026-12-05T10:07Z

Filed 2026-12-04 from Reconciliation 3 of `§30` (`docs/reviews/01-heliograph/D01-T01-s30.md`, P3 findings 2, 3, and 6): (1) `README.md` rows 62 and 138 stay within the 120-character table-row cap (completing the `§30` README documentation in prose without retroactively editing stamped `§30`), so a prose note directly below the command table should state all three integration variables (`CODEX_THREAD_ID`, `ANTIGRAVITY_CONVERSATION_ID`, `CLAUDE_CODE_SESSION_ID`), the single-source condition (only when neither `--session` nor `HELIO_SESSION` is set and exactly one nonempty integration variable supplies the session ID), both explicit naming paths (`helio hello` and `helio hook claude`), and explicit-outranks-inferred precedence across repositories for the same session, with tightened test assertions covering help precedence direction and the README prose paragraph; (2) document the legacy `agent-found: yes` zero-time translation limit in `engine/place.c` (un-shipped intermediate format overwrote `agent-time` on refresh, so the original inference time cannot be recovered and translating it to zero can let another repository's inferred agent win).

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Document the full rule in README prose and tighten test assertions. Done when: the first prose paragraph directly below the command table in `README.md` names all three integration variables with their agent mappings, the single-source condition (`--session`/`HELIO_SESSION` absent and exactly one nonempty integration variable), both explicit naming paths, and explicit-outranks-inferred precedence across repositories while keeping table rows within 120 characters, and `tests/test_helio.py` asserts both the help precedence direction and all clauses in that specific README paragraph.
2. Document the legacy `agent-found: yes` translation limit in `engine/place.c`. Done when: `place_parse_session` carries a concise comment explaining why `agent-found: yes` translates with `found_agent_when = 0`, that the original inference time cannot be recovered, and that translating it to zero can let another repository's inferred agent win.

- [x] Add a one-line prose note directly below the command table in `README.md` naming `CODEX_THREAD_ID` (`codex`), `ANTIGRAVITY_CONVERSATION_ID` (`antigravity`), `CLAUDE_CODE_SESSION_ID` (`claude`), the single-source condition (when neither `--session` nor `HELIO_SESSION` is set and only one nonempty integration variable is set), both explicit naming paths (`helio hello` and `helio hook claude`), and explicit-outranks-inferred precedence for the same session across repositories, while keeping rows 62 and 138 within 120 characters. Done when: `Sessions.test_help_and_readme_name_agent_found_from_session_variable` asserts the rendered `helio help` precedence direction (`like hook claude, outranks CODEX_THREAD_ID, ANTIGRAVITY_CONVERSATION_ID, CLAUDE_CODE_SESSION_ID`), extracts the first prose paragraph directly after the command table in `README.md` and asserts both commands, all three variable-to-agent mappings, the single-source condition, and explicit-outranks-inferred precedence across repositories within that paragraph, and asserts both table rows `<= 120` chars. Cheaper substitute: widening table rows past 120 characters.
- [x] Add a concise comment at the `legacy_agent_found` translation in `place_parse_session` of `engine/place.c` explaining that the un-shipped `agent-found: yes` format receives `found_agent_when = 0` because that intermediate writer overwrote `agent-time` on refresh, so the original inference time cannot be recovered and another repository's inferred agent can win. Done when: the comment is present and `python3 ../SDK/tools/app_build.py . --no-test` compiles cleanly. Cheaper substitute: none.
- [x] Commit: `docs: session-variable README note and legacy inference comment`

**Test checkpoint:** `IMPOSSIBLE_BUILD="$PWD/build/linux" IMPOSSIBLE_SDK_DIR="$(cd ../SDK && pwd)" python3 -m unittest tests.test_helio.Sessions tests.test_helio.DocsMatchProgram` (run against the checkout's own build from step 2) exits 0 and fails if the README prose note or help precedence wording is removed.

> **Verified:** 2026-12-05 | §41 | b9a3a2bac88f0cc97531074008c0dff1684daf37
> **Review:** `docs/reviews/d01-t01-s41.json`

## 42. Orphan .pub cleanup and closing-barrier doc note

> **Started:** 2026-12-05T10:17Z

Filed 2026-12-05 from Chain 3 Reconciliation 4 of `§37` (`docs/reviews/01-heliograph/D01-T01-s37.md`, P3 findings 4 and 5) and Reconciliation 7 of `§38` (`docs/reviews/01-heliograph/D01-T01-s38.md`, P3 findings 4 and 19): (1) if a peer retires `.closing.<gen>` after the publisher's first `.void` check, accepts `P_MISSING` for `.pub.<unique>`, and removes `.closing.<gen>`, and the publisher then creates `.pub.<unique>` and exits before its second `.void` check, the orphan `.pub.<unique>` file survives without a `.closing.<gen>` record to discover it; (2) replace the two stale protocol comments in `archive_daily_ex` (`engine/archive.c:3276` and `3295`) so they accurately describe barrier acquisition, the two `.void` checks, `.pub.<unique>` creation, atomic `p_move_excl`, retirement, and orphan recovery; (3) replace the linear month-array scan in `arch_seen_cache_marks` (`engine/archive.c:1370`) with an `O(1)` amortized open-addressed hash table so multi-month broadcast recovery never scales quadratically in the number of distinct months.

**Phase:** 3
**Needs:** none
**Surface:** no

**Build order:**

1. Sweep orphan `.pub.<unique>` files across all candidate days (including UTC rollover and already-archived days) through a single held `p_dir` on `summary/` while protecting live unrevoked `.closing.<gen>` owners and surfacing read/write faults. Done when: `sweep_orphan_pubs` in `engine/archive.c` uses a single held `p_dir` on `summary/`, removes immediately when `<cand_day>.archived` exists, probes `<cand_day>.closing.<gen>` directly through the held `p_dir`, preserves live unrevoked `.closing.<gen>` owners on today (or while `< 60s` old) while retiring stale (`>= 60s`) prior-day barriers (`.void` + `.pub` unlink + `.closing` unlink), removes unowned `.pub.<unique>` only when `now > ts && now - ts >= 60s` (age controlled by strict `parse_closing_file` on `.pub.<unique>`, falling back to `p_file_mtime` if unparseable), accepts `P_MISSING` on concurrent disappearance, and reports read/write faults (`ARCHIVE_FAIL_READ`/`ARCHIVE_FAIL_WRITE` + `S_DAMAGED`).
2. Replace both stale protocol comments in `archive_daily_ex` (`engine/archive.c:3276` and `3295`) so the exact acquisition, double `.void` check, `.pub.<unique>` move-source, retirement, and `sweep_orphan_pubs` orphan-recovery protocol is documented with zero contradiction. Done when: both comments are updated and `python3 ../SDK/tools/app_build.py . --no-test` compiles cleanly.
3. Replace the linear month scan in `arch_seen_cache_marks` with an `O(1)` amortized open-addressed hash table. Done when: a multi-month broadcast recovery regression test with archived-only qualifying marks and a held broadcast proves exact live IDs removed/retained, archived post/mark read-back, at least one measured bucket probe per distinct month, and `<= 2.5x` probe growth from 16 to 32 months.

- [x] In `engine/archive.c`, add `sweep_orphan_pubs(sdir, now, kind_out)` called from `archive_daily_ex` (both on the early `.archived`-exists path and after publication/probe) and add deterministic pause hooks `before-pub-create` (after the first `.void` check, before `p_create_excl(pub)`) and `after-pub-create` (after `p_create_excl(pub)`, before the second `.void` check), plus `HELIO_TEST_HOOKS` fault injection for `.pub` removal. Done when: `Archive.test_orphan_pub_after_retirement_is_cleaned` proves: (a) a live unrevoked `.closing.0` protects its `.pub.<unique>` from a concurrent inbox and the resumed publisher produces `.archived`; (b) pausing at `before-pub-create`, retiring `.closing.0` via a peer while `.archived` stays absent, resuming to `after-pub-create` and killing the publisher leaves an unowned `.pub.<unique>` that survives at `+59s` and is removed at `+60s`; (c) an already-archived day removes `.pub.<unique>` immediately (`+0s`) without modifying `.archived`; (d) UTC rollover cleans yesterday's orphan alongside today's `.archived` leaving today's `.archived` unchanged; (e) concurrent disappearance (`P_MISSING`) succeeds, failed listing/read preserves `.pub.<unique>` and exits 3 with a read diagnostic, and failed unlink preserves `.pub.<unique>` and exits 3 with a write diagnostic while a subsequent clean inbox removes it. Cheaper substitute: ignoring orphan `.pub.*` files in `summary/`.
- [x] In `engine/archive.c` (`archive_daily_ex`), replace both stale protocol comments (lines 3276 and 3295) with an accurate description of the exact order: acquire `.closing.<gen>`, check `.void`, create `.pub.<unique>`, re-check `.void`, re-verify slots, `p_move_excl(.pub.<unique>, .archived)`, retirement, and `sweep_orphan_pubs` orphan recovery. Done when: neither stale claim remains and `python3 ../SDK/tools/app_build.py . --no-test` compiles cleanly. Cheaper substitute: none.
- [x] In `engine/archive.c` (`arch_seen_cache_marks`), replace the linear scan over `c->items` with an `O(1)` amortized open-addressed hash table keyed by `month` (growing at `<= 50%` load factor) and count actual bucket probes (including collisions) in `HELIO_TEST_HOOKS` `archive_month_cache_cmps` printed by `--count-list-cli`. Done when: `Archive.test_multi_month_broadcast_recovery_is_linear` recovers broadcasts with archived-only qualifying `.seen.*` marks across 16 vs 32 distinct archive months alongside a held broadcast awaiting a reader, verifies exact live IDs removed and retained, reads back archived posts and marks via `helio show`, asserts `month_cache_cmps >= 16` / `>= 32` and `cmps_32 <= cmps_16 * 2.5`. Cheaper substitute: linear scan across cached months.
- [x] Commit: `archive: clean up orphan .pub files, document closing barrier, and hash month cache`

**Test checkpoint:** `python3 ../SDK/tools/app_build.py .` exits 0 and `Archive.test_orphan_pub_after_retirement_is_cleaned` and `Archive.test_multi_month_broadcast_recovery_is_linear` pass.

> **Verified:** 2026-12-05 | §42 | d767ab1a996c558e6e223be64259337afc33d81a
> **Review:** `docs/reviews/d01-t01-s42.json`

## Verification

- A job is sent on Windows, taken in WSL with `helio take --kind request --lane neon-a --json`, marked landed, done, archived and shown again by its id.
- `python3 ../SDK/tools/prove.py .` exits 0 after the last commit.
- `python3 scripts/todo-graph.py validate` and `python3 scripts/todo-graph.py plan --check` pass.
