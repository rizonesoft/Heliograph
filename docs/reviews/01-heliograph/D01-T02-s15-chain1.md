# Review findings: D01 T02 §15 (Inbox and hook: open requests first)

## Plan self-check:

1. Every `Done when:` and `**Test checkpoint:**` is falsifiable on real `helio` / `helio.exe` runs: `InboxOrdering.test_open_request_beats_130_stale_notes` seeds 130 stale notes + 1 fresh open request and checks row 1 + hook byte length `<= 1800`, `InboxOrdering.test_held_notice_comes_first_and_names_open_jobs` checks the leading `and N more` line and JSON counts, and `InboxOrdering.test_landed_sent_job_is_not_silent` checks landed vs non-landed taken jobs across `inbox`, `hook`, `lanes`, and `summary`.
2. Exact error and degradation paths are preserved: damaged posts/jobs stay visible in Tier 0 (`!good`), OOM/damaged landed reads propagate `false` from `watch_classify_job` (exit 3 on `inbox`, `HOOK_DAMAGE` on `hook`, never failing a Claude session), and concurrent archives (`S_REFUSED`) skip cleanly.
3. No internal contradictions or unowned side effects remain: `inbox` and `hook claude` remain strictly read-only on listing, `watch_classify_job` owns the landed-commit silence suppression so all readers agree, and `fill_inbox` owns tier ordering, capping, and leading held-notice emission.
4. CLI flags, exit codes, JSON/text schema, and help/README/design strings are grounded against `engine/helio.c` (`commands[]`, `fill_inbox`, `finish`, `hook`), `engine/watch.c` (`watch_classify_job`), and `tests/test_helio.py` (`DocsMatchProgram`, `unframe`).
5. Every named file path, symbol, and dependency matches today's repository: `engine/helio.c`, `engine/watch.c`, `engine/store.h`, `README.md`, `docs/specs/2026-11-23-heliograph-design.md`, and `tests/test_helio.py`.
6. Backward compatibility is preserved for JSON consumers (`held`, `held_jobs`, `held_answers`, `held_notes`, `more` kept intact, with `held_open_jobs` added) and `helio --all` (still emits every row with no cap).
7. Edge cases are explicitly covered: 130+ stale notes + 1 open request, >99 open requests to this lane (never cut), held overdue sent open job (named in `and N more`), 0 non-Tier-0 rows fitting in a tiny budget (still emits notice and exits 0), damaged landed file on a silent job (propagates damage), and multi-byte UTF-8 JSON truncation unchanged.
8. Concurrency is read-only and archive-race safe: `store_landed_commits` returning `S_REFUSED` (archived meanwhile) is not treated as damage, and `emit_inbox_json_row` continues to skip concurrently archived rows cleanly.
9. Cross-platform behavior covers Linux/WSL and Windows: pure C engine changes in `engine/helio.c` and `engine/watch.c` with no system calls or floating point, proved on both hosts via `app_build.py .` and `prove.py .`.
10. Link and containment safety: no new filesystem paths or file opens are added; `store_landed_commits` uses the store's existing held-dir primitives.
11. Every non-`Commit:` checklist item follows the five-part rule with one concrete action, backticked paths/symbols, falsifiable `Done when:`, `Cheaper substitute:`, and source citation.
12. Every error/refusal path (`S_REFUSED`, `S_DAMAGED`, OOM, tiny budget, non-landed vs landed silent job) has an explicit expected outcome and test.
13. The section's `**Threat model:**` line covers all four required parts: platforms/interpreters, concurrent writers, hostile/special filesystem objects, and input origin.

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-18T18:37:49Z
- Candidate: f56f5fc75289394593924d9dd2b79e1c38ef5e35
- Effort: medium
- Lenses: plan
- Lines: 20
- Digest: c93011e66ad586aa

1. **P1.** The hook's byte limit contradicts the mandatory Tier 0 exemption. §15 lines 422, 426–427 require every open, overdue and damaged incoming job to bypass the byte budget while requiring total hook output to stay within 1,800 bytes. **Path:** A lane receives several wide open requests simultaneously. **Evidence:** traced `engine/helio.c:1525-1550,1998-2009`. Exempt rows accumulate without a byte check. Preserve unlimited Tier 0 rows in `inbox`, define bounded overflow for the hook, count omitted open jobs, and test multiple wide incoming requests with framing, notice and damage diagnostics included.

2. **P1.** The ordering rules leave eligible rows unclassified. §15 line 426 omits non-overdue taken jobs belonging to the reader and silent-session owner alerts. **Path:** A worker checks its taken assignments, or an owner receives an alert for an unresponsive targeted session. **Evidence:** traced `engine/helio.c:1305-1322,1332-1358`. Both paths admit rows outside the specified tier predicates. Define their priority and cap treatment explicitly, then test them alongside incoming requests, unseen messages and outgoing reports across all three outputs.

3. **P1.** The proposed damage predicate misses damaged landed marks. §15 lines 418 and 426 use `!good` to identify damaged jobs. **Path:** A taken incoming job has an unreadable or truncated landed mark and competes with a full inbox. **Evidence:** traced `engine/helio.c:1326-1329,1361-1393`. A failed landed read sets `l->damaged` without clearing `good`, so the job can miss Tier 0. Carry the row's landed-damage status into classification and test its visibility, JSON status, inbox exit 3 and nonfatal hook diagnostic.

4. **P1.** The new landed lookup collapses distinct failure outcomes. §15 line 428 specifies a Boolean failure without defining how callers distinguish concurrent archival, damaged marks, folder holds and allocation failure. **Path:** A store read encounters a damaged landed mark or Windows sharing violation while classifying an otherwise silent job. **Evidence:** traced `engine/store.c:1756-1789`, `engine/helio.c:1334-1337,2508-2511` and `engine/watch.c:736-739,770-776`. Existing callers interpret classifier failure as a session or threshold problem, and some continue consuming the classification. Preserve the actual failure reason, refuse to publish an unverified silent classification, and exercise each outcome through affected commands.

5. **P2.** The held notice can disappear when no row fits. §15 line 427 changes `fill_inbox` without requiring the outer hook emission guard to change. **Path:** The available budget cannot accommodate a complete eligible row plus framing and the notice. **Evidence:** traced `engine/helio.c:1553-1556,2006-2009`. The hook prints only when `l.shown` is nonzero. Require notice-only output and a controlled-budget regression with zero admitted rows. Update the maximum notice reservation at `engine/helio.c:344-346` to include the open-job count.

6. **P2.** The landed-job proof can inspect the wrong daily snapshot. §15 lines 423 and 428 require immediate agreement with `summary --json`. **Path:** A job is taken and marked landed after the day's first command has saved the snapshot. **Evidence:** traced `engine/helio.c:2947-2954` and `docs/specs/2026-11-23-heliograph-design.md:62`. Require a fresh UTC-day snapshot after the silence threshold, assert exact silent and taken counts against an unlanded control, and verify that an existing snapshot remains unchanged. Also prove that a landed overdue job retains its overdue report.

7. **P2.** The ordering checkpoint cannot establish the complete sorting contract. §15 lines 426–427 and 432 specify one fresh open request against stale notes, which passes implementations that mishandle fresh versus stale messages, outgoing reports, equal timestamps or the 99-row boundary. **Path:** A busy lane receives mixed answers, notes and jobs while its own sent requests become overdue. **Evidence:** traced `tests/test_helio.py:307-332,544-615,617-650`. Require exact ordered IDs, held counts and `--all` recovery for mixed tiers, including timestamp ties, more than 99 incoming open jobs, and the actual 1,800-byte hook limit with wide rows.

8. **P2.** The threat model incorrectly describes both commands as read-only. §15 line 418 omits existing writes and their failure conditions. **Path:** The first inbox or Claude hook invocation of a UTC day runs during a full disk, interrupted snapshot write or Windows folder hold. **Evidence:** traced `engine/helio.c:1985-1990,2133-2147,2945-2959`. These commands record settings and sessions, create snapshots and, for inbox, run daily archival. Include those side effects in the model and require preservation of their error handling, bounded hook output and nonfatal Claude behavior.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention
