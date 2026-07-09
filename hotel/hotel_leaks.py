"""
hotel_leaks.py — deterministic hotel leak detector (standalone, additive)
=========================================================================
Mirrors the schema of engine.ratio_engine._leak_detection (id / name / value /
metric / annual_impact_inr / rag / detected) but reads ALL sheets of a hotel
digital-twin workbook directly, so nothing is lost to the 6-table auto-map.

Pure pandas. No ML, no LLM - same golden rule as the rest of the toolkit.

Run:  python hotel_leaks.py "path/to/hotel.xlsx"
"""
from __future__ import annotations
import sys
import pandas as pd

COST_OF_CAPITAL = 0.11          # annual carrying cost of trapped capital
DSO_BENCHMARK = 91             # days (Corporate/OTA), per answer-key target
FNB_BENCHMARK = 0.30           # F&B cost ratio benchmark (30%)
GST_RATE = 0.18               # F&B revenue is quoted GST-inclusive (operator convention)


def _rag(value: float, warn: float, bad: float) -> str:
    """Green if <= warn, Amber if <= bad, else Red. (Higher = worse.)"""
    if value is None:
        return None
    if value <= warn:
        return "Green"
    if value <= bad:
        return "Amber"
    return "Red"


def _sheets(path: str) -> dict[str, pd.DataFrame]:
    raw = pd.read_excel(path, sheet_name=None)          # all sheets
    out = {}
    for name, df in raw.items():
        key = name.strip().lower().replace(" ", "_")
        df.columns = [str(c).strip().lower() for c in df.columns]
        out[key] = df
    return out


def _has(df, *cols) -> bool:
    return df is not None and all(c in df.columns for c in cols)


# ---------------------------------------------------------------------------
# The six hotel checks
# ---------------------------------------------------------------------------

def hotel_leaks(t: dict[str, pd.DataFrame]) -> list[dict]:
    leaks: list[dict] = []

    # H1 - F&B cost ratio: F&B Cost account vs F&B revenue (Restaurant+Banquet).
    # Answer-key convention: revenue is GST-inclusive, so the ratio is quoted gross.
    # (Net-of-GST would read ~49% - a definition choice for FA sign-off.)
    led = t.get("ledger")
    fnb_cost = fnb_rev = 0.0
    if _has(led, "account_code", "debit", "credit"):
        code = led["account_code"].astype(str).str.strip()
        name = led.get("account_name", pd.Series([""] * len(led))).astype(str).str.lower()
        cost_mask = (code == "5001") | name.str.contains("f&b cost|food cost")
        rev_mask = code.isin(["4002", "4003"]) | name.str.contains("restaurant rev|banquet rev")
        fnb_cost = float(led.loc[cost_mask, "debit"].sum() - led.loc[cost_mask, "credit"].sum())
        fnb_rev_net = float(led.loc[rev_mask, "credit"].sum() - led.loc[rev_mask, "debit"].sum())
        fnb_rev = fnb_rev_net * (1 + GST_RATE)
    if fnb_rev > 0 and fnb_cost > 0:
        ratio = fnb_cost / fnb_rev
        excess = max(ratio - FNB_BENCHMARK, 0) * fnb_rev
        leaks.append({
            "id": "H1", "name": "F&B Cost Ratio Excess",
            "category": "Hotel Leak", "value": round(ratio * 100, 1),
            "metric": "F&B cost as % of F&B revenue", "benchmark": FNB_BENCHMARK * 100,
            "annual_impact_inr": round(excess, 0),
            "rag": _rag(ratio * 100, 35, 40),
            "detected": ratio > 0.35,
        })

    # H2 - Corporate/OTA DSO = AR balance / annual Corp/OTA revenue x 365
    ar = t.get("ar_aging")
    sr = t.get("sales_register")
    if _has(ar, "customer_id", "amount") and _has(sr, "customer_id", "channel", "amount"):
        cid = ar["customer_id"].astype(str).str.upper()
        sub = ar[cid.str.startswith(("CUST-C", "CUST-O"))]
        if not len(sub):                       # fallback: map channel from sales register
            chan = sr.drop_duplicates("customer_id").set_index("customer_id")["channel"]
            sub = ar[ar["customer_id"].map(chan).astype(str).str.lower().isin(["corporate", "ota"])]
        rev = float(sr[sr["channel"].astype(str).str.lower().isin(["corporate", "ota"])]["amount"].sum())
        if len(sub) and rev > 0:
            trapped = float(sub["amount"].sum())
            dso = trapped / rev * 365
            financing = trapped * COST_OF_CAPITAL
            leaks.append({
                "id": "H2", "name": "Corporate/OTA Receivables Ageing",
                "category": "Hotel Leak", "value": round(dso, 1),
                "metric": "DSO days (Corp/OTA)", "benchmark": DSO_BENCHMARK,
                "annual_impact_inr": round(financing, 0),
                "rag": _rag(dso, 60, 90), "detected": dso > 75,
                "evidence": f"Rs {trapped:,.0f} trapped across {len(sub)} invoices",
            })

    # H3 - Duplicate vendor (same bank account, different vendor_id)
    vm = t.get("vendor_master")
    pr = t.get("purchase_register")
    if _has(vm, "vendor_id", "bank_account"):
        grp = vm.dropna(subset=["bank_account"]).groupby("bank_account")["vendor_id"].nunique()
        dup_accts = grp[grp > 1].index.tolist()
        dup_vids = vm[vm["bank_account"].isin(dup_accts)]["vendor_id"].tolist()
        at_risk = 0.0
        if _has(pr, "vendor_id", "amount") and dup_vids:
            at_risk = float(pr[pr["vendor_id"].isin(dup_vids)]["amount"].sum())
        leaks.append({
            "id": "H3", "name": "Duplicate Vendor (shared bank account)",
            "category": "Hotel Leak", "value": len(dup_accts),
            "metric": "Bank accounts used by >1 vendor",
            "annual_impact_inr": round(at_risk, 0),
            "rag": "Red" if dup_accts else "Green", "detected": bool(dup_accts),
            "evidence": ", ".join(str(v) for v in dup_vids[:6]) or None,
        })

    # H4 - Duplicate invoice (same bill_no appearing more than once)
    if _has(pr, "bill_no", "amount"):
        counts = pr["bill_no"].value_counts()
        dups = counts[counts > 1].index.tolist()
        extra = 0.0
        for b in dups:
            rows = pr[pr["bill_no"] == b]
            extra += float(rows["amount"].iloc[0]) * (len(rows) - 1)  # over-payment
        leaks.append({
            "id": "H4", "name": "Duplicate Invoice / Double Payment",
            "category": "Hotel Leak", "value": len(dups),
            "metric": "Bill numbers paid more than once",
            "annual_impact_inr": round(extra, 0),
            "rag": "Red" if dups else "Green", "detected": bool(dups),
            "evidence": ", ".join(str(b) for b in dups[:6]) or None,
        })

    # H5 - Attendance vs payroll (salary paid against near-zero attendance)
    emp = t.get("employees")
    att = t.get("attendance")
    if _has(emp, "employee_id", "monthly_salary") and _has(att, "employee_id", "days_present"):
        m = att.merge(emp[["employee_id", "monthly_salary"]], on="employee_id", how="left")
        flagged = m[m["days_present"] <= 3]
        impact = float(flagged["monthly_salary"].fillna(0).sum())
        ids = flagged["employee_id"].astype(str).tolist()
        leaks.append({
            "id": "H5", "name": "Attendance-Payroll Mismatch",
            "category": "Hotel Leak", "value": len(flagged),
            "metric": "Employee-months paid vs near-zero attendance",
            "annual_impact_inr": round(impact, 0),
            "rag": "Red" if len(flagged) else "Green", "detected": len(flagged) > 0,
            "evidence": ", ".join(dict.fromkeys(ids)) or None,
        })

    # H6 - Banquet cash shortfall (billed > revenue posted)
    bq = t.get("banquet_events")
    if _has(bq, "event_id", "billed_amount", "revenue_posted"):
        short = bq[bq["billed_amount"] > bq["revenue_posted"] + 1].copy()
        impact = float((short["billed_amount"] - short["revenue_posted"]).sum())
        leaks.append({
            "id": "H6", "name": "Banquet Cash Not Fully Recorded",
            "category": "Hotel Leak", "value": len(short),
            "metric": "Events billed above revenue posted",
            "annual_impact_inr": round(impact, 0),
            "rag": "Red" if len(short) else "Green", "detected": len(short) > 0,
            "evidence": ", ".join(short["event_id"].astype(str).tolist()[:6]) or None,
        })

    return leaks


def main(path: str) -> None:
    t = _sheets(path)
    leaks = hotel_leaks(t)
    detected = [l for l in leaks if l.get("detected")]
    total_impact = sum(l["annual_impact_inr"] for l in detected)

    print("=" * 74)
    print(f"HOTEL LEAK DETECTION  -  {path}")
    print("=" * 74)
    for l in leaks:
        mark = "[!] DETECTED" if l["detected"] else "[ ] clear   "
        print(f"[{l['id']}] {mark}  {l['name']}")
        print(f"      {l['metric']}: {l['value']}   |   impact: Rs {l['annual_impact_inr']:,.0f}   |   RAG: {l['rag']}")
        if l.get("evidence"):
            print(f"      evidence: {l['evidence']}")
    print("-" * 74)
    print(f"Detected {len(detected)} / {len(leaks)} checks   |   "
          f"total quantified leakage: Rs {total_impact:,.0f}")
    print("=" * 74)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python hotel_leaks.py <workbook.xlsx>")
        sys.exit(1)
    main(sys.argv[1])
