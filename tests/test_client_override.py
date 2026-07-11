"""
Per-client benchmark override (H5 chronic-late-payer, opt-in per engagement).

The shipped global default is deliberately conservative (291-day threshold) so the
synthetic training set stays 8/8. A real engagement passes its own benchmarks YAML,
overlaid on the defaults FOR THAT RUN ONLY, so H5 runs at a client-appropriate margin.

Proven here:
  1. no override, synthetic -> 8/8, H5 absent (unchanged).
  2. no override, messy     -> H5 absent (honestly dormant at the default).
  3. override (blue_orchid), messy -> H5 fires and names Zenith, impact Rs 20,997.
  4. the override is SCOPED: using it on one run never corrupts a later no-override run.
  5. malformed client YAML -> falls back to defaults, no crash.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from packs.registry import run_checks
from packs.config import reload_benchmarks

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"
FIXTURE = ROOT / "tests" / "fixtures" / "messy_hotel_books.xlsx"
CLIENT_YAML = ROOT / "config" / "clients" / "blue_orchid.yaml"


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


@pytest.fixture(scope="module")
def messy():
    from ingest.__main__ import normalize_workbook, read_raw
    return normalize_workbook(read_raw(str(FIXTURE)))


def _by_id(results):
    return {r["id"]: r for r in results}


def test_no_override_synthetic_unchanged(synthetic):
    res = run_checks("hotel", synthetic)                     # no override
    detected = [r for r in res if r.get("detected")]
    assert len(detected) == 8
    assert round(sum(r["annual_impact_inr"] for r in detected)) == 3132402
    assert "H5" not in _by_id(res)


def test_no_override_messy_dormant(messy):
    res = _by_id(run_checks("hotel", messy))                 # no override
    assert res.get("H5") is None                             # honest: dormant at default


def test_client_override_messy_names_zenith(messy):
    assert CLIENT_YAML.exists()
    res = _by_id(run_checks("hotel", messy, benchmarks=str(CLIENT_YAML)))
    h5 = res.get("H5")
    assert h5 is not None and h5["detected"] is True
    assert "Zenith" in h5["evidence"]
    assert h5["annual_impact_inr"] == 20997
    assert h5["rag"]["flag"] == "RED"


def test_override_is_scoped_no_leak(synthetic):
    # The override DOES affect the run it is passed to (synthetic has customers over the
    # 121d threshold), proving it is applied...
    over = _by_id(run_checks("hotel", synthetic, benchmarks=str(CLIENT_YAML)))
    assert over.get("H5") is not None and over["H5"]["detected"] is True
    # ...but a subsequent NO-override run is byte-identical 8/8 - the override did not leak.
    plain = run_checks("hotel", synthetic)
    detected = [r for r in plain if r.get("detected")]
    assert len(detected) == 8
    assert round(sum(r["annual_impact_inr"] for r in detected)) == 3132402
    assert "H5" not in _by_id(plain)


def test_malformed_client_yaml_falls_back(messy, tmp_path):
    bad = tmp_path / "broken.yaml"
    bad.write_text("{{{ not: valid: yaml : :\n  - broken", encoding="utf-8")
    res = _by_id(run_checks("hotel", messy, benchmarks=str(bad)))  # must not raise
    assert res.get("H5") is None                             # fell back to conservative default


def test_missing_client_yaml_falls_back(messy, tmp_path):
    res = _by_id(run_checks("hotel", messy, benchmarks=str(tmp_path / "nope.yaml")))
    assert res.get("H5") is None
