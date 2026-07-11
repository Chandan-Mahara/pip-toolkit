"""
tests/messy/make_messy.py - realistic messy-workbook generator for stress testing.

Given ONE clean hotel workbook, write a set of variants into a target directory,
each injecting a SINGLE realistic real-world defect while keeping the rest of the
workbook clean, so a failure is isolable to that defect. Used by
tests/test_hotel_run_messy.py to prove the hotel pipeline degrades gracefully.

Variants:
    v1_missing_sheets   only ledger + sales_register present
    v2_renamed_sheets   sales_register -> "Sales", ledger -> "GL"
    v3_no_amount        sales_register without the `amount` column
    v3_no_payment_date  sales_register without the `payment_date` column
    v4_wrong_types      dates as text; amounts as "Rs 1,200.00"; days_to_pay as text
    v5_dirty_rows       scattered blanks, fully-blank rows, exact duplicate rows
    v6_junk_structure   a stray title row above the headers + an extra unnamed column
    v7_empty_sheets     every sheet present with headers only, zero data rows
    v8_corrupt          a truncated / non-xlsx file

ASCII only. Standalone (pandas/numpy only).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def _write(path: Path, sheets: dict) -> Path:
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        for name, df in sheets.items():
            # Excel caps sheet names at 31 chars.
            df.to_excel(w, sheet_name=str(name)[:31], index=False)
    return path


def make_messy(clean_path: str, out_dir: str, slim: bool = False) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    clean = pd.read_excel(clean_path, sheet_name=None)
    if slim:
        # Test-speed only: trim the row-heavy, model-driving sheets (columns and
        # structure preserved) so the predictive stages run fast. Ledger and
        # sales_register stay full so detection remains realistic.
        if "bookings" in clean and len(clean["bookings"]) > 200:
            clean["bookings"] = clean["bookings"].head(200).copy()
        if "daily_occupancy" in clean and len(clean["daily_occupancy"]) > 200:
            clean["daily_occupancy"] = clean["daily_occupancy"].head(200).copy()
    paths: dict[str, Path] = {}

    # V1 - missing sheets: keep only ledger + sales_register.
    v1 = {k: clean[k].copy() for k in ("ledger", "sales_register") if k in clean}
    paths["v1_missing_sheets"] = _write(out / "v1_missing_sheets.xlsx", v1)

    # V2 - renamed sheets: rename the two the pipeline relies on.
    v2 = {}
    for name, df in clean.items():
        if name == "sales_register":
            v2["Sales"] = df.copy()
        elif name == "ledger":
            v2["GL"] = df.copy()
        else:
            v2[name] = df.copy()
    paths["v2_renamed_sheets"] = _write(out / "v2_renamed_sheets.xlsx", v2)

    # V3a - missing key column: sales_register without `amount`.
    v3a = {k: v.copy() for k, v in clean.items()}
    v3a["sales_register"] = v3a["sales_register"].drop(columns=["amount"], errors="ignore")
    paths["v3_no_amount"] = _write(out / "v3_no_amount.xlsx", v3a)

    # V3b - missing key column: sales_register without `payment_date`.
    v3b = {k: v.copy() for k, v in clean.items()}
    v3b["sales_register"] = v3b["sales_register"].drop(columns=["payment_date"], errors="ignore")
    paths["v3_no_payment_date"] = _write(out / "v3_no_payment_date.xlsx", v3b)

    # V4 - wrong types: text dates, money-formatted amounts, text numeric column.
    v4 = {k: v.copy() for k, v in clean.items()}
    sr = v4["sales_register"]
    sr["amount"] = sr["amount"].map(lambda v: f"Rs {float(v):,.2f}")
    sr["invoice_date"] = sr["invoice_date"].astype(str)
    if "days_to_pay" in sr.columns:
        sr["days_to_pay"] = sr["days_to_pay"].map(
            lambda v: "" if pd.isna(v) else str(v))
    v4["sales_register"] = sr
    paths["v4_wrong_types"] = _write(out / "v4_wrong_types.xlsx", v4)

    # V5 - dirty rows: scattered NaN, fully-blank rows, exact duplicate rows.
    v5 = {k: v.copy() for k, v in clean.items()}
    sr = v5["sales_register"].reset_index(drop=True)
    for i in range(0, len(sr), 30):                 # scatter blank cells
        sr.loc[i, "customer_name"] = np.nan
    blanks = pd.DataFrame([{c: np.nan for c in sr.columns}] * 4)
    dups = sr.head(6).copy()                        # exact duplicate rows
    v5["sales_register"] = pd.concat([sr, blanks, dups], ignore_index=True)
    paths["v5_dirty_rows"] = _write(out / "v5_dirty_rows.xlsx", v5)

    # V6 - junk structure: stray title row above headers + an extra unnamed column.
    v6 = {k: v.copy() for k, v in clean.items()}
    sr = v6["sales_register"].copy()
    sr[""] = np.nan                                 # extra unnamed column
    v6_path = out / "v6_junk_structure.xlsx"
    with pd.ExcelWriter(v6_path, engine="openpyxl") as w:
        for name, df in v6.items():
            if name == "sales_register":
                continue
            df.to_excel(w, sheet_name=str(name)[:31], index=False)
        sr.to_excel(w, sheet_name="sales_register", index=False, startrow=1)
        w.sheets["sales_register"]["A1"] = "AIAEI HOTEL - SALES REGISTER (CONFIDENTIAL)"
    paths["v6_junk_structure"] = v6_path

    # V7 - empty sheets: headers only, zero data rows.
    v7 = {k: v.iloc[0:0].copy() for k, v in clean.items()}
    paths["v7_empty_sheets"] = _write(out / "v7_empty_sheets.xlsx", v7)

    # V8 - corrupt: a truncated, non-xlsx byte blob with an .xlsx name.
    v8 = out / "v8_corrupt.xlsx"
    v8.write_bytes(b"PK\x03\x04 this is not a valid workbook \x00\x01\x02 truncated")
    paths["v8_corrupt"] = v8

    return {k: str(v) for k, v in paths.items()}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Generate messy workbook variants")
    ap.add_argument("--clean", required=True, help="Path to a clean hotel workbook")
    ap.add_argument("--out-dir", default="messy_variants")
    ap.add_argument("--slim", action="store_true",
                    help="Trim model-driving sheets for fast tests")
    a = ap.parse_args()
    made = make_messy(a.clean, a.out_dir, slim=a.slim)
    for name, path in made.items():
        print(f"{name:22s} -> {path}")
