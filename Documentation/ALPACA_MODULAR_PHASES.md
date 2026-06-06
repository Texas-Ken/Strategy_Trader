# Alpaca trader — phased modular architecture

**Status:** Planning (Ken approved direction 2026-06-06)  
**Goal:** Split the ~4,600-line Alpaca monolith into five engines without changing live behavior per phase.  
**Reference layout:** Schwab lane already splits engine + `schwab_execution`, `schwab_sizing`, `schwab_ratchet`, dashboard publish.

**Governance:** Paper first → `trader_account_tests.py` + backtest smoke → Ken sign-off → live promote (`Live/PROMOTE_CHECKLIST.md`).  
**Shim rule:** `Paper_Alpaca_Trader.py` / live runner must keep importing; tests may patch `Alpaca_Trader.*` until a later phase.

---

## Target architecture (five engines)

```
┌─────────────────────────────────────────────────────────────┐
│  Market Data Engine  →  bars, clock, live quotes, VWAP      │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────┐
│  Strategy Engine     →  signal, confidence, target notional │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────┐
│  Risk Engine         →  caps, PDT, shortable, lockouts, EOD │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────┐
│  Order Router        →  bracket submit, cancel, flatten     │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────┐
│  Execution Engine    →  fills, reconcile, ratchet, protect  │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
                    (optional) Dashboard Publisher → S3 JSON
```

| Engine | Decides / does | Must NOT do |
|--------|----------------|-------------|
| **Market Data** | Fetch & normalize bars; session VWAP; market clock; optional live last trade | Orders, sizing, P/L accounting |
| **Strategy** | EMA/RSI signal; confidence tiers; requested notional (no broker) | Broker calls; hard caps |
| **Risk** | Allow/deny + reason tags; exposure cap; capital guard; PDT; shortable; daily loss; EOD lockout | Submit orders |
| **Order Router** | Build & send orders (bracket, market flatten, cancel); map API errors | Signal logic; FIFO P/L |
| **Execution** | Pending reconcile; ratchet; stop replace; exit protection; stop-out / T+2 state | Signal generation |

**Dashboard publisher** stays outside the five engines (feeds off Execution + account APIs); do not mix display FIFO into Strategy or Risk.

---

## Current code map (Alpaca monolith v2.23.x)

| Engine | Today (in monolith or existing module) |
|--------|----------------------------------------|
| **Market Data** | `market_data.py`, `schwab_data.py`, `alpaca_data.py` (`get_live_trade_price`); in-file: `session_vwap`, `vwap_context`, `market_is_open`, `seconds_to_close` |
| **Strategy** | `compute_signal`, `compute_confidence_scores`, `entry_notional_for_signal`, `confidence_size_pct`, EMA/RSI/ATR helpers |
| **Risk** | `capital_guard_allows_order`, `live_pdt_entry_blocked_reason`, `alpaca_symbol_shortable`, `daily_loss_lockout_active`, `entry_lockout_active`, EOD flags, T+2 / stop-out sets; `trader_contract.max_deployed_notional` |
| **Order Router** | `submit_bracket_order`, `log_order_error_once`, `close_*`, `unwind_all_positions`, `eod_flatten`, cancel helpers |
| **Execution** | `reconcile_pending_orders`, `manage_position_profit_ratchets`, `ensure_position_exit_protection`, `refresh_symbols_stopped_out_today`, bracket leg find/replace |
| **Dashboard (adjacent)** | `write_dashboard_data`, `get_realized_pl_*`, `get_regulatory_fees_*`, `get_recent_alpaca_fills`, `get_closed_trade_metrics` |

**Runner:** `run()` main loop wires scan → strategy → risk → router → execution → dashboard.

---

## Proposed package layout (end state)

```
engines/
  market_data/          # wrap existing market_data + schwab_data + alpaca quotes
    __init__.py
    bars.py
    clock.py
    live_quotes.py
  strategy/
    signals.py            # EMA cross, HOLD/BUY/SELL
    confidence.py         # tiers, notional request
  risk/
    exposure.py           # 40% cap, capital guard
    gates.py              # PDT, shortable, lockout, EOD, T+2, stop-out
  orders/
    router.py             # submit_bracket_order, flatten, cancel
    alpaca_adapter.py     # thin api.* wrapper for test mocks
  execution/
    reconcile.py
    ratchet.py
    protection.py
  dashboard/              # optional phase — S3 feed only
    feed.py
runners/
  alpaca_paper_runner.py  # thin: load settings, loop, call engines
  alpaca_live_runner.py
```

Paper and live share `engines/*`; runners differ only in env, S3 key, lane flags.

---

## Phases (behavior-neutral extractions)

Each phase: **one PR-sized slice**, paper soak, tests green, then live promote if execution-touching.

### Phase 0 — Base contract (no file moves yet)

- [ ] **MOD-000** Document engine boundaries (this file) + agree reason-tag enum (`BLOCKED_CAP`, `BLOCKED_PDT`, …).
- [ ] **MOD-001** Add `engines/` package with **protocol/dataclass stubs only** (`SignalDecision`, `RiskVerdict`, `OrderRequest`, `FillEvent`).
- [ ] **MOD-002** Wire stubs from monolith via **facade functions** (monolith still implements; new module defines types).
- **Gate:** `py trader_account_tests.py` + import smoke; **no live restart required**.
- **Estimate:** 1–2 days.

### Phase 1 — Market Data Engine

- [ ] **MOD-010** Extract `session_vwap`, `vwap_context`, bar fetch wrapper → `engines/market_data/bars.py`.
- [ ] **MOD-011** Extract clock helpers → `engines/market_data/clock.py` (`market_is_open`, `seconds_to_close`).
- [ ] **MOD-012** Extract live quote poll → `engines/market_data/live_quotes.py` (paper lane only paths).
- **Gate:** backtest scripts that patch bars still pass; one paper RTH session unchanged logs.
- **Estimate:** 2–3 days.

### Phase 2 — Strategy Engine

- [ ] **MOD-020** Extract `compute_signal`, EMA/RSI/ATR, `ema_cross_lookback` → `engines/strategy/signals.py`.
- [ ] **MOD-021** Extract confidence + `entry_notional_for_signal` → `engines/strategy/confidence.py` (returns **requested** notional, not clipped).
- **Gate:** dual-side backtest on watchlist unchanged P/L vs baseline commit.
- **Estimate:** 2–3 days.

### Phase 3 — Risk Engine

- [ ] **MOD-030** Extract `capital_guard_allows_order`, `max_deployed_notional` usage → `engines/risk/exposure.py`.
- [ ] **MOD-031** Extract PDT, shortable, daily loss, entry/EOD lockout, T+2, stop-out → `engines/risk/gates.py`.
- [ ] **MOD-032** Single entry point: `risk_verdict(symbol, side, context) -> RiskVerdict`.
- **Gate:** `trader_account_tests.py` + capital guard scenarios; paper restart banner unchanged.
- **Estimate:** 3–4 days.

### Phase 4 — Order Router

- [ ] **MOD-040** Extract `submit_bracket_order`, `log_order_error_once` → `engines/orders/router.py`.
- [ ] **MOD-041** Extract flatten/unwind/EOD cancel paths → `engines/orders/lifecycle_orders.py`.
- [ ] **MOD-042** `AlpacaOrderAdapter` class wrapping `api.submit_order` / cancel (mock point for tests).
- **Gate:** paper bracket submit + shortable block unchanged; no new alert emails.
- **Estimate:** 3–4 days.

### Phase 5 — Execution Engine

- [ ] **MOD-050** Extract `reconcile_pending_orders`, status mapping → `engines/execution/reconcile.py`.
- [ ] **MOD-051** Extract ratchet stack → `engines/execution/ratchet.py` (mirror `schwab_ratchet.py` structure).
- [ ] **MOD-052** Extract exit protection + stale/profit-bank → `engines/execution/protection.py`.
- **Gate:** MON-001 style ratchet regression; `trade_logger` order events unchanged.
- **Estimate:** 4–5 days.

### Phase 6 — Dashboard publisher (adjacent, not a sixth engine)

- [ ] **MOD-060** Extract `write_dashboard_data` + P/L/fee helpers → `engines/dashboard/feed.py`.
- **Gate:** `py dashboard_account_tests.py` (38 pass); deploy dashboard if HTML contract changes.
- **Estimate:** 2–3 days.

### Phase 7 — Thin runner + paper/live unify

- [ ] **MOD-070** `run()` becomes orchestration only (~800–1,200 lines).
- [ ] **MOD-071** Paper + live share `engines/*`; versioned file imports engines.
- [ ] **MOD-072** Update backtest `backtest_env.py` patches to target adapters.
- **Gate:** full `test_suite.py`; paper 1 week soak; Ken live promote.
- **Estimate:** 5–7 days.

---

## Timeline summary

| Scope | Calendar time (focused) |
|-------|-------------------------|
| Phase 0–2 (base + data + strategy) | ~1–2 weeks |
| Phase 3–5 (risk + router + execution) | ~2–3 weeks |
| Phase 6–7 (dashboard + thin runner) | ~1–2 weeks |
| **Total to Schwab-like modular Alpaca** | **~4–6 weeks** |

Aggressive (agent-assisted, paper-only soak shortened): **~3–4 weeks**.  
Conservative (live promote after each execution phase): **~6–8 weeks**.

---

## Rules (non-negotiable)

1. **No behavior change per phase** — refactor only; changelog notes `MOD-xxx` extraction.
2. **Paper lane first** every phase; live only after Ken promote.
3. **Dashboard math stays in dashboard engine** — not Strategy/Risk.
4. **Keep `trader_contract.py`** as shared money math; engines import it.
5. **Do not git-promote** under moratorium — file copy + ACTIVE.json per existing gate.
6. **One phase per restart cycle** when possible — easier rollback.

---

## Success criteria (done)

- [ ] Monolith runners ≤ ~1,200 lines each (paper/live).
- [ ] Five engines importable and unit-testable in isolation.
- [ ] Backtest + `trader_account_tests` + `dashboard_account_tests` pass without patch rewrites.
- [ ] Live/paper parity table in `TODO_master.md` updated; no undocumented lane splits.

---

## Related

- Schwab reference: `Traders/schwab/live/Live_Schwab_Trader_v1.4.1_*.py` + `schwab_execution.py`, `schwab_sizing.py`, `schwab_ratchet.py`
- `TODO_master.md` → **MOD-PHASE-001**
- `Live/PROMOTE_CHECKLIST.md` — live cherry-pick rules
