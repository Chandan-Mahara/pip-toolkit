"""
extractor/excel_ingest.py — ClickRight/ClickTech Excel Ingestion Adapter

Maps the ClickRight sample workbook to the SAME 6-table schema the ratio engine
already reads (sales_register, purchase_register, ar_aging, ap_aging, inventory,
ledger).  Outputs to a separate directory so it never overwrites the Tally-based
extractor_output.

Structural gaps handled gracefully:
  - Monthly data → synthetic mid-month dates (15th of each month)
  - No GST detail → all GST columns set to 0 (net = gross)
  - No customer tiers → all distributors treated as single tier
  - AR_Receipts Actual Days used directly for DSO/aging
  - Single FG SKU → inventory table has one row

Usage:
    python -m extractor.excel_ingest \
        --xlsx path/to/clickright_sample_dataset.xlsx \
        --output-dir clickright_output/
"""

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import numpy as np

from common.safe_io import write_csv_verified
from common.scope import ScopeReport, Code

logger = logging.getLogger("excel_ingest")

# Sheets the adapter needs to build each engine table. Used to (a) detect a
# no-structure workbook and (b) write a headers-only stub for any table whose
# source sheet(s) are absent, so ingestion degrades instead of crashing.
REQUIRED_SHEETS = {
    "sales_register":    ["Sales_Orders"],
    "purchase_register": ["Purchase_Orders", "Vendors_Master", "Products_BOM"],
    "ar_aging":          ["AR_Receipts"],
    "ap_aging":          ["AP_Payments", "Vendors_Master"],
    "inventory":         ["Products_BOM"],
    "ledger":            ["Vendors_Master", "Distributors_Master"],
}

# Headers-only stub schema per engine table (engine reads these by name).
STUB_SCHEMAS = {
    "sales_register": ["voucher_number", "date", "party_name", "gstin", "sku_id",
                       "qty", "unit_price", "base_amount", "cgst", "sgst", "igst",
                       "total_amount", "fiscal_year", "dq_flag"],
    "purchase_register": ["voucher_number", "date", "party_name_raw", "party_name",
                          "sku_id", "qty", "unit_price", "base_amount", "cgst",
                          "sgst", "igst", "total_amount", "itc_blocked",
                          "fiscal_year", "dq_flag"],
    "ar_aging": ["voucher_number", "date", "party_name", "gstin", "invoice_amount",
                 "received_amount", "open_balance", "days_outstanding",
                 "aging_bucket", "status", "fiscal_year", "dq_flag"],
    "ap_aging": ["voucher_number", "date", "party_name", "invoice_amount",
                 "paid_amount", "open_balance", "days_outstanding", "aging_bucket",
                 "status", "fiscal_year", "dq_flag"],
    "inventory": ["sku_id", "name", "category", "unit", "standard_cost", "dq_flag"],
    "ledger": ["party_name", "party_type", "gstin", "state", "country", "dq_flag"],
}


def _workbook_sheets(xlsx_path: str) -> set:
    """Return the set of sheet names in the workbook (empty set on read failure)."""
    try:
        return set(pd.ExcelFile(xlsx_path).sheet_names)
    except Exception as exc:  # unreadable / not an xlsx
        logger.error("Cannot read workbook %s: %s", xlsx_path, exc)
        return set()

MONTH_MAP = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}


def _parse_month(m: str) -> datetime:
    """Convert 'Apr-23' → datetime(2023, 4, 15)."""
    parts = str(m).split("-")
    mon = MONTH_MAP[parts[0]]
    year = 2000 + int(parts[1])
    return datetime(year, mon, 15)


def _fiscal_year(dt: datetime) -> str:
    if dt.month >= 4:
        return f"FY{dt.year}-{str(dt.year + 1)[2:]}"
    return f"FY{dt.year - 1}-{str(dt.year)[2:]}"


def _read_sheet(xlsx_path: str, sheet: str) -> pd.DataFrame:
    """Read a ClickRight sheet, skipping the blank row 0 and using row 1 as header."""
    df = pd.read_excel(xlsx_path, sheet_name=sheet, header=None)
    headers = df.iloc[1].tolist()
    data = df.iloc[2:].copy()
    data.columns = range(len(headers))
    clean_headers = []
    for i, h in enumerate(headers):
        if pd.isna(h):
            clean_headers.append(f"_col{i}")
        else:
            clean_headers.append(str(h).strip())
    data.columns = clean_headers
    if "_col0" in data.columns:
        data = data.drop(columns=["_col0"])
    return data.reset_index(drop=True)


# ─── Sales Register ─────────────────────────────────────────────────────────

def _build_sales_register(xlsx: str) -> pd.DataFrame:
    so = _read_sheet(xlsx, "Sales_Orders")
    rows = []
    for _, r in so.iterrows():
        dt = _parse_month(r["Month"])
        inv_val = float(r["Invoice Value"])
        qty = int(r["Qty"])
        up = float(r["Unit Price"])
        disc = float(r["Discount %"])
        is_disc_leak = str(r.get("Discount Leakage?", "")).strip().lower() == "yes"
        dq = "DISC_LEAK" if is_disc_leak else ""
        rows.append({
            "voucher_number": r["SO ID"],
            "date": dt.strftime("%Y-%m-%d"),
            "guid": "",
            "party_name": r["Distributor Name"],
            "gstin": "",
            "sku_id": "FG-MSE-001",
            "qty": qty,
            "unit_price": up,
            "base_amount": inv_val,
            "cgst": 0, "sgst": 0, "igst": 0,
            "total_amount": inv_val,
            "fiscal_year": _fiscal_year(dt),
            "dq_flag": dq,
        })
    return pd.DataFrame(rows)


# ─── Purchase Register ──────────────────────────────────────────────────────

def _build_vendor_sku_map(xlsx: str) -> dict:
    """Map Vendor ID → RM SKU ID using Vendors_Master part names + Products_BOM."""
    vendors = _read_sheet(xlsx, "Vendors_Master")
    products = _read_sheet(xlsx, "Products_BOM")
    rm_products = products[products["Type"].str.strip() == "Raw Material"]

    part_to_sku = {}
    for _, p in rm_products.iterrows():
        desc = str(p["Description"]).strip().lower()
        part_to_sku[desc] = p["SKU"]

    vendor_to_sku = {}
    part_keywords = {
        "Plastic Case": "RM-PLS-001",
        "Roller Mechanism": "RM-ROL-001",
        "PCB + IC": "RM-CIR-001",
        "LED Indicator": "RM-LED-001",
        "AA Battery": "RM-BAT-001",
    }
    for _, v in vendors.iterrows():
        part = str(v["Part Supplied"]).strip()
        if part in part_keywords:
            vendor_to_sku[v["Vendor ID"]] = part_keywords[part]
        else:
            vendor_to_sku[v["Vendor ID"]] = v["Vendor ID"]
    return vendor_to_sku


def _build_purchase_register(xlsx: str) -> pd.DataFrame:
    po = _read_sheet(xlsx, "Purchase_Orders")
    vendor_sku_map = _build_vendor_sku_map(xlsx)
    rows = []
    for _, r in po.iterrows():
        dt = _parse_month(r["Month"])
        po_val = float(r["PO Value"])
        planned = str(r.get("Planned?", "")).strip().upper()
        itc_blocked = False
        dq = ""
        if planned == "N":
            dq = "UNPLANNED"
        vendor_id = r["Vendor ID"]
        sku_id = vendor_sku_map.get(vendor_id, vendor_id)
        rows.append({
            "voucher_number": r["PO ID"],
            "date": dt.strftime("%Y-%m-%d"),
            "guid": "",
            "party_name_raw": r["Vendor Name"],
            "party_name": r["Vendor Name"],
            "sku_id": sku_id,
            "qty": int(r["Qty"]),
            "unit_price": float(r["Unit Rate"]),
            "base_amount": po_val,
            "cgst": 0, "sgst": 0, "igst": 0,
            "total_amount": po_val,
            "itc_blocked": itc_blocked,
            "fiscal_year": _fiscal_year(dt),
            "dq_flag": dq,
        })
    return pd.DataFrame(rows)


# ─── AR Aging ────────────────────────────────────────────────────────────────

def _build_ar_aging(xlsx: str) -> pd.DataFrame:
    ar = _read_sheet(xlsx, "AR_Receipts")

    # AR_Receipts has misaligned headers: actual columns are
    # AR ID, Month, Dist ID, Dist Name, Qty, UnitPrice, Disc%, InvoiceValue,
    # ActualDays, FinanceCost, Status
    # but header row names only the first 10 (with wrong labels at positions 5-8)
    cols = list(ar.columns)
    col_map = {}
    for i, c in enumerate(cols):
        if i == 0:
            col_map[c] = "ar_id"
        elif i == 1:
            col_map[c] = "month"
        elif i == 2:
            col_map[c] = "dist_id"
        elif i == 3:
            col_map[c] = "dist_name"
        elif i == 4:
            col_map[c] = "qty"
        elif i == 5:
            col_map[c] = "unit_price"
        elif i == 6:
            col_map[c] = "disc_pct"
        elif i == 7:
            col_map[c] = "invoice_value"
        elif i == 8:
            col_map[c] = "actual_days"
        elif i == 9:
            col_map[c] = "finance_cost"
        elif i == 10:
            col_map[c] = "status"
    ar = ar.rename(columns=col_map)

    rows = []
    for _, r in ar.iterrows():
        dt = _parse_month(r["month"])
        inv_amt = float(r["invoice_value"])
        actual_days = int(float(r["actual_days"]))
        status_raw = str(r.get("status", "Full")).strip()

        if status_raw == "Full":
            status = "Paid"
            received = inv_amt
            open_bal = 0.0
        elif status_raw == "Partial":
            status = "Open"
            received = inv_amt * 0.5
            open_bal = inv_amt - received
        else:
            status = "Open"
            received = 0.0
            open_bal = inv_amt

        if actual_days <= 30:
            bucket = "0-30"
        elif actual_days <= 60:
            bucket = "31-60"
        elif actual_days <= 90:
            bucket = "61-90"
        else:
            bucket = "90+"

        rows.append({
            "voucher_number": r["ar_id"],
            "date": dt.strftime("%Y-%m-%d"),
            "party_name": r["dist_name"],
            "gstin": "",
            "invoice_amount": inv_amt,
            "received_amount": received,
            "open_balance": round(open_bal, 2),
            "days_outstanding": actual_days,
            "aging_bucket": bucket,
            "status": status,
            "fiscal_year": _fiscal_year(dt),
            "dq_flag": "",
        })
    return pd.DataFrame(rows)


# ─── AP Aging ────────────────────────────────────────────────────────────────

def _build_ap_aging(xlsx: str) -> pd.DataFrame:
    ap = _read_sheet(xlsx, "AP_Payments")
    vendors = _read_sheet(xlsx, "Vendors_Master")
    credit_map = dict(zip(vendors["Vendor ID"], vendors["Credit Days"].astype(int)))

    rows = []
    for _, r in ap.iterrows():
        dt = _parse_month(r["Month"])
        inv_val = float(r["Invoice Value"])
        payment_terms = int(float(r["Payment Terms"]))
        mode = str(r["Mode"]).strip()

        if mode.lower() == "credit":
            status = "Paid"
            paid = inv_val
            open_bal = 0.0
            days = payment_terms
        else:
            status = "Paid"
            paid = inv_val
            open_bal = 0.0
            days = 0

        if days <= 30:
            bucket = "0-30"
        elif days <= 60:
            bucket = "31-60"
        elif days <= 90:
            bucket = "61-90"
        else:
            bucket = "90+"

        itc = str(r.get("ITC Status", "")).strip()
        dq = "ITC_BLOCKED" if itc.lower() == "blocked" else ""

        rows.append({
            "voucher_number": r["AP ID"],
            "date": dt.strftime("%Y-%m-%d"),
            "party_name": r["Vendor Name"],
            "invoice_amount": inv_val,
            "paid_amount": paid,
            "open_balance": round(open_bal, 2),
            "days_outstanding": days,
            "aging_bucket": bucket,
            "status": status,
            "fiscal_year": _fiscal_year(dt),
            "dq_flag": dq,
        })
    return pd.DataFrame(rows)


# ─── Inventory ───────────────────────────────────────────────────────────────

def _build_inventory(xlsx: str) -> pd.DataFrame:
    prod = _read_sheet(xlsx, "Products_BOM")
    rows = []
    for _, r in prod.iterrows():
        sku_type = str(r.get("Type", "")).strip()
        cost = r.get("Unit Cost", 0)
        if pd.isna(cost):
            cost = 0
        rows.append({
            "sku_id": r["SKU"],
            "name": r["Description"],
            "category": sku_type,
            "unit": "Pcs",
            "standard_cost": float(cost),
            "dq_flag": "",
        })
    return pd.DataFrame(rows)


# ─── Ledger ──────────────────────────────────────────────────────────────────

def _build_ledger(xlsx: str) -> pd.DataFrame:
    vendors = _read_sheet(xlsx, "Vendors_Master")
    dists = _read_sheet(xlsx, "Distributors_Master")

    rows = []
    for _, v in vendors.iterrows():
        rows.append({
            "party_name": v["Vendor Name"],
            "party_type": "Vendor",
            "gstin": "",
            "state": "",
            "country": "India",
            "dq_flag": "",
        })
    for _, d in dists.iterrows():
        rows.append({
            "party_name": d["Distributor Name"],
            "party_type": "Customer",
            "gstin": "",
            "state": d.get("City", ""),
            "country": "India",
            "dq_flag": "",
        })
    return pd.DataFrame(rows)


# ─── Scope Warnings ─────────────────────────────────────────────────────────

SCOPE_WARNINGS = [
    ("NO_GST_DETAIL",
     "No GST breakup (CGST/SGST/IGST) in the workbook. "
     "All GST columns set to 0; revenue = gross invoice value. "
     "TEV adjustments and ITC analysis will be inaccurate."),
    ("NO_CUSTOMER_TIERS",
     "No A/B/C tier classification for distributors. "
     "All customers treated as single tier; tier-DSO and tier-revenue "
     "panels will show a single group."),
    ("MONTHLY_NOT_TRANSACTIONAL",
     "Data is monthly aggregates, not individual transactions. "
     "Dates are synthetic (15th of each month). "
     "Daily DSO/DPO trends and intra-month analysis not available."),
    ("SINGLE_FG_SKU",
     "Only 1 finished-good SKU (FG-MSE-001). SKU profitability, "
     "negative CM, and zero-cost SKU panels will have minimal data."),
    ("NO_GSTIN",
     "No GSTIN for any party. DQ-4 (blank GSTIN) check will flag all."),
    ("NO_CUSTOMER_CREDIT_DAYS",
     "No per-customer credit terms in the workbook. "
     "Using distributor Avg Pay Days as a proxy; AR aging stages "
     "may not match actual terms."),
    ("AR_ALL_PAID",
     "All AR_Receipts show status Full/Partial — no truly open AR. "
     "AR aging snapshot and open receivables panels will be empty or "
     "show only partial-payment rows."),
    ("SINGLE_FISCAL_YEAR",
     "Only FY2023-24 (12 months). Year-over-year growth, multi-FY "
     "trends, and CCC/DIO comparisons will have no prior-year baseline."),
    ("NO_WIP_DAYS_DIRECT",
     "WIP days not directly available. Production_Log has scrap/wastage "
     "but no WIP valuation or days metric. WIP panels use production "
     "throughput as a proxy."),
]


# ─── Smart Reorder Inputs ──────────────────────────────────────────────────

def build_reorder_inputs(xlsx: str) -> dict:
    """Extract real vendor lead times, MOQs, RM stock, and consumption for Smart Reorder.

    Returns dict with keys: vendors, rm_skus, stock, purchases (as DataFrames).
    """
    vm = _read_sheet(xlsx, "Vendors_Master")
    bom = _read_sheet(xlsx, "Products_BOM")
    rm_stock = _read_sheet(xlsx, "RM_Stock")

    vendor_sku_map = _build_vendor_sku_map(xlsx)

    # Vendors: real lead time from Std Lead, real MOQ from Min Order Qty
    vendors = pd.DataFrame({
        "vendor_id": vm["Vendor ID"],
        "name": vm["Vendor Name"],
        "lead_time_days": vm["Std Lead"].astype(int),
        "min_order_qty": vm["Min Order Qty"].astype(int),
        "payment_terms_days": vm["Credit Days"].astype(int),
    })

    # RM SKUs from BOM
    rm_bom = bom[bom["Type"].str.strip() == "Raw Material"].copy()
    rm_skus = pd.DataFrame({
        "sku_id": rm_bom["SKU"].values,
        "name": rm_bom["Description"].values,
        "benchmark_price": rm_bom["Unit Cost"].astype(float).values,
    })

    # Stock on hand: latest closing qty, apportioned equally across 5 RM SKUs
    # (RM_Stock is aggregate — one RM unit per FG unit, 5 RM parts total)
    n_rm = len(rm_skus)
    latest_closing = int(rm_stock.iloc[-1]["Closing Qty"])
    per_sku_stock = latest_closing // n_rm

    stock = pd.DataFrame({
        "sku_id": rm_skus["sku_id"].values,
        "stock_on_hand": [per_sku_stock] * n_rm,
    })

    # Consumption: RM_Stock Issued Qty over 12 months, per SKU
    total_issued = int(rm_stock["Issued Qty"].sum())
    per_sku_issued = total_issued // n_rm
    days_span = 365  # 12 months

    # Build synthetic purchase rows so the agent can derive consumption
    purchase_rows = []
    for i, (_, sku_row) in enumerate(rm_skus.iterrows()):
        vid = vendors.iloc[i]["vendor_id"]
        for j, (_, rm_row) in enumerate(rm_stock.iterrows()):
            dt = _parse_month(rm_row["Month"])
            month_issued = int(rm_row["Issued Qty"]) // n_rm
            purchase_rows.append({
                "txn_id": f"PO-{sku_row['sku_id']}-{j:02d}",
                "po_date": dt.strftime("%Y-%m-%d"),
                "vendor_id": vid,
                "sku_id": sku_row["sku_id"],
                "qty": month_issued,
                "unit_price": float(sku_row["benchmark_price"]),
                "amount": month_issued * float(sku_row["benchmark_price"]),
                "gst_rate": 0.18,
                "amount_with_gst": month_issued * float(sku_row["benchmark_price"]) * 1.18,
                "itc_eligible": True,
                "is_emergency": False,
                "fiscal_year": _fiscal_year(dt),
            })
    purchases = pd.DataFrame(purchase_rows)

    return {
        "vendors": vendors,
        "rm_skus": rm_skus,
        "stock": stock,
        "purchases": purchases,
    }


# ─── Main ────────────────────────────────────────────────────────────────────

def ingest_excel(xlsx_path: str | Path, output_dir: str | Path) -> dict:
    """Ingest a ClickRight Excel workbook and write the 6 engine-compatible CSVs."""
    logging.basicConfig(level=logging.INFO, format="  %(message)s")
    xlsx_path = str(xlsx_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info("ClickRight Excel Ingestion Adapter")
    logger.info("Source: %s", xlsx_path)
    logger.info("Output: %s", output_dir)
    logger.info("")

    builders = {
        "sales_register": _build_sales_register,
        "purchase_register": _build_purchase_register,
        "ar_aging": _build_ar_aging,
        "ap_aging": _build_ap_aging,
        "inventory": _build_inventory,
        "ledger": _build_ledger,
    }

    scope = ScopeReport("excel_ingest", logger)

    # -- Hardening: detect a no-structure workbook up front --
    present = _workbook_sheets(xlsx_path)
    expected = set().union(*REQUIRED_SHEETS.values())
    if not (present & expected):
        scope.degraded(
            Code.XLS_NO_STRUCTURE,
            "Workbook does not match the expected ClickRight layout — none of the "
            f"required sheets {sorted(expected)} were found (present: {sorted(present)}). "
            "All 6 tables are written headers-only; re-export using the documented "
            "sheet layout to get real output.",
            affected=list(builders.keys()),
        )

    tables = {}
    for name, builder in builders.items():
        missing = [s for s in REQUIRED_SHEETS[name] if s not in present]
        if missing:
            df = pd.DataFrame(columns=STUB_SCHEMAS[name])
            if not scope.has(Code.XLS_NO_STRUCTURE):
                scope.degraded(
                    Code.XLS_SHEET_MISSING,
                    f"{name}: source sheet(s) {missing} absent — written headers-only.",
                    affected=[name],
                )
            logger.warning("  %s — STUB (missing sheets: %s)", name, missing)
        else:
            try:
                df = builder(xlsx_path)
                logger.info("  %s — %d rows, %d cols", name, len(df), len(df.columns))
            except Exception as exc:
                df = pd.DataFrame(columns=STUB_SCHEMAS[name])
                scope.degraded(
                    Code.XLS_SHEET_MISSING,
                    f"{name}: sheet(s) present but could not be parsed ({exc}). "
                    "Written headers-only.",
                    affected=[name],
                )
                logger.warning("  %s — STUB (parse error: %s)", name, exc)
        # Coerce any degenerate frame (0 columns) to a headers-only stub so the
        # CSV is always valid and engine-readable.
        if df is None or df.shape[1] == 0:
            df = pd.DataFrame(columns=STUB_SCHEMAS[name])
            if not scope.has(Code.XLS_NO_STRUCTURE):
                scope.degraded(
                    Code.XLS_SHEET_MISSING,
                    f"{name}: sheet present but yielded no usable columns — "
                    "written headers-only.",
                    affected=[name],
                )
        path = output_dir / f"{name}.csv"
        write_csv_verified(df, path)
        tables[name] = df

    if not scope.warnings:
        logger.info("")
        logger.info("=" * 60)
        logger.info("SCOPE WARNINGS — data gaps in ClickRight workbook")
        logger.info("=" * 60)
        for code, msg in SCOPE_WARNINGS:
            logger.info("  [%s] %s", code, msg)

    scope.log_summary()
    scope.write(output_dir)

    logger.info("")
    logger.info("Ingestion complete: 6 tables written to %s", output_dir)
    return tables


def main():
    parser = argparse.ArgumentParser(
        description="ClickRight Excel → 6-table engine schema adapter"
    )
    parser.add_argument("--xlsx", type=Path, required=True,
                        help="Path to clickright_sample_dataset.xlsx")
    parser.add_argument("--output-dir", type=Path, default=Path("clickright_output"),
                        help="Output directory (default: clickright_output/)")
    args = parser.parse_args()
    ingest_excel(args.xlsx, args.output_dir)


if __name__ == "__main__":
    main()
