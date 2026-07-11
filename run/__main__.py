"""
run - ONE domain-agnostic entry point for the PIP toolkit.

Auto-detects the domain from the input tables and runs the right detection +
predictive + outputs, so a single command serves hotel AND manufacturing:

    python -m run --workbook <file-or-dir> [--out-dir runs] [--cockpit]

  - hotel         : a single .xlsx workbook.
  - manufacturing : a directory of the standard CSV tables (extractor + clean),
                    loaded via the engine's read-only loader.

It reuses existing modules by IMPORT and never duplicates detection / model / report
/ cockpit logic:
  - detection + validation  -> packs.registry.run_checks / packs.validation
  - domain detection        -> packs.registry.detect_domain
  - predictive models       -> predictive.* (per-domain map; skipped gracefully)
  - report / cockpit        -> hotel_report.build / hotel_cockpit.build_cockpit
                               (both take a domain-appropriate title/subtitle)
  - stage plumbing          -> hotel_run's generic helpers (gates, model runner, run dir)

Hardening matches hotel_run: an absent/unreadable/non-xlsx source or an undetectable
domain is the only hard failure (one-line error, exit 1); a missing sheet/table/model is
recorded as a SKIP with a reason and the run always finishes and emits a manifest.
ASCII only.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from packs.registry import run_checks, detect_domain
from packs.validation import validate_results

# Reuse hotel_run's generic (domain-neutral) plumbing - no logic is reimplemented here.
from hotel_run.__main__ import (
    HotelRunInputError, _allocate_run_dir, _load_sheets, _coerce_numeric_cells,
    _lc, _has_answer_key, _stage_model, _gate_dso, _gate_demand, _gate_no_show,
)
from predictive.dso_risk.__main__ import main as dso_main
from predictive.demand_forecast.__main__ import main as demand_main
from predictive.no_show.__main__ import main as no_show_main
from hotel_report import build as build_report
from hotel_cockpit.__main__ import build_cockpit

# Per-domain branding: (pdf_title, pdf_subtitle, cockpit_title, cockpit_unit).
DOMAIN_BRAND = {
    "hotel": ("Profitability Diagnostic",
              "AIAEI Hospitality Unit  -  30-room hotel  -  FY2026",
              "Profitability Cockpit",
              "AIAEI Hospitality Unit  -  30-room hotel  -  FY2026"),
    "manufacturing": ("Manufacturing Profitability Diagnostic",
                      "Prakash Engineering Components Pvt Ltd  -  FY2024-26",
                      "Manufacturing Profitability Cockpit",
                      "Prakash Engineering Components Pvt Ltd"),
}

# Per-domain predictive models: (stage, gate, model_main, out_csv). Empty = none yet.
DOMAIN_MODELS = {
    "hotel": [
        ("dso_risk", _gate_dso, dso_main, "dso_priority.csv"),
        ("demand_forecast", _gate_demand, demand_main, "demand_forecast.csv"),
        ("no_show", _gate_no_show, no_show_main, "no_show_priority.csv"),
    ],
    "manufacturing": [],
}


# ── loading + domain detection ────────────────────────────────────────────────

def _load_tables(workbook: str) -> dict:
    """Load the table set from an .xlsx (hotel) or a directory of CSVs
    (manufacturing). Raises HotelRunInputError on an absent/unreadable/wrong input."""
    p = Path(workbook)
    if not p.exists():
        raise HotelRunInputError(f"workbook/source not found: {workbook}")
    if p.is_dir():
        try:
            from engine.ratio_engine import load_tables
            return load_tables(p, p)          # manufacturing extractor+clean layout
        except Exception as exc:
            raise HotelRunInputError(
                f"could not load table directory {workbook}: {exc}") from exc
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        raise HotelRunInputError(
            f"not an .xlsx workbook or a table directory: {workbook}")
    raw = _load_sheets(str(p))                # raises HotelRunInputError on corrupt xlsx
    return _coerce_numeric_cells(raw)


# ── stages (domain-aware glue over imported logic) ────────────────────────────

def _stage_detection(domain: str, tables: dict, run_dir: Path,
                     benchmarks=None) -> dict:
    try:
        results = run_checks(domain, tables, benchmarks)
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

    if _has_answer_key(tables):
        try:
            all_pass, rows, uncovered = validate_results(tables, results)
            vrows = [{"check_id": r.check_id, "status": r.status,
                      "name": r.name, "note": r.note} for r in rows]
            n_pass = sum(1 for r in rows if r.status == "PASS")
            (run_dir / "validation.json").write_text(
                json.dumps({"validated": True, "all_pass": all_pass, "pass": n_pass,
                            "total": len(rows), "rows": vrows, "uncovered": uncovered},
                           indent=2, default=str), encoding="utf-8")
            outputs.append("validation.json")
            detail["validation"] = f"{n_pass}/{len(rows)} {'PASS' if all_pass else 'FAIL'}"
        except Exception as exc:
            detail["validation"] = f"validation error: {type(exc).__name__}"
    else:
        detail["validation"] = "not validated (no answer key)"
        (run_dir / "validation.json").write_text(
            json.dumps({"validated": False, "reason": "no answer key"}, indent=2),
            encoding="utf-8")
        outputs.append("validation.json")

    return {"stage": "detection", "status": "ok", "outputs": outputs, "detail": detail}


def _stage_report(domain: str, workbook: str, tables: dict, run_dir: Path,
                  title: str, subtitle: str, num_detected, benchmarks=None) -> dict:
    pdf_path = run_dir / "diagnostic.pdf"
    if num_detected == 0:
        return {"stage": "report_pdf", "status": "skipped",
                "reason": "no findings detected - diagnostic PDF not generated",
                "outputs": []}
    try:
        build_report(str(workbook), str(pdf_path), domain=domain,
                     title=title, subtitle=subtitle, tables=tables,
                     benchmarks=benchmarks)
    except Exception as exc:
        return {"stage": "report_pdf", "status": "error",
                "reason": f"{type(exc).__name__}: {exc}", "outputs": []}
    if pdf_path.exists():
        return {"stage": "report_pdf", "status": "ok", "outputs": [pdf_path.name]}
    return {"stage": "report_pdf", "status": "error",
            "reason": "build returned but no PDF on disk", "outputs": []}


# ── orchestration ─────────────────────────────────────────────────────────────

def run(workbook: str, out_dir: str = "runs", cockpit: bool = False,
        benchmarks=None) -> dict:
    """Detect the domain and run the right pipeline. Returns the manifest dict.
    Raises HotelRunInputError only for a bad input or an undetectable domain."""
    tables = _load_tables(workbook)                       # hard-fail point
    domain = detect_domain(tables)

    # If the raw sheets do not map to a known domain (a real, messy workbook), run
    # them through the ingestion front-end and re-detect. This branch is NEVER taken
    # for already-canonical synthetic data (hotel .xlsx / manufacturing dir), so it
    # is a strict no-op there.
    ingest_report = None
    p = Path(workbook)
    if domain not in DOMAIN_BRAND and p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            from ingest.__main__ import normalize_workbook_with_report, read_raw
            norm, ingest_report = normalize_workbook_with_report(read_raw(str(p)))
            d2 = detect_domain(norm)
            if d2 in DOMAIN_BRAND:
                tables, domain = norm, d2
        except Exception as exc:                          # ingestion must never crash the run
            ingest_report = [f"[error] ingestion failed: {type(exc).__name__}: {exc}"]

    if domain not in DOMAIN_BRAND:
        raise HotelRunInputError(
            "could not detect domain (no hotel or manufacturing tables found)")

    run_dir = _allocate_run_dir(out_dir, case=domain)
    started = datetime.now()
    pdf_title, pdf_sub, cp_title, cp_unit = DOMAIN_BRAND[domain]

    stages = []
    if ingest_report is not None:
        (run_dir / "ingest_report.txt").write_text("\n".join(ingest_report),
                                                    encoding="utf-8")
        mapped = sum(1 for line in ingest_report if line.startswith("[ok]"))
        stages.append({"stage": "ingestion", "status": "ok",
                       "reason": f"normalised messy workbook: {mapped} sheet(s) mapped",
                       "outputs": ["ingest_report.txt"]})

    detection = _stage_detection(domain, tables, run_dir, benchmarks)
    num_detected = detection.get("detail", {}).get("detected")
    stages.append(detection)

    sheets_lc = _lc(tables)
    models = DOMAIN_MODELS[domain]
    if models:
        for stage_name, gate, model_main, out_csv in models:
            stages.append(_stage_model(stage_name, gate, model_main, sheets_lc,
                                       str(workbook), run_dir, out_csv))
    else:
        stages.append({"stage": "predictive", "status": "skipped",
                       "reason": f"no predictive models registered for domain "
                                 f"'{domain}'", "outputs": []})

    stages.append(_stage_report(domain, workbook, tables, run_dir,
                                pdf_title, pdf_sub, num_detected, benchmarks))

    if cockpit:
        try:
            cpath = build_cockpit(run_dir, run_dir / "cockpit.html",
                                  title=cp_title, unit=cp_unit)
            stages.append({"stage": "cockpit", "status": "ok",
                           "outputs": [Path(cpath).name]})
        except Exception as exc:
            stages.append({"stage": "cockpit", "status": "error",
                           "reason": f"{type(exc).__name__}: {exc}", "outputs": []})

    model_stages = {m[0] for m in models}
    models_run = [s["stage"] for s in stages
                  if s["stage"] in model_stages and s["status"] == "ok"]
    models_skipped = [s["stage"] for s in stages
                      if s["stage"] in model_stages and s["status"] != "ok"]

    det_detail = detection.get("detail", {})
    manifest = {
        "domain": domain,
        "workbook": str(workbook),
        "benchmarks": str(benchmarks) if benchmarks else None,
        "run_dir": str(run_dir),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "stages": stages,
        "headline": {
            "domain": domain,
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
    print(f"RUN COMPLETE  ({manifest['domain'].upper()})  -  {manifest['run_dir']}")
    print("=" * 72)
    print(f"Source: {manifest['workbook']}")
    print("-" * 72)
    for s in manifest["stages"]:
        line = f"  {icon.get(s['status'], '[?]'):6} {s['stage']:16} {s['status']}"
        if s.get("reason"):
            line += f"  -  {s['reason']}"
        elif s.get("detail", {}).get("validation"):
            line += (f"  -  detected {s['detail'].get('detected')}, "
                     f"validation {s['detail'].get('validation')}")
        if s.get("outputs"):
            line += f"   -> {', '.join(s['outputs'])}"
        print(line)
    print("-" * 72)
    total = hd.get("total_leakage_inr") or 0
    print(f"Domain: {hd.get('domain')}  |  leaks detected: {hd.get('leaks_detected')}  |  "
          f"exposure: Rs {float(total):,.0f}  |  validation: {hd.get('validation')}")
    print(f"Models run: {', '.join(hd['models_run']) or 'none'}"
          + (f"  |  skipped: {', '.join(hd['models_skipped'])}" if hd["models_skipped"] else ""))
    print(f"Manifest: {Path(manifest['run_dir']) / 'manifest.json'}")
    print("=" * 72)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="run",
        description="One domain-agnostic entry point (auto-detects hotel vs manufacturing)")
    ap.add_argument("--workbook", required=True,
                    help="An .xlsx workbook (hotel) or a directory of CSV tables (manufacturing)")
    ap.add_argument("--out-dir", default="runs", help="Root folder for run dirs (default: runs)")
    ap.add_argument("--cockpit", action="store_true",
                    help="Also render a one-screen cockpit.html into the run folder")
    ap.add_argument("--benchmarks", default=None,
                    help="Optional per-client benchmarks YAML overlaid on the defaults")
    args = ap.parse_args(argv)
    try:
        manifest = run(args.workbook, args.out_dir, cockpit=args.cockpit,
                       benchmarks=args.benchmarks)
    except HotelRunInputError as exc:
        print(f"ERROR: {exc}")
        return 1
    _print_summary(manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
