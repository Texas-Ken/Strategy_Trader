"""
===============================================================
Program: Strategy Trader
Author: Ken + Claude AI

Runtime version: VERSION constant only (search VERSION = in this file).
Do not add a duplicate Version: line here — session_review fails if present.
Release history: Changelog section below.

Description:
    Multi-symbol live/paper trading engine using Alpaca Markets for
    order execution on Alpaca; bar data from Schwab SIP (priceHistory).
    Symbols are configured via SYMBOLS and can be changed at any time
    without altering strategy logic.

    Uses config_loader for secure settings + redacting logger.
    Uses email_alerter for trade notifications.
    Uses trade_logger for persistent CSV + SQLite order history.
    Uses Schwab SIP 5-minute bars via market_data (BAR_DATA_MODE=schwab).
    Uses boto3 to publish data.json to S3 for the live dashboard.

    Strategy:
    - 20/50 EMA crossover signal on 5-minute bars (Schwab SIP data)
    - RSI(14) and VWAP contribute to confidence sizing (v2.23.0), not hard entry blocks.
      BUY: EMA20 crosses above EMA50, close above both EMAs.
      SELL: EMA20 crosses below EMA50, close below both EMAs.
      Flat + BUY opens long. Flat + SELL opens short when ALLOW_SHORTS is True.
      Long + SELL closes long. Short + BUY covers short.
      Signals are evaluated only on completed Schwab bars.
    - Position sizing: POSITION_SIZE_PCT of working balance per trade
    - Stop-loss: STOP_LOSS_PCT; take-profit: TAKE_PROFIT_R_MULT x risk (bracket orders)
    - Runs a continuous loop; sleeps between bar checks
    - EOD flatten at next_close - 10min (v2.11.7+). Trader exits.
    - SOD reconcile at startup (v2.11.7+). Clean state every morning.

    Risk controls:
    - MAX_TOTAL_EXPOSURE_PCT (40%): total deployed notional across all
      open positions is capped at 40% of equity. At POSITION_SIZE_PCT
      = 0.20 this allows at most 2 simultaneous positions.
    - Entry lockout (v2.23.1): no new entries within 15 minutes of close.
    - EOD flatten (v2.11.7): all positions closed at T-10min via market.
    - Post-close audit (v2.11.7): re-verify flat 60s after close.
    - SOD reconcile (v2.11.7): flatten/cancel anything left over from
      yesterday before opening a fresh session.
    - unwind_all_positions(): emergency-stop path via Ctrl+C, unchanged.

    Dashboard data flow:
    - After every trading loop iteration, write_dashboard_data() builds
      a JSON snapshot of current account state, open positions, and
      per-symbol signals, then uploads it to S3 as data.json.
    - v2.11.7: data.json now includes 'activity_log' (last 50 rows from
      trade_logger), each with a 'status' field that reflects the most
      recent broker state for that order. Statuses reconcile each loop
      via reconcile_pending_orders().

    Data sources:
    - Bars    : Charles Schwab priceHistory (SIP consolidated tape,
                100% market volume) via schwab-py + schwab_data module.
    - Orders  : Alpaca Markets paper/live REST API.
    - Equity  : Alpaca Markets account endpoint.

Changelog:
    2.23.19 - Alpaca REG/TAF/CAT fees in framework balance: fetch FEE activities since
             reset; realized_pl_* and working balance net of fees (live equity unchanged).
    2.23.18 - Startup + pre-trade Alpaca shortable check; no error email on non-shortable symbols.
    2.23.17 - Paper: restore $1k framework working balance (SIMULATED_EQUITY + P/L); WQA equity for broker only.
    2.23.16 - Quiet console: one scan line per symbol on first loop (then HOLD silent).
    2.23.15 - Paper lane only: ALLOW_SHORTS=True (live stays long-only).
    2.23.14 - QUIET_CONSOLE: throttle dashboard line; dedupe order/PDT errors; no SELL-flat/live_verify spam.
    2.23.13 - QUIET_CONSOLE_LOG: no per-symbol HOLD spam; no closed-market TTY spinner.
    2.23.12 - Pulse off; status line throttled when unchanged (5 min); no auto-exit after EOD audit.
    2.23.11 - SYMBOLS: drop HIPH; add SOUN, NIO -> AIXI, QTEX, QUCY, CODX, YMAT,
             GRRR, MARA, SOUN, NIO (paper + live).

    2.23.10 - Long-only week (paper + live): ALLOW_SHORTS=False; SYMBOLS May31 top-long
             screen + GRRR/MARA -> AIXI, QTEX, QUCY, CODX, HIPH, YMAT, GRRR, MARA.
             data.json: long_entries_enabled, short_entries_enabled, symbols[].
             SELL when flat = exit long only (no sell-to-open).

    2.23.9 - PAPER-ONLY PDT entry-guard bypass (PAPER_PDT_ENTRY_GUARD_ENABLED=False):
             paper lane no longer preemptively blocks entries at daytrade_count>=3 so it
             can open positions before its day-trade window clears (testing MARA/AM). LIVE
             still fully enforces PDT (real money) — gated on TRADING_ENV. Guard-only; no
             order-path logic change. Alpaca paper broker still blocks a 4th same-day
             round-trip on exit when equity < $25k.

    2.23.8 - Market-closed heartbeat (paper, display-only): single CT timestamp + version.
             TTY -> in-place spinner line (no per-60s log spam); non-TTY/log -> one
             throttled line (every 15 min) carrying version, timestamp from the CT logger
             prefix. Removed the redundant in-message [UTC] stamp (was double timestamp).
             No trading/P&L/order-path changes. Live lane unchanged.

    2.23.7 - SYMBOLS (paper): add MARA, AM -> UPXI, RDW, SOBR, RXT, NOK, ASST, PIII,
             MARA, AM. MARA re-added at operator request (was dropped v2.22.29 per
             May 23 backtest); AM (Antero Midstream) new. Live lane unchanged.

    2.23.6 - T+2 symbol cooldown OFF (paper + live); same-day re-entry allowed. Set
             SYMBOL_T2_COOLDOWN_ENABLED = True to restore v2.23.3 behavior.
             data.json positions[] includes stop_price (working bracket stop leg).

    2.23.5 - PDT entry guard on paper + live (equity < $25k): block new entries at 3 day trades
             or when PDT-flagged; EOD flatten unchanged (PDT swing mode remains live-only, off).

    2.23.4 - Paper lane: remove SIMULATED_EQUITY / ALPACA_STRATEGY_OFFSET framework; working
             balance and sizing use Alpaca equity (same as live). Paper account PA3988IR7Q55.

    2.23.3 - T+2 symbol cooldown (paper + live): block new entries for 2 NYSE sessions after a
             same-day FIFO round-trip; EOD flatten always runs (LIVE_PDT_SWING_MODE off).

    2.23.2 - Live PDT guard (equity < $25k): skip EOD flatten (hold overnight); block new
             entries when daytrade_count >= 3 or PDT-flagged (Alpaca rejection prevention).

    2.23.1 - Entry lockout T-15 min (no new long/short); EOD flatten unchanged T-10 min.

    2.23.0 - Weighted sizing: trend/vol/position confidence (0-10) replaces soft entry
             blocks (RSI window, VWAP short, exposure cap, stop-out re-entry). Hard safety
             kept: daily loss, EOD lockout, stale bar, live verify, capital guard $250/$400.
             LIVE_STALE_EXIT_ENABLED=False (paper already off).

    2.22.33 - Paper lane: stale intraday exit (CLOSED_STALE) disabled; live unchanged.
    2.22.32 - Paper lane: Alpaca last trade/quote every 5s on open positions; pre-entry
              live vs 5m bar verify; outlier tick filter; min 10s between ratchet stop replaces.
    2.22.31 - Revert v2.22.30: activity_log publishes SYMBOLS only (no off-watchlist fills).

    2.22.29 - SYMBOLS: May 23 backtest dual-side winners (no_vwap long+short):
              UPXI, RDW, SOBR, RXT, NOK, ASST, PIII (replaces CDXS, BLZE, MARA).

    2.22.27 - Ratchet: tight trail as soon as arm fires (>= $1 unrealized); below $1
              keep 2% bracket only (neutral/loss have room). Dropped $2.50 tier gap.

    2.22.26 - Ratchet trail tiers: tight when clearly profitable (>= $2.50 unrealized);
              below $1 arm keep initial 2% bracket only (neutral/loss have room).

    2.22.25 - Ratchet poll 10s (was 30s); warn when armed but stop not tightened;
              COVERED/EXITED only when close/cover succeeds (qty locked → COVER_SKIPPED).

    2.22.24 - Paper realized P/L for working balance uses FIFO closed trips
              (get_closed_trade_metrics), not cash-flow fill sums (fixed ~$605 bug).

    2.22.23 - Paper working balance = SIMULATED_EQUITY + realized since reset +
              open P/L (dashboard $1,000 + P/L). Offset kept for diagnostics only.

    2.22.22 - Paper offset: no auto snap to $1,000 on restart. Calibrate only when
              PAPER_FRAMEWORK_RESET=1 (bug-test / formal reset). Normal runs keep
              ALPACA_STRATEGY_OFFSET from env (run_trader.cmd) so working balance
              carries session P&L (e.g. $1,002.31).

    2.22.21 - Startup: resolve_trading_env() prompt (paper/live) before broker connect;
             broker_paper vs broker_live keys via config_loader 1.5.0.

    2.22.20 - paper_metrics win_rate_pct = 100% - losing% (breakeven is not a loss).

    2.22.19 - paper_metrics win rate: count long + short closed round-trips (FIFO),
             same legs as dashboard activity_log (incl. sell_short covers).

    2.22.18 - Stop-out block: never block after CLOSED_UNWIND; fix market-fill
             pairing so unwind/exit sells do not corrupt stop-out detection.

    2.22.17 - data.json P/L contract: realized_pl_today = Alpaca FILL sum only;
             removed framework_trades_pl (closes.csv must never override broker truth).

    2.22.16 - framework_trades_pl uses Alpaca FILL sum (matches activity log).

    2.22.15 - Ratchet: never cancel bracket TP (Alpaca drops stop too); rebuild stop
             without wiping exit orders; verify sell stop exists every poll.

    2.22.14 - Signal payload: bars_since_cross_up/down, ema_gap, price_minus_ema20/50.

    2.22.13 - Dashboard: framework_trades_pl from trade_logger closes vs buy
              entry (correct unwind P&L when Alpaca fill price = entry).

    2.22.12 - Ratchet trail uses min($0.50, 2% of entry) so low-priced symbols
              (e.g. CDXS) can trail stops toward bracket TP. Cancel TP only
              after the ratchet stop reaches the TP zone (keeps 2R limit until then).

    2.22.11 - Paper offset calibration when flat (no positions/orders), even
              after the open. Skips only when flat restart would erase session
              state (open positions or working orders).

    2.22.10 - Paper SOD: calibrate ALPACA_STRATEGY_OFFSET to current equity
              so working balance opens at SIMULATED_EQUITY ($1,000). Skipped
              on market-open restart and when ALPACA_STRATEGY_OFFSET env set.

    2.22.9 - trade_logger v1.4.0: each signal row stores completed-bar
             bar_end_utc / bar_end_et, vwap, below_vwap for replay audit.
             Order path unchanged (submit before log).

    2.22.8 - Profit ratchet trail price: Alpaca quote only (no Schwab 1m
             high/low). Entries still use Schwab 5m bars.

    2.22.7 - Live: working balance = Alpaca equity (no offset). Paper:
             equity - 98985.32. Override offset via ALPACA_STRATEGY_OFFSET env.

    2.22.6 - Paper/live dashboard split: TRADING_ENV and DASHBOARD_S3_KEY
             env vars (paper: data.json; live: live-data.json). Payload
             includes environment + dashboard_key.

    2.22.5 - SYMBOLS: CDXS, BLZE, MARA only (drop BW, HPP). Formal test
             reset unchanged (2026-05-20 SOD). Trade logs archived/trimmed.

    2.22.4 - Activity log from 2026-05-20 00:00 ET only (matches formal SOD);
             Alpaca fills filtered to live SYMBOLS list.

    2.22.3 - Trade log display after 5/19: dashboard activity + local logs
             show rows on/after 2026-05-19 00:00 ET (5/18 hidden). P&L
             reset remains 2026-05-20 SOD (TRADE_LOG vs RESET timestamps).

    2.22.2 - Formal paper test cutover 2026-05-20 SOD (ET):
             RESET_* and PAPER_METRICS_START_ET set to 2026-05-20T00:00:00.

    2.22.1 - Bar data locked to Schwab SIP (BAR_DATA_MODE=schwab).

    2.22.0 - Bar data auto-backend (Alpaca SIP when subscribed):
             market_data probes Alpaca recent SIP at startup; uses
             Alpaca-only bars if no degrade. Otherwise keeps Schwab SIP
             (paper free tier lacks recent SIP). BAR_DATA_MODE env:
             auto | alpaca | schwab. Lazy Schwab OAuth when not needed.

    2.21.0 - Faster profit ratchet (30s poll):
             While market is open, re-run manage_position_profit_ratchets
             every RATCHET_POLL_SEC during loop sleep (not only each 60s
             bar cycle). Trail price = max/min of Alpaca quote and Schwab
             1-minute bar high/low (forming 1m bar included; no 30s bars
             on Schwab). Signals remain on completed 5-minute bars.

    2.20.1 - Ratchet execution fix:
             Find bracket legs without symbols= filter (Alpaca often
             omits children). Log arm/replace/cancel steps. If replace
             fails, cancel exit-side orders and submit standalone stop.

    2.20.0 - Profit target raised to $1.50 per trade:
             Ratchet arms at >= $1.50 unrealized, locks >= $1.50 on
             the position; trail cushion $0.75. Profit bank threshold
             $1.50 if re-enabled. SYMBOLS: CDXS, BLZE, MARA, BW, HPP.

    2.19.0 - No re-entry after losing stop-out (ET day):
             BLOCK_REENTRY_AFTER_STOP_OUT blocks new brackets on a
             symbol after a losing stop/stop_limit fill today.

    2.18.1 - Dashboard session P&L:
             opening_equity / realized_pl_today / unrealized_pl_today
             from working-balance math at trader startup (fixes bogus
             Trades line e.g. -$197 when true session loss ~$17).

    2.18.0 - Ratchet-only profit protection:
             Disabled $1+ profit bank (market take-profit). Above
             POSITION_PROFIT_ARM_DOLLARS unrealized, only the stop
             ratchet runs (tighten stop, cancel bracket TP). Bracket
             leg lookup includes held/new child orders, not only open.

    2.17.1 - Profit bank + ratchet bracket fix:
             Market-closes positions when unrealized P&L reaches
             POSITION_PROFIT_BANK_DOLLARS ($1). Ratchet now tightens
             the stop before cancelling take-profit (Alpaca bracket
             cancel could remove both legs). Re-submits a standalone
             stop if the protective leg disappears. Stale entry time
             uses earliest opening-side fill, not the latest fill.

    2.17.0 - Stale position time exit:
             After STALE_POSITION_MINUTES in a trade, if the position
             high-low range is within a tight band and unrealized P&L is
             not negative, close at market to free exposure (CLOSED_STALE).

    2.16.0 - Per-trade profit ratchet (stop-only after arm):
             When open-position unrealized P&L exceeds $1.00, the trader
             cancels the bracket take-profit leg and ratchets the stop
             each loop. Longs raise the sell stop to max(entry + $1/qty,
             price - $0.50); shorts lower the buy stop to min(entry -
             $1/qty, price + $0.50). Stops only tighten; at least $1.00
             profit remains locked once armed.

    2.15.1 - Short entries require VWAP:
             New short positions require completed-bar close below session VWAP
             (matches with_vwap backtest leg). Long entries remain no-VWAP.

    2.15.0 - Long/short trading (research-promoted):
             ALLOW_SHORTS enables short entries on bearish SELL signals when flat.
             Long entries unchanged on BUY. Short positions use sell-to-open brackets
             with inverted stop/take-profit. close_short_position covers on BUY signal.
             Capital guard applies to short entries. Unexpected-short tripwire only
             when ALLOW_SHORTS is False. Dashboard adds short-setup display fields.

    2.14.0 - Closed-trade paper metrics:
             Dashboard payload now includes broker-truth closed round-trip
             metrics computed from Alpaca FILL activities: trade count,
             wins/losses, win rate, realized P&L, average R, and realized
             win/loss R:R when both winners and losers exist.

    2.13.9 - Close-position race handling:
             Alpaca "insufficient qty available" rejects during signal exits
             are treated as already-closed/reserved position races. The trader
             logs a warning and continues instead of sending an error alert.

    2.13.8 - Market clock network resilience:
             Alpaca /clock connection resets now log a warning and skip the
             current loop cycle instead of crashing the trader process.

    2.13.7 - Removed daily profit lock:
             The $1/day target is a success metric, not a trading lockout.
             Removed daily profit lock persistence, new-entry blocking, and
             daily-goal trailing-stop management. Daily loss lockout remains.

    2.13.6 - Signal condition payload:
             Dashboard signal payload now includes display-only BUY condition
             booleans: crossed_up, ema_above, price_above_emas, and
             rsi_buy_ok. These expose the same completed-bar context used by
             the strategy without changing order logic.

    2.13.5 - Dashboard activity uses Alpaca fills:
             activity_log now publishes recent Alpaca FILL activities only.
             This removes scan-signal clutter and shows broker-truth fills
             such as bracket stop exits that local trades.db may not log.

    2.13.4 - Signal payload price:
             Dashboard signal payload includes the latest completed Schwab
             5-minute bar close as `price` for display beside RSI. This is
             display-only and does not change signal or order logic.

    2.13.3 - Stop-only daily goal exit:
             After the daily goal trailing mode activates, fixed take-profit
             exits are removed and replaced with a standalone ratcheting stop.
             This lets the winner continue while Alpaca still holds a stop
             order as the record-of-truth protective exit.

    2.13.2 - Mid-session restart safety:
             SOD reconcile now preserves Alpaca positions/orders when the
             trader is restarted while the market is open. It still logs the
             state and runs the short-position tripwire, but it no longer
             treats same-session positions as overnight leftovers to force
             close/cancel.
             Also moved SOD forced-close logging after a successful Alpaca
             close call so failed close attempts do not appear as completed
             audit closes in trades.db.

    2.13.1 - Daily goal trailing stop:
             Reworked the daily profit lock so it does not immediately
             flatten. Once Working Balance is at least $1.00 above the
             session start, the trader blocks new BUY entries and ratchets
             existing long stop orders upward. The desired stop is the
             higher of: entry plus enough per-share profit to protect the
             $1 daily goal, or current price minus $0.50. Stops only move
             up, never down.

    2.13.0 - Daily profit lock:
             Added DAILY_PROFIT_LOCK_DOLLARS = $1.00. Once Working
             Balance is at least $1.00 above the session starting
             Working Balance, the trader cancels open orders, closes
             open positions, and blocks new BUY entries for the rest
             of the process. This aligns paper trading behavior with
             the current operating goal of protecting a $1/day gain.

    2.12.9 - Confirmed screen-candidate watchlist:
             Updated active symbols to the top 10 selected candidates
             from the Finviz/Merrill/Schwab 50-candidate Schwab
             backtest: CCCC, HPP, MARA, HCWB, AGPU, CHGG, ZIP,
             CDXS, BW, BLZE.

    2.12.8 - Preferred9 watchlist:
             Updated live scan symbols to the mixed two-week learning
             basket: BKU, SBLK, GRRR, MARA, SEGG, ZIP, HPP, SABR, LFMD.

    2.12.7 - Startup dashboard refresh:
             Trader now publishes a fresh data.json snapshot immediately
             after startup/SOD reconcile, even when the market is closed.
             This prevents the public dashboard from showing stale prior
             session values after weekend maintenance.

    2.12.6 - Strategy balance offset model:
             Working Balance now ties directly to Alpaca equity using
             Strategy Balance = Alpaca Equity - ALPACA_STRATEGY_OFFSET.
             Offset set to $99,003.85 so Alpaca $100,003.85 maps to
             Strategy $1,000.00. This preserves Alpaca as execution/
             account truth while keeping sizing in the $1,000 framework.

    2.12.5 - Daily balance-loss lockout:
             Added MAX_DAILY_BALANCE_LOSS_DOLLARS = $100. If current
             Working Balance falls more than $100 below the session
             starting Working Balance, new BUY entries are blocked for
             the rest of the process. Existing positions remain managed
             by their bracket orders and EOD flatten.

    2.12.4 - Shutdown semantics:
             Ctrl+C and q/quit now stop the program without unwinding
             positions. Emergency liquidation is now explicit via the
             console command "unwind", which calls unwind_all_positions().

    2.12.3 - Pulse-mode scan logging:
             Repeated unchanged HOLD scans now emit a compact heartbeat
             instead of logging every symbol line every minute. Full
             per-symbol lines still print on first scan, signal/outcome/
             position changes, new completed bar timestamp, and meaningful
             EMA/RSI movement. This reduces log noise while preserving
             anomaly visibility.

    2.12.2 - Capital safety guard:
             Added hard paper-framework order caps so the Alpaca
             $100k margin sandbox can never accidentally size orders
             off raw broker equity again. MAX_ORDER_NOTIONAL_DOLLARS
             blocks any single order above $250, and
             MAX_DEPLOYED_NOTIONAL_DOLLARS caps total deployed notional
             at $400 regardless of Alpaca account size. The guard runs
             inside submit_bracket_order before api.submit_order, so it
             is a final pre-broker circuit breaker.

    2.12.1 - Strategy confirmation alignment:
             compute_signal now enforces the finalized Dual-EMA + RSI
             rules. BUY requires EMA20 crossing above EMA50, close above
             both EMAs, and RSI between 50 and 70. SELL requires EMA20
             crossing below EMA50, close below both EMAs, and RSI between
             30 and 50. This replaces the looser "not overbought/not
             oversold" filter from v2.12.0.

    2.12.0 - CRITICAL FIX — Position sizing now uses simulated
             working balance, not Alpaca raw equity. + Realized P&L
             now computed correctly (round-trips only).

             Bug 1 (sizing): v2.11.9 calc_notional(equity) was
             called with get_equity() = Alpaca raw equity ≈ $99,875
             (paper account). 20% sizing produced ~$19,975 notional
             per trade. Intended sizing on the $1,000 framework was
             $200. First live BUY (FLY, 14:01 ET 15 May) deployed
             495 shares for $19,940 — oversized by ~100×. The
             SHAKEDOWN banner claimed sizing was off the $1,000
             budget, but the code never honored that.

             Bug 2 (realized P&L): get_realized_pl_from_alpaca and
             get_realized_pl_from_alpaca_after_ts summed
             (sell_value - buy_value) over every FILL since the
             cutoff. For closed round-trips this is correct. For
             OPEN positions it reports the buy notional as a
             realized loss. After the FLY entry, realized_pl_since
             _reset published as -$19,961.85 instead of +$1.50.
             Dashboard Working Balance computed against that lie:
             $1,000 + (-$19,961.85) + (-$23.12) = $-18,984.97.

             Fix 1 (sizing):
               • New constant SIMULATED_EQUITY = 1000.00.
               • New helper get_working_balance() returning
                 SIMULATED_EQUITY + realized_pl_since_reset +
                 sum(unrealized_pl across open positions).
               • calc_notional(working_balance) replaces
                 calc_notional(equity). All call sites switched.
               • Exposure cap also computes against working balance,
                 not equity. Otherwise the 40% cap is meaningless
                 at $99k.
               • Main-loop log line shows Working Balance and
                 Alpaca Equity side by side so the operator can see
                 both numbers and verify they're divergent by design.

             Fix 2 (realized P&L):
               • New get_open_position_symbols() returns the set of
                 symbols currently flat-or-not on Alpaca.
               • Both get_realized_pl_from_alpaca and the _after_ts
                 variant now skip fills whose symbol has an open
                 position. The realized number reflects only fully
                 closed round-trips, which is what the dashboard
                 and the working balance need.
               • Bracket entry day: realized = $0 until the trade
                 closes. Then it pops correctly.
               • If get_open_position_symbols() fails (API down),
                 the function falls back to ALL-fills behavior with
                 a logged WARNING — same as today's behavior — so
                 transient Alpaca outages do not zero out the
                 displayed realized P&L.

             Audit: 16 get_equity() call sites grepped. 5 (the
             sizing/exposure ones inside the main loop) switched to
             get_working_balance(). The remaining 11 (startup
             banner, shutdown alert, dashboard payload's raw Alpaca
             field, EOD/SOD log lines) kept as get_equity() — they
             intentionally report the underlying Alpaca number.

             No changes to: signal logic, EOD lifecycle, SOD
             reconcile, bracket-order structure, Schwab data flow,
             email alerts. Strategy parameters unchanged.

             BEFORE FIRST RUN — manual steps required:
               1. Confirm any open positions are closed (EOD
                  flatten at 15:50 ET handles this on 15 May).
               2. Verify SIMULATED_EQUITY constant matches the
                  framework budget on your to-do list ($1,000).
               3. Run python -c "from Alpaca_Trader import
                  get_working_balance; print(get_working_balance())"
                  → should print a number near $1,000 (± realized
                  since reset), NOT near $99,000.

    2.11.9 - Reset cutoff is now a TIMESTAMP, not a DATE.

             Bug: v2.11.8 used RESET_DATE_ET = "2026-05-14" (date)
             and passed it to Alpaca's get_activities(after=...) as
             "2026-05-14T04:00:00Z" — midnight ET May 14. Every FILL
             from that midnight onward was summed, including ~$376
             of pre-12:58 PM fills from prior trader versions.
             Result: realized_pl_since_reset published as +$377.55
             when Alpaca-truth was +$1.50. Dashboard Working Balance
             read the lie and showed $1,377.55 instead of $1,001.50.

             Fix: new constant RESET_TIMESTAMP_ET = "2026-05-14T12:58:09"
             (the timestamp of the first fill that should count).
             New helper get_realized_pl_since_timestamp() converts ET
             timestamp → UTC ISO and passes that to get_activities.
             get_realized_pl_since_reset() now uses the timestamp.
             get_realized_pl_today() unchanged — date-based cutoff
             is correct for the "today" window.

             Dashboard payload also publishes reset_timestamp alongside
             reset_date so the dashboard can display the precise cutoff.

             No other changes. realized_pl_today logic untouched.
             EOD lifecycle, SOD reconcile, signal logic all unchanged.

    2.11.8 - Realized P&L now computed directly from Alpaca FILL
             activities (ground truth) instead of from local trades.db.
             Two new fields published in data.account every loop:
               realized_pl_today       — fills since 00:00 ET today
               realized_pl_since_reset — fills since RESET_DATE_ET
             Plus reset_date and risk_budget for dashboard convenience.
             Solves the long-standing gap where trader logged BUY orders
             only — sells, bracket TP/SL fills, EOD flattens, and
             manual unwinds were all invisible to the local DB. Alpaca's
             activities endpoint knows about every fill regardless of
             origin, so realized P&L is now always correct in real time.
             Dashboard hardcoded REALIZED_PL_BACKFILL table no longer
             required; can be removed once this is deployed.
             RESET_DATE_ET = "2026-05-14" (Paper Week 2 reset).
             NOTE: TZ offset hardcoded to EDT (-4). Switch to -5 for EST
             after Nov DST change, or replace with zoneinfo. Acceptable
             for the current paper window; revisit before EST.

    2.11.7a- Added module version tracking. Every module now exposes
             a __version__ constant; Alpaca_Trader imports all five at
             load time and logs them in the startup banner under a
             "Module versions" block. Versions also published in
             data.json under 'module_versions' so the dashboard can
             surface stale-file drift. Motivated by the v2.11.6b
             symbol-list drift bug — a stale module is now visible at
             a glance instead of requiring a code diff to detect.
             Current versions:
               Alpaca_Trader.py  v2.11.7a
               config_loader.py  v1.4.0
               email_alerter.py  v1.0.0
               trade_logger.py   v1.2.0
               schwab_data.py    v1.0.0

    2.11.7 - SHAKE-OUT bundle Part 2 (May 14, late evening):

             EOD LIFECYCLE: trader now liquidates and exits at
             next_close - EOD_LOCKOUT_MINUTES (default 10 minutes).
             Uses api.get_clock() so half-day sessions trigger correctly
             without hardcoded times.
               Phase 1: at T-10min, set _eod_lockout flag. New BUY
                        signals are blocked. Signal-flip SELL closes
                        still execute (reduce risk, can't add it).
               Phase 2: eod_flatten() — cancel_all_orders, then close
                        every position via api.close_position (server-
                        side sized, no overshoot). Log-only, no email.
               Phase 3: post_close_audit() — runs once after market
                        clock flips closed + POST_CLOSE_GRACE_SEC.
                        If anything found, force-close + cancel + send
                        ANOMALY email. If clean, log and exit.
               After audit: alert_shutdown sent, get_summary logged,
                        trader exits. Operator powers down PC.

             SOD LIFECYCLE: sod_reconcile() runs at top of run() BEFORE
             alert_startup. Fetches positions and open orders. If both
             empty, log clean-start and continue. If anything found,
             force-close + cancel + send ANOMALY email. This catches
             yesterday-EOD-didn't-complete scenarios.

             ACTIVITY LOG STATUS: trade_logger orders table gained
             'status' and 'order_id' columns. submit_bracket_order
             records SUBMITTED + returned order_id. New function
             reconcile_pending_orders() runs once per loop after the
             scan, polls Alpaca for any order still in SUBMITTED or
             PARTIAL state, and updates the row to FILLED, CANCELLED,
             REJECTED, EXPIRED, or PARTIAL as appropriate.

             SIGNAL STATUS: log_signal calls now include an outcome
             field — HOLD (no action), ENTERED (BUY → submit_bracket),
             EXITED (SELL → close_long), BLOCKED_LOCKOUT,
             BLOCKED_CAP, SKIPPED_FLAT, SKIPPED_ALREADY_LONG.

             CLOSE STATUS: log_close calls tag the reason as
             CLOSED_SIGNAL, CLOSED_FLATTEN, CLOSED_AUDIT,
             CLOSED_MANUAL, or CLOSED_UNWIND. (Existing reason field
             repurposed; values are now standardized terminal states.)

             DASHBOARD: data.json now includes activity_log[] with
             timestamp, symbol, event, status, detail. Last 50 rows.

             OUT OF SCOPE for v2.11.7 (deferred):
             - Watchlist.json migration (Sat May 16 priority)
             - Bracket TIF research (answered today: DAY children
               cancelled cleanly by close_position; EOD flatten makes
               overnight survival moot)
             - Realized math FIFO rewrite (separate weekend item)
             - Banner version-mismatch bug observed in 12:09 PM log
               (logged but not fixed — cosmetic)

    2.11.6b- Fixed SYMBOLS list (9-symbol active watchlist).
    2.11.6a- Hotfix: polled-sleep on market-closed branch.
    2.11.6 - SHAKE-OUT bundle Part 1: long-only enforcement,
             close_long_position helper, log_close gap closed,
             q+Enter responds within 1 second, tripwire monitor.
    1.9.0  - write_dashboard_data + S3 publishing.
    1.8.0  - Schwab SIP bar source.
    1.7.0  - Strategy Trader rename, MAX_TOTAL_EXPOSURE_PCT.
    1.6.0  - Whole-share notional ordering.
    1.5.0  - GRRR/SBLK/BKU watchlist.
    1.4.0  - trade_logger wired in.
    1.3.0  - email_alerter wired in.
    1.2.0  - Full strategy body.
    1.1.0  - config_loader wired up.
    1.0.0  - Initial scaffold.
===============================================================
"""

import json
import os
import sys
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta

import pandas as pd
from requests.exceptions import RequestException

try:
    from alpaca_trade_api import REST
    from alpaca_trade_api.rest import APIError
except ImportError as exc:
    raise ImportError(
        "alpaca-trade-api is not installed. "
        "Run: pip install alpaca-trade-api"
    ) from exc

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    BOTO3_AVAILABLE = True
except ImportError:
    BOTO3_AVAILABLE = False

from config_loader import load_settings, get_broker_config, get_logger, resolve_trading_env
from config_loader import __version__ as CONFIG_LOADER_VERSION
from email_alerter import alert_buy, alert_sell, alert_error, alert_startup, alert_shutdown
from email_alerter import __version__ as EMAIL_ALERTER_VERSION
from trade_logger import (
    init_db, log_order, log_close, log_signal, get_summary,
    update_order_status, get_pending_orders, get_recent_activity,
    set_display_cutoff_et, get_symbols_unwind_closed_today_et,
    log_order_event, log_order_event_from_alpaca, record_alpaca_orders,
)
from trade_logger import __version__ as TRADE_LOGGER_VERSION
import market_data
from alpaca_data import __version__ as ALPACA_DATA_VERSION
from alpaca_data import get_live_trade_price
from market_data import __version__ as MARKET_DATA_VERSION
from schwab_data import __version__ as SCHWAB_DATA_VERSION

# ===============================================================
# VERSION
# ===============================================================
VERSION = "2.23.19"
__version__ = VERSION  # PEP 396 — single source of truth for imports and tools

# Bar data: schwab (default) | auto | alpaca. Env BAR_DATA_MODE overrides.
BAR_DATA_MODE = "schwab"

# Market-close entire position at unrealized >= this level. Off = ratchet only.
USE_PROFIT_BANK = False
# Stop-out re-entry: False = symbol may re-enter same day (scored in position_score).
BLOCK_REENTRY_AFTER_STOP_OUT = False
# Same-day round-trip closed → no new entry until T+N US trading sessions (paper + live).
SYMBOL_T2_COOLDOWN_ENABLED = False
SYMBOL_T2_COOLDOWN_TRADING_DAYS = 2
T2_COOLDOWN_LOOKBACK_CALENDAR_DAYS = 21

# VWAP no longer blocks shorts; VWAP still contributes to trend_score / sizing.
SHORT_REQUIRES_VWAP = False

# ===============================================================
# LOGGER & CONFIG
# ===============================================================
logger     = get_logger("strategy_trader")

TRADING_ENV = resolve_trading_env()
os.environ["TRADING_ENV"] = TRADING_ENV
# Paper: shorts on SELL when flat. Live: long-only (set ALLOW_SHORTS=1 to override).
ALLOW_SHORTS = TRADING_ENV == "paper" or os.environ.get(
    "ALLOW_SHORTS", ""
).strip().lower() in ("1", "true", "yes")
settings   = load_settings()
if not (os.environ.get("DASHBOARD_S3_KEY") or "").strip():
    os.environ["DASHBOARD_S3_KEY"] = (
        "live-data.json" if TRADING_ENV == "live" else "data.json"
    )

broker_cfg = get_broker_config(settings, TRADING_ENV)
logger.info(
    "Trading env: %s | Alpaca URL: %s",
    TRADING_ENV.upper(),
    broker_cfg["base_url"],
)

api = REST(
    broker_cfg["api_key"],
    broker_cfg["secret_key"],
    broker_cfg["base_url"],
)

# ===============================================================
# STRATEGY PARAMETERS
# ===============================================================
from watchlist_config import (  # noqa: E402
    broker_trade_matrix,
    dashboard_symbols,
    is_tradeable_alpaca,
    symbol_weight,
    watchlist_path,
)

SYMBOLS = dashboard_symbols()  # Config/symbols_watchlist.json — aligned with Schwab lane
POSITION_SIZE_PCT  = 0.20
STOP_LOSS_PCT      = 0.02
TAKE_PROFIT_R_MULT = 2.0
# Per-trade profit ratchet (v2.16.0): arm when unrealized P&L > ARM, then
# cancel bracket TP and tighten stop only (never loosen; lock >= LOCK).
POSITION_PROFIT_ARM_DOLLARS    = 1.00
POSITION_PROFIT_LOCK_DOLLARS   = 1.00
POSITION_TRAIL_CUSHION_TIGHT_DOLLARS = 0.03
MIN_STOP_TICK                  = 0.01
# Stale exit (v2.17.0): flat position tying exposure — exit at breakeven+.
STALE_POSITION_MINUTES         = 30
STALE_MAX_PRICE_RANGE_DOLLARS  = 0.02
STALE_MAX_PRICE_RANGE_PCT      = 0.01
STALE_EXIT_MIN_UNREALIZED      = 0.00
# Paper: skip 30m stale intraday flatten (CLOSED_STALE). EOD flatten unchanged.
PAPER_STALE_EXIT_ENABLED       = False
# Live: disable 30m stale flatten until time-decay weighting replaces it.
LIVE_STALE_EXIT_ENABLED        = False
# Used only when USE_PROFIT_BANK is True (legacy market take-profit).
POSITION_PROFIT_BANK_DOLLARS   = 1.00
EMA_FAST           = 20
EMA_SLOW           = 50
RSI_PERIOD         = 14
RSI_MOMENTUM       = 50
RSI_OVERBOUGHT     = 70
RSI_OVERSOLD       = 30
BARS_NEEDED        = max(EMA_SLOW + 5, RSI_PERIOD + 5)
LOOP_SLEEP_SEC     = 60
# Market-closed heartbeat: on non-TTY (redirected/teed log file) emit a discrete
# liveness line at most this often instead of every LOOP_SLEEP_SEC (anti-spam).
MARKET_CLOSED_LOG_INTERVAL_SEC = 900  # 15 min
# Profit ratchet re-check interval during loop sleep (live: position snapshot).
RATCHET_POLL_SEC           = 10
# Paper lane: poll Alpaca last trade on open positions only.
LIVE_PRICE_POLL_SEC        = 5
ENTRY_LIVE_VS_BAR_MAX_GAP_PCT = 0.015   # block entry if |live - 5m close| / close > 1.5%
LIVE_PRICE_MAX_JUMP_PCT    = 0.03       # ignore single tick vs prior sample (>3%)
RATCHET_MIN_REPLACE_SEC    = 10        # min seconds between stop replace orders

# ===============================================================
# RISK CONTROLS
# ===============================================================
MAX_TOTAL_EXPOSURE_PCT = 0.40

# Hard broker-side safety limits for the $1,000 paper/live framework.
# These are absolute circuit breakers, not sizing targets. They protect
# against the Alpaca paper account's ~$100k margin balance leaking back
# into order sizing paths.
MAX_ORDER_NOTIONAL_DOLLARS    = 250.00
MAX_DEPLOYED_NOTIONAL_DOLLARS = 400.00
MAX_DAILY_BALANCE_LOSS_DOLLARS = 100.00

# Paper + live — Alpaca PDT entry protection when equity < $25k (User Protection doc).
LIVE_PDT_EQUITY_THRESHOLD = 25000.00
LIVE_PDT_MAX_DAYTRADES = 3          # block new entries at 3 (4th can trigger PDT flag)
LIVE_PDT_SWING_MODE = False         # when True: skip EOD flatten under threshold; paper + live
# Paper-only PDT bypass (v2.23.9): when False, the paper lane skips OUR preemptive PDT
# entry guard so it can open positions before its rolling 5-session day-trade window
# clears (e.g. testing new symbols). LIVE ALWAYS enforces (real money). NOTE: this
# removes only our ENTRY-side block — Alpaca's paper broker still rejects a 4th same-day
# round-trip on EXIT when equity < $25k, so paper can open/hold but not unlimited
# same-day day-trades.
PAPER_PDT_ENTRY_GUARD_ENABLED = False

# Confidence-based entry sizing (v2.23.0) — replaces soft BLOCKED_* entry gates.
CONFIDENCE_SIZE_TIERS = (
    (8, 0.25),
    (6, 0.20),
    (4, 0.10),
    (0, 0.05),
)
CONFIDENCE_EMA_SLOPE_BARS     = 3
CONFIDENCE_VOL_ATR_PCT        = 0.015
CONFIDENCE_VOL_BAR_RANGE_PCT  = 0.008
CONFIDENCE_VOL_BODY_PCT       = 0.005
CONFIDENCE_POS_DEPLOYED_PCT   = 0.20
CONFIDENCE_POS_DAILY_LOSS_SOFT = 50.00

# ===============================================================
# EOD / SOD LIFECYCLE (v2.11.7)
# ===============================================================
# No new long/short entries at or inside this window (flatten is later).
ENTRY_LOCKOUT_MINUTES = 15

# Minutes before close to cancel orders and flatten all positions.
EOD_FLATTEN_MINUTES = 10
# Back-compat alias (flatten trigger only; entry uses ENTRY_LOCKOUT_MINUTES).
EOD_LOCKOUT_MINUTES = EOD_FLATTEN_MINUTES

# Seconds to wait after the market clock flips closed before running
# the post-close audit. Gives Alpaca time to settle any in-flight
# fills, cancellations, and bracket-child terminations.
POST_CLOSE_GRACE_SEC = 60

# Module-level state — see eod_flatten / post_close_audit / sod_reconcile
_entry_lockout = False  # no new entries (T-ENTRY_LOCKOUT_MINUTES)
_eod_lockout = False    # set at EOD flatten (T-EOD_FLATTEN_MINUTES); also blocks entries
_eod_done    = False   # flatten ran successfully (don't re-run)
_audit_done  = False   # post-close audit ran (don't re-run)
# Working balance at trader startup — dashboard Opening / Trades breakdown.
_session_opening_working_balance: float | None = None

# Per-symbol profit ratchet state: last_stop price, tp_cancelled flag.
_ratchet_state: dict[str, dict] = {}
_ratchet_last_poll = 0.0
# Paper live-price cache: symbol -> {price, ts, source}
_live_price_cache: dict[str, dict] = {}

# Per-symbol stale-position tracker: opened_utc, entry, high, low.
_stale_track: dict[str, dict] = {}

# Symbols with a losing stop fill today — see refresh_symbols_stopped_out_today().
_symbols_stopped_out_today: set[str] = set()
_stopped_out_track_date_et: str | None = None
# Symbol → earliest ET session date when new entries are allowed (T+2 after same-day close).
_symbol_t2_earliest_reentry: dict[str, date] = {}
_us_trading_sessions_cache: tuple[str, list[date]] | None = None

# ===============================================================
# DASHBOARD CONFIG
# ===============================================================
DASHBOARD_S3_BUCKET = "sweetstrategytrader.com"
# Set by resolve_trading_env() / run_trader.cmd (data.json vs live-data.json)
DASHBOARD_S3_KEY = (os.environ.get("DASHBOARD_S3_KEY") or "data.json").strip()

# Number of activity-log rows to include in data.json. Dashboard
# renders the most recent rows; oldest are dropped from the publish.
ACTIVITY_LOG_LIMIT  = 50

# ===============================================================
# PULSE-MODE LOGGING (v2.12.3)
# ===============================================================
PULSE_MODE_ENABLED = False  # legacy pulse dots (keep False)
# Quiet console: no scroll spam on HOLD/flat — log trades, blocks, signals, open positions only.
QUIET_CONSOLE_LOG = True
PULSE_EMA_DELTA_THRESHOLD = 0.002   # 0.2% relative EMA move
PULSE_RSI_DELTA_THRESHOLD = 2.0     # RSI points
_scan_log_state: dict = {}

# Session status line: only when values change, else this heartbeat (seconds).
STATUS_LOG_MIN_INTERVAL_SEC = 900
_status_last_log_mono = 0.0
_status_last_key: tuple | None = None
_last_dashboard_log_mono = 0.0
_order_error_last: dict[str, str] = {}


def log_console_info(msg: str, *, force: bool = False) -> None:
    """Console INFO that respects QUIET_CONSOLE_LOG unless force=True (startup, trades)."""
    if QUIET_CONSOLE_LOG and not force:
        return
    logger.info(msg)


def log_dashboard_upload(activity_len: int) -> None:
    """S3 upload ack — at most once per STATUS_LOG_MIN_INTERVAL_SEC when console is quiet."""
    global _last_dashboard_log_mono
    if QUIET_CONSOLE_LOG:
        now = time.monotonic()
        if now - _last_dashboard_log_mono < STATUS_LOG_MIN_INTERVAL_SEC:
            return
        _last_dashboard_log_mono = now
    logger.info(
        f"Dashboard: s3://{DASHBOARD_S3_BUCKET}/{DASHBOARD_S3_KEY} "
        f"uploaded ({TRADING_ENV}, {activity_len} activity rows)"
    )


def log_order_error_once(symbol: str, exc: Exception, settings: dict) -> None:
    """Log/alert order failures once per symbol until the error message changes."""
    msg = str(exc)
    if _order_error_last.get(symbol) == msg:
        return
    _order_error_last[symbol] = msg
    low = msg.lower()
    if "cannot be sold short" in low or "not allowed to short" in low:
        log_short_blocked_not_shortable(symbol)
        return
    logger.error(f"Order submission failed for {symbol}: {exc}")
    alert_error(f"Order submission failed for {symbol}: {exc}", exc, settings)


# ===============================================================
# INDICATOR HELPERS
# ===============================================================

def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential moving average."""
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    """Wilder RSI. Returns Series of values 0-100."""
    delta    = series.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs       = avg_gain / avg_loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))


def atr(bars: pd.DataFrame, period: int = RSI_PERIOD) -> pd.Series:
    """Wilder ATR on OHLC bars."""
    high = bars["high"]
    low = bars["low"]
    close = bars["close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def _series_slope(series: pd.Series, bars_back: int = CONFIDENCE_EMA_SLOPE_BARS) -> float:
    if len(series) <= bars_back:
        return 0.0
    return float(series.iloc[-1] - series.iloc[-1 - bars_back])


def confidence_size_pct(confidence: int) -> float:
    """Map 0-10 confidence to working-balance fraction."""
    for min_conf, pct in CONFIDENCE_SIZE_TIERS:
        if confidence >= min_conf:
            return pct
    return CONFIDENCE_SIZE_TIERS[-1][1]


def compute_confidence_scores(
    bars: pd.DataFrame,
    working_balance: float,
    starting_working_balance: float,
    symbol: str,
) -> dict[str, int]:
    """
    Trend (0-4) + volatility (0-3) + position (0-3) = confidence 0-10.
    Replaces soft entry blocks; does not bypass capital_guard hard caps.
    """
    trend_score = vol_score = pos_score = 0
    if len(bars) >= BARS_NEEDED:
        close = bars["close"]
        ema_f = ema(close, EMA_FAST)
        ema_s = ema(close, EMA_SLOW)
        rsi_v = rsi(close)
        close_now = float(close.iloc[-1])
        rsi_now = float(rsi_v.iloc[-1])
        _, vwap_val, _ = vwap_context(bars)
        if _series_slope(ema_f) > 0:
            trend_score += 1
        if _series_slope(ema_s) > 0:
            trend_score += 1
        if vwap_val is not None and close_now > vwap_val:
            trend_score += 1
        if rsi_now > RSI_MOMENTUM:
            trend_score += 1

        atr_now = float(atr(bars).iloc[-1])
        hi = float(bars["high"].iloc[-1])
        lo = float(bars["low"].iloc[-1])
        if close_now > 0:
            if atr_now / close_now >= CONFIDENCE_VOL_ATR_PCT:
                vol_score += 1
            if (hi - lo) / close_now >= CONFIDENCE_VOL_BAR_RANGE_PCT:
                vol_score += 1
            if "open" in bars.columns:
                body = abs(close_now - float(bars["open"].iloc[-1])) / close_now
                if body <= CONFIDENCE_VOL_BODY_PCT:
                    vol_score += 1

    deployed = get_total_exposure()
    if working_balance > 0 and deployed < working_balance * CONFIDENCE_POS_DEPLOYED_PCT:
        pos_score += 1
    daily_loss = starting_working_balance - working_balance
    if daily_loss < CONFIDENCE_POS_DAILY_LOSS_SOFT:
        pos_score += 1
    if symbol not in refresh_symbols_stopped_out_today() and not symbol_t2_cooldown_active(symbol):
        pos_score += 1

    total = trend_score + vol_score + pos_score
    return {
        "trend": trend_score,
        "volatility": vol_score,
        "position": pos_score,
        "confidence": total,
    }


def entry_notional_for_signal(
    bars: pd.DataFrame,
    working_balance: float,
    starting_working_balance: float,
    symbol: str,
    exposure_cap: float,
) -> tuple[float, dict[str, int]]:
    """Confidence-sized notional, clipped to soft exposure room and hard order cap."""
    scores = compute_confidence_scores(
        bars, working_balance, starting_working_balance, symbol,
    )
    pct = confidence_size_pct(scores["confidence"])
    base = round(working_balance * pct, 2)
    deployed = get_total_exposure()
    room_soft = max(0.0, exposure_cap - deployed)
    room_hard_deploy = max(0.0, MAX_DEPLOYED_NOTIONAL_DOLLARS - deployed)
    room = min(room_soft, room_hard_deploy, MAX_ORDER_NOTIONAL_DOLLARS)
    notional = round(min(base, room), 2)
    return notional, scores


def session_vwap(bars: pd.DataFrame) -> pd.Series:
    """Session-cumulative VWAP from completed bars (regular-hours Schwab data)."""
    typical = (bars["high"] + bars["low"] + bars["close"]) / 3.0
    volume = bars["volume"].replace(0, pd.NA)
    if bars.index.tz is None:
        session = bars.index.date
    else:
        session = bars.index.tz_convert("America/New_York").date
    pv = typical * volume
    cum_pv = pv.groupby(session).cumsum()
    cum_vol = volume.groupby(session).cumsum()
    return cum_pv / cum_vol


def vwap_context(bars: pd.DataFrame) -> tuple[float | None, float | None, bool]:
    """
    Return (close, vwap, below_vwap) for the latest completed bar.

    below_vwap is True when close < session VWAP — required for short entries
    when SHORT_REQUIRES_VWAP is enabled.
    """
    if len(bars) < BARS_NEEDED or "volume" not in bars.columns:
        return None, None, False
    vwap_series = session_vwap(bars)
    close_now = float(bars["close"].iloc[-1])
    vwap_now = vwap_series.iloc[-1]
    if pd.isna(vwap_now):
        return close_now, None, False
    vwap_val = float(vwap_now)
    return close_now, vwap_val, close_now < vwap_val


def ema_cross_lookback(ef: pd.Series, es: pd.Series, lookback: int = 120) -> tuple[int | None, int | None]:
    """
    Bars since the most recent bullish / bearish EMA cross on completed bars.
    0 = crossover on the latest bar; None = not found within lookback.
    """
    n = len(ef)
    if n < 2:
        return None, None
    start = max(1, n - lookback)
    bars_up: int | None = None
    bars_dn: int | None = None
    last_ix = n - 1
    for i in range(last_ix, start - 1, -1):
        if float(ef.iloc[i - 1]) <= float(es.iloc[i - 1]) and float(ef.iloc[i]) > float(es.iloc[i]):
            bars_up = last_ix - i
            break
    for i in range(last_ix, start - 1, -1):
        if float(ef.iloc[i - 1]) >= float(es.iloc[i - 1]) and float(ef.iloc[i]) < float(es.iloc[i]):
            bars_dn = last_ix - i
            break
    return bars_up, bars_dn


def compute_signal(bars: pd.DataFrame) -> str:
    """
    Return BUY / SELL / HOLD based on completed-bar EMA crossover.

    BUY  = bullish crossover + close above both EMAs (long entry or short cover).
    SELL = bearish crossover + close below both EMAs (long exit or short entry).
    RSI/VWAP/exposure inform confidence sizing, not signal blocking (v2.23.0).
    """
    if len(bars) < BARS_NEEDED:
        return "HOLD"
    close      = bars["close"]
    ema_f      = ema(close, EMA_FAST)
    ema_s      = ema(close, EMA_SLOW)
    f0, f1     = ema_f.iloc[-1], ema_f.iloc[-2]
    s0, s1     = ema_s.iloc[-1], ema_s.iloc[-2]
    close_now  = close.iloc[-1]
    crossed_up = (f1 <= s1) and (f0 > s0)
    crossed_dn = (f1 >= s1) and (f0 < s0)
    long_confirmed = crossed_up and close_now > f0 and close_now > s0
    sell_confirmed = crossed_dn and close_now < f0 and close_now < s0
    if long_confirmed:
        return "BUY"
    if sell_confirmed:
        return "SELL"
    return "HOLD"


def should_log_scan_line(
    symbol: str,
    bar_ts,
    signal: str,
    outcome: str,
    position: float,
    ema_fast_val: float | None,
    ema_slow_val: float | None,
    rsi_val: float | None,
) -> bool:
    """Return True when a console scan line should be printed."""
    if QUIET_CONSOLE_LOG:
        oc = (outcome or "").upper()
        quiet_key = (str(bar_ts), signal, oc)
        prev = _scan_log_state.get(symbol)
        first_scan = prev is None
        if prev and prev.get("quiet_key") == quiet_key:
            return False
        _scan_log_state[symbol] = {"quiet_key": quiet_key}
        if float(position or 0) != 0:
            return True
        if signal != "HOLD":
            return True
        if oc == "HOLD" or oc.startswith("SKIPPED"):
            return first_scan
        return True

    if not PULSE_MODE_ENABLED:
        prev = _scan_log_state.get(symbol)
        current = {
            "bar_ts": str(bar_ts),
            "signal": signal,
            "outcome": outcome,
            "position": float(position or 0),
        }
        _scan_log_state[symbol] = current
        if prev is None:
            return True
        return (
            prev["bar_ts"] != current["bar_ts"]
            or prev["signal"] != current["signal"]
            or prev["outcome"] != current["outcome"]
            or prev["position"] != current["position"]
        )

    prev = _scan_log_state.get(symbol)
    current = {
        "bar_ts": str(bar_ts),
        "signal": signal,
        "outcome": outcome,
        "position": float(position or 0),
        "ema_fast": ema_fast_val,
        "ema_slow": ema_slow_val,
        "rsi": rsi_val,
    }
    _scan_log_state[symbol] = current

    if prev is None:
        return True
    if prev["bar_ts"] != current["bar_ts"]:
        return True
    if prev["signal"] != current["signal"] or prev["outcome"] != current["outcome"]:
        return True
    if prev["position"] != current["position"]:
        return True

    if ema_fast_val is not None and prev.get("ema_fast"):
        prev_fast = abs(float(prev["ema_fast"]))
        if prev_fast and abs(ema_fast_val - float(prev["ema_fast"])) / prev_fast >= PULSE_EMA_DELTA_THRESHOLD:
            return True

    if ema_slow_val is not None and prev.get("ema_slow"):
        prev_slow = abs(float(prev["ema_slow"]))
        if prev_slow and abs(ema_slow_val - float(prev["ema_slow"])) / prev_slow >= PULSE_EMA_DELTA_THRESHOLD:
            return True

    if rsi_val is not None and prev.get("rsi") is not None:
        if abs(rsi_val - float(prev["rsi"])) >= PULSE_RSI_DELTA_THRESHOLD:
            return True

    return False


def pulse_heartbeat() -> None:
    """Emit a compact liveness pulse without adding log-file noise (pulse mode only)."""
    if PULSE_MODE_ENABLED:
        sys.stdout.write(".")
        sys.stdout.flush()


def should_log_session_status(
    working_balance: float,
    total_exposure: float,
    exposure_pct: float,
    equity: float,
    *,
    entry_lockout: bool,
    eod_done: bool,
    eod_lockout: bool,
    loss_lockout: bool,
) -> bool:
    """Log the minute status line when values change (quiet mode: change only)."""
    global _status_last_log_mono, _status_last_key
    key = (
        round(working_balance, 2),
        round(total_exposure, 2),
        round(exposure_pct, 3),
        round(equity, 2),
        entry_lockout,
        eod_done,
        eod_lockout,
        loss_lockout,
    )
    now = time.monotonic()
    if key != _status_last_key:
        _status_last_key = key
        _status_last_log_mono = now
        return True
    if QUIET_CONSOLE_LOG:
        return False
    if now - _status_last_log_mono >= STATUS_LOG_MIN_INTERVAL_SEC:
        _status_last_log_mono = now
        return True
    return False


# Single in-place liveness pulse shown while the market is closed.
_CLOSED_PULSE_FRAMES = "|/-\\"
_closed_pulse_idx = 0
_closed_last_log_monotonic = 0.0


def _ct_now_str(fmt: str = "%H:%M:%S") -> str:
    """Current time in US Central; fall back to machine-local if tz db missing."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Chicago")).strftime(fmt)
    except Exception:
        return datetime.now().strftime(fmt)


def market_closed_heartbeat() -> None:
    """
    Throttled idle message while the market is closed.

    No TTY carriage-return spinner (that looked like broken scrolling).
    """
    if QUIET_CONSOLE_LOG:
        return
    global _closed_last_log_monotonic
    now_mono = time.monotonic()
    if now_mono - _closed_last_log_monotonic >= MARKET_CLOSED_LOG_INTERVAL_SEC:
        _closed_last_log_monotonic = now_mono
        logger.info(
            f"v{VERSION} | Market closed — idle ({_ct_now_str()} CT, heartbeat)"
        )

# ===============================================================
# POSITION / ACCOUNT / CLOCK HELPERS
# ===============================================================

def get_position(symbol: str) -> float:
    """Return current position qty for symbol (0.0 if flat)."""
    try:
        return float(api.get_position(symbol).qty)
    except APIError:
        return 0.0


def get_equity() -> float:
    """Return current account equity as a float."""
    return float(api.get_account().equity)


def get_total_exposure() -> float:
    """Return the total market value of all open positions in dollars."""
    try:
        positions = api.list_positions()
        total = sum(abs(float(p.market_value)) for p in positions)
        return total
    except APIError as exc:
        logger.error(f"Could not fetch positions for exposure check: {exc}")
        return 0.0


def calc_notional(working_balance: float) -> float:
    """
    Return dollar notional for one position, sized against working balance.

    v2.12.0 — parameter renamed from `equity` to `working_balance` to
    make the contract explicit. Callers must pass get_working_balance(),
    NOT get_equity(). Sizing off raw Alpaca equity ($99k paper account)
    produced ~$19,975 notional per trade when the $1,000 framework
    intent was ~$200 — the bug that prompted v2.12.0.
    """
    return round(working_balance * POSITION_SIZE_PCT, 2)


def capital_guard_allows_order(
    symbol: str,
    side: str,
    requested_notional: float,
    order_value: float,
    opens_new_position: bool = True,
) -> bool:
    """
    Final pre-broker capital circuit breaker.

    Applies to new long (buy) and new short (sell-to-open) entries.
    Covering shorts and closing longs skip the exposure caps.
    """
    if not opens_new_position:
        return True

    if requested_notional > MAX_ORDER_NOTIONAL_DOLLARS:
        msg = (
            f"CAPITAL GUARD BLOCKED {symbol} ({side.upper()}): requested notional "
            f"${requested_notional:,.2f} exceeds ${MAX_ORDER_NOTIONAL_DOLLARS:,.2f}"
        )
        logger.error(msg)
        alert_error(msg, None, settings)
        return False

    if order_value > MAX_ORDER_NOTIONAL_DOLLARS:
        msg = (
            f"CAPITAL GUARD BLOCKED {symbol}: rounded order value "
            f"${order_value:,.2f} exceeds ${MAX_ORDER_NOTIONAL_DOLLARS:,.2f}"
        )
        logger.error(msg)
        alert_error(msg, None, settings)
        return False

    live_exposure = get_total_exposure()
    if live_exposure + order_value > MAX_DEPLOYED_NOTIONAL_DOLLARS:
        msg = (
            f"CAPITAL GUARD BLOCKED {symbol}: deployed would be "
            f"${live_exposure + order_value:,.2f}, cap is "
            f"${MAX_DEPLOYED_NOTIONAL_DOLLARS:,.2f}"
        )
        logger.error(msg)
        alert_error(msg, None, settings)
        return False

    return True


def get_open_position_symbols() -> set:
    """
    Return the set of ticker symbols with a non-flat position on Alpaca.

    Used by realized P&L calculation to exclude in-flight trades whose
    fills would otherwise be counted as a realized loss.

    Returns
    -------
    set : symbols with abs(qty) > 0. Empty set on error (caller is
          responsible for handling the all-fills fallback path).
    """
    try:
        positions = api.list_positions()
        return {p.symbol for p in positions if abs(float(p.qty)) > 0}
    except APIError as exc:
        logger.warning(f"Could not fetch open positions for P&L scope: {exc}")
        return set()


def get_unrealized_pl_total() -> float:
    """
    Return sum of unrealized P&L across all open Alpaca positions.

    Part of the working-balance formula. Returns 0.0 if there are no
    open positions, or if the list_positions call fails (logs warning).
    """
    try:
        positions = api.list_positions()
        return round(sum(float(p.unrealized_pl) for p in positions), 2)
    except APIError as exc:
        logger.warning(f"Could not fetch unrealized P&L: {exc}")
        return 0.0


def get_working_balance() -> float:
    """
    Strategy working balance for sizing, exposure, and daily loss lockout.

    Paper: $1,000 framework + realized since reset + open unrealized (WQA
    Alpaca equity is broker/PDT only). Live: Alpaca equity.
    """
    if TRADING_ENV == "live":
        return round(get_equity(), 2)
    from trader_contract import SIMULATED_EQUITY, framework_working_balance

    return framework_working_balance(
        get_realized_pl_since_reset(),
        get_unrealized_pl_total(),
        simulated_equity=SIMULATED_EQUITY,
    )


def daily_loss_lockout_active(starting_working_balance: float, current_working_balance: float) -> bool:
    """Return True when daily balance loss exceeds the configured lockout."""
    return (starting_working_balance - current_working_balance) >= MAX_DAILY_BALANCE_LOSS_DOLLARS


def entry_lockout_active(secs_to_close: float | None = None) -> bool:
    """True when inside T-ENTRY_LOCKOUT_MINUTES — no new bracket entries."""
    if secs_to_close is None:
        secs_to_close = seconds_to_close()
    if secs_to_close is None:
        return False
    return secs_to_close <= ENTRY_LOCKOUT_MINUTES * 60


def get_live_pdt_account_fields() -> dict:
    """Alpaca account fields used for PDT entry guard (paper + live)."""
    try:
        acct = api.get_account()
        return {
            "equity": float(acct.equity),
            "daytrade_count": int(getattr(acct, "daytrade_count", 0) or 0),
            "pattern_day_trader": bool(getattr(acct, "pattern_day_trader", False)),
            "trading_blocked": bool(getattr(acct, "trading_blocked", False)),
        }
    except APIError as exc:
        logger.warning(f"pdt: account fetch failed — {exc}")
        return {}


def live_pdt_swing_mode_active(equity: float | None = None) -> bool:
    """Hold overnight instead of EOD flatten when equity is under PDT threshold."""
    if not LIVE_PDT_SWING_MODE:
        return False
    if equity is None:
        equity = get_equity()
    return equity < LIVE_PDT_EQUITY_THRESHOLD


def live_pdt_entry_blocked_reason() -> str | None:
    """
    Return a block tag if paper/live should not open new positions (PDT).
    None = entries allowed from a PDT perspective.
    """
    # Lane-aware (v2.23.9): live always enforces; paper bypasses OUR guard when
    # PAPER_PDT_ENTRY_GUARD_ENABLED is False (intentional, for pre-window testing).
    if TRADING_ENV != "live" and not PAPER_PDT_ENTRY_GUARD_ENABLED:
        return None
    fields = get_live_pdt_account_fields()
    if not fields:
        return None
    if fields["equity"] >= LIVE_PDT_EQUITY_THRESHOLD:
        return None
    if fields.get("trading_blocked"):
        return "trading_blocked"
    if fields.get("pattern_day_trader"):
        return "pdt_flagged"
    if fields.get("daytrade_count", 0) >= LIVE_PDT_MAX_DAYTRADES:
        return "daytrade_limit"
    return None


def market_is_open() -> bool | None:
    """
    Return True/False for the US equity market, or None if the clock fetch fails.

    A transient Alpaca/network reset should not kill the trader. The main loop
    treats None as "skip this cycle and retry" rather than market closed.
    """
    try:
        return api.get_clock().is_open
    except (APIError, RequestException, OSError) as exc:
        logger.warning(f"market_is_open: clock fetch failed — {exc}")
        return None


def seconds_to_close() -> float | None:
    """
    Return seconds remaining in the regular session, or None if closed.

    Reads api.get_clock() and computes (next_close - now). Used by the
    main loop to detect when to fire EOD flatten. Robust to half-day
    sessions because Alpaca's clock endpoint reflects the actual close
    time for the current day.

    Returns
    -------
    float : seconds until next_close, when market is open.
    None  : market is closed.
    """
    try:
        clk = api.get_clock()
        if not clk.is_open:
            return None
        # Both timestamps are tz-aware ISO strings; subtracting yields
        # a timedelta whose total_seconds is what we want.
        delta = clk.next_close - clk.timestamp
        return delta.total_seconds()
    except (APIError, RequestException, OSError) as exc:
        logger.warning(f"seconds_to_close: clock fetch failed — {exc}")
        return None

# ===============================================================
# ORDER HELPERS
# ===============================================================

_shortable_cache: dict[str, bool] = {}
_shortable_warned: set[str] = set()


def alpaca_symbol_shortable(symbol: str) -> bool:
    """True when Alpaca get_asset reports shortable for this account."""
    sym = symbol.upper()
    if sym in _shortable_cache:
        return _shortable_cache[sym]
    try:
        asset = api.get_asset(sym)
        ok = bool(getattr(asset, "shortable", False))
        _shortable_cache[sym] = ok
        return ok
    except APIError as exc:
        logger.warning(f"shortable check: {sym} — {exc}")
        _shortable_cache[sym] = False
        return False


def log_short_blocked_not_shortable(symbol: str) -> None:
    """One console line per symbol — Alpaca paper/live locate, not strategy block."""
    sym = symbol.upper()
    if sym in _shortable_warned:
        return
    _shortable_warned.add(sym)
    logger.info(
        f"  {sym} | SHORT blocked — not shortable on this Alpaca account "
        f"(check startup shortable list)"
    )


def log_alpaca_shortability_at_startup() -> None:
    """Print which watchlist symbols can/cannot be sold short (Alpaca asset flags)."""
    if not ALLOW_SHORTS:
        return
    yes_list: list[str] = []
    no_list: list[str] = []
    for sym in SYMBOLS:
        (yes_list if alpaca_symbol_shortable(sym) else no_list).append(sym)
    logger.info(
        f"  Alpaca shortable     : YES [{', '.join(yes_list) or '—'}] | "
        f"NO [{', '.join(no_list) or '—'}]"
    )
    if no_list:
        logger.info(
            "  Short entries        : SELL on NO symbols skips short (long exit if already long)"
        )


def submit_bracket_order(
    symbol: str,
    notional: float,
    side: str,
    entry_price: float,
    equity: float,
) -> str | None:
    """
    Submit a whole-share market bracket order and send an email alert.

    v2.11.7 changes
    ----------------
    - Honours _eod_lockout: if True, logs a SKIP message and returns
      None without touching the API. The main-loop signal branch is
      also gated on lockout, this is defense-in-depth.
    - Records the returned order_id in trade_logger via log_order so
      reconcile_pending_orders() can resolve the SUBMITTED → FILLED
      transition on a later loop iteration.
    - Returns the order_id (string) on success, or None on any failure
      or skip path.

    Returns
    -------
    str  : order ID on success (caller can use to track status).
    None : on lockout skip, validation skip, or APIError.
    """
    # v2.11.7 — EOD lockout guard. Belt-and-suspenders with the main
    # loop's pre-check; if anything calls submit_bracket_order during
    # the lockout window, this blocks it.
    if _entry_lockout or _eod_lockout:
        if _entry_lockout and not _eod_lockout:
            logger.info(
                f"  {symbol} | {side.upper()} blocked — entry lockout "
                f"(T-{ENTRY_LOCKOUT_MINUTES} min)"
            )
        else:
            logger.info(f"  {symbol} | {side.upper()} blocked — EOD lockout active")
        return None

    pdt_block = live_pdt_entry_blocked_reason()
    if pdt_block:
        logger.warning(
            f"  {symbol} | {side.upper()} blocked — PDT guard ({pdt_block})"
        )
        return None

    if symbol_t2_cooldown_active(symbol):
        until = symbol_t2_cooldown_until(symbol)
        logger.warning(
            f"  {symbol} | {side.upper()} blocked — T+{SYMBOL_T2_COOLDOWN_TRADING_DAYS} "
            f"cooldown (eligible {until})"
        )
        return None

    if notional <= 0:
        logger.warning(f"Skipping {side.upper()} {symbol}: notional={notional}")
        return None

    risk      = entry_price * STOP_LOSS_PCT
    stop_loss = round(entry_price - risk, 2) if side == "buy" \
                else round(entry_price + risk, 2)
    take_prof = round(entry_price + risk * TAKE_PROFIT_R_MULT, 2) if side == "buy" \
                else round(entry_price - risk * TAKE_PROFIT_R_MULT, 2)

    try:
        qty = max(int(notional / entry_price), 1) if entry_price > 0 else 0
        if qty == 0:
            logger.warning(f"Skipping {side.upper()} {symbol}: qty rounds to 0 at ${entry_price:.2f}")
            return None

        order_value = round(qty * entry_price, 2)
        if not capital_guard_allows_order(
            symbol, side, notional, order_value, opens_new_position=True,
        ):
            return None

        order = api.submit_order(
            symbol        = symbol,
            qty           = qty,
            side          = side,
            type          = "market",
            time_in_force = "day",
            order_class   = "bracket",
            stop_loss     = {"stop_price":  str(stop_loss)},
            take_profit   = {"limit_price": str(take_prof)},
        )
        logger.info(
            f"Bracket order submitted | {side.upper()} {qty}x {symbol} @ ~${entry_price:.2f} | "
            f"SL={stop_loss} TP={take_prof} | order_id={order.id}"
        )
        if side == "buy":
            alert_buy(symbol, qty, entry_price, stop_loss, take_prof, equity, settings)
        else:
            alert_sell(symbol, qty, entry_price, stop_loss, take_prof, equity, settings)

        # v2.11.7 — record order_id and initial status=SUBMITTED so the
        # next-loop reconciliation can resolve to FILLED / CANCELLED /
        # REJECTED / PARTIAL / EXPIRED.
        log_order(
            symbol      = symbol,
            side        = side,
            qty         = qty,
            entry_price = entry_price,
            stop_loss   = stop_loss,
            take_profit = take_prof,
            equity      = equity,
            order_id    = order.id,
            status      = "SUBMITTED",
        )
        return order.id

    except APIError as exc:
        log_order_error_once(symbol, exc, settings)
        return None


def _ratchet_trail_distance(entry: float, unrealized: float = 0.0) -> float:
    """
    Trail gap below/above last price for ratchet stops.

    Below POSITION_PROFIT_ARM_DOLLARS: full 2% risk width (neutral/loss — room).
    At/above arm: tight trail only (lock profit; do not wait for a higher tier).
    """
    risk = round(entry * STOP_LOSS_PCT, 4)
    if unrealized < POSITION_PROFIT_ARM_DOLLARS:
        return risk
    return min(
        POSITION_TRAIL_CUSHION_TIGHT_DOLLARS,
        round(entry * 0.005, 4),
    )


def compute_long_ratchet_stop(
    entry: float,
    qty: int,
    last_price: float,
    last_stop: float | None,
    unrealized: float = 0.0,
) -> float | None:
    """
    Sell-stop price for a long once profit-ratchet is armed.

    Locks at least POSITION_PROFIT_LOCK_DOLLARS on the trade and trails
    below last_price (tight trail when unrealized >= TIGHT_ARM). Never below last_stop.
    """
    if qty <= 0 or entry <= 0 or last_price <= 0:
        return None
    floor = entry + POSITION_PROFIT_LOCK_DOLLARS / qty
    trail = last_price - _ratchet_trail_distance(entry, unrealized)
    desired = max(floor, trail)
    if last_stop is not None:
        desired = max(desired, last_stop)
    cap = round(last_price - MIN_STOP_TICK, 2)
    if desired >= cap:
        desired = cap
    desired = round(desired, 2)
    if last_stop is not None and desired <= last_stop:
        return None
    return desired


def compute_short_ratchet_stop(
    entry: float,
    qty: int,
    last_price: float,
    last_stop: float | None,
    unrealized: float = 0.0,
) -> float | None:
    """
    Buy-stop cover price for a short once profit-ratchet is armed.

    Locks at least POSITION_PROFIT_LOCK_DOLLARS on the trade and trails
    above last_price (tight trail when unrealized >= TIGHT_ARM). Never above last_stop.
    """
    if qty <= 0 or entry <= 0 or last_price <= 0:
        return None
    floor = entry - POSITION_PROFIT_LOCK_DOLLARS / qty
    trail = last_price + _ratchet_trail_distance(entry, unrealized)
    desired = min(floor, trail)
    floor_mkt = round(last_price + MIN_STOP_TICK, 2)
    if desired <= floor_mkt:
        desired = floor_mkt
    desired = round(desired, 2)
    if last_stop is not None and desired >= last_stop:
        return None
    return desired


def _paper_live_price_enabled() -> bool:
    """5s live trade poll + entry verify — paper lane only until promoted."""
    return TRADING_ENV == "paper"


def _stale_exit_enabled() -> bool:
    """Intraday stale flatten (CLOSED_STALE). Lane flags (v2.23.0 live off)."""
    if TRADING_ENV == "paper":
        return PAPER_STALE_EXIT_ENABLED
    return LIVE_STALE_EXIT_ENABLED


def _ratchet_poll_interval_sec() -> float:
    return LIVE_PRICE_POLL_SEC if _paper_live_price_enabled() else float(RATCHET_POLL_SEC)


def _live_price_outlier_ok(symbol: str, price: float) -> bool:
    prev = _live_price_cache.get(symbol, {}).get("price")
    if prev is None or prev <= 0:
        return True
    jump = abs(price - float(prev)) / float(prev)
    if jump > LIVE_PRICE_MAX_JUMP_PCT:
        logger.warning(
            f"live_price: {symbol} tick ${price:.4f} rejected "
            f"({jump * 100:.1f}% vs prior ${prev:.4f})"
        )
        return False
    return True


def refresh_live_prices_for_positions(positions) -> None:
    """Paper: Alpaca last trade/quote for open position symbols only."""
    if not _paper_live_price_enabled():
        return
    for pos in positions or []:
        qty_f = float(getattr(pos, "qty", 0) or 0)
        if abs(qty_f) < 1e-9:
            continue
        symbol = pos.symbol
        px = get_live_trade_price(api, symbol)
        if px is None or px <= 0:
            logger.warning(f"live_price: {symbol} — no Alpaca trade/quote")
            continue
        if not _live_price_outlier_ok(symbol, px):
            continue
        _live_price_cache[symbol] = {
            "price": px,
            "ts": time.time(),
            "source": "alpaca_last",
        }


def get_live_reference_price(symbol: str, fallback: float | None = None) -> float:
    """Paper: cached 5s poll; else position/broker fallback."""
    if _paper_live_price_enabled():
        cached = _live_price_cache.get(symbol, {}).get("price")
        if cached is not None and float(cached) > 0:
            return float(cached)
    if fallback is not None and fallback > 0:
        return float(fallback)
    return 0.0


def entry_live_price_verify(symbol: str, bar_close: float) -> tuple[bool, str]:
    """
    Paper pre-entry gate: fresh Alpaca last trade must agree with 5m signal close.
    Returns (ok, reason_tag).
    """
    if not _paper_live_price_enabled():
        return True, "live_lane_off"
    if bar_close <= 0:
        return False, "bad_bar_close"
    live = get_live_trade_price(api, symbol)
    if live is None or live <= 0:
        return False, "no_live_quote"
    if not _live_price_outlier_ok(symbol, live):
        return False, "live_outlier"
    _live_price_cache[symbol] = {
        "price": live,
        "ts": time.time(),
        "source": "entry_verify",
    }
    gap = abs(live - bar_close) / bar_close
    if gap > ENTRY_LIVE_VS_BAR_MAX_GAP_PCT:
        logger.warning(
            f"live_verify: {symbol} BLOCKED — bar ${bar_close:.4f} vs "
            f"live ${live:.4f} ({gap * 100:.2f}% > "
            f"{ENTRY_LIVE_VS_BAR_MAX_GAP_PCT * 100:.1f}%)"
        )
        return False, "bar_live_gap"
    log_console_info(
        f"live_verify: {symbol} OK — bar ${bar_close:.4f} live ${live:.4f} "
        f"({gap * 100:.2f}%)"
    )
    return True, "ok"


def _ratchet_trail_price(symbol: str, is_long: bool, alpaca_last: float) -> float:
    """Trail reference: paper uses 5s Alpaca last trade; live uses position price."""
    return get_live_reference_price(symbol, alpaca_last)


def _poll_profit_ratchets_if_due() -> None:
    global _ratchet_last_poll

    now = time.time()
    if now - _ratchet_last_poll < _ratchet_poll_interval_sec():
        return
    _ratchet_last_poll = now

    try:
        positions = api.list_positions()
    except APIError as exc:
        logger.warning(f"ratchet poll: list_positions failed: {exc}")
        return

    if not positions:
        _live_price_cache.clear()
        return

    refresh_live_prices_for_positions(positions)
    manage_position_profit_ratchets(positions)
    ensure_position_exit_protection(positions)


def _sleep_loop(seconds: int, *, ratchet_poll: bool = False) -> None:
    """Sleep in 1s steps; optionally re-run profit ratchet on RATCHET_POLL_SEC cadence."""
    for _ in range(seconds):
        if _graceful_exit or _unwind_requested:
            break
        if ratchet_poll:
            _poll_profit_ratchets_if_due()
        time.sleep(1)


def _order_type_str(order) -> str:
    return str(getattr(order, "type", None) or getattr(order, "order_type", "") or "").lower()


def _order_status_str(order) -> str:
    return str(getattr(order, "status", "") or "").lower()


def _today_et() -> str:
    return datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=-4))
    ).strftime("%Y-%m-%d")


def _parse_activity_time(activity) -> datetime:
    raw = getattr(activity, "transaction_time", None) or getattr(activity, "date", None)
    if isinstance(raw, datetime):
        ts = raw
    else:
        ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def refresh_symbols_stopped_out_today() -> set[str]:
    """
    Rebuild the set of symbols that took a losing stop-out today (ET).

    Uses Alpaca FILL activities + order type. Profitable stop exits (ratchet)
    do not block re-entry.
    """
    global _symbols_stopped_out_today, _stopped_out_track_date_et

    today = _today_et()
    if _stopped_out_track_date_et != today:
        _symbols_stopped_out_today = set()
        _stopped_out_track_date_et = today

    if not BLOCK_REENTRY_AFTER_STOP_OUT:
        return _symbols_stopped_out_today

    try:
        activities = api.get_activities(
            activity_types="FILL",
            after=f"{today}T04:00:00Z",
        )
    except APIError as exc:
        logger.warning(f"stop-out tracker: could not load fills — {exc}")
        return _symbols_stopped_out_today

    fills_by_symbol: dict[str, list] = defaultdict(list)
    order_cache: dict[str, object] = {}

    for activity in activities or []:
        symbol = str(getattr(activity, "symbol", "") or "")
        if not symbol:
            continue
        order_id = str(getattr(activity, "order_id", "") or "")
        if not order_id:
            continue
        if order_id not in order_cache:
            try:
                order_cache[order_id] = api.get_order(order_id)
            except APIError:
                continue
        order = order_cache[order_id]
        fills_by_symbol[symbol].append(
            (_parse_activity_time(activity), activity, order)
        )

    stopped: set[str] = set()
    for symbol, fills in fills_by_symbol.items():
        fills.sort(key=lambda row: row[0])
        open_side: str | None = None
        open_entry: float | None = None

        for _ts, activity, order in fills:
            order_type = _order_type_str(order)
            fill_side = str(getattr(activity, "side", "") or "").lower()
            fill_price = float(getattr(activity, "price", 0) or 0)
            if fill_price <= 0:
                continue

            if order_type == "market":
                if fill_side == "buy":
                    if open_side == "short" and open_entry is not None:
                        open_side = None
                        open_entry = None
                    else:
                        open_side = "long"
                        open_entry = fill_price
                elif fill_side == "sell":
                    if open_side == "long" and open_entry is not None:
                        open_side = None
                        open_entry = None
                    else:
                        open_side = "short"
                        open_entry = fill_price
                continue

            if order_type == "limit":
                open_side = None
                open_entry = None
                continue

            if order_type not in ("stop", "stop_limit"):
                continue

            if (
                open_side == "long"
                and fill_side == "sell"
                and open_entry is not None
                and fill_price < open_entry
            ):
                stopped.add(symbol)
            elif (
                open_side == "short"
                and fill_side == "buy"
                and open_entry is not None
                and fill_price > open_entry
            ):
                stopped.add(symbol)

            open_side = None
            open_entry = None

    unwound = get_symbols_unwind_closed_today_et()
    stopped -= unwound
    _symbols_stopped_out_today = stopped
    return _symbols_stopped_out_today


def symbol_blocked_after_stop_out(symbol: str) -> bool:
    if not BLOCK_REENTRY_AFTER_STOP_OUT:
        return False
    return symbol in refresh_symbols_stopped_out_today()


def _today_et_date() -> date:
    return datetime.strptime(_today_et(), "%Y-%m-%d").date()


def _et_date_from_utc_iso(ts_utc: str) -> date:
    """ET calendar date for an Alpaca/dashboard UTC timestamp string."""
    raw = (ts_utc or "").strip().replace("Z", "+00:00")
    if not raw:
        return _today_et_date()
    if " " in raw and "T" not in raw:
        raw = raw.replace(" ", "T", 1)
    if "+" not in raw[10:] and raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(hours=-4))).date()


def _coerce_calendar_date(val) -> date:
    """Normalize Alpaca/pandas calendar values to datetime.date."""
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if hasattr(val, "to_pydatetime"):
        return val.to_pydatetime().date()
    if hasattr(val, "date") and callable(val.date):
        coerced = val.date()
        if isinstance(coerced, date):
            return coerced
    return datetime.strptime(str(val)[:10], "%Y-%m-%d").date()


def _fetch_us_trading_sessions(start: date, end: date) -> list[date]:
    """NYSE session dates from Alpaca calendar (inclusive range)."""
    global _us_trading_sessions_cache
    key = f"{start.isoformat()}_{end.isoformat()}"
    if _us_trading_sessions_cache and _us_trading_sessions_cache[0] == key:
        return _us_trading_sessions_cache[1]
    try:
        sessions = api.get_calendar(start=start.isoformat(), end=end.isoformat())
    except APIError as exc:
        logger.warning(f"t2_cooldown: Alpaca calendar fetch failed — {exc}")
        return []
    out = sorted(_coerce_calendar_date(getattr(s, "date", s)) for s in (sessions or []))
    _us_trading_sessions_cache = (key, out)
    return out


def _nth_trading_day_after(
    close_date_et: date,
    n: int,
    sessions: list[date],
) -> date | None:
    """Nth US equity session strictly after close_date_et (T+1 = next session)."""
    if n <= 0:
        return close_date_et
    after = [d for d in sessions if d > close_date_et]
    if len(after) < n:
        return None
    return after[n - 1]


def _build_symbol_t2_earliest_reentry(
    closed_trips: list[dict],
    sessions: list[date],
) -> dict[str, date]:
    """Map symbol → first session date when entries are allowed after same-day close."""
    earliest: dict[str, date] = {}
    if not sessions:
        return earliest
    for trip in closed_trips:
        symbol = str(trip.get("symbol") or "").upper()
        if symbol not in SYMBOLS:
            continue
        entry_d = _et_date_from_utc_iso(str(trip.get("entry_time_utc") or ""))
        exit_d = _et_date_from_utc_iso(str(trip.get("exit_time_utc") or ""))
        if entry_d != exit_d:
            continue
        reentry = _nth_trading_day_after(
            exit_d, SYMBOL_T2_COOLDOWN_TRADING_DAYS, sessions,
        )
        if reentry is None:
            continue
        prev = earliest.get(symbol)
        if prev is None or reentry > prev:
            earliest[symbol] = reentry
    return earliest


def _alpaca_fill_dicts_since(after_iso_utc: str) -> list[dict]:
    """FILL activities as dicts for FIFO round-trip builders."""
    try:
        activities = api.get_activities(
            activity_types="FILL",
            after=after_iso_utc,
        )
    except APIError as exc:
        logger.warning(f"t2_cooldown: could not load fills — {exc}")
        return []
    fills: list[dict] = []
    for activity in activities or []:
        side = _norm_alpaca_fill_side(str(getattr(activity, "side", "") or ""))
        if side is None:
            continue
        qty = float(getattr(activity, "qty", 0) or 0)
        price = float(getattr(activity, "price", 0) or 0)
        symbol = str(getattr(activity, "symbol", "") or "").upper()
        if qty <= 0 or price <= 0 or not symbol:
            continue
        fills.append({
            "timestamp_utc": _activity_timestamp_utc(activity),
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "price": price,
        })
    return fills


def refresh_symbol_t2_cooldowns() -> dict[str, date]:
    """
    Rebuild per-symbol earliest re-entry date after same-day closed round-trips.

    Paper and live lanes. Uses Alpaca FILL FIFO (watchlist symbols only).
    """
    global _symbol_t2_earliest_reentry

    if not SYMBOL_T2_COOLDOWN_ENABLED:
        _symbol_t2_earliest_reentry = {}
        return _symbol_t2_earliest_reentry

    today = _today_et_date()
    lookback_start = today - timedelta(days=T2_COOLDOWN_LOOKBACK_CALENDAR_DAYS)
    calendar_end = today + timedelta(days=SYMBOL_T2_COOLDOWN_TRADING_DAYS * 3 + 7)
    sessions = _fetch_us_trading_sessions(lookback_start, calendar_end)
    after_iso = _et_timestamp_to_utc_iso(f"{lookback_start.isoformat()}T00:00:00")
    closed = _closed_round_trips_from_fills(_alpaca_fill_dicts_since(after_iso))
    _symbol_t2_earliest_reentry = _build_symbol_t2_earliest_reentry(closed, sessions)
    return _symbol_t2_earliest_reentry


def symbol_t2_cooldown_active(symbol: str) -> bool:
    if not SYMBOL_T2_COOLDOWN_ENABLED:
        return False
    sym = symbol.upper()
    earliest = _symbol_t2_earliest_reentry.get(sym)
    if earliest is None:
        return False
    return _today_et_date() < earliest


def symbol_t2_cooldown_until(symbol: str) -> date | None:
    if not SYMBOL_T2_COOLDOWN_ENABLED:
        return None
    return _symbol_t2_earliest_reentry.get(symbol.upper())


def _sync_order_events_for_symbol(symbol: str, event_source: str) -> None:
    """LOG-001: snapshot Alpaca orders for symbol (open + recent terminal)."""
    sym = symbol.upper()
    seen: set[str] = set()
    collected: list = []
    for status in ("open", "held", "closed", "all"):
        try:
            batch = api.list_orders(status=status, limit=100)
        except APIError as exc:
            logger.warning(f"order_events: list_orders({status}) failed: {exc}")
            continue
        for o in batch or []:
            if str(getattr(o, "symbol", "") or "").upper() != sym:
                continue
            oid = str(getattr(o, "id", "") or "")
            if oid and oid in seen:
                continue
            if oid:
                seen.add(oid)
            collected.append(o)
    if collected:
        record_alpaca_orders(collected, event_source)


def _list_working_orders(symbol: str) -> list:
    """
    Bracket stop/TP legs are often status held, not open.

    Do not pass symbols= to list_orders — Alpaca frequently omits bracket
    children when that filter is set. Filter client-side instead.
    """
    seen: set[str] = set()
    orders: list = []
    sym = symbol.upper()
    for status in ("open", "held", "new", "accepted", "partially_filled"):
        try:
            batch = api.list_orders(status=status, limit=100)
        except APIError as exc:
            logger.warning(f"ratchet: list_orders({status}) failed: {exc}")
            continue
        for o in batch or []:
            if str(getattr(o, "symbol", "") or "").upper() != sym:
                continue
            oid = str(getattr(o, "id", "") or "")
            if oid and oid not in seen:
                seen.add(oid)
                orders.append(o)
    return orders


def _order_stop_price(order) -> float | None:
    for attr in ("stop_price", "stop_limit_price"):
        raw = getattr(order, attr, None)
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                pass
    return None


def _find_bracket_exit_legs(symbol: str, is_long: bool, entry: float):
    """Return (stop_order, take_profit_limit_order) from working Alpaca orders."""
    orders = _list_working_orders(symbol)
    if not orders:
        return None, None

    stop_o = None
    tp_o = None
    for o in orders:
        status = _order_status_str(o)
        if status in ("pending_cancel", "pending_replace", "canceled"):
            continue
        ot = _order_type_str(o)
        side = str(getattr(o, "side", "") or "").lower()
        if ot in ("stop", "stop_limit"):
            if is_long and side == "sell":
                sp = _order_stop_price(o)
                if stop_o is None or (sp is not None and sp > (_order_stop_price(stop_o) or 0)):
                    stop_o = o
            elif not is_long and side == "buy":
                sp = _order_stop_price(o)
                cur = _order_stop_price(stop_o)
                if stop_o is None or (sp is not None and (cur is None or sp < cur)):
                    stop_o = o
        elif ot == "limit" and getattr(o, "limit_price", None):
            lp = float(o.limit_price)
            if is_long and side == "sell" and lp > entry:
                tp_o = o
            elif not is_long and side == "buy" and lp < entry:
                tp_o = o
    return stop_o, tp_o


def _cancel_exit_side_orders(symbol: str, is_long: bool, entry: float) -> int:
    """Cancel open exit-side bracket legs (not entry). Returns cancel count."""
    n = 0
    for o in _list_working_orders(symbol):
        status = _order_status_str(o)
        if status in ("pending_cancel", "pending_replace", "canceled", "filled"):
            continue
        ot = _order_type_str(o)
        side = str(getattr(o, "side", "") or "").lower()
        exit_side = "sell" if is_long else "buy"
        if side != exit_side:
            continue
        if ot == "limit":
            lp = float(getattr(o, "limit_price", 0) or 0)
            if is_long and lp <= entry:
                continue
            if not is_long and lp >= entry:
                continue
        elif ot not in ("stop", "stop_limit", "limit"):
            continue
        try:
            api.cancel_order(o.id)
            n += 1
            log_order_event(
                symbol=symbol,
                status="canceled",
                event_source="ratchet_cancel",
                side=side,
                order_type=ot,
                order_id=str(o.id),
                notes="exit-side cancel",
            )
            logger.info(
                f"ratchet: {symbol} cancelled {ot.upper()} {side.upper()} "
                f"order {o.id}"
            )
        except APIError as exc:
            logger.warning(f"ratchet: cancel {o.id} failed for {symbol}: {exc}")
    return n


def _rebuild_protective_stop(
    symbol: str,
    qty: int,
    stop_price: float,
    is_long: bool,
    entry: float,
) -> bool:
    """Place a standalone stop only when no working stop leg exists (keep TP)."""
    stop_o, _tp = _find_bracket_exit_legs(symbol, is_long, entry)
    if stop_o is not None:
        sp = _order_stop_price(stop_o)
        if sp is not None and (
            (is_long and sp >= stop_price - 0.001)
            or (not is_long and sp <= stop_price + 0.001)
        ):
            return True
        if _replace_stop_leg(symbol, stop_o, stop_price, is_long):
            return True
    return _submit_standalone_stop(symbol, qty, stop_price, is_long)


def _submit_standalone_stop(
    symbol: str,
    qty: int,
    stop_price: float,
    is_long: bool,
) -> bool:
    """Place a protective stop when bracket legs are missing."""
    side = "sell" if is_long else "buy"
    try:
        order = api.submit_order(
            symbol        = symbol,
            qty           = qty,
            side          = side,
            type          = "stop",
            time_in_force = "day",
            stop_price    = str(round(stop_price, 2)),
        )
        logger.info(
            f"ratchet: {symbol} submitted standalone {side.upper()} stop "
            f"{qty}x @ ${stop_price:.2f} (order {order.id})"
        )
        log_order_event_from_alpaca(order, "standalone_stop_submit")
        return True
    except APIError as exc:
        logger.warning(f"ratchet: standalone stop submit failed for {symbol}: {exc}")
        return False


def _replace_stop_leg(symbol: str, stop_order, new_stop: float, is_long: bool) -> bool:
    """Replace open stop leg price; return True on success."""
    try:
        api.replace_order(stop_order.id, stop_price=str(new_stop))
        direction = "up" if is_long else "down"
        log_order_event(
            symbol=symbol,
            status="replaced",
            event_source="ratchet_replace",
            side=str(getattr(stop_order, "side", "") or ""),
            order_type=_order_type_str(stop_order),
            order_id=str(stop_order.id),
            stop_price=new_stop,
            notes=f"stop ratcheted {direction} to ${new_stop:.2f}",
        )
        logger.info(
            f"ratchet: {symbol} stop ratcheted {direction} to ${new_stop:.2f} "
            f"(order {stop_order.id})"
        )
        return True
    except APIError as exc:
        logger.warning(f"ratchet: replace_order failed for {symbol}: {exc}")
        return False


def _prune_ratchet_state(open_symbols: set[str]) -> None:
    for sym in list(_ratchet_state):
        if sym not in open_symbols:
            del _ratchet_state[sym]
    for sym in list(_live_price_cache):
        if sym not in open_symbols:
            del _live_price_cache[sym]


def ensure_position_exit_protection(positions) -> None:
    """
    Every poll: long/short must have a working protective stop on Alpaca.
    Bracket TP cancel can remove the stop; do not cancel TP — only restore stop.
    """
    for pos in positions or []:
        qty_f = float(pos.qty)
        if abs(qty_f) < 1e-9:
            continue
        symbol = pos.symbol
        is_long = qty_f > 0
        qty = int(abs(qty_f))
        entry = float(pos.avg_entry_price)
        stop_o, tp_o = _find_bracket_exit_legs(symbol, is_long, entry)
        if stop_o is not None:
            continue
        last_price = float(getattr(pos, "current_price", entry) or entry)
        state = _ratchet_state.get(symbol, {})
        last_stop = state.get("last_stop")
        unrealized = float(getattr(pos, "unrealized_pl", 0) or 0)
        if is_long:
            desired = compute_long_ratchet_stop(
                entry, qty, last_price, last_stop, unrealized,
            )
            if desired is None:
                desired = round(entry * (1 - STOP_LOSS_PCT), 2)
        else:
            desired = compute_short_ratchet_stop(
                entry, qty, last_price, last_stop, unrealized,
            )
            if desired is None:
                desired = round(entry * (1 + STOP_LOSS_PCT), 2)
        logger.error(
            f"exit guard: {symbol} has NO working stop (TP "
            f"{'yes' if tp_o else 'no'}) — placing stop @ ${desired:.2f}"
        )
        if _rebuild_protective_stop(symbol, qty, desired, is_long, entry):
            state["last_stop"] = desired
            _ratchet_state[symbol] = state


def manage_position_profit_bank(positions, equity: float) -> None:
    """Market-close when unrealized P&L reaches profit bank (optional; off in v2.18.0)."""
    global _ratchet_state, _stale_track

    if not USE_PROFIT_BANK:
        return

    if not positions:
        return

    for pos in positions:
        qty_f = float(pos.qty)
        if abs(qty_f) < 1e-9:
            continue

        unrealized = float(getattr(pos, "unrealized_pl", 0) or 0)
        if unrealized < POSITION_PROFIT_BANK_DOLLARS:
            continue

        symbol = pos.symbol
        is_long = qty_f > 0
        last_price = float(getattr(pos, "current_price", pos.avg_entry_price) or pos.avg_entry_price)

        logger.info(
            f"profit bank: {symbol} unrealized ${unrealized:.2f} "
            f">= ${POSITION_PROFIT_BANK_DOLLARS:.2f} — closing at market"
        )

        if is_long:
            close_long_position(symbol, last_price, equity, reason="CLOSED_PROFIT_BANK")
        else:
            close_short_position(symbol, last_price, equity, reason="CLOSED_PROFIT_BANK")

        _stale_track.pop(symbol, None)
        _ratchet_state.pop(symbol, None)


def manage_position_profit_ratchets(positions) -> None:
    """
    Per-trade profit protection: after unrealized P&L >= ARM, ratchet the stop.
    Bracket take-profit is left working (cancelling TP on Alpaca often kills the stop).
    """
    global _ratchet_state

    if not positions:
        _prune_ratchet_state(set())
        return

    open_symbols: set[str] = set()

    for pos in positions:
        qty_f = float(pos.qty)
        if abs(qty_f) < 1e-9:
            continue

        symbol = pos.symbol
        open_symbols.add(symbol)
        is_long = qty_f > 0
        qty = int(abs(qty_f))
        entry = float(pos.avg_entry_price)
        alpaca_last = float(getattr(pos, "current_price", entry) or entry)
        last_price = _ratchet_trail_price(symbol, is_long, alpaca_last)
        if last_price <= 0:
            continue
        unrealized = float(getattr(pos, "unrealized_pl", 0) or 0)

        if unrealized < POSITION_PROFIT_ARM_DOLLARS:
            continue

        state = _ratchet_state.setdefault(symbol, {"last_stop": None, "tp_cancelled": False})

        stop_o, tp_o = _find_bracket_exit_legs(symbol, is_long, entry)
        current_stop = _order_stop_price(stop_o) if stop_o else None
        last_stop = state.get("last_stop")
        if last_stop is None and current_stop is not None:
            last_stop = current_stop

        if is_long:
            desired = compute_long_ratchet_stop(
                entry, qty, last_price, last_stop, unrealized,
            )
            tighten = (
                desired is not None
                and (current_stop is None or desired > current_stop)
            )
        else:
            desired = compute_short_ratchet_stop(
                entry, qty, last_price, last_stop, unrealized,
            )
            tighten = (
                desired is not None
                and (current_stop is None or desired < current_stop)
            )

        if not state.get("armed_logged"):
            stop_ref = f"${current_stop:.2f}" if current_stop is not None else "—"
            target_msg = (
                f"target stop ${desired:.2f}"
                if desired is not None
                else "no stop move this cycle"
            )
            logger.info(
                f"ratchet: {symbol} armed — unrealized ${unrealized:.2f} "
                f">= ${POSITION_PROFIT_ARM_DOLLARS:.2f} | entry ${entry:.2f} | "
                f"stop leg={'yes' if stop_o else 'NO'} @ {stop_ref} | {target_msg}"
            )
            state["armed_logged"] = True

        stop_updated = False
        if tighten and desired is not None:
            last_rep = float(state.get("last_replace_ts") or 0)
            if time.time() - last_rep >= RATCHET_MIN_REPLACE_SEC:
                if stop_o and _order_status_str(stop_o) not in (
                    "pending_replace", "pending_cancel",
                ):
                    if _replace_stop_leg(symbol, stop_o, desired, is_long):
                        state["last_stop"] = desired
                        state["last_replace_ts"] = time.time()
                        stop_updated = True
                    else:
                        logger.warning(
                            f"ratchet: {symbol} replace failed — rebuilding stop @ ${desired:.2f}"
                        )
                        if _rebuild_protective_stop(symbol, qty, desired, is_long, entry):
                            state["last_stop"] = desired
                            state["last_replace_ts"] = time.time()
                            stop_updated = True
                elif stop_o is None:
                    if _rebuild_protective_stop(symbol, qty, desired, is_long, entry):
                        state["last_stop"] = desired
                        state["last_replace_ts"] = time.time()
                        stop_updated = True

        if (
            unrealized >= POSITION_PROFIT_ARM_DOLLARS
            and not stop_updated
            and desired is not None
            and current_stop is not None
        ):
            gap = (desired - current_stop) if is_long else (current_stop - desired)
            if gap >= 0.01:
                leg_stat = _order_status_str(stop_o) if stop_o else "none"
                logger.warning(
                    f"ratchet: {symbol} armed but stop not tightened | "
                    f"unrealized ${unrealized:.2f} | stop ${current_stop:.2f} | "
                    f"target ${desired:.2f} | leg={leg_stat}"
                )

        stop_o, tp_o = _find_bracket_exit_legs(symbol, is_long, entry)
        if tp_o is not None and not state.get("tp_keep_logged"):
            logger.info(
                f"ratchet: {symbol} keeping bracket take-profit @ "
                f"${float(tp_o.limit_price):.2f} (stop trail only)"
            )
            state["tp_keep_logged"] = True

        _sync_order_events_for_symbol(symbol, "ratchet_poll")

    _prune_ratchet_state(open_symbols)


def is_stale_position_candidate(
    age_minutes: float,
    high: float,
    low: float,
    entry: float,
    unrealized: float,
) -> bool:
    """True when position age and price range qualify for breakeven stale exit."""
    if age_minutes < STALE_POSITION_MINUTES:
        return False
    if unrealized < STALE_EXIT_MIN_UNREALIZED:
        return False
    if entry <= 0:
        return False
    price_range = high - low
    threshold = max(STALE_MAX_PRICE_RANGE_DOLLARS, entry * STALE_MAX_PRICE_RANGE_PCT)
    return price_range <= threshold


def _prune_stale_track(open_symbols: set[str]) -> None:
    for sym in list(_stale_track):
        if sym not in open_symbols:
            del _stale_track[sym]


def _infer_position_opened_utc(symbol: str, is_long: bool) -> datetime | None:
    """Earliest opening-side Alpaca FILL for symbol (sell=short open, buy=long open)."""
    open_side = "buy" if is_long else "sell"
    try:
        acts = api.get_activities(activity_types=["FILL"], page_size=200)
    except APIError as exc:
        logger.debug(f"stale: activity lookup failed for {symbol}: {exc}")
        return None

    earliest: datetime | None = None
    for act in acts:
        if str(getattr(act, "symbol", "")) != symbol:
            continue
        if str(getattr(act, "side", "") or "").lower() != open_side:
            continue
        ts_raw = getattr(act, "transaction_time", None)
        if not ts_raw:
            continue
        try:
            ts = (
                datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                if isinstance(ts_raw, str)
                else ts_raw
            )
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if earliest is None or ts < earliest:
            earliest = ts
    return earliest


def _update_stale_track(symbol: str, entry: float, price: float, is_long: bool) -> dict:
    now = datetime.now(timezone.utc)
    track = _stale_track.get(symbol)
    if track is None:
        opened = _infer_position_opened_utc(symbol, is_long) or now
        track = {
            "opened_utc": opened,
            "entry": entry,
            "high": price,
            "low": price,
        }
        _stale_track[symbol] = track
        if opened != now:
            logger.info(
                f"stale: {symbol} tracking from inferred open "
                f"{opened.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC"
            )
    else:
        track["high"] = max(track["high"], price)
        track["low"] = min(track["low"], price)
    return track


def manage_stale_position_exits(positions, equity: float) -> None:
    """
    Close positions that have been open >= STALE_POSITION_MINUTES with a
    tight high-low range and non-negative unrealized P&L (free exposure).
    """
    global _ratchet_state, _stale_track

    if not _stale_exit_enabled():
        return

    if not positions:
        _prune_stale_track(set())
        return

    now = datetime.now(timezone.utc)
    open_symbols: set[str] = set()

    for pos in positions:
        qty_f = float(pos.qty)
        if abs(qty_f) < 1e-9:
            continue

        symbol = pos.symbol
        open_symbols.add(symbol)
        is_long = qty_f > 0
        entry = float(pos.avg_entry_price)
        last_price = float(getattr(pos, "current_price", entry) or entry)
        unrealized = float(getattr(pos, "unrealized_pl", 0) or 0)

        track = _update_stale_track(symbol, entry, last_price, is_long)
        opened = track["opened_utc"]
        age_min = (now - opened).total_seconds() / 60.0
        price_range = track["high"] - track["low"]
        threshold = max(STALE_MAX_PRICE_RANGE_DOLLARS, entry * STALE_MAX_PRICE_RANGE_PCT)

        if not is_stale_position_candidate(
            age_min, track["high"], track["low"], entry, unrealized,
        ):
            if unrealized >= 0 and age_min >= STALE_POSITION_MINUTES:
                logger.info(
                    f"stale: {symbol} skip — age {age_min:.0f}m, "
                    f"range ${price_range:.4f} > ${threshold:.4f}, "
                    f"unrealized ${unrealized:.2f}"
                )
            continue

        logger.info(
            f"stale exit: {symbol} open {age_min:.0f}m, "
            f"range ${track['high'] - track['low']:.4f}, "
            f"unrealized ${unrealized:.2f} — closing at market"
        )

        if is_long:
            close_long_position(symbol, last_price, equity, reason="CLOSED_STALE")
        else:
            close_short_position(symbol, last_price, equity, reason="CLOSED_STALE")

        _stale_track.pop(symbol, None)
        _ratchet_state.pop(symbol, None)

    _prune_stale_track(open_symbols)


def close_position(symbol: str) -> None:
    """Close an open position for symbol via Alpaca market order."""
    try:
        api.close_position(symbol)
        logger.info(f"Closed position: {symbol}")
    except APIError as exc:
        logger.warning(f"Could not close position for {symbol}: {exc}")


def close_long_position(symbol: str, last_price: float, equity: float,
                         reason: str = "CLOSED_SIGNAL") -> bool:
    """
    Close a long position cleanly. v2.11.6+ structural long-only fix.

    v2.11.7 changes
    ----------------
    The 'reason' parameter is now a standardized terminal-state string:
      CLOSED_SIGNAL   - SELL signal flipped during normal scanning
      CLOSED_FLATTEN  - EOD flatten at T-10min
      CLOSED_AUDIT    - post-close audit found a stray position
      CLOSED_MANUAL   - operator-initiated unwind command
      CLOSED_UNWIND   - emergency unwind via Ctrl+C
      CLOSED_PROFIT_BANK - unrealized P&L reached profit bank ($1)
      CLOSED_STALE    - flat position time exit

    These values appear directly in the activity log's status column,
    so the dashboard reads them without translation.

    Parameters
    ----------
    symbol     : ticker
    last_price : most recent bar close, used as approximate exit price
    equity     : current account equity (for the log row)
    reason     : one of CLOSED_SIGNAL/FLATTEN/AUDIT/MANUAL/UNWIND
    """
    position = get_position(symbol)
    if position <= 0:
        return False

    qty_to_close = int(position)
    try:
        api.close_position(symbol)
        logger.info(
            f"Closed LONG position: {qty_to_close}x {symbol} @ ~${last_price:.2f} "
            f"(reason={reason})"
        )
        log_close(
            symbol     = symbol,
            qty        = qty_to_close,
            exit_price = last_price,
            equity     = equity,
            reason     = reason,
        )
        return True
    except APIError as exc:
        if "insufficient qty available" in str(exc).lower():
            logger.warning(
                f"Close skipped for {symbol}: Alpaca reports no available qty "
                f"(requested local position {qty_to_close}). Position was likely "
                "already closed or reserved by bracket orders."
            )
            return False
        logger.warning(f"Could not close long position for {symbol}: {exc}")
        alert_error(f"close_long_position failed for {symbol}: {exc}", exc, settings)
        return False


def close_short_position(symbol: str, last_price: float, equity: float,
                         reason: str = "CLOSED_SIGNAL") -> bool:
    """Cover a short position cleanly (mirror of close_long_position)."""
    position = get_position(symbol)
    if position >= 0:
        return False

    qty_to_close = abs(int(position))
    try:
        api.close_position(symbol)
        logger.info(
            f"Closed SHORT position: {qty_to_close}x {symbol} @ ~${last_price:.2f} "
            f"(reason={reason})"
        )
        log_close(
            symbol     = symbol,
            qty        = qty_to_close,
            exit_price = last_price,
            equity     = equity,
            reason     = reason,
        )
        return True
    except APIError as exc:
        if "insufficient qty available" in str(exc).lower():
            logger.warning(
                f"Cover skipped for {symbol}: Alpaca reports no available qty "
                f"(requested local short {qty_to_close}). Position was likely "
                "already closed or reserved by bracket orders."
            )
            return False
        logger.warning(f"Could not cover short position for {symbol}: {exc}")
        alert_error(f"close_short_position failed for {symbol}: {exc}", exc, settings)
        return False


def check_for_unexpected_shorts(positions: list) -> None:
    """Tripwire when shorts exist but ALLOW_SHORTS is False."""
    if ALLOW_SHORTS:
        return
    shorts = [p for p in positions if getattr(p, "side", "").lower() == "short"]
    if not shorts:
        return

    detail = ", ".join(
        f"{p.symbol}({p.qty}@${float(p.avg_entry_price):.2f})"
        for p in shorts
    )
    msg = (
        f"UNEXPECTED SHORT POSITION DETECTED — long-only invariant violated. "
        f"{len(shorts)} short(s): {detail}. Operator action required."
    )
    logger.error(msg)
    alert_error(msg, None, settings)


def unwind_all_positions() -> None:
    """
    Close every open position immediately via market order.

    Called only by the KeyboardInterrupt (Ctrl+C) emergency-stop path.
    EOD flatten uses eod_flatten() instead, which does the same work
    plus cancel_all_orders, plus uses the CLOSED_FLATTEN reason tag.
    """
    logger.info("=" * 55)
    logger.info("UNWIND: closing all open positions (emergency stop)...")

    try:
        positions = api.list_positions()
    except APIError as exc:
        logger.error(f"UNWIND: could not fetch positions: {exc}")
        alert_error("Unwind failed — could not fetch positions", exc, settings)
        return

    if not positions:
        logger.info("UNWIND: no open positions found.")
    else:
        equity_now = get_equity()
        for pos in positions:
            symbol = pos.symbol
            qty    = pos.qty
            side   = pos.side
            try:
                approx_exit = float(getattr(pos, "current_price", pos.avg_entry_price))
                log_close(
                    symbol     = symbol,
                    qty        = int(float(qty)),
                    exit_price = approx_exit,
                    equity     = equity_now,
                    reason     = "CLOSED_UNWIND",
                )
                api.close_position(symbol)
                logger.info(f"UNWIND: closed {side} {qty}x {symbol}")
            except APIError as exc:
                logger.warning(f"UNWIND: could not close {symbol}: {exc}")

    logger.info("UNWIND: complete.")
    logger.info("=" * 55)

    equity = get_equity()
    alert_shutdown(SYMBOLS, equity, settings, trading_env=TRADING_ENV)

# ===============================================================
# v2.11.7 — EOD / SOD LIFECYCLE
# ===============================================================

def eod_pdt_swing_skip() -> bool:
    """
    Live under $25k: skip T-10 flatten so buys are not same-day round-trips (PDT).
    Positions exit via bracket or next-session signal.
    """
    global _eod_done
    if not live_pdt_swing_mode_active():
        return False
    fields = get_live_pdt_account_fields()
    equity = fields.get("equity") if fields else get_equity()
    logger.info("=" * 55)
    logger.info(
        f"EOD: PDT swing mode — skipping flatten "
        f"(equity ${equity:,.2f} < ${LIVE_PDT_EQUITY_THRESHOLD:,.0f}); "
        f"hold overnight, brackets active"
    )
    logger.info("=" * 55)
    _eod_done = True
    return True


def eod_flatten() -> None:
    """
    EOD flatten — Phase 2 of the v2.11.7 lifecycle.

    Triggered when seconds_to_close() <= EOD_LOCKOUT_MINUTES * 60 and
    _eod_done is False. Runs exactly once per session.

    Steps
    -----
    1. Set _eod_lockout = True (also defends against re-entry).
    2. Cancel all working orders via api.cancel_all_orders().
    3. For each open position: log_close with CLOSED_FLATTEN, then
       api.close_position (server-side sized — no overshoot).
    4. Set _eod_done = True.
    5. Log summary. No email — activity log is the source of truth.

    Errors are caught and logged. _eod_done is only set after the
    function completes; if it raises mid-way, the next loop iteration
    will retry (with _eod_lockout still True, so no new entries).
    """
    global _eod_lockout, _eod_done
    _eod_lockout = True

    logger.info("=" * 55)
    logger.info("EOD FLATTEN: starting T-10min liquidation...")

    # Phase 2a: cancel all working orders. Returns a list of orders
    # cancelled (or attempted); we log the count.
    n_cancels = 0
    try:
        cancel_results = api.cancel_all_orders()
        n_cancels = len(cancel_results) if cancel_results else 0
        record_alpaca_orders(cancel_results or [], "eod_flatten")
        logger.info(f"EOD FLATTEN: cancel_all_orders → {n_cancels} order(s)")
    except APIError as exc:
        logger.error(f"EOD FLATTEN: cancel_all_orders failed: {exc}")

    # Phase 2b: close all positions via close_long_position so the
    # trade_logger close row carries the CLOSED_FLATTEN reason tag.
    n_closes = 0
    try:
        positions = api.list_positions()
    except APIError as exc:
        logger.error(f"EOD FLATTEN: could not fetch positions: {exc}")
        positions = []

    if positions:
        equity_now = get_equity()
        for pos in positions:
            symbol = pos.symbol
            try:
                approx_exit = float(getattr(pos, "current_price", pos.avg_entry_price))
                log_close(
                    symbol     = symbol,
                    qty        = int(float(pos.qty)),
                    exit_price = approx_exit,
                    equity     = equity_now,
                    reason     = "CLOSED_FLATTEN",
                )
                api.close_position(symbol)
                n_closes += 1
                logger.info(f"EOD FLATTEN: closed {pos.side} {pos.qty}x {symbol}")
            except APIError as exc:
                logger.warning(f"EOD FLATTEN: could not close {symbol}: {exc}")

    logger.info(
        f"EOD FLATTEN: complete — {n_cancels} order(s) cancelled, "
        f"{n_closes} position(s) closed."
    )
    logger.info("=" * 55)
    _eod_done = True


def post_close_audit() -> None:
    """
    Post-close audit — Phase 3 of the v2.11.7 lifecycle.

    Triggered after the market clock flips closed and a grace period of
    POST_CLOSE_GRACE_SEC has elapsed. Runs exactly once per session.

    If everything is flat and the order queue is empty, logs CLEAN and
    returns. If anything is found, force-closes positions, cancels
    orders, and sends a single ANOMALY email.

    Side effects
    ------------
    Sets _audit_done = True. Caller keeps the process running until
    operator quit (q) or Ctrl+C — no automatic exit after audit.
    """
    global _audit_done
    _audit_done = True

    logger.info("=" * 55)
    logger.info("POST-CLOSE AUDIT: verifying flat state...")

    # Fetch state
    try:
        positions = api.list_positions()
    except APIError as exc:
        logger.error(f"POST-CLOSE AUDIT: could not fetch positions: {exc}")
        positions = []

    try:
        open_orders = api.list_orders(status="open")
    except APIError as exc:
        logger.error(f"POST-CLOSE AUDIT: could not fetch orders: {exc}")
        open_orders = []

    if not positions and not open_orders:
        logger.info("POST-CLOSE AUDIT: clean — no positions, no open orders.")
        logger.info("=" * 55)
        return

    # Anomaly path — build inventory string for the alert
    pos_desc = ", ".join(
        f"{p.symbol}({p.qty})" for p in positions
    ) if positions else "none"
    ord_desc = ", ".join(
        f"{o.symbol}/{o.side}/{o.qty}" for o in open_orders
    ) if open_orders else "none"

    logger.warning(
        f"POST-CLOSE AUDIT: anomalies found — "
        f"positions: {pos_desc} | orders: {ord_desc}"
    )

    # Force-close anything that's left
    equity_now = get_equity()
    for pos in positions:
        try:
            approx_exit = float(getattr(pos, "current_price", pos.avg_entry_price))
            log_close(
                symbol     = pos.symbol,
                qty        = int(float(pos.qty)),
                exit_price = approx_exit,
                equity     = equity_now,
                reason     = "CLOSED_AUDIT",
            )
            api.close_position(pos.symbol)
            logger.info(f"POST-CLOSE AUDIT: force-closed {pos.symbol}")
        except APIError as exc:
            logger.error(f"POST-CLOSE AUDIT: could not close {pos.symbol}: {exc}")

    for o in open_orders:
        try:
            api.cancel_order(o.id)
            logger.info(f"POST-CLOSE AUDIT: cancelled order {o.id} ({o.symbol})")
        except APIError as exc:
            logger.error(f"POST-CLOSE AUDIT: could not cancel {o.id}: {exc}")

    # Send single ANOMALY email
    alert_error(
        "[ALERT] Post-close audit — anomalies found. "
        f"Positions found: {pos_desc}. Orders found: {ord_desc}. "
        "All have been force-closed and cancelled. Review activity log.",
        None,
        settings,
    )
    logger.info("=" * 55)


def sod_reconcile() -> None:
    """
    Start-of-day reconcile — verifies clean state at trader startup.

    Runs once at the top of run() BEFORE alert_startup so the startup
    email reflects a clean account. Expected to be a no-op if yesterday's
    EOD completed normally.

    If anything is found (positions or open orders), force-closes,
    cancels, and sends a single ANOMALY email. This catches the
    "yesterday's EOD didn't run / PC crashed / network died" scenarios.

    v2.13.2 safety note
    -------------------
    If the trader is restarted while the market is already open, existing
    positions and orders are current-session state, not overnight leftovers.
    In that case this function preserves them and returns after logging.
    """
    logger.info("=" * 55)
    logger.info("SOD RECONCILE: checking for leftover state...")

    try:
        positions = api.list_positions()
    except APIError as exc:
        logger.error(f"SOD RECONCILE: could not fetch positions: {exc}")
        positions = []

    try:
        open_orders = api.list_orders(status="open")
    except APIError as exc:
        logger.error(f"SOD RECONCILE: could not fetch orders: {exc}")
        open_orders = []

    if market_is_open():
        if not positions and not open_orders:
            logger.info("SOD RECONCILE: market-open restart — no positions or open orders.")
        else:
            pos_desc = ", ".join(
                f"{p.symbol}({p.qty})" for p in positions
            ) if positions else "none"
            ord_desc = ", ".join(
                f"{o.symbol}/{o.side}/{o.qty}/{o.status}" for o in open_orders
            ) if open_orders else "none"
            logger.info(
                f"SOD RECONCILE: market-open restart — preserving current-session state. "
                f"positions: {pos_desc} | orders: {ord_desc}"
            )
            check_for_unexpected_shorts(positions)
        logger.info("=" * 55)
        return

    if not positions and not open_orders:
        logger.info("SOD RECONCILE: clean start — no leftover state.")
        logger.info("=" * 55)
        return

    pos_desc = ", ".join(
        f"{p.symbol}({p.qty})" for p in positions
    ) if positions else "none"
    ord_desc = ", ".join(
        f"{o.symbol}/{o.side}/{o.qty}" for o in open_orders
    ) if open_orders else "none"

    logger.warning(
        f"SOD RECONCILE: leftover state detected — "
        f"positions: {pos_desc} | orders: {ord_desc}"
    )

    # Try to close/cancel before opening today's session
    equity_now = get_equity()
    for pos in positions:
        try:
            approx_exit = float(getattr(pos, "current_price", pos.avg_entry_price))
            api.close_position(pos.symbol)
            log_close(
                symbol     = pos.symbol,
                qty        = int(float(pos.qty)),
                exit_price = approx_exit,
                equity     = equity_now,
                reason     = "CLOSED_AUDIT",   # SOD treated as audit-class close
            )
            logger.info(f"SOD RECONCILE: force-closed {pos.symbol}")
        except APIError as exc:
            logger.error(f"SOD RECONCILE: could not close {pos.symbol}: {exc}")

    for o in open_orders:
        try:
            api.cancel_order(o.id)
            logger.info(f"SOD RECONCILE: cancelled order {o.id} ({o.symbol})")
        except APIError as exc:
            logger.error(f"SOD RECONCILE: could not cancel {o.id}: {exc}")

    alert_error(
        "[ALERT] SOD reconcile — yesterday's state was not clean. "
        f"Positions found: {pos_desc}. Orders found: {ord_desc}. "
        "All have been force-closed and cancelled. Trader will now start "
        "a fresh session.",
        None,
        settings,
    )
    logger.info("=" * 55)


# ===============================================================
# v2.11.7 — ORDER STATUS RECONCILIATION
# ===============================================================

def reconcile_pending_orders() -> None:
    """
    Resolve any SUBMITTED or PARTIAL orders to their terminal status.

    Called once per loop iteration after the symbol scan. Reads the
    trade_logger orders table for rows with status in (SUBMITTED,
    PARTIAL), polls Alpaca for each by order_id, and updates the row
    to the new status.

    Mapping from Alpaca order.status → trade_logger status
    --------------------------------------------------------
      filled            → FILLED
      partially_filled  → PARTIAL  (stays pending; re-polled next loop)
      canceled          → CANCELLED
      expired           → EXPIRED
      rejected          → REJECTED
      done_for_day      → EXPIRED  (effectively the same outcome)
      new / accepted /  → SUBMITTED (no change; will retry next loop)
        pending_new /
        pending_cancel

    Why poll instead of stream? v2.11.x uses polling for simplicity.
    Streaming via Alpaca's websocket is a v2.12+ candidate.
    """
    try:
        pending = get_pending_orders()
    except Exception as exc:
        logger.warning(f"reconcile: could not fetch pending orders: {exc}")
        return

    if not pending:
        return

    for row in pending:
        oid = row.get("order_id")
        if not oid:
            continue

        try:
            o = api.get_order(oid)
        except APIError as exc:
            logger.warning(f"reconcile: get_order({oid}) failed: {exc}")
            continue

        log_order_event_from_alpaca(o, "reconcile_poll")
        new_status = _alpaca_status_to_terminal(o.status)
        if new_status != row.get("status"):
            try:
                update_order_status(oid, new_status, symbol=str(row.get("symbol") or ""))
                logger.info(
                    f"reconcile: order {oid} {row.get('symbol')} "
                    f"{row.get('status')} → {new_status}"
                )
            except Exception as exc:
                logger.warning(f"reconcile: update_order_status failed: {exc}")


def _alpaca_status_to_terminal(alpaca_status: str) -> str:
    """Map Alpaca order.status to trade_logger semantic status."""
    s = (alpaca_status or "").lower()
    if s == "filled":
        return "FILLED"
    if s == "partially_filled":
        return "PARTIAL"
    if s == "canceled":
        return "CANCELLED"
    if s == "expired" or s == "done_for_day":
        return "EXPIRED"
    if s == "rejected":
        return "REJECTED"
    # new / accepted / pending_new / pending_cancel / pending_replace
    return "SUBMITTED"


# ===============================================================
# DASHBOARD DATA WRITER
# ===============================================================

# Realized P&L is computed by pulling FILL activities from Alpaca and
# summing (sell qty × price) − (buy qty × price). Alpaca is the source
# of truth — it records every fill regardless of whether it came from
# a bracket leg, manual close, EOD flatten, or unwind. This bypasses
# the trader's local trades.db which only logs entries, not exits.
#
# Two windows are computed each loop iteration:
#   realized_pl_today      — fills from 00:00 ET today
#   realized_pl_since_reset — fills from RESET_DATE_ET 00:00 onward
# Both written to data.account so the dashboard can show today vs
# cumulative independently.

# Formal paper test — cumulative P&L and dashboard metrics start at SOD ET.
#
# RESET_DATE_ET — ET date YYYY-MM-DD (get_realized_pl_today).
# RESET_TIMESTAMP_ET — ET "YYYY-MM-DDTHH:MM:SS"; fills before this are excluded
#   from realized_pl_since_reset.
# PAPER_METRICS_START_ET — closed-trade win rate / R:R on dashboard.
RESET_DATE_ET          = "2026-05-20"
RESET_TIMESTAMP_ET     = "2026-05-20T00:00:00"
PAPER_METRICS_START_ET = "2026-05-20T00:00:00"
# Trade log / activity display: formal test only (hide all 5/19 and earlier fills).
TRADE_LOG_DISPLAY_AFTER_ET = "2026-05-20T00:00:00"


def get_realized_pl_from_alpaca(after_date_iso: str) -> float:
    """
    Sum realized P&L from Alpaca FILL activities since after_date_iso.

    Pulls the account's fill activities directly from Alpaca's
    /v2/account/activities endpoint (the same data shown in the
    Alpaca web UI's Activities tab). Sums sell proceeds minus buy
    costs across every FILL on or after the given date. This is
    the authoritative number — same one Alpaca uses to compute
    account equity changes.

    Parameters
    ----------
    after_date_iso : str
        ISO date string "YYYY-MM-DD" interpreted as Eastern Time
        midnight. All FILL activities at or after this datetime
        are summed.

    Returns
    -------
    float : realized P&L in dollars (rounded to cents). Positive
            means net gain. Returns 0.0 on any error (logs warning).

    Notes
    -----
    Uses api.get_activities(activity_types='FILL', date=...) when
    after_date_iso equals today's ET date — faster, no filtering.
    For multi-day windows, uses api.get_activities(after=...) and
    sums across all returned activities.

    The Alpaca activities endpoint returns max 100 records per call.
    For a $1k paper account doing 2-4 trades/day, the cumulative
    window will fit well under 100 for weeks. If you ever exceed
    that, paginate using the page_token field — TODO for v2.12.
    """
    try:
        # Build an after-datetime in ISO format. Alpaca's `after` param
        # accepts ISO-8601 with offset. Use 04:00 UTC = 00:00 EDT to
        # cover the full ET trading day from open onward.
        after_dt_iso = f"{after_date_iso}T04:00:00Z"

        activities = api.get_activities(
            activity_types = 'FILL',
            after          = after_dt_iso,
        )

        # v2.12.0 — only count fills for symbols that are currently
        # FLAT. Otherwise an open buy gets booked as a -notional
        # "realized loss" (the bug that broke the $1,000 framework
        # on May 15). When the trade closes, its fills will then
        # count and net to true realized P&L.
        open_symbols = get_open_position_symbols()

        realized = 0.0
        for a in activities:
            symbol = getattr(a, 'symbol', '')
            if symbol in open_symbols:
                continue   # in-flight trade, exclude from realized
            qty   = float(getattr(a, 'qty', 0) or 0)
            price = float(getattr(a, 'price', 0) or 0)
            side  = getattr(a, 'side', '').lower()
            if side == 'sell':
                realized += qty * price
            elif side == 'buy':
                realized -= qty * price

        return round(realized, 2)

    except APIError as exc:
        logger.warning(f"Dashboard: could not fetch Alpaca activities — {exc}")
        return 0.0
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected error in get_realized_pl_from_alpaca — {exc}")
        return 0.0


def get_realized_pl_from_alpaca_after_ts(after_iso_utc: str) -> float:
    """
    Sum realized P&L from Alpaca FILL activities since a precise UTC timestamp.

    Used by get_realized_pl_since_reset to apply a timestamp cutoff
    (not a date cutoff). v2.11.9 fix — previously the cutoff was the
    midnight of RESET_DATE_ET, which included fills from earlier the
    same day that should not have counted (pre-cutoff trader versions).

    Parameters
    ----------
    after_iso_utc : str
        Full ISO-8601 UTC timestamp e.g. "2026-05-14T16:58:09Z".

    Returns
    -------
    float : realized P&L since that instant (cents). 0.0 on error.
    """
    try:
        activities = api.get_activities(
            activity_types = 'FILL',
            after          = after_iso_utc,
        )

        # v2.12.0 — only count fills for FLAT symbols (see twin
        # function above for full rationale).
        open_symbols = get_open_position_symbols()

        realized = 0.0
        for a in activities:
            symbol = getattr(a, 'symbol', '')
            if symbol in open_symbols:
                continue   # in-flight trade, exclude from realized
            qty   = float(getattr(a, 'qty', 0) or 0)
            price = float(getattr(a, 'price', 0) or 0)
            side  = getattr(a, 'side', '').lower()
            if side == 'sell':
                realized += qty * price
            elif side == 'buy':
                realized -= qty * price

        return round(realized, 2)

    except APIError as exc:
        logger.warning(f"Dashboard: could not fetch Alpaca activities (ts cutoff) — {exc}")
        return 0.0
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected error in get_realized_pl_from_alpaca_after_ts — {exc}")
        return 0.0


def _et_timestamp_to_utc_iso(et_timestamp: str) -> str:
    """
    Convert "YYYY-MM-DDTHH:MM:SS" (Eastern Time, no offset) to UTC ISO-8601.

    Uses fixed EDT offset (-4 hours). Switch to -5 for EST after the
    Nov DST change, or replace with zoneinfo for proper handling.
    Same convention as get_realized_pl_today() in this module.
    """
    et_dt   = datetime.strptime(et_timestamp, "%Y-%m-%dT%H:%M:%S")
    # EDT = UTC - 4, so UTC = ET + 4
    utc_dt  = et_dt + timedelta(hours=4)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def get_realized_pl_today() -> float:
    """Return today's realized P&L (FIFO closed legs, ET date) net of regulatory fees."""
    from dashboard_account_contract import paper_realized_pl_from_activity
    from trader_contract import framework_realized_net

    today_et = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=-4))  # EDT; for EST swap to -5
    ).strftime("%Y-%m-%d")
    after_utc = f"{today_et}T04:00:00Z"
    activity = _alpaca_fill_activity_rows_since(after_utc)
    gross = paper_realized_pl_from_activity(activity, today_et=today_et)
    return framework_realized_net(gross, get_regulatory_fees_today())


def get_realized_pl_since_reset() -> float:
    """
    Cumulative realized P&L since RESET_TIMESTAMP_ET (FIFO closed round-trips).

    Matches dashboard $1,000 + P/L — not cash-flow sum of fill proceeds.
    Net of Alpaca REG/TAF/CAT fees (see get_realized_pl_since_reset_gross).
    """
    gross = get_realized_pl_since_reset_gross()
    fees = get_regulatory_fees_since_reset()
    from trader_contract import framework_realized_net

    return framework_realized_net(gross, fees)


def get_realized_pl_since_reset_gross() -> float:
    """FIFO closed round-trip P/L since reset, before regulatory fees."""
    after_utc_iso = _et_timestamp_to_utc_iso(RESET_TIMESTAMP_ET)
    return float(get_closed_trade_metrics(after_utc_iso).get("realized_pl") or 0.0)


def _fee_activity_amount(activity) -> float:
    """Cash effect of an Alpaca FEE activity (negative outflow)."""
    for attr in ("net_amount", "amount"):
        raw = getattr(activity, attr, None)
        if raw is not None and str(raw).strip() != "":
            return float(raw)
    return 0.0


def _alpaca_fee_activity_rows_since(after_iso_utc: str) -> list[dict]:
    """Alpaca FEE rows (REG/TAF/CAT) since after_iso_utc for balance math."""
    try:
        activities = api.get_activities(
            activity_types="FEE",
            after=after_iso_utc,
        )
        rows: list[dict] = []
        for a in activities or []:
            net_amount = _fee_activity_amount(a)
            if abs(net_amount) < 1e-9:
                continue
            desc = str(getattr(a, "description", "") or getattr(a, "activity_type", "") or "FEE")
            rows.append({
                "event": "FEE",
                "status": "FEE",
                "symbol": "",
                "side": "",
                "qty": 0,
                "price": 0.0,
                "amount": round(net_amount, 2),
                "net_amount": round(net_amount, 2),
                "description": desc,
                "timestamp_utc": _activity_timestamp_utc(a),
            })
        return rows
    except APIError as exc:
        logger.warning(f"Dashboard: could not fetch Alpaca fee activities — {exc}")
        return []
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected error fetching fee activities — {exc}")
        return []


def get_regulatory_fees_from_alpaca_after_ts(after_iso_utc: str) -> float:
    """Sum REG/TAF/CAT fee cash outflow since after_iso_utc (negative float)."""
    from trader_contract import sum_regulatory_fees

    return sum_regulatory_fees(_alpaca_fee_activity_rows_since(after_iso_utc))


def get_regulatory_fees_today() -> float:
    """Today's Alpaca regulatory fees (negative dollars)."""
    today_et = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=-4))  # EDT; for EST swap to -5
    ).strftime("%Y-%m-%d")
    after_utc = f"{today_et}T04:00:00Z"
    return get_regulatory_fees_from_alpaca_after_ts(after_utc)


def get_regulatory_fees_since_reset() -> float:
    """Cumulative Alpaca regulatory fees since RESET_TIMESTAMP_ET (negative)."""
    after_utc_iso = _et_timestamp_to_utc_iso(RESET_TIMESTAMP_ET)
    return get_regulatory_fees_from_alpaca_after_ts(after_utc_iso)


def _activity_timestamp_utc(activity) -> str:
    """Return an Alpaca activity timestamp formatted for the dashboard."""
    raw = getattr(activity, "transaction_time", None)
    if raw is None:
        raw = getattr(activity, "date", None)
    if raw is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(raw, datetime):
        return raw.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    text = str(raw).replace("T", " ").replace("Z", "")
    return text.split(".")[0]


def _alpaca_fill_activity_rows_since(after_iso_utc: str) -> list[dict]:
    """Alpaca FILL rows for dashboard FIFO P/L (strategy symbols only)."""
    try:
        activities = api.get_activities(
            activity_types="FILL",
            after=after_iso_utc,
        )
    except APIError as exc:
        logger.warning(f"Dashboard: could not fetch Alpaca fill activity — {exc}")
        return []
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected Alpaca fill activity error — {exc}")
        return []

    allowed = set(SYMBOLS)
    rows: list[dict] = []
    for a in activities:
        symbol = getattr(a, "symbol", "")
        if symbol not in allowed:
            continue
        side = str(getattr(a, "side", "") or "").lower()
        qty = float(getattr(a, "qty", 0) or 0)
        price = float(getattr(a, "price", 0) or 0)
        if qty <= 0 or price <= 0:
            continue
        amount = qty * price
        if side == "buy":
            amount = -amount
        if side == "sell_short":
            event = "SELL_SHORT"
        elif side == "sell":
            event = "SELL"
        elif side == "buy":
            event = "BUY"
        else:
            event = side.upper() if side else "FILL"

        rows.append({
            "timestamp_utc": _activity_timestamp_utc(a),
            "symbol": symbol,
            "event": event,
            "status": "FILLED",
            "qty": int(qty) if qty.is_integer() else qty,
            "price": round(price, 4),
            "amount": round(amount, 2),
            "detail": f"{event} {qty:g}x @ ${price:.4f}",
        })
    return rows


def get_recent_alpaca_fills(limit: int = ACTIVITY_LOG_LIMIT) -> list[dict]:
    """
    Return recent Alpaca FILL activities for the dashboard activity log.

    Alpaca is the record of truth for fills, including bracket stop/limit
    exits and manual/order-management actions that are not always present in
    the local trades.db activity merge.
    """
    rows = _alpaca_fill_activity_rows_since(
        _et_timestamp_to_utc_iso(TRADE_LOG_DISPLAY_AFTER_ET),
    )
    rows.sort(key=lambda x: x["timestamp_utc"], reverse=True)
    return rows[:limit]


def _norm_alpaca_fill_side(side: str) -> str | None:
    raw = str(side or "").lower()
    if raw == "sell_short":
        return "sell_short"
    if raw in ("buy", "sell"):
        return raw
    return None


def _closed_round_trips_from_fills(fills: list[dict]) -> list[dict]:
    """
    FIFO closed round-trips (long and short) — matches dashboard activity FIFO.
    """
    by_sym: dict[str, list[dict]] = {}
    for f in fills:
        sym = f.get("symbol")
        if sym not in SYMBOLS:
            continue
        side = _norm_alpaca_fill_side(f.get("side"))
        if side is None:
            continue
        by_sym.setdefault(sym, []).append(f)

    closed: list[dict] = []
    eps = 1e-9

    for symbol in sorted(by_sym):
        rows = sorted(by_sym[symbol], key=lambda x: x["timestamp_utc"])
        pos_qty = 0.0
        avg_entry = 0.0
        entry_time_utc = ""
        entry_qty_abs = 0.0
        risk = 0.0
        leg_pnl = 0.0

        def _flush_close(exit_time_utc: str, exit_price: float) -> None:
            nonlocal pos_qty, avg_entry, entry_time_utc, entry_qty_abs, risk, leg_pnl
            if entry_qty_abs <= eps:
                return
            r_multiple = leg_pnl / risk if risk > eps else None
            closed.append({
                "symbol": symbol,
                "qty": int(entry_qty_abs) if float(entry_qty_abs).is_integer() else round(entry_qty_abs, 4),
                "entry_time_utc": entry_time_utc,
                "exit_time_utc": exit_time_utc,
                "entry_price": round(avg_entry, 4),
                "exit_price": round(exit_price, 4),
                "pnl": round(leg_pnl, 2),
                "r_multiple": round(r_multiple, 2) if r_multiple is not None else None,
            })
            pos_qty = 0.0
            avg_entry = 0.0
            entry_time_utc = ""
            entry_qty_abs = 0.0
            risk = 0.0
            leg_pnl = 0.0

        for fill in rows:
            side = _norm_alpaca_fill_side(fill["side"])
            qty = float(fill["qty"] or 0)
            price = float(fill["price"] or 0)
            ts = fill["timestamp_utc"]
            if qty <= eps or price <= eps or not side:
                continue

            remaining = qty

            if side == "buy":
                while remaining > eps and pos_qty < -eps:
                    match = min(remaining, abs(pos_qty))
                    leg_pnl += (avg_entry - price) * match
                    pos_qty += match
                    remaining -= match
                    if abs(pos_qty) < eps:
                        _flush_close(ts, price)
                if remaining > eps:
                    if pos_qty <= eps:
                        entry_time_utc = ts
                        avg_entry = price
                        pos_qty = remaining
                        entry_qty_abs = remaining
                        risk = remaining * price * STOP_LOSS_PCT
                        leg_pnl = 0.0
                    else:
                        avg_entry = (avg_entry * pos_qty + price * remaining) / (pos_qty + remaining)
                        pos_qty += remaining
                        entry_qty_abs += remaining
                        risk += remaining * price * STOP_LOSS_PCT

            elif side in ("sell", "sell_short"):
                while remaining > eps and pos_qty > eps:
                    match = min(remaining, pos_qty)
                    leg_pnl += (price - avg_entry) * match
                    pos_qty -= match
                    remaining -= match
                    if pos_qty < eps:
                        _flush_close(ts, price)
                if remaining > eps:
                    if pos_qty >= -eps:
                        entry_time_utc = ts
                        avg_entry = price
                        pos_qty = -remaining
                        entry_qty_abs = remaining
                        risk = remaining * price * STOP_LOSS_PCT
                        leg_pnl = 0.0
                    else:
                        short_abs = abs(pos_qty)
                        avg_entry = (avg_entry * short_abs + price * remaining) / (short_abs + remaining)
                        pos_qty -= remaining
                        entry_qty_abs += remaining
                        risk += remaining * price * STOP_LOSS_PCT

    return closed


def get_closed_trade_metrics(after_iso_utc: str | None = None) -> dict:
    """
    Build closed round-trip metrics from Alpaca FILL activities (long + short).

    FIFO by symbol; includes sell_short and cover buys. R uses 2% stop risk at entry.
    """
    after_iso_utc = after_iso_utc or _et_timestamp_to_utc_iso(RESET_TIMESTAMP_ET)
    empty = {
        "closed_trade_count": 0,
        "wins": 0,
        "losses": 0,
        "win_rate_pct": None,
        "realized_pl": 0.0,
        "avg_r": None,
        "realized_rr": None,
        "rr_available": False,
        "trades": [],
    }

    try:
        activities = api.get_activities(
            activity_types='FILL',
            after=after_iso_utc,
        )
    except APIError as exc:
        logger.warning(f"Dashboard: could not fetch closed-trade metrics fills — {exc}")
        return empty
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected closed-trade metrics error — {exc}")
        return empty

    fills = []
    for a in activities:
        side = _norm_alpaca_fill_side(str(getattr(a, "side", "") or ""))
        if side is None:
            continue
        qty = float(getattr(a, "qty", 0) or 0)
        price = float(getattr(a, "price", 0) or 0)
        symbol = getattr(a, "symbol", "")
        if qty <= 0 or price <= 0 or not symbol:
            continue
        fills.append({
            "timestamp_utc": _activity_timestamp_utc(a),
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "price": price,
        })

    closed = _closed_round_trips_from_fills(fills)

    if not closed:
        return empty

    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] < 0]
    realized_pl = round(sum(t["pnl"] for t in closed), 2)
    r_values = [t["r_multiple"] for t in closed if t["r_multiple"] is not None]
    avg_r = round(sum(r_values) / len(r_values), 2) if r_values else None

    win_r_values = [t["r_multiple"] for t in wins if t["r_multiple"] is not None]
    loss_r_values = [abs(t["r_multiple"]) for t in losses if t["r_multiple"] is not None]
    realized_rr = None
    if win_r_values and loss_r_values:
        realized_rr = round((sum(win_r_values) / len(win_r_values)) / (sum(loss_r_values) / len(loss_r_values)), 2)

    losing_rate_pct = round(len(losses) / len(closed) * 100, 1)
    win_rate_pct = round(100.0 - losing_rate_pct, 1)

    return {
        "closed_trade_count": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": win_rate_pct,
        "realized_pl": realized_pl,
        "avg_r": avg_r,
        "realized_rr": realized_rr,
        "rr_available": realized_rr is not None,
        "trades": closed[-20:],
    }


def write_dashboard_data(
    equity: float,
    signals: dict,
    positions: list,
) -> None:
    """
    Build a JSON snapshot of current system state and upload to S3.

    v2.11.7 schema additions
    -------------------------
    - 'version' now = VERSION constant ("2.11.7")
    - 'activity_log' : list of last ACTIVITY_LOG_LIMIT (50) rows from
                       trade_logger, each with:
        {
          "timestamp_utc" : "2026-05-15 14:32:01",
          "symbol"        : "BKU",
          "event"         : "BUY" | "SELL" | "ORDER" | "CLOSE",
          "status"        : "HOLD" | "ENTERED" | "EXITED" |
                            "BLOCKED_LOCKOUT" | "BLOCKED_CAP" |
                            "SKIPPED_FLAT" | "SKIPPED_ALREADY_LONG" |
                            "SUBMITTED" | "FILLED" | "PARTIAL" |
                            "CANCELLED" | "REJECTED" | "EXPIRED" |
                            "CLOSED_SIGNAL" | "CLOSED_FLATTEN" |
                            "CLOSED_AUDIT" | "CLOSED_MANUAL" |
                            "CLOSED_UNWIND"
          "detail"        : "EMA20=46.10 EMA50=46.10 RSI=47.1" or
                            "BUY 4x @ $46.26 | SL=45.33 TP=48.11"
        }
    - 'eod_state' : { "lockout": bool, "flatten_done": bool,
                      "audit_done": bool } — dashboard can show a
                      "EOD lockout active" banner once flatten fires.
    """
    if not BOTO3_AVAILABLE:
        logger.warning("Dashboard: boto3 not installed — skipping S3 upload.")
        return

    if not DASHBOARD_S3_BUCKET:
        return

    try:
        # Account block
        acct_raw  = api.get_account()
        bp        = float(acct_raw.buying_power)
        working_balance = get_working_balance()
        deployed = get_total_exposure()
        exposure = (
            (deployed / working_balance * 100) if working_balance > 0 else 0.0
        )

        unrealized_total = get_unrealized_pl_total()
        opening_wb = (
            _session_opening_working_balance
            if _session_opening_working_balance is not None
            else working_balance
        )
        framework_opening = round(opening_wb, 2)
        realized_since_reset_gross = get_realized_pl_since_reset_gross()
        regulatory_fees_since_reset = get_regulatory_fees_since_reset()
        realized_since_reset = get_realized_pl_since_reset()
        # Diagnostic only — not used for dashboard Trades line (Alpaca fills are truth).
        realized_wb_delta = round(
            working_balance - opening_wb - unrealized_total, 2,
        )
        regulatory_fees_today = get_regulatory_fees_today()
        realized_fills = get_realized_pl_today()

        alpaca_equity = round(get_equity(), 2)
        last_equity = float(getattr(acct_raw, "last_equity", 0) or 0)
        daily_change = (
            round(alpaca_equity - last_equity, 2) if last_equity > 0 else 0.0
        )
        daily_change_pct = (
            round((daily_change / last_equity) * 100, 2) if last_equity > 0 else 0.0
        )
        acct_block = {
            "account_number": str(getattr(acct_raw, "account_number", "") or ""),
            "equity":       alpaca_equity,
            "last_equity":  round(last_equity, 2) if last_equity > 0 else None,
            "daily_change": daily_change,
            "daily_change_pct": daily_change_pct,
            "alpaca_equity": alpaca_equity,
            "buying_power": round(bp, 2),
            "exposure_pct": round(exposure, 2),
            "exposure_cap": MAX_TOTAL_EXPOSURE_PCT * 100,
            "opening_equity":          round(framework_opening, 2),
            "session_opening_working_balance": round(opening_wb, 2),
            "unrealized_pl_today":     unrealized_total,
            "realized_pl_today":       realized_fills,
            "realized_pl_wb_delta":    realized_wb_delta,
            "realized_pl_since_reset_gross": round(realized_since_reset_gross, 2),
            "regulatory_fees_today":   round(regulatory_fees_today, 2),
            "regulatory_fees_since_reset": round(regulatory_fees_since_reset, 2),
            "realized_pl_since_reset": realized_since_reset,
            "reset_date":              RESET_DATE_ET,
            "reset_timestamp":         RESET_TIMESTAMP_ET,
            "trade_log_display_after": TRADE_LOG_DISPLAY_AFTER_ET,
            "working_balance":         working_balance,
            "max_order_notional":      MAX_ORDER_NOTIONAL_DOLLARS,
            "max_deployed_notional":   MAX_DEPLOYED_NOTIONAL_DOLLARS,
            "max_daily_balance_loss":  MAX_DAILY_BALANCE_LOSS_DOLLARS,
        }

        # Positions block
        pos_block = []
        for p in positions:
            entry_px = round(float(p.avg_entry_price), 4)
            is_long = str(getattr(p, "side", "") or "").lower() != "short"
            stop_o, _tp_o = _find_bracket_exit_legs(p.symbol, is_long, entry_px)
            stop_px = _order_stop_price(stop_o) if stop_o else None
            pos_block.append({
                "symbol":        p.symbol,
                "side":          p.side,
                "qty":           int(float(p.qty)),
                "entry_price":   entry_px,
                "current_price": round(float(p.current_price), 4),
                "stop_price":    round(stop_px, 4) if stop_px is not None else None,
                "unrealized_pl": round(float(p.unrealized_pl), 2),
                "market_value":  round(float(p.market_value), 2),
            })

        # v2.13.5 — activity log is broker-truth fills only. Scan signals
        # belong in the Signal Scan panel, not the trade activity feed.
        try:
            activity = get_recent_alpaca_fills(limit=ACTIVITY_LOG_LIMIT)
        except Exception as exc:
            logger.warning(f"Dashboard: get_recent_alpaca_fills failed — {exc}")
            activity = []

        try:
            paper_metrics = get_closed_trade_metrics(_et_timestamp_to_utc_iso(PAPER_METRICS_START_ET))
            paper_metrics["metrics_start"] = PAPER_METRICS_START_ET
        except Exception as exc:
            logger.warning(f"Dashboard: get_closed_trade_metrics failed — {exc}")
            paper_metrics = {
                "closed_trade_count": 0,
                "wins": 0,
                "losses": 0,
                "win_rate_pct": None,
                "realized_pl": 0.0,
                "avg_r": None,
                "realized_rr": None,
                "rr_available": False,
                "metrics_start": PAPER_METRICS_START_ET,
                "trades": [],
            }

        # v2.11.7 — EOD state
        eod_block = {
            "entry_lockout":        _entry_lockout,
            "entry_lockout_minutes": ENTRY_LOCKOUT_MINUTES,
            "lockout":              _entry_lockout or _eod_lockout,
            "flatten_done":         _eod_done,
            "audit_done":           _audit_done,
            "flatten_minutes":      EOD_FLATTEN_MINUTES,
            "pdt_swing_mode":       live_pdt_swing_mode_active(),
        }
        pdt_fields = get_live_pdt_account_fields()
        if pdt_fields:
            eod_block["daytrade_count"] = pdt_fields.get("daytrade_count")
            eod_block["pattern_day_trader"] = pdt_fields.get("pattern_day_trader")

        payload = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "version":      VERSION,
            "environment":  TRADING_ENV,
            "dashboard_key": DASHBOARD_S3_KEY,
            "allow_shorts": ALLOW_SHORTS,
            "long_entries_enabled": True,
            "short_entries_enabled": ALLOW_SHORTS,
            "symbols": list(SYMBOLS),
            "symbol_trade": broker_trade_matrix(),
            "short_requires_vwap": SHORT_REQUIRES_VWAP,
            "module_versions": {
                "Alpaca_Trader":  VERSION,
                "config_loader":  CONFIG_LOADER_VERSION,
                "email_alerter":  EMAIL_ALERTER_VERSION,
                "trade_logger":   TRADE_LOGGER_VERSION,
                "market_data":    MARKET_DATA_VERSION,
                "alpaca_data":    ALPACA_DATA_VERSION,
                "schwab_data":    SCHWAB_DATA_VERSION,
            },
            "account":      acct_block,
            "positions":    pos_block,
            "signals":      signals,
            "activity_log": activity,
            "paper_metrics": paper_metrics,
            "eod_state":    eod_block,
            "market_open":  market_is_open(),
        }

        s3 = boto3.client("s3")
        s3.put_object(
            Bucket      = DASHBOARD_S3_BUCKET,
            Key         = DASHBOARD_S3_KEY,
            Body        = json.dumps(payload, indent=2).encode("utf-8"),
            ContentType = "application/json",
            CacheControl= "no-cache",
        )
        log_dashboard_upload(len(activity))

    except (BotoCoreError, ClientError) as exc:
        logger.warning(f"Dashboard: S3 upload failed — {exc}")
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected error in write_dashboard_data — {exc}")


# ===============================================================
# MAIN LOOP
# ===============================================================

def run() -> None:
    """
    Main trading loop.

    Startup sequence (v2.11.7)
    ---------------------------
    1. Log configuration summary.
    2. market_data.init() — Alpaca SIP or Schwab SIP; token check if Schwab.
    3. init_db() — create SQLite tables.
    4. sod_reconcile() — verify clean state before opening session.
    5. get_equity() — opening equity for the day.
    6. alert_startup() — STARTUP email.

    Loop behaviour (every LOOP_SLEEP_SEC seconds)
    ----------------------------------------------
    - If market closed:
        - If _eod_done and not _audit_done: sleep grace, run audit, keep running.
        - Else: polled sleep, continue (overnight until next session).
    - If market open and seconds_to_close <= EOD_LOCKOUT_MINUTES*60
      and not _eod_done: run eod_flatten, fall through (loop continues
      until is_open flips, then audit runs).
    - Otherwise: fetch equity, scan symbols, log signals + outcomes,
      submit brackets, run reconcile_pending_orders, publish dashboard.

    Shutdown paths
    --------------
    1. Normal EOD: flatten → close → audit → idle overnight (no auto-exit).
    2. Operator q+Enter: graceful exit, positions kept open (unusual,
       since EOD flatten should have already cleared them).
    3. Operator Ctrl+C: graceful exit, positions kept open.
    4. Operator unwind + Enter: unwind_all_positions (emergency stop).
    5. Unhandled exception: alert_error + re-raise.
    """
    global _entry_lockout, _eod_lockout, _eod_done, _audit_done

    logger.info("=" * 55)
    logger.info(f"Strategy Trader v{VERSION} starting up.")
    logger.info(f"  Module versions      :")
    logger.info(f"    Alpaca_Trader.py   : v{VERSION}")
    logger.info(f"    config_loader.py   : v{CONFIG_LOADER_VERSION}")
    logger.info(f"    email_alerter.py   : v{EMAIL_ALERTER_VERSION}")
    logger.info(f"    trade_logger.py    : v{TRADE_LOGGER_VERSION}")
    logger.info(f"    market_data.py     : v{MARKET_DATA_VERSION}")
    logger.info(f"    alpaca_data.py     : v{ALPACA_DATA_VERSION}")
    logger.info(f"    schwab_data.py     : v{SCHWAB_DATA_VERSION}")
    logger.info(f"  Symbols              : {SYMBOLS}")
    if TRADING_ENV == "paper":
        logger.info(
            "  Working balance      : $1,000 framework + realized + open P/L "
            "(Alpaca WQA equity for orders/PDT only)"
        )
    else:
        logger.info("  Working balance      : Alpaca account equity (live)")
    logger.info(f"  Position size        : {POSITION_SIZE_PCT * 100:.0f}% of working balance per trade")
    logger.info(f"  Max exposure         : {MAX_TOTAL_EXPOSURE_PCT * 100:.0f}% of working balance total")
    logger.info(f"  Capital guard        : max order ${MAX_ORDER_NOTIONAL_DOLLARS:,.2f}, max deployed ${MAX_DEPLOYED_NOTIONAL_DOLLARS:,.2f}")
    logger.info(f"  Daily loss lockout   : ${MAX_DAILY_BALANCE_LOSS_DOLLARS:,.2f} working-balance loss")
    logger.info(f"  Stop loss            : {STOP_LOSS_PCT * 100:.1f}%")
    logger.info(
        f"  Take-profit          : {TAKE_PROFIT_R_MULT}R bracket (kept when ratchet arms — v2.22.15+)"
    )
    logger.info(
        f"  Profit ratchet       : arm >= ${POSITION_PROFIT_ARM_DOLLARS:.2f} tight trail "
        f"(${POSITION_TRAIL_CUSHION_TIGHT_DOLLARS:.2f}); below arm {STOP_LOSS_PCT * 100:.0f}% "
        f"bracket only; poll {_ratchet_poll_interval_sec():.0f}s; exit guard restores stop"
    )
    if _paper_live_price_enabled():
        logger.info(
            f"  Paper live price     : Alpaca last trade every {LIVE_PRICE_POLL_SEC}s "
            f"(open positions); entry verify <= {ENTRY_LIVE_VS_BAR_MAX_GAP_PCT * 100:.1f}% "
            f"bar vs live; outlier>{LIVE_PRICE_MAX_JUMP_PCT * 100:.0f}% rejected; "
            f"stop replace min {RATCHET_MIN_REPLACE_SEC}s"
        )
    if USE_PROFIT_BANK:
        logger.info(
            f"  Profit bank          : close at market when unrealized >= "
            f"${POSITION_PROFIT_BANK_DOLLARS:.2f}"
        )
    else:
        logger.info("  Profit bank          : OFF (ratchet-only above arm level)")
    if BLOCK_REENTRY_AFTER_STOP_OUT:
        logger.info("  Stop-out re-entry    : BLOCKED same symbol for rest of ET day")
    else:
        logger.info("  Stop-out re-entry    : allowed")
    if SYMBOL_T2_COOLDOWN_ENABLED:
        logger.info(
            f"  Symbol T+2 cooldown   : ON ({SYMBOL_T2_COOLDOWN_TRADING_DAYS} NYSE sessions "
            f"after same-day round-trip; paper + live)"
        )
    else:
        logger.info("  Symbol T+2 cooldown   : OFF (same-day re-entry allowed)")
    if not _stale_exit_enabled():
        logger.info(f"  Stale exit           : OFF ({TRADING_ENV} lane)")
    else:
        logger.info(
            f"  Stale exit           : {STALE_POSITION_MINUTES}m flat, range <= "
            f"max(${STALE_MAX_PRICE_RANGE_DOLLARS:.2f}, {STALE_MAX_PRICE_RANGE_PCT * 100:.1f}% of entry), "
            f"unrealized >= ${STALE_EXIT_MIN_UNREALIZED:.2f}"
        )
    logger.info(f"  EMA periods          : {EMA_FAST}/{EMA_SLOW}")
    logger.info(f"  RSI period           : {RSI_PERIOD} (weights sizing; not entry block)")
    logger.info(
        f"  Confidence sizing    : tiers "
        + ", ".join(f">={c}→{int(p * 100)}%" for c, p in CONFIDENCE_SIZE_TIERS)
    )
    logger.info("  Long entries         : ENABLED")
    short_mode = "DISABLED (long-only)"
    if ALLOW_SHORTS:
        short_mode = "ENABLED (VWAP below close required)" if SHORT_REQUIRES_VWAP else "ENABLED (no VWAP)"
    logger.info(f"  Short entries        : {short_mode}")
    if ALLOW_SHORTS:
        log_alpaca_shortability_at_startup()
    market_data.init(
        api, settings, mode=BAR_DATA_MODE, probe_symbol=SYMBOLS[0],
    )
    logger.info(f"  Bar data             : {market_data.description()}")
    logger.info(f"  Order execution      : Alpaca Markets")
    logger.info(f"  Entry lockout        : T-{ENTRY_LOCKOUT_MINUTES}min (no new entries)")
    logger.info(f"  EOD flatten          : T-{EOD_FLATTEN_MINUTES}min")
    logger.info(
        f"  PDT entry guard      : ON below ${LIVE_PDT_EQUITY_THRESHOLD:,.0f} "
        f"(block new entries at {LIVE_PDT_MAX_DAYTRADES} day trades if flagged/limit)"
    )
    if LIVE_PDT_SWING_MODE:
        logger.info(
            f"  PDT swing            : ON — skip EOD flatten under ${LIVE_PDT_EQUITY_THRESHOLD:,.0f}"
        )
    logger.info(f"  Post-close grace     : {POST_CLOSE_GRACE_SEC}s")
    logger.info(f"  Trading env          : {TRADING_ENV}")
    logger.info(f"  Dashboard S3         : s3://{DASHBOARD_S3_BUCKET}/{DASHBOARD_S3_KEY}")
    logger.info("=" * 55)

    market_data.run_startup_token_check(settings)
    set_display_cutoff_et(TRADE_LOG_DISPLAY_AFTER_ET)
    init_db()

    # v2.11.7 — SOD reconcile BEFORE alert_startup so the email
    # reflects clean state if reconcile force-closed anything.
    sod_reconcile()
    if SYMBOL_T2_COOLDOWN_ENABLED:
        blocked = refresh_symbol_t2_cooldowns()
        if blocked:
            logger.info(
                "  T+2 cooldown active: "
                + ", ".join(
                    f"{sym} until {d.isoformat()}"
                    for sym, d in sorted(blocked.items())
                    if _today_et_date() < d
                )
            )
    if BLOCK_REENTRY_AFTER_STOP_OUT:
        stopped = refresh_symbols_stopped_out_today()
        if stopped:
            logger.info(
                f"  Stop-out block list (ET today): {sorted(stopped)}"
            )
        unwound = get_symbols_unwind_closed_today_et()
        if unwound:
            logger.info(
                f"  Stop-out block waived (unwind today): {sorted(unwound)}"
            )

    equity = get_equity()
    starting_working_balance = get_working_balance()
    global _session_opening_working_balance
    _session_opening_working_balance = starting_working_balance
    if TRADING_ENV == "paper":
        from trader_contract import SIMULATED_EQUITY

        logger.info(
            f"  Starting work balance: ${starting_working_balance:,.2f} "
            f"(framework; Alpaca equity ${equity:,.2f})"
        )
    else:
        logger.info(f"  Starting work balance: ${starting_working_balance:,.2f}")
    alert_startup(SYMBOLS, equity, settings, trading_env=TRADING_ENV)

    # Publish a fresh snapshot even if the market is closed so the dashboard
    # does not keep showing stale data from the prior trading session.
    try:
        startup_positions = api.list_positions()
    except APIError:
        startup_positions = []
    write_dashboard_data(equity, {}, startup_positions)

    try:
        while True:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

            # ── MARKET CLOSED BRANCH ─────────────────────────────────
            market_open = market_is_open()
            if market_open is None:
                logger.warning(f"[{now}] Market clock unavailable. Retrying next cycle.")
                _sleep_loop(LOOP_SLEEP_SEC)
                if _unwind_requested:
                    unwind_all_positions()
                    logger.info(get_summary())
                    break
                if _graceful_exit:
                    logger.info("Graceful exit during market-clock retry sleep.")
                    alert_shutdown(SYMBOLS, get_equity(), settings, trading_env=TRADING_ENV)
                    break
                continue

            if not market_open:
                # v2.11.7 — if flatten ran and audit hasn't, run audit
                # after the grace period and exit cleanly.
                if _eod_done and not _audit_done:
                    logger.info(
                        f"[{now}] Market closed. Sleeping "
                        f"{POST_CLOSE_GRACE_SEC}s before post-close audit..."
                    )
                    for _ in range(POST_CLOSE_GRACE_SEC):
                        if _graceful_exit or _unwind_requested:
                            break
                        time.sleep(1)
                    if _unwind_requested:
                        unwind_all_positions()
                        logger.info(get_summary())
                        break
                    post_close_audit()

                    # Publish final dashboard snapshot reflecting audit state
                    try:
                        final_positions = api.list_positions()
                    except APIError:
                        final_positions = []
                    write_dashboard_data(get_equity(), {}, final_positions)

                    logger.info(
                        "EOD lifecycle complete (flatten + audit). "
                        "Paper stays running until q/quit — no auto-exit."
                    )
                    logger.info(get_summary())
                    market_closed_heartbeat()
                    _sleep_loop(LOOP_SLEEP_SEC)
                    if _unwind_requested:
                        unwind_all_positions()
                        logger.info(get_summary())
                        break
                    if _graceful_exit:
                        logger.info("Graceful exit after EOD audit.")
                        alert_shutdown(SYMBOLS, get_equity(), settings, trading_env=TRADING_ENV)
                        break
                    continue

                market_closed_heartbeat()
                _sleep_loop(LOOP_SLEEP_SEC)
                if _unwind_requested:
                    unwind_all_positions()
                    logger.info(get_summary())
                    break
                if _graceful_exit:
                    logger.info("Graceful exit during market-closed sleep.")
                    alert_shutdown(SYMBOLS, get_equity(), settings, trading_env=TRADING_ENV)
                    break
                continue

            # ── MARKET OPEN BRANCH ───────────────────────────────────

            secs_left = seconds_to_close()
            _entry_lockout = entry_lockout_active(secs_left)

            # v2.11.7 — EOD flatten at T-EOD_FLATTEN_MINUTES (entries already
            # blocked since T-ENTRY_LOCKOUT_MINUTES).
            if (secs_left is not None
                    and secs_left <= EOD_FLATTEN_MINUTES * 60
                    and not _eod_done):
                if eod_pdt_swing_skip():
                    try:
                        write_dashboard_data(
                            get_equity(), {}, api.list_positions(),
                        )
                    except APIError:
                        pass
                else:
                    logger.info(
                        f"[{now}] EOD trigger reached "
                        f"(secs_to_close={secs_left:.0f}). Running flatten."
                    )
                    eod_flatten()
                    # Publish dashboard so EOD banner state lands quickly
                    try:
                        positions_post_flatten = api.list_positions()
                    except APIError:
                        positions_post_flatten = []
                    write_dashboard_data(get_equity(), {}, positions_post_flatten)
                _sleep_loop(LOOP_SLEEP_SEC, ratchet_poll=True)
                if _unwind_requested:
                    unwind_all_positions()
                    logger.info(get_summary())
                    break
                continue

            # v2.12.0 — Sizing and exposure compute against working
            # balance ($1,000 framework), not raw Alpaca equity ($99k
            # paper). Both numbers are logged so the operator can
            # see them side-by-side and confirm the divergence.
            equity          = get_equity()              # Alpaca raw (info only)
            working_balance = get_working_balance()     # framework sizing input
            total_exposure  = get_total_exposure()
            exposure_pct    = total_exposure / working_balance if working_balance > 0 else 0.0
            exposure_cap    = min(
                working_balance * MAX_TOTAL_EXPOSURE_PCT,
                MAX_DEPLOYED_NOTIONAL_DOLLARS,
            )
            loss_lockout = daily_loss_lockout_active(starting_working_balance, working_balance)
            refresh_symbols_stopped_out_today()
            refresh_symbol_t2_cooldowns()

            if should_log_session_status(
                working_balance,
                total_exposure,
                exposure_pct,
                equity,
                entry_lockout=_entry_lockout,
                eod_done=_eod_done,
                eod_lockout=_eod_lockout,
                loss_lockout=loss_lockout,
            ):
                logger.info(
                    f"[{now}] v{VERSION} Market open | "
                    f"WorkingBal: ${working_balance:,.2f} | "
                    f"Deployed: ${total_exposure:,.2f} ({exposure_pct*100:.1f}%) | "
                    f"Cap: ${exposure_cap:,.2f} ({MAX_TOTAL_EXPOSURE_PCT*100:.0f}%) | "
                    f"AlpacaEq: ${equity:,.2f} | "
                    f"Entry: {'LOCKED' if _entry_lockout else 'open'} | "
                    f"EOD: {'FLAT' if _eod_done else 'LOCKED' if _eod_lockout else 'open'} | "
                    f"DailyLoss: ${starting_working_balance - working_balance:,.2f}"
                )
            if loss_lockout:
                logger.warning(
                    f"Daily loss lockout active: start=${starting_working_balance:,.2f}, "
                    f"current=${working_balance:,.2f}, "
                    f"loss=${starting_working_balance - working_balance:,.2f}"
                )

            signals = {}

            for symbol in SYMBOLS:
                bars     = market_data.get_bars(symbol)
                if bars.empty:
                    signals[symbol] = {
                        "signal": "NO_DATA",
                        "ema_fast": None,
                        "ema_slow": None,
                        "rsi": None,
                        "price": None,
                        "crossed_up": False,
                        "ema_above": False,
                        "price_above_emas": False,
                        "rsi_buy_ok": False,
                        "crossed_down": False,
                        "ema_below": False,
                        "price_below_emas": False,
                        "rsi_short_ok": False,
                        "vwap": None,
                        "below_vwap": False,
                    }
                    continue

                signal   = compute_signal(bars)
                position = get_position(symbol)

                # Compute indicator values for logging
                ef_val = es_val = ri_val = None
                vwap_val = None
                crossed_up = ema_above = price_above_emas = rsi_buy_ok = False
                crossed_down = ema_below = price_below_emas = rsi_short_ok = False
                below_vwap = False
                bars_since_cross_up = bars_since_cross_down = None
                ema_gap = ema_gap_pct = None
                px_minus_ema20 = px_minus_ema50 = None
                bar_ts = bars.index[-1] if not bars.empty else None
                if len(bars) >= BARS_NEEDED:
                    _close = bars["close"]
                    _ef    = ema(_close, EMA_FAST)
                    _es    = ema(_close, EMA_SLOW)
                    _ri    = rsi(_close)
                    ef_val = float(_ef.iloc[-1])
                    es_val = float(_es.iloc[-1])
                    ri_val = float(_ri.iloc[-1])
                    close_now = float(_close.iloc[-1])
                    crossed_up = bool(_ef.iloc[-2] <= _es.iloc[-2] and _ef.iloc[-1] > _es.iloc[-1])
                    crossed_down = bool(_ef.iloc[-2] >= _es.iloc[-2] and _ef.iloc[-1] < _es.iloc[-1])
                    bars_since_cross_up, bars_since_cross_down = ema_cross_lookback(_ef, _es)
                    ema_gap = float(_ef.iloc[-1] - _es.iloc[-1])
                    ema_gap_pct = (ema_gap / float(_es.iloc[-1]) * 100.0) if float(_es.iloc[-1]) else 0.0
                    px_minus_ema20 = float(close_now - _ef.iloc[-1])
                    px_minus_ema50 = float(close_now - _es.iloc[-1])
                    ema_above = bool(_ef.iloc[-1] > _es.iloc[-1])
                    ema_below = bool(_ef.iloc[-1] < _es.iloc[-1])
                    price_above_emas = bool(close_now > _ef.iloc[-1] and close_now > _es.iloc[-1])
                    price_below_emas = bool(close_now < _ef.iloc[-1] and close_now < _es.iloc[-1])
                    rsi_buy_ok = bool(RSI_MOMENTUM < _ri.iloc[-1] < RSI_OVERBOUGHT)
                    rsi_short_ok = bool(RSI_OVERSOLD < _ri.iloc[-1] < RSI_MOMENTUM)
                    _, vwap_val, below_vwap = vwap_context(bars)

                # ---- Entry/exit logic ---------------------------------
                outcome = "HOLD"
                entry_price = float(bars["close"].iloc[-1])
                confidence_scores: dict[str, int] = {}
                notional = 0.0

                if position > 0:
                    if signal == "SELL":
                        outcome = (
                            "EXITED"
                            if close_long_position(
                                symbol, entry_price, equity, reason="CLOSED_SIGNAL",
                            )
                            else "EXIT_SKIPPED_QTY_LOCKED"
                        )
                    elif signal == "BUY":
                        outcome = "SKIPPED_ALREADY_LONG"

                elif position < 0:
                    if signal == "BUY":
                        outcome = (
                            "COVERED"
                            if close_short_position(
                                symbol, entry_price, equity, reason="CLOSED_SIGNAL",
                            )
                            else "COVER_SKIPPED_QTY_LOCKED"
                        )
                    elif signal == "SELL":
                        outcome = "SKIPPED_ALREADY_SHORT"

                elif signal == "BUY":
                    if not is_tradeable_alpaca(symbol):
                        outcome = (
                            "BLOCKED_WEIGHT_ZERO"
                            if not symbol_weight(symbol)
                            else "BLOCKED_BROKER_TRADE"
                        )
                    elif _entry_lockout or _eod_lockout:
                        outcome = "BLOCKED_LOCKOUT"
                        if _entry_lockout and not _eod_lockout:
                            logger.info(
                                f"  {symbol} | BUY blocked — entry lockout "
                                f"(T-{ENTRY_LOCKOUT_MINUTES} min)"
                            )
                        else:
                            logger.info(f"  {symbol} | BUY blocked — EOD lockout")
                    elif loss_lockout:
                        outcome = "BLOCKED_DAILY_LOSS"
                        logger.warning(
                            f"  {symbol} | BUY blocked — daily balance-loss lockout "
                            f"(${starting_working_balance - working_balance:,.2f} >= "
                            f"${MAX_DAILY_BALANCE_LOSS_DOLLARS:,.2f})"
                        )
                    elif live_pdt_entry_blocked_reason():
                        outcome = "BLOCKED_PDT"
                        logger.warning(
                            f"  {symbol} | BUY blocked — PDT guard "
                            f"({live_pdt_entry_blocked_reason()})"
                        )
                    elif symbol_t2_cooldown_active(symbol):
                        outcome = "BLOCKED_T2"
                        until = symbol_t2_cooldown_until(symbol)
                        logger.warning(
                            f"  {symbol} | BUY blocked — T+{SYMBOL_T2_COOLDOWN_TRADING_DAYS} "
                            f"cooldown (eligible {until})"
                        )
                    else:
                        notional, confidence_scores = entry_notional_for_signal(
                            bars, working_balance, starting_working_balance,
                            symbol, exposure_cap,
                        )
                        ok_live, _why = entry_live_price_verify(symbol, entry_price)
                        if not ok_live:
                            outcome = "BLOCKED_LIVE_VERIFY"
                        elif notional <= 0:
                            outcome = "BLOCKED_CAP"
                            logger.info(
                                f"  {symbol} | BUY skipped — no deploy room "
                                f"(confidence={confidence_scores.get('confidence', 0)})"
                            )
                        else:
                            order_id = submit_bracket_order(
                                symbol, notional, "buy", entry_price, working_balance,
                            )
                            outcome = "ENTERED" if order_id else "BLOCKED_CAP"
                            if order_id:
                                logger.info(
                                    f"  {symbol} | BUY ${notional:,.2f} "
                                    f"conf={confidence_scores.get('confidence', 0)} "
                                    f"(t={confidence_scores.get('trend', 0)} "
                                    f"v={confidence_scores.get('volatility', 0)} "
                                    f"p={confidence_scores.get('position', 0)})"
                                )

                elif signal == "SELL" and ALLOW_SHORTS:
                    if _entry_lockout or _eod_lockout:
                        outcome = "BLOCKED_LOCKOUT"
                        if _entry_lockout and not _eod_lockout:
                            logger.info(
                                f"  {symbol} | SHORT blocked — entry lockout "
                                f"(T-{ENTRY_LOCKOUT_MINUTES} min)"
                            )
                        else:
                            logger.info(f"  {symbol} | SHORT blocked — EOD lockout")
                    elif loss_lockout:
                        outcome = "BLOCKED_DAILY_LOSS"
                        logger.warning(
                            f"  {symbol} | SHORT blocked — daily balance-loss lockout "
                            f"(${starting_working_balance - working_balance:,.2f} >= "
                            f"${MAX_DAILY_BALANCE_LOSS_DOLLARS:,.2f})"
                        )
                    elif live_pdt_entry_blocked_reason():
                        outcome = "BLOCKED_PDT"
                        logger.warning(
                            f"  {symbol} | SHORT blocked — PDT guard "
                            f"({live_pdt_entry_blocked_reason()})"
                        )
                    elif symbol_t2_cooldown_active(symbol):
                        outcome = "BLOCKED_T2"
                        until = symbol_t2_cooldown_until(symbol)
                        logger.warning(
                            f"  {symbol} | SHORT blocked — T+{SYMBOL_T2_COOLDOWN_TRADING_DAYS} "
                            f"cooldown (eligible {until})"
                        )
                    elif not alpaca_symbol_shortable(symbol):
                        outcome = "BLOCKED_NOT_SHORTABLE"
                        log_short_blocked_not_shortable(symbol)
                    else:
                        notional, confidence_scores = entry_notional_for_signal(
                            bars, working_balance, starting_working_balance,
                            symbol, exposure_cap,
                        )
                        ok_live, _why = entry_live_price_verify(symbol, entry_price)
                        if not ok_live:
                            outcome = "BLOCKED_LIVE_VERIFY"
                        elif notional <= 0:
                            outcome = "BLOCKED_CAP"
                            logger.info(
                                f"  {symbol} | SHORT skipped — no deploy room "
                                f"(confidence={confidence_scores.get('confidence', 0)})"
                            )
                        else:
                            order_id = submit_bracket_order(
                                symbol, notional, "sell", entry_price, working_balance,
                            )
                            outcome = "SHORT_ENTERED" if order_id else "BLOCKED_CAP"
                            if order_id:
                                logger.info(
                                    f"  {symbol} | SHORT ${notional:,.2f} "
                                    f"conf={confidence_scores.get('confidence', 0)} "
                                    f"(t={confidence_scores.get('trend', 0)} "
                                    f"v={confidence_scores.get('volatility', 0)} "
                                    f"p={confidence_scores.get('position', 0)})"
                                )

                elif signal == "SELL":
                    outcome = "SKIPPED_FLAT"

                if len(bars) >= BARS_NEEDED:
                    if should_log_scan_line(
                        symbol, bar_ts, signal, outcome, position,
                        ef_val, es_val, ri_val,
                    ):
                        logger.info(
                            f"  {symbol} | EMA{EMA_FAST}={ef_val:.4f} "
                            f"EMA{EMA_SLOW}={es_val:.4f} RSI={ri_val:.1f} | "
                            f"signal={signal} | outcome={outcome} | "
                            f"position={position:.0f} shares | bar={bar_ts}"
                        )
                    else:
                        pulse_heartbeat()

                # Log the signal row with its outcome status
                log_signal(
                    symbol       = symbol,
                    signal       = signal,
                    ema_fast     = ef_val,
                    ema_slow     = es_val,
                    rsi          = ri_val,
                    position_qty = position,
                    equity       = equity,
                    status       = outcome,
                    bar_ts       = bar_ts,
                    vwap         = vwap_val,
                    below_vwap   = below_vwap,
                )

                # Dashboard signal dict
                signals[symbol] = {
                    "signal":   signal,
                    "weight": symbol_weight(symbol),
                    "trade_enabled": is_tradeable_alpaca(symbol),
                    "trade_alpaca": is_tradeable_alpaca(symbol),
                    "ema_fast": round(ef_val, 4) if ef_val is not None else None,
                    "ema_slow": round(es_val, 4) if es_val is not None else None,
                    "rsi":      round(ri_val, 2) if ri_val is not None else None,
                    "price":    round(float(bars["close"].iloc[-1]), 4),
                    "crossed_up": crossed_up,
                    "bars_since_cross_up": bars_since_cross_up,
                    "bars_since_cross_down": bars_since_cross_down,
                    "ema_gap": round(ema_gap, 4) if ema_gap is not None else None,
                    "ema_gap_pct": round(ema_gap_pct, 2) if ema_gap_pct is not None else None,
                    "price_minus_ema20": round(px_minus_ema20, 4) if px_minus_ema20 is not None else None,
                    "price_minus_ema50": round(px_minus_ema50, 4) if px_minus_ema50 is not None else None,
                    "ema_above": ema_above,
                    "price_above_emas": price_above_emas,
                    "rsi_buy_ok": rsi_buy_ok,
                    "crossed_down": crossed_down,
                    "ema_below": ema_below,
                    "price_below_emas": price_below_emas,
                    "rsi_short_ok": rsi_short_ok,
                    "vwap": round(vwap_val, 4) if vwap_val is not None else None,
                    "below_vwap": below_vwap,
                    "short_requires_vwap": SHORT_REQUIRES_VWAP,
                    "allow_shorts": ALLOW_SHORTS,
                    "confidence": confidence_scores.get("confidence"),
                    "confidence_trend": confidence_scores.get("trend"),
                    "confidence_volatility": confidence_scores.get("volatility"),
                    "confidence_position": confidence_scores.get("position"),
                    "entry_notional": round(notional, 2) if notional else None,
                    "position": int(position),
                    "position_side": (
                        "long" if position > 0 else "short" if position < 0 else "flat"
                    ),
                    "outcome":  outcome,
                    "t2_cooldown_until": (
                        symbol_t2_cooldown_until(symbol).isoformat()
                        if symbol_t2_cooldown_active(symbol)
                        else None
                    ),
                }

            # v2.11.7 — reconcile any SUBMITTED/PARTIAL orders before
            # publishing the dashboard, so the activity log reflects
            # the freshest possible status.
            reconcile_pending_orders()

            # Fetch positions for dashboard + tripwire
            positions_raw = []
            try:
                positions_raw = api.list_positions()
            except APIError as exc:
                logger.warning(f"Dashboard: could not fetch positions — {exc}")

            manage_position_profit_bank(positions_raw, equity)

            manage_stale_position_exits(positions_raw, equity)

            manage_position_profit_ratchets(positions_raw)

            ensure_position_exit_protection(positions_raw)

            check_for_unexpected_shorts(positions_raw)

            write_dashboard_data(equity, signals, positions_raw)

            # Graceful exit — q + Enter typed by operator
            if _graceful_exit:
                logger.info("Graceful exit requested — stopping without unwinding positions.")
                equity = get_equity()
                alert_shutdown(SYMBOLS, equity, settings, trading_env=TRADING_ENV)
                logger.info(get_summary())
                break

            if _unwind_requested:
                logger.info("Unwind requested — closing all positions before exit.")
                unwind_all_positions()
                logger.info(get_summary())
                break

            _sleep_loop(LOOP_SLEEP_SEC, ratchet_poll=True)

    except KeyboardInterrupt:
        logger.info("Ctrl+C requested — stopping without unwinding positions.")
        alert_shutdown(SYMBOLS, get_equity(), settings, trading_env=TRADING_ENV)
        logger.info(get_summary())

    except Exception as exc:
        logger.error(f"Unhandled exception in trading loop: {exc}")
        alert_error(f"Unhandled exception: {exc}", exc, settings)
        raise


# ── Graceful exit flag ───────────────────────────────────────────────────────
_graceful_exit = False
_unwind_requested = False


def _watch_for_quit() -> None:
    """Background thread — waits for operator commands."""
    global _graceful_exit, _unwind_requested
    print("  [Trader] Type q or quit + Enter to stop (positions kept open).")
    print("  [Trader] Type unwind + Enter for emergency close-all.")
    print("  [Trader] Ctrl+C stops the program without unwinding positions.")
    while True:
        try:
            cmd = input()
            normalized = cmd.strip().lower()
            if normalized in ("q", "quit"):
                _graceful_exit = True
                print("  [Trader] Quit requested — finishing current scan then stopping.")
                break
            if normalized == "unwind":
                _unwind_requested = True
                print("  [Trader] Unwind requested — finishing current step then closing positions.")
                break
        except EOFError:
            break


if __name__ == "__main__":
    t = threading.Thread(target=_watch_for_quit, daemon=True)
    t.start()
    run()
