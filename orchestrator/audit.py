"""
orchestrator/audit.py — Append-only decision log for auditability.

Every phase transition, tool call, and rationale is recorded here so a consultant
can reconstruct exactly why the system did what it did. No PII / client data is
logged — only artefact paths, tool names, statuses, and rationale strings.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from common.safe_io import write_json_verified
from orchestrator.contracts import AuditEntry

logger = logging.getLogger("orchestrator.audit")


class AuditLog:
    """Accumulates AuditEntry records and can persist them (verified write)."""

    def __init__(self, case_id: str):
        self.case_id = case_id
        self.entries: list[AuditEntry] = []

    def record(self, phase: str, action: str, rationale: str,
               detail: dict[str, Any] | None = None) -> None:
        entry = AuditEntry(phase=phase, action=action, rationale=rationale,
                           detail=detail or {})
        self.entries.append(entry)
        logger.info("[%s] %s — %s", phase, action, rationale)

    def persist(self, path: str | Path) -> Path:
        payload = {
            "case_id": self.case_id,
            "entries": [
                {
                    "timestamp": e.timestamp,
                    "phase": e.phase,
                    "action": e.action,
                    "rationale": e.rationale,
                    "detail": e.detail,
                }
                for e in self.entries
            ],
        }
        return write_json_verified(payload, path)
