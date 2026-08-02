"""Launch Schwab 038 EMA9 live trader (Traders/schwab/live_038_ema9/ACTIVE.json)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("SCHWAB_EMA9_MAX_TRADE_LOSS_DOLLARS", "1.25")
os.environ.setdefault("MAX_TRADE_LOSS_DOLLARS", "1.25")
os.environ.setdefault("SCHWAB_RATCHET_POLL_SEC", "5")
os.environ.setdefault("RATCHET_MIN_REPLACE_SEC", "5")
os.environ.setdefault("SCHWAB_038_EMA9_ACCOUNT_SUFFIX", "038")
os.environ.setdefault("SCHWAB_SESSION_LOG_STEM", "schwab_038_ema9_trader")
os.environ.setdefault("SCHWAB_SESSION_ARCHIVE_TAG", "038_ema9")

if __name__ == "__main__":
    from Scripts.run_schwab_trader_038_ema9 import main

    raise SystemExit(main())
