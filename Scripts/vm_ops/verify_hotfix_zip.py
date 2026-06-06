#!/usr/bin/env python3
"""Local PC only — verify StrategyTrader-VM-HOTFIX.zip contents (no guesses)."""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

ZIP = Path(__file__).resolve().parent.parent.parent / "Temp" / "StrategyTrader-VM-HOTFIX.zip"
REQUIRED = (
    "payload/Strategy_Trader/trader_contract.py",
    "payload/Strategy_Trader/schwab_data.py",
    "payload/Strategy_Trader/Scripts/trader_process_guard.py",
    "vm_paths.py",
    "apply_vm_hotfix.py",
)


def main() -> int:
    if not ZIP.is_file():
        print(f"FAIL: zip not found: {ZIP}")
        return 1
    z = zipfile.ZipFile(ZIP)
    names = set(z.namelist())
    ok = True
    for rel in REQUIRED:
        hit = rel in names
        print(f"[{'OK' if hit else 'FAIL'}] {rel}")
        ok &= hit
    ver = re.search(
        rb'__version__\s*=\s*["\']([^"\']+)',
        z.read("payload/Strategy_Trader/schwab_data.py"),
    )
    print(f"[{'OK' if ver and ver.group(1) == b'1.0.7' else 'FAIL'}] schwab __version__ = {ver.group(1).decode() if ver else '?'}")
    ok &= bool(ver and ver.group(1) == b"1.0.7")
    tc = z.read("payload/Strategy_Trader/trader_contract.py").decode()
    has = "framework_working_balance" in tc
    print(f"[{'OK' if has else 'FAIL'}] trader_contract has framework_working_balance")
    ok &= has
    print("\nZIP VERIFY PASSED" if ok else "\nZIP VERIFY FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
