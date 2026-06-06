"""
===============================================================
Program: Strategy Trader — Schwab Data Module
Version: 1.0.12
Date:    2026-05-26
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
    1.0.11 - 429: prefer stale cache quietly; global fetch spacing via shared_bar_cache.
    1.0.10 - Fix now_utc closure bug in get_bars_schwab fetch helper.
    1.0.9 - shared_bar_cache: per-symbol fetch lock + stale cache on HTTP 429.
    1.0.8 - get_bars_schwab: cross-process shared_bar_cache (paper+live one fetch/symbol).
    1.0.7 - price_history_end_utc: pre-open uses Alpaca NYSE calendar so
              prior holiday (e.g. Memorial Day) is not used as Enddate.
              Startup probe still retries Enddate 400.
    1.0.6 - run_startup_schwab_token_check: retry priceHistory on Enddate 400.
    1.0.5 - price_history_end_utc: last session close ET when not in RTH
              (weekends); superseded by 1.0.7 holiday-aware calendar.
    1.0.4 - STALE_BAR guard: during US equity RTH, reject priceHistory when the
              last completed 5m bar is older than STALE_BAR_MAX_AGE_MINUTES
              (returns empty DataFrame + WARNING). Closes DEFECT 6 / CRIT-005 path.
    1.0.3 - get_1min_snapshot_schwab: latest 1-minute candle high/low/close
              for profit-ratchet trail pricing (forming bar included).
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

__version__ = "1.0.11"

import json
import logging
import os
from datetime import datetime, time, timezone, timedelta
from zoneinfo import ZoneInfo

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

# During regular session, last completed 5m bar must be newer than this (minutes).
STALE_BAR_MAX_AGE_MINUTES = 20

_ET = ZoneInfo("America/New_York")
_RTH_OPEN = time(9, 30)
_RTH_CLOSE = time(16, 0)

logger = logging.getLogger("schwab_data")


# ===============================================================
# INTERNAL HELPERS
# ===============================================================

def is_us_equity_rth(now_utc: datetime | None = None) -> bool:
    """
    True during weekday US equity regular hours (9:30–16:00 ET).

    Holidays are not modeled; the trader's Alpaca clock still gates entries.
    Stale checks are skipped outside this window so off-hours fetches are unchanged.
    """
    now_utc = now_utc or datetime.now(timezone.utc)
    et = now_utc.astimezone(_ET)
    if et.weekday() >= 5:
        return False
    t = et.time()
    return _RTH_OPEN <= t < _RTH_CLOSE


def seconds_to_rth_close(now_utc: datetime | None = None) -> float | None:
    """
    Seconds until the regular session close, or None when the market is closed.

    Prefers Alpaca ``get_clock()`` (half-day aware); falls back to 16:00 ET.
    """
    try:
        from alpaca_trade_api.rest import REST

        from config_loader import get_broker_config, load_settings

        env = os.environ.get("TRADING_ENV", "paper").strip().lower()
        settings = load_settings()
        cfg = get_broker_config(settings, env)
        api = REST(cfg["api_key"], cfg["secret_key"], cfg["base_url"])
        clk = api.get_clock()
        if not clk.is_open:
            return None
        return (clk.next_close - clk.timestamp).total_seconds()
    except Exception as exc:
        logger.debug("seconds_to_rth_close: Alpaca clock unavailable (%s); ET fallback.", exc)

    now_utc = now_utc or datetime.now(timezone.utc)
    if not is_us_equity_rth(now_utc):
        return None
    et = now_utc.astimezone(_ET)
    close_dt = datetime.combine(et.date(), _RTH_CLOSE, tzinfo=_ET)
    return max(0.0, (close_dt - et).total_seconds())


def bar_age_minutes(last_bar_utc: datetime, now_utc: datetime | None = None) -> float:
    """Minutes between last completed bar timestamp and now (UTC-aware)."""
    now_utc = now_utc or datetime.now(timezone.utc)
    if last_bar_utc.tzinfo is None:
        last_bar_utc = last_bar_utc.replace(tzinfo=timezone.utc)
    else:
        last_bar_utc = last_bar_utc.astimezone(timezone.utc)
    return (now_utc - last_bar_utc).total_seconds() / 60.0


def is_stale_5m_bar(
    last_bar_utc: datetime,
    now_utc: datetime | None = None,
    *,
    max_age_minutes: float = STALE_BAR_MAX_AGE_MINUTES,
) -> bool:
    """
    True when the last completed 5m bar is too old to trust for signals.

    Only meaningful when combined with is_us_equity_rth(); callers may skip
    the check when the market is closed.
    """
    return bar_age_minutes(last_bar_utc, now_utc) > max_age_minutes


_calendar_cache: dict[tuple[str, str], list] = {}


def _nyse_session_dates(start, end):
    """NYSE session dates in [start, end] from Alpaca calendar (cached)."""
    if isinstance(start, datetime):
        start = start.date()
    if isinstance(end, datetime):
        end = end.date()
    key = (start.isoformat(), end.isoformat())
    if key in _calendar_cache:
        return _calendar_cache[key]

    dates: list = []
    try:
        from alpaca_trade_api.rest import REST

        from config_loader import get_broker_config, load_settings

        env = os.environ.get("TRADING_ENV", "paper").strip().lower()
        settings = load_settings()
        cfg = get_broker_config(settings, env)
        api = REST(cfg["api_key"], cfg["secret_key"], cfg["base_url"])
        sessions = api.get_calendar(start=start.isoformat(), end=end.isoformat())
        for s in sessions:
            raw = getattr(s, "date", s)
            if isinstance(raw, str):
                d = datetime.strptime(raw[:10], "%Y-%m-%d").date()
            elif hasattr(raw, "date") and callable(raw.date):
                d = raw.date() if not isinstance(raw, datetime) else raw.date()
            else:
                d = raw
            dates.append(d)
        dates.sort()
    except Exception as exc:
        logger.debug(f"Schwab: Alpaca calendar unavailable ({exc}); weekend-only fallback.")
        d = start
        while d <= end:
            if d.weekday() < 5:
                dates.append(d)
            d += timedelta(days=1)

    _calendar_cache[key] = dates
    return dates


def _last_nyse_session_on_or_before(day):
    if isinstance(day, datetime):
        day = day.date()
    lookback = day - timedelta(days=21)
    sessions = _nyse_session_dates(lookback, day)
    valid = [d for d in sessions if d <= day]
    if valid:
        return max(valid)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def price_history_end_utc(
    now_utc: datetime | None = None,
    *,
    forming_buffer: bool = False,
) -> datetime:
    """
    End timestamp Schwab priceHistory accepts for the current clock.

    During RTH uses now (optional +1m buffer for the forming bar). Otherwise
    uses the most recent NYSE session close (16:00 ET), skipping holidays via
    Alpaca calendar when settings are available.
    """
    now_utc = now_utc or datetime.now(timezone.utc)
    et = now_utc.astimezone(_ET)

    if et.weekday() < 5 and _RTH_OPEN <= et.time() < _RTH_CLOSE:
        buf = timedelta(minutes=1) if forming_buffer else timedelta(0)
        return now_utc + buf

    if et.weekday() < 5 and et.time() >= _RTH_CLOSE:
        cutoff = et.date()
    else:
        cutoff = et.date()
        if et.weekday() < 5 and et.time() < _RTH_OPEN:
            cutoff = et.date() - timedelta(days=1)

    session_date = _last_nyse_session_on_or_before(cutoff)
    close_et = datetime.combine(session_date, _RTH_CLOSE, tzinfo=_ET)
    return close_et.astimezone(timezone.utc)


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
# Reuse authenticated clients per token file (avoid reload spam each cycle).
_CLIENT_CACHE: dict[str, object] = {}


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
    cache_key = os.path.normcase(os.path.abspath(token_path))
    cached = _CLIENT_CACHE.get(cache_key)
    if cached is not None:
        logger.debug("Schwab: reusing cached client (%s)", token_path)
        return cached

    if os.path.exists(token_path):
        logger.debug("Schwab: loading token from %s", token_path)
        try:
            client = client_from_token_file(
                token_path = token_path,
                api_key    = client_id,
                app_secret = secret,
            )
            logger.debug("Schwab: client authenticated from token file.")
            _CLIENT_CACHE[cache_key] = client
            return client
        except Exception as exc:
            logger.warning(
                f"Schwab: token file load failed ({exc}). "
                "Falling back to interactive auth."
            )

    logger.info("Schwab: starting interactive OAuth flow.")
    logger.info(
        "Schwab: a browser window will open. Log in, authorise, then complete "
        "the 127.0.0.1:8182 redirect (accept cert warning). Waiting up to 10 min."
    )

    client = easy_client(
        api_key          = client_id,
        app_secret       = secret,
        callback_url     = callback,
        token_path       = token_path,
        callback_timeout = 600.0,
    )
    logger.info("Schwab: OAuth complete. Token saved to %s.", token_path)
    try:
        from schwab_token_backup import validate_token_file

        ok, msg = validate_token_file(token_path)
        if not ok:
            logger.error(f"Schwab: token file failed post-OAuth check ({msg}).")
        else:
            from schwab_token_backup import backup_token_encrypted

            bak = backup_token_encrypted(token_path)
            if bak:
                logger.info(f"Schwab: token backup: {bak}")
    except Exception as exc:
        logger.warning(f"Schwab: post-OAuth token check skipped: {exc}")
    _CLIENT_CACHE[cache_key] = client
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


def run_startup_schwab_token_check(settings: dict) -> None:
    """Log days-until-expiry; confirm Schwab API accepts the on-disk token."""
    cfg = _get_schwab_cfg(settings)
    token_path = cfg["token_path"]
    check_token_age(settings)
    try:
        client = client_from_token_file(
            token_path=token_path,
            api_key=cfg["app_key"],
            app_secret=cfg["app_secret"],
        )
        now = datetime.now(timezone.utc)
        last_err = None
        for day_back in range(12):
            probe = now - timedelta(days=day_back)
            end = price_history_end_utc(probe)
            resp = client.get_price_history(
                "MARA",
                period_type=client.PriceHistory.PeriodType.DAY,
                frequency_type=client.PriceHistory.FrequencyType.MINUTE,
                frequency=client.PriceHistory.Frequency.EVERY_FIVE_MINUTES,
                start_datetime=end - timedelta(days=2),
                end_datetime=end,
            )
            if resp.status_code == 200:
                logger.info("Schwab: startup API check OK (priceHistory).")
                return
            if resp.status_code == 400 and "Enddate" in (resp.text or ""):
                last_err = resp.text[:120]
                continue
            raise RuntimeError(f"Schwab API {resp.status_code}: {resp.text[:120]}")
        raise RuntimeError(f"Schwab token unusable: Enddate rejected after retries ({last_err})")
    except Exception as exc:
        logger.error(f"Schwab: startup API check failed — {exc}")
        err = str(exc)
        if "invalid_grant" in err or "Refresh token is invalid" in err:
            raise RuntimeError(
                f"Schwab token unusable: refresh token invalid, expired, or revoked "
                f"({token_path}). Re-run OAuth on this machine (schwab_manual_auth.py) or copy a "
                f"fresh schwab_token.json from the PC that just authenticated. "
                f"Re-auth on one machine revokes older tokens for the same Schwab app."
            ) from exc
        raise RuntimeError(f"Schwab token unusable: {exc}") from exc


# ===============================================================
# PUBLIC: get_bars_schwab
# ===============================================================

def get_bars_schwab(client, symbol: str, *, now_utc: datetime | None = None) -> pd.DataFrame:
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
    from shared_bar_cache import (
        get_stale_cached_bars,
        load_bars_through_cache,
        log_429_once,
    )

    def _fetch_from_schwab() -> pd.DataFrame:
        try:
            clk = now_utc if now_utc is not None else datetime.now(timezone.utc)
            end_dt = price_history_end_utc(clk, forming_buffer=True)
            start_dt = end_dt - timedelta(days=10)

            resp = client.get_price_history(
                symbol=symbol,
                period_type=client.PriceHistory.PeriodType.DAY,
                frequency_type=client.PriceHistory.FrequencyType.MINUTE,
                frequency=client.PriceHistory.Frequency.EVERY_FIVE_MINUTES,
                start_datetime=start_dt,
                end_datetime=end_dt,
                need_extended_hours_data=False,
            )

            if resp.status_code == 429:
                stale = get_stale_cached_bars(symbol)
                if stale is not None:
                    logger.debug(
                        f"Schwab 429 {symbol}; using stale shared cache "
                        f"(last={stale.index[-1]})"
                    )
                    return stale
                log_429_once(symbol, 429, resp.text or "")
                return pd.DataFrame()

            if resp.status_code != 200:
                logger.error(
                    f"Schwab priceHistory HTTP {resp.status_code} for {symbol}: "
                    f"{resp.text}"
                )
                stale = get_stale_cached_bars(symbol)
                return stale if stale is not None else pd.DataFrame()

            data = resp.json()
            candles = data.get("candles", [])

            if not candles:
                logger.warning(f"Schwab: no candles returned for {symbol}.")
                return pd.DataFrame()

            df = pd.DataFrame(candles)
            df["datetime"] = pd.to_datetime(df["datetime"], unit="ms", utc=True)
            df = df.set_index("datetime").sort_index()
            df = df[["open", "high", "low", "close", "volume"]]
            df = _drop_incomplete_latest_bar(df, clk)

            if not df.empty and is_us_equity_rth(clk):
                last_ts = df.index[-1]
                last_dt = (
                    last_ts.to_pydatetime()
                    if hasattr(last_ts, "to_pydatetime")
                    else last_ts
                )
                if is_stale_5m_bar(last_dt, clk):
                    age = bar_age_minutes(last_dt, clk)
                    logger.warning(
                        f"Schwab: STALE_BAR {symbol} — last completed 5m bar "
                        f"{last_dt.isoformat()} age={age:.1f}m "
                        f"(max {STALE_BAR_MAX_AGE_MINUTES}m during RTH); "
                        f"returning no bars."
                    )
                    return pd.DataFrame()

            if len(df) > BARS_TO_FETCH:
                df = df.iloc[-BARS_TO_FETCH:]

            logger.debug(
                f"Schwab: {symbol} — {len(df)} bars fetched, last={df.index[-1]}"
            )
            return df

        except Exception as exc:
            logger.error(f"Schwab: get_bars_schwab failed for {symbol}: {exc}")
            stale = get_stale_cached_bars(symbol)
            return stale if stale is not None else pd.DataFrame()

    return load_bars_through_cache(symbol, _fetch_from_schwab)


def get_1min_snapshot_schwab(client, symbol: str) -> dict[str, float] | None:
    """
    Latest 1-minute candle for profit-ratchet trail pricing.

    Unlike get_bars_schwab, the forming (incomplete) 1-minute bar is kept so
    intra-minute highs/lows can tighten stops between 5-minute signal bars.
    """
    try:
        now_utc = datetime.now(timezone.utc)
        start_dt = now_utc - timedelta(days=1)
        end_dt = now_utc + timedelta(minutes=1)

        resp = client.get_price_history(
            symbol=symbol,
            period_type=client.PriceHistory.PeriodType.DAY,
            frequency_type=client.PriceHistory.FrequencyType.MINUTE,
            frequency=client.PriceHistory.Frequency.EVERY_MINUTE,
            start_datetime=start_dt,
            end_datetime=end_dt,
            need_extended_hours_data=False,
        )

        if resp.status_code != 200:
            logger.debug(
                f"Schwab 1m snapshot HTTP {resp.status_code} for {symbol}: {resp.text}"
            )
            return None

        candles = resp.json().get("candles", [])
        if not candles:
            return None

        df = pd.DataFrame(candles)
        df["datetime"] = pd.to_datetime(df["datetime"], unit="ms", utc=True)
        df = df.set_index("datetime").sort_index()
        row = df.iloc[-1]
        return {
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
        }

    except Exception as exc:
        logger.debug(f"Schwab: get_1min_snapshot_schwab failed for {symbol}: {exc}")
        return None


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
