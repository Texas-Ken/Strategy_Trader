"""
Versioned trader registry — Paper/Live + Alpaca/Schwab with archive on promote.

Layout:
  Traders/alpaca/paper/Paper_Alpaca_Trader_v{version}_{YYYYMMDD_HHMMSS}.py
  Traders/alpaca/live/Live_Alpaca_Trader_v{version}_{YYYYMMDD_HHMMSS}.py
  Traders/schwab/paper/Paper_Schwab_Trader_v{version}_{YYYYMMDD_HHMMSS}.py
  Traders/schwab/live/Live_Schwab_Trader_v{version}_{YYYYMMDD_HHMMSS}.py

ACTIVE.json in each lane folder points at the current file.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

Engine = Literal["alpaca", "schwab"]
Lane = Literal["paper", "live"]

ROOT = Path(__file__).resolve().parent
TRADERS = ROOT / "Traders"

_PREFIX = {
    ("alpaca", "paper"): "Paper_Alpaca_Trader",
    ("alpaca", "live"): "Live_Alpaca_Trader",
    ("schwab", "paper"): "Paper_Schwab_Trader",
    ("schwab", "live"): "Live_Schwab_Trader",
}


def _live_worktree_root() -> Path:
    if (ROOT / "Traders" / "alpaca" / "live" / "ACTIVE.json").exists():
        return ROOT
    sibling = ROOT.parent / "Strategy_Trader_Live"
    if sibling.is_dir():
        return sibling
    return ROOT


def _lane_root(engine: Engine, lane: Lane) -> Path:
    if engine == "alpaca" and lane == "live":
        return _live_worktree_root() / "Traders" / "alpaca" / "live"
    return TRADERS / engine / lane


def _active_json(engine: Engine, lane: Lane) -> Path:
    return _lane_root(engine, lane) / "ACTIVE.json"


def _archive_dir(engine: Engine, lane: Lane) -> Path:
    return _lane_root(engine, lane) / "archive"


def read_active(engine: Engine, lane: Lane) -> dict:
    path = _active_json(engine, lane)
    if not path.exists():
        raise FileNotFoundError(f"No ACTIVE.json for {engine}/{lane}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def active_file_path(engine: Engine, lane: Lane) -> Path:
    meta = read_active(engine, lane)
    rel = meta.get("file") or meta.get("filename")
    if not rel:
        raise ValueError(f"ACTIVE.json missing file: {_active_json(engine, lane)}")
    p = _lane_root(engine, lane) / rel
    if not p.exists():
        raise FileNotFoundError(f"Active trader missing: {p}")
    return p


def active_display_name(engine: Engine, lane: Lane) -> str:
    try:
        meta = read_active(engine, lane)
        return str(meta.get("file") or f"{_PREFIX[(engine, lane)]}_v{meta.get('version', '?')}")
    except (FileNotFoundError, ValueError, KeyError):
        return _PREFIX.get((engine, lane), "trader")


def active_version(engine: Engine, lane: Lane) -> str:
    try:
        return str(read_active(engine, lane).get("version") or "?")
    except (FileNotFoundError, ValueError):
        path = active_file_path(engine, lane) if _active_json(engine, lane).exists() else None
        if path and path.exists():
            return _version_from_text(path.read_text(encoding="utf-8"), engine)
        return "?"


def _version_from_text(text: str, engine: Engine) -> str:
    if engine == "alpaca":
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', text)
    else:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise ValueError(f"Cannot read version for {engine}")
    return m.group(1)


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def versioned_filename(engine: Engine, lane: Lane, version: str, stamp: str | None = None) -> str:
    prefix = _PREFIX[(engine, lane)]
    ver = version.replace("/", "_")
    return f"{prefix}_v{ver}_{stamp or _stamp()}.py"


def register_trader(
    engine: Engine,
    lane: Lane,
    source: Path,
    *,
    version: str | None = None,
    ken_approved: bool = False,
    note: str = "",
) -> Path:
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(source)

    text = source.read_text(encoding="utf-8")
    ver = version or _version_from_text(text, engine)
    lane_root = _lane_root(engine, lane)
    lane_root.mkdir(parents=True, exist_ok=True)
    archive = _archive_dir(engine, lane)
    archive.mkdir(parents=True, exist_ok=True)

    active_path = _active_json(engine, lane)
    if active_path.exists():
        old = read_active(engine, lane)
        old_name = old.get("file") or old.get("filename")
        if old_name:
            old_file = lane_root / old_name
            if old_file.exists():
                dest = archive / old_name
                if dest.exists():
                    dest.unlink()
                shutil.move(str(old_file), str(dest))
                print(f"  archived {old_name}")

    fname = versioned_filename(engine, lane, ver)
    dest = lane_root / fname
    shutil.copy2(source, dest)

    meta = {
        "engine": engine,
        "lane": lane,
        "file": fname,
        "version": ver,
        "registered_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ken_approved": bool(ken_approved),
        "note": note[:500],
    }
    active_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"OK: {engine}/{lane} v{ver} -> {dest}")
    return dest


def load_trader_module(engine: Engine, lane: Lane, module_name: str | None = None):
    path = active_file_path(engine, lane)
    mod_name = module_name or ("Alpaca_Trader" if engine == "alpaca" else "schwab_trader_engine")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_active_alpaca_trader(lane: Lane) -> int:
    root = _live_worktree_root() if lane == "live" else ROOT
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    os.chdir(root)
    mod = load_trader_module("alpaca", lane, "Alpaca_Trader")
    import threading

    quit_thread = threading.Thread(target=mod._watch_for_quit, daemon=True)
    quit_thread.start()
    mod.run()
    return 0


def schwab_lane_from_env() -> Lane:
    raw = os.environ.get("SCHWAB_TRADER_LANE", "").strip().lower()
    if raw in ("paper", "live"):
        return raw  # type: ignore[return-value]
    if os.environ.get("SCHWAB_EXECUTION_ENABLED", "").strip().lower() in ("1", "true", "yes"):
        return "live"
    return "paper"


def resolve_alpaca_trader_path(lane: Lane | None = None) -> Path:
    if lane is None:
        lane = os.environ.get("TRADING_ENV", "paper").strip().lower()  # type: ignore[assignment]
        if lane not in ("paper", "live"):
            lane = "paper"
    return active_file_path("alpaca", lane)  # type: ignore[arg-type]
