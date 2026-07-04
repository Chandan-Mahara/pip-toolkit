"""
orchestrator/planner.py — Decide WHICH predefined diagnostic path to run.

The planner is deliberately constrained for auditability and reproducibility:

  * It may ONLY return a DiagnosticPath from the fixed enum — it can never invent a
    new action or tool. Every path maps to a fixed tool sequence in contracts.py.
  * The deterministic default is computed first from the case context (what artefacts
    exist). This is what runs with NO LLM key.
  * If an LLM is available, it may OVERRIDE the default — but only by choosing another
    value from the SAME fixed enum. Its choice is validated; anything off-menu is
    discarded and the deterministic default stands. The LLM picks WHAT to investigate;
    it never changes any computed number.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from narrative import llm_provider
from orchestrator.contracts import CaseContext, DiagnosticPath

logger = logging.getLogger("orchestrator.planner")


@dataclass
class PlanDecision:
    path: DiagnosticPath
    rationale: str
    source: str          # "deterministic" or "<provider>:<model>"


def _deterministic_default(ctx: CaseContext) -> PlanDecision:
    """Choose a path from what already exists on disk. No LLM involved."""
    if ctx.workbook_path and Path(ctx.workbook_path).exists() \
            and (ctx.mapping_path or ctx.auto_map):
        how = "mapping spec present" if ctx.mapping_path else "auto-map requested"
        return PlanDecision(DiagnosticPath.EXCEL_DIAGNOSTIC,
                            f"Workbook + {how} → general Excel ingest, then run "
                            "engine.", "deterministic")
    if ctx.input_dir and Path(ctx.input_dir).exists() and any(Path(ctx.input_dir).glob("*.xml")):
        return PlanDecision(DiagnosticPath.FULL_DIAGNOSTIC,
                            "Raw Tally XML present → extract, then run engine.",
                            "deterministic")
    if ctx.extractor_dir and Path(ctx.extractor_dir).exists():
        return PlanDecision(DiagnosticPath.ENGINE_ONLY,
                            "Clean extractor tables present → run engine directly.",
                            "deterministic")
    if ctx.ratios_path and Path(ctx.ratios_path).exists():
        return PlanDecision(DiagnosticPath.REPORT_ONLY,
                            "Existing ratios.json present → critique + synthesise.",
                            "deterministic")
    # Nothing to work with — let the orchestrator surface DATA_INSUFFICIENT.
    return PlanDecision(DiagnosticPath.FULL_DIAGNOSTIC,
                        "No artefacts found; defaulting to full path (will stop if "
                        "inputs are truly absent).", "deterministic")


_PLANNER_SYSTEM = (
    "You are a workflow planner for a financial diagnostic system. Choose exactly ONE "
    "diagnostic path from the allowed list. Reply with ONLY the path's machine name, "
    "nothing else. Do not invent paths. Do not output numbers or analysis."
)


def plan(ctx: CaseContext) -> PlanDecision:
    """Return the diagnostic path to run. LLM may override only within the enum."""
    default = _deterministic_default(ctx)

    if not ctx.use_llm:
        return default

    cfg = llm_provider.resolve_provider()
    if cfg.provider == "none" or not cfg.available:
        return default

    allowed = ", ".join(p.value for p in DiagnosticPath)
    user = (
        f"Allowed paths: {allowed}.\n"
        f"Case context: input_dir_present={bool(ctx.input_dir and Path(ctx.input_dir).exists())}, "
        f"extractor_dir_present={bool(ctx.extractor_dir and Path(ctx.extractor_dir).exists())}, "
        f"ratios_present={bool(ctx.ratios_path and Path(ctx.ratios_path).exists())}.\n"
        f"Deterministic suggestion: {default.path.value}.\n"
        "Reply with one path machine name."
    )
    raw = llm_provider.generate(_PLANNER_SYSTEM, user, cfg, max_tokens=20, temperature=0.0)
    if not raw:
        return default

    choice = raw.strip().lower().split()[0] if raw.strip() else ""
    for p in DiagnosticPath:
        if p.value == choice:
            if p == default.path:
                return PlanDecision(p, f"LLM confirmed deterministic default ({p.value}).",
                                    f"{cfg.provider}:{cfg.model}")
            return PlanDecision(p, f"LLM chose {p.value} over default {default.path.value}.",
                                f"{cfg.provider}:{cfg.model}")

    logger.warning("LLM returned off-menu path %r — keeping deterministic default %s",
                   raw[:40], default.path.value)
    return default
