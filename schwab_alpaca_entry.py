"""
Alpaca-parity entry gates for the Schwab shake-out engine.

Value-zone PRIMED/HOLD downgrade and S/R lid gate mirror Strategy_Trader_Live
Alpaca_Trader.py (ENTRY_ZONE_ENABLED, SR_LEVELS_ENABLED).
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

import entry_zone
import sr_levels
from watchlist_config import SymbolProfile

ENTRY_ZONE_ENABLED = os.environ.get("ENTRY_ZONE_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
)
SR_LEVELS_ENABLED = os.environ.get("SR_LEVELS_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
)


def apply_value_zone_signal(trend_sig: str, zone_ctx: dict[str, Any]) -> str:
    """Downgrade trend BUY to PRIMED/HOLD when outside value zone (Alpaca parity)."""
    if not ENTRY_ZONE_ENABLED or trend_sig != "BUY":
        return trend_sig
    z_out = zone_ctx.get("outcome")
    if z_out == "PRIMED":
        return "PRIMED"
    if z_out in ("HOLD", "NO_PRIOR"):
        return "HOLD"
    return trend_sig


def apply_sr_signal_filter(
    bars: pd.DataFrame,
    entry_price: float,
    sig: str,
    zone_ctx: dict[str, Any],
    prof: SymbolProfile,
) -> tuple[str, dict[str, Any]]:
    """S/R gate after value-zone ENTER — near-R → PRIMED, support break → HOLD."""
    if (
        sig != "BUY"
        or not SR_LEVELS_ENABLED
        or prof.pattern != "value_zone"
        or zone_ctx.get("outcome") != "ENTER"
    ):
        return sig, {}
    sr_ctx = sr_levels.entry_gate(
        bars,
        entry_price,
        zone_ctx.get("zone_lo"),
        zone_ctx.get("zone_hi"),
    )
    if sr_ctx.get("outcome") == sr_levels.OUTCOME_BLOCKED_NEAR_R:
        return "PRIMED", sr_ctx
    if sr_ctx.get("outcome") == sr_levels.OUTCOME_BLOCKED_SUPPORT:
        return "HOLD", sr_ctx
    return sig, sr_ctx


def enrich_entry_signal(
    bars: pd.DataFrame,
    trend_sig: str,
    entry_price: float,
    prof: SymbolProfile,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Full zone + S/R pipeline; returns (display_sig, zone_ctx, sr_ctx)."""
    zone_ctx: dict[str, Any] = {}
    if ENTRY_ZONE_ENABLED and prof.pattern == "value_zone":
        zone_ctx = entry_zone.zone_context(bars, entry_price, profile=prof)
    elif ENTRY_ZONE_ENABLED:
        zone_ctx = {
            "outcome": "ENTER",
            "pattern": prof.pattern,
            "zone_mode": prof.zone_mode,
        }
    sig = apply_value_zone_signal(trend_sig, zone_ctx)
    sig, sr_ctx = apply_sr_signal_filter(bars, entry_price, sig, zone_ctx, prof)
    return sig, zone_ctx, sr_ctx


def entry_signal_allowed(sig_row: dict[str, Any]) -> bool:
    """True when engine may submit a new long (trend BUY + zone ENTER + S/R pass)."""
    if str(sig_row.get("signal") or "") != "BUY":
        return False
    zone_out = sig_row.get("zone_outcome")
    if ENTRY_ZONE_ENABLED and zone_out not in (None, "ENTER"):
        return False
    sr_out = sig_row.get("sr_outcome")
    if sr_out in (
        sr_levels.OUTCOME_BLOCKED_NEAR_R,
        sr_levels.OUTCOME_BLOCKED_SUPPORT,
    ):
        return False
    return True


def resolve_alpaca_style_outcome(sig_row: dict[str, Any], *, sig: str) -> str | None:
    """Override generic HOLD/PRIMED when trend BUY was blocked by zone or S/R."""
    trend = str(sig_row.get("trend_signal") or sig)
    if trend != "BUY":
        return None
    zone_out = sig_row.get("zone_outcome")
    if ENTRY_ZONE_ENABLED and zone_out == "NO_PRIOR":
        return "BLOCKED_NO_PRIOR"
    if sig == "PRIMED":
        if sig_row.get("sr_outcome") == sr_levels.OUTCOME_BLOCKED_NEAR_R:
            return "PRIMED"
        if zone_out == "PRIMED":
            return "PRIMED"
    if sig == "HOLD" and sig_row.get("sr_outcome") == sr_levels.OUTCOME_BLOCKED_SUPPORT:
        return "HOLD"
    return None
