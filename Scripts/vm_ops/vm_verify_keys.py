#!/usr/bin/env python3
"""Verify VM secrets — standalone (no vm_paths required)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(r"C:\StrategyTrader\Strategy_Trader")
PAPER = Path(r"C:\StrategyTrader\Trading\paper")

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def check(name: str, ok: bool, detail: str = "") -> bool:
    tag = "OK" if ok else "FAIL"
    line = f"[{tag}] {name}"
    if detail:
        line += f": {detail}"
    print(line)
    return ok


def _aws_exe() -> str | None:
    for path in (
        r"C:\Program Files\Amazon\AWSCLIV2\aws.exe",
        r"C:\Program Files (x86)\Amazon\AWSCLIV2\aws.exe",
    ):
        if os.path.isfile(path):
            return path
    return shutil.which("aws")


def main() -> int:
    os.environ.setdefault("TRADING_SETTINGS_DIR", str(PAPER))
    os.environ.setdefault("TRADING_ROOT", str(PAPER.parent))
    os.chdir(REPO)

    print("\n=== VM KEY VERIFY ===\n")
    all_ok = True

    for fname in ("settings.enc", "schwab_token.json", "aws_credentials.cmd"):
        p = PAPER / fname
        all_ok &= check(fname, p.is_file(), str(p) if p.is_file() else "missing")

    tc = REPO / "trader_contract.py"
    all_ok &= check("trader_contract.py", tc.is_file(), str(tc) if tc.is_file() else "copy from Local PC")

    key = os.environ.get("TRADING_CONFIG_KEY", "").strip()
    all_ok &= check("TRADING_CONFIG_KEY", bool(key), "vm_env.cmd in repo root")

    try:
        from config_loader import load_settings
        from schwab_token_backup import validate_token_file

        settings = load_settings()
        check("settings.enc decrypt", True)
        tp = settings.get("schwab", {}).get("token_path", "")
        ok, msg = validate_token_file(tp)
        all_ok &= check("Schwab token", ok, f"{tp} — {msg}")
        if ok:
            try:
                from schwab_data import run_startup_schwab_token_check

                run_startup_schwab_token_check(settings)
                check("Schwab API", True)
            except Exception as exc:
                check("Schwab API", False, f"WARN only — {exc}")
    except Exception as exc:
        all_ok &= check("settings / Schwab", False, str(exc))

    aws_bin = _aws_exe()
    if not aws_bin:
        all_ok &= check("AWS CLI", False, "run VM_FINISH_SETUP.bat")
    else:
        aws = subprocess.run(
            [aws_bin, "sts", "get-caller-identity"],
            capture_output=True,
            text=True,
        )
        if aws.returncode == 0:
            print("[OK] AWS identity:")
            print(aws.stdout.strip())
        else:
            all_ok &= check("AWS keys", False, (aws.stderr or aws.stdout).strip())

    print()
    if all_ok:
        print("=== ALL KEY CHECKS PASSED ===")
        return 0
    print("=== FIX FAILURES ABOVE ===")
    return 1


if __name__ == "__main__":
    sys.exit(main())
