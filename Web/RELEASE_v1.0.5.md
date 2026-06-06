# Strategy Trader public site — v1.0.5 release

**URL:** https://sweetstrategytrader.com/  
**Deployed:** 2026-05-23  
**Banner:** `Version: 1.0.5` · `Date: 2026-05-23`  
**Command:** `py deploy.py index`  
**Verification:** CloudFront invalidation `I4DBRTIO53T9FR6FZ45VNRMOA5` · live MD5 + version **1.0.5** match  
**TODO:** **WEB-002** closed in `TODO_master.md`

---

## Files

| File | Role |
|------|------|
| `Web/index.html` | Production (S3 `index.html`) |
| `Web/index_v1.0.5_mockup.html` | Local preview / future edits |
| `Web/SITE_v1.0.5_AUDIT.md` | Pre-ship change audit (v1.0.4 → v1.0.5) |
| `Web/RELEASE_v1.0.5.md` | This note |

**Not deployed:** dashboards (`dashboard.html`, `live-dashboard.html`) — separate `py deploy.py dashboard` when needed.

---

## What changed (v1.0.4 → v1.0.5)

### Hero & narrative

- H1: “live **trading** cockpit”
- Lede: rules-based profitability; promotion discipline upfront
- Dual-lane hero stats: paper framework + live equity, screen50 backtest table, current phase
- May 23 session note (live shakeout)
- Paper + Live dashboard pills (no mock arrows)

### Scorecard (runtime)

- Four dual cards: Equity, Session return, Realized today, Exposure
- Feeds: `data.json` + `live-data.json` (no “S3” badges on cards)
- Session return: 2-decimal % when |return| &lt; 1%; business-day ET in footer
- Research strip: **May 23 Schwab 5m** baseline (+$155.46 combined, 29.41% win rate)

### Operating tick feed (sample cadence)

| Time | Sym | Action | Meaning |
|------|-----|--------|---------|
| 08:22 CT | SYS | scan | Schwab tokens refreshed weekend · verified at startup · SOD reconcile OK |
| Market | RISK | **Enforced** | Trader rules (e.g. $250 / $400 / $100 lockout) — not “skip” |
| 14:50 CT | EOD | **Pos Closed** | EOD flatten T-10 |
| — | — | meta col | Single line; hover shows full text when ellipsed |

### Timeline & copy

- May 17–30 arc; Live Week 1 **May 26–29**
- 7-symbol paper watchlist (UPXI…PIII); live lane CDXS · BLZE · MARA
- Versions in footer/meta: paper trader v2.22.29, dashboard v2.0.113, live v2.22.28
- 60s refresh when `market_open` on either feed

---

## Trader rules (site reflects engine)

Enforced in `Alpaca_Trader.py` — not marketing-only:

- `MAX_ORDER_NOTIONAL_DOLLARS` = **$250**
- `MAX_DEPLOYED_NOTIONAL_DOLLARS` = **$400**
- `MAX_DAILY_BALANCE_LOSS_DOLLARS` = **$100**

---

## Known gaps (still open)

| Item | Note |
|------|------|
| **WEB-001** | Off-hours `data.json` / `live-data.json` can go stale when trader sleeps |
| Paper equity display | Static/fallback **$1,001.59** vs feed **$1,000** until trader republishes `working_balance` |
| Phase table | Zeros when `activity_log` empty; live fills on 3 symbols may not appear in 7-symbol table |
| Agent git | **FIND-001** moratorium — no git promote; file copy + deploy only |

---

## Redeploy

```powershell
# Edit mockup or index.html; bump Version: in HTML banner if content changed
py deploy.py index
py deploy.py status index   # PRE only
```

Downgrade blocked unless `--force`. JS inline blocks syntax-checked via `node --check` in PRE phase.

---

## Related docs

- `Documentation/DATA_JSON_CONTRACT.md` — feed fields
- `Live/GIT_AGENT_MORATORIUM.md` — no agent git
- `TODO_master.md` — **WEB-001**, **WEB-002**
