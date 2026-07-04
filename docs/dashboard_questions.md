# Dashboard Diagnostic Questions — Phase A

> **Purpose:** Define the specific questions each dashboard must answer.
> Acceptance criteria (agenda Wk 5–6): "FA team uses each dashboard for 1 hour.
> Rebuild until zero unanswerable Phase-1 diagnostic questions remain."
>
> **Sources:** PIP agenda §4.1, orientation §2.B, ratio catalogue, 7 planted
> leaks, 6 DQ issues, extractor output schemas, clean CSV schemas.
>
> **Legend:**
> - **[PLn]** = addresses planted leak n
> - **[DQn]** = addresses data quality issue n
> - **[GAP]** = current data cannot answer this; documented for future

---

## Dashboard 1: Working Capital

Cash cycle health, receivables/payables management, trapped capital.

| # | Question | Data Source | Leak/DQ | Answerable? |
|---|---|---|---|---|
| WC-01 | What is the current Cash Conversion Cycle (CCC) and how has it trended over 36 months? | ar_payments, ap_payments, wip_inventory | — | YES |
| WC-02 | What is the DSO by month, and which months show >20% MoM deterioration? | ar_payments (monthly aggregation) | — | YES |
| WC-03 | What is the DPO by month? Are we paying vendors faster than we need to? | ap_payments (monthly aggregation) | — | YES |
| WC-04 | What are the current AR aging buckets (0–30, 31–60, 61–90, 90+) and how much open AR sits in each? | ar_aging (open only) | — | YES |
| WC-05 | What are the current AP aging buckets and how much open AP sits in each? | ap_aging (open only) | — | YES |
| WC-06 | What is DSO by customer tier (A/B/C)? Which tier is dragging the overall DSO up? | ar_payments + customers | [PL-3] | YES |
| WC-07 | Specifically: Tier-C DSO is 77.9 days vs benchmark 45 — how much excess capital is trapped? | ar_payments + customers + sales | [PL-3] | YES |
| WC-08 | What are the WIP days by month? How far above the 14-day benchmark, and what is the financing cost? | wip_inventory | [PL-1] | YES |
| WC-09 | What is the total working capital employed (open AR + WIP + inventory − open AP) and its trend? | ar_aging, ap_aging, wip_inventory, inventory | — | YES |
| WC-10 | Which individual customers have the highest open receivable balances? | ar_aging (open, by party_name) | — | YES |
| WC-11 | What is the Days of Inventory Outstanding (DIO) trend by month? | purchases, inventory (proxy via turnover) | — | PARTIAL — no monthly closing inventory; proxy only |
| WC-12 | What is the total annual profit leakage from working capital inefficiency (PL-1 + PL-3 combined)? | engine ratios.json (PL1 + PL3 annual_impact) | [PL-1, PL-3] | YES |

---

## Dashboard 2: DMC (Direct Material Cost) Analysis

Material spend efficiency, vendor performance, procurement quality.

| # | Question | Data Source | Leak/DQ | Answerable? |
|---|---|---|---|---|
| DMC-01 | What is material cost as a % of revenue, and how has it trended by month/FY? | sales_register, purchase_register (monthly) | — | YES |
| DMC-02 | What is the purchase spend breakdown by RM category? | purchases + rm_skus (category) | — | YES |
| DMC-03 | For each vendor, what is the price deviation vs the commodity index? Which vendors overcharge? | purchases + rm_skus (commodity_index_price) | [PL-4] | YES |
| DMC-04 | Specifically: VEN002 (Rajasthan Alloys) is +11% vs index — what is the annual overcharge in INR? | purchases + rm_skus | [PL-4] | YES |
| DMC-05 | What % of purchase orders are emergency procurement, and what premium are we paying? | purchases (is_emergency flag) | [PL-6] | YES |
| DMC-06 | How much GST input tax credit (ITC) is blocked, and which vendors are non-filers? | purchase_register (itc_blocked) + vendors (is_gst_non_filer) | [PL-5] | YES |
| DMC-07 | What is the top-5 vendor concentration by spend, and has it changed over time? | purchase_register (monthly by party_name) | — | YES |
| DMC-08 | What is the purchase price variance (PPV) by SKU — actual vs standard cost? | purchases (unit_price) vs rm_skus (benchmark_price) | — | YES |
| DMC-09 | Which raw material SKUs have the highest absolute spend? Are there substitution opportunities? | purchases (by sku_id, amount) | — | YES (spend yes; substitution = [GAP] qualitative) |
| DMC-10 | What is the emergency procurement trend by month? Is it improving or worsening? | purchases (is_emergency, monthly) | [PL-6] | YES |
| DMC-11 | What is the DQ-2 (missing rate) distribution — which vendors/periods have the most missing rates? | purchase_register (dq_flag contains DQ-2, by party_name/month) | [DQ-2] | YES |
| DMC-12 | What is the total annual profit leakage from procurement inefficiency (PL-4 + PL-5 + PL-6)? | engine ratios.json | [PL-4, PL-5, PL-6] | YES |

---

## Dashboard 3: Inventory Intelligence

Stock health, production efficiency, waste/scrap, SKU profitability.

| # | Question | Data Source | Leak/DQ | Answerable? |
|---|---|---|---|---|
| INV-01 | What is the inventory turnover rate and how has DIO trended over 36 months? | purchases, inventory (proxy) | — | PARTIAL — no monthly closing inventory |
| INV-02 | What are the WIP days by month, and how do they compare to the 14-day benchmark? | wip_inventory | [PL-1] | YES |
| INV-03 | What is the monthly scrap/wastage rate vs the 2.0% standard, and what is the excess cost? | scrap_log | [PL-7] | YES |
| INV-04 | Which SKUs have zero standard cost, and what is the potential valuation gap? | inventory (standard_cost == 0) + fg_skus | [DQ-5] | YES |
| INV-05 | Which finished-goods SKUs have negative contribution margin? What is the per-unit loss? | fg_skus (has_negative_cm) | [PL-2] | YES |
| INV-06 | What is the stock value breakdown by inventory category (FG vs RM)? | inventory (category) + fg_skus | — | YES |
| INV-07 | What is the WIP closing value trend vs the benchmark WIP value? | wip_inventory (wip_closing_value vs benchmark_wip_value) | [PL-1] | YES |
| INV-08 | Which SKUs are slow-moving (SLOB)? What % of inventory value do they represent? | sales (qty by sku_id, last 12 months) + inventory | — | PARTIAL — can rank by sales velocity; no explicit SLOB flag |
| INV-09 | What is the excess scrap cost trend by month? Is the 3.11% rate improving? | scrap_log (monthly) | [PL-7] | YES |
| INV-10 | What is the total annual profit leakage from production/inventory (PL-1 + PL-2 + PL-7)? | engine ratios.json | [PL-1, PL-2, PL-7] | YES |
| INV-11 | What is the inventory revaluation gap (standard cost vs replacement cost)? | inventory + purchase_register (latest prices) = TEV-3 | — | YES |
| INV-12 | How many and which SKUs have DQ-5 (zero cost) flags? | inventory (dq_flag) | [DQ-5] | YES |

---

## Dashboard 4: Customer Value

Revenue concentration, tier analysis, customer-level profitability.

| # | Question | Data Source | Leak/DQ | Answerable? |
|---|---|---|---|---|
| CV-01 | What is the top-10 customer revenue concentration, and has it changed over 3 FYs? | sales_register (by party_name, by FY) | — | YES |
| CV-02 | What is the revenue split by customer tier (A/B/C), both absolute and %? | sales + customers (tier) | — | YES |
| CV-03 | What is the DSO by customer tier? Which tier is worst vs credit terms? | ar_payments (by customer_tier) | [PL-3] | YES |
| CV-04 | What is the revenue and gross margin by individual customer (top 20)? | sales_register (base_amount by party_name) + purchase link | — | PARTIAL — margin per customer requires cost allocation, not available at customer level |
| CV-05 | What is the tier revenue trend over 36 months? Is Tier-C shrinking or growing? | sales + customers (monthly by tier) | — | YES |
| CV-06 | Which customers have blank GSTIN (DQ-4)? Are they concentrated in one tier? | sales_register (dq_flag DQ-4) + customers | [DQ-4] | YES |
| CV-07 | What is the average invoice value by tier? Are Tier-C customers worth the DSO risk? | sales_register (base_amount) + customers | [PL-3] | YES |
| CV-08 | How many customers are in each tier, and what is revenue per customer per tier? | customers + sales_register | — | YES |
| CV-09 | Which customers moved between tiers across FYs (if any)? | sales (FY by customer_id) + customers | — | [GAP] — tier is static in customers.csv; no FY-level tier history |
| CV-10 | What is the total annual profit leakage from customer management (PL-3)? | engine ratios.json | [PL-3] | YES |

---

## Coverage Summary

### Planted leaks coverage

| Leak | Dashboard(s) | Questions |
|---|---|---|
| PL-1 WIP Days = 43 | Working Capital, Inventory | WC-08, WC-12, INV-02, INV-07, INV-10 |
| PL-2 Negative CM SKUs | Inventory | INV-05, INV-10 |
| PL-3 Tier-C DSO = 77.9 | Working Capital, Customer Value | WC-06, WC-07, WC-12, CV-03, CV-07, CV-10 |
| PL-4 Vendor Overcharge +11% | DMC Analysis | DMC-03, DMC-04, DMC-12 |
| PL-5 Blocked ITC | DMC Analysis | DMC-06, DMC-12 |
| PL-6 Emergency Procurement 12% | DMC Analysis | DMC-05, DMC-10, DMC-12 |
| PL-7 Excess Scrap 3.11% | Inventory | INV-03, INV-09, INV-10 |

### DQ issue coverage

| DQ Issue | Dashboard(s) | Questions |
|---|---|---|
| DQ-2 Missing Rates 14% | DMC Analysis | DMC-11 |
| DQ-4 Blank GSTIN | Customer Value | CV-06 |
| DQ-5 Zero-Cost SKUs | Inventory | INV-04, INV-12 |

### Data gaps (NOT answerable from current tables)

| Question | Gap | Resolution |
|---|---|---|
| WC-11, INV-01 | No monthly closing inventory values — DIO is an annual proxy only | Future: extract Tally stock summary by month |
| INV-08 | No explicit SLOB flag — can only rank by sales velocity as proxy | Future: define SLOB threshold (e.g. <10% of avg monthly movement) |
| CV-04 | Customer-level margin needs COGS allocation per customer (not available) | Future: BOM-based cost allocation from Tally |
| CV-09 | Customer tier is static — no FY-level tier history | Future: derive tier from annual spend bands per FY |
| DMC-09 | RM substitution opportunities are qualitative | Out of scope for data dashboards |
