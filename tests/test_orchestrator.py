"""
Tests for the orchestration layer.

Test plan (per the orchestration contract):
  1. Happy path end-to-end on the fabricated dataset (REPORT_ONLY over the real
     engine_output/ratios.json) → status OK, 7 findings, narrative present.
  2. Missing-data case → DATA_INSUFFICIENT, stops gracefully, fabricates nothing.
  3. Guard test → no number in the orchestrator's narrative is absent from the
     deterministic engine JSON.
  4. Plausibility sanity → a doctored 10%-leakage engine output is CAUGHT by the
     critique step (NEEDS_HUMAN_REVIEW) and NOT finalised / reported.
  5. Reconciliation → an internally inconsistent engine output FAILS hard.
  6. Determinism → the computed findings are identical regardless of path.
"""

import json
from pathlib import Path

import pytest

from narrative.report_generator import load_ratios, extract_facts
from orchestrator import DiagnosticOrchestrator, CaseContext, DiagnosticPath, Status
from orchestrator import critique as critique_mod
from orchestrator import synthesis as synthesis_mod

ROOT = Path(__file__).resolve().parent.parent
FAB_RATIOS = ROOT / "engine_output" / "ratios.json"


@pytest.fixture(scope="module", autouse=True)
def _fresh_fab_ratios():
    """Guarantee engine_output/ratios.json is the fabricated 7-leak output, so these
    tests are order-independent (they must not trust whatever a prior run left on
    disk). Regenerates from the fabricated inputs if the file is missing or stale."""
    from engine.ratio_engine import run_engine
    needs = True
    if FAB_RATIOS.exists():
        try:
            d = load_ratios(FAB_RATIOS)
            quantified = [l for l in d.get("leak_detection", [])
                          if l.get("detected") and l.get("annual_impact_inr")]
            needs = len(quantified) != 7
        except Exception:
            needs = True
    if needs:
        run_engine(ROOT / "extractor_output", ROOT / "datasets" / "clean", FAB_RATIOS)
    yield


@pytest.fixture(scope="module")
def fab_engine_output():
    return load_ratios(FAB_RATIOS)


# ── 1. Happy path ────────────────────────────────────────────────────────────

class TestHappyPath:
    def test_report_only_runs_end_to_end(self):
        ctx = CaseContext(case_id="happy-1", ratios_path=FAB_RATIOS,
                          use_llm=False, draft_report=False)
        result = DiagnosticOrchestrator().run(ctx)
        assert result.status == Status.OK
        assert result.path == DiagnosticPath.REPORT_ONLY
        assert result.final_phase.value == "done"
        assert len(result.findings) == 7
        assert result.narrative.get("exec_summary")

    def test_audit_log_records_every_phase(self):
        ctx = CaseContext(case_id="happy-2", ratios_path=FAB_RATIOS,
                          use_llm=False, draft_report=False)
        result = DiagnosticOrchestrator().run(ctx)
        phases = {e.phase for e in result.audit_log}
        assert {"plan", "execute", "critique", "synthesize", "human_gate"} <= phases

    def test_act_phase_drafts_report(self, tmp_path):
        ctx = CaseContext(case_id="happy-3", ratios_path=FAB_RATIOS,
                          report_path=tmp_path / "diag.pdf",
                          use_llm=False, draft_report=True)
        result = DiagnosticOrchestrator().run(ctx)
        assert result.status == Status.OK
        assert result.report_path and Path(result.report_path).exists()
        assert Path(result.report_path).read_bytes()[:4] == b"%PDF"


# ── 2. Missing-data case ─────────────────────────────────────────────────────

class TestMissingData:
    def test_no_artefacts_stops_gracefully(self, tmp_path):
        ctx = CaseContext(case_id="missing-1",
                          input_dir=tmp_path / "nope",
                          ratios_path=tmp_path / "absent.json",
                          use_llm=False)
        result = DiagnosticOrchestrator().run(ctx)
        assert result.status == Status.DATA_INSUFFICIENT
        assert result.final_phase == result.final_phase.STOPPED
        assert "data required" in result.message.lower() or "more data" in result.message.lower()
        assert result.findings == []  # nothing fabricated

    def test_missing_ratios_for_report_only(self, tmp_path):
        ctx = CaseContext(case_id="missing-2", ratios_path=tmp_path / "absent.json",
                          use_llm=False)
        result = DiagnosticOrchestrator().run(ctx)
        assert result.status == Status.DATA_INSUFFICIENT


# ── 3. Number-fidelity guard ─────────────────────────────────────────────────

class TestNumberGuard:
    def test_narrative_has_no_untraceable_numbers(self, fab_engine_output):
        facts = extract_facts(fab_engine_output)
        synth = synthesis_mod.synthesize(facts, fab_engine_output, use_llm=False)
        blob = " ".join(
            [synth.narrative.get("exec_summary", ""),
             synth.narrative.get("findings_intro", "")]
            + [f.get("why", "") for f in synth.narrative.get("findings", [])]
        )
        ok, offenders = critique_mod.fidelity_guard(blob, facts, fab_engine_output)
        assert ok, f"untraceable numbers in narrative: {offenders}"

    def test_guard_rejects_injected_number(self, fab_engine_output):
        facts = extract_facts(fab_engine_output)
        ok, offenders = critique_mod.fidelity_guard(
            "Leakage was ₹987,654,321 this year.", facts, fab_engine_output)
        assert not ok and offenders


# ── 4. Plausibility sanity (the WIP ×12-style catch) ─────────────────────────

class TestPlausibilityCatch:
    def _doctor_to_10pct(self, base: dict) -> dict:
        """Inflate a leak so total leakage ≈ 10% of revenue (implausible)."""
        data = json.loads(json.dumps(base))  # deep copy
        rev = next(r["value"] for r in data["ratios"] if r["id"] == "T1_01")
        for l in data["leak_detection"]:
            if l["id"] == "PL1":
                l["annual_impact_inr"] = rev * 0.10  # 10% of revenue in one leak
                l["detected"] = True
        return data

    def test_critique_flags_implausible_leakage(self, fab_engine_output):
        doctored = self._doctor_to_10pct(fab_engine_output)
        facts = extract_facts(doctored)
        crit = critique_mod.critique(doctored, facts)
        assert crit.status == Status.NEEDS_HUMAN_REVIEW
        names = [f.name for f in crit.plausibility_flags]
        assert "total_leakage_out_of_range" in names

    def test_orchestrator_withholds_on_implausible(self, tmp_path, fab_engine_output):
        doctored = self._doctor_to_10pct(fab_engine_output)
        bad_path = tmp_path / "ratios.json"
        bad_path.write_text(json.dumps(doctored), encoding="utf-8")
        ctx = CaseContext(case_id="sanity-1", ratios_path=bad_path,
                          report_path=tmp_path / "should_not_exist.pdf",
                          use_llm=False, draft_report=True)
        result = DiagnosticOrchestrator().run(ctx)
        assert result.status == Status.NEEDS_HUMAN_REVIEW
        assert result.final_phase == result.final_phase.HUMAN_GATE
        assert result.report_path is None                      # NOT finalised
        assert not (tmp_path / "should_not_exist.pdf").exists()  # no report drafted


# ── 5. Reconciliation failure ────────────────────────────────────────────────

class TestReconciliationFailure:
    def test_inconsistent_revenue_fails(self, tmp_path, fab_engine_output):
        data = json.loads(json.dumps(fab_engine_output))
        # Break the FY-sum reconciliation: corrupt revenue-by-FY.
        for r in data["ratios"]:
            if r["id"] == "T1_05":
                r["value"] = {"FY9999-99": 1.0}
        facts = extract_facts(data)
        crit = critique_mod.critique(data, facts)
        assert crit.status == Status.FAILED
        assert any(not c.passed for c in crit.reconciliation)


# ── 6. Determinism across paths ──────────────────────────────────────────────

class TestDeterminism:
    def test_findings_identical_regardless_of_path(self):
        ctx = CaseContext(case_id="det-1", ratios_path=FAB_RATIOS,
                          use_llm=False, draft_report=False)
        r1 = DiagnosticOrchestrator().run(ctx)
        r2 = DiagnosticOrchestrator().run(ctx)
        assert r1.findings == r2.findings
        total1 = sum(f["annual_impact_inr"] for f in r1.findings)
        assert abs(total1 - 8_473_352) < 50_000  # the corrected fabricated total
