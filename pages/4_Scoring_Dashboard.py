# pages/4_Scoring_Dashboard.py — Centralised KPI scoring and Executive Reporting V2.1

import streamlit as st

from components.navigation import ROLE_PAGES as NAVIGATION_ROLE_PAGES
from components.styling import apply_talentiq_sidebar_style
from components.sidebar import render_sidebar
from components.footer import render_footer
from core.scoring_engine import compute_scorecard
from core.pdf_engine import export_report_to_pdf
from db.repository import (
    get_reviews,
    get_review_by_id,
    get_kpi_inputs,
    save_scores,
    increment_exports,
)


# ---------------- Authentication and existing role permissions ----------------
if "user" not in st.session_state:
    st.switch_page("pages/Login.py")
    st.stop()

user = st.session_state.get("user") or {}
role_raw = str(user.get("role") or "").strip()
role = role_raw.lower()
allowed_paths = [path for _label, path in NAVIGATION_ROLE_PAGES.get(role_raw, [])]
if "pages/4_Scoring_Dashboard.py" not in allowed_paths:
    st.error("Access denied. Your account is not authorised to view the Scoring Dashboard.")
    st.stop()

apply_talentiq_sidebar_style()
render_sidebar()
st.title("📊 Scoring Dashboard")
st.caption("One authoritative scoring engine is used for KPI scores, pillar averages and the Business Health Index.")

reviews = get_reviews()
if not reviews:
    st.warning("No reviews found yet. Start with New Review, then complete the KPI Data Input.")
    render_footer()
    st.stop()

review_map = {f"{review[1]} (#{review[0]})": int(review[0]) for review in reviews}
labels = list(review_map)
active_review = st.session_state.get("active_review")
default_index = next((i for i, label in enumerate(labels) if review_map[label] == active_review), 0)
selected = st.selectbox("Select Review", labels, index=default_index, key="scoring_selected_review")
review_id = review_map[selected]
st.session_state["active_review"] = review_id

review = get_review_by_id(review_id)
company = (review[1] if review and len(review) > 1 else "") or "Company"
industry = (review[2] if review and len(review) > 2 else "") or "Industry"

st.subheader("KPI Scoring and Assessment Coverage")
inputs = get_kpi_inputs(review_id) or {}
scorecard = compute_scorecard(inputs)
kpi_rows = scorecard["kpi_rows"]
pillar_avgs = scorecard["pillar_scores"]
bhi = scorecard["bhi"]

# Prepare a write payload, but do not mutate the saved score records merely
# because the dashboard was opened. The user explicitly confirms persistence.
kpi_scores_map = {
    row["kpi_id"]: row["score"]
    for row in kpi_rows
    if row["status"] == "SCORED" and row["score"] is not None
}

metric_cols = st.columns(3)
with metric_cols[0]:
    st.metric("Business Health Index", "Not available" if bhi is None else f"{bhi:.2f} / 5.00")
with metric_cols[1]:
    st.metric("Weighted pillar coverage", f"{scorecard['weighted_assessment_coverage_pct']:.1f}%")
with metric_cols[2]:
    st.metric("KPI coverage", f"{scorecard['kpi_coverage_pct']:.1f}%")

if scorecard["bhi_status"] == "PROVISIONAL":
    outstanding = list(scorecard["unassessed_pillars"])
    for pillar in scorecard["partially_assessed_pillars"]:
        valid = scorecard["pillar_valid_kpi_counts"].get(pillar, 0)
        expected = scorecard["pillar_expected_kpi_counts"].get(pillar, 0)
        outstanding.append(f"{pillar} (partial: {valid}/{expected} KPIs)")
    missing = ", ".join(outstanding) or "additional weighted assessment coverage"
    st.warning(
        f"Provisional BHI: {scorecard['weighted_assessment_coverage_pct']:.1f}% of configured pillar weight is fully assessed. "
        f"Outstanding pillar(s): {missing}. Partially assessed and unassessed pillars are excluded from the BHI denominator and are not scored as zero."
    )
else:
    st.success("Final BHI: all configured weighted pillars have assessment coverage.")

st.caption(
    "Method: each pillar score is the arithmetic mean of its scored KPIs. "
    "The BHI is the configured-weighted average of fully assessed pillars, normalised by their configured weights. A pillar contributes only when every configured KPI in that pillar has a valid score."
)

st.info(
    "The figures above are recalculated from the current saved KPI inputs. "
    "Saving will update only this review's derived score records and BHI summary; it will not change KPI inputs, financial statements, users or subscriptions."
)
if st.button("💾 Save Recalculated Scores and BHI", key=f"save_scorecard_{review_id}", disabled=not bool(kpi_scores_map)):
    if bhi is not None:
        save_scores(review_id, bhi, pillar_avgs, kpi_scores_map)
    else:
        scored_rows = [row for row in kpi_rows if row["status"] == "SCORED"]
        save_scores(review_id, scored_rows)
    st.success("Recalculated KPI scores and BHI have been saved for this review.")
    st.rerun()

st.markdown("### Pillar Performance")
if pillar_avgs:
    pillar_rows = []
    for pillar in scorecard["pillar_weights"]:
        score = pillar_avgs.get(pillar)
        weight = scorecard["pillar_weights"].get(pillar, 0.0)
        status = scorecard["pillar_status"].get(pillar, "NOT_ASSESSED")
        valid = scorecard["pillar_valid_kpi_counts"].get(pillar, 0)
        expected = scorecard["pillar_expected_kpi_counts"].get(pillar, 0)
        if status == "ASSESSED":
            score_text = f"{score:.2f} / 5.00"
            status_text = "Assessed"
        elif status == "PARTIALLY_ASSESSED":
            score_text = f"Indicative: {score:.2f} / 5.00"
            status_text = f"Partial ({valid}/{expected}); excluded from BHI"
        elif status == "UNCONFIGURED":
            score_text = "Not assessed"
            status_text = "No KPI definitions configured"
        else:
            score_text = "Not assessed"
            status_text = "No valid KPI values"
        pillar_rows.append({
            "Pillar": pillar.title(),
            "Configured weight": f"{weight * 100.0:.1f}%",
            "Score": score_text,
            "Status": status_text,
        })
    st.dataframe(pillar_rows, use_container_width=True, hide_index=True)
else:
    st.info("No valid KPI values are available to calculate pillar averages.")

st.markdown("### Detailed KPI Scorecard")
for row in kpi_rows:
    value = "Not supplied" if row["value"] is None else f"{row['value']:,.2f}{'%' if row['unit'] in ('percent', '%', 'percentage') else ''}"
    score = "Not assessed" if row["score"] is None else f"{row['score']:.1f} / 5.0"
    status = row["status"].replace("_", " ").title()
    st.write(f"**{row['name']}** ({row['kpi_id']}) — {value} | {score} | {row['pillar'].title()} | {status}")
    if row.get("reason") and row["status"] != "SCORED":
        st.caption(row["reason"])

if scorecard["unmapped_inputs"]:
    st.info("KPI inputs without a matching configured definition were not included in scoring: " + ", ".join(scorecard["unmapped_inputs"]))

# ---------------- Executive PDF Export ----------------
st.divider()
st.subheader("📄 Executive Business Diagnostic & Advisory Report")
is_export_role = role in ("admin", "ceo")
if not is_export_role:
    st.warning("Only Admins and CEOs can export official executive reports.")
else:
    try:
        with st.spinner("Preparing the executive diagnostic report..."):
            pdf_bytes = export_report_to_pdf(review_id=review_id, brand_mode="Chumcred")
    except Exception as exc:
        st.error("The executive report could not be generated.")
        st.exception(exc)
        st.stop()

    try:
        user_id = user.get("id")
    except Exception:
        user_id = None
    increment_exports(user_id=user_id, review_id=review_id, export_type="board_report_pdf")

    st.caption(
        "The report uses the same normalised weighted BHI methodology as this dashboard and distinguishes "
        "assessed performance, missing information, financial validation warnings and management recommendations."
    )
    st.download_button(
        "⬇️ Download Executive Business Diagnostic Report (PDF)",
        data=pdf_bytes,
        file_name=f"{company}_Executive_Diagnostic_Report.pdf".replace(" ", "_"),
        mime="application/pdf",
    )

render_footer()
