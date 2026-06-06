"""
Generate Strategy Trader entry/exit criteria PDF from Alpaca_Trader.py constants (v2.23.3).
Run: py Scripts/generate_entry_exit_criteria_pdf.py
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

import Alpaca_Trader as AT  # noqa: E402

OUT = _REPO / "Documentation" / "Strategy_Trader_Entry_Exit_Criteria.pdf"


def _build_sections() -> list[tuple[str, list[str]]]:
    sym = ", ".join(AT.SYMBOLS)
    tiers = "; ".join(f"score>={s} -> {int(p * 100)}%" for s, p in AT.CONFIDENCE_SIZE_TIERS)

    return [
        (
            "Document",
            [
                f"Strategy Trader / Alpaca_Trader.py version {AT.VERSION}",
                f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')} local time",
                "Applies to paper and live lanes (same engine; lane-specific flags noted).",
                "Signals use completed 5-minute Schwab SIP bars unless noted.",
            ],
        ),
        (
            "Watchlist & data",
            [
                f"Symbols: {sym}",
                f"Bar timeframe: 5 minutes (completed bars only for signals)",
                f"Indicators: EMA({AT.EMA_FAST}/{AT.EMA_SLOW}), RSI({AT.RSI_PERIOD}), VWAP (sizing only)",
                f"Minimum bars for signal: {AT.BARS_NEEDED}",
            ],
        ),
        (
            "Entry signals (when flat)",
            [
                "LONG entry: on last completed bar, EMA20 crossed above EMA50 (prior bar fast <= slow, "
                "current fast > slow) AND close is above both EMA20 and EMA50 -> signal BUY.",
                "SHORT entry (if ALLOW_SHORTS=True): bearish cross (fast crossed below slow) AND close "
                "below both EMAs -> signal SELL opens short.",
                "RSI and VWAP do not block entries (v2.23.0); they affect confidence score and position size only.",
                "No entry on HOLD or insufficient bar history.",
            ],
        ),
        (
            "Entry actions by position state",
            [
                "Flat + BUY: submit bracket long (market entry + stop + take-profit).",
                "Flat + SELL (shorts enabled): submit bracket short.",
                "Already long + BUY: skip (SKIPPED_ALREADY_LONG).",
                "Already short + SELL: skip (SKIPPED_ALREADY_SHORT).",
            ],
        ),
        (
            "Position sizing (new entries)",
            [
                f"Framework working balance: ${AT.SIMULATED_EQUITY:,.0f} + session realized + open P/L (paper); "
                "live uses Alpaca equity for display, same framework for sizing.",
                f"Confidence tiers (0-10 score): {tiers} of working balance.",
                f"Soft exposure cap: {int(AT.MAX_TOTAL_EXPOSURE_PCT * 100)}% of working balance across all positions.",
                f"Hard caps: max ${AT.MAX_ORDER_NOTIONAL_DOLLARS:,.0f} per order; max "
                f"${AT.MAX_DEPLOYED_NOTIONAL_DOLLARS:,.0f} total deployed notional.",
                "Whole-share notional from price; capital_guard may reduce or block size.",
            ],
        ),
        (
            "Bracket order structure (at entry)",
            [
                f"Stop-loss: {AT.STOP_LOSS_PCT * 100:.1f}% from entry price.",
                f"Take-profit: {AT.TAKE_PROFIT_R_MULT:.1f}R (R = stop distance).",
                "Alpaca OCO/bracket: entry fill arms exit stop and limit TP.",
            ],
        ),
        (
            "Entry blocks (must all pass)",
            [
                f"T-{AT.ENTRY_LOCKOUT_MINUTES} minutes before close: no new entries (entry_lockout).",
                f"T-{AT.EOD_FLATTEN_MINUTES} minutes before close: EOD lockout also blocks new entries.",
                f"Daily loss lockout: working balance down >= ${AT.MAX_DAILY_BALANCE_LOSS_DOLLARS:,.0f} "
                "from session start -> no new entries.",
                f"T+2 symbol cooldown (paper + live): after same-day FIFO round-trip, no new entry until "
                f"{AT.SYMBOL_T2_COOLDOWN_TRADING_DAYS} NYSE sessions after close day "
                f"(SYMBOL_T2_COOLDOWN_ENABLED={AT.SYMBOL_T2_COOLDOWN_ENABLED}).",
                "Live only, equity < $25k: block if trading_blocked, pattern_day_trader, or "
                f"daytrade_count >= {AT.LIVE_PDT_MAX_DAYTRADES}.",
                f"Live entry verify: Alpaca last trade within {AT.ENTRY_LIVE_VS_BAR_MAX_GAP_PCT * 100:.1f}% "
                f"of 5m bar close; ticks jumping >{AT.LIVE_PRICE_MAX_JUMP_PCT * 100:.0f}% vs prior sample ignored.",
                "Paper: same live-verify and 5s price poll on open positions; stale intraday exit OFF.",
                f"Stop-out same-day re-entry: BLOCK_REENTRY_AFTER_STOP_OUT={AT.BLOCK_REENTRY_AFTER_STOP_OUT} "
                "(if True, losing stop-out blocks symbol rest of ET day).",
                "Notional <= 0 or capital guard failure -> BLOCKED_CAP.",
            ],
        ),
        (
            "Exit signals (open position)",
            [
                "Long + SELL signal: close long at market (CLOSED_SIGNAL).",
                "Short + BUY signal: cover short at market (CLOSED_SIGNAL).",
                "Opposite signal while in position does not wait for bracket; signal flip is active exit.",
            ],
        ),
        (
            "Exit — bracket & ratchet",
            [
                f"Initial bracket stop {AT.STOP_LOSS_PCT * 100:.1f}% / TP {AT.TAKE_PROFIT_R_MULT:.1f}R until ratchet arms.",
                f"Ratchet arms when unrealized P/L >= ${AT.POSITION_PROFIT_ARM_DOLLARS:.2f}.",
                f"After arm: tighten stop only (never loosen); trail cushion ${AT.POSITION_TRAIL_CUSHION_TIGHT_DOLLARS:.2f}; "
                "bracket TP kept on broker (v2.22.15+).",
                f"Ratchet poll every {AT.RATCHET_POLL_SEC}s (live); paper uses {AT.LIVE_PRICE_POLL_SEC}s live price on open positions.",
                f"Min {AT.RATCHET_MIN_REPLACE_SEC}s between stop replace orders.",
            ],
        ),
        (
            "Exit — scheduled & risk",
            [
                f"EOD flatten T-{AT.EOD_FLATTEN_MINUTES} min: cancel all orders; close all positions (CLOSED_FLATTEN). "
                f"LIVE_PDT_SWING_MODE={AT.LIVE_PDT_SWING_MODE} (always flatten when False).",
                f"Post-close audit ({AT.POST_CLOSE_GRACE_SEC}s after close): force-flat stragglers (CLOSED_AUDIT).",
                "SOD reconcile (pre-market, market closed): force-flat leftover positions/orders from failed EOD.",
                "SOD at market-open restart: preserves open positions (mid-session restart).",
                f"Profit bank: USE_PROFIT_BANK={AT.USE_PROFIT_BANK} (if True, market exit at "
                f"${AT.POSITION_PROFIT_BANK_DOLLARS:.2f} unrealized).",
                f"Stale exit: paper={AT.PAPER_STALE_EXIT_ENABLED}, live={AT.LIVE_STALE_EXIT_ENABLED} "
                f"({AT.STALE_POSITION_MINUTES}m flat range rules; CLOSED_STALE).",
                f"Emergency: operator 'unwind' or Ctrl+C path -> CLOSED_UNWIND / CLOSED_MANUAL.",
            ],
        ),
        (
            "Confidence score (sizing only, not entry gate)",
            [
                "Trend (0-4): EMA20/50 slope, price vs VWAP, RSI > 50.",
                "Volatility (0-3): ATR%, bar range%, small body.",
                "Position (0-3): deploy headroom, soft daily loss, not on stop-out list, not in T+2 cooldown.",
                "Total confidence 0-10 maps to size tier above.",
            ],
        ),
        (
            "Operator controls",
            [
                "q / quit: stop trader loop; positions left open at broker.",
                "unwind: emergency close all positions.",
                "Start_trader.cmd paper | live: calendar gate, single instance lock per lane.",
            ],
        ),
    ]


def main() -> int:
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except ImportError:
        print("ERROR: reportlab required. pip install reportlab")
        return 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "STTitle",
        parent=styles["Heading1"],
        fontSize=16,
        spaceAfter=12,
    )
    h_style = ParagraphStyle(
        "STHead",
        parent=styles["Heading2"],
        fontSize=12,
        spaceBefore=14,
        spaceAfter=6,
    )
    body = ParagraphStyle(
        "STBody",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        leftIndent=12,
        spaceAfter=4,
    )

    story = [
        Paragraph("Strategy Trader — Trade Entry &amp; Exit Criteria", title_style),
        Spacer(1, 0.15 * inch),
    ]

    for heading, bullets in _build_sections():
        story.append(Paragraph(heading, h_style))
        for line in bullets:
            safe = (
                line.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            story.append(Paragraph(f"• {safe}", body))
        story.append(Spacer(1, 0.08 * inch))

    doc = SimpleDocTemplate(
        str(OUT),
        pagesize=letter,
        rightMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )
    doc.build(story)
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
