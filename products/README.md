# Layer 6 — Client-Facing Products

Two public-facing products that drive inbound enquiries. Both reuse existing toolkit
outputs and benchmarks; neither rebuilds the engine.

| Product | Folder | What it is |
|---|---|---|
| **Diagnostic Questionnaire** | [`questionnaire/`](questionnaire/) | 30 Q / 5 sections → Green / Amber / Red tier |
| **Digital Debt Calculator** | [`debt_calculator/`](debt_calculator/) | 8-field public estimator → annual ₹ leakage |

## Design principle
Each product's business logic lives once, in a **deterministic Python module**
(`scoring.py` / `calculator.py`) that is the tested source of truth. The **React
single-file product mirrors that exact logic** for the public UI, and an optional
**Streamlit app reuses the Python module** for internal FA-team demos. This keeps one
authoritative implementation under test while satisfying "React for public products,
Streamlit for internal tools" (§3/§4).

## Reuse of existing outputs
- Questionnaire content is drafted from `docs/ratio_catalogue.md` (the 5 sections map to the
  catalogue's 5 ratio groups) and the planted-leak taxonomy.
- The calculator reuses engine benchmarks: `dso_tier_c = 45` (`engine/benchmarks.py`) and
  `COST_OF_CAPITAL = 0.12` (`engine/ratio_engine.py`).

## One-command run (fresh environment)
```bash
pip install -r requirements.txt                     # Python + Streamlit fallbacks

# Public React products (no build step; React/Babel via CDN):
cd products/questionnaire   && python -m http.server 8601   # → localhost:8601
cd products/debt_calculator && python -m http.server 8602   # → localhost:8602

# Internal Streamlit fallbacks:
streamlit run products/questionnaire/streamlit_app.py
streamlit run products/debt_calculator/streamlit_app.py
```

## Tests
```bash
python -m pytest tests/test_questionnaire.py tests/test_debt_calculator.py -v
```

## Scope compliance (CLAUDE.md §4/§7)
Deterministic (no ML/LLM); React only for public products, Streamlit only internal; **no
browser storage** anywhere; input validation with clear errors; README + tests per product;
no client data / PII. All questionnaire content is `[NEEDS FA SIGN-OFF]` and swappable via
`questions.json`.
