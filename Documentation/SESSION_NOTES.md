<p align="center">
  <img src="images/strategy_trader_logo.png" alt="Strategy Trader logo" width="300">
</p>

# Strategy Trader — Session Notes

Date: 2026-06-06 (synced) · formal test started 2026-05-20 SOD ET  
Status: Formal paper test — **AIXI, QTEX, QUCY, CODX, YMAT, GRRR, MARA, SOUN, NIO**  
Philosophy: **boring and reliable first**, profit only after evidence

### 2026-06-06 — Alpaca promotes, dashboard framework display, 40% exposure cap

**Ken approved:** live promotes (file copy), dashboard + index deploy, **ALPACA-EXPOSURE-001**.

#### Alpaca trader (engine)

| Patch | Paper | Live | What | Ken |
|-------|-------|------|------|-----|
| **2.23.18** shortable | **2.23.23** | **2.23.13** | Startup shortable list; pre-trade `BLOCKED_NOT_SHORTABLE`; `log_order_error_once` (no error email on non-shortable) | Y |
| **2.23.19** fees + feed | **2.23.19+** | **2.23.14** | REG/TAF/CAT net in realized P/L; feed `regulatory_fees_*`, `daily_change`, `alpaca_equity` | Y |
| **2.23.17** sizing | **2.23.22** | *(unchanged)* | Paper **working balance = Alpaca equity** (~$99k WQA); not $1k framework in engine | Y |
| **ALPACA-EXPOSURE-001** | **2.23.25** | **2.23.15** | Max deployed **40% of working balance** (replaces fixed $400); `trader_contract.max_deployed_notional()`; dynamic `max_deployed_notional` in S3 feed | Y |

**Files:** `Traders/alpaca/paper/Paper_Alpaca_Trader_v2.23.19_20260606_122600.py`, `Strategy_Trader_Live/Traders/alpaca/live/Live_Alpaca_Trader_v2.23.11_20260606_122600.py`, `trader_contract.py` (both roots), `trader_account_tests.py` (17 pass).

**Intentional split (Ken):** engine uses **Alpaca equity** for sizing/exposure/daily loss; dashboard/site use **~$1k framework** for display only.

#### Dashboard + public site (display only — trader unchanged)

| Component | Version | Deploy | What |
|-----------|---------|--------|------|
| Paper dashboard | **2.0.135** | `py deploy.py dashboard` | `isBrokerScaleBalance()` — ignore WQA ~$99k `working_balance` / `session_opening`; framework opening + FIFO P/L; exposure % on framework |
| Public site | **1.0.6** | `py deploy.py index` | Same framework helpers in `Web/index.html` |
| Contract + tests | — | — | `dashboard_account_contract.py`; **38/38** `dashboard_account_tests.py` |

**URLs:** https://sweetstrategytrader.com/dashboard.html · https://sweetstrategytrader.com/index.html  
**Verify:** CloudFront invalidation + live MD5/version match (deploy gate).

#### Ops

- Restart paper/live Alpaca traders after **2.23.25 / 2.23.15** to pick up 40% cap (startup banner: `max deployed 40% of working balance`).
- **Golden** `Golden/alpaca/RELEASE.json` still **2.23.19** — update via `Scripts/update_golden_copy.py alpaca --approved` when Ken wants snapshot refresh.

**Release docs backfill:** `Live/PROMOTE_CHECKLIST.md` §9 · `Web/RELEASE_v1.0.6.md` · this section.

### 2026-05-26 PM — VM v2.22.33 + dashboard v2.0.121; paper = unit-test lane

- **VM:** S3 hotfix zip → **v2.22.33** (stale exit OFF, live price 5s, `alpaca_data` 1.0.1).
- **Dashboard:** **v2.0.121** — Realized (before today), session P/L green/red, no Sells (unsettled) tag.
- **Process (Ken):** Paper moved from sole “control” gate to **additional unit testing** — agents cannot trust change-impact analysis on monolith; live lane + Ken review for promotion. See `TODO_master.md` → *Paper lane role*.

### 2026-05-26 — Paper VM startup (agent delivery gap)

- **Not Ken-approved:** file lock `.strategy_trader.lock` blocked restarts after crash; superseded by process poll (`trader_process_guard.py`).
- **VM zip gap:** missing `trader_contract.py`; stale `schwab_data` v1.0.5 → startup failures.
- **Recovery (no VM code edits):** Local `Scripts\vm_ops\BUILD_VM_HOTFIX.cmd` → VM `APPLY_HOTFIX.bat` — see `Documentation/VM_STARTUP_INCIDENT_2026-05-26.md`.


- **Deployed:** paper **v2.0.107** · live **v2.0.75** (`py deploy.py dashboard` / `live-dashboard`; PRE **25** tests)
- **Buying Power:** Overall (intraday cash) + Current (settled-style) + ledger sub-lines; **Working Balance** card unchanged
- **Go/No-Go:** **No trades** when no closed round-trips today; signal scan matches paper; row order = Signal scan **above** Potential Trade
- **Detail:** `TODO_master.md` → *Dashboard release — 2026-05-22 PM*

### Next 2 days (monitoring only)

**Scope:** Trader auto-starts via **Task Scheduler** → watch dashboard → verify against **Alpaca paper** UI. No code changes, no strategy tweaks, no new symbols.

| When | Do |
|------|-----|
| Pre-open (~8:15–8:20 AM CT) | Confirm scheduler ran: `logs\trader_YYYY-MM-DD.log` growing · one trader window/process · SOD clean in log |
| Open | Dashboard Ctrl+F5 · not stale · symbols CDXS/BLZE/MARA |
| Session | Compare fills/positions/P&L to Alpaca (activity_log truth per `DATA_JSON_CONTRACT.md`) |
| Close | Flat after EOD · note mismatches in one line below (date heading) |

**Manual start** (`run_trader.cmd`) only if scheduler missed or trader crashed — stop duplicate instances first.

**Skip for now:** backtest reruns, deploy, live lane, TOS build-out, TODO except logging defects.

### 2026-05-21 EOD (verified vs live `data.json`)

- Flat · EOD lockout/flatten/audit done · trader **v2.22.18** · dashboard **v2.0.75**
- **Working balance $1,002.38** = $1,000 opening + **+$2.38 realized** (FIFO) + $0 open
- **Realized breakdown (ET May 21):** BLZE long +$0.78 · CDXS short cover +$0.79 · BLZE short cover +$0.81
- `account.realized_pl_today` in JSON (**−$394.38**) = cash-sum feed field — **dashboard ignores** for cards (contract OK)
- Go/No-Go paper column (5/20–5/21): win rate 50%, R:R n/a, DD 0%, return +0.1% — all ✓
- Feed age ~3h at 7:08 PM ET is normal when market closed (last publish 4:01 PM ET)

---

## Versions (runtime)

| Component | Version |
|-----------|---------|
| Alpaca paper trader | **2.23.25** (`Paper_Alpaca_Trader_v2.23.19_20260606_122600.py`) |
| Alpaca live trader | **2.23.15** (`Live_Alpaca_Trader_v2.23.11_20260606_122600.py`) |
| Dashboard (paper) | **2.0.135** (deployed) |
| Public site | **1.0.6** (deployed) |
| trade_logger.py | **1.4.1** |
| market_data.py | 1.0.1 |
| schwab_data.py | 1.0.3 |
| config_loader | 1.4.0 |

### Recent engine changes (this session arc)

- **v2.22.18** — Stop-out block: do not block re-entry after `CLOSED_UNWIND`; market-fill pairing so unwind/exit sells do not corrupt stop-out detection.
- **v2.22.17** — **REVERTED v2.22.13 mistake:** removed `framework_trades_pl`; `realized_pl_today` = Alpaca fills; contract in `DATA_JSON_CONTRACT.md`.
- **v2.22.15** — Ratchet: do not cancel bracket TP (Alpaca can drop stop); rebuild stop without wiping exits; verify sell stop every poll.
- **v2.22.13** — ~~`framework_trades_pl` from closes.csv~~ **wrong for go-live** (contradicted Alpaca activity).
- **v2.22.12** — Ratchet: trail `min($0.50, 2% entry)`; cancel bracket TP only when stop trails into TP zone.
- **v2.22.11** — Paper offset calibrate on flat restart → working balance **$1,000**.
- **v2.22.9** — Signal rows: **bar_end_utc/et**, **vwap**, **below_vwap**.

---

## Incident — CDXS profit sell (2026-05-20)

### What happened

| Time (local ~CDT) | Event |
|-------------------|--------|
| 09:05 | BUY 80 CDXS @ **$2.49**; bracket **SL $2.44** / **TP $2.58** |
| 09:17 | Ratchet armed (+$1.60 unrealized): stop raised to **$2.50**, **TP $2.58 canceled** |
| 09:17+ | Alpaca showed **both exit legs canceled**; position still **long 80** with **no working sell** |
| 09:36 | Operator **`unwind`** → closed @ **~$2.50** (`CLOSED_UNWIND` in trade_logger) |

### Root cause (not "Alpaca failed to take profit")

1. **Ratchet at +$1** cancels bracket **take-profit** (by design since v2.18) — switches to stop-only runner.
2. **Trail cushion $0.50 in price points** on a **~$2.49** stock pinned stop at **$2.50** until price ~**$3+** — could not trail up toward **$2.58**.
3. **Bracket/child cancel** left **no live stop** on Alpaca UI (stop @ $2.50 also **canceled**).
4. **Dashboard Trades $0.00** — activity log used Alpaca **SELL fill @ $2.49** (same as buys); net cash = **$0**, not **~$0.80** from unwind @ **$2.50**.

### Fixes shipped

| Layer | Version | Fix |
|-------|---------|-----|
| Trader ratchet | **2.22.12–15** | Trail = `min($0.50, 2%×entry)`; keep **TP** until stop nears TP zone; stop rebuild without dropping bracket stop |
| Trader stop-out / unwind | **2.22.18** | `CLOSED_UNWIND` does not trigger same-day block; exit fill pairing fixed |
| Trader P&L publish | **2.22.17** | `realized_pl_today` = Alpaca fills; **no** `framework_trades_pl` |
| trade_logger | **1.4.1** | `get_framework_realized_pl_today()` **audit only** |
| Dashboard | **2.0.64+** | Trades = **activity_log** fill amounts only |

### Resolution this session

- **unwind** flattened CDXS; trader restarted through **v2.22.18**; SOD clean; **CDXS re-entry blocked** rest of ET day (stop-out rule; **v2.22.18** exempts `CLOSED_UNWIND` from that block going forward).
- Formal test continues on **BLZE, MARA** with fixed ratchet on next entries.

### Do not repeat without retest

- Assuming **$2.58 limit** will fill after ratchet arms at **+$1**.
- Overriding **activity_log** with **closes.csv** for session P&L (v2.22.13 — reverted).

---

## Paper configuration

- **Symbols:** CDXS, BLZE, MARA
- **Framework:** Working balance ≈ $1,000 (paper offset **$98,985.32** on ~$100k Alpaca paper)
- **Bars:** Schwab SIP 5m completed bars (`BAR_DATA_MODE=schwab`)
- **Shorts:** ON, **SHORT_REQUIRES_VWAP** = True
- **Ratchet:** arm ≥ $1, lock ≥ $1, trail $0.50, poll **30s**, Alpaca quote
- **Profit bank:** OFF
- **Dashboard:** `s3://sweetstrategytrader.com/data.json` (paper)
- **Metrics / log display cutoff:** 2026-05-20 00:00 ET

---

## Operations

### Trader start (normal = Task Scheduler)

**Launcher:** `Start_trader.cmd paper` | `live` — see [`TRADER_START.md`](TRADER_START.md) (US trading days, `--force`, lock, schedule).

**Weekdays ~8:15 AM CT** — Task Scheduler runs the trader automatically (user-configured). Log: `logs\trader_YYYY-MM-DD.log`.

Scheduler should invoke **`run_trader.cmd schedule`** (tee to daily log). **US trading days only:** skips weekends + NYSE holidays via `Scripts/is_us_trading_day.py` (Alpaca calendar). Install task: `Scripts\install_trader_schedule.ps1`. Manual check: `py Scripts\is_us_trading_day.py paper`.

**Manual fallback** (crash / missed run):

```bat
cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
run_trader.cmd
```

Same as `run_trader.cmd paper` (`TRADING_ENV=paper`, `DASHBOARD_S3_KEY=data.json`, `ALPACA_STRATEGY_OFFSET=98985.32`).  
Live worktree: `run_trader.cmd live` in `Strategy_Trader_Live`.  
Windows Terminal (one-time): `Scripts\install_trader_terminals.ps1` — then `run_trader.cmd tp` / `tl` / `tb`. See `Documentation/TRADER_TERMINAL.md`.

### Windows Task Scheduler — Strategy Trader Auto-Start

- **Time:** **8:15 AM** weekdays (buffer before open) — **active; auto-start in production use**
- **Action:** `run_trader.cmd schedule` recommended (tees to `logs\trader_YYYY-MM-DD.log`); legacy `start_strategy_trader.bat` archived
- **Settings:** WakeToRun = True, StartWhenAvailable = True
- **Logon:** Interactive as `devuk` (must be logged in)
- **Desktop** — battery settings largely irrelevant

### Startup verified (2026-05-20 ~07:26 UTC)

- SOD reconcile clean
- trade_logger migrated signals columns
- Market closed → sleeping 60s (normal pre-open)

---

## Documentation

| Asset | Location |
|-------|----------|
| Field audit map | `Documentation/logging_field_map.md` |
| Current strategies PDF | `Documentation/Strategy_Trader_Trading_Strategies_2026-05-20.pdf` |
| Archived PDF | `Archive/Documentation/Strategy_Trader_Trading_Strategies_2026-05-19.pdf` |
| PDF builder | `Documentation/build_trading_strategies_pdf.py` (reads VERSION/SYMBOLS from Alpaca_Trader.py) |

Regenerate PDF:

```bat
py "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader\Documentation\build_trading_strategies_pdf.py"
```

---

## Replay — CDXS, BLZE, MARA (ET 5/18 & 5/19)

Script: `Backtest/replay_two_days.py` (Schwab 5m; **sim only** — no ratchet/brackets).

| Pass | Trades | Net P&L (sim $1k) |
|------|--------|-------------------|
| with_vwap (live short rule) | 3 | **−$11.60** |
| no_vwap | 4 | **−$13.22** |

- **5/18:** 0 closed round-trips in sim
- **5/19:** All losses — MARA long SL ~9:30 ET, CDXS long SL ~9:35 ET, MARA short SL ~11:40 ET
- **BLZE:** 0 trades in window

**Hypothesis (not yet coded):** optional **no new entries** first 15–30 min after open; keep VWAP on shorts; avoid chasing one-day RSI/EMA tweaks.

Fix applied: `_row_at()` for duplicate 5m timestamps in replay.

---

## Charting / tools (human layer)

- **TradingView Plus trial:** optional for **5m + daily** context on CDXS, BLZE, MARA — does **not** feed the bot
- Align chart with **completed 5m bar**, not forming candle
- EMA 20/50 + RSI on 5m; MACD removed (not in engine)

---

## USIC / financial-competitions.com

- **Real brokerage** + monthly statements / time-weighted return reporting
- **Not** Alpaca paper
- USIC minimum scoring denominator **$20,000** (smaller accounts: profit ÷ $20k for %)
- MMVR track: **$1M** design, **$1k** entry fee

---

## Observations (non-action)

- **BKU** premarket bid/ask (~$19 vs ~$70 with stock ~$45): Yahoo + Schwab can **agree** on extended-hours **top-of-book** that is feed-real but **not economically meaningful** until RTH liquidity. Use last sale / broker quote for decisions.

---

## Evaluation PDF (Alpaca_Trader_Code_EvaluationMay 20.pdf)

Scores: strong ops/risk; weak maintainability (monolith). Suggested follow-ups on todo list:

- ZoneInfo / DST audit
- Broader tests (ratchet, EOD/SOD, brackets)
- Structured logging + rotation (when needed)
- Tunables → env/settings
- Phased modularization (later)

---

## Todo

All open tasks: **`TODO_master.md`** (project root). Update that file only — not here.

---

## Do not change yet (without new evidence)

- EMA/RSI bands from 2-day replay alone
- Re-enable Schwab 1m in ratchet
- USIC entry on $1k paper account

---

## One-liner

Prove the process on paper with three symbols; expand (capital, symbols, competitions) only when logs and behavior stop surprising you.
