"""
products/debt_calculator/streamlit_app.py — Internal Streamlit fallback (§3).

The public product is React (DebtCalculator.jsx / index.html). This Streamlit app is the
internal-tooling fallback; it reuses the SAME deterministic calculator.py so there is no
second implementation to drift.

Run:  streamlit run products/debt_calculator/streamlit_app.py
No client data stored; Streamlit session state only.
"""

from __future__ import annotations

import streamlit as st

from products.debt_calculator import calculator as c


def main():
    st.set_page_config(page_title="Digital Debt Calculator", layout="centered")
    st.title("Digital Debt Calculator")
    st.caption("A 2-minute estimate of annual profit leakage. Draft assumptions "
               "pending FA sign-off. Nothing is stored or transmitted.")

    band = st.selectbox("1. Annual revenue band", list(c.REVENUE_BANDS))
    sector = st.selectbox("2. Sector", list(c.SECTOR_FACTORS))
    dso = st.number_input("3. Days customers take to pay (DSO)", 0, 365, 60)
    inventory = st.number_input("4. Total inventory value (₹)", 0, value=5_000_000, step=100_000)
    slob = st.number_input("5. Slow/obsolete stock (% of inventory)", 0, 100, 15)
    hours = st.number_input("6. Manual reporting hours per week", 0, 168, 8)
    gst = st.selectbox("7. GST compliance rating", list(c.GST_LEAK_RATE))
    ar = st.selectbox("8. Receivables (AR) aging status", list(c.AR_STATUS_RATE))

    try:
        r = c.estimate_leakage(band, sector, dso, inventory, slob, hours, gst, ar)
    except ValueError as exc:
        st.error(str(exc))
        return

    st.markdown(
        f"<div style='border-left:8px solid #B3261E;padding:12px 18px;"
        f"background:#F4F1EA;border-radius:8px'>"
        f"<div style='color:#5A6472'>Estimated annual profit leakage</div>"
        f"<div style='font-size:34px;font-weight:800;color:#B3261E'>"
        f"₹{r.total_annual_inr:,.0f}</div>"
        f"<div>≈ {r.pct_of_revenue}% of estimated revenue</div></div>",
        unsafe_allow_html=True)

    st.subheader("Where it comes from")
    labels = {
        "receivables_financing": "Slow collections (financing)",
        "inventory_slob_drag": "Slow / obsolete inventory",
        "manual_reporting_cost": "Manual reporting time",
        "gst_itc_leakage": "Blocked GST credit",
        "ar_bad_debt_provision": "Receivables provision",
    }
    st.table([{"Driver": labels[k], "₹ / yr": f"{r.components[k]:,.0f}"}
              for k in labels])


if __name__ == "__main__":
    main()
