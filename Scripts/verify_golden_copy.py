#!/usr/bin/env python3
"""Compare source trees against Golden/*/files snapshots."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from golden_utils import (
    GOLDEN_ENGINES,
    LIVE_ROOT,
    PAPER_ROOT,
    golden_mirror_path,
    manifest_source_root,
    resolve_manifest_files,
)

ROOT = PAPER_ROOT
GOLDEN = ROOT / "Golden"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _compare_pair(label: str, rel: str, src: Path, gf: Path) -> bool:
    if not gf.exists():
        print(f"  MISSING golden file: {gf}")
        return False
    if not src.exists():
        print(f"  MISSING source: {src}")
        return False
    match = _sha256(src) == _sha256(gf)
    tag = "OK" if match else "DRIFT"
    print(f"  [{tag}] {label} {rel}")
    return match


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

    src_root = manifest_source_root(manifest, ROOT)
    files_root = GOLDEN / engine / "files"
    rel_paths = resolve_manifest_files(manifest, src_root)
    label = "live" if engine.endswith("_live") else "paper"
    ok = True
    for rel in rel_paths:
        rel_posix = rel.replace("\\", "/")
        src = src_root / rel_posix
        gf = golden_mirror_path(files_root, rel_posix)
        if not _compare_pair(label, rel_posix, src, gf):
            ok = False

    if engine == "alpaca" and include_live:
        live_files = manifest.get("live_compare_files") or []
        print("  --- live runner (Strategy_Trader_Live) shared files only ---")
        if not LIVE_ROOT.exists():
            print(f"  SKIP: no {LIVE_ROOT}")
        elif not live_files:
            print("  SKIP: no live_compare_files in manifest")
        else:
            for rel in live_files:
                rel_posix = rel.replace("\\", "/")
                live_src = LIVE_ROOT / rel_posix
                gf = golden_mirror_path(files_root, rel_posix)
                if not _compare_pair("live", rel_posix, live_src, gf):
                    ok = False

    if ok:
        print(f"PASS {engine}")
    else:
        print(f"FAIL {engine} — source differs from golden")
    return ok


def main() -> int:
    p = argparse.ArgumentParser(description="Verify golden copy snapshots.")
    legacy = ("alpaca", "schwab")
    all_engines = sorted(GOLDEN_ENGINES)
    p.add_argument("engine", choices=(*legacy, *all_engines, "all"))
    p.add_argument("--include-live", action="store_true", help="Alpaca paper: also check Strategy_Trader_Live")
    args = p.parse_args()
    if args.engine == "all":
        engines = all_engines
        include_live = True
    else:
        engines = (args.engine,)
        include_live = args.include_live
    results = [verify_engine(e, include_live=include_live and e == "alpaca") for e in engines]
    print()
    if all(results):
        print("ALL PASS")
        return 0
    print("SOME FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
