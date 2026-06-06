"""
Shared dual-EMA crossover signals and bracket/ratchet math (Alpaca_Trader parity).

Used by Schwab live engine and dashboard publisher so signals match paper trader.
"""

from __future__ import annotations

import pandas as pd

EMA_FAST = 20
EMA_SLOW = 50
RSI_PERIOD = 14
BARS_NEEDED = max(EMA_SLOW + 5, RSI_PERIOD + 5)

# Alpaca_Trader.py strategy parameters (long-only Schwab lane)
STOP_LOSS_PCT = 0.02
TAKE_PROFIT_R_MULT = 2.0
POSITION_PROFIT_ARM_DOLLARS = 1.00
POSITION_PROFIT_LOCK_DOLLARS = 1.00
POSITION_TRAIL_CUSHION_TIGHT_DOLLARS = 0.03
MIN_STOP_TICK = 0.01
RATCHET_MIN_REPLACE_SEC = 10
# Once unrealized reaches this, stop is raised so P&L cannot finish below ~$1.
PROFIT_FLOOR_DOLLARS = 1.00


def profit_lock_stop_price(entry: float, qty: int) -> float:
    """Sell-stop that locks ~$1 total profit on the lot (long)."""
    if qty <= 0 or entry <= 0:
        return 0.0
    return round(entry + PROFIT_FLOOR_DOLLARS / qty, 2)


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))


def compute_signal(bars: pd.DataFrame) -> str:
    """
    Alpaca parity: BUY/SELL on completed-bar EMA crossover + close confirmation.
    """
    if len(bars) < BARS_NEEDED:
        return "HOLD"
    close = bars["close"]
    ema_f = ema(close, EMA_FAST)
    ema_s = ema(close, EMA_SLOW)
    f0, f1 = float(ema_f.iloc[-1]), float(ema_f.iloc[-2])
    s0, s1 = float(ema_s.iloc[-1]), float(ema_s.iloc[-2])
    close_now = float(close.iloc[-1])
    crossed_up = (f1 <= s1) and (f0 > s0)
    crossed_dn = (f1 >= s1) and (f0 < s0)
    if crossed_up and close_now > f0 and close_now > s0:
        return "BUY"
    if crossed_dn and close_now < f0 and close_now < s0:
        return "SELL"
    return "HOLD"


def signal_indicators(bars: pd.DataFrame) -> dict:
    """EMA/RSI snapshot for logging and dashboard (last completed bar)."""
    if len(bars) < EMA_SLOW + 2:
        return {
            "signal": "NO_DATA",
            "price": None,
            "ema_fast": None,
            "ema_slow": None,
            "rsi": None,
            "crossed_up": False,
            "crossed_down": False,
            "ema_above": False,
            "price_above_emas": False,
        }
    close = bars["close"]
    ef = ema(close, EMA_FAST)
    es = ema(close, EMA_SLOW)
    ri = rsi(close)
    price = float(close.iloc[-1])
    ef_val = float(ef.iloc[-1])
    es_val = float(es.iloc[-1])
    ri_val = float(ri.iloc[-1])
    crossed_up = bool(ef.iloc[-2] <= es.iloc[-2] and ef.iloc[-1] > es.iloc[-1])
    crossed_down = bool(ef.iloc[-2] >= es.iloc[-2] and ef.iloc[-1] < es.iloc[-1])
    sig = compute_signal(bars)
    bar_ts = ""
    try:
        bar_ts = str(bars.index[-1])
    except (IndexError, AttributeError):
        pass
    return {
        "signal": sig,
        "bar_ts": bar_ts,
        "price": round(price, 4),
        "ema_fast": round(ef_val, 4),
        "ema_slow": round(es_val, 4),
        "ema_gap": round(ef_val - es_val, 4),
        "rsi": round(ri_val, 2),
        "crossed_up": crossed_up,
        "crossed_down": crossed_down,
        "ema_above": ef_val > es_val,
        "ema_below": ef_val < es_val,
        "price_above_emas": price > ef_val and price > es_val,
        "price_below_emas": price < ef_val and price < es_val,
    }


def long_bracket_prices(entry_price: float) -> tuple[float, float]:
    """2% stop below entry, 2R take-profit above (Alpaca bracket)."""
    risk = entry_price * STOP_LOSS_PCT
    stop_loss = round(entry_price - risk, 2)
    take_prof = round(entry_price + risk * TAKE_PROFIT_R_MULT, 2)
    return stop_loss, take_prof


def ratchet_trail_distance(entry: float, unrealized: float = 0.0) -> float:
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
    if qty <= 0 or entry <= 0 or last_price <= 0:
        return None
    floor = entry + POSITION_PROFIT_LOCK_DOLLARS / qty
    trail = last_price - ratchet_trail_distance(entry, unrealized)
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
