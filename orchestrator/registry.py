"""
orchestrator/registry.py — The fixed, typed TOOL REGISTRY.

The orchestrator may ONLY call tools defined here. Each tool is a thin wrapper that
delegates to an existing deterministic module — it never re-implements business
logic. Tools return a typed ToolResult and, on missing inputs, the DATA_INSUFFICIENT
status so the orchestrator can stop gracefully instead of fabricating.

To extend the system: add a new deterministic module, then register one wrapper
here. The planner and orchestrator pick it up automatically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from extractor.data_extractor import run_extraction as _run_extraction
from engine.ratio_engine import run_engine as _run_engine
from narrative.report_generator import load_ratios as _load_ratios, generate_report as _generate_report
from orchestrator.contracts import CaseContext, ToolResult, Status

logger = logging.getLogger("orchestrator.registry")


@dataclass(frozen=True)
class ToolSpec:
    """Static description of a callable deterministic tool."""
    name: str
    description: str
    func: Callable[[CaseContext, dict], ToolResult]
    produces: str                      # the state key it populates
    requires_approval: bool = False    # True ⇒ external/irreversible ⇒ human gate


# ── Tool wrappers ────────────────────────────────────────────────────────────
# Signature for every wrapper: (ctx, state) -> ToolResult.
# `state` is the mutable run scratchpad (carries engine_output between tools).

def _tool_run_extraction(ctx: CaseContext, state: dict) -> ToolResult:
    if not ctx.input_dir or not Path(ctx.input_dir).exists():
        return ToolResult("run_extraction", Status.DATA_INSUFFICIENT,
                          summary=f"input_dir missing: {ctx.input_dir}")
    if not any(Path(ctx.input_dir).glob("*.xml")):
        return ToolResult("run_extraction", Status.DATA_INSUFFICIENT,
                          summary=f"no Tally XML found in {ctx.input_dir}")
    out_dir = ctx.extractor_dir or Path("extractor_output")
    tables = _run_extraction(Path(ctx.input_dir), Path(out_dir))
    state["extractor_dir"] = Path(out_dir)
    return ToolResult("run_extraction", Status.OK,
                      summary=f"extracted {len(tables)} tables to {out_dir}",
                      output={"tables": list(tables.keys())})


def _tool_run_engine(ctx: CaseContext, state: dict) -> ToolResult:
    ext_dir = state.get("extractor_dir") or ctx.extractor_dir
    if not ext_dir or not Path(ext_dir).exists():
        return ToolResult("run_engine", Status.DATA_INSUFFICIENT,
                          summary=f"extractor_dir missing: {ext_dir}")
    if ctx.clean_dir:
        clean_dir = ctx.clean_dir
    elif state.get("from_general_ingest"):
        # A foreign workbook has NO fabricated supplementary tables — never mix
        # datasets/clean (Prakash) into another company's diagnosis. An empty dir
        # makes every supplementary table an honest absence (engine is hardened).
        # Use a throwaway temp dir so this scratch never pollutes the run folder.
        import tempfile
        clean_dir = Path(tempfile.mkdtemp(prefix="pip_no_supp_"))
    else:
        clean_dir = Path("datasets/clean")
    out_path = ctx.ratios_path or Path("engine_output/ratios.json")
    result = _run_engine(Path(ext_dir), Path(clean_dir), Path(out_path))
    state["engine_output"] = result
    state["ratios_path"] = Path(out_path)
    n_leaks = len(result.get("leak_detection", []))
    return ToolResult("run_engine", Status.OK,
                      summary=f"engine produced {n_leaks} leak checks → {out_path}",
                      output={"ratios_path": str(out_path)})


def _tool_load_ratios(ctx: CaseContext, state: dict) -> ToolResult:
    path = ctx.ratios_path
    if not path or not Path(path).exists():
        return ToolResult("load_ratios", Status.DATA_INSUFFICIENT,
                          summary=f"ratios.json not found: {path}")
    try:
        data = _load_ratios(path)   # also guards against clean/ground-truth sources
    except ValueError as exc:
        return ToolResult("load_ratios", Status.FAILED, summary=str(exc), error=str(exc))
    state["engine_output"] = data
    state["ratios_path"] = Path(path)
    return ToolResult("load_ratios", Status.OK,
                      summary=f"loaded ratios from {path}",
                      output={"ratios_path": str(path)})


def _tool_run_general_ingest(ctx: CaseContext, state: dict) -> ToolResult:
    """Any workbook → 6 standard tables via an APPROVED mapping spec.

    The human-approval gate lives in the tool itself (ingest_general raises on an
    unapproved mapping); here it surfaces as NEEDS_HUMAN_REVIEW so the orchestrator
    stops cleanly instead of crashing.
    """
    from extractor.general_ingest import ingest_general, load_mapping, \
        MappingNotApprovedError
    from extractor.auto_map import infer_and_save, AutoMapError

    if not ctx.workbook_path or not Path(ctx.workbook_path).exists():
        return ToolResult("run_general_ingest", Status.DATA_INSUFFICIENT,
                          summary=f"workbook missing: {ctx.workbook_path}")

    mapping = None
    if ctx.mapping_path and Path(ctx.mapping_path).exists():
        mapping = load_mapping(ctx.mapping_path)
    elif ctx.auto_map:
        try:
            mapping, saved = infer_and_save(ctx.workbook_path, use_llm=ctx.use_llm)
            state["auto_mapping_path"] = str(saved)
        except AutoMapError as exc:
            return ToolResult("run_general_ingest", Status.DATA_INSUFFICIENT,
                              summary=str(exc))
    else:
        return ToolResult("run_general_ingest", Status.DATA_INSUFFICIENT,
                          summary=f"mapping spec missing: {ctx.mapping_path} "
                                  "(provide --mapping, or --auto-map to infer one)")
    out_dir = ctx.extractor_dir or Path("general_output")
    try:
        tables = ingest_general(ctx.workbook_path, mapping, out_dir)
    except MappingNotApprovedError as exc:
        return ToolResult("run_general_ingest", Status.NEEDS_HUMAN_REVIEW,
                          summary=str(exc))
    except (ValueError, FileNotFoundError) as exc:
        return ToolResult("run_general_ingest", Status.FAILED,
                          summary=type(exc).__name__, error=str(exc))
    state["extractor_dir"] = Path(out_dir)
    state["from_general_ingest"] = True
    return ToolResult("run_general_ingest", Status.OK,
                      summary=f"mapped {len(tables)} tables via "
                              f"'{mapping.get('name')}' → {out_dir}",
                      output={"tables": {t: len(df) for t, df in tables.items()},
                              "mapping": str(ctx.mapping_path or
                                             state.get("auto_mapping_path")),
                              "review_required": mapping.get("review_required", [])})


def _tool_generate_report(ctx: CaseContext, state: dict) -> ToolResult:
    """Report DRAFTING — allowed without external approval (writes a local PDF)."""
    ratios_path = state.get("ratios_path") or ctx.ratios_path
    if not ratios_path or not Path(ratios_path).exists():
        return ToolResult("generate_report", Status.DATA_INSUFFICIENT,
                          summary="no ratios.json to report on")
    out_path = ctx.report_path or Path("narrative/output/diagnostic.pdf")
    info = _generate_report(ratios_path, out_path, company=ctx.company,
                            period=ctx.period, use_llm=ctx.use_llm)
    state["report_path"] = str(info["output"])
    return ToolResult("generate_report", Status.OK,
                      summary=f"report drafted → {info['output']}",
                      output={"report_path": str(info["output"]),
                              "narrative_source": info["audit"].get("exec_source")})


TOOL_REGISTRY: dict[str, ToolSpec] = {
    "run_extraction": ToolSpec(
        "run_extraction", "Parse messy Tally XML into 6 clean standardised tables.",
        _tool_run_extraction, produces="extractor_dir"),
    "run_engine": ToolSpec(
        "run_engine", "Compute all ratios, leaks, RAG flags and totals (deterministic).",
        _tool_run_engine, produces="engine_output"),
    "load_ratios": ToolSpec(
        "load_ratios", "Load an existing engine ratios.json (extractor-derived only).",
        _tool_load_ratios, produces="engine_output"),
    "run_general_ingest": ToolSpec(
        "run_general_ingest",
        "Map ANY .xlsx to the 6 standard tables via a human-approved mapping spec.",
        _tool_run_general_ingest, produces="extractor_dir"),
    "generate_report": ToolSpec(
        "generate_report", "Draft the branded diagnostic PDF from verified findings.",
        _tool_generate_report, produces="report_path", requires_approval=False),
}


def get_tool(name: str) -> ToolSpec:
    if name not in TOOL_REGISTRY:
        raise KeyError(f"Unknown tool {name!r}; not in the fixed registry "
                       f"{list(TOOL_REGISTRY)}")
    return TOOL_REGISTRY[name]
