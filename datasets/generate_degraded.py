"""
datasets/generate_degraded.py — build the 4 edge-case fixtures (Oct Wk 3-4)

Derives degraded fixtures from the standard training data so the hardened tools
can be demonstrated producing useful partial output with scope warnings:

  datasets/degraded/no_sku/        Tally XML with tally_stock_items.xml removed
  datasets/degraded/short_history/ extractor-schema CSVs trimmed to ~4 months
  datasets/degraded/tally9/        Tally XML tagged with a legacy version marker
  datasets/degraded/no_structure/  a workbook that is NOT the ClickRight layout

Usage:
    python datasets/generate_degraded.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MESSY = ROOT / "datasets" / "messy"
EXTRACTED = ROOT / "extractor_output"
OUT = ROOT / "datasets" / "degraded"

SHORT_MONTHS_DAYS = 120  # ~4 months


def build_no_sku(dst: Path) -> None:
    """Copy the messy Tally export but drop the stock-item master."""
    dst.mkdir(parents=True, exist_ok=True)
    for f in MESSY.glob("*.xml"):
        if "stock_items" in f.name:
            continue
        shutil.copy(f, dst / f.name)


def build_tally9(dst: Path) -> None:
    """Copy the messy export and inject a legacy Tally 9 version marker."""
    dst.mkdir(parents=True, exist_ok=True)
    for f in MESSY.glob("*.xml"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        # Insert a legacy marker the sniffer recognises, after the XML declaration
        # so the document stays well-formed.
        marker = "<!-- Exported from Tally 9 Release 9 -->\n"
        if text.lstrip().startswith("<?xml"):
            i = text.find("?>")
            text = text[:i + 2] + "\n" + marker + text[i + 2:]
        else:
            text = marker + text
        (dst / f.name).write_text(text, encoding="utf-8")


def build_short_history(dst: Path) -> None:
    """Trim extractor-schema CSVs to the first ~4 months; keep masters intact."""
    dst.mkdir(parents=True, exist_ok=True)
    for name in ["sales_register", "purchase_register", "ar_aging", "ap_aging"]:
        df = pd.read_csv(EXTRACTED / f"{name}.csv", parse_dates=["date"])
        cutoff = df["date"].min() + pd.Timedelta(days=SHORT_MONTHS_DAYS)
        df[df["date"] < cutoff].to_csv(dst / f"{name}.csv", index=False)
    for name in ["ledger", "inventory"]:
        shutil.copy(EXTRACTED / f"{name}.csv", dst / f"{name}.csv")


def build_no_structure(dst: Path) -> None:
    """Write a workbook with none of the expected ClickRight sheet names."""
    dst.mkdir(parents=True, exist_ok=True)
    path = dst / "no_structure.xlsx"
    with pd.ExcelWriter(path) as w:
        pd.DataFrame({"col_a": [1, 2, 3], "col_b": ["x", "y", "z"]}).to_excel(
            w, sheet_name="RandomExport", index=False)
        pd.DataFrame({"note": ["free-form data, unknown layout"]}).to_excel(
            w, sheet_name="Sheet2", index=False)


def main() -> None:
    if not EXTRACTED.exists():
        raise SystemExit(
            "extractor_output/ not found — run the extractor on datasets/messy/ "
            "first so the short-history fixture can be derived from it.")
    build_no_sku(OUT / "no_sku")
    build_tally9(OUT / "tally9")
    build_short_history(OUT / "short_history")
    build_no_structure(OUT / "no_structure")
    print(f"Degraded fixtures written under {OUT}/")


if __name__ == "__main__":
    main()
