"""
Update paper lane Alpaca API keys and re-encrypt settings.

Usage (PowerShell — paste keys locally, do not commit):
  $env:ALPACA_API_KEY = "PK..."
  $env:ALPACA_SECRET_KEY = "..."
  py Scripts\update_paper_broker_keys.py

Verifies equity > $50,000 before writing settings.enc.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PAPER_DIR = Path(os.environ.get("TRADING_ROOT", r"C:\Users\devuk\OneDrive\Coding Projects\Trading")) / "paper"
SETTINGS_JSON = PAPER_DIR / "settings.json"
MIN_EQUITY = 50_000.0
EXPECTED_PAPER_ACCOUNT = "PA3WHHNVWWQA"


def main() -> int:
    key = os.environ.get("ALPACA_API_KEY", "").strip()
    secret = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    if not key or not secret:
        print("Set ALPACA_API_KEY and ALPACA_SECRET_KEY in the environment.", file=sys.stderr)
        return 1

    from alpaca_trade_api.rest import REST

    ac = REST(key, secret, "https://paper-api.alpaca.markets").get_account()
    equity = float(ac.equity)
    acct = str(ac.account_number)
    print(f"Probe OK: account={acct} equity=${equity:,.2f}")
    if acct != EXPECTED_PAPER_ACCOUNT:
        print(
            f"Refusing update: account {acct} is not {EXPECTED_PAPER_ACCOUNT}. "
            "Use API keys for the WQA ~$100k paper account only.",
            file=sys.stderr,
        )
        return 1
    if equity < MIN_EQUITY:
        print(
            f"Refusing update: equity ${equity:,.2f} < ${MIN_EQUITY:,.0f}. "
            f"Use API keys for {EXPECTED_PAPER_ACCOUNT} (~$100k paper).",
            file=sys.stderr,
        )
        return 1

    if not SETTINGS_JSON.is_file():
        print(f"Missing {SETTINGS_JSON}", file=sys.stderr)
        return 1

    data = json.loads(SETTINGS_JSON.read_text(encoding="utf-8"))
    data["broker"] = {"api_key": key, "secret_key": secret}
    SETTINGS_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Updated {SETTINGS_JSON}")

    sys.path.insert(0, str(REPO))
    os.environ["TRADING_SETTINGS_DIR"] = str(PAPER_DIR)
    from config_loader import encrypt_settings_file, refresh_settings_path_globals

    refresh_settings_path_globals()
    encrypt_settings_file()
    print(f"Wrote {PAPER_DIR / 'settings.enc'}")
    print("Done. Restart paper: Start_trader.cmd paper")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
