"""
Alpaca_Trader money/order contract (mirror Alpaca_Trader.py v2.22.18+).

Keep in sync with:
  submit_bracket_order(), calc_notional(), capital_guard_allows_order(),
  get_working_balance() paper model, get_recent_alpaca_fills amount sign,
  get_realized_pl_from_alpaca() open-symbol exclusion.
"""

from __future__ import annotations

from typing import Any

# Match Alpaca_Trader.py strategy parameters (update together).
STOP_LOSS_PCT = 0.02
TAKE_PROFIT_R_MULT = 2.0
POSITION_SIZE_PCT = 0.20
SIMULATED_EQUITY = 1000.00
MAX_ORDER_NOTIONAL_DOLLARS = 250.00
MAX_TOTAL_EXPOSURE_PCT = 0.40
# Legacy fixed cap (pre ALPACA-EXPOSURE-001); use max_deployed_notional() in production.
MAX_DEPLOYED_NOTIONAL_DOLLARS = 400.00
MAX_DAILY_BALANCE_LOSS_DOLLARS = 100.00
POSITION_PROFIT_LOCK_DOLLARS = 1.00
POSITION_TRAIL_CUSHION_DOLLARS = 0.50
from watchlist_config import tradeable_symbols

FORMAL_TEST_SYMBOLS = tuple(tradeable_symbols())


def round_cents(v: float) -> float:
    return round(float(v) * 100) / 100


def compute_bracket_legs_long(
    entry_price: float,
    notional: float,
    *,
    stop_loss_pct: float = STOP_LOSS_PCT,
    take_profit_r_mult: float = TAKE_PROFIT_R_MULT,
) -> dict[str, float | int]:
    """Mirror submit_bracket_order() long leg prices before api.submit_order."""
    risk = entry_price * stop_loss_pct
    stop_loss = round(entry_price - risk, 2)
    take_profit = round(entry_price + risk * take_profit_r_mult, 2)
    qty = max(int(notional / entry_price), 1) if entry_price > 0 else 0
    return {
        "qty": qty,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "risk_per_share": round(risk, 4),
    }


def calc_notional(working_balance: float, *, pct: float = POSITION_SIZE_PCT) -> float:
    return round(working_balance * pct, 2)


def paper_working_balance(alpaca_equity: float, strategy_offset: float) -> float:
    """Legacy offset view (diagnostic); sizing uses framework_working_balance."""
    return round_cents(alpaca_equity - strategy_offset)


def framework_working_balance(
    realized_since_reset: float,
    unrealized: float,
    *,
    simulated_equity: float = SIMULATED_EQUITY,
) -> float:
    """Paper/live framework headline: $1,000 + realized + open P/L."""
    return round_cents(simulated_equity + realized_since_reset + unrealized)


def sum_regulatory_fees(fee_rows: list[dict[str, Any]]) -> float:
    """Sum Alpaca FEE net_amount rows (negative cash outflow)."""
    total = 0.0
    for row in fee_rows:
        total += float(row.get("net_amount") or row.get("amount") or 0)
    return round_cents(total)


def framework_realized_net(fifo_realized: float, regulatory_fees: float) -> float:
    """FIFO round-trip P/L net of REG/TAF/CAT fees (fees sum is negative)."""
    return round_cents(fifo_realized + regulatory_fees)


def exposure_pct(deployed: float, working_balance: float) -> float:
    if working_balance <= 0:
        return 0.0
    return round(deployed / working_balance * 100, 2)


def max_deployed_notional(
    working_balance: float,
    *,
    pct: float = MAX_TOTAL_EXPOSURE_PCT,
) -> float:
    """Max total deployed notional = pct of working balance (ALPACA-EXPOSURE-001)."""
    if working_balance <= 0:
        return 0.0
    return round_cents(working_balance * pct)


def capital_guard_allows_order(
    requested_notional: float,
    order_value: float,
    live_exposure: float,
    *,
    opens_new_position: bool = True,
    max_order: float = MAX_ORDER_NOTIONAL_DOLLARS,
    max_deployed: float = MAX_DEPLOYED_NOTIONAL_DOLLARS,
) -> bool:
    if not opens_new_position:
        return True
    if requested_notional > max_order:
        return False
    if order_value > max_order:
        return False
    if live_exposure + order_value > max_deployed:
        return False
    return True


def fill_activity_amount(side: str, qty: float, price: float) -> float:
    """Mirror get_recent_alpaca_fills() amount sign."""
    amount = qty * price
    if str(side).lower() == "buy":
        amount = -amount
    return round_cents(amount)


def sum_realized_fills_excluding_open(
    fills: list[dict[str, Any]],
    open_symbols: set[str],
) -> float:
    """Mirror get_realized_pl_from_alpaca() cash-flow sum for flat symbols only."""
    realized = 0.0
    for f in fills:
        symbol = f.get("symbol", "")
        if symbol in open_symbols:
            continue
        qty = float(f.get("qty", 0) or 0)
        price = float(f.get("price", 0) or 0)
        side = str(f.get("side", "")).lower()
        if side == "sell":
            realized += qty * price
        elif side == "buy":
            realized -= qty * price
    return round_cents(realized)


def ratchet_trail_distance(entry: float) -> float:
    return min(POSITION_TRAIL_CUSHION_DOLLARS, round(entry * STOP_LOSS_PCT, 4))


def long_ratchet_lock_floor_stop(entry: float, qty: int) -> float:
    """Minimum sell-stop when ratchet armed (floor = entry + $1/qty)."""
    return round(entry + POSITION_PROFIT_LOCK_DOLLARS / qty, 2)
