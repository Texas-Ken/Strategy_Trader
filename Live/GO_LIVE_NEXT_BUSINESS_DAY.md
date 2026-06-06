# Go live — next business day runbook

Use this the evening before / morning of first **real-money** session.

**Paper (today):** `Strategy_Trader` → `run_trader.cmd` → https://sweetstrategytrader.com/dashboard.html  
**Live (after Go):** `Strategy_Trader_Live` → `run_trader.cmd live` → https://sweetstrategytrader.com/live-dashboard.html  

On live, **Working Balance = Alpaca live account balance** (trade size + performance).

---

## Tonight / before market (prep)

### 1. Fund Alpaca live account
- [ ] Live account approved and **funded ~$1,000** (settled if possible)
- [ ] Note actual equity after funding: $________

### 2. Live API keys and endpoint
- [ ] Create **live** API key + secret in Alpaca (not paper)
- [ ] Endpoint: `https://api.alpaca.markets`
- [ ] Update `settings.json` → `broker.base_url`, `api_key`, `secret_key`
- [ ] From paper repo:
  ```powershell
  cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
  py manage_config.py validate
  py manage_config.py encrypt
  ```
- [ ] Confirm validate shows **live** URL (not `paper-api`)

### 3. Sync code to live worktree
- [ ] Commit tested changes on `main` (trader v2.22.7+, dashboards, `Live/`)
- [ ] Tag paper baseline if desired: `git tag paper-v2.22.7`
- [ ] Promote to `live` branch:
  ```powershell
  powershell -ExecutionPolicy Bypass -File Live\sync_live_from_main.ps1
  ```
- [ ] In `Strategy_Trader_Live`, confirm `Alpaca_Trader.py` version **2.22.7+**

### 4. Live framework (offset $0)
- [ ] Live uses `TRADING_ENV=live` + `ALPACA_STRATEGY_OFFSET=0` (`run_trader.cmd live` sets both)
- [ ] For **$1,000** live balance: working balance = equity (no code change if offset 0)
- [ ] Symbols on live branch: **CDXS, BLZE, MARA** (verify in startup log)

### 5. Alpaca live symbol check (optional, recommended)
```powershell
# From Strategy_Trader with live keys in settings.enc — one-off script or Alpaca UI
# Confirm CDXS, BLZE, MARA tradable + shortable on LIVE
```

### 6. Deploy dashboards (if HTML changed)

**Current (2026-05-22 PM):** paper **v2.0.107** · live **v2.0.75** — Buying Power Overall/Current, gates **No trades**, signal/layout parity. See `TODO_master.md` § *Dashboard release — 2026-05-22 PM*.

```powershell
cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
py deploy.py dashboard
py deploy.py live-dashboard
# If live data.json fails CRIT-007 (open short, no cover in log):
# $env:SKIP_LIVE_DASHBOARD_TEST='1'; py deploy.py live-dashboard
```

---

## Formal test morning — paper Go/No-Go (if not already done)

Run paper through **5/20 SOD** formal test window per your plan.

- [ ] Paper dashboard gates (Win rate, R:R, Max DD, Return) — from **today’s activity** FIFO; shows **No trades** if no closes yet
- [ ] Document results in one line: Pass / Fail / Conditional
- [ ] **Record formal Go/No-Go** (sign-off note — even a dated line in this file)

| Gate | Target | Paper result |
|------|--------|--------------|
| Win rate | >40% | |
| R:R | >1.5:1 | |
| Max DD | <5% | |
| Return | >0% | |

**Do not start live** if Go/No-Go is **No-Go** without a written exception.

---

## First live business day — market open

### Before 9:30 AM ET
- [ ] **Stop paper trader** (or ensure paper `settings.enc` is not used by live — live keys only in live run)
- [ ] PC awake, no sleep
- [ ] Open **ST Live** (green) terminal → `Strategy_Trader_Live`
- [ ] **Do not** run paper and live traders at the same time on conflicting keys

### Start live
```powershell
cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader_Live"
run_trader.cmd live
```

### Startup log — must show
```
Strategy Trader v2.22.7 (or newer)
  Trading env          : live
  Dashboard S3         : s3://sweetstrategytrader.com/live-data.json
  ALPACA_STRATEGY_OFFSET / WorkingBal ~ $1,000
  Symbols              : ['CDXS', 'BLZE', 'MARA']
```

### Live dashboard (Ctrl+F5)
- [ ] https://sweetstrategytrader.com/live-dashboard.html
- [ ] Banner: **LIVE — REAL MONEY**
- [ ] Status not **NO LIVE FEED**
- [ ] Working Balance ⓘ = your Alpaca live account balance wording
- [ ] Value ≈ funded equity (~$1,000)

### During session
- [ ] Review **every fill within 1 hour** (slippage, stops, shorts)
- [ ] Emergency: `unwind` in trader, or Alpaca web flatten
- [ ] **No code edits** in `Strategy_Trader_Live` during market hours

### After close
- [ ] Flat at EOD (trader EOD flatten T−10 min)
- [ ] Note daily P&L vs dashboard
- [ ] Paper lane can continue testing separately tomorrow on `main` only

---

## What NOT to do on day 1 live
- Run live from `Strategy_Trader` paper folder with live keys mixed with paper bot
- Run two traders writing the same S3 key
- Use paper dashboard to judge live (`data.json` ≠ `live-data.json`)
- Skip Go/No-Go because “code looks ready”

---

## Quick reference

| Step | Action |
|------|--------|
| Fund | ~$1k Alpaca **live** |
| Keys | Live key/secret + `api.alpaca.markets` → encrypt |
| Sync | `Live\sync_live_from_main.ps1` |
| Go/No-Go | Paper formal test + written decision |
| Live | Next business day: `run_trader.cmd live` + live-dashboard |

---

## Sign-off (fill in)

| Item | Date | Initials |
|------|------|----------|
| Live account funded | | |
| Live keys in settings.enc | | |
| Code synced to `Strategy_Trader_Live` | | |
| Paper Go/No-Go: PASS / FAIL | | |
| First live session date | | |
