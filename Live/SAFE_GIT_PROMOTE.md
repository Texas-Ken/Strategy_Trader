# Safe git promote (mandatory)

**The May-2026 incident:** `git checkout` on `Alpaca_Trader.py` replaced **v2.22.x** on disk with an old committed **v2.13.9**. Uncommitted work was almost lost.

## Yes / no

| Question | Answer |
|----------|--------|
| Are rules enough alone? | **No** |
| Is there a enforced script? | **Yes** — `Scripts\safe_promote_to_live.ps1` |

## Required steps (Ken or agent)

1. **Commit all source on `main`** (trader, dashboards, `deploy.py`, `Live/`, tests).  
   Do **not** commit `.env`, `settings.enc`, `*.csv`, `trades.db`, `schwab_token.json`.

2. Run **only** this promote command from `Strategy_Trader`:

```powershell
powershell -ExecutionPolicy Bypass -File Scripts\safe_promote_to_live.ps1
```

Optional tag suffix: `-TagSuffix v2.22.27`

3. Backups land in:  
   `..\Strategy_Trader_Backups\promote_YYYYMMDD_HHMMSS\`  
   (trader copies + `critical/` snapshot + `manifest.txt`)

## What the script blocks

- Any **uncommitted** `git status` on `main`
- **Disk `VERSION` ≠ `VERSION` in last commit** on `Alpaca_Trader.py`
- (By policy) never runs `git checkout -- Alpaca_Trader.py`

## Enforcement (not text)

1. **Git hook** — run once: `powershell -File Scripts\install_git_safety_hooks.ps1`  
   Blocks **file/path** `git checkout` (the May-2026 failure mode).

2. **Cursor hook** — `.cursor/hooks.json` + `block-destructive-git.ps1`  
   Blocks agent shell: `checkout`/`restore`/`reset` on `Alpaca_Trader.py`, `reset --hard`, `checkout --` paths.

3. **Promote script** — `safe_promote_to_live.ps1` (dirty tree + VERSION gate + backup).

## Forbidden forever

```powershell
git checkout -- Alpaca_Trader.py
git restore Alpaca_Trader.py
git reset --hard
```

Branch checkout (`git checkout live`) is OK **only inside the safe script** after a clean commit.

## Why the agent said "partly" (misleading)

That answer treated **Cursor rules + checklist** as safeguards. They are **policy only** — nothing stops `git checkout Alpaca_Trader.py` or a promote on a **dirty** tree.

**Correct yes/no:** Are safeguards in place? **No** until `main` is committed and `Scripts\safe_promote_to_live.ps1` completes. **Yes** after that script run (it blocks dirty main, VERSION mismatch, and never path-checkouts the trader).

Disk can show **2.22.27** while git HEAD is still **2.13.x**; that is not "promoted," it is **uncommitted work at risk**.

## Legacy script

`Live\sync_live_from_main.ps1` forwards to `Scripts\safe_promote_to_live.ps1`. Do not use old manual merge steps without the safe script.
