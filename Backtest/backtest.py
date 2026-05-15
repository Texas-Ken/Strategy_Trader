"""
===============================================================
Program: backtest
Version: 1.8.3
Date: 2026-05-10
Author: Ken + Claude AI
Description:
    Backtests the EMA/RSI crossover strategy used by
    Alpaca_Trader against 1-minute bar data fetched from Alpaca.
    Supports multiple concurrent strategies defined in
    strategies.json, with per-symbol delta comparison and
    a persistent results log.

    Strategy (mirrors live trader exactly):
    - 20/50 EMA crossover signal on 1-minute bars
    - RSI(14) filter: skip BUY if overbought, skip SELL if oversold
    - Position sizing: POSITION_SIZE_PCT of current equity
    - Stop-loss: STOP_LOSS_PCT below/above entry
      . Long SL checked against bar low  (intrabar accuracy)
      . Short SL checked against bar high (intrabar accuracy)
    - Take-profit: TAKE_PROFIT_R_MULT x risk

    Rebalance rule:
    - If equity exceeds REBALANCE_THRESHOLD ($2,000), buy
      REBALANCE_QTY (800) shares of REBALANCE_SYMBOL (GRRR)
      at current price to bring balance back toward $1,000.
    - A REBALANCE_COOLDOWN_BARS cooldown prevents repeated
      rebalance triggers on consecutive bars.

    Strategy naming convention (auto-generated from parameters):
      {ema_fast}_{ema_slow}ema_{rsi_ob}_{rsi_os}rsi_{stop}_{filter}
    Examples:
      20_50ema_70_30rsi_fixed_none    <- baseline
      20_50ema_60_40rsi_fixed_none    <- tighter RSI
      50_200ema_60_40rsi_atr_trend    <- wider EMAs, ATR stop, trend filter

    Output (per strategy, never overwritten):
    - backtest_trades_{name}.csv
    - backtest_signals_{name}.csv
    Shared / appended each run:
    - backtest_results_log.csv
    Console:
    - Per-strategy summary with edge score
    - Per-symbol delta table vs baseline
    - Strategy comparison summary

    Run:
        python backtest.py                     <- all strategies
        python backtest.py --strategy NAME     <- one strategy

Changelog:
    1.8.3 - Expanded SYMBOLS to 15 — 10-symbol production watchlist
            plus 5 screener candidates (MARA, ASST, HPP, SOC, ERNA)
            for evaluation. SYMBOL_STRATEGY_MAP given placeholder
            baseline entries for the 5 new tickers; update each
            entry to its best-performing variant after this backtest
            run completes.
    1.8.2 - Fixed KeyError crashes when a strategy has no symbols
            routed to it. print_strategy_summary, append_results_log,
            and print_comparison now all guard against empty portfolio
            stats and skip gracefully with a warning.
    1.8.1 - SYMBOLS narrowed to 10 paper trade symbols for Monday.
            Added SYMBOL_STRATEGY_MAP: each symbol routed to its
            best-performing strategy from backtest scoring. SBLK and
            BKU added manually (baseline). Symbols without a map
            entry fall back to running all strategies.
    1.8.0 - Multi-strategy concurrent execution. Bar data fetched
            once per symbol and reused across all strategies.
            strategies.json drives all strategy parameters.
            Strategy names auto-generated from parameters.
            Per-symbol delta comparison table in console output.
            edge_score = avg_return / avg_max_drawdown tracked
              in backtest_results_log.csv.
            Strategy comparison summary printed at end of run.
            CSV outputs namespaced per strategy, never overwritten.
            max_workers raised to 16 for strategy x symbol tasks.
    1.7.1 - Removed config_loader. Broker credentials read from
            settings.json broker section directly.
    1.7.0 - 1-minute bars confirmed. Starting equity $1,000.
            Rebalance cooldown. Intrabar SL/TP (bar low/high).
            Signal logged after trade state finalised.
            Warmup 2*EMA_SLOW bars.
    1.6.0 - Concurrent ThreadPoolExecutor across symbols.
    1.5.0 - VERSION status line at startup.
    1.4.0 - Fixed start date 2026-04-01.
    1.3.0 - Fixed start date 2026-01-01.
    1.2.0 - Starting equity $5,000; rebalance qty 800 shares.
    1.1.0 - Starting equity $1,000; balance column; GRRR rebalance.
    1.0.3 - Replaced QQQ with GRRR, SBLK, BKU.
    1.0.2 - Switched data feed to IEX.
    1.0.1 - Fixed TimeFrame.Minute5 -> TimeFrame.Minute.
    1.0.0 - Initial release.
===============================================================
"""

import argparse
import csv
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    from alpaca_trade_api import REST, TimeFrame
    from alpaca_trade_api.rest import APIError
except ImportError as exc:
    raise ImportError(
        "alpaca-trade-api is not installed. "
        "Run: python -m pip install -r requirements.txt"
    ) from exc

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("backtest")

# ===============================================================
# GLOBAL CONSTANTS  (non-strategy parameters)
# ===============================================================
VERSION = "1.8.3"
SYMBOLS = [
    # Existing 10-symbol watchlist
    "GRRR", "LWLG", "POET", "ABCL", "FCEL",
    "FLY",  "CYPH", "LXRX", "BKU",  "SBLK",
    # Screener candidates added 2026-05-14 (Finviz screen)
    "MARA", "ASST", "HPP",  "SOC",  "ERNA",
]

# Symbol -> strategy name mapping derived from backtest scoring.
# Each symbol runs under its best-performing strategy.
# Symbols with no backtest data (SBLK) default to baseline.
SYMBOL_STRATEGY_MAP = {
    "LWLG": "20_50ema_70_30rsi_fixed_none",   # baseline  +10.49%  47.5% wr
    "POET": "20_50ema_70_30rsi_fixed_none",   # baseline   +7.53%  45.5% wr
    "ABCL": "20_50ema_70_30rsi_fixed_trend",  # trend      +5.98%  61.1% wr
    "FCEL": "20_50ema_70_30rsi_fixed_trend",  # trend      +5.10%  45.5% wr
    "FLY":  "20_50ema_60_40rsi_fixed_none",   # tight_rsi  +5.43%  54.5% wr
    "CYPH": "20_50ema_60_40rsi_fixed_none",   # tight_rsi  +5.04%  57.9% wr
    "LXRX": "20_50ema_60_40rsi_fixed_none",   # tight_rsi  +4.88%  77.8% wr
    "GRRR": "20_50ema_70_30rsi_fixed_none",   # baseline   +1.55%  41.2% wr (manual add)
    "BKU":  "20_50ema_70_30rsi_fixed_none",   # baseline   +3.14% 100.0% wr (manual add)
    "SBLK": "20_50ema_70_30rsi_fixed_none",   # baseline   no backtest data (manual add)
    # ---- Screener candidates 2026-05-14 — placeholders until backtest scores them ----
    "MARA": "20_50ema_70_30rsi_fixed_none",   # placeholder — update after backtest
    "ASST": "20_50ema_70_30rsi_fixed_none",   # placeholder — update after backtest
    "HPP":  "20_50ema_70_30rsi_fixed_none",   # placeholder — update after backtest
    "SOC":  "20_50ema_70_30rsi_fixed_none",   # placeholder — update after backtest
    "ERNA": "20_50ema_70_30rsi_fixed_none",   # placeholder — update after backtest
}

STARTING_EQUITY         = 1_000.00
REBALANCE_SYMBOL        = "GRRR"
REBALANCE_QTY           = 800
REBALANCE_COOLDOWN_BARS = 30

BACKTEST_START  = "2026-04-01"
BAR_TIMEFRAME   = TimeFrame.Minute

_HERE           = Path(__file__).resolve().parent
STRATEGIES_FILE = _HERE / "strategies.json"
RESULTS_LOG     = _HERE / "backtest_results_log.csv"

# ===============================================================
# STRATEGY HELPERS
# ===============================================================

def strategy_name(s: Dict) -> str:
    """
    Auto-generate a filesystem-safe strategy identifier from params.
    Format: {ema_fast}_{ema_slow}ema_{rsi_ob}_{rsi_os}rsi_{stop}_{filter}
    """
    stop = "atr"   if s.get("use_atr_stop",    False) else "fixed"
    filt = "trend" if s.get("use_trend_filter", False) else "none"
    return (
        f"{s['ema_fast']}_{s['ema_slow']}ema_"
        f"{s['rsi_overbought']}_{s['rsi_oversold']}rsi_"
        f"{stop}_{filt}"
    )


def _baseline_strategy() -> Dict:
    """Fallback strategy used when strategies.json is missing."""
    s = {
        "description":       "Baseline: 20/50 EMA, RSI 70/30, fixed stop",
        "ema_fast":          20,
        "ema_slow":          50,
        "rsi_period":        14,
        "rsi_overbought":    70,
        "rsi_oversold":      30,
        "stop_loss_pct":     0.02,
        "take_profit_mult":  2.0,
        "position_size_pct": 0.20,
        "use_atr_stop":      False,
        "atr_period":        14,
        "atr_multiplier":    1.5,
        "use_trend_filter":  False,
        "trend_ema_period":  200,
    }
    s["_name"] = strategy_name(s)
    return s


def load_strategies(path: Path, filter_name: Optional[str] = None) -> List[Dict]:
    """Load strategies from JSON file, inject _name, optionally filter."""
    if not path.exists():
        logger.warning(f"strategies.json not found at {path} -- using built-in baseline.")
        return [_baseline_strategy()]

    with open(path, encoding="utf-8") as f:
        entries = json.load(f)

    strategies = []
    for entry in entries:
        entry["_name"] = strategy_name(entry)
        strategies.append(entry)

    if filter_name:
        strategies = [s for s in strategies if s["_name"] == filter_name]
        if not strategies:
            logger.error(f"Strategy '{filter_name}' not found in strategies.json.")
            sys.exit(1)

    return strategies

# ===============================================================
# INDICATOR HELPERS
# ===============================================================

def calc_ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def calc_rsi(series: pd.Series, period: int) -> pd.Series:
    delta    = series.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs       = avg_gain / avg_loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))


def calc_atr(bars: pd.DataFrame, period: int) -> pd.Series:
    high, low, close = bars["high"], bars["low"], bars["close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low  - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()

# ===============================================================
# DATA FETCH
# ===============================================================

def fetch_bars(api: REST, symbol: str) -> pd.DataFrame:
    """Fetch 1-minute bars for symbol from Alpaca (IEX feed)."""
    end = datetime.now(timezone.utc)
    logger.info(f"Fetching bars for {symbol} ({BACKTEST_START} -> {end.date()})...")
    try:
        bars = api.get_bars(
            symbol,
            BAR_TIMEFRAME,
            start=BACKTEST_START,
            end=end.strftime("%Y-%m-%d"),
            adjustment="raw",
            feed="iex",
        ).df
        if bars.empty:
            logger.warning(f"No bar data returned for {symbol}.")
            return pd.DataFrame()
        logger.info(f"  {symbol}: {len(bars):,} bars fetched.")
        return bars
    except APIError as exc:
        logger.error(f"Alpaca API error fetching {symbol}: {exc}")
        return pd.DataFrame()

# ===============================================================
# SIGNAL GENERATION  (strategy-aware)
# ===============================================================

def generate_signals(bars: pd.DataFrame, strat: Dict) -> pd.DataFrame:
    """
    Compute indicators and crossover signals for one strategy.
    Returns an enriched copy of bars with warmup rows dropped.
    """
    ema_fast  = strat["ema_fast"]
    ema_slow  = strat["ema_slow"]
    rsi_per   = strat["rsi_period"]
    rsi_ob    = strat["rsi_overbought"]
    rsi_os    = strat["rsi_oversold"]
    use_trend = strat.get("use_trend_filter", False)
    trend_per = strat.get("trend_ema_period", 200)
    use_atr   = strat.get("use_atr_stop",     False)
    atr_per   = strat.get("atr_period",        14)

    b = bars.copy()
    b["ema_fast"]      = calc_ema(b["close"], ema_fast)
    b["ema_slow"]      = calc_ema(b["close"], ema_slow)
    b["rsi_val"]       = calc_rsi(b["close"], rsi_per)
    b["prev_ema_fast"] = b["ema_fast"].shift(1)
    b["prev_ema_slow"] = b["ema_slow"].shift(1)

    if use_atr:
        b["atr"] = calc_atr(b, atr_per)
    if use_trend:
        b["trend_ema"] = calc_ema(b["close"], trend_per)

    crossed_up = (
        (b["prev_ema_fast"] <= b["prev_ema_slow"]) &
        (b["ema_fast"]      >  b["ema_slow"])
    )
    crossed_dn = (
        (b["prev_ema_fast"] >= b["prev_ema_slow"]) &
        (b["ema_fast"]      <  b["ema_slow"])
    )

    buy_ok  = crossed_up & (b["rsi_val"] < rsi_ob)
    sell_ok = crossed_dn & (b["rsi_val"] > rsi_os)

    if use_trend:
        buy_ok  = buy_ok  & (b["close"] > b["trend_ema"])
        sell_ok = sell_ok & (b["close"] < b["trend_ema"])

    b["signal"] = "HOLD"
    b.loc[buy_ok,  "signal"] = "BUY"
    b.loc[sell_ok, "signal"] = "SELL"

    # Warmup: 2x the slowest period + RSI for EMA convergence
    slowest = max(ema_slow, trend_per if use_trend else 0)
    warmup  = 2 * slowest + rsi_per
    return b.iloc[warmup:].copy()

# ===============================================================
# BACKTEST ENGINE
# ===============================================================

def run_backtest(
    symbol:      str,
    bars:        pd.DataFrame,
    strat:       Dict,
    grrr_prices: Optional[pd.Series] = None,
) -> Dict[str, Any]:
    """
    Simulate one strategy on one symbol's enriched bar data.

    Args:
        symbol      : ticker being backtested
        bars        : signal-enriched DataFrame (from generate_signals)
        strat       : strategy config dict (includes _name)
        grrr_prices : GRRR close prices indexed by timestamp,
                      used to cost rebalance purchases.

    Returns dict of performance stats, trades, signals.
    """
    stop_pct  = strat["stop_loss_pct"]
    tp_mult   = strat["take_profit_mult"]
    pos_pct   = strat["position_size_pct"]
    use_atr   = strat.get("use_atr_stop",   False)
    atr_mult  = strat.get("atr_multiplier", 1.5)
    sname     = strat["_name"]

    rebalance_threshold = STARTING_EQUITY + 1_000.00

    equity      = STARTING_EQUITY
    position    = 0.0
    entry_price = 0.0
    stop_loss   = 0.0
    take_profit = 0.0
    entry_time  = None
    entry_side  = None
    rebalance_cooldown = 0

    trades:       List[Dict] = []
    signals:      List[Dict] = []
    rebalances:   List[Dict] = []
    equity_curve: List[float] = [equity]

    for ts, row in bars.iterrows():
        price    = float(row["close"])
        bar_high = float(row["high"])
        bar_low  = float(row["low"])
        signal   = row["signal"]

        # ---- Tick down rebalance cooldown ----
        if rebalance_cooldown > 0:
            rebalance_cooldown -= 1

        # ---- Rebalance check ----
        if equity > rebalance_threshold and position == 0 and rebalance_cooldown == 0:
            if grrr_prices is not None and ts in grrr_prices.index:
                grrr_px = float(grrr_prices.loc[ts])
            elif symbol == REBALANCE_SYMBOL:
                grrr_px = price
            else:
                grrr_px = None

            if grrr_px and grrr_px > 0:
                cost               = round(REBALANCE_QTY * grrr_px, 2)
                equity            -= cost
                rebalance_cooldown = REBALANCE_COOLDOWN_BARS
                rebalances.append({
                    "symbol":        symbol,
                    "strategy":      sname,
                    "timestamp":     str(ts),
                    "action":        f"REBALANCE: bought {REBALANCE_QTY}x {REBALANCE_SYMBOL} @ {grrr_px:.4f}",
                    "cost":          cost,
                    "equity_after":  round(equity, 2),
                    "cooldown_bars": REBALANCE_COOLDOWN_BARS,
                })
                equity_curve.append(equity)

        # ---- SL/TP check against bar high/low (intrabar accuracy) ----
        if position != 0:
            hit_sl = hit_tp = False
            if position > 0:
                hit_sl = bar_low  <= stop_loss
                hit_tp = bar_high >= take_profit
            else:
                hit_sl = bar_high >= stop_loss
                hit_tp = bar_low  <= take_profit

            if hit_sl or hit_tp:
                exit_price  = stop_loss  if hit_sl else take_profit
                exit_reason = "SL"       if hit_sl else "TP"
                pnl         = (exit_price - entry_price) * position
                equity     += pnl
                trades.append({
                    "symbol":      symbol,
                    "strategy":    sname,
                    "side":        entry_side,
                    "entry_time":  entry_time,
                    "exit_time":   str(ts),
                    "entry_price": round(entry_price, 4),
                    "exit_price":  round(exit_price,  4),
                    "stop_loss":   round(stop_loss,   4),
                    "take_profit": round(take_profit, 4),
                    "qty":         abs(position),
                    "pnl":         round(pnl, 2),
                    "exit_reason": exit_reason,
                    "balance":     round(equity, 2),
                })
                equity_curve.append(equity)
                position    = 0
                entry_price = 0.0

        # ---- Act on new signal (only when flat) ----
        if position == 0:
            qty = max(int(equity * pos_pct / price), 0)
            if qty == 0:
                logger.warning(
                    f"  [{sname}] {symbol} @ {ts}: qty=0 "
                    f"(equity=${equity:.2f}, price=${price:.4f}) -- skipping."
                )
                signals.append({
                    "timestamp": str(ts), "symbol": symbol, "strategy": sname,
                    "signal": signal,
                    "ema_fast": round(float(row["ema_fast"]), 4),
                    "ema_slow": round(float(row["ema_slow"]), 4),
                    "rsi":      round(float(row["rsi_val"]),  2),
                    "position": position, "balance": round(equity, 2),
                })
                continue

            # Stop distance: ATR-based or fixed pct
            if use_atr and "atr" in row and not pd.isna(row["atr"]):
                risk = float(row["atr"]) * atr_mult
            else:
                risk = price * stop_pct

            if signal == "BUY":
                position    =  qty
                entry_price =  price
                entry_side  = "buy"
                entry_time  =  str(ts)
                stop_loss   =  round(price - risk, 4)
                take_profit =  round(price + risk * tp_mult, 4)

            elif signal == "SELL":
                position    = -qty
                entry_price =  price
                entry_side  = "sell"
                entry_time  =  str(ts)
                stop_loss   =  round(price + risk, 4)
                take_profit =  round(price - risk * tp_mult, 4)

        # ---- Record signal (after trade state is finalised) ----
        signals.append({
            "timestamp": str(ts), "symbol": symbol, "strategy": sname,
            "signal":   signal,
            "ema_fast": round(float(row["ema_fast"]), 4),
            "ema_slow": round(float(row["ema_slow"]), 4),
            "rsi":      round(float(row["rsi_val"]),  2),
            "position": position, "balance": round(equity, 2),
        })

    # ---- Close any open position at last bar ----
    if position != 0:
        exit_price = float(bars["close"].iloc[-1])
        pnl        = (exit_price - entry_price) * position
        equity    += pnl
        trades.append({
            "symbol":      symbol,
            "strategy":    sname,
            "side":        entry_side,
            "entry_time":  entry_time,
            "exit_time":   str(bars.index[-1]),
            "entry_price": round(entry_price, 4),
            "exit_price":  round(exit_price,  4),
            "stop_loss":   round(stop_loss,   4),
            "take_profit": round(take_profit, 4),
            "qty":         abs(position),
            "pnl":         round(pnl, 2),
            "exit_reason": "END",
            "balance":     round(equity, 2),
        })
        equity_curve.append(equity)

    # ---- Performance stats ----
    total_trades = len(trades)
    winners      = [t for t in trades if t["pnl"] > 0]
    losers       = [t for t in trades if t["pnl"] <= 0]
    win_rate     = len(winners) / total_trades * 100 if total_trades else 0
    total_pnl    = sum(t["pnl"] for t in trades)
    total_return = (equity - STARTING_EQUITY) / STARTING_EQUITY * 100
    avg_win      = sum(t["pnl"] for t in winners) / len(winners) if winners else 0
    avg_loss     = sum(t["pnl"] for t in losers)  / len(losers)  if losers  else 0
    implied_rr   = abs(avg_win / avg_loss) if avg_loss else 0

    peak = STARTING_EQUITY
    max_dd = 0.0
    for e in equity_curve:
        if e > peak:
            peak = e
        dd = (peak - e) / peak * 100
        if dd > max_dd:
            max_dd = dd

    return {
        "symbol":        symbol,
        "strategy":      sname,
        "total_trades":  total_trades,
        "rebalances":    len(rebalances),
        "winners":       len(winners),
        "losers":        len(losers),
        "win_rate":      round(win_rate,    2),
        "total_pnl":     round(total_pnl,   2),
        "total_return":  round(total_return, 2),
        "avg_win":       round(avg_win,      2),
        "avg_loss":      round(avg_loss,     2),
        "implied_rr":    round(implied_rr,   2),
        "max_drawdown":  round(max_dd,       2),
        "final_equity":  round(equity,       2),
        "trades":        trades,
        "signals":       signals,
        "rebalance_log": rebalances,
    }

# ===============================================================
# OUTPUT HELPERS
# ===============================================================

def _portfolio_stats(results: List[Dict]) -> Dict:
    """Aggregate portfolio-level stats from a list of symbol results."""
    if not results:
        return {}
    total_trades  = sum(r["total_trades"] for r in results)
    total_winners = sum(r["winners"]      for r in results)
    total_pnl     = round(sum(r["total_pnl"]   for r in results), 2)
    avg_return    = round(sum(r["total_return"] for r in results) / len(results), 2)
    avg_dd        = round(sum(r["max_drawdown"] for r in results) / len(results), 2)
    edge_score    = round(avg_return / avg_dd, 3) if avg_dd else (avg_return if avg_return else 0.0)
    profitable    = sum(1 for r in results if r["total_return"] > 0)
    overall_wr    = round(total_winners / total_trades * 100, 1) if total_trades else 0.0
    best          = max(results, key=lambda r: r["total_return"])
    worst         = min(results, key=lambda r: r["total_return"])
    return {
        "total_trades": total_trades,
        "total_pnl":    total_pnl,
        "avg_return":   avg_return,
        "avg_dd":       avg_dd,
        "edge_score":   edge_score,
        "profitable":   profitable,
        "total":        len(results),
        "overall_wr":   overall_wr,
        "best":         best,
        "worst":        worst,
    }


def print_strategy_summary(strat: Dict, results: List[Dict]) -> None:
    sname = strat["_name"]
    desc  = strat.get("description", "")
    ps    = _portfolio_stats(results)
    W     = 62

    print("\n" + "=" * W)
    print(f"  Strategy : {sname}")
    print(f"  Desc     : {desc}")
    print(f"  Period   : {BACKTEST_START} to today  |  Start: ${STARTING_EQUITY:,.2f}")
    print("=" * W)

    if not ps:
        print(f"  No symbols were routed to this strategy — nothing to display.")
        print("=" * W + "\n")
        return

    for r in results:
        print(f"\n  {r['symbol']}")
        print(f"  {'-' * 42}")
        print(f"  Total trades  : {r['total_trades']}")
        print(f"  Winners       : {r['winners']}  |  Losers: {r['losers']}")
        print(f"  Win rate      : {r['win_rate']}%")
        print(f"  Total P&L     : ${r['total_pnl']:,.2f}")
        print(f"  Total return  : {r['total_return']:+.2f}%")
        print(f"  Avg win       : ${r['avg_win']:,.2f}")
        print(f"  Avg loss      : ${r['avg_loss']:,.2f}")
        print(f"  Implied R:R   : {r['implied_rr']:.2f} : 1")
        print(f"  Max drawdown  : {r['max_drawdown']:.2f}%")
        print(f"  Final balance : ${r['final_equity']:,.2f}")

    print(f"\n  {'PORTFOLIO SUMMARY':─<42}")
    print(f"  Symbols traded  : {ps['total']}")
    print(f"  Total trades    : {ps['total_trades']}")
    print(f"  Total P&L       : ${ps['total_pnl']:,.2f}")
    print(f"  Avg return      : {ps['avg_return']:+.2f}%")
    print(f"  Avg max DD      : {ps['avg_dd']:.2f}%")
    print(f"  Edge score      : {ps['edge_score']:.3f}  (avg_return / avg_max_dd)")
    print(f"  Overall win rate: {ps['overall_wr']:.1f}%")
    print(f"  Profitable      : {ps['profitable']}/{ps['total']} symbols")
    print(f"  Best symbol     : {ps['best']['symbol']} ({ps['best']['total_return']:+.2f}%)")
    print(f"  Worst symbol    : {ps['worst']['symbol']} ({ps['worst']['total_return']:+.2f}%)")
    print("=" * W + "\n")


def print_comparison(all_results: Dict[str, List[Dict]],
                     strategies:  List[Dict]) -> None:
    """Strategy comparison table + per-symbol delta vs baseline."""
    if len(all_results) < 2:
        logger.info("Comparison requires 2+ strategies — skipped.")
        return

    names = [s["_name"] for s in strategies]
    W     = 62

    print("\n" + "=" * W)
    print("  STRATEGY COMPARISON")
    print("=" * W)

    # ---- Headline table ----
    col = 30
    print(f"  {'Strategy':<{col}} {'AvgRet':>7}  {'P&L':>9}  {'WinRate':>8}  {'EdgeScore':>9}  Profit")
    print(f"  {'-' * (W - 2)}")

    stats_map: Dict[str, Dict] = {}
    for name in names:
        results = all_results.get(name, [])
        ps = _portfolio_stats(results)
        stats_map[name] = ps
        if not ps:
            print(f"  {name:<{col}} (no symbols routed — skipped)")
            continue
        print(
            f"  {name:<{col}} "
            f"{ps['avg_return']:>+6.2f}%  "
            f"${ps['total_pnl']:>8,.2f}  "
            f"{ps['overall_wr']:>7.1f}%  "
            f"{ps['edge_score']:>9.3f}  "
            f"{ps['profitable']}/{ps['total']}"
        )

    active = {n: s for n, s in stats_map.items() if s}
    best_strat = max(active, key=lambda n: active[n]["edge_score"]) if active else "N/A"
    print(f"\n  Best by edge score: {best_strat}")

    # ---- Per-symbol delta vs baseline (first strategy) ----
    baseline_name = names[0]
    baseline_map  = {r["symbol"]: r["total_return"]
                     for r in all_results.get(baseline_name, [])}

    print(f"\n  {'PER-SYMBOL RETURN DELTA  (vs ' + baseline_name + ')':─<{W - 2}}")

    sym_w   = 6
    ret_w   = 9
    delta_w = 8

    hdr = f"  {'Symbol':<{sym_w}}  {baseline_name[:ret_w]:<{ret_w}}"
    for n in names[1:]:
        short = n[:ret_w]
        hdr += f"  {short:<{ret_w}}  {'delta':<{delta_w}}"
    hdr += "  best"
    print(hdr)
    print(f"  {'-' * (len(hdr) - 2)}")

    for sym in SYMBOLS:
        base_ret = baseline_map.get(sym)
        if base_ret is None:
            continue
        row_str   = f"  {sym:<{sym_w}}  {base_ret:>+7.2f}%"
        best_name = baseline_name
        best_ret  = base_ret
        for n in names[1:]:
            ret_map = {r["symbol"]: r["total_return"]
                       for r in all_results.get(n, [])}
            ret = ret_map.get(sym)
            if ret is None:
                row_str += f"  {'N/A':>{ret_w}}  {'':>{delta_w}}"
                continue
            delta = ret - base_ret
            sign  = "+" if delta >= 0 else ""
            row_str += f"  {ret:>+7.2f}%  {sign}{delta:>+6.2f}%"
            if ret > best_ret:
                best_ret  = ret
                best_name = n
        row_str += f"  {best_name}"
        print(row_str)

    print("=" * W + "\n")


def write_strategy_csvs(strat_name: str, results: List[Dict]) -> None:
    """Write trades and signals CSVs namespaced by strategy name."""
    trade_cols = [
        "symbol", "strategy", "side", "entry_time", "exit_time",
        "entry_price", "exit_price", "stop_loss", "take_profit",
        "qty", "pnl", "exit_reason", "balance",
    ]
    signal_cols = [
        "timestamp", "symbol", "strategy", "signal",
        "ema_fast", "ema_slow", "rsi", "position", "balance",
    ]

    trades_path  = _HERE / f"backtest_trades_{strat_name}.csv"
    signals_path = _HERE / f"backtest_signals_{strat_name}.csv"

    all_trades = [t for r in results for t in r["trades"]]
    if all_trades:
        with open(trades_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=trade_cols)
            w.writeheader()
            w.writerows(all_trades)
        logger.info(f"Trades  -> {trades_path}")
    else:
        logger.warning(f"No trades for {strat_name} -- skipping trades CSV.")

    all_signals = [s for r in results for s in r["signals"]]
    if all_signals:
        with open(signals_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=signal_cols)
            w.writeheader()
            w.writerows(all_signals)
        logger.info(f"Signals -> {signals_path}")
    else:
        logger.warning(f"No signals for {strat_name} -- skipping signals CSV.")


def append_results_log(strat: Dict, results: List[Dict]) -> None:
    """Append one summary row per strategy run to the persistent log."""
    ps = _portfolio_stats(results)
    if not ps:
        logger.warning(f"No results for {strat['_name']} — skipping results log entry.")
        return
    log_cols = [
        "run_date", "strategy", "description", "period",
        "avg_return_pct", "total_pnl", "overall_win_rate_pct",
        "avg_max_dd_pct", "edge_score", "total_trades",
        "profitable_symbols", "total_symbols",
        "best_symbol", "best_return_pct",
        "worst_symbol", "worst_return_pct",
    ]
    exists = RESULTS_LOG.exists()
    with open(RESULTS_LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=log_cols)
        if not exists:
            w.writeheader()
        w.writerow({
            "run_date":             datetime.now().strftime("%Y-%m-%d %H:%M"),
            "strategy":             strat["_name"],
            "description":          strat.get("description", ""),
            "period":               BACKTEST_START,
            "avg_return_pct":       ps["avg_return"],
            "total_pnl":            ps["total_pnl"],
            "overall_win_rate_pct": ps["overall_wr"],
            "avg_max_dd_pct":       ps["avg_dd"],
            "edge_score":           ps["edge_score"],
            "total_trades":         ps["total_trades"],
            "profitable_symbols":   ps["profitable"],
            "total_symbols":        ps["total"],
            "best_symbol":          ps["best"]["symbol"]        if ps.get("best")  else "",
            "best_return_pct":      ps["best"]["total_return"]  if ps.get("best")  else "",
            "worst_symbol":         ps["worst"]["symbol"]       if ps.get("worst") else "",
            "worst_return_pct":     ps["worst"]["total_return"] if ps.get("worst") else "",
        })
    logger.info(f"Results logged -> {RESULTS_LOG}")

# ===============================================================
# ENTRY POINT
# ===============================================================

def run() -> None:
    parser = argparse.ArgumentParser(description=f"Backtest v{VERSION}")
    parser.add_argument(
        "--strategy", metavar="NAME",
        help=(
            "Run a single strategy by its auto-generated name "
            "(e.g. 20_50ema_60_40rsi_fixed_none). "
            "Omit to run all strategies in strategies.json."
        )
    )
    args = parser.parse_args()

    strategies = load_strategies(STRATEGIES_FILE, filter_name=args.strategy)

    print(f"\n{'=' * 62}")
    print(f"  Backtest v{VERSION}  |  {len(strategies)} strategy/strategies")
    print(f"  Symbols : {', '.join(SYMBOLS)}")
    print(f"  Period  : {BACKTEST_START} -> today  |  Equity: ${STARTING_EQUITY:,.2f}")
    print(f"{'=' * 62}\n")

    # ---- Broker credentials from settings.json ----
    settings_path = Path(__file__).resolve().parent.parent / "Trading" / "settings.json"
    try:
        with open(settings_path, encoding="utf-8") as f:
            cfg = json.load(f)
        broker     = cfg["broker"]
        api_key    = broker["api_key"]
        secret_key = broker["secret_key"]
        base_url   = broker["base_url"]
        logger.info(f"Loaded broker config from: {settings_path}")
    except FileNotFoundError:
        logger.error(f"settings.json not found at: {settings_path}")
        sys.exit(1)
    except KeyError as exc:
        logger.error(f"Missing key in settings.json: {exc}")
        sys.exit(1)

    api = REST(api_key, secret_key, base_url)

    # ---- Fetch raw bars once per symbol ----
    raw_bars: Dict[str, pd.DataFrame] = {}
    for symbol in SYMBOLS:
        bars = fetch_bars(api, symbol)
        if not bars.empty:
            raw_bars[symbol] = bars
        else:
            logger.warning(f"Skipping {symbol} -- no data.")

    if not raw_bars:
        logger.error("No bar data fetched -- check Alpaca connection and API keys.")
        sys.exit(1)

    # ---- Generate signals per (strategy, symbol) ----
    # Route each symbol to its preferred strategy via SYMBOL_STRATEGY_MAP.
    # {strategy_name: {symbol: enriched_bars}}
    strat_by_name = {s["_name"]: s for s in strategies}

    strat_bars: Dict[str, Dict[str, pd.DataFrame]] = {s["_name"]: {} for s in strategies}
    for sym, bars in raw_bars.items():
        mapped = SYMBOL_STRATEGY_MAP.get(sym)
        if mapped and mapped in strat_by_name:
            # Routed mode: only generate signals for the mapped strategy
            strat_bars[mapped][sym] = generate_signals(bars, strat_by_name[mapped])
            logger.info(f"  {sym} routed -> {mapped}")
        else:
            # No mapping: run under all strategies (backtest / research mode)
            for strat in strategies:
                strat_bars[strat["_name"]][sym] = generate_signals(bars, strat)

    # ---- GRRR prices for rebalance pricing (read-only, safe to share) ----
    grrr_raw    = raw_bars.get(REBALANCE_SYMBOL)
    grrr_prices = grrr_raw["close"].copy() if grrr_raw is not None else None

    # ---- Dispatch all (strategy, symbol) tasks concurrently ----
    tasks: List[Tuple] = [
        (sym, bars, strat_by_name[sname], grrr_prices)
        for sname, sym_bars in strat_bars.items()
        for sym, bars in sym_bars.items()
    ]
    logger.info(
        f"Dispatching {len(tasks)} tasks across {len(strategies)} strategies..."
    )

    all_results: Dict[str, List[Dict]] = {s["_name"]: [] for s in strategies}

    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {
            pool.submit(run_backtest, sym, bars, strat, gp): (sym, strat["_name"])
            for sym, bars, strat, gp in tasks
        }
        for future in as_completed(futures):
            sym, sname = futures[future]
            try:
                result = future.result()
                all_results[sname].append(result)
                logger.info(
                    f"  [{sname}] {sym}: {result['total_trades']} trades, "
                    f"win rate {result['win_rate']}%, "
                    f"return {result['total_return']:+.2f}%"
                )
            except Exception as exc:
                logger.error(f"  [{sname}] {sym} failed: {exc}")

    # ---- Sort each strategy results by SYMBOLS order ----
    for sname in all_results:
        all_results[sname].sort(
            key=lambda r: SYMBOLS.index(r["symbol"]) if r["symbol"] in SYMBOLS else 999
        )

    # ---- Print summary, write CSVs, append log ----
    for sname, results in all_results.items():
        strat = strat_by_name[sname]
        print_strategy_summary(strat, results)
        write_strategy_csvs(sname, results)
        append_results_log(strat, results)

    print_comparison(all_results, strategies)


if __name__ == "__main__":
    run()
