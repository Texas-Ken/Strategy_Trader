#!/usr/bin/env python3
"""
One-time repair: rebuild paper S3 data.json activity_log from Alpaca FILL history.

Purpose
-------
Restore broker-truth fills (e.g. Fri 2026-05-22 CDXS/BLZE/MARA) removed from the
published feed when activity_log was limited to the current SYMBOLS watchlist.

Does NOT modify Alpaca_Trader.py. A running paper trader will overwrite this on the
next write_dashboard_data() — stop the trader before --upload, or re-run after.

Usage (repo root):
    py Scripts/repair_paper_data_json_once.py --dry-run
    py Scripts/repair_paper_data_json_once.py --upload
    py Scripts/repair_paper_data_json_once.py --dry-run --date 2026-05-22
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ANALYZER_DIR = PROJECT_ROOT / "Documentation" / "Trade Analyzer"
TRADING_ROOT = Path(
    os.getenv("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading")
)
for p in (PROJECT_ROOT, ANALYZER_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

os.environ["TRADING_ENV"] = "paper"
os.environ["DASHBOARD_S3_KEY"] = "data.json"
os.environ["TRADING_SETTINGS_DIR"] = str(TRADING_ROOT / "paper")

import analyzer_core as ac  # noqa: E402
import Alpaca_Trader as AT  # noqa: E402
from dashboard_account_contract import paper_realized_pl_from_activity  # noqa: E402

PAPER_FEED = "https://sweetstrategytrader.com/data.json"
OUT_PATH = PROJECT_ROOT / "Dashboard" / "data.json.repaired"
DISPLAY_AFTER_ET = "2026-05-20T00:00:00"
ACTIVITY_LIMIT = 50
TRADE_EVENTS = frozenset({"BUY", "SELL", "SELL_SHORT", "CLOSE", "ORDER"})


def _et_to_utc_iso(et_timestamp: str) -> str:
    dt = datetime.strptime(et_timestamp[:19], "%Y-%m-%dT%H:%M:%S")
    dt = dt.replace(tzinfo=ZoneInfo("America/New_York"))
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _activity_rows_from_alpaca(*, after_iso_utc: str) -> list[dict[str, Any]]:
    """All Alpaca FILL symbols (no SYMBOLS watchlist filter)."""
    from config_loader import apply_trading_lane_env, get_broker_config, load_settings

    apply_trading_lane_env("paper")
    settings = load_settings()
    broker = get_broker_config(settings, "paper")
    import alpaca_trade_api as tradeapi

    api = tradeapi.REST(
        broker["api_key"],
        broker["secret_key"],
        broker.get("base_url") or "",
        api_version="v2",
    )
    activities = api.get_activities(activity_types="FILL", after=after_iso_utc)

    rows: list[dict[str, Any]] = []
    for a in activities:
        symbol = getattr(a, "symbol", "") or ""
        side = str(getattr(a, "side", "") or "").lower()
        qty = float(getattr(a, "qty", 0) or 0)
        price = float(getattr(a, "price", 0) or 0)
        if not symbol or qty <= 0 or price <= 0:
            continue
        amount = qty * price
        if side == "buy":
            amount = -amount
        if side == "sell_short":
            event = "SELL_SHORT"
        elif side == "sell":
            event = "SELL"
        elif side == "buy":
            event = "BUY"
        else:
            event = side.upper() if side else "FILL"

        raw_ts = getattr(a, "transaction_time", None) or getattr(a, "date", None)
        if isinstance(raw_ts, datetime):
            ts = raw_ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        else:
            ts = str(raw_ts).replace("T", " ").replace("Z", "").split(".")[0]

        rows.append({
            "timestamp_utc": ts,
            "symbol": symbol,
            "event": event,
            "status": "FILLED",
            "qty": int(qty) if qty.is_integer() else qty,
            "price": round(price, 4),
            "amount": round(amount, 2),
            "detail": f"{event} {qty:g}x @ ${price:.4f}",
        })

    rows.sort(key=lambda x: x["timestamp_utc"], reverse=True)
    return rows[:ACTIVITY_LIMIT]


def _paper_metrics_block(activity: list[dict[str, Any]]) -> dict[str, Any]:
    symbols = frozenset(e["symbol"] for e in activity if e.get("symbol"))
    fills = ac.activity_to_fills(activity, symbols=symbols, since_utc=None)
    closed = ac.closed_round_trips_from_fills(fills, symbols=symbols)
    if not closed:
        return {
            "closed_trade_count": 0,
            "wins": 0,
            "losses": 0,
            "win_rate_pct": None,
            "realized_pl": 0.0,
            "avg_r": None,
            "realized_rr": None,
            "rr_available": False,
            "metrics_start": AT.PAPER_METRICS_START_ET,
            "trades": [],
        }

    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] < 0]
    realized_pl = round(sum(t["pnl"] for t in closed), 2)
    r_values = [t["r_multiple"] for t in closed if t["r_multiple"] is not None]
    avg_r = round(sum(r_values) / len(r_values), 2) if r_values else None
    win_r = [t["r_multiple"] for t in wins if t["r_multiple"] is not None]
    loss_r = [abs(t["r_multiple"]) for t in losses if t["r_multiple"] is not None]
    realized_rr = None
    if win_r and loss_r:
        realized_rr = round(
            (sum(win_r) / len(win_r)) / (sum(loss_r) / len(loss_r)),
            2,
        )
    losing_rate_pct = round(len(losses) / len(closed) * 100, 1)
    win_rate_pct = round(100.0 - losing_rate_pct, 1)
    return {
        "closed_trade_count": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": win_rate_pct,
        "realized_pl": realized_pl,
        "avg_r": avg_r,
        "realized_rr": realized_rr,
        "rr_available": realized_rr is not None,
        "metrics_start": AT.PAPER_METRICS_START_ET,
        "trades": closed[-20:],
    }


def _load_feed() -> dict[str, Any]:
    try:
        with urllib.request.urlopen(PAPER_FEED, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"_load_error": str(exc)}


def _print_day(activity: list[dict[str, Any]], et_date: str) -> None:
    legs = [
        e for e in activity
        if e.get("event") in TRADE_EVENTS
        and ac._ts_et_date(e.get("timestamp_utc") or "") == et_date
    ]
    symbols = frozenset(e.get("symbol") for e in legs if e.get("symbol"))
    fifo = paper_realized_pl_from_activity(activity, today_et=et_date, symbols=symbols)
    print(f"\n--- Paper Fri {et_date} (repaired activity_log, all symbols) ---")
    print(f"Fills: {len(legs)}  FIFO P/L: ${fifo:.2f}")
    for e in sorted(legs, key=lambda x: x.get("timestamp_utc", "")):
        print(
            f"  {e.get('timestamp_utc')} {e.get('symbol')} {e.get('event')} "
            f"{e.get('qty')} @ {e.get('price')} amt={e.get('amount')}"
        )


def _refresh_account(payload: dict[str, Any]) -> None:
    try:
        acct = AT.api.get_account()
        payload.setdefault("account", {})
        payload["account"]["equity"] = round(float(acct.equity), 2)
        payload["account"]["buying_power"] = round(float(acct.buying_power), 2)
    except Exception as exc:
        print(f"WARN: could not refresh Alpaca account block: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description="One-time paper data.json activity_log repair")
    parser.add_argument("--dry-run", action="store_true", help="Write Dashboard/data.json.repaired only")
    parser.add_argument("--upload", action="store_true", help="Upload repaired JSON to S3 data.json")
    parser.add_argument("--date", metavar="YYYY-MM-DD", help="Print FIFO summary for this ET day")
    args = parser.parse_args()
    if not args.dry_run and not args.upload:
        parser.error("Specify --dry-run and/or --upload")

    after_utc = _et_to_utc_iso(DISPLAY_AFTER_ET)
    print(f"Fetching Alpaca paper FILLs after {after_utc} (all symbols)...")
    activity = _activity_rows_from_alpaca(after_iso_utc=after_utc)
    print(f"activity_log rows: {len(activity)}")
    syms = sorted({e["symbol"] for e in activity})
    print(f"symbols: {syms}")

    base = _load_feed()
    if "_load_error" in base:
        print(f"WARN: could not load current S3 feed: {base['_load_error']}")
        base = {
            "version": AT.VERSION,
            "environment": "paper",
            "dashboard_key": "data.json",
            "account": {"opening_equity": 1000.0, "working_balance": 1000.0, "equity": 1000.0},
            "positions": [],
            "signals": {},
            "eod_state": {"lockout": False, "flatten_done": False, "audit_done": False},
            "market_open": False,
        }

    payload = dict(base)
    payload["activity_log"] = activity
    payload["paper_metrics"] = _paper_metrics_block(activity)
    payload["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload["version"] = AT.VERSION
    payload["paper_data_repair"] = {
        "repaired_at_utc": payload["generated_at"],
        "scope": "all_alpaca_fills_since_trade_log_display_after",
        "display_after_et": DISPLAY_AFTER_ET,
        "note": "One-time repair; trader publish reverts to SYMBOLS-only on next write.",
    }
    _refresh_account(payload)

    et_report = args.date or "2026-05-22"
    _print_day(activity, et_report)

    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_PATH}")

    if args.upload:
        if not AT.BOTO3_AVAILABLE:
            print("ERROR: boto3 not available — cannot upload.")
            return 1
        import boto3

        boto3.client("s3").put_object(
            Bucket=AT.DASHBOARD_S3_BUCKET,
            Key=AT.DASHBOARD_S3_KEY,
            Body=json.dumps(payload, indent=2).encode("utf-8"),
            ContentType="application/json",
            CacheControl="no-cache",
        )
        print(f"Uploaded s3://{AT.DASHBOARD_S3_BUCKET}/{AT.DASHBOARD_S3_KEY}")
        print("WARNING: restart or running trader overwrites with watchlist-only activity_log.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
