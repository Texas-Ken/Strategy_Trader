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

__version__ = "1.0.4"

logger = logging.getLogger("shared_bar_cache")

# Windows errno 36: "Resource deadlock avoided" when msvcrt.locking hits OneDrive/NFS paths.
_WIN_LOCK_EDEADLK = 36

CACHE_TTL_SEC = float(os.environ.get("SHARED_BAR_CACHE_TTL_SEC", "58"))
STALE_MAX_SEC = float(os.environ.get("SHARED_BAR_CACHE_STALE_SEC", "600"))
# Dashboard / off-hours: reuse last RTH bars up to 7 days (Schwab refresh cycle).
DISPLAY_STALE_MAX_SEC = float(os.environ.get("SHARED_BAR_DISPLAY_STALE_SEC", "604800"))
# Minimum gap between Schwab priceHistory calls (any symbol, any process).
SCHWAB_FETCH_MIN_GAP_SEC = float(os.environ.get("SCHWAB_FETCH_MIN_GAP_SEC", "0.28"))
_last_global_fetch_mono = 0.0


def _resolve_cache_dir() -> Path:
    custom = os.environ.get("SHARED_BAR_CACHE_DIR", "").strip()
    if custom:
        return Path(custom)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(TRADING_ROOT)
    return Path(base) / "StrategyTrader" / "shared_bars"


CACHE_DIR = _resolve_cache_dir()
_429_logged: set[str] = set()


def _symbol_path(symbol: str, *, interval: str = "5m") -> Path:
    sym = symbol.strip().upper()
    if interval == "1m":
        return CACHE_DIR / f"{sym}_1m.pkl"
    return CACHE_DIR / f"{sym}.pkl"


def _symbol_path_legacy(symbol: str) -> Path:
    return _symbol_path(symbol, interval="5m")


def _fetch_lock_path(symbol: str, *, interval: str = "5m") -> Path:
    sym = symbol.strip().upper()
    if interval == "1m":
        return CACHE_DIR / f"{sym}_1m.fetch.lock"
    return CACHE_DIR / f"{sym}.fetch.lock"


def _acquire_file_lock(lf) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
    else:
        import fcntl

        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)


def _release_file_lock(lf) -> None:
    if sys.platform == "win32":
        import msvcrt

        lf.seek(0)
        msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


@contextmanager
def _interprocess_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    last_exc: OSError | None = None
    for attempt in range(5):
        try:
            with open(lock_path, "a+b") as lf:
                _acquire_file_lock(lf)
                try:
                    yield
                finally:
                    try:
                        _release_file_lock(lf)
                    except OSError as exc:
                        logger.debug("shared_bar_cache: unlock %s: %s", lock_path.name, exc)
            return
        except OSError as exc:
            last_exc = exc
            if exc.errno == _WIN_LOCK_EDEADLK and attempt < 4:
                time.sleep(0.05 * (2**attempt))
                continue
            break
    logger.warning(
        "shared_bar_cache: lock unavailable for %s (%s) — proceeding without interprocess lock",
        lock_path.name,
        last_exc,
    )
    yield


def _read_payload(symbol: str, *, interval: str = "5m") -> dict | None:
    path = _symbol_path(symbol, interval=interval)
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


def get_cached_bars(symbol: str, *, interval: str = "5m") -> pd.DataFrame | None:
    """Return cached bars if younger than CACHE_TTL_SEC."""
    return _bars_from_payload(_read_payload(symbol, interval=interval), CACHE_TTL_SEC)


def get_cached_1m_bars(symbol: str) -> pd.DataFrame | None:
    return get_cached_bars(symbol, interval="1m")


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


def put_cached_bars(symbol: str, df: pd.DataFrame, *, interval: str = "5m") -> None:
    """Write bars for other processes (atomic replace under lock)."""
    if df is None or df.empty:
        return

    path = _symbol_path(symbol, interval=interval)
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
    *,
    interval: str = "5m",
) -> pd.DataFrame:
    """
    Fresh cache hit, or single cross-process fetch under per-symbol lock.
  """
    hit = get_cached_bars(symbol, interval=interval)
    if hit is not None:
        return hit

    with _interprocess_lock(_fetch_lock_path(symbol, interval=interval)):
        hit = get_cached_bars(symbol, interval=interval)
        if hit is not None:
            return hit
        _throttle_global_fetch()
        df = fetch()
        if df is not None and not df.empty:
            put_cached_bars(symbol, df, interval=interval)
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


def load_1m_bars_through_cache(
    symbol: str,
    fetch: Callable[[], pd.DataFrame],
) -> pd.DataFrame:
    return load_bars_through_cache(symbol, fetch, interval="1m")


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
