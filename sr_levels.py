"""
Support / resistance entry gate for long entries (Alpaca live).

Layers on value-zone ENTER: block upper-zone entries without room to the lid
(session / prior highs), and block support breaks.
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

SR_BUFFER_PCT = float(os.environ.get("SR_BUFFER_PCT", "0.005"))
SR_BUFFER_MIN = float(os.environ.get("SR_BUFFER_MIN", "0.15"))
SR_CHASE_TICK_PCT = float(os.environ.get("SR_CHASE_TICK_PCT", "0.0015"))
SR_CHASE_TICK_MIN = float(os.environ.get("SR_CHASE_TICK_MIN", "0.05"))
SR_SWING_PIVOT_K = int(os.environ.get("SR_SWING_PIVOT_K", "2"))
SR_LOOKBACK_SESSIONS = int(os.environ.get("SR_LOOKBACK_SESSIONS", "3"))

OUTCOME_ENTER = "ENTER"
OUTCOME_SKIP = "SKIP"
OUTCOME_BLOCKED_NEAR_R = "BLOCKED_NEAR_R"
OUTCOME_BLOCKED_SUPPORT = "BLOCKED_SUPPORT"


def price_buffer(price: float) -> float:
    return max(SR_BUFFER_MIN, float(price) * SR_BUFFER_PCT)


def chase_tick(price: float) -> float:
    return max(SR_CHASE_TICK_MIN, float(price) * SR_CHASE_TICK_PCT)


def _session_dates(index: pd.Index) -> pd.Series:
    if hasattr(index, "tz") and index.tz is not None:
        return pd.Series(index).dt.tz_convert("America/New_York").dt.date
    return pd.Series(index).dt.date


def _session_slice(bars: pd.DataFrame, session_date) -> pd.DataFrame:
    dates = _session_dates(bars.index)
    mask = (dates == session_date).to_numpy()
    return bars.iloc[mask]


def prior_session_high_low(bars: pd.DataFrame) -> tuple[float | None, float | None]:
    if bars is None or bars.empty:
        return None, None
    dates = sorted(set(_session_dates(bars.index)))
    if len(dates) < 2:
        return None, None
    prior = dates[-2]
    day = _session_slice(bars, prior)
    if day.empty:
        return None, None
    return float(day["high"].max()), float(day["low"].min())


def current_session_high_low(bars: pd.DataFrame) -> tuple[float | None, float | None]:
    if bars is None or bars.empty:
        return None, None
    dates = sorted(set(_session_dates(bars.index)))
    if not dates:
        return None, None
    day = _session_slice(bars, dates[-1])
    if day.empty:
        return None, None
    return float(day["high"].max()), float(day["low"].min())


def swing_highs(
    bars: pd.DataFrame,
    *,
    k: int = SR_SWING_PIVOT_K,
    max_sessions: int = SR_LOOKBACK_SESSIONS,
) -> list[float]:
    if bars is None or len(bars) < 2 * k + 1:
        return []
    dates = sorted(set(_session_dates(bars.index)))
    keep = set(dates[-max_sessions:])
    dates_s = _session_dates(bars.index)
    mask = dates_s.isin(keep).to_numpy()
    scoped = bars.iloc[mask]
    if scoped.empty:
        return []
    highs: list[float] = []
    h = scoped["high"].astype(float)
    for i in range(k, len(h) - k):
        window = h.iloc[i - k : i + k + 1]
        if float(h.iloc[i]) >= float(window.max()):
            highs.append(round(float(h.iloc[i]), 4))
    return highs


def resistance_lid(bars: pd.DataFrame) -> float | None:
    """Nearest structural ceiling: max(prior H, today H, recent swing highs)."""
    candidates: list[float] = []
    ph, _ = prior_session_high_low(bars)
    ch, _ = current_session_high_low(bars)
    if ph is not None:
        candidates.append(ph)
    if ch is not None:
        candidates.append(ch)
    candidates.extend(swing_highs(bars))
    if not candidates:
        return None
    return max(candidates)


def support_floor(bars: pd.DataFrame, zone_lo: float | None) -> float | None:
    _, pl = prior_session_high_low(bars)
    _, cl = current_session_high_low(bars)
    candidates: list[float] = []
    if pl is not None:
        candidates.append(pl)
    if cl is not None:
        candidates.append(cl)
    if zone_lo is not None:
        candidates.append(float(zone_lo))
    if not candidates:
        return None
    return min(candidates)


def entry_gate(
    bars: pd.DataFrame,
    price: float,
    zone_lo: float | None,
    zone_hi: float | None,
) -> dict[str, Any]:
    """
    Long entry S/R check after value-zone ENTER.

    Blocks when price is in the upper half of the zone but lacks buffer room
    to resistance lid, or when price has broken below support.
    """
    px = float(price)
    if bars is None or bars.empty or px <= 0:
        return {"outcome": OUTCOME_SKIP, "reason": "no_bars"}

    buf = price_buffer(px)
    lid = resistance_lid(bars)
    support = support_floor(bars, zone_lo)

    ctx: dict[str, Any] = {
        "outcome": OUTCOME_ENTER,
        "reason": "",
        "price": round(px, 4),
        "buffer": round(buf, 4),
        "chase_tick": round(chase_tick(px), 4),
        "resistance_lid": round(lid, 4) if lid is not None else None,
        "support": round(support, 4) if support is not None else None,
        "room_to_lid": None,
        "zone_mid": None,
    }

    if support is not None and px < support - buf:
        ctx["outcome"] = OUTCOME_BLOCKED_SUPPORT
        ctx["reason"] = f"below support ${support:.2f} - buffer ${buf:.2f}"
        return ctx

    if lid is None or zone_lo is None or zone_hi is None:
        return ctx

    zone_mid = (float(zone_lo) + float(zone_hi)) / 2.0
    ctx["zone_mid"] = round(zone_mid, 4)
    room = lid - px
    ctx["room_to_lid"] = round(room, 4)

    if px >= lid - chase_tick(px):
        ctx["outcome"] = OUTCOME_BLOCKED_NEAR_R
        ctx["reason"] = f"within chase tick of lid ${lid:.2f}"
        return ctx

    if px > zone_mid and room < buf:
        ctx["outcome"] = OUTCOME_BLOCKED_NEAR_R
        ctx["reason"] = (
            f"upper zone, room ${room:.2f} < buffer ${buf:.2f} to lid ${lid:.2f}"
        )
        return ctx

    return ctx
