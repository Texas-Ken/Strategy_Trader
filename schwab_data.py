"""
===============================================================
Program: Strategy Trader — Schwab Data Module
Version: 1.0.2
Date:    2026-05-15
Author:  Ken + Claude AI
Description:
    Provides SIP-quality 5-minute bar data from the Charles Schwab
    priceHistory API via the schwab-py library.

    Three public functions consumed by Alpaca_Trader.py:

        build_schwab_client(settings)
            Authenticates with Schwab using OAuth2 and returns a
            ready-to-use schwab-py client. Called once at startup.

        check_token_age(settings)
            Reads the stored token file and warns if the 7-day
            refresh token is within TOKEN_WARN_DAYS of expiry.
            Called once at startup; operator must re-auth manually
            each Saturday before the token expires.

        get_bars_schwab(client, symbol)
            Fetches the most recent N 5-minute bars for symbol and
            returns a pandas DataFrame with columns:
                open, high, low, close, volume
            Returns an empty DataFrame on any error so the caller
            can safely check bars.empty without extra guards.

    Settings expected in settings["schwab"]:
        app_key        : Schwab app key (Client ID)
        app_secret     : Schwab app secret (Client Secret)
        callback_url   : OAuth callback (https://127.0.0.1)
        token_path     : Path to the JSON token file

Changelog:
    1.0.2 - CRITICAL FIX: get_bars_schwab now passes explicit
              start_datetime and end_datetime to Schwab's priceHistory
              API. Previously the function used period_type=DAY +
              period=10 without an explicit end window, and Schwab
              returned bars ending at the LAST COMPLETED trading day —
              never today's intraday bars. EMAs and RSI were frozen
              all session because the trader was reading yesterday's
              data. Diagnostic confirmed: tail of get_bars_schwab('AM')
              on Fri May 15 at 12:18 PM ET returned bars ending
              2026-05-14 19:55 UTC (Thursday 3:55 PM ET close).
              Fix: pass start_datetime=now-10days and end_datetime=now
              so the response window explicitly includes today.
              Removed period=TEN_DAYS — Schwab ignores period when
              start/end are explicit, and leaving it in caused mixed
              parameter precedence. periodType, frequencyType,
              frequency, needExtendedHoursData all unchanged.
    1.0.1 - Fixed key-name mismatch with config_loader REQUIRED_SCHEMA:
              renamed client_id/client_secret -> app_key/app_secret in
              _get_schwab_cfg() and build_schwab_client(). Updated
              docstrings and KeyError messages to match.
    1.0.0 - Initial implementation for Strategy Trader v1.8.0.
===============================================================
"""

__version__ = "1.0.3"

import json
import logging
import os
from datetime import datetime, timezone, timedelta

import pandas as pd

try:
    import schwab
    from schwab.auth import easy_client, client_from_token_file
except ImportError as exc:
    raise ImportError(
        "schwab-py is not installed. Run: pip install schwab-py"
    ) from exc

# ===============================================================
# CONSTANTS
# ===============================================================

# Number of 5-minute bars to fetch per symbol per call.
# BARS_NEEDED in Alpaca_Trader = max(EMA_SLOW + 5, RSI_PERIOD + 5) = 55.
# We fetch 200 to give indicators plenty of warm-up history.
BARS_TO_FETCH    = 200

# Warn if the Schwab refresh token expires within this many days.
TOKEN_WARN_DAYS  = 2

logger = logging.getLogger("schwab_data")


# ===============================================================
# INTERNAL HELPERS
# ===============================================================

def _get_schwab_cfg(settings: dict) -> dict:
    """
    Extract and validate the schwab config block from settings.

    Raises KeyError with a clear message if any required key is
    missing so the operator knows exactly what to add to settings.json.
    """
    try:
        cfg = settings["schwab"]
    except KeyError:
        raise KeyError(
            "Missing 'schwab' block in settings.json. "
            "Expected keys: app_key, app_secret, callback_url, token_path"
        )

    required = ["app_key", "app_secret", "callback_url", "token_path"]
    missing  = [k for k in required if not cfg.get(k)]
    if missing:
        raise KeyError(
            f"Missing required Schwab config keys: {missing}. "
            "Check your settings.json schwab block."
        )
    return cfg


# ===============================================================
# PUBLIC: build_schwab_client
# ===============================================================

def build_schwab_client(settings: dict):
    """
    Build and return an authenticated schwab-py client.

    Authentication flow
    -------------------
    1. If token_path exists and is readable → load it directly via
       client_from_token_file(). No browser interaction needed.
    2. If token_path does not exist → run easy_client() which opens
       a browser for the initial OAuth login, then saves the token
       to token_path for future runs.

    The returned client is used exclusively for priceHistory calls.
    Alpaca handles all order execution; this client never submits orders.

    Parameters
    ----------
    settings : dict
        Full settings dict from config_loader.load_settings().
        Must contain a "schwab" block with app_key, app_secret,
        callback_url, and token_path.

    Returns
    -------
    schwab.client.Client
        Authenticated schwab-py client instance.

    Raises
    ------
    KeyError   : Missing config keys.
    FileNotFoundError : token_path directory does not exist.
    schwab.auth.AuthenticationError : OAuth flow failed.
    """
    cfg        = _get_schwab_cfg(settings)
    client_id  = cfg["app_key"]
    secret     = cfg["app_secret"]
    callback   = cfg["callback_url"]
    token_path = cfg["token_path"]

    if os.path.exists(token_path):
        logger.info(f"Schwab: loading token from {token_path}")
        try:
            client = client_from_token_file(
                token_path = token_path,
                api_key    = client_id,
                app_secret = secret,
            )
            logger.info("Schwab: client authenticated from token file.")
            return client
        except Exception as exc:
            logger.warning(
                f"Schwab: token file load failed ({exc}). "
                "Falling back to interactive auth."
            )

    # No token file — run interactive OAuth flow
    logger.info("Schwab: no token file found — starting interactive OAuth flow.")
    logger.info("Schwab: a browser window will open. Log in and authorise the app.")

    client = easy_client(
        api_key         = client_id,
        app_secret      = secret,
        callback_url    = callback,
        token_path      = token_path,
    )
    logger.info(f"Schwab: OAuth complete. Token saved to {token_path}.")
    return client


# ===============================================================
# PUBLIC: check_token_age
# ===============================================================

def check_token_age(settings: dict) -> None:
    """
    Warn if the Schwab refresh token is approaching expiry.

    Schwab refresh tokens expire after 7 days. This function reads
    the token JSON file, parses the creation_timestamp field written
    by schwab-py, and logs a WARNING if fewer than TOKEN_WARN_DAYS
    days remain. The operator must re-run the OAuth flow (schwab_data
    --auth or restart the app without a token file) each Saturday
    to refresh the token before trading the following week.

    Parameters
    ----------
    settings : dict
        Full settings dict. Must contain settings["schwab"]["token_path"].

    Returns
    -------
    None. Logs INFO or WARNING; never raises.
    """
    cfg        = _get_schwab_cfg(settings)
    token_path = cfg["token_path"]

    if not os.path.exists(token_path):
        logger.warning(
            f"Schwab: token file not found at {token_path}. "
            "Run with --auth to generate a token before trading."
        )
        return

    try:
        with open(token_path) as f:
            token_data = json.load(f)

        # schwab-py stores token creation time as "creation_timestamp" (epoch seconds)
        creation_ts = token_data.get("creation_timestamp")
        if creation_ts is None:
            logger.warning("Schwab: cannot determine token age — 'creation_timestamp' not found in token file.")
            return

        created_at  = datetime.fromtimestamp(creation_ts, tz=timezone.utc)
        expires_at  = created_at + timedelta(days=7)
        now         = datetime.now(timezone.utc)
        days_left   = (expires_at - now).days

        if days_left <= TOKEN_WARN_DAYS:
            logger.warning(
                f"Schwab: ⚠️  REFRESH TOKEN EXPIRES IN {days_left} DAY(S) "
                f"(expires {expires_at.strftime('%Y-%m-%d %H:%M UTC')}). "
                "Re-authenticate this Saturday before market open."
            )
        else:
            logger.info(
                f"Schwab: token OK — expires {expires_at.strftime('%Y-%m-%d %H:%M UTC')} "
                f"({days_left} days remaining)."
            )

    except (json.JSONDecodeError, OSError) as exc:
        logger.warning(f"Schwab: could not read token file: {exc}")


# ===============================================================
# PUBLIC: get_bars_schwab
# ===============================================================

def get_bars_schwab(client, symbol: str) -> pd.DataFrame:
    """
    Fetch the most recent BARS_TO_FETCH 5-minute bars for symbol.

    Uses the Schwab priceHistory endpoint with:
        periodType            = day
        frequencyType         = minute
        frequency             = 5    (5-minute bars)
        needExtendedHoursData = False  (regular session only)
        start_datetime        = now − 10 days   (explicit window start)
        end_datetime          = now + 1 minute  (explicit window end)

    Why explicit start/end (v1.0.2 fix)
    ------------------------------------
    The previous version used period_type=DAY + period=TEN_DAYS without
    explicit start/end. Schwab's response in that mode ends at the
    LAST COMPLETED trading day — today's in-progress bars are excluded.
    That bug froze EMAs against yesterday's close all session.

    With explicit start_datetime and end_datetime, Schwab returns every
    bar between those two timestamps, including today's intraday bars.
    The 1-minute buffer on end_datetime ensures the latest closed bar
    is included even if there's clock skew between client and server.

    Return value
    ------------
    pd.DataFrame with columns: open, high, low, close, volume
    Index is a DatetimeIndex (UTC). Sorted oldest-first so that
    indicator helpers (ema, rsi) in Alpaca_Trader work correctly.

    Returns an empty DataFrame (pd.DataFrame()) on any error —
    Alpaca_Trader.py checks bars.empty and skips the symbol cleanly.

    Parameters
    ----------
    client : schwab.client.Client
        Authenticated client from build_schwab_client().
    symbol : str
        Ticker symbol e.g. "GRRR".

    Returns
    -------
    pd.DataFrame or empty DataFrame on error.
    """
    try:
        # Explicit window — see v1.0.2 changelog for rationale.
        # Use UTC timezone-aware datetimes so schwab-py serialises them
        # to milliseconds-since-epoch correctly.
        now_utc        = datetime.now(timezone.utc)
        start_dt       = now_utc - timedelta(days=10)
        end_dt         = now_utc + timedelta(minutes=1)

        resp = client.get_price_history(
            symbol                   = symbol,
            period_type              = client.PriceHistory.PeriodType.DAY,
            frequency_type           = client.PriceHistory.FrequencyType.MINUTE,
            frequency                = client.PriceHistory.Frequency.EVERY_FIVE_MINUTES,
            start_datetime           = start_dt,
            end_datetime             = end_dt,
            need_extended_hours_data = False,
        )

        if resp.status_code != 200:
            logger.error(
                f"Schwab priceHistory HTTP {resp.status_code} for {symbol}: {resp.text}"
            )
            return pd.DataFrame()

        data   = resp.json()
        candles = data.get("candles", [])

        if not candles:
            logger.warning(f"Schwab: no candles returned for {symbol}.")
            return pd.DataFrame()

        df = pd.DataFrame(candles)

        # Schwab returns datetime in milliseconds epoch UTC
        df["datetime"] = pd.to_datetime(df["datetime"], unit="ms", utc=True)
        df = df.set_index("datetime").sort_index()
        df = df[["open", "high", "low", "close", "volume"]]
        df = _drop_incomplete_latest_bar(df, now_utc)

        # Trim to BARS_TO_FETCH most recent bars
        if len(df) > BARS_TO_FETCH:
            df = df.iloc[-BARS_TO_FETCH:]

        logger.debug(f"Schwab: {symbol} — {len(df)} bars fetched, last={df.index[-1]}")
        return df

    except Exception as exc:
        logger.error(f"Schwab: get_bars_schwab failed for {symbol}: {exc}")
        return pd.DataFrame()


def _drop_incomplete_latest_bar(df: pd.DataFrame, now_utc: datetime | None = None) -> pd.DataFrame:
    """
    Remove the currently forming 5-minute candle.

    Schwab can include the active intraday candle in priceHistory responses.
    Strategy signals must be evaluated only on completed bars, so keep rows
    strictly older than the current 5-minute bucket start.
    """
    if df.empty:
        return df

    now_utc = now_utc or datetime.now(timezone.utc)
    current_bar_start = now_utc.replace(
        minute=now_utc.minute - (now_utc.minute % 5),
        second=0,
        microsecond=0,
    )
    return df[df.index < current_bar_start]


# ===============================================================
# CLI — initial auth flow
# ===============================================================

if __name__ == "__main__":
    """
    Run this module directly to perform the initial OAuth flow:
        python schwab_data.py

    It will open a browser, prompt you to log in to Schwab, and
    save the token to the path configured in settings.json.
    After this runs successfully, Alpaca_Trader.py will load the
    token automatically on every subsequent startup.
    """
    import sys
    from config_loader import load_settings, get_logger

    log = get_logger("schwab_data")
    log.info("schwab_data: starting initial OAuth flow...")

    try:
        cfg     = load_settings()
        client  = build_schwab_client(cfg)
        check_token_age(cfg)
        log.info("schwab_data: auth complete. You can now run Alpaca_Trader.py.")
        sys.exit(0)
    except Exception as exc:
        log.error(f"schwab_data: auth failed: {exc}")
        sys.exit(1)
