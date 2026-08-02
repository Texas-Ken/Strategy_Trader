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

from golden_utils import (
    golden_mirror_path,
    manifest_source_root,
    resolve_manifest_files,
    set_tree_readonly,
    set_tree_writable,
    GOLDEN_ENGINES,
    PAPER_ROOT,
)

ROOT = PAPER_ROOT
GOLDEN = ROOT / "Golden"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_version(manifest: dict, src_root: Path) -> str:
    vf_rel = manifest.get("version_file")
    if not vf_rel:
        for rel in manifest.get("files", []):
            if Path(rel).name == "ACTIVE.json":
                vf_rel = rel
                break
    if not vf_rel:
        raise SystemExit("Cannot read version: no version_file in manifest")

    vf = src_root / Path(vf_rel)
    if not vf.exists():
        raise SystemExit(f"Cannot read version — missing {vf}")

    if vf.suffix.lower() == ".json":
        data = json.loads(vf.read_text(encoding="utf-8"))
        ver = data.get("version")
        if not ver:
            raise SystemExit(f"Cannot read version from {vf}: no 'version' key")
        return str(ver)

    # Prefer explicit composite / pinned version on manifest (e.g. cma_fleet).
    if manifest.get("version_pattern") == "manifest" and manifest.get("version"):
        return str(manifest["version"])

    text = vf.read_text(encoding="utf-8")
    pat = manifest.get("version_pattern", "VERSION")
    if pat in ("HTML_VERSION", "html"):
        m = re.search(r"Version:\s*([0-9.]+)", text)
    elif pat.startswith("VERSION") or pat == "VERSION":
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', text)
        if not m:
            m = re.search(r"Version:\s*([0-9.]+)", text)
    else:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit(f"Cannot read version from {vf}")
    return m.group(1)


def _prune_orphans(out_dir: Path, keep: set[Path]) -> None:
    if not out_dir.exists():
        return
    for path in sorted(out_dir.rglob("*"), reverse=True):
        if not path.is_file():
            continue
        if path not in keep:
            set_tree_writable(path.parent)
            path.unlink()
            print(f"  removed stale {path.relative_to(out_dir)}")


def update(engine: str, *, approved: bool) -> int:
    if not approved:
        print("ERROR: pass --approved (Ken approved this snapshot).", file=sys.stderr)
        return 1

    manifest_path = GOLDEN / engine / "MANIFEST.json"
    if not manifest_path.exists():
        print(f"ERROR: missing {manifest_path}", file=sys.stderr)
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    src_root = manifest_source_root(manifest, ROOT)
    out_dir = GOLDEN / engine / "files"
    out_dir.mkdir(parents=True, exist_ok=True)
    set_tree_writable(out_dir)

    rel_paths = resolve_manifest_files(manifest, src_root)
    file_hashes: dict[str, str] = {}
    copied_dest: set[Path] = set()

    for rel in rel_paths:
        src = src_root / Path(rel)
        if not src.exists():
            print(f"ERROR: missing source {src}", file=sys.stderr)
            return 1
        dest = golden_mirror_path(out_dir, rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        file_hashes[rel.replace("\\", "/")] = _sha256(src)
        copied_dest.add(dest.resolve())
        print(f"  copied {rel}")

    _prune_orphans(out_dir, copied_dest)
    set_tree_readonly(out_dir)

    version = _read_version(manifest, src_root)
    release = {
        "engine": engine,
        "version": version,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ken_approved": True,
        "source_root": str(src_root),
        "files": file_hashes,
    }
    release_path = GOLDEN / engine / "RELEASE.json"
    release_path.write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    print(f"OK: golden {engine} v{version} -> {release_path}")
    print(f"     {len(rel_paths)} files locked read-only under {out_dir}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Update golden copy snapshot.")
    p.add_argument("engine", choices=sorted(GOLDEN_ENGINES))
    p.add_argument("--approved", action="store_true", help="Ken approved this snapshot")
    args = p.parse_args()
    return update(args.engine, approved=args.approved)


if __name__ == "__main__":
    raise SystemExit(main())
