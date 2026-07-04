# Dashboard Question → Panel Coverage Matrix

> Zero-gap target: every Phase-A question maps to at least one panel.
> PARTIAL = panel exists but data limits the answer. GAP = no panel possible.

## Working Capital (12 questions)

| Q | Question (short) | Panel | Feed Table | Status |
|---|---|---|---|---|
| WC-01 | CCC trend | WC-P1 | wc_monthly | FULL |
| WC-02 | DSO by month + anomalies | WC-P2 | wc_monthly | FULL |
| WC-03 | DPO by month | WC-P2 | wc_monthly | FULL |
| WC-04 | AR aging buckets | WC-P4 | ar_aging_snapshot | FULL |
| WC-05 | AP aging buckets | WC-P5 | ap_aging_snapshot | FULL |
| WC-06 | DSO by tier | WC-P6 | dso_by_tier | FULL |
| WC-07 | Tier-C DSO vs 45d benchmark | WC-P6 | dso_by_tier | FULL |
| WC-08 | WIP days vs 14d benchmark | WC-P3 | wc_monthly | FULL |
| WC-09 | Total WC employed trend | WC-P8 | wc_monthly (derived) | FULL |
| WC-10 | Top open receivable customers | WC-P7 | ar_aging_snapshot | FULL |
| WC-11 | DIO trend | WC-P9 | ratios.json (annual) | **PARTIAL** — no monthly inventory |
| WC-12 | WC leakage (PL1+PL3) | WC-P10 | leak_summary | FULL |

## DMC Analysis (12 questions)

| Q | Question (short) | Panel | Feed Table | Status |
|---|---|---|---|---|
| DMC-01 | Material cost % trend | DMC-P1 | monthly_rev_purchases | FULL |
| DMC-02 | Spend by RM category | DMC-P2 | vendor_performance + rm_skus | FULL |
| DMC-03 | Vendor price vs index | DMC-P3 | vendor_performance | FULL |
| DMC-04 | VEN002 overcharge detail | DMC-P3, P4 | vendor_performance | FULL |
| DMC-05 | Emergency % + premium | DMC-P5 | emergency_monthly | FULL |
| DMC-06 | Blocked ITC + non-filers | DMC-P6 | itc_blocked_detail | FULL |
| DMC-07 | Top-5 vendor concentration | DMC-P7 | vendor_performance | FULL |
| DMC-08 | Purchase price variance | DMC-P8 | vendor_performance | FULL |
| DMC-09 | Top RM SKUs by spend | DMC-P2, P8 | vendor_performance | **PARTIAL** — substitution is qualitative |
| DMC-10 | Emergency trend monthly | DMC-P5 | emergency_monthly | FULL |
| DMC-11 | DQ-2 missing rate distribution | DMC-P9 | purchase_register (derived) | FULL |
| DMC-12 | DMC leakage (PL4+PL5+PL6) | DMC-P10 | leak_summary | FULL |

## Inventory Intelligence (12 questions)

| Q | Question (short) | Panel | Feed Table | Status |
|---|---|---|---|---|
| INV-01 | Inventory turnover / DIO | INV-P1 | ratios.json (annual) | **PARTIAL** — no monthly inventory |
| INV-02 | WIP days vs 14d benchmark | INV-P2 | scrap_wip_monthly | FULL |
| INV-03 | Scrap rate vs 2.0% standard | INV-P3 | scrap_wip_monthly | FULL |
| INV-04 | Zero-cost SKUs | INV-P4 | sku_profitability | FULL |
| INV-05 | Negative CM SKUs | INV-P5 | sku_profitability | FULL |
| INV-06 | Stock value by category | INV-P6 | sku_profitability | FULL |
| INV-07 | WIP value vs benchmark | INV-P7 | scrap_wip_monthly | FULL |
| INV-08 | Slow-movers (SLOB) | INV-P8 | sku_profitability | **PARTIAL** — velocity proxy |
| INV-09 | Excess scrap trend | INV-P9 | scrap_wip_monthly | FULL |
| INV-10 | Inventory leakage (PL1+PL2+PL7) | INV-P10 | leak_summary | FULL |
| INV-11 | Inventory revaluation gap | INV-P11 | ratios.json TEV-3 | FULL |
| INV-12 | DQ-5 flagged SKUs | INV-P4 | sku_profitability | FULL |

## Customer Value (10 questions)

| Q | Question (short) | Panel | Feed Table | Status |
|---|---|---|---|---|
| CV-01 | Top-10 concentration | CV-P1 | customer_summary | FULL |
| CV-02 | Revenue by tier (abs + %) | CV-P2 | monthly_rev_purchases / customer_summary | FULL |
| CV-03 | DSO by tier vs credit terms | CV-P3 | dso_by_tier | FULL |
| CV-04 | Customer-level margin | CV-P4 | customer_summary | **PARTIAL** — no cost allocation |
| CV-05 | Tier revenue trend (monthly) | CV-P5 | tier_monthly | FULL |
| CV-06 | DQ-4 blank GSTIN by tier | CV-P6 | customer_summary | FULL |
| CV-07 | Avg invoice value by tier | CV-P7 | customer_summary | FULL |
| CV-08 | Customers per tier + rev/customer | CV-P8 | customer_summary | FULL |
| CV-09 | Tier migration across FYs | — | — | **GAP** — static tier, no history |
| CV-10 | Customer leakage (PL3) | CV-P9 | leak_summary | FULL |

---

## Summary

| Dashboard | Total Qs | FULL | PARTIAL | GAP |
|---|---|---|---|---|
| Working Capital | 12 | 11 | 1 (WC-11) | 0 |
| DMC Analysis | 12 | 11 | 1 (DMC-09) | 0 |
| Inventory | 12 | 10 | 2 (INV-01, INV-08) | 0 |
| Customer Value | 10 | 8 | 1 (CV-04) | 1 (CV-09) |
| **Total** | **46** | **40** | **5** | **1** |

**5 PARTIAL answers** are due to missing monthly inventory data (2), qualitative
analysis (1), cost allocation gap (1), and no explicit SLOB flag (1).

**1 GAP** (CV-09 tier migration) requires FY-level tier recalculation — flagged
as future work.

All 7 planted leaks are covered by at least 2 panels each.
All 39 panels map to at least one feed table.
