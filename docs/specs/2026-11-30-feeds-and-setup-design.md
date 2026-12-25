# Feeds and setup: design

Status: approved by the owner on 2026-11-30, for a Heliograph Console that he took out of this repository on 2026-12-25. The Conclave window on Windows shows Heliograph now; the commands here stay, and any program may read them.

## Why

A program that shows lanes, messages and wiring must not read the store itself, or it would count and route by rules of its own. The engine counts, the engine writes the wiring, and a reader only asks.

## Decisions

| Decision | Choice | Cost of reversing |
| --- | --- | --- |
| Wiring version | A `wiring: <n>` line in `helio.conf` | Rewrite the classifier |
| Owner of wiring | `helio setup` in the engine | Move templates to each reader |
| Owner of counts | The engine (`helio lanes`); a reader never counts | None |

## Engine additions

All in the engine, so an installer, a window and any agent read and wire the same way. Each is a command with `--json`, and none calls a system function outside `src/plat_*.c`.

- `helio version`: the program version (from `app.json`, set at build) and the wiring version it writes (`HELIO_WIRING`, 2 at first: wiring 1 is every folder wired before the line existed).
- `helio.conf` accepts `wiring: <n>`.
- Session records carry the host that wrote them; `helio lanes` gives each session's hosts. During a staggered upgrade, an un-upgraded pre-§3 writer ignores `host:` and emits a hostless successor on a same-key refresh (read without damage as an empty host set), and the next upgraded refresh restores only its own host; both hosts upgrade together at Phase 4 closeout so host history is preserved across refreshes.
- `helio lanes --json`, the operator's command like `summary`: every known lane, its sessions (agent, hosts, repository, live from the newest sign of life within the silent minutes, last sign of life) and its counts (unread, NOW unread, open, silent, overdue), counted with the engine's own reader rules (lane, project `all`, path owner, one session, repository scope).
- The operator's full log (`helio log --all --json` with no lane, from a neutral folder) gives each message its `seen_by` (lane and session marks), its `unread_targets` (each lane and session it is still unread for, by the same rules) and, for a job, its `steps` (what, who, session, time, commit, note), all without writing a seen mark. A log called with a lane keeps today's scoped behaviour.
- `helio feed --json --since <cursor>`: every change since a cursor (a post, a job step, a landed mark, a seen mark, a working or overlap record, a silent record), each with its full identity, oldest first, in the same object envelope as other replies, and a `next` cursor 2 minutes behind the newest change so a late file from the other host within 2 minutes is still seen (changes arriving outside the 2-minute overlap are recovered by full replay `helio feed --since 0` or the 60 s full `lanes`/`log --all` refresh); a reader upserts by identity. Once `feed/.seeded2` is seeded (created automatically by `init`, `hello`, `working`, and every store write, with `.target` or `.nt` per post), unchanged polls open zero old `.post` bodies and zero old `.target` markers when no session or gap can cross silence, within 300 ms on the live store; unindexed `.post` files (on a frozen pre-upgrade store or during a two-host mixed-writer upgrade) use a bounded `<= 4096`-byte header-only read (`p_read_head`) so targeted-message silence is never dropped.
- Wiring templates and a classifier: for each wiring point the engine knows the exact text of each wiring version. A point's version is the newest whose template it equals; it is current, old (`v<n>`), edited (a helio command that equals no template, detected statically across bare or path-qualified `helio`/`helio.exe`, standard command wrappers, POSIX shell `-c` scripts, command substitutions, and unquoted heredoc bodies, or conservatively marked `edited` when an unresolved dynamic shell construct such as variable expansion, `eval`, or `source` mentions `helio`, `hook`, and `claude` so setup preserves it rather than adding a duplicate; conflicting `wiring:` stamps in `helio.conf` and duplicate operative `Messages:` rules in `AGENTS.md` outside fenced code blocks and HTML comments also read `edited`), or missing. Points setup owns: `helio.conf`, the Claude hooks in `.claude/settings.json` (SessionStart and UserPromptSubmit running `command -v helio >/dev/null 2>&1 && timeout 3 helio hook claude || true`, timeout 5), and the `Messages:` rule in `AGENTS.md`, which Codex and Antigravity both read. Today the hooks and the rule are the same in wiring 1 and 2 (94 hook entries and 42 rules, one form each, measured 2026-11-30), so a hand-wired folder is old only by its unstamped `helio.conf`. Any other file under `.claude/`, `.codex/`, `.agents/`, `.conclave/`, `docs/` or a root agent file that mentions `helio` is a reference: listed, never written, never versioned, with bounded file reads and directory traversal and explicit scan-completeness status surfaced by `setup --check`.
- A small JSON reader for merging hooks into an existing `.claude/settings.json`: keys keep their order, unknown content is kept, numbers stay as their text.
- `helio setup --check <folder> --json`: the folder's identity, status (`current`, `old`, `partial`, `edited`, `none`), every point with its state, the references, and what an upgrade would write.
- `helio setup <folder> --project <p> --lane <l> --repository <r> --agents <list>` and `helio setup --upgrade <folder>`: every refusal is checked before anything is written; writes stay inside the folder (a link or junction that leads out of it is refused), each file is re-read just before it is replaced and the write is abandoned and reported when it changed since it was read, `helio.conf` is written last so an interrupted run is never stamped, and a second run finishes what the first left. A point edited by hand is never overwritten: it is reported and left.

## How does a program read it?

1. In WSL it starts `helio`. On Windows it starts `%LOCALAPPDATA%\Heliograph\helio.exe` directly with an argument list and no shell (with one, cmd.exe would read an answer's text as part of a command), with `--json`, and names no store, since that program reads its own from `helio.store` beside it. `helio version` takes `--json` alone.
2. It gives each call a limit and stops the whole process tree when that is reached. Exit 0, 1, 2 and 3 mean result, nothing, refused and failed; the reply's `error` is the reason, and a reply followed by a late non-zero exit keeps both.
3. It keeps up with `feed --since <cursor>`, upserting every change by identity, and reads `lanes` and the operator's `log --all` again from time to time. A failed read marks what it shows as stale; nothing is guessed.
4. `helio setup --check` says how a folder is wired. A WSL folder is passed to the Windows program as `\\wsl.localhost\<distro>\<path>`.

## Risks

- A `wiring:` line read by an older installed helio is refused as damage. Mitigation: both hosts carry the parser.
- A person or another agent edits `.claude/settings.json` while setup merges into it. Mitigation: setup re-reads before replacing and abandons the write, reporting it, when the file changed.
