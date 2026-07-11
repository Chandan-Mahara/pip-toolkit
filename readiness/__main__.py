"""
readiness - deterministic data-readiness report for the predictive layer.

It answers, for a client workbook: detection is live TODAY; which of the three
predictive models can run now, and exactly what data to start capturing to unlock the
rest. Pandas only - NO ML, NO LLM, NO business-number computation. It inspects the
PRESENCE and SHAPE of data (sheet + column names, row counts), never the values.

The model requirements below are copied from each model's own _load()/main() gate (the
source of truth), not invented:
  - dso_risk        : sheet `sales_register` with payment_date, days_to_pay, channel,
                      customer_id, amount, invoice_date, invoice_no; >= 30 settled
                      (non-walk-in, paid) invoices.
  - demand_forecast : sheet `daily_occupancy` with date, occupancy_pct; >= 120 rows.
  - no_show         : sheet `bookings` with booking_id, booking_date, arrival_date,
                      lead_time_days, channel, room_nights, adr, deposit_paid, status;
                      >= 30 non-walk-in bookings.

Workbook loading reuses the ingestion front-end (ingest.normalize_workbook) exactly as
`run` does, so messy real books are assessed on their canonical tables. Client-safe:
the report contains only sheet/column names and counts - no PII, no raw rows.

Run:  python -m readiness --workbook <file> [--out readiness.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from hotel_run.__main__ import HotelRunInputError, _load_sheets, _coerce_numeric_cells
from packs.registry import detect_domain, run_checks, checks_for


# ── model requirements (verbatim from the model gates) ────────────────────────

def _dso_settled(df: pd.DataFrame) -> int:
    if "channel" not in df.columns or "payment_date" not in df.columns:
        return 0
    non_walkin = df[df["channel"].astype(str).str.lower() != "walk-in"]
    return int(non_walkin["payment_date"].notna().sum())


def _non_walkin(df: pd.DataFrame) -> int:
    if "channel" not in df.columns:
        return len(df)
    return int((df["channel"].astype(str).str.lower() != "walk-in").sum())


MODELS = [
    {
        "model": "dso_risk",
        "sheet": "sales_register",
        "columns": ["payment_date", "days_to_pay", "channel", "customer_id",
                    "amount", "invoice_date", "invoice_no"],
        "min_rows": (30, "settled (paid, non-walk-in) invoices", _dso_settled),
        "to_enable": ("start recording invoice payment dates (payment_date) on each "
                      "sale, with the customer and channel, so paid-vs-open and "
                      "days-to-pay can be derived"),
    },
    {
        "model": "demand_forecast",
        "sheet": "daily_occupancy",
        "columns": ["date", "occupancy_pct"],
        "min_rows": (120, "daily occupancy rows", len),
        "to_enable": ("capture DAILY occupancy (a date + occupancy %) - at least about "
                      "four months of daily rows, not monthly summaries"),
    },
    {
        "model": "no_show",
        "sheet": "bookings",
        "columns": ["booking_id", "booking_date", "arrival_date", "lead_time_days",
                    "channel", "room_nights", "adr", "deposit_paid", "status"],
        "min_rows": (30, "non-walk-in bookings", _non_walkin),
        "to_enable": ("add a bookings/reservations export with a booking status column "
                      "(checked-in / cancelled / no-show), lead time and deposit flag"),
    },
]


def _norm(s: str) -> str:
    return str(s).strip().lower().replace(" ", "_").replace("-", "_")


def _tables_lc(tables: dict) -> dict:
    return {_norm(k): v for k, v in tables.items()}


def _cols(df: pd.DataFrame) -> set:
    return {_norm(c) for c in df.columns}


# ── loading (mirrors run) ─────────────────────────────────────────────────────

def _load_tables(workbook: str) -> tuple[dict, str]:
    """Return (tables, domain). Reuses the ingestion front-end when the raw sheet
    names do not map to a known domain, exactly like `run`. Raises HotelRunInputError
    only for an absent/unreadable/non-xlsx workbook (a directory of CSVs is allowed)."""
    p = Path(workbook)
    if not p.exists():
        raise HotelRunInputError(f"workbook/source not found: {workbook}")
    if p.is_dir():
        from engine.ratio_engine import load_tables
        try:
            t = load_tables(p, p)
            return t, detect_domain(t)
        except Exception as exc:
            raise HotelRunInputError(f"could not load table directory: {exc}") from exc
    raw = _coerce_numeric_cells(_load_sheets(str(p)))     # raises on corrupt/non-xlsx
    domain = detect_domain(raw)
    if domain not in ("hotel", "manufacturing"):
        try:
            from ingest.__main__ import normalize_workbook, read_raw
            norm = normalize_workbook(read_raw(str(p)))
            if detect_domain(norm) in ("hotel", "manufacturing"):
                return norm, detect_domain(norm)
        except Exception:
            pass
    return raw, domain


# ── the assessment ────────────────────────────────────────────────────────────

def _assess_model(spec: dict, tables_lc: dict) -> dict:
    sheet = spec["sheet"]
    df = tables_lc.get(sheet)
    present, missing = {}, []
    can_run = True

    if df is None:
        missing.append(f"sheet '{sheet}'")
        can_run = False
        cols_present = []
    else:
        have = _cols(df)
        cols_present = [c for c in spec["columns"] if c in have]
        cols_missing = [c for c in spec["columns"] if c not in have]
        present["sheet"] = sheet
        present["columns_present"] = cols_present
        for c in cols_missing:
            missing.append(f"{sheet}.{c}")
        if cols_missing:
            can_run = False
        # row threshold (only meaningful when the sheet exists)
        need, desc, fn = spec["min_rows"]
        try:
            have_rows = int(fn(df))
        except Exception:
            have_rows = 0
        present["rows"] = have_rows
        present["rows_required"] = need
        if have_rows < need:
            missing.append(f">= {need} {desc} (have {have_rows})")
            can_run = False

    return {
        "model": spec["model"],
        "can_run": can_run,
        "present": present,
        "missing": missing,
        "to_enable": None if can_run else spec["to_enable"],
    }


def _assess_detection(tables: dict, domain: str) -> dict:
    if domain not in ("hotel", "manufacturing"):
        return {"domain": domain, "findings": 0, "fired": [], "clear": [],
                "skipped": [], "note": "domain not detected; detection not run"}
    results = run_checks(domain, tables)          # read-only: we only read detected/ids
    by_id = {r["id"]: r for r in results}
    all_ids = [c.id for c in checks_for(domain)]
    fired = sorted(i for i, r in by_id.items() if r.get("detected"))
    clear = sorted(i for i, r in by_id.items() if not r.get("detected"))
    skipped = sorted(i for i in all_ids if i not in by_id)     # returned None (scope)
    return {"domain": domain, "findings": len(fired), "fired": fired,
            "clear": clear, "skipped": skipped}


def assess_readiness(workbook: str) -> dict:
    tables, domain = _load_tables(workbook)
    tables_lc = _tables_lc(tables)
    models = [_assess_model(spec, tables_lc) for spec in MODELS]
    can = sum(1 for m in models if m["can_run"])
    return {
        "workbook": str(Path(workbook).name),
        "domain": domain,
        "detection": _assess_detection(tables, domain),
        "prediction": {
            "models_can_run": can,
            "models_total": len(models),
            "models": models,
        },
    }


def _print_summary(report: dict) -> None:
    det = report["detection"]
    pred = report["prediction"]
    print("=" * 72)
    print(f"DATA READINESS  -  {report['workbook']}  (domain: {report['domain']})")
    print("=" * 72)
    print(f"Detection: live today ({det['findings']} finding(s) fired"
          + (f"; {len(det['skipped'])} check(s) skipped for missing data"
             if det.get('skipped') else "") + ").")
    print(f"Prediction: {pred['models_can_run']}/{pred['models_total']} models can run now.")
    print("-" * 72)
    for m in pred["models"]:
        mark = "[ready]" if m["can_run"] else "[blocked]"
        print(f"  {mark:9} {m['model']}")
        if not m["can_run"]:
            print(f"            missing: {', '.join(m['missing'])}")
            print(f"            to enable: {m['to_enable']}")
    blocked = [m for m in pred["models"] if not m["can_run"]]
    if blocked:
        print("-" * 72)
        print("To unlock the remaining model(s), capture:")
        for m in blocked:
            print(f"  - {m['model']}: {m['to_enable']}")
    print("=" * 72)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="readiness",
        description="Deterministic data-readiness report for the predictive layer")
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", default=None, help="Write the JSON report to this path")
    args = ap.parse_args(argv)
    try:
        report = assess_readiness(args.workbook)
    except HotelRunInputError as exc:
        print(f"ERROR: {exc}")
        return 1
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, default=str),
                                  encoding="utf-8")
    _print_summary(report)
    if args.out:
        print(f"JSON written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
