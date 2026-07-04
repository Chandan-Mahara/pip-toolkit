"""
Alquimie Advisors PIP — Week-1 Training Dataset Generator
==========================================================
Fabricated ₹28 Cr Indian light-engineering SME (B2B auto components), 3 FYs.

Usage
-----
    python datasets/generate_dataset.py --seed 42 [--output-dir datasets/]

Outputs
-------
    datasets/clean/           Ground-truth CSVs (no data-quality noise)
    datasets/messy/           Tally-XML with 5 planted quality issues
    datasets/_ground_truth.md Internal validation key (gitignored)
"""

from __future__ import annotations

import argparse
import string
from datetime import date, timedelta
from pathlib import Path
from xml.dom import minidom
import xml.etree.ElementTree as ET

import uuid

import numpy as np
import pandas as pd

from common.safe_io import write_csv_verified, write_text_verified

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION  (change via --seed only; all other knobs are here)
# ─────────────────────────────────────────────────────────────────────────────

COMPANY_NAME       = "Prakash Engineering Components Pvt Ltd"
COMPANY_GSTIN      = "27AABCP1234A1Z5"
COMPANY_STATE_CODE = "27"   # Maharashtra — used for intra vs inter-state GST

STATE_CODE_MAP: dict[str, str] = {
    "Maharashtra":    "27",
    "Tamil Nadu":     "33",
    "Delhi":          "07",
    "Karnataka":      "29",
    "Telangana":      "36",
    "Gujarat":        "24",
    "Punjab":         "03",
    "Rajasthan":      "08",
    "Madhya Pradesh": "23",
    "Uttar Pradesh":  "09",
    "West Bengal":    "19",
    "Haryana":        "06",
}

ANNUAL_REVENUE_CR = 28.0                        # ₹ crore, FY2024-25 base year
REVENUE_GROWTH = [0.929, 1.000, 1.071]          # FY23-24, FY24-25, FY25-26
COGS_RATIO = 0.72

NUM_FG_SKUS   = 220
NUM_RM_SKUS   = 80
NUM_VENDORS   = 55
NUM_CUSTOMERS = 85

DATE_START = date(2023, 4, 1)
DATE_END   = date(2026, 3, 31)

# Customer tiers
TIER_A_COUNT = 10   # top 10 = 65 % revenue, DSO 30 d
TIER_B_COUNT = 25   # next 25 = 25 % revenue, DSO 45 d
TIER_C_COUNT = 50   # bottom 50 = 10 % revenue, DSO 78 d  ← LEAK

TOP5_SPEND_SHARE = 0.70

# Profit-leak parameters
WIP_DAYS_ACTUAL    = 43
WIP_DAYS_BENCHMARK = 14
NEGATIVE_CM_SKUS   = [88, 155]          # 0-based indices in FG list
DSO_TIER_C         = 78
DSO_BENCHMARK      = 45
OVERCHARGE_RATE    = 0.11
OVERCHARGE_VENDOR_NAME = "Rajasthan Alloys Pvt Ltd"

# PL-5: GST non-filer vendors — blocked input tax credit (compliance leakage)
#   AI_system.docx Layer 1: "If AP_Invoices.ITC_Blocked > 0"
GST_NON_FILER_VENDOR_INDICES = [5, 6, 7, 8]    # VEN006–VEN009 (0-based)
GST_RATE_BLOCKED              = 0.18

# PL-6: Emergency procurement — spot-buy premium, no contractual discount (procurement leakage)
#   AI_system.docx Layer 1: "If Purchase_Orders.Planned = N AND Discount% = 0"
EMERGENCY_PO_RATE             = 0.12            # fraction of POs that are emergency
EMERGENCY_PREMIUM_RATE        = 0.08            # premium over contracted rates (6% discount + 2% freight)

# PL-7: Excess production scrap / material wastage (production leakage)
#   AI_system.docx Layer 2: "Monitor Production_Log.Wastage% — flag if > 2%"
SCRAP_STANDARD_PCT            = 0.020           # 2.0 % standard scrap rate
SCRAP_ACTUAL_PCT              = 0.031           # 3.1 % actual average (1.1 % excess)

# Data-quality issue parameters
TATA_STEEL_VARIANTS = [
    "Tata Steel",
    "TATA STEEL LTD",
    "Tata Steel Industries",
    "T.S. Steel",
]
MISSING_PRICE_RATE      = 0.14
NO_GST_CUST_INDICES     = [60, 71, 82]      # 0-based in full customer list
ZERO_COST_SKU_INDICES   = list(range(200, 212))  # FG-201 … FG-212
INCOMPLETE_YEAR_MONTH   = (2024, 10)        # Oct 2024

COST_OF_CAPITAL = 0.12

# ── Reference data ────────────────────────────────────────────────────────────
CITIES = [
    ("Pune", "Maharashtra", "27"), ("Mumbai", "Maharashtra", "27"),
    ("Chennai", "Tamil Nadu", "33"), ("Delhi", "Delhi", "07"),
    ("Bengaluru", "Karnataka", "29"), ("Hyderabad", "Telangana", "36"),
    ("Ahmedabad", "Gujarat", "24"), ("Surat", "Gujarat", "24"),
    ("Rajkot", "Gujarat", "24"), ("Ludhiana", "Punjab", "03"),
    ("Jaipur", "Rajasthan", "08"), ("Indore", "Madhya Pradesh", "23"),
    ("Nagpur", "Maharashtra", "27"), ("Coimbatore", "Tamil Nadu", "33"),
    ("Kanpur", "Uttar Pradesh", "09"), ("Kolkata", "West Bengal", "19"),
    ("Faridabad", "Haryana", "06"), ("Gurugram", "Haryana", "06"),
    ("Nashik", "Maharashtra", "27"), ("Aurangabad", "Maharashtra", "27"),
]

RM_CATEGORIES = [
    "Cold-Rolled Steel Sheet", "Hot-Rolled Steel Bar", "Aluminium Ingot",
    "Copper Wire", "Stainless Steel Tube", "Plastic Granules ABS",
    "Rubber Compound", "Paint and Coating", "Fasteners Hardware",
    "Bearings Bushings",
]

FG_CATEGORIES = [
    "Bracket Assembly", "Sensor Mount", "Engine Cover",
    "Transmission Housing", "Wiring Harness Support", "Gasket Set",
    "Valve Body", "Actuator Arm", "Connector Block", "Mounting Plate",
    "Filter Housing", "Pump Casing",
]

MONTHLY_SEASON = {
    4: 0.82, 5: 0.88, 6: 0.90,
    7: 1.05, 8: 1.12, 9: 1.18,
    10: 1.05, 11: 1.00, 12: 1.10,
    1: 1.15, 2: 1.05, 3: 1.20,
}
_SEASON_SUM = sum(MONTHLY_SEASON.values())   # 12.50

VENDOR_TOP5 = [
    "Tata Steel",               # VEN001 — 4-variant quality issue
    "Rajasthan Alloys Pvt Ltd", # VEN002 — overcharging vendor (profit leak)
    "Jindal Steel",
    "SAIL",
    "Bhushan Power",
]

VENDOR_OTHERS = [
    "Essar Steel", "JSW Coils", "Hindalco Metals", "Vedanta Copper",
    "Kirloskar Bearings", "Sundram Fasteners", "Minda Industries",
    "Bharat Forge", "Lumax Auto", "Motherson Sumi", "Endurance Tech",
    "Sona BLW", "Suprajit Engg", "Wabco India", "Craftsman Auto",
    "Hi-Tech Gears", "Pricol", "Bosch India", "Varroc Engg",
    "Shriram Pistons", "Nrb Bearings", "Elgi Ultra", "Perfect Circle",
    "Federal Mogul", "GKN Driveline", "ZF Commercial", "Continental Auto",
    "Denso India", "Aisin India", "JTEKT India", "Toyota Boshoku",
    "Toyoda Gosei", "Akebono Brakes", "NSK India", "Timken India",
    "SKF India", "FAG Bearings", "Finolex Cables", "Havells India",
    "Polycab India", "Henkel India", "3M Bonding", "Pidilite Industries",
    "Berger Paints Industrial", "Asian Paints Industrial", "Ceat Tyres",
    "JK Tyre", "Apollo Industries", "Exide Battery", "Amaron India",
]

CUST_PREFIXES = [
    "Aditya", "Bharat", "Chandra", "Deepak", "Elan", "Farhan", "Ganesh",
    "Hari", "Ishaan", "Jagdish", "Kiran", "Lalit", "Manoj", "Naresh",
    "Omkar", "Prabhu", "Raghav", "Suresh", "Tarun", "Umesh", "Vijay",
    "Wasim", "Xavier", "Yash", "Zafar", "Arjun", "Balram", "Chirag",
]
CUST_SUFFIXES = [
    "Auto Parts", "Engineering", "Motors Pvt Ltd", "Industries",
    "Components", "Automotive", "Mfg Co", "Tech Works",
]


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(seed)


def _rand_gstin(rng: np.random.Generator, state_code: str = "27") -> str:
    pool = list(string.ascii_uppercase + string.digits)
    mid = "".join(rng.choice(pool) for _ in range(9))
    return f"{state_code}AABC{mid}Z{rng.integers(1, 9)}"


def _month_range(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        m += 1
        if m > 12:
            m, y = 1, y + 1


def _fiscal_year(d: date) -> str:
    fy = d.year if d.month >= 4 else d.year - 1
    return f"FY{fy}-{str(fy + 1)[2:]}"


def _monthly_rev_target_lakhs(year: int, month: int) -> float:
    fy_start = year if month >= 4 else year - 1
    idx = fy_start - 2023
    annual_lakhs = ANNUAL_REVENUE_CR * 100 * REVENUE_GROWTH[idx]
    return annual_lakhs * MONTHLY_SEASON[month] / _SEASON_SUM


# ─────────────────────────────────────────────────────────────────────────────
# MASTER DATA GENERATORS
# ─────────────────────────────────────────────────────────────────────────────

def gen_customers(rng: np.random.Generator) -> pd.DataFrame:
    rows = []
    cid = 0
    used_names: set[str] = set()

    for tier, count, credit_days in [
        ("A", TIER_A_COUNT, 30),
        ("B", TIER_B_COUNT, 45),
        ("C", TIER_C_COUNT, 60),
    ]:
        for _ in range(count):
            city, state, sc = CITIES[int(rng.integers(len(CITIES)))]
            while True:
                name = (
                    CUST_PREFIXES[int(rng.integers(len(CUST_PREFIXES)))]
                    + " "
                    + CUST_SUFFIXES[int(rng.integers(len(CUST_SUFFIXES)))]
                )
                if name not in used_names:
                    used_names.add(name)
                    break

            gstin = _rand_gstin(rng, sc)

            rows.append({
                "customer_id":   f"CUST{cid + 1:03d}",
                "name":          name,
                "gstin":         gstin,
                "city":          city,
                "state":         state,
                "tier":          tier,
                "credit_days":   credit_days,
            })
            cid += 1

    return pd.DataFrame(rows)


def gen_vendors(rng: np.random.Generator) -> pd.DataFrame:
    all_names = VENDOR_TOP5 + VENDOR_OTHERS[: NUM_VENDORS - len(VENDOR_TOP5)]
    rows = []
    for vid, name in enumerate(all_names):
        city, state, sc = CITIES[int(rng.integers(len(CITIES)))]
        rows.append({
            "vendor_id":           f"VEN{vid + 1:03d}",
            "name":                name,
            "gstin":               _rand_gstin(rng, sc),
            "city":                city,
            "state":               state,
            "category":            RM_CATEGORIES[vid % len(RM_CATEGORIES)],
            "payment_terms_days":  int(rng.choice([30, 45, 60])),
            "is_top5":              vid < 5,
            "is_overcharge_vendor": vid == 1,           # Rajasthan Alloys = VEN002
            "is_gst_non_filer":     vid in GST_NON_FILER_VENDOR_INDICES,  # PL-5
        })
    return pd.DataFrame(rows)


def gen_fg_skus(rng: np.random.Generator) -> pd.DataFrame:
    rows = []
    for i in range(NUM_FG_SKUS):
        cat = FG_CATEGORIES[i % len(FG_CATEGORIES)]
        price = float(rng.uniform(80, 1200))
        rm    = price * float(rng.uniform(0.38, 0.55))
        conv  = price * float(rng.uniform(0.12, 0.20))
        cost  = rm + conv

        # PL-2: two SKUs with negative contribution margin
        if i == NEGATIVE_CM_SKUS[0]:        # FG-089 Bracket Assembly Type-B
            price, rm, conv = 145.0, 120.0, 48.0
            cost = 168.0
        elif i == NEGATIVE_CM_SKUS[1]:      # FG-156 Sensor Mount Type-A
            price, rm, conv = 95.0, 78.0, 32.0
            cost = 110.0

        unit_cost = round(cost, 2)

        rows.append({
            "sku_id":           f"FG-{i + 1:03d}",
            "name":             f"{cat} Type-{chr(65 + i % 26)}",
            "category":         cat,
            "unit":             "PCS",
            "list_price":       round(price, 2),
            "rm_cost":          round(rm, 2),
            "conversion_cost":  round(conv, 2),
            "std_cost":         round(cost, 2),
            "unit_cost":        unit_cost,
            "has_negative_cm":  i in NEGATIVE_CM_SKUS,
            "has_zero_unit_cost": i in ZERO_COST_SKU_INDICES,
        })
    return pd.DataFrame(rows)


def gen_rm_skus(rng: np.random.Generator) -> pd.DataFrame:
    rows = []
    for i in range(NUM_RM_SKUS):
        cat   = RM_CATEGORIES[i % len(RM_CATEGORIES)]
        bench = float(rng.uniform(40, 950))
        rows.append({
            "sku_id":               f"RM-{i + 1:03d}",
            "name":                 f"{cat} Grade-{int(rng.integers(1, 6))}",
            "category":             cat,
            "unit":                 str(rng.choice(["KG", "MT", "PCS", "LTR"])),
            "benchmark_price":      round(bench, 2),
            "commodity_index_price": round(bench * float(rng.uniform(0.97, 1.03)), 2),
        })
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# TRANSACTION GENERATORS
# ─────────────────────────────────────────────────────────────────────────────

def gen_sales(
    rng: np.random.Generator,
    customers: pd.DataFrame,
    fg_skus: pd.DataFrame,
) -> pd.DataFrame:
    """Monthly sales — top 10 customers = 65 % of revenue."""
    tier_a = customers[customers["tier"] == "A"]["customer_id"].tolist()
    tier_b = customers[customers["tier"] == "B"]["customer_id"].tolist()
    tier_c = customers[customers["tier"] == "C"]["customer_id"].tolist()
    all_cids = tier_a + tier_b + tier_c

    wa = 0.65 / len(tier_a)
    wb = 0.25 / len(tier_b)
    wc = 0.10 / len(tier_c)
    weights = np.array([wa] * len(tier_a) + [wb] * len(tier_b) + [wc] * len(tier_c))

    fg_arr = fg_skus.to_dict("records")
    rows = []
    txn = 1

    for year, month in _month_range(DATE_START, DATE_END):
        target = _monthly_rev_target_lakhs(year, month) * 1e5  # -> ₹
        target *= float(rng.uniform(0.95, 1.05))

        cust_rev = rng.dirichlet(weights * 50) * target

        for cid, rev in zip(all_cids, cust_rev):
            if rev < 500:
                continue
            n = int(rng.integers(1, 5))
            idxs = rng.choice(NUM_FG_SKUS, size=n, replace=False)
            rev_split = rng.dirichlet(np.ones(n)) * rev

            for k, idx in enumerate(idxs):
                sku = fg_arr[idx]
                amount = rev_split[k]
                if amount < 100:
                    continue
                qty = max(1, int(amount / sku["list_price"]))
                uprice = round(amount / qty, 2)
                inv_date = date(year, month, int(rng.integers(1, 29)))
                rows.append({
                    "txn_id":          f"SAL{txn:06d}",
                    "invoice_date":    inv_date,
                    "customer_id":     cid,
                    "sku_id":          sku["sku_id"],
                    "qty":             qty,
                    "unit_price":      uprice,
                    "amount":          round(qty * uprice, 2),
                    "gst_rate":        0.18,
                    "amount_with_gst": round(qty * uprice * 1.18, 2),
                    "fiscal_year":     _fiscal_year(inv_date),
                })
                txn += 1

    return pd.DataFrame(rows)


def gen_purchases(
    rng: np.random.Generator,
    vendors: pd.DataFrame,
    rm_skus: pd.DataFrame,
) -> pd.DataFrame:
    """Monthly purchases — top 5 vendors = 70 % spend.
    PL-4: overcharge vendor (VEN002) prices 11 % above commodity index.
    Unit prices are fully populated here; quality issue applied later.
    """
    top5_ids      = vendors[vendors["is_top5"]]["vendor_id"].tolist()
    other_ids     = vendors[~vendors["is_top5"]]["vendor_id"].tolist()
    all_vids      = top5_ids + other_ids
    ov_vid        = vendors[vendors["is_overcharge_vendor"]]["vendor_id"].iloc[0]
    non_filer_vids = set(vendors[vendors["is_gst_non_filer"]]["vendor_id"])

    wt = TOP5_SPEND_SHARE / len(top5_ids)
    wo = (1 - TOP5_SPEND_SHARE) / len(other_ids)
    weights = np.array([wt] * len(top5_ids) + [wo] * len(other_ids))

    rm_arr = rm_skus.to_dict("records")
    rows = []
    txn = 1

    for year, month in _month_range(DATE_START, DATE_END):
        target_rev   = _monthly_rev_target_lakhs(year, month) * 1e5
        target_purch = target_rev * COGS_RATIO * 0.70  # materials ≈ 70 % of COGS

        vendor_spend = rng.dirichlet(weights * 30) * target_purch

        for vid, spend in zip(all_vids, vendor_spend):
            if spend < 200:
                continue
            n = int(rng.integers(1, 4))
            idxs = rng.choice(NUM_RM_SKUS, size=n, replace=False)
            spend_split = rng.dirichlet(np.ones(n)) * spend

            for k, idx in enumerate(idxs):
                sku = rm_arr[idx]
                amount = spend_split[k]
                if amount < 100:
                    continue
                # PL-4: Rajasthan Alloys charges 11 % above index
                if vid == ov_vid:
                    uprice = round(sku["commodity_index_price"] * (1 + OVERCHARGE_RATE), 2)
                else:
                    uprice = round(sku["commodity_index_price"] * float(rng.uniform(0.97, 1.03)), 2)

                qty = max(1, int(amount / max(uprice, 0.01)))
                po_date = date(year, month, int(rng.integers(1, 29)))
                rows.append({
                    "txn_id":           f"PUR{txn:06d}",
                    "po_date":          po_date,
                    "vendor_id":        vid,
                    "sku_id":           sku["sku_id"],
                    "qty":              qty,
                    "unit_price":       uprice,        # always populated (clean)
                    "amount":           round(qty * uprice, 2),
                    "gst_rate":         0.18,
                    "amount_with_gst":  round(qty * uprice * 1.18, 2),
                    "itc_eligible":     vid not in non_filer_vids,   # PL-5
                    "is_emergency":     False,                        # PL-6: tagged later
                    "fiscal_year":      _fiscal_year(po_date),
                })
                txn += 1

    return pd.DataFrame(rows)


def gen_wip(rng: np.random.Generator, sales: pd.DataFrame) -> pd.DataFrame:
    """Monthly WIP snapshot — PL-1: WIP days = 43 (benchmark 14)."""
    rows = []
    for year, month in _month_range(DATE_START, DATE_END):
        mask = (
            sales["invoice_date"].apply(lambda d: d.year)  == year
        ) & (
            sales["invoice_date"].apply(lambda d: d.month) == month
        )
        monthly_cogs  = sales.loc[mask, "amount"].sum() * COGS_RATIO
        daily_cogs    = monthly_cogs / 30
        wip_val       = round(daily_cogs * WIP_DAYS_ACTUAL, 2)
        bench_val     = round(daily_cogs * WIP_DAYS_BENCHMARK, 2)
        rows.append({
            "period":              f"{year}-{month:02d}",
            "fiscal_year":         _fiscal_year(date(year, month, 1)),
            "wip_closing_value":   wip_val,
            "benchmark_wip_value": bench_val,
            "wip_days":            WIP_DAYS_ACTUAL,
            "benchmark_wip_days":  WIP_DAYS_BENCHMARK,
            "excess_wip":          round(wip_val - bench_val, 2),
        })
    return pd.DataFrame(rows)


def gen_scrap(rng: np.random.Generator, purchases: pd.DataFrame) -> pd.DataFrame:
    """Monthly scrap log — PL-7: actual scrap ~3.1% vs standard 2.0% of material input.
    AI_system.docx Layer 2: flag when wastage% > standard threshold.
    """
    rows = []
    for year, month in _month_range(DATE_START, DATE_END):
        mask = (
            purchases["po_date"].apply(lambda d: d.year)  == year
        ) & (
            purchases["po_date"].apply(lambda d: d.month) == month
        )
        material_input = purchases.loc[mask, "amount"].sum()
        actual_pct = SCRAP_ACTUAL_PCT * float(rng.uniform(0.85, 1.15))
        excess_pct = max(0.0, actual_pct - SCRAP_STANDARD_PCT)
        rows.append({
            "period":               f"{year}-{month:02d}",
            "fiscal_year":         _fiscal_year(date(year, month, 1)),
            "material_input":       round(material_input, 2),
            "standard_scrap_pct":   SCRAP_STANDARD_PCT,
            "actual_scrap_pct":     round(actual_pct, 4),
            "standard_scrap_value": round(material_input * SCRAP_STANDARD_PCT, 2),
            "actual_scrap_value":   round(material_input * actual_pct, 2),
            "excess_scrap_value":   round(material_input * excess_pct, 2),
        })
    return pd.DataFrame(rows)


def gen_ar_payments(
    rng: np.random.Generator,
    sales: pd.DataFrame,
    customers: pd.DataFrame,
) -> pd.DataFrame:
    """AR payment records — PL-3: Tier-C DSO = 78 days."""
    tier_map = customers.set_index("customer_id")["tier"].to_dict()
    rows = []
    pid = 1
    for _, inv in sales.iterrows():
        tier = tier_map.get(inv["customer_id"], "B")
        avg  = {"A": 30, "B": 45, "C": DSO_TIER_C}[tier]
        days = max(1, int(avg + rng.integers(-10, 11)))
        pay_date = inv["invoice_date"] + timedelta(days=days)
        rows.append({
            "payment_id":      f"PAY{pid:07d}",
            "invoice_id":      inv["txn_id"],
            "customer_id":     inv["customer_id"],
            "customer_tier":   tier,
            "invoice_date":    inv["invoice_date"],
            "invoice_amount":  inv["amount_with_gst"],
            "payment_date":    pay_date,
            "days_outstanding": days,
        })
        pid += 1
    return pd.DataFrame(rows)


def gen_ap_payments(
    rng: np.random.Generator,
    purchases: pd.DataFrame,
    vendors: pd.DataFrame,
) -> pd.DataFrame:
    """AP payment records."""
    terms_map = vendors.set_index("vendor_id")["payment_terms_days"].to_dict()
    rows = []
    pid = 1
    for _, po in purchases.iterrows():
        terms    = terms_map.get(po["vendor_id"], 45)
        days     = max(1, int(terms + rng.integers(-5, 6)))
        pay_date = po["po_date"] + timedelta(days=days)
        rows.append({
            "payment_id":      f"APY{pid:07d}",
            "po_id":           po["txn_id"],
            "vendor_id":       po["vendor_id"],
            "po_date":         po["po_date"],
            "po_amount":       po["amount_with_gst"],
            "payment_date":    pay_date,
            "days_to_payment": days,
        })
        pid += 1
    return pd.DataFrame(rows)


def gen_bank_rec(rng: np.random.Generator) -> pd.DataFrame:
    """Monthly bank reconciliation status — DQ-3: Oct 2024 incomplete."""
    rows = []
    for year, month in _month_range(DATE_START, DATE_END):
        incomplete = (year, month) == INCOMPLETE_YEAR_MONTH
        rows.append({
            "period":          f"{year}-{month:02d}",
            "fiscal_year":     _fiscal_year(date(year, month, 1)),
            "is_complete":     not incomplete,
            "reconciled_date": None if incomplete else date(year, month, 28),
            "notes": (
                "INCOMPLETE — bank statement not received; reconciliation pending"
                if incomplete else ""
            ),
        })
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# QUALITY-ISSUE INJECTORS  (messy layer — applied after clean export)
# ─────────────────────────────────────────────────────────────────────────────

def inject_missing_prices(purchases: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """DQ-2: blank unit_price on exactly 14 % of purchase rows (deterministic count)."""
    out = purchases.copy()
    n_to_null = round(len(out) * MISSING_PRICE_RATE)
    null_idx = rng.choice(len(out), size=n_to_null, replace=False)
    out.iloc[null_idx, out.columns.get_loc("unit_price")] = None
    return out


def tag_emergency_purchases(purchases: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """PL-6: deterministically flag EMERGENCY_PO_RATE of POs as emergency spot-buys."""
    out = purchases.copy()
    n_emg = round(len(out) * EMERGENCY_PO_RATE)
    emg_idx = rng.choice(len(out), size=n_emg, replace=False)
    out.iloc[emg_idx, out.columns.get_loc("is_emergency")] = True
    return out


def inject_no_gstin(customers: pd.DataFrame) -> pd.DataFrame:
    """DQ-4: clear GSTIN for 3 Tier-C customers. Apply to messy data only."""
    out = customers.copy()
    ids_to_null = {f"CUST{i+1:03d}" for i in NO_GST_CUST_INDICES}
    out.loc[out["customer_id"].isin(ids_to_null), "gstin"] = None
    return out


def inject_zero_unit_cost(fg_skus: pd.DataFrame) -> pd.DataFrame:
    """DQ-5: set unit_cost = 0 for 12 SKUs. Apply to messy data only."""
    out = fg_skus.copy()
    out.loc[out.index.isin(ZERO_COST_SKU_INDICES), "unit_cost"] = 0.0
    return out


def inject_oct24_gaps(df: pd.DataFrame, date_col: str, frac: float, rng: np.random.Generator) -> pd.DataFrame:
    """DQ-3: drop frac of Oct-2024 rows to simulate incomplete month."""
    out  = df.copy()
    iy, im = INCOMPLETE_YEAR_MONTH
    mask = (
        out[date_col].apply(lambda d: d.year)  == iy
    ) & (
        out[date_col].apply(lambda d: d.month) == im
    )
    drop_idx = out[mask].sample(frac=frac, random_state=99).index
    return out.drop(index=drop_idx).reset_index(drop=True)


# ─────────────────────────────────────────────────────────────────────────────
# EXPORTERS
# ─────────────────────────────────────────────────────────────────────────────

def export_clean_csvs(out_dir: Path, tables: dict[str, pd.DataFrame]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        path = out_dir / f"{name}.csv"
        write_csv_verified(df, path)
    print(f"[clean] {len(tables)} CSVs -> {out_dir}/")
    for p in sorted(out_dir.iterdir()):
        print(f"  {p.name}  ({p.stat().st_size // 1024} KB)")


def _pretty_xml(root: ET.Element) -> str:
    raw = ET.tostring(root, encoding="unicode")
    return minidom.parseString(raw).toprettyxml(indent="  ")


def _build_sales_xml(
    sales: pd.DataFrame,
    customers: pd.DataFrame,    # messy: DQ-4 GSTINs cleared for 3 Tier-C customers
) -> ET.Element:
    name_map  = customers.set_index("customer_id")["name"].to_dict()
    gstin_map = customers.set_index("customer_id")["gstin"].to_dict()
    state_map = customers.set_index("customer_id")["state"].to_dict()

    env  = ET.Element("ENVELOPE")
    hdr  = ET.SubElement(env, "HEADER")
    ET.SubElement(hdr, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    exp  = ET.SubElement(body, "EXPORTDATA")
    rd   = ET.SubElement(exp, "REQUESTDESC")
    ET.SubElement(rd, "REPORTNAME").text      = "Sales Vouchers"
    ET.SubElement(rd, "STATICVARIABLES").text = "Apr 2023 to Mar 2026"
    data = ET.SubElement(exp, "REQUESTDATA")

    for _, row in sales.iterrows():
        # Gap-4 fix: TallyUDF namespace on every TALLYMESSAGE
        msg  = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        # Gap-4 fix: deterministic GUID per voucher (no rng — uuid5 is hash-based)
        guid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"PIP-SAL-{row['txn_id']}"))
        v    = ET.SubElement(msg, "VOUCHER", VCHTYPE="Sales", ACTION="Create", GUID=guid)

        ET.SubElement(v, "DATE").text          = row["invoice_date"].strftime("%Y%m%d")
        ET.SubElement(v, "VOUCHERNUMBER").text = row["txn_id"]

        # Gap-2 fix: real company name, not internal ID
        cname = name_map.get(row["customer_id"], row["customer_id"])
        ET.SubElement(v, "PARTYLEDGERNAME").text = cname

        # DQ-4: PARTYGSTIN is empty for 3 Tier-C customers in the messy XML
        gstin = gstin_map.get(row["customer_id"])
        ET.SubElement(v, "PARTYGSTIN").text = (
            str(gstin) if gstin is not None and pd.notna(gstin) else ""
        )

        total = round(float(row["amount_with_gst"]), 2)
        base  = round(float(row["amount"]), 2)
        gst   = round(total - base, 2)

        ET.SubElement(v, "AMOUNT").text    = str(total)   # party debit (+)
        ET.SubElement(v, "NARRATION").text = f"Sale of {row['sku_id']}"

        # Gap-3 fix: GST ledger entries — intra-state (CGST+SGST) vs inter-state (IGST)
        state_code = STATE_CODE_MAP.get(state_map.get(row["customer_id"], ""), "00")
        is_intra   = (state_code == COMPANY_STATE_CODE)

        # ALLLEDGERENTRIES.LIST credits sum to -total so net = 0 with party debit
        al_s = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
        ET.SubElement(al_s, "LEDGERNAME").text = "Sales Account"
        ET.SubElement(al_s, "AMOUNT").text     = str(-base)

        if is_intra:
            cgst = round(gst / 2, 2)
            sgst = round(total - base - cgst, 2)   # residual keeps exact zero
            al_c = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(al_c, "LEDGERNAME").text = "Output CGST @ 9%"
            ET.SubElement(al_c, "AMOUNT").text     = str(-cgst)
            al_g = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(al_g, "LEDGERNAME").text = "Output SGST @ 9%"
            ET.SubElement(al_g, "AMOUNT").text     = str(-sgst)
        else:
            al_i = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(al_i, "LEDGERNAME").text = "Output IGST @ 18%"
            ET.SubElement(al_i, "AMOUNT").text     = str(-gst)

        # Gap-1 fix: inventory data nested inside INVENTORYENTRIES.LIST, not flat siblings
        inv = ET.SubElement(v, "INVENTORYENTRIES.LIST")
        ET.SubElement(inv, "STOCKITEMNAME").text = row["sku_id"]
        ET.SubElement(inv, "BILLEDQTY").text     = f"{row['qty']} PCS"
        ET.SubElement(inv, "ACTUALQTY").text     = f"{row['qty']} PCS"
        ET.SubElement(inv, "RATE").text          = f"{row['unit_price']:.2f} / PCS"
        ET.SubElement(inv, "AMOUNT").text        = str(base)

    return env


def _build_purchases_xml(
    purchases: pd.DataFrame,
    vendors: pd.DataFrame,
    rng: np.random.Generator,
) -> ET.Element:
    name_map  = vendors.set_index("vendor_id")["name"].to_dict()
    state_map = vendors.set_index("vendor_id")["state"].to_dict()

    env  = ET.Element("ENVELOPE")
    hdr  = ET.SubElement(env, "HEADER")
    ET.SubElement(hdr, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    exp  = ET.SubElement(body, "EXPORTDATA")
    rd   = ET.SubElement(exp, "REQUESTDESC")
    ET.SubElement(rd, "REPORTNAME").text = "Purchase Vouchers"
    data = ET.SubElement(exp, "REQUESTDATA")

    for _, row in purchases.iterrows():
        # Gap-4 fix: TallyUDF namespace + GUID
        msg  = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        guid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"PIP-PUR-{row['txn_id']}"))
        v    = ET.SubElement(msg, "VOUCHER", VCHTYPE="Purchase", ACTION="Create", GUID=guid)

        ET.SubElement(v, "DATE").text          = row["po_date"].strftime("%Y%m%d")
        ET.SubElement(v, "VOUCHERNUMBER").text = row["txn_id"]

        # DQ-1: Tata Steel → random variant on PARTYLEDGERNAME (real name already used)
        vname = name_map.get(row["vendor_id"], row["vendor_id"])
        if vname == "Tata Steel":
            vname = TATA_STEEL_VARIANTS[int(rng.integers(len(TATA_STEEL_VARIANTS)))]
        ET.SubElement(v, "PARTYLEDGERNAME").text = vname

        total = round(float(row["amount_with_gst"]), 2)
        base  = round(float(row["amount"]), 2)
        gst   = round(total - base, 2)

        ET.SubElement(v, "AMOUNT").text = str(total)   # total payable to vendor

        # Gap-3 fix: GST ledger entries — intra vs inter-state
        # PL-5 fix: ITC-blocked ledger names so extractor can reconstruct blocked ITC
        state_code  = STATE_CODE_MAP.get(state_map.get(row["vendor_id"], ""), "00")
        is_intra    = (state_code == COMPANY_STATE_CODE)
        is_blocked  = not bool(row["itc_eligible"])   # PL-5: non-filer vendor

        # ALLLEDGERENTRIES.LIST debits sum to total (vendor is credited via PARTYLEDGERNAME)
        al_p = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
        ET.SubElement(al_p, "LEDGERNAME").text = "Purchase Account"
        ET.SubElement(al_p, "AMOUNT").text     = str(base)

        if is_intra:
            cgst = round(gst / 2, 2)
            sgst = round(total - base - cgst, 2)   # residual for exact zero
            cgst_name = "Input CGST - ITC Blocked" if is_blocked else "Input CGST @ 9%"
            sgst_name = "Input SGST - ITC Blocked" if is_blocked else "Input SGST @ 9%"
            al_c = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(al_c, "LEDGERNAME").text = cgst_name
            ET.SubElement(al_c, "AMOUNT").text     = str(cgst)
            al_g = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(al_g, "LEDGERNAME").text = sgst_name
            ET.SubElement(al_g, "AMOUNT").text     = str(sgst)
        else:
            igst_name = "Input IGST - ITC Blocked" if is_blocked else "Input IGST @ 18%"
            al_i = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(al_i, "LEDGERNAME").text = igst_name
            ET.SubElement(al_i, "AMOUNT").text     = str(gst)

        # Gap-1 fix: inventory data nested inside INVENTORYENTRIES.LIST, not flat siblings
        # DQ-2: missing unit_price → blank RATE and AMOUNT inside the inventory block
        price_val = row["unit_price"]
        inv = ET.SubElement(v, "INVENTORYENTRIES.LIST")
        ET.SubElement(inv, "STOCKITEMNAME").text = row["sku_id"]
        ET.SubElement(inv, "BILLEDQTY").text     = f"{row['qty']} PCS"
        ET.SubElement(inv, "ACTUALQTY").text     = f"{row['qty']} PCS"
        if pd.isna(price_val):
            ET.SubElement(inv, "RATE").text   = ""
            ET.SubElement(inv, "AMOUNT").text = ""
        else:
            ET.SubElement(inv, "RATE").text   = f"{price_val:.2f} / PCS"
            ET.SubElement(inv, "AMOUNT").text = str(base)

    return env


def _build_stock_items_xml(fg_skus: pd.DataFrame) -> ET.Element:
    """Tally stock item master. DQ-5 version has unit_cost = 0 for 12 SKUs."""
    env  = ET.Element("ENVELOPE")
    hdr  = ET.SubElement(env, "HEADER")
    ET.SubElement(hdr, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    exp  = ET.SubElement(body, "EXPORTDATA")
    rd   = ET.SubElement(exp, "REQUESTDESC")
    ET.SubElement(rd, "REPORTNAME").text = "Stock Items"
    data = ET.SubElement(exp, "REQUESTDATA")

    for _, row in fg_skus.iterrows():
        msg  = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        item = ET.SubElement(msg, "STOCKITEM", NAME=row["sku_id"], ACTION="Create")
        ET.SubElement(item, "NAME").text         = row["name"]
        ET.SubElement(item, "CATEGORY").text     = row["category"]
        ET.SubElement(item, "BASEUNITS").text     = row["unit"]
        ET.SubElement(item, "STANDARDCOST").text = str(row["unit_cost"])
    return env


def _build_ledger_master_xml(
    customers: pd.DataFrame,   # clean: all 85 customers have GSTINs
    vendors: pd.DataFrame,
) -> ET.Element:
    """Party ledger master — canonical names and GSTINs for customers and vendors.

    Purchase vouchers have DQ-1 Tata Steel name variants on PARTYLEDGERNAME.
    This master has the single canonical "Tata Steel" entry.
    The extractor uses this file to normalise party names before aggregating.
    """
    env  = ET.Element("ENVELOPE")
    hdr  = ET.SubElement(env, "HEADER")
    ET.SubElement(hdr, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    exp  = ET.SubElement(body, "EXPORTDATA")
    rd   = ET.SubElement(exp, "REQUESTDESC")
    ET.SubElement(rd, "REPORTNAME").text = "Ledger Masters"
    data = ET.SubElement(exp, "REQUESTDATA")

    for _, row in customers.iterrows():
        msg    = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        ledger = ET.SubElement(msg, "LEDGER", NAME=row["name"], ACTION="Create")
        ET.SubElement(ledger, "NAME").text        = row["name"]
        ET.SubElement(ledger, "PARENT").text      = "Sundry Debtors"
        g = row.get("gstin")
        ET.SubElement(ledger, "GSTIN").text       = str(g) if g and pd.notna(g) else ""
        ET.SubElement(ledger, "COUNTRYNAME").text = "India"
        ET.SubElement(ledger, "STATENAME").text   = row["state"]

    for _, row in vendors.iterrows():
        msg    = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        ledger = ET.SubElement(msg, "LEDGER", NAME=row["name"], ACTION="Create")
        ET.SubElement(ledger, "NAME").text        = row["name"]
        ET.SubElement(ledger, "PARENT").text      = "Sundry Creditors"
        ET.SubElement(ledger, "GSTIN").text       = str(row["gstin"])
        ET.SubElement(ledger, "COUNTRYNAME").text = "India"
        ET.SubElement(ledger, "STATENAME").text   = row["state"]

    return env


def _build_receipts_xml(
    ar_payments: pd.DataFrame,
    customers: pd.DataFrame,
) -> ET.Element:
    """Receipt vouchers (customer collections) with bill references to sales invoices."""
    name_map = customers.set_index("customer_id")["name"].to_dict()

    env  = ET.Element("ENVELOPE")
    hdr  = ET.SubElement(env, "HEADER")
    ET.SubElement(hdr, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    exp  = ET.SubElement(body, "EXPORTDATA")
    rd   = ET.SubElement(exp, "REQUESTDESC")
    ET.SubElement(rd, "REPORTNAME").text = "Receipt Vouchers"
    data = ET.SubElement(exp, "REQUESTDATA")

    for _, row in ar_payments.iterrows():
        msg  = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        guid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"PIP-REC-{row['payment_id']}"))
        v    = ET.SubElement(msg, "VOUCHER", VCHTYPE="Receipt", ACTION="Create", GUID=guid)

        ET.SubElement(v, "DATE").text          = row["payment_date"].strftime("%Y%m%d")
        ET.SubElement(v, "VOUCHERNUMBER").text = row["payment_id"]

        cname = name_map.get(row["customer_id"], row["customer_id"])
        ET.SubElement(v, "PARTYLEDGERNAME").text = cname

        amt = round(float(row["invoice_amount"]), 2)
        ET.SubElement(v, "AMOUNT").text = str(amt)

        al_bank = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
        ET.SubElement(al_bank, "LEDGERNAME").text = "Bank Account"
        ET.SubElement(al_bank, "AMOUNT").text     = str(-amt)

        al_party = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
        ET.SubElement(al_party, "LEDGERNAME").text = cname
        ET.SubElement(al_party, "AMOUNT").text     = str(amt)

        bill = ET.SubElement(v, "BILLALLOCATIONS.LIST")
        ET.SubElement(bill, "NAME").text     = row["invoice_id"]
        ET.SubElement(bill, "BILLTYPE").text = "Agst Ref"
        ET.SubElement(bill, "AMOUNT").text   = str(amt)

    return env


def _build_payments_xml(
    ap_payments: pd.DataFrame,
    vendors: pd.DataFrame,
    rng: np.random.Generator,
) -> ET.Element:
    """Payment vouchers (vendor payments) with bill references to purchase POs.
    DQ-1: Tata Steel variants applied to VEN001 payments."""
    name_map = vendors.set_index("vendor_id")["name"].to_dict()

    env  = ET.Element("ENVELOPE")
    hdr  = ET.SubElement(env, "HEADER")
    ET.SubElement(hdr, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    exp  = ET.SubElement(body, "EXPORTDATA")
    rd   = ET.SubElement(exp, "REQUESTDESC")
    ET.SubElement(rd, "REPORTNAME").text = "Payment Vouchers"
    data = ET.SubElement(exp, "REQUESTDATA")

    for _, row in ap_payments.iterrows():
        msg  = ET.SubElement(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        guid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"PIP-PAY-{row['payment_id']}"))
        v    = ET.SubElement(msg, "VOUCHER", VCHTYPE="Payment", ACTION="Create", GUID=guid)

        ET.SubElement(v, "DATE").text          = row["payment_date"].strftime("%Y%m%d")
        ET.SubElement(v, "VOUCHERNUMBER").text = row["payment_id"]

        vname = name_map.get(row["vendor_id"], row["vendor_id"])
        if vname == "Tata Steel":
            vname = TATA_STEEL_VARIANTS[int(rng.integers(len(TATA_STEEL_VARIANTS)))]
        ET.SubElement(v, "PARTYLEDGERNAME").text = vname

        amt = round(float(row["po_amount"]), 2)
        ET.SubElement(v, "AMOUNT").text = str(amt)

        al_bank = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
        ET.SubElement(al_bank, "LEDGERNAME").text = "Bank Account"
        ET.SubElement(al_bank, "AMOUNT").text     = str(amt)

        al_party = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
        ET.SubElement(al_party, "LEDGERNAME").text = vname
        ET.SubElement(al_party, "AMOUNT").text     = str(-amt)

        bill = ET.SubElement(v, "BILLALLOCATIONS.LIST")
        ET.SubElement(bill, "NAME").text     = row["po_id"]
        ET.SubElement(bill, "BILLTYPE").text = "Agst Ref"
        ET.SubElement(bill, "AMOUNT").text   = str(-amt)

    return env


def export_tally_xml(
    out_dir: Path,
    sales: pd.DataFrame,
    purchases: pd.DataFrame,
    customers: pd.DataFrame,        # messy: DQ-4 GSTINs cleared
    customers_clean: pd.DataFrame,  # clean: canonical GSTINs for ledger master
    vendors: pd.DataFrame,
    fg_skus: pd.DataFrame,          # messy: DQ-5 unit costs zeroed
    rng: np.random.Generator,
    ar_payments: pd.DataFrame | None = None,
    ap_payments: pd.DataFrame | None = None,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    sales_xml = _build_sales_xml(sales, customers)
    write_text_verified(_pretty_xml(sales_xml), out_dir / "tally_sales.xml", validate_xml=True)

    purch_xml = _build_purchases_xml(purchases, vendors, rng)
    write_text_verified(_pretty_xml(purch_xml), out_dir / "tally_purchases.xml", validate_xml=True)

    stock_xml = _build_stock_items_xml(fg_skus)
    write_text_verified(_pretty_xml(stock_xml), out_dir / "tally_stock_items.xml", validate_xml=True)

    # New: party ledger master with canonical names and clean GSTINs
    ledger_xml = _build_ledger_master_xml(customers_clean, vendors)
    write_text_verified(_pretty_xml(ledger_xml), out_dir / "tally_ledger_master.xml", validate_xml=True)

    if ar_payments is not None and len(ar_payments) > 0:
        rec_xml = _build_receipts_xml(ar_payments, customers)
        write_text_verified(_pretty_xml(rec_xml), out_dir / "tally_receipts.xml", validate_xml=True)

    if ap_payments is not None and len(ap_payments) > 0:
        pay_xml = _build_payments_xml(ap_payments, vendors, rng)
        write_text_verified(_pretty_xml(pay_xml), out_dir / "tally_payments.xml", validate_xml=True)

    print(f"[messy] Tally XMLs -> {out_dir}/")
    for p in sorted(out_dir.iterdir()):
        print(f"  {p.name}  ({p.stat().st_size // 1024} KB)")


# ─────────────────────────────────────────────────────────────────────────────
# GROUND TRUTH DOCUMENT
# ─────────────────────────────────────────────────────────────────────────────

def write_ground_truth(
    out_path: Path,
    fg_skus: pd.DataFrame,
    vendors: pd.DataFrame,
    purchases: pd.DataFrame,
    sales: pd.DataFrame,
    ar_payments: pd.DataFrame,
    scrap: pd.DataFrame,
    seed: int,
) -> None:
    """Write _ground_truth.md — internal validation key (GITIGNORED)."""
    annual_revenue = sales["amount"].sum() / 3

    # PL-1: WIP impact
    avg_monthly_cogs = annual_revenue * COGS_RATIO / 12
    daily_cogs       = avg_monthly_cogs / 30
    excess_wip       = (WIP_DAYS_ACTUAL - WIP_DAYS_BENCHMARK) * daily_cogs
    wip_annual_coc   = excess_wip * COST_OF_CAPITAL

    # PL-2: negative CM impact
    neg_skus = fg_skus[fg_skus["has_negative_cm"]]
    neg_cm_total = 0.0
    neg_lines = []
    for _, sku in neg_skus.iterrows():
        cm = sku["list_price"] - sku["std_cost"]
        sold_qty = sales[sales["sku_id"] == sku["sku_id"]]["qty"].sum() / 3
        impact   = cm * sold_qty
        neg_cm_total += impact
        neg_lines.append(
            f"  - `{sku['sku_id']}` {sku['name']}: "
            f"price ₹{sku['list_price']:.0f}, cost ₹{sku['std_cost']:.0f}, "
            f"CM ₹{cm:.0f}/unit × {sold_qty:.0f} units/yr = "
            f"**₹{impact/1000:.1f}K/yr**"
        )

    # PL-3: DSO Tier-C impact
    tier_c_rev = (
        sales.merge(
            ar_payments[["invoice_id", "customer_tier"]],
            left_on="txn_id", right_on="invoice_id", how="left",
        )
        .query("customer_tier == 'C'")["amount"].sum() / 3
    )
    excess_recv = tier_c_rev * (DSO_TIER_C - DSO_BENCHMARK) / 365
    dso_coc     = excess_recv * COST_OF_CAPITAL

    # PL-4: vendor overcharge
    ov_vid = vendors[vendors["is_overcharge_vendor"]]["vendor_id"].iloc[0]
    ov_spend_annual = purchases[purchases["vendor_id"] == ov_vid]["amount"].sum() / 3
    ov_impact       = ov_spend_annual * OVERCHARGE_RATE

    # PL-5: blocked GST ITC (non-filer vendors)
    non_filer_vids  = set(vendors[vendors["is_gst_non_filer"]]["vendor_id"])
    nf_spend_annual = purchases[~purchases["itc_eligible"]]["amount"].sum() / 3
    blocked_itc     = nf_spend_annual * GST_RATE_BLOCKED
    nf_count        = len(non_filer_vids)

    # PL-6: emergency procurement premium
    emg_purchases   = purchases[purchases["is_emergency"]]
    emg_spend       = emg_purchases["amount"].sum() / 3
    emg_count       = len(emg_purchases) // 3
    emg_impact      = emg_spend * EMERGENCY_PREMIUM_RATE

    # PL-7: excess production scrap
    scrap_annual    = scrap["excess_scrap_value"].sum() / 3
    material_annual = scrap["material_input"].sum() / 3
    avg_actual_pct  = scrap["actual_scrap_pct"].mean()

    spec_4_total = wip_annual_coc + abs(neg_cm_total) + dso_coc + ov_impact
    total_impact = spec_4_total + blocked_itc + emg_impact + scrap_annual
    leak_pct     = total_impact / annual_revenue * 100
    spec_4_pct   = spec_4_total / annual_revenue * 100

    no_gst_ids = [f"CUST{i+1:03d}" for i in NO_GST_CUST_INDICES]

    md = f"""# _ground_truth.md — PIP Training Dataset Validation Key
> **INTERNAL USE ONLY — GITIGNORED — DO NOT SHARE WITH FA TEAM**

Generated : {date.today().isoformat()}
Seed      : `{seed}`
Regenerate: `python datasets/generate_dataset.py --seed {seed}`

---

## Company Profile
| Field | Value |
|---|---|
| Name | {COMPANY_NAME} |
| Period | Apr 2023 – Mar 2026 (36 months, 3 FYs) |
| Avg annual revenue | ₹{annual_revenue/1e7:.2f} Cr (₹{annual_revenue/1e5:.0f} Lakhs) |
| COGS ratio | {COGS_RATIO*100:.0f} % |
| FG SKUs | {NUM_FG_SKUS} |
| RM SKUs | {NUM_RM_SKUS} |
| Vendors | {NUM_VENDORS} (top 5 = 70 % spend) |
| Customers | {NUM_CUSTOMERS} (top 10 = 65 % revenue) |

---

## Planted Data-Quality Issues

### DQ-1 · Vendor Name Variants (Tata Steel / VEN001)
- Location: `messy/tally_purchases.xml` -> `<PARTYLEDGERNAME>`
- Variants: {", ".join(f'`{v}`' for v in TATA_STEEL_VARIANTS)}
- Fix: normalise all 4 to `Tata Steel` before aggregating spend
- Validation: `clean/vendors.csv` row VEN001 = canonical name

### DQ-2 · Missing Unit Prices (~14 % of purchase lines)
- Location: `messy/tally_purchases.xml` -> `<RATE>` element = empty string
- Affected: ~{int(len(purchases) * MISSING_PRICE_RATE)} of {len(purchases)} rows
- Fix: flag null-price rows; impute from `rm_skus.commodity_index_price`
- Validation: `clean/purchases.csv` has `unit_price` populated in every row

### DQ-3 · October 2024 Incomplete (bank rec pending)
- Location:
  - `messy/tally_purchases.xml` — 60 % of Oct-2024 purchase vouchers removed
  - `messy/tally_sales.xml`    — 40 % of Oct-2024 sales vouchers removed
  - `clean/bank_reconciliation.csv` row `2024-10` -> `is_complete = False`
- Fix: exclude 2024-10 from YTD ratios or extrapolate from Sep/Nov average

### DQ-4 · Customers Without GST Number (3 customers)
- Location: `messy/tally_sales.xml` -> `<PARTYGSTIN>` element = empty string
- Customer IDs: {", ".join(no_gst_ids)} (all Tier C)
- Fix: raise data-quality alert; block from B2B GST-credit chain
- Validation: `clean/customers.csv` has `gstin` populated for ALL 85 customers

### DQ-5 · SKUs with Zero Unit Cost (12 SKUs)
- Location: `messy/tally_stock_items.xml` -> `<STANDARDCOST>` = `0.0` for FG-201 … FG-212
- Fix: impute from `std_cost` or escalate to manufacturing/costing team
- Validation: `clean/fg_skus.csv` has `unit_cost` > 0 for all 220 SKUs
- Note: these 12 SKUs do NOT overlap with the negative-CM SKUs

---

## Planted Profit Leaks

### PL-1 · WIP Days = {WIP_DAYS_ACTUAL} (Benchmark = {WIP_DAYS_BENCHMARK})
- Location: `clean/wip_inventory.csv` -> `wip_days` column = {WIP_DAYS_ACTUAL} always
- Excess WIP balance: ₹{excess_wip/1e5:.1f} Lakhs (₹{excess_wip/1e7:.2f} Cr)
- **P&L impact @ {int(COST_OF_CAPITAL*100)} % CoC: ₹{wip_annual_coc/1000:.1f}K/yr**
- Engine check: `WIP_Days = wip_closing_value / (monthly_COGS / 30)` -> flag if > 25

### PL-2 · Negative Contribution Margin — 2 SKUs
- Location: `clean/fg_skus.csv` -> `has_negative_cm = True`
{chr(10).join(neg_lines)}
- **Total annual CM loss: ₹{abs(neg_cm_total)/1000:.1f}K/yr**
- Engine check: `CM_per_unit = list_price - std_cost` -> flag if CM < 0
- Root cause (simulated): RM price spike not passed through to list price

### PL-3 · DSO = {DSO_TIER_C} Days for Tier-C Customers (Benchmark = {DSO_BENCHMARK})
- Location: `clean/ar_payments.csv` -> `days_outstanding` where `customer_tier = C`
- Tier-C annual revenue: ₹{tier_c_rev/1e7:.2f} Cr (₹{tier_c_rev/1e5:.1f} Lakhs)
- Excess receivables: ₹{excess_recv/1000:.1f}K ({DSO_TIER_C - DSO_BENCHMARK} extra days)
- **P&L impact @ {int(COST_OF_CAPITAL*100)} % CoC: ₹{dso_coc/1000:.1f}K/yr**
- Engine check: avg `days_outstanding` per tier -> flag Tier C > 60 days

### PL-4 · Vendor Overcharging +{int(OVERCHARGE_RATE*100)} % vs Commodity Index
- Source taxonomy: AI_system.docx — Layer 2 (Statistical Variance)
- Vendor: {OVERCHARGE_VENDOR_NAME} (`{ov_vid}`)
- Category: Cold-Rolled Steel Sheet (RM-001 … RM-010 range)
- Annual spend: ₹{ov_spend_annual/1e7:.2f} Cr (₹{ov_spend_annual/1e5:.1f} Lakhs)
- **Overcharge: ₹{ov_impact/1000:.1f}K/yr**
- Engine check: `price_deviation = unit_price / commodity_index_price - 1` -> flag if > 5 %
- Validation: `clean/rm_skus.csv` `commodity_index_price` = fair reference

### PL-5 · Blocked GST Input Tax Credit — {nf_count} Non-Filer Vendors (Compliance Leakage)
- Source taxonomy: AI_system.docx — Layer 1: "If AP_Invoices.ITC_Blocked > 0"
- Mechanism: {nf_count} vendors (VEN006–VEN009) have lapsed GSTINs → purchases from them
  do not qualify for ITC → effective input cost is 18% higher on that spend
- Location: `clean/vendors.csv` → `is_gst_non_filer = True` for VEN006–VEN009
  `clean/purchases.csv` → `itc_eligible = False` for those vendors' rows
- Annual non-filer purchase spend: ₹{nf_spend_annual/1e5:.1f} Lakhs
- **Blocked ITC: ₹{blocked_itc/1000:.1f}K/yr**
- Engine check: `purchases[~itc_eligible].amount.sum() × 0.18` → flag if > ₹2L/yr

### PL-6 · Emergency Procurement Premium (Procurement Leakage)
- Source taxonomy: AI_system.docx — Layer 1: "If Purchase_Orders.Planned = N AND Discount% = 0"
- Mechanism: {int(EMERGENCY_PO_RATE*100)}% of POs are spot/emergency buys, missing the
  standard {int(EMERGENCY_PREMIUM_RATE*100)}% contracted-rate bracket (6% discount + 2% freight premium)
- Location: `clean/purchases.csv` → `is_emergency = True` on ~{emg_count} POs/yr
- Annual emergency purchase spend: ₹{emg_spend/1e5:.1f} Lakhs
- **Premium cost: ₹{emg_impact/1000:.1f}K/yr**
- Engine check: `emergency_pct = purchases.is_emergency.mean()` → flag if > 8%;
  `missed_discount = purchases[is_emergency].amount.sum() × {EMERGENCY_PREMIUM_RATE}`

### PL-7 · Excess Production Scrap / Material Wastage (Production Leakage)
- Source taxonomy: AI_system.docx — Layer 2: "Monitor wastage% — flag if crosses 2% threshold"
- Mechanism: Actual scrap rate ~{avg_actual_pct*100:.1f}% vs standard {SCRAP_STANDARD_PCT*100:.1f}%
  → unrecovered material cost each month
- Location: `clean/scrap_log.csv` → `excess_scrap_value` column (all 36 months)
- Annual material input: ₹{material_annual/1e5:.1f} Lakhs
- Standard scrap: {SCRAP_STANDARD_PCT*100:.1f}% | Actual avg: {avg_actual_pct*100:.1f}%
- **Excess scrap value: ₹{scrap_annual/1000:.1f}K/yr**
- Engine check: `scrap_log.actual_scrap_pct.mean()` → flag if > {SCRAP_STANDARD_PCT*100 + 0.5:.1f}%;
  `excess_annual = scrap_log.excess_scrap_value.sum() / years`

---

## Impact Summary

> **MENTOR NOTE:** The four leaks in §3.1 of the IT Team Agenda (PL-1 to PL-4), computed
> with the correct WIP formula, total **₹{spec_4_total/1000:.1f}K = {spec_4_pct:.2f}% of revenue** —
> below the 2–5% target band. PL-5 to PL-7 were added from the AI_system.docx leakage
> taxonomy to reach a mid-band total. Raise with mentor: are PL-1 to PL-4 intended to be
> the only leaks, or does the programme spec assume the broader 7-leak taxonomy?

| Leak | Layer | Annual ₹ Impact | % Revenue |
|---|---|---|---|
| PL-1 WIP excess financing | Spec §3.1 | ₹{wip_annual_coc/1000:.1f}K | {wip_annual_coc/annual_revenue*100:.2f} % |
| PL-2 Negative CM SKUs | Spec §3.1 | ₹{abs(neg_cm_total)/1000:.1f}K | {abs(neg_cm_total)/annual_revenue*100:.2f} % |
| PL-3 DSO financing Tier-C | Spec §3.1 | ₹{dso_coc/1000:.1f}K | {dso_coc/annual_revenue*100:.2f} % |
| PL-4 Vendor overcharge | Spec §3.1 | ₹{ov_impact/1000:.1f}K | {ov_impact/annual_revenue*100:.2f} % |
| *§3.1 sub-total* | | *₹{spec_4_total/1000:.1f}K* | *{spec_4_pct:.2f} %* |
| PL-5 Blocked GST ITC | AI_sys L1 | ₹{blocked_itc/1000:.1f}K | {blocked_itc/annual_revenue*100:.2f} % |
| PL-6 Emergency procurement | AI_sys L1 | ₹{emg_impact/1000:.1f}K | {emg_impact/annual_revenue*100:.2f} % |
| PL-7 Excess scrap wastage | AI_sys L2 | ₹{scrap_annual/1000:.1f}K | {scrap_annual/annual_revenue*100:.2f} % |
| **TOTAL** | | **₹{total_impact/1000:.1f}K** | **{leak_pct:.2f} %** |

Target range: 2–5 % of ₹{annual_revenue/1e7:.1f} Cr = ₹{annual_revenue*0.02/1000:.0f}K–₹{annual_revenue*0.05/1000:.0f}K

---

## Ratio Engine Test Assertions

```python
# PL-1
assert wip_df["wip_days"].mean() == {WIP_DAYS_ACTUAL}

# PL-2
neg = fg_skus[fg_skus["list_price"] < fg_skus["std_cost"]]
assert len(neg) == 2
assert set(neg["sku_id"]) == {{"FG-089", "FG-156"}}

# PL-3
dso_c = ar_payments[ar_payments["customer_tier"]=="C"]["days_outstanding"].mean()
assert {DSO_TIER_C - 12} < dso_c < {DSO_TIER_C + 12}

# PL-4
# purchases[vendor==VEN002].unit_price / rm_skus.commodity_index_price ≈ 1.{int(OVERCHARGE_RATE*100)}

# DQ-4 (in messy XML, NOT in clean CSV)
assert customers["gstin"].notna().all()   # clean CSV: all 85 have GSTIN
# messy XML: PARTYGSTIN empty for {no_gst_ids}

# DQ-5 (in messy XML, NOT in clean CSV)
assert (fg_skus["unit_cost"] == 0).sum() == 0   # clean CSV: no zero costs
# messy XML: STANDARDCOST = 0.0 for FG-201 … FG-212

# PL-5
assert "itc_eligible" in purchases.columns
assert (~purchases["itc_eligible"]).sum() > 0

# PL-6
assert "is_emergency" in purchases.columns
emg_rate = purchases["is_emergency"].mean()
assert 0.10 < emg_rate < 0.14

# PL-7
assert "excess_scrap_value" in scrap_log.columns
assert scrap_log["actual_scrap_pct"].mean() > scrap_log["standard_scrap_pct"].iloc[0]
```
"""
    write_text_verified(md, out_path)
    print(f"\n[ground truth] {out_path}  (gitignored — do not share)")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Generate PIP training dataset — Alquimie Advisors."
    )
    ap.add_argument("--seed",       type=int, default=42)
    ap.add_argument("--output-dir", default="datasets")
    args = ap.parse_args()

    rng = _rng(args.seed)
    out = Path(args.output_dir)

    sep = "=" * 60
    print(f"\n{sep}\n  Alquimie Advisors — PIP Dataset Generator  (seed={args.seed})\n{sep}")

    print("\n[1/6] Master tables …")
    customers = gen_customers(rng)
    vendors   = gen_vendors(rng)
    fg_skus   = gen_fg_skus(rng)
    rm_skus   = gen_rm_skus(rng)
    print(f"  customers={len(customers)}  vendors={len(vendors)}  "
          f"FG={len(fg_skus)}  RM={len(rm_skus)}")

    print("[2/6] Transactions …")
    sales      = gen_sales(rng, customers, fg_skus)
    purchases  = gen_purchases(rng, vendors, rm_skus)
    purchases  = tag_emergency_purchases(purchases, rng)   # PL-6 flag
    wip        = gen_wip(rng, sales)
    scrap      = gen_scrap(rng, purchases)                 # PL-7 table
    ar         = gen_ar_payments(rng, sales, customers)
    ap_pay     = gen_ap_payments(rng, purchases, vendors)
    bank_rec   = gen_bank_rec(rng)
    print(f"  sales={len(sales)}  purchases={len(purchases)}  "
          f"AR={len(ar)}  AP={len(ap_pay)}  scrap={len(scrap)}")
    emg_pct = purchases["is_emergency"].mean() * 100
    itc_rows = (~purchases["itc_eligible"]).sum()
    print(f"  PL-5 ITC-blocked rows: {itc_rows}  |  PL-6 emergency POs: {int(emg_pct)}%")

    print("[3/6] Clean CSVs …")
    export_clean_csvs(out / "clean", {
        "customers":           customers,
        "vendors":             vendors,
        "fg_skus":             fg_skus,
        "rm_skus":             rm_skus,
        "sales":               sales,
        "purchases":           purchases,
        "wip_inventory":       wip,
        "scrap_log":           scrap,
        "ar_payments":         ar,
        "ap_payments":         ap_pay,
        "bank_reconciliation": bank_rec,
    })

    print("[4/6] Injecting quality issues …")
    messy_customers = inject_no_gstin(customers)            # DQ-4 (messy XML only)
    messy_fg_skus   = inject_zero_unit_cost(fg_skus)        # DQ-5 (messy XML only)
    purch_messy = inject_missing_prices(purchases, rng)     # DQ-2
    purch_messy = inject_oct24_gaps(purch_messy, "po_date", 0.60, rng)    # DQ-3
    sales_messy = inject_oct24_gaps(sales, "invoice_date", 0.40, rng)     # DQ-3
    no_gst_count = messy_customers["gstin"].isna().sum()
    zero_cost_count = (messy_fg_skus["unit_cost"] == 0).sum()
    print(f"  DQ-4 null GSTINs injected: {no_gst_count}  (clean CSV: 0)")
    print(f"  DQ-5 zero unit costs injected: {zero_cost_count}  (clean CSV: 0)")
    n_blank = round(len(purchases) * MISSING_PRICE_RATE)
    print(f"  DQ-2 blank prices: {n_blank}/{len(purchases)} = {n_blank/len(purchases)*100:.1f}%")
    print(f"  purchase rows: {len(purchases)} -> {len(purch_messy)}")
    print(f"  sales rows:    {len(sales)} -> {len(sales_messy)}")

    print("[5/6] Tally XML (messy) …")
    # Filter receipts/payments: only for invoices in messy data AND paid by reference date
    messy_inv_ids = set(sales_messy["txn_id"])
    ar_messy = ar[
        ar["invoice_id"].isin(messy_inv_ids)
        & (ar["payment_date"] <= DATE_END)
    ].copy()
    messy_po_ids = set(purch_messy["txn_id"])
    ap_messy = ap_pay[
        ap_pay["po_id"].isin(messy_po_ids)
        & (ap_pay["payment_date"] <= DATE_END)
    ].copy()
    print(f"  Receipts in XML: {len(ar_messy)}/{len(ar)} "
          f"({len(ar) - len(ar_messy)} unpaid/removed)")
    print(f"  Payments in XML: {len(ap_messy)}/{len(ap_pay)} "
          f"({len(ap_pay) - len(ap_messy)} unpaid/removed)")
    export_tally_xml(
        out / "messy", sales_messy, purch_messy,
        messy_customers, customers, vendors, messy_fg_skus, rng,
        ar_payments=ar_messy, ap_payments=ap_messy,
    )

    print("[6/6] Ground truth document …")
    write_ground_truth(
        out / "_ground_truth.md",
        fg_skus, vendors, purchases, sales, ar, scrap, args.seed,
    )

    print(f"\n{sep}")
    print(f"  Clean CSVs   -> {out}/clean/")
    print(f"  Messy XML    -> {out}/messy/")
    print(f"  Ground truth -> {out}/_ground_truth.md  (gitignored)")
    print(f"{sep}\n")


if __name__ == "__main__":
    main()

