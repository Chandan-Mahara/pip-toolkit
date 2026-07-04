"""
orchestrator/contracts.py — Typed interfaces for the orchestration contract.

Everything that crosses a phase boundary (plan → execute → critique → synthesize →
gate) is a typed dataclass here, so the workflow is explicit and auditable. No
business logic lives in this file — only the shapes of the data.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any


# ── Enums ────────────────────────────────────────────────────────────────────

class Phase(str, Enum):
    """Workflow graph nodes. Order is the happy-path order."""
    PLAN = "plan"
    EXECUTE = "execute"
    CRITIQUE = "critique"
    SYNTHESIZE = "synthesize"
    HUMAN_GATE = "human_gate"
    ACT = "act"
    DONE = "done"
    STOPPED = "stopped"


class Status(str, Enum):
    OK = "ok"
    DATA_INSUFFICIENT = "data_insufficient"   # not enough evidence — ask / stop
    NEEDS_HUMAN_REVIEW = "needs_human_review"  # plausibility flag — never silent
    FAILED = "failed"                          # reconciliation broke — hard stop


class DiagnosticPath(str, Enum):
    """The ONLY paths the planner may choose. It can never invent a new one."""
    FULL_DIAGNOSTIC = "full_diagnostic"   # extract → engine → critique → synth → report
    ENGINE_ONLY = "engine_only"           # engine → critique → synth (inputs already extracted)
    REPORT_ONLY = "report_only"           # load existing ratios.json → critique → synth → report
    EXCEL_DIAGNOSTIC = "excel_diagnostic" # any workbook + approved mapping → engine → report


# Fixed tool sequences per path (data-acquisition tools only; critique/synthesis/
# gate/act run for every path). The planner selects a key; it never edits a value.
DIAGNOSTIC_PATHS: dict[DiagnosticPath, list[str]] = {
    DiagnosticPath.FULL_DIAGNOSTIC: ["run_extraction", "run_engine"],
    DiagnosticPath.ENGINE_ONLY: ["run_engine"],
    DiagnosticPath.REPORT_ONLY: ["load_ratios"],
    DiagnosticPath.EXCEL_DIAGNOSTIC: ["run_general_ingest", "run_engine"],
}


# ── Case + results ───────────────────────────────────────────────────────────

@dataclass
class CaseContext:
    """Everything the orchestrator needs to run one diagnostic case."""
    case_id: str
    # Inputs / artefact locations (mirror the existing CLI conventions).
    input_dir: Path | None = None          # messy Tally XML (for run_extraction)
    extractor_dir: Path | None = None      # 6 clean CSVs (engine input)
    clean_dir: Path | None = None          # supplementary clean tables
    ratios_path: Path | None = None        # engine output JSON
    report_path: Path | None = None        # diagnostic PDF output
    workbook_path: Path | None = None      # any .xlsx (for run_general_ingest)
    mapping_path: Path | None = None       # APPROVED mapping spec for that workbook
    auto_map: bool = False                 # infer the mapping automatically (saved for review)
    company: str | None = None
    period: str | None = None
    # Behaviour switches.
    use_llm: bool = True                   # LLM is enhancement, never a dependency
    draft_report: bool = True              # run the report generator after the gate
    approved: bool = False                 # human approval for approval-gated actions
    audit_path: Path | None = None         # where to persist the audit log
    runs_root: Path | None = None          # if set, bundle artefacts under runs_root/<case>_<ts>/

    def __post_init__(self):
        for attr in ("input_dir", "extractor_dir", "clean_dir", "ratios_path",
                     "report_path", "workbook_path", "mapping_path", "audit_path",
                     "runs_root"):
            v = getattr(self, attr)
            if v is not None and not isinstance(v, Path):
                setattr(self, attr, Path(v))


@dataclass
class ToolResult:
    """Outcome of a single deterministic tool call."""
    tool: str
    status: Status
    summary: str = ""
    output: dict[str, Any] = field(default_factory=dict)  # NOT logged verbatim (may be large)
    error: str | None = None


@dataclass
class ReconciliationCheck:
    name: str
    passed: bool
    detail: str


@dataclass
class PlausibilityFlag:
    name: str
    detail: str
    observed: float | None = None
    bound: str = ""


@dataclass
class CritiqueResult:
    """The safety net's verdict. status drives whether the case can finalise."""
    status: Status
    reconciliation: list[ReconciliationCheck] = field(default_factory=list)
    guard_violations: list[str] = field(default_factory=list)
    plausibility_flags: list[PlausibilityFlag] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == Status.OK


@dataclass
class AuditEntry:
    phase: str
    action: str
    rationale: str
    detail: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class OrchestratorResult:
    case_id: str
    status: Status
    path: DiagnosticPath | None
    final_phase: Phase
    narrative: dict[str, Any] = field(default_factory=dict)
    critique: CritiqueResult | None = None
    findings: list[dict[str, Any]] = field(default_factory=list)
    report_path: str | None = None
    run_dir: str | None = None             # self-contained per-run artefact folder
    message: str = ""
    audit_log: list[AuditEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe view (enums → values) for persistence / inspection."""
        d = asdict(self)
        d["status"] = self.status.value
        d["path"] = self.path.value if self.path else None
        d["final_phase"] = self.final_phase.value
        if self.critique:
            d["critique"]["status"] = self.critique.status.value
        return d
