"""
CLI for the orchestration layer.

Run a diagnosis (artefacts bundled into a fresh runs/<CASE>_<ts>/ folder):
    python -m orchestrator --case ACME01 --workbook book.xlsx --auto-map --report out.pdf
    python -m orchestrator --case ACME01 --ratios engine_output/ratios.json --no-llm

Query past runs (reads the runs/index.db written by successful runs):
    python -m orchestrator runs --list
    python -m orchestrator runs --filter "leakage_pct>5"
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # pragma: no cover - older interpreters / non-tty
    pass

from orchestrator import DiagnosticOrchestrator, CaseContext
from orchestrator import run_store


def _run_cli(argv):
    p = argparse.ArgumentParser(prog="orchestrator", description="PIP diagnostic orchestrator")
    p.add_argument("--case", required=True, help="Case id")
    p.add_argument("--input-dir", type=Path, default=None)
    p.add_argument("--extractor-dir", type=Path, default=None)
    p.add_argument("--clean-dir", type=Path, default=None)
    p.add_argument("--ratios", type=Path, default=None)
    p.add_argument("--report", type=Path, default=None)
    p.add_argument("--workbook", type=Path, default=None,
                   help="Any .xlsx to diagnose via the general ingestion layer")
    p.add_argument("--mapping", type=Path, default=None,
                   help="Approved mapping spec for the workbook")
    p.add_argument("--auto-map", action="store_true",
                   help="Infer the mapping automatically (saved to mappings/ for review)")
    p.add_argument("--audit", type=Path, default=None, help="Path to write audit log JSON")
    p.add_argument("--runs-root", type=Path, default=Path("runs"),
                   help="Where per-run folders + index.db live (default: runs/)")
    p.add_argument("--no-bundle", action="store_true",
                   help="Do not create a per-run folder (write to the paths given)")
    p.add_argument("--company", default=None)
    p.add_argument("--period", default=None)
    p.add_argument("--no-llm", action="store_true", help="Deterministic; ignore any LLM key")
    p.add_argument("--no-report", action="store_true", help="Skip report drafting")
    p.add_argument("--approved", action="store_true", help="Grant human approval")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="  %(message)s")

    ctx = CaseContext(
        case_id=args.case, input_dir=args.input_dir, extractor_dir=args.extractor_dir,
        clean_dir=args.clean_dir, ratios_path=args.ratios, report_path=args.report,
        workbook_path=args.workbook, mapping_path=args.mapping, auto_map=args.auto_map,
        audit_path=args.audit, company=args.company, period=args.period,
        runs_root=None if args.no_bundle else args.runs_root,
        use_llm=not args.no_llm, draft_report=not args.no_report, approved=args.approved,
    )
    result = DiagnosticOrchestrator().run(ctx)

    print("\n" + "=" * 70)
    print(f"CASE {result.case_id}  →  {result.status.value.upper()}  "
          f"(path={result.path.value if result.path else '—'}, "
          f"phase={result.final_phase.value})")
    print("=" * 70)
    print(result.message)
    if result.findings:
        print(f"\nFindings ({len(result.findings)}):")
        for f in result.findings:
            print(f"  {f['id']:5} {f['name']}")
    if result.run_dir:
        print(f"\nRun folder: {result.run_dir}")
    if result.report_path:
        print(f"Report: {result.report_path}")
    if result.critique and result.critique.plausibility_flags:
        print("\nPlausibility flags (need human review):")
        for fl in result.critique.plausibility_flags:
            print(f"  - {fl.detail}")


def _runs_cli(argv):
    p = argparse.ArgumentParser(prog="orchestrator runs",
                                description="List / query indexed runs")
    p.add_argument("--list", action="store_true", help="List all runs (default)")
    p.add_argument("--filter", default=None,
                   help="Single expression, e.g. \"leakage_pct>5\" or \"case_id=ACME01\"")
    p.add_argument("--runs-root", type=Path, default=Path("runs"))
    args = p.parse_args(argv)

    db = Path(args.runs_root) / run_store.INDEX_DB_NAME
    try:
        rows = run_store.list_runs(db, where=args.filter)
    except ValueError as exc:
        raise SystemExit(f"Bad --filter: {exc}")

    if not rows:
        print(f"No runs in {db}" + (f" matching {args.filter!r}" if args.filter else ""))
        return
    hdr = f"{'case':<14} {'timestamp':<20} {'revenue':>16} {'leakage':>14} {'%rev':>7} {'find':>4}  run_dir"
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        rev = f"{r['annual_revenue']:,.0f}" if r['annual_revenue'] is not None else "-"
        leak = f"{r['total_leakage']:,.0f}" if r['total_leakage'] is not None else "-"
        pct = f"{r['leakage_pct']:.2f}" if r['leakage_pct'] is not None else "-"
        print(f"{r['case_id']:<14} {r['timestamp']:<20} {rev:>16} {leak:>14} "
              f"{pct:>7} {r['num_findings']:>4}  {r['run_dir']}")


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "runs":
        _runs_cli(argv[1:])
    else:
        _run_cli(argv)


if __name__ == "__main__":
    main()
