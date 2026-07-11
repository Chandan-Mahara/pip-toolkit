"""
predictive/no_show - Phase C: Booking cancellation / no-show risk model.

Fully-labelled, supervised classifier. Every historical booking's outcome
(`status`) is known, so the model trains on past bookings and scores bookings by the
probability they will NOT materialise (Cancelled or No-show). Purpose: require
deposits on risky bookings and overbook safely.

READ-ONLY predictive layer: it outputs risk tags only and NEVER touches, feeds, or
recomputes any number the deterministic engine produces. Simple and explainable
(logistic regression on booking-time features only - no post-arrival leakage).

Run:  python -m predictive.no_show --workbook path/to/hotel_dataset.xlsx --out no_show_priority.csv
Requires: scikit-learn (predictive layer only; the deterministic engine stays ML-free).
"""
from __future__ import annotations
import argparse
import sys
import pandas as pd

HIGH_T = 0.60
MED_T = 0.30

FEATURES = ["is_ota", "is_corp", "lead_time_days", "deposit_paid",
            "room_nights", "arrival_month", "arrival_dow"]

_ACTION = {
    "HIGH": "require full advance deposit; safe to overbook against it",
    "MEDIUM": "require partial deposit; reconfirm 48h before arrival",
    "LOW": "standard - no deposit required",
}


def _tier(p: float) -> str:
    if p >= HIGH_T:
        return "HIGH"
    if p >= MED_T:
        return "MEDIUM"
    return "LOW"


def _load(path: str) -> pd.DataFrame:
    bk = pd.read_excel(path, sheet_name="bookings")
    bk.columns = [c.lower() for c in bk.columns]
    need = {"booking_id", "booking_date", "arrival_date", "lead_time_days",
            "channel", "room_nights", "adr", "deposit_paid", "status"}
    missing = need - set(bk.columns)
    if missing:
        print(f"ERROR: bookings sheet is missing {sorted(missing)}.")
        print("Regenerate the dataset with the bookings sheet first.")
        sys.exit(1)
    return bk


def _build_X(df: pd.DataFrame) -> pd.DataFrame:
    # Leakage-safe: every feature is known at booking time. No status, no
    # booking_id, no post-arrival field. bookings has no customer_id (no history).
    ch = df["channel"].astype(str).str.lower()
    arr = pd.to_datetime(df["arrival_date"])
    out = pd.DataFrame({
        "is_ota": (ch == "ota").astype(int).values,
        "is_corp": (ch == "corporate").astype(int).values,
        "lead_time_days": pd.to_numeric(df["lead_time_days"], errors="coerce").fillna(0).values,
        "deposit_paid": pd.to_numeric(df["deposit_paid"], errors="coerce").fillna(0).astype(int).values,
        "room_nights": pd.to_numeric(df["room_nights"], errors="coerce").fillna(0).values,
        "arrival_month": arr.dt.month.values,
        "arrival_dow": arr.dt.dayofweek.values,
    }, index=df.index)
    return out[FEATURES]


def main(path: str, out: str = "no_show_priority.csv") -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline

    bk = _load(path)
    bk["booking_date"] = pd.to_datetime(bk["booking_date"])
    bk["arrival_date"] = pd.to_datetime(bk["arrival_date"])

    # Walk-ins always check in -> no risk, no signal. Exclude from model + scoring.
    df = bk[bk["channel"].astype(str).str.lower() != "walk-in"].copy()
    if len(df) < 30:
        print("ERROR: too few non-walk-in bookings to train a model.")
        sys.exit(1)

    df["y"] = (df["status"].astype(str).str.lower() != "checked-in").astype(int)
    df = df.sort_values("booking_date").reset_index(drop=True)
    base_rate = df["y"].mean()

    # Honest, out-of-sample validation: time-based 80/20 split (train earlier).
    cut = int(len(df) * 0.80)
    tr, te = df.iloc[:cut], df.iloc[cut:]
    if len(te) >= 5 and tr["y"].nunique() > 1 and te["y"].nunique() > 0:
        m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        m.fit(_build_X(tr), tr["y"].values)
        te = te.assign(p=m.predict_proba(_build_X(te))[:, 1])
        te_sorted = te.sort_values("p", ascending=False)
        k = max(1, int(len(te) * 0.20))
        prec = te_sorted.head(k)["y"].mean()
        eval_str = (f"Precision@top-20% = {prec:.0%}  (vs {te['y'].mean():.0%} base rate) "
                    f"on held-out later bookings")
    else:
        eval_str = "Precision: insufficient spread for a time-split evaluation (thin data)"

    # Deployment scoring: refit on ALL history, score every current booking.
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    model.fit(_build_X(df), df["y"].values)
    scored = df.assign(risk=model.predict_proba(_build_X(df))[:, 1])
    scored["tier"] = scored["risk"].map(_tier)

    print("=" * 74)
    print(f"NO-SHOW / CANCELLATION RISK MODEL (Phase C)  -  {path}")
    print("=" * 74)
    print(f"Trained on {len(df)} bookings | cancel/no-show base rate {base_rate:.0%}")
    print(f"Eval: {eval_str}")
    print("-" * 74)
    top = scored.sort_values("risk", ascending=False).head(10)
    print("TOP BOOKINGS BY NON-ARRIVAL RISK:")
    for _, r in top.iterrows():
        print(f"  {str(r['booking_id']):12s} {str(r['arrival_date'].date()):11s} "
              f"{str(r['channel']):10s} lead {int(r['lead_time_days']):>4d}d "
              f"dep {int(r['deposit_paid'])}   risk {r['risk']:.0%}   {r['tier']}")
    print("-" * 74)
    print(f"Tier counts -> HIGH {(scored['tier']=='HIGH').sum()} | "
          f"MEDIUM {(scored['tier']=='MEDIUM').sum()} | LOW {(scored['tier']=='LOW').sum()}")

    ranked = scored.sort_values("risk", ascending=False).copy()
    ranked["risk_pct"] = (ranked["risk"] * 100).round(1)
    ranked["deposit_paid"] = ranked["deposit_paid"].astype(int)
    ranked["lead_time_days"] = ranked["lead_time_days"].astype(int)
    ranked["action"] = ranked["tier"].map(_ACTION)
    ranked["arrival_date"] = ranked["arrival_date"].dt.date
    cols = ["booking_id", "arrival_date", "channel", "lead_time_days",
            "deposit_paid", "risk_pct", "tier", "action"]
    ranked[cols].to_csv(out, index=False)
    print(f"Ranked non-arrival-risk list written: {out}")
    print("-" * 74)
    print("ACTION GUIDE:")
    print("  HIGH   -> require full advance deposit; safe to overbook against it")
    print("  MEDIUM -> require partial deposit; reconfirm 48h before arrival")
    print("  LOW    -> standard - no deposit required")
    print("-" * 74)
    print("SEPARATE LAYER: read-only risk tags for the front desk / revenue team.")
    print("The deterministic engine's numbers remain the sole source of truth; this")
    print("never alters them.")
    print("=" * 74)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Phase C no-show / cancellation risk model")
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", default="no_show_priority.csv")
    args = ap.parse_args()
    main(args.workbook, args.out)
