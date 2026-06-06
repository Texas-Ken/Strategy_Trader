#!/usr/bin/env python3
"""Compare Strategy_Trader (and optional Live) against Golden/*/files snapshots."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "Golden"
LIVE_ROOT = ROOT.parent / "Strategy_Trader_Live"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _golden_file(engine: str, rel: str) -> Path:
    name = Path(rel).name
    base = GOLDEN / engine / "files"
    if "Config/" in rel.replace("\\", "/"):
        return base / "Config" / name
    return base / name


def verify_engine(engine: str, *, include_live: bool) -> bool:
    release_path = GOLDEN / engine / "RELEASE.json"
    manifest_path = GOLDEN / engine / "MANIFEST.json"
    if not release_path.exists():
        print(f"FAIL {engine}: no RELEASE.json — run: py Scripts/update_golden_copy.py {engine} --approved")
        return False

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    release = json.loads(release_path.read_text(encoding="utf-8"))
    golden_ver = release.get("version", "?")
    print(f"=== {engine.upper()} golden v{golden_ver} ({release.get('updated_utc', '?')}) ===")

    ok = True
    for rel in manifest["files"]:
        rel_posix = rel.replace("\\", "/")
        src = ROOT / rel_posix
        gf = _golden_file(engine, rel)
        if not gf.exists():
            print(f"  MISSING golden file: {gf}")
            ok = False
            continue
        if not src.exists():
            print(f"  MISSING source: {src}")
            ok = False
            continue
        sh_src = _sha256(src)
        sh_gold = _sha256(gf)
        match = sh_src == sh_gold
        tag = "OK" if match else "DRIFT"
        print(f"  [{tag}] paper {rel}")
        if not match:
            ok = False

    if engine == "alpaca" and include_live:
        print("  --- live runner (Strategy_Trader_Live) ---")
        if not LIVE_ROOT.exists():
            print(f"  SKIP: no {LIVE_ROOT}")
        else:
            for rel in manifest["files"]:
                rel_posix = rel.replace("\\", "/")
                live_src = LIVE_ROOT / rel_posix
                gf = _golden_file(engine, rel)
                if not live_src.exists():
                    print(f"  [MISSING] live {rel}")
                    ok = False
                    continue
                if not gf.exists():
                    continue
                match = _sha256(live_src) == _sha256(gf)
                tag = "OK" if match else "DRIFT"
                print(f"  [{tag}] live {rel}")
                if not match:
                    ok = False

    if ok:
        print(f"PASS {engine}")
    else:
        print(f"FAIL {engine} — paper and/or live differ from golden")
    return ok


def main() -> int:
    p = argparse.ArgumentParser(description="Verify golden copy snapshots.")
    p.add_argument("engine", choices=("alpaca", "schwab", "all"))
    p.add_argument("--include-live", action="store_true", help="Alpaca: also check Strategy_Trader_Live")
    args = p.parse_args()
    engines = ("alpaca", "schwab") if args.engine == "all" else (args.engine,)
    include_live = args.include_live or args.engine == "all"
    results = [verify_engine(e, include_live=include_live and e == "alpaca") for e in engines]
    print()
    if all(results):
        print("ALL PASS")
        return 0
    print("SOME FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
