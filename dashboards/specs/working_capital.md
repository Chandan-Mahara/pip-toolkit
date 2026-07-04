# Working Capital Dashboard — Panel Spec

> 12 questions (WC-01 to WC-12). 10 panels. 2 slicers.

## Global Slicers

| Slicer | Type | Values |
|---|---|---|
| Fiscal Year | dropdown | FY2023-24, FY2024-25, FY2025-26, All |
| Customer Tier | multi-select | A, B, C, All |

---

## Panels

### P1 — CCC Trend Line
| Field | Value |
|---|---|
| Visual | Line chart (3 series) |
| Feed | `wc_monthly.csv` |
| X-axis | month |
| Y-axis | ccc_days, dso_days, dpo_days |
| Benchmark line | horizontal at 60 days (CCC candidate benchmark) |
| Drill-down | Click month → filter all panels to that month |
| **Answers** | **WC-01** (CCC and its trend) |

### P2 — DSO / DPO / WIP Monthly Bars
| Field | Value |
|---|---|
| Visual | Stacked bar chart |
| Feed | `wc_monthly.csv` |
| X-axis | month |
| Y-axis | dso_days (blue), wip_days (orange), −dpo_days (green, inverted) |
| Annotations | Flag months with >20% MoM change (from anomaly detection) |
| **Answers** | **WC-02** (DSO by month + anomalies), **WC-03** (DPO by month) |

### P3 — WIP Days vs Benchmark
| Field | Value |
|---|---|
| Visual | Area chart with benchmark line |
| Feed | `wc_monthly.csv` |
| X-axis | month |
| Y-axis (area) | wip_days |
| Y-axis (line) | wip_benchmark_days (constant 14) |
| Shaded region | Excess above benchmark |
| **Answers** | **WC-08** (WIP days vs 14-day benchmark + financing cost) |

### P4 — AR Aging Buckets
| Field | Value |
|---|---|
| Visual | Stacked bar chart (horizontal) |
| Feed | `ar_aging_snapshot.csv` |
| Bars | aging_bucket (0-30, 31-60, 61-90, 90+) |
| Values | open_balance (sum per bucket) |
| Drill-down | Click bucket → table of customers in that bucket |
| **Answers** | **WC-04** (AR aging buckets) |

### P5 — AP Aging Buckets
| Field | Value |
|---|---|
| Visual | Stacked bar chart (horizontal) |
| Feed | `ap_aging_snapshot.csv` |
| Bars | aging_bucket |
| Values | open_balance (sum per bucket) |
| **Answers** | **WC-05** (AP aging buckets) |

### P6 — DSO by Tier (Monthly)
| Field | Value |
|---|---|
| Visual | Line chart (3 series: A, B, C) |
| Feed | `dso_by_tier.csv` |
| X-axis | month |
| Y-axis | dso_days per tier |
| Benchmark line | horizontal at 45 days (Tier-C benchmark) |
| Conditional colour | Tier-C line RED when > 45 |
| **Answers** | **WC-06** (DSO by tier), **WC-07** (Tier-C excess vs 45d) |

### P7 — Top Open Receivables Table
| Field | Value |
|---|---|
| Visual | Table (sorted desc by open_balance) |
| Feed | `ar_aging_snapshot.csv` aggregated by party_name |
| Columns | party_name, open_balance (sum), invoice_count (sum), worst aging_bucket |
| Top N | 15 customers |
| **Answers** | **WC-10** (highest open receivable balances) |

### P8 — Working Capital Employed (Monthly)
| Field | Value |
|---|---|
| Visual | Area chart |
| Feed | `wc_monthly.csv` (wip_closing_value) + derived AR/AP open totals |
| Formula | WC = open_AR + WIP + inventory − open_AP |
| Note | Monthly inventory not available; show WIP + AR − AP as proxy |
| **Answers** | **WC-09** (total WC employed and trend) |

### P9 — DIO Proxy
| Field | Value |
|---|---|
| Visual | KPI card + note |
| Feed | `engine_output/ratios.json` → T2_09 |
| Value | Days of Inventory (annual proxy) |
| Note | "Monthly DIO not available — annual proxy only" |
| **Answers** | **WC-11** (DIO trend — partial, annual only) |

### P10 — WC Leakage Summary
| Field | Value |
|---|---|
| Visual | KPI cards (2) + table |
| Feed | `leak_summary.csv` filtered to PL1, PL3 |
| Cards | PL1 annual impact (INR), PL3 annual impact (INR) |
| Table | leak_id, name, value, benchmark, annual_impact_inr, rag_flag |
| **Answers** | **WC-12** (total WC leakage = PL1 + PL3) |

---

## Question → Panel Coverage

| Question | Panel(s) | Fully Answered? |
|---|---|---|
| WC-01 | P1 | YES |
| WC-02 | P2 | YES |
| WC-03 | P2 | YES |
| WC-04 | P4 | YES |
| WC-05 | P5 | YES |
| WC-06 | P6 | YES |
| WC-07 | P6 | YES |
| WC-08 | P3 | YES |
| WC-09 | P8 | YES |
| WC-10 | P7 | YES |
| WC-11 | P9 | PARTIAL (annual proxy) |
| WC-12 | P10 | YES |
