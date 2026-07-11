"""
Tests for the one-command hardened hotel pipeline (hotel_run).

Two scenarios required by spec:
  1. Full workbook  -> all five stages run; manifest + PDF + 3 model CSVs on disk.
  2. Degraded workbook (only ledger + sales_register; no daily_occupancy / bookings /
     answer key) -> run still COMPLETES, manifest records demand_forecast + no_show as
     SKIPPED with reasons, detection still ran, no exception raised.
Plus: an absent workbook raises the single hard-fail error.

The full workbook is produced by the real dataset generator (standalone; imports only
pandas/numpy) so the test exercises the true planted data end to end.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"


@pytest.fixture(scope="module")
def full_workbook(tmp_path_factory):
    d = tmp_path_factory.mktemp("hotel_full")
    proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                          capture_output=True, text=True)
    assert proc.returncode == 0, f"generator failed:\n{proc.stdout}\n{proc.stderr}"
    wb = d / WB_NAME
    assert wb.exists()
    return wb


@pytest.fixture(scope="module")
def degraded_workbook(full_workbook, tmp_path_factory):
    """Keep only ledger + sales_register; drop daily_occupancy, bookings, answer key."""
    d = tmp_path_factory.mktemp("hotel_degraded")
    sheets = pd.read_excel(full_workbook, sheet_name=None)
    wb = d / "degraded.xlsx"
    with pd.ExcelWriter(wb, engine="openpyxl") as w:
        for name in ("ledger", "sales_register"):
            sheets[name].to_excel(w, sheet_name=name, index=False)
    return wb


def _stage(manifest, name):
    return next(s for s in manifest["stages"] if s["stage"] == name)


def test_full_run_all_stages(full_workbook, tmp_path):
    from hotel_run.__main__ import run
    manifest = run(str(full_workbook), out_dir=str(tmp_path / "runs"))
    run_dir = Path(manifest["run_dir"])

    assert [s["stage"] for s in manifest["stages"]] == [
        "detection", "dso_risk", "demand_forecast", "no_show", "report_pdf"]
    for s in manifest["stages"]:
        assert s["status"] == "ok", (s["stage"], s.get("reason"))

    for f in ("manifest.json", "leaks.json", "validation.json", "dso_priority.csv",
              "demand_forecast.csv", "no_show_priority.csv", "hotel_diagnostic.pdf"):
        assert (run_dir / f).exists(), f"missing artifact: {f}"

    assert manifest["headline"]["leaks_detected"] >= 1
    assert set(manifest["headline"]["models_run"]) == {
        "dso_risk", "demand_forecast", "no_show"}
    assert not manifest["headline"]["models_skipped"]
    # a real PDF, and validation ran against the answer key
    assert (run_dir / "hotel_diagnostic.pdf").read_bytes()[:4] == b"%PDF"
    assert "PASS" in _stage(manifest, "detection")["detail"]["validation"]


def test_degraded_run_skips_gracefully(degraded_workbook, tmp_path):
    from hotel_run.__main__ import run
    manifest = run(str(degraded_workbook), out_dir=str(tmp_path / "runs"))
    run_dir = Path(manifest["run_dir"])

    demand = _stage(manifest, "demand_forecast")
    assert demand["status"] == "skipped"
    assert "daily_occupancy" in (demand.get("reason") or "")

    no_show = _stage(manifest, "no_show")
    assert no_show["status"] == "skipped"
    assert "bookings" in (no_show.get("reason") or "")

    detection = _stage(manifest, "detection")
    assert detection["status"] == "ok"
    assert (run_dir / "leaks.json").exists()
    assert "not validated" in detection["detail"]["validation"]

    # The run finished and emitted a manifest despite the skips.
    assert (run_dir / "manifest.json").exists()
    assert set(manifest["headline"]["models_skipped"]) >= {"demand_forecast", "no_show"}


def test_missing_workbook_is_a_clean_hard_fail(tmp_path):
    from hotel_run.__main__ import run, HotelRunInputError
    with pytest.raises(HotelRunInputError):
        run(str(tmp_path / "nope.xlsx"), out_dir=str(tmp_path / "runs"))
