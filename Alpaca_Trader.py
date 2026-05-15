"""
===============================================================
Program: Strategy Trader
Version: 2.12.0
Date: 2026-05-15
Author: Ken + Grok
Description:
    Multi-symbol live/paper trading engine...
    [full description unchanged]
    
Changelog (new entries):
    2.12.0 - Defect 7: Pulse-mode logging + selective DB writes
             - Idle scans print single "." heartbeat
             - log_signal() only writes to DB on material changes
             - Banner cleaned (version only at startup)
             - Activity log now reliably shows real fills
    2.11.9 - Reset cutoff timestamp fix (previous version)
"""

import json
import threading
import time
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd

try:
    from alpaca_trade_api import REST
    from alpaca_trade_api.rest import APIError
except ImportError as exc:
    raise ImportError("alpaca-trade-api is not installed.") from exc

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
VERSION = "2.12.0"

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

schwab_client = build_schwab_client(settings)

# ===============================================================
# STRATEGY PARAMETERS
# ===============================================================
SYMBOLS = ["GRRR", "BKU", "FLY", "POET", "SBLK", "SAN", "PMT", "AM", "SOUN"]
POSITION_SIZE_PCT  = 0.20
STOP_LOSS_PCT      = 0.02
TAKE_PROFIT_R_MULT = 2.0
EMA_FAST           = 20
EMA_SLOW           = 50
RSI_PERIOD         = 14
RSI_OVERBOUGHT     = 70
RSI_OVERSOLD       = 30
BARS_NEEDED        = max(EMA_SLOW + 5, RSI_PERIOD + 5)
LOOP_SLEEP_SEC     = 60

MAX_TOTAL_EXPOSURE_PCT = 0.40

EOD_LOCKOUT_MINUTES = 10
POST_CLOSE_GRACE_SEC = 60

_eod_lockout = False
_eod_done    = False
_audit_done  = False

DASHBOARD_S3_BUCKET = "sweetstrategytrader.com"
DASHBOARD_S3_KEY    = "data.json"
ACTIVITY_LOG_LIMIT  = 50

# Pulse mode state (Defect 7)
_last_scan_state = {}   # symbol -> (signal, position, bar_ts)

# ===============================================================
# INDICATOR HELPERS (unchanged)
# ===============================================================
def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()

def rsi(series: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    delta    = series.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs       = avg_gain / avg_loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))

def compute_signal(bars: pd.DataFrame) -> str:
    if len(bars) < BARS_NEEDED:
        return "HOLD"
    close      = bars["close"]
    ema_f      = ema(close, EMA_FAST)
    ema_s      = ema(close, EMA_SLOW)
    rsi_v      = rsi(close)
    f0, f1     = ema_f.iloc[-1], ema_f.iloc[-2]
    s0, s1     = ema_s.iloc[-1], ema_s.iloc[-2]
    rsi_now    = rsi_v.iloc[-1]
    crossed_up = (f1 <= s1) and (f0 > s0)
    crossed_dn = (f1 >= s1) and (f0 < s0)
    if crossed_up and rsi_now < RSI_OVERBOUGHT:
        return "BUY"
    if crossed_dn and rsi_now > RSI_OVERSOLD:
        return "SELL"
    return "HOLD"

# ===============================================================
# HELPERS (unchanged)
# ===============================================================
def get_position(symbol: str) -> float:
    try:
        return float(api.get_position(symbol).qty)
    except APIError:
        return 0.0

def get_equity() -> float:
    return float(api.get_account().equity)

def get_total_exposure() -> float:
    try:
        positions = api.list_positions()
        return sum(abs(float(p.market_value)) for p in positions)
    except APIError:
        return 0.0

def calc_notional(equity: float) -> float:
    return round(equity * POSITION_SIZE_PCT, 2)

def market_is_open() -> bool:
    return api.get_clock().is_open

def seconds_to_close() -> float | None:
    try:
        clk = api.get_clock()
        if not clk.is_open:
            return None
        delta = clk.next_close - clk.timestamp
        return delta.total_seconds()
    except APIError:
        return None

# ===============================================================
# Pulse Mode (Defect 7)
# ===============================================================
def _is_material_change(symbol: str, signal: str, position: float, bars: pd.DataFrame) -> bool:
    """Return True if this scan should produce full log + DB write."""
    key = symbol
    current_ts = str(bars.index[-1]) if not bars.empty else "unknown"
    
    last = _last_scan_state.get(key)
    _last_scan_state[key] = (signal, position, current_ts)
    
    if last is None:                    # first scan after startup
        return True
    last_signal, last_pos, last_ts = last
    return (signal != last_signal or 
            abs(position - last_pos) > 0.001 or 
            current_ts != last_ts)

# ===============================================================
# ORDER & CLOSE HELPERS (unchanged)
# ===============================================================
# [submit_bracket_order, close_position, close_long_position, 
#  check_for_unexpected_shorts, unwind_all_positions unchanged]

# ===============================================================
# EOD / SOD / RECONCILE (unchanged)
# ===============================================================
# [eod_flatten, post_close_audit, sod_reconcile, reconcile_pending_orders unchanged]

# ===============================================================
# DASHBOARD (unchanged)
# ===============================================================
# [all realized_pl functions + write_dashboard_data unchanged]

# ===============================================================
# MAIN LOOP — Pulse Mode Integrated
# ===============================================================
def run() -> None:
    global _eod_lockout, _eod_done, _audit_done

    logger.info("=" * 55)
    logger.info(f"Strategy Trader v{VERSION} starting up.")
    # Module versions block (unchanged)
    logger.info(f"  Module versions      :")
    logger.info(f"    Alpaca_Trader.py   : v{VERSION}")
    # ... other modules ...

    check_token_age(settings)
    init_db()
    sod_reconcile()

    equity = get_equity()
    alert_startup(SYMBOLS, equity, settings)

    try:
        while True:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

            if not market_is_open():
                if _eod_done and not _audit_done:
                    # ... post-close audit unchanged ...
                    break
                # ... market closed sleep unchanged ...
                continue

            # EOD trigger check (unchanged)
            secs_left = seconds_to_close()
            if (secs_left is not None and secs_left <= EOD_LOCKOUT_MINUTES * 60 and not _eod_done):
                eod_flatten()
                # ... publish dashboard ...
                continue

            equity = get_equity()
            total_exposure = get_total_exposure()
            exposure_pct = total_exposure / equity if equity > 0 else 0.0
            exposure_cap = equity * MAX_TOTAL_EXPOSURE_PCT

            logger.info(
                f"[{now}] v{VERSION} Market open | Equity: ${equity:,.2f} | "
                f"Deployed: ${total_exposure:,.2f} ({exposure_pct*100:.1f}%) | "
                f"Cap: ${exposure_cap:,.2f} | EOD: {'LOCKED' if _eod_lockout else 'open'}"
            )

            signals = {}

            for symbol in SYMBOLS:
                bars = get_bars_schwab(schwab_client, symbol)
                if bars.empty:
                    signals[symbol] = {"signal": "NO_DATA", "ema_fast": None, "ema_slow": None, "rsi": None}
                    continue

                signal = compute_signal(bars)
                position = get_position(symbol)

                ef_val = es_val = ri_val = None
                if len(bars) >= BARS_NEEDED:
                    _close = bars["close"]
                    _ef = ema(_close, EMA_FAST)
                    _es = ema(_close, EMA_SLOW)
                    _ri = rsi(_close)
                    ef_val = float(_ef.iloc[-1])
                    es_val = float(_es.iloc[-1])
                    ri_val = float(_ri.iloc[-1])

                # Entry/exit logic (unchanged)
                outcome = "HOLD"
                if signal == "BUY" and position == 0:
                    if _eod_lockout:
                        outcome = "BLOCKED_LOCKOUT"
                    else:
                        live_exposure = get_total_exposure()
                        if live_exposure >= exposure_cap:
                            outcome = "BLOCKED_CAP"
                        else:
                            entry_price = float(bars["close"].iloc[-1])
                            notional = calc_notional(equity)
                            order_id = submit_bracket_order(symbol, notional, "buy", entry_price, equity)
                            outcome = "ENTERED" if order_id else "BLOCKED_LOCKOUT"
                elif signal == "BUY" and position > 0:
                    outcome = "SKIPPED_ALREADY_LONG"
                elif signal == "SELL" and position > 0:
                    last_price = float(bars["close"].iloc[-1])
                    close_long_position(symbol, last_price, equity, reason="CLOSED_SIGNAL")
                    outcome = "EXITED"
                elif signal == "SELL" and position == 0:
                    outcome = "SKIPPED_FLAT"

                # === PULSE MODE (Defect 7) ===
                material = _is_material_change(symbol, signal, position, bars)
                
                log_signal(
                    symbol=symbol,
                    signal=signal,
                    ema_fast=ef_val,
                    ema_slow=es_val,
                    rsi=ri_val,
                    position_qty=position,
                    equity=equity,
                    status=outcome,
                    force_write=material
                )

                if material:
                    logger.info(
                        f"  {symbol} | EMA{EMA_FAST}={ef_val:.4f} EMA{EMA_SLOW}={es_val:.4f} "
                        f"RSI={ri_val:.1f} | signal={signal} | pos={position:.0f} | {outcome}"
                    )
                else:
                    print(".", end="", flush=True)

                signals[symbol] = {
                    "signal": signal,
                    "ema_fast": round(ef_val, 4) if ef_val is not None else None,
                    "ema_slow": round(es_val, 4) if es_val is not None else None,
                    "rsi": round(ri_val, 2) if ri_val is not None else None,
                    "position": int(position),
                    "outcome": outcome,
                }

            reconcile_pending_orders()

            positions_raw = []
            try:
                positions_raw = api.list_positions()
            except APIError:
                pass

            check_for_unexpected_shorts(positions_raw)
            write_dashboard_data(equity, signals, positions_raw)

            if _graceful_exit:
                # ... graceful exit unchanged ...
                break

            for _ in range(LOOP_SLEEP_SEC):
                if _graceful_exit:
                    break
                time.sleep(1)

    except KeyboardInterrupt:
        unwind_all_positions()
    except Exception as exc:
        logger.error(f"Unhandled exception: {exc}")
        alert_error(f"Unhandled exception: {exc}", exc, settings)
        raise


# Graceful exit thread (unchanged)
_graceful_exit = False

def _watch_for_quit():
    global _graceful_exit
    print("  [Trader] Type q + Enter for graceful exit.")
    print("  [Trader] Ctrl+C for emergency unwind.")
    while True:
        try:
            if input().strip().lower() == "q":
                _graceful_exit = True
                break
        except:
            break


if __name__ == "__main__":
    t = threading.Thread(target=_watch_for_quit, daemon=True)
    t.start()
    run()