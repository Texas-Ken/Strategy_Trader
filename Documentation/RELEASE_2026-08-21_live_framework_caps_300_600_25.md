# RELEASE — Live CMA framework caps $300 / $600 / $25 (2026-08-21)

**Date:** 2026-08-21  
**Lane:** Live 038 + 418 + 871  
**Ken approved:** Y — Maximum Order $300, Max Open Trade Value $600, Max Daily Balance Loss $25 for all live traders

## Caps (all live)

| Framework row | Value |
|---------------|------:|
| Maximum Order | **$300** |
| Max Open Trade Value | **$600** |
| Max Daily Balance Loss | **$25** |

Target order notional set to **$150** (half of max order). Strategy/books unchanged (MA8_90 · CLSK HTZ JOBY EOSE). Paper Control stays at 5× ($4500 / $375).

## Files

- `cma_lane_defaults.py` **1.5.1** — `apply_live_framework_caps`
- `Config/schwab_038_bar.json`, `schwab_418_bar.json`, `alpaca_bar_live.json`
- Dashboard publish: 038 / 418 / 871 — `max_deployed_notional` from `CMA_MAX_DEPLOYED_NOTIONAL` / config

## Tests

`py test_alpaca_arc_live.py` — 28/28 OK

## Restart

Live 038 / 418 / 871 required to load.
