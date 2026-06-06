"""
Schwab live engine — long-only, Alpaca confidence sizing, PDT-safe defaults.

PDT posture (equity < $25k on margin):
  - Swing-only: never sell a lot opened same ET session (no day trades from engine).
  - Max entries per ET day (default 2).
  - Local round-trip ledger; block new entries when rolling 5-session day trades >= 3.

Orders require schwab_trading.execution_enabled or SCHWAB_EXECUTION_ENABLED=1.
Use dry_run=True until explicitly executing live.
"""

from __future__ import annotations

__version__ = "1.4.1"

import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger("schwab_trader_engine")

ET = ZoneInfo("America/New_York")

from trader_contract import MAX_ORDER_NOTIONAL_DOLLARS  # noqa: E402

# Alpaca hard order cap ($250 default); override via env if needed
MAX_ORDER_NOTIONAL = float(
    os.environ.get("SCHWAB_MAX_ORDER_NOTIONAL", str(MAX_ORDER_NOTIONAL_DOLLARS))
)
MAX_ENTRIES_PER_DAY = int(os.environ.get("SCHWAB_MAX_ENTRIES_PER_DAY", "2"))
MAX_OPEN_POSITIONS = int(os.environ.get("SCHWAB_MAX_OPEN_POSITIONS", "2"))
PDT_EQUITY_THRESHOLD = 25_000.0
PDT_MAX_DAY_TRADES_5D = 3  # block at 3 (Alpaca-style guard)
SWING_ONLY = os.environ.get("SCHWAB_SWING_ONLY", "1").strip().lower() not in ("0", "false", "no")
LOOP_SLEEP_SEC = int(os.environ.get("SCHWAB_TRADER_LOOP_SEC", "60"))
EOD_FLATTEN_MINUTES = int(os.environ.get("SCHWAB_EOD_FLATTEN_MINUTES", "10"))
EOD_ENTRY_LOCKOUT_MINUTES = int(os.environ.get("SCHWAB_EOD_ENTRY_LOCKOUT_MINUTES", "15"))
_eod_session_date: date | None = None
_eod_lockout = False
_eod_done = False
# Block a second BUY on the same symbol soon after any submit (covers fast cancel/reject).
ENTRY_ATTEMPT_COOLDOWN_SEC = int(os.environ.get("SCHWAB_ENTRY_ATTEMPT_COOLDOWN_SEC", "180"))

# Jun 8 ET: Individual Cash + flat book before engine trades (~$2,250 target).
FLAT_RULE_EFFECTIVE_ET = date(2026, 6, 8)
_FLAT_RULE_LABEL = FLAT_RULE_EFFECTIVE_ET.strftime("%a %b %d, %Y")

# Scan still runs; engine will not place BUY on these (comma-separated env override).
_entry_blocked_raw = os.environ.get("SCHWAB_ENTRY_BLOCKED", "").strip()
ENTRY_BLOCKED_SYMBOLS = frozenset(
    s.strip().upper() for s in _entry_blocked_raw.split(",") if s.strip()
)
TARGET_EQUITY_FROM_ET = date(2026, 6, 8)
TARGET_EQUITY = float(os.environ.get("SCHWAB_TARGET_EQUITY", "2250"))

from watchlist_config import (  # noqa: E402
    dashboard_symbols,
    is_tradeable,
    is_tradeable_schwab,
    symbol_weight,
    tradeable_set_schwab,
    watchlist_path,
)

SYMBOLS = dashboard_symbols()
_TRADEABLE_SYMBOLS = tradeable_set_schwab()

EMA_FAST = 20
EMA_SLOW = 50
RSI_PERIOD = 14

# Console scan lines (Alpaca-style quiet dedupe; pulse dots when lines suppressed)
QUIET_CONSOLE_LOG = os.environ.get("SCHWAB_QUIET_CONSOLE", "1").strip().lower() not in (
    "0", "false", "no",
)
_pulse_env = os.environ.get("SCHWAB_PULSE")
if _pulse_env is None:
    # Default: pulse ON when quiet dedupe is ON (shows liveness without HOLD spam)
    PULSE_MODE_ENABLED = QUIET_CONSOLE_LOG
else:
    PULSE_MODE_ENABLED = _pulse_env.strip().lower() in ("1", "true", "yes")
DASHBOARD_S3_BUCKET = os.environ.get("DASHBOARD_S3_BUCKET", "sweetstrategytrader.com").strip()
DASHBOARD_S3_KEY = os.environ.get("SCHWAB_DASHBOARD_S3_KEY", "schwab-live-data.json").strip()

_scan_log_state: dict[str, dict[str, Any]] = {}


@dataclass(frozen=True)
class EngineDecision:
    action: str  # enter | exit | skip | blocked
    symbol: str
    reason: str
    qty: int = 0
    limit_price: float | None = None
    notional: float = 0.0


def et_today() -> date:
    return datetime.now(ET).date()


def default_state_path(settings_dir: str | Path | None = None) -> Path:
    raw = settings_dir if settings_dir is not None else os.environ.get("TRADING_SETTINGS_DIR", ".")
    base = Path(str(raw).strip())
    return base / "schwab_trader_state.json"


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "lots": [], "entries": {}, "day_trades": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("lots", [])
            data.setdefault("entries", {})
            data.setdefault("day_trades", [])
            data.setdefault("broker_blocked", {})
            return data
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("state read failed (%s) — starting fresh", exc)
    return {"version": 1, "lots": [], "entries": {}, "day_trades": [], "broker_blocked": {}}


_FAILED_ENTRY_STATUSES = frozenset(
    {"REJECTED", "CANCELED", "CANCELLED", "EXPIRED", "REPLACED"}
)


def broker_blocked_map(state: dict[str, Any]) -> dict[str, Any]:
    raw = state.get("broker_blocked")
    return raw if isinstance(raw, dict) else {}


def broker_blocked_reason(state: dict[str, Any], symbol: str) -> str | None:
    row = broker_blocked_map(state).get((symbol or "").split()[0].upper())
    if isinstance(row, dict):
        reason = str(row.get("reason") or "").strip()
        return reason or "Schwab rejected entry"
    if row:
        return str(row)
    return None


def log_broker_symbol_blocked(symbol: str) -> None:
    sym = (symbol or "").split()[0].upper()
    logger.warning("-------------------")
    logger.warning("SYMBOL %s was blocked", sym)
    logger.warning("-------------------")


def record_broker_entry_block(
    state: dict[str, Any],
    symbol: str,
    reason: str,
    *,
    order_id: str | None = None,
) -> bool:
    """After one Schwab reject/cancel on entry, block further BUY attempts (persisted in state)."""
    sym = (symbol or "").split()[0].upper()
    blocks = state.setdefault("broker_blocked", {})
    if sym in blocks:
        return False
    blocks[sym] = {
        "reason": (reason or "Schwab rejected entry")[:240],
        "order_id": str(order_id or ""),
        "blocked_at": datetime.now(timezone.utc).isoformat(),
    }
    log_broker_symbol_blocked(sym)
    return True


def reconcile_broker_blocks_from_orders(
    state: dict[str, Any],
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
) -> None:
    """On startup, block symbols that already had a failed entry today (e.g. QTEX broker reject)."""
    from schwab_execution import get_orders

    today = et_today()
    from_dt = datetime.combine(today, datetime.min.time(), tzinfo=ET).astimezone(timezone.utc)
    try:
        orders = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("broker_block reconcile: get_orders failed: %s", exc)
        return
    if not isinstance(orders, list):
        return
    for order in orders:
        st = str(order.get("status") or "").upper()
        if st not in _FAILED_ENTRY_STATUSES:
            continue
        if "BUY" not in _order_instruction(order):
            continue
        sym = _order_base_symbol(order)
        if sym not in SYMBOLS:
            continue
        desc = str(order.get("statusDescription") or st)
        record_broker_entry_block(
            state, sym, desc, order_id=str(order.get("orderId") or "")
        )


def save_state(path: Path, state: dict[str, Any]) -> None:
    path = Path(str(path).strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def format_limit_price(price: float) -> str:
    p = float(price)
    if p >= 1:
        return f"{p:.2f}"
    return f"{p:.4f}".rstrip("0").rstrip(".")


def qty_for_notional(price: float, cap: float = MAX_ORDER_NOTIONAL) -> int:
    """Legacy helper — prefer schwab_sizing.qty_from_notional with confidence notional."""
    from schwab_sizing import qty_from_notional

    return qty_from_notional(price, cap)


def ensure_session_start_equity(state: dict[str, Any], equity: float) -> float:
    """Session-open equity for confidence daily-loss scoring."""
    today = et_today().isoformat()
    sess = state.setdefault("session", {})
    if sess.get("date_et") != today:
        sess["date_et"] = today
        sess["start_equity"] = round(float(equity), 2)
    return float(sess.get("start_equity") or equity)


def order_notional(qty: int, price: float) -> float:
    return round(qty * float(price), 2)


def build_equity_limit_order(symbol: str, side: str, qty: int, limit_price: float) -> dict[str, Any]:
    instruction = "BUY" if side.upper() in ("BUY", "LONG") else "SELL"
    return {
        "orderType": "LIMIT",
        "session": "NORMAL",
        "duration": "DAY",
        "orderStrategyType": "SINGLE",
        "price": format_limit_price(limit_price),
        "orderLegCollection": [
            {
                "instruction": instruction,
                "quantity": int(qty),
                "instrument": {"symbol": symbol.upper(), "assetType": "EQUITY"},
            }
        ],
    }


@dataclass(frozen=True)
class PositionWarning:
    symbol: str
    qty: int
    side: str
    market_value: float
    code: str
    message: str


def _parse_position_rows(sec: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in sec.get("positions") or []:
        inst = p.get("instrument") or {}
        sym = (inst.get("symbol") or inst.get("underlyingSymbol") or "").strip()
        if not sym:
            continue
        long_q = float(p.get("longQuantity") or 0)
        short_q = float(p.get("shortQuantity") or 0)
        qty = int(long_q) if long_q > 0 else int(short_q) if short_q > 0 else 0
        if qty <= 0:
            continue
        side = "long" if long_q > 0 else "short"
        avg = float(p.get("averagePrice") or p.get("taxLotAverageLongPrice") or 0)
        mkt = float(p.get("marketValue") or p.get("longMarketValue") or 0)
        if side == "short":
            mkt = abs(float(p.get("shortMarketValue") or mkt or 0))
        mkt = abs(mkt)
        current = round(mkt / qty, 4) if qty and mkt else avg
        rows.append(
            {
                "symbol": sym,
                "side": side,
                "qty": qty,
                "entry_price": round(avg, 4),
                "current_price": current,
                "market_value": round(mkt, 2),
            }
        )
    return rows


def is_engine_managed_symbol(symbol: str) -> bool:
    base = (symbol or "").split()[0].upper()
    return base in _TRADEABLE_SYMBOLS


def engine_may_order_symbol(
    symbol: str,
    *,
    position: dict[str, Any] | None = None,
) -> bool:
    """
    Hard gate before any Schwab order (entry, stop, exit, ratchet).

    False for off-watchlist symbols and positions above the hard order cap.
    """
    sym = (symbol or "").split()[0].upper()
    if not is_engine_managed_symbol(sym):
        return False
    if position is not None:
        qty = int(position.get("qty") or 0)
        if qty <= 0:
            return False
        mv = float(position.get("market_value") or 0)
        if mv <= 0:
            px = float(position.get("current_price") or position.get("entry_price") or 0)
            mv = order_notional(qty, px)
        if mv > MAX_ORDER_NOTIONAL + 0.01:
            return False
    return True


def order_payload_symbol(order: dict[str, Any]) -> str:
    leg = (order.get("orderLegCollection") or [{}])[0]
    inst = leg.get("instrument") or {}
    return str(inst.get("symbol", "")).split()[0].upper()


def assert_engine_may_order(symbol: str, *, position: dict[str, Any] | None = None) -> None:
    sym = (symbol or "").split()[0].upper()
    if engine_may_order_symbol(sym, position=position):
        return
    if not is_engine_managed_symbol(sym):
        reason = f"{sym} is not on the engine watchlist"
    elif position is not None:
        reason = f"{sym} exceeds ${MAX_ORDER_NOTIONAL:.0f} order cap"
    else:
        reason = f"{sym} is outside engine scope"
    logger.error("REFUSING Schwab order: %s", reason)
    raise RuntimeError(reason)


def is_entry_blocked(symbol: str, state: dict[str, Any] | None = None) -> bool:
    sym = (symbol or "").split()[0].upper()
    if sym in ENTRY_BLOCKED_SYMBOLS:
        return True
    if state is not None and sym in broker_blocked_map(state):
        return True
    return False


def entry_block_outcome(state: dict[str, Any], symbol: str) -> str:
    sym = (symbol or "").split()[0].upper()
    if sym in ENTRY_BLOCKED_SYMBOLS:
        return "BLOCKED_SYMBOL"
    if sym in broker_blocked_map(state):
        return "BLOCKED_BROKER"
    return "HOLD"


def flat_rule_active(today: date | None = None) -> bool:
    return (today or et_today()) >= FLAT_RULE_EFFECTIVE_ET


def _position_issue_reasons(
    symbol: str,
    *,
    market_value: float,
    state: dict[str, Any],
) -> list[str]:
    sym = (symbol or "").split()[0].upper()
    watch = set(SYMBOLS)
    reasons: list[str] = []
    if sym not in watch:
        reasons.append("not on engine watchlist")
    if market_value > MAX_ORDER_NOTIONAL + 0.01:
        reasons.append(f"market value ${market_value:,.2f} exceeds ${MAX_ORDER_NOTIONAL:.0f} order cap")
    if not lot_for_symbol(state, sym):
        reasons.append("not opened by this engine (legacy/manual)")
    return reasons


def flat_rule_block_reason(
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    today: date | None = None,
) -> str | None:
    """From Jun 8 ET: block engine until no legacy/over-cap positions remain."""
    if not flat_rule_active(today):
        return None
    for p in positions:
        sym = str(p.get("symbol") or "").split()[0].upper()
        qty = int(p.get("qty") or 0)
        if qty <= 0:
            continue
        mv = float(p.get("market_value") or 0)
        if mv <= 0:
            px = float(p.get("current_price") or p.get("entry_price") or 0)
            mv = order_notional(qty, px)
        reasons = _position_issue_reasons(sym, market_value=mv, state=state)
        if reasons:
            return (
                f"flat_rule: {sym} still held (~${mv:,.2f}) — "
                f"{'; '.join(reasons)}. Close in Schwab before engine trades."
            )
    return None


def audit_unmanaged_positions(
    positions: list[dict[str, Any]],
    state: dict[str, Any],
) -> list[PositionWarning]:
    """Positions the engine must not trade (watchlist / over-cap / legacy)."""
    warnings: list[PositionWarning] = []
    today = et_today()
    for p in positions:
        sym = str(p.get("symbol") or "").split()[0].upper()
        qty = int(p.get("qty") or 0)
        side = str(p.get("side") or "long")
        mv = float(p.get("market_value") or 0)
        if mv <= 0 and qty > 0:
            px = float(p.get("current_price") or p.get("entry_price") or 0)
            mv = order_notional(qty, px)
        reasons = _position_issue_reasons(sym, market_value=mv, state=state)
        if not reasons:
            continue
        code = "not_on_watchlist" if sym not in SYMBOLS else "exceeds_cap" if mv > MAX_ORDER_NOTIONAL + 0.01 else "unmanaged"
        if flat_rule_active(today):
            suffix = "FLAT RULE active — engine blocked until this position is closed in Schwab."
        elif sym in SYMBOLS and reasons == ["not opened by this engine (legacy/manual)"]:
            if not is_tradeable(sym):
                suffix = (
                    "Watchlist weight 0 — engine will NOT place stops, buys, ratchet, or SELL exits "
                    "(manual position only)."
                )
            else:
                suffix = (
                    "Watchlist fill — engine will place 2% stop and exit on SELL signal "
                    "(not counted as engine-opened entry)."
                )
        else:
            suffix = "Engine will NOT buy, sell, or flatten."
        msg = f"{sym} {side} {qty} (~${mv:,.2f}) — {'; '.join(reasons)}. {suffix}"
        warnings.append(PositionWarning(sym, qty, side, mv, code, msg))
    return warnings


def format_warning_banner(phase: str, warnings: list[PositionWarning]) -> str:
    if not warnings:
        return ""
    if flat_rule_active():
        title = f"=== {phase} — FLAT RULE (engine blocked) ==="
        footer = (
            f"  Close legacy positions in Schwab. Target equity from {_FLAT_RULE_LABEL}: "
            f"~${TARGET_EQUITY:,.0f}."
        )
    else:
        title = f"=== {phase} WARNING — unmanaged positions ==="
        footer = (
            f"  Flat rule starts {_FLAT_RULE_LABEL} ET "
            f"(target equity ~${TARGET_EQUITY:,.0f})."
        )
    lines = [title]
    for w in warnings:
        lines.append(f"  • {w.message}")
    lines.append(footer)
    return "\n".join(lines)


def fetch_account_context(settings: dict[str, Any], state_path: Path | None = None) -> dict[str, Any]:
    from schwab_execution import build_trading_client, fetch_securities_account, resolve_account_hash

    if state_path is None:
        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
    state = load_state(state_path)
    trade_client = build_trading_client(settings)
    account_hash = resolve_account_hash(trade_client, settings)
    sec = fetch_securities_account(trade_client, account_hash)
    positions = _parse_position_rows(sec)
    reconcile_state_with_positions(state, positions)
    reconcile_broker_blocks_from_orders(state, trade_client, settings, account_hash)
    save_state(state_path, state)
    warnings = audit_unmanaged_positions(positions, state)
    return {
        "sec": sec,
        "positions": positions,
        "warnings": warnings,
        "equity": account_equity(sec),
        "account_type": sec.get("type") or "",
        "flat_rule_active": flat_rule_active(),
        "flat_rule_effective_et": FLAT_RULE_EFFECTIVE_ET.isoformat(),
        "target_equity": TARGET_EQUITY,
        "state": state,
        "state_path": state_path,
    }


def account_equity(sec: dict[str, Any]) -> float:
    bal = sec.get("currentBalances") or {}
    return float(bal.get("equity") or bal.get("liquidationValue") or 0)


def is_day_trader_flagged(sec: dict[str, Any]) -> bool:
    return bool(sec.get("isDayTrader"))


def entries_today_count(state: dict[str, Any], today: date | None = None) -> int:
    """Count filled engine lots today (not raw submit counter)."""
    today = today or et_today()
    key = today.isoformat()
    lots = state.get("lots") or []
    n_lots = sum(1 for lot in lots if str(lot.get("entry_date_et")) == key)
    if n_lots:
        return n_lots
    entries = state.get("entries") or {}
    if isinstance(entries, dict):
        return int(entries.get(key, 0) or 0)
    return 0


_TERMINAL_ORDER_STATUSES = frozenset(
    {"FILLED", "CANCELED", "REJECTED", "EXPIRED", "REPLACED"}
)


def _symbols_from_order(order: dict[str, Any]) -> set[str]:
    """Symbols on order legs and OCO/child strategies (parent may have blank symbol)."""
    out: set[str] = set()
    for leg in order.get("orderLegCollection") or []:
        inst = leg.get("instrument") or {}
        raw = str(inst.get("symbol") or "").strip()
        if raw:
            out.add(raw.split()[0].upper())
    for child in order.get("childOrderStrategies") or []:
        out.update(_symbols_from_order(child))
    return out


def _order_base_symbol(order: dict[str, Any]) -> str:
    syms = _symbols_from_order(order)
    return next(iter(syms), "")


def _order_matches_symbol(order: dict[str, Any], symbol: str) -> bool:
    sym = str(symbol).upper()
    return sym in _symbols_from_order(order)


def _order_instruction(order: dict[str, Any]) -> str:
    leg = (order.get("orderLegCollection") or [{}])[0]
    return str(leg.get("instruction", "")).upper()


def is_open_order_status(status: str | None) -> bool:
    s = str(status or "").upper()
    return bool(s) and s not in _TERMINAL_ORDER_STATUSES


def working_order_symbols(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
) -> set[str]:
    """Symbols with any non-terminal Schwab order (prevents duplicate entry/exit)."""
    from schwab_execution import get_orders

    from_dt = datetime.now(timezone.utc) - timedelta(days=1)
    try:
        orders = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("working order check failed: %s", exc)
        return set()
    if not isinstance(orders, list):
        return set()
    out: set[str] = set()
    for order in orders:
        if not is_open_order_status(order.get("status")):
            continue
        sym = _order_base_symbol(order)
        if sym:
            out.add(sym)
    return out


def working_buy_symbols(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
) -> set[str]:
    """Symbols with a non-terminal Schwab BUY order."""
    from schwab_execution import get_orders

    from_dt = datetime.now(timezone.utc) - timedelta(days=1)
    try:
        orders = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("working order check failed: %s", exc)
        return set()
    if not isinstance(orders, list):
        return set()
    out: set[str] = set()
    for order in orders:
        if not is_open_order_status(order.get("status")):
            continue
        if "BUY" not in _order_instruction(order):
            continue
        sym = _order_base_symbol(order)
        if sym:
            out.add(sym)
    return out


def fetch_order_status(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    order_id: str,
    *,
    retries: int = 4,
    delay_sec: float = 0.75,
) -> str | None:
    from schwab_execution import get_order_by_id, get_orders

    oid = str(order_id)
    for attempt in range(max(1, retries)):
        try:
            row = get_order_by_id(trade_client, settings, account_hash, oid)
            if row and row.get("status"):
                return str(row.get("status"))
        except Exception as exc:
            logger.debug("get_order %s attempt %d: %s", oid, attempt + 1, exc)
        from_dt = datetime.now(timezone.utc) - timedelta(days=1)
        try:
            orders = get_orders(
                trade_client, settings, account_hash, from_entered_datetime=from_dt
            )
        except Exception as exc:
            logger.warning("order status lookup failed for %s: %s", oid, exc)
            return None
        if isinstance(orders, list):
            for order in orders:
                if str(order.get("orderId")) == oid:
                    return str(order.get("status") or "")
        if attempt + 1 < retries:
            time.sleep(delay_sec)
    return None


def adopt_broker_lot(
    state: dict[str, Any],
    symbol: str,
    qty: int,
    entry_price: float,
    entry_date_et: date | None = None,
) -> bool:
    """Create engine lot from live broker position (does not increment entries/day)."""
    symbol = str(symbol).upper()
    if lot_for_symbol(state, symbol):
        return False
    key = (entry_date_et or et_today()).isoformat()
    state.setdefault("lots", []).append(
        {
            "symbol": symbol,
            "qty": qty,
            "entry_price": round(entry_price, 4),
            "entry_date_et": key,
            "entry_ts": datetime.now(timezone.utc).isoformat(),
            "source": "broker_adopt",
        }
    )
    logger.info(
        "Adopted broker lot %s x%d @ %.4f (%s) — exit tracking enabled",
        symbol,
        qty,
        entry_price,
        key,
    )
    return True


def can_sell_for_exit(
    lot: dict[str, Any] | None,
    exit_notional: float,
) -> tuple[bool, str]:
    if not SWING_ONLY:
        return True, ""
    allow_same_day = os.environ.get("SCHWAB_ALLOW_SAME_DAY_EXIT", "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )
    if allow_same_day:
        return True, ""
    if not lot:
        return True, ""
    if can_sell_lot(lot):
        return True, ""
    return False, "swing_same_day"


def eod_flatten_enabled() -> bool:
    return os.environ.get("SCHWAB_EOD_FLATTEN", "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )


def eod_entry_lockout_active() -> bool:
    return _eod_lockout


def _reset_eod_session_if_new_day() -> None:
    global _eod_session_date, _eod_lockout, _eod_done
    today = et_today()
    if _eod_session_date != today:
        _eod_session_date = today
        _eod_lockout = False
        _eod_done = False


def eod_flatten_candidates(
    positions: list[dict[str, Any]],
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    """Engine-managed longs within order cap (excludes overnight holds)."""
    out: list[dict[str, Any]] = []
    for p in positions:
        if p.get("side") != "long":
            continue
        sym = str(p.get("symbol", "")).split()[0].upper()
        if not engine_may_order_symbol(sym, position=p):
            continue
        if is_prior_session_lot(state, sym):
            logger.info("EOD flatten skip %s — prior-session overnight hold", sym)
            continue
        out.append(p)
    return out


def maybe_arm_eod_lockout(secs_to_close: float | None) -> None:
    global _eod_lockout
    if secs_to_close is None:
        return
    if secs_to_close <= EOD_ENTRY_LOCKOUT_MINUTES * 60:
        _eod_lockout = True


def run_eod_flatten_if_due(
    *,
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    state_path: Path,
    dry_run: bool,
) -> dict[str, Any] | None:
    """
    Once per session at T-SCHWAB_EOD_FLATTEN_MINUTES: cancel working orders and
    market-sell engine-managed longs (watchlist, within order cap).
    """
    global _eod_lockout, _eod_done

    if not eod_flatten_enabled():
        return None

    _reset_eod_session_if_new_day()

    from schwab_data import is_us_equity_rth, seconds_to_rth_close

    if not is_us_equity_rth():
        return None

    secs = seconds_to_rth_close()
    maybe_arm_eod_lockout(secs)

    if secs is None or secs > EOD_FLATTEN_MINUTES * 60 or _eod_done:
        return None

    _eod_lockout = True
    targets = eod_flatten_candidates(positions, state)
    logger.info("=" * 55)
    logger.info(
        "EOD FLATTEN: T-%dmin — %d engine position(s) to close (legacy/over-cap skipped)",
        EOD_FLATTEN_MINUTES,
        len(targets),
    )

    from schwab_order_builders import build_equity_market_order

    n_cancel = cancel_all_working_orders(
        trade_client, settings, account_hash, dry_run=dry_run,
    )
    n_close = 0
    today = et_today()

    for pos in targets:
        sym = str(pos.get("symbol", "")).split()[0].upper()
        qty = int(pos.get("qty") or 0)
        if qty <= 0:
            continue
        if dry_run:
            logger.info("DRY-RUN EOD FLATTEN SELL %s x%d @ MKT", sym, qty)
            n_close += 1
            continue
        from schwab_execution import place_order

        order = build_equity_market_order(sym, "SELL", qty)
        submit = place_order(trade_client, settings, account_hash, order, dry_run=False)
        logger.info("EOD FLATTEN SELL %s x%d @ MKT order_id=%s", sym, qty, submit.order_id)
        lot = lot_for_symbol(state, sym)
        entry_d = (lot or {}).get("entry_date_et", "")
        record_exit(state, sym, qty, str(entry_d), today)
        n_close += 1

    save_state(state_path, state)
    _eod_done = True
    logger.info(
        "EOD FLATTEN: complete — %d cancel(s), %d close(s) submitted",
        n_cancel,
        n_close,
    )
    logger.info("=" * 55)

    return {
        "note": "eod_flatten",
        "eod_flatten": True,
        "cancels": n_cancel,
        "closes": n_close,
        "symbols": [p["symbol"] for p in targets],
        "dry_run": dry_run,
        "market_open": True,
        "equity": 0.0,
        "positions": positions,
    }


def publish_schwab_live_feed(*, quiet: bool = False) -> None:
    """Refresh schwab-live-data.json locally and on S3 (each trader cycle)."""
    if os.environ.get("SCHWAB_DASHBOARD_PUBLISH", "1").strip().lower() in (
        "0",
        "false",
        "no",
    ):
        return
    try:
        import json
        import sys
        from pathlib import Path

        scripts = Path(__file__).resolve().parent / "Scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        from schwab_live_dashboard_publish import LOCAL_OUT, build_payload, upload_s3

        payload = build_payload()
        LOCAL_OUT.parent.mkdir(parents=True, exist_ok=True)
        LOCAL_OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        upload_s3(payload, quiet=quiet)
        if quiet:
            logger.debug(
                "Dashboard published (quiet): s3://%s/%s (%d positions)",
                DASHBOARD_S3_BUCKET,
                DASHBOARD_S3_KEY,
                len(payload.get("positions") or []),
            )
        else:
            logger.info(
                "Dashboard published: s3://%s/%s (%d positions)",
                DASHBOARD_S3_BUCKET,
                DASHBOARD_S3_KEY,
                len(payload.get("positions") or []),
            )
    except Exception as exc:
        logger.warning("Dashboard publish failed: %s", exc)


def _fetch_recent_open_orders(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
) -> list[dict[str, Any]]:
    from schwab_execution import get_orders

    from_dt = datetime.now(timezone.utc) - timedelta(days=2)
    try:
        raw = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("fetch open orders failed: %s", exc)
        return []
    return raw if isinstance(raw, list) else []


def cancel_all_working_orders(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    *,
    dry_run: bool = False,
    days_back: int = 30,
) -> int:
    """Cancel every open Schwab order (Alpaca cancel_all_orders parity for EOD)."""
    from schwab_execution import cancel_order, get_orders

    from_dt = datetime.now(timezone.utc) - timedelta(days=days_back)
    try:
        orders = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("cancel_all_working failed: %s", exc)
        return 0
    if not isinstance(orders, list):
        return 0
    n = 0
    for order in orders:
        if not is_open_order_status(order.get("status")):
            continue
        oid = str(order.get("orderId") or "")
        if not oid:
            continue
        sym = _order_base_symbol(order) or "?"
        if dry_run:
            logger.info("DRY-RUN cancel order %s on %s", oid, sym)
            n += 1
            continue
        try:
            cancel_order(trade_client, settings, account_hash, oid, dry_run=False)
            logger.info("EOD cancel order %s on %s", oid, sym)
            n += 1
        except Exception as exc:
            logger.warning("cancel order %s failed: %s", oid, exc)
    return n


def cancel_working_orders_for_symbol(
    trade_client: Any,
    settings: dict[str, Any],
    account_hash: str,
    symbol: str,
    *,
    dry_run: bool = False,
) -> int:
    """Cancel open Schwab orders on symbol before signal exit (avoid duplicate sells)."""
    from schwab_execution import cancel_order, get_orders

    sym = str(symbol).upper()
    from_dt = datetime.now(timezone.utc) - timedelta(days=30)
    try:
        orders = get_orders(
            trade_client, settings, account_hash, from_entered_datetime=from_dt
        )
    except Exception as exc:
        logger.warning("cancel_working %s failed: %s", sym, exc)
        return 0
    if not isinstance(orders, list):
        return 0
    n = 0
    for order in orders:
        if not _order_matches_symbol(order, sym):
            continue
        if not is_open_order_status(order.get("status")):
            continue
        oid = str(order.get("orderId") or "")
        if not oid:
            continue
        if dry_run:
            logger.info("DRY-RUN cancel order %s on %s", oid, sym)
            n += 1
            continue
        try:
            cancel_order(trade_client, settings, account_hash, oid, dry_run=False)
            logger.info("Canceled working order %s on %s", oid, sym)
            n += 1
        except Exception as exc:
            logger.warning("Cancel %s failed: %s", oid, exc)
    return n


def reconcile_state_with_positions(
    state: dict[str, Any],
    positions: list[dict[str, Any]],
) -> None:
    """Remove phantom lots (no broker qty) and sync today's entry count."""
    held_engine: dict[str, int] = {}
    for p in positions:
        sym = str(p.get("symbol", "")).split()[0].upper()
        if is_engine_managed_symbol(sym) and p.get("side") == "long":
            held_engine[sym] = int(p.get("qty") or 0)
    today_key = et_today().isoformat()
    kept: list[dict[str, Any]] = []
    for lot in state.get("lots") or []:
        sym = str(lot.get("symbol", "")).upper()
        if sym not in SYMBOLS:
            continue
        if held_engine.get(sym, 0) > 0:
            kept.append(lot)
    state["lots"] = kept
    state.setdefault("entries", {})[today_key] = sum(
        1 for lot in kept if str(lot.get("entry_date_et")) == today_key
    )
    pos_by_sym = {
        str(p.get("symbol", "")).split()[0].upper(): p
        for p in positions
        if p.get("side") == "long"
    }
    for sym, qty in held_engine.items():
        if qty > 0:
            _clear_entry_attempt(state, sym)
            if not lot_for_symbol(state, sym):
                row = pos_by_sym.get(sym) or {}
                px = float(row.get("entry_price") or row.get("current_price") or 0)
                if px > 0:
                    adopt_broker_lot(state, sym, qty, px)


def _clear_entry_attempt(state: dict[str, Any], symbol: str) -> None:
    attempts = state.get("entry_attempts")
    if isinstance(attempts, dict):
        attempts.pop(str(symbol).upper(), None)


def record_entry_attempt(state: dict[str, Any], symbol: str) -> None:
    state.setdefault("entry_attempts", {})[str(symbol).upper()] = datetime.now(
        timezone.utc
    ).isoformat()


def entry_attempt_cooldown_active(state: dict[str, Any], symbol: str) -> bool:
    raw = (state.get("entry_attempts") or {}).get(str(symbol).upper())
    if not raw:
        return False
    try:
        ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return False
    age = (datetime.now(timezone.utc) - ts).total_seconds()
    return age < ENTRY_ATTEMPT_COOLDOWN_SEC


def record_entry(
    state: dict[str, Any],
    symbol: str,
    qty: int,
    price: float,
    today: date | None = None,
    *,
    stop_loss: float | None = None,
    take_profit: float | None = None,
) -> None:
    today = today or et_today()
    key = today.isoformat()
    entries = state.setdefault("entries", {})
    entries[key] = int(entries.get(key, 0) or 0) + 1
    lots = state.setdefault("lots", [])
    row: dict[str, Any] = {
        "symbol": symbol,
        "qty": qty,
        "entry_price": round(price, 4),
        "entry_date_et": key,
        "entry_ts": datetime.now(timezone.utc).isoformat(),
    }
    if stop_loss is not None:
        row["stop_loss"] = round(stop_loss, 4)
    if take_profit is not None:
        row["take_profit"] = round(take_profit, 4)
    lots.append(row)


def record_exit(state: dict[str, Any], symbol: str, qty: int, entry_date_et: str, today: date | None = None) -> None:
    today = today or et_today()
    if entry_date_et == today.isoformat():
        day_trades = state.setdefault("day_trades", [])
        day_trades.append({"date_et": today.isoformat(), "symbol": symbol, "qty": qty})
    lots = state.get("lots") or []
    state["lots"] = [lot for lot in lots if not (lot.get("symbol") == symbol and lot.get("qty") == qty)]


def rolling_day_trades(state: dict[str, Any], today: date | None = None) -> int:
    today = today or et_today()
    cutoff = today - timedelta(days=7)
    count = 0
    for row in state.get("day_trades") or []:
        try:
            d = date.fromisoformat(str(row.get("date_et", "")))
        except ValueError:
            continue
        if d >= cutoff:
            count += 1
    return count


def pdt_entry_blocked_reason(sec: dict[str, Any], state: dict[str, Any]) -> str | None:
    eq = account_equity(sec)
    if eq >= PDT_EQUITY_THRESHOLD:
        return None
    if is_day_trader_flagged(sec):
        return "pdt_flagged"
    if rolling_day_trades(state) >= PDT_MAX_DAY_TRADES_5D:
        return "daytrade_limit_5d"
    if entries_today_count(state) >= MAX_ENTRIES_PER_DAY:
        return "max_entries_today"
    return None


def lot_for_symbol(state: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    for lot in reversed(state.get("lots") or []):
        if lot.get("symbol") == symbol:
            return lot
    return None


def is_prior_session_lot(state: dict[str, Any], symbol: str, today: date | None = None) -> bool:
    """True when engine lot was opened on a prior ET session (overnight hold)."""
    lot = lot_for_symbol(state, str(symbol).upper())
    if not lot:
        return False
    today = today or et_today()
    entry_d = str(lot.get("entry_date_et") or "")
    return bool(entry_d) and entry_d < today.isoformat()


def _no_auto_stop_symbols() -> frozenset[str]:
    raw = os.environ.get("SCHWAB_NO_AUTO_STOP_SYMBOLS", "").strip()
    return frozenset(s.strip().upper() for s in raw.split(",") if s.strip())


def skip_automated_stop_reason(
    state: dict[str, Any],
    symbol: str,
    orders: list[dict[str, Any]],
) -> str | None:
    """
    When set, engine must not place/replace protective stops (broker bracket or manual).
    """
    from schwab_order_utils import has_working_entry_bracket, has_working_exit_protection

    sym = str(symbol).split()[0].upper()
    if sym in _no_auto_stop_symbols():
        return "SCHWAB_NO_AUTO_STOP_SYMBOLS"
    if not is_tradeable_schwab(sym):
        return "schwab_scan_only"
    if is_prior_session_lot(state, sym):
        return "prior-session overnight hold"
    if has_working_entry_bracket(orders, sym):
        return "working entry bracket (DAY OCO)"
    if has_working_exit_protection(orders, sym):
        return "working protective stop"
    return None


def can_sell_lot(lot: dict[str, Any], today: date | None = None) -> bool:
    if not SWING_ONLY:
        return True
    today = today or et_today()
    return str(lot.get("entry_date_et", "")) != today.isoformat()


def should_log_scan_line(
    symbol: str,
    bar_ts: str,
    signal: str,
    outcome: str,
    position: float,
    ema_fast_val: float | None,
    ema_slow_val: float | None,
    rsi_val: float | None,
) -> bool:
    """Return True when a console scan line should be printed (mirrors Alpaca quiet/pulse)."""
    if QUIET_CONSOLE_LOG:
        oc = (outcome or "").upper()
        quiet_key = (str(bar_ts), signal, oc)
        prev = _scan_log_state.get(symbol)
        first_scan = prev is None
        if prev and prev.get("quiet_key") == quiet_key:
            return False
        _scan_log_state[symbol] = {"quiet_key": quiet_key}
        if float(position or 0) != 0:
            return True
        if signal != "HOLD":
            return True
        if oc == "HOLD" or oc.startswith("SKIPPED"):
            return first_scan
        return True

    if not PULSE_MODE_ENABLED:
        prev = _scan_log_state.get(symbol)
        current = {
            "bar_ts": str(bar_ts),
            "signal": signal,
            "outcome": outcome,
            "position": float(position or 0),
        }
        _scan_log_state[symbol] = current
        if prev is None:
            return True
        return (
            prev["bar_ts"] != current["bar_ts"]
            or prev["signal"] != current["signal"]
            or prev["outcome"] != current["outcome"]
            or prev["position"] != current["position"]
        )

    prev = _scan_log_state.get(symbol)
    current = {
        "bar_ts": str(bar_ts),
        "signal": signal,
        "outcome": outcome,
        "position": float(position or 0),
        "ema_fast": ema_fast_val,
        "ema_slow": ema_slow_val,
        "rsi": rsi_val,
    }
    _scan_log_state[symbol] = current
    if prev is None:
        return True
    if prev["bar_ts"] != current["bar_ts"]:
        return True
    if prev["signal"] != current["signal"] or prev["outcome"] != current["outcome"]:
        return True
    if prev["position"] != current["position"]:
        return True
    return False


STRATEGY_TRADER_BANNER = [
    " #### ##### ####   ###  ##### #####  ### #   #    ##### ####  ###  #### ##### #### ",
    "#      #   #   # #   #   #   #     #    #   #      #   #   # #   # #   # #     #   #",
    " ###   #   ####  #####   #   ####  # ##  # #       #   ####  ##### #   # ####  #### ",
    "    #  #   #  #  #   #   #   #     #  #   #        #   #  #  #   # #   # #     #  # ",
    "####   #   #   # #   #   #   #####  ###   #        #   #   # #   # ####  ##### #   #",
]
PULSE_BANNER_INTERVAL_SEC = int(os.environ.get("SCHWAB_PULSE_INTERVAL_SEC", "120"))


_pulse_banner_index = 0
_pulse_last_banner_mono = 0.0


def pulse_heartbeat(*, force: bool = False) -> None:
    """Every 2 min (default): one STRATEGY TRADER banner line; 2 blank lines after full set."""
    global _pulse_banner_index, _pulse_last_banner_mono
    if not PULSE_MODE_ENABLED:
        return
    import sys

    now = time.monotonic()
    if (
        not force
        and _pulse_last_banner_mono
        and (now - _pulse_last_banner_mono) < PULSE_BANNER_INTERVAL_SEC
    ):
        return
    _pulse_last_banner_mono = now
    n = len(STRATEGY_TRADER_BANNER)
    line = STRATEGY_TRADER_BANNER[_pulse_banner_index % n]
    _pulse_banner_index += 1
    sys.stderr.write(f"{line}\n")
    if n > 0 and _pulse_banner_index % n == 0:
        sys.stderr.write("\n\n")
    sys.stderr.flush()


def _open_engine_long_count(positions: list[dict[str, Any]]) -> int:
    return sum(
        1 for p in positions
        if p.get("side") == "long" and is_engine_managed_symbol(str(p.get("symbol", "")))
    )


def resolve_scan_outcome(
    symbol: str,
    sig_row: dict[str, Any],
    *,
    held: dict[str, dict[str, Any]],
    state: dict[str, Any],
    sec: dict[str, Any],
    flat_block: str | None,
    pdt_block: str | None,
    decision: EngineDecision | None,
    dry_run: bool,
    open_engine_longs: int,
    working_buy_symbols: set[str] | None = None,
) -> str:
    """Per-symbol status for one engine cycle (Alpaca outcome vocabulary)."""
    sig = str(sig_row.get("signal") or "NO_DATA")
    pos = held.get(symbol)
    qty = int(pos.get("qty") or 0) if pos and pos.get("side") == "long" else 0
    px = float(sig_row.get("price") or (pos or {}).get("current_price") or 0)

    if flat_block:
        return "BLOCKED_FLAT_RULE"
    if sig == "NO_DATA":
        return "NO_DATA"
    if sig_row.get("error"):
        return "NO_DATA"

    if qty > 0 and px > 0 and order_notional(qty, px) > MAX_ORDER_NOTIONAL + 0.01:
        if sig == "SELL":
            return "SKIPPED_OVER_CAP"
        return "HELD_OVER_CAP"

    if decision:
        if decision.action == "blocked":
            if pdt_block and sig == "BUY":
                return f"BLOCKED_{pdt_block.upper()}"
            if decision.reason and flat_block is None:
                return "BLOCKED"
        if decision.action == "enter" and decision.symbol == symbol:
            return "DRY_RUN_ENTER" if dry_run else "ENTER_SUBMITTED"
        if decision.action == "exit" and decision.symbol == symbol:
            return "DRY_RUN_EXIT" if dry_run else "EXIT_SUBMITTED"
        if decision.action == "skip" and sig == "BUY":
            return "BLOCKED_MAX_POS"

    from schwab_alpaca_entry import resolve_alpaca_style_outcome

    styled = resolve_alpaca_style_outcome(sig_row, sig=sig)
    if styled:
        return styled

    if sig == "BUY":
        if not is_tradeable(symbol):
            return "BLOCKED_WEIGHT_ZERO"
        if not is_tradeable_schwab(symbol):
            return "BLOCKED_BROKER_TRADE"
        if is_entry_blocked(symbol, state):
            return entry_block_outcome(state, symbol)
        if symbol in held:
            return "SKIPPED_HELD"
        if working_buy_symbols and symbol in working_buy_symbols:
            return "SKIPPED_WORKING_ORDER"
        if entry_attempt_cooldown_active(state, symbol):
            return "SKIPPED_ENTRY_COOLDOWN"
        if pdt_block:
            return f"BLOCKED_{pdt_block.upper()}"
        if open_engine_longs >= MAX_OPEN_POSITIONS:
            return "BLOCKED_MAX_POS"
        if px > 0 and float(sig_row.get("entry_notional") or 0) <= 0:
            return "BLOCKED_CAP"
        return "HOLD"

    if sig == "SELL":
        if qty == 0:
            return "SKIPPED_FLAT"
        lot = lot_for_symbol(state, symbol)
        ok, swing_reason = can_sell_for_exit(lot, order_notional(qty, px) if px > 0 else 0)
        if not ok and swing_reason == "swing_same_day":
            return "SKIPPED_SWING"
        if qty > 0:
            return "HOLD"
        return "SKIPPED_FLAT"

    if sig == "PRIMED":
        return "PRIMED"
    return "HOLD"


def log_cycle_scan_lines(
    signals: dict[str, Any],
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    sec: dict[str, Any],
    *,
    decision: EngineDecision | None,
    dry_run: bool,
    market_open: bool,
    working_buy_symbols: set[str] | None = None,
) -> dict[str, str]:
    """Emit per-symbol scan lines when market is open (RTH). Returns symbol -> outcome."""
    if not market_open:
        return {}

    held = {p["symbol"]: p for p in positions}
    flat_block = flat_rule_block_reason(positions, state)
    pdt_block = pdt_entry_blocked_reason(sec, state)
    open_engine_longs = _open_engine_long_count(positions)
    outcomes: dict[str, str] = {}

    for sym in SYMBOLS:
        row = signals.get(sym) or {}
        outcome = resolve_scan_outcome(
            sym,
            row,
            held=held,
            state=state,
            sec=sec,
            flat_block=flat_block,
            pdt_block=pdt_block,
            decision=decision,
            dry_run=dry_run,
            open_engine_longs=open_engine_longs,
            working_buy_symbols=working_buy_symbols,
        )
        outcomes[sym] = outcome
        sig = str(row.get("signal") or "NO_DATA")
        ef = row.get("ema_fast")
        es = row.get("ema_slow")
        ri = row.get("rsi")
        pos_qty = float((held.get(sym) or {}).get("qty") or row.get("position") or 0)
        bar_ts = row.get("bar_ts") or ""

        if ef is None or es is None or ri is None:
            if should_log_scan_line(sym, bar_ts, sig, outcome, pos_qty, None, None, None):
                logger.info("  %s | NO_DATA | outcome=%s | position=%.0f shares", sym, outcome, pos_qty)
            else:
                pulse_heartbeat()
            continue

        ef_val = float(ef)
        es_val = float(es)
        ri_val = float(ri)
        if should_log_scan_line(sym, bar_ts, sig, outcome, pos_qty, ef_val, es_val, ri_val):
            logger.info(
                "  %s | EMA%d=%.4f EMA%d=%.4f RSI=%.1f | signal=%s | outcome=%s | "
                "position=%.0f shares | bar=%s",
                sym,
                EMA_FAST,
                ef_val,
                EMA_SLOW,
                es_val,
                ri_val,
                sig,
                outcome,
                pos_qty,
                bar_ts,
            )
        else:
            pulse_heartbeat()

    return outcomes


def log_startup_status(
    ctx: dict[str, Any],
    *,
    dry_run: bool,
    loop: bool,
    sleep_sec: int,
) -> None:
    """Full startup banner + account snapshot (no duplicate config_loader lines)."""
    import config_loader
    import schwab_data
    import schwab_execution

    mode = "DRY-RUN" if dry_run else "LIVE"
    pulse = "ON" if PULSE_MODE_ENABLED else "OFF"
    quiet = "ON" if QUIET_CONSOLE_LOG else "OFF"
    logger.info("=" * 55)
    logger.info("Strategy Trader - Schwab live engine [%s]", mode)
    logger.info("  Module versions      :")
    logger.info("    schwab_trader_engine : v%s", __version__)
    logger.info("    schwab_data            : v%s", schwab_data.__version__)
    logger.info("    schwab_execution       : v%s", schwab_execution.__version__)
    logger.info("    config_loader          : v%s", config_loader.__version__)
    logger.info("  Watchlist file       : %s", watchlist_path())
    logger.info("  Symbols (12 scan)    : %s", SYMBOLS)
    scan_only = sorted(s for s in SYMBOLS if s not in _TRADEABLE_SYMBOLS)
    logger.info("  Schwab tradeable     : %s", sorted(_TRADEABLE_SYMBOLS))
    if scan_only:
        logger.info("  Schwab scan-only     : %s", scan_only)
    from schwab_sizing import MAX_TOTAL_EXPOSURE_PCT

    logger.info("  Entry sizing         : Alpaca confidence tiers on equity")
    logger.info("  Max exposure         : %.0f%% of equity", MAX_TOTAL_EXPOSURE_PCT * 100)
    logger.info("  Max order notional   : $%.0f (hard cap)", MAX_ORDER_NOTIONAL)
    logger.info("  Max entries / day    : %d", MAX_ENTRIES_PER_DAY)
    logger.info("  Max engine positions : %d", MAX_OPEN_POSITIONS)
    logger.info("  Swing-only (PDT)     : %s", "ON" if SWING_ONLY else "OFF")
    same_day_exit = os.environ.get("SCHWAB_ALLOW_SAME_DAY_EXIT", "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )
    logger.info(
        "  Same-day exit (POC)  : %s (set SCHWAB_ALLOW_SAME_DAY_EXIT=0 to block)",
        "ON" if same_day_exit else "OFF",
    )
    logger.info("  PDT equity threshold : $%.0f (block entries below)", PDT_EQUITY_THRESHOLD)
    logger.info("  5-session day trades : block at %d", PDT_MAX_DAY_TRADES_5D)
    logger.info("  EMA periods          : %d/%d", EMA_FAST, EMA_SLOW)
    logger.info("  RSI period           : %d (profile window per symbol)", RSI_PERIOD)
    logger.info(
        "  Entry signal         : trend BUY EMA%d>EMA%d, profile RSI, close>EMA%d",
        EMA_FAST,
        EMA_SLOW,
        EMA_FAST,
    )
    from schwab_alpaca_entry import ENTRY_ZONE_ENABLED, SR_LEVELS_ENABLED
    import entry_zone
    import sr_levels

    logger.info(
        "  Value-zone gate      : %s — per-symbol zone_mode (ENTRY_ZONE_ENABLED)",
        "ON" if ENTRY_ZONE_ENABLED else "OFF",
    )
    if ENTRY_ZONE_ENABLED:
        logger.info(
            "    zone band          : default ±%.1f%%",
            entry_zone.ZONE_PCT * 100,
        )
    logger.info(
        "  S/R entry gate       : %s — upper-zone lid room (SR_LEVELS_ENABLED)",
        "ON" if SR_LEVELS_ENABLED else "OFF",
    )
    if SR_LEVELS_ENABLED:
        logger.info(
            "    S/R buffer         : min $%.2f",
            sr_levels.SR_BUFFER_MIN,
        )
    logger.info(
        "  Exit signal          : bearish EMA cross (SELL), Alpaca parity, <= $%.0f",
        MAX_ORDER_NOTIONAL,
    )
    logger.info(
        "  Entry execution      : MARKET + TRIGGER/OCO (2%% stop, 2R TP) — Alpaca bracket parity"
    )
    logger.info(
        "  Profit ratchet       : arm >= $%.2f unrealized, tighten STOP (poll each cycle)",
        1.0,
    )
    floor_on = os.environ.get("SCHWAB_PROFIT_FLOOR", "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )
    logger.info(
        "  $1 profit floor      : %s — lock stop at +$1; exit if winner slips below $1",
        "ON" if floor_on else "OFF",
    )
    logger.info(
        "  EOD flatten          : %s — T-%d min same-day engine longs (overnight skipped)",
        "ON" if eod_flatten_enabled() else "OFF",
        EOD_FLATTEN_MINUTES,
    )
    logger.info(
        "  Overnight hold       : prior-session lots — no auto stops/ratchet/SELL/EOD flatten"
    )
    logger.info(
        "  EOD entry lockout    : T-%d min (no new BUY)",
        EOD_ENTRY_LOCKOUT_MINUTES,
    )
    logger.info("  Dashboard publish    : each cycle -> %s", DASHBOARD_S3_KEY)
    logger.info("  Long entries         : ENABLED (watchlist only)")
    if ENTRY_BLOCKED_SYMBOLS:
        logger.info("  Entry blocked        : %s", ", ".join(sorted(ENTRY_BLOCKED_SYMBOLS)))
    bb = broker_blocked_map(ctx.get("state") or {})
    if bb:
        logger.info(
            "  Broker-blocked       : %s",
            ", ".join(sorted(bb.keys())),
        )
    logger.info("  Short entries        : DISABLED (long-only)")
    logger.info("  Order execution      : Schwab API")
    logger.info("  Loop                 : %s - sleep %ds", "ON" if loop else "one shot", sleep_sec)
    logger.info("  Console quiet dedupe : %s", quiet)
    logger.info(
        "  Pulse mode           : %s — banner line every %ds",
        pulse,
        PULSE_BANNER_INTERVAL_SEC,
    )
    logger.info("  Flat rule            : %s ET (target equity ~$%.0f)", _FLAT_RULE_LABEL, TARGET_EQUITY)
    logger.info("  Dashboard S3         : s3://%s/%s", DASHBOARD_S3_BUCKET, DASHBOARD_S3_KEY)
    logger.info("  Settings dir         : %s", os.environ.get("TRADING_SETTINGS_DIR", ""))
    logger.info(
        "  Account              : %s | equity $%.2f | %d open position(s)",
        ctx.get("account_type") or "?",
        float(ctx.get("equity") or 0),
        len(ctx.get("positions") or []),
    )
    logger.info("=" * 55)


def log_startup_config(*, dry_run: bool, loop: bool, sleep_sec: int) -> None:
    log_startup_status({}, dry_run=dry_run, loop=loop, sleep_sec=sleep_sec)


def evaluate_cycle(
    *,
    signals: dict[str, Any],
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    sec: dict[str, Any],
    working_buy_symbols: set[str] | None = None,
    working_order_symbols: set[str] | None = None,
) -> EngineDecision | None:
    """Return one action for this cycle (enter or exit), or None if nothing to do."""
    flat_block = flat_rule_block_reason(positions, state)
    if flat_block:
        logger.warning("%s", flat_block)
        return EngineDecision("blocked", "", flat_block)

    pdt_block = pdt_entry_blocked_reason(sec, state)
    held = {p["symbol"]: p for p in positions}

    working_any = working_order_symbols or set()
    if working_any:
        logger.info("Working order(s) — skip duplicate: %s", ", ".join(sorted(working_any)))

    # Exits: bearish EMA crossover (SELL signal), Alpaca parity
    for sym in SYMBOLS:
        sig = (signals.get(sym) or {}).get("signal")
        pos = held.get(sym)
        if not pos or pos.get("side") != "long":
            continue
        if not is_tradeable(sym):
            if sig == "SELL":
                logger.info("%s SELL ignored — watchlist weight 0 (manual only)", sym)
            continue
        qty = int(pos.get("qty") or 0)
        px = float((signals.get(sym) or {}).get("price") or pos.get("current_price") or 0)
        exit_notional = order_notional(qty, px)
        if is_prior_session_lot(state, sym):
            if sig == "SELL":
                logger.info(
                    "%s SELL ignored — prior-session overnight hold (broker bracket only)",
                    sym,
                )
            continue
        lot = lot_for_symbol(state, sym)
        can_exit, block_reason = can_sell_for_exit(lot, exit_notional)
        if not can_exit:
            if sig == "SELL":
                logger.info(
                    "%s SELL blocked (%s) — qty=%d RSI=%s",
                    sym,
                    block_reason,
                    qty,
                    (signals.get(sym) or {}).get("rsi"),
                )
            continue
        if sym in working_any:
            if sig == "SELL":
                logger.info("%s SELL — working order already open", sym)
            continue
        if sig == "SELL":
            if qty > 0 and px > 0:
                return EngineDecision(
                    "exit",
                    sym,
                    "bearish EMA cross (SELL signal)",
                    qty,
                    px,
                    exit_notional,
                )

    unmanaged = [p["symbol"] for p in positions if not is_engine_managed_symbol(p.get("symbol", ""))]
    if unmanaged:
        logger.info("Unmanaged held (no engine action): %s", ", ".join(sorted(set(unmanaged))))

    if eod_entry_lockout_active():
        logger.info(
            "EOD entry lockout (T-%d min) — no new entries",
            EOD_ENTRY_LOCKOUT_MINUTES,
        )
        return EngineDecision("skip", "", f"eod_entry_lockout T-{EOD_ENTRY_LOCKOUT_MINUTES}")

    if pdt_block:
        logger.info("PDT/entry guard: %s", pdt_block)
        return EngineDecision("blocked", "", pdt_block)

    open_engine_longs = sum(
        1 for p in positions
        if p.get("side") == "long" and is_engine_managed_symbol(str(p.get("symbol", "")))
    )
    if open_engine_longs >= MAX_OPEN_POSITIONS:
        return EngineDecision("skip", "", f"max_engine_positions ({MAX_OPEN_POSITIONS})")

    working = working_buy_symbols or set()
    if working:
        logger.info("Working BUY order(s) — skip new entry: %s", ", ".join(sorted(working)))
    cooldown_syms = [
        sym for sym in SYMBOLS if entry_attempt_cooldown_active(state, sym)
    ]
    if cooldown_syms:
        logger.info(
            "Entry cooldown (%ds) — skip: %s",
            ENTRY_ATTEMPT_COOLDOWN_SEC,
            ", ".join(sorted(cooldown_syms)),
        )

    from schwab_alpaca_entry import entry_signal_allowed

    for sym in SYMBOLS:
        s = signals.get(sym) or {}
        if not entry_signal_allowed(s):
            continue
        if not is_tradeable_schwab(sym):
            continue
        if is_entry_blocked(sym, state):
            continue
        if sym in held:
            continue
        if sym in working:
            continue
        if entry_attempt_cooldown_active(state, sym):
            continue
        px = float(s.get("price") or 0)
        notional = float(s.get("entry_notional") or 0)
        if notional <= 0:
            continue
        from schwab_sizing import qty_from_notional

        qty = qty_from_notional(px, notional)
        if qty < 1:
            continue
        return EngineDecision(
            "enter",
            sym,
            f"BUY signal conf={((s.get('confidence') or {}).get('confidence'))}",
            qty,
            px,
            order_notional(qty, px),
        )

    return None


def _scan_signals_fn():
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parent / "Scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from schwab_live_dashboard_publish import _scan_signals

    return _scan_signals


def run_once(
    settings: dict[str, Any],
    *,
    dry_run: bool = True,
    state_path: Path | None = None,
    force_log_scans: bool = False,
) -> dict[str, Any]:
    from config_loader import load_settings  # noqa: F401 — caller may pass settings
    from schwab_data import build_schwab_client, is_us_equity_rth
    from schwab_execution import (
        build_trading_client,
        fetch_securities_account,
        place_order,
        resolve_account_hash,
    )

    _scan_signals = _scan_signals_fn()

    if state_path is None:
        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))

    state = load_state(state_path)
    trade_client = build_trading_client(settings)
    data_client = trade_client
    try:
        data_cfg = (settings.get("schwab") or {}).get("token_path") or ""
        trade_cfg = (settings.get("schwab_trading") or settings.get("schwab") or {}).get("token_path") or ""
        if os.path.normcase(os.path.abspath(str(data_cfg))) != os.path.normcase(
            os.path.abspath(str(trade_cfg))
        ):
            data_client = build_schwab_client(settings)
    except (TypeError, ValueError):
        data_client = build_schwab_client(settings)
    account_hash = resolve_account_hash(trade_client, settings)

    sec = fetch_securities_account(trade_client, account_hash)
    positions = _parse_position_rows(sec)
    reconcile_state_with_positions(state, positions)
    reconcile_broker_blocks_from_orders(state, trade_client, settings, account_hash)
    save_state(state_path, state)
    warnings = audit_unmanaged_positions(positions, state)

    eod_out = run_eod_flatten_if_due(
        trade_client=trade_client,
        settings=settings,
        account_hash=account_hash,
        positions=positions,
        state=state,
        state_path=state_path,
        dry_run=dry_run,
    )
    if eod_out is not None:
        eod_out["equity"] = account_equity(sec)
        eod_out["warnings"] = [
            {"symbol": w.symbol, "code": w.code, "message": w.message} for w in warnings
        ]
        publish_schwab_live_feed()
        return eod_out

    held_map = {p["symbol"]: p for p in positions}
    equity = account_equity(sec)
    starting_equity = ensure_session_start_equity(state, equity)
    save_state(state_path, state)
    signals = _scan_signals(
        data_client,
        held_map,
        equity=equity,
        starting_equity=starting_equity,
        positions=positions,
    )

    market_open = is_us_equity_rth()
    working_buys = working_buy_symbols(trade_client, settings, account_hash)
    working_all = working_order_symbols(trade_client, settings, account_hash)
    from schwab_ratchet import (
        ensure_initial_protective_stops,
        evaluate_profit_floor_exits,
        manage_long_ratchets,
    )

    open_orders = _fetch_recent_open_orders(trade_client, settings, account_hash)

    ensure_initial_protective_stops(
        trade_client=trade_client,
        settings=settings,
        account_hash=account_hash,
        positions=positions,
        state=state,
        dry_run=dry_run,
        orders=open_orders,
    )
    manage_long_ratchets(
        trade_client=trade_client,
        settings=settings,
        account_hash=account_hash,
        positions=positions,
        state=state,
        dry_run=dry_run,
        orders=open_orders,
    )
    save_state(state_path, state)

    decision: EngineDecision | None = None
    for sym, qty, px, reason in evaluate_profit_floor_exits(
        positions, state, open_orders=open_orders
    ):
        notional = order_notional(qty, px)
        decision = EngineDecision("exit", sym, reason, qty, px, notional)
        logger.info("%s — market exit (%s)", sym, reason)
        break
    save_state(state_path, state)

    if decision is None:
        decision = evaluate_cycle(
        signals=signals,
        positions=positions,
        state=state,
        sec=sec,
        working_buy_symbols=working_buys,
        working_order_symbols=working_all,
        )

    scan_outcomes = log_cycle_scan_lines(
        signals,
        positions,
        state,
        sec,
        decision=decision,
        dry_run=dry_run,
        market_open=market_open or force_log_scans,
        working_buy_symbols=working_buys,
    )

    result: dict[str, Any] = {
        "market_open": market_open,
        "equity": account_equity(sec),
        "account_type": sec.get("type") or "",
        "positions": positions,
        "warnings": [{"symbol": w.symbol, "code": w.code, "message": w.message} for w in warnings],
        "flat_rule_active": flat_rule_active(),
        "flat_rule_block": flat_rule_block_reason(positions, state),
        "target_equity": TARGET_EQUITY,
        "scan_outcomes": scan_outcomes,
        "decision": None,
        "dry_run": dry_run,
    }

    if decision is None:
        result["note"] = "no_action"
        buys = sum(1 for s in signals.values() if s.get("signal") == "BUY")
        sells = sum(1 for s in signals.values() if s.get("signal") == "SELL")
        logger.info(
            "Cycle complete - no order | equity $%.2f | BUY=%d SELL=%d",
            result["equity"],
            buys,
            sells,
        )
        publish_schwab_live_feed()
        return result

    result["decision"] = {
        "action": decision.action,
        "symbol": decision.symbol,
        "reason": decision.reason,
        "qty": decision.qty,
        "limit_price": decision.limit_price,
        "notional": decision.notional,
    }

    if decision.action in ("skip", "blocked"):
        logger.info("Cycle complete — %s: %s", decision.action, decision.reason)
        publish_schwab_live_feed()
        return result

    side = "BUY" if decision.action == "enter" else "SELL"
    px = float(decision.limit_price or 0)
    if decision.action == "enter":
        from strategy_signals import long_bracket_prices
        from schwab_order_builders import build_long_entry_trigger_oco

        stop_loss, take_profit = long_bracket_prices(px)
        order = build_long_entry_trigger_oco(
            decision.symbol,
            decision.qty,
            px,
            stop_loss,
            take_profit,
            use_market_entry=True,
        )
        result["stop_loss"] = stop_loss
        result["take_profit"] = take_profit
    elif decision.action == "exit":
        from schwab_order_builders import build_equity_market_order

        if not dry_run:
            cancel_working_orders_for_symbol(
                trade_client,
                settings,
                account_hash,
                decision.symbol,
                dry_run=False,
            )
        order = build_equity_market_order(decision.symbol, "SELL", decision.qty)
    else:
        order = build_equity_limit_order(decision.symbol, side, decision.qty, px)
    result["order_payload"] = order

    if dry_run:
        if decision.action == "enter":
            logger.info(
                "DRY-RUN BUY %s x%d MARKET+bracket SL=$%.2f TP=$%.2f (~$%.2f) — %s",
                decision.symbol,
                decision.qty,
                result.get("stop_loss"),
                result.get("take_profit"),
                decision.notional,
                decision.reason,
            )
        else:
            logger.info(
                "DRY-RUN %s %s x%d (~$%.2f) — %s",
                side,
                decision.symbol,
                decision.qty,
                decision.notional,
                decision.reason,
            )
        save_state(state_path, state)
        publish_schwab_live_feed()
        return result

    if decision.action == "enter":
        record_entry_attempt(state, decision.symbol)
        save_state(state_path, state)

    submit = place_order(trade_client, settings, account_hash, order, dry_run=False)
    price_note = order.get("price") or "MKT"
    logger.info(
        "LIVE %s %s x%d @ %s (~$%.2f) order_id=%s",
        side,
        decision.symbol,
        decision.qty,
        price_note,
        decision.notional,
        submit.order_id,
    )
    result["order_id"] = submit.order_id
    today = et_today()
    if decision.action == "enter":
        status = fetch_order_status(
            trade_client, settings, account_hash, str(submit.order_id)
        )
        st = (status or "").upper()
        result["order_status"] = st
        if st == "FILLED":
            sl = result.get("stop_loss")
            tp = result.get("take_profit")
            record_entry(
                state,
                decision.symbol,
                decision.qty,
                float(decision.limit_price),
                today,
                stop_loss=float(sl) if sl is not None else None,
                take_profit=float(tp) if tp is not None else None,
            )
            logger.info("Entry recorded — order %s FILLED", submit.order_id)
            _clear_entry_attempt(state, decision.symbol)
        elif is_open_order_status(st):
            logger.info(
                "Order %s %s — entry not recorded until FILLED",
                submit.order_id,
                st or "UNKNOWN",
            )
        else:
            from schwab_execution import get_order_by_id

            row = get_order_by_id(
                trade_client, settings, account_hash, str(submit.order_id)
            )
            desc = str((row or {}).get("statusDescription") or "")
            if st in _FAILED_ENTRY_STATUSES:
                record_broker_entry_block(
                    state,
                    decision.symbol,
                    desc or st,
                    order_id=str(submit.order_id),
                )
            logger.info(
                "Order %s %s — entry not recorded",
                submit.order_id,
                st or "UNKNOWN",
            )
    elif decision.action == "exit":
        status = fetch_order_status(
            trade_client, settings, account_hash, str(submit.order_id)
        )
        st = (status or "").upper()
        result["order_status"] = st
        lot = lot_for_symbol(state, decision.symbol)
        entry_d = (lot or {}).get("entry_date_et", "")
        if st == "FILLED":
            record_exit(state, decision.symbol, decision.qty, str(entry_d), today)
            logger.info("Exit recorded — order %s FILLED", submit.order_id)
        elif is_open_order_status(st):
            logger.info(
                "Order %s %s — exit not recorded until FILLED",
                submit.order_id,
                st or "UNKNOWN",
            )
        else:
            logger.info(
                "Order %s %s — exit not recorded",
                submit.order_id,
                st or "UNKNOWN",
            )
    save_state(state_path, state)
    publish_schwab_live_feed()
    return result
