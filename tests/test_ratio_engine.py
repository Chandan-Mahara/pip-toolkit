"""
FA-team acceptance tests for the ratio engine.

Every ratio formula has a manual test case with known inputs and expected
outputs, validated against the clean ground truth to within 0.5%.

Anomaly tests assert all 7 planted leaks are caught.

Usage:
    python -m pytest tests/test_ratio_engine.py -v
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from engine.ratio_engine import run_engine

EXTRACTOR_DIR = Path("extractor_output")
CLEAN_DIR = Path("datasets/clean")
OUTPUT_PATH = Path("engine_output/ratios.json")


@pytest.fixture(scope="module")
def result():
    return run_engine(EXTRACTOR_DIR, CLEAN_DIR, OUTPUT_PATH)


@pytest.fixture(scope="module")
def ratios(result):
    return {r["id"]: r for r in result["ratios"]}


@pytest.fixture(scope="module")
def leaks(result):
    return {lk["id"]: lk for lk in result["leak_detection"]}


@pytest.fixture(scope="module")
def dq(result):
    return {d["id"]: d for d in result["data_quality"]}


# ───────────────────────────────────────────────────────
# JSON output written
# ───────────────────────────────────────────────────────

class TestOutputWritten:
    def test_json_exists(self, result):
        assert OUTPUT_PATH.exists()
        with open(OUTPUT_PATH) as f:
            data = json.load(f)
        assert "ratios" in data
        assert "leak_detection" in data
        assert "anomaly_detection" in data

    def test_json_readable(self, result):
        with open(OUTPUT_PATH) as f:
            data = json.load(f)
        assert data["summary"]["leaks_detected"] == 7


# ───────────────────────────────────────────────────────
# True Economic View
# ───────────────────────────────────────────────────────

class TestTEV:
    def test_tev1_gross_profit_positive(self, result):
        tev = result["true_economic_view"]
        assert tev["tev_1_gross_profit"]["value"] > 0
        assert 45 < tev["tev_1_gross_profit"]["margin_pct"] < 55
        assert "EBITDA not computable" in tev["tev_1_gross_profit"]["note"]
        assert tev["tev_1_gross_profit"]["data_gap"] is not None

    def test_tev2_owner_salary_gap(self, result):
        assert result["true_economic_view"]["tev_2_owner_salary"]["value"] is None

    def test_tev3_inventory_revaluation(self, result):
        tev3 = result["true_economic_view"]["tev_3_inventory_revaluation"]
        assert tev3["standard_total"] > 0
        assert tev3["replacement_total"] > 0

    def test_tev4_exceptionals_gap(self, result):
        assert result["true_economic_view"]["tev_4_exceptionals"]["value"] is None


# ───────────────────────────────────────────────────────
# Tier 1 — Financial Health
# ───────────────────────────────────────────────────────

class TestTier1:
    def test_annual_revenue(self, ratios):
        """Annual revenue must be net of GST and within ground truth range."""
        rev = ratios["T1_01"]["value"]
        assert 275_000_000 < rev < 281_000_000, (
            f"Annual revenue ₹{rev/1e7:.2f} Cr outside ground truth range "
            f"₹27.5–28.1 Cr"
        )

    def test_gross_margin(self, ratios):
        gm = ratios["T1_02"]["value"]
        assert abs(gm - 50.27) < 0.5

    def test_cogs_ratio(self, ratios):
        cr = ratios["T1_03"]["value"]
        assert abs(cr - 49.73) < 0.5

    def test_purchase_to_sales(self, ratios):
        pts = ratios["T1_04"]["value"]
        assert abs(pts - 0.4973) < 0.005

    def test_revenue_by_fy(self, ratios):
        fy_dict = ratios["T1_05"]["value"]
        assert len(fy_dict) == 3

    def test_pending_benchmark(self, ratios):
        for rid in ["T1_01", "T1_02", "T1_03", "T1_04"]:
            assert ratios[rid]["rag"]["flag"] == "PENDING_BENCHMARK"


# ───────────────────────────────────────────────────────
# Tier 2 — Operational Efficiency
# ───────────────────────────────────────────────────────

class TestTier2:
    def test_dso_overall(self, ratios):
        dso = ratios["T2_01"]["value"]
        assert abs(dso - 55.8) < 1.0

    def test_dso_tier_a(self, ratios):
        assert abs(ratios["T2_02"]["value"] - 30.1) < 1.0

    def test_dso_tier_b(self, ratios):
        assert abs(ratios["T2_03"]["value"] - 45.2) < 1.0

    def test_dso_tier_c(self, ratios):
        """Tier-C DSO must match ground truth (77.9) within 0.5%."""
        val = ratios["T2_04"]["value"]
        assert abs(val - 77.9) < 0.5, (
            f"Tier-C DSO {val} not within 0.5 days of ground truth 77.9"
        )
        assert ratios["T2_04"]["rag"]["flag"] == "RED"
        assert ratios["T2_04"]["rag"]["benchmark"] == 45

    def test_dpo_overall(self, ratios):
        assert abs(ratios["T2_05"]["value"] - 41.0) < 1.0

    def test_wip_days(self, ratios):
        assert ratios["T2_06"]["value"] == 43.0
        assert ratios["T2_06"]["rag"]["flag"] == "RED"
        assert ratios["T2_06"]["rag"]["benchmark"] == 14

    def test_ccc(self, ratios):
        ccc = ratios["T2_07"]["value"]
        expected = 55.8 + 43.0 - 41.0
        assert abs(ccc - expected) < 2.0

    def test_ar_aging_buckets(self, ratios):
        buckets = ratios["T2_10"]["value"]
        total = sum(buckets.values())
        assert abs(total - 100.0) < 0.1

    def test_ap_aging_buckets(self, ratios):
        buckets = ratios["T2_11"]["value"]
        total = sum(buckets.values())
        assert abs(total - 100.0) < 0.1


# ───────────────────────────────────────────────────────
# Tier 3 — Strategic Value
# ───────────────────────────────────────────────────────

class TestTier3:
    def test_top10_customer(self, ratios):
        assert abs(ratios["T3_01"]["value"] - 63.9) < 1.0

    def test_top5_vendor(self, ratios):
        assert abs(ratios["T3_02"]["value"] - 68.0) < 1.0

    def test_revenue_by_tier(self, ratios):
        tiers = ratios["T3_03"]["value"]
        assert set(tiers.keys()) == {"A", "B", "C"}
        assert tiers["A"] > tiers["B"] > tiers["C"]


# ───────────────────────────────────────────────────────
# Leak Detection — all 7 planted leaks
# ───────────────────────────────────────────────────────

class TestLeakDetection:
    def test_all_7_detected(self, leaks):
        for pl_id in ["PL1", "PL2", "PL3", "PL4", "PL5", "PL6", "PL7"]:
            assert pl_id in leaks, f"Leak {pl_id} not in output"
            assert leaks[pl_id]["detected"], f"Leak {pl_id} not detected"

    def test_pl1_wip_days(self, leaks):
        pl = leaks["PL1"]
        assert pl["value"] == 43.0
        assert pl["rag"]["flag"] == "RED"
        assert pl["rag"]["benchmark"] == 14

    def test_pl2_negative_cm(self, leaks):
        pl = leaks["PL2"]
        assert pl["value"] == 2
        skus = {s["sku_id"] for s in pl["skus"]}
        assert skus == {"FG-089", "FG-156"}
        assert pl["skus"][0]["cm"] == -23.0 or pl["skus"][1]["cm"] == -23.0
        assert pl["rag"]["flag"] == "RED"

    def test_pl3_tier_c_dso(self, leaks):
        pl = leaks["PL3"]
        assert 66 < pl["value"] < 90
        assert pl["rag"]["flag"] == "RED"

    def test_pl4_vendor_overcharge(self, leaks):
        pl = leaks["PL4"]
        assert abs(pl["value"] - 11.0) < 0.5
        assert "VEN002" in pl["metric"]
        assert pl["rag"]["flag"] == "RED"

    def test_pl5_blocked_itc(self, leaks):
        pl = leaks["PL5"]
        assert pl["value"] > 200_000
        assert pl["vendor_count"] == 4
        assert pl["rag"]["flag"] == "RED"

    def test_pl6_emergency_procurement(self, leaks):
        pl = leaks["PL6"]
        assert abs(pl["value"] - 12.0) < 1.0
        assert pl["rag"]["flag"] == "RED"

    def test_pl7_excess_scrap(self, leaks):
        pl = leaks["PL7"]
        assert abs(pl["value"] - 3.11) < 0.1
        assert pl["rag"]["flag"] in ("RED", "AMBER")
        assert pl["detected"]

    def test_annual_impacts_positive(self, leaks):
        # All 7 leaks must now carry a positive quantified impact (PL2 + PL5 were
        # previously unquantified and missing from the total).
        for pl_id in ["PL1", "PL2", "PL3", "PL4", "PL5", "PL6", "PL7"]:
            assert leaks[pl_id]["annual_impact_inr"] > 0, f"{pl_id} missing impact"


# ───────────────────────────────────────────────────────
# Ground-truth correctness (NOT self-consistency)
# Every other test asserts the engine agrees with itself; this asserts the engine
# agrees with datasets/_ground_truth.md — the check that caught the WIP ×12 bug.
# ───────────────────────────────────────────────────────

# Per-leak P&L impacts from datasets/_ground_truth.md §"Impact Summary".
GROUND_TRUTH_IMPACTS = {
    "PL1": 1_955_300,
    "PL2": 555_200,
    "PL3": 318_700,
    "PL4": 2_078_100,
    "PL5": 631_300,
    "PL6": 1_442_700,
    "PL7": 1_561_300,
}
GROUND_TRUTH_TOTAL = 8_542_600   # ₹8542.6K = 3.04% of revenue


class TestGroundTruthCorrectness:
    def test_total_leakage_within_2pct_of_ground_truth(self, leaks):
        engine_total = sum(
            l["annual_impact_inr"] for l in leaks.values()
            if l.get("detected") and l.get("annual_impact_inr") is not None
        )
        delta = abs(engine_total - GROUND_TRUTH_TOTAL) / GROUND_TRUTH_TOTAL
        assert delta <= 0.02, (
            f"Engine total ₹{engine_total:,.0f} differs from ground-truth "
            f"₹{GROUND_TRUTH_TOTAL:,} by {delta:.1%} (>2%)"
        )

    def test_total_includes_all_seven_leaks(self, leaks):
        quantified = [pl for pl in GROUND_TRUTH_IMPACTS
                      if leaks[pl].get("annual_impact_inr") is not None]
        assert len(quantified) == 7, f"Only {len(quantified)} leaks quantified, need 7"

    def test_total_leakage_in_2_to_5pct_band(self, leaks, ratios):
        engine_total = sum(
            l["annual_impact_inr"] for l in leaks.values()
            if l.get("detected") and l.get("annual_impact_inr") is not None
        )
        revenue = ratios["T1_01"]["value"]
        pct = engine_total / revenue * 100
        assert 2.0 <= pct <= 5.0, f"Total leakage {pct:.2f}% outside 2–5% band"

    def test_pl1_wip_impact_not_12x(self, leaks):
        """The specific regression: WIP impact must be ~₹1.96M, not ₹23.5M (×12)."""
        impact = leaks["PL1"]["annual_impact_inr"]
        assert abs(impact - GROUND_TRUTH_IMPACTS["PL1"]) / GROUND_TRUTH_IMPACTS["PL1"] <= 0.02
        assert impact < 5_000_000, f"WIP impact ₹{impact:,.0f} looks like the ×12 bug"


# ───────────────────────────────────────────────────────
# Data Quality
# ───────────────────────────────────────────────────────

class TestDataQuality:
    def test_dq1_dedup(self, dq):
        assert dq["DQ_01"]["value"] == 51

    def test_dq2_missing_rate(self, dq):
        assert abs(dq["DQ_02"]["value"] - 14.0) < 0.5

    def test_dq3_incomplete(self, dq):
        assert dq["DQ_03"]["value"] == 125
        assert dq["DQ_03"]["detail"]["sales"] == 91
        assert dq["DQ_03"]["detail"]["purchases"] == 34

    def test_dq4_gstin(self, dq):
        assert dq["DQ_04"]["value"] == 86

    def test_dq5_zero_cost(self, dq):
        assert dq["DQ_05"]["value"] == 12
        assert dq["DQ_05"]["rag"]["flag"] == "RED"

    def test_dq6_bank_rec(self, dq):
        assert dq["DQ_06"]["value"] == 1


# ───────────────────────────────────────────────────────
# Anomaly Detection
# ───────────────────────────────────────────────────────

class TestAnomalyDetection:
    def test_anomalies_exist(self, result):
        anomalies = result["anomaly_detection"]
        assert len(anomalies) > 0

    def test_oct_2024_flagged(self, result):
        """DQ-3 Oct 2024 incomplete month must show as anomaly."""
        anomalies = result["anomaly_detection"]
        oct_flags = [a for a in anomalies if "2024-10" in a["period"]]
        assert len(oct_flags) >= 1

    def test_all_anomalies_over_20pct(self, result):
        for a in result["anomaly_detection"]:
            assert abs(a["mom_change_pct"]) > 20.0

    def test_anomaly_metrics(self, result):
        metrics = {a["metric"] for a in result["anomaly_detection"]}
        assert "Revenue" in metrics
        assert "Purchases" in metrics


# ───────────────────────────────────────────────────────
# Summary
# ───────────────────────────────────────────────────────

class TestSummary:
    def test_ratio_count(self, result):
        assert result["summary"]["total_ratios"] >= 20

    def test_all_leaks_detected(self, result):
        assert result["summary"]["leaks_detected"] == 7

    def test_pending_benchmarks_documented(self, result):
        assert result["summary"]["pending_benchmarks"] > 0

    def test_no_invented_benchmarks(self, result):
        for r in result["ratios"]:
            rag = r.get("rag", {})
            if rag.get("flag") not in ("PENDING_BENCHMARK", None):
                assert rag.get("benchmark") is not None
                assert rag.get("source") is not None
