#!/usr/bin/env python3
"""Paper VM — ensure runtime modules from manifest exist under Strategy_Trader."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO = Path(r"C:\StrategyTrader\Strategy_Trader")
SETUP = Path(__file__).resolve().parent
MANIFEST = SETUP / "RUNTIME_MANIFEST.txt"
PAYLOAD = SETUP / "payload" / "Strategy_Trader"


def main() -> int:
    if not MANIFEST.is_file():
        print(f"FAIL: missing {MANIFEST}", file=sys.stderr)
        return 1
    if not REPO.is_dir():
        print(f"FAIL: missing {REPO}", file=sys.stderr)
        return 1

    missing = []
    patched = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        rel = line.strip().replace("/", "\\")
        if not rel or rel.startswith("#"):
            continue
        dest = REPO / rel
        if dest.is_file():
            continue
        src = PAYLOAD / rel
        if src.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            patched.append(rel)
        else:
            missing.append(rel)

    for name in patched:
        print(f"[PATCH] {name}")
    for name in missing:
        print(f"[MISSING] {name} — copy from Local PC Strategy_Trader\\{name}")

    if missing:
        print("\nFAIL: copy missing files, then start_trader paper", file=sys.stderr)
        return 1
    print("\nOK: runtime files present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
