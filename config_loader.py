"""
===============================================================
Module: config_loader
Version: 1.6.0
Date: 2026-05-22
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
    1.6.0 - Lane settings: Trading/paper and Trading/live each use single "broker" block;
              TRADING_SETTINGS_DIR selects folder (no dual keys in one production file).
    1.5.1 - broker_paper / broker_live hold api_key + secret_key only; base_url from env.
    1.5.0 - Dual broker sections (broker_paper / broker_live), resolve_trading_env()
              interactive prompt + LIVE confirmation; get_broker_config(settings, env).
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
import sys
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
__version__ = "1.6.0"

BROKER_SECTION_PAPER = "broker_paper"
BROKER_SECTION_LIVE = "broker_live"
BROKER_KEYS = ["api_key", "secret_key"]
BROKER_URL_PAPER = "https://paper-api.alpaca.markets"
BROKER_URL_LIVE = "https://api.alpaca.markets"

# ===============================================================
# PATHS
# ===============================================================
# TRADING_ROOT / TRADING_SETTINGS_DIR — lane folders: .../Trading/paper | .../live
TRADING_ROOT = Path(
    os.getenv("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading")
)


def resolve_settings_dir(settings_dir: Optional[Path] = None) -> Path:
    """Active settings folder (paper lane, live lane, or TRADING_ROOT legacy)."""
    if settings_dir is not None:
        return Path(settings_dir)
    explicit = os.getenv("TRADING_SETTINGS_DIR", "").strip()
    if explicit:
        return Path(explicit)
    return TRADING_ROOT


def settings_paths(settings_dir: Optional[Path] = None) -> tuple[Path, Path]:
    d = resolve_settings_dir(settings_dir)
    return d / "settings.json", d / "settings.enc"


def refresh_settings_path_globals() -> Path:
    """Re-read TRADING_SETTINGS_DIR (call before load/encrypt)."""
    global _SETTINGS_DIR, SETTINGS_PATH_PLAIN, SETTINGS_PATH_ENCRYPTED
    _SETTINGS_DIR = resolve_settings_dir()
    SETTINGS_PATH_PLAIN, SETTINGS_PATH_ENCRYPTED = settings_paths(_SETTINGS_DIR)
    return _SETTINGS_DIR


_SETTINGS_DIR = resolve_settings_dir()
SETTINGS_PATH_PLAIN, SETTINGS_PATH_ENCRYPTED = settings_paths(_SETTINGS_DIR)


def uses_dual_broker_settings(settings: Dict[str, Any]) -> bool:
    """True if combined file uses broker_paper + broker_live (legacy layout)."""
    return BROKER_SECTION_PAPER in settings or BROKER_SECTION_LIVE in settings


def apply_trading_lane_env(trading_env: str) -> None:
    """Point TRADING_SETTINGS_DIR at Trading/paper or Trading/live when unset."""
    if os.getenv("TRADING_SETTINGS_DIR", "").strip():
        return
    lane = trading_env.strip().lower()
    if lane in ("paper", "live"):
        os.environ["TRADING_SETTINGS_DIR"] = str(TRADING_ROOT / lane)
        refresh_settings_path_globals()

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
ENV_SCHWAB_EXECUTION_ENABLED = "SCHWAB_EXECUTION_ENABLED"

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
    src_path: Optional[Path] = None,
    dst_path: Optional[Path] = None,
) -> None:
    """
    Encrypt settings.json -> settings.enc using Fernet symmetric encryption.
    The plaintext file is NOT deleted automatically — remove it manually
    once you have confirmed the encrypted version loads correctly.
    """
    refresh_settings_path_globals()
    if src_path is None or dst_path is None:
        plain, enc = SETTINGS_PATH_PLAIN, SETTINGS_PATH_ENCRYPTED
        src_path = src_path or plain
        dst_path = dst_path or enc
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
# DUAL BROKER (paper + live)
# ===============================================================
def _broker_keys_only(block: Dict[str, Any]) -> Dict[str, str]:
    """Extract api_key / secret_key only (base_url comes from trading env)."""
    return {
        "api_key":    block.get("api_key", ""),
        "secret_key": block.get("secret_key", ""),
    }


def _ensure_dual_broker_settings(settings: Dict[str, Any]) -> None:
    """
    Migrate legacy single 'broker' block to broker_paper; ensure broker_live exists.
    Mutates settings in place (safe after JSON load).
    """
    if BROKER_SECTION_PAPER not in settings and "broker" in settings:
        settings[BROKER_SECTION_PAPER] = _broker_keys_only(settings["broker"])
    if BROKER_SECTION_LIVE not in settings:
        settings[BROKER_SECTION_LIVE] = {"api_key": "", "secret_key": ""}


def resolve_trading_env() -> str:
    """
    Return 'paper' or 'live'.

    Precedence:
    1. TRADING_ENV env var (set by run_trader.cmd paper/live/schedule)
    2. Interactive prompt when stdin is a TTY
    3. Default 'paper' (scheduled/non-interactive without env)
    """
    env = (os.environ.get("TRADING_ENV") or "").strip().lower()
    if env in ("paper", "live"):
        apply_trading_lane_env(env)
        return env

    if not sys.stdin.isatty():
        apply_trading_lane_env("paper")
        return "paper"

    print()
    print("=" * 55)
    print("  Strategy Trader — select trading environment")
    print("=" * 55)
    print("  1) Paper  (Alpaca paper-api)")
    print("  2) Live   (Alpaca live — REAL MONEY)")
    print()
    while True:
        choice = input("Enter 1 or 2 [default 1]: ").strip() or "1"
        if choice == "1":
            os.environ["TRADING_ENV"] = "paper"
            apply_trading_lane_env("paper")
            return "paper"
        if choice == "2":
            break
        print("  Invalid choice — enter 1 or 2.")

    print()
    print("  LIVE MODE — REAL MONEY")
    confirm = input("  Type LIVE to continue: ").strip()
    if confirm != "LIVE":
        print("  Aborted — live trading not started.")
        sys.exit(1)
    os.environ["TRADING_ENV"] = "live"
    apply_trading_lane_env("live")
    return "live"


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

    if uses_dual_broker_settings(settings):
        _ensure_dual_broker_settings(settings)
        for section in (BROKER_SECTION_PAPER, BROKER_SECTION_LIVE):
            if section not in settings:
                missing.append(f"  Missing section : '{section}'")
                continue
            for key in BROKER_KEYS:
                if key not in settings[section]:
                    missing.append(f"  Missing key    : '{section}.{key}'")
    else:
        if "broker" not in settings:
            missing.append("  Missing section : 'broker'")
        else:
            for key in BROKER_KEYS:
                if key not in settings["broker"]:
                    missing.append(f"  Missing key    : 'broker.{key}'")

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
        plain_path, enc_path = settings_paths(settings_dir)
    else:
        refresh_settings_path_globals()
        plain_path, enc_path = SETTINGS_PATH_PLAIN, SETTINGS_PATH_ENCRYPTED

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
def get_broker_config(
    settings: Dict[str, Any],
    trading_env: Optional[str] = None,
) -> Dict[str, str]:
    """
    Return Alpaca broker config for paper or live with env-var overrides.

    Lane file: single 'broker' block (Trading/paper or Trading/live).
    Legacy combined file: broker_paper + broker_live.
    base_url from trading_env; ALPACA_BASE_URL can override.
    """
    env = (trading_env or os.environ.get("TRADING_ENV") or "paper").strip().lower()
    if env not in ("paper", "live"):
        env = "paper"
    default_url = BROKER_URL_PAPER if env == "paper" else BROKER_URL_LIVE

    if uses_dual_broker_settings(settings):
        _ensure_dual_broker_settings(settings)
        section = BROKER_SECTION_PAPER if env == "paper" else BROKER_SECTION_LIVE
        broker = settings.get(section, {})
        key_label = section
    else:
        broker = settings.get("broker", {})
        key_label = "broker"

    cfg = {
        "api_key":    _env_or(broker.get("api_key",    ""), ENV_ALPACA_KEY),
        "secret_key": _env_or(broker.get("secret_key", ""), ENV_ALPACA_SECRET),
        "base_url":   _env_or(default_url, ENV_ALPACA_BASE_URL),
    }
    if env == "live" and (not cfg["api_key"] or not cfg["secret_key"]):
        raise ValueError(
            f"{key_label}.api_key and secret_key are required for live trading. "
            "Use Trading/live/settings.json, run encrypt, or set ALPACA_API_KEY / "
            "ALPACA_SECRET_KEY for this session."
        )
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


def get_schwab_trading_config(settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    Schwab trading / execution config (optional schwab_trading block).

    Falls back to the market-data ``schwab`` block when schwab_trading is absent.
    Use a separate token_path when the trading app is registered separately (plan A1).

    Keys:
        app_key, app_secret, token_path, callback_url — OAuth (same as data flow)
        execution_enabled — bool, default False (env SCHWAB_EXECUTION_ENABLED=1 overrides)
        account_hash — pre-resolved hash for order paths (optional)
        account_number — selector when multiple linked accounts (optional)
        account_hash_cache_path — JSON cache for accountNumbers mapping (optional)
    """
    trading = settings.get("schwab_trading") or {}
    data = get_schwab_config(settings)
    cfg: Dict[str, Any] = {
        "app_key":      trading.get("app_key") or data["app_key"],
        "app_secret":   trading.get("app_secret") or data["app_secret"],
        "token_path":   trading.get("token_path") or data["token_path"],
        "callback_url": trading.get("callback_url") or data["callback_url"],
        "execution_enabled": bool(trading.get("execution_enabled", False)),
        "account_hash": trading.get("account_hash", ""),
        "account_number": trading.get("account_number", ""),
        "account_hash_cache_path": trading.get("account_hash_cache_path", ""),
    }
    if trading.get("app_key"):
        RedactingFilter.register_secret(cfg["app_key"])
    if trading.get("app_secret"):
        RedactingFilter.register_secret(cfg["app_secret"])
    return cfg


def is_schwab_execution_enabled(settings: Dict[str, Any]) -> bool:
    """True when live Schwab order endpoints may be called."""
    env = os.environ.get(ENV_SCHWAB_EXECUTION_ENABLED, "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    return bool(get_schwab_trading_config(settings).get("execution_enabled"))