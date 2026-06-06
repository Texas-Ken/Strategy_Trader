"""Paper VM directory layout — ops scripts never live in Strategy_Trader."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"C:\StrategyTrader")
REPO = ROOT / "Strategy_Trader"
PAPER = ROOT / "Trading" / "paper"
SETUP = ROOT / "Setup"
INBOUND = ROOT / "inbound"
DEPLOY_ZIP = INBOUND / "StrategyTrader-vm-deploy.zip"
KEYS_ZIP = INBOUND / "VM_KEY_BUNDLE.zip"
