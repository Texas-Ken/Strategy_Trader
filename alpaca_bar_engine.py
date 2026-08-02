"""
Alpaca BAR engine — 1m pattern + RSI (config bar_pattern).

Paper lane: TRADING_ENV=paper, state in Trading/paper/alpaca_bar_state.json.
Live 871 (2026-07-22): bar_pattern MA9_80 — SMA(9)/SMA(80) cross, long-only.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from strategy_bar import (
    _normalize_pattern,
    bar_bracket_prices,
    bar_stop_exceeds_max_loss,
    evaluate_bar,
)

__version__ = "1.0.12"

logger = logging.getLogger("alpaca_bar_engine")

LANE_LABEL = os.environ.get("ALPACA_BAR_LANE_LABEL", "alpaca-bar-live")
LOOP_SLEEP_SEC = int(os.environ.get("ALPACA_BAR_LOOP_SEC", "60") or 60)
STATE_FILENAME = os.environ.get(
    "ALPACA_BAR_STATE_FILENAME",
    (
        "alpaca_bar_live_state.json"
        if str(os.environ.get("TRADING_ENV", "")).strip().lower() == "live"
        else "alpaca_bar_state.json"
    ),
)
_BAR_CONFIG_NAME = os.environ.get("ALPACA_BAR_CONFIG_FILE", "alpaca_bar.json")

ROOT = Path(__file__).resolve().parent


def _load_bar_config() -> dict[str, Any]:
    path = ROOT / "Config" / _BAR_CONFIG_NAME
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


_BAR_CFG = _load_bar_config()
ET = ZoneInfo("America/New_York")
FRAMEWORK_BASE = float(
    os.environ.get("ALPACA_BAR_FRAMEWORK_BASE") or _BAR_CFG.get("framework_base") or 100000.0
)
_METRICS_START_RAW = str(
    os.environ.get("ALPACA_BAR_METRICS_START_ET") or _BAR_CFG.get("metrics_start_et") or "2026-07-02"
).strip()
METRICS_START_RAW = _METRICS_START_RAW
METRICS_START_ET = date.fromisoformat(_METRICS_START_RAW)
MAX_ORDER_NOTIONAL = float(
    os.environ.get("ALPACA_BAR_MAX_ORDER_NOTIONAL")
    or _BAR_CFG.get("max_order_notional_dollars")
    or 250.0
)
MAX_TRADE_LOSS = float(
    os.environ.get("ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS")
    or os.environ.get("MAX_TRADE_LOSS_DOLLARS")
    or _BAR_CFG.get("max_trade_loss_dollars")
    or 1.0
)
MAX_TRADE_PROFIT = float(
    os.environ.get("BAR_MAX_TRADE_PROFIT_DOLLARS")
    or os.environ.get("ALPACA_BAR_MAX_TRADE_PROFIT_DOLLARS")
    or _BAR_CFG.get("max_trade_profit_dollars")
    or MAX_TRADE_LOSS
)
MIN_STOP_ROOM = float(
    os.environ.get("BAR_MIN_STOP_ROOM_PER_SHARE")
    or _BAR_CFG.get("min_stop_room_dollars_per_share")
    or 0.05
)
MAX_DAILY_LOSS = float(
    os.environ.get("ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS")
    or os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS")
    or _BAR_CFG.get("max_daily_balance_loss_dollars")
    or 1000.0
)
ALLOW_SHORTS = str(
    os.environ.get("ALPACA_BAR_ALLOW_SHORTS", "1" if _BAR_CFG.get("allow_shorts", True) else "0")
).strip().lower() in ("1", "true", "yes")
ALLOW_LONGS = str(
    os.environ.get("BAR_ALLOW_LONGS")
    or os.environ.get("ALPACA_BAR_ALLOW_LONGS", "1")
).strip().lower() in ("1", "true", "yes")
REVERSE_ENTRIES = str(
    os.environ.get("ALPACA_BAR_REVERSE_ENTRIES", "1" if _BAR_CFG.get("reverse_entries") else "0")
).strip().lower() in ("1", "true", "yes")
OPENING_MOVE_MIN = float(
    os.environ.get("ALPACA_BAR_OPENING_MOVE_MIN_PCT") or _BAR_CFG.get("opening_move_min_pct") or 0.20
)
TARGET_RANGE_PCT = float(
    os.environ.get("ALPACA_BAR_TARGET_RANGE_PCT") or _BAR_CFG.get("target_range_pct") or 0.75
)
ZONE_TOLERANCE = float(
    os.environ.get("ALPACA_BAR_ZONE_TOLERANCE_PCT") or _BAR_CFG.get("zone_tolerance_pct") or 0.15
)
MAX_OPEN_POSITIONS = int(
    os.environ.get("ALPACA_BAR_MAX_OPEN_POSITIONS")
    or _BAR_CFG.get("max_open_positions")
    or 3
)
SCAN_DETAIL_LOG_ENABLED = os.environ.get("ARC_SCAN_DETAIL_LOG", "0").strip().lower() in (
    "1",
    "true",
    "yes",
)
_scan_log_state: dict[str, dict[str, Any]] = {}


def _parse_et_time(raw: str, default: dt_time) -> dt_time:
    try:
        parts = str(raw or "").strip().split(":")
        return dt_time(int(parts[0]), int(parts[1]))
    except (ValueError, IndexError):
        return default


_ENTRY_AFTER = _parse_et_time(str(_BAR_CFG.get("entry_after_et") or "10:00"), dt_time(10, 0))
_ENTRY_END = _parse_et_time(str(_BAR_CFG.get("entry_end_et") or "12:00"), dt_time(12, 0))

_BAR_PATTERN = _normalize_pattern(
    str(os.environ.get("BAR_PATTERN") or _BAR_CFG.get("bar_pattern") or "P3").strip()
)

_BAR_EVAL_KW = {
    "allow_shorts": ALLOW_SHORTS,
    "reverse_entries": REVERSE_ENTRIES,
    "entry_after": _ENTRY_AFTER,
    "entry_end": _ENTRY_END,
    "max_trade_loss": MAX_TRADE_LOSS,
    "pattern": _BAR_PATTERN,
}


@dataclass
class Decision:
    action: str
    symbol: str
    qty: int
    side: str
    reason: str
    price: float = 0.0
    stop: float = 0.0
    target: float = 0.0


def default_state_path(settings_dir: str | Path | None = None) -> Path:
    base = Path(settings_dir or os.environ.get("TRADING_SETTINGS_DIR") or ROOT.parent / "Trading" / "paper")
    return base / STATE_FILENAME


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"stops": {}, "ratchet": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("stops", {})
            data.setdefault("ratchet", {})
            return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("state load failed %s: %s", path, exc)
    return {"stops": {}, "ratchet": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    from trader_state_io import atomic_write_json

    atomic_write_json(path, state)


def working_balance(state: dict[str, Any], equity: float) -> float:
    return float(state.get("working_balance") or equity)


def et_today() -> date:
    return datetime.now(ET).date()


def metrics_start_raw() -> str:
    """Ken reset-safe: re-read config/env each call (not import-time freeze)."""
    cfg = _load_bar_config()
    return str(
        os.environ.get("ALPACA_BAR_METRICS_START_ET") or cfg.get("metrics_start_et") or "2026-07-02"
    ).strip()

def metrics_active(on_date: date | None = None) -> bool:
    return (on_date or et_today()) >= date.fromisoformat(metrics_start_raw())


def _record_position_stop(
    state: dict[str, Any],
    symbol: str,
    entry_price: float,
    qty: int,
    *,
    side: str,
    stop_loss: float,
    take_profit: float | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    stops = state.setdefault("stops", {})
    row: dict[str, Any] = {
        "entry": round(entry_price, 4),
        "qty": int(qty),
        "side": str(side).lower(),
        "stop_loss": round(stop_loss, 4),
        "entry_ts": now.isoformat(),
        "entry_date_et": et_today().isoformat(),
    }
    if take_profit is not None:
        row["take_profit"] = round(float(take_profit), 4)
    stops[symbol.upper()] = row
    from symbol_loss_cooldown import note_symbol_opened

    note_symbol_opened(
        state,
        symbol,
        entry_price=float(entry_price),
        qty=int(qty),
        side=str(side).lower(),
    )
    from entry_profit_gate import note_entry_submitted

    note_entry_submitted(state, symbol)


def _clear_position_stop(state: dict[str, Any], symbol: str) -> None:
    sym = symbol.upper()
    stops = state.get("stops")
    if isinstance(stops, dict):
        stops.pop(sym, None)
    ratchet = state.get("ratchet")
    if isinstance(ratchet, dict):
        ratchet.pop(sym, None)


def _post_entry_protection_pass(
    api: Any,
    state: dict[str, Any],
    state_path: Path,
    *,
    dry_run: bool,
) -> None:
    from alpaca_bar_protection import apply_arc_position_protection
    from alpaca_execution import list_positions

    try:
        positions = list_positions(api)
        if not positions:
            return
        apply_arc_position_protection(
            api=api,
            positions=positions,
            state=state,
            dry_run=dry_run,
        )
        from strategy_bar import sync_stop_state_from_positions

        sync_stop_state_from_positions(positions, state)
        save_state(state_path, state)
    except Exception as exc:
        logger.warning("post-entry ARC protection pass failed: %s", exc)


def ensure_framework_state(state: dict[str, Any], *, on_date: date | None = None) -> dict[str, Any]:
    today = on_date or et_today()
    fw = state.setdefault("framework", {})
    if not isinstance(fw, dict):
        fw = {}
        state["framework"] = fw
    fw.setdefault("base", FRAMEWORK_BASE)
    fw["metrics_start_et"] = metrics_start_raw()  # config is source of truth (Ken resets)
    if metrics_active(today) and not fw.get("pinned_et"):
        fw["pinned_et"] = today.isoformat()
        fw["base"] = FRAMEWORK_BASE
        logger.info(
            "Alpaca BAR framework pinned — base=$%.2f metrics_start=%s",
            FRAMEWORK_BASE,
            metrics_start_raw(),
        )
    return fw


def _arc_context(bars_1m: pd.DataFrame) -> tuple[str, float | None]:
    from strategy_arc import (
        area_zone,
        compute_arc_levels,
        opening_move_ok,
        resample_5m,
    )

    levels = compute_arc_levels(bars_1m)
    if levels is None:
        return "-", None
    bars_5m = resample_5m(bars_1m, drop_incomplete=True)
    move_ok, move_pct = opening_move_ok(bars_5m, levels, min_pct=OPENING_MOVE_MIN)
    _ = move_ok
    if not bars_5m.empty:
        price = float(bars_5m.iloc[-1]["close"])
        zone = area_zone(price, levels, tolerance_pct=ZONE_TOLERANCE)
    else:
        zone = "-"
    return zone, move_pct


def _day_closes_5m(bars_1m: pd.DataFrame) -> list[float]:
    from strategy_arc import resample_5m

    bars_5m = resample_5m(bars_1m, drop_incomplete=True)
    if bars_5m.empty or "close" not in bars_5m.columns:
        return []
    return [round(float(c), 4) for c in bars_5m["close"].tail(48).tolist()]


def _signal_from_action(action: str) -> str:
    if action == "enter_long":
        return "BUY"
    if action == "enter_short":
        return "SELL_SHORT"
    if action == "exit_long":
        return "SELL"
    if action == "exit_short":
        return "COVER"
    return "HOLD"


def resolve_arc_scan_outcome(
    symbol: str,
    row: dict[str, Any],
    *,
    held_qty: int,
    held_side: str | None,
    decision: Decision | None,
    dry_run: bool,
    metrics_active_now: bool,
    open_positions: int,
    state: dict[str, Any] | None = None,
    account_equity: float | None = None,
) -> str:
    action = str(row.get("action") or "none")
    if action == "none" and str(row.get("signal") or "") == "NO_DATA":
        return "NO_DATA"
    if not metrics_active_now:
        return "BLOCKED_GO_LIVE"
    if (
        state is not None
        and account_equity is not None
        and held_qty <= 0
        and action in ("enter_long", "enter_short")
    ):
        from trader_contract import daily_loss_lockout_active, ensure_session_start_value

        start_wb = ensure_session_start_value(state, "start_working_balance", account_equity)
        if daily_loss_lockout_active(start_wb, account_equity, limit=MAX_DAILY_LOSS):
            return "BLOCKED_DAILY_LOSS"
    if state is not None and held_qty <= 0 and action in ("enter_long", "enter_short"):
        from ema9_eod import entry_lockout_blocks_entries

        if entry_lockout_blocks_entries(state):
            return "BLOCKED_EOD"
        from symbol_loss_cooldown import symbol_loss_cooldown_active, symbol_session_loss_blocked

        if symbol_loss_cooldown_active(state, symbol):
            return "BLOCKED_LOSS_COOLDOWN"
        if symbol_session_loss_blocked(state, symbol, et_today().isoformat()):
            return "BLOCKED_SYMBOL_SESSION_LOSS"
        from ema9_eod import lane_entries_blocked

        if lane_entries_blocked("871"):
            return "BLOCKED_LANE_OVERRIDE"
        from entry_profit_gate import entry_gate_would_block
        from entry_gate_mark import resolve_entry_gate_mark

        side = "long" if action == "enter_long" else "short"
        bar_px = float(row.get("price") or 0)
        snap = (state.get("entry_spread_gate") or {}).get(str(symbol).upper()) or {}
        if snap.get("status") in ("wide", "inverted"):
            return "BLOCKED_SPREAD"
        mark = resolve_entry_gate_mark(symbol, bar_price=bar_px, alpaca_api=None)
        if mark > 0 and entry_gate_would_block(
            state, symbol=symbol, side=side, mark_price=mark
        ):
            return "BLOCKED_ENTRY_GATE"
    if decision and decision.symbol == symbol:
        if decision.action == "enter":
            return "DRY_RUN_ENTER" if dry_run else "ENTER_SUBMITTED"
        if decision.action == "exit":
            return "DRY_RUN_EXIT" if dry_run else "EXIT_SUBMITTED"
    if held_qty > 0:
        return "HOLD"
    if action in ("enter_long", "enter_short"):
        if open_positions >= MAX_OPEN_POSITIONS:
            return "BLOCKED_MAX_POS"
        if action == "enter_short" and not ALLOW_SHORTS:
            return "BLOCKED_SHORTS"
        return "HOLD"
    return "HOLD"


def should_log_bar_scan_line(
    symbol: str,
    action: str,
    zone: str,
    move: float | None,
    outcome: str,
    held_qty: int,
    held_side: str | None,
    bar_ts: str = "",
) -> bool:
    """Quiet dedupe — log only executed/blocked outcomes; full detail via ARC_SCAN_DETAIL_LOG=1."""
    actionable = str(outcome).startswith(("ENTER", "EXIT", "DRY_RUN", "BLOCKED"))
    move_key = round(float(move), 4) if move is not None else None
    current = {
        "bar_ts": str(bar_ts or ""),
        "action": action,
        "zone": zone,
        "move": move_key,
        "outcome": outcome,
        "held_qty": int(held_qty),
        "held_side": held_side or "flat",
    }
    prev = _scan_log_state.get(symbol)
    _scan_log_state[symbol] = current
    if not SCAN_DETAIL_LOG_ENABLED:
        return actionable
    if prev is None:
        return True
    return prev != current


def log_cycle_scan_lines(
    symbols: list[str],
    signals: dict[str, dict[str, Any]],
    *,
    held_map: dict[str, dict[str, Any]],
    decision: Decision | None,
    dry_run: bool,
    market_open: bool,
    metrics_active_now: bool,
    state: dict[str, Any],
    account_equity: float,
) -> dict[str, str]:
    if not market_open:
        return {}
    open_positions = len(held_map)
    outcomes: dict[str, str] = {}
    for sym in symbols:
        row = signals.get(sym) or {}
        held = held_map.get(sym) or {}
        held_qty = int(held.get("qty") or row.get("held_qty") or 0)
        held_side = str(held.get("side") or row.get("held_side") or "") or None
        outcome = resolve_arc_scan_outcome(
            sym,
            row,
            held_qty=held_qty,
            held_side=held_side,
            decision=decision,
            dry_run=dry_run,
            metrics_active_now=metrics_active_now,
            open_positions=open_positions,
            state=state,
            account_equity=account_equity,
        )
        outcomes[sym] = outcome
        action = str(row.get("action") or "none")
        zone = str(row.get("zone") or "-")
        move = row.get("opening_move_pct")
        move_s = f"{float(move):.1%}" if move is not None else "-"
        bar_ts = str(row.get("bar_ts") or row.get("scan_at") or "")
        if should_log_bar_scan_line(
            sym,
            action,
            zone,
            float(move) if move is not None else None,
            outcome,
            held_qty,
            held_side,
            bar_ts,
        ):
            logger.info(
                "  %s | ARC %s zone=%s move=%s | outcome=%s | %s x%d",
                sym,
                action,
                zone,
                move_s,
                outcome,
                held_side or "flat",
                held_qty,
            )
    return outcomes


def _fetch_bars_1m(api: Any, symbol: str) -> pd.DataFrame:
    from alpaca_data import _normalize_bars_df

    days = int(os.environ.get("ALPACA_BAR_BARS_DAYS", "10") or 10)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    feed = os.environ.get("ALPACA_DATA_FEED", "sip")
    try:
        raw = api.get_bars(
            symbol,
            "1Min",
            start=start.strftime("%Y-%m-%d"),
            end=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            adjustment="raw",
            feed=feed,
        ).df
    except Exception as exc:
        logger.warning("bars failed %s: %s", symbol, exc)
        return pd.DataFrame()
    if raw.empty:
        return pd.DataFrame()
    return _normalize_bars_df(raw)


def scan_symbol(
    api: Any,
    symbol: str,
    *,
    held_side: str | None,
    allow_shorts: bool = ALLOW_SHORTS,
) -> dict[str, Any] | None:
    if _use_schwab_arc_bars():
        from bar_schwab_scan import _scan_one

        kw = dict(_BAR_EVAL_KW)
        kw["allow_shorts"] = allow_shorts
        return _scan_one(symbol, held_side=held_side, eval_kw=kw)

    bars = _fetch_bars_1m(api, symbol)
    row: dict[str, Any] = {"symbol": symbol, "held": bool(held_side), "held_side": held_side, "zone": "-"}
    kw = dict(_BAR_EVAL_KW)
    kw["allow_shorts"] = allow_shorts
    if bars.empty:
        from bar_schwab_scan import _day_closes_for_symbol
        from shared_bar_cache import get_fallback_cached_bars
        from strategy_bar import scan_gate_flags

        stale = get_fallback_cached_bars(symbol)
        row["day_closes"] = _day_closes_for_symbol(symbol, stale)
        if stale is not None and not stale.empty:
            try:
                row["price"] = round(float(stale["close"].iloc[-1]), 4)
            except (TypeError, ValueError, IndexError, KeyError):
                pass
            row.update(
                scan_gate_flags(
                    stale,
                    allow_shorts=allow_shorts,
                    entry_after=kw.get("entry_after"),
                    entry_end=kw.get("entry_end"),
                    pattern=kw.get("pattern"),
                )
            )
            row["action"] = "none"
            row["signal"] = "HOLD"
        else:
            row["action"] = "none"
            row["signal"] = "NO_DATA"
        return row
    row["day_closes"] = _day_closes_5m(bars)
    from strategy_bar import scan_gate_flags

    row.update(
        scan_gate_flags(
            bars,
            allow_shorts=allow_shorts,
            entry_after=kw.get("entry_after"),
            entry_end=kw.get("entry_end"),
            pattern=kw.get("pattern"),
        )
    )
    sig = evaluate_bar(symbol, bars, held_side=held_side, **kw)
    if sig is None:
        row["action"] = "none"
        row["signal"] = "HOLD"
        return row
    row.update(sig.to_dict())
    row["signal"] = _signal_from_action(str(sig.action))
    if bars.index is not None and len(bars.index):
        row["bar_ts"] = str(bars.index[-1])
    return row


def _use_schwab_arc_bars() -> bool:
    """Paper Alpaca has no SIP — always scan via Schwab SIP parity (market_data)."""
    mode = os.environ.get("BAR_DATA_MODE", "auto").strip().lower()
    if mode == "alpaca":
        return False
    if os.environ.get("TRADING_ENV", "").strip().lower() == "paper":
        return True
    return mode in ("auto", "schwab", "sip")


def scan_symbols(
    api: Any,
    symbols: list[str],
    held_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    if _use_schwab_arc_bars():
        from bar_schwab_scan import scan_symbols_parallel
        from config_loader import load_settings

        return scan_symbols_parallel(
            api,
            symbols,
            held_map,
            settings=load_settings(),
            eval_kw=_BAR_EVAL_KW,
        )

    out: list[dict[str, Any]] = []
    for sym in symbols:
        held = held_map.get(sym)
        side = str(held.get("side")) if held else None
        row = scan_symbol(api, sym, held_side=side)
        if row:
            out.append(row)
    return out


def _qty_for_entry(price: float, equity: float) -> int:
    """Price-scaled qty: target notional (default $150), capped by max notional + stop room."""
    from strategy_bar import bar_qty_cap_for_stop_room

    if price <= 0 or equity <= 0:
        return 0
    try:
        target = float(os.environ.get("BAR_TARGET_ORDER_NOTIONAL") or 150)
    except ValueError:
        target = 150.0
    if target <= 0:
        target = min(equity * POSITION_SIZE_PCT, MAX_ORDER_NOTIONAL)
    qty = max(int(min(target, MAX_ORDER_NOTIONAL) / price), 0)
    return bar_qty_cap_for_stop_room(qty, MAX_TRADE_LOSS, min_room_per_share=MIN_STOP_ROOM)


def pick_decision(
    signals: list[dict[str, Any]],
    *,
    api: Any,
    equity: float,
    state: dict[str, Any],
    held_map: dict[str, dict[str, Any]],
) -> Decision | None:
    from ema9_eod import entry_lockout_blocks_entries
    from trader_contract import daily_loss_lockout_active, ensure_session_start_value

    start_wb = ensure_session_start_value(state, "start_working_balance", equity)
    if daily_loss_lockout_active(start_wb, equity, limit=MAX_DAILY_LOSS):
        logger.info(
            "Daily loss lockout — WB down $%.2f (limit $%.2f)",
            start_wb - equity,
            MAX_DAILY_LOSS,
        )
        return None

    # Exits first for held symbols
    for row in signals:
        sym = row["symbol"]
        held = held_map.get(sym)
        if not held:
            continue
        action = str(row.get("action") or "")
        if action in ("exit_long", "exit_short"):
            qty = int(held.get("qty") or 0)
            if qty <= 0:
                continue
            side = "long" if action == "exit_long" else "short"
            return Decision(
                action="exit",
                symbol=sym,
                qty=qty,
                side=side,
                reason=str(row.get("reason") or action),
                price=float(row.get("price") or 0),
            )

    if entry_lockout_blocks_entries(state):
        logger.info("EOD entry lockout — no new BAR entries")
        return None

    if len(held_map) >= MAX_OPEN_POSITIONS:
        return None

    from ema9_eod import lane_entries_blocked

    if lane_entries_blocked("871"):
        logger.info("Lane override — no new BAR entries (eod_overrides)")
        return None

    from symbol_loss_cooldown import (
        prune_expired_cooldowns,
        symbol_loss_cooldown_active,
        symbol_session_loss_blocked,
    )

    prune_expired_cooldowns(state)
    session_et = et_today().isoformat()
    from entry_profit_gate import (
        evaluate_entry_profit_gate,
        sleep_pending_entry_waits,
        sync_entry_gates_for_signals,
    )
    from entry_gate_mark import resolve_entry_gate_mark

    sync_entry_gates_for_signals(state, signals)

    pending_wait: list[dict[str, Any]] = []

    for row in signals:
        action = str(row.get("action") or "")
        if action not in ("enter_long", "enter_short"):
            continue
        sym = row["symbol"]
        if sym in held_map:
            continue
        if symbol_loss_cooldown_active(state, sym):
            continue
        if symbol_session_loss_blocked(state, sym, session_et):
            continue
        price = float(row.get("price") or 0)
        if price <= 0:
            continue
        if action == "enter_short" and not ALLOW_SHORTS:
            continue
        if action == "enter_long" and not ALLOW_LONGS:
            continue
        if action == "enter_short":
            from alpaca_execution import alpaca_account_allows_shorts, alpaca_symbol_shortable

            if not alpaca_account_allows_shorts(api) or not alpaca_symbol_shortable(api, sym):
                continue

        mark = resolve_entry_gate_mark(sym, bar_price=price, alpaca_api=api)
        if mark <= 0:
            continue
        qty = _qty_for_entry(mark, equity)
        if qty <= 0:
            continue
        side = "long" if action == "enter_long" else "short"

        from entry_spread_gate import check_entry_spread

        spread_ok, _spread_detail = check_entry_spread(
            state, symbol=sym, alpaca_api=api
        )
        if not spread_ok:
            continue

        allow, gate_detail = evaluate_entry_profit_gate(
            state, symbol=sym, side=side, mark_price=mark
        )
        if not allow:
            logger.info("entry_gate block %s %s — %s", sym, side, gate_detail)
            if "waiting" in gate_detail.lower():
                pending_wait.append(
                    {
                        "symbol": sym,
                        "side": side,
                        "bar_price": price,
                        "reason": str(row.get("reason") or action),
                        "stop": float(row.get("stop") or 0),
                        "target": float(row.get("target") or 0),
                    }
                )
            continue
        return Decision(
            action="enter",
            symbol=sym,
            qty=qty,
            side=side,
            reason=str(row.get("reason") or action),
            price=mark,
            stop=float(row.get("stop") or 0),
            target=float(row.get("target") or 0),
        )

    if pending_wait:
        sleep_pending_entry_waits(state)
        for item in pending_wait:
            sym = str(item["symbol"])
            side = str(item["side"])
            price = float(item["bar_price"])
            mark = resolve_entry_gate_mark(sym, bar_price=price, alpaca_api=api)
            if mark <= 0:
                continue
            qty = _qty_for_entry(mark, equity)
            if qty <= 0:
                continue
            from entry_spread_gate import check_entry_spread

            spread_ok, _spread_detail = check_entry_spread(
                state, symbol=sym, alpaca_api=api
            )
            if not spread_ok:
                continue
            allow, gate_detail = evaluate_entry_profit_gate(
                state, symbol=sym, side=side, mark_price=mark
            )
            if not allow:
                logger.info("entry_gate block %s %s — %s", sym, side, gate_detail)
                continue
            return Decision(
                action="enter",
                symbol=sym,
                qty=qty,
                side=side,
                reason=str(item["reason"]),
                price=mark,
                stop=float(item["stop"]),
                target=float(item["target"]),
            )
    return None


def _submit_market(
    api: Any,
    side: str,
    symbol: str,
    qty: int,
    *,
    dry_run: bool,
    reason: str,
) -> bool:
    from alpaca_execution import cancel_open_buys, cancel_open_sells, submit_market_order

    if dry_run:
        logger.info("DRY-RUN %s %s x%d — %s", side, symbol, qty, reason)
        return True
    if side.upper() == "SELL":
        cancel_open_sells(api, symbol)
    else:
        cancel_open_buys(api, symbol)
    oid = submit_market_order(api, symbol, side.lower(), qty, dry_run=False)
    if oid:
        try:
            from trader_position_banner import log_trade_submit

            log_trade_submit(
                lane="alpaca871",
                order_side=side,
                symbol=symbol,
                qty=qty,
                reason=reason,
                order_id=str(oid),
            )
        except Exception:
            pass
    return bool(oid)


def _submit_bracket(
    api: Any,
    decision: Decision,
    *,
    dry_run: bool,
) -> tuple[float, float, float] | None:
    from alpaca_execution import list_positions
    from bar_entry_fill import FillBracketResult, alpaca_bar_entry_with_fill_bracket

    def _fetch() -> list[dict[str, Any]]:
        return list_positions(api)

    def _market(side: str, symbol: str, qty: int, *, reason: str) -> bool:
        return _submit_market(
            api,
            side,
            symbol,
            qty,
            dry_run=False,
            reason=reason,
        )

    result = alpaca_bar_entry_with_fill_bracket(
        api,
        symbol=decision.symbol,
        side=decision.side,
        qty=decision.qty,
        signal_price=float(decision.price),
        max_trade_loss=MAX_TRADE_LOSS,
        submit_market=_market,
        fetch_positions=_fetch,
        dry_run=dry_run,
        reason=decision.reason,
    )
    if result is None:
        return None
    assert isinstance(result, FillBracketResult)
    return result.stop_loss, result.take_profit, result.entry_fill


def run_once(
    settings: dict[str, Any],
    *,
    dry_run: bool = True,
    state_path: Path | None = None,
) -> dict[str, Any]:
    from alpaca_execution import build_api, fetch_account, list_positions
    from schwab_data import is_us_equity_rth
    from trader_console_pulse import end_tty_pulse_line
    from watchlist_alpaca_bar import symbols_alpaca_bar

    end_tty_pulse_line()
    symbols = symbols_alpaca_bar()
    if not symbols:
        return {"note": "no symbols", "lane": LANE_LABEL, "market_open": is_us_equity_rth()}

    if state_path is None:
        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))

    state = load_state(state_path)
    ensure_framework_state(state)
    api = build_api(settings)
    acct = fetch_account(api)
    positions = list_positions(api)
    held_map = {p["symbol"]: p for p in positions}
    equity = float(acct.get("equity") or 0)
    lane_equity = working_balance(state, equity)
    if "working_balance" not in state:
        state["working_balance"] = lane_equity

    from ema9_eod import handle_eod_flatten_alpaca, refresh_eod_flags

    refresh_eod_flags(state)
    eod_out = handle_eod_flatten_alpaca(api, positions, state, dry_run=dry_run)
    if eod_out is not None:
        save_state(state_path, state)
        eod_out.update(
            {
                "lane": LANE_LABEL,
                "equity": equity,
                "working_balance": lane_equity,
                "framework_base": FRAMEWORK_BASE,
                "metrics_start_et": metrics_start_raw(),
                "metrics_active": metrics_active(),
                "market_open": is_us_equity_rth(),
                "positions": len(positions),
            }
        )
        _publish_alpaca_bar_dashboard(quiet=True)
        return eod_out

    signals_list = scan_symbols(api, symbols, held_map)
    signals = {s["symbol"]: s for s in signals_list}
    state["signals"] = signals
    save_state(state_path, state)

    market_open = is_us_equity_rth()
    metrics_on = metrics_active()
    decision: Decision | None = None
    if market_open and metrics_on:
        for sym, pos in held_map.items():
            stops = state.get("stops") or {}
            entry = float(pos.get("entry_price") or pos.get("avg_price") or 0)
            qty = int(pos.get("qty") or 0)
            side = str(pos.get("side") or "long")
            if entry <= 0 or qty <= 0:
                continue
            row = stops.get(sym.upper()) or {}
            existing_sl = float(row.get("stop_loss") or 0)
            sl, tp = bar_bracket_prices(
                side=side,
                entry=entry,
                stop=0.0,
                target=0.0,
                qty=qty,
                max_trade_loss=MAX_TRADE_LOSS,
                max_trade_profit=MAX_TRADE_PROFIT,
            )
            if sym.upper() not in stops or bar_stop_exceeds_max_loss(
                side, entry, qty, existing_sl, MAX_TRADE_LOSS
            ):
                _record_position_stop(
                    state, sym, entry, qty, side=side, stop_loss=sl, take_profit=tp
                )

        if positions and not dry_run:
            from alpaca_bar_protection import apply_arc_position_protection

            floor = apply_arc_position_protection(
                api=api,
                positions=positions,
                state=state,
                dry_run=dry_run,
            )
            if floor is not None:
                sym, qty, _px, reason, close_side = floor
                ok = _submit_market(
                    api,
                    close_side,
                    sym,
                    qty,
                    dry_run=False,
                    reason=reason,
                )
                if ok:
                    _clear_position_stop(state, sym)
                    if not dry_run:
                        held = held_map.get(sym) or {}
                        from symbol_loss_cooldown import record_symbol_round_trip

                        record_symbol_round_trip(
                            state,
                            sym,
                            entry_price=float(
                                held.get("entry_price") or held.get("avg_price") or 0
                            ),
                            exit_price=float(_px or 0),
                            qty=int(qty or 0),
                            side=str(held.get("side") or "long"),
                            session_date_et=et_today().isoformat(),
                        )
                save_state(state_path, state)
                out_floor: dict[str, Any] = {
                    "lane": LANE_LABEL,
                    "equity": equity,
                    "working_balance": lane_equity,
                    "framework_base": FRAMEWORK_BASE,
                    "metrics_start_et": metrics_start_raw(),
                    "metrics_active": metrics_on,
                    "market_open": market_open,
                    "signals": signals,
                    "positions": len(positions),
                    "note": "profit_floor_exit",
                    "executed": ok,
                    "dry_run": dry_run,
                }
                _publish_alpaca_bar_dashboard(quiet=True)
                return out_floor

        from symbol_loss_cooldown import sync_loss_cooldowns_from_held
        from trader_position_banner import sync_position_banners

        sync_loss_cooldowns_from_held(state, held_map)
        sync_position_banners(state, held_map, lane=LANE_LABEL)

        decision = pick_decision(
            signals_list, api=api, equity=lane_equity, state=state, held_map=held_map,
        )

    scan_outcomes = log_cycle_scan_lines(
        symbols,
        signals,
        held_map=held_map,
        decision=decision,
        dry_run=dry_run,
        market_open=market_open,
        metrics_active_now=metrics_on,
        state=state,
        account_equity=lane_equity,
    )

    out: dict[str, Any] = {
        "lane": LANE_LABEL,
        "equity": equity,
        "working_balance": lane_equity,
        "framework_base": FRAMEWORK_BASE,
        "metrics_start_et": metrics_start_raw(),
        "metrics_active": metrics_on,
        "market_open": market_open,
        "signals": signals,
        "scan_outcomes": scan_outcomes,
        "positions": len(positions),
        "dry_run": dry_run,
    }

    if not market_open:
        save_state(state_path, state)
        out["note"] = "market closed"
        _publish_alpaca_bar_dashboard(quiet=True)
        return out

    if not metrics_on:
        out["note"] = f"framework starts {metrics_start_raw()} (base ${FRAMEWORK_BASE:,.0f})"
        _publish_alpaca_bar_dashboard(quiet=True)
        return out

    if decision is None:
        save_state(state_path, state)
        out["note"] = "no action"
        _publish_alpaca_bar_dashboard(quiet=True)
        return out

    notional = round(float(decision.qty) * float(decision.price or 0), 2)
    out["decision"] = {
        "action": decision.action,
        "symbol": decision.symbol,
        "side": decision.side,
        "qty": decision.qty,
        "reason": decision.reason,
        "notional": notional,
    }

    if decision.action == "exit":
        close_side = "BUY" if decision.side == "short" else "SELL"
        ok = _submit_market(
            api,
            close_side,
            decision.symbol,
            decision.qty,
            dry_run=dry_run,
            reason=decision.reason,
        )
        if ok and not dry_run:
            _clear_position_stop(state, decision.symbol)
            held = held_map.get(decision.symbol) or {}
            from symbol_loss_cooldown import record_symbol_round_trip

            record_symbol_round_trip(
                state,
                decision.symbol,
                entry_price=float(held.get("entry_price") or held.get("avg_price") or 0),
                exit_price=float(decision.price or 0),
                qty=int(decision.qty or 0),
                side=str(decision.side or "long"),
                session_date_et=et_today().isoformat(),
            )
            save_state(state_path, state)
        out["executed"] = ok
        out["note"] = "exit" if ok else "exit_failed"
        _publish_alpaca_bar_dashboard(quiet=True)
        return out

    bracket = _submit_bracket(api, decision, dry_run=dry_run)
    if bracket:
        stop_loss, take_profit, entry_fill = bracket
        _record_position_stop(
            state,
            decision.symbol,
            entry_fill,
            decision.qty,
            side=decision.side,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        save_state(state_path, state)
        if not dry_run:
            _post_entry_protection_pass(api, state, state_path, dry_run=dry_run)
    out["executed"] = bool(bracket)
    out["note"] = "entry" if bracket else "entry_failed"
    _publish_alpaca_bar_dashboard(quiet=True)
    return out


def _publish_alpaca_bar_dashboard(*, quiet: bool = True) -> None:
    if os.environ.get("ALPACA_BAR_DASHBOARD_PUBLISH", "1").strip().lower() in (
        "0",
        "false",
        "no",
    ):
        return
    try:
        import importlib
        import sys
        from pathlib import Path

        scripts = Path(__file__).resolve().parent / "Scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        if LANE_LABEL in ("alpaca-arc-live", "alpaca-bar-live"):
            import alpaca_arc_live_dashboard_publish as core
            import alpaca_bar_live_dashboard_publish as pub
            import schwab_broker_pl

            importlib.reload(schwab_broker_pl)
            importlib.reload(core)
            importlib.reload(pub)
            pub.publish_alpaca_bar_live_feed(quiet=quiet)
        else:
            import alpaca_bar_dashboard_publish as pub

            importlib.reload(pub)
            pub.publish_alpaca_bar_feed(quiet=quiet)
    except Exception as exc:
        logger.warning("Alpaca 871 CMA feed publish failed: %s", exc)


def log_startup_status(
    ctx: dict[str, Any],
    *,
    dry_run: bool,
    loop: bool,
    sleep_sec: int,
) -> None:
    from trader_contract import POSITION_SIZE_PCT
    from trader_startup_banner import (
        bar_strategy_rows,
        bar_strategy_section_title,
        portfolio_rows,
        print_startup_summary,
        runtime_rows,
        system_status_rows,
    )
    from watchlist_alpaca_bar import symbols_alpaca_bar, watchlist_alpaca_bar_path

    mode = "DRY-RUN" if dry_run else ("LIVE" if os.environ.get("TRADING_ENV", "paper") == "live" else "PAPER")
    syms = symbols_alpaca_bar()
    acct = ctx.get("acct") or {}
    env = os.environ.get("TRADING_ENV", "paper").strip().lower()
    if env == "live":
        env_label = f"Alpaca 871 {_BAR_PATTERN}"
        account = str(acct.get("account_number") or "···871")
    else:
        env_label = f"Paper {_BAR_PATTERN}"
        account = "WQA (paper)"
        # Paper BAR logs: alphabetical display (live 871 keeps ranked top-4 order)
        syms = sorted(syms)
    sections: list[tuple[str, list[tuple[str, str]]]] = [
        ("SYSTEM STATUS", system_status_rows(mode=mode, settings_dir=os.environ.get("TRADING_SETTINGS_DIR", ""), account=account)),
        (
            bar_strategy_section_title(_BAR_PATTERN),
            bar_strategy_rows(
                pattern=_BAR_PATTERN,
                entry_after=_ENTRY_AFTER.strftime("%H:%M"),
                entry_end=_ENTRY_END.strftime("%H:%M"),
                allow_shorts=ALLOW_SHORTS,
                max_open=MAX_OPEN_POSITIONS,
                max_order=MAX_ORDER_NOTIONAL,
                max_trade_loss=MAX_TRADE_LOSS,
                max_daily_loss=MAX_DAILY_LOSS,
                position_size_pct=POSITION_SIZE_PCT,
            ),
        ),
        (
            "PORTFOLIO",
            portfolio_rows(
                watchlist=str(watchlist_alpaca_bar_path()),
                symbols=syms,
                framework_base=FRAMEWORK_BASE,
                metrics_start=metrics_start_raw(),
            ),
        ),
        (
            "RUNTIME",
            runtime_rows(
                loop=loop,
                sleep_sec=sleep_sec,
                account_line=(
                    f"{ctx.get('account_type') or 'ALPACA'} | "
                    f"{acct.get('account_number') or account} | equity "
                    f"${float(ctx.get('equity') or acct.get('equity') or 0):,.2f}"
                ),
            ),
        ),
    ]
    print_startup_summary(
        version=__version__,
        lane=LANE_LABEL,
        env_label=env_label,
        sections=sections,
    )


def fetch_account_context(settings: dict[str, Any], *, state_path: Path | None = None) -> dict[str, Any]:
    from alpaca_execution import build_api, fetch_account, list_positions

    if state_path is None:
        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    state = load_state(state_path)
    api = build_api(settings)
    acct = fetch_account(api)
    positions = list_positions(api)
    equity = float(acct.get("equity") or 0)
    lane_equity = working_balance(state, equity)
    ensure_framework_state(state)
    return {
        "api": api,
        "acct": acct,
        "positions": positions,
        "equity": equity,
        "account_type": "ALPACA",
        "working_balance": lane_equity,
        "metrics_active": metrics_active(),
        "framework_base": FRAMEWORK_BASE,
        "metrics_start_et": metrics_start_raw(),
        "state": state,
        "state_path": state_path,
    }


def market_closed_heartbeat() -> None:
    from trader_console_pulse import market_closed_heartbeat as _pulse

    _pulse(version=__version__, logger=logger)
