"""Read local project and owner settings from `.conclave/local.toml` and `.private/local.toml`.

Installed by the Conclave-SDK base kit (and shared with kits that read local settings). Every settings reader
calls `read_local_settings(root)` or `load_local_settings(root)`: `.private/local.toml` supplies the owner's
defaults and `.conclave/local.toml` overrides it per key for this machine. A missing file is skipped; any
symlink or junction (working or broken), directory, unreadable file, or invalid TOML is always refused naming the file and reason.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import tomllib

LOCAL = ".conclave/local.toml"
OVERLAY = ".private/local.toml"


class LocalSettingsError(ValueError):
    """Raised when a local or overlay settings file cannot be read or parsed as UTF-8 TOML."""


def _is_link(path: Path) -> bool:
    """True for a symlink or a Windows directory junction (including on Python 3.11 without Path.is_junction)."""
    if path.is_symlink():
        return True
    if hasattr(path, "is_junction"):
        return path.is_junction()
    mount_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)
    if mount_tag is not None:
        try:
            return getattr(path.lstat(), "st_reparse_tag", 0) == mount_tag
        except FileNotFoundError:
            return False
    return False


def _win_final_path_from_handle(handle) -> str:
    """Return the kernel-resolved final path for an open Windows HANDLE."""
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    kernel32.GetFinalPathNameByHandleW.restype = ctypes.c_uint32
    size = kernel32.GetFinalPathNameByHandleW(handle, None, 0, 0)
    if size == 0:
        raise OSError(ctypes.get_last_error() or "GetFinalPathNameByHandleW failed")
    buf = ctypes.create_unicode_buffer(size)
    written = kernel32.GetFinalPathNameByHandleW(handle, buf, size, 0)
    if written == 0 or written >= size:
        raise OSError("GetFinalPathNameByHandleW returned invalid length")
    raw = buf.value
    if raw.startswith("\\\\?\\UNC\\"):
        return "\\\\" + raw[8:]
    if raw.startswith("\\\\?\\"):
        return raw[4:]
    return raw


def _win_open_no_follow(path: Path) -> tuple[int, str]:
    """Open parent directory and leaf file on Windows with FILE_FLAG_OPEN_REPARSE_POINT so the kernel
    never follows a symlink or junction on either component, verify neither opened handle is a reparse
    point, and return (crt_fd, canonical_parent_final_path)."""
    import ctypes
    import msvcrt

    abs_target = Path(os.path.abspath(str(path)))
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    GENERIC_READ = 0x80000000
    FILE_READ_ATTRIBUTES = 0x00000080
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    FILE_SHARE_DELETE = 0x00000004
    SHARE_ALL = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    OPEN_EXISTING = 3
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    ERROR_FILE_NOT_FOUND = 2
    ERROR_PATH_NOT_FOUND = 3

    class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", ctypes.c_uint32),
            ("ftCreationTime", ctypes.c_uint64),
            ("ftLastAccessTime", ctypes.c_uint64),
            ("ftLastWriteTime", ctypes.c_uint64),
            ("dwVolumeSerialNumber", ctypes.c_uint32),
            ("nFileSizeHigh", ctypes.c_uint32),
            ("nFileSizeLow", ctypes.c_uint32),
            ("nNumberOfLinks", ctypes.c_uint32),
            ("nFileIndexHigh", ctypes.c_uint32),
            ("nFileIndexLow", ctypes.c_uint32),
        ]

    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.GetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BY_HANDLE_FILE_INFORMATION)]
    kernel32.GetFileInformationByHandle.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    parent_handle = kernel32.CreateFileW(
        str(abs_target.parent),
        FILE_READ_ATTRIBUTES,
        SHARE_ALL,
        None,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if parent_handle in (None, 0, INVALID_HANDLE_VALUE):
        err = ctypes.get_last_error()
        if err in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
            raise FileNotFoundError(err, os.strerror(err), str(abs_target))
        raise OSError(err, f"CreateFileW(parent) failed (winerror {err})", str(abs_target.parent))
    try:
        pinfo = _BY_HANDLE_FILE_INFORMATION()
        if not kernel32.GetFileInformationByHandle(parent_handle, ctypes.byref(pinfo)):
            err = ctypes.get_last_error()
            raise OSError(err, f"GetFileInformationByHandle(parent) failed (winerror {err})", str(abs_target.parent))
        if pinfo.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
            raise LocalSettingsError(f"{path}: not readable as UTF-8 TOML (symlinked parent)")
        parent_final = _win_final_path_from_handle(parent_handle)
    finally:
        kernel32.CloseHandle(parent_handle)

    handle = kernel32.CreateFileW(
        str(abs_target),
        GENERIC_READ,
        SHARE_ALL,
        None,
        OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle in (None, 0, INVALID_HANDLE_VALUE):
        err = ctypes.get_last_error()
        if err in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
            raise FileNotFoundError(err, os.strerror(err), str(abs_target))
        raise OSError(err, f"CreateFileW failed (winerror {err})", str(abs_target))
    info = _BY_HANDLE_FILE_INFORMATION()
    if not kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
        err = ctypes.get_last_error()
        kernel32.CloseHandle(handle)
        raise OSError(err, f"GetFileInformationByHandle failed (winerror {err})", str(abs_target))
    if info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
        kernel32.CloseHandle(handle)
        raise LocalSettingsError(f"{path}: not readable as UTF-8 TOML (symlink or reparse point)")
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), parent_final
    except Exception:
        kernel32.CloseHandle(handle)
        raise


def _win_final_path(fd: int) -> str | None:
    """Return the kernel-resolved final path for an open file descriptor on Windows, or None on non-Windows."""
    if os.name != "nt":
        return None
    import msvcrt

    return _win_final_path_from_handle(msvcrt.get_osfhandle(fd))


def read_toml_file(path: Path | str, *, label: str | None = None) -> dict:
    """Read and parse one UTF-8 TOML file. Raises FileNotFoundError only when the path is genuinely absent
    (not a symlink or junction); raises LocalSettingsError for any symlink/junction (working or broken),
    directory, FIFO, I/O error, or bad TOML. On POSIX opens parent with O_PATH (when available) + O_DIRECTORY
    + O_NOFOLLOW and leaf with O_NOFOLLOW + dir_fd; on Windows opens parent and leaf with
    FILE_FLAG_OPEN_REPARSE_POINT (rejecting reparse-point handles directly) and verifies the opened file
    handle's canonical parent path matches the non-reparse parent handle's canonical path exactly."""
    target = Path(path)
    shown = label if label is not None else str(target)
    try:
        if _is_link(target):
            reason = "symlink" if target.exists() else "broken symlink"
            raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({reason})")
        if _is_link(target.parent):
            reason = "symlinked parent" if target.parent.exists() else "broken symlink"
            raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({reason})")
    except LocalSettingsError:
        raise
    except OSError as exc:
        raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({exc})") from None
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    parent_fd: int | None = None
    win_parent_final: str | None = None
    try:
        if os.name == "nt":
            fd, win_parent_final = _win_open_no_follow(target)
        elif hasattr(os, "O_NOFOLLOW"):
            pbase = getattr(os, "O_PATH", os.O_RDONLY)
            pflags = pbase | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
            parent_fd = os.open(target.parent, pflags)
            fd = os.open(target.name, flags, dir_fd=parent_fd)
        else:
            fd = os.open(target, flags)
    except LocalSettingsError:
        raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML (symlink or reparse point)") from None
    except FileNotFoundError:
        try:
            if _is_link(target):
                reason = "symlink" if target.exists() else "broken symlink"
                raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({reason})") from None
            if _is_link(target.parent):
                reason = "symlinked parent" if target.parent.exists() else "broken symlink"
                raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({reason})") from None
            if target.parent.exists() and not target.parent.is_dir():
                raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML (parent is not a directory)") from None
        except LocalSettingsError:
            raise
        except OSError as exc:
            raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({exc})") from None
        raise
    except OSError as exc:
        raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({exc})") from None
    finally:
        if parent_fd is not None:
            os.close(parent_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML (not a regular file)")
        if os.name == "nt":
            final_path = _win_final_path(fd)
            if final_path is None or win_parent_final is None or str(Path(final_path).parent) != win_parent_final:
                raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML (symlink or junction redirect)")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        raw = b"".join(chunks)
    except LocalSettingsError:
        raise
    except OSError as exc:
        raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({exc})") from None
    finally:
        os.close(fd)
    try:
        return tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise LocalSettingsError(f"{shown}: not readable as UTF-8 TOML ({exc})") from None


def _merge_into(
    base: dict,
    override: dict,
    origins: dict[tuple[str, ...], str] | None = None,
    source: str = "",
) -> dict:
    """Iteratively merge `override` into freshly parsed `base` in place with `override` winning.
    Merges nested values only when both sides are tables; any other value in `override` (including `[]`, `""`,
    scalars, or a scalar over a table) replaces `base` whole. Iterative so deeply nested TOML never hits
    Python's recursion limit."""
    stack: list[tuple[dict, dict, tuple[str, ...]]] = [(base, override, ())]
    while stack:
        dst, src, prefix = stack.pop()
        for key, value in src.items():
            path = (*prefix, key)
            if key in dst and isinstance(dst[key], dict) and isinstance(value, dict):
                stack.append((dst[key], value, path))
            else:
                was_table = key in dst and isinstance(dst[key], dict)
                dst[key] = value
                if origins is not None:
                    if was_table:
                        prefix_len = len(path)
                        for old in [p for p in origins if len(p) > prefix_len and p[:prefix_len] == path]:
                            del origins[old]
                    origins[path] = source
                    if isinstance(value, dict):
                        _record_origins(value, origins, source, path)
    return base


def _record_origins(
    table: dict,
    origins: dict[tuple[str, ...], str],
    source: str,
    prefix: tuple[str, ...] = (),
) -> None:
    """Iteratively record which file supplied each key path tuple in `table`."""
    stack: list[tuple[dict, tuple[str, ...]]] = [(table, prefix)]
    while stack:
        cur, pref = stack.pop()
        for key, value in cur.items():
            path = (*pref, key)
            origins[path] = source
            if isinstance(value, dict):
                stack.append((value, path))


def load_local_settings_with_origins(root: Path | str) -> tuple[dict, tuple[str, ...], dict[tuple[str, ...], str]]:
    """Load `.private/local.toml` and `.conclave/local.toml` in one pass and return `(merged, loaded, origins)`
    where `origins` maps key-path tuples (e.g. `("vault",)`, `("vault", "cli")`) to the winning file."""
    base_dir = Path(root)
    loaded: list[str] = []
    origins: dict[tuple[str, ...], str] = {}
    merged: dict | None = None
    for rel in (OVERLAY, LOCAL):
        try:
            data = read_toml_file(base_dir / rel, label=rel)
        except FileNotFoundError:
            continue
        loaded.append(rel)
        if merged is None:
            merged = data
            _record_origins(data, origins, rel)
        else:
            _merge_into(merged, data, origins, rel)
    return (merged if merged is not None else {}), tuple(loaded), origins


def load_local_settings(root: Path | str) -> tuple[dict, tuple[str, ...]]:
    """Load `.private/local.toml` (overlay) and `.conclave/local.toml` (per-machine override) in one pass.

    Returns `(merged_data, loaded_rel_paths)`. Both files are validated whenever present (a broken or malformed
    overlay is refused even when the override is valid, and a broken override is refused rather than silently
    falling back to the overlay). When neither file exists, returns `({}, ())`.
    """
    merged, loaded, _ = load_local_settings_with_origins(root)
    return merged, loaded


def read_local_settings(root: Path | str) -> dict:
    """Return merged settings from `.private/local.toml` overridden per key by `.conclave/local.toml`."""
    data, _ = load_local_settings(root)
    return data
