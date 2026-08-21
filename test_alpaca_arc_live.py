"""Unit tests — Alpaca BAR live lane (871): watchlist, launchers, dashboard, publish."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "Scripts"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# Ken 2026-08-20 — live 038/871 emulate 418 book; paper Control matches at 5×.
EXPECTED_BAR_SYMBOLS = sorted(["CLSK", "EOSE", "HTZ", "JOBY"])
EXPECTED_BAR_ORDER = ["CLSK", "HTZ", "JOBY", "EOSE"]
EXPECTED_BAR_PAPER_SYMBOLS = sorted(["CLSK", "EOSE", "HTZ", "JOBY"])
RETIRED_EMA9_SYMBOLS = ["IREZ", "RKLZ", "CTOS", "TGB", "SAIL", "AMPG", "ZSL"]


def _load_publish():
    spec = importlib.util.spec_from_file_location(
        "alpaca_arc_live_dashboard_publish",
        SCRIPTS / "alpaca_arc_live_dashboard_publish.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def _load_bar_engine_with_live_env():
    os.environ["ALPACA_BAR_CONFIG_FILE"] = "alpaca_bar_live.json"
    os.environ["ALPACA_BAR_LANE_LABEL"] = "alpaca-arc-live"
    os.environ["ALPACA_BAR_STATE_FILENAME"] = "alpaca_bar_live_state.json"
    os.environ["BAR_WATCHLIST_PATH"] = str(ROOT / "Config" / "symbols_watchlist_bar_10.json")
    # Clear paper-control pollution from earlier tests in same process.
    os.environ["ALPACA_BAR_FRAMEWORK_BASE"] = "2000"
    os.environ["ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS"] = "75"
    os.environ["MAX_DAILY_BALANCE_LOSS_DOLLARS"] = "75"
    os.environ["ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS"] = "0.5"
    os.environ["MAX_TRADE_LOSS_DOLLARS"] = "0.5"
    import alpaca_bar_engine as eng

    importlib.reload(eng)
    return eng


def test_watchlist_has_four_arc_symbols() -> None:
    """871 book = 418 emulate (Ken 2026-08-20: CLSK HTZ JOBY EOSE)."""
    from watchlist_bar import _symbols_from, symbols_bar_10, watchlist_bar_10_path

    assert watchlist_bar_10_path().name == "symbols_watchlist_bar_10.json"
    book = sorted(_symbols_from(watchlist_bar_10_path(), max_symbols=99))
    assert book == EXPECTED_BAR_SYMBOLS
    syms = symbols_bar_10()
    assert len(syms) == 4
    assert syms == EXPECTED_BAR_ORDER
    for bad in RETIRED_EMA9_SYMBOLS:
        assert bad not in book


def test_watchlist_paper_bar_basket() -> None:
    """Paper BAR matches live CMA union (Ken 2026-08-09)."""
    from watchlist_bar import _symbols_from

    paper_path = ROOT / "Config" / "symbols_watchlist_bar_paper.json"
    assert paper_path.is_file()
    syms = sorted(_symbols_from(paper_path, max_symbols=99))
    assert syms == EXPECTED_BAR_PAPER_SYMBOLS


def test_paper_margin_lift_ab_contract() -> None:
    """Paper Lift=038 Package C; Control=871 live-align 5× (Ken 2026-08-20)."""
    cfg_a = json.loads((ROOT / "Config" / "alpaca_bar_paper_a.json").read_text(encoding="utf-8"))
    cfg_b = json.loads((ROOT / "Config" / "alpaca_bar_paper_b.json").read_text(encoding="utf-8"))
    assert cfg_a.get("pilot_role") == "lift"
    assert cfg_a.get("simulates_lane") == "038"
    assert float(cfg_a["profit_arm_dollars"]) == 0.25
    assert float(cfg_a["time_ratchet_interval_sec"]) == 2.0
    assert float(cfg_a["max_trade_profit_dollars"]) == 0.75
    assert float(cfg_a["max_trade_loss_dollars"]) == 0.5
    assert cfg_a.get("allow_shorts") is True
    assert cfg_b.get("pilot_role") == "control"
    assert cfg_b.get("simulates_lane") == "871"
    assert cfg_b.get("pilot_option") == "5x"
    assert cfg_b.get("bar_pattern") == "MA8_90"
    assert float(cfg_b["profit_arm_dollars"]) == 0.5
    assert float(cfg_b["time_ratchet_interval_sec"]) == 2.0
    assert float(cfg_b["max_trade_loss_dollars"]) == 7.5
    assert float(cfg_b["max_trade_profit_dollars"]) == 11.25
    assert float(cfg_b["target_order_notional_dollars"]) == 2250.0
    assert float(cfg_b["max_order_notional_dollars"]) == 4500.0
    assert float(cfg_b["max_daily_balance_loss_dollars"]) == 375.0
    assert float(cfg_b["min_stop_room_dollars_per_share"]) == 0.05
    assert int(cfg_b.get("max_open_positions") or 0) == 1
    lift = (SCRIPTS / "run_alpaca_bar_paper_trader.py").read_text(encoding="utf-8")
    control = (SCRIPTS / "run_alpaca_bar_paper_control_trader.py").read_text(encoding="utf-8")
    assert "apply_paper_lift_038_sim" in lift
    assert "alpaca-arc-paper-lift-data.json" in lift or "apply_paper_lift_038_sim" in lift
    assert "apply_paper_control_871_sim" in control
    defaults = (ROOT / "cma_lane_defaults.py").read_text(encoding="utf-8")
    assert "apply_paper_lift_038_sim" in defaults
    assert "apply_paper_control_871_sim" in defaults
    assert "apply_paper_live_align_5x" in defaults
    assert "apply_cma_live_3x_size" in defaults
    assert 'CMA_BE_AFTER_GREEN_DOLLARS": "0"' in defaults


def test_paper_control_3x_env() -> None:
    """Paper WQA = live 871 path at 5× 418 size; no Lift / PM / green-exit."""
    import cma_lane_defaults as D
    from strategy_bar import bar_qty_cap_for_stop_room

    assert D.__version__ == "1.5.1"
    D.apply_paper_control_871_sim(ROOT)
    assert os.environ.get("ENTRY_SPIKE_FILTER") == "1"
    assert os.environ.get("BAR_PATTERN") == "MA8_90"
    assert os.environ.get("ENTRY_PM_SCENARIO_GATE") == "0"
    assert os.environ.get("ALPACA_GREEN_EXIT_AFTER_SEC") == "0"
    assert os.environ.get("CMA_GREEN_EXIT_AFTER_SEC") == "0"
    assert os.environ.get("PAPER_FORCE_EXCLUSIVE") == "1"
    assert os.environ.get("MAX_TRADE_LOSS_DOLLARS") == "7.5"
    assert os.environ.get("ALPACA_BAR_MAX_TRADE_LOSS_DOLLARS") == "7.5"
    assert os.environ.get("BAR_TARGET_ORDER_NOTIONAL") == "2250"
    assert os.environ.get("BAR_MAX_ORDER_NOTIONAL") == "4500"
    assert os.environ.get("ALPACA_BAR_MAX_ORDER_NOTIONAL") == "4500"
    assert os.environ.get("BAR_MAX_TRADE_PROFIT_DOLLARS") == "11.25"
    assert os.environ.get("BAR_MIN_STOP_ROOM_PER_SHARE") == "0.05"
    assert os.environ.get("BAR_CAP_AUDIT_THRESHOLD") == "-7.5"
    assert os.environ.get("BAR_QTY_OFFSET") == "0"
    assert os.environ.get("ALPACA_BAR_MAX_OPEN_POSITIONS") == "1"
    assert os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS") == "375"
    assert os.environ.get("ALPACA_BAR_MAX_DAILY_LOSS_DOLLARS") == "375"
    assert os.environ.get("ALPACA_PROFIT_ARM_DOLLARS") == "0.5"
    assert os.environ.get("BAR_ALLOW_LONGS") == "1"
    assert os.environ.get("ENTRY_MAX_PRICE") == "15"
    # Stale cmd overrides must not stick when apply runs after them.
    os.environ["ALPACA_BAR_MAX_OPEN_POSITIONS"] = "4"
    os.environ["MAX_TRADE_LOSS_DOLLARS"] = "9.9"
    os.environ["ALPACA_BAR_MAX_ORDER_NOTIONAL"] = "300"
    D.apply_paper_control_871_sim(ROOT)
    assert os.environ.get("ALPACA_BAR_MAX_OPEN_POSITIONS") == "1"
    assert os.environ.get("MAX_TRADE_LOSS_DOLLARS") == "7.5"
    assert os.environ.get("ALPACA_BAR_MAX_ORDER_NOTIONAL") == "4500"
    # 5× 418 shares: $7.50 / $0.05 = 150
    assert bar_qty_cap_for_stop_room(200, 7.5, min_room_per_share=0.05) == 150


def test_paper_lift_runner_refuses_without_allow() -> None:
    text = (SCRIPTS / "run_alpaca_bar_paper_trader.py").read_text(encoding="utf-8")
    assert "Paper Lift retired" in text
    assert "PAPER_ALLOW_LIFT" in text
    restart = (SCRIPTS / "restart_bar_lanes.py").read_text(encoding="utf-8")
    assert 'paper-lift' in restart
    assert '_DEFAULT = ("038", "418", "871", "paper-control")' in restart


def test_paper_dual_watchlists_partition_038_871_book() -> None:
    """Paper Control matches live 418 book; Lift may stay on prior clone (retired)."""
    from watchlist_bar import _symbols_from

    control = set(_symbols_from(ROOT / "Config" / "symbols_watchlist_bar_paper_control.json"))
    paper = set(_symbols_from(ROOT / "Config" / "symbols_watchlist_bar_paper.json"))
    live_038 = set(_symbols_from(ROOT / "Config" / "symbols_watchlist_038_bar.json"))
    live_871 = set(_symbols_from(ROOT / "Config" / "symbols_watchlist_bar_10.json"))
    assert control == paper == live_038 == live_871 == set(EXPECTED_BAR_ORDER)
    assert sorted(control) == EXPECTED_BAR_PAPER_SYMBOLS


def test_live_config_risk_caps() -> None:
    cfg = json.loads((ROOT / "Config" / "alpaca_bar_live.json").read_text(encoding="utf-8"))
    assert float(cfg["framework_base"]) == 2000.0
    assert cfg["metrics_start_et"] == "2026-08-03"
    assert float(cfg["max_daily_balance_loss_dollars"]) == 25.0
    assert float(cfg["max_order_notional_dollars"]) == 300.0
    assert float(cfg["max_trade_loss_dollars"]) == 3.0
    assert float(cfg["max_trade_profit_dollars"]) == 4.5
    assert cfg.get("allow_shorts") is True
    assert cfg.get("bar_pattern") == "MA8_90"
    assert int(cfg.get("max_open_positions") or 0) == 1
    assert float(cfg.get("max_deployed_notional_dollars") or 0) == 600.0
    assert float(cfg.get("target_order_notional_dollars") or 0) == 150.0


def test_cma_live_3x_size_env() -> None:
    """Ken 2026-08-17: 3× size; arm/lock $0.50 on 418. 038/871 use 418-emulate 2×."""
    import cma_lane_defaults as D
    from strategy_bar import bar_qty_cap_for_stop_room

    assert D.__version__ == "1.5.1"
    os.environ["ALPACA_PROFIT_ARM_DOLLARS"] = "0.25"
    os.environ["ALPACA_PROFIT_LOCK_DOLLARS"] = "0.25"
    # Legacy 3× helper still used by Paper Control (871 sim size math).
    D.apply_cma_live_3x_size(lane="871")
    # Live framework caps win after 3× math when lane is live 871.
    assert os.environ.get("MAX_TRADE_LOSS_DOLLARS") == "0.5"
    assert os.environ.get("BAR_MAX_ORDER_NOTIONAL") == "300"
    assert os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS") == "25"
    assert os.environ.get("CMA_MAX_DEPLOYED_NOTIONAL") == "600"

    D.apply_038_871_418_emulate_2x(lane="871")
    assert os.environ.get("BAR_PATTERN") == "MA8_90"
    assert os.environ.get("ENTRY_SPIKE_FILTER") == "1"
    assert os.environ.get("MAX_TRADE_LOSS_DOLLARS") == "3.0"
    assert os.environ.get("BAR_MIN_STOP_ROOM_PER_SHARE") == "0.05"
    assert os.environ.get("BAR_TARGET_ORDER_NOTIONAL") == "150"
    assert os.environ.get("BAR_MAX_ORDER_NOTIONAL") == "300"
    assert os.environ.get("BAR_MAX_TRADE_PROFIT_DOLLARS") == "4.50"
    assert os.environ.get("BAR_CAP_AUDIT_THRESHOLD") == "-3.0"
    assert os.environ.get("ALPACA_PROFIT_ARM_DOLLARS") == "0.5"
    assert os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS") == "25"
    assert os.environ.get("CMA_MAX_DEPLOYED_NOTIONAL") == "600"
    # 2× 418 shares: $3.00 / $0.05 = 60 (order notional still capped at $300)
    assert bar_qty_cap_for_stop_room(100, 3.0, min_room_per_share=0.05) == 60

    D.apply_038_871_418_emulate_2x(lane="038")
    assert os.environ.get("MAX_TRADE_LOSS_DOLLARS") == "3.0"
    assert os.environ.get("SCHWAB_038_BAR_MAX_TRADE_LOSS_DOLLARS") == "3.0"
    assert os.environ.get("SCHWAB_038_BAR_ALLOW_SHORTS") == "0"
    assert os.environ.get("SCHWAB_038_BAR_MAX_OPEN_POSITIONS") == "1"
    assert os.environ.get("SCHWAB_038_BAR_MAX_ORDER_NOTIONAL") == "300"
    assert os.environ.get("SCHWAB_038_BAR_MAX_DAILY_LOSS_DOLLARS") == "25"

    os.environ.pop("ALPACA_PROFIT_ARM_DOLLARS", None)
    os.environ.pop("ALPACA_PROFIT_LOCK_DOLLARS", None)
    os.environ["SCHWAB_PROFIT_ARM_DOLLARS"] = "0.40"
    os.environ["SCHWAB_PROFIT_LOCK_DOLLARS"] = "0.40"
    D.apply_cma_live_3x_size(lane="418")
    assert os.environ.get("SCHWAB_PROFIT_ARM_DOLLARS") == "0.5"
    assert os.environ.get("MAX_TRADE_LOSS_DOLLARS") == "1.5"
    assert os.environ.get("BAR_MAX_ORDER_NOTIONAL") == "300"
    assert os.environ.get("MAX_DAILY_BALANCE_LOSS_DOLLARS") == "25"
    assert os.environ.get("CMA_MAX_DEPLOYED_NOTIONAL") == "600"
    assert bar_qty_cap_for_stop_room(45, 1.5, min_room_per_share=0.05) == 30

    live_py = (SCRIPTS / "run_alpaca_bar_live_trader.py").read_text(encoding="utf-8")
    schwab_038 = (SCRIPTS / "run_schwab_trader_038.py").read_text(encoding="utf-8")
    schwab_418 = (SCRIPTS / "run_schwab_trader_418.py").read_text(encoding="utf-8")
    assert "apply_038_871_418_emulate_2x" in live_py
    assert "apply_038_871_418_emulate_2x" in schwab_038
    assert "apply_cma_live_3x_size" in schwab_418
    cfg038 = json.loads((ROOT / "Config" / "schwab_038_bar.json").read_text(encoding="utf-8"))
    cfg418 = json.loads((ROOT / "Config" / "schwab_418_bar.json").read_text(encoding="utf-8"))
    assert float(cfg038["max_trade_loss_dollars"]) == 3.0
    assert float(cfg418["max_trade_loss_dollars"]) == 1.5
    assert cfg038.get("bar_pattern") == "MA8_90"
    assert cfg418.get("bar_pattern") == "MA8_90"


def test_live_runner_does_not_force_shorts() -> None:
    text = (SCRIPTS / "run_alpaca_bar_live_trader.py").read_text(encoding="utf-8")
    assert "ALPACA_BAR_ALLOW_SHORTS" not in text


def test_engine_live_env_constants() -> None:
    eng = _load_bar_engine_with_live_env()
    assert eng.LANE_LABEL == "alpaca-arc-live"
    assert eng.FRAMEWORK_BASE == 2000.0
    assert eng.MAX_DAILY_LOSS == 75.0
    assert eng.MAX_TRADE_LOSS == 0.5


def test_live_runner_closed_idle_publishes_feed() -> None:
    """BAR fleet parity — Schwab 418/038 publish while closed; Alpaca must too."""
    live = (SCRIPTS / "run_alpaca_bar_live_trader.py").read_text(encoding="utf-8")
    paper = (SCRIPTS / "run_alpaca_bar_paper_trader.py").read_text(encoding="utf-8")
    schwab418 = (SCRIPTS / "run_schwab_trader_418.py").read_text(encoding="utf-8")
    assert "_publish_alpaca_bar_dashboard(quiet=True)" in live
    assert "_publish_alpaca_bar_dashboard(quiet=True)" in paper
    assert "publish_418_feed(quiet=True, settings=settings)" in schwab418


def test_live_shim_starts_without_import_error() -> None:
    """Live_Alpaca_Trader_BAR_Live.py only adds repo root — must not ModuleNotFoundError.

    Broker account fetch may fail in agent/CI without live keys; that is not an import error.
    """
    import subprocess
    import sys

    r = subprocess.run(
        [sys.executable, str(ROOT / "Live_Alpaca_Trader_BAR_Live.py")],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        timeout=90,
    )
    combined = (r.stdout or "") + (r.stderr or "")
    assert "ModuleNotFoundError" not in combined, combined[-2000:]
    if r.returncode != 0:
        ok_auth = (
            "request is not authorized" in combined
            or "APIError" in combined
            or "unauthorized" in combined.lower()
        )
        assert ok_auth, combined[-2000:]


def test_live_runner_cmd_cyan_console() -> None:
    text = (ROOT / "run_alpaca_bar_live_trader.cmd").read_text(encoding="utf-8")
    assert "TRADER_CONSOLE_COLOR=0B" in text
    assert "run_alpaca_bar_live_trader.py" in text


def test_live_runner_python_not_ema9() -> None:
    text = (SCRIPTS / "run_alpaca_bar_live_trader.py").read_text(encoding="utf-8")
    assert "alpaca_bar_engine" in text
    assert "poll_alpaca_arc_live_quotes" in text
    assert "alpaca_ema9" not in text.lower()
    assert "Trading" in text and "live" in text


def test_start_cmd_uses_bar_live_profile() -> None:
    text = (ROOT / "Start_ALPACA_BAR_LIVE.cmd").read_text(encoding="utf-8")
    assert "Launch_ALPACA_871_BAR.cmd" in text


def test_dashboard_no_ema9_visible_branding() -> None:
    html = (ROOT / "Dashboard" / "alpaca-arc-live-dashboard.html").read_text(encoding="utf-8")
    assert "Alpaca CMA Live" in html or "Alpaca ···871" in html
    assert "Alpaca EMA9" not in html
    assert "alpaca-ema9-live-data.json" not in html
    assert "REAL MONEY" in html
    assert "871" in html
    assert "PAPER · SIMULATED" not in html


def test_dashboard_html_utf8_and_feed_urls() -> None:
    path = ROOT / "Dashboard" / "alpaca-arc-live-dashboard.html"
    html = path.read_text(encoding="utf-8")
    assert "alpaca-arc-live-data.json" in html
    assert "alpaca-arc-live-position-quotes.json" in html
    assert "alpaca-ema9-live-data.json" not in html
    assert "GATE_FRAMEWORK_BASE = 2000" in html
    assert "const BAR_MODE = true" in html


def test_dashboard_symbol_fallbacks_match_fleet_watchlist() -> None:
    html = (ROOT / "Dashboard" / "alpaca-arc-live-dashboard.html").read_text(encoding="utf-8")
    m = re.search(r"const WATCHLIST_WEIGHT_FALLBACK = \{([^}]+)\}", html)
    assert m, "WATCHLIST_WEIGHT_FALLBACK missing"
    block = m.group(1)
    for sym in EXPECTED_BAR_SYMBOLS:
        assert f"{sym}:" in block, f"missing fallback weight for {sym}"
    for bad in RETIRED_EMA9_SYMBOLS:
        assert f"{bad}:" not in block, f"stale symbol {bad} in fallback"


def test_publish_module_live_environment() -> None:
    pub = _load_publish()
    assert pub.DASHBOARD_KEY == "alpaca-arc-live-data.json"
    assert pub.LOCAL_OUT.name == "alpaca-arc-live-data.json"


def test_build_live_payload_symbols_from_watchlist() -> None:
    pub = _load_publish()
    eng = pub._bar_engine()

    patches = [
        patch.object(pub, "symbols_bar_10", MagicMock(return_value=EXPECTED_BAR_SYMBOLS)),
        patch.object(pub, "watchlist_bar_10_path", MagicMock(return_value=ROOT / "Config" / "symbols_watchlist_bar_10.json")),
        patch.object(eng, "scan_symbols", MagicMock(return_value=[])),
        patch.object(eng, "metrics_active", MagicMock(return_value=False)),
        patch("schwab_data.is_us_equity_rth", return_value=False),
        patch("alpaca_execution.build_api", return_value=MagicMock()),
        patch(
            "alpaca_execution.fetch_account",
            return_value={
                "equity": 2020.0,
                "cash": 2020.0,
                "buying_power": 2020.0,
                "account_number": "259489871",
            },
        ),
        patch("alpaca_execution.list_positions", return_value=[]),
        patch("alpaca_execution.recent_orders", return_value=[]),
        patch("config_loader.load_settings", return_value={}),
        patch.object(eng, "default_state_path", return_value=Path("/tmp/alpaca_bar_live_state.json")),
        patch.object(eng, "load_state", return_value={"framework": {}, "session": {}}),
        patch.object(eng, "save_state", return_value=None),
        patch.object(eng, "ensure_framework_state", return_value=None),
    ]
    for p in patches:
        p.start()
    try:
        payload = pub.build_alpaca_arc_payload(settings={})
    finally:
        for p in patches:
            p.stop()

    assert payload["environment"] == "alpaca-bar-live"
    assert payload["symbols"] == sorted(EXPECTED_BAR_SYMBOLS)
    assert payload["signal_engine"] == "bar"
    assert payload["feed_status"] == "live"
    assert "IREZ" not in payload["symbols"]


def test_fleet_watchlist_top4_symbols() -> None:
    from watchlist_bar import _symbols_from, watchlist_bar_10_path

    book = sorted(_symbols_from(watchlist_bar_10_path(), max_symbols=99))
    assert book == EXPECTED_BAR_SYMBOLS


def test_live_onebox_config_risk_caps() -> None:
    """One Box retired 2026-07-13 — config file kept for archive only."""
    cfg_path = ROOT / "Config" / "alpaca_onebox_live.json"
    if not cfg_path.is_file():
        return
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert float(cfg["max_daily_balance_loss_dollars"]) == 25.0
    assert float(cfg["max_trade_loss_dollars"]) == 1.0


def test_start_live_cmd_opens_both_tabs() -> None:
    text = (ROOT / "Start_ALPACA_BAR_LIVE.cmd").read_text(encoding="utf-8")
    assert "Launch_ALPACA_871_BAR.cmd" in text


def test_startup_banner_lane_style() -> None:
    import trader_startup_banner as banner

    for lane, label in (
        ("alpaca-bar-live", "Alpaca 871 CMA"),
        ("alpaca-bar-paper-a", "Paper BAR"),
        ("alpaca-onebox-live", "Alpaca 871 One Box"),
        ("alpaca-onebox-paper", "Paper One Box"),
        ("schwab038", "Schwab 038 CMA"),
        ("schwab418", "Schwab 418 CMA"),
    ):
        assert lane in banner._LANE_STYLE
        assert banner._LANE_STYLE[lane][2] == label


def test_process_guard_live_markers() -> None:
    text = (SCRIPTS / "alpaca_bar_live_process_guard.py").read_text(encoding="utf-8")
    assert "live_alpaca_trader_bar_live.py" in text
    assert "run_alpaca_bar_live_trader" in text


def test_install_shortcut_script_targets_bar_live() -> None:
    text = (SCRIPTS / "install_alpaca_arc_live_shortcut.ps1").read_text(encoding="utf-8")
    assert "Start_ALPACA_BAR_LIVE.cmd" in text or "Launch_ALPACA_871_BAR.cmd" in text
    assert "Alpaca BAR Live.lnk" in text
    assert "Alpaca EMA9.lnk" in text


def test_install_schedule_script_targets_bar_live() -> None:
    text = (SCRIPTS / "install_alpaca_arc_live_schedule.ps1").read_text(encoding="utf-8")
    assert "run_alpaca_bar_live_trader.cmd" in text
    assert "StrategyTrader_ScheduledAlpacaArcLiveStart" in text
    assert "ScheduledAlpacaEma9Start" in text


def test_active_json_points_at_bar_live() -> None:
    active = json.loads((ROOT / "Traders" / "alpaca" / "live" / "ACTIVE.json").read_text(encoding="utf-8"))
    assert active["engine"] == "alpaca_bar"
    assert active["strategy"] == "bar"
    assert "BAR_Live" in active["file"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"OK {fn.__name__}")
        except Exception as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    if failed:
        print(f"\n{failed}/{len(tests)} failed")
        raise SystemExit(1)
    print(f"\nOK test_alpaca_arc_live ({len(tests)} tests)")
