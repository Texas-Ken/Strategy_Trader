#!/usr/bin/env python3
"""
Publish Strategy Trader ops monitor JSON â€” env health, best practice, daily board, costs.

  py Scripts/trader_ops_monitor_publish.py
  py Scripts/trader_ops_monitor_publish.py --loop 2
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
SIBLING = ROOT.parent / "Strategy_Trader"
for _p in (ROOT, SCRIPTS):
    if str(_p) not in __import__("sys").path:
        __import__("sys").path.insert(0, str(_p))

from trader_process_scan import list_win32_processes  # noqa: E402

VERSION = "2.7.126"
OPS_REFRESH_MIN_SEC = 2
_last_ops_refresh_mono = 0.0
TRADES_LIMIT = 40
OUT_PATH = ROOT / "Dashboard" / "trader-ops-monitor.json"
HTML_PATH = ROOT / "Dashboard" / "trader-ops-monitor.html"
OPS_REJECT_DAY_PATH = ROOT / "Dashboard" / "ops-session-rejects.json"
FIXES_METRICS_PATH = ROOT / "Dashboard" / "fixes-metrics.json"
LAST_FIXES_PATH = ROOT / "Dashboard" / "last-fixes.json"
BALANCE_HISTORY_SIDECAR = ROOT / "Dashboard" / "balance-history.json"
_LOG_REJECT_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*?"
    r"ratchet:\s+(?P<sym>[A-Z0-9.]+)\s+replace order\s+(?P<oid>\d+)\s+REJECTED\s+[â€”\-]+\s*(?P<detail>.*)$"
)
EMBED_RE = re.compile(r'(<script id="ops-embed">).*?(</script>)', re.DOTALL)
CONFIG_PATH = ROOT / "Config" / "trader_ops_monitor_config.json"
PROMOTE_LOG = ROOT / "Live" / "PROMOTE_CHECKLIST.md"
SITE_BASE = os.environ.get("DASHBOARD_SITE_BASE", "https://sweetstrategytrader.com").rstrip("/")
STALE_SEC = int(os.environ.get("MONITOR_FEED_STALE_SEC", "300"))
ET = ZoneInfo("America/New_York")

DEFAULT_BUSINESS_LANE_IDS = ("schwab_038_ema9", "schwab_418_ema9", "alpaca_arc_live")
DEFAULT_BUSINESS_LABELS = {
    "schwab_038_ema9": "038 CMA Â· MA10_80",
    "schwab_418_ema9": "418 CMA Â· MA8_90",
    "alpaca_arc_live": "Alpaca CMA Â· MA9_80",
}
POSITION_QUOTES_FILES: dict[str, str] = {
    "schwab_038_ema9": "schwab-038-ema9-live-position-quotes.json",
    "schwab_418_ema9": "schwab-ema9-live-position-quotes.json",
    "alpaca_arc_live": "alpaca-arc-live-position-quotes.json",
}
# State files for working stop / TP + profit-mode (ratchet) on session trades.
LANE_STATE_FILES: dict[str, tuple[str, str]] = {
    # lane_id -> (settings_subdir relative to Trading, state filename)
    "schwab_038_ema9": ("live", "schwab_038_bar_state.json"),
    "schwab_418_ema9": ("live", "schwab_418_bar_state.json"),
    "alpaca_arc_live": ("live", "alpaca_bar_live_state.json"),
}

LANE_DEFS: list[dict[str, Any]] = [
    {
        "id": "alpaca_live",
        "label": "Alpaca Live Â·Â·Â·871",
        "short": "Alpaca Live",
        "feed": "live-data.json",
        "dashboard": "live-dashboard.html",
        "accent": "#fbbf24",
        "broker": "alpaca",
        "process_markers": ("live_alpaca_trader", "run_live_trader", "open_live_trader", "run_trader_locked"),
        "process_require_any": ("strategy_trader_live",),
        "process_exclude": ("ema9", "418", "038_ema9", "schwab"),
        "log_globs": ("*live*trader*.log", "*live*Log*.txt", "trader_live_*.log"),
        "daily_key": "alpaca_live",
        "arch_kind": "trader",
        "retired": True,
    },
    {
        "id": "schwab_038_legacy",
        "label": "Schwab 038 Legacy",
        "short": "Schwab 038",
        "feed": "schwab-live-data.json",
        "dashboard": "schwab-live-dashboard.html",
        "accent": "#00E5FF",
        "broker": "schwab",
        "process_markers": ("run_schwab_trader", "live_schwab_trader", "schwab_trader_engine"),
        "process_exclude": ("418", "038_ema9", "ema9"),
        "log_globs": ("schwab*trader*.log", "*schwab*Log*.txt"),
        "daily_key": "schwab_038_live",
        "arch_kind": "trader",
        "retired": True,
    },
    {
        "id": "schwab_418_ema9",
        "label": "Schwab 418 CMA Â· MA8_90",
        "short": "Schwab 418 CMA Â· MA8_90",
        "arch_label": "Schwab Data",
        "feed": "schwab-ema9-live-data.json",
        "dashboard": "schwab-418-bar-live-dashboard.html",
        "accent": "#86efac",
        "broker": "schwab",
        "process_markers": (
            "run_schwab_trader_418",
            "schwab_418_ema9",
            "schwab_418_bar",
            "schwab_418_bar_engine",
            "live_schwab_trader_418",
        ),
        "process_exclude": ("038",),
        "log_globs": ("*418*trader*.log", "*418*Log*.txt", "schwab_418*.log"),
        "daily_key": "schwab_418_ema9",
        "arch_kind": "feed",
    },
    {
        "id": "schwab_038_ema9",
        "label": "Schwab 038 CMA Â· MA10_80",
        "short": "Schwab 038 CMA Â· MA10_80",
        "feed": "schwab-038-ema9-live-data.json",
        "dashboard": "schwab-038-bar-live-dashboard.html",
        "accent": "#22d3ee",
        "broker": "schwab",
        "process_markers": (
            "run_schwab_trader_038",
            "038_ema9",
            "038_arc",
            "038_bar",
            "schwab_038_bar_engine",
            "live_schwab_trader_038",
            "schwab_038_arc",
        ),
        "process_exclude": ("418",),
        "log_globs": ("*038*ema9*.log", "*038*Log*.txt", "schwab_038*.log"),
        "daily_key": None,
        "arch_kind": "trader",
    },
    {
        "id": "alpaca_arc_live",
        "label": "Alpaca CMA Â·Â·Â·871 Â· MA9_80",
        "short": "Alpaca CMA Â· MA9_80",
        "arch_label": "Alpaca Data",
        "feed": "alpaca-arc-live-data.json",
        "dashboard": "alpaca-bar-live-dashboard.html",
        "accent": "#22d3ee",
        "broker": "alpaca",
        "process_markers": (
            "run_alpaca_bar_live_trader",
            "run_alpaca_bar_live",
            "live_alpaca_trader_bar_live",
            "open_alpaca_bar_live",
            "start_alpaca_bar_live",
            # legacy
            "run_alpaca_arc_live",
            "live_alpaca_trader_arc_live",
            "start_alpaca_arc_live",
            "open_alpaca_arc_live",
        ),
        "process_exclude": ("schwab", "418", "038", "ema9", "paper"),
        "log_globs": ("*alpaca*bar*live*.log", "*alpaca*arc*live*.log", "*alpaca*arc*.log"),
        "daily_key": "alpaca_arc_live",
        "arch_kind": "feed",
    },
]

ERROR_PATTERNS = re.compile(
    r"(\[ERROR\]|Traceback \(most recent|REJECTED:|invalid_grant| CRITICAL |Exception:)",
    re.IGNORECASE,
)
_LOG_LINE_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
PROMOTE_ROW = re.compile(
    r"^\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*([^|]+)\|\s*(.+)\|\s*$"
)
RELEASE_FILE = re.compile(r"^RELEASE_(\d{4}-\d{2}-\d{2})_(.+)\.md$", re.IGNORECASE)


def _load_config() -> dict[str, Any]:
    if CONFIG_PATH.is_file():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def _feed_paths(name: str) -> list[Path]:
    paths: list[Path] = []
    for base in (ROOT / "Dashboard", SIBLING / "Dashboard"):
        p = base / name
        if p.is_file() and p not in paths:
            paths.append(p)
    return paths


def _load_feed(name: str) -> tuple[dict[str, Any] | None, Path | None, str | None]:
    last_err: str | None = None
    for path in _feed_paths(name):
        try:
            return json.loads(path.read_text(encoding="utf-8")), path, None
        except (OSError, json.JSONDecodeError) as exc:
            last_err = str(exc)
    return None, None, last_err or "feed not found"


def _parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _feed_age_sec(feed: dict[str, Any] | None) -> float | None:
    if not feed:
        return None
    ts = _parse_ts(feed.get("scan_at") or feed.get("generated_at"))
    if not ts:
        return None
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds())


def _today_et() -> str:
    return datetime.now(ET).date().isoformat()


def _business_lane_ids(cfg: dict[str, Any]) -> list[str]:
    raw = cfg.get("business_lane_ids")
    return list(raw) if raw else list(DEFAULT_BUSINESS_LANE_IDS)


def _business_label(lane_id: str, lane: dict[str, Any], cfg: dict[str, Any]) -> str:
    labels = cfg.get("business_labels") or DEFAULT_BUSINESS_LABELS
    return str(labels.get(lane_id) or lane.get("short") or lane_id)


def _business_lanes(lanes: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    ids = set(_business_lane_ids(cfg))
    return [lane for lane in lanes if lane.get("id") in ids]


def _format_lag(age_sec: float | None) -> str:
    if age_sec is None:
        return "â€”"
    if age_sec < 1:
        return f"{int(age_sec * 1000)} ms"
    if age_sec < 60:
        return f"{int(age_sec)}s"
    if age_sec < 3600:
        return f"{int(age_sec / 60)}m"
    return f"{int(age_sec / 3600)}h"


def _lane_technical(lane: dict[str, Any]) -> list[dict[str, str]]:
    age = (lane.get("feed") or {}).get("age_sec")
    stats = lane.get("session_stats") or {}
    symbols = int(lane.get("symbol_count") or 0)
    errs = len(lane.get("errors") or [])
    proc = lane.get("process") or {}
    sig = (
        int(stats.get("buy_signals") or 0)
        + int(stats.get("sell_signals") or 0)
        + int(stats.get("hold_signals") or 0)
    )
    proc_v = "STOP"
    if proc.get("status") == "running":
        proc_v = f"PID {proc['pid']}" if proc.get("pid") else "RUN"
    return [
        {"k": "Throughput", "v": f"{symbols} sym"},
        {"k": "Feed lag", "v": _format_lag(age)},
        {"k": "Signals", "v": str(sig)},
        {"k": "Errors", "v": str(errs)},
        {"k": "Process", "v": proc_v},
    ]


def _latest_fill_price(lanes: list[dict[str, Any]], event: str) -> str | None:
    best_ts = ""
    best_price: float | None = None
    for lane in lanes:
        for row in lane.get("activity_log") or []:
            ev = str(row.get("event") or row.get("action") or "").upper()
            if ev != event:
                continue
            if row.get("status") and str(row.get("status")).upper() != "FILLED":
                continue
            ts = str(row.get("timestamp_utc") or "")
            price = float(row.get("price") or 0)
            if price <= 0:
                continue
            if ts >= best_ts:
                best_ts = ts
                best_price = price
    return f"${best_price:.2f}" if best_price is not None else None


def _closed_trips_all(lanes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    closed: list[dict[str, Any]] = []
    for lane in lanes:
        closed.extend(_closed_trips_from_activity(lane.get("activity_log") or [], lane["short"]))
    closed.sort(key=lambda r: str(r.get("timestamp_utc") or ""), reverse=True)
    return closed


def _win_rate_pct(closed: list[dict[str, Any]], session: str | None = None) -> str:
    rows = closed
    if session:
        rows = [c for c in closed if str(c.get("timestamp_utc") or "").startswith(session)]
    if not rows:
        return "â€”"
    wins = sum(1 for c in rows if float(c.get("pnl") or 0) > 0.01)
    return f"{int(round(100 * wins / len(rows)))}%"


def fmt_signed(v: float) -> str:
    return f"${v:+.2f}"


def _profit_locked_pct(lanes: list[dict[str, Any]]) -> str:
    unreal = 0.0
    deployed = 0.0
    for lane in lanes:
        for pos in lane.get("positions") or []:
            qty = float(pos.get("qty") or 0)
            px = float(pos.get("entry_price") or pos.get("current_price") or 0)
            unreal += float(pos.get("unrealized_pl") or 0)
            deployed += qty * px
    if deployed <= 0:
        return fmt_signed(unreal) if unreal else "â€”"
    return f"{100 * unreal / deployed:+.1f}%"


def _avg_roi_pct(lanes: list[dict[str, Any]]) -> str:
    pcts = [float(l["daily_change_pct"]) for l in lanes if l.get("daily_change_pct") is not None]
    if not pcts:
        return "â€”"
    return f"{sum(pcts) / len(pcts):+.2f}%"


def _uptime_pct(lanes: list[dict[str, Any]]) -> str:
    if not lanes:
        return "â€”"
    ok = 0
    for lane in lanes:
        feed = (lane.get("feed") or {}).get("status")
        has_pl = lane.get("daily_pl") is not None
        proc = (lane.get("process") or {}).get("status") == "running"
        if feed == "ok" or has_pl or proc:
            ok += 1
    return f"{100 * ok / len(lanes):.1f}%"


def _rth_elapsed_pct() -> float:
    now = datetime.now(ET)
    if now.weekday() >= 5:
        return 0.0
    open_t = now.replace(hour=9, minute=30, second=0, microsecond=0)
    close_t = now.replace(hour=16, minute=0, second=0, microsecond=0)
    if now <= open_t:
        return 0.0
    if now >= close_t:
        return 100.0
    span = (close_t - open_t).total_seconds()
    return 100.0 * (now - open_t).total_seconds() / span


def _session_orders(lane: dict[str, Any], session: str) -> list[dict[str, Any]]:
    rows = lane.get("recent_orders") or []
    if not session:
        return list(rows)
    return [o for o in rows if str(o.get("timestamp_utc") or "").startswith(session)]


def _session_activity(lane: dict[str, Any], session: str) -> list[dict[str, Any]]:
    rows = lane.get("activity_log") or []
    if not session:
        return list(rows)
    return [a for a in rows if str(a.get("timestamp_utc") or "").startswith(session)]


def _unsupported_symbols() -> frozenset[str]:
    path = ROOT / "Config" / "schwab_rejected_symbols.json"
    if not path.is_file():
        return frozenset()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("rejected") or {}
        return frozenset(str(k).upper() for k in raw)
    except (OSError, json.JSONDecodeError):
        return frozenset()


def _reject_bucket(ts: str, symbol: str) -> tuple[str, str]:
    """Minute + symbol â€” groups bracket cascade legs on one failed attempt."""
    return (str(ts or "")[:16], str(symbol or "").strip().upper())


def _entry_filled_count(biz: list[dict[str, Any]], session: str) -> int:
    """FILLED BUY from activity_log (full session fills, not truncated recent_orders)."""
    seen: set[tuple[str, str]] = set()
    count = 0
    for lane in biz:
        lane_id = str(lane.get("id") or "")
        for row in _session_activity(lane, session):
            if str(row.get("event") or "").upper() != "BUY":
                continue
            if str(row.get("status") or "").upper() != "FILLED":
                continue
            key = (
                lane_id,
                str(row.get("order_id") or f"{row.get('symbol')}:{row.get('timestamp_utc')}"),
            )
            if key in seen:
                continue
            seen.add(key)
            count += 1
    return count


def _lane_session_orders(lane: dict[str, Any], session: str) -> list[dict[str, Any]]:
    """Session-scoped orders only â€” never fall back to stale recent_orders when session is set."""
    filtered = _session_orders(lane, session)
    if session:
        return filtered
    return filtered or list(lane.get("recent_orders") or [])


def _sell_filled_count(biz: list[dict[str, Any]], session: str) -> tuple[int, int]:
    """FILLED SELL from activity_log; session orders only if activity missing."""
    seen: set[tuple[str, str]] = set()
    count = 0
    profit_stops = 0
    for lane in biz:
        lane_id = str(lane.get("id") or "")
        activity = _session_activity(lane, session)
        activity_sells = [
            row for row in activity
            if str(row.get("event") or "").upper() == "SELL"
            and str(row.get("status") or "").upper() == "FILLED"
        ]
        if activity_sells:
            rows = activity_sells
        else:
            rows = [
                {
                    "symbol": o.get("symbol"),
                    "timestamp_utc": o.get("timestamp_utc"),
                    "order_id": o.get("order_id"),
                    "detail": o.get("order_type"),
                }
                for o in _lane_session_orders(lane, session)
                if str(o.get("action") or "").upper() == "SELL"
                and str(o.get("status") or "").upper() == "FILLED"
            ]
        for row in rows:
            key = (
                lane_id,
                str(row.get("order_id") or f"{row.get('symbol')}:{row.get('timestamp_utc')}"),
            )
            if key in seen:
                continue
            seen.add(key)
            count += 1
            detail = str(row.get("detail") or "").upper()
            if "LIMIT" in detail:
                profit_stops += 1
    return count, profit_stops


def _entry_ops_rejects(biz: list[dict[str, Any]], session: str) -> int:
    """Broker entry rejects that should affect health â€” not unsupported symbols or OCO legs."""
    unsupported = _unsupported_symbols()
    seen: set[tuple[str, str, str]] = set()
    count = 0
    for lane in biz:
        lane_id = str(lane.get("id") or "")
        orders = _session_orders(lane, session)
        for o in orders:
            action = str(o.get("action") or "").upper()
            status = str(o.get("status") or "").upper()
            if action != "BUY" or status != "REJECTED":
                continue
            sym = str(o.get("symbol") or "").strip().upper()
            if not sym or sym in unsupported:
                continue
            ot = str(o.get("order_type") or "").upper()
            if ot and ot not in ("MARKET",):
                continue
            bucket = _reject_bucket(str(o.get("timestamp_utc") or ""), sym)
            # Failed bracket / broker won't support symbol â€” protection legs reject too.
            cascade = any(
                str(x.get("action") or "").upper() in ("SELL", "ORDER")
                and str(x.get("status") or "").upper() == "REJECTED"
                and _reject_bucket(str(x.get("timestamp_utc") or ""), str(x.get("symbol") or sym))
                == bucket
                for x in orders
            )
            if cascade:
                continue
            dedupe = (lane_id, bucket[0], bucket[1])
            if dedupe in seen:
                continue
            seen.add(dedupe)
            count += 1
    return count


def _exit_ops_rejects(biz: list[dict[str, Any]], session: str) -> int:
    """Exit rejects excluding protection-leg cascades and unsupported symbols."""
    unsupported = _unsupported_symbols()
    failed_entry_buckets: set[tuple[str, str]] = set()
    for lane in biz:
        for o in _session_orders(lane, session):
            action = str(o.get("action") or "").upper()
            status = str(o.get("status") or "").upper()
            if action != "BUY" or status != "REJECTED":
                continue
            sym = str(o.get("symbol") or "").strip().upper()
            if sym:
                failed_entry_buckets.add(_reject_bucket(str(o.get("timestamp_utc") or ""), sym))

    seen: set[tuple[str, str, str]] = set()
    count = 0
    for lane in biz:
        lane_id = str(lane.get("id") or "")
        for o in _session_orders(lane, session):
            action = str(o.get("action") or "").upper()
            status = str(o.get("status") or "").upper()
            if action != "SELL" or status != "REJECTED":
                continue
            sym = str(o.get("symbol") or "").strip().upper()
            if not sym or sym in unsupported:
                continue
            ot = str(o.get("order_type") or "").upper()
            if ot in ("STOP", "LIMIT", ""):
                continue
            bucket = _reject_bucket(str(o.get("timestamp_utc") or ""), sym)
            if bucket in failed_entry_buckets:
                continue
            dedupe = (lane_id, bucket[0], bucket[1])
            if dedupe in seen:
                continue
            seen.add(dedupe)
            count += 1
    return count


def _avg_entry_latency_sec(biz: list[dict[str, Any]], session: str) -> str:
    """ORDERâ†’BUY fill time, else rolling trade API avg from lane feeds."""
    latencies = _trade_api_latencies_01s(biz, session)
    if latencies:
        return f"{sum(latencies) / len(latencies) / 10:.2f} s"
    ms_vals: list[float] = []
    for lane in biz:
        metrics = lane.get("api_metrics") or {}
        broker = str(lane.get("broker") or "").lower()
        trade = (metrics.get("by_broker") or {}).get(broker, {}).get("trade")
        if not trade:
            trade = (metrics.get("summary") or {}).get("trade")
        if isinstance(trade, dict) and int(trade.get("count") or 0) > 0:
            ms_vals.append(float(trade.get("avg_ms") or 0))
    if ms_vals:
        return f"{sum(ms_vals) / len(ms_vals) / 1000:.2f} s"
    return "â€”"


def _trade_api_latencies_01s(biz: list[dict[str, Any]], session: str) -> list[float]:
    """BUY fill latency vs parent ORDER â€” trade API throughput (0.1s units)."""
    latencies: list[float] = []
    for lane in biz:
        orders = _lane_session_orders(lane, session)
        parents = [o for o in orders if str(o.get("action") or "").upper() == "ORDER"]
        for o in orders:
            action = str(o.get("action") or "").upper()
            status = str(o.get("status") or "").upper()
            if action != "BUY" or status != "FILLED":
                continue
            buy_ts = _parse_ts(o.get("timestamp_utc"))
            if not buy_ts:
                continue
            parent_ts: datetime | None = None
            for p in parents:
                pts = _parse_ts(p.get("timestamp_utc"))
                if not pts or pts > buy_ts or (buy_ts - pts).total_seconds() > 600:
                    continue
                if parent_ts is None or pts < parent_ts:
                    parent_ts = pts
            if parent_ts:
                latencies.append((buy_ts - parent_ts).total_seconds() * 10.0)
    return latencies


def _analyzer_cfg(cfg: dict[str, Any]) -> tuple[int, int]:
    """Trade/data expected latency SLOs in 0.1s units."""
    a = cfg.get("analyzer") or {}
    trade = int(a.get("trade_expected_01s", 30))
    data = int(a.get("data_expected_01s", 60))
    return max(trade, 1), max(data, 1)


def _latency_pct(actual: float | None, expected: int) -> str:
    if actual is None:
        return "â€”"
    pct = 100.0 * (actual - expected) / expected
    if abs(pct) < 0.5:
        return "0%"
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.0f}%"


def _api_metric_summary(
    biz: list[dict[str, Any]], broker: str, channel: str,
) -> dict[str, Any] | None:
    rows: list[dict[str, Any]] = []
    broker = broker.lower()
    channel = channel.lower()
    for lane in biz:
        metrics = lane.get("api_metrics") or {}
        by_broker = metrics.get("by_broker") or {}
        summary = (by_broker.get(broker) or {}).get(channel)
        if not summary and str(lane.get("broker") or "").lower() == broker:
            summary = (metrics.get("summary") or {}).get(channel)
        if isinstance(summary, dict) and int(summary.get("count") or 0) > 0:
            rows.append(summary)
    if not rows:
        return None
    count = sum(int(r.get("count") or 0) for r in rows)
    if count <= 0:
        return None
    avg_ms = sum(float(r.get("avg_ms") or 0) * int(r.get("count") or 0) for r in rows) / count
    p95_ms = max(float(r.get("p95_ms") or 0) for r in rows)
    errors = sum(int(r.get("errors") or 0) for r in rows)
    last_utc = max(str(r.get("last_utc") or "") for r in rows)
    latest = max(rows, key=lambda r: str(r.get("last_utc") or ""))
    return {
        "count": count,
        "avg_ms": round(avg_ms, 1),
        "p95_ms": round(p95_ms, 1),
        "last_ms": round(float(latest.get("last_ms") or latest.get("avg_ms") or 0), 1),
        "errors": errors,
        "last_utc": last_utc,
    }


def _fmt_api_metric(summary: dict[str, Any] | None) -> str:
    if not summary:
        return "not measured"
    avg = float(summary.get("avg_ms") or 0)
    count = int(summary.get("count") or 0)
    errors = int(summary.get("errors") or 0)
    if avg >= 1000:
        val = f"{avg / 1000:.2f}s avg"
    else:
        val = f"{avg:.0f}ms avg"
    suffix = f" / {count} msg"
    if errors:
        suffix += f" / {errors} err"
    return val + suffix


def _api_metric_row(label: str, summary: dict[str, Any] | None) -> dict[str, Any]:
    if not summary:
        return {"k": label, "avg_ms": None, "actual_ms": None, "errors": None, "count": 0}
    return {
        "k": label,
        "avg_ms": round(float(summary.get("avg_ms") or 0), 0),
        "actual_ms": round(float(summary.get("last_ms") or summary.get("avg_ms") or 0), 0),
        "errors": int(summary.get("errors") or 0),
        "count": int(summary.get("count") or 0),
    }


def _api_summary_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    vals = sorted(float(r.get("elapsed_ms") or 0) for r in rows)
    p95_idx = max(0, min(len(vals) - 1, int(round(len(vals) * 0.95)) - 1))
    return {
        "count": len(rows),
        "avg_ms": round(sum(vals) / len(vals), 1),
        "p95_ms": round(vals[p95_idx], 1),
        "last_ms": round(float(rows[-1].get("elapsed_ms") or 0), 1),
        "errors": sum(1 for r in rows if not r.get("ok", True)),
        "last_utc": rows[-1].get("timestamp_utc"),
    }


def _api_samples_for_session(lanes: list[dict[str, Any]], session_et: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for lane in lanes:
        for sample in (lane.get("api_metrics") or {}).get("samples") or []:
            if _utc_ts_et_date(str(sample.get("timestamp_utc") or "")) != session_et:
                continue
            rows.append(dict(sample))
    rows.sort(key=lambda r: str(r.get("timestamp_utc") or ""))
    return rows


def _api_metric_summary_session(
    lanes: list[dict[str, Any]],
    broker: str,
    channel: str,
    session_et: str,
) -> dict[str, Any] | None:
    broker = broker.lower()
    channel = channel.lower()
    rows = [
        r
        for r in _api_samples_for_session(lanes, session_et)
        if str(r.get("broker") or "").lower() == broker
        and str(r.get("channel") or "").lower() == channel
    ]
    return _api_summary_from_rows(rows)


def _api_channel_health(summary: dict[str, Any] | None, *, recent_failures: int) -> str:
    if not summary or int(summary.get("count") or 0) <= 0:
        return "idle"
    session_errs = int(summary.get("errors") or 0)
    ms = float(summary.get("last_ms") or summary.get("avg_ms") or 0)
    if session_errs > 0 and recent_failures > 0:
        return "warn"
    if ms > 10_000:
        return "down"
    if ms > 5_000 or session_errs > 0:
        return "warn"
    if ms > 1_000:
        return "warn"
    return "ok"


def _build_api_health(biz: list[dict[str, Any]], summary: dict[str, Any]) -> dict[str, Any]:
    """Session-scoped broker API cards + fleet-aware overall state (not cumulative errors)."""
    session = str(summary.get("session_date_et") or _today_et())
    samples = _api_samples_for_session(biz, session)
    recent = samples[-10:]
    recent_failures = sum(1 for s in recent if not s.get("ok", True))

    metrics = [
        _api_metric_row(
            "Alpaca Trade",
            _api_metric_summary_session(biz, "alpaca", "trade", session),
        ),
        _api_metric_row(
            "Schwab Data",
            _api_metric_summary_session(biz, "schwab", "data", session),
        ),
        _api_metric_row(
            "Schwab Trade",
            _api_metric_summary_session(biz, "schwab", "trade", session),
        ),
    ]
    summaries = {
        m["k"]: _api_metric_summary_session(
            biz,
            "alpaca" if m["k"] == "Alpaca Trade" else "schwab",
            "trade" if "Trade" in m["k"] else "data",
            session,
        )
        for m in metrics
    }
    channel_health = {
        m["k"]: _api_channel_health(summaries.get(m["k"]), recent_failures=recent_failures)
        for m in metrics
    }
    for m in metrics:
        m["health"] = channel_health[m["k"]]

    proc_up = sum(1 for l in biz if (l.get("process") or {}).get("status") == "running")
    feeds_ok = sum(1 for l in biz if (l.get("feed") or {}).get("status") == "ok")
    fleet_ok = bool(biz) and proc_up >= len(biz) and feeds_ok >= len(biz)

    active = [h for h in channel_health.values() if h != "idle"]
    if not fleet_ok:
        overall = "warn"
    elif recent_failures >= 3 or "down" in active:
        overall = "down"
    elif recent_failures >= 1 or "warn" in active:
        overall = "warn"
    else:
        overall = "ok"

    if overall == "warn" and not fleet_ok:
        overall_label = "DEGRADED"
    elif overall == "warn":
        overall_label = "WATCH"
    else:
        overall_label = overall.upper()

    return {
        "session_date_et": session,
        "overall": overall,
        "overall_label": overall_label,
        "metrics": metrics,
        "channel_health": channel_health,
        "recent_failures": recent_failures,
        "sample_count": len(samples),
        "traders_running": proc_up,
        "traders_total": len(biz),
        "feeds_fresh": feeds_ok,
        "feeds_total": len(biz),
        "detail": (
            f"{proc_up}/{len(biz) or 0} traders Â· {feeds_ok}/{len(biz) or 0} feeds Â· "
            f"{len(samples)} API calls today"
        ),
        "rejects": _build_reject_health(biz, session),
        "failed_orders": _build_failed_order_health(biz, session),
    }


def _order_status_hits(
    biz: list[dict[str, Any]], session: str, status_want: str
) -> list[dict[str, Any]]:
    """Session REJECTED/FAILED rows from lane recent_orders + activity."""
    want = str(status_want or "").upper()
    seen: set[tuple[str, str]] = set()
    recent: list[dict[str, Any]] = []
    for lane in biz:
        lane_id = str(lane.get("id") or "")
        short = str(lane.get("short") or lane_id)
        rows: list[dict[str, Any]] = []
        rows.extend(_session_orders(lane, session))
        rows.extend(_session_activity(lane, session))
        for row in rows:
            st = str(row.get("status") or "").upper()
            if st != want:
                continue
            oid = str(
                row.get("order_id")
                or f"{row.get('symbol')}:{row.get('timestamp_utc')}:{row.get('action')}"
            )
            key = (lane_id, oid)
            if key in seen:
                continue
            seen.add(key)
            ts_raw = str(row.get("timestamp_utc") or row.get("timestamp_et") or "")
            recent.append(
                {
                    "timestamp_et": _fmt_ts_ct(ts_raw),
                    "lane": short,
                    "symbol": str(row.get("symbol") or "").upper(),
                    "action": str(row.get("action") or row.get("event") or "").upper(),
                    "detail": str(row.get("detail") or "")[:80],
                    "order_id": oid,
                    "status": st,
                }
            )
    recent.sort(key=lambda r: str(r.get("timestamp_et") or ""), reverse=True)
    return recent


def _fmt_ts_ct(ts: str) -> str:
    """HH:MM:SS America/Chicago for Message Center parity."""
    s = str(ts or "").strip()
    if not s:
        return ""
    try:
        raw = s.replace("Z", "+00:00") if s.endswith("Z") else s
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo("America/Chicago")).strftime("%H:%M:%S")
    except ValueError:
        if "T" in s and len(s) >= 19:
            return s[11:19]
        return s[-8:]


def _reject_hit_key(row: dict[str, Any]) -> str:
    oid = str(row.get("order_id") or "").strip()
    if oid and not oid.startswith(str(row.get("symbol") or "")):
        return f"oid:{oid}"
    return "|".join(
        [
            str(row.get("lane") or ""),
            str(row.get("symbol") or ""),
            str(row.get("timestamp_et") or ""),
            str(row.get("action") or ""),
            str(row.get("detail") or "")[:48],
        ]
    )


def _lane_from_log_name(path: Path) -> str:
    name = path.name.lower()
    if "038" in name:
        return "038"
    if "418" in name:
        return "418"
    if "alpaca" in name or "871" in name or "arc" in name:
        return "871"
    return "schwab"


def _harvest_reject_log_lines(session: str) -> list[dict[str, Any]]:
    """Whole-day REJECTED from trader logs (recent_orders is only ~5 deep)."""
    logs_dir = ROOT / "Logs"
    if not logs_dir.is_dir() or not session:
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(logs_dir.glob(f"*trader_{session}.log")):
        lane = _lane_from_log_name(path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            m = _LOG_REJECT_RE.search(line)
            if not m:
                continue
            ts_raw = m.group("ts")  # local log clock (CT on this host)
            try:
                dt = datetime.strptime(ts_raw, "%Y-%m-%d %H:%M:%S")
                ts_ct = dt.strftime("%H:%M:%S")
            except ValueError:
                ts_ct = ts_raw[-8:]
            out.append(
                {
                    "timestamp_et": ts_ct,
                    "lane": lane,
                    "symbol": m.group("sym").upper(),
                    "action": "REPLACE",
                    "detail": (m.group("detail") or "")[:80],
                    "order_id": m.group("oid"),
                    "status": "REJECTED",
                }
            )
    return out


def _load_ops_reject_day(session: str) -> list[dict[str, Any]]:
    p = OPS_REJECT_DAY_PATH
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if str(data.get("session_date_et") or "") != session:
        return []
    rows = data.get("rejects") or []
    return [r for r in rows if isinstance(r, dict)]


def _save_ops_reject_day(session: str, rows: list[dict[str, Any]]) -> None:
    payload = {
        "session_date_et": session,
        "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "reject_message_count": len(rows),
        "rejects": rows[-200:],
    }
    OPS_REJECT_DAY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OPS_REJECT_DAY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(OPS_REJECT_DAY_PATH)


def _merge_session_rejects(
    session: str, *groups: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Sticky whole-day REJECTED list (feeds roll off; logs + day file keep them)."""
    by_key: dict[str, dict[str, Any]] = {}
    for row in _load_ops_reject_day(session):
        by_key[_reject_hit_key(row)] = row
    for group in groups:
        for row in group or []:
            if not row:
                continue
            by_key[_reject_hit_key(row)] = row
    merged = list(by_key.values())
    merged.sort(key=lambda r: str(r.get("timestamp_et") or ""), reverse=True)
    try:
        _save_ops_reject_day(session, merged)
    except OSError:
        pass
    return merged


def _build_reject_health(biz: list[dict[str, Any]], session: str) -> dict[str, Any]:
    """Reject messages: whole-day accumulator (feeds + logs + reject_log)."""
    try:
        from schwab_reject_log import session_reject_summary

        base = session_reject_summary(session)
    except Exception:
        base = {
            "session_date_et": session,
            "reject_message_count": 0,
            "positions_closed_count": 0,
            "causes": [],
            "recent": [],
        }
    order_rej = _order_status_hits(biz, session, "REJECTED")
    log_rej = _harvest_reject_log_lines(session)
    merged = _merge_session_rejects(session, order_rej, log_rej)
    log_n = int(base.get("reject_message_count") or 0)
    base["reject_message_count"] = max(log_n, len(merged))
    base["order_rejects"] = merged[:40]
    if merged:
        # Prefer per-order lines for the Reject panel (Ken: whole day).
        base["causes"] = [
            {
                "code": "broker_rejected",
                "label": "Broker REJECTED (session)",
                "reject_count": len(merged),
                "closes_count": int(base.get("positions_closed_count") or 0),
            }
        ]
    return base


def _build_failed_order_health(biz: list[dict[str, Any]], session: str) -> dict[str, Any]:
    """Broker FAILED only â€” not REJECTED, not FILLED."""
    recent = _order_status_hits(biz, session, "FAILED")
    return {
        "session_date_et": session,
        "failed_message_count": len(recent),
        "recent": recent[:8],
    }


def _trade_latency_actual_01s(biz: list[dict[str, Any]], session: str) -> float | None:
    latencies = _trade_api_latencies_01s(biz, session)
    if not latencies:
        return None
    return sum(latencies) / len(latencies)


def _data_latency_actual_01s(biz: list[dict[str, Any]]) -> float | None:
    """Deprecated: feed age is freshness, not broker API latency."""
    return None


def _fmt_expected_sec(units_01s: int) -> str:
    return f"{units_01s / 10:.1f}s"


def _fmt_ms_as_sec(ms: float | None) -> str:
    if ms is None:
        return "â€”"
    return f"{ms / 1000:.2f} s"


def _normalize_analyzer_timing_blob(
    timing: dict[str, Any],
    session_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Map BAR dashboard timing keys (scan_count, formulation_ms_avg) to ops merge schema."""
    if not timing:
        return {}
    stats = session_stats or {}
    out = dict(timing)
    n = int(out.get("symbol_count") or out.get("scan_count") or 0)
    if n > 0:
        out.setdefault("symbol_count", n)
    if out.get("formulation_ms") is None and out.get("formulation_ms_avg") is not None:
        out["formulation_ms"] = float(out["formulation_ms_avg"])
    if out.get("ema_calc_ms") is None:
        for key in ("ema_calc_ms_avg", "signal_calc_ms_avg", "bar_calc_ms_avg"):
            if out.get(key) is not None:
                out["ema_calc_ms"] = float(out[key])
                break
        if out.get("ema_calc_ms") is None and out.get("formulation_ms") is not None:
            out["ema_calc_ms"] = float(out["formulation_ms"])
    if out.get("signal_delay_ms") is None and out.get("signal_delay_ms_avg") is not None:
        out["signal_delay_ms"] = float(out["signal_delay_ms_avg"])
    if n > 0:
        if out.get("ready_count") is None:
            sig_n = (
                int(stats.get("buy_signals") or 0)
                + int(stats.get("sell_signals") or 0)
                + int(stats.get("hold_signals") or 0)
            )
            out["ready_count"] = sig_n if sig_n > 0 else n
        if out.get("error_count") is None:
            out["error_count"] = max(0, n - int(out.get("ready_count") or 0))
    return out


def _merge_analyzer_timing(biz: list[dict[str, Any]]) -> dict[str, Any]:
    """Weighted merge of per-lane analyzer_timing from dashboard feeds."""
    totals = 0
    ready = 0
    errors = 0
    form_w: list[tuple[float, int]] = []
    ema_w: list[tuple[float, int]] = []
    delay_w: list[tuple[float, int]] = []
    for lane in biz:
        session_stats = lane.get("session_stats") or {}
        timing = _normalize_analyzer_timing_blob(
            session_stats.get("analyzer_timing") or {},
            session_stats,
        )
        n = int(timing.get("symbol_count") or 0)
        if n <= 0:
            continue
        totals += n
        ready += int(timing.get("ready_count") or 0)
        errors += int(timing.get("error_count") or 0)
        if timing.get("formulation_ms") is not None:
            form_w.append((float(timing["formulation_ms"]), n))
        if timing.get("ema_calc_ms") is not None:
            ema_w.append((float(timing["ema_calc_ms"]), n))
        if timing.get("signal_delay_ms") is not None:
            delay_w.append((float(timing["signal_delay_ms"]), n))

    def _wavg(pairs: list[tuple[float, int]]) -> float | None:
        if not pairs:
            return None
        num = sum(v * w for v, w in pairs)
        den = sum(w for _, w in pairs)
        return round(num / den, 1) if den else None

    return {
        "formulation_ms": _wavg(form_w),
        "ema_calc_ms": _wavg(ema_w),
        "signal_delay_ms": _wavg(delay_w),
        "readiness_pct": round(100.0 * ready / totals, 1) if totals else None,
        "error_rate_pct": round(100.0 * errors / totals, 1) if totals else None,
        "symbol_count": totals,
    }


def _metric_row(k: str, v: str, *, tone: str | None = None) -> dict[str, str]:
    row: dict[str, str] = {"k": k, "v": v}
    if tone:
        row["tone"] = tone
    return row


def _signal_delay_tone(ms: float | None) -> str | None:
    if ms is None:
        return None
    sec = float(ms) / 1000.0
    if sec > 120:
        return "bad"
    if sec > 60:
        return "warn"
    return "ok"


def _scan_error_rate_tone(pct: float | None) -> str | None:
    if pct is None:
        return None
    if pct > 5:
        return "bad"
    if pct > 0:
        return "warn"
    return "ok"


def _log_error_summary(biz: list[dict[str, Any]], session_et: str) -> tuple[int, str]:
    snippets: list[str] = []
    for lane in biz:
        for err in _session_lane_errors(lane, session_et):
            line = str(err.get("line") or "").strip()
            if not line:
                continue
            short = line.split("] ", 1)[-1] if "] " in line else line
            snippets.append(short[:72])
    return len(snippets), (snippets[0] if snippets else "")


def _analyzer_pipeline_metrics(
    biz: list[dict[str, Any]], *, err_count: int = 0, session_et: str = "",
) -> list[dict[str, str]]:
    """Analyzer card â€” scan timing from BAR fleet feeds + session log errors."""
    merged = _merge_analyzer_timing(biz)
    blank = "â€”"
    rows = [
        _metric_row("Formulation Time", _fmt_ms_as_sec(merged.get("formulation_ms"))),
        _metric_row(
            "Signal Calculation",
            _fmt_ms_as_sec(merged.get("ema_calc_ms")),
        ),
        _metric_row(
            "Signal Delay",
            _fmt_ms_as_sec(merged.get("signal_delay_ms")),
            tone=_signal_delay_tone(merged.get("signal_delay_ms")),
        ),
        _metric_row(
            "Readiness Index",
            f"{merged['readiness_pct']:.0f} %"
            if merged.get("readiness_pct") is not None
            else blank,
        ),
        _metric_row(
            "Error Rate",
            f"{merged['error_rate_pct']:.1f} %"
            if merged.get("error_rate_pct") is not None
            else blank,
            tone=_scan_error_rate_tone(merged.get("error_rate_pct")),
        ),
    ]
    if err_count > 0:
        _, first = _log_error_summary(biz, session_et)
        detail = f"{err_count} â€” {first}" if first else str(err_count)
        rows.append(_metric_row("Log Errors (today)", detail, tone="warn"))
    return rows


def _analyzer_metrics(
    biz: list[dict[str, Any]], session: str, cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """Active EMA9 broker APIs only (Schwab SIP bars â€” no Alpaca data channel)."""
    return [
        _api_metric_row("Alpaca Trade", _api_metric_summary(biz, "alpaca", "trade")),
        _api_metric_row("Schwab Data", _api_metric_summary(biz, "schwab", "data")),
        _api_metric_row("Schwab Trade", _api_metric_summary(biz, "schwab", "trade")),
    ]


def _entry_tech(biz: list[dict[str, Any]], session: str) -> tuple[str, str, str]:
    """Open entries placed (activity fills), avg open latency, ops-only rejects."""
    placed = _entry_filled_count(biz, session)
    avg_lat = _avg_entry_latency_sec(biz, session)
    rejected = _entry_ops_rejects(biz, session)
    return str(placed), avg_lat, str(rejected)


def _exit_tech(biz: list[dict[str, Any]], session: str) -> tuple[str, str, str, str]:
    """Filled sell count, avg profit stops, avg mod time, ops-only exit rejects."""
    mod_times: list[float] = []
    buy_fills = _entry_filled_count(biz, session)
    sell_count, profit_stops = _sell_filled_count(biz, session)
    for lane in biz:
        orders = _lane_session_orders(lane, session)
        sells_by_sym: dict[str, list[dict[str, Any]]] = {}
        for o in orders:
            action = str(o.get("action") or "").upper()
            if action != "SELL":
                continue
            sym = str(o.get("symbol") or "").strip()
            if sym:
                sells_by_sym.setdefault(sym, []).append(o)
        for legs in sells_by_sym.values():
            ts_list = sorted(
                t for o in legs if (t := _parse_ts(o.get("timestamp_utc"))) is not None
            )
            if len(ts_list) >= 2:
                mod_times.append((ts_list[-1] - ts_list[0]).total_seconds() * 10.0)
    rejected = _exit_ops_rejects(biz, session)
    trades = max(buy_fills, 1)
    sells = str(sell_count)
    avg_profit = f"{profit_stops / trades:.1f}" if profit_stops else "0.0"
    avg_mod = f"{sum(mod_times) / len(mod_times) / 10:.2f} s" if mod_times else "â€”"
    return sells, avg_profit, avg_mod, str(rejected)


def _message_stats(biz: list[dict[str, Any]]) -> tuple[int, int, int]:
    """Signal scan outcomes across EMA lanes â€” pass vs data/reject failures only."""
    pass_n = 0
    fail_n = 0
    for lane in biz:
        for row in (lane.get("signals") or {}).values():
            if not isinstance(row, dict):
                continue
            outcome = str(row.get("outcome") or row.get("signal") or "NO_DATA").upper()
            if outcome in ("NO_DATA", "REJECTED"):
                fail_n += 1
            else:
                pass_n += 1
    return pass_n + fail_n, pass_n, fail_n


def _performance_tech(
    biz: list[dict[str, Any]],
    err_count: int,
    session: str,
) -> tuple[str, str, str, str, str, str, str]:
    """Trader uptime, RTH uptime, data uptime, signal counts, pass/fail, health, status."""
    running = sum(1 for l in biz if (l.get("process") or {}).get("status") == "running")
    data_ok = sum(1 for l in biz if (l.get("feed") or {}).get("status") == "ok")
    rth = _rth_elapsed_pct()
    trader_up = f"{100 * running / max(len(biz), 1):.0f}%"
    if rth > 0:
        rth_up = f"{rth:.0f}%"
    elif any(l.get("market_open") for l in biz):
        rth_up = "open"
    else:
        rth_up = "0%"
    data_up = f"{100 * data_ok / max(len(biz), 1):.0f}%"
    msg_total, pass_n, fail_n = _message_stats(biz)
    pf = f"{pass_n} Â· {fail_n}"
    if fail_n == 0 and pass_n:
        health, status = "ok", "HEALTHY"
    elif pass_n and fail_n:
        health, status = "warn", "CAUTION"
    elif fail_n:
        health, status = "down", "DEGRADED"
    else:
        health, status = "warn", "NO DATA"
    return trader_up, rth_up, data_up, str(msg_total), pf, health, status


def _match_process(defn: dict[str, Any], rows: list[tuple[int, str, str, int]]) -> dict[str, Any]:
    markers = tuple(m.lower() for m in defn["process_markers"])
    exclude = tuple(x.lower() for x in defn.get("process_exclude", ()))
    skip = ("trader_ops_monitor", "dashboard_publish", "deploy.py", "test_suite", "session_review")
    hits: list[dict[str, Any]] = []
    for pid, _name, cmd, _parent in rows:
        low = cmd.lower()
        if any(s in low for s in skip):
            continue
        if exclude and any(x in low for x in exclude):
            continue
        if any(m in low for m in markers):
            require = defn.get("process_require_any")
            if require and not any(r.lower() in low for r in require):
                continue
            hits.append({"pid": pid, "cmd": cmd[:180]})
    if not hits:
        return {"status": "stopped", "pid": None, "cmd": None, "count": 0}
    return {"status": "running", "pid": hits[0]["pid"], "cmd": hits[0]["cmd"], "count": len(hits)}


def _log_line_session_et(line: str) -> str | None:
    m = _LOG_LINE_DATE.search(str(line or ""))
    return m.group(1) if m else None


def _error_line_matches_session(line: str, session_et: str) -> bool:
    day = _log_line_session_et(line)
    if not day:
        return False
    return day == session_et


def _scan_logs(
    defn: dict[str, Any],
    limit: int = 5,
    *,
    session_et: str | None = None,
) -> list[dict[str, str]]:
    globs = defn.get("log_globs") or ()
    dirs = [ROOT / "Documentation" / "Logs", ROOT / "logs", SIBLING / "Documentation" / "Logs", SIBLING / "logs"]
    files: list[Path] = []
    for d in dirs:
        if d.is_dir():
            for pat in globs:
                files.extend(d.glob(pat))
    files = sorted({f.resolve() for f in files if f.is_file()}, key=lambda p: p.stat().st_mtime, reverse=True)
    errors: list[dict[str, str]] = []
    for path in files[:5]:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines[-800:]):
            if not ERROR_PATTERNS.search(line):
                continue
            if session_et and not _error_line_matches_session(line, session_et):
                continue
            errors.append({"log": path.name, "line": line.strip()[:220]})
            if len(errors) >= limit:
                return errors
    return errors


def _lane_health(
    process: dict[str, Any],
    feed_status: str,
    errors: list,
    *,
    retired: bool = False,
    session_et: str | None = None,
) -> str:
    if retired:
        return "idle"
    session_et = session_et or _today_et()
    session_errs = [
        e for e in errors
        if _error_line_matches_session(str(e.get("line") or ""), session_et)
    ]
    if process.get("status") != "running" and feed_status == "missing":
        return "down"
    if session_errs or feed_status == "stale" or process.get("status") != "running":
        return "warn"
    return "ok"


def _utc_ts_et_date(ts: str) -> str | None:
    """Map ISO UTC timestamp to America/New_York calendar date."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ET).date().isoformat()
    except (TypeError, ValueError):
        return None


def _fifo_fill_events(
    activity: list[dict[str, Any]],
    session_et: str | None = None,
) -> list[tuple[datetime, str, str, float, float, str]]:
    """Chronological BUY/SELL fills from activity_log (optional ET session filter)."""
    events: list[tuple[datetime, str, str, float, float, str]] = []
    for row in activity:
        if row.get("status") and str(row.get("status")).upper() != "FILLED":
            continue
        ev = str(row.get("event") or row.get("action") or "").upper()
        if ev == "BUY":
            side = "BUY"
        elif ev in ("SELL", "CLOSE", "SELL_SHORT"):
            side = "SELL"
        else:
            continue
        ts_raw = row.get("timestamp_utc") or row.get("time")
        if session_et and _utc_ts_et_date(str(ts_raw or "")) != session_et:
            continue
        sym = str(row.get("symbol") or "").strip()
        qty = float(row.get("qty") or 0)
        price = float(row.get("price") or 0)
        if not sym or qty <= 0 or price <= 0 or not ts_raw:
            continue
        try:
            ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        detail = str(row.get("detail") or "").strip()
        events.append((ts, sym, side, qty, price, detail))
    events.sort(key=lambda e: e[0])
    return events


def _fifo_session_pl(activity: list[dict[str, Any]], session_et: str) -> float:
    """FIFO realized P/L from activity_log fills on session_et (long + short round-trips)."""
    from schwab_live_dashboard_publish import _fifo_realized_from_events

    events = _fifo_fill_events(activity, session_et)
    if not events:
        return 0.0
    core_events = [(e[0], e[1], e[2], e[3], e[4]) for e in events]
    realized, _, _, _ = _fifo_realized_from_events(core_events)
    return round(float(realized), 2)


def _session_trading_pl(
    activity: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    session_et: str,
    acct: dict[str, Any],
) -> float | None:
    """Session P/L for Business board â€” broker equity Î” (matches lane dashboard)."""
    eq = acct.get("equity") or acct.get("broker_equity") or acct.get("working_balance")
    last = acct.get("last_equity")
    if eq is not None and last is not None and float(last) > 0:
        return round(float(eq) - float(last), 2)
    opening = acct.get("opening_equity") or acct.get("session_opening_working_balance")
    if eq is not None and opening is not None:
        e = float(eq)
        op = float(opening)
        if op > 0 and e > op * 1.15 and activity:
            unreal = round(sum(float(p.get("unrealized_pl") or 0) for p in positions), 2)
            fifo = _fifo_session_pl(activity, session_et)
            return round(float(fifo) + unreal, 2)
        return round(e - op, 2)
    if acct.get("daily_change") is not None:
        return round(float(acct["daily_change"]), 2)
    if activity:
        unreal = round(sum(float(p.get("unrealized_pl") or 0) for p in positions), 2)
        return round(_fifo_session_pl(activity, session_et) + unreal, 2)
    return _broker_daily_pl(acct, positions)


def _broker_daily_pl(acct: dict[str, Any], positions: list | None = None) -> float | None:
    """Session trading P/L for Business board â€” FIFO realized + open unrealized."""
    if not acct:
        return None
    unreal = float(acct.get("unrealized_pl") or 0)
    if positions:
        unreal = round(sum(float(p.get("unrealized_pl") or 0) for p in positions), 2)
    last = acct.get("last_equity")
    eq = acct.get("equity") if acct.get("equity") is not None else acct.get("working_balance")
    if last is not None and eq is not None and float(last) > 0:
        return round(float(eq) - float(last), 2)
    if acct.get("realized_pl_today") is not None:
        return round(float(acct["realized_pl_today"]) + unreal, 2)
    if acct.get("daily_change") is not None:
        return round(float(acct["daily_change"]) + unreal, 2)
    return None


def _build_lane(defn: dict[str, Any], rows: list[tuple[int, str, str, int]], *, session_et: str | None = None) -> dict[str, Any]:
    session_et = session_et or _today_et()
    feed, feed_path, feed_err = _load_feed(defn["feed"])
    age = _feed_age_sec(feed)
    feed_status = "missing" if feed is None else ("stale" if age and age > STALE_SEC else "ok")
    proc = _match_process(defn, rows)
    retired = bool(defn.get("retired"))
    errors = [] if retired else _scan_logs(defn, session_et=session_et)
    acct = (feed or {}).get("account") or {}
    stats = (feed or {}).get("session_stats") or {}
    positions = (feed or {}).get("positions") or []
    activity = (feed or {}).get("activity_log") or []
    trading_daily_pl = _session_trading_pl(activity, positions, session_et, acct)
    trading_daily_pct = acct.get("daily_change_pct")
    lane: dict[str, Any] = {
        "id": defn["id"],
        "label": defn["label"],
        "short": defn["short"],
        "accent": defn["accent"],
        "broker": defn["broker"],
        "dashboard_url": f"{SITE_BASE}/{defn['dashboard']}",
        "feed_url": f"{SITE_BASE}/{defn['feed']}",
        "health": _lane_health(proc, feed_status, errors, retired=retired, session_et=session_et),
        "process": proc,
        "feed": {"status": feed_status, "age_sec": round(age, 1) if age is not None else None},
        "feed_updated_at": (feed or {}).get("scan_at") or (feed or {}).get("generated_at"),
        "trader_version": (feed or {}).get("version"),
        "daily_pl": trading_daily_pl,
        "broker_daily_pl": acct.get("daily_change"),
        "framework_balance": (
            acct.get("framework_balance")
            or acct.get("working_balance")
            or acct.get("equity")
        ),
        "open_positions": stats.get("open_positions") or 0,
        "daily_loss_lockout": bool((feed or {}).get("daily_loss_lockout")),
        "errors": errors,
        "daily_key": defn.get("daily_key"),
        "arch_kind": defn.get("arch_kind", "trader"),
        "arch_label": defn.get("arch_label"),
        "retired": retired,
        "positions": (feed or {}).get("positions") or [],
        "activity_log": (feed or {}).get("activity_log") or [],
        "recent_orders": (feed or {}).get("recent_orders") or [],
        "api_metrics": (feed or {}).get("api_metrics") or {},
        "signals": (feed or {}).get("signals") or {},
        "market_open": bool((feed or {}).get("market_open")),
        "symbol_count": len((feed or {}).get("symbols") or []),
        "symbol_labels": (feed or {}).get("symbol_labels") or {},
        "session_stats": stats,
        "daily_change_pct": trading_daily_pct,
        "broker_daily_change_pct": acct.get("daily_change_pct"),
        "transfer_adjusted": bool(acct.get("transfer_adjusted")),
    }
    lane["technical"] = _lane_technical(lane)
    return lane


def _node_health(status: str) -> str:
    return status if status in ("ok", "warn", "down") else "warn"


def _trader_status(lane: dict[str, Any], session_et: str | None = None) -> tuple[str, str, str]:
    """Health, status label, detail for a trader lane."""
    session_et = session_et or _today_et()
    running = lane["process"]["status"] == "running"
    pid = lane["process"].get("pid")
    feed = lane["feed"]["status"]
    errs = _session_lane_errors(lane, session_et)
    if not running:
        return "down", "STOPPED", "process down"
    if feed == "ok" and not errs:
        return "ok", "RUNNING", f"PID {pid}" if pid else "up"
    parts = []
    if feed != "ok":
        parts.append(f"feed {feed}")
    if errs:
        parts.append(f"{len(errs)} errors")
    return "warn", "DEGRADED", " Â· ".join(parts) or "degraded"


def _feed_lane_status(lane: dict[str, Any]) -> tuple[str, str, str]:
    feed = lane["feed"]["status"]
    age = lane["feed"].get("age_sec")
    if feed == "ok":
        return "ok", "LIVE", "feed fresh"
    if feed == "stale":
        mins = int(age / 60) if age else None
        return "warn", "STALE", f"{mins}m old" if mins is not None else "stale"
    return "down", "DOWN", feed or "missing"


def _lane_row(lane: dict[str, Any], session_et: str | None = None) -> dict[str, Any]:
    if lane.get("retired"):
        return {
            "id": lane["id"],
            "label": lane.get("arch_label") or lane["short"],
            "kind": lane.get("arch_kind", "trader"),
            "health": "idle",
            "status": "RETIRED",
            "detail": "lane off",
            "accent": lane.get("accent", "#64748b"),
        }
    kind = lane.get("arch_kind", "trader")
    if kind == "feed":
        health, status, detail = _feed_lane_status(lane)
    else:
        health, status, detail = _trader_status(lane, session_et)
    return {
        "id": lane["id"],
        "label": lane.get("arch_label") or lane["short"],
        "kind": kind,
        "health": health,
        "status": status,
        "detail": detail[:48],
        "accent": lane.get("accent", "#64748b"),
    }


def _pipeline_stage(
    stage: str,
    lanes: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> tuple[str, str, str]:
    """Health, status label, detail for shared pipeline stage."""
    traders = [l for l in lanes if l.get("arch_kind") == "trader"]
    feeds = [l for l in lanes if l.get("arch_kind") == "feed"]
    nt = len(traders) or 1
    nf = len(feeds) or 1
    running = sum(1 for l in traders if l["process"]["status"] == "running")
    feeds_ok = sum(1 for l in lanes if l["feed"]["status"] == "ok")
    feeds_ok_t = sum(1 for l in feeds if l["feed"]["status"] == "ok")
    issue_ids = {i.get("id") for i in (cfg.get("open_issues") or [])}
    err_lines = [
        str(e.get("line", "")).lower()
        for l in lanes for e in (l.get("errors") or [])
    ]

    if stage == "analyzer":
        analyze_hits = sum(
            1 for line in err_lines
            if any(k in line for k in ("bar_cache", "import", "bars", "analyze", "cycle failed"))
        )
        if running == 0:
            return "down", "STOPPED", "0/3 traders up"
        if analyze_hits:
            return "warn", "DEGRADED", f"{analyze_hits} analyze err"
        if running == nt:
            return "ok", "RUNNING", f"{running}/{nt} traders"
        return "warn", "PARTIAL", f"{running}/{nt} traders"

    if stage == "entry":
        if "EMA9-EOD-001" in issue_ids:
            return "warn", "DEGRADED", "EMA9-EOD-001"
        lockouts = sum(1 for l in traders if l.get("daily_loss_lockout"))
        if running == 0:
            return "down", "STOPPED", "0/3 traders"
        if lockouts:
            return "warn", "LOCKOUT", f"{lockouts} locked"
        if running == nt:
            return "ok", "RUNNING", f"{running}/{nt} traders"
        return "warn", "PARTIAL", f"{running}/{nt} traders"

    if stage == "exit":
        if "SCHWAB-EXIT-001" in issue_ids:
            return "warn", "DEGRADED", "SCHWAB-EXIT-001"
        if running == 0:
            return "down", "STOPPED", "0/3 traders"
        if running == nt:
            return "ok", "RUNNING", f"{running}/{nt} traders"
        return "warn", "PARTIAL", f"{running}/{nt} traders"

    if stage == "profitability":
        has_pl = any(l.get("daily_pl") is not None for l in lanes)
        if feeds_ok == len(lanes):
            return "ok", "RUNNING", "P/L live"
        if feeds_ok_t == nf:
            return "ok", "RUNNING", f"feeds {feeds_ok_t}/{nf}"
        if has_pl:
            return "warn", "STALE", f"feeds {feeds_ok}/{len(lanes)}"
        return "down", "NO DATA", "no P/L"
    return "warn", "UNKNOWN", stage


def _closed_trips_from_activity(
    activity: list[dict[str, Any]],
    lane: str,
) -> list[dict[str, Any]]:
    """FIFO closed round-trips with P/L from activity_log (long + short)."""
    by_sym: dict[str, list[tuple[str, float, float]]] = {}
    meta: dict[str, list[tuple[datetime, str, str, float, float, str]]] = {}
    for ts, sym, side, qty, px, fill_detail in _fifo_fill_events(activity):
        by_sym.setdefault(sym, []).append((side, qty, px))
        meta.setdefault(sym, []).append((ts, sym, side, qty, px, fill_detail))

    closed: list[dict[str, Any]] = []
    for sym, side_events in by_sym.items():
        pos_qty = 0.0
        avg_entry = 0.0
        ev_idx = 0
        for side, qty, px in side_events:
            ts, _, _, _, _, fill_detail = meta[sym][ev_idx]
            ev_idx += 1
            remaining = float(qty)
            if remaining <= 1e-9 or px <= 0:
                continue

            if side == "BUY":
                while remaining > 1e-9 and pos_qty < -1e-9:
                    match = min(remaining, abs(pos_qty))
                    pnl = round((avg_entry - px) * match, 2)
                    closed.append({
                        "lane": lane,
                        "symbol": sym,
                        "side": "short",
                        "qty": _signed_session_qty(match, side="short", detail="COVER"),
                        "entry_price": round(avg_entry, 4),
                        "exit_price": px,
                        "price": px,
                        "pnl": pnl,
                        "timestamp_utc": ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "detail": "COVER",
                        "exit_reason": fill_detail or "COVER",
                    })
                    pos_qty += match
                    remaining -= match
                    if abs(pos_qty) < 1e-9:
                        pos_qty = 0.0
                        avg_entry = 0.0
                if remaining > 1e-9:
                    if pos_qty <= 1e-9:
                        avg_entry = px
                        pos_qty = remaining
                    else:
                        avg_entry = (avg_entry * pos_qty + px * remaining) / (pos_qty + remaining)
                        pos_qty += remaining
                continue

            while remaining > 1e-9 and pos_qty > 1e-9:
                match = min(remaining, pos_qty)
                pnl = round((px - avg_entry) * match, 2)
                closed.append({
                    "lane": lane,
                    "symbol": sym,
                    "side": "long",
                    "qty": _signed_session_qty(match, side="long", detail="SELL"),
                    "entry_price": round(avg_entry, 4),
                    "exit_price": px,
                    "price": px,
                    "pnl": pnl,
                    "timestamp_utc": ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "detail": "SELL",
                    "exit_reason": fill_detail or "SELL",
                })
                pos_qty -= match
                remaining -= match
                if pos_qty <= 1e-9:
                    pos_qty = 0.0
                    avg_entry = 0.0
            if remaining > 1e-9:
                if pos_qty >= -1e-9:
                    avg_entry = px
                    pos_qty = -remaining
                else:
                    short_abs = abs(pos_qty)
                    avg_entry = (avg_entry * short_abs + px * remaining) / (short_abs + remaining)
                    pos_qty -= remaining
    return closed


def _build_likelihood_blocks(session: str) -> dict[str, dict[str, Any]]:
    """Per CMA short-id â†’ symbol â†’ cooldown / session-loss block for likelihood panel."""
    from datetime import datetime, timezone

    try:
        from symbol_loss_cooldown import _max_loss_trips_per_session, _parse_iso
    except Exception:
        return {"038": {}, "418": {}, "871": {}}

    lane_map = {
        "038": "schwab_038_ema9",
        "418": "schwab_418_ema9",
        "871": "alpaca_arc_live",
    }
    now = datetime.now(timezone.utc)
    max_trips = _max_loss_trips_per_session()
    out: dict[str, dict[str, Any]] = {k: {} for k in lane_map}

    for short, lane_id in lane_map.items():
        st = _load_lane_trade_state(lane_id)
        cool = st.get("symbol_loss_cooldown") if isinstance(st.get("symbol_loss_cooldown"), dict) else {}
        for sym, until_raw in cool.items():
            sym_u = str(sym).strip().upper()
            if not sym_u:
                continue
            until = _parse_iso(str(until_raw or ""))
            if until is None:
                continue
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            if now >= until:
                continue
            rem = max(0, int((until - now).total_seconds()))
            # Seconds only (Ken 2026-07-31) — no XmYYs; UI also ticks from until.
            label = f"{rem}s"
            out[short][sym_u] = {
                "kind": "cooldown",
                "until": until.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "remaining_sec": rem,
                "label": label,
            }

        trips_bucket = st.get("symbol_loss_trips_session")
        if not isinstance(trips_bucket, dict):
            continue
        if str(trips_bucket.get("session_et") or "") != str(session):
            continue
        trips = trips_bucket.get("trips")
        if not isinstance(trips, dict):
            continue
        for sym, n in trips.items():
            sym_u = str(sym).strip().upper()
            if not sym_u:
                continue
            try:
                count = int(n or 0)
            except (TypeError, ValueError):
                continue
            if count < max_trips:
                continue
            # Day block wins over timed cooldown for display.
            out[short][sym_u] = {
                "kind": "session_loss",
                "until": None,
                "remaining_sec": None,
                "label": "DAY",
                "trips": count,
            }
    return out



def _archive_cap_breaches(cap_audit: dict[str, Any], *, root: Path | None = None) -> Path | None:
    """Persist session max-loss breaches (P/L < -$0.50) under Dashboard/archive/cap_breaches/."""
    if not cap_audit or int(cap_audit.get("count") or 0) <= 0:
        return None
    base = root or Path(__file__).resolve().parents[1]
    day = str(cap_audit.get("session_date_et") or "").strip() or "unknown"
    out_dir = base / "Dashboard" / "archive" / "cap_breaches"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{day}.json"
    payload = {
        "session_date_et": day,
        "threshold": cap_audit.get("threshold"),
        "count": cap_audit.get("count"),
        "breaches": cap_audit.get("breaches") or [],
        "archived_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out


def _build_cap_audit(
    lanes: list[dict[str, Any]],
    cfg: dict[str, Any],
    session: str,
) -> dict[str, Any]:
    """Flag closed FIFO trips worse than $0.50 CMA max-loss cap per BAR business lane."""
    from strategy_bar import bar_cap_audit_breaches

    biz = _business_lanes(lanes, cfg)
    all_trips: list[dict[str, Any]] = []
    for lane in biz:
        label = _business_label(lane["id"], lane, cfg)
        lane_id = str(lane["id"])
        activity = _session_activity(lane, session)
        for trip in _closed_trips_from_activity(activity, label):
            row = {**trip, "lane_id": lane_id}
            all_trips.append(row)
    from strategy_bar import bar_cap_audit_threshold

    thr = bar_cap_audit_threshold()
    for row in all_trips:
        row["cap_breach"] = float(row.get("pnl") or 0) < thr
    breaches = bar_cap_audit_breaches(all_trips, threshold=thr)
    result = {
        "threshold": thr,
        "session_date_et": session,
        "count": len(breaches),
        "ok": len(breaches) == 0,
        "breaches": breaches,
    }
    try:
        _archive_cap_breaches(result)
    except Exception:
        pass
    return result


def _cap_audit_exit_metric(breaches: list[dict[str, Any]]) -> tuple[str, str, str]:
    """Pipeline Exit card â€” cap audit summary."""
    from strategy_bar import bar_cap_audit_threshold

    n = len(breaches)
    thr = abs(bar_cap_audit_threshold())
    if n == 0:
        return ("Cap audit", f"0 (worse than -${thr:.2f})", "ok")
    parts = [
        f"{b.get('lane', '?')} {b.get('symbol', '?')} ${float(b.get('pnl', b.get('pl', 0))):+.2f}"
        for b in breaches[:3]
    ]
    detail = "; ".join(parts)
    if n > 3:
        detail += f"; +{n - 3} more"
    return ("Cap audit", f"{n} breach â€” {detail}", "warn")



def _parse_iso_ts(s: Any) -> float:
    if not s:
        return 0.0
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _shared_marks_by_symbol(
    lanes: list[dict[str, Any]],
    cfg: dict[str, Any] | None = None,
) -> dict[str, float]:
    """One mark/last per symbol across lanes â€” freshest position-quotes feed wins."""
    best: dict[str, tuple[float, float]] = {}  # SYM -> (ts, price)
    dash = ROOT / "Dashboard"
    for _lane_id, fname in POSITION_QUOTES_FILES.items():
        path = dash / fname
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        ts = _parse_iso_ts(data.get("generated_at"))

        def _offer(sym: Any, px: Any, ts_val: float = ts) -> None:
            s = str(sym or "").strip().upper()
            if not s or px is None:
                return
            try:
                price = float(px)
            except (TypeError, ValueError):
                return
            prev = best.get(s)
            if prev is None or ts_val >= prev[0]:
                best[s] = (ts_val, price)

        quotes = data.get("quotes") or {}
        if isinstance(quotes, dict):
            for sym, px in quotes.items():
                _offer(sym, px)
        for pos in data.get("positions") or []:
            if isinstance(pos, dict):
                _offer(pos.get("symbol"), pos.get("current_price"))

    for lane in _business_lanes(lanes, cfg or {}):
        for pos in lane.get("positions") or []:
            s = str(pos.get("symbol") or "").strip().upper()
            if not s or s in best:
                continue
            px = pos.get("current_price")
            if px is None:
                continue
            try:
                best[s] = (0.0, float(px))
            except (TypeError, ValueError):
                continue
    # 2dp for Ops Current column parity (fmtPrice); keep freshest underlying pick.
    return {s: round(float(px), 2) for s, (_ts, px) in best.items()}


def _open_pnl_from_mark(entry_px: Any, mark_px: Any, qty: int, side: str) -> float | None:
    try:
        entry = float(entry_px)
        mark = float(mark_px)
        q = abs(int(qty or 0))
    except (TypeError, ValueError):
        return None
    if q <= 0:
        return None
    side_l = str(side or "long").strip().lower()
    if side_l.startswith("short") or side_l == "sell":
        return round((entry - mark) * q, 2)
    return round((mark - entry) * q, 2)


def _signed_session_qty(qty: Any, *, side: str = "", detail: str = "") -> int | float:
    """Session-trades qty: negative for shorts / COVER, positive for longs / SELL."""
    try:
        q = float(qty or 0)
    except (TypeError, ValueError):
        return 0
    if q == int(q):
        q_out: int | float = int(q)
    else:
        q_out = q
    side_l = str(side or "").strip().lower()
    detail_u = str(detail or "").strip().upper()
    is_short = (
        side_l.startswith("short")
        or side_l == "sell_short"
        or detail_u == "COVER"
    )
    abs_q = abs(q_out) if isinstance(q_out, int) else abs(float(q_out))
    if isinstance(q_out, int):
        return -int(abs_q) if is_short else int(abs_q)
    return -abs_q if is_short else abs_q


def _trading_state_path(lane_id: str) -> Path | None:
    spec = LANE_STATE_FILES.get(str(lane_id))
    if not spec:
        return None
    sub, name = spec
    base = Path.home() / "OneDrive" / "Coding Projects" / "Trading" / sub
    path = base / name
    return path if path.is_file() else None


def _load_lane_trade_state(lane_id: str) -> dict[str, Any]:
    path = _trading_state_path(lane_id)
    if path is None:
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _open_stop_fields(
    lane_id: str,
    pos: dict[str, Any],
    *,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Low stop (protective) + upper stop (TP).

    When UPL >= LOCK_BLOCKED_FORCE_TP_MIN_UPL ($0.25): Upper is cleared (Ken
    2026-07-31 COMP) — do not invent entry-bracket TP after OCO is gone.
    Low shows lock floor at minimum.
    """
    from strategy_bar import bar_bracket_prices
    from strategy_signals import profit_lock_cover_price, profit_lock_stop_price
    from trader_contract import (
        LOCK_BLOCKED_FORCE_TP_MIN_UPL,
        POSITION_PROFIT_ARM_DOLLARS,
    )

    st = state if state is not None else _load_lane_trade_state(lane_id)
    sym = str(pos.get("symbol") or "").split()[0].upper()
    side = str(pos.get("side") or "long").lower()
    qty = abs(int(pos.get("qty") or 0))
    entry = float(pos.get("entry_price") or 0)
    mark = float(pos.get("current_price") or entry)
    upl = float(pos.get("unrealized_pl") or 0)
    if qty > 0 and entry > 0 and abs(upl) < 1e-9:
        upl = (entry - mark) * qty if side == "short" else (mark - entry) * qty

    want_sl: float | None = None
    want_tp: float | None = None
    if qty > 0 and entry > 0:
        try:
            want_sl, want_tp = bar_bracket_prices(
                side=side,
                entry=entry,
                stop=0.0,
                target=0.0,
                qty=qty,
                max_trade_loss=1.0,
            )
        except Exception:
            want_sl, want_tp = None, None

    stop_row = ((st.get("stops") or {}).get(sym) or {}) if isinstance(st, dict) else {}
    stop_low = stop_row.get("stop_loss")
    stop_upper = stop_row.get("take_profit")
    # Prefer ratchet last_stop when tighter than stale stops.stop_loss (ops Low stop).
    try:
        last_stop = ((st.get("ratchet") or {}).get(sym) or {}).get("last_stop")
        if last_stop is not None:
            ls = float(last_stop)
            if stop_low is None:
                stop_low = ls
            elif side == "short":
                stop_low = min(float(stop_low), ls)
            else:
                stop_low = max(float(stop_low), ls)
    except (TypeError, ValueError):
        pass
    if stop_low is None:
        stop_low = want_sl

    arm = float(POSITION_PROFIT_ARM_DOLLARS)
    lock_floor = float(LOCK_BLOCKED_FORCE_TP_MIN_UPL)
    # Display truth = current UPL only (stale armed flags must not paint profit green on a loss).
    profit_mode = upl + 0.001 >= arm
    locked = upl + 0.001 >= lock_floor

    if locked and qty > 0 and entry > 0:
        # Ken: above $0.25 → remove Upper; Low at least lock ($11.30 / $11.31).
        stop_upper = None
        lock_px = (
            profit_lock_cover_price(entry, qty)
            if side == "short"
            else profit_lock_stop_price(entry, qty)
        )
        if lock_px > 0:
            if stop_low is None:
                stop_low = lock_px
            elif side == "short":
                stop_low = min(float(stop_low), lock_px)
            elif float(stop_low) + 0.001 < lock_px:
                stop_low = lock_px
    elif stop_upper is None:
        stop_upper = want_tp

    out: dict[str, Any] = {
        "stop_low": round(float(stop_low), 2) if stop_low is not None else None,
        "stop_upper": round(float(stop_upper), 2) if stop_upper is not None else None,
        "profit_mode": bool(profit_mode),
        "profit_locked": bool(locked),
    }
    # Locked ≥$0.25: Upper blank. Else show TP price (green when profit_mode).
    if locked or stop_upper is None:
        out["stop_upper_display"] = None
    else:
        out["stop_upper_display"] = f"{float(stop_upper):.2f}"
    return out


def _build_trades(
    lanes: list[dict[str, Any]],
    cfg: dict[str, Any],
    limit: int = TRADES_LIMIT,
    *,
    cap_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Last N open positions and closed orders from EMA business lanes."""
    from strategy_bar import BAR_CAP_AUDIT_THRESHOLD
    from bar_dashboard_common import BAR_SYMBOL_LABELS

    biz = _business_lanes(lanes, cfg)
    session = str((cap_audit or {}).get("session_date_et") or _today_et())
    open_rows: list[dict[str, Any]] = []
    closed_rows: list[dict[str, Any]] = []
    for lane in biz:
        label = _business_label(lane["id"], lane, cfg)
        lane_id = str(lane["id"])
        labels = lane.get("symbol_labels") or {}
        lane_state = _load_lane_trade_state(lane_id)

        def _sym_name(sym: str) -> str:
            s = str(sym or "").strip().upper()
            # Prefer non-empty feed label; always fall back to BAR book (NWL/NUWE).
            for cand in (labels.get(sym), labels.get(s), BAR_SYMBOL_LABELS.get(s)):
                t = str(cand or "").strip()
                if t:
                    return t
            return ""

        for pos in lane.get("positions") or []:
            sym = str(pos.get("symbol") or "").strip()
            if not sym:
                continue
            entry_px = pos.get("entry_price")
            current_px = pos.get("current_price")
            qty = int(pos.get("qty") or 0)
            side = str(pos.get("side") or "long").strip().lower()
            row = {
                "lane": label,
                "lane_id": lane_id,
                "symbol": sym,
                "symbol_name": _sym_name(sym),
                "side": side,
                "qty": _signed_session_qty(qty, side=side),
                "entry_price": round(float(entry_px), 4) if entry_px is not None else None,
                "current_price": round(float(current_px), 4) if current_px is not None else None,
                "price": entry_px or current_px,
                "pnl": round(float(pos.get("unrealized_pl") or 0), 2),
            }
            row.update(_open_stop_fields(lane_id, pos, state=lane_state))
            open_rows.append(row)
        for trip in _closed_trips_from_activity(_session_activity(lane, session), label):
            pnl = float(trip.get("pnl") or 0)
            closed_rows.append({
                **trip,
                "lane_id": lane_id,
                "symbol_name": _sym_name(str(trip.get("symbol") or "")),
                "cap_breach": pnl < BAR_CAP_AUDIT_THRESHOLD,
            })
    marks = _shared_marks_by_symbol(lanes, cfg)
    # Fallback unify when quote files missing: one mark per symbol from open rows (max = freshest tick bias).
    if open_rows:
        bags: dict[str, list[float]] = {}
        for r in open_rows:
            s = str(r.get("symbol") or "").strip().upper()
            px = r.get("current_price")
            if not s or px is None:
                continue
            bags.setdefault(s, []).append(float(px))
        for s, arr in bags.items():
            if s not in marks and arr:
                marks[s] = round(max(arr), 2)
    for r in open_rows:
        s = str(r.get("symbol") or "").strip().upper()
        if s not in marks:
            continue
        r["current_price"] = marks[s]
        pnl = _open_pnl_from_mark(r.get("entry_price"), marks[s], int(r.get("qty") or 0), str(r.get("side") or "long"))
        if pnl is not None:
            r["pnl"] = pnl
        # Refresh profit-mode / locked Upper after shared mark P/L.
        try:
            from strategy_signals import profit_lock_cover_price, profit_lock_stop_price
            from trader_contract import (
                LOCK_BLOCKED_FORCE_TP_MIN_UPL,
                POSITION_PROFIT_ARM_DOLLARS,
            )

            arm = float(POSITION_PROFIT_ARM_DOLLARS)
            lock_floor = float(LOCK_BLOCKED_FORCE_TP_MIN_UPL)
            pnl_now = float(r.get("pnl") or 0)
            r["profit_mode"] = pnl_now + 0.001 >= arm
            locked = pnl_now + 0.001 >= lock_floor
            r["profit_locked"] = locked
            if locked:
                r["stop_upper"] = None
                r["stop_upper_display"] = None
                entry = float(r.get("entry_price") or 0)
                qty = abs(int(r.get("qty") or 0))
                side = str(r.get("side") or "long").lower()
                if entry > 0 and qty > 0:
                    lock_px = (
                        profit_lock_cover_price(entry, qty)
                        if side == "short"
                        else profit_lock_stop_price(entry, qty)
                    )
                    sl = r.get("stop_low")
                    if sl is None:
                        r["stop_low"] = lock_px
                    elif side == "short":
                        r["stop_low"] = min(float(sl), lock_px)
                    elif float(sl) + 0.001 < lock_px:
                        r["stop_low"] = lock_px
            else:
                su = r.get("stop_upper")
                if su is not None:
                    r["stop_upper_display"] = f"{float(su):.2f}"
                else:
                    r["stop_upper_display"] = None
        except Exception:
            pass
    open_rows.sort(key=lambda r: abs(r["pnl"]), reverse=True)
    closed_rows.sort(key=lambda r: str(r.get("timestamp_utc") or ""), reverse=True)
    breach_n = int((cap_audit or {}).get("count") or sum(1 for r in closed_rows if r.get("cap_breach")))
    return {
        "open": open_rows[:limit],
        "closed": closed_rows[:limit],
        "cap_breach_count": breach_n,
        "shared_quotes": marks,
    }


def _session_lane_errors(lane: dict[str, Any], session_et: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for err in lane.get("errors") or []:
        line = str(err.get("line") or "")
        if _error_line_matches_session(line, session_et):
            rows.append(err)
    return rows


def _build_pipeline_cards(
    lanes: list[dict[str, Any]],
    cfg: dict[str, Any],
    summary: dict[str, Any],
) -> list[dict[str, Any]]:
    """Four process cards â€” analyzer image + entry/exit/performance tech metrics."""
    biz = _business_lanes(lanes, cfg)
    session = str(summary.get("session_date_et") or _today_et())
    err_count = sum(len(_session_lane_errors(l, session)) for l in biz)
    entry_placed, entry_lat, entry_rej = _entry_tech(biz, session)
    x_stops, x_profit, x_mod, x_rej = _exit_tech(biz, session)
    trader_up, rth_up, data_up, msg_n, pass_fail, perf_health, perf_status = _performance_tech(
        biz, err_count, session,
    )

    def _card(
        cid: str,
        label: str,
        status: str,
        health: str,
        metrics: list[Any],
        *,
        detail: str | None = None,
    ) -> dict[str, Any]:
        metric_rows = [
            m if isinstance(m, dict) else {"k": m[0], "v": m[1]}
            for m in metrics
        ]
        card: dict[str, Any] = {
            "id": cid,
            "label": label,
            "status": status,
            "health": health,
            "metrics": metric_rows,
        }
        if detail:
            card["detail"] = detail
        return card

    sys_stable = err_count == 0 and bool(biz)
    merged = _merge_analyzer_timing(biz)
    readiness = float(merged.get("readiness_pct") or 0)
    err_rate = float(merged.get("error_rate_pct") or 0)
    if readiness >= 90 and err_rate <= 5 and sys_stable:
        a_health = "ok"
    elif readiness >= 70 or bool(biz):
        a_health = "warn"
    else:
        a_health = "down" if not biz else "warn"
    a_status = "OPERATIONAL" if a_health == "ok" else ("DEGRADED" if biz else "STOPPED")
    e_health = "warn" if int(entry_rej or 0) > 0 else "ok"
    e_status = "DEGRADED" if e_health != "ok" else "HEALTHY"
    x_health = "warn" if int(x_rej or 0) > 0 else "ok"
    x_status = "STABLE" if x_health == "ok" else "DEGRADED"
    cap_audit = summary.get("cap_audit") or _build_cap_audit(lanes, cfg, session)
    cap_k, cap_v, cap_tone = _cap_audit_exit_metric(cap_audit.get("breaches") or [])
    if int(cap_audit.get("count") or 0) > 0:
        x_health = "warn"
        x_status = "DEGRADED"

    analyzer = _analyzer_pipeline_metrics(biz, err_count=err_count, session_et=session)
    degrade_parts: list[str] = []
    if err_count:
        degrade_parts.append(f"{err_count} log error(s) in session logs")
    delay_ms = merged.get("signal_delay_ms")
    if delay_ms is not None and float(delay_ms) > 60_000:
        degrade_parts.append(f"bar age {_fmt_ms_as_sec(delay_ms)} (target â‰¤60s)")

    return [
        _card(
            "trade_analyzer",
            "Analyzer",
            a_status,
            a_health,
            analyzer,
            detail=" Â· ".join(degrade_parts) if degrade_parts and a_health != "ok" else None,
        ),
        _card("trade_entry", "Entry", e_status, e_health, [
            ("Buys filled", entry_placed),
            ("Avg open time", entry_lat),
            ("# Rejected", entry_rej),
        ]),
        _card("trade_exit", "Exit", x_status, x_health, [
            ("Sells", x_stops),
            ("Avg profit stops", x_profit),
            ("Avg mod time (0.1s)", x_mod),
            ("# Rejects", x_rej),
            {"k": cap_k, "v": cap_v, "tone": cap_tone},
        ]),
        _card("performance", "Performance", perf_status, perf_health, [
            ("Trader Uptime", trader_up),
            ("RTH Uptime", rth_up),
            ("Data Uptime", data_up),
            ("# Messages", msg_n),
            ("Pass / Fail", pass_fail),
        ]),
    ]


def _build_architecture(
    lanes: list[dict[str, Any]],
    summary: dict[str, Any],
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Left: EMA9 fleet traders + feeds â†’ shared pipeline."""
    cfg = cfg or {}
    traders = [l for l in lanes if l.get("arch_kind") == "trader" and not l.get("retired")]
    feeds = [l for l in lanes if l.get("arch_kind") == "feed" and not l.get("retired")]
    running = sum(1 for l in traders if l["process"]["status"] == "running")

    session = str(summary.get("session_date_et") or _today_et())
    pipeline = _build_pipeline_cards(lanes, cfg, {**summary, "session_date_et": session})

    return {
        "title": "Env health Â· CMA fleet",
        "left": {
            "traders": [_lane_row(l, session) for l in traders],
            "feeds": [_lane_row(l, session) for l in feeds],
        },
        "pipeline": pipeline,
        "summary": {
            "traders_running": running,
            "traders_total": len(traders),
            "feeds_total": len(feeds),
        },
    }


def _fix_kind(notes: str) -> str:
    low = notes.lower()
    if "break:" in low:
        return "break"
    if any(k in low for k in ("fix:", "oauth")):
        return "fix"
    return "deploy"


def _parse_promote_fixes(limit: int) -> list[dict[str, str]]:
    fixes: list[dict[str, str]] = []
    path = PROMOTE_LOG if PROMOTE_LOG.is_file() else SIBLING / "Live" / "PROMOTE_CHECKLIST.md"
    if not path.is_file():
        return fixes
    for line in path.read_text(encoding="utf-8").splitlines():
        m = PROMOTE_ROW.match(line.strip())
        if not m:
            continue
        date, version, lane, ken, notes = (g.strip() for g in m.groups())
        fixes.append({
            "date": date,
            "version": version if version != "â€”" else "",
            "lane": lane,
            "ken": ken,
            "kind": _fix_kind(notes),
            "summary": notes[:160],
            "source": "promote",
        })
        if len(fixes) >= limit:
            break
    return fixes


def _parse_release_fixes(limit: int) -> list[dict[str, str]]:
    """Supplement PROMOTE Â§8 from Documentation/RELEASE_*.md (newest first)."""
    fixes: list[dict[str, str]] = []
    doc_dir = ROOT / "Documentation"
    if not doc_dir.is_dir():
        return fixes
    paths = sorted(doc_dir.glob("RELEASE_*.md"), reverse=True)
    for path in paths[:limit]:
        m = RELEASE_FILE.match(path.name)
        if not m:
            continue
        date, slug = m.group(1), m.group(2).replace("_", " ")
        text = path.read_text(encoding="utf-8")
        summary = slug
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("- "):
                summary = s[2:].strip()[:160]
                break
        fixes.append({
            "date": date,
            "version": "",
            "lane": slug,
            "ken": "Y",
            "kind": "deploy",
            "summary": summary,
            "source": "release",
        })
    return fixes


def _parse_curated_sprint_fixes(cfg: dict[str, Any]) -> list[dict[str, str]]:
    """Ken sprint fixes (7/8â€“7/10) â€” explicit list in trader_ops_monitor_config.json."""
    rows: list[dict[str, str]] = []
    for raw in cfg.get("latest_fixes_sprint") or []:
        if not isinstance(raw, dict):
            continue
        summary = str(raw.get("summary") or "").strip()
        if not summary:
            continue
        rows.append({
            "date": str(raw.get("date") or ""),
            "version": str(raw.get("version") or ""),
            "lane": str(raw.get("lane") or ""),
            "ken": str(raw.get("ken") or "Y"),
            "kind": str(raw.get("kind") or "fix"),
            "summary": summary[:160],
        })
    return rows



_SESSION_NOTE_HEAD_RE = re.compile(
    r"^#{2,3}\s+(20\d{2}-\d{2}-\d{2})\s*(?:[^\w\n]{1,12})?\s*(.+)$",
    re.MULTILINE,
)


def _clean_fix_title(title: str) -> str:
    t = re.sub(r"\s+", " ", (title or "").strip())
    # Drop leading mojibake / fancy dashes; keep P/L, $0.50, versions.
    t = re.sub(r"^[^A-Za-z0-9]+", "", t)
    t = re.sub(r"[\u0080-\uffff]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+\(Ken\)\s*$", "", t, flags=re.IGNORECASE)
    if not re.search(r"[A-Za-z]{3,}", t):
        return ""
    return t[:160].strip()


def _parse_session_note_fixes(limit: int = 120, *, since_et: str = "") -> list[dict[str, str]]:
    """Recent Changes from SESSION_NOTES headers (includes DEPLOY lines)."""
    notes_path = _session_notes_path() if "_session_notes_path" in globals() else None
    if notes_path is None:
        candidates = [ROOT / "Documentation" / "SESSION_NOTES.md"]
        if SIBLING.is_dir():
            candidates.append(SIBLING / "Documentation" / "SESSION_NOTES.md")
        notes_size = -1
        for cand in candidates:
            if cand.is_file():
                try:
                    sz = cand.stat().st_size
                except OSError:
                    continue
                if sz > notes_size:
                    notes_path, notes_size = cand, sz
    if notes_path is None:
        return []
    text = notes_path.read_text(encoding="utf-8", errors="replace")
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in _SESSION_NOTE_HEAD_RE.finditer(text):
        day = m.group(1)
        if since_et and day < since_et:
            continue
        title = _clean_fix_title(m.group(2))
        if not title:
            continue
        key = f"{day}|{title[:64]}"
        if key in seen:
            continue
        seen.add(key)
        low = title.lower()
        if "deploy" in low:
            kind = "deploy"
        elif "break" in low or "fail" in low or "issue-" in low:
            kind = "break"
        else:
            kind = "fix"
        lane = "Ops"
        if "418" in title:
            lane = "418"
        elif "038" in title:
            lane = "038"
        elif "871" in title or "Alpaca" in title:
            lane = "871"
        elif "CMA" in title or "BAR" in title or "fleet" in low:
            lane = "CMA"
        rows.append({
            "date": day,
            "version": "",
            "lane": lane,
            "ken": "Y",
            "kind": kind,
            "summary": title,
        })
        if len(rows) >= limit:
            break
    return rows


def _fix_priority(fix: dict[str, str]) -> int:
    """Higher = more important for Recent changes (trading breaks > ops HTML churn)."""
    summary = str(fix.get("summary") or "")
    low = summary.lower()
    kind = str(fix.get("kind") or "fix").lower()
    score = 10
    if kind == "break" or "issue-" in low or "fail" in low or "verify fail" in low:
        score += 60
    elif kind == "fix":
        score += 25
    elif kind == "deploy":
        score += 8
    if any(x in low for x in ("protect", "ratchet", "shortcut", "token", "max-loss", "package", "metrics_start", "headless", "unauthorized")):
        score += 20
    # Demote ops-board self-noise so 08-01/07-31 trading issues surface
    if any(x in low for x in (
        "trader-ops-monitor", "operation monitor", "ops card", "latest fixes",
        "ops quality", "change & balance", "ops monitor",
    )):
        score -= 50
    if "deploy ops" in low or "deploy operation monitor" in low:
        score -= 40
    return score


def _select_diverse_fixes(merged: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    """Newest-first with per-day cap so one ops day cannot hide prior issues."""
    if not merged:
        return []
    ranked = sorted(
        merged,
        key=lambda r: (
            str(r.get("date") or ""),
            _fix_priority(r),
            str(r.get("summary") or ""),
        ),
        reverse=True,
    )
    per_day = max(3, min(6, limit // 5 or 3))
    out: list[dict[str, str]] = []
    day_counts: dict[str, int] = {}
    # Pass 1: high-priority + date diversity
    for fix in ranked:
        if _fix_priority(fix) < 15:
            continue
        day = str(fix.get("date") or "")[:10]
        if day_counts.get(day, 0) >= per_day:
            continue
        out.append(fix)
        day_counts[day] = day_counts.get(day, 0) + 1
        if len(out) >= limit:
            return out
    # Pass 2: fill remaining newest
    seen = {f"{f.get('date')}|{f.get('summary')}" for f in out}
    for fix in ranked:
        key = f"{fix.get('date')}|{fix.get('summary')}"
        if key in seen:
            continue
        out.append(fix)
        seen.add(key)
        if len(out) >= limit:
            break
    return out


def _parse_last_fixes(limit: int = 60, cfg: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """SESSION_NOTES (incl. DEPLOY) + curated sprint + PROMOTE/RELEASE, date-diverse."""
    cfg = cfg or _load_config()
    sprint_start = str(cfg.get("latest_fixes_sprint_start_et") or "2026-07-08")
    merged: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(fix: dict[str, str]) -> None:
        day = str(fix.get("date") or "")[:10]
        if day and day < sprint_start:
            return
        summary = _clean_fix_title(str(fix.get("summary") or ""))
        if not summary:
            return
        fix = {**fix, "summary": summary}
        key = f"{day}|{fix.get('lane')}|{summary[:48]}"
        if key in seen:
            return
        seen.add(key)
        merged.append({k: v for k, v in fix.items() if k != "source"})

    # Pull a deep note window, then diversify down to limit
    for fix in _parse_session_note_fixes(max(limit * 3, 120), since_et=sprint_start):
        _add(fix)
    for fix in _parse_curated_sprint_fixes(cfg):
        _add(fix)
    for fix in _parse_promote_fixes(limit):
        _add(fix)
    for fix in _parse_release_fixes(limit):
        _add(fix)
    return _select_diverse_fixes(merged, limit)


_FILE_TOKEN_RE = re.compile(
    r"(?:[`'\"]|/|\\|^|\s)([A-Za-z0-9_.-]+\.(?:py|html|json|md|ps1|cmd|css|js))(?:[`'\"]|$|\s|,|;|:)",
    re.MULTILINE,
)
_NOTE_HEADER_RE = re.compile(r"^###\s+(20\d{2}-\d{2}-\d{2})", re.MULTILINE)
_NOTE_HEADER_TS_RE = re.compile(
    r"^###\s+(20\d{2}-\d{2}-\d{2})(?:\s+~?(\d{1,2}:\d{2})\s*CT)?",
    re.MULTILINE,
)



def _balance_history_path() -> Path:
    return ROOT / "Dashboard" / "ops_balance_history.json"


def _update_balance_history(lanes: list[dict[str, Any]], session_et: str) -> dict[str, Any]:
    """Week EOD closes (7 dots from week_start). Balances only when eod=True (after close)."""
    path = _balance_history_path()
    try:
        hist = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        hist = {}
    if not isinstance(hist, dict):
        hist = {}
    days = hist.get("days")
    if not isinstance(days, list):
        days = []
    week_start = str(hist.get("week_start_et") or "2026-07-31")
    now_et = datetime.now(ET)
    # EOD only after 16:05 ET on Mon–Fri (never weekend / never intraday).
    is_weekday = now_et.weekday() < 5
    is_eod = is_weekday and (now_et.hour > 16 or (now_et.hour == 16 and now_et.minute >= 5))
    by_id: dict[str, float | None] = {}
    for lane in lanes:
        lid = str(lane.get("id") or "")
        if lid not in ("schwab_038_ema9", "schwab_418_ema9", "alpaca_arc_live"):
            continue
        bal = lane.get("framework_balance")
        if bal is None:
            bal = lane.get("equity")
        try:
            by_id[lid] = round(float(bal), 2) if bal is not None else None
        except (TypeError, ValueError):
            by_id[lid] = None
    if is_eod:
        days = [d for d in days if isinstance(d, dict) and str(d.get("date_et") or "") != session_et]
        days.append({
            "date_et": session_et,
            "eod": True,
            "balances": by_id,
            "daily_pl": {
                lid: (lambda v: (round(float(v), 2) if v is not None else None))(
                    next((l.get("daily_pl") for l in lanes if l.get("id") == lid), None)
                )
                for lid in by_id
            },
        })
        days = sorted(days, key=lambda d: str(d.get("date_et") or ""))
        # keep from week_start forward (about one week of closes)
        days = [d for d in days if str(d.get("date_et") or "") >= week_start][-14:]
    out = {
        "week_start_et": week_start,
        "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": days,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return out


_UNAUTH_RE = re.compile(
    r"(agent\s+(started|launched|ran)\s+headless|"
    r"without\s+ken\s+approval|"
    r"ken\s+approved\s*:\s*N\b|"
    r"\bunauthorized\b|"
    r"standing\s+order|"
    r"violat(?:ed|ion)|"
    r"process_guard\s+start|"
    r"fleet[- ]restart\s+(?:script|loop|via)|"
    r"HWND\s*=\s*0)",
    re.IGNORECASE,
)
_BREAKISH_RE = re.compile(
    r"\b(break|fail|CRIT|ISSUE|regress|stomp|wipe|re-?broke|still\s+broken)\b",
    re.IGNORECASE,
)


def _session_notes_path() -> Path | None:
    candidates = [ROOT / "Documentation" / "SESSION_NOTES.md"]
    if SIBLING.is_dir():
        candidates.append(SIBLING / "Documentation" / "SESSION_NOTES.md")
    best = None
    best_sz = -1
    for cand in candidates:
        if cand.is_file():
            try:
                sz = cand.stat().st_size
            except OSError:
                continue
            if sz > best_sz:
                best, best_sz = cand, sz
    return best


def _quality_metrics(
    fixes: list[dict[str, str]] | None,
    *,
    since_et: str,
    end_et: str | None = None,
    modules: Any = None,
) -> dict[str, Any]:
    """Unauthorized / churn / repeat-break from SESSION_NOTES (30d) + last_fixes."""
    from collections import Counter

    fixes = fixes or []
    end_et = end_et or datetime.now(ET).date().isoformat()
    unauthorized = 0
    module_hits: Counter[str] = Counter(modules or {})
    break_hits: Counter[str] = Counter()

    notes_path = _session_notes_path()
    if notes_path is not None:
        text = notes_path.read_text(encoding="utf-8", errors="replace")
        parts = re.split(r"(?=^#{2,3}\s+)", text, flags=re.MULTILINE)
        head_re = re.compile(r"^#{2,3}\s+(20\d{2}-\d{2}-\d{2})", re.MULTILINE)
        for part in parts:
            hm = head_re.match(part.strip())
            if not hm:
                continue
            day = hm.group(1)
            if day < since_et or day > end_et:
                continue
            if _UNAUTH_RE.search(part):
                unauthorized += 1
            if _BREAKISH_RE.search(part):
                for tok in _FILE_TOKEN_RE.findall(part):
                    name = tok.replace("\\", "/").split("/")[-1]
                    if name and len(name) < 64:
                        break_hits[name] += 1

    for fix in fixes:
        day = str(fix.get("date") or "")[:10]
        if day and (day < since_et or day > end_et):
            continue
        summary = str(fix.get("summary") or "")
        ken = str(fix.get("ken") or "Y").strip().upper()
        if ken in ("N", "NO", "0") or _UNAUTH_RE.search(summary):
            unauthorized += 1
        kind = str(fix.get("kind") or "")
        is_break = kind == "break" or bool(_BREAKISH_RE.search(summary))
        for tok in _FILE_TOKEN_RE.findall(summary):
            name = tok.replace("\\", "/").split("/")[-1]
            if not name or len(name) >= 64:
                continue
            module_hits[name] += 1
            if is_break:
                break_hits[name] += 1

    churn_n = sum(1 for c in module_hits.values() if c >= 3)
    repeat_n = sum(1 for c in break_hits.values() if c >= 2)
    top_churn = [{"name": n, "changes": int(c)} for n, c in module_hits.most_common(8) if c >= 3][:5]
    top_repeat = [{"name": n, "hits": int(c)} for n, c in break_hits.most_common(8) if c >= 2][:5]
    return {
        "unauthorized": int(unauthorized),
        "churn_files": int(churn_n),
        "repeat_break_files": int(repeat_n),
        "top_churn": top_churn,
        "top_repeat_breaks": top_repeat,
    }


def _fixes_metrics_richness(m: dict[str, Any] | None) -> int:
    if not isinstance(m, dict):
        return 0
    t = m.get("totals") or {}
    q = m.get("quality") or {}
    return (
        int(t.get("session_notes") or 0) * 20
        + int(t.get("modules_named") or 0) * 3
        + int(t.get("events") or 0)
        + int(q.get("churn_files") or t.get("churn_files") or 0) * 5
        + int(q.get("unauthorized") or t.get("unauthorized") or 0) * 8
        + int(q.get("repeat_break_files") or t.get("repeat_break_files") or 0) * 5
        + (10 if m.get("window_start_et") else 0)
    )


def _build_fixes_metrics(
    fixes: list[dict[str, str]] | None = None,
    *,
    month: str | None = None,
) -> dict[str, Any]:
    """Rolling last-30-calendar-day change density (not calendar month)."""
    from collections import Counter
    from datetime import timedelta

    now_et = datetime.now(ET)
    end = now_et.date()
    start = end - timedelta(days=29)
    since_et = start.isoformat()
    end_et = end.isoformat()

    modules: Counter[str] = Counter()
    note_days: Counter[str] = Counter()
    candidates = [ROOT / "Documentation" / "SESSION_NOTES.md"]
    if SIBLING.is_dir():
        candidates.append(SIBLING / "Documentation" / "SESSION_NOTES.md")
    notes_path = None
    notes_size = -1
    for cand in candidates:
        if cand.is_file():
            try:
                sz = cand.stat().st_size
            except OSError:
                continue
            if sz > notes_size:
                notes_path, notes_size = cand, sz
    head_re = re.compile(r"^#{2,3}\s+(20\d{2}-\d{2}-\d{2})", re.MULTILINE)
    if notes_path is not None:
        text = notes_path.read_text(encoding="utf-8", errors="replace")
        parts = re.split(r"(?=^#{2,3}\s+)", text, flags=re.MULTILINE)
        for part in parts:
            hm = head_re.match(part.strip())
            if not hm:
                continue
            day = hm.group(1)
            if day < since_et or day > end_et:
                continue
            note_days[day] += 1
            for tok in _FILE_TOKEN_RE.findall(part):
                name = tok.replace("\\", "/").split("/")[-1]
                if name and len(name) < 64:
                    modules[name] += 1

    fix_days: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    for fix in fixes or []:
        d = str(fix.get("date") or "")[:10]
        if not d or d < since_et or d > end_et:
            continue
        fix_days[d] += 1
        kinds[str(fix.get("kind") or "fix")] += 1
        for tok in _FILE_TOKEN_RE.findall(str(fix.get("summary") or "")):
            name = tok.replace("\\", "/").split("/")[-1]
            if name:
                modules[name] += 1

    daily = []
    cur = start
    peak_day = ""
    peak_count = 0
    while cur <= end:
        key = cur.isoformat()
        cnt = int(note_days.get(key, 0)) + int(fix_days.get(key, 0))
        daily.append({"date": key, "count": cnt})
        if cnt > peak_count:
            peak_count = cnt
            peak_day = key
        cur += timedelta(days=1)

    active = sum(1 for r in daily if r["count"] > 0)
    total_events = sum(r["count"] for r in daily)
    avg = round(total_events / active, 1) if active else 0.0
    top = [{"name": name, "changes": int(cnt)} for name, cnt in modules.most_common(5)]
    quality = _quality_metrics(
        fixes, since_et=since_et, end_et=end_et, modules=modules
    )
    return {
        "month": f"{start.isoformat()}_{end.isoformat()}",
        "window_start_et": since_et,
        "window_end_et": end_et,
        "label": f"Since {since_et[5:]}",
        "top_modules": top,
        "daily": daily,
        "kinds": dict(kinds),
        "quality": quality,
        "totals": {
            "session_notes": int(sum(note_days.values())),
            "fix_entries": int(sum(fix_days.values())),
            "events": int(total_events),
            "days_active": int(active),
            "modules_named": int(len(modules)),
            "peak_day": peak_day,
            "peak_count": int(peak_count),
            "avg_per_active_day": avg,
            "unauthorized": quality["unauthorized"],
            "churn_files": quality["churn_files"],
            "repeat_break_files": quality["repeat_break_files"],
        },
        "source": "SESSION_NOTES + last_fixes (rolling 30d)",
    }



def _symbol_win_loss(by_symbol: dict[str, Any] | None) -> tuple[int, int]:
    w = l = 0
    for _sym, pnl in (by_symbol or {}).items():
        p = float(pnl or 0)
        if p > 0.01:
            w += 1
        elif p < -0.01:
            l += 1
    return w, l


def _load_daily_board(date_et: str) -> dict[str, Any]:
    paths = [
        SIBLING / "Backtest" / "outputs" / f"live_four_traders_{date_et}.json",
        ROOT / "Backtest" / "outputs" / f"live_four_traders_{date_et}.json",
    ]
    raw: dict[str, Any] | None = None
    for p in paths:
        if p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                break
            except (OSError, json.JSONDecodeError):
                continue
    traders: list[dict[str, Any]] = []
    total_pnl = 0.0
    total_trades = 0
    total_winners = 0
    total_losers = 0
    label_map = {d["daily_key"]: d["short"] for d in LANE_DEFS if d.get("daily_key")}
    if raw:
        for key, block in raw.items():
            if key in ("session_date_et", "max_trade_loss_dollars", "ratchet") or not isinstance(block, dict):
                continue
            pnl = float(block.get("total_pnl") or 0)
            trades = int(block.get("trade_count") or 0)
            w, l = _symbol_win_loss(block.get("by_symbol"))
            total_pnl += pnl
            total_trades += trades
            total_winners += w
            total_losers += l
            traders.append({
                "id": key,
                "label": label_map.get(key, key),
                "pnl": round(pnl, 2),
                "trades": trades,
                "winners": w,
                "losers": l,
                "end_equity": block.get("end_equity"),
                "max_single_loss": block.get("max_single_loss"),
            })
    audit_path = SIBLING / "Backtest" / "outputs" / f"ema9_alpaca_audit_{date_et}.json"
    live_fifo = None
    if audit_path.is_file():
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            live_fifo = audit.get("live", {}).get("fifo_pnl")
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "date_et": date_et,
        "source": "Backtest/outputs/live_four_traders_{date}.json",
        "overall_pnl": round(total_pnl, 2),
        "total_trades": total_trades,
        "symbol_winners": total_winners,
        "symbol_losers": total_losers,
        "alpaca_ema9_live_fifo_pnl": live_fifo,
        "traders": sorted(traders, key=lambda t: t["label"]),
    }


def _best_practice_score(lanes: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """EMA9 fleet rubric â€” business lanes only; each gate scores independently."""
    biz = _business_lanes(lanes, cfg)
    n = len(biz) or 1
    proc_up = sum(1 for l in biz if l["process"]["status"] == "running")
    feeds_ok = sum(1 for l in biz if l["feed"]["status"] == "ok")
    lockouts = sum(1 for l in biz if l.get("daily_loss_lockout"))
    issues = cfg.get("open_issues") or []
    high_open = sum(1 for i in issues if i.get("severity") == "high")
    ver = cfg.get("verification") or {}

    def _pass(key: str) -> bool:
        return bool(ver.get(key))

    checks = [
        {"id": "unit_tests", "label": "Unit tests pass", "weight": 12,
         "score": 12 if _pass("unit_tests_last_pass") else 0,
         "detail": ver.get("unit_tests_last_pass") or "not run"},
        {"id": "post_deploy", "label": "Post-deploy verify", "weight": 12,
         "score": 12 if _pass("post_deploy_last_pass") else 0,
         "detail": ver.get("post_deploy_last_pass") or "not run"},
        {"id": "monitor_smoke", "label": "Monitor smoke test", "weight": 10,
         "score": 10 if _pass("monitor_smoke_last_pass") else 0,
         "detail": ver.get("monitor_smoke_last_pass") or "not run"},
        {"id": "process", "label": "CMA traders running", "weight": 14,
         "score": 14 if proc_up == n else round(14 * proc_up / n), "detail": f"{proc_up}/{n} up"},
        {"id": "feeds", "label": "CMA feeds fresh (<5m)", "weight": 14,
         "score": 14 if feeds_ok == n else round(14 * feeds_ok / n), "detail": f"{feeds_ok}/{n} OK"},
        {"id": "issues", "label": "No open high issues", "weight": 14,
         "score": 0 if high_open else 14, "detail": f"{len(issues)} open ({high_open} high)"},
        {"id": "release", "label": "Release notes verified", "weight": 10,
         "score": 10 if _pass("release_notes_verified") else 0,
         "detail": ver.get("release_notes_verified") or "not verified"},
        {"id": "eod", "label": "EOD / entry safeguards", "weight": 7,
         "score": 0 if any(i.get("id") == "EMA9-EOD-001" for i in issues) else 7,
         "detail": "EMA9-EOD-001 open" if any(i.get("id") == "EMA9-EOD-001" for i in issues) else "OK"},
        {"id": "lockout", "label": "No daily loss lockout", "weight": 7,
         "score": 0 if lockouts else 7, "detail": f"{lockouts} locked"},
    ]
    total = sum(c["score"] for c in checks)
    grade = "A" if total >= 90 else "B" if total >= 75 else "C" if total >= 60 else "D" if total >= 45 else "F"
    return {"score": total, "max": 100, "grade": grade, "checks": checks, "mode": "arc-fleet"}


def _inject_html_embed(payload: dict[str, Any]) -> None:
    """Embed JSON in HTML so file:// opens work (browser blocks local fetch)."""
    if not HTML_PATH.is_file():
        return
    html = HTML_PATH.read_text(encoding="utf-8")
    blob = json.dumps(payload, ensure_ascii=False)
    replacement = rf'\1window.__OPS_EMBED__={blob};\2'
    if EMBED_RE.search(html):
        html = EMBED_RE.sub(replacement, html, count=1)
    else:
        snippet = f'<script id="ops-embed">window.__OPS_EMBED__={blob};</script>\n'
        html = html.replace("</body>", snippet + "</body>")
    HTML_PATH.write_text(html, encoding="utf-8")


def _position_summary(lane: dict[str, Any]) -> tuple[int, float, float]:
    """Open position count, market value, and unrealized P/L from feed positions."""
    positions = lane.get("positions") or []
    count = 0
    amount = 0.0
    pos_pl = 0.0
    for pos in positions:
        qty = int(pos.get("qty") or 0)
        if qty <= 0:
            continue
        count += 1
        pos_pl += float(pos.get("unrealized_pl") or 0)
        if pos.get("market_value") is not None:
            amount += float(pos["market_value"])
        else:
            px = float(pos.get("current_price") or pos.get("entry_price") or 0)
            amount += qty * px
    if count == 0:
        count = int(lane.get("open_positions") or 0)
    return count, round(amount, 2), round(pos_pl, 2)


def _lane_open_positions(lane: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for pos in lane.get("positions") or []:
        sym = str(pos.get("symbol") or "").strip()
        qty = int(pos.get("qty") or 0)
        if not sym or qty <= 0:
            continue
        entry_px = pos.get("entry_price")
        current_px = pos.get("current_price")
        out.append({
            "symbol": sym,
            "qty": qty,
            "entry_price": round(float(entry_px), 4) if entry_px is not None else None,
            "current_price": round(float(current_px), 4) if current_px is not None else None,
            "pnl": round(float(pos.get("unrealized_pl") or 0), 2),
        })
    out.sort(key=lambda r: abs(r["pnl"]), reverse=True)
    return out


def _session_fill_count(activity: list[dict[str, Any]], session_et: str) -> int:
    """Count BUY/SELL fills on session_et (any fill = lane traded)."""
    return sum(1 for _ in _fifo_fill_events(activity, session_et))


def _session_closed_trip_count(activity: list[dict[str, Any]], session_et: str) -> int:
    trips = _closed_trips_from_activity(activity, "")
    n = 0
    for t in trips:
        ts = str(t.get("timestamp_utc") or "")
        if not ts:
            continue
        try:
            raw = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
            day = datetime.fromisoformat(raw).astimezone(ET).date().isoformat()
        except ValueError:
            continue
        if day == session_et:
            n += 1
    return n


def _in_rth_alert_window(now: datetime | None = None) -> bool:
    """Flash idle traders after 09:45 ET through 15:55 ET (skip open noise)."""
    et = now.astimezone(ET) if now is not None else datetime.now(tz=ET)
    if et.weekday() >= 5:
        return False
    minutes = et.hour * 60 + et.minute
    return (9 * 60 + 45) <= minutes <= (15 * 60 + 55)


def _lane_key_for_eod(lane_id: str) -> str:
    lid = str(lane_id or "").lower()
    if "038" in lid:
        return "038"
    if "418" in lid:
        return "418"
    if "alpaca" in lid or "871" in lid or "arc_live" in lid:
        return "871"
    return ""


def _signal_entry_snapshot(lane: dict[str, Any]) -> dict[str, Any]:
    """Count live signal actions/outcomes for entry line-of-sight."""
    raw = lane.get("signals")
    rows: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        rows = [v for v in raw.values() if isinstance(v, dict)]
    elif isinstance(raw, list):
        rows = [v for v in raw if isinstance(v, dict)]
    enter_n = 0
    blocked: dict[str, int] = {}
    blocked_syms: list[str] = []
    for row in rows:
        action = str(row.get("action") or "")
        outcome = str(row.get("outcome") or "").upper()
        sym = str(row.get("symbol") or "").upper()
        if action in ("enter_long", "enter_short"):
            enter_n += 1
            if outcome.startswith("BLOCKED"):
                blocked[outcome] = int(blocked.get(outcome) or 0) + 1
                if sym:
                    blocked_syms.append(f"{sym}:{outcome.replace('BLOCKED_', '')}")
    return {
        "enter_signals": enter_n,
        "blocked_by_outcome": blocked,
        "blocked_symbols": blocked_syms[:8],
    }


def _lane_trading_alert(
    lane: dict[str, Any],
    *,
    session_et: str,
    open_n: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Operator line-of-sight: can this lane place new entries right now?

    entries_status:
      DOWN | OUT_OF_WINDOW | BLOCKED | ARMED | READY | QUIET
    """
    proc = str((lane.get("process") or {}).get("status") or "")
    running = proc == "running"
    activity = lane.get("activity_log") or []
    fills = _session_fill_count(activity, session_et)
    closed = _session_closed_trip_count(activity, session_et)
    st = _load_lane_trade_state(str(lane.get("id") or ""))
    gate = st.get("entry_profit_gate") if isinstance(st.get("entry_profit_gate"), dict) else {}
    waiting_n = 0
    skipped_n = 0
    pending_syms: list[str] = []
    for k, row in gate.items():
        if not isinstance(row, dict):
            continue
        sym_u = str(k).upper()
        st_s = str(row.get("status") or "")
        if st_s == "skipped":
            skipped_n += 1
        elif st_s in ("waiting", "suspended", ""):
            waiting_n += 1
            if len(pending_syms) < 8:
                pending_syms.append(sym_u)
    pending = waiting_n + skipped_n
    stats = st.get("entry_gate_stats") if isinstance(st.get("entry_gate_stats"), dict) else {}
    if str(stats.get("session_et") or "") != session_et:
        stats = {}
    arms = int(stats.get("arms") or 0)
    suspends = int(stats.get("suspends") or 0)
    skips = int(stats.get("skips") or 0)
    allows = int(stats.get("allows") or 0)
    in_window = _in_rth_alert_window(now)
    sig_snap = _signal_entry_snapshot(lane)
    enter_n = int(sig_snap.get("enter_signals") or 0)
    blocked_map = sig_snap.get("blocked_by_outcome") or {}
    blocked_syms = sig_snap.get("blocked_symbols") or []

    hard: list[str] = []
    if not running:
        entries_status = "DOWN"
        hard.append("engine down")
    elif bool(lane.get("daily_loss_lockout")):
        entries_status = "BLOCKED"
        hard.append("daily loss lockout")
    else:
        try:
            from ema9_eod import lane_entries_blocked

            key = _lane_key_for_eod(str(lane.get("id") or ""))
            if key and lane_entries_blocked(key):
                hard.append(f"lane override ({key})")
        except Exception:
            pass
        cool = st.get("symbol_loss_cooldown") if isinstance(st.get("symbol_loss_cooldown"), dict) else {}
        cool_n = len(cool) if isinstance(cool, dict) else 0
        if cool_n:
            hard.append(f"cooldown x{cool_n}")
        if pending > 0:
            hard.append(f"gate pending {pending}: {', '.join(pending_syms)}")
        if enter_n > 0 and blocked_map:
            parts = [f"{k.replace('BLOCKED_', '')}Ã—{v}" for k, v in sorted(blocked_map.items())]
            hard.append("signal blocked " + ", ".join(parts[:4]))
            if blocked_syms:
                hard.append("syms " + ", ".join(blocked_syms[:4]))
        if not in_window:
            entries_status = "OUT_OF_WINDOW"
            hard.append("outside RTH alert window")
        elif hard:
            entries_status = "BLOCKED"
        elif waiting_n > 0 or enter_n > 0:
            entries_status = "ARMED"
        elif fills == 0 and open_n <= 0:
            entries_status = "QUIET"
            hard.append("no fills today (strategy quiet or missed)")
        else:
            entries_status = "READY"

    idle = bool(running and in_window and fills == 0 and open_n <= 0)
    gate_blocked = bool(waiting_n > 0 or (skips > 0 and allows == 0 and fills == 0))
    alert = bool(
        entries_status in ("DOWN", "BLOCKED", "QUIET", "OUT_OF_WINDOW")
        or (running and gate_blocked and in_window)
    )
    if arms > 0 and allows == 0 and fills == 0 and "gate" not in " ".join(hard).lower():
        hard.append(f"gate armed x{arms}, 0 allows")
    if skips > 0 and allows == 0:
        hard.append(f"gate skipped x{skips}")
    reason = "; ".join(hard) if hard else (
        "entries ok" if entries_status in ("READY", "ARMED") else ""
    )
    return {
        "alert": alert,
        "idle": idle,
        "gate_blocked": gate_blocked,
        "reason": reason,
        "entries_status": entries_status,
        "session_fills": fills,
        "session_closed_trips": closed,
        "gate_pending": pending,
        "gate_pending_symbols": pending_syms,
        "gate_arms": arms,
        "gate_suspends": suspends,
        "gate_skips": skips,
        "gate_allows": allows,
        "enter_signals": enter_n,
        "blocked_symbols": blocked_syms,
    }


def _build_live_board(
    lanes: list[dict[str, Any]],
    cfg: dict[str, Any],
    session_date: str,
) -> dict[str, Any]:
    """Live session P/L â€” 3 EMA lanes (038 / 418 / Alpaca)."""
    rows: list[dict[str, Any]] = []
    quote_feeds: dict[str, str] = {}
    alert_n = 0
    for lane in _business_lanes(lanes, cfg):
        lane_id = str(lane["id"])
        pl = float(lane.get("daily_pl") or 0)
        open_n, open_amt, pos_pl = _position_summary(lane)
        quotes_file = POSITION_QUOTES_FILES.get(lane_id)
        if quotes_file:
            quote_feeds[lane_id] = quotes_file
        trading = _lane_trading_alert(
            lane, session_et=session_date, open_n=int(open_n or 0)
        )
        if trading.get("alert"):
            alert_n += 1
        rows.append({
            "id": lane_id,
            "label": _business_label(lane_id, lane, cfg),
            "pl": round(pl, 2),
            "position_pl": pos_pl,
            "accent": lane.get("accent"),
            "open_positions": open_n,
            "open_amount": open_amt,
            "positions": _lane_open_positions(lane),
            "quotes_file": quotes_file,
            "trading_alert": bool(trading.get("alert")),
            "idle": bool(trading.get("idle")),
            "gate_blocked": bool(trading.get("gate_blocked")),
            "alert_reason": trading.get("reason") or "",
            "entries_status": trading.get("entries_status") or "",
            "session_fills": int(trading.get("session_fills") or 0),
            "session_closed_trips": int(trading.get("session_closed_trips") or 0),
            "gate_pending": int(trading.get("gate_pending") or 0),
            "gate_pending_symbols": trading.get("gate_pending_symbols") or [],
            "gate_arms": int(trading.get("gate_arms") or 0),
            "gate_suspends": int(trading.get("gate_suspends") or 0),
            "gate_skips": int(trading.get("gate_skips") or 0),
            "gate_allows": int(trading.get("gate_allows") or 0),
            "enter_signals": int(trading.get("enter_signals") or 0),
            "blocked_symbols": trading.get("blocked_symbols") or [],
            "process_status": str((lane.get("process") or {}).get("status") or ""),
        })
    marks = _shared_marks_by_symbol(lanes, cfg)
    for row in rows:
        for pos in row.get("positions") or []:
            s = str(pos.get("symbol") or "").strip().upper()
            if s in marks:
                pos["current_price"] = marks[s]
    overall = round(sum(r["pl"] for r in rows), 2)
    return {
        "session_date_et": session_date,
        "overall_pl": overall,
        "quote_feeds": quote_feeds,
        "quote_poll_sec": 2,
        "shared_quotes": marks,
        "trading_alert_count": alert_n,
        "rows": sorted(rows, key=lambda r: -abs(r["pl"])),
    }


def build_monitor_payload() -> dict[str, Any]:
    cfg = _load_config()
    session = _today_et()
    board_date = str(cfg.get("daily_board_date_et") or session)
    rows = list_win32_processes(refresh=True)
    lanes = [_build_lane(d, rows, session_et=session) for d in LANE_DEFS]

    trader_lanes = [l for l in lanes if l.get("arch_kind") == "trader"]
    biz_lanes = _business_lanes(lanes, cfg)
    proc_up = sum(1 for l in biz_lanes if l["process"]["status"] == "running")
    feeds_ok = sum(1 for l in biz_lanes if l["feed"]["status"] == "ok")
    biz_n = len(biz_lanes) or 1
    live_pl = round(sum(float(l.get("daily_pl") or 0) for l in biz_lanes), 2)
    summary = {
        "lanes_total": len(lanes),
        "process_running": proc_up,
        "process_total": biz_n,
        "feeds_ok": feeds_ok,
        "feeds_total": biz_n,
        "feeds_stale": sum(1 for l in biz_lanes if l["feed"]["status"] == "stale"),
        "total_daily_pl": live_pl,
        "session_date_et": session,
    }
    cap_audit = _build_cap_audit(lanes, cfg, session)
    summary["cap_breach_count"] = cap_audit["count"]
    last_fixes = _parse_last_fixes(60, cfg)
    balance_history = _update_balance_history(biz_lanes, session)

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "version": VERSION,
        "session_date_et": session,
        "refresh_sec": 2,
        "overall_health": "ok" if proc_up >= biz_n and feeds_ok >= biz_n else "warn",
        "summary": summary,
        "env_health": _build_architecture(lanes, {**summary, "cap_audit": cap_audit}, cfg),
        "api_health": _build_api_health(biz_lanes, summary),
        "best_practice": _best_practice_score(lanes, cfg),
        "last_fixes": last_fixes,
        "fixes_metrics": _build_fixes_metrics(last_fixes),
        "balance_history": balance_history,
        "live_board": _build_live_board(lanes, cfg, session),
        "cap_audit": cap_audit,
        "likelihood_blocks": _build_likelihood_blocks(session),
        "trades": _build_trades(lanes, cfg, cap_audit=cap_audit),
        "daily_board": _load_daily_board(board_date),
        "costs": cfg.get("costs") or {},
        "open_issues": cfg.get("open_issues") or [],
        "lanes": lanes,
    }



def _write_last_fixes_sidecar(fixes: list[dict[str, str]] | None) -> None:
    """Sidecar survives Live ops JSON republish that truncates last_fixes."""
    if not isinstance(fixes, list):
        return
    LAST_FIXES_PATH.parent.mkdir(parents=True, exist_ok=True)
    LAST_FIXES_PATH.write_text(json.dumps({"last_fixes": fixes}, indent=2), encoding="utf-8")


def _write_balance_history_sidecar(hist: dict[str, Any] | None) -> None:
    """Sidecar survives Live ops JSON republish that drops balance_history."""
    if not isinstance(hist, dict) or not isinstance(hist.get("days"), list):
        return
    if not hist["days"]:
        return
    BALANCE_HISTORY_SIDECAR.parent.mkdir(parents=True, exist_ok=True)
    BALANCE_HISTORY_SIDECAR.write_text(json.dumps(hist, indent=2), encoding="utf-8")


def _last_fixes_richness(fixes: Any) -> int:
    if not isinstance(fixes, list) or not fixes:
        return 0
    days = {str(f.get("date") or "")[:10] for f in fixes if isinstance(f, dict)}
    breaks = sum(1 for f in fixes if isinstance(f, dict) and str(f.get("kind") or "") == "break")
    return len(fixes) * 3 + len(days) * 15 + breaks * 5


def _write_fixes_metrics_sidecar(metrics: dict[str, Any] | None) -> None:
    """Sidecar survives Live ops JSON republish that omits fixes_metrics."""
    if not isinstance(metrics, dict):
        return
    FIXES_METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    FIXES_METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def publish_monitor_payload(payload: dict[str, Any] | None = None, *, upload: bool = True) -> dict[str, Any]:
    """Write ops JSON + HTML embed; optionally upload to S3."""
    payload = payload or build_monitor_payload()
    # Keep richer 30d quality metrics if a thin republish would wipe them.
    try:
        prior = json.loads(OUT_PATH.read_text(encoding="utf-8")) if OUT_PATH.is_file() else {}
    except (OSError, json.JSONDecodeError):
        prior = {}
    if isinstance(payload, dict) and isinstance(prior, dict):
        new_fm = payload.get("fixes_metrics")
        old_fm = prior.get("fixes_metrics")
        if _fixes_metrics_richness(old_fm) > _fixes_metrics_richness(new_fm):
            payload["fixes_metrics"] = old_fm
        # last_fixes richness — prevent curated-only Aug wipe (gap 08-02 -> 07-28)
        new_lf = payload.get("last_fixes")
        old_lf = prior.get("last_fixes")
        if _last_fixes_richness(old_lf) > _last_fixes_richness(new_lf):
            payload["last_fixes"] = old_lf
        # Keep 5-day balance history if a thin republish omits it
        new_bh = payload.get("balance_history") if isinstance(payload.get("balance_history"), dict) else {}
        old_bh = prior.get("balance_history") if isinstance(prior.get("balance_history"), dict) else {}
        new_days = new_bh.get("days") if isinstance(new_bh.get("days"), list) else []
        old_days = old_bh.get("days") if isinstance(old_bh.get("days"), list) else []
        if len(old_days) > len(new_days):
            payload["balance_history"] = old_bh
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _write_fixes_metrics_sidecar(payload.get("fixes_metrics") if isinstance(payload, dict) else None)
    _write_last_fixes_sidecar(payload.get("last_fixes") if isinstance(payload, dict) else None)
    _write_balance_history_sidecar(payload.get("balance_history") if isinstance(payload, dict) else None)
    _inject_html_embed(payload)
    if upload:
        upload_monitor_payload(payload)
    return payload


def refresh_ops_monitor_throttled(*, force: bool = False, upload: bool = True) -> bool:
    """Rebuild ops monitor when a BAR lane feed publishes (throttled)."""
    global _last_ops_refresh_mono
    if os.environ.get("OPS_MONITOR_REFRESH", "1").strip().lower() in ("0", "false", "no"):
        return False
    now = time.monotonic()
    if not force and now - _last_ops_refresh_mono < OPS_REFRESH_MIN_SEC:
        return False
    try:
        publish_monitor_payload(upload=upload)
    except Exception:
        return False
    _last_ops_refresh_mono = now
    return True


def upload_monitor_payload(payload: dict[str, Any]) -> None:
    """Push live ops JSON to S3 so sweetstrategytrader.com refresh stays current."""
    bucket = os.environ.get("DASHBOARD_S3_BUCKET", "sweetstrategytrader.com").strip()
    if not bucket:
        return
    from schwab_live_dashboard_publish import upload_s3

    upload_s3(
        payload,
        key=os.environ.get("MONITOR_S3_KEY", "trader-ops-monitor.json"),
        quiet=True,
    )
    # Day reject file — survives in-memory old publish (v2.7.89) wiping api_health.rejects.
    if OPS_REJECT_DAY_PATH.is_file():
        try:
            day = json.loads(OPS_REJECT_DAY_PATH.read_text(encoding="utf-8"))
            upload_s3(day, key="ops-session-rejects.json", quiet=True)
        except Exception:
            pass
    # Latest Fixes metrics — survives Live ops JSON without fixes_metrics.
    if FIXES_METRICS_PATH.is_file():
        try:
            fm = json.loads(FIXES_METRICS_PATH.read_text(encoding="utf-8"))
            upload_s3(fm, key="fixes-metrics.json", quiet=True)
        except Exception:
            pass
    if LAST_FIXES_PATH.is_file():
        try:
            lf = json.loads(LAST_FIXES_PATH.read_text(encoding="utf-8"))
            upload_s3(lf, key="last-fixes.json", quiet=True)
        except Exception:
            pass
    if BALANCE_HISTORY_SIDECAR.is_file():
        try:
            bh = json.loads(BALANCE_HISTORY_SIDECAR.read_text(encoding="utf-8"))
            upload_s3(bh, key="balance-history.json", quiet=True)
        except Exception:
            pass
    elif _balance_history_path().is_file():
        try:
            bh = json.loads(_balance_history_path().read_text(encoding="utf-8"))
            upload_s3(bh, key="balance-history.json", quiet=True)
        except Exception:
            pass


def main() -> int:
    import time

    parser = argparse.ArgumentParser(description="Publish trader ops monitor JSON")
    parser.add_argument(
        "--upload",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="upload JSON to S3 after each write (default: on)",
    )
    parser.add_argument("--loop", type=int, default=0, metavar="SEC")
    parser.add_argument("--pulse", action="store_true", help="update one console status line in loop mode")
    args = parser.parse_args()

    while True:
        try:
            payload = publish_monitor_payload(upload=args.upload)
        except Exception as exc:
            if args.pulse and args.loop > 0:
                print()
            print(f"Publish failed: {exc}")
            return 1
        bp = payload["best_practice"]["score"]
        msg = (
            f"{payload['generated_at']}  v{VERSION}  wrote {OUT_PATH.name}  "
            f"BP {bp}/100  board {payload['daily_board']['date_et']}"
        )
        if args.pulse and args.loop > 0:
            print("\r" + msg, end="", flush=True)
        else:
            print(msg)
        if args.loop <= 0:
            if args.pulse:
                print()
            break
        time.sleep(max(1, args.loop))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
