"""
Report Generator — Number-Fidelity Validation (Layer 4)

The whole point of these tests: the LLM (or anything else) must NOT change a single
number. Every headline figure in the report must equal the value in the source JSON.

We independently re-parse the raw JSON here (not via extract_facts' own helpers for
the comparison values) so drift in the generator would be caught.
"""

import json
from pathlib import Path

import pytest

from narrative.report_generator import (
    load_ratios, extract_facts, build_template_narrative,
    guard_numbers, _allowed_number_strings,
)

ROOT = Path(__file__).resolve().parent.parent
FAB = ROOT / "engine_output" / "ratios.json"
CR = ROOT / "clickright_output" / "ratios.json"

# The clickright fixture is derived from an external client workbook
# (clickright_sample_dataset.xlsx) that is intentionally NOT tracked in the repo.
# Run the clickright cases only when that fixture has been regenerated locally;
# otherwise skip cleanly instead of failing in a fresh checkout.
DATASETS = [
    pytest.param(FAB, id="fabricated"),
    pytest.param(
        CR,
        id="clickright",
        marks=pytest.mark.skipif(
            not CR.exists(),
            reason="clickright_output/ratios.json not present "
            "(regenerate via python -m scripts.run_clickright with the external clickright dataset)",
        ),
    ),
]


def _raw(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize("path", DATASETS)
class TestNumberFidelity:

    def test_revenue_matches_json(self, path):
        raw = _raw(path)
        facts = extract_facts(raw)
        json_rev = next(r["value"] for r in raw["ratios"] if r["id"] == "T1_01")
        assert facts.revenue == json_rev

    def test_total_leakage_equals_sum_of_detected_impacts(self, path):
        raw = _raw(path)
        facts = extract_facts(raw)
        expected = sum(
            l["annual_impact_inr"] for l in raw["leak_detection"]
            if l.get("detected") and l.get("annual_impact_inr") is not None
        )
        assert facts.total_leakage == float(expected)

    def test_each_key_finding_impact_matches_json(self, path):
        raw = _raw(path)
        facts = extract_facts(raw)
        by_id = {l["id"]: l for l in raw["leak_detection"]}
        for f in facts.detected_quantified:
            assert f["annual_impact_inr"] == by_id[f["id"]]["annual_impact_inr"]
            assert f["value"] == by_id[f["id"]]["value"]
            assert f["rag"]["benchmark"] == by_id[f["id"]]["rag"]["benchmark"]

    def test_registry_values_trace_to_json(self, path):
        """Every NumberUse in the registry must equal its JSON origin."""
        raw = _raw(path)
        facts = extract_facts(raw)
        by_id = {l["id"]: l for l in raw["leak_detection"]}
        json_rev = next(r["value"] for r in raw["ratios"] if r["id"] == "T1_01")
        expected_total = float(sum(
            l["annual_impact_inr"] for l in raw["leak_detection"]
            if l.get("detected") and l.get("annual_impact_inr") is not None))

        for use in facts.registry:
            if use.label == "Annual Revenue":
                assert use.value == json_rev
            elif use.label.startswith("Total Leakage"):
                assert use.value == expected_total
            elif "annual impact" in use.label:
                lid = use.label.split()[0]
                assert use.value == by_id[lid]["annual_impact_inr"]
            elif "metric value" in use.label:
                lid = use.label.split()[0]
                assert use.value == by_id[lid]["value"]
            elif "benchmark" in use.label:
                lid = use.label.split()[0]
                assert use.value == by_id[lid]["rag"]["benchmark"]

    def test_template_narrative_passes_own_number_guard(self, path):
        """The deterministic narrative must only contain JSON-traceable numbers."""
        raw = _raw(path)
        facts = extract_facts(raw)
        narrative = build_template_narrative(facts)
        allowed = _allowed_number_strings(facts, raw)
        ok, offenders = guard_numbers(narrative["exec_summary"], allowed)
        assert ok, f"exec summary has untraceable numbers: {offenders}"


@pytest.mark.parametrize("path", DATASETS)
class TestSourceGuard:

    def test_refuses_clean_ground_truth_source(self, path, tmp_path):
        raw = _raw(path)
        raw["metadata"]["extractor_dir"] = "datasets/clean"
        bad = tmp_path / "ratios.json"
        bad.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(ValueError, match="clean"):
            load_ratios(bad)


class TestNumberGuard:
    """The guard must reject a fabricated number the LLM might introduce."""

    def test_guard_rejects_invented_number(self):
        raw = _raw(FAB)
        facts = extract_facts(raw)
        allowed = _allowed_number_strings(facts, raw)
        text = "The diagnostic uncovered ₹999,888,777 of leakage."  # not in JSON
        ok, offenders = guard_numbers(text, allowed)
        assert not ok
        assert "999,888,777" in offenders or "999888777" in offenders

    def test_guard_allows_json_number(self):
        raw = _raw(FAB)
        facts = extract_facts(raw)
        allowed = _allowed_number_strings(facts, raw)
        # WIP days = 43.0 is in the JSON
        ok, _ = guard_numbers("Work in progress sits at 43 days.", allowed)
        assert ok


@pytest.mark.parametrize("path", DATASETS)
def test_pdf_generates_end_to_end_without_llm(path, tmp_path):
    """End-to-end generation must work with NO API key (deterministic fallback)."""
    from narrative.report_generator import generate_report
    out = tmp_path / "report.pdf"
    result = generate_report(path, out, use_llm=False)
    assert out.exists()
    assert out.stat().st_size > 5000  # a real multi-page PDF
    assert out.read_bytes()[:4] == b"%PDF"
    assert result["audit"]["exec_source"] == "template"
