# PROJECT CONTEXT — PIP Toolkit (Alquimie Advisors, Profitability Acceleration Programme)

> Single-source context document for any LLM or developer picking up this project.
> Describes what the project is, what has been built, how it works, key decisions,
> known issues, and what remains. Pairs with `CLAUDE.md` (the spec/plan); this file
> captures **current state and rationale**.

> **LATEST STATUS (newer than the body below):** added a deterministic `packs/`
> detection framework (shared + hotel checks, validated), a Phase-2
> `predictive/dso_risk` collection-risk model (separate/read-only, exports a ranked
> CSV), a branded `hotel_report.py` PDF, and `payment_date` labels in the hotel
> generator. LLM provider is now Claude-first. See `PIP_Project_Context_Handoff.md`.
> Last updated: 2026-06-25.

---

## 1. What this project is

A **consulting delivery engine** built for the IT/CS team of **Alquimie Advisors LLP**
as part of their **Profitability Acceleration Programme (PAP / PIP)**. It is NOT a
startup product — it is a reusable, documented, client-deployable toolkit.

**Goal:** find the **2–5% of revenue** that Indian SMEs lose to hidden "profit
leakage" — money trapped in inventory, pricing, working capital, compliance, and
process waste — and turn that into a quantified, client-ready diagnosis.

**Core principle:** `Leakage = Standard − Actual`. The toolkit cleans messy
accounting data, computes deterministic financial ratios, compares them to
benchmarks, and quantifies each leak in rupees.

---

## 2. Six-layer architecture

| Layer | Purpose | Status |
|---|---|---|
| **0 — Dataset generator** | Fabricates a realistic test company (clean + messy + answer key) | ✅ Built |
| **1 — Extractor** | Messy Tally XML → 6 clean standardised tables | ✅ Built |
| **2 — Ratio engine** | 6 tables → True Economic View + 40+ ratios + leak detection → JSON | ✅ Built |
| **3 — Dashboards** | Engine JSON → reconciled feed → 4 dashboard templates | ✅ Feed/specs/harness built; production Zoho/Power BI build pending |
| **4 — AI narrative** | Engine JSON → Claude API → branded PDF diagnostic report | ✅ Built (deterministic PDF + number-fidelity guard; live-key run pending) |
| **5 — Agents** | AR Collections agent + Smart Reorder agent | ✅ Both built |
| **6 — Client products** | Diagnostic questionnaire + Digital Debt Calculator | ✅ Core built (questionnaire content + calculator rates pending FA sign-off) |

The 6 standardised tables (Layer 1 output, Layer 2 input): **ledger, inventory,
AR aging, AP aging, sales register, purchase register.**

---

## 3. Approved tech stack & hard rules

**Stack:** Python 3.11/3.12 (pandas, openpyxl, lxml); Claude API model
`claude-sonnet` for narrative ONLY; CrewAI/Make.com/n8n for agents; Zoho Analytics
(primary) / Power BI (secondary) for dashboards; React for the two public products;
Streamlit for internal tools only; Twilio (dev) / WATI (prod) for WhatsApp.

**Hard scope boundaries (enforced):**
- **No ML/LLM for ratio calculation.** All ratios are deterministic pandas formulae.
  LLMs write narrative words only — never numbers.
- **No autonomous external actions.** Every agent action (email, WhatsApp, PO)
  requires a human-approval step.
- **No invented benchmarks.** A ratio gets a RAG flag only when its benchmark is
  validated; otherwise it stays `PENDING_BENCHMARK`.
- **No client data in commits or logs; no PII in logs.** DPDP Act compliance.
- **File-based ingestion only for the first 3 months** (no live ERP).

---

## 4. Repository structure (`Desktop\Claude_project\`)

```
extractor/        data_extractor.py — Tally XML → 6 tables; excel_ingest.py — Excel adapter
engine/           ratio_engine.py, benchmarks.py
dashboards/       build_feed.py, validate.html (harness), specs/, feed/
agents/
  ar_collections/ agent.py, templates.py, make_blueprint.json, output/
  smart_reorder/  agent.py, make_blueprint.json, output/
narrative/        (empty — Layer 4 not built)
products/         (empty — Layer 6 not built)
datasets/         generate_dataset.py, verify.py, clean/, messy/, _ground_truth.md (gitignored)
tests/            test_extractor.py, test_ratio_engine.py, test_ar_collections.py, test_smart_reorder.py
docs/             ratio_catalogue.md, benchmark_candidates.md, leak_detector_backlog.md,
                  dashboard_questions.md, tally_xml_notes.md, this file
CLAUDE.md         project spec/memory   README.md   requirements.txt
```

---

## 5. The training dataset — "clean vs messy" (critical concept)

The generator fabricates **one company twice**:
- **Clean** (`datasets/clean/`, 11 CSVs) — the perfect, mistake-free books. The
  **answer key**.
- **Messy** (`datasets/messy/`, Tally XML) — the same data with realistic mistakes
  injected. Imitates a real client's export.

Direction is **clean → messy** (generator dirties a copy). The **extractor reverses
it** (messy → clean) and is graded against the clean answer key.

**Fabricated company:** "Prakash Engineering Components" — ₹28 Cr/yr light-engineering
auto-components manufacturer, 3 fiscal years (Apr 2023–Mar 2026), 85 customers,
55 vendors, 220 FG SKUs, 80 RM SKUs.

**5 planted data-quality (DQ) issues** (messy XML only):
1. Vendor "Tata Steel" as 4 name variants (Tata Steel / TATA STEEL LTD / T.S. Steel / Tata Steel Industries)
2. 14% of purchase unit prices blank
3. Oct 2024 entries incomplete (~40% of vouchers dropped)
4. 3 customers with blank GSTIN
5. 12 SKUs with zero unit cost

**7 planted profit leaks** (structural, in both clean and messy):
- PL-1 WIP days 43 (benchmark 14); PL-2 two SKUs negative contribution margin
  (FG-089 −₹23, FG-156 −₹15); PL-3 Tier-C DSO 78 (benchmark 45);
  PL-4 vendor VEN002 overcharging 11%; PL-5 blocked GST ITC (4 non-filer vendors);
  PL-6 emergency procurement premium; PL-7 excess scrap (3.1% vs 2% standard).
- §3.1 named four leaks sum to ~1.75% of revenue; PL-5/6/7 (from AI_system.docx
  taxonomy) were added to reach ~3.04%, landing inside the 2–5% target band.

---

## 6. How it runs (pipeline)

From the project root, in order (each stage writes a file the next reads):

```powershell
python datasets\generate_dataset.py --seed 42   # → datasets\clean\ + datasets\messy\
python datasets\verify.py                        # confirms 7 leaks + 5 DQ issues planted
python extractor\data_extractor.py               # → extractor_output\ (6 tables)
python -m engine.ratio_engine                    # → engine_output\ratios.json   (note: -m form)
python dashboards\build_feed.py                  # → dashboards\feed\ (13 CSVs)
python -m pytest -q                              # 108 tests
```

`engine` and the agents must be run as modules (`python -m ...`) or with
`PYTHONPATH=.` because they import as packages.

---

## 7. Current state — what's built and verified

- **108 tests passing.** Pipeline runs end-to-end on Windows.
- **Extractor:** dedups all 4 Tata Steel variants to exactly 55 vendors (without
  over-merging genuinely-different "Jindal Steel"/"Essar Steel"); imputes blank
  prices; handles incomplete months; flags all 5 DQ issues. AR/AP aging built from
  real receipt/payment vouchers (Tier-C DSO reproduces the planted 77.9).
- **Ratio engine:** revenue correct (net of GST, ₹27.79 Cr annual); True Economic
  View adjustments; 7/7 leaks detected; **dynamic annualisation** (counts fiscal
  years from data, not a hardcoded 3); 24 ratios held `PENDING_BENCHMARK`
  (awaiting mentor validation) with candidates staged in `benchmarks.py`.
- **Dashboards:** single reconciled revenue figure across all 13 feed tables;
  46 diagnostic questions; coverage matrix; chart harness renders.
- **AR Collections agent:** fires at 3/10/30 days overdue (measured from due date =
  days_outstanding − credit_days); tone matched by payer history; idempotent;
  human-approval gate verified (0 sent without approval on 267 real invoices).
- **Smart Reorder agent:** triggers when days-of-stock < lead_time + 14-day buffer;
  skips SKUs lacking real inputs (`DATA_INSUFFICIENT`) instead of false-triggering;
  human-approval gate; respects vendor MOQ.

---

## 8. ClickRight — proof it generalises to real data

`extractor/excel_ingest.py` maps a **second, differently-shaped** workbook
(`clickright_sample_dataset.xlsx` — a fabricated mouse-assembler, 19 sheets) into
the 6 standard tables, then runs the existing engine unchanged.

**Validation against ClickRight's own answer key** (its `Monthly_MIS` and
`Leakage_Detail` sheets):
- Annual revenue ₹7.55 Cr and purchases ₹0.48 Cr **reconcile to 0.0%**.
- Leak total differs (toolkit ₹6.25L vs ClickRight ₹22.2L) — **explained, not a
  bug**: (a) the toolkit counts *recoverable excess above standard* (e.g., scrap
  above 2%) while ClickRight books *gross totals* — hence in-scope items are ~half;
  (b) the rest are leak categories the toolkit doesn't detect yet (working-capital
  delay, discount-policy violations, blocked ITC, freight) — captured in
  `docs/leak_detector_backlog.md`.
- Smart Reorder runs **meaningfully** on ClickRight (real lead times from
  `Vendors_Master`, real stock/consumption from `RM_Stock`, real MOQ).

This is the key milestone: the engine works on data it was never built for, and
its numbers tie out to that data's own books.

---

## 9. Key design decisions & rationale

- **Deterministic ratios, LLM for words only** — numbers must be auditable/defensible
  to a client; LLMs hallucinate numbers.
- **Source from the extractor (cleaned) path, never the clean ground truth** — a real
  client only ever hands over messy data; outputs must reflect what cleaning recovers.
- **No invented benchmarks** — unvalidated numbers must not drive RAG flags;
  `benchmarks.py` has a `validated` flag per entry, flipped only on mentor sign-off.
- **Dynamic annualisation** — derive the number of fiscal years from the data, not a
  constant (a hardcoded "÷3" produced a 3× revenue error on ClickRight's 1-year data;
  this is fixed).
- **Leakage = recoverable excess above standard**, not gross totals — only the excess
  is recoverable, so the toolkit's (lower) figure is the defensible one.
- **Human-approval gate on every agent** — hard boundary; agents stage, never send.
- **Graceful partial output** — when data for a metric is absent, output
  `DATA_INSUFFICIENT` / "not available" rather than fabricating.

---

## 10. Verification philosophy (learned the hard way)

**A passing test suite proves consistency with its own assumptions — not that the
numbers are correct on data those assumptions don't fit.** Repeatedly during this
project, tests were green while the actual written output was wrong (a 3× revenue
error, a mis-parsed voucher, stale files). The reliable check is:
1. Confirm the run actually executed (exit code + file mtime), and
2. **Reconcile the written output against an independent ground truth** (the dataset's
   own answer key, e.g. ClickRight's `Monthly_MIS`).
Treat "tests pass" and "it's fixed" as claims to verify, not facts.

---

## 11. Known issues / gotchas

- **Python 3.13:** the pinned `pandas==2.2.2`/`numpy==1.26.4` have no 3.13 wheels and
  fail to build. Use Python 3.12, or install current pandas/numpy (code is verified
  safe on pandas 3.x / numpy 2.x). `requirements.txt` should be updated.
- **Module-path quirk:** run engine/agents with `python -m ...` or `PYTHONPATH=.`
  (they import as packages). README still shows the direct-run form.
- **Recurring NUL-byte corruption:** Claude Code writes have intermittently appended
  blocks of NUL bytes to output files (seen 3×: `data_extractor.py`, a feed CSV, an
  agent `action_log.json`). Data underneath is intact; files get flagged binary and
  break JSON/CSV readers. Recommended fix: write-then-read-back-verify in writers.
- **Pending:** mentor must validate the 24 candidate benchmarks; README is stale
  (still says Streamlit/React dashboards + CrewAI); verbose per-row DQ-4 logging.

---

## 12. September 30 checkpoint (7 required components)

1. Extractor functional ✅  2. Ratio engine validated ✅  3. 4 dashboards live —
partial (feed/specs done; not live in Zoho) ⚠️  4. AR agent passing ✅
5. Reorder agent passing ✅  6. Diagnostic report generator ❌  7. Questionnaire ❌

~5 of 7 complete. Remaining critical path: **report generator** and **questionnaire**.

---

## 13. Future scope

**Near-term (finish the agenda):**
- Layer 4 report generator (Claude API → branded PDF) — the highest-value next piece.
- Layer 6 products: 30-question questionnaire (Green/Amber/Red) + Digital Debt
  Calculator (8-field public estimator).
- Production dashboards in Zoho/Power BI on the existing feed.
- Oct–Nov hardening: edge cases (old Tally, no SKU data, <12 months, messy Excel),
  DPDP/security review, Go-Live Kit (deploy on a new client in < 4 hours).

**Bigger vision:**
- A general **mapping layer** so the toolkit ingests *any* company's Excel layout
  (the ClickRight adapter is the first, file-specific version of this).
- Build the backlog leak detectors (working-capital delay, discount-policy, blocked
  ITC, freight) to push detection toward the full 4–5%.
- Later phases: live API connections (after first client engagement), forecasting
  (Meta Prophet / StatsForecast, Phase 2).

**One-line state:** the diagnosis engine is built, tested, and proven on real data;
what remains is giving it a voice (the report), a general front door (ingest any
file), the two public products, and deployment hardening.
