"""Tests for Scripts/trader_instance_lock.py (no trader import)."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCK_PY = ROOT / "Scripts" / "trader_instance_lock.py"


def _load_lock_module(settings_dir: Path, lane: str):
    os.environ["TRADING_SETTINGS_DIR"] = str(settings_dir)
    os.environ["TRADING_ENV"] = lane
    spec = importlib.util.spec_from_file_location("trader_instance_lock", LOCK_PY)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    sys.argv = ["", "acquire", lane]
    return mod


def _run(cmd: str, lane: str, settings_dir: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["TRADING_SETTINGS_DIR"] = str(settings_dir)
    env["TRADING_ENV"] = lane
    return subprocess.run(
        [sys.executable, str(LOCK_PY), cmd, lane],
        env=env,
        capture_output=True,
        text=True,
    )


def test_acquire_blocks_second_acquire_same_process():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        mod = _load_lock_module(d, "paper")
        assert mod.acquire() == 0
        assert mod.acquire() == 1
        mod.release()
        assert not (d / ".strategy_trader.lock").is_file()


def test_stale_lock_cleared_after_subprocess_exits():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        r1 = _run("acquire", "paper", d)
        assert r1.returncode == 0, r1.stderr
        r2 = _run("acquire", "paper", d)
        assert r2.returncode == 0, "stale lock from exited subprocess should be replaced"
        _run("release", "paper", d)


def test_release_clears_dead_holder_from_different_process():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        r1 = _run("acquire", "paper", d)
        assert r1.returncode == 0, r1.stderr
        r_rel = _run("release", "paper", d)
        assert r_rel.returncode == 0, r_rel.stderr
        assert not (d / ".strategy_trader.lock").is_file()


def test_paper_and_live_separate_locks():
    with tempfile.TemporaryDirectory() as tmp:
        paper = Path(tmp) / "paper"
        live = Path(tmp) / "live"
        paper.mkdir()
        live.mkdir()
        assert _run("acquire", "paper", paper).returncode == 0
        assert _run("acquire", "live", live).returncode == 0
        _run("release", "paper", paper)
        _run("release", "live", live)


if __name__ == "__main__":
    test_acquire_blocks_second_acquire_same_process()
    test_stale_lock_cleared_after_subprocess_exits()
    test_release_clears_dead_holder_from_different_process()
    test_paper_and_live_separate_locks()
    print("OK trader_instance_lock")
