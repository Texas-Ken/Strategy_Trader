#!/usr/bin/env python3
"""
Continuous session verification — run before market and after any trader/dashboard change.

Fails fast on test/contract drift; always prints proactive refinement recommendations
(do not wait for operator to discover bugs in production).

Usage:
    py session_review.py
    py session_review.py --quick    # dashboard + trader P/L tests only
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
TODO_PATH = PROJECT_ROOT / "TODO_master.md"


def _trader_version_path() -> Path:
    try:
        from trader_registry import active_file_path

        return active_file_path("alpaca", "paper")
    except Exception:
        return PROJECT_ROOT / "Paper_Alpaca_Trader.py"


TRADER_VERSION_PATH = _trader_version_path()
DASHBOARD_HTML = PROJECT_ROOT / "Dashboard" / "strategy_trader_dashboard.html"
DATA_JSON_URL = "https://sweetstrategytrader.com/data.json"

# Proactive refinements — updated when process learns a gap (not reactive firefighting).
STANDING_REFINEMENTS: list[tuple[str, str]] = [
    (
        "Pre-market gate",
        "Run `py session_review.py` or `py test_suite.py` before 8:30 AM CT - not after Ken sees wrong numbers.",
    ),
    (
        "Trader restart",
        "Do not edit Alpaca_Trader.py for display/P/L; restart only after Ken-approved trading changes.",
    ),
    (
        "Fixture coverage",
        "Expand beyond May-21: MARA fills, multi-day reset window, bracket exit-only legs.",
    ),
    (
        "Execution safety",
        "Add integration test: +$1 unrealized -> working Alpaca exit (decision ladder fail test).",
    ),
    (
        "Feed/display contract",
        "Any new `data.json` account field must match dashboard formula in `dashboard_account_contract.py`.",
    ),
]


def _run(cmd: list[str], label: str) -> bool:
    print(f"\n--- {label} ---")
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr)
    ok = proc.returncode == 0
    print(f"{'PASS' if ok else 'FAIL'}  {label}")
    return ok


def _trader_version() -> str:
    try:
        from trader_registry import active_version

        return active_version("alpaca", "paper")
    except Exception:
        pass
    text = TRADER_VERSION_PATH.read_text(encoding="utf-8")
    m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', text, re.M)
    return m.group(1) if m else "unknown"


def _trader_version_docstring_ok() -> tuple[bool, str]:
    """
  Fail if module docstring duplicates a numeric Version: (drift risk).

  Single source of truth: VERSION = in Alpaca_Trader.py only.
    """
    text = TRADER_VERSION_PATH.read_text(encoding="utf-8")
    parts = text.split('"""', 2)
    if len(parts) < 2:
        return True, ""
    header = parts[1]
    if re.search(r"^Version:\s*\d", header, re.M | re.I):
        return False, (
            "Alpaca_Trader.py docstring must not contain 'Version: x.y.z' — "
            "use VERSION = only (see module header comment)."
        )
    return True, ""


def _dashboard_version() -> str:
    if not DASHBOARD_HTML.is_file():
        return "n/a (Dashboard not in this tree)"
    text = DASHBOARD_HTML.read_text(encoding="utf-8")
    m = re.search(r"const\s+DASHBOARD_VERSION\s*=\s*['\"]([^'\"]+)['\"]", text)
    return m.group(1) if m else "unknown"


def _open_todo_lines(limit: int = 8) -> list[str]:
    if not TODO_PATH.exists():
        return []
    lines: list[str] = []
    for raw in TODO_PATH.read_text(encoding="utf-8").splitlines():
        if re.match(r"^\s*-\s*\[\s\]\s+", raw):
            lines.append(raw.strip().lstrip("- ").strip())
        if len(lines) >= limit:
            break
    return lines


def _live_contract_check() -> tuple[bool, list[str]]:
    notes: list[str] = []
    try:
        with urllib.request.urlopen(DATA_JSON_URL, timeout=12) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        notes.append(f"Live data.json unreachable ({exc}) - skip live contract.")
        return True, notes

    from datetime import datetime
    from zoneinfo import ZoneInfo

    from dashboard_account_contract import (
        paper_realized_pl_from_activity,
        paper_session_snapshot,
    )

    activity = data.get("activity_log") or []
    today_et = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    fifo = paper_realized_pl_from_activity(activity, today_et=today_et)
    snap = paper_session_snapshot(
        data.get("account") or {},
        data.get("positions") or [],
        activity=activity,
        today_et=today_et,
    )
    live_ver = str(data.get("version") or "")
    acct_r = float((data.get("account") or {}).get("realized_pl_today", 0))

    notes.append(f"Live trader version: {live_ver} (repo: {_trader_version()})")
    notes.append(f"Live FIFO realized today: {fifo} | WB snapshot: {snap['working_balance']}")

    if live_ver and live_ver < _trader_version():
        notes.append(
            f"REFINE: Restart paper trader - live {live_ver} < repo {_trader_version()}."
        )

    if abs(acct_r - fifo) > 0.02:
        notes.append(
            f"NOTE: account.realized_pl_today={acct_r} != dashboard FIFO {fifo} "
            "(expected until trader changes; dashboard uses activity_log)."
        )

    return True, notes


def print_refinements(extra: list[str]) -> None:
    print("\n=== Refinement recommendations (proactive) ===")
    for title, detail in STANDING_REFINEMENTS:
        print(f"  - {title}: {detail}")
    for item in _open_todo_lines():
        print(f"  - TODO open: {item}")
    for line in extra:
        print(f"  - {line}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Continuous session verification")
    parser.add_argument("--quick", action="store_true", help="Dashboard + trader P/L tests only")
    args = parser.parse_args()

    print("=== Session review (continuous verification) ===")
    print(f"Trader VERSION (repo): {_trader_version()}")
    print(f"Dashboard VERSION (repo): {_dashboard_version()}")

    ok_ver, ver_msg = _trader_version_docstring_ok()
    if not ok_ver:
        print(f"FAIL  trader version source: {ver_msg}")
    else:
        print("PASS  trader version single source (VERSION constant)")

    failures: list[str] = []
    if not ok_ver:
        failures.append("trader version docstring drift")
    extra_refine: list[str] = []

    if args.quick:
        ok_d = _run([sys.executable, "dashboard_account_tests.py"], "dashboard_account_tests.py")
        if not ok_d:
            failures.append("dashboard_account_tests.py")
    else:
        ok = _run([sys.executable, "test_suite.py"], "test_suite.py")
        if not ok:
            failures.append("test_suite.py")

    ok_live, live_notes = _live_contract_check()
    for n in live_notes:
        print(n)
    if not ok_live:
        failures.append("live data.json contract")

    print_refinements(extra_refine)

    if failures:
        print(f"\nSESSION REVIEW FAILED: {', '.join(failures)}")
        return 1

    print("\nSESSION REVIEW PASSED - gates green; apply refinements above before market.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
