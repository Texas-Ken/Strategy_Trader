#!/usr/bin/env python3
"""Apply StrategyTrader-VM-HOTFIX.zip payload — run on Paper VM only (double-click APPLY_HOTFIX.bat)."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(r"C:\StrategyTrader")
REPO = ROOT / "Strategy_Trader"
PAYLOAD = Path(__file__).resolve().parent / "payload" / "Strategy_Trader"
MANIFEST = Path(__file__).resolve().parent / "vm_hotfix_manifest.txt"


def fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def main() -> int:
    print("\n=== STRATEGY TRADER VM HOTFIX ===\n")
    if not PAYLOAD.is_dir():
        fail("payload\\Strategy_Trader missing — re-extract the zip")
    if not REPO.is_dir():
        fail(f"{REPO} not found — run full INSTALL.bat first")

    copied = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        rel = line.strip().replace("/", "\\")
        if not rel or rel.startswith("#"):
            continue
        src = PAYLOAD / rel
        if not src.is_file():
            fail(f"missing in zip: {rel}")
        dst = REPO / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(rel)
        print(f"[OK] {rel}")

    for lane in ("paper", "live"):
        lock = ROOT / "Trading" / lane / ".strategy_trader.lock"
        if lock.is_file():
            lock.unlink(missing_ok=True)
            print(f"[OK] removed obsolete lock {lock}")

    hotfix_dir = Path(__file__).resolve().parent
    verify = hotfix_dir / "vm_verify_keys.py"
    if verify.is_file():
        import subprocess

        print("\n--- key verify ---")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(hotfix_dir) + os.pathsep + env.get("PYTHONPATH", "")
        rc = subprocess.call([sys.executable, str(verify)], cwd=str(REPO), env=env)
        if rc != 0:
            print(
                "WARN: key verify failed — hotfix files are in place; "
                "check Trading\\paper secrets before start_trader.",
                file=sys.stderr,
            )
    else:
        print("\n--- key verify skipped (vm_verify_keys.py not in zip) ---")

    print(f"\n=== HOTFIX OK ({len(copied)} files) ===")
    print("Start: cd C:\\StrategyTrader\\Strategy_Trader && start_trader paper")
    print("Expect: schwab_data v1.0.7, no lock file, process guard only.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
