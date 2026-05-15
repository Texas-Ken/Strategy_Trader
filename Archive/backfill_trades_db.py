"""
===============================================================
ONE-TIME BACKFILL SCRIPT — trades.db reset and re-seed
Date:    2026-05-15
Author:  Ken + Claude AI

Purpose
-------
Wipe trades.db and re-seed it with the 9 Alpaca fills from
May 14, 2026 12:58:09 PM ET onward (the v2.11.x reset point).

trades.db will match Alpaca's fill list 1:1 — every child fill
gets its own row. 4 buy fills → 4 orders rows, 6 sell fills →
6 closes rows. 10 rows total.

No backup. Existing trades.db is garbage and gets wiped.

Run
---
1. Stop Alpaca_Trader.py.
2. Drop this file into the Strategy_Trader folder.
3. python backfill_trades_db.py
4. Read the verification output.
5. Restart Alpaca_Trader.py.

Does not touch
--------------
Alpaca_Trader.py, trade_logger.py. Uses log_order / log_close
from trade_logger v1.2.0.
===============================================================
"""

import sqlite3
import sys

from trade_logger import init_db, log_order, log_close, DB_PATH


# ===============================================================
# THE 9 ALPACA FILLS — source of truth
# ===============================================================
# Matched 1:1 to Alpaca's fill list. Each child fill = one row.
# Timestamps in UTC (ET + 4 hours for EDT).
#
# Math:
#   Buys:  4×46.26 + 17×8.41 + 6×8.41 = 185.04 + 142.97 + 50.46 = 378.47
#   Sells: 4×46.06 + 7×8.51 + 16×8.51 = 184.24 + 59.57 + 136.16 = 379.97
#   Net:   +1.50  ✅

ORDERS_TO_INSERT = [
    {
        "symbol":      "BKU",
        "side":        "buy",
        "qty":         4,
        "entry_price": 46.26,
        "stop_loss":   45.33,
        "take_profit": 48.11,
        "equity":      99873.59,
        "timestamp_utc": "2026-05-14 16:58:09",  # 12:58:09 PM ET
    },
    {
        "symbol":      "SOUN",
        "side":        "buy",
        "qty":         17,
        "entry_price": 8.41,    # 142.97 / 17 = 8.4100
        "stop_loss":   8.24,
        "take_profit": 8.74,
        "equity":      99873.11,
        "timestamp_utc": "2026-05-14 17:14:22",  # 1:14:22 PM ET
    },
    {
        "symbol":      "SOUN",
        "side":        "buy",
        "qty":         6,
        "entry_price": 8.41,    # 50.46 / 6 = 8.4100
        "stop_loss":   8.24,
        "take_profit": 8.74,
        "equity":      99873.11,
        "timestamp_utc": "2026-05-14 17:14:23",  # 1:14:23 PM ET
    },
]

CLOSES_TO_INSERT = [
    {
        "symbol":     "BKU",
        "qty":        1,
        "exit_price": 46.06,
        "equity":     99873.59,
        "reason":     "CLOSED_SIGNAL",
        "timestamp_utc": "2026-05-14 18:27:31",  # 2:27:31 PM ET
    },
    {
        "symbol":     "BKU",
        "qty":        1,
        "exit_price": 46.06,
        "equity":     99873.59,
        "reason":     "CLOSED_SIGNAL",
        "timestamp_utc": "2026-05-14 18:27:32",  # 2:27:32 PM ET
    },
    {
        "symbol":     "BKU",
        "qty":        1,
        "exit_price": 46.06,
        "equity":     99873.59,
        "reason":     "CLOSED_SIGNAL",
        "timestamp_utc": "2026-05-14 18:27:33",  # 2:27:33 PM ET
    },
    {
        "symbol":     "BKU",
        "qty":        1,
        "exit_price": 46.06,
        "equity":     99873.59,
        "reason":     "CLOSED_SIGNAL",
        "timestamp_utc": "2026-05-14 18:27:33",  # 2:27:33 PM ET (second fill same second)
    },
    {
        "symbol":     "SOUN",
        "qty":        7,
        "exit_price": 8.51,     # 59.57 / 7 = 8.5100
        "equity":     99875.07,
        "reason":     "CLOSED_SIGNAL",
        "timestamp_utc": "2026-05-14 18:58:49",  # 2:58:49 PM ET
    },
    {
        "symbol":     "SOUN",
        "qty":        16,
        "exit_price": 8.51,     # 136.16 / 16 = 8.5100
        "equity":     99875.07,
        "reason":     "CLOSED_SIGNAL",
        "timestamp_utc": "2026-05-14 18:58:50",  # 2:58:50 PM ET
    },
]


# ===============================================================
# STEPS
# ===============================================================

def step_wipe() -> None:
    """Delete trades.db. No backup — existing data is garbage."""
    if DB_PATH.exists():
        DB_PATH.unlink()
        print(f"  Deleted: {DB_PATH}")
    else:
        print(f"  Nothing to wipe (no existing trades.db).")


def step_init() -> None:
    """Recreate tables via trade_logger.init_db() — uses real schema."""
    init_db()
    print(f"  Schema rebuilt via trade_logger.init_db().")


def step_insert_orders() -> None:
    """Insert the 4 buy child fills via log_order()."""
    for o in ORDERS_TO_INSERT:
        log_order(
            symbol      = o["symbol"],
            side        = o["side"],
            qty         = o["qty"],
            entry_price = o["entry_price"],
            stop_loss   = o["stop_loss"],
            take_profit = o["take_profit"],
            equity      = o["equity"],
            order_id    = None,
            status      = "FILLED",
        )
    _override_order_timestamps()
    print(f"  Inserted {len(ORDERS_TO_INSERT)} buy fills into 'orders'.")


def step_insert_closes() -> None:
    """Insert the 6 sell child fills via log_close()."""
    for c in CLOSES_TO_INSERT:
        log_close(
            symbol     = c["symbol"],
            qty        = c["qty"],
            exit_price = c["exit_price"],
            equity     = c["equity"],
            reason     = c["reason"],
        )
    _override_close_timestamps()
    print(f"  Inserted {len(CLOSES_TO_INSERT)} sell fills into 'closes'.")


def _override_order_timestamps() -> None:
    """
    Replace log_order's now() timestamps with the real Alpaca fill times.

    Match by rowid (insert order) so duplicate symbol/qty rows
    (e.g. the two SOUN buy fills) don't collide.
    """
    conn = sqlite3.connect(str(DB_PATH))
    rows = conn.execute("SELECT id FROM orders ORDER BY id").fetchall()
    if len(rows) != len(ORDERS_TO_INSERT):
        conn.close()
        raise RuntimeError(
            f"Row count mismatch: expected {len(ORDERS_TO_INSERT)}, found {len(rows)}"
        )
    for (row_id,), o in zip(rows, ORDERS_TO_INSERT):
        conn.execute(
            "UPDATE orders SET timestamp_utc = ? WHERE id = ?",
            (o["timestamp_utc"], row_id),
        )
    conn.commit()
    conn.close()


def _override_close_timestamps() -> None:
    """Same as _override_order_timestamps, for closes."""
    conn = sqlite3.connect(str(DB_PATH))
    rows = conn.execute("SELECT id FROM closes ORDER BY id").fetchall()
    if len(rows) != len(CLOSES_TO_INSERT):
        conn.close()
        raise RuntimeError(
            f"Row count mismatch: expected {len(CLOSES_TO_INSERT)}, found {len(rows)}"
        )
    for (row_id,), c in zip(rows, CLOSES_TO_INSERT):
        conn.execute(
            "UPDATE closes SET timestamp_utc = ? WHERE id = ?",
            (c["timestamp_utc"], row_id),
        )
    conn.commit()
    conn.close()


def step_verify() -> bool:
    """Read back, sum buys and sells, confirm net == +$1.50."""
    ok = True
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    orders = conn.execute("SELECT * FROM orders ORDER BY id").fetchall()
    print(f"\n  ORDERS ({len(orders)} rows):")
    buy_total = 0.0
    for r in orders:
        cost = r["qty"] * r["entry_price"]
        buy_total += cost
        print(f"    {r['timestamp_utc']}  BUY  {r['qty']:3d}x {r['symbol']:5s} "
              f"@ ${r['entry_price']:.4f}  cost=${cost:.2f}  status={r['status']}")
    print(f"    {'─' * 64}")
    print(f"    BUY TOTAL COST: ${buy_total:.2f}")

    if len(orders) != len(ORDERS_TO_INSERT):
        print(f"  ✗ Expected {len(ORDERS_TO_INSERT)} orders, got {len(orders)}.")
        ok = False

    closes = conn.execute("SELECT * FROM closes ORDER BY id").fetchall()
    print(f"\n  CLOSES ({len(closes)} rows):")
    sell_total = 0.0
    for r in closes:
        proceeds = r["qty"] * r["exit_price"]
        sell_total += proceeds
        print(f"    {r['timestamp_utc']}  SELL {r['qty']:3d}x {r['symbol']:5s} "
              f"@ ${r['exit_price']:.4f}  proceeds=${proceeds:.2f}  reason={r['reason']}")
    print(f"    {'─' * 64}")
    print(f"    SELL TOTAL PROCEEDS: ${sell_total:.2f}")

    if len(closes) != len(CLOSES_TO_INSERT):
        print(f"  ✗ Expected {len(CLOSES_TO_INSERT)} closes, got {len(closes)}.")
        ok = False

    sig_count = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    print(f"\n  SIGNALS: {sig_count} rows (expected 0).")

    net = sell_total - buy_total
    print(f"\n  REALIZED NET:  ${net:+.2f}  (Alpaca truth: +$1.50)")
    if abs(net - 1.50) > 0.05:
        print(f"  ✗ Net ${net:.2f} != $1.50 (tolerance $0.05).")
        ok = False
    else:
        print(f"  ✓ Net matches Alpaca within tolerance.")

    conn.close()
    return ok


# ===============================================================
# MAIN
# ===============================================================

def main() -> int:
    print("=" * 64)
    print("  trades.db one-time backfill (Alpaca-exact, no backup)")
    print("=" * 64)
    print(f"  DB path: {DB_PATH}")
    print()

    print("STEP 1 — Wipe trades.db")
    step_wipe()
    print()

    print("STEP 2 — Re-init schema via trade_logger.init_db()")
    step_init()
    print()

    print("STEP 3 — Insert 4 buy fills")
    step_insert_orders()
    print()

    print("STEP 4 — Insert 6 sell fills")
    step_insert_closes()
    print()

    print("STEP 5 — Verify")
    ok = step_verify()
    print()

    print("=" * 64)
    if ok:
        print("  ✓ BACKFILL COMPLETE — trades.db matches Alpaca")
        print("=" * 64)
        return 0
    else:
        print("  ✗ VERIFICATION FAILED")
        print("=" * 64)
        return 1


if __name__ == "__main__":
    sys.exit(main())
