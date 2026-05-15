"""
===============================================================
Program: QQQ Strategy — Signal Module
Version: 1.0.0
Date:    2026-05-11
Author:  Ken + Claude AI

Description:
    Signal logic for the QQQ systematic trading strategy.
    Completely isolated from Strategy Trader — no shared imports,
    no shared config, no shared objects.

    Naming convention: all objects prefixed with QQQ_ to prevent
    any collision with Strategy Trader codebase.

    Strategy overview (based on Malik's systematic approach):
    ---------------------------------------------------------
    Instruments : TQQQ (3× long NASDAQ) and SQQQ (3× short NASDAQ)
    Timeframe   : Daily bars — signal computed at end of day
    Execution   : Last 10 minutes of trading day

    Signal logic:
        LONG  — price above both 50-day and 250-day EMA
                → 100% TQQQ, 0% SQQQ
        SHORT — price below both 50-day and 250-day EMA
                → 0% TQQQ, 100% SQQQ
        MIXED — price above one but not both EMAs
                → 30% TQQQ, 0% SQQQ (reduced long exposure)
        FLAT  — extreme mean reversion signal detected
                → 0% TQQQ, 0% SQQQ (cash)

    Mean reversion layer (rate of change):
        When the 10-day rate of change exceeds QQQ_ROC_OVERBOUGHT
        or falls below QQQ_ROC_OVERSOLD, reduce/reverse position.
        This mirrors Malik's "velocity slowing down" concept.

    Position sizing:
        Target percentages are returned by QQQ_compute_signal().
        The backtest engine applies them to account equity to
        determine share counts for TQQQ and SQQQ.

Constants:
    QQQ_EMA_FAST    : Fast EMA period (50-day)
    QQQ_EMA_SLOW    : Slow EMA period (250-day)
    QQQ_ROC_PERIOD  : Rate-of-change lookback period (10-day)
    QQQ_ROC_OB      : Overbought ROC threshold (reduce long)
    QQQ_ROC_OS      : Oversold ROC threshold (reduce short)

Changelog:
    1.0.0 - Initial implementation.
===============================================================
"""

import pandas as pd
import numpy as np

# ── Constants ────────────────────────────────────────────────────────────────
QQQ_EMA_FAST   = 50    # Fast EMA period — 50-day
QQQ_EMA_SLOW   = 250   # Slow EMA period — 250-day
QQQ_ROC_PERIOD = 10    # Rate-of-change lookback in days
QQQ_ROC_OB     = 15.0  # Overbought ROC% → trim long position
QQQ_ROC_OS     = -15.0 # Oversold ROC%  → trim short position


def QQQ_ema(series: pd.Series, period: int) -> pd.Series:
    """
    Compute exponential moving average.

    Parameters
    ----------
    series : pd.Series
        Price series (close prices), oldest first.
    period : int
        EMA lookback period in bars.

    Returns
    -------
    pd.Series
        EMA values, same index as input.
    """
    return series.ewm(span=period, adjust=False).mean()


def QQQ_roc(series: pd.Series, period: int) -> pd.Series:
    """
    Compute rate of change as a percentage.

    Formula: ((close - close[n]) / close[n]) * 100

    Used as the mean-reversion signal — when price is accelerating
    strongly upward (high ROC), the trend may be overextended.
    When decelerating (low ROC), momentum is fading.

    Parameters
    ----------
    series : pd.Series
        Price series, oldest first.
    period : int
        Lookback period in bars.

    Returns
    -------
    pd.Series
        Rate of change percentage values.
    """
    return series.pct_change(periods=period) * 100


def QQQ_compute_signal(bars: pd.DataFrame) -> dict:
    """
    Compute the daily trading signal for TQQQ/SQQQ positioning.

    Called once per day with the full history of NDX daily bars.
    Uses the most recent bar (iloc[-1]) for the signal decision.

    Signal hierarchy
    ----------------
    1. If price > 50-EMA AND price > 250-EMA → LONG (100% TQQQ)
    2. If price < 50-EMA AND price < 250-EMA → SHORT (100% SQQQ)
    3. If mixed (one above, one below) → REDUCED LONG (30% TQQQ)
    4. Mean reversion overlay: if ROC is extreme, trim position

    Parameters
    ----------
    bars : pd.DataFrame
        Daily OHLCV bars for NDX with at least 250 rows.
        Must contain a 'close' column.

    Returns
    -------
    dict with keys:
        signal       : str  — 'LONG', 'SHORT', 'MIXED', 'FLAT'
        tqqq_pct     : float — target TQQQ allocation (0.0–1.0)
        sqqq_pct     : float — target SQQQ allocation (0.0–1.0)
        ema_fast     : float — current 50-day EMA value
        ema_slow     : float — current 250-day EMA value
        roc          : float — current 10-day rate of change %
        close        : float — current NDX close price
    """
    close    = bars['close']
    ef       = QQQ_ema(close, QQQ_EMA_FAST)
    es       = QQQ_ema(close, QQQ_EMA_SLOW)
    roc_vals = QQQ_roc(close, QQQ_ROC_PERIOD)

    ef_now   = float(ef.iloc[-1])
    es_now   = float(es.iloc[-1])
    roc_now  = float(roc_vals.iloc[-1])
    price    = float(close.iloc[-1])

    above_fast = price > ef_now
    above_slow = price > es_now

    # Primary trend signal
    if above_fast and above_slow:
        signal    = 'LONG'
        tqqq_pct  = 1.0
        sqqq_pct  = 0.0
    elif not above_fast and not above_slow:
        signal    = 'SHORT'
        tqqq_pct  = 0.0
        sqqq_pct  = 1.0
    else:
        signal    = 'MIXED'
        tqqq_pct  = 0.30
        sqqq_pct  = 0.0

    # Mean reversion overlay — trim if momentum is extreme
    if signal == 'LONG' and roc_now > QQQ_ROC_OB:
        tqqq_pct = 0.30   # Trim long — overbought momentum
    elif signal == 'SHORT' and roc_now < QQQ_ROC_OS:
        sqqq_pct = 0.30   # Trim short — oversold momentum

    return {
        'signal':   signal,
        'tqqq_pct': round(tqqq_pct, 4),
        'sqqq_pct': round(sqqq_pct, 4),
        'ema_fast': round(ef_now, 2),
        'ema_slow': round(es_now, 2),
        'roc':      round(roc_now, 2),
        'close':    round(price, 2),
    }
