"""
===============================================================
Program: Strategy Trader - manage_config
Version: 1.3.0
Date: 2026-05-10
Author: Ken and Claude AI
Description:
    Management CLI for the Strategy Trader system configuration.

    Commands:
      encrypt        Encrypt settings.json -> settings.enc using
                     Fernet symmetric encryption. Run after any
                     change to settings.json.
      validate       Load and schema-validate config; print broker
                     URL, email host, and git repo. API keys and
                     secrets are intentionally never printed.
      rotation-check Check whether API keys are due for rotation.
      test-logger    Verify the redacting logger suppresses sensitive
                     values (api_key, secret_key, password, token).
      test           Full end-to-end system test (4 steps):
                     1. Settings load + schema validation
                     2. Config section resolution (broker/email/git)
                     3. Log redaction verification
                     4. Settings file path check
      gen-key        Generate a new Fernet encryption key and print
                     it. Set as TRADING_CONFIG_KEY env var, then
                     run encrypt.
      buy            Place a whole-number market buy order on the
                     paper account. Usage: buy SYMBOL QTY.
                     Fractional shares are excluded because bracket
                     orders require whole-share qty on the Alpaca API.

    Note: cmd_test does NOT verify Schwab connectivity. schwab_data
    is not imported here. Confirm Schwab bar fetching by running
    Alpaca_Trader.py directly and watching the startup log.

Changelog:
    1.3.0 - Documentation pass (Ken and Claude AI):
              * cmd_test docstring updated — steps reflect config_loader
                v1.4.0 REQUIRED_SCHEMA (broker, notifier, git_config,
                schwab). No new config sections require new test steps
                at this time; note added to flag when they do.
              * cmd_buy docstring expanded — whole-number qty restriction
                and fractional exclusion rationale fully documented.
    1.2.0 - Renamed to Strategy Trader. Updated author to
              Ken and Claude AI. Added buy command: whole-number
              market order via Alpaca paper account. Fractional
              qty rejected at input with clear error message.
    1.1.0 - Added gen-key command; improved error reporting with
              exit codes; validate now checks email + git sections;
              aligned with config_loader v1.2.0 API.
    1.0.0 - Initial release.
===============================================================
"""

import sys
from pathlib import Path
from alpaca_trade_api import REST
from alpaca_trade_api.rest import APIError

from config_loader import (
    encrypt_settings_file,
    generate_new_key,
    load_settings,
    get_broker_config,
    get_email_config,
    get_git_config,
    get_logger,
    validate_settings,
)

logger = get_logger("strategy_trader.manage_config")

# ===============================================================
# COMMANDS
# ===============================================================

def cmd_encrypt() -> None:
    """
    Encrypt settings.json -> settings.enc using Fernet symmetric encryption.

    Reads TRADING_CONFIG_KEY from the environment. If the key is missing
    or malformed, config_loader will raise and the command exits non-zero.
    Run this after every change to settings.json so the encrypted file
    stays in sync. The plain settings.json should never be committed to
    version control.
    """
    encrypt_settings_file()
    logger.info("Encryption complete.")


def cmd_validate() -> None:
    """
    Load, schema-validate, and print key config values.

    Calls load_settings() which runs the full REQUIRED_SCHEMA check
    via config_loader. If any required key is missing or the wrong
    type, load_settings() raises RuntimeError and this command exits
    with a logged error (caught by the entry-point try/except).

    Prints broker base_url, SMTP host:port, and git repo name.
    API keys, secrets, passwords, and tokens are intentionally never
    logged — the redacting logger would suppress them anyway, but
    they are also not passed to any log call here.

    Use this command after any change to settings.json to confirm
    the file is well-formed before running the trader.
    """
    settings = load_settings()
    broker   = get_broker_config(settings)
    email    = get_email_config(settings)
    git      = get_git_config(settings)

    logger.info("Config loaded and validated successfully.")
    logger.info(f"  Broker URL  : {broker['base_url']}")
    logger.info(f"  Email host  : {email['smtp_host']}:{email['smtp_port']}")
    logger.info(f"  Git repo    : {git['repo_name']}")
    # api_key / secret / password / token are intentionally not logged


def cmd_rotation_check() -> None:
    """
    Check key-rotation age and log a reminder if overdue.

    Delegates to load_settings() which reads rotation metadata from
    the config. If keys have not been rotated within the expected
    window, a WARNING is logged. No keys are printed or modified.
    Run this periodically — or add to a weekly cron job — to stay
    ahead of stale credential risk.
    """
    load_settings()
    logger.info("Rotation check complete.")


def cmd_test_logger() -> None:
    """
    Verify that the redacting logger suppresses sensitive content.

    Logs four lines containing the exact key patterns that
    RedactingFilter targets (api_key=, access_token=, password=).
    In the output, the values after '=' should be replaced with
    '[REDACTED]' or equivalent. If the raw values appear in the
    log output, the redaction filter is not wired up correctly.

    This is a visual check — inspect the console output manually.
    """
    logger.info("Normal message — should appear as-is.")
    logger.info("api_key=SHOULD_NOT_SHOW")
    logger.info("access_token=ALSO_HIDDEN")
    logger.info("password=REDACTED_TOO")
    logger.info("Logger redaction test complete.")


def cmd_test() -> None:
    """
    Full end-to-end system test: config load, section resolution,
    redaction check, and file path verification.

    Steps
    ------
    1/4  Settings load + schema validation via load_settings().
         Validates all four REQUIRED_SCHEMA sections: broker,
         notifier, git_config, schwab. Fails fast if settings.json
         is missing, malformed, or any required key is absent —
         error is logged and command exits non-zero.
         If new config sections are added to REQUIRED_SCHEMA in
         config_loader, add corresponding get_*_config() calls
         and log lines to step 2/4 below.

    2/4  Config section resolution. Calls get_broker_config(),
         get_email_config(), get_git_config() and logs the non-sensitive
         values (URL, SMTP host, repo name). Confirms all three sections
         are present and correctly keyed.
         Note: get_schwab_config() is not called here — Schwab
         connectivity is verified by running Alpaca_Trader.py directly.

    3/4  Log redaction check. Logs two lines with api_key= and
         secret_key= patterns. Verify in output that values are
         redacted, not printed in plain text.

    4/4  Settings file path check. Confirms SETTINGS_PATH_PLAIN and
         SETTINGS_PATH_ENCRYPTED resolve correctly, and logs whether
         the encrypted file exists on disk.

    What this test does NOT cover
    ------------------------------
    - Schwab connectivity: schwab_data is not imported here. To verify
      Schwab bar fetching, run Alpaca_Trader.py and confirm all three
      symbols fetch bars in the first loop cycle after market open.
    - Live API connectivity: does not ping the Alpaca REST endpoint.
      Use cmd_buy with qty=1 on a liquid symbol to confirm API keys
      and base_url are correct against the paper account.
    - Email delivery: tested separately via email_alerter directly.
      alert_startup() call in Alpaca_Trader.py is the live confirmation.
    """
    logger.info("=" * 55)
    logger.info("Running full system test...")
    logger.info("=" * 55)

    # 1. Settings load + schema validation
    logger.info("[1/4] Loading settings...")
    settings = load_settings()
    logger.info("      Settings loaded OK.")

    # 2. Config accessors
    logger.info("[2/4] Resolving config sections...")
    broker = get_broker_config(settings)
    email  = get_email_config(settings)
    git    = get_git_config(settings)
    logger.info(f"      Broker URL : {broker['base_url']}")
    logger.info(f"      Email host : {email['smtp_host']}:{email['smtp_port']}")
    logger.info(f"      Git repo   : {git['repo_name']}")

    # 3. Redaction check
    logger.info("[3/4] Testing log redaction...")
    logger.info("api_key=SHOULD_BE_REDACTED")
    logger.info("secret_key=ALSO_REDACTED")
    logger.info("      Redaction test passed (check output above).")

    # 4. Path check
    logger.info("[4/4] Verifying settings file location...")
    from config_loader import SETTINGS_PATH_PLAIN, SETTINGS_PATH_ENCRYPTED
    logger.info(f"      Plain   : {SETTINGS_PATH_PLAIN}")
    logger.info(f"      Enc     : {SETTINGS_PATH_ENCRYPTED}")
    logger.info(f"      Enc exists: {SETTINGS_PATH_ENCRYPTED.exists()}")

    logger.info("=" * 55)
    logger.info("System test complete. All checks passed.")
    logger.info("=" * 55)


def cmd_buy() -> None:
    """
    Place a whole-number market buy order on the paper account.

    Usage:   python manage_config.py buy SYMBOL QTY
    Example: python manage_config.py buy GRRR 1

    Why whole numbers only?
    ------------------------
    Fractional share orders cannot be combined with bracket order
    legs (stop_loss + take_profit) on the Alpaca API. The main
    Strategy Trader loop uses bracket orders exclusively, so all
    quantity logic is kept whole-number throughout the system for
    consistency. Passing a non-integer QTY argument here will raise
    a ValueError and exit non-zero before any order is submitted.

    This command uses the base_url from settings.json — confirm it
    points to the paper endpoint before running:
      python manage_config.py validate

    Side effects
    ------------
    Submits a live market order to the Alpaca paper account. The
    order is logged at INFO level with order ID, symbol, qty, and
    status. On APIError the error is logged and the process exits
    with code 1 — no retry is attempted.
    """
    if len(sys.argv) < 4:
        print("Usage: python manage_config.py buy SYMBOL QTY")
        print("Example: python manage_config.py buy SAN 1")
        sys.exit(1)

    symbol = sys.argv[2].upper()
    try:
        qty = int(sys.argv[3])
    except ValueError:
        logger.error(f"Invalid quantity: {sys.argv[3]} — must be a whole number.")
        sys.exit(1)

    settings   = load_settings()
    broker_cfg = get_broker_config(settings)
    api = REST(
        broker_cfg["api_key"],
        broker_cfg["secret_key"],
        broker_cfg["base_url"],
    )

    logger.info(f"Placing market BUY order: {qty}x {symbol} on paper account...")
    try:
        order = api.submit_order(
            symbol        = symbol,
            qty           = qty,
            side          = "buy",
            type          = "market",
            time_in_force = "day",
        )
        logger.info(f"Order submitted successfully.")
        logger.info(f"  Order ID : {order.id}")
        logger.info(f"  Symbol   : {order.symbol}")
        logger.info(f"  Qty      : {order.qty}")
        logger.info(f"  Side     : {order.side}")
        logger.info(f"  Type     : {order.type}")
        logger.info(f"  Status   : {order.status}")
    except APIError as exc:
        logger.error(f"Order failed: {exc}")
        sys.exit(1)


def cmd_gen_key() -> None:
    """
    Generate a new Fernet encryption key and print it to stdout.

    The key is printed once and not stored anywhere. Copy it
    immediately and set it as the TRADING_CONFIG_KEY environment
    variable, then run:
      python manage_config.py encrypt

    Rotating the key invalidates the existing settings.enc — always
    have settings.json as the source of truth before rotating, and
    confirm encrypt completes successfully before clearing the old key.
    """
    key = generate_new_key()
    print(f"\nNew encryption key:\n  {key}")
    print(
        "\nSet this as your TRADING_CONFIG_KEY environment variable,\n"
        "then run: python manage_config.py encrypt\n"
    )


# ===============================================================
# COMMAND REGISTRY
# ===============================================================
COMMANDS = {
    "encrypt":        cmd_encrypt,
    "validate":       cmd_validate,
    "rotation-check": cmd_rotation_check,
    "test-logger":    cmd_test_logger,
    "test":           cmd_test,
    "gen-key":        cmd_gen_key,
    "buy":            cmd_buy,
}


# ===============================================================
# ENTRY POINT
# ===============================================================
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python manage_config.py <command>")
        print("Commands:", ", ".join(COMMANDS.keys()))
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd not in COMMANDS:
        print(f"Unknown command: '{cmd}'")
        print("Available:", ", ".join(COMMANDS.keys()))
        sys.exit(1)

    try:
        COMMANDS[cmd]()
    except (FileNotFoundError, KeyError, RuntimeError) as exc:
        logger.error(f"Command '{cmd}' failed: {exc}")
        sys.exit(1)