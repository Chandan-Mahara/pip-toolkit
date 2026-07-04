"""
Alquimie Advisors PIP — Shared scope-warning contract
======================================================

Edge-case hardening (Oct Wk 3-4) requires every tool to produce *useful partial
output with scope warnings* — never a crash — when it meets degraded real-world
data. This module is the single, shared vocabulary for those warnings so that the
extractor, the Excel adapter, and the ratio engine all speak the same language and
emit a machine-readable ``scope_report.json`` a consultant can hand to a client.

A ScopeWarning answers three questions:
  1. code      — a stable identifier (e.g. "SKU_NONE") for tests + dashboards
  2. severity  — how much it limits the analysis
  3. message   — plain English: what is degraded, and what is still valid

Severity ladder
---------------
  INFO      — cosmetic / for-the-record; analysis is unaffected.
  DEGRADED  — some panels/ratios are unavailable or approximate, but the rest of
              the output is trustworthy. This is the normal hardening outcome.
  BLOCKING  — the input is not analysable at all; the tool stops (the ONLY case in
              which a hardened tool is allowed to raise).

Nothing here computes ratios or touches client data — it is pure plumbing.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

from common.safe_io import write_json_verified

# ── Severity constants ──────────────────────────────────────────────────────
INFO = "INFO"
DEGRADED = "DEGRADED"
BLOCKING = "BLOCKING"

_SEVERITY_RANK = {INFO: 0, DEGRADED: 1, BLOCKING: 2}


# ── Canonical scope-warning codes ───────────────────────────────────────────
# Kept as constants so tests and dashboards reference a stable identifier rather
# than matching on free text. Add new codes here, never inline.
class Code:
    # Layer 1 — extractor / Excel adapter
    SKU_NONE = "SKU_NONE"                    # no stock-item master / no SKU-level data
    SKU_SPARSE = "SKU_SPARSE"                # only a handful of SKUs
    TALLY_LEGACY = "TALLY_LEGACY"            # Tally 9 (or other pre-Prime) export schema
    XLS_NO_STRUCTURE = "XLS_NO_STRUCTURE"    # workbook missing the expected sheets/headers
    XLS_SHEET_MISSING = "XLS_SHEET_MISSING"  # one expected sheet absent; that table stubbed
    SOURCE_MISSING = "SOURCE_MISSING"        # an optional source file was absent
    CONTRADICTION = "CONTRADICTION"          # two candidate sources for one figure disagree

    # Layer 2 — ratio engine
    HISTORY_SHORT = "HISTORY_SHORT"          # < 12 months of transactions
    INVENTORY_EMPTY = "INVENTORY_EMPTY"      # no inventory table -> stock ratios skipped
    RATIO_INSUFFICIENT = "RATIO_INSUFFICIENT"  # a specific ratio could not be computed
    ANOMALY_SKIPPED = "ANOMALY_SKIPPED"      # too few months for MoM anomaly detection


@dataclass
class ScopeWarning:
    code: str
    severity: str
    message: str
    affected: list[str] = field(default_factory=list)  # ratios/tables/panels impacted

    def __post_init__(self) -> None:
        if self.severity not in _SEVERITY_RANK:
            raise ValueError(
                f"Unknown severity {self.severity!r}; "
                f"expected one of {list(_SEVERITY_RANK)}"
            )

    def as_dict(self) -> dict:
        return asdict(self)


class ScopeReport:
    """Collects scope warnings for one tool run and serialises them."""

    def __init__(self, tool: str, logger: logging.Logger | None = None) -> None:
        self.tool = tool
        self.warnings: list[ScopeWarning] = []
        self._logger = logger or logging.getLogger("pip.scope")

    # -- collection --------------------------------------------------------
    def add(self, code: str, severity: str, message: str,
            affected: list[str] | None = None) -> ScopeWarning:
        w = ScopeWarning(code, severity, message, affected or [])
        self.warnings.append(w)
        level = {INFO: logging.INFO, DEGRADED: logging.WARNING,
                 BLOCKING: logging.ERROR}[severity]
        self._logger.log(level, "[SCOPE %s/%s] %s", severity, code, message)
        return w

    def info(self, code, message, affected=None):
        return self.add(code, INFO, message, affected)

    def degraded(self, code, message, affected=None):
        return self.add(code, DEGRADED, message, affected)

    def blocking(self, code, message, affected=None):
        return self.add(code, BLOCKING, message, affected)

    # -- queries -----------------------------------------------------------
    def has(self, code: str) -> bool:
        return any(w.code == code for w in self.warnings)

    def codes(self) -> list[str]:
        return [w.code for w in self.warnings]

    @property
    def max_severity(self) -> str:
        if not self.warnings:
            return INFO
        return max((w.severity for w in self.warnings), key=_SEVERITY_RANK.get)

    @property
    def is_partial(self) -> bool:
        """True when output is usable but reduced (any DEGRADED, no BLOCKING)."""
        return any(w.severity == DEGRADED for w in self.warnings) and \
            not any(w.severity == BLOCKING for w in self.warnings)

    # -- serialisation -----------------------------------------------------
    def as_dict(self) -> dict:
        return {
            "tool": self.tool,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "max_severity": self.max_severity,
            "is_partial": self.is_partial,
            "warning_count": len(self.warnings),
            "warnings": [w.as_dict() for w in self.warnings],
        }

    def write(self, output_dir: str | Path,
              filename: str = "scope_report.json") -> Path:
        path = Path(output_dir) / filename
        write_json_verified(self.as_dict(), path)
        self._logger.info("Scope report written: %s (%d warning(s), max=%s)",
                          path, len(self.warnings), self.max_severity)
        return path

    def log_summary(self) -> None:
        if not self.warnings:
            self._logger.info("No scope warnings — full-fidelity output.")
            return
        self._logger.info("Scope warnings (%d, max severity %s):",
                          len(self.warnings), self.max_severity)
        for w in self.warnings:
            self._logger.info("  [%s/%s] %s", w.severity, w.code, w.message)
