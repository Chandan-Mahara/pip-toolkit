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
extractor/          Parse Tally XML / CSV → normalised DataFrames
engine/             Deterministic ratio engine (pandas only, no ML)
dashboards/
  internal/         Streamlit dashboard (IT / FA team)
  client/           React dashboard (client-facing)
narrative/          Claude API narrative generation (summaries only)
agents/
  ar_collections/   CrewAI AR-ageing agent
  smart_reorder/    CrewAI inventory reorder agent
products/           Packaged output artefacts
datasets/           Fabricated training data + generator
tests/              pytest suite
docs/               Architecture, runbooks, API specs
```

## Hard rules (see CLAUDE.md for full list)
- Ratio engine uses **pandas only** — no ML, no LLM.
- Claude API is used for **narrative text only**.
- No live ERP connections for the first 3 months.
- No client data in commits or logs.
- Every agent action requires a **human approval step**.
