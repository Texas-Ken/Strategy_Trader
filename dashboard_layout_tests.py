"""
Layout tests for strategy_trader_dashboard.html signal-scan condition pills.
Uses Playwright to measure DOM boxes and fail if any pills overlap.
"""

from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DASHBOARD_HTML = PROJECT_ROOT / "Dashboard" / "strategy_trader_dashboard.html"
FIXTURE_HTML = PROJECT_ROOT / "Dashboard" / "signal_pill_layout_fixture.html"

OVERLAP_JS = """
() => {
  const rows = Array.from(document.querySelectorAll('.condition-row'));
  for (const row of rows) {
    const pills = Array.from(row.querySelectorAll('.condition-pill'));
    for (let i = 0; i < pills.length; i++) {
      for (let j = i + 1; j < pills.length; j++) {
        const a = pills[i].getBoundingClientRect();
        const b = pills[j].getBoundingClientRect();
        const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (overlapX > 1 && overlapY > 1) {
          const sym = row.closest('.signal-cell')?.querySelector('.signal-sym')?.textContent?.trim();
          return {
            sym,
            a: pills[i].textContent.trim(),
            b: pills[j].textContent.trim(),
            overlapX: Math.round(overlapX * 10) / 10,
            overlapY: Math.round(overlapY * 10) / 10,
          };
        }
      }
    }
  }
  return null;
}
"""

TWO_LINE_ROWS_JS = """
() => {
  const cells = Array.from(document.querySelectorAll('.signal-cell'));
  for (const cell of cells) {
    const conditions = cell.querySelector('.signal-conditions');
    if (!conditions) continue;
    const buy = conditions.querySelector('.condition-row--buy');
    const short = conditions.querySelector('.condition-row--short');
    if (!buy || !short) {
      return { sym: cell.querySelector('.signal-sym')?.textContent?.trim(), error: 'missing buy or short row' };
    }
    for (const row of [buy, short]) {
      const pills = Array.from(row.querySelectorAll('.condition-pill'));
      if (!pills.length) {
        return { sym: cell.querySelector('.signal-sym')?.textContent?.trim(), error: 'empty pill row' };
      }
    }
    const buyBottom = buy.getBoundingClientRect().bottom;
    const shortTop = short.getBoundingClientRect().top;
    if (shortTop < buyBottom - 1) {
      return {
        sym: cell.querySelector('.signal-sym')?.textContent?.trim(),
        error: 'buy and short rows overlap vertically',
      };
    }
  }
  return null;
}
"""


def test_dashboard_signal_pill_css_contract() -> None:
    text = DASHBOARD_HTML.read_text(encoding="utf-8")
    assert ".condition-row { display: flex; flex-wrap: wrap;" in text, (
        "condition-row must flex-wrap in narrow signal cells (v2.0.107+)"
    )
    assert "font-size: 8px" in text and "padding: 4px 7px" in text, (
        "condition-pill must use current compact size"
    )
    assert "justify-content: center" in text, (
        "pills must use baseline center clustering"
    )
    style_start = text.find("<style>")
    style_end = text.find("</style>")
    style_block = text[style_start:style_end] if style_start >= 0 and style_end > style_start else ""
    assert "space-evenly" not in style_block, (
        "space-evenly stretches rows independently"
    )
    assert "align-items: center" in text and "flex-direction: column" in text, (
        "buy and short rows must share one centered pill block"
    )
    assert "condition-row--buy" in text and "condition-row--short" in text, (
        "buy and short pills must use separate row classes"
    )
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" not in text, (
        "2-column pill grid removed"
    )
    assert ".signal-cell {" in text and "min-width: 0" in text, (
        "signal-cell must allow grid shrink in narrow columns"
    )
    assert "signal-conditions" in text, "flat scan must wrap buy/short pill rows"
    assert "signalConditionBlock" in text and "conditionPills(" in text, (
        "renderSignals must group buy/short pill rows"
    )


def test_dashboard_render_signals_no_overlap() -> None:
    if not DASHBOARD_HTML.is_file():
        raise FileNotFoundError(DASHBOARD_HTML)

    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    mock_signals = {
        sym: {
            "signal": "HOLD",
            "rsi": 40.0,
            "price": 10.0,
            "vwap": 10.5,
            "crossed_up": False,
            "ema_above": False,
            "price_above_emas": False,
            "rsi_buy_ok": False,
            "crossed_down": True,
            "ema_below": True,
            "price_below_emas": True,
            "rsi_short_ok": True,
            "below_vwap": True,
            "short_requires_vwap": True,
            "allow_shorts": True,
            "outcome": "HOLD",
        }
        for sym in [
            "CCCC", "HPP", "MARA", "HCWB", "AGPU",
            "CHGG", "ZIP", "CDXS", "BW", "BLZE",
        ]
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.goto(uri, wait_until="networkidle")
        page.evaluate(
            """(signals) => {
              renderSignals(signals, [], new Date().toISOString());
            }""",
            mock_signals,
        )
        overlap = page.evaluate(OVERLAP_JS)
        row_layout = page.evaluate(TWO_LINE_ROWS_JS)
        browser.close()

    assert overlap is None, f"dashboard renderSignals pills overlap: {overlap}"
    assert row_layout is None, f"dashboard pill rows layout: {row_layout}"


def test_signal_pill_fixture_no_overlap() -> None:
    if not FIXTURE_HTML.is_file():
        raise FileNotFoundError(FIXTURE_HTML)

    from playwright.sync_api import sync_playwright

    uri = FIXTURE_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(uri, wait_until="networkidle")
        overlap = page.evaluate(OVERLAP_JS)
        row_layout = page.evaluate(TWO_LINE_ROWS_JS)
        browser.close()

    assert overlap is None, f"fixture pills overlap: {overlap}"
    assert row_layout is None, f"fixture pill rows layout: {row_layout}"


def test_dashboard_html_signal_pill_css_matches_fixture() -> None:
    dash = DASHBOARD_HTML.read_text(encoding="utf-8")
    fix = FIXTURE_HTML.read_text(encoding="utf-8")
    for rule in (
        ".condition-row { display: flex; flex-wrap: wrap;",
        "justify-content: center",
        "flex-direction: column",
        "font-size: 8px",
        "padding: 4px 7px",
        "condition-row--buy",
        "condition-row--short",
    ):
        assert rule in dash, f"dashboard missing layout rule: {rule}"
        assert rule in fix, f"fixture missing layout rule: {rule}"

    dash_ver = re.search(r"const DASHBOARD_VERSION = '([^']+)'", dash)
    assert dash_ver, "DASHBOARD_VERSION constant missing"
    parts = tuple(int(x) for x in dash_ver.group(1).split("."))
    assert parts >= (2, 0, 45), "expected dashboard v2.0.45+ adaptive price formatting"
    assert "escapePillLabel" in dash, "pill labels must be HTML-escaped"


def test_render_signals_html_has_no_broken_pill_tags() -> None:
    if not DASHBOARD_HTML.is_file():
        raise FileNotFoundError(DASHBOARD_HTML)

    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    mock_signals = {
        "CCCC": {
            "signal": "HOLD",
            "rsi": 40.0,
            "price": 10.0,
            "vwap": 10.5,
            "crossed_up": False,
            "ema_above": False,
            "price_above_emas": False,
            "rsi_buy_ok": False,
            "crossed_down": True,
            "ema_below": True,
            "price_below_emas": True,
            "rsi_short_ok": True,
            "below_vwap": True,
            "short_requires_vwap": True,
            "allow_shorts": True,
            "outcome": "HOLD",
        }
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.goto(uri, wait_until="networkidle")
        page.evaluate(
            "(signals) => renderSignals(signals, [], new Date().toISOString())",
            mock_signals,
        )
        html = page.locator(".signal-cell").first.inner_html()
        browser.close()

    lowered = html.lower()
    assert "<ema" not in lowered, f"broken pill HTML from unescaped <: {html!r}"
    assert "px<ema" not in lowered.replace("&lt;", ""), f"raw < in pill markup: {html!r}"
