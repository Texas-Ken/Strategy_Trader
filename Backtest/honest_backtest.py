"""
Honest backtest for Alpaca_Trader v2.11.0 (trail disabled).

Mirrors the live trader EXACTLY:
- 5-minute bars (not 1-min like backtest.py v1.8.3)
- Fixed 2% stop, never moves
- 2R take-profit
- 20% sizing of working budget
- Whole-share quantities
- No phantom rebalance
- Intrabar stop/TP check against bar high/low
- BUY-only (shorts disabled per current spec)

Runs on synthetic 5-min bars across many seeds so we get a
distribution of outcomes, not a single lucky draw.
"""
import numpy as np
import pandas as pd

# ---- Strategy parameters (verbatim from Alpaca_Trader.py v2.11.0) ----
EMA_FAST           = 20
EMA_SLOW           = 50
RSI_PERIOD         = 14
RSI_OVERBOUGHT     = 70
RSI_OVERSOLD       = 30
BARS_NEEDED        = max(EMA_SLOW + 5, RSI_PERIOD + 5)
STOP_LOSS_PCT      = 0.02
TAKE_PROFIT_R_MULT = 2.0
POSITION_SIZE_PCT  = 0.20
STARTING_EQUITY    = 1_000.00

def ema(s, p):
    return s.ewm(span=p, adjust=False).mean()

def rsi(s, p=RSI_PERIOD):
    d = s.diff()
    g = d.clip(lower=0).ewm(alpha=1/p, adjust=False).mean()
    l = (-d).clip(lower=0).ewm(alpha=1/p, adjust=False).mean()
    rs = g / l.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))

def compute_signal(bars):
    if len(bars) < BARS_NEEDED:
        return "HOLD"
    c    = bars["close"]
    f    = ema(c, EMA_FAST)
    s    = ema(c, EMA_SLOW)
    r    = rsi(c).iloc[-1]
    if (f.iloc[-2] <= s.iloc[-2]) and (f.iloc[-1] > s.iloc[-1]) and r < RSI_OVERBOUGHT:
        return "BUY"
    # SELL signals exist in code but shorts disabled in live trader
    return "HOLD"

def generate_5min_bars(n=2_000, start=20.0, seed=42, vol=0.004):
    """Generate plausible 5-min bars with regime cycles so crossovers actually occur."""
    rng = np.random.default_rng(seed)
    rets = rng.normal(0, vol, n) + np.sin(np.linspace(0, 10*np.pi, n)) * 0.002
    price = start * np.exp(np.cumsum(rets))
    spread = price * vol * 0.5
    open_ = np.roll(price, 1); open_[0] = price[0]
    high = np.maximum.reduce([open_, price, price + np.abs(rng.normal(0,1,n))*spread])
    low  = np.minimum.reduce([open_, price, price - np.abs(rng.normal(0,1,n))*spread])
    idx = pd.date_range("2026-04-01 09:30", periods=n, freq="5min")
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": price}, index=idx)

def run_backtest(symbols_seeds):
    """Run the patched strategy across a portfolio of symbols."""
    bar_data = {sym: generate_5min_bars(n=2_000, start=p, seed=s) for sym, p, s in symbols_seeds}
    equity = STARTING_EQUITY
    positions = {}   # sym -> {entry, qty, stop, tp}
    trades = []
    n_bars = 2_000

    for i in range(BARS_NEEDED, n_bars):
        for sym, _, _ in symbols_seeds:
            bars = bar_data[sym]
            bar  = bars.iloc[i]

            # Check open position for exit (intrabar high/low)
            if sym in positions:
                p = positions[sym]
                hit_sl = bar["low"]  <= p["stop"]
                hit_tp = bar["high"] >= p["tp"]
                if hit_sl or hit_tp:
                    exit_px = p["stop"] if hit_sl else p["tp"]
                    pnl = (exit_px - p["entry"]) * p["qty"]
                    equity += pnl
                    trades.append({
                        "symbol": sym, "entry": p["entry"], "exit": exit_px,
                        "qty": p["qty"], "pnl": pnl,
                        "reason": "SL" if hit_sl else "TP",
                    })
                    del positions[sym]

            # Check for new entry (only if flat)
            if sym not in positions:
                sig = compute_signal(bars.iloc[:i+1])
                if sig == "BUY":
                    px = bar["close"]
                    qty = max(int(equity * POSITION_SIZE_PCT / px), 1)
                    if qty * px > equity:  # can't afford
                        continue
                    risk = px * STOP_LOSS_PCT
                    positions[sym] = {
                        "entry": px, "qty": qty,
                        "stop": round(px - risk, 4),
                        "tp":   round(px + risk * TAKE_PROFIT_R_MULT, 4),
                    }

    return equity, trades

# ---- Run across multiple seeds for distribution of outcomes ----
results = []
all_trades_aggregate = []
base_symbols = [("SYM_A", 13.50), ("SYM_B", 27.00), ("SYM_C", 4.50)]

for run_id in range(15):
    seeds = [(sym, p, run_id * 100 + i) for i, (sym, p) in enumerate(base_symbols)]
    eq, trades = run_backtest(seeds)
    all_trades_aggregate.extend(trades)
    if not trades:
        continue
    df = pd.DataFrame(trades)
    wins = (df["pnl"] > 0).sum()
    results.append({
        "run": run_id,
        "n_trades": len(df),
        "win_rate": wins / len(df) * 100,
        "tps": int((df["reason"] == "TP").sum()),
        "sls": int((df["reason"] == "SL").sum()),
        "total_pnl": df["pnl"].sum(),
        "final_equity": eq,
        "return_pct": (eq / STARTING_EQUITY - 1) * 100,
    })

res_df = pd.DataFrame(results)
print("="*70)
print(f"Backtest of Alpaca_Trader v2.11.0 (trail disabled) — 15 seed runs")
print(f"3 symbols, ~2000 5-min bars each (~10 trading days)")
print("="*70)
print()
print(res_df.to_string(index=False, float_format=lambda x: f"{x:.2f}"))
print()
print("="*70)
print("AGGREGATE STATISTICS")
print("="*70)
print(f"  Runs with trades        : {len(res_df)} / 15")
print(f"  Median trades per run   : {res_df['n_trades'].median():.0f}")
print(f"  Median win rate         : {res_df['win_rate'].median():.1f}%")
print(f"  Median return %         : {res_df['return_pct'].median():.2f}%")
print(f"  Mean return %           : {res_df['return_pct'].mean():.2f}%")
print(f"  Std dev return %        : {res_df['return_pct'].std():.2f}%")
print(f"  Best run                : {res_df['return_pct'].max():.2f}%")
print(f"  Worst run               : {res_df['return_pct'].min():.2f}%")
print(f"  Pct of runs profitable  : {(res_df['return_pct'] > 0).mean()*100:.0f}%")
print(f"  Total TPs hit           : {res_df['tps'].sum()}")
print(f"  Total SLs hit           : {res_df['sls'].sum()}")
print(f"  TP : SL ratio           : {res_df['tps'].sum() / max(res_df['sls'].sum(), 1):.2f}")
print()
print("GATE CHECK (median across seeds)")
print(f"  Win rate > 40%          : {'PASS' if res_df['win_rate'].median() > 40 else 'FAIL'} ({res_df['win_rate'].median():.1f}%)")
at = pd.DataFrame(all_trades_aggregate)
if len(at) > 0:
    wins_df = at[at["pnl"] > 0]
    loss_df = at[at["pnl"] <= 0]
    avg_w = wins_df["pnl"].mean() if len(wins_df) else 0
    avg_l = abs(loss_df["pnl"].mean()) if len(loss_df) else 1
    rr = avg_w / avg_l if avg_l else 0
    print(f"  R:R > 1.5:1             : {'PASS' if rr > 1.5 else 'FAIL'} ({rr:.2f}:1)")
print(f"  Total return > 0%       : {'PASS' if res_df['return_pct'].median() > 0 else 'FAIL'} (median {res_df['return_pct'].median():.2f}%)")
print()
