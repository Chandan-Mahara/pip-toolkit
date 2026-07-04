# Orchestrator — Agentic reasoning over deterministic tools

The orchestrator is the LLM "brain" that sits **on top of** the existing deterministic
engine. It reasons about *what to do next*, sequences the deterministic modules, checks
their outputs, and drafts the narrative. It never computes a business number itself and
never reimplements engine logic.

> Design principle: **agentic reasoning on top of deterministic tools** — not a fully
> autonomous agent. The LLM decides WHAT to investigate and writes the NARRATIVE; all
> figures stay deterministic, source-backed, and auditable.

## Architecture

```
                ┌─────────── DiagnosticOrchestrator (state machine) ───────────┐
                │                                                              │
   CaseContext ─┤  PLAN ─► EXECUTE ─► CRITIQUE ─► SYNTHESIZE ─► HUMAN_GATE ─► ACT ─► DONE
                │   │         │           │            │             │          │     │
                │   │         │ DATA_     │ FAILED     │ guard       │ flags or │     │
                │   │         │ INSUFF.   │ (recon)    │ fallback    │ !approved│     │
                │   ▼         ▼           ▼            ▼             ▼          ▼     ▼
                │ planner   registry   critique    synthesis     (withhold)  registry │
                └────┬─────────┬───────────┬───────────┬──────────────────────┬───────┘
                     │         │           │           │                      │
              llm_provider  deterministic  reconciliation+   report_generator  generate_report
              (path pick)   modules:       plausibility+     (template +       (PDF drafting)
                            run_extraction guard             guard)
                            run_engine
                            load_ratios
```

| Module | Responsibility |
|---|---|
| `contracts.py` | Typed dataclasses + enums for every phase boundary (the contract) |
| `registry.py` | Fixed `TOOL_REGISTRY` — typed wrappers over existing modules |
| `planner.py` | Picks one path from the fixed `DiagnosticPath` enum (LLM optional) |
| `critique.py` | **Safety net**: reconciliation + plausibility + number-fidelity guard |
| `synthesis.py` | Guarded narrative (reuses report generator's template + guard) |
| `orchestrator.py` | The state machine wiring it all together |
| `audit.py` | Append-only decision log (verified-write JSON) |
| `__main__.py` | CLI (`python -m orchestrator`) |

## Reuse (nothing reimplemented)

- **LLM calls** → `narrative/llm_provider.py` (provider-agnostic, env-keyed). No new client.
- **Business logic** → called via the registry: `extractor.data_extractor.run_extraction`,
  `engine.ratio_engine.run_engine`, `narrative.report_generator.load_ratios` /
  `generate_report`. The leak detectors live inside `run_engine`'s output.
- **Number-fidelity guard** → `report_generator.guard_numbers` / `_allowed_number_strings`,
  re-exported as `critique.fidelity_guard` so critique and synthesis share one definition.
- **Verified writes** → `common.safe_io.write_json_verified` for the audit log.

## The planner is constrained

- Returns **only** a `DiagnosticPath` enum value; each maps to a fixed tool sequence in
  `DIAGNOSTIC_PATHS`. It can never invent a tool or action.
- A **deterministic default** is computed from what artefacts exist on disk; this is what
  runs with **no LLM key**.
- With a key, the LLM may override the default **only** by naming another value from the
  same enum. Off-menu replies are discarded; the deterministic default stands.
- **Determinism guarantee:** the computed findings (numbers, leaks, totals) are identical
  regardless of which path the LLM picks — the path changes *what is inspected/emphasised*,
  never a figure.

## The critique step (highest-value part)

1. **Reconciliation (hard → FAILED):** leak total == Σ detected impacts; annual revenue ==
   Σ(revenue-by-FY)/years (GST-net basis); every finding's ₹ traces to the engine JSON.
2. **Plausibility (→ NEEDS_HUMAN_REVIEW, never silent):** total leakage outside [0%, 8%];
   any single leak > 5% of revenue; a metric orders of magnitude off benchmark; non-positive
   revenue. *This is the check that catches the WIP ×12 bug (total jumps to ~10–12%).*
3. **Number-fidelity guard (in synthesis):** any synthesized claim containing a number not
   traceable to the deterministic outputs is rejected and the template narrative is kept.

## Graceful degradation

- Missing inputs → tool returns `DATA_INSUFFICIENT` → orchestrator **stops and asks for
  more data**; it never fabricates.
- Reconciliation broken → `FAILED` → hard stop.
- Plausibility flag → draft is produced but **withheld** at the human gate (not finalised,
  no report drafted) with the flags attached.
- Anything beyond analysis / report drafting (tools with `requires_approval=True`) runs only
  when `ctx.approved` is `True`.

## Usage

```bash
# Deterministic, report-only over an existing ratios.json (no LLM key needed)
python -m orchestrator --case PRAKASH-01 --ratios engine_output/ratios.json --no-llm

# Full path from raw Tally XML, with audit log persisted
python -m orchestrator --case PRAKASH-01 \
    --input-dir datasets/messy --extractor-dir extractor_output \
    --clean-dir datasets/clean --ratios engine_output/ratios.json \
    --report narrative/output/diag.pdf --audit engine_output/audit.json
```

```python
from orchestrator import DiagnosticOrchestrator, CaseContext
result = DiagnosticOrchestrator().run(CaseContext(
    case_id="ACME01", ratios_path="engine_output/ratios.json", use_llm=False))
print(result.status, result.findings)
```

## Sample end-to-end flow

`python -m orchestrator --case PRAKASH-01 --ratios engine_output/ratios.json --no-llm`:

```
[plan]       selected_path=report_only — existing ratios.json present
[execute]    tool=load_ratios:ok — loaded ratios (extractor-derived)
[critique]   verdict=ok — recon 3/3 passed, 0 plausibility flags
[synthesize] exec_source=template — numbers from engine JSON, prose guarded
[human_gate] cleared — report drafting permitted (no external side effects)
[act]        generate_report:ok — diagnostic PDF drafted
CASE PRAKASH-01 → OK (path=report_only, phase=done) · 7 findings
```

A doctored 10%-leakage input instead yields:

```
[critique]   verdict=needs_human_review — total_leakage_out_of_range
[human_gate] withheld — draft withheld for human review; no report drafted
CASE PRAKASH-BAD → NEEDS_HUMAN_REVIEW (phase=human_gate)
  - Total leakage 12.35% of revenue is outside the plausible band.
```

## Why this is safe and defensible

- **No LLM-generated numbers.** Every figure is rendered from the engine JSON; LLM prose is
  number-guarded with a deterministic-template fallback.
- **No autonomous external actions.** The flow stops at a human gate; approval-gated tools
  need `ctx.approved`.
- **Every claim maps to evidence.** Findings carry their engine-JSON ids/values; the guard
  rejects anything else.
- **Reproducible.** Fixed tool registry + fixed paths + deterministic default ⇒ same numbers
  every run, LLM or not.
- **Auditable.** Every decision, tool call, and rationale is logged and persisted as verified
  JSON.
- **Self-defending.** The plausibility net would have caught the WIP ×12 regression before it
  ever reached a client report.

## Tests

`tests/test_orchestrator.py` — happy path end-to-end, missing-data (`DATA_INSUFFICIENT`),
number-fidelity guard, plausibility catch (10% leakage flagged + report withheld),
reconciliation failure, and cross-run determinism.
