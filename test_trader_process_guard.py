"""Tests for Scripts/trader_process_guard.py"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
GUARD_PY = ROOT / "Scripts" / "trader_process_guard.py"


def _load(settings_dir: Path, lane: str):
    import importlib.util

    os.environ["TRADING_SETTINGS_DIR"] = str(settings_dir)
    os.environ["TRADING_ENV"] = lane
    os.environ.pop("TRADER_GUARD", None)
    spec = importlib.util.spec_from_file_location("trader_process_guard", GUARD_PY)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    sys.argv = ["", "check", lane]
    return mod


def test_check_ok_when_no_process():
    with tempfile.TemporaryDirectory() as tmp:
        mod = _load(Path(tmp), "paper")
        with patch.object(mod, "_running_trader_processes", return_value=[]):
            assert mod.check() == 0


def test_check_skip_when_running():
    with tempfile.TemporaryDirectory() as tmp:
        mod = _load(Path(tmp), "paper")
        with patch.object(mod, "_running_trader_processes", return_value=[(999, "Alpaca_Trader.py")]):
            assert mod.check() == 2


def test_obsolete_lock_removed():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        lock = d / ".strategy_trader.lock"
        lock.write_text("{}", encoding="utf-8")
        mod = _load(d, "paper")
        with patch.object(mod, "_running_trader_processes", return_value=[]):
            mod.check()
        assert not lock.is_file()


if __name__ == "__main__":
    test_check_ok_when_no_process()
    test_check_skip_when_running()
    test_obsolete_lock_removed()
    print("OK trader_process_guard")
