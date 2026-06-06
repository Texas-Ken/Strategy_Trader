#!/usr/bin/env python3
"""Register a versioned Paper/Live trader file; archive previous ACTIVE."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader_registry import register_trader  # noqa: E402

_DEFAULT_SOURCE = {
    ("alpaca", "paper"): ROOT / "Traders" / "alpaca" / "paper" / "_migrate_source" / "Alpaca_Trader.py",
    ("alpaca", "live"): ROOT.parent / "Strategy_Trader_Live" / "Alpaca_Trader.py",
    ("schwab", "paper"): ROOT / "schwab_trader_engine.py",
    ("schwab", "live"): ROOT / "schwab_trader_engine.py",
}


def main() -> int:
    p = argparse.ArgumentParser(description="Register versioned trader; archive old ACTIVE.")
    p.add_argument("engine", choices=("alpaca", "schwab"))
    p.add_argument("lane", choices=("paper", "live"))
    p.add_argument("--source", type=Path, help="Source .py (default: current monolith)")
    p.add_argument("--version", help="Override version string")
    p.add_argument("--approved", action="store_true", help="Ken approved")
    p.add_argument("--note", default="", help="Release note one-liner")
    args = p.parse_args()

    if not args.approved:
        print("ERROR: pass --approved (Ken approved registration).", file=sys.stderr)
        return 1

    src = args.source
    if src is None:
        if args.engine == "alpaca" and args.lane == "paper":
            src = ROOT / "Alpaca_Trader.py"
            if not _is_monolith(src):
                print("ERROR: Alpaca_Trader.py is already a launcher — pass --source", file=sys.stderr)
                return 1
        elif args.engine == "alpaca" and args.lane == "live":
            src = ROOT.parent / "Strategy_Trader_Live" / "Alpaca_Trader.py"
        else:
            src = ROOT / "schwab_trader_engine.py"
            if not _is_monolith_schwab(src):
                print("ERROR: schwab_trader_engine.py is already a launcher — pass --source", file=sys.stderr)
                return 1

    if not src.is_file():
        print(f"ERROR: missing {src}", file=sys.stderr)
        return 1

    register_trader(
        args.engine,
        args.lane,
        src,
        version=args.version,
        ken_approved=args.approved,
        note=args.note,
    )
    return 0


def _is_monolith(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore")[:2000]
    return "trader_registry" not in text and "load_trader_module" not in text


def _is_monolith_schwab(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore")[:1500]
    return "install_schwab_shim" not in text and "trader_registry" not in text


if __name__ == "__main__":
    raise SystemExit(main())
