#!/usr/bin/env python3
"""Promote paper Alpaca ACTIVE -> new Live_Alpaca_Trader version in Strategy_Trader_Live."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT.parent / "Strategy_Trader_Live"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader_registry import active_file_path, read_active, register_trader  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Promote paper Alpaca trader to live worktree.")
    p.add_argument("--approved", action="store_true", help="Ken approved promote")
    p.add_argument("--note", default="", help="Promote note")
    args = p.parse_args()
    if not args.approved:
        print("ERROR: pass --approved", file=sys.stderr)
        return 1
    if not LIVE.is_dir():
        print(f"ERROR: missing {LIVE}", file=sys.stderr)
        return 1

    paper_src = active_file_path("alpaca", "paper")
    meta = read_active("alpaca", "paper")
    print(f"Promote paper v{meta.get('version')} -> live worktree")

    (LIVE / "Traders" / "alpaca" / "live").mkdir(parents=True, exist_ok=True)
    registry = ROOT / "trader_registry.py"
    if registry.is_file():
        shutil.copy2(registry, LIVE / "trader_registry.py")

    register_trader(
        "alpaca",
        "live",
        paper_src,
        version=meta.get("version"),
        ken_approved=True,
        note=args.note or f"promote from paper {meta.get('file')}",
    )
    _install_live_launchers()
    print("OK: live Alpaca promoted. Restart live trader after Ken confirms startup log.")
    return 0


def _install_live_launchers() -> None:
    live_alpaca = '''"""Launch active Live Alpaca trader (Traders/alpaca/live/ACTIVE.json)."""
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
'''
    compat = '''"""Compat entry — live lane only (see Live_Alpaca_Trader.py)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ["TRADING_ENV"] = "live"

from trader_registry import run_active_alpaca_trader  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(run_active_alpaca_trader("live") or 0)
'''
    (LIVE / "Live_Alpaca_Trader.py").write_text(live_alpaca, encoding="utf-8")
    (LIVE / "Alpaca_Trader.py").write_text(compat, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
