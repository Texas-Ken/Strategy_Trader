# Strategy Trader — Decision Log

> **Purpose:** Records key decisions, problems encountered, and the reasoning
> behind changes. Written as a living document — updated after every session.
> Audience: Ken + future Claude sessions.

---

## 2026-05-12 — Day 1 Paper Trading Session

### Context
First live paper trading session. Target: run May 11–15, go/no-go decision
Friday May 16. Opening equity $1,000. 10 symbols. Alpaca paper account
PA3W0QOVH4BH.

---

### DECISION-001 — Schwab SIP data replaces Alpaca IEX feed
**Status:** Implemented (v1.8.0)
**Decision:** Use Charles Schwab priceHistory API for 5-minute bar data
instead of Alpaca's IEX feed.
**Reason:** Schwab SIP feed is the consolidated tape — 100% market volume,
real-time, no 15-minute delay. Alpaca free-tier IEX data has a delay that
would cause signals to fire on stale prices, reducing edge.
**Trade-off:** Requires Schwab OAuth token management (7-day refresh,
re-auth every Saturday).

---

### PROBLEM-001 — Claude session crashed (Windows "Not Responding")
**Time:** ~12:38 PM ET
**Cause:** `build_schwab_client()` was called at module level. If the
Schwab token file is missing or stale, `easy_client()` opens a browser and
blocks indefinitely waiting for the OAuth callback. With no timeout, the
process hung and Windows killed it.
**Fix:** Ensure token file exists before running `Alpaca_Trader.py`. Run
`python schwab_data.py` standalone first to complete OAuth if token is
missing. Long-term: add a timeout to the `get_price_history()` call.
**Lesson:** Any blocking network call at module import level is a crash risk.

---

### PROBLEM-002 — Wrong Alpaca account in settings.json
**Time:** ~12:52 PM ET
**Cause:** `settings.json` still had the API key for an old paper account
(PA3WHHNVWWQA). The new paper account is PA3W0QOVH4BH ("Kens $1000").
**Fix:** Updated API key and secret in settings.json to match the correct
paper account.
**Lesson:** Always verify `api.get_account().account_number` matches the
intended account on first run.

---

### DECISION-002 — Startup banner shows version, broker, account on line 1
**Status:** Implemented (v2.2.0 → v2.3.0 → v2.4.0)
**Decision:** First logged line of `strategy_trader` is always:
`Strategy Trader vX.X.X | Alpaca paper | Account: PAXXXXXXXX | Ken`
**Reason:** Instant confirmation of which version, which account, and which
mode (paper/live) is running. Eliminates ambiguity when multiple versions
or accounts exist.
**Implementation:** Account info fetched at module level (before any threads
start) so it always prints first.

---

### PROBLEM-003 — Banner race condition (3 iterations to fix)
**Time:** ~12:45–12:57 PM ET
**Cause:** `_watch_for_quit()` background thread started in `__main__`
before `run()` was called. Thread printed `[Trader] Type q + Enter...`
to stdout before the banner logged through the logger, causing out-of-order
output. Attempts to fix with `time.sleep(0.1)` and moving thread start
inside `run()` still lost the race because `api.get_account()` takes ~0.4s.
**Final fix:** Moved `api.get_account()` call to module level (before any
threads exist), so the banner logs immediately at import time.
**Lesson:** Don't fight race conditions with sleep. Eliminate the race by
ensuring ordering is structural, not timing-dependent.

---

### PROBLEM-004 — NameError: `_broker_mode` not defined
**Time:** ~13:11 PM ET
**Cause:** During the banner refactor, local variable `_broker_mode` was
removed from `run()` and replaced with module-level `_BROKER_MODE`. One
reference in the startup log block (`Alpaca Markets ({_broker_mode})`) was
missed.
**Fix:** Updated to `_BROKER_MODE` (v2.3.0).
**Lesson:** When renaming variables during refactor, grep for all references
before saving.

---

### DECISION-003 — SELL signal is long-exit only (no shorting)
**Status:** Implemented (v2.4.0)
**Decision:** SELL signal closes an existing long position only. No short
orders are ever submitted.
**Reason:** Alpaca paper accounts do not allow shorting by default. More
importantly, shorting volatile small-cap stocks (GRRR, CYPH, FCEL etc.)
with only a 2% stop is high risk. The EMA/RSI strategy was designed and
backtested as a long-only system.
**Previous behaviour:** SELL submitted a short bracket order, causing
`"account is not allowed to short"` API error on every SELL signal.
**Trade-off:** Misses downside moves. Acceptable for a $1,000 paper
account focused on proving long-side edge.

---

### OBSERVATION-001 — First trade: POET long @ $14.05
**Time:** ~13:14 PM ET
**Signal:** EMA20 (13.711) crossed above EMA50 (13.701), RSI 60.2 — clean
baseline strategy signal.
**Order:** 14 shares × $14.05 = $196.70 notional (19.6% of equity).
**Status at session end:** -$1.02 (-0.52%). Within normal intraday noise.
**Note:** BUY signal fired correctly. Bracket order submitted with 2% stop
and 2R take-profit.

---

### OBSERVATION-002 — BKU SELL signal fired but no position to close
**Time:** ~13:08 PM ET
**Signal:** EMA20 (46.042) crossed below EMA50 (46.044), RSI 43.4.
**Outcome:** No action taken (position = 0, long-exit only logic). Correct
behaviour under DECISION-003.
**Note:** BKU had been very close to a BUY signal earlier (EMA20 only
0.0123 above EMA50) but the cross had already happened in a prior bar.
Missed the entry.

---

### DECISION-004 — Dashboard position rows color-coded by P&L
**Status:** Implemented (dashboard v1.2.0)
**Decision:** Open position table rows highlighted light green when
unrealized P&L ≥ 0, light red when negative. Share quantity shown in
green bold text.
**Reason:** Instant visual read of position health at a glance without
reading numbers. Consistent with the existing green/red theme.

---

## Session Summary — May 12, 2026

| Item | Result |
|------|--------|
| Paper trading started | ✅ |
| First trade executed | ✅ POET long 14 shares |
| Go/no-go gates (backtest) | ✅ All 4 passing |
| Crashes / errors resolved | ✅ 5 issues resolved |
| Version at end of session | v2.4.0 (Alpaca_Trader) · v1.2.0 (dashboard) |
| Next session | May 13 — monitor POET, watch for new signals |
| Go/no-go decision | Friday May 16 |
