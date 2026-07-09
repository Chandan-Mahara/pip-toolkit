"""
CLI for additive domain packs.

Usage:
    python -m packs --domain hotel --workbook hotel.xlsx
    python -m packs --domain hotel --workbook hotel.xlsx --validate
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from packs.base import normalize_columns
from packs.registry import run_checks
from packs.validation import validate_results


def load_workbook_tables(path: Path) -> dict[str, pd.DataFrame]:
    raw = pd.read_excel(path, sheet_name=None)
    tables = {}
    for name, df in raw.items():
        key = str(name).strip().lower().replace(" ", "_")
        tables[key] = normalize_columns(df)
    return tables


def print_report(domain: str, workbook: Path, results: list[dict]) -> None:
    detected = [r for r in results if r.get("detected")]
    total = sum(float(r.get("annual_impact_inr") or 0) for r in detected)
    print("=" * 74)
    print(f"{domain.upper()} LEAK DETECTION - {workbook}")
    print("=" * 74)
    for result in results:
        mark = "[!] DETECTED" if result.get("detected") else "[ ] clear"
        print(f"[{result['id']}] {mark}  {result['name']}")
        print(
            f"      {result['metric']}: {result.get('value')}   |   "
            f"impact: Rs {float(result.get('annual_impact_inr') or 0):,.0f}   |   "
            f"RAG: {result.get('rag')}"
        )
        if result.get("evidence"):
            print(f"      evidence: {result['evidence']}")
        if result.get("note"):
            print(f"      note: {result['note']}")
    print("-" * 74)
    print(f"Detected {len(detected)} / {len(results)} checks   |   total quantified leakage: Rs {total:,.0f}")
    print("=" * 74)


def print_validation(rows, uncovered) -> None:
    icon = {"PASS": "[PASS]", "FAIL": "[FAIL]", "WARN": "[WARN]"}
    print("=" * 74)
    print("PACK VALIDATION")
    print("=" * 74)
    for row in rows:
        print(f"{icon.get(row.status, '[INFO]')} [{row.check_id}] {row.status:4}  {row.name}")
        print(f"        {row.note}")
    if uncovered:
        print("-" * 74)
        print("Key mentions IDs no built check covers:")
        print(f"     {', '.join(sorted(set(uncovered)))[:200]}")
    print("=" * 74)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PIP domain-pack leak checks")
    parser.add_argument("--domain", required=True, help="Domain name, e.g. hotel")
    parser.add_argument("--workbook", type=Path, required=True, help="Workbook to inspect")
    parser.add_argument("--validate", action="store_true", help="Validate against Hidden Answer Key sheet")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text report")
    args = parser.parse_args(argv)

    tables = load_workbook_tables(args.workbook)
    results = run_checks(args.domain, tables)

    if args.json:
        print(json.dumps(results, indent=2, default=str))
    else:
        print_report(args.domain, args.workbook, results)

    if args.validate:
        ok, rows, uncovered = validate_results(tables, results)
        print_validation(rows, uncovered)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
