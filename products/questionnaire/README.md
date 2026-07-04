# Diagnostic Questionnaire — Layer 6, Product 1

A public self-assessment: **30 questions across 5 sections** that routes a respondent to a
**Green / Amber / Red** profitability-leakage tier.

## What it does
- Presents 30 questions (5 sections of 6), each a multiple-choice with a risk score 0 (best)
  to 3 (worst).
- Computes `risk_pct = 100 × Σ(points × weight) / Σ(max × weight)` and maps it to a tier
  (Green ≤30%, Amber >30–60%, Red >60%).
- Shows an overall tier plus a per-section breakdown.

> ⚠️ **All content is a DRAFT — `[NEEDS FA SIGN-OFF]`.** Questions/options/weights/thresholds
> are drafted from `Profitability_Acceleration_Program.pptx` logic and `docs/ratio_catalogue.md`
> because the source manual (`AI_for_Small_Business_Manual.docx`) is not yet available. All
> content lives in `questions.json` so it can be swapped with no code change.

## Files
| File | Purpose |
|---|---|
| `questions.json` | **Swappable content** — sections, questions, options, weights, tier thresholds |
| `scoring.py` | Deterministic scoring — **source of truth**, tested |
| `simulation_profiles.json` | 3 fabricated personas + expected tiers (fixtures) |
| `DiagnosticQuestionnaire.jsx` | React component (public product); mirrors `scoring.py` |
| `index.html` | Zero-build browser demo (React via CDN) |
| `streamlit_app.py` | Internal fallback (§3); reuses `scoring.py` |

## Install
No new dependencies for the React product (React/Babel load from CDN). The Python
scoring + Streamlit fallback use the repo's existing `requirements.txt`
(`pip install -r requirements.txt`).

## Run

**Public product (React, one command):**
```bash
cd products/questionnaire && python -m http.server 8601
# open http://localhost:8601/index.html
```
Serve over http (not a `file://`) so the browser can fetch `questions.json`.

**Internal fallback (Streamlit):**
```bash
streamlit run products/questionnaire/streamlit_app.py
```

**Score headlessly (Python):**
```python
from products.questionnaire import scoring
q = scoring.load_questionnaire()
answers = {"WC1": 0, "WC2": 0, ...}   # {question_id: option_index}, all 30
print(scoring.score(answers, q).tier)
```

## Expected output
An overall tier (`Green` / `Amber` / `Red`), a risk percentage, and a section table.
On the 3 simulation profiles:

| Profile | Risk | Tier |
|---|---|---|
| Sunrise Precision (healthy) | 7.8% | Green |
| Midline Components (watch) | 50.0% | Amber |
| Stressed Engineering (leaky) | 88.9% | Red |

## Constraints honoured (CLAUDE.md)
- React only for the public product; Streamlit only as internal fallback (§4).
- Deterministic scoring, no ML/LLM (§4).
- **No browser storage** — React/session state only; nothing persisted or transmitted.
- Input validation with clear errors; every question must be answered before scoring (§7).
- No client data / PII anywhere (§4, §7).

## Tests
`tests/test_questionnaire.py` — structure (5 sections / 30 questions), all-3-profile routing,
all-best→Green, all-worst→Red, and validation/failure cases.
