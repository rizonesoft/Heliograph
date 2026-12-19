## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-5
- Run: 2026-12-19T23:07:44Z
- Candidate: f5772836013663a1e50eb9f28d23142df56900fe
- Effort: medium
- Lenses: plan
- Lines: 20
- Digest: d735dbf78e44092b

1. **P1.** Repeated short waits can permanently miss pending work. Lines 658, 664, 683 and 686 require deterministic cache retention and eventual delivery, but provide no way to advance through an uncached remainder that takes longer than the deadline. Path: A Windows session repeatedly waits on a large UNC store exceeding the cache limit, or with an unwritable cache. Each call starts the same scan and discards its partial answer. Evidence: traced `engine/helio.c:1587-1596,1698-1719` and `engine/store.h:7`. Specify a progress mechanism that preserves ordering and correctness, and test an uncached remainder that independently exceeds the deadline, including failed saves.

2. **P1.** Matching time and length cannot establish that a replacement is unchanged. Lines 652-654, 669 and 677 assume every replacement receives a different timestamp. Path: A store is restored or synchronized over a UNC share with preserved timestamps and equal-length replacement records. The cached bytes can then report an obsolete job state or conceal damage. Evidence: traced `engine/store.c:212-219,451-459,575-604`. Require a reliable replacement discriminator or authoritative reread where identity cannot be established. Test an atomic replacement preserving both metadata values. The threat model excludes only an in-place edit, so this replacement remains in scope.

3. **P1.** Cached reads can conceal a held store file. Lines 654-656, 669 and 682 cover contention on the cache but omit contention on unchanged source records. Path: Windows antivirus or another process holds a previously cached message or job step without read sharing while the directory remains enumerable. A cache hit can report success where the authoritative reader reports a hold. Evidence: traced `docs/specs/2026-11-23-heliograph-design.md:35` and `engine/store.c:219,459,581-585`. Extend the threat model and specify how source holds retain the governing refusal semantics. Test warm-cache source holds against `off`, including hook and wait responses.

4. **P2.** Delivery-record processing can exceed the promised wait limit. Lines 664 and 686 check the deadline only after all delivery records. Path: A long-running Windows session accumulates many `given/` receipts on the share. Reading them serially can consume the entire deadline repeatedly before message scanning begins. Evidence: traced `engine/given.c:153-171` and `engine/helio.c:1713-1717`. Add deadline handling during receipt enumeration and reading, preserve incomplete delivery-state semantics, and test enough individually delayed receipts to exceed five seconds collectively.

5. **P2.** The first-read and warm-read assertions contradict mandatory job liveness checks. Lines 673, 677 and 680 require the first inbox to open each post once and the second to reopen only listed open jobs. Path: An inbox contains addressed taken or completed jobs that must be examined before being omitted. Evidence: traced `engine/helio.c:1389-1396,1422-1428` and `engine/store.c:469-475,581-585,607`. `store_job` performs a separate live post read before eligibility is known. Distinguish cache population reads from mandatory liveness probes in the instrumentation and assert both counts across all job states.

6. **P2.** The bypass test cannot detect cache writes. Line 680 relies on `racer --log-reads` to establish that excluded commands neither read nor write the cache. Path: A command bypasses loading but creates or replaces a cache during store close. Its read trace remains clean. Evidence: traced `src/plat_linux.c:95-110,113-132,228,664` and `src/plat_windows.c:185-188,228-237,1349`. Add observable write and replacement evidence, including an initially absent cache, and exercise every excluded command family.

7. **P2.** The prescribed build order requires integration before it exists. Lines 677-679 require the cache implementation to pass a real second-inbox test before cache selection, store integration and command routing are built. Path: A builder follows the checklist sequentially and reaches the first acceptance test with the existing uncached command. Evidence: traced `engine/helio.c:3564` and `engine/store.c:105-110,212-219`. Move the end-to-end assertion after integration or give the first step an independently executable cache round-trip test. Explicitly include the separate summary and wait entry points in the routing work.

8. **P3.** The help documentation can be omitted while its acceptance test passes. Line 688 requires the program's help to describe the cache, but `DocsMatchProgram.test_cache_contract` checks only the README and design. Add assertions against actual `helio help` output for the setting, defaults, stored contents and removal instructions.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention
