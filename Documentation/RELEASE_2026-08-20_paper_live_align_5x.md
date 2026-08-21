# RELEASE — Paper Control live-align @ 5× (2026-08-20)

**Date:** 2026-08-20  
**Lane:** Paper Control (WQA)  
**Ken approved:** Y — align paper with live; 5×; scale Maximum Order / Max Open Trade Value / Max Daily Balance Loss  

## Mapping (vs 418 baseline)

| Knob | 418 (1× size unit) | Paper 5× |
|------|-------------------|----------|
| Pattern / book | MA8_90 · CLSK HTZ JOBY EOSE | Same |
| Spike | ON 1.5 | Same |
| max_open | 1 | 1 |
| Trip / room | $1.50 / $0.05 (~30 sh) | **$7.50 / $0.05 (~150 sh)** |
| Target notional | $450 | **$2250** |
| Maximum Order | $900 | **$4500** |
| TP | $2.25 | **$11.25** |
| Max Daily Balance Loss | $75 | **$375** |
| Arm | $0.50 | $0.50 |

Max Open Trade Value on the dashboard remains **40% of equity** (paper ~$100k → large); order caps above are the trade-size controls Ken named.

## Files

- `cma_lane_defaults.py` **1.5.0** — `apply_paper_live_align_5x`
- `Config/alpaca_bar_paper_b.json`
- `Config/symbols_watchlist_bar_paper_control.json`, `symbols_watchlist_bar_paper.json`
- `test_alpaca_arc_live.py`

## Tests

`py test_alpaca_arc_live.py` — 28/28 OK

## Next

Restart Paper Control to load. Deploy paper-control dashboard only if Ken says deploy.
