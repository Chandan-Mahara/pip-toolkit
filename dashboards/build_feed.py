"""
dashboards/build_feed.py — Dashboard Data Feed (Layer 3)

Transforms ratios.json + extractor output + clean CSVs into BI-ready feed tables.
Output: dashboards/feed/*.csv — importable into Zoho Analytics or Power BI.

All computations are deterministic pandas — no ML, no LLM.

Usage:
    python dashboards/build_feed.py \
        --extractor-dir extractor_output/ \
        --clean-dir datasets/clean/ \
        --ratios-json engine_output/ratios.json \
        --output-dir dashboards/feed/
"""

import argparse
import json
import logging
from pathlib import Path

import pandas as pd
import numpy as np

from common.safe_io import write_csv_verified

logger = logging.getLogger("build_feed")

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


def _load(extractor_dir: Path, clean_dir: Path, ratios_path: Path) -> dict:
    tables: dict = {}
    for name in ["sales_register", "purchase_register", "ar_aging",
                  "ap_aging", "inventory", "ledger"]:
        path = extractor_dir / f"{name}.csv"
        parse_dates = ["date"] if name not in ("inventory", "ledger") else False
        tables[name] = pd.read_csv(path, parse_dates=parse_dates)

    for name, fname in [
        ("customers", "customers.csv"), ("vendors", "vendors.csv"),
        ("fg_skus", "fg_skus.csv"), ("rm_skus", "rm_skus.csv"),
        ("wip_inventory", "wip_inventory.csv"), ("scrap_log", "scrap_log.csv"),
        ("purchases_clean", "purchases.csv"), ("sales_clean", "sales.csv"),
        ("ar_payments", "ar_payments.csv"), ("ap_payments", "ap_payments.csv"),
    ]:
        path = clean_dir / fname
        if path.exists():
            tables[name] = pd.read_csv(path)

    with open(ratios_path) as f:
        tables["ratios_json"] = json.load(f)

    return tables


# ─── Feed 1: Monthly Working Capital ────────────────────────────────────────

def _build_wc_monthly(tables: dict) -> pd.DataFrame:
    """WC-01 to WC-03, WC-08, WC-09: Monthly CCC components + WIP."""
    ar_pay = tables["ar_payments"].copy()
    ar_pay["invoice_date"] = pd.to_datetime(ar_pay["invoice_date"])
    ar_pay["month"] = ar_pay["invoice_date"].dt.to_period("M")
    monthly_dso = ar_pay.groupby("month")["days_outstanding"].mean()

    ap_pay = tables["ap_payments"].copy()
    ap_pay["po_date"] = pd.to_datetime(ap_pay["po_date"])
    ap_pay["month"] = ap_pay["po_date"].dt.to_period("M")
    monthly_dpo = ap_pay.groupby("month")["days_to_payment"].mean()

    wip = tables["wip_inventory"].copy()
    wip["month"] = pd.PeriodIndex(wip["period"], freq="M")
    wip_series = wip.set_index("month")

    all_months = sorted(set(monthly_dso.index) | set(monthly_dpo.index))
    rows = []
    for m in all_months:
        dso = float(monthly_dso.get(m, np.nan))
        dpo = float(monthly_dpo.get(m, np.nan))
        wip_days = float(wip_series.loc[m, "wip_days"]) if m in wip_series.index else np.nan
        wip_val = float(wip_series.loc[m, "wip_closing_value"]) if m in wip_series.index else np.nan
        wip_bench = float(wip_series.loc[m, "benchmark_wip_days"]) if m in wip_series.index else np.nan
        ccc = dso + wip_days - dpo if not (np.isnan(dso) or np.isnan(dpo) or np.isnan(wip_days)) else np.nan
        rows.append({
            "month": str(m),
            "dso_days": round(dso, 1),
            "dpo_days": round(dpo, 1),
            "wip_days": round(wip_days, 1) if not np.isnan(wip_days) else None,
            "wip_closing_value": round(wip_val, 0) if not np.isnan(wip_val) else None,
            "wip_benchmark_days": round(wip_bench, 1) if not np.isnan(wip_bench) else None,
            "ccc_days": round(ccc, 1) if not np.isnan(ccc) else None,
        })
    return pd.DataFrame(rows)


# ─── Feed 2: DSO by Customer Tier (monthly) ─────────────────────────────────

def _build_dso_by_tier(tables: dict) -> pd.DataFrame:
    """WC-06, WC-07, CV-03: Monthly DSO by tier."""
    ar = tables["ar_payments"].copy()
    ar["invoice_date"] = pd.to_datetime(ar["invoice_date"])
    ar["month"] = ar["invoice_date"].dt.to_period("M")
    grouped = ar.groupby(["month", "customer_tier"])["days_outstanding"].mean().reset_index()
    grouped["month"] = grouped["month"].astype(str)
    grouped.columns = ["month", "tier", "dso_days"]
    grouped["dso_days"] = grouped["dso_days"].round(1)
    return grouped


# ─── Feed 3: AR Aging Snapshot ───────────────────────────────────────────────

def _build_ar_aging(tables: dict) -> pd.DataFrame:
    """WC-04, WC-10: Current AR aging by customer."""
    ar = tables["ar_aging"]
    ar_open = ar[ar["status"] == "Open"].copy()
    grouped = ar_open.groupby(["party_name", "aging_bucket"]).agg(
        open_balance=("open_balance", "sum"),
        invoice_count=("voucher_number", "count"),
    ).reset_index()
    grouped["open_balance"] = grouped["open_balance"].round(2)
    return grouped


# ─── Feed 4: AP Aging Snapshot ───────────────────────────────────────────────

def _build_ap_aging(tables: dict) -> pd.DataFrame:
    """WC-05: Current AP aging by vendor."""
    ap = tables["ap_aging"]
    ap_open = ap[ap["status"] == "Open"].copy()
    grouped = ap_open.groupby(["party_name", "aging_bucket"]).agg(
        open_balance=("open_balance", "sum"),
        invoice_count=("voucher_number", "count"),
    ).reset_index()
    grouped["open_balance"] = grouped["open_balance"].round(2)
    return grouped


# ─── Feed 5: Monthly Revenue & Purchases ────────────────────────────────────

def _build_monthly_revenue_purchases(tables: dict) -> pd.DataFrame:
    """DMC-01, CV-05: Monthly revenue + purchases (net of GST)."""
    sales = tables["sales_register"].copy()
    sales["month"] = pd.to_datetime(sales["date"]).dt.to_period("M")
    purch = tables["purchase_register"].copy()
    purch["month"] = pd.to_datetime(purch["date"]).dt.to_period("M")

    rev = sales.groupby("month")["base_amount"].sum()
    pur = purch.groupby("month")["base_amount"].sum()

    cust = tables.get("customers")
    tier_rev = {}
    if cust is not None:
        tier_map = dict(zip(cust["name"], cust["tier"]))
        sales["tier"] = sales["party_name"].map(tier_map)
        for tier in ["A", "B", "C"]:
            tier_rev[tier] = sales[sales["tier"] == tier].groupby("month")["base_amount"].sum()

    all_months = sorted(set(rev.index) | set(pur.index))
    rows = []
    for m in all_months:
        r = float(rev.get(m, 0))
        p = float(pur.get(m, 0))
        row = {
            "month": str(m),
            "revenue": round(r, 2),
            "purchases": round(p, 2),
            "material_cost_pct": round(p / r * 100, 2) if r > 0 else None,
        }
        for tier in ["A", "B", "C"]:
            row[f"revenue_tier_{tier.lower()}"] = round(float(tier_rev.get(tier, pd.Series()).get(m, 0)), 2)
        rows.append(row)
    return pd.DataFrame(rows)


# ─── Feed 6: Vendor Performance ─────────────────────────────────────────────

def _build_vendor_performance(tables: dict) -> pd.DataFrame:
    """DMC-03, DMC-04, DMC-06, DMC-07, DMC-08: Vendor-level metrics.
    Source: purchase_register (amounts) joined to clean masters for attributes."""
    pr = tables["purchase_register"].copy()
    rm = tables.get("rm_skus")
    vendors = tables.get("vendors")
    purchases_clean = tables.get("purchases_clean")

    if rm is None or vendors is None:
        return pd.DataFrame()

    vendor_name_map = dict(zip(vendors["name"], vendors["vendor_id"]))
    pr["vendor_id"] = pr["party_name"].map(vendor_name_map)

    merged = pr.merge(rm[["sku_id", "commodity_index_price"]], on="sku_id", how="left")
    merged["price_dev_pct"] = ((merged["unit_price"] / merged["commodity_index_price"]) - 1) * 100

    if purchases_clean is not None:
        emg_map = dict(zip(purchases_clean["txn_id"], purchases_clean["is_emergency"]))
        merged["is_emergency"] = merged["voucher_number"].map(emg_map).fillna(False)
    else:
        merged["is_emergency"] = False

    vendor_agg = merged.groupby("vendor_id").agg(
        total_spend=("base_amount", "sum"),
        avg_price_dev_pct=("price_dev_pct", "mean"),
        txn_count=("voucher_number", "count"),
        emergency_count=("is_emergency", "sum"),
    ).reset_index()

    vendor_agg["emergency_pct"] = (vendor_agg["emergency_count"] / vendor_agg["txn_count"] * 100).round(1)
    vendor_agg["annual_spend"] = (vendor_agg["total_spend"] / tables["_years"]).round(0)
    vendor_agg["avg_price_dev_pct"] = vendor_agg["avg_price_dev_pct"].round(2)

    vendor_agg = vendor_agg.merge(
        vendors[["vendor_id", "name", "is_gst_non_filer", "is_top5", "is_overcharge_vendor"]],
        on="vendor_id", how="left",
    )

    return vendor_agg


# ─── Feed 7: Emergency Procurement Monthly ──────────────────────────────────

def _build_emergency_monthly(tables: dict) -> pd.DataFrame:
    """DMC-05, DMC-10: Monthly emergency procurement trend.
    Source: purchase_register (amounts) joined to purchases_clean for is_emergency flag."""
    pr = tables["purchase_register"].copy()
    purchases_clean = tables.get("purchases_clean")

    pr["date"] = pd.to_datetime(pr["date"])
    pr["month"] = pr["date"].dt.to_period("M")

    if purchases_clean is not None:
        emg_map = dict(zip(purchases_clean["txn_id"], purchases_clean["is_emergency"]))
        pr["is_emergency"] = pr["voucher_number"].map(emg_map).fillna(False)
    else:
        pr["is_emergency"] = False

    monthly = pr.groupby("month").agg(
        total_orders=("voucher_number", "count"),
        emergency_orders=("is_emergency", "sum"),
        total_amount=("base_amount", "sum"),
    ).reset_index()
    monthly["emergency_pct"] = (monthly["emergency_orders"] / monthly["total_orders"] * 100).round(1)

    emg_amounts = pr[pr["is_emergency"]].groupby(
        pr[pr["is_emergency"]]["date"].dt.to_period("M")
    )["base_amount"].sum()
    monthly["emergency_amount"] = monthly["month"].map(emg_amounts).fillna(0).round(0)
    monthly["month"] = monthly["month"].astype(str)
    return monthly


# ─── Feed 8: SKU Profitability ───────────────────────────────────────────────

def _build_sku_profitability(tables: dict) -> pd.DataFrame:
    """INV-05, INV-04, INV-06: SKU-level profitability + flags.
    Source: sales_register (qty/revenue) joined to fg_skus master for attributes."""
    fg = tables.get("fg_skus")
    inv = tables.get("inventory")
    if fg is None:
        return pd.DataFrame()

    df = fg[["sku_id", "name", "category", "list_price", "std_cost",
             "has_negative_cm", "has_zero_unit_cost"]].copy()
    df["contribution_margin"] = (df["list_price"] - df["std_cost"]).round(2)
    df["cm_pct"] = (df["contribution_margin"] / df["list_price"] * 100).round(2)

    if inv is not None:
        inv_cost = inv[["sku_id", "standard_cost"]].rename(columns={"standard_cost": "inventory_value"})
        df = df.merge(inv_cost, on="sku_id", how="left")

    sr = tables["sales_register"]
    sku_sales = sr.groupby("sku_id").agg(
        total_qty_sold=("qty", "sum"),
        total_revenue=("base_amount", "sum"),
    ).reset_index()
    df = df.merge(sku_sales, on="sku_id", how="left")
    df["total_qty_sold"] = df["total_qty_sold"].fillna(0).astype(int)
    df["total_revenue"] = df["total_revenue"].fillna(0).round(2)
    df["monthly_velocity"] = (df["total_qty_sold"] / (tables["_years"] * 12)).round(1)

    return df


# ─── Feed 9: Scrap & WIP Monthly ────────────────────────────────────────────

def _build_scrap_wip(tables: dict) -> pd.DataFrame:
    """INV-03, INV-07, INV-09: Monthly scrap + WIP combined."""
    scrap = tables.get("scrap_log")
    wip = tables.get("wip_inventory")
    if scrap is None and wip is None:
        return pd.DataFrame()

    if scrap is not None and wip is not None:
        df = scrap.merge(
            wip[["period", "wip_days", "wip_closing_value", "benchmark_wip_value", "excess_wip"]],
            on="period", how="outer",
        )
    elif scrap is not None:
        df = scrap.copy()
    else:
        df = wip.copy()

    for col in ["actual_scrap_pct", "standard_scrap_pct"]:
        if col in df.columns:
            df[col] = (df[col] * 100).round(2)
    if "excess_scrap_value" in df.columns:
        df["excess_scrap_value"] = df["excess_scrap_value"].round(0)
    return df


# ─── Feed 10: Customer Summary ──────────────────────────────────────────────

def _build_customer_summary(tables: dict) -> pd.DataFrame:
    """CV-01, CV-02, CV-07, CV-08: Customer-level revenue + DSO."""
    sales = tables["sales_register"].copy()
    cust = tables.get("customers")
    ar_pay = tables.get("ar_payments")

    cust_rev = sales.groupby("party_name").agg(
        total_revenue=("base_amount", "sum"),
        invoice_count=("voucher_number", "count"),
    ).reset_index()
    cust_rev["annual_revenue"] = (cust_rev["total_revenue"] / tables["_years"]).round(0)
    cust_rev["avg_invoice_value"] = (cust_rev["total_revenue"] / cust_rev["invoice_count"]).round(0)
    cust_rev = cust_rev.sort_values("total_revenue", ascending=False).reset_index(drop=True)
    cust_rev["rank"] = cust_rev.index + 1
    cust_rev["cumulative_pct"] = (cust_rev["total_revenue"].cumsum() / cust_rev["total_revenue"].sum() * 100).round(1)

    if cust is not None:
        cust_map = cust[["name", "tier", "credit_days", "gstin"]].rename(columns={"name": "party_name"})
        cust_rev = cust_rev.merge(cust_map, on="party_name", how="left")

    if ar_pay is not None:
        cust_ids = tables.get("customers")
        if cust_ids is not None:
            id_map = dict(zip(cust_ids["name"], cust_ids["customer_id"]))
            cust_rev["customer_id"] = cust_rev["party_name"].map(id_map)
            cust_dso = ar_pay.groupby("customer_id")["days_outstanding"].mean().round(1)
            cust_rev["avg_dso"] = cust_rev["customer_id"].map(cust_dso)

    dq4 = sales[sales["dq_flag"].str.contains("DQ-4", na=False)].groupby("party_name").size()
    cust_rev["dq4_blank_gstin_count"] = cust_rev["party_name"].map(dq4).fillna(0).astype(int)

    return cust_rev


# ─── Feed 11: Revenue by Customer Tier (monthly) ────────────────────────────

def _build_tier_monthly(tables: dict) -> pd.DataFrame:
    """CV-05: Monthly revenue by tier.
    Source: sales_register (revenue) joined to customers master for tier."""
    sr = tables["sales_register"].copy()
    cust = tables.get("customers")
    if cust is None:
        return pd.DataFrame()

    tier_map = dict(zip(cust["name"], cust["tier"]))
    sr["date"] = pd.to_datetime(sr["date"])
    sr["month"] = sr["date"].dt.to_period("M")
    sr["tier"] = sr["party_name"].map(tier_map)

    grouped = sr.groupby(["month", "tier"])["base_amount"].sum().reset_index()
    grouped["month"] = grouped["month"].astype(str)
    grouped.columns = ["month", "tier", "revenue"]
    grouped["revenue"] = grouped["revenue"].round(2)
    return grouped


# ─── Feed 12: Leak Summary ──────────────────────────────────────────────────

def _build_leak_summary(tables: dict) -> pd.DataFrame:
    """WC-12, DMC-12, INV-10, CV-10: Summary of all 7 leaks."""
    rj = tables["ratios_json"]
    rows = []
    for lk in rj["leak_detection"]:
        rows.append({
            "leak_id": lk["id"],
            "name": lk["name"],
            "value": lk["value"],
            "metric": lk.get("metric", ""),
            "annual_impact_inr": lk.get("annual_impact_inr", None),
            "rag_flag": lk.get("rag", {}).get("flag", ""),
            "benchmark": lk.get("rag", {}).get("benchmark", None),
            "detected": lk.get("detected", False),
            "dashboard": {
                "PL1": "Working Capital / Inventory",
                "PL2": "Inventory",
                "PL3": "Working Capital / Customer Value",
                "PL4": "DMC Analysis",
                "PL5": "DMC Analysis",
                "PL6": "DMC Analysis",
                "PL7": "Inventory",
            }.get(lk["id"], ""),
        })
    return pd.DataFrame(rows)


# ─── Feed 13: ITC Blocked Detail ────────────────────────────────────────────

def _build_itc_blocked(tables: dict) -> pd.DataFrame:
    """DMC-06: ITC blocked detail by vendor."""
    purch = tables["purchase_register"]
    blocked = purch[purch["itc_blocked"] == True].copy()
    vendors = tables.get("vendors")

    agg = blocked.groupby("party_name").agg(
        blocked_base_amount=("base_amount", "sum"),
        txn_count=("voucher_number", "count"),
    ).reset_index()
    agg["estimated_itc_blocked"] = (agg["blocked_base_amount"] * 0.18).round(0)
    agg["annual_itc_blocked"] = (agg["estimated_itc_blocked"] / tables["_years"]).round(0)

    if vendors is not None:
        vend_map = vendors[["name", "is_gst_non_filer"]].rename(columns={"name": "party_name"})
        agg = agg.merge(vend_map, on="party_name", how="left")

    return agg


# ─── Main ────────────────────────────────────────────────────────────────────

def build_feed(
    extractor_dir: Path,
    clean_dir: Path,
    ratios_path: Path,
    output_dir: Path,
) -> dict[str, pd.DataFrame]:
    logging.basicConfig(level=logging.INFO, format="  %(message)s")
    logger.info("Loading tables...")
    tables = _load(extractor_dir, clean_dir, ratios_path)
    tables["_years"] = _compute_years(tables)
    logger.info("Period span: %.1f fiscal year(s)", tables["_years"])

    feeds: dict[str, pd.DataFrame] = {}
    builders = [
        ("wc_monthly",             _build_wc_monthly),
        ("dso_by_tier",            _build_dso_by_tier),
        ("ar_aging_snapshot",      _build_ar_aging),
        ("ap_aging_snapshot",      _build_ap_aging),
        ("monthly_rev_purchases",  _build_monthly_revenue_purchases),
        ("vendor_performance",     _build_vendor_performance),
        ("emergency_monthly",      _build_emergency_monthly),
        ("sku_profitability",      _build_sku_profitability),
        ("scrap_wip_monthly",      _build_scrap_wip),
        ("customer_summary",       _build_customer_summary),
        ("tier_monthly",           _build_tier_monthly),
        ("leak_summary",           _build_leak_summary),
        ("itc_blocked_detail",     _build_itc_blocked),
    ]

    output_dir.mkdir(parents=True, exist_ok=True)
    for name, builder in builders:
        logger.info("Building feed: %s", name)
        df = builder(tables)
        if df.empty:
            logger.warning("  %s — empty (missing input data)", name)
            continue
        path = output_dir / f"{name}.csv"
        write_csv_verified(df, path)
        feeds[name] = df
        logger.info("  %s — %d rows, %d cols → %s", name, len(df), len(df.columns), path.name)

    logger.info("Feed build complete: %d tables written to %s", len(feeds), output_dir)
    return feeds


def main():
    parser = argparse.ArgumentParser(description="PIP Dashboard Feed Builder — Layer 3")
    parser.add_argument("--extractor-dir", type=Path, default=Path("extractor_output"))
    parser.add_argument("--clean-dir", type=Path, default=Path("datasets/clean"))
    parser.add_argument("--ratios-json", type=Path, default=Path("engine_output/ratios.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("dashboards/feed"))
    args = parser.parse_args()
    build_feed(args.extractor_dir, args.clean_dir, args.ratios_json, args.output_dir)


if __name__ == "__main__":
    main()
