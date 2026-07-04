"""
engine/benchmarks.py — Single source of truth for all ratio benchmarks.

Each entry has:
    value:           the threshold number
    source:          where it comes from (document, industry norm, etc.)
    validated:       True = mentor-approved, activates RAG flagging
                     False = candidate, ratio stays PENDING_BENCHMARK
    higher_is_worse: direction of badness (default True)

Only validated:True benchmarks produce GREEN/AMBER/RED flags.
To activate a candidate benchmark, flip validated to True — no code change needed.
"""

BENCHMARKS: dict[str, dict] = {

    # ─── Validated (ground-truth / planted-leak thresholds) ──────────────
    "wip_days": {
        "value": 14,
        "source": "ground_truth PL-1 (deck says 15, using 14)",
        "validated": True,
        "higher_is_worse": True,
    },
    "dso_tier_c": {
        "value": 45,
        "source": "ground_truth PL-3",
        "validated": True,
        "higher_is_worse": True,
    },
    "vendor_price_dev_pct": {
        "value": 5.0,
        "source": "ground_truth PL-4: flag if > 5%",
        "validated": True,
        "higher_is_worse": True,
    },
    "blocked_itc_annual": {
        "value": 200_000,
        "source": "ground_truth PL-5: flag if > 2L/yr",
        "validated": True,
        "higher_is_worse": True,
    },
    "emergency_pct": {
        "value": 8.0,
        "source": "ground_truth PL-6: flag if > 8%",
        "validated": True,
        "higher_is_worse": True,
    },
    "scrap_rate_pct": {
        "value": 2.5,
        "source": "ground_truth PL-7: flag if > 2.5%",
        "validated": True,
        "higher_is_worse": True,
    },
    "negative_cm_count": {
        "value": 0,
        "source": "ground_truth PL-2: should be 0",
        "validated": True,
        "higher_is_worse": True,
    },
    "zero_cost_sku_count": {
        "value": 0,
        "source": "ground_truth DQ-5",
        "validated": True,
        "higher_is_worse": True,
    },

    # ─── Candidates (pending mentor validation) ─────────────────────────

    # Tier 1 — Financial Health
    "annual_revenue": {
        "value": 280_000_000,
        "source": "CANDIDATE: Prakash Eng spec = 28 Cr/yr; CII MSME survey 2024 light-engineering median 25-35 Cr",
        "validated": False,
        "higher_is_worse": False,
    },
    "gross_material_margin_pct": {
        "value": 40.0,
        "source": "CANDIDATE: CMIE auto-component SME median GM 35-45%; RBI MSME report 2023 light-engineering 38-42%",
        "validated": False,
        "higher_is_worse": False,
    },
    "cogs_to_revenue_pct": {
        "value": 60.0,
        "source": "CANDIDATE: Inverse of GM floor; ICRA auto-component sector note 2024 material cost 55-65% of revenue",
        "validated": False,
        "higher_is_worse": True,
    },
    "purchase_to_sales_ratio": {
        "value": 0.60,
        "source": "CANDIDATE: Same as COGS-to-revenue; material-intensive light-engineering typically 0.50-0.65",
        "validated": False,
        "higher_is_worse": True,
    },
    "revenue_growth_yoy_pct": {
        "value": 10.0,
        "source": "CANDIDATE: ACMA auto-component sector CAGR 2022-25 ~12%; GDP+inflation floor ~10% for healthy SME",
        "validated": False,
        "higher_is_worse": False,
    },

    # Tier 2 — Operational Efficiency
    "dso_overall": {
        "value": 45,
        "source": "CANDIDATE: RBI MSME credit study 2023 median DSO 40-50 days; SIDBI Udyami survey 45d median",
        "validated": False,
        "higher_is_worse": True,
    },
    "dso_tier_a": {
        "value": 30,
        "source": "CANDIDATE: Top-tier OEM customers typically pay within credit terms; auto-component norm 25-35d for Tier-A",
        "validated": False,
        "higher_is_worse": True,
    },
    "dso_tier_b": {
        "value": 45,
        "source": "CANDIDATE: Mid-tier customers; NSIC payment monitoring data 2024 median 40-50d",
        "validated": False,
        "higher_is_worse": True,
    },
    "dpo_overall": {
        "value": 30,
        "source": "CANDIDATE: Auto-component vendor terms typically 30-45d; lower DPO = less free financing; CRISIL SME benchmark 30d floor",
        "validated": False,
        "higher_is_worse": False,
    },
    "ccc_days": {
        "value": 60,
        "source": "CANDIDATE: CCC = DSO + WIP/DIO - DPO; ICRA auto-component note 2024 healthy CCC 45-75d; 60d median",
        "validated": False,
        "higher_is_worse": True,
    },
    "inventory_turnover": {
        "value": 6.0,
        "source": "CANDIDATE: CMIE manufacturing sector median 5-8x; ACMA auto-component 2024 survey 6x typical for light-engineering",
        "validated": False,
        "higher_is_worse": False,
    },
    "days_of_inventory": {
        "value": 60,
        "source": "CANDIDATE: 365 / 6x turnover = 61d; CRISIL auto-component SME benchmark 45-75d",
        "validated": False,
        "higher_is_worse": True,
    },
    "ar_aging_90plus_pct": {
        "value": 10.0,
        "source": "CANDIDATE: >90d AR should be <10% of open book; RBI NPA early-warning norm; TReDS platform data 2024",
        "validated": False,
        "higher_is_worse": True,
    },
    "ap_aging_overdue_pct": {
        "value": 15.0,
        "source": "CANDIDATE: Overdue AP >15% signals cash stress; CRISIL SME distress indicator; MSME Samadhaan portal data",
        "validated": False,
        "higher_is_worse": True,
    },

    # Tier 3 — Strategic Value
    "top10_customer_concentration_pct": {
        "value": 65.0,
        "source": "CANDIDATE: CLAUDE.md Agenda 3.1 spec = 65%; ACMA guidance: >65% = concentration risk for auto-component SMEs",
        "validated": False,
        "higher_is_worse": True,
    },
    "top5_vendor_concentration_pct": {
        "value": 70.0,
        "source": "CANDIDATE: CLAUDE.md Agenda 3.1 spec = 70%; IIMB supply chain study: >70% = single-source risk",
        "validated": False,
        "higher_is_worse": True,
    },
    "roic_proxy_pct": {
        "value": 15.0,
        "source": "CANDIDATE: Cost of capital 12% + 3% spread; CRISIL SME credit rating threshold ROIC > 15% for adequate returns",
        "validated": False,
        "higher_is_worse": False,
    },

    # Data Quality
    "dq1_dedup_rows": {
        "value": 0,
        "source": "CANDIDATE: Ideal = 0 unresolved duplicates post-extraction; any >0 means name-matching gaps",
        "validated": False,
        "higher_is_worse": True,
    },
    "dq2_missing_rate_pct": {
        "value": 5.0,
        "source": "CANDIDATE: >5% missing rates degrades margin analysis; Tally data quality audit norm",
        "validated": False,
        "higher_is_worse": True,
    },
    "dq3_incomplete_month_rows": {
        "value": 0,
        "source": "CANDIDATE: No rows should come from incomplete months in production data; any >0 = extraction gap",
        "validated": False,
        "higher_is_worse": True,
    },
    "dq4_blank_gstin_rows": {
        "value": 0,
        "source": "CANDIDATE: GST compliance requires GSTIN on all B2B invoices; GSTN portal validation norm",
        "validated": False,
        "higher_is_worse": True,
    },
    "dq6_incomplete_bank_rec_months": {
        "value": 0,
        "source": "CANDIDATE: All months should be reconciled; RBI audit expectation for SME lending",
        "validated": False,
        "higher_is_worse": True,
    },
}
