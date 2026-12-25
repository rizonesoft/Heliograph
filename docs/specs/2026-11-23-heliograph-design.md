# Heliograph: design

Status: approved 2026-11-23.

## What is it for?

Agent sessions on this machine (Claude, Codex, Antigravity, on Windows and in WSL) pass each other work and warnings without a person carrying them. Nothing asked for is forgotten, nothing is done twice, and the owner sees it all in one place.

**Not goals:** calling a model, network use, a background service, closing a request by itself (a linked commit only marks it landed; seen heads-ups and findings expire), keeping a run alive, being a lock on files, being permission for anything.

**It has failed if** a message is lost, two sessions take one job, a finished run is started again, a session is flooded, or a message is obeyed as if the owner had said it.

## Which approaches were considered?

| Approach | Verdict |
| --- | --- |
| Own C program on Impossible SDK (chosen) | A floor of 7 ms on Windows and 27 ms from WSL; for Impossible OS |
| Keep the Python tool | 184 and 124 ms on every prompt |
| Inside Bosun | Tied to its release and C++, and not for Impossible OS |

## What does a message hold?

`id`, time, sender, project, kind, subject, body, what it is about (paths, a todo address or a commit), who it is for (a session, a lane, a role such as "owner of `ui/`", or a project), urgency (now, next, whenever), an optional due time, and the message it answers.

| Kind | States |
| --- | --- |
| Request, handoff | open, taken, done or refused |
| Answer, finding, heads-up | open, seen |

## How is nothing lost or done twice?

- The store is a folder named `Heliograph-signals` beside the checkout, in WSL and outside every repository: `~/impossible/Heliograph-signals` for a checkout at `~/impossible/Heliograph`. Windows reaches it through `\\wsl.localhost`. `tools/install.py --store <folder>` puts it elsewhere, and the installed `helio` wrapper on WSL sets `HELIO_STORE` to it unless that is already set, and on Windows `helio.exe`, which is on the Path itself, reads it from `helio.store`, the file the installer writes beside it, when a call names no store: one full path in UTF-8 and a line end. A damaged `helio.store` (one without its line end included) or a held one is refused (exit 3) and no other store is tried; a damaged one is deleted and the installer run again. A call chooses a store with `HELIO_STORE` or `--store <folder>`: `--store` wins over `HELIO_STORE`, and `HELIO_STORE` wins over `HELIO_DEFAULT_STORE`, which wins over `HELIO_DEFAULT_STORE_HEX`, which wins over `helio.store`. **Corrected 2026-12-19:** a command file, `helio.cmd`, started `bin\helio.exe` with `HELIO_DEFAULT_STORE` (or its UTF-8 bytes as hex digits in `HELIO_DEFAULT_STORE_HEX`), and cmd.exe read every argument a second time there, so text inside one could run a command. There is no launcher now. A caller that asks for a shell itself (`shell=True`, `shell: true`) still has cmd.exe read its line, whatever `helio` is: text of another agent goes in without a shell, or through standard input. **Corrected 2026-11-28:** this put the store under `~/ImpossibleOS` and promised to import the old `mail` folder. The installer's default is beside the checkout, and the `mail` import was dropped: no `mail` folder is read.
- A message is one file, made once. A job also has one numbered chain of steps: taken, released, done, refused. Each step is a file that can be made only once, and it is decided from the steps before it. When another session made that step first, it is decided again. So every change has one place in one order, on either side. (The first build had a file per kind of change, and a review found that two of them could be valid at once.)
- A file is written under a temporary name, flushed, then given its name, and the folder is flushed too. A step or message that is cut short or out of order is reported as damaged and never guessed.
- On Windows another program can hold a file or folder for a moment (an indexer, antivirus, a rename in progress). A call waits that out for 2 s from the first refusal. A folder held longer is named as held, never as damage: exit 3 with `a store folder is held by another program; try again`, `held` instead of `damaged` in the hook, a job's state left unread rather than guessed, the day's snapshot and archive slot left for a later call. The rest of that call does not wait again, so a long listing fails in one wait.
- A lane may have several sessions after each other. When the taker named its session, only that session may finish the job.
- Sending with a key can be repeated safely: the key stands for one message.
- A taker that has shown no sign of life for a set time is reported. The job is never handed to someone else by itself: `helio release` does that.
- **Added 2026-12-23:** A named session of the taker's own lane takes a silent job over with `helio take <id> --from-ended`, also one that carries a landed commit. It writes two steps: `released` with `instead-of: <session>`, naming the session that took it, then its own `taken`. The read of that session's last sign of life decides: a heartbeat after it comes too late, for the take as well when the job was for that same session. A stop between the steps leaves an open job, which any session of the lane takes at once, unless the job is for one session and that one has shown itself meanwhile, because such a release does not start the silence of a session the job is for again. A take that named no session is not taken over, because any session of the lane finishes it. The other way stays `helio release` by the project's `owner` lane. A program from before this day calls such a release damage, so both hosts need this one before the first takeover.
- **Added 2026-12-23:** An open job for one session falls to its lane once that session has shown no sign of life for the project's silence threshold, counted from the later of the post, the last step and its heartbeats. Any other session of the lane that has a name then sees it and takes it, and its step says `instead-of: <session>`. The job is that session's from then on. When it gives the job back, the time starts again. A program from before this day calls such a step damage, so both hosts need this one before the first such take.
- **Added 2026-12-23:** The lane that sent a job withdraws it with `helio withdraw` while nobody has taken it. That writes a `refused` step, and a job its sender's lane refused while it was open is shown as `withdrawn by`.
- **Corrected 2026-12-23:** A step of a job and a key are names that callers on both systems claim at once, and on Windows a rename that may not replace is no claim over `\\wsl.localhost`: it looks first and renames after. In tuned races of `helio take` in WSL and on Windows, both were told four times in about 360 that they had the job, and one step replaced the other. There Windows now makes the name itself, which only one caller can, and writes the text into it. A reader that meets the empty file waits up to 200 ms for its text. A caller killed between the two leaves an empty step, which `helio check` reports. A relative store path counts as the current folder's. A drive letter that somebody has mapped to a network folder is not recognised as one: give such a store by its `\\server` path, as the installer does.
- Sizes and counts are limited, and closed messages are archived by month. A job done or refused moves 30 days after it closed. A heads-up, finding or answer moves 30 days after it was sent, once everyone it is for has seen it; one nobody has seen stays. A message goes to `archive/<YYYY-MM>`, the month of its own id. `helio archive` moves what is due, and the first inbox of the UTC day moves at most 200 messages. An archived message still opens with `helio show <id>`. **Corrected 2026-11-28:** the rules are as shipped (the former line said only "done messages"); only the inbox moves them by itself, not a call that sends or takes.

## How does it find the reader?

A repository may carry `helio.conf`: its project name, its lanes and the paths each owns. An optional `wiring: <n>` line accepts a whole number from 1 to 2 and records the wiring version; an absent stamp means unversioned wiring 1. Both hosts need the `wiring:` reader installed before `helio setup` writes the stamp, because older programs refuse an unknown key. Sessions announce themselves with `helio hello` (agent, repository, lane), run by a hook. **Corrected 2026-12-04:** When a session is named by exactly one integration variable (`CODEX_THREAD_ID` for `codex`, `ANTIGRAVITY_CONVERSATION_ID` for `antigravity`, `CLAUDE_CODE_SESSION_ID` for `claude`), Heliograph records that agent automatically until `helio hello` or `helio hook claude` explicitly names one; an explicitly named agent always outranks an inferred one across repositories. A message "about `ui/draw.c`" goes to the lane that owns the path, to whoever works in that repository when no lane does, and to the owner when nobody is there. A session sees only its own project's messages and those sent to it by name. Private projects stay apart.

## How does it reach the reader?

| Agent | Delivery |
| --- | --- |
| Claude Code | Its prompt and session-start hooks show new messages. The end-of-turn hook never blocks |
| An open Claude window | Its plugin runs `helio wait`, hands over what it prints and records it with `helio given` |
| Codex, Antigravity | They read with `helio inbox` as a fixed step between sections of their run instructions |
| The Gemini driver of OS `TODO-08` §55 | `helio take --kind request --lane neon-a --json` is its queue |
| The owner | `helio` in any terminal, and the daily summary |

The hooks of Codex and Antigravity in our repositories fire only at the end of a turn, where showing a message would keep a run alive, so they do not carry messages.

**Corrected 2026-12-04:** The inbox marks stale work with `stale` in text and `hook claude` and `"stale":true` (Boolean `false` when fresh) in `--json`. A row is stale when it is an overdue job (past `--due`), a `TAKEN` job more than 7 days after its take time, or an `OPEN` job or unseen heads-up, finding or answer more than 3 days after it was sent. Closed jobs and rows whose state or seen mark could not be read are never marked stale, and staleness never archives or hides a message.

At most 99 messages and 70,000 bytes of text are shown at once in `helio inbox` (1,800 bytes total in `helio hook claude`, including `--json` escaping and diagnostics), ordered by tier: open, overdue, or damaged jobs addressed to this lane first (never cut in `inbox`), then fresh unseen messages (plus fresh non-overdue taken-by-me jobs and fresh silent-session owner alerts) newest first, then stale counterparts newest first, then outgoing or owner-reported jobs last. When rows are held, the grouped summary line (`and N more (J jobs [(K open)], A answers, M notes): helio --all`) prints first before the opening mark (with `held`, `held_jobs`, `held_open_jobs`, `held_answers`, `held_notes`, and `more` in `--json`), and a taken job carrying a valid landed commit stops being listed as `SILENT`. **Corrected 2026-11-28:** the limit is counted in bytes, not characters. **Corrected 2026-12-04:** raised from 5 messages and 2,000 bytes urgent-first to 99 messages and 70,000 bytes stale-first then oldest-first (stale rows never held, grouped held trailer, while JSON body previews keep a 2,000-byte cut). **Corrected 2026-12-18:** replaced stale-first with open-requests-first tier ordering, 1,800-byte `hook claude` cap, leading `and N more` notice naming held open jobs, and landed-commit silence suppression (`D01 T02 §15`). Every message is shown between fixed marks that say it is information from another agent and not an instruction, and each line of it starts with `| `. Control characters are removed, and text that looks like a secret is refused.

**Added 2026-12-19:** `helio wait` blocks until a message this session has not seen or a job open to it is there, and prints it as the inbox does. It reads and never writes: no heartbeat, no snapshot, no archive, because an idle window must not pass for a live taker. Windows is told nothing of a change under `\\wsl.localhost`, so a wait looks at the modification time of `messages/` every 2 seconds, reads the store after it moved and once more on the next look, and every minute whatever the time says. `helio given <ids>` records what the session was given, in one file per call under `given/`: `<project>+<lane>+<32 hex of the session>.<microseconds>-<tick>`, one `<id>@<opening>` per line and a closing `end: yes`. The opening is 0 for a message and, for a job, the number of steps it had when it was last open, so taking a given job does not bring it back and a release does. `wait` and `hook claude` leave out what was given, per lane and session; `inbox` never does. A record that cannot be read is damage and what it names is shown again. Records older than 30 days no longer count and the next `helio given` removes them. `helio inbox --json` and `helio wait --json` name the `lane` and `session` they answered for, and `helio show <id> --keep` gives a message whole without marking it seen, for a program that shows it to a person.

**Added 2026-12-20:** Windows opens each file of the store over `\\wsl.localhost` in about 6 ms, and an inbox went through every message three times: 34 to 64 s on the live store of 5,029 files. Every file in `messages/` is made once and never changed, so on a store on a network path (a UNC path, never a mapped drive) `inbox`, `wait` and `hook claude` keep a copy in one file, `cache\helio-<32 hex of the store's path>.cache` beside `helio.exe` (none when the program itself is on a network path), at most 64 MB and 200,000 files: measured on the live store, 23 s for the first read and 0.15 to 0.32 s for the next. The copy is never the truth. A file is answered from it only while the folder listing shows the same name, time and length; that a job's message is still there, its landed marks, and everything outside `messages/` are read from the store; `lanes` and the operator's log have rules of their own (the next paragraph), and every other command reads the store itself: the other forms of `log` say what is live now, and `check` looks for damage. A copy that is missing, cut short, edited, held or too large counts as none, with the same answer, exit code and standard error. A message another program holds is answered from the copy, since it cannot have changed; a job whose message is held is still reported as held. The copy is saved by rename at the end of a call and after every 2 s of reading, so a call that is stopped still helps the next, and what left the store leaves it at the next save. `HELIO_CACHE=off` keeps none; `HELIO_CACHE=<full path of a folder>` keeps it there for any store on either system, unless the folder is in the store or (on Windows) is reached through a link. The first read may outlast the `--timeout` of a wait, which is looked at between reads. `tools/install.py --windows --remove` deletes the copies with the program.

**Added 2026-12-24:** `lanes` and `log --all --json` with no lane and outside a checkout read nearly every file of the store: `lanes` took 196 s from Windows, where a reader gives a call 10 s. They answer from one fixed listing: `messages/` first, then `sessions/`, each as it was at one moment, and what comes after the listing belongs to the next read. The files of both folders come from copies, landed marks included. The files of `sessions/` may be in one because a sign of life never rewrites a file: it makes the next one under a new name and removes the one before. That copy is a file of its own beside the other, with the part in the digest of its name and in its `store` line, under the same limits, places and removal. Whether the archive has a copy of a live message is told from one listing of its month folder; the log lists that folder once more for the archived messages themselves. At the end `messages/` is listed again: when a post is gone, or a file that the listing named could not be found, the whole answer is thrown away and made again; when that happens twice, the third answer is made from the store itself. A second listing that fails is the failure that an unreadable folder is, never an old answer. A session file that is gone means that the session moved on: that throws the answer away too, since a second listing of `sessions/` beside the first would show a moment that never was. The records of keys (`key.*`, one in six files of `messages/`) are left out of the copy: only the sender who gives a key again reads them. A held file is answered from its copy, as its bytes cannot have changed under its name; one that has no copy fails as it does without. The first read opens four files at a time, since over the share that takes a third to a half of the time and more take no less; one that is held is passed over there and read as before. A first read that is ended leaves what it read, saved every 2 s, and the next call goes on from there.

## How does it watch?

There is no service. Each call looks, so a reminder appears when someone next works: a request unanswered past its due time goes back to its sender and to the owner, two sessions that said `helio working <paths>` about the same paths are both told, and the first call of the day writes the day's snapshot, `summary/<date>.md` in the store (a generated file): open, taken, overdue, silent, done, refused, held unseen, overlaps. `helio summary` reads it. A taker with no sign of life for `silent: <minutes>` (a line of `helio.conf`, 120 by default) is reported as SILENT to the sender and the owner unless the job already carries a valid landed commit. **Corrected 2026-11-28:** the file is `summary/<date>.md`, and the snapshot and the silent report are as shipped. **Corrected 2026-12-18:** a taken job carrying a valid landed commit stops being listed as SILENT (`D01 T02 §15`).

## Commands

```
helio --as <project/lane>                               my inbox
helio inbox                                             the same, by name
helio ask <to> <subject> [options] < body               a job for someone
helio hand <to> <subject> [options] < body              work I pass on
helio tell <to> <subject> [options] < body              a heads-up
helio find <to> <subject> [options] < body              something I found
helio answer <id> <subject> [options] < body             a reply to its sender
helio show <id>                                         one message, marked seen
helio take <id>                                         take a job
helio take --kind <request|handoff> [--lane <lane>]     take the next open job of that kind
helio take <id> --from-ended                            take over a job whose taker session of my lane has ended
helio release <id>                                      give a taken job back
helio done <id> [note]                                  finish a job
helio refuse <id> [note]                                refuse a job
helio withdraw <id> [note]                              close a job I sent while nobody has taken it
helio landed <id> <commit>                              link a commit to a job without closing it
helio working <paths>                                   what I am touching, for the overlap warning
helio hello <agent>                                     announce this session
helio hook claude                                       the Claude Code hook
helio log                                               every message of my project
helio check                                             a health check of the store
helio archive                                           move what has expired to its month
helio init                                              make the store
helio summary                                           the operator's day snapshot
helio lanes                                             the operator's lane list (sessions and counts)
helio feed [--since <us>]                               the operator's change feed since a cursor
helio wait [--since <us>] [--timeout <seconds>]         block until new work waits for this session
helio given <ids>                                       what this session was given
helio version                                           the program's version and wiring version
helio setup --check <folder>                            check how a folder is wired (read-only)
helio setup <folder> --project <project> --lane <lane>   add missing Heliograph wiring to a folder
helio setup --upgrade <folder>                          bring a folder's old wiring up to date
helio help                                              the command list
```

Options:

```
--as <project/lane>                       who I am (or HELIO_AS)
--store <folder>                          where the store is (or HELIO_STORE)
--about <paths>                           what a sent message is about
--now, --whenever                         the urgency of a sent message (the default is next)
--due <minutes>                           an overdue job goes back to its sender and the owner
--key <text>                              sending the same key again sends nothing new
--session <my-session>                    which session is calling
--for-session <target-session>            limits a sent message to one session
--all                                     everything, not only what is new
--from-ended                              for take <id> only: take the job over from its ended taker session
--kind <request|handoff> --lane <lane>    for take without an id (and --lane for setup)
--since <us>                              feed: changes newer than this microsecond cursor; wait: work sent or opened since
--timeout <seconds>                       for wait only: 1 to 86400 (the default is 3600)
--keep                                    for show only: leaves the message unseen
--check --upgrade                         for setup only: check a folder, or upgrade its old wiring
--project <project> --repository <name> --agents <list>  for setup only: add wiring
--json                                    one JSON value
--                                        end of options
```

`<to>` is `project/lane`, `project/all` or `path:<file>`. `--json` on every command. Exit codes: 0 done, 1 nothing, 2 refused, 3 a damaged store or a failure. **Corrected 2026-11-28:** the list named a `send` command (the program has `ask`, `hand`, `tell` and `find`) and gave `hook` an agent and an event (the program accepts `hook claude` alone, and any further word is refused with exit 2). It gave `log|summary|check` as one line with no signature for `summary`, and left out `landed`, `hand`, `find`, `answer`, `hello`, `archive`, `init` and `help`.

Exit 3 can follow a change that is already stored: a job step is written, then a later read or flush fails. A caller that gets 3 inspects with `helio show <id>` before it retries. A send with `--key <text>` repeats safely, because the key stands for one message. A queue call (`helio take --kind`) is not retried blind: it may already have taken a job. When its receipt could not be written (exit 3, "the output cannot be written") no job is named, but the job is held: `helio log --json --as <the identity the call used> --store "<the store the claim used>"` lists it, for every form of the queue call, so look there before you take more. Use the same store as the claim: its `--store`, or the `HELIO_STORE` it had. The identity is the `--as` or `HELIO_AS` of the call, else the `lane:` of the checkout's `helio.conf` (with its project) when there is neither, or with `--lane` the project of `helio.conf` and that lane. **Corrected 2026-11-28:** recovery was said to be the inbox with a lane, which needs the project and the identity the call used; the log with that identity finds the job for both forms.

The queue example runs in a repository with a `helio.conf`, where `--lane` names a lane of its project (only the `--lane` form needs it; without `--lane` the caller is `--as` or `HELIO_AS`, else the `lane:` of the checkout's `helio.conf`). A claim exits 0 and prints the job (`{"id": ..., "state": "taken", ...}` with `--json`). An empty queue exits 1 and prints `null`: no open job of that kind is one this caller may take, though other jobs may be open. A refused call exits 2: no `helio.conf` for `--lane`, `--kind` other than `request` or `handoff`, or a job id beside `--kind`.

**Feeds and setup, added 2026-12-24:** a program that shows Heliograph calls these commands and never opens the store itself, as `docs/specs/2026-11-30-feeds-and-setup-design.md` says. `helio lanes` (reads only, refuses a lane) gives the path of its `store` and every lane with its sessions and counts; each session has its `hosts`, from the `host:` lines of its record. `helio log --all` (reads only, takes a lane) gives each message its `seen_by`, its `unread_targets` and, for a job, its `steps`, each with its `note`, and leaves these out when it is given a lane, whose own log it then is. `helio feed` (reads only, refuses a lane) gives what changed since a cursor. A reader calls these three from a folder with no `helio.conf`. `helio setup --check <folder>` (reads only) says how a folder is wired and what an upgrade would change. `helio setup <folder> --project <project> --lane <lane>` (writes) adds the wiring that is missing, and `helio setup --upgrade <folder>` (writes) brings the `wiring: <n>` line of an older `helio.conf` to the version of the program; both write in that folder alone.

## How fast and how small must it stay?

**Added 2026-12-23:** `tests/test_limits.py` holds these, and `tests/limits.json` has the numbers. The store is made for the test: 10,000 messages of one day, 1,000 of them jobs, 500 of those open for the reader, with the day's archive and summary already made.

| What | At most |
| --- | --- |
| `tell`, `show`, `take`, `done`, each | 200 ms of processor time and 40 files read |
| `inbox`, `hook claude`, each | 12,000 files read, and 500 ms of processor time on Linux, 2,000 ms on Windows |
| `wait`, in the 65 seconds after its first looks, once it rests | the processor time of one inbox: it holds one minute's look |
| `wait`, kept by looks 21 to 220 | 256 KB of private memory and no handle |
| `helio.exe`, `linux/helio` | the recorded size and a tenth |

No limit is a wall time: that says how busy the computer is, and at a load of 30 on 6 cores `show` took 133 to 237 ms of it for 10 ms of work. Processor time is the least of three calls. Windows has its own limits because it takes about 45 microseconds of processor time to open a file, measured on 2026-12-23, and twice as long when the computer is full: an inbox took 550 ms there, and 1,031 ms at a load of 40. A second pass through the store shows in the files read, which no load changes. The inbox goes through the store once: until then it did so once for each urgency, and took 1,450 ms there. A program that grows past its limit for a good reason gets a new recorded size, with its commit, in the change that made it grow.

## Limits

- The sender's name is not proof: any program running as the user can write to the store.
- Two builds share one core: a Windows program on Impossible SDK and a native Linux program for WSL. WSL's bridge to Windows hung for 10 seconds and failed in one call of eight on 2026-11-23, so a WSL session never uses it.
- On the `D:` mount Linux cannot rename without replacing, so it makes a file once with a hard link. Windows uses a rename that refuses to replace. Raced on 2026-11-23 on `D:` and on WSL's own disk, with Windows and Linux meeting in the middle: one winner for every job.
- What OS `TODO-08` §55 plans as its own queue folder is replaced by `helio take`; that section is changed in the OS when Heliograph works (external work, not in this repository).

## In what order?

1. Store, kinds, states and `take`, with a crash and race test from Windows and WSL at once.
2. Routing and `helio.conf`.
3. Hooks for Claude, then the run steps for Codex and Antigravity. Installing a hook in other repositories is done project by project and only for those the owner names.
4. Watching and the summary.
5. `tools/mail.py` is removed (done: the file is gone, and the `mail` folder import was dropped). OS §55 is changed in the OS roadmap (external, not in this repository). **Corrected 2026-11-28.**
