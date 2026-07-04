"""
Tests for the Digital Debt Calculator (Layer 6, Product 2).

Formula test cases with known inputs → expected ₹ outputs (deterministic), plus
input-validation / graceful-failure cases.
"""

import math

import pytest

from products.debt_calculator import calculator as c


class TestFormulaKnownCases:
    def test_worked_example_exact(self):
        """15 Cr manufacturer, DSO 78, 2Cr inv @15% SLOB, 10 h/wk, Poor GST, Critical AR.

        Hand-computed:
          recv = 150,000,000 × 33/365 × 0.12 = 1,627,397.26
          slob = 20,000,000 × 0.15 × 0.20    =   600,000.00
          manual = 10 × 52 × 600             =   312,000.00
          gst  = 150,000,000 × 0.003         =   450,000.00
          ar   = 150,000,000 × 0.004         =   600,000.00
          total × sector 1.0                 = 3,589,397.26
        """
        r = c.estimate_leakage("₹5–25 Cr", "Manufacturing", 78, 20_000_000, 15, 10,
                               "Poor", "Critical")
        assert r.total_annual_inr == 3_589_397.26
        assert r.pct_of_revenue == 2.39
        assert r.components["receivables_financing"] == 1_627_397.26
        assert r.components["inventory_slob_drag"] == 600_000.0
        assert r.components["manual_reporting_cost"] == 312_000
        assert r.components["gst_itc_leakage"] == 450_000.0
        assert r.components["ar_bad_debt_provision"] == 600_000.0

    def test_perfectly_healthy_is_zero(self):
        r = c.estimate_leakage("₹1–5 Cr", "Manufacturing", 45, 0, 0, 0,
                               "Good", "Healthy")
        assert r.total_annual_inr == 0.0

    def test_dso_at_benchmark_has_no_receivables_leak(self):
        r = c.estimate_leakage("₹5–25 Cr", "Manufacturing", 45, 0, 0, 0,
                               "Good", "Healthy")
        assert r.components["receivables_financing"] == 0.0

    def test_dso_below_benchmark_never_negative(self):
        r = c.estimate_leakage("₹5–25 Cr", "Manufacturing", 20, 0, 0, 0,
                               "Good", "Healthy")
        assert r.components["receivables_financing"] == 0.0

    def test_sector_factor_applied(self):
        base = c.estimate_leakage("₹5–25 Cr", "Manufacturing", 45, 0, 0, 10,
                                  "Good", "Healthy")
        svc = c.estimate_leakage("₹5–25 Cr", "Services", 45, 0, 0, 10,
                                 "Good", "Healthy")
        # Services factor 0.90 vs Manufacturing 1.00 on the same manual cost.
        assert math.isclose(svc.total_annual_inr, base.total_annual_inr * 0.90, rel_tol=1e-9)

    def test_manual_hours_component(self):
        r = c.estimate_leakage("₹1–5 Cr", "Manufacturing", 45, 0, 0, 20,
                               "Good", "Healthy")
        assert r.components["manual_reporting_cost"] == 20 * 52 * c.MANUAL_HOURLY_COST

    def test_result_is_pure_function(self):
        args = ("₹5–25 Cr", "Trading / Distribution", 60, 5_000_000, 25, 8,
                "Average", "Stretched")
        assert c.estimate_leakage(*args).to_dict() == c.estimate_leakage(*args).to_dict()


class TestValidation:
    VALID = ("₹5–25 Cr", "Manufacturing", 60, 1_000_000, 10, 5, "Good", "Healthy")

    def test_unknown_revenue_band(self):
        with pytest.raises(ValueError, match="revenue_band"):
            c.estimate_leakage("₹500 Cr", *self.VALID[1:])

    def test_unknown_sector(self):
        with pytest.raises(ValueError, match="sector"):
            c.estimate_leakage("₹5–25 Cr", "Agriculture", *self.VALID[2:])

    def test_unknown_gst_rating(self):
        with pytest.raises(ValueError, match="gst_compliance_rating"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", 60, 1_000_000, 10, 5,
                               "Excellent", "Healthy")

    def test_unknown_ar_status(self):
        with pytest.raises(ValueError, match="ar_aging_status"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", 60, 1_000_000, 10, 5,
                               "Good", "Terrible")

    def test_negative_inventory(self):
        with pytest.raises(ValueError, match="inventory_value cannot be negative"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", 60, -1, 10, 5,
                               "Good", "Healthy")

    def test_dso_out_of_range(self):
        with pytest.raises(ValueError, match="dso_days must be between 0 and 365"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", 400, 1_000_000, 10, 5,
                               "Good", "Healthy")

    def test_slob_out_of_range(self):
        with pytest.raises(ValueError, match="slob_pct must be between 0 and 100"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", 60, 1_000_000, 150, 5,
                               "Good", "Healthy")

    def test_hours_out_of_range(self):
        with pytest.raises(ValueError, match="manual_reporting_hours_per_week must be between 0 and 168"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", 60, 1_000_000, 10, 200,
                               "Good", "Healthy")

    def test_boolean_rejected_as_number(self):
        with pytest.raises(ValueError, match="dso_days must be a number"):
            c.estimate_leakage("₹5–25 Cr", "Manufacturing", True, 1_000_000, 10, 5,
                               "Good", "Healthy")
