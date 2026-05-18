"""
===============================================================
Program: test_suite
Version: 1.2.0
Date: 2026-05-09
Author: Kenneth + Copilot
Description:
    End-to-end test suite for the trading system.
    No real credentials needed — uses fixture settings injected
    via load_settings(settings_dir=...) and a mock SMTP server.

    Run:
        python test_suite.py

    Exit code 0 = all passed. Exit code 1 = any failure.

Changelog:
    1.2.0 - Added trade_logger tests: CSV/SQLite write, summary,
            signal logging, order logging with temp directory isolation.
    1.1.0 - Added email_alerter tests: format_email(), send_alert()
            with mock SMTP, all four alert types.
    1.0.0 - Initial release (config_loader tests).
===============================================================
"""

import json
import os
import sys
import tempfile
import smtplib
from pathlib import Path
from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------
# Fixture settings (no real secrets)
# ---------------------------------------------------------------
FIXTURE_SETTINGS = {
    "key_last_rotated": "2026-05-09",
    "broker": {
        "api_key":    "TEST_KEY",
        "secret_key": "TEST_SECRET",
        "base_url":   "https://paper-api.alpaca.markets",
    },
    "notifier": {
        "email_user":   "test@example.com",
        "email_pass":   "TEST_PASS",
        "smtp_server":  "smtp.mail.att.net",
        "smtp_port":    587,
    },
    "git_config": {
        "username":  "testuser",
        "repo_name": "trading-bot",
        "token":     "TEST_TOKEN",
    },
    "schwab": {
        "app_key":      "TEST_SCHWAB_KEY",
        "app_secret":   "TEST_SCHWAB_SECRET",
        "callback_url": "https://127.0.0.1:8182",
        "token_path":   "C:\\Temp\\test_schwab_token.json",
    },
}

# ---------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------
_results: list = []

def _run(name: str, fn) -> None:
    try:
        fn()
        _results.append((name, "PASS", ""))
        print(f"  PASS  {name}")
    except Exception as exc:
        _results.append((name, "FAIL", str(exc)))
        print(f"  FAIL  {name}")
        print(f"        {exc}")


def _make_settings_dir() -> Path:
    tmp = Path(tempfile.mkdtemp())
    with open(tmp / "settings.json", "w", encoding="utf-8") as f:
        json.dump(FIXTURE_SETTINGS, f, indent=2)
    return tmp

# ---------------------------------------------------------------
# Imports
# ---------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_loader as cl
import email_alerter as ea
import trade_logger as tl

# ---------------------------------------------------------------
# CONFIG LOADER TESTS (unchanged from v1.0.0)
# ---------------------------------------------------------------

def test_load_settings_plaintext():
    tmp = _make_settings_dir()
    settings = cl.load_settings(settings_dir=tmp)
    assert "broker" in settings


def test_schema_validation_passes():
    cl.validate_settings(FIXTURE_SETTINGS)


def test_schema_validation_fails_missing_section():
    bad = {"broker": {"api_key": "", "secret_key": "", "base_url": ""}, "notifier": {"email_user": "", "email_pass": "", "smtp_server": "", "smtp_port": 587}}
    try:
        cl.validate_settings(bad)
        raise AssertionError("Expected KeyError was not raised")
    except KeyError:
        pass


def test_schema_validation_fails_missing_key():
    bad = json.loads(json.dumps(FIXTURE_SETTINGS))
    del bad["broker"]["api_key"]
    try:
        cl.validate_settings(bad)
        raise AssertionError("Expected KeyError was not raised")
    except KeyError:
        pass


def test_get_broker_config():
    cfg = cl.get_broker_config(FIXTURE_SETTINGS)
    assert "api_key" in cfg and "secret_key" in cfg and "base_url" in cfg
    assert cfg["base_url"] == "https://paper-api.alpaca.markets"


def test_get_email_config_port_is_int():
    cfg = cl.get_email_config(FIXTURE_SETTINGS)
    assert isinstance(cfg["smtp_port"], int), f"Expected int, got {type(cfg['smtp_port'])}"
    assert cfg["smtp_port"] == 587


def test_get_git_config():
    cfg = cl.get_git_config(FIXTURE_SETTINGS)
    for key in ("username", "repo_name", "token"):
        assert key in cfg


def test_env_override():
    os.environ["_TEST_ENV_VAR"] = "from_env"
    result = cl._env_or("from_settings", "_TEST_ENV_VAR")
    assert result == "from_env"
    del os.environ["_TEST_ENV_VAR"]
    result2 = cl._env_or("from_settings", "_TEST_ENV_VAR")
    assert result2 == "from_settings"


def test_env_override_empty_string_falls_back():
    os.environ["_TEST_ENV_VAR"] = ""
    result = cl._env_or("from_settings", "_TEST_ENV_VAR")
    assert result == "from_settings"
    del os.environ["_TEST_ENV_VAR"]


def test_logger_redacts_key_name():
    import logging
    filt   = cl.RedactingFilter()
    record = logging.LogRecord(
        name="test", level=logging.INFO,
        pathname="", lineno=0,
        msg="api_key=SUPER_SECRET", args=(), exc_info=None,
    )
    filt.filter(record)
    assert "SUPER_SECRET" not in str(record.msg)
    assert "REDACTED" in str(record.msg)


def test_logger_redacts_registered_value():
    import logging
    cl.RedactingFilter.register_secret("MY_RUNTIME_SECRET_XYZ")
    filt   = cl.RedactingFilter()
    record = logging.LogRecord(
        name="test", level=logging.INFO,
        pathname="", lineno=0,
        msg="Connected with key MY_RUNTIME_SECRET_XYZ today",
        args=(), exc_info=None,
    )
    filt.filter(record)
    assert "MY_RUNTIME_SECRET_XYZ" not in str(record.msg)


def test_missing_settings_file_raises():
    empty_dir = Path(tempfile.mkdtemp())
    try:
        cl.load_settings(settings_dir=empty_dir)
        raise AssertionError("Expected FileNotFoundError was not raised")
    except FileNotFoundError:
        pass


def test_key_rotation_check_no_field():
    s = json.loads(json.dumps(FIXTURE_SETTINGS))
    del s["key_last_rotated"]
    cl._check_key_rotation(s)


def test_key_rotation_check_bad_format():
    s = json.loads(json.dumps(FIXTURE_SETTINGS))
    s["key_last_rotated"] = "not-a-date"
    cl._check_key_rotation(s)


# ---------------------------------------------------------------
# EMAIL ALERTER TESTS  ← new in v1.1.0
# ---------------------------------------------------------------

def test_format_email_buy():
    """format_email() BUY: subject contains BUY and symbol."""
    event = {
        "type": "BUY", "symbol": "SPY", "qty": 10,
        "price": 500.00, "stop_loss": 490.00,
        "take_profit": 520.00, "equity": 100000.00,
    }
    subject, html = ea.format_email(event)
    assert "BUY"  in subject
    assert "SPY"  in subject
    assert "500"  in html
    assert "490"  in html   # stop loss
    assert "520"  in html   # take profit


def test_format_email_sell():
    """format_email() SELL: subject contains SELL and symbol."""
    event = {
        "type": "SELL", "symbol": "QQQ", "qty": 5,
        "price": 440.00, "stop_loss": 449.00,
        "take_profit": 422.00, "equity": 100000.00,
    }
    subject, html = ea.format_email(event)
    assert "SELL" in subject
    assert "QQQ"  in subject


def test_format_email_error():
    """format_email() ERROR: subject contains 'error'."""
    event = {"type": "ERROR", "message": "API timeout", "traceback": ""}
    subject, html = ea.format_email(event)
    assert "error" in subject.lower()
    assert "API timeout" in html


def test_format_email_startup():
    """format_email() STARTUP: subject contains 'started'."""
    event = {"type": "STARTUP", "symbols": ["SPY", "QQQ"], "equity": 100000.0}
    subject, html = ea.format_email(event)
    assert "started" in subject.lower()


def test_format_email_shutdown():
    """format_email() SHUTDOWN: subject contains 'stopped'."""
    event = {"type": "SHUTDOWN", "symbols": ["SPY", "QQQ"], "equity": 99500.0}
    subject, html = ea.format_email(event)
    assert "stopped" in subject.lower()


def test_send_alert_uses_smtp(monkeypatch=None):
    """send_alert() opens SMTP connection and calls sendmail."""
    mock_smtp = MagicMock()
    mock_smtp_instance = MagicMock()
    mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_smtp_instance)
    mock_smtp.return_value.__exit__  = MagicMock(return_value=False)

    event = {
        "type": "BUY", "symbol": "SPY", "qty": 5,
        "price": 500.0, "stop_loss": 490.0,
        "take_profit": 520.0, "equity": 100000.0,
    }

    with patch("smtplib.SMTP", mock_smtp):
        result = ea.send_alert(event, settings=FIXTURE_SETTINGS)

    assert result is True
    mock_smtp_instance.starttls.assert_called_once()
    mock_smtp_instance.login.assert_called_once()
    mock_smtp_instance.sendmail.assert_called_once()


def test_send_alert_auth_failure_returns_false():
    """send_alert() returns False (not raise) on auth failure."""
    mock_smtp = MagicMock()
    mock_smtp_instance = MagicMock()
    mock_smtp_instance.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Bad")
    mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_smtp_instance)
    mock_smtp.return_value.__exit__  = MagicMock(return_value=False)

    with patch("smtplib.SMTP", mock_smtp):
        result = ea.send_alert(
            {"type": "BUY", "symbol": "SPY", "qty": 1,
             "price": 500.0, "stop_loss": 490.0,
             "take_profit": 520.0, "equity": 100000.0},
            settings=FIXTURE_SETTINGS,
        )
    assert result is False


def test_send_alert_network_error_returns_false():
    """send_alert() returns False (not raise) on connection error."""
    with patch("smtplib.SMTP", side_effect=ConnectionRefusedError("no server")):
        result = ea.send_alert(
            {"type": "ERROR", "message": "test", "traceback": ""},
            settings=FIXTURE_SETTINGS,
        )
    assert result is False


def test_alert_buy_helper():
    """alert_buy() convenience wrapper calls send_alert correctly."""
    with patch("email_alerter.send_alert", return_value=True) as mock_send:
        ea.alert_buy("SPY", 10, 500.0, 490.0, 520.0, 100000.0, FIXTURE_SETTINGS)
        call_event = mock_send.call_args[0][0]
        assert call_event["type"]   == "BUY"
        assert call_event["symbol"] == "SPY"
        assert call_event["qty"]    == 10


def test_alert_error_helper():
    """alert_error() convenience wrapper sets type=ERROR."""
    with patch("email_alerter.send_alert", return_value=True) as mock_send:
        ea.alert_error("Something broke", None, FIXTURE_SETTINGS)
        call_event = mock_send.call_args[0][0]
        assert call_event["type"] == "ERROR"
        assert "Something broke" in call_event["message"]


# ---------------------------------------------------------------
# TRADE LOGGER TESTS  <- new in v1.2.0
# ---------------------------------------------------------------
import tempfile, sqlite3

def _tmp_log_dir():
    """Point trade_logger at a fresh temp directory for each test."""
    tmp = Path(tempfile.mkdtemp())
    tl.ORDERS_CSV  = tmp / "orders.csv"
    tl.SIGNALS_CSV = tmp / "signals.csv"
    tl.DB_PATH     = tmp / "trades.db"
    return tmp


def test_init_db_creates_tables():
    """init_db() creates orders and signals tables."""
    _tmp_log_dir()
    tl.init_db()
    with sqlite3.connect(str(tl.DB_PATH)) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "orders"  in tables
    assert "signals" in tables


def test_log_order_writes_csv_and_db():
    """log_order() appends a row to both CSV and SQLite."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy", 10, 500.0, 490.0, 520.0, 100000.0)

    # CSV check
    import csv as _csv
    with open(tl.ORDERS_CSV, newline="") as f:
        rows = list(_csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["symbol"] == "SPY"
    assert rows[0]["side"]   == "buy"
    assert float(rows[0]["entry_price"]) == 500.0

    # SQLite check
    with sqlite3.connect(str(tl.DB_PATH)) as conn:
        row = conn.execute("SELECT * FROM orders").fetchone()
    assert row is not None


def test_log_signal_writes_csv_and_db():
    """log_signal() appends a row to both CSV and SQLite."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_signal("QQQ", "HOLD", ema_fast=440.1, ema_slow=438.5,
                  rsi=55.2, position_qty=0.0, equity=100000.0)

    import csv as _csv
    with open(tl.SIGNALS_CSV, newline="") as f:
        rows = list(_csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["symbol"] == "QQQ"
    assert rows[0]["signal"] == "HOLD"


def test_log_order_risk_reward_buy():
    """log_order() calculates risk/reward correctly for a buy.""",
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy", 10, 500.0, 490.0, 520.0, 100000.0)
    orders = tl.get_orders()
    assert len(orders) == 1
    assert abs(orders[0]["risk_amt"]   - 10.0) < 0.01
    assert abs(orders[0]["reward_amt"] - 20.0) < 0.01


def test_log_order_risk_reward_sell():
    """log_order() calculates risk/reward correctly for a sell.""",
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "sell", 5, 500.0, 510.0, 480.0, 100000.0)
    orders = tl.get_orders()
    assert abs(orders[0]["risk_amt"]   - 10.0) < 0.01
    assert abs(orders[0]["reward_amt"] - 20.0) < 0.01


def test_get_summary_no_orders():
    """get_summary() returns a message when no orders logged.""",
    _tmp_log_dir()
    tl.init_db()
    result = tl.get_summary()
    assert "No orders" in result


def test_get_summary_with_orders():
    """get_summary() returns stats when orders exist.""",
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy",  10, 500.0, 490.0, 520.0, 100000.0)
    tl.log_order("QQQ", "sell",  5, 440.0, 449.0, 422.0, 100000.0)
    result = tl.get_summary()
    assert "Total orders   : 2" in result
    assert "SPY" in result
    assert "QQQ" in result


def test_get_recent_signals_filter():
    """get_recent_signals() filters by symbol correctly.""",
    _tmp_log_dir()
    tl.init_db()
    tl.log_signal("SPY", "BUY",  equity=100000.0)
    tl.log_signal("QQQ", "HOLD", equity=100000.0)
    spy_sigs = tl.get_recent_signals(symbol="SPY")
    assert len(spy_sigs) == 1
    assert spy_sigs[0]["symbol"] == "SPY"


def test_get_orders_filter():
    """get_orders() filters by symbol correctly.""",
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy",  10, 500.0, 490.0, 520.0, 100000.0)
    tl.log_order("QQQ", "sell",  5, 440.0, 449.0, 422.0, 100000.0)
    spy_orders = tl.get_orders(symbol="SPY")
    assert len(spy_orders) == 1
    assert spy_orders[0]["symbol"] == "SPY"


def test_csv_created_with_header():
    """CSV files are created with a header row on first write.""",
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy", 10, 500.0, 490.0, 520.0, 100000.0)
    import csv as _csv
    with open(tl.ORDERS_CSV, newline="") as f:
        reader = _csv.reader(f)
        header = next(reader)
    assert "symbol" in header
    assert "entry_price" in header
    assert "stop_loss" in header


# ---------------------------------------------------------------
# TEST REGISTRY
# ---------------------------------------------------------------
TESTS = [
    # --- config_loader ---
    ("Load settings (plaintext)",            test_load_settings_plaintext),
    ("Schema validation — pass",             test_schema_validation_passes),
    ("Schema validation — missing section",  test_schema_validation_fails_missing_section),
    ("Schema validation — missing key",      test_schema_validation_fails_missing_key),
    ("get_broker_config keys",               test_get_broker_config),
    ("smtp_port is int",                     test_get_email_config_port_is_int),
    ("get_git_config keys",                  test_get_git_config),
    ("env override — set",                   test_env_override),
    ("env override — empty string fallback", test_env_override_empty_string_falls_back),
    ("Logger redacts key name",              test_logger_redacts_key_name),
    ("Logger redacts runtime value",         test_logger_redacts_registered_value),
    ("Missing file raises FileNotFoundError",test_missing_settings_file_raises),
    ("Key rotation — no field",              test_key_rotation_check_no_field),
    ("Key rotation — bad date format",       test_key_rotation_check_bad_format),
    # --- trade_logger ---
    ("init_db creates tables",              test_init_db_creates_tables),
    ("log_order — CSV and SQLite write",    test_log_order_writes_csv_and_db),
    ("log_signal — CSV and SQLite write",   test_log_signal_writes_csv_and_db),
    ("log_order — risk/reward (buy)",       test_log_order_risk_reward_buy),
    ("log_order — risk/reward (sell)",      test_log_order_risk_reward_sell),
    ("get_summary — no orders",             test_get_summary_no_orders),
    ("get_summary — with orders",           test_get_summary_with_orders),
    ("get_recent_signals — symbol filter",  test_get_recent_signals_filter),
    ("get_orders — symbol filter",          test_get_orders_filter),
    ("CSV created with header",             test_csv_created_with_header),
    # --- email_alerter ---
    ("format_email — BUY subject/body",      test_format_email_buy),
    ("format_email — SELL subject/body",     test_format_email_sell),
    ("format_email — ERROR subject/body",    test_format_email_error),
    ("format_email — STARTUP subject",       test_format_email_startup),
    ("format_email — SHUTDOWN subject",      test_format_email_shutdown),
    ("send_alert — SMTP called correctly",   test_send_alert_uses_smtp),
    ("send_alert — auth failure -> False",   test_send_alert_auth_failure_returns_false),
    ("send_alert — network error -> False",  test_send_alert_network_error_returns_false),
    ("alert_buy helper",                     test_alert_buy_helper),
    ("alert_error helper",                   test_alert_error_helper),
]

# ---------------------------------------------------------------
# RUNNER
# ---------------------------------------------------------------
if __name__ == "__main__":
    print("\n" + "=" * 55)
    print("  Trading System — Test Suite v1.2.0")
    print("=" * 55)

    for test_name, test_fn in TESTS:
        _run(test_name, test_fn)

    passed = sum(1 for _, r, _ in _results if r == "PASS")
    failed = sum(1 for _, r, _ in _results if r == "FAIL")
    total  = len(_results)

    print("=" * 55)
    print(f"  Results: {passed}/{total} passed", end="")
    if failed:
        print(f"  |  {failed} FAILED  <--")
    else:
        print("  —  ALL PASSED ✓")
    print("=" * 55 + "\n")

    sys.exit(0 if failed == 0 else 1)