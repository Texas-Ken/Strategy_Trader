"""
Shared 12-slot symbol watchlist (Schwab + Alpaca live alignment).

Config: Config/symbols_watchlist.json (override path: SYMBOLS_WATCHLIST_PATH).

Optional per-symbol profile (merged over profile_defaults):
  pattern    — value_zone | trend_only (skip zone gate)
  zone_mode  — prior_close | vwap | fixed
  zone_pct   — prior-close / vwap half-width (e.g. 0.015 = ±1.5%)
  zone_lo/hi — fixed band (zone_mode=fixed only)
  vwap_pct   — session VWAP band (zone_mode=vwap)
  rsi_lo/hi  — trend BUY RSI window
  tags       — scan labels

Optional per-symbol trade (scan always runs; orders gated per broker):
  trade.schwab — false = Schwab scan-only (dashboard badge, no engine orders)
  trade.alpaca — false = Alpaca scan-only
  Schwab rejects in Config/schwab_rejected_symbols.json also disable Schwab trade.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "Config" / "symbols_watchlist.json"
_CACHE: list["SymbolEntry"] | None = None
_DEFAULT_PROFILE: SymbolProfile | None = None
_ACTIVITY_INCLUDE: frozenset[str] | None = None

VALID_PATTERNS = frozenset({"value_zone", "trend_only"})
VALID_ZONE_MODES = frozenset({"prior_close", "vwap", "fixed"})


@dataclass(frozen=True)
class SymbolProfile:
    pattern: str = "value_zone"
    zone_mode: str = "prior_close"
    zone_pct: float = 0.015
    zone_lo: float | None = None
    zone_hi: float | None = None
    vwap_pct: float = 0.005
    rsi_lo: float = 50.0
    rsi_hi: float = 70.0
    tags: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        out: dict = {
            "pattern": self.pattern,
            "zone_mode": self.zone_mode,
            "zone_pct": self.zone_pct,
            "rsi_lo": self.rsi_lo,
            "rsi_hi": self.rsi_hi,
            "tags": list(self.tags),
        }
        if self.zone_lo is not None:
            out["zone_lo"] = self.zone_lo
        if self.zone_hi is not None:
            out["zone_hi"] = self.zone_hi
        if self.zone_mode == "vwap":
            out["vwap_pct"] = self.vwap_pct
        return out


@dataclass(frozen=True)
class SymbolEntry:
    symbol: str
    weight: int
    label: str = ""
    profile: SymbolProfile = field(default_factory=SymbolProfile)
    trade_schwab: bool = True
    trade_alpaca: bool = True
    schwab_block_reason: str | None = None


def watchlist_path() -> Path:
    raw = os.environ.get("SYMBOLS_WATCHLIST_PATH", "").strip()
    return Path(raw) if raw else DEFAULT_PATH


def _coerce_trade_flag(raw: object, default: bool) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in ("0", "false", "no", "off"):
        return False
    if text in ("1", "true", "yes", "on"):
        return True
    return default


def _schwab_rejection_reasons() -> dict[str, str]:
    path = DEFAULT_PATH.parent / "schwab_rejected_symbols.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("rejected") or {}
        return {str(k).upper(): str(v) for k, v in raw.items()}
    except (OSError, json.JSONDecodeError):
        return {}


def _coerce_profile(raw: dict | None, defaults: SymbolProfile) -> SymbolProfile:
    row = raw or {}
    pattern = str(row.get("pattern") or defaults.pattern).strip().lower()
    if pattern not in VALID_PATTERNS:
        raise ValueError(f"profile pattern {pattern!r} invalid; use {sorted(VALID_PATTERNS)}")
    zone_mode = str(row.get("zone_mode") or defaults.zone_mode or "prior_close").strip().lower()
    if zone_mode not in VALID_ZONE_MODES:
        raise ValueError(f"zone_mode {zone_mode!r} invalid; use {sorted(VALID_ZONE_MODES)}")
    zone_pct = float(row.get("zone_pct", defaults.zone_pct))
    vwap_pct = float(row.get("vwap_pct", defaults.vwap_pct))
    rsi_lo = float(row.get("rsi_lo", defaults.rsi_lo))
    rsi_hi = float(row.get("rsi_hi", defaults.rsi_hi))
    if not 0.005 <= zone_pct <= 0.05:
        raise ValueError(f"zone_pct {zone_pct} out of range 0.005-0.05")
    if not 0.002 <= vwap_pct <= 0.03:
        raise ValueError(f"vwap_pct {vwap_pct} out of range 0.002-0.03")
    if not 35.0 <= rsi_lo < rsi_hi <= 85.0:
        raise ValueError(f"RSI window {rsi_lo}-{rsi_hi} invalid")
    zlo = row.get("zone_lo", defaults.zone_lo)
    zhi = row.get("zone_hi", defaults.zone_hi)
    zone_lo = round(float(zlo), 4) if zlo is not None else None
    zone_hi = round(float(zhi), 4) if zhi is not None else None
    if zone_mode == "fixed":
        if zone_lo is None or zone_hi is None or zone_lo >= zone_hi:
            raise ValueError(f"fixed zone requires zone_lo < zone_hi")
    tags_raw = row.get("tags") or []
    tags = tuple(str(t).strip() for t in tags_raw if str(t).strip())
    return SymbolProfile(
        pattern=pattern,
        zone_mode=zone_mode,
        zone_pct=zone_pct,
        zone_lo=zone_lo,
        zone_hi=zone_hi,
        vwap_pct=vwap_pct,
        rsi_lo=rsi_lo,
        rsi_hi=rsi_hi,
        tags=tags,
    )


def default_profile() -> SymbolProfile:
    if _DEFAULT_PROFILE is not None:
        return _DEFAULT_PROFILE
    return SymbolProfile()


def load_watchlist(*, reload: bool = False) -> list[SymbolEntry]:
    global _CACHE, _DEFAULT_PROFILE, _ACTIVITY_INCLUDE
    if _CACHE is not None and not reload:
        return _CACHE

    path = watchlist_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    slots = int(data.get("slots") or 12)
    rows = data.get("symbols") or []
    if len(rows) != slots:
        raise ValueError(f"watchlist {path}: expected {slots} symbols, got {len(rows)}")

    _DEFAULT_PROFILE = _coerce_profile(data.get("profile_defaults"), SymbolProfile())
    extra = data.get("activity_include") or []
    _ACTIVITY_INCLUDE = frozenset(
        str(s).strip().upper() for s in extra if str(s).strip()
    )

    entries: list[SymbolEntry] = []
    seen: set[str] = set()
    for row in rows:
        sym = str(row.get("symbol", "")).strip().upper()
        if not sym or sym in seen:
            raise ValueError(f"watchlist {path}: invalid or duplicate symbol {sym!r}")
        seen.add(sym)
        w = int(row.get("weight", 0))
        if w < 0 or w > 5:
            raise ValueError(f"watchlist {path}: {sym} weight {w} out of range 0-5")
        base_trade = w > 0
        trade_raw = row.get("trade") or {}
        trade_schwab = _coerce_trade_flag(trade_raw.get("schwab"), base_trade)
        trade_alpaca = _coerce_trade_flag(trade_raw.get("alpaca"), base_trade)
        schwab_reason = None
        if not trade_schwab:
            schwab_reason = str(trade_raw.get("schwab_reason") or "Disabled in watchlist")[:240]
        entries.append(
            SymbolEntry(
                symbol=sym,
                weight=w,
                label=str(row.get("label") or sym).strip(),
                profile=_coerce_profile(row.get("profile"), _DEFAULT_PROFILE),
                trade_schwab=trade_schwab,
                trade_alpaca=trade_alpaca,
                schwab_block_reason=schwab_reason,
            )
        )

    rejected = _schwab_rejection_reasons()
    if rejected:
        merged: list[SymbolEntry] = []
        for entry in entries:
            reason = rejected.get(entry.symbol)
            if reason and entry.trade_schwab:
                merged.append(
                    SymbolEntry(
                        symbol=entry.symbol,
                        weight=entry.weight,
                        label=entry.label,
                        profile=entry.profile,
                        trade_schwab=False,
                        trade_alpaca=entry.trade_alpaca,
                        schwab_block_reason=reason[:240],
                    )
                )
            elif reason and not entry.trade_schwab:
                block_reason = entry.schwab_block_reason or reason[:240]
                merged.append(
                    SymbolEntry(
                        symbol=entry.symbol,
                        weight=entry.weight,
                        label=entry.label,
                        profile=entry.profile,
                        trade_schwab=False,
                        trade_alpaca=entry.trade_alpaca,
                        schwab_block_reason=block_reason,
                    )
                )
            else:
                merged.append(entry)
        entries = merged

    _CACHE = entries
    return entries


def dashboard_symbols() -> list[str]:
    return [e.symbol for e in load_watchlist()]


def tradeable_symbols() -> list[str]:
    return [e.symbol for e in load_watchlist() if e.weight > 0]


def tradeable_symbols_schwab() -> list[str]:
    return [e.symbol for e in load_watchlist() if e.weight > 0 and e.trade_schwab]


def tradeable_symbols_alpaca() -> list[str]:
    return [e.symbol for e in load_watchlist() if e.weight > 0 and e.trade_alpaca]


def tradeable_set() -> frozenset[str]:
    return frozenset(tradeable_symbols())


def tradeable_set_schwab() -> frozenset[str]:
    return frozenset(tradeable_symbols_schwab())


def tradeable_set_alpaca() -> frozenset[str]:
    return frozenset(tradeable_symbols_alpaca())


def symbol_weight(symbol: str) -> int:
    sym = str(symbol).split()[0].upper()
    for e in load_watchlist():
        if e.symbol == sym:
            return e.weight
    return 0


def symbol_profile(symbol: str) -> SymbolProfile:
    raw = str(symbol or "").strip()
    if not raw:
        return default_profile()
    sym = raw.split()[0].upper()
    for e in load_watchlist():
        if e.symbol == sym:
            return e.profile
    return default_profile()


def is_tradeable(symbol: str) -> bool:
    return symbol_weight(symbol) > 0


def is_tradeable_schwab(symbol: str) -> bool:
    sym = str(symbol or "").split()[0].upper()
    for e in load_watchlist():
        if e.symbol == sym:
            return e.weight > 0 and e.trade_schwab
    return False


def is_tradeable_alpaca(symbol: str) -> bool:
    sym = str(symbol or "").split()[0].upper()
    for e in load_watchlist():
        if e.symbol == sym:
            return e.weight > 0 and e.trade_alpaca
    return False


def broker_trade_matrix() -> dict[str, dict[str, object]]:
    """Per-symbol broker trade flags for dashboard feeds."""
    out: dict[str, dict[str, object]] = {}
    for e in load_watchlist():
        out[e.symbol] = {
            "schwab": bool(e.weight > 0 and e.trade_schwab),
            "alpaca": bool(e.weight > 0 and e.trade_alpaca),
            "schwab_reason": e.schwab_block_reason,
            "scan_only_schwab": bool(e.weight > 0 and not e.trade_schwab),
            "scan_only_alpaca": bool(e.weight > 0 and not e.trade_alpaca),
        }
    return out


def symbol_labels() -> dict[str, str]:
    return {e.symbol: e.label or e.symbol for e in load_watchlist()}


def weights_by_symbol() -> dict[str, int]:
    return {e.symbol: e.weight for e in load_watchlist()}


def profiles_by_symbol() -> dict[str, SymbolProfile]:
    return {e.symbol: e.profile for e in load_watchlist()}


def activity_include_symbols() -> frozenset[str]:
    load_watchlist()
    return _ACTIVITY_INCLUDE or frozenset()


def activity_pl_symbols() -> frozenset[str]:
    return frozenset(dashboard_symbols()) | activity_include_symbols()
