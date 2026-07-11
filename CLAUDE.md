# CLAUDE.md — Alquimie Advisors: Profitability Acceleration Programme (PIP)
> Source documents: `PIP_IT_Team_Agenda.docx` (anchor spec) · `Internship_Orientation.docx`
> Ratio formulae and per-ratio benchmarks live in `AI_system.docx` and
> `Profitability_Acceleration_Program.pptx` — read those before building the engine.

---

## 1. Project Goal

Find the 2–5 % of revenue that Indian SMEs lose to hidden "profit leakage" — money
trapped in inventory, pricing, working capital, compliance, and process waste.
Build a reusable, documented, client-deployable consulting delivery engine, not a
startup product. Every component must work on real, messy Tally data.

---

## 2. Six-Layer Architecture

| Layer | What you build |
|---|---|
| **1 — Data extraction** | Connectors for Tally Prime (XML/ODBC via TallyPy), Zoho Books (SDK), QuickBooks (OAuth 2.0 API), Excel/CSV (pandas). **Output: 6 clean standardised tables** — ledger, inventory, AR aging, AP aging, purchase register, sales register. |
| **2 — Ratio engine** | Python engine: normalised financials (4 True Economic View adjustments: EBITDA, owner salary, inventory, exceptionals), **all 40+ ratios**, RAG flagging vs industry benchmarks, anomaly detection (flag >20% month-on-month change). All ratios are deterministic pandas formulae — **no ML, no LLM**. |
| **3 — Dashboards** | 4 templates in **Zoho Analytics (primary) / Power BI (secondary)**: Working Capital, DMC Analysis, Inventory Intelligence, Customer Value. Updated via API data feeds. |
| **4 — AI narrative** | **Claude API (`claude-sonnet-4-6`)** only. Input: ratio engine JSON + benchmark deltas. Output: plain-English diagnostic narrative for the automated report. |
| **5 — Agents** | **AR Collections Agent** (Zoho Books → WhatsApp/email at 3/10/30 days overdue). **Smart Reorder Agent** (inventory CSV → days-remaining < lead time + 14-day safety buffer → draft PO → WhatsApp approval). Built in Make.com (primary) / n8n self-hosted (secondary). Both require a **human approval step** before any external action. |
| **6 — Client products** | **Diagnostic questionnaire** (30 questions, 5 sections, React/Streamlit → Green/Amber/Red tier, 3 simulation profiles). **Digital Debt Calculator** (8-field public estimator → estimated annual ₹ leakage). Both are public-facing and drive inbound enquiries. |

---

## 3. Approved Tech Stack

| Category | Tool / Library | Notes |
|---|---|---|
| Language | Python 3.11+ | |
| Tally integration | TallyPy + XML export parsing | ODBC connector as backup for enterprise Tally |
| Cloud accounting APIs | Zoho Books SDK, QuickBooks API (OAuth 2.0) | |
| Data processing | pandas, openpyxl | No alternatives without sign-off |
| **Dashboard / BI** | **Zoho Analytics (primary), Power BI (secondary)** | NOT Streamlit — see scope boundaries |
| Workflow automation | Make.com (primary), n8n self-hosted (secondary) | Make.com for speed; n8n for cost-sensitive scale |
| **LLM / AI** | **Claude API — `claude-sonnet-4-6`** | Narrative and email drafting ONLY; never ratio calculation |
| Agent orchestration | CrewAI | Reuse 5-agent architecture from prior sentiment tool |
| Forecasting (Phase 2 only) | Meta Prophet, Nixtla StatsForecast | No neural networks until Phase 2 data validates the need |
| WhatsApp | Twilio API (sandbox / dev), WATI (production) | WATI for BSP approval on Indian numbers |
| Internal tools | Streamlit | Speed-first internal tooling (not dashboards) |
| Client-facing web | React | Diagnostic questionnaire + Digital Debt Calculator only |
| Hosting | Render.com / Fly.io (backend), Vercel (frontend) | No Kubernetes until scale justifies it |
| Version control | GitHub (private repos) | All work committed daily — no local-only development |
| Testing | pytest | |

---

## 4. Hard Scope Boundaries

These are enforced rules. Deviations require IT Lead + senior consultant sign-off.

- **No ML/LLM for ratio calculation.** All 40+ ratios are deterministic pandas formulae.
- **No autonomous external actions.** Every agent action (WhatsApp, email, PO) requires a human approval step.
- **No new LLM providers.** Claude API is the only approved provider.
- **No client data in any shared environment.** All client data processing in the client's own environment or a dedicated isolated instance.
- **No client data in commits, logs, or error messages.** No PII in logs.
- **File-based ingestion only (no live ERP) for the first 3 months.** Live API connections come after the first successful client engagement.
- **No custom UI framework.** Streamlit for internal tools; React only for the two public-facing products.
- **No ML models** in the ratio engine. Use pandas, not scikit-learn.
- **DPDP Act compliance.** Data deletion process documented; all API keys in environment variables, never in code; no PII in error messages.

---

## 5. Sprint Plan — July to November 2026

### July — Foundations

| Sprint | Deliverable | Acceptance criteria |
|---|---|---|
| Wk 1–2 | `data_extractor.py` — messy Tally XML → 6 clean CSV tables | FA team lead marks output correct against ground truth. Zero tolerance for missed deduplication (one uncaught Tata Steel variant = fail). Script completes in < 15 minutes. |
| Wk 3–4 | `ratio_engine.py` — 6 clean CSVs → all 40+ ratios as JSON, RAG flag + benchmark delta for each | FA team manually calculates all ratios from same tables. Any discrepancy > 0.5 % = fail. Engine flags anomalies and produces RAG status. Anomaly detection flags all 4 planted leaks. |

### August — Dashboards and Agents

| Sprint | Deliverable | Acceptance criteria |
|---|---|---|
| Wk 5–6 | 4 Zoho Analytics dashboard templates | FA team uses each dashboard for 1 hour. Rebuild until zero unanswerable Phase 1 diagnostic questions remain. |
| Wk 7–8 | AR Collections Agent (Make.com, mock Zoho Books) | 5 test invoices at different overdue stages all trigger correct message at correct time. Zero false positives. Message text approved by senior consultant. |
| Wk 9–10 | Smart Reorder Agent | 5 scenarios (2 genuine stockout, 2 near-miss, 1 false-positive-that-should-NOT-trigger) all behave correctly. |

### September — Diagnostic Products and Readiness Checkpoint

| Sprint | Deliverable | Acceptance criteria |
|---|---|---|
| Wk 11–12 | Diagnostic report generator (Claude API → branded PDF) | Senior consultant reviews generated report as if received from a competitor: looks institutional, narratives accurate, shareable with a promoter. |
| Wk 13 | Diagnostic questionnaire (30 Qs, 5 sections, React/Streamlit) | All 3 simulation profiles route to correct Green/Amber/Red tier. |

#### September 30 Hard Checkpoint — all 7 must be complete before external partner outreach:
1. `data_extractor.py` functional on 3 Tally version exports
2. `ratio_engine.py` validated by FA team
3. All 4 dashboards live on test Zoho Analytics instance
4. AR Collections Agent passing 5-scenario test
5. Smart Reorder Agent passing 5-scenario test
6. Diagnostic report generator producing a client-ready PDF
7. Diagnostic questionnaire live and scoring correctly

### October – November — Hardening and Go-Live

| Sprint | Deliverable | Acceptance criteria |
|---|---|---|
| Oct Wk 1–2 | Digital Debt Calculator (8 fields: revenue band, sector, DSO estimate, inventory value, SLOB %, manual reporting hours/wk, GST compliance rating, AR aging status) | 5 non-technical test users complete in < 3 minutes and find output credible. |
| Oct Wk 3–4 | Edge-case hardening | Tools produce useful partial output (with scope warnings) for: no SKU-level data, < 12 months history, Tally 9, no-structure Excel. No crashes. |
| Nov Wk 1–2 | Security and DPDP review | Security checklist signed off by senior consultant. |
| Nov Wk 3–4 | End-to-end simulation on Simulation C + Go-Live Kit v1 | Someone not on this team deploys full toolkit on a new client in < 4 hours using only the Go-Live Kit documentation. |

---

## 6. Working with the FA Team

### 6.1 IT Responsibilities to the FA Team
- Acknowledge any data quality issue or incorrect ratio output **within 24 hours**; provide fix or explanation **within 48 hours**.
- Before releasing any new version of the ratio engine, send the FA team lead a **change log** explaining what changed — they must re-validate affected outputs.
- Never say a data issue "can't be fixed" without documenting the technical reason and what manual pre-processing is required.
- When building dashboards, **ask the FA team** what questions they are trying to answer — do not assume.

### 6.2 IT Lead — Single Point of Contact
Designate one person as IT Lead. All FA team requests go to the IT Lead. All IT communications to the FA team go through the IT Lead. No individual developer accepts ad-hoc scope changes directly.

### 6.3 Friday Demo Standard
Every Friday: **working code on the fabricated dataset** — not plans, diagrams, or mockups.

1. Show the tool running on the standard fabricated dataset.
2. Show the output is correct by comparison to the FA team's manual calculation.
3. Show at least one failure case the tool handles gracefully (wrong input format, missing field, etc.).
4. If a significant error or scope issue is found, record it as a technical risk and notify the senior consultant before end of Friday.

"It works on my machine" is not a passed demo. It must run on a fresh environment. Build a one-command setup script from Week 2 onward.

---

## 7. Code Standards

### 7.1 Required for Every Component
- **README.md** in every directory: what it does, how to install, how to run, expected output.
- **`requirements.txt` with pinned versions** — no "install latest". Production tools must be reproducible.
- **Input validation**: every script validates its inputs and produces a clear error message if data is in the wrong format.
- **Logging**: every data transformation step must be logged (what was cleaned, what was flagged) — the senior consultant needs to explain to a client why a vendor name was deduplicated.
- **Test cases**: every ratio formula must have a manual test case with known inputs and expected outputs.
- **Data privacy**: no client data in commits, no client data in logs, no PII in error messages.

### 7.2 Repository Structure
```
pip-toolkit/
├── extractor/          # Layer 1: Tally/Zoho/QB connectors
├── engine/             # Layer 2: Normalisation + ratio engine
├── dashboards/         # Layer 3: Zoho Analytics / Power BI templates
├── narrative/          # Layer 4: Claude API integration
├── agents/             # Layer 5: AR agent, Reorder agent
│   ├── ar_collections/
│   └── smart_reorder/
├── products/           # Layer 6: Questionnaire, Debt Calculator
├── datasets/           # Fabricated simulation data (NEVER real client data)
├── tests/              # Test cases for all ratio calculations
└── docs/               # Deployment guides, data dictionaries, runbooks
```

---

## 8. Training Dataset (Week 1 Deliverable)

### 8.1 Specification
| Parameter | Value |
|---|---|
| Company | Prakash Engineering Components Pvt Ltd (fabricated) |
| Type | ₹28 Cr/yr light-engineering B2B auto components manufacturer |
| Period | Apr 2023 – Mar 2026 (36 months, 3 FYs) |
| SKUs | 220 finished goods, 80 raw materials |
| Vendors | 55 (top 5 = 70 % of spend) |
| Customers | 85 (top 10 = 65 % of revenue) |

### 8.2 Planted Data-Quality Issues (in messy Tally XML only — NOT in clean CSV)
1. Vendor "Tata Steel" as 4 name variants
2. Unit price missing on exactly 14 % of purchase entries
3. October 2024 entries incomplete; bank reconciliation not done
4. 3 customers with no GST number
5. 12 SKUs with unit cost = 0

### 8.3 Planted Profit Leaks (in both clean CSV and messy XML)
1. WIP Days = 43 (benchmark 14)
2. Two FG SKUs with negative contribution margin (FG-089: −₹23/unit; FG-156: −₹15/unit)
3. DSO = 78 days for Tier-C customers (benchmark 45 days)
4. One vendor (Rajasthan Alloys, VEN002) overcharging 11 % vs commodity index

### 8.4 Output
- `datasets/clean/` — 10 CSVs, ground-truth with leaks but zero DQ noise
- `datasets/messy/` — Tally XML with all 5 DQ issues injected
- `datasets/_ground_truth.md` — internal validation key (gitignored, never share with FA team)

---

## 9. Unresolved — Needs Additional Documents

The following items are referenced in the agenda but their detail lives in documents
not yet fully read. Do not build these components until the source documents are consulted:

- **Full list of 40+ ratios with formulae and per-ratio benchmarks** → `AI_system.docx`, `Profitability_Acceleration_Program.pptx`
- **True Economic View normalisation logic (4 adjustments)** → `Profitability_Acceleration_Program.pptx`
- **Diagnostic questionnaire 30-question content** → `AI_for_Small_Business_Manual.docx`
- **Industry benchmark database values** → PILIE documents + Paints/IT/L&T/Reliance research

---

## 10. Current status addendum (latest session)

Additions since the sections above were written (all additive; the ratio engine is untouched):

- **`packs/`** — deterministic domain-pack detection (shared universal checks + hotel checks), validated against the hotel answer key.
- **`predictive/dso_risk`** — the sanctioned Phase-2 layer: a validated collection-delay (DSO) model. Separate, READ-ONLY, may use scikit-learn (the only place ML is allowed); exports a ranked CSV; never feeds the deterministic numbers.
- **`hotel_report.py`** — branded hotel diagnostic PDF (deterministic detection output only).
- **Hotel dataset generator** (`Desktop\Data\hotel.py`) — added `payment_date`/`days_to_pay` labels for the predictive model; all planted issues unchanged.
- **LLM provider** — `narrative/llm_provider.py` is now Claude-first, OpenAI opt-in only. This file (`CLAUDE.md`) is authoritative over `AGENTS.md`.

For the full current picture and next steps, see `PIP_Project_Context_Handoff.md`.
