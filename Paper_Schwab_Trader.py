"""Launch active Paper Schwab trader (Traders/schwab/paper/ACTIVE.json)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ["SCHWAB_TRADER_LANE"] = "paper"
os.environ["SCHWAB_EXECUTION_ENABLED"] = "0"

if __name__ == "__main__":
    from Scripts.run_schwab_trader import main

    raise SystemExit(main())
