# Edge-Case Hardening — Degraded-Data Contract (Oct Wk 3–4)

> Sprint acceptance (CLAUDE.md §5): *"Tools produce useful partial output (with
> scope warnings) for: no SKU-level data, < 12 months history, Tally 9, no-structure
> Excel. No crashes."*

That criterion is subjective, so this document pins down **exactly what each degraded
scenario must still produce** before the sprint is considered done. Every scenario is
backed by a fixture in `datasets/degraded/` and a test in `tests/test_hardening.py`.

## The contract, in one sentence

For each degraded input a tool either (a) produces its normal output files with a
machine-readable `scope_report.json` listing what is degraded and what remains valid,
or (b) if the input is genuinely unanalysable, exits with **one** clear `BLOCKING`
message — but it never raises an unhandled exception, prints a stack trace, or writes
a corrupt/half-written file.

Severity vocabulary lives in `common/scope.py`: `INFO` < `DEGRADED` < `BLOCKING`.
`DEGRADED` is the normal hardening outcome (partial but trustworthy output).

## Scenario 1 — No SKU-level data

**Input:** Tally export with no `tally_stock_items.xml` (or an empty one); Excel
workbook with no inventory sheet.

**Must still produce**
- All non-inventory tables: `ledger`, `sales_register`, `purchase_register`,
  `ar_aging`, `ap_aging` — fully populated.
- `inventory.csv` written as a **headers-only** file (schema preserved, zero rows) so
  downstream code that reads it by column name does not break.
- Scope warning `SKU_NONE` (DEGRADED), affecting: inventory turnover, days-inventory,
  SLOB %, zero-cost-SKU check, negative-CM leak, WIP-days leak.

**Explicitly out of scope (correctly unavailable):** every inventory/stock ratio and
the Inventory Intelligence dashboard panels. Working-capital, AR/AP, DSO, customer-value
and profitability-by-invoice analysis are **still valid**.

**Minimum viable extractor input:** `tally_ledger_master.xml` + `tally_sales.xml` +
`tally_purchases.xml`. `tally_stock_items.xml` (and receipts/payments) are optional.
If a required file is missing the extractor stops with a single clear `BLOCKING`
message — it does not raise a raw `FileNotFoundError` from deep in a parser.

## Scenario 2 — Less than 12 months of history

**Input:** transactions spanning fewer than 12 distinct calendar months (fixture: 4
months).

**Must still produce**
- All ratios that are point-in-time or ratio-of-totals (DSO, DPO, gross margin,
  current ratio, AR/AP aging) — computed normally.
- Annualised / run-rate ratios (turnover ratios, annualised revenue) — computed **but
  tagged** with `RATIO_INSUFFICIENT` so no one reads a 4-month figure as a yearly one.
- Scope warning `HISTORY_SHORT` (DEGRADED) stating the actual month span.
- MoM anomaly detection: `ANOMALY_SKIPPED` (DEGRADED) when there are fewer than 3
  months — a "> 20 % MoM change" flag is meaningless on one or two data points.

**Explicitly out of scope:** year-on-year trends, seasonality, reliable annualisation.

## Scenario 3 — Tally 9 (legacy) export

**Input:** pre-Prime Tally XML. Realistic differences vs Tally Prime: an `<ENVELOPE>`
wrapper, `<TALLYMESSAGE>` without the Prime namespace, and older tag spellings.

**Must still produce**
- The extractor detects the legacy schema and emits `TALLY_LEGACY` (DEGRADED) rather
  than silently returning empty tables.
- Whatever vouchers/masters *can* be parsed under the legacy schema are extracted; the
  namespace-tolerant readers already handle the common cases.
- If a legacy file yields zero rows for a table, that is surfaced as an affected item
  on the `TALLY_LEGACY` warning, not a crash.

**Explicitly out of scope:** fields Tally 9 never exported (e.g. some GST breakups) —
those follow the same rules as any missing field.

## Scenario 4 — No-structure Excel

**Input:** a workbook that is *not* the expected ClickRight layout — e.g. a single
sheet of free-form rows, missing the named sheets and the row-1 header convention.

**Must still produce**
- No crash on the missing sheets/headers. Each table the adapter cannot build is
  written as a headers-only stub and recorded as `XLS_SHEET_MISSING` (DEGRADED).
- If **no** expected sheet is present at all, one `XLS_NO_STRUCTURE` (DEGRADED, or
  BLOCKING if literally nothing is readable) warning explaining the workbook does not
  match the expected schema and pointing the user at the required layout.
- A `scope_report.json` in the output directory.

**Explicitly out of scope:** guessing the meaning of arbitrary columns. The adapter
reports the mismatch; it does not hallucinate a mapping.

## How "no crash" is proven

`tests/test_hardening.py` runs each fixture end-to-end and asserts:
1. the call returns (no unhandled exception) — or raises only the documented BLOCKING
   `ValueError` with a clear message;
2. the expected output files exist and are readable (headers-only where specified);
3. the expected scope-warning `code` is present in the emitted `ScopeReport`.

## Status — DONE (Oct Wk 3–4)

Fixtures live in `datasets/degraded/` (regenerate with `python datasets/generate_degraded.py`).
Full suite: **205 passed** (185 prior + 20 new hardening tests), zero regressions.

Friday-demo proof (each scenario runs to useful partial output + scope report, no crash):

| Scenario | Tool result | Scope warning |
|---|---|---|
| No SKU data | inventory 0 rows, sales 5094 preserved; engine 21 ratios, stock ratios → `INSUFFICIENT_DATA` | `SKU_NONE`, `INVENTORY_EMPTY` (DEGRADED) |
| < 12 months | 4 months detected; MoM anomalies skipped (0) | `HISTORY_SHORT` (DEGRADED) |
| Tally 9 | legacy schema detected; 5094 sales rows still parsed | `TALLY_LEGACY` (DEGRADED) |
| No-structure Excel | 6 headers-only stubs written, engine-readable | `XLS_NO_STRUCTURE` (DEGRADED) |
| Missing required input (blocking) | single clear `ValueError`; BLOCKING report written | `SOURCE_MISSING` (BLOCKING) |
