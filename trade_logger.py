"""
===============================================================
Module: trade_logger
Version: 1.3.0
Date: 2026-05-15
Author: Ken and Claude AI
Description:
    Persistent trade and signal logger for the trading system.
    Writes every order, close, and signal to both:
      - orders.csv   / closes.csv / signals.csv (human-readable)
      - trades.db    (SQLite, queryable)

    Three tables / CSV files:
      orders   — every BUY/SELL bracket entry submitted
      closes   — every position close (signal-flip, flatten, audit, unwind)
      signals  — every compute_signal() result + outcome

    v1.2.0 adds (for Alpaca_Trader v2.11.7):
      - orders.status      : SUBMITTED → FILLED / PARTIAL / CANCELLED /
                             REJECTED / EXPIRED  (reconciled each loop)
      - orders.order_id    : Alpaca order ID, used for status polling
      - signals.status     : HOLD / ENTERED / EXITED / BLOCKED_LOCKOUT /
                             BLOCKED_CAP / SKIPPED_FLAT /
                             SKIPPED_ALREADY_LONG
      - closes.reason now uses standardized terminal-state strings:
                             CLOSED_SIGNAL / CLOSED_FLATTEN /
                             CLOSED_AUDIT / CLOSED_MANUAL / CLOSED_UNWIND
      - update_order_status()  : update a row by order_id (used by
                                 Alpaca_Trader.reconcile_pending_orders)
      - get_pending_orders()   : return rows with status in
                                 (SUBMITTED, PARTIAL) for reconciliation
      - get_recent_activity()  : return last N rows across all three
                                 tables, merged + sorted, for the
                                 dashboard activity log.

    Auto-migration: init_db() detects pre-v1.2.0 schemas (missing
    columns) and ALTER TABLEs them in place. Existing data is preserved.

Changelog:
    1.3.0 - get_recent_activity() now publishes qty, price, and amount
            as separate fields on each activity_log row, instead of
            packing them into the 'detail' string. Dashboard v1.9.10+
            renders these as proper columns. The 'detail' field is
            preserved for backward compatibility and is the only field
            populated for HOLD signal rows (which have no qty/price).

            Schema (per row in get_recent_activity() result):
              timestamp_utc : "YYYY-MM-DD HH:MM:SS"
              symbol        : "BKU"
              event         : "ORDER" | "CLOSE" | "BUY" | "SELL" | "HOLD"
              status        : "FILLED" / "CLOSED_SIGNAL" / "HOLD" / ...
              qty           : int | None  (None for HOLD/signal rows)
              price         : float | None  (entry_price or exit_price)
              amount        : float | None  (signed: − for buy, + for sell)
              detail        : str  (kept for HOLD rows + back-compat)

            Sign convention on 'amount':
              ORDER buy  → amount = −qty × entry_price  (cost)
              ORDER sell → amount = +qty × entry_price  (proceeds)
              CLOSE      → amount = +qty × exit_price   (proceeds)
              Signal     → amount = None

            With this convention, summing the 'amount' column on
            ORDER+CLOSE rows yields net realized P&L (matches Alpaca's
            activities endpoint convention).

            No schema changes to trades.db. No new columns added to
            any table. Only the in-memory dict returned by
            get_recent_activity() gains fields. All existing log_*
            functions, init_db(), and other queries unchanged.

    1.2.0 - v2.11.7 support: status + order_id columns, status update,
            pending-orders query, unified activity-log query.
            Auto-migration for pre-v1.2.0 databases.
    1.1.0 - Doc pass.
    1.0.0 - Initial release.
===============================================================
"""

import csv
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config_loader import get_logger

# Module version — logged at trader startup so a stale file is
# immediately visible in the banner. Update when this file changes.
__version__ = "1.3.0"

logger = get_logger("trade_logger")

# ===============================================================
# PATHS
# ===============================================================
_LOG_DIR = Path(
    os.getenv("TRADING_LOG_DIR", str(Path(__file__).resolve().parent))
)
ORDERS_CSV  = _LOG_DIR / "orders.csv"
CLOSES_CSV  = _LOG_DIR / "closes.csv"
SIGNALS_CSV = _LOG_DIR / "signals.csv"
DB_PATH     = _LOG_DIR / "trades.db"

# ===============================================================
# COLUMN DEFINITIONS
# ===============================================================
ORDER_COLS = [
    "timestamp_utc",
    "symbol",
    "side",            # buy / sell
    "qty",
    "entry_price",
    "stop_loss",
    "take_profit",
    "risk_amt",
    "reward_amt",
    "equity_at_order",
    "order_value",
    "order_id",        # v1.2.0 — Alpaca order ID
    "status",          # v1.2.0 — SUBMITTED / FILLED / ...
]

CLOSE_COLS = [
    "timestamp_utc",
    "symbol",
    "qty",
    "exit_price",
    "equity",
    "reason",          # CLOSED_SIGNAL / FLATTEN / AUDIT / MANUAL / UNWIND
]

SIGNAL_COLS = [
    "timestamp_utc",
    "symbol",
    "signal",          # BUY / SELL / HOLD
    "ema_fast",
    "ema_slow",
    "rsi",
    "position_qty",
    "equity",
    "status",          # v1.2.0 — HOLD / ENTERED / EXITED / BLOCKED_*
]

# ===============================================================
# DATABASE SETUP + AUTO-MIGRATION
# ===============================================================

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> List[str]:
    """Return list of column names for a table."""
    cur = conn.execute(f"PRAGMA table_info({table})")
    return [row[1] for row in cur.fetchall()]


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, decl: str) -> None:
    """Add a column to an existing table if it doesn't already exist."""
    existing = _table_columns(conn, table)
    if col not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        logger.info(f"trade_logger: migrated {table} — added column '{col}'")


def init_db() -> None:
    """
    Create tables if not present; auto-migrate pre-v1.2.0 schemas.

    Creates fresh: orders, closes, signals.
    Migrates existing orders: adds order_id, status columns.
    Migrates existing signals: adds status column.
    """
    with _get_conn() as conn:
        # orders
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc   TEXT    NOT NULL,
                symbol          TEXT    NOT NULL,
                side            TEXT    NOT NULL,
                qty             INTEGER NOT NULL,
                entry_price     REAL    NOT NULL,
                stop_loss       REAL    NOT NULL,
                take_profit     REAL    NOT NULL,
                risk_amt        REAL    NOT NULL,
                reward_amt      REAL    NOT NULL,
                equity_at_order REAL    NOT NULL,
                order_value     REAL    NOT NULL,
                order_id        TEXT,
                status          TEXT
            )
        """)
        _ensure_column(conn, "orders", "order_id", "TEXT")
        _ensure_column(conn, "orders", "status",   "TEXT")

        # closes
        conn.execute("""
            CREATE TABLE IF NOT EXISTS closes (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc TEXT    NOT NULL,
                symbol        TEXT    NOT NULL,
                qty           INTEGER NOT NULL,
                exit_price    REAL    NOT NULL,
                equity        REAL    NOT NULL,
                reason        TEXT    NOT NULL
            )
        """)

        # signals
        conn.execute("""
            CREATE TABLE IF NOT EXISTS signals (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc TEXT   NOT NULL,
                symbol        TEXT   NOT NULL,
                signal        TEXT   NOT NULL,
                ema_fast      REAL,
                ema_slow      REAL,
                rsi           REAL,
                position_qty  REAL,
                equity        REAL,
                status        TEXT
            )
        """)
        _ensure_column(conn, "signals", "status", "TEXT")

        conn.commit()
    logger.info(f"Trade log DB ready: {DB_PATH}")


# ===============================================================
# CSV HELPERS
# ===============================================================

def _ensure_csv(path: Path, cols: List[str]) -> None:
    if not path.exists():
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=cols).writeheader()


def _append_csv(path: Path, cols: List[str], row: Dict[str, Any]) -> None:
    _ensure_csv(path, cols)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writerow({k: row.get(k, "") for k in cols})


# ===============================================================
# PUBLIC LOGGING FUNCTIONS
# ===============================================================

def log_order(
    symbol: str,
    side: str,
    qty: int,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    equity: float,
    order_id: Optional[str] = None,
    status: str = "SUBMITTED",
) -> None:
    """
    Record a submitted bracket order to both CSV and SQLite.

    v1.2.0
    ------
    order_id : returned by api.submit_order. Required for status polling
               via reconcile_pending_orders. Pass None for legacy calls.
    status   : SUBMITTED at submission. Updated by reconcile_pending_orders
               to FILLED / PARTIAL / CANCELLED / REJECTED / EXPIRED.
    """
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    if side == "buy":
        risk_amt   = round(entry_price - stop_loss,  4)
        reward_amt = round(take_profit - entry_price, 4)
    else:
        risk_amt   = round(stop_loss  - entry_price, 4)
        reward_amt = round(entry_price - take_profit, 4)

    row = {
        "timestamp_utc":   ts,
        "symbol":          symbol,
        "side":            side,
        "qty":             qty,
        "entry_price":     round(entry_price, 4),
        "stop_loss":       round(stop_loss,   4),
        "take_profit":     round(take_profit, 4),
        "risk_amt":        risk_amt,
        "reward_amt":      reward_amt,
        "equity_at_order": round(equity, 2),
        "order_value":     round(qty * entry_price, 2),
        "order_id":        order_id or "",
        "status":          status,
    }

    try:
        _append_csv(ORDERS_CSV, ORDER_COLS, row)
        with _get_conn() as conn:
            conn.execute(
                f"INSERT INTO orders ({','.join(ORDER_COLS)}) "
                f"VALUES ({','.join(['?']*len(ORDER_COLS))})",
                [row[c] for c in ORDER_COLS],
            )
            conn.commit()
        logger.info(
            f"Order logged | {side.upper()} {qty}x {symbol} @ {entry_price} "
            f"SL={stop_loss} TP={take_profit} status={status} id={order_id}"
        )
    except Exception as exc:
        logger.error(f"trade_logger: failed to log order: {exc}")


def log_close(
    symbol: str,
    qty: int,
    exit_price: float,
    equity: float,
    reason: str = "CLOSED_SIGNAL",
) -> None:
    """
    Record a position close. v1.2.0 standardized reason values:
      CLOSED_SIGNAL / CLOSED_FLATTEN / CLOSED_AUDIT /
      CLOSED_MANUAL / CLOSED_UNWIND
    """
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    row = {
        "timestamp_utc": ts,
        "symbol":        symbol,
        "qty":           qty,
        "exit_price":    round(exit_price, 4),
        "equity":        round(equity, 2),
        "reason":        reason,
    }

    try:
        _append_csv(CLOSES_CSV, CLOSE_COLS, row)
        with _get_conn() as conn:
            conn.execute(
                f"INSERT INTO closes ({','.join(CLOSE_COLS)}) "
                f"VALUES ({','.join(['?']*len(CLOSE_COLS))})",
                [row[c] for c in CLOSE_COLS],
            )
            conn.commit()
        logger.info(
            f"Close logged | {qty}x {symbol} @ {exit_price} reason={reason}"
        )
    except Exception as exc:
        logger.error(f"trade_logger: failed to log close: {exc}")


def log_signal(
    symbol: str,
    signal: str,
    ema_fast: Optional[float] = None,
    ema_slow: Optional[float] = None,
    rsi: Optional[float] = None,
    position_qty: float = 0.0,
    equity: float = 0.0,
    status: str = "HOLD",
) -> None:
    """
    Record a compute_signal() result + outcome status.

    v1.2.0 status values:
      HOLD                 - signal was HOLD, no action
      ENTERED              - signal was BUY, bracket submitted
      EXITED               - signal was SELL on long, close submitted
      BLOCKED_LOCKOUT      - signal was actionable but EOD lockout active
      BLOCKED_CAP          - signal was BUY but exposure cap reached
      SKIPPED_FLAT         - signal was SELL but position was flat
      SKIPPED_ALREADY_LONG - signal was BUY but position already long
    """
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    row = {
        "timestamp_utc": ts,
        "symbol":        symbol,
        "signal":        signal,
        "ema_fast":      round(ema_fast,    4) if ema_fast   is not None else "",
        "ema_slow":      round(ema_slow,    4) if ema_slow   is not None else "",
        "rsi":           round(rsi,         2) if rsi        is not None else "",
        "position_qty":  position_qty,
        "equity":        round(equity, 2),
        "status":        status,
    }

    try:
        _append_csv(SIGNALS_CSV, SIGNAL_COLS, row)
        with _get_conn() as conn:
            conn.execute(
                f"INSERT INTO signals ({','.join(SIGNAL_COLS)}) "
                f"VALUES ({','.join(['?']*len(SIGNAL_COLS))})",
                [row[c] for c in SIGNAL_COLS],
            )
            conn.commit()
    except Exception as exc:
        logger.error(f"trade_logger: failed to log signal: {exc}")


# ===============================================================
# v1.2.0 — STATUS RECONCILIATION HELPERS
# ===============================================================

def update_order_status(order_id: str, new_status: str) -> None:
    """
    Update an order row by order_id. Used by Alpaca_Trader's
    reconcile_pending_orders to resolve SUBMITTED → FILLED etc.
    """
    if not order_id:
        return
    try:
        with _get_conn() as conn:
            conn.execute(
                "UPDATE orders SET status = ? WHERE order_id = ?",
                (new_status, order_id),
            )
            conn.commit()
    except Exception as exc:
        logger.error(f"trade_logger: update_order_status failed: {exc}")


def get_pending_orders() -> List[Dict]:
    """
    Return order rows still in SUBMITTED or PARTIAL state.
    Returns empty list if no pending or DB unavailable.
    """
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT order_id, symbol, status FROM orders "
                "WHERE status IN ('SUBMITTED', 'PARTIAL') "
                "AND order_id IS NOT NULL AND order_id != ''"
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        logger.error(f"trade_logger: get_pending_orders failed: {exc}")
        return []


# ===============================================================
# v1.2.0 — UNIFIED ACTIVITY LOG FOR DASHBOARD
# ===============================================================

def get_recent_activity(limit: int = 50) -> List[Dict]:
    """
    Return last N rows across orders + closes + signals, merged and
    sorted by timestamp (newest first), formatted for the dashboard.

    Dashboard activity_log row shape (v1.3.0):
        {
          "timestamp_utc" : "2026-05-15 14:32:01",
          "symbol"        : "BKU",
          "event"         : "ORDER" | "CLOSE" | "BUY" | "SELL" | "HOLD",
          "status"        : "FILLED" / "CLOSED_SIGNAL" / "HOLD" / etc.
          "qty"           : 4 | None,
          "price"         : 46.26 | None,
          "amount"        : -185.04 | +136.16 | None,
          "detail"        : "..." (kept for HOLD rows + back-compat)
        }

    Sign convention on 'amount' so the column sums to net realized P&L:
        ORDER buy  → amount = -qty × entry_price  (cost)
        ORDER sell → amount = +qty × entry_price  (proceeds — for shorts)
        CLOSE      → amount = +qty × exit_price   (proceeds)
        Signal     → amount = None

    Pulls more rows from each table than 'limit' to ensure the
    timestamp-sorted merge is correct, then truncates.
    """
    pool = limit * 3   # over-fetch so the merge can't miss recent rows

    try:
        with _get_conn() as conn:
            order_rows = conn.execute(
                "SELECT timestamp_utc, symbol, side, qty, entry_price, "
                "stop_loss, take_profit, status, order_id "
                "FROM orders ORDER BY id DESC LIMIT ?", (pool,)
            ).fetchall()

            close_rows = conn.execute(
                "SELECT timestamp_utc, symbol, qty, exit_price, reason "
                "FROM closes ORDER BY id DESC LIMIT ?", (pool,)
            ).fetchall()

            signal_rows = conn.execute(
                "SELECT timestamp_utc, symbol, signal, ema_fast, ema_slow, "
                "rsi, status FROM signals ORDER BY id DESC LIMIT ?", (pool,)
            ).fetchall()
    except Exception as exc:
        logger.error(f"trade_logger: get_recent_activity failed: {exc}")
        return []

    merged: List[Dict] = []

    for r in order_rows:
        d = dict(r)
        side  = (d.get("side") or "").lower()
        qty   = int(d["qty"]) if d.get("qty") is not None else None
        price = float(d["entry_price"]) if d.get("entry_price") is not None else None
        # Signed amount: buys are money out (negative), sells are money in.
        amount = None
        if qty is not None and price is not None:
            gross = qty * price
            amount = -gross if side == "buy" else +gross
        detail = (
            f"{side.upper()} {qty}x @ ${price:.2f} | "
            f"SL=${d['stop_loss']:.2f} TP=${d['take_profit']:.2f}"
        ) if (qty is not None and price is not None) else "(missing data)"
        merged.append({
            "timestamp_utc": d["timestamp_utc"],
            "symbol":        d["symbol"],
            "event":         "ORDER",
            "status":        d.get("status") or "SUBMITTED",
            "qty":           qty,
            "price":         round(price, 4) if price is not None else None,
            "amount":        round(amount, 2) if amount is not None else None,
            "detail":        detail,
        })

    for r in close_rows:
        d = dict(r)
        qty   = int(d["qty"]) if d.get("qty") is not None else None
        price = float(d["exit_price"]) if d.get("exit_price") is not None else None
        # Closes are always money in (long-only system, sells close longs).
        amount = (qty * price) if (qty is not None and price is not None) else None
        detail = (f"CLOSE {qty}x @ ${price:.2f}"
                  if (qty is not None and price is not None) else "(missing data)")
        merged.append({
            "timestamp_utc": d["timestamp_utc"],
            "symbol":        d["symbol"],
            "event":         "CLOSE",
            "status":        d.get("reason") or "CLOSED_SIGNAL",
            "qty":           qty,
            "price":         round(price, 4) if price is not None else None,
            "amount":        round(amount, 2) if amount is not None else None,
            "detail":        detail,
        })

    for r in signal_rows:
        d = dict(r)
        ef = d.get("ema_fast")
        es = d.get("ema_slow")
        ri = d.get("rsi")
        if ef is not None and es is not None and ri is not None:
            detail = f"EMA20={ef:.4f} EMA50={es:.4f} RSI={ri:.1f}"
        else:
            detail = "(insufficient bars)"
        merged.append({
            "timestamp_utc": d["timestamp_utc"],
            "symbol":        d["symbol"],
            "event":         d["signal"],   # BUY / SELL / HOLD
            "status":        d.get("status") or "HOLD",
            "qty":           None,
            "price":         None,
            "amount":        None,
            "detail":        detail,
        })

    # Newest first
    merged.sort(key=lambda x: x["timestamp_utc"], reverse=True)
    return merged[:limit]


# ===============================================================
# SUMMARY / QUERY HELPERS
# ===============================================================

def get_summary() -> str:
    """Return a plain-text performance summary from the orders table."""
    try:
        with _get_conn() as conn:
            orders = conn.execute(
                "SELECT * FROM orders WHERE status = 'FILLED'"
            ).fetchall()

        if not orders:
            return "No filled orders logged yet."

        total   = len(orders)
        buys    = sum(1 for o in orders if o["side"] == "buy")
        sells   = sum(1 for o in orders if o["side"] == "sell")
        symbols = sorted(set(o["symbol"] for o in orders))
        avg_val = sum(o["order_value"] for o in orders) / total
        avg_risk= sum(o["risk_amt"]    for o in orders) / total
        avg_rwd = sum(o["reward_amt"]  for o in orders) / total

        lines = [
            "=" * 46,
            "  Trade Log Summary (FILLED orders only)",
            "=" * 46,
            f"  Total filled  : {total}",
            f"  Buys          : {buys}",
            f"  Sells         : {sells}",
            f"  Symbols       : {', '.join(symbols)}",
            f"  Avg order val : ${avg_val:,.2f}",
            f"  Avg risk/share: ${avg_risk:.4f}",
            f"  Avg reward/shr: ${avg_rwd:.4f}",
            f"  Implied R:R   : {avg_rwd/avg_risk:.2f} : 1" if avg_risk else "",
            "=" * 46,
        ]
        return "\n".join(l for l in lines if l)

    except Exception as exc:
        return f"Could not generate summary: {exc}"


def get_recent_signals(symbol: str = None, limit: int = 20) -> List[Dict]:
    """Return the most recent signal rows as a list of dicts."""
    try:
        with _get_conn() as conn:
            if symbol:
                rows = conn.execute(
                    "SELECT * FROM signals WHERE symbol=? "
                    "ORDER BY id DESC LIMIT ?", (symbol, limit)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        logger.error(f"trade_logger: get_recent_signals failed: {exc}")
        return []


def get_orders(symbol: str = None) -> List[Dict]:
    """Return all orders as a list of dicts, optionally filtered by symbol."""
    try:
        with _get_conn() as conn:
            if symbol:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE symbol=? ORDER BY id",
                    (symbol,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM orders ORDER BY id"
                ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        logger.error(f"trade_logger: get_orders failed: {exc}")
        return []
