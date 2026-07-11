"""
ingest - robust front-end that turns a real, messy hotel workbook into the canonical
tables the detection packs expect.

`normalize_workbook(raw)` takes a dict of HEADER-LESS sheet frames (read with
header=None so nothing is lost) and, per sheet:
  1. HEADER DETECTION  - find the true header row (skip title/subtitle/blank rows),
     re-key columns from it, drop rows above it, drop fully-blank rows and any
     re-pasted header rows (a duplicated header partway down the sheet).
  2. SHEET MAPPING     - fuzzy/keyword-map the real sheet name to a canonical table
     (Sales Register->sales_register, Purchases->purchase_register, GL->ledger,
     Debtors Ageing->ar_aging, Vendor Master->vendor_master, Payroll Summary->payroll,
     Room Statistics->daily_occupancy).
  3. COLUMN MAPPING    - alias-map messy labels to canonical fields per table
     (Amont/Amount (Rs)->amount, Voucher No->voucher_number, Guest / Party Name->
     party_name, Bank Acct No->bank_account, Days Outstanding->days_outstanding, ...).
  4. TYPE COERCION     - "Rs 1,20,000" / "Rs45,000.00" / plain strings -> numbers;
     the several date formats -> datetime; strip trailing spaces.

It never crashes on an unmappable sheet - that sheet is dropped with a report note.
This module is only invoked when the raw sheet names are NOT already canonical, so it
is a no-op for the synthetic pipeline. ASCII only.

Run:  python -m ingest --workbook messy_hotel_books.xlsx
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

import pandas as pd

logger = logging.getLogger("ingest")

# ── sheet-name -> canonical table (keyword scoring) ───────────────────────────
SHEET_KEYWORDS = {
    "daily_occupancy": ["room statistic", "occupancy", "room stats", "adr", "revpar"],
    "sales_register": ["sales register", "sales", "revenue", "room sales", "bookings"],
    "purchase_register": ["purchase", "vendor bill", "accounts payable", "ap register",
                          "expenses"],
    "ledger": ["general ledger", "ledger", "gl", "journal", "day book", "voucher"],
    "ar_aging": ["debtor", "ageing", "aging", "receivable", "ar aging", "outstanding"],
    "vendor_master": ["vendor master", "vendor list", "supplier", "vendors"],
    "payroll": ["payroll", "salary", "wages", "attendance", "employee"],
}

# ── canonical field -> accepted messy labels (lowercased, normalised) ─────────
COLUMN_ALIASES = {
    "sales_register": {
        "date": ["date", "invoice date", "bill date", "txn date"],
        "bill_no": ["bill no", "invoice no", "voucher no", "bill number"],
        "party_name": ["guest / party name", "guest name", "party name",
                       "customer name", "guest", "customer"],
        "room_charge": ["rate (rs)", "room charge", "rate", "room rate"],
        "discount_amount": ["discount (rs)", "discount", "disc"],
        "fnb_amount": ["f&b amount", "fnb amount", "food & beverage", "f&b"],
        "gst": ["gst", "tax", "gst amount"],
        "room_nights": ["room nights", "nights"],
        "amount": ["amount (rs)", "amount", "net amount", "total", "gross amount"],
    },
    "purchase_register": {
        "date": ["date", "bill date", "po date", "voucher date"],
        "voucher_number": ["voucher no", "bill no", "invoice no", "voucher number"],
        "vendor_name": ["vendor name", "supplier name", "party name", "vendor"],
        "category": ["category", "expense head", "type"],
        "description": ["description", "narration", "particulars"],
        "amount": ["amont (rs)", "amount (rs)", "amount", "value", "net amount"],
        "payment_mode": ["payment mode", "mode"],
        "paid": ["paid?", "paid", "status"],
    },
    "ledger": {
        "date": ["date", "voucher date"],
        "voucher_number": ["voucher no", "voucher number", "jv no"],
        "account": ["ledger acct", "ledger account", "account", "ledger", "gl account"],
        "account_name": ["ledger acct", "ledger account", "account name", "ledger"],
        "narration": ["narration", "particulars", "description"],
        "debit": ["debit", "dr", "debit amount"],
        "credit": ["credit", "cr", "credit amount"],
    },
    "ar_aging": {
        "party_name": ["party name", "customer name", "debtor name", "guest / party name",
                       "customer"],
        "invoice_date": ["invoice date", "date", "bill date"],
        "amount": ["invoice amount", "amount", "outstanding", "balance", "open balance"],
        "days_outstanding": ["days outstanding", "days overdue", "ageing days", "days"],
    },
    "vendor_master": {
        "vendor_id": ["vendor name", "vendor id", "supplier name", "vendor"],
        "vendor_name": ["vendor name", "supplier name", "vendor"],
        "category": ["category", "type"],
        "gstin": ["gstin", "gst no", "gst number"],
        "bank_account": ["bank acct no", "bank account", "bank a/c", "account number",
                         "bank ac", "acct no"],
    },
    "payroll": {
        "month": ["month", "period"],
        "employee_name": ["employee name", "name", "employee"],
        "designation": ["designation", "role", "department"],
        "days_present": ["days present", "present days", "attendance days"],
        "gross": ["gross", "gross salary", "gross pay"],
        "deductions": ["deductions", "deduction"],
        "net_paid": ["net paid", "net pay", "net salary", "take home"],
    },
    "daily_occupancy": {
        "date": ["month", "date", "period"],
        "rooms_available": ["rooms available", "available rooms"],
        "rooms_sold": ["rooms sold", "sold rooms"],
        "occupancy_pct": ["occupancy %", "occupancy", "occ %", "occupancy pct"],
        "adr": ["adr (rs)", "adr", "average daily rate"],
        "revpar": ["revpar (rs)", "revpar"],
    },
}

# canonical columns that should be numeric / dates (for coercion)
NUMERIC_FIELDS = {
    "amount", "room_charge", "discount_amount", "fnb_amount", "gst", "room_nights",
    "debit", "credit", "days_outstanding", "days_present", "gross", "deductions",
    "net_paid", "rooms_available", "rooms_sold", "occupancy_pct", "adr", "revpar",
}
DATE_FIELDS = {"date", "invoice_date"}


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s).strip().lower()).replace(" ", " ")


# ── header detection ──────────────────────────────────────────────────────────

def _is_label(v) -> bool:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return False
    s = str(v).strip()
    if not s or len(s) > 45:
        return False
    # a label is text, not a pure number
    try:
        float(s.replace(",", "").replace("Rs", "").replace("₹", "").strip())
        return False
    except ValueError:
        return True


def _find_header_row(df: pd.DataFrame, scan: int = 15) -> int | None:
    """Return the index of the most likely header row, or None."""
    n = len(df)
    best = None
    for i in range(min(scan, n)):
        row = list(df.iloc[i])
        labels = sum(1 for v in row if _is_label(v))
        nonnull = sum(1 for v in row if v is not None and not (isinstance(v, float) and pd.isna(v)))
        if labels < 3 or labels < 0.5 * max(nonnull, 1):
            continue
        # the following non-blank row should look like data (populated)
        nxt = None
        for j in range(i + 1, min(i + 4, n)):
            r2 = list(df.iloc[j])
            if any(v is not None and not (isinstance(v, float) and pd.isna(v)) for v in r2):
                nxt = r2
                break
        if nxt is None:
            continue
        filled = sum(1 for v in nxt if v is not None and not (isinstance(v, float) and pd.isna(v)))
        if filled >= max(2, 0.4 * labels):
            best = i
            break
    return best


def _promote_header(df: pd.DataFrame) -> pd.DataFrame | None:
    h = _find_header_row(df)
    if h is None:
        return None
    header = [_norm(v) for v in df.iloc[h]]
    body = df.iloc[h + 1:].copy()
    body.columns = [c if c else f"col_{k}" for k, c in enumerate(header)]
    # drop fully-blank rows and any re-pasted header rows
    header_sig = tuple(header)
    keep = []
    for _, r in body.iterrows():
        vals = [("" if pd.isna(v) else str(v)).strip() for v in r]
        if not any(vals):
            keep.append(False)
            continue
        if tuple(_norm(v) for v in r) == header_sig:      # duplicated header re-paste
            keep.append(False)
            continue
        keep.append(True)
    body = body[keep].reset_index(drop=True)
    return body


# ── mapping ───────────────────────────────────────────────────────────────────

def _map_sheet(name: str) -> str | None:
    ln = _norm(name)
    best, best_score = None, 0
    for canon, kws in SHEET_KEYWORDS.items():
        score = 0
        for kw in kws:
            if kw == ln:
                score = max(score, 3)
            elif re.search(rf"\b{re.escape(kw)}\b", ln):
                score = max(score, 2)
            elif kw in ln:
                score = max(score, 1)
        if score > best_score:
            best, best_score = canon, score
    return best if best_score > 0 else None


def _map_columns(df: pd.DataFrame, canon_table: str) -> tuple[pd.DataFrame, dict]:
    aliases = COLUMN_ALIASES.get(canon_table, {})
    src_cols = {_norm(c): c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    mapping = {}
    used = set()
    for canon_field, names in aliases.items():
        for want in names:
            if want in src_cols and src_cols[want] not in used:
                src = src_cols[want]
                out[canon_field] = df[src].values
                mapping[canon_field] = str(src)
                used.add(src)
                break
    return out, mapping


# ── type coercion ─────────────────────────────────────────────────────────────

_MONEY_RE = re.compile(r"[^0-9.\-]")


def _to_number(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return series
    cleaned = series.astype(str).str.replace(_MONEY_RE, "", regex=True)
    return pd.to_numeric(cleaned, errors="coerce")


def _to_datetime(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return series
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")               # mixed formats -> per-element parse
        return pd.to_datetime(series, errors="coerce", dayfirst=True)


def _coerce(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        if col in NUMERIC_FIELDS:
            df[col] = _to_number(df[col])
        elif col in DATE_FIELDS:
            df[col] = _to_datetime(df[col])
        elif df[col].dtype == object:
            df[col] = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
    return df


# ── public API ────────────────────────────────────────────────────────────────

def _normalize(raw: dict) -> tuple[dict, list]:
    tables: dict[str, pd.DataFrame] = {}
    report: list[str] = []
    for sheet_name, df in raw.items():
        try:
            if df is None or df.empty:
                report.append(f"[skip] '{sheet_name}': empty")
                continue
            canon = _map_sheet(sheet_name)
            if canon is None:
                report.append(f"[skip] '{sheet_name}': no canonical match")
                continue
            body = _promote_header(df)
            if body is None or body.empty:
                report.append(f"[skip] '{sheet_name}' -> {canon}: no header row found")
                continue
            mapped, colmap = _map_columns(body, canon)
            if mapped.shape[1] == 0:
                report.append(f"[skip] '{sheet_name}' -> {canon}: no columns mapped")
                continue
            mapped = _coerce(mapped)
            if canon in tables:                       # merge if two sheets map to one table
                tables[canon] = pd.concat([tables[canon], mapped], ignore_index=True)
            else:
                tables[canon] = mapped
            report.append(f"[ok]   '{sheet_name}' -> {canon}  ({len(mapped)} rows); "
                          f"cols: {colmap}")
        except Exception as exc:                      # never crash on one bad sheet
            report.append(f"[skip] '{sheet_name}': error {type(exc).__name__}: {exc}")
    return tables, report


def normalize_workbook(raw: dict) -> dict:
    """Return {canonical_table: DataFrame}. `raw` is a dict of header-less sheet
    frames (pd.read_excel(sheet_name=None, header=None)). Never raises."""
    tables, report = _normalize(raw)
    for line in report:
        logger.info("%s", line)
    return tables


def normalize_workbook_with_report(raw: dict) -> tuple[dict, list]:
    return _normalize(raw)


def read_raw(workbook: str) -> dict:
    """Read every sheet header-less so header detection can find the true header."""
    return pd.read_excel(workbook, sheet_name=None, header=None)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ingest",
                                 description="Normalise a messy workbook into canonical tables")
    ap.add_argument("--workbook", required=True)
    args = ap.parse_args(argv)
    tables, report = _normalize(read_raw(args.workbook))
    print("=" * 72)
    print(f"INGEST MAPPING REPORT - {args.workbook}")
    print("=" * 72)
    for line in report:
        print(line)
    print("-" * 72)
    print(f"Canonical tables produced: {', '.join(sorted(tables)) or 'none'}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
