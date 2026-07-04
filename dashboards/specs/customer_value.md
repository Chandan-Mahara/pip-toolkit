# Customer Value Dashboard — Panel Spec

> 10 questions (CV-01 to CV-10). 9 panels. 2 slicers.

## Global Slicers

| Slicer | Type | Values |
|---|---|---|
| Fiscal Year | dropdown | FY2023-24, FY2024-25, FY2025-26, All |
| Customer Tier | multi-select | A, B, C, All |

---

## Panels

### P1 — Top-10 Customer Concentration (Pareto)
| Field | Value |
|---|---|
| Visual | Pareto bar chart (bars + cumulative line) |
| Feed | `customer_summary.csv` sorted by total_revenue desc |
| Bars | party_name (top 10 + "Others") |
| Y-axis left | annual_revenue |
| Y-axis right | cumulative_pct (line) |
| Threshold line | horizontal at 65% |
| **Answers** | **CV-01** (top-10 concentration) |

### P2 — Revenue by Tier (Annual)
| Field | Value |
|---|---|
| Visual | Stacked bar chart |
| Feed | `monthly_rev_purchases.csv` (aggregate by FY) or `customer_summary.csv` grouped by tier |
| X-axis | Fiscal year |
| Stacks | revenue_tier_a, revenue_tier_b, revenue_tier_c |
| Data labels | % share per tier |
| **Answers** | **CV-02** (tier split, absolute + %) |

### P3 — DSO by Tier (Monthly)
| Field | Value |
|---|---|
| Visual | Line chart (3 series) |
| Feed | `dso_by_tier.csv` |
| X-axis | month |
| Y-axis | dso_days |
| Series | Tier A (green), Tier B (amber), Tier C (red) |
| Benchmark line | horizontal at 45 days |
| **Answers** | **CV-03** (DSO by tier vs credit terms) |

### P4 — Customer Revenue Table
| Field | Value |
|---|---|
| Visual | Table (sortable, top 20 default) |
| Feed | `customer_summary.csv` |
| Columns | rank, party_name, tier, annual_revenue, avg_invoice_value, avg_dso, credit_days |
| Conditional | avg_dso RED if > credit_days × 1.5 |
| Drill-down | Click customer → filter all panels |
| **Answers** | **CV-04** (PARTIAL — revenue per customer; margin not available) |

### P5 — Tier Revenue Trend (Monthly)
| Field | Value |
|---|---|
| Visual | Area chart (stacked) |
| Feed | `tier_monthly.csv` |
| X-axis | month |
| Y-axis | revenue |
| Stacks | Tier A, B, C |
| **Answers** | **CV-05** (monthly tier trend, is Tier-C growing/shrinking) |

### P6 — DQ-4 Blank GSTIN Customers
| Field | Value |
|---|---|
| Visual | Table |
| Feed | `customer_summary.csv` filtered to dq4_blank_gstin_count > 0 |
| Columns | party_name, tier, dq4_blank_gstin_count, annual_revenue |
| KPI | Total customers affected, total invoices affected |
| **Answers** | **CV-06** (blank GSTIN customers + tier distribution) |

### P7 — Average Invoice Value by Tier
| Field | Value |
|---|---|
| Visual | Box plot or grouped bar |
| Feed | `customer_summary.csv` |
| Groups | tier |
| Metric | avg_invoice_value |
| Note | Context: "Is Tier-C revenue worth the 77.9-day DSO risk?" |
| **Answers** | **CV-07** (invoice value by tier vs DSO cost) |

### P8 — Tier Composition
| Field | Value |
|---|---|
| Visual | KPI cards (3) + summary table |
| Feed | `customer_summary.csv` grouped by tier |
| Cards per tier | customer count, annual revenue, revenue per customer |
| **Answers** | **CV-08** (customers per tier + revenue per customer) |

### P9 — Customer Leakage Summary
| Field | Value |
|---|---|
| Visual | KPI card + detail |
| Feed | `leak_summary.csv` filtered to PL3 |
| Card | PL3 annual impact (INR) |
| Detail | Tier-C DSO 77.9d vs benchmark 45d, excess capital trapped |
| **Answers** | **CV-10** (PL-3 customer management leakage) |

---

## Question → Panel Coverage

| Question | Panel(s) | Fully Answered? |
|---|---|---|
| CV-01 | P1 | YES |
| CV-02 | P2 | YES |
| CV-03 | P3 | YES |
| CV-04 | P4 | PARTIAL (revenue yes; margin needs cost allocation) |
| CV-05 | P5 | YES |
| CV-06 | P6 | YES |
| CV-07 | P7 | YES |
| CV-08 | P8 | YES |
| CV-09 | — | GAP (tier is static; no FY-level tier history) |
| CV-10 | P9 | YES |
