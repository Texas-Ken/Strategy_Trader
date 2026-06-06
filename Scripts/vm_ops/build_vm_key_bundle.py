#!/usr/bin/env python3
"""Local PC only — builds Temp/VM_KEY_BUNDLE.zip (secrets only, no ops scripts)."""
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
TEMP = ROOT / "Temp"
BUNDLE_DIR = TEMP / "vm_key_bundle"
ZIP_PATH = TEMP / "VM_KEY_BUNDLE.zip"

VM_TOKEN_PATH = r"C:\StrategyTrader\Trading\paper\schwab_token.json"
VM_PAPER = r"C:\StrategyTrader\Trading\paper"
VM_REPO = r"C:\StrategyTrader\Strategy_Trader"
PC_PAPER = Path(os.environ.get("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading")) / "paper"
PC_SETTINGS_JSON = PC_PAPER / "settings.json"
PC_VM_SETTINGS_ENC = TEMP / "settings_vm.enc"
SCHWAB_PC = ROOT / "schwab_token.json"
AWS_PATH_LINE = r'set "PATH=C:\Program Files\Amazon\AWSCLIV2;%PATH%"'


def _fail(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def _read_aws_creds() -> tuple[str, str]:
    cred_path = Path.home() / ".aws" / "credentials"
    if not cred_path.is_file():
        _fail(f"AWS credentials not found: {cred_path}")
    parser = configparser.ConfigParser()
    parser.read(cred_path, encoding="utf-8")
    for section in parser.sections():
        key = parser.get(section, "aws_access_key_id", fallback="").strip()
        secret = parser.get(section, "aws_secret_access_key", fallback="").strip()
        if key and secret:
            return key, secret
    _fail(f"No access key pair in {cred_path}")


def _ensure_vm_settings_enc() -> Path:
    """Build VM settings.enc from current PC paper settings (WQA keys + VM Schwab path)."""
    sys.path.insert(0, str(ROOT))
    from config_loader import encrypt_settings_file, load_settings

    work = TEMP / "settings_vm_build"
    work.mkdir(parents=True, exist_ok=True)
    os.environ["TRADING_SETTINGS_DIR"] = str(PC_PAPER)
    data = load_settings(PC_PAPER)
    data.setdefault("schwab", {})["token_path"] = VM_TOKEN_PATH
    plain = work / "settings.json"
    plain.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.environ["TRADING_SETTINGS_DIR"] = str(work)
    encrypt_settings_file(plain, work / "settings.enc")
    shutil.copy2(work / "settings.enc", PC_VM_SETTINGS_ENC)
    return PC_VM_SETTINGS_ENC


def build() -> Path:
    trading_key = os.environ.get("TRADING_CONFIG_KEY", "").strip()
    if not trading_key:
        _fail("TRADING_CONFIG_KEY not set (Local PC User env).")

    aws_id, aws_secret = _read_aws_creds()
    schwab_src = SCHWAB_PC if SCHWAB_PC.is_file() else PC_PAPER / "schwab_token.json"
    if not schwab_src.is_file():
        _fail(f"Schwab token not found at {schwab_src}")

    settings_enc = _ensure_vm_settings_enc()
    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR, ignore_errors=True)
    paper_dir = BUNDLE_DIR / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(settings_enc, paper_dir / "settings.enc")
    shutil.copy2(schwab_src, paper_dir / "schwab_token.json")
    (paper_dir / "aws_credentials.cmd").write_text(
        f"@echo off\r\n"
        f'set "AWS_ACCESS_KEY_ID={aws_id}"\r\n'
        f'set "AWS_SECRET_ACCESS_KEY={aws_secret}"\r\n',
        encoding="utf-8",
    )
    (BUNDLE_DIR / "vm_env.cmd").write_text(
        "\r\n".join(
            [
                "@echo off",
                AWS_PATH_LINE,
                'set "TRADING_ROOT=C:\\StrategyTrader\\Trading"',
                'set "ALPACA_STRATEGY_OFFSET=98985.32"',
                'set "AWS_DEFAULT_REGION=us-east-1"',
                f'set "TRADING_CONFIG_KEY={trading_key}"',
                "call C:\\StrategyTrader\\Trading\\paper\\aws_credentials.cmd",
            ]
        )
        + "\r\n",
        encoding="utf-8",
    )
    (BUNDLE_DIR / "manifest.json").write_text(
        json.dumps(
            {
                "built_utc": datetime.now(timezone.utc).isoformat(),
                "vm_repo": VM_REPO,
                "vm_paper": VM_PAPER,
                "paper_account": "PA3WHHNVWWQA",
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    ops = ROOT / "Scripts" / "vm_ops"
    bundle_scripts = BUNDLE_DIR / "Scripts"
    bundle_scripts.mkdir(parents=True, exist_ok=True)
    for rel in (
        "start_trader_window.cmd",
    ):
        src = ROOT / "Scripts" / rel
        if src.is_file():
            shutil.copy2(src, bundle_scripts / rel)
    start_paper = ROOT / "Start_PAPER.cmd"
    if start_paper.is_file():
        shutil.copy2(start_paper, BUNDLE_DIR / "Start_PAPER.cmd")
    merger = ROOT / "Scripts" / "merge_wt_profiles.py"
    if merger.is_file():
        shutil.copy2(merger, bundle_scripts / "merge_wt_profiles.py")
    for name in (
        "seed_vm_keys.py",
        "vm_verify_keys.py",
        "install_paper_desktop_shortcut.ps1",
        "INSTALL_VM_PAPER_SHORTCUT.bat",
        "APPLY_VM_PAPER.bat",
        "SEED_VM_KEYS.bat",
    ):
        src = ops / name
        if src.is_file():
            shutil.copy2(src, BUNDLE_DIR / name)
    seed_bat = BUNDLE_DIR / "SEED_VM_KEYS.bat"
    if seed_bat.is_file():
        seed_bat.write_text(
            "@echo off\r\n"
            "cd /d \"%~dp0\"\r\n"
            "py \"%~dp0seed_vm_keys.py\"\r\n"
            "exit /b %ERRORLEVEL%\r\n",
            encoding="utf-8",
        )
    readme = BUNDLE_DIR / "README.txt"
    readme.write_text(
        "\r\n".join(
            [
                "VM KEY BUNDLE — Paper WQA (PA3WHHNVWWQA)",
                "",
                "1. Copy VM_KEY_BUNDLE.zip to VM: C:\\StrategyTrader\\inbound\\",
                "2. Extract to Desktop (or any folder)",
                "3. Double-click APPLY_VM_PAPER.bat",
                "4. Desktop shortcut: PAPER - Strategy Trader",
                "",
                "Stop paper on your PC before starting on VM.",
            ]
        )
        + "\r\n",
        encoding="utf-8",
    )

    if ZIP_PATH.is_file():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(BUNDLE_DIR.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(BUNDLE_DIR).as_posix())

    print(f"Built: {ZIP_PATH}")
    print(f"Folder: {BUNDLE_DIR}")
    print("Copy zip to VM, extract, double-click APPLY_VM_PAPER.bat")
    print("Creates Desktop shortcut: PAPER - Strategy Trader")
    return ZIP_PATH


if __name__ == "__main__":
    os.chdir(ROOT)
    build()
