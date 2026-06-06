"""Merge ST Paper / ST Live into Windows Terminal settings.json (preserves other keys)."""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROFILE_PAPER_GUID = "8f3c2a1b-4d5e-6f70-8192-a3b4c5d6e7f8"
PROFILE_LIVE_GUID = "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809"
PROFILE_NAMES = ("ST Paper", "ST Live")

WT_PACKAGES = (
    "Microsoft.WindowsTerminal_8wekyb3d8bbwe",
    "Microsoft.WindowsTerminalPreview_8wekyb3d8bbwe",
)


def wt_settings_path() -> Path | None:
    local = Path.home() / "AppData/Local/Packages"
    for pkg in WT_PACKAGES:
        p = local / pkg / "LocalState/settings.json"
        if p.is_file():
            return p
    return None


def build_profiles(
    paper_root: Path,
    live_root: Path | None,
    *,
    paper_cmd: str = "cmd.exe /k Start_trader.cmd paper",
    live_cmd: str = "cmd.exe /k Start_trader.cmd live",
) -> list[dict]:
    out: list[dict] = [
        {
            "guid": f"{{{PROFILE_PAPER_GUID}}}",
            "name": "ST Paper",
            "commandline": paper_cmd,
            "startingDirectory": str(paper_root),
            "tabTitle": "PAPER — Paper_Alpaca_Trader",
            "tabColor": "#107C10",
            "closeOnExit": False,
            "suppressApplicationTitle": True,
        },
    ]
    if live_root is not None and live_root.is_dir():
        out.append(
            {
                "guid": f"{{{PROFILE_LIVE_GUID}}}",
                "name": "ST Live",
                "commandline": live_cmd,
                "startingDirectory": str(live_root),
                "tabTitle": "LIVE — Live_Alpaca_Trader",
                "tabColor": "#C50F1F",
                "closeOnExit": False,
                "suppressApplicationTitle": True,
            },
        )
    return out


def merge(settings: dict, incoming: list[dict]) -> None:
    profiles = settings.setdefault("profiles", {})
    lst = profiles.setdefault("list", [])
    if not isinstance(lst, list):
        raise SystemExit("settings.json: profiles.list is not an array")
    lst[:] = [p for p in lst if p.get("name") not in PROFILE_NAMES]
    lst.extend(incoming)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Merge ST Paper / ST Live into Windows Terminal")
    parser.add_argument(
        "--paper-root",
        type=Path,
        default=None,
        help="Repo root (default: parent of Scripts/)",
    )
    parser.add_argument(
        "--vm",
        action="store_true",
        help="Paper VM paths (C:\\StrategyTrader\\Strategy_Trader)",
    )
    args = parser.parse_args()

    if args.vm:
        paper_root = Path(r"C:\StrategyTrader\Strategy_Trader").resolve()
        live_root = None
        paper_cmd = "cmd.exe /k call vm_env.cmd && Start_trader.cmd paper"
    else:
        repo = Path(__file__).resolve().parent.parent
        paper_root = (args.paper_root or repo).resolve()
        live_root = (repo.parent / "Strategy_Trader_Live").resolve()
        if not live_root.is_dir():
            live_root = None
        paper_cmd = "cmd.exe /k Start_trader.cmd paper"

    wt_path = wt_settings_path()
    if not wt_path:
        print("Windows Terminal settings.json not found.", file=sys.stderr)
        print("Fallback: Scripts\\start_trader_window.cmd paper|live", file=sys.stderr)
        return 1

    if live_root is None and not args.vm:
        print("WARN: Live worktree missing — ST Live profile skipped", file=sys.stderr)

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    backup = wt_path.with_name(wt_path.name + f".bak-ST-{stamp}")
    shutil.copy2(wt_path, backup)
    print(f"Backup: {backup}")

    with wt_path.open(encoding="utf-8") as f:
        settings = json.load(f)

    merge(
        settings,
        build_profiles(
            paper_root,
            live_root,
            paper_cmd=paper_cmd,
        ),
    )

    with wt_path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(settings, f, indent=4)
        f.write("\n")

    print(f"Updated: {wt_path}")
    print(f"Paper: {paper_root}")
    print(f"Live:  {live_root}")
    print("Launch: run_trader.cmd tp | tl | tb")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
