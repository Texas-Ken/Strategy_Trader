"""Shared helpers for Golden snapshot update, verify, and restore."""
from __future__ import annotations

import json
import stat
from pathlib import Path

_REGISTRY_KEYS = (
    "active_registry",
    "active_registries",
    "active_registry_paper",
    "active_registry_live",
)


def _norm_rel(rel: str) -> str:
    return rel.replace("\\", "/")


def _registry_paths(manifest: dict) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for key in _REGISTRY_KEYS:
        value = manifest.get(key)
        if not value:
            continue
        entries = value if isinstance(value, list) else [value]
        for rel in entries:
            rel_posix = _norm_rel(str(rel))
            if rel_posix not in seen:
                seen.add(rel_posix)
                found.append(rel_posix)
    return found


def resolve_manifest_files(manifest: dict, root: Path) -> list[str]:
    """Static manifest paths plus versioned engines named in ACTIVE.json."""
    files: list[str] = []
    seen: set[str] = set()
    for rel in manifest.get("files", []):
        rel_posix = _norm_rel(rel)
        if rel_posix not in seen:
            seen.add(rel_posix)
            files.append(rel_posix)

    for reg_rel in _registry_paths(manifest):
        reg_path = root / Path(reg_rel)
        if not reg_path.exists():
            continue
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        engine_file = data.get("file")
        if not engine_file:
            continue
        trader_rel = _norm_rel(str(Path(reg_rel).parent / engine_file))
        if trader_rel not in seen:
            seen.add(trader_rel)
            files.append(trader_rel)
    return files


def golden_mirror_path(files_root: Path, rel: str) -> Path:
    """Map repo-relative path to Golden/<engine>/files/ mirror."""
    rel_posix = _norm_rel(rel)
    if rel_posix.startswith("Traders/"):
        return files_root / Path(rel_posix)
    if rel_posix.startswith("engines/"):
        return files_root / Path(rel_posix)
    if rel_posix.startswith("Scripts/"):
        return files_root / Path(rel_posix)
    if rel_posix.startswith("Dashboard/"):
        return files_root / Path(rel_posix)
    if rel_posix.startswith("Config/"):
        return files_root / "Config" / Path(rel_posix).name
    return files_root / Path(rel_posix).name


def set_path_writable(path: Path) -> None:
    if not path.exists():
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IWUSR)


def set_path_readonly(path: Path) -> None:
    if not path.exists():
        return
    mode = path.stat().st_mode
    path.chmod(mode & ~stat.S_IWUSR)


def set_tree_writable(root: Path) -> None:
    if not root.exists():
        return
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_file() or path.is_symlink():
            set_path_writable(path)
    set_path_writable(root)


def set_tree_readonly(root: Path) -> None:
    if not root.exists():
        return
    for path in root.rglob("*"):
        if path.is_file():
            set_path_readonly(path)


PAPER_ROOT = Path(__file__).resolve().parents[1]
LIVE_ROOT = PAPER_ROOT.parent / "Strategy_Trader_Live"
GOLDEN_ENGINES = frozenset(
    {"alpaca", "schwab", "alpaca_live", "schwab_live", "ops_monitor", "cma_fleet"}
)


def manifest_source_root(manifest: dict, paper_root: Path | None = None) -> Path:
    """Resolve manifest source tree (Strategy_Trader or Strategy_Trader_Live)."""
    base = paper_root or PAPER_ROOT
    key = str(manifest.get("source_root", "Strategy_Trader")).strip()
    if key in ("Strategy_Trader_Live", "live"):
        return base.parent / "Strategy_Trader_Live"
    return base
