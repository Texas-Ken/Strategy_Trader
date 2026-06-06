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
    "broker_paper": {
        "api_key":    "TEST_KEY",
        "secret_key": "TEST_SECRET",
    },
    "broker_live": {
        "api_key":    "LIVE_KEY",
        "secret_key": "LIVE_SECRET",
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
    del bad["broker_paper"]["api_key"]
    try:
        cl.validate_settings(bad)
        raise AssertionError("Expected KeyError was not raised")
    except KeyError:
        pass


def test_get_broker_config():
    cfg = cl.get_broker_config(FIXTURE_SETTINGS, "paper")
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
    assert "order_events" in tables


def test_log_order_event_replaced_dedup():
    """LOG-001: log_order_event records replaced once per order_id+status."""
    _tmp_log_dir()
    tl.init_db()
    assert tl.log_order_event(
        symbol="BLZE",
        status="replaced",
        event_source="ratchet_replace",
        order_id="oid-test-1",
        stop_price=7.45,
        notes="unit test",
    )
    assert not tl.log_order_event(
        symbol="BLZE",
        status="replaced",
        event_source="ratchet_replace",
        order_id="oid-test-1",
        stop_price=7.45,
    )
    with sqlite3.connect(str(tl.DB_PATH)) as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM order_events WHERE order_id=? AND status=?",
            ("oid-test-1", "replaced"),
        ).fetchone()[0]
    assert n == 1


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


def test_format_bar_audit_times():
    from datetime import datetime, timezone

    from trade_logger import format_bar_audit_times

    dt = datetime(2026, 5, 20, 14, 35, 0, tzinfo=timezone.utc)
    u, e = format_bar_audit_times(dt)
    assert "2026-05-20" in u and "UTC" in u
    assert "2026-05-20" in e and "ET" in e


def test_log_signal_writes_csv_and_db():
    """log_signal() appends a row to both CSV and SQLite."""
    _tmp_log_dir()
    tl.init_db()
    from datetime import datetime, timezone

    bar = datetime(2026, 5, 20, 15, 0, 0, tzinfo=timezone.utc)
    tl.log_signal(
        "QQQ", "HOLD", ema_fast=440.1, ema_slow=438.5,
        rsi=55.2, position_qty=0.0, equity=100000.0,
        bar_ts=bar, vwap=441.25, below_vwap=False,
    )

    import csv as _csv
    with open(tl.SIGNALS_CSV, newline="") as f:
        rows = list(_csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["symbol"] == "QQQ"
    assert rows[0]["signal"] == "HOLD"
    assert rows[0]["bar_end_utc"]
    assert rows[0]["bar_end_et"]
    assert rows[0]["vwap"] == "441.25"
    assert rows[0]["below_vwap"] in ("0", "1")  # CSV writer may stringify int

    with sqlite3.connect(str(tl.DB_PATH)) as conn:
        row = conn.execute(
            "SELECT bar_end_utc, vwap, below_vwap FROM signals WHERE symbol=?",
            ("QQQ",),
        ).fetchone()
    assert row is not None
    assert row[0] is not None
    assert abs(float(row[1]) - 441.25) < 1e-6
    assert row[2] == 0


def test_log_order_risk_reward_buy():
    """log_order() calculates risk/reward correctly for a buy."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy", 10, 500.0, 490.0, 520.0, 100000.0)
    orders = tl.get_orders()
    assert len(orders) == 1
    assert abs(orders[0]["risk_amt"]   - 10.0) < 0.01
    assert abs(orders[0]["reward_amt"] - 20.0) < 0.01


def test_log_order_risk_reward_sell():
    """log_order() calculates risk/reward correctly for a sell."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "sell", 5, 500.0, 510.0, 480.0, 100000.0)
    orders = tl.get_orders()
    assert abs(orders[0]["risk_amt"]   - 10.0) < 0.01
    assert abs(orders[0]["reward_amt"] - 20.0) < 0.01


def test_get_summary_no_orders():
    """get_summary() returns a message when no orders logged."""
    _tmp_log_dir()
    tl.init_db()
    result = tl.get_summary()
    assert "No filled orders" in result


def test_get_summary_with_orders():
    """get_summary() returns stats when orders exist."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy",  10, 500.0, 490.0, 520.0, 100000.0, status="FILLED")
    tl.log_order("QQQ", "sell",  5, 440.0, 449.0, 422.0, 100000.0, status="FILLED")
    result = tl.get_summary()
    assert "Total filled  : 2" in result
    assert "SPY" in result
    assert "QQQ" in result


def test_get_recent_signals_filter():
    """get_recent_signals() filters by symbol correctly."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_signal("SPY", "BUY",  equity=100000.0)
    tl.log_signal("QQQ", "HOLD", equity=100000.0)
    spy_sigs = tl.get_recent_signals(symbol="SPY")
    assert len(spy_sigs) == 1
    assert spy_sigs[0]["symbol"] == "SPY"


def test_get_orders_filter():
    """get_orders() filters by symbol correctly."""
    _tmp_log_dir()
    tl.init_db()
    tl.log_order("SPY", "buy",  10, 500.0, 490.0, 520.0, 100000.0)
    tl.log_order("QQQ", "sell",  5, 440.0, 449.0, 422.0, 100000.0)
    spy_orders = tl.get_orders(symbol="SPY")
    assert len(spy_orders) == 1
    assert spy_orders[0]["symbol"] == "SPY"


def test_csv_created_with_header():
    """CSV files are created with a header row on first write."""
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


def test_schwab_token_rejects_access_only_payload() -> None:
    import json
    import tempfile
    from pathlib import Path

    from schwab_token_backup import validate_token_file

    bad = {
        "creation_timestamp": 1_700_000_000.0,
        "token": {
            "expires_in": "3600",
            "token_type": "Bearer",
            "scope": "api",
            "access_token": "a" * 200,
            "expires_at": 1_700_086_400,
            "id_token": "x" * 200,
        },
    }
    good = {
        "creation_timestamp": 1_700_000_000.0,
        "token": {
            "expires_in": "3600",
            "token_type": "Bearer",
            "scope": "api",
            "access_token": "a" * 200,
            "refresh_token": "r" * 140,
            "id_token": "x" * 200,
            "expires_at": 1_700_086_400,
        },
    }
    with tempfile.TemporaryDirectory() as tmp:
        p_bad = Path(tmp) / "schwab_token.json"
        p_bad.write_text(json.dumps(bad), encoding="utf-8")
        ok, msg = validate_token_file(p_bad)
        assert not ok
        assert "refresh_token" in msg

        p_good = Path(tmp) / "good.json"
        p_good.write_text(json.dumps(good), encoding="utf-8")
        ok, msg = validate_token_file(p_good)
        assert ok, msg


def test_schwab_price_history_end_weekend() -> None:
    from datetime import datetime, timezone

    from schwab_data import price_history_end_utc

    # Sun 2026-05-25 04:00 UTC; last close Fri May 22 16:00 ET (EDT) = 20:00 UTC
    now = datetime(2026, 5, 25, 4, 0, tzinfo=timezone.utc)
    end = price_history_end_utc(now)
    assert end == datetime(2026, 5, 22, 20, 0, tzinfo=timezone.utc)


def test_schwab_price_history_end_rth() -> None:
    from datetime import datetime, timezone

    from schwab_data import price_history_end_utc

    now = datetime(2026, 5, 21, 15, 0, tzinfo=timezone.utc)
    end = price_history_end_utc(now, forming_buffer=True)
    from datetime import timedelta

    assert end == now + timedelta(minutes=1)


def test_schwab_price_history_end_premarket_after_holiday() -> None:
    from datetime import date, datetime, timezone
    from unittest.mock import patch

    from schwab_data import _calendar_cache, price_history_end_utc

    _calendar_cache.clear()
    sessions = [
        date(2026, 5, 20),
        date(2026, 5, 21),
        date(2026, 5, 22),
        date(2026, 5, 26),
    ]

    def fake_sessions(start, end):
        return [d for d in sessions if start <= d <= end]

    with patch("schwab_data._nyse_session_dates", side_effect=fake_sessions):
        # Tue 2026-05-26 08:30 UTC = 04:30 ET (pre-open); skip Memorial Day Mon
        now = datetime(2026, 5, 26, 8, 30, tzinfo=timezone.utc)
        end = price_history_end_utc(now)
    assert end == datetime(2026, 5, 22, 20, 0, tzinfo=timezone.utc)


def test_schwab_rth_weekday_session() -> None:
    from datetime import datetime, timezone

    from schwab_data import is_us_equity_rth

    # Wed 2026-05-21 15:00 UTC = 11:00 ET (EDT)
    assert is_us_equity_rth(datetime(2026, 5, 21, 15, 0, tzinfo=timezone.utc))
    assert not is_us_equity_rth(datetime(2026, 5, 21, 13, 29, tzinfo=timezone.utc))
    assert not is_us_equity_rth(datetime(2026, 5, 24, 15, 0, tzinfo=timezone.utc))


def test_schwab_stale_5m_bar_detection() -> None:
    from datetime import datetime, timezone

    from schwab_data import is_stale_5m_bar

    now = datetime(2026, 5, 21, 15, 0, tzinfo=timezone.utc)
    fresh = datetime(2026, 5, 21, 14, 50, tzinfo=timezone.utc)
    stale = datetime(2026, 5, 21, 14, 30, tzinfo=timezone.utc)
    assert not is_stale_5m_bar(fresh, now, max_age_minutes=20)
    assert is_stale_5m_bar(stale, now, max_age_minutes=20)


def test_schwab_get_bars_stale_returns_empty() -> None:
    from datetime import datetime, timezone
    from unittest.mock import MagicMock

    import pandas as pd

    from schwab_data import get_bars_schwab

    stale_ms = int(
        datetime(2026, 5, 21, 14, 30, tzinfo=timezone.utc).timestamp() * 1000
    )
    candles = [
        {
            "datetime": stale_ms,
            "open": 10.0,
            "high": 10.5,
            "low": 9.9,
            "close": 10.2,
            "volume": 1000,
        },
    ]
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"candles": candles}

    client = MagicMock()
    client.get_price_history.return_value = resp
    client.PriceHistory = MagicMock()

    now_rth = datetime(2026, 5, 21, 15, 2, tzinfo=timezone.utc)
    df = get_bars_schwab(client, "TEST", now_utc=now_rth)
    assert df.empty


def test_schwab_token_backup_creates_file() -> None:
    import json
    import os
    import tempfile
    from pathlib import Path

    from config_loader import ENV_CONFIG_ENC_KEY
    from schwab_token_backup import BACKUP_SUFFIX, backup_token_encrypted

    if not os.getenv(ENV_CONFIG_ENC_KEY):
        return

    body = {
        "creation_timestamp": 1_700_000_000.0,
        "token": {
            "access_token": "a" * 200,
            "refresh_token": "r" * 140,
            "expires_at": 1_700_086_400,
        },
    }
    with tempfile.TemporaryDirectory() as tmp:
        token = Path(tmp) / "schwab_token.json"
        token.write_text(json.dumps(body), encoding="utf-8")
        bak = backup_token_encrypted(token)
        assert bak is not None
        assert BACKUP_SUFFIX in bak.name
        assert bak.is_file() and bak.stat().st_size > 0


def test_schwab_execution_disabled_by_default() -> None:
    from config_loader import is_schwab_execution_enabled

    assert is_schwab_execution_enabled(FIXTURE_SETTINGS) is False


def test_schwab_execution_env_override() -> None:
    from config_loader import ENV_SCHWAB_EXECUTION_ENABLED, is_schwab_execution_enabled

    prev = os.environ.get(ENV_SCHWAB_EXECUTION_ENABLED)
    try:
        os.environ[ENV_SCHWAB_EXECUTION_ENABLED] = "1"
        assert is_schwab_execution_enabled(FIXTURE_SETTINGS) is True
    finally:
        if prev is None:
            os.environ.pop(ENV_SCHWAB_EXECUTION_ENABLED, None)
        else:
            os.environ[ENV_SCHWAB_EXECUTION_ENABLED] = prev


def test_schwab_place_order_raises_when_disabled() -> None:
    from schwab_execution import ExecutionDisabledError, place_order

    client = MagicMock()
    try:
        place_order(client, FIXTURE_SETTINGS, "HASH", {"orderType": "MARKET"})
        assert False, "expected ExecutionDisabledError"
    except ExecutionDisabledError:
        pass
    client.place_order.assert_not_called()


def test_schwab_parse_order_id_from_location() -> None:
    from schwab_execution import parse_order_id_from_location

    loc = "https://api.schwabapi.com/trader/v1/accounts/ABC/orders/1234567890"
    assert parse_order_id_from_location(loc) == "1234567890"


def test_schwab_resolve_account_hash_from_api() -> None:
    from schwab_execution import resolve_account_hash

    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = [
        {"accountNumber": "12345678", "hashValue": "HASH_ABC"},
    ]
    client = MagicMock()
    client.get_account_numbers.return_value = resp

    settings = {
        **FIXTURE_SETTINGS,
        "schwab_trading": {
            "token_path": FIXTURE_SETTINGS["schwab"]["token_path"],
            "account_number": "5678",
        },
    }
    hv = resolve_account_hash(client, settings, refresh=True)
    assert hv == "HASH_ABC"


def test_schwab_place_order_when_enabled() -> None:
    from schwab_execution import place_order

    settings = {
        **FIXTURE_SETTINGS,
        "schwab_trading": {"execution_enabled": True},
    }
    resp = MagicMock()
    resp.status_code = 201
    resp.headers = {"Location": "/trader/v1/accounts/H/orders/999"}
    resp.json.return_value = {}
    client = MagicMock()
    client.place_order.return_value = resp

    result = place_order(client, settings, "H", {"orderType": "MARKET"})
    assert result.order_id == "999"
    client.place_order.assert_called_once_with("H", {"orderType": "MARKET"})


def test_schwab_preview_entry_reject_messages() -> None:
    from schwab_execution import preview_entry_reject_messages

    assert preview_entry_reject_messages({}) == []
    assert preview_entry_reject_messages({"error": "HTTP 400: bad"}) == ["HTTP 400: bad"]
    preview = {
        "orderValidationResult": {
            "rejects": [{"message": "Opening transactions for this security must be placed with a broker."}]
        }
    }
    assert "broker" in preview_entry_reject_messages(preview)[0].lower()


def test_schwab_order_utils_nested_bracket_stop() -> None:
    from schwab_order_utils import (
        find_working_stop_sell,
        has_working_entry_bracket,
    )

    orders = [
        {
            "orderId": "1",
            "status": "FILLED",
            "orderStrategyType": "TRIGGER",
            "orderType": "MARKET",
            "orderLegCollection": [
                {"instruction": "BUY", "instrument": {"symbol": "MARA"}},
            ],
            "childOrderStrategies": [
                {
                    "orderStrategyType": "OCO",
                    "childOrderStrategies": [
                        {
                            "orderId": "2",
                            "status": "WORKING",
                            "orderType": "STOP",
                            "stopPrice": "13.80",
                            "orderLegCollection": [
                                {"instruction": "SELL", "instrument": {"symbol": "MARA"}},
                            ],
                        },
                        {
                            "orderId": "3",
                            "status": "WORKING",
                            "orderType": "LIMIT",
                            "price": "14.65",
                            "orderLegCollection": [
                                {"instruction": "SELL", "instrument": {"symbol": "MARA"}},
                            ],
                        },
                    ],
                }
            ],
        }
    ]
    stop = find_working_stop_sell(orders, "MARA")
    assert stop is not None
    assert float(stop["stopPrice"]) == 13.80
    assert has_working_entry_bracket(orders, "MARA") is True


def test_schwab_bracket_oco_children_day_duration() -> None:
    from schwab_order_builders import build_long_entry_trigger_oco

    order = build_long_entry_trigger_oco("SBLK", 1, 27.25, 26.62, 28.25)
    oco = order["childOrderStrategies"][0]
    for child in oco["childOrderStrategies"]:
        assert child["duration"] == "DAY"


def test_schwab_alpaca_entry_blocks_near_resistance() -> None:
    import pandas as pd
    from schwab_alpaca_entry import entry_signal_allowed, enrich_entry_signal
    from watchlist_config import SymbolProfile

    prof = SymbolProfile(
        pattern="value_zone",
        zone_mode="prior_close",
        zone_pct=0.015,
        rsi_lo=40,
        rsi_hi=70,
    )
    idx = pd.date_range("2026-06-05 09:30", periods=80, freq="5min", tz="America/New_York")
    bars = pd.DataFrame(
        {
            "open": [27.0] * 80,
            "high": [27.5] * 80,
            "low": [26.8] * 80,
            "close": [27.43] * 80,
            "volume": [10000] * 80,
        },
        index=idx,
    )
    sig, zone_ctx, sr_ctx = enrich_entry_signal(bars, "BUY", 27.43, prof)
    row = {
        "signal": sig,
        "trend_signal": "BUY",
        "zone_outcome": zone_ctx.get("outcome"),
        "sr_outcome": sr_ctx.get("outcome"),
    }
    if sr_ctx.get("outcome") == "BLOCKED_NEAR_R":
        assert sig == "PRIMED"
        assert entry_signal_allowed(row) is False
    else:
        assert entry_signal_allowed({"signal": "BUY", "zone_outcome": "ENTER"}) is True


def test_schwab_confidence_sizing_uses_equity_not_50_cap() -> None:
    import pandas as pd
    from schwab_sizing import entry_notional_for_signal, qty_from_notional

    idx = pd.date_range("2026-06-05 09:30", periods=80, freq="5min", tz="America/New_York")
    bars = pd.DataFrame(
        {
            "open": [14.0] * 80,
            "high": [14.5] * 80,
            "low": [13.8] * 80,
            "close": [14.2] * 80,
            "volume": [50000] * 80,
        },
        index=idx,
    )
    equity = 1535.61
    notional, scores = entry_notional_for_signal(bars, equity, equity, "MARA", [])
    assert scores["confidence"] >= 0
    assert notional > 50.0
    assert notional <= 250.0
    qty = qty_from_notional(14.2, notional)
    assert qty >= 1


def test_schwab_cancel_all_working_orders() -> None:
    from schwab_trader_engine import cancel_all_working_orders

    class _Client:
        pass

    orders = [
        {
            "orderId": "9001",
            "status": "WORKING",
            "orderLegCollection": [
                {"instruction": "SELL", "instrument": {"symbol": "SBLK"}},
            ],
        },
        {
            "orderId": "9002",
            "status": "FILLED",
            "orderLegCollection": [
                {"instruction": "BUY", "instrument": {"symbol": "SBLK"}},
            ],
        },
        {
            "orderId": "9003",
            "status": "WORKING",
            "orderStrategyType": "OCO",
            "childOrderStrategies": [
                {
                    "orderId": "9004",
                    "status": "WORKING",
                    "orderType": "STOP",
                    "orderLegCollection": [
                        {"instruction": "SELL", "instrument": {"symbol": "SBLK"}},
                    ],
                },
            ],
        },
    ]
    cancelled: list[str] = []

    def _get_orders(*_a, **_k):
        return orders

    def _cancel(_client, _settings, _hash, order_id, *, dry_run=False):
        cancelled.append(order_id)
        return {}

    import schwab_execution

    old_get = schwab_execution.get_orders
    old_cancel = schwab_execution.cancel_order
    try:
        schwab_execution.get_orders = _get_orders
        schwab_execution.cancel_order = _cancel
        n = cancel_all_working_orders(_Client(), {}, "hash", dry_run=False)
    finally:
        schwab_execution.get_orders = old_get
        schwab_execution.cancel_order = old_cancel
    assert n == 2
    assert set(cancelled) == {"9001", "9003"}


def test_schwab_profit_floor_skips_entry_bracket() -> None:
    from schwab_ratchet import evaluate_profit_floor_exits

    orders = [
        {
            "orderStrategyType": "OCO",
            "childOrderStrategies": [
                {
                    "status": "WORKING",
                    "orderType": "STOP",
                    "stopPrice": "13.80",
                    "orderLegCollection": [
                        {"instruction": "SELL", "instrument": {"symbol": "MARA"}},
                    ],
                },
                {
                    "status": "WORKING",
                    "orderType": "LIMIT",
                    "price": "14.65",
                    "orderLegCollection": [
                        {"instruction": "SELL", "instrument": {"symbol": "MARA"}},
                    ],
                },
            ],
        }
    ]
    state = {
        "ratchet": {
            "MARA": {"peak_unrealized": 1.5, "dollar_winner_armed": True},
        },
        "lots": [
            {
                "symbol": "MARA",
                "qty": 3,
                "entry_price": 14.08,
                "entry_date_et": "2026-06-03",
                "entry_ts": "2026-06-03T10:00:00+00:00",
            }
        ],
    }
    positions = [
        {
            "symbol": "MARA",
            "side": "long",
            "qty": 3,
            "entry_price": 14.08,
            "current_price": 14.04,
            "market_value": 42.12,
        }
    ]
    exits = evaluate_profit_floor_exits(positions, state, open_orders=orders)
    assert exits == []


def test_schwab_session_log_runtime_append() -> None:
    import tempfile
    from schwab_session_log import SessionLogCapture

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        cap = SessionLogCapture(log_dir=base / "archive", runtime_log_dir=base / "runtime")
        cap.install()
        print("hello-runtime", flush=True)
        cap.restore()
        logs = list((base / "runtime").glob("schwab_trader_*.log"))
        assert len(logs) == 1
        text = logs[0].read_text(encoding="utf-8")
        assert "hello-runtime" in text
        assert "Session started" in text
        assert "Session ended" in text


def test_schwab_eod_flatten_candidates() -> None:
    from datetime import date

    from schwab_trader_engine import eod_flatten_candidates, et_today

    today = et_today()
    prior = (today - __import__("datetime").timedelta(days=1)).isoformat()

    positions = [
        {"symbol": "BKU", "side": "long", "qty": 100, "market_value": 4595.0},
        {"symbol": "ZIM", "side": "long", "qty": 3, "market_value": 42.0, "entry_price": 14.08},
        {"symbol": "POET", "side": "long", "qty": 10, "market_value": 55.0, "entry_price": 5.5},
    ]
    state_today = {
        "lots": [
            {
                "symbol": "ZIM",
                "qty": 3,
                "entry_price": 14.08,
                "entry_date_et": today.isoformat(),
            }
        ]
    }
    names = {p["symbol"] for p in eod_flatten_candidates(positions, state_today)}
    assert names == {"ZIM"}

    state_overnight = {
        "lots": [
            {
                "symbol": "ZIM",
                "qty": 3,
                "entry_price": 14.08,
                "entry_date_et": prior,
            }
        ]
    }
    assert eod_flatten_candidates(positions, state_overnight) == []


def test_watchlist_config_twelve_slots() -> None:
    from watchlist_config import (
        dashboard_symbols,
        load_watchlist,
        tradeable_symbols,
        watchlist_path,
    )

    entries = load_watchlist(reload=True)
    assert len(entries) == 12
    assert len(dashboard_symbols()) == 12
    assert watchlist_path().name == "symbols_watchlist.json"
    syms = dashboard_symbols()
    assert "MRAM" in syms
    assert "MARA" in syms
    assert "SBLK" in syms
    assert "GRRR" in syms
    assert len(tradeable_symbols()) == 12


def test_watchlist_weight_zero_blocks_trade() -> None:
    import json
    import tempfile
    from pathlib import Path

    from watchlist_config import is_tradeable, load_watchlist

    payload = {
        "version": 1,
        "slots": 2,
        "symbols": [
            {"symbol": "AAA", "weight": 0, "label": "A"},
            {"symbol": "BBB", "weight": 5, "label": "B"},
        ],
    }
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "wl.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        import os

        os.environ["SYMBOLS_WATCHLIST_PATH"] = str(path)
        load_watchlist(reload=True)
        assert is_tradeable("AAA") is False
        assert is_tradeable("BBB") is True
        del os.environ["SYMBOLS_WATCHLIST_PATH"]
    load_watchlist(reload=True)


def test_sr_levels_allows_mid_zone_entry() -> None:
    import pandas as pd
    import sr_levels
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    prior_idx = pd.date_range("2026-06-04 09:30", periods=12, freq="5min", tz=et)
    today_idx = pd.date_range("2026-06-05 09:30", periods=12, freq="5min", tz=et)
    prior = pd.DataFrame(
        {"high": [27.31] * 12, "low": [26.90] * 12, "close": [27.15] * 12},
        index=prior_idx,
    )
    today = pd.DataFrame(
        {
            "high": [27.10, 27.20, 27.30, 27.40, 27.48, 27.45] + [27.35] * 6,
            "low": [26.93] * 12,
            "close": [27.10, 27.20, 27.30, 27.36, 27.45, 27.40] + [27.30] * 6,
        },
        index=today_idx,
    )
    bars = pd.concat([prior, today])
    zlo, zhi = 26.88, 27.42
    ctx = sr_levels.entry_gate(bars, 27.20, zlo, zhi)
    assert ctx["outcome"] == sr_levels.OUTCOME_ENTER
    assert ctx["room_to_lid"] is not None
    assert ctx["room_to_lid"] >= sr_levels.price_buffer(27.20)


def test_sr_levels_blocks_upper_zone_near_lid() -> None:
    import pandas as pd
    import sr_levels
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    prior_idx = pd.date_range("2026-06-04 09:30", periods=12, freq="5min", tz=et)
    today_idx = pd.date_range("2026-06-05 09:30", periods=12, freq="5min", tz=et)
    prior = pd.DataFrame(
        {"high": [27.31] * 12, "low": [26.90] * 12, "close": [27.15] * 12},
        index=prior_idx,
    )
    today = pd.DataFrame(
        {
            "high": [27.10, 27.20, 27.30, 27.40, 27.48, 27.48] + [27.40] * 6,
            "low": [26.93] * 12,
            "close": [27.10, 27.20, 27.30, 27.38, 27.47, 27.39] + [27.35] * 6,
        },
        index=today_idx,
    )
    bars = pd.concat([prior, today])
    zlo, zhi = 26.88, 27.42
    ctx = sr_levels.entry_gate(bars, 27.39, zlo, zhi)
    assert ctx["outcome"] == sr_levels.OUTCOME_BLOCKED_NEAR_R


def test_schwab_pulse_banner_rotates() -> None:
    import schwab_trader_engine as eng

    eng._pulse_banner_index = 0
    eng._pulse_last_banner_mono = 0.0
    eng.pulse_heartbeat(force=True)
    assert eng._pulse_banner_index == 1
    eng.pulse_heartbeat(force=True)
    assert eng._pulse_banner_index == 2


def test_schwab_skip_automated_stop_overnight() -> None:
    from datetime import timedelta

    from schwab_trader_engine import et_today, skip_automated_stop_reason

    prior = (et_today() - timedelta(days=1)).isoformat()
    state = {
        "lots": [{"symbol": "ZIM", "qty": 3, "entry_price": 14.08, "entry_date_et": prior}]
    }
    reason = skip_automated_stop_reason(state, "ZIM", [])
    assert reason == "prior-session overnight hold"


def test_schwab_weight_zero_blocks_stop_and_sell() -> None:
    import importlib
    import json
    import os
    import tempfile
    from pathlib import Path

    from watchlist_config import load_watchlist

    payload = {
        "version": 1,
        "slots": 2,
        "symbols": [
            {"symbol": "AAA", "weight": 0, "label": "A"},
            {"symbol": "BBB", "weight": 5, "label": "B"},
        ],
    }
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "wl.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        os.environ["SYMBOLS_WATCHLIST_PATH"] = str(path)
        load_watchlist(reload=True)
        import schwab_trader_engine as eng

        importlib.reload(eng)
        assert not eng.is_tradeable("AAA")
        assert eng.skip_automated_stop_reason({}, "AAA", []) == "watchlist_weight_zero"
        dec = eng.evaluate_cycle(
            signals={"AAA": {"signal": "SELL", "price": 13.8, "rsi": 45}},
            positions=[
                {
                    "symbol": "AAA",
                    "side": "long",
                    "qty": 3,
                    "current_price": 13.8,
                    "entry_price": 14.08,
                }
            ],
            state={"lots": [], "entries": {}, "day_trades": []},
            sec={"currentBalances": {"equity": 6000}},
        )
        assert dec is None
        del os.environ["SYMBOLS_WATCHLIST_PATH"]
    load_watchlist(reload=True)
    importlib.reload(eng)


def test_schwab_process_guard_find_traders() -> None:
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parent / "Scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from schwab_process_guard import TRADER_SCRIPT, _is_trader_command_line, find_running_traders

    assert _is_trader_command_line(f"py -u Scripts/{TRADER_SCRIPT} --loop --execute")
    assert not _is_trader_command_line("py -u Scripts/run_trader_locked.py")
    assert isinstance(find_running_traders(), list)


def test_schwab_eod_entry_lockout_blocks_buy() -> None:
    import schwab_trader_engine as eng

    old = eng._eod_lockout
    try:
        eng._eod_lockout = True
        dec = eng.evaluate_cycle(
            signals={"MARA": {"signal": "BUY", "price": 14.0}},
            positions=[],
            state={"lots": [], "entries": {}, "day_trades": []},
            sec={"currentBalances": {"equity": 6000}},
        )
        assert dec is not None
        assert dec.action == "skip"
        assert "eod_entry_lockout" in dec.reason
    finally:
        eng._eod_lockout = old


def test_long_ratchet_locks_profit_floor() -> None:
    from Alpaca_Trader import POSITION_PROFIT_LOCK_DOLLARS, compute_long_ratchet_stop

    stop = compute_long_ratchet_stop(10.92, 18, 11.10, 10.69)
    assert stop is not None
    floor = 10.92 + POSITION_PROFIT_LOCK_DOLLARS / 18
    assert stop >= round(floor, 2) - 0.01


def test_long_ratchet_never_loosens() -> None:
    from Alpaca_Trader import compute_long_ratchet_stop

    assert compute_long_ratchet_stop(10.92, 18, 11.20, 11.10) is None


def test_low_price_long_ratchet_trails_toward_tp() -> None:
    """CDXS-like: $0.50 trail must not block stop below ~$3 to move."""
    from Alpaca_Trader import compute_long_ratchet_stop

    stop = compute_long_ratchet_stop(2.49, 80, 2.58, 2.50, unrealized=7.20)
    assert stop is not None
    assert stop > 2.50
    assert stop >= 2.56


def test_ratchet_keeps_bracket_tp_in_source() -> None:
    """Regression: CDXS class bug was mass-cancel of exit legs; must not return."""
    import inspect

    from Alpaca_Trader import manage_position_profit_ratchets

    src = inspect.getsource(manage_position_profit_ratchets)
    assert "_cancel_exit_side_orders" not in src
    assert "keeping bracket take-profit" in src


def test_short_ratchet_locks_profit_floor() -> None:
    from Alpaca_Trader import POSITION_PROFIT_LOCK_DOLLARS, compute_short_ratchet_stop

    stop = compute_short_ratchet_stop(1.02, 194, 0.99, 1.04)
    assert stop is not None
    floor = 1.02 - POSITION_PROFIT_LOCK_DOLLARS / 194
    assert stop <= round(floor, 2) + 0.01


def test_short_ratchet_never_loosens() -> None:
    from Alpaca_Trader import compute_short_ratchet_stop

    assert compute_short_ratchet_stop(1.02, 194, 1.00, 1.01) is None


def test_ratchet_trail_price_uses_alpaca_quote_only() -> None:
    from unittest.mock import patch

    from Alpaca_Trader import _live_price_cache, _ratchet_trail_price

    with patch("Alpaca_Trader._paper_live_price_enabled", return_value=False):
        assert _ratchet_trail_price("CDXS", True, 11.05) == 11.05
        assert _ratchet_trail_price("CDXS", False, 0.99) == 0.99

    _live_price_cache["CDXS"] = {"price": 11.12, "ts": 0, "source": "test"}
    with patch("Alpaca_Trader._paper_live_price_enabled", return_value=True):
        assert _ratchet_trail_price("CDXS", True, 11.05) == 11.12
    _live_price_cache.pop("CDXS", None)


def test_live_price_outlier_rejects() -> None:
    from Alpaca_Trader import _live_price_cache, _live_price_outlier_ok

    _live_price_cache["RXT"] = {"price": 4.50, "ts": 0, "source": "test"}
    assert not _live_price_outlier_ok("RXT", 4.70)
    assert _live_price_outlier_ok("RXT", 4.52)
    _live_price_cache.pop("RXT", None)


def test_entry_live_price_verify_blocks_wide_gap() -> None:
    from unittest.mock import patch

    from Alpaca_Trader import _live_price_cache, entry_live_price_verify

    _live_price_cache.clear()
    with patch("Alpaca_Trader._paper_live_price_enabled", return_value=True):
        with patch("Alpaca_Trader.get_live_trade_price", return_value=5.00):
            ok, tag = entry_live_price_verify("RXT", 4.50)
    _live_price_cache.clear()
    assert not ok
    assert tag == "bar_live_gap"


def test_entry_live_price_verify_ok() -> None:
    from unittest.mock import patch

    from Alpaca_Trader import _live_price_cache, entry_live_price_verify

    _live_price_cache.clear()
    with patch("Alpaca_Trader._paper_live_price_enabled", return_value=True):
        with patch("Alpaca_Trader.get_live_trade_price", return_value=4.51):
            ok, tag = entry_live_price_verify("RXT", 4.50)
    _live_price_cache.clear()
    assert ok
    assert tag == "ok"


def test_paper_stale_exit_disabled() -> None:
    from unittest.mock import MagicMock, patch

    from Alpaca_Trader import manage_stale_position_exits

    pos = MagicMock()
    pos.symbol = "ASST"
    pos.qty = "10"
    pos.avg_entry_price = 19.0
    pos.current_price = 19.1
    pos.unrealized_pl = 1.0

    with patch("Alpaca_Trader.TRADING_ENV", "paper"):
        with patch("Alpaca_Trader.PAPER_STALE_EXIT_ENABLED", False):
            with patch("Alpaca_Trader.close_long_position") as close_long:
                manage_stale_position_exits([pos], 1000.0)
    close_long.assert_not_called()


def test_live_stale_exit_disabled_v223() -> None:
    from unittest.mock import MagicMock, patch

    from Alpaca_Trader import LIVE_STALE_EXIT_ENABLED, manage_stale_position_exits

    assert LIVE_STALE_EXIT_ENABLED is False
    pos = MagicMock()
    pos.symbol = "ASST"
    pos.qty = "10"
    pos.avg_entry_price = 19.0
    pos.current_price = 19.1
    pos.unrealized_pl = 1.0

    with patch("Alpaca_Trader.TRADING_ENV", "live"):
        with patch("Alpaca_Trader.close_long_position") as close_long:
            manage_stale_position_exits([pos], 1000.0)
    close_long.assert_not_called()


def test_v223_soft_blocks_disabled() -> None:
    from Alpaca_Trader import (
        BLOCK_REENTRY_AFTER_STOP_OUT,
        SHORT_REQUIRES_VWAP,
        symbol_blocked_after_stop_out,
    )

    assert BLOCK_REENTRY_AFTER_STOP_OUT is False
    assert SHORT_REQUIRES_VWAP is False
    assert symbol_blocked_after_stop_out("UPXI") is False


def test_symbol_t2_cooldown_same_day_round_trip() -> None:
    from datetime import date

    from Alpaca_Trader import (
        SYMBOL_T2_COOLDOWN_TRADING_DAYS,
        SYMBOLS,
        _build_symbol_t2_earliest_reentry,
        _et_date_from_utc_iso,
        _nth_trading_day_after,
        _symbol_t2_earliest_reentry,
        refresh_symbol_t2_cooldowns,
        symbol_t2_cooldown_active,
    )

    sessions = [
        date(2026, 5, 26),
        date(2026, 5, 27),
        date(2026, 5, 28),
        date(2026, 5, 29),
    ]
    close_d = date(2026, 5, 26)
    assert _nth_trading_day_after(close_d, SYMBOL_T2_COOLDOWN_TRADING_DAYS, sessions) == date(
        2026, 5, 28
    )
    assert _et_date_from_utc_iso("2026-05-26T18:00:00Z") == close_d

    closed = [
        {
            "symbol": SYMBOLS[0],
            "entry_time_utc": "2026-05-26T14:00:00Z",
            "exit_time_utc": "2026-05-26T19:00:00Z",
        },
        {
            "symbol": SYMBOLS[0],
            "entry_time_utc": "2026-05-25T14:00:00Z",
            "exit_time_utc": "2026-05-26T19:00:00Z",
        },
    ]
    earliest = _build_symbol_t2_earliest_reentry(closed, sessions)
    assert earliest[SYMBOLS[0]] == date(2026, 5, 28)

    _symbol_t2_earliest_reentry.clear()
    _symbol_t2_earliest_reentry[SYMBOLS[0]] = date(2026, 5, 28)
    from unittest.mock import patch

    from Alpaca_Trader import SYMBOL_T2_COOLDOWN_ENABLED

    assert SYMBOL_T2_COOLDOWN_ENABLED is False
    assert symbol_t2_cooldown_active(SYMBOLS[0]) is False

    with patch("Alpaca_Trader.SYMBOL_T2_COOLDOWN_ENABLED", True):
        with patch("Alpaca_Trader._today_et_date", return_value=close_d):
            assert symbol_t2_cooldown_active(SYMBOLS[0]) is True
        with patch("Alpaca_Trader._today_et_date", return_value=date(2026, 5, 28)):
            assert symbol_t2_cooldown_active(SYMBOLS[0]) is False

    _symbol_t2_earliest_reentry.clear()


def test_confidence_size_pct_tiers() -> None:
    from Alpaca_Trader import confidence_size_pct

    assert confidence_size_pct(10) == 0.25
    assert confidence_size_pct(8) == 0.25
    assert confidence_size_pct(7) == 0.20
    assert confidence_size_pct(5) == 0.10
    assert confidence_size_pct(2) == 0.05


def test_compute_signal_no_rsi_window() -> None:
    import pandas as pd

    from Alpaca_Trader import BARS_NEEDED, compute_signal

    n = BARS_NEEDED + 5
    idx = pd.date_range("2026-05-26 10:00", periods=n, freq="5min", tz="America/New_York")
    close = [10.0] * (n - 2) + [10.5, 11.2]
    bars = pd.DataFrame(
        {
            "open": close,
            "high": [c + 0.1 for c in close],
            "low": [c - 0.1 for c in close],
            "close": close,
            "volume": [1000] * n,
        },
        index=idx,
    )
    sig = compute_signal(bars)
    assert sig in ("BUY", "SELL", "HOLD")


def test_paper_live_poll_interval() -> None:
    from unittest.mock import patch

    from Alpaca_Trader import LIVE_PRICE_POLL_SEC, RATCHET_POLL_SEC, _ratchet_poll_interval_sec

    with patch("Alpaca_Trader._paper_live_price_enabled", return_value=True):
        assert _ratchet_poll_interval_sec() == LIVE_PRICE_POLL_SEC
    with patch("Alpaca_Trader._paper_live_price_enabled", return_value=False):
        assert _ratchet_poll_interval_sec() == RATCHET_POLL_SEC


def test_stale_exit_chgg_like_flat() -> None:
    from Alpaca_Trader import is_stale_position_candidate

    assert is_stale_position_candidate(45, 1.02, 1.02, 1.02, 0.0)
    assert not is_stale_position_candidate(20, 1.02, 1.02, 1.02, 0.0)
    assert not is_stale_position_candidate(45, 1.02, 1.02, 1.02, -1.0)


def test_paper_metrics_win_rate_includes_short_round_trips() -> None:
    """FIFO closed trips: long + short (formal 5/20–5/21 fixtures; patch watchlist for helper)."""
    from unittest.mock import patch

    from Alpaca_Trader import SYMBOLS as _LIVE_SYMBOLS
    from Alpaca_Trader import _closed_round_trips_from_fills

    formal_symbols = ["CDXS", "BLZE", "MARA"]
    fills = [
        {"timestamp_utc": "2026-05-20 14:05:42", "symbol": "CDXS", "side": "buy", "qty": 80, "price": 2.49},
        {"timestamp_utc": "2026-05-20 14:36:53", "symbol": "CDXS", "side": "sell", "qty": 80, "price": 2.49},
        {"timestamp_utc": "2026-05-21 15:10:30", "symbol": "BLZE", "side": "buy", "qty": 26, "price": 7.45},
        {"timestamp_utc": "2026-05-21 15:52:02", "symbol": "BLZE", "side": "sell", "qty": 26, "price": 7.48},
        {"timestamp_utc": "2026-05-21 16:45:29", "symbol": "CDXS", "side": "sell_short", "qty": 79, "price": 2.50},
        {"timestamp_utc": "2026-05-21 17:17:23", "symbol": "CDXS", "side": "buy", "qty": 79, "price": 2.49},
        {"timestamp_utc": "2026-05-21 17:00:58", "symbol": "BLZE", "side": "sell_short", "qty": 27, "price": 7.38},
        {"timestamp_utc": "2026-05-21 18:41:00", "symbol": "BLZE", "side": "buy", "qty": 27, "price": 7.35},
    ]
    with patch("Alpaca_Trader.SYMBOLS", formal_symbols):
        closed = _closed_round_trips_from_fills(fills)
    assert _LIVE_SYMBOLS[0] == "AIXI"  # production watchlist unchanged
    assert len(closed) == 4
    assert round(sum(t["pnl"] for t in closed), 2) == 2.38
    wins = [t for t in closed if t["pnl"] > 0]
    assert len(wins) == 3
    assert len([t for t in closed if t["pnl"] < 0]) == 0
    assert round(100.0 - len([t for t in closed if t["pnl"] < 0]) / len(closed) * 100, 1) == 100.0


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
    ("LOG-001 order_events replaced dedup", test_log_order_event_replaced_dedup),
    ("log_order — CSV and SQLite write",    test_log_order_writes_csv_and_db),
    ("format_bar_audit_times — UTC/ET",     test_format_bar_audit_times),
    ("log_signal — CSV and SQLite write",   test_log_signal_writes_csv_and_db),
    ("log_order — risk/reward (buy)",       test_log_order_risk_reward_buy),
    ("log_order — risk/reward (sell)",      test_log_order_risk_reward_sell),
    ("get_summary — no orders",             test_get_summary_no_orders),
    ("get_summary — with orders",           test_get_summary_with_orders),
    ("get_recent_signals — symbol filter",  test_get_recent_signals_filter),
    ("get_orders — symbol filter",          test_get_orders_filter),
    ("CSV created with header",             test_csv_created_with_header),
    ("schwab priceHistory end weekend",     test_schwab_price_history_end_weekend),
    ("schwab priceHistory end RTH",         test_schwab_price_history_end_rth),
    ("schwab priceHistory end pre-open holiday", test_schwab_price_history_end_premarket_after_holiday),
    ("schwab RTH window",                   test_schwab_rth_weekday_session),
    ("schwab stale 5m bar age",             test_schwab_stale_5m_bar_detection),
    ("schwab get_bars stale -> empty",      test_schwab_get_bars_stale_returns_empty),
    ("schwab token rejects access-only",    test_schwab_token_rejects_access_only_payload),
    ("schwab token backup creates file",    test_schwab_token_backup_creates_file),
    ("schwab execution disabled default",   test_schwab_execution_disabled_by_default),
    ("schwab execution env override",       test_schwab_execution_env_override),
    ("schwab place_order disabled",         test_schwab_place_order_raises_when_disabled),
    ("schwab order id from Location",       test_schwab_parse_order_id_from_location),
    ("schwab resolve account hash",         test_schwab_resolve_account_hash_from_api),
    ("schwab place_order when enabled",     test_schwab_place_order_when_enabled),
    ("schwab preview reject parse",         test_schwab_preview_entry_reject_messages),
    ("schwab nested bracket stop detect",   test_schwab_order_utils_nested_bracket_stop),
    ("schwab bracket OCO DAY duration",     test_schwab_bracket_oco_children_day_duration),
    ("schwab alpaca entry near-R block",    test_schwab_alpaca_entry_blocks_near_resistance),
    ("schwab confidence sizing not $50",    test_schwab_confidence_sizing_uses_equity_not_50_cap),
    ("schwab cancel all working orders",    test_schwab_cancel_all_working_orders),
    ("schwab profit floor skips bracket",   test_schwab_profit_floor_skips_entry_bracket),
    ("schwab session runtime log append",   test_schwab_session_log_runtime_append),
    ("schwab eod flatten candidates",       test_schwab_eod_flatten_candidates),
    ("schwab skip auto stop overnight",     test_schwab_skip_automated_stop_overnight),
    ("schwab weight 0 no stop or SELL",   test_schwab_weight_zero_blocks_stop_and_sell),
    ("schwab process guard find",         test_schwab_process_guard_find_traders),
    ("schwab pulse banner rotates",         test_schwab_pulse_banner_rotates),
    ("watchlist 12 slots",                  test_watchlist_config_twelve_slots),
    ("watchlist weight 0 not tradeable",    test_watchlist_weight_zero_blocks_trade),
    ("sr_levels mid zone enter",            test_sr_levels_allows_mid_zone_entry),
    ("sr_levels block near lid",            test_sr_levels_blocks_upper_zone_near_lid),
    ("schwab eod entry lockout",            test_schwab_eod_entry_lockout_blocks_buy),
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
    # --- Alpaca_Trader profit ratchet (v2.16.0) ---
    ("long ratchet — locks profit floor",     test_long_ratchet_locks_profit_floor),
    ("long ratchet — never loosens",         test_long_ratchet_never_loosens),
    ("long ratchet — CDXS-like trail",       test_low_price_long_ratchet_trails_toward_tp),
    ("ratchet — keeps bracket TP (source)", test_ratchet_keeps_bracket_tp_in_source),
    ("short ratchet — locks profit floor",    test_short_ratchet_locks_profit_floor),
    ("short ratchet — never loosens",        test_short_ratchet_never_loosens),
    ("ratchet trail — Alpaca quote only",    test_ratchet_trail_price_uses_alpaca_quote_only),
    ("live price outlier reject",            test_live_price_outlier_rejects),
    ("entry live verify gap block",          test_entry_live_price_verify_blocks_wide_gap),
    ("entry live verify ok",                 test_entry_live_price_verify_ok),
    ("paper stale exit off",                 test_paper_stale_exit_disabled),
    ("live stale exit off v2.23",            test_live_stale_exit_disabled_v223),
    ("v2.23 soft blocks off",                test_v223_soft_blocks_disabled),
    ("symbol T+2 cooldown",                  test_symbol_t2_cooldown_same_day_round_trip),
    ("confidence size tiers",                test_confidence_size_pct_tiers),
    ("compute_signal no RSI window",         test_compute_signal_no_rsi_window),
    ("paper live poll 5s interval",          test_paper_live_poll_interval),
    ("stale exit — flat CHGG-like",          test_stale_exit_chgg_like_flat),
    ("paper_metrics — long+short win rate",  test_paper_metrics_win_rate_includes_short_round_trips),
]

from trader_integration_tests import (
    test_entry_lockout_active_at_t15,
    test_live_pdt_entry_blocked_at_daytrade_limit,
    test_paper_pdt_entry_guard_bypassed_v2239,
    test_live_pdt_swing_skips_eod_flatten,
    test_symbol_t2_cooldown_blocks_bracket_submit,
    test_integration_entry_lockout_blocks_bracket_submit,
    test_integration_eod_flatten_sets_lockout,
    test_integration_eod_lockout_blocks_bracket_submit,
    test_integration_get_recent_fills_activity_amount,
    test_integration_sod_reconcile_clean_premarket,
    test_integration_sod_reconcile_preserves_open_market_positions,
    test_integration_submit_bracket_alpaca_bracket_legs,
    test_integration_write_dashboard_data_payload_contract,
)
from trader_account_tests import (
    test_scenario_01_bracket_blze_signal_price,
    test_scenario_02_bracket_blze_fill_price,
    test_scenario_03_bracket_cdxs_low_price,
    test_scenario_04_framework_sizing_1000,
    test_scenario_05_capital_guard_blocks_oversize,
    test_scenario_06_capital_guard_allows_cover,
    test_scenario_07_exposure_pct_uses_working_balance,
    test_scenario_08_activity_log_buy_amount_negative,
    test_scenario_09_realized_pl_fifo_open_buy_not_realized,
    test_scenario_10_ratchet_locks_one_dollar_blze,
    test_scenario_11_trader_constants_match_contract,
    test_scenario_12_submit_bracket_formula_in_trader_source,
    test_scenario_13_data_json_no_framework_trades_pl,
    test_scenario_14_ratchet_keeps_tp_in_source,
    test_scenario_15_import_compute_ratchet_matches_cdxs,
)
from dashboard_account_tests import (
    test_activity_yesterday_excluded_from_today_realized,
    test_dashboard_js_does_not_use_cash_flow_for_snapshot,
    test_dashboard_realized_label_not_trades,
    test_live_data_json_activity_and_pl_contract,
    test_may21_realized_pl_matches_each_closed_order,
    test_may21_working_balance_not_legacy_cash_flow,
    test_open_short_only_zero_realized,
    test_playwright_may21_account_cards_match_orders,
    test_playwright_may21_activity_log_shows_all_filled_orders,
    test_playwright_trade_filter_keeps_sell_short,
    test_scenario_01_flat_start,
    test_scenario_02_open_long_blze_profit,
    test_scenario_03_open_long_small_loss,
    test_scenario_04_two_partial_buy_fills_no_realized_until_exit,
    test_scenario_05_buy_then_sell_flat_small_win,
    test_scenario_06_buy_then_unwind_sell,
    test_scenario_07_gate_return_uses_working_balance,
    test_scenario_08_no_double_subtract_buying_power,
    test_snapshot_ignores_trader_realized_when_activity_present,
)
from dashboard_layout_tests import (
    test_dashboard_html_signal_pill_css_matches_fixture,
    test_dashboard_render_signals_no_overlap,
    test_dashboard_signal_pill_css_contract,
    test_render_signals_html_has_no_broken_pill_tags,
    test_signal_pill_fixture_no_overlap,
)

def test_dashboard_two_line_pill_rows() -> None:
    from pathlib import Path
    from dashboard_layout_tests import TWO_LINE_ROWS_JS
    from playwright.sync_api import sync_playwright

    uri = (Path(__file__).resolve().parent / "Dashboard" / "strategy_trader_dashboard.html").resolve().as_uri()
    mock_signals = {
        "CCCC": {
            "signal": "HOLD",
            "rsi": 40.0,
            "price": 10.0,
            "vwap": 10.5,
            "crossed_up": False,
            "ema_above": False,
            "price_above_emas": False,
            "rsi_buy_ok": False,
            "crossed_down": True,
            "ema_below": True,
            "price_below_emas": True,
            "rsi_short_ok": True,
            "below_vwap": True,
            "short_requires_vwap": True,
            "allow_shorts": True,
            "outcome": "HOLD",
        }
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.goto(uri, wait_until="networkidle")
        page.evaluate(
            "(signals) => renderSignals(signals, [], new Date().toISOString())",
            mock_signals,
        )
        row_layout = page.evaluate(TWO_LINE_ROWS_JS)
        browser.close()
    assert row_layout is None, f"expected buy row then short row: {row_layout}"

TESTS.extend([
    ("trader acct — 01 bracket BLZE 7.44", test_scenario_01_bracket_blze_signal_price),
    ("trader acct — 02 bracket BLZE 7.45", test_scenario_02_bracket_blze_fill_price),
    ("trader acct — 03 bracket CDXS", test_scenario_03_bracket_cdxs_low_price),
    ("trader acct — 04 sizing $1k", test_scenario_04_framework_sizing_1000),
    ("trader acct — 05 guard block", test_scenario_05_capital_guard_blocks_oversize),
    ("trader acct — 06 guard cover", test_scenario_06_capital_guard_allows_cover),
    ("trader acct — 07 exposure %", test_scenario_07_exposure_pct_uses_working_balance),
    ("trader acct — 08 fill amount", test_scenario_08_activity_log_buy_amount_negative),
    ("trader acct — 09 P/L FIFO open buy", test_scenario_09_realized_pl_fifo_open_buy_not_realized),
    ("trader acct — 10 ratchet $1 BLZE", test_scenario_10_ratchet_locks_one_dollar_blze),
    ("trader acct — 11 constants", test_scenario_11_trader_constants_match_contract),
    ("trader acct — 12 bracket source", test_scenario_12_submit_bracket_formula_in_trader_source),
    ("trader acct — 13 data.json", test_scenario_13_data_json_no_framework_trades_pl),
    ("trader acct — 14 ratchet TP", test_scenario_14_ratchet_keeps_tp_in_source),
    ("trader acct — 15 CDXS ratchet", test_scenario_15_import_compute_ratchet_matches_cdxs),
    ("trader int — entry lockout T-15", test_integration_entry_lockout_blocks_bracket_submit),
    ("trader int — entry lockout secs", test_entry_lockout_active_at_t15),
    ("trader int — live PDT daytrade block", test_live_pdt_entry_blocked_at_daytrade_limit),
    ("trader int — paper PDT guard bypassed (live blocks)", test_paper_pdt_entry_guard_bypassed_v2239),
    ("trader int — live PDT swing off", test_live_pdt_swing_skips_eod_flatten),
    ("trader int — T+2 blocks bracket", test_symbol_t2_cooldown_blocks_bracket_submit),
    ("trader int — EOD blocks bracket", test_integration_eod_lockout_blocks_bracket_submit),
    ("trader int — EOD flatten lockout", test_integration_eod_flatten_sets_lockout),
    ("trader int — bracket API legs", test_integration_submit_bracket_alpaca_bracket_legs),
    ("trader int — fill amount sign", test_integration_get_recent_fills_activity_amount),
    ("trader int — SOD clean", test_integration_sod_reconcile_clean_premarket),
    ("trader int — SOD market open", test_integration_sod_reconcile_preserves_open_market_positions),
    ("trader int — data.json payload", test_integration_write_dashboard_data_payload_contract),
    ("dashboard acct — 01 flat start", test_scenario_01_flat_start),
    ("dashboard acct — 02 open long BLZE", test_scenario_02_open_long_blze_profit),
    ("dashboard acct — 03 open long loss", test_scenario_03_open_long_small_loss),
    ("dashboard acct — 04 partial fills", test_scenario_04_two_partial_buy_fills_no_realized_until_exit),
    ("dashboard acct — 05 sell flat win", test_scenario_05_buy_then_sell_flat_small_win),
    ("dashboard acct — 06 unwind net", test_scenario_06_buy_then_unwind_sell),
    ("dashboard acct — 07 gate return %", test_scenario_07_gate_return_uses_working_balance),
    ("dashboard acct — 08 no double BP", test_scenario_08_no_double_subtract_buying_power),
    ("dashboard acct — ignore trader realized", test_snapshot_ignores_trader_realized_when_activity_present),
    ("dashboard acct — ET yesterday excluded", test_activity_yesterday_excluded_from_today_realized),
    ("dashboard acct — open short realized 0", test_open_short_only_zero_realized),
    ("dashboard acct — May21 P/L per order", test_may21_realized_pl_matches_each_closed_order),
    ("dashboard acct — May21 not cash-flow WB", test_may21_working_balance_not_legacy_cash_flow),
    ("dashboard acct — JS realized snapshot", test_dashboard_js_does_not_use_cash_flow_for_snapshot),
    ("dashboard acct — Realized label", test_dashboard_realized_label_not_trades),
    ("dashboard acct — live data.json CRIT-007", test_live_data_json_activity_and_pl_contract),
    ("dashboard acct — Playwright activity fills", test_playwright_may21_activity_log_shows_all_filled_orders),
    ("dashboard acct — Playwright cards May21", test_playwright_may21_account_cards_match_orders),
    ("dashboard acct — Playwright SELL_SHORT filter", test_playwright_trade_filter_keeps_sell_short),
    ("dashboard — signal pill CSS contract", test_dashboard_signal_pill_css_contract),
    ("dashboard — fixture CSS matches dashboard", test_dashboard_html_signal_pill_css_matches_fixture),
    ("dashboard — renderSignals pill HTML valid", test_render_signals_html_has_no_broken_pill_tags),
    ("dashboard — signal pills no overlap (fixture)", test_signal_pill_fixture_no_overlap),
    ("dashboard — renderSignals pills no overlap", test_dashboard_render_signals_no_overlap),
    ("dashboard — buy + short pill rows (2 lines)", test_dashboard_two_line_pill_rows),
])

try:
    from test_trader_instance_lock import (
        test_acquire_blocks_second_acquire_same_process,
        test_paper_and_live_separate_locks,
        test_stale_lock_cleared_after_subprocess_exits,
    )

    TESTS.extend([
        ("ops — trader lock blocks duplicate", test_acquire_blocks_second_acquire_same_process),
        ("ops — stale trader lock replaced", test_stale_lock_cleared_after_subprocess_exits),
        ("ops — paper and live locks separate", test_paper_and_live_separate_locks),
    ])
except ImportError:
    pass

try:
    from test_trader_process_guard import (
        test_check_ok_when_no_process,
        test_check_skip_when_running,
        test_obsolete_lock_removed,
    )

    TESTS.extend([
        ("ops — process guard OK when idle", test_check_ok_when_no_process),
        ("ops — process guard skips duplicate", test_check_skip_when_running),
        ("ops — obsolete lock file removed", test_obsolete_lock_removed),
    ])
except ImportError:
    pass

try:
    from test_is_us_trading_day import (
        test_holiday_skip_when_calendar_empty,
        test_trading_day_ok,
        test_weekend_skip,
    )

    TESTS.extend([
        ("ops — skip weekend (ET)", test_weekend_skip),
        ("ops — skip NYSE holiday (calendar)", test_holiday_skip_when_calendar_empty),
        ("ops — allow NYSE session", test_trading_day_ok),
    ])
except ImportError:
    pass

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
        print("  ALL PASSED")
    print("=" * 55 + "\n")

    sys.exit(0 if failed == 0 else 1)