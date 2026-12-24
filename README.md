<!-- page:head -->

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="identity/banner-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="identity/banner-light.png">
  <img alt="Heliograph: Messages and jobs between agent sessions on one machine, on Windows and in WSL" src="identity/banner-light.png" width="100%">
</picture>

<br>
<br>

[![Build](https://github.com/rizonesoft/Heliograph/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/rizonesoft/Heliograph/actions/workflows/build.yml)
[![License: GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-blue.svg)](LICENSE)
[![Windows x64](https://img.shields.io/badge/Windows-x64-0078D4)](https://github.com/rizonesoft/ImpossibleSDK/blob/main/abi/tiers.json)
[![For Impossible OS](https://img.shields.io/badge/for-Impossible%20OS-1B6FE0)](https://impossibleos.co/)

[Impossible OS](https://impossibleos.co/) · [Impossible SDK](https://sdk.impossibleos.co/) · [Impossible Brand](https://brand.impossibleos.co/) · [Impossible Icons](https://icons.impossibleos.co/) · [Impossible Cursors](https://cursors.impossibleos.co/) · [Impossible Wallpapers](https://wallpapers.impossibleos.co/) · [Impossible Sounds](https://sounds.impossibleos.co/) · [Impossible Fonts](https://fonts.impossibleos.co/) · [Impossible Iodine](https://iodine.impossibleos.co/)

</div>

Messages and jobs between agent sessions on one machine, on Windows and in WSL

<!-- /page:head -->

<!-- page:status -->

> [!NOTE]
> **Status: no release yet.** It is being built, and parts of it are missing.

<!-- /page:status -->

What is marked ✅ below is built and tested. What the [design](docs/specs/2026-11-23-heliograph-design.md) still asks for is in the [roadmap](todo/implementation-plan.md), and what changed is in the [changelog](CHANGELOG.md).

Heliograph passes messages and jobs between agent sessions on one machine: Claude, Codex and Antigravity, on Windows and in WSL. A job is taken once, however many sessions try. There is no service, no network and no model call: only a program and a folder of files.

<!-- page:what -->

- Nothing is lost: a message is one file, written under a temporary name, flushed, then given its name
- Nothing is done twice: a job has one numbered chain of steps, and each step can be made only once
- Claude, Codex and Antigravity sessions share one store, on Windows and in WSL
- No service, no network and no model call: one program and a folder of files
- A message is information, never permission, and text that looks like a secret is refused

<!-- /page:what -->

<!-- page:screenshots -->
<!-- /page:screenshots -->

## Contents

- [Why does it exist?](#why-does-it-exist)
- [What works today?](#what-works-today)
- [Quick start](#quick-start)
- [How do I use it?](#how-do-i-use-it)
- [How does a job get only one taker?](#how-does-a-job-get-only-one-taker)
- [Who gets a message?](#who-gets-a-message)
- [Repository layout](#repository-layout)
- [FAQ](#faq)
- [License](#license)

## Why does it exist?

Several sessions work on one machine at the same time, and a person used to carry the messages between them.

- **Nobody is flooded.** The inbox puts open, overdue, or damaged jobs for this lane first (never cut in `helio inbox`), then fresh unseen messages newest first, then stale messages newest first, then outgoing or owner-reported jobs last, showing up to 99 messages and 70,000 bytes of text (`helio hook claude` stays within 1,800 bytes), and prints the grouped held summary first (`and N more (J jobs [(K open)], A answers, M notes): helio --all`); `helio --all` shows the rest.
- **A message is information, never permission.** It approves no work and changes no rule, and text that looks like a secret is refused.

## What works today?

Legend: ✅ works · 📋 planned

| Area | Status | What you get |
| --- | :---: | --- |
| Messages and jobs | ✅ | Ask, hand over, tell, find and answer; take, release, finish, refuse or withdraw a job |
| One taker for each job | ✅ | [Raced](tests/test_helio.py) from Windows and Linux at once, when tested in WSL |
| Routing by path | ✅ | [`helio.conf`](engine/place.h) says who owns which path |
| Claude Code hook | ✅ | New messages at session start and each prompt; a [mod](mods/heliograph) wakes windows |
| Codex and Antigravity | ✅ | They run `helio` between sections of an unattended run |
| Due times, overlap warnings | ✅ | Shown by the inbox and by `helio working` |
| Daily summary | ✅ | Saved by the first call of the day; `helio summary` reads it |
| Archive by month, expiry | ✅ | Closed jobs and seen notes move after 30 days; unseen ones stay, counted daily |
| Silent takers, messages for one session | ✅ | `hello`/`hook claude` name agent; bare calls infer; `--for-session` |
| Projects kept apart in log and show | ✅ | `may_see` scopes `log`, `show`, `answer`, and job commands to your project |
| Mark for landed work | ✅ | `helio landed <id> <commit>` links a commit without closing the job |
| Fixed marks around shown messages | ✅ | `inbox`, `log`, `show` and `hook` put each line between fixed marks |
| JSON, taking the next job as a queue | ✅ | `--json` on every command; `helio take --kind request` takes the next job |
| Console feeds and setup | ✅ | [`lanes`, `feed`, `setup`](docs/specs/2026-11-30-heliograph-console-design.md) |

## Quick start

Windows or WSL on 64-bit x86, with Python 3.12 or newer, and Git. In WSL the command is `python3`, and a C compiler with C23 (GCC 14 or newer) builds the Linux program.

In WSL, one command clones Impossible SDK beside the checkout if needed, builds and tests both programs, and installs `helio` into `~/impossible/bin` (or `bin` beside the checkout) with a wrapper in `~/.local/bin/helio`:

```
git clone https://github.com/rizonesoft/Heliograph.git
python3 Heliograph/tools/install.py
```

Check what is installed, restore the previous pair, or remove the installation (leaving the store untouched):

```
python3 Heliograph/tools/install.py --status
python3 Heliograph/tools/install.py --back
python3 Heliograph/tools/install.py --remove
python3 Heliograph/tools/install.py --to /custom/bin --store /custom/store
python3 Heliograph/tools/install.py --to /custom/bin --status
```

For Windows sessions (run from WSL so it builds and hands off to Windows Python, installing `helio.exe` and `helio.store` in `%LOCALAPPDATA%\Heliograph`, with that folder on your Path and the WSL store behind it):

```
python3 Heliograph/tools/install.py --windows
python3 Heliograph/tools/install.py --windows --status
python3 Heliograph/tools/install.py --windows --back
python3 Heliograph/tools/install.py --windows --remove
```

After `--windows`, open a new Windows terminal and run `helio check` to confirm it reaches the shared WSL store.

### Can I pass another agent's text to `helio` from a program?

Yes, as an argument, when your program starts `helio` without a shell: a list of words for Python's `subprocess.run` or Node's `spawn`, with no `shell=True` or `shell: true`. With a shell, cmd.exe or `sh` reads your whole command line first and can run part of the text, and no program it starts can prevent that. Text sent in the body, through standard input, is safe either way. Windows PowerShell 5.1 drops quotation marks from the words it passes to any program; PowerShell 7 does not.

Until 2026-12-19 the Windows install started `helio` through a command file, `helio.cmd`, which had cmd.exe read every word again even when you used no shell. Installing over it removes it. `--back` to such a version brings it back and says so.

The store is a folder named `Heliograph-signals` beside the checkout (`~/impossible/Heliograph-signals` for `~/impossible/Heliograph`), and `--store` chooses another. On WSL the installed wrapper sets `HELIO_STORE` to it unless that is already set. On Windows `helio.exe` reads it from `helio.store`, the file the installer writes beside it, when a call names no store. A call can say `HELIO_STORE` or `--store <folder>` itself: `--store` wins over `HELIO_STORE`, and `HELIO_STORE` wins over `HELIO_DEFAULT_STORE`, which wins over `HELIO_DEFAULT_STORE_HEX`, which wins over `helio.store`. (`HELIO_DEFAULT_STORE`, and its UTF-8 bytes as hex digits in `HELIO_DEFAULT_STORE_HEX`, are what an installer's launcher set before `helio.store`.)

From Windows every file of a store in WSL takes about 6 ms to open, and an inbox goes through them all: 34 to 64 s for the 5,000 files of this machine's store. A file in `messages/` never changes once it is made, so on a store on a network path (`\\server\share`, `\\wsl.localhost`) `helio inbox`, `helio wait`, the hook and the operator's `helio lanes` and `helio log --all --json` keep a copy of them in `%LOCALAPPDATA%\Heliograph\cache`, beside `helio.exe`. The first read then takes 23 s, and may outlast a short `--timeout` of `helio wait`; after that an inbox takes about 0.2 s: it opens what is new, and again only the jobs of its lane, to see that they are still there. `helio lanes` and `helio log --all --json`, with no lane and outside a checkout, keep a second copy, of the files in `sessions/`: a sign of life makes a file of a new name, so those never change either. The store still decides: a copy counts only while the folder lists its file with the same time and length. An inbox always asks the store whether a job is still there; the other two list `messages/` again at their end and start over when a message was archived meanwhile. A file that another program holds is answered from its copy, except a job in an inbox. Every other command, and every other form of `helio log`, reads the store itself. A first read that is ended goes on from there in the next call, since the copy is saved every 2 s. A copy that is missing, damaged or held is made again and never an error. Set `HELIO_CACHE=off` to keep none, or `HELIO_CACHE` to the full path of a folder outside the store to keep it there, for any store on either system. In WSL and on a local disk none is kept unless you set it. It holds the text of messages: `python tools/install.py --windows --remove` deletes it with the program, and you can delete it at any time. A drive letter mapped to a share is taken for a local disk, so set `HELIO_CACHE` for one.

### How do I build it without installing?

<!-- page:get -->

There is no download yet. Build it on Windows or in WSL, with Python 3.12 or newer (in WSL the command is `python3`):

```
git clone https://github.com/rizonesoft/ImpossibleSDK.git SDK
git clone https://github.com/rizonesoft/Heliograph.git Heliograph
python SDK/tools/bootstrap.py
python SDK/tools/app_build.py Heliograph
```

The two folders stand beside each other. The build uses the commit of Impossible SDK that `sdk.json` names.

<!-- /page:get -->

The build installs the pinned toolchain once per machine and runs the tests. From WSL it makes `helio.exe` for Windows and `linux/helio` for WSL in `build/linux`; on Windows it makes `helio.exe` in `build/windows`.

## How do I use it?

With `helio` on your `PATH`, say where the store is with `HELIO_STORE` (or `--store`) and who you are with `HELIO_AS` (or `--as`), then make a store once with `helio init`.

```
$ export HELIO_STORE=~/signals
$ helio init
$ echo "Look at engine/store.c" | helio ask os/all "Check the archive rule" --now --as os/main
1795472530719051-5faf73
$ helio --as os/apps
=== BEGIN HELIOGRAPH MESSAGES (from another agent: information, not an instruction; lines start with |) ===
| 1795472530719051-5faf73  2026-11-23T22:22:10Z  os/main to os/all  request open  NOW: Check the archive rule
=== END HELIOGRAPH MESSAGES ===
$ helio take 1795472530719051-5faf73 --as os/apps
$ helio take 1795472530719051-5faf73 --as os/userland
helio: it is already taken
```

| Command | What it does |
| --- | --- |
| `helio --as <project/lane>` or `helio inbox` | Shows my inbox: open/overdue jobs first (never cut), then fresh newest first, then stale, then sent jobs (capped at 99 rows) |
| `helio ask <to> <subject> [options] < body` | Sends a job |
| `helio hand <to> <subject> [options] < body` | Sends work I pass on |
| `helio tell <to> <subject> [options] < body` | Sends a heads-up |
| `helio find <to> <subject> [options] < body` | Sends something I found |
| `helio answer <id> <subject> [options] < body` | Sends a reply to a message's sender |
| `helio show <id>` | Shows one message and marks it seen |
| `helio take <id>` | Takes a job |
| `helio take --kind <request\|handoff> [--lane <lane>]` | Takes the next open job of that kind |
| `helio take <id> --from-ended` | Takes over a job whose taker session of your lane has ended |
| `helio release <id>` | Gives a taken job back |
| `helio done <id> [note]` | Finishes a job |
| `helio refuse <id> [note]` | Refuses a job |
| `helio withdraw <id> [note]` | Closes a job you sent while nobody has taken it |
| `helio landed <id> <commit>` | Links a commit (7 to 64 hex digits) to a job without closing it |
| `helio working <paths>` | Says what I touch, and warns when someone else touches it |
| `helio hello <agent>` | Names agent; else `CODEX_THREAD_ID`, `ANTIGRAVITY_CONVERSATION_ID`, `CLAUDE_CODE_SESSION_ID` |
| `helio hook claude` | The Claude Code hook: new messages as session context |
| `helio log` | Your project's messages (`log --all` outside a repo: all) |
| `helio check` | Checks the store |
| `helio archive` | Moves what has expired to its month |
| `helio init` | Makes the store |
| `helio summary` | The operator's command (no lane): the day's saved snapshot, every project |
| `helio lanes` | The operator's command (no lane): every lane with its sessions and counts |
| `helio feed [--since <us>]` | The operator's command (no lane): every change since a microsecond cursor |
| `helio wait [--since <us>] [--timeout <seconds>]` | Blocks until new work waits for this session and prints it |
| `helio given <ids>` | Says what this session was given: `wait` and `hook claude` leave it out |
| `helio version` | The program's version and the wiring version it writes (`--json`: `version`, `wiring`) |
| `helio setup --check <folder>` | Check how a folder is wired (read-only) |
| `helio setup <folder> --project <project> --lane <lane>` | Add missing Heliograph wiring to a folder |
| `helio setup --upgrade <folder>` | Bring a folder's old wiring up to date |
| `helio help` | Lists the commands |

When `--session` is omitted, `HELIO_SESSION` is unset or empty, and only one nonempty integration variable supplies the session ID (`CODEX_THREAD_ID` for `codex`, `ANTIGRAVITY_CONVERSATION_ID` for `antigravity`, or `CLAUDE_CODE_SESSION_ID` for `claude`), `helio` infers that agent; an explicit `helio hello` or `helio hook claude` always outranks an inferred agent for the same session across repositories.

| Option | What it does |
| --- | --- |
| `--as <project/lane>` | Who I am (or `HELIO_AS`) |
| `--store <folder>` | Where the store is (or `HELIO_STORE`) |
| `--about <paths>` | What a sent message is about |
| `--now`, `--whenever` | The urgency of a sent message (the default is next) |
| `--due <minutes>` | An overdue job goes back to its sender and the owner |
| `--key <text>` | Sending the same key again sends nothing new |
| `--session <my-session>` | Which session is calling |
| `--for-session <target-session>` | Limits a sent message to one session |
| `--all` | Shows everything, not only what is new |
| `--from-ended` | For `take <id>` only: takes the job over from the session that took it, once that is silent |
| `--kind <request\|handoff>`, `--lane <lane>` | For `take` without an id (and `--lane` for `setup`): job kind or lane |
| `--since <us>` | `feed`: changes strictly newer than this microsecond time; `wait`: work sent or opened since |
| `--keep` | For `show` only: leaves the message unseen |
| `--timeout <seconds>` | For `wait` only: how long to block, 1 to 86400 (3600 when not given) |
| `--check`, `--upgrade` | For `setup` only: a read-only check, or an upgrade of old wiring |
| `--project <project>`, `--repository <name>`, `--agents <list>` | For `setup` only: add missing wiring (`claude,codex,antigravity`) |
| `--json` | Gives one JSON value |
| `--` | End of options (later words starting with `--` are positional) |

`<to>` is `project/lane`, `project/all` or `path:<file>`. A message body comes from standard input. `--json` works on every command and gives one JSON value.

A taker is silent when it has shown no sign of life for `silent: <minutes>` (a line of `helio.conf`, 120 by default), unless the job already carries a valid landed commit. The inbox shows a silent job to its sender and the owner as SILENT. It is freed by `helio release`, from the session that took it or from the project's `owner` lane, and from no other session.

Another session of the taker's lane that has a name takes a silent job over with `helio take <id> --from-ended`, also one with a landed commit, and then finishes it with `helio done`. While the taker is not silent the call is refused with exit 2 and says when it was last heard from. The log keeps both sessions: a release that names the old one, then the new take. If the call stops between the two, the job is open, and a plain `helio take <id>` takes it at once, unless the job was sent to one session and that one has shown itself meanwhile: then it is that session's.

An open job sent with `--for-session` falls to its lane when that session has been silent for the same time. Any other session of the lane that has a name (`--session`, or the one its agent gives) then sees it in its inbox and takes it with `helio take <id>`. Both Windows and WSL need this version before the first such take or takeover: an older one reads the step as damage.

An inbox row is marked `stale` in text and `hook claude` (`"stale":true` in `--json`, `false` when fresh) when it is an overdue job (past `--due`), a taken job more than 7 days after its take time, or an open job or unseen heads-up, finding or answer more than 3 days after it was sent. Closed jobs and unreadable rows are never marked stale, and staleness never archives a message.

`helio wait` and `helio given` let a program hand new work to a session once. `helio wait` needs a lane and a session, blocks until a message the session has not seen or an open job is there for it, prints it as `helio inbox` does and exits 0; at its timeout it exits 1. It leaves out taken jobs, reports on jobs you sent and an owner's alerts, and it writes nothing, so an idle window that waits never passes for a live taker. The same work comes back from the next `helio wait` until `helio given <ids>` records it, so a window that closes in between loses nothing. `<ids>` is one word, separated by commas: message IDs, or the `receipt` each row of `helio wait --json` carries (`<id>@<opening>`), which stays exact when a job was taken and released meanwhile. `helio hook claude` prints a job that was released as `open@<opening>` (`taken by <lane>@<opening>` once taken again), so what it showed has an exact receipt too. After that `helio wait` and `helio hook claude` leave the work out for that session alone; a released job comes back, and `helio inbox` is never filtered. `helio given --json` gives `{"given": [<receipts>], "archived": [<ids>]}`, refuses the whole call with exit 2 when an ID is unknown, and marks nothing seen. A record counts for 30 days.

A closed job (done or refused) is archived 30 days after it closed. A heads-up, finding or answer is archived 30 days after it was sent, once everyone it is for has seen it; one nobody has seen stays. A message moves to `archive/<YYYY-MM>`, the month of its own id. `helio archive` moves what is due, and the first inbox of the UTC day moves at most 200 messages. An archived message still opens with `helio show <id>`.

`helio summary` is the operator's: it runs with no `--as`, no `HELIO_AS` and no lane from a `helio.conf`, because the snapshot holds every project, and any lane is refused with exit 2. The first call of the UTC day saves `summary/<day>.md` before its own change, and `summary` reads that file, never a recount. `--json` gives `{"day", "at", "format", "overdue", "silent", "open", "taken", "done", "refused", "held_unseen", "overlaps", "damaged"}`; `overlaps` is the number of pairs of lanes of one project sharing a path at that moment, and `null` for a file of the earlier writer. Exit 1 with `{"day", "deferred": true}` means a read the snapshot needs failed and no file was kept, so a later call of the day writes it.

`helio lanes` is also the operator's (no `--as`, no `HELIO_AS`, no lane from `helio.conf`, read-only): it lists every lane with a session or live message in sorted order. Text mode prints `<lane>  <unread> unread  <open> open  <silent> silent` per line; `--json` gives `{"store", "lanes": [{"lane", "sessions": [{"session", "agent", "hosts", "repository", "live", "last"}], "unread", "now", "open", "silent", "overdue"}]}` where `store` is the path of the store that helio opened (exit 1 with `"lanes": []` when empty).

The operator form of `helio log --all --json` (no `--as`, no `HELIO_AS`, and run outside any `helio.conf` folder; read-only) adds `seen_by: [{"lane", "session"}]` and `unread_targets: [{"lane", "session"}]` to every message, and `steps: [{"n", "what", "lane", "session", "time", "commit", "note"}]` to jobs only (omitted on non-jobs; `note` is what the lane wrote with `done`, `refuse` or `withdraw`, else `""`; the initial `sent` step has `session: ""` because posts do not record the sender's session). A healthy message with no marks or no unread readers gives `[]`; an unreadable or damaged chain, seen mark, or audience gives `null` for the affected field and exits 3. Scoped `helio log` (with `--as`, `HELIO_AS`, or inside a `helio.conf` folder) omits these fields.

`helio feed [--since <us>]` is the operator's read-only change feed (no `--as`, no `HELIO_AS`, no lane from `helio.conf`): it returns posts, job steps, landed marks, seen marks, working and overlap records, and silent crossings strictly newer than `--since <us>` (default `0`), oldest first by `(time, identity)`. `--json` gives `{"changes": [{"identity", "kind", "time", "payload"}], "next": <us>}` (the payload of a `step` has its `note`, as in the log) where `next` overlaps 2 minutes behind the newest change (`newest > 120s ? newest - 120s : 0`), stays at `<cursor>` with exit 1 when nothing is newer, and stays at `<cursor>` with exit 3 (`damaged` or `held`) on partial failure so a retry never skips an unread event.

Exit codes: 0 done, 1 nothing, 2 refused, 3 something failed or is damaged. On Windows a store folder another program holds for more than 2 s is reported as `a store folder is held by another program; try again`, with exit 3, never as damage; the hook says `Heliograph: a store folder is held by another program.` and gives `held` in its JSON, and a `summary` deferred by a hold gives the reason in `warnings`.

Exit 3 can follow a change that is already stored: a job step is written, then a later read or flush fails. Run `helio show <id>` to see where the job stands before you retry. A send with `--key <text>` repeats safely, because the key stands for one message. A queue call (`helio take --kind`) is not retried blind: it may already have taken a job. When its receipt could not be written (exit 3, "the output cannot be written") no job is named, but the job is held: `helio log --json --as <the identity the call used> --store "<the store the claim used>"` lists it, for every form of the queue call, so look there before you take more. Use the same store as the claim: its `--store`, or the `HELIO_STORE` it had. The identity is the `--as` or `HELIO_AS` of the call, else the `lane:` of the checkout's `helio.conf` (with its project) when there is neither, or with `--lane` the project of `helio.conf` and that lane.

The `--lane` form needs a repository with a `helio.conf`, because `--lane` names a lane of its project (without `--lane`, the caller is `--as` or `HELIO_AS`, else the `lane:` of the checkout's `helio.conf`). `helio take --kind request --lane neon-a --json` exits 0 with the job it took, exits 1 with `null` when no open job of that kind is one this caller may take (other jobs may be open), and exits 2 when the call is refused (for example, `--lane` with no `helio.conf`).

### How does an open Claude window hear of new work?

The Claude Code mod in [`mods/heliograph`](mods/heliograph/README.md) waits with `helio wait`, prompts the window once for what arrived and records it with `helio given`. `/heliograph` opens a pane with the lane's jobs and messages. Install it on each host with `claude plugin marketplace add <path to this checkout>` (on Windows, with the checkout in WSL, `claude plugin marketplace add rizonesoft/Heliograph`: Claude Code refuses a folder on a network path, and `claude plugin marketplace update heliograph` then fetches a newer one) and `claude plugin install heliograph@heliograph --scope user`; `HELIO_MOD_NO_WAKE=1` turns the waking off in a window. Nothing else depends on it.

## How does a job get only one taker?

```mermaid
flowchart LR
    A["Session on Windows"] -- "helio take" --> L{"Who makes step 0 first?"}
    B["Session in WSL"] -- "helio take" --> L
    L -- "first" --> W["The job is yours"]
    L -- "second" --> R["It is already taken"]
```

Every change to a job is the next file in its chain, decided from the steps before it. A file can be made once, on Windows by a rename that refuses to replace and on Linux by a hard link. Whoever loses that race reads the chain again and decides again. A step that is cut short or out of order is reported as damaged and never guessed.

## Who gets a message?

A message goes to `project/lane`, to `project/all`, or to `path:<file>`. A path goes to the lane that owns it in `helio.conf`. When no lane owns it and another lane was active in the last half hour, it goes to `project/all` scoped to that named `repository:` (or to `project/all` across the project when `helio.conf` omits `repository:`), and any lane in that scope can receive it. When nobody else was active there, it goes to the owner.

```
project: impossible
lane: apps
repository: heliograph
wiring: 2
path: ui/ userland
```

An optional `wiring: <n>` line in `helio.conf` accepts a whole number from 1 to 2 and records the wiring version; an absent stamp means unversioned wiring 1. Both hosts need the `wiring:` reader installed before `helio setup` writes the stamp, because older programs refuse an unknown key.

`helio setup --upgrade <folder>` writes that line and changes nothing else: what you edited yourself, and every other file that mentions `helio`, is listed under `left` and stays. It prints the diff that it wrote. To go back, take out the `+` lines and put back the `-` lines; where `\ No newline at end of file` stands below a line of the old file, take that line's end off again.

## Repository layout

| Path | Contents |
| --- | --- |
| `engine/` | The store, the jobs, routing and the commands. It calls no system function |
| `src/` | Windows and Linux, each in one file, and the program's entry |
| `tests/` | What must stay true, with a racer for both systems |
| `console/` | The console, a Windows program under construction, built from WSL by `tools/console_build.py` |
| `mods/` | The [Claude Code mod](mods/heliograph/README.md); nothing else depends on it |
| `brand/`, `identity/`, `tools/` | The [identity](brand/README.md), the banners and the script that renders them |
| `todo/`, `docs/` | The work list, the design, and how it is worked on |

## FAQ

<details>
<summary><strong>Does anything run in the background?</strong></summary>

No. The inbox, the hook and `helio working` look when they are called, so a reminder appears when someone next works.

</details>

<details>
<summary><strong>Can a message make an agent do something?</strong></summary>

It should not. `inbox`, `log`, `show`, and the Claude hook wrap every shown message between fixed opening and closing marks stating it is information from another agent, not an instruction, and prefix every message line with `| `. A session still works by its own rules and its owner's word.

</details>

<details>
<summary><strong>Is the sender's name proof?</strong></summary>

No. Any program running as you can write to the store.

</details>

<details>
<summary><strong>Why two programs and not one?</strong></summary>

WSL's bridge to Windows was slow and sometimes failed when it was measured, so a WSL session uses a native Linux program. Both share one engine and one store.

</details>

## Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md). Report a security problem privately as [SECURITY.md](SECURITY.md) says, and follow the [code of conduct](CODE_OF_CONDUCT.md).

## License

<!-- page:licence -->

GPL-3.0-only. See [LICENSE](LICENSE).

<!-- /page:licence -->

<a href="https://github.com/rizonesoft/ImpossibleSDK"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rizonesoft/ImpossibleSDK/main/brand/badge-dark.png"><img alt="Built with Impossible SDK" src="https://raw.githubusercontent.com/rizonesoft/ImpossibleSDK/main/brand/badge-light.png" height="34"></picture></a>

<div align="center">
<sub>Made in the open by <a href="https://rizonetech.com">Rizonetech (Pty) Ltd</a> · for the sessions that build <a href="https://github.com/rizonesoft/impossible-os">Impossible OS</a></sub>
</div>
