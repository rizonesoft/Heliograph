## Plan review: astra (`gpt-6.3-astra` via `codex`)

- Writer: claude
- Writer model: claude-opus-5-5
- Run: 2026-12-19T12:30:02Z
- Candidate: d825781c1da9640160141a9fa55f6c59f109ff25
- Effort: medium
- Lenses: plan
- Lines: 28
- Digest: 04f9c0449781808d

1. **P1.** The wake can acknowledge messages Claude never received. Path: A busy lane has more new work than the Claude hook can fit, or the hook times out while the wake prompt succeeds. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:521,536-537`, `engine/helio.c:607,1611-1624,1703-1704` and `.claude/settings.json:30`. The wait and hook have different delivery limits, and the settings hook tolerates failure. Require confirmation of actual delivery before acknowledging each receipt, a recovery path for omitted rows, and tests with an overflowing, absent and failed hook. Prompt acceptance alone cannot prove delivery.

2. **P1.** Hook acknowledgments can suppress a subsequently reopened job. Path: Another window takes and releases a job between the hook displaying it and the mod recording its ID. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:521,537`, `engine/helio.c:391-405,1526,1771-1778`. The hook emits an ID without its opening, and `given` resolves a bare ID against the current opening. Add an exact receipt source for hook delivery, with an engine change if necessary, and test the release between display and acknowledgment.

3. **P1.** Attachment provenance and hostile content lack sufficient acceptance tests. Path: Another agent supplies a subject resembling a delivery record, or another settings hook emits a valid Heliograph ID. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:526,537,540-541` and `engine/helio.c:381-405`. Restrict acknowledgment to authenticated Heliograph output and genuine row boundaries. Test forged rows, unrelated settings hooks, malformed IDs and receipts, control characters in every displayed field, and message text purporting to authorize an action. Verify that none produces an acknowledgment, command or approval.

4. **P1.** Session identity and stale asynchronous work are underspecified. Path: Two windows share a lane, or `/clear` occurs while a prompt, acknowledgment, pane read or action is pending. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:526,536-537,543` and `engine/helio.c:323-345,1428`. Define how every command obtains the same lane and session as the hook, including inherited session overrides. Invalidate old callbacks and retries on session replacement. Test simultaneous windows, delayed old results, reload continuity and independent receipt read-back.

5. **P1.** The action checkpoint can pass without performing any action. Path: A person presses Take, Answer, Done or Refuse, including when another window has already claimed the job. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:531,541,545` and `engine/store.c:1257-1265,1318`. The automated assertion checks argument exclusion only, and the real-window evidence omits Refuse and standalone Answer. Require command and stdin assertions, successful state and reply read-back, eligibility and disabled reasons, stale-selection handling, refusal display, and proof that a press acts on the intended ID.

6. **P1.** The two-command reply flow has no defined partial-success recovery. Path: An answer succeeds but Done or Refuse fails because another window changed the job, the store becomes unavailable, or the mod reloads before completion. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:541`, `engine/helio.c:29,3576` and `engine/store.c:1263-1265`. Specify a safe fixed answer subject, failure ordering, duplicate-press protection, retention of unsent text, and recovery that distinguishes a sent answer from an unfinished job transition. Test both failure orders and retry after reload against stored replies.

7. **P1.** The threat model omits common storage and process failures. Path: An acknowledgment encounters a full disk or Windows sharing violation, a wait returns damaged partial results, or a child process exits unexpectedly. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:526,536,542`, `engine/helio.c:1714-1733` and `docs/specs/2026-11-23-heliograph-design.md:35,61,122`. Extend the model and tests to cover these failures, distinguish timeout from damage and refusal, preserve unacknowledged work, and verify recovery without duplicate prompts or a tight retry loop.

8. **P2.** Continuous waiting and teardown are insufficiently proved. Path: An attended window remains idle beyond the default one-hour wait, reloads while waiting, or closes during retry. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:526,536,543,545` and `engine/helio.c:1681,1730-1733`. Require rearming after timeout, exactly one outstanding wait, cancellation of pending retries, and termination of the complete child tree. Test timeout followed by delivery, repeated reload, close during each pending operation, and preservation of the original start time across reload.

9. **P2.** Windows operation has no platform-specific proof. Path: An attended native Windows Claude window invokes the installed `helio.cmd` and subsequently closes or reloads. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:519,526,545,548,582` and `tools/win_install.py:172-185`. The tmux run cannot establish native Windows invocation, stdin forwarding or descendant cleanup. Require a Windows run against the installed launcher covering wake, acknowledgment, all actions, hostile text and process teardown. Verify the declared minimum Claude version or correct the supported version to match demonstrated capabilities.

10. **P2.** The pane omits required list, detail and recovery states. Path: A person opens an empty or slow inbox, receives held rows, reads a long message, or has the selected message disappear during refresh. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:539-542`, `engine/helio.c:1510-1517,1618-1624` and `docs/specs/2026-11-23-heliograph-design.md:59`. Specify loading, genuine empty, partial and held counts, access to held messages, detail navigation and return, long-body scrolling, selection preservation, stale-result rejection, and retry after failure. Test the status count and each permitted refresh trigger. The existing no-read assertions would pass a pane that never refreshes.

11. **P2.** Attendance, quiet mode and wake suppression have incomplete proof. Path: Claude runs headlessly, attendance is unavailable, the project unattended flag overrides attended status, or a person opens a folder without a lane. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:519,535,538-539,542`. Require separate tests for every attendance condition and their precedence, no background activity without a lane, and a functioning pane with waking disabled. Verify that closing the pane removes its status and prevents late reads or redraws, while normal attended waking remains independent.

12. **P2.** The final checkpoint does not enforce all acceptance obligations. Path: A plugin passes validation and its test kit while typechecking, installation, real-window behavior or the documented controls are broken. Evidence: traced `todo/01-heliograph/TODO-02-console-feeds.md:530-534,544-548` and `tests/test_helio.py:13043,13098`. Add explicit typechecking, marketplace installation and command discovery, documented prerequisites and recovery instructions, real-window evidence for every action, and an independently verifiable dependency check. `DocsMatchProgram` checks CLI documentation and cannot establish that the plugin instructions work.

LENS plan: findings
HIGHEST: P1
PLAN: gaps
OVERALL: needs-attention
