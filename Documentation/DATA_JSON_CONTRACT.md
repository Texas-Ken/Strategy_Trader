<p align="center">
  <img src="images/strategy_trader_logo.png" alt="Strategy Trader logo" width="300">
</p>

# data.json contract (paper dashboard)

**Owner:** Ken. **Broker record of truth:** Alpaca FILL activities.

## Paper vs live (display lanes)

| Lane | Dashboard | Balance shown |
|------|-----------|----------------|
| **Paper** | `dashboard.html` | **Simulated $1,000 framework** + FIFO realized since reset + open P/L. Alpaca paper is **margin** (~$100k default) for **PDT / day-trade headroom** — broker equity on optional stale subline only, **not** the headline. |
| **Live** | `live-dashboard.html` | **Alpaca cash account equity** from `live-data.json` (`account.equity`) — real money, no $1k simulation. |

Paper fills/P/L still come from Alpaca `activity_log` (broker truth); only the **equity headline** is simulated.

## Session P/L (displayed on dashboard)

| What | Source | Rule |
|------|--------|------|
| **Trades (realized today)** | `activity_log[].amount` for FILLED BUY/SELL on today's ET date | Sum of signed cash from Alpaca fills in allowed symbols |
| **Open pos** | `account.unrealized_pl_today` or position rows | |
| **Working balance (paper)** | `simulated_equity` ($1,000) + `realized_pl_since_reset` + `unrealized_pl_today` | Trader `working_balance` uses same formula (v2.22.23+) |

## account fields (trader v2.22.17+)

| Field | Meaning |
|-------|---------|
| `realized_pl_today` | **Same as Trades line** — `get_realized_pl_today()` Alpaca FILL sum (ET today) |
| `realized_pl_wb_delta` | Diagnostic: working balance change minus open P/L — **not** for UI |
| `activity_log` | Recent Alpaca fills; dashboard Trades uses this in paper mode |

## positions[] (open positions table)

| Field | Meaning |
|-------|---------|
| `stop_price` | Working sell-stop (long) or buy-stop (short) from Alpaca open/held orders. **Trader v2.23.6+**; dashboard Stop column reads this only (not inferred). |

## Forbidden

- Do **not** publish `framework_trades_pl` (removed v2.22.17).
- Do **not** drive dashboard Trades from `closes.csv` / `get_framework_realized_pl_today()`.
- Do **not** add a second realized field that disagrees with `activity_log` without explicit user approval.

## Internal audit only

- `closes.csv`, `orders.csv`, `get_framework_realized_pl_today()` — replay and post-mortems, not operator P/L.

## Agent checklist before any P/L change

1. Read live `data.json` and cite `activity_log` amounts.
2. Read `Documentation/DATA_JSON_CONTRACT.md`.
3. If Alpaca fills ≠ closes.csv, **report both**; default display = Alpaca.
4. Ask before adding any new override field.
