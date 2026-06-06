"""Launch active Live Alpaca trader (Traders/alpaca/live/ACTIVE.json)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("TRADING_ENV", "live")

from trader_registry import run_active_alpaca_trader  # noqa: E402

if __name__ == "__main__":
    try:
        run_active_alpaca_trader("live")
    except SystemExit as exc:
        raise
    except Exception:
        raise SystemExit(1)
