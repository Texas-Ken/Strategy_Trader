"""Tests for Scripts/is_us_trading_day.py"""
from datetime import date
from unittest.mock import MagicMock, patch

import Scripts.is_us_trading_day as mod


def test_weekend_skip():
    with patch.object(mod, "today_et", return_value=date(2026, 5, 23)):
        code, msg = mod.check_trading_day("paper")
    assert code == 2
    assert "weekend" in msg.lower()


def test_holiday_skip_when_calendar_empty():
    monday = date(2026, 5, 25)
    mock_api = MagicMock()
    mock_api.get_calendar.return_value = []
    with patch.object(mod, "today_et", return_value=monday):
        with patch.object(mod, "load_settings", return_value={}):
            with patch.object(mod, "get_broker_config", return_value={"api_key": "k", "secret_key": "s", "base_url": "https://paper-api.alpaca.markets"}):
                with patch.object(mod, "REST", return_value=mock_api):
                    code, msg = mod.check_trading_day("paper")
    assert code == 2
    assert "SKIP" in msg


def test_trading_day_ok():
    tuesday = date(2026, 5, 26)
    mock_api = MagicMock()
    mock_api.get_calendar.return_value = [{"date": "2026-05-26"}]
    with patch.object(mod, "today_et", return_value=tuesday):
        with patch.object(mod, "load_settings", return_value={}):
            with patch.object(mod, "get_broker_config", return_value={"api_key": "k", "secret_key": "s", "base_url": "https://paper-api.alpaca.markets"}):
                with patch.object(mod, "REST", return_value=mock_api):
                    code, msg = mod.check_trading_day("paper")
    assert code == 0
    assert msg.startswith("OK:")


if __name__ == "__main__":
    test_weekend_skip()
    test_holiday_skip_when_calendar_empty()
    test_trading_day_ok()
    print("OK is_us_trading_day")
