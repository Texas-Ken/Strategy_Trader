"""
===============================================================
Module: config_loader
Version: 1.4.0
Date: 2026-05-10
Author: Ken and Claude AI
Description:
    Centralized configuration + logging module for trading system.

    Features:
    - Load settings from JSON (optionally encrypted with Fernet)
    - Environment-variable override for all sensitive values
    - Automatic key-rotation reminders
    - Secure logger that redacts secrets from every log line
    - Schema validation on load — fails loud at startup, not mid-trade
    - Portable paths via pathlib (no hard-coded user directories)

Changelog:
    1.4.0 - Documentation pass (Ken and Claude AI):
              * Expanded RedactingFilter docstring — pass 1 / pass 2 logic
                explained in plain English with examples.
              * Expanded REQUIRED_SCHEMA comment — missing key/section
                behaviour documented.
              * Expanded _env_or docstring — precedence rules documented.
              * Expanded validate_settings docstring — failure behaviour
                and raised exceptions documented.
              * Author updated to "Ken and Claude AI".
    1.2.0 - Applied A-level fixes:
              * Replaced hard-coded Windows paths with pathlib-relative paths
                (override via TRADING_SETTINGS_DIR env var for any environment)
              * Removed unused `timedelta` import
              * Replaced bare `except Exception` with `except ValueError` in
                _get_fernet() so bad-key errors surface clearly
              * Added validate_settings() schema check called by load_settings()
              * smtp_port now returned as int (not str) from get_email_config()
              * Added RedactingFilter.register_secret() to catch live secret
                values in log messages, not just key names
              * load_settings() accepts optional settings_dir for test injection
    1.1.0 - Fixed unterminated string in get_git_config(); added
            get_email_config(), _check_key_rotation(), generate_new_key()
    1.0.0 - Initial release
===============================================================
"""

import os
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from cryptography.fernet import Fernet, InvalidToken
    CRYPTO_AVAILABLE = True
except ImportError:
    CRYPTO_AVAILABLE = False

# Module version — logged at trader startup so a stale file is
# immediately visible in the banner. Update when this file changes.
__version__ = "1.4.0"

# ===============================================================
# PATHS
# ===============================================================
# Set TRADING_SETTINGS_DIR env var to override the settings folder.
# Default: Trading folder (POC hardcoded path).
_SETTINGS_DIR = Path(
    os.getenv(
        "TRADING_SETTINGS_DIR",
        r"C:\Users\devuk\OneDrive\Coding Projects\Trading"
    )
)
SETTINGS_PATH_PLAIN     = _SETTINGS_DIR / "settings.json"
SETTINGS_PATH_ENCRYPTED = _SETTINGS_DIR / "settings.enc"

# ===============================================================
# ENV VAR NAMES
# ===============================================================
ENV_ALPACA_KEY      = "ALPACA_API_KEY"
ENV_ALPACA_SECRET   = "ALPACA_SECRET_KEY"
ENV_ALPACA_BASE_URL = "ALPACA_BASE_URL"

ENV_EMAIL_USER = "TRADING_EMAIL_USER"
ENV_EMAIL_PASS = "TRADING_EMAIL_PASS"

ENV_GIT_USER  = "TRADING_GIT_USER"
ENV_GIT_TOKEN = "TRADING_GIT_TOKEN"

ENV_SCHWAB_APP_KEY    = "SCHWAB_APP_KEY"
ENV_SCHWAB_APP_SECRET = "SCHWAB_APP_SECRET"

ENV_CONFIG_ENC_KEY = "TRADING_CONFIG_KEY"

# ===============================================================
# KEY ROTATION POLICY
# ===============================================================
KEY_ROTATION_DAYS = 90

# ===============================================================
# REQUIRED SETTINGS SCHEMA
# List of (top-level section, [required sub-keys])
# ===============================================================
REQUIRED_SCHEMA: List[tuple] = [
    # Each entry is (section_name, [required_keys_within_section]).
    # validate_settings() iterates this list at startup and raises
    # KeyError with a full list of every missing section and key if
    # anything is absent — the process exits before the first trade.
    #
    # Missing section  → reported as "Missing section : 'broker'"
    # Missing key      → reported as "Missing key    : 'broker.api_key'"
    #
    # Values are NOT validated (type, format, or emptiness are not
    # checked here). A key present but set to "" will pass schema
    # validation; _env_or() and the broker/email config accessors
    # are responsible for handling empty values at runtime.
    ("broker",    ["api_key", "secret_key", "base_url"]),
    ("notifier",  ["email_user", "email_pass", "smtp_server", "smtp_port"]),
    ("git_config",["username", "repo_name"]),   # token/access_token both accepted
    ("schwab",    ["app_key", "app_secret", "token_path"]),
]

# ===============================================================
# SECURE LOGGER
# ===============================================================
class RedactingFilter(logging.Filter):
    """
    Logging filter that redacts sensitive content from every log line.

    Attached to every log handler created by get_logger(). Runs
    automatically on every log record before it is written to console
    or file — no call-site changes needed.

    Two-pass approach
    -----------------
    Pass 1 — key-name scan (catches accidental config dumps):
        Checks whether any known secret key name (e.g. "api_key",
        "password", "token") appears anywhere in the lowercased message.
        If found, the ENTIRE message is replaced with
        "[REDACTED SENSITIVE DATA]" — even if the actual secret value
        is not present. This catches log lines like:
            logger.info(f"Loaded config: {settings}")
        where the dict key name alone is enough to flag the line.

    Pass 2 — value scan (catches runtime secrets in any message):
        Iterates over every secret value registered via
        register_secret() and replaces any occurrence of that value
        in the message with "[REDACTED]". This catches log lines where
        the key name is absent but the raw secret appears, e.g.:
            logger.info(f"Connecting to broker with key {api_key}")
        Only non-empty registered values are checked.

    Usage
    -----
    Call register_secret(value) immediately after loading each
    sensitive value so it is scrubbed from all subsequent log lines:
        RedactingFilter.register_secret(cfg["api_key"])
        RedactingFilter.register_secret(cfg["secret_key"])
    """

    KEY_PATTERNS = [
        "api_key", "secret_key", "access_token",
        "email_pass", "password", "token", "smtp_pass",
    ]

    _secret_values: List[str] = []

    @classmethod
    def register_secret(cls, value: str) -> None:
        """Register a runtime secret value so it is scrubbed from all logs."""
        if value and value not in cls._secret_values:
            cls._secret_values.append(value)

    def filter(self, record: logging.LogRecord) -> bool:
        msg = str(record.getMessage())

        # Pass 1: key-name scan
        lowered = msg.lower()
        for pattern in self.KEY_PATTERNS:
            if pattern in lowered:
                record.msg  = "[REDACTED SENSITIVE DATA]"
                record.args = ()
                return True

        # Pass 2: value scan
        for secret in self._secret_values:
            if secret and secret in msg:
                msg = msg.replace(secret, "[REDACTED]")

        record.msg  = msg
        record.args = ()
        return True


def get_logger(name: str = "trading") -> logging.Logger:
    """Create and return a secure, redacting logger instance."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        ))
        handler.addFilter(RedactingFilter())
        logger.addHandler(handler)
    return logger


logger = get_logger("config_loader")

# ===============================================================
# ENCRYPTION HELPERS
# ===============================================================
def _get_fernet() -> Optional["Fernet"]:
    """Return a Fernet instance from ENV_CONFIG_ENC_KEY, or None."""
    if not CRYPTO_AVAILABLE:
        logger.warning("cryptography not installed; encryption disabled.")
        return None

    key = os.getenv(ENV_CONFIG_ENC_KEY)
    if not key:
        logger.warning(f"{ENV_CONFIG_ENC_KEY} not set; encryption disabled.")
        return None

    try:
        return Fernet(key.encode("utf-8"))
    except ValueError as exc:
        logger.error(f"Invalid Fernet key in {ENV_CONFIG_ENC_KEY}: {exc}")
        return None


def generate_new_key() -> str:
    """
    Generate a fresh Fernet encryption key and return it as a string.
    Store the result in the TRADING_CONFIG_KEY environment variable,
    then call encrypt_settings_file() to protect your settings.json.
    """
    if not CRYPTO_AVAILABLE:
        raise RuntimeError("cryptography package is not installed.")
    key = Fernet.generate_key().decode("utf-8")
    logger.info("New Fernet key generated. Store it in TRADING_CONFIG_KEY.")
    return key


def encrypt_settings_file(
    src_path: Path = SETTINGS_PATH_PLAIN,
    dst_path: Path = SETTINGS_PATH_ENCRYPTED,
) -> None:
    """
    Encrypt settings.json -> settings.enc using Fernet symmetric encryption.
    The plaintext file is NOT deleted automatically — remove it manually
    once you have confirmed the encrypted version loads correctly.
    """
    fernet = _get_fernet()
    if fernet is None:
        logger.error("Cannot encrypt: missing or invalid Fernet key.")
        return

    with open(src_path, "rb") as f:
        data = f.read()

    with open(dst_path, "wb") as f:
        f.write(fernet.encrypt(data))

    logger.info(f"Encrypted settings written to: {dst_path}")


def _load_encrypted_settings(path: Path) -> Dict[str, Any]:
    """Load, decrypt, and parse an encrypted settings file."""
    fernet = _get_fernet()
    if fernet is None:
        raise RuntimeError(
            "Encryption key unavailable; cannot load encrypted settings."
        )

    with open(path, "rb") as f:
        raw = f.read()

    try:
        decrypted = fernet.decrypt(raw)
    except Exception as exc:
        raise RuntimeError(
            f"Failed to decrypt {path}. Wrong key or corrupted file."
        ) from exc

    return json.loads(decrypted.decode("utf-8"))

# ===============================================================
# SCHEMA VALIDATION
# ===============================================================
def validate_settings(settings: Dict[str, Any]) -> None:
    """
    Assert that all required top-level sections and sub-keys are present.

    Called automatically by load_settings() immediately after the JSON
    is loaded — before any broker connections or trading logic runs.

    Failure behaviour
    -----------------
    Collects ALL missing sections and keys in a single pass (does not
    stop at the first error) so the operator sees every gap at once.
    If anything is missing, raises KeyError with a formatted message:

        KeyError: settings.json is missing required fields:
          Missing section : 'broker'
          Missing key    : 'notifier.smtp_port'

    The KeyError propagates out of load_settings() uncaught — the
    process exits at startup with a clear error message rather than
    failing silently mid-trade when a missing value is first accessed.

    If validation passes, logs "Settings schema validation passed." at
    INFO level and returns None.

    Note: only key presence is checked, not value type or emptiness.
    An empty string value ("") passes validation.

    Raises
    ------
    KeyError : one or more required sections or keys are absent.
    """
    missing = []
    for section, keys in REQUIRED_SCHEMA:
        if section not in settings:
            missing.append(f"  Missing section : '{section}'")
            continue
        for key in keys:
            if key not in settings[section]:
                missing.append(f"  Missing key    : '{section}.{key}'")

    if missing:
        raise KeyError(
            "settings.json is missing required fields:\n" + "\n".join(missing)
        )

    logger.info("Settings schema validation passed.")

# ===============================================================
# KEY ROTATION CHECK
# ===============================================================
def _check_key_rotation(settings: Dict[str, Any]) -> None:
    """
    Warn if API keys have not been rotated within KEY_ROTATION_DAYS.
    Reads optional top-level 'key_last_rotated' (YYYY-MM-DD) from settings.
    """
    raw_date = settings.get("key_last_rotated", "")
    if not raw_date:
        logger.warning(
            "No 'key_last_rotated' in settings. "
            "Add it (YYYY-MM-DD) to enable rotation reminders."
        )
        return

    try:
        last_rotated = datetime.strptime(raw_date, "%Y-%m-%d")
    except ValueError:
        logger.warning(
            f"'key_last_rotated' value '{raw_date}' is not YYYY-MM-DD format."
        )
        return

    age_days = (datetime.now() - last_rotated).days
    if age_days >= KEY_ROTATION_DAYS:
        logger.warning(
            f"API keys are {age_days} days old (threshold: {KEY_ROTATION_DAYS}). "
            "Rotate keys and update 'key_last_rotated'."
        )
    else:
        logger.info(
            f"Key rotation: {KEY_ROTATION_DAYS - age_days} day(s) until next reminder."
        )

# ===============================================================
# SETTINGS LOADER
# ===============================================================
def load_settings(settings_dir: Optional[Path] = None) -> Dict[str, Any]:
    """
    Load settings from encrypted file if present, else plaintext JSON.

    Args:
        settings_dir: Optional Path override — useful for unit tests so
                      you can point at a temp directory with fixture data
                      without touching real credentials.

    Raises:
        FileNotFoundError : neither settings.enc nor settings.json found.
        KeyError          : required schema keys are missing.
        RuntimeError      : encrypted file cannot be decrypted.
    """
    if settings_dir is not None:
        enc_path   = Path(settings_dir) / "settings.enc"
        plain_path = Path(settings_dir) / "settings.json"
    else:
        enc_path   = SETTINGS_PATH_ENCRYPTED
        plain_path = SETTINGS_PATH_PLAIN

    if enc_path.exists():
        logger.info(f"Loading encrypted settings: {enc_path}")
        settings = _load_encrypted_settings(enc_path)
    elif plain_path.exists():
        logger.info(f"Loading plaintext settings: {plain_path}")
        with open(plain_path, "r", encoding="utf-8") as f:
            settings = json.load(f)
    else:
        raise FileNotFoundError(
            "No settings file found.\n"
            f"  Checked: {enc_path}\n"
            f"  Checked: {plain_path}\n"
            "  Set TRADING_SETTINGS_DIR env var to override search directory."
        )

    validate_settings(settings)
    _check_key_rotation(settings)
    return settings

# ===============================================================
# ENV FALLBACK HELPER
# ===============================================================
def _env_or(settings_value: Any, env_var: str) -> Any:
    """
    Return the environment variable value if set and non-empty,
    otherwise fall back to the value from settings.json.

    Precedence (highest to lowest)
    --------------------------------
    1. Environment variable (env_var) — if set to any non-empty string,
       this value is always used regardless of what settings.json contains.
       This allows secrets to be injected at deploy time (e.g. on AWS,
       in CI/CD, or via a .env file) without modifying settings.json.
    2. settings.json value (settings_value) — used when the env var is
       absent (None) or explicitly set to an empty string ("").

    Examples
    --------
        # Env var set   → returns env var value
        os.environ["ALPACA_API_KEY"] = "live_key_abc"
        _env_or("paper_key_xyz", "ALPACA_API_KEY")  # → "live_key_abc"

        # Env var absent → returns settings value
        del os.environ["ALPACA_API_KEY"]
        _env_or("paper_key_xyz", "ALPACA_API_KEY")  # → "paper_key_xyz"

        # Env var empty string → treated as absent, returns settings value
        os.environ["ALPACA_API_KEY"] = ""
        _env_or("paper_key_xyz", "ALPACA_API_KEY")  # → "paper_key_xyz"
    """
    env_val = os.getenv(env_var)
    return env_val if env_val not in (None, "") else settings_value

# ===============================================================
# PUBLIC CONFIG ACCESSORS
# ===============================================================
def get_broker_config(settings: Dict[str, Any]) -> Dict[str, str]:
    """
    Return Alpaca broker config with env-var overrides.

    Expected keys under 'broker': api_key, secret_key, base_url
    """
    broker = settings.get("broker", {})
    cfg = {
        "api_key":    _env_or(broker.get("api_key",    ""), ENV_ALPACA_KEY),
        "secret_key": _env_or(broker.get("secret_key", ""), ENV_ALPACA_SECRET),
        "base_url":   _env_or(broker.get("base_url",   ""), ENV_ALPACA_BASE_URL),
    }
    RedactingFilter.register_secret(cfg["api_key"])
    RedactingFilter.register_secret(cfg["secret_key"])
    return cfg


def get_email_config(settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    Return SMTP email config with env-var overrides.

    Expected keys under 'notifier':
        email_user, email_pass, smtp_server, smtp_port
    Note: smtp_port is returned as int.
    """
    notifier = settings.get("notifier", {})
    cfg = {
        "user":      _env_or(notifier.get("email_user",   ""), ENV_EMAIL_USER),
        "password":  _env_or(notifier.get("email_pass",   ""), ENV_EMAIL_PASS),
        "smtp_host": notifier.get("smtp_server", "smtp.mail.att.net"),
        "smtp_port": int(notifier.get("smtp_port", 587)),
    }
    RedactingFilter.register_secret(cfg["password"])
    return cfg


def get_git_config(settings: Dict[str, Any]) -> Dict[str, str]:
    """
    Return Git config with env-var overrides.

    Expected keys under 'git_config': username, repo_name, token (or access_token)
    """
    git = settings.get("git_config", {})
    # Accept both 'token' and 'access_token' so settings.json shared
    # with other projects does not need to be modified.
    token_val = git.get("token") or git.get("access_token", "")
    cfg = {
        "username":  _env_or(git.get("username",  ""), ENV_GIT_USER),
        "repo_name": git.get("repo_name", ""),
        "token":     _env_or(token_val, ENV_GIT_TOKEN),
    }
    RedactingFilter.register_secret(cfg["token"])
    return cfg


def get_schwab_config(settings: Dict[str, Any]) -> Dict[str, str]:
    """
    Return Schwab market data config with env-var overrides.

    Expected keys under 'schwab':
        app_key      — Schwab developer app key
        app_secret   — Schwab developer app secret
        token_path   — absolute path where schwab-py saves the OAuth token file
        callback_url — OAuth callback URL (default: https://127.0.0.1:8182)

    Environment-variable overrides:
        SCHWAB_APP_KEY    overrides app_key
        SCHWAB_APP_SECRET overrides app_secret

    token_path and callback_url are not overridable via env var because
    they are path/URL values that vary by machine and are not sensitive.
    """
    schwab = settings.get("schwab", {})
    cfg = {
        "app_key":      _env_or(schwab.get("app_key",    ""), ENV_SCHWAB_APP_KEY),
        "app_secret":   _env_or(schwab.get("app_secret", ""), ENV_SCHWAB_APP_SECRET),
        "token_path":   schwab.get("token_path",   ""),
        "callback_url": schwab.get("callback_url", "https://127.0.0.1:8182"),
    }
    RedactingFilter.register_secret(cfg["app_key"])
    RedactingFilter.register_secret(cfg["app_secret"])
    return cfg