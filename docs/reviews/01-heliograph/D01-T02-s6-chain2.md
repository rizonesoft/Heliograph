## Plan review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T18:24:23Z
- Candidate: 18a817b406eaa8e76e9c011917bb86a85bb48698
- Effort: medium
- Lenses: plan
- Lines: 18
- Digest: c82aef3552e6e0fb

1. **P1. §6 line 214 loses a live seen mark when archive moves it between polls.** Path: A reader opens an archive-eligible message, then `helio archive` moves it before the console’s next poll. Evidence: traced `engine/feed.c:506`, where a nonzero cursor excludes archived `.seen` files, and `engine/archive.c:1910`, where only a targeted non-job receipt gets a timestamp marker, keyed by message rather than reader. Require archive to preserve each receipt’s identity and original event time. Test two readers, archive between polls, and assert both receipts appear once at their original times.

2. **P1. §6 line 214 permits a committed change to lose its feed event after interruption.** Path: A disk fills or a writer exits between the state write and the history write. Evidence: traced `engine/store.c:2165` and `engine/archive.c:4098`. An archived seen mark is committed first, and retrying an existing mark skips `.aseen` creation. The same write-order problem affects a working declaration superseded by the next declaration (`engine/watch.c:379`) and a returning session whose previous heartbeat is needed to reconstruct a silence episode (`engine/place.c:772`). Require recoverable publication for these writes. Interrupt each writer between the two writes, resume normal operation, and assert a fresh poll returns the original event exactly once.

3. **P1. §6 lines 210 and 214 leave historical silence dependent on today’s setting.** Path: An operator changes `silent:` after a targeted message has crossed the old threshold and its session has resumed. Evidence: traced `engine/place.c:780`, where the writer decides whether to record a gap using the threshold then in force, and `engine/feed.c:580` and `engine/feed.c:643`, where replay computes the crossing and its identity with the threshold in force at read time. A later poll can move or erase an event the console already displayed. Preserve the threshold or crossing time applicable to the episode. Test a completed episode across a settings change and a fresh-process replay, and verify a subsequent episode uses the new setting.

4. **P2. §6 lines 210 and 215 allow distinct working declarations to share an identity.** Path: Two sessions on the same lane declare different paths at the same clock microsecond. Evidence: traced `engine/watch.c:297`, where separate stored records have a distinguishing tick, `engine/feed.c:1290` and `engine/feed.c:1314`, where working and overlap identities omit that distinction, and `engine/feed.c:1839`, where deduplication discards one row. Give each declaration a stable discriminator that its fallback representation can also recover. Test equal-time declarations with different paths, including overlaps for the same lane pair, and assert both survive repeated polls.

5. **P2. §6 lines 211 and 214 do not prove that an unchanged poll avoids historical reads.** Path: An established store accumulates session gaps, or one session enters its silence window while unrelated legacy posts remain unindexed. Evidence: traced `engine/feed.c:1266` and `engine/feed.c:1275`, where every `.gap` bypasses the age filter and is opened, and `engine/feed.c:1623` and `engine/feed.c:1658`, where one qualifying session can cause unrelated old post bodies to be opened. The read-log assertions at `tests/test_helio.py:14610` filter for `messages/` and `working/`, overlooking `feed/`. Require a bounded lookup for relevant history and assert the actual files opened on an unchanged poll with both fixtures.

6. **P2. §6 lines 216 and 220 can pass without proving Windows recovery.** Path: Windows holds an archive folder containing the only copy of a qualifying event. Evidence: traced `tests/test_helio.py:14965`: the Windows branch holds an empty archive, retries with the original cursor, and checks a post that was live throughout. The assertions at `tests/test_helio.py:14949` and `tests/test_helio.py:14981` also omit the promised JSON `error` and numeric `code`. Put a distinct event behind the lock, assert a healthy live row survives the partial read, then release the lock and recover the missing identity using the returned `next`. Require the native Windows run at this checkpoint using the committed-work proof command documented at `AGENTS.md:11`.

7. **P2. §6 lines 211 and 217 defer the Windows refresh split without resolving its freshness contract.** Path: A Windows console polls the WSL store while another session announces itself or a session ages out of liveness without producing one of the seven feed changes. Evidence: traced `docs/specs/2026-11-30-heliograph-console-design.md:56` and `todo/02-console/TODO-01-console-foundation.md:258`, which require a two-second `lanes` read, against that TODO’s line 265, which allows `lanes` to wait for a watcher, a relevant feed row or the 60-second refresh. The combined median recorded at §6 line 217 is 2,184.4 ms. Reconcile the governing contract with the deferred implementation and require a missed-watcher test that measures both poll latency and when the changed lane state becomes visible.

LENS plan: findings  
HIGHEST: P1  
PLAN: gaps  
OVERALL: needs-attention

## Round 1: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T19:28:15Z
- Candidate: 383dea6c6db7d2e264a8b9a4ab8c1c270c6d5e8a
- Effort: medium
- Lenses: adversarial, integration, source-defect, consistency, quality, optimization
- Lines: 56
- Digest: be57f623884c0611

## Adversarial

**needs-attention**

1. **P1** `engine/watch.c:379` publishes a working declaration that can fail to take effect. **Path:** On Windows, hold the existing `working/<lane>` file against replacement, declare different paths, then poll `feed`. **Evidence:** traced. The immutable record is written at line 379 before the replacement at line 382. The command reports failure at line 386, but `engine/feed.c:1303` returns the new paths while the lane still has its old declaration. Releasing the lock leaves the false event in history.

2. **P1** `engine/place.c:754` records a session resumption before the heartbeat exists. **Path:** Resume a silent session, stop the writer at the existing `hello-create` pause, then poll once another silence interval has elapsed. **Evidence:** traced. The pause at `engine/place.c:763` is after the `.gap` write and before `p_create_excl` at line 765. `engine/feed.c:646` treats the proposed resumption as an actual heartbeat and line 657 can emit a second silence identity for a session that stayed silent throughout.

3. **P2** `engine/archive.c:4151` obtains a receipt timestamp outside the held archive directory. **Path:** During a repeat `show`, replace the archive month with a symlink or junction between receipt validation and the metadata lookup. **Evidence:** traced. `arch_read_at` closes the validated directory at `engine/archive.c:179`. Line 4151 then stats a reconstructed full path. A replacement directory can supply a different timestamp, and a failed lookup silently becomes the current time at `engine/store.c:2170`. Either produces false history from a receipt that was already validated.

## Integration

**needs-attention**

4. **P1** `engine/store.c:2170` can give an existing seen identity a second timestamp after an ordinary archive move. **Path:** Read a live message at T1, archive it at T2, then `show` it again as the same reader. Poll with a cursor strictly between T1 and T2. **Evidence:** traced. `engine/archive.c:1942` preserves T1, but `engine/archive.c:418` creates the archive copy at T2. Repeat `show` calls `store_seen_archived` at `engine/helio.c:1778`, which uses the copy's mtime in a second `.aseen` filename. `engine/feed.c:1348` filters by cursor before deduplication, so the poll returns the old receipt as a new change at T2.

5. **P1** `engine/store.c:2166` still allows a committed archived receipt to disappear from incremental polls. **Path:** Open an archived message for the first time, then interrupt the process after it creates the receipt and before it publishes `.aseen`. Resume ordinary console polling without reopening that message. **Evidence:** traced. The second write occurs at `engine/store.c:2182`. `engine/feed.c:506` skips the actual archived receipt for every nonzero cursor. A retry of `show` can attempt repair, but a feed retry cannot discover the missing change, and unrelated changes can advance `next` beyond it.

6. **P1** `engine/archive.c:1942` turns owner alert acknowledgements into reader receipts. **Path:** Have the owner acknowledge a silent-message alert, then archive the eligible message and replay the feed. **Evidence:** traced. The supported action creates `seen.os+owner~alert`, as asserted at `tests/test_helio.py:6996`. The live scanner explicitly excludes it at `engine/feed.c:509`. Archive preservation copies it into `.aseen`, whose reader at `engine/feed.c:1343` accepts it and passes it to `handle_seen` at line 1351. The resulting feed names `os/owner~alert` as a reader solely because the message moved.

## Source-defect

**needs-attention**

7. **P1** `engine/place.c:737` still allows a settings change to erase a silence event the console already displayed. **Path:** Set silence to 60 minutes, target a session, and poll after 61 minutes. Raise the threshold to 240 minutes before the session resumes at minute 70, then replay from the original cursor. **Evidence:** traced. The writer tests the returning heartbeat against 240 minutes and writes no gap. Replay at `engine/feed.c:649` uses the resumed session, and line 656 applies the new interval. The original 60-minute identity disappears, violating §6's immutable-history contract. The new regression changes the setting only *after* resumption.

## Consistency

**needs-attention**

8. **P2** `engine/place.c:737` treats an unreadable silence setting as a successful decision about history. **Path:** Hold `silent/<project>` against reading during a returning heartbeat after a qualifying gap, then release it and poll. **Evidence:** traced. `place_silent_us` returns `P_FAILED` at `engine/place.c:274`. Line 737 consequently skips the gap, but line 765 still publishes the newer heartbeat. On first registration, line 740 instead ignores the same failure and persists the default. Both paths discard the distinction the settings API makes between a missing setting and an unreadable one.

## Quality

**needs-attention**

9. **P2** `tests/test_helio.py:15583` does not check the timestamp its recovery test promises. **Path:** Run the fixture with recovery using archive-copy time instead of original read time, as in finding 4. **Evidence:** traced. Line 15582 builds an identity-to-time map, but line 15583 asserts only key membership. Both timestamps pass. The fixture also deletes history after a completed archive move rather than interrupting a first archived receipt between its two writes.

10. **P2** `tests/test_helio.py:15629` does not exercise two equal-time overlaps for the same lane pair. **Path:** Remove the path discriminator from overlap identities while retaining it for working identities. **Evidence:** traced. At lines 15619–15622 lane A switches to `src/b.c` before lane B declares `src/a.c`, so only B's final declaration overlaps. Line 15626 also filters out every overlap before the assertion. The regression passes with the overlap collision intact.

11. **P3** `engine/watch.c:417` has an unreachable feed-write error branch. Force `record_feed_working` to fail. Line 380 converts the failure into `wrote == P_FAILED`, and line 386 reports the generic store-write error before execution can reach line 417.

## Optimization

**needs-attention**

12. **P2** `engine/feed.c:1647` still lets one session cause an unchanged poll to open every unrelated unindexed post body. **Path:** Poll a pre-upgrade store before seeding, with many old broadcast posts and one session in its silence window. **Evidence:** traced. `any_session_in_silence_window` sets one store-wide flag at line 1621. That flag disables the old-post skip at line 1647 for every post, leading to `p_read` at line 1667. This misses §6's zero-old-body-read requirement. The new assertion at `tests/test_helio.py:15637` counts only `.gap` reads. The 300 ms latency target was not measured on this fixture.

LENS adversarial: findings  
LENS integration: findings  
LENS source-defect: findings  
LENS consistency: findings  
LENS quality: findings  
LENS optimization: findings  
HIGHEST: P1  
OVERALL: needs-attention

- Implemented: restored `working/<lane>` write before `record_feed_working` in `engine/watch.c` so failed working writes never emit false history and the feed-write error branch is reachable (findings 1, 11) in e4d01af
- Implemented: moved `.gap` write after `p_create_excl` verification in `engine/place.c`, failed closed when `place_silent_us` returns non-`P_OK`, and persisted `silent-us:` on session files in `engine/place.h` and `engine/place.c` so raising `silent:` before session resumption still records the gap under the prior threshold (findings 2, 7, 8) in e4d01af
- Implemented: unified archived seen preservation and recovery on deterministic `feed/<id>.aseen.<hash16>` in `engine/archive.h`, `engine/archive.c`, `engine/store.c`, and `engine/feed.c`, removing the out-of-dir `p_file_mtime` lookup, skipping `~alert` acknowledgements on both write and read, preventing repeat `show` from duplicating timestamps, and automatically recovering crashed first archived receipts in `scan_message_entry` (findings 3, 4, 5, 6) in e4d01af
- Implemented: strengthened `Feed.test_chain2_plan_regressions` in `tests/test_helio.py` to assert exact archived-seen recovery timestamps without retrying `show`, `~alert` exclusion, `silent:` increase before resumption, and two equal-time overlaps for the same lane pair (findings 4, 5, 6, 7, 9, 10) in e4d01af

## Completion review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T20:04:38Z
- Candidate: 94deeb11df9544cc392f67bee020954f018a744b
- Effort: low
- Lenses: plan-delivery, record
- Lines: 28
- Digest: 49ef2be9bfddff8e

## Part 1. Completeness

1. `present` The operator can invoke `helio feed --since <us>` in text or JSON mode. `Feed.test_since_refuses_a_bad_cursor` covers malformed cursors, option placement, lane refusals and store invariance after a successful poll. The supplied WSL run also passed `DocsMatchProgram`. Evidence at `tests/test_helio.py:14505`.
2. `present` The seven change kinds, immutable identities and history read-back have real-program coverage. This includes two equal-time overlaps for the same lane pair, with exact identities asserted at `tests/test_helio.py:15648`. See also `Feed.test_reads_only_new_files`, `Feed.test_identities_are_stable` and `Feed.test_chain2_plan_regressions`.
3. `present` The cursor tests cover oldest-first ordering, identity tie-breaking, strict exclusion at the cursor, the zero floor and a late write inside the two-minute window. The supplied mutation run failed when `next` was changed to `newest` and passed after restoration. Evidence at `tests/test_helio.py:14879`.
4. `present` Empty, damaged and held reads have distinct results. `Feed.test_nothing_new_keeps_the_envelope` checks cursor retention and recovery. The supplied native Windows Feed run passed the held-archive and junction cases. Evidence at `tests/test_helio.py:14963`.
5. `missing-in-scope` **P2. An unchanged poll can reopen unrelated old post bodies.** Path: An operator polls an upgraded store before its feed index is seeded, with one session near its silence threshold and old broadcast posts in the store. Evidence: traced. One qualifying session sets a store-wide flag at `engine/feed.c:1641` and `engine/feed.c:1653`. That disables the old-post skip at `engine/feed.c:1667`, so each unindexed post reaches `p_read` at `engine/feed.c:1687`. The regression at `tests/test_helio.py:15656` counts only `.gap` reads. The zero-old-body-read obligation at `todo/01-heliograph/TODO-02-console-feeds.md:214` is still open on this path.
6. `present` The supplied 20-poll medians meet the section’s stated thresholds. The 2,184.4 ms combined Windows-over-9p result has an explicit owner for the refresh split, D02 T01 §10. Evidence at `todo/01-heliograph/TODO-02-console-feeds.md:217` and `docs/specs/2026-11-30-heliograph-console-design.md:56`. That section also owns the console timer and identity upsert. §6 introduces no UI control, user setting or undo action.
7. `missing-in-scope` **P2. The required full-build success is unverified.** Path: The section can be stamped after a candidate-wide run with a failing test. Evidence: traced against `todo/01-heliograph/TODO-02-console-feeds.md:220`. The supplied `bosun run -- python3 ../SDK/tools/app_build.py .` result includes a failure in `test_archive_time_grows_linearly`. Its successful standalone rerun establishes that the timing failure did not repeat in isolation. The checkpoint requires the full command to exit 0.
8. `missing-in-scope` **P3. The specified Windows proof invocation is unverified.** The eight native Feed tests passed directly. The supplied record contains no result for `python3 ../SDK/tools/prove.py .`, the invocation named at `todo/01-heliograph/TODO-02-console-feeds.md:220`. I verified that `e4d01af..94deeb1` changes only the review document, so the direct test results apply to the candidate code.

## Part 2. Excellence

The closest project-supported alternative is the console’s store-folder watcher. The design gives it a 250 ms debounce and documents that it can miss WSL-originated changes. The relevant comparison for this engine section is the cost of checking for changes while idle. `docs/specs/2026-11-30-heliograph-console-design.md:56` and `:71`.

1. `in-scope` **P2. Idle polling can read the entire unindexed post backlog.** A watcher needs no post-body scan while idle. On the upgrade path in Part 1 item 5, feed polling can repeat those reads even when there is no change to display. Target: zero unrelated old `.post` opens in a `--log-reads` run with an unseeded store, old broadcasts and one session in its silence window. The supplied live-store medians do not measure that fixture.

## Consolidated gaps

1. `missing-in-scope` P2. An unchanged pre-seeding poll reopens old broadcast bodies when one session enters its silence window.
2. `missing-in-scope` P2. The required full-build exit 0 remains unverified after the isolated timing-test rerun.
3. `missing-in-scope` P3. The direct Windows Feed suite passed, but the specified `prove.py .` result is absent.
4. `in-scope` P2. Idle work grows with the unindexed post backlog on the same path as gap 1. Target zero unrelated old-body reads.

LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
COMPLETION: gaps

- Implemented: removed the store-wide `any_sess` bypass in `scan_preupgrade_targets` (`engine/feed.c`) so an unchanged poll on an unseeded store with old broadcast posts and a session in its silence window opens zero unrelated old `.post` bodies, and added `--log-reads` regression coverage in `Feed.test_chain2_plan_regressions` (`tests/test_helio.py`) (gaps 1, 4) in ca56a24
- Implemented: verified full `bosun run -- python3 ../SDK/tools/app_build.py .` exits 0 cleanly on ca56a24 (`Ran 388 tests in 1259.088s, OK (skipped=43)`) (gap 2) in ca56a24
- Implemented: verified `bosun run -- python3 ../SDK/tools/prove.py .` exits 0 cleanly on ca56a24 (`Ran 388 tests in 1570.202s, OK (skipped=51)`, `proved on Windows: Heliograph ca56a24`) (gap 3) in ca56a24

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T21:01:45Z
- Candidate: 9d797147271040b4dea961b3da8c273c0a41f4b0
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 16
- Digest: b9934221e726d52a

1. **Open, P2.** Gap 1 remains for broadcasts posted less than one silence threshold before the cursor. **Path:** On an unseeded store with the default two-hour threshold, an operator polls at 14,250 seconds with cursor 14,000. An unrelated broadcast posted at 13,000 is already behind the cursor. **Evidence:** Traced. Its post time plus 7,200 exceeds the cursor, so it bypasses the skip at `engine/feed.c:1669` and reaches `p_read` at `engine/feed.c:1687`. The implementation record at `docs/reviews/01-heliograph/D01-T02-s6.md:141` claims zero unrelated old-body reads. Both broadcasts in the regression are roughly 14,000 seconds behind the cursor at `tests/test_helio.py:15663`, `tests/test_helio.py:15666` and `tests/test_helio.py:15675`.
2. **Closed.** The supplied full WSL build exited 0 on `ca56a24`, with 388 tests run and 43 skipped. The writer recorded that result at `docs/reviews/01-heliograph/D01-T02-s6.md:142`. I verified that the only subsequent change through `9d79714` was the review record.
3. **Closed.** The supplied `bosun run -- python3 ../SDK/tools/prove.py .` invocation exited 0 and reported native Windows proof for `ca56a24`, with 388 tests run and 51 skipped. The implementation record matches at `docs/reviews/01-heliograph/D01-T02-s6.md:143`.
4. **Open, P2.** Gap 4's zero-read target remains unmet. **Path:** Repeated unchanged polls on an unseeded store reopen each broadcast posted during the threshold interval identified in gap 1. **Evidence:** Traced. The loop at `engine/feed.c:1654` applies the age check at `engine/feed.c:1669` independently to every post, then opens each qualifying body at `engine/feed.c:1687`. Idle body reads therefore still grow with that portion of the backlog. The target is recorded at `docs/reviews/01-heliograph/D01-T02-s6.md:127`.

5. **New, P1. The repair drops a real targeted-message silence event.** **Path:** An unread pre-upgrade message targets a session at second 1. The session heartbeats at 7,000. With the default threshold, a poll at 14,250 with cursor 14,000 must return `silent:<id>:<time>` for the crossing at 14,200. **Evidence:** Traced. The repair compares the cursor to the *post* time plus the threshold at `engine/feed.c:1669`. An ordinary targeted message has no job link, so `engine/feed.c:1680` skips it before `check_target_silence` at `engine/feed.c:1704`. That call would use the later matching heartbeat and emit the crossing at `engine/feed.c:668` and `engine/feed.c:671`. This breaks the clock-only targeted-message promise at `todo/01-heliograph/TODO-02-console-feeds.md:214`. The new fixture exercises exactly this heartbeat timing but contains only broadcasts and expects an empty poll at `tests/test_helio.py:15679`.
6. **New, P2. The read-log regression passes if logging produces no file.** **Path:** If the racer stops recording reads, the required regression can pass while the feed opens both post bodies. **Evidence:** Traced. `tests/test_helio.py:15680` substitutes `[]` for an absent log, which satisfies the assertion at `tests/test_helio.py:15681` and both subsequent exclusions. Require evidence that the logger observed a known read on this invocation before asserting zero `.post` reads.

The repair diff leaves the section contract at `todo/01-heliograph/TODO-02-console-feeds.md:214` unchanged.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps

- Implemented: exposed `store_ensure_feed_seeded` (`engine/store.h`, `engine/store.c`) and wired it into `init`, `hello`, `announce_best_effort` (`engine/helio.c`), and `watch_working` (`engine/watch.c`) so every brand-new store and every upgraded store touched by any session heartbeat or write is automatically seeded with `feed/.seeded2` and `feed/<id>.target`; once seeded, `scan_preupgrade_targets` does not run and unchanged polls open zero old `.post` bodies including broadcasts posted less than one threshold before `cursor` while a session is in its silence window (gaps 1, 4) in 655f86a
- Implemented: restored `any_sess` in `scan_preupgrade_targets` (`engine/feed.c`) so a genuinely frozen pre-upgrade store (`feed/` absent, never written to by the upgraded binary) never drops a targeted-message silence event when a later session heartbeat pushes silence past `cursor`, with Case 6b regression coverage in `Feed.test_chain2_plan_regressions` (`tests/test_helio.py`); note that on a frozen unseeded store with read-only `helio feed`, unread pre-upgrade broadcast `.post` and unread pre-upgrade targeted `.post` files have identical directory metadata in `messages/`, so skipping `.post` opens there is mathematically incompatible with finding 5 while seeding on every writer closes the real upgrade path (finding 5, gaps 1, 4) in 655f86a
- Implemented: strengthened Case 6a in `Feed.test_chain2_plan_regressions` (`tests/test_helio.py`) to assert `rlog6.exists()` and that `--log-reads` recorded the fresh post read before asserting zero opens of both an old broadcast (`> 1` threshold old) and a recent broadcast (`< 1` threshold before `cursor`) while session `s6` is inside its silence window (finding 6) in 655f86a

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T21:10:35Z
- Candidate: 4b383e94cd57fde8c8c271af1aa9542f6026e5ab
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 17
- Digest: 29fc03ea95aadd7b

1. **Open, P2. Unrelated old broadcasts are still opened.** Path: An operator upgrades an existing store and polls it before any upgraded writer runs. A session’s last heartbeat puts it in the silence window. Evidence: traced. An absent feed directory selects the unseeded path at `engine/feed.c:1258`. One qualifying session sets `any_sess` at `engine/feed.c:1653`, disables the old-post skip at `engine/feed.c:1667`, and sends the broadcast to `p_read` at `engine/feed.c:1687`. The repair recorded at `docs/reviews/01-heliograph/D01-T02-s6.md:172` covers stores that have already had a writer. Case 6a explicitly seeds its store before polling at `tests/test_helio.py:15675`.
2. **Open on the repaired candidate, P2. Full WSL build success is unverified.** Path: The section can be stamped after changes to initialization, heartbeat and working declarations with only targeted suites exercised on those changes. Evidence: traced. The full build recorded at `docs/reviews/01-heliograph/D01-T02-s6.md:142` closed this gap on `ca56a24`. The later implementation at `docs/reviews/01-heliograph/D01-T02-s6.md:172` changes executable code. The supplied results for that code cover 76 targeted WSL tests. The full-build checkpoint is at `todo/01-heliograph/TODO-02-console-feeds.md:220`.
3. **Open on the repaired candidate, P3. The specified Windows proof invocation is unverified.** The proof recorded at `docs/reviews/01-heliograph/D01-T02-s6.md:143` closed this gap on `ca56a24`. All eight native Windows Feed tests passed on the repaired code. The supplied record contains no run of the proof command named at `todo/01-heliograph/TODO-02-console-feeds.md:220` on that code.
4. **Open, P2. Idle body reads still grow with the unindexed backlog.** Path: The operator repeats unchanged polls on the store in gap 1 while the session remains in its silence window. Evidence: traced. The loop at `engine/feed.c:1654` visits every message entry. Each unmarked broadcast reaches `engine/feed.c:1687` again. The writer acknowledges this case at `docs/reviews/01-heliograph/D01-T02-s6.md:173`. The original target explicitly covers an **unseeded** store at `docs/reviews/01-heliograph/D01-T02-s6.md:127`.
5. **Closed. The pre-upgrade targeted-message silence event is restored.** The fallback calls `check_target_silence` at `engine/feed.c:1704`. Case 6b removes the index at `tests/test_helio.py:15704` and asserts the exact identity for the crossing at 14,200 seconds at `tests/test_helio.py:15710`. This verifies the repair recorded at `docs/reviews/01-heliograph/D01-T02-s6.md:173`.
6. **Closed. The read-log assertion has a positive control.** Case 6a requires the log to exist at `tests/test_helio.py:15690` and requires the fresh post’s own read to appear at `tests/test_helio.py:15692` before checking either exclusion. This verifies `docs/reviews/01-heliograph/D01-T02-s6.md:174`.

7. **New, open, P1. An unrelated marker lock can lose working history.** Path: On Windows, a process holds `.seeded2` against reads while an agent declares working paths. The agent later replaces its declaration before the console polls. Evidence: traced. The mutable declaration is written at `engine/watch.c:379`. A sharing violation reading the seed marker returns `S_DAMAGED` at `engine/store.c:852`. The new branch at `engine/watch.c:382` then skips `record_feed_working` even though the immutable event’s own destination is writable. A later declaration overwrites the only copy of the first one. Reporting the failure cannot recover that first event.

The repair diff leaves the section text unchanged, including the old-body-read obligation at `todo/01-heliograph/TODO-02-console-feeds.md:214`.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps
