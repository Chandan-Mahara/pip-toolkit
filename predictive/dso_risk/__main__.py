"""
predictive/dso_risk - Phase A: Collection-Delay (DSO) risk model.

Supervised model. Labels come from sales_register.payment_date / days_to_pay.
This is a READ-ONLY predictive layer: it outputs risk tags only and NEVER
touches, feeds, or recomputes any number the deterministic engine produces.
Simple and explainable (logistic regression on 4 features).

Run:  python -m predictive.dso_risk --workbook path/to/hotel_dataset.xlsx
Requires: scikit-learn (predictive layer only; the deterministic engine stays ML-free).
"""
from __future__ import annotations
import argparse
import sys
import pandas as pd

LATE_THRESHOLD = 30            # days-to-pay beyond which an invoice is "late"


def _tier(p: float) -> str:
    if p >= 0.60:
        return "HIGH"
    if p >= 0.30:
        return "MEDIUM"
    return "LOW"


_ACTION = {
    "HIGH": "call today; advance payment for new bookings",
    "MEDIUM": "firm 7-day reminder; schedule follow-up",
    "LOW": "standard billing cycle",
}


def _load(path: str) -> pd.DataFrame:
    sr = pd.read_excel(path, sheet_name="sales_register")
    sr.columns = [c.lower() for c in sr.columns]
    need = {"payment_date", "days_to_pay", "channel", "customer_id",
            "amount", "invoice_date", "invoice_no"}
    missing = need - set(sr.columns)
    if missing:
        print(f"ERROR: sales_register is missing {sorted(missing)}.")
        print("Regenerate the dataset with the payment_date/days_to_pay labels first.")
        sys.exit(1)
    return sr


def _build_X(df: pd.DataFrame, cust_late_vals) -> pd.DataFrame:
    ch = df["channel"].str.lower()
    return pd.DataFrame({
        "cust_late": list(cust_late_vals),
        "amount": df["amount"].values,
        "is_ota": (ch == "ota").astype(int).values,
        "is_corp": (ch == "corporate").astype(int).values,
    })


def main(path: str, out: str = "dso_risk.csv") -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline

    sr = _load(path)
    sr["invoice_date"] = pd.to_datetime(sr["invoice_date"])
    credit = sr[sr["channel"].str.lower() != "walk-in"].copy()      # cash excluded
    settled = credit[credit["payment_date"].notna()].copy()
    open_inv = credit[credit["payment_date"].isna()].copy()
    if len(settled) < 30:
        print("ERROR: too few settled invoices to train a model.")
        sys.exit(1)

    settled["is_late"] = (settled["days_to_pay"] > LATE_THRESHOLD).astype(int)
    settled = settled.sort_values(["customer_id", "invoice_date"])
    chan_rate = settled.groupby("channel")["is_late"].mean()
    base_rate = settled["is_late"].mean()

    # Leakage-safe training feature: customer's late-rate over PRIOR invoices only.
    settled["cust_prior_late"] = settled.groupby("customer_id")["is_late"].transform(
        lambda s: s.shift(1).expanding().mean())
    settled["cust_prior_late"] = settled.apply(
        lambda r: r["cust_prior_late"] if pd.notna(r["cust_prior_late"])
        else chan_rate.get(r["channel"], base_rate), axis=1)

    X = _build_X(settled, settled["cust_prior_late"])
    y = settled["is_late"].values
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    model.fit(X, y)

    # Honest evaluation: train on earlier months, test on later months.
    cut = settled["invoice_date"].median()
    tr, te = settled[settled["invoice_date"] <= cut], settled[settled["invoice_date"] > cut]
    if len(tr) > 10 and len(te) > 10 and tr["is_late"].nunique() > 1:
        m2 = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        m2.fit(_build_X(tr, tr["cust_prior_late"]), tr["is_late"].values)
        te = te.assign(p=m2.predict_proba(_build_X(te, te["cust_prior_late"]))[:, 1])
        te = te.sort_values("p", ascending=False)
        k = max(1, int(len(te) * 0.20))
        prec = te.head(k)["is_late"].mean()
        eval_str = (f"Precision@top-20% = {prec:.0%}  (vs {te['is_late'].mean():.0%} base rate) "
                    f"on held-out later months")
    else:
        eval_str = "insufficient spread for a time-split evaluation (thin data)"

    cust_full = settled.groupby("customer_id")["is_late"].mean()
    print("=" * 74)
    print(f"DSO RISK MODEL (Phase A)  -  {path}")
    print("=" * 74)
    print(f"Trained on {len(settled)} settled invoices | late(>{LATE_THRESHOLD}d) base rate {base_rate:.0%}")
    print(f"Eval: {eval_str}")
    print(f"Open invoices to score: {len(open_inv)}")
    print("-" * 74)

    if len(open_inv):
        cl = (open_inv["customer_id"].map(cust_full)
              .fillna(open_inv["channel"].map(chan_rate)).fillna(base_rate))
        open_inv = open_inv.assign(risk=model.predict_proba(_build_X(open_inv, cl))[:, 1])
        open_inv["tier"] = open_inv["risk"].map(_tier)
        top = open_inv.sort_values("risk", ascending=False).head(10)
        print("TOP OPEN INVOICES BY COLLECTION RISK:")
        for _, r in top.iterrows():
            print(f"  {r['invoice_no']:16s} {str(r['customer_id']):9s} {r['channel']:10s} "
                  f"Rs {r['amount']:>10,.0f}   risk {r['risk']:.0%}   {r['tier']}")
        print("-" * 74)
        print(f"Tier counts -> HIGH {(open_inv['tier']=='HIGH').sum()} | "
              f"MEDIUM {(open_inv['tier']=='MEDIUM').sum()} | LOW {(open_inv['tier']=='LOW').sum()}")
        # Export the ranked collection-priority list (consumable by the team).
        ranked = open_inv.sort_values("risk", ascending=False).copy()
        ranked["risk_pct"] = (ranked["risk"] * 100).round(1)
        ranked["action"] = ranked["tier"].map(_ACTION)
        cols = ["invoice_no", "customer_id", "channel", "amount", "risk_pct", "tier", "action"]
        ranked[cols].to_csv(out, index=False)
        print(f"Ranked collection-priority list written: {out}")
    print("-" * 74)
    print("ACTION GUIDE:")
    print("  HIGH   -> call today; put customer on advance payment for new bookings")
    print("  MEDIUM -> firm 7-day reminder; schedule follow-up")
    print("  LOW    -> standard billing cycle")
    print("-" * 74)
    print("SEPARATE LAYER: read-only risk tags for the collections team. The deterministic")
    print("engine's DSO leak figure remains the sole source of truth; this never alters it.")
    print("=" * 74)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Phase A DSO collection-risk model")
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", default="dso_risk.csv")
    args = ap.parse_args()
    main(args.workbook, args.out)
