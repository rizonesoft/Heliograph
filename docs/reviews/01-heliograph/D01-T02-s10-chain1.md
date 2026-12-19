# Review findings: D01 T02 §10 (Contained, conflict-safe wiring writes)

## Plan self-check:

1. Every `Done when:` and `**Test checkpoint:**` is falsifiable on real WSL and Windows `racer` runs (`SetupWrites.test_link_out_of_the_folder_is_refused` and `SetupWrites.test_concurrent_edit_is_kept`): `.claude` as symlink/junction to an outside directory, leaf symlink/junction, broken symlink, `..` traversal, sibling-prefix directory, concurrent edit during `before-replace` pause, concurrent create against `expected_hash == NULL`, concurrent delete against an expected hash, and Windows exclusive file hold (`P_HELD`).
2. Exact refusal messages and return codes are defined: out-of-folder/link paths return `S_REFUSED` (`<file> is outside the folder; nothing was written to it`), concurrent content/existence mismatch returns `S_REFUSED` (`<file> changed while setup was running; nothing was written to it`), and operational failures (holds, unreadable, non-regular, OOM) return `S_DAMAGED` with zero writes outside the folder and zero leftover temp files.
3. Containment is enforced at BOTH layers: `p_contained(folder, path)` in `src/plat_linux.c` (`realpath` + `lstat`) and `src/plat_windows.c` (`GetFinalPathNameByHandleW` + `FILE_ATTRIBUTE_REPARSE_POINT`) AND held `p_dir_open_root` / `p_dir_open_child` / `p_dir_entry_kind` / `p_dir_read` / `p_dir_write` inside `wiring_replace` so even a TOCTOU swap between `p_contained` and the write is blocked.
4. No system calls or floating point are added to `engine/wiring.c`; SHA-256 reuses existing `add_sha256_hex` in `engine/base.c`.
5. Non-existent intermediate folders (e.g. `.claude` when creating `.claude/settings.json` with `expected_hash == NULL`) are created only after containment is verified and only when `expected_hash == NULL` (never creating a missing parent when `expected_hash != NULL` expects an existing file).

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-19T05:56:06Z
- Candidate: a61082768b665b46a91ed74bf146350d61a6b2f7
- Effort: medium
- Lenses: plan
- Lines: 12
- Digest: b88ed44321803e89

1. **P1.** The final replacement can overwrite a concurrent edit. §10 lines 322, 327 and 330. Path: An editor saves or deletes `settings.json` while setup writes and flushes its temporary file, after the hash comparison. Evidence: traced `src/plat_linux.c:192-218,663-664` and `src/plat_windows.c:1350-1354`. The proposed check precedes an unconditional replacing write. Require conflict protection through publication on both platforms and a deterministic race test after the re-read, immediately before publication. The current pause only proves detection of an earlier edit.
2. **P1.** A held Linux directory can move outside the selected folder. §10 lines 322, 326-330. Path: Another process moves `.claude` outside the repository while setup holds its descriptor. Evidence: traced `src/plat_linux.c:627-639,663-664`. The descriptor continues addressing the moved directory. Extend the threat model and implementation to cover directory relocation during the write, and test relocation after acquisition with zero outside writes.
3. **P1.** Containment proof omits required refusal cases and can pass without detecting new outside files. §10 lines 322, 326 and 329. Path: A selected repository has a linked root, an intermediate link with a missing destination file, a non-regular target, or a Windows path on another drive or UNC share. Evidence: traced `TODO-02-console-feeds.md:322,326,329` and `docs/specs/2026-11-30-heliograph-console-design.md:57`. Require explicit refusal results from both entry points, including links resolving inside the folder under the proposed model, and compare complete outside directory inventories before and after. Existing-file byte equality misses unexpected creation.
4. **P1.** The plan leaves creation of a missing `.claude` directory unowned. §10 lines 327 and 330. Path: A user adds Claude wiring to a previously unwired repository. Evidence: traced `src/plat_linux.c:627-631`, `engine/plat.h:57` and `TODO-02-console-feeds.md:345-350`. Opening the parent requires it to exist, and §11 specifies creating JSON members without assigning directory creation. Require safe creation under the held root after preflight, reopening and validating the resulting directory, handling concurrent creation, and testing a folder initially lacking `.claude`.
5. **P1.** Operational failure and durability outcomes lack executable acceptance criteria. §10 lines 322, 330 and 333. Path: Disk exhaustion, an oversized configuration, a Windows sharing violation, or a flush failure during setup. Evidence: traced `engine/plat.h:7-9`, `src/plat_linux.c:215-224` and `engine/wiring.c:1438,1554,3136`. `P_UNFLUSHED` can occur after publication. Specify distinct pre-publication and post-publication outcomes, accurate damage reporting, cleanup and retry behaviour. Test each failure, including the exact `S_DAMAGED` result for holds separately from `S_REFUSED` conflicts, and verify persisted bytes.
6. **P2.** The checkpoint can pass a writer that never successfully writes. §10 lines 329-333. Path: Normal setup creates a missing file or replaces an unchanged existing file. Evidence: traced `TODO-02-console-feeds.md:329-333`. Both named tests exercise adverse cases. A writer that checks hashes correctly but fails every legitimate write can satisfy the mutation checkpoint. Require successful contained creation and replacement on both platforms, independent SHA-256 verification, exact byte read-back, and absence of temporary files. Include successful containment of a missing tail beneath a real parent.
7. **P2.** The conflict test does not prove exclusive creation at publication. §10 lines 327 and 330. Path: Another setup process creates the destination after the absence check. Evidence: traced `src/plat_linux.c:217-219` and `TODO-02-console-feeds.md:330`. Creation before `wiring_replace` cannot establish that `replace = false` survives through publication. Add a late-creation race requiring the competing bytes to survive, `P_EXISTS` to become the exact `S_REFUSED` conflict, and temporary-file cleanup.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention
