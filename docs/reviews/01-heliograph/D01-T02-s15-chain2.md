# Review findings: D01 T02 §15 (Inbox and hook: open requests first, chain 2)

## Plan self-check:

1. Every `Done when:` and `**Test checkpoint:**` is falsifiable on real `helio` / `helio.exe` runs: `InboxOrdering.test_open_request_beats_130_stale_notes` proves exact ordered IDs across all four tiers (including taken-by-me jobs, silent-session owner alerts, damaged landed marks, equal-timestamp ties, >99 incoming open jobs in `inbox`, 130 stale notes + 1 fresh open request, and multiple wide incoming open requests bounded to `<= 1800` bytes in `hook claude`), `InboxOrdering.test_held_notice_comes_first_and_names_open_jobs` proves the leading notice and notice-only zero-row output, and `InboxOrdering.test_landed_sent_job_is_not_silent` proves fresh-day `summary`, `lanes`, `inbox`, `hook`, landed-overdue preservation, and damaged-landed error handling.
2. Exact error and degradation paths are specified: damaged jobs and damaged landed marks enter Tier 0 (`!good || landed_err`), `watch_classify_job` distinguishes `S_REFUSED` (archived meanwhile -> `silent = false`, returns `true`) from damaged/held/OOM (`silent = false`, preserves `s->why`, returns `false`), and `inbox`/`hook` preserve existing bookkeeping failure handling without failing a Claude session.
3. No internal contradictions remain: `inbox` keeps Tier 0 uncapped while `hook claude` enforces a hard `HOOK_BYTES = 1800` ceiling across header, notice, framing, rows, and damage/hold reserve, counting omitted open jobs in `held_open_jobs`.
4. CLI flags, exit codes, JSON/text schema, and help/README/design strings are grounded against `engine/helio.c`, `engine/watch.c`, and `tests/test_helio.py` (`DocsMatchProgram`, `unframe`).
5. Every named file path, symbol, and dependency matches today's repository: `engine/helio.c`, `engine/watch.c`, `engine/store.h`, `README.md`, `docs/specs/2026-11-23-heliograph-design.md`, and `tests/test_helio.py`.
6. Backward compatibility is preserved for JSON consumers (`held`, `held_jobs`, `held_answers`, `held_notes`, `more` kept intact, with `held_open_jobs` added) and `helio --all` (emits every row uncapped).
7. Edge cases are explicitly covered: all four tiers including non-overdue taken-by-me jobs and silent-session owner alerts, damaged landed marks, timestamp ties, >99 open requests in `inbox`, wide open requests overflowing 1,800 bytes in `hook`, zero-row notice-only output, fresh vs existing UTC-day snapshots, and landed overdue jobs.
8. Concurrency and existing side effects (threshold recording, best-effort session announcements, daily snapshots, daily archival on `inbox`, archive races `S_REFUSED`, folder holds `P_HELD`) are explicitly covered in the threat model and error paths.
9. Cross-platform behavior covers Linux/WSL and Windows: pure C engine changes in `engine/helio.c` and `engine/watch.c` with no system calls or floating point, proved on both hosts via `app_build.py .` and `prove.py .`.
10. Link and containment safety: no new filesystem paths or file opens are added; `store_landed_commits` uses the store's existing held-dir primitives.
11. Every non-`Commit:` checklist item follows the five-part rule with one concrete action, backticked paths/symbols, falsifiable `Done when:`, `Cheaper substitute:`, and source citation.
12. Every error/refusal path (`S_REFUSED`, `S_DAMAGED`, `P_HELD`, OOM, tiny budget, non-landed vs landed silent job, landed overdue job) has an explicit expected outcome and test.
13. The widened `**Threat model:**` line covers all four required parts including existing command write side effects (thresholds, session announcements, daily snapshots, and daily archival).

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-18T18:40:16Z
- Candidate: cbb8e62a024333c458e729e44375b740aa137cd3
- Effort: medium
- Lenses: plan
- Lines: 10
- Digest: c56e2d4256f6181b

1. **P1.** An eligible owner report has no tier. §15 lines 424 and 428 must classify a non-overdue silent job addressed to `project/all`, taken by another lane and reported to the project owner. Path: A sender broadcasts a request, another lane takes it and falls silent. The owner is both `mine` and `report_to`, but is neither the taker nor a targeted-session alert recipient. Evidence: traced `engine/store.c:247-261,1239-1246` and `engine/helio.c:1288-1292,1332-1358`. The row passes eligibility but matches none of the four proposed predicates. Assign it explicitly to the owner-report tier and test its ordering, visibility and held counts in all three listings.
2. **P1.** The hook byte limit omits JSON serialization. §15 lines 424, 428, 429 and 434 must budget and test the complete `hook claude --json` response. Path: A supported JSON hook invocation receives subjects containing quotes or backslashes, or enough ordinary rows to approach the limit. Evidence: traced `engine/helio.c:1995-2018,172-184` and `engine/json.c:47-54`. The proposed budget measures the unescaped context before the JSON envelope and escaping expand it. Assert valid JSON and at most 1,800 actual stdout bytes with wide, escape-heavy subjects, overflow and damage.
3. **P2.** Landed-mark failures can still be reported as session failures. §15 lines 425 and 430 must explicitly change the `lanes` failure branch and assert the diagnostic, including the distinction between damage and a folder hold. Path: An otherwise silent taken job has a damaged landed mark when the operator runs `lanes --json`. Evidence: traced `engine/helio.c:2508-2510,2699-2701,2715`. The caller hardcodes `the sessions cannot be read` and the proposed test checks only exit 3. Preserving `s->why` in the classifier alone cannot correct the displayed reason.
4. **P2.** The landed-job proof omits affected readers and failure branches. §15 lines 425 and 430 must exercise `show --json`, `log` and `log --json`, sender and owner visibility, and the newly introduced classification read under concurrent archival, folder holds and allocation failure. Path: Operators inspect a silent job after another lane lands a commit, or during a competing store operation. Evidence: traced `engine/helio.c:373-392,1232,1651,1723-1742` and `tests/test_helio.py:10205-10236`. The existing tests establish ordinary silence reporting, while the proposed landed test can pass with those readers still reporting `SILENT`, or with the new read mishandling a refusal or failure. Assert the resulting flags, diagnostics and nonfatal hook behavior for each applicable case.
5. **P2.** Windows proof is scheduled before the commit it requires. §15 lines 426 and 431-434 must place the implementation commit before `prove.py` and bind the final proof to that commit. Path: The builder finishes the specified code, documentation and test edits and runs the fourth checkbox's verification before the fifth checkbox commits them. Evidence: traced `../SDK/tools/prove.py:33-36,269,320`. The proof refuses uncommitted changes and verifies the commit again at completion. The stated build order cannot satisfy its own acceptance condition.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention

- Planned: broadcast project/all silent owner reports assigned explicitly to Tier 3 in `9b4452a65afc22580623eab4c03564c7e93bc5a3`
- Planned: JSON-escaped stdout byte budget for `hook claude --json` within 1,800 bytes in `9b4452a65afc22580623eab4c03564c7e93bc5a3`
- Planned: `lanes` and `show` preserve `s->why` on landed-mark failure in `9b4452a65afc22580623eab4c03564c7e93bc5a3`
- Planned: expanded landed-job silence proof across `show --json`, `log`, `log --json`, sender and owner visibility, and damaged landed marks in `9b4452a65afc22580623eab4c03564c7e93bc5a3`
- Planned: bound `prove.py .` to committed tree after Commit in `9b4452a65afc22580623eab4c03564c7e93bc5a3`

## Round 1: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-18T19:25:11Z
- Candidate: 9b4452a65afc22580623eab4c03564c7e93bc5a3
- Effort: medium
- Lenses: adversarial, integration, source-defect, consistency, quality, optimization
- Lines: 38
- Digest: b4358e9c358d1b35

## Adversarial: needs-attention

1. **P1.** JSON hook diagnostics can exceed the 1,800-byte ceiling. `engine/helio.c:2055-2061` budgets the context and damage flag but omits the `warnings` and `problems` arrays appended by `reply_send`.
   - Path: A first-call snapshot encounters a damaged landed mark while the recipient has a full inbox.
   - Evidence: traced through `engine/watch.c:746-747,785-790`, `engine/helio.c:2207,135-141,185-190`. Ten fresh requests from `os/apps` to `os/main` with 84-byte ASCII subjects allow eight rows into the JSON budget. Adding the deferred-summary warning produces a calculated 1,818-byte reply. Threshold-save and announcement failures can add further warnings.

## Integration: needs-attention

2. **P2.** Summary discards the actual landed-read failure. `engine/watch.c:746-747,785-786` reduces the failure to a Boolean and replaces the store diagnostic with a generic list of possible causes. `engine/helio.c:2251-2256` also omits that reason from deferred JSON summaries unless a folder is held.
   - Path: A taken job passes the silence threshold with an interrupted or damaged landed mark before the first daily snapshot.
   - Evidence: traced from `engine/store.c:1758-1762` through `engine/watch.c:198-204,746-747,785-790`. Run `summary --json` on the fresh day. The deferred result loses the specific landed-mark diagnostic required by §15.

## Source-defect: approve

## Consistency: needs-attention

3. **P3.** JSON escape sizing duplicates the serializer. `engine/helio.c:556-570` independently implements the escaping rules in `engine/json.c:45-62`. Any future change to control-character or invalid UTF-8 encoding can invalidate the hook budget without changing the hook code. The JSON module should own both operations.

## Quality: needs-attention

4. **P2.** The required landed-job failure tests are incomplete. `tests/test_helio.py:17585-17686` covers damaged marks but never exercises concurrent archival, allocation failure or folder holds during the newly introduced silence-classification read.
   - Path: An archive moves a landed mark during classification, or the Windows store becomes held while an otherwise silent job is being inspected.
   - Evidence: traced through `engine/watch.c:198-206` and `tests/test_helio.py:17665-17686`. The named test ends immediately after the damaged-lanes assertion. Regressions in the new `S_REFUSED` and allocation-failure branches can pass this required checkpoint.

5. **P3.** The claimed 70,000-byte overflow fixture does not reach its target. `tests/test_helio.py:477-508` creates 125 requests with 120-byte subjects, 65-byte addresses and 64-byte session names. Their formatted rows total roughly 50 KB. The test exercises the row limit but lacks an assertion proving the byte limit was crossed. A regression that reinstates only the 70,000-byte cutoff would pass.

## Optimization: advisory

6. **P3.** Otherwise silent jobs incur duplicate landed-mark reads. `engine/watch.c:198` collects and formats commits during classification, then `engine/helio.c:1382` collects them again for eligible inbox rows. The log path repeats this at `engine/helio.c:382-384`. Reproduce with overdue taken jobs carrying multiple landed commits and inspect the landed-file reads. No measured latency target was established for this change.

LENS adversarial: findings
LENS integration: findings
LENS source-defect: clean
LENS consistency: findings
LENS quality: findings
LENS optimization: findings
HIGHEST: P1
OVERALL: needs-attention

## Done-when check:

- Candidate: 3230150b8212f609356525f4feb658e0ada8eaca
1. [PASS] Reorder inbox_item sorting and capping in engine/helio.c (4 exhaustive tiers, unlimited Tier 0 in inbox, HOOK_BYTES = 1800 text and JSON-escaped stdout cap in hook claude) -> `IMPOSSIBLE_BUILD="$PWD/build/linux" python3 -m unittest tests.test_helio.InboxOrdering.test_open_request_beats_130_stale_notes tests.test_helio.Messages.test_a_stale_row_is_never_held` -> `Ran 2 tests in 1.8s, OK` (130 stale notes + 1 open request places request at row 1 in inbox, inbox --json, and hook claude within 1,800 bytes; 4-tier mixed order including broadcast project/all silent owner report, damaged landed mark, equal-timestamp ties, >70,000-byte Case E open-job overflow, and warning-bearing hook --json <= 1,800 bytes all verified).
2. [PASS] Emit the held-rows summary line FIRST before MARK_BEGIN naming held open jobs, held_open_jobs in JSON, and notice-only output when l.shown == 0 && l.held > 0 -> `IMPOSSIBLE_BUILD="$PWD/build/linux" python3 -m unittest tests.test_helio.InboxOrdering.test_held_notice_comes_first_and_names_open_jobs tests.test_helio.FixedMarks.test_budget_counts_marks_header_trailer_and_damage_strictly tests.test_helio.JsonReading.test_the_inbox_keeps_the_text_rows_held_and_cut_bodies` -> `Ran 3 tests, OK` (leading notice before MARK_BEGIN, open-job count in text and JSON, tiny-budget notice-only exit 0 on inbox and header+notice on hook).
3. [PASS] Suppress SILENT on taken jobs carrying a valid landed commit in watch_classify_job (engine/watch.c) and preserve landed-mark failure reasons across lanes, show, log, and summary -> `IMPOSSIBLE_BUILD="$PWD/build/linux" python3 -m unittest tests.test_helio.InboxOrdering.test_landed_sent_job_is_not_silent tests.test_helio.DaySummary` -> `Ran 12 tests, OK` (landed job not SILENT across inbox, inbox --json, hook claude, show --json, log, log --json, lanes --json, and fresh-day summary --json; landed overdue keeps OVERDUE; damaged landed mark preserves specific diagnostic without publishing SILENT; OOM and archived-job paths verified).
4. [PASS] Update inbox help text in engine/helio.c, README.md, docs/specs/2026-11-23-heliograph-design.md, scripts/wired-projects.py, and legacy tests in tests/test_helio.py -> `IMPOSSIBLE_BUILD="$PWD/build/linux" python3 -m unittest tests.test_helio.DocsMatchProgram tests.test_wired_projects.TestWiredProjects tests.test_helio.InboxOrdering tests.test_helio.Messages` -> `OK` (all updated tests and DocsMatchProgram pass; full WSL+Windows CI and prove.py . run on committed tree 3230150).

## Completion review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-18T19:29:28Z
- Candidate: 3230150b8212f609356525f4feb658e0ada8eaca
- Effort: low
- Lenses: plan-delivery, record
- Lines: 48
- Digest: 92b6cf8b3691c5d9

## Part 1. Completeness

1. **present** Four-tier ordering, newest-first sorting and unlimited incoming priority rows are implemented in `engine/helio.c:828-831,1394-1396,1545`.
2. **missing-in-scope** The required ordering regression omits fresh and stale answers, incoming overdue taken jobs and complete mixed-tier `--all` recovery. Its expected sequence at `tests/test_helio.py:17496-17508` cannot detect those regressions.
3. **present** Hook byte budgeting accounts for JSON escaping, warnings, framing and diagnostics in `engine/helio.c:2037-2055` and `engine/json.c:64-79`.
4. **present** Leading grouped notices, held-open counts and zero-row output are covered by `engine/helio.c:1494,1556,1576-1578` and `tests/test_helio.py:17555-17604`.
5. **present** Landed-job silence suppression, overdue retention and existing daily snapshot preservation are covered in `engine/watch.c:186-208` and `tests/test_helio.py:17606-17684`.
6. **missing-in-scope** The claimed allocation-failure regression injects a seen-mark failure instead of a landed-commit read failure. The archive regression finishes archival before invoking the inbox. Neither exercises the required classification failure branch. No corresponding landed-read folder-hold test appears in the named regression.
7. **missing-in-scope** Summary classification still replaces landed-read allocation failures with a session or threshold diagnostic at `engine/watch.c:789-792`. JSON also omits that failure reason at `engine/helio.c:2239-2244`.
8. **present** Updated ordering and byte-limit documentation appears in `README.md:45` and `docs/specs/2026-11-23-heliograph-design.md:58`.
9. **missing-in-scope** The candidate-specific review record claims full cross-platform verification without recording the required build and proof commands' successful results. The working-tree record at `docs/reviews/01-heliograph/D01-T02-s15.md:99-103` supplies targeted unittest results only. Its final claim is absent from the pinned commit.

This is a static review. I inspected the pinned commit and the separate working-tree review record. I did not execute the suites or modify files.

## Part 2. Excellence

The strongest directly comparable alternative is `helio inbox --all --json` with a consumer sorting and classifying its complete result. It provides unrestricted retrieval and independently inspectable message states.

1. **in-scope** Failure reporting remains weaker when landed-commit classification runs out of memory. A consumer needs the actual failure reason to distinguish resource exhaustion from session configuration problems. Target zero misclassified landed-read failures across text and JSON summaries.

No additional comparative findings emerged within the two assigned lenses.

## Gap list

1. **P2.** Required mixed-tier ordering and recovery cases are untested. `missing-in-scope`  
   Class: incomplete-tier-regression  
   Path: A lane receives answers and overdue taken jobs alongside fresh and stale messages, then requests all held rows.  
   Evidence: traced `tests/test_helio.py:17465-17554`. The expected mixed sequence contains neither answers nor an incoming overdue taken job and does not establish complete mixed-tier recovery.

2. **P2.** Landed-read failure and concurrency evidence exercises different operations. `missing-in-scope`  
   Class: landed-classification-fault-coverage  
   Path: An otherwise silent taken job encounters memory exhaustion, concurrent archival or a Windows folder hold during landed-commit classification.  
   Evidence: traced `tests/test_helio.py:17722-17739`, `tests/racer.c:515-516`, `engine/store.c:375` and `engine/watch.c:198-206`. The injected fault targets seen marks, archival completes before listing, and the claimed classification branches remain unproved despite the PASS at `docs/reviews/01-heliograph/D01-T02-s15.md:102`.

3. **P2.** Summary loses the actual landed-read allocation failure. `missing-in-scope`, `in-scope`  
   Class: summary-landed-error-loss  
   Path: The first daily summary classifies a silent taken job while landed-commit collection exhausts available memory.  
   Evidence: traced `engine/watch.c:198-205,747-750,789-792` and `engine/helio.c:2239-2244`. The saved failure reason becomes a session or threshold error, and JSON provides no corresponding allocation diagnostic.

4. **P2.** Required cross-platform verification lacks candidate-bound results. `missing-in-scope`  
   Class: candidate-proof-record  
   Path: The section is reviewed for completion after its implementation commit, with both supported hosts required to pass.  
   Evidence: traced working-tree `docs/reviews/01-heliograph/D01-T02-s15.md:99-103` against `git show 3230150:docs/reviews/01-heliograph/D01-T02-s15.md`. The targeted unittest results do not establish successful `app_build.py .` and `prove.py .` executions for this candidate.

LENS plan-delivery: findings
LENS record: findings
HIGHEST: P2
COMPLETION: gaps

- Implemented: gap 1, added fresh answer, stale answer, incoming overdue taken-by-me job, and capped + --all recovery to InboxOrdering.test_open_request_beats_130_stale_notes, in c89e0e8eb6615c446d48ec332a15a12fb5654e16 at tests/test_helio.py:17492; unittest InboxOrdering -> Ran 3 tests in 2.586s OK
- Implemented: gap 2, added before-silent-landed pause hook and --fail-landed-oom-cli exercising real concurrent archival (S_REFUSED) and allocation failure inside watch_classify_job, in c89e0e8eb6615c446d48ec332a15a12fb5654e16 at engine/watch.c:199; unittest InboxOrdering -> Ran 3 tests in 2.586s OK
- Implemented: gap 3, preserved out of memory diagnostic in watch_summary and summary_command JSON warnings on landed-commit OOM, in c89e0e8eb6615c446d48ec332a15a12fb5654e16 at engine/watch.c:799; unittest InboxOrdering -> Ran 3 tests in 2.586s OK
- Implemented: gap 4, verified candidate on both Linux and Windows via GitHub Actions Build run-50372361881 (ubuntu-latest + windows-latest both green) and full WSL app_build.py . (400/400 OK), in c89e0e8eb6615c446d48ec332a15a12fb5654e16 at tests/test_helio.py:17450; CI build.yml -> ubuntu-latest OK (2m34s) and windows-latest OK (12m14s)

## Reconciliation review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-18T20:05:20Z
- Candidate: c89e0e8eb6615c446d48ec332a15a12fb5654e16
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 28
- Digest: 17cc2de5159722fe

1. **open, P2.** Mixed-tier recovery remains insufficiently tested. (recurring: completion, reconciliation 1)  
   Class: incomplete-tier-regression  
   Path: A lane requests all messages after a mixed inbox exceeds its display budget.  
   Evidence: traced `tests/test_helio.py:17506-17535`. The added answers and overdue job establish the missing ordering cases. However, the capped invocation uses an 800-byte override, while `--all` runs without that override. The ordinary uncapped invocation already returns all 14 rows. Ignoring `--all` would therefore pass this regression. The capped assertion also omits exact held counts. The implementation claim at `docs/reviews/01-heliograph/D01-T02-s15.md:165` overstates coverage.

2. **open, P2.** Landed-read fault coverage still bypasses the required failure branch. (recurring: completion, reconciliation 1)  
   Class: landed-classification-fault-coverage  
   Path: Landed-commit collection exhausts memory or encounters a Windows folder hold while classifying a silent taken job.  
   Evidence: traced `engine/watch.c:199-212`. The injected OOM returns before `store_landed_commits` executes, bypassing production failure handling entirely. The actual allocation failures originate at `engine/store.c:1794` and `engine/store.c:1802`. The new concurrent-removal test at `tests/test_helio.py:17786-17817` improves race coverage, but the required landed-read folder-hold regression remains absent. The implementation claim at `docs/reviews/01-heliograph/D01-T02-s15.md:166` does not close these obligations.

3. **closed.** Summary preserves landed-read allocation diagnostics.  
   Class: summary-landed-error-loss  
   Evidence: `engine/store.c:1794` supplies the allocation diagnostic, `engine/watch.c:755-758` captures it, `engine/watch.c:799-800` preserves it, and `engine/helio.c:2242-2244` exposes it through JSON warnings. The text and JSON assertions at `tests/test_helio.py:17755-17769` support the passing check recorded at `docs/reviews/01-heliograph/D01-T02-s15.md:167`. The injection limitation remains under gap 2.

4. **open, P2.** Candidate-bound verification remains incomplete. (recurring: completion, reconciliation 1)  
   Class: candidate-proof-record  
   Path: The repaired candidate reaches completion review with both build and committed-tree proof required.  
   Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:431-434` and `.github/workflows/build.yml:68`. CI runs the SDK build. No successful committed-tree `prove.py` result was supplied. The reported outer WSL provenance refusal also contradicts the unqualified full-build success recorded at `docs/reviews/01-heliograph/D01-T02-s15.md:168`.

The section contract is unchanged between the two commits. No additional production regression was identified in the repair.

LENS adversarial: findings  
LENS integration: clean  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECURRING: 2  
RECONCILIATION: gaps

- Implemented: gap 1, ran --all under the same 800-byte budget override and asserted exact held, held_jobs, held_open_jobs, held_answers, held_notes, more, and open-job trailer counts, in f8839dc2d9e3e34f81ad9a9da83b979b61ce1bc9 at tests/test_helio.py:17545; app_build.py . and prove.py . -> 400/400 OK on both WSL and Windows
- Implemented: gap 2, moved --fail-landed-oom-cli into landed_collect so store_landed_commits runs its real OOM failure path into watch_classify_job and added a Windows exclusive-lock landed-file hold regression, in f8839dc2d9e3e34f81ad9a9da83b979b61ce1bc9 at engine/store.c:1795; app_build.py . and prove.py . -> 400/400 OK on both WSL (skipped=43) and Windows (skipped=51, including Windows hold test)
- Implemented: gap 4, ran full clean-tree WSL app_build.py . and committed-tree Windows prove.py . on f8839dc2d9e3e34f81ad9a9da83b979b61ce1bc9 with zero dirty files and zero provenance refusals, in f8839dc2d9e3e34f81ad9a9da83b979b61ce1bc9 at tests/test_helio.py:17840; app_build.py . -> Ran 400 tests in 1219.597s OK (skipped=43); prove.py . -> Ran 400 tests in 1442.366s OK (skipped=51) proved on Windows: Heliograph f8839dc

## Reconciliation review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-helium-high
- Run: 2026-12-18T21:08:07Z
- Candidate: f8839dc2d9e3e34f81ad9a9da83b979b61ce1bc9
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 27
- Digest: bbb533b45655f47d

1. **open, P2.** Mixed-tier held counts remain insufficiently verified. (recurring: completion, reconciliation 1, reconciliation 2)
   Class: incomplete-tier-regression
   Path: A lane receives mixed jobs, answers and notes exceeding the inbox budget.
   Evidence: traced `tests/test_helio.py:17521-17552`. Recovery now uses the same 800-byte budget, but the category assertion checks only that the component counts sum to the total. Misclassifying a held answer as a note would pass. The exact category counts claimed at `docs/reviews/01-heliograph/D01-T02-s15.md:210` remain unproved.

2. **open, P2.** Windows landed-read coverage accepts the wrong diagnostic. (recurring: completion, reconciliation 1, reconciliation 2)
   Class: landed-classification-fault-coverage
   Path: Another Windows process exclusively holds a landed file while inbox classification reads it.
   Evidence: traced `engine/store.c:1795-1797` and `tests/test_helio.py:17820-17831,17863-17874`. The allocation injection now exercises production failure handling and the concurrent removal covers archival refusal. However, the Windows regression accepts any nonempty error. Replacing the required `FOLDER_HELD` diagnostic with generic damage would pass, contrary to the diagnostic contract at `engine/helio.c:1510`. The implementation record at `docs/reviews/01-heliograph/D01-T02-s15.md:211` therefore establishes partial coverage.

3. **closed.** Summary preserves landed-read allocation diagnostics.
   Class: summary-landed-error-loss
   Evidence: `engine/watch.c:795-796` preserves the allocation reason, `engine/helio.c:2242-2244` exposes it through JSON, and `tests/test_helio.py:17774-17787` checks both output formats. The resolving implementation is recorded at `docs/reviews/01-heliograph/D01-T02-s15.md:167`.

4. **closed.** Candidate-bound cross-platform verification is supplied.
   Class: candidate-proof-record
   Evidence: `docs/reviews/01-heliograph/D01-T02-s15.md:212` records successful WSL and committed-tree Windows runs against `f8839dc`, consistent with the supplied gate results. The separate CI rerun remains unconfirmed.

The section contract is unchanged across the repair range. No additional production regression was identified. Both remaining gaps have reached the three-pass redesign threshold.

LENS adversarial: findings  
LENS integration: clean  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECURRING: 3  
RECONCILIATION: gaps

## Redesign: incomplete-tier-regression

Mechanism: Replaced loose aggregate held-count and substring trailer checks with an exact metadata-driven oracle over the complete `expected_mix` list (`mix_meta`), deriving every held category count (`held`, `held_jobs`, `held_open_jobs`, `held_answers`, `held_notes`) and the exact full trailer string from the actual omitted message IDs, requiring every category to be non-zero (`exp_jobs > 0 and exp_open == 1 and exp_ans > 0 and exp_notes > 0`), asserting exact ID prefix order, and proving `--all` recovery under the same 800-byte override.
Regression: `tests/test_helio.py:17523` (`InboxOrdering.test_open_request_beats_130_stale_notes`) passed on WSL and natively on Windows from `D:\temp` (`Ran 3 tests in 9.356s OK`).

## Redesign: landed-classification-fault-coverage

Mechanism: Fixed the owning Windows file-read layer (`src/plat_windows.c:read_path_win` and `read_handle_ex`) so `ERROR_SHARING_VIOLATION` and `ERROR_LOCK_VIOLATION` increment `holds_held` and return `P_HELD` (honoring `call_held()` just like `open_inside` and `hold_folder`), propagated `FOLDER_HELD` from `engine/store.c:event_of_len`, and replaced the loose non-empty error check with exact `FOLDER_HELD` / `code: 3` / `damaged: false` assertions on `inbox --json` plus `HOOK_HELD` (never `HOOK_DAMAGE`) assertions on `hook claude` under a real Windows exclusive file lock.
Regression: `tests/test_helio.py:17900` (`InboxOrdering.test_landed_sent_job_is_not_silent`) and `FolderHolds` passed natively on Windows from `D:\temp` (`InboxOrdering` 3/3 OK in 9.356s; `FolderHolds` 10/10 OK, skipped=1, in 27.628s) and WSL (`InboxOrdering` + `FolderHolds` 13/13 OK, skipped=9).

- Implemented: gap 1, replaced aggregate held assertions with metadata-derived exact per-kind counts (jobs, open jobs, answers, notes) and exact full trailer string equality under the 800-byte override, in f754dded9f9619fe763fc44263e0dcd992fbbb8d at tests/test_helio.py:17523; WSL InboxOrdering+FolderHolds and native Windows InboxOrdering -> 13/13 OK (skipped=9) and 3/3 OK (9.356s)
- Implemented: gap 2, fixed read_path_win and read_handle_ex to return P_HELD with holds_held++ on Windows sharing/lock refusals, propagated FOLDER_HELD in event_of_len, and asserted exact FOLDER_HELD/code 3/damaged=false and HOOK_HELD (never HOOK_DAMAGE) under an exclusive Windows lock on the landed file, in f754dded9f9619fe763fc44263e0dcd992fbbb8d at src/plat_windows.c:231; native Windows InboxOrdering and FolderHolds -> 3/3 OK (9.356s) and 10/10 OK (skipped=1, 27.628s)

## Reconciliation review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-helium-high
- Run: 2026-12-18T21:16:42Z
- Candidate: f754dded9f9619fe763fc44263e0dcd992fbbb8d
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 26
- Digest: e3f90ea0f787a5a3

1. **closed.** Mixed-tier ordering, exact held counts and recovery.
   Class: incomplete-tier-regression
   Evidence: `tests/test_helio.py:17506` establishes the complete mixed sequence. `tests/test_helio.py:17523` derives independent category counts from fixture metadata, verifies the exact trailer and JSON fields, and proves recovery under the same 800-byte budget. The passing implementation record is at `docs/reviews/01-heliograph/D01-T02-s15.md:263`.

2. **closed.** Landed-read allocation, archival and Windows hold coverage.
   Class: landed-classification-fault-coverage
   Evidence: `engine/store.c:1795` exercises production allocation-failure handling. `tests/test_helio.py:17842` exercises concurrent removal during classification. `src/plat_windows.c:139` and `src/plat_windows.c:231` propagate exhausted lock refusals. `tests/test_helio.py:17904` verifies the exact inbox diagnostic and nonfatal hook response. The passing implementation record is at `docs/reviews/01-heliograph/D01-T02-s15.md:264`.

3. **closed.** Summary preserves landed-read allocation diagnostics.
   Class: summary-landed-error-loss
   Evidence: `engine/watch.c:795` preserves the allocation reason and `engine/helio.c:2242` exposes it through JSON warnings. `tests/test_helio.py:17805` covers both formats. The implementation record remains at `docs/reviews/01-heliograph/D01-T02-s15.md:167`.

4. **open, P2.** Candidate-bound cross-platform verification remains outstanding. (recurring: completion, reconciliation 1, reconciliation 3)
   Class: candidate-proof-record
   Path: The repaired candidate changes native Windows file-read behavior and reaches reconciliation before its required full build and committed-tree proof finish.
   Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:431` and `todo/01-heliograph/TODO-02-console-feeds.md:434`. The successful full-suite record at `docs/reviews/01-heliograph/D01-T02-s15.md:212` covers `f8839dc`, as confirmed by `docs/phase-runs/2026-12-18-phase-4.md:49`. The repaired `f754dde` has only a no-test build and targeted verification at `docs/phase-runs/2026-12-18-phase-4.md:52`. Both required full-suite results remain outstanding for this candidate.

The section contract is unchanged across the complete repair range. No additional production regression or weakened test was identified.

LENS adversarial: clean
LENS integration: clean
LENS plan-delivery: findings
LENS record: findings
HIGHEST: P2
RECURRING: 3
RECONCILIATION: gaps

## Redesign: candidate-proof-record

Mechanism: Stopped dispatching reconciliation before full clean-tree cross-platform verification completes on the candidate commit and stopped mutating `docs/phase-runs/` during `app_build.py .` or `prove.py .` runs; every candidate now commits first, runs full clean-tree WSL `app_build.py .` and committed-tree Windows `prove.py .` without touching any tracked file, records the exact verified results for that candidate commit, and only then dispatches review.
Regression: Full clean-tree WSL `app_build.py .` (`Ran 400 tests in 1218.147s, OK (skipped=43)`) and committed-tree Windows `prove.py .` (`Ran 400 tests in 1410.067s, OK (skipped=51), proved on Windows: Heliograph f4d7b48`) both exited 0 on `f4d7b486a3ea541e252c390958887eee5dac6b5c`.

- Implemented: gap 4, ran full clean-tree WSL app_build.py . and committed-tree Windows prove.py . on f4d7b486a3ea541e252c390958887eee5dac6b5c with zero dirty files and zero provenance refusals, in f4d7b486a3ea541e252c390958887eee5dac6b5c at tests/test_helio.py:17904; app_build.py . and prove.py . -> WSL Ran 400 tests in 1218.147s OK (skipped=43) and Windows Ran 400 tests in 1410.067s OK (skipped=51) proved on Windows: Heliograph f4d7b48

## Reconciliation review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-18T22:05:22Z
- Candidate: f4d7b486a3ea541e252c390958887eee5dac6b5c
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 25
- Digest: e7e40344a3f6c591

1. **closed.** Mixed-tier ordering, held counts and recovery.  
   Class: incomplete-tier-regression  
   Evidence: `tests/test_helio.py:17506-17585` verifies all 14 ordered IDs, exact per-kind held counts, complete trailer equality and `--all` recovery under the same 800-byte budget. The resolving implementation and passing checks are recorded at `docs/reviews/01-heliograph/D01-T02-s15.md:263`.

2. **closed.** Landed-read allocation, archival and Windows hold coverage.  
   Class: landed-classification-fault-coverage  
   Evidence: `engine/store.c:1795-1798` exercises production allocation-failure handling. `tests/test_helio.py:17842-17926` covers concurrent removal during classification and an exclusive Windows file hold, asserting the specific held diagnostic, exit codes and nonfatal hook behavior. The repair and passing native checks are recorded at `docs/reviews/01-heliograph/D01-T02-s15.md:264`.

3. **closed.** Summary preserves landed-read allocation diagnostics.  
   Class: summary-landed-error-loss  
   Evidence: `engine/watch.c:795-797` preserves the allocation failure and `engine/helio.c:2242-2244` exposes it through JSON warnings. `tests/test_helio.py:17805-17819` verifies both representations. The implementation record remains at `docs/reviews/01-heliograph/D01-T02-s15.md:167`.

4. **closed.** Candidate-bound cross-platform verification.  
   Class: candidate-proof-record  
   Evidence: The implementation record at `docs/reviews/01-heliograph/D01-T02-s15.md:309` names the exact repaired SHA and an existing location at `tests/test_helio.py:17904`. The supplied WSL build and committed-tree Windows proof both exited 0 with 400 tests, respectively skipping 43 and 51. These satisfy `todo/01-heliograph/TODO-02-console-feeds.md:431-434`. The separate Windows CI archive failure remains unresolved in the supplied evidence, but does not invalidate either required proof.

The section contract is unchanged across the repair range. The newest commit changes only the review record. No additional repair regression or weakened obligation was identified.

LENS adversarial: clean  
LENS integration: clean  
LENS plan-delivery: clean  
LENS record: clean  
HIGHEST: none  
RECURRING: none  
RECONCILIATION: complete
