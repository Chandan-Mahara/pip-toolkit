"""
orchestrator/ — Agentic reasoning layer on top of the deterministic PIP engine.

This package sequences the existing deterministic modules (extraction, ratio engine,
report generator). It NEVER reimplements their logic and NEVER alters a computed
figure. The LLM (via narrative.llm_provider) only decides WHICH predefined path to
run and writes NARRATIVE prose — both are number-guarded and fall back to a
deterministic default when no LLM key is present.

Public entry point:
    from orchestrator import DiagnosticOrchestrator, CaseContext
    result = DiagnosticOrchestrator().run(CaseContext(...))
"""

from orchestrator.contracts import (
    CaseContext, OrchestratorResult, DiagnosticPath, Phase, Status,
    ToolResult, CritiqueResult, AuditEntry,
)
from orchestrator.orchestrator import DiagnosticOrchestrator

__all__ = [
    "DiagnosticOrchestrator", "CaseContext", "OrchestratorResult",
    "DiagnosticPath", "Phase", "Status", "ToolResult", "CritiqueResult",
    "AuditEntry",
]
