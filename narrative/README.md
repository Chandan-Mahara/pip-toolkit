# Narrative — Diagnostic Report Generator (Layer 4)

Turns an engine `ratios.json` into a branded, client-ready **PDF** profitability
diagnostic report.

```
engine_output/ratios.json ──┐
clickright_output/ratios.json ──┤
                                ▼
                   report_generator.py
                   ├─ extract_facts()     numbers pulled VERBATIM from JSON
                   ├─ template narrative   deterministic, always available
                   ├─ enhance_with_llm()   OpenAI/Claude prose (number-guarded)
                   └─ generate_pdf()       matplotlib PdfPages → real .pdf
                                ▼
                   narrative/output/*.pdf
```

## The number-fidelity guarantee

The single most important property: **the LLM cannot change a number.**

1. Every figure in the report (₹ amounts, ratios, %, benchmark deltas, counts) is
   rendered by `report_generator.py` directly from the JSON. The LLM never supplies
   a number that reaches the page.
2. The LLM only writes *connective prose* (the executive-summary paragraph). Its
   output is passed through `guard_numbers()`, which rejects the text if it contains
   **any** numeric token not traceable to a value in the source JSON. On rejection,
   the deterministic template is used instead.
3. With **no API key**, the report still generates end-to-end from the template.
   The LLM is a quality enhancement, not a dependency.

`tests/test_report_generator.py` asserts every headline figure (revenue, total
leakage, each key-finding ₹ amount, metric value, benchmark) equals the source JSON,
on **both** datasets.

## Report structure (6 sections)

1. **Cover** — company, period, "Profitability Diagnostic", Alquimie branding, Confidential.
2. **Executive summary** — total recoverable leakage (₹ and % of revenue) + headline.
3. **Key findings** — top quantified leaks: what, how much, why, benchmark comparison.
4. **Benchmark charts** — (a) annual leakage by finding (₹ L); (b) actual vs benchmark
   as a *multiple* (unit-agnostic, since leaks mix days/%/₹). Both read JSON only.
5. **Methodology** — the four True Economic View adjustments.
6. **Scope & data-quality caveats** — honest list of what could not be computed
   (TEV gaps, pending benchmarks, ClickRight GST/tier limits, recoverable-vs-gross).

## Provider-agnostic LLM wrapper

`llm_provider.py` resolves the backend from the environment — **keys are read from
env only, never hardcoded; no PII is logged** (provider/model/token-count only).

| Env var | Purpose | Default |
|---|---|---|
| `LLM_PROVIDER` | `auto` \| `openai` \| `claude` \| `none` | `auto` |
| `OPENAI_API_KEY` | enables OpenAI | — |
| `OPENAI_MODEL` | OpenAI model | `gpt-4o` |
| `ANTHROPIC_API_KEY` | enables Claude | — |
| `ANTHROPIC_MODEL` | Claude model | `claude-sonnet-4-6` |

**Auto-detection** prefers OpenAI when `OPENAI_API_KEY` is present, then Claude, then
the deterministic template. The narrative rules (text only, numbers verbatim,
guarded, deterministic fallback) are identical regardless of provider.

> ⚠️ **Compliance note.** `CLAUDE.md` names the Claude API (`claude-sonnet-4-6`) as
> the *only* approved LLM provider. Enabling / defaulting to OpenAI is a deviation
> from that hard scope boundary and requires **IT Lead + senior consultant sign-off**
> before any client engagement. To stay compliant out of the box, set
> `LLM_PROVIDER=claude` (or unset `OPENAI_API_KEY`).

## How to run

```bash
# Fabricated dataset
python -m narrative.report_generator \
    --ratios engine_output/ratios.json \
    --output narrative/output/prakash_diagnostic.pdf

# ClickRight dataset
python -m narrative.report_generator \
    --ratios clickright_output/ratios.json \
    --output narrative/output/clickright_diagnostic.pdf

# Force deterministic template (ignore any API key)
python -m narrative.report_generator --ratios <path> --output <pdf> --no-llm
```

| Flag | Meaning |
|---|---|
| `--ratios` | Path to engine `ratios.json` (required) |
| `--output` | Output `.pdf` path (required) |
| `--company` | Override the company name (else derived from `extractor_dir`) |
| `--period` | Override the review period (else derived from `T1_05`) |
| `--no-llm` | Skip the LLM, use the deterministic template |

## Files

| File | Purpose |
|---|---|
| `report_generator.py` | Facts extraction, narrative, charts, PDF assembly |
| `llm_provider.py` | Provider-agnostic, env-driven LLM wrapper (text only) |
| `output/*.pdf` | Generated reports |

## Tests

```bash
python -m pytest tests/test_report_generator.py -v
```

Covers: revenue / total-leakage / per-finding fidelity vs JSON (both datasets),
registry traceability, template self-guard, source guard (refuses clean ground
truth), number-guard rejects an invented figure, and end-to-end PDF generation
with no API key.
