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

__version__ = "1.5.1"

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
    "BAR_MAX_SYMBOLS": "8",
    "RATCHET_MIN_REPLACE_SEC": "2",
    # Broker-prefixed aliases (engines still read these) — same values.
    "SCHWAB_PROFIT_ARM_DOLLARS": "0.25",
    "SCHWAB_PROFIT_LOCK_DOLLARS": "0.25",
    "SCHWAB_PROFIT_FLOOR": "0",
    "SCHWAB_TIME_RATCHET": "1",
    "SCHWAB_TIME_RATCHET_STEP_PER_SHARE": "0.01",
    "SCHWAB_TIME_RATCHET_INTERVAL_SEC": "2",
    "SCHWAB_PROFIT_FLOOR_MIN_HOLD_SEC": "0",
    "SCHWAB_RATCHET_POLL_SEC": "2",
    "SCHWAB_QUOTE_POLL_SEC": "1",
    "ALPACA_PROFIT_ARM_DOLLARS": "0.25",
    "ALPACA_PROFIT_LOCK_DOLLARS": "0.25",
    "ALPACA_PROFIT_FLOOR": "0",
    "ALPACA_TIME_RATCHET": "1",
    "ALPACA_TIME_RATCHET_STEP_PER_SHARE": "0.01",
    "ALPACA_TIME_RATCHET_INTERVAL_SEC": "2",
    "ALPACA_PROFIT_FLOOR_MIN_HOLD_SEC": "0",
    "ALPACA_RATCHET_POLL_SEC": "2",
    "ALPACA_QUOTE_POLL_SEC": "1",
    "ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS": "0.5",
    "ALPACA_BAR_MAX_ORDER_NOTIONAL": "250",
    # Ken 2026-08-06 option C: no BE raise until arm ($0.25 / $0.40).
    "CMA_BE_AFTER_GREEN_DOLLARS": "0",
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


def apply_038_871_parity_overlays(*, entry_max_price: str = "20") -> None:
    """038/871 live overlays after Package C defaults (longs ON, $20 cap, $0.20 spread, arm $0.25)."""
    os.environ["BAR_ALLOW_LONGS"] = "1"
    os.environ["ALPACA_BAR_ALLOW_LONGS"] = "1"
    os.environ["ENTRY_MAX_PRICE"] = str(entry_max_price)
    os.environ["MAX_SPREAD_DOLLARS"] = "0.20"
    os.environ["ENTRY_SPREAD_GATE"] = "1"
    os.environ["ALPACA_PROFIT_ARM_DOLLARS"] = "0.25"
    os.environ["ALPACA_PROFIT_LOCK_DOLLARS"] = "0.25"
    os.environ["ALPACA_TIME_RATCHET_INTERVAL_SEC"] = "2"
    # Force Package C size/TP even if cmd/env pre-set higher paper values.
    os.environ["BAR_MAX_TRADE_PROFIT_DOLLARS"] = CMA_STRATEGY_DEFAULTS["BAR_MAX_TRADE_PROFIT_DOLLARS"]
    os.environ["BAR_TARGET_ORDER_NOTIONAL"] = CMA_STRATEGY_DEFAULTS["BAR_TARGET_ORDER_NOTIONAL"]
    os.environ["BAR_MAX_ORDER_NOTIONAL"] = CMA_STRATEGY_DEFAULTS["BAR_MAX_ORDER_NOTIONAL"]
    os.environ["ALPACA_BAR_MAX_ORDER_NOTIONAL"] = CMA_STRATEGY_DEFAULTS["ALPACA_BAR_MAX_ORDER_NOTIONAL"]
    os.environ["CMA_BE_AFTER_GREEN_DOLLARS"] = CMA_STRATEGY_DEFAULTS["CMA_BE_AFTER_GREEN_DOLLARS"]


def apply_paper_lift_038_sim(root: Path) -> None:
    """Paper Lift = faithful 038 Package C clone (shared Alpaca paper acct — one lane at a time)."""
    apply_alpaca_cma_lane(
        root=root,
        watchlist=root / "Config" / "symbols_watchlist_bar_paper_lift.json",
        config_file="alpaca_bar_paper_a.json",
        state_filename="alpaca_bar_paper_a_state.json",
        lane_label="alpaca-bar-paper-lift",
        allow_shorts=True,
        max_open=3,
        daily_loss_dollars="25",
        framework_base="100000",
        metrics_start_et="2026-08-03",
        session_stem="alpaca_bar_paper_lift_trader",
        archive_tag="alpaca_bar_paper_lift",
        trading_env="paper",
        settings_dir=root.parent / "Trading" / "paper",
    )
    os.environ["BAR_PATTERN"] = "MA10_80"
    os.environ["ALPACA_BAR_DASHBOARD_KEY"] = "alpaca-arc-paper-lift-data.json"
    os.environ["ALPACA_BAR_POSITION_QUOTES_KEY"] = "alpaca-arc-paper-lift-position-quotes.json"
    apply_038_871_parity_overlays()
    os.environ["BAR_QTY_OFFSET"] = "0"  # Lift stays base size; Control uses +1
    # Ken 2026-08-08: PM vs prior-RTH scenario entry gate (paper trial).
    os.environ["ENTRY_PM_SCENARIO_GATE"] = "1"
    # Ken 2026-08-07 paper trial: after 10m, market-exit if UPL > $0.01; else leave alone.
    os.environ["ALPACA_GREEN_EXIT_AFTER_SEC"] = "600"
    os.environ["ALPACA_GREEN_EXIT_MIN_UPL"] = "0.01"
    os.environ["CMA_GREEN_EXIT_AFTER_SEC"] = "600"
    os.environ["CMA_GREEN_EXIT_MIN_UPL"] = "0.01"


def apply_live_framework_caps() -> None:
    """Ken 2026-08-21: all live CMA — Maximum Order $300, Max Open Trade Value $600, daily $25.

    Call after size/strategy overlays so these caps win. Does not change paper.
    """
    os.environ["BAR_TARGET_ORDER_NOTIONAL"] = "150"
    os.environ["BAR_MAX_ORDER_NOTIONAL"] = "300"
    os.environ["ALPACA_BAR_MAX_ORDER_NOTIONAL"] = "300"
    os.environ["MAX_DAILY_BALANCE_LOSS_DOLLARS"] = "25"
    os.environ["ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS"] = "25"
    os.environ["CMA_MAX_DEPLOYED_NOTIONAL"] = "600"
    for lane in ("038", "418"):
        prefix = f"SCHWAB_{lane}_BAR"
        os.environ[f"{prefix}_MAX_ORDER_NOTIONAL"] = "300"
        os.environ[f"{prefix}_MAX_DAILY_LOSS_DOLLARS"] = "25"


def apply_cma_live_3x_size(*, lane: str | None = None) -> None:
    """Ken 2026-08-14: 3× size — live 038/418/871 + Paper Control (871 sim).

    Call AFTER lane arm/spike overlays so size 3× still applies. Ken 2026-08-17:
    arm/lock pin **$0.50** on 038/871/418 (not 3× $0.75 / $1.20).

    Ken 2026-08-20: **live** 038/871 runners call ``apply_038_871_418_emulate_2x``
    instead. Paper Control calls ``apply_paper_live_align_5x``. This helper remains
    for 418 size math. Ken 2026-08-21: live framework caps ($300/$600/$25) applied after.
    """
    lane_s = str(lane or "").strip().lower()
    # Ken 2026-08-17: per-trade loss cap back to $0.50 on 038 and 871. Paper Control passes
    # lane="871" (it is the 871 sim) so it follows 871 and the control comparison stays valid.
    # 418 is agent-owned and stays at the 3x $1.50.
    trade_loss = "0.5" if lane_s in ("038", "871") else "1.5"
    stop_room = "0.0166" if lane_s in ("038", "871") else "0.05"
    os.environ["MAX_TRADE_LOSS_DOLLARS"] = trade_loss
    os.environ["ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS"] = trade_loss
    os.environ["BAR_TARGET_ORDER_NOTIONAL"] = "450"
    os.environ["BAR_MAX_ORDER_NOTIONAL"] = "900"
    os.environ["ALPACA_BAR_MAX_ORDER_NOTIONAL"] = "900"
    os.environ["BAR_MAX_TRADE_PROFIT_DOLLARS"] = "2.25"  # Package C $0.75 × 3
    os.environ["MAX_DAILY_BALANCE_LOSS_DOLLARS"] = "75"
    os.environ["ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS"] = "75"
    os.environ["BAR_MIN_STOP_ROOM_PER_SHARE"] = stop_room
    os.environ["BAR_CAP_AUDIT_THRESHOLD"] = f"-{trade_loss}"
    for key in (
        "SCHWAB_PROFIT_ARM_DOLLARS",
        "SCHWAB_PROFIT_LOCK_DOLLARS",
        "ALPACA_PROFIT_ARM_DOLLARS",
        "ALPACA_PROFIT_LOCK_DOLLARS",
    ):
        raw = str(os.environ.get(key, "")).strip()
        if not raw:
            continue
        try:
            os.environ[key] = str(round(float(raw) * 3.0, 2))
        except ValueError:
            pass
    if lane_s in ("038", "418", "871"):
        os.environ["SCHWAB_PROFIT_ARM_DOLLARS"] = "0.5"
        os.environ["SCHWAB_PROFIT_LOCK_DOLLARS"] = "0.5"
        os.environ["ALPACA_PROFIT_ARM_DOLLARS"] = "0.5"
        os.environ["ALPACA_PROFIT_LOCK_DOLLARS"] = "0.5"
    if lane_s in ("038", "418"):
        prefix = f"SCHWAB_{lane_s}_BAR"
        os.environ[f"{prefix}_MAX_TRADE_LOSS_DOLLARS"] = trade_loss
        os.environ[f"{prefix}_MAX_ORDER_NOTIONAL"] = "900"
        os.environ[f"{prefix}_MAX_DAILY_LOSS_DOLLARS"] = "75"
        os.environ[f"{prefix}_MAX_TRADE_PROFIT_DOLLARS"] = "2.25"
    if lane_s in ("038", "418", "871"):
        apply_live_framework_caps()


def apply_038_871_418_emulate_2x(*, lane: str) -> None:
    """Ken 2026-08-20: 038/871 emulate 418 strategy at **2× 418 share count**.

    418 baseline ≈ 30 sh ($1.50 loss / $0.05 room). 2× → ≈ 60 sh ($3.00 / $0.05).
    Forces MA8_90 + 418 spike/spread/price-cap (runners point watchlists at 418 book).

    038 remains long-only at the broker (CASH); 871 keeps L+S like 418.
    Ken 2026-08-21: live framework caps ($300 / $600 / $25) applied after.
    """
    lane_s = str(lane or "").strip().lower()
    if lane_s not in ("038", "871"):
        raise ValueError(f"apply_038_871_418_emulate_2x only for 038/871, got {lane!r}")

    os.environ["BAR_PATTERN"] = "MA8_90"
    os.environ["ENTRY_SPIKE_FILTER"] = "1"
    os.environ["ENTRY_SPIKE_MIN_REL_RANGE"] = "1.5"
    os.environ["ENTRY_SPIKE_MIN_RVOL"] = "1.5"
    os.environ["ENTRY_MAX_PRICE"] = "15"
    os.environ["MAX_SPREAD_DOLLARS"] = "0.08"
    os.environ["ENTRY_SPREAD_GATE"] = "1"
    os.environ["BAR_MAX_SYMBOLS"] = "4"
    os.environ["BAR_ALLOW_LONGS"] = "1"

    trade_loss = "3.0"
    stop_room = "0.05"
    os.environ["MAX_TRADE_LOSS_DOLLARS"] = trade_loss
    os.environ["ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS"] = trade_loss
    os.environ["BAR_TARGET_ORDER_NOTIONAL"] = "900"
    os.environ["BAR_MAX_ORDER_NOTIONAL"] = "1800"
    os.environ["ALPACA_BAR_MAX_ORDER_NOTIONAL"] = "1800"
    os.environ["BAR_MAX_TRADE_PROFIT_DOLLARS"] = "4.50"
    os.environ["MAX_DAILY_BALANCE_LOSS_DOLLARS"] = "75"
    os.environ["ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS"] = "75"
    os.environ["BAR_MIN_STOP_ROOM_PER_SHARE"] = stop_room
    os.environ["BAR_CAP_AUDIT_THRESHOLD"] = f"-{trade_loss}"

    os.environ["SCHWAB_PROFIT_ARM_DOLLARS"] = "0.5"
    os.environ["SCHWAB_PROFIT_LOCK_DOLLARS"] = "0.5"
    os.environ["ALPACA_PROFIT_ARM_DOLLARS"] = "0.5"
    os.environ["ALPACA_PROFIT_LOCK_DOLLARS"] = "0.5"

    if lane_s == "038":
        os.environ["SCHWAB_038_BAR_ALLOW_LONGS"] = "1"
        os.environ["SCHWAB_038_BAR_ALLOW_SHORTS"] = "0"
        os.environ["SCHWAB_038_BAR_MAX_OPEN_POSITIONS"] = "1"
        prefix = "SCHWAB_038_BAR"
        os.environ[f"{prefix}_MAX_TRADE_LOSS_DOLLARS"] = trade_loss
        os.environ[f"{prefix}_MAX_ORDER_NOTIONAL"] = "1800"
        os.environ[f"{prefix}_MAX_DAILY_LOSS_DOLLARS"] = "75"
        os.environ[f"{prefix}_MAX_TRADE_PROFIT_DOLLARS"] = "4.50"
    else:
        os.environ["ALPACA_BAR_ALLOW_LONGS"] = "1"
        os.environ["ALPACA_BAR_ALLOW_SHORTS"] = "1"
        os.environ["ALPACA_BAR_MAX_OPEN_POSITIONS"] = "1"

    apply_live_framework_caps()


def apply_paper_control_option_b_size() -> None:
    """Deprecated — Paper Control uses apply_paper_live_align_5x (Ken 2026-08-20).

    Kept for older tests/scripts that still import the name.
    """
    apply_paper_live_align_5x()


def apply_paper_live_align_5x() -> None:
    """Ken 2026-08-20: Paper Control = live 871/418 strategy at **5× 418 size**.

    418 baseline ≈ 30 sh ($1.50 / $0.05, notional 450/900, daily $75, TP $2.25).
    5× → ≈ 150 sh ($7.50 / $0.05), Maximum Order $4500, target $2250, daily $375, TP $11.25.
    Strategy matches live emulate: MA8_90, spike ON 1.5, spread $0.08, price cap $15, max_open 1, L+S.
    """
    os.environ["BAR_PATTERN"] = "MA8_90"
    os.environ["ENTRY_SPIKE_FILTER"] = "1"
    os.environ["ENTRY_SPIKE_MIN_REL_RANGE"] = "1.5"
    os.environ["ENTRY_SPIKE_MIN_RVOL"] = "1.5"
    os.environ["ENTRY_MAX_PRICE"] = "15"
    os.environ["MAX_SPREAD_DOLLARS"] = "0.08"
    os.environ["ENTRY_SPREAD_GATE"] = "1"
    os.environ["BAR_MAX_SYMBOLS"] = "4"
    os.environ["BAR_ALLOW_LONGS"] = "1"
    os.environ["ALPACA_BAR_ALLOW_LONGS"] = "1"
    os.environ["ALPACA_BAR_ALLOW_SHORTS"] = "1"
    os.environ["ALPACA_BAR_MAX_OPEN_POSITIONS"] = "1"

    trade_loss = "7.5"
    stop_room = "0.05"
    os.environ["MAX_TRADE_LOSS_DOLLARS"] = trade_loss
    os.environ["ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS"] = trade_loss
    os.environ["BAR_TARGET_ORDER_NOTIONAL"] = "2250"
    os.environ["BAR_MAX_ORDER_NOTIONAL"] = "4500"
    os.environ["ALPACA_BAR_MAX_ORDER_NOTIONAL"] = "4500"
    os.environ["BAR_MAX_TRADE_PROFIT_DOLLARS"] = "11.25"
    os.environ["MAX_DAILY_BALANCE_LOSS_DOLLARS"] = "375"
    os.environ["ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS"] = "375"
    os.environ["BAR_MIN_STOP_ROOM_PER_SHARE"] = stop_room
    os.environ["BAR_CAP_AUDIT_THRESHOLD"] = f"-{trade_loss}"

    os.environ["SCHWAB_PROFIT_ARM_DOLLARS"] = "0.5"
    os.environ["SCHWAB_PROFIT_LOCK_DOLLARS"] = "0.5"
    os.environ["ALPACA_PROFIT_ARM_DOLLARS"] = "0.5"
    os.environ["ALPACA_PROFIT_LOCK_DOLLARS"] = "0.5"


def apply_paper_control_871_sim(root: Path) -> None:
    """Paper WQA = live 871 strategy at 5× 418 size (Ken 2026-08-20).

    Lift retired. No PM gate / green-exit trials. Exclusive WQA account.
    """
    apply_alpaca_cma_lane(
        root=root,
        watchlist=root / "Config" / "symbols_watchlist_bar_paper_control.json",
        config_file="alpaca_bar_paper_b.json",
        state_filename="alpaca_bar_paper_b_state.json",
        lane_label="alpaca-bar-paper-control",
        allow_shorts=True,
        max_open=1,
        daily_loss_dollars="375",
        framework_base="100000",
        metrics_start_et="2026-08-03",
        session_stem="alpaca_bar_paper_control_trader",
        archive_tag="alpaca_bar_paper_control",
        trading_env="paper",
        settings_dir=root.parent / "Trading" / "paper",
    )
    os.environ["ALPACA_BAR_DASHBOARD_KEY"] = "alpaca-arc-paper-control-data.json"
    os.environ["ALPACA_BAR_POSITION_QUOTES_KEY"] = "alpaca-arc-paper-control-position-quotes.json"
    # Strip paper trial knobs — live 871 has neither.
    os.environ["ENTRY_PM_SCENARIO_GATE"] = "0"
    os.environ["ALPACA_GREEN_EXIT_AFTER_SEC"] = "0"
    os.environ["ALPACA_GREEN_EXIT_MIN_UPL"] = "0"
    os.environ["CMA_GREEN_EXIT_AFTER_SEC"] = "0"
    os.environ["CMA_GREEN_EXIT_MIN_UPL"] = "0"
    os.environ["BAR_QTY_OFFSET"] = "0"
    os.environ["ALPACA_BAR_LOOP_SEC"] = "60"
    os.environ["PAPER_FORCE_EXCLUSIVE"] = "1"
    # Strategy + 5× size (overrides Package C setdefaults from apply_alpaca_cma_lane).
    apply_paper_live_align_5x()
