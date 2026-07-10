"""
PARITY TEST - the manufacturing pack must produce IDENTICAL numbers to the validated
ratio engine. The engine is the source of truth: if a leak differs, the PACK is wrong.

For the same table set we run:
  (a) engine.ratio_engine._leak_detection(tables, years)   [source of truth]
  (b) packs.registry.run_checks("manufacturing", tables)
and assert every engine leak (PL1..PL7) has a pack result whose value,
annual_impact_inr, and detected flag match within ~0.5%.
"""
from pathlib import Path

import pytest

from engine.ratio_engine import load_tables, _leak_detection, _compute_years
from packs.registry import run_checks, detect_domain

ROOT = Path(__file__).resolve().parent.parent
EXTRACTOR_DIR = ROOT / "extractor_output"
CLEAN_DIR = ROOT / "datasets" / "clean"

TOL = 0.005   # 0.5%


@pytest.fixture(scope="module")
def parity():
    if not (EXTRACTOR_DIR / "sales_register.csv").exists():
        pytest.skip("extractor_output not present (run the extractor first)")
    tables = load_tables(EXTRACTOR_DIR, CLEAN_DIR)
    years = _compute_years(tables)
    engine_leaks = {l["id"]: l for l in _leak_detection(tables, years)}
    pack = {r["id"]: r for r in run_checks("manufacturing", tables)}
    return engine_leaks, pack


def _close(a, b) -> bool:
    a, b = float(a), float(b)
    return abs(a - b) <= TOL * abs(b) + 1e-9


def test_all_seven_leaks_present(parity):
    engine_leaks, pack = parity
    assert set(engine_leaks) == {"PL1", "PL2", "PL3", "PL4", "PL5", "PL6", "PL7"}
    for pid in engine_leaks:
        assert pid in pack, f"pack is missing {pid}"


@pytest.mark.parametrize("pid", ["PL1", "PL2", "PL3", "PL4", "PL5", "PL6", "PL7"])
def test_leak_matches_engine(parity, pid):
    engine_leaks, pack = parity
    e = engine_leaks[pid]
    p = pack[pid]
    assert _close(e["value"], p["value"]), \
        f"{pid} value: engine {e['value']} vs pack {p['value']}"
    assert _close(e["annual_impact_inr"], p["annual_impact_inr"]), \
        f"{pid} impact: engine {e['annual_impact_inr']} vs pack {p['annual_impact_inr']}"
    assert bool(e["detected"]) == bool(p["detected"]), \
        f"{pid} detected: engine {e['detected']} vs pack {p['detected']}"


def test_metric_and_name_preserved(parity):
    engine_leaks, pack = parity
    for pid, e in engine_leaks.items():
        assert pack[pid]["name"] == e["name"]
        assert pack[pid]["metric"] == e["metric"]


def test_total_leakage_parity(parity):
    """The sum of pack impacts must equal the engine's, within tolerance."""
    engine_leaks, pack = parity
    e_total = sum(float(l["annual_impact_inr"]) for l in engine_leaks.values())
    p_total = sum(float(pack[pid]["annual_impact_inr"]) for pid in engine_leaks)
    assert _close(p_total, e_total), f"total: engine {e_total} vs pack {p_total}"


# ── detect_domain (stretch) ───────────────────────────────────────────────────

def test_detect_domain_manufacturing(parity):
    _engine, _pack = parity
    tables = load_tables(EXTRACTOR_DIR, CLEAN_DIR)
    assert detect_domain(tables) == "manufacturing"


def test_detect_domain_hotel():
    import pandas as pd
    hotel = {name: pd.DataFrame() for name in
             ("ledger", "sales_register", "banquet_events", "daily_occupancy", "bookings")}
    assert detect_domain(hotel) == "hotel"


def test_detect_domain_unknown():
    import pandas as pd
    assert detect_domain({"foo": pd.DataFrame(), "bar": pd.DataFrame()}) == "unknown"
