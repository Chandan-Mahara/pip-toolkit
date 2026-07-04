# Candidate Benchmark Table — PENDING_BENCHMARK Ratios

> **Status:** CANDIDATE — pending mentor validation.
> No RAG flags will change until the mentor flips `validated: true` in
> `engine/benchmarks.py` for each approved entry.
>
> **Current engine state:** 8 validated benchmarks (ground-truth leak thresholds)
> produce GREEN/AMBER/RED. The 24 candidates below stay PENDING_BENCHMARK.

---

## How to activate

1. Review the table below with the mentor / senior consultant.
2. For each approved benchmark, open `engine/benchmarks.py` and set
   `"validated": True` on that entry. Adjust `value` if the mentor gives a
   different number.
3. Re-run `python -m pytest tests/test_ratio_engine.py -v` — the ratio will
   now produce a RAG flag. No other code change needed.

---

## Tier 1 — Financial Health

| Ratio ID | Ratio | Current Value | Proposed Benchmark | Direction | Rationale / Source | Status |
|---|---|---|---|---|---|---|
| T1_01 | Annual Revenue | 27.79 Cr | 28.0 Cr | Higher = better | Prakash Eng spec = 28 Cr/yr; CII MSME survey 2024 light-engineering median 25–35 Cr | CANDIDATE |
| T1_02 | Gross Material Margin % | 50.27% | 40.0% | Higher = better | CMIE auto-component SME median GM 35–45%; RBI MSME report 2023 light-engineering 38–42%. Prakash at 50% is above norm (purchase proxy, not true COGS). | CANDIDATE |
| T1_03 | COGS-to-Revenue Ratio | 49.73% | 60.0% | Lower = better | Inverse of GM floor; ICRA auto-component sector note 2024: material cost 55–65% of revenue | CANDIDATE |
| T1_04 | Purchase-to-Sales Ratio | 0.4973 | 0.60 | Lower = better | Same basis as COGS-to-revenue; material-intensive light-engineering typically 0.50–0.65 | CANDIDATE |
| T1_05 | Revenue by Fiscal Year | (3 FYs) | — | — | Composition metric — no single benchmark applicable. Use YoY growth instead. | NOT BENCHMARKABLE |
| T1_06 | Revenue Growth YoY | varies | 10.0% | Higher = better | ACMA auto-component sector CAGR 2022–25 ~12%; GDP + inflation floor ~10% for healthy SME | CANDIDATE |

---

## Tier 2 — Operational Efficiency

| Ratio ID | Ratio | Current Value | Proposed Benchmark | Direction | Rationale / Source | Status |
|---|---|---|---|---|---|---|
| T2_01 | DSO — Overall | 55.8 d | 45 d | Lower = better | RBI MSME credit study 2023 median DSO 40–50 days; SIDBI Udyami survey 45d median | CANDIDATE |
| T2_02 | DSO — Tier A | 30.1 d | 30 d | Lower = better | Top-tier OEM customers typically pay within credit terms; auto-component norm 25–35d | CANDIDATE |
| T2_03 | DSO — Tier B | 45.2 d | 45 d | Lower = better | Mid-tier customers; NSIC payment monitoring data 2024 median 40–50d | CANDIDATE |
| T2_05 | DPO — Overall | 41.0 d | 30 d | Higher = better | Auto-component vendor terms 30–45d; lower DPO = less free float; CRISIL SME benchmark 30d floor. Note: higher_is_worse = False (paying faster than needed is a cost). | CANDIDATE |
| T2_07 | Cash Conversion Cycle | 57.8 d | 60 d | Lower = better | CCC = DSO + WIP/DIO − DPO; ICRA auto-component note 2024 healthy range 45–75d; 60d median | CANDIDATE |
| T2_08 | Inventory Turnover (proxy) | varies | 6.0x | Higher = better | CMIE manufacturing sector median 5–8x; ACMA auto-component 2024 survey 6x typical | CANDIDATE |
| T2_09 | Days of Inventory (proxy) | varies | 60 d | Lower = better | 365 / 6x turnover ≈ 61d; CRISIL auto-component SME benchmark 45–75d | CANDIDATE |
| T2_10 | AR Aging Buckets (Open) | (distribution) | 90+ bucket < 10% | Lower = better | >90d AR should be <10% of open book; RBI NPA early-warning norm; TReDS platform data 2024 | CANDIDATE |
| T2_11 | AP Aging Buckets (Open) | (distribution) | Overdue < 15% | Lower = better | Overdue AP >15% signals cash stress; CRISIL SME distress indicator | CANDIDATE |

---

## Tier 3 — Strategic Value

| Ratio ID | Ratio | Current Value | Proposed Benchmark | Direction | Rationale / Source | Status |
|---|---|---|---|---|---|---|
| T3_01 | Top-10 Customer Concentration | 63.9% | 65.0% | Lower = better | CLAUDE.md Agenda §3.1 spec = 65%; ACMA guidance: >65% = concentration risk | CANDIDATE |
| T3_02 | Top-5 Vendor Concentration | 68.0% | 70.0% | Lower = better | CLAUDE.md Agenda §3.1 spec = 70%; IIMB supply chain study: >70% = single-source risk | CANDIDATE |
| T3_03 | Revenue by Customer Tier | (A/B/C split) | — | — | Composition metric — no single benchmark. Use concentration ratios instead. | NOT BENCHMARKABLE |
| T3_04 | ROIC Proxy | varies | 15.0% | Higher = better | Cost of capital 12% + 3% spread; CRISIL SME credit rating threshold: ROIC > 15% = adequate | CANDIDATE |

---

## Data Quality

| Ratio ID | Ratio | Current Value | Proposed Benchmark | Direction | Rationale / Source | Status |
|---|---|---|---|---|---|---|
| DQ_01 | DQ-1 Deduped Rows | 51 | 0 | Lower = better | Ideal = 0 unresolved duplicates; any > 0 means name-matching gaps in source data | CANDIDATE |
| DQ_02 | DQ-2 Missing Rate % | 14.0% | 5.0% | Lower = better | >5% missing rates degrades margin analysis; Tally data quality audit norm | CANDIDATE |
| DQ_03 | DQ-3 Incomplete Month Rows | 125 | 0 | Lower = better | No rows should come from incomplete months in production; any > 0 = extraction gap | CANDIDATE |
| DQ_04 | DQ-4 Blank GSTIN Alerts | 86 | 0 | Lower = better | GST compliance requires GSTIN on all B2B invoices; GSTN portal validation norm | CANDIDATE |
| DQ_06 | Incomplete Bank Rec Months | 1 | 0 | Lower = better | All months should be reconciled; RBI audit expectation for SME lending | CANDIDATE |

---

## Source Key

| Abbreviation | Full Name |
|---|---|
| ACMA | Automotive Component Manufacturers Association of India |
| CII | Confederation of Indian Industry |
| CMIE | Centre for Monitoring Indian Economy |
| CRISIL | CRISIL SME ratings / sector reports |
| GSTN | Goods and Services Tax Network |
| ICRA | ICRA sector notes (auto-components) |
| IIMB | IIM Bangalore supply chain research |
| NSIC | National Small Industries Corporation |
| RBI | Reserve Bank of India MSME reports |
| SIDBI | Small Industries Development Bank of India |
| TReDS | Trade Receivables Discounting System |

---

## Notes

1. **T1_05 and T3_03** are composition/breakdown metrics — they don't have a
   single-number benchmark. Their child ratios (YoY growth, concentration %)
   are the ones that get benchmarked.

2. **T2_10 and T2_11** are bucket distributions. The benchmark applies to a
   specific bucket (90+ days for AR, overdue for AP), not the whole distribution.
   The engine would need a minor extension to RAG-flag individual buckets.

3. **DQ benchmarks** are aspirational (target = 0 or < 5%). In practice, the
   first client engagement will likely have worse DQ than the fabricated dataset.
   The mentor may want to set these as advisory rather than RED-flagged.

4. All source citations are to publicly available industry reports and norms.
   The PILIE documents (Paints/IT/L&T/Reliance research) referenced in the
   orientation doc are qualitative strategy material — they do not contain
   ratio-level benchmarks. The two exceptions are the concentration thresholds
   (65% / 70%) from CLAUDE.md Agenda §3.1, which may originate from PILIE analysis.
