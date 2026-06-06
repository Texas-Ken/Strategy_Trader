# Live lane (Git + folder model)

Strategy Trader uses **one repository**, **two branches**, **two folders on disk**.

| Folder | Branch | Purpose |
|--------|--------|---------|
| `..\Strategy_Trader` | `main` | Paper development and formal test |
| `..\Strategy_Trader_Live` | `live` | Real-money runner only |

Same code family (`Alpaca_Trader.py`, dashboards). Behavior differs by **environment variables** and **Alpaca keys** in `.env` / `settings.enc`.

## What belongs in Git

| Track | Examples |
|-------|----------|
| **Yes** | `Alpaca_Trader.py`, `Dashboard/strategy_trader_dashboard.html`, `Dashboard/live-dashboard.html`, `deploy.py`, `Live/*`, `.env.example`, `run_trader.cmd` |
| **No** | `.env`, `settings.enc`, tokens, `trades.db`, `orders.csv`, `signals.csv`, `closes.csv` |

Optional: commit `Dashboard/live-data.json` only as a **deploy seed** (not runtime truth).

## Quick start (first time)

From **paper** repo root:

```powershell
powershell -ExecutionPolicy Bypass -File Live\setup_live_worktree.ps1
```

Then in `Strategy_Trader_Live`:

1. Copy `.env.example` → `.env` with `TRADING_ENV=live`, `DASHBOARD_S3_KEY=live-data.json`, and **live** Alpaca keys.
2. Adjust `ALPACA_STRATEGY_OFFSET` on the **live** branch for your funded account.
3. Run `run_trader.cmd live` (copied by setup script).
4. Watch https://sweetstrategytrader.com/live-dashboard.html

## Paper vs live (runtime)

| | Paper | Live |
|---|-------|------|
| Alpaca account type | **Margin** (default ~$100k sandbox) | **Cash** |
| Start | `run_trader.cmd` or `run_trader.cmd paper` | `run_trader.cmd live` (worktree root) |
| S3 JSON | `data.json` | `live-data.json` |
| Dashboard headline | Simulated **$1,000** framework + FIFO P/L | **Cash** account equity |
| Dashboard | `/dashboard.html` | `/live-dashboard.html` |

**Do not** run `TRADING_ENV=live` from the paper folder during normal paper testing.

## Promotion

See [PROMOTE_CHECKLIST.md](PROMOTE_CHECKLIST.md).

## Files in this folder

| File | Role |
|------|------|
| `README.md` | This doc |
| `PROMOTE_CHECKLIST.md` | Git promote steps |
| `setup_live_worktree.ps1` | Creates `Strategy_Trader_Live` worktree; copies `run_trader.cmd` |
