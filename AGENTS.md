# Strategy Trader — agent instructions

<p align="center">
  <img src="Documentation/images/strategy_trader_logo.png" alt="Strategy Trader logo" width="280">
</p>

Read before trade/P/L/version claims or dashboard/trader edits.

## Mandatory rules (`.cursor/rules/`, alwaysApply)

1. **verify-first.mdc** — read sources; cite files; no guessing times or fills.
2. **alpaca-pl-truth.mdc** — session P/L = Alpaca `activity_log` fill amounts only.
3. **objective-conflict-check.mdc** — challenge changes that hide risk or bypass broker truth.
4. **live-lane.mdc** — paper vs live folders, feeds, keys; run live only from `Strategy_Trader_Live`.
5. **git-promote-safety.mdc** — **agent git moratorium** until Ken approves a solution (FIND-001). No git by agent; live updates = explicit file copy + restart/deploy only.

## Session context

**Doc map (user-friendly):** `Documentation/README.md` — "I want to…" → file; user can speak plain English.

| Doc | Use for |
|-----|---------|
| **Documentation/SESSION_NOTES.md** | Narrative, incidents, recent version arc |
| **Documentation/DATA_JSON_CONTRACT.md** | `data.json` / `live-data.json` fields |
| **TODO_master.md** | All open tasks (project root) |

**Paper symbols:** AIXI, QTEX, QUCY, CODX, YMAT, GRRR, MARA, SOUN, NIO — confirm in `Alpaca_Trader.py` (`SYMBOLS`).

**Versions:** read `VERSION =` in `Alpaca_Trader.py` and dashboard header in HTML (do not hardcode in this file).

## Components

| Piece | Path | Publish / run |
|-------|------|----------------|
| Paper trader | `Alpaca_Trader.py` | `run_trader.cmd` → S3 `data.json` |
| Paper dashboard | `Dashboard/strategy_trader_dashboard.html` | `py deploy.py dashboard` |
| Live trader | `..\Strategy_Trader_Live\Alpaca_Trader.py` | `run_trader.cmd live` → S3 `live-data.json` |
| Live dashboard | `Dashboard/live-dashboard.html` | `deploy.py` live targets |
| Go-live docs | `Live/` | **`GIT_AGENT_MORATORIUM.md`** (agent no-git); promote when lifted |

Inactive code and old docs: **`Archive/`** — do not run or treat as current without verification.

## Deploy

- Dashboard: `py deploy.py dashboard`
- Trader: restart `run_trader.cmd` (or `run_trader.cmd paper`) after code change

## Do not

- Run **any git** (moratorium) or suggest git promote until Ken lifts it.
- Patch P/L with `closes.csv` when Alpaca activity exists.
- Touch trader when the fix is dashboard-only (unless contract doc requires it).
- Ship P/L changes without stating expected `activity_log` sum for today.
