"""
Paper dashboard account math (mirrors strategy_trader_dashboard.html v2.0.74+).

Single source for unit-test scenarios. Keep in sync with:
  paperSessionSnapshot(), paperRealizedPlFromActivity(), paperFrameworkOpening()
"""

from __future__ import annotations

from typing import Any

SYMBOLS = frozenset({"AIXI", "QUCY", "CODX", "SBLK", "MARA", "SOUN", "NIO", "SSII", "TMC"})
# May 20–21 formal-test regression fixtures (dashboard_account_tests).
FORMAL_TEST_SYMBOLS = frozenset({"CDXS", "BLZE", "MARA"})

# Formal-test day: Alpaca filled orders (ET May 21) — keep in sync with dashboard tests.
PAPER_FRAMEWORK_BASE = 1000.0
# Alpaca WQA paper equity (~$99k) must not drive dashboard opening/WB; live ~$1k is OK.
BROKER_SCALE_BALANCE_MIN = 5000.0

FORMAL_TEST_MAY21_ET = "2026-05-21"
FORMAL_TEST_MAY21_ACTIVITY: list[dict[str, Any]] = [
    {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 13, "price": 7.45,
     "amount": -96.85, "timestamp_utc": "2026-05-21T15:10:30Z"},
    {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 13, "price": 7.45,
     "amount": -96.85, "timestamp_utc": "2026-05-21T15:10:30Z"},
    {"symbol": "BLZE", "event": "SELL", "status": "FILLED", "qty": 26, "price": 7.48,
     "amount": 194.48, "timestamp_utc": "2026-05-21T15:52:02Z"},
    {"symbol": "CDXS", "event": "SELL_SHORT", "status": "FILLED", "qty": 79, "price": 2.50,
     "amount": 197.50, "timestamp_utc": "2026-05-21T16:45:29Z"},
    {"symbol": "BLZE", "event": "SELL_SHORT", "status": "FILLED", "qty": 15, "price": 7.38,
     "amount": 110.70, "timestamp_utc": "2026-05-21T17:00:58Z"},
    {"symbol": "BLZE", "event": "SELL_SHORT", "status": "FILLED", "qty": 11, "price": 7.38,
     "amount": 81.18, "timestamp_utc": "2026-05-21T17:00:58Z"},
    {"symbol": "BLZE", "event": "SELL_SHORT", "status": "FILLED", "qty": 1, "price": 7.38,
     "amount": 7.38, "timestamp_utc": "2026-05-21T17:00:59Z"},
    {"symbol": "CDXS", "event": "BUY", "status": "FILLED", "qty": 79, "price": 2.49,
     "amount": -196.71, "timestamp_utc": "2026-05-21T17:17:23Z"},
]
FORMAL_TEST_MAY21_BLZE_LONG_REALIZED = 0.78
FORMAL_TEST_MAY21_CDXS_SHORT_REALIZED = 0.79
FORMAL_TEST_MAY21_TOTAL_REALIZED = 1.57
FORMAL_TEST_MAY21_WRONG_CASH_FLOW_SUM = -195.93  # legacy dashboard bug (BUY/SELL amounts only)


def round_cents(v: float) -> float:
    return round(float(v) * 100) / 100


def activity_fill_dedupe_key(row: dict[str, Any]) -> str:
    return "|".join(
        [
            str(row.get("timestamp_utc") or ""),
            str(row.get("symbol") or ""),
            str(row.get("event") or "").upper(),
            str(row.get("status") or "").upper(),
            f"{float(row.get('qty') or 0):.4f}",
            f"{float(row.get('price') or 0):.4f}",
        ]
    )


def merge_activity_logs(
    feed_log: list[dict[str, Any]] | None,
    audit_log: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Append audit fills not in feed; feed wins on key collision (mirrors dashboard v2.0.120)."""
    feed_keys = {activity_fill_dedupe_key(e) for e in (feed_log or [])}
    out: list[dict[str, Any]] = list(feed_log or [])
    for e in audit_log or []:
        key = activity_fill_dedupe_key(e)
        if key in feed_keys:
            continue
        out.append(e)
    out.sort(key=lambda e: str(e.get("timestamp_utc") or ""))
    return out


def merge_paper_metrics(
    feed_pm: dict[str, Any] | None,
    audit_pm: dict[str, Any] | None,
) -> dict[str, Any]:
    feed = dict(feed_pm or {})
    audit = dict(audit_pm or {})
    seen: set[str] = set()
    trades: list[dict[str, Any]] = []

    def trade_key(t: dict[str, Any]) -> str:
        return "|".join(
            [
                str(t.get("symbol") or ""),
                str(t.get("exit_time_utc") or t.get("exit_time") or ""),
                f"{float(t.get('pnl') or 0):.4f}",
            ]
        )

    def add_trades(rows: list[dict[str, Any]] | None) -> None:
        for t in rows or []:
            key = trade_key(t)
            if key in seen:
                continue
            seen.add(key)
            trades.append(t)

    add_trades(feed.get("trades"))
    add_trades(audit.get("trades"))
    feed_r = float(feed.get("realized_pl") or 0)
    audit_r = float(audit.get("realized_pl") or 0)
    trade_sum = round_cents(sum(float(t.get("pnl") or 0) for t in trades)) if trades else 0.0
    realized_pl = round_cents(max(feed_r, audit_r, trade_sum))
    merged: dict[str, Any] = {**audit, **feed, "trades": trades, "realized_pl": realized_pl}
    if audit.get("metrics_start") and not feed.get("metrics_start"):
        merged["metrics_start"] = audit["metrics_start"]
    return merged


def apply_paper_framework_audit(
    data: dict[str, Any],
    audit: dict[str, Any],
) -> bool:
    """Merge audit into feed dict in-place; return True if anything changed."""
    feed_acct = str((data.get("account") or {}).get("account_number") or "").strip()
    audit_acct = str(audit.get("account_number") or "").strip()
    if feed_acct and audit_acct and feed_acct != audit_acct:
        return False
    if feed_acct and not audit_acct:
        return False
    changed = False
    feed_log = data.get("activity_log") or []
    audit_log = audit.get("activity_log") or []
    audit_filled = sum(
        1 for e in audit_log if str(e.get("status", "")).upper() == "FILLED"
    )
    if audit_filled:
        merged = merge_activity_logs(feed_log, audit_log)
        feed_filled = sum(
            1 for e in feed_log if str(e.get("status", "")).upper() == "FILLED"
        )
        if len(merged) != len(feed_log) or feed_filled < audit_filled:
            data["activity_log"] = merged
            changed = True

    audit_pm = audit.get("paper_metrics") or {}
    audit_trades = audit_pm.get("trades") or []
    audit_has = len(audit_trades) > 0 or abs(float(audit_pm.get("realized_pl") or 0)) > 0.005
    if audit_has:
        feed_pm = data.get("paper_metrics") or data.get("metrics") or {}
        merged_pm = merge_paper_metrics(feed_pm, audit_pm)
        feed_trades = len(feed_pm.get("trades") or [])
        if len(merged_pm.get("trades") or []) > feed_trades or abs(
            float(merged_pm.get("realized_pl") or 0) - float(feed_pm.get("realized_pl") or 0)
        ) > 0.005:
            data["paper_metrics"] = merged_pm
            changed = True
    return changed


def paper_has_framework_pl_sources(
    activity: list[dict[str, Any]] | None,
    metrics: dict[str, Any] | None,
    realized_since_reset: float,
) -> bool:
    filled = sum(1 for e in activity or [] if str(e.get("status", "")).upper() == "FILLED")
    if filled > 0 and abs(realized_since_reset) > 0.005:
        return True
    if (metrics or {}).get("trades"):
        return True
    m = paper_realized_from_metrics(metrics, None)
    return m is not None and abs(m) > 0.005


def paper_framework_base(account: dict[str, Any] | None) -> float:
    a = account or {}
    return float(a.get("simulated_equity") or a.get("risk_budget") or PAPER_FRAMEWORK_BASE)


def is_broker_scale_balance(value: float | None, account: dict[str, Any] | None) -> bool:
    """True when a feed balance is Alpaca WQA equity, not the $1k paper framework."""
    if value is None:
        return False
    v = float(value)
    base = paper_framework_base(account)
    return v > max(BROKER_SCALE_BALANCE_MIN, base * 3.0)


def paper_framework_opening(account: dict[str, Any] | None) -> float:
    a = account or {}
    for key in ("session_opening_working_balance", "opening_equity", "equity"):
        raw = a.get(key)
        if raw is not None:
            val = float(raw)
            if not is_broker_scale_balance(val, a):
                return round_cents(val)
    return round_cents(paper_framework_base(a))


def paper_framework_exposure_pct(
    deployed: float,
    working_balance: float,
    account: dict[str, Any] | None,
) -> float:
    cap = float((account or {}).get("exposure_cap") or 40.0)
    if working_balance <= 0:
        return 0.0
    return round(deployed / working_balance * 100, 2) if cap else 0.0


def paper_deployed_notional(positions: list[dict[str, Any]] | None) -> float:
    total = 0.0
    for p in positions or []:
        total += abs(float(p.get("market_value") or 0))
    return total


def paper_unrealized(account: dict[str, Any] | None, positions: list[dict[str, Any]] | None) -> float:
    """Sum open-position P/L when rows exist (matches Open P&L card)."""
    plist = positions or []
    if plist:
        return round_cents(sum(float(p.get("unrealized_pl") or 0) for p in plist))
    a = account or {}
    if a.get("unrealized_pl_today") is not None:
        return round_cents(float(a["unrealized_pl_today"]))
    return 0.0


def _norm_fill_side(event: str | None, side: str | None = None) -> str:
    raw = str(event or side or "").upper().replace(" ", "_")
    if raw in ("SELL_SHORT", "SHORT"):
        return "sell_short"
    if raw == "SELL":
        return "sell"
    if raw == "BUY":
        return "buy"
    return str(side or event or "").lower()


def _realized_pl_for_symbol(fills: list[dict[str, Any]]) -> float:
    """FIFO realized P/L for one symbol (long and short round-trips)."""
    pos_qty = 0.0
    avg_entry = 0.0
    realized = 0.0

    for fill in fills:
        side = _norm_fill_side(fill.get("event"), fill.get("side"))
        qty = float(fill.get("qty") or 0)
        price = float(fill.get("price") or 0)
        if qty <= 0 or price <= 0:
            continue

        remaining = qty

        if side == "buy":
            while remaining > 1e-9 and pos_qty < -1e-9:
                match = min(remaining, abs(pos_qty))
                realized += (avg_entry - price) * match
                pos_qty += match
                remaining -= match
                if abs(pos_qty) < 1e-9:
                    pos_qty = 0.0
                    avg_entry = 0.0
            if remaining > 1e-9:
                if pos_qty <= 1e-9:
                    avg_entry = price
                    pos_qty = remaining
                else:
                    avg_entry = (avg_entry * pos_qty + price * remaining) / (pos_qty + remaining)
                    pos_qty += remaining

        elif side in ("sell", "sell_short"):
            while remaining > 1e-9 and pos_qty > 1e-9:
                match = min(remaining, pos_qty)
                realized += (price - avg_entry) * match
                pos_qty -= match
                remaining -= match
                if pos_qty <= 1e-9:
                    pos_qty = 0.0
                    avg_entry = 0.0
            if remaining > 1e-9:
                if pos_qty >= -1e-9:
                    avg_entry = price
                    pos_qty = -remaining
                else:
                    short_abs = abs(pos_qty)
                    avg_entry = (avg_entry * short_abs + price * remaining) / (short_abs + remaining)
                    pos_qty -= remaining

    return realized


def paper_buying_power_opening(
    account: dict[str, Any] | None,
    activity: list[dict[str, Any]] | None,
    *,
    metrics: dict[str, Any] | None = None,
    session_et: str,
    symbols: frozenset[str] | None = None,
) -> float:
    """Session-start framework cash for BP ledger ($1k + realized before session_et)."""
    base = paper_framework_opening(account)
    allowed = symbols if symbols is not None else SYMBOLS
    pm = metrics or {}
    since_reset = paper_realized_pl_from_activity(activity, today_et=None, symbols=allowed)
    if abs(since_reset) < 0.005:
        m = paper_realized_from_metrics(pm, None)
        if m is not None:
            since_reset = m
    session_pl = paper_realized_pl_from_activity(activity, today_et=session_et, symbols=allowed)
    return round_cents(base + since_reset - session_pl)


def paper_realized_pl_from_activity(
    activity: list[dict[str, Any]] | None,
    *,
    today_et: str | None = None,
    symbols: frozenset[str] | None = None,
) -> float:
    """Realized P/L from FILLED legs (FIFO closed round-trips), not fill cash amounts."""
    allowed = symbols if symbols is not None else SYMBOLS
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for e in activity or []:
        if str(e.get("status", "")).upper() != "FILLED":
            continue
        if e.get("symbol") not in allowed:
            continue
        raw = e.get("timestamp_utc") or e.get("ts") or ""
        if not raw:
            continue
        if today_et is not None and not _activity_ts_is_et_date(raw, today_et):
            continue
        side = _norm_fill_side(e.get("event"), e.get("side"))
        if side not in ("buy", "sell", "sell_short"):
            continue
        by_sym.setdefault(e["symbol"], []).append(e)

    total = 0.0
    for sym in sorted(by_sym):
        rows = sorted(by_sym[sym], key=lambda x: x.get("timestamp_utc") or x.get("ts") or "")
        total += _realized_pl_for_symbol(rows)
    return round_cents(total)


def paper_session_cash_from_activity(
    activity: list[dict[str, Any]] | None,
    *,
    today_et: str,
    symbols: frozenset[str] | None = None,
) -> float:
    """Legacy cash-flow sum (BUY/SELL amounts only). Prefer paper_realized_pl_from_activity."""
    allowed = symbols if symbols is not None else SYMBOLS
    total = 0.0
    for e in activity or []:
        if e.get("event") not in ("BUY", "SELL"):
            continue
        if str(e.get("status", "")).upper() != "FILLED":
            continue
        if e.get("symbol") not in allowed:
            continue
        raw = e.get("timestamp_utc") or e.get("ts") or ""
        if not raw:
            continue
        if not _activity_ts_is_et_date(raw, today_et):
            continue
        amt = float(e.get("amount", 0))
        total += amt
    return total


def _activity_ts_at_or_after_utc(raw_ts: str, after_iso_utc: str) -> bool:
    from datetime import datetime, timezone

    ts = raw_ts
    if not (ts.endswith("Z") or _has_tz_offset(ts)):
        ts = ts.replace(" ", "T") + "Z"
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    after = datetime.fromisoformat(after_iso_utc.replace("Z", "+00:00"))
    if after.tzinfo is None:
        after = after.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc) >= after.astimezone(timezone.utc)


def _activity_ts_et_date(raw_ts: str) -> str | None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    if not raw_ts:
        return None
    ts = raw_ts
    if not (ts.endswith("Z") or _has_tz_offset(ts)):
        ts = ts.replace(" ", "T") + "Z"
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return dt.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def _activity_ts_is_et_date(raw_ts: str, today_et: str) -> bool:
    return _activity_ts_et_date(raw_ts) == today_et


def _has_tz_offset(ts: str) -> bool:
    import re

    return bool(re.search(r"[+-]\d{2}:\d{2}$", ts))


def fill_notional(row: dict[str, Any]) -> float:
    qty = float(row.get("qty") or 0)
    price = float(row.get("price") or 0)
    if qty > 0 and price > 0:
        return round_cents(qty * price)
    return round_cents(abs(float(row.get("amount") or 0)))


def today_trade_cash_flows(
    activity: list[dict[str, Any]] | None,
    *,
    today_et: str,
    symbols: frozenset[str] | None = None,
) -> dict[str, float]:
    allowed = symbols if symbols is not None else SYMBOLS
    buy_total = 0.0
    sells_unsettled = 0.0
    shorts_immediate = 0.0
    for e in activity or []:
        if str(e.get("status", "")).upper() != "FILLED":
            continue
        if e.get("symbol") not in allowed:
            continue
        raw = e.get("timestamp_utc") or e.get("ts") or ""
        if not raw or not _activity_ts_is_et_date(raw, today_et):
            continue
        side = _norm_fill_side(e.get("event"), e.get("side"))
        n = fill_notional(e)
        if side == "buy":
            buy_total += n
        elif side == "sell":
            sells_unsettled += n
        elif side == "sell_short":
            shorts_immediate += n
    return {
        "buy_total": round_cents(buy_total),
        "sells_unsettled": round_cents(sells_unsettled),
        "shorts_immediate": round_cents(shorts_immediate),
        "sell_intraday": round_cents(sells_unsettled + shorts_immediate),
    }


def paper_buying_power_ledger(
    account: dict[str, Any] | None,
    activity: list[dict[str, Any]] | None,
    *,
    today_et: str,
    unrealized: float = 0.0,
    symbols: frozenset[str] | None = None,
    metrics: dict[str, Any] | None = None,
) -> dict[str, float]:
    opening = paper_buying_power_opening(
        account, activity, metrics=metrics, session_et=today_et, symbols=symbols
    )
    flow = today_trade_cash_flows(activity, today_et=today_et, symbols=symbols)
    open_position = round_cents(unrealized)
    current = round_cents(max(opening - flow["buy_total"] + open_position, 0.0))
    overall = round_cents(max(
        opening - flow["buy_total"] + flow["sells_unsettled"] + flow["shorts_immediate"],
        0.0,
    ))
    return {
        "opening": opening,
        "buy_total": flow["buy_total"],
        "sells_unsettled": flow["sells_unsettled"],
        "shorts_immediate": flow["shorts_immediate"],
        "sell_intraday": flow["sell_intraday"],
        "open_position": open_position,
        "current": current,
        "overall": overall,
    }


def open_position_cost(positions: list[dict[str, Any]] | None) -> float:
    total = 0.0
    for p in positions or []:
        qty = abs(float(p.get("qty") or 0))
        if qty < 1e-9:
            continue
        entry = float(p.get("entry_price") or 0)
        if entry > 0:
            total += qty * entry
            continue
        mv = abs(float(p.get("market_value") or 0))
        upl = float(p.get("unrealized_pl") or 0)
        total += max(mv - upl, 0.0)
    return round_cents(total)


def _trade_exit_et_date(trade: dict[str, Any]) -> str | None:
    raw = trade.get("exit_time_utc") or trade.get("exit_time") or ""
    if not raw:
        return None
    ts = str(raw)
    if "T" not in ts:
        ts = ts.replace(" ", "T") + "Z"
    return _activity_ts_et_date(ts)


def paper_symbols_for_session_pl(
    activity: list[dict[str, Any]] | None,
    metrics: dict[str, Any] | None,
    *,
    base: frozenset[str] | None = None,
) -> frozenset[str]:
    syms: set[str] = set(base or SYMBOLS)
    for e in activity or []:
        if str(e.get("status", "")).upper() != "FILLED":
            continue
        sym = e.get("symbol")
        if sym:
            syms.add(str(sym))
    for t in (metrics or {}).get("trades") or []:
        sym = t.get("symbol")
        if sym:
            syms.add(str(sym))
    return frozenset(syms)


def paper_realized_from_metrics(
    metrics: dict[str, Any] | None,
    session_et: str | None = None,
) -> float | None:
    trades = (metrics or {}).get("trades") or []
    if not trades:
        if metrics and metrics.get("realized_pl") is not None and session_et is None:
            return round_cents(float(metrics["realized_pl"]))
        return None
    if not session_et:
        return round_cents(float(metrics.get("realized_pl") or 0))
    total = 0.0
    for t in trades:
        if _trade_exit_et_date(t) == session_et:
            total += float(t.get("pnl") or 0)
    return round_cents(total)


def paper_realized_since_reset(
    account: dict[str, Any] | None,
    activity: list[dict[str, Any]] | None = None,
    *,
    today_et: str = "2026-05-21",
    symbols: frozenset[str] | None = None,
    metrics: dict[str, Any] | None = None,
) -> float:
    """Mirror dashboard paperRealizedSinceReset: $1k framework + realized since reset."""
    acct = account or {}
    syms = symbols or paper_symbols_for_session_pl(activity, metrics)
    if activity:
        return paper_realized_pl_from_activity(activity, today_et=None, symbols=syms)
    from_metrics = paper_realized_from_metrics(metrics, None)
    if from_metrics is not None:
        return from_metrics
    if acct.get("realized_pl_since_reset") is not None:
        return round_cents(float(acct["realized_pl_since_reset"]))
    if acct.get("realized_pl_today") is not None:
        return round_cents(float(acct["realized_pl_today"]))
    return 0.0


def paper_session_snapshot(
    account: dict[str, Any] | None,
    positions: list[dict[str, Any]] | None,
    session_cash: float | None = None,
    *,
    activity: list[dict[str, Any]] | None = None,
    today_et: str = "2026-05-21",
    realized_pl: float | None = None,
    symbols: frozenset[str] | None = None,
    metrics: dict[str, Any] | None = None,
    session_et: str | None = None,
) -> dict[str, float]:
    opening = paper_framework_opening(account)
    unrealized = paper_unrealized(account, positions)
    syms = symbols or paper_symbols_for_session_pl(activity, metrics)
    if realized_pl is None:
        if session_cash is not None:
            realized_pl = session_cash
        elif activity:
            realized_pl = paper_realized_pl_from_activity(
                activity, today_et=None, symbols=syms
            )
            if abs(realized_pl) < 0.005:
                m = paper_realized_from_metrics(metrics, None)
                if m is not None:
                    realized_pl = m
        else:
            m = paper_realized_from_metrics(metrics, None)
            realized_pl = (
                m
                if m is not None
                else paper_realized_since_reset(
                    account, activity, today_et=today_et, symbols=syms, metrics=metrics
                )
            )
    else:
        realized_pl = float(realized_pl)
    realized_pl = round_cents(realized_pl)
    deployed = paper_deployed_notional(positions)
    computed_wb = round_cents(opening + realized_pl + unrealized)
    acct = account or {}
    feed_wb = acct.get("working_balance")
    use_feed_wb = (
        feed_wb is not None
        and not is_broker_scale_balance(float(feed_wb), acct)
        and abs(float(feed_wb) - opening) > 0.005
        and not paper_has_framework_pl_sources(activity, metrics, realized_pl)
    )
    working_balance = round_cents(float(feed_wb)) if use_feed_wb else computed_wb
    buying_power = round_cents(max(opening + realized_pl, 0.0))
    bp = paper_buying_power_ledger(
        account, activity, today_et=today_et, unrealized=unrealized, symbols=symbols
    )
    account_value = working_balance
    return {
        "opening": opening,
        "realized_pl": realized_pl,
        "session_cash": realized_pl,
        "unrealized": round_cents(unrealized),
        "deployed": deployed,
        "account_value": account_value,
        "working_balance": working_balance,
        "buying_power": buying_power,
        "buying_power_overall": bp["overall"],
        "buying_power_current": bp["current"],
        "today_buy_total": bp["buy_total"],
        "today_sells_unsettled": bp["sells_unsettled"],
        "today_shorts_immediate": bp["shorts_immediate"],
        "today_sell_intraday": bp["sell_intraday"],
        "open_position_pl": bp["open_position"],
        "framework_equity": account_value,
        "strategy_cash": buying_power,
    }


def legacy_broken_buying_power(snap: dict[str, float]) -> float:
    """Pre-v2.0.67 bug: subtract deployed from cash-like working balance."""
    cash_like = snap["working_balance"]
    return round_cents(max(cash_like - snap["deployed"], 0.0))


def gate_return_pct(snap: dict[str, float]) -> float | None:
    opening = snap["opening"]
    if not opening:
        return None
    return ((snap["account_value"] - opening) / opening) * 100.0
