"""
engine/ratio_engine.py — Layer 2: Normalisation & Ratio Engine

Input:  6 clean tables from extractor + supplementary clean CSVs
Output: JSON with all ratios, RAG flags, benchmark deltas, anomaly detection

All computations are deterministic pandas formulae — no ML, no LLM.
"""

import json
import logging
import argparse
from pathlib import Path
from datetime import date

import pandas as pd
import numpy as np

from engine.benchmarks import BENCHMARKS
from common.safe_io import write_json_verified
from common.scope import ScopeReport, Code

logger = logging.getLogger("ratio_engine")

COST_OF_CAPITAL = 0.12

# Inventory schema — mirror of the extractor's, so a missing inventory.csv can be
# replaced by a headers-only frame and stock ratios degrade instead of crashing.
INVENTORY_COLUMNS = ["sku_id", "name", "category", "unit", "standard_cost", "dq_flag"]

# Minimum distinct calendar months before annualised ratios and MoM anomaly
# detection are considered reliable.
MIN_MONTHS_FOR_ANNUAL = 12
MIN_MONTHS_FOR_ANOMALY = 3

# Ratio ids whose value is annualised / run-rate and therefore unreliable on a
# short history. Tagged (not dropped) when < 12 months of data are present.
ANNUALISED_RATIO_IDS = {"T2_08", "T2_09"}  # inventory turnover, days-of-inventory


def _compute_years(tables: dict) -> float:
    """Derive the number of fiscal years from actual data — never hardcode."""
    sr = tables.get("sales_register")
    pr = tables.get("purchase_register")
    source = sr if sr is not None and len(sr) else pr
    if source is None or not len(source):
        return 1.0
    n_fy = source["fiscal_year"].nunique()
    if n_fy >= 1:
        return float(n_fy)
    return 1.0


def _compute_months(tables: dict) -> int:
    """Distinct calendar months present in sales (fallback purchases). 0 if none."""
    sr = tables.get("sales_register")
    pr = tables.get("purchase_register")
    source = sr if sr is not None and len(sr) else pr
    if source is None or not len(source) or "date" not in source.columns:
        return 0
    months = pd.to_datetime(source["date"], errors="coerce").dt.to_period("M")
    return int(months.dropna().nunique())


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

# Text/identifier columns that must never load as float: an all-empty column
# round-trips through CSV as float NaN and crashes `.str` accessors and merges.
_TEXT_COLUMNS = ("dq_flag", "gstin", "status", "aging_bucket", "sku_id",
                 "party_name", "party_name_raw", "voucher_number")


def _normalise_text_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Defensive dtype normalisation at the load boundary (no ratio-logic change)."""
    for col in _TEXT_COLUMNS:
        if col in df.columns:
            df[col] = df[col].fillna("").astype(str).replace("nan", "")
    return df


def load_tables(
    extractor_dir: Path,
    clean_dir: Path,
) -> dict[str, pd.DataFrame]:
    tables = {}

    # inventory is OPTIONAL (no SKU-level data is a supported degraded scenario).
    required = ["sales_register", "purchase_register", "ar_aging", "ap_aging", "ledger"]
    for name in required:
        path = extractor_dir / f"{name}.csv"
        if not path.exists():
            raise FileNotFoundError(f"Missing required extractor output: {path}")
        df = pd.read_csv(path, parse_dates=["date"] if name != "ledger" else False)
        tables[name] = _normalise_text_columns(df)

    inv_path = extractor_dir / "inventory.csv"
    if inv_path.exists():
        tables["inventory"] = _normalise_text_columns(pd.read_csv(inv_path))
    else:
        logger.warning("inventory.csv absent — using headers-only inventory "
                       "(no SKU-level data). Stock ratios will be flagged.")
        tables["inventory"] = pd.DataFrame(columns=INVENTORY_COLUMNS)

    for name, fname in [
        ("customers", "customers.csv"),
        ("vendors", "vendors.csv"),
        ("fg_skus", "fg_skus.csv"),
        ("rm_skus", "rm_skus.csv"),
        ("wip_inventory", "wip_inventory.csv"),
        ("scrap_log", "scrap_log.csv"),
        ("purchases_clean", "purchases.csv"),
        ("sales_clean", "sales.csv"),
        ("bank_reconciliation", "bank_reconciliation.csv"),
        ("ar_payments", "ar_payments.csv"),
    ]:
        path = clean_dir / fname
        if path.exists():
            tables[name] = pd.read_csv(path)
        else:
            logger.warning("Supplementary table not found: %s", path)

    return tables


# ---------------------------------------------------------------------------
# True Economic View — 4 normalisations
# ---------------------------------------------------------------------------

def compute_tev(tables: dict) -> dict:
    """True Economic View adjustments.

    TEV-1 EBITDA:       Revenue − Cash Operating Costs (purchases proxy).
                        No depreciation/amort in data → proxy is already EBITDA-like.
    TEV-2 Owner salary: Not available (no payroll data). Reported as gap.
    TEV-3 Inventory:    Revalue inventory at latest purchase prices vs standard cost.
    TEV-4 Exceptionals: Not available (no P&L line items). Reported as gap.
    """
    sales = tables["sales_register"]
    purch = tables["purchase_register"]
    inv = tables["inventory"]

    total_revenue = float(sales["base_amount"].sum())
    total_purchases = float(purch["base_amount"].sum())

    # TEV-1: Gross Profit (not EBITDA — no opex data available)
    gross_profit = total_revenue - total_purchases
    gross_margin = gross_profit / total_revenue * 100 if total_revenue else 0

    # TEV-3: Inventory revaluation
    latest_prices = (
        purch.sort_values("date")
        .groupby("sku_id")["unit_price"]
        .last()
    )
    inv_with_price = inv.merge(
        latest_prices.rename("replacement_cost"),
        on="sku_id", how="left",
    )
    inv_with_price["replacement_cost"] = inv_with_price["replacement_cost"].fillna(
        inv_with_price["standard_cost"]
    )
    inv_at_standard = float(inv_with_price["standard_cost"].sum())
    inv_at_replacement = float(inv_with_price["replacement_cost"].sum())
    inv_revaluation = inv_at_replacement - inv_at_standard

    return {
        "tev_1_gross_profit": {
            "value": round(gross_profit, 2),
            "margin_pct": round(gross_margin, 2),
            "note": ("Gross Profit (Revenue net of GST − Purchases net of GST). "
                     "EBITDA not computable from the 6 tables — requires operating "
                     "expense data (payroll, rent, utilities) not present in the "
                     "current extraction."),
            "data_gap": "TEV EBITDA adjustment requires opex data",
        },
        "tev_2_owner_salary": {
            "value": None,
            "note": "GAP: No payroll data available. Requires manual input.",
        },
        "tev_3_inventory_revaluation": {
            "value": round(inv_revaluation, 2),
            "standard_total": round(inv_at_standard, 2),
            "replacement_total": round(inv_at_replacement, 2),
            "note": "Inventory revalued at latest purchase prices",
        },
        "tev_4_exceptionals": {
            "value": None,
            "note": "GAP: No P&L line-item data. Requires Tally P&L export.",
        },
    }


# ---------------------------------------------------------------------------
# RAG flagging
# ---------------------------------------------------------------------------

def _rag(value: float, benchmark_key: str, higher_is_worse: bool | None = None) -> dict:
    if benchmark_key not in BENCHMARKS:
        return {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}

    bm = BENCHMARKS[benchmark_key]

    if not bm.get("validated", False):
        return {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}

    bench = bm["value"]
    delta = value - bench
    hiw = higher_is_worse if higher_is_worse is not None else bm.get("higher_is_worse", True)

    if bench == 0:
        flag = "GREEN" if value == 0 else "RED"
    elif hiw:
        deviation = delta / bench
        if deviation <= 0.10:
            flag = "GREEN"
        elif deviation <= 0.25:
            flag = "AMBER"
        else:
            flag = "RED"
    else:
        deviation = -delta / bench
        if deviation <= 0.10:
            flag = "GREEN"
        elif deviation <= 0.25:
            flag = "AMBER"
        else:
            flag = "RED"

    return {
        "flag": flag,
        "benchmark": bench,
        "delta": round(delta, 4),
        "source": bm["source"],
    }


# ---------------------------------------------------------------------------
# Tier 1 — Financial Health
# ---------------------------------------------------------------------------

def _tier1_ratios(tables: dict, years: float) -> list[dict]:
    sales = tables["sales_register"]
    purch = tables["purchase_register"]

    total_rev = float(sales["base_amount"].sum())
    total_purch = float(purch["base_amount"].sum())
    annual_rev = total_rev / years
    annual_purch = total_purch / years

    gross_margin_pct = (total_rev - total_purch) / total_rev * 100 if total_rev else 0
    cogs_ratio = total_purch / total_rev * 100 if total_rev else 0
    purchase_to_sales = total_purch / total_rev if total_rev else 0

    # Revenue by FY
    rev_by_fy = sales.groupby("fiscal_year")["base_amount"].sum()
    fy_values = {str(k): round(float(v), 2) for k, v in rev_by_fy.items()}
    fys = sorted(fy_values.keys())
    rev_growth = None
    if len(fys) >= 2:
        prev = fy_values[fys[-2]]
        curr = fy_values[fys[-1]]
        rev_growth = (curr - prev) / prev * 100 if prev else None

    ratios = [
        {
            "id": "T1_01", "name": "Annual Revenue",
            "category": "Tier 1 — Financial Health",
            "value": round(annual_rev, 2), "unit": "INR",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T1_02", "name": "Gross Material Margin % (excludes assembly/labour/overhead)",
            "category": "Tier 1 — Financial Health",
            "value": round(gross_margin_pct, 2), "unit": "%",
            "note": ("(Revenue − Material Purchases) / Revenue, net of GST. "
                     "Material purchases only — does NOT include assembly, "
                     "labour, or overhead costs. Not a full gross margin."),
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T1_03", "name": "COGS-to-Revenue Ratio",
            "category": "Tier 1 — Financial Health",
            "value": round(cogs_ratio, 2), "unit": "%",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T1_04", "name": "Purchase-to-Sales Ratio",
            "category": "Tier 1 — Financial Health",
            "value": round(purchase_to_sales, 4), "unit": "ratio",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T1_05", "name": "Revenue by Fiscal Year",
            "category": "Tier 1 — Financial Health",
            "value": fy_values, "unit": "INR",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T1_06", "name": "Revenue Growth YoY (latest)",
            "category": "Tier 1 — Financial Health",
            "value": round(rev_growth, 2) if rev_growth is not None else None, "unit": "%",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
    ]
    return ratios


# ---------------------------------------------------------------------------
# Tier 2 — Operational Efficiency
# ---------------------------------------------------------------------------

def _tier2_ratios(tables: dict, years: float) -> list[dict]:
    ar = tables["ar_aging"]
    ap = tables["ap_aging"]
    purch = tables["purchase_register"]
    sales = tables["sales_register"]
    inv = tables["inventory"]
    cust = tables.get("customers")
    wip = tables.get("wip_inventory")
    ar_payments = tables.get("ar_payments")

    # DSO: prefer ar_payments (collection-based, has customer_tier)
    if ar_payments is not None and "days_outstanding" in ar_payments.columns:
        dso_overall = float(ar_payments["days_outstanding"].mean())
        dso_by_tier = {}
        if "customer_tier" in ar_payments.columns:
            for tier in ["A", "B", "C"]:
                subset = ar_payments[ar_payments["customer_tier"] == tier]
                if len(subset):
                    dso_by_tier[tier] = float(subset["days_outstanding"].mean())
    else:
        dso_overall = float(ar["days_outstanding"].mean())
        dso_by_tier = {}
        if cust is not None:
            cust_tier_map = dict(zip(cust["name"], cust["tier"]))
            ar_t = ar.copy()
            ar_t["tier"] = ar_t["party_name"].map(cust_tier_map)
            for tier in ["A", "B", "C"]:
                subset = ar_t[ar_t["tier"] == tier]
                if len(subset):
                    dso_by_tier[tier] = float(subset["days_outstanding"].mean())

    # DPO overall
    dpo_overall = float(ap["days_outstanding"].mean())

    # WIP Days
    wip_days_mean = None
    if wip is not None and "wip_days" in wip.columns:
        wip_days_mean = float(wip["wip_days"].mean())

    # Cash Conversion Cycle
    ccc = None
    if wip_days_mean is not None:
        ccc = dso_overall + wip_days_mean - dpo_overall

    # Inventory Turnover (annual purchases / avg inventory value as proxy)
    annual_purch = float(purch["base_amount"].sum()) / years
    avg_inv_value = float(inv["standard_cost"].sum())
    inv_turnover = annual_purch / avg_inv_value if avg_inv_value else 0
    days_of_inventory = 365 / inv_turnover if inv_turnover else 0

    # AR Aging buckets (open invoices only)
    ar_open = ar[ar["status"] == "Open"]
    total_open_ar = float(ar_open["open_balance"].sum())
    ar_buckets = {}
    if total_open_ar > 0:
        for bucket in ar_open["aging_bucket"].unique():
            bucket_sum = float(ar_open[ar_open["aging_bucket"] == bucket]["open_balance"].sum())
            ar_buckets[str(bucket)] = round(bucket_sum / total_open_ar * 100, 2)

    # AP Aging buckets (open invoices only)
    ap_open = ap[ap["status"] == "Open"]
    total_open_ap = float(ap_open["open_balance"].sum())
    ap_buckets = {}
    if total_open_ap > 0:
        for bucket in ap_open["aging_bucket"].unique():
            bucket_sum = float(ap_open[ap_open["aging_bucket"] == bucket]["open_balance"].sum())
            ap_buckets[str(bucket)] = round(bucket_sum / total_open_ap * 100, 2)

    ratios = [
        {
            "id": "T2_01", "name": "DSO — Overall",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(dso_overall, 1), "unit": "days",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_02", "name": "DSO — Tier A",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(dso_by_tier.get("A", 0), 1), "unit": "days",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_03", "name": "DSO — Tier B",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(dso_by_tier.get("B", 0), 1), "unit": "days",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_04", "name": "DSO — Tier C",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(dso_by_tier.get("C", 0), 1), "unit": "days",
            "rag": _rag(dso_by_tier.get("C", 0), "dso_tier_c"),
        },
        {
            "id": "T2_05", "name": "DPO — Overall",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(dpo_overall, 1), "unit": "days",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_06", "name": "WIP Days",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(wip_days_mean, 1) if wip_days_mean is not None else None, "unit": "days",
            "rag": _rag(wip_days_mean, "wip_days") if wip_days_mean is not None else
                   {"flag": "NO_DATA", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_07", "name": "Cash Conversion Cycle",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(ccc, 1) if ccc is not None else None, "unit": "days",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_08", "name": "Inventory Turnover (proxy)",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(inv_turnover, 2), "unit": "times/yr",
            "note": "Annual purchases / inventory standard cost (COGS proxy)",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_09", "name": "Days of Inventory (proxy)",
            "category": "Tier 2 — Operational Efficiency",
            "value": round(days_of_inventory, 1), "unit": "days",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_10", "name": "AR Aging Buckets (Open)",
            "category": "Tier 2 — Operational Efficiency",
            "value": ar_buckets, "unit": "% of open AR",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T2_11", "name": "AP Aging Buckets (Open)",
            "category": "Tier 2 — Operational Efficiency",
            "value": ap_buckets, "unit": "% of open AP",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
    ]
    return ratios


# ---------------------------------------------------------------------------
# Tier 3 — Strategic Value
# ---------------------------------------------------------------------------

def _tier3_ratios(tables: dict, years: float) -> list[dict]:
    sales = tables["sales_register"]
    purch = tables["purchase_register"]
    cust = tables.get("customers")

    # Customer concentration
    cust_rev = sales.groupby("party_name")["base_amount"].sum().sort_values(ascending=False)
    total_rev = float(cust_rev.sum())
    top10_pct = float(cust_rev.head(10).sum()) / total_rev * 100 if total_rev else 0

    # Vendor concentration
    vend_spend = purch.groupby("party_name")["base_amount"].sum().sort_values(ascending=False)
    total_spend = float(vend_spend.sum())
    top5_pct = float(vend_spend.head(5).sum()) / total_spend * 100 if total_spend else 0

    # Revenue by tier
    rev_by_tier = {}
    if cust is not None:
        cust_tier_map = dict(zip(cust["name"], cust["tier"]))
        s = sales.copy()
        s["tier"] = s["party_name"].map(cust_tier_map)
        for tier in ["A", "B", "C"]:
            subset = s[s["tier"] == tier]
            rev_by_tier[tier] = round(float(subset["base_amount"].sum()) / years, 2)

    # ROIC proxy (Gross Profit / total working capital employed)
    gross_profit_annual = (total_rev - total_spend) / years
    # Working capital = AR open + inventory − AP open
    ar_open = float(tables["ar_aging"][tables["ar_aging"]["status"] == "Open"]["open_balance"].sum())
    ap_open = float(tables["ap_aging"][tables["ap_aging"]["status"] == "Open"]["open_balance"].sum())
    inv_value = float(tables["inventory"]["standard_cost"].sum())
    wc = ar_open + inv_value - ap_open
    roic_proxy = (gross_profit_annual / wc * 100) if wc > 0 else None

    ratios = [
        {
            "id": "T3_01", "name": "Top-10 Customer Concentration",
            "category": "Tier 3 — Strategic Value",
            "value": round(top10_pct, 1), "unit": "%",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T3_02", "name": "Top-5 Vendor Concentration",
            "category": "Tier 3 — Strategic Value",
            "value": round(top5_pct, 1), "unit": "%",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T3_03", "name": "Revenue by Customer Tier (annual)",
            "category": "Tier 3 — Strategic Value",
            "value": rev_by_tier, "unit": "INR",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
        {
            "id": "T3_04", "name": "ROIC Proxy",
            "category": "Tier 3 — Strategic Value",
            "value": round(roic_proxy, 2) if roic_proxy else None, "unit": "%",
            "note": "Gross Profit / Working Capital (AR + Inventory − AP)",
            "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None},
        },
    ]
    return ratios


# ---------------------------------------------------------------------------
# Leak Detection — 7 planted leaks
# ---------------------------------------------------------------------------

def _leak_detection(tables: dict, years: float) -> list[dict]:
    leaks = []

    # PL-1: WIP Days
    wip = tables.get("wip_inventory")
    if wip is not None:
        wip_days = float(wip["wip_days"].mean())
        # excess_wip is a BALANCE (tied-up capital), not a monthly flow. Use the
        # average monthly balance and annualise the financing cost ONCE via cost of
        # capital. (Previously summed across all months then /years, which left a
        # spurious ×12 — the same monthly→annual bug fixed in generate_dataset.py.)
        excess_wip = float(wip["excess_wip"].mean())
        financing_cost = excess_wip * COST_OF_CAPITAL
        leaks.append({
            "id": "PL1", "name": "WIP Excess Financing",
            "category": "Leak Detection",
            "value": round(wip_days, 1),
            "metric": "WIP Days (avg)",
            "annual_impact_inr": round(financing_cost, 0),
            "rag": _rag(wip_days, "wip_days"),
            "detected": wip_days > 25,
        })

    # PL-2: Negative Contribution Margin
    fg = tables.get("fg_skus")
    if fg is not None:
        neg_cm = fg[fg["has_negative_cm"] == True].copy()
        neg_count = len(neg_cm)
        # Quantify the loss: CM/unit (negative) × annual units sold for each
        # loss-making SKU. Volumes come from the extractor sales register (real
        # computed data), so the figure reflects actual throughput, not list specs.
        sr = tables.get("sales_register")
        sku_details = []
        cm_loss = 0.0
        for _, row in neg_cm.iterrows():
            cm_per_unit = float(row["list_price"] - row["std_cost"])  # negative
            annual_qty = 0.0
            if sr is not None:
                annual_qty = float(sr[sr["sku_id"] == row["sku_id"]]["qty"].sum()) / years
            loss = cm_per_unit * annual_qty  # negative
            cm_loss += loss
            sku_details.append({
                "sku_id": row["sku_id"],
                "price": float(row["list_price"]),
                "cost": float(row["std_cost"]),
                "cm": round(cm_per_unit, 2),
                "annual_qty": round(annual_qty, 0),
                "annual_cm_loss": round(loss, 0),
            })
        annual_cm_loss = abs(cm_loss)  # leakage is the magnitude of the loss
        leaks.append({
            "id": "PL2", "name": "Negative Contribution Margin SKUs",
            "category": "Leak Detection",
            "value": neg_count,
            "metric": "SKU count with CM < 0",
            "annual_impact_inr": round(annual_cm_loss, 0),
            "skus": sku_details,
            "rag": _rag(neg_count, "negative_cm_count"),
            "detected": neg_count > 0,
        })

    # PL-3: Tier-C DSO (use ar_payments for collection-based DSO)
    ar_pay = tables.get("ar_payments")
    cust = tables.get("customers")
    dso_c = None
    if ar_pay is not None and "customer_tier" in ar_pay.columns:
        tier_c = ar_pay[ar_pay["customer_tier"] == "C"]
        if len(tier_c):
            dso_c = float(tier_c["days_outstanding"].mean())
    elif cust is not None:
        cust_tier_map = dict(zip(cust["name"], cust["tier"]))
        ar_t = tables["ar_aging"].copy()
        ar_t["tier"] = ar_t["party_name"].map(cust_tier_map)
        tier_c = ar_t[ar_t["tier"] == "C"]
        if len(tier_c):
            dso_c = float(tier_c["days_outstanding"].mean())
    if dso_c is not None and cust is not None:
        tier_c_rev = float(
            tables["sales_register"].merge(
                cust[cust["tier"] == "C"][["name"]],
                left_on="party_name", right_on="name", how="inner",
            )["base_amount"].sum()
        ) / years
        excess_days = max(dso_c - 45, 0)
        excess_ar = tier_c_rev * excess_days / 365
        financing = excess_ar * COST_OF_CAPITAL
        leaks.append({
            "id": "PL3", "name": "Tier-C DSO Excess",
            "category": "Leak Detection",
            "value": round(dso_c, 1),
            "metric": "DSO days (Tier C avg)",
            "benchmark": 45,
            "annual_impact_inr": round(financing, 0),
            "rag": _rag(dso_c, "dso_tier_c"),
            "detected": dso_c > 60,
        })

    # PL-4: Vendor overcharging
    purch_clean = tables.get("purchases_clean")
    rm = tables.get("rm_skus")
    if purch_clean is not None and rm is not None:
        merged = purch_clean.merge(rm[["sku_id", "commodity_index_price"]], on="sku_id")
        merged["price_dev"] = merged["unit_price"] / merged["commodity_index_price"] - 1
        vendor_dev = merged.groupby("vendor_id")["price_dev"].mean()
        worst_vendor = vendor_dev.idxmax()
        worst_dev_pct = float(vendor_dev.max()) * 100
        worst_annual_spend = float(
            purch_clean[purch_clean["vendor_id"] == worst_vendor]["amount"].sum()
        ) / years
        overcharge_annual = worst_annual_spend * float(vendor_dev.max())

        leaks.append({
            "id": "PL4", "name": "Vendor Overcharging",
            "category": "Leak Detection",
            "value": round(worst_dev_pct, 1),
            "metric": f"Price deviation % ({worst_vendor})",
            "annual_impact_inr": round(overcharge_annual, 0),
            "rag": _rag(worst_dev_pct, "vendor_price_dev_pct"),
            "detected": worst_dev_pct > 5.0,
        })

    # PL-5: Blocked ITC
    purch_ext = tables["purchase_register"]
    itc_blocked = purch_ext[purch_ext["itc_blocked"] == True]
    blocked_annual = float(itc_blocked["base_amount"].sum()) / years * 0.18
    leaks.append({
        "id": "PL5", "name": "Blocked GST Input Tax Credit",
        "category": "Leak Detection",
        "value": round(blocked_annual, 0),
        "metric": "Annual blocked ITC (INR)",
        # Blocked ITC is itself a permanent cash cost — the impact equals the value.
        "annual_impact_inr": round(blocked_annual, 0),
        "vendor_count": int(
            tables.get("vendors", pd.DataFrame())
            .get("is_gst_non_filer", pd.Series(dtype=bool))
            .sum()
        ) if "vendors" in tables else None,
        "rag": _rag(blocked_annual, "blocked_itc_annual"),
        "detected": blocked_annual > 200_000,
    })

    # PL-6: Emergency procurement
    if purch_clean is not None and "is_emergency" in purch_clean.columns:
        emg = purch_clean[purch_clean["is_emergency"]]
        emg_pct = len(emg) / len(purch_clean) * 100
        emg_premium = float(emg["amount"].sum()) / years * 0.08
        leaks.append({
            "id": "PL6", "name": "Emergency Procurement Premium",
            "category": "Leak Detection",
            "value": round(emg_pct, 1),
            "metric": "Emergency PO %",
            "annual_impact_inr": round(emg_premium, 0),
            "rag": _rag(emg_pct, "emergency_pct"),
            "detected": emg_pct > 8.0,
        })

    # PL-7: Excess scrap
    scrap = tables.get("scrap_log")
    if scrap is not None:
        scrap_rate = float(scrap["actual_scrap_pct"].mean()) * 100
        excess_annual = float(scrap["excess_scrap_value"].sum()) / years
        leaks.append({
            "id": "PL7", "name": "Excess Production Scrap",
            "category": "Leak Detection",
            "value": round(scrap_rate, 2),
            "metric": "Actual scrap rate %",
            "annual_impact_inr": round(excess_annual, 0),
            "rag": _rag(scrap_rate, "scrap_rate_pct"),
            "detected": scrap_rate > 2.5,
        })

    return leaks


# ---------------------------------------------------------------------------
# Data Quality ratios
# ---------------------------------------------------------------------------

def _dq_ratios(tables: dict) -> list[dict]:
    sales = tables["sales_register"]
    purch = tables["purchase_register"]
    inv = tables["inventory"]
    bank = tables.get("bank_reconciliation")

    dq1 = int(purch["dq_flag"].str.contains("DQ-1", na=False).sum())
    dq2 = int(purch["dq_flag"].str.contains("DQ-2", na=False).sum())
    # Hardening: an empty purchase register (table absent in a degraded source)
    # must yield 0%, not a ZeroDivisionError.
    dq2_pct = dq2 / len(purch) * 100 if len(purch) else 0.0
    dq3_sales = int(sales["dq_flag"].str.contains("DQ-3", na=False).sum())
    dq3_purch = int(purch["dq_flag"].str.contains("DQ-3", na=False).sum())
    dq4 = int(sales["dq_flag"].str.contains("DQ-4", na=False).sum())
    dq5 = int((inv["standard_cost"] == 0).sum())

    incomplete_months = 0
    if bank is not None:
        incomplete_months = int((~bank["is_complete"]).sum())

    return [
        {"id": "DQ_01", "name": "DQ-1 Deduped Rows", "category": "Data Quality",
         "value": dq1, "unit": "rows",
         "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}},
        {"id": "DQ_02", "name": "DQ-2 Missing Rate %", "category": "Data Quality",
         "value": round(dq2_pct, 1), "unit": "%",
         "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}},
        {"id": "DQ_03", "name": "DQ-3 Incomplete Month Rows", "category": "Data Quality",
         "value": dq3_sales + dq3_purch, "unit": "rows",
         "detail": {"sales": dq3_sales, "purchases": dq3_purch},
         "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}},
        {"id": "DQ_04", "name": "DQ-4 Blank GSTIN Alerts", "category": "Data Quality",
         "value": dq4, "unit": "rows",
         "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}},
        {"id": "DQ_05", "name": "DQ-5 Zero-Cost SKUs", "category": "Data Quality",
         "value": dq5, "unit": "SKUs",
         "rag": _rag(dq5, "zero_cost_sku_count")},
        {"id": "DQ_06", "name": "Incomplete Bank Rec Months", "category": "Data Quality",
         "value": incomplete_months, "unit": "months",
         "rag": {"flag": "PENDING_BENCHMARK", "benchmark": None, "delta": None, "source": None}},
    ]


# ---------------------------------------------------------------------------
# Anomaly Detection — >20% MoM
# ---------------------------------------------------------------------------

def _anomaly_detection(tables: dict) -> list[dict]:
    anomalies = []
    sales = tables["sales_register"]
    purch = tables["purchase_register"]

    for label, df, col in [
        ("Revenue", sales, "base_amount"),
        ("Purchases", purch, "base_amount"),
    ]:
        df = df.copy()
        df["month"] = pd.to_datetime(df["date"]).dt.to_period("M")
        monthly = df.groupby("month")[col].sum()
        mom = monthly.pct_change().dropna()
        for period, change in mom.items():
            if abs(change) > 0.20:
                anomalies.append({
                    "metric": label,
                    "period": str(period),
                    "mom_change_pct": round(float(change) * 100, 1),
                    "flag": "RED",
                    "note": f">20% MoM change in {label}",
                })

    # DSO MoM (monthly average)
    ar = tables["ar_aging"].copy()
    ar["month"] = pd.to_datetime(ar["date"]).dt.to_period("M")
    monthly_dso = ar.groupby("month")["days_outstanding"].mean()
    mom_dso = monthly_dso.pct_change().dropna()
    for period, change in mom_dso.items():
        if abs(change) > 0.20:
            anomalies.append({
                "metric": "DSO",
                "period": str(period),
                "mom_change_pct": round(float(change) * 100, 1),
                "flag": "RED",
                "note": ">20% MoM change in DSO",
            })

    return anomalies


# ---------------------------------------------------------------------------
# Main engine
# ---------------------------------------------------------------------------

def run_engine(
    extractor_dir: Path,
    clean_dir: Path,
    output_path: Path,
) -> dict:
    logging.basicConfig(level=logging.INFO, format="  %(message)s")

    logger.info("Loading tables from %s and %s", extractor_dir, clean_dir)
    tables = load_tables(extractor_dir, clean_dir)

    scope = ScopeReport("ratio_engine", logger)

    years = _compute_years(tables)
    months = _compute_months(tables)
    logger.info("Period span: %.1f fiscal year(s), %d distinct month(s)", years, months)

    # ── Degraded-input detection ──
    inventory_empty = len(tables.get("inventory", [])) == 0
    if inventory_empty:
        scope.degraded(
            Code.INVENTORY_EMPTY,
            "No SKU-level inventory data. Inventory turnover, days-of-inventory and "
            "the inventory revaluation (TEV-3) are reported as 0/NA and flagged "
            "INSUFFICIENT_DATA; all other ratios are unaffected.",
            affected=sorted(ANNUALISED_RATIO_IDS),
        )

    history_short = 0 < months < MIN_MONTHS_FOR_ANNUAL
    if history_short:
        scope.degraded(
            Code.HISTORY_SHORT,
            f"Only {months} month(s) of history (< {MIN_MONTHS_FOR_ANNUAL}). "
            f"Point-in-time and ratio-of-totals metrics (DSO, DPO, margins, aging) "
            f"remain valid; annualised/run-rate ratios are flagged as unreliable.",
            affected=sorted(ANNUALISED_RATIO_IDS),
        )

    logger.info("Computing True Economic View adjustments")
    tev = compute_tev(tables)

    logger.info("Computing Tier 1 ratios (Financial Health)")
    t1 = _tier1_ratios(tables, years)

    logger.info("Computing Tier 2 ratios (Operational Efficiency)")
    t2 = _tier2_ratios(tables, years)

    # Tag annualised / inventory-dependent ratios as unreliable under degraded input.
    if inventory_empty or history_short:
        reasons = []
        if inventory_empty:
            reasons.append("no SKU-level inventory data")
        if history_short:
            reasons.append(f"only {months} month(s) of history")
        for r in t2:
            if r.get("id") in ANNUALISED_RATIO_IDS:
                r["data_confidence"] = "INSUFFICIENT_DATA"
                r["data_confidence_reason"] = "; ".join(reasons)

    logger.info("Computing Tier 3 ratios (Strategic Value)")
    t3 = _tier3_ratios(tables, years)

    logger.info("Running leak detection (7 planted leaks)")
    leaks = _leak_detection(tables, years)

    logger.info("Computing data quality ratios")
    dq = _dq_ratios(tables)

    if months >= MIN_MONTHS_FOR_ANOMALY:
        logger.info("Running anomaly detection (>20%% MoM)")
        anomalies = _anomaly_detection(tables)
    else:
        anomalies = []
        scope.degraded(
            Code.ANOMALY_SKIPPED,
            f"Month-on-month anomaly detection skipped: {months} month(s) of data "
            f"(need >= {MIN_MONTHS_FOR_ANOMALY}). A >20% MoM flag is not meaningful "
            f"on so few points.",
            affected=["anomaly_detection"],
        )

    detected_leaks = [lk for lk in leaks if lk.get("detected")]
    logger.info("Leaks detected: %d / %d", len(detected_leaks), len(leaks))

    result = {
        "metadata": {
            "engine_version": "1.0.0",
            "generated_at": date.today().isoformat(),
            "extractor_dir": str(extractor_dir),
            "clean_dir": str(clean_dir),
            "period_years": years,
            "period_months": months,
            "period_years_source": "distinct fiscal_year values in sales_register",
            "cost_of_capital": COST_OF_CAPITAL,
            "wip_benchmark_note": "Ground truth = 14 days; deck case study = 15. Using 14.",
        },
        "scope_report": scope.as_dict(),
        "true_economic_view": tev,
        "ratios": t1 + t2 + t3,
        "leak_detection": leaks,
        "data_quality": dq,
        "anomaly_detection": anomalies,
        "summary": {
            "total_ratios": len(t1) + len(t2) + len(t3),
            "total_leaks_checked": len(leaks),
            "leaks_detected": len(detected_leaks),
            "total_anomalies": len(anomalies),
            "total_dq_metrics": len(dq),
            "red_flags": sum(
                1 for r in (t1 + t2 + t3 + leaks + dq)
                if r.get("rag", {}).get("flag") == "RED"
            ),
            "pending_benchmarks": sum(
                1 for r in (t1 + t2 + t3 + dq)
                if r.get("rag", {}).get("flag") == "PENDING_BENCHMARK"
            ),
        },
    }

    write_json_verified(result, output_path)

    # Also drop a standalone scope report next to the engine output.
    scope.log_summary()
    scope.write(output_path.parent)

    logger.info("Output written + verified: %s (%d KB)",
                output_path, output_path.stat().st_size // 1024)

    return result


def main():
    parser = argparse.ArgumentParser(description="PIP Ratio Engine — Layer 2")
    parser.add_argument("--extractor-dir", type=Path, default=Path("extractor_output"))
    parser.add_argument("--clean-dir", type=Path, default=Path("datasets/clean"))
    parser.add_argument("--output", type=Path, default=Path("engine_output/ratios.json"))
    args = parser.parse_args()
    run_engine(args.extractor_dir, args.clean_dir, args.output)


if __name__ == "__main__":
    main()
