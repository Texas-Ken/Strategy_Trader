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

## 2. Update `live` branch from `main` (mandatory safe script)

**Do not** run raw `git checkout live` / merge by hand. Use:

```powershell
powershell -ExecutionPolicy Bypass -File Scripts\safe_promote_to_live.ps1
```

Or: `run_safe_promote.cmd`

See `Live\SAFE_GIT_PROMOTE.md`. Script blocks dirty `main`, backs up trader files, verifies `VERSION` is committed, then merges `live`.

**Never:** `git checkout -- Alpaca_Trader.py`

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

## 8. Alpaca paper → live cherry-pick (Ken 2026-06-06)

When paper is ahead (e.g. v2.23.19 vs live v2.23.11):

| Paper patch | Promote to live? | Why |
|-------------|------------------|-----|
| **2.23.12** stay running after EOD audit | **No** | **Live is correct** — exit after post-close audit |
| **2.23.13** quiet console (no HOLD spam) | **Yes** | Console only — no conflict with EOD exit |
| **2.23.14** throttled S3 log + deduped errors | **Yes** | Console only — no conflict with EOD exit |

2.23.13 and 2.23.14 do **not** conflict with live EOD exit; they never replace the post-audit `break`.

## 9. Alpaca live promotes — 2026-06-06 (Ken approved, file copy)

Git moratorium active — **named file copy** from paper worktree to `Strategy_Trader_Live`, not `safe_promote_to_live.ps1`.

| Date | Live version | Source (paper) | Files | What changed | Ken |
|------|--------------|----------------|-------|--------------|-----|
| 2026-06-06 | **2.23.13** | 2.23.18 shortable | `Live_Alpaca_Trader_v2.23.11_20260606_122600.py`, `ACTIVE.json` | Startup + pre-trade shortable check; `log_order_error_once` on non-shortable (no alert email) | Y |
| 2026-06-06 | **2.23.14** | 2.23.19 fees | Same trader file + `trader_contract.py` (live root) | REG/TAF/CAT fees netted in realized P/L; feed `regulatory_fees_*`, `daily_change`, `alpaca_equity` | Y |
| 2026-06-06 | **2.23.15** | ALPACA-EXPOSURE-001 | Same trader file + `trader_contract.py`, `ACTIVE.json` | Max deployed **40% of working balance** (not fixed $400); dynamic `max_deployed_notional` in feed | Y |

**Not promoted to live:** paper **2.23.12** overnight keep-alive after EOD audit (live correctly exits after post-close audit).

**Post-promote:** Ken restarts live trader; confirm log `VERSION 2.23.15` and `Capital guard : max deployed 40% of working balance`.

**Session note:** `Documentation/SESSION_NOTES.md` → **2026-06-06**.
