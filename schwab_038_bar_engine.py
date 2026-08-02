"""
Schwab 3-bar live engine — 3 consecutive 1m bars + RSI (account ···038).

Long + short with Schwab TRIGGER+OCO brackets. Bars via market_data SIP parity.
Intrabar profit ratchet via schwab_bar_protection (EMA9 parity).
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from strategy_bar import (
    _normalize_pattern,
    bar_bracket_prices,
    bar_stop_exceeds_max_loss,
    evaluate_bar,
)

__version__ = "1.0.5"

logger = logging.getLogger("schwab_038_bar")

_cash_short_warned = False

ET = ZoneInfo("America/New_York")
_ROOT = Path(__file__).resolve().parent
_CONFIG_PATH = _ROOT / "Config" / "schwab_038_bar.json"

ACCOUNT_SUFFIX = os.environ.get("SCHWAB_038_ACCOUNT_SUFFIX", "038").strip()
LOOP_SLEEP_SEC = int(os.environ.get("SCHWAB_038_LOOP_SEC", "60"))
STATE_FILENAME = "schwab_038_bar_state.json"


def _load_config() -> dict[str, Any]:
    if _CONFIG_PATH.is_file():
        try:
            data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("038 BAR config read failed: %s", exc)
    return {}


_CFG = _load_config()
FRAMEWORK_BASE = float(os.environ.get("SCHWAB_038_FRAMEWORK_BASE") or _CFG.get("framework_base") or 2400.0)
_METRICS_START_RAW = str(
    os.environ.get("SCHWAB_038_METRICS_START_ET") or _CFG.get("metrics_start_et") or "2026-06-29"
).strip()
METRICS_START_RAW = _METRICS_START_RAW
METRICS_START_ET = date.fromisoformat(_METRICS_START_RAW)
MAX_ORDER_NOTIONAL = float(
    os.environ.get("BAR_MAX_ORDER_NOTIONAL")
    or os.environ.get("SCHWAB_038_BAR_MAX_ORDER_NOTIONAL")
    or _CFG.get("max_order_notional_dollars")
    or 250.0
)
MAX_TRADE_LOSS = float(
    os.environ.get("SCHWAB_038_BAR_MAX_TRADE_LOSS_DOLLARS")
    or os.environ.get("MAX_TRADE_LOSS_DOLLARS")
    or _CFG.get("max_trade_loss_dollars")
    or 1.0
)
MAX_TRADE_PROFIT = float(
    os.environ.get("BAR_MAX_TRADE_PROFIT_DOLLARS")
    or os.environ.get("SCHWAB_038_BAR_MAX_TRADE_PROFIT_DOLLARS")
    or _CFG.get("max_trade_profit_dollars")
    or MAX_TRADE_LOSS
)
MIN_STOP_ROOM = float(
    os.environ.get("BAR_MIN_STOP_ROOM_PER_SHARE")
    or _CFG.get("min_stop_room_dollars_per_share")
    or 0.05
)
MAX_DAILY_LOSS = float(
    os.environ.get("SCHWAB_038_BAR_MAX_DAILY_LOSS_DOLLARS")
    or os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS")
    or _CFG.get("max_daily_balance_loss_dollars")
    or 25.0
)
ALLOW_SHORTS = str(
    os.environ.get("SCHWAB_038_BAR_ALLOW_SHORTS", "1" if _CFG.get("allow_shorts", True) else "0")
).strip().lower() in ("1", "true", "yes")
ALLOW_LONGS = str(
    os.environ.get("BAR_ALLOW_LONGS")
    or os.environ.get("SCHWAB_038_BAR_ALLOW_LONGS", "1")
).strip().lower() in ("1", "true", "yes")
REVERSE_ENTRIES = str(
    os.environ.get("SCHWAB_038_BAR_REVERSE_ENTRIES", "1" if _CFG.get("reverse_entries") else "0")
).strip().lower() in ("1", "true", "yes")
OPENING_MOVE_MIN = float(
    os.environ.get("SCHWAB_038_BAR_OPENING_MOVE_MIN_PCT") or _CFG.get("opening_move_min_pct") or 0.20
)
TARGET_RANGE_PCT = float(
    os.environ.get("SCHWAB_038_BAR_TARGET_RANGE_PCT") or _CFG.get("target_range_pct") or 0.75
)
ZONE_TOLERANCE = float(
    os.environ.get("SCHWAB_038_BAR_ZONE_TOLERANCE_PCT") or _CFG.get("zone_tolerance_pct") or 0.15
)
MAX_OPEN_POSITIONS = int(
    os.environ.get("SCHWAB_038_BAR_MAX_OPEN_POSITIONS") or _CFG.get("max_open_positions") or 3
)
POSITION_SIZE_PCT = float(
    os.environ.get("SCHWAB_038_POSITION_PCT") or _CFG.get("position_size_pct") or 0.05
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


_ENTRY_AFTER = _parse_et_time(str(_CFG.get("entry_after_et") or "10:00"), dt_time(10, 0))
_ENTRY_END = _parse_et_time(str(_CFG.get("entry_end_et") or "12:00"), dt_time(12, 0))
_BAR_PATTERN = _normalize_pattern(
    str(os.environ.get("BAR_PATTERN") or _CFG.get("bar_pattern") or "P3").strip()
)

_BAR_EVAL_KW = {
    "allow_shorts": ALLOW_SHORTS,
    "reverse_entries": REVERSE_ENTRIES,
    "entry_after": _ENTRY_AFTER,
    "entry_end": _ENTRY_END,
    "max_trade_loss": MAX_TRADE_LOSS,
    "pattern": _BAR_PATTERN,
}


@dataclass(frozen=True)
class Decision:
    action: str  # enter | exit
    symbol: str
    side: str  # long | short
    qty: int
    reason: str
    price: float = 0.0
    stop: float = 0.0
    target: float = 0.0
    notional: float = 0.0


def et_today() -> date:
    return datetime.now(ET).date()


def metrics_start_raw() -> str:
    """Ken reset-safe: re-read config/env each call (not import-time freeze)."""
    cfg = _load_config()
    return str(
        os.environ.get("SCHWAB_038_METRICS_START_ET") or cfg.get("metrics_start_et") or "2026-06-29"
    ).strip()

def metrics_active(on_date: date | None = None) -> bool:
    return (on_date or et_today()) >= date.fromisoformat(metrics_start_raw())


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
            "Schwab 038 BAR framework pinned — base=$%.2f metrics_start=%s",
            FRAMEWORK_BASE,
            metrics_start_raw(),
        )
    return fw


def default_state_path(settings_dir: str | Path | None = None) -> Path:
    raw = settings_dir if settings_dir is not None else os.environ.get("TRADING_SETTINGS_DIR", ".")
    return Path(str(raw).strip()) / STATE_FILENAME


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "signals": {}, "framework": {}, "stops": {}, "ratchet": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("signals", {})
            data.setdefault("framework", {})
            data.setdefault("stops", {})
            data.setdefault("ratchet", {})
            return data
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("038 BAR state read failed (%s) — fresh state", exc)
    return {"version": 1, "signals": {}, "framework": {}, "stops": {}, "ratchet": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _parse_positions(sec: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in sec.get("positions") or []:
        inst = p.get("instrument") or {}
        sym = str(inst.get("symbol") or "").split()[0].upper()
        long_q = float(p.get("longQuantity") or 0)
        short_q = float(p.get("shortQuantity") or 0)
        if long_q >= 1:
            rows.append(
                {
                    "symbol": sym,
                    "qty": int(long_q),
                    "side": "long",
                    "avg_price": float(p.get("averagePrice") or 0),
                    "market_value": float(p.get("marketValue") or 0),
                }
            )
        elif short_q >= 1:
            rows.append(
                {
                    "symbol": sym,
                    "qty": int(short_q),
                    "side": "short",
                    "avg_price": float(p.get("averagePrice") or 0),
                    "market_value": float(p.get("marketValue") or 0),
                }
            )
    return rows


def _account_equity(sec: dict[str, Any]) -> float:
    bal = sec.get("currentBalances") or sec.get("initialBalances") or {}
    for key in ("liquidationValue", "equity", "accountValue"):
        v = bal.get(key)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                pass
    return 0.0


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
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    state: dict[str, Any],
    state_path: Path,
    *,
    dry_run: bool,
) -> None:
    from schwab_bar_protection import apply_arc_position_protection
    from schwab_execution import fetch_securities_account

    try:
        sec = fetch_securities_account(trade_client, account_hash)
        positions = _parse_positions(sec)
        if not positions:
            return
        from schwab_data import build_schwab_client

        data_client = trade_client
        try:
            data_cfg = (settings.get("schwab") or {}).get("token_path") or ""
            trade_cfg = (
                (settings.get("schwab_trading") or settings.get("schwab") or {}).get("token_path")
                or ""
            )
            if os.path.normcase(os.path.abspath(str(data_cfg))) != os.path.normcase(
                os.path.abspath(str(trade_cfg))
            ):
                data_client = build_schwab_client(settings)
        except (TypeError, ValueError):
            data_client = build_schwab_client(settings)
        apply_arc_position_protection(
            trade_client=trade_client,
            settings=settings,
            account_hash=account_hash,
            positions=positions,
            state=state,
            dry_run=dry_run,
            data_client=data_client,
            lane="038",
        )
        from strategy_bar import sync_stop_state_from_positions

        sync_stop_state_from_positions(positions, state)
        save_state(state_path, state)
    except Exception as exc:
        logger.warning("post-entry BAR protection pass failed: %s", exc)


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


def scan_symbols(
    data_client: Any,
    symbols: list[str],
    held_map: dict[str, dict[str, Any]],
    *,
    settings: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    from bar_schwab_scan import scan_symbols_parallel

    rows = scan_symbols_parallel(
        data_client,
        symbols,
        held_map,
        settings=settings,
        eval_kw=_BAR_EVAL_KW,
    )
    for row in rows:
        sym = row["symbol"]
        held = held_map.get(sym)
        if held:
            row["held_qty"] = int(held.get("qty") or 0)
            row["held_side"] = str(held.get("side") or "long")
        else:
            row["held_qty"] = 0
            row["held_side"] = None
    return rows


def pick_decision(
    signals: list[dict[str, Any]],
    *,
    equity: float,
    state: dict[str, Any],
    held_map: dict[str, dict[str, Any]],
    account_allows_shorts: bool = True,
    trade_client: Any | None = None,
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

    for row in signals:
        sym = row["symbol"]
        held = held_map.get(sym)
        if not held:
            continue
        action = str(row.get("action") or "")
        side = str(held.get("side") or "long")
        if action in ("exit_long", "exit_short"):
            qty = int(held.get("qty") or 0)
            if qty <= 0:
                continue
            px = float(row.get("price") or 0)
            return Decision(
                "exit",
                sym,
                side,
                qty,
                str(row.get("reason") or action),
                px,
                notional=round(px * qty, 2),
            )

    if entry_lockout_blocks_entries(state):
        logger.info("EOD entry lockout — no new BAR entries")
        return None

    if len(held_map) >= MAX_OPEN_POSITIONS:
        return None

    from ema9_eod import lane_entries_blocked

    if lane_entries_blocked("038"):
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
        if action == "enter_short" and (not ALLOW_SHORTS or not account_allows_shorts):
            continue
        if action == "enter_long" and not ALLOW_LONGS:
            continue
        px = float(row.get("price") or 0)
        if px <= 0:
            continue

        mark = resolve_entry_gate_mark(sym, bar_price=px)
        if mark <= 0:
            continue
        qty = _qty_for_entry(mark, equity)
        if qty < 1:
            continue
        side = "long" if action == "enter_long" else "short"

        from entry_spread_gate import check_entry_spread

        spread_ok, _spread_detail = check_entry_spread(
            state, symbol=sym, trade_client=trade_client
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
                        "bar_price": px,
                        "reason": str(row.get("reason") or action),
                        "stop": float(row.get("stop") or 0),
                        "target": float(row.get("target") or 0),
                    }
                )
            continue
        return Decision(
            "enter",
            sym,
            side,
            qty,
            str(row.get("reason") or action),
            mark,
            stop=float(row.get("stop") or 0),
            target=float(row.get("target") or 0),
            notional=round(mark * qty, 2),
        )

    if pending_wait:
        sleep_pending_entry_waits(state)
        for item in pending_wait:
            sym = str(item["symbol"])
            side = str(item["side"])
            px = float(item["bar_price"])
            mark = resolve_entry_gate_mark(sym, bar_price=px)
            if mark <= 0:
                continue
            qty = _qty_for_entry(mark, equity)
            if qty < 1:
                continue
            from entry_spread_gate import check_entry_spread

            spread_ok, _spread_detail = check_entry_spread(
                state, symbol=sym, trade_client=trade_client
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
                "enter",
                sym,
                side,
                qty,
                str(item["reason"]),
                mark,
                stop=float(item["stop"]),
                target=float(item["target"]),
                notional=round(mark * qty, 2),
            )
    return None


def _submit_market(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    side: str,
    symbol: str,
    qty: int,
    *,
    dry_run: bool,
    reason: str,
) -> bool:
    from schwab_execution import place_order
    from schwab_exit_cancel import (
        prepare_symbol_for_market_cover,
        prepare_symbol_for_market_sell,
    )
    from schwab_order_builders import build_equity_market_order

    order = build_equity_market_order(symbol, side, qty)
    if dry_run:
        logger.info("DRY-RUN %s %s x%d — %s", side, symbol, qty, reason)
        return True
    side_u = side.upper()
    if side_u == "SELL":
        if not prepare_symbol_for_market_sell(
            trade_client, settings, account_hash, symbol, dry_run=False
        ):
            return False
    elif side_u in ("COVER", "BUY_TO_COVER"):
        if not prepare_symbol_for_market_cover(
            trade_client, settings, account_hash, symbol, dry_run=False
        ):
            return False
    submit = place_order(trade_client, settings, account_hash, order, dry_run=False)
    logger.info("LIVE %s %s x%d order_id=%s — %s", side, symbol, qty, submit.order_id, reason)
    try:
        from trader_position_banner import log_trade_submit

        log_trade_submit(
            lane="schwab038",
            order_side=side,
            symbol=symbol,
            qty=qty,
            reason=reason,
            order_id=str(submit.order_id or ""),
        )
    except Exception:
        pass
    return True


def _submit_bracket(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    decision: Decision,
    *,
    dry_run: bool,
) -> tuple[float, float, float] | None:
    from bar_entry_fill import FillBracketResult, schwab_bar_entry_with_fill_bracket
    from schwab_execution import fetch_securities_account

    def _fetch() -> list[dict[str, Any]]:
        sec = fetch_securities_account(trade_client, account_hash)
        return _parse_positions(sec)

    def _market(side: str, symbol: str, qty: int, *, reason: str) -> bool:
        return _submit_market(
            trade_client,
            settings,
            account_hash,
            side,
            symbol,
            qty,
            dry_run=False,
            reason=reason,
        )

    result = schwab_bar_entry_with_fill_bracket(
        trade_client=trade_client,
        settings=settings,
        account_hash=account_hash,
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


def resolve_038_scan_outcome(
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
    account_allows_shorts: bool = True,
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

        if lane_entries_blocked("038"):
            return "BLOCKED_LANE_OVERRIDE"
        from entry_profit_gate import entry_gate_would_block
        from entry_gate_mark import resolve_entry_gate_mark

        side = "long" if action == "enter_long" else "short"
        bar_px = float(row.get("price") or 0)
        snap = (state.get("entry_spread_gate") or {}).get(str(symbol).upper()) or {}
        if snap.get("status") in ("wide", "inverted"):
            return "BLOCKED_SPREAD"
        mark = resolve_entry_gate_mark(symbol, bar_price=bar_px)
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
        if action == "enter_short":
            if not ALLOW_SHORTS:
                return "BLOCKED_SHORTS"
            if not account_allows_shorts:
                return "BLOCKED_ACCOUNT_CASH"
        if action == "enter_long" and not ALLOW_LONGS:
            return "BLOCKED_LONGS"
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
    account_allows_shorts: bool = True,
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
        outcome = resolve_038_scan_outcome(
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
            account_allows_shorts=account_allows_shorts,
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
                "  %s | BAR %s zone=%s move=%s | outcome=%s | %s x%d",
                sym,
                action,
                zone,
                move_s,
                outcome,
                held_side or "flat",
                held_qty,
            )
    return outcomes


def run_once(
    settings: dict[str, Any],
    *,
    dry_run: bool = True,
    state_path: Path | None = None,
) -> dict[str, Any]:
    from schwab_data import build_schwab_client, is_us_equity_rth
    from schwab_execution import (
        build_trading_client,
        fetch_securities_account,
        resolve_account_hash_for_suffix,
        schwab_account_allows_shorts,
    )
    from schwab_038_lane import account_number_for_lane
    from watchlist_bar import symbols_038_bar
    from trader_console_pulse import end_tty_pulse_line

    end_tty_pulse_line()
    symbols = symbols_038_bar()
    if not symbols:
        return {"note": "no symbols", "market_open": is_us_equity_rth()}

    if state_path is None:
        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    state = load_state(state_path)

    trade_client = build_trading_client(settings)
    data_client = trade_client
    account_hash = resolve_account_hash_for_suffix(
        trade_client, settings, account_number_for_lane()
    )
    sec = fetch_securities_account(trade_client, account_hash)
    positions = _parse_positions(sec)
    held_map = {p["symbol"]: p for p in positions}
    equity = _account_equity(sec)
    account_allows_shorts = schwab_account_allows_shorts(sec)
    global _cash_short_warned
    if ALLOW_SHORTS and not account_allows_shorts and not _cash_short_warned:
        _cash_short_warned = True
        logger.warning(
            "038 BAR: allow_shorts ON but account type %s — short entries blocked pre-submit",
            sec.get("type") or "?",
        )
    ensure_framework_state(state)

    from ema9_eod import handle_eod_flatten_schwab, refresh_eod_flags

    refresh_eod_flags(state)
    eod_out = handle_eod_flatten_schwab(
        trade_client,
        settings,
        account_hash,
        positions,
        state,
        dry_run=dry_run,
    )
    if eod_out is not None:
        save_state(state_path, state)
        eod_out.update(
            {
                "account_suffix": ACCOUNT_SUFFIX,
                "equity": equity,
                "framework_base": FRAMEWORK_BASE,
                "metrics_start_et": metrics_start_raw(),
                "metrics_active": metrics_active(),
                "working_balance": equity,
                "market_open": is_us_equity_rth(),
                "positions": len(positions),
            }
        )
        _publish_038_dashboard(quiet=True)
        return eod_out

    signals_list = scan_symbols(data_client, symbols, held_map, settings=settings)
    signals = {s["symbol"]: s for s in signals_list}
    state["signals"] = signals
    save_state(state_path, state)

    market_open = is_us_equity_rth()
    metrics_on = metrics_active()
    decision: Decision | None = None
    if market_open and metrics_on:
        for sym, pos in held_map.items():
            stops = state.get("stops") or {}
            avg = float(pos.get("avg_price") or 0)
            qty = int(pos.get("qty") or 0)
            side = str(pos.get("side") or "long")
            if avg <= 0 or qty <= 0:
                continue
            row = stops.get(sym.upper()) or {}
            existing_sl = float(row.get("stop_loss") or 0)
            sl, tp = bar_bracket_prices(
                side=side,
                entry=avg,
                stop=0.0,
                target=0.0,
                qty=qty,
                max_trade_loss=MAX_TRADE_LOSS,
                max_trade_profit=MAX_TRADE_PROFIT,
            )

            if sym.upper() not in stops or bar_stop_exceeds_max_loss(
                side, avg, qty, existing_sl, MAX_TRADE_LOSS
            ):
                _record_position_stop(
                    state, sym, avg, qty, side=side, stop_loss=sl, take_profit=tp
                )
            elif not row.get("entry_ts") and float(row.get("entry") or 0) > 0:
                _record_position_stop(
                    state,
                    sym,
                    float(row.get("entry") or avg),
                    int(row.get("qty") or qty),
                    side=str(row.get("side") or side),
                    stop_loss=float(row.get("stop_loss") or sl),
                    take_profit=row.get("take_profit"),
                )

        if positions and not dry_run:
            from schwab_bar_protection import apply_arc_position_protection

            data_client = trade_client
            try:
                data_cfg = (settings.get("schwab") or {}).get("token_path") or ""
                trade_cfg = (
                    (settings.get("schwab_trading") or settings.get("schwab") or {}).get(
                        "token_path"
                    )
                    or ""
                )
                if os.path.normcase(os.path.abspath(str(data_cfg))) != os.path.normcase(
                    os.path.abspath(str(trade_cfg))
                ):
                    data_client = build_schwab_client(settings)
            except (TypeError, ValueError):
                data_client = build_schwab_client(settings)

            floor = apply_arc_position_protection(
                trade_client=trade_client,
                settings=settings,
                account_hash=account_hash,
                positions=positions,
                state=state,
                dry_run=dry_run,
                data_client=data_client,
                lane="038",
            )
            if floor is not None:
                sym, qty, _px, reason, close_side = floor
                ok = _submit_market(
                    trade_client,
                    settings,
                    account_hash,
                    close_side,
                    sym,
                    qty,
                    dry_run=False,
                    reason=reason,
                )
                if ok:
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
                    try:
                        from schwab_reject_log import (
                            is_reject_close_reason,
                            record_reject_close,
                        )

                        if is_reject_close_reason(reason):
                            record_reject_close(
                                lane="038",
                                symbol=sym,
                                side=str(held.get("side") or "long"),
                                description=reason,
                                qty=int(qty or 0),
                                price=float(_px or 0),
                            )
                    except Exception:
                        logger.exception("reject_log close record failed")
                    _clear_position_stop(state, sym)
                save_state(state_path, state)
                out_floor: dict[str, Any] = {
                    "account_suffix": ACCOUNT_SUFFIX,
                    "equity": equity,
                    "framework_base": FRAMEWORK_BASE,
                    "metrics_start_et": metrics_start_raw(),
                    "metrics_active": metrics_on,
                    "working_balance": equity,
                    "market_open": market_open,
                    "signals": signals,
                    "positions": len(positions),
                    "note": "profit_floor_exit",
                    "executed": ok,
                }
                _publish_038_dashboard(quiet=True)
                return out_floor

        from symbol_loss_cooldown import sync_loss_cooldowns_from_held
        from trader_position_banner import sync_position_banners

        sync_loss_cooldowns_from_held(state, held_map)
        sync_position_banners(state, held_map, lane="schwab038")

        decision = pick_decision(
            signals_list,
            equity=equity,
            state=state,
            held_map=held_map,
            account_allows_shorts=account_allows_shorts,
            trade_client=trade_client,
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
        account_equity=equity,
        account_allows_shorts=account_allows_shorts,
    )

    out: dict[str, Any] = {
        "account_suffix": ACCOUNT_SUFFIX,
        "equity": equity,
        "framework_base": FRAMEWORK_BASE,
        "metrics_start_et": metrics_start_raw(),
        "metrics_active": metrics_on,
        "working_balance": equity,
        "market_open": market_open,
        "signals": signals,
        "scan_outcomes": scan_outcomes,
        "positions": len(positions),
    }

    if not market_open:
        out["note"] = "market closed"
        _publish_038_dashboard(quiet=True)
        return out

    if not metrics_on:
        out["note"] = f"framework starts {metrics_start_raw()} (base ${FRAMEWORK_BASE:,.0f})"
        _publish_038_dashboard(quiet=True)
        return out

    if decision is None:
        save_state(state_path, state)
        out["note"] = "no action"
        _publish_038_dashboard(quiet=True)
        return out

    out["decision"] = {
        "action": decision.action,
        "symbol": decision.symbol,
        "side": decision.side,
        "qty": decision.qty,
        "reason": decision.reason,
        "notional": decision.notional,
    }

    if decision.action == "enter":
        bracket = _submit_bracket(
            trade_client,
            settings,
            account_hash,
            decision,
            dry_run=dry_run,
        )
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
                _post_entry_protection_pass(
                    trade_client,
                    settings,
                    account_hash,
                    state,
                    state_path,
                    dry_run=dry_run,
                )
        out["executed"] = bool(bracket)
        out["note"] = "entry" if bracket else "entry_failed"
    elif decision.action == "exit":
        close_side = "COVER" if decision.side == "short" else "SELL"
        ok = _submit_market(
            trade_client,
            settings,
            account_hash,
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

    _publish_038_dashboard(quiet=True)
    return out


def _publish_038_dashboard(*, quiet: bool = True) -> None:
    if os.environ.get("SCHWAB_038_DASHBOARD_PUBLISH", "1").strip().lower() in (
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
        import schwab_038_dashboard_publish as pub

        importlib.reload(pub)
        pub.publish_038_feed(quiet=quiet)
    except Exception as exc:
        logger.warning("BAR dashboard publish failed: %s", exc)


def market_closed_heartbeat() -> None:
    from trader_console_pulse import market_closed_heartbeat as _tty_pulse

    _tty_pulse(version=__version__, logger=logger)


def fetch_account_context(
    settings: dict[str, Any],
    state_path: Path | None = None,
) -> dict[str, Any]:
    from schwab_execution import (
        build_trading_client,
        fetch_securities_account,
        resolve_account_hash_for_suffix,
    )
    from schwab_038_lane import account_number_for_lane

    if state_path is None:
        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    state = load_state(state_path)
    trade_client = build_trading_client(settings)
    account_hash = resolve_account_hash_for_suffix(
        trade_client, settings, account_number_for_lane()
    )
    sec = fetch_securities_account(trade_client, account_hash)
    positions = _parse_positions(sec)
    equity = _account_equity(sec)
    ensure_framework_state(state)
    return {
        "sec": sec,
        "positions": positions,
        "equity": equity,
        "account_type": sec.get("type") or "",
        "working_balance": equity,
        "metrics_active": metrics_active(),
        "framework_base": FRAMEWORK_BASE,
        "metrics_start_et": metrics_start_raw(),
        "state": state,
        "state_path": state_path,
    }


def log_startup_status(
    ctx: dict[str, Any],
    *,
    dry_run: bool,
    loop: bool,
    sleep_sec: int,
) -> None:
    from trader_startup_banner import (
        bar_strategy_rows,
        bar_strategy_section_title,
        portfolio_rows,
        print_startup_summary,
        runtime_rows,
        system_status_rows,
    )
    from watchlist_bar import symbols_038_bar

    mode = "DRY-RUN" if dry_run else "LIVE"
    syms = symbols_038_bar()
    sections: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "SYSTEM STATUS",
            system_status_rows(
                mode=mode,
                settings_dir=os.environ.get("TRADING_SETTINGS_DIR", ""),
                account=f"...{ACCOUNT_SUFFIX}",
            ),
        ),
        (
            bar_strategy_section_title(_BAR_PATTERN),
            bar_strategy_rows(
                pattern=_BAR_PATTERN,
                entry_after=_ENTRY_AFTER.strftime("%H:%M"),
                entry_end=_ENTRY_END.strftime("%H:%M"),
                allow_shorts=ALLOW_SHORTS,
                reverse_entries=REVERSE_ENTRIES,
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
                watchlist=str(_ROOT / "Config" / "symbols_watchlist_038_bar.json"),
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
                    f"{ctx.get('account_type') or '?'} | equity "
                    f"${float(ctx.get('equity') or 0):,.2f}"
                ),
            ),
        ),
    ]
    print_startup_summary(
        version=__version__,
        lane="schwab038",
        env_label="Schwab 038 " + str(_BAR_PATTERN),
        sections=sections,
    )


def run_loop(
    settings: dict[str, Any],
    *,
    dry_run: bool,
    sleep_sec: int = LOOP_SLEEP_SEC,
) -> None:
    from schwab_data import is_schwab_signal_session_active

    state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    while True:
        if not is_schwab_signal_session_active():
            time.sleep(max(30, sleep_sec))
            continue
        try:
            out = run_once(settings, dry_run=dry_run, state_path=state_path)
            dec = out.get("decision")
            if dec:
                logger.info(
                    "BAR cycle — %s %s %s qty=%s %s",
                    dec.get("action"),
                    dec.get("side"),
                    dec.get("symbol"),
                    dec.get("qty"),
                    dec.get("reason"),
                )
        except Exception:
            logger.exception("Schwab 038 BAR cycle failed")
        time.sleep(max(15, sleep_sec))
