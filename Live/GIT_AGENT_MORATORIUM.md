# Agent git moratorium

| Field | Value |
|-------|--------|
| **Issue ID** | FIND-001 |
| **Incident date** | **2026-05-21** |
| **Moratorium effective** | **2026-05-23** (Ken) |
| **Status** | **Active** — agent must not use git until a solution prevents repeat loss |

---

## What happened (2026-05-21)

**Cursor** (agent session) ran **`git checkout`** on `Alpaca_Trader.py` while:

- **Disk (production):** `Alpaca_Trader.py` **v2.22.x** (uncommitted working code)
- **Git `main` HEAD:** **v2.13.9** (stale commit)

**Cursor running the checkout** replaced the live engine file with the old committed version. Uncommitted work was **almost lost**. Recovery used **Cursor local history** and copies from `Strategy_Trader_Live` (restored to **v2.22.18+**).

**Root cause:** Git history does not match the trader you run. Any path checkout on that file is destructive.

---

## Why agent git is banned (2026-05-23) — Ken

1. **Cursor ran checkout** (2026-05-21) despite safeguards — zero-risk policy was **not implemented in practice**.
2. **Agent could not solution git promotion** — use high-risk path (file copy + restart/deploy) instead of git promote until fixed.
3. **No git until solutioned** — prevent **Cursor** causing major disruption again.

Ken may still use git manually. The ban applies to **Cursor agents** on this repo.

---

## Allowed while moratorium is active

| Action | Who |
|--------|-----|
| Copy named files paper → `Strategy_Trader_Live`, restart trader | Ken asks agent |
| `py deploy.py` + S3 / version checks | Per `live-lane.mdc` |
| `py session_review.py`, Trade Analyzer, monitor vs Alpaca | Agent |

## Not allowed (agent)

- Any git command (`checkout`, `restore`, `reset`, `merge`, `commit`, `push`, …)
- `Scripts\safe_promote_to_live.ps1` or `main`→`live` git promote
- Suggesting git promote as the next step

**Exception:** Ken gives one **exact** read-only command in the same message (e.g. `git log -1`).

---

## Lifting the moratorium

Close when Ken approves a **solution** that prevents agent-caused file loss. Until then:

- Rules: `.cursor/rules/git-promote-safety.mdc`
- TODO: `TODO_master.md` → **MAJOR RISK — GIT / agent**
- Future git promote (when lifted): `Live/SAFE_GIT_PROMOTE.md`, `Live/PROMOTE_CHECKLIST.md`

---

## References

- `Documentation/AGENT_BEST_PRACTICES.md` — never checkout trader
- `Documentation/Strategy_Trader_Zero_Risk_Code_Promotion_Policy.pdf` — intended process (not active for agents until solutioned)
- `TODO_master.md` — FIND-001 row under session review findings
