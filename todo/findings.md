# Findings

Unscheduled defects noticed while working on another section. Record each entry with `file:line` and strike it with its `DNN TNN §N` reference once scheduled via `add-todo`.

- `src/plat_windows.c:1`: calls Windows directly (files, time, console), and Impossible SDK from `a5ddf3e` (2026-12-16) on no longer links kernel32 for programs, so the pin in `sdk.json` stays at `2698a1e`. Moving it needs each call to go through the SDK; ask `impossible/apps` for the ones it does not offer.
