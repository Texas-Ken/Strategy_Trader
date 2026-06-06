"""
Per-lane single-instance lock for Strategy Trader (paper | live).
Used by Start_trader.cmd only — does not modify Alpaca_Trader.py.

Lock file: <TRADING_SETTINGS_DIR>/.strategy_trader.lock
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

LOCK_NAME = ".strategy_trader.lock"
VALID_LANES = frozenset({"paper", "live"})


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
    lane = _lane()
    return root / lane


def _lock_path() -> Path:
    return _settings_dir() / LOCK_NAME


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read_lock() -> dict | None:
    path = _lock_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _write_lock(lane: str) -> None:
    path = _lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "lane": lane,
        "pid": os.getpid(),
        "host": os.environ.get("COMPUTERNAME", "unknown"),
        "started_utc": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def acquire() -> int:
    lane = _lane()
    path = _lock_path()
    existing = _read_lock()
    if existing:
        pid = int(existing.get("pid") or 0)
        if _pid_alive(pid):
            if pid == os.getpid():
                print(
                    f"BLOCKED: {lane.upper()} lock already held by this process (pid {pid})",
                    file=sys.stderr,
                )
            else:
                print(
                    f"BLOCKED: {lane.upper()} trader already running "
                    f"(pid {pid} on {existing.get('host', '?')}, lock {path})",
                    file=sys.stderr,
                )
            return 1
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"ERROR: cannot clear stale lock {path}: {exc}", file=sys.stderr)
            return 1
    try:
        _write_lock(lane)
    except OSError as exc:
        print(f"ERROR: cannot create lock {path}: {exc}", file=sys.stderr)
        return 1
    print(f"LOCK: {lane} pid {os.getpid()} -> {path}")
    return 0


def release() -> int:
    lane = _lane()
    path = _lock_path()
    existing = _read_lock()
    if not existing:
        return 0
    pid = int(existing.get("pid") or 0)
    if pid != os.getpid():
        if not _pid_alive(pid):
            try:
                path.unlink(missing_ok=True)
                print(f"UNLOCK: cleared stale lock (dead pid {pid})")
            except OSError as exc:
                print(f"WARN: could not remove stale lock {path}: {exc}", file=sys.stderr)
            return 0
        print(
            f"WARN: lock held by pid {pid}, not us ({os.getpid()}); not removing {path}",
            file=sys.stderr,
        )
        return 0
    try:
        path.unlink(missing_ok=True)
        print(f"UNLOCK: {lane} ({path})")
    except OSError as exc:
        print(f"WARN: could not remove lock {path}: {exc}", file=sys.stderr)
    return 0


def status() -> int:
    lane = _lane()
    path = _lock_path()
    existing = _read_lock()
    if not existing:
        print(f"STATUS: {lane} — no lock ({path})")
        return 0
    pid = int(existing.get("pid") or 0)
    alive = _pid_alive(pid)
    print(f"STATUS: {lane} pid {pid} alive={alive} lock={path}")
    print(json.dumps(existing, indent=2))
    return 0 if not alive else 1


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: trader_instance_lock.py acquire|release|status [paper|live]", file=sys.stderr)
        return 2
    cmd = sys.argv[1].strip().lower()
    if cmd == "acquire":
        return acquire()
    if cmd == "release":
        return release()
    if cmd == "status":
        return status()
    print(f"ERROR: unknown command {cmd!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
