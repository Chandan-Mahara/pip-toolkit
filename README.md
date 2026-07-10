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
predictive/         Phase-2 read-only ML models: dso_risk, demand_forecast, no_show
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
run/                SINGLE entry point - auto-detects domain, runs the right pipeline
hotel_run/          One-command hotel pipeline (detection + models + PDF + manifest.json)
go_live/            Go-Live Kit: end-to-end self-check `python -m go_live.selfcheck`
scripts/            Standalone dev utilities, run as `python -m scripts.<name>`:
                    run_clickright.py, scale_benchmark.py
tests/              pytest suite (includes tests/messy/ messy-workbook generator)
docs/               Architecture, runbooks, status
hotel_report.py     (root) branded hotel diagnostic PDF - imported by hotel_run, kept at root
```

## Hard rules (see CLAUDE.md for full list)
- Ratio engine uses **pandas only** — no ML, no LLM.
- Claude API is used for **narrative text only**.
- No live ERP connections for the first 3 months.
- No client data in commits or logs.
- Every agent action requires a **human approval step**.

## Current status (latest)
- **`packs/`** — deterministic domain-pack detection (shared + hotel checks), validated.
- **`predictive/dso_risk`** — Phase-2 collection-risk model (separate, read-only ML; exports a ranked CSV): `python -m predictive.dso_risk --workbook ..\Data\hotel_dataset.xlsx --out dso_priority.csv`
- **`hotel_report.py`** — branded hotel diagnostic PDF: `python hotel_report.py --workbook ..\Data\hotel_dataset.xlsx`
- **Single entry point:** `python -m run --workbook <file-or-dir> [--cockpit]` auto-detects the domain (hotel `.xlsx` vs manufacturing table dir) and runs the right detection + predictive + report + cockpit. `python -m hotel_run` still works (hotel-only).
- **Go-Live:** deploy on a new client in <1h - run `python -m go_live.selfcheck`, then follow `docs/GO_LIVE.md`; sign `docs/SECURITY_DPDP.md` first.
- Full context for a fresh reader/LLM: `PIP_Project_Context_Handoff.md`.
