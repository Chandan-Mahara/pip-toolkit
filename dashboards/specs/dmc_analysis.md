# DMC (Direct Material Cost) Analysis Dashboard — Panel Spec

> 12 questions (DMC-01 to DMC-12). 10 panels. 2 slicers.

## Global Slicers

| Slicer | Type | Values |
|---|---|---|
| Fiscal Year | dropdown | FY2023-24, FY2024-25, FY2025-26, All |
| Vendor | dropdown (searchable) | All 55 vendors |

---

## Panels

### P1 — Material Cost % of Revenue (Monthly)
| Field | Value |
|---|---|
| Visual | Combo chart: bars (purchases) + line (material_cost_pct) |
| Feed | `monthly_rev_purchases.csv` |
| X-axis | month |
| Y-axis left | purchases (bar, INR) |
| Y-axis right | material_cost_pct (line, %) |
| **Answers** | **DMC-01** (material cost % trend) |

### P2 — Purchase Spend by RM Category
| Field | Value |
|---|---|
| Visual | Pie / donut chart |
| Feed | `vendor_performance.csv` joined to rm_skus on sku_id → category |
| Note | Requires purchases_clean grouped by sku category |
| Fallback | Treemap of vendor_performance by total_spend |
| **Answers** | **DMC-02** (spend by RM category) |

### P3 — Vendor Price Deviation vs Index
| Field | Value |
|---|---|
| Visual | Horizontal bar chart (sorted by deviation) |
| Feed | `vendor_performance.csv` |
| Y-axis | vendor name |
| X-axis | avg_price_dev_pct |
| Benchmark line | vertical at 5% (threshold) |
| Conditional colour | RED if > 5%, GREEN if ≤ 5% |
| Highlight | VEN002 (Rajasthan Alloys) always labelled |
| **Answers** | **DMC-03** (vendor price deviation), **DMC-04** (VEN002 detail) |

### P4 — VEN002 Overcharge Detail Card
| Field | Value |
|---|---|
| Visual | KPI card |
| Feed | `vendor_performance.csv` filtered to VEN002 |
| Metrics | avg_price_dev_pct, annual_spend, overcharge = annual_spend × dev% |
| **Answers** | **DMC-04** (VEN002 annual overcharge in INR) |

### P5 — Emergency Procurement Trend
| Field | Value |
|---|---|
| Visual | Combo chart: bars (emergency_orders) + line (emergency_pct) |
| Feed | `emergency_monthly.csv` |
| X-axis | month |
| Y-axis left | emergency_orders (bar) |
| Y-axis right | emergency_pct (line, %) |
| Benchmark line | horizontal at 8% |
| **Answers** | **DMC-05** (emergency % and premium), **DMC-10** (monthly trend) |

### P6 — ITC Blocked by Vendor
| Field | Value |
|---|---|
| Visual | Table + KPI card |
| Feed | `itc_blocked_detail.csv` |
| Table columns | party_name, txn_count, annual_itc_blocked, is_gst_non_filer |
| KPI | Total annual blocked ITC (sum) |
| Conditional | Non-filer vendors highlighted RED |
| **Answers** | **DMC-06** (blocked ITC + non-filer vendors) |

### P7 — Top-5 Vendor Concentration
| Field | Value |
|---|---|
| Visual | Pareto bar chart |
| Feed | `vendor_performance.csv` sorted by total_spend desc |
| Bars | vendor name (top 10 + "Others") |
| Line | cumulative spend % |
| Threshold line | horizontal at 70% |
| **Answers** | **DMC-07** (top-5 concentration) |

### P8 — Purchase Price Variance by SKU
| Field | Value |
|---|---|
| Visual | Scatter plot |
| Feed | `vendor_performance.csv` (avg_price_dev_pct by vendor) |
| X-axis | annual_spend |
| Y-axis | avg_price_dev_pct |
| Bubble size | txn_count |
| Quadrant | highlight top-right (high spend + high deviation) |
| **Answers** | **DMC-08** (PPV by SKU/vendor) |

### P9 — DQ-2 Missing Rates Distribution
| Field | Value |
|---|---|
| Visual | Bar chart |
| Feed | Derived from `purchase_register.csv` DQ-2 flags by month/vendor |
| X-axis | month or vendor |
| Y-axis | count of DQ-2 rows |
| Toggle | by month / by vendor |
| **Answers** | **DMC-11** (DQ-2 distribution) |

### P10 — DMC Leakage Summary
| Field | Value |
|---|---|
| Visual | KPI cards (3) + table |
| Feed | `leak_summary.csv` filtered to PL4, PL5, PL6 |
| Cards | PL4 overcharge (INR), PL5 blocked ITC (INR), PL6 emergency premium (INR) |
| Table | leak_id, name, value, rag_flag, annual_impact_inr |
| Total | Sum of PL4 + PL5 + PL6 annual impact |
| **Answers** | **DMC-12** (total procurement leakage) |

---

## Question → Panel Coverage

| Question | Panel(s) | Fully Answered? |
|---|---|---|
| DMC-01 | P1 | YES |
| DMC-02 | P2 | YES |
| DMC-03 | P3 | YES |
| DMC-04 | P3, P4 | YES |
| DMC-05 | P5 | YES |
| DMC-06 | P6 | YES |
| DMC-07 | P7 | YES |
| DMC-08 | P8 | YES |
| DMC-09 | P2, P8 | PARTIAL (spend yes; substitution qualitative) |
| DMC-10 | P5 | YES |
| DMC-11 | P9 | YES |
| DMC-12 | P10 | YES |
