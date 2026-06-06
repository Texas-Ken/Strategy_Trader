"""
Interactive setup for Trading/paper and Trading/live settings.json.

Each lane file has one "broker" block (api_key + secret_key only).
Run:  python setup_settings.py
      python manage_config.py setup-keys
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

from config_loader import (
    TRADING_ROOT,
    encrypt_settings_file,
    refresh_settings_path_globals,
    validate_settings,
)

SHARED_SECTIONS = ("notifier", "git_config", "schwab", "system", "key_last_rotated")


def _read_json(path: Path) -> Dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _template_data() -> Dict[str, Any]:
    """Reuse shared sections from any existing settings file."""
    candidates = [
        TRADING_ROOT / "paper" / "settings.json",
        TRADING_ROOT / "live" / "settings.json",
        TRADING_ROOT / "settings.combined.backup.json",
        TRADING_ROOT / "settings.json",
    ]
    for path in candidates:
        data = _read_json(path)
        if not data:
            continue
        base: Dict[str, Any] = {}
        for sec in SHARED_SECTIONS:
            if sec in data:
                base[sec] = data[sec]
        if base:
            return base
    return {"key_last_rotated": ""}


def _prompt_yes_no(prompt: str, default: bool = False) -> bool:
    suffix = " [Y/n]: " if default else " [y/N]: "
    raw = input(prompt + suffix).strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes")


def _prompt_keys(lane: str) -> Dict[str, str]:
    print()
    print(f"--- {lane.upper()} Alpaca API keys ---")
    print(f"    (from Alpaca dashboard → {'Paper' if lane == 'paper' else 'Live'} account → API Keys)")
    api_key = input("  API key: ").strip()
    secret = input("  Secret key: ").strip()
    if not api_key or not secret:
        raise ValueError(f"{lane}: both api_key and secret_key are required.")
    return {"api_key": api_key, "secret_key": secret}


def _write_lane(lane: str, broker: Dict[str, str]) -> Path:
    lane_dir = TRADING_ROOT / lane
    lane_dir.mkdir(parents=True, exist_ok=True)
    out = _template_data()
    out["broker"] = broker
    path = lane_dir / "settings.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    validate_settings(out)
    return path


def _sync_lane_for_trader(lane: str) -> None:
    """
    Trader reads settings.enc if it exists, else settings.json.
    After you save .json, refresh .enc automatically (you never 'do' encryption yourself).
    If encryption is not configured on this PC, remove stale .enc so .json is used.
    """
    lane_dir = TRADING_ROOT / lane
    enc_path = lane_dir / "settings.enc"
    os.environ["TRADING_SETTINGS_DIR"] = str(lane_dir)
    refresh_settings_path_globals()
    plain, enc = lane_dir / "settings.json", enc_path
    if not plain.exists():
        return
    from config_loader import _get_fernet

    if _get_fernet() is not None:
        encrypt_settings_file(src_path=plain, dst_path=enc)
        print(f"  Trader will use: {enc}")
    else:
        if enc_path.exists():
            enc_path.unlink()
        print(f"  Trader will use: {plain}  (no encryption key on this PC)")


def run_setup(lane: str | None = None) -> None:
    if len(sys.argv) > 1:
        lane = sys.argv[1]
    lane = (lane or "").strip().lower()
    if lane == "paper":
        do_paper, do_live = True, False
    elif lane == "live":
        do_paper, do_live = False, True
    else:
        do_paper = _prompt_yes_no("Paper keys?", default=True)
        do_live = _prompt_yes_no("Live keys (real money)?", default=False)

    if not do_paper and not do_live:
        print("Nothing to do.")
        return

    written: list[str] = []

    if do_paper:
        broker = _prompt_keys("paper")
        path = _write_lane("paper", broker)
        print(f"  Saved: {path}")
        written.append("paper")

    if do_live:
        broker = _prompt_keys("live")
        path = _write_lane("live", broker)
        print(f"  Saved: {path}")
        written.append("live")

    for ln in written:
        _sync_lane_for_trader(ln)

    print("Done.")


if __name__ == "__main__":
    try:
        arg = sys.argv[1] if len(sys.argv) > 1 else None
        run_setup(arg)
    except (ValueError, KeyError, RuntimeError) as exc:
        print(f"\nSetup failed: {exc}", file=sys.stderr)
        sys.exit(1)
