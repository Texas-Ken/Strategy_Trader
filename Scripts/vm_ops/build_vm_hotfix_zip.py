#!/usr/bin/env python3
"""Local PC only — build StrategyTrader-VM-HOTFIX.zip (no git, no VM code edits)."""
from __future__ import annotations

import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OPS = Path(__file__).resolve().parent
MANIFEST = OPS / "vm_hotfix_manifest.txt"
TEMP = ROOT / "Temp"
ZIP_PATH = TEMP / "StrategyTrader-VM-HOTFIX.zip"


def _fail(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def build() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    staging = TEMP / f"vm_hotfix_staging_{stamp}"
    if staging.exists():
        shutil.rmtree(staging)
    payload = staging / "payload" / "Strategy_Trader"
    payload.mkdir(parents=True)

    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        rel = line.strip().replace("/", "\\")
        if not rel or rel.startswith("#"):
            continue
        src = ROOT / rel
        if not src.is_file():
            _fail(f"Missing: {rel}")
        dst = payload / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for name in (
        "apply_vm_hotfix.py",
        "vm_hotfix_manifest.txt",
        "vm_verify_keys.py",
        "vm_paths.py",
        "verify_vm_schedule.ps1",
    ):
        src = OPS / name
        if src.is_file():
            shutil.copy2(src, staging / name)

    (staging / "APPLY_HOTFIX.bat").write_text(
        "@echo off\r\n"
        "cd /d \"%~dp0\"\r\n"
        "py apply_vm_hotfix.py\r\n"
        "if errorlevel 1 pause\r\n"
        "exit /b %ERRORLEVEL%\r\n",
        encoding="utf-8",
    )

    (staging / "README_HOTFIX.txt").write_text(
        "Paper VM — 2026-05-26 startup hotfix\r\n"
        "1. Copy this zip to the VM Desktop\r\n"
        "2. Extract All\r\n"
        "3. Double-click APPLY_HOTFIX.bat (no manual file edits)\r\n"
        "4. start_trader paper\r\n",
        encoding="utf-8",
    )

    TEMP.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.is_file():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(staging).as_posix())

    shutil.rmtree(staging, ignore_errors=True)
    print(f"\nBuilt: {ZIP_PATH}")
    print(f"Size:  {ZIP_PATH.stat().st_size:,} bytes")
    return ZIP_PATH


if __name__ == "__main__":
    build()
