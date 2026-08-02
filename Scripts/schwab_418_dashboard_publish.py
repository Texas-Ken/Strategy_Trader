#!/usr/bin/env python3
"""
Publish Schwab EMA9 dashboard feed -> Dashboard/schwab-ema9-live-data.json (+ optional S3).

  set TRADING_SETTINGS_DIR=C:\\Users\\devuk\\OneDrive\\Coding Projects\\Trading\\live
  py Scripts/schwab_418_dashboard_publish.py
  py Scripts/schwab_418_dashboard_publish.py --upload
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VERSION = "1.1.3"
DASHBOARD_KEY = "schwab-ema9-live-data.json"
LOCAL_OUT = ROOT / "Dashboard" / DASHBOARD_KEY
ORDER_LOOKBACK_DAYS = 14
RECENT_ORDER_LIMIT = 5
EXPOSURE_CAP_PCT = 40.0


def sleeve_buying_power(working_balance: float, deployed: float) -> float:
    """EMA9 lane: available capital = framework sleeve minus open MV (not full broker BP)."""
    return round(max(float(working_balance) - float(deployed), 0), 2)


from schwab_live_dashboard_publish import (  # noqa: E402
    S3_BUCKET,
    _activity_row,
    _flatten_orders,
    _fifo_metrics_since_reset,
    _fifo_realized_today_et,
    _ledger_from_orders,
    _merge_orders_by_id,
    _order_trade_leg,
    _position_row,
    _recent_order_row,
    _working_balance_session_fields,
    upload_s3,
)
from trader_contract import (  # noqa: E402
    MAX_DAILY_BALANCE_LOSS_DOLLARS,
    daily_loss_lockout_active,
    ensure_session_start_value,
)
from watchlist_418 import symbols_418, watchlist_418_path  # noqa: E402


def _sleeve_orders(
    orders: list[dict[str, Any]], watchlist_set: set[str]
) -> list[dict[str, Any]]:
    """EMA9 sleeve FIFO — watchlist symbols only (shared Schwab account)."""
    kept: list[dict[str, Any]] = []
    for order in _flatten_orders(orders):
        trade = _order_trade_leg(order)
        if trade and trade[0] in watchlist_set:
            kept.append(order)
    return kept


def _418_signal_row(row: dict[str, Any], *, outcome: str) -> dict[str, Any]:
    sig = str(row.get("signal") or "NO_DATA")
    crossed = bool(row.get("crossed_up"))
    above = bool(row.get("above_ema9"))
    return {
        **row,
        "outcome": outcome,
        "crossed_up": crossed,
        "crossed_down": bool(row.get("crossed_down")),
        "ema_above": above,
        "price_above_emas": above,
        "rsi_buy_ok": sig == "BUY" or crossed,
        "ema_fast": row.get("ema9"),
        "ema_slow": row.get("ema9"),
        "ema_gap": 0.0 if row.get("ema9") is not None else None,
    }


def _enrich_418_outcomes(
    signals: dict[str, dict[str, Any]],
    *,
    held: dict[str, dict[str, Any]],
    state: dict[str, Any],
    market_open: bool,
    metrics_active: bool,
    sleeve_balance: float,
) -> tuple[bool, str | None]:
    from schwab_418_ema9_engine import (
        MAX_OPEN_POSITIONS,
        resolve_418_scan_outcome,
    )

    start_wb = ensure_session_start_value(state, "start_working_balance", sleeve_balance)
    loss_lockout = daily_loss_lockout_active(start_wb, sleeve_balance)
    open_positions = sum(1 for s in signals.values() if int(s.get("held_qty") or 0) > 0)

    for sym, row in signals.items():
        held_qty = int((held.get(sym) or {}).get("qty") or row.get("held_qty") or 0)
        outcome = resolve_418_scan_outcome(
            sym,
            row,
            held_qty=held_qty,
            decision=None,
            dry_run=True,
            metrics_active_now=metrics_active,
            open_positions=open_positions,
            state=state,
            sleeve_balance=sleeve_balance,
        )
        if loss_lockout and held_qty <= 0 and str(row.get("signal") or "") == "BUY":
            outcome = "BLOCKED_DAILY_LOSS"
        if not market_open:
            outcome = "BLOCKED_MARKET_CLOSED"
        signals[sym] = _418_signal_row(row, outcome=outcome)

    block = "daily_loss_lockout" if loss_lockout else None
    return loss_lockout, block


def build_418_payload(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    from config_loader import load_settings
    from schwab_418_ema9_engine import (
        FRAMEWORK_BASE,
        MAX_OPEN_POSITIONS,
        MAX_ORDER_NOTIONAL,
        METRICS_START_RAW,
        default_state_path,
        ema9_max_trade_loss_dollars,
        ensure_framework_state,
        load_state,
        metrics_active,
        save_state,
        scan_symbols,
        working_balance,
    )
    from schwab_418_lane import account_number_for_lane
    from schwab_data import is_us_equity_rth
    from schwab_execution import (
        build_trading_client,
        fetch_securities_account,
        get_orders,
        resolve_account_hash_for_suffix,
    )

    trade_cap = ema9_max_trade_loss_dollars()
    symbols = symbols_418()
    if not symbols:
        raise RuntimeError("418 watchlist empty — check Config/symbols_watchlist_418.json")

    if settings is None:
        settings = load_settings()
    trade_client = build_trading_client(settings)
    data_client = trade_client
    account_hash = resolve_account_hash_for_suffix(
        trade_client, settings, account_number_for_lane()
    )
    sec = fetch_securities_account(trade_client, account_hash)
    balances = sec.get("currentBalances") or {}
    initial = sec.get("initialBalances") or {}
    equity = float(
        (balances.get("liquidationValue") or balances.get("equity") or 0)
        or (initial.get("equity") or initial.get("accountValue") or 0)
    )
    broker_opening = float(
        initial.get("equity") or initial.get("accountValue") or 0
    ) or equity
    cash = float(balances.get("cashBalance") or balances.get("totalCash") or 0)
    broker_buying_power = float(
        balances.get("buyingPower")
        or balances.get("cashAvailableForTrading")
        or cash
        or 0
    )
    broker_equity = equity

    watchlist_set = set(symbols)
    positions_raw = sec.get("positions") or []
    positions = [
        _position_row(p)
        for p in positions_raw
        if float(p.get("longQuantity") or 0) or float(p.get("shortQuantity") or 0)
    ]
    positions = [p for p in positions if p["symbol"].split()[0] in watchlist_set]
    held = {p["symbol"].split()[0]: p for p in positions}
    deployed = sum(abs(float(p.get("market_value") or 0)) for p in positions)
    unrealized_total = round(sum(float(p.get("unrealized_pl") or 0) for p in positions), 2)

    state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    state = load_state(state_path)
    ensure_framework_state(state)
    sleeve_balance = working_balance(state)
    start_wb = ensure_session_start_value(state, "start_working_balance", sleeve_balance)
    save_state(state_path, state)

    held_map = {
        sym: {
            "symbol": sym,
            "qty": int((held.get(sym) or {}).get("qty") or 0),
            "avg_price": float((held.get(sym) or {}).get("entry_price") or 0),
        }
        for sym in symbols
    }
    scan_rows = scan_symbols(data_client, symbols, held_map)
    signals = {r["symbol"]: dict(r) for r in scan_rows}

    market_open = is_us_equity_rth()
    metrics_on = metrics_active()
    loss_lockout, daily_block = _enrich_418_outcomes(
        signals,
        held=held,
        state=state,
        market_open=market_open,
        metrics_active=metrics_on,
        sleeve_balance=sleeve_balance,
    )

    from_dt = datetime.now(timezone.utc) - timedelta(days=ORDER_LOOKBACK_DAYS)
    order_kw = {"from_entered_datetime": from_dt, "max_results": 3000}
    orders_all: list[dict[str, Any]] = []
    orders_filled: list[dict[str, Any]] = []
    try:
        raw = get_orders(trade_client, settings, account_hash, **order_kw)
        orders_all = raw if isinstance(raw, list) else []
    except Exception as exc:
        logging.getLogger(__name__).warning("418 get_orders failed: %s", exc)
    try:
        raw = get_orders(trade_client, settings, account_hash, **order_kw, status="FILLED")
        orders_filled = raw if isinstance(raw, list) else []
    except Exception as exc:
        logging.getLogger(__name__).warning("418 get_orders FILLED failed: %s", exc)

    orders = _merge_orders_by_id(orders_all, orders_filled)
    orders_sorted = sorted(
        orders,
        key=lambda o: str(o.get("closeTime") or o.get("enteredTime") or ""),
        reverse=True,
    )
    recent_orders = [_recent_order_row(o) for o in orders_sorted[:RECENT_ORDER_LIMIT]]
    filled_orders = [o for o in orders if str(o.get("status") or "").upper() == "FILLED"]
    activity_log = [
        row
        for o in filled_orders
        if (row := _activity_row(o)) and row.get("symbol", "").split()[0] in watchlist_set
    ]

    sleeve_orders = _sleeve_orders(orders, watchlist_set)
    reset_metrics = _fifo_metrics_since_reset(sleeve_orders, since_et=METRICS_START_RAW)
    fifo_realized_today = _fifo_realized_today_et(sleeve_orders)
    fifo_realized_reset = float(reset_metrics["realized_pl"])
    sleeve_balance = round(float(FRAMEWORK_BASE) + fifo_realized_reset, 2)
    sleeve_available = sleeve_buying_power(sleeve_balance, deployed)
    ledger = _ledger_from_orders(
        sleeve_orders,
        equity=sleeve_balance,
        unrealized=unrealized_total,
        buying_power=sleeve_available,
        broker_opening=broker_opening,
        deployed=deployed,
    )
    fw = state.setdefault("framework", {})
    fw["pl_delta"] = round(fifo_realized_reset, 2)
    save_state(state_path, state)

    framework_pl = round(sleeve_balance - float(FRAMEWORK_BASE), 2)
    wb_opening, _, session_pl = _working_balance_session_fields(
        equity=sleeve_balance,
        unrealized=unrealized_total,
        ledger=ledger,
        framework_base=float(FRAMEWORK_BASE),
        framework_pl=framework_pl,
        reset_date_et=METRICS_START_RAW,
    )
    wb_realized = fifo_realized_today
    daily_change_pct = round((session_pl / wb_opening) * 100, 2) if wb_opening > 0 else 0.0
    exposure_pct = round(deployed / sleeve_balance * 100, 2) if sleeve_balance > 0 else 0.0
    sig_vals = [s for s in signals.values() if s.get("signal") not in ("NO_DATA", None)]
    now = datetime.now(timezone.utc)

    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scan_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "version": VERSION,
        "environment": "schwab-ema9-live",
        "broker": "schwab",
        "dashboard_key": DASHBOARD_KEY,
        "feed_status": "live",
        "market_open": market_open,
        "market_status_label": "Market Open" if market_open else "Market Closed",
        "long_entries_enabled": metrics_on and not loss_lockout,
        "short_entries_enabled": False,
        "allow_shorts": False,
        "value_zone_enabled": False,
        "signal_engine": "ema9",
        "symbols": sorted(symbols),
        "watchlist_path": str(watchlist_418_path()),
        "engine_mode": "ema9_long_only",
        "engine_note": (
            f"Schwab EMA9 sleeve — framework ${FRAMEWORK_BASE:,.0f} from {METRICS_START_RAW}; "
            f"max trade loss ${trade_cap:.2f}; max daily loss ${MAX_DAILY_BALANCE_LOSS_DOLLARS:.2f}."
        ),
        "daily_loss_lockout": loss_lockout,
        "daily_loss_block": daily_block,
        "max_open_positions": MAX_OPEN_POSITIONS,
        "open_engine_long_positions": sum(
            1 for p in positions if p.get("side") == "long"
        ),
        "account": {
            "account_number": str(sec.get("accountNumber") or account_number_for_lane()),
            "account_type": sec.get("type") or "MARGIN",
            "equity": round(sleeve_balance, 2),
            "broker_equity": round(broker_equity, 2),
            "cash_balance": round(cash, 2),
            "buying_power": sleeve_available,
            "broker_buying_power": round(broker_buying_power, 2),
            "exposure_pct": exposure_pct,
            "exposure_cap": EXPOSURE_CAP_PCT,
            "deployed_notional": round(deployed, 2),
            "unrealized_pl": unrealized_total,
            "working_balance": round(sleeve_balance, 2),
            "opening_equity": wb_opening,
            "session_opening_working_balance": round(wb_opening, 2),
            "daily_change": session_pl,
            "daily_change_pct": daily_change_pct,
            "reset_date": METRICS_START_RAW,
            "reset_timestamp": f"{METRICS_START_RAW}T00:00:00",
            "realized_pl_since_reset": reset_metrics["realized_pl"],
            "framework_pl_since_reset": framework_pl,
            "total_buys_since_reset": reset_metrics["buy_total"],
            "total_sells_since_reset": reset_metrics["sell_total"],
            "closed_trades_since_reset": int(reset_metrics["closed_trade_count"]),
            "overall_gain_pct_since_reset": (
                round(framework_pl / float(FRAMEWORK_BASE) * 100, 2)
                if float(FRAMEWORK_BASE) > 0
                else 0.0
            ),
            "realized_pl_today": wb_realized,
            "buys_today": ledger["buys_today"],
            "sells_unsettled_today": ledger["sells_unsettled_today"],
            "transfer_adjusted": ledger.get("transfer_adjusted", False),
            "framework_base": float(FRAMEWORK_BASE),
            "metrics_start_et": METRICS_START_RAW,
        },
        "reset_metrics": {
            "metrics_start": f"{METRICS_START_RAW}T00:00:00",
            "closed_trade_count": reset_metrics["closed_trade_count"],
            "realized_pl_fifo": reset_metrics["realized_pl"],
            "buy_total_closed": reset_metrics["buy_total"],
            "sell_total_closed": reset_metrics["sell_total"],
        },
        "paper_metrics": {
            "metrics_start": f"{METRICS_START_RAW}T00:00:00",
            "framework_base": float(FRAMEWORK_BASE),
            "closed_trade_count": reset_metrics["closed_trade_count"],
            "realized_pl": reset_metrics["realized_pl"],
        },
        "informationals": {
            "working_balance_label": "EMA9 framework sleeve",
            "max_order_notional": float(MAX_ORDER_NOTIONAL),
            "max_deployed_notional": round(sleeve_balance * 0.40, 2) if sleeve_balance > 0 else 0.0,
            "max_daily_balance_loss": float(MAX_DAILY_BALANCE_LOSS_DOLLARS),
            "max_trade_loss": float(trade_cap),
            "framework_base": float(FRAMEWORK_BASE),
            "metrics_start_et": METRICS_START_RAW,
        },
        "positions": positions,
        "signals": signals,
        "recent_orders": recent_orders,
        "activity_log": activity_log,
        "session_stats": {
            "open_positions": len(positions),
            "long_positions": sum(1 for p in positions if p.get("side") == "long"),
            "market_value": round(deployed, 2),
            "buy_signals": sum(1 for s in sig_vals if s.get("signal") == "BUY"),
            "sell_signals": sum(1 for s in sig_vals if s.get("signal") == "SELL"),
            "hold_signals": sum(1 for s in sig_vals if s.get("signal") == "HOLD"),
            "engine": "Long only · 9 EMA · 1m",
            "max_exposure_pct": EXPOSURE_CAP_PCT,
        },
    }


def publish_418_feed(*, quiet: bool = True, settings: dict[str, Any] | None = None) -> None:
    if os.environ.get("SCHWAB_418_DASHBOARD_PUBLISH", "1").strip().lower() in (
        "0",
        "false",
        "no",
    ):
        return
    log = logging.getLogger("schwab_418_dashboard_publish")
    try:
        payload = build_418_payload(settings=settings)
        LOCAL_OUT.parent.mkdir(parents=True, exist_ok=True)
        LOCAL_OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        upload_s3(payload, key=DASHBOARD_KEY, quiet=quiet)
        if quiet:
            log.debug(
                "EMA9 dashboard published: s3://%s/%s (%d positions)",
                S3_BUCKET,
                DASHBOARD_KEY,
                len(payload.get("positions") or []),
            )
        else:
            log.info(
                "EMA9 dashboard published: s3://%s/%s (%d positions)",
                S3_BUCKET,
                DASHBOARD_KEY,
                len(payload.get("positions") or []),
            )
    except Exception as exc:
        log.warning("EMA9 dashboard publish failed: %s", exc)


def main() -> int:
    ap = argparse.ArgumentParser(description="Publish Schwab EMA9 dashboard JSON")
    ap.add_argument("--upload", action="store_true", help="Upload JSON to S3 after local write")
    ap.add_argument("--out", default=str(LOCAL_OUT), help="Local output path")
    args = ap.parse_args()

    os.environ.setdefault("TRADING_SETTINGS_DIR", str(ROOT.parent / "Trading" / "live"))
    os.environ.setdefault("SCHWAB_EXECUTION_ENABLED", "1")

    payload = build_418_payload()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out}")
    print(
        f"account={payload['account']['account_number']} "
        f"sleeve_wb=${payload['account']['working_balance']} "
        f"positions={len(payload['positions'])} "
        f"signals={len(payload['signals'])} "
        f"market={payload['market_status_label']}"
    )
    if args.upload:
        upload_s3(payload, key=DASHBOARD_KEY, quiet=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
