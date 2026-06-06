#!/usr/bin/env python3
"""
Publish Schwab live dashboard feed (POC) -> Dashboard/schwab-live-data.json (+ optional S3).

  set TRADING_SETTINGS_DIR=C:\\Users\\devuk\\OneDrive\\Coding Projects\\Trading\\live
  set SCHWAB_EXECUTION_ENABLED=1
  py Scripts/schwab_live_dashboard_publish.py
  py Scripts/schwab_live_dashboard_publish.py --upload
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VERSION = "1.3.3"
RESET_DATE_ET = "2026-05-20"
METRICS_LOOKBACK_DAYS = 60
DASHBOARD_KEY = "schwab-live-data.json"
LOCAL_OUT = ROOT / "Dashboard" / DASHBOARD_KEY
S3_BUCKET = os.environ.get("DASHBOARD_S3_BUCKET", "sweetstrategytrader.com").strip()
ORDER_LOOKBACK_DAYS = 14
RECENT_ORDER_LIMIT = 5
EXPOSURE_CAP_PCT = 40.0

from schwab_trader_engine import SYMBOLS  # noqa: E402 — 12 slots from Config/symbols_watchlist.json
from watchlist_config import (  # noqa: E402
    broker_trade_matrix,
    is_tradeable_alpaca,
    is_tradeable_schwab,
    symbol_labels,
    symbol_weight,
    watchlist_path,
)

SYMBOL_LABELS = symbol_labels()
EMA_FAST = 20
EMA_SLOW = 50
RSI_PERIOD = 14


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _rsi(series: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))


def _parse_option_symbol(raw: str) -> str:
    m = re.match(r"^([A-Z]+)\s+(\d{6})([CP])(\d{8})$", (raw or "").strip())
    if not m:
        return (raw or "").strip()
    root, yymmdd, cp, strike_raw = m.groups()
    mm = int(yymmdd[2:4])
    dd = int(yymmdd[4:6])
    yy = int(yymmdd[0:2])
    strike = int(strike_raw) / 1000
    return f"{root} {mm}/{dd}/{yy:02d} {strike:.2f} {cp}"


def _display_symbol(inst: dict[str, Any]) -> str:
    sym = (inst.get("symbol") or inst.get("description") or "").strip()
    if inst.get("assetType") == "OPTION":
        return _parse_option_symbol(sym)
    return sym


def _flatten_orders(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Include OCO/trigger child orders (SELL legs are often nested)."""
    flat: list[dict[str, Any]] = []

    def walk(order: dict[str, Any]) -> None:
        if not isinstance(order, dict):
            return
        flat.append(order)
        for child in order.get("childOrderStrategies") or []:
            walk(child)

    for order in orders:
        walk(order)
    return flat


def _merge_orders_by_id(*order_lists: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for orders in order_lists:
        if not isinstance(orders, list):
            continue
        for order in _flatten_orders(orders):
            oid = str(order.get("orderId") or "")
            if oid:
                merged[oid] = order
    return list(merged.values())


def _order_trade_leg(order: dict[str, Any]) -> tuple[str, str, int, float, str] | None:
    """Symbol, BUY|SELL, qty, fill price, timestamp_utc — first equity leg with a fill."""
    ts = _normalize_timestamp_utc(order.get("closeTime") or order.get("enteredTime") or "")
    qty_f = float(order.get("filledQuantity") or order.get("quantity") or 0)
    qty = int(qty_f) if qty_f else 0
    fill_px = _filled_price(order)
    if not qty or fill_px is None:
        return None
    for leg in order.get("orderLegCollection") or []:
        inst = leg.get("instrument") or {}
        sym = _display_symbol(inst).split()[0] if _display_symbol(inst) else ""
        if not sym:
            continue
        instruction = (leg.get("instruction") or "").upper()
        if "BUY" in instruction:
            return sym, "BUY", qty, float(fill_px), ts
        if "SELL" in instruction:
            return sym, "SELL", qty, float(fill_px), ts
    return None


def _event_from_order(order: dict[str, Any]) -> str:
    leg = (order.get("orderLegCollection") or [{}])[0]
    instruction = (leg.get("instruction") or "").upper()
    asset = ((leg.get("instrument") or {}).get("assetType") or "").upper()
    if asset == "OPTION":
        if "OPEN" in instruction:
            return "BTO" if "BUY" in instruction else "STO"
        if "CLOSE" in instruction:
            return "STC" if "SELL" in instruction else "BTC"
    if "SELL" in instruction:
        return "SELL"
    if "BUY" in instruction:
        return "BUY"
    return instruction or "ORDER"


def _position_row(p: dict[str, Any]) -> dict[str, Any]:
    inst = p.get("instrument") or {}
    symbol = _display_symbol(inst)
    long_q = float(p.get("longQuantity") or 0)
    short_q = float(p.get("shortQuantity") or 0)
    qty = int(long_q) if long_q > 0 else int(short_q)
    side = "long" if long_q > 0 else "short" if short_q > 0 else "flat"
    avg = float(p.get("averagePrice") or 0)
    mkt = float(p.get("marketValue") or 0)
    current = round(mkt / qty, 4) if qty else avg
    cost = avg * qty
    if side == "long":
        upl = mkt - cost
    elif side == "short":
        upl = cost - mkt
    else:
        upl = float(p.get("currentDayProfitLoss") or p.get("longOpenProfitLoss") or 0)
    return {
        "symbol": symbol,
        "asset_type": inst.get("assetType") or "EQUITY",
        "side": side,
        "qty": qty,
        "entry_price": round(avg, 4),
        "current_price": current,
        "market_value": round(mkt, 2),
        "unrealized_pl": round(upl, 2),
    }


def _normalize_timestamp_utc(ts: str) -> str:
    """ISO-8601 with Z suffix for dashboard activityTs()."""
    s = str(ts or "").strip()
    if not s:
        return ""
    if s.endswith("+0000"):
        return s[:-5] + "Z"
    if s.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", s):
        return s
    return s.replace(" ", "T") + ("Z" if "T" in s else "")


def _filled_price(order: dict[str, Any]) -> float | None:
    px = order.get("price")
    if px is not None:
        return float(px)
    for act in order.get("orderActivityCollection") or []:
        if str(act.get("activityType") or "").upper() != "EXECUTION":
            continue
        for leg in act.get("executionLegs") or []:
            leg_px = leg.get("price")
            if leg_px is not None:
                return float(leg_px)
    return None


def _recent_order_row(order: dict[str, Any]) -> dict[str, Any]:
    trade = _order_trade_leg(order)
    leg = (order.get("orderLegCollection") or [{}])[0]
    inst = leg.get("instrument") or {}
    if trade:
        sym, action, qty, price, ts = trade
        price = round(price, 4)
        total_cost = round(qty * price, 2)
        symbol = sym
    else:
        ts = _normalize_timestamp_utc(order.get("closeTime") or order.get("enteredTime") or "")
        qty_f = float(order.get("filledQuantity") or order.get("quantity") or 0)
        qty = int(qty_f) if qty_f else 0
        fill_px = _filled_price(order)
        price = round(fill_px, 4) if fill_px is not None else None
        total_cost = round(qty * price, 2) if price is not None and qty else None
        symbol = _display_symbol(inst)
        action = _event_from_order(order)
    return {
        "timestamp_utc": ts,
        "symbol": symbol,
        "asset_type": inst.get("assetType") or "EQUITY",
        "action": action,
        "status": order.get("status") or "",
        "qty": qty if trade else int(float(order.get("filledQuantity") or order.get("quantity") or 0) or 0),
        "price": price,
        "total_cost": total_cost,
        "order_type": order.get("orderType") or "",
        "timing": order.get("duration") or "",
        "order_id": str(order.get("orderId") or ""),
    }


def _activity_event(action: str) -> str:
    return {
        "BUY": "BUY",
        "SELL": "SELL",
        "BTO": "BUY",
        "STC": "SELL",
        "STO": "SELL_SHORT",
        "BTC": "BUY",
    }.get(action, "ORDER")


def _activity_row(order: dict[str, Any]) -> dict[str, Any] | None:
    row = _recent_order_row(order)
    if not row.get("symbol") or row.get("price") is None or not row.get("qty"):
        return None
    event = _activity_event(str(row["action"]))
    amount = row.get("total_cost")
    if amount is not None and event in ("SELL", "SELL_SHORT"):
        amount = abs(float(amount))
    elif amount is not None and event == "BUY":
        amount = -abs(float(amount))
    return {
        "timestamp_utc": row["timestamp_utc"],
        "symbol": row["symbol"],
        "event": event,
        "status": row["status"],
        "qty": row["qty"],
        "price": row["price"],
        "amount": amount,
        "detail": f"{row['order_type']} · {row['action']}",
        "order_id": row["order_id"],
    }


def _scan_signals(
    client,
    held: dict[str, dict[str, Any]],
    *,
    equity: float | None = None,
    starting_equity: float | None = None,
    positions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from schwab_data import get_bars_schwab
    from shared_bar_cache import get_fallback_cached_bars

    import strategy_signals
    from schwab_alpaca_entry import enrich_entry_signal, entry_signal_allowed
    from schwab_sizing import entry_notional_for_signal
    from watchlist_config import symbol_profile

    pos_rows = positions or []

    def _no_data_row(symbol: str, pos: dict | None, *, error: str = "") -> dict[str, Any]:
        stale = get_fallback_cached_bars(symbol)
        day_closes: list[float] = []
        if stale is not None and not stale.empty and "close" in stale.columns:
            day_closes = [
                round(float(c), 4) for c in stale["close"].tail(48).tolist()
            ]
        return {
            "signal": "NO_DATA",
            "display_name": SYMBOL_LABELS.get(symbol, symbol),
            "price": None,
            "ema_fast": None,
            "ema_slow": None,
            "rsi": None,
            "ema_above": False,
            "rsi_buy_ok": False,
            "position_side": (pos or {}).get("side", "flat"),
            "day_closes": day_closes,
            "error": error[:120] if error else "",
        }

    signals: dict[str, Any] = {}
    for symbol in SYMBOLS:
        base = symbol.split()[0]
        pos = held.get(base) or held.get(symbol)
        try:
            bars = get_bars_schwab(client, symbol)
            if bars is None or len(bars) < strategy_signals.BARS_NEEDED:
                stale = get_fallback_cached_bars(symbol)
                if stale is not None and len(stale) >= strategy_signals.BARS_NEEDED:
                    bars = stale
                else:
                    signals[symbol] = _no_data_row(symbol, pos)
                    continue
            prof = symbol_profile(symbol)
            ind = strategy_signals.signal_indicators(bars, symbol)
            trend_sig = ind["signal"]
            entry_price = float(ind.get("price") or bars["close"].iloc[-1])
            sig, zone_ctx, sr_ctx = enrich_entry_signal(
                bars, trend_sig, entry_price, prof,
            )
            day_closes = [
                round(float(c), 4)
                for c in bars["close"].tail(48).tolist()
            ]
            rsi_buy_ok = bool(
                ind.get("rsi") is not None
                and prof.rsi_lo < float(ind["rsi"]) < prof.rsi_hi
            )
            w = symbol_weight(symbol)
            row: dict[str, Any] = {
                "signal": sig,
                "trend_signal": trend_sig,
                "weight": w,
                "trade_enabled": is_tradeable_schwab(symbol),
                "trade_schwab": is_tradeable_schwab(symbol),
                "trade_alpaca": is_tradeable_alpaca(symbol),
                "bar_ts": ind.get("bar_ts") or "",
                "display_name": SYMBOL_LABELS.get(symbol, symbol),
                "price": ind.get("price"),
                "ema_fast": ind.get("ema_fast"),
                "ema_slow": ind.get("ema_slow"),
                "ema_gap": ind.get("ema_gap"),
                "rsi": ind.get("rsi"),
                "ema_above": ind.get("ema_above"),
                "rsi_buy_ok": rsi_buy_ok,
                "crossed_up": ind.get("crossed_up"),
                "crossed_down": ind.get("crossed_down"),
                "price_above_emas": ind.get("price_above_emas"),
                "zone_mode": zone_ctx.get("zone_mode"),
                "prior_close": zone_ctx.get("prior_close"),
                "zone_lo": zone_ctx.get("zone_lo"),
                "zone_hi": zone_ctx.get("zone_hi"),
                "zone_outcome": zone_ctx.get("outcome"),
                "sr_outcome": sr_ctx.get("outcome"),
                "resistance_lid": sr_ctx.get("resistance_lid"),
                "room_to_lid": sr_ctx.get("room_to_lid"),
                "sr_reason": sr_ctx.get("reason"),
                "position_side": (pos or {}).get("side", "flat"),
                "position": (pos or {}).get("qty", 0),
                "day_closes": day_closes,
            }
            if equity is not None and starting_equity is not None and entry_signal_allowed(row):
                notional, scores = entry_notional_for_signal(
                    bars,
                    float(equity),
                    float(starting_equity),
                    symbol,
                    pos_rows,
                )
                row["entry_notional"] = notional
                row["confidence"] = scores
            signals[symbol] = row
        except Exception as exc:
            row = _no_data_row(symbol, pos, error=str(exc))
            signals[symbol] = row
    return signals


def _enrich_signal_outcomes(
    signals: dict[str, Any],
    pos_rows: list[dict[str, Any]],
    state: dict[str, Any],
    sec: dict[str, Any],
    *,
    market_open: bool,
) -> tuple[str | None, str | None, int]:
    """Attach engine-style outcome per symbol; return session gate context for dashboard."""
    from schwab_trader_engine import (
        MAX_OPEN_POSITIONS,
        _open_engine_long_count,
        flat_rule_block_reason,
        pdt_entry_blocked_reason,
        resolve_scan_outcome,
    )

    held = {p["symbol"]: p for p in pos_rows}
    flat_block = flat_rule_block_reason(pos_rows, state)
    pdt_block = pdt_entry_blocked_reason(sec, state)
    engine_positions = [
        {"symbol": p["symbol"], "side": p.get("side", "long"), "qty": int(p.get("qty") or 0)}
        for p in pos_rows
    ]
    open_engine_longs = _open_engine_long_count(engine_positions)

    for sym in SYMBOLS:
        row = signals.get(sym)
        if not row:
            continue
        outcome = resolve_scan_outcome(
            sym,
            row,
            held=held,
            state=state,
            sec=sec,
            flat_block=flat_block,
            pdt_block=pdt_block,
            decision=None,
            dry_run=True,
            open_engine_longs=open_engine_longs,
        )
        sig = str(row.get("signal") or "")
        if not market_open and sig in ("BUY", "PRIMED"):
            outcome = "BLOCKED_MARKET_CLOSED"
        row["outcome"] = outcome

    return flat_block, pdt_block, open_engine_longs


def _is_weekend_et() -> bool:
    return datetime.now(ZoneInfo("America/New_York")).weekday() >= 5


def _weekend_schwab_entry_preflight(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    signals: dict[str, Any],
) -> list[str]:
    """previewOrder each watchlist symbol; flag Schwab API entry blocks."""
    from schwab_execution import preview_entry_reject_messages, preview_order
    from schwab_order_builders import build_equity_market_order
    from schwab_sizing import qty_from_notional

    blocked: list[str] = []
    for sym in SYMBOLS:
        row = signals.setdefault(sym, {})
        px = float(row.get("price") or 0) or 10.0
        notional = float(row.get("entry_notional") or 0)
        qty = max(1, qty_from_notional(px, notional) if notional > 0 else 1)
        order = build_equity_market_order(sym, "BUY", qty)
        try:
            preview = preview_order(trade_client, settings, account_hash, order)
        except Exception as exc:
            row["schwab_entry_ok"] = None
            row["schwab_entry_block_reason"] = f"preflight error: {exc}"[:240]
            continue
        rejects = preview_entry_reject_messages(preview)
        if rejects:
            reason = "; ".join(rejects)[:240]
            row["schwab_entry_ok"] = False
            row["schwab_entry_block_reason"] = reason
            blocked.append(sym)
        else:
            row["schwab_entry_ok"] = True
            row["schwab_entry_block_reason"] = None
    return blocked


def _engine_note(pos_rows: list[dict[str, Any]]) -> str:
    from schwab_trader_engine import flat_rule_active

    syms = {str(p.get("symbol") or "").split()[0] for p in pos_rows}
    parts: list[str] = []
    if "BKU" in syms:
        parts.append(
            "BKU: week-only exception (warn, no engine trade) through Sun Jun 7."
        )
    weight_zero = sorted(s for s in syms if s and symbol_weight(s) == 0)
    if weight_zero:
        parts.append(
            f"{', '.join(weight_zero)}: weight 0 — engine will not trade or set stops."
        )
    if not flat_rule_active():
        parts.append(
            "From Mon Jun 8: flat book target ~$2,250 equity (Individual Cash POC)."
        )
    else:
        parts.append("Flat rule active — close legacy positions before engine trades.")
    return " ".join(parts) if parts else "Schwab shake-out POC — long only."


def _order_ts_et_date(order: dict[str, Any]):
    raw = order.get("closeTime") or order.get("enteredTime") or ""
    if not raw:
        return None
    try:
        ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return ts.astimezone(ZoneInfo("America/New_York")).date()
    except ValueError:
        return None


def _filled_notional(order: dict[str, Any]) -> float:
    qty = float(order.get("filledQuantity") or order.get("quantity") or 0)
    fill_px = _filled_price(order)
    if qty and fill_px is not None:
        return round(qty * fill_px, 2)
    return 0.0


def _order_close_ts(order: dict[str, Any]) -> datetime:
    raw = order.get("closeTime") or order.get("enteredTime") or ""
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _fifo_metrics_since_reset(
    orders: list[dict[str, Any]],
    *,
    since_et: str = RESET_DATE_ET,
) -> dict[str, float | int]:
    """FIFO closed round-trips since reset date (ET)."""
    try:
        since_date = datetime.strptime(since_et, "%Y-%m-%d").date()
    except ValueError:
        since_date = datetime.now(ZoneInfo("America/New_York")).date()
    events: list[tuple[datetime, str, str, float, float]] = []
    for order in _flatten_orders(orders):
        if str(order.get("status") or "").upper() != "FILLED":
            continue
        order_date = _order_ts_et_date(order)
        if order_date is None or order_date < since_date:
            continue
        trade = _order_trade_leg(order)
        if not trade:
            continue
        sym, side, qty, px, ts_raw = trade
        try:
            ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
        except ValueError:
            ts = _order_close_ts(order)
        events.append((ts, sym, side, float(qty), px))
    events.sort(key=lambda e: e[0])
    lots: dict[str, list[list[float]]] = {}
    realized = 0.0
    buy_total = 0.0
    sell_total = 0.0
    closed_count = 0
    for _ts, sym, side, qty, px in events:
        if side == "BUY":
            lots.setdefault(sym, []).append([qty, px])
            continue
        rem = qty
        while rem > 1e-9 and lots.get(sym):
            lot_qty, lot_px = lots[sym][0]
            take = min(rem, lot_qty)
            realized += take * (px - lot_px)
            buy_total += lot_px * take
            sell_total += px * take
            lot_qty -= take
            rem -= take
            if lot_qty <= 1e-9:
                lots[sym].pop(0)
                closed_count += 1
            else:
                lots[sym][0][0] = lot_qty
    return {
        "realized_pl": round(realized, 2),
        "closed_trade_count": closed_count,
        "buy_total": round(buy_total, 2),
        "sell_total": round(sell_total, 2),
    }


def _fifo_realized_today_et(orders: list[dict[str, Any]]) -> float:
    """FIFO realized P/L from today's FILLED equity orders (ET session)."""
    today = datetime.now(ZoneInfo("America/New_York")).date()
    events: list[tuple[datetime, str, str, float, float]] = []
    for order in _flatten_orders(orders):
        if str(order.get("status") or "").upper() != "FILLED":
            continue
        if _order_ts_et_date(order) != today:
            continue
        trade = _order_trade_leg(order)
        if not trade:
            continue
        sym, side, qty, px, ts_raw = trade
        try:
            ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
        except ValueError:
            ts = _order_close_ts(order)
        events.append((ts, sym, side, float(qty), px))
    events.sort(key=lambda e: e[0])
    lots: dict[str, list[list[float]]] = {}
    realized = 0.0
    for _ts, sym, side, qty, px in events:
        if side == "BUY":
            lots.setdefault(sym, []).append([qty, px])
            continue
        rem = qty
        while rem > 1e-9 and lots.get(sym):
            lot_qty, lot_px = lots[sym][0]
            take = min(rem, lot_qty)
            realized += take * (px - lot_px)
            lot_qty -= take
            rem -= take
            if lot_qty <= 1e-9:
                lots[sym].pop(0)
            else:
                lots[sym][0][0] = lot_qty
    return round(realized, 2)


def _ledger_from_orders(
    orders: list[dict[str, Any]],
    *,
    equity: float,
    unrealized: float,
    buying_power: float,
    broker_opening: float,
) -> dict[str, Any]:
    today = datetime.now(ZoneInfo("America/New_York")).date()
    buys = 0.0
    sells = 0.0
    for order in orders:
        if str(order.get("status") or "").upper() != "FILLED":
            continue
        if _order_ts_et_date(order) != today:
            continue
        leg = (order.get("orderLegCollection") or [{}])[0]
        instruction = (leg.get("instruction") or "").upper()
        notional = _filled_notional(order)
        if "BUY" in instruction:
            buys += notional
        elif "SELL" in instruction:
            sells += notional
    buys = round(buys, 2)
    sells = round(sells, 2)
    fifo_realized = _fifo_realized_today_et(orders)
    session_opening = round(equity - unrealized - fifo_realized, 2)
    transfer_adjusted = abs(broker_opening - session_opening) > max(
        250.0, abs(broker_opening) * 0.05
    )
    if transfer_adjusted:
        current_bp = round(buying_power, 2)
        overall_bp = round(buying_power, 2)
    else:
        current_bp = round(max(session_opening - buys + unrealized, 0), 2)
        overall_bp = round(max(session_opening - buys + sells, 0), 2)
    return {
        "opening_equity": session_opening,
        "buys_today": buys,
        "sells_unsettled_today": sells,
        "realized_pl_today": fifo_realized,
        "current_buying_power": current_bp,
        "overall_buying_power": overall_bp,
        "transfer_adjusted": transfer_adjusted,
    }


def build_payload() -> dict[str, Any]:
    from config_loader import load_settings
    from schwab_data import build_schwab_client, is_us_equity_rth
    from schwab_execution import build_trading_client, fetch_securities_account, get_orders, resolve_account_hash
    from schwab_trader_engine import (
        MAX_OPEN_POSITIONS,
        TARGET_EQUITY,
        account_equity,
        audit_unmanaged_positions,
        default_state_path,
        ensure_session_start_equity,
        flat_rule_active,
        load_state,
        save_state,
    )

    settings = load_settings()
    trade_client = build_trading_client(settings)
    data_client = build_schwab_client(settings)
    account_hash = resolve_account_hash(trade_client, settings)

    sec = fetch_securities_account(trade_client, account_hash)
    balances = sec.get("currentBalances") or {}
    initial = sec.get("initialBalances") or {}
    equity = account_equity(sec)
    opening_equity = float(
        initial.get("equity") or initial.get("accountValue") or 0
    ) or equity
    broker_opening = opening_equity
    cash = float(balances.get("cashBalance") or balances.get("totalCash") or 0)
    buying_power = float(
        balances.get("buyingPower")
        or balances.get("cashAvailableForTrading")
        or cash
        or 0
    )
    positions_raw = sec.get("positions") or []
    positions = [
        _position_row(p)
        for p in positions_raw
        if float(p.get("longQuantity") or 0) or float(p.get("shortQuantity") or 0)
    ]
    held = {p["symbol"].split()[0]: p for p in positions}
    deployed = sum(abs(float(p.get("market_value") or 0)) for p in positions)
    exposure_pct = round(deployed / equity * 100, 2) if equity > 0 else 0.0
    unrealized_total = round(sum(float(p.get("unrealized_pl") or 0) for p in positions), 2)

    state = load_state(default_state_path(os.environ.get("TRADING_SETTINGS_DIR")))
    pos_rows = [
        {
            "symbol": p["symbol"].split()[0],
            "side": p.get("side", "long"),
            "qty": int(p.get("qty") or 0),
            "market_value": float(p.get("market_value") or 0),
            "current_price": float(p.get("current_price") or p.get("entry_price") or 0),
            "entry_price": float(p.get("entry_price") or 0),
        }
        for p in positions
    ]
    position_warnings = [
        {"symbol": w.symbol, "code": w.code, "message": w.message}
        for w in audit_unmanaged_positions(pos_rows, state)
    ]

    metrics_from_dt = datetime.now(timezone.utc) - timedelta(days=METRICS_LOOKBACK_DAYS)
    from_dt = datetime.now(timezone.utc) - timedelta(days=ORDER_LOOKBACK_DAYS)
    order_kw = {"from_entered_datetime": from_dt, "max_results": 3000}
    orders_all: list[dict[str, Any]] = []
    orders_filled: list[dict[str, Any]] = []
    try:
        raw = get_orders(trade_client, settings, account_hash, **order_kw)
        orders_all = raw if isinstance(raw, list) else []
    except Exception as exc:
        logging.getLogger(__name__).warning("get_orders failed: %s", exc)
    try:
        raw = get_orders(trade_client, settings, account_hash, **order_kw, status="FILLED")
        orders_filled = raw if isinstance(raw, list) else []
    except Exception as exc:
        logging.getLogger(__name__).warning("get_orders FILLED failed: %s", exc)
    orders_metrics: list[dict[str, Any]] = []
    try:
        metrics_kw = {
            "from_entered_datetime": metrics_from_dt,
            "max_results": 3000,
            "status": "FILLED",
        }
        raw = get_orders(trade_client, settings, account_hash, **metrics_kw)
        orders_metrics = raw if isinstance(raw, list) else []
    except Exception as exc:
        logging.getLogger(__name__).warning("get_orders metrics lookback failed: %s", exc)
        orders_metrics = orders_filled
    orders = _merge_orders_by_id(orders_all, orders_filled)
    orders_for_metrics = _merge_orders_by_id(orders_filled, orders_metrics)
    orders_sorted = sorted(
        orders,
        key=lambda o: str(o.get("closeTime") or o.get("enteredTime") or ""),
        reverse=True,
    )
    recent_orders = [_recent_order_row(o) for o in orders_sorted[:RECENT_ORDER_LIMIT]]
    filled_orders = [o for o in orders if str(o.get("status") or "").upper() == "FILLED"]
    activity_log = [row for o in filled_orders if (row := _activity_row(o))]
    ledger = _ledger_from_orders(
        orders_sorted,
        equity=equity,
        unrealized=unrealized_total,
        buying_power=buying_power,
        broker_opening=broker_opening,
    )
    reset_metrics = _fifo_metrics_since_reset(orders_for_metrics)
    daily_change = round(equity - broker_opening, 2) if broker_opening > 0 else 0.0
    daily_change_pct = (
        round((daily_change / broker_opening) * 100, 2) if broker_opening > 0 else 0.0
    )

    starting_equity = ensure_session_start_equity(state, equity)
    state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    save_state(state_path, state)
    signals = _scan_signals(
        data_client,
        held,
        equity=equity,
        starting_equity=starting_equity,
        positions=pos_rows,
    )
    market_open = is_us_equity_rth()
    flat_block, pdt_block, open_engine_longs = _enrich_signal_outcomes(
        signals, pos_rows, state, sec, market_open=market_open
    )
    schwab_preflight_blocked: list[str] = []
    if _is_weekend_et():
        schwab_preflight_blocked = _weekend_schwab_entry_preflight(
            trade_client, settings, account_hash, signals
        )
    sig_vals = [s for s in signals.values() if s.get("signal") not in ("NO_DATA", None)]
    now = datetime.now(timezone.utc)

    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scan_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "version": VERSION,
        "environment": "schwab-live",
        "broker": "schwab",
        "dashboard_key": DASHBOARD_KEY,
        "feed_status": "live",
        "market_open": market_open,
        "market_status_label": "Market Open" if market_open else "Market Closed",
        "long_entries_enabled": True,
        "short_entries_enabled": False,
        "allow_shorts": False,
        "value_zone_enabled": True,
        "symbols": list(SYMBOLS),
        "symbol_labels": SYMBOL_LABELS,
        "watchlist_path": str(watchlist_path()),
        "symbol_weights": {s: symbol_weight(s) for s in SYMBOLS},
        "symbol_trade": broker_trade_matrix(),
        "engine_mode": "long_only_pdt",
        "engine_note": _engine_note(pos_rows),
        "flat_rule_active": flat_rule_active(),
        "flat_rule_effective_et": "2026-06-08",
        "flat_rule_block": flat_block,
        "pdt_block": pdt_block,
        "max_open_positions": MAX_OPEN_POSITIONS,
        "open_engine_long_positions": open_engine_longs,
        "target_equity": TARGET_EQUITY,
        "position_warnings": position_warnings,
        "account": {
            "account_number": str(sec.get("accountNumber") or ""),
            "account_type": sec.get("type") or "",
            "equity": round(equity, 2),
            "cash_balance": round(cash, 2),
            "buying_power": round(buying_power, 2),
            "exposure_pct": exposure_pct,
            "exposure_cap": EXPOSURE_CAP_PCT,
            "deployed_notional": round(deployed, 2),
            "unrealized_pl": unrealized_total,
            "working_balance": round(equity, 2),
            "opening_equity": ledger["opening_equity"],
            "session_opening_working_balance": ledger["opening_equity"],
            "last_equity": round(broker_opening, 2),
            "daily_change": daily_change,
            "daily_change_pct": daily_change_pct,
            "reset_date": RESET_DATE_ET,
            "realized_pl_since_reset": reset_metrics["realized_pl"],
            "realized_pl_today": ledger["realized_pl_today"],
            "buys_today": ledger["buys_today"],
            "sells_unsettled_today": ledger["sells_unsettled_today"],
            "current_buying_power": ledger["current_buying_power"],
            "overall_buying_power": ledger["overall_buying_power"],
            "transfer_adjusted": ledger.get("transfer_adjusted", False),
        },
        "paper_metrics": {
            "closed_trade_count": reset_metrics["closed_trade_count"],
            "realized_pl": reset_metrics["realized_pl"],
            "metrics_start": f"{RESET_DATE_ET}T00:00:00",
        },
        "informationals": {
            "working_balance_label": "Schwab account equity (live)",
            "max_order_notional": 50.0,
            "max_deployed_notional": 400.0,
            "max_daily_balance_loss": 100.0,
            "target_equity_from": "2026-06-08",
            "target_equity": TARGET_EQUITY,
        },
        "positions": positions,
        "signals": signals,
        "schwab_preflight_blocked": schwab_preflight_blocked,
        "recent_orders": recent_orders,
        "activity_log": activity_log,
        "session_stats": {
            "open_positions": len(positions),
            "long_positions": sum(1 for p in positions if p.get("side") == "long"),
            "short_positions": sum(1 for p in positions if p.get("side") == "short"),
            "market_value": round(deployed, 2),
            "buy_signals": sum(1 for s in sig_vals if s.get("signal") == "BUY"),
            "sell_signals": sum(1 for s in sig_vals if s.get("signal") == "SELL"),
            "primed_signals": sum(1 for s in sig_vals if s.get("signal") == "PRIMED"),
            "hold_signals": sum(1 for s in sig_vals if s.get("signal") == "HOLD"),
            "engine": "Long only · value zone · PDT",
            "max_exposure_pct": EXPOSURE_CAP_PCT,
        },
    }


def upload_s3(payload: dict[str, Any], *, quiet: bool = False) -> None:
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("boto3 required for --upload") from exc

    body = json.dumps(payload, indent=2).encode("utf-8")
    boto3.client("s3").put_object(
        Bucket=S3_BUCKET,
        Key=DASHBOARD_KEY,
        Body=body,
        ContentType="application/json",
        CacheControl="no-cache",
    )
    if not quiet:
        print(f"Uploaded s3://{S3_BUCKET}/{DASHBOARD_KEY}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upload", action="store_true", help="Upload JSON to S3 after local write")
    ap.add_argument("--out", default=str(LOCAL_OUT), help="Local output path")
    args = ap.parse_args()

    os.environ.setdefault("TRADING_SETTINGS_DIR", str(ROOT.parent / "Trading" / "live"))
    os.environ.setdefault("SCHWAB_EXECUTION_ENABLED", "1")

    payload = build_payload()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out}")
    print(
        f"account={payload['account']['account_number']} "
        f"equity=${payload['account']['equity']} "
        f"positions={len(payload['positions'])} "
        f"orders={len(payload['recent_orders'])} "
        f"signals={len(payload['signals'])} "
        f"market={payload['market_status_label']}"
    )
    blocked = payload.get("schwab_preflight_blocked") or []
    if blocked:
        print(f"Weekend Schwab preflight — API would block entry: {', '.join(blocked)}")

    if args.upload:
        upload_s3(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
