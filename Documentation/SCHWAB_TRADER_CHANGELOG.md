<p align="center">
  <img src="images/strategy_trader_logo.png" alt="Strategy Trader logo" width="300">
</p>

# Schwab trader changelog

**Tie to logs:** Every session already prints `schwab_trader_engine : vX.Y.Z` in the startup block. That line **is** the version that ran â€” no extra mapping needed.

**This file:** What each version *means* (behavior changes). When reviewing a log, read the version line, then look up that version below.

**Log locations:** `Schwab_Trader\Documentation\Logs\` (manual/archive) and `Strategy_Trader\logs\schwab_trader_{date}.log` (continuous tee, v1.2.0+).

---

## 2026-08-21 — Live framework caps $300 / $600 / $25 (Ken)
- All live 038/418/871: Maximum Order $300, Max Open Trade Value $600, daily $25.
- `cma_lane_defaults` **1.5.1** `apply_live_framework_caps`.
- Release: `Documentation/RELEASE_2026-08-21_live_framework_caps_300_600_25.md`
- Restart: 038 / 418 / 871 (Ken).

## 2026-08-20 — 038/871 emulate 418 strategy @ 2× qty (Ken)
- **What:** Live 038 + 871 match 418 book (CLSK HTZ JOBY EOSE), MA8_90, spike ON 1.5, max_open 1, spread $0.08 — at **2× 418 share count** (~60 sh, $3 loss / $0.05 room, notional 900/1800, TP $4.50).
- **038:** long-only (CASH). **871:** L+S like 418.
- **Code:** `cma_lane_defaults` **1.4.0** `apply_038_871_418_emulate_2x`; runners + configs + watchlists.
- **Release:** `Documentation/RELEASE_2026-08-20_038_871_emulate_418_2x.md`
- **Restart:** 038 + 871 (Ken) before next RTH.

## 2026-08-20 — Complete `coerce_schwab_oauth_error` (Ken)
- **Symptom:** `intrabar poll failed: cannot import name 'coerce_schwab_oauth_error'` (418 2026-08-20 09:58 CT).
- **Cause:** `schwab_execution.fetch_securities_account` called a helper never defined in `schwab_data`.
- **Fix:** `schwab_data` **1.0.18** — `coerce_schwab_oauth_error` maps dead refresh tokens to `SchwabTokenNeedsReauth`, else returns original.
- **Release:** `Documentation/RELEASE_2026-08-20_coerce_schwab_oauth_error.md`
- **Restart:** 038/418 to load (Ken).

## 2026-08-20 — 038 morning schedule re-pointed to CMA BAR runner (Ken)
- **Symptom:** 038 did not auto-start with 418/871 at 9:15 ET; Ken started manually.
- **Cause:** Task `StrategyTrader_ScheduledSchwabStart` still called `run_schwab_trader_038_ema9.cmd` (LastResult=1).
- **Fix:** `install_schwab_038_arc_schedule.ps1` → `run_schwab_trader_038.cmd schedule`. Task reinstalled. Next run Fri 8:15 CT.
- **Release:** `Documentation/RELEASE_2026-08-20_038_schedule_bar_runner.md`

## 2026-08-19 — 038 shortcut self-recovers stale lock/orphan state (Ken)
- **Symptom:** Desktop start could stop on `.schwab_038_trader.lock` even when `schwab_038_process_guard.py check` showed no real 038 BAR engine; after restart, a fresh MARA entry could also trigger immediate stop-monitor exit churn before the bracket settled.
- **Fix:** `Scripts/bar_desktop_launch.py` now runs a guarded 038 stale-state cleanup before spawn, `Scripts/schwab_038_instance_lock.py` now cross-checks for a real 038 engine before honoring a live PID from the lock file, and `stop_protection_monitor.py` now skips naked restore during fresh entry-bracket settle unless the position is already beyond the loss threshold.
- **Files:** `Scripts/bar_desktop_launch.py`, `Scripts/schwab_038_instance_lock.py`, `stop_protection_monitor.py`, `test_schwab_bar_loss_cap_skip.py`.
- **Deploy:** Restart Schwab 038 CMA with the normal desktop shortcut. No safeguard changes.

## 2026-08-10 — Entry-bracket settle (Ken approved)
- **Symptom:** 418 CLSK — `bar_fill_bracket` OCO then `bar_loss_cap` placed a second identical bracket (~0.7s) → Schwab oversold reject; original $0.50 stop later filled (−$0.50).
- **Fix:** `mark_entry_bracket_placed` / `entry_bracket_settle_active` (30s, same cooldown env); `bar_loss_cap` skips place while settle armed; oversold verify keeps reserved exit (no flatten queue); pass UPL into bar_loss_cap verify.
- **Files:** `schwab_ratchet.py`, `bar_entry_fill.py` (`oco_placed`), `schwab_038_bar_engine.py`, `schwab_418_bar_engine.py`.
- **Tests:** `py test_schwab_entry_bracket_settle.py`.
- **Deploy:** Restart Schwab 038 + 418 (Ken). Safeguards unchanged.

## 2026-08-01 â€” Alpaca-parity protect (Ken approved)

**Law:** Trail like Alpaca â€” **replace working stop in place**. Never cancelâ†’nakedâ†’re-place for ratchet.

**What:** `replace_stop_in_place()` on Schwab long/short ratchet + bar_loss_cap tighten. Place only if naked. NBBO gate kept (Schwab broker rule). Prior P0 cool-down/circuit remain as backstops.

**Alpaca impact:** None required â€” Alpaca already used `replace_order`. Schwab now matches that pattern.

**Files:** `schwab_ratchet.py`, `schwab_order_builders.py` (synced), `test_alpaca_parity_replace.py`. Live synced.

**Deploy:** Desktop restart 038 + 418.

---

## 2026-08-01 â€” Protect parity P0 (Ken approved)

**What:** Stop rejectâ†’naked bleed on Schwab BAR (pattern/protect â€” not symbol cut).

1. **NBBO submit gate** â€” refuse long stop if `stop >= bid`, short cover if `cover <= ask`; log `nbbo_gate|â€¦|result=OK|REFUSE`. Added `get_equity_ask_schwab` / `get_equity_bid_ask_schwab`.
2. **Post-fill 30s cool-down** â€” no OCO teardown / lock-replace while working protection exists (`SCHWAB_POST_FILL_PROTECT_COOLDOWN_SEC`, default 30). Naked still protected.
3. **Cancel/wait abort â†’ restore** â€” if cancel clears but wait fails, restore entry-distance stop (do not leave naked).
4. **Reject circuit** â€” 3 replace REJECTS / 10 min â†’ pause replaces 10 min; keep/restore entry stop.

**Files:** `schwab_ratchet.py`, `schwab_data.py`, `test_schwab_protect_parity_p0.py` (paper + Live synced).  
**Safeguards:** 2% / $0.50 max loss / $100 day / exposure **unchanged**.  
**Deploy:** Desktop restart **038** and **418** BAR only (Ken clicks shortcuts).

---

## 2026-08-01 â€” Immediate protect restore after reject (Ken)

**Symptom:** IONZ lock replace REJECT left lot naked ~14s until next sleep poll; ask often missing from reject lines.

**Fix:** On replace REJECT when flatten skipped (UPL not worse than -$0.50), place entry-distance stop immediately; log bid+ask; `urgent_protect` bypasses ratchet poll interval; background quote worker also runs `poll_arc_intrabar_protection` during bar scans (serialized via RLock).

**Files:** `schwab_ratchet.py`, `schwab_arc_protection.py`, `Scripts/run_schwab_trader_038.py`, `Scripts/run_schwab_trader_418.py`.

**Deploy:** Desktop restart 038/418 BAR (not fleet).

---

## v1.4.5 â€” Ratchet bid cushion + replace verify (2026-06-11)

**Symptom:** POET â€” `REJECTED: stop price must be â€¦ below the bid` on replace at bidâˆ’1Â¢ ($11.62 vs bid $11.63); engine logged success before Schwab async reject.

**Fix:** Default **3-tick** bid cushion (`SCHWAB_STOP_BID_TICKS`); fresh bid re-fetch immediately before replace; post-replace poll (`get_order_by_id` + working stop check, `SCHWAB_REPLACE_VERIFY_SEC`).

**Files:** `strategy_signals.py`, `schwab_ratchet.py`, `test_suite.py`.

**Deploy:** Restart Schwab live loop.

---

## v1.4.3 â€” Flat rule: appreciate past $250 OK (2026-06-11)

**Symptom:** INDP/POET engine lots â€” flat rule blocked all scans when MV > $250 after price ran, even though entry was under $250.

**Cause:** `_position_issue_reasons` treated live MV > cap like legacy over-cap positions.

**Fix:** Flag `exceeds_cap` only for legacy lots (no engine lot) or when **entry notional** exceeded $250. Appreciation on engine-opened trips no longer triggers flat rule.

**Files:** `Live_Schwab_Trader_v1.4.1_*.py`, `Paper_Schwab_Trader_v1.4.1_*.py`, `test_suite.py`.

**Deploy:** Restart Schwab live loop (`run_schwab_trader.cmd`).

---

## v1.4.4 â€” Ratchet on over-cap engine lots (2026-06-11)

**Symptom:** INDP (and similar) â€” fill under $250 cap, price runs, MV exceeds cap; wide OCO stop ($2.75) never ratchets while unrealized is well above $1.

**Cause:** `engine_may_order_symbol` blocks all orders when MV > $250; ratchet used the same gate.

**Fix:** `_may_manage_protection` in `schwab_ratchet.py` â€” ratchet and profit floor run on engine-opened lots regardless of MV; entry/flat-rule gates unchanged.

**Files:** `schwab_ratchet.py`, `test_suite.py`.

**Deploy:** Restart Schwab live loop to load shared module.

---

## v1.4.3 â€” Schwab exit parity: profit floor when bid blocks lock (2026-06-10)

**Ken approved deploy.** MRAM-class deadlock: ratchet could not raise OCO stop to $1 lock (Schwab bid rule); profit floor was blocked by open bracket â†’ position stuck on wide stop while Alpaca ratchet exited.

**Fix:** Set `lock_blocked_by_bid` when bid blocks lock stop; profit floor may **market exit** (cancel OCO + MKT sell) when winner slips below $1 despite bracket. Successful ratchet replace clears flag.

**Files:** `schwab_ratchet.py`, `test_suite.py`.

**Lane:** Schwab live only (shared modules). Restart Schwab loop to load.

---

## v1.4.2 â€” Schwab ratchet bid guard (2026-06-10)

**Symptom:** MRAM (and similar) â€” Schwab Message Center `REJECTED: stop price must be â€¦ below the bid for sell stop orders` when ratchet tries to raise OCO stop to $1 lock (e.g. STP $23.75 on 10 sh @ $23.65).

**Cause:** Ratchet used last/mark price only; Schwab requires sell stop **strictly below live bid**. When bid â‰¤ lock stop, replace spam fails.

**Fix:** `get_equity_bid_schwab()` (quote API) + clamp/skip in `schwab_ratchet.manage_long_ratchets` before `replace_order`. Wide bracket stop kept until bid allows lock.

**Files:** `schwab_data.py`, `schwab_ratchet.py`, `strategy_signals.py`, `test_suite.py`.

**Ken:** restart Schwab live loop to pick up module changes (no engine VERSION bump â€” shared modules only).

---

## v1.4.1 â€” dashboard publish path fix (2026-06-06)

**Symptom:** `Dashboard publish failed: No module named 'schwab_live_dashboard_publish'` after versioned layout move.

**Cause:** Engine looked for `Scripts/` next to `Traders/schwab/live/` instead of repo root.

**Fix:** `trader_registry.ROOT / "Scripts"` in `publish_schwab_live_feed` and `_scan_signals_fn`; `run_schwab_trader.py` adds `Scripts` to `sys.path` at startup.

**Files:** `Traders/schwab/{paper,live}/Live_Schwab_Trader_v1.4.1_20260606_122600.py` (and paper twin), `Scripts/run_schwab_trader.py`.

**Ken:** restart `Live_Schwab_Trader.py --loop --execute` â€” expect `Dashboard published: s3://...` on pulse cycles.

---

## 2026-06-03 session map (retroactive)

| Log file | Engine | Local start (approx) | Notable behavior |
|----------|--------|----------------------|------------------|
| `Schwab_first_log_06032026.txt` | v1.0.6 | 08:15 | Early shake-out day |
| `Schwab_second_log_06032026.txt` | v1.0.6 | 09:01 | |
| `Schwab_third_log_06032026.txt` | v1.0.8 | 09:28 | |
| `Schwab_fourth_log_06032026.txt` | v1.1.1 | 10:32 | |
| `Schwab_fifth_log_06032026.txt` | v1.1.1 | 10:32 | |
| `Schwab_sixth_log_06032026.txt` | v1.1.1 | 10:33 | |
| `Schwab_seventh_log_06032026.txt` | **v1.1.8** | 12:52 | **MARA incident:** 17Ã— duplicate Day stops @ $13.79; SELL market exit attempts |
| `Schwab_eighth_log_06032026.txt` | **v1.1.9** | 14:29 | MARA 3 sh HOLD; no stop spam; market closed heartbeat ~15:00 |
| `2026-06-03_232410_Log.txt` | v1.1.9 (body) | 14:29 | Auto archive tee of eighth session |
| `Schwab_NINEth_log_06032026.txt` | **v1.2.0** | 22:24 | Post-close restart; EOD/dashboard/runtime lines in startup; heartbeat only |
| `logs\schwab_trader_2026-06-03.log` | v1.2.0+ | 22:24+ | Continuous tee (same session as ninth) |

**Broker (unchanged overnight):** MARA 3 @ $14.075; GTC stop $13.80 + limit $14.65 (3:01 PM ET 06/03). Not flattened at EOD â€” v1.1.9 had no EOD flatten; session stopped before v1.2.0 could run at 3:50 PM ET.

---

## Weekend git bundle (when stable â€” Ken manual commit)

**One commit theme:** Schwab refresh + shared symbol selection (not split).

| Area | Include in commit |
|------|-------------------|
| **Symbol selection** | `Config/symbols_watchlist.json`, `watchlist_config.py`, `schwab_trader_engine.py` (v1.2.3), `Alpaca_Trader.py`, `trader_contract.py`, `test_suite.py` |
| **Schwab refresh** | `Scripts/schwab_live_dashboard_publish.py`, `Dashboard/schwab-live-dashboard.html` (v1.4.13 grey pills), `schwab_session_log.py`, `run_schwab_trader.cmd`, `schwab_ratchet.py`, `schwab_order_utils.py`, `schwab_data.py` |
| **Docs** | `Documentation/SCHWAB_TRADER_CHANGELOG.md`, `Documentation/README.md` |
| **Do not commit** | `Dashboard/schwab-live-data.json` unless you intentionally snapshot feed state |

**Before commit:** `py session_review.py` Â· one publish or trader cycle (`Dashboard published` in log) Â· `deploy.py dashboard` only if you want S3/CloudFront to match (say **deploy**). Agent git moratorium â€” you run git.

---

## Version history

### 2026-08-01 — BAR pause longs (BAR_ALLOW_LONGS=0)

Ken approved. New long entries off for one week on 038/418 BAR; shorts unchanged. Shared with Alpaca BAR via same env.

### v1.2.3 â€” 2026-06-04 (shared watchlist)

| Change | Operator impact |
|--------|-----------------|
| **`Config/symbols_watchlist.json`** | 12 symbols + weight 0â€“5; Schwab + Alpaca paper read same file |
| **weight 0** | Scan + dashboard only; `BLOCKED_WEIGHT_ZERO` on Alpaca BUY; Schwab skips entries |
| **Feed** | `symbol_weights`, per-signal `weight` / `trade_enabled` in `schwab-live-data.json` |
| **Dashboard** | v1.4.13 â€” weight **0** greys out condition pills |
| Override | `SYMBOLS_WATCHLIST_PATH` for alternate JSON |

Alpaca `SYMBOLS` no longer hard-coded (was 9 names / included MARA).

---

### v1.2.2 â€” 2026-06-04 (watchlist)

| Change | Operator impact |
|--------|-----------------|
| **MARA â†’ ZIM** on watchlist | Engine ignores open **MARA** (unmanaged; keep Schwab GTC bracket). Scans/new entries use **ZIM**. |

---

### v1.2.1 â€” 2026-06-04 (pre-open)

| Change | Operator impact |
|--------|-----------------|
| **Prior-session overnight hold** | Lots with `entry_date_et` before today: no `ensure_stop`, no ratchet, no SELL signal exit, no EOD flatten |
| Still skips when | GTC bracket/stop visible in open orders (same as v1.1.9) |
| Env override | `SCHWAB_NO_AUTO_STOP_SYMBOLS=MARA` forces skip even without state lot |

Startup log: `Overnight hold : prior-session lots â€” no auto stops/ratchet/SELL/EOD flatten`

---

### v1.2.0 â€” 2026-06-03 (evening, post-close)

**Files:** `schwab_trader_engine.py`, `schwab_data.py` (`seconds_to_rth_close`), `schwab_session_log.py`, `run_schwab_trader.cmd`, `test_suite.py`

| Change | Operator impact |
|--------|-----------------|
| **EOD flatten T-10** (3:50 PM ET) | Market-sell engine-managed longs â‰¤ $50 cap; cancel working orders first. **BKU / legacy skipped.** |
| **EOD entry lockout T-15** (3:45 PM ET) | No new BUY on watchlist |
| **Dashboard publish each cycle** | `schwab-live-data.json` â†’ S3 every loop (fixes stale open positions on dashboard) |
| **Runtime log** | `Strategy_Trader\logs\schwab_trader_{date}.log` â€” survives force-kill |
| Env | `SCHWAB_EOD_FLATTEN=0` disables flatten; `SCHWAB_DASHBOARD_PUBLISH=0` disables S3 publish |

**Ran as v1.2.0 in:** `Schwab_NINEth_log_06032026.txt` (startup also lists EOD flatten, dashboard publish, runtime log).

**Tests:** `test_schwab_eod_flatten_candidates`, `test_schwab_eod_entry_lockout_blocks_buy`, `test_schwab_session_log_runtime_append`

---

### v1.1.9 â€” 2026-06-03 (afternoon)

**Files:** `schwab_order_utils.py` (new), `schwab_ratchet.py`, `schwab_trader_engine.py`, `test_suite.py`

| Change | Operator impact |
|--------|-----------------|
| **Nested bracket detection** | `walk_orders` / `find_working_stop_sell` sees OCO/TRIGGER GTC legs |
| **No duplicate Day stops** | `ensure_initial_protective_stops` skipped when entry bracket or exit protection exists |
| **Profit floor** | Skips when entry bracket open; min hold `SCHWAB_PROFIT_FLOOR_MIN_HOLD_SEC` (default 300s) |

**Ran as v1.1.9 in:** `Schwab_eighth_log_06032026.txt` (MARA HOLD, no `ensure_stop` spam). **Prior bug:** v1.1.8 in `Schwab_seventh_log_06032026.txt`.

---

### v1.1.8 â€” 2026-06-03 (midday)

**Ran as v1.1.8 in:** `Schwab_seventh_log_06032026.txt`

| Issue | Symptom in log |
|-------|----------------|
| Bracket blind spot | `ensure_stop: MARA placed protective stop @ $13.79` every ~60s after 3:01 PM entry |
| Profit floor + cancel | `LIVE SELL MARA x3 @ MKT` after SELL signal; orders canceled in Schwab UI |

**Superseded by:** v1.1.9

---

### v1.1.1 â€” 2026-06-03 (morning)

**Ran as v1.1.1 in:** `Schwab_fourth` â€¦ `Schwab_sixth_log_06032026.txt` (details not reconstructed).

---

### v1.0.8 / v1.0.6 â€” 2026-06-03 (morning)

**Ran as v1.0.8 in:** `Schwab_third_log_06032026.txt` Â· **v1.0.6 in:** `Schwab_first` / `Schwab_second`

---

## After each code change

1. Bump `__version__` in `schwab_trader_engine.py`.
2. Add a **### vX.Y.Z** section here (what changed).
3. Next logâ€™s startup line confirms the bump automatically.

---

## Related docs

| Doc | Topic |
|-----|--------|
| `Documentation/SCHWAB_EXECUTION_CHECKLIST.md` | Live ops |
| `Documentation/SCHWAB_TRADER_PLAN.md` | Roadmap |
| `Documentation/logging_field_map.md` | Field meanings |
| `Documentation/SESSION_NOTES.md` | Narrative / incidents |
