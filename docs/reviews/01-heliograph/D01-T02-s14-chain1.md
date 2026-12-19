# Review findings: D01 T02 §14 (Unbounded zero-padded wiring token)

## Plan self-check:

1. Every `Done when:` and `**Test checkpoint:**` is falsifiable on real `racer --place-wiring` and `helio inbox` runs: 32-digit zero-padded `2` reads back as `wiring=2` and succeeds in `helio inbox`, while 32-digit zero-padded `3` and 32 zeros refuse with exit 2 and `helio.conf line 3: wiring must be a whole number from 1 to 2` in both text and JSON.
2. Exact refusal diagnostics and exit codes are preserved: `place_parse_conf` returns `S_DAMAGED` with the existing line-numbered `wiring must be a whole number from 1 to 2` message for empty, zero, out-of-range, overflow, trailing-token, or non-digit tokens of any length.
3. No internal contradictions or unowned side effects: `place_parse_conf` in `engine/place.c` is the sole `wiring:` parser used by both `place_open` and `wiring_classify`, so fixing it at the owning layer removes the 31-byte token cap for all callers without touching any fixed-width buffer.
4. Paths and symbols verified against the repository: `engine/place.c` (`place_parse_conf`, `parse_u64`, `parse_wiring`, `line_end`) and `tests/test_helio.py` (`Places.test_wiring_line_is_read`).
5. Backward compatibility and edge cases: leading spaces, trailing spaces, CRLF, tabs/non-digits, trailing extra words, 32-digit zero-padded `2`, 32-digit zero-padded `3`, 32 zeros, and `UINT64_MAX+1` overflow are all handled identically without arbitrary token length limits.
6. No system calls, no floating point, and no dynamic allocation are added to `engine/place.c`.

## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: agy
- Writer model: gemini-4-neon-medium
- Run: 2026-12-19T03:54:22Z
- Candidate: aedeaa2ad732bfe2b96580d41db4fa187b36872d
- Effort: medium
- Lenses: plan
- Lines: 8
- Digest: 5068fc651d70d170

1. **P2.** The checkpoint cannot prove the token limit is gone. §14 lines 415-422 test only 32-digit tokens. A 64-byte buffer passes every proposed check despite being explicitly rejected as a cheaper substitute. Add a valid zero-padded token filling a 65,536-byte configuration, plus long malformed and overflowing tokens, and verify the exact read-back and refusals. Path: A user-edited or externally supplied `helio.conf` contains a digit run longer than the replacement buffer. Evidence: traced `engine/place.c:5-13,162,207-219` and `tests/test_helio.py:1633-1671`.
2. **P2.** The threat model specifies the wrong refusal for setup. §14 lines 406, 411 and 419 omit the classifier's distinct error contract. Require `setup --check` to classify padded `1` as old with the correct upgrade preview, padded `2` as current, and invalid or conflicting stamps as edited with exit 0. Preserve exit 2 for ordinary commands. Path: An operator checks a folder containing a hand-edited wiring stamp. Evidence: traced `engine/wiring.c:1457-1488`, `engine/helio.c:349,3396` and `tests/test_helio.py:16573-16592`.
3. **P3.** The allocation boundary is ambiguous. §14 lines 411 and 418 promise in-place parsing with no heap growth, but `place_parse_conf` already copies the complete file and allocates diagnostic text at `engine/place.c:187-188,212-215`. Specify that the wiring token itself requires no additional allocation or fixed-width copy, and require inspection of that property. The proposed functional checkpoint cannot distinguish an allocated token copy from a direct slice.

LENS plan: findings
HIGHEST: P2
PLAN: gaps
OVERALL: needs-attention
