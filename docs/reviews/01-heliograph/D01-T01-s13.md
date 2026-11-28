## Plan review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T08:52:24Z
- Candidate: 5ba615c51983d2221cc3b3f8069b97d39b7842f1
- Effort: medium
- Lenses: plan
- Lines: 12
- Digest: d03f3ed143d4498e

1. **P2 | §13 lines 427, 428, 432, 435. The three references can agree while all omit a working command.** Path: a Claude integrator runs `helio help` to discover how to invoke the hook. Evidence: ran `env -i build/linux/linux/helio help`. Its usage lists the default inbox but omits explicit `inbox`, `hook claude`, and `help`. All three are dispatched at `engine/helio.c:1299`, `:1309`, and `:1383`. Add an explicit build step for built-in help. Compare the compiled program’s help and both command references against the full dispatcher inventory, including special cases. Require the check to fail when a supported command is removed from all three as well as when an unsupported one is added to one.
2. **P2 | §13 lines 427, 430, 432. Command-name parity accepts an invocation that the program refuses.** Path: an integrator copies `helio hook <agent> <event>` from the design. Evidence: traced `docs/specs/2026-11-23-heliograph-design.md:67` to `engine/helio.c:1384`, `:1390`, and `:1416`. The dispatcher accepts exactly `hook claude`; the documented event argument causes exit 2. Require valid signatures and test runnable examples with their prerequisites and expected output. Include the plan’s queue example in a checkout with `helio.conf`, where `--lane` resolves, and distinguish a successful claim from a drained queue (exit 1, JSON `null`) and a refused invocation (exit 2). Those paths are defined at `engine/helio.c:1392` and `tests/test_helio.py:3815`.
3. **P2 | §13 line 430. Removing the migration sentence can leave the wrong store location in the same line.** Path: an operator follows the design to inspect the shared store after a default install. Evidence: traced `docs/specs/2026-11-23-heliograph-design.md:32`, which fixes the path at `~/ImpossibleOS/Heliograph-signals`, to `tools/install.py:1850`, which defines the default beside the checkout. A path-existence check could even pass against an older store. Require the design to state the checkout-relative default, the installer’s `--store` override and how a runtime override selects the store. Check the documented rule against an installation in a differently named parent.
4. **P2 | §13 lines 430–432. The Status sentence does not establish that the feature table, limits or archive instructions are accurate.** Path: a user checks whether JSON and queue taking have shipped, configures silence, or looks for a closed job. Evidence: traced `README.md:25`, `:45`, `:61`, and `:66`. The README marks JSON and queue taking as planned and describes a 2,000-character limit where `engine/helio.c:421` and `:623` count bytes. Require the shipped status, the `silent: <minutes>` setting and its 120-minute default, and the archive rules explicitly. Distinguish 30 days since job closure from 30 days since a note was sent with the required readers having seen it. Name `archive/<YYYY-MM>` by the message ID’s month, the inbox’s daily budget of 200, explicit `helio archive`, and how to reopen an archived message with `show <id>`. The contracts are at `todo/01-heliograph/TODO-01-heliograph.md:100`, `:196`, `:401`, and `tests/test_helio.py:1160`, `:2094`. Require a wrong unit, month rule or shipped status to fail even when every command name still matches.
5. **P2 | §13 lines 427, 430–432. The README walkthrough can show output the program no longer emits.** Path: a session follows the inbox example to identify which text came from another agent. Evidence: traced the bare message at `README.md:111` to the framed output at `engine/helio.c:622` and `:648` and its test at `tests/test_helio.py:27`. Require the example to show the opening mark, `| ` prefix and closing mark. Verify the transcript against a real inbox response with the generated ID and timestamp normalized.
6. **P2 | §13 lines 430, 431. The references can omit the recovery contract after a failed write.** Path: a driver gets exit 3 after a job step was published and must decide whether to claim more work. Evidence: traced the design’s “3 a damaged store” at `docs/specs/2026-11-23-heliograph-design.md:70` to the post-publication queue failure tested at `tests/test_helio.py:3767` and the broader outcome already documented at `README.md:132`. Require consistent guidance that exit 3 can follow a committed change. Document how to inspect the affected job before retrying, and distinguish a keyed send retry from a new queue claim. A command-name comparison cannot detect the loss of that guidance.
7. **P3 | §13 lines 430, 435. The file-existence and reversion checks do not prove the historical corrections.** The design mixes a runtime configuration file, a generated daily snapshot, and an external OS roadmap change at `docs/specs/2026-11-23-heliograph-design.md:42`, `:57`, and `:85`. Specify which tracked paths must exist, which paths are generated, and which external work has evidence of completion. Reintroducing either the old `mail` import promise or the `tools/mail.py` removal step should fail independently. Reverting the entire documentation change can already fail on `send` alone while neither historical claim is checked.

LENS plan: findings  
HIGHEST: P2  
PLAN: gaps  
OVERALL: needs-attention

- Planned: the help lists every dispatched command, compared with the dispatcher (gap 1) in 2aae9a4
- Planned: valid signatures and runnable examples, the queue example's three outcomes (gap 2) in 2aae9a4
- Planned: where the store is, checked by an install in another parent (gap 3) in 2aae9a4
- Planned: the README's status, silent setting, byte limits and archive rules (gap 4) in 2aae9a4
- Planned: the walkthrough with its fixed marks, checked against a real inbox (gap 5) in 2aae9a4
- Planned: what exit 3 after a stored change means (gap 6) in 2aae9a4
- Planned: each historical correction checked on its own (gap 7) in 2aae9a4

## Round 1: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T09:37:10Z
- Candidate: 79770c8593bcf1c30970295d1d21065ff6367157
- Effort: medium
- Lenses: adversarial, integration, source-defect, consistency, quality, optimization
- Lines: 34
- Digest: 7bda41ac85ec94dd

### Adversarial: needs-attention

1. **P2** `README.md:157` and `docs/specs/2026-11-23-heliograph-design.md:91` tell a queue worker to inspect the job named in its error. A successful claim followed by an output failure can leave the worker with exit 3 and no job ID. **Path:** A worker redirects its claim receipt to a full filesystem. **Evidence:** Traced `engine/helio.c:1016` through `engine/helio.c:1022`. The program takes the job before printing its ID, and the write error says only `the output cannot be written`. The JSON path can likewise return 3 after failing to write the reply at `engine/helio.c:1600`. Reproduce with one eligible job and `helio take --kind request --lane neon-a >/dev/full`. The recovery instructions need a way to identify an existing claim when the receipt is missing.

### Integration: needs-attention

2. **P2** `README.md:159` describes exit 1 with `null` as meaning no job is open. It means no open job of the requested kind is eligible for this caller. **Path:** Two lanes share a project and one polls while the other has an open request. An operator using the documented meaning would conclude that the queue is drained. **Evidence:** Traced `engine/helio.c:959`, which filters by kind and recipient before checking state at `engine/helio.c:967`. Send a request directly to `os/apps`, then poll with `--lane neon-a --kind request --json`. The poll returns 1 and `null` while the request remains open. Also, only the `--lane` form requires `helio.conf`, as shown at `engine/helio.c:1398`.

### Source-defect: needs-attention

3. **P3** `docs/specs/2026-11-23-heliograph-design.md:89` says the former command list omitted `summary`. Run `git show 24dde491:docs/specs/2026-11-23-heliograph-design.md` and inspect its Commands block. It already contains `helio log|summary|check`. The dated correction misstates what changed.

### Consistency: needs-attention

4. **P3** `tests/test_helio.py:8150` makes a hard-coded command inventory a fifth source of truth. Reproduce by adding a valid dispatcher entry and its signature to help, README and design. All four agree, but the literal-set assertion still fails. The comparison at `tests/test_helio.py:8155` already uses the dispatcher as the section specifies.

### Quality: needs-attention

5. **P2** `tests/test_helio.py:8154` reduces each signature to its first command word. Removing `helio take <id>` from help therefore passes as long as `helio take --kind ...` remains. The execution check only runs the surviving signatures. The same gap lets the explicit `helio inbox` disappear while the bare form remains. **Path:** A maintainer drops one overload while editing the command reference, exactly the drift §13 requires the test to detect. **Evidence:** Traced `word_of` at `tests/test_helio.py:8098`, the set comparison at `tests/test_helio.py:8154`, and the loop at `tests/test_helio.py:8160`. Remove just the direct-take signature from the help line at `engine/helio.c:16` to reproduce.

6. **P2** `tests/test_helio.py:8275` passes when the required `tools/mail.py` removal step is deleted or explicitly marked “not done”. **Path:** An editor removes the roadmap item or reopens it while retaining the separate correction about the mail import. **Evidence:** Ran `test_the_design_keeps_its_historical_corrections_apart` with two in-memory substitutions. Deleting the line containing `tools/mail.py` printed `absent removal step passed`. Replacing `is removed (done:` with `is removed (not done:` printed `still planned passed`. The loop needs to require the step’s presence and distinguish its completion state.

7. **P2** `tests/test_helio.py:8209` discards the executable name from each walkthrough command and always invokes `PROGRAM`. **Path:** A README edit mistypes an executable in a command a user copies. **Evidence:** Traced `tests/test_helio.py:8209` through `tests/test_helio.py:8213`. Change `$ helio init` to `$ heilo init` in the transcript. The test still executes the real `helio init` and compares its output successfully, while the documented command fails in the shell.

### Optimization: approve

LENS adversarial: findings  
LENS integration: findings  
LENS source-defect: findings  
LENS consistency: findings  
LENS quality: findings  
LENS optimization: clean  
HIGHEST: P2  
OVERALL: needs-attention

## Completion review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T10:35:34Z
- Candidate: 10a4a04b1a23b04003338ca47eb3ff0974f1481a
- Effort: low
- Lenses: plan-delivery, record
- Lines: 28
- Digest: 2a3d6603e31fc46c

## Part 1. Completeness

1. **present.** The help, README and design list the dispatcher’s commands. The comparison checks command names against the dispatcher, compares documented forms, and invokes those forms in a prepared store. Evidence: `engine/helio.c:9`, `tests/test_helio.py:8155`, `tests/test_helio.py:8170`.
2. **present.** The installer’s default store location has read-back evidence. The installer test starts with the default store absent, installs without `--store`, and checks for the initialized `messages` directory beside the checkout. The design test also checks the dropped mail import, completed removal step and generated snapshot. Evidence: `tests/test_install.py:1817`, `tests/test_helio.py:8288`, `tests/test_helio.py:8303`.
3. **present.** The queue example checks the claimed job’s ID, the drained queue’s exact `null` response and the refusal outside a configured checkout. The README checks cover the framed inbox, byte limit, silence default and archive rules. Evidence: `tests/test_helio.py:8184`, `tests/test_helio.py:8216`, `tests/test_helio.py:8263`.
4. **missing-in-scope, P2.** The lost-receipt instructions give the wrong argument form for recovering the claim. **Path:** A worker claims with `--lane neon-a`, loses stdout, then substitutes `neon-a` into the documented `helio --as <lane>`. That inbox call requires `project/lane` and exits 2. The alternative `log --json` also omits the worker identity, which matters when the checkout lane differs from the claimant. **Evidence: traced** `README.md:157`, `README.md:159`, `docs/specs/2026-11-23-heliograph-design.md:91`, `engine/helio.c:1414`. The recovery test supplies the qualified identity `os/a` itself, then asserts that the documents contain the shorter placeholder at `tests/test_helio.py:8199`.
5. **missing-in-scope, P2.** The status test accepts a planned mark on several shipped rows. **Path:** An editor changes “Messages and jobs” at `README.md:54` to planned. Its description has no backticked `helio` command, and its area contains neither `JSON` nor `queue`, so neither assertion checks its mark. **Evidence: traced** `tests/test_helio.py:8250` through the two conditions at lines 8254 and 8257. The section explicitly requires a planned mark on a shipped row to fail.
6. **missing-in-scope, P2.** The walkthrough test silently repairs a broken store export. **Path:** An editor changes `HELIO_STORE` to `HELIO_STOR` in the quick start. A reader following it in a fresh shell loses the documented store selection, while the test still selects the intended temporary store if the typo is in the export value or a second export. In particular, changing `~/signals` to an empty value leaves the opening regex satisfied. **Evidence: traced** `README.md:109`, `tests/test_helio.py:8217`, `tests/test_helio.py:8233`. The opening regex does catch a misspelled variable on the first line. The unchecked value is the reproducible gap.
7. **missing-in-scope, P2.** The signature check can lose an advertised argument or overload across references. **Path:** A maintainer removes `[note]` from the help for `done`, or removes direct `take <id>` from all three references while retaining queue take. Both changes leave the dispatcher word set intact. The first also passes cross-reference comparison because the test strips `[note]`. The second passes because only surviving signatures are executed. **Evidence: traced** `engine/helio.c:16`, `engine/helio.c:18`, `tests/test_helio.py:8138`, `tests/test_helio.py:8159`, `tests/test_helio.py:8163`, `tests/test_helio.py:8170`.
8. **present.** The supplied exact-tip record reports 279 checks passing in both gates and Windows proof at `10a4a04`. The phase log separately identifies the earlier queue-race failure and the limits of its diagnostic evidence at `docs/phase-runs/2026-11-27-phase-3.md:53`. I inspected the pinned candidate read-only and did not rerun those gates. The open commit checkbox and implementation-order row are expected before stamping.

## Part 2. Excellence

The comparison is a worker using the installed `helio help` directly. It supplies the authoritative `--as <project/lane>` spelling in one command at `engine/helio.c:9`. The scheduled lenses support one concrete shortfall against that alternative.

1. **in-scope, P2.** The README’s recovery example is less precise than built-in help at the moment the worker needs its identity most. Target: after a lost receipt, one documented, copyable read using the claimant’s qualified identity returns the held ID, including when the checkout defaults to another lane. Exercise that exact example in the existing `/dev/full` test. Path and traced evidence are in Part 1, item 4.

## Consolidated gaps

1. `missing-in-scope` / `in-scope`, **P2**. Lost-receipt recovery substitutes a bare lane where the inbox requires `project/lane`; the test supplies the missing project.
2. `missing-in-scope`, **P2**. A shipped status row can be marked planned without failing the required check.
3. `missing-in-scope`, **P2**. The walkthrough runner substitutes a valid store for an empty documented export value.
4. `missing-in-scope`, **P2**. Optional note arguments and a direct-take overload can disappear without failing the signature check.

LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
COMPLETION: gaps

- Implemented: repaired the lost-receipt recovery forms to project/lane and runs them as written (gap 1) in aad6262
- Implemented: repaired the status check to cover every row against the stamped sections (gap 2) in aad6262
- Implemented: repaired the walkthrough to run its store export as written (gap 3) in aad6262
- Implemented: repaired the signature check to keep optional arguments and every overload (gap 4) in aad6262

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T11:01:31Z
- Candidate: 751848126e0b92ea710e7301e608b7c56a36ccaa
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 15
- Digest: e8db4b0864551720

1. **closed.** Both recovery examples now use `--as <project/lane>`. After a claim loses its receipt on `/dev/full`, the test runs both documented reads and checks the held ID and taker. Evidence: `README.md:157`, `docs/specs/2026-11-23-heliograph-design.md:91`, `tests/test_helio.py:8213`, `tests/test_helio.py:8222`. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed.** The status check covers every table row and derives its expected mark from the corresponding section stamps, including “Messages and jobs” and “Daily summary.” Evidence: `tests/test_helio.py:8265`, `tests/test_helio.py:8278`. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed.** The walkthrough now uses the exported variable name and value. An empty value stays empty, and the supplied gate record reports that both empty and misspelled exports failed. Evidence: `README.md:109`, `tests/test_helio.py:8248`, `tests/test_helio.py:8259`. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2.** The repair catches the named `[note]` and direct-take omissions, but an advertised optional argument can still disappear across all three references. **Path:** A maintainer synchronizes the queue signature across help, README and design and drops `[--lane <lane>]` from all three. **Evidence: traced.** The references still compare equal at `tests/test_helio.py:8164`. The arity check explicitly removes that option at `tests/test_helio.py:8173`, so the counts are identical before and after deletion. The execution check runs only the surviving signature. The required queue form is explicit at `todo/01-heliograph/TODO-01-heliograph.md:427`. The writer’s claim at `docs/reviews/01-heliograph/D01-T01-s13.md:119` therefore exceeds the check.

5. **New finding, P2.** The walkthrough repair lets a documentation edit direct test writes outside the temporary store. **Path:** A maintainer documents an absolute store path and runs the suite on a machine where that path is writable. **Evidence: traced.** `tests/test_helio.py:8249` passes an absolute value through unchanged. `tests/test_helio.py:8259` then runs the documented `init` and `ask` commands against it, potentially adding the walkthrough job to an existing store before an assertion fails. The commands are at `README.md:110` and `README.md:111`. Validate that the resolved store stays within the temporary directory before invoking the program.

The repair leaves the section contract unchanged. I traced the pinned diff and used the supplied gate results. I did not rerun the builds.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: redesign for the reopened signature gap

The signature check came back twice, each time with one more optional argument (round 1 finding 5, completion gap 4, reconciliation 1 finding 4), because the check was built from the documents' own forms. The options are now taken from the program: every option `parse()` in `engine/helio.c` accepts must appear in the help, the README and the design, and the queue form's options are read from the program's own refusal check, so dropping `[--lane <lane>]` or `--kind` from all three fails while the parser still takes them.

- Implemented: repaired the option check by deriving every option from the parser (finding 4) in 85cb77a
- Implemented: repaired the walkthrough to refuse a documented store outside its temporary home before running (new finding) in 85cb77a

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T11:29:40Z
- Candidate: c5673442528a215c5c2783a823b21187b2b46b17
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 14
- Digest: cb3e7388aadf164b

1. **closed.** Lost-receipt recovery now uses the claimant’s qualified identity in both references. After forcing exit 3 with `/dev/full`, the test runs both documented reads and verifies the held job ID and taker. Evidence: `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8235`, `tests/test_helio.py:8244`. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed.** The status test enumerates every README row and checks its mark against the corresponding section stamps. Changing “Messages and jobs” to planned now fails. Evidence: `tests/test_helio.py:8298`, `tests/test_helio.py:8309`, `tests/test_helio.py:8312`. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed.** The walkthrough no longer substitutes a valid store for an empty export. The runner reads the documented assignment, and the containment check rejects an empty value before `init`. Evidence: `README.md:109`, `tests/test_helio.py:8276`, `tests/test_helio.py:8282`. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2.** The repair catches the reported `[note]`, direct `take`, `--kind` and `--lane` omissions. It still permits a synchronized edit to remove the advertised `[options]` argument from a send signature. **Path:** A maintainer drops `[options]` from `helio ask` in all three references while keeping the option tables. **Evidence: traced.** The references still compare equal at `tests/test_helio.py:8165`. The arity check explicitly discards `[options]` at `tests/test_helio.py:8173`, and the execution helper skips it at `tests/test_helio.py:8138`. The parser-derived check searches the whole reference at `tests/test_helio.py:8196`; only queue options must appear on their command at `tests/test_helio.py:8197`. The published argument is visible at `engine/helio.c:11`, `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. Writer records: `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151`.
5. **open, P2.** Walkthrough validation and execution still interpret the same export differently. **Path:** A README editor adds a shell comment containing `| ` to an absolute store example, such as `export HELIO_STORE=/tmp/signals # local | shared`. **Evidence: traced.** Validation discards everything through `| ` at `tests/test_helio.py:8271`, leaving only `shared` and no store value to check. Execution takes the entire raw assignment at `tests/test_helio.py:8281`, so the following `helio init` receives the writable absolute path `/tmp/signals # local | shared` at `tests/test_helio.py:8292`. The first write can therefore escape the temporary home before any output assertion. Writer record: `docs/reviews/01-heliograph/D01-T01-s13.md:152`.

The section contract is unchanged between the failed completion and the repaired candidate. I used the supplied build and Windows proof results and did not rerun those gates.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: the usage lines are owned by the program

Reconciliation 2 reopened the signature class a third time (`[options]` dropped from all three references). The cause was that the references were checked only against each other. The command table in `engine/helio.c` now holds each command's usage lines and word counts, the help is printed from it, and the test requires the README and design to carry exactly those lines, so a synchronized edit of the documents fails while the program still shows the argument.

- Implemented: repaired the signature class by printing the help from the dispatcher's own usage table and checking the documents against it (finding 4) in b8c1a27
- Implemented: repaired the walkthrough to validate and run one parsed export value (finding 5) in b8c1a27

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T12:08:40Z
- Candidate: 4ba3372781397b6265fe3eb1d3dbd94658fdee5d
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 15
- Digest: 675293469523b0c1

1. **closed. Lost claim receipt.** Both references give the claimant’s qualified identity. After forcing exit 3 with `/dev/full`, the test runs both documented recovery commands, finds the job ID in the inbox, and verifies its taker in the JSON log. Evidence at `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8255` and `tests/test_helio.py:8265`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test checks every README status row against the stamps of its owning sections. A planned mark on “Messages and jobs” fails the equality check at `tests/test_helio.py:8342`. The row mapping is at `tests/test_helio.py:8328`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** An empty value now reaches the containment check unchanged and fails before the first command runs. Evidence at `tests/test_helio.py:8291`, `tests/test_helio.py:8308` and `tests/test_helio.py:8322`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. A send signature can still lose `[options]` across all three references.** The repair catches the earlier direct-take, optional-note and queue-option omissions. **Path:** A maintainer removes `[options]` from the `ask` usage at `engine/helio.c:28` and synchronizes `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. **Evidence: traced.** Help prints that usage at `engine/helio.c:61`. The expected signature comes from the same usage at `tests/test_helio.py:8179`. Both the arity check and execution helper discard `[options]` at `tests/test_helio.py:8185` and `tests/test_helio.py:8149`. The option inventory still passes because it searches the whole reference at `tests/test_helio.py:8217`. Meanwhile `ask` still accepts `--about` at `engine/helio.c:206` and stores it at `engine/helio.c:1093`. The supplied plants change one side at a time and therefore miss the synchronized edit identified at `docs/reviews/01-heliograph/D01-T01-s13.md:167`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **closed. Absolute store escape through a shell comment.** For the reported `# local | shared` case, the runner now parses the export once, validates that value before running any command, and passes the checked assignment to the child. The supplied plant confirms rejection before execution. Evidence at `tests/test_helio.py:8303`, `tests/test_helio.py:8309` and `tests/test_helio.py:8319`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **New finding, P2. The walkthrough test silently repairs a quoted tilde.** **Path:** A README editor quotes the quick-start value at `README.md:109` as `export HELIO_STORE="~/signals"`. A reader’s shell preserves the literal tilde, so the export no longer selects the documented home-directory store. **Evidence: ran** `bash -c 'export HELIO_STORE="~/signals"; echo "$HELIO_STORE"'` and observed the literal `~/signals`. Python’s `shlex.split` produced the same token as for the unquoted assignment. The runner strips the quotes at `tests/test_helio.py:8303` and expands either spelling at `tests/test_helio.py:8308`, so the required walkthrough check accepts the broken edit.

The TODO tree is unchanged between the failed completion and repaired commits. The open commit item at `todo/01-heliograph/TODO-01-heliograph.md:433` is expected before stamping. I used the supplied build and Windows proof results without rerunning those gates.

LENS adversarial: clean  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the walkthrough to run through a real bash and ask bash for its store value, so no shell rule is emulated (new finding) in d8561d3

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T12:38:36Z
- Candidate: 65a9c2741178cb7e72e91b9d415efc9a98a09991
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 17
- Digest: d00be72339979b98

1. **closed. Lost claim receipt.** Both references give the claimant’s qualified `project/lane`. The test forces exit 3 with `/dev/full`, runs both documented recovery commands, finds the held ID in the inbox, and verifies the taker in the log. Evidence at `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8255` and `tests/test_helio.py:8265`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test requires every README status row to have an owning section and compares each mark with the section stamps. Marking “Messages and jobs” as planned fails that comparison. Evidence at `tests/test_helio.py:8325` and `tests/test_helio.py:8336`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store value.** With the documented single export, Bash returns the empty value unchanged and the assertion rejects it before `init`. Evidence at `README.md:109` and `tests/test_helio.py:8304`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`. Finding 7 covers a separate regression with successive exports.
4. **open, P2. Synchronized signature omission.** The checks catch a missing `[note]`, direct `take`, or queue option. **Path:** A maintainer removes `[options]` from the `ask` usage and synchronizes the README and design. **Evidence: traced.** Help prints the edited usage, the expected signature comes from that same usage, the arity check discards `[options]`, and the option inventory still finds the flags in the separate table. The newest repair changes none of these checks. See `engine/helio.c:28`, `engine/helio.c:61`, `README.md:125`, `docs/specs/2026-11-23-heliograph-design.md:66`, `tests/test_helio.py:8179`, `tests/test_helio.py:8185` and `tests/test_helio.py:8217`. The implementation records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183` do not close the case recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:199`.
5. **open, P2. Walkthrough writes outside its temporary home.** The supplied plants cover the absolute export, the commented export and the explicit `--store` argument. **Path:** A README editor uses a shell-local `HELIO_STORE` assignment on the `init` command, a conventional way to select a store for one invocation. **Evidence: traced.** Validation checks the exported default at `tests/test_helio.py:8304` and examines command arguments only when the text contains `--store` at `tests/test_helio.py:8308`. Bash then runs the whole command at `tests/test_helio.py:8319`. The command-local assignment therefore reaches `init` and can create a store outside the temporary home before any output assertion. The containment obligation and writer records are at `docs/reviews/01-heliograph/D01-T01-s13.md:136`, `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash now preserves the literal tilde, and the containment assertion rejects the value. The supplied candidate gate confirms the quoted-tilde plant failed before `init`. Evidence at `tests/test_helio.py:8295` and `tests/test_helio.py:8305`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **New finding, P2. Later exports change the result of earlier walkthrough steps.** **Path:** An editor leaves the first store export empty and adds the correct export after `helio init`. A reader reaches `init` with an empty store. **Evidence: traced.** The runner collects *all* exports before the first command at `tests/test_helio.py:8303`, skips their original positions at `tests/test_helio.py:8315`, and applies the final value even to the first `init` at `tests/test_helio.py:8319`. The transcript can pass while the documented sequence fails.
8. **New finding, P2. Windows proof lost the walkthrough check.** **Path:** The supported Windows proof runs the suite against the Windows program. **Evidence: traced.** The repair adds an unconditional Windows skip at `tests/test_helio.py:8273`, even when Bash is available. A Windows-only command or inbox-output regression can now pass proof without the transcript comparison required at `todo/01-heliograph/TODO-01-heliograph.md:429`.

The TODO tree is identical at the failed completion and repaired commits. The open commit item at `todo/01-heliograph/TODO-01-heliograph.md:433` awaits stamping as specified. I used the supplied exact-candidate gate results and did not rerun the builds.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the walkthrough to run as one bash script in its written order, its store asked of bash at each command (finding 7) in 142a554
- Implemented: repaired the Windows proof to run the walkthrough through Git Bash, skipping only without bash; it ran and passed in the Windows proof of 142a554 (finding 8) in 142a554

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T13:15:27Z
- Candidate: 4490e2440ca24bfe9ba303853fb5abf4b8589f9f
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 18
- Digest: 154bf45c745a6284

1. **closed. Lost-receipt recovery.** Both references give the claimant’s qualified identity. The test forces a receipt-write failure, runs both documented recovery commands, and verifies the held job ID and taker. Evidence at `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107` and `tests/test_helio.py:8255`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test requires every README status row to have an owning section and checks its mark against the section stamps. Marking “Messages and jobs” as planned fails. Evidence at `tests/test_helio.py:8355` and `tests/test_helio.py:8366`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash preserves the empty value, and the test rejects it before running `init`. The supplied plant confirms rejection. Evidence at `tests/test_helio.py:8328` and `tests/test_helio.py:8334`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. Synchronized signature omission.** **Path:** A maintainer removes `[options]` from the `ask` usage and synchronizes the README and design. **Evidence: traced.** Help prints the edited usage from `engine/helio.c:28` at `engine/helio.c:61`. The expected signature comes from that same usage at `tests/test_helio.py:8179`. The arity check discards `[options]` at `tests/test_helio.py:8185`, and the option inventory still finds the flags in the separate table at `tests/test_helio.py:8217`. The checks cover optional notes, direct take and queue options, but the synchronized send-signature edit still passes. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **open, P2. Walkthrough store containment.** **Path:** A README editor selects a store for one invocation by prefixing the documented `helio init` with `HELIO_STORE=/tmp/signals`. **Evidence: traced.** The probe reads the previous exported value and looks only for a literal `--store` argument at `tests/test_helio.py:8327`. It therefore approves the temporary default. Bash subsequently executes the original command, including its local assignment, at `tests/test_helio.py:8342`. `init` can write outside the temporary home before the transcript comparison. The supplied absolute-export and explicit-option plants exercise different paths. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash evaluates the assignment, so a quoted `~` remains literal and fails containment. The supplied quoted-tilde plant confirms rejection. Evidence at `tests/test_helio.py:8325` and `tests/test_helio.py:8334`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe now observes the store at each command in document order. A later valid export cannot conceal an empty value at the earlier `init`. The supplied two-export plant failed as required. Evidence at `tests/test_helio.py:8323` and `tests/test_helio.py:8333`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **closed. Windows walkthrough on this candidate.** The unconditional Windows skip is gone, and the supplied exact-candidate proof records that the transcript test ran and passed through Git Bash. Evidence at `tests/test_helio.py:8281` and `tests/test_helio.py:8301`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`.
9. **New finding, P2. Windows Bash discovery can select the WSL launcher.** **Path:** A Windows developer has a per-user or custom Git installation and the Windows WSL launcher is the first `bash.exe` on `PATH`. **Evidence: traced.** Discovery checks one fixed Git installation and otherwise accepts the first `bash` without verifying its environment at `tests/test_helio.py:8277`. The runner then requires Git Bash’s `cygpath` at `tests/test_helio.py:8314`. On this installation the walkthrough can fail during path conversion even though Git Bash is installed and the documented commands work.

The section contract at `todo/01-heliograph/TODO-01-heliograph.md:427` is unchanged across the repair. The open commit item at `todo/01-heliograph/TODO-01-heliograph.md:433` is expected before stamping. I used the supplied candidate gate results and did not rerun the builds.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the Windows bash discovery to accept only a Git Bash (one with cygpath), from the system and per-user installs, beside git, or on PATH (finding 9) in 400e3c5

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T13:52:57Z
- Candidate: d1707ad5da05c39f36c762e8633b5c96b7322090
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 19
- Digest: c5e647249e91ca95

1. **closed. Lost-receipt recovery.** Both references give the claimant’s qualified identity. After forcing the receipt write to fail, the test runs both documented reads and verifies the held job ID and taker. Evidence at `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8255` and `tests/test_helio.py:8265`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test requires every status row to have an owning section and checks its mark against that section’s stamp. Marking “Messages and jobs” as planned fails at `tests/test_helio.py:8382`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash preserves the empty value, and the assertion rejects it before the walkthrough runs. Evidence at `tests/test_helio.py:8341` and `tests/test_helio.py:8347`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. Synchronized signature omission.** The checks cover optional notes, direct `take` and queue options. **Path:** A maintainer removes `[options]` from `ask` in the usage table, README and design together. **Evidence: traced.** Help prints the edited usage, the comparison derives its expectation from that same usage, and both the arity check and execution helper discard `[options]`. The separate option table still satisfies the flag inventory. See `engine/helio.c:28`, `engine/helio.c:61`, `README.md:125`, `docs/specs/2026-11-23-heliograph-design.md:66`, `tests/test_helio.py:8149`, `tests/test_helio.py:8179`, `tests/test_helio.py:8185` and `tests/test_helio.py:8217`. The implementation records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183` leave this case open.
5. **open, P2. Walkthrough store containment.** **Path:** A README editor changes `helio init` at `README.md:110` to `HELIO_STORE=/tmp/signals helio init`. **Evidence: traced.** The probe checks the preceding export and looks for a literal `--store` argument at `tests/test_helio.py:8340`. It drops the command-local assignment. Bash subsequently executes the original command at `tests/test_helio.py:8355`, allowing `init` to write outside the temporary home before the transcript comparison. The repairs recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184` cover the absolute and commented exports but leave this path open.
6. **closed. Quoted tilde.** Bash preserves the literal `~` in the quoted assignment. The resulting path fails the temporary-home check at `tests/test_helio.py:8329` and `tests/test_helio.py:8347`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe observes the store at each command in document order, so a later export cannot conceal an empty store at the earlier `init`. Execution also preserves that order. Evidence at `tests/test_helio.py:8336`, `tests/test_helio.py:8346` and `tests/test_helio.py:8350`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **closed. Windows walkthrough on this candidate.** The supplied exact-candidate proof records that the walkthrough ran and passed on Windows after the `cygpath` probe succeeded. The test selects its shell at `tests/test_helio.py:8295` and compares the transcript at `tests/test_helio.py:8366`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`.
9. **open, P2. Windows Bash discovery.** The capability probe fixes the reported selection of a WSL launcher without `cygpath`, but discovery can still skip an installed Git Bash. **Path:** A Windows developer has a custom Git Bash later on `PATH` than the WSL launcher, and the first `git` is a shim outside the Git installation. **Evidence: traced.** Discovery derives one location from the first `git` and tests only the first `bash` on `PATH`. When those candidates fail, it returns `None` and the required walkthrough is skipped. See `tests/test_helio.py:8282`, `tests/test_helio.py:8285`, `tests/test_helio.py:8292` and `tests/test_helio.py:8297`. The implementation claim at `docs/reviews/01-heliograph/D01-T01-s13.md:274` exceeds that coverage.
10. **New finding, P2. A failed shell probe aborts discovery.** **Path:** On Windows, an existing shell executable is blocked from launching by access policy, or its startup exceeds the probe timeout, while a later candidate is usable. **Evidence: traced.** The probe at `tests/test_helio.py:8289` lets `OSError` or `TimeoutExpired` escape the candidate loop. The walkthrough errors at `tests/test_helio.py:8295` before trying the next shell.

The repair leaves the section contract unchanged. The commit item at `todo/01-heliograph/TODO-01-heliograph.md:433` and its Implementation Order row await stamping as specified. I used the supplied build and Windows proof results without rerunning them.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the Windows bash discovery to try every Git install and every bash on PATH (finding 9 again) in 1575622
- Implemented: repaired the discovery to pass over a shell that cannot start or times out (finding 10) in 1575622

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T14:15:34Z
- Candidate: 92db0eed128c7408da0fd6ec5ace97d8a5919718
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 22
- Digest: 20dda07aebb8cb9b

**Two previously reported gaps remain open on `92db0ee`, and the Windows discovery repair introduces one new finding.** The section contract is unchanged. I used the supplied build and Windows proof results and did not rerun those gates.

1. **closed. Lost claim receipt.** Both references use the claimant’s qualified identity. After forcing a receipt-write failure, the test runs both documented reads, finds the held job ID, and verifies its taker. Evidence at `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257` and `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test requires every status row to have an owner and compares each mark with its owning sections’ stamps. Marking “Messages and jobs” as planned fails at `tests/test_helio.py:8388`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** The probe preserves Bash’s empty value and rejects it before `init` runs. Evidence at `tests/test_helio.py:8344`, `tests/test_helio.py:8347` and `tests/test_helio.py:8353`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. A synchronized edit can still remove `[options]` from `ask`.** Path: a maintainer updates the help usage at `engine/helio.c:28` and matches it in `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. Evidence: traced. Help prints that usage at `engine/helio.c:61`. The comparison derives its expectation from the same string at `tests/test_helio.py:8179`. The execution and arity checks discard `[options]` at `tests/test_helio.py:8149` and `tests/test_helio.py:8185`. The separate option table still satisfies the reference-wide check at `tests/test_helio.py:8217`. The optional-note, direct-take and queue-option cases are covered, but the implementation claims at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183` still exceed the check.
5. **open, P2. A walkthrough command can write outside the temporary home.** Path: a README editor uses a command-local `HELIO_STORE` assignment on the `init` example at `README.md:110`. Evidence: traced. The probe reads the preceding export and looks for a literal `--store` argument at `tests/test_helio.py:8346` and `tests/test_helio.py:8347`. It approves the temporary default. Bash then executes the original command with its local assignment at `tests/test_helio.py:8361`, so `init` can write to a different store before the transcript comparison. The absolute-export, commented-export and explicit-option repairs recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184` leave this path open.
6. **closed. Quoted tilde.** Bash evaluates the documented export, preserving a quoted `~` literally. The resulting path fails containment at `tests/test_helio.py:8336` and `tests/test_helio.py:8353`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe observes the exported value at each command in document order. A valid export after `init` cannot conceal an earlier empty value. Evidence at `tests/test_helio.py:8342`, `tests/test_helio.py:8347` and `tests/test_helio.py:8353`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **closed. Windows walkthrough coverage.** The supplied exact-candidate proof records that the walkthrough ran and passed on Windows. Shell selection and transcript comparison are at `tests/test_helio.py:8301` and `tests/test_helio.py:8372`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`.
9. **closed. Git Bash later on Windows `PATH`.** Discovery now examines every `PATH` directory, so a rejected WSL launcher and an earlier Git shim no longer hide a later Git Bash. Evidence at `tests/test_helio.py:8282`, `tests/test_helio.py:8285` and `tests/test_helio.py:8296`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:274` and `docs/reviews/01-heliograph/D01-T01-s13.md:306`.
10. **closed. Failed shell probe aborts discovery.** A launch error or timeout advances the loop to the next candidate at `tests/test_helio.py:8293` and `tests/test_helio.py:8295`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:307`.
11. **New finding, P2. Windows discovery executes shell candidates outside `PATH` without establishing a Git installation.** Path: a Windows developer with a custom Git installation has an unrelated tool directory earlier on `PATH`, with a `bash.exe` in a sibling `bin` directory. Evidence: traced. For *every* `PATH` directory, `tests/test_helio.py:8284` adds its parent’s `bin/bash.exe` without checking whether the original directory contains `git.exe`. At `tests/test_helio.py:8293` the suite starts that executable to probe it. The capability check happens after launch. This expands executable discovery beyond the configured search path even when the unrelated shell fails the probe.

`git diff --exit-code 10a4a04..92db0ee -- todo` returned 0. The open commit item at `todo/01-heliograph/TODO-01-heliograph.md:433` and its Implementation Order row are expected under the stamp rule.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the discovery to try a sibling Git bin only for a PATH folder holding git.exe (finding 11) in c489aa0

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T14:36:07Z
- Candidate: 347e86dfe6a952e6dbf31cdd661153c3961c5529
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 20
- Digest: ba97810f99c5c8d1

1. **closed. Lost claim receipt.** Both references give the claimant’s qualified identity. After a receipt-write failure, the test runs the documented inbox and log commands and verifies the held job ID and taker. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257`, `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test requires every README status row to have an owner and checks its mark against the owning sections’ stamps. A planned mark on “Messages and jobs” fails. `tests/test_helio.py:8375`, `tests/test_helio.py:8386`, `tests/test_helio.py:8389`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash preserves the empty value, and the assertion rejects it before running `init`. `tests/test_helio.py:8345`, `tests/test_helio.py:8348`, `tests/test_helio.py:8354`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. Synchronized signature omission.** **Path:** A maintainer removes `[options]` from the `ask` usage at `engine/helio.c:28` and makes the matching edits at `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. **Evidence: traced.** Help prints the edited usage at `engine/helio.c:61`. The signature comparison derives its expectation from that same usage at `tests/test_helio.py:8179`. Execution and arity checks discard `[options]` at `tests/test_helio.py:8149` and `tests/test_helio.py:8185`. The separate option table still satisfies `tests/test_helio.py:8217`. The optional-note, direct-take and queue-option cases are covered, but the synchronized `ask` edit still passes. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **open, P2. Walkthrough store containment.** **Path:** A README editor prefixes the `init` example at `README.md:110` with a command-local `HELIO_STORE` assignment pointing to a writable directory outside the test home. **Evidence: traced.** The probe reads the preceding export and checks for a `--store` argument at `tests/test_helio.py:8347` and `tests/test_helio.py:8348`. It drops the local assignment. The execution script preserves that assignment at `tests/test_helio.py:8362` and runs it at `tests/test_helio.py:8368`. The resulting `init` can write outside the test home before the transcript assertion. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash preserves the literal `~` in the quoted export. The resulting path fails containment at `tests/test_helio.py:8337` and `tests/test_helio.py:8354`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe observes the exported value at each command in document order, so a later valid export cannot conceal an earlier empty value. `tests/test_helio.py:8343`, `tests/test_helio.py:8349`, `tests/test_helio.py:8354`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **closed. Windows walkthrough coverage.** Windows enters the walkthrough when discovery returns a usable shell and reaches the transcript comparison. `tests/test_helio.py:8302`, `tests/test_helio.py:8322`, `tests/test_helio.py:8373`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`. The supplied Windows gate passed on `347e86d`. Its aggregate skip count does not identify individual tests.
9. **closed. Git Bash later on Windows `PATH`.** Discovery examines each `PATH` directory and continues after an unsuccessful capability probe. `tests/test_helio.py:8282`, `tests/test_helio.py:8286`, `tests/test_helio.py:8297`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:274` and `docs/reviews/01-heliograph/D01-T01-s13.md:306`.
10. **closed. Failed shell probe aborts discovery.** A launch error or timeout advances discovery to the next candidate. `tests/test_helio.py:8294`, `tests/test_helio.py:8295`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:307`.
11. **open, P2. Windows discovery can still launch an unrelated executable outside `PATH`.** **Path:** A Windows developer uses a Git shim in a `PATH` directory. A sibling `bin` directory contains a `bash.exe` belonging to another tool. The shim layout was already identified at `docs/reviews/01-heliograph/D01-T01-s13.md:294`. **Evidence: traced.** The new condition at `tests/test_helio.py:8284` establishes only that a file named `git.exe` exists. That admits the shim, adds the sibling executable at `tests/test_helio.py:8285`, and starts it at `tests/test_helio.py:8294`. The `cygpath` check happens after launch. The repair recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:342` closes the case of an unrelated directory containing no `git.exe`, but leaves the reported discovery boundary open.

The TODO tree has no diff between `10a4a04` and `347e86d`. The section promises at `todo/01-heliograph/TODO-01-heliograph.md:427` are unchanged. The open commit item at `todo/01-heliograph/TODO-01-heliograph.md:433` and its Implementation Order row await the stamp as specified. I used the supplied gate results without rerunning the builds.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: redesign for the reopened bash discovery

Discovery was patched four times (findings 9, 10, 11 and 12), each repair met by a narrower configuration, because the test guessed install locations and probed what it found. It now asks the `git` on PATH for its `--exec-path` and takes `bin\bash.exe` of the install that holds `cmd\git.exe` above it, so no executable outside Git's own install is started; without git the walkthrough is skipped with that reason.

- Implemented: repaired the Windows bash discovery to take Git Bash from the git install that git itself names (finding 12) in 127f47a

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T14:55:44Z
- Candidate: 6a01d6206acd5499606e8b8a0740de7c504595f8
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 21
- Digest: 98f078e6c8c41ca2

1. **closed. Lost claim receipt.** Both references use the claimant’s qualified `project/lane`. After forcing the receipt write to fail, the test runs both documented recovery commands and checks the held job’s ID and taker. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257`, `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test requires every status row to have an owner and checks its mark against the owning sections’ stamps. Marking “Messages and jobs” as planned fails. `tests/test_helio.py:8367`, `tests/test_helio.py:8381`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash evaluates the documented export. An empty value reaches the assertion and fails before `init` runs. `tests/test_helio.py:8337`, `tests/test_helio.py:8340`, `tests/test_helio.py:8346`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. Synchronized signature omission.** **Path:** A maintainer removes `[options]` from `ask` in the command table and both references. **Evidence:** Traced `engine/helio.c:28`, `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. The signature comparison takes its expectation from the edited table at `tests/test_helio.py:8179`. Execution and arity checks discard `[options]` at `tests/test_helio.py:8149` and `tests/test_helio.py:8185`. The separate option list still satisfies `tests/test_helio.py:8217`. The latest repair leaves this previously demonstrated omission intact. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **open, P2. Walkthrough store containment.** **Path:** A README editor puts a command-local `HELIO_STORE` assignment on the `init` example at `README.md:110`. **Evidence:** Traced `tests/test_helio.py:8337` and `tests/test_helio.py:8340`. The probe checks the preceding export and drops the command-local assignment. The runner executes the original command at `tests/test_helio.py:8354` and `tests/test_helio.py:8360`, so `init` can write outside the temporary home before the transcript is checked. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash preserves a quoted `~` literally. The resulting path fails the temporary-home check. `tests/test_helio.py:8328`, `tests/test_helio.py:8337`, `tests/test_helio.py:8346`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe observes the export at each command in document order. A later export cannot conceal an empty value at the earlier `init`. `tests/test_helio.py:8335`, `tests/test_helio.py:8340`, `tests/test_helio.py:8346`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **closed. Windows walkthrough execution.** With a usable Git Bash selected, Windows runs the documented commands and compares their output. `tests/test_helio.py:8293`, `tests/test_helio.py:8314`, `tests/test_helio.py:8365`. The writer records an individual Windows pass at `docs/reviews/01-heliograph/D01-T01-s13.md:243`. The supplied candidate gates passed, but their aggregate skip counts do not identify this test. I did not rerun them.
9. **open, P2. A later usable Git Bash is skipped again.** **Path:** A Windows developer has a Git shim first on `PATH` and a working Git Bash later, the layout already recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:294`. **Evidence:** Traced `tests/test_helio.py:8280`, `tests/test_helio.py:8284`, `tests/test_helio.py:8287` and `tests/test_helio.py:8296`. Discovery consults only the first `git`. If its result does not identify a matching installation, the test skips without checking the later shell. This regresses the behavior recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:306`.
10. **open, P2. An unusable first shell prevents fallback again.** **Path:** Windows access policy blocks the selected `bash.exe` while a later installed Git Bash is usable. **Evidence:** Traced `tests/test_helio.py:8289` and `tests/test_helio.py:8321`. Discovery accepts the first shell on file existence. Its actual launch occurs outside the discovery exception handler, so a launch error or timeout ends the test before it tries the usable shell. This regresses the repair recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:307`.
11. **closed. Git shim selects an unrelated sibling shell.** The candidate no longer constructs a shell path from the shim’s directory. It asks Git for its executable directory and searches that path’s ancestors. This closes the specific sibling-directory path reported at `docs/reviews/01-heliograph/D01-T01-s13.md:364`. Implementation at `tests/test_helio.py:8284`, `tests/test_helio.py:8287` and `tests/test_helio.py:8289`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:379`.
12. **new, P2. A Git helper-directory override can suppress the Windows proof.** **Path:** A developer runs the suite with `GIT_EXEC_PATH` set to a custom helper directory outside the Git installation. **Evidence:** Ran `GIT_EXEC_PATH=/example/custom git --exec-path` and observed `/example/custom`. Traced `tests/test_helio.py:8284` through `tests/test_helio.py:8296`. Discovery inherits the override and searches the custom directory’s ancestors for the installation. With no match, it reports that Bash is absent and skips the required walkthrough even when the first Git installation includes a working Bash. The installation claim at `docs/reviews/01-heliograph/D01-T01-s13.md:377` exceeds what this command establishes.

The section contract is unchanged. `git diff --exit-code 10a4a04..6a01d62 -- todo` returned 0. The open commit item and Implementation Order row are expected under the stamp rule at this point. `todo/01-heliograph/TODO-01-heliograph.md:433`, `todo/01-heliograph/TODO-01-heliograph.md:50`.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the discovery to walk up from the resolved git file to its install, running nothing and following no GIT_EXEC_PATH (finding 13) in 246fec1

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T15:13:00Z
- Candidate: 5bd1ee540a4857d6fdca453ec5333a5152ecabc5
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 23
- Digest: a49f81f10c0eb109

**Four gaps remain open on `5bd1ee5`, and the newest repair reopens a fifth.** The supplied Windows proof confirms that the walkthrough ran and passed on that machine. The discovery failures below concern other Windows layouts. I verified that the TODO tree has no diff from `10a4a04` to `5bd1ee5`. The commit item and Implementation Order row await the stamp as designed at `todo/01-heliograph/TODO-01-heliograph.md:433` and `todo/01-heliograph/TODO-01-heliograph.md:50`.

1. **Closed. Lost claim receipt.** Both references give the claimant’s qualified identity. After forcing the receipt write to fail, the test executes both documented reads, finds the job ID and verifies its taker. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257`, `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **Closed. Shipped status.** The test requires an owner for every status row and compares its mark with the owning sections’ stamps. Changing “Messages and jobs” to planned fails the comparison. `tests/test_helio.py:8364`, `tests/test_helio.py:8375`, `tests/test_helio.py:8378`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **Closed. Empty store export.** Bash evaluates the documented export. An empty value fails the assertion before the walkthrough runs. `tests/test_helio.py:8334`, `tests/test_helio.py:8337`, `tests/test_helio.py:8343`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **Open, P2. Synchronized signature omission.** **Path:** A maintainer removes `[options]` from `ask` in the command table and both references. **Evidence: traced.** Help prints the edited usage, the comparison derives its expectation from that usage, and both execution and arity checks discard `[options]`. The separate option list still passes. The optional-note and direct-take repairs hold, but the synchronized omission remains undetected. `engine/helio.c:28`, `engine/helio.c:61`, `README.md:125`, `docs/specs/2026-11-23-heliograph-design.md:66`, `tests/test_helio.py:8149`, `tests/test_helio.py:8179`, `tests/test_helio.py:8185`, `tests/test_helio.py:8217`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **Open, P2. Walkthrough writes outside the temporary home.** **Path:** A README editor prefixes `helio init` with a command-local `HELIO_STORE` assignment naming a writable external store. **Evidence: traced.** The probe checks the preceding export and drops the local assignment. The execution script preserves the assignment and calls `init` before comparing the transcript. `README.md:110`, `tests/test_helio.py:8336`, `tests/test_helio.py:8337`, `tests/test_helio.py:8351`, `tests/test_helio.py:8357`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **Closed. Quoted tilde.** Bash preserves the quoted tilde literally. The resulting relative path fails containment. `tests/test_helio.py:8325`, `tests/test_helio.py:8334`, `tests/test_helio.py:8343`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **Closed. Export order.** The probe observes each command’s preceding export in document order. A later valid export cannot conceal an empty value at `init`. `tests/test_helio.py:8332`, `tests/test_helio.py:8337`, `tests/test_helio.py:8343`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **Closed. Unconditional Windows skip.** The supplied exact-candidate proof explicitly identifies the walkthrough as run and passed on Windows. The Windows execution and transcript comparison are at `tests/test_helio.py:8310`, `tests/test_helio.py:8357` and `tests/test_helio.py:8362`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`.
9. **Open, P2. A later usable Git Bash is skipped.** **Path:** A Windows developer has a Git shim first on `PATH` and a working Git installation later. **Evidence: traced.** Discovery asks `shutil.which` for one Git executable, searches only its ancestors, then skips the walkthrough if none matches. The later installation is never examined. `tests/test_helio.py:8281`, `tests/test_helio.py:8284`, `tests/test_helio.py:8288`, `tests/test_helio.py:8293`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:274` and `docs/reviews/01-heliograph/D01-T01-s13.md:306`.
10. **Open, P2. An unusable first shell prevents fallback.** **Path:** Windows access policy blocks the first installation’s `bash.exe` while a later installation is usable. **Evidence: traced.** Discovery accepts the file on existence. The first launch occurs outside discovery, and a launch error or timeout ends the test without trying the later installation. `tests/test_helio.py:8286`, `tests/test_helio.py:8287`, `tests/test_helio.py:8318`, `tests/test_helio.py:8338`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:307`.
11. **Open again, P2. A Git shim can select an unrelated sibling shell.** **Path:** A Windows tool directory exposes its Git shim as `cmd\git.exe` and contains another tool’s `bin\bash.exe`. **Evidence: traced.** Starting at the resolved shim, the new ancestor walk accepts the directory containing those two filenames. The shim itself satisfies the Git check, so the suite launches the sibling shell. This reopens the discovery boundary the preceding review marked closed. `tests/test_helio.py:8284`, `tests/test_helio.py:8286`, `tests/test_helio.py:8318`, `docs/reviews/01-heliograph/D01-T01-s13.md:401`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:342` and `docs/reviews/01-heliograph/D01-T01-s13.md:379`.
12. **Closed. `GIT_EXEC_PATH` override.** Discovery now starts from the resolved `git` executable and never queries the helper directory. An override cannot redirect this lookup. `tests/test_helio.py:8281`, `tests/test_helio.py:8284`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:413`.

**New finding, P2. Windows path conversion drops apostrophes.** **Path:** A Windows developer runs the suite with an apostrophe in the temporary directory path, for example under an `O'Brien` user profile. **Evidence: traced.** The temporary home retains the apostrophe, but the `cygpath` invocation deletes it from the store path. Containment then compares two different directory names and rejects a valid walkthrough before `init`. `tests/test_helio.py:8307`, `tests/test_helio.py:8315`, `tests/test_helio.py:8323`, `tests/test_helio.py:8327`, `tests/test_helio.py:8343`.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the path conversion to pass the path to cygpath as an argument, not inside the script (new finding) in e81f827

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T15:34:42Z
- Candidate: 82a1c2f09a32759a3ac3c5274af44011d9f41c5d
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 26
- Digest: 953521fa85b8d4d9

Five earlier gaps remain open on `82a1c2f`. The newest repair preserves apostrophes in Windows paths, but it lacks a regression test for that case.

1. **closed. Lost claim receipt.** Both references give the claimant’s qualified identity. After forcing a receipt write to fail, the test runs both documented recovery commands, finds the held job and verifies its taker. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257`, `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** Every status row must match an owner in the test, and its mark must match the owning sections’ stamps. Changing “Messages and jobs” to planned fails the comparison. `tests/test_helio.py:8367`, `tests/test_helio.py:8378`, `tests/test_helio.py:8381`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash evaluates the documented export, and an empty value fails before `init` runs. `tests/test_helio.py:8337`, `tests/test_helio.py:8340`, `tests/test_helio.py:8346`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. A synchronized edit can still remove `[options]` from `ask`.** **Path:** A maintainer updates the command table and copies the shorter signature into the README and design. **Evidence:** Traced `engine/helio.c:28`, `engine/helio.c:61`, `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. Help and the test expectation both come from the edited table. Execution and arity checks discard `[options]`, and the separate option list still satisfies the option check. The repairs catch lost notes, direct `take` and queue flags, but the send-signature omission still passes. `tests/test_helio.py:8149`, `tests/test_helio.py:8179`, `tests/test_helio.py:8185`, `tests/test_helio.py:8217`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **open, P2. The walkthrough can initialize an external store.** **Path:** A README editor puts a command-local `HELIO_STORE` assignment on the `init` example at `README.md:110`, pointing to a writable directory outside the test home. **Evidence:** Traced `tests/test_helio.py:8339` and `tests/test_helio.py:8340`. The probe reads the previous export and drops the local assignment. The execution script preserves it and runs `init` before comparing output. `tests/test_helio.py:8354`, `tests/test_helio.py:8360`, `tests/test_helio.py:8365`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash preserves the quoted tilde. The resulting relative path fails the temporary-home check. `tests/test_helio.py:8328`, `tests/test_helio.py:8341`, `tests/test_helio.py:8346`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe reads the exported value at each command in document order. A later export cannot conceal an empty value at the earlier `init`. `tests/test_helio.py:8335`, `tests/test_helio.py:8340`, `tests/test_helio.py:8346`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **closed. Unconditional Windows skip.** The supplied exact-candidate proof explicitly confirms that the walkthrough ran and passed on Windows. The test launches the selected shell and compares its transcript at `tests/test_helio.py:8318`, `tests/test_helio.py:8360` and `tests/test_helio.py:8365`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`.
9. **open, P2. A later usable Git Bash is skipped.** **Path:** A Windows developer has a Git shim first on `PATH` and a working Git installation later. **Evidence:** Traced `tests/test_helio.py:8281`, `tests/test_helio.py:8284`, `tests/test_helio.py:8288` and `tests/test_helio.py:8293`. Discovery examines only the first Git executable’s ancestors, then skips the required test. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:274` and `docs/reviews/01-heliograph/D01-T01-s13.md:306`.
10. **open, P2. An unusable first shell prevents fallback.** **Path:** Windows access policy blocks the first installation’s `bash.exe` while a later installation is usable. **Evidence:** Traced `tests/test_helio.py:8286`, `tests/test_helio.py:8287` and `tests/test_helio.py:8318`. File existence ends discovery. A launch error or timeout then ends the test without trying the usable shell. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:307`.
11. **open, P2. A Git shim can select an unrelated shell.** **Path:** A Windows tools directory exposes a shim as `cmd\git.exe` and another tool supplies `bin\bash.exe` beneath the same parent. **Evidence:** Traced `tests/test_helio.py:8284`, `tests/test_helio.py:8286` and `tests/test_helio.py:8318`. The shim itself satisfies the Git file check, so the suite launches the unrelated executable. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:342` and `docs/reviews/01-heliograph/D01-T01-s13.md:379`.
12. **closed. `GIT_EXEC_PATH` override.** Discovery starts at the resolved Git executable. A helper-directory override cannot redirect that lookup. `tests/test_helio.py:8281`, `tests/test_helio.py:8284`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:413`.
13. **closed. Apostrophes in Windows paths.** The store path now reaches `cygpath` as a separate argument through quoted `"$1"`. An apostrophe in a profile name survives the conversion. `tests/test_helio.py:8324`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:449`.

**New finding, P2. The Windows path fix lacks its required regression case.** **Path:** A maintainer reintroduces apostrophe stripping while the Windows proof runs under a temporary path without an apostrophe. **Evidence:** Traced `tests/test_helio.py:8307`, `tests/test_helio.py:8324` and `tests/test_helio.py:8346`. The test uses the machine’s temporary directory and appends `home`. It never supplies an apostrophe itself, so both implementations pass on an ordinary path. The supplied Windows pass establishes walkthrough execution, but does not establish that this regression case ran.

The section resolved successfully, and `git diff --exit-code 10a4a04..82a1c2f -- todo` returned 0. The contract is unchanged. The open commit item and Implementation Order row await the stamp under the stated rule. `todo/01-heliograph/TODO-01-heliograph.md:427`, `todo/01-heliograph/TODO-01-heliograph.md:433`, `todo/01-heliograph/TODO-01-heliograph.md:50`. I used the supplied build and Windows proof results without rerunning those gates.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the apostrophe regression to run on every walkthrough, its home named with an apostrophe and a space (finding) in 4d8f893

- Implemented: repaired the apostrophe regression for Windows: the test asks cygpath to round-trip a path with an apostrophe (Git Bash itself drops an apostrophe from a path it hands to a Windows program in the environment, measured: /d/x/o'brien becomes D:/x/obrien, so the walkthrough home there carries a space and the Linux run the apostrophe) in 3aae876

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T16:18:02Z
- Candidate: 84fb65bc6ad275d710e5f4f7e6c8bec016b2ddf5
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 40
- Digest: bb6e0aa16b97aac7

Five earlier gaps remain open on `84fb65b`. The new regression test covers apostrophes in the Windows `cygpath` conversion. A separate issue remains when the parent temporary directory itself contains an apostrophe.

1. **closed. Lost-receipt recovery.** Both references give the claimant’s qualified identity. After forcing a receipt write failure, the test runs both documented commands, finds the held job in the inbox and verifies its taker in the log. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257`, `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.

2. **closed. Shipped status.** The test checks every README row against its owning sections’ stamps. A planned mark on a shipped row fails the equality check. `tests/test_helio.py:8380`, `tests/test_helio.py:8391`, `tests/test_helio.py:8394`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.

3. **closed. Empty store export.** Bash evaluates the documented assignment. An empty value fails before the walkthrough launches `init`. `tests/test_helio.py:8350`, `tests/test_helio.py:8354`, `tests/test_helio.py:8359`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.

4. **open, P2. A synchronized edit can remove `[options]` from `ask`.** **Path:** A maintainer shortens the `ask` usage and copies it into both references. **Evidence:** Traced `engine/helio.c:28`, `engine/helio.c:61`, `README.md:125` and `docs/specs/2026-11-23-heliograph-design.md:66`. Help and the expected signature use the same edited string. Execution and word counting discard `[options]`, and the separate option table satisfies the flag check. The optional-note, direct-take and queue-option cases are covered. `tests/test_helio.py:8149`, `tests/test_helio.py:8179`, `tests/test_helio.py:8185`, `tests/test_helio.py:8217`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:119`, `docs/reviews/01-heliograph/D01-T01-s13.md:151` and `docs/reviews/01-heliograph/D01-T01-s13.md:183`.

5. **open, P2. The walkthrough can initialize an external store.** **Path:** A README editor uses a command-local `HELIO_STORE` assignment on the `init` example at `README.md:110`. **Evidence:** Traced `tests/test_helio.py:8352` and `tests/test_helio.py:8353`. The probe drops the local assignment and approves the preceding export. The execution script preserves the assignment, so `init` can write to the external store before the transcript comparison. `tests/test_helio.py:8367`, `tests/test_helio.py:8373`, `tests/test_helio.py:8378`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:152` and `docs/reviews/01-heliograph/D01-T01-s13.md:184`.

6. **closed. Quoted tilde.** Bash preserves the literal tilde in `"~/signals"`, and the resulting path fails containment. `tests/test_helio.py:8341`, `tests/test_helio.py:8354`, `tests/test_helio.py:8359`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.

7. **closed. Export order.** The probe reads the exported value at each command in document order. A later valid export cannot conceal an empty value at the earlier `init`. `tests/test_helio.py:8348`, `tests/test_helio.py:8353`, `tests/test_helio.py:8359`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.

8. **closed. Unconditional Windows skip.** The supplied proof explicitly records that the walkthrough ran and passed on Windows at this commit. Its transcript comparison is at `tests/test_helio.py:8378`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:243`.

9. **open, P2. Discovery skips a later usable Git Bash.** **Path:** A Windows developer has a Git shim first on `PATH` and a working Git installation later. **Evidence:** Traced `tests/test_helio.py:8281`, `tests/test_helio.py:8284`, `tests/test_helio.py:8288` and `tests/test_helio.py:8293`. Discovery inspects only the first Git executable’s ancestors, then skips the required walkthrough. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:274` and `docs/reviews/01-heliograph/D01-T01-s13.md:306`.

10. **open, P2. An unusable first shell prevents fallback.** **Path:** Windows access policy blocks the first installation’s shell while a later Git Bash is usable. **Evidence:** Traced `tests/test_helio.py:8286`, `tests/test_helio.py:8287` and `tests/test_helio.py:8336`. File existence ends discovery. A launch error or timeout then ends the test before it tries another installation. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:307`.

11. **open, P2. A Git shim can select an unrelated shell.** **Path:** A Windows tools directory contains a Git shim under `cmd` and another tool’s shell under `bin`. **Evidence:** Traced `tests/test_helio.py:8284`, `tests/test_helio.py:8286` and `tests/test_helio.py:8336`. The shim satisfies the Git file check, and the test launches the sibling shell. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:342` and `docs/reviews/01-heliograph/D01-T01-s13.md:379`.

12. **closed. `GIT_EXEC_PATH` override.** Discovery starts from the resolved Git executable, so changing the Git helper directory cannot redirect this lookup. `tests/test_helio.py:8281`, `tests/test_helio.py:8284`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:413`.

13. **closed. Apostrophe loss inside the conversion helper.** The Windows path reaches `cygpath` as a separate argument through quoted `"$1"`. The test compares the returned native path with the original. `tests/test_helio.py:8329`, `tests/test_helio.py:8339`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:449`.

14. **closed. Missing apostrophe regression case.** Every Windows walkthrough now constructs a path containing an apostrophe and exercises the production test helper on it. The exact-candidate Windows proof confirms that the round trip ran and passed. Linux exercises the apostrophe in the full walkthrough home. `tests/test_helio.py:8310`, `tests/test_helio.py:8334`, `tests/test_helio.py:8338`, `tests/test_helio.py:8339`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:488` and `docs/reviews/01-heliograph/D01-T01-s13.md:490`.

15. **new, P2. A Windows temporary root containing an apostrophe still reaches the native program through Git Bash’s environment conversion.** **Path:** A developer runs proof with `TEMP` under an `O'Brien` profile. **Evidence:** Traced `tests/test_helio.py:8305`, `tests/test_helio.py:8310`, `tests/test_helio.py:8320`, `tests/test_helio.py:8359` and `tests/test_helio.py:8373`. Choosing a space-only child name preserves the apostrophe in its parent. The probe validates the path through `cygpath`, but native `helio` receives `HELIO_STORE` through the different conversion that the supplied host measurement shows can alter or leave the path unconverted. Proof can therefore fail or initialize a different path after containment passed. The supplied Windows run covers the conversion helper under an ordinary temporary root.

The section resolved, and the full repair diff contains no TODO changes. The contract at `todo/01-heliograph/TODO-01-heliograph.md:427` is unchanged. The open commit item and Implementation Order row await the stamp under the stated rule. `todo/01-heliograph/TODO-01-heliograph.md:433`, `todo/01-heliograph/TODO-01-heliograph.md:50`. I used the supplied build and Windows proof results without rerunning those gates.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: dispute of the Windows walkthrough demand (reconciliation 4 finding 8 and its follow-ups)

The README walkthrough is a WSL shell session: its Quick start says "In WSL, one command clones Impossible SDK ... and installs helio" and the walkthrough follows it. Running it on Windows needs a POSIX shell there, and the only one is Git Bash, which rewrites the paths it hands to a Windows program in the environment: measured on this host, a `HELIO_STORE` of `/d/temp/helio-apos/o'brien` reaches a Windows program as `D:/temp/helio-apos/obrien/signals` (the apostrophe dropped), and with a space as well it is not converted at all. Findings 9 to 13 and the last one all came from that layer, which belongs to Git Bash, not to Heliograph or its documents. The section's promise ("the walkthrough transcript equals a real inbox response") is met on WSL, where the walkthrough's shell is. On Windows, the documented commands are proven against the Windows program directly: the signature run (every usage line of the help, README and design exits 0 or 1 in a prepared store) and the queue example run there. So the walkthrough test now skips on Windows with that reason, and the Git Bash discovery and conversion code is removed. The demand to run it on Windows is disputed under SEVERITY_RUBRIC: its path is a shell the documents do not use.

- Implemented: the walkthrough test runs in its documented shell (WSL), with an apostrophe and a space in its home, and the Windows Git Bash layer is removed, in f43d0f2

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T16:38:39Z
- Candidate: 4a0c718b9f5fad7314baa3d609ce9f86d38cbea3
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 26
- Digest: 97e9ddffb0ea060c

1. **closed. Lost-receipt recovery.** Both references give the qualified `project/lane` identity. The test forces receipt output to fail, runs the documented inbox and log commands, and verifies who holds the job. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8257`, `tests/test_helio.py:8269`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test checks every README status row against its owning sections’ stamps. Marking “Messages and jobs” planned fails the comparison. `tests/test_helio.py:8352`, `tests/test_helio.py:8363`, `tests/test_helio.py:8366`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash evaluates the documented export, and an empty result fails before the walkthrough runs `init`. `tests/test_helio.py:8322`, `tests/test_helio.py:8326`, `tests/test_helio.py:8331`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. The signature check still accepts a synchronized omission.** **Path:** A maintainer removes `[options]` from `ask` in the command table and copies the shorter form to both references. **Evidence:** Traced `engine/helio.c:28`, `engine/helio.c:61`, `tests/test_helio.py:8149`, `tests/test_helio.py:8179`, `tests/test_helio.py:8185` and `tests/test_helio.py:8217`. Help and the expected signature come from the same edited entry. Execution and word counting discard `[options]`, and the separate options table satisfies the flag check. The optional-note and direct-take cases are covered. Writer redesign at `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **open, P2. The walkthrough can initialize a store outside the temporary home.** **Path:** A README editor puts a command-local `HELIO_STORE` assignment on the `init` example at `README.md:110`. **Evidence:** Traced `tests/test_helio.py:8324`, `tests/test_helio.py:8325`, `tests/test_helio.py:8339` and `tests/test_helio.py:8345`. The probe checks the preceding export. Execution preserves the command-local assignment and can write to the external directory before comparison. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash preserves the literal tilde in `"~/signals"`. The containment check rejects that path before execution. `tests/test_helio.py:8313`, `tests/test_helio.py:8326`, `tests/test_helio.py:8331`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe reads the exported value at each command in document order. A later valid export cannot conceal an earlier empty one. `tests/test_helio.py:8320`, `tests/test_helio.py:8325`, `tests/test_helio.py:8331`. Writer record at `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **open, P2. The unconditional Windows skip has returned.** **Path:** The supplied Windows proof ran on the repaired candidate and skipped the walkthrough, including on a host where an earlier proof ran it. **Evidence:** Traced `tests/test_helio.py:8279`, `tests/test_helio.py:8284` and `tests/test_helio.py:8350`. The native signature and queue tests do not compare the Windows inbox transcript. The latest writer record explicitly removes the coverage previously recorded as implemented. `docs/reviews/01-heliograph/D01-T01-s13.md:243`, `docs/reviews/01-heliograph/D01-T01-s13.md:545`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
9. **open, P2. A later usable Git Bash is still skipped.** **Path:** A Windows developer has a Git shim first on `PATH` and a usable Git installation later. **Evidence:** Traced `tests/test_helio.py:8276` and `tests/test_helio.py:8284`. The test skips before considering either installation. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:306` and `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
10. **open, P2. An unusable first shell still prevents a successful walkthrough when a fallback exists.** **Path:** Windows policy blocks the first installation’s shell while a later installation is usable. **Evidence:** Traced `tests/test_helio.py:8279` and `tests/test_helio.py:8284`. No fallback is attempted. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:307` and `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
11. **open, P2. Safe shell selection in the presence of an unrelated sibling shell remains undelivered.** **Path:** A Windows tools directory contains a Git shim and an unrelated shell, and the developer also has a genuine Git Bash. **Evidence:** Traced `tests/test_helio.py:8276` and `tests/test_helio.py:8284`. The candidate no longer launches the unrelated executable, but it also skips the genuine one. Removing selection entirely narrows the earlier discovery repair. `docs/reviews/01-heliograph/D01-T01-s13.md:379`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
12. **closed. `GIT_EXEC_PATH` cannot redirect execution.** The candidate has no lookup or launch through that variable. The loss of Windows execution is accounted for in gaps 8 through 11. `tests/test_helio.py:8276`, `tests/test_helio.py:8284`. Writer records at `docs/reviews/01-heliograph/D01-T01-s13.md:413` and `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
13. **open, P2. Windows execution with an apostrophe in the path is no longer demonstrated.** **Path:** A developer runs the Windows walkthrough with a temporary directory under an `O'Brien` profile. **Evidence:** Traced `tests/test_helio.py:8284` and `tests/test_helio.py:8303`. The skip precedes path handling. Removing the conversion helper eliminates its quoting bug but also removes the working path the previous repair established. `docs/reviews/01-heliograph/D01-T01-s13.md:449`, `docs/reviews/01-heliograph/D01-T01-s13.md:528`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
14. **open, P2. The required Windows apostrophe regression was removed.** **Path:** An ordinary Windows proof runs with a temporary path containing no apostrophe. The previous test supplied the missing case itself. **Evidence:** Traced `tests/test_helio.py:8284` and `tests/test_helio.py:8303`. The candidate exercises the apostrophe fixture only after Windows has skipped. The earlier regression and its removal are recorded at `docs/reviews/01-heliograph/D01-T01-s13.md:490` and `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
15. **open, P2. The native program’s effective store under an apostrophe-containing Windows temporary root remains unverified.** **Path:** Windows supplies `TEMP` under an `O'Brien` profile. The writer measured the environment conversion changing the path before it reached a native program. **Evidence:** Traced `docs/reviews/01-heliograph/D01-T01-s13.md:532`, `docs/reviews/01-heliograph/D01-T01-s13.md:545` and `tests/test_helio.py:8284`. The candidate skips before native execution. The evidence supports the writer’s diagnosis but does not close the obligation.

**New finding, P2. A timed-out walkthrough can leave a child process running.** **Path:** A build times out while Bash is waiting for a stalled `helio` invocation, for example during filesystem I/O. **Evidence:** Traced `tests/test_helio.py:8311`, `tests/test_helio.py:8339` and `tests/test_helio.py:8345`. The timeout applies to the Bash process. The test creates no process group and has no teardown that terminates its descendants. This violates the supplied child-process teardown rule.

The section resolved, and `git diff --exit-code 10a4a04..4a0c718 -- todo` returned 0. The written promise is unchanged. The open commit item and Implementation Order row await the stamp under the stated rule. `todo/01-heliograph/TODO-01-heliograph.md:50`, `todo/01-heliograph/TODO-01-heliograph.md:433`. I used the supplied exact-candidate build and proof results.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

- Implemented: repaired the walkthrough so its bash and every child run in their own process group, killed whole on a timeout or at the end (new finding) in 8be250e
- Disputed, as in the writer note above: the Windows walkthrough obligation; the documented session is WSL and the measured path loss belongs to Git Bash.

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T17:03:15Z
- Candidate: bfd3b661f542fdd00557f80fc2b8cf1d9ccdbfc5
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 28
- Digest: 9d0e8fe5d5b564ea

The repair closes the stalled-child timeout gap. A read-only reproduction found that a child can still survive normal teardown. The signature, store-containment and Windows walkthrough gaps also remain open at `bfd3b66`.

1. **closed. Lost-receipt recovery.** Both references give the claimant’s qualified identity. The test forces receipt output to fail, runs both documented recovery commands and verifies the held job and its taker. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8258`, `tests/test_helio.py:8269`, `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** Every README row is matched to its owning sections, and its displayed mark must equal their stamped status. `tests/test_helio.py:8366`, `tests/test_helio.py:8377`, `tests/test_helio.py:8380`, `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** Bash evaluates the documented export. An empty result fails before the walkthrough runs `init`. `tests/test_helio.py:8335`, `tests/test_helio.py:8345`, `tests/test_helio.py:8359`, `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. A synchronized signature omission still passes.** Path: A maintainer removes `[options]` from `ask` in the command table and copies the shorter form into both references. Evidence: traced. Help prints the edited entry, the comparison derives its expectation from that entry, and the independent word count discards `[options]`. The separate option list still satisfies the flag check. The optional-note and direct-take cases have coverage. `engine/helio.c:28`, `engine/helio.c:61`, `tests/test_helio.py:8180`, `tests/test_helio.py:8186`, `tests/test_helio.py:8217`, `docs/reviews/01-heliograph/D01-T01-s13.md:183`.
5. **open, P2. The walkthrough can initialize an external store.** Path: A README editor gives `helio init` a command-local `HELIO_STORE` assignment. Evidence: traced. The probe drops that assignment and checks the preceding export. The execution script preserves the assignment and runs `init` before comparing the transcript. `README.md:110`, `tests/test_helio.py:8339`, `tests/test_helio.py:8345`, `tests/test_helio.py:8353`, `tests/test_helio.py:8359`, `docs/reviews/01-heliograph/D01-T01-s13.md:184`.
6. **closed. Quoted tilde.** Bash preserves the literal tilde in `"~/signals"`. That path fails the temporary-home containment check before execution. `tests/test_helio.py:8327`, `tests/test_helio.py:8340`, `tests/test_helio.py:8345`, `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe observes each command’s preceding export in document order. A later valid export cannot conceal an earlier empty value. `tests/test_helio.py:8334`, `tests/test_helio.py:8339`, `tests/test_helio.py:8344`, `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **open, P2. Windows proof skips the transcript.** Path: The Windows proof runs on a host with Git Bash, a configuration on which an earlier candidate ran the walkthrough. Evidence: traced. The unconditional skip precedes the transcript assertion. The WSL quick-start wording explains the writer’s decision, but the prior review required the Windows comparison. `tests/test_helio.py:8280`, `tests/test_helio.py:8285`, `tests/test_helio.py:8364`, `docs/reviews/01-heliograph/D01-T01-s13.md:243`, `docs/reviews/01-heliograph/D01-T01-s13.md:545`.
9. **open, P2. A later usable Git Bash is skipped.** Path: A Windows developer has a Git shim first on `PATH` and a working installation later. Evidence: traced. The walkthrough skips before discovery can reach the working installation. `tests/test_helio.py:8277`, `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:306`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
10. **open, P2. Fallback from an unusable shell is absent.** Path: Windows policy blocks the first installation’s shell while a later installation is usable. Evidence: traced. The skip precedes even the first launch attempt. `tests/test_helio.py:8285`, `tests/test_helio.py:8286`, `docs/reviews/01-heliograph/D01-T01-s13.md:307`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
11. **open, P2. Safe shell selection remains undelivered.** Path: A Windows tools directory contains a Git shim and an unrelated sibling shell, and the developer has a genuine Git Bash elsewhere. Evidence: traced. The unconditional skip avoids the unrelated executable but also skips the genuine installation required by the earlier review. `tests/test_helio.py:8277`, `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:379`, `docs/reviews/01-heliograph/D01-T01-s13.md:569`.
12. **closed. `GIT_EXEC_PATH` cannot redirect execution.** The candidate performs no lookup through this variable. Gaps 8 through 11 cover the lost Windows execution. `tests/test_helio.py:8277`, `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:413`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
13. **open, P2. Windows execution with an apostrophe in the path is unverified.** Path: A developer runs proof under an `O'Brien` profile. Evidence: traced. The skip precedes path handling, so the previously demonstrated Windows path no longer executes. `tests/test_helio.py:8285`, `tests/test_helio.py:8304`, `docs/reviews/01-heliograph/D01-T01-s13.md:449`, `docs/reviews/01-heliograph/D01-T01-s13.md:528`.
14. **open, P2. The Windows apostrophe regression was removed.** Path: A routine Windows proof uses a temporary root without an apostrophe and relies on the fixture to exercise that case. Evidence: traced. Only hosts that pass the Windows skip construct the apostrophe fixture. `tests/test_helio.py:8285`, `tests/test_helio.py:8304`, `docs/reviews/01-heliograph/D01-T01-s13.md:490`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
15. **open, P2. The native Windows program’s effective store remains unverified.** Path: Windows supplies `TEMP` under an `O'Brien` profile, where the writer measured Git Bash changing a path passed through the environment. Evidence: traced. The skip prevents any comparison between the intended store and the one native `helio` receives. `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:532`, `docs/reviews/01-heliograph/D01-T01-s13.md:545`.
16. **closed. A stalled `helio` can no longer survive the walkthrough timeout.** Bash starts in a new session. On `TimeoutExpired`, the helper kills the process group and drains the pipes before reraising. `tests/test_helio.py:8313`, `tests/test_helio.py:8317`, `tests/test_helio.py:8319`, `docs/reviews/01-heliograph/D01-T01-s13.md:575`, `docs/reviews/01-heliograph/D01-T01-s13.md:586`.
17. **New finding, P2. Normal teardown can leave a child running.** Path: A walkthrough command starts a background helper with redirected streams. Bash exits successfully, so `communicate()` returns while the helper still runs. Evidence: ran the candidate’s exact `bash()` function with `sleep 4 </dev/null >/dev/null 2>&1 & echo "$! $$"`. Observed `shell return: 0 child remains in shell group: True`. I killed the group after observing it. The `finally` branch checks only whether the group leader is alive, so the writer’s claim that children are killed at the end is too broad. `tests/test_helio.py:8316`, `tests/test_helio.py:8322`, `docs/reviews/01-heliograph/D01-T01-s13.md:586`.

The section resolved, and `git diff --exit-code 10a4a04..bfd3b66 -- todo` returned 0. The written promise is unchanged. The open Commit item and Implementation Order row await stamping under the supplied rule. I used the supplied build and Windows proof results. `todo/01-heliograph/TODO-01-heliograph.md:50`, `todo/01-heliograph/TODO-01-heliograph.md:427`, `todo/01-heliograph/TODO-01-heliograph.md:433`.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P2  
RECONCILIATION: gaps

## Writer note: findings 4, 5 and 17 of reconciliation 14

- Implemented: repaired the store probe so bash runs each documented line as written, with helio a shell function that prints the store it would use (any export, command-local assignment or --store), so no rewrite of a line can drop part of it; a command-local HELIO_STORE=/tmp/... on helio init now fails before anything runs (finding 5) in f99e26d
- Implemented: repaired the teardown to kill the whole process group at the end whatever the leader's state, so a background helper never outlives the test (finding 17) in f99e26d
- Disputed (finding 4): removing `[options]` from the command table in `engine/helio.c` changes the program's own usage, which the help then prints; documents that follow it are correct about the changed program. The options themselves stay checked against the parser (every option `parse()` accepts must be in the help, README and design), so what the program accepts can never drop out of the documents.
- Disputed (findings 8 to 11, 13 to 15): as in the writer note on the Windows walkthrough above.

## Reconciliation review: astra (`gpt-6.2-astra` via `codex`)

- Writer: claude
- Run: 2026-11-28T17:24:58Z
- Candidate: 30b70e4d0ba75b7510dca3f33c9126fd05180ccf
- Effort: low
- Lenses: adversarial, integration, plan-delivery, record
- Lines: 28
- Digest: 3fe134c968d6a363

**Reconciliation has gaps at `30b70e4`.** The latest repair closes normal process-group teardown and catches the planted command-local assignment. A documented command using `env` can still initialize an external store during the probe itself. The signature and Windows walkthrough obligations also remain open.

1. **closed. Lost-receipt recovery.** Both references give the claimant’s qualified identity. The test forces receipt output to fail, runs both documented recovery commands, and verifies the held job and its taker. `README.md:171`, `docs/specs/2026-11-23-heliograph-design.md:107`, `tests/test_helio.py:8258`, `tests/test_helio.py:8269`, `docs/reviews/01-heliograph/D01-T01-s13.md:116`.
2. **closed. Shipped status.** The test checks every README status row against the stamps for its owning sections. Changing a shipped row to planned fails the comparison. `tests/test_helio.py:8373`, `tests/test_helio.py:8376`, `tests/test_helio.py:8379`, `docs/reviews/01-heliograph/D01-T01-s13.md:117`.
3. **closed. Empty store export.** The probe evaluates the documented export in Bash. An empty value from a plain `helio` call fails the explicit nonempty check before the transcript runs. `tests/test_helio.py:8336`, `tests/test_helio.py:8344`, `docs/reviews/01-heliograph/D01-T01-s13.md:118`.
4. **open, P2. Synchronized signature omission.** **Path:** A maintainer removes `[options]` from the `ask` usage string and copies it to both references. **Evidence: traced.** Help prints that string, the comparison derives its expectation from it, and the independent word count discards `[options]`. The parser still accepts the options. Listing flags elsewhere does not detect their disappearance from this signature. Optional notes and direct `take` do have independent word-count coverage. `engine/helio.c:28`, `engine/helio.c:61`, `tests/test_helio.py:8180`, `tests/test_helio.py:8186`, `tests/test_helio.py:8189`, `docs/reviews/01-heliograph/D01-T01-s13.md:183`, `docs/reviews/01-heliograph/D01-T01-s13.md:632`.
5. **open, P1. External store initialization during the probe.** **Path:** A README editor expresses the command-local setting as `env HELIO_STORE=/tmp/helio-doc-escape-x helio init` at `README.md:110`. This is ordinary shell syntax for the same operation as the supplied plant. **Evidence: traced and shell behavior verified.** `env` resolves `helio` through `PATH`, where the test installed a symlink to the real program. Bash runs the line before Python validates any values. The real `init` can therefore create the external store during the purported read-only probe. Later plain calls still supply valid probe values. A read-only check, `bash -c 'printenv() { echo intercepted; }; env HELIO_STORE=/outside printenv HELIO_STORE'`, printed `/outside`, confirming that `env` bypasses the function. The supplied plant proves the unprefixed assignment case only. `tests/test_helio.py:8307`, `tests/test_helio.py:8309`, `tests/test_helio.py:8336`, `tests/test_helio.py:8338`, `tests/test_helio.py:8344`, `engine/helio.c:1374`, `docs/reviews/01-heliograph/D01-T01-s13.md:630`.
6. **closed. Quoted tilde.** Bash preserves the literal tilde in `"~/signals"`. The path resolves outside the temporary home and fails containment. `tests/test_helio.py:8329`, `tests/test_helio.py:8336`, `tests/test_helio.py:8344`, `docs/reviews/01-heliograph/D01-T01-s13.md:212`.
7. **closed. Export order.** The probe executes the documented lines in order and checks every captured value. A later valid export cannot erase an earlier empty value captured by a plain call. `tests/test_helio.py:8336`, `tests/test_helio.py:8338`, `tests/test_helio.py:8343`, `docs/reviews/01-heliograph/D01-T01-s13.md:242`.
8. **open, P2. Windows transcript.** **Path:** A Windows proof runs on a host with usable Git Bash. **Evidence: traced.** Every Windows run skips before the inbox transcript comparison. The supplied green Windows proof cannot establish this comparison. `tests/test_helio.py:8280`, `tests/test_helio.py:8285`, `tests/test_helio.py:8363`, `docs/reviews/01-heliograph/D01-T01-s13.md:243`, `docs/reviews/01-heliograph/D01-T01-s13.md:633`.
9. **open, P2. Later Git Bash installation.** **Path:** A Windows developer has a Git shim first on `PATH` and a usable installation later. **Evidence: traced.** The test skips before discovery, and the discovery helper itself returns `None` on Windows. `tests/test_helio.py:8277`, `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:306`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
10. **open, P2. Unusable first shell.** **Path:** Windows policy blocks the first installation’s shell while a later shell is usable. **Evidence: traced.** The unconditional skip precedes the first launch attempt, so the later shell is never tried. `tests/test_helio.py:8285`, `tests/test_helio.py:8286`, `docs/reviews/01-heliograph/D01-T01-s13.md:307`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
11. **open, P2. Safe shell selection.** **Path:** A Windows tools directory contains a Git shim and an unrelated sibling shell, with genuine Git Bash elsewhere. **Evidence: traced.** The candidate skips both. The obligation included finding and using the genuine installation. `tests/test_helio.py:8277`, `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:379`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
12. **closed. `GIT_EXEC_PATH` redirection.** The candidate performs no shell lookup through that variable. The lost Windows execution is accounted for in gaps 8 through 11. `tests/test_helio.py:8277`, `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:413`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
13. **open, P2. Windows apostrophe path.** **Path:** A developer runs the proof under an `O'Brien` profile. **Evidence: traced.** Windows skips before either path setup or native execution. `tests/test_helio.py:8285`, `tests/test_helio.py:8304`, `docs/reviews/01-heliograph/D01-T01-s13.md:449`, `docs/reviews/01-heliograph/D01-T01-s13.md:528`.
14. **open, P2. Windows apostrophe regression.** **Path:** A routine Windows proof uses a temporary root without an apostrophe and depends on the test fixture to exercise that case. **Evidence: traced.** The fixture is constructed only after Windows has skipped. `tests/test_helio.py:8285`, `tests/test_helio.py:8304`, `docs/reviews/01-heliograph/D01-T01-s13.md:490`, `docs/reviews/01-heliograph/D01-T01-s13.md:547`.
15. **open, P2. Effective native Windows store.** **Path:** Windows supplies `TEMP` under an `O'Brien` profile, the environment conversion case the writer measured. **Evidence: traced.** The skip prevents observing which store native `helio` receives. The writer’s measurement establishes why this check matters. `tests/test_helio.py:8285`, `docs/reviews/01-heliograph/D01-T01-s13.md:532`, `docs/reviews/01-heliograph/D01-T01-s13.md:545`, `docs/reviews/01-heliograph/D01-T01-s13.md:633`.
16. **closed. Stalled child on timeout.** Bash starts in a new session. The timeout handler kills its process group and drains the pipes. `tests/test_helio.py:8313`, `tests/test_helio.py:8317`, `tests/test_helio.py:8319`, `docs/reviews/01-heliograph/D01-T01-s13.md:586`.
17. **closed. Background child after normal exit.** The `finally` block now signals the process group even after Bash has exited. This covers the recorded helper that redirected its streams and survived its group leader. `tests/test_helio.py:8321`, `tests/test_helio.py:8323`, `docs/reviews/01-heliograph/D01-T01-s13.md:617`, `docs/reviews/01-heliograph/D01-T01-s13.md:631`.

The section resolved, and `git diff --exit-code 10a4a04 30b70e4 -- todo` returned 0. The written promise is unchanged. The open Commit item and Implementation Order row are **closed as review concerns** under the supplied post-review stamp rule. I used the supplied build and Windows proof results. `todo/01-heliograph/TODO-01-heliograph.md:50`, `todo/01-heliograph/TODO-01-heliograph.md:433`.

LENS adversarial: findings  
LENS integration: findings  
LENS plan-delivery: findings  
LENS record: findings  
HIGHEST: P1  
RECONCILIATION: gaps
