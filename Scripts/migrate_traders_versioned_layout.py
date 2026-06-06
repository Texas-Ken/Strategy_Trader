#!/usr/bin/env python3
"""One-time: move monolith traders into versioned Traders/ layout."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT.parent / "Strategy_Trader_Live"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader_registry import register_trader  # noqa: E402

ALPACA_LAUNCHER = '''"""Compat entry — Paper or Live by TRADING_ENV (prefer Paper_/Live_Alpaca_Trader.py)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader_registry import run_active_alpaca_trader  # noqa: E402

if __name__ == "__main__":
    lane = os.environ.get("TRADING_ENV", "paper").strip().lower()
    if lane not in ("paper", "live"):
        lane = "paper"
    raise SystemExit(run_active_alpaca_trader(lane) or 0)
'''

SCHWAB_SHIM = '''"""Shim: loads active Paper/Live Schwab trader from Traders/schwab/*/ACTIVE.json."""
from __future__ import annotations

_impl = None
_impl_lane = None


def _load():
    global _impl, _impl_lane
    from trader_registry import load_trader_module, schwab_lane_from_env

    lane = schwab_lane_from_env()
    if _impl is not None and _impl_lane == lane:
        return _impl
    mod_name = f"_schwab_trader_{lane}_impl"
    _impl = load_trader_module("schwab", lane, mod_name)
    _impl_lane = lane
    return _impl


def __getattr__(name: str):
    return getattr(_load(), name)
'''


def _is_monolith(path: Path, marker: str) -> bool:
    if not path.is_file() or path.stat().st_size < 5000:
        return False
    head = path.read_text(encoding="utf-8", errors="ignore")[:2500]
    return marker not in head


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--approved", action="store_true")
    args = p.parse_args()
    if not args.approved:
        print("ERROR: pass --approved", file=sys.stderr)
        return 1

    staging = ROOT / "Traders" / "_staging"
    staging.mkdir(parents=True, exist_ok=True)

    alpaca = ROOT / "Alpaca_Trader.py"
    if _is_monolith(alpaca, "run_active_alpaca_trader"):
        bak = staging / "Alpaca_Trader_monolith.py"
        shutil.copy2(alpaca, bak)
        register_trader("alpaca", "paper", bak, ken_approved=True, note="initial versioned layout")
        alpaca.write_text(ALPACA_LAUNCHER, encoding="utf-8")
        print("  Alpaca_Trader.py -> launcher")

    schwab = ROOT / "schwab_trader_engine.py"
    if _is_monolith(schwab, "install_schwab_shim"):
        bak = staging / "schwab_trader_engine_monolith.py"
        shutil.copy2(schwab, bak)
        register_trader("schwab", "paper", bak, ken_approved=True, note="initial paper N+1")
        register_trader("schwab", "live", bak, ken_approved=True, note="initial live N")
        schwab.write_text(SCHWAB_SHIM, encoding="utf-8")
        print("  schwab_trader_engine.py -> shim")

    live_alpaca = LIVE / "Alpaca_Trader.py"
    if live_alpaca.is_file() and _is_monolith(live_alpaca, "run_active_alpaca_trader"):
        bak = staging / "Live_Alpaca_Trader_monolith.py"
        shutil.copy2(live_alpaca, bak)
        (LIVE / "Traders" / "alpaca" / "live").mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "trader_registry.py", LIVE / "trader_registry.py")
        register_trader("alpaca", "live", bak, ken_approved=True, note="initial live from worktree")
        from Scripts.promote_alpaca_to_live import _install_live_launchers

        _install_live_launchers()
        print("  Strategy_Trader_Live Alpaca -> versioned + launchers")

    print("OK: migrate complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
