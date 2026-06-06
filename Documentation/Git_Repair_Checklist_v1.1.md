<p align="center">
  <img src="images/strategy_trader_logo.png" alt="Strategy Trader logo" width="300">
</p>

# Git Repair Checklist v1.1

**Owner:** Ken · **Disk target:** `Alpaca_Trader.py` **v2.22.33**  
**Agent moratorium:** Ken runs all Git commands; agents do not.

---

## 0. Preconditions

- [ ] Close Cursor/Word on repo (unlock files).
- [ ] Confirm disk: `findstr "VERSION" Alpaca_Trader.py` → **2.22.33**
- [ ] Paper VM trader can stay running; **avoid** editing files VM is using during steps 4–6 (or stop VM trader briefly).
- [ ] Live lane: no `git` in `Strategy_Trader_Live` until step 7 — work in **paper repo** only until then.

---

## 1. Pre-check

```powershell
cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
git status
```

Expect: repo info (not “not a git repository”).

---

## 2. Full backup

```powershell
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$dest = "..\Strategy_Trader_Backups\repair_$ts"
New-Item -ItemType Directory -Path $dest -Force
robocopy . $dest /E /XD .git __pycache__ .venv /XF *.pyc
"VERSION=$(findstr VERSION Alpaca_Trader.py)" | Out-File "$dest\manifest.txt"
```

Backup **Trading\paper** and **Trading\live** secrets separately (usually outside repo).

---

## 3. Repair branch (do not checkout trader file from old HEAD)

```powershell
git update-index --no-skip-worktree Alpaca_Trader.py
git checkout -b repair-main-v2.22.33
```

**Never:** `git checkout -- Alpaca_Trader.py` or `git restore Alpaca_Trader.py`

---

## 4. Stage (review before commit)

```powershell
git status
git add Alpaca_Trader.py alpaca_data.py Dashboard/ Scripts/ Live/ deploy.py test_suite.py session_review.py dashboard_account_tests.py dashboard_account_contract.py
git status
```

- `.gitignore` excludes `.env`, `trades.db`, `orders.csv` — **verify** nothing under `Trading\` with secrets is staged.
- If `git add -A`, inspect `git status` line-by-line before commit.

---

## 5. Commit snapshot

```powershell
git commit -m "Rebuild main from disk v2.22.33"
git tag v2.22.33-repair
```

---

## 6. Merge into main (required — repair branch alone is not enough)

```powershell
git checkout main
git merge repair-main-v2.22.33
git log -1 --oneline
```

Confirm `VERSION` in last commit matches **2.22.33**.

---

## 7. Tests (paper repo)

```powershell
py test_suite.py
py session_review.py
```

---

## 8. Repair live branch

```powershell
git checkout live
git reset --hard repair-main-v2.22.33
```

Does **not** overwrite live `.env` / keys in `Strategy_Trader_Live` — only Git tree.

Sync worktree:

```powershell
cd "..\Strategy_Trader_Live"
git checkout live
git pull   # or reset to match remote after you push — Ken manual only
```

Re-apply **live-only** config: `TRADING_ENV=live`, live keys, `ALPACA_STRATEGY_OFFSET=0`.

---

## 9. Hooks (correct installer)

```powershell
cd "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
powershell -ExecutionPolicy Bypass -File Scripts\install_git_safety_hooks.ps1
```

**Not** `Scripts\hooks\` — that path does not exist.

---

## 10. Verify clean

```powershell
git status
```

Expect: clean working tree (or only intentional untracked runtime files).

---

## 11. Optional promote

```powershell
powershell -ExecutionPolicy Bypass -File Scripts\safe_promote_to_live.ps1
```

Only after steps 1–10 pass.

---

## Weekend map (Sat–Sun)

| Block | Task |
|-------|------|
| Sat AM | §0–2 backup |
| Sat PM | §3–7 repair + merge main + tests |
| Sun AM | §8 live branch + `_Live` sync |
| Sun PM | §9–11 hooks + optional promote |

---

## Refs

- `Live/GIT_AGENT_MORATORIUM.md`
- `Live/SAFE_GIT_PROMOTE.md`
- `Documentation/Strategy_Trader_Risk_Repair_Promotion_Framework.pdf`
