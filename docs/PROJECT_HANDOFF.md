# PIP Toolkit — Full Project Handoff

> **LATEST STATUS (newer than the body below):** the project has since added a
> deterministic `packs/` detection framework (shared + hotel checks, validated
> against the hotel answer key), a Phase-2 `predictive/dso_risk` collection-risk
> model (separate, read-only, may use scikit-learn; exports a ranked CSV), a branded
> `hotel_report.py` PDF, and `payment_date`/`days_to_pay` labels in the hotel dataset
> generator (`Desktop\Data\hotel.py`). The LLM provider is now Claude-first (OpenAI
> opt-in only). For the full current picture see `PIP_Project_Context_Handoff.md`.

> **Purpose of this document.** Read this top-to-bottom and you will understand the
> entire project without needing any other file. It is written for a fresh LLM (or
> engineer) who has never seen this codebase. It states what the project is, why it
> exists, how every layer works, what is built vs. pending, the hard rules you must
> not break, and exactly how to run and verify everything.
>
> **Authoritative companion files:** `CLAUDE.md` (the binding spec + scope rules) and
> `datasets/_ground_truth.md` (the validation key — **gitignored, never shared with the
> FA team or committed**). If this document and `CLAUDE.md` ever disagree, `CLAUDE.md`
> wins.
>
> **Last updated:** July 2026, after general Excel ingestion + auto-map contradiction
> detection was verified on a real third-party workbook.

---

## 1. What this project is (in one paragraph)

Alquimie Advisors runs a consulting programme called the **Profitability Acceleration
Programme (PIP)**. Its job: find the **2–5% of revenue that Indian SMEs quietly lose to
"profit leakage"** — money trapped in inventory, pricing, working capital, compliance,
and process waste. This repository is the **delivery engine** for that programme: a
reusable, documented, client-deployable toolkit that ingests a company's messy
accounting data, computes 40+ financial ratios deterministically, flags leaks against
benchmarks, writes a plain-English diagnostic, and runs two approval-gated automation
agents. It is a **consulting tool, not a startup product**, and it must work on real,
messy Tally data.

---

## 2. Who builds it and the golden rule

- **Alquimie Advisors** — the consulting firm.
- **FA team** (Financial Analysts) — the domain experts. They define correct answers and
  validate every number the engine produces. They are the customer of the IT team.
- **IT team** (this repo, where the author is an intern) — builds the tools. All FA
  requests flow through a single **IT Lead**; no developer takes ad-hoc scope changes.
- **Author's role:** intern on the IT team, primarily building/validating the toolkit
  layer by layer.

**The golden rule that shapes the whole architecture:**
> **Numbers are deterministic (pandas only). LLMs write words, never numbers.**

Every ratio, total, and leak figure is computed by plain pandas formulae. The LLM (Claude
API) only turns that structured output into narrative prose — and even then a
number-fidelity guard rejects any sentence containing a figure that isn't traceable to
the deterministic output. This is what makes the tool defensible in front of a client.

---

## 3. Six-layer architecture (+ orchestrator)

```
Layer 1  Extraction   messy Tally XML / any Excel  ─►  6 clean standard tables
Layer 2  Ratio engine 6 tables (+ clean CSVs)      ─►  40+ ratios as JSON, RAG + Δ vs benchmark, leaks
Layer 3  Dashboards   ratios JSON                   ─►  4 BI views (Zoho Analytics primary)
Layer 4  Narrative    ratios JSON                   ─►  plain-English diagnostic, branded PDF (Claude API)
Layer 5  Agents       subledger data                ─►  AR Collections + Smart Reorder (human-approved)
Layer 6  Products      public inputs                 ─►  Diagnostic Questionnaire + Digital Debt Calculator
Orchestrator          agentic "brain" ON TOP of the deterministic tools (plan→execute→critique→gate→act)
```

**The 6 standard tables** (Layer 1 output, the contract every later layer depends on):
`ledger`, `inventory`, `ar_aging` (accounts receivable), `ap_aging` (accounts payable),
`sales_register`, `purchase_register`.

---

## 4. Repository layout (actual)

```
Claude_project/
├── CLAUDE.md                  # Binding spec + hard scope rules (READ FIRST)
├── README.md                  # Quick start
├── requirements.txt           # Pinned to Python 3.12/3.13-compatible floors
├── .gitignore                 # Excludes client data, .env, .venv, *.xlsx, ground truth, runs/
├── common/                    # Shared utilities
│   ├── safe_io.py             #   verified writes (write-then-read-back, self-heals stale mounts)
│   ├── pii.py                 #   PII scrubbing for logs
│   └── scope.py               #   scope-degradation warnings
├── datasets/
│   ├── generate_dataset.py    # Builds the fabricated "Prakash Engineering" company
│   ├── generate_degraded.py   # Injects the 5 data-quality issues into messy Tally XML
│   ├── verify.py
│   ├── clean/                 # Ground-truth CSVs (the "answer key" set)   [gitignored real data]
│   ├── messy/                 # Tally XML with planted DQ noise
│   └── _ground_truth.md       # Internal validation key  [GITIGNORED — never share/commit]
├── extractor/                 # LAYER 1
│   ├── data_extractor.py      #   Tally XML → 6 tables (dedup, cleaning, logging)
│   ├── excel_ingest.py        #   file-specific Excel path
│   ├── general_ingest.py      #   config-driven mapping (YAML) → 6 tables, any workbook
│   └── auto_map.py            #   infers a mapping from headers; detects cross-sheet contradictions
├── engine/                    # LAYER 2
│   ├── ratio_engine.py        #   6 tables (+ clean CSVs) → ratios.json, RAG, leaks
│   └── benchmarks.py          #   benchmark values + RAG thresholds
├── dashboards/                # LAYER 3
│   ├── specs/                 #   4 dashboard spec docs + coverage matrix (Zoho Analytics build guides)
│   ├── build_feed.py          #   API data-feed builder
│   └── validate.html          #   HTML validation harness
├── narrative/                 # LAYER 4
│   ├── report_generator.py    #   facts → branded multi-page PDF, number-fidelity guard
│   └── llm_provider.py        #   provider-agnostic LLM wrapper (Claude default, env-keyed)
├── agents/                    # LAYER 5
│   ├── ar_collections/        #   overdue-invoice reminders (3/10/30 days), human approval
│   └── smart_reorder/         #   reorder-point PO drafts, human approval
├── products/                  # LAYER 6
│   ├── questionnaire/         #   30-Q diagnostic (React + Streamlit + scoring.py + questions.json)
│   └── debt_calculator/       #   8-field public Digital Debt Calculator (React + Streamlit + calculator.py)
├── orchestrator/              # AGENTIC LAYER (state machine on top of the tools)
│   ├── contracts.py           #   CaseContext + DiagnosticPath enum + ToolResult
│   ├── registry.py            #   fixed TOOL_REGISTRY (typed wrappers, nothing reimplemented)
│   ├── planner.py             #   picks ONE path from the enum (LLM optional, constrained)
│   ├── critique.py            #   reconciliation + plausibility + fidelity guard (the safety net)
│   ├── synthesis.py           #   guarded narrative
│   ├── orchestrator.py        #   the state machine
│   ├── audit.py               #   append-only decision log
│   ├── run_store.py           #   per-run folders + SQLite index
│   └── __main__.py            #   CLI: python -m orchestrator ...
├── mappings/                  # Saved mapping specs (auto_*.yaml are gitignored)
├── docs/                      # This file, ratio catalogue, checkpoint status, backlogs
└── tests/                     # pytest suite (currently 258 tests)
```

---

## 5. The fabricated training dataset (Layer 0)

Everything is validated against one fabricated company so the FA team can hand-check every
number. **No real client data ever lives in the repo.**

- **Company:** *Prakash Engineering Components Pvt Ltd* — a ₹28 Cr/yr light-engineering B2B
  auto-components manufacturer.
- **Period:** Apr 2023 – Mar 2026 (36 months, 3 fiscal years).
- **Scale:** 220 finished-goods SKUs, 80 raw materials, 55 vendors (top-5 = 70% of spend),
  85 customers (top-10 = 65% of revenue).

**5 planted data-quality issues** — injected only into the messy Tally XML, NOT the clean CSVs.
The extractor must clean them:
1. Vendor "Tata Steel" appears as 4 name variants (dedup test — one miss = fail).
2. Unit price missing on exactly 14% of purchase entries.
3. October 2024 entries incomplete; bank reconciliation not done.
4. 3 customers with no GST number.
5. 12 SKUs with unit cost = 0.

**7 planted profit leaks** — present in BOTH the clean and messy data. The engine must catch
all of them:
| Leak | What | Benchmark |
|---|---|---|
| PL-1 | WIP Days = 43 | 14 days |
| PL-2 | Two FG SKUs with negative contribution margin (FG-089: −₹23/u; FG-156: −₹15/u) | CM > 0 |
| PL-3 | DSO = 78 days for Tier-C customers | 45 days |
| PL-4 | Vendor Rajasthan Alloys (VEN002) overcharging 11% vs commodity index | < 5% |
| PL-5 | Blocked ITC (GST non-filer vendors) | < ₹2L/yr |
| PL-6 | Emergency procurement ~12% | < 8% |
| PL-7 | Excess scrap ~3.1% | < 2.5% |

**Validated result:** all 7 leaks sum to **~₹8.47M ≈ 3.05% of revenue** — inside the expected
2–5% band. (See §11 for a bug this caught.)

---

## 6. Layer 1 — Extraction

Turns messy source data into the 6 clean standard tables. Three ingestion paths:

1. **`data_extractor.py`** — the primary Tally path. Parses messy Tally XML, deduplicates
   vendor/customer name variants, fills/handles missing fields, and logs every
   transformation (the senior consultant must be able to explain to a client *why* a name
   was merged). Target: completes in < 15 minutes; zero tolerance for a missed dedup.
2. **`general_ingest.py`** — **config-driven** ingestion for *any* Excel workbook. Reads a
   YAML mapping (sheet/column → standard field), applies typed operations, and emits the 6
   tables. Requires `approved: true` in the mapping before it will ingest. Emits
   scope-degradation warnings when a table can't be fully populated.
3. **`auto_map.py`** — infers a mapping automatically from **header names only** (structural
   heuristics, no data values sent anywhere), so a new workbook can be diagnosed without a
   hand-written YAML. It also runs a **deterministic cross-sheet contradiction check**
   (see §9) and flags fields needing human review. Optional LLM refinement operates on
   headers only, sentinel-guarded.

**Design intent:** ingestion is *general* — it must not be hardcoded to any one client's
file. Fixes to the mapper are always structural/domain-agnostic, never sheet-name matching.

---

## 7. Layer 2 — The ratio engine (the heart)

`engine/ratio_engine.py`: 6 tables (plus supplementary `datasets/clean/*.csv` for data the
6 tables don't carry) → `ratios.json`. For every ratio it emits the value, a **RAG flag**
(Red/Amber/Green vs benchmark), and the **delta vs benchmark**. It also runs anomaly
detection (flag any >20% month-on-month change) and quantifies each leak in rupees.

**All math is deterministic pandas. No ML, no LLM, no scikit-learn — ever.**

**True Economic View (TEV) — 4 normalisations** (`docs/ratio_catalogue.md` §1): the programme
normalises reported financials before ratio analysis: (TEV-1) EBITDA, (TEV-2) owner salary,
(TEV-3) inventory at replacement cost, (TEV-4) exceptionals. **Important caveat:** the 6
extractor tables contain no P&L/payroll data, so only **TEV-3** is computable today; TEV-1/2/4
are documented as needing a Tally P&L export or manual input. Do not claim they are
implemented.

**Ratio catalogue:** ~45 ratios grouped into Working Capital & Cash Cycle (DSO by tier, DPO,
WIP days, Cash Conversion Cycle, aging buckets), Profitability & Margin (gross margin,
contribution margin per SKU, concentration), Procurement & Vendor (price deviation, emergency
%, blocked ITC), Inventory & Production (WIP, scrap, turnover, zero-cost SKUs), Compliance &
Data-Quality, Customer Value & Revenue trends, and Anomaly Detection. Full formulae, input
tables, benchmarks, and gap flags are in **`docs/ratio_catalogue.md`** — read it before
touching the engine.

**RAG thresholds:** within 10% of benchmark = Green; 10–25% worse = Amber; >25% worse = Red;
no documented benchmark = null (no assessment). >20% MoM anomaly = Red.

**Known gaps (be honest about these):**
- The source docs say "40+ ratios" but only give explicit formulae for ~15; the rest are
  standard analysis ratios inferred to reach 45.
- Many ratios have **no documented benchmark** yet — benchmark values come from PILIE research
  (Paints/IT/L&T/Reliance) not yet in the repo. ~24 benchmarks are pending FA sign-off. Those
  ratios compute but their RAG flag stays blank.
- Some ratios need supplementary `clean/*.csv` (customer tier, WIP, scrap, commodity index,
  GST non-filer flags) that the 6 extractor tables don't contain — the engine accepts both.

---

## 8. Layers 3–6 (summary)

- **Layer 3 — Dashboards.** Four templates to be built in **Zoho Analytics (primary) / Power BI
  (secondary)**: Working Capital, DMC Analysis, Inventory Intelligence, Customer Value. The repo
  currently holds the **spec docs** (`dashboards/specs/`), an API data-feed builder, and an HTML
  validation harness — the **live Zoho dashboards are not yet built.** (NOT Streamlit — Streamlit
  is only for internal tooling.)
- **Layer 4 — Narrative.** `narrative/report_generator.py` turns the ratios JSON into a branded,
  multi-page **diagnostic PDF**. `llm_provider.py` is a provider-agnostic wrapper; **Claude API
  (`claude-sonnet-4-6`) is the only approved provider** — narrative/email text only, never
  numbers. A number-fidelity guard rejects any LLM sentence with an untraceable figure and falls
  back to a deterministic template. Works today with a deterministic fallback; not yet run with a
  live key.
- **Layer 5 — Agents.** **AR Collections Agent** (nudges at 3/10/30 days overdue) and **Smart
  Reorder Agent** (drafts a PO when days-of-stock < lead time + 14-day safety buffer). Built for
  Make.com (primary) / n8n (secondary). **Both require a human approval step before any external
  action** — this is a hard rule. Both pass their 5-scenario tests (including a false-positive that
  must NOT trigger).
- **Layer 6 — Products (public-facing, drive inbound enquiries).**
  - **Diagnostic Questionnaire:** 30 questions / 5 sections → Green/Amber/Red tier. All 3
    simulation profiles route correctly (Sunrise→Green, Midline→Amber, Stressed→Red). React
    product + Streamlit fallback, content-agnostic scoring. **Question content, weights, and tier
    thresholds still need FA sign-off** (`[NEEDS FA SIGN-OFF]`, swappable in `questions.json`).
  - **Digital Debt Calculator:** 8-field public estimator (revenue band, sector, DSO estimate,
    inventory value, SLOB %, manual reporting hrs/wk, GST rating, AR aging) → estimated annual ₹
    leakage. Transparent deterministic formula reusing engine benchmarks. Rate assumptions need FA
    sign-off.

---

## 9. The orchestrator + the general-ingest contradiction check (recent work)

**Orchestrator** (`orchestrator/`): an agentic "brain" that sits *on top of* the deterministic
tools. State machine: **PLAN → EXECUTE → CRITIQUE → SYNTHESIZE → HUMAN_GATE → ACT → DONE**. It
decides *what to investigate* and writes the *narrative*; it never computes a business number and
never reimplements engine logic (it calls the tools via a fixed registry).

Key safety properties:
- **Constrained planner:** returns only a value from a fixed `DiagnosticPath` enum; each maps to a
  fixed tool sequence. With no LLM key it runs a deterministic default; with a key the LLM may only
  swap to another enum value — off-menu replies are discarded. **The findings/numbers are identical
  regardless of path.**
- **Critique = the highest-value part:** (1) reconciliation (leak total == Σ impacts; annual revenue
  == Σ revenue-by-FY on a GST-net basis; every ₹ traces to engine JSON) — failure is a hard stop;
  (2) plausibility (total leakage must be in [0%, 8%]; no single leak > 5%; nothing orders of
  magnitude off) — flags route to human review, never silent; (3) number-fidelity guard on any
  synthesized prose.
- **Graceful degradation:** missing inputs → `DATA_INSUFFICIENT` and it asks for more data rather
  than fabricating. Anything with external side effects runs only when `ctx.approved` is True.
- **Auditable & reproducible:** every decision logged as verified JSON; fixed registry + fixed paths
  ⇒ same numbers every run.

**Cross-sheet contradiction detection** (`auto_map.py`, verified on a real hospital workbook): when
auto-mapping a workbook, the tool compares the same metric across sheets (e.g. a transaction-level
revenue total vs. a summary sheet's stated revenue). If they disagree beyond tolerance it flags a
**contradiction**; a ≥10× gap is flagged as a **"possible unit mismatch"** (e.g. one sheet in crores,
another in rupees). On the real Dhanvantri Hospital workbook it correctly fires 2 contradictions
(revenue ~268,821× and purchases ~138,296× unit mismatches) — which matches that dataset's expert
finding that it is "internally irreconcilable." The tool refuses to silently trust one figure and
surfaces the conflict for human review. This detection is **structural/domain-agnostic** (no sheet
names, no domain words), so it generalises to any workbook.

---

## 10. Hard scope boundaries (do not break — deviations need IT Lead + senior consultant sign-off)

- **No ML/LLM for ratio calculation.** All ratios are deterministic pandas formulae.
- **No autonomous external actions.** Every agent action (WhatsApp/email/PO) needs a human approval
  step.
- **Claude API is the only approved LLM provider.** (The wrapper supports OpenAI, but *defaulting* to
  it is a documented deviation requiring sign-off.)
- **No client data in shared environments, commits, logs, or error messages. No PII in logs.**
- **File-based ingestion only (no live ERP) for the first 3 months.**
- **No custom UI framework:** Streamlit for internal tools only; React only for the two public
  products.
- **DPDP Act compliance:** documented data-deletion process; all API keys in environment variables,
  never in code.

---

## 11. Current status (vs. the September 30 hard checkpoint)

Seven gates must be complete before external partner outreach:

| # | Item | Status |
|---|---|---|
| 1 | `data_extractor.py` on 3 Tally version exports | Built; multi-version confirmation pending |
| 2 | `ratio_engine.py` validated by FA team | Built, reconciled to ground truth within ~0.8%; **FA sign-off pending** |
| 3 | 4 dashboards live on Zoho Analytics | **Specs only — live dashboards not built** |
| 4 | AR Collections Agent (5-scenario) | ✅ Complete, tests pass |
| 5 | Smart Reorder Agent (5-scenario) | ✅ Complete, tests pass |
| 6 | Diagnostic report generator (client-ready PDF) | ✅ Done, tests green |
| 7 | Diagnostic questionnaire (live, scoring) | ✅ Core done; **content needs FA sign-off** |

**Plus (ahead of schedule):** Digital Debt Calculator built; full orchestrator + per-run store built;
general Excel ingestion with auto-map + contradiction detection built and **verified on a real
external workbook**.

**Test suite:** 258 tests. All green on the real machine. (Note: a sandbox mirror used during
development sometimes imported stale bytecode and showed false failures — always trust the real
machine and run with `python -B` to bypass stale `.pyc` caches.)

**A bug this discipline caught (illustrative):** the engine once reported ~10.4% leakage. Reconciling
against `_ground_truth.md` revealed a WIP impact of ₹23,463,726 = exactly 12× the correct
₹1,955,310 — a monthly→annual ×12 error. Fixed; total returned to ~3.05%. Lesson: **a passing test
suite proves consistency with its assumptions, not correctness — always reconcile against independent
ground truth.**

---

## 12. Open items (priority order)

1. **Version control:** initialise git and push to a **private** GitHub repo (`.gitignore` already
   excludes client workbooks, `_ground_truth.md`, `.env`, `.venv`, `runs/`, auto-mappings).
2. **FA sign-offs:** ratio-engine validation, questionnaire content + tier thresholds, debt-calculator
   rates, and ~24 pending benchmark values.
3. **Layer 3:** build the 4 live Zoho Analytics dashboards (only specs exist).
4. **Layer 4:** run the narrative path once with a real Claude key to validate the live-AI path.
5. **Hardening / Go-Live Kit:** edge-case hardening (no SKU data, <12 months history, Tally 9,
   no-structure Excel — produce useful partial output, never crash), security + DPDP review, and a
   Go-Live Kit letting someone off-team deploy the toolkit on a new client in < 4 hours.

---

## 13. How to run everything

```bash
# 0. Environment (Python 3.12/3.13)
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell:  .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 1. Generate the fabricated dataset
python datasets/generate_dataset.py --seed 42        # -> datasets/clean/ + messy/ + _ground_truth.md

# 2. Extract 6 tables from the messy Tally XML
python -m extractor.data_extractor --input datasets/messy/ --output extractor_output/

# 3. Run the ratio engine
python -m engine.ratio_engine --extractor-dir extractor_output --clean-dir datasets/clean \
    --output engine_output/ratios.json

# 4. Generate the diagnostic PDF (deterministic, no key needed)
python -m narrative.report_generator --ratios engine_output/ratios.json \
    --output narrative/output/diag.pdf --no-llm

# --- The one-command orchestrated path (bundles artefacts into runs/<CASE>_<ts>/) ---
# Deterministic, report-only over an existing ratios.json:
python -m orchestrator --case PRAKASH-01 --ratios engine_output/ratios.json --no-llm

# Diagnose ANY Excel workbook by auto-inferring the mapping:
python -m orchestrator --case ACME01 --workbook book.xlsx --auto-map --report out.pdf

# Query past runs:
python -m orchestrator runs --list
python -m orchestrator runs --filter "leakage_pct>5"

# Tests (use -B to avoid stale bytecode surprises)
python -B -m pytest -q
```

---

## 14. Working norms (for whoever continues this)

- **Every component ships with:** a README, pinned `requirements.txt`, input validation with clear
  errors, logging of every transformation, and a manual test case (known inputs → expected outputs)
  for every ratio formula.
- **Friday demo standard:** working code on the fabricated dataset — show it run, show the output
  matches the FA team's manual calc, and show one failure case handled gracefully. "It works on my
  machine" is not a passed demo; it must run in a fresh environment.
- **FA relationship:** acknowledge any data/ratio issue within 24h, fix/explain within 48h; send a
  change log before any new engine version so the FA team can re-validate; never say a data issue
  "can't be fixed" without documenting why and what manual pre-processing is needed.
- **Verification philosophy:** reconcile against independent ground truth, not just the test suite.
  When something "passes" but you can't reproduce it, suspect the environment (stale mount/bytecode)
  and confirm on the real machine with `python -B`.
