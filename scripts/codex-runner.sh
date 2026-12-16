#!/usr/bin/env bash
# The Codex runner works in the main checkout on main. The operator starts it, or the on-call service below.
#   bash scripts/codex-runner.sh start      # fast-forward main, start or attach
#   bash scripts/codex-runner.sh attach     # attach to the live session
#   bash scripts/codex-runner.sh stop       # end the session and preserve its work
#   bash scripts/codex-runner.sh status
#   bash scripts/codex-runner.sh free       # exit 0 when nothing works in this checkout, so a start could begin
# CODEX_RUNNER_ON_CALL=1 marks a start by Impossible OS's on-call service, for an open request from another project
# (operator, 2026-12-16): detached, for those requests only, and the only kind of session that service may stop.
#   bash scripts/codex-runner.sh install    # install the Windows shortcut
set -uo pipefail
# Run from a copy because the fast-forward can replace this script.
if [ -z "${CODEX_RUNNER_COPY:-}" ]; then
  copy=$(mktemp) && cp "${BASH_SOURCE[0]}" "$copy" || exit 1
  CODEX_RUNNER_COPY=$copy CODEX_RUNNER_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P) exec bash "$copy" "$@"
fi
trap 'rm -f "$CODEX_RUNNER_COPY"' EXIT
HERE=$CODEX_RUNNER_HERE
ROOT=$(cd "$HERE" && git rev-parse --path-format=absolute --git-common-dir) || exit 1; ROOT=${ROOT%/.git}
BRIEF=docs/codex-runner-prompt.md
SESSION=${CODEX_RUNNER_SESSION:-impossible-heliograph-codex}
NAME="Impossible Heliograph Codex runner"
T() { tmux -S "/tmp/tmux-$(id -u)/default" "$@"; }
# 0 the session is alive, 1 it is not, 2 tmux could not be asked (missing, or its socket refused) or a session of
# that name is not this runner's (it carries no CODEX_RUNNER_ROOT of this checkout). Targets are exact (`=name`):
# tmux would otherwise match a sibling session whose name starts with this one.
# On 0 it sets SID, the session's tmux id ($N), which later commands target, so a session that replaced this one
# under the same name between the check and the act is never the one attached to or killed.
SID=
session() {
  local err
  if err=$(T has-session -t "=$SESSION" 2>&1 >/dev/null); then
    SID=$(T display-message -p -t "=$SESSION:" '#{session_id}' 2>/dev/null)
    [ -n "$SID" ] && [ "$(T show-environment -t "$SID" CODEX_RUNNER_ROOT 2>/dev/null)" = "CODEX_RUNNER_ROOT=$ROOT" ] \
      && return 0
    echo "a tmux session named $SESSION is not this runner's (checkout $ROOT), left alone" >&2; return 2
  fi
  case $err in
    *"can't find session"* | *"no server running"* | *"error connecting to"*"No such file or directory"*) return 1 ;;
  esac
  echo "could not ask tmux about $SESSION: ${err:-no answer}" >&2; return 2
}

# Whether the live session SID is one the on-call service started. That service may stop no other.
started_on_call() { [ "$(T show-environment -t "$SID" CODEX_RUNNER_ON_CALL 2>/dev/null)" = CODEX_RUNNER_ON_CALL=1 ]; }

main_checkout() {
  if [ "$HERE" != "$ROOT/scripts" ] || [ "$(git -C "$ROOT" symbolic-ref -q HEAD)" != refs/heads/main ]; then
    echo "Run this launcher in the main checkout on branch main: $ROOT" >&2
    return 1
  fi
}

# Map tmux writers to session names, including panes below the repository root.
# The unattended kit uses its own tmux server. Interactive writers may run outside tmux.
check_writers() {
  local panes
  if ! panes=$(T list-panes -a -F $'#{session_name}\t#{pane_current_command}\t#{pane_current_path}\t#{pane_pid}\t#{CODEX_RUNNER_ROOT}\t#{pane_id}' 2>&1); then
    case $panes in
      *"no server running"* | *"error connecting to"*"No such file or directory"*) panes= ;;
      *) echo "could not list tmux writers: $panes" >&2; return 1 ;;
    esac
  fi
  python3 -B - "$ROOT" "$SESSION" 3<<<"$panes" <<'PY'
import os
from pathlib import Path
import sys

root = Path(sys.argv[1])
session = sys.argv[2]
own_pane = os.environ.get("TMUX_PANE")
sys.path.insert(0, str(root / "scripts"))
from lib.unattended import read_claim

# Include both the CLI wrapper and its engine, even through intermediate shells.
ancestors = set()
pid = os.getpid()
while pid > 1 and str(pid) not in ancestors:
    ancestors.add(str(pid))
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    pid = int(next(line.split()[1] for line in status if line.startswith("PPid:")))

with os.fdopen(3) as panes:
    for line in panes:
        if not line.strip():
            continue
        name, command, cwd, pane_pid, marked, pane = line.rstrip("\n").split("\t", 5)
        # A tmux pane can outlive the shell that launched the check. Keep checking sibling panes.
        if pane_pid in ancestors or (name == session and pane == own_pane):
            continue
        writer = command.startswith(("claude", "codex", "antigravity")) or command == "agy"
        if marked == str(root) or (writer and Path(cwd).is_relative_to(root)):
            sys.exit(f"Writer session {name} is live in {root}")

_, live, reason = read_claim(root)
if live is not False:
    sys.exit(reason)
for proc in Path("/proc").glob("[0-9]*"):
    if proc.name in ancestors:
        continue
    try:
        command = (proc / "comm").read_text(errors="replace").strip()
        if command in ("claude", "codex", "agy", "antigravity") and (proc / "cwd").resolve(strict=True).is_relative_to(root):
            sys.exit(f"Writer session {command} (PID {proc.name}) is live in {root}")
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        continue
PY
}

# A run's logbook is saved only now and then: one left behind by a run that stopped is not unfinished work, and the next
# runner commits it (2026-12-16: the SDK's would have refused every start). Everything else in the checkout counts.
WORK=(-- . ':(exclude)docs/phase-runs')

prepare_main() {
  local dirty
  dirty=$(git -C "$ROOT" status --porcelain --untracked-files=normal "${WORK[@]}") || return 1
  # A run that ended inside a row leaves unsaved work. Its marker tells the runner to resume it.
  if [ -n "$dirty" ] && [ ! -s "$ROOT/.git/codex-runner-row" ]; then
    echo "Refusing a dirty main checkout without a runner row. Local work left in place at $ROOT" >&2
    return 1
  fi
  git -C "$ROOT" fetch -q origin main || return 1
  # An on-call start resumes nothing: that is the operator's start.
  if [ -n "${CODEX_RUNNER_ON_CALL:-}" ] && { [ -s "$ROOT/.git/codex-runner-row" ] \
       || [ -n "$(git -C "$ROOT" status --porcelain "${WORK[@]}" || echo unreadable)" ] \
       || [ -n "$(git -C "$ROOT" rev-list -1 HEAD --not origin/main || echo unreadable)" ]; }; then
    echo "unfinished work in $ROOT: not started on call" >&2; return 1
  fi
  if git -C "$ROOT" merge-base --is-ancestor HEAD origin/main; then
    # Never move main under unsaved work: the runner merges origin/main itself once the row is committed.
    [ -n "$dirty" ] || git -C "$ROOT" merge --ff-only --no-overwrite-ignore origin/main
  elif git -C "$ROOT" merge-base --is-ancestor origin/main HEAD; then
    # An interrupted row may have local commits. Its marker tells the runner to resume.
    if [ ! -s "$ROOT/.git/codex-runner-row" ]; then
      echo "Local main is ahead of origin/main without a runner row. Local commits left in place." >&2
      return 1
    fi
  else
    echo "Local main and origin/main have diverged. Local commits left in place." >&2
    return 1
  fi
}

install() {
  command -v powershell.exe >/dev/null 2>&1 || { echo "powershell.exe not found: run this from WSL on Windows" >&2; return 1; }
  local distro=${WSL_DISTRO_NAME:-Ubuntu} wtexe desktop appdata icodir icon tmp ico
  # shellcheck disable=SC2016  # PowerShell source
  wtexe=$(powershell.exe -NoProfile -Command '$a = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\wt.exe"; if (Test-Path $a) { $a }' | tr -d '\r')
  # The operator keeps the programs' runners in one desktop folder (2026-12-16); without it they go on the desktop.
  # shellcheck disable=SC2016  # PowerShell source
  desktop=$(powershell.exe -NoProfile -Command '$d = [Environment]::GetFolderPath("Desktop"); $r = Join-Path $d "Impossible Runners"; if (Test-Path $r -PathType Container) { $r } else { $d }' | tr -d '\r')
  appdata=$(powershell.exe -NoProfile -Command '[Environment]::GetFolderPath("LocalApplicationData")' | tr -d '\r')
  [ -n "$wtexe" ] && [ -n "$desktop" ] && [ -n "$appdata" ] || { echo "Windows Terminal, Desktop or AppData not found" >&2; return 1; }
  main_checkout || return 1
  # The program's icon with Codex's corner mark, beside the project's other campaign icons.
  # A failed icon fails the install: a shortcut without its mark is not the shortcut. The old icon is removed only
  # after the new shortcut is saved, so an interrupted install leaves the old shortcut and its icon whole.
  icodir=$(wslpath -u "$appdata\\impossible-heliograph"); tmp=$(mktemp -d)
  if mkdir -p "$icodir" && python3 "$ROOT/scripts/campaign-icon.py" frames "$ROOT/brand/png/icon-256.png" \
       "$ROOT/brand/png/icon-64.png" "$tmp/base.ico" >/dev/null \
     && python3 "$ROOT/scripts/campaign-icon.py" badge "$tmp/base.ico" codex "$tmp/runner.ico" >/dev/null; then
    # Windows caches a shortcut's icon by its path, so the icon is named for its content: a changed one shows.
    ico="codex-runner-$(sha256sum "$tmp/runner.ico" | cut -c1-8).ico"
    if ! { mv "$tmp/runner.ico" "$icodir/$ico.tmp" && mv "$icodir/$ico.tmp" "$icodir/$ico"; }; then
      rm -rf "$tmp"; echo "could not place the icon in $icodir" >&2; return 1
    fi
    icon="$appdata\\impossible-heliograph\\$ico,0"
  else
    rm -rf "$tmp"; echo "the icon could not be made, nothing installed" >&2; return 1
  fi
  rm -rf "$tmp"
  # shellcheck disable=SC2016  # PowerShell source: its $env: names are PowerShell's
  SC_PATH="$desktop\\$NAME.lnk" SC_TARGET="$wtexe" SC_ICON="$icon" \
  SC_TIP="Start or attach the Codex runner (detach: Ctrl-b d)" \
  SC_ARGS="--title \"$NAME\" wsl.exe -d $distro --cd \"$ROOT\" -- env \"CODEX_RUNNER_SESSION=$SESSION\" bash -l scripts/codex-runner.sh start" \
  WSLENV="SC_PATH/w:SC_TARGET/w:SC_ARGS/w:SC_TIP/w:SC_ICON/w" \
    powershell.exe -NoProfile -Command '
      $s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SC_PATH)
      $s.TargetPath = $env:SC_TARGET
      $s.Arguments = $env:SC_ARGS
      $s.Description = $env:SC_TIP
      $s.IconLocation = $env:SC_ICON
      $s.Save()' || { echo "could not create: $NAME" >&2; return 1; }
  find "$icodir" -maxdepth 1 -name 'codex-runner-*.ico' ! -name "$ico" -delete
  echo "created: $desktop\\$NAME.lnk"
}

case "${1:-}" in
  start)
    session; alive=$?
    [ "$alive" = 2 ] && exit 1
    [ "$alive" = 0 ] && [ -n "${CODEX_RUNNER_ON_CALL:-}" ] && { echo "already running ($SESSION)" >&2; exit 1; }
    if [ "$alive" = 1 ]; then
      main_checkout || exit 1
      # Serialize admission with other starts until the new session is visible.
      mkdir -p "$ROOT/build" || exit 1
      exec 9>>"$ROOT/build/unattended-launch.lock" || exit 1
      flock -n 9 || { echo "Another writer launch is in progress in $ROOT" >&2; exit 1; }
      check_writers && prepare_main || exit 1
      # The fetch takes a while: a writer may have come since.
      [ -z "${CODEX_RUNNER_ON_CALL:-}" ] || check_writers || exit 1
      [ -f "$ROOT/$BRIEF" ] || { echo "no brief in the main checkout: $ROOT/$BRIEF" >&2; exit 2; }
      # --no-daemon: without it Codex runs this session's commands through a shared app-server started by whichever
      # Codex session came first, in that session's environment, so they see no TMUX_PANE, no CODEX_RUNNER_SESSION and
      # the first session's HELIO_AS (2026-12-13: a runner halted on its own session, and commands carried another
      # project's helio identity).
      PROMPT="Read $BRIEF and work as it says."
      if [ -n "${CODEX_RUNNER_ON_CALL:-}" ]; then
        PROMPT="You are on call. Read $BRIEF, its On call section first, and work the open Heliograph requests only."
      fi
      SID=$(T new-session -d -P -F '#{session_id}' -s "$SESSION" -x 200 -y 50 -c "$ROOT" \
        -e RUN_ENGINE=codex -e "CODEX_RUNNER_ROOT=$ROOT" -e "CODEX_RUNNER_SESSION=$SESSION" \
        -e HELIO_AS=impossible/heliograph -e "HELIO_SESSION=$SESSION" -e "CODEX_RUNNER_ON_CALL=${CODEX_RUNNER_ON_CALL:-}" \
        "unset HELIO_STORE; exec codex --no-daemon '$PROMPT'" 9>&-) || exit 1
      exec 9>&-
      [[ $SID =~ ^\$[0-9]+$ ]] || { echo "tmux returned no session id" >&2; exit 1; }
      # Impossible OS's watcher types only into the pane a launcher recorded here.
      T set-environment -t "$SID" -F IMPOSSIBLE_OS_WRITER_PANE '#{pane_id}' \
        || echo "the writer pane was not recorded: the watcher cannot reach this session" >&2
    fi
    [ -n "${CODEX_RUNNER_ON_CALL:-}" ] && exit 0
    T attach -t "$SID" ;;
  free)
    session; [ $? = 1 ] && main_checkout && check_writers ;;
  attach)
    session; alive=$?
    [ "$alive" = 1 ] && { echo "the Codex runner is not running ($SESSION)" >&2; exit 1; }
    [ "$alive" = 0 ] || exit 1
    T attach -t "$SID" ;;
  stop)
    session; alive=$?
    if [ "$alive" = 1 ]; then echo "the Codex runner is not running ($SESSION)"
    elif [ "$alive" = 0 ] && [ -n "${CODEX_RUNNER_ON_CALL:-}" ] && ! started_on_call; then
      echo "the operator's own session ($SESSION): left alone" >&2; exit 1
    elif [ "$alive" = 0 ] && T kill-session -t "$SID"; then echo "the Codex runner stopped (checkout: $ROOT)"
    else echo "could not stop the Codex runner ($SESSION)" >&2; exit 1; fi ;;
  status)
    session; alive=$?
    case $alive in 0) echo "session: alive ($SESSION)"; if started_on_call; then echo "started: on call"; fi ;; 1) echo "session: dead ($SESSION)" ;; *) exit 1 ;; esac
    echo "checkout: $ROOT at $(git -C "$ROOT" log --oneline -1)" ;;
  install) install ;;
  *) sed -n 2,10p "$CODEX_RUNNER_HERE/codex-runner.sh"; exit 2 ;;
esac
