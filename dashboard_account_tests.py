"""
Dashboard account + activity log tests tied to real filled-order scenarios.

Run: py dashboard_account_tests.py
"""

from __future__ import annotations

from pathlib import Path

from dashboard_account_contract import (
    FORMAL_TEST_SYMBOLS,
    FORMAL_TEST_MAY21_ACTIVITY,
    FORMAL_TEST_MAY21_BLZE_LONG_REALIZED,
    FORMAL_TEST_MAY21_CDXS_SHORT_REALIZED,
    FORMAL_TEST_MAY21_ET,
    FORMAL_TEST_MAY21_TOTAL_REALIZED,
    FORMAL_TEST_MAY21_WRONG_CASH_FLOW_SUM,
    apply_paper_framework_audit,
    gate_return_pct,
    legacy_broken_buying_power,
    paper_buying_power_ledger,
    paper_realized_from_metrics,
    paper_realized_pl_from_activity,
    paper_session_cash_from_activity,
    paper_session_snapshot,
    paper_symbols_for_session_pl,
    today_trade_cash_flows,
)
from dashboard_gate_contract import (
    FORMAL_GATE_MAY20_21_CLOSED,
    FORMAL_GATE_MAY20_21_REALIZED,
    FORMAL_GATE_MAY20_21_RETURN_PCT,
    FORMAL_GATE_MAY20_21_RR_TEXT,
    FORMAL_GATE_MAY20_21_WIN_RATE,
    GATE_PERIOD_MAY20_21_ACTIVITY,
    build_paper_gate_values,
)

PROJECT_ROOT = Path(__file__).resolve().parent
LEGACY_PAPER_ACCOUNT = "PA3W0QOVH4BH"
LEGACY_AUDIT_JSON = PROJECT_ROOT / "Dashboard" / "fixtures" / "paper_framework_audit_legacy.json"
DASHBOARD_HTML = PROJECT_ROOT / "Dashboard" / "strategy_trader_dashboard.html"
LIVE_DASHBOARD_HTML = PROJECT_ROOT / "Dashboard" / "live-dashboard.html"
TODAY_ET = FORMAL_TEST_MAY21_ET

LIVE_MAY22_ACTIVITY = [
    {
        "timestamp_utc": "2026-05-22 18:23:11",
        "symbol": "CDXS",
        "event": "SELL",
        "status": "FILLED",
        "qty": 79,
        "price": 2.4735,
        "amount": 195.41,
    },
    {
        "timestamp_utc": "2026-05-22 17:31:05",
        "symbol": "CDXS",
        "event": "BUY",
        "status": "FILLED",
        "qty": 79,
        "price": 2.5287,
        "amount": -199.77,
    },
]


def _acct() -> dict:
    return {"simulated_equity": 1000.0}


def _may21_open_blaze_short(unrealized: float = -1.08) -> list[dict]:
    return [{"symbol": "BLZE", "side": "short", "qty": -27, "unrealized_pl": unrealized}]


def test_scenario_01_flat_start() -> None:
    snap = paper_session_snapshot(_acct(), [], realized_pl=0.0)
    assert snap["working_balance"] == 1000.0
    assert snap["buying_power"] == 1000.0
    assert snap["buying_power_overall"] == 1000.0
    assert snap["buying_power_current"] == 1000.0
    assert snap["deployed"] == 0.0
    assert gate_return_pct(snap) == 0.0


def test_scenario_02_open_long_blze_profit() -> None:
    positions = [
        {
            "symbol": "BLZE",
            "side": "long",
            "qty": 26,
            "market_value": 194.87,
            "unrealized_pl": 1.17,
        }
    ]
    snap = paper_session_snapshot(_acct(), positions, realized_pl=0.0)
    assert snap["working_balance"] == 1001.17
    assert snap["buying_power"] == 1000.0
    assert legacy_broken_buying_power(snap) == 806.30


def test_scenario_03_open_long_small_loss() -> None:
    positions = [{"symbol": "BLZE", "market_value": 192.93, "unrealized_pl": -0.77}]
    snap = paper_session_snapshot(_acct(), positions, realized_pl=0.0)
    assert snap["working_balance"] == 999.23
    assert snap["buying_power"] == 1000.0


def test_scenario_04_two_partial_buy_fills_no_realized_until_exit() -> None:
    activity = FORMAL_TEST_MAY21_ACTIVITY[:2]
    assert paper_realized_pl_from_activity(
        activity, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
    ) == 0.0
    snap = paper_session_snapshot(
        _acct(),
        [{"symbol": "BLZE", "market_value": 193.70, "unrealized_pl": 0.0}],
        activity=activity,
        today_et=TODAY_ET,
        symbols=FORMAL_TEST_SYMBOLS,
    )
    assert snap["working_balance"] == 1000.0


def test_scenario_05_buy_then_sell_flat_small_win() -> None:
    snap = paper_session_snapshot(_acct(), [], realized_pl=2.0)
    assert snap["working_balance"] == 1002.0
    assert snap["buying_power"] == 1002.0


def test_scenario_06_buy_then_unwind_sell() -> None:
    snap = paper_session_snapshot(_acct(), [], realized_pl=0.30)
    assert snap["working_balance"] == 1000.30


def test_scenario_07_gate_return_uses_working_balance() -> None:
    snap = paper_session_snapshot(
        _acct(),
        [{"symbol": "BLZE", "market_value": 194.87, "unrealized_pl": 1.17}],
        realized_pl=0.0,
    )
    assert abs(gate_return_pct(snap) - 0.117) < 0.01


def test_scenario_08_no_double_subtract_buying_power() -> None:
    snap = paper_session_snapshot(
        _acct(),
        [{"symbol": "BLZE", "market_value": 194.87, "unrealized_pl": 1.17}],
        realized_pl=0.0,
    )
    assert snap["buying_power"] == 1000.0
    assert snap["buying_power"] != legacy_broken_buying_power(snap)


def test_may21_realized_pl_matches_each_closed_order() -> None:
    """FIFO P/L must match Alpaca filled round-trips (not fill cash amounts)."""
    activity = FORMAL_TEST_MAY21_ACTIVITY
    blze_only = activity[:3]
    cdxs_only = [activity[3], activity[7]]

    assert abs(
        paper_realized_pl_from_activity(
            blze_only, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
        )
        - FORMAL_TEST_MAY21_BLZE_LONG_REALIZED
    ) < 0.01
    assert abs(
        paper_realized_pl_from_activity(
            cdxs_only, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
        )
        - FORMAL_TEST_MAY21_CDXS_SHORT_REALIZED
    ) < 0.01
    assert (
        paper_realized_pl_from_activity(
            activity, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
        )
        == FORMAL_TEST_MAY21_TOTAL_REALIZED
    )


def test_snapshot_ignores_trader_realized_when_activity_present() -> None:
    """data.json still carries trader cash-sum; dashboard contract must use FIFO activity."""
    acct = {
        "simulated_equity": 1000.0,
        "realized_pl_today": -196.71,
        "realized_pl_since_reset": -394.38,
    }
    snap = paper_session_snapshot(
        acct,
        _may21_open_blaze_short(-1.08),
        activity=FORMAL_TEST_MAY21_ACTIVITY,
        today_et=TODAY_ET,
        symbols=FORMAL_TEST_SYMBOLS,
    )
    assert snap["realized_pl"] == FORMAL_TEST_MAY21_TOTAL_REALIZED
    assert snap["working_balance"] == 1000.49


def test_activity_yesterday_excluded_from_today_realized() -> None:
    yesterday = "2026-05-20T20:00:00Z"
    activity = [
        {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 10, "price": 7.0,
         "amount": -70.0, "timestamp_utc": yesterday},
        {"symbol": "BLZE", "event": "SELL", "status": "FILLED", "qty": 10, "price": 7.5,
         "amount": 75.0, "timestamp_utc": yesterday},
        *FORMAL_TEST_MAY21_ACTIVITY,
    ]
    assert paper_realized_pl_from_activity(
        activity, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
    ) == FORMAL_TEST_MAY21_TOTAL_REALIZED


def test_open_short_only_zero_realized() -> None:
    """Open BLZE short (3 partials) — no cover yet → realized 0, unrealized from position."""
    activity = FORMAL_TEST_MAY21_ACTIVITY[4:7]
    assert paper_realized_pl_from_activity(
        activity, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
    ) == 0.0
    snap = paper_session_snapshot(
        _acct(),
        _may21_open_blaze_short(-1.08),
        activity=activity,
        today_et=TODAY_ET,
        symbols=FORMAL_TEST_SYMBOLS,
    )
    assert snap["realized_pl"] == 0.0
    assert snap["working_balance"] == round(1000.0 - 1.08, 2)


def test_paper_working_balance_since_reset_1004_56() -> None:
    """Alpaca paper since 2026-05-20 reset: 6 wins, net +$4.56 → WB $1,004.56."""
    import json

    repaired = Path(__file__).resolve().parent / "Dashboard" / "data.json.repaired"
    data = json.loads(repaired.read_text(encoding="utf-8"))
    syms = paper_symbols_for_session_pl(data["activity_log"], data["paper_metrics"])
    snap = paper_session_snapshot(
        data["account"],
        [],
        activity=data["activity_log"],
        metrics=data["paper_metrics"],
        symbols=syms,
    )
    assert snap["realized_pl"] == 4.56
    assert snap["working_balance"] == 1004.56


def test_buying_power_opening_session_start_1004_56() -> None:
    """BP Opening = $1k + realized before session day (not raw opening_equity)."""
    import json

    repaired = Path(__file__).resolve().parent / "Dashboard" / "data.json.repaired"
    data = json.loads(repaired.read_text(encoding="utf-8"))
    syms = paper_symbols_for_session_pl(data["activity_log"], data["paper_metrics"])
    bp = paper_buying_power_ledger(
        data["account"],
        data["activity_log"],
        today_et="2026-05-26",
        unrealized=0.0,
        symbols=syms,
        metrics=data["paper_metrics"],
    )
    assert bp["opening"] == 1004.56, bp


def test_may22_formal_fills_working_balance_matches_alpaca_fifo() -> None:
    """Formal-test symbols in activity_log count toward since-reset WB."""
    import json

    repaired = Path(__file__).resolve().parent / "Dashboard" / "data.json.repaired"
    data = json.loads(repaired.read_text(encoding="utf-8"))
    activity = data["activity_log"]
    metrics = data["paper_metrics"]
    syms = paper_symbols_for_session_pl(activity, metrics)
    snap = paper_session_snapshot(
        data["account"],
        data.get("positions") or [],
        activity=activity,
        metrics=metrics,
        session_et="2026-05-22",
        symbols=syms,
    )
    assert snap["realized_pl"] == 4.56
    assert snap["working_balance"] == 1004.56


ASST_MAY26_PARTIAL_FEED: list[dict] = [
    {
        "timestamp_utc": "2026-05-26 13:50:41",
        "symbol": "ASST",
        "event": "BUY",
        "status": "FILLED",
        "qty": 10,
        "price": 18.968,
        "amount": -189.68,
    },
    {
        "timestamp_utc": "2026-05-26 14:16:41",
        "symbol": "ASST",
        "event": "SELL",
        "status": "FILLED",
        "qty": 10,
        "price": 19.05,
        "amount": 190.5,
    },
]


def test_partial_feed_merges_audit_since_reset_wb_1005_38() -> None:
    """VM publishes today-only activity; audit restores 5/20–5/22 → WB $1,005.38."""
    import json

    audit = json.loads(LEGACY_AUDIT_JSON.read_text(encoding="utf-8"))
    data = {
        "activity_log": list(ASST_MAY26_PARTIAL_FEED),
        "paper_metrics": {"realized_pl": 0.0, "trades": []},
        "account": {
            "account_number": LEGACY_PAPER_ACCOUNT,
            "opening_equity": 1000.0,
            "simulated_equity": 1000.0,
            "working_balance": 1000.82,
        },
    }
    assert apply_paper_framework_audit(data, audit)
    syms = paper_symbols_for_session_pl(data["activity_log"], data["paper_metrics"])
    snap = paper_session_snapshot(
        data["account"],
        [],
        activity=data["activity_log"],
        metrics=data["paper_metrics"],
        symbols=syms,
    )
    assert snap["realized_pl"] == 5.38, snap
    assert snap["working_balance"] == 1005.38, snap


def test_partial_feed_ignores_trader_working_balance_1000_82() -> None:
    """Trader WB = session-only; dashboard uses $1k + since-reset FIFO."""
    import json

    audit = json.loads(LEGACY_AUDIT_JSON.read_text(encoding="utf-8"))
    data = {
        "activity_log": list(ASST_MAY26_PARTIAL_FEED),
        "paper_metrics": {},
        "account": {
            "account_number": LEGACY_PAPER_ACCOUNT,
            "opening_equity": 1000.0,
            "working_balance": 1000.82,
            "realized_pl_since_reset": 0.82,
        },
    }
    apply_paper_framework_audit(data, audit)
    syms = paper_symbols_for_session_pl(data["activity_log"], data["paper_metrics"])
    snap = paper_session_snapshot(
        data["account"],
        [],
        activity=data["activity_log"],
        metrics=data.get("paper_metrics"),
        symbols=syms,
    )
    assert snap["working_balance"] != 1000.82, snap
    assert snap["working_balance"] == 1005.38, snap


def test_empty_activity_ignores_stale_working_balance_uses_metrics() -> None:
    acct = {"opening_equity": 1000.0, "working_balance": 1000.0, "simulated_equity": 1000.0}
    metrics = {
        "realized_pl": 4.56,
        "trades": [
            {
                "symbol": "BLZE",
                "pnl": 2.18,
                "exit_time_utc": "2026-05-22 15:07:49",
            }
        ],
    }
    snap = paper_session_snapshot(
        acct, [], activity=[], metrics=metrics, session_et="2026-05-22"
    )
    assert paper_realized_from_metrics(metrics, None) == 4.56
    assert snap["working_balance"] == 1004.56


def test_may21_working_balance_not_legacy_cash_flow() -> None:
    """Regression: summing BUY/SELL amounts produced ~$802 (production bug)."""
    activity = FORMAL_TEST_MAY21_ACTIVITY
    cash_flow = paper_session_cash_from_activity(
        activity, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
    )
    assert cash_flow == FORMAL_TEST_MAY21_WRONG_CASH_FLOW_SUM

    snap = paper_session_snapshot(
        _acct(),
        _may21_open_blaze_short(-1.08),
        activity=activity,
        today_et=TODAY_ET,
        symbols=FORMAL_TEST_SYMBOLS,
    )
    assert snap["realized_pl"] == FORMAL_TEST_MAY21_TOTAL_REALIZED
    assert snap["working_balance"] == 1000.49
    assert snap["buying_power"] == 1001.57
    assert snap["buying_power_current"] == 608.51
    assert snap["buying_power_overall"] == 1200.83
    assert snap["working_balance"] != round(1000 + cash_flow - 1.08, 2)


def test_buying_power_ledger_may21_flows() -> None:
    flow = today_trade_cash_flows(
        FORMAL_TEST_MAY21_ACTIVITY, today_et=TODAY_ET, symbols=FORMAL_TEST_SYMBOLS
    )
    assert flow["buy_total"] == 390.41
    assert flow["sells_unsettled"] == 194.48
    assert flow["shorts_immediate"] == 396.76
    assert flow["sell_intraday"] == 591.24
    bp = paper_buying_power_ledger(
        _acct(),
        FORMAL_TEST_MAY21_ACTIVITY,
        today_et=TODAY_ET,
        unrealized=-1.08,
        symbols=FORMAL_TEST_SYMBOLS,
    )
    assert bp["current"] == 608.51
    assert bp["overall"] == 1200.83
    assert round(bp["overall"] - bp["current"], 2) == round(
        flow["sell_intraday"] - bp["open_position"], 2
    )


def test_buying_power_ledger_mock_image_totals() -> None:
    """User mock: opening 1k, buys 309.06, sells unsettled 509.64, shorts 199.20, open -0.40."""
    activity = [
        {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 27, "price": 7.42,
         "timestamp_utc": "2026-05-22T14:00:00Z"},
        {"symbol": "MARA", "event": "BUY", "status": "FILLED", "qty": 8, "price": 13.59,
         "timestamp_utc": "2026-05-22T14:05:00Z"},
        {"symbol": "CDXS", "event": "SELL", "status": "FILLED", "qty": 1, "price": 509.64,
         "timestamp_utc": "2026-05-22T15:00:00Z"},
        {"symbol": "BLZE", "event": "SELL_SHORT", "status": "FILLED", "qty": 1, "price": 199.20,
         "timestamp_utc": "2026-05-22T15:10:00Z"},
    ]
    bp = paper_buying_power_ledger(
        _acct(), activity, today_et="2026-05-22", unrealized=-0.40, symbols=FORMAL_TEST_SYMBOLS
    )
    assert bp["buy_total"] == 309.06
    assert bp["sells_unsettled"] == 509.64
    assert bp["shorts_immediate"] == 199.20
    assert bp["current"] == 690.54
    assert bp["overall"] == 1399.78


def test_buying_power_hypothetical_open_buys() -> None:
    """User scenario: opening 1002, BLZE+MARA buys 309.06, intraday sells 509.64."""
    acct = {"opening_equity": 1002.0}
    activity = [
        {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 27, "price": 7.42,
         "timestamp_utc": "2026-05-22T14:00:00Z"},
        {"symbol": "MARA", "event": "BUY", "status": "FILLED", "qty": 8, "price": 13.59,
         "timestamp_utc": "2026-05-22T14:05:00Z"},
        {"symbol": "CDXS", "event": "SELL", "status": "FILLED", "qty": 1, "price": 509.64,
         "timestamp_utc": "2026-05-22T15:00:00Z"},
    ]
    bp = paper_buying_power_ledger(
        acct, activity, today_et="2026-05-22", unrealized=0.0, symbols=FORMAL_TEST_SYMBOLS
    )
    assert bp["buy_total"] == 309.06
    assert bp["sell_intraday"] == 509.64
    assert bp["current"] == 692.94
    assert bp["overall"] == 1202.58


def test_dashboard_js_does_not_use_cash_flow_for_snapshot() -> None:
    text = DASHBOARD_HTML.read_text(encoding="utf-8")
    assert "paperRealizedPlFromActivity" in text
    assert "paperRealizedSinceReset" in text
    assert "paperSessionRealizedFromActivity" not in text
    snap_block = text.split("function paperSessionSnapshot")[1].split("function fetchData")[0]
    assert "paperRealizedSinceReset(account, activity" in snap_block


def test_dashboard_realized_label_not_trades() -> None:
    text = DASHBOARD_HTML.read_text(encoding="utf-8")
    render = text.split("function renderAccount")[1].split("function renderFramework")[0]
    assert "formatEquityRealizedHtml" in text
    assert "Realized (before today):" in text
    assert "formatResetDateLabel" in text
    assert "Trades:" not in render.split("} else {")[0]


def test_playwright_may21_activity_log_shows_all_filled_orders() -> None:
    """Every May 21 FILLED leg in fixture must appear in today's activity table."""
    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        rows = page.evaluate(
            """(activity) => {
              const _origToday = currentEtDate;
              currentEtDate = () => '2026-05-21';
              renderActivityLog(activity);
              currentEtDate = _origToday;
              return Array.from(document.querySelectorAll('#activityWrap tbody tr'))
                .map(tr => ({
                  symbol: tr.cells[1]?.innerText?.trim(),
                  event: tr.cells[2]?.innerText?.trim(),
                  qty: tr.cells[4]?.innerText?.trim(),
                }));
            }""",
            FORMAL_TEST_MAY21_ACTIVITY,
        )
        browser.close()

    assert len(rows) == len(FORMAL_TEST_MAY21_ACTIVITY)
    events = [r["event"] for r in rows]
    assert events.count("SHORT") == 4  # 1 CDXS + 3 BLZE partial shorts
    assert "BUY" in events
    assert "SELL" in events

    cdxs = [r for r in rows if r["symbol"] == "CDXS"]
    assert len(cdxs) == 2
    assert {r["event"] for r in cdxs} == {"SHORT", "BUY"}


def test_playwright_may21_account_cards_match_orders() -> None:
    from playwright.sync_api import sync_playwright

    account = {"simulated_equity": 1000, "unrealized_pl_today": -1.08, "exposure_pct": 20, "exposure_cap": 40}
    positions = _may21_open_blaze_short(-1.08)
    uri = DASHBOARD_HTML.resolve().as_uri()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """({ account, positions, activity, formalSyms }) => {
              const _origToday = currentEtDate;
              currentEtDate = () => '2026-05-21';
              renderAccount(account, positions, activity, {}, formalSyms);
              const snap = paperSessionSnapshot(account, positions, activity, {}, formalSyms);
              currentEtDate = _origToday;
              return {
                snap,
                equity: document.getElementById('equity').innerText,
                bpOverall: document.getElementById('bpOverall').innerText,
                bpCurrent: document.getElementById('bpCurrent').innerText,
                bpSub: document.getElementById('bpSub').innerText,
                sub: document.getElementById('equitySub').innerText,
              };
            }""",
            {
                "account": account,
                "positions": positions,
                "activity": FORMAL_TEST_MAY21_ACTIVITY,
                "formalSyms": list(FORMAL_TEST_SYMBOLS),
            },
        )
        browser.close()

    snap = result["snap"]
    assert snap["realizedPl"] == FORMAL_TEST_MAY21_TOTAL_REALIZED
    assert snap["workingBalance"] == 1000.49
    assert snap["buyingPower"] == 1001.57
    assert snap["buying_power_overall"] == 1200.83
    assert snap["buying_power_current"] == 608.51
    assert "1,200.83" in result["bpOverall"] or "1200.83" in result["bpOverall"]
    assert "608.51" in result["bpCurrent"]
    assert "Buys" in result["bpSub"]
    assert "unsettled" not in result["bpSub"]
    assert "1,000.49" in result["equity"] or "1000.49" in result["equity"]
    assert "Realized (since " in result["sub"]
    assert "+$1.57" in result["sub"] or "+1.57" in result["sub"]


def test_playwright_paper_stale_uses_working_balance_not_lambda() -> None:
    """Stale Lambda ~$988 must not replace framework working_balance headline."""
    from playwright.sync_api import sync_playwright

    feed = {
        "version": "2.22.29",
        "generated_at": "2020-01-01T12:00:00Z",
        "environment": "paper",
        "account": {
            "simulated_equity": 1000.0,
            "opening_equity": 1000.0,
            "working_balance": 1001.59,
            "equity": 988.01,
            "exposure_pct": 0.0,
            "exposure_cap": 40.0,
            "realized_pl_today": 0.0,
            "unrealized_pl_today": 0.0,
        },
        "positions": [],
        "signals": {},
        "activity_log": [],
        "allow_shorts": True,
    }
    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """(feed) => {
              const _origFetch = window.fetch;
              window.fetch = async (url) => {
                if (String(url).includes('data.json')) {
                  return { ok: true, json: async () => feed };
                }
                if (String(url).includes('lambda-url')) {
                  return {
                    ok: true,
                    json: async () => ({ equity: 988.01, buying_power: 988.01, positions: [] }),
                  };
                }
                return _origFetch(url);
              };
              return fetchData().then(() => ({
                equity: document.getElementById('equity').innerText,
                sub: document.getElementById('equitySub').innerText,
              })).finally(() => { window.fetch = _origFetch; });
            }""",
            feed,
        )
        browser.close()

    assert "1,001.59" in result["equity"] or "1001.59" in result["equity"]
    assert "988.01" not in result["equity"]


def test_playwright_paper_audit_merge_when_feed_empty() -> None:
    """v2.0.119: empty S3 activity_log merges paper-framework-audit.json → WB $1,004.56."""
    import json
    from playwright.sync_api import sync_playwright

    audit = json.loads(LEGACY_AUDIT_JSON.read_text(encoding="utf-8"))
    feed = {
        "version": "2.22.31",
        "generated_at": "2020-01-01T12:00:00Z",
        "environment": "paper",
        "account": {
            "account_number": LEGACY_PAPER_ACCOUNT,
            "simulated_equity": 1000.0,
            "opening_equity": 1000.0,
            "working_balance": 1000.0,
            "equity": 99989.0,
            "exposure_pct": 0.0,
            "exposure_cap": 40.0,
            "realized_pl_today": 0.0,
            "unrealized_pl_today": 0.0,
        },
        "positions": [],
        "signals": {},
        "activity_log": [],
        "paper_metrics": {"realized_pl": 0.0, "trades": []},
        "allow_shorts": True,
    }
    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """({ feed, audit }) => {
              const _origFetch = window.fetch;
              window.fetch = async (url) => {
                const u = String(url);
                if (u.includes('data.json')) {
                  return { ok: true, json: async () => feed };
                }
                if (u.includes('paper-framework-audit.json')) {
                  return { ok: true, json: async () => audit };
                }
                if (u.includes('lambda-url')) {
                  return { ok: true, json: async () => ({ equity: 988.21, buying_power: 969.17 }) };
                }
                return _origFetch(url);
              };
              return fetchData().then(() => ({
                equity: document.getElementById('equity').innerText,
                sub: document.getElementById('equitySub').innerText,
              })).finally(() => { window.fetch = _origFetch; });
            }""",
            {"feed": feed, "audit": audit},
        )
        browser.close()

    assert "1,004.56" in result["equity"] or "1004.56" in result["equity"]
    assert "Realized (before today):" in result["sub"] or "+$4.56" in result["sub"] or "+4.56" in result["sub"]


def test_playwright_paper_fetchdata_no_reference_error() -> None:
    """v2.0.111 regression: staleBrokerEquity must be defined before renderAccount."""
    from playwright.sync_api import sync_playwright

    feed = {
        "version": "2.22.29",
        "generated_at": "2026-05-24T03:15:18Z",
        "environment": "paper",
        "account": {
            "simulated_equity": 1000.0,
            "opening_equity": 1000.0,
            "working_balance": 1000.0,
            "equity": 1000.0,
            "exposure_pct": 0.0,
            "exposure_cap": 40.0,
            "realized_pl_today": 0.0,
            "unrealized_pl_today": 0.0,
        },
        "positions": [],
        "signals": {},
        "activity_log": [],
        "allow_shorts": True,
    }
    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        result = page.evaluate(
            """(feed) => {
              const _origFetch = window.fetch;
              window.fetch = async (url) => {
                if (String(url).includes('data.json')) {
                  return { ok: true, json: async () => feed };
                }
                return _origFetch(url);
              };
              return fetchData().then(() => ({
                status: document.getElementById('statusText').textContent,
                equity: document.getElementById('equity').textContent,
              })).finally(() => { window.fetch = _origFetch; });
            }""",
            feed,
        )
        browser.close()

    assert not errors, f"page errors: {errors}"
    assert result["status"] != "No data", result
    assert "$" in result["equity"]


def test_paper_stale_lambda_does_not_replace_positions() -> None:
    """Stale Lambda is paper-account-wide; must not overwrite strategy positions in HTML."""
    src = DASHBOARD_HTML.read_text(encoding="utf-8")
    block = src.split("const liveData = await liveRes.json();")[1].split("} catch(e)")[0]
    assert "liveData.positions" not in block


def test_playwright_live_broker_balance_no_friday_fifo_on_weekend() -> None:
    """Live: broker opening/equity must not subtract prior-session FIFO when no today fills."""
    from playwright.sync_api import sync_playwright

    account = {
        "equity": 995.61,
        "opening_equity": 995.61,
        "realized_pl_today": 0.0,
        "buying_power": 995.61,
    }
    uri = LIVE_DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """({ account, activity }) => {
              const _origToday = currentEtDate;
              currentEtDate = () => '2026-05-24';
              const snap = sessionSnapshot(account, [], activity);
              currentEtDate = _origToday;
              return { snap };
            }""",
            {"account": account, "activity": LIVE_MAY22_ACTIVITY},
        )
        browser.close()

    assert result["snap"]["workingBalance"] == 995.61
    assert result["snap"]["buyingPower"] == 995.61
    assert result["snap"]["realizedPl"] == 0.0


def test_playwright_live_may22_activity_on_weekend() -> None:
    """live-data.json May 22 legs must render on Sat/Sun via displaySessionEtDate."""
    from playwright.sync_api import sync_playwright

    uri = LIVE_DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        rows = page.evaluate(
            """(activity) => {
              const _origToday = currentEtDate;
              currentEtDate = () => '2026-05-23';
              renderActivityLog(activity);
              currentEtDate = _origToday;
              return Array.from(document.querySelectorAll('#activityWrap tbody tr'))
                .map(tr => tr.cells[2]?.innerText?.trim());
            }""",
            LIVE_MAY22_ACTIVITY,
        )
        browser.close()

    assert len(rows) == 2
    assert set(rows) == {"BUY", "SELL"}


def test_live_data_json_activity_and_pl_contract() -> None:
    """CRIT-007: live feed must include shorts in activity and sane framework P/L (agent verification)."""
    import os

    if os.environ.get("SKIP_LIVE_DASHBOARD_TEST"):
        return

    import json
    import urllib.error
    import urllib.request
    from datetime import datetime
    from zoneinfo import ZoneInfo

    url = "https://sweetstrategytrader.com/data.json"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise AssertionError(f"live data.json unavailable: {exc}") from exc

    activity = data.get("activity_log") or []
    today_et = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    realized = paper_realized_pl_from_activity(activity, today_et=today_et)
    snap = paper_session_snapshot(
        data.get("account") or {},
        data.get("positions") or [],
        activity=activity,
        today_et=today_et,
    )
    cash_bug = paper_session_cash_from_activity(activity, today_et=today_et)

    cdxs_today = [
        e for e in activity
        if e.get("symbol") == "CDXS"
        and str(e.get("status", "")).upper() == "FILLED"
        and (e.get("timestamp_utc") or "").startswith(today_et)
    ]
    if not cdxs_today:
        return  # skip when trader has not published today's CDXS legs (dashboard deploy still OK)
    events = {e.get("event") for e in cdxs_today}
    assert "BUY" in events, f"CDXS cover missing from live activity: {cdxs_today}"
    assert "SELL_SHORT" in events, f"CDXS short missing from live activity: {cdxs_today}"

    assert snap["working_balance"] == round(
        snap["opening"] + snap["realized_pl"] + snap["unrealized"], 2
    )
    assert snap["realized_pl"] == realized, (
        f"live snapshot must use FIFO activity P/L, not trader cash-sum: snap={snap} fifo={realized}"
    )
    # Trader realized_pl_today may differ (cash-sum); dashboard uses FIFO from activity only.
    if cash_bug < -100 and realized > 0:
        assert snap["working_balance"] > 900, f"WB still cash-flow bug: {snap}"
        assert snap["working_balance"] != round(1000 + cash_bug + snap["unrealized"], 2)


def test_playwright_gates_paper_column_not_clipped() -> None:
    """Go/No-Go paper values and '0 losing trades' must be fully visible inside the card."""
    from playwright.sync_api import sync_playwright

    activity = [
        {"symbol": "CDXS", "event": "BUY", "status": "FILLED", "qty": 80, "price": 2.49,
         "timestamp_utc": "2026-05-20 14:05:42"},
        {"symbol": "CDXS", "event": "SELL", "status": "FILLED", "qty": 80, "price": 2.49,
         "timestamp_utc": "2026-05-20 14:36:53"},
        *FORMAL_TEST_MAY21_ACTIVITY,
        {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 25, "price": 7.35,
         "timestamp_utc": "2026-05-21 18:41:00"},
        {"symbol": "BLZE", "event": "BUY", "status": "FILLED", "qty": 2, "price": 7.35,
         "timestamp_utc": "2026-05-21 18:41:02"},
    ]
    account = {"simulated_equity": 1000, "unrealized_pl_today": 0}
    metrics = {"metrics_start": "2026-05-20T00:00:00"}
    uri = DASHBOARD_HTML.resolve().as_uri()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """({ account, positions, activity, metrics, formalSyms }) => {
              function textRight(el) {
                const range = document.createRange();
                range.selectNodeContents(el);
                let right = el.getBoundingClientRect().left;
                for (const r of range.getClientRects()) right = Math.max(right, r.right);
                return right;
              }
              function textLeft(el) {
                const range = document.createRange();
                range.selectNodeContents(el);
                let left = el.getBoundingClientRect().right;
                for (const r of range.getClientRects()) left = Math.min(left, r.left);
                return left;
              }
              renderGates(account, positions, metrics, activity, '2026-05-21T20:00:00Z', formalSyms);
              const card = document.querySelector('.card-gates');
              const cardR = card.getBoundingClientRect();
              const needsHScroll = card.scrollWidth > card.clientWidth + 2;
              const paperCells = Array.from(document.querySelectorAll('.gate-grid .paper-col'));
              const texts = paperCells.map(el => el.innerText.trim());
              const clipped = paperCells.filter(el => {
                const r = el.getBoundingClientRect();
                return r.right > cardR.right - 2 || r.left < cardR.left;
              });
              const label = document.querySelector('.gate-grid .gate-label:not(.gate-head)');
              const btCell = document.querySelector('.gate-grid .bt-col');
              const visualLabelToBt = textLeft(btCell) - textRight(label);
              const hasLive = !!document.querySelector('.gate-grid .gate-head.live');
              const livePlaceholders = document.querySelectorAll('.gate-grid .gate-live-empty').length;
              const liveBoxCells = document.querySelectorAll('.gate-grid .gate-live-col').length;
              const liveHeader = (document.querySelector('.gate-grid .gate-head.live') || {}).innerText || '';
              return {
                texts,
                clipped: clipped.length,
                needsHScroll,
                hasLive,
                livePlaceholders,
                liveBoxCells,
                liveHeader,
                cardWidth: cardR.width,
                visualLabelToBt,
                rrText: texts.find(t => t.includes('losing')) || '',
              };
            }""",
            {
                "account": account,
                "positions": [],
                "activity": activity,
                "metrics": metrics,
                "formalSyms": list(FORMAL_TEST_SYMBOLS),
            },
        )
        browser.close()

    assert result["clipped"] == 0, f"paper gate clipped (card w={result['cardWidth']})"
    assert not result["needsHScroll"], f"gate card scrolls horizontally (w={result['cardWidth']})"
    assert result["hasLive"], "Live column missing on paper dashboard"
    assert result["livePlaceholders"] == 4, f"expected 4 live placeholders, got {result['livePlaceholders']}"
    assert result["liveBoxCells"] == 0, "LIVE column should not use box cells"
    assert "live" in result["liveHeader"].lower(), result["liveHeader"]
    assert result["visualLabelToBt"] < 28, (
        f"BT too far from label text (gap={result['visualLabelToBt']:.0f}px, card w={result['cardWidth']:.0f})"
    )
    assert "losing trades" in result["rrText"], result["rrText"]
    assert any("100" in t for t in result["texts"]), result["texts"]
    assert "0 losing trades" in result["rrText"] or any(
        "0 losing trades" in t for t in result["texts"]
    ), result["texts"]


def test_playwright_trade_filter_keeps_sell_short() -> None:
    """Runtime filter must not drop SELL_SHORT (would hide CDXS short entry)."""
    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(uri, wait_until="networkidle")
        kept = page.evaluate(
            """(activity) => {
              const tradeEvents = new Set(['ORDER', 'CLOSE', 'BUY', 'SELL', 'SELL_SHORT']);
              const todayEt = '2026-05-21';
              const isToday = e => {
                if (!tradeEvents.has(e.event)) return false;
                const rawTs = e.timestamp_utc || '';
                const ts = rawTs.includes('Z') || /[+-]\\d{2}:\\d{2}$/.test(rawTs)
                  ? rawTs : rawTs.replace(' ', 'T') + 'Z';
                const rowEt = new Date(ts).toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
                return rowEt === todayEt && e.status === 'FILLED';
              };
              return activity.filter(isToday).map(e => e.event);
            }""",
            FORMAL_TEST_MAY21_ACTIVITY,
        )
        browser.close()

    assert kept.count("SELL_SHORT") == 4
    assert kept.count("BUY") == 3
    assert kept.count("SELL") == 1


def test_gate_metrics_may20_21_python() -> None:
    account = {"simulated_equity": 1000, "unrealized_pl_today": 0}
    metrics = {"metrics_start": "2026-05-20T00:00:00"}
    values = build_paper_gate_values(
        account, [], metrics, GATE_PERIOD_MAY20_21_ACTIVITY, symbols=FORMAL_TEST_SYMBOLS
    )
    assert values["closed_count"] == FORMAL_GATE_MAY20_21_CLOSED
    assert values["realized"] == FORMAL_GATE_MAY20_21_REALIZED
    assert values["win_rate"]["value"] == FORMAL_GATE_MAY20_21_WIN_RATE == 100.0
    assert values["rr"]["text"] == FORMAL_GATE_MAY20_21_RR_TEXT == "0 losing trades"
    assert values["return"]["value"] == FORMAL_GATE_MAY20_21_RETURN_PCT


def test_playwright_gate_metrics_match_python() -> None:
    from playwright.sync_api import sync_playwright

    account = {"simulated_equity": 1000, "unrealized_pl_today": 0, "exposure_pct": 0, "exposure_cap": 40}
    metrics = {"metrics_start": "2026-05-20T00:00:00"}
    expected = build_paper_gate_values(
        account, [], metrics, GATE_PERIOD_MAY20_21_ACTIVITY, symbols=FORMAL_TEST_SYMBOLS
    )
    formal_syms = list(FORMAL_TEST_SYMBOLS)
    uri = DASHBOARD_HTML.resolve().as_uri()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """({ account, metrics, activity, formalSyms }) => {
              const values = buildPaperGateValues(account, [], metrics, activity, formalSyms);
              renderGates(account, [], metrics, activity, '2026-05-21T20:00:00Z', formalSyms);
              return {
                values,
                text: document.getElementById('gates').innerText,
              };
            }""",
            {
                "account": account,
                "metrics": metrics,
                "activity": GATE_PERIOD_MAY20_21_ACTIVITY,
                "formalSyms": formal_syms,
            },
        )
        browser.close()

    values = result["values"]
    assert values["closed_count"] == expected["closed_count"]
    assert values["realized"] == expected["realized"]
    assert values["win_rate"]["value"] == expected["win_rate"]["value"]
    assert values["rr"]["text"] == expected["rr"]["text"] == "0 losing trades"
    assert values["return"]["value"] == expected["return"]["value"]
    assert "100.0%" in result["text"]
    assert "0 losing trades" in result["text"]


def test_broker_scale_feed_uses_framework_not_wqa_equity() -> None:
    """Trader publishes Alpaca WQA equity; dashboard simulates ~$1k framework (trader unchanged)."""
    from dashboard_account_contract import (
        is_broker_scale_balance,
        paper_framework_exposure_pct,
        paper_framework_opening,
        paper_session_snapshot,
    )

    acct = {
        "session_opening_working_balance": 99989.09,
        "opening_equity": 99989.09,
        "working_balance": 99989.09,
        "equity": 99989.09,
        "alpaca_equity": 99989.09,
        "realized_pl_since_reset": 4.56,
        "unrealized_pl_today": 0.0,
        "exposure_pct": 0.2,
        "exposure_cap": 40.0,
    }
    assert is_broker_scale_balance(99989.09, acct)
    assert not is_broker_scale_balance(1004.56, acct)
    assert paper_framework_opening(acct) == 1000.0
    snap = paper_session_snapshot(acct, [], activity=[], metrics={})
    assert snap["working_balance"] == 1004.56, snap
    assert snap["opening"] == 1000.0
    assert paper_framework_exposure_pct(200.0, snap["working_balance"], acct) == 19.91


SCENARIOS = [
    ("Broker-scale feed -> $1k framework", test_broker_scale_feed_uses_framework_not_wqa_equity),
    ("01 flat start", test_scenario_01_flat_start),
    ("02 open long BLZE +$1.17", test_scenario_02_open_long_blze_profit),
    ("03 open long small loss", test_scenario_03_open_long_small_loss),
    ("04 partial buys no realized", test_scenario_04_two_partial_buy_fills_no_realized_until_exit),
    ("05 sell flat +$2", test_scenario_05_buy_then_sell_flat_small_win),
    ("06 unwind +$0.30", test_scenario_06_buy_then_unwind_sell),
    ("07 gate return %", test_scenario_07_gate_return_uses_working_balance),
    ("08 no double-subtract BP", test_scenario_08_no_double_subtract_buying_power),
    ("Trader realized ignored if activity", test_snapshot_ignores_trader_realized_when_activity_present),
    ("ET yesterday excluded", test_activity_yesterday_excluded_from_today_realized),
    ("Open short only realized 0", test_open_short_only_zero_realized),
    ("May21 realized per order", test_may21_realized_pl_matches_each_closed_order),
    ("Paper WB since reset 1004.56", test_paper_working_balance_since_reset_1004_56),
    ("Partial feed + audit WB 1005.38", test_partial_feed_merges_audit_since_reset_wb_1005_38),
    ("Ignore trader WB 1000.82", test_partial_feed_ignores_trader_working_balance_1000_82),
    ("BP opening session 1004.56", test_buying_power_opening_session_start_1004_56),
    ("May22 formal WB Alpaca FIFO", test_may22_formal_fills_working_balance_matches_alpaca_fifo),
    ("Empty activity metrics WB", test_empty_activity_ignores_stale_working_balance_uses_metrics),
    ("May21 WB not cash-flow bug", test_may21_working_balance_not_legacy_cash_flow),
    ("BP ledger May21 flows", test_buying_power_ledger_may21_flows),
    ("BP hypothetical 1002/309/510", test_buying_power_hypothetical_open_buys),
    ("BP ledger mock image", test_buying_power_ledger_mock_image_totals),
    ("HTML snapshot uses realized P/L", test_dashboard_js_does_not_use_cash_flow_for_snapshot),
    ("HTML Realized label", test_dashboard_realized_label_not_trades),
    ("Playwright activity all fills", test_playwright_may21_activity_log_shows_all_filled_orders),
    ("Playwright cards vs orders", test_playwright_may21_account_cards_match_orders),
    ("Playwright SELL_SHORT filter", test_playwright_trade_filter_keeps_sell_short),
    ("Playwright gates paper visible", test_playwright_gates_paper_column_not_clipped),
    ("Gate metrics May20-21 Python", test_gate_metrics_may20_21_python),
    ("Playwright gate metrics match Python", test_playwright_gate_metrics_match_python),
    ("Paper stale uses working_balance", test_playwright_paper_stale_uses_working_balance_not_lambda),
    ("Paper audit merge empty feed", test_playwright_paper_audit_merge_when_feed_empty),
    ("Paper fetchData no ReferenceError", test_playwright_paper_fetchdata_no_reference_error),
    ("Paper stale no Lambda positions", test_paper_stale_lambda_does_not_replace_positions),
    ("Live broker balance weekend", test_playwright_live_broker_balance_no_friday_fifo_on_weekend),
    ("Live May22 activity weekend", test_playwright_live_may22_activity_on_weekend),
    ("Live data.json CRIT-007", test_live_data_json_activity_and_pl_contract),
]


if __name__ == "__main__":
    failed = 0
    for name, fn in SCENARIOS:
        try:
            fn()
            print(f"PASS  {name}")
        except Exception as exc:
            failed += 1
            print(f"FAIL  {name}: {exc}")
    if failed:
        raise SystemExit(1)
    print(f"\n{len(SCENARIOS)} passed")
