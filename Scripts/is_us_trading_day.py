"""
Return whether today (America/New_York) is a US equity (NYSE) session.

Exit codes (for Task Scheduler / run_trader.cmd schedule):
  0 — trading day (start trader)
  2 — not a trading day (weekend or holiday; skip, not an error)
  1 — configuration or API error (do not start trader)

Requires paper/live settings on disk (same as trader). Set TRADING_ENV before call.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

ET = ZoneInfo("America/New_York")

try:
    from alpaca_trade_api.rest import REST
    from config_loader import get_broker_config, load_settings
except ImportError:
    REST = None  # type: ignore[misc, assignment]
    get_broker_config = None  # type: ignore[misc, assignment]
    load_settings = None  # type: ignore[misc, assignment]


def today_et() -> date:
    return datetime.now(ET).date()


def check_trading_day(trading_env: str | None = None) -> tuple[int, str]:
    d = today_et()
    if d.weekday() >= 5:
        return 2, f"SKIP: weekend ({d.strftime('%A %Y-%m-%d')} ET)"

    env = (trading_env or os.environ.get("TRADING_ENV") or "paper").strip().lower()
    if env not in ("paper", "live"):
        return 1, f"ERROR: TRADING_ENV must be paper or live (got {env!r})"

    os.environ["TRADING_ENV"] = env
    if not os.environ.get("TRADING_SETTINGS_DIR", "").strip():
        trading_root = Path(
            os.environ.get("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading")
        )
        os.environ["TRADING_SETTINGS_DIR"] = str(trading_root / env)
    if REST is None or load_settings is None or get_broker_config is None:
        return 1, "ERROR: alpaca_trade_api or config_loader not available"

    try:
        settings = load_settings()
        cfg = get_broker_config(settings, env)
        api = REST(cfg["api_key"], cfg["secret_key"], cfg["base_url"])
        iso = d.isoformat()
        sessions = api.get_calendar(start=iso, end=iso)
    except Exception as exc:
        return 1, f"ERROR: Alpaca calendar check failed: {exc}"

    if not sessions:
        return 2, f"SKIP: not an NYSE session ({iso} ET — holiday or closed)"

    return 0, f"OK: NYSE session {iso} ET"


def main() -> int:
    env = os.environ.get("TRADING_ENV")
    if len(sys.argv) > 1 and sys.argv[1].strip():
        env = sys.argv[1].strip()
    code, msg = check_trading_day(env)
    print(msg)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
