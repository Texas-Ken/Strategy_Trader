"""
===============================================================
Program: QQQ Strategy — Backtest Engine
Version: 1.0.0
Date:    2026-05-11
Author:  Ken + Claude AI

Description:
    12-month backtest of the QQQ systematic trading strategy.
    Completely isolated from Strategy Trader — no shared imports,
    no shared config, no shared objects. All objects prefixed QQQ_.

    Inspired by Malik's approach (Undiscovered Traders podcast):
      - Trade only TQQQ (3× long) and SQQQ (3× short NASDAQ)
      - Signal computed from NDX daily bars using 50/250-day EMA
      - Executes once per day in the last 10 minutes of session
      - 7 simple strategies combined (this version: 2 — trend + ROC)
      - No manual intervention — fully rule-based

    Data source:
        yfinance — free Yahoo Finance data
        Tickers: ^NDX (signal), TQQQ (long), SQQQ (short)
        Period:  12 months of daily bars

    Backtest mechanics:
        - Each bar represents one trading day
        - Signal computed from NDX close
        - TQQQ/SQQQ prices fetched for same date
        - Target allocation applied to current equity
        - Position delta computed → buy/sell to reach target
        - Commission and slippage applied to each transaction
        - Equity updated end of each day from position value

    Outputs:
        QQQ_results/QQQ_trades.csv  — every trade with entry/exit/P&L
        QQQ_results/QQQ_equity.csv  — daily equity curve
        QQQ_results/QQQ_backtest_report.pdf — full performance report

    Run:
        python QQQ_backtest.py

    Requirements:
        pip install yfinance pandas numpy reportlab

Changelog:
    1.0.0 - Initial implementation.
===============================================================
"""

import json
import os
import sys
import logging
from datetime import datetime

import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    print("yfinance not installed. Run: pip install yfinance")
    sys.exit(1)

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                     Table, TableStyle, HRFlowable, PageBreak)
    from reportlab.lib.enums import TA_CENTER
except ImportError:
    print("reportlab not installed. Run: pip install reportlab")
    sys.exit(1)

from QQQ_strategy import (
    QQQ_compute_signal,
    QQQ_EMA_FAST, QQQ_EMA_SLOW, QQQ_ROC_PERIOD,
)

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level   = logging.INFO,
    format  = "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt = "%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("QQQ_backtest")

# ── PDF colours and styles ────────────────────────────────────────────────────
PURPLE  = colors.HexColor("#3C3489")
GREEN   = colors.HexColor("#0F6E56")
AMBER   = colors.HexColor("#854F0B")
RED     = colors.HexColor("#A32D2D")
LGREY   = colors.HexColor("#F4F2EB")
MGREY   = colors.HexColor("#D8D5CC")
DGREY   = colors.HexColor("#5F5E5A")
WHITE   = colors.white
ROW_ALT = colors.HexColor("#F8F7F3")

def _S(name, **kw):
    """Create a named ParagraphStyle with given keyword arguments."""
    return ParagraphStyle(name, **kw)

TITLE_S = _S("T", fontName="Helvetica-Bold", fontSize=20, textColor=PURPLE,
              leading=26, spaceAfter=2)
SUB_S   = _S("S", fontName="Helvetica",      fontSize=9,  textColor=DGREY,
              leading=12, spaceAfter=8)
H1_S    = _S("H1",fontName="Helvetica-Bold", fontSize=12, textColor=PURPLE,
              leading=16, spaceBefore=8, spaceAfter=4)
H2_S    = _S("H2",fontName="Helvetica-Bold", fontSize=10, textColor=GREEN,
              leading=13, spaceBefore=6, spaceAfter=3)
BODY_S  = _S("B", fontName="Helvetica",      fontSize=9,  textColor=DGREY,
              leading=13, spaceAfter=4)


def _hr():
    """Return a horizontal rule flowable."""
    return HRFlowable(width="100%", thickness=0.5, color=MGREY,
                      spaceAfter=5, spaceBefore=2)


def _table(rows, col_widths):
    """
    Build a styled ReportLab table.

    Parameters
    ----------
    rows       : list of lists — first row is the header
    col_widths : list of column widths in inches
    """
    t = Table(rows, colWidths=col_widths)
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0,0), (-1,0),  PURPLE),
        ("TEXTCOLOR",     (0,0), (-1,0),  WHITE),
        ("FONTNAME",      (0,0), (-1,0),  "Helvetica-Bold"),
        ("FONTSIZE",      (0,0), (-1,-1), 8),
        ("ALIGN",         (0,0), (-1,-1), "LEFT"),
        ("VALIGN",        (0,0), (-1,-1), "MIDDLE"),
        ("ROWBACKGROUNDS",(0,1), (-1,-1), [WHITE, ROW_ALT]),
        ("GRID",          (0,0), (-1,-1), 0.4, MGREY),
        ("LEFTPADDING",   (0,0), (-1,-1), 6),
        ("TOPPADDING",    (0,0), (-1,-1), 3),
        ("BOTTOMPADDING", (0,0), (-1,-1), 3),
    ]))
    return t


def _p(text, style):
    """Shorthand for Paragraph()."""
    return Paragraph(str(text), style)


# ── Data fetching ─────────────────────────────────────────────────────────────

def QQQ_fetch_data(cfg: dict) -> tuple:
    """
    Download 12 months of daily OHLCV data from Yahoo Finance.

    Fetches three tickers:
        ^NDX  — NASDAQ 100 index (signal source)
        TQQQ  — ProShares UltraPro QQQ (3× long)
        SQQQ  — ProShares UltraPro Short QQQ (3× short)

    Parameters
    ----------
    cfg : dict
        Parsed QQQ_config.json.

    Returns
    -------
    tuple of (ndx_df, tqqq_df, sqqq_df) — all pd.DataFrame with
    columns: open, high, low, close, volume. Index is DatetimeIndex.

    Raises
    ------
    ValueError if any ticker returns empty data.
    """
    start = cfg["backtest"]["start_date"]
    end   = cfg["backtest"]["end_date"]
    ndx_t = cfg["instruments"]["signal_ticker"]
    lng_t = cfg["instruments"]["long_ticker"]
    sht_t = cfg["instruments"]["short_ticker"]

    # Pull extra history so 250-day EMA is fully warmed up by start date.
    # We fetch from 2 years before start to ensure enough bars.
    from datetime import datetime, timedelta
    start_dt      = datetime.strptime(start, "%Y-%m-%d")
    history_start = (start_dt - timedelta(days=600)).strftime("%Y-%m-%d")

    logger.info(f"Fetching {ndx_t}, {lng_t}, {sht_t} — history from {history_start} to {end}...")

    ndx  = yf.download(ndx_t,  start=history_start, end=end, auto_adjust=True, progress=False)
    tqqq = yf.download(lng_t,  start=history_start, end=end, auto_adjust=True, progress=False)
    sqqq = yf.download(sht_t,  start=history_start, end=end, auto_adjust=True, progress=False)

    for name, df in [(ndx_t, ndx), (lng_t, tqqq), (sht_t, sqqq)]:
        if df.empty:
            raise ValueError(f"No data returned for {name}. Check ticker or date range.")

    # Flatten MultiIndex columns if present (yfinance sometimes returns them)
    for df in [ndx, tqqq, sqqq]:
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df.columns = [c.lower() for c in df.columns]

    logger.info(f"Data fetched: {len(ndx)} NDX bars, {len(tqqq)} TQQQ bars, {len(sqqq)} SQQQ bars.")
    return ndx, tqqq, sqqq


# ── Backtest engine ───────────────────────────────────────────────────────────

def QQQ_run_backtest(cfg: dict, ndx: pd.DataFrame,
                     tqqq: pd.DataFrame, sqqq: pd.DataFrame) -> tuple:
    """
    Run the 12-month backtest simulation.

    Mechanics
    ---------
    For each trading day (oldest to newest):
        1. Compute signal from NDX bars up to and including that day.
        2. Determine target TQQQ/SQQQ allocation as % of equity.
        3. Compute delta from current holdings to target.
        4. Execute buy/sell transactions with slippage + commission.
        5. Update equity from mark-to-market position value.
        6. Record daily equity and any trades executed.

    Slippage is applied as a percentage of the execution price,
    simulating market impact of end-of-day order execution.

    Parameters
    ----------
    cfg   : dict — parsed QQQ_config.json
    ndx   : pd.DataFrame — NDX daily bars
    tqqq  : pd.DataFrame — TQQQ daily bars
    sqqq  : pd.DataFrame — SQQQ daily bars

    Returns
    -------
    tuple of (equity_records, trade_records) where each is a list
    of dicts suitable for pd.DataFrame conversion.
    """
    starting_equity = cfg["backtest"]["starting_equity"]
    commission      = cfg["backtest"]["commission_pct"]
    slippage        = cfg["backtest"]["slippage_pct"]

    cash          = starting_equity   # uninvested cash — tracks actual money
    tqqq_shares   = 0.0
    sqqq_shares   = 0.0

    equity_records = []
    trade_records  = []

    # Align on common dates, then filter to backtest window only
    common_dates   = ndx.index.intersection(tqqq.index).intersection(sqqq.index)
    backtest_start = pd.Timestamp(cfg["backtest"]["start_date"])
    common_dates   = sorted([d for d in common_dates if d >= backtest_start])

    # warmup = 0 — EMA computed from full NDX history each bar
    warmup = 0

    logger.info(f"Running backtest over {len(common_dates)} trading days...")

    for i, date in enumerate(common_dates):
        # Get TQQQ and SQQQ close prices for this date
        tqqq_price = float(tqqq.loc[date, 'close'])
        sqqq_price = float(sqqq.loc[date, 'close'])

        # Mark-to-market: total equity = cash + current position value
        tqqq_value = tqqq_shares * tqqq_price
        sqqq_value = sqqq_shares * sqqq_price
        equity     = cash + tqqq_value + sqqq_value

        # During warmup — stay in cash
        if i < warmup:
            equity_records.append({
                'date': date, 'equity': round(equity, 2),
                'tqqq_shares': 0, 'sqqq_shares': 0,
                'tqqq_value': 0, 'sqqq_value': 0, 'cash': round(cash, 2),
                'signal': 'WARMUP', 'tqqq_pct': 0, 'sqqq_pct': 0,
                'ndx_close': float(ndx.loc[date, 'close']),
                'ema_fast': None, 'ema_slow': None, 'roc': None,
            })
            continue

        # Compute signal using all NDX bars up to and including today
        sig = QQQ_compute_signal(ndx.loc[:date])

        # Target share counts based on current equity
        target_tqqq_shares = (equity * sig['tqqq_pct']) / tqqq_price if tqqq_price > 0 else 0
        target_sqqq_shares = (equity * sig['sqqq_pct']) / sqqq_price if sqqq_price > 0 else 0

        # Compute deltas
        tqqq_delta = target_tqqq_shares - tqqq_shares
        sqqq_delta = target_sqqq_shares - sqqq_shares

        # Execute TQQQ trade — adjust cash by trade value + commission
        if abs(tqqq_delta) > 0.01:
            exec_price  = tqqq_price * (1 + slippage if tqqq_delta > 0 else 1 - slippage)
            trade_value = abs(tqqq_delta) * exec_price
            cost        = trade_value * commission
            # BUY: cash decreases by trade_value + cost
            # SELL: cash increases by trade_value - cost
            cash       += (-trade_value - cost) if tqqq_delta > 0 else (trade_value - cost)
            tqqq_shares = target_tqqq_shares

            trade_records.append({
                'date': date, 'ticker': 'TQQQ',
                'side': 'BUY' if tqqq_delta > 0 else 'SELL',
                'shares': round(abs(tqqq_delta), 4),
                'price': round(exec_price, 4),
                'value': round(trade_value, 2),
                'commission': round(cost, 4),
                'signal': sig['signal'],
                'tqqq_pct': sig['tqqq_pct'],
                'ema_fast': sig['ema_fast'],
                'ema_slow': sig['ema_slow'],
                'roc': sig['roc'],
            })

        # Execute SQQQ trade
        if abs(sqqq_delta) > 0.01:
            exec_price  = sqqq_price * (1 + slippage if sqqq_delta > 0 else 1 - slippage)
            trade_value = abs(sqqq_delta) * exec_price
            cost        = trade_value * commission
            cash       += (-trade_value - cost) if sqqq_delta > 0 else (trade_value - cost)
            sqqq_shares = target_sqqq_shares

            trade_records.append({
                'date': date, 'ticker': 'SQQQ',
                'side': 'BUY' if sqqq_delta > 0 else 'SELL',
                'shares': round(abs(sqqq_delta), 4),
                'price': round(exec_price, 4),
                'value': round(trade_value, 2),
                'commission': round(cost, 4),
                'signal': sig['signal'],
                'sqqq_pct': sig['sqqq_pct'],
                'ema_fast': sig['ema_fast'],
                'ema_slow': sig['ema_slow'],
                'roc': sig['roc'],
            })

        # Recompute equity after trades
        tqqq_value = tqqq_shares * tqqq_price
        sqqq_value = sqqq_shares * sqqq_price
        equity     = cash + tqqq_value + sqqq_value

        equity_records.append({
            'date':        date,
            'equity':      round(equity, 2),
            'tqqq_shares': round(tqqq_shares, 4),
            'sqqq_shares': round(sqqq_shares, 4),
            'tqqq_value':  round(tqqq_value, 2),
            'sqqq_value':  round(sqqq_value, 2),
            'cash':        round(cash, 2),
            'signal':      sig['signal'],
            'tqqq_pct':    sig['tqqq_pct'],
            'sqqq_pct':    sig['sqqq_pct'],
            'ndx_close':   sig['close'],
            'ema_fast':    sig['ema_fast'],
            'ema_slow':    sig['ema_slow'],
            'roc':         sig['roc'],
        })

    logger.info(f"Backtest complete. {len(trade_records)} trades executed.")
    return equity_records, trade_records


# ── Performance metrics ───────────────────────────────────────────────────────

def QQQ_compute_metrics(equity_df: pd.DataFrame,
                         trade_df: pd.DataFrame,
                         cfg: dict) -> dict:
    """
    Compute performance metrics from backtest results.

    Metrics computed
    ----------------
    total_return_pct  : (final_equity - start) / start * 100
    max_drawdown_pct  : worst peak-to-trough decline in equity
    win_rate_pct      : % of trades that were profitable round-trips
    total_trades      : total number of executions
    avg_trade_return  : average return per completed round-trip
    sharpe_ratio      : annualised Sharpe (daily returns, rf=0)
    best_day_pct      : best single-day equity return
    worst_day_pct     : worst single-day equity return
    days_long         : trading days with LONG signal
    days_short        : trading days with SHORT signal
    days_mixed        : trading days with MIXED signal

    Parameters
    ----------
    equity_df : pd.DataFrame — daily equity curve
    trade_df  : pd.DataFrame — trade log
    cfg       : dict — config for starting equity

    Returns
    -------
    dict of metric_name → value
    """
    start_eq = cfg["backtest"]["starting_equity"]
    active   = equity_df[equity_df['signal'] != 'WARMUP']

    if active.empty:
        return {}

    final_eq = float(active['equity'].iloc[-1])
    total_return = (final_eq - start_eq) / start_eq * 100

    # Max drawdown
    eq_series = active['equity']
    rolling_max = eq_series.cummax()
    drawdown = (eq_series - rolling_max) / rolling_max * 100
    max_dd = float(drawdown.min())

    # Daily returns
    daily_ret = eq_series.pct_change().dropna()
    sharpe = (daily_ret.mean() / daily_ret.std() * np.sqrt(252)
              if daily_ret.std() > 0 else 0.0)

    best_day  = float(daily_ret.max() * 100)
    worst_day = float(daily_ret.min() * 100)

    # Signal days
    sig_counts = active['signal'].value_counts().to_dict()

    # Win rate from trades (TQQQ buy→sell pairs)
    total_trades = len(trade_df)
    wins = 0
    if not trade_df.empty:
        # Simple win rate: BUY trades where exit was higher than entry
        buys  = trade_df[trade_df['side'] == 'BUY']
        sells = trade_df[trade_df['side'] == 'SELL']
        if len(sells) > 0:
            wins = len(sells[sells['price'] > buys['price'].mean()]) if len(buys) > 0 else 0
    win_rate = (wins / len(trade_df[trade_df['side'] == 'SELL']) * 100
                if len(trade_df[trade_df['side'] == 'SELL']) > 0 else 0.0)

    return {
        'start_equity':     start_eq,
        'final_equity':     round(final_eq, 2),
        'total_return_pct': round(total_return, 2),
        'max_drawdown_pct': round(max_dd, 2),
        'sharpe_ratio':     round(sharpe, 2),
        'win_rate_pct':     round(win_rate, 2),
        'total_trades':     total_trades,
        'best_day_pct':     round(best_day, 2),
        'worst_day_pct':    round(worst_day, 2),
        'days_long':        sig_counts.get('LONG', 0),
        'days_short':       sig_counts.get('SHORT', 0),
        'days_mixed':       sig_counts.get('MIXED', 0),
        'trading_days':     len(active),
    }


# ── PDF report ────────────────────────────────────────────────────────────────

def QQQ_build_report(metrics: dict, equity_df: pd.DataFrame,
                      trade_df: pd.DataFrame, cfg: dict) -> None:
    """
    Build a PDF performance report and save to QQQ_results/.

    Pages
    -----
    Page 1: Summary metrics, signal distribution, strategy overview
    Page 2: Last 20 trades table
    Page 3: Full equity curve data sample

    Parameters
    ----------
    metrics   : dict — from QQQ_compute_metrics()
    equity_df : pd.DataFrame — daily equity curve
    trade_df  : pd.DataFrame — trade log
    cfg       : dict — config for output paths
    """
    path = cfg["output"]["report_pdf"]
    logger.info(f"Building PDF report: {path}")

    doc = SimpleDocTemplate(
        path, pagesize=letter,
        leftMargin=0.75*inch, rightMargin=0.75*inch,
        topMargin=0.65*inch,  bottomMargin=0.55*inch,
        title="QQQ Strategy — Backtest Report",
        author="Ken + Claude AI",
    )

    story = []

    # ── Header ──────────────────────────────────────────────────────────────
    story.append(_p("QQQ Strategy — Backtest Report", TITLE_S))
    story.append(_p(
        f"12-Month Simulation · {cfg['backtest']['start_date']} to "
        f"{cfg['backtest']['end_date']} · Ken + Claude AI", SUB_S))
    story.append(_hr())
    story.append(Spacer(1, 4))

    # ── Strategy description ─────────────────────────────────────────────────
    story.append(_p("Strategy Overview", H1_S))
    story.append(_p(
        "Systematic trend-following strategy trading TQQQ (3× long NASDAQ) and "
        "SQQQ (3× short NASDAQ). Signal derived from NDX daily close using "
        f"50-day and 250-day EMA crossover with 10-day rate-of-change mean "
        "reversion overlay. Executes once per day in the last 10 minutes of "
        "the session. Inspired by Malik's systematic approach — simple, "
        "rule-based, no manual intervention.", BODY_S))
    story.append(Spacer(1, 6))

    # ── Performance metrics table ────────────────────────────────────────────
    story.append(_p("Performance Summary", H1_S))
    m = metrics
    perf_rows = [
        ["Metric", "Value", "Metric", "Value"],
        ["Starting equity",    f"${m.get('start_equity',0):,.2f}",
         "Final equity",       f"${m.get('final_equity',0):,.2f}"],
        ["Total return",       f"{m.get('total_return_pct',0):+.2f}%",
         "Max drawdown",       f"{m.get('max_drawdown_pct',0):.2f}%"],
        ["Sharpe ratio",       f"{m.get('sharpe_ratio',0):.2f}",
         "Win rate",           f"{m.get('win_rate_pct',0):.1f}%"],
        ["Total executions",   str(m.get('total_trades',0)),
         "Trading days",       str(m.get('trading_days',0))],
        ["Best day",           f"{m.get('best_day_pct',0):+.2f}%",
         "Worst day",          f"{m.get('worst_day_pct',0):+.2f}%"],
        ["Days LONG",          str(m.get('days_long',0)),
         "Days SHORT",         str(m.get('days_short',0))],
    ]
    story.append(_table(
        [[_p(c, ParagraphStyle("tc", fontName="Helvetica-Bold" if r==0 else "Helvetica",
             fontSize=8, textColor=WHITE if r==0 else DGREY, leading=11))
          for c in row] for r, row in enumerate(perf_rows)],
        [1.8*inch, 1.4*inch, 1.8*inch, 1.4*inch]
    ))
    story.append(Spacer(1, 10))

    # ── Strategy parameters ──────────────────────────────────────────────────
    story.append(_p("Strategy Parameters", H1_S))
    strat = cfg["strategy"]
    param_rows = [
        ["Parameter", "Value", "Parameter", "Value"],
        ["Signal ticker",    cfg["instruments"]["signal_ticker"],
         "Long vehicle",     cfg["instruments"]["long_ticker"]],
        ["Short vehicle",    cfg["instruments"]["short_ticker"],
         "EMA fast",         str(strat["ema_fast"])],
        ["EMA slow",         str(strat["ema_slow"]),
         "ROC period",       str(strat["roc_period"])],
        ["ROC overbought",   f"{strat['roc_overbought']}%",
         "ROC oversold",     f"{strat['roc_oversold']}%"],
        ["Mixed long pct",   f"{strat['mixed_long_pct']*100:.0f}%",
         "Commission",       f"{cfg['backtest']['commission_pct']*100:.3f}%"],
        ["Slippage",         f"{cfg['backtest']['slippage_pct']*100:.2f}%",
         "Starting equity",  f"${cfg['backtest']['starting_equity']:,.0f}"],
    ]
    story.append(_table(
        [[_p(c, ParagraphStyle("tc2", fontName="Helvetica-Bold" if r==0 else "Helvetica",
             fontSize=8, textColor=WHITE if r==0 else DGREY, leading=11))
          for c in row] for r, row in enumerate(param_rows)],
        [1.8*inch, 1.4*inch, 1.8*inch, 1.4*inch]
    ))
    story.append(Spacer(1, 10))

    # ── Go/No-Go vs QQQ Strategy ─────────────────────────────────────────────
    story.append(_p("Comparison vs Strategy Trader Thresholds", H1_S))
    tr = m.get('total_return_pct', 0)
    dd = abs(m.get('max_drawdown_pct', 0))
    wr = m.get('win_rate_pct', 0)
    gate_rows = [
        ["Gate", "Threshold", "QQQ Result", "Pass?"],
        ["Total return",  "> 0%",   f"{tr:+.2f}%",  "✓" if tr > 0  else "✗"],
        ["Max drawdown",  "< 5%",   f"{dd:.2f}%",   "✓" if dd < 5  else "✗"],
        ["Win rate",      "> 40%",  f"{wr:.1f}%",   "✓" if wr > 40 else "✗"],
        ["Sharpe ratio",  "> 0.5",  f"{m.get('sharpe_ratio',0):.2f}",
         "✓" if m.get('sharpe_ratio',0) > 0.5 else "✗"],
    ]
    story.append(_table(
        [[_p(c, ParagraphStyle("tc3", fontName="Helvetica-Bold" if r==0 else "Helvetica",
             fontSize=8, textColor=WHITE if r==0 else DGREY, leading=11))
          for c in row] for r, row in enumerate(gate_rows)],
        [2.0*inch, 1.2*inch, 1.5*inch, 0.8*inch]
    ))

    story.append(PageBreak())

    # ── Page 2: Recent trades ─────────────────────────────────────────────────
    story.append(_p("Recent Trades (Last 30)", H1_S))
    if not trade_df.empty:
        recent = trade_df.tail(30)
        t_rows = [["Date", "Ticker", "Side", "Shares", "Price", "Value", "Signal"]]
        for _, row in recent.iterrows():
            t_rows.append([
                str(row['date'])[:10],
                row['ticker'],
                row['side'],
                f"{row['shares']:.2f}",
                f"${row['price']:.2f}",
                f"${row['value']:,.2f}",
                row['signal'],
            ])
        story.append(_table(
            [[_p(c, ParagraphStyle("tc4", fontName="Helvetica-Bold" if r==0 else "Helvetica",
                 fontSize=8, textColor=WHITE if r==0 else DGREY, leading=11))
              for c in row] for r, row in enumerate(t_rows)],
            [1.0*inch, 0.7*inch, 0.6*inch, 0.7*inch, 0.8*inch, 0.9*inch, 0.8*inch]
        ))
    else:
        story.append(_p("No trades executed in backtest period.", BODY_S))

    story.append(PageBreak())

    # ── Page 3: Equity curve sample ──────────────────────────────────────────
    story.append(_p("Daily Equity Curve — Last 30 Days", H1_S))
    active_eq = equity_df[equity_df['signal'] != 'WARMUP'].tail(30)
    eq_rows = [["Date", "Equity", "Signal", "TQQQ%", "SQQQ%", "NDX Close"]]
    for _, row in active_eq.iterrows():
        eq_rows.append([
            str(row['date'])[:10],
            f"${row['equity']:,.2f}",
            row['signal'],
            f"{row['tqqq_pct']*100:.0f}%",
            f"{row['sqqq_pct']*100:.0f}%",
            f"{row['ndx_close']:,.0f}",
        ])
    story.append(_table(
        [[_p(c, ParagraphStyle("tc5", fontName="Helvetica-Bold" if r==0 else "Helvetica",
             fontSize=8, textColor=WHITE if r==0 else DGREY, leading=11))
          for c in row] for r, row in enumerate(eq_rows)],
        [1.0*inch, 1.0*inch, 0.8*inch, 0.7*inch, 0.7*inch, 1.0*inch]
    ))

    # ── Footer ────────────────────────────────────────────────────────────────
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(DGREY)
        canvas.drawString(0.75*inch, 0.4*inch,
            "QQQ Strategy  ·  Backtest Report  ·  Ken + Claude AI")
        canvas.drawRightString(letter[0] - 0.75*inch, 0.4*inch,
            f"Page {doc.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    logger.info(f"PDF report saved: {path}")


# ── Main ──────────────────────────────────────────────────────────────────────

def QQQ_main():
    """
    Main entry point for QQQ backtest.

    Execution sequence
    ------------------
    1. Load QQQ_config.json
    2. Create output directory
    3. Fetch 12 months of daily data via yfinance
    4. Run backtest simulation
    5. Save equity curve and trades to CSV
    6. Compute performance metrics
    7. Build PDF report
    8. Print summary to terminal
    """
    # Load config
    config_path = os.path.join(os.path.dirname(__file__), "QQQ_config.json")
    if not os.path.exists(config_path):
        config_path = "QQQ_config.json"
    with open(config_path) as f:
        cfg = json.load(f)

    # Create output directory
    out_dir = cfg["output"]["results_dir"]
    os.makedirs(out_dir, exist_ok=True)

    # Fetch data
    ndx, tqqq, sqqq = QQQ_fetch_data(cfg)

    # Run backtest
    equity_records, trade_records = QQQ_run_backtest(cfg, ndx, tqqq, sqqq)

    # Save CSVs
    equity_df = pd.DataFrame(equity_records)
    trade_df  = pd.DataFrame(trade_records)

    equity_df.to_csv(cfg["output"]["equity_csv"], index=False)
    trade_df.to_csv(cfg["output"]["trades_csv"],  index=False)
    logger.info(f"CSVs saved to {out_dir}/")

    # Compute metrics
    metrics = QQQ_compute_metrics(equity_df, trade_df, cfg)

    # Build PDF report
    QQQ_build_report(metrics, equity_df, trade_df, cfg)

    # Print summary
    print()
    print("=" * 55)
    print("  QQQ Strategy — Backtest Summary")
    print("=" * 55)
    print(f"  Period          : {cfg['backtest']['start_date']} → {cfg['backtest']['end_date']}")
    print(f"  Starting equity : ${metrics.get('start_equity',0):,.2f}")
    print(f"  Final equity    : ${metrics.get('final_equity',0):,.2f}")
    print(f"  Total return    : {metrics.get('total_return_pct',0):+.2f}%")
    print(f"  Max drawdown    : {metrics.get('max_drawdown_pct',0):.2f}%")
    print(f"  Sharpe ratio    : {metrics.get('sharpe_ratio',0):.2f}")
    print(f"  Win rate        : {metrics.get('win_rate_pct',0):.1f}%")
    print(f"  Total trades    : {metrics.get('total_trades',0)}")
    print(f"  Days LONG       : {metrics.get('days_long',0)}")
    print(f"  Days SHORT      : {metrics.get('days_short',0)}")
    print(f"  Report          : {cfg['output']['report_pdf']}")
    print("=" * 55)


if __name__ == "__main__":
    QQQ_main()
