"""
products/questionnaire/streamlit_app.py — Internal Streamlit fallback (§3).

The public product is React (DiagnosticQuestionnaire.jsx / index.html). This Streamlit
app is the internal-tooling fallback for FA-team review and demos. It reuses the SAME
deterministic scoring.py, so there is no second implementation to drift.

Run:  streamlit run products/questionnaire/streamlit_app.py
No client data is stored; Streamlit session state only.
"""

from __future__ import annotations

import streamlit as st

from products.questionnaire import scoring

TIER_COLOR = {"Green": "#2E7D32", "Amber": "#C77700", "Red": "#B3261E"}


def main():
    st.set_page_config(page_title="PIP Diagnostic Questionnaire", layout="centered")
    data = scoring.load_questionnaire()

    st.title(data["meta"]["title"])
    st.caption(f"{data['meta']['status']} — draft content pending FA sign-off. "
               "No data stored or transmitted.")

    answers: dict[str, int] = {}
    with st.form("questionnaire"):
        for sec in data["sections"]:
            st.subheader(sec["title"])
            for q in sec["questions"]:
                labels = [o["label"] for o in q["options"]]
                choice = st.radio(f"**{q['id']}** — {q['text']}", labels,
                                  index=None, key=q["id"])
                if choice is not None:
                    answers[q["id"]] = labels.index(choice)
        submitted = st.form_submit_button("See my result")

    if not submitted:
        return

    try:
        result = scoring.score(answers, data)
    except ValueError as exc:
        st.error(str(exc))   # clear, field-specific message
        return

    color = TIER_COLOR.get(result.tier, "#5A6472")
    st.markdown(
        f"<div style='border-left:8px solid {color};padding:12px 18px;"
        f"background:#F4F1EA;border-radius:8px'>"
        f"<div style='color:#5A6472'>Overall leakage-risk tier</div>"
        f"<div style='font-size:34px;font-weight:800;color:{color}'>{result.tier}</div>"
        f"<div>{result.overall_risk_pct}% risk score</div></div>",
        unsafe_allow_html=True)

    st.subheader("By area")
    st.table([
        {"Area": s.title, "Risk %": s.risk_pct, "Tier": s.tier}
        for s in result.section_scores
    ])


if __name__ == "__main__":
    main()
