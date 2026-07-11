"""
run_clickright.py — End-to-end runner for ClickRight Excel workbook.

1. Ingests the Excel workbook → clickright_output/ (6 CSVs)
2. Runs the ratio engine → clickright_output/ratios.json
3. Runs the dashboard feed builder → clickright_output/feed/ (13 CSVs)

Usage:
    python -m scripts.run_clickright --xlsx path/to/clickright_sample_dataset.xlsx
"""

import argparse
import json
import sys
from pathlib import Path

from common.safe_io import write_csv_verified

sys.stdout.reconfigure(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="ClickRight end-to-end runner")
    parser.add_argument("--xlsx", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("clickright_output"))
    args = parser.parse_args()

    output_dir = args.output_dir
    engine_output = output_dir
    feed_output = output_dir / "feed"

    # ── Step 1: Ingest Excel ──────────────────────────────────────────────
    print("=" * 60)
    print("STEP 1: Excel Ingestion")
    print("=" * 60)
    from extractor.excel_ingest import ingest_excel
    ingest_excel(args.xlsx, output_dir)

    # ── Step 2: Ratio Engine ──────────────────────────────────────────────
    print()
    print("=" * 60)
    print("STEP 2: Ratio Engine")
    print("=" * 60)

    # The engine expects the 6 CSVs in a directory.
    # We also need clean-dir for attributes the engine uses (customers, fg_skus, etc.)
    # For ClickRight, we create minimal stand-in files.
    _create_clean_stubs(output_dir, args.xlsx)

    from engine.ratio_engine import run_engine
    ratios = run_engine(
        extractor_dir=output_dir,
        clean_dir=output_dir / "clean_stubs",
        output_path=output_dir / "ratios.json",
    )
    print(f"  Ratios written to {output_dir / 'ratios.json'}")

    # ── Step 3: Dashboard Feed ────────────────────────────────────────────
    print()
    print("=" * 60)
    print("STEP 3: Dashboard Feed")
    print("=" * 60)
    from dashboards.build_feed import build_feed
    feeds = build_feed(
        extractor_dir=output_dir,
        clean_dir=output_dir / "clean_stubs",
        ratios_path=output_dir / "ratios.json",
        output_dir=feed_output,
    )

    # ── Step 4: Summary ──────────────────────────────────────────────────
    print()
    print("=" * 60)
    print("RESULTS SUMMARY")
    print("=" * 60)

    # What DID produce
    with open(output_dir / "ratios.json") as f:
        rj = json.load(f)

    print()
    print("INSIGHTS PRODUCED:")
    print("-" * 60)
    for r in rj["ratios"]:
        flag = r.get("rag", {}).get("flag", "—")
        val = r["value"]
        if isinstance(val, dict):
            val = str(val)[:60]
        elif isinstance(val, float):
            val = f"{val:,.2f}"
        print(f"  {r['id']:<10} {r['name'][:40]:<42} {str(val):<16} {flag}")

    print()
    print(f"Leak detection: {len(rj.get('leak_detection', []))} leaks checked")
    for lk in rj.get("leak_detection", []):
        det = "DETECTED" if lk.get("detected") else "not detected"
        print(f"  {lk['id']}: {lk['name'][:45]:<47} {det}")

    print()
    print(f"Data quality: {len(rj.get('data_quality', []))} checks")
    for dq in rj.get("data_quality", []):
        name = dq.get("name", dq.get("check", "?"))
        print(f"  {dq['id']}: {str(name)[:50]:<52} value={dq.get('value', '?')}")

    print()
    print(f"Anomalies: {len(rj.get('anomaly_detection', []))}")

    print()
    print(f"Feed tables written: {len(feeds)}")
    for name in sorted(feeds.keys()):
        df = feeds[name]
        print(f"  {name:<30} {len(df):>5} rows")

    # ── Step 5: Reconciliation vs ClickRight answer key ─────────────
    print()
    print("=" * 60)
    print("RECONCILIATION vs ClickRight Answer Key")
    print("=" * 60)
    _reconciliation(args.xlsx, rj)

    # Scope warnings
    print()
    print("SCOPE WARNINGS — what could NOT be computed:")
    print("-" * 60)
    from extractor.excel_ingest import SCOPE_WARNINGS
    for code, msg in SCOPE_WARNINGS:
        print(f"  [{code}] {msg}")


def _create_clean_stubs(output_dir: Path, xlsx_path: Path):
    """Create minimal clean-dir stub files that the engine and feed builder need
    for attributes not in the 6 extractor tables."""
    import pandas as pd

    stub_dir = output_dir / "clean_stubs"
    stub_dir.mkdir(parents=True, exist_ok=True)

    # Read distributors for customer stub
    from extractor.excel_ingest import _read_sheet
    dists = _read_sheet(str(xlsx_path), "Distributors_Master")
    vendors_raw = _read_sheet(str(xlsx_path), "Vendors_Master")
    products = _read_sheet(str(xlsx_path), "Products_BOM")

    # customers.csv — all single tier since ClickRight has no tiers
    cust_rows = []
    for i, (_, d) in enumerate(dists.iterrows()):
        avg_pay = int(float(d["Avg Pay Days"])) if not pd.isna(d["Avg Pay Days"]) else 45
        cust_rows.append({
            "customer_id": d["Dist ID"],
            "name": d["Distributor Name"],
            "gstin": "",
            "city": d.get("City", ""),
            "state": "",
            "tier": "A",
            "credit_days": avg_pay,
        })
    write_csv_verified(pd.DataFrame(cust_rows), stub_dir / "customers.csv")

    # vendors.csv
    vend_rows = []
    for _, v in vendors_raw.iterrows():
        vend_rows.append({
            "vendor_id": v["Vendor ID"],
            "name": v["Vendor Name"],
            "gstin": "",
            "city": "",
            "state": "",
            "category": str(v.get("Part Supplied", "")),
            "payment_terms_days": int(float(v["Credit Days"])),
            "is_top5": True,
            "is_overcharge_vendor": False,
            "is_gst_non_filer": False,
        })
    write_csv_verified(pd.DataFrame(vend_rows), stub_dir / "vendors.csv")

    # fg_skus.csv
    fg_rows = []
    for _, p in products.iterrows():
        if str(p.get("Type", "")).strip() == "Finished Good":
            cost = float(p["Unit Cost"]) if not pd.isna(p["Unit Cost"]) else 0
            price = float(p["Selling Price"]) if not pd.isna(p["Selling Price"]) else 0
            fg_rows.append({
                "sku_id": p["SKU"],
                "name": p["Description"],
                "category": "Finished Good",
                "list_price": price,
                "std_cost": cost,
                "has_negative_cm": cost > price,
                "has_zero_unit_cost": cost == 0,
            })
    write_csv_verified(pd.DataFrame(fg_rows), stub_dir / "fg_skus.csv")

    # rm_skus.csv
    rm_rows = []
    for _, p in products.iterrows():
        if str(p.get("Type", "")).strip() == "Raw Material":
            cost = float(p["Unit Cost"]) if not pd.isna(p["Unit Cost"]) else 0
            rm_rows.append({
                "sku_id": p["SKU"],
                "name": p["Description"],
                "commodity_index_price": cost,
            })
    write_csv_verified(pd.DataFrame(rm_rows), stub_dir / "rm_skus.csv")

    # ar_payments.csv — synthesize from AR_Receipts
    ar = _read_sheet(str(xlsx_path), "AR_Receipts")
    cols = list(ar.columns)
    rename = {}
    for i, c in enumerate(cols):
        names = ["ar_id", "month", "dist_id", "dist_name", "qty", "unit_price",
                 "disc_pct", "invoice_value", "actual_days", "finance_cost", "status"]
        if i < len(names):
            rename[c] = names[i]
    ar = ar.rename(columns=rename)

    ar_pay_rows = []
    for _, r in ar.iterrows():
        from extractor.excel_ingest import _parse_month, _fiscal_year
        dt = _parse_month(r["month"])
        inv_amt = float(r["invoice_value"])
        actual_days = int(float(r["actual_days"]))
        pay_dt = dt + pd.Timedelta(days=actual_days)
        dist_id = r["dist_id"]
        ar_pay_rows.append({
            "payment_id": f"PAY-{r['ar_id']}",
            "invoice_id": r["ar_id"],
            "customer_id": dist_id,
            "customer_tier": "A",
            "invoice_date": dt.strftime("%Y-%m-%d"),
            "invoice_amount": inv_amt,
            "payment_date": pay_dt.strftime("%Y-%m-%d"),
            "days_outstanding": actual_days,
        })
    write_csv_verified(pd.DataFrame(ar_pay_rows), stub_dir / "ar_payments.csv")

    # ap_payments.csv — synthesize from AP_Payments
    ap = _read_sheet(str(xlsx_path), "AP_Payments")
    ap_pay_rows = []
    for _, r in ap.iterrows():
        dt = _parse_month(r["Month"])
        inv_val = float(r["Invoice Value"])
        terms = int(float(r["Payment Terms"]))
        pay_dt = dt + pd.Timedelta(days=terms)
        ap_pay_rows.append({
            "payment_id": f"PAY-{r['AP ID']}",
            "po_id": r["AP ID"],
            "vendor_id": r["Vendor ID"],
            "po_date": dt.strftime("%Y-%m-%d"),
            "po_amount": inv_val,
            "payment_date": pay_dt.strftime("%Y-%m-%d"),
            "days_to_payment": terms,
        })
    write_csv_verified(pd.DataFrame(ap_pay_rows), stub_dir / "ap_payments.csv")

    # wip_inventory.csv — synthesize from Production_Log
    prod = _read_sheet(str(xlsx_path), "Production_Log")
    fg_stock = _read_sheet(str(xlsx_path), "FG_Stock")
    wip_rows = []
    for _, r in prod.iterrows():
        dt = _parse_month(r["Month"])
        produced = int(r["Units Good"]) + int(r["Units Scrap"])
        sold_row = fg_stock[fg_stock["Month"] == r["Month"]]
        sold = int(sold_row["Sold"].iloc[0]) if len(sold_row) > 0 else produced
        unsold = produced - sold
        wip_val = unsold * 130
        bench_wip = produced * 130 * (14 / 30)
        wip_days = (unsold / produced * 30) if produced > 0 else 0
        wip_rows.append({
            "period": dt.strftime("%Y-%m"),
            "wip_days": round(wip_days, 1),
            "wip_closing_value": round(wip_val, 0),
            "benchmark_wip_days": 14,
            "benchmark_wip_value": round(bench_wip, 0),
            "excess_wip": round(max(0, wip_val - bench_wip), 0),
        })
    write_csv_verified(pd.DataFrame(wip_rows), stub_dir / "wip_inventory.csv")

    # scrap_log.csv — from Production_Log
    scrap_rows = []
    for _, r in prod.iterrows():
        dt = _parse_month(r["Month"])
        produced = int(r["Units Good"]) + int(r["Units Scrap"])
        scrap = int(r["Units Scrap"])
        scrap_pct = float(r["Wastage %"])
        scrap_val = scrap * 130
        std_scrap_pct = 0.02
        excess_scrap = max(0, scrap_val - produced * 130 * std_scrap_pct)
        scrap_rows.append({
            "period": dt.strftime("%Y-%m"),
            "units_produced": produced,
            "units_scrap": scrap,
            "actual_scrap_pct": scrap_pct,
            "standard_scrap_pct": std_scrap_pct,
            "scrap_value": round(scrap_val, 0),
            "excess_scrap_value": round(excess_scrap, 0),
        })
    write_csv_verified(pd.DataFrame(scrap_rows), stub_dir / "scrap_log.csv")

    # purchases.csv — stub with is_emergency flag from Planned? field
    from extractor.excel_ingest import _build_vendor_sku_map
    vendor_sku_map = _build_vendor_sku_map(str(xlsx_path))
    po = _read_sheet(str(xlsx_path), "Purchase_Orders")
    purch_rows = []
    for _, r in po.iterrows():
        dt = _parse_month(r["Month"])
        planned = str(r.get("Planned?", "Y")).strip().upper()
        vendor_id = r["Vendor ID"]
        purch_rows.append({
            "txn_id": r["PO ID"],
            "po_date": dt.strftime("%Y-%m-%d"),
            "vendor_id": vendor_id,
            "sku_id": vendor_sku_map.get(vendor_id, vendor_id),
            "qty": int(r["Qty"]),
            "unit_price": float(r["Unit Rate"]),
            "amount": float(r["PO Value"]),
            "gst_rate": 0,
            "amount_with_gst": float(r["PO Value"]),
            "itc_eligible": True,
            "is_emergency": planned == "N",
            "fiscal_year": _fiscal_year(dt),
        })
    write_csv_verified(pd.DataFrame(purch_rows), stub_dir / "purchases.csv")

    # sales.csv — not needed (we use sales_register), but create empty stub
    write_csv_verified(
        pd.DataFrame(columns=["txn_id", "invoice_date", "customer_id", "sku_id",
                              "qty", "unit_price", "amount"]),
        stub_dir / "sales.csv",
    )

    print(f"  Clean stubs written to {stub_dir}")


def _reconciliation(xlsx_path: Path, rj: dict):
    """Compare toolkit-computed values vs ClickRight's own Monthly_MIS and
    Leakage_Detail sheets.  Flag any line off by more than ~2%."""
    import pandas as pd
    from extractor.excel_ingest import _read_sheet

    # --- Answer key from Monthly_MIS ---
    mis = _read_sheet(str(xlsx_path), "Monthly_MIS")
    mis_rev = float(mis["Revenue"].sum())
    mis_po = float(mis["PO Spend"].sum())
    mis_leak = float(mis["Leakage"].sum())

    # --- Toolkit-computed values ---
    # Annual revenue from T1_01
    t1_01 = next(r for r in rj["ratios"] if r["id"] == "T1_01")
    tk_annual_rev = float(t1_01["value"])
    period_years = float(rj["metadata"]["period_years"])
    tk_total_rev = tk_annual_rev * period_years

    # Annual purchases (T1_01 annual_rev and T1_04 purchase-to-sales give us this,
    # but easier to just read from the ratio that uses annual_purch)
    # T1_04 = purchase_to_sales = total_purch / total_rev
    t1_04 = next(r for r in rj["ratios"] if r["id"] == "T1_04")
    tk_total_purch = float(t1_04["value"]) * tk_total_rev
    tk_annual_purch = tk_total_purch / period_years

    # Total leakage = sum of annual_impact_inr from all detected leaks
    tk_leak = sum(
        lk.get("annual_impact_inr", 0) or 0
        for lk in rj["leak_detection"]
        if lk.get("detected")
    )

    # --- Print table ---
    def _row(label, toolkit_val, answer_val, unit="INR"):
        if answer_val == 0:
            delta_pct = 0.0
        else:
            delta_pct = (toolkit_val - answer_val) / answer_val * 100
        flag = "  *** >2% ***" if abs(delta_pct) > 2.0 else ""
        print(f"  {label:<30} {toolkit_val:>15,.2f}  {answer_val:>15,.2f}  {delta_pct:>+7.1f}%{flag}")

    print()
    print(f"  Period: {period_years:.0f} fiscal year(s)")
    print()
    print(f"  {'Metric':<30} {'Toolkit':>15}  {'ClickRight':>15}  {'Delta':>8}")
    print(f"  {'-'*30} {'-'*15}  {'-'*15}  {'-'*8}")
    _row("Annual Revenue (INR)", tk_annual_rev, mis_rev)
    _row("Annual Purchases (INR)", tk_annual_purch, mis_po)
    _row("Total Leakage (INR)", tk_leak, mis_leak)
    print()
    print("  NOTE: Toolkit reports EXCESS ABOVE STANDARD (recoverable leakage)")
    print("  only — e.g. scrap above the 2% benchmark, emergency premium above")
    print("  planned cost. ClickRight reports GROSS TOTALS (all scrap, all")
    print("  emergency spend). The delta is methodological, not a bug.")

    # --- Breakdown: leakage by type (toolkit vs answer key) ---
    ld = _read_sheet(str(xlsx_path), "Leakage_Detail")
    ld_by_type = ld.groupby("Leakage Type")["Amount"].sum()
    print()
    print(f"  {'Leakage Breakdown':<30} {'Toolkit (excess':>15}  {'ClickRight':>15}  {'Coverage'}")
    print(f"  {'':30} {'above std)':>15}  {'(gross total)':>15}")
    print(f"  {'-'*30} {'-'*15}  {'-'*15}  {'-'*8}")

    leak_map = {}
    for lk in rj["leak_detection"]:
        if lk.get("detected"):
            leak_map[lk["name"]] = lk.get("annual_impact_inr", 0) or 0

    type_mapping = {
        "Wastage / Scrap": "Excess Production Scrap",
        "Emergency Purchase Premium": "Emergency Procurement Premium",
        "Blocked GST ITC": "Blocked GST Input Tax Credit",
        "Working Capital Delay": "WIP Excess Financing",
        "Discount Policy Violation": None,
        "Freight Overrun": None,
        "Unplanned Overtime": None,
        "Power Variance": None,
    }

    for ck_type, ck_amt in ld_by_type.sort_values(ascending=False).items():
        tk_name = type_mapping.get(ck_type)
        tk_amt = leak_map.get(tk_name, 0) if tk_name else 0
        if tk_amt > 0:
            coverage = "DETECTED (recoverable)"
        else:
            coverage = "NOT YET BUILT"
        print(f"  {ck_type:<30} {tk_amt:>15,.2f}  {float(ck_amt):>15,.2f}  {coverage}")


if __name__ == "__main__":
    main()
