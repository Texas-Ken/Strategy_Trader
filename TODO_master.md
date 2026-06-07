# Strategy Trader — TODO_master

**Single source of truth** for all project todos.

**Last updated:** 2026-06-07 (next-week block: blend watchlist git + ops)

**Supersedes:** `1_List_May_15.txt`, `1_List_May_15_v4.txt`,
`Documentation/strategy_trader_todo.txt`, todo block in `Documentation/SESSION_NOTES.md`,
`Documentation/Strategy_Trader_Business_Scaling_TODO.md`,
`Documentation/Strategy_Trader_Operational_Tasks.csv` (mirrored below), session handoff lists.

**Update rule:** Edit this file only. Session narrative → `Documentation/SESSION_NOTES.md`.
Legacy copies → `Archive/TODO_legacy/`. Other inactive files → `Archive/README.md`.

---

## MAJOR RISK — GIT / agent (P0 — moratorium **LIFTED 2026-06-06**)

**Status:** **CLOSED** — Ken lifted moratorium. Agent git allowed with mandatory safeguards (FIND-001).

| Risk | Impact | Mitigation |
|------|--------|------------|
| Path checkout on trader | Wipe disk engine vs HEAD | Hooks + rules forbid; versioned `ACTIVE.json` layout |
| Uncommitted promote | Loss on merge/checkout | `safe_promote_to_live.ps1` blocks dirty tree |
| Paper → live drift | Wrong lane / version | `promote_alpaca_to_live.py --approved` + `PROMOTE_CHECKLIST.md` |

**Promote paths:** `Scripts/safe_promote_to_live.ps1` (git) · `Scripts/promote_alpaca_to_live.py --approved` (live engine copy).

**Refs:** `Live/GIT_AGENT_MORATORIUM.md`, `Live/SAFE_GIT_PROMOTE.md`, `.cursor/rules/git-promote-safety.mdc`.

---

## P0 — Agent accountability (Ken 2026-05-27)

**Risk:** Cursor/agent changes are **blocking go-live trust** — wrong layer edits, false “fixed,” live/paper drift, unapproved ops churn. **Ken:** agents do not ship trader/live without explicit written approval per change.

**Summary (unauthorized or unapproved — see refs):**

| When | What went wrong |
|------|----------------|
| **2026-05-21** | `git checkout` on `Alpaca_Trader.py` — disk **v2.22.x** → git **v2.13.9** (`FIND-001`) |
| **2026-05-25** | **v2.22.30** trader + dashboard for **display**; polluted paper S3; false green gates (~2h) |
| **2026-05-26** | **`.strategy_trader.lock`** (Ken **did not approve**); VM zip missing `trader_contract.py`; launcher/guard/hotfix churn → **moratorium** |
| **2026-05-26–27** | **v2.23.x** on live (~$995): sizing/lockout/PDT + **no EOD flatten** under $25k — large behavior change; copy/restart runbook failed once (live on **2.22.33** until manual copy) |
| **Ongoing** | Agent claimed paper “UTC logs” vs **CT** — same code, VM timezone; **misled operator** (not a code change) |

**Not a trader change:** log prefix = Windows local time; `[UTC]` market line + `bar=+00:00` = long-standing.

### Open — agent process (P0)

- [ ] **PROC-AGENT-001** — **Trader edit gate:** no `Alpaca_Trader.py` unless Ken names **execution** bug + approves in chat; cite `no-trader-changes-for-display.mdc`
- [ ] **PROC-AGENT-002** — **Live copy gate:** before any live start — log must show target `VERSION`, lane `TRADING_ENV=live`, path `Strategy_Trader_Live\`; agent prints checklist, Ken confirms
- [ ] **PROC-AGENT-003** — **No false “fixed”:** any P/L/feed claim = paste `activity_log` FIFO or broker table for date/lane
- [ ] **PROC-AGENT-004** — **Ops moratorium:** no new `Scripts/*` launcher/guard/hotfix without Ken exact ask (`CLOSED_ISSUES_2026-05-26.md`)
- [x] **PROC-AGENT-005** — **Git moratorium lifted** Ken **2026-06-06** — `git-promote-safety.mdc`, golden, `safe_promote_to_live.ps1` ACTIVE.json gate

### Open — Ken decisions (P0)

- [ ] **LIVE-ENGINE-001** — **Live engine baseline:** keep **v2.23.2** vs **revert live to v2.22.33** (file copy, restart) — Ken decides after review
- [ ] **LOG-002** — **Unified log timezone** (optional): e.g. all lines `America/Chicago` + suffix — **Ken picks TZ**; dashboard + tests if changed
- [ ] **AGENT-AUDIT-001** — Ken review: full mistake list § **Agent mistakes (2026-05-25)** below + this section; update when new incident

**Refs:** `Documentation/CLOSED_ISSUES_2026-05-26.md`, `Documentation/VM_STARTUP_INCIDENT_2026-05-26.md`, `Documentation/AGENT_BEST_PRACTICES.md`, `ISSUE-20260525-01`, `Live/GIT_AGENT_MORATORIUM.md`

---

## Promotion timeline

| Phase | Window | Status |
|-------|--------|--------|
| Shake-out | May 13–18 | Done |
| Control | May 19–30 | **Reframed** — see **Paper lane role** below |
| Live promotion | ~Jun 2+ | Future |

### Paper lane role (Ken 2026-05-26 PM)

**Change:** Paper is **no longer** the sole “controlled” proving path for go-live. It is **additional unit / integration testing** in a production-like host (AWS VM) because **Cursor/agents cannot reliably analyze change impact** on the `Alpaca_Trader.py` monolith before merge.

| Lane | Role |
|------|------|
| **Paper VM** | Catch regressions (version, S3 feed, Schwab bars, dashboard contract); hotfix via **S3 zip + APPLY_HOTFIX.bat** (no agent git) |
| **Live (local)** | Real-money decision lane; Ken verifies behavior |
| **Agent** | Dashboard/tests OK; **do not** treat paper green alone as “safe to promote live” without Ken review |

**Paper symbols (watchlist):** UPXI, RDW, SOBR, RXT, NOK, ASST, PIII — formal-test history CDXS, BLZE, MARA (audit / repair script only)

### Decision ladder (single path — Ken, 2026-05-21)

**Not done.** Strategy (signals) treated as sound; **code, operations, and process** must prove execution.

1. **Now:** One path only — paper `Alpaca_Trader` + scheduler + dashboard + Alpaca verification. **No** parallel Schwab build-out while this runs.
2. **Fail criterion:** Cannot protect **$1+** unrealized on a trade (TP or ratchet stop on Alpaca, no naked position, no manual `unwind` to save a winner) — or repeat of CDXS-class improper execution.
3. **If fail:** **Schwab/TOS** — stabilize trading there (manual/brackets per `thinkorswim/`). **Pause** Python execution automation.
4. **After Schwab stable:** Decide separately whether to pursue automation again with **another AI/tool** — not Cursor-on-monolith by default.

---

## Session log — 2026-05-26 PM (paper VM + dashboard)

| What | Detail |
|------|--------|
| **Problem** | Paper “broken” = VM still **v2.22.31**; site dashboard **v2.0.114**; poor labels (“since reset”, gray session P/L) |
| **VM hotfix** | Built `Temp/StrategyTrader-VM-HOTFIX.zip` → S3 `deploy/StrategyTrader-VM-HOTFIX.zip`; Ken RDP: download + **APPLY_HOTFIX.bat** (9 files) |
| **VM trader** | **v2.22.33** confirmed: `alpaca_data` **v1.0.1**, **Stale exit OFF**, **Paper live price 5s**, ratchet poll **5s**, S3 upload OK |
| **Hotfix verify** | AWS CLI `NoCredentials` in key verify — **benign**; trader uses `Trading\paper\aws_credentials.cmd` at start |
| **Dashboard deploy** | **v2.0.120** then **v2.0.121** — `py deploy.py dashboard`, 36 tests, CloudFront verified |
| **UI v2.0.121** | **Realized (before today)** + session day **green/red**; removed **Sells (unsettled)** tag; cumulative label uses **since May 20** when no split |
| **Trader (Ken-approved)** | **v2.22.32** live-price poll + entry verify; **v2.22.33** paper **CLOSED_STALE** off (EOD flatten unchanged) |
| **Manifest** | `Scripts/vm_copy_manifest.txt` + `vm_hotfix_manifest.txt` include `Alpaca_Trader.py`, `alpaca_data.py` |

---

## Closed — 2026-05-26 (see `Documentation/CLOSED_ISSUES_2026-05-26.md`)

| ID | Summary | Status |
|----|---------|--------|
| **DASH-20260526-01** | Live dashboard SYMBOLS → UPXI…PIII | **closed** · live **v2.0.83+** |
| **DASH-20260526-02** | Off-hours signal scan: `mergeSignalsFeed` paper **v2.0.116+** | **closed** |
| **DASH-20260526-03** | Realized wording + session P/L color + drop **(unsettled)** | **closed** · paper **v2.0.121** deployed |
| **OPS-20260526-01** | Schwab Enddate / `schwab_data` **v1.0.7** | **closed** |
| **OPS-20260526-02** | VM `trader_contract.py` missing | **closed** |
| **OPS-20260526-03** | Stale lock file / process guard | **closed** |
| **OPS-20260526-04** | `Start_trader` live **cd** → `Strategy_Trader_Live` | **closed** |
| **OPS-20260526-05** | Paper VM trader running | **closed** |
| **OPS-20260526-06** | Live trader running (Ken log 05:23 ET) | **closed** |
| **OPS-20260526-07** | VM version drift **v2.22.31** → **v2.22.33** via S3 hotfix zip | **closed** 2026-05-26 PM |
| **TRADER-20260526-01** | Paper stale intraday exit off (`PAPER_STALE_EXIT_ENABLED=False`) | **closed** · **v2.22.33** on VM |
| **TRADER-20260526-02** | Paper 5s Alpaca last-trade poll + entry live verify | **closed** · **v2.22.32–33** on VM |

**Tabled / open:**

- [x] **TAB-20260526-01** — ~~Trader signal republish~~ **cancelled**
- [x] **TAB-20260526-02** — Session-day P/L line color + clearer realized split — **v2.0.121** (empty `activity_log` still feed truth)
- [~] **TAB-20260526-03** — VM hotfix: **S3 zip + APPLY_HOTFIX** documented; full automation still open
- [x] **TAB-20260526-04** — WB + audit merge — **v2.0.120+** deployed
- [ ] **TAB-20260526-05** — Go/No-Go paper column **`Paper 5/26–5/29`** (3-symbol eval) — dashboard only
- [ ] **TAB-20260526-06** — **Change-impact process:** paper = unit-test lane; agent must not claim full impact analysis on trader edits (see **Paper lane role**)
- [ ] **TRADER-20260603-01** — **Alpaca PDT → intraday margin (live June 4):** by **June 3** update `Alpaca_Trader.py` — review `LIVE_PDT_SWING_MODE`, `LIVE_PDT_MAX_DAYTRADES`, `daytrade_count` / `pattern_day_trader` (deprecated API); decide re-enable live EOD flatten vs keep overnight; remove/adjust `BLOCKED_PDT`; test + copy `Strategy_Trader\Alpaca_Trader.py` → `Strategy_Trader_Live\Alpaca_Trader.py`; restart live. Ref: Alpaca User Protection / June 4 intraday margin blog.
- [x] **ALPACA-EXPOSURE-001** — **Max deployed = 40% of equity** (Schwab parity): fixed $400 replaced with **40% of working balance** on paper **2.23.25** + live **2.23.15** (Ken approved 2026-06-06). Feed `max_deployed_notional` is dynamic per upload.

**Alpaca paper v2.23.19 vs live v2.23.11 — promote parity (Ken 2026-06-06):**

| Patch | Paper | Live (authoritative) | Promote? |
|-------|-------|----------------------|----------|
| **2.23.12** EOD loop | Stays running after post-close audit (VM/paper) | **Exits after audit** | **No** — intentional lane split |
| **2.23.13–16** quiet console | Paper-only quiet logging | Live pulse/scan logging (authoritative) | **Closed** — paper **2.23.21** reverted to live parity (Ken 2026-06-06) |
| **2.23.14** throttled S3 log + deduped errors | Paper-only | Live logs each upload | **Closed** — included in 2.23.21 revert |

**2.23.13–16 do not conflict with live EOD exit** — they were console-only.

| Patch | Paper | Live | Status |
|-------|-------|------|--------|
| **2.23.18** shortable checks | Startup list + pre-trade gate + no email on non-shortable | Same | **Closed** — paper **2.23.23**, live **2.23.13** |
| **2.23.19** REG/TAF/CAT fees + feed fields | `regulatory_fees_*`, `daily_change`, `alpaca_equity`; realized P/L net of fees | Same (dashboard P/L math) | **Closed** — paper **2.23.19+**, live **2.23.14** |
| **2.23.17** paper sizing | Alpaca equity for sizing (not $1k in engine) | Alpaca equity | **Closed** — paper **2.23.22** |
| **Paper $1k display** | Dashboard/site only | N/A | **Closed** — dashboard **2.0.135** + index **1.0.6** deployed; trader unchanged |
| **ALPACA-EXPOSURE-001** | 40% max deployed | Same | **Closed** — paper **2.23.25**, live **2.23.15** |

**Paper 2.23.25 / Live 2.23.15:** Alpaca equity sizing, shorts no-VWAP, shortable + fee feed complete, 40% deploy cap. **Display:** dashboard/site ~$1k framework; engine ~$99k WQA on paper.

**Release notes (2026-06-06):** `Documentation/SESSION_NOTES.md` · `Live/PROMOTE_CHECKLIST.md` §9 · `Web/RELEASE_v1.0.6.md`

### Versioned trader layout — downstream impacts (Ken 2026-06-06)

| Area | Break | Root cause | Fix |
|------|-------|------------|-----|
| **Backtest scripts** | Fail or hang 4+ min | `Alpaca_Trader.py` shim loads full paper engine; `settings.enc` token_path pointed at missing root `schwab_token.json`; `TRADING_ENV` prompt when TTY; `patch("Alpaca_Trader.get_total_exposure")` misses `_alpaca_paper_impl` → live `list_positions()` in sim loop | `Backtest/backtest_env.py` bootstrap + dual patch + broker stub |
| **test_suite** | Import still works | Shim `_merge_impl()` at import; tests patch `Alpaca_Trader.*` | OK today — monitor if tests patch wrong module |
| **Live worktree** | Separate `Traders/alpaca/live/` ACTIVE | By design | Promote gate only |
| **VM / shortcuts** | Must use `Paper_Alpaca_Trader.py` / registry | Old `python Alpaca_Trader.py` is shim | Restart + launcher docs |

**Deployed (2026-05-26 PM):** paper dashboard **v2.0.121** · VM trader **v2.22.33**.

---

## Issue log — 2026-05-22 session (all resolved unless noted)

| ID | Symptom | Root cause | Fix | Status |
|----|---------|------------|-----|--------|
| **ISSUE-20260522-01** | Working balance ~$605; realized −$394 at startup | Trader/dashboard used cash-flow fill sums, not FIFO closed trips | Trader **v2.22.24** `get_realized_pl_since_reset`; dashboard ignores stale `realized_pl_since_reset` when `activity_log` present (**v2.0.96**) | **resolved** |
| **ISSUE-20260522-02** | Framework card ~$606 while top cards ~$1,003 | Framework card used offset formula, not same snapshot as Working Balance | **v2.0.98** `renderFramework` + `paperSessionSnapshot` | **resolved** |
| **ISSUE-20260522-03** | Open positions: Entry/Current both $7.42 but P/L −$0.14 | P/L % from price delta vs 2-decimal display; broker `unrealized_pl` correct | **v2.0.100** / live **v2.0.62**: `positionPlPct` from `unrealized_pl`/cost; `fmtPrice` display-only | **resolved** |
| **ISSUE-20260522-04** | “Lag” then self-corrects | `data.json` publish ~60s; display rounding — not trader math | Dashboard snapshot age label; **no** trader mid-loop S3 refresh (Ken: trader last) | **resolved** |
| **ISSUE-20260522-05** | Live dashboard **No data** / NO LIVE FEED while trader running | `renderSignals`: `spike` used before `const spike` (TDZ → catch) | Live dashboard **v2.0.63** — reorder declarations | **resolved** |
| **ISSUE-20260522-06** | `Strategy_Trader_Live` behind paper | Worktree not promoted after paper fixes | File sync: trader **2.22.24**, `live-dashboard` **2.0.63**, `run_trader.cmd`, contracts | **resolved** |
| **ISSUE-20260522-07** | Agent drafted trader **v2.22.25** ratchet S3 refresh for dashboard | Wrong layer — display/feed issue | **Reverted**; trader stays **v2.22.24** | **resolved** |
| **ISSUE-20260522-08** | Live `live-data.json` stale (v2.22.21) before session | Live trader not started on new build | Ken ran `run_trader.cmd live` — feed **v2.22.24**, flat $1k, dashboard **LIVE · MARKET OPEN** | **resolved** |
| **ISSUE-20260522-09** | Paper 2 open positions at go-live time (BLZE long, CDXS short) | Normal session state | No fix required; live lane separate keys/S3 | **accepted** |

**Deploys today:** paper dashboard **v2.0.100**; live dashboard **v2.0.61→2.0.63**. **Tests:** `dashboard_account_tests.py` 22 passed on deploy.

**Process note (Ken):** Do not modify `Alpaca_Trader.py` for dashboard-only bugs; do not repeat completed go-live prep (keys/fund) in checklists.

---

## Dashboard release — 2026-05-22 PM (paper + live, deployed)

**Trader unchanged:** **v2.22.24** (dashboard-only session).

| Site | File | Version (S3) | URL |
|------|------|----------------|-----|
| Paper | `Dashboard/strategy_trader_dashboard.html` | **2.0.107** | https://sweetstrategytrader.com/dashboard.html |
| Live | `Dashboard/live-dashboard.html` | **2.0.75** | https://sweetstrategytrader.com/live-dashboard.html |

**Worktree:** `Strategy_Trader_Live\Dashboard\live-dashboard.html` synced to **2.0.75** on disk.

### What changed (functional)

| Area | Paper + live (same logic) |
|------|---------------------------|
| **Buying Power** | **Overall** + **Current** headline; ledger: Opening, • Buys, • Sells (unsettled), • Shorts (immediate), Open Position (mark P/L on **Current** only) |
| **Working Balance** | Unchanged: Original + Realized + Open pos; live subline **Original** (was Opening) + optional **Today** line |
| **Go / No-Go** | Win rate / R:R / Max DD → **No trades** when zero closed round-trips (not **Not available**); **0 losing trades** when wins-only |
| **Signal scan** | Aligned: gauge, compact metrics, setup line, CROSS pills, held-row wording (paper-style) |
| **Layout** | **Signal scan** row **above** Potential Trade; gates card taller/wider LIVE column; grid `min-width: 0` (fixes live BP clip) |

### Buying Power formulas (dashboard, today ET activity)

| Metric | Formula |
|--------|---------|
| **Overall** | Opening − today buys + today sells (long exit notional) + today shorts (`SELL_SHORT` credits) |
| **Current** | Opening − today buys + **open P/L** (unrealized); **no** intraday sell credit (T+1 / settled view) |
| **Working Balance** | Opening + realized (FIFO since reset) + open P/L — **separate card** |

Buys are **not** subtracted twice: cash leaves on fill; **Open Position** is mark-to-market only.

### Tests + deploy gate

- **`dashboard_account_tests.py`:** **25** scenarios (May21 FIFO, BP ledger, hypothetical $1002/309/510, mock image totals, Playwright cards/gates)
- **`dashboard_gate_contract.py`:** `No trades` when `closed_count == 0`
- **`deploy.py`:** PRE runs tests; `SKIP_LIVE_DASHBOARD_TEST=1` only when live `data.json` CRIT-007 blocked by open shorts without cover in log (ops, not display math)

### Version ladder (this PM)

| Ver | Paper | Live | Note |
|-----|-------|------|------|
| .100/.62 | ✓ | — | Open P/L % broker-based |
| .102–.103 | ✓ | .69–.71 | BP Overall/Current + ledger |
| .104/.72 | ✓ | ✓ | BP card layout fix |
| .105/.73 | ✓ | ✓ | WB **Original**, shared `sessionBuyingPowerLedger` |
| .106/.74 | ✓ | ✓ | Go/No-Go **No trades** |
| .107/.75 | ✓ | ✓ | Signal scan **above** Potential Trade |

### Issue log — PM session

| ID | Symptom | Fix | Status |
|----|---------|-----|--------|
| **ISSUE-20260522-10** | Live BP **Current** clipped at card edge | Same 5-col grid; `overflow:hidden` + nowrap; `min-width:0`, 16px amounts | **v2.0.72 / .104** | **resolved** |
| **ISSUE-20260522-11** | Live Go/No-Go **Not available** / **0.0%** with no closes | `gateWinRateCell` / `gateRrCell` → **No trades** when `closed.length === 0` | **v2.0.74 / .106** | **resolved** |
| **ISSUE-20260522-12** | Paper vs live labels/helpers drift | `sessionBuyingPowerLedger`, `sessionAllowShorts`, **Original** on WB | **v2.0.105 / .73** | **resolved** |
| **ISSUE-20260522-13** | Signal scan below Potential Trade | HTML grid order swapped | **v2.0.107 / .75** | **resolved** |
| **ISSUE-20260522-14** | Ken: paper/live should match except data | Parity pass; theme/banner/data URL still differ by design | **accepted** |

**Ken sign-off (2026-05-22 PM):** gates + layout **looks good**; request Signal scan above Potential Trade — **done**.

---

## Issue log — 2026-05-25 (~2h wasted — paper feed / agent process)

| ID | Symptom | Root cause | Fix / artifact | Status |
|----|---------|------------|----------------|--------|
| **ISSUE-20260525-01** | Paper Fri **2026-05-22** missing on dashboard; `session_review` red then “fixed” but operator feed still empty | Agent shipped **v2.22.30** publish-all + WATCHLIST masking (wrong layer; not execution bug). Unwind **v2.22.31** watchlist-only `activity_log` hides CDXS/BLZE/MARA. Claimed green without showing Fri broker table. | **Reverted** trader/dashboard masking; tests-only green (**99/99**). One-time: `Scripts/repair_paper_data_json_once.py --dry-run` → `Dashboard/data.json.repaired` (Fri FIFO **+$2.18**, 17 legs). **Live lane OK** — do not copy publish-all to live. | **open** — Ken: use repair file or Trade Analyzer for paper history; S3 `data.json` stays watchlist-only until UPXI… trade |
| **ISSUE-20260525-02** | `test_suite.py` SyntaxError (null bytes EOF) | File corruption (~105 `0x00` after `sys.exit`) | Stripped EOF nulls; fixtures: `paper_metrics` patch formal symbols, fill test uses `SYMBOLS[0]` | **resolved** |

**Process (Ken):** No `Alpaca_Trader.py` edits for display/session_review symptoms. Agent must show **lane + date + activity_log FIFO** before “fixed.” **~2h wasted** — document, do not repeat.

### Agent mistakes (2026-05-25 session — full list)

1. **Wrong problem** — Treated missing paper fills / red `session_review` as publish-layer bug; real failures were **`paper_metrics`** + **BLZE fixture vs new `SYMBOLS`** (tests), not trader execution.
2. **Violated hard rule** — Edited `Alpaca_Trader.py` (**v2.22.30**) for display/feed without Ken-approved **execution** bug (`no-trader-changes-for-display.mdc`).
3. **Scope creep** — One change set: trader publish-all, dashboard WATCHLIST masking, contract doc, integration tests, deploy — not minimal single-domain diff.
4. **Skipped objective-conflict** — Did not push back on Option A (pollutes feed, mixes eras, live parity risk) before implementing.
5. **False “fixed”** — Said session_review / unwind succeeded without showing **Fri 2026-05-22 paper FIFO** table from broker truth.
6. **Misleading summary** — “Everything fixed” / green gates while **S3 `data.json`** still empty for paper Fri (watchlist-only publish is correct but operator-visible “broken”).
7. **Did not fix review first** — `session_review` still failed after v2.22.30; only went green after **test-only** patches + `test_suite` EOF repair.
8. **Polluted paper S3 briefly** — **v2.22.30** published **31 rows** (BLZE/CDXS/MARA) into `data.json`; required restart on **v2.22.31** to clean feed.
9. **Live risk** — Deployed live-dashboard masking (**v2.0.80**) and discussed copying publish-all to live; live lane was fine — unnecessary drift.
10. **`session_review.py` label bug** — Contract check prints “Live trader version” while reading **paper** `data.json` (confusing Ken).
11. **One-time tool UX** — Framed **`--upload`** as normal next step; Ken wanted local repair only (`--dry-run`).
12. **Verbose / restated** — Re-explained root cause after Ken already knew; ignored “1 line” / “be concise” requests.
13. **`test_suite.py` corruption** — File gained **~105 null bytes** at EOF during session (SyntaxError); repaired by strip — root cause unproven but blocked all gates.
14. **Symbols confusion** — Slow to clarify: **7 watchlist symbols not removed from code**; missing from **feed** only.
15. **verify-first gaps** — Cited green tests without citing **`activity_log`** rows for the date Ken asked about.
16. **TODO lag** — Did not log incident until Ken asked; **~2h wasted** not tracked when it happened.

- [ ] **DASH-HIST-001** Dashboard **History** activity pill — show pre–watchlist / all Alpaca fills for audit (e.g. Fri 2026-05-22 CDXS/BLZE/MARA) from broker truth **without** trader publish-all; default remains current `SYMBOLS` watchlist; gate: `dashboard_account_tests.py` + Playwright; **no** `Alpaca_Trader.py` unless Ken approves execution change
- [ ] **PAPER-DATA-001** Paper historical fills (pre–watchlist change): operator view — `py Scripts/repair_paper_data_json_once.py --dry-run` or Trade Analyzer; **do not** re-publish all symbols from running trader without explicit Ken approval
- [ ] **PROC-005** After agent “dashboard/trader fix”: print Fri ET FIFO from feed vs repair file; no “SESSION REVIEW PASSED” as sole proof for P/L visibility
- [ ] **PROC-006** Fix `session_review.py` label: paper contract check must say **paper** `data.json`, not “Live trader version”

---

## P0 — Active now (session)

### Tomorrow (~10 AM CT live) — remaining

1. [x] **Paper on** — running **v2.22.24**; `data.json` fresh
2. [x] **Paper dashboard** — **v2.0.107** deployed (PM: BP, gates, layout)
3. [x] **Live smoke** — `run_trader.cmd live` + live-dashboard **v2.0.75** verified
4. [ ] **Paper Go/No-Go** — written sign-off in `Live\GO_LIVE_NEXT_BUSINESS_DAY.md` (if not already filed)
5. [x] **Git promote** — moratorium lifted **2026-06-06**; use `safe_promote_to_live.ps1` + `promote_alpaca_to_live.py --approved` per `git-promote-safety.mdc`

- [x] **Pre-open:** Schwab token re-auth — **restored 2026-05-23** (`schwab_token.json` 808 B, `refresh_token`, MARA **200**; `easy_client` after renaming bad 181 B file). Expires ~**2026-05-30** UTC (7-day refresh).
- [ ] **Next 2 days:** monitoring — scheduler + dashboard vs Alpaca paper; **no deploy/code** unless Ken says so
- [ ] Continue formal paper test (CDXS, BLZE, MARA) — `session_review.py` + activity log; agent compares fills (not Ken sign-off)
- [ ] Post-test: ratchet v2.22.12+ vs pre-2.22.8 — stops/fills after CDXS incident (2026-05-20); see `SESSION_NOTES.md`
- [ ] Optional replay same ET window (`Backtest/replay_two_days.py`, `replay_today.py`)
- [ ] Code evaluation follow-ups (`Documentation/Alpaca_Trader_Code_EvaluationMay 20.pdf`):
  - [ ] ZoneInfo / DST audit
  - [ ] Broader tests: ratchet integration (mock Alpaca), EOD/SOD, brackets
  - [ ] Dashboard: MARA / multi-symbol / second close-day fixtures (May-21 + ET + open-short covered)
  - [x] **DASH-LIVE-001:** Paper/live parity — signal scan, BP ledger, gates **No trades**, layout (**v2.0.107 / v2.0.75**)
  - [x] **CRIT-007:** agent verification — live `data.json` + full suite in `test_suite.py`
  - [x] **DATA-001:** **Cancelled** — do not change trader for P/L display; dashboard FIFO only (Ken 2026-05-21)
  - [ ] Structured logging + rotation (when needed)
  - [ ] **MOD-PHASE-001** — **Alpaca phased modularization** (five engines). Full plan: `Documentation/ALPACA_MODULAR_PHASES.md`. Ken approved direction 2026-06-06. **Paper first; behavior-neutral per phase; no git promote.**
    - [ ] **Phase 0** MOD-000–002 — Engine contracts + dataclass stubs (no moves)
    - [ ] **Phase 1** MOD-010–012 — **Market Data Engine** (bars, clock, live quotes)
    - [ ] **Phase 2** MOD-020–021 — **Strategy Engine** (signal, confidence, requested notional)
    - [ ] **Phase 3** MOD-030–032 — **Risk Engine** (exposure 40%, PDT, shortable, lockouts)
    - [ ] **Phase 4** MOD-040–042 — **Order Router** (brackets, flatten, Alpaca adapter)
    - [ ] **Phase 5** MOD-050–052 — **Execution Engine** (reconcile, ratchet, protection)
    - [ ] **Phase 6** MOD-060 — Dashboard publisher (S3 feed; not a sixth engine)
    - [ ] **Phase 7** MOD-070–072 — Thin runner; paper/live share `engines/*`
    - **Estimate:** ~4–6 weeks total (see plan doc); start with Phase 0 when Ken says go.
  - [ ] Tunables → env/settings (later)
- [ ] **HERMES-001** Self-improving review layer — `Hermes/`, `py hermes_ledger.py`, `py hermes_review.py`, `setup_hermes_trader.ps1`; doc `Documentation/HERMES_SELF_IMPROVING_AGENT.md`. Run `setup_hermes_trader.ps1` once; edit `Hermes/goals.json`; weekly `run_hermes_review.cmd`. Default **review_only** (no auto trader edits).
- [x] **LOG-001** **Order lifecycle log** — shipped **2026-05-23** (`trade_logger` 1.5.0, trader **2.22.28**). Restart traders to activate.
- [ ] Optional logging: order bar time, ratchet snapshot, slippage (log-3)
- [x] **MON-001** **Partial — broker PASS (2026-05-21):** Alpaca paper — 3 winners (BLZE long/short, CDXS short); bracket stops **replaced** then **filled**; no May-21 `CLOSED_UNWIND`. Code: `test_ratchet_keeps_bracket_tp_in_source`, v2.22.18+.
  - [ ] **Residual (minor risk RISK-MON-001a):** Console `keeping bracket take-profit` line — trader window closed; **condition may take days** (next +$1 arm while watching logs).
  - [ ] **Residual (minor risk RISK-MON-001b):** `trades.db` / `orders.csv` — parent bracket only; mitigated by **LOG-001** (below).
- [ ] **MON-002** If MON-001 **fails** (naked position / manual unwind / no working exit) → decision ladder §3 (Schwab stabilize)

### Accepted minor risks (Ken 2026-05-22)

| ID | Risk | Why minor | Revisit when |
|----|------|-----------|--------------|
| **RISK-MON-001a** | No saved ratchet log line for May-21 | Alpaca shows **replaced** stops + **filled** exits; code regression test passes | Next trade with **≥ $1** unrealized — capture log or add file logging |
| **RISK-MON-001b** | `trades.db` omits bracket leg lifecycle | Alpaca **replaced** stops imply ratchet ran; without local log we only know after manual Alpaca review | **LOG-001** before live |
| **RISK-FIND-006** | No integration test: +$1 → working exit | Source test + May-21 broker evidence; mock test is hardening | When touching ratchet / before live promotion |
| **RISK-FIND-007** | Same as RISK-MON-001a | **Days** may pass before another qualifying arm | Close when log captured or risk accepted at Go/No-Go |
| **RISK-DASH-LIVE-001** | ~~Live dashboard parity~~ | **Closed 2026-05-22 PM** v2.0.107/2.0.75 — spot-check after major trader change only |

### LOG-001 — Order lifecycle log (Ken 2026-05-22)

**Problem:** `trades.db` / `orders.csv` record **one row per bracket submit** (entry SL/TP). They do **not** record child legs, **replaced**, **canceled**, or **filled** exit orders. Console logging is lost when the trader window closes.

**Why it matters:** On Alpaca, a chain of **replaced** stop legs is strong evidence **ratchet ran**. If ratcheting did **not** occur, Alpaca would typically show only the original bracket children (no replace chain). We cannot reconstruct that from `trades.db` today or prove MON-001 from DB alone.

**Requirement — log every order touch with data + status:**

| Field (minimum) | Notes |
|-----------------|--------|
| `timestamp_utc` | Event time (UTC) |
| `symbol`, `side`, `order_type` | market / limit / stop / stop_limit |
| `qty`, `filled_qty`, `limit_price`, `stop_price` | As applicable |
| `avg_fill_price`, `status` | submitted, filled, **replaced**, **canceled**, expired, … |
| `order_id`, `parent_order_id` | Alpaca IDs; link bracket children |
| `event_source` | e.g. `bracket_submit`, `ratchet_replace`, `ratchet_poll`, `list_orders_sync`, `eod_flatten`, `sod_reconcile` |
| `notes` | Optional: unrealized at arm, old→new stop |

**Persistence:** new `order_events` table in `trades.db` (append-only) + optional daily CSV under `logs/orders_YYYY-MM-DD.csv`. Do **not** rely on Alpaca UI alone.

**Implementation hooks (when approved):**

1. `log_order` → extend or add `log_order_event()` on submit.
2. After every `replace_order` / cancel / rebuild in `manage_position_profit_ratchets` — write event.
3. Each loop (or ratchet poll): `list_orders` snapshot for open symbols — capture status transitions Alpaca already shows.
4. Post-market export script: reconcile Alpaca `list_orders(nested=True)` vs local `order_events` for the session.

**Acceptance:** For May-21-style day, local query can reproduce BLZE/CDXS **replaced** + **canceled** TP + **filled** stop without opening Alpaca.

**Priority:** P1 — before live promotion (feeds MON-001 audit, FIND-007, execution forensics).

**Schedule (Ken 2026-05-22):** Implement **over the weekend** — Sat/Sun when market closed. Aligns with **PROC-002** (no non-critical trader changes during market hours). Paper monitoring continues Mon–Fri unchanged until LOG-001 ships.

**Weekend checklist (LOG-001):**

- [x] Add `order_events` table + `log_order_event()` in `trade_logger.py`
- [x] Wire `Alpaca_Trader.py`: bracket submit, `replace_order`, ratchet poll / `list_orders` sync
- [x] Optional `logs/orders_YYYY-MM-DD.csv` mirror
- [x] Unit test: mock replace → row with status `replaced`
- [x] `py test_suite.py` green (**92/92**)
- [ ] Monday pre-open: confirm replace chain in `order_events` when ratchet runs

---

## Root cause — profit ratchet / why found late (not best practice)

**Production failure (2026-05-20 CDXS):** At +$1 unrealized, old logic **canceled bracket take-profit** and trailed with a **$0.50 price gap** on a **~$2.49** stock, so the stop could not move toward TP; Alpaca then showed **no working exit**. Manual `unwind` required.

**Code fixes existed before tonight but were not operationally proven:**

| Issue | Root cause | Why identified only now |
|-------|------------|------------------------|
| TP canceled on arm | v2.16–2.18 design; fixed in **v2.22.15** (keep TP) | Live trade + user report, not pre-release scenario test |
| Cheap-stock trail pinned | Fixed **v2.22.12** `min($0.50, 2% entry)` | Test existed but **was not in `test_suite` list** until 2026-05-21 night |
| Startup log lied (“TP cancelled after ratchet”) | **Doc/log drift** — banner not updated when behavior changed | Read log vs code only after user challenged readiness |
| `run_trader.cmd schedule` **pause** | Copied from old `.bat`; blocks unattended exit | Reviewed launcher when discussing scheduler |
| No integration test for “don’t cancel exits” | Only math unit tests; **no gate** on `manage_position_profit_ratchets` | Added `test_ratchet_keeps_bracket_tp_in_source` 2026-05-21 night |

**Process gap (best practice violated):** Shipped **reactive patches** without a **CDXS-class scenario checklist** (low price, +$1 arm, bracket legs on Alpaca) run **before** market. Dashboard Go/No-Go measures **stats**, not **execution safety**.

**Process (2026):** Best practices: `Documentation/AGENT_BEST_PRACTICES.md`. Gates: `py session_review.py` (`.cursor/rules/continuous-verification.mdc`). **Never `git checkout` on `Alpaca_Trader.py`** (git ≠ production trader).

**Open process fixes (P1):** Log banner matches code every release; ratchet +$1 integration test.

---

## Session review findings (valid — 2026-05-21)

From `py session_review.py` (live + repo). Update when review re-run.

| ID | Status | Finding | Action |
|----|--------|---------|--------|
| FIND-001 | Done | **Cursor** ran `git checkout` on trader; restored to **v2.22.18** from Cursor local history — see `Live/GIT_AGENT_MORATORIUM.md` | Moratorium active (2026-05-23) |
| FIND-002 | Done | Live FIFO realized **+$1.57** today; WB snapshot **$1001.43** (dashboard math OK on activity) | — |
| FIND-003 | Done | Continuous verification: `session_review.py`, `continuous-verification.mdc`, `CONTINUOUS_VERIFICATION.md` | — |
| FIND-004 | Done | **PROC-001** Task Scheduler `StrategyTrader_PROC001_SessionReview` Mon–Fri 8:20 → `run_session_review.cmd` | Install: `Scripts/install_proc001_task.ps1` |
| FIND-005 | Open | Fixture gap: **MARA**, multi-close-day, bracket exit-only legs not in contract | Add to `dashboard_account_contract.py` + tests |
| FIND-006 | Open (**minor** RISK-FIND-006) | **Ratchet +$1** integration test not in CI | Add to `trader_integration_tests.py` when convenient — not blocking paper |
| FIND-007 | Open (**minor** RISK-MON-001a) | Console log `keeping bracket take-profit` not captured May-21 | Next +$1 arm — **may take days**; Alpaca replace/fill accepted |
| FIND-008 | Open | **PROC-002** discipline: no non-critical code during market hours | Agent + Ken |
| FIND-009 | Done | Test gates: dashboard **19/19**, `test_suite.py` **91/91** | Re-run `session_review.py` after trader restart |

**Scheduler order:** PROC-001 review **8:20** → trader already running from TOOL-002 **~8:15** (catches live `data.json` drift before **8:30** open).

---

## Root cause — dashboard balances / missing CDXS in log (2026-05-21)

| Symptom | Cause | Prevention now |
|---------|--------|----------------|
| Working Balance ~**$802** | Dashboard summed **BUY/SELL fill amounts** (−$195), ignored **SELL_SHORT** credit | **v2.0.74:** realized P/L (FIFO closed legs); test `May21 WB not cash-flow bug` |
| CDXS **short missing** in activity table | `tradeEvents` had no **SELL_SHORT** | **v2.0.74** + Playwright “all fills”; deploy **aborts** if regresses |
| “Tests passed” but Ken saw bugs | String-in-HTML checks, not **renderActivityLog** / real fixture | `dashboard_account_tests.py` + **deploy.py v1.2.1** PRE gate |

**Agent process (mandatory):** Ken’s report = symptom to reproduce in tests/data, then fix. **Agent** runs verification (`dashboard_account_tests.py`, live `data.json` contract) — **not** Ken sign-off. **Do not** change `Alpaca_Trader.py` unless Ken asks.

**Formulas ($1k framework on dashboard):**

- **Working Balance** = Original (opening) + **Realized** (FIFO since reset) + **Open pos** (unrealized)
- **Buying Power — Overall** = Original − today **buys** + today **sells** + today **short** credits (intraday cash view)
- **Buying Power — Current** = Original − today **buys** + **open P/L** (settled-style; no same-day sell credit)

### Dashboard — definition of done (honest)

| Layer | Status | Gap |
|-------|--------|-----|
| Display — paper **v2.0.107** + live **v2.0.75** on S3 | **Deployed** 2026-05-22 PM | Hard refresh if cached |
| Buying Power + gates + signal layout | **Done** | Trader still last resort |
| Unit + Playwright (**25** tests) | Done | In `dashboard_account_tests.py`; run on every dashboard deploy |
| Fixtures beyond May-21 | Partial | BP hypothetical + May21; MARA / multi-close-day still open |
| **Source** `data.json` / `live-data.json` `realized_pl_today` | **Known** | Dashboard uses FIFO from `activity_log` — no trader edit for display |
| Pre-market gate | Done | Task Scheduler 8:20 + `run_session_review.cmd` |
| Paper/live intentional diffs | OK | PAPER vs LIVE banner; live fetches `data.json` for Go/No-Go **Paper** column only |

**Why fixes felt incomplete:** symptom patched on dashboard first; tests added in a second pass; newest tests were not always in `test_suite.py`; CRIT-007 closed while trader feed and PROC-001 stayed open.

---

## P1 — Critical open (ops + engineering)

### Ops rigor (Ken 2026-06-05)

- [x] **OPS-FLATTEN-20260605** **Manual flatten (Alpaca live):** SBLK 9 + ZIM 3 closed ~12:48 ET after **$27.48** lid rejection; bracket sells cancelled first; **equity ~$1,021.46** flat.
- [ ] **PROC-RIGOR-001** **Intraday flatten triggers** (Ken approve → code): (1) **R1 reject** — session H at lid then −2× buffer fade → flatten or block re-entry; (2) **no second long** same symbol after scalp at/near R1 without PRIMED; (3) **EOD T-10** flatten mandatory (live `LIVE_PDT_SWING_MODE=False`); (4) **session_review** before open + post-change; (5) watchlist **500k+ vol** gate (CMG swap done).
- [ ] **PROC-RIGOR-002** **Flatten playbook doc** — when to manual flatten vs let EOD/ratchet run; log every manual flatten in this TODO with broker confirm.

### Schwab execution (Ken 2026-06-05)

- [x] **SCHWAB-BRACKET-DAY** **Bracket OCO legs DAY not GTC** (v1.3.6): `schwab_order_builders._exit_child` default + entry TRIGGER/OCO children use `duration: DAY`. **Existing GTC SBLK legs:** cancel manually; restart Schwab trader for new entries.
- [x] **SCHWAB-EOD-001** **EOD cancel-all before flatten** (v1.4.0): `cancel_all_working_orders` (30d lookback, OCO children) runs before MKT close — Alpaca `cancel_all_orders` parity. **Poll/retry until flat** still open if needed.
- [x] **SCHWAB-ALPACA-001** **Schwab engine Alpaca entry parity** (v1.4.0): `schwab_alpaca_entry.py` — value-zone + `sr_levels` gate on scan and `entry_signal_allowed`; dashboard fields `sr_outcome`, `resistance_lid`, `room_to_lid`. Restart Schwab trader to load.
- [x] **SCHWAB-SIZING-001** **Remove $50 shake-out cap** (v1.4.1): `schwab_sizing.py` — Alpaca confidence tiers on real equity; hard cap **$250**/order, **40%** exposure. Exits no longer blocked by old $50 cap.

### Platform — watchlist hot-reload (weekend, Ken 2026-06-05)

- [ ] **PLAT-WATCHLIST-001** **JSON-only watchlist changes — no restart, no HTML deploy**  
  **Problem:** `symbols_watchlist.json` is source of truth, but (1) `Alpaca_Trader.py` sets `SYMBOLS = dashboard_symbols()` once at import; main loop scans frozen list; `write_dashboard_data` publishes stale `symbols[]`. (2) `watchlist_config.load_watchlist()` caches until `reload=True`. (3) Dashboard duplicates list in `WATCHLIST_WEIGHT_FALLBACK` / `SYMBOL_LABELS` for idle/stale fallback.  
  - **Trader (Alpaca + Schwab):** each scan (or on JSON mtime change) call `load_watchlist(reload=True)`; iterate fresh `dashboard_symbols()`; publish `symbols`, `symbol_labels`, `symbol_weights` from reloaded entries. Log one line when watchlist changes mid-session.  
  - **Dashboard:** `feedSymbols` / weights / titles from feed only; remove or auto-generate HTML fallback; idle grid = “waiting for feed” not hardcoded 12 tickers.  
  - **Tests:** edit JSON (e.g. swap slot) without process restart → next `live-data.json` reflects change within one scan cycle.  
  - **Gate:** Ken sign-off; no change to entry logic beyond symbol list refresh.

### Strategy — entry quality (Ken 2026-06-05)

- [x] **WATCHLIST-SSII-REMOVE** **SSII → CMG** (2026-06-05): SSII dropped (~37k vol, No data); **CMG** added (~26M avg vol, prior_close 1% zone). Gate: **~500k+** daily volume for scan eligibility.
- [x] **WATCHLIST-AIXI-KVUE** **AIXI → KVUE** (2026-06-05): AIXI dropped (~205k vol, thin tape / bad avg-vol feeds); **KVUE** (Kenvue Inc., ~22M avg vol, prior_close 1% zone, zone-friendly). **Interim:** restart traders until **PLAT-WATCHLIST-001** hot-reload ships.
- [x] **STRAT-RESIST-001** **Resistance-aware zone cap** (SBLK Jun 5 case): **Alpaca live v2.27.1** — `sr_levels.py` **entry-only** gate (no lid-exit cooldown per Ken); dashboard deferred.
  - **Remaining:** Schwab parity; bracket TP at R1; dashboard S/R display.
- [ ] **STRAT-RESIST-001-SCHWAB** **Schwab S/R gate parity** (was STRAT-RESIST-001 Schwab scope): first leg **OK** (09:35 ET buy **$27.20**, inside prior-close zone **$26.88–$27.42**, below Jun 4 H **$27.31**); second leg **bad** (10:30 ET rebuy **$27.39** at session H **$27.48** / top of zone — classic resistance chase after 10:25 scalp).
  - **Gap:** `entry_zone.py` uses **prior_close ± zone_pct** only — no swing-high / multi-day resistance map.
  - **Proposed rule (Ken approve before code):**
    - Build **R-map** from last **3–5 session highs** + prior-day H (5m swing-high clusters optional).
    - `effective_zone_hi = min(prior_close × (1+pct), nearest_resistance − buffer)` where buffer = `max($0.05, 0.15%)`.
    - **Block ENTER** if `price > effective_zone_hi` OR within buffer of R1 (even if inside math zone).
    - **After exit at/near R1:** require **PRIMED** (pullback below mid-zone) before re-entry — pairs with cooldown todo.
    - **TP ladder:** first bracket/ratchet target = **R1** (SBLK: **$27.47–$27.48**), not fixed % only.
  - **SBLK reference levels:** Jun 4 H $27.31 · Jun 3 H $27.47 · Jun 5 H $27.48 · Jun 2 H $28.16 (overhead).
  - **Scope:** `entry_zone.py` + Alpaca/Schwab entry gate; watchlist tag `avoid-chase` triggers stricter buffer.
  - **Gate:** backtest Jun 1–5 on SBLK/ZIM/SAN; unit test `effective_zone_hi` with fixture; Ken sign-off on buffer %.

- [ ] **STRAT-RESIST-002** **Nearest resistance within x%** — **weekend discuss (Ken 2026-06-05)**  
  SBLK live case: dashboard shows **lid $27.48** (today session H = max of prior H, today H, swings); chart eye sees **$27.38** swing — price **$27.39** blocked for **9¢ room** vs **15¢ buffer** to lid.  
  - **Today (`sr_levels.resistance_lid`):** `max(prior_H, today_H, swing_highs[])` — conservative ceiling; can feel “wrong” vs nearest local R.  
  - **Proposal A — nearest above price:** among swing highs + session highs **above** `price`, take **minimum** (closest R) if within **x%** of price (e.g. 1.5–3%); else fall back to lid or skip block.  
  - **Proposal B — effective zone cap (TODO 001):** `effective_zone_hi = min(zone_hi, nearest_R − buffer)`; block ENTER in upper zone when `room < buffer` to **nearest** R, not session max.  
  - **Proposal C — tiered:** `avoid-chase` tag uses nearest R within **1.5%**; default symbols keep lid/max for safety.  
  - **Params to decide:** `SR_NEAR_PCT` (lookback band), candidate set (swings only vs swings + prior H), buffer (`SR_BUFFER_MIN` / `SR_BUFFER_PCT`), display on dashboard (`nearest R` vs `lid`), Schwab parity.  
  - **SBLK fixture:** price 27.39 · swings include 27.38 · today H 27.48 · expect block at **27.38+buf** if nearest-R wins.  
  - **Gate:** Ken picks A/B/C + x%; backtest Jun 1–5; unit tests; dashboard label shows **nearest R** + room; no trader deploy until sign-off.

- [ ] **STRAT-TIER-001** **Symbol tiering** — engine respects watchlist `tags`: `zone-friendly` full size; `avoid-chase` tight zone + resistance cap; Tier C skip unless in zone at signal.
- [ ] **STRAT-SPIKE-001** **SPIKE as trader gate** — block ENTER when price > zone top + EMA stretch (dashboard `spikeActive` parity).
- [ ] **STRAT-COOLDOWN-001** **Post-exit cooldown** — 1 entry/symbol/session or N-min after stop/scalp unless fresh PRIMED→ENTER cycle.

### Dashboard UI

- [ ] **DASH-SPIKE-002** **SPIKE presentation — pill or alternative?** (Ken 2026-06-05): decide how to show spike/chase warning on signal scan before layout fix ships. **Screenshot:** ZIM shows red **SPIKE** as a 5th grid cell — wraps, breaks row alignment vs other cards.
  - **Options to evaluate with Ken:**
    - **(a) Pill in 4-column grid** — replace **ZONE** slot with **SPIKE** when active (keep 4 cols; ZONE hidden while spiking).
    - **(b) Badge above pills** — small red **SPIKE** line above unchanged 4 gate pills (dimmed when spiking).
    - **(c) Setup line only** — move warning to setup text (e.g. `Spike — wait zone`) and drop SPIKE from pill row.
    - **(d) Card accent** — red left border / sub-label on `.signal-cell` only; pills stay 4-col pass/fail.
    - **(e) Gauge / meter** — spike lowers cross-chance or shows warning icon (no extra pill).
  - **Decision gate:** Ken picks one; then implement under **DASH-SPIKE-001**.

- [ ] **DASH-SPIKE-001** **SPIKE layout fix** (blocked on **DASH-SPIKE-002**): on Alpaca `live-dashboard.html` **v2.1.5+**, `conditionPills()` spike branch renders **5** pills (`SPIKE` + 4 dim gate pills) inside a **4-column** `.condition-row` grid — fifth pill wraps / row height drifts vs normal 4-pill cards; grid cards no longer line up across symbols when any row is spiking.
  - **Scope:** dashboard-only (`Dashboard/live-dashboard.html`, sync `Strategy_Trader_Live/Dashboard/`); Schwab `schwab-live-dashboard.html` has no SPIKE row yet — apply same fix if SPIKE is added there.
  - **Likely implementation** (after SPIKE-002): option (a) or (b) from SPIKE-002 list; avoid 5-column wrap.
  - **Gate:** extend `signal_pill_layout_fixture.html` + `dashboard_layout_tests.py` with spike case; Playwright no-overlap + consistent `.signal-cell` height in `.signal-grid`.

- [ ] **DASH-BUYREADY-001** **BUY ready — adjust pills** (Ken 2026-06-05): when setup line is **BUY ready** (`signal === 'BUY'` + 4/4 gates), pill row needs UX pass. **Screenshot:** SBLK shows green **BUY ready** + all four pills green — redundant with setup line; unclear vs **READY** gauge (3/4, zone pending) or **Wait zone** (PRIMED).
  - **Open questions:**
    - Should 4/4 pills use a distinct style (e.g. solid green / `ready` class) vs normal pass outline?
    - Show **BUY** as 5th pill or replace setup line text when all gates pass?
    - When **held** (open position), dim or hide gate pills and show position row only?
    - Align pill labels with trader truth: `BUY ready` on dashboard vs engine `ENTER` / bracket armed.
  - **Scope:** `conditionPills()`, `setupReadinessLine()`, `signalBadge()` in `live-dashboard.html`; sync live mirror.
  - **Gate:** Ken approves target mock (SBLK BUY ready + ZIM wait-zone + AIXI partial); layout tests + Playwright card-height parity.

### Schwab live POC (account 70875038)

- [ ] **SCHWAB-STOP-001** **Manual / legacy position stops** (e.g. **SAN**, **MARA**, **SBLK** with watchlist weight 0): place and manage Schwab stop/limit orders from a **stop config file** (not engine entry logic).
  - **File (proposed):** `Trading/live/schwab_manual_stops.json` (or `Config/schwab_manual_stops.json`) — per symbol: `symbol`, `qty`, `order_type` (stop market / stop limit / trailing), `stop_price`, optional `limit_price`, `timing` (DAY/GTC), `enabled`, `notes`.
  - **Behavior:** trader or sidecar script reads file each cycle (or on change); **place / replace / cancel** via Schwab API; log order ids; dashboard optional row “manual stop armed @ $X”.
  - **Out of scope for v1:** Alpaca parity ratchet; auto-buy; symbols with `weight > 0` (engine brackets stay on `schwab_trader_engine`).
  - **Context (2026-06-04):** SAN 8 sh — duplicate BUY, brackets canceled; engine will not set stops while weight 0; Ken manages exit manually until this ships.
  - **Gate:** Ken approves schema + one dry-run preview; no live submit without explicit **execute** flag; `test_suite` or publish contract test for file parse only.

- [ ] **SCHWAB-VOL-001** **Afternoon entry volume gate (Ken 2026-06-04):** after **2:00 PM ET**, allow **new BUY entries** only if symbol **volume ≥ 2,000,000** shares (session or daily — confirm source with Ken).
  - **Scope:** `schwab_trader_engine` entry path (and Alpaca parity if same rule on paper — Ken confirm).
  - **Behavior:** before **14:00 ET** — existing rules unchanged; from **14:00 ET** through EOD lockout — block `ENTER` with outcome e.g. `BLOCKED_LOW_VOLUME` + log threshold + actual volume.
  - **Data:** Schwab quote / `schwab_data` bar volume (define: cumulative day volume vs current 5m bar — document in engine).
  - **Dashboard:** optional signal field `volume_gate` on scan rows.
  - **Gate:** unit test with mocked clock 13:59 vs 14:01; Ken approves trader diff before live.

### Trading / evidence
- [ ] **CRIT-004** Compare actual paper trades to 1-week no-VWAP and with-VWAP backtests
- [ ] **CRIT-005** Verify no stale Schwab 5m bars during market hours — **code:** `schwab_data` v1.0.4 `STALE_BAR` (RTH, 20m); **ops:** confirm logs in first RTH session after deploy
- [ ] **CRIT-006 / TECH-009 / SCALE-011** Single-instance guard before scheduler/VPS/live
- [ ] **EVAL-003** End-of-week VWAP comparison on active symbols

### Daily operations
- [x] **PROC-001** Pre-market: Task Scheduler `StrategyTrader_PROC001_SessionReview` 8:20 → `run_session_review.cmd` (fail = no trade until green)
- [ ] **PROC-002** No non-critical code changes during market hours
- [ ] **PROC-003** Post-market: EOD flatten, audit, defects
- [ ] **PROC-004** Daily notes through control phase
- [ ] **OPS-006** Trader exits cleanly + SHUTDOWN email
- [ ] **LOG-001** Order lifecycle log — **weekend** — all orders, status, replace/cancel chain (`trade_logger` / `order_events`)
- [x] **TOOL-003** Schwab startup check — `run_startup_schwab_token_check`: days-to-expiry + `get_price_history` probe (warn if no `refresh_token`, do not fail on size alone)

### Paper Alpaca Trader on AWS VM (Windows — TOOL-009 / READY-001)

**Instance:** `i-0ec1951312170ffb2` · RDP `54.167.111.112` · `C:\StrategyTrader\` layout · docs `Documentation/VM_LAYOUT.md`, `Documentation/VM_COMPLETE_HANDOFF.txt` · one-shot zip `Scripts\vm_ops\BUILD_VM_COMPLETE.cmd` → `Temp\StrategyTrader-VM-COMPLETE.zip`

- [x] **AWS-VPS-001** Provision **Windows** EC2 (US-East), RDP access — `StrategyTrader-Paper.pem`
- [x] **AWS-VPS-002** IAM **Sentinel_Deployer_M16** for S3; keys in `Trading\paper\aws_credentials.cmd` (no live keys on VM)
- [x] **AWS-VPS-003** Python 3.11+, trader code at `C:\StrategyTrader\Strategy_Trader\`, `pip install -r requirements.txt`, **boto3** present
- [x] **AWS-VPS-004** Secrets: `settings.enc`, `schwab_token.json`, `vm_env.cmd` — via `StrategyTrader-VM-COMPLETE.zip` (no `.env` on paper VM)
- [x] **AWS-VPS-005** Paths: `TRADING_ROOT=C:\StrategyTrader\Trading`, `Start_trader.cmd` / `run_trader.cmd`
- [x] **AWS-VPS-006** **Single instance:** Local PC paper **Task Scheduler disabled**; VM only for paper feed
- [x] **AWS-VPS-007** VM Task Scheduler **`StrategyTrader_ScheduledPaperStart`** Mon–Fri **8:15 AM** → `run_trader.cmd schedule` (next run verified 2026-05-26)
- [ ] **AWS-VPS-007b** Optional **16:10 CT** safe stop task on VM
- [ ] **AWS-VPS-008** Pre-market **`run_session_review.cmd` 8:20** on VM — not scheduled yet (no Dashboard HTML on VM; use Local PC review or add VM task)
- [ ] **AWS-VPS-009** **OPS-007** watchdog on VM (stale `data.json` / process dead → restart)
- [~] **AWS-VPS-010** **Cutover verify (Tue RTH):** S3 `data.json` updates from VM ✓ (**v2.22.33**); dashboard **v2.0.121** ✓; ongoing: first full green RTH day sign-off
- [ ] **AWS-VPS-011** Time sync (NTP), disable sleep/hibernate, Windows Update outside market hours
- [x] **AWS-VPS-012** Code updates to VM: **S3** `deploy/StrategyTrader-VM-HOTFIX.zip` + **APPLY_HOTFIX.bat** (2026-05-26 PM); manifest includes trader + `alpaca_data.py`; confirm `VERSION` on each push
- [ ] **AWS-VPS-013** Rollback: snapshot AMI + 1 week green before decommissioning desktop paper lane

**Bootstrap (2026-05-25 — done):**

- [x] **AWS-VPS-NOW-01** Windows VM + RDP
- [x] **AWS-VPS-NOW-02** Python + pip packages on VM
- [x] **AWS-VPS-NOW-03** Secrets seeded (`INSTALL.bat` / complete zip)
- [x] **AWS-VPS-NOW-04** VM key verify green (settings decrypt, Schwab file, AWS STS Sentinel); full `session_review.py` **not** run on VM (dashboard not deployed there — by design)
- [ ] **AWS-VPS-NOW-05** Backtest/replay on VM vs desktop — optional parity check
- [x] **AWS-VPS-NOW-06** Desktop paper scheduler off; VM scheduled start armed
- [~] **AWS-VPS-NOW-07** Document VM `VERSION` + **AMI snapshot** — VM on **v2.22.33** 2026-05-26 PM; AMI snapshot when first full green RTH day

**Hardening (post-cutover):**

- [ ] **AWS-VPS-014** Add **`boto3`** to `requirements.txt` (installed on VM ad hoc)
- [ ] **AWS-VPS-015** Install script: skip `session_review` on VM (done in `install_vm.py`); Schwab holiday API = warn not fail
- [ ] **AWS-VPS-016** Live-on-VM **not** this zip path — needs Secrets Manager + CI/SSM (future)

**Cutover status:** VM **running v2.22.33** · S3 feed + dashboard **v2.0.121** · paper lane = **unit-test host** (not sole control gate)

### Research Local PC #2 — 1-week pilot (virtual lane, **weekend setup**)

**Scope:** Backtest / screen / symbol rank only — **no** `Alpaca_Trader`, **no** S3, **no** live keys. Paper stays on AWS VM.

- [ ] **RESEARCH-PC-001** Create `C:\StrategyTrader\Research\` + `.venv` + copy `Backtest\`, `config_loader`, Schwab token in `Trading\research\`
- [ ] **RESEARCH-PC-002** **Power (Admin):** `powershell -ExecutionPolicy Bypass -File Scripts\research_pc_power_setup.ps1` — hibernate off, AC sleep never, high performance
- [ ] **RESEARCH-PC-003** **Windows Update (manual):** Pause 1 week; Active hours 8 AM–6 PM CT; Sleep **Never** when plugged in (Settings)
- [ ] **RESEARCH-PC-004** Time zone **Central (US)**; NTP on (`w32tm /query /status`)
- [ ] **RESEARCH-PC-005** Task Scheduler **Sat + Sun** (e.g. 6:00 AM): research backtest job → `Backtest\outputs\` (stub `research_run.cmd` OK for pilot)
- [ ] **RESEARCH-PC-006** **1-week shakeout:** daily output file + zero impact on paper VM / live PC
- [ ] **RESEARCH-PC-007** Promote symbols to paper VM **manually only** after pilot (file copy / `SYMBOLS` — no agent git)

**Refs:** **TOOL-011** Strategy Analyzer MVP; **READY-003** (sleep/update control — apply on research PC this weekend)

### Automation
- [x] **TOOL-001** Task Scheduler — **Paper VM** `StrategyTrader_ScheduledPaperStart` · **Local PC live** `StrategyTrader_ScheduledLiveStart` (Mon–Fri 8:15, `Strategy_Trader_Live\run_trader.cmd schedule live`)
- [x] **TOOL-002** Weekday scheduled start ~8:15 AM (holidays skipped in `run_trader.cmd schedule`)

### Unattended desktop (decide **after market close** — Ken 2026-05-21)

Context: hibernate off ✓; sleep never ✓; trader still **exits** on uncaught `ConnectionError` during ratchet poll (5/21). Brackets keep working at Alpaca; Python manager dies until manual restart.

- [ ] **OPS-007** External **watchdog** — `Scripts/watch_trader.ps1` + Task Scheduler every ~5 min (market hours): if no `Alpaca_Trader` process or stale `data.json` → restart `run_trader.cmd schedule`; log `logs\watchdog_YYYY-MM-DD.log` (**no engine edit**)
- [ ] **OPS-008** Trader **resilience** (optional, needs Ken OK): `_poll_profit_ratchets_if_due` catch `ConnectionError` / `requests` errors — log, skip poll, **do not exit** `run()`
- [ ] **OPS-009** (later) NSSM Windows service or VPS — always-on host (`TOOL-009` / scaling deck)

### Dashboard / web feed (next week)
- [ ] **WEB-001** **Off-hours web data** (target **week of 2026-05-26**): keep paper `data.json` and live `live-data.json` fresh when market is **closed** (nights/weekends), not only startup upload.
  - **Symptom (2026-05-23/24):** dashboard shows stale snapshot age, empty `activity_log`, framework balance frozen at last startup while trader process still sleeping.
  - **Cause:** `write_dashboard_data()` not called on closed-market sleep loop (ISSUE-20260522-04 accepted “trader last” — revisit for off-hours UX).
  - **Options:** (A) Ken-approved trader — periodic S3 publish every N min when closed; (B) **OPS-007** watchdog restart on stale feed; (C) dashboard-only — clearer “feed age / trader sleeping” (no fake data).
  - **Done already (display):** paper **v2.0.113** (`working_balance`, not Lambda $988); live **v2.0.79** (broker equity when no today fills, CLOSED pill). **Activity** still broker-truth: 7 paper symbols only, since `TRADE_LOG_DISPLAY_AFTER_ET` **2026-05-20**.
  - **Gate:** `dashboard_account_tests.py` + `session_review.py` before any trader publish change; **no agent git**.
- [x] **WEB-002** Public site **v1.0.5** — hero/lede, May 23 session note, dual paper+live scorecard, tick feed (Enforced / Pos Closed), timeline/rail; mockup `Web/index_v1.0.5_mockup.html` + audit `Web/SITE_v1.0.5_AUDIT.md`. **Done 2026-05-23:** `py deploy.py index` → https://sweetstrategytrader.com/ **v1.0.5** verified (invalidation `I4DBRTIO53T9FR6FZ45VNRMOA5`, md5 match). Production `Web/index.html`; mockup retained for local preview.
- [x] **WEB-003** Public site **v1.0.6** + paper dashboard **v2.0.135** — ~$1k framework display (ignore WQA broker-scale feed); trader unchanged. **Done 2026-06-06:** `py deploy.py dashboard` + `py deploy.py index`; `Web/RELEASE_v1.0.6.md`; `SESSION_NOTES.md` 2026-06-06 block.

### Next week — 2026-06-09 (Ken)

**Context (2026-06-07):** Alpaca live running **blend** watchlist locally (`symbols_watchlist_alpaca.json` + `Start_trader.cmd` env). Schwab unchanged on **live group** (`symbols_watchlist.json`). Changes are **local only** — not yet on `live` branch / GitHub.

- [ ] **WATCHLIST-GIT-001** **Commit split watchlists to git** — `Config/symbols_watchlist_alpaca.json` (blend 12) + `Start_trader.cmd` env in **both** `Strategy_Trader` (main) and `Strategy_Trader_Live` (live branch). Schwab keeps default `symbols_watchlist.json`. Gate: restart live Alpaca → blend symbols in log.
- [ ] **WATCHLIST-GIT-002** **Promote watchlist to live branch** — after Ken review: commit on main → `safe_promote_to_live.ps1` (or merge to `live`) so VM/paper and PC/live stay aligned; no hand-edits lost on next promote.
- [ ] **BLEND-OPS-001** **Blend short reality check** — 3 short picks (BIRD, PTON, CHPT): Alpaca live marks **BIRD, CHPT** not shortable (SELL = exit long only). Decide: keep for long signals, swap symbols, or paper-only shorts.
- [ ] **BLEND-OPS-002** **TWAV sub-$2** — on blend list (~$1.68); Schwab OK, below Finviz ≥$2 screen. Ken: keep, drop, or scan-only.
- [ ] **PROC-001** **Likelihood % + blocker pill UX** — review held vs flat cards after RTH; sign-off before any engine/dashboard code (`SESSION_NOTES` 2026-06-06).
- [ ] **EXPOSURE-LIMIT-001** **Exposure limit policy** — BKU in numerator? 40% vs 80–100% cash account; engine vs dashboard-only; Ken sign-off before code.
- [ ] **SCHWAB-DASH-001** **Schwab dashboard revert?** — v1.4.3 / publish v1.2.1 decision (Ken: revert only if approved; no drive-by mods).
- [ ] **PROMOTE-001** **Paper → live engine** — paper **v2.23.25** vs live **v2.23.15**; Ken approve → `promote_alpaca_to_live.py --approved` when ready (separate from watchlist commit).

### Verify still fixed
- [x] **TECH-012** Schwab STALE_BAR guard (`schwab_data` v1.0.4) — **Done 2026-05-24**
- [x] **DEFECT 6** Stale Schwab bar detection in logs — **Done 2026-05-24:** `schwab_data` v1.0.4 warns `STALE_BAR`, returns empty → `NO_DATA`
- [ ] **DEFECT 7** Scan log pollution

---

## P2 — Paper → live scaling

- [x] **SCALE-001** Clean git baseline + `.gitignore` (in place; keep runtime files untracked)
- [ ] **SCALE-002** `Strategy_Trader_Live` from approved live branch
- [ ] **SCALE-003** `main` / `live` / `feature/*` promotion path
- [ ] **SCALE-004** Separate paper vs live Alpaca config; startup banner
- [ ] **SCALE-005** Live startup requires typing `LIVE`
- [ ] **SCALE-006** `data.json` vs `live-data.json`; PAPER vs LIVE UI
- [x] **SCALE-007** Schwab vs Alpaca boundaries documented (`DATA_JSON_CONTRACT.md`, `VERIFY_FIRST.md`)
- [ ] **SCALE-008** Schwab token / stale-bar in checklist — add **STALE_BAR** log line to pre-market checklist after first RTH verify
- [ ] **SCALE-009** Environment-specific watchlists — **partial 2026-06-07:** Alpaca blend vs Schwab live via `SYMBOLS_WATCHLIST_PATH`; finish **WATCHLIST-GIT-001/002** (commit + promote)
- [ ] **SCALE-010** Separate PAPER vs LIVE terminals
- [ ] **SCALE-012** Separate paper vs live logs
- [ ] Review `Archive/Future_Consideration/Go Live/` before live split
- [ ] **PROC-007** Formal Go before live promotion

---

## Weekend — week of 2026-05-26 (read-only tools; no trader edits)

- [ ] **TOOL-011** **Strategy Analyzer MVP** — CLI + markdown report (mirror Trade Analyzer pattern)
  - **Inputs:** `signals.csv`, `trades.db`, `orders.csv` (paper; optional live worktree)
  - **Outputs:** per-symbol signal counts (BUY/SELL/NO_DATA), filter breakdown (EMA/RSI/VWAP), signal→trade linkage, closed round-trip stats
  - **Feeds:** **EVAL-003** (VWAP week), **EVAL-004** (candidate behavior)
  - **Scope:** ~1–2 days; `Documentation/Strategy Analyzer/` or extend Trade Analyzer; **no** `Alpaca_Trader.py` changes
  - **Gate:** `py session_review.py` after add; use report for research only — **no** live strategy/rule changes during control week
- [ ] **(B)** Document `BAR_DATA_MODE` in `Documentation/README.md` + `SESSION_NOTES` Trader start (~30 min)

---

## Weekend (2026-05-30/31) + Monday (2026-06-01)

**Context:** Alpaca/FINRA **PDT retires 2026-06-04**; live has **no fills until ~June 2**. Append-only. Paper lane = AWS VM unit-test host. Git: moratorium lifted — see `git-promote-safety.mdc`.

### Saturday/Sunday — paper symbol reselection
- [ ] **WKND-SYM-001** **Reselect PAPER symbols** from weekend screen/backtest. Current set: **UPXI, RDW, SOBR, RXT, NOK, ASST, PIII, MARA, AM** (MARA/AM added for **parity** — reselect on merit). On change, update in **both** lanes (if keeping parity):
  - `SYMBOLS` in `Alpaca_Trader.py`
  - `FORMAL_TEST_SYMBOLS` in `Alpaca_Trader.py`
  - dashboard `SYMBOLS` (paper `Dashboard/strategy_trader_dashboard.html`; live `Dashboard/live-dashboard.html`)
  - Gate: `py test_suite.py` + `py dashboard_account_tests.py`; **no agent git** — file copy paper→live when Ken asks

### Monday 2026-06-01 — paper trader cutover to AWS VM
- [ ] **WKND-VM-001** **Cut over PAPER trader from local desktop → AWS paper VM** (`i-0ec1951312170ffb2`). Subtasks:
  - [ ] **WKND-VM-001a** Sync current code (**v2.23.9**: MARA/AM, heartbeat pulse, paper PDT bypass, `trader_contract.py`, restored `schwab_token_backup.py`) to VM per `Scripts/vm_copy_manifest.txt`
  - [ ] **WKND-VM-001b** Complete `Documentation/AWS_PAPER_VM.md` steps **2C–2E** (Python/deps, test gates, scheduled task, cutover)
  - [ ] **WKND-VM-001c** **CRITICAL — single publisher:** stop the **local desktop** paper instance **before** the VM starts so only **ONE** process publishes `data.json` to S3
  - [ ] **WKND-VM-001d** Verify dashboard **data-age stays fresh** after cutover (S3 `data.json` updating from VM)

### Reference — pending decisions (no action this weekend unless Ken confirms)
- [ ] **WKND-REF-001** Schwab cash-account plan — **Q1** (intraday long-only — *recommended*) and **Q2** (PoC-light infra — *recommended*) await confirm in `Documentation/SCHWAB_TRADER_PLAN.md`
- [ ] **WKND-REF-002** Optional later: source-level **parity check** of live `Scripts/` vs paper

---

## P3 — Research (non-blocking)

- [ ] **EVAL-005** S/R context only (TOS — no engine change)
- [ ] **EVAL-006** Volume / ADX filters — research
- [ ] **EVAL-004** Candidate review vs paper
- [ ] **TOOL-005** TOS S/R workspace
- [ ] **PROC-006** Candidate Excel: Filter + FilterCriteria
- [ ] **TOOL-004** Refresh candidate backtest when universe changes
- [ ] TradingView Plus (optional chart context)
- [ ] USIC — do not enter on $1k paper without new evidence

---

## P4 — Maintenance / docs

- [x] Repo tree cleanup — obsolete copies → `Archive/` (2026-05-21); index `Archive/README.md`
- [x] Old `schwab_token_old_*` / `trading_keys.txt` — **no action** (leave local; not needed)
- [ ] **email_alerter.py** — footer/changelog/docs
- [x] **REL-001** Release note every build — enforced in `.cursor/rules/promote-and-release-gate.mdc` (same-session docs + definition-of-done checklist; 2026-06-06 backfill complete)
- [x] **REL-005** Dashboard **v2.0.107** (paper) + **v2.0.75** (live) deployed 2026-05-22 PM; PRE runs `dashboard_account_tests.py` (**25**) + `dashboard_gate_contract.py` (`deploy.py` v1.2.1)
- [ ] **CRIT-008/009** Git tag + rollback per release
- [ ] **OPS-008** Request Alpaca live account
- [ ] WealthCouncil website redesign
- [ ] AWS cloud deployment evaluation

---

## Do not change yet

- EMA/RSI bands from short replay alone
- Re-enable Schwab 1m in ratchet
- VWAP as live entry gate
- USIC on $1k paper

---

## Operational register (Open / Future)

| ID | Priority | Status | Task | Owner |
|----|----------|--------|------|-------|
| CRIT-001 | High | Open | Track average Working Balance gain | Trading CoE |
| CRIT-002 | High | Open | Monitor drawdown acceptability | Trading CoE |
| CRIT-003 | High | Open | Confirm R:R remains favorable | Trading CoE |
| CRIT-004 | High | Open | Compare actual trades to backtest expectation | Trading CoE |
| CRIT-005 | Critical | Open | STALE_BAR guard shipped; verify in live RTH session | Operations |
| CRIT-006 | Critical | Open | Prevent duplicate trader instance | Operations |
| CRIT-007 | High | Done | Dashboard display trust — automated suite + live `data.json` (agent) | Agent |
| DATA-001 | Med | Cancelled | Dashboard-only FIFO; **no trader change** for P/L display (Ken) | — |
| CRIT-008 | Critical | Open | Confirm Git baseline exists | Governance |
| CRIT-009 | High | Open | Confirm rollback path | Governance |
| PROC-001 | Critical | Done | Task Scheduler 8:20 `run_session_review.cmd` | Automation |
| OPS-007 | High | Open | Post-market: watchdog restart + stale data.json check (no trader edit) | Automation |
| OPS-008 | Med | Open | Post-market: ratchet poll survives ConnectionError (Ken approves trader diff) | Trader |
| OPS-009 | Low | Open | NSSM service or VPS for true unattended | Operations |
| PROC-002 | Critical | Open | Enforce no market-hours code changes | Governance |
| PROC-003 | High | Open | Run post-market review | Operations |
| PROC-004 | High | Open | Maintain daily notes | Operations |
| PROC-005 | High | Open | Run Friday EOD review | Operations |
| PROC-006 | Medium | Open | Treat screens as independent inputs | Trading CoE |
| PROC-007 | Critical | Open | Keep paper/control before live | Governance |
| TECH-002 | Critical | Open | Use completed Schwab 5-minute bars | Trading CoE |
| TECH-006 | High | Open | Verify EOD flatten | Operations |
| TECH-008 | High | Open | Publish and verify data.json | Operations |
| TECH-009 | Critical | Open | Implement single-instance guard | Operations |
| TOOL-001 | Critical | Open | Create or confirm start_trader.ps1 | Operations |
| TOOL-002 | Critical | Open | Configure weekday scheduled start | Operations |
| TOOL-003 | High | Done | Schwab startup MARA probe + days-to-expiry | Operations |
| TOOL-011 | High | Open | Strategy Analyzer MVP (weekend; signals + trades report) | Trading CoE |
| SCHWAB-STOP-001 | High | Open | Manual-position stops via config file + Schwab API (SAN et al.; weight 0) | Ken / Agent |
| SCHWAB-VOL-001 | Med | Open | Post-2 PM ET entries require volume ≥ 2M shares | Ken / Agent |
| TOOL-005 | Low | Open | Maintain S/R visualization workspace | Trading CoE |
| TOOL-006 | High | Open | Verify dashboard upload path | Operations |
| TOOL-007 | Critical | Done | Initialize or confirm repository | Governance |
| TOOL-008 | Critical | Done | Create .gitignore | Governance |
| TOOL-009 | High | Open | Create AWS Lightsail Windows instance | Operations |
| TOOL-010 | High | Open | Install runtime dependencies | Operations |
| REL-001 | Critical | Done | Same-session release notes in `promote-and-release-gate.mdc`; 2026-06-06 backfill | Governance |
| REL-002 | Medium | Open | Populate Change Version only when modified | Governance |
| REL-003 | High | Open | Tag known-good paper-control release | Governance |
| REL-004 | Medium | Open | Adopt branch model | Governance |
| REL-005 | High | Done | Dashboard v2.0.92 deployed 2026-05-22 (Go/No-Go layout) | Operations |
| REL-006 | Critical | Open | Block non-critical release during market | Governance |
| EVAL-001 | High | Open | Record daily Working Balance change | Trading CoE |
| EVAL-002 | High | Future | Review every fill during first live week | Operations |
| EVAL-003 | High | Open | Run end-of-week VWAP comparison | Trading CoE |
| EVAL-004 | Medium | Open | Review top 10 selected candidate behavior | Trading CoE |
| EVAL-005 | Low | Open | Evaluate support/resistance as context | Trading CoE |
| EVAL-006 | Medium | Open | Evaluate volume and ADX filters | Trading CoE |
| EVAL-007 | High | Future | Run post-control summary | Governance |
| OPS-001 | Critical | Open | Confirm startup banner | Operations |
| OPS-002 | High | Open | Confirm SOD reconcile | Operations |
| OPS-003 | Medium | Open | Monitor pulse logging | Operations |
| OPS-004 | High | Open | Monitor alerts | Operations |
| OPS-005 | High | Done | Observe first live scan (May 18 — complete) | Operations |
| OPS-006 | High | Open | Confirm trader exits cleanly | Operations |
| LOG-001 | High | Done | `order_events` + `logs/orders_YYYY-MM-DD.csv`; trader **2.22.28** | Operations |
| OPS-007 | Medium | Open | Note anomalies in daily log | Operations |
| OPS-008 | Low | Open | Request Alpaca live account | Operations |
| READY-001 | High | Open | Paper-run from VPS | Operations |
| READY-002 | Critical | Open | Securely transfer settings and token | Operations |
| READY-003 | High | Open | Disable sleep and control updates | Operations |
| READY-005 | Critical | Future | Confirm live base_url and keys | Operations |
| READY-006 | Critical | Future | Record formal Go/No-Go | Governance |
| SCALE-001 | Critical | Done | Clean Git baseline before live split | Governance |
| SCALE-002 | Critical | Open | Create separate live runner folder | Operations |
| SCALE-003 | Critical | Open | Create live branch promotion path | Governance |
| SCALE-004 | Critical | Done | Separate paper/live configs (`Trading\paper`, `Trading\live`) | Operations |
| SCALE-005 | Critical | Open | Require live startup confirmation | Operations |
| SCALE-006 | Critical | Open | Separate paper and live dashboard data | Operations |
| SCALE-007 | High | Done | Document source-of-truth boundaries | Trading CoE |
| SCALE-008 | Critical | Open | Mitigate Schwab token/stale data risks | Operations |
| SCALE-009 | High | Open | Create controlled watchlist workflow | Trading CoE |
| SCALE-010 | Critical | Open | Use separate paper/live terminals | Operations |
| SCALE-011 | Critical | Open | Add environment-aware single-instance lock | Operations |
| SCALE-012 | High | Open | Separate paper and live runtime logs | Operations |
| SCALE-013 | Critical | Future | Run live with reduced scope | Operations |
| SCALE-014 | Critical | Future | Keep paper testing isolated during live | Governance |
| SCALE-015 | Medium | Future | Defer VPS until local live environment is stable | Operations |
| TECH-011 | Medium | Future | Review activity log source on next trader change | Operations |

---

## Completed

Full historical log: `Archive/TODO_legacy/1_List_May_15.txt`

- [x] Consolidated todos into `TODO_master.md` (2026-05-21)
- [x] Project cleanup: `Archive/` layout, legacy todos → `Archive/TODO_legacy/`
- [x] Second archive pass: handoffs, design drafts, old token backup, backtest xlsx → `Archive/` (2026-05-21)
- [x] TOOL-001 / TOOL-002 — Task Scheduler weekday auto-start (~8:15 AM CT)
- [x] Third archive pass: `Future Consideration/`, `strategies.json`, mindmap, contingency doc, root `data.json` snapshot, Archive root tidy (2026-05-21)
- [x] P/L = Alpaca fills only (v2.22.17+)
- [x] Formal test symbols: CDXS, BLZE, MARA
- [x] `.gitignore` + git baseline commit (`1a8c54c` paper baseline per handoff)
- [x] `DATA_JSON_CONTRACT.md` / verify-first rules in `.cursor/rules/`
- [x] CDXS incident documented; ratchet + dashboard P/L fixes shipped (v2.22.12–2.22.17)
- [x] **2026-05-21 night — pre-open hardening (reactive, should have been pre-release):**
  - [x] Startup banner: TP **kept** when ratchet arms; trail `min($0.50, 2% entry)` (`Alpaca_Trader.py`)
  - [x] `run_trader.cmd schedule`: removed `pause` (Task Scheduler must not block)
  - [x] `test_suite.py`: CDXS-like trail + `test_ratchet_keeps_bracket_tp_in_source` — **49/49 passed**
  - [x] `AGENTS.md` / `SESSION_NOTES.md` / `Documentation/README.md` doc map (operator + agent)
- [x] May 18 first live scan / EOD lifecycle verified (shake-out)
- [x] **Dashboard v2.0.74** (2026-05-21): Working Balance uses **realized P/L** not fill cash; **Realized** subline; activity **SELL_SHORT**; reverted wrong Alpaca ~$400k BP headline (v2.0.71–72)
- [x] **`dashboard_account_contract.py`** — `FORMAL_TEST_MAY21_ACTIVITY`; FIFO long/short P/L
- [x] **`dashboard_account_tests.py`** — 15 scenarios incl. Playwright (all May-21 fills, cards, filter)
- [x] **`deploy.py` v1.2.1** — dashboard PRE: HTML contract + tests must pass before upload
- [x] **`.cursor/rules/dashboard-account-gates.mdc`** — agent: no deploy without tests; user-first debugging
- [x] **MON-001 broker evidence** (2026-05-21): Alpaca — 3 bracket winners; stop legs replaced→filled; TP limits canceled with 0 fill (exit via stop). Residual log/DB gaps → **minor risk** (see table above).
- [x] **Dashboard Go/No-Go layout v2.0.86–2.0.92** (2026-05-22, Ken-approved deploy):
  - [x] Positions + gates one row; gates card **same width as Framework** (`4fr` / `1fr`)
  - [x] Compact grid: label · **BT** · **Paper** (activity FIFO metrics) · **LIVE** (paper: grey title only, no column boxes)
  - [x] No horizontal scroll in gates card; tighter label→BT spacing
  - [x] `dashboard_gate_layout_tests.py` (4 Playwright + Python scenarios); PRE gate snippets in `deploy.py`
  - [x] **Deployed** `strategy_trader_dashboard.html` → **v2.0.92** on https://sweetstrategytrader.com/dashboard.html
- [x] **Paper dashboard v2.0.93–2.0.94** (2026-05-22): SYMBOLS = CDXS/BLZE/MARA; PAPER banner; Working Balance from `data.json` `working_balance` (not $1k constant alone)
- [x] **Live dashboard v2.0.58–2.0.63** (2026-05-22): layout; framework FIFO snapshot; open P/L % from broker; **v2.0.63** spike TDZ fix (No data pill)
- [x] **Paper dashboard v2.0.95–2.0.100** (2026-05-22): $1k+P/L framework; FIFO realized; signal metrics rows; open-position P/L % from `unrealized_pl`
- [x] **Trader v2.22.22–2.22.24** (2026-05-22): paper offset carry; working balance formula; FIFO realized (not cash-flow)
- [x] **Strategy_Trader_Live sync** (2026-05-22): worktree files = paper trader **2.22.24** + live-dashboard **2.0.63**
- [x] **Settings lanes** (2026-05-22): `Trading\paper\` + `Trading\live\` single `broker` block each; `config_loader` 1.6.0; `setup_settings.py`; paper keys verified (401 → fixed)
- [x] **Live keys** saved + encrypted in `Trading\live\`; live trader smoke **2026-05-22 ~10 AM CT** — `live-data.json` **v2.22.24**, dashboard LIVE · MARKET OPEN
- [x] **Dashboard PM release 2026-05-22** — paper **v2.0.101→2.0.107**, live **v2.0.69→2.0.75**: Buying Power Overall/Current + ledger; Go/No-Go **No trades**; paper/live JS parity (`sessionBuyingPowerLedger`, signal scan); Signal scan above Potential Trade; Ken approved gates/BP layout
- [x] **`dashboard_account_contract.py`** — `paper_buying_power_ledger`, `today_trade_cash_flows`, `opening_equity`; gate **No trades** when no closes
- [x] **`dashboard_account_tests.py`** — BP May21 + hypothetical + mock image; **25** scenarios on deploy PRE

---

## One-liner

Prove **$1+ protection on Alpaca** on one path; if not, Schwab stabilize — automation reconsidered later, elsewhere.
