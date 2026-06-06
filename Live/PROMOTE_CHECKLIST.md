# Promote paper → live (Git)

Use this when **paper gates pass** and you are ready for real money.

## 1. Freeze paper baseline on `main`

```powershell
cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
git status
# Commit only source (Alpaca_Trader.py, Dashboard/*.html, deploy.py, Live/, .env.example)
git tag paper-v2.22.6   # use current trader version
```

Do **not** commit: `orders.csv`, `signals.csv`, `closes.csv`, `trades.db`, `schwab_token.json`, `.env`.

## 2. Update `live` branch from `main`

```powershell
git checkout live
git merge main
# Resolve conflicts only on live branch; never edit live during market hours ad hoc
git tag live-v2.22.6
git checkout main
```

First time (no `live` branch yet):

```powershell
git branch live
# or: powershell -File Live\setup_live_worktree.ps1
```

## 3. Live worktree (sibling folder)

```powershell
powershell -ExecutionPolicy Bypass -File Live\setup_live_worktree.ps1
```

Result:

```text
Strategy_Trader/       ← main, paper experiments
Strategy_Trader_Live/  ← live branch only, no experiments
```

## 4. Live-only config (in worktree)

| Item | Paper | Live |
|------|-------|------|
| `TRADING_ENV` | `paper` | `live` |
| `DASHBOARD_S3_KEY` | `data.json` | `live-data.json` |
| Alpaca `base_url` | paper API | `https://api.alpaca.markets` |
| `ALPACA_STRATEGY_OFFSET` | ~98985 (paper $100k) | `live_equity - 1000` |
| Dashboard URL | `/dashboard.html` | `/live-dashboard.html` |

## 5. Deploy live dashboard (from paper folder is OK)

```powershell
py deploy.py dashboards
py deploy.py live-data
```

## 6. Go-live smoke test

1. **Do not** run live trader during paper hours on same keys.
2. `Strategy_Trader_Live\run_trader.cmd live` — confirm log: `Trading env: live`, `live-data.json`.
3. Open live dashboard — red **LIVE REAL MONEY** banner.
4. Flat account, one tiny test or flat day first.

## 7. Ongoing discipline

- Features: branch → test on **main** / paper → merge **live** → pull worktree.
- Never change `Strategy_Trader_Live` except from promoted `live` branch.
- Paper folder may keep testing; live folder is production.
