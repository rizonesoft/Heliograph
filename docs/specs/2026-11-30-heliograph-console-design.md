# Heliograph Console: design

Status: approved by the owner on 2026-11-30. The interface contract is [`design/SPEC.md`](../../design/SPEC.md); this file is how the console and the engine changes it needs are built.

## Why

Sessions pass messages and jobs through the store, and the only way to see them is `helio` in a terminal, one lane at a time. The owner asked for a Windows program that shows the movement between lanes, a log, a badge per lane with a way to read the messages, the folders where Heliograph is set up with the version of their wiring, an upgrade for old wiring, a way to set Heliograph up in a folder that lacks it, and Light, Dark and System modes.

## Decisions

| Decision | Choice | Cost of reversing |
| --- | --- | --- |
| Shell | Relay Desk (C) with the Signal Map (A) in place of its ribbon | Redraw the Messages page |
| First release | Read, Answer, Mark seen, Copy id; no Take, Release, Done or Refuse | Add commands, a lane picker |
| Wiring version | A `wiring: <n>` line in `helio.conf` | Rewrite the classifier |
| Commit after setup | A checkbox, off by default, commits the written files on main | None: a setting |
| Owner of wiring | `helio setup` in the engine; the console only calls it | Move templates to the console |
| Owner of counts | The engine (`helio lanes`); the console never counts | None |
| UI font | Segoe UI, on every Windows image; not Segoe UI Variable | Render references again |
| Engine phases | Read-only feeds and the `wiring:` parser (4) install before setup writes (5) | Merge phases |

## Parts

```
engine/            helio: new version, lanes, log --all, feed --since, setup commands, wiring templates
console/
  Heliograph.Console.sln
  src/Heliograph.Console.Core/     net11.0: models, helio runner, parsers, refresh, settings, scanner
  src/Heliograph.Console/          net11.0-windows, WPF: shell, pages, controls, themes, tray
  tests/Heliograph.Console.Tests/  unit tests of Core against real helio output
  tests/Heliograph.Console.Parity/ off-screen visual parity tests against design/console/reference
design/            SPEC.md, tokens.json, console/ (source, states, fixture, references)
tools/             console_build.py, console_tokens.py, design_reference.py, install.py --console
```

Core holds everything that is not drawing, so it is tested without WPF. The WPF project binds view models in Core-facing adapters and holds no data rules.

## Engine additions

All in the engine, so the console, the installer and any agent read and wire the same way. Each is a command with `--json`, and none calls a system function outside `src/plat_*.c`. Phase 4 holds everything that only reads, and the `wiring:` parser; its closeout installs it on both hosts before phase 5 adds anything that writes, so no older program ever meets a stamped `helio.conf`.

- `helio version`: the program version (from `app.json`, set at build) and the wiring version it writes (`HELIO_WIRING`, 2 at first: wiring 1 is every folder wired before the line existed).
- `helio.conf` accepts `wiring: <n>`.
- Session records carry the host that wrote them; `helio lanes` gives each session's hosts. During a staggered upgrade, an un-upgraded pre-§3 writer ignores `host:` and emits a hostless successor on a same-key refresh (read without damage as an empty host set), and the next upgraded refresh restores only its own host; both hosts upgrade together at Phase 4 closeout so host history is preserved across refreshes.
- `helio lanes --json`, the operator's command like `summary`: every known lane, its sessions (agent, hosts, repository, live from the newest sign of life within the silent minutes, last sign of life) and its counts (unread, NOW unread, open, silent, overdue), counted with the engine's own reader rules (lane, project `all`, path owner, one session, repository scope).
- The operator's full log (`helio log --all --json` with no lane, from a neutral folder) gives each message its `seen_by` (lane and session marks), its `unread_targets` (each lane and session it is still unread for, by the same rules) and, for a job, its `steps` (what, who, session, time, commit, note), all without writing a seen mark. A log called with a lane keeps today's scoped behaviour.
- `helio feed --json --since <cursor>`: every change since a cursor (a post, a job step, a landed mark, a seen mark, a working or overlap record, a silent record), each with its full identity, oldest first, in the same object envelope as other replies, and a `next` cursor 2 minutes behind the newest change so a late file from the other host within 2 minutes is still seen (changes arriving outside the 2-minute overlap are recovered by full replay `helio feed --since 0` or the 60 s full `lanes`/`log --all` refresh); the console upserts by identity. Once `feed/.seeded2` is seeded (created automatically by `init`, `hello`, `working`, and every store write, with `.target` or `.nt` per post), unchanged polls open zero old `.post` bodies and zero old `.target` markers when no session or gap can cross silence, within 300 ms on the live store; unindexed `.post` files (on a frozen pre-upgrade store or during a two-host mixed-writer upgrade) use a bounded `<= 4096`-byte header-only read (`p_read_head`) so targeted-message silence is never dropped.
- Wiring templates and a classifier: for each wiring point the engine knows the exact text of each wiring version. A point's version is the newest whose template it equals; it is current, old (`v<n>`), edited (a helio command that equals no template, detected statically across bare or path-qualified `helio`/`helio.exe`, standard command wrappers, POSIX shell `-c` scripts, command substitutions, and unquoted heredoc bodies, or conservatively marked `edited` when an unresolved dynamic shell construct such as variable expansion, `eval`, or `source` mentions `helio`, `hook`, and `claude` so setup preserves it rather than adding a duplicate; conflicting `wiring:` stamps in `helio.conf` and duplicate operative `Messages:` rules in `AGENTS.md` outside fenced code blocks and HTML comments also read `edited`), or missing. Points setup owns: `helio.conf`, the Claude hooks in `.claude/settings.json` (SessionStart and UserPromptSubmit running `command -v helio >/dev/null 2>&1 && timeout 3 helio hook claude || true`, timeout 5), and the `Messages:` rule in `AGENTS.md`, which Codex and Antigravity both read. Today the hooks and the rule are the same in wiring 1 and 2 (94 hook entries and 42 rules, one form each, measured 2026-11-30), so a hand-wired folder is old only by its unstamped `helio.conf`. Any other file under `.claude/`, `.codex/`, `.agents/`, `.conclave/`, `docs/` or a root agent file that mentions `helio` is a reference: listed, never written, never versioned, with bounded file reads and directory traversal and explicit scan-completeness status surfaced by `setup --check`.
- A small JSON reader for merging hooks into an existing `.claude/settings.json`: keys keep their order, unknown content is kept, numbers stay as their text.
- `helio setup --check <folder> --json`: the folder's identity, status (`current`, `old`, `partial`, `edited`, `none`), every point with its state, the references, and what an upgrade would write.
- `helio setup <folder> --project <p> --lane <l> --repository <r> --agents <list>` and `helio setup --upgrade <folder>`: every refusal is checked before anything is written; writes stay inside the folder (a link or junction that leads out of it is refused), each file is re-read just before it is replaced and the write is abandoned and reported when it changed since it was read, `helio.conf` is written last so an interrupted run is never stamped, and a second run finishes what the first left. A point edited by hand is never overwritten: it is reported and left.

## Console data flow

1. The helio runner starts the Windows install's `%LOCALAPPDATA%\Heliograph\helio.exe` directly with an argument list and no shell (with one, cmd.exe would read an answer's text as part of a command), passing the store that `helio.store` beside it names (except to `version`, which takes `--json` alone), `--json`, a 10 s limit, and kills the whole process tree on timeout. It reads the JSON reply on standard output: exit 0, 1, 2 and 3 map to result, nothing, refused and failed, the reply's `error` is the reason, a reply followed by a late non-zero exit keeps both, and the held-folder reason maps to a hold, not damage.
2. The refresh loop: store folder watcher (hint, 250 ms debounce) and a 2 s poll of `feed --since <cursor>`, upserting every change by identity; `lanes` refreshes alongside `feed` on local/WSL stores and on Windows WSL2 9p stores refreshes on 60 s full reads (`lanes` and operator `log --all`), watcher events, or whenever a `feed` change touches lane state (so 2 s ticks stay under 600 ms over 9p while bounded staleness on missed watcher events is at most 60 s). A failed read marks the snapshot stale; nothing is guessed.
3. The scanner runs `helio setup --check` on each watched folder and each folder directly under it that holds a `.git` folder or file or a `helio.conf`, once each, at start, on Scan now, and when the watcher sees a new folder. A WSL folder is kept as distribution plus absolute path and passed to the Windows helio as `\\wsl.localhost\<distro>\<path>`.
4. Commits: before setup, the console asks git whether a file setup will touch has uncommitted changes and disables the box if so. When ticked, it runs `git add -- <files>` and `git commit -m "heliograph: wiring <n>" -- <files>` with the files setup reports written, through `git.exe` for a Windows folder and `wsl.exe -d <distro> -e git` for a WSL folder, and shows git's refusal as it is.
5. Settings: `%LOCALAPPDATA%\Heliograph\console.json` (theme, watched folders, watch flag, selected lane, window placement), written to a uniquely named temporary file and moved over the old one (or into place on first save), then read back.

## Build, test and install

The repository lives in WSL. `python3 tools/console_build.py` copies `console/`, `design/` and `brand/` to a new folder on the Windows disk for each run (corrected 2026-12-24) and starts `tools/console_build.ps1` there, which owns `dotnet.exe build` and `dotnet.exe test` (unit and parity) and stops their whole Windows process tree on timeout; the test results and any parity failure images come back to the scratch folder. CI runs the same on its Windows runner. `python3 tools/install.py --console` publishes the console beside the Windows `helio.exe` and adds a Start menu shortcut.

The parity tests never show a window, take focus, move the mouse or send a key: they render each page's root element off screen with `RenderTargetBitmap` and invoke controls through UI Automation patterns, as `design/SPEC.md` describes.

## Risks

- A `wiring:` line read by an older installed helio is refused as damage. Mitigation: the parser ships in phase 4 and is installed on both hosts before phase 5 adds the writers; tests before then write only in scratch folders.
- A person or another agent edits `.claude/settings.json` while setup merges into it. Mitigation: setup re-reads before replacing and abandons the write, reporting it, when the file changed.
- The Windows file watcher may miss changes made in WSL. Mitigation: it is only a hint; the 2 s poll is the truth.
- Rendering differs between the browser that drew the references and WPF at glyph edges. Mitigation: geometry, style and text are compared exactly or within 2 px; pixels within the thresholds in the contract.
