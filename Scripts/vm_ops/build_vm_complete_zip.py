#!/usr/bin/env python3
"""Local PC only — one zip: code + secrets + installer."""
from __future__ import annotations

import configparser
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OPS = Path(__file__).resolve().parent
MANIFEST = OPS / "vm_complete_manifest.txt"
TEMP = ROOT / "Temp"
STAGING = TEMP / "vm_complete_staging"
ZIP_PATH = TEMP / "StrategyTrader-VM-COMPLETE.zip"

VM_TOKEN = r"C:\StrategyTrader\Trading\paper\schwab_token.json"
PC_PAPER = Path(os.environ.get("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading")) / "paper"
SCHWAB = ROOT / "schwab_token.json"
AWS_LINE = r'set "PATH=C:\Program Files\Amazon\AWSCLIV2;%PATH%"'


def _fail(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def _secrets() -> None:
    key = os.environ.get("TRADING_CONFIG_KEY", "").strip()
    if not key:
        _fail("TRADING_CONFIG_KEY not set on Local PC")

    cred = Path.home() / ".aws" / "credentials"
    parser = configparser.ConfigParser()
    parser.read(cred, encoding="utf-8")
    aws_id = aws_secret = ""
    for sec in parser.sections():
        aws_id = parser.get(sec, "aws_access_key_id", fallback="").strip()
        aws_secret = parser.get(sec, "aws_secret_access_key", fallback="").strip()
        if aws_id and aws_secret:
            break
    if not aws_id:
        _fail(f"No AWS keys in {cred}")

    schwab = SCHWAB if SCHWAB.is_file() else PC_PAPER / "schwab_token.json"
    if not schwab.is_file():
        _fail("Schwab token missing on Local PC")

    enc_src = TEMP / "settings_vm.enc"
    if not enc_src.is_file():
        os.environ["TRADING_SETTINGS_DIR"] = str(TEMP / "settings_vm_build")
        data = json.loads((PC_PAPER / "settings.json").read_text(encoding="utf-8"))
        data.setdefault("schwab", {})["token_path"] = VM_TOKEN
        build = Path(os.environ["TRADING_SETTINGS_DIR"])
        build.mkdir(parents=True, exist_ok=True)
        (build / "settings.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        from config_loader import encrypt_settings_file

        encrypt_settings_file(build / "settings.json", build / "settings.enc")
        shutil.copy2(build / "settings.enc", enc_src)

    paper = STAGING / "payload" / "Trading" / "paper"
    paper.mkdir(parents=True, exist_ok=True)
    shutil.copy2(enc_src, paper / "settings.enc")
    shutil.copy2(schwab, paper / "schwab_token.json")
    (paper / "aws_credentials.cmd").write_text(
        f"@echo off\r\nset AWS_ACCESS_KEY_ID={aws_id}\r\nset AWS_SECRET_ACCESS_KEY={aws_secret}\r\n",
        encoding="utf-8",
    )
    (STAGING / "payload" / "vm_env.cmd").write_text(
        "\r\n".join(
            [
                "@echo off",
                AWS_LINE,
                "set TRADING_ROOT=C:\\StrategyTrader\\Trading",
                "set ALPACA_STRATEGY_OFFSET=98985.32",
                "set AWS_DEFAULT_REGION=us-east-1",
                f"set TRADING_CONFIG_KEY={key}",
                "call C:\\StrategyTrader\\Trading\\paper\\aws_credentials.cmd",
            ]
        )
        + "\r\n",
        encoding="utf-8",
    )


def build() -> Path:
    staging = TEMP / f"vm_complete_staging_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    staging.mkdir(parents=True, exist_ok=True)
    global STAGING
    STAGING = staging

    repo = STAGING / "payload" / "Strategy_Trader"
    repo.mkdir(parents=True)
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        src = ROOT / line
        if not src.is_file():
            _fail(f"Missing manifest file: {line}")
        dst = repo / line
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    _secrets()

    copies = [
        ("install_vm.py", OPS / "install_vm.py"),
        ("vm_verify_keys.py", OPS / "vm_verify_keys.py"),
        ("vm_reinstate_runtime.py", OPS / "vm_reinstate_runtime.py"),
        ("RUNTIME_MANIFEST.txt", MANIFEST),
        ("vm_paths.py", OPS / "vm_paths.py"),
        ("install_trader_schedule.ps1", OPS / "install_trader_schedule.ps1"),
        ("HANDOFF.txt", ROOT / "Documentation" / "VM_COMPLETE_HANDOFF.txt"),
    ]
    for dest_name, src in copies:
        if src.is_file():
            shutil.copy2(src, STAGING / dest_name)

    (STAGING / "REINSTATE.bat").write_text(
        "@echo off\r\ncd /d \"%~dp0\"\r\npy vm_reinstate_runtime.py\r\nif errorlevel 1 pause\r\nexit /b %ERRORLEVEL%\r\n",
        encoding="utf-8",
    )

    (STAGING / "INSTALL.bat").write_text(
        "@echo off\r\ncd /d \"%~dp0\"\r\npy install_vm.py %*\r\nif errorlevel 1 pause\r\nexit /b %ERRORLEVEL%\r\n",
        encoding="utf-8",
    )

    if ZIP_PATH.is_file():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(STAGING.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(STAGING).as_posix())

    print(f"\nBuilt: {ZIP_PATH}")
    print(f"Size:  {ZIP_PATH.stat().st_size:,} bytes")
    print("\nPaper VM: copy zip to Desktop, Extract All, double-click INSTALL.bat")
    return ZIP_PATH


if __name__ == "__main__":
    os.chdir(ROOT)
    build()
