#!/usr/bin/env python3
"""Process guard (advise/skip), then run Alpaca_Trader — no lock file."""
from __future__ import annotations

import importlib.util
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD_PY = ROOT / "Scripts" / "trader_process_guard.py"
REGISTRY_PY = ROOT / "trader_registry.py"


def _load_registry():
    spec = importlib.util.spec_from_file_location("trader_registry", REGISTRY_PY)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {REGISTRY_PY}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_guard():
    spec = importlib.util.spec_from_file_location("trader_process_guard", GUARD_PY)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {GUARD_PY}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    lane = os.environ.get("TRADING_ENV", "paper").strip().lower()
    if lane not in ("paper", "live"):
        print(f"ERROR: TRADING_ENV must be paper or live (got {lane!r})", file=sys.stderr)
        return 2

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)

    guard = _load_guard()
    sys.argv = ["run_trader_locked.py", "check", lane]
    guard_code = guard.check()
    if guard_code == 2:
        print("Trader not started — Strategy Trader is already running.")
        return 0
    if guard_code != 0:
        return guard_code

    exit_code = 0
    try:
        registry = _load_registry()
        mod = registry.load_trader_module("alpaca", lane, "Alpaca_Trader")
        quit_thread = threading.Thread(target=mod._watch_for_quit, daemon=True)
        quit_thread.start()
        mod.run()
    except SystemExit as exc:
        exit_code = int(exc.code) if exc.code is not None else 0
    except Exception:
        exit_code = 1
        raise

    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(1)
