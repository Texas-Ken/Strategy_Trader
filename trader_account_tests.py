"""
Scenario tests for Alpaca_Trader money, brackets, P/L, and data.json contract.

Run: py trader_account_tests.py
"""

from __future__ import annotations

import inspect
from pathlib import Path

from trader_contract import (
    FORMAL_TEST_SYMBOLS,
    SIMULATED_EQUITY,
    calc_notional,
    framework_realized_net,
    framework_working_balance,
    capital_guard_allows_order,
    compute_bracket_legs_long,
    exposure_pct,
    fill_activity_amount,
    long_ratchet_lock_floor_stop,
    max_deployed_notional,
    paper_working_balance,
    ratchet_trail_distance,
    round_cents,
    sum_realized_fills_excluding_open,
    sum_regulatory_fees,
)

PROJECT_ROOT = Path(__file__).resolve().parent
def _trader_py() -> Path:
    try:
        from trader_registry import active_file_path

        return active_file_path("alpaca", "paper")
    except Exception:
        return PROJECT_ROOT / "Paper_Alpaca_Trader.py"


TRADER_PY = _trader_py()


def test_scenario_01_bracket_blze_signal_price() -> None:
    """BLZE @ $7.44 signal → SL $7.29, TP $7.74, ~26 sh on $200 notional."""
    legs = compute_bracket_legs_long(7.44, 200.0)
    assert legs["qty"] == 26
    assert legs["stop_loss"] == 7.29
    assert legs["take_profit"] == 7.74


def test_scenario_02_bracket_blze_fill_price() -> None:
    """Fill @ $7.45 → TP $7.75 (2R off fill); stop still from signal in production."""
    legs = compute_bracket_legs_long(7.45, calc_notional(1000.0))
    assert legs["qty"] == 26
    assert legs["stop_loss"] == 7.30
    assert legs["take_profit"] == 7.75


def test_scenario_03_bracket_cdxs_low_price() -> None:
    """CDXS ~$2.49: trail gap must be 2% not $0.50 (ratchet companion)."""
    legs = compute_bracket_legs_long(2.49, 200.0)
    assert legs["qty"] == 80
    assert legs["stop_loss"] == 2.44
    assert legs["take_profit"] == 2.59
    assert ratchet_trail_distance(2.49) == round(2.49 * 0.02, 4)


def test_scenario_04_framework_sizing_1000() -> None:
    """$1k framework + P/L → sizing; $1,002.31 = $1,000 + $2.31 realized."""
    wb = framework_working_balance(0.0, 0.0)
    assert wb == round_cents(1000.0)
    assert framework_working_balance(2.31, 0.0) == round_cents(1002.31)
    n = calc_notional(wb)
    assert n == 200.0
    assert capital_guard_allows_order(
        n, 193.70, 0.0, max_deployed=max_deployed_notional(wb),
    )


def test_scenario_05_capital_guard_blocks_oversize() -> None:
    cap = 400.0
    assert not capital_guard_allows_order(300.0, 300.0, 0.0, max_deployed=cap)
    assert not capital_guard_allows_order(200.0, 200.0, 250.0, max_deployed=cap)
    assert capital_guard_allows_order(50.0, 50.0, 351.0, max_deployed=cap) is False


def test_alpaca_exposure_001_max_deployed_40pct() -> None:
    assert max_deployed_notional(1000.0) == 400.0
    assert max_deployed_notional(1021.38) == round_cents(1021.38 * 0.40)
    assert max_deployed_notional(99989.09) == round_cents(99989.09 * 0.40)


def test_scenario_06_capital_guard_allows_cover() -> None:
    assert capital_guard_allows_order(500.0, 500.0, 350.0, opens_new_position=False)


def test_scenario_07_exposure_pct_uses_working_balance() -> None:
    """193.70 deployed / 1000 WB ≈ 19.4% (not vs post-buy cash ~806)."""
    assert abs(exposure_pct(193.70, 1000.0) - 19.37) < 0.1


def test_scenario_08_activity_log_buy_amount_negative() -> None:
    assert fill_activity_amount("buy", 13, 7.45) == -96.85
    assert fill_activity_amount("sell", 13, 7.50) == 97.50


def test_scenario_09_realized_pl_fifo_open_buy_not_realized() -> None:
    """Open BLZE buy: FIFO realized is 0 (legacy cash-sum was -193.70)."""
    from dashboard_account_contract import paper_realized_pl_from_activity

    rows = [{
        "symbol": "BLZE",
        "event": "BUY",
        "status": "FILLED",
        "qty": 26,
        "price": 7.45,
        "timestamp_utc": "2026-05-21T15:10:30Z",
    }]
    assert paper_realized_pl_from_activity(rows, today_et="2026-05-21") == 0.0
    fills = [{"symbol": "BLZE", "side": "buy", "qty": 26, "price": 7.45}]
    assert sum_realized_fills_excluding_open(fills, set()) == -193.70


def test_scenario_10_ratchet_locks_one_dollar_blze() -> None:
    """26 sh @ $7.45 → stop floor ~$7.49 when ratchet armed."""
    floor = long_ratchet_lock_floor_stop(7.45, 26)
    assert floor == 7.49


def test_scenario_11_trader_constants_match_contract() -> None:
    from Alpaca_Trader import (
        MAX_ORDER_NOTIONAL_DOLLARS,
        POSITION_SIZE_PCT,
        STOP_LOSS_PCT,
        SYMBOLS,
        TAKE_PROFIT_R_MULT,
    )

    assert SYMBOLS == list(FORMAL_TEST_SYMBOLS)
    assert not hasattr(__import__("Alpaca_Trader"), "SIMULATED_EQUITY")
    assert STOP_LOSS_PCT == 0.02
    assert TAKE_PROFIT_R_MULT == 2.0
    assert POSITION_SIZE_PCT == 0.20
    assert MAX_ORDER_NOTIONAL_DOLLARS == 250.0


def test_scenario_12_submit_bracket_formula_in_trader_source() -> None:
    src = inspect.getsource(
        __import__("Alpaca_Trader", fromlist=["submit_bracket_order"]).submit_bracket_order
    )
    assert "entry_price * STOP_LOSS_PCT" in src
    assert 'order_class   = "bracket"' in src or 'order_class="bracket"' in src.replace(" ", "")


def test_scenario_13_data_json_no_framework_trades_pl() -> None:
    src = inspect.getsource(
        __import__("Alpaca_Trader", fromlist=["write_dashboard_data"]).write_dashboard_data
    )
    assert "framework_trades_pl" not in src
    for key in (
        "realized_pl_today",
        "working_balance",
        "opening_equity",
        "unrealized_pl_today",
        "activity",
    ):
        assert key in src


def test_scenario_14_ratchet_keeps_tp_in_source() -> None:
    from Alpaca_Trader import manage_position_profit_ratchets

    src = inspect.getsource(manage_position_profit_ratchets)
    assert "_cancel_exit_side_orders" not in src
    assert "keeping bracket take-profit" in src


def test_scenario_15_import_compute_ratchet_matches_cdxs() -> None:
    from Alpaca_Trader import compute_long_ratchet_stop

    stop = compute_long_ratchet_stop(2.49, 80, 2.58, 2.50)
    assert stop is not None
    assert stop > 2.50


def test_scenario_16_regulatory_fees_net_realized() -> None:
    """REG/TAF/CAT fees reduce framework realized and working balance."""
    fees = sum_regulatory_fees([
        {"net_amount": -0.03},
        {"net_amount": -0.01},
        {"net_amount": -0.01},
    ])
    assert fees == -0.05
    gross = 22.63
    net = framework_realized_net(gross, fees)
    assert net == round_cents(22.58)
    assert framework_working_balance(net, 0.0) == round_cents(1022.58)


SCENARIOS = [
    ("01 bracket BLZE signal 7.44", test_scenario_01_bracket_blze_signal_price),
    ("02 bracket BLZE fill 7.45", test_scenario_02_bracket_blze_fill_price),
    ("03 bracket CDXS low price", test_scenario_03_bracket_cdxs_low_price),
    ("04 framework sizing $1k", test_scenario_04_framework_sizing_1000),
    ("05 capital guard blocks", test_scenario_05_capital_guard_blocks_oversize),
    ("05b max deployed 40%", test_alpaca_exposure_001_max_deployed_40pct),
    ("06 capital guard cover", test_scenario_06_capital_guard_allows_cover),
    ("07 exposure %", test_scenario_07_exposure_pct_uses_working_balance),
    ("08 activity amount sign", test_scenario_08_activity_log_buy_amount_negative),
    ("09 realized P/L FIFO open buy", test_scenario_09_realized_pl_fifo_open_buy_not_realized),
    ("10 ratchet $1 lock BLZE", test_scenario_10_ratchet_locks_one_dollar_blze),
    ("11 constants match", test_scenario_11_trader_constants_match_contract),
    ("12 bracket in source", test_scenario_12_submit_bracket_formula_in_trader_source),
    ("13 data.json contract", test_scenario_13_data_json_no_framework_trades_pl),
    ("14 ratchet keeps TP", test_scenario_14_ratchet_keeps_tp_in_source),
    ("15 CDXS ratchet trail", test_scenario_15_import_compute_ratchet_matches_cdxs),
    ("16 regulatory fees net realized", test_scenario_16_regulatory_fees_net_realized),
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
