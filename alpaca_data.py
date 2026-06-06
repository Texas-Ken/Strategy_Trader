"""
Alpaca Markets bar data for Strategy Trader (5-minute signals, 1-minute ratchet).

Uses the same REST credentials as order execution. SIP feed requires Algo Trader
Plus for *recent* bars; without it, market_data.py falls back to Schwab SIP.
"""

__version__ = "1.0.1"

from datetime import datetime, timedelta, timezone

import pandas as pd
from alpaca_trade_api.rest import APIError, REST, TimeFrame

BARS_TO_FETCH = 200

_TF_5MIN = TimeFrame(5, TimeFrame.Minute)
_TF_1MIN = TimeFrame.Minute


def _drop_incomplete_5m(df: pd.DataFrame, now_utc: datetime | None = None) -> pd.DataFrame:
    if df.empty:
        return df
    now_utc = now_utc or datetime.now(timezone.utc)
    current_bar_start = now_utc.replace(
        minute=now_utc.minute - (now_utc.minute % 5),
        second=0,
        microsecond=0,
    )
    return df[df.index < current_bar_start]


def _normalize_bars_df(raw: pd.DataFrame) -> pd.DataFrame:
    if raw.empty:
        return raw
    df = raw[["open", "high", "low", "close", "volume"]].copy()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")
    return df.sort_index()


def sip_recent_available(api: REST, probe_symbol: str) -> bool:
    """
    True when this account can query recent consolidated (SIP) bars.

    Free/basic Alpaca plans return HTTP 403 for recent SIP; IEX is not used here
    because it is not equivalent to Schwab SIP (partial tape, often stale 5m bars).
    """
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=6)
        raw = api.get_bars(
            probe_symbol,
            _TF_5MIN,
            start=start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            end=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            adjustment="raw",
            feed="sip",
        ).df
        if raw.empty:
            return False
        df = _normalize_bars_df(raw)
        last_ts = df.index[-1]
        age = end - last_ts.to_pydatetime().replace(tzinfo=timezone.utc)
        return age <= timedelta(minutes=12)
    except APIError as exc:
        msg = str(exc).lower()
        if "sip" in msg or "subscription" in msg or "403" in msg:
            return False
        raise


def get_bars_alpaca(
    api: REST,
    symbol: str,
    *,
    feed: str = "sip",
) -> pd.DataFrame:
    """Recent 5-minute bars (completed candles only)."""
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=10)
        raw = api.get_bars(
            symbol,
            _TF_5MIN,
            start=start.strftime("%Y-%m-%d"),
            end=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            adjustment="raw",
            feed=feed,
        ).df
        if raw.empty:
            return pd.DataFrame()
        df = _normalize_bars_df(raw)
        df = _drop_incomplete_5m(df, end)
        if len(df) > BARS_TO_FETCH:
            df = df.iloc[-BARS_TO_FETCH:]
        return df
    except APIError:
        return pd.DataFrame()


def get_1min_snapshot_alpaca(
    api: REST,
    symbol: str,
    *,
    feed: str = "sip",
) -> dict[str, float] | None:
    """Latest 1-minute candle (forming bar ok) for profit-ratchet trail pricing."""
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=1)
        raw = api.get_bars(
            symbol,
            _TF_1MIN,
            start=start.strftime("%Y-%m-%d"),
            end=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            adjustment="raw",
            feed=feed,
        ).df
        if raw.empty:
            return None
        df = _normalize_bars_df(raw)
        row = df.iloc[-1]
        return {
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
        }
    except APIError:
        return None


def _trade_price(trade) -> float | None:
    for attr in ("price", "p"):
        raw = getattr(trade, attr, None)
        if raw is not None:
            val = float(raw)
            if val > 0:
                return val
    return None


def _quote_mid(quote) -> float | None:
    bid = ask = None
    for attr in ("bid_price", "bid_p", "bp"):
        raw = getattr(quote, attr, None)
        if raw is not None:
            bid = float(raw)
            break
    for attr in ("ask_price", "ask_p", "ap"):
        raw = getattr(quote, attr, None)
        if raw is not None:
            ask = float(raw)
            break
    if bid and bid > 0 and ask and ask > 0:
        return (bid + ask) / 2.0
    return None


def get_live_trade_price(api: REST, symbol: str) -> float | None:
    """
    Latest executable reference: last trade, else quote mid (Alpaca SIP when available).
    Used for paper-lane ratchet and pre-entry verification.
    """
    try:
        px = _trade_price(api.get_latest_trade(symbol))
        if px is not None:
            return round(px, 4)
    except APIError:
        pass
    try:
        mid = _quote_mid(api.get_latest_quote(symbol))
        if mid is not None:
            return round(mid, 4)
    except APIError:
        pass
    return None
