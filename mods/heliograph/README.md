# The Heliograph mod for Claude Code

An open Claude Code window gets a prompt only when new Heliograph work arrives for it, and a pane shows the lane's jobs and messages, on Windows and in WSL. It runs `helio` and draws the JSON it prints. It makes no model calls.

## What does it do?

- **Waking.** `helio wait` blocks until a message or an open job arrives for this window's lane. The mod then sends the window one prompt that names the IDs (at most 20, the rest after that turn) and, only once that prompt is in, records them with `helio given`. A window that closes first loses nothing: the work is still there for the next one. Work that arrives during a turn waits for its end. Two seconds after that end the window counts as free, for a prompt that stood in its queue begins the next turn at once; a turn that begins at the same moment takes the mod's prompt in instead of leaving it in the queue.
- **A pane**, opened and closed with `/heliograph`, never by itself. It lists open jobs first, then messages, in the order of `helio inbox`. Press one to read it in full, with a field for your answer and the buttons that fit: Take and Refuse for an open job; Done, Refuse and Give back for one this session took; a line that says so for one another session took. What you type goes to the sender as an answer, also when you press Done or Refuse. Show all brings the rows the inbox leaves out, a page at a time. Reading a message there is you reading it, not the session, so it marks nothing seen or given.
- **A status line** while the pane is open, with the number of open jobs and messages, and for work that arrived and waits for the turn to end. During a long turn it is read again every 5 minutes, so work the session has handled leaves the line.

## Is a message told twice?

No. The project's own `helio hook claude` puts the messages themselves before the model with the next prompt. The mod reads which IDs that hook brought and records them with `helio given` too, so the hook does not repeat them with every prompt and they do not wake the window again. Every window is a session of its own: two windows of one lane are each told once.

## Which messages are mine?

The lane comes from `HELIO_AS`, else from the `helio.conf` of the folder or one above it. In a folder with neither, the mod does nothing and says nothing, and the pane says why. An inbox that cannot be read is named as such in the pane, never shown as empty.

## Where does it do nothing?

In a session no person opened: `claude -p`, an SDK host, an unattended run (`CONCLAVE_UNATTENDED_RUN`), or one whose `CLAUDE_CODE_SESSION_ATTENDED` is `0`. There it starts no process, registers no command and opens no pane. Codex and Antigravity cannot load it, and nothing in Heliograph depends on it.

Set `HELIO_MOD_NO_WAKE=1` to turn the waking off and keep the pane, for a window that another program wakes.

## What runs while nothing happens?

One blocked `helio wait`, which looks at the time of one folder every 2 seconds, writes nothing and ends with the window. No timer runs. The inbox is read only when you open the pane, press something in it, or a turn ends or work arrives while it is open: each read is a sign of life of this session, and an idle window must not pass for one that works on the job it took.

## How do I install it?

From a shell, on Windows and again in WSL (each has its own Claude Code settings), with a `helio` that has the `wait` and `given` commands (`helio help` lists them):

```sh
claude plugin marketplace add <path to the Heliograph checkout>
claude plugin install heliograph@heliograph --scope user
```

On Windows, with the checkout in WSL, Claude Code refuses the folder because it is on a network path: add `rizonesoft/Heliograph` in its place, and fetch a newer version with `claude plugin marketplace update heliograph`.

To try it in one window only: `claude --plugin-dir mods/heliograph`.

## How do I check it?

```sh
claude plugin validate mods/heliograph
claude plugin test mods/heliograph
```
