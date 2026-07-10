"""
hotel_run - one-command, hardened hotel diagnostic pipeline.

Runs the whole hotel vertical as a single deployable command, into a fresh
timestamped run folder:

    1. Deterministic packs detection (domain=hotel) + validation vs the Hidden
       Answer Key.
    2. Each predictive model whose required sheet is present (read-only, separate
       from the deterministic numbers): dso_risk, demand_forecast, no_show.
    3. Branded diagnostic PDF (reuses hotel_report.build).
    4. manifest.json (what ran, what was skipped and why, output paths, headline
       numbers) + a one-screen summary.

Design rule: EVERY stage degrades gracefully. A missing sheet/column, too-few
rows, a missing answer key, or a model that raises is recorded as a SKIP/ERROR in
the manifest and the run continues. The only hard failure is an unreadable/absent/
non-xlsx workbook (clear one-line error, exit 1). The run always emits a manifest.

This module REUSES existing code by importing it; it never reimplements detection,
a model, or the report. ASCII only.

Run:  python -m hotel_run --workbook hotel_dataset.xlsx [--out-dir runs_hotel]
"""
from __future__ import annotations

import argparse
import contextlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from packs.registry import run_checks
from packs.validation import validate_results

# Predictive model entry points (read-only layer). sklearn is imported lazily
# inside each main(), so importing these modules is cheap and safe.
from predictive.dso_risk.__main__ import main as dso_main
from predictive.demand_forecast.__main__ import main as demand_main
from predictive.no_show.__main__ import main as no_show_main


class HotelRunInputError(Exception):
    """Raised only for a workbook that is absent / not .xlsx / unreadable."""


# ── helpers ───────────────────────────────────────────────────────────────────

def _allocate_run_dir(out_dir: str | Path, case: str = "hotel",
                      when: datetime | None = None) -> Path:
    """Fresh out_dir/<case>_<ts>/ folder; same-second collisions get a -2/-3 suffix."""
    ts = (when or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", str(case)).strip("-") or "run"
    root = Path(out_dir)
    run_dir = root / f"{safe}_{ts}"
    n = 2
    while run_dir.exists():
        run_dir = root / f"{safe}_{ts}-{n}"
        n += 1
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def _load_sheets(workbook: str) -> dict:
    """Read every sheet, or raise HotelRunInputError with a clear one-line reason."""
    p = Path(workbook)
    if not p.exists():
        raise HotelRunInputError(f"workbook not found: {workbook}")
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        raise HotelRunInputError(f"not an .xlsx workbook: {workbook}")
    try:
        return pd.read_excel(p, sheet_name=None)
    except Exception as exc:                       # unreadable / corrupt / not a real xlsx
        raise HotelRunInputError(f"could not read workbook {workbook}: {exc}") from exc


# Columns that must be numeric wherever they appear across the hotel sheets.
_NUMERIC_FIELDS = {
    "amount", "base_amount", "gross_amount", "gst_amount", "days_to_pay",
    "room_nights", "adr", "deposit_paid", "discount_pct", "approved_discount_pct",
    "billed_amount", "bill_amount", "revenue_posted", "posted_revenue",
    "cash_recorded", "occupancy_pct", "rooms_available", "rooms_sold", "revpar",
    "lead_time_days", "open_balance", "invoice_amount", "debit", "credit",
    "monthly_salary",
}


def _coerce_numeric_cells(raw: dict) -> dict:
    """Ingest-boundary guard. Where a known-numeric column arrived as text with
    noise (e.g. 'Rs 1,200', '1,200.00', '12%'), strip the noise and coerce to a
    number so detection is not silently fed zeros. Purely defensive: numeric
    columns, and every non-numeric column (names, dates, free text), are left
    untouched. Idempotent on clean data (numeric dtypes are skipped)."""
    cleaned = {}
    for name, df in raw.items():
        d = df.copy()
        for c in list(d.columns):
            key = str(c).strip().lower().replace(" ", "_").replace("-", "_")
            if key in _NUMERIC_FIELDS and d[c].dtype == object:
                stripped = d[c].astype(str).str.replace(r"[^0-9.\-]", "", regex=True)
                d[c] = pd.to_numeric(stripped, errors="coerce")
        cleaned[name] = d
    return cleaned


def _lc(raw: dict) -> dict:
    return {str(k).strip().lower(): v for k, v in raw.items()}


def _cols(df: pd.DataFrame) -> set:
    return {str(c).strip().lower().replace(" ", "_").replace("-", "_") for c in df.columns}


def _has_answer_key(raw: dict) -> bool:
    return any(any(w in str(k).lower() for w in ("answer", "hidden", "ground"))
               for k in raw)


def _run_model(stage: str, model_main, workbook: str, run_dir: Path,
               out_name: str) -> dict:
    """Call a predictive model's main() with its stdout captured to a log file.
    Any SystemExit/Exception becomes a recorded ERROR, never a crash."""
    csv_path = run_dir / out_name
    log_path = run_dir / f"{stage}.log"
    try:
        with open(log_path, "w", encoding="utf-8") as fh, contextlib.redirect_stdout(fh):
            model_main(workbook, out=str(csv_path))
    except SystemExit as exc:                      # model's own insufficient-data guard
        return {"stage": stage, "status": "skipped",
                "reason": f"model guard triggered (exit {exc.code})",
                "outputs": [], "log": log_path.name}
    except Exception as exc:                        # anything unexpected -> record, continue
        return {"stage": stage, "status": "error",
                "reason": f"{type(exc).__name__}: {exc}",
                "outputs": [], "log": log_path.name}
    if csv_path.exists():
        return {"stage": stage, "status": "ok",
                "outputs": [csv_path.name], "log": log_path.name}
    return {"stage": stage, "status": "ok",
            "reason": "ran, produced no ranked rows (nothing to score)",
            "outputs": [], "log": log_path.name}


# ── stages ────────────────────────────────────────────────────────────────────

def _stage_detection(raw: dict, run_dir: Path) -> dict:
    try:
        results = run_checks("hotel", raw)
    except Exception as exc:
        return {"stage": "detection", "status": "error",
                "reason": f"{type(exc).__name__}: {exc}", "outputs": []}
    (run_dir / "leaks.json").write_text(
        json.dumps(results, indent=2, default=str), encoding="utf-8")
    detected = [r for r in results if r.get("detected")]
    total = float(sum((r.get("annual_impact_inr") or 0) for r in detected))

    detail = {"checks_run": len(results), "detected": len(detected),
              "total_leakage_inr": round(total, 0)}
    outputs = ["leaks.json"]

    if _has_answer_key(raw):
        try:
            all_pass, rows, uncovered = validate_results(raw, results)
            vrows = [{"check_id": r.check_id, "status": r.status,
                      "name": r.name, "note": r.note} for r in rows]
            n_pass = sum(1 for r in rows if r.status == "PASS")
            (run_dir / "validation.json").write_text(
                json.dumps({"validated": True, "all_pass": all_pass,
                            "pass": n_pass, "total": len(rows),
                            "rows": vrows, "uncovered": uncovered},
                           indent=2, default=str), encoding="utf-8")
            outputs.append("validation.json")
            detail["validation"] = f"{n_pass}/{len(rows)} {'PASS' if all_pass else 'FAIL'}"
        except Exception as exc:
            detail["validation"] = f"validation error: {type(exc).__name__}"
    else:
        detail["validation"] = "not validated (no Hidden Answer Key sheet)"
        (run_dir / "validation.json").write_text(
            json.dumps({"validated": False,
                        "reason": "no Hidden Answer Key sheet"}, indent=2),
            encoding="utf-8")
        outputs.append("validation.json")

    return {"stage": "detection", "status": "ok", "outputs": outputs, "detail": detail}


def _gate_dso(sheets_lc: dict) -> str | None:
    df = sheets_lc.get("sales_register")
    if df is None:
        return "no sales_register sheet"
    need = {"payment_date", "days_to_pay", "channel", "customer_id",
            "amount", "invoice_date", "invoice_no"}
    missing = need - _cols(df)
    if missing:
        return f"sales_register missing column(s): {', '.join(sorted(missing))}"
    d = df.copy()
    d.columns = [str(c).strip().lower() for c in d.columns]
    settled = d[(d["channel"].astype(str).str.lower() != "walk-in")
                & d["payment_date"].notna()]
    if len(settled) < 30:
        return f"only {len(settled)} settled invoices (need >= 30 to train)"
    return None


def _gate_demand(sheets_lc: dict) -> str | None:
    df = sheets_lc.get("daily_occupancy")
    if df is None:
        return "no daily_occupancy sheet"
    missing = {"date", "occupancy_pct"} - _cols(df)
    if missing:
        return f"daily_occupancy missing column(s): {', '.join(sorted(missing))}"
    if len(df) < 120:
        return f"only {len(df)} daily rows (need >= 120 to forecast)"
    return None


def _gate_no_show(sheets_lc: dict) -> str | None:
    df = sheets_lc.get("bookings")
    if df is None:
        return "no bookings sheet"
    need = {"booking_id", "booking_date", "arrival_date", "lead_time_days",
            "channel", "room_nights", "adr", "deposit_paid", "status"}
    missing = need - _cols(df)
    if missing:
        return f"bookings missing column(s): {', '.join(sorted(missing))}"
    d = df.copy()
    d.columns = [str(c).strip().lower() for c in d.columns]
    non_walkin = d[d["channel"].astype(str).str.lower() != "walk-in"]
    if len(non_walkin) < 30:
        return f"only {len(non_walkin)} non-walk-in bookings (need >= 30)"
    return None


def _stage_model(stage: str, gate, model_main, sheets_lc: dict,
                 workbook: str, run_dir: Path, out_name: str) -> dict:
    reason = gate(sheets_lc)
    if reason is not None:
        return {"stage": stage, "status": "skipped", "reason": reason, "outputs": []}
    return _run_model(stage, model_main, workbook, run_dir, out_name)


def _stage_report(workbook: str, run_dir: Path,
                  num_detected: int | None = None) -> dict:
    pdf_path = run_dir / "hotel_diagnostic.pdf"
    if num_detected == 0:
        return {"stage": "report_pdf", "status": "skipped",
                "reason": "no findings detected - diagnostic PDF not generated",
                "outputs": []}
    try:
        from hotel_report import build as build_report   # lazy: reportlab is optional
    except Exception as exc:
        return {"stage": "report_pdf", "status": "skipped",
                "reason": f"report deps unavailable: {type(exc).__name__}", "outputs": []}
    try:
        build_report(workbook, str(pdf_path))
    except Exception as exc:
        return {"stage": "report_pdf", "status": "error",
                "reason": f"{type(exc).__name__}: {exc}", "outputs": []}
    if pdf_path.exists():
        return {"stage": "report_pdf", "status": "ok",
                "outputs": [pdf_path.name]}
    return {"stage": "report_pdf", "status": "error",
            "reason": "build returned but no PDF on disk", "outputs": []}


# ── orchestration ─────────────────────────────────────────────────────────────

def run(workbook: str, out_dir: str = "runs_hotel") -> dict:
    """Execute the full pipeline. Returns the manifest dict. Raises
    HotelRunInputError only for an absent/unreadable/non-xlsx workbook."""
    raw = _load_sheets(workbook)               # hard-fail point (before a run dir exists)
    raw = _coerce_numeric_cells(raw)           # ingest guard: money-like text -> numbers
    sheets_lc = _lc(raw)
    run_dir = _allocate_run_dir(out_dir)
    started = datetime.now()

    detection = _stage_detection(raw, run_dir)
    num_detected = detection.get("detail", {}).get("detected")
    stages = [
        detection,
        _stage_model("dso_risk", _gate_dso, dso_main, sheets_lc, workbook,
                     run_dir, "dso_priority.csv"),
        _stage_model("demand_forecast", _gate_demand, demand_main, sheets_lc,
                     workbook, run_dir, "demand_forecast.csv"),
        _stage_model("no_show", _gate_no_show, no_show_main, sheets_lc, workbook,
                     run_dir, "no_show_priority.csv"),
        _stage_report(workbook, run_dir, num_detected),
    ]

    det = next((s for s in stages if s["stage"] == "detection"), {})
    det_detail = det.get("detail", {})
    models_run = [s["stage"] for s in stages
                  if s["stage"] in ("dso_risk", "demand_forecast", "no_show")
                  and s["status"] == "ok"]
    models_skipped = [s["stage"] for s in stages
                      if s["stage"] in ("dso_risk", "demand_forecast", "no_show")
                      and s["status"] != "ok"]

    manifest = {
        "workbook": str(workbook),
        "run_dir": str(run_dir),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "stages": stages,
        "headline": {
            "leaks_detected": det_detail.get("detected"),
            "total_leakage_inr": det_detail.get("total_leakage_inr"),
            "validation": det_detail.get("validation"),
            "models_run": models_run,
            "models_skipped": models_skipped,
        },
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    return manifest


def _print_summary(manifest: dict) -> None:
    icon = {"ok": "[ok]", "skipped": "[skip]", "error": "[ERR]"}
    hd = manifest["headline"]
    print("=" * 72)
    print(f"HOTEL RUN COMPLETE  -  {manifest['run_dir']}")
    print("=" * 72)
    print(f"Workbook: {manifest['workbook']}")
    print("-" * 72)
    for s in manifest["stages"]:
        line = f"  {icon.get(s['status'], '[?]'):6} {s['stage']:16} {s['status']}"
        if s.get("reason"):
            line += f"  -  {s['reason']}"
        elif s.get("detail", {}).get("validation"):
            line += f"  -  detected {s['detail'].get('detected')}, " \
                    f"validation {s['detail'].get('validation')}"
        if s.get("outputs"):
            line += f"   -> {', '.join(s['outputs'])}"
        print(line)
    print("-" * 72)
    leaks = hd.get("leaks_detected")
    total = hd.get("total_leakage_inr") or 0
    print(f"Leaks detected: {leaks if leaks is not None else 'n/a'}  |  "
          f"total exposure: Rs {float(total):,.0f}  |  validation: {hd.get('validation')}")
    print(f"Models run: {', '.join(hd['models_run']) or 'none'}"
          + (f"  |  skipped: {', '.join(hd['models_skipped'])}" if hd["models_skipped"] else ""))
    print(f"Manifest: {Path(manifest['run_dir']) / 'manifest.json'}")
    print("=" * 72)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="hotel_run", description="One-command hardened hotel diagnostic pipeline")
    ap.add_argument("--workbook", required=True, help="Hotel workbook (.xlsx)")
    ap.add_argument("--out-dir", default="runs_hotel",
                    help="Root folder for timestamped run dirs (default: runs_hotel)")
    ap.add_argument("--cockpit", action="store_true",
                    help="Also render a one-screen cockpit.html into the run folder")
    args = ap.parse_args(argv)
    try:
        manifest = run(args.workbook, args.out_dir)
    except HotelRunInputError as exc:
        print(f"ERROR: {exc}")
        return 1
    _print_summary(manifest)
    if args.cockpit:
        # Additive, best-effort: a cockpit failure never fails a good run.
        try:
            from hotel_cockpit.__main__ import build_cockpit
            cpath = build_cockpit(manifest["run_dir"])
            print(f"Cockpit written: {cpath}")
        except Exception as exc:
            print(f"WARNING: cockpit not generated: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
