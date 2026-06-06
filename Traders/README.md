# Versioned traders (Paper N+1 / Live N)

| Lane | Launcher | Active registry |
|------|----------|-----------------|
| Alpaca paper | `Paper_Alpaca_Trader.py` | `Traders/alpaca/paper/ACTIVE.json` |
| Alpaca live | `Live_Alpaca_Trader.py` (live worktree) | `Strategy_Trader_Live/Traders/alpaca/live/ACTIVE.json` |
| Schwab paper | `Paper_Schwab_Trader.py` | `Traders/schwab/paper/ACTIVE.json` |
| Schwab live | `Live_Schwab_Trader.py` / `run_schwab_trader.cmd` | `Traders/schwab/live/ACTIVE.json` |

Versioned files: `{Paper|Live}_{Alpaca|Schwab}_Trader_v{version}_{YYYYMMDD_HHMMSS}.py`  
Older actives move to `archive/` on register.

**Register (Ken --approved):** `py Scripts/register_trader_version.py alpaca paper --approved`  
**Promote Alpaca live:** `py Scripts/promote_alpaca_to_live.py --approved`  
**Shortcuts:** `powershell -File Scripts/create_trader_shortcuts.ps1`

Compat: `Alpaca_Trader.py` and `schwab_trader_engine.py` are launch shims only.
