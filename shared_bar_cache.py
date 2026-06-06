"""
Cross-process Schwab 5m bar cache for paper + live traders on one machine.

One process fetches per symbol per TTL window; the other waits on the fetch lock
and reads the written cache (avoids duplicate priceHistory calls / HTTP 429).
"""

from __future__ import annotations

import logging
import os
import pickle
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from config_loader import TRADING_ROOT

__version__ = "1.0.3"

logger = logging.getLogger("shared_bar_cache")

CACHE_TTL_SEC = float(os.environ.get("SHARED_BAR_CACHE_TTL_SEC", "58"))
STALE_MAX_SEC = float(os.environ.get("SHARED_BAR_CACHE_STALE_SEC", "600"))
# Dashboard / off-hours: reuse last RTH bars up to 7 days (Schwab refresh cycle).
DISPLAY_STALE_MAX_SEC = float(os.environ.get("SHARED_BAR_DISPLAY_STALE_SEC", "604800"))
# Minimum gap between Schwab priceHistory calls (any symbol, any process).
SCHWAB_FETCH_MIN_GAP_SEC = float(os.environ.get("SCHWAB_FETCH_MIN_GAP_SEC", "0.45"))
_last_global_fetch_mono = 0.0
CACHE_DIR = Path(
    os.environ.get("SHARED_BAR_CACHE_DIR", str(TRADING_ROOT / ".shared_bars"))
)
_429_logged: set[str] = set()


def _symbol_path(symbol: str) -> Path:
    return CACHE_DIR / f"{symbol.strip().upper()}.pkl"


def _fetch_lock_path(symbol: str) -> Path:
    return CACHE_DIR / f"{symbol.strip().upper()}.fetch.lock"


@contextmanager
def _interprocess_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as lf:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                lf.seek(0)
                msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _read_payload(symbol: str) -> dict | None:
    path = _symbol_path(symbol)
    if not path.is_file():
        return None
    try:
        with _interprocess_lock(path.with_suffix(".lock")):
            with open(path, "rb") as f:
                return pickle.load(f)
    except Exception as exc:
        logger.debug(f"shared_bar_cache: read failed for {symbol}: {exc}")
        return None


def _bars_from_payload(payload: dict | None, max_age: float) -> pd.DataFrame | None:
    if not payload:
        return None
    age = time.time() - float(payload.get("fetched_at", 0))
    if age > max_age:
        return None
    df = payload.get("df")
    if not isinstance(df, pd.DataFrame) or df.empty:
        return None
    return df.copy()


def get_cached_bars(symbol: str) -> pd.DataFrame | None:
    """Return cached bars if younger than CACHE_TTL_SEC."""
    return _bars_from_payload(_read_payload(symbol), CACHE_TTL_SEC)


def get_stale_cached_bars(symbol: str) -> pd.DataFrame | None:
    """Return last good cache up to STALE_MAX_SEC (used after HTTP 429)."""
    return _bars_from_payload(_read_payload(symbol), STALE_MAX_SEC)


def get_display_cached_bars(symbol: str) -> pd.DataFrame | None:
    """Return last good cache for dashboard when market closed or fetch empty."""
    return _bars_from_payload(_read_payload(symbol), DISPLAY_STALE_MAX_SEC)


def get_fallback_cached_bars(
    symbol: str,
    *,
    prefer_display: bool = True,
) -> pd.DataFrame | None:
    """Return best available cached bars without ambiguous DataFrame truth tests."""
    getters = (
        (get_display_cached_bars, get_stale_cached_bars)
        if prefer_display
        else (get_stale_cached_bars, get_display_cached_bars)
    )
    for getter in getters:
        df = getter(symbol)
        if df is not None and not df.empty:
            return df
    return None


def put_cached_bars(symbol: str, df: pd.DataFrame) -> None:
    """Write bars for other processes (atomic replace under lock)."""
    if df is None or df.empty:
        return

    path = _symbol_path(symbol)
    lock_path = path.with_suffix(".lock")
    tmp_path = path.with_suffix(".tmp")

    payload = {
        "fetched_at": time.time(),
        "fetched_utc": datetime.now(timezone.utc).isoformat(),
        "df": df,
    }

    try:
        with _interprocess_lock(lock_path):
            with open(tmp_path, "wb") as f:
                pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
            tmp_path.replace(path)
    except Exception as exc:
        logger.warning(f"shared_bar_cache: write failed for {symbol}: {exc}")
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def _throttle_global_fetch() -> None:
    """Space Schwab calls so 9 symbols do not hit the API in one burst."""
    global _last_global_fetch_mono
    now = time.monotonic()
    wait = SCHWAB_FETCH_MIN_GAP_SEC - (now - _last_global_fetch_mono)
    if wait > 0:
        time.sleep(wait)
    _last_global_fetch_mono = time.monotonic()


def load_bars_through_cache(
    symbol: str,
    fetch: Callable[[], pd.DataFrame],
) -> pd.DataFrame:
    """
    Fresh cache hit, or single cross-process fetch under per-symbol lock.
  """
    hit = get_cached_bars(symbol)
    if hit is not None:
        return hit

    with _interprocess_lock(_fetch_lock_path(symbol)):
        hit = get_cached_bars(symbol)
        if hit is not None:
            return hit
        _throttle_global_fetch()
        df = fetch()
        if df is not None and not df.empty:
            put_cached_bars(symbol, df)
            return df
        stale = get_fallback_cached_bars(symbol, prefer_display=False)
        if stale is not None and not stale.empty:
            logger.debug(
                "shared_bar_cache: %s fetch empty — using cached bars (last=%s)",
                symbol,
                stale.index[-1],
            )
            return stale
        return pd.DataFrame() if df is None else df


def log_429_once(symbol: str, status: int, detail: str) -> None:
    """Avoid console spam when Schwab throttles."""
    key = symbol.upper()
    if key in _429_logged:
        return
    _429_logged.add(key)
    logger.error(
        f"Schwab priceHistory HTTP {status} for {symbol} "
        f"(further 429s for this symbol suppressed): {detail[:200]}"
    )
