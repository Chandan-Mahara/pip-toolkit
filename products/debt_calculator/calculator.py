"""
products/debt_calculator/calculator.py — Digital Debt Calculator (Layer 6, Product 2).

Public 8-field estimator of annual ₹ "profit leakage" for an SME. Deterministic and
fully transparent — no ML / no LLM (§4). This module is the SOURCE OF TRUTH; the
React product mirrors these constants and this arithmetic.

The estimate is the sum of five documented components, then a sector adjustment:

  1. Receivables financing  = revenue × max(DSO − 45, 0)/365 × cost_of_capital
        → the cost of money tied up in slow collections beyond the 45-day benchmark.
  2. Inventory (SLOB) drag  = inventory_value × SLOB% × holding_rate
        → carrying + obsolescence cost of slow/obsolete stock.
  3. Manual reporting cost   = hours/week × 52 × blended_hourly_cost
        → labour spent on manual reporting that automation would recover.
  4. GST / ITC leakage       = revenue × gst_rate_map[rating]
        → input-tax credit lost to poor compliance.
  5. AR bad-debt provision   = revenue × ar_status_map[status]
        → provision implied by the state of the receivables book.
  total = (1+2+3+4+5) × sector_factor[sector]

Benchmarks reused from the engine (engine/benchmarks.py, ratio_engine.COST_OF_CAPITAL):
  BENCHMARK_DSO = 45 (dso_tier_c), COST_OF_CAPITAL = 0.12.

All rates marked [NEEDS FA SIGN-OFF] are conservative drafts pending FA validation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger("debt_calculator")

# ── Documented constants ─────────────────────────────────────────────────────
COST_OF_CAPITAL = 0.12          # engine/ratio_engine.py COST_OF_CAPITAL
BENCHMARK_DSO = 45              # engine/benchmarks.py dso_tier_c
INVENTORY_HOLDING_RATE = 0.20  # [NEEDS FA SIGN-OFF] annual carry+obsolescence on SLOB
MANUAL_HOURLY_COST = 600       # [NEEDS FA SIGN-OFF] ₹/hr blended finance-staff cost
DAYS_PER_YEAR = 365
WEEKS_PER_YEAR = 52

# Revenue band → representative annual revenue in ₹ (band midpoint).
REVENUE_BANDS: dict[str, float] = {
    "Under ₹1 Cr":  5_000_000,
    "₹1–5 Cr":     30_000_000,
    "₹5–25 Cr":   150_000_000,
    "₹25–100 Cr": 600_000_000,
    "Over ₹100 Cr": 1_500_000_000,
}

# Sector → adjustment factor on total leakage. [NEEDS FA SIGN-OFF]
SECTOR_FACTORS: dict[str, float] = {
    "Manufacturing": 1.00,
    "Trading / Distribution": 1.05,
    "Services": 0.90,
    "Other": 1.00,
}

# GST compliance rating → share of revenue lost to blocked/underclaimed ITC. [NEEDS FA SIGN-OFF]
GST_LEAK_RATE: dict[str, float] = {
    "Good": 0.000,
    "Average": 0.001,
    "Poor": 0.003,
}

# AR aging status → implied bad-debt provision as share of revenue. [NEEDS FA SIGN-OFF]
AR_STATUS_RATE: dict[str, float] = {
    "Healthy": 0.0000,
    "Stretched": 0.0015,
    "Critical": 0.0040,
}


@dataclass
class LeakageEstimate:
    total_annual_inr: float
    pct_of_revenue: float
    representative_revenue: float
    components: dict[str, float] = field(default_factory=dict)
    inputs: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "total_annual_inr": self.total_annual_inr,
            "pct_of_revenue": self.pct_of_revenue,
            "representative_revenue": self.representative_revenue,
            "components": self.components,
            "inputs": self.inputs,
        }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def estimate_leakage(
    revenue_band: str,
    sector: str,
    dso_days: float,
    inventory_value: float,
    slob_pct: float,
    manual_reporting_hours_per_week: float,
    gst_compliance_rating: str,
    ar_aging_status: str,
) -> LeakageEstimate:
    """Estimate annual ₹ leakage from the 8 public fields.

    Raises ValueError with a clear message on any invalid input (unknown category,
    negative number, or out-of-range percentage). Never silently coerces.
    """
    # ── Input validation (clear, field-specific messages) ──────────────────
    _require(revenue_band in REVENUE_BANDS,
             f"revenue_band must be one of {list(REVENUE_BANDS)}; got {revenue_band!r}")
    _require(sector in SECTOR_FACTORS,
             f"sector must be one of {list(SECTOR_FACTORS)}; got {sector!r}")
    _require(gst_compliance_rating in GST_LEAK_RATE,
             f"gst_compliance_rating must be one of {list(GST_LEAK_RATE)}; "
             f"got {gst_compliance_rating!r}")
    _require(ar_aging_status in AR_STATUS_RATE,
             f"ar_aging_status must be one of {list(AR_STATUS_RATE)}; "
             f"got {ar_aging_status!r}")

    for name, val in (("dso_days", dso_days),
                      ("inventory_value", inventory_value),
                      ("slob_pct", slob_pct),
                      ("manual_reporting_hours_per_week", manual_reporting_hours_per_week)):
        _require(isinstance(val, (int, float)) and not isinstance(val, bool),
                 f"{name} must be a number; got {val!r}")
        _require(val >= 0, f"{name} cannot be negative; got {val}")

    _require(0 <= dso_days <= 365, f"dso_days must be between 0 and 365; got {dso_days}")
    _require(0 <= slob_pct <= 100, f"slob_pct must be between 0 and 100; got {slob_pct}")
    _require(0 <= manual_reporting_hours_per_week <= 168,
             f"manual_reporting_hours_per_week must be between 0 and 168; "
             f"got {manual_reporting_hours_per_week}")

    revenue = REVENUE_BANDS[revenue_band]

    # ── Components ──────────────────────────────────────────────────────────
    excess_dso = max(dso_days - BENCHMARK_DSO, 0)
    receivables_financing = revenue * excess_dso / DAYS_PER_YEAR * COST_OF_CAPITAL
    inventory_drag = inventory_value * (slob_pct / 100.0) * INVENTORY_HOLDING_RATE
    manual_cost = manual_reporting_hours_per_week * WEEKS_PER_YEAR * MANUAL_HOURLY_COST
    gst_leak = revenue * GST_LEAK_RATE[gst_compliance_rating]
    ar_provision = revenue * AR_STATUS_RATE[ar_aging_status]

    subtotal = receivables_financing + inventory_drag + manual_cost + gst_leak + ar_provision
    sector_factor = SECTOR_FACTORS[sector]
    total = subtotal * sector_factor

    components = {
        "receivables_financing": round(receivables_financing, 2),
        "inventory_slob_drag": round(inventory_drag, 2),
        "manual_reporting_cost": round(manual_cost, 2),
        "gst_itc_leakage": round(gst_leak, 2),
        "ar_bad_debt_provision": round(ar_provision, 2),
        "sector_factor_applied": sector_factor,
    }
    result = LeakageEstimate(
        total_annual_inr=round(total, 2),
        pct_of_revenue=round(total / revenue * 100, 2) if revenue else 0.0,
        representative_revenue=revenue,
        components=components,
        inputs={
            "revenue_band": revenue_band, "sector": sector, "dso_days": dso_days,
            "inventory_value": inventory_value, "slob_pct": slob_pct,
            "manual_reporting_hours_per_week": manual_reporting_hours_per_week,
            "gst_compliance_rating": gst_compliance_rating,
            "ar_aging_status": ar_aging_status,
        },
    )
    logger.info("Estimated leakage: ₹%.0f (%.2f%% of revenue)",
                result.total_annual_inr, result.pct_of_revenue)
    return result
