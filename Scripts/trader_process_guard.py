"""
Advisory guard: detect a running Alpaca_Trader.py process (no lock file).

Exit codes (Start_trader.cmd / schedule):
  0 — none running (OK to start)
  2 — trader already running (skip start; not an error)
  1 — internal error

TRADER_GUARD=force  — warn but return 0 (Start_trader --force)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

VALID_LANES = frozenset({"paper", "live"})
LOCK_NAME = ".strategy_trader.lock"
TRADER_SCRIPTS = (
    "Alpaca_Trader.py",
    "Paper_Alpaca_Trader.py",
    "Live_Alpaca_Trader.py",
)
TRADER_MARKERS = (
    "Paper_Alpaca_Trader",
    "Live_Alpaca_Trader",
)


def _line_runs_trader(line: str) -> bool:
    low = line.lower()
    if any(m.lower() in low for m in TRADER_MARKERS):
        return True
    return any(s.lower() in low for s in TRADER_SCRIPTS)


def _lane() -> str:
    lane = (sys.argv[2] if len(sys.argv) > 2 else os.environ.get("TRADING_ENV", "")).strip().lower()
    if lane not in VALID_LANES:
        print(f"ERROR: lane must be paper or live (got {lane!r})", file=sys.stderr)
        raise SystemExit(2)
    return lane


def _settings_dir() -> Path:
    explicit = os.environ.get("TRADING_SETTINGS_DIR", "").strip()
    if explicit:
        return Path(explicit)
    root = Path(os.environ.get("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading"))
    return root / _lane()


def _obsolete_lock_path() -> Path:
    return _settings_dir() / LOCK_NAME


def remove_obsolete_lock() -> None:
    path = _obsolete_lock_path()
    if path.is_file():
        try:
            path.unlink(missing_ok=True)
            print(f"Removed obsolete lock file: {path}")
        except OSError as exc:
            print(f"WARN: could not remove {path}: {exc}", file=sys.stderr)


def _running_trader_processes() -> list[tuple[int, str]]:
    """Return (pid, command_line) for python processes running Alpaca_Trader.py."""
    if sys.platform != "win32":
        return []

    try:
        out = subprocess.check_output(
            [
                "wmic",
                "process",
                "where",
                "name='python.exe' or name='pythonw.exe'",
                "get",
                "ProcessId,CommandLine",
                "/format:csv",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return []

    hits: list[tuple[int, str]] = []
    for line in out.splitlines():
        if not _line_runs_trader(line):
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        pid_s = parts[-2].strip()
        cmd = parts[-1].strip()
        if not pid_s.isdigit():
            continue
        pid = int(pid_s)
        if pid == os.getpid():
            continue
        hits.append((pid, cmd))
    return hits


def check() -> int:
    lane = _lane()
    remove_obsolete_lock()
    running = _running_trader_processes()
    if not running:
        print(f"OK: no {lane.upper()} trader process detected (Paper_/Live_Alpaca_Trader)")
        return 0

    print(f"ADVISORY: Strategy Trader already running ({len(running)} process(es)):")
    for pid, cmd in running:
        print(f"  pid {pid}: {cmd[:120]}")
    print("  Stop it with q/quit in the trader window before starting another copy.")

    if os.environ.get("TRADER_GUARD", "").strip().lower() == "force":
        print("  --force: starting anyway (not recommended).")
        return 0

    return 2


def status() -> int:
    lane = _lane()
    remove_obsolete_lock()
    running = _running_trader_processes()
    if not running:
        print(f"STATUS: {lane} — no Paper_/Live_Alpaca_Trader process")
        return 0
    print(f"STATUS: {lane} — {len(running)} trader process(es)")
    for pid, cmd in running:
        print(f"  pid {pid} alive=True")
        print(f"  cmd: {cmd[:200]}")
    return 1


def main() -> int:
    if len(sys.argv) < 2:
        print(
            "Usage: trader_process_guard.py check|status [paper|live]",
            file=sys.stderr,
        )
        return 2
    cmd = sys.argv[1].strip().lower()
    if cmd == "check":
        return check()
    if cmd == "status":
        return status()
    print(f"ERROR: unknown command {cmd!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
