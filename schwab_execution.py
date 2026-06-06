"""
===============================================================
Program: Strategy Trader — Schwab Execution Module (stubbed)
Version: 1.0.0
Date:    2026-05-18
Author:  Ken + Cursor Agent
Description:
    Trader API order endpoints (stubbed behind a feature flag).

    Schwab REST paths (Retail Trader API Production):
        POST   /trader/v1/accounts/{accountHash}/orders
        PUT    /trader/v1/accounts/{accountHash}/orders/{orderId}
        DELETE /trader/v1/accounts/{accountHash}/orders/{orderId}
        GET    /trader/v1/accounts/{accountHash}/orders

    Linked-account hash resolution:
        GET /trader/v1/accounts/accountNumbers
        (schwab-py: get_account_numbers — maps accountNumber → hashValue)

    OAuth2 + refresh tokens reuse schwab_data.build_schwab_client() with an
    optional separate settings["schwab_trading"] block (separate app/token).

    Execution is OFF unless settings["schwab_trading"]["execution_enabled"]
    is true or env SCHWAB_EXECUTION_ENABLED=1.

Changelog:
    1.0.3 - preview_order + preview_entry_reject_messages for weekend entry preflight.
    1.0.2 - Hard refuse place/replace on legacy (BKU) and off-watchlist symbols.
    1.0.1 - get_order_by_id for fill polling.
    1.0.0 - Initial stub: place/replace/cancel/get_orders + account hash cache.
===============================================================
"""

from __future__ import annotations

__version__ = "1.0.3"

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from schwab_data import build_schwab_client, check_token_age

try:
    from config_loader import get_schwab_trading_config, is_schwab_execution_enabled
except ImportError:
    get_schwab_trading_config = None  # type: ignore
    is_schwab_execution_enabled = None  # type: ignore

logger = logging.getLogger("schwab_execution")

# Schwab Trader API path templates (for logging / tests)
PATH_PLACE_ORDER = "/trader/v1/accounts/{account_hash}/orders"
PATH_REPLACE_ORDER = "/trader/v1/accounts/{account_hash}/orders/{order_id}"
PATH_CANCEL_ORDER = "/trader/v1/accounts/{account_hash}/orders/{order_id}"
PATH_GET_ORDERS = "/trader/v1/accounts/{account_hash}/orders"
PATH_LINKED_ACCOUNTS = "/trader/v1/accounts/accountNumbers"


class ExecutionDisabledError(RuntimeError):
    """Raised when order endpoints are called while execution is disabled."""


@dataclass(frozen=True)
class OrderSubmitResult:
    order_id: str
    status_code: int
    location: str | None
    raw: Any


def _trading_settings_view(settings: dict) -> dict:
    """Settings dict with schwab block filled from schwab_trading for OAuth."""
    if get_schwab_trading_config is None:
        return settings
    cfg = get_schwab_trading_config(settings)
    merged = dict(settings)
    merged["schwab"] = {
        "app_key": cfg["app_key"],
        "app_secret": cfg["app_secret"],
        "callback_url": cfg["callback_url"],
        "token_path": cfg["token_path"],
    }
    return merged


def build_trading_client(settings: dict):
    """
    Authenticated schwab-py client for trading (OAuth2 + refresh, same as data).

    Uses settings["schwab_trading"] when present; otherwise falls back to
    settings["schwab"]. Prefer a dedicated trading app token once approved.
    """
    return build_schwab_client(_trading_settings_view(settings))


def check_trading_token_age(settings: dict) -> None:
    """Log refresh-token age for the trading token file."""
    check_token_age(_trading_settings_view(settings))


def execution_enabled(settings: dict) -> bool:
    if is_schwab_execution_enabled is not None:
        return is_schwab_execution_enabled(settings)
    block = settings.get("schwab_trading") or {}
    return bool(block.get("execution_enabled"))


def _require_execution_enabled(settings: dict) -> None:
    if not execution_enabled(settings):
        raise ExecutionDisabledError(
            "Schwab order execution is disabled. Set schwab_trading.execution_enabled "
            "to true in settings.json (or SCHWAB_EXECUTION_ENABLED=1) after your "
            "developer app is approved for Accounts and Trading Production."
        )


def parse_order_id_from_location(location: str | None) -> str:
    """
    Schwab returns 201 Created with order id in the Location header path segment.
    """
    if not location:
        raise ValueError("Missing Location header on order submit response")
    path = urlparse(location).path.rstrip("/")
    order_id = path.split("/")[-1]
    if not order_id or not re.fullmatch(r"\d+", order_id):
        raise ValueError(f"Could not parse order id from Location: {location!r}")
    return order_id


def _response_json(resp) -> Any:
    if resp.status_code >= 400:
        text = (getattr(resp, "text", None) or "")[:500]
        raise RuntimeError(f"Schwab API {resp.status_code}: {text}")
    try:
        return resp.json()
    except Exception:
        return None


def fetch_linked_account_hashes(client) -> list[dict[str, str]]:
    """
    GET /trader/v1/accounts/accountNumbers — plaintext accountNumber → hashValue.

    Returns list of {"accountNumber": "...", "hashValue": "..."}.
    """
    resp = client.get_account_numbers()
    data = _response_json(resp)
    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected accountNumbers payload: {type(data)}")
    out: list[dict[str, str]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        num = str(row.get("accountNumber", "")).strip()
        hv = str(row.get("hashValue", "")).strip()
        if num and hv:
            out.append({"accountNumber": num, "hashValue": hv})
    return out


def _cache_path(settings: dict) -> Path | None:
    if get_schwab_trading_config is None:
        block = settings.get("schwab_trading") or {}
    else:
        block = get_schwab_trading_config(settings)
    raw = (block.get("account_hash_cache_path") or "").strip()
    if raw:
        return Path(raw)
    token = (block.get("token_path") or "").strip()
    if token:
        return Path(token).with_name("schwab_account_hashes.json")
    return None


def save_account_hash_cache(settings: dict, mappings: list[dict[str, str]]) -> Path | None:
    path = _cache_path(settings)
    if path is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "accounts": mappings,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    logger.info(f"Schwab execution: cached {len(mappings)} account hash(es) → {path}")
    return path


def load_account_hash_cache(settings: dict) -> list[dict[str, str]]:
    path = _cache_path(settings)
    if path is None or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        accounts = data.get("accounts", [])
        if isinstance(accounts, list):
            return [a for a in accounts if isinstance(a, dict)]
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"Schwab execution: could not read hash cache ({exc})")
    return []


def _select_account_hash(
    mappings: list[dict[str, str]],
    *,
    account_number: str = "",
) -> str:
    if not mappings:
        raise RuntimeError("No linked accounts returned from Schwab accountNumbers")
    if not account_number:
        if len(mappings) == 1:
            return mappings[0]["hashValue"]
        nums = [m["accountNumber"] for m in mappings]
        raise RuntimeError(
            "Multiple Schwab accounts linked; set schwab_trading.account_number "
            f"to one of: {nums}"
        )
    want = account_number.strip()
    for m in mappings:
        num = m["accountNumber"]
        if num == want or num.endswith(want) or want.endswith(num[-4:]):
            return m["hashValue"]
    raise RuntimeError(
        f"account_number {want!r} not found in linked accounts "
        f"({[m['accountNumber'] for m in mappings]})"
    )


def resolve_account_hash(client, settings: dict, *, refresh: bool = False) -> str:
    """
    Return hashed account id for order routes.

    Order: configured account_hash → cache file → live accountNumbers API.
    """
    if get_schwab_trading_config is not None:
        cfg = get_schwab_trading_config(settings)
    else:
        cfg = settings.get("schwab_trading") or {}

    preset = (cfg.get("account_hash") or "").strip()
    if preset and not refresh:
        return preset

    if not refresh:
        cached = load_account_hash_cache(settings)
        if cached:
            try:
                return _select_account_hash(
                    cached, account_number=(cfg.get("account_number") or "")
                )
            except RuntimeError:
                pass

    mappings = fetch_linked_account_hashes(client)
    save_account_hash_cache(settings, mappings)
    hv = _select_account_hash(
        mappings, account_number=(cfg.get("account_number") or "")
    )
    logger.info("Schwab execution: resolved account hash for order routes.")
    return hv


def fetch_securities_account(trade_client, account_hash: str) -> dict[str, Any]:
    """Load balances + positions (positions require explicit POSITIONS field)."""
    from schwab.client import Client

    resp = trade_client.get_account(account_hash)
    if resp.status_code >= 400:
        raise RuntimeError(f"get_account failed {resp.status_code}: {(resp.text or '')[:300]}")
    sec = resp.json().get("securitiesAccount") or {}

    pos_resp = trade_client.get_account(account_hash, fields=[Client.Account.Fields.POSITIONS])
    if pos_resp.status_code < 400:
        pos_sec = pos_resp.json().get("securitiesAccount") or {}
        if pos_sec.get("positions"):
            sec["positions"] = pos_sec["positions"]
    return sec


def _order_payload_symbol(order: dict) -> str:
    leg = (order.get("orderLegCollection") or [{}])[0]
    inst = leg.get("instrument") or {}
    return str(inst.get("symbol", "")).split()[0].upper()


def _assert_order_allowed(order: dict) -> None:
    from schwab_trader_engine import assert_engine_may_order

    sym = _order_payload_symbol(order)
    if sym:
        assert_engine_may_order(sym)


def preview_entry_reject_messages(preview: Any) -> list[str]:
    """Parse orderValidationResult.rejects from previewOrder response."""
    if not isinstance(preview, dict):
        return []
    if preview.get("error"):
        return [str(preview["error"]).strip()]
    ovr = preview.get("orderValidationResult") or {}
    rejects = ovr.get("rejects") or []
    msgs: list[str] = []
    for row in rejects:
        if not isinstance(row, dict):
            continue
        msg = row.get("message") or row.get("activityMessage") or ""
        msg = str(msg).strip()
        if msg and msg not in msgs:
            msgs.append(msg)
    return msgs


def preview_order(
    client,
    settings: dict,
    account_hash: str,
    order: dict,
) -> dict[str, Any]:
    """
    POST /trader/v1/accounts/{accountHash}/previewOrder — no order placed.
    """
    _require_execution_enabled(settings)
    resp = client.preview_order(account_hash, order)
    if resp.status_code >= 400:
        text = (getattr(resp, "text", None) or "")[:500]
        return {"error": f"HTTP {resp.status_code}: {text}"}
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {"error": "invalid preview response"}
    except Exception as exc:
        return {"error": str(exc)[:240]}


def place_order(
    client,
    settings: dict,
    account_hash: str,
    order: dict,
    *,
    dry_run: bool = False,
) -> OrderSubmitResult:
    """
    POST /trader/v1/accounts/{accountHash}/orders
    """
    _require_execution_enabled(settings)
    if dry_run:
        logger.info(
            f"Schwab execution DRY-RUN POST {PATH_PLACE_ORDER.format(account_hash=account_hash)}"
        )
        return OrderSubmitResult(
            order_id="0",
            status_code=201,
            location=None,
            raw={"dry_run": True, "order": order},
        )

    _assert_order_allowed(order)

    resp = client.place_order(account_hash, order)
    if resp.status_code not in (200, 201):
        text = (getattr(resp, "text", None) or "")[:500]
        raise RuntimeError(f"place_order failed {resp.status_code}: {text}")

    location = resp.headers.get("Location") if hasattr(resp, "headers") else None
    order_id = parse_order_id_from_location(location)
    logger.info(f"Schwab execution: placed order {order_id}")
    return OrderSubmitResult(
        order_id=order_id,
        status_code=resp.status_code,
        location=location,
        raw=_response_json(resp),
    )


def replace_order(
    client,
    settings: dict,
    account_hash: str,
    order_id: str,
    order: dict,
    *,
    dry_run: bool = False,
) -> Any:
    """
    PUT /trader/v1/accounts/{accountHash}/orders/{orderId}
    """
    _require_execution_enabled(settings)
    if dry_run:
        logger.info(
            f"Schwab execution DRY-RUN PUT "
            f"{PATH_REPLACE_ORDER.format(account_hash=account_hash, order_id=order_id)}"
        )
        return {"dry_run": True, "order": order}

    _assert_order_allowed(order)

    resp = client.replace_order(account_hash, order_id, order)
    return _response_json(resp)


def cancel_order(
    client,
    settings: dict,
    account_hash: str,
    order_id: str,
    *,
    dry_run: bool = False,
) -> Any:
    """
    DELETE /trader/v1/accounts/{accountHash}/orders/{orderId}
    """
    _require_execution_enabled(settings)
    if dry_run:
        logger.info(
            f"Schwab execution DRY-RUN DELETE "
            f"{PATH_CANCEL_ORDER.format(account_hash=account_hash, order_id=order_id)}"
        )
        return {"dry_run": True}

    resp = client.cancel_order(order_id, account_hash)
    if resp.status_code >= 400:
        text = (getattr(resp, "text", None) or "")[:500]
        raise RuntimeError(f"cancel_order failed {resp.status_code}: {text}")
    return _response_json(resp)


def _coerce_order_query_kwargs(client, query_kwargs: dict) -> dict:
    """schwab-py expects Order.Status enums, not raw strings."""
    kwargs = dict(query_kwargs)
    status = kwargs.get("status")
    if isinstance(status, str):
        order_status = getattr(getattr(client, "Order", None), "Status", None)
        if order_status is not None and hasattr(order_status, status):
            kwargs["status"] = getattr(order_status, status)
    return kwargs


def get_order_by_id(
    client,
    settings: dict,
    account_hash: str,
    order_id: str | int,
) -> dict[str, Any] | None:
    """GET /trader/v1/accounts/{accountHash}/orders/{orderId}"""
    _require_execution_enabled(settings)
    resp = client.get_order(int(order_id), account_hash)
    if resp.status_code >= 400:
        return None
    data = _response_json(resp)
    return data if isinstance(data, dict) else None


def get_orders(
    client,
    settings: dict,
    account_hash: str,
    **query_kwargs,
) -> Any:
    """
    GET /trader/v1/accounts/{accountHash}/orders
    """
    _require_execution_enabled(settings)
    resp = client.get_orders_for_account(
        account_hash, **_coerce_order_query_kwargs(client, query_kwargs)
    )
    return _response_json(resp)
