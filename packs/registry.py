"""
packs/registry.py - ordered check registry by domain.
"""

from __future__ import annotations

import pandas as pd

from packs.base import Check, normalize_tables
from packs.config import benchmarks_override
from packs.hotel import hotel_checks
from packs.manufacturing import manufacturing_checks
from packs.shared import shared_checks


def checks_for(domain: str) -> list[Check]:
    domain_key = domain.strip().lower()
    checks: list[Check] = shared_checks()
    if domain_key == "shared":
        return checks
    if domain_key == "hotel":
        return checks + hotel_checks()
    if domain_key == "manufacturing":
        return checks + manufacturing_checks()
    raise ValueError(f"Unknown domain {domain!r}. Available domains: shared, hotel, manufacturing")


def run_checks(domain: str, tables: dict[str, pd.DataFrame],
               benchmarks=None) -> list[dict]:
    """Run the domain's checks. `benchmarks` (optional path or dict) overlays per-client
    benchmark overrides on top of the defaults for THIS call only; None = global default."""
    normalized = normalize_tables(tables)
    results = []
    with benchmarks_override(benchmarks):
        for check in checks_for(domain):
            result = check.run(normalized)
            if result is not None:
                results.append(result.to_dict())
    return results


# ── domain auto-detection (which pack fits a given table set) ──────────────────

HOTEL_SIGNALS = {"banquet_events", "daily_occupancy", "bookings", "folios", "room_sales"}
MANUFACTURING_SIGNALS = {"wip_inventory", "fg_skus", "rm_skus", "scrap_log",
                         "purchases_clean"}


def detect_domain(tables: dict) -> str:
    """Guess the domain from which characteristic tables are present.
    Returns "hotel", "manufacturing", or "unknown". Structural only - it looks at
    table names, never at data values."""
    keys = {str(k).strip().lower() for k in tables}
    m = len(keys & MANUFACTURING_SIGNALS)
    h = len(keys & HOTEL_SIGNALS)
    if m == 0 and h == 0:
        return "unknown"
    return "manufacturing" if m >= h else "hotel"
