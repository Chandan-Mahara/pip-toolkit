# PIP Toolkit Status

Last updated: 2026-07-10

## Latest session - unified `run` entry point

New `run/__main__.py` is ONE domain-agnostic command:
`python -m run --workbook <file-or-dir> [--out-dir runs] [--cockpit]`. It loads the
tables (hotel = a single .xlsx; manufacturing = a CSV table directory via the
engine's read-only loader), calls `packs.detect_domain`, then runs the matching
pipeline - reusing detection (`run_checks`), the predictive models, the PDF
(`hotel_report.build`) and the cockpit (`hotel_cockpit.build_cockpit`) by IMPORT,
with domain-appropriate titles. Per-domain model map: hotel -> dso/demand/no_show;
manufacturing -> none (recorded as a skip). Verified end to end: hotel -> 8/8 +
3 models + PDF + cockpit; manufacturing -> 7 leaks (Rs 8,473,352), models skipped,
PDF + cockpit with model panels 'not available'. Undetectable/garbage input ->
clean exit 1. `hotel_report.build` and `hotel_cockpit.build_cockpit` gained optional,
backward-compatible title/subtitle/domain/tables params; `hotel_run` is untouched
and its tests still pass. Tests: tests/test_run.py (5) green; hotel_run + cockpit +
parity green; broader suite 267 passed / 8 skipped. Engine and check logic untouched.

## Latest session - manufacturing pack parity

The packs framework now generalises to the MANUFACTURING domain: PL1..PL7 are
mirrored as pack checks (`packs/manufacturing/`) that read the SAME tables/columns
the engine reads and reuse the engine's read-only `_rag`/`_compute_years`. A parity
test (`tests/test_manufacturing_parity.py`) runs the validated
`engine.ratio_engine._leak_detection` and `run_checks("manufacturing", tables)` on
the same fabricated dataset and asserts value / annual_impact_inr / detected match
for all 7 leaks - they match EXACTLY (total leakage Rs 8,473,352 both ways;
13 parity tests green). The engine is the source of truth and was not touched.
Registered the domain in `packs/registry.py` (+ a `detect_domain` helper) and
extended `python -m packs --domain manufacturing` to load the manufacturing table
layout (`--extractor-dir`/`--clean-dir` or a directory `--workbook`) and print the
7 leaks. Full suite: 267 passed / 8 skipped in the spot-check subset; engine tests
stay green.

## Latest session - Go-Live Kit

Added a teammate-onboarding kit so the toolkit can be stood up on a new client
in <1h without prior knowledge:
- `go_live/selfcheck.py` - one-command doctor (`python -m go_live.selfcheck`):
  checks the env (python + pandas/numpy/openpyxl/scikit-learn/reportlab), then in
  a temp dir generates the synthetic dataset, runs the full pipeline + cockpit, and
  asserts health (detection 8/8, validation PASS, all 3 models, non-empty PDF +
  cockpit). Prints GREEN/RED and exits 0 only if healthy. No repo-root writes.
- `docs/GO_LIVE.md` - operator runbook (setup, onboard-a-client workflow, outputs,
  scope-warning/SKIP reading, troubleshooting table, <1h checklist).
- `docs/SECURITY_DPDP.md` - engagement-lead sign-off checklist from CLAUDE.md rules.
- `tests/test_selfcheck.py` (6) green - exercises the reusable `assess_run` health
  function on slim synthetic folders (healthy=True; broken inputs=False); no full
  pipeline in the test. `python -m go_live.selfcheck` -> GREEN, exit 0.

## Latest session - hotel_cockpit (one-screen HTML view)

New `hotel_cockpit/` renders a hotel_run output folder into ONE standalone,
offline HTML file (inline CSS, tiny inline SVG chart, no CDN/JS frameworks):
header + KPI strip (leakage Rs, leaks n/n, validation PASS/FAIL, models run),
detection table with RAG chips, DSO collections panel, no-show panel, and an
occupancy actual-vs-forecast SVG line. Every panel is independent - a missing
CSV/section renders as 'not available in this run'; all data is HTML-escaped.
  Run: `python -m hotel_cockpit --run-dir runs_hotel/hotel_<ts> [--out cockpit.html]`
  Also: `python -m hotel_run --workbook <wb> --cockpit` writes cockpit.html into
  the run folder (default off; existing behaviour/tests unchanged).
  Tests: tests/test_hotel_cockpit.py (4) green; hotel_run (3) green; broader
  suite unaffected (248 passed / 8 skipped in the spot-check subset).

## Latest session - root tidy

Moved the two loose, import-free dev scripts from the repo root into a new
`scripts/` package (run as `python -m scripts.run_clickright` /
`python -m scripts.scale_benchmark`); updated their usage lines, the
test_report_generator skip-reason, and this file's reference. `hotel_report.py`
stayed at root (it is imported by `hotel_run`). Package dirs were untouched.
`demand_forecast.csv` added to .gitignore. README repo-layout refreshed.
Note: the sandbox mount blocks unlink, so `git mv` could not finalise the index
here - the files are physically relocated and show as del(root)+new(scripts/);
commit on a normal machine records the rename.

## Latest session - hotel_run edge-case hardening

Proved `python -m hotel_run` degrades gracefully on genuinely messy, real-world-style
data: useful partial output or a clean one-line error, never a stack trace. Additive;
existing suites stay green; engine/ and check logic untouched.

New:
- `tests/messy/make_messy.py` - generates 8 messy variants from a clean workbook, each
  injecting ONE isolable defect (has a `--slim` option that trims the row-heavy,
  model-driving sheets for fast tests; ledger + sales_register stay full).
- `tests/test_hotel_run_messy.py` - stress test (14 cases). Green.

Two minimal defensive guards (both at the ingest/report boundary, not in any check):
1. `_coerce_numeric_cells` - known-numeric columns that arrive as text with noise
   ("Rs 1,200", "1,200.00", "12%") are stripped and coerced to numbers before
   detection, so amounts are not silently fed in as zero. Idempotent on clean data.
2. report stage now SKIPS with a clear reason when detection finds 0 findings, instead
   of trying (and failing) to render an empty PDF.

Everything else was already handled by the pipeline's gate + try/except design (missing
sheet/column -> stage SKIP with reason; a model that raises/sys.exits -> caught as ERROR;
the run always finishes and writes manifest.json).

Variant outcomes (all run to completion + emit manifest, except the corrupt file which
is the single intended hard-fail):

| Variant | Injected defect | Outcome |
|---|---|---|
| V1 | missing sheets (ledger + sales only) | detection ok (2 leaks) + dso ok; demand & no_show SKIP (sheet absent); PDF ok |
| V2 | renamed sheets (Sales / GL) | detection ok (6); dso SKIP (no sales_register); demand + no_show ok; PDF ok |
| V3a | sales_register without `amount` | dso SKIP (missing amount); detection ok (6); demand + no_show ok; PDF ok |
| V3b | sales_register without `payment_date` | dso SKIP (missing payment_date); rest ok |
| V4 | wrong types (text dates, "Rs 1,200" amounts, text numerics) | detection ok (8, amounts parsed via guard - not zeroed); dso ERROR (caught, recorded); demand + no_show ok; PDF ok |
| V5 | dirty rows (blank cells, blank rows, exact duplicates) | detection ok (8); dso ERROR (caught); demand + no_show ok; PDF ok |
| V6 | junk structure (stray title row + unnamed column) | dso SKIP (headers shifted); detection ok (6); demand + no_show ok; PDF ok |
| V7 | empty sheets (headers only) | all models SKIP; detection ok (0 leaks); PDF SKIP (no findings) |
| V8 | corrupt / non-xlsx file | clean one-line error, exit 1, no traceback (HotelRunInputError) |

Guards added: ingest numeric coercion (V4); report skip-on-no-findings (V7). No check
logic or engine code changed.

Verify:
- `pytest tests/test_hotel_run_messy.py` -> 14 passed; `tests/test_hotel_run.py` -> 3 passed.
- Broader suite unaffected: 235 passed / 1 skipped (non-hotel_run subset); packs +
  predictive spot-check 16 passed.

## Earlier this session

- One-command hotel pipeline `hotel_run/` (detection + validation, 3 predictive models
  gated on their sheets, branded PDF, manifest.json) + `tests/test_hotel_run.py`.
- Fixed corrupt git index; predictive/no_show (Phase C) model + test; hotel detection
  6/8 -> 8/8 (added grn_date H3 + discount columns H4 to the generator).

## Verification

- `.\.venv\Scripts\python.exe -B -m pytest tests\test_llm_provider.py -q`
  passed: 3 tests.
- Full suite command requested: `python -B -m pytest -q`.
  In this shell, `python` is not on PATH and `py` reports no installed Python.
- Full suite via the project venv did run with escalation:
  `.\.venv\Scripts\python.exe -B -m pytest -q`.
  Result: 254 passed, 2 skipped, 7 failed. All 7 failures are in
  `tests/test_report_generator.py` for missing
  `clickright_output/ratios.json`. The repo has `scripts/run_clickright.py`, but it
  requires an external `clickright_sample_dataset.xlsx` path that is not present
  in the workspace, so I could not regenerate the fixture from tracked files.

## How to run

```powershell
python -B -m pytest -q
```

If the project virtual environment gives `Access is denied`, use a normal Python
interpreter on PATH or recreate the venv:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -B -m pytest -q
```

## Decisions and assumptions

- `CLAUDE.md` is authoritative for LLM policy.
- All leak and ratio math remains deterministic pandas. `engine/ratio_engine.py`
  has not been changed.
- Existing uncommitted files not touched by this work are user-owned and left as-is.

## Next deliverable

Build the additive `packs/` framework and migrate the hotel leak checks without
touching the manufacturing ratio engine.
