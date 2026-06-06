"""Playwright checks for paper Go/No-Go gate metrics and layout.

Run: py dashboard_gate_layout_tests.py
"""

from __future__ import annotations

from pathlib import Path

from dashboard_gate_contract import (
    FORMAL_GATE_MAY20_21_RR_TEXT,
    FORMAL_GATE_MAY20_21_WIN_RATE,
    GATE_PERIOD_MAY20_21_ACTIVITY,
    build_paper_gate_values,
)

PROJECT_ROOT = Path(__file__).resolve().parent
DASHBOARD_HTML = PROJECT_ROOT / "Dashboard" / "strategy_trader_dashboard.html"
METRICS = {"metrics_start": "2026-05-20T00:00:00"}
ACCOUNT = {"simulated_equity": 1000, "unrealized_pl_today": 0, "exposure_pct": 0, "exposure_cap": 40}


def test_gate_metrics_may20_21_python() -> None:
    values = build_paper_gate_values(ACCOUNT, [], METRICS, GATE_PERIOD_MAY20_21_ACTIVITY)
    assert values["win_rate"]["value"] == FORMAL_GATE_MAY20_21_WIN_RATE
    assert values["win_rate"]["text"] == "100.0%"
    assert values["rr"]["text"] == FORMAL_GATE_MAY20_21_RR_TEXT == "0 losing trades"


def test_playwright_gate_layout_may20_21() -> None:
    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(uri, wait_until="networkidle")
        result = page.evaluate(
            """({ account, metrics, activity }) => {
              function textRight(el) {
                const range = document.createRange();
                range.selectNodeContents(el);
                let right = el.getBoundingClientRect().left;
                for (const r of range.getClientRects()) right = Math.max(right, r.right);
                return right;
              }
              function textLeft(el) {
                const range = document.createRange();
                range.selectNodeContents(el);
                let left = el.getBoundingClientRect().right;
                for (const r of range.getClientRects()) left = Math.min(left, r.left);
                return left;
              }
              renderGates(account, [], metrics, activity, '2026-05-21T20:00:00Z');
              const card = document.querySelector('.card-gates');
              const cardR = card.getBoundingClientRect();
              const needsHScroll = card.scrollWidth > card.clientWidth + 2;
              const paperCells = Array.from(document.querySelectorAll('.gate-grid .paper-col'));
              const texts = paperCells.map(el => el.innerText.trim());
              const clipped = paperCells.filter(el => {
                const r = el.getBoundingClientRect();
                return r.right > cardR.right - 2 || r.left < cardR.left;
              });
              const label = document.querySelector('.gate-grid .gate-label:not(.gate-head)');
              const btCell = document.querySelector('.gate-grid .bt-col');
              const hasLive = !!document.querySelector('.gate-grid .gate-head.live');
              return {
                texts,
                clipped: clipped.length,
                needsHScroll,
                hasLive,
                visualLabelToBt: textLeft(btCell) - textRight(label),
              };
            }""",
            {"account": ACCOUNT, "metrics": METRICS, "activity": GATE_PERIOD_MAY20_21_ACTIVITY},
        )
        browser.close()

    assert result["clipped"] == 0, result
    assert not result["needsHScroll"], result
    assert result["hasLive"], result
    assert result["visualLabelToBt"] < 28, result
    assert any("100.0%" in t for t in result["texts"]), result["texts"]
    assert any("0 losing trades" in t for t in result["texts"]), result["texts"]
    texts = result["texts"]
    assert any(
        "0 losing trades" in t and ("\u2713" in t or "\u2714" in t or t.strip().endswith("OK"))
        for t in texts
    ), texts


def test_playwright_gates_same_row_as_positions() -> None:
    """positions-gates-row: ~80% open positions, ~20% gates + Live column present."""
    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(uri, wait_until="networkidle")
        ok = page.evaluate(
            """({ account, metrics, activity }) => {
              renderGates(account, [], metrics, activity, '2026-05-21T20:00:00Z');
              const row = document.querySelector('.positions-gates-row');
              const posCard = document.querySelector('.positions-gates-row .open-positions');
              const gatesCard = document.querySelector('.positions-gates-row .card-gates');
              if (!row || !posCard || !gatesCard) return { ok: false, why: 'missing card' };
              const pr = posCard.getBoundingClientRect();
              const gr = gatesCard.getBoundingClientRect();
              const rowW = row.getBoundingClientRect().width;
              const posPct = (pr.width / rowW) * 100;
              const gatesPct = (gr.width / rowW) * 100;
              const sameRow = Math.abs(pr.top - gr.top) < 8;
              const gatesHasGrid = !!gatesCard.querySelector('.gate-grid');
              const hasLive = !!gatesCard.querySelector('.gate-head.live');
              const liveHeader = (gatesCard.querySelector('.gate-head.live') || {}).innerText || '';
              const livePlaceholders = gatesCard.querySelectorAll('.gate-live-empty').length;
              const liveBoxCells = gatesCard.querySelectorAll('.gate-live-col').length;
              return {
                ok: sameRow && gatesHasGrid && hasLive && livePlaceholders === 4 && liveBoxCells === 0
                  && /live/i.test(liveHeader)
                  && posPct > 76 && posPct < 84 && gatesPct > 16 && gatesPct < 24,
                posPct, gatesPct, prTop: pr.top, grTop: gr.top, gatesHasGrid, hasLive, sameRow,
                livePlaceholders, liveHeader, liveBoxCells,
              };
            }""",
            {"account": ACCOUNT, "metrics": METRICS, "activity": GATE_PERIOD_MAY20_21_ACTIVITY},
        )
        browser.close()
    assert ok["ok"], ok


def test_playwright_gate_bt_column_flight_plan() -> None:
    from playwright.sync_api import sync_playwright

    uri = DASHBOARD_HTML.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(uri, wait_until="networkidle")
        bt = page.evaluate(
            """({ account, metrics, activity }) => {
              renderGates(account, [], metrics, activity, '2026-05-21T20:00:00Z');
              return Array.from(document.querySelectorAll('.gate-grid .bt-col'))
                .map(el => el.innerText.trim()).join('|');
            }""",
            {"account": ACCOUNT, "metrics": METRICS, "activity": GATE_PERIOD_MAY20_21_ACTIVITY},
        )
        title = page.locator(".card-gates .card-label").inner_text()
        browser.close()

    assert "53.8%" in bt, bt
    assert "29.4%" not in bt, bt
    assert "Screen50" not in title, title
    assert "3 sym" in title.lower(), title


SCENARIOS = [
    ("Python May20-21 gate metrics", test_gate_metrics_may20_21_python),
    ("Playwright May20-21 gate layout", test_playwright_gate_layout_may20_21),
    ("Playwright positions/gates row ratio", test_playwright_gates_same_row_as_positions),
    ("Playwright BT column flight plan", test_playwright_gate_bt_column_flight_plan),
]


if __name__ == "__main__":
    failed = 0
    for name, fn in SCENARIOS:
        try:
            fn()
            print(f"PASS  {name}")
        except Exception as exc:
            failed += 1
            msg = str(exc).encode("ascii", "backslashreplace").decode("ascii")
            print(f"FAIL  {name}: {msg}")
    if failed:
        raise SystemExit(1)
    print(f"\n{len(SCENARIOS)} passed")
