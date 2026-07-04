# Inventory Intelligence Dashboard — Panel Spec

> 12 questions (INV-01 to INV-12). 10 panels. 2 slicers.

## Global Slicers

| Slicer | Type | Values |
|---|---|---|
| Fiscal Year | dropdown | FY2023-24, FY2024-25, FY2025-26, All |
| SKU Category | multi-select | All categories from fg_skus/inventory |

---

## Panels

### P1 — Inventory Turnover / DIO
| Field | Value |
|---|---|
| Visual | KPI card + note |
| Feed | `engine_output/ratios.json` → T2_08, T2_09 |
| Metrics | Inventory turnover (times/yr), DIO (days) |
| Note | "Annual proxy — monthly closing inventory not available" |
| **Answers** | **INV-01** (PARTIAL — annual only) |

### P2 — WIP Days vs Benchmark (Monthly)
| Field | Value |
|---|---|
| Visual | Area chart with benchmark line |
| Feed | `scrap_wip_monthly.csv` |
| X-axis | period |
| Y-axis (area) | wip_days |
| Y-axis (line) | constant 14 (benchmark) |
| Shaded region | Excess above 14 |
| **Answers** | **INV-02** (WIP days by month vs benchmark) |

### P3 — Scrap Rate vs Standard (Monthly)
| Field | Value |
|---|---|
| Visual | Combo chart: area (actual_scrap_pct) + line (standard_scrap_pct) |
| Feed | `scrap_wip_monthly.csv` |
| X-axis | period |
| Y-axis | scrap rate (%) |
| Shaded | excess above standard |
| **Answers** | **INV-03** (scrap rate vs 2.0% standard) |

### P4 — Zero-Cost SKUs Table
| Field | Value |
|---|---|
| Visual | Table |
| Feed | `sku_profitability.csv` filtered to has_zero_unit_cost == True |
| Columns | sku_id, name, category, std_cost (0), list_price, total_qty_sold |
| Highlight | All rows RED (DQ-5) |
| Count KPI | "12 SKUs with zero cost" |
| **Answers** | **INV-04** (zero-cost SKUs), **INV-12** (DQ-5 flagged SKUs) |

### P5 — Negative Contribution Margin SKUs
| Field | Value |
|---|---|
| Visual | Table + KPI |
| Feed | `sku_profitability.csv` filtered to has_negative_cm == True |
| Columns | sku_id, name, list_price, std_cost, contribution_margin, cm_pct, total_qty_sold |
| KPI | Count (2 SKUs), total loss per unit |
| **Answers** | **INV-05** (negative CM SKUs with per-unit loss) |

### P6 — Stock Value by Category
| Field | Value |
|---|---|
| Visual | Treemap or donut |
| Feed | `sku_profitability.csv` |
| Groups | category |
| Size | inventory_value (sum per category) |
| **Answers** | **INV-06** (stock value breakdown by category) |

### P7 — WIP Closing Value vs Benchmark
| Field | Value |
|---|---|
| Visual | Area chart |
| Feed | `scrap_wip_monthly.csv` |
| X-axis | period |
| Y-axis | wip_closing_value (area), benchmark_wip_value (line) |
| **Answers** | **INV-07** (WIP value trend vs benchmark) |

### P8 — Slow-Movers (Low Velocity SKUs)
| Field | Value |
|---|---|
| Visual | Table (sorted asc by monthly_velocity) |
| Feed | `sku_profitability.csv` sorted by monthly_velocity asc |
| Columns | sku_id, name, category, monthly_velocity, inventory_value, total_revenue |
| Top N | Bottom 20 by velocity |
| Note | "Proxy for SLOB — no explicit slow-mover flag in data" |
| **Answers** | **INV-08** (PARTIAL — velocity proxy for SLOB) |

### P9 — Excess Scrap Cost Trend
| Field | Value |
|---|---|
| Visual | Bar chart |
| Feed | `scrap_wip_monthly.csv` |
| X-axis | period |
| Y-axis | excess_scrap_value |
| Colour | RED if actual_scrap_pct > 2.5%, AMBER if > 2.0% |
| **Answers** | **INV-09** (excess scrap trend) |

### P10 — Inventory Leakage Summary
| Field | Value |
|---|---|
| Visual | KPI cards (3) + table |
| Feed | `leak_summary.csv` filtered to PL1, PL2, PL7 |
| Cards | PL1 WIP excess (INR), PL2 negative CM (count), PL7 scrap excess (INR) |
| Table | leak_id, name, value, rag_flag, annual_impact_inr |
| **Answers** | **INV-10** (total inventory/production leakage) |

### P11 — Inventory Revaluation Gap
| Field | Value |
|---|---|
| Visual | KPI card |
| Feed | `engine_output/ratios.json` → tev_3_inventory_revaluation |
| Metrics | standard_total, replacement_total, revaluation delta |
| **Answers** | **INV-11** (standard vs replacement cost gap) |

---

## Question → Panel Coverage

| Question | Panel(s) | Fully Answered? |
|---|---|---|
| INV-01 | P1 | PARTIAL (annual proxy) |
| INV-02 | P2 | YES |
| INV-03 | P3 | YES |
| INV-04 | P4 | YES |
| INV-05 | P5 | YES |
| INV-06 | P6 | YES |
| INV-07 | P7 | YES |
| INV-08 | P8 | PARTIAL (velocity proxy) |
| INV-09 | P9 | YES |
| INV-10 | P10 | YES |
| INV-11 | P11 | YES |
| INV-12 | P4 | YES |
