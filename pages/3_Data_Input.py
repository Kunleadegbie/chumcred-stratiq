import math
from core.commercial_controls import assert_review, AccessDenied
from core.kpi_import import preview_import, save_import, KPIImportError, KPI_LABELS
from pathlib import Path
from hashlib import sha256
import streamlit as st

from components.navigation import ROLE_PAGES as NAVIGATION_ROLE_PAGES
from db.repository import get_reviews, get_kpi_inputs, save_kpi_value
from core.kpi_registry import load_kpis
from components.styling import apply_talentiq_sidebar_style
from components.sidebar import render_sidebar
from components.footer import render_footer
from components.advisory_workspace import permitted_reviews


# ---------------- Authentication and existing role permissions ----------------
if "user" not in st.session_state:
    st.switch_page("pages/Login.py")
    st.stop()

user = st.session_state.get("user") or {}
role = str(user.get("role") or "").strip()
allowed_paths = [path for _label, path in NAVIGATION_ROLE_PAGES.get(role, [])]
if "pages/3_Data_Input.py" not in allowed_paths:
    st.error("Access denied. Your account is not authorised to edit KPI data.")
    st.stop()

apply_talentiq_sidebar_style()
render_sidebar()
st.title("KPI Assessment Workspace")
st.caption("STRATIQ / PERFORMANCE INTELLIGENCE / Recorded evidence")
st.caption("Blank values are treated as missing, not as zero. Existing values are not overwritten by blank submissions.")

if st.session_state.pop("_kpi_flash_saved", False):
    st.success("KPI data saved.")

if st.session_state.pop("_kpi_import_flash", False):
    st.success("All five calculated KPI values were saved and populated below.")

reviews = permitted_reviews(get_reviews() or [], user)
if not reviews:
    st.warning("Create a review first.")
    render_footer()
    st.stop()

review_labels = [f"{review[1]} (#{review[0]})" for review in reviews]
review_map = {label: review[0] for label, review in zip(review_labels, reviews)}

if "selected_review_label" not in st.session_state:
    active_review = st.session_state.get("active_review")
    selected_label = next((label for label, rid in review_map.items() if rid == active_review), None)
    st.session_state["selected_review_label"] = selected_label or review_labels[0]

if st.session_state.get("selected_review_label") not in review_map:
    st.session_state["selected_review_label"] = review_labels[0]

selected = st.selectbox(
    "Select Review",
    review_labels,
    key="selected_review_label",
)
review_id = int(review_map[selected])
assert_review(user["id"], review_id)
st.session_state["active_review"] = review_id

kpis = load_kpis()
existing = get_kpi_inputs(review_id) or {}

a, b = st.columns(2)
a.metric("Configured KPIs", len(kpis))
b.metric("Recorded inputs", sum(existing.get(k) is not None for k in kpis))
st.subheader("Automatic KPI Calculation from Excel")
st.caption("No ratio calculations required. Enter ordinary business figures for one completed 12-month period; StratIQ calculates all five percentages. Existing values change only after confirmation.")
with st.expander("Download and upload KPI source data", expanded=True):
    template = Path(__file__).resolve().parents[1] / "assets" / "kpi_input_template.xlsx"
    st.download_button("Download KPI Excel Template", data=template.read_bytes(),
        file_name="StratIQ_KPI_Input_Template.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"kpi_template_{review_id}")
    st.caption("Complete the blue cells only. All nine source figures are required for automatic import; use manual entry for individual KPIs when data is unavailable. Enter genuine zero counts explicitly.")
    upload_epoch_key = f"kpi_upload_epoch_{user['id']}_{review_id}"
    upload_epoch = st.session_state.get(upload_epoch_key, 0)
    uploaded = st.file_uploader("Upload completed KPI Excel template (.xlsx)", type=["xlsx"],
        key=f"kpi_upload_{user['id']}_{review_id}_{upload_epoch}")
    preview_key = f"_kpi_import_preview_{user['id']}_{review_id}"
    if uploaded is None:
        st.session_state.pop(preview_key, None)
    if uploaded is not None:
        try:
            if uploaded.size > 2 * 1024 * 1024:
                raise KPIImportError("Maximum workbook size is 2 MB.")
            blob = uploaded.getvalue()
            preview = st.session_state.get(preview_key)
            if not preview or preview.get("source_sha256") != sha256(blob).hexdigest():
                preview = preview_import(user["id"], review_id, blob)
                st.session_state[preview_key] = preview
        except (KPIImportError, AccessDenied) as exc:
            st.error(str(exc))
        else:
            st.caption(f"Reporting year end: {preview['period_end']} | {preview['currency']} / {preview['scale']}")
            if preview["financial_match"]:
                st.info("Comparable saved Financial Analyzer ratios agree. Confirm that both sources describe the same reporting period and business scope.")
            else:
                st.caption("A later Financial Analyzer save may update Revenue Growth and Profit Margin from the financial statements.")
            st.dataframe([{"KPI": KPI_LABELS[k], "Saved value (%)": preview["existing"].get(k),
                "Calculated value (%)": v} for k,v in preview["values"].items()],
                hide_index=True, use_container_width=True)
            confirmation = st.checkbox("I confirm the reporting period, source figures and replacement of these five KPI values for the selected review.",
                key=f"kpi_confirm_{user['id']}_{review_id}_{preview['source_sha256']}_{upload_epoch}")
            if st.button("Apply and save calculated KPIs", type="primary", disabled=not confirmation,
                         key=f"kpi_apply_{user['id']}_{review_id}_{upload_epoch}"):
                try:
                    applied = save_import(user["id"], review_id, blob, preview)
                except (KPIImportError, AccessDenied) as exc:
                    st.session_state.pop(preview_key, None)
                    st.session_state[upload_epoch_key] = upload_epoch + 1
                    st.error(str(exc) + " Re-upload the file to refresh the preview.")
                else:
                    st.session_state.pop(preview_key, None)
                    for k in applied:
                        st.session_state.pop(f"kpi_{review_id}_{k}", None)
                    st.session_state[upload_epoch_key] = upload_epoch + 1
                    st.session_state["_kpi_import_flash"] = True
                    st.rerun()

st.divider()
st.subheader("Enter KPI Values Manually")
st.caption("The existing fields remain editable. Saved Excel-derived percentages appear here after import.")

with st.form(f"kpi_form_{review_id}", clear_on_submit=False):
    inputs = {}
    previous_pillar = None
    for kpi_id, config in sorted(kpis.items(), key=lambda item: str(item[1].get("pillar", "Other"))):
        pillar = str(config.get("pillar", "Other"))
        if pillar != previous_pillar:
            st.markdown(f"**{pillar.title()}**")
            previous_pillar = pillar
        label = f"{config.get('name', kpi_id)} ({kpi_id})"
        raw_default = existing.get(kpi_id)
        try:
            default = float(raw_default) if raw_default is not None else None
            if default is not None and not math.isfinite(default):
                default = None
        except (TypeError, ValueError):
            default = None

        minimum = config.get("min_value")
        maximum = config.get("max_value")
        widget_key = f"kpi_{review_id}_{kpi_id}"
        inputs[kpi_id] = st.number_input(
            label,
            min_value=float(minimum) if minimum is not None else None,
            max_value=float(maximum) if maximum is not None else None,
            value=default,
            step=0.01,
            format="%.2f",
            placeholder="Not supplied — enter a value",
            key=widget_key,
        )

    submitted = st.form_submit_button("Save supplied KPI values", type="primary")

if submitted:
    saved_count = 0
    skipped_count = 0
    for kpi_id, value in inputs.items():
        if value is None:
            skipped_count += 1
            continue
        save_kpi_value(review_id, kpi_id, float(value))
        saved_count += 1

    st.session_state["_kpi_flash_saved"] = True
    if skipped_count:
        st.info(f"Saved {saved_count} supplied KPI value(s). {skipped_count} blank field(s) were left unchanged and were not converted to zero.")
    st.rerun()

render_footer()
