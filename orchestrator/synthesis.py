"""
orchestrator/synthesis.py — Turn verified findings into a concise narrative.

Synthesis reuses the report generator's deterministic template narrative and its
number-fidelity guard. The LLM (if available) only rephrases the executive summary;
its output is guarded so any number not traceable to the deterministic outputs is
rejected and the template is kept. With no LLM key, synthesis is fully deterministic.

Numbers in the narrative are NEVER produced by the LLM — they are rendered from the
engine JSON via the report generator's facts.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from narrative.report_generator import (
    Facts, build_template_narrative, enhance_with_llm,
)
from orchestrator.critique import fidelity_guard

logger = logging.getLogger("orchestrator.synthesis")


@dataclass
class SynthesisResult:
    narrative: dict
    exec_source: str = "template"     # "template" or "<provider>:<model>"
    guard_rejected: bool = False      # True if an LLM claim failed the number guard
    findings: list[dict] = field(default_factory=list)


def synthesize(facts: Facts, engine_output: dict, *, use_llm: bool = True,
               focus: str | None = None) -> SynthesisResult:
    """Produce the diagnostic narrative.

    Args:
        facts: deterministic facts extracted from the engine JSON.
        engine_output: the raw engine result (for the number-fidelity allow-set).
        use_llm: enhance the exec summary via the LLM if a key is available.
        focus: optional planner hint (e.g. "leaks") — informational only; it does
               NOT change any number, only what the prose emphasises.
    """
    # 1. Deterministic narrative — always correct, always available.
    narrative = build_template_narrative(facts)
    exec_source = "template"
    guard_rejected = False

    # 2. Optional LLM enhancement (already number-guarded inside enhance_with_llm).
    if use_llm:
        narrative, audit = enhance_with_llm(facts, engine_output, narrative)
        exec_source = audit.get("exec_source", "template")
        guard_rejected = audit.get("rejected", 0) > 0

    # 3. Belt-and-braces: re-guard the ENTIRE assembled narrative as one string.
    #    If anything slipped a stray number through, fall back to the template.
    blob = " ".join(
        [narrative.get("exec_summary", ""), narrative.get("findings_intro", "")]
        + [f.get("why", "") for f in narrative.get("findings", [])]
    )
    ok, offenders = fidelity_guard(blob, facts, engine_output)
    if not ok:
        logger.warning("Synthesis number-guard caught untraceable token(s): %s — "
                       "reverting to deterministic template", offenders)
        narrative = build_template_narrative(facts)
        exec_source = "template (guard fallback)"
        guard_rejected = True

    if focus:
        narrative["focus"] = focus

    return SynthesisResult(
        narrative=narrative,
        exec_source=exec_source,
        guard_rejected=guard_rejected,
        findings=narrative.get("findings", []),
    )
