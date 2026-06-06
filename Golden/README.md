# Golden copies — see Traders/README.md for versioned layout.

Active traders live under `Traders/{alpaca|schwab}/{paper|live}/` with `ACTIVE.json`.

| Engine | Paper launcher | Live launcher |
|--------|----------------|---------------|
| Alpaca | `Paper_Alpaca_Trader.py` | `Live_Alpaca_Trader.py` (live worktree) |
| Schwab | `Paper_Schwab_Trader.py` | `Live_Schwab_Trader.py` |

Update golden after Ken-approved register: `py Scripts/update_golden_copy.py alpaca --approved`
