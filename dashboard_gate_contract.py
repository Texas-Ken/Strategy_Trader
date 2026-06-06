"""Go/No-Go paper metrics — Python mirror of dashboard JS (activity FIFO since metrics_start)."""

from __future__ import annotations

from typing import Any

from dashboard_account_contract import (
    FORMAL_TEST_MAY21_ACTIVITY,
    FORMAL_TEST_SYMBOLS,
    SYMBOLS,
    _activity_ts_is_et_date,
    _norm_fill_side,
    paper_framework_opening,
    round_cents,
)

PAPER_GATE_STOP_PCT = 0.02
METRICS_START_DEFAULT = "2026-05-20"

GATE_PERIOD_MAY20_21_ACTIVITY: list[dict[str, Any]] = [
    {"symbol": "CDXS", "event": "BUY", "status": "FILLED", "qty": 80, "price": 2.49,
     "timestamp_utc": "2026-05-20T14:05:42Z"},
    {"symbol": "CDXS", "event": "SELL", "status": "FILLED", "qty": 80, "price": 2.49,
     "timestamp_utc": "2026-05-20T14:36:53Z"},
    *FORMAL_TEST_MAY21_ACTIVITY,
]


def _metrics_start_ymd(metrics: dict[str, Any] | None) -> str:
    raw = (metrics or {}).get("metrics_start") or f"{METRICS_START_DEFAULT}T00:00:00"
    s = str(raw).strip()
    if len(s) >= 10:
        return s[:10]
    return METRICS_START_DEFAULT


def _closed_round_trips_for_symbol(fills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    closed: list[dict[str, Any]] = []
    eps = 1e-9
    pos_qty = 0.0
    avg_entry = 0.0
    entry_qty_abs = 0.0
    risk = 0.0
    leg_pnl = 0.0

    def flush(exit_utc: str) -> None:
        nonlocal pos_qty, avg_entry, entry_qty_abs, risk, leg_pnl
        if entry_qty_abs <= eps:
            return
        closed.append({
            "pnl": round_cents(leg_pnl),
            "exitUtc": exit_utc,
            "r_multiple": round_cents(leg_pnl / risk) if risk > eps else None,
        })
        pos_qty = avg_entry = entry_qty_abs = risk = leg_pnl = 0.0

    rows = sorted(fills, key=lambda x: x.get("timestamp_utc") or x.get("ts") or "")
    for fill in rows:
        side = _norm_fill_side(fill.get("event"), fill.get("side"))
        qty = float(fill.get("qty") or 0)
        price = float(fill.get("price") or 0)
        ts = fill.get("timestamp_utc") or fill.get("ts") or ""
        if qty <= eps or price <= eps or not side:
            continue
        remaining = qty
        if side == "buy":
            while remaining > eps and pos_qty < -eps:
                m = min(remaining, abs(pos_qty))
                leg_pnl += (avg_entry - price) * m
                pos_qty += m
                remaining -= m
                if abs(pos_qty) < eps:
                    flush(ts)
            if remaining > eps:
                if pos_qty <= eps:
                    avg_entry, pos_qty, entry_qty_abs = price, remaining, remaining
                    risk, leg_pnl = remaining * price * PAPER_GATE_STOP_PCT, 0.0
                else:
                    avg_entry = (avg_entry * pos_qty + price * remaining) / (pos_qty + remaining)
                    pos_qty += remaining
                    entry_qty_abs += remaining
                    risk += remaining * price * PAPER_GATE_STOP_PCT
        elif side in ("sell", "sell_short"):
            while remaining > eps and pos_qty > eps:
                m = min(remaining, pos_qty)
                leg_pnl += (price - avg_entry) * m
                pos_qty -= m
                remaining -= m
                if pos_qty <= eps:
                    flush(ts)
            if remaining > eps:
                if pos_qty >= -eps:
                    avg_entry, pos_qty, entry_qty_abs = price, -remaining, remaining
                    risk, leg_pnl = remaining * price * PAPER_GATE_STOP_PCT, 0.0
                else:
                    short_abs = abs(pos_qty)
                    avg_entry = (avg_entry * short_abs + price * remaining) / (short_abs + remaining)
                    pos_qty -= remaining
                    entry_qty_abs += remaining
                    risk += remaining * price * PAPER_GATE_STOP_PCT
    return closed


def paper_fills_by_symbol_since_metrics(
    activity: list[dict[str, Any]] | None,
    metrics: dict[str, Any] | None,
    *,
    symbols: frozenset[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    allowed = symbols if symbols is not None else SYMBOLS
    start = _metrics_start_ymd(metrics)
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for e in activity or []:
        if str(e.get("status", "")).upper() != "FILLED":
            continue
        if e.get("symbol") not in allowed:
            continue
        raw = e.get("timestamp_utc") or e.get("ts") or ""
        if not raw:
            continue
        from datetime import datetime
        from zoneinfo import ZoneInfo
        ts = raw if (raw.endswith("Z") or "+" in raw[10:]) else raw.replace(" ", "T") + "Z"
        et_ymd = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(
            ZoneInfo("America/New_York")
        ).strftime("%Y-%m-%d")
        if et_ymd < start:
            continue
        side = _norm_fill_side(e.get("event"), e.get("side"))
        if side not in ("buy", "sell", "sell_short"):
            continue
        by_sym.setdefault(str(e["symbol"]), []).append(e)
    return by_sym


def paper_closed_round_trips_for_period(
    activity: list[dict[str, Any]] | None,
    metrics: dict[str, Any] | None,
    *,
    symbols: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    by_sym = paper_fills_by_symbol_since_metrics(activity, metrics, symbols=symbols)
    closed: list[dict[str, Any]] = []
    for sym in sorted(by_sym):
        closed.extend(_closed_round_trips_for_symbol(by_sym[sym]))
    return sorted(closed, key=lambda t: str(t.get("exitUtc") or ""))


def paper_win_rate_from_closed(closed: list[dict[str, Any]]) -> float | None:
    if not closed:
        return None
    losses = sum(1 for t in closed if float(t["pnl"]) < 0)
    return round_cents(100 - (losses / len(closed)) * 100)


def paper_rr_from_closed(closed: list[dict[str, Any]]) -> float | None:
    win_r = [float(t["r_multiple"]) for t in closed if float(t["pnl"]) > 0 and t.get("r_multiple") is not None]
    loss_r = [abs(float(t["r_multiple"])) for t in closed if float(t["pnl"]) < 0 and t.get("r_multiple") is not None]
    if not win_r or not loss_r:
        return None
    avg_win = sum(win_r) / len(win_r)
    avg_loss = sum(loss_r) / len(loss_r)
    return round_cents(avg_win / avg_loss) if avg_loss > 0 else None


def paper_max_dd_pct(
    opening: float,
    closed: list[dict[str, Any]],
    unrealized: float,
) -> float | None:
    if opening <= 0:
        return None
    equity = opening
    peak = opening
    max_dd = 0.0
    for t in closed:
        equity += float(t["pnl"])
        peak = max(peak, equity)
        dd = ((peak - equity) / peak) * 100 if peak > 0 else 0
        max_dd = max(max_dd, dd)
    equity += unrealized
    peak = max(peak, equity)
    dd = ((peak - equity) / peak) * 100 if peak > 0 else 0
    return round_cents(max(max_dd, dd))


def build_paper_gate_values(
    account: dict[str, Any] | None,
    positions: list[dict[str, Any]] | None,
    metrics: dict[str, Any] | None,
    activity: list[dict[str, Any]] | None,
    *,
    symbols: frozenset[str] | None = None,
) -> dict[str, dict[str, Any]]:
    opening = paper_framework_opening(account)
    unrealized = float((account or {}).get("unrealized_pl_today") or 0)
    if unrealized == 0 and positions:
        unrealized = sum(float(p.get("unrealized_pl") or 0) for p in positions)
    closed = paper_closed_round_trips_for_period(activity, metrics, symbols=symbols)
    realized = round_cents(sum(float(t["pnl"]) for t in closed))
    ret_pct = round_cents(((realized + unrealized) / opening) * 100) if opening else None
    loss_count = sum(1 for t in closed if float(t["pnl"]) < 0)
    win_rate = paper_win_rate_from_closed(closed)
    rr = paper_rr_from_closed(closed)
    max_dd = paper_max_dd_pct(opening, closed, unrealized)
    no_trades = not closed
    if no_trades:
        rr_text = "No trades"
        rr_value = None
        win_text = "No trades"
        win_value = None
        max_dd_text = "No trades"
        max_dd_value = None
    else:
        rr_text = f"{rr:.2f}:1" if rr is not None else (
            "0 losing trades" if loss_count == 0 else "Not available"
        )
        rr_value = rr if rr is not None else (2.0 if loss_count == 0 else None)
        win_text = f"{win_rate:.1f}%" if win_rate is not None else "Not available"
        win_value = win_rate
        max_dd_text = "Not available" if max_dd is None else f"{max_dd:.1f}%"
        max_dd_value = max_dd
    return {
        "closed_count": len(closed),
        "realized": realized,
        "win_rate": {"value": win_value, "text": win_text},
        "rr": {"value": rr_value, "text": rr_text},
        "max_dd": {"value": max_dd_value, "text": max_dd_text},
        "return": {
            "value": ret_pct,
            "text": "0.0%" if no_trades and ret_pct == 0 else (
                "Not available" if ret_pct is None else f"{ret_pct:.1f}%"
            ),
        },
    }


# Computed expectations for formal gate period (May 20–21)
_FORMAL = build_paper_gate_values(
    {"simulated_equity": 1000, "unrealized_pl_today": 0},
    [],
    {"metrics_start": f"{METRICS_START_DEFAULT}T00:00:00"},
    GATE_PERIOD_MAY20_21_ACTIVITY,
    symbols=FORMAL_TEST_SYMBOLS,
)
FORMAL_GATE_MAY20_21_CLOSED = _FORMAL["closed_count"]
FORMAL_GATE_MAY20_21_WIN_RATE = _FORMAL["win_rate"]["value"]
FORMAL_GATE_MAY20_21_RETURN_PCT = _FORMAL["return"]["value"]
FORMAL_GATE_MAY20_21_RR_TEXT = _FORMAL["rr"]["text"]
FORMAL_GATE_MAY20_21_REALIZED = _FORMAL["realized"]
