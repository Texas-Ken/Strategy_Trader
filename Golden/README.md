# Golden copies — approved fallback base

Golden holds **read-only snapshots** of Ken-approved trader files (paper and live).

**Roles:** the agent edits paper (N+1) or live worktree. Ken approves changes and runs `--approved` commands. Golden is the fallback base the agent compares against or restores from before applying the next incremental change.

| Engine | Source tree | Command |
|--------|-------------|---------|
| Paper Alpaca | `Strategy_Trader` | `py Scripts/update_golden_copy.py alpaca --approved` |
| Paper Schwab | `Strategy_Trader` | `py Scripts/update_golden_copy.py schwab --approved` |
| **Live Alpaca** | `Strategy_Trader_Live` | `py Scripts/update_golden_copy.py alpaca_live --approved` |
| **Live Schwab** | `Strategy_Trader` | `py Scripts/update_golden_copy.py schwab_live --approved` |
| **Ops monitor** | `Strategy_Trader` | `py Scripts/update_golden_copy.py ops_monitor --approved` |
| **CMA / ARC fleet** (038·418·871 + Ops) | `Strategy_Trader` | `py Scripts/update_golden_copy.py cma_fleet --approved` |

| Step | Who | Command |
|------|-----|---------|
| Check drift | agent or Ken | `py Scripts/verify_golden_copy.py all` |
| Restore all | Ken `--approved` | `py Scripts/restore_from_golden.py alpaca_live --approved` |
| Deploy engines → live | Ken / agent | `py Scripts/deploy_modular_to_live.py` |
| New approved base | Ken `--approved` | `py Scripts/update_golden_copy.py <engine> --approved` |

**What gets snapshotted:** everything in `Golden/<engine>/MANIFEST.json`, plus the **versioned engine file** named in each `ACTIVE.json`, and (live) the `engines/` MOD-000 package.

Files under `Golden/*/files/` are locked read-only after update.  
Paper Alpaca golden is not the live golden — use `alpaca_live` for `Strategy_Trader_Live`.

See `Traders/README.md` and `Documentation/TRADER_MODULAR_SPEC_v1.md`.
