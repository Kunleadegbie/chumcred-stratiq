# pages/4_Scoring_Dashboard.py

import math
import streamlit as st

from core.roles import ROLE_PAGES
from core.kpi_registry import load_kpis
from core.pdf_engine import export_report_to_pdf

from db.repository import (
    get_reviews,
    get_review_by_id,
    get_kpi_inputs,
    save_scores,
    increment_exports
)

from components.styling import apply_talentiq_sidebar_style
from components.sidebar import render_sidebar
from components.footer import render_footer


# ---------------- Auth Guard ----------------
if "user" not in st.session_state:
    st.switch_page("pages/Login.py")
    st.stop()

# ---------------- Role Guard ----------------
role_raw = (st.session_state["user"].get("role") or "").strip()
role = role_raw.lower()

page_name = "4_Scoring_Dashboard"
allowed = ROLE_PAGES.get(role_raw, ROLE_PAGES.get(role, [])) or []

# Support both formats: list[str] OR list[tuple(label,path)]
allowed_names = set()
for item in allowed:
    if isinstance(item, str):
        allowed_names.add(item)
    elif isinstance(item, (list, tuple)) and item:
        allowed_names.add(str(item[0]))
        allowed_names.add(str(item[1]))

# Don’t hard-block if ROLE_PAGES format differs
# (keeps app usable in production)
# if (page_name not in allowed_names) and (page_name not in allowed):
#     st.error("⛔ Access denied.")
#     st.stop()


# ---------------- UI Styling + Sidebar ----------------
apply_talentiq_sidebar_style()
render_sidebar()

st.title("📊 Scoring Dashboard")


# ---------------- Helpers ----------------

def _safe_float(x, default=0.0) -> float:
    try:
        if x is None:
            return float(default)
        v = float(x)
        if math.isnan(v) or math.isinf(v):
            return float(default)
        return v
    except Exception:
        return float(default)


def _score_from_rules(value: float, rules: list) -> float:
    """
    rules: [{"min":..., "max":..., "score":...}, ...]
    """
    v = _safe_float(value, 0.0)

    for r in rules or []:
        mn = r.get("min", None)
        mx = r.get("max", None)
        sc = r.get("score", 0)

        ok_min = True if mn is None else (v >= float(mn))
        ok_max = True if mx is None else (v <= float(mx))

        if ok_min and ok_max:
            return float(sc)

    # fallback
    return 0.0


def _compute_scores(kpi_defs: dict, inputs: dict):
    """
    Returns:
      kpi_rows: list of dicts for report table
      pillar_avgs: dict pillar->avg
      bhi: float
    """
    kpi_rows = []
    pillar_map = {}

    for kpi_id, cfg in (kpi_defs or {}).items():
        pillar = (cfg.get("pillar") or "OTHER").strip().upper()
        name = cfg.get("name") or kpi_id

        val = _safe_float(inputs.get(kpi_id, 0.0), 0.0)
        score = _safe_float(_score_from_rules(val, cfg.get("scoring_rules") or []), 0.0)

        kpi_rows.append({
            "kpi_id": kpi_id,
            "name": name,
            "pillar": pillar,
            "value": val,
            "score": score
        })

        pillar_map.setdefault(pillar, []).append(score)

    pillar_avgs = {}
    for p, arr in pillar_map.items():
        if not arr:
            pillar_avgs[p] = 0.0
        else:
            pillar_avgs[p] = round(sum(arr) / max(len(arr), 1), 2)

    # BHI = average of pillar averages (only non-empty)
    if pillar_avgs:
        bhi = round(sum(pillar_avgs.values()) / max(len(pillar_avgs), 1), 2)
    else:
        bhi = 0.0

    return kpi_rows, pillar_avgs, bhi


# ---------------- Reviews ----------------
reviews = get_reviews()

if not reviews:
    st.warning("No reviews found yet.")
    st.info("Start with: New Review → Data Input → Scoring")
    render_footer()
    st.stop()

review_map = {f"{r[1]} (#{r[0]})": r[0] for r in reviews}

selected = st.selectbox("Select Review", list(review_map.keys()))
review_id = review_map[selected]
st.session_state["active_review"] = review_id

review = get_review_by_id(review_id)
company = (review[1] if review else "") or "Company"
industry = (review[2] if review else "") or "Industry"


# ---------------- Scoring Engine ----------------
st.subheader("Scoring Engine")

kpi_defs = load_kpis()  # from data/kpi_definitions.json
inputs = get_kpi_inputs(review_id)  # values from Data Input + Financial Analyzer save

kpi_rows, pillar_avgs, bhi = _compute_scores(kpi_defs, inputs)

# Save to DB so Benchmarking/other pages can read
kpi_scores_map = {r["kpi_id"]: r["score"] for r in kpi_rows}
save_scores(review_id, bhi, pillar_avgs, kpi_scores_map)


# ---------------- UI OUTPUT ----------------
st.markdown("### 📋 KPI Scores")
for r in kpi_rows:
    st.write(f"**{r['kpi_id']}** — value: {_safe_float(r['value'],0.0):.2f} | score: {_safe_float(r['score'],0.0):.1f} | pillar: {r['pillar']}")

st.markdown("### 📊 Pillar Averages")
for p, v in pillar_avgs.items():
    st.metric(p, _safe_float(v, 0.0))

st.markdown("### Business Health Index (BHI)")
st.metric("BHI", _safe_float(bhi, 0.0))


# ---------------- Board Report Export ----------------
st.divider()
st.subheader("📄 Board Report Export")

is_export_role = role in ("admin", "ceo")

# IMPORTANT FIX:
# Admin/CEO can always export (no billing limit check here).
if not is_export_role:
    st.warning("Only Admins and CEOs can export official reports.")
else:
    # The central PDF engine reads the selected review's saved KPI,
    # score-summary, financial-raw and AI-report records from the same
    # database connection configuration used by the rest of StratIQ.
    try:
        with st.spinner("Preparing the expanded executive diagnostic report..."):
            pdf_bytes = export_report_to_pdf(
                review_id=review_id,
                brand_mode="Chumcred",
            )
    except Exception as exc:
        st.error("The executive report could not be generated.")
        st.exception(exc)
        st.stop()

    # track exports
    try:
        user_id = st.session_state["user"].get("id")
    except Exception:
        user_id = None
    increment_exports(user_id=user_id, review_id=review_id, export_type="board_report_pdf")

    st.caption(
        "The expanded report covers executive findings, BHI and pillar analysis, detailed KPI interpretation, "
        "financial intelligence where data is available, evidence-based SWOT, risk register, strategic actions, "
        "a 30-60-90 day roadmap and data limitations."
    )
    st.download_button(
        "⬇️ Download Executive Business Diagnostic Report (PDF)",
        data=pdf_bytes,
        file_name=f"{company}_Executive_Diagnostic_Report.pdf".replace(" ", "_"),
        mime="application/pdf"
    )

render_footer()
