"""One-shot: refresh Golden/ops_monitor to 2.7.165 + create Golden/cma_fleet (Ken approved)."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "Golden"
UTC = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def set_writable(path: Path) -> None:
    if path.exists():
        path.chmod(path.stat().st_mode | stat.S_IWUSR)


def set_readonly_tree(root: Path) -> None:
    for p in sorted(root.rglob("*"), reverse=True):
        if p.is_file():
            p.chmod(p.stat().st_mode & ~stat.S_IWUSR)


def mirror(rel: str, out_files: Path) -> Path:
    rel = rel.replace("\\", "/")
    if rel.startswith(("Traders/", "engines/", "Scripts/", "Dashboard/", "Config/")):
        dest = out_files / rel
    else:
        dest = out_files / Path(rel).name
    return dest


def copy_set(engine: str, files: list[str], *, version: str, note: str, version_file: str) -> None:
    eng = GOLDEN / engine
    out = eng / "files"
    if out.exists():
        set_writable(out)
        for p in out.rglob("*"):
            if p.is_file():
                set_writable(p)
                p.unlink()
    out.mkdir(parents=True, exist_ok=True)

    hashes: dict[str, str] = {}
    for rel in files:
        src = ROOT / rel
        if not src.exists():
            raise SystemExit(f"missing {src}")
        dest = mirror(rel, out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        hashes[rel.replace("\\", "/")] = sha256(src)
        print(f"  [{engine}] {rel}")

    set_readonly_tree(out)

    manifest = {
        "name": engine,
        "component": "cma_fleet" if engine == "cma_fleet" else "Dashboard/trader-ops-monitor.html",
        "version": version,
        "version_file": version_file,
        "version_pattern": "VERSION" if "trader-ops" in version_file else "__version__",
        "source_root": "paper",
        "captured_at_utc": UTC,
        "note": note,
        "files": [f.replace("\\", "/") for f in files],
    }
    (eng / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    release = {
        "engine": engine,
        "version": version,
        "updated_utc": UTC,
        "ken_approved": True,
        "source_root": str(ROOT),
        "note": note,
        "files": hashes,
    }
    (eng / "RELEASE.json").write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    print(f"OK {engine} v{version} ({len(files)} files)")


def ops_version() -> str:
    text = (ROOT / "Dashboard" / "trader-ops-monitor.html").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"Version:\s*([0-9.]+)", text)
    if not m:
        raise SystemExit("ops version missing")
    return m.group(1)


def engine_ver(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text) or re.search(
        r"VERSION\s*=\s*\"([^\"]+)\"", text
    )
    return m.group(1) if m else "unknown"


def main() -> None:
    # --- ops_monitor ---
    ov = ops_version()
    copy_set(
        "ops_monitor",
        ["Dashboard/trader-ops-monitor.html", "Scripts/trader_ops_monitor_publish.py"],
        version=ov,
        note=f"Ken 2026-08-02 loss-prevention snapshot Ops v{ov} + publish script",
        version_file="Dashboard/trader-ops-monitor.html",
    )
    (GOLDEN / "ops_monitor" / "README.md").write_text(
        f"# Golden — Operation Monitor\n\n"
        f"Snapshot **v{ov}** (Ken 2026-08-02 loss prevention).\n\n"
        f"Files: `trader-ops-monitor.html`, `trader_ops_monitor_publish.py`.\n\n"
        f"Restore: copy from `files/` over paper/Live matching paths.\n",
        encoding="utf-8",
    )

    # --- cma_fleet ---
    cma_files = [
        "schwab_038_bar_engine.py",
        "schwab_418_bar_engine.py",
        "alpaca_bar_engine.py",
        "Scripts/run_schwab_trader_038.py",
        "Scripts/run_schwab_trader_418.py",
        "Scripts/run_alpaca_bar_live_trader.py",
        "Scripts/trader_ops_monitor_publish.py",
        "Dashboard/trader-ops-monitor.html",
        "Dashboard/schwab-038-ema9-live-dashboard.html",
        "Dashboard/schwab-ema9-live-dashboard.html",
        "Dashboard/alpaca-arc-live-dashboard.html",
        "Config/symbols_watchlist_038_bar.json",
        "Config/symbols_watchlist_bar_10.json",
        "Config/symbols_watchlist_bar_paper.json",
        "Config/schwab_038_bar.json",
        "Config/schwab_418_bar.json",
        "Config/alpaca_bar_live.json",
    ]
    # optional extras if present
    for opt in [
        "Scripts/schwab_418_dashboard_publish.py",
        "Live_Schwab_Trader_038_EMA9.py",
        "Live_Schwab_Trader_418_EMA9.py",
        "Live_Alpaca_Trader_EMA9.py",
        "shared_bar_cache.py",
        "Config/trader_ops_monitor_config.json",
    ]:
        if (ROOT / opt).exists():
            cma_files.append(opt)

    v038 = engine_ver(ROOT / "schwab_038_bar_engine.py")
    v418 = engine_ver(ROOT / "schwab_418_bar_engine.py")
    v871 = engine_ver(ROOT / "alpaca_bar_engine.py")
    fleet_ver = f"038={v038};418={v418};871={v871};ops={ov}"

    copy_set(
        "cma_fleet",
        cma_files,
        version=fleet_ver,
        note="Ken 2026-08-02 loss-prevention: live CMA/ARC 038·418·871 + Ops (filenames may still say bar)",
        version_file="schwab_038_bar_engine.py",
    )
    (GOLDEN / "cma_fleet" / "README.md").write_text(
        "# Golden — CMA / ARC fleet (038 · 418 · 871) + Ops\n\n"
        f"Captured **{UTC}** (Ken approved loss prevention).\n\n"
        f"Engine versions: `{fleet_ver}`\n\n"
        "Product name: **CMA / ARC**. Some paths still contain legacy `bar` in the filename.\n\n"
        "Restore: copy files from `files/` to matching repo paths (paper), then sync Live as Ken directs.\n",
        encoding="utf-8",
    )
    print("DONE")


if __name__ == "__main__":
    main()
