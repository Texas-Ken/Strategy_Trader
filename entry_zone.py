"""
Value-zone entry gate — per-symbol band from watchlist profile.

Modes: prior_close ± zone_pct | session VWAP ± vwap_pct | fixed zone_lo/hi.
"""

from __future__ import annotations

import os
from typing import Any, TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from watchlist_config import SymbolProfile

ZONE_PCT = float(os.environ.get("ENTRY_ZONE_PCT", "0.015"))
VWAP_BAND_PCT = float(os.environ.get("ENTRY_VWAP_PCT", "0.005"))
VALID_ZONE_MODES = frozenset({"prior_close", "vwap", "fixed"})


def zone_band(prior_close: float, pct: float | None = None) -> tuple[float, float]:
    p = ZONE_PCT if pct is None else pct
    lo = round(float(prior_close) * (1.0 - p), 4)
    hi = round(float(prior_close) * (1.0 + p), 4)
    return lo, hi


def price_in_zone(price: float, zone_lo: float, zone_hi: float) -> bool:
    return zone_lo <= float(price) <= zone_hi


def zone_entry_outcome(price: float, zone_lo: float, zone_hi: float) -> str:
    px = float(price)
    if price_in_zone(px, zone_lo, zone_hi):
        return "ENTER"
    if px > zone_hi:
        return "PRIMED"
    return "HOLD"


def prior_session_close(bars: pd.DataFrame) -> float | None:
    if bars is None or bars.empty or "close" not in bars.columns:
        return None
    idx = bars.index
    try:
        if hasattr(idx, "tz") and idx.tz is not None:
            dates = pd.Series(idx).dt.tz_convert("America/New_York").dt.date
        else:
            dates = pd.Series(idx).dt.date
    except Exception:
        return None
    unique = sorted(set(dates))
    if len(unique) < 2:
        return None
    prior = unique[-2]
    mask = (dates == prior).to_numpy()
    if not mask.any():
        return None
    return float(bars["close"].iloc[mask].iloc[-1])


def _session_vwap_band(bars: pd.DataFrame, pct: float) -> tuple[float | None, float | None, float | None]:
    """Current session VWAP ± pct on bars in the window."""
    if bars is None or bars.empty:
        return None, None, None
    idx = bars.index
    try:
        if hasattr(idx, "tz") and idx.tz is not None:
            dates = pd.Series(idx).dt.tz_convert("America/New_York").dt.date
        else:
            dates = pd.Series(idx).dt.date
        today = sorted(set(dates))[-1]
        mask = (dates == today).to_numpy()
        day = bars.iloc[mask]
    except Exception:
        day = bars.tail(48)
    if day.empty or "volume" not in day.columns:
        return None, None, None
    tp = (day["high"] + day["low"] + day["close"]) / 3.0
    vol = day["volume"].astype(float)
    if vol.sum() <= 0:
        return None, None, None
    vwap = float((tp * vol).sum() / vol.sum())
    lo, hi = zone_band(vwap, pct)
    return vwap, lo, hi


def resolve_zone_band(
    bars: pd.DataFrame,
    profile: SymbolProfile | None,
) -> tuple[float | None, float | None, float | None, str]:
    """
    Return (anchor, zone_lo, zone_hi, zone_mode).
    anchor = prior close, vwap, or mid of fixed band.
    """
    mode = "prior_close"
    pct = ZONE_PCT
    if profile is not None:
        mode = str(profile.zone_mode or "prior_close").strip().lower()
        pct = float(profile.zone_pct)

    if mode == "fixed":
        if profile is None or profile.zone_lo is None or profile.zone_hi is None:
            return None, None, None, mode
        lo = round(float(profile.zone_lo), 4)
        hi = round(float(profile.zone_hi), 4)
        anchor = round((lo + hi) / 2.0, 4)
        return anchor, lo, hi, mode

    if mode == "vwap":
        vwap_pct = float(getattr(profile, "vwap_pct", None) or VWAP_BAND_PCT)
        anchor, lo, hi = _session_vwap_band(bars, vwap_pct)
        return anchor, lo, hi, mode

    prior = prior_session_close(bars)
    if prior is None:
        return None, None, None, mode
    lo, hi = zone_band(prior, pct)
    return round(prior, 4), lo, hi, mode


def zone_context(
    bars: pd.DataFrame,
    price: float,
    *,
    pct: float | None = None,
    profile: SymbolProfile | None = None,
) -> dict[str, Any]:
    if profile is not None:
        anchor, lo, hi, mode = resolve_zone_band(bars, profile)
    else:
        prior = prior_session_close(bars)
        if prior is None:
            return {
                "zone_mode": "prior_close",
                "prior_close": None,
                "zone_lo": None,
                "zone_hi": None,
                "outcome": "NO_PRIOR",
            }
        p = ZONE_PCT if pct is None else pct
        lo, hi = zone_band(prior, p)
        anchor = round(prior, 4)
        mode = "prior_close"

    if lo is None or hi is None:
        return {
            "zone_mode": mode,
            "prior_close": anchor,
            "zone_lo": None,
            "zone_hi": None,
            "outcome": "NO_PRIOR",
        }
    return {
        "zone_mode": mode,
        "prior_close": anchor,
        "zone_lo": lo,
        "zone_hi": hi,
        "outcome": zone_entry_outcome(price, lo, hi),
    }
