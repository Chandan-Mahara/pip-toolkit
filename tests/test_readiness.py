"""
Tests for the deterministic data-readiness report.

  (a) synthetic hotel workbook -> all 3 predictive models report can_run=True.
  (b) messy fixture            -> all 3 report can_run=False with correct missing +
      to_enable (dso needs payment dates; demand needs >=120 daily rows; no_show needs
      a bookings sheet).
  (c) a workbook missing everything -> clean report, no crash.
Readiness is additive and read-only; it never recomputes a business number.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from readiness.__main__ import assess_readiness

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"
FIXTURE = ROOT / "tests" / "fixtures" / "messy_hotel_books.xlsx"


@pytest.fixture(scope="module")
def synthetic_wb():
    d = Path(tempfile.mkdtemp())
    proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return d / WB_NAME


def _models(report):
    return {m["model"]: m for m in report["prediction"]["models"]}


def test_synthetic_all_models_ready(synthetic_wb):
    r = assess_readiness(str(synthetic_wb))
    assert r["domain"] == "hotel"
    assert r["prediction"]["models_can_run"] == 3
    for m in r["prediction"]["models"]:
        assert m["can_run"] is True
        assert m["missing"] == []
        assert m["to_enable"] is None
    assert r["detection"]["findings"] == 8            # detection is live today


def test_messy_all_models_blocked_with_reasons():
    r = assess_readiness(str(FIXTURE))
    assert r["domain"] == "hotel"
    assert r["prediction"]["models_can_run"] == 0
    m = _models(r)

    # dso_risk: payment_date (and other) columns absent -> cannot run
    assert m["dso_risk"]["can_run"] is False
    assert any("payment_date" in x for x in m["dso_risk"]["missing"])
    assert "payment date" in m["dso_risk"]["to_enable"].lower()

    # demand_forecast: has date+occupancy_pct but only 12 monthly rows (< 120)
    assert m["demand_forecast"]["can_run"] is False
    assert any("120" in x for x in m["demand_forecast"]["missing"])
    assert "daily" in m["demand_forecast"]["to_enable"].lower()

    # no_show: no bookings sheet at all
    assert m["no_show"]["can_run"] is False
    assert any("bookings" in x for x in m["no_show"]["missing"])
    assert "status" in m["no_show"]["to_enable"].lower()

    # detection still live on the messy book
    assert r["detection"]["findings"] >= 1


def test_messy_report_is_client_safe():
    # only sheet/column names + counts, never a raw value like a customer name
    import json
    r = assess_readiness(str(FIXTURE))
    blob = json.dumps(r)
    assert "Zenith" not in blob and "Suresh" not in blob and "Balaji" not in blob


def test_empty_workbook_degrades_cleanly(tmp_path):
    wb = tmp_path / "empty.xlsx"
    with pd.ExcelWriter(wb, engine="openpyxl") as w:
        pd.DataFrame({"a": [1, 2], "b": [3, 4]}).to_excel(w, sheet_name="Random",
                                                          index=False)
    r = assess_readiness(str(wb))                     # must not raise
    assert r["prediction"]["models_can_run"] == 0
    for m in r["prediction"]["models"]:
        assert m["can_run"] is False
        assert m["missing"]                           # each says what's missing


def test_missing_workbook_is_clean_error(tmp_path):
    from readiness.__main__ import main
    rc = main(["--workbook", str(tmp_path / "nope.xlsx")])
    assert rc == 1
