"""
Stress test: the hotel pipeline (hotel_run) must degrade gracefully on genuinely
messy, real-world-style workbooks - useful partial output or a clean one-line error,
NEVER a stack trace.

Each variant (built by tests/messy/make_messy.py) injects ONE isolable defect.
V1-V7: the run must COMPLETE, emit manifest.json, and record every stage with a known
status (and a reason when it could not run) while runnable stages still produce output.
V8 (corrupt): a clean hard-fail - HotelRunInputError / CLI exit 1, no traceback.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.messy.make_messy import make_messy

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"

OK_VARIANTS = [
    "v1_missing_sheets", "v2_renamed_sheets", "v3_no_amount", "v3_no_payment_date",
    "v4_wrong_types", "v5_dirty_rows", "v6_junk_structure", "v7_empty_sheets",
]
MODEL_STAGES = ("dso_risk", "demand_forecast", "no_show")
VALID_STATUS = {"ok", "skipped", "error"}


@pytest.fixture(scope="module")
def variants(tmp_path_factory):
    # Optional caches (speed up CI / repeat runs): a prebuilt variants dir, or a
    # prebuilt clean workbook. Fall back to generating everything fresh.
    cache = os.environ.get("HOTEL_MESSY_DIR")
    if cache:
        names = OK_VARIANTS + ["v8_corrupt"]
        paths = {n: str(Path(cache) / f"{n}.xlsx") for n in names}
        if all(Path(pth).exists() for pth in paths.values()):
            return paths
    d = tmp_path_factory.mktemp("messy")
    clean_env = os.environ.get("HOTEL_CLEAN_WB")
    if clean_env and Path(clean_env).exists():
        clean = clean_env
    else:
        proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                              capture_output=True, text=True)
        assert proc.returncode == 0, f"generator failed:\n{proc.stdout}\n{proc.stderr}"
        clean = str(d / WB_NAME)
    return make_messy(clean, str(d / "variants"), slim=True)


def _stage(manifest, name):
    return next(s for s in manifest["stages"] if s["stage"] == name)


@pytest.mark.parametrize("variant", OK_VARIANTS)
def test_variant_completes_and_emits_manifest(variants, variant, tmp_path):
    """Core contract: never raises, always emits a manifest, every stage recorded
    with a valid status + a reason whenever it could not run."""
    from hotel_run.__main__ import run
    manifest = run(variants[variant], out_dir=str(tmp_path / "runs"))
    run_dir = Path(manifest["run_dir"])

    assert (run_dir / "manifest.json").exists()
    assert [s["stage"] for s in manifest["stages"]] == [
        "detection", "dso_risk", "demand_forecast", "no_show", "report_pdf"]
    for s in manifest["stages"]:
        assert s["status"] in VALID_STATUS, (variant, s)
        if s["status"] in {"skipped", "error"}:
            assert s.get("reason"), (variant, s["stage"], "missing reason")
        if s["status"] == "ok" and s.get("outputs"):
            for out_name in s["outputs"]:
                assert (run_dir / out_name).exists(), (variant, out_name)


def test_v1_missing_sheets_skips_models_but_detects(variants, tmp_path):
    from hotel_run.__main__ import run
    m = run(variants["v1_missing_sheets"], out_dir=str(tmp_path / "runs"))
    # No daily_occupancy / bookings -> those two models skip with a reason.
    assert _stage(m, "demand_forecast")["status"] == "skipped"
    assert "daily_occupancy" in _stage(m, "demand_forecast")["reason"]
    assert _stage(m, "no_show")["status"] == "skipped"
    assert "bookings" in _stage(m, "no_show")["reason"]
    # Detection still runs off ledger + sales_register.
    assert _stage(m, "detection")["status"] == "ok"


def test_v3_no_payment_date_skips_dso(variants, tmp_path):
    from hotel_run.__main__ import run
    m = run(variants["v3_no_payment_date"], out_dir=str(tmp_path / "runs"))
    dso = _stage(m, "dso_risk")
    assert dso["status"] == "skipped"
    assert "payment_date" in dso["reason"]


def test_v3_no_amount_skips_dso(variants, tmp_path):
    from hotel_run.__main__ import run
    m = run(variants["v3_no_amount"], out_dir=str(tmp_path / "runs"))
    dso = _stage(m, "dso_risk")
    assert dso["status"] == "skipped"
    assert "amount" in dso["reason"]


def test_v4_amounts_parsed_not_silently_zeroed(variants, tmp_path):
    """The money-formatted amounts must survive as numbers into detection (not be
    coerced to zero); every model stage must be recorded, never crash."""
    from hotel_run.__main__ import run
    m = run(variants["v4_wrong_types"], out_dir=str(tmp_path / "runs"))
    det = _stage(m, "detection")
    assert det["status"] == "ok"
    assert (det["detail"]["total_leakage_inr"] or 0) > 0    # parsed, not zeroed
    for name in MODEL_STAGES:
        assert _stage(m, name)["status"] in VALID_STATUS


def test_v8_corrupt_raises_clean_input_error(variants, tmp_path):
    from hotel_run.__main__ import run, HotelRunInputError
    with pytest.raises(HotelRunInputError):
        run(variants["v8_corrupt"], out_dir=str(tmp_path / "runs"))


def test_v8_corrupt_cli_exits_1_without_traceback(variants, tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "hotel_run", "--workbook", variants["v8_corrupt"],
         "--out-dir", str(tmp_path / "runs")],
        cwd=str(ROOT), capture_output=True, text=True)
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    assert "ERROR" in (proc.stdout + proc.stderr)
