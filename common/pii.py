"""
common/pii.py — Shared PII masking for logs and error messages.

DPDP / CLAUDE.md §4 & §7: no client PII (party names, GSTINs, amounts tied to a named
party) may appear in logs or error messages. Route any such value through mask_pii()
before it reaches a logger or an exception string.

The mask keeps only the first + last character and the length, so a consultant with
lawful access to the client's own isolated environment can correlate against the
source data — while a shared log stream never carries the readable name. The full,
unmasked data remains only as data artefacts inside that isolated environment.
"""

from __future__ import annotations


def mask_pii(value) -> str:
    """Return a non-identifying, length-preserving mask of a name/identifier."""
    if value is None:
        return "<none>"
    s = str(value).strip()
    if not s:
        return "<blank>"
    if len(s) <= 2:
        return f"{s[0]}* (len {len(s)})"
    return f"{s[0]}***{s[-1]} (len {len(s)})"
