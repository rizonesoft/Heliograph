## Plan self-check:

1. Yes: `racer --log-reads` shows every read, so a cache that is never used, never compared or always trusted each fails a named test; the 2 s and 10 s limits are measured on the live store.
2. Yes: every cache failure means no cache, with the answer, exit code and standard error of `HELIO_CACHE=off`; a wait past its limit is exit 1 with what it read saved.
3. None known. The one risk of a stale answer, a job archived meanwhile, is kept out by `live_post` always reading the store.
4. Read today: `fill_inbox`, `wait_for_work` and `run` in `engine/helio.c`, `store_open`, `event_of_len`, `store_message_live`, `live_post`, `make_ex` and `store_job` in `engine/store.c`, `p_list_times` and `p_write` in `src/plat_windows.c`; opens per command were counted on the live store with a preloaded shim.
5. `Current state` figures were measured on 2026-12-20 from Windows and WSL; the paths named exist, except `engine/cache.c` and `engine/cache.h`, which the section makes.
6. The store's format does not change, so older programs and WSL sessions share it as before; a cache of another format line counts as empty.
7. Empty, cut short, edited, oversized and foreign cache files have cases; a name with a space or control character is not cached.
8. No lock: whole file by rename, eight programs at once tested.
9. Both systems run the same code and tests through `HELIO_CACHE`; `p_remote` is Windows only.
10. A link or junction in place of the cache folder means no cache, tested on each system; the cache folder is beside the installed program, outside the repository.
11. Yes, each item has one action, a path, a falsifiable `Done when:` and a cheaper substitute.
12. Yes, in the design, limit and recovery paragraphs and their items.
13. Yes, all four parts, with a forger running as the same user named as outside it.

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-5
- Run: 2026-12-19T23:04:39Z
- Candidate: ee584e6624ae3d0ecffb7df677ed08e800266703
- Effort: medium
- Lenses: plan
- Lines: 26
- Digest: 52335ff4ea4faaad

1. **P1.** The cache can conceal damage to a real store file. Section lines 646, 650 and 669 explicitly accept old bytes when the modification time matches, even when the file's contents have changed. Path: a network filesystem with coarse timestamps, a restored store, or a truncated file retaining its timestamp can supply different bytes under the same name and time. Evidence: traced `src/plat_windows.c:719-726` and `src/plat_linux.c:457-469`, which supply timestamps without file lengths, and `docs/specs/2026-11-23-heliograph-design.md:34`, which requires truncated messages and steps to be reported as damaged. Add file length to validation, define how timestamp-preserving replacements invalidate entries, extend the threat model accordingly, and replace the stale-answer acceptance test with a correctness test.

2. **P1.** Cache cleanup can delete unrelated files. Section lines 652, 656, 673 and 675 authorize deletion by extension inside a user-selected folder. Path: a user points `HELIO_CACHE` at an existing directory containing another application's old `.part` files, or the installation's cache directory contains unrelated `.cache` files. Evidence: traced `tools/win_install.py:1739-1745`, which currently removes individually owned paths. Require an exact Heliograph-owned naming scheme for final and temporary files, safe directory containment during cleanup, and tests preserving foreign files with both extensions. Separate the empty-directory removal test from the foreign-file preservation test.

3. **P1.** The threat model omits cache sharing violations and their effect on store errors. Section lines 650, 661 and 672 promise transparent fallback without addressing the platform's shared hold tracking. Path: Windows antivirus or a concurrent reader holds the cache during a load or replacement. Evidence: traced `src/plat_windows.c:113-118,218-242` and `engine/helio.c:125-140,1720-1734`. A cache refusal can consume the store's retry allowance or turn genuine damage into a held-store response. Add cache file and directory locks to the model, isolate cache failure accounting from store accounting, and test a held cache alongside both healthy and damaged stores.

4. **P1.** An interrupted wait can publish partial results or conceal genuine errors. Section lines 654 and 674 specify an empty timeout answer without defining how an interrupted scan is distinguished from damage, a held store or a completed scan. Path: a slow network read reaches the deadline after finding an urgent message or encountering a damaged file. Evidence: traced `engine/helio.c:1592-1607,1717-1739`, where accumulated rows and trouble are processed before timeout. Add a distinct interrupted-scan result, define error precedence and discard incomplete output before returning timeout. Test partial rows, genuine damage, held files and JSON responses at the deadline.

5. **P2.** The wait deadline does not cover all expensive operations. Section lines 654 and 674 limit message reads alone. Path: a Windows session spends its timeout listing the share, loading delivery records, reading a long event chain or saving a cache to a slow disk. Evidence: traced `engine/helio.c:1713-1719`, `engine/store.c:105-113,577-585` and `src/plat_windows.c:675-726`. Define the deadline across the complete pass, including the permitted overrun for an outstanding filesystem operation, and exercise delays outside post reads. The current checkpoint can pass while a real wait still substantially exceeds its limit.

6. **P2.** The zero-open acceptance criterion contradicts the required live-store check. Section lines 650, 665 and 670 require both no unchanged post opens and an uncached `live_post`. Path: the second inbox contains a visible open job. Evidence: traced `engine/store.c:469-475,581-586`, where `live_post` reads the unchanged `.post` through `event_of`. Define the permitted live-validation reads separately and instrument actual post opens. The same-time text substitution test does not establish the stated open count.

7. **P2.** Output equality cannot prove the cache is connected to every intended command or excluded from writers. Section lines 652, 666 and 670 allow an implementation that caches only inbox to pass the remaining equality checks. Path: Windows users run `summary`, `lanes`, `log`, the hook or `wait`, or use a job-changing command with a populated cache. Evidence: traced the separate opening paths at `engine/helio.c:1713,2433-2443,2701-2709,3564-3578`. Require observable hit and bypass assertions per command, including a missing daily summary, the `lanes` snapshot semantics, `check` and job mutations. Exercise automatic UNC and mapped-drive selection, local Windows and WSL defaults, explicit override and `off`.

8. **P2.** The cache has no specified resource bounds or recovery proof for oversized stores. Section lines 650, 672 and 674 refer to a size limit without defining it or the behavior when valid messages exceed it. Path: a growing store exceeds the whole-file cache budget, or a cache read exhausts memory. Evidence: traced `engine/store.c:110-113,219` and `engine/helio.c:1589-1599`, which already enforce store limits and propagate allocation failures. Specify bounded decoding, allocation and retention, preserve uncached command behavior on exhaustion, and test a valid oversized working set and repeated interrupted waits against that limit.

9. **P2.** The periodic-save requirement has no independent crash-recovery proof. Section lines 650, 656 and 674 can pass with saving only on normal close, because each timed-out wait closes its store. Path: the mod window closes or a user kills a cold read before completion. Evidence: traced `engine/helio.c:1717-1719` and `mods/heliograph/hooks/register.tsx:194`. Kill a controlled slow reader after a periodic save and before close, verify that the next process reuses completed entries, and verify that an interrupted replacement preserves the previous complete cache.

10. **P2.** The Windows wake checkpoint can pass without an automatic wake. Section lines 667 and 677 accept a timestamp in `given/` as proof. Path: an ordinary Windows user submits a prompt and the hook delivers the message while the background wait is broken. Evidence: traced `mods/heliograph/hooks/register.tsx:249-254,382-390`, where both automatic submission and hook attachment record delivery. Require an idle window with no intervening user prompt, evidence of the automatic submission for the exact message and session, and its matching receipt within ten seconds.

11. **P3.** The documentation checkpoint does not establish the new setting contract. Section line 676 relies on `DocsMatchProgram`, whose existing command and option checks at `tests/test_helio.py:13047-13140` do not establish `HELIO_CACHE` precedence, automatic selection, storage location, cleanup or measured timings. Add explicit assertions for the new documentation and record reproducible cold and warm measurements.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention
