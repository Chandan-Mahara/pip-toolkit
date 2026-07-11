# PIP Toolkit — Build Backlog (hand-ready prompts)

Self-contained prompts for the repo-access build LLM. Each is grounded in the actual
repo state and carries its own constraints and a Step-0 "measure before coding" gate.
Execute top to bottom; each is independent. After each build, verify the locked
contracts are byte-identical: **synthetic hotel 8/8 = Rs 3,132,402**, **manufacturing
7 = Rs 8,473,352**, full suite green. `engine/ratio_engine.py` is never touched.

Full project context for a fresh LLM: see `PIP_Project_Context_Handoff.md` and `CLAUDE.md`
(authoritative). Golden rule: **numbers are deterministic pandas; LLM/ML never computes a
business number.** Claude (`claude-sonnet-4-6`) is the only approved LLM, narrative text only.

---

## PRIORITY 1 — Predictive Readiness Report (deterministic, low-risk)

**Why:** On a real/messy workbook the three predictive models sit dormant ("not
available in this run") because a one-off export lacks the labels/history they need.
This feature turns that limitation into a client deliverable: it inventories what data
is present and reports, per model, whether it *could* run and exactly what the client
must start capturing to unlock it. Deterministic; no ML; reinforces the
"detection now, prediction once your data supports it" story.

**Prompt:**

> Add a deterministic module `readiness/` (`python -m readiness --workbook <file> [--out readiness.json]`)
> that reports data readiness for the predictive layer. Deterministic pandas only — no ML, no LLM,
> no business-number computation; it only inspects presence/shape of data.
>
> **Step 0 (report before coding):** inspect and paste the exact sheet/column requirements each
> existing model enforces, by reading `predictive/dso_risk/__main__.py`,
> `predictive/demand_forecast/__main__.py`, `predictive/no_show/__main__.py`. Use THOSE real
> requirements as the source of truth (e.g. dso_risk needs `sales_register` with `payment_date`
> + an invoice date; demand needs a `daily_occupancy` sheet with >=120 daily rows; no_show needs
> a `bookings` sheet with a status column). Do not invent requirements.
>
> **Logic:** load the workbook (reuse the ingestion front-end `ingest.normalize_workbook` when raw
> sheet names don't map, same as `run`). For each of the 3 models emit: `model`, `can_run`
> (bool), `present` (the required sheets/cols found), `missing` (what's absent), and a plain-English
> `to_enable` sentence (e.g. "start recording invoice payment dates"). Also list which detection
> checks fired vs skipped (reuse `packs.run_checks` results — do not recompute numbers, just read
> `detected`/scope-warnings).
>
> **Output:** a JSON (`--out`) plus a printed one-page summary: "Detection: live today (N findings).
> Prediction: X/3 models can run now; to unlock the rest, capture: ...". Keep it deterministic and
> client-safe (no PII, no raw data echoed — only column names and counts).
>
> **Non-negotiables:** additive; `engine/` untouched; synthetic 8/8 and manufacturing 7 unchanged;
> full suite green. Add `tests/test_readiness.py`: (a) on the synthetic hotel workbook all 3 models
> report `can_run=True`; (b) on `tests/fixtures/messy_hotel_books.xlsx` all 3 report `can_run=False`
> with correct `missing` + `to_enable`; (c) a workbook missing everything degrades to a clean report,
> no crash.
>
> **Report back:** the Step-0 requirements you extracted, the messy-book readiness output, and
> confirmation the locked contracts are byte-identical.

---

## PRIORITY 2 — Claude-generated narrative in the hotel diagnostic PDF (Layer 4, spec'd)

**Why:** `hotel_report.py` currently renders *templated* prose (static `RECS` dict + fixed
forward-look text). The Sept-30 checkpoint item 6 calls for "Diagnostic report generator
(Claude API -> branded PDF)". Your Claude provider already exists (`narrative/llm_provider.py`,
`narrative/report_generator.py`) but is not wired into the hotel report. This makes the hotel
diagnostic narrative adaptive to each client's actual leaks — while every number stays
deterministic (packs only).

**Prompt:**

> Wire an optional Claude-generated narrative into `hotel_report.py`. The financial numbers,
> findings, rupee impacts and RAG flags MUST remain deterministic (from `packs.run_checks`) —
> Claude writes prose only, never a number.
>
> **Step 0 (report before coding):** read `narrative/llm_provider.py` and
> `narrative/report_generator.py` and paste (a) the exact provider entry point + function
> signature to reuse, (b) how it authenticates (env var name for the API key), and (c) whether it
> already has a no-key graceful fallback. Reuse that provider — do not add a new LLM dependency or
> a second provider. Claude (`claude-sonnet-4-6`) only.
>
> **Build:** add a narrative section to the hotel PDF. Input to the model = the deterministic
> findings JSON (name, metric, value, annual_impact_inr, rag, evidence) + benchmark deltas.
> Output = a short plain-English executive diagnostic (3-5 sentences) that explains THIS client's
> specific leaks. Insert it into the exec-summary area of the existing branded layout.
>
> **Graceful fallback (required):** if no API key is configured, the report must fall back to the
> current templated exec-summary text and still build a valid PDF — no crash, no hard dependency on
> network/keys. Guard all calls; a provider error is caught and falls back.
>
> **Privacy:** send only the aggregated findings JSON to the API — never raw ledgers, customer
> lists, or PII. API key from an env var only, never in code (DPDP rule).
>
> **Non-negotiables:** additive; every deterministic number in the PDF identical to today;
> `engine/` untouched; synthetic 8/8 and manufacturing 7 unchanged; full suite green (existing
> `hotel_report` / `hotel_run` tests must still pass WITHOUT an API key, via the fallback).
>
> **Report back:** the Step-0 provider details, a sample generated narrative on the synthetic
> hotel data, confirmation the no-key fallback still builds the PDF, and that all locked numbers
> are byte-identical.

---

## NOT on this backlog (and why)

- **Live Zoho Analytics / Power BI dashboards** — needs a real BI account + API credentials;
  it's a productionization step for after the first real engagement, not codeable in isolation.
  Specs already exist in `dashboards/specs/`.
- **Manufacturing messy-ingestion** — manufacturing input is Tally XML, already handled by
  `extractor/`; the messy-Excel ingestion story is hotel-specific. Symmetry for its own sake.
- **More detection checks / per-customer attribution beyond H5** — speculative; add only when a
  real client book shows a leak the current checks miss.
- **Layer 6 products (questionnaire, debt calculator)** — already complete, both tested. Done.

## Optional 5-minute tidy (not a feature)
Silence the 4 pytest deprecation warnings: in `tests/test_hardening.py`, the class-scoped
fixtures are defined as instance methods — convert to `@classmethod` and set attributes on `cls`.
Cosmetic only; no effect on correctness.
