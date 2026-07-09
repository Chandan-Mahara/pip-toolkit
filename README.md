# Alquimie Advisors — Profitability Acceleration Programme (PIP)

Internal toolkit for the IT team. Finds 2–5 % profit leakage in Indian SME financial data.

## Quick start (fresh environment)

```bash
# 1. Clone / extract the repo
# 2. Create and activate a virtual environment
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Generate the Week-1 training dataset
python datasets/generate_dataset.py --seed 42

# Output written to:
#   datasets/clean/        ← ground-truth CSVs (FA-team validation set)
#   datasets/messy/        ← Tally-XML export with planted quality issues
#   datasets/_ground_truth.md  ← GITIGNORED — internal validation key
```

## Repo layout

```
extractor/          Parse Tally XML / CSV → 6 normalised tables (+ auto-map for any workbook)
engine/             Deterministic ratio engine (pandas only, no ML)
packs/              Domain-pack framework (deterministic checks; canonical hotel path)
  shared/           Universal checks: duplicate invoice, vendor dedup, payroll, DSO
  hotel/            Hotel checks: F&B cost, banquet cash, GRN cut-off, discount
hotel/              Earlier standalone hotel detector + validator (superseded by packs/)
narrative/          Claude-API narrative → branded PDF (numbers guarded; text only)
agents/
  ar_collections/   AR-ageing collections agent (approval-gated)
  smart_reorder/    Inventory reorder agent (approval-gated)
orchestrator/       plan → execute → critique → gate → act state machine over the tools
products/           Diagnostic questionnaire + Digital Debt Calculator
dashboards/         Reconciled data feed + Zoho / Power BI specs (production build pending)
common/             Shared utilities (safe IO, PII scrubbing, scope warnings)
mappings/           Saved workbook → table mapping specs
datasets/           Fabricated training data + generator
tests/              pytest suite
docs/               Architecture, runbooks, status
```

## Hard rules (see CLAUDE.md for full list)
- Ratio engine uses **pandas only** — no ML, no LLM.
- Claude API is used for **narrative text only**.
- No live ERP connections for the first 3 months.
- No client data in commits or logs.
- Every agent action requires a **human approval step**.
