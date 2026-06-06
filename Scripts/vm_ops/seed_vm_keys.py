#!/usr/bin/env python3
"""Install secrets from extracted VM_KEY_BUNDLE folder (run on Paper VM)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_REPO = Path(r"C:\StrategyTrader\Strategy_Trader")
DEFAULT_PAPER = Path(r"C:\StrategyTrader\Trading\paper")
BUNDLE = Path(__file__).resolve().parent


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    print(f"  -> {dst}")


def main() -> int:
    bundle = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else BUNDLE
    manifest_path = bundle / "manifest.json"
    if not manifest_path.is_file():
        print(f"ERROR: run from extracted bundle folder (missing {manifest_path})")
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    repo = Path(manifest.get("vm_repo", DEFAULT_REPO))
    paper = Path(manifest.get("vm_paper", DEFAULT_PAPER))

    print("\n=== SEED VM KEYS ===\n")
    print(f"Bundle: {bundle}")
    print(f"Repo:   {repo}")
    print(f"Paper:  {paper}\n")

    required = [
        bundle / "paper" / "settings.enc",
        bundle / "paper" / "schwab_token.json",
        bundle / "paper" / "aws_credentials.cmd",
        bundle / "vm_env.cmd",
    ]
    for path in required:
        if not path.is_file():
            print(f"ERROR: missing bundle file {path.name}")
            return 1

    print("Installing files...")
    _copy(bundle / "paper" / "settings.enc", paper / "settings.enc")
    _copy(bundle / "paper" / "schwab_token.json", paper / "schwab_token.json")
    _copy(bundle / "paper" / "aws_credentials.cmd", paper / "aws_credentials.cmd")
    _copy(bundle / "vm_env.cmd", repo / "vm_env.cmd")

    start_paper_src = bundle / "Start_PAPER.cmd"
    if start_paper_src.is_file():
        _copy(start_paper_src, repo / "Start_PAPER.cmd")

    launcher_src = bundle / "Scripts" / "start_trader_window.cmd"
    launcher_dst = repo / "Scripts" / "start_trader_window.cmd"
    if launcher_src.is_file():
        _copy(launcher_src, launcher_dst)

    verify_py = bundle / "vm_verify_keys.py"
    if verify_py.is_file():
        (repo / "Scripts" / "vm_ops").mkdir(parents=True, exist_ok=True)
        _copy(verify_py, repo / "Scripts" / "vm_ops" / "vm_verify_keys.py")
        env = os.environ.copy()
        cmd = f'call "{repo / "vm_env.cmd"}" && py "{verify_py}"'
        rc = subprocess.call(cmd, cwd=str(repo), shell=True, env=env)
        if rc != 0:
            print("\nSeed installed but verification failed — check output above.")
            return rc
    else:
        print("WARN: vm_verify_keys.py not in repo — skip auto-verify")

    print("\n=== VM KEYS SEEDED OK ===")
    print('Optional: run install_paper_desktop_shortcut.ps1 or APPLY_VM_PAPER.bat')
    return 0


if __name__ == "__main__":
    sys.exit(main())
