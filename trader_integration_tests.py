"""
Integration-style tests for Alpaca_Trader (mocked Alpaca API + S3).

Run: py trader_integration_tests.py
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import Alpaca_Trader as AT

REQUIRED_PAYLOAD_KEYS = frozenset({
    "generated_at",
    "version",
    "environment",
    "dashboard_key",
    "account",
    "positions",
    "signals",
    "activity_log",
    "paper_metrics",
    "eod_state",
    "market_open",
})

REQUIRED_ACCOUNT_KEYS = frozenset({
    "equity",
    "buying_power",
    "exposure_pct",
    "exposure_cap",
    "opening_equity",
    "unrealized_pl_today",
    "realized_pl_today",
    "working_balance",
    "max_order_notional",
    "max_deployed_notional",
    "max_daily_balance_loss",
})


def _reset_eod_state() -> None:
    AT._entry_lockout = False
    AT._eod_lockout = False
    AT._eod_done = False
    AT._audit_done = False


def _mock_position(symbol: str = "BLZE", qty: int = 26) -> SimpleNamespace:
    return SimpleNamespace(
        symbol=symbol,
        side="long",
        qty=str(qty),
        avg_entry_price="7.45",
        current_price="7.50",
        unrealized_pl="1.30",
        market_value="195.00",
    )


def test_live_pdt_entry_blocked_at_daytrade_limit() -> None:
    _reset_eod_state()
    try:
        with patch.object(AT, "TRADING_ENV", "live"):
            with patch.object(
                AT,
                "get_live_pdt_account_fields",
                return_value={
                    "equity": 994.94,
                    "daytrade_count": 3,
                    "pattern_day_trader": False,
                    "trading_blocked": False,
                },
            ):
                assert AT.live_pdt_entry_blocked_reason() == "daytrade_limit"
                with patch.object(AT, "api") as mock_api:
                    with patch.object(AT, "capital_guard_allows_order", return_value=True):
                        assert AT.submit_bracket_order("PIII", 200.0, "buy", 7.44, 994.94) is None
                mock_api.submit_order.assert_not_called()
    finally:
        _reset_eod_state()


def test_paper_pdt_entry_guard_bypassed_v2239() -> None:
    """Paper lane bypasses OUR PDT entry guard (v2.23.9) so it can open positions
    before the rolling day-trade window clears; the flag re-enables it. Live still
    enforces (covered by test_live_pdt_entry_blocked_at_daytrade_limit)."""
    _reset_eod_state()
    try:
        fields = {
            "equity": 1000.0,
            "daytrade_count": 3,
            "pattern_day_trader": False,
            "trading_blocked": False,
        }
        with patch.object(AT, "TRADING_ENV", "paper"):
            with patch.object(AT, "get_live_pdt_account_fields", return_value=fields):
                # Default bypass: paper NOT blocked at daytrade_count >= 3.
                with patch.object(AT, "PAPER_PDT_ENTRY_GUARD_ENABLED", False):
                    assert AT.live_pdt_entry_blocked_reason() is None
                # Flag re-enables the paper guard -> blocks like live.
                with patch.object(AT, "PAPER_PDT_ENTRY_GUARD_ENABLED", True):
                    assert AT.live_pdt_entry_blocked_reason() == "daytrade_limit"
        # Live lane always enforces regardless of the paper flag (real money).
        with patch.object(AT, "TRADING_ENV", "live"):
            with patch.object(AT, "get_live_pdt_account_fields", return_value=fields):
                with patch.object(AT, "PAPER_PDT_ENTRY_GUARD_ENABLED", False):
                    assert AT.live_pdt_entry_blocked_reason() == "daytrade_limit"
    finally:
        _reset_eod_state()


def test_live_pdt_swing_skips_eod_flatten() -> None:
    """PDT swing skip is off (v2.23.3); EOD flatten always runs — swing helper only when enabled."""
    assert AT.LIVE_PDT_SWING_MODE is False
    _reset_eod_state()
    try:
        with patch.object(AT, "TRADING_ENV", "live"):
            assert AT.live_pdt_swing_mode_active() is False
            assert AT.eod_pdt_swing_skip() is False
            assert AT._eod_done is False
            with patch.object(AT, "live_pdt_swing_mode_active", return_value=True):
                with patch.object(
                    AT,
                    "get_live_pdt_account_fields",
                    return_value={"equity": 994.94},
                ):
                    with patch.object(AT, "api"):
                        assert AT.eod_pdt_swing_skip() is True
                        assert AT._eod_done is True
    finally:
        _reset_eod_state()


def test_symbol_t2_cooldown_blocks_bracket_submit() -> None:
    _reset_eod_state()
    AT._symbol_t2_earliest_reentry.clear()
    AT._symbol_t2_earliest_reentry["BLZE"] = __import__("datetime").date(2099, 1, 2)
    try:
        with patch.object(AT, "SYMBOL_T2_COOLDOWN_ENABLED", True):
            with patch.object(AT, "api") as mock_api:
                with patch.object(AT, "capital_guard_allows_order", return_value=True):
                    result = AT.submit_bracket_order("BLZE", 200.0, "buy", 7.44, 1000.0)
            assert result is None
            mock_api.submit_order.assert_not_called()
    finally:
        AT._symbol_t2_earliest_reentry.clear()
        _reset_eod_state()


def test_integration_entry_lockout_blocks_bracket_submit() -> None:
    _reset_eod_state()
    AT._entry_lockout = True
    try:
        with patch.object(AT, "api") as mock_api:
            with patch.object(AT, "capital_guard_allows_order", return_value=True):
                result = AT.submit_bracket_order("BLZE", 200.0, "buy", 7.44, 1000.0)
        assert result is None
        mock_api.submit_order.assert_not_called()
    finally:
        _reset_eod_state()


def test_entry_lockout_active_at_t15() -> None:
    assert AT.entry_lockout_active(15 * 60) is True
    assert AT.entry_lockout_active(14 * 60) is True
    assert AT.entry_lockout_active(15 * 60 + 1) is False
    assert AT.entry_lockout_active(20 * 60) is False


def test_integration_eod_lockout_blocks_bracket_submit() -> None:
    _reset_eod_state()
    AT._eod_lockout = True
    try:
        with patch.object(AT, "api") as mock_api:
            with patch.object(AT, "capital_guard_allows_order", return_value=True):
                result = AT.submit_bracket_order("BLZE", 200.0, "buy", 7.44, 1000.0)
        assert result is None
        mock_api.submit_order.assert_not_called()
    finally:
        _reset_eod_state()


def test_integration_eod_flatten_sets_lockout() -> None:
    _reset_eod_state()
    try:
        with patch.object(AT, "api") as mock_api:
            mock_api.cancel_all_orders.return_value = []
            mock_api.list_positions.return_value = []
            with patch.object(AT, "get_equity", return_value=1000.0):
                AT.eod_flatten()
        assert AT._eod_lockout is True
        assert AT._eod_done is True
        mock_api.cancel_all_orders.assert_called_once()
    finally:
        _reset_eod_state()


def test_integration_submit_bracket_alpaca_bracket_legs() -> None:
    _reset_eod_state()
    mock_order = SimpleNamespace(id="test-order-blze")
    try:
        with patch.object(AT, "live_pdt_entry_blocked_reason", return_value=None):
            with patch.object(AT, "api") as mock_api:
                mock_api.submit_order.return_value = mock_order
                with patch.object(AT, "capital_guard_allows_order", return_value=True):
                    with patch.object(AT, "alert_buy"):
                        with patch.object(AT, "log_order"):
                            oid = AT.submit_bracket_order(
                                "BLZE", 200.0, "buy", 7.44, 1000.0,
                            )
        assert oid == "test-order-blze"
        kw = mock_api.submit_order.call_args.kwargs
        assert kw["symbol"] == "BLZE"
        assert kw["order_class"] == "bracket"
        assert kw["qty"] == 26
        assert kw["stop_loss"]["stop_price"] == "7.29"
        assert kw["take_profit"]["limit_price"] == "7.74"
    finally:
        _reset_eod_state()


def test_integration_get_recent_fills_activity_amount() -> None:
    fill = SimpleNamespace(
        symbol=AT.SYMBOLS[0],
        side="buy",
        qty="13",
        price="7.45",
        transaction_time="2026-05-21T14:10:30Z",
    )
    with patch.object(AT, "api") as mock_api:
        mock_api.get_activities.return_value = [fill, fill]
        rows = AT.get_recent_alpaca_fills(limit=10)
    assert len(rows) == 2
    assert rows[0]["amount"] == -96.85
    assert rows[0]["event"] == "BUY"
    assert rows[0]["status"] == "FILLED"


def test_integration_sod_reconcile_clean_premarket() -> None:
    with patch.object(AT, "market_is_open", return_value=False):
        with patch.object(AT, "api") as mock_api:
            mock_api.list_positions.return_value = []
            mock_api.list_orders.return_value = []
            AT.sod_reconcile()


def test_integration_sod_reconcile_preserves_open_market_positions() -> None:
    pos = _mock_position()
    with patch.object(AT, "market_is_open", return_value=True):
        with patch.object(AT, "api") as mock_api:
            mock_api.list_positions.return_value = [pos]
            mock_api.list_orders.return_value = []
            with patch.object(AT, "check_for_unexpected_shorts") as mock_shorts:
                AT.sod_reconcile()
                mock_shorts.assert_called_once()


def test_integration_write_dashboard_data_payload_contract() -> None:
    _reset_eod_state()
    activity_row = {
        "timestamp_utc": "2026-05-21 14:10:30",
        "symbol": "BLZE",
        "event": "BUY",
        "status": "FILLED",
        "qty": 26,
        "price": 7.45,
        "amount": -193.70,
        "detail": "BUY 26x @ $7.4500",
    }
    paper_metrics = {
        "closed_trade_count": 0,
        "wins": 0,
        "losses": 0,
        "win_rate_pct": None,
        "realized_pl": 0.0,
        "avg_r": None,
        "realized_rr": None,
        "rr_available": False,
        "trades": [],
    }
    mock_acct = SimpleNamespace(
        buying_power="50000",
        equity="1000",
        account_number="PA3988IR7Q55",
    )
    captured: dict = {}

    def _put_object(**kwargs):
        captured["payload"] = json.loads(kwargs["Body"].decode("utf-8"))

    with patch.object(AT, "BOTO3_AVAILABLE", True):
        with patch.object(AT, "market_is_open", return_value=True):
            with patch.object(AT, "get_closed_trade_metrics", return_value=paper_metrics):
                with patch.object(AT, "get_recent_alpaca_fills", return_value=[activity_row]):
                    with patch.object(AT, "get_realized_pl_since_reset", return_value=0.0):
                        with patch.object(AT, "get_realized_pl_today", return_value=-193.70):
                            with patch.object(AT, "get_unrealized_pl_total", return_value=1.17):
                                with patch.object(AT, "get_total_exposure", return_value=194.87):
                                    with patch.object(AT, "get_working_balance", return_value=1000.0):
                                        with patch.object(AT, "get_equity", return_value=1000.0):
                                            with patch.object(AT.api, "get_account", return_value=mock_acct):
                                                with patch("boto3.client") as mock_boto:
                                                    mock_s3 = MagicMock()
                                                    mock_s3.put_object.side_effect = _put_object
                                                    mock_boto.return_value = mock_s3
                                                    AT._session_opening_working_balance = 1000.0
                                                    AT.write_dashboard_data(
                                                        1000.0,
                                                        {"BLZE": {"signal": "HOLD"}},
                                                        [_mock_position()],
                                                    )

    payload = captured["payload"]
    assert REQUIRED_PAYLOAD_KEYS <= payload.keys()
    assert REQUIRED_ACCOUNT_KEYS <= payload["account"].keys()
    assert "framework_trades_pl" not in payload["account"]
    assert payload["account"]["realized_pl_today"] == -193.70
    assert payload["account"]["working_balance"] == 1000.0
    assert "simulated_equity" not in payload["account"]
    assert payload["activity_log"][0]["amount"] == -193.70
    assert payload["positions"][0]["symbol"] == "BLZE"
    assert "lockout" in payload["eod_state"]


SCENARIOS = [
    ("Live PDT blocks at daytrade limit", test_live_pdt_entry_blocked_at_daytrade_limit),
    ("Paper PDT guard bypassed; live still blocks", test_paper_pdt_entry_guard_bypassed_v2239),
    ("Live PDT swing skips EOD flatten", test_live_pdt_swing_skips_eod_flatten),
    ("Entry lockout blocks bracket", test_integration_entry_lockout_blocks_bracket_submit),
    ("Entry lockout T-15 secs", test_entry_lockout_active_at_t15),
    ("EOD lockout blocks bracket", test_integration_eod_lockout_blocks_bracket_submit),
    ("EOD flatten sets lockout", test_integration_eod_flatten_sets_lockout),
    ("Bracket submit Alpaca legs", test_integration_submit_bracket_alpaca_bracket_legs),
    ("Fill activity amount sign", test_integration_get_recent_fills_activity_amount),
    ("SOD clean premarket", test_integration_sod_reconcile_clean_premarket),
    ("SOD preserve market open", test_integration_sod_reconcile_preserves_open_market_positions),
    ("write_dashboard_data payload", test_integration_write_dashboard_data_payload_contract),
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
