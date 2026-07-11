"""
Acceptance test for the messy-workbook ingestion front-end.

Uses the real messy_hotel_books.xlsx (Hotel Blue Orchid) fixture. It proves:
  - normalize_workbook turns the messy sheets into canonical tables with REAL column
    names (no 'unnamed:_*'), amounts parsed to numbers, dates parsed to datetime;
  - `run` now DETECTS domain=hotel and detection count > 0 (it was 0 before ingestion),
    producing a report + cockpit without crashing.

The honest anomaly scorecard (which of the 6 planted anomalies are caught vs. still
need check-side work) lives in STATUS.md - this test asserts the ingestion + "0 -> some"
win, not a fake 6/6.
"""
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "messy_hotel_books.xlsx"

pytestmark = pytest.mark.skipif(not FIXTURE.exists(),
                                reason="messy_hotel_books.xlsx fixture not present")


def _norm():
    from ingest.__main__ import normalize_workbook, read_raw
    return normalize_workbook(read_raw(str(FIXTURE)))


def test_normalize_yields_canonical_tables():
    tables = _norm()
    # the messy sheets became canonical tables
    for name in ("sales_register", "purchase_register", "ledger", "ar_aging",
                 "vendor_master", "payroll", "daily_occupancy"):
        assert name in tables, f"missing canonical table {name}"
    # no leftover 'unnamed' / positional columns anywhere
    for name, df in tables.items():
        for col in df.columns:
            assert "unnamed" not in str(col).lower(), f"{name} has unmapped column {col}"


def test_amounts_numeric_and_dates_parsed():
    tables = _norm()
    sr = tables["sales_register"]
    assert pd.api.types.is_numeric_dtype(sr["amount"])       # "Rs ..." -> number
    assert pd.api.types.is_datetime64_any_dtype(sr["date"])  # mixed formats -> datetime
    assert sr["amount"].notna().sum() > 200                  # values actually parsed
    pr = tables["purchase_register"]
    assert pd.api.types.is_numeric_dtype(pr["amount"])       # "Amont (Rs)" typo mapped + parsed
    # the re-pasted header row partway down Purchases was dropped
    assert pr["voucher_number"].astype(str).str.lower().eq("voucher no").sum() == 0


def test_duplicate_voucher_rows_survive_ingestion():
    # anomaly 1: the appended exact-duplicate rows must remain (dedup is a CHECK's job)
    tables = _norm()
    pr = tables["purchase_register"]
    dup = pr["voucher_number"].astype(str).value_counts()
    assert (dup > 1).any(), "duplicate vouchers were lost in ingestion"


def test_run_detects_hotel_and_finds_anomalies(tmp_path):
    from run.__main__ import run
    manifest = run(str(FIXTURE), out_dir=str(tmp_path / "runs"), cockpit=True)
    run_dir = Path(manifest["run_dir"])
    assert manifest["domain"] == "hotel"
    # ingestion stage recorded
    assert any(s["stage"] == "ingestion" and s["status"] == "ok"
               for s in manifest["stages"])
    # detection went from 0 to > 0
    det = next(s for s in manifest["stages"] if s["stage"] == "detection")
    assert det["status"] == "ok"
    assert det["detail"]["detected"] >= 5      # was 0 before ingestion+fallbacks
    # artifacts produced, no crash
    assert (run_dir / "leaks.json").exists()
    assert (run_dir / "ingest_report.txt").exists()
    assert (run_dir / "diagnostic.pdf").exists()
    assert (run_dir / "cockpit.html").exists()


def test_specific_anomalies_caught(tmp_path):
    """Honest, concrete: the duplicate-payment (S1) and receivables-DSO (S4) anomalies
    are caught once ingestion works. Others are documented gaps in STATUS.md."""
    from packs.registry import run_checks
    tables = _norm()
    res = {r["id"]: r for r in run_checks("hotel", tables)}
    assert res["S1"]["detected"] is True          # anomaly 1: duplicate vendor payments
    assert res["S1"]["value"] >= 1
    assert res["S4"]["detected"] is True          # anomaly 3: chronic late payer -> high DSO
    # newly closed gaps (strict fallbacks; synthetic paths untouched):
    assert res["S2"]["detected"] is True          # anomaly 2: split-name vendor
    assert "Balaji" in (res["S2"].get("evidence") or "")
    assert res["S3"]["detected"] is True          # anomaly 5: ghost attendance / full pay
    assert "Suresh" in (res["S3"].get("evidence") or "")
    assert res["H1"]["detected"] is True          # anomaly 4: F&B cost ratio high (by name)
    assert res["H4"]["detected"] is True          # anomaly 6: outsized absolute-Rs discount
    # a clean count: all six anomaly checks now fire
    assert sum(1 for r in res.values() if r.get("detected")) >= 6
