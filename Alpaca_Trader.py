"""
===============================================================
Program: Strategy Trader
Version: 2.13.0
Date: 2026-05-18
Author: Ken + Claude AI
Description:
    Multi-symbol live/paper trading engine using Alpaca Markets for
    order execution and Charles Schwab for SIP-quality market data.
    Symbols are configured via SYMBOLS and can be changed at any time
    without altering strategy logic.

    Uses config_loader for secure settings + redacting logger.
    Uses email_alerter for trade notifications.
    Uses trade_logger for persistent CSV + SQLite order history.
    Uses schwab_data for SIP-quality 5-minute bar data.
    Uses boto3 to publish data.json to S3 for the live dashboard.

    Strategy:
    - 20/50 EMA crossover signal on 5-minute bars (Schwab SIP data)
    - RSI(14) confirmation filter:
      BUY requires 50 < RSI < 70 and close above both EMAs.
      SELL requires 30 < RSI < 50 and close below both EMAs.
      Signals are evaluated only on completed Schwab bars.
    - Position sizing: POSITION_SIZE_PCT of available equity per trade
    - Stop-loss: STOP_LOSS_PCT below/above entry
    - Take-profit: TAKE_PROFIT_R_MULT x the risk (R-multiple)
    - Runs a continuous loop; sleeps between bar checks
    - Long-only (v2.11.6+). Shorts cannot be created by any code path.
    - EOD flatten at next_close - 10min (v2.11.7+). Trader exits.
    - SOD reconcile at startup (v2.11.7+). Clean state every morning.

    Risk controls:
    - MAX_TOTAL_EXPOSURE_PCT (40%): total deployed notional across all
      open positions is capped at 40% of equity. At POSITION_SIZE_PCT
      = 0.20 this allows at most 2 simultaneous positions.
    - EOD lockout (v2.11.7): no new entries within 10 minutes of close.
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
import sys
import threading
import time
from datetime import datetime, timezone, timedelta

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

from config_loader import load_settings, get_broker_config, get_logger
from config_loader import __version__ as CONFIG_LOADER_VERSION
from email_alerter import alert_buy, alert_sell, alert_error, alert_startup, alert_shutdown
from email_alerter import __version__ as EMAIL_ALERTER_VERSION
from trade_logger import (
    init_db, log_order, log_close, log_signal, get_summary,
    update_order_status, get_pending_orders, get_recent_activity,
)
from trade_logger import __version__ as TRADE_LOGGER_VERSION
from schwab_data import build_schwab_client, get_bars_schwab, check_token_age
from schwab_data import __version__ as SCHWAB_DATA_VERSION

# ===============================================================
# VERSION
# ===============================================================
VERSION = "2.13.9"

# ===============================================================
# LOGGER & CONFIG
# ===============================================================
logger     = get_logger("strategy_trader")
settings   = load_settings()
broker_cfg = get_broker_config(settings)

api = REST(
    broker_cfg["api_key"],
    broker_cfg["secret_key"],
    broker_cfg["base_url"],
)

# Schwab client — used for bar data only (SIP consolidated feed).
schwab_client = build_schwab_client(settings)

# ===============================================================
# STRATEGY PARAMETERS
# ===============================================================
SYMBOLS = ["CCCC", "HPP", "MARA", "HCWB", "AGPU", "CHGG", "ZIP", "CDXS", "BW", "BLZE"]
POSITION_SIZE_PCT  = 0.20
STOP_LOSS_PCT      = 0.02
TAKE_PROFIT_R_MULT = 2.0
EMA_FAST           = 20
EMA_SLOW           = 50
RSI_PERIOD         = 14
RSI_MOMENTUM       = 50
RSI_OVERBOUGHT     = 70
RSI_OVERSOLD       = 30
BARS_NEEDED        = max(EMA_SLOW + 5, RSI_PERIOD + 5)
LOOP_SLEEP_SEC     = 60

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

# ===============================================================
# FRAMEWORK SIZING (v2.12.0)
# ===============================================================
# SIMULATED_EQUITY is the synthetic account size the strategy is
# sized against, regardless of the actual Alpaca account balance.
#
# Paper accounts open at $100,000 by default. This system is designed
# to prove out a $1,000 live account budget — so position sizing,
# stop distance, and the exposure cap must all compute against
# SIMULATED_EQUITY + realized + unrealized, NOT against the raw
# Alpaca equity number.
#
# When promoting to a live $1,000 account, SIMULATED_EQUITY can stay
# at 1000.00 (still matches the actual account) OR be raised to
# whatever the live account balance is — at that point real and
# simulated balances converge.
#
# DO NOT REMOVE THIS CONSTANT. It is the contract between the
# strategy's design intent and the broker's actual equity number.
SIMULATED_EQUITY = 1000.00
ALPACA_STRATEGY_OFFSET = 99003.85

# ===============================================================
# EOD / SOD LIFECYCLE (v2.11.7)
# ===============================================================
# Number of minutes before market close to trigger EOD flatten.
# At T-10min: lockout new entries, cancel all working orders, close
# all positions via api.close_position (server-side sized).
EOD_LOCKOUT_MINUTES = 10

# Seconds to wait after the market clock flips closed before running
# the post-close audit. Gives Alpaca time to settle any in-flight
# fills, cancellations, and bracket-child terminations.
POST_CLOSE_GRACE_SEC = 60

# Module-level state — see eod_flatten / post_close_audit / sod_reconcile
_eod_lockout = False   # blocks submit_bracket_order when True
_eod_done    = False   # flatten ran successfully (don't re-run)
_audit_done  = False   # post-close audit ran (don't re-run)

# ===============================================================
# DASHBOARD CONFIG
# ===============================================================
DASHBOARD_S3_BUCKET = "sweetstrategytrader.com"
DASHBOARD_S3_KEY    = "data.json"

# Number of activity-log rows to include in data.json. Dashboard
# renders the most recent rows; oldest are dropped from the publish.
ACTIVITY_LOG_LIMIT  = 50

# ===============================================================
# PULSE-MODE LOGGING (v2.12.3)
# ===============================================================
PULSE_MODE_ENABLED = True
PULSE_EMA_DELTA_THRESHOLD = 0.002   # 0.2% relative EMA move
PULSE_RSI_DELTA_THRESHOLD = 2.0     # RSI points
_scan_log_state: dict = {}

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


def compute_signal(bars: pd.DataFrame) -> str:
    """Return BUY / SELL / HOLD based on completed-bar EMA + RSI confirmation."""
    if len(bars) < BARS_NEEDED:
        return "HOLD"
    close      = bars["close"]
    ema_f      = ema(close, EMA_FAST)
    ema_s      = ema(close, EMA_SLOW)
    rsi_v      = rsi(close)
    f0, f1     = ema_f.iloc[-1], ema_f.iloc[-2]
    s0, s1     = ema_s.iloc[-1], ema_s.iloc[-2]
    rsi_now    = rsi_v.iloc[-1]
    close_now  = close.iloc[-1]
    crossed_up = (f1 <= s1) and (f0 > s0)
    crossed_dn = (f1 >= s1) and (f0 < s0)
    long_confirmed = (
        crossed_up
        and close_now > f0
        and close_now > s0
        and RSI_MOMENTUM < rsi_now < RSI_OVERBOUGHT
    )
    sell_confirmed = (
        crossed_dn
        and close_now < f0
        and close_now < s0
        and RSI_OVERSOLD < rsi_now < RSI_MOMENTUM
    )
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
    """Return True when scan state changed enough to print a full line."""
    if not PULSE_MODE_ENABLED:
        return True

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
    """Emit a compact liveness pulse without adding log-file noise."""
    if PULSE_MODE_ENABLED:
        sys.stdout.write(".")
        sys.stdout.flush()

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
) -> bool:
    """
    Final pre-broker capital circuit breaker.

    Blocks oversized orders even if a future bug passes raw Alpaca equity
    into sizing. This guard is intentionally absolute-dollar based because
    the strategy is validating a $1,000 framework while the Alpaca paper
    account may expose ~$100k margin buying power.
    """
    if side.lower() != "buy":
        return True

    if requested_notional > MAX_ORDER_NOTIONAL_DOLLARS:
        msg = (
            f"CAPITAL GUARD BLOCKED {symbol}: requested notional "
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
    Return the strategy working balance for sizing and exposure.

    Formula
    -------
    Alpaca account equity - ALPACA_STRATEGY_OFFSET

    Alpaca remains the record of truth for account equity, fills, and
    positions. The offset removes the paper account's excess margin
    padding so the strategy behaves like a $1,000 live framework.

    This is the single authoritative number the trader uses for:
      • position sizing (calc_notional)
      • exposure cap (40% of working balance)

    Never used for: Alpaca-health checks, raw equity logging, or
    anything that needs the actual broker balance.

    v2.12.6 — changed from historical-fill reconstruction to direct
    Alpaca equity offset model.
    """
    return round(get_equity() - ALPACA_STRATEGY_OFFSET, 2)


def daily_loss_lockout_active(starting_working_balance: float, current_working_balance: float) -> bool:
    """Return True when daily balance loss exceeds the configured lockout."""
    return (starting_working_balance - current_working_balance) >= MAX_DAILY_BALANCE_LOSS_DOLLARS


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
    if _eod_lockout:
        logger.info(f"  {symbol} | {side.upper()} blocked — EOD lockout active")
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
        if not capital_guard_allows_order(symbol, side, notional, order_value):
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
        logger.error(f"Order submission failed for {symbol}: {exc}")
        alert_error(f"Order submission failed for {symbol}: {exc}", exc, settings)
        return None


def close_position(symbol: str) -> None:
    """Close an open position for symbol via Alpaca market order."""
    try:
        api.close_position(symbol)
        logger.info(f"Closed position: {symbol}")
    except APIError as exc:
        logger.warning(f"Could not close position for {symbol}: {exc}")


def close_long_position(symbol: str, last_price: float, equity: float,
                        reason: str = "CLOSED_SIGNAL") -> None:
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
        return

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
    except APIError as exc:
        if "insufficient qty available" in str(exc).lower():
            logger.warning(
                f"Close skipped for {symbol}: Alpaca reports no available qty "
                f"(requested local position {qty_to_close}). Position was likely "
                "already closed or reserved by bracket orders."
            )
            return
        logger.warning(f"Could not close long position for {symbol}: {exc}")
        alert_error(f"close_long_position failed for {symbol}: {exc}", exc, settings)


def check_for_unexpected_shorts(positions: list) -> None:
    """Tripwire monitor for the long-only invariant (v2.11.6)."""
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
    alert_shutdown(SYMBOLS, equity, settings)

# ===============================================================
# v2.11.7 — EOD / SOD LIFECYCLE
# ===============================================================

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
    Sets _audit_done = True. Caller is expected to break out of the
    main loop after this returns (trader exits, operator powers down).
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

        new_status = _alpaca_status_to_terminal(o.status)
        if new_status != row.get("status"):
            try:
                update_order_status(oid, new_status)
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

# Paper Week 2 reset — first fill timestamp that should count toward
# cumulative realized P&L. Update both values if a new reset is performed.
#
# RESET_DATE_ET is ET date in YYYY-MM-DD. Still used by get_realized_pl_today
# (date-based "today" window is correct).
#
# RESET_TIMESTAMP_ET is ET timestamp in "YYYY-MM-DDTHH:MM:SS" (no offset).
# Used by get_realized_pl_since_reset to exclude any fill before this
# instant. v2.11.9 fix: previously the cutoff was midnight ET on the
# RESET date, which let pre-cutoff fills from prior trader versions leak
# into the cumulative number ($377.55 instead of $1.50).
RESET_DATE_ET      = "2026-05-14"
RESET_TIMESTAMP_ET = "2026-05-14T12:58:09"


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
    """Return today's realized P&L (ET date) from Alpaca FILL activities."""
    today_et = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=-4))  # EDT; for EST swap to -5
    ).strftime("%Y-%m-%d")
    return get_realized_pl_from_alpaca(today_et)


def get_realized_pl_since_reset() -> float:
    """
    Return cumulative realized P&L since RESET_TIMESTAMP_ET.

    v2.11.9 — now uses the timestamp cutoff (precise to the second),
    not the date cutoff. Excludes any fill before RESET_TIMESTAMP_ET
    even if it happened earlier the same calendar day.
    """
    after_utc_iso = _et_timestamp_to_utc_iso(RESET_TIMESTAMP_ET)
    return get_realized_pl_from_alpaca_after_ts(after_utc_iso)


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


def get_recent_alpaca_fills(limit: int = ACTIVITY_LOG_LIMIT) -> list[dict]:
    """
    Return recent Alpaca FILL activities for the dashboard activity log.

    Alpaca is the record of truth for fills, including bracket stop/limit
    exits and manual/order-management actions that are not always present in
    the local trades.db activity merge.
    """
    try:
        activities = api.get_activities(
            activity_types='FILL',
            after=_et_timestamp_to_utc_iso(RESET_TIMESTAMP_ET),
        )
    except APIError as exc:
        logger.warning(f"Dashboard: could not fetch Alpaca fill activity — {exc}")
        return []
    except Exception as exc:
        logger.warning(f"Dashboard: unexpected Alpaca fill activity error — {exc}")
        return []

    rows = []
    for a in activities:
        symbol = getattr(a, "symbol", "")
        side = str(getattr(a, "side", "") or "").lower()
        qty = float(getattr(a, "qty", 0) or 0)
        price = float(getattr(a, "price", 0) or 0)
        amount = qty * price
        if side == "buy":
            amount = -amount

        rows.append({
            "timestamp_utc": _activity_timestamp_utc(a),
            "symbol": symbol,
            "event": side.upper() if side else "FILL",
            "status": "FILLED",
            "qty": int(qty) if qty.is_integer() else qty,
            "price": round(price, 4),
            "amount": round(amount, 2),
            "detail": f"{side.upper()} {qty:g}x @ ${price:.4f}" if side else f"FILL {qty:g}x @ ${price:.4f}",
        })

    rows.sort(key=lambda x: x["timestamp_utc"], reverse=True)
    return rows[:limit]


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
        long_mv   = float(getattr(acct_raw, 'long_market_value', 0) or 0)
        exposure  = (long_mv / equity * 100) if equity > 0 else 0.0

        acct_block = {
            "equity":       round(equity, 2),
            "buying_power": round(bp, 2),
            "exposure_pct": round(exposure, 2),
            "exposure_cap": MAX_TOTAL_EXPOSURE_PCT * 100,
            # v2.11.8: realized P&L pulled directly from Alpaca FILL
            # activities. realized_pl_today resets at ET midnight;
            # realized_pl_since_reset is cumulative since RESET_TIMESTAMP_ET.
            # The dashboard reads both to show today + cumulative without
            # needing a hardcoded backfill table.
            # v2.11.9: cutoff is now a TIMESTAMP, not a date. reset_timestamp
            # added to payload so the dashboard can show the exact cutoff.
            "realized_pl_today":       get_realized_pl_today(),
            "realized_pl_since_reset": get_realized_pl_since_reset(),
            "reset_date":              RESET_DATE_ET,
            "reset_timestamp":         RESET_TIMESTAMP_ET,
            # v2.12.0 — surface SIMULATED_EQUITY and working balance so
            # the dashboard can render them directly instead of trying
            # to compute its own (and getting it wrong, as on 15 May).
            "simulated_equity":        SIMULATED_EQUITY,
            "alpaca_strategy_offset":  ALPACA_STRATEGY_OFFSET,
            "working_balance":         get_working_balance(),
            "max_order_notional":      MAX_ORDER_NOTIONAL_DOLLARS,
            "max_deployed_notional":   MAX_DEPLOYED_NOTIONAL_DOLLARS,
            "max_daily_balance_loss":  MAX_DAILY_BALANCE_LOSS_DOLLARS,
            # Risk budget surfaced so dashboard doesn't need a constant.
            # Kept as 1000.00 for backward compatibility — equivalent to
            # SIMULATED_EQUITY today.
            "risk_budget":             SIMULATED_EQUITY,
        }

        # Positions block
        pos_block = []
        for p in positions:
            pos_block.append({
                "symbol":        p.symbol,
                "side":          p.side,
                "qty":           int(float(p.qty)),
                "entry_price":   round(float(p.avg_entry_price), 4),
                "current_price": round(float(p.current_price), 4),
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

        # v2.11.7 — EOD state
        eod_block = {
            "lockout":      _eod_lockout,
            "flatten_done": _eod_done,
            "audit_done":   _audit_done,
        }

        payload = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "version":      VERSION,
            "module_versions": {
                "Alpaca_Trader":  VERSION,
                "config_loader":  CONFIG_LOADER_VERSION,
                "email_alerter":  EMAIL_ALERTER_VERSION,
                "trade_logger":   TRADE_LOGGER_VERSION,
                "schwab_data":    SCHWAB_DATA_VERSION,
            },
            "account":      acct_block,
            "positions":    pos_block,
            "signals":      signals,
            "activity_log": activity,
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
        logger.info(f"Dashboard: data.json uploaded ({len(activity)} activity rows)")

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
    2. check_token_age() — Schwab token warning.
    3. init_db() — create SQLite tables.
    4. sod_reconcile() — verify clean state before opening session.
    5. get_equity() — opening equity for the day.
    6. alert_startup() — STARTUP email.

    Loop behaviour (every LOOP_SLEEP_SEC seconds)
    ----------------------------------------------
    - If market closed:
        - If _eod_done and not _audit_done: sleep grace, run audit, exit.
        - Else: polled sleep, continue.
    - If market open and seconds_to_close <= EOD_LOCKOUT_MINUTES*60
      and not _eod_done: run eod_flatten, fall through (loop continues
      until is_open flips, then audit runs).
    - Otherwise: fetch equity, scan symbols, log signals + outcomes,
      submit brackets, run reconcile_pending_orders, publish dashboard.

    Shutdown paths
    --------------
    1. Normal EOD: flatten → close → audit → alert_shutdown → exit.
    2. Operator q+Enter: graceful exit, positions kept open (unusual,
       since EOD flatten should have already cleared them).
    3. Operator Ctrl+C: graceful exit, positions kept open.
    4. Operator unwind + Enter: unwind_all_positions (emergency stop).
    5. Unhandled exception: alert_error + re-raise.
    """
    global _eod_lockout, _eod_done, _audit_done

    logger.info("=" * 55)
    logger.info(f"Strategy Trader v{VERSION} starting up.")
    logger.info(f"  Module versions      :")
    logger.info(f"    Alpaca_Trader.py   : v{VERSION}")
    logger.info(f"    config_loader.py   : v{CONFIG_LOADER_VERSION}")
    logger.info(f"    email_alerter.py   : v{EMAIL_ALERTER_VERSION}")
    logger.info(f"    trade_logger.py    : v{TRADE_LOGGER_VERSION}")
    logger.info(f"    schwab_data.py     : v{SCHWAB_DATA_VERSION}")
    logger.info(f"  Symbols              : {SYMBOLS}")
    logger.info(f"  SIMULATED_EQUITY     : ${SIMULATED_EQUITY:,.2f}  (framework sizing input)")
    logger.info(f"  Strategy offset      : Alpaca equity - ${ALPACA_STRATEGY_OFFSET:,.2f}")
    logger.info(f"  Position size        : {POSITION_SIZE_PCT * 100:.0f}% of working balance per trade")
    logger.info(f"  Max exposure         : {MAX_TOTAL_EXPOSURE_PCT * 100:.0f}% of working balance total")
    logger.info(f"  Capital guard        : max order ${MAX_ORDER_NOTIONAL_DOLLARS:,.2f}, max deployed ${MAX_DEPLOYED_NOTIONAL_DOLLARS:,.2f}")
    logger.info(f"  Daily loss lockout   : ${MAX_DAILY_BALANCE_LOSS_DOLLARS:,.2f} working-balance loss")
    logger.info(f"  Stop loss            : {STOP_LOSS_PCT * 100:.1f}%")
    logger.info(f"  Take-profit          : {TAKE_PROFIT_R_MULT}R")
    logger.info(f"  EMA periods          : {EMA_FAST}/{EMA_SLOW}")
    logger.info(f"  RSI period           : {RSI_PERIOD}")
    logger.info(f"  RSI confirmation     : BUY {RSI_MOMENTUM}-{RSI_OVERBOUGHT}, SELL {RSI_OVERSOLD}-{RSI_MOMENTUM}")
    logger.info(f"  Bar data             : Schwab SIP (via schwab-py)")
    logger.info(f"  Order execution      : Alpaca Markets")
    logger.info(f"  EOD lockout          : T-{EOD_LOCKOUT_MINUTES}min")
    logger.info(f"  Post-close grace     : {POST_CLOSE_GRACE_SEC}s")
    logger.info(f"  Dashboard S3         : s3://{DASHBOARD_S3_BUCKET}/{DASHBOARD_S3_KEY}")
    logger.info("=" * 55)

    check_token_age(settings)
    init_db()

    # v2.11.7 — SOD reconcile BEFORE alert_startup so the email
    # reflects clean state if reconcile force-closed anything.
    sod_reconcile()

    equity = get_equity()
    starting_working_balance = get_working_balance()
    logger.info(f"  Starting work balance: ${starting_working_balance:,.2f}")
    alert_startup(SYMBOLS, equity, settings)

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
                for _ in range(LOOP_SLEEP_SEC):
                    if _graceful_exit or _unwind_requested:
                        break
                    time.sleep(1)
                if _unwind_requested:
                    unwind_all_positions()
                    logger.info(get_summary())
                    break
                if _graceful_exit:
                    logger.info("Graceful exit during market-clock retry sleep.")
                    alert_shutdown(SYMBOLS, get_equity(), settings)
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

                    logger.info("EOD lifecycle complete. Trader exiting.")
                    alert_shutdown(SYMBOLS, get_equity(), settings)
                    logger.info(get_summary())
                    break

                logger.info(f"[{now}] Market closed. Sleeping {LOOP_SLEEP_SEC}s...")
                for _ in range(LOOP_SLEEP_SEC):
                    if _graceful_exit or _unwind_requested:
                        break
                    time.sleep(1)
                if _unwind_requested:
                    unwind_all_positions()
                    logger.info(get_summary())
                    break
                if _graceful_exit:
                    logger.info("Graceful exit during market-closed sleep.")
                    alert_shutdown(SYMBOLS, get_equity(), settings)
                    break
                continue

            # ── MARKET OPEN BRANCH ───────────────────────────────────

            # v2.11.7 — EOD trigger check. If within EOD_LOCKOUT_MINUTES
            # of close and flatten hasn't run yet, run it now. Fall
            # through; loop continues until is_open flips, then audit.
            secs_left = seconds_to_close()
            if (secs_left is not None
                    and secs_left <= EOD_LOCKOUT_MINUTES * 60
                    and not _eod_done):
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
                # Continue to top of loop; market will close shortly and
                # the closed branch will run audit + exit.
                for _ in range(LOOP_SLEEP_SEC):
                    if _graceful_exit or _unwind_requested:
                        break
                    time.sleep(1)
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

            logger.info(
                f"[{now}] v{VERSION} Market open | "
                f"WorkingBal: ${working_balance:,.2f} | "
                f"Deployed: ${total_exposure:,.2f} ({exposure_pct*100:.1f}%) | "
                f"Cap: ${exposure_cap:,.2f} ({MAX_TOTAL_EXPOSURE_PCT*100:.0f}%) | "
                f"AlpacaEq: ${equity:,.2f} | "
                f"EOD: {'LOCKED' if _eod_lockout else 'open'} | "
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
                bars     = get_bars_schwab(schwab_client, symbol)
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
                    }
                    continue

                signal   = compute_signal(bars)
                position = get_position(symbol)

                # Compute indicator values for logging
                ef_val = es_val = ri_val = None
                crossed_up = ema_above = price_above_emas = rsi_buy_ok = False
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
                    ema_above = bool(_ef.iloc[-1] > _es.iloc[-1])
                    price_above_emas = bool(close_now > _ef.iloc[-1] and close_now > _es.iloc[-1])
                    rsi_buy_ok = bool(RSI_MOMENTUM < _ri.iloc[-1] < RSI_OVERBOUGHT)

                # ---- Entry/exit logic (v2.11.7) ------------------------
                # Returns the outcome string for log_signal status.
                outcome = "HOLD"

                if signal == "BUY" and position == 0:
                    # Lockout check first
                    if _eod_lockout:
                        outcome = "BLOCKED_LOCKOUT"
                        logger.info(f"  {symbol} | BUY blocked — EOD lockout")
                    elif loss_lockout:
                        outcome = "BLOCKED_DAILY_LOSS"
                        logger.warning(
                            f"  {symbol} | BUY blocked — daily balance-loss lockout "
                            f"(${starting_working_balance - working_balance:,.2f} >= "
                            f"${MAX_DAILY_BALANCE_LOSS_DOLLARS:,.2f})"
                        )
                    else:
                        live_exposure = get_total_exposure()
                        if live_exposure >= exposure_cap:
                            outcome = "BLOCKED_CAP"
                            logger.info(
                                f"  {symbol} | BUY skipped — exposure cap "
                                f"(${live_exposure:,.2f} >= ${exposure_cap:,.2f})"
                            )
                        else:
                            entry_price = float(bars["close"].iloc[-1])
                            # v2.12.0 — size off working balance, not equity.
                            notional    = calc_notional(working_balance)
                            order_id    = submit_bracket_order(
                                symbol, notional, "buy", entry_price, working_balance
                            )
                            outcome = "ENTERED" if order_id else "BLOCKED_CAP"

                elif signal == "BUY" and position > 0:
                    outcome = "SKIPPED_ALREADY_LONG"

                elif signal == "SELL" and position > 0:
                    # Signal-flip close is permitted during EOD lockout —
                    # it reduces risk, cannot open new exposure.
                    last_price = float(bars["close"].iloc[-1])
                    close_long_position(symbol, last_price, equity,
                                        reason="CLOSED_SIGNAL")
                    outcome = "EXITED"

                elif signal == "SELL" and position == 0:
                    outcome = "SKIPPED_FLAT"
                    logger.info(
                        f"  {symbol} | SELL signal on flat — no action (long-only)"
                    )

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
                )

                # Dashboard signal dict
                signals[symbol] = {
                    "signal":   signal,
                    "ema_fast": round(ef_val, 4) if ef_val is not None else None,
                    "ema_slow": round(es_val, 4) if es_val is not None else None,
                    "rsi":      round(ri_val, 2) if ri_val is not None else None,
                    "price":    round(float(bars["close"].iloc[-1]), 4),
                    "crossed_up": crossed_up,
                    "ema_above": ema_above,
                    "price_above_emas": price_above_emas,
                    "rsi_buy_ok": rsi_buy_ok,
                    "position": int(position),
                    "outcome":  outcome,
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

            check_for_unexpected_shorts(positions_raw)

            write_dashboard_data(equity, signals, positions_raw)

            # Graceful exit — q + Enter typed by operator
            if _graceful_exit:
                logger.info("Graceful exit requested — stopping without unwinding positions.")
                equity = get_equity()
                alert_shutdown(SYMBOLS, equity, settings)
                logger.info(get_summary())
                break

            if _unwind_requested:
                logger.info("Unwind requested — closing all positions before exit.")
                unwind_all_positions()
                logger.info(get_summary())
                break

            # 1-second polled sleep (v2.11.6)
            for _ in range(LOOP_SLEEP_SEC):
                if _graceful_exit or _unwind_requested:
                    break
                time.sleep(1)

    except KeyboardInterrupt:
        logger.info("Ctrl+C requested — stopping without unwinding positions.")
        alert_shutdown(SYMBOLS, get_equity(), settings)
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
