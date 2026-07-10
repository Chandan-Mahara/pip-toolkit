"""
Tests for the unified domain-agnostic entry point (`python -m run`).

  - hotel workbook       -> domain=hotel, detection ok, 3 models run, PDF + cockpit.
  - manufacturing tables -> domain=manufacturing, detection runs (the 7 leaks),
    predictive recorded as "none for this domain", report + cockpit produced (cockpit
    shows the model panels as "not available"), no exception.
  - undetectable/garbage -> clean HotelRunInputError (CLI exit 1), no traceback.

The hotel workbook is built by the real generator (standalone). The manufacturing
source is assembled from the committed extractor_output/ + datasets/clean/ CSVs.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
HWB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"
EXTRACTOR_DIR = ROOT / "extractor_output"
CLEAN_DIR = ROOT / "datasets" / "clean"


@pytest.fixture(scope="module")
def hotel_wb(tmp_path_factory):
    d = tmp_path_factory.mktemp("run_hotel")
    proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return d / HWB_NAME


@pytest.fixture(scope="module")
def mfg_dir(tmp_path_factory):
    if not (EXTRACTOR_DIR / "sales_register.csv").exists():
        pytest.skip("extractor_output not present")
    d = tmp_path_factory.mktemp("run_mfg")
    for src in list(EXTRACTOR_DIR.glob("*.csv")) + list(CLEAN_DIR.glob("*.csv")):
        (d / src.name).write_bytes(src.read_bytes())
    return d


def _stage(manifest, name):
    return next((s for s in manifest["stages"] if s["stage"] == name), None)


def test_hotel_domain_full_run(hotel_wb, tmp_path):
    from run.__main__ import run
    m = run(str(hotel_wb), out_dir=str(tmp_path / "runs"), cockpit=True)
    run_dir = Path(m["run_dir"])
    assert m["domain"] == "hotel"
    assert _stage(m, "detection")["status"] == "ok"
    assert set(m["headline"]["models_run"]) == {"dso_risk", "demand_forecast", "no_show"}
    for f in ("manifest.json", "leaks.json", "diagnostic.pdf", "cockpit.html",
              "dso_priority.csv", "demand_forecast.csv", "no_show_priority.csv"):
        assert (run_dir / f).exists(), f
    assert (run_dir / "diagnostic.pdf").read_bytes()[:4] == b"%PDF"
    assert "PASS" in _stage(m, "detection")["detail"]["validation"]


def test_manufacturing_domain_run(mfg_dir, tmp_path):
    from run.__main__ import run
    m = run(str(mfg_dir), out_dir=str(tmp_path / "runs"), cockpit=True)
    run_dir = Path(m["run_dir"])
    assert m["domain"] == "manufacturing"
    # detection ran and found the 7 manufacturing leaks
    det = _stage(m, "detection")
    assert det["status"] == "ok"
    assert det["detail"]["detected"] == 7
    # no predictive models for this domain -> recorded as a skip, not a crash
    pred = _stage(m, "predictive")
    assert pred["status"] == "skipped" and "no predictive models" in pred["reason"]
    assert m["headline"]["models_run"] == []
    # report + cockpit still produced
    assert (run_dir / "diagnostic.pdf").exists()
    assert (run_dir / "cockpit.html").exists()
    html = (run_dir / "cockpit.html").read_text(encoding="utf-8")
    assert "Manufacturing Profitability Cockpit" in html
    # the three model panels degrade to "not available"
    assert html.count("not available in this run") >= 3
    # a manufacturing finding is shown
    assert "WIP Excess Financing" in html
    assert (run_dir / "manifest.json").exists()


def test_undetectable_domain_raises(tmp_path):
    from run.__main__ import run, HotelRunInputError
    # a directory whose CSVs match neither domain's signal tables
    d = tmp_path / "garbage"
    d.mkdir()
    (d / "foo.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (d / "bar.csv").write_text("x,y\n3,4\n", encoding="utf-8")
    with pytest.raises(HotelRunInputError):
        run(str(d), out_dir=str(tmp_path / "runs"))


def test_missing_source_raises(tmp_path):
    from run.__main__ import run, HotelRunInputError
    with pytest.raises(HotelRunInputError):
        run(str(tmp_path / "nope.xlsx"), out_dir=str(tmp_path / "runs"))


def test_cli_garbage_exits_1_no_traceback(tmp_path):
    d = tmp_path / "junk"
    d.mkdir()
    (d / "foo.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "run", "--workbook", str(d), "--out-dir", str(tmp_path / "r")],
        cwd=str(ROOT), capture_output=True, text=True)
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    assert "ERROR" in (proc.stdout + proc.stderr)
