#!/usr/bin/env python3
"""Whether this machine can run the plan's Windows sections, from Windows or through WSL: exit 0 when it can.

    python3 tools/windows_host.py windows    Windows answers and can be read
    python3 tools/windows_host.py desktop    a signed-in desktop is there to draw on

todo/plan.json names them as probes. The kit's own checks see Windows only when Python runs on it.
"""
import subprocess
import sys

CHECKS = {"windows": "Test-Path (Join-Path $env:windir 'System32\\kernel32.dll')",
          "desktop": "[Environment]::UserInteractive -and [bool](Get-Process explorer -ErrorAction SilentlyContinue)"}


def met(name):
    try:
        done = subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", CHECKS[name]],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and done.stdout.strip() == "True"


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in CHECKS:
        sys.exit(f"usage: windows_host.py {'|'.join(CHECKS)}")
    sys.exit(not met(sys.argv[1]))
