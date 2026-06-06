"""
Schwab token file: post-OAuth validation + backup copy.

After a good OAuth write, two files exist:
  (1) token_path — active file (schwab-py / settings; program uses this)
  (2) {token_path}.enc.bak.{YYYYMMDD-HHMMSS} — encrypted copy of (1)
      or .plain suffix if TRADING_CONFIG_KEY unset
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config_loader import ENV_CONFIG_ENC_KEY, _get_fernet, get_logger

logger = get_logger("schwab_token_backup")

MIN_TOKEN_BYTES = 400
BACKUP_SUFFIX = ".enc.bak"


def _backup_path(token_path: str | Path) -> Path:
    p = Path(token_path)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return p.parent / f"{p.name}{BACKUP_SUFFIX}.{stamp}"


def backup_token_encrypted(token_path: str | Path) -> Path | None:
    """
    Copy current token beside the token file before OAuth overwrites it.
    Returns backup path, or None if no token file to backup.
    """
    src = Path(token_path)
    if not src.is_file() or src.stat().st_size == 0:
        return None

    dst = _backup_path(src)
    data = src.read_bytes()
    fernet = _get_fernet()
    if fernet is not None:
        dst.write_bytes(fernet.encrypt(data))
        logger.info(f"Schwab token encrypted backup: {dst}")
    else:
        dst = Path(f"{dst}.plain")
        shutil.copy2(src, dst)
        logger.warning(
            f"{ENV_CONFIG_ENC_KEY} unset — plaintext backup only: {dst}"
        )
    return dst


def validate_token_file(token_path: str | Path) -> tuple[bool, str]:
    """Size + JSON shape check after OAuth (no secret values logged)."""
    p = Path(token_path)
    if not p.is_file():
        return False, "token file missing"
    size = p.stat().st_size
    if size < MIN_TOKEN_BYTES:
        return False, f"token file too small ({size} bytes; need >={MIN_TOKEN_BYTES})"
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return False, f"invalid JSON: {exc}"
    if "creation_timestamp" not in payload:
        return False, "missing creation_timestamp"
    nested = payload.get("token")
    if not isinstance(nested, dict):
        return False, "missing token object"
    refresh = nested.get("refresh_token")
    if not refresh or not str(refresh).strip():
        return False, "missing refresh_token (access-only response is not usable)"
    if len(str(refresh)) < 20:
        return False, "refresh_token too short"
    return True, f"OK ({size} bytes, refresh present)"


def token_expiry_hint(token_path: str | Path) -> str:
    p = Path(token_path)
    if not p.is_file():
        return "no token file"
    try:
        ts = json.loads(p.read_text(encoding="utf-8")).get("creation_timestamp")
        if ts is None:
            return "unknown age"
        created = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        expires = created + timedelta(days=7)
        return f"created {created:%Y-%m-%d %H:%M UTC}, expires {expires:%Y-%m-%d %H:%M UTC}"
    except (json.JSONDecodeError, OSError, TypeError, ValueError):
        return "could not read age"
