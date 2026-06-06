# Strategy Trader public site — v1.0.6 release

**URL:** https://sweetstrategytrader.com/  
**Deployed:** 2026-06-06  
**Banner:** `Version: 1.0.6` · `Date: 2026-06-06`  
**Command:** `py deploy.py index`  
**Verification:** CloudFront invalidation completed; live MD5 + version **1.0.6** match  
**Ken approved:** Y (display-only; trader unchanged)

---

## Files

| File | Role |
|------|------|
| `Web/index.html` | Production (S3 `index.html`) |
| `Web/index_v1.0.5_mockup.html` | Local preview (not bumped/deployed with this release) |
| `Web/RELEASE_v1.0.5.md` | Prior site release |
| `Web/RELEASE_v1.0.6.md` | This note |

**Related deploy (same session):** paper dashboard **v2.0.135** via `py deploy.py dashboard` → https://sweetstrategytrader.com/dashboard.html

---

## What changed (v1.0.5 → v1.0.6)

### Paper framework display (dashboard parity)

Alpaca WQA paper feed carries broker-scale equity (~$99k). The public site now mirrors **dashboard v2.0.135** display logic:

- **`isBrokerScaleBalance()`** — detect broker-scale `working_balance` / opening fields
- **`paperFrameworkOpening()` / `paperFrameworkEquity()`** — ~$1k framework base + FIFO realized + open P/L
- **Exposure %** — deployed notional ÷ framework balance (not ÷ ~$99k feed equity)

**Engine unchanged:** trader still sizes and enforces risk on **Alpaca equity** (~$99k paper, ~$1k live).

### Meta / footer

- Site version strings → **v1.0.6**
- Dashboard reference → **v2.0.135**
- Timeline copy references dashboard **v2.0.135** where applicable

---

## Trader rules (site reflects engine — not the paper display layer)

Enforced in Alpaca trader — display layer may show framework balances on paper:

| Rule | Value |
|------|-------|
| Max single order | **$250** |
| Max deployed | **40% of working balance** (ALPACA-EXPOSURE-001; paper **2.23.25**, live **2.23.15**) |
| Max daily balance loss | **$100** |

Paper WQA effective deploy cap ≈ **$40k** at ~$99k equity; live ≈ **$409** at ~$1k equity.

---

## Tests

- `dashboard_account_tests.py` — **38/38** (includes `test_broker_scale_feed_uses_framework_not_wqa_equity`)
- Index deploy: PRE gate (syntax / contract checks per `deploy.py`)

---

## Redeploy

```powershell
# Edit Web/index.html; bump Version: banner if content changed
py deploy.py index
py deploy.py status index
```

---

## Related docs

- `Documentation/SESSION_NOTES.md` — **2026-06-06** session block
- `Live/PROMOTE_CHECKLIST.md` — §9 live promotes
- `dashboard_account_contract.py` — shared framework math with dashboard HTML
