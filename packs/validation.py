"""
Validation helpers for domain pack outputs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

TOLERANCE = 0.10
ID_RE = re.compile(r"[A-Z]{2,}\d{3,}")

VALUE_CHECKS = {
    "H1": r"ratio\s*=\s*([\d.]+)",
    "S4": r"dso\s*=\s*([\d.]+)",
}


@dataclass
class ValidationRow:
    check_id: str
    status: str
    name: str
    note: str


def answer_key_blob(tables: dict[str, pd.DataFrame]) -> tuple[str, list[str]]:
    key_df = None
    for name, df in tables.items():
        key = str(name).lower()
        if "answer" in key or "hidden" in key or "ground" in key:
            key_df = df
            break
    if key_df is None:
        return "", []
    cells = key_df.astype(str).values.ravel().tolist()
    text = " ".join(cells)
    ids = ID_RE.findall(text.upper())
    return text.lower(), ids


def _expected_number(key_text: str, pattern: str) -> float | None:
    match = re.search(pattern, key_text)
    return float(match.group(1)) if match else None


def validate_results(tables: dict[str, pd.DataFrame], results: list[dict]) -> tuple[bool, list[ValidationRow], list[str]]:
    key_text, key_ids = answer_key_blob(tables)
    key_ids_lc = [i.lower() for i in key_ids]
    if not key_text:
        return False, [ValidationRow("KEY", "FAIL", "Hidden Answer Key", "answer-key sheet not found")], []

    rows: list[ValidationRow] = []
    all_pass = True
    for result in results:
        cid = result["id"]
        name = result["name"]
        if cid in VALUE_CHECKS:
            expected = _expected_number(key_text, VALUE_CHECKS[cid])
            got = result.get("value")
            if expected is None:
                rows.append(ValidationRow(cid, "WARN", name, f"key has no number to compare (detector={got})"))
            else:
                rel = abs(float(got) - expected) / expected if expected else 1
                if rel <= TOLERANCE:
                    rows.append(ValidationRow(cid, "PASS", name, f"{got} ~= key {expected}"))
                else:
                    rows.append(ValidationRow(cid, "FAIL", name, f"{got} vs key {expected} ({rel * 100:.0f}% off)"))
                    all_pass = False
            continue

        if not result.get("detected"):
            rows.append(ValidationRow(cid, "FAIL", name, "not detected"))
            all_pass = False
            continue

        evidence = str(result.get("evidence") or "")
        ev_ids = [t.upper() for t in re.split(r"[,\s]+", evidence) if ID_RE.fullmatch(t.upper())]
        missing = [t for t in ev_ids if t.lower() not in key_ids_lc]
        if not ev_ids:
            rows.append(ValidationRow(cid, "WARN", name, "detected, but no ID evidence to match"))
        elif missing:
            rows.append(ValidationRow(cid, "FAIL", name, f"detected IDs not in key: {', '.join(missing)}"))
            all_pass = False
        else:
            rows.append(ValidationRow(cid, "PASS", name, f"all IDs match key ({', '.join(ev_ids)})"))

    covered = " ".join(str(r.get("evidence") or "").lower() for r in results)
    uncovered = sorted({i for i in key_ids_lc if i not in covered})
    return all_pass, rows, uncovered
