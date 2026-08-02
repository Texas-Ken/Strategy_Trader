"""Launch Alpaca EMA9 live trader."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALPACA_EMA9_MAX_TRADE_LOSS_DOLLARS", "1.25")
os.environ.setdefault("MAX_TRADE_LOSS_DOLLARS", "1.25")
os.environ.setdefault("ALPACA_RATCHET_POLL_SEC", "5")
os.environ.setdefault("RATCHET_MIN_REPLACE_SEC", "5")
os.environ.setdefault("TRADING_ENV", "live")

if __name__ == "__main__":
    from Scripts.run_alpaca_ema9_trader import main

    raise SystemExit(main())
