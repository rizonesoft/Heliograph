## Plan self-check:

1. Yes: without the `wiring:` line `--check` says `old` and `test_upgrade_makes_old_current` fails; the byte comparison fails for a rewritten file, and the counts are compared with `difflib`, not with the program itself alone.
2. Yes: the table in the section names the exit code, what is written and what is left for each case, failures of the disk and held files among them.
3. None known. The one side effect, a stamp in a folder with edited points, is what the design asks for: they stay and are listed.
4. Read today: `engine/wiring.c` (`TEMPLATES`, `build_conf_upgrade_preview`, `classify_conf`, `wiring_replace_ex`, `wiring_setup_add`), `engine/helio.c` (the options and `setup_add_command`), `design/SPEC.md` "Implementations page" and `todo/02-console/TODO-03-console-implementations.md` §9, which read `upgrade` and `diff` of `--check` and run `--upgrade`.
5. Checked at `2b21532`: the paths, the functions and the racer's `--setup-cli` with `--pause`, `--stop-after` and its flush failure exist. The old text spoke of old hooks and rules, which no template can yield; that is corrected.
6. Both hosts read a `wiring:` line since the programs of phase 4, which are installed; `README.md` says that older programs refuse the key. An old folder keeps working unchanged until someone runs the command.
7. A file that does not parse, conflicting wiring lines, CRLF, no final line end, an old line in the middle, a linked file and a file above the size limit each have a stated answer.
8. One file, one atomic replace guarded by the hash of the bytes read, driven through a pause just before publication.
9. The same code on both hosts; links are symbolic links on Linux and junctions on Windows, and line ends are those of the file.
10. Yes, in the threat model, with the containment of §10 and unchanged inventories outside the folder.
11. Yes, each item has one action, a path, a falsifiable `Done when:` and a cheaper substitute.
12. Yes: refused, held, failed, unflushed and retried are items of their own.
13. Yes, all four parts are stated.

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-6
- Run: 2026-12-24T01:52:04Z
- Candidate: b1fd573f77f7fc1b5b5fb00e50fa610fb54e7889
- Effort: medium
- Lenses: plan
- Lines: 24
- Digest: 984f1679d2177f40

1. **P1.** The concurrent-edit guarantee exceeds what §10 provides. Section lines 397, 406 and 409. Path: An editor saves `helio.conf` after final verification, particularly while Windows retries a sharing violation. Evidence: traced `engine/wiring.c:4069-4083`, `src/plat_linux.c:773-785` and `src/plat_windows.c:1142-1152`. Verification precedes replacement, and Windows retries without revalidation. The proposed racer pauses before verification. Require protection against changes through publication and a regression exercising that interval on both hosts. The threat model cannot claim that concurrent edits are never overwritten with the existing mechanism.

2. **P1.** The reversal instructions can discard unrelated edits. Section line 397. Path: An operator upgrades a tracked configuration containing uncommitted changes, then follows the prescribed `git checkout -- helio.conf`. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:397,405` and `tests/test_helio.py:19429-19448`. Checkout discards existing working-tree edits, while removing the stamp does not restore explicit or repeated version-one lines. Specify and test a reversal that preserves pre-existing edits and restores the original wiring representation.

3. **P2.** Repeated identical wiring lines lack an upgrade regression. Section lines 405-406 and 412. Path: An existing configuration contains two accepted `wiring: 1` lines. Evidence: traced `engine/place.c:227-228` and `tests/test_helio.py:19429-19448`. The existing preview expects both replacements, but the proposed upgrade fixtures require only a single explicit stamp. Require whole-file comparison, both replacement counts, successful reclassification and an idempotent retry for the repeated-stamp fixture.

4. **P2.** The completion criterion contradicts partially wired folders. Section lines 392, 402 and 406. Path: A folder has an unstamped configuration and no Claude hooks or `AGENTS.md` rule. Evidence: traced `engine/helio.c:3141-3149` and `design/SPEC.md:88`. After stamping, its status must be `partial`. Correct the criterion and test missing points remaining absent, with `partial` and `edited` outcomes verified separately.

5. **P2.** The proposed failure test names insufficient injection machinery. Section lines 390 and 410. Path: A temporary write fails because the disk is full, or a flush fails after publication. Evidence: traced `tests/racer.c:609-616,1402-1427`, `engine/wiring.c:5245-5252` and `src/plat_linux.c:761,790`. The setup switch is `--fail-flush-write`, and its activation currently lives in the add implementation. Require explicit pre-publication failure injection and post-publication flush injection through the upgrade command, with distinct disk contents, JSON, exit codes and retries verified on supported hosts.

6. **P2.** The reference report can silently truncate results. Section lines 392, 403 and 411. Path: A repository contains more than four reference files or a reference path exceeding 63 bytes. Evidence: traced `engine/wiring.h:6,45-48,103-115` and `engine/wiring.c:4302-4306`. The existing add result has four `left` slots and fixed-length filenames. Require an upgrade representation that retains every bounded reference and full path, with tests exceeding both existing limits and checking incomplete-scan reasons in text and JSON.

7. **P2.** The preview can advertise an upgrade that cannot be published. Section lines 401, 405-406 and 412. Path: A valid unversioned configuration is close enough to 65,536 bytes that appending the stamp exceeds the limit. Evidence: traced `engine/wiring.c:1441-1451,1488-1498,3938-3939,4111-4115`. The preview constructs the change while the writer rejects its size. Define consistent preview and upgrade refusal behaviour, test the exact boundary and overflow, and verify unchanged contents on refusal.

8. **P2.** The read-back requirement has no negative proof. Section lines 406 and 416. Path: A configuration transformation changes identity, produces conflicting stamps or generates invalid configuration bytes. Evidence: traced `engine/place.c:199-231` and `engine/wiring.c:1460-1479`. The proposed successful fixture and missing-stamp mutation both pass an implementation that omits pre-publication validation but normally generates correct text. Require a test that supplies an invalid or identity-changing proposal and proves refusal before publication, including rejection of `wiring_conflict`.

9. **P2.** The documentation checkpoint needs changes to its existing command harness. Section line 413. Path: The documented `helio setup --upgrade <folder>` signature enters `DocsMatchProgram`. Evidence: traced `tests/test_helio.py:14004-14007,14043-14053` and `engine/helio.c:43`. The harness prepares an empty setup folder and its positional counter strips `--check` but does not recognise `--upgrade`. Require an old wired scratch fixture for the upgrade signature and recognition of the new flag without widening the dispatcher's argument count.

10. **P2.** Successful terminal output and incomplete scans lack explicit proof. Section lines 380-392, 403 and 411-412. Path: An operator runs the command without `--json`, including against a current folder or a repository whose reference scan reaches its bound. Evidence: traced `engine/helio.c:3241-3242,3336-3358` and `tests/test_helio.py:19634-19638`. The proposed checks do not require successful text output, the exact no-op message, or propagation of scan completeness through upgrade. Require assertions for these states in both output modes, including escaped or cleaned reference names.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention

## Writer note: how the plan gaps were settled

1. On Windows the target is looked at again before every try of the move, with a test that saves an edit during the tries. The claim that no edit is ever overwritten is taken back: the moment between the last look and the rename is named, on both hosts, since neither offers a replace on condition of the content. Decided as every program that saves by rename does; reversal cost: a swap of names with a second look, on Linux alone.
2. The reversal follows the diff that the command prints, and never a checkout of a file with uncommitted edits.
3. Two equal `wiring: 1` lines are a fixture: both replaced, counted 2 and 2, and a second run that writes nothing.
4. The state after the upgrade is `current`, `partial` or `edited`, with a test of a folder that has `helio.conf` alone.
5. The racer's `--fail-sync-cli` and `--fail-write-flush-cli` make the two failures on both hosts through the upgrade command.
6. References are written from the report of the scan, whole, with a test above both old limits.
7. A file without room for the line is `edited` in both commands, with a test at the limit and one byte above.
8. A hook hands other bytes to the upgrade, and each is refused before publication.
9. `DocsMatchProgram` runs the signature in an old folder and knows the flag.
10. A test of the text output and of a scan that was cut short, in both forms.

- Planned: gap 1 a look before every try of the move, and the rest stated in 8cf97ca
- Planned: gap 2 reversal by the printed diff in 8cf97ca
- Planned: gap 3 two equal wiring lines as a fixture in 8cf97ca
- Planned: gap 4 partial and edited folders after the upgrade in 8cf97ca
- Planned: gap 5 the write and flush failures through the racer in 8cf97ca
- Planned: gap 6 every reference with its whole path in 8cf97ca
- Planned: gap 7 the size limit in both commands in 8cf97ca
- Planned: gap 8 other bytes refused before publication in 8cf97ca
- Planned: gap 9 the documentation harness in 8cf97ca
- Planned: gap 10 text output and a scan cut short in 8cf97ca
