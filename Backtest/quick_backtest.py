"""
===============================================================
Program: quick_backtest.py
Version: 1.0.0
Date:    2026-05-14
Author:  Ken + Claude AI
Description:
    Lightweight directional backtest using DAILY bars from
    yfinance. Mirrors the Strategy Trader signal logic
    (20/50 EMA + RSI 30/70 + 2% stop + 2R take-profit) but
    runs on daily bars instead of 1-minute bars.

    Purpose: get a fast directional read on whether a symbol's
    PRICE STRUCTURE is friendly to the strategy, before
    committing to a full Alpaca backtest run.

    What this is NOT:
    - Not a substitute for backtest.py
    - Daily-bar EMA crossovers fire far less often than 1-min,
      so trade counts will be tiny (often 1-5 per symbol)
    - Numbers will NOT match backtest.py output
    - Use only as a sanity check / hypothesis-testing tool

    Run:
        pip install yfinance pandas
        python quick_backtest.py

    Output:
        Console table with per-symbol stats:
        return%, win rate, trade count, max drawdown%, edge score

Changelog:
    1.0.0 - Initial release. Mirrors Alpaca_Trader 1.9.0
            signal logic exactly: 20/50 EMA crossover, RSI 14
            with 70/30 thresholds, 2% fixed stop, 2R TP.
===============================================================
"""

import sys
from datetime import datetime

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
except ImportError:
    print("Missing deps. Run: pip install yfinance pandas numpy")
    sys.exit(1)

# ===============================================================
# CONFIG — mirrors Alpaca_Trader.py constants
# ===============================================================
SYMBOLS = [
    # Existing watchlist
    "GRRR", "LWLG", "POET", "ABCL", "FCEL",
    "FLY",  "CYPH", "LXRX", "BKU",  "SBLK",
    # Screener candidates 2026-05-14
    "MARA", "ASST", "HPP",  "SOC",  "ERNA",
]

START_DATE         = "2026-04-01"
END_DATE           = None              # None = today
STARTING_EQUITY    = 1_000.00
POSITION_SIZE_PCT  = 0.20
STOP_LOSS_PCT      = 0.02
TAKE_PROFIT_R_MULT = 2.0
EMA_FAST           = 20
EMA_SLOW           = 50
RSI_PERIOD         = 14
RSI_OVERBOUGHT     = 70
RSI_OVERSOLD       = 30
BARS_NEEDED        = max(EMA_SLOW + 5, RSI_PERIOD + 5)

# ===============================================================
# INDICATORS — identical math to Alpaca_Trader.py
# ===============================================================

def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    delta    = series.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs       = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


# ===============================================================
# BACKTEST PER SYMBOL
# ===============================================================

def backtest_symbol(symbol: str, bars: pd.DataFrame) -> dict:
    """Run the 20/50 EMA + RSI strategy on daily bars. Return stats."""
    if bars is None or bars.empty or len(bars) < BARS_NEEDED:
        return {"symbol": symbol, "trades": 0, "return_pct": 0.0,
                "win_rate": 0.0, "max_dd_pct": 0.0, "edge": 0.0,
                "note": "insufficient data"}

    close   = bars["Close"].astype(float)
    high    = bars["High"].astype(float)
    low     = bars["Low"].astype(float)
    ema_f   = ema(close, EMA_FAST)
    ema_s   = ema(close, EMA_SLOW)
    rsi_v   = rsi(close)

    # Bar-by-bar simulation — long-only for simplicity (matches the
    # paper-mode 'no shorting yet' note from your todo list)
    equity     = STARTING_EQUITY
    peak       = STARTING_EQUITY
    position   = None  # dict with entry, qty, stop, tp
    trades     = []
    equity_curve = []

    for i in range(BARS_NEEDED, len(bars)):
        bar_close = close.iloc[i]
        bar_high  = high.iloc[i]
        bar_low   = low.iloc[i]

        # SL/TP check on existing position (intrabar accuracy)
        if position:
            if bar_low <= position["stop"]:
                pnl = (position["stop"] - position["entry"]) * position["qty"]
                equity += pnl
                trades.append({"pnl": pnl, "exit": "SL"})
                position = None
            elif bar_high >= position["tp"]:
                pnl = (position["tp"] - position["entry"]) * position["qty"]
                equity += pnl
                trades.append({"pnl": pnl, "exit": "TP"})
                position = None

        # Signal check on new bar
        if not position:
            f0, f1 = ema_f.iloc[i], ema_f.iloc[i-1]
            s0, s1 = ema_s.iloc[i], ema_s.iloc[i-1]
            crossed_up = (f1 <= s1) and (f0 > s0)
            rsi_now = rsi_v.iloc[i]

            if crossed_up and rsi_now < RSI_OVERBOUGHT:
                # BUY
                notional = equity * POSITION_SIZE_PCT
                qty      = max(int(notional / bar_close), 1)
                risk     = bar_close * STOP_LOSS_PCT
                position = {
                    "entry": bar_close,
                    "qty":   qty,
                    "stop":  bar_close - risk,
                    "tp":    bar_close + risk * TAKE_PROFIT_R_MULT,
                }

        # Track peak for drawdown
        unrealized = 0.0
        if position:
            unrealized = (bar_close - position["entry"]) * position["qty"]
        mark_to_market = equity + unrealized
        peak = max(peak, mark_to_market)
        dd_now = (peak - mark_to_market) / peak * 100
        equity_curve.append({"equity": mark_to_market, "dd": dd_now})

    # Close any open position at last bar
    if position:
        pnl = (close.iloc[-1] - position["entry"]) * position["qty"]
        equity += pnl
        trades.append({"pnl": pnl, "exit": "END"})

    # Stats
    n_trades   = len(trades)
    wins       = sum(1 for t in trades if t["pnl"] > 0)
    win_rate   = (wins / n_trades * 100) if n_trades else 0.0
    return_pct = (equity - STARTING_EQUITY) / STARTING_EQUITY * 100
    max_dd     = max((p["dd"] for p in equity_curve), default=0.0)
    edge       = (return_pct / max_dd) if max_dd > 0 else (return_pct if return_pct > 0 else 0)

    return {
        "symbol":     symbol,
        "trades":     n_trades,
        "return_pct": round(return_pct, 2),
        "win_rate":   round(win_rate, 1),
        "max_dd_pct": round(max_dd, 2),
        "edge":       round(edge, 2),
        "note":       "",
    }


# ===============================================================
# MAIN
# ===============================================================

def main():
    end = END_DATE or datetime.now().strftime("%Y-%m-%d")
    print(f"\n{'='*78}")
    print(f"  quick_backtest.py — daily-bar directional check")
    print(f"  Period   : {START_DATE} → {end}")
    print(f"  Symbols  : {len(SYMBOLS)}")
    print(f"  Strategy : 20/50 EMA cross + RSI 70/30, 2% stop, 2R TP, long-only")
    print(f"{'='*78}\n")

    results = []
    for sym in SYMBOLS:
        print(f"  Fetching {sym}...", end=" ", flush=True)
        try:
            bars = yf.download(sym, start=START_DATE, end=end,
                               progress=False, auto_adjust=False)
            if bars.empty:
                print("NO DATA")
                results.append({"symbol": sym, "trades": 0, "return_pct": 0.0,
                                "win_rate": 0.0, "max_dd_pct": 0.0, "edge": 0.0,
                                "note": "yfinance returned empty"})
                continue
            # yfinance sometimes returns MultiIndex columns — flatten
            if isinstance(bars.columns, pd.MultiIndex):
                bars.columns = bars.columns.get_level_values(0)
            stats = backtest_symbol(sym, bars)
            results.append(stats)
            print(f"{len(bars)} bars, {stats['trades']} trades, "
                  f"{stats['return_pct']:+.2f}%")
        except Exception as exc:
            print(f"ERROR: {exc}")
            results.append({"symbol": sym, "trades": 0, "return_pct": 0.0,
                            "win_rate": 0.0, "max_dd_pct": 0.0, "edge": 0.0,
                            "note": str(exc)[:40]})

    # ---- Print results table ----
    print(f"\n{'='*78}")
    print(f"  RESULTS")
    print(f"{'='*78}")
    print(f"  {'Symbol':<8} {'Trades':>7} {'Return%':>9} {'WinRate%':>10} "
          f"{'MaxDD%':>8} {'Edge':>7}  Note")
    print(f"  {'-'*8} {'-'*7} {'-'*9} {'-'*10} {'-'*8} {'-'*7}  ----")

    # Sort by edge desc, then return desc
    results.sort(key=lambda r: (-r["edge"], -r["return_pct"]))
    for r in results:
        print(f"  {r['symbol']:<8} {r['trades']:>7} {r['return_pct']:>9.2f} "
              f"{r['win_rate']:>10.1f} {r['max_dd_pct']:>8.2f} {r['edge']:>7.2f}"
              f"  {r['note']}")

    # ---- Existing vs new comparison ----
    existing = {"GRRR","LWLG","POET","ABCL","FCEL","FLY","CYPH","LXRX","BKU","SBLK"}
    new_syms = {"MARA","ASST","HPP","SOC","ERNA"}

    def avg(rs, key): return sum(r[key] for r in rs) / max(len(rs), 1)

    ex = [r for r in results if r["symbol"] in existing]
    nw = [r for r in results if r["symbol"] in new_syms]

    print(f"\n{'='*78}")
    print(f"  COHORT COMPARISON")
    print(f"{'='*78}")
    print(f"  {'Cohort':<12} {'AvgReturn%':>12} {'AvgWinRate%':>13} "
          f"{'AvgEdge':>9} {'TotalTrades':>13}")
    print(f"  {'Existing 10':<12} {avg(ex,'return_pct'):>12.2f} "
          f"{avg(ex,'win_rate'):>13.1f} {avg(ex,'edge'):>9.2f} "
          f"{sum(r['trades'] for r in ex):>13}")
    print(f"  {'New 5':<12} {avg(nw,'return_pct'):>12.2f} "
          f"{avg(nw,'win_rate'):>13.1f} {avg(nw,'edge'):>9.2f} "
          f"{sum(r['trades'] for r in nw):>13}")

    print(f"\n  ⚠  Daily-bar approximation. Use backtest.py for production decisions.\n")


if __name__ == "__main__":
    main()
