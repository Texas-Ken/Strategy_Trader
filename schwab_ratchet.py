"""
Schwab protective-stop ratchet (Alpaca manage_position_profit_ratchets parity).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from schwab_order_utils import (
    find_working_stop_sell,
    has_working_entry_bracket,
    has_working_exit_protection,
    order_stop_price,
)
from strategy_signals import (
    POSITION_PROFIT_ARM_DOLLARS,
    POSITION_PROFIT_LOCK_DOLLARS,
    PROFIT_FLOOR_DOLLARS,
    RATCHET_MIN_REPLACE_SEC,
    compute_long_ratchet_stop,
    profit_lock_stop_price,
)

logger = logging.getLogger("schwab_ratchet")


def _fetch_recent_orders(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    *,
    orders: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if orders is not None:
        return orders
    from schwab_execution import get_orders

    from_dt = datetime.now(timezone.utc) - timedelta(days=2)
    try:
        raw = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("get_orders failed: %s", exc)
        return []
    return raw if isinstance(raw, list) else []


def ensure_initial_protective_stops(
    *,
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    dry_run: bool,
    orders: list[dict[str, Any]] | None = None,
) -> None:
    """Place 2% stop on adopted/filled longs that have no working STOP (Alpaca bracket backfill)."""
    from strategy_signals import long_bracket_prices
    from schwab_execution import place_order
    from schwab_order_builders import build_protective_stop_sell

    orders = _fetch_recent_orders(
        trade_client, settings, account_hash, orders=orders
    )

    from schwab_trader_engine import engine_may_order_symbol, skip_automated_stop_reason

    for pos in positions:
        if pos.get("side") != "long":
            continue
        sym = str(pos.get("symbol", "")).split()[0].upper()
        if not engine_may_order_symbol(sym, position=pos):
            continue
        qty = int(pos.get("qty") or 0)
        entry = float(pos.get("entry_price") or 0)
        if qty <= 0 or entry <= 0:
            continue
        skip = skip_automated_stop_reason(state, sym, orders)
        if skip:
            logger.info("ensure_stop skip %s — %s", sym, skip)
            continue
        stop_loss, take_profit = long_bracket_prices(entry)
        if dry_run:
            logger.info(
                "DRY-RUN ensure_stop %s x%d SL=$%.2f TP=$%.2f (TP via separate OCO on new entries)",
                sym,
                qty,
                stop_loss,
                take_profit,
            )
            continue
        try:
            submit = place_order(
                trade_client,
                settings,
                account_hash,
                build_protective_stop_sell(sym, qty, stop_loss),
                dry_run=False,
            )
            logger.info(
                "ensure_stop: %s placed protective stop @ $%.2f order_id=%s",
                sym,
                stop_loss,
                submit.order_id,
            )
        except Exception as exc:
            logger.warning("ensure_stop: %s failed: %s", sym, exc)


def _profit_floor_enabled() -> bool:
    import os

    return os.environ.get("SCHWAB_PROFIT_FLOOR", "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )


def evaluate_profit_floor_exits(
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    *,
    open_orders: list[dict[str, Any]] | None = None,
) -> list[tuple[str, int, float, str]]:
    """
    If a watchlist long ever had >= $1 unrealized, market-exit when it slips back below $1
    (never give back the dollar winner).
    """
    if not _profit_floor_enabled():
        return []
    import os

    from schwab_trader_engine import (
        engine_may_order_symbol,
        is_prior_session_lot,
        lot_for_symbol,
        order_notional,
    )

    min_hold_sec = int(os.environ.get("SCHWAB_PROFIT_FLOOR_MIN_HOLD_SEC", "300"))
    ratchet_state = state.setdefault("ratchet", {})
    exits: list[tuple[str, int, float, str]] = []
    for pos in positions:
        if pos.get("side") != "long":
            continue
        sym = str(pos.get("symbol", "")).split()[0].upper()
        if not engine_may_order_symbol(sym, position=pos):
            continue
        if is_prior_session_lot(state, sym):
            continue
        if open_orders and has_working_entry_bracket(open_orders, sym):
            continue
        lot = lot_for_symbol(state, sym)
        entry_ts = (lot or {}).get("entry_ts")
        age_sec = 999999.0
        if entry_ts:
            try:
                ts = datetime.fromisoformat(str(entry_ts).replace("Z", "+00:00"))
                age_sec = (datetime.now(timezone.utc) - ts).total_seconds()
            except ValueError:
                pass
        qty = int(pos.get("qty") or 0)
        entry = float(pos.get("entry_price") or 0)
        px = float(pos.get("current_price") or entry)
        if qty <= 0 or px <= 0:
            continue
        unrealized = (px - entry) * qty
        st = ratchet_state.setdefault(sym, {})
        peak = float(st.get("peak_unrealized") or 0)
        if age_sec >= min_hold_sec:
            if unrealized > peak:
                st["peak_unrealized"] = unrealized
                peak = unrealized
            if peak >= PROFIT_FLOOR_DOLLARS:
                st["dollar_winner_armed"] = True
        if st.get("dollar_winner_armed") and unrealized < PROFIT_FLOOR_DOLLARS:
            if open_orders and has_working_exit_protection(open_orders, sym):
                continue
            notional = order_notional(qty, px)
            exits.append(
                (
                    sym,
                    qty,
                    px,
                    f"profit floor — peaked ${peak:.2f}, now ${unrealized:.2f} (never give back $1)",
                )
            )
    return exits


def manage_long_ratchets(
    *,
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    dry_run: bool,
    orders: list[dict[str, Any]] | None = None,
) -> None:
    from schwab_execution import replace_order
    from schwab_order_builders import build_protective_stop_sell
    from schwab_execution import place_order

    orders = _fetch_recent_orders(
        trade_client, settings, account_hash, orders=orders
    )

    ratchet_state = state.setdefault("ratchet", {})
    open_syms: set[str] = set()

    from schwab_trader_engine import engine_may_order_symbol, skip_automated_stop_reason

    for pos in positions:
        if pos.get("side") != "long":
            continue
        sym = str(pos.get("symbol", "")).split()[0].upper()
        if not engine_may_order_symbol(sym, position=pos):
            continue
        qty = int(pos.get("qty") or 0)
        if qty <= 0:
            continue
        if skip_automated_stop_reason(state, sym, orders):
            continue
        open_syms.add(sym)
        entry = float(pos.get("entry_price") or 0)
        last_price = float(pos.get("current_price") or entry)
        if last_price <= 0 or entry <= 0:
            continue
        unrealized = (last_price - entry) * qty
        st = ratchet_state.setdefault(sym, {})
        peak = float(st.get("peak_unrealized") or 0)
        if unrealized > peak:
            st["peak_unrealized"] = unrealized
            peak = unrealized
        if peak >= PROFIT_FLOOR_DOLLARS:
            st["dollar_winner_armed"] = True

        lock_stop = profit_lock_stop_price(entry, qty)
        armed = bool(st.get("dollar_winner_armed")) or unrealized >= POSITION_PROFIT_ARM_DOLLARS
        if not armed:
            continue

        last_stop = st.get("last_stop")
        if last_stop is not None:
            last_stop = float(last_stop)

        desired = compute_long_ratchet_stop(
            entry, qty, last_price, last_stop, max(unrealized, POSITION_PROFIT_ARM_DOLLARS)
        )
        if desired is None:
            desired = lock_stop
        else:
            desired = max(desired, lock_stop)
        if _profit_floor_enabled():
            desired = max(desired, lock_stop)

        stop_o = find_working_stop_sell(orders, sym)
        current_stop = order_stop_price(stop_o) if stop_o else None
        if current_stop is not None and desired <= current_stop + 0.001:
            continue

        last_rep = float(st.get("last_replace_ts") or 0)
        if time.time() - last_rep < RATCHET_MIN_REPLACE_SEC:
            continue

        if stop_o:
            oid = str(stop_o.get("orderId") or "")
            payload = build_protective_stop_sell(sym, qty, desired)
            if dry_run:
                logger.info("DRY-RUN ratchet %s stop → $%.2f", sym, desired)
                st["last_stop"] = desired
                continue
            try:
                replace_order(
                    trade_client, settings, account_hash, oid, payload, dry_run=False
                )
                logger.info("ratchet: %s stop raised to $%.2f (order %s)", sym, desired, oid)
                st["last_stop"] = desired
                st["last_replace_ts"] = time.time()
            except Exception as exc:
                logger.warning("ratchet: replace failed %s: %s", sym, exc)
        else:
            if dry_run:
                logger.info("DRY-RUN ratchet %s new stop @ $%.2f", sym, desired)
                st["last_stop"] = desired
                continue
            try:
                submit = place_order(
                    trade_client,
                    settings,
                    account_hash,
                    build_protective_stop_sell(sym, qty, desired),
                    dry_run=False,
                )
                logger.info(
                    "ratchet: %s placed stop @ $%.2f order_id=%s",
                    sym,
                    desired,
                    submit.order_id,
                )
                st["last_stop"] = desired
                st["last_replace_ts"] = time.time()
            except Exception as exc:
                logger.warning("ratchet: stop submit failed %s: %s", sym, exc)

    for sym in list(ratchet_state.keys()):
        if sym not in open_syms:
            ratchet_state.pop(sym, None)
