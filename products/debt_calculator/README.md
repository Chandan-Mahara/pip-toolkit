# Digital Debt Calculator — Layer 6, Product 2

A public **8-field estimator** of the annual ₹ profit leakage in an SME. Deterministic,
transparent, and completable by a non-technical user in under 3 minutes.

## The 8 fields
1. Revenue band  2. Sector  3. DSO estimate (days)  4. Inventory value (₹)
5. SLOB % (slow/obsolete stock)  6. Manual reporting hours/week
7. GST compliance rating  8. AR aging status

## The formula (transparent, deterministic — no ML/LLM)
```
1. Receivables financing  = revenue × max(DSO − 45, 0)/365 × 0.12
2. Inventory SLOB drag    = inventory_value × SLOB% × 0.20
3. Manual reporting cost  = hours/week × 52 × ₹600
4. GST / ITC leakage      = revenue × {Good 0%, Average 0.1%, Poor 0.3%}
5. AR bad-debt provision  = revenue × {Healthy 0%, Stretched 0.15%, Critical 0.4%}
total = (1+2+3+4+5) × sector_factor {Mfg 1.00, Trading 1.05, Services 0.90, Other 1.00}
```
`revenue` is the band midpoint. Benchmarks reuse the engine: **DSO 45** (`engine/benchmarks.py`
`dso_tier_c`) and **cost of capital 0.12** (`ratio_engine.COST_OF_CAPITAL`). Rates marked
`[NEEDS FA SIGN-OFF]` (holding rate, hourly cost, GST/AR/sector factors) are conservative
drafts pending FA validation. Full derivation in `calculator.py`.

## Files
| File | Purpose |
|---|---|
| `calculator.py` | Deterministic formula — **source of truth**, tested |
| `DebtCalculator.jsx` | React component (public product); mirrors `calculator.py` |
| `index.html` | Zero-build browser demo (React via CDN) |
| `streamlit_app.py` | Internal fallback (§3); reuses `calculator.py` |

## Install
No new dependencies for the React product (React/Babel via CDN). Python + Streamlit use the
repo's existing `requirements.txt`.

## Run
**Public product (React, one command):**
```bash
cd products/debt_calculator && python -m http.server 8602
# open http://localhost:8602/index.html
```
**Internal fallback (Streamlit):**
```bash
streamlit run products/debt_calculator/streamlit_app.py
```
**Estimate headlessly (Python):**
```python
from products.debt_calculator import calculator as c
r = c.estimate_leakage("₹5–25 Cr", "Manufacturing", 78, 20_000_000, 15, 10, "Poor", "Critical")
print(r.total_annual_inr, r.pct_of_revenue)   # 3589397.26 2.39
```

## Expected output
Estimated annual leakage in ₹, as a % of revenue, plus a breakdown by driver. Worked example
(15 Cr manufacturer, DSO 78, ₹2 Cr inventory @15% SLOB, 10 h/wk, Poor GST, Critical AR):
**₹3,589,397 ≈ 2.39% of revenue**.

## Constraints honoured (CLAUDE.md)
- React only (public product); deterministic, no ML/LLM (§4).
- **No browser storage** — React state only; nothing persisted or transmitted.
- Input validation with clear, field-specific errors (§7). No client data / PII (§4, §7).

## Tests
`tests/test_debt_calculator.py` — exact known-input→₹ cases, DSO-at/below-benchmark,
sector factor, pure-function determinism, and validation/failure cases.
