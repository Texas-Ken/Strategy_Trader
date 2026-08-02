"""Shared CMA strategy defaults — modular lanes (Ken 2026-08-02).

Best practice: one strategy profile for all CMA traders.
Lane runners may ONLY override:
  - identity (lane id, broker, engine module, session tags)
  - symbols / watchlist path
  - park / allow_shorts / max_open (risk topology)
  - settings dir / paper vs live plumbing
  - account suffix / config+state filenames

Do NOT copy Package C' dollar knobs into each runner.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

__version__ = "1.0.0"

# Canonical Package C' (Jul 27-31 evidence) — shared across 038/418/871/paper.
CMA_STRATEGY_DEFAULTS: dict[str, str] = {
    "BAR_MAX_TRADE_PROFIT_DOLLARS": "0.75",
    "BAR_TARGET_ORDER_NOTIONAL": "150",
    "BAR_MAX_ORDER_NOTIONAL": "250",
    "MAX_TRADE_LOSS_DOLLARS": "0.5",
    "BAR_MAX_LOSS_FLOOR": "1",
    "BAR_ALLOW_LONGS": "0",
    "ENTRY_SPIKE_FILTER": "1",
    "ENTRY_MAX_PRICE": "15",
    "ENTRY_SPIKE_MIN_REL_RANGE": "1.5",
    "ENTRY_SPIKE_MIN_RVOL": "1.5",
    "ENTRY_PROFIT_WAIT_SEC": "5",
    "ENTRY_PROFIT_GATE": "1",
    "SYMBOL_TRADE_COOLDOWN_MINUTES": "10",
    "SYMBOL_MAX_LOSS_TRIPS_PER_SESSION": "2",
    "BAR_MAX_SYMBOLS": "10",
    "RATCHET_MIN_REPLACE_SEC": "2",
    # Broker-prefixed aliases (engines still read these) — same values.
    "SCHWAB_PROFIT_ARM_DOLLARS": "0.40",
    "SCHWAB_PROFIT_LOCK_DOLLARS": "0.40",
    "SCHWAB_PROFIT_FLOOR": "0",
    "SCHWAB_TIME_RATCHET": "1",
    "SCHWAB_TIME_RATCHET_STEP_PER_SHARE": "0.01",
    "SCHWAB_TIME_RATCHET_INTERVAL_SEC": "2",
    "SCHWAB_PROFIT_FLOOR_MIN_HOLD_SEC": "0",
    "SCHWAB_RATCHET_POLL_SEC": "2",
    "SCHWAB_QUOTE_POLL_SEC": "1",
    "ALPACA_PROFIT_ARM_DOLLARS": "0.40",
    "ALPACA_PROFIT_LOCK_DOLLARS": "0.40",
    "ALPACA_PROFIT_FLOOR": "0",
    "ALPACA_TIME_RATCHET": "1",
    "ALPACA_TIME_RATCHET_STEP_PER_SHARE": "0.01",
    "ALPACA_TIME_RATCHET_INTERVAL_SEC": "2",
    "ALPACA_PROFIT_FLOOR_MIN_HOLD_SEC": "0",
    "ALPACA_RATCHET_POLL_SEC": "2",
    "ALPACA_QUOTE_POLL_SEC": "1",
    "ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS": "0.5",
    "ALPACA_BAR_MAX_ORDER_NOTIONAL": "250",
}


def _set(key: str, value: str) -> None:
    os.environ.setdefault(key, str(value))


def apply_cma_strategy_defaults(*, daily_loss_dollars: str = "25") -> None:
    """Apply shared CMA strategy env (idempotent setdefault)."""
    _set("MAX_DAILY_BALANCE_LOSS_DOLLARS", daily_loss_dollars)
    for k, v in CMA_STRATEGY_DEFAULTS.items():
        _set(k, v)


def apply_schwab_lane_aliases(lane: str, *, max_open: int, allow_shorts: bool) -> None:
    """Mirror generic knobs onto SCHWAB_{lane}_* keys engines still read."""
    lane = str(lane).strip()
    prefix = f"SCHWAB_{lane}_BAR"
    _set(f"{prefix}_MAX_TRADE_LOSS_DOLLARS", CMA_STRATEGY_DEFAULTS["MAX_TRADE_LOSS_DOLLARS"])
    _set(f"{prefix}_MAX_ORDER_NOTIONAL", CMA_STRATEGY_DEFAULTS["BAR_MAX_ORDER_NOTIONAL"])
    _set(f"{prefix}_MAX_DAILY_LOSS_DOLLARS", os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS", "25"))
    _set(f"{prefix}_MAX_OPEN_POSITIONS", str(int(max_open)))
    _set(f"{prefix}_ALLOW_SHORTS", "1" if allow_shorts else "0")


def apply_schwab_cma_execute(
    *,
    lane: str,
    root: Path,
    watchlist: Path,
    account_suffix: str,
    engine_module: str,
    quote_lane: str,
    max_open: int,
    allow_shorts: bool,
    session_stem: str | None = None,
    archive_tag: str | None = None,
) -> None:
    """Identity + symbols + park topology; then shared strategy defaults."""
    lane = str(lane).strip()
    _set("TRADING_ENV", "live")
    _set("SCHWAB_TRADER_LANE", "live")
    _set("ARC_LANE", lane)
    _set("ARC_BROKER", "schwab")
    _set("ARC_ENGINE_MODULE", engine_module)
    _set("ARC_QUOTE_LANE", quote_lane)
    _set("ARC_WATCHLIST_PATH", str(watchlist))
    _set(f"SCHWAB_{lane}_ACCOUNT_SUFFIX", account_suffix)
    _set("SCHWAB_SESSION_LOG_STEM", session_stem or f"schwab_{lane}_trader")
    _set("SCHWAB_SESSION_ARCHIVE_TAG", archive_tag or lane)
    apply_cma_strategy_defaults(daily_loss_dollars="25")
    apply_schwab_lane_aliases(lane, max_open=max_open, allow_shorts=allow_shorts)
    os.environ["SCHWAB_EXECUTION_ENABLED"] = "1"


def apply_alpaca_cma_lane(
    *,
    root: Path,
    watchlist: Path,
    config_file: str,
    state_filename: str,
    lane_label: str,
    allow_shorts: bool,
    max_open: int,
    daily_loss_dollars: str = "25",
    framework_base: str | None = None,
    metrics_start_et: str | None = None,
    session_stem: str = "alpaca_bar_live_trader",
    archive_tag: str = "alpaca_bar_live",
    trading_env: str = "live",
    settings_dir: Path | None = None,
) -> None:
    """Alpaca CMA identity + symbols; shared strategy via apply_cma_strategy_defaults."""
    if settings_dir is not None:
        _set("TRADING_SETTINGS_DIR", str(settings_dir))
    _set("TRADING_ENV", trading_env)
    _set("BAR_DATA_MODE", "auto")
    _set("ALPACA_BAR_CONFIG_FILE", config_file)
    _set("ALPACA_BAR_LANE_LABEL", lane_label)
    _set("ARC_LANE", "alpaca")
    _set("ARC_BROKER", "alpaca")
    _set("ARC_ENGINE_MODULE", "alpaca_bar_engine")
    _set("ARC_PRIOR_SESSION_CHECK", "0")
    _set("ALPACA_BAR_STATE_FILENAME", state_filename)
    wl = str(watchlist)
    _set("ALPACA_BAR_WATCHLIST_PATH", wl)
    _set("ARC_WATCHLIST_PATH", wl)
    _set("BAR_WATCHLIST_PATH", wl)
    _set("ALPACA_BAR_MAX_OPEN_POSITIONS", str(int(max_open)))
    _set("ALPACA_BAR_ALLOW_SHORTS", "1" if allow_shorts else "0")
    _set("ALPACA_BAR_LOOP_SEC", "60")
    _set("ALPACA_SESSION_LOG_STEM", session_stem)
    _set("ALPACA_SESSION_ARCHIVE_TAG", archive_tag)
    if framework_base:
        _set("ALPACA_BAR_FRAMEWORK_BASE", framework_base)
    if metrics_start_et:
        _set("ALPACA_BAR_METRICS_START_ET", metrics_start_et)
    apply_cma_strategy_defaults(daily_loss_dollars=daily_loss_dollars)
    # keep alpaca-prefixed daily loss in sync
    _set("ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS", daily_loss_dollars)
