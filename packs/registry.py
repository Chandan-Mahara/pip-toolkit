"""
packs/registry.py - ordered check registry by domain.
"""

from __future__ import annotations

import pandas as pd

from packs.base import Check, normalize_tables
from packs.hotel import hotel_checks
from packs.shared import shared_checks


def checks_for(domain: str) -> list[Check]:
    domain_key = domain.strip().lower()
    checks: list[Check] = shared_checks()
    if domain_key == "shared":
        return checks
    if domain_key == "hotel":
        return checks + hotel_checks()
    raise ValueError(f"Unknown domain {domain!r}. Available domains: shared, hotel")


def run_checks(domain: str, tables: dict[str, pd.DataFrame]) -> list[dict]:
    normalized = normalize_tables(tables)
    results = []
    for check in checks_for(domain):
        result = check.run(normalized)
        if result is not None:
            results.append(result.to_dict())
    return results
