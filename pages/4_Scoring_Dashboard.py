# StratIQ V2.2.5 — KPI performance intelligence (presentation upgrade)

import streamlit as st
from uuid import uuid4
from core.commercial_controls import check_export, record_export, assert_review, validate_prepared, AccessDenied

from components.navigation import ROLE_PAGES as NAVIGATION_ROLE_PAGES
from components.styling import apply_talentiq_sidebar_style
from components.sidebar import render_sidebar
from components.footer import render_footer
from components.advisory_workspace import permitted_reviews
from core.scoring_engine import compute_scorecard
from core.pdf_engine import export_report_to_pdf
from db.repository import (
    get_reviews,
    get_review_by_id,
    get_kpi_inputs,
    save_scores,
)


# Presentation bands match the existing executive PDF KPI interpretation.
_BANDS = ["Critical weakness", "Weak", "Moderate", "Strong", "Very strong", "Not assessed"]
_COLORS = ["#A93838", "#B7791F", "#D9B65A", "#287E79", "#087F79", "#CBD5E1"]


def _performance_band(score):
    if score is None:
        return "Not assessed"
    if score < 2:
        return "Critical weakness"
    if score < 3:
        return "Weak"
    if score < 4:
        return "Moderate"
    if score < 4.5:
        return "Strong"
    return "Very strong"


def _value_text(row):
    if row["value"] is None:
        return "Not supplied"
    suffix = "%" if row["unit"] in ("percent", "%", "percentage") else ""
    return f"{row['value']:,.2f}{suffix}"


def _pillar_chart(rows):
    # No bar is drawn for a missing score. Partial averages are labelled.
    available = [r for r in rows if r["Numeric score"] is not None]
    if not available:
        st.caption("No valid pillar scores are available for the chart.")
        return
    st.vega_lite_chart(spec={
        "data": {"values": available},
        "height": max(140, min(420, 42 * len(available))),
        "mark": {"type": "bar", "cornerRadiusEnd": 4},
        "encoding": {
            "y": {"field": "Pillar", "type": "nominal", "sort": [r["Pillar"] for r in rows], "title": None, "axis": {"labelLimit": 220}},
            "x": {"field": "Numeric score", "type": "quantitative", "scale": {"domain": [0, 5]}, "title": "Score out of 5"},
            "color": {"field": "Band", "type": "nominal", "scale": {"domain": _BANDS, "range": _COLORS}, "legend": None},
            "opacity": {"condition": {"test": "datum.Status === 'Assessed'", "value": 1}, "value": 0.45},
            "tooltip": [{"field": "Pillar", "type": "nominal"}, {"field": "Numeric score", "type": "quantitative", "format": ".2f"}, {"field": "Configured weight", "type": "nominal"}, {"field": "Status", "type": "nominal"}, {"field": "Band", "type": "nominal"}],
        },
    }, use_container_width=True)
    st.caption("Partial pillar averages (if present) are faded and excluded from the BHI. Unassessed pillars have no bar; see the coverage table.")


def _kpi_heatmap(rows):
    if not rows:
        st.info("No configured KPIs are available.")
        return
    cells = []
    for r in rows:
        score = r["score"] if r["status"] == "SCORED" else None
        cells.append({"KPI": f"{r['name']} ({r['kpi_id']})", "Pillar": r["pillar"].title(),
                      "Assessment": "Score band", "Band": _performance_band(score),
                      "Score label": "Not assessed" if score is None else f"{score:.1f} / 5",
                      "Recorded value": _value_text(r), "Status": r["status"].replace("_", " ").title()})
    st.vega_lite_chart(spec={
        "data": {"values": cells}, "height": max(150, 38 * len(cells)),
        "encoding": {
            "y": {"field": "KPI", "type": "nominal", "sort": [r["KPI"] for r in cells], "title": None, "axis": {"labelLimit": 260}},
            "x": {"field": "Assessment", "type": "nominal", "title": None, "axis": None},
            "tooltip": [{"field": k, "type": "nominal"} for k in ("KPI", "Pillar", "Recorded value", "Score label", "Band", "Status")],
        },
        "layer": [
            {"mark": {"type": "rect", "cornerRadius": 5, "stroke": "white", "strokeWidth": 3},
             "encoding": {"color": {"field": "Band", "type": "nominal", "scale": {"domain": _BANDS, "range": _COLORS}, "legend": None}}},
            {"mark": {"type": "text", "fontSize": 13, "fontWeight": "bold"},
             "encoding": {"text": {"field": "Score label", "type": "nominal"}, "color": {"condition": {"test": "datum.Band === 'Moderate' || datum.Band === 'Weak' || datum.Band === 'Not assessed'", "value": "#10263D"}, "value": "#FFFFFF"}}},
        ],
    }, use_container_width=True)
    st.caption("Score bands: Critical weakness <2; Weak 2–<3; Moderate 3–<4; Strong 4–<4.5; Very strong ≥4.5. Grey means not assessed. These are performance signals, not probability or loss estimates.")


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
st.title("KPI Performance Intelligence")
st.caption("STRATIQ / PERFORMANCE INTELLIGENCE / Executive scorecard")
st.caption("One authoritative scoring engine is used for KPI scores, pillar averages and the Business Health Index.")

reviews = permitted_reviews(get_reviews() or [], user)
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
assert_review(user["id"], review_id)
st.session_state["active_review"] = review_id

review = get_review_by_id(review_id)
company = (review[1] if review and len(review) > 1 else "") or "Company"
industry = (review[2] if review and len(review) > 2 else "") or "Industry"

st.text(f"{company} | {industry} | Review #{review_id}")
st.subheader("KPI scoring and assessment coverage")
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

metric_cols = st.columns(4)
with metric_cols[0]:
    st.metric("Business Health Index", "Not available" if bhi is None else f"{bhi:.2f} / 5.00")
with metric_cols[1]:
    st.metric("Weighted pillar coverage", f"{scorecard['weighted_assessment_coverage_pct']:.1f}%")
with metric_cols[2]:
    st.metric("KPI coverage", f"{scorecard['kpi_coverage_pct']:.1f}%")

with metric_cols[3]:
    st.metric("Low-scoring KPIs (≤2)", sum(1 for row in kpi_rows if row["status"] == "SCORED" and row["score"] is not None and row["score"] <= 2))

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
    assert_review(user["id"], review_id)
    if bhi is not None:
        save_scores(review_id, bhi, pillar_avgs, kpi_scores_map)
    else:
        scored_rows = [row for row in kpi_rows if row["status"] == "SCORED"]
        save_scores(review_id, scored_rows)
    st.success("Recalculated KPI scores and BHI have been saved for this review.")
    st.rerun()

st.subheader("Pillar performance and coverage")
pillar_rows = []
for pillar, weight in scorecard["pillar_weights"].items():
    score = pillar_avgs.get(pillar)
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
    pillar_rows.append({"Pillar": pillar.title(), "Configured weight": f"{weight * 100:.1f}%",
                        "Score": score_text, "Status": status_text, "KPIs": f"{valid}/{expected}",
                        "Numeric score": score if status in ("ASSESSED", "PARTIALLY_ASSESSED") else None,
                        "Band": _performance_band(score if status in ("ASSESSED", "PARTIALLY_ASSESSED") else None)})
with st.container(border=True):
    _pillar_chart(pillar_rows)
    st.dataframe([{k: v for k, v in r.items() if k not in ("Numeric score", "Band")} for r in pillar_rows], use_container_width=True, hide_index=True)

st.subheader("KPI performance heatmap")
with st.container(border=True):
    _kpi_heatmap(kpi_rows)

st.subheader("Management attention")
weak = sorted([r for r in kpi_rows if r["status"] == "SCORED" and r["score"] is not None and r["score"] <= 2], key=lambda r: r["score"])
if weak:
    for row in weak:
        with st.container(border=True):
            st.write(f"**{row['name']} — {_performance_band(row['score'])}**")
            st.text(f"{row['pillar'].title()} | Recorded value: {_value_text(row)} | Score: {row['score']:.1f}/5")
            st.caption("Validate the KPI and investigate its drivers before assigning corrective actions and an accountable owner.")
else:
    st.info("No scored KPI is at or below 2. Unassessed KPIs are not evidence of strong performance.")

st.subheader("Detailed KPI scorecard")
if kpi_rows:
    st.dataframe([{
        "KPI": r["name"], "KPI ID": r["kpi_id"], "Pillar": r["pillar"].title(),
        "Recorded value": _value_text(r), "Score": "Not assessed" if r["score"] is None else f"{r['score']:.1f} / 5.0",
        "Assessment": _performance_band(r["score"]), "Status": r["status"].replace("_", " ").title(),
        "Scoring direction": str(r["direction"]).replace("_", " ").title(),
    } for r in kpi_rows], use_container_width=True, hide_index=True)
for row in kpi_rows:
    if row.get("reason") and row["status"] != "SCORED":
        st.caption(f"{row['name']}: {row['reason']}")

if scorecard["unmapped_inputs"]:
    st.info("KPI inputs without a matching configured definition were not included in scoring: " + ", ".join(scorecard["unmapped_inputs"]))

# ---------------- Executive PDF Export ----------------
st.divider()
st.subheader("Executive Business Diagnostic & Advisory Report")
if role not in ("admin", "ceo", "analyst"):
    st.warning("Your account is not authorised to export executive reports.")
else:
    # Scope prepared report bytes to the authenticated account and selected review.
    user_id = user.get("id")
    snapshot_key = "stratiq_prepared_pdf_v228"
    if not user_id:
        st.error("A valid authenticated account is required to prepare a report.")
    else:
        identity = (int(user_id), role, review_id)
        snapshot = st.session_state.get(snapshot_key)
        if not isinstance(snapshot, dict) or snapshot.get("identity") != identity:
            st.session_state.pop(snapshot_key, None)
            snapshot = None
        st.caption("Prepare a fresh report from current saved inputs. One successful preparation records one export usage for subscribed customer accounts; administrator preparations are logged without a quota; downloading the prepared copy again does not count another export.")
        try:
            entitlement = check_export(user_id, review_id)
        except AccessDenied as exc:
            entitlement = None
            st.warning(str(exc))
        if st.button("Prepare executive PDF", key="prepare_executive_pdf_v228", type="primary", disabled=entitlement is None):
            st.session_state.pop(snapshot_key, None)
            snapshot = None
            try:
                with st.spinner("Preparing the executive diagnostic report..."):
                    pdf_bytes = export_report_to_pdf(review_id=review_id, brand_mode="Chumcred")
                    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
                        raise ValueError("Invalid PDF output")
                    record_export(user_id, review_id, uuid4(), entitlement)
                snapshot = {"identity": identity, "pdf": pdf_bytes, "entitlement": entitlement}
                st.session_state[snapshot_key] = snapshot
                st.success("Executive PDF prepared and export usage recorded.")
            except AccessDenied as exc:
                st.error(str(exc))
            except Exception:
                st.error("The executive report could not be prepared or its usage could not be recorded. Please try again.")
        if snapshot:
            try:
                validate_prepared(user_id, review_id, snapshot.get("entitlement"))
            except AccessDenied as exc:
                st.session_state.pop(snapshot_key, None)
                st.warning(str(exc))
                st.stop()
            st.caption("Prepared snapshot. If saved inputs or commentary change, prepare a new report before using this copy.")
            st.download_button("Download prepared executive PDF", data=snapshot["pdf"],
                file_name=f"{company}_Review_{review_id}_Executive_Diagnostic_Report.pdf".replace(" ", "_"), mime="application/pdf",
                key="download_executive_pdf_v228")

render_footer()
