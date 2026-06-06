"""
Shared Schwab order-tree helpers (flat list + nested OCO/TRIGGER children).
"""

from __future__ import annotations

from typing import Any, Iterator

_TERMINAL = frozenset(
    {"FILLED", "CANCELED", "CANCELLED", "REJECTED", "EXPIRED", "REPLACED"}
)

_STOP_TYPES = frozenset({"STOP", "STOP_MARKET", "STOP_LIMIT"})


def is_open_order_status(status: str | None) -> bool:
    s = str(status or "").upper()
    return bool(s) and s not in _TERMINAL


def order_base_symbol(order: dict[str, Any]) -> str:
    leg = (order.get("orderLegCollection") or [{}])[0]
    inst = leg.get("instrument") or {}
    raw = str(inst.get("symbol", "") or "").strip()
    if not raw:
        return ""
    return raw.split()[0].upper()


def order_instruction(order: dict[str, Any]) -> str:
    leg = (order.get("orderLegCollection") or [{}])[0]
    return str(leg.get("instruction", "")).upper()


def order_stop_price(order: dict[str, Any]) -> float | None:
    raw = order.get("stopPrice")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def walk_orders(orders: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Depth-first over order list including childOrderStrategies (OCO / TRIGGER)."""
    for order in orders or []:
        if not isinstance(order, dict):
            continue
        yield order
        for child in order.get("childOrderStrategies") or []:
            if isinstance(child, dict):
                yield from walk_orders([child])


def find_working_stop_sell(
    orders: list[dict[str, Any]],
    symbol: str,
) -> dict[str, Any] | None:
    """Open protective SELL stop for symbol (includes OCO bracket legs)."""
    sym = symbol.upper()
    best: dict[str, Any] | None = None
    best_px = -1.0
    for order in walk_orders(orders):
        if order_base_symbol(order) != sym:
            continue
        if "SELL" not in order_instruction(order):
            continue
        ot = str(order.get("orderType", "")).upper()
        if ot not in _STOP_TYPES:
            continue
        if not is_open_order_status(order.get("status")):
            continue
        sp = order_stop_price(order)
        if sp is not None and sp > best_px:
            best = order
            best_px = sp
        elif best is None:
            best = order
    return best


def has_working_exit_protection(
    orders: list[dict[str, Any]],
    symbol: str,
) -> bool:
    """True when an open SELL stop exists (entry bracket or standalone)."""
    return find_working_stop_sell(orders, symbol) is not None


def has_working_entry_bracket(
    orders: list[dict[str, Any]],
    symbol: str,
) -> bool:
    """Open entry bracket: working SELL stop + SELL limit (OCO take-profit leg)."""
    sym = symbol.upper()
    has_stop = False
    has_limit = False
    for order in walk_orders(orders):
        if order_base_symbol(order) != sym:
            continue
        if "SELL" not in order_instruction(order):
            continue
        if not is_open_order_status(order.get("status")):
            continue
        ot = str(order.get("orderType", "")).upper()
        if ot in _STOP_TYPES:
            has_stop = True
        elif ot == "LIMIT" and order.get("price") is not None:
            has_limit = True
    return has_stop and has_limit
