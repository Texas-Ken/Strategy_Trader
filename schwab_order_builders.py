"""
Schwab Retail Trader API order payloads — Alpaca bracket parity (TRIGGER + OCO).
"""

from __future__ import annotations

from typing import Any


def format_limit_price(price: float) -> str:
    p = float(price)
    if p >= 1:
        return f"{p:.2f}"
    return f"{p:.4f}".rstrip("0").rstrip(".")


def _equity_leg(symbol: str, instruction: str, qty: int) -> dict[str, Any]:
    return {
        "instruction": instruction.upper(),
        "quantity": int(qty),
        "instrument": {"symbol": symbol.upper(), "assetType": "EQUITY"},
    }


def build_equity_market_order(symbol: str, side: str, qty: int) -> dict[str, Any]:
    instruction = "BUY" if side.upper() in ("BUY", "LONG") else "SELL"
    return {
        "orderType": "MARKET",
        "session": "NORMAL",
        "duration": "DAY",
        "orderStrategyType": "SINGLE",
        "orderLegCollection": [_equity_leg(symbol, instruction, qty)],
    }


def _exit_child(
    symbol: str,
    qty: int,
    *,
    order_type: str,
    limit_price: float | None = None,
    stop_price: float | None = None,
    duration: str = "GOOD_TILL_CANCEL",
) -> dict[str, Any]:
    child: dict[str, Any] = {
        "orderType": order_type,
        "session": "NORMAL",
        "duration": duration,
        "orderStrategyType": "SINGLE",
        "orderLegCollection": [_equity_leg(symbol, "SELL", qty)],
    }
    if order_type == "LIMIT" and limit_price is not None:
        child["price"] = format_limit_price(limit_price)
    if order_type == "STOP" and stop_price is not None:
        child["stopPrice"] = format_limit_price(stop_price)
    return child


def build_long_entry_trigger_oco(
    symbol: str,
    qty: int,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    *,
    use_market_entry: bool = True,
) -> dict[str, Any]:
    """
    1st-trigger-OCO: entry fills → OCO stop + limit take-profit (Alpaca bracket equivalent).
    """
    entry: dict[str, Any] = {
        "orderStrategyType": "TRIGGER",
        "session": "NORMAL",
        "duration": "DAY",
        "orderLegCollection": [_equity_leg(symbol, "BUY", qty)],
    }
    if use_market_entry:
        entry["orderType"] = "MARKET"
    else:
        entry["orderType"] = "LIMIT"
        entry["price"] = format_limit_price(entry_price)

    oco = {
        "orderStrategyType": "OCO",
        "childOrderStrategies": [
            _exit_child(symbol, qty, order_type="LIMIT", limit_price=take_profit),
            _exit_child(symbol, qty, order_type="STOP", stop_price=stop_loss),
        ],
    }
    entry["childOrderStrategies"] = [oco]
    return entry


def build_protective_stop_sell(symbol: str, qty: int, stop_price: float) -> dict[str, Any]:
    return _exit_child(symbol, qty, order_type="STOP", stop_price=stop_price, duration="DAY")


def build_stop_replace_order(symbol: str, qty: int, stop_price: float) -> dict[str, Any]:
    """Replace payload for an existing STOP sell."""
    return build_protective_stop_sell(symbol, qty, stop_price)
