# Ratio Catalogue — PIP Engine Layer 2

> **Status:** Phase 1 draft for review before code.
> **Sources read:** `ai_system_extracted.txt`, `pip_agenda_extracted.txt`,
> `orientation_extracted.txt`, `CLAUDE.md`, `datasets/_ground_truth.md`,
> extractor output schemas, clean CSV schemas.
>
> The source documents reference "40+ ratios" and a "3-tier ratio analysis with
> True Economic View" (orientation §2.B, agenda §4.1 Wk 3–4) but **do not
> enumerate every ratio with an explicit formula and benchmark**. This catalogue
> lists every ratio that CAN be derived from the available data and documents,
> flags gaps explicitly, and separates documented benchmarks from missing ones.

---

## 1. True Economic View — 4 Normalisations

Source: `Profitability_Acceleration_Program.pptx` via orientation §2.B:
"True Economic View (normalising EBITDA, owner salary, inventory, exceptionals)."

The 4 adjustments are referenced but **their exact adjustment logic is not
specified in the extracted text**. Below is the standard consulting interpretation
mapped to our data:

| # | Adjustment | Logic | Data Source | Gap? |
|---|---|---|---|---|
| TEV-1 | **EBITDA normalisation** | Remove non-cash charges (depreciation, amortisation) from reported profit to get operating cash earnings. | Not directly available — extractor outputs have no P&L or depreciation data. | **GAP: No P&L / depreciation data in the 6 tables.** |
| TEV-2 | **Owner salary normalisation** | Replace actual owner/promoter compensation with market-rate salary to show true economic cost. | Not available — no payroll/salary data in the 6 tables. | **GAP: No payroll data.** |
| TEV-3 | **Inventory normalisation** | Revalue inventory at current replacement cost (not historical). Adjust COGS for FIFO/weighted-average vs actual method differences. | `inventory.csv` has `standard_cost`; `purchase_register` has current purchase prices per SKU. Can compute replacement cost. | Partially available. |
| TEV-4 | **Exceptionals normalisation** | Strip one-off / non-recurring items (insurance claims, asset sales, legal settlements) from the P&L. | Not available — no P&L line items in the 6 tables. | **GAP: No P&L data.** |

**Verdict:** TEV-1, TEV-2, TEV-4 require P&L data that the extractor does not
produce. TEV-3 can be approximated from purchase prices. The engine will implement
TEV-3 and document the others as requiring additional data sources (Tally P&L
export or manual input).

---

## 2. Ratio Catalogue

### Key to columns

- **Formula**: exact computation in terms of extractor output / clean CSV columns.
- **Input tables**: which of the 6 extractor tables (or supplementary clean CSVs) are needed.
- **Benchmark**: the target/threshold value.
- **Benchmark source**: document and section. "GT" = `_ground_truth.md`.
- **Flags**: (a) formula not fully specified, (b) no documented benchmark,
  (c) needs data the 6 tables don't contain.

---

### 2.1 Working Capital & Cash Cycle Ratios

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R01 | **Days Sales Outstanding (DSO)** — Overall | `ar_aging.days_outstanding.mean()` | ar_aging | — | — | (b) no overall benchmark |
| R02 | **DSO — Tier A** | `ar_aging` joined to `ledger` on party_name → filter Tier A → `.days_outstanding.mean()` | ar_aging, ledger | — | — | (b)(c) tier not in extractor output; available in `clean/customers.csv` |
| R03 | **DSO — Tier B** | Same as R02, filter Tier B | ar_aging, ledger | — | — | (b)(c) same gap |
| R04 | **DSO — Tier C** | Same as R02, filter Tier C | ar_aging, ledger | **45 days** | GT PL-3 | (c) tier needs `clean/customers.csv` |
| R05 | **Days Payable Outstanding (DPO)** | `ap_aging.days_outstanding.mean()` | ap_aging | — | — | (b) |
| R06 | **WIP Days** | `wip_closing_value / (monthly_COGS / 30)` | wip_inventory | **14 days** | GT PL-1 | (c) needs `clean/wip_inventory.csv` |
| R07 | **Cash Conversion Cycle** | `DSO + WIP_Days − DPO` | ar_aging, ap_aging, wip_inventory | — | — | (b) |
| R08 | **AR Aging — Current (0–30 days) %** | `ar_aging[bucket=='0-30'].open_balance.sum() / ar_aging.open_balance.sum()` | ar_aging | — | — | (b) |
| R09 | **AR Aging — 31–60 days %** | Same pattern, bucket 31-60 | ar_aging | — | — | (b) |
| R10 | **AR Aging — 61–90 days %** | Same pattern, bucket 61-90 | ar_aging | — | — | (b) |
| R11 | **AR Aging — 90+ days %** | Same pattern, bucket 90+ | ar_aging | — | — | (b) |
| R12 | **AP Aging — Current %** | Same as R08 but on ap_aging | ap_aging | — | — | (b) |
| R13 | **AP Aging — Overdue %** | `ap_aging[status=='Open' & days>payment_terms].open_balance.sum() / total` | ap_aging | — | — | (b)(c) payment_terms not in extractor output |

### 2.2 Profitability & Margin Ratios

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R14 | **Gross Margin %** | `(total_sales - total_COGS) / total_sales × 100` | sales_register, purchase_register | — | — | (a)(b) COGS ≠ purchases; no cost-of-goods-sold data |
| R15 | **Contribution Margin per SKU** | `fg_skus.list_price − fg_skus.std_cost` | inventory + `clean/fg_skus.csv` | **> 0** (flag negative) | GT PL-2 | (c) needs `clean/fg_skus.csv` for list_price/std_cost |
| R16 | **Negative-CM SKU count** | `count where CM < 0` | clean/fg_skus.csv | **0** | GT PL-2 | (c) |
| R17 | **Revenue per customer tier** | `sales_register` joined to customers → group by tier → sum | sales_register + customers | — | — | (b)(c) tier needs `clean/customers.csv` |
| R18 | **Top-10 customer concentration %** | `top_10_customer_revenue / total_revenue × 100` | sales_register | **< 65%** | Agenda §3.1 (65% spec) | |
| R19 | **Top-5 vendor concentration %** | `top_5_vendor_spend / total_spend × 100` | purchase_register | **< 70%** | Agenda §3.1 (70% spec) | |

### 2.3 Procurement & Vendor Ratios

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R20 | **Vendor price deviation vs commodity index** | `purchases.unit_price / rm_skus.commodity_index_price − 1` per vendor | purchase_register + `clean/rm_skus.csv` | **< 5%** | GT PL-4: flag if > 5% | (c) needs `clean/rm_skus.csv` |
| R21 | **Emergency procurement %** | `purchases[is_emergency].count() / total × 100` | `clean/purchases.csv` | **< 8%** | GT PL-6 | (c) needs `clean/purchases.csv` (is_emergency flag) |
| R22 | **Emergency procurement premium ₹** | `purchases[is_emergency].amount.sum() × 0.08` annualised | clean/purchases.csv | — | GT PL-6 | (b)(c) |
| R23 | **ITC Blocked %** | `purchase_register[itc_blocked].total_amount.sum() / total × 100` | purchase_register | — | — | (b) |
| R24 | **Blocked ITC ₹ (annual)** | `purchase_register[itc_blocked].base_amount.sum() / years × 0.18` | purchase_register | **< ₹2L/yr** | GT PL-5 | |
| R25 | **GST non-filer vendor count** | `vendors[is_gst_non_filer].count()` | clean/vendors.csv | **0** | GT PL-5 | (c) |

### 2.4 Inventory & Production Ratios

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R26 | **WIP Days (monthly)** | `wip_inventory.wip_days` per period | clean/wip_inventory.csv | **14 days** | GT PL-1 | (c) |
| R27 | **WIP Excess Financing Cost ₹** | `(wip_days − 14) / 30 × monthly_COGS × 0.12` annualised | clean/wip_inventory.csv | — | GT PL-1 | (b)(c) |
| R28 | **Scrap Rate % (actual)** | `scrap_log.actual_scrap_pct.mean() × 100` | clean/scrap_log.csv | **< 2.5%** | GT PL-7 (standard = 2.0%) | (c) |
| R29 | **Excess Scrap Value ₹ (annual)** | `scrap_log.excess_scrap_value.sum() / years` | clean/scrap_log.csv | — | GT PL-7 | (b)(c) |
| R30 | **Zero-cost SKU count** | `inventory[standard_cost == 0].count()` | inventory | **0** | GT DQ-5 | |
| R31 | **Inventory Turnover** | `annual_COGS / avg_inventory_value` | purchase_register + inventory | — | — | (a)(b) approximate since true COGS ≠ purchases |
| R32 | **Days of Inventory** | `365 / inventory_turnover` | (derived from R31) | — | — | (a)(b) |

### 2.5 Compliance & Data Quality Ratios

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R33 | **DQ-1 Dedup rate** | `purchase_register.dq_flag.str.contains('DQ-1').sum() / len` | purchase_register | **0** (no unresolved) | — | |
| R34 | **DQ-2 Missing rate %** | `purchase_register.dq_flag.str.contains('DQ-2').sum() / len × 100` | purchase_register | **< 5%** | Spec: ~14% planted | |
| R35 | **DQ-3 Incomplete month flag** | `sales/purchase rows flagged DQ-3` | sales_register, purchase_register | **0** | — | |
| R36 | **DQ-4 Blank GSTIN count** | `sales_register.dq_flag.str.contains('DQ-4').sum()` | sales_register | **0** | GT DQ-4 | |
| R37 | **DQ-5 Zero-cost SKU count** | Same as R30 | inventory | **0** | GT DQ-5 | |
| R38 | **Bank reconciliation completeness** | `bank_reconciliation[~is_complete].count()` | clean/bank_reconciliation.csv | **0** | GT DQ-3 | (c) |

### 2.6 Customer Value & Revenue Ratios

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R39 | **Revenue by FY** | `sales_register.groupby('fiscal_year').total_amount.sum()` | sales_register | — | — | (b) |
| R40 | **Purchase spend by FY** | `purchase_register.groupby('fiscal_year').total_amount.sum()` | purchase_register | — | — | (b) |
| R41 | **Monthly revenue trend** | `sales_register.groupby(month).total_amount.sum()` | sales_register | — | — | (b) |
| R42 | **Monthly purchase trend** | `purchase_register.groupby(month).total_amount.sum()` | purchase_register | — | — | (b) |

### 2.7 Anomaly Detection (>20% MoM change)

| # | Ratio | Formula | Input Tables | Benchmark | Source | Flags |
|---|---|---|---|---|---|---|
| R43 | **Revenue MoM change** | `pct_change()` on monthly revenue → flag if abs > 20% | sales_register | **< 20%** | Agenda §1.1 | |
| R44 | **Purchase MoM change** | `pct_change()` on monthly purchases → flag if abs > 20% | purchase_register | **< 20%** | Agenda §1.1 | |
| R45 | **DSO MoM change** | `pct_change()` on monthly DSO → flag if abs > 20% | ar_aging | **< 20%** | Agenda §1.1 | |

---

## 3. Leak-to-Ratio Mapping

Every planted leak must be caught by at least one ratio:

| Leak | Caught by | Mechanism |
|---|---|---|
| PL-1 WIP Days = 43 | R06, R26, R27 | WIP days > 25 benchmark threshold |
| PL-2 Negative CM (FG-089, FG-156) | R15, R16 | CM < 0 flag |
| PL-3 Tier-C DSO = 78 days | R04 | DSO > 45 day benchmark |
| PL-4 VEN002 +11% overcharge | R20 | Price deviation > 5% |
| PL-5 Blocked ITC (VEN006–009) | R23, R24, R25 | Blocked ITC > ₹2L/yr |
| PL-6 Emergency procurement 12% | R21, R22 | Emergency % > 8% |
| PL-7 Excess scrap 3.1% | R28, R29 | Scrap rate > 2.5% |

---

## 4. Gap Summary

### (a) Formula not fully specified
- **R14 Gross Margin %** — purchases ≠ COGS (no opening/closing stock adjustment). Will use purchases as proxy, clearly labelled.
- **R31/R32 Inventory Turnover / Days of Inventory** — same COGS caveat.
- **TEV-1, TEV-2, TEV-4** — adjustment logic referenced but not detailed in extracts.

### (b) No documented benchmark
- R01 (overall DSO), R02/R03 (Tier A/B DSO), R05 (DPO), R07 (CCC),
  R08–R13 (aging bucket %s), R17 (revenue per tier), R22 (emergency ₹),
  R27 (WIP ₹), R29 (scrap ₹), R31/R32 (inventory turnover),
  R39–R42 (trend lines), plus many trend/composition ratios.
- **Action needed:** The orientation doc says benchmark data comes from PILIE
  research (Paints/IT/L&T/Reliance). These documents are not in the repo.
  The engine will compute the ratios but RAG flags for these will be blank
  until benchmarks are provided.

### (c) Needs data the 6 extractor tables don't contain
- **Customer tier** (R02–R04, R17): available in `clean/customers.csv` but NOT
  in extractor output `ledger.csv`. **Fix:** join on customer name.
- **Contribution margin** (R15–R16): needs `clean/fg_skus.csv` (list_price,
  std_cost). Extractor `inventory.csv` has standard_cost but not list_price.
- **WIP data** (R06, R26, R27): needs `clean/wip_inventory.csv`. Not extracted
  from Tally XML.
- **Scrap data** (R28, R29): needs `clean/scrap_log.csv`. Not extracted from
  Tally XML.
- **Emergency flag** (R21, R22): needs `clean/purchases.csv` (is_emergency).
  Not in extractor output.
- **Commodity index price** (R20): needs `clean/rm_skus.csv`. Not in extractor
  output.
- **Non-filer flag** (R25): needs `clean/vendors.csv` (is_gst_non_filer). Not
  in extractor output.
- **Bank reconciliation** (R38): needs `clean/bank_reconciliation.csv`.

**Proposed solution for Phase 2 code:** The ratio engine will accept BOTH the
6 extractor output tables AND the supplementary clean CSVs as input. Ratios
that need supplementary data will clearly document the dependency. On real
client engagements, these supplementary tables would come from additional
Tally reports or manual client input.

### Missing: The "40+" number
The documents reference "40+ ratios" but the extracted text provides formulae/
logic for only ~15 ratios explicitly. The catalogue above reaches 45 ratios by
including standard financial analysis ratios (aging buckets, trends, DQ metrics)
that are implied by the dashboard requirements and leakage detection layers.
**If the mentor's PPT deck contains an explicit numbered list of ratios, it
was not captured in the text extraction.** Recommend re-reading the original
`Profitability_Acceleration_Program.pptx` slides for any ratio tables.

---

## 5. RAG Flag Logic

For every ratio with a documented benchmark:

| Condition | Flag |
|---|---|
| Value within 10% of benchmark (or better) | **Green** |
| Value 10–25% worse than benchmark | **Amber** |
| Value > 25% worse than benchmark | **Red** |

For ratios without benchmarks: flag = `null` (no RAG assessment possible).

Anomaly detection (R43–R45): any month with > 20% MoM change = **Red**.
