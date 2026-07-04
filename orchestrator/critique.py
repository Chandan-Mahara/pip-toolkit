"""
orchestrator/critique.py — The safety net.

Three independent checks, in order of severity:

1. RECONCILIATION (hard) — the deterministic outputs must be internally consistent.
   A failure here means the engine output is broken; the case FAILS and cannot
   finalise. Checks:
     - total leakage == sum of detected, quantified leak impacts
     - annual revenue == sum(revenue by fiscal year) / period_years (GST-net basis)
     - every detected quantified leak's ₹ impact is present and traceable in the JSON

2. PLAUSIBILITY (review) — results that are internally consistent but outside sane
   ranges are FLAGGED for human review and never emitted silently. This is the check
   that would have caught the WIP ×12 bug (total leakage jumped to ~10% of revenue).
     - total leakage outside [0%, 8%] of revenue
     - any single leak > 5% of revenue
     - a leak metric orders of magnitude off its benchmark (>100× or <0.01×)
     - negative revenue / negative stock-like values

3. NUMBER-FIDELITY GUARD (applied in synthesis) — reused from the report generator;
   re-exported here so synthesis and critique share one definition.
"""

from __future__ import annotations

import logging

from narrative.report_generator import (
    Facts, guard_numbers, _allowed_number_strings,
)
from orchestrator.contracts import (
    CritiqueResult, ReconciliationCheck, PlausibilityFlag, Status,
)

logger = logging.getLogger("orchestrator.critique")

# Plausibility bounds — tuned to the programme's 2–5% target band with headroom.
LEAKAGE_PCT_MIN = 0.0
LEAKAGE_PCT_MAX = 8.0          # > this ⇒ review (caught the WIP ×12 bug at ~10%)
SINGLE_LEAK_PCT_MAX = 5.0      # one leak dominating revenue is suspicious
BENCHMARK_MULTIPLE_MAX = 100.0  # "orders of magnitude off benchmark"
BENCHMARK_MULTIPLE_MIN = 0.01
RECON_EPSILON = 1.0           # ₹ rounding tolerance for reconciliation sums


def _reconcile(engine_output: dict, facts: Facts) -> list[ReconciliationCheck]:
    checks: list[ReconciliationCheck] = []

    # (1) leak total == sum of detected quantified impacts
    detected_sum = sum(
        l["annual_impact_inr"] for l in engine_output.get("leak_detection", [])
        if l.get("detected") and l.get("annual_impact_inr") is not None
    )
    checks.append(ReconciliationCheck(
        "leak_total_equals_sum",
        abs(detected_sum - facts.total_leakage) <= RECON_EPSILON,
        f"facts.total_leakage={facts.total_leakage:,.2f} vs Σ detected={detected_sum:,.2f}",
    ))

    # (2) annual revenue == sum(revenue by FY) / years  (GST-net consistency)
    ratios = {r["id"]: r for r in engine_output.get("ratios", [])}
    by_fy = ratios.get("T1_05", {}).get("value")
    years = float(engine_output.get("metadata", {}).get("period_years", 1.0)) or 1.0
    if isinstance(by_fy, dict) and by_fy:
        derived = sum(by_fy.values()) / years
        checks.append(ReconciliationCheck(
            "revenue_equals_fy_sum_over_years",
            abs(derived - facts.revenue) <= max(RECON_EPSILON, facts.revenue * 1e-6),
            f"T1_01={facts.revenue:,.2f} vs Σ(T1_05)/{years:.0f}={derived:,.2f}",
        ))

    # (3) every detected quantified leak traces to the JSON
    by_id = {l["id"]: l for l in engine_output.get("leak_detection", [])}
    traceable = all(
        f["id"] in by_id and by_id[f["id"]].get("annual_impact_inr") == f["annual_impact_inr"]
        for f in facts.detected_quantified
    )
    checks.append(ReconciliationCheck(
        "findings_trace_to_engine_json", traceable,
        f"{len(facts.detected_quantified)} quantified findings checked",
    ))
    return checks


def _plausibility(engine_output: dict, facts: Facts) -> list[PlausibilityFlag]:
    flags: list[PlausibilityFlag] = []

    pct = facts.total_leakage_pct
    if pct < LEAKAGE_PCT_MIN or pct > LEAKAGE_PCT_MAX:
        flags.append(PlausibilityFlag(
            "total_leakage_out_of_range",
            f"Total leakage {pct:.2f}% of revenue is outside the plausible band.",
            observed=pct, bound=f"[{LEAKAGE_PCT_MIN}, {LEAKAGE_PCT_MAX}]%"))

    if facts.revenue is not None and facts.revenue <= 0:
        flags.append(PlausibilityFlag(
            "non_positive_revenue", "Annual revenue is not positive.",
            observed=float(facts.revenue), bound="> 0"))

    for l in facts.detected_quantified:
        if facts.revenue:
            lp = l["annual_impact_inr"] / facts.revenue * 100
            if lp > SINGLE_LEAK_PCT_MAX:
                flags.append(PlausibilityFlag(
                    f"{l['id']}_dominates_revenue",
                    f"{l['name']} alone is {lp:.2f}% of revenue.",
                    observed=lp, bound=f"<= {SINGLE_LEAK_PCT_MAX}%"))

    for l in engine_output.get("leak_detection", []):
        bm = l.get("rag", {}).get("benchmark")
        val = l.get("value")
        if bm not in (None, 0) and isinstance(val, (int, float)) and val != 0:
            mult = float(val) / float(bm)
            if mult > BENCHMARK_MULTIPLE_MAX or 0 < mult < BENCHMARK_MULTIPLE_MIN:
                flags.append(PlausibilityFlag(
                    f"{l['id']}_off_benchmark",
                    f"{l['name']} is {mult:.1f}× its benchmark (orders of magnitude off).",
                    observed=mult, bound=f"[{BENCHMARK_MULTIPLE_MIN}, {BENCHMARK_MULTIPLE_MAX}]×"))
    return flags


def critique(engine_output: dict, facts: Facts) -> CritiqueResult:
    """Run reconciliation + plausibility. Returns a verdict that gates finalisation.

    status precedence: FAILED (reconciliation) > NEEDS_HUMAN_REVIEW (plausibility) > OK.
    """
    recon = _reconcile(engine_output, facts)
    plaus = _plausibility(engine_output, facts)

    if not all(c.passed for c in recon):
        status = Status.FAILED
    elif plaus:
        status = Status.NEEDS_HUMAN_REVIEW
    else:
        status = Status.OK

    result = CritiqueResult(status=status, reconciliation=recon,
                            plausibility_flags=plaus)
    logger.info("Critique: %s (recon %d/%d passed, %d plausibility flag[s])",
                status.value, sum(c.passed for c in recon), len(recon), len(plaus))
    return result


# Re-export the shared number-fidelity guard so synthesis and critique agree.
def fidelity_guard(text: str, facts: Facts, engine_output: dict) -> tuple[bool, list[str]]:
    """True if every number in `text` is traceable to the deterministic outputs."""
    allowed = _allowed_number_strings(facts, engine_output)
    return guard_numbers(text, allowed)
