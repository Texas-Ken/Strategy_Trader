"""
===============================================================
Module: trade_logger
Version: 1.5.0
Date: 2026-05-23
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
    1.5.0 - LOG-001: order_events table + log_order_event() / record_alpaca_orders()
            for bracket replace/cancel/fill chains (append-only; not on dashboard).

    1.4.1 - get_framework_realized_pl_today(): INTERNAL AUDIT ONLY — closes vs
            buy entry; never publish to data.json or dashboard Trades P/L.

    1.4.0 - signals rows: bar_end_utc, bar_end_et (completed 5m bar), vwap,
            below_vwap for replay/audit. log_signal() accepts optional bar_ts
            (pandas.Timestamp or datetime) plus vwap/below_vwap. Auto-migrate.

    1.3.1 - Display cutoff: set_display_cutoff_utc() filters get_recent_activity
            and get_summary to rows on/after formal test start (matches RESET).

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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from config_loader import get_logger

# Module version — logged at trader startup so a stale file is
# immediately visible in the banner. Update when this file changes.
__version__ = "1.4.1"

logger = get_logger("trade_logger")

# Rows before this UTC timestamp are omitted from get_recent_activity / get_summary.
_display_cutoff_utc: str | None = None


def et_timestamp_to_utc_display(et_timestamp: str) -> str:
    """ET 'YYYY-MM-DDTHH:MM:SS' → UTC 'YYYY-MM-DD HH:MM:SS' (EDT, UTC+4)."""
    et_dt = datetime.strptime(et_timestamp, "%Y-%m-%dT%H:%M:%S")
    utc_dt = et_dt + timedelta(hours=4)
    return utc_dt.strftime("%Y-%m-%d %H:%M:%S")


def set_display_cutoff_et(et_timestamp: str) -> None:
    """Only show trade-log / summary rows at or after this ET instant."""
    global _display_cutoff_utc
    _display_cutoff_utc = et_timestamp_to_utc_display(et_timestamp)
    logger.info(f"trade_logger: display cutoff UTC >= {_display_cutoff_utc}")


def _after_display_cutoff(timestamp_utc: str) -> bool:
    if not _display_cutoff_utc:
        return True
    return (timestamp_utc or "") >= _display_cutoff_utc


def format_bar_audit_times(bar_ts: Any) -> tuple[str, str]:
    """
    Format the completed-bar index time for signals.csv / trades.db.

    Returns (bar_end_utc, bar_end_et), e.g.
    ('2026-05-20 14:35:00 UTC', '2026-05-20 10:35:00 ET').
    Naive timestamps are interpreted as UTC (matches typical bar indexes).
    """
    if bar_ts is None:
        return "", ""
    dt: datetime | None = None
    try:
        if hasattr(bar_ts, "to_pydatetime"):
            dt = bar_ts.to_pydatetime()
        elif isinstance(bar_ts, datetime):
            dt = bar_ts
    except Exception:
        return "", ""
    if dt is None:
        return "", ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc = dt.astimezone(timezone.utc)
    et = dt.astimezone(ZoneInfo("America/New_York"))
    return (
        utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
        et.strftime("%Y-%m-%d %H:%M:%S ET"),
    )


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

ORDER_EVENT_COLS = [
    "timestamp_utc",
    "symbol",
    "side",
    "order_type",
    "qty",
    "filled_qty",
    "limit_price",
    "stop_price",
    "avg_fill_price",
    "status",
    "order_id",
    "parent_order_id",
    "event_source",
    "notes",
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
    "bar_end_utc",     # v1.4.0 — last completed 5m bar (signal basis)
    "bar_end_et",
    "vwap",
    "below_vwap",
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
                status        TEXT,
                bar_end_utc   TEXT,
                bar_end_et    TEXT,
                vwap          REAL,
                below_vwap    INTEGER
            )
        """)
        _ensure_column(conn, "signals", "status", "TEXT")
        _ensure_column(conn, "signals", "bar_end_utc", "TEXT")
        _ensure_column(conn, "signals", "bar_end_et", "TEXT")
        _ensure_column(conn, "signals", "vwap", "REAL")
        _ensure_column(conn, "signals", "below_vwap", "INTEGER")

        # order_events — LOG-001 append-only lifecycle (not published to dashboard)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS order_events (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc   TEXT    NOT NULL,
                symbol          TEXT    NOT NULL,
                side            TEXT,
                order_type      TEXT,
                qty             REAL,
                filled_qty      REAL,
                limit_price     REAL,
                stop_price      REAL,
                avg_fill_price  REAL,
                status          TEXT    NOT NULL,
                order_id        TEXT,
                parent_order_id TEXT,
                event_source    TEXT    NOT NULL,
                notes           TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_order_events_oid_status
            ON order_events (order_id, status)
        """)

        conn.commit()
    logger.info(f"Trade log DB ready: {DB_PATH}")


# Dedup: one row per (order_id, status) per process (Alpaca poll may repeat).
_ORDER_EVENT_SEEN: set[tuple[str, str]] = set()


def _order_events_csv_path() -> Path:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_dir = _LOG_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"orders_{day}.csv"


def _normalize_order_status(status: str) -> str:
    return (status or "").strip().lower() or "unknown"


def log_order_event(
    *,
    symbol: str,
    status: str,
    event_source: str,
    side: str = "",
    order_type: str = "",
    qty: float | None = None,
    filled_qty: float | None = None,
    limit_price: float | None = None,
    stop_price: float | None = None,
    avg_fill_price: float | None = None,
    order_id: str | None = None,
    parent_order_id: str | None = None,
    notes: str | None = None,
    timestamp_utc: str | None = None,
) -> bool:
    """
    Append one order lifecycle row (LOG-001). Never raises — failures are logged only.
    Returns True if a new row was written.
    """
    oid = (order_id or "").strip()
    st = _normalize_order_status(status)
    if oid:
        key = (oid, st)
        if key in _ORDER_EVENT_SEEN:
            return False
        _ORDER_EVENT_SEEN.add(key)

    ts = timestamp_utc or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "timestamp_utc":   ts,
        "symbol":          (symbol or "").upper(),
        "side":            (side or "").lower(),
        "order_type":      (order_type or "").lower(),
        "qty":             qty if qty is not None else "",
        "filled_qty":      filled_qty if filled_qty is not None else "",
        "limit_price":     limit_price if limit_price is not None else "",
        "stop_price":      stop_price if stop_price is not None else "",
        "avg_fill_price":  avg_fill_price if avg_fill_price is not None else "",
        "status":          st,
        "order_id":        oid,
        "parent_order_id": (parent_order_id or "").strip(),
        "event_source":    event_source,
        "notes":           notes or "",
    }

    try:
        _append_csv(_order_events_csv_path(), ORDER_EVENT_COLS, row)
        with _get_conn() as conn:
            conn.execute(
                f"INSERT INTO order_events ({','.join(ORDER_EVENT_COLS)}) "
                f"VALUES ({','.join(['?']*len(ORDER_EVENT_COLS))})",
                [row[c] if row[c] != "" else None for c in ORDER_EVENT_COLS],
            )
            conn.commit()
        return True
    except Exception as exc:
        logger.error(f"trade_logger: log_order_event failed: {exc}")
        return False


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def log_order_event_from_alpaca(order: Any, event_source: str, notes: str | None = None) -> bool:
    """Build a LOG-001 row from an Alpaca order object."""
    if order is None:
        return False
    symbol = str(getattr(order, "symbol", "") or "")
    side = str(getattr(order, "side", "") or "")
    order_type = str(getattr(order, "type", "") or getattr(order, "order_type", "") or "")
    qty = _float_or_none(getattr(order, "qty", None))
    filled_qty = _float_or_none(getattr(order, "filled_qty", None))
    limit_price = _float_or_none(getattr(order, "limit_price", None))
    stop_price = _float_or_none(
        getattr(order, "stop_price", None) or getattr(order, "stop_limit_price", None)
    )
    avg_fill = _float_or_none(getattr(order, "filled_avg_price", None))
    status = str(getattr(order, "status", "") or "unknown")
    oid = str(getattr(order, "id", "") or "")
    parent = str(getattr(order, "parent_order_id", "") or "")

    return log_order_event(
        symbol=symbol,
        status=status,
        event_source=event_source,
        side=side,
        order_type=order_type,
        qty=qty,
        filled_qty=filled_qty,
        limit_price=limit_price,
        stop_price=stop_price,
        avg_fill_price=avg_fill,
        order_id=oid,
        parent_order_id=parent,
        notes=notes,
    )


def record_alpaca_orders(orders: Any, event_source: str) -> int:
    """Log each Alpaca order once per (order_id, status). Returns rows written."""
    n = 0
    for order in orders or []:
        if log_order_event_from_alpaca(order, event_source):
            n += 1
    return n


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
        log_order_event(
            symbol=symbol,
            status=status,
            event_source="bracket_submit",
            side=side,
            order_type="market",
            qty=float(qty),
            limit_price=round(take_profit, 4),
            stop_price=round(stop_loss, 4),
            avg_fill_price=round(entry_price, 4),
            order_id=order_id,
            notes=f"bracket SL={stop_loss} TP={take_profit}",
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
    *,
    bar_ts: Any = None,
    vwap: Optional[float] = None,
    below_vwap: Optional[bool] = None,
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

    v1.4.0 optional audit fields (replay / stale-bar checks):
      bar_ts     : pandas.Timestamp or datetime for last completed bar index
      vwap       : session VWAP on that bar (optional)
      below_vwap : short filter flag (optional)
    """
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    bar_u, bar_e = format_bar_audit_times(bar_ts)
    vwap_cell = round(vwap, 4) if vwap is not None else ""
    bw_cell: int | str = ""
    if below_vwap is True:
        bw_cell = 1
    elif below_vwap is False:
        bw_cell = 0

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
        "bar_end_utc":   bar_u,
        "bar_end_et":    bar_e,
        "vwap":          vwap_cell,
        "below_vwap":    bw_cell,
    }

    try:
        _append_csv(SIGNALS_CSV, SIGNAL_COLS, row)
        sql_vals: list[Any] = []
        for c in SIGNAL_COLS:
            v = row[c]
            if c in ("bar_end_utc", "bar_end_et", "vwap", "below_vwap") and v == "":
                sql_vals.append(None)
            else:
                sql_vals.append(v)
        with _get_conn() as conn:
            conn.execute(
                f"INSERT INTO signals ({','.join(SIGNAL_COLS)}) "
                f"VALUES ({','.join(['?']*len(SIGNAL_COLS))})",
                sql_vals,
            )
            conn.commit()
    except Exception as exc:
        logger.error(f"trade_logger: failed to log signal: {exc}")


# ===============================================================
# v1.2.0 — STATUS RECONCILIATION HELPERS
# ===============================================================

def update_order_status(
    order_id: str,
    new_status: str,
    symbol: str = "",
) -> None:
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
        log_order_event(
            symbol=symbol,
            status=new_status,
            event_source="reconcile",
            order_id=order_id,
            notes="orders table status update",
        )
    except Exception as exc:
        logger.error(f"trade_logger: update_order_status failed: {exc}")


def get_order_events(
    symbol: str | None = None,
    limit: int = 500,
) -> List[Dict]:
    """Query order_events newest first (forensics / LOG-001)."""
    try:
        with _get_conn() as conn:
            if symbol:
                rows = conn.execute(
                    "SELECT * FROM order_events WHERE symbol = ? "
                    "ORDER BY id DESC LIMIT ?",
                    (symbol.upper(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM order_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        logger.error(f"trade_logger: get_order_events failed: {exc}")
        return []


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
# ===============================================================
# FRAMEWORK SESSION P&L (dashboard Trades line)
# ===============================================================

def _avg_filled_buy_entry_before(
    conn: sqlite3.Connection, symbol: str, before_utc: str,
) -> float | None:
    """Volume-weighted avg entry from FILLED buy orders before a close."""
    rows = conn.execute(
        "SELECT qty, entry_price FROM orders "
        "WHERE symbol = ? AND lower(side) = 'buy' AND timestamp_utc < ? "
        "AND upper(COALESCE(status, '')) = 'FILLED' "
        "ORDER BY timestamp_utc",
        (symbol, before_utc),
    ).fetchall()
    if not rows:
        return None
    total_qty = 0.0
    total_cost = 0.0
    for r in rows:
        q = float(r["qty"] or 0)
        p = float(r["entry_price"] or 0)
        if q <= 0 or p <= 0:
            continue
        total_qty += q
        total_cost += q * p
    if total_qty <= 0:
        return None
    return total_cost / total_qty


def get_symbols_unwind_closed_today_et() -> set[str]:
    """Symbols closed via operator unwind today (ET date). No stop-out block."""
    today = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=-4))
    ).strftime("%Y-%m-%d")
    cutoff = f"{today} 04:00:00"
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT DISTINCT symbol FROM closes "
                "WHERE reason = 'CLOSED_UNWIND' AND timestamp_utc >= ?",
                (cutoff,),
            ).fetchall()
        return {str(r[0]) for r in rows if r[0]}
    except Exception as exc:
        logger.error(f"trade_logger: get_symbols_unwind_closed_today_et: {exc}")
        return set()


def get_framework_realized_pl_today(
    allowed_symbols: List[str] | None = None,
) -> float:
    """
    INTERNAL AUDIT ONLY — not broker truth.

    Closes.csv exit vs avg FILLED buy from orders. Do not wire to data.json,
    dashboard Trades, or operator-facing P/L. Session P/L = Alpaca FILL sum
    (activity_log / get_realized_pl_today in Alpaca_Trader.py).
    """
    allowed = set(allowed_symbols or [])
    total = 0.0
    try:
        with _get_conn() as conn:
            close_rows = conn.execute(
                "SELECT timestamp_utc, symbol, qty, exit_price FROM closes "
                "ORDER BY id",
            ).fetchall()
            for r in close_rows:
                d = dict(r)
                if not _after_display_cutoff(d.get("timestamp_utc", "")):
                    continue
                sym = d.get("symbol") or ""
                if allowed and sym not in allowed:
                    continue
                qty = float(d.get("qty") or 0)
                exit_p = float(d.get("exit_price") or 0)
                if qty <= 0 or exit_p <= 0:
                    continue
                entry = _avg_filled_buy_entry_before(
                    conn, sym, d["timestamp_utc"],
                )
                if entry is None:
                    continue
                total += (exit_p - entry) * qty
    except Exception as exc:
        logger.error(f"trade_logger: get_framework_realized_pl_today failed: {exc}")
        return 0.0
    return round(total, 2)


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
                "rsi, status, bar_end_utc, bar_end_et, vwap, below_vwap "
                "FROM signals ORDER BY id DESC LIMIT ?", (pool,)
            ).fetchall()
    except Exception as exc:
        logger.error(f"trade_logger: get_recent_activity failed: {exc}")
        return []

    merged: List[Dict] = []

    def _skip(ts: str) -> bool:
        return not _after_display_cutoff(ts)

    for r in order_rows:
        d = dict(r)
        if _skip(d.get("timestamp_utc", "")):
            continue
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
        if _skip(d.get("timestamp_utc", "")):
            continue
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
        if _skip(d.get("timestamp_utc", "")):
            continue
        ef = d.get("ema_fast")
        es = d.get("ema_slow")
        ri = d.get("rsi")
        if ef is not None and es is not None and ri is not None:
            detail = f"EMA20={ef:.4f} EMA50={es:.4f} RSI={ri:.1f}"
        else:
            detail = "(insufficient bars)"
        beu = d.get("bar_end_utc") or ""
        bee = d.get("bar_end_et") or ""
        if beu or bee:
            detail += f" | bar {bee or beu}"
        vw = d.get("vwap")
        if vw is not None:
            detail += f" | VWAP={float(vw):.4f}"
        bvw = d.get("below_vwap")
        if bvw is not None:
            detail += f" | below_vwap={bool(bvw)}"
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

        if _display_cutoff_utc:
            orders = [o for o in orders if _after_display_cutoff(o["timestamp_utc"])]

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
