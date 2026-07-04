# mappings/ — Workbook mapping specs for the general Excel ingestion layer

One YAML (or JSON) file per client workbook FORMAT, telling
`extractor/general_ingest.py` which of that workbook's sheets/columns feed each of
the 6 standard tables (ledger, inventory, ar_aging, ap_aging, sales_register,
purchase_register). Save a spec once per format and reuse it for every refresh of
the same workbook.

## What it does
`ingest_general(xlsx, mapping, output_dir)` applies the spec 100% deterministically
and writes the 6 standard CSVs (verified writes) + `ingest_scope_report.json` listing
everything that could not be mapped. Missing sheets/fields → partial output with
scope warnings, never fabricated values, never a crash.

## How to run
```bash
# Ingest with an approved mapping
python -m extractor.general_ingest --xlsx client_book.xlsx \
    --mapping mappings/clickright.yaml --output-dir general_output

# Draft a mapping with the LLM (reads sheet/header NAMES only — never cell values)
python -m extractor.general_ingest --xlsx client_book.xlsx --propose \
    --out mappings/draft_client.yaml
```

## The human-approval gate (hard rule)
Ingestion runs **only** when the spec contains `approved: true`. LLM-drafted specs
are always written with `approved: false` — a human must review every line, correct
it, and flip the flag. There is no auto-transform on an unapproved AI mapping.

## Spec format
See the docstring at the top of `extractor/general_ingest.py` (full reference) and
`clickright.yaml` (worked example, including mapping-by-raw-column-index for sheets
with misaligned headers). Allowed transform ops: `str`, `number`, `date`,
`month_mid`, `map_values` — nothing else executes.

## Expected output
`<output_dir>/` containing the 6 standard CSVs + `ingest_scope_report.json`.
Validated: `clickright.yaml` reproduces the hardcoded ClickRight adapter's numbers
exactly (revenue ₹75,460,609.56; purchases ₹4,774,544.92) — see
`tests/test_general_ingest.py::TestClickRightReconciliation`.
