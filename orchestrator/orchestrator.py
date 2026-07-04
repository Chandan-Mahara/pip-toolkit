"""
orchestrator/orchestrator.py — The workflow state machine.

Graph (happy path):

    PLAN ──> EXECUTE ──> CRITIQUE ──> SYNTHESIZE ──> HUMAN_GATE ──> ACT ──> DONE
                │            │                            │
                │ DATA_      │ FAILED                     │ NEEDS_HUMAN_REVIEW
                │ INSUFFICIENT (reconciliation)           │ or not approved
                ▼            ▼                            ▼
              STOPPED      STOPPED                      STOPPED (draft returned)

Contract:
  * The orchestrator only SEQUENCES deterministic tools from the registry and the
    LLM-written narrative. It computes no business numbers itself.
  * Deterministic findings are identical regardless of the path the planner picks.
  * It stops GRACEFULLY (never fabricates) when evidence is missing (DATA_INSUFFICIENT)
    or inconsistent (reconciliation FAILED), and it withholds finalisation when a
    plausibility flag fires (NEEDS_HUMAN_REVIEW) — returning the draft + flags for a
    human to review.
  * Anything beyond analysis / report drafting (tools with requires_approval=True)
    runs only when ctx.approved is True.
"""

from __future__ import annotations

import logging

from narrative.report_generator import extract_facts
from orchestrator.audit import AuditLog
from orchestrator.contracts import (
    CaseContext, OrchestratorResult, DiagnosticPath, DIAGNOSTIC_PATHS,
    Phase, Status,
)
from orchestrator import planner as planner_mod
from orchestrator import critique as critique_mod
from orchestrator import synthesis as synthesis_mod
from orchestrator import run_store
from orchestrator.registry import get_tool

logger = logging.getLogger("orchestrator")


def _apply_run_defaults(ctx: CaseContext, run_dir) -> None:
    """When bundling into a per-run folder, send any UNSPECIFIED output path there so
    nothing lands in (and clobbers) a shared project folder. Explicit paths are left
    untouched and simply copied into the run folder at the end."""
    from pathlib import Path
    if ctx.extractor_dir is None:
        ctx.extractor_dir = Path(run_dir) / "tables"
    if ctx.ratios_path is None:
        ctx.ratios_path = Path(run_dir) / "ratios.json"
    if ctx.audit_path is None:
        ctx.audit_path = Path(run_dir) / "audit.json"
    if ctx.report_path is None:
        ctx.report_path = Path(run_dir) / "report.pdf"


class DiagnosticOrchestrator:
    """Drives one case through the workflow graph with full audit logging."""

    def run(self, ctx: CaseContext) -> OrchestratorResult:
        audit = AuditLog(ctx.case_id)
        state: dict = {}

        # ── Allocate a self-contained per-run folder (multi-run safe) ──────
        if ctx.runs_root is not None:
            run_dir = run_store.allocate_run_dir(ctx.runs_root, ctx.case_id)
            state["run_dir"] = str(run_dir)
            _apply_run_defaults(ctx, run_dir)
            audit.record(Phase.PLAN.value, "run_dir_allocated",
                         "Artefacts bundled into a fresh per-run folder.",
                         {"run_dir": str(run_dir)})

        # ── PLAN ──────────────────────────────────────────────────────────
        decision = planner_mod.plan(ctx)
        audit.record(Phase.PLAN.value, f"selected_path={decision.path.value}",
                     decision.rationale, {"source": decision.source})

        # ── EXECUTE (data-acquisition tools for the chosen path) ───────────
        for tool_name in DIAGNOSTIC_PATHS[decision.path]:
            spec = get_tool(tool_name)
            if spec.requires_approval and not ctx.approved:
                return self._stop(ctx, audit, decision.path, Phase.EXECUTE,
                                  Status.NEEDS_HUMAN_REVIEW,
                                  f"Tool {tool_name} requires human approval.",
                                  state=state)
            result = spec.func(ctx, state)
            audit.record(Phase.EXECUTE.value, f"tool={tool_name}:{result.status.value}",
                         result.summary, result.output)
            if result.status == Status.DATA_INSUFFICIENT:
                return self._stop(ctx, audit, decision.path, Phase.EXECUTE,
                                  Status.DATA_INSUFFICIENT,
                                  f"{tool_name}: {result.summary}. "
                                  "More data required — nothing fabricated.", state=state)
            if result.status == Status.FAILED:
                return self._stop(ctx, audit, decision.path, Phase.EXECUTE,
                                  Status.FAILED, f"{tool_name}: {result.summary}",
                                  state=state)

        engine_output = state.get("engine_output")
        if not engine_output:
            return self._stop(ctx, audit, decision.path, Phase.EXECUTE,
                              Status.DATA_INSUFFICIENT,
                              "No engine output produced — cannot diagnose.", state=state)

        # Deterministic facts — the single source of every number downstream.
        facts = extract_facts(engine_output, company=ctx.company, period=ctx.period)

        # ── CRITIQUE (the safety net) ──────────────────────────────────────
        crit = critique_mod.critique(engine_output, facts)
        audit.record(Phase.CRITIQUE.value, f"verdict={crit.status.value}",
                     self._critique_rationale(crit),
                     {"reconciliation": [c.name for c in crit.reconciliation if not c.passed],
                      "plausibility": [f.name for f in crit.plausibility_flags]})
        if crit.status == Status.FAILED:
            return self._stop(ctx, audit, decision.path, Phase.CRITIQUE,
                              Status.FAILED,
                              "Reconciliation failed — deterministic outputs are "
                              "internally inconsistent. Halting.", crit=crit,
                              facts=facts, state=state)

        # ── SYNTHESIZE (guarded narrative) ─────────────────────────────────
        synth = synthesis_mod.synthesize(
            facts, engine_output, use_llm=ctx.use_llm,
            focus=decision.path.value)
        audit.record(Phase.SYNTHESIZE.value, f"exec_source={synth.exec_source}",
                     "Narrative drafted; all numbers rendered from engine JSON, "
                     "LLM prose number-guarded.",
                     {"guard_rejected": synth.guard_rejected})

        findings = [
            {"id": l["id"], "name": l["name"],
             "annual_impact_inr": l.get("annual_impact_inr"),
             "value": l.get("value"), "rag": l.get("rag", {}).get("flag")}
            for l in facts.detected_quantified
        ]

        # ── HUMAN_GATE ─────────────────────────────────────────────────────
        # Plausibility flags ⇒ withhold finalisation; return the draft for review.
        if crit.status == Status.NEEDS_HUMAN_REVIEW:
            audit.record(Phase.HUMAN_GATE.value, "withheld",
                         "Plausibility flag(s) raised — draft withheld for human "
                         "review; not finalised, no report drafted.")
            return self._finish(ctx, audit, decision.path, Phase.HUMAN_GATE,
                                Status.NEEDS_HUMAN_REVIEW, synth, crit, facts,
                                findings,
                                "Draft complete but flagged for human review.",
                                state=state)
        audit.record(Phase.HUMAN_GATE.value, "cleared",
                     "Critique passed; report drafting is permitted (analysis-only "
                     "action, no external side effects).")

        # ── ACT (report drafting — allowed; external tools gated by approval) ─
        report_path = None
        if ctx.draft_report:
            spec = get_tool("generate_report")
            if spec.requires_approval and not ctx.approved:
                audit.record(Phase.ACT.value, "report_skipped",
                             "Report tool requires approval and none was given.")
            else:
                res = spec.func(ctx, state)
                audit.record(Phase.ACT.value, f"generate_report:{res.status.value}",
                             res.summary, res.output)
                if res.status == Status.OK:
                    report_path = state.get("report_path")

        return self._finish(ctx, audit, decision.path, Phase.DONE, Status.OK,
                            synth, crit, facts, findings,
                            "Diagnostic complete.", report_path, state=state)

    # ── helpers ────────────────────────────────────────────────────────────

    @staticmethod
    def _critique_rationale(crit) -> str:
        if crit.status == Status.FAILED:
            failed = [c.name for c in crit.reconciliation if not c.passed]
            return f"Reconciliation failed: {failed}"
        if crit.status == Status.NEEDS_HUMAN_REVIEW:
            return f"Plausibility flags: {[f.name for f in crit.plausibility_flags]}"
        return "All reconciliation checks passed; results within plausible bounds."

    def _stop(self, ctx, audit, path, phase, status, message, crit=None, facts=None,
              state=None):
        audit.record(Phase.STOPPED.value, f"status={status.value}", message)
        self._persist_audit(ctx, audit)
        run_dir = self._bundle(ctx, state or {}, indexed=False)
        return OrchestratorResult(
            case_id=ctx.case_id, status=status, path=path, final_phase=Phase.STOPPED,
            critique=crit, message=message, audit_log=audit.entries, run_dir=run_dir,
            findings=[] if facts is None else [
                {"id": l["id"], "name": l["name"],
                 "annual_impact_inr": l.get("annual_impact_inr")}
                for l in facts.detected_quantified],
        )

    def _finish(self, ctx, audit, path, phase, status, synth, crit, facts,
                findings, message, report_path=None, state=None):
        self._persist_audit(ctx, audit)
        run_dir = self._bundle(ctx, state or {}, indexed=status == Status.OK)
        return OrchestratorResult(
            case_id=ctx.case_id, status=status, path=path, final_phase=phase,
            narrative=synth.narrative, critique=crit, findings=findings,
            report_path=report_path, run_dir=run_dir, message=message,
            audit_log=audit.entries,
        )

    @staticmethod
    def _bundle(ctx, state, *, indexed: bool) -> str | None:
        """Collect artefacts into the per-run folder and (for a successful run) add
        an index row. Never lets bundling crash a completed diagnosis."""
        if ctx.runs_root is None or "run_dir" not in state:
            return None
        run_dir = state["run_dir"]
        try:
            run_store.finalize_run(run_dir, ctx, state)
            if indexed:
                ratios = state.get("ratios_path") or ctx.ratios_path
                if ratios and __import__("pathlib").Path(ratios).exists():
                    run_store.index_run(
                        __import__("pathlib").Path(ctx.runs_root) / run_store.INDEX_DB_NAME,
                        case_id=ctx.case_id,
                        workbook=str(ctx.workbook_path) if ctx.workbook_path else None,
                        run_dir=run_dir, ratios_path=ratios)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Run bundling failed (%s) — files may be incomplete",
                           type(exc).__name__)
        return str(run_dir)

    @staticmethod
    def _persist_audit(ctx, audit):
        if ctx.audit_path:
            try:
                audit.persist(ctx.audit_path)
            except Exception as exc:  # noqa: BLE001 — audit persistence must never crash a run
                logger.warning("Failed to persist audit log: %s", type(exc).__name__)
