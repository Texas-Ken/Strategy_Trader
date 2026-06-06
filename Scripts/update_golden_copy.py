#!/usr/bin/env python3
"""Snapshot approved trader files into Golden/alpaca or Golden/schwab."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "Golden"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_version(manifest: dict) -> str:
    vf_rel = manifest.get("version_file")
    if not vf_rel:
        for rel in manifest.get("files", []):
            if Path(rel).name == "ACTIVE.json":
                vf_rel = rel
                break
    if not vf_rel:
        raise SystemExit("Cannot read version: no version_file in manifest")

    vf = ROOT / Path(vf_rel)
    if not vf.exists():
        raise SystemExit(f"Cannot read version — missing {vf}")

    if vf.suffix.lower() == ".json":
        data = json.loads(vf.read_text(encoding="utf-8"))
        ver = data.get("version")
        if not ver:
            raise SystemExit(f"Cannot read version from {vf}: no 'version' key")
        return str(ver)

    text = vf.read_text(encoding="utf-8")
    pat = manifest.get("version_pattern", "VERSION")
    if pat.startswith("VERSION") or pat == "VERSION":
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', text)
    else:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit(f"Cannot read version from {vf}")
    return m.group(1)


def update(engine: str, *, approved: bool) -> int:
    if not approved:
        print("ERROR: pass --approved (Ken approved this snapshot).", file=sys.stderr)
        return 1

    manifest_path = GOLDEN / engine / "MANIFEST.json"
    if not manifest_path.exists():
        print(f"ERROR: missing {manifest_path}", file=sys.stderr)
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    out_dir = GOLDEN / engine / "files"
    out_dir.mkdir(parents=True, exist_ok=True)

    file_hashes: dict[str, str] = {}
    for rel in manifest["files"]:
        src = ROOT / rel.replace("/", "\\") if "\\" not in rel else ROOT / rel
        src = ROOT / Path(rel)
        if not src.exists():
            print(f"ERROR: missing source {src}", file=sys.stderr)
            return 1
        dest = out_dir / Path(rel).name
        if Path(rel).parent.name == "Config" or "Config" in rel:
            dest = out_dir / "Config" / Path(rel).name
            dest.parent.mkdir(parents=True, exist_ok=True)
        elif rel.startswith("Scripts/"):
            dest = out_dir / Path(rel).name
        shutil.copy2(src, dest)
        file_hashes[rel] = _sha256(src)
        print(f"  copied {rel}")

    version = _read_version(manifest)
    release = {
        "engine": engine,
        "version": version,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ken_approved": True,
        "source_root": str(ROOT),
        "files": file_hashes,
    }
    release_path = GOLDEN / engine / "RELEASE.json"
    release_path.write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    print(f"OK: golden {engine} v{version} -> {release_path}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Update golden copy snapshot.")
    p.add_argument("engine", choices=("alpaca", "schwab"))
    p.add_argument("--approved", action="store_true", help="Ken approved this snapshot")
    args = p.parse_args()
    return update(args.engine, approved=args.approved)


if __name__ == "__main__":
    raise SystemExit(main())
