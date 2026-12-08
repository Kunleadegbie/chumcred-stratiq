# pages/11_Financial_Analyzer.py — Financial Analyzer V2.2.6

from __future__ import annotations

import hashlib
import math
import os

import streamlit as st
from core.commercial_controls import check_advisor, assert_review

from core.excel_parser import parse_financial_excel
from core.financial_engine import analyze_financials, derive_financial_kpis
from core.finance_advisor import generate_finance_insights
from core.finance_alerts import generate_finance_alerts
from db.repository import (
    get_kpi_inputs,
    load_financial_raw,
    save_ai_report,
    save_financial_kpis,
    save_financial_raw,
    save_kpi_value,
)
from components.navigation import ROLE_PAGES as NAVIGATION_ROLE_PAGES
from components.sidebar import render_sidebar
from components.styling import apply_talentiq_sidebar_style
from components.advisory_workspace import render_findings, session_narrative, permitted_reviews
from db.repository import get_reviews


st.set_page_config(page_title="Financial Analyzer", layout="wide")

# Authentication and the existing sidebar permissions remain authoritative.
if "user" not in st.session_state:
    st.switch_page("pages/Login.py")
    st.stop()

user = st.session_state.get("user") or {}
role = str(user.get("role") or "").strip()
allowed_paths = [path for _label, path in NAVIGATION_ROLE_PAGES.get(role, [])]
if "pages/11_Financial_Analyzer.py" not in allowed_paths:
    st.error("Access denied. Your account is not authorised to use the Financial Analyzer.")
    st.stop()

if "active_review" not in st.session_state:
    st.warning("Create or select a review before using the Financial Analyzer.")
    st.switch_page("pages/2_New_Review.py")
    st.stop()

review_id = int(st.session_state["active_review"])
assert_review(user["id"], review_id)

# Match the executive workspace's owner-scoped access for non-admin accounts.
if role != "Admin":
    try:
        accessible_ids = {int(r[0]) for r in permitted_reviews(get_reviews() or [], user)}
    except Exception:
        st.error("Review access could not be verified.")
        st.stop()
    if review_id not in accessible_ids:
        st.error("This review is not assigned to your account.")
        st.stop()

# Reload review-specific data whenever the active review changes. Widget keys
# are also review-specific so one company's values cannot bleed into another.
if st.session_state.get("_fin_excel_review_id") != review_id:
    saved = load_financial_raw(review_id) or {}
    st.session_state["fin_excel"] = saved if isinstance(saved, dict) else {}
    st.session_state["_fin_excel_review_id"] = review_id
    st.session_state["finance_results"] = None
    st.session_state["finance_data"] = None
    st.session_state["finance_insights"] = []
    st.session_state["finance_alerts"] = []
    st.session_state["finance_ai_status"] = "not_run"

financial_raw = st.session_state.get("fin_excel") or {}
saved_kpis = get_kpi_inputs(review_id) or {}

apply_talentiq_sidebar_style()
render_sidebar()
st.title("Financial Intelligence Workspace")
st.caption("STRATIQ / PERFORMANCE INTELLIGENCE / Financial Analyzer")
st.caption(f"Active assessment: Review #{review_id}")
st.page_link("pages/1_Home.py", label="Change active company review on Home")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_PATH = os.path.join(BASE_DIR, "data", "templates", "financial_template.xlsx")


def _as_number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _raw_value(key, index=None):
    value = financial_raw.get(key)
    if index is not None:
        if not isinstance(value, (list, tuple)) or len(value) <= index:
            return None
        value = value[index]
    return _as_number(value)


def _manual_default(kpi_id, raw_key):
    # Existing KPI Input records take precedence over legacy financial_raw
    # placeholders. A legacy zero without a corresponding KPI record is
    # treated as ambiguous because older versions wrote default zeroes.
    if kpi_id in saved_kpis and saved_kpis.get(kpi_id) is not None:
        return _as_number(saved_kpis.get(kpi_id))
    legacy = _raw_value(raw_key)
    if legacy not in (None, 0.0):
        return legacy
    return None


def _seed_series_widgets(series_key, values):
    values = list(values or [])
    for index, suffix in enumerate(("y2", "y1", "current")):
        key = f"fin_{review_id}_{series_key}_{suffix}"
        if index < len(values):
            st.session_state[key] = _as_number(values[index])


def _merge_financial_inputs(existing, entered):
    """Update only supplied statement values; blanks never erase stored data."""
    merged = dict(existing or {})
    for series_key in ("rev", "ebitda", "profit"):
        raw_previous = merged.get(series_key)
        previous = list(raw_previous) if isinstance(raw_previous, (list, tuple)) else []
        previous = (previous + [None, None, None])[:3]
        current = entered.get(series_key) or [None, None, None]
        for index, value in enumerate((list(current) + [None, None, None])[:3]):
            if value is not None:
                previous[index] = value
        merged[series_key] = previous

    for key in (
        "assets", "equity", "current_assets", "current_liabilities",
        "debt", "ocf", "capex",
    ):
        if entered.get(key) is not None:
            merged[key] = entered[key]
    for key in ("currency_code", "amount_scale"):
        if entered.get(key):
            merged[key] = str(entered[key])

    # Preserve the saved KPI Input values; financial analysis does not update
    # customer, operations or people KPIs.
    for kpi_id, raw_key in (
        ("CUST_CHURN", "cust_churn"),
        ("OPS_COST_RATIO", "ops_cost_ratio"),
        ("PEOPLE_ATTRITION", "people_attrition"),
    ):
        value = _as_number(saved_kpis.get(kpi_id)) if kpi_id in saved_kpis else None
        if value is None:
            value = _as_number(merged.get(raw_key))
            if value == 0.0:
                value = None
        merged[raw_key] = value

    merged["schema_version"] = 2
    return merged


# Presentation-only chart helpers. All financial ratios come from the engine.
_PERIODS = ["Y-2", "Y-1", "Current year"]
_PALETTE = ["#087F79", "#345B88", "#B7791F", "#64748B", "#7848A8"]


def _trend_rows(series):
    rows = []
    for name, values in series.items():
        if not isinstance(values, (list, tuple)):
            continue
        for i, v in enumerate(values[:3]):
            rows.append({"Period": _PERIODS[i], "Measure": name, "Value": _as_number(v)})
    return rows


def _trend_chart(series, unit, fmt=",.2f"):
    rows = _trend_rows(series)
    if not any(r["Value"] is not None for r in rows):
        st.caption("Not available — no values supplied for this chart.")
        return
    names = list(series)
    # Nulls are retained. Lines are drawn only for fully supplied series;
    # partial series are shown as individual points, not fabricated trends.
    complete = [name for name in names if len([r for r in rows if r["Measure"] == name and r["Value"] is not None]) == 3]
    encoding = {
        "x": {"field": "Period", "type": "ordinal", "sort": _PERIODS, "title": None, "axis": {"labelAngle": 0}},
        "y": {"field": "Value", "type": "quantitative", "title": unit, "scale": {"zero": True}, "axis": {"format": fmt}},
        "color": {"field": "Measure", "type": "nominal", "scale": {"domain": names, "range": _PALETTE[:len(names)]}, "legend": {"title": None, "orient": "bottom"}},
        "tooltip": [{"field": "Period", "type": "ordinal"}, {"field": "Measure", "type": "nominal"}, {"field": "Value", "type": "quantitative", "format": fmt, "title": unit}],
    }
    layers = []
    if complete:
        layers.append({"transform": [{"filter": {"field": "Measure", "oneOf": complete}}], "mark": {"type": "line", "strokeWidth": 3}})
    layers.append({"mark": {"type": "point", "filled": True, "size": 85}})
    st.vega_lite_chart(spec={"data": {"values": rows}, "height": 245, "encoding": encoding, "layer": layers}, use_container_width=True)
    if len(complete) < len(names):
        st.caption("Incomplete series are shown as points only. Missing periods are not replaced with zero.")


def _comparison_chart(values, unit, fmt=",.2f"):
    rows = [{"Measure": k, "Value": _as_number(v)} for k, v in values.items()]
    available = [r for r in rows if r["Value"] is not None]
    if not available:
        st.caption("Not available — no values supplied for this chart.")
        return
    names = list(values)
    st.vega_lite_chart(spec={
        "data": {"values": available}, "height": 220,
        "mark": {"type": "bar", "cornerRadiusEnd": 4},
        "encoding": {
            "y": {"field": "Measure", "type": "nominal", "sort": names, "title": None, "axis": {"labelLimit": 180}},
            "x": {"field": "Value", "type": "quantitative", "title": unit, "scale": {"zero": True}, "axis": {"format": fmt}},
            "color": {"field": "Measure", "type": "nominal", "scale": {"domain": names, "range": _PALETTE[:len(names)]}, "legend": None},
            "tooltip": [{"field": "Measure", "type": "nominal"}, {"field": "Value", "type": "quantitative", "format": fmt, "title": unit}],
        },
    }, use_container_width=True)
    missing = [r["Measure"] for r in rows if r["Value"] is None]
    if missing:
        st.caption("Not supplied: " + ", ".join(missing))


def _reporting_unit(payload):
    currency = payload.get("currency_code") or "Not specified"
    scale = payload.get("amount_scale") or "Not specified"
    if "Not specified" in (currency, scale):
        return "Source units (basis incomplete)"
    return f"{currency} ({scale})"


# Excel template download.
st.subheader("📥 Financial Statement Template")
if os.path.exists(TEMPLATE_PATH):
    with open(TEMPLATE_PATH, "rb") as template_file:
        st.download_button(
            "Download Financial Template",
            template_file,
            file_name="financial_template.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
else:
    st.warning("Financial template is unavailable. Contact the administrator.")

# Excel upload. Manual KPIs are sourced from the saved assessment, never reset
# to zero by an Excel import.
st.subheader("Upload Completed Template")
st.caption("Uploading saves the imported statement values. To save subsequent edits and refresh indicators, use Save & Analyze Financials below.")
uploaded = st.file_uploader("Upload Excel File", type=["xlsx"], key=f"financial_upload_{review_id}")
# Process each selected workbook once, rather than reimporting it on every
# widget interaction. Clearing the uploader permits an intentional reimport.
upload_marker = f"_financial_upload_digest_{review_id}"
upload_digest = hashlib.sha256(uploaded.getvalue()).hexdigest() if uploaded is not None else None
if uploaded is None:
    st.session_state.pop(upload_marker, None)
if uploaded is not None and st.session_state.get(upload_marker) != upload_digest:
    try:
        parsed = parse_financial_excel(uploaded)
        rev = parsed["Income_Statement"]
        bs = parsed["Balance_Sheet"]
        cf = parsed["Cash_Flow"]
        uploaded_data = {
            "rev": [rev["Revenue"][0], rev["Revenue"][1], rev["Revenue"][2]],
            "ebitda": [rev["EBITDA"][0], rev["EBITDA"][1], rev["EBITDA"][2]],
            "profit": [rev["Net Profit"][0], rev["Net Profit"][1], rev["Net Profit"][2]],
            "assets": bs["Total Assets"][0],
            "equity": bs["Equity"][0],
            "current_assets": bs["Current Assets"][0],
            "current_liabilities": bs["Current Liabilities"][0],
            "debt": bs["Total Debt"][0],
            "ocf": cf["Operating Cash Flow"][0],
            "capex": cf["CAPEX"][0],
        }
        merged = _merge_financial_inputs(financial_raw, uploaded_data)
        save_financial_raw(review_id, merged)
        st.session_state["fin_excel"] = merged
        _seed_series_widgets("rev", merged.get("rev"))
        _seed_series_widgets("ebitda", merged.get("ebitda"))
        _seed_series_widgets("profit", merged.get("profit"))
        for key in ("assets", "equity", "current_assets", "current_liabilities", "debt", "ocf", "capex"):
            st.session_state[f"fin_{review_id}_{key}"] = _as_number(merged.get(key))
        st.session_state[upload_marker] = upload_digest
        st.success("Financial statement data loaded. Existing manual KPI assessment values were preserved.")
        st.rerun()
    except Exception as exc:
        st.error(f"The Excel template could not be loaded: {exc}")

st.divider()
st.subheader("Financial Reporting Basis")
currency_options = ["Not specified", "NGN", "USD", "GHS", "GBP", "EUR", "Other"]
scale_options = ["Not specified", "Units", "Thousands", "Millions", "Billions"]
# Seed review-specific widgets from persisted values only when absent. Keep
# widget defaults stable across reruns, independent of the latest DB payload.
basis_keys = {
    "currency_code": f"fin_{review_id}_currency_code",
    "amount_scale": f"fin_{review_id}_amount_scale",
}
for field, options in (("currency_code", currency_options), ("amount_scale", scale_options)):
    widget_key = basis_keys[field]
    if widget_key not in st.session_state or st.session_state[widget_key] not in options:
        saved_value = financial_raw.get(field)
        st.session_state[widget_key] = saved_value if saved_value in options else "Not specified"


def _save_reporting_basis(review, currency, scale):
    """Persist only reporting metadata, retaining existing financial and KPI values."""
    latest = load_financial_raw(review) or {}
    if not isinstance(latest, dict):
        raise ValueError("The saved financial payload is not a dictionary.")
    updated = dict(latest)
    updated.update({"currency_code": currency, "amount_scale": scale})
    save_financial_raw(review, updated)
    verified = load_financial_raw(review) or {}
    if verified.get("currency_code") != currency or verified.get("amount_scale") != scale:
        raise RuntimeError("Reporting basis could not be verified after saving.")
    return verified


basis_col1, basis_col2 = st.columns(2)
with basis_col1:
    currency_code = st.selectbox(
        "Statement currency", currency_options, key=basis_keys["currency_code"],
        help="Select the currency shown in the source financial statements. StratIQ will not infer it from company location.",
    )
with basis_col2:
    amount_scale = st.selectbox(
        "Amount scale", scale_options, key=basis_keys["amount_scale"],
        help="Select whether the figures are units, thousands, millions or billions. The report will disclose this basis.",
    )
st.caption("This button saves currency and amount scale only, not edited financial figures.")
if st.button("Save Reporting Basis", key=f"save_reporting_basis_{review_id}"):
    try:
        financial_raw = _save_reporting_basis(review_id, currency_code, amount_scale)
        st.session_state["fin_excel"] = financial_raw
        if isinstance(st.session_state.get("finance_data"), dict):
            st.session_state["finance_data"] = dict(st.session_state["finance_data"], currency_code=currency_code, amount_scale=amount_scale)
        st.success(f"Reporting basis saved and verified: {currency_code} / {amount_scale}.")
    except Exception:
        st.error("Reporting basis could not be saved and verified. Please retry or contact the administrator.")

saved_basis = load_financial_raw(review_id) or {}
st.caption(f"Saved reporting basis: {saved_basis.get('currency_code') or 'Not specified'} / {saved_basis.get('amount_scale') or 'Not specified'}")
if currency_code == "Not specified" or amount_scale == "Not specified":
    st.info("Currency and/or amount scale has not been confirmed. The executive report will not assume NGN or another unit.")

st.subheader("Income Statement — Three Years")
c1, c2, c3 = st.columns(3)

with c1:
    rev_y2 = st.number_input("Revenue (Y-2)", value=_raw_value("rev", 0), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_rev_y2")
    ebitda_y2 = st.number_input("EBITDA (Y-2)", value=_raw_value("ebitda", 0), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_ebitda_y2")
    profit_y2 = st.number_input("Net Profit (Y-2)", value=_raw_value("profit", 0), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_profit_y2")
with c2:
    rev_y1 = st.number_input("Revenue (Y-1)", value=_raw_value("rev", 1), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_rev_y1")
    ebitda_y1 = st.number_input("EBITDA (Y-1)", value=_raw_value("ebitda", 1), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_ebitda_y1")
    profit_y1 = st.number_input("Net Profit (Y-1)", value=_raw_value("profit", 1), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_profit_y1")
with c3:
    rev_y = st.number_input("Revenue (Current year)", value=_raw_value("rev", 2), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_rev_current")
    ebitda_y = st.number_input("EBITDA (Current year)", value=_raw_value("ebitda", 2), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_ebitda_current")
    profit_y = st.number_input("Net Profit (Current year)", value=_raw_value("profit", 2), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_profit_current")

st.subheader("Balance Sheet")
b1, b2, b3 = st.columns(3)
with b1:
    assets = st.number_input("Total Assets", value=_raw_value("assets"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_assets")
    equity = st.number_input("Equity", value=_raw_value("equity"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_equity")
with b2:
    current_assets = st.number_input("Current Assets", value=_raw_value("current_assets"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_current_assets")
    current_liabilities = st.number_input("Current Liabilities", value=_raw_value("current_liabilities"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_current_liabilities")
with b3:
    debt = st.number_input("Total Debt", value=_raw_value("debt"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_debt")

st.subheader("Cash Flow")
cf1, cf2 = st.columns(2)
with cf1:
    ocf = st.number_input("Operating Cash Flow", value=_raw_value("ocf"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_ocf")
with cf2:
    capex = st.number_input("Capital Expenditure (CAPEX)", value=_raw_value("capex"), placeholder="Enter amount", step=0.01, format="%.2f", key=f"fin_{review_id}_capex")

st.subheader("Other KPI Inputs — Loaded from the Saved Assessment")
st.caption("These three indicators belong to the KPI assessment. Financial analysis will not overwrite them. Use the separate save button below only when you intentionally want to update them.")
m1, m2, m3 = st.columns(3)
with m1:
    cust_churn = st.number_input("Customer Churn Rate (%)", min_value=0.0, value=_manual_default("CUST_CHURN", "cust_churn"), placeholder="Not supplied", step=0.01, format="%.2f", key=f"fin_{review_id}_manual_cust_churn")
with m2:
    ops_cost_ratio = st.number_input("Operating Cost Ratio (%)", min_value=0.0, value=_manual_default("OPS_COST_RATIO", "ops_cost_ratio"), placeholder="Not supplied", step=0.01, format="%.2f", key=f"fin_{review_id}_manual_ops_cost_ratio")
with m3:
    people_attrition = st.number_input("Employee Attrition Rate (%)", min_value=0.0, value=_manual_default("PEOPLE_ATTRITION", "people_attrition"), placeholder="Not supplied", step=0.01, format="%.2f", key=f"fin_{review_id}_manual_people_attrition")

legacy_zero_manuals = [
    label for kpi_id, raw_key, label in (
        ("CUST_CHURN", "cust_churn", "Customer churn"),
        ("OPS_COST_RATIO", "ops_cost_ratio", "Operating cost ratio"),
        ("PEOPLE_ATTRITION", "people_attrition", "Employee attrition"),
    )
    if kpi_id not in saved_kpis and _raw_value(raw_key) == 0.0
]
if legacy_zero_manuals:
    st.info("A legacy financial payload contains zero placeholders for " + ", ".join(legacy_zero_manuals) + ". These are not assumed to be genuine zero values; confirm the actual figures in KPI Data Input.")

if st.button("💾 Save Manual KPI Values", key=f"save_manual_kpis_{review_id}"):
    manual_values = {
        "CUST_CHURN": cust_churn,
        "OPS_COST_RATIO": ops_cost_ratio,
        "PEOPLE_ATTRITION": people_attrition,
    }
    saved_count = 0
    for kpi_id, value in manual_values.items():
        if value is not None:
            save_kpi_value(review_id, kpi_id, float(value))
            saved_count += 1
    if saved_count:
        updated_raw = dict(st.session_state.get("fin_excel") or {})
        updated_raw.update({
            "cust_churn": _as_number(cust_churn),
            "ops_cost_ratio": _as_number(ops_cost_ratio),
            "people_attrition": _as_number(people_attrition),
            "currency_code": currency_code,
            "amount_scale": amount_scale,
            "schema_version": 2,
        })
        save_financial_raw(review_id, updated_raw)
        st.session_state["fin_excel"] = updated_raw
        st.success(f"Saved {saved_count} explicitly supplied manual KPI value(s). Blank fields were not changed.")
        st.rerun()
    else:
        st.warning("No manual KPI values were supplied. Nothing was changed.")

st.divider()
st.subheader("Save and analyze statement data")
st.caption("This action saves edited financial figures and reporting basis, recalculates available ratios, updates eligible financial KPIs and requests AI commentary when configured. Manual KPI values are saved separately.")
if st.button("Save & Analyze Financials", key=f"analyze_financials_{review_id}"):
    entered = {
        "rev": [rev_y2, rev_y1, rev_y],
        "ebitda": [ebitda_y2, ebitda_y1, ebitda_y],
        "profit": [profit_y2, profit_y1, profit_y],
        "assets": assets,
        "equity": equity,
        "current_assets": current_assets,
        "current_liabilities": current_liabilities,
        "debt": debt,
        "ocf": ocf,
        "capex": capex,
        "currency_code": currency_code,
        "amount_scale": amount_scale,
    }
    analysis_data = _merge_financial_inputs(financial_raw, entered)
    results = analyze_financials(analysis_data)

    # Require a complete three-year income statement before updating the two
    # derived assessment KPIs. Partial financial data can still be previewed.
    income_complete = all(value is not None for value in (analysis_data.get("rev") or []) + (analysis_data.get("ebitda") or []) + (analysis_data.get("profit") or []))
    if not income_complete:
        st.warning("The three-year revenue, EBITDA and net-profit series is incomplete. Available indicators are shown, but derived Financial KPI values will not be overwritten.")

    save_financial_raw(review_id, analysis_data)
    st.session_state["fin_excel"] = analysis_data

    kpi_payload = derive_financial_kpis(results) if income_complete else {}
    if kpi_payload:
        # Only derived Financial KPIs are saved here. Customer, Operations and
        # People values are never passed to save_financial_kpis.
        save_financial_kpis(review_id, kpi_payload)

    advisor = generate_finance_insights(results, allow_ai=income_complete and check_advisor(user["id"]))
    alerts = generate_finance_alerts(results)
    save_ai_report(
        review_id,
        "financial_analyzer",
        {
            "insights": advisor.get("insights", []),
            "rule_insights": advisor.get("rule_insights", []),
            "ai_analysis": advisor.get("ai_analysis"),
            "ai_status": advisor.get("ai_status", "unavailable"),
            "alerts": alerts,
            "data_quality_warnings": results.get("data_quality_warnings", []),
            "metrics": results.get("metrics", {}),
        },
    )

    st.session_state["finance_results"] = results
    st.session_state["finance_data"] = analysis_data
    st.session_state["finance_kpi_payload"] = kpi_payload
    st.session_state["finance_insights"] = advisor.get("insights", [])
    st.session_state["finance_alerts"] = alerts
    st.session_state["finance_ai_status"] = advisor.get("ai_status", "unavailable")
    st.success("Financial analysis completed. Derived financial KPIs and the validated commentary payload have been saved without overwriting manual KPIs.")

# Results and charts are shown from the last completed analysis.
results = st.session_state.get("finance_results")
analysis_data = st.session_state.get("finance_data") or st.session_state.get("fin_excel") or {}
if results:
    st.subheader("Financial performance indicators")
    st.caption("Results of the last completed analysis in this session. Save & Analyze Financials to refresh after editing statement inputs.")
    metrics = results.get("metrics") or results
    display_metrics = [
        ("Revenue growth — earlier period", "rev_growth_y1", "percent"),
        ("Revenue growth — latest period", "rev_growth_y2", "percent"),
        ("Revenue CAGR", "rev_cagr", "percent"),
        ("EBITDA margin", "ebitda_margin", "percent"),
        ("Net profit margin", "net_margin", "percent"),
        ("Return on assets", "roa", "percent"),
        ("Return on equity", "roe", "percent"),
        ("Current ratio", "current_ratio", "multiple"),
        ("Debt-to-assets ratio", "debt_ratio", "percent"),
        (f"Free cash flow — {_reporting_unit(analysis_data)}", "free_cash_flow", "number"),
    ]
    metric_columns = st.columns(3)
    for index, (label, key, kind) in enumerate(display_metrics):
        value = metrics.get(key)
        if value is None:
            display = "Not available"
        elif kind == "percent":
            display = f"{value * 100.0:,.2f}%"
        elif kind == "multiple":
            display = f"{value:,.2f}x"
        else:
            display = f"{value:,.2f}"
        with metric_columns[index % 3]:
            st.metric(label, display)

    warnings = results.get("data_quality_warnings") or []
    if warnings:
        st.subheader("⚠️ Financial Data-Quality and Reconciliation Warnings")
        for warning in warnings:
            st.warning(warning)
    missing_fields = results.get("missing_fields") or []
    if missing_fields:
        st.caption("Information not supplied: " + "; ".join(missing_fields))

    st.subheader("Interactive financial intelligence")
    unit = _reporting_unit(analysis_data)
    st.caption(f"Reporting basis: {unit}. Hover over chart marks to inspect values. Periods follow the source statement order.")
    if warnings:
        st.warning("Financial data require reconciliation. Interpret profitability and other affected indicators as provisional until verified against source statements.")
    with st.container(border=True):
        st.markdown("**Revenue and profitability trends**")
        _trend_chart({"Revenue": analysis_data.get("rev"), "EBITDA": analysis_data.get("ebitda"), "Net profit": analysis_data.get("profit")}, unit)
    left, right = st.columns(2)
    with left:
        with st.container(border=True):
            st.markdown("**Profitability margins**")
            _trend_chart({"EBITDA margin": metrics.get("ebitda_margin_series"), "Net profit margin": metrics.get("net_margin_series")}, "Margin", ".2%")
    with right:
        with st.container(border=True):
            st.markdown("**Revenue growth by period**")
            _trend_chart({"Revenue growth (YoY)": [None, metrics.get("rev_growth_y1"), metrics.get("rev_growth_y2")]}, "Growth", ".2%")
    left, right = st.columns(2)
    with left:
        with st.container(border=True):
            st.markdown("**Cash flow and capital expenditure**")
            _comparison_chart({"Operating cash flow": analysis_data.get("ocf"), "CAPEX": analysis_data.get("capex"), "Free cash flow": metrics.get("free_cash_flow")}, unit)
    with right:
        with st.container(border=True):
            st.markdown("**Balance sheet and liquidity**")
            _comparison_chart({"Total assets": analysis_data.get("assets"), "Equity": analysis_data.get("equity"), "Total debt": analysis_data.get("debt"), "Current assets": analysis_data.get("current_assets"), "Current liabilities": analysis_data.get("current_liabilities")}, unit)
            st.caption("Selected balances are not additive. Current ratio and debt-to-assets are shown in the indicators above.")

    st.subheader("Financial advisory insights")
    ai_status = st.session_state.get("finance_ai_status", "not_run")
    ai_allowed = check_advisor(user["id"])
    narrative = session_narrative(st.session_state.get("finance_insights"), ai_status) if ai_allowed else None
    if not ai_allowed:
        ai_status = "unavailable"
    render_findings(results, narrative, "session" if narrative else ai_status, unit=_reporting_unit(analysis_data), inline=True)
    if role in ("Admin", "CEO", "Analyst"):
        st.page_link("pages/9_Advisor.py", label="Open dedicated AI Advisory Workspace")

st.divider()
if st.button("➡️ Open KPI Data Input", key=f"open_kpi_input_{review_id}"):
    st.switch_page("pages/3_Data_Input.py")
