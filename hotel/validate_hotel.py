"""
validate_hotel.py — reconciliation harness for the hotel leak detector
======================================================================
Runs hotel_leaks.py against a workbook, then checks every result against the
workbook's own "Hidden Answer Key" sheet and prints PASS / FAIL per check.

This is the safety net: run it any time (after regenerating data, changing a
formula, or adding a check) to confirm the detector still matches ground truth.

  ID-based checks (duplicate vendor/invoice, payroll, banquet):
      PASS if the leak is detected AND every evidence ID appears in the key.
  Value-based checks (F&B ratio, DSO):
      PASS if the detected number matches the key's expected number within
      TOLERANCE; FAIL if it has drifted; WARN if the key has no number to compare.

Run:  python validate_hotel.py "path/to/hotel.xlsx"
Exit code 0 = all pass, 1 = at least one failure (handy for automation).
"""
from __future__ import annotations
import re
import sys
import pandas as pd

from hotel_leaks import _sheets, hotel_leaks

TOLERANCE = 0.10                      # 10% relative tolerance for numeric checks
# Value checks: compare the detector number to the expected value the answer key
# states in its Description (e.g. "Ratio = 41.6%", "DSO = 131.7 days").
VALUE_CHECKS = {
    "H1": r"ratio\s*=\s*([\d.]+)",
    "H2": r"dso\s*=\s*([\d.]+)",
}
ID_RE = re.compile(r"[A-Z]{2,}\d{3,}")   # e.g. BIL2026050011, EMP005, VEND003


def _key_blob(sheets: dict) -> tuple[str, list[str]]:
    """Return (lowercased text of the answer-key sheet, list of ID tokens in it)."""
    key_df = None
    for name, df in sheets.items():
        if "answer" in name or "hidden" in name or "ground" in name:
            key_df = df
            break
    if key_df is None:
        return "", []
    cells = key_df.astype(str).values.ravel().tolist()
    text = " ".join(cells)
    ids = ID_RE.findall(text)
    return text.lower(), ids


def _expected_number(key_text: str, pattern: str) -> float | None:
    """Pull the expected value the answer key states, e.g. 'ratio = 41.6'."""
    m = re.search(pattern, key_text)
    return float(m.group(1)) if m else None


def validate(path: str) -> bool:
    sheets = _sheets(path)
    leaks = hotel_leaks(sheets)
    key_text, key_ids = _key_blob(sheets)
    key_ids_lc = [i.lower() for i in key_ids]

    if not key_text:
        print("[WARN] No 'Hidden Answer Key' sheet found - cannot reconcile.")
        return False

    rows = []
    all_pass = True

    for lk in leaks:
        cid = lk["id"]
        name = lk["name"]

        # --- value-based checks (F&B ratio, DSO) ---
        if cid in VALUE_CHECKS:
            exp = _expected_number(key_text, VALUE_CHECKS[cid])
            got = lk["value"]
            if exp is None:
                status, note = "WARN", f"key has no number to compare (detector={got})"
            else:
                rel = abs(got - exp) / exp if exp else 1
                if rel <= TOLERANCE:
                    status, note = "PASS", f"{got} ~= key {exp}"
                else:
                    status, note = "FAIL", f"{got} vs key {exp}  ({rel*100:.0f}% off - align formula)"
                    all_pass = False
            rows.append((cid, status, name, note))
            continue

        # --- id-based checks (vendor, invoice, payroll, banquet) ---
        if not lk["detected"]:
            rows.append((cid, "FAIL", name, "not detected"))
            all_pass = False
            continue
        ev = str(lk.get("evidence") or "")
        ev_ids = [t for t in re.split(r"[,\s]+", ev) if ID_RE.fullmatch(t.upper())]
        missing = [t for t in ev_ids if t.lower() not in key_ids_lc]
        if not ev_ids:
            rows.append((cid, "WARN", name, "detected, but no ID evidence to match"))
        elif missing:
            rows.append((cid, "FAIL", name, f"detected IDs not in key: {', '.join(missing)}"))
            all_pass = False
        else:
            rows.append((cid, "PASS", name, f"all IDs match key ({', '.join(ev_ids)})"))

    # --- coverage: answer-key issues the detector does not cover (info only) ---
    uncovered = sorted({i for i in key_ids_lc if not any(
        i in (str(lk.get("evidence") or "").lower()) for lk in leaks)})

    icon = {"PASS": "[PASS]", "FAIL": "[FAIL]", "WARN": "[WARN]"}
    print("=" * 74)
    print(f"HOTEL VALIDATION  -  {path}")
    print("=" * 74)
    for cid, status, name, note in rows:
        print(f"{icon[status]} [{cid}] {status:4}  {name}")
        print(f"        {note}")
    print("-" * 74)
    if uncovered:
        print("i  Key mentions IDs no built check covers (expected - e.g. discount/GRN):")
        print(f"     {', '.join(sorted(set(uncovered)))[:200]}")
        print("-" * 74)
    verdict = "ALL CHECKS PASS" if all_pass else "FAILURES PRESENT - fix before trusting the numbers"
    print(verdict)
    print("=" * 74)
    return all_pass


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('usage: python validate_hotel.py "path/to/hotel.xlsx"')
        sys.exit(1)
    ok = validate(sys.argv[1])
    sys.exit(0 if ok else 1)
