"""
Alpaca-parity confidence sizing for Schwab entries (real account equity).
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

from trader_contract import MAX_ORDER_NOTIONAL_DOLLARS

MAX_TOTAL_EXPOSURE_PCT = float(os.environ.get("SCHWAB_MAX_EXPOSURE_PCT", "0.40"))

CONFIDENCE_SIZE_TIERS = (
    (8, 0.25),
    (6, 0.20),
    (4, 0.10),
    (0, 0.05),
)
CONFIDENCE_EMA_SLOPE_BARS = 3
CONFIDENCE_VOL_ATR_PCT = 0.015
CONFIDENCE_VOL_BAR_RANGE_PCT = 0.008
CONFIDENCE_VOL_BODY_PCT = 0.005
CONFIDENCE_POS_DEPLOYED_PCT = 0.20
CONFIDENCE_POS_DAILY_LOSS_SOFT = 50.00

EMA_FAST = 20
EMA_SLOW = 50
RSI_PERIOD = 14
RSI_MOMENTUM = 50
BARS_NEEDED = max(EMA_SLOW + 5, RSI_PERIOD + 5)


def confidence_size_pct(confidence: int) -> float:
    for min_conf, pct in CONFIDENCE_SIZE_TIERS:
        if confidence >= min_conf:
            return pct
    return CONFIDENCE_SIZE_TIERS[-1][1]


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _rsi(series: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))


def _atr(bars: pd.DataFrame, period: int = RSI_PERIOD) -> pd.Series:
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


def _session_vwap(bars: pd.DataFrame) -> pd.Series:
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


def deployed_notional(positions: list[dict[str, Any]]) -> float:
    total = 0.0
    for p in positions:
        if p.get("side") != "long":
            continue
        mv = float(p.get("market_value") or 0)
        if mv > 0:
            total += mv
    return round(total, 2)


def compute_confidence_scores(
    bars: pd.DataFrame,
    working_balance: float,
    starting_working_balance: float,
    symbol: str,
    *,
    deployed: float,
) -> dict[str, int]:
    trend_score = vol_score = pos_score = 0
    if len(bars) >= BARS_NEEDED:
        close = bars["close"]
        ema_f = _ema(close, EMA_FAST)
        ema_s = _ema(close, EMA_SLOW)
        rsi_v = _rsi(close)
        close_now = float(close.iloc[-1])
        rsi_now = float(rsi_v.iloc[-1])
        vwap_series = _session_vwap(bars)
        vwap_now = vwap_series.iloc[-1]
        vwap_val = None if pd.isna(vwap_now) else float(vwap_now)
        if _series_slope(ema_f) > 0:
            trend_score += 1
        if _series_slope(ema_s) > 0:
            trend_score += 1
        if vwap_val is not None and close_now > vwap_val:
            trend_score += 1
        if rsi_now > RSI_MOMENTUM:
            trend_score += 1

        atr_now = float(_atr(bars).iloc[-1])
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

    if working_balance > 0 and deployed < working_balance * CONFIDENCE_POS_DEPLOYED_PCT:
        pos_score += 1
    daily_loss = starting_working_balance - working_balance
    if daily_loss < CONFIDENCE_POS_DAILY_LOSS_SOFT:
        pos_score += 1
    pos_score += 1  # Schwab lane: no T+2 / stopped-out ledger yet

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
    positions: list[dict[str, Any]],
) -> tuple[float, dict[str, int]]:
    """Confidence-sized notional clipped to exposure room and Alpaca $250 order cap."""
    deployed = deployed_notional(positions)
    exposure_cap = working_balance * MAX_TOTAL_EXPOSURE_PCT
    scores = compute_confidence_scores(
        bars,
        working_balance,
        starting_working_balance,
        symbol,
        deployed=deployed,
    )
    pct = confidence_size_pct(scores["confidence"])
    base = round(working_balance * pct, 2)
    room_soft = max(0.0, exposure_cap - deployed)
    room = min(room_soft, MAX_ORDER_NOTIONAL_DOLLARS)
    notional = round(min(base, room), 2)
    return notional, scores


def qty_from_notional(price: float, notional: float) -> int:
    if price <= 0 or notional <= 0:
        return 0
    q = int(notional // price)
    return q if q >= 1 else 0
