"""Windows-native half of Heliograph's installer (D01 T01 §16).

Runs under Windows Python (directly or invoked from WSL via python.exe).
Installs:
  - <win_to>\\helio.exe           (the program itself, on PATH: no launcher reads its arguments a second time)
  - <win_to>\\helio.store         (the store it uses when a call names none: one path in UTF-8)
  - <win_to>\\bin\\helio.exe.old   (previous generation backup for --back, and retired programs still running)
  - <win_to>\\installed.win.json   (provenance, hashes, Path ownership, retired files)
  - HKCU\\<reg_key>\\Path          (adds <win_to> once, preserving kind & % vars)

A generation in the manifest names its own files. Before D01 T02 §19 they were helio.cmd, helio (Git Bash) and
bin\\helio.exe; that layout is still checked, upgraded from, rolled back to and removed, and never written anew.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

msvcrt: Any = None
winreg: Any = None
if os.name == "nt":
    import msvcrt as _msvcrt
    import winreg as _winreg

    msvcrt = _msvcrt
    winreg = _winreg

WIN_CMD_NAME = "helio.cmd"
WIN_SH_NAME = "helio"
WIN_BIN_SUBDIR = "bin"
WIN_EXE_NAME = "helio.exe"
WIN_STORE_NAME = "helio.store"
WIN_OLD_EXE_NAME = "helio.exe.old"
WIN_MANIFEST_NAME = "installed.win.json"
WIN_JOURNAL_NAME = "install.win.journal.json"
WIN_PHASE_MARKER_NAME = ".phase-active.json"
DEFAULT_REG_KEY = "Environment"
HELIO_MARKERS = (b"HELIO_STORE", b"helio passes messages")
TX_ID_RE = re.compile(r"^[0-9a-f]{12}$")
WIN_RETIRED_RE = re.compile(r"^\.helio\.exe(?:\.old)?\.[0-9a-f]{12}(?:\.rec)?\.retired$")
WIN_BIN_EXE = f"{WIN_BIN_SUBDIR}/{WIN_EXE_NAME}"  # where the old layout kept the program
WIN_OLD_EXE = f"{WIN_BIN_SUBDIR}/{WIN_OLD_EXE_NAME}"
WIN_LIVE_FILES = (WIN_EXE_NAME, WIN_STORE_NAME, WIN_CMD_NAME, WIN_SH_NAME, WIN_BIN_EXE)  # of either layout
WIN_OWN_FILES = (*WIN_LIVE_FILES, WIN_OLD_EXE)
WIN_PROGRAMS = (WIN_EXE_NAME, WIN_BIN_EXE, WIN_OLD_EXE)
WIN_ALLOWED_SAVED_KEYS = set(WIN_OWN_FILES)
WIN_ALLOWED_EXPECTED_KEYS = WIN_ALLOWED_SAVED_KEYS | {WIN_MANIFEST_NAME}
MOST_STORE_FILE = 32768  # bytes helio.exe reads of helio.store
PATH_FORBIDDEN = set(';%"')  # what a folder on the Path cannot hold: a separator, a variable and a quote


class WinInstallError(Exception):
    """Refusal or operational failure with an explicit exit code."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


class WinBusyExecutableError(WinInstallError):
    """Raised when Windows refuses both replacement and rename-away of a busy executable."""

    def __init__(self, target: Path) -> None:
        super().__init__(
            f"{target} is locked by another process and cannot be replaced or renamed away",
            code=3,
        )
        self.target = target


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_heliograph_pe(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file():
            return False
        data = path.read_bytes()
    except OSError:
        return False
    return data.startswith(b"MZ") and any(marker in data for marker in HELIO_MARKERS)


def _is_reparse_or_symlink(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & 0x0400)  # FILE_ATTRIBUTE_REPARSE_POINT


def _check_regular_or_absent(path: Path) -> None:
    if _is_reparse_or_symlink(path):
        raise WinInstallError(f"refusing symlink or reparse point at {path}", code=2)
    if path.exists() and not path.is_file():
        raise WinInstallError(f"refusing non-file at reserved path {path}", code=2)


def _write_bytes_atomic(path: Path, data: bytes, *, tx_id: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tx_tag = f".tx-{tx_id}" if tx_id else ""
    tmp_name = f".{path.name}{tx_tag}.{secrets.token_hex(6)}.tmp"
    tmp_path = path.parent / tmp_name
    fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


def _write_json_atomic(path: Path, obj: dict[str, Any]) -> None:
    _write_bytes_atomic(path, (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _copy_to_staged(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(dst), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with src.open("rb") as rfh, os.fdopen(fd, "wb") as wfh:
            shutil.copyfileobj(rfh, wfh, length=65536)
            wfh.flush()
            os.fsync(wfh.fileno())
    except BaseException:
        with contextlib.suppress(OSError):
            dst.unlink()
        raise


def _extract_wsl_distro(store_path: str) -> str | None:
    norm = store_path.replace("/", "\\")
    lower = norm.lower()
    for prefix in ("\\\\wsl.localhost\\", "\\\\wsl$\\"):
        if lower.startswith(prefix):
            rest = norm[len(prefix) :]
            distro = rest.split("\\", 1)[0].strip()
            if distro:
                return distro
    return None


def render_win_store(store_path: str) -> str:
    """What helio.store holds: the store's whole path and one line end, as helio.exe reads it."""
    full = re.match(r"(?:[A-Za-z]:[\\/]|\\\\)", store_path)
    if not full or any(ord(ch) < 32 or ord(ch) == 127 for ch in store_path):
        raise WinInstallError(f"refusing a store path that is not a full Windows path: {store_path!r}", code=2)
    text = store_path + "\n"
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise WinInstallError(f"refusing a store path that cannot be written in UTF-8: {store_path!r}", code=2) from exc
    if size > MOST_STORE_FILE:
        raise WinInstallError("refusing a store path that is too long", code=2)
    return text


def _store_line(manifest: dict[str, Any] | None) -> bytes | None:
    """What helio.store holds to say the store of a manifest's live generation, of either layout."""
    store = ((manifest or {}).get("current") or {}).get("store")
    return f"{store}\n".encode("utf-8") if isinstance(store, str) else None


def _entry_files(entry: dict[str, Any]) -> dict[str, str | None]:
    """The live files of a generation with their hashes, the program last: which layout it is, it says itself."""
    if entry.get("helio_store_sha256"):
        return {WIN_STORE_NAME: entry["helio_store_sha256"], WIN_EXE_NAME: entry.get("helio_exe_sha256")}
    files = {WIN_CMD_NAME: entry.get("helio_cmd_sha256")}
    if entry.get("helio_sh_sha256"):
        files[WIN_SH_NAME] = entry["helio_sh_sha256"]
    files[WIN_BIN_EXE] = entry.get("helio_exe_sha256")
    return files


_TEXT_KEYS = {WIN_STORE_NAME: "helio_store", WIN_CMD_NAME: "helio_cmd", WIN_SH_NAME: "helio_sh"}


def _entry_program(entry: dict[str, Any]) -> str:
    return WIN_EXE_NAME if entry.get("helio_store_sha256") else WIN_BIN_EXE


def _entry_command(entry: dict[str, Any]) -> str:
    """The file that cmd.exe and PowerShell start as `helio`."""
    return WIN_EXE_NAME if entry.get("helio_store_sha256") else WIN_CMD_NAME


def starts_through_cmd(manifest: dict[str, Any]) -> bool:
    """Whether the installed generation is of the old layout, whose helio.cmd has cmd.exe read the arguments again."""
    return _entry_command(manifest["current"]) == WIN_CMD_NAME


def live_program(win_to: Path, manifest: dict[str, Any] | None) -> Path:
    return win_to / (_entry_program(manifest["current"]) if manifest else WIN_EXE_NAME)


def default_win_to_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Heliograph"
    return Path.home() / "AppData" / "Local" / "Heliograph"


def _locks_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "Heliograph-locks"


def _dest_lock_path(win_to: Path) -> Path:
    digest = hashlib.sha256(str(win_to.resolve()).lower().encode("utf-8")).hexdigest()[:16]
    return _locks_root() / f".dest-{digest}.lock"


def _reg_lock_path(reg_key: str) -> Path:
    digest = hashlib.sha256(reg_key.strip().lower().encode("utf-8")).hexdigest()[:16]
    return _locks_root() / f".reg-{digest}.lock"


@contextlib.contextmanager
def acquire_win_lock(lock_path: Path, *, blocking: bool, timeout: float = 30.0):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if _is_reparse_or_symlink(lock_path):
        raise WinInstallError(f"refusing symlink lock path: {lock_path}", code=2)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    locked = False
    try:
        if os.name == "nt" and msvcrt is not None:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError as exc:
                    if not blocking:
                        raise WinInstallError(f"another Windows installer is already running (lock: {lock_path})", code=3) from exc
                    if time.monotonic() >= deadline:
                        raise WinInstallError(f"timed out waiting for Windows installer lock {lock_path}", code=3) from exc
                    time.sleep(0.05)
        yield
    finally:
        if locked and os.name == "nt" and msvcrt is not None:
            with contextlib.suppress(OSError):
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)


def _norm_path_entry(entry: str, *, expand_env: bool = True) -> str:
    cleaned = entry.strip().strip('"')
    if expand_env and "%" in cleaned:
        cleaned = os.path.expandvars(cleaned)
    return cleaned.rstrip("\\/").lower()


def broadcast_environment_change() -> bool:
    """Notify running Windows programs that HKCU\\Environment changed."""
    if os.name != "nt":
        return False
    hwnd_broadcast = 0xFFFF
    wm_settingchange = 0x001A
    smto_abortifhung = 0x0002
    result = ctypes.c_size_t(0)
    rc = ctypes.windll.user32.SendMessageTimeoutW(
        hwnd_broadcast,
        wm_settingchange,
        0,
        "Environment",
        smto_abortifhung,
        5000,
        ctypes.byref(result),
    )
    return bool(rc)


def read_reg_path(reg_key: str) -> tuple[bool, str, int]:
    """Return (existed, raw_value, value_type) for Path under HKCU\\<reg_key>."""
    if os.name != "nt" or winreg is None:
        raise WinInstallError("Windows registry operations require Windows Python", code=3)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key, 0, winreg.KEY_READ) as key:
            val, val_type = winreg.QueryValueEx(key, "Path")
            if not isinstance(val, str):
                raise WinInstallError(f"unexpected non-string Path value in HKCU\\{reg_key}", code=2)
            return True, val, int(val_type)
    except FileNotFoundError:
        return False, "", int(winreg.REG_EXPAND_SZ)


def ensure_reg_path_entry(reg_key: str, folder: Path) -> tuple[bool, bool, int]:
    """Ensure folder is on HKCU\\<reg_key>\\Path once, preserving raw delimiters, % vars and kind.

    Returns (added_now, existed_before, original_kind).
    """
    if os.name != "nt" or winreg is None:
        raise WinInstallError("Windows registry operations require Windows Python", code=3)
    folder_str = str(folder.resolve())
    target_norm = _norm_path_entry(folder_str, expand_env=False)
    existed, raw_val, val_type = read_reg_path(reg_key)
    expand_existing = val_type == int(winreg.REG_EXPAND_SZ)
    segments = raw_val.split(";") if raw_val else []
    if any(seg.strip() and _norm_path_entry(seg, expand_env=expand_existing) == target_norm for seg in segments):
        return False, existed, val_type
    if not raw_val:
        new_val = folder_str
    else:
        # Always append a ';' separator so a pre-existing trailing ';' (empty final segment)
        # survives install -> remove verbatim.
        new_val = raw_val + ";" + folder_str
    write_kind = val_type if existed else int(winreg.REG_EXPAND_SZ)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, reg_key, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, write_kind, new_val)
    if not broadcast_environment_change():
        raise WinInstallError("WM_SETTINGCHANGE environment broadcast failed", code=3)
    return True, existed, val_type


def remove_reg_path_entry(reg_key: str, folder: Path, *, path_had_value: bool) -> bool:
    """Surgically remove ONE matching folder entry from HKCU\\<reg_key>\\Path, preserving raw delimiters and kind."""
    if os.name != "nt" or winreg is None:
        raise WinInstallError("Windows registry operations require Windows Python", code=3)
    folder_str = str(folder.resolve())
    target_norm = _norm_path_entry(folder_str, expand_env=False)
    existed, raw_val, val_type = read_reg_path(reg_key)
    if not existed:
        return False
    segments = raw_val.split(";")
    removed_idx: int | None = None
    # Remove ONLY an exact literal entry written by the installer; never delete a user-owned %...% spelling.
    for idx, seg in enumerate(segments):
        if seg.strip() and _norm_path_entry(seg, expand_env=False) == target_norm:
            removed_idx = idx
            break
    if removed_idx is None:
        return False
    remaining = segments[:removed_idx] + segments[removed_idx + 1 :]
    new_val = ";".join(remaining)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key, 0, winreg.KEY_SET_VALUE) as key:
        if not new_val and not path_had_value:
            winreg.DeleteValue(key, "Path")
        else:
            winreg.SetValueEx(key, "Path", 0, val_type, new_val)
    if not broadcast_environment_change():
        raise WinInstallError("WM_SETTINGCHANGE environment broadcast failed", code=3)
    return True


def read_win_manifest(win_to: Path) -> dict[str, Any] | None:
    mp = win_to / WIN_MANIFEST_NAME
    if _is_reparse_or_symlink(mp):
        raise WinInstallError(f"refusing symlink manifest: {mp}", code=2)
    if not mp.exists():
        return None
    if not mp.is_file():
        raise WinInstallError(f"refusing non-file manifest: {mp}", code=2)
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WinInstallError(f"corrupt Windows manifest {mp}: {exc}", code=2) from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("current"), dict):
        raise WinInstallError(f"unrecognized Windows manifest {mp}", code=2)
    return data


def _manifest_known_exe_shas(manifest: dict[str, Any] | None) -> set[str]:
    shas: set[str] = set()
    if not isinstance(manifest, dict):
        return shas
    for key in ("current", "previous"):
        entry = manifest.get(key)
        if isinstance(entry, dict) and isinstance(entry.get("helio_exe_sha256"), str):
            shas.add(entry["helio_exe_sha256"])
    return shas


def _effective_win_path_dirs(reg_key: str) -> list[str]:
    if os.name != "nt" or winreg is None:
        return []
    dirs: list[str] = []
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
            0,
            winreg.KEY_READ,
        ) as key:
            sys_val, sys_kind = winreg.QueryValueEx(key, "Path")
            if isinstance(sys_val, str):
                if int(sys_kind) == int(winreg.REG_EXPAND_SZ):
                    sys_val = os.path.expandvars(sys_val)
                dirs.extend(s.strip() for s in sys_val.split(";") if s.strip())
    except OSError:
        pass
    _, usr_val, usr_kind = read_reg_path(reg_key)
    if usr_val:
        if usr_kind == int(winreg.REG_EXPAND_SZ):
            usr_val = os.path.expandvars(usr_val)
        dirs.extend(s.strip() for s in usr_val.split(";") if s.strip())
    return dirs


def _find_winning_helio(reg_key: str, win_to: Path) -> Path | None:
    """Return the first `helio` command resolved via Windows effective PATH (system + HKCU\\<reg_key>) and PATHEXT."""
    dirs = _effective_win_path_dirs(reg_key)
    if not dirs:
        return None
    pathext = [e.strip().lower() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e.strip()]
    for d in dirs:
        dp = Path(d)
        if not dp.is_dir():
            continue
        for ext in pathext:
            cand = dp / f"helio{ext}"
            if cand.is_file():
                return cand.resolve()
    return None


def _find_winning_helio_sh(reg_key: str, win_to: Path) -> Path | None:
    """Return the first `helio` Git Bash finds via Windows effective PATH: in each folder the name itself, then helio.exe.

    Resolves the parent directory (so a directory junction to `<win_to>` matches) while preserving the leaf
    (so a file symlink in a different directory is detected as shadowing).
    """
    for d in _effective_win_path_dirs(reg_key):
        dp = Path(d)
        if not dp.is_dir():
            continue
        for name in (WIN_SH_NAME, WIN_EXE_NAME):
            cand = dp / name
            if cand.is_file():
                return cand.parent.resolve() / cand.name
    return None


def _same_path(a: Path | str, b: Path | str) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def _shadowings(entry: dict[str, Any], reg_key: str, dest: Path) -> list[dict[str, str]]:
    """What stands before this install's `helio` for cmd.exe and PowerShell, and for Git Bash."""
    out: list[dict[str, str]] = []
    command = _entry_command(entry)
    target = (dest / command).resolve()
    winner = _find_winning_helio(reg_key, dest)
    if winner is None:
        out.append({"target": str(target), "by": f"none ({Path(command).suffix.upper()} missing from PATHEXT)"})
    elif not _same_path(winner, target):
        out.append({"target": str(target), "by": str(winner)})
    files = _entry_files(entry)
    sh_name = WIN_SH_NAME if WIN_SH_NAME in files else WIN_EXE_NAME if WIN_EXE_NAME in files else None
    winner_sh = _find_winning_helio_sh(reg_key, dest)
    if sh_name and winner_sh is not None:
        sh_target = dest.resolve() / sh_name
        item = {"target": str(sh_target), "by": str(winner_sh)}
        if not _same_path(winner_sh, sh_target) and item not in out:
            out.append(item)
    return out


def _annotate_shadowing(manifest: dict[str, Any], reg_key: str, dest: Path) -> dict[str, Any]:
    out = dict(manifest)
    shadowings = _shadowings(manifest["current"], reg_key, dest)
    if shadowings:
        out["shadowings"] = shadowings
        out["shadowed_by"] = shadowings[0]["by"]
        out["shadowed_target"] = shadowings[0]["target"]
    return out


_WIN_UNREACHABLE_SHARE_ERRORS = frozenset({
    2,     # ERROR_FILE_NOT_FOUND
    3,     # ERROR_PATH_NOT_FOUND
    53,    # ERROR_BAD_NETPATH
    64,    # ERROR_NETNAME_DELETED
    67,    # ERROR_BAD_NET_NAME
    1203,  # ERROR_NO_NET_OR_BAD_PATH
    1222,  # ERROR_NO_NETWORK
    1231,  # ERROR_NETWORK_UNREACHABLE
})


def _wsl_share_reachable(store_path: str) -> bool:
    """Return True if a WSL UNC store_path's distro share is reachable on Windows (false only on unreachable-share WinErrors)."""
    distro = _extract_wsl_distro(store_path)
    if not distro:
        return True
    norm_s = store_path.replace("/", "\\")
    prefix = "\\\\wsl.localhost\\" if norm_s.lower().startswith("\\\\wsl.localhost\\") else "\\\\wsl$\\"
    try:
        return stat.S_ISDIR(os.stat(prefix + distro).st_mode)
    except PermissionError:
        raise
    except OSError as exc:
        if getattr(exc, "winerror", None) in _WIN_UNREACHABLE_SHARE_ERRORS or exc.errno == errno.ENOENT:
            return False
        raise


def _store_needs_init(store_path: str) -> bool:
    """Return True if store_path is reachable on Windows and lacks an initialized messages/ directory."""
    if os.name != "nt":
        return False
    if not _wsl_share_reachable(store_path):
        return False
    try:
        return not stat.S_ISDIR(os.stat(str(Path(store_path) / "messages")).st_mode)
    except FileNotFoundError:
        return True


def _verify_win_ownership(
    win_to: Path, manifest: dict[str, Any] | None, *, require_live: bool = False, rewrites_store: bool = False
) -> None:
    """Refuse a file the manifest does not name or does not match. rewrites_store: helio.store may be missing, since
    the manifest holds all it said and the caller writes it again."""
    for name in (*WIN_LIVE_FILES, WIN_MANIFEST_NAME, WIN_JOURNAL_NAME):
        if "/" not in name:
            _check_regular_or_absent(win_to / name)
    bin_dir = win_to / WIN_BIN_SUBDIR
    if _is_reparse_or_symlink(bin_dir):
        raise WinInstallError(f"refusing symlink bin directory: {bin_dir}", code=2)
    if bin_dir.exists() and not bin_dir.is_dir():
        raise WinInstallError(f"refusing non-directory bin path: {bin_dir}", code=2)
    for name in (WIN_EXE_NAME, WIN_OLD_EXE_NAME):
        _check_regular_or_absent(bin_dir / name)

    if manifest is None:
        for rel in WIN_OWN_FILES:
            if (win_to / rel).exists():
                raise WinInstallError(f"refusing unowned file at {win_to / rel} (no {WIN_MANIFEST_NAME})", code=2)
        return

    files = _entry_files(manifest["current"])
    for rel in WIN_LIVE_FILES:
        p = win_to / rel
        if not p.exists():
            if require_live and rel in files and not (rewrites_store and rel == WIN_STORE_NAME):
                raise WinInstallError(f"missing live file {p}", code=2)
        elif rel not in files:
            raise WinInstallError(f"refusing unowned file at {p}: {WIN_MANIFEST_NAME} does not name it", code=2)
        elif sha256_file(p) != files[rel]:
            hint = ": delete it and install again to have it written anew" if rel == WIN_STORE_NAME else ""
            raise WinInstallError(f"refusing modified or unowned file at {p}{hint}", code=2)

    prev = manifest.get("previous")
    old_p = bin_dir / WIN_OLD_EXE_NAME
    if old_p.exists():
        if not isinstance(prev, dict):
            raise WinInstallError(f"refusing unexpected backup {old_p} with no previous generation recorded", code=2)
        if sha256_file(old_p) != prev.get("helio_exe_sha256"):
            raise WinInstallError(f"refusing modified or unowned backup at {old_p}", code=2)

    for ret_name, ret_sha in _normalize_retired_map(manifest.get("retired")).items():
        ret_p = bin_dir / ret_name
        if _is_reparse_or_symlink(ret_p):
            raise WinInstallError(f"refusing symlink at tracked retired path {ret_p}", code=2)
        if ret_p.exists():
            if not ret_p.is_file() or sha256_file(ret_p) != ret_sha:
                raise WinInstallError(f"refusing externally modified retired file {ret_p}", code=2)


def _normalize_retired_map(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(k, str) and WIN_RETIRED_RE.fullmatch(k) and isinstance(v, str) and len(v) == 64:
                out[k] = v
    return out


WIN_CACHE_SUBDIR = "cache"
WIN_CACHE_RE = re.compile(r"helio-[0-9a-f]{32}\.cache(?:\.[0-9]+\.part)?")


def _drop_cache(dest: Path) -> None:
    """Delete the copies of messages helio.exe keeps beside itself for a store on a network path (engine/cache.c), and
    nothing else: the folder goes only when it is left empty."""
    folder = dest / WIN_CACHE_SUBDIR
    if _is_reparse_or_symlink(folder) or not folder.is_dir():
        return
    held = []
    for p in sorted(folder.iterdir()):
        if WIN_CACHE_RE.fullmatch(p.name) and not _is_reparse_or_symlink(p) and p.is_file():
            try:
                _patiently(p.unlink)
            except FileNotFoundError:
                continue
            except OSError:
                held.append(p.name)
    if held:
        raise WinInstallError(
            f"copies of messages are still in use in {folder}: {', '.join(held)}; rerun --windows --remove after the program that holds them exits",
            code=3,
        )
    with contextlib.suppress(OSError):  # something of another program is in it
        folder.rmdir()


def _sweep_retired_exes(bin_dir: Path, retired_map: dict[str, str]) -> dict[str, str]:
    remaining: dict[str, str] = {}
    if not bin_dir.is_dir():
        return remaining
    for name, exp_sha in retired_map.items():
        if not isinstance(name, str) or not WIN_RETIRED_RE.fullmatch(name):
            continue
        p = bin_dir / name
        if _is_reparse_or_symlink(p):
            raise WinInstallError(f"refusing symlink at tracked retired path {p}", code=2)
        if not p.exists():
            continue
        if not p.is_file() or sha256_file(p) != exp_sha:
            raise WinInstallError(f"refusing externally modified retired file {p}", code=2)
        try:
            p.unlink()
        except OSError as exc:
            if getattr(exc, "winerror", None) in (5, 32) or isinstance(exc, PermissionError):
                remaining[name] = exp_sha
            else:
                raise
    return remaining


def _busy(exc: OSError) -> bool:
    return getattr(exc, "winerror", None) in (5, 32) or isinstance(exc, PermissionError)


def _replace_win_exe(staged: Path, target: Path, tx_id: str, *, retired_dir: Path, suffix: str = "") -> str | None:
    """Replace target with staged. If target is busy on Windows, rename it into retired_dir as a tracked .retired file."""
    try:
        os.replace(staged, target)
        return None
    except OSError as exc:
        if not _busy(exc):
            raise
        retired = retired_dir / f".{target.name}.{tx_id}{suffix}.retired"
        try:
            os.replace(target, retired)
        except OSError as ren_exc:
            if _busy(ren_exc):
                raise WinBusyExecutableError(target) from ren_exc
            raise
        try:
            os.replace(staged, target)
        except OSError as pub_exc:
            with contextlib.suppress(OSError):
                os.replace(retired, target)
            if _busy(pub_exc):
                raise WinBusyExecutableError(target) from pub_exc
            raise
        return retired.name


def _patiently(action: Callable[[], Any], *, tries: int = 40, pause: float = 0.05) -> None:
    """Run action again while another program has the file open: a `helio` reads helio.store for a moment."""
    for left in range(tries - 1, -1, -1):
        try:
            action()
            return
        except OSError as exc:
            if not left or not _busy(exc):
                raise
            time.sleep(pause)


def _write_text_file(path: Path, data: bytes) -> None:
    """Publish a launcher or store file, leaving one that holds those bytes already as it is."""
    if path.is_file() and path.read_bytes() == data:
        return
    _patiently(lambda: _write_bytes_atomic(path, data))


def _drop_file(win_to: Path, rel: str, tx_id: str, *, suffix: str = "") -> str | None:
    """Remove a file of the installer's. A program that is running is renamed into bin as a tracked .retired file."""
    p = win_to / rel
    if rel not in WIN_PROGRAMS:
        _patiently(p.unlink)
        return None
    try:
        p.unlink()
        return None
    except OSError as exc:
        if not _busy(exc):
            raise
    retired = win_to / WIN_BIN_SUBDIR / f".{p.name}.{tx_id}{suffix}.retired"
    try:
        os.replace(p, retired)
    except OSError as exc:
        if _busy(exc):
            raise WinBusyExecutableError(p) from exc
        raise
    return retired.name


def _temp_rel(rel: str, tx_id: str, kind: str) -> str:
    folder, _, name = rel.rpartition("/")
    return f"{folder}/.{name}.{tx_id}.{kind}" if folder else f".{name}.{tx_id}.{kind}"


def _win_temps(tx_id: str) -> list[str]:
    return [_temp_rel(rel, tx_id, kind) for rel in WIN_OWN_FILES for kind in ("rec", "stage", "restore")]


def _is_valid_win_temp(rel: str, tx_id: str) -> bool:
    return isinstance(rel, str) and rel in _win_temps(tx_id)


def _cleanup_win_temps(win_to: Path, temp_files: list[str], tx_id: str) -> None:
    for rel in temp_files:
        if not _is_valid_win_temp(rel, tx_id):
            continue
        p = win_to / rel
        if _is_reparse_or_symlink(p):
            continue
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def _validate_win_journal(journal: Any, win_to: Path, reg_key: str) -> dict[str, Any]:
    if not isinstance(journal, dict):
        raise WinInstallError("corrupt Windows install journal: not an object", code=2)
    if journal.get("schema_version") != 2:
        raise WinInstallError("unrecognized Windows install journal schema", code=2)
    if journal.get("op") not in ("install", "back", "remove"):
        raise WinInstallError("invalid Windows install journal op", code=2)
    if journal.get("phase") not in ("staging", "publishing"):
        raise WinInstallError("invalid Windows install journal phase", code=2)
    tx_id = journal.get("tx_id")
    if not isinstance(tx_id, str) or not TX_ID_RE.fullmatch(tx_id):
        raise WinInstallError("invalid Windows install journal tx_id", code=2)
    if Path(str(journal.get("win_to", ""))).resolve() != win_to.resolve():
        raise WinInstallError("Windows install journal target mismatch", code=2)
    if str(journal.get("reg_key", "")).lower() != reg_key.lower():
        raise WinInstallError("Windows install journal registry key mismatch", code=2)
    temp_files = journal.get("temp_files", [])
    if not isinstance(temp_files, list) or any(not _is_valid_win_temp(t, tx_id) for t in temp_files):
        raise WinInstallError("Windows install journal temp_files contains invalid entries", code=2)
    if journal.get("phase") == "staging":
        return journal
    expected = journal.get("expected_hashes", {})
    if not isinstance(expected, dict) or any(k not in WIN_ALLOWED_EXPECTED_KEYS for k in expected):
        raise WinInstallError("Windows install journal expected_hashes contains disallowed paths", code=2)
    saved = journal.get("saved_files", {})
    if not isinstance(saved, dict) or any(k not in WIN_ALLOWED_SAVED_KEYS for k in saved):
        raise WinInstallError("Windows install journal saved_files contains disallowed paths", code=2)
    for meta in saved.values():
        if not isinstance(meta, dict):
            raise WinInstallError("Windows install journal saved_files entry is invalid", code=2)
        rec_name = meta.get("rec_name")
        if rec_name is not None and not _is_valid_win_temp(rec_name, tx_id):
            raise WinInstallError(f"Windows install journal rec_name is invalid: {rec_name}", code=2)
    retired = journal.get("retired", {})
    if not isinstance(retired, dict) or any(
        not isinstance(k, str) or not WIN_RETIRED_RE.fullmatch(k) or not isinstance(v, str) or len(v) != 64
        for k, v in retired.items()
    ):
        raise WinInstallError("Windows install journal retired map contains invalid entries", code=2)
    return journal


def _desired_win_hashes(desired: dict[str, Any] | None) -> dict[str, str | None]:
    if not isinstance(desired, dict):
        return {}
    files = _entry_files(desired.get("current") or {})
    out: dict[str, str | None] = {rel: files.get(rel) for rel in WIN_LIVE_FILES}
    out[WIN_OLD_EXE] = (desired.get("previous") or {}).get("helio_exe_sha256")
    return out


def _manifests_recovery_match(
    current: dict[str, Any],
    prev: dict[str, Any] | None,
    journal_retired: dict[str, str | None],
    desired: dict[str, Any] | None = None,
) -> bool:
    if not isinstance(prev, dict):
        return False
    cur_core = {k: v for k, v in current.items() if k != "retired"}
    prev_core = {k: v for k, v in prev.items() if k != "retired"}
    if cur_core != prev_core:
        return False
    prev_retired = _normalize_retired_map(prev.get("retired"))
    desired_shas = {h for h in _desired_win_hashes(desired).values() if h}
    prev_shas = _manifest_known_exe_shas(prev)
    cur_retired = _normalize_retired_map(current.get("retired"))
    for k, v in cur_retired.items():
        if k in prev_retired and (prev_retired[k] == v or (prev_retired[k] is None and v in prev_shas)):
            continue
        if k in journal_retired and (journal_retired[k] == v or v in desired_shas):
            continue
        return False
    return True


def recover_win_if_needed(win_to: Path, reg_key: str) -> bool:
    """Recover an interrupted Windows install, rollback, or removal journal."""
    if _is_reparse_or_symlink(win_to):
        raise WinInstallError(f"refusing symlink or junction destination during recovery: {win_to}", code=2)
    bin_dir = win_to / WIN_BIN_SUBDIR
    if _is_reparse_or_symlink(bin_dir):
        raise WinInstallError(f"refusing symlink or junction bin directory during recovery: {bin_dir}", code=2)
    if bin_dir.exists() and not bin_dir.is_dir():
        raise WinInstallError(f"refusing non-directory bin path during recovery: {bin_dir}", code=2)
    jp = win_to / WIN_JOURNAL_NAME
    if _is_reparse_or_symlink(jp):
        raise WinInstallError(f"refusing symlink journal: {jp}", code=2)
    if not jp.exists():
        return False
    try:
        raw = json.loads(jp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WinInstallError(f"corrupt Windows install journal {jp}: {exc}", code=2) from exc
    journal = _validate_win_journal(raw, win_to, reg_key)
    tx_id: str = journal["tx_id"]
    op: str = journal["op"]
    phase: str = journal["phase"]
    temp_files: list[str] = journal.get("temp_files", [])

    if phase == "staging":
        _cleanup_win_temps(win_to, temp_files, tx_id)
        jp.unlink()
        return True

    if op == "remove":
        expected: dict[str, str] = journal.get("expected_hashes", {})
        for rel, exp_hash in expected.items():
            p = win_to / rel
            if p.exists():
                _check_regular_or_absent(p)
                if sha256_file(p) != exp_hash:
                    raise WinInstallError(f"remove recovery refusing modified file {p}", code=2)
        if journal.get("path_added"):
            remove_reg_path_entry(reg_key, win_to, path_had_value=bool(journal.get("path_had_value", True)))
        for rel in expected:
            p = win_to / rel
            if p.exists():
                p.unlink()
        still_busy = _sweep_retired_exes(win_to / WIN_BIN_SUBDIR, _normalize_retired_map(journal.get("retired")))
        if still_busy:
            journal["retired"] = still_busy
            _write_json_atomic(jp, journal)
            raise WinInstallError(
                f"remove recovery paused: retired executable(s) still in use: {', '.join(sorted(still_busy))}",
                code=3,
            )
        _drop_cache(win_to)
        jp.unlink()
        _prune_empty_win_dirs(win_to)
        return True

    desired = journal.get("desired_manifest")
    prev_manifest = journal.get("previous_manifest")
    current_manifest = read_win_manifest(win_to)

    if desired is not None and current_manifest == desired:
        if desired.get("path_added"):
            ensure_reg_path_entry(reg_key, win_to)
        _cleanup_win_temps(win_to, temp_files, tx_id)
        jp.unlink()
        return True

    if journal.get("had_manifest") and current_manifest is None:
        raise WinInstallError(f"recovery refusing journal claiming had_manifest=True when {WIN_MANIFEST_NAME} is absent", code=2)
    if (
        current_manifest is not None
        and current_manifest != prev_manifest
        and current_manifest != desired
        and not _manifests_recovery_match(current_manifest, prev_manifest, _normalize_retired_map(journal.get("retired")), desired)
    ):
        raise WinInstallError(f"recovery refusing externally modified {WIN_MANIFEST_NAME}", code=2)

    saved: dict[str, dict[str, Any]] = journal.get("saved_files", {})
    desired_hashes = _desired_win_hashes(desired)

    # Verify live files before rolling back so externally created/edited files are never overwritten or deleted.
    for rel, meta in saved.items():
        target = win_to / rel
        if not target.exists() and not _is_reparse_or_symlink(target):
            continue
        _check_regular_or_absent(target)
        actual = sha256_file(target)
        allowed = {h for h in (meta.get("sha256"), desired_hashes.get(rel)) if h}
        if rel == WIN_STORE_NAME:  # on the way it says the store of the one generation or of the other
            allowed |= {hashlib.sha256(line).hexdigest() for line in (_store_line(prev_manifest), _store_line(desired)) if line}
        if actual not in allowed:
            raise WinInstallError(f"recovery refusing externally created or modified file at {target}", code=2)

    extra_retired: dict[str, str] = _normalize_retired_map(journal.get("retired"))
    retired_dir = win_to / WIN_BIN_SUBDIR

    def note_retirement(target: Path, sha: str) -> None:
        """Say in the journal what a busy program will be renamed to, before it is."""
        name = f".{target.name}.{tx_id}.rec.retired"
        if extra_retired.get(name) != sha:
            extra_retired[name] = sha
            journal["retired"] = dict(extra_retired)
            _write_json_atomic(jp, journal)

    def restore(rel: str, meta: dict[str, Any]) -> None:
        target = win_to / rel
        rec_path = win_to / meta["rec_name"]
        exp_sha = meta["sha256"]
        if target.exists() and sha256_file(target) == exp_sha:
            return
        if not rec_path.is_file() or sha256_file(rec_path) != exp_sha:
            raise WinInstallError(f"recovery failed: cannot restore {target} from snapshot", code=3)
        if rel in WIN_PROGRAMS and target.exists():
            note_retirement(target, sha256_file(target))
        restore_tmp = win_to / _temp_rel(rel, tx_id, "restore")
        if restore_tmp.exists():
            restore_tmp.unlink()
        _copy_to_staged(rec_path, restore_tmp)
        if rel in WIN_PROGRAMS:
            _replace_win_exe(restore_tmp, target, tx_id, retired_dir=retired_dir, suffix=".rec")
        else:
            _patiently(lambda: os.replace(restore_tmp, target))

    # Every caller changes store together, as in _publish_generation: where the launchers come back, helio.store says
    # their store before they do; where they go, it says theirs until they are gone, and is restored last.
    launchers_return = bool(saved.get(WIN_CMD_NAME, {}).get("existed"))
    program_there = (win_to / WIN_EXE_NAME).exists()
    line = _store_line(prev_manifest) if launchers_return and program_there else None
    if not launchers_return and not program_there and (win_to / WIN_CMD_NAME).exists():
        line = _store_line(desired)
    if line and WIN_STORE_NAME in saved:
        _write_text_file(win_to / WIN_STORE_NAME, line)
    existed = {rel: meta for rel, meta in saved.items() if meta.get("existed")}
    for rel in (*WIN_PROGRAMS, WIN_CMD_NAME, WIN_SH_NAME):  # a launcher comes after the program it starts, and goes before it
        if rel in existed:
            restore(rel, existed[rel])
    for rel in WIN_OWN_FILES:
        target = win_to / rel
        if rel in saved and rel not in existed and target.exists():
            if rel in WIN_PROGRAMS:
                note_retirement(target, sha256_file(target))
            _drop_file(win_to, rel, tx_id, suffix=".rec")
    if WIN_STORE_NAME in existed:
        restore(WIN_STORE_NAME, existed[WIN_STORE_NAME])

    if journal.get("path_added_this_tx"):
        remove_reg_path_entry(reg_key, win_to, path_had_value=bool(journal.get("path_had_value", True)))

    if journal.get("had_manifest") and isinstance(prev_manifest, dict):
        restored_manifest = dict(prev_manifest)
        merged_retired = dict(extra_retired)
        merged_retired.update(_normalize_retired_map(restored_manifest.get("retired")))
        if isinstance(current_manifest, dict) and current_manifest != desired:
            for rk, rv in _normalize_retired_map(current_manifest.get("retired")).items():
                if rv is not None:
                    merged_retired[rk] = rv
        restored_manifest["retired"] = _sweep_retired_exes(win_to / WIN_BIN_SUBDIR, merged_retired)
        _write_json_atomic(win_to / WIN_MANIFEST_NAME, restored_manifest)
    else:
        _sweep_retired_exes(win_to / WIN_BIN_SUBDIR, extra_retired)
        mp = win_to / WIN_MANIFEST_NAME
        if mp.exists():
            mp.unlink()

    _cleanup_win_temps(win_to, temp_files, tx_id)
    jp.unlink()
    return True


def _prune_empty_win_dirs(win_to: Path) -> None:
    bin_dir = win_to / WIN_BIN_SUBDIR
    if bin_dir.is_dir():
        with contextlib.suppress(OSError):
            if not any(bin_dir.iterdir()):
                bin_dir.rmdir()
    if win_to.is_dir():
        with contextlib.suppress(OSError):
            if not any(win_to.iterdir()):
                win_to.rmdir()


def _handle_win_failure(exc: BaseException, win_to: Path, reg_key: str) -> None:
    if getattr(exc, "_leave_journal_for_test", False):
        raise exc
    try:
        recover_win_if_needed(win_to, reg_key)
    except (WinInstallError, OSError) as rec_exc:
        raise WinInstallError(
            f"Windows operation failed ({exc}) and recovery could not finish ({rec_exc}); "
            f"pending recovery recorded in {win_to / WIN_JOURNAL_NAME}",
            code=3,
        ) from exc
    if isinstance(exc, OSError):
        raise WinInstallError(f"Windows filesystem error ({exc.strerror or exc}): {exc.filename or win_to}", code=3) from exc
    raise exc


def _check_win_phase_marker(dest: Path, phase_tx_id: str | None, *, require_active: bool = False) -> None:
    mp = dest / WIN_PHASE_MARKER_NAME
    if not mp.exists() and not _is_reparse_or_symlink(mp):
        if require_active and phase_tx_id is not None:
            raise WinInstallError(
                f"refusing Windows phase operation: active phase marker for {phase_tx_id} is missing on {dest}",
                code=3,
            )
        return
    if _is_reparse_or_symlink(mp):
        raise WinInstallError(f"refusing symlink phase marker at {mp}", code=2)
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WinInstallError(f"refusing invalid or foreign Windows phase marker at {mp}: {exc}", code=2) from exc
    except OSError as exc:
        raise WinInstallError(f"cannot read Windows phase marker at {mp}: {exc}", code=3) from exc
    if not isinstance(data, dict) or data.get("managed_by") != "heliograph-phase-installer":
        raise WinInstallError(f"refusing unowned phase marker at {mp}", code=2)
    if phase_tx_id is None or data.get("tx_id") != phase_tx_id:
        raise WinInstallError(
            f"refusing Windows operation while phase transaction {data.get('tx_id', '?')} is active on {dest}",
            code=3,
        )


def read_win_phase_marker_tx(dest: Path) -> str | None:
    """Return active phase tx_id on dest if a valid managed marker exists, else None."""
    mp = dest / WIN_PHASE_MARKER_NAME
    if not mp.exists() or _is_reparse_or_symlink(mp):
        return None
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if isinstance(data, dict) and data.get("managed_by") == "heliograph-phase-installer" and isinstance(data.get("tx_id"), str):
        return data["tx_id"]
    return None


def win_phase_begin(*, win_to: Path | None, reg_key: str, tx_id: str, phase: int, commit: str) -> Path:
    """Acquire exclusive phase ownership on a Windows destination."""
    dest = (win_to or default_win_to_dir()).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        _check_win_phase_marker(dest, tx_id, require_active=False)
        _write_json_atomic(
            dest / WIN_PHASE_MARKER_NAME,
            {
                "managed_by": "heliograph-phase-installer",
                "tx_id": tx_id,
                "phase": phase,
                "commit": commit,
                "reg_key": reg_key,
            },
        )
    return dest


def _sweep_win_phase_temps(dest: Path, tx_id: str) -> None:
    """Remove only this transaction's atomic-writer `.helio.exe.old.tx-<tx_id>.<12hex>.tmp` files."""
    if not tx_id or not re.fullmatch(r"[0-9a-f]{12}", tx_id):
        return
    bin_dir = dest / WIN_BIN_SUBDIR
    if not bin_dir.is_dir() or _is_reparse_or_symlink(bin_dir):
        return
    pat = re.compile(rf"^\.helio\.exe\.old\.tx-{re.escape(tx_id)}\.[0-9a-f]{{12}}\.tmp$")
    for p in bin_dir.iterdir():
        if pat.fullmatch(p.name) and p.is_file() and not _is_reparse_or_symlink(p):
            p.unlink()


def win_phase_end(*, win_to: Path | None, tx_id: str) -> None:
    """Release phase ownership on a Windows destination if owned by tx_id."""
    dest = (win_to or default_win_to_dir()).resolve()
    mp = dest / WIN_PHASE_MARKER_NAME
    if not dest.is_dir() or not mp.exists():
        return
    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        if not mp.exists() or _is_reparse_or_symlink(mp):
            return
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WinInstallError(f"cannot read Windows phase marker at {mp}: {exc}", code=3) from exc
        if isinstance(data, dict) and data.get("managed_by") == "heliograph-phase-installer" and data.get("tx_id") == tx_id:
            _sweep_win_phase_temps(dest, tx_id)
            try:
                mp.unlink()
            except OSError as exc:
                raise WinInstallError(f"cannot remove Windows phase marker at {mp}: {exc}", code=3) from exc


def win_recover(*, win_to: Path | None = None, reg_key: str = DEFAULT_REG_KEY, phase_tx_id: str | None = None) -> bool:
    """Acquire destination & registry locks and recover any pending inner Windows install/back/remove journal."""
    dest = (win_to or default_win_to_dir()).resolve()
    if not dest.is_dir():
        return False
    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        if phase_tx_id is not None:
            _check_win_phase_marker(dest, phase_tx_id, require_active=True)
        with acquire_win_lock(_reg_lock_path(reg_key), blocking=True):
            return recover_win_if_needed(dest, reg_key)


def _win_phase_marker_data(dest: Path, tx_id: str) -> dict[str, Any]:
    """Read and validate .phase-active.json owned by tx_id under the destination lock."""
    _check_win_phase_marker(dest, tx_id, require_active=True)
    mp = dest / WIN_PHASE_MARKER_NAME
    return json.loads(mp.read_text(encoding="utf-8"))


def win_phase_snapshot_prev(*, win_to: Path | None, tx_id: str) -> bytes | None:
    """Read-only capture of bin\\helio.exe.old bytes under the Windows destination lock; creates no files in win_to."""
    dest = (win_to or default_win_to_dir()).resolve()
    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        _win_phase_marker_data(dest, tx_id)
        old_exe = dest / WIN_BIN_SUBDIR / WIN_OLD_EXE_NAME
        if not old_exe.is_file() or _is_reparse_or_symlink(old_exe):
            return None
        return old_exe.read_bytes()


def win_phase_restore_prev(
    *,
    win_to: Path | None,
    tx_id: str,
    pre_previous: dict[str, Any] | None,
    restore_bytes: bytes | None = None,
) -> None:
    """Restore or clear bin\\helio.exe.old and installed.win.json['previous'] from verified in-memory backup bytes."""
    dest = (win_to or default_win_to_dir()).resolve()
    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        _win_phase_marker_data(dest, tx_id)
        old_exe = dest / WIN_BIN_SUBDIR / WIN_OLD_EXE_NAME
        manifest = read_win_manifest(dest)
        if not isinstance(manifest, dict):
            raise WinInstallError(f"missing Windows manifest at {dest} when restoring previous generation", code=3)
        if pre_previous is None:
            # First upgrade (B was sole generation -> failed C): remove failed C backup and clear `previous`!
            if old_exe.exists() and not _is_reparse_or_symlink(old_exe):
                old_exe.unlink()
            manifest["previous"] = None
            _write_json_atomic(dest / WIN_MANIFEST_NAME, manifest)
            return
        if restore_bytes is None:
            raise WinInstallError("missing verified previous-generation backup bytes for Windows restore", code=3)
        expected_sha = str(pre_previous.get("helio_exe_sha256") or "")
        if expected_sha and hashlib.sha256(restore_bytes).hexdigest() != expected_sha:
            raise WinInstallError("previous-generation backup hash mismatch for Windows restore", code=3)
        _write_bytes_atomic(old_exe, restore_bytes, tx_id=tx_id)
        _sweep_win_phase_temps(dest, tx_id)
        manifest["previous"] = pre_previous
        _write_json_atomic(dest / WIN_MANIFEST_NAME, manifest)


def _snapshot_files(dest: Path, tx_id: str) -> dict[str, dict[str, Any]]:
    """Copy every file of the installer's that exists beside itself, for the journal to restore from."""
    saved: dict[str, dict[str, Any]] = {}
    for rel in WIN_OWN_FILES:
        if (dest / rel).exists():
            rec_rel = _temp_rel(rel, tx_id, "rec")
            _copy_to_staged(dest / rel, dest / rec_rel)
            saved[rel] = {"existed": True, "rec_name": rec_rel, "sha256": sha256_file(dest / rec_rel)}
        else:
            saved[rel] = {"existed": False, "rec_name": None, "sha256": None}
    return saved


def _as_previous(entry: dict[str, Any], dest: Path, saved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The live generation as the manifest keeps it for --back, with the text of each file that is not the program."""
    out = {
        "commit": entry["commit"],
        "dirty": bool(entry.get("dirty", False)),
        "installed_at": entry.get("installed_at"),
        "helio_exe_sha256": entry["helio_exe_sha256"],
        "store": entry["store"],
    }
    for rel, sha in _entry_files(entry).items():
        key = _TEXT_KEYS.get(rel)
        if key:
            text = entry.get(f"{key}_text")
            if not isinstance(text, str) and saved[rel]["existed"]:
                text = (dest / saved[rel]["rec_name"]).read_bytes().decode("utf-8")
            out[f"{key}_sha256"], out[f"{key}_text"] = sha, text
    return out


def _publish_generation(
    dest: Path,
    stage_exe: Path,
    stage_old: Path | None,
    tx_id: str,
    saved: dict[str, dict[str, Any]],
    journal: dict[str, Any],
    on_boundary: Callable[[str], None] | None,
) -> None:
    """Put the files of journal["desired_manifest"]["current"] in place, then remove those of the other layout.

    One write of helio.store moves every caller to the new generation's store, whichever program it starts. Coming from
    the launchers, helio.store first says the store they say, helio.exe joins them and they go, and then it changes.
    Going back to them, it changes first, they join helio.exe, and that goes.
    """
    desired = journal["desired_manifest"]
    current = desired["current"]
    bin_dir = dest / WIN_BIN_SUBDIR
    files = _entry_files(current)
    program = _entry_program(current)

    def step(name: str) -> None:
        if on_boundary:
            on_boundary(name)

    def track(rel: str, retired_name: str | None) -> None:
        if retired_name:
            desired["retired"][retired_name] = saved[rel]["sha256"]
            _write_json_atomic(dest / WIN_JOURNAL_NAME, journal)

    if stage_old is not None:
        track(WIN_OLD_EXE, _replace_win_exe(stage_old, dest / WIN_OLD_EXE, tx_id, retired_dir=bin_dir))
        step("after_backup")
    def write_store(line: bytes | None) -> None:
        if line:
            _write_text_file(dest / WIN_STORE_NAME, line)

    if WIN_STORE_NAME not in files:
        write_store(_store_line(desired))
        step("after_store")
    elif not (dest / WIN_EXE_NAME).exists():
        write_store(_store_line(journal["previous_manifest"]) or _store_line(desired))
        step("after_first_store")
    track(program, _replace_win_exe(stage_exe, dest / program, tx_id, retired_dir=bin_dir))
    step("after_exe")
    for rel in (WIN_CMD_NAME, WIN_SH_NAME):
        if rel in files:
            _write_text_file(dest / rel, current[f"{_TEXT_KEYS[rel]}_text"].encode("utf-8"))
    step("after_launchers")
    for rel in WIN_LIVE_FILES:
        if rel not in files and (dest / rel).exists():
            track(rel, _drop_file(dest, rel, tx_id))
            step(f"after_drop_{rel.replace('/', '_').replace('.', '_')}")
    if WIN_STORE_NAME in files:
        write_store(_store_line(desired))
        step("after_store")


def _retirable(saved: dict[str, dict[str, Any]], tx_id: str) -> dict[str, str]:
    """The names busy programs may be renamed to, for the journal to hold before any is. Only one program is live."""
    out = {}
    for rel in WIN_PROGRAMS:
        if saved[rel]["existed"]:
            out[f".{Path(rel).name}.{tx_id}.retired"] = saved[rel]["sha256"]
    return out


def win_install(
    *,
    source_exe: Path,
    source_sha256: str | None,
    store_path: str,
    commit: str,
    dirty: bool = False,
    win_to: Path | None = None,
    reg_key: str = DEFAULT_REG_KEY,
    phase_tx_id: str | None = None,
    on_boundary: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Install helio.exe and helio.store into <win_to> and add <win_to> to HKCU\\<reg_key>\\Path."""
    if not source_exe.is_file():
        raise WinInstallError(f"source executable is missing: {source_exe}", code=3)

    store_text = render_win_store(store_path)
    store_sha = hashlib.sha256(store_text.encode("utf-8")).hexdigest()

    dest = (win_to or default_win_to_dir()).resolve()
    if any(ch in PATH_FORBIDDEN or ord(ch) < 32 for ch in str(dest)):
        raise WinInstallError(f"refusing unsafe Windows install folder path: {dest}", code=2)
    bin_dir = dest / WIN_BIN_SUBDIR
    dest.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)

    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        with acquire_win_lock(_reg_lock_path(reg_key), blocking=True):
            _check_win_phase_marker(dest, phase_tx_id, require_active=(phase_tx_id is not None))
            recover_win_if_needed(dest, reg_key)
            existing = read_win_manifest(dest)
            if existing is not None and str(existing.get("reg_key", reg_key)).lower() != reg_key.lower():
                raise WinInstallError(
                    f"destination {dest} is managed under registry key HKCU\\{existing['reg_key']}, not HKCU\\{reg_key}",
                    code=2,
                )
            _verify_win_ownership(dest, existing, require_live=existing is not None, rewrites_store=True)

            prev_retired = _normalize_retired_map(existing.get("retired")) if existing else {}
            remaining_retired = _sweep_retired_exes(bin_dir, prev_retired)

            path_existed_before, raw_path_before, path_kind_before = read_reg_path(reg_key)
            target_norm = _norm_path_entry(str(dest), expand_env=False)
            expand_existing = os.name == "nt" and winreg is not None and path_kind_before == int(winreg.REG_EXPAND_SZ)
            already_on_path = any(
                seg.strip() and _norm_path_entry(seg, expand_env=expand_existing) == target_norm
                for seg in (raw_path_before.split(";") if raw_path_before else [])
            )
            path_added_this_tx = not already_on_path

            store_file_there = (dest / WIN_STORE_NAME).exists()

            # Fast no-op check BEFORE staging or snapshotting files when nothing changed, Path is present, and store is ready.
            if existing is not None and store_file_there and not path_added_this_tx and not _store_needs_init(store_path):
                src_sha_fast = sha256_file(source_exe)
                if source_sha256 is None or src_sha_fast == source_sha256:
                    prev_cur = existing["current"]
                    fast_same = (
                        prev_cur.get("helio_exe_sha256") == src_sha_fast
                        and prev_cur.get("helio_store_sha256") == store_sha
                        and prev_cur.get("store") == store_path
                        and prev_cur.get("commit") == commit
                        and bool(prev_cur.get("dirty", False)) == dirty
                    )
                    if fast_same:
                        result_manifest = dict(existing)
                        if remaining_retired != prev_retired or not isinstance(existing.get("retired"), dict):
                            result_manifest["retired"] = dict(remaining_retired)
                            _write_json_atomic(dest / WIN_MANIFEST_NAME, result_manifest)
                        return _annotate_shadowing(result_manifest, reg_key, dest)

            tx_id = secrets.token_hex(6)
            temp_files = _win_temps(tx_id)
            staging_journal = {
                "schema_version": 2,
                "op": "install",
                "phase": "staging",
                "tx_id": tx_id,
                "win_to": str(dest),
                "reg_key": reg_key,
                "temp_files": temp_files,
            }
            try:
                _write_json_atomic(dest / WIN_JOURNAL_NAME, staging_journal)
                if on_boundary:
                    on_boundary("after_staging_journal")

                # Copy source_exe into our locked staging file FIRST, then verify PE identity & SHA-256 on the staged bytes!
                stage_exe = dest / _temp_rel(WIN_EXE_NAME, tx_id, "stage")
                _copy_to_staged(source_exe, stage_exe)
                if not _is_heliograph_pe(stage_exe):
                    raise WinInstallError(f"staged executable is not a Heliograph PE binary: {source_exe}", code=3)
                actual_sha = sha256_file(stage_exe)
                if source_sha256 is not None and actual_sha != source_sha256:
                    raise WinInstallError(
                        f"staged executable hash mismatch for {source_exe}: expected {source_sha256[:12]}, actual {actual_sha[:12]}",
                        code=3,
                    )

                # Initialize a new/empty store directory (local Windows path OR reachable WSL UNC path)
                # BEFORE modifying the live installation; refuse non-empty unrelated directories (exit 2).
                if os.name == "nt":
                    can_init = _wsl_share_reachable(store_path)
                    if can_init:
                        sp = Path(store_path)
                        if sp.exists() and not sp.is_dir():
                            raise WinInstallError(f"store path exists and is not a directory: {store_path}", code=2)
                        if not (sp / "messages").is_dir():
                            if sp.is_dir() and any(sp.iterdir()):
                                raise WinInstallError(
                                    f"refusing to initialize non-empty unrelated directory as store: {store_path}",
                                    code=2,
                                )
                            create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                            win_root = os.environ.get("SystemDrive", "C:") + "\\"
                            init_r = subprocess.run(
                                [str(stage_exe), "init", "--store", store_path],
                                cwd=win_root,
                                stdin=subprocess.DEVNULL,
                                capture_output=True,
                                text=True,
                                creationflags=create_no_window,
                                timeout=30,
                            )
                            if init_r.returncode != 0:
                                raise WinInstallError(
                                    f"failed to initialize Windows store {store_path}: {(init_r.stderr or init_r.stdout).strip()}",
                                    code=3,
                                )

                saved = _snapshot_files(dest, tx_id)

                previous_entry: dict[str, Any] | None = None
                rotate_old = False
                same_install = False
                if existing is not None:
                    prev_cur = existing["current"]
                    same_install = (
                        prev_cur.get("helio_exe_sha256") == actual_sha
                        and prev_cur.get("helio_store_sha256") == store_sha
                        and prev_cur.get("store") == store_path
                        and prev_cur.get("commit") == commit
                        and bool(prev_cur.get("dirty", False)) == dirty
                    )
                    if same_install:
                        # Identical reinstall: preserve the previous distinct rollback generation!
                        previous_entry = existing.get("previous")
                        rotate_old = False
                    else:
                        previous_entry = _as_previous(prev_cur, dest, saved)
                        rotate_old = True

                path_existed_before, raw_path_before, path_kind_before = read_reg_path(reg_key)
                target_norm = _norm_path_entry(str(dest), expand_env=False)
                expand_existing = os.name == "nt" and winreg is not None and path_kind_before == int(winreg.REG_EXPAND_SZ)
                already_on_path = any(
                    seg.strip() and _norm_path_entry(seg, expand_env=expand_existing) == target_norm
                    for seg in (raw_path_before.split(";") if raw_path_before else [])
                )
                prior_path_added = bool(existing.get("path_added", False)) if existing else False
                prior_path_had_value = bool(existing.get("path_had_value", path_existed_before)) if existing else path_existed_before
                path_added_this_tx = not already_on_path
                final_path_added = prior_path_added or path_added_this_tx

                # Identical reinstall with Path already present: no-op without republishing files or bumping installed_at.
                if existing is not None and same_install and store_file_there and not path_added_this_tx:
                    result_manifest = dict(existing)
                    if remaining_retired != prev_retired or not isinstance(existing.get("retired"), dict):
                        result_manifest["retired"] = dict(remaining_retired)
                        _write_json_atomic(dest / WIN_MANIFEST_NAME, result_manifest)
                    _cleanup_win_temps(dest, temp_files, tx_id)
                    (dest / WIN_JOURNAL_NAME).unlink()
                    return _annotate_shadowing(result_manifest, reg_key, dest)

                desired_manifest: dict[str, Any] = {
                    "schema_version": 1,
                    "current": {
                        "commit": commit,
                        "dirty": dirty,
                        "installed_at": _utc_now(),
                        "helio_exe_sha256": actual_sha,
                        "helio_store_sha256": store_sha,
                        "helio_store_text": store_text,
                        "store": store_path,
                    },
                    "previous": previous_entry,
                    "path_added": final_path_added,
                    "path_had_value": prior_path_had_value,
                    "path_original_kind": path_kind_before,
                    "reg_key": reg_key,
                    "retired": dict(remaining_retired),
                }

                # Pre-record potential retired filenames + hashes BEFORE renaming any busy binary.
                pre_retired = {**remaining_retired, **_retirable(saved, tx_id)}

                journal = {
                    "schema_version": 2,
                    "op": "install",
                    "phase": "publishing",
                    "tx_id": tx_id,
                    "win_to": str(dest),
                    "reg_key": reg_key,
                    "had_manifest": existing is not None,
                    "previous_manifest": existing,
                    "path_added_this_tx": path_added_this_tx,
                    "path_had_value": prior_path_had_value,
                    "saved_files": saved,
                    "temp_files": temp_files,
                    "retired": pre_retired,
                    "desired_manifest": desired_manifest,
                }
                _write_json_atomic(dest / WIN_JOURNAL_NAME, journal)
                if on_boundary:
                    on_boundary("after_journal")

                stage_old: Path | None = None
                if rotate_old and existing is not None:
                    stage_old = dest / _temp_rel(WIN_OLD_EXE, tx_id, "stage")
                    _copy_to_staged(dest / saved[_entry_program(existing["current"])]["rec_name"], stage_old)
                _publish_generation(dest, stage_exe, stage_old, tx_id, saved, journal, on_boundary)

                if path_added_this_tx:
                    ensure_reg_path_entry(reg_key, dest)
                if on_boundary:
                    on_boundary("after_path")

                _write_json_atomic(dest / WIN_MANIFEST_NAME, desired_manifest)
                if on_boundary:
                    on_boundary("after_manifest")

                _cleanup_win_temps(dest, temp_files, tx_id)
                (dest / WIN_JOURNAL_NAME).unlink()
                return _annotate_shadowing(desired_manifest, reg_key, dest)
            except BaseException as exc:
                _handle_win_failure(exc, dest, reg_key)
                raise


def win_status(*, win_to: Path | None = None, reg_key: str = DEFAULT_REG_KEY) -> tuple[int, list[str]]:
    """Verify Windows installation: live/backup hashes, no file it does not own, Path entry, and initialized store."""
    dest = (win_to or default_win_to_dir()).resolve()
    bin_dir = dest / WIN_BIN_SUBDIR
    lines: list[str] = []

    if not dest.exists():
        return (1, [f"not installed: {dest} does not exist"])
    if (dest / WIN_JOURNAL_NAME).exists():
        return (3, [f"interrupted Windows operation pending recovery: {dest / WIN_JOURNAL_NAME}"])
    if not (dest / WIN_MANIFEST_NAME).exists():
        present = [str(dest / r) for r in WIN_OWN_FILES if (dest / r).exists() or _is_reparse_or_symlink(dest / r)]
        if not present:
            return (1, [f"not installed in {dest}"])
        return (3, [f"partial or unmanaged Windows installation in {dest}: {', '.join(present)}"])

    try:
        manifest = read_win_manifest(dest)
    except WinInstallError as exc:
        return (3, [str(exc)])
    assert manifest is not None

    cur = manifest["current"]
    label = f"{cur['commit']} (dirty)" if cur.get("dirty") else cur["commit"]
    lines.append(f"commit: {label}")
    if cur.get("installed_at"):
        lines.append(f"installed: {cur['installed_at']}")
    lines.append(f"store: {cur['store']}")

    problems: list[str] = []
    files = _entry_files(cur)
    for rel in WIN_LIVE_FILES:
        p = dest / rel
        if rel in files:
            if _is_reparse_or_symlink(p) or not p.is_file():
                problems.append(f"missing or invalid file: {p}")
            elif sha256_file(p) != files[rel]:
                problems.append(f"modified file: {p}")
        elif p.exists() or _is_reparse_or_symlink(p):
            problems.append(f"unexpected file, which this install did not write: {p}")

    prev = manifest.get("previous")
    old_p = bin_dir / WIN_OLD_EXE_NAME
    if isinstance(prev, dict):
        if _is_reparse_or_symlink(old_p) or not old_p.is_file():
            problems.append(f"missing or invalid backup: {old_p}")
        elif sha256_file(old_p) != prev.get("helio_exe_sha256"):
            problems.append(f"modified backup: {old_p}")
    elif old_p.exists() or _is_reparse_or_symlink(old_p):
        problems.append(f"unexpected backup with no previous generation: {old_p}")

    recorded_reg_key = str(manifest.get("reg_key") or reg_key)
    if recorded_reg_key.lower() != reg_key.lower():
        problems.append(f"registry key mismatch: installed under HKCU\\{recorded_reg_key}, checked HKCU\\{reg_key}")
    elif os.name == "nt":
        _, raw_path, val_type = read_reg_path(reg_key)
        expand_existing = winreg is not None and val_type == int(winreg.REG_EXPAND_SZ)
        target_norm = _norm_path_entry(str(dest), expand_env=False)
        if not any(seg.strip() and _norm_path_entry(seg, expand_env=expand_existing) == target_norm for seg in (raw_path.split(";") if raw_path else [])):
            problems.append(f"missing from HKCU\\{reg_key}\\Path: {dest}")
        else:
            for sh in _shadowings(cur, reg_key, dest):
                problems.append(f"another helio earlier on PATH shadows {sh['target']}: {sh['by']}")

    store_p = Path(cur["store"])
    if not store_p.is_dir() or not (store_p / "messages").is_dir():
        problems.append(f"uninitialized or unreachable store: {cur['store']}")

    if problems:
        lines.extend(problems)
        return (3, lines)
    lines.append("status: ok")
    return (0, lines)


def win_back(
    *,
    win_to: Path | None = None,
    reg_key: str = DEFAULT_REG_KEY,
    phase_tx_id: str | None = None,
    on_boundary: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Restore the previous Windows generation (helio.exe.old and previous store)."""
    dest = (win_to or default_win_to_dir()).resolve()
    bin_dir = dest / WIN_BIN_SUBDIR
    if not dest.is_dir():
        raise WinInstallError(f"cannot roll back: {dest} does not exist", code=2)

    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        with acquire_win_lock(_reg_lock_path(reg_key), blocking=True):
            _check_win_phase_marker(dest, phase_tx_id, require_active=(phase_tx_id is not None))
            recover_win_if_needed(dest, reg_key)
            manifest = read_win_manifest(dest)
            if manifest is None:
                raise WinInstallError(f"cannot roll back: {dest / WIN_MANIFEST_NAME} is missing", code=2)
            recorded_reg = str(manifest.get("reg_key") or reg_key)
            if recorded_reg.lower() != reg_key.lower():
                raise WinInstallError(
                    f"cannot roll back: destination {dest} is managed under HKCU\\{recorded_reg}, not HKCU\\{reg_key}",
                    code=2,
                )
            prev = manifest.get("previous")
            if not isinstance(prev, dict):
                raise WinInstallError("cannot roll back: no previous Windows installation is recorded", code=2)

            _verify_win_ownership(dest, manifest, require_live=True)
            old_p = bin_dir / WIN_OLD_EXE_NAME
            if not old_p.is_file():
                raise WinInstallError(f"cannot roll back: backup {old_p} is missing", code=2)

            for rel, sha in _entry_files(prev).items():
                if rel in _TEXT_KEYS:
                    text = prev.get(f"{_TEXT_KEYS[rel]}_text")
                    if not isinstance(text, str) or hashlib.sha256(text.encode("utf-8")).hexdigest() != sha:
                        raise WinInstallError(f"cannot roll back: the recorded text of the previous {rel} does not match its hash", code=2)

            tx_id = secrets.token_hex(6)
            temp_files = _win_temps(tx_id)
            try:
                _write_json_atomic(
                    dest / WIN_JOURNAL_NAME,
                    {
                        "schema_version": 2,
                        "op": "back",
                        "phase": "staging",
                        "tx_id": tx_id,
                        "win_to": str(dest),
                        "reg_key": reg_key,
                        "temp_files": temp_files,
                    },
                )

                saved = _snapshot_files(dest, tx_id)

                cur = manifest["current"]
                swept_retired = _sweep_retired_exes(bin_dir, _normalize_retired_map(manifest.get("retired")))
                desired_manifest = dict(manifest)
                desired_manifest["current"] = {**prev, "dirty": bool(prev.get("dirty", False)), "installed_at": _utc_now()}
                desired_manifest["previous"] = _as_previous(cur, dest, saved)
                desired_manifest["retired"] = dict(swept_retired)

                pre_retired = {**swept_retired, **_retirable(saved, tx_id)}

                journal = {
                    "schema_version": 2,
                    "op": "back",
                    "phase": "publishing",
                    "tx_id": tx_id,
                    "win_to": str(dest),
                    "reg_key": reg_key,
                    "had_manifest": True,
                    "previous_manifest": manifest,
                    "path_added_this_tx": False,
                    "path_had_value": bool(manifest.get("path_had_value", True)),
                    "saved_files": saved,
                    "temp_files": temp_files,
                    "retired": pre_retired,
                    "desired_manifest": desired_manifest,
                }
                _write_json_atomic(dest / WIN_JOURNAL_NAME, journal)
                if on_boundary:
                    on_boundary("after_journal")

                stage_exe = dest / _temp_rel(_entry_program(prev), tx_id, "stage")
                stage_old = dest / _temp_rel(WIN_OLD_EXE, tx_id, "stage")
                _copy_to_staged(dest / saved[WIN_OLD_EXE]["rec_name"], stage_exe)
                _copy_to_staged(dest / saved[_entry_program(cur)]["rec_name"], stage_old)
                _publish_generation(dest, stage_exe, stage_old, tx_id, saved, journal, on_boundary)

                _write_json_atomic(dest / WIN_MANIFEST_NAME, desired_manifest)
                if on_boundary:
                    on_boundary("after_manifest")

                _cleanup_win_temps(dest, temp_files, tx_id)
                (dest / WIN_JOURNAL_NAME).unlink()
                return desired_manifest
            except BaseException as exc:
                _handle_win_failure(exc, dest, reg_key)
                raise


def win_remove(
    *,
    win_to: Path | None = None,
    reg_key: str = DEFAULT_REG_KEY,
    phase_tx_id: str | None = None,
    on_boundary: Callable[[str], None] | None = None,
) -> bool:
    """Remove installer-owned files and undo only the owned Path entry; leave unrelated files intact."""
    dest = (win_to or default_win_to_dir()).resolve()
    bin_dir = dest / WIN_BIN_SUBDIR
    if not dest.exists():
        return False

    removed_any = False
    with acquire_win_lock(_dest_lock_path(dest), blocking=False):
        with acquire_win_lock(_reg_lock_path(reg_key), blocking=True):
            _check_win_phase_marker(dest, phase_tx_id, require_active=(phase_tx_id is not None))
            recovered = recover_win_if_needed(dest, reg_key)
            manifest = read_win_manifest(dest)
            owned_rels = [*WIN_OWN_FILES, WIN_MANIFEST_NAME]
            if manifest is None:
                if any((dest / r).exists() for r in owned_rels):
                    _verify_win_ownership(dest, None)
                return recovered

            recorded_reg = str(manifest.get("reg_key") or reg_key)
            if recorded_reg.lower() != reg_key.lower():
                raise WinInstallError(
                    f"refusing remove: destination {dest} is managed under HKCU\\{recorded_reg}, not HKCU\\{reg_key}",
                    code=2,
                )

            _verify_win_ownership(dest, manifest)
            expected: dict[str, str] = {}
            for rel in owned_rels:
                p = dest / rel
                if p.exists():
                    expected[rel] = sha256_file(p)

            retired_map = _normalize_retired_map(manifest.get("retired"))
            path_added = bool(manifest.get("path_added", False))
            path_had_value = bool(manifest.get("path_had_value", True))

            journal = {
                "schema_version": 2,
                "op": "remove",
                "phase": "publishing",
                "tx_id": secrets.token_hex(6),
                "win_to": str(dest),
                "reg_key": reg_key,
                "path_added": path_added,
                "path_had_value": path_had_value,
                "expected_hashes": expected,
                "retired": retired_map,
                "temp_files": [],
            }
            try:
                _write_json_atomic(dest / WIN_JOURNAL_NAME, journal)
                if on_boundary:
                    on_boundary("after_journal")

                if path_added:
                    remove_reg_path_entry(reg_key, dest, path_had_value=path_had_value)
                if on_boundary:
                    on_boundary("after_path")

                for rel in owned_rels:
                    p = dest / rel
                    if p.exists():
                        p.unlink()
                        removed_any = True
                    if on_boundary:
                        on_boundary(f"after_unlink_{rel.replace('/', '_').replace('.', '_')}")

                still_busy = _sweep_retired_exes(bin_dir, retired_map)
                if still_busy:
                    journal["retired"] = still_busy
                    _write_json_atomic(dest / WIN_JOURNAL_NAME, journal)
                    raise WinInstallError(
                        f"removed active files, but retired executable(s) are still in use: {', '.join(sorted(still_busy))}; "
                        "rerun --windows --remove after they exit",
                        code=3,
                    )
                _drop_cache(dest)
                (dest / WIN_JOURNAL_NAME).unlink()
            except BaseException as exc:
                _handle_win_failure(exc, dest, reg_key)
                raise

    _prune_empty_win_dirs(dest)
    return removed_any or recovered


def wsl_to_windows_path(path: Path) -> str:
    res = subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=False, timeout=30)
    if res.returncode != 0 or not res.stdout.strip():
        raise WinInstallError(f"wslpath -w failed for {path}: {res.stderr.strip()}", code=3)
    return res.stdout.strip()
