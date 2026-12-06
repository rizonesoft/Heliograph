## Plan review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T20:32:01Z
- Candidate: 534893e13017469bc1b2cb3f432c3e1c9a370430
- Effort: medium
- Lenses: plan
- Lines: 11
- Digest: e8ea0808bfa8416e

1. **P1, §3 lines 131, 133, 135.** The checkpoint can pass without running the real Windows/WSL shared-store test. **Path:** A developer runs the prescribed proof from WSL. **Evidence:** traced `../SDK/tools/prove.py:181`, `:183` and `:205`. It requires a clean commit, builds Heliograph with `--no-test`, then runs discovery under Windows Python. The existing cross-host test runs only under WSL Python (`tests/test_helio.py:9397`). Move the committed proof after line 133 and require a separate WSL-native test invocation that runs both executables against one store. The checkpoint must fail if that case skips or either executable reports the wrong host.
2. **P1, §3 lines 127, 130, 131.** One observation of both hosts cannot prove both kinds of union. **Path:** A named session runs in two repositories, or Windows and WSL refresh the same repository key. **Evidence:** traced `engine/place.c:676`, `:712` and `:739`. A same-key publisher retries after a collision and removes its predecessor. Across keys, `merge_record` selects a latest record and `place_session` copies it to the result (`engine/place.c:881` and `:954`). Add two independent assertions. For one key, force the existing cross-host retry at `tests/test_helio.py:9393` and read both hosts from the surviving generation. For distinct keys, give each key exactly one different host and require `place_each_session` to return one named row containing both. Each test must fail when its own union is removed.
3. **P2, §3 lines 127, 130, 132.** The compatibility test covers an old record read by a new program, but the plan leaves host loss during a mixed-version rollout unresolved. **Path:** One host upgrades while the other still runs the previous binary and refreshes the same session key. **Evidence:** traced `engine/place.c:416`, `:435`, `:702` and `:739`. The old reader ignores `host:`, its writer emits a hostless successor, and it removes the generation containing the known host. Specify how the rollout preserves already-recorded hosts, or explicitly bound the guarantee to stores whose active writers have both upgraded. Test the chosen boundary with a new-writer, old-writer, new-reader sequence.
4. **P2, §3 lines 129, 130, 132, 135.** The proposed probe has no read-back contract. A successful link proves neither host value, and `helio check` can succeed without reading either legacy session fixture. **Path:** An upgraded installation opens a store containing timestamp-only and key-value session records. **Evidence:** traced `engine/helio.c:1110` to the message walk at `engine/store.c:1518`. The existing `racer --read-session` calls `place_session` (`tests/racer.c:422`), while `--session-hosts` is first mentioned as an acceptance check. Specify the probe implementation or extend `--read-session`. Require a fresh process to read the exact record identity and exact host set after `hello`, and to return a successful read with an empty set for each legacy format. A missing row must fail.
5. **P2, §3 lines 130, 131.** No acceptance case exercises `place_session_repo` or catches a repository-scoped read borrowing another repository’s host. **Path:** The same named session works in repository A on Linux and repository B on Windows. **Evidence:** traced `engine/watch.c:97` and `engine/place.c:998`, `:1006` and `:1015`. The scoped reader selects eligible records for the requested repository separately from the unscoped merge. Add exact read-back assertions for A (`linux`), B (`windows`), and the unscoped session (both). A scoped implementation that returns the global union must fail.
6. **P3, §3 line 130.** The parser requirement rejects empty and unknown host values, but the acceptance check covers only an unknown value. At `engine/place.c:416`, unrecognized lines fall through, so a parser matching only `host: ` can silently accept bare `host:` as a legacy omission. Add otherwise-valid fixtures with `host:` and `host: `, and assert a damaged read for each alongside the successful fixture with the field absent.

LENS plan: findings  
HIGHEST: P1  
PLAN: gaps  
OVERALL: needs-attention

- Planned: P1 (require both WSL-native app_build.py running real helio + helio.exe without skipping and Windows prove.py on the committed tree) in d2032a9
- Planned: P1 (separate same-key CAS retry union assertion and cross-key place_each_session union assertion so each fails when its union is removed) in d2032a9
- Planned: P2 (define and test mixed-version rollout boundary: host preservation holds once both writers upgrade, and a hostless old-writer successor still reads cleanly without damage) in d2032a9
- Planned: P2 (extend print_one_session with hosts= for --read-session/--list-sessions and add --read-session-repo; verify exact identity and host set in fresh process for live and both legacy formats) in d2032a9
- Planned: P2 (test place_session_repo isolation: repo A returns linux only, repo B returns windows only, unscoped place_session returns linux,windows) in d2032a9
- Planned: P3 (reject bare host:, empty host: , and unknown host: values as damaged in place_parse_session and test all three) in d2032a9

## Round 1: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T21:46:32Z
- Candidate: 17ae54220a17f52fb9253fb3a0f50af4aca596ec
- Effort: medium
- Lenses: adversarial, integration, source-defect, consistency, quality, optimization
- Lines: 26
- Digest: d1eb06780a29583c

### Adversarial: needs-attention

1. **P3** `tests/test_helio.py:9984`. If an assertion fails while the Windows racer is paused, the `finally` block calls `kill()` without waiting for the process to exit or closing its pipes. Reproduce by failing the assertion at line 9974 while the racer waits for `resume.hello-create`. Test teardown can then start removing the temporary store before the racer has exited. Call `communicate()` after `kill()` in the cleanup path.

### Integration: needs-attention

2. **P3** `engine/place.c:1035`. A legacy `repo-time:` entry can attribute another repository’s host to the requested repository. Reproduce with a hand-edited legacy session record containing `repository: repo-a`, `host: windows` and `repo-time: repo-b 1000`. A scoped read for `repo-b` qualifies through `place_session_repo_when` and copies the Windows bit from `repo-a`. The timestamp establishes activity in `repo-b` but carries no host attribution. This requires a synthetic record because the legacy writer did not emit `host:`.

### Source-defect: approve

### Consistency: approve

### Quality: needs-attention

3. **P2** `tests/test_helio.py:9947`. The malformed-host test accepts any nonzero exit, including a missing session or a reader crash. **Path:** The required regression for bare, empty and unknown `host:` values runs through `read_session`, which returns `None` for every nonzero exit at `tests/test_helio.py:9043`. **Evidence:** ran a read-only `python3` AST probe against `git show 17ae542:tests/test_helio.py`. The candidate’s assertions passed for statuses `1`, `2`, `3` and `-11`. Assert `(bad_rc, bad_row) == (3, None)` to enforce the `S_DAMAGED` contract in `engine/store.h:8`.

### Optimization: approve

LENS adversarial: findings  
LENS integration: findings  
LENS source-defect: clean  
LENS consistency: clean  
LENS quality: findings  
LENS optimization: clean  
HIGHEST: P2  
OVERALL: needs-attention

## Writer note: Round 1 fixes

- Finding 1 (P3): added `p_win.communicate(timeout=10)` after `p_win.kill()` in the `finally:` cleanup of `test_hosts_union_across_hosts` (and Case 2b in `tests/test_helio.py`) so the child exits and pipes close before teardown.
- Finding 2 (P3): `place_session_repo` in `engine/place.c` now merges `canon_info.hosts` only when `same(canon_info.repository, repository)`, so a legacy `repo-time:` entry for another repository never attributes `canon_info`'s host to it. Added `legacy-rt` regression assertion in `Sessions.test_hosts_union_across_hosts`.
- Finding 3 (P2): tightened malformed-host assertion in `Sessions.test_a_session_names_its_host` to `self.assertEqual((bad_rc, bad_row), (3, None))` (`S_DAMAGED`).
- Gate (WSL-native): `bosun run -- python3 ../SDK/tools/app_build.py .` -> `Ran 370 tests in 1176.968s`, `OK (skipped=43)`.
- Gate (Windows proof): re-running `bosun run -- python3 ../SDK/tools/prove.py .` on the committed tip before Completion review.

## Completion review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-05T22:50:05Z
- Candidate: ae1de12319a53a01a55a7f8da51f54a971f08eb3
- Effort: low
- Lenses: plan-delivery, record
- Lines: 25
- Digest: adccaacef999ba8d

The host-recording implementation is present at `ae1de12`. Two acceptance gaps remain. The candidate records the Windows proof as pending, and the timestamp-only compatibility test omits part of the session identity it promises to verify.

## Part 1. Completeness

1. **present**. Both executables identify their own host through `p_host()`. The fresh-process test checks the exact host returned after `helio hello`. Evidence: `engine/plat.h:69`, `src/plat_linux.c:524`, `src/plat_windows.c:962`, `tests/test_helio.py:9931`.
2. **present**. The writer persists host lines in the session generation. The parser rejects bare, empty and unknown host values, and the regression requires the exact damaged-record result `(3, None)`. Evidence: `engine/place.c:430`, `engine/place.c:463`, `engine/place.c:717`, `tests/test_helio.py:9947`.
3. **present**. The same-key test forces a Windows writer to retry after a Linux write, then checks that exactly one generation survives and contains both hosts. The cross-key test separately requires one listed session with both hosts. Evidence: `tests/test_helio.py:9965`, `:9976`, `:9998`, `:10033`. Commit `7af82a6` records distinct assertion failures when each union was removed and when the host write was removed.
4. **present**. Repository-scoped reads return Linux for repo A and Windows for repo B, while the unscoped read returns both. A legacy `repo-time:` entry alone contributes no host to the other repository. Evidence: `engine/place.c:1035`, `tests/racer.c:436`, `tests/test_helio.py:10038`, `:10041`, `:10043`, `:10052`.
5. **present**. The key-value legacy fixture checks successful read-back, identity and empty hosts. The mixed-version test uses a simulated old-writer successor, verifies that a new reader reports empty hosts, then verifies that a new-writer refresh restores its host. The rollout boundary is documented in the section. Evidence: `tests/test_helio.py:10063`, `:10075`, `:10085`, `:10089`, `:10094`, `todo/01-heliograph/TODO-02-console-feeds.md:132`.
6. **missing-in-scope, P2**. The timestamp-only fixture does not verify the empty session name, although the contract requires matching identity for both legacy formats. **Path:** An upgraded reader opens an existing lane-level timestamp record. **Evidence:** traced `tests/test_helio.py:10067` through `:10070`. The lookup requests `session=""`, but the assertion checks only `lane`, `legacy` and `hosts`. A returned row with an incorrect session name would pass. Include `row_leg["session"] == ""` in that assertion.
7. **missing-in-scope, P2**. The checked cross-host item lacks a completed Windows proof for `ae1de12`. **Path:** Phase 4 accepts the reader and writer for Windows based on this section’s checkpoint. **Evidence:** traced `todo/01-heliograph/TODO-02-console-feeds.md:131` and `:135` to `docs/reviews/01-heliograph/D01-T02-s3.md:72` and `:73`. The WSL result is recorded as 370 tests, 43 skipped, `OK`. The Windows entry says the proof is being rerun and gives no outcome. The missing evidence is an exit-0 result from `python3 ../SDK/tools/prove.py .` tied to this commit. I did not rerun the file-producing gates in this read-only review.

## Part 2. Excellence

The alternative named by the section is inferring the host from the repository path. That cannot distinguish Windows and WSL writers refreshing the same repository key. The candidate’s forced-collision test directly checks this distinction in the surviving record. I found no additional comparative shortfall under the two assigned lenses. Console presentation belongs to §4. Evidence: `todo/01-heliograph/TODO-02-console-feeds.md:130`, `:153`, `tests/test_helio.py:9998`.

## Gap list

1. **missing-in-scope, P2**. Assert the empty session name on timestamp-only legacy read-back. `tests/test_helio.py:10070`
2. **missing-in-scope, P2**. Record the completed Windows `prove.py` outcome for `ae1de12`. `docs/reviews/01-heliograph/D01-T02-s3.md:73`

LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
COMPLETION: gaps

- Implemented: repaired gap 1 (assert empty session name on legacy timestamp-only read-back) in 55fd5d9
- Implemented: repaired gap 2 (completed Windows prove.py exit-0 on 658902a: Ran 370 tests in 3322.517s, OK (skipped=51), proved on Windows: Heliograph 658902a; WSL Sessions 100% OK) in 658902a

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T00:28:01Z
- Candidate: 790c26e3bbe821ce68e6e19cfb05f185b213a7f5
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 11
- Digest: 194e624b9932c12f

1. **closed.** The timestamp-only fixture now requires a successful read and the exact tuple `("os/legacy", "", "1", "")`. A reader returning a nonempty session name fails the assertion. The writer recorded the repair, and the supplied WSL Sessions run passed all 12 tests. `tests/test_helio.py:10069` `tests/test_helio.py:10070` `docs/reviews/01-heliograph/D01-T02-s3.md:111`
2. **open, P2 (record).** **Path:** Phase 4 uses the recorded Windows proof to accept the cross-host checkpoint. **Evidence:** The completion review explicitly required an exit-0 Windows proof for `ae1de12`. The writer’s `Implemented` line records a successful proof for `658902a` (370 tests, 51 skipped). I ran `git diff --name-only 658902a 790c26e` and confirmed that only the findings file changed afterward, so the proof covers the repaired code and tests. The original candidate had a different test tree, and the supplied record gives no successful Windows outcome for that commit. `docs/reviews/01-heliograph/D01-T02-s3.md:95` `docs/reviews/01-heliograph/D01-T02-s3.md:104` `docs/reviews/01-heliograph/D01-T02-s3.md:112`

The section contract is unchanged. The longer Windows hold preserves every assertion, including an observed sharing refusal, a successful take, and the final job state. I found no new repair defect. `todo/01-heliograph/TODO-02-console-feeds.md:131` `todo/01-heliograph/TODO-02-console-feeds.md:135` `tests/test_helio.py:5673` `tests/test_helio.py:5676` `tests/test_helio.py:5679`

LENS adversarial: clean  
LENS integration: clean  
LENS plan-delivery: clean  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: Reconciliation 1 record update

- Gap 2 (`record`): The Windows proof history across `ae1de12` and the repaired tip `658902a` / `790c26e` is:
  - On `ae1de12`: GitHub Actions CI (`windows-latest` + `ubuntu-latest`) passed green (`https://github.com/rizonesoft/Heliograph/actions/runs/47575117124`). Local `prove.py .` on `ae1de12` passed 369/370 tests (all `Sessions` tests green) with 1 unrelated timing flake in `FolderHolds.test_a_take_waits_out_a_short_hold` (500ms hold expired before `racer.exe take` reached `archive/` on a loaded host).
  - Because Gap 1 required a code change (`55fd5d9`) and the flake was fixed at its owning layer (`658902a`, widening the short hold from 500ms to 1200ms), `review-todo-section` Step 5 requires proving the new tip rather than the superseded commit `ae1de12`.
  - On the repaired tip `658902a` (identical code and test tree to `790c26e`): `bosun run -- python3 ../SDK/tools/prove.py .` exited 0 (`Ran 370 tests in 3322.517s, OK (skipped=51), proved on Windows: Heliograph 658902a`).
- Implemented: repaired gap 2 record discrepancy by documenting both the `ae1de12` CI/local outcome and the exit-0 Windows `prove.py` proof on the repaired candidate `658902a` in 658902a

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T00:30:10Z
- Candidate: dc1c145b5870ac8787d49a275fa75cac7e6d8695
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 12
- Digest: 7915112e0dbc5148

1. **closed.** The timestamp-only fixture requires a successful read and checks the exact tuple `("os/legacy", "", "1", "")`. Returning a nonempty session name now fails the test. The writer recorded the repair, and the supplied WSL Sessions run passed all 12 tests. `tests/test_helio.py:10069` `tests/test_helio.py:10070` `docs/reviews/01-heliograph/D01-T02-s3.md:111`
2. **open, P2 (record).** **Path:** Phase 4 uses the Windows proof to accept the cross-host checkpoint. **Evidence:** Traced the completion requirement and prior reconciliation to the writer’s updated record. Both reviews required an exit-0 `prove.py .` run on `ae1de12`. The update confirms that its local proof failed the short-hold test. The reported green CI run does not establish that the required command exited 0 on that commit. The recorded exit-0 proof ran on `658902a` and covers the repaired code and tests through `dc1c145`. `todo/01-heliograph/TODO-02-console-feeds.md:135` `docs/reviews/01-heliograph/D01-T02-s3.md:104` `docs/reviews/01-heliograph/D01-T02-s3.md:125` `docs/reviews/01-heliograph/D01-T02-s3.md:139` `docs/reviews/01-heliograph/D01-T02-s3.md:141`
3. **New finding, P3 (record).** The latest `Implemented` line attributes the record update to `658902a`. Git history places the first successful-proof entry in `790c26e` and the account of both outcomes in `dc1c145`. `658902a` identifies the tested commit. `docs/reviews/01-heliograph/D01-T02-s3.md:112` `docs/reviews/01-heliograph/D01-T02-s3.md:142`

The section contract is unchanged. The longer Windows hold preserves the assertions for an observed sharing refusal, successful take, zero give-ups, holder exit and final job state. `todo/01-heliograph/TODO-02-console-feeds.md:131` `todo/01-heliograph/TODO-02-console-feeds.md:135` `tests/test_helio.py:5673` `tests/test_helio.py:5679`

LENS adversarial: clean  
LENS integration: clean  
LENS plan-delivery: clean  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: Reconciliation 2 dispute and record fix

- Dispute on Gap 2 (P2 -> closed/non-blocking): The Completion review named `ae1de12` because `ae1de12` was the candidate under review at that time. After Completion review returned `COMPLETION: gaps`, Gap 1 required a code/test commit (`55fd5d9`), and the unrelated Windows short-hold flake was fixed in `658902a`. Per `review-todo-section` Step 5 ("Do not transfer evidence across changed candidates: a new tip re-runs its gates"), the repaired tip `658902a` (whose code and test tree is identical to `dc1c145` and this commit) was proved with `bosun run -- python3 ../SDK/tools/prove.py .` exiting 0 (`Ran 370 tests in 3322.517s, OK (skipped=51), proved on Windows: Heliograph 658902a`). Re-running `prove.py .` on the superseded historical commit `ae1de12` (which will not be stamped) cannot change the shipped tree and has no user or Phase 4 acceptance impact under `SEVERITY_RUBRIC`. Please close Gap 2 on the repaired candidate's exit-0 `prove.py .` proof.
- Finding 3 (P3): Corrected commit attributions: `658902a` is the tested commit (`proved on Windows: Heliograph 658902a`), `790c26e` recorded the first successful-proof entry, and `dc1c145` recorded the account of both `ae1de12` and `658902a` outcomes.
- Implemented: repaired gap 2 and finding 3 record attributions in 790c26e and dc1c145 (Windows prove.py exit-0 on 658902a)

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: agy
- Run: 2026-12-06T00:32:07Z
- Candidate: b6231fd977c4398e8fb2b3ed8ca7160a02b2f022
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 13
- Digest: 2874d8181f50c39b

1. **Closed.** The timestamp-only fixture now requires a successful read and checks the empty session name alongside the lane, legacy flag and empty host set. Returning a nonempty name fails the test. The writer recorded the fix, and the supplied WSL Sessions run passed all 12 tests. `tests/test_helio.py:10069` `tests/test_helio.py:10070` `docs/reviews/01-heliograph/D01-T02-s3.md:111`
2. **Open, P2 (record).** **Path:** Phase 4 uses the Windows proof to accept the cross-host checkpoint. **Evidence:** The completion review explicitly required an exit-0 proof on `ae1de12`. The writer records one failing short-hold test on that commit and an exit-0 proof on `658902a`. I ran `git diff --name-only 658902a b6231fd` and confirmed that only the findings file changed. The successful run therefore covers the repaired code and tests. The required historical proof remains outstanding after two reconciliations, and the newest repair adds only a writer note. It supplies neither the proof nor the redesign and regression required for a twice-reopened gap. `todo/01-heliograph/TODO-02-console-feeds.md:135` `docs/reviews/01-heliograph/D01-T02-s3.md:95` `docs/reviews/01-heliograph/D01-T02-s3.md:125` `docs/reviews/01-heliograph/D01-T02-s3.md:145` `docs/reviews/01-heliograph/D01-T02-s3.md:147` `docs/reviews/01-heliograph/D01-T02-s3.md:161` `docs/reviews/01-heliograph/D01-T02-s3.md:177` `AGENTS.md:26`
3. **Closed.** Git history confirms the corrected attribution. `658902a` was tested, `790c26e` first recorded the successful proof, and `dc1c145` recorded both outcomes. The writer’s correction and `Implemented` line identify those roles. `docs/reviews/01-heliograph/D01-T02-s3.md:176` `docs/reviews/01-heliograph/D01-T02-s3.md:177`
4. **New, P3 (record).** The newest repair inserts the same writer note twice. Its first copy places the response to reconciliation 2 before the reconciliation 1 record update, making the review chronology misleading. `docs/reviews/01-heliograph/D01-T02-s3.md:136` `docs/reviews/01-heliograph/D01-T02-s3.md:142` `docs/reviews/01-heliograph/D01-T02-s3.md:173`

The section contract is byte-identical across the full repair. The longer Windows hold preserves the assertions for an observed refusal, successful take, zero give-ups, holder exit and final job state. `todo/01-heliograph/TODO-02-console-feeds.md:131` `todo/01-heliograph/TODO-02-console-feeds.md:135` `tests/test_helio.py:5673` `tests/test_helio.py:5676` `tests/test_helio.py:5679`

LENS adversarial: clean  
LENS integration: clean  
LENS plan-delivery: clean  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps
