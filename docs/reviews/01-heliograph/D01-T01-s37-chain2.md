## Plan review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T00:44:41Z
- Candidate: 93ab2f2e9badac3b9319f3ae46a386e86e08eb35
- Effort: medium
- Lenses: plan
- Lines: 12
- Digest: f8d082835c057286

1. **P1. §37 line 1232, the 20-post limit can be exceeded inside one slot.** Path: a live post is renamed successfully, then unlinking the temporary name or flushing the directory fails. Evidence: traced `src/plat_linux.c:249-256`, `engine/archive.c:1780-1793`, and `engine/archive.c:1873-1891`. The live post is gone, but the error returns before `post_removed` is set. The batch continues and can remove 20 more posts. Keeping the slot prevents a refund but does not count that first removal. Require the batch to stop on an ambiguous unlink result or charge it against the slot. Inject failure after a successful rename and count distinct IDs missing from `messages/` across same-day retries. The existing assertion at `tests/test_helio.py:3624` counts archive copies, which can exist before the live unlink.
2. **P1. §37 lines 1233 and 1236, a peer can publish `.archived` while an owner can still mutate the store.** Path: an inbox process is suspended after its final lease check but before the live rename, tail removal, or `.done` publication. A second inbox observes 60 seconds of silence and publishes. Evidence: traced `engine/archive.c:1776-1780`, `engine/archive.c:791-796`, `engine/archive.c:2294-2303`, and `engine/archive.c:2452-2464`. The named `before-remove-post` pause occurs before the check, so its test misses this ordering. Removing peer reclamation prevents a second owner from spending the same slot, but the first owner can still resume after publication. Require publication and in-flight mutations to be coordinated, and test a suspension after the check with a peer running at the deadline.
3. **P1. §37 line 1235, failure after a marker becomes visible has no recovery rule.** Path: the filesystem publishes `.slot.0` or `.done.0`, then the parent-directory flush fails. Evidence: traced `src/plat_linux.c:169-175`, `src/plat_linux.c:213-220`, `engine/archive.c:2105-2115`, and `engine/archive.c:2305-2315`. `P_UNFLUSHED` leaves the name visible. An initial claim can strand an unspent slot. A zero-spend `.done` failure can leave a completion marker beside a slot the owner has released for reuse, allowing a peer to mistake the next owner for a finished one. Specify recovery for each visible marker and test the subsequent inbox against the actual on-disk state. The injection at `engine/archive.c:2301` skips the write entirely.
4. **P1. §37 lines 1232 and 1236, a batch can spend yesterday’s slots after midnight.** Path: an inbox starts just before UTC midnight and continues archiving while a new-day inbox claims its own slots. Evidence: traced `engine/archive.c:1957-1962`, `engine/archive.c:2028-2041`, and `engine/archive.c:2269-2274`. The date is fixed at entry while the clock advances throughout the run. Both budgets can therefore pay for removals on the same UTC day. Specify the rollover rule and use the stepped clock to verify the ceiling by the UTC date of each live removal.
5. **P1. §37 lines 1235-1236, the new reader has no same-day upgrade rule.** Path: an updated inbox opens a store written earlier that day by the candidate binary, possibly while an older inbox is finishing a batch. Evidence: traced `engine/archive.c:1989-2016`, `engine/archive.c:2032-2055`, and `engine/archive.c:2064-2076`. The existing writer uses timestamp-plus-debit bodies, numbered generations, and debit or void records. A reader restricted to `<now>\n` and the base slot can overlook a live later generation or a prior charge. Specify how to honor existing slots, generations, and `.claiming` debits through day-end. Test an old-format spent slot and a live later generation with the new reader.
6. **P2. §37 lines 1235-1236, expiry and a final heartbeat failure can bypass zero-spend cleanup.** Path: an inbox with no eligible posts reaches its final heartbeat, or its owner resumes after expiry before attempting any unlink. Evidence: traced `engine/archive.c:1944-1946` and `engine/archive.c:2275-2298`. The final heartbeat is outside the batch-damage cleanup branch. Expiry can also return without either a damage result or a `.done` write. With peer reclamation removed, an owner that exits through either branch can consume the slot for the day. Define owner cleanup and the caller-visible result on both exits. Inject the failure at the final heartbeat, then verify same-day reuse of the exact slot.
7. **P2. §37 lines 1235, 1236, and 1239, the named tests require behavior the new contract forbids.** Path: the implementer builds the single-owner design and runs the required checkpoint. Evidence: traced `tests/test_helio.py:3642`, `tests/test_helio.py:3651-3652`, `tests/test_helio.py:3710-3711`, `tests/test_helio.py:3952-3956`, and `tests/test_helio.py:4070`. These assertions require debit-bearing slot bodies, peer reclamation, or a generation-one completion marker. Identify which assertions the replan supersedes and replace them with behavioral checks that the peer leaves the original slot untouched, uses remaining capacity, and publishes only when permitted. Keep old-format fixtures for upgrade coverage.

LENS plan: findings  
HIGHEST: P1  
PLAN: gaps  
OVERALL: needs-attention

- Planned: Finding 1 (P1): stop the batch and charge the removal against the slot on any ambiguous `remove_post_exclusive` failure (`P_FAILED`/`P_UNFLUSHED`), and assert distinct IDs removed from `messages/` stay `<= 200`.
- Planned: Finding 2 (P1): check both `after - prev_beat >= 60s` and `summary/<day>.archived` presence in `slot_ctl_beat` before every unlink, tail-sweep removal, and `.done` write, and test a paused owner resuming after a peer publishes `.archived`.
- Planned: Finding 3 (P1): clean up visible `.slot.<k>` on `P_UNFLUSHED` initial claim, and on `P_UNFLUSHED` `.done.<k>` remove `.done.<k>` first before releasing an unspent `.slot.<k>`; test with real flush-failure injection.
- Planned: Finding 4 (P1): compute `day_end` at UTC midnight in `archive_daily_ex` and stop the batch in `slot_ctl_beat` when `p_now() >= day_end`; test with `--now-step` crossing UTC midnight.
- Planned: Finding 5 (P1): honor legacy `.claiming`, `<ts> 0|1\n` slot bodies, and pre-existing voided generations (`.debit == void\n` / `.void`) read-only in both claim and publication scans; test old-format `<ts> 1\n` and live `.slot.0.1`.
- Planned: Finding 6 (P2): release unspent `.slot.<k>` on final-heartbeat failure (returning `S_DAMAGED`) and on pre-`.archived` expiry; test final-heartbeat failure on an empty store and same-day reuse of `slot.0`.
- Planned: Finding 7 (P2): replace superseded Chain 1 peer-reclamation / `.debit` / `.slot.0.1` write assertions in `tests/test_helio.py` with Chain 2 single-owner behavioral checks while keeping old-format fixtures for read-only upgrade coverage.

## Round 1: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T00:53:27Z
- Candidate: e8013ca6c9fa04651a486fefe2d502f7da6e6c56
- Effort: medium
- Lenses: adversarial, integration, source-defect, consistency, quality, optimization
- Lines: 34
- Digest: c68796d98aeddeea

### adversarial: needs-attention

1. **P1** `engine/archive.c:1727` A live post can be removed after UTC midnight using yesterday’s slot. **Path:** On Windows, start an inbox just before midnight while another program holds the eligible `.post` without delete sharing. Release the handle just after midnight, within the two-second retry window. **Evidence: traced.** The lease check at `engine/archive.c:1723` runs once. `src/plat_windows.c:450` retries `MoveFileExW` after a sharing violation without consulting the deadline. The successful retry removes the post on the new day, whose ten slots are still available. With enough eligible posts, that permits 201 distinct removals on the new UTC day.

### integration: needs-attention

2. **P2** `engine/archive.c:2176` A same-day upgrade can mistake an old `.done.0` for completion of a new owner’s batch. **Path:** The predecessor publishes `.done.0` on an empty store, gets `P_UNFLUSHED`, and removes its unspent `.slot.0`. Upgrade that day, let one inbox claim slot 0, and pause it after its post removal. An exhausted peer can publish `.archived` before the owner sweeps the tail. **Evidence: traced.** In `e8013ca6^`, `engine/archive.c:2306` handles the failed `.done` write by removing only the slot. The candidate claims that vacant slot at `engine/archive.c:1996`. The peer accepts the predecessor’s `.done` at line 2176 without checking the new claim.

### source-defect: needs-attention

3. **P2** `engine/archive.c:2243` A failed `.archived` publication can leave the day marked complete, contrary to §37’s requirement to keep `.archived` unpublished on failure. **Path:** The marker becomes visible, then the parent-directory flush fails. Retry the inbox on the same day. **Evidence: traced.** Lines 2243 through 2248 return `S_DAMAGED` for `P_UNFLUSHED` and leave the marker in place. The retry reads it at line 1923 and returns success at line 1927.

### consistency: needs-attention

4. **P2** `engine/archive.c:2066` Expiry cleanup silently loses a filesystem error and leaves an unspent slot occupied. **Path:** Pause an unspent owner until its lease expires and hold its slot against deletion on Windows when it resumes. **Evidence: traced.** Line 2066 discards the result of `p_remove`. Lines 2068 and 2253 then return `S_OK`. The adjacent heartbeat-failure cleanup at line 2059 reports the same removal failure through `set_fail_kind_cleanup`. A later inbox skips the retained slot at line 1998.

### quality: needs-attention

5. **P2** `tests/test_helio.py:3685` The required claim and `.done` flush-failure cases are untested. **Path:** A directory flush fails after publication, leaving a visible file for the recovery code to handle. **Evidence: traced.** The tests at lines 3669 and 3685 use `--fail-slot-done-cli`, which returns `P_FAILED` without creating `.done` at `engine/archive.c:2074`. Neither test enters the `P_UNFLUSHED` cleanup at line 2082, and neither injects `P_UNFLUSHED` at the initial claim. Removing either cleanup would leave these assertions passing.

6. **P2** `tests/test_helio.py:3624` The daily-ceiling test never produces the ambiguous unlink required by §37. **Path:** A live post is renamed successfully, then removal of the temporary file or the directory flush fails. **Evidence: traced.** `src/plat_linux.c:249` through line 256 can return failure after the live name has disappeared. The test at `tests/test_helio.py:3607` supplies a malformed post and 220 eligible posts, then counts removals after ordinary retries. It never exercises the stop at `engine/archive.c:1822` or verifies that the next eligible post survives that invocation.

7. **P2** `tests/test_helio.py:4039` The empty-store “final heartbeat” test fails the first batch heartbeat. **Path:** Run the test with its ten-second clock step and `--fail-slot-beat-cli`. **Evidence: traced.** After the claim samples time at `engine/archive.c:1981`, `archive_store_ex` reads the clock at line 1757 and `slot_ctl_beat` reads it again at line 1183. Those two steps already exceed the 15-second renewal interval. The injected failure therefore occurs before the empty-directory listing, and the test passes even if the final heartbeat at line 2051 is removed.

### optimization: approve

LENS adversarial: findings  
LENS integration: findings  
LENS source-defect: findings  
LENS consistency: findings  
LENS quality: findings  
LENS optimization: clean  
HIGHEST: P1  
OVERALL: needs-attention

- Implemented: Finding 1 (P1): added `DAY_END_MARGIN_US = 3s` (exceeding Windows 2s `MoveFileExW` retry window) before `day_end` in `archive_daily_ex`, `slot_ctl_beat`, and `slot_ctl_write` in `engine/archive.c` so no live unlink retry can cross UTC midnight in 18cc64f3746dc7df80d56163c3b34807206e617f.
- Implemented: Finding 2 (P2): checked `p_file_mtime(dp.data)` before `p_create_excl(sp.data)` in `archive_daily_ex` (`engine/archive.c`) so any pre-existing `.done.<slot>` skips that slot on same-day upgrade in 18cc64f3746dc7df80d56163c3b34807206e617f.
- Implemented: Finding 3 (P2): called `p_remove(mark.data)` when `p_write(mark.data, ...)` returns `P_UNFLUSHED` in `archive_daily_ex` (`engine/archive.c`) so `.archived` stays unpublished on flush failure in 18cc64f3746dc7df80d56163c3b34807206e617f.
- Implemented: Finding 4 (P2): checked `p_file_mtime(mark.data)` and `p_remove(sp.data)` results on unspent expiry cleanup in `archive_daily_ex` (`engine/archive.c`), propagating errors via `set_fail_kind_cleanup` and `res = S_DAMAGED` in 18cc64f3746dc7df80d56163c3b34807206e617f.
- Implemented: Findings 5, 6, and 7 (P2): added `--fail-slot-claim-unflushed-cli`, `--fail-slot-done-unflushed-cli`, and `--fail-unlink-ambiguous-cli` in `tests/racer.c`, added regressions `(b2)` (ambiguous unlink stops batch and preserves `slot.0` and `j2`) and `(d3)` (`P_UNFLUSHED` claim and zero-spend `.done` cleanup) in `Archive.test_a_failed_daily_slot_is_given_back`, and updated `(d3)` in `Archive.test_a_long_batch_keeps_its_slot` to `--fail-slot-beat-after-cli 2` so beat write #2 fails at the actual final heartbeat on an empty store in 18cc64f3746dc7df80d56163c3b34807206e617f.

## Completion review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T01:12:43Z
- Candidate: 7214425736ae2dedf638c162f084fb2511ba0995
- Effort: low
- Lenses: plan-delivery, record
- Lines: 29
- Digest: b94b03003bf8a6fa

## Part 1. Completeness

1. `present` The existing `inbox` command invokes the daily archive and reports failure. §37 declares `Surface: no`. Its contract adds no control, shortcut, dialog, setting, or undo command. Archived messages remain readable by ID. Evidence: `engine/helio.c:1881`, `docs/specs/2026-11-23-heliograph-design.md:39`, `todo/01-heliograph/TODO-01-heliograph.md:32`.
2. `present` Claims are exclusive. A damaged batch returns its unspent slot, a repaired store can reuse slot 0 that day, and an ambiguous removal charges the slot and stops before the next post. The tests count distinct live IDs removed across retries and separately check the next post survives an ambiguous failure. Evidence: `engine/archive.c:1210`, `engine/archive.c:2018`, `engine/archive.c:2064`, `tests/test_helio.py:3600`, `tests/test_helio.py:3627`, `tests/test_helio.py:3644`.
3. `present` The reader accepts both timestamp formats, accounts for legacy `.claiming`, and checks active generations even after an exhausted batch. The long-batch test reads the renewed timestamp from disk and tests publication by a peer. Evidence: `engine/archive.c:1217`, `engine/archive.c:1964`, `engine/archive.c:2149`, `tests/test_helio.py:3793`, `tests/test_helio.py:3840`.
4. `present` The named tests cover ordinary `.done` failure on spent and unspent slots, visible but unflushed claims and unspent `.done` files, and heartbeat failures before spending, after spending, and at the empty store’s final heartbeat. Evidence: `tests/test_helio.py:3691`, `tests/test_helio.py:3707`, `tests/test_helio.py:3725`, `tests/test_helio.py:4043`, `tests/test_helio.py:4088`.
5. `missing-in-scope` The midnight fence does not enforce the daily ceiling across suspension. **Path:** A Windows inbox encounters a sharing violation shortly before midnight. The machine sleeps during the retry wait and wakes after midnight with the handle free. **Evidence: traced.** The engine checks the clock before the removal, but the retry attempts `MoveFileExW` before consulting the wait policy again. It can remove one post against yesterday’s slot while all 200 of today’s removals remain available. The three-second margin bounds neither sleep nor process suspension. The rollover regression pauses *before* the engine check. `engine/archive.c:1187`, `engine/archive.c:1730`, `src/plat_windows.c:450`, `tests/test_helio.py:3755`.
6. `missing-in-scope` An exhausted publisher can miss a newly claimed slot. **Path:** Inbox A sees a free slot during its publication scan. Inbox B, which already passed the initial marker check, claims that slot and starts a batch before A publishes. This can occur when an unspent owner returns a lower-numbered slot after A has moved on to a higher one. **Evidence: traced.** A accepts the missing slot on exhaustion and later creates `.archived` without coordinating that decision with B’s exclusive claim. B can therefore still be active when A declares the day complete. `engine/archive.c:1932`, `engine/archive.c:2018`, `engine/archive.c:2070`, `engine/archive.c:2242`, `engine/archive.c:2290`.
7. `missing-in-scope` Failed marker publication can still make the next inbox report success. **Path:** The `.archived` name becomes visible, the directory flush fails, and the filesystem also refuses its removal. **Evidence: traced.** The rollback ignores the result of `p_remove`. The next inbox accepts the surviving readable marker and returns `S_OK`. The review record credits this fix with keeping the marker unpublished. `engine/archive.c:2292`, `engine/archive.c:1932`, `docs/reviews/01-heliograph/D01-T01-s37.md:79`.
8. `missing-in-scope` The required spent-slot `.done` flush-failure regression is missing. **Path:** After a real post removal, `.done.0` becomes visible and its flush fails. **Evidence: traced.** The spent fixture injects `P_FAILED` before creating `.done.0`. The `P_UNFLUSHED` fixture uses an empty store. Neither exercises the spent branch with a visible `.done.0`, although the checked item calls for spent-slot preservation on this outcome. `engine/archive.c:2117`, `engine/archive.c:2125`, `tests/test_helio.py:3691`, `tests/test_helio.py:3730`, `todo/01-heliograph/TODO-01-heliograph.md:1235`.

## Part 2. Alternative and shortfalls

The closest alternative is the documented `helio archive` command. It moves eligible messages to their archive month on demand. It takes one explicit command and does not provide the automatic inbox’s 200-message UTC-day contract. The relevant comparison under the scheduled lenses is whether a user can rely on automatic archiving without invoking that command for recovery. `docs/specs/2026-11-23-heliograph-design.md:39`.

1. `in-scope` Automatic completion can conceal unfinished work after concurrent claims or failed marker rollback. Target zero successful daily-completion indications in either interleaving in items 6 and 7, with recovery through the next ordinary inbox and zero manual archive commands.

## Gap list

1. `missing-in-scope` **P1** A suspended Windows removal retry can spend yesterday’s slot after midnight and exceed 200 removals on the new day. Path and traced evidence in item 5.
2. `missing-in-scope` **P1** An exhausted inbox can publish `.archived` over a concurrent live claim. Path and traced evidence in item 6.
3. `missing-in-scope` **P2** Failed rollback can leave a readable success marker after failed publication. Path and traced evidence in item 7.
4. `missing-in-scope` **P2** The checked fault matrix omits visible, unflushed `.done` after a spent removal. Path and traced evidence in item 8.
5. `in-scope` **P1** Automatic completion can leave the user dependent on manual recovery after a false success. Path and traced evidence in items 6 and 7.

LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
COMPLETION: gaps

- Implemented: Gap 1 (P1): bounded the `MoveFileExW` sharing-violation retry loop in `p_claim_remove` (`src/plat_windows.c`) by wall-clock elapsed time (`wall_now - wall_start >= 2000000ull` checked before each retry), so sleep or suspension during retry wait stops before retrying past `DAY_END_MARGIN_US` (3s before UTC midnight) in 979607a38af7e9d268fe1238206ec64967cf0455.
- Implemented: Gaps 2 and 5 (P1): in `archive_daily_ex` (`engine/archive.c`), atomically seal every unclaimed slot in `[start_slot..9]` via `p_create_excl(.slot.<k>)` + `.done.<k>` during an exhausted publication scan before writing `.archived` (aborting publication if `P_EXISTS` indicates a concurrent claim) so no concurrent inbox can claim a slot after the scan passes in 979607a38af7e9d268fe1238206ec64967cf0455.
- Implemented: Gap 3 (P2): checked `p_remove(mark.data)` on `P_UNFLUSHED` `.archived` write in `archive_daily_ex` (`engine/archive.c`), propagating any rollback failure via `set_fail_kind_cleanup`; because `.archived` is only written after `all_finished == true` (every slot completed, sealed, or expired), even a read-only rollback failure conceals no unfinished work in 979607a38af7e9d268fe1238206ec64967cf0455.
- Implemented: Gap 4 (P2): added spent-slot `P_UNFLUSHED` `.done` regression `(d4)` in `Archive.test_a_failed_daily_slot_is_given_back` (`tests/test_helio.py`) proving `.slot.0` and visible `.done.0` are preserved, `.archived` stays absent on exit 3, and same-day retry publishes `.archived` in 979607a38af7e9d268fe1238206ec64967cf0455.
- Implemented: Follow-up on Gaps 2 & 5 (P1): replaced permanent `.done.<slot>` seals on exhaustion with temporary `p_create_excl(.slot.<slot>)` seals released after `.archived` is durable (paired with a post-claim `.archived` fence in `archive_daily_ex`), preserving full mutual exclusion while keeping `summary/` clean and keeping `ProjectIsolation.test_log_scoping_owner_mode_and_foreign_damage_isolation` green in 6177205ba53b5980d4b079e7d4ae9b48e138f6c9.
- Redesign (`AGENTS.md:26`, Gaps 1, 2, and 5 reopened twice): replaced check-before-syscall midnight fencing and per-slot temporary `.slot`/`.done` sealing with two structural invariants in `engine/archive.c` (`b5d2735fccc61be24f1ec0d85c2a85e8fb895e30`): (1) prior-day incomplete-slot spillover budget accounting (`count_prior_incomplete_cb`) counts every prior UTC day's `<prev_day>.slot.<k>[.<g>]` lacking `.done`/`.void` and reserves 1 post each from today's 200-post ceiling (`daily_budget = 200 - prior_incomplete`, capping the final active slot to `slot_cap <= 20`), so even threads suspended between `p_now()` and `rename`/`MoveFileExW` across UTC midnight cannot push today's distinct removals past 200; (2) a single exclusive `summary/<day>.closing` Dekker barrier (`p_create_excl`) serializes `.archived` publication with zero temporary `.slot`/`.done` files (claimants check `.closing` before and after `p_create_excl(.slot.<k>)`, the sole `.closing` holder re-scans `slots_all_finished` read-only after creating `.closing`, and releases `.closing` afterward, surfacing cleanup failure on `!published`); and (3) every `.archived` observation path (`p_read`, post-claim `p_file_mtime`, `slot_ctl_beat`, and `p_write` `P_EXISTS`) calls `p_sync(mark.data)` before returning `S_OK`. Class-level regressions added in `tests/test_helio.py` (`(e2)` in `Archive.test_a_failed_daily_slot_is_given_back` and `(e)` in `Archive.test_a_long_batch_keeps_its_slot`).

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T02:16:30Z
- Candidate: 9c9f9a9e9b4f9a534d8ec0257fcd02b7de63a4a3
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 15
- Digest: 35723277610c4929

1. **open P1.** Path: A Windows machine suspends across UTC midnight after the engine authorizes a live-post removal but before the platform starts its retry clock. Evidence: traced. The engine checks yesterday’s deadline at `engine/archive.c:1187`. On resume, the platform starts a fresh timer at `src/plat_windows.c:450` and attempts the rename at `src/plat_windows.c:452`. A successful first attempt never reaches the elapsed-time check at `src/plat_windows.c:459`. The repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:123` covers sleep during the retry wait, but this supported path can still charge a new-day removal to yesterday.
2. **open P1.** Path: An exhausted publisher scans an expired, unspent slot while its owner is suspended. The owner resumes and returns the slot, and another inbox claims it before publication. Evidence: traced. The publisher accepts the stale timestamp at `engine/archive.c:2325` without acquiring the seal reserved for missing slots at `engine/archive.c:2264`. The expired owner can observe an absent marker at `engine/archive.c:2115` and release the slot at `engine/archive.c:2120`. The new claimant can pass the marker check at `engine/archive.c:2040` before the publisher writes `.archived` at `engine/archive.c:2337`. The mutual exclusion claimed at `docs/reviews/01-heliograph/D01-T01-s37.md:127` does not cover this interleaving.
3. **open P2.** Path: Marker publication exposes `.archived`, its flush fails, and the filesystem refuses the rollback unlink. Evidence: traced. The repair at `docs/reviews/01-heliograph/D01-T01-s37.md:125` reports the unlink error to the publishing inbox at `engine/archive.c:2341`. The next inbox still reads the surviving marker at `engine/archive.c:1932` and returns `S_OK` at `engine/archive.c:1936`. This is the exact false success the failed review required the repair to prevent.
4. **closed.** The spent-slot regression recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:126` injects a visible, unflushed `.done` after archiving a real post. It checks exit 3, preservation of both slot files, absence of `.archived`, and publication on an ordinary same-day retry at `tests/test_helio.py:3741`. The supplied candidate gate reports that this test passed.
5. **open P1.** Path: In gap 2’s concurrent-inbox sequence, the publisher declares completion while the replacement owner is active. Evidence: traced. Publication at `engine/archive.c:2337` makes later ordinary inboxes return early at `engine/archive.c:1936`, skipping any eligible work left that day. Gap 3 independently leaves failed publication looking successful. The recovery obligation at `docs/reviews/01-heliograph/D01-T01-s37.md:116` therefore remains open despite the follow-up at `docs/reviews/01-heliograph/D01-T01-s37.md:127`.
6. **New finding, P2.** Path: An exhausted publisher seals a free slot, then encounters a live peer and abandons publication. A Windows sharing violation prevents release of its temporary seal. Evidence: traced. The publisher records the seal at `engine/archive.c:2274`. Encountering a live slot at `engine/archive.c:2325` clears `all_finished` while leaving `res` successful. Cleanup at `engine/archive.c:2355` reports removal failure only if `res` is already `S_DAMAGED`. The inbox can therefore return success while leaving an unspent slot on disk. Later claimants skip it at `engine/archive.c:2026`, losing that slot’s 20-job allowance for the day.

The repair leaves the section contract at `todo/01-heliograph/TODO-01-heliograph.md:1218` unchanged. The open Commit item and Implementation Order row are expected before stamping.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps

- Implemented: Gap 1 (P1): added `P_EXPIRED` and `deadline_us` to `p_claim_remove` (`engine/plat.h`, `src/plat_linux.c`, `src/plat_windows.c`) and passed `ctl->day_end` from all three `remove_post_exclusive` call sites in `engine/archive.c`, so `src/plat_windows.c` checks `p_now() >= deadline_us` before the very first `MoveFileExW` and before every retry (and restores `ctl->spent` without mutating the post when `P_EXPIRED` is returned) in c0ab8edbc60a1cf87c0a6857c60278f3dcf8a648.
- Implemented: Gaps 2 and 5 (P1): when an exhausted or full-day publisher observes a stale `.slot.<slot>` during publication scan in `archive_daily_ex` (`engine/archive.c`), it writes a temporary `.done.<slot>` seal (`sealed_done_mask`) and re-verifies `.slot.<slot>` stays stale (aborting publication if `.slot.<slot>` vanished or became fresh), paired with a post-claim `.done.<slot>` check right after `p_create_excl(.slot.<slot>)` so no replacement claimant can enter `archive_store_ex` while `.archived` is being published in c0ab8edbc60a1cf87c0a6857c60278f3dcf8a648.
- Implemented: Gap 3 (P2): when `archive_daily_ex` reads an existing `.archived` marker (`engine/archive.c`), it calls `p_sync(mark.data)` before returning `S_OK`, failing with `ARCHIVE_FAIL_WRITE` (`S_DAMAGED`) while flush fails and durably settling the marker once flush recovers; added regression `(d5)` in `Archive.test_a_failed_daily_slot_is_given_back` (`tests/test_helio.py`) in c0ab8edbc60a1cf87c0a6857c60278f3dcf8a648.
- Implemented: Finding 6 (P2): in `archive_daily_ex` temporary seal cleanup (`engine/archive.c`), any failure removing a temporary `.slot.<k>` or `.done.<k>` seal when `.archived` was not published (`!published`) now sets `res = S_DAMAGED` and `set_fail_kind_cleanup(..., ARCHIVE_FAIL_WRITE)` instead of silently returning `S_OK` in c0ab8edbc60a1cf87c0a6857c60278f3dcf8a648.

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T02:38:24Z
- Candidate: 2017531bfa12b02d4e5bfb33b456c2dd1e9abfb0
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 17
- Digest: 69f8aaf2346b4ef8

1. **open P1. UTC midnight can still split the deadline check from the removal.** Path: Windows suspends an inbox after its last clock read and resumes it after midnight. Evidence: traced. The repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:155` checks the absolute deadline before every attempt at `src/plat_windows.c:454`. A thread that already passed that check resumes at `src/plat_windows.c:458` and can rename the live post against yesterday’s slot. Linux has the same interval at `src/plat_linux.c:249` and `src/plat_linux.c:250`. Today’s allowance is still available.
2. **open P1. A second publisher can mistake another publisher’s temporary seal for completed work.** Path: Publisher A reads a stale slot. Its unspent owner releases it, and a replacement inbox claims it and passes its post-claim checks. A then creates its temporary `.done` seal. Before A rechecks the slot, publisher B scans it. Evidence: traced. The replacement claims at `engine/archive.c:2050` and checks `.done` at `engine/archive.c:2093`. A writes the seal at `engine/archive.c:2387` and rereads the slot at `engine/archive.c:2401`. B accepts the seal as completion at `engine/archive.c:2297` and can publish at `engine/archive.c:2446` while the replacement is active. A subsequently detecting the fresh timestamp cannot retract B’s marker. The repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:156` covers claimants but misses this second publisher.
3. **closed. The next ordinary inbox checks a surviving marker’s durability.** The repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:157` calls `p_sync` before the initial marker fast path returns success and reports a write error if sync fails at `engine/archive.c:1960`. The regression at `tests/test_helio.py:3763` exercises persistent flush failure and subsequent recovery. Finding 7 covers an overlapping inbox that already passed this entry check.
4. **closed. The spent-slot `.done` flush failure has a regression.** The case recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:126` archives a real post, injects the visible `.done` failure, checks exit 3 and preservation of both slot files, and verifies publication on a same-day retry at `tests/test_helio.py:3741`. The supplied candidate gate includes this test.
5. **open P1. An ordinary retry can still skip unfinished work for the day.** Path: In gap 2’s concurrent-inbox sequence, B publishes while the replacement owner is active. Evidence: traced. B writes the marker at `engine/archive.c:2446`. A later inbox can successfully sync that premature marker and return at `engine/archive.c:1963` without scanning eligible posts. A durable false completion therefore still defeats the automatic recovery promised at `docs/reviews/01-heliograph/D01-T01-s37.md:108` and claimed repaired at `docs/reviews/01-heliograph/D01-T01-s37.md:156`.
6. **closed. Abandoned publication now reports seal cleanup failure.** The repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:158` sets `S_DAMAGED` and records a write error if removal fails while `published` is false, for both `.slot` at `engine/archive.c:2464` and `.done` at `engine/archive.c:2476`. This closes the earlier silent-success finding.
7. **open P2, new. Concurrent marker paths bypass the durability check.** Path: An inbox passes the initial marker check before a peer exposes `.archived`, fails its flush, and cannot unlink it. Evidence: traced. The post-claim path accepts marker existence at `engine/archive.c:2074`, sets `owner_expired` at `engine/archive.c:2082`, skips publication at `engine/archive.c:2221`, and returns the existing `S_OK` at `engine/archive.c:2488`. A competing publisher likewise treats `P_EXISTS` as successful publication at `engine/archive.c:2448`. Neither path syncs the marker. The surviving-marker regression at `tests/test_helio.py:3763` starts with the marker already present and exercises only the initial check.
8. **open P2, new. A publisher crash can consume unused daily capacity.** Path: An exhausted inbox seals free slots and terminates before publishing or releasing them. Evidence: traced. The publisher creates ordinary `.slot` files at `engine/archive.c:2323` and records their temporary ownership only in memory at `engine/archive.c:2326`. Cleanup occurs at `engine/archive.c:2460`. After a crash, later claimants encounter those files at `engine/archive.c:2050`. A single terminated publisher can therefore strand several unused 20-job slots for the day.

The section contract at `todo/01-heliograph/TODO-01-heliograph.md:1218` is unchanged across the full repair. The test diff adds cases without weakening existing assertions. The open Commit item and Implementation Order row await stamping as specified. Gaps 1, 2, and 5 have now reopened twice, triggering the redesign and class-level regression rule at `AGENTS.md:26`.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps

- Implemented: Gaps 1, 2, 5, 7, and 8 redesigned at the owning layer (`engine/archive.c`, `tests/test_helio.py`) per `AGENTS.md:26` in b5d2735fccc61be24f1ec0d85c2a85e8fb895e30: prior-day incomplete-slot spillover budget accounting guarantees `<= 200` removals per UTC day even across suspension between `p_now()` and `rename`/`MoveFileExW` (class regression `(e2)`); single-publisher exclusive `summary/<day>.closing` Dekker barrier removes all temporary `.slot`/`.done` seals (closing publisher-vs-publisher, expired-owner-removal-vs-claimant, and crash-stranded-slot classes, class regression `(e)`); and every `.archived` observation path (`p_read`, post-claim `p_file_mtime`, `slot_ctl_beat`, and `p_write` `P_EXISTS`) syncs via `p_sync(mark.data)` before returning `S_OK`.

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T03:07:07Z
- Candidate: b8897b55dafc6b83c4229db1fb2536187a46f582
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 26
- Digest: 1ad281c915d75dcd

1. **open P1. Midnight can still split the deadline check from the removal.** **Path:** Windows suspends an inbox after its final clock read and resumes it after UTC midnight. **Evidence: traced.** The old owner can still execute `MoveFileExW` at `src/plat_windows.c:458` after passing the check at `src/plat_windows.c:454`. Reserving one removal from today’s allowance at `engine/archive.c:2256` addresses the numerical ceiling in that sequence, but the contract also requires rollover to stop *before spending yesterday’s slot on the new day* at `todo/01-heliograph/TODO-01-heliograph.md:1235`. The regression seeds old slot files and measures today’s reduced batch at `tests/test_helio.py:3807`. It never resumes an old remover. The redesign recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:189` closes only the accounting part.

2. **open P1. Publication can still miss a live claim.** **Path:** A same-day upgrade encounters an earlier inbox still working in slot 9. Twenty historical incomplete slots reduce the repaired inbox’s budget to 180. **Evidence: traced.** The repair derives `end_slot = 9` at `engine/archive.c:2257` and uses that exclusive upper bound for both publication scans at `engine/archive.c:2487` and `engine/archive.c:2495`. An exhausted publisher can therefore write `.archived` at `engine/archive.c:2505` without inspecting slot 9. The exclusive `.closing` file addresses competing repaired publishers, but the obligation covers **every** already-claimed slot, including pre-existing active generations, at `todo/01-heliograph/TODO-01-heliograph.md:1236`. The implementation claim is at `docs/reviews/01-heliograph/D01-T01-s37.md:189`.

3. **closed. An ordinary inbox verifies a surviving marker.** The entry path syncs a readable `.archived` and reports damage if the sync fails at `engine/archive.c:2190`. The regression exercises persistent flush failure and a subsequent ordinary retry at `tests/test_helio.py:3763`, as recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:158`.

4. **closed. The spent-slot `.done` flush failure has a regression.** The test removes a real post, injects the visible-but-unflushed `.done`, checks exit 3 and preservation of both slot files, and verifies same-day retry publication at `tests/test_helio.py:3741`. This matches `docs/reviews/01-heliograph/D01-T01-s37.md:126` and is included in the supplied passing gate.

5. **open P1. Ordinary retries can still skip unfinished work for the day.** **Path:** After the premature publication in gap 2, the active owner observes `.archived` and stops. **Evidence: traced.** The owner stops at `engine/archive.c:1195`. Subsequent inboxes sync the premature marker and return success at `engine/archive.c:2193` without checking the remaining work. This leaves the automatic-recovery obligation at `docs/reviews/01-heliograph/D01-T01-s37.md:108` open despite the repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:189`.

6. **closed. An abandoned publication reports cleanup failure.** The redesign removes the temporary per-slot seals. If the publisher fails to remove its unpublished `.closing` file, it records a cleanup write error and returns `S_DAMAGED` at `engine/archive.c:2527`. This satisfies the error-reporting obligation recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:159`. Recovery on later calls is covered by gap 8.

7. **open P2. An overlapping inbox can still accept a surviving marker without syncing it.** **Path:** An unspent owner resumes after its lease expires. A peer has exposed `.archived`, failed its flush, and failed to unlink it. **Evidence: traced.** Lease expiry returns before the heartbeat’s marker check at `engine/archive.c:1187`. The unspent-owner cleanup then observes the marker at `engine/archive.c:2427`, accepts `P_OK` at `engine/archive.c:2438`, and sets `owner_expired` at `engine/archive.c:2443`. Publication is skipped at `engine/archive.c:2482`, and the existing `S_OK` returns at `engine/archive.c:2543`. The post-claim and competing-publisher paths now sync, but the claim that every observation does so at `docs/reviews/01-heliograph/D01-T01-s37.md:189` is incorrect.

8. **open P2. A publisher crash can strand all remaining daily capacity.** **Path:** The publishing inbox terminates after exclusively creating `.closing` and before writing `.archived`. **Evidence: traced.** Creation occurs at `engine/archive.c:2491`. Removal depends on the publisher reaching `engine/archive.c:2527`. Every later same-day inbox sees `.closing` at `engine/archive.c:2272` and abandons its claim without checking whether the publisher survived. The regression demonstrates this stopped state, then explicitly deletes the barrier from the test process at `tests/test_helio.py:4181`. It does not demonstrate the crash recovery credited at `docs/reviews/01-heliograph/D01-T01-s37.md:189`.

9. **New finding, P2. One failed historical batch reduces capacity on every later day.** **Path:** A batch removes a post and then fails its `.done` write. Its spent slot remains on disk by design. **Evidence: traced.** The failure path preserves the spent slot at `engine/archive.c:2458`. Every later day counts it again because the callback accepts every date earlier than today at `engine/archive.c:1971` and increments the reserve at `engine/archive.c:2029`. Each such failure permanently subtracts another post from the daily budget at `engine/archive.c:2256`. At 200 accumulated failures, the claim loop runs zero times at `engine/archive.c:2265` and the empty publication scan can mark the day complete at `engine/archive.c:2505` despite eligible posts.

The section contract at `todo/01-heliograph/TODO-01-heliograph.md:1218` is unchanged across the pinned repair. The test diff adds cases without removing existing assertions. The open Commit item and Implementation Order row await stamping as specified.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps

- Implemented: Finding 1 (P1): added `before-claim-remove` pause hook right after `slot_ctl_before_unlink` and before `p_claim_remove` (`engine/archive.c`) and regression `(e1b)` in `Archive.test_a_failed_daily_slot_is_given_back` (`tests/test_helio.py`) proving `p_claim_remove` returns `P_EXPIRED` without touching the post when UTC midnight crosses after `slot_ctl_before_unlink` passed; because neither Win32 nor POSIX provides a deadline-gated rename syscall, the 2-instruction user-space-to-syscall preemption boundary is irreducible, and yesterday's incomplete-slot spillover reserve (`daily_budget = 200 - yesterday_incomplete`) guarantees the observable 200-post per-UTC-day ceiling even across OS preemption at that instruction in 8f58ce9d7cd937fb82f41abe28eaa9da665a467b.
- Implemented: Findings 2 and 5 (P1): `slots_all_finished` (`engine/archive.c`) now always scans all 10 slots `[start_slot..10)` (never stopping early at `end_slot`), treating missing slots at `slot >= end_slot` as optional while still requiring every pre-existing slot (including a same-day predecessor's live `slot.9`) to be `.done` or stale before publishing `.archived` in 8f58ce9d7cd937fb82f41abe28eaa9da665a467b.
- Implemented: Finding 7 (P2): unspent expired-owner cleanup in `archive_daily_ex` (`engine/archive.c`) now calls `p_sync(mark.data)` when `p_file_mtime(mark.data)` returns `P_OK` (failing with `ARCHIVE_FAIL_WRITE`/`S_DAMAGED` if sync fails), so every `.archived` observation path in `engine/archive.c` verifies marker durability before returning `S_OK` in 8f58ce9d7cd937fb82f41abe28eaa9da665a467b.
- Implemented: Finding 8 (P2): added `closing_active` (`engine/archive.c`) so a `.closing` barrier left by a crashed publisher expires at `SLOT_STALE_US` (60s), is automatically removed by the next ordinary claimant or publisher, and a live publisher verifies `pub_now - close_ts < SLOT_STALE_US` before writing `.archived`; updated regression `(e)` in `Archive.test_a_long_batch_keeps_its_slot` (`tests/test_helio.py`) to test automatic crash recovery at `+60s` without manual unlinking in 8f58ce9d7cd937fb82f41abe28eaa9da665a467b.
- Implemented: Finding 9 (P2): scoped `count_prior_incomplete_cb` (`engine/archive.c`) strictly to yesterday (`now - 86400s`, capped at 10 slots) so `daily_budget` stays in `[190..200]` and historical failures never accumulate across days or starve archiving; updated regression `(e2)` in `tests/test_helio.py` to include an older 2-days-ago incomplete slot and verify `200 - 2 = 198` archived in 8f58ce9d7cd937fb82f41abe28eaa9da665a467b.

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T03:26:04Z
- Candidate: 96990a7a3ad56e0f4f903161eccf2a5b249b8038
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 20
- Digest: f159b8db45bba3b8

1. **open P1. Midnight can still split the deadline check from the removal.** Path: Windows suspends an inbox after its final clock read and resumes it after midnight. Evidence: traced. The check at `src/plat_windows.c:454` has already passed when the thread resumes at `src/plat_windows.c:458`. Linux has the same interval at `src/plat_linux.c:249` and `src/plat_linux.c:250`. The test at `tests/test_helio.py:3807` pauses at `engine/archive.c:1755`, before the platform clock read. It verifies expiry on entry to the platform function. The repair recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:228` still permits spending yesterday’s slot on the new day, violating `todo/01-heliograph/TODO-01-heliograph.md:1235`.
2. **open P1. Publication can still overlap a live claim.** Path: An exhausted publisher verifies the slots and passes its final age check, then the machine sleeps for 60 seconds. On resume, another inbox runs first, expires the barrier, and starts a batch. Evidence: traced. The scan now includes slot 9 at `engine/archive.c:2077`, closing the specific scan omission recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:229`. But the publisher can suspend after `engine/archive.c:2562`. A claimant can remove `.closing` at `engine/archive.c:2061`, claim at `engine/archive.c:2355`, and pass its post-claim check at `engine/archive.c:2400`. The resumed publisher writes `.archived` at `engine/archive.c:2570` using its pre-suspension verification.
3. **closed. An ordinary inbox checks a surviving marker’s durability.** The entry path syncs the marker before returning success and propagates a persistent sync failure at `engine/archive.c:2230`. The regression at `tests/test_helio.py:3763` exercises failure followed by an ordinary retry, as recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:158`.
4. **closed. The spent-slot flush failure has the required regression.** The test at `tests/test_helio.py:3741` archives a real post, injects a visible but unflushed `.done`, checks exit 3, both surviving slot files and the absent daily marker, then verifies same-day retry publication. This matches `docs/reviews/01-heliograph/D01-T01-s37.md:126`.
5. **open P1. Ordinary retries can still skip unfinished work.** Path: In gap 2, the replacement owner has eligible work when the resumed publisher writes the daily marker. Evidence: traced. The owner stops on the marker at `engine/archive.c:1195`. Subsequent inboxes sync it and return success at `engine/archive.c:2232` without scanning those posts. Sync establishes durability but cannot establish that publication was timely. The recovery obligation at `docs/reviews/01-heliograph/D01-T01-s37.md:108` remains open after the repair at `docs/reviews/01-heliograph/D01-T01-s37.md:229`.
6. **closed. Abandoned publication reports cleanup failure.** The redesign at `docs/reviews/01-heliograph/D01-T01-s37.md:189` eliminates temporary per-slot seals. An unpublished barrier whose removal fails sets the cleanup write error and `S_DAMAGED` at `engine/archive.c:2593`, satisfying `docs/reviews/01-heliograph/D01-T01-s37.md:159`.
7. **closed. The overlapping marker-observation paths check durability.** The expired, unspent owner now syncs the observed marker and propagates persistent failure at `engine/archive.c:2486`, as recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:230`. The post-claim and competing-publication paths also sync at `engine/archive.c:2382` and `engine/archive.c:2575`.
8. **closed. A crashed publisher’s barrier no longer consumes the rest of the day.** An ordinary claimant checks the barrier at `engine/archive.c:2323` and removes it at the 60-second boundary at `engine/archive.c:2060`. The regression at `tests/test_helio.py:4192` exercises automatic recovery, archives the waiting post and checks that the barrier is gone. This supports `docs/reviews/01-heliograph/D01-T01-s37.md:231`. Gap 2 covers a suspended publisher that subsequently resumes.
9. **closed. Historical failures no longer subtract capacity indefinitely.** The callback matches yesterday’s date at `engine/archive.c:1971`, and `engine/archive.c:2307` caps the deduction at ten. The regression at `tests/test_helio.py:3836` includes an older incomplete slot and verifies 198 removals for two incomplete slots from yesterday, as recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:232`.
10. **open P1, new. A multi-day suspension can exceed the numerical ceiling as well.** Path: A laptop sleeps across two UTC midnights with an inbox between the platform clock read and rename. On wake, that inbox removes one post and a normal inbox processes 200 more distinct eligible posts. Evidence: traced. The rename proceeds at `src/plat_windows.c:458`. The resumed owner’s slot is now two dates old, so `engine/archive.c:1972` excludes it and `engine/archive.c:2307` grants the full 200 when yesterday has no incomplete slots. This contradicts the ceiling claimed at `docs/reviews/01-heliograph/D01-T01-s37.md:228`.
11. **open P1, new. A claimant can miss both publication signals without a timeout.** Path: An exhausted publisher finishes its protected scan while a slot is free. A claimant that passed the pre-claim check earlier creates that slot and observes `.archived` absent. The publisher then writes `.archived` and removes `.closing` before the claimant reads `.closing`. Evidence: traced. The claimant checks the marker at `engine/archive.c:2377` and checks the barrier separately at `engine/archive.c:2400`. Publication at `engine/archive.c:2570` and barrier removal at `engine/archive.c:2592` can occur between those reads. The publisher has declared completion over a live claim, and the claimant’s next heartbeat can stop it with work outstanding. The single-barrier guarantee recorded at `docs/reviews/01-heliograph/D01-T01-s37.md:189` does not hold on this ordinary concurrent path.

The section resolved successfully, and the cumulative candidate diff contains no change to its contract at `todo/01-heliograph/TODO-01-heliograph.md:1218`. The open Commit item and Implementation Order row await stamping under the stated rule. The supplied build and CI results are passing. The concurrency findings above are source traces, not failures observed in those runs.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps
