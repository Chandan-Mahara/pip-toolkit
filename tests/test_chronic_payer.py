"""
Tests for H5 "Chronic Late Payer (per-customer)" - the hotel-pack check that names the
individual chronically-overdue customers behind S4's aggregate DSO.

Locked contracts proven here:
  1. Synthetic hotel is UNCHANGED (H5 returns None -> still 8/8 = Rs 3,132,402).
  2. Messy fixture: H5 fires and NAMES Zenith with rupees trapped (under an FA-realistic
     threshold - the default is deliberately conservative because the synthetic training
     set is more DSO-extreme than this real book).
  3. Column-fallback: H5 resolves BOTH days_overdue and days_outstanding, and skips with a
     SCOPE_WARNING when no name/overdue columns exist.
  4. Manufacturing still detects exactly 7 (H5 is hotel-only; it never leaks into that
     domain, whose leak count is a parity contract).
"""
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from packs.registry import run_checks
from packs.config import reload_benchmarks
from packs.hotel.checks import ChronicLatePayerCheck

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"
FIXTURE = ROOT / "tests" / "fixtures" / "messy_hotel_books.xlsx"
EXTRACTOR_DIR = ROOT / "extractor_output"
CLEAN_DIR = ROOT / "datasets" / "clean"


@pytest.fixture(autouse=True)
def _reset_benchmarks():
    reload_benchmarks(None)
    yield
    reload_benchmarks(None)


@pytest.fixture(scope="module")
def synthetic():
    d = Path(tempfile.mkdtemp())
    proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return pd.read_excel(d / WB_NAME, sheet_name=None)


def test_synthetic_hotel_unchanged(synthetic):
    res = run_checks("hotel", synthetic)
    detected = [r for r in res if r.get("detected")]
    assert len(detected) == 8                                   # H5 adds nothing
    assert round(sum(r["annual_impact_inr"] for r in detected)) == 3132402
    # H5 returns None on the synthetic (conservative default), so it is absent entirely
    assert not any(r["id"] == "H5" for r in res)


def test_messy_book_names_zenith():
    cfg = Path(tempfile.mktemp(suffix=".yaml"))
    cfg.write_text("hotel:\n  chronic_payer_days_over_benchmark:\n    value: 30\n",
                   encoding="utf-8")
    reload_benchmarks(cfg)                                      # FA-realistic margin
    from ingest.__main__ import normalize_workbook, read_raw
    tables = normalize_workbook(read_raw(str(FIXTURE)))
    res = {r["id"]: r for r in run_checks("hotel", tables)}
    h5 = res.get("H5")
    assert h5 is not None and h5["detected"] is True
    assert "Zenith" in h5["evidence"]
    assert "Rs" in h5["evidence"]
    assert h5["annual_impact_inr"] > 0
    assert h5["rag"]["flag"] == "RED"


def test_messy_book_none_with_conservative_default():
    # With the shipped (synthetic-safe) default, Zenith (152d) is below the 291d threshold.
    from ingest.__main__ import normalize_workbook, read_raw
    tables = normalize_workbook(read_raw(str(FIXTURE)))
    res = {r["id"]: r for r in run_checks("hotel", tables)}
    assert res.get("H5") is None


def test_resolves_days_overdue_column():
    df = pd.DataFrame({"customer_name": ["Big Late Co", "Prompt Co"],
                       "days_overdue": [400, 10], "amount": [500000, 1000]})
    r = ChronicLatePayerCheck().run({"ar_aging": df})           # default threshold 291
    assert r is not None and r.detected is True
    assert "Big Late Co" in r.evidence and "Prompt Co" not in r.evidence


def test_resolves_days_outstanding_column():
    df = pd.DataFrame({"party_name": ["Big Late Co"],
                       "days_outstanding": [400], "amount": [500000]})
    r = ChronicLatePayerCheck().run({"ar_aging": df})
    assert r is not None and r.detected is True
    assert "Big Late Co" in r.evidence


def test_skips_with_scope_warning_when_no_columns(caplog):
    df = pd.DataFrame({"foo": [1, 2], "bar": [3, 4]})
    with caplog.at_level(logging.WARNING, logger="packs"):
        r = ChronicLatePayerCheck().run({"ar_aging": df})
    assert r is None
    assert any("H5" in rec.getMessage() for rec in caplog.records)


def test_skips_cleanly_when_no_ar_and_no_sales_dates():
    r = ChronicLatePayerCheck().run({"ledger": pd.DataFrame({"x": [1]})})
    assert r is None


@pytest.mark.skipif(not (EXTRACTOR_DIR / "sales_register.csv").exists(),
                    reason="extractor_output not present")
def test_manufacturing_detected_still_seven():
    from engine.ratio_engine import load_tables
    mfg = load_tables(EXTRACTOR_DIR, CLEAN_DIR)
    res = run_checks("manufacturing", mfg)
    detected = [r for r in res if r.get("detected")]
    assert len(detected) == 7
    assert not any(r["id"] == "H5" for r in res)                # hotel-only, never here
