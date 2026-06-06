"""
Find or stop run_schwab_trader.py processes (Windows).

  py Scripts/schwab_process_guard.py stop

No duplicate-start blocking — use stop_schwab_trader.cmd before a clean restart.
"""
from __future__ import annotations

import os
import subprocess
import sys

TRADER_SCRIPT = "run_schwab_trader.py"


def _is_trader_command_line(cmd: str | None) -> bool:
    return TRADER_SCRIPT.lower() in (cmd or "").lower()


def _running_processes_wmic() -> list[tuple[int, str]]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.check_output(
            [
                "wmic",
                "process",
                "where",
                "name='python.exe' or name='pythonw.exe' or name='py.exe'",
                "get",
                "ProcessId,CommandLine",
                "/format:csv",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []

    hits: list[tuple[int, str]] = []
    for line in out.splitlines():
        if TRADER_SCRIPT.lower() not in line.lower():
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        pid_s = parts[-2].strip()
        cmd = parts[-1].strip()
        if not pid_s.isdigit():
            continue
        hits.append((int(pid_s), cmd))
    return hits


def _running_processes_cim() -> list[tuple[int, str]]:
    """Get-CimInstance fallback — WMIC often omits rows on Windows 11."""
    if sys.platform != "win32":
        return []
    ps = (
        "Get-CimInstance Win32_Process -Filter "
        "\"name='python.exe' or name='pythonw.exe' or name='py.exe'\" | "
        "Where-Object { $_.CommandLine -and $_.CommandLine -like '*run_schwab_trader.py*' } | "
        "ForEach-Object { Write-Output ($_.ProcessId.ToString() + \"`t\" + $_.CommandLine) }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []

    hits: list[tuple[int, str]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or "\t" not in line:
            continue
        pid_s, cmd = line.split("\t", 1)
        if pid_s.isdigit() and _is_trader_command_line(cmd):
            hits.append((int(pid_s), cmd.strip()))
    return hits


def find_running_traders(*, exclude_pid: int | None = None) -> list[tuple[int, str]]:
    """Return PIDs running run_schwab_trader.py (deduped)."""
    exclude_pid = exclude_pid if exclude_pid is not None else os.getpid()
    merged: dict[int, str] = {}
    for pid, cmd in _running_processes_wmic() + _running_processes_cim():
        if pid == exclude_pid:
            continue
        if _is_trader_command_line(cmd):
            merged[pid] = cmd
    return sorted(merged.items())


def stop_traders() -> int:
    """End all run_schwab_trader.py processes (positions stay at Schwab)."""
    running = find_running_traders()
    if not running:
        print("No Schwab trader process to stop.")
        return 0
    if sys.platform != "win32":
        print("stop is only supported on Windows", file=sys.stderr)
        return 1
    for pid, _cmd in running:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False,
                capture_output=True,
                timeout=15,
            )
            print(f"Stopped pid {pid}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"Failed to stop pid {pid}: {exc}", file=sys.stderr)
    remaining = find_running_traders()
    if remaining:
        for pid, cmd in remaining:
            print(f"Still running pid {pid}: {cmd[:120]}", file=sys.stderr)
        return 1
    print("All Schwab trader processes stopped.")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1].strip().lower() != "stop":
        print("Usage: schwab_process_guard.py stop", file=sys.stderr)
        return 2
    return stop_traders()


if __name__ == "__main__":
    raise SystemExit(main())
