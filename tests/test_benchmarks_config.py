"""
Tests for externalised hotel + shared benchmarks (config/benchmarks.yaml + packs.config).

  - default config -> hotel detection is still 8/8 and every leak's value/impact/rag is
    identical to the pre-refactor snapshot.
  - overriding a benchmark changes the corresponding impact / RAG / detected flag.
  - a missing or malformed config file falls back to defaults and never crashes.

Fast: builds one hotel workbook via the standalone generator and reuses it.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from packs.config import (
    bench, load_benchmarks, reload_benchmarks, DEFAULT_BENCHMARKS,
)
from packs.registry import run_checks

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"

# Pre-refactor snapshot of the detected hotel leaks (the numbers that must not move).
SNAPSHOT = {
    "S1": {"value": 1, "impact": 68240, "rag": "RED"},
    "S2": {"value": 1, "impact": 931985, "rag": "RED"},
    "S3": {"value": 3, "impact": 60000, "rag": "RED"},
    "S4": {"value": 127.2, "impact": 524400, "rag": "RED"},
    "H1": {"value": 41.6, "impact": 1490480, "rag": "RED"},
    "H2": {"value": 2, "impact": 6720, "rag": "RED"},
    "H3": {"value": 3, "impact": 34977, "rag": "RED"},
    "H4": {"value": 2, "impact": 15600, "rag": "RED"},
}


@pytest.fixture(scope="module")
def tables(tmp_path_factory):
    d = tmp_path_factory.mktemp("bench_wb")
    proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return pd.read_excel(d / WB_NAME, sheet_name=None)


@pytest.fixture(autouse=True)
def _reset_benchmarks():
    reload_benchmarks(None)          # canonical default (the shipped file == defaults)
    yield
    reload_benchmarks(None)


def _by_id(tables):
    return {r["id"]: r for r in run_checks("hotel", tables)}


def _flag(r):
    return r["rag"].get("flag") if isinstance(r["rag"], dict) else r["rag"]


def test_shipped_config_equals_defaults():
    b = load_benchmarks()            # loads config/benchmarks.yaml
    for k, v in DEFAULT_BENCHMARKS.items():
        assert b.get(k) == v, f"{k}: file {b.get(k)} != default {v}"


def test_default_config_reproduces_snapshot(tables):
    res = _by_id(tables)
    detected = [r for r in res.values() if r.get("detected")]
    assert len(detected) == 8                              # still 8/8
    for lid, exp in SNAPSHOT.items():
        r = res[lid]
        assert r["detected"] is True, lid
        assert round(float(r["value"]), 1) == exp["value"], f"{lid} value"
        assert round(float(r["annual_impact_inr"])) == exp["impact"], f"{lid} impact"
        assert _flag(r) == exp["rag"], f"{lid} rag"


def test_override_changes_detection(tables, tmp_path):
    cfg = tmp_path / "override.yaml"
    cfg.write_text(
        "shared:\n"
        "  dso_detect_days:\n    value: 200\n"      # S4 DSO 127 < 200 -> not detected
        "hotel:\n"
        "  fnb_benchmark_ratio:\n    value: 0.25\n"  # tighter benchmark -> bigger impact
        "  fnb_detect_ratio:\n    value: 0.99\n",    # ratio 0.416 < 0.99 -> H1 not detected
        encoding="utf-8")
    reload_benchmarks(cfg)
    res = _by_id(tables)
    # F&B: impact grows against the tighter 25% benchmark, and detection flips off.
    assert float(res["H1"]["annual_impact_inr"]) > SNAPSHOT["H1"]["impact"]
    assert res["H1"]["detected"] is False
    # Shared DSO: the higher detect threshold flips S4 off.
    assert res["S4"]["detected"] is False


def test_override_rag_band_flip(tables, tmp_path):
    cfg = tmp_path / "rag.yaml"
    # Raise the F&B RAG bands above the actual ratio (41.6%) -> flag becomes GREEN.
    cfg.write_text(
        "hotel:\n"
        "  fnb_rag_warn_pct:\n    value: 50\n"
        "  fnb_rag_bad_pct:\n    value: 60\n",
        encoding="utf-8")
    reload_benchmarks(cfg)
    res = _by_id(tables)
    assert _flag(res["H1"]) == "GREEN"


def test_missing_config_uses_defaults(tmp_path):
    reload_benchmarks(tmp_path / "does_not_exist.yaml")   # no crash
    assert bench("hotel.fnb_benchmark_ratio", 0.30) == 0.30
    assert bench("shared.dso_detect_days", 75) == 75


def test_garbage_config_uses_defaults(tmp_path):
    bad = tmp_path / "garbage.yaml"
    bad.write_text("{{{ this is not: valid: yaml : :\n  - broken", encoding="utf-8")
    b = reload_benchmarks(bad)                              # must not raise
    assert b["hotel.fnb_benchmark_ratio"] == 0.30
    assert bench("shared.cost_of_capital", 0.11) == 0.11


def test_non_numeric_value_falls_back(tmp_path):
    bad = tmp_path / "typed.yaml"
    bad.write_text("hotel:\n  gst_rate:\n    value: \"eighteen percent\"\n", encoding="utf-8")
    b = reload_benchmarks(bad)
    assert b["hotel.gst_rate"] == 0.18                      # kept the default
