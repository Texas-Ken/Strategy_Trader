"""Unit tests for Scripts/trader_ops_monitor_publish.py"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
PUBLISH_PY = ROOT / "Scripts" / "trader_ops_monitor_publish.py"


def _load():
    spec = importlib.util.spec_from_file_location("trader_ops_monitor_publish", PUBLISH_PY)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    sys.path.insert(0, str(ROOT / "Scripts"))
    spec.loader.exec_module(mod)
    return mod


def _lane(feed_status: str = "stale", proc: str = "stopped") -> dict:
    return {
        "id": "alpaca_live",
        "short": "Alpaca Live",
        "broker": "alpaca",
        "health": "warn",
        "feed": {"status": feed_status},
        "process": {"status": proc, "pid": 123 if proc == "running" else None},
        "daily_loss_lockout": False,
        "errors": [],
        "accent": "#38bdf8",
        "arch_kind": "trader",
    }


def test_best_practice_partial_when_verification_missing():
    mod = _load()
    lanes = []
    for lid in mod.DEFAULT_BUSINESS_LANE_IDS:
        lane = _lane("ok", "running")
        lane["id"] = lid
        lane["arch_kind"] = "trader" if "038" in lid else "feed"
        lanes.append(lane)
    cfg = {
        "business_lane_ids": list(mod.DEFAULT_BUSINESS_LANE_IDS),
        "open_issues": [],
        "verification": {},
    }
    bp = mod._best_practice_score(lanes, cfg)
    assert bp["score"] > 0, bp
    assert bp["grade"] != "F", bp


def test_best_practice_all_gates_pass():
    mod = _load()
    lanes = []
    for lid in mod.DEFAULT_BUSINESS_LANE_IDS:
        lane = _lane("ok", "running")
        lane["id"] = lid
        lane["arch_kind"] = "trader" if "038" in lid else "feed"
        lanes.append(lane)
    cfg = {
        "business_lane_ids": list(mod.DEFAULT_BUSINESS_LANE_IDS),
        "open_issues": [],
        "verification": {
            "unit_tests_last_pass": "2026-06-28",
            "post_deploy_last_pass": "2026-06-28",
            "monitor_smoke_last_pass": "2026-06-28",
            "release_notes_verified": "2026-06-28",
        },
    }
    bp = mod._best_practice_score(lanes, cfg)
    assert bp["score"] >= 90, bp


def test_architecture_three_traders_two_feeds():
    mod = _load()
    lanes = []
    specs = [
        ("alpaca_live", "trader", "running"),
        ("schwab_038", "trader", "stopped"),
        ("schwab_038_ema9", "trader", "running"),
        ("schwab_418", "feed", "stopped"),
        ("alpaca_ema9", "feed", "stopped"),
    ]
    for lid, kind, proc in specs:
        lane = _lane("stale", proc)
        lane["id"] = lid
        lane["short"] = lid
        lane["arch_kind"] = kind
        lane["errors"] = []
        lane["accent"] = "#fff"
        if lid in ("alpaca_live", "schwab_038"):
            lane["retired"] = True
        lanes.append(lane)
    arch = mod._build_architecture(lanes, {"process_running": 2, "feeds_ok": 1, "total_daily_pl": 1.21}, {})
    assert len(arch["left"]["traders"]) == 1
    assert len(arch["left"]["feeds"]) == 2
    assert len(arch["pipeline"]) == 4
    assert arch["pipeline"][0]["id"] == "trade_analyzer"
    assert arch["pipeline"][0].get("metrics")
    assert all(n.get("status") for n in arch["left"]["traders"])


def test_trades_open_and_closed():
    mod = _load()
    lanes = [
        {
            "id": "schwab_038_ema9",
            "short": "Schwab 038 EMA9", "arch_kind": "trader",
            "positions": [
                {
                    "symbol": "AAPL",
                    "qty": 10,
                    "side": "long",
                    "entry_price": 200.0,
                    "current_price": 201.21,
                    "unrealized_pl": 1.21,
                }
            ],
            "activity_log": [
                {"event": "BUY", "symbol": "AAPL", "qty": 10, "price": 200.0, "status": "FILLED",
                 "timestamp_utc": "2026-07-15T14:00:00Z"},
                {"event": "SELL", "symbol": "AAPL", "qty": 10, "price": 210.0, "status": "FILLED",
                 "timestamp_utc": "2026-07-15T15:00:00Z"},
            ],
        },
        {"short": "Alpaca Live", "arch_kind": "trader", "positions": [], "activity_log": []},
    ]
    cap = {"session_date_et": "2026-07-15", "count": 0}
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "Dashboard").mkdir()
        with patch.object(mod, "ROOT", root):
            trades = mod._build_trades(lanes, {"business_lane_ids": ["schwab_038_ema9"]}, cap_audit=cap)
    assert len(trades["open"]) == 1
    assert trades["open"][0]["current_price"] == 201.21
    assert trades["open"][0]["pnl"] == round((201.21 - 200.0) * 10, 2)  # shared-mark P/L
    assert trades["open"][0]["entry_price"] == 200.0
    assert trades["open"][0]["lane_id"] == "schwab_038_ema9"
    assert "closed" in trades
    assert trades["closed"][0]["entry_price"] == 200.0
    assert trades["closed"][0]["exit_price"] == 210.0


def test_trades_symbol_name_from_bar_labels():
    """Name column resolves via BAR_SYMBOL_LABELS when feed symbol_labels is stale/empty."""
    mod = _load()
    lanes = [
        {
            "id": "schwab_038_ema9",
            "short": "038 BAR",
            "arch_kind": "trader",
            "symbol_labels": {},  # stale/empty feed map (prior basket)
            "positions": [
                {
                    "symbol": "YMM",
                    "qty": 25,
                    "entry_price": 9.0,
                    "current_price": 9.1,
                    "unrealized_pl": 2.5,
                }
            ],
            "activity_log": [
                {
                    "event": "BUY",
                    "symbol": "AMPG",
                    "qty": 34,
                    "price": 6.83,
                    "status": "FILLED",
                    "timestamp_utc": "2026-07-17T13:00:00Z",
                },
                {
                    "event": "SELL",
                    "symbol": "AMPG",
                    "qty": 34,
                    "price": 6.86,
                    "status": "FILLED",
                    "timestamp_utc": "2026-07-17T14:00:00Z",
                    "detail": "LIMIT · SELL",
                },
                {
                    "event": "BUY",
                    "symbol": "TGB",
                    "qty": 34,
                    "price": 6.815,
                    "status": "FILLED",
                    "timestamp_utc": "2026-07-17T13:30:00Z",
                },
                {
                    "event": "SELL",
                    "symbol": "TGB",
                    "qty": 34,
                    "price": 6.7809,
                    "status": "FILLED",
                    "timestamp_utc": "2026-07-17T14:05:00Z",
                    "detail": "MARKET · SELL",
                },
            ],
        },
    ]
    cfg = {"business_lane_ids": ["schwab_038_ema9"]}
    cap = {"session_date_et": "2026-07-17", "count": 0}
    trades = mod._build_trades(lanes, cfg, cap_audit=cap)
    assert trades["open"][0]["symbol_name"] == "Full Truck Alliance"
    closed_by_sym = {r["symbol"]: r["symbol_name"] for r in trades["closed"]}
    assert closed_by_sym["AMPG"] == "AmpliTech Group"
    assert closed_by_sym["TGB"] == "Taseko Mines"


def test_cap_audit_pipeline_and_trades():
    mod = _load()
    lanes = [
        {
            "id": "schwab_038_ema9",
            "short": "Schwab 038 BAR",
            "arch_kind": "trader",
            "positions": [],
            "activity_log": [
                {
                    "event": "BUY",
                    "symbol": "AMPG",
                    "qty": 8,
                    "price": 6.7451,
                    "status": "FILLED",
                    "timestamp_utc": "2026-07-15T18:05:04Z",
                },
                {
                    "event": "SELL",
                    "symbol": "AMPG",
                    "qty": 8,
                    "price": 6.6,
                    "status": "FILLED",
                    "timestamp_utc": "2026-07-15T18:45:28Z",
                    "detail": "STOP · SELL",
                },
            ],
        },
    ]
    cfg = {"business_lane_ids": ["schwab_038_ema9"]}
    cap = mod._build_cap_audit(lanes, cfg, "2026-07-15")
    assert cap["count"] == 1
    assert cap["breaches"][0]["symbol"] == "AMPG"
    trades = mod._build_trades(lanes, cfg, cap_audit=cap)
    assert trades["cap_breach_count"] == 1
    assert trades["closed"][0]["cap_breach"] is True
    cards = mod._build_pipeline_cards(
        lanes,
        cfg,
        {"session_date_et": "2026-07-15", "cap_audit": cap},
    )
    exit_card = next(c for c in cards if c["id"] == "trade_exit")
    cap_row = next(m for m in exit_card["metrics"] if m["k"] == "Cap audit")
    assert "1 breach" in cap_row["v"]
    assert cap_row.get("tone") == "warn"


def test_analyzer_pipeline_metrics():
    mod = _load()
    lane = {
        "id": "schwab_418_ema9",
        "session_stats": {
            "analyzer_timing": {
                "formulation_ms": 420.0,
                "ema_calc_ms": 180.0,
                "signal_delay_ms": 240.0,
                "readiness_pct": 92.0,
                "error_rate_pct": 8.3,
                "symbol_count": 12,
                "ready_count": 11,
                "error_count": 1,
            }
        },
    }
    metrics = mod._analyzer_pipeline_metrics([lane])
    assert metrics[0] == {"k": "Formulation Time", "v": "0.42 s"}
    assert metrics[1] == {"k": "Signal Calculation", "v": "0.18 s"}
    assert metrics[2] == {"k": "Signal Delay", "v": "0.24 s", "tone": "ok"}
    assert metrics[3] == {"k": "Readiness Index", "v": "92 %"}
    assert metrics[4] == {"k": "Error Rate", "v": "8.3 %", "tone": "bad"}


def test_analyzer_pipeline_metrics_bar_feed_shape():
    """BAR publishers emit scan_count + formulation_ms_avg (legacy merge expected symbol_count)."""
    mod = _load()
    lane = {
        "id": "schwab_418_ema9",
        "session_stats": {
            "buy_signals": 0,
            "sell_signals": 0,
            "hold_signals": 10,
            "analyzer_timing": {
                "formulation_ms_avg": 83.1,
                "scan_count": 10,
            },
        },
    }
    metrics = mod._analyzer_pipeline_metrics([lane])
    assert metrics[0] == {"k": "Formulation Time", "v": "0.08 s"}
    assert metrics[1] == {"k": "Signal Calculation", "v": "0.08 s"}
    assert metrics[2] == {"k": "Signal Delay", "v": "—"}
    assert metrics[3] == {"k": "Readiness Index", "v": "100 %"}
    assert metrics[4] == {"k": "Error Rate", "v": "0.0 %", "tone": "ok"}


def test_analyzer_bar_feed_operational_status():
    mod = _load()
    lanes = [
        {
            "id": "schwab_418_ema9",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "errors": [],
            "session_stats": {
                "hold_signals": 10,
                "analyzer_timing": {"formulation_ms_avg": 83.1, "scan_count": 10},
            },
        },
        {
            "id": "schwab_038_ema9",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "errors": [],
            "session_stats": {
                "hold_signals": 7,
                "analyzer_timing": {"formulation_ms_avg": 58.7, "scan_count": 7},
            },
        },
    ]
    cards = mod._build_pipeline_cards(
        lanes,
        {"business_lane_ids": ["schwab_418_ema9", "schwab_038_ema9"]},
        {"session_date_et": "2026-07-13", "total_daily_pl": 0.0},
    )
    analyzer = next(c for c in cards if c["id"] == "trade_analyzer")
    assert analyzer["status"] == "OPERATIONAL"
    assert analyzer["health"] == "ok"


def test_analyzer_does_not_treat_feed_age_as_api_latency():
    mod = _load()
    lane = {
        "id": "schwab_038_ema9",
        "broker": "schwab",
        "feed": {"status": "stale", "age_sec": 99999.0},
        "session_stats": {},
    }
    metrics = mod._analyzer_pipeline_metrics([lane])
    assert metrics[0]["v"] == "—"


def test_entry_exit_tech_metrics():
    mod = _load()
    lane = {
        "id": "schwab_038_ema9",
        "broker": "schwab",
        "recent_orders": [
            {"timestamp_utc": "2026-06-28T14:00:00Z", "action": "ORDER", "status": "FILLED", "order_id": "1"},
            {"timestamp_utc": "2026-06-28T14:00:05Z", "action": "BUY", "status": "FILLED", "symbol": "AAPL", "order_id": "2"},
            {"timestamp_utc": "2026-06-28T14:05:00Z", "action": "SELL", "status": "FILLED", "symbol": "AAPL", "order_type": "STOP", "order_id": "3"},
            {"timestamp_utc": "2026-06-28T14:05:00Z", "action": "SELL", "status": "FILLED", "symbol": "AAPL", "order_type": "LIMIT", "order_id": "4"},
        ],
        "activity_log": [
            {"timestamp_utc": "2026-06-28T14:00:05Z", "event": "BUY", "status": "FILLED", "symbol": "AAPL", "order_id": "2"},
        ],
        "process": {"status": "running"},
        "feed": {"status": "ok"},
    }
    placed, lat, rej = mod._entry_tech([lane], "2026-06-28")
    assert placed == "1"
    assert lat == "5.00 s"
    assert rej == "0"
    sells, profit, mod, xrej = mod._exit_tech([lane], "2026-06-28")
    assert sells == "2"
    assert profit == "1.0"
    assert xrej == "0"


def test_exit_sells_integer_from_activity():
    mod = _load()
    lane = {
        "id": "schwab_038_ema9",
        "recent_orders": [],
        "activity_log": [
            {"timestamp_utc": "2026-07-06T14:06:17Z", "event": "SELL", "status": "FILLED", "symbol": "FRSH", "detail": "MARKET · SELL"},
            {"timestamp_utc": "2026-07-06T15:10:51Z", "event": "SELL", "status": "FILLED", "symbol": "FRSH", "detail": "LIMIT · SELL"},
        ],
    }
    sells, profit, _, _ = mod._exit_tech([lane], "2026-07-06")
    assert sells == "2"
    assert profit == "1.0"


def test_sell_count_ignores_stale_recent_orders_without_activity():
    mod = _load()
    lane = {
        "id": "schwab_418_ema9",
        "recent_orders": [
            {
                "timestamp_utc": "2026-07-02T19:50:03Z",
                "action": "SELL",
                "status": "FILLED",
                "symbol": "APPS",
                "order_type": "MARKET",
                "order_id": "old",
            },
        ],
        "activity_log": [],
    }
    sells, _, _, _ = mod._exit_tech([lane], "2026-07-06")
    assert sells == "0"


def test_entry_rejects_skip_bracket_cascade():
    mod = _load()
    lane = {
        "id": "schwab_418_ema9",
        "recent_orders": [
            {"timestamp_utc": "2026-06-30T15:31:38Z", "action": "BUY", "status": "REJECTED", "symbol": "QH", "order_type": "MARKET"},
            {"timestamp_utc": "2026-06-30T15:31:38Z", "action": "ORDER", "status": "REJECTED", "symbol": ""},
            {"timestamp_utc": "2026-06-30T15:31:38Z", "action": "SELL", "status": "REJECTED", "symbol": "QH", "order_type": "STOP"},
            {"timestamp_utc": "2026-06-30T15:31:38Z", "action": "SELL", "status": "REJECTED", "symbol": "QH", "order_type": "LIMIT"},
        ],
        "activity_log": [],
    }
    _, _, rej = mod._entry_tech([lane], "2026-06-30")
    assert rej == "0"
    _, _, _, xrej = mod._exit_tech([lane], "2026-06-30")
    assert xrej == "0"


def test_entry_placed_from_activity_log():
    mod = _load()
    lanes = [
        {
            "id": "schwab_418_ema9",
            "recent_orders": [],
            "activity_log": [
                {"timestamp_utc": "2026-06-30T15:01:40Z", "event": "BUY", "status": "FILLED", "symbol": "RKLZ", "order_id": "a"},
            ],
        },
        {
            "id": "alpaca_ema9",
            "broker": "alpaca",
            "recent_orders": [],
            "api_metrics": {"by_broker": {"alpaca": {"trade": {"count": 5, "avg_ms": 280.0}}}},
            "activity_log": [
                {"timestamp_utc": "2026-06-30T15:04:01Z", "event": "BUY", "status": "FILLED", "symbol": "IONZ", "order_id": "b"},
                {"timestamp_utc": "2026-06-30T15:59:23Z", "event": "BUY", "status": "FILLED", "symbol": "ASTN", "order_id": "c"},
            ],
        },
    ]
    placed, lat, _ = mod._entry_tech(lanes, "2026-06-30")
    assert placed == "3"
    assert lat == "0.28 s"


def test_message_stats_from_signals():
    mod = _load()
    lane = {
        "signals": {
            "A": {"outcome": "HOLD"},
            "B": {"outcome": "BLOCKED_MARKET_CLOSED"},
            "C": {"outcome": "ENTER_SUBMITTED"},
        }
    }
    total, passed, failed = mod._message_stats([lane])
    assert total == 3
    assert passed == 3
    assert failed == 0


def test_analyzer_ignores_legacy_lane_log_errors():
    mod = _load()
    legacy = {
        "id": "alpaca_live",
        "short": "Alpaca Live",
        "arch_kind": "trader",
        "errors": [{"log": "trader_live.log", "line": "[ERROR] stale legacy"}],
        "session_stats": {},
        "signals": {},
    }
    biz_lane = {
        "id": "schwab_038_ema9",
        "short": "038 EMA",
        "arch_kind": "trader",
        "errors": [],
        "process": {"status": "running"},
        "feed": {"status": "ok"},
        "session_stats": {
            "analyzer_timing": {
                "formulation_ms": 20.0,
                "ema_calc_ms": 5.0,
                "signal_delay_ms": 120000.0,
                "readiness_pct": 97.0,
                "error_rate_pct": 3.0,
                "symbol_count": 33,
                "ready_count": 32,
                "error_count": 1,
            }
        },
        "signals": {"AAPL": {"outcome": "HOLD"}},
        "recent_orders": [],
        "activity_log": [],
        "positions": [],
        "market_open": True,
    }
    cards = mod._build_pipeline_cards(
        [legacy, biz_lane],
        {"business_lane_ids": ["schwab_038_ema9"]},
        {"session_date_et": "2026-07-01", "total_daily_pl": 0.0},
    )
    analyzer = next(c for c in cards if c["id"] == "trade_analyzer")
    assert analyzer["status"] == "OPERATIONAL"


def test_analyzer_log_errors_surface_on_card():
    mod = _load()
    lane = {
        "id": "schwab_038_ema9",
        "errors": [{"log": "x.log", "line": "2026-07-01 [ERROR] schwab_data: HTTP 500 for CTOS"}],
        "session_stats": {
            "analyzer_timing": {
                "formulation_ms": 30.0,
                "ema_calc_ms": 10.0,
                "signal_delay_ms": 127_510.0,
                "readiness_pct": 100.0,
                "error_rate_pct": 0.0,
                "symbol_count": 12,
                "ready_count": 12,
                "error_count": 0,
            }
        },
    }
    cards = mod._build_pipeline_cards(
        [lane],
        {"business_lane_ids": ["schwab_038_ema9"]},
        {"session_date_et": "2026-07-01"},
    )
    analyzer = next(c for c in cards if c["id"] == "trade_analyzer")
    assert analyzer["status"] == "DEGRADED"
    assert "log error" in analyzer["detail"]
    assert "127.51 s" in analyzer["detail"]
    keys = [m["k"] for m in analyzer["metrics"]]
    assert "Log Errors (today)" in keys
    log_row = next(m for m in analyzer["metrics"] if m["k"] == "Log Errors (today)")
    assert log_row["tone"] == "warn"
    assert "CTOS" in log_row["v"]
    delay_row = next(m for m in analyzer["metrics"] if m["k"] == "Signal Delay")
    assert delay_row["tone"] == "bad"


def test_pipeline_performance_card():
    mod = _load()
    lane = {
        "id": "schwab_038_ema9", "arch_kind": "trader", "short": "038 EMA",
        "process": {"status": "running"}, "feed": {"status": "ok", "age_sec": 2},
        "daily_pl": 1.0, "errors": [], "recent_orders": [], "activity_log": [],
        "positions": [], "market_open": False,
        "signals": {"AAPL": {"outcome": "HOLD"}, "BB": {"outcome": "BLOCKED_CHOP"}},
    }
    cards = mod._build_pipeline_cards([lane], {"business_lane_ids": ["schwab_038_ema9"]}, {
        "session_date_et": "2026-06-28", "total_daily_pl": 1.0,
    })
    perf = next(c for c in cards if c["id"] == "performance")
    assert perf["label"] == "Performance"
    keys = {m["k"] for m in perf["metrics"]}
    assert "Trader Uptime" in keys and "RTH Uptime" in keys and "Pass / Fail" in keys
    pf = next(m["v"] for m in perf["metrics"] if m["k"] == "Pass / Fail")
    assert pf == "2 · 0"
    assert perf["status"] == "HEALTHY"
    msg = next(m["v"] for m in perf["metrics"] if m["k"] == "# Messages")
    assert msg == "2"


def test_daily_board_626_prototype():
    mod = _load()
    board = mod._load_daily_board("2026-06-26")
    assert board["date_et"] == "2026-06-26"
    assert board["overall_pnl"] == -22.19
    assert len(board["traders"]) >= 4


def test_payload_required_keys():
    mod = _load()
    fake_lane = {
        "id": "x", "label": "X", "short": "X", "accent": "#fff", "broker": "alpaca",
        "dashboard_url": "", "feed_url": "", "health": "warn",
        "process": {"status": "stopped", "pid": None}, "feed": {"status": "stale"},
        "daily_pl": None, "open_positions": 0, "daily_loss_lockout": False,
        "errors": [], "daily_key": None, "arch_kind": "trader",
    }
    with patch.object(mod, "list_win32_processes", return_value=[]):
        with patch.object(mod, "_build_lane", return_value=fake_lane):
            payload = mod.build_monitor_payload()
    for key in ("env_health", "api_health", "best_practice", "last_fixes", "daily_board", "live_board", "trades", "cap_audit", "costs", "lanes"):
        assert key in payload, payload.keys()
    assert payload["api_health"]["overall"] in ("ok", "warn", "down")
    assert payload["live_board"]["overall_pl"] == payload["summary"]["total_daily_pl"]
    assert "open" in payload["trades"] and "closed" in payload["trades"]
    assert "count" in payload["cap_audit"]


def test_live_board_position_prices():
    mod = _load()
    lanes = [
        {
            "id": "schwab_038_ema9",
            "daily_pl": -0.01,
            "positions": [
                {
                    "symbol": "SAIL",
                    "qty": 15,
                    "entry_price": 15.1563,
                    "current_price": 15.16,
                    "unrealized_pl": 0.06,
                }
            ],
        }
    ]
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "Dashboard").mkdir()
        with patch.object(mod, "ROOT", root):
            board = mod._build_live_board(lanes, {"business_lane_ids": ["schwab_038_ema9"]}, "2026-07-15")
    row = board["rows"][0]
    assert row["open_positions"] == 1
    assert row["positions"][0]["entry_price"] == 15.1563
    assert row["positions"][0]["current_price"] == 15.16
    assert board["quote_feeds"]["schwab_038_ema9"] == mod.POSITION_QUOTES_FILES["schwab_038_ema9"]
    assert board["quote_poll_sec"] == 2


def test_shared_marks_same_symbol_current_price():
    """Open Current must match across lanes for the same symbol (freshest quotes win)."""
    mod = _load()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        dash = root / "Dashboard"
        dash.mkdir()
        (dash / "schwab-038-ema9-live-position-quotes.json").write_text(
            '{"generated_at":"2026-07-17T15:00:00Z","quotes":{"YMM":9.10},"positions":[]}',
            encoding="utf-8",
        )
        (dash / "schwab-ema9-live-position-quotes.json").write_text(
            '{"generated_at":"2026-07-17T15:00:02Z","quotes":{"YMM":9.12},"positions":[]}',
            encoding="utf-8",
        )
        (dash / "alpaca-arc-live-position-quotes.json").write_text(
            '{"generated_at":"2026-07-17T14:59:00Z","quotes":{"YMM":9.05},"positions":[]}',
            encoding="utf-8",
        )
        lanes = [
            {
                "id": "schwab_038_ema9",
                "short": "038 BAR",
                "arch_kind": "trader",
                "positions": [
                    {"symbol": "YMM", "qty": 10, "entry_price": 9.0, "current_price": 9.11, "unrealized_pl": 1.0}
                ],
                "activity_log": [],
            },
            {
                "id": "schwab_418_ema9",
                "short": "418 BAR",
                "arch_kind": "trader",
                "positions": [
                    {"symbol": "YMM", "qty": 12, "entry_price": 9.0, "current_price": 9.09, "unrealized_pl": 0.5}
                ],
                "activity_log": [],
            },
            {
                "id": "alpaca_arc_live",
                "short": "Alpaca BAR",
                "arch_kind": "trader",
                "positions": [
                    {"symbol": "YMM", "qty": 8, "entry_price": 9.0, "current_price": 9.07, "unrealized_pl": 0.3}
                ],
                "activity_log": [],
            },
        ]
        cfg = {"business_lane_ids": ["schwab_038_ema9", "schwab_418_ema9", "alpaca_arc_live"]}
        with patch.object(mod, "ROOT", root):
            trades = mod._build_trades(lanes, cfg, cap_audit={"session_date_et": "2026-07-17", "count": 0})
    currents = [r["current_price"] for r in trades["open"] if r["symbol"] == "YMM"]
    assert len(currents) == 3
    assert len(set(currents)) == 1
    assert currents[0] == 9.12  # freshest quotes @ 2dp
    assert trades["shared_quotes"]["YMM"] == 9.12
    # P/L recomputed from shared mark
    by_lane = {r["lane_id"]: r for r in trades["open"]}
    assert by_lane["schwab_038_ema9"]["pnl"] == round((9.12 - 9.0) * 10, 2)
    assert by_lane["schwab_418_ema9"]["pnl"] == round((9.12 - 9.0) * 12, 2)


def test_broker_daily_pl_prefers_realized_over_zero_daily_change():
    mod = _load()
    acct = {
        "equity": 1020.61,
        "opening_equity": 1020.61,
        "daily_change": 0.0,
        "realized_pl_today": -0.07,
        "unrealized_pl": 0,
    }
    assert mod._broker_daily_pl(acct, []) == -0.07


def test_broker_daily_pl_adds_open_unrealized():
    mod = _load()
    acct = {"realized_pl_today": -0.03, "unrealized_pl": 0.06}
    positions = [{"qty": 10, "unrealized_pl": 0.06}]
    assert mod._broker_daily_pl(acct, positions) == 0.03


def test_reject_failed_from_recent_orders():
    """Reject/Failed panels must see broker statuses in recent_orders (not only reject_log)."""
    mod = _load()
    session = "2026-07-30"
    biz = [
        {
            "id": "schwab_418_ema9",
            "short": "418",
            "recent_orders": [
                {
                    "timestamp_utc": "2026-07-30T16:14:45Z",
                    "symbol": "NUWE",
                    "action": "SELL",
                    "status": "REJECTED",
                    "order_id": "r1",
                },
                {
                    "timestamp_utc": "2026-07-30T16:15:00Z",
                    "symbol": "MARA",
                    "action": "BUY",
                    "status": "FAILED",
                    "order_id": "f1",
                },
            ],
            "activity_log": [],
        }
    ]
    rej = mod._build_reject_health(biz, session)
    fail = mod._build_failed_order_health(biz, session)
    assert rej["reject_message_count"] >= 1
    assert any(r.get("symbol") == "NUWE" for r in rej.get("order_rejects") or [])
    assert fail["failed_message_count"] == 1
    assert fail["recent"][0]["symbol"] == "MARA"


def test_refresh_ops_monitor_throttled():
    mod = _load()
    mod._last_ops_refresh_mono = 0.0
    with patch.object(mod, "publish_monitor_payload") as pub:
        pub.return_value = {"best_practice": {"score": 0}, "daily_board": {"date_et": "x"}}
        assert mod.refresh_ops_monitor_throttled(force=True) is True
        assert pub.call_count == 1
        assert mod.refresh_ops_monitor_throttled(force=False) is False
        mod._last_ops_refresh_mono = 0.0
        assert mod.refresh_ops_monitor_throttled(force=False) is True
        assert pub.call_count == 2


def test_fifo_session_pl_short_round_trip_418_jul8():
    mod = _load()
    activity = [
        {"timestamp_utc": "2026-07-08T14:05:06Z", "symbol": "QS", "event": "SELL", "status": "FILLED", "qty": 36, "price": 6.575},
        {"timestamp_utc": "2026-07-08T14:07:27Z", "symbol": "PATH", "event": "BUY", "status": "FILLED", "qty": 21, "price": 11.375},
        {"timestamp_utc": "2026-07-08T14:09:06Z", "symbol": "PATH", "event": "SELL", "status": "FILLED", "qty": 21, "price": 11.405},
        {"timestamp_utc": "2026-07-08T14:14:09Z", "symbol": "QS", "event": "BUY", "status": "FILLED", "qty": 36, "price": 6.555},
        {"timestamp_utc": "2026-07-08T14:14:20Z", "symbol": "NOK", "event": "SELL", "status": "FILLED", "qty": 20, "price": 11.734},
    ]
    assert mod._fifo_session_pl(activity, "2026-07-08") == 1.35


def test_fifo_session_pl_ignores_yesterday_when_session_is_today():
    mod = _load()
    activity = [
        {
            "timestamp_utc": "2026-07-07T17:30:41.942000Z",
            "symbol": "SOFI",
            "event": "BUY",
            "status": "FILLED",
            "qty": 11,
            "price": 18.1599,
        },
        {
            "timestamp_utc": "2026-07-07T18:36:31.063000Z",
            "symbol": "SOFI",
            "event": "SELL",
            "status": "FILLED",
            "qty": 11,
            "price": 18.0511,
        },
    ]
    assert mod._fifo_session_pl(activity, "2026-07-07") == -1.2
    assert mod._fifo_session_pl(activity, "2026-07-08") == 0.0


def test_error_line_matches_session():
    mod = _load()
    assert mod._error_line_matches_session(
        "2026-07-14 13:04:41,764 [ERROR] schwab_exit_cancel: SAIL",
        "2026-07-15",
    ) is False
    assert mod._error_line_matches_session(
        "2026-07-15 09:01:00 [ERROR] schwab_data: timeout",
        "2026-07-15",
    ) is True


def test_analyzer_ignores_yesterday_log_errors():
    mod = _load()
    lane = {
        "id": "schwab_038_ema9",
        "errors": [
            {
                "log": "x.log",
                "line": "2026-07-14 13:04:41,764 [ERROR] schwab_exit_cancel: SAIL open SELL",
            }
        ],
        "session_stats": {
            "analyzer_timing": {
                "formulation_ms": 40.0,
                "ema_calc_ms": 10.0,
                "readiness_pct": 100.0,
                "error_rate_pct": 0.0,
                "symbol_count": 4,
                "ready_count": 4,
            }
        },
        "process": {"status": "running"},
        "feed": {"status": "ok"},
    }
    cards = mod._build_pipeline_cards(
        [lane],
        {"business_lane_ids": ["schwab_038_ema9"]},
        {"session_date_et": "2026-07-15"},
    )
    analyzer = next(c for c in cards if c["id"] == "trade_analyzer")
    assert analyzer["status"] == "OPERATIONAL"
    assert "Log Errors (today)" not in [m["k"] for m in analyzer["metrics"]]


def test_api_health_warn_on_slow_spike_fleet_ok():
    mod = _load()
    session = "2026-07-15"
    sample_ts = "2026-07-15T13:32:59.208406+00:00"
    biz = [
        {
            "id": "schwab_418_ema9",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "api_metrics": {
                "samples": [
                    {
                        "timestamp_utc": sample_ts,
                        "broker": "schwab",
                        "channel": "trade",
                        "elapsed_ms": 5764.2,
                        "ok": True,
                    }
                ]
            },
        },
        {
            "id": "schwab_038_ema9",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "api_metrics": {"samples": []},
        },
        {
            "id": "alpaca_arc_live",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "api_metrics": {"samples": []},
        },
    ]
    api = mod._build_api_health(biz, {"session_date_et": session})
    assert api["overall"] == "warn"
    assert api["overall_label"] == "WATCH"
    trade = next(m for m in api["metrics"] if m["k"] == "Schwab Trade")
    assert trade["health"] == "warn"


def test_api_health_degraded_not_down_when_trader_stopped():
    mod = _load()
    session = "2026-07-15"
    biz = [
        {
            "id": "schwab_418_ema9",
            "process": {"status": "stopped"},
            "feed": {"status": "ok"},
            "api_metrics": {"samples": []},
        },
        {
            "id": "schwab_038_ema9",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "api_metrics": {"samples": []},
        },
        {
            "id": "alpaca_arc_live",
            "process": {"status": "running"},
            "feed": {"status": "ok"},
            "api_metrics": {"samples": []},
        },
    ]
    api = mod._build_api_health(biz, {"session_date_et": session})
    assert api["overall"] == "warn"
    assert api["overall_label"] == "DEGRADED"


def test_curated_sprint_fixes_lead_panel():
    mod = _load()
    fixes = mod._parse_last_fixes(60)
    assert len(fixes) >= 20
    lead = fixes[0]["summary"].lower()
    assert (
        "watchlist" in lead
        or "balance" in lead
        or "ops v2.7.52" in lead
        or "cma" in lead
        or "ma10_80" in lead
        or fixes[0]["date"] in ("2026-07-10", "2026-07-13", "2026-07-15", "2026-07-22")
    )
    summaries = " ".join(f["summary"].lower() for f in fixes[:26])
    assert "$1" in summaries or "max-loss" in summaries or "max loss" in summaries or "cma" in summaries
    assert "balance" in summaries or "restart" in summaries or "cma" in summaries
    assert "restart" in summaries or "deploy" in summaries or "cma" in summaries
    dates = {f["date"] for f in fixes[:26]}
    assert "2026-07-08" in dates or "2026-07-22" in dates
    assert "2026-07-07" not in dates


def test_lane_trading_alert_idle_when_no_fills():
    mod = _load()
    from datetime import datetime
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    noon = datetime(2026, 7, 24, 12, 0, tzinfo=et)
    lane = {
        "id": "alpaca_arc_live",
        "short": "Alpaca CMA",
        "process": {"status": "running"},
        "activity_log": [],
    }
    with patch.object(mod, "_load_lane_trade_state", return_value={}):
        alert = mod._lane_trading_alert(lane, session_et="2026-07-24", open_n=0, now=noon)
    assert alert["idle"] is True
    assert alert["alert"] is True
    assert "no fills" in alert["reason"]

    lane2 = {
        "id": "alpaca_arc_live",
        "short": "Alpaca CMA",
        "process": {"status": "running"},
        "activity_log": [
            {
                "symbol": "OPEN",
                "event": "SELL",
                "qty": 20,
                "price": 3.83,
                "amount": 76.6,
                "status": "FILLED",
                "timestamp_utc": "2026-07-24T13:47:59Z",
                "detail": "MARKET · SELL",
            }
        ],
    }
    with patch.object(mod, "_load_lane_trade_state", return_value={}):
        alert2 = mod._lane_trading_alert(lane2, session_et="2026-07-24", open_n=0, now=noon)
    assert alert2["idle"] is False


def test_lane_trading_alert_gate_pending():
    mod = _load()
    from datetime import datetime
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    noon = datetime(2026, 7, 24, 12, 0, tzinfo=et)
    lane = {
        "id": "schwab_038_ema9",
        "short": "038",
        "process": {"status": "running"},
        "activity_log": [],
    }
    st = {
        "entry_profit_gate": {
            "JOBY": {
                "symbol": "JOBY",
                "side": "long",
                "signal_price": 7.18,
                "status": "waiting",
            }
        },
        "entry_gate_stats": {
            "session_et": "2026-07-24",
            "arms": 2,
            "suspends": 1,
            "allows": 0,
        },
    }
    with patch.object(mod, "_load_lane_trade_state", return_value=st):
        alert = mod._lane_trading_alert(lane, session_et="2026-07-24", open_n=0, now=noon)
    assert alert["gate_blocked"] is True
    assert alert["alert"] is True
    assert "JOBY" in alert["reason"]


def test_likelihood_cooldown_label_seconds_only():
    """Max cooldown label is Ns only (never XmYYs) — Ken 2026-07-31."""
    from datetime import datetime, timedelta, timezone

    mod = _load()
    until = datetime.now(timezone.utc) + timedelta(seconds=125)
    st = {"symbol_loss_cooldown": {"IONZ": until.strftime("%Y-%m-%dT%H:%M:%SZ")}}
    with patch.object(mod, "_load_lane_trade_state", return_value=st):
        blocks = mod._build_likelihood_blocks("2026-07-31")
    row = blocks["038"].get("IONZ") or blocks["418"].get("IONZ") or blocks["871"].get("IONZ")
    assert row, blocks
    assert row["kind"] == "cooldown"
    assert row["label"].endswith("s")
    assert "m" not in row["label"].lower()
    assert 100 <= int(row["remaining_sec"]) <= 125


if __name__ == "__main__":
    test_best_practice_partial_when_verification_missing()
    test_best_practice_all_gates_pass()
    test_architecture_three_traders_two_feeds()
    test_trades_open_and_closed()
    test_trades_symbol_name_from_bar_labels()
    test_cap_audit_pipeline_and_trades()
    test_entry_exit_tech_metrics()
    test_exit_sells_integer_from_activity()
    test_sell_count_ignores_stale_recent_orders_without_activity()
    test_entry_rejects_skip_bracket_cascade()
    test_entry_placed_from_activity_log()
    test_analyzer_pipeline_metrics()
    test_message_stats_from_signals()
    test_analyzer_ignores_legacy_lane_log_errors()
    test_analyzer_log_errors_surface_on_card()
    test_error_line_matches_session()
    test_analyzer_ignores_yesterday_log_errors()
    test_api_health_warn_on_slow_spike_fleet_ok()
    test_api_health_degraded_not_down_when_trader_stopped()
    test_pipeline_performance_card()
    test_daily_board_626_prototype()
    test_payload_required_keys()
    test_live_board_position_prices()
    test_shared_marks_same_symbol_current_price()
    test_broker_daily_pl_prefers_realized_over_zero_daily_change()
    test_broker_daily_pl_adds_open_unrealized()
    test_reject_failed_from_recent_orders()
    test_refresh_ops_monitor_throttled()
    test_fifo_session_pl_short_round_trip_418_jul8()
    test_fifo_session_pl_ignores_yesterday_when_session_is_today()
    test_curated_sprint_fixes_lead_panel()
    test_lane_trading_alert_idle_when_no_fills()
    test_lane_trading_alert_gate_pending()
    test_likelihood_cooldown_label_seconds_only()
    print("OK test_trader_ops_monitor_publish")
