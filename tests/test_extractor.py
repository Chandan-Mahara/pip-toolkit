"""
FA-team acceptance tests for the Tally XML extractor.

Runs the extractor on datasets/messy/ and validates the 6 output tables
against the datasets/clean/ ground truth.

Usage:
    python -m pytest tests/test_extractor.py -v
"""

from pathlib import Path

import pandas as pd
import pytest

from extractor.data_extractor import run_extraction

INPUT_DIR  = Path("datasets/messy")
OUTPUT_DIR = Path("extractor_output")
CLEAN_DIR  = Path("datasets/clean")

TATA_STEEL_VARIANTS = ["TATA STEEL LTD", "Tata Steel Industries", "T.S. Steel"]


@pytest.fixture(scope="module")
def tables():
    """Run the extractor once; reuse for all tests."""
    return run_extraction(INPUT_DIR, OUTPUT_DIR)


# ───────────────────────────────────────────────────────
# Structure / schema checks
# ───────────────────────────────────────────────────────

class TestTableSchemas:
    def test_ledger_shape(self, tables):
        df = tables["ledger"]
        assert len(df) == 140  # 85 customers + 55 vendors
        assert (df["party_type"] == "Customer").sum() == 85
        assert (df["party_type"] == "Vendor").sum() == 55

    def test_inventory_shape(self, tables):
        df = tables["inventory"]
        assert len(df) == 220

    def test_sales_register_columns(self, tables):
        expected = {"voucher_number", "date", "guid", "party_name", "gstin",
                    "sku_id", "qty", "unit_price", "base_amount",
                    "cgst", "sgst", "igst", "total_amount", "fiscal_year", "dq_flag"}
        assert expected.issubset(set(tables["sales_register"].columns))

    def test_purchase_register_columns(self, tables):
        expected = {"voucher_number", "date", "guid", "party_name_raw", "party_name",
                    "sku_id", "qty", "unit_price", "base_amount",
                    "cgst", "sgst", "igst", "total_amount", "itc_blocked",
                    "fiscal_year", "dq_flag"}
        assert expected.issubset(set(tables["purchase_register"].columns))

    def test_ar_aging_columns(self, tables):
        expected = {"voucher_number", "date", "party_name", "gstin",
                    "invoice_amount", "received_amount", "open_balance",
                    "days_outstanding", "aging_bucket", "status"}
        assert expected.issubset(set(tables["ar_aging"].columns))

    def test_ap_aging_columns(self, tables):
        expected = {"voucher_number", "date", "party_name",
                    "invoice_amount", "paid_amount", "open_balance",
                    "days_outstanding", "aging_bucket", "status"}
        assert expected.issubset(set(tables["ap_aging"].columns))

    def test_six_csvs_written(self, tables):
        for name in tables:
            assert (OUTPUT_DIR / f"{name}.csv").exists()
        assert (OUTPUT_DIR / "extraction.log").exists()


# ───────────────────────────────────────────────────────
# No None/blank in clean registers
# ───────────────────────────────────────────────────────


class TestNoNoneInRegisters:
    """Ratio engine reads CSVs from disk — assert on what's actually written."""

    NUMERIC_COLS_PURCHASE = ["qty", "unit_price", "base_amount", "cgst", "sgst",
                             "igst", "total_amount"]
    NUMERIC_COLS_SALES = ["qty", "unit_price", "base_amount", "cgst", "sgst",
                          "igst", "total_amount"]

    @staticmethod
    def _has_none(series):
        """NaN, empty string, or literal 'None' string (CSV round-trip artifact)."""
        return series.isna() | (series.astype(str).str.strip().isin(["", "None"]))

    def test_purchase_no_none_party(self, tables):
        df = pd.read_csv(OUTPUT_DIR / "purchase_register.csv")
        bad = df[self._has_none(df["party_name"])]
        assert len(bad) == 0, (
            f"{len(bad)} purchase rows have None/blank party_name: "
            f"{bad[['voucher_number', 'party_name']].head().to_string()}"
        )

    def test_sales_no_none_party(self, tables):
        df = pd.read_csv(OUTPUT_DIR / "sales_register.csv")
        bad = df[self._has_none(df["party_name"])]
        assert len(bad) == 0, (
            f"{len(bad)} sales rows have None/blank party_name: "
            f"{bad[['voucher_number', 'party_name']].head().to_string()}"
        )

    def test_purchase_no_none_numerics(self, tables):
        df = pd.read_csv(OUTPUT_DIR / "purchase_register.csv")
        for col in self.NUMERIC_COLS_PURCHASE:
            bad = df[df[col].isna()]
            assert len(bad) == 0, (
                f"purchase_register.{col} has {len(bad)} NaN values: "
                f"{bad[['voucher_number', col]].head().to_string()}"
            )

    def test_sales_no_none_numerics(self, tables):
        df = pd.read_csv(OUTPUT_DIR / "sales_register.csv")
        for col in self.NUMERIC_COLS_SALES:
            bad = df[df[col].isna()]
            assert len(bad) == 0, (
                f"sales_register.{col} has {len(bad)} NaN values: "
                f"{bad[['voucher_number', col]].head().to_string()}"
            )


# ───────────────────────────────────────────────────────
# DQ-1: Tata Steel deduplication
# ───────────────────────────────────────────────────────

class TestDQ1Dedup:
    def test_no_variants_remain(self, tables):
        """ZERO TOLERANCE: all 4 planted Tata Steel variants must be merged."""
        purch = tables["purchase_register"]
        for variant in TATA_STEEL_VARIANTS:
            matches = purch[purch["party_name"] == variant]
            assert len(matches) == 0, (
                f"DQ-1 FAIL: variant '{variant}' still present "
                f"({len(matches)} rows)"
            )

    def test_no_planted_variant_in_human_review(self, tables):
        review_path = OUTPUT_DIR / "human_review.csv"
        if not review_path.exists():
            return
        review = pd.read_csv(review_path)
        for variant in TATA_STEEL_VARIANTS:
            matches = review[review["raw_name"] == variant]
            assert len(matches) == 0, (
                f"Planted variant '{variant}' leaked to human_review.csv — "
                f"should be auto-merged"
            )

    def test_canonical_name_present(self, tables):
        purch = tables["purchase_register"]
        assert "Tata Steel" in purch["party_name"].values

    def test_raw_names_preserved(self, tables):
        purch = tables["purchase_register"]
        raw_tata = purch[purch["party_name"] == "Tata Steel"]["party_name_raw"]
        variants_found = set(raw_tata.unique())
        assert len(variants_found) >= 2, (
            f"Expected multiple raw Tata Steel variants, got {variants_found}"
        )

    def test_dedup_flag_set(self, tables):
        purch = tables["purchase_register"]
        tata_rows = purch[purch["party_name"] == "Tata Steel"]
        deduped = tata_rows[tata_rows["party_name_raw"] != "Tata Steel"]
        for _, row in deduped.iterrows():
            assert "DQ-1" in str(row["dq_flag"]), (
                f"Row {row['voucher_number']} deduped but DQ-1 flag missing"
            )

    def test_vendor_count_exactly_55(self, tables):
        """All 4 Tata Steel variants collapsed, no over-merge."""
        purch = tables["purchase_register"]
        distinct_vendors = purch["party_name"].nunique()
        assert distinct_vendors == 55, (
            f"Expected exactly 55 distinct vendors, got {distinct_vendors}"
        )

    def test_jindal_essar_not_merged(self, tables):
        """Jindal Steel and Essar Steel share 'Steel' but must stay separate."""
        purch = tables["purchase_register"]
        vendors = purch["party_name"].unique()
        assert "Jindal Steel" in vendors, "Jindal Steel missing from purchase register"
        assert "Essar Steel" in vendors, "Essar Steel missing from purchase register"
        assert "Tata Steel" in vendors, "Tata Steel missing from purchase register"


# ───────────────────────────────────────────────────────
# DQ-2: Missing rates
# ───────────────────────────────────────────────────────

class TestDQ2MissingRates:
    def test_rate_flag_count(self, tables):
        purch = tables["purchase_register"]
        dq2 = purch["dq_flag"].str.contains("DQ-2", na=False).sum()
        total = len(purch)
        pct = dq2 / total * 100
        assert 12 < pct < 16, f"DQ-2 rate: {pct:.1f}% (expected ~14%)"

    def test_imputed_rates_populated(self, tables):
        purch = tables["purchase_register"]
        imputed = purch[purch["dq_flag"].str.contains("DQ-2:RATE_IMPUTED", na=False)]
        null_rates = imputed["unit_price"].isna().sum()
        assert null_rates == 0, f"{null_rates} imputed rows still have null rate"


# ───────────────────────────────────────────────────────
# DQ-3: Incomplete month flagged in dq_flag
# ───────────────────────────────────────────────────────

class TestDQ3IncompleteMonth:
    def test_dq3_flagged_in_sales(self, tables):
        sales = tables["sales_register"]
        dq3 = sales[sales["dq_flag"].str.contains("DQ-3", na=False)]
        assert len(dq3) > 0, "DQ-3 not flagged in sales_register dq_flag"

    def test_dq3_flagged_in_purchases(self, tables):
        purch = tables["purchase_register"]
        dq3 = purch[purch["dq_flag"].str.contains("DQ-3", na=False)]
        assert len(dq3) > 0, "DQ-3 not flagged in purchase_register dq_flag"


# ───────────────────────────────────────────────────────
# DQ-4: Blank GSTIN — alert, not silent fill
# ───────────────────────────────────────────────────────

class TestDQ4BlankGSTIN:
    def test_gstin_filled_and_flagged_as_alert(self, tables):
        sales = tables["sales_register"]
        dq4 = sales[sales["dq_flag"].str.contains("DQ-4", na=False)]
        assert len(dq4) > 0, "Expected DQ-4 flags in sales register"
        alerts = dq4[dq4["dq_flag"].str.contains("GSTIN_BLANK_IN_VOUCHER", na=False)]
        assert len(alerts) == len(dq4), (
            f"{len(dq4) - len(alerts)} DQ-4 rows not flagged as alert"
        )
        null_gstins = dq4["gstin"].isna().sum()
        assert null_gstins == 0, "DQ-4 rows should still have GSTIN filled from master"

    def test_ledger_has_all_gstins(self, tables):
        ledger = tables["ledger"]
        assert ledger["gstin"].notna().all(), "Ledger master should have all GSTINs"


# ───────────────────────────────────────────────────────
# DQ-5: Zero standard cost
# ───────────────────────────────────────────────────────

class TestDQ5ZeroCost:
    def test_twelve_zero_cost_skus(self, tables):
        inv = tables["inventory"]
        zero = inv[inv["standard_cost"] == 0.0]
        assert len(zero) == 12, f"Expected 12 zero-cost SKUs, got {len(zero)}"

    def test_zero_cost_flagged(self, tables):
        inv = tables["inventory"]
        flagged = inv[inv["dq_flag"].str.contains("DQ-5", na=False)]
        assert len(flagged) == 12


# ───────────────────────────────────────────────────────
# Revenue / spend totals (within DQ-3 tolerance)
# ───────────────────────────────────────────────────────

class TestTotals:
    def test_sales_total_within_tolerance(self, tables):
        clean = pd.read_csv(CLEAN_DIR / "sales.csv")
        clean_total = clean["amount_with_gst"].sum()
        extracted_total = tables["sales_register"]["total_amount"].sum()
        ratio = extracted_total / clean_total
        assert 0.95 < ratio < 1.01, (
            f"Sales total ratio {ratio:.3f} — expected 0.95-1.01 (DQ-3 gap)"
        )

    def test_purchase_total_within_tolerance(self, tables):
        clean = pd.read_csv(CLEAN_DIR / "purchases.csv")
        clean_total = clean["amount_with_gst"].sum()
        extracted_total = tables["purchase_register"]["total_amount"].sum()
        ratio = extracted_total / clean_total
        assert 0.95 < ratio < 1.01, (
            f"Purchase total ratio {ratio:.3f} — expected 0.95-1.01 (DQ-3 gap)"
        )

    def test_itc_blocked_rows_present(self, tables):
        purch = tables["purchase_register"]
        blocked = purch["itc_blocked"].sum()
        assert blocked > 0, "Expected ITC-blocked purchase rows (PL-5)"

    def test_aging_row_counts_match(self, tables):
        assert len(tables["ar_aging"]) == len(tables["sales_register"])
        assert len(tables["ap_aging"]) == len(tables["purchase_register"])


# ───────────────────────────────────────────────────────
# AR/AP aging: open vs paid, DSO verification
# ───────────────────────────────────────────────────────

class TestAging:
    def test_ar_has_open_and_paid(self, tables):
        ar = tables["ar_aging"]
        assert (ar["status"] == "Open").sum() > 0, "No open AR invoices"
        assert (ar["status"] == "Paid").sum() > 0, "No paid AR invoices"

    def test_ap_has_open_and_paid(self, tables):
        ap = tables["ap_aging"]
        assert (ap["status"] == "Open").sum() > 0, "No open AP invoices"
        assert (ap["status"] == "Paid").sum() > 0, "No paid AP invoices"

    def test_paid_open_balance_is_zero(self, tables):
        ar = tables["ar_aging"]
        paid = ar[ar["status"] == "Paid"]
        assert (paid["open_balance"] == 0).all(), "Paid invoices should have 0 open balance"

    def test_open_balance_positive(self, tables):
        ar = tables["ar_aging"]
        open_inv = ar[ar["status"] == "Open"]
        assert (open_inv["open_balance"] > 0).all(), "Open invoices should have positive balance"

    def test_tier_c_dso_matches_pl3(self, tables):
        """Paid Tier-C invoices should show ~78-day DSO (PL-3)."""
        ar = tables["ar_aging"]
        customers = pd.read_csv(CLEAN_DIR / "customers.csv")
        name_to_tier = dict(zip(customers["name"], customers["tier"]))
        ar_with_tier = ar.copy()
        ar_with_tier["tier"] = ar_with_tier["party_name"].map(name_to_tier)
        paid_c = ar_with_tier[
            (ar_with_tier["tier"] == "C") & (ar_with_tier["status"] == "Paid")
        ]
        avg_dso = paid_c["days_outstanding"].mean()
        assert 70 < avg_dso < 86, (
            f"Tier-C paid DSO = {avg_dso:.1f} — expected ~78 (PL-3)"
        )
