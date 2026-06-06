"""
Bar-data facade for Strategy Trader.

Default backend: Schwab SIP (priceHistory). Optional Alpaca SIP when subscribed.

BAR_DATA_MODE (env overrides the mode passed from Alpaca_Trader): auto | alpaca | schwab
  schwab — always Schwab (default)
  auto   — probe Alpaca recent SIP; else Schwab
  alpaca — require Alpaca SIP (startup error if not subscribed)
"""

__version__ = "1.0.1"

import logging
import os
from typing import Literal

import pandas as pd
from alpaca_trade_api.rest import REST

from alpaca_data import (
    __version__ as ALPACA_DATA_VERSION,
    get_1min_snapshot_alpaca,
    get_bars_alpaca,
    sip_recent_available,
)
from schwab_data import (
    __version__ as SCHWAB_DATA_VERSION,
    build_schwab_client,
    check_token_age,
    get_1min_snapshot_schwab,
    get_bars_schwab,
)

logger = logging.getLogger("strategy_trader")

BarBackend = Literal["alpaca-sip", "schwab"]

_backend: BarBackend | None = None
_api: REST | None = None
_schwab_client = None
_description = "uninitialized"


def init(
    api: REST,
    settings: dict,
    *,
    mode: str = "schwab",
    probe_symbol: str,
) -> BarBackend:
    """Select bar backend once at trader startup."""
    global _backend, _api, _schwab_client, _description

    _api = api
    resolved = os.environ.get("BAR_DATA_MODE", mode).strip().lower()

    if resolved not in ("auto", "alpaca", "schwab"):
        raise ValueError(
            f"BAR_DATA_MODE must be auto, alpaca, or schwab (got {resolved!r})"
        )

    use_alpaca = resolved == "alpaca"
    if resolved == "auto":
        use_alpaca = sip_recent_available(api, probe_symbol)

    if use_alpaca:
        _backend = "alpaca-sip"
        _schwab_client = None
        _description = "Alpaca SIP (consolidated tape)"
        logger.info(
            "Bar data backend: Alpaca SIP — single broker for orders and bars."
        )
        return _backend

    if resolved == "alpaca":
        raise RuntimeError(
            "BAR_DATA_MODE=alpaca but this account cannot query recent Alpaca SIP bars. "
            "Subscribe to Algo Trader Plus, or set BAR_DATA_MODE=auto or schwab."
        )

    _schwab_client = build_schwab_client(settings)
    _backend = "schwab"
    if resolved == "auto":
        _description = "Schwab SIP (Alpaca recent SIP not on subscription)"
        logger.info(
            "Bar data backend: Schwab SIP — Alpaca recent SIP unavailable; "
            "no IEX fallback."
        )
    else:
        _description = "Schwab SIP (priceHistory)"
        logger.info("Bar data backend: Schwab SIP.")
    return _backend


def backend() -> BarBackend | None:
    return _backend


def description() -> str:
    return _description


def run_startup_token_check(settings: dict) -> None:
    if _backend == "schwab":
        from schwab_data import run_startup_schwab_token_check

        run_startup_schwab_token_check(settings)


def get_bars(symbol: str) -> pd.DataFrame:
    if _backend == "alpaca-sip":
        return get_bars_alpaca(_api, symbol, feed="sip")
    return get_bars_schwab(_schwab_client, symbol)


def get_1min_snapshot(symbol: str) -> dict[str, float] | None:
    if _backend == "alpaca-sip":
        return get_1min_snapshot_alpaca(_api, symbol, feed="sip")
    return get_1min_snapshot_schwab(_schwab_client, symbol)
