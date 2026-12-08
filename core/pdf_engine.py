"""Executive Business Diagnostic PDF reporting for Chumcred StratIQ.

This module is the single PDF-reporting entry point used by the Scoring
Dashboard. It reads the selected review's saved records through db.repository,
so it follows the same STRATIQ_DB_PATH / persistent-volume configuration as
the rest of the application.

The report is evidence-led: it distinguishes recorded scores from
interpretation, proposed actions, and information that was not supplied.
"""

from __future__ import annotations

import html
import io
import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from db.repository import (
    get_conn,
    get_kpi_inputs,
    get_review_by_id,
    get_scores,
    load_ai_report,
    load_financial_raw,
)
from core.scoring_engine import compute_scorecard, score_value as _central_score_value
from core.financial_engine import analyze_financials

try:
    from core.kpi_registry import load_kpis
except Exception:  # pragma: no cover - safe fallback for incomplete deployments
    load_kpis = None

try:
    from core.benchmarking import compare_to_benchmark
except Exception:  # pragma: no cover
    compare_to_benchmark = None


# ---------------------------------------------------------------------------
# Brand and report constants
# ---------------------------------------------------------------------------

BRAND_GREEN = colors.HexColor("#087F79")
BRAND_DARK = colors.HexColor("#10263D")
BRAND_GOLD = colors.HexColor("#B99A5B")
PALE_GREEN = colors.HexColor("#EAF3EF")
PALE_GREY = colors.HexColor("#F4F7FA")
MID_GREY = colors.HexColor("#667085")
DARK_TEXT = colors.HexColor("#202A33")
BORDER = colors.HexColor("#D8DEE3")
RISK_RED = colors.HexColor("#A83232")
RISK_AMBER = colors.HexColor("#A86612")
RISK_GREEN = colors.HexColor("#26734D")

REPORT_TITLE = "EXECUTIVE BUSINESS DIAGNOSTIC & ADVISORY REPORT"


# ---------------------------------------------------------------------------
# Safe data helpers
# ---------------------------------------------------------------------------

def _to_float(value: Any) -> Optional[float]:
    """Convert a numeric-looking value to float; return None if unavailable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, str):
            cleaned = (
                value.strip()
                .replace(",", "")
                .replace("NGN", "")
                .replace("N", "")
                .replace("%", "")
                .replace("₦", "")
                .replace("$", "")
                .replace("£", "")
                .replace("€", "")
            )
            if not cleaned:
                return None
            value = cleaned
        result = float(value)
        if math.isnan(result) or math.isinf(result):
            return None
        return result
    except (TypeError, ValueError):
        return None


def _fmt_num(value: Any, decimals: int = 2) -> str:
    number = _to_float(value)
    return "Not available" if number is None else f"{number:,.{decimals}f}"


def _fmt_percent(value: Any, decimals: int = 2) -> str:
    number = _to_float(value)
    return "Not available" if number is None else f"{number:,.{decimals}f}%"


def _fmt_money(value: Any, decimals: int = 2, currency_code: Optional[str] = None) -> str:
    number = _to_float(value)
    if number is None:
        return "Not available"
    formatted = f"{number:,.{decimals}f}"
    code = (currency_code or "").strip().upper()
    return f"{code} {formatted}" if code and code not in {"NOT SPECIFIED", "OTHER"} else formatted


def _plain(value: Any, default: str = "Not available") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def _paragraph_text(value: Any) -> str:
    """Escape user/database content before passing it to ReportLab Paragraph."""
    return html.escape(_plain(value), quote=False).replace("\n", "<br/>")


def _review_fields(review: Any) -> Dict[str, Any]:
    """Normalize the repository's tuple/dict review representations."""
    if isinstance(review, dict):
        return {
            "id": review.get("id"),
            "company_name": review.get("company_name") or "Company",
            "industry": review.get("industry") or "Not specified",
            "created_by": review.get("created_by"),
            "created_at": review.get("created_at"),
        }
    if isinstance(review, (list, tuple)):
        # Current repository returns: id, company_name, industry, created_by, created_at.
        return {
            "id": review[0] if len(review) > 0 else None,
            "company_name": (review[1] if len(review) > 1 and review[1] else "Company"),
            "industry": (review[2] if len(review) > 2 and review[2] else "Not specified"),
            "created_by": review[3] if len(review) > 3 else None,
            "created_at": review[4] if len(review) > 4 else None,
        }
    raise ValueError("The selected review record has an unsupported format.")


def _load_score_summary(review_id: int) -> Dict[str, Any]:
    """Read the persisted BHI and pillar averages without changing the database."""
    try:
        conn = get_conn()
        try:
            row = conn.execute(
                """
                SELECT bhi, pillar_averages, created_at
                FROM score_summaries
                WHERE review_id=?
                ORDER BY id DESC
                LIMIT 1
                """,
                (int(review_id),),
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return {}

    if not row:
        return {}

    try:
        pillar_values = row["pillar_averages"]
        if isinstance(pillar_values, str):
            pillar_values = json.loads(pillar_values) if pillar_values else {}
        if not isinstance(pillar_values, dict):
            pillar_values = {}
    except Exception:
        pillar_values = {}

    normalized_pillars = {}
    for pillar, value in pillar_values.items():
        number = _to_float(value)
        if number is not None:
            normalized_pillars[str(pillar).upper()] = number

    return {
        "bhi": _to_float(row["bhi"]),
        "pillar_averages": normalized_pillars,
        "created_at": row["created_at"],
    }


def _score_from_rules(value: Any, rules: Sequence[Dict[str, Any]]) -> Optional[float]:
    """Backward-compatible wrapper around the authoritative KPI score function."""
    return _central_score_value(value, list(rules or []))


def _load_kpi_definitions() -> Dict[str, Dict[str, Any]]:
    if load_kpis:
        try:
            data = load_kpis() or {}
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def _normalise_ai_payload(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return {"insights": [payload], "alerts": [], "ai_status": "legacy_or_unknown", "ai_analysis": None, "data_quality_warnings": []}
    if not isinstance(payload, dict):
        return {"insights": [], "alerts": [], "ai_status": "not_run", "ai_analysis": None, "data_quality_warnings": []}
    insights = payload.get("insights") or payload.get("findings") or []
    alerts = payload.get("alerts") or payload.get("risk_alerts") or []
    warnings = payload.get("data_quality_warnings") or []
    if isinstance(insights, str):
        insights = [insights]
    if isinstance(alerts, str):
        alerts = [alerts]
    if isinstance(warnings, str):
        warnings = [warnings]
    return {
        "insights": list(insights) if isinstance(insights, (list, tuple)) else [],
        "alerts": list(alerts) if isinstance(alerts, (list, tuple)) else [],
        "ai_status": str(payload.get("ai_status") or "legacy_or_unknown"),
        "ai_analysis": payload.get("ai_analysis"),
        "metrics": payload.get("metrics"),
        "data_quality_warnings": list(warnings) if isinstance(warnings, (list, tuple)) else [],
    }


# ---------------------------------------------------------------------------
# Scoring and diagnostic interpretation
# ---------------------------------------------------------------------------

def _score_band(score: Any) -> Tuple[str, str]:
    number = _to_float(score)
    if number is None:
        return "Not scored", "No score is available for this KPI."
    if number < 2.0:
        return "Critical weakness", "Requires immediate management investigation and corrective action."
    if number < 3.0:
        return "Weak", "Requires a defined improvement intervention and close monitoring."
    if number < 4.0:
        return "Moderate", "Performance should be monitored and improved where material."
    if number < 4.5:
        return "Strong", "Performance is relatively strong; management should sustain it."
    return "Very strong", "Performance is a relative strength under the configured scoring rules."


def _bhi_band(bhi: Any) -> Tuple[str, str]:
    number = _to_float(bhi)
    if number is None:
        return "Not available", "The Business Health Index could not be established from the saved assessment."
    if number >= 4.0:
        return "Strong", "Management should sustain performance and pursue well-supported growth opportunities."
    if number >= 3.0:
        return "Moderate", "Management should prioritize targeted improvements in weaker pillars."
    if number >= 2.0:
        return "Weak", "Management should urgently address the most material performance gaps."
    return "Critical", "An executive-led stabilisation and turnaround response is required."


def _owner_for_pillar(pillar: str) -> str:
    key = (pillar or "").upper()
    mapping = {
        "FINANCIAL": "CFO / Finance Director",
        "CUSTOMER": "Chief Customer Officer / Commercial Director",
        "OPERATIONS": "COO / Operations Director",
        "PEOPLE": "CHRO / HR Director",
        "STRATEGY": "CEO / Strategy Director",
    }
    return mapping.get(key, "Executive Management")


def _kpi_recommendation(kpi_id: str, name: str, pillar: str) -> Tuple[str, str]:
    key = (kpi_id or "").upper()
    specific = {
        "FIN_REV_GROWTH": (
            "Decompose revenue movement by product, customer, region and channel; validate the revenue base; identify the strongest and weakest contributors; and assign accountable growth initiatives.",
            "Commercial Director with CFO / Finance Director",
        ),
        "FIN_PROFIT_MARGIN": (
            "Conduct a price-volume-mix and contribution-margin review; examine cost-to-serve, procurement, overhead and discount controls; and quantify the margin effect of each proposed intervention.",
            "CFO / Finance Director with Business Unit Heads",
        ),
        "CUST_CHURN": (
            "Introduce customer churn cohort analysis; segment churn by customer type, tenure, product and service channel; validate exit reasons; and establish targeted retention interventions with monthly tracking.",
            "Chief Customer Officer / Commercial Director",
        ),
        "OPS_COST_RATIO": (
            "Undertake a cost-driver review covering procurement, process efficiency, unit costs and controllable overheads; validate high-cost activities; and establish cost-to-output measures and approval controls.",
            "COO / Operations Director with CFO / Procurement",
        ),
        "PEOPLE_ATTRITION": (
            "Analyse attrition by role, tenure, location and manager; validate exit-interview themes; review critical-role retention, manager effectiveness, workload and career progression; and track regretted attrition.",
            "CHRO / HR Director with Functional Heads",
        ),
    }
    if key in specific:
        return specific[key]
    return (
        f"Validate the underlying data for {name}; identify the operational drivers of the current score; agree a measurable corrective intervention; and review progress at the next management performance meeting.",
        _owner_for_pillar(pillar),
    )


def _priority_for_score(score: Any) -> Tuple[str, str]:
    number = _to_float(score)
    if number is None:
        return "Review", "Before next assessment"
    if number < 2.0:
        return "Critical", "Days 0-30"
    if number < 3.0:
        return "High", "Days 0-30"
    if number < 4.0:
        return "Medium", "Days 31-60"
    return "Monitor", "Days 61-90"


def _build_kpi_rows(
    score_rows: Sequence[Any],
    inputs: Dict[str, Any],
    definitions: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Backward-compatible wrapper; always delegates scoring to one engine."""
    return compute_scorecard(inputs or {}, kpi_definitions=definitions or {})["kpi_rows"]


def _derive_pillar_averages(kpi_rows: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    values: Dict[str, List[float]] = {}
    for row in kpi_rows:
        score = _to_float(row.get("score"))
        pillar = str(row.get("pillar") or "UNKNOWN").upper()
        if score is not None and pillar and pillar != "UNKNOWN":
            values.setdefault(pillar, []).append(score)
    return {
        pillar: round(sum(scores) / len(scores), 2)
        for pillar, scores in values.items()
        if scores
    }


def _format_kpi_value(value: Any, unit: str) -> str:
    number = _to_float(value)
    if number is None:
        return "Not supplied"
    unit_key = (unit or "").lower()
    if unit_key in ("percent", "%", "percentage"):
        return f"{number:,.2f}%"
    if unit_key in ("currency", "money", "ngn"):
        return _fmt_money(number)
    if unit_key in ("ratio", "multiple", "x"):
        return f"{number:,.2f}x"
    return f"{number:,.2f}"


def _build_swot(kpi_rows: Sequence[Dict[str, Any]]) -> Dict[str, List[str]]:
    strengths = []
    weaknesses = []
    opportunities = []
    internal_exposures = []

    ordered = sorted(
        [row for row in kpi_rows if _to_float(row.get("score")) is not None],
        key=lambda row: _to_float(row.get("score")) or 0,
        reverse=True,
    )

    for row in ordered:
        score = _to_float(row.get("score"))
        label = f"{row['name']} ({row['pillar']})"
        if score is not None and score >= 4.0:
            strengths.append(f"{label} scored {score:.1f}/5 under the configured KPI scoring rules.")
        elif score is not None and score <= 2.0:
            weaknesses.append(f"{label} scored {score:.1f}/5 and is a priority performance gap.")

    for row in ordered:
        score = _to_float(row.get("score"))
        if score is not None and score <= 3.0:
            recommendation, _ = _kpi_recommendation(row["kpi_id"], row["name"], row["pillar"])
            opportunities.append(
                f"Potential improvement opportunity in {row['name']}: {recommendation}"
            )
        if score is not None and score <= 2.0:
            internal_exposures.append(
                f"If {row['name']} remains weak, it may constrain performance in the {row['pillar'].title()} pillar. The score identifies exposure, not its root cause."
            )

    if not strengths:
        strengths = ["No KPI met the report's strength threshold of 4.0/5.0 in the saved assessment."]
    if not weaknesses:
        weaknesses = ["No KPI scored 2.0/5.0 or below in the saved assessment."]
    if not opportunities:
        opportunities = ["No material KPI improvement opportunity was identified from the saved scores alone."]
    if not internal_exposures:
        internal_exposures = ["No critical or weak KPI exposure was identified from the saved scores alone."]

    return {
        "strengths": strengths,
        "weaknesses": weaknesses,
        "opportunities": opportunities,
        "internal_exposures": internal_exposures,
        "external_threat_note": "External market, competitor, regulatory and macroeconomic threats were not assessed because no supporting external evidence was supplied for this review.",
    }


def _investigation_for_kpi(kpi_id: str, name: str, pillar: str) -> Tuple[str, str, str]:
    """Provide diagnostic questions and evidence to test, not assumed causes."""
    key = (kpi_id or "").upper()
    mapping = {
        "FIN_REV_GROWTH": (
            "Which products, regions, channels and customer segments explain the revenue movement? Is growth driven by volume, price or mix, and how much is recurring?",
            "Monthly revenue by product, channel and region; customer volumes; usage/ARPU; pricing and discount history.",
            "Commercial Director with CFO / Finance Director",
        ),
        "FIN_PROFIT_MARGIN": (
            "Which products or customer segments contribute most and least to margin? How do discounts, cost-to-serve, procurement and overhead allocation affect profitability?",
            "Management accounts by product/segment; price-volume-mix analysis; discount approvals; cost allocations; supplier and operating-cost data.",
            "CFO / Finance Director with Business Unit Heads",
        ),
        "CUST_CHURN": (
            "Which customer cohorts, products, regions or tenure groups account for churn? What reasons are recorded, and do churn events correlate with service complaints, quality, pricing or competitor offers?",
            "Customer cohort and CRM records; churn reason codes; complaints; service availability/quality data; retention campaign results.",
            "Chief Customer Officer / Commercial Director",
        ),
        "OPS_COST_RATIO": (
            "Which cost centres and expense categories drive the ratio? How have unit costs moved over time? Are actual costs consistent with budgets, contracts and service/output levels?",
            "Cost-centre actuals versus budget; general ledger; supplier contracts; unit-cost measures; procurement records; operating volumes.",
            "COO / Operations Director with CFO / Procurement",
        ),
        "PEOPLE_ATTRITION": (
            "Which roles, functions, locations, managers or tenure groups have the highest attrition? What reasons are recorded, and is attrition voluntary, regretted or concentrated in critical roles?",
            "HRIS joiner/leaver records; exit interviews; tenure and role data; compensation and engagement results; succession and vacancy records.",
            "CHRO / HR Director with Functional Heads",
        ),
    }
    if key in mapping:
        return mapping[key]
    return (
        f"What operational, financial or customer factors explain the current result for {name}? Is the result persistent, concentrated in a segment, or affected by data-quality issues?",
        "Source-system records for the KPI; historical trend; segment or business-unit breakdown; target and actual performance evidence.",
        _owner_for_pillar(pillar),
    )


def _build_investigation_agenda(kpi_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    agenda = []
    for row in sorted(
        kpi_rows,
        key=lambda item: (_to_float(item.get("score")) if _to_float(item.get("score")) is not None else 99),
    ):
        score = _to_float(row.get("score"))
        if score is None or score > 3.0:
            continue
        questions, evidence, owner = _investigation_for_kpi(row["kpi_id"], row["name"], row["pillar"])
        agenda.append({
            "area": row["name"],
            "score": f"{score:.1f}/5.0",
            "questions": questions,
            "evidence": evidence,
            "owner": owner,
        })
    return agenda


def _build_risk_register(kpi_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    risks = []
    for row in kpi_rows:
        score = _to_float(row.get("score"))
        if score is None or score >= 3.5:
            continue
        priority, _ = _priority_for_score(score)
        action, owner = _kpi_recommendation(row["kpi_id"], row["name"], row["pillar"])
        if score < 2.0:
            risk_statement = f"Critical performance weakness in {row['name']} within the {row['pillar']} pillar."
            impact = "Sustained underperformance may affect the business outcome represented by this KPI. The specific cause and financial exposure require validation."
        elif score < 3.0:
            risk_statement = f"Weak performance signal in {row['name']} within the {row['pillar']} pillar."
            impact = "The KPI may deteriorate or constrain performance if the underlying drivers are not addressed."
        else:
            risk_statement = f"Monitor {row['name']} because its score is below the strong-performance threshold."
            impact = "The result warrants monitoring but does not, by itself, establish a material risk event."
        risks.append({
            "risk": risk_statement,
            "evidence": f"Recorded score: {score:.1f}/5.0; KPI: {row['kpi_id']}; pillar: {row['pillar']}.",
            "severity": priority,
            "potential_impact": impact,
            "recommended_response": action,
            "owner": owner,
        })

    return sorted(risks, key=lambda r: {"Critical":0,"High":1,"Medium":2,"Monitor":3}.get(r["severity"],4))


def _build_recommendations(kpi_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    recommendations = []
    for row in sorted(
        kpi_rows,
        key=lambda item: (_to_float(item.get("score")) if _to_float(item.get("score")) is not None else 99),
    ):
        score = _to_float(row.get("score"))
        if score is None or score >= 4.0:
            continue
        action, owner = _kpi_recommendation(row["kpi_id"], row["name"], row["pillar"])
        priority, timeline = _priority_for_score(score)
        recommendations.append({
            "priority": priority,
            "area": row["name"],
            "evidence": f"{score:.1f}/5.0 ({row['pillar']})",
            "action": action,
            "owner": owner,
            "timeline": timeline,
            "proposed_measure": "Reassess the KPI at the next review; target at least a one-band improvement, subject to management validation of the baseline and feasibility.",
        })

    # Include a sustainment action for the strongest recorded KPI(s).
    strong_rows = [row for row in kpi_rows if (_to_float(row.get("score")) or 0) >= 4.5]
    for row in strong_rows[:2]:
        recommendations.append({
            "priority": "Monitor",
            "area": f"Sustain {row['name']}",
            "evidence": f"{_to_float(row['score']):.1f}/5.0 ({row['pillar']})",
            "action": "Document the practices supporting this result, monitor the KPI monthly, and protect the controls or capabilities associated with the current performance level.",
            "owner": _owner_for_pillar(row["pillar"]),
            "timeline": "Days 61-90",
            "proposed_measure": "Maintain a score of at least 4.0/5.0 at the next assessment, subject to the same scoring definition.",
        })

    if not recommendations:
        recommendations.append({
            "priority": "Monitor",
            "area": "Performance governance",
            "evidence": "No scored KPI below 4.0/5.0 was identified; missing scores do not establish strong performance.",
            "action": "Maintain monthly KPI review, validate source data and monitor any movement from the current performance baseline.",
            "owner": "Executive Management",
            "timeline": "Days 0-30",
            "proposed_measure": "Maintain or improve the current BHI at the next assessment.",
        })

    return recommendations


def _load_financial_payload(review_id: int) -> Dict[str, Any]:
    """Load financial data through the repository, with legacy data_json fallback."""
    payload: Dict[str, Any] = {}
    try:
        loaded = load_financial_raw(int(review_id)) or {}
        if isinstance(loaded, dict):
            payload.update(loaded)
    except Exception:
        pass

    # Some earlier production schemas stored JSON in data_json rather than
    # payload. Merge all usable rows so one older metric row cannot hide another.
    try:
        conn = get_conn()
        try:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(financial_raw)").fetchall()
            }
            if "data_json" in columns:
                rows = conn.execute(
                    """
                    SELECT data_json
                    FROM financial_raw
                    WHERE review_id=? AND data_json IS NOT NULL AND TRIM(data_json) <> ''
                    ORDER BY id ASC
                    """,
                    (int(review_id),),
                ).fetchall()
                for row in rows:
                    value = row["data_json"]
                    try:
                        parsed = json.loads(value) if isinstance(value, str) else value
                    except Exception:
                        continue
                    if isinstance(parsed, dict):
                        additions = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
                        for key, item in additions.items():
                            payload.setdefault(key, item)
        finally:
            conn.close()
    except Exception:
        pass
    return payload


def _normalise_financial_data(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    result = dict(raw)
    aliases = {
        "rev": ("revenue", "total_revenue", "sales"),
        "ebitda": ("ebitda_amount", "operating_ebitda"),
        "profit": ("net_profit", "net_income", "profit_after_tax"),
        "assets": ("total_assets",),
        "equity": ("total_equity", "shareholders_equity"),
        "current_assets": ("current_asset",),
        "current_liabilities": ("current_liability",),
        "debt": ("total_debt", "borrowings"),
        "ocf": ("operating_cash_flow", "cash_from_operations"),
        "capex": ("capital_expenditure", "capital_expenditures"),
    }
    for canonical, candidates in aliases.items():
        if canonical not in result:
            for candidate in candidates:
                if candidate in result:
                    result[canonical] = result[candidate]
                    break

    for key in ("rev", "ebitda", "profit"):
        values = result.get(key)
        if isinstance(values, (list, tuple)):
            result[key] = [_to_float(value) for value in list(values)[:3]]
        elif values is not None:
            result[key] = [_to_float(values)]

    for key in (
        "assets", "equity", "current_assets", "current_liabilities", "debt",
        "ocf", "capex", "cust_churn", "ops_cost_ratio", "people_attrition",
    ):
        if key in result:
            result[key] = _to_float(result.get(key))

    result["currency_code"] = str(result.get("currency_code") or "Not specified")
    result["amount_scale"] = str(result.get("amount_scale") or "Not specified")
    return result


def _financial_analysis(raw: Any) -> Dict[str, Any]:
    data = _normalise_financial_data(raw)
    if not data:
        return {
            "available": False,
            "data": {},
            "metrics": {},
            "observations": [],
            "warnings": [],
            "years": [],
            "currency_code": "Not specified",
            "amount_scale": "Not specified",
        }

    analysis = analyze_financials(data)
    metrics = analysis.get("metrics") or {}
    return {
        "available": bool(analysis.get("available")),
        "data": data,
        "metrics": metrics,
        "observations": analysis.get("observations") or [],
        "warnings": analysis.get("data_quality_warnings") or [],
        "missing_fields": analysis.get("missing_fields") or [],
        "years": ["Year -2", "Year -1", "Current year"] if analysis.get("has_three_years") else [],
        "currency_code": data.get("currency_code") or "Not specified",
        "amount_scale": data.get("amount_scale") or "Not specified",
    }


def _build_benchmark_rows(industry: str, pillar_avgs: Dict[str, float], bhi: Any) -> List[Dict[str, Any]]:
    if not compare_to_benchmark:
        return []
    values = dict(pillar_avgs or {})
    number = _to_float(bhi)
    if number is not None:
        values["BHI"] = number
    try:
        rows = compare_to_benchmark(values, industry) or []
        # The legacy benchmark helper returns every possible pillar and fills
        # absent pillars with zero. Do not present those zeroes as observations.
        return [row for row in rows if row.get("metric") in values]
    except Exception:
        return []


def build_report_context(review_id: int) -> Dict[str, Any]:
    """Load one review and calculate its report from the authoritative engines."""
    review = get_review_by_id(int(review_id))
    if not review:
        raise ValueError("Review not found. Please select an existing company review.")

    company = _review_fields(review)
    definitions = _load_kpi_definitions()
    inputs = get_kpi_inputs(int(review_id)) or {}
    saved_score_rows = get_scores(int(review_id)) or []
    scorecard = compute_scorecard(inputs, kpi_definitions=definitions)
    kpi_rows = scorecard["kpi_rows"]
    pillar_avgs = scorecard["pillar_scores"]
    assessed_pillar_avgs = scorecard["assessed_pillar_scores"]
    pillar_weights = scorecard["pillar_weights"]
    pillar_status = scorecard["pillar_status"]
    bhi = scorecard["bhi"]

    saved_summary = _load_score_summary(int(review_id))
    scoring_warnings = []
    saved_bhi = saved_summary.get("bhi")
    if saved_bhi is not None and bhi is not None and abs(saved_bhi - bhi) >= 0.005:
        scoring_warnings.append(
            f"The previously saved BHI ({saved_bhi:.2f}) differs from the current normalised weighted BHI ({bhi:.2f}). This report uses the authoritative recalculation from the current KPI inputs."
        )

    saved_score_map = {
        str(row.get("kpi_id") or row.get("kpi")): _to_float(row.get("score"))
        for row in saved_score_rows if isinstance(row, dict)
    }
    for row in kpi_rows:
        previous_score = saved_score_map.get(row["kpi_id"])
        current_score = _to_float(row.get("score"))
        if previous_score is not None and current_score is not None and abs(previous_score - current_score) >= 0.005:
            scoring_warnings.append(
                f"The saved score for {row['kpi_id']} ({previous_score:.2f}) differs from the score recalculated under the current continuous scoring bands ({current_score:.2f})."
            )

    financial_raw = _load_financial_payload(int(review_id))
    financial_ai = _normalise_ai_payload(load_ai_report(int(review_id), "financial_analyzer") or {})
    financial = _financial_analysis(financial_raw)

    bhi_label, bhi_interpretation = _bhi_band(bhi)
    scored_rows = [row for row in kpi_rows if row.get("status") == "SCORED" and _to_float(row.get("score")) is not None]
    strong_rows = sorted(
        [row for row in scored_rows if (_to_float(row.get("score")) or 0) >= 4.0],
        key=lambda row: _to_float(row.get("score")) or 0,
        reverse=True,
    )
    weak_rows = sorted(
        [row for row in scored_rows if (_to_float(row.get("score")) or 0) <= 2.0],
        key=lambda row: _to_float(row.get("score")) or 0,
    )

    swot = _build_swot(kpi_rows)
    risks = _build_risk_register(kpi_rows)
    investigations = _build_investigation_agenda(kpi_rows)
    recommendations = _build_recommendations(kpi_rows)
    benchmarks = _build_benchmark_rows(str(company.get("industry") or ""), assessed_pillar_avgs, bhi if scorecard["bhi_status"] == "FINAL" else None)

    expected_kpis = scorecard["expected_kpi_count"]
    kpi_coverage_pct = scorecard["kpi_coverage_pct"]
    weighted_coverage_pct = scorecard["weighted_assessment_coverage_pct"]
    unassessed_pillars = scorecard["unassessed_pillars"]
    bhi_status = scorecard["bhi_status"]

    if not scored_rows:
        executive_summary = (
            "No valid scored KPI records were available for this review. The report can show the company profile, "
            "but a reliable Business Health assessment cannot be produced until valid KPI inputs are supplied."
        )
    else:
        best_text = (
            f"The strongest recorded KPI is {strong_rows[0]['name']} ({_to_float(strong_rows[0]['score']):.1f}/5.0)."
            if strong_rows else "No KPI reached the strong-performance threshold of 4.0/5.0."
        )
        weak_text = (
            f"The most material gaps are {', '.join(row['name'] for row in weak_rows[:3])}."
            if weak_rows else "No KPI scored 2.0/5.0 or below."
        )
        if bhi_status == "PROVISIONAL":
            outstanding_items = list(unassessed_pillars)
            for pillar in scorecard["partially_assessed_pillars"]:
                valid = scorecard["pillar_valid_kpi_counts"].get(pillar, 0)
                expected = scorecard["pillar_expected_kpi_counts"].get(pillar, 0)
                outstanding_items.append(f"{pillar} is partially assessed ({valid}/{expected} KPIs)")
            outstanding = "; ".join(outstanding_items) or "one or more weighted assessment areas"
            status_text = (
                f"The BHI is provisional, with {weighted_coverage_pct:.1f}% weighted pillar coverage. "
                f"Outstanding assessment: {outstanding}. Only fully assessed pillars contribute to the BHI; partial and unassessed pillars are excluded, not treated as zero performance."
            )
        else:
            status_text = "All configured weighted pillars have assessment coverage."
        executive_summary = (
            f"{company['company_name']} operates in the {company['industry']} sector and has a {bhi_status.lower()} "
            f"Business Health Index of {_fmt_num(bhi, 2)}/5.0, classified as {bhi_label.lower()}. {status_text} "
            f"{best_text} {weak_text} Management should protect demonstrated strengths while prioritising evidence-led corrective action "
            f"in the weakest KPI areas. The scores identify performance signals; they do not, on their own, establish root causes."
        )

    return {
        "review": company,
        "generated_at": datetime.now().strftime("%d %B %Y, %H:%M"),
        "bhi": bhi,
        "bhi_label": bhi_label,
        "bhi_interpretation": bhi_interpretation,
        "bhi_status": bhi_status,
        "kpi_rows": kpi_rows,
        "scored_kpi_count": len(scored_rows),
        "expected_kpi_count": expected_kpis,
        "coverage_pct": kpi_coverage_pct,
        "weighted_pillar_coverage_pct": weighted_coverage_pct,
        "pillar_averages": pillar_avgs,
        "assessed_pillar_averages": assessed_pillar_avgs,
        "pillar_weights": pillar_weights,
        "pillar_status": pillar_status,
        "pillar_expected_kpi_counts": scorecard["pillar_expected_kpi_counts"],
        "pillar_valid_kpi_counts": scorecard["pillar_valid_kpi_counts"],
        "assessed_pillars": scorecard["assessed_pillars"],
        "partially_assessed_pillars": scorecard["partially_assessed_pillars"],
        "unassessed_pillars": unassessed_pillars,
        "scoring_warnings": scoring_warnings,
        "strong_kpis": strong_rows,
        "weak_kpis": weak_rows,
        "executive_summary": executive_summary,
        "swot": swot,
        "risks": risks,
        "investigations": investigations,
        "recommendations": recommendations,
        "financial": financial,
        "financial_ai": financial_ai,
        "benchmarks": benchmarks,
        "inputs": inputs,
        "score_summary_created_at": saved_summary.get("created_at"),
    }


# ---------------------------------------------------------------------------
# ReportLab styling and visual components
# ---------------------------------------------------------------------------

def _styles(brand_mode: str) -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    brand = BRAND_GREEN if (brand_mode or "").lower().startswith("chum") else colors.HexColor("#263445")
    return {
        "title": ParagraphStyle(
            "StratIQTitle", parent=base["Title"], fontName="Helvetica-Bold",
            fontSize=29, leading=35, alignment=0, textColor=BRAND_DARK,
            spaceAfter=12,
        ),
        "subtitle": ParagraphStyle(
            "StratIQSubtitle", parent=base["Normal"], fontName="Helvetica",
            fontSize=11, leading=16, alignment=0, textColor=MID_GREY,
        ),
        "h1": ParagraphStyle(
            "StratIQH1", parent=base["Heading1"], fontName="Helvetica-Bold",
            fontSize=17, leading=21, textColor=BRAND_DARK, spaceBefore=15, spaceAfter=8, keepWithNext=True,
        ),
        "h2": ParagraphStyle(
            "StratIQH2", parent=base["Heading2"], fontName="Helvetica-Bold",
            fontSize=11.5, leading=15, textColor=brand, spaceBefore=9, spaceAfter=5, keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "StratIQBody", parent=base["BodyText"], fontName="Helvetica",
            fontSize=9.7, leading=13.2, textColor=DARK_TEXT, spaceAfter=5,
        ),
        "small": ParagraphStyle(
            "StratIQSmall", parent=base["BodyText"], fontName="Helvetica",
            fontSize=7.8, leading=10.5, textColor=MID_GREY, spaceAfter=3,
        ),
        "bullet": ParagraphStyle(
            "StratIQBullet", parent=base["BodyText"], fontName="Helvetica",
            fontSize=9.2, leading=12.6, leftIndent=10, firstLineIndent=-8,
            textColor=DARK_TEXT, spaceAfter=4,
        ),
        "table": ParagraphStyle(
            "StratIQTable", parent=base["BodyText"], fontName="Helvetica",
            fontSize=7.4, leading=9.5, textColor=DARK_TEXT,
        ),
        "table_header": ParagraphStyle(
            "StratIQTableHeader", parent=base["BodyText"], fontName="Helvetica-Bold",
            fontSize=7.5, leading=9.5, textColor=colors.white,
        ),
        "callout": ParagraphStyle(
            "StratIQCallout", parent=base["BodyText"], fontName="Helvetica-Bold",
            fontSize=10, leading=14, textColor=BRAND_DARK, spaceAfter=4,
        ),
    }


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(_paragraph_text(text), style)


def _bullet(text: Any, styles: Dict[str, ParagraphStyle]) -> Paragraph:
    return Paragraph(f"- {_paragraph_text(text)}", styles["bullet"])


def _table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    styles: Dict[str, ParagraphStyle],
    font_size: float = 7.4,
    header_color: colors.Color = BRAND_GREEN,
) -> Table:
    header_cells = [Paragraph(_paragraph_text(value), styles["table_header"]) for value in headers]
    body_style = ParagraphStyle(
        f"StratIQCell{font_size}", parent=styles["table"], fontSize=max(8.2, font_size),
        leading=max(8.2, font_size) + 2.7,
    )
    data = [header_cells]
    for row in rows:
        data.append([
            value if isinstance(value, Paragraph) else Paragraph(_paragraph_text(value), body_style)
            for value in row
        ])

    # Fit within the actual Platypus frame, including its internal padding.
    total = sum(widths)
    fitted = [w * min(1.0, (A4[0] - 2 * 1.45 * cm - 12) / total) for w in widths]
    tbl = Table(data, colWidths=fitted, repeatRows=1, hAlign="LEFT", splitInRow=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), header_color),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("LINEBELOW", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE_GREY]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    # Severity/assessment cells: retain labels as well as accessible colour cues.
    palette = {"Critical weakness": "#FBE7E7", "Critical": "#FBE7E7", "High": "#FBE7E7",
               "Weak": "#FDF0DC", "Medium": "#FDF0DC", "Moderate": "#FFF3CE",
               "Strong": "#DFF3EF", "Very strong": "#DFF3EF", "Monitor": "#E8EEF5",
               "Not assessed": "#E8EEF5", "Not scored": "#E8EEF5", "Review": "#FDF0DC"}
    for col, header in enumerate(headers):
        if header in ("Assessment", "Priority", "Alert level"):
            for i, row in enumerate(rows, 1):
                shade = palette.get(str(row[col]).title() if str(row[col]).isupper() else str(row[col]))
                if shade:
                    tbl.setStyle(TableStyle([("BACKGROUND", (col, i), (col, i), colors.HexColor(shade))]))
    return tbl


class ExecutiveDocument(SimpleDocTemplate):
    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name == "StratIQH1":
            title = flowable.getPlainText()
            key = "section-" + title.split(".", 1)[0]
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(title, key, level=0)
            self.notify("TOCEntry", (0, title, self.page, key))


def _draw_header_footer(canvas, doc, brand_mode: str, title_text: str) -> None:
    page_width, page_height = A4
    brand = BRAND_GREEN if (brand_mode or "").lower().startswith("chum") else colors.HexColor("#263445")
    canvas.saveState()
    canvas.setFillColor(BRAND_DARK)
    canvas.rect(0, page_height - 1.65 * cm, page_width, 1.65 * cm, fill=1, stroke=0)
    canvas.setFillColor(BRAND_GREEN)
    canvas.rect(0, page_height - 1.72 * cm, page_width, .07 * cm, fill=1, stroke=0)

    logo_path = Path(__file__).resolve().parents[1] / "assets" / "logo.png"
    if logo_path.exists():
        try:
            logo = Image(str(logo_path))
            target_height = 1.05 * cm
            logo.drawHeight = target_height
            logo.drawWidth = logo.imageWidth * target_height / logo.imageHeight
            max_width = 3.4 * cm
            if logo.drawWidth > max_width:
                logo.drawWidth = max_width
                logo.drawHeight = logo.imageHeight * max_width / logo.imageWidth
            canvas.drawImage(
                str(logo_path), 1.1 * cm, page_height - 1.35 * cm,
                width=logo.drawWidth, height=logo.drawHeight, mask="auto",
            )
        except Exception:
            pass

    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 8.5)
    canvas.drawRightString(page_width - 1.1 * cm, page_height - 0.95 * cm, title_text[:72])
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.4)
    canvas.line(1.1 * cm, 1.35 * cm, page_width - 1.1 * cm, 1.35 * cm)
    canvas.setFillColor(MID_GREY)
    canvas.setFont("Helvetica", 7.5)
    canvas.drawString(1.1 * cm, 0.9 * cm, "Chumcred Consulting | Confidential")
    canvas.drawRightString(page_width - 1.1 * cm, 0.9 * cm, f"Page {doc.page}")
    canvas.restoreState()


def _pillar_chart(pillar_averages: Dict[str, float]) -> Optional[io.BytesIO]:
    if not pillar_averages:
        return None
    ordered = sorted(pillar_averages.items(), key=lambda item: item[1])
    labels = [name.title() for name, _ in ordered]
    values = [float(value) for _, value in ordered]
    fig, ax = plt.subplots(figsize=(7.4, max(2.3, 0.48 * len(labels))))
    ax.barh(labels, values, color=["#A83232" if v < 2 else "#B7791F" if v < 4 else "#087F79" for v in values], height=0.52)
    ax.set_xlim(0, 5.45)
    ax.set_xlabel("Score out of 5 | Fully assessed pillars")
    ax.set_xticks([0, 1, 2, 3, 4, 5])
    ax.grid(axis="x", linestyle="--", alpha=0.25)
    ax.set_axisbelow(True)
    for index, value in enumerate(values):
        ax.text(value + 0.08, index, f"{value:.2f}", va="center", fontsize=9)
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.tick_params(length=0, labelcolor="#475569")
    fig.tight_layout()
    output = io.BytesIO()
    fig.savefig(output, format="png", dpi=180, bbox_inches="tight")
    plt.close(fig)
    output.seek(0)
    return output


def _financial_chart(financial: Dict[str, Any]) -> Optional[io.BytesIO]:
    data = financial.get("data") or {}
    rev = data.get("rev")
    if not isinstance(rev, list) or len(rev) < 3 or any(value is None for value in rev[:3]):
        return None
    ebitda = data.get("ebitda") if isinstance(data.get("ebitda"), list) else []
    profit = data.get("profit") if isinstance(data.get("profit"), list) else []
    labels = ["Year -2", "Year -1", "Current year"]
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    ax.plot(labels, rev[:3], marker="o", linewidth=2.5, label="Revenue", color="#087F79")
    if len(ebitda) >= 3 and all(value is not None for value in ebitda[:3]):
        ax.plot(labels, ebitda[:3], marker="o", linewidth=2, label="EBITDA", color="#31577E")
    if len(profit) >= 3 and all(value is not None for value in profit[:3]):
        ax.plot(labels, profit[:3], marker="o", linewidth=2, label="Net profit", color="#B7791F")
    currency = str(financial.get("currency_code") or "Not specified")
    scale = str(financial.get("amount_scale") or "Not specified")
    basis = currency if currency not in ("Not specified", "Other") else "source unit"
    if scale != "Not specified":
        basis = f"{basis}, {scale.lower()}"
    ax.set_ylabel(f"Amount ({basis})")
    ax.grid(axis="y", linestyle="--", alpha=0.25)
    ax.legend(frameon=False, loc="best")
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.tick_params(length=0, labelcolor="#475569")
    fig.tight_layout()
    output = io.BytesIO()
    fig.savefig(output, format="png", dpi=180, bbox_inches="tight")
    plt.close(fig)
    output.seek(0)
    return output


def _financial_detail_chart(financial):
    data = financial.get("data") or {}; m = financial.get("metrics") or {}
    labels = ["Y-2", "Y-1", "Current"]
    fig, axes = plt.subplots(1, 3, figsize=(10.0, 3.3))
    currency, scale = financial.get("currency_code"), financial.get("amount_scale")
    basis = f"{currency} {scale}" if currency not in (None,"Not specified","Other") and scale not in (None,"Not specified") else "Source units"
    ax=axes[0]
    for key,label,color in [("ebitda_margin_series","EBITDA margin","#087F79"),("net_margin_series","Net margin","#B7791F")]:
        vals=m.get(key) or []
        if len(vals)==3 and any(v is not None for v in vals):
            ax.plot(labels,[100*v if v is not None else float('nan') for v in vals],marker='o',label=label,color=color)
    ax.set_title('Profitability margins',fontsize=10); ax.set_ylabel('%')
    if ax.lines: ax.legend(fontsize=7,frameon=False)
    else: ax.text(.5,.5,'Not available',ha='center',transform=ax.transAxes)
    for ax,title,items in [(axes[1],'Cash flow',[('Operating cash',data.get('ocf')),('CAPEX',data.get('capex')),('Free cash',m.get('free_cash_flow'))]),(axes[2],'Selected balances',[('Assets',data.get('assets')),('Equity',data.get('equity')),('Debt',data.get('debt')),('Current assets',data.get('current_assets')),('Current liabilities',data.get('current_liabilities'))])]:
        pairs=[(k,_to_float(v)) for k,v in items if _to_float(v) is not None]
        if pairs:
            ax.barh([k for k,v in pairs],[v for k,v in pairs],color='#31577E'); ax.invert_yaxis()
        else: ax.text(.5,.5,'Not available',ha='center',transform=ax.transAxes)
        ax.set_title(title,fontsize=10); ax.set_xlabel(basis,fontsize=7)
    for ax in axes:
        ax.tick_params(labelsize=7); ax.grid(axis='x',alpha=.15)
        for spine in ('top','right'): ax.spines[spine].set_visible(False)
    fig.tight_layout(pad=1.2); out=io.BytesIO(); fig.savefig(out,format='png',dpi=180); plt.close(fig); out.seek(0); return out


def _add_section(story: List[Any], title: str, styles: Dict[str, ParagraphStyle]) -> None:
    story.append(Paragraph(_paragraph_text(title), styles["h1"]))


def _build_roadmap(recommendations: Sequence[Dict[str, str]]) -> List[Dict[str, str]]:
    critical = [item for item in recommendations if item.get("timeline") == "Days 0-30"]
    moderate = [item for item in recommendations if item.get("timeline") == "Days 31-60"]
    later = [item for item in recommendations if item.get("timeline") == "Days 61-90"]
    later_focus = "; ".join(item.get("area", "") for item in later) or "Reassess and sustain validated improvements."

    immediate_focus = "; ".join(item.get("area", "") for item in critical) or "Validate the KPI baseline, confirm data completeness and assign executive owners."
    implementation_focus = "; ".join(item.get("area", "") for item in moderate) or "Implement agreed corrective actions and establish monthly performance tracking."

    return [
        {
            "period": "Days 0-30 | Diagnose and mobilise",
            "activities": f"Validate source data and scoring definitions; conduct root-cause reviews; assign accountable owners; agree baseline measures and intervention plans. Priority areas: {immediate_focus}",
            "owner": "CEO / Executive Management with relevant functional heads",
            "evidence_of_completion": "Validated baseline, documented root-cause findings, approved owners and dated action plans.",
        },
        {
            "period": "Days 31-60 | Implement and control",
            "activities": f"Implement corrective interventions; strengthen relevant operating controls; monitor leading indicators and report exceptions. Focus areas: {implementation_focus}",
            "owner": "Functional owners with Finance / Strategy oversight",
            "evidence_of_completion": "Interventions in progress, monthly KPI dashboard updated, material exceptions escalated.",
        },
        {
            "period": "Days 61-90 | Measure and institutionalise",
            "activities": f"Reassess affected KPIs using the same definitions; compare results with the validated baseline; confirm which interventions worked; revise or close actions; and present outcomes to management. Focus areas: {later_focus}",
            "owner": "Executive Management and KPI owners",
            "evidence_of_completion": "Updated KPI scores, documented outcome review, closed or re-baselined actions and next-quarter priorities.",
        },
    ]


# ---------------------------------------------------------------------------
# PDF assembly
# ---------------------------------------------------------------------------

def _metric_cards(items, styles):
    label = ParagraphStyle("MetricLabel", parent=styles["small"], textColor=BRAND_GREEN, fontName="Helvetica-Bold", fontSize=8.2, leading=10)
    value = ParagraphStyle("MetricValue", parent=styles["body"], fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=BRAND_DARK)
    cells = [[[_p(a, label), _p(b, value), _p(c, styles["small"])] for a,b,c in items]]
    width = A4[0] - 2 * 1.45 * cm - 12
    tbl = Table(cells, colWidths=[width/len(items)]*len(items), hAlign="LEFT")
    tbl.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),PALE_GREY), ("BOX",(0,0),(-1,-1),.5,BORDER),
        ("INNERGRID",(0,0),(-1,-1),.5,BORDER), ("TOPPADDING",(0,0),(-1,-1),12),
        ("BOTTOMPADDING",(0,0),(-1,-1),10), ("LEFTPADDING",(0,0),(-1,-1),10), ("VALIGN",(0,0),(-1,-1),"TOP")]))
    return tbl


def _notice(title, body, styles, warning=True):
    tbl = Table([[[_p(title, styles["h2"]), _p(body, styles["body"])]]], colWidths=[A4[0] - 2 * 1.45 * cm - 12], hAlign="LEFT", splitInRow=1)
    tbl.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#FFF3DC") if warning else PALE_GREEN),
        ("LINEBEFORE",(0,0),(0,-1),3,RISK_AMBER if warning else BRAND_GREEN), ("LEFTPADDING",(0,0),(-1,-1),12), ("TOPPADDING",(0,0),(-1,-1),8), ("BOTTOMPADDING",(0,0),(-1,-1),8)]))
    return tbl


def _narrative_flowables(text, styles):
    # Escape every model-authored span; only locally generated bold tags are allowed.
    result = []
    for line in str(text).splitlines():
        line = line.strip()
        if not line:
            continue
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            result.append(_p(heading.group(1).strip("* "), styles["h2"]))
            continue
        if line.startswith("**") and line.endswith("**") and line.count("**") == 2 and len(line) < 120:
            result.append(_p(line[2:-2], styles["h2"]))
            continue
        bullet = re.match(r"^[-*]\s+(.+)$", line)
        body = bullet.group(1) if bullet else line
        parts = re.split(r"(\*\*[^*]+\*\*)", body)
        markup = "".join("<b>" + html.escape(part[2:-2], quote=False) + "</b>" if part.startswith("**") and part.endswith("**") else html.escape(part, quote=False) for part in parts)
        result.append(Paragraph(("- " if bullet else "") + markup, styles["bullet"] if bullet else styles["body"]))
    return result


def _render_pdf(context: Dict[str, Any], brand_mode: str = "Chumcred") -> bytes:
    styles = _styles(brand_mode)
    review = context["review"]
    company = review.get("company_name") or "Company"
    industry = review.get("industry") or "Not specified"
    bhi = context.get("bhi")
    pillar_averages = context.get("pillar_averages") or {}
    kpi_rows = context.get("kpi_rows") or []
    financial = context.get("financial") or {"available": False}
    financial_ai = context.get("financial_ai") or {"insights": [], "alerts": []}
    recommendations = context.get("recommendations") or []
    risks = context.get("risks") or []

    buffer = io.BytesIO()
    doc = ExecutiveDocument(
        buffer,
        pagesize=A4,
        leftMargin=1.45 * cm,
        rightMargin=1.45 * cm,
        topMargin=2.15 * cm,
        bottomMargin=1.75 * cm,
        title=f"{company} - Executive Business Diagnostic Report",
        author="Chumcred Consulting",
        subject="Business health assessment, performance risks and management advisory",
    )

    story: List[Any] = []

    # Cover and live table of contents.
    story.append(Spacer(1, 1.2 * cm))
    cover_label = ParagraphStyle("CoverLabel", parent=styles["h2"], textColor=colors.white, fontSize=11)
    cover_banner = Table([[_p("CHUMCRED  /  STRATIQ INTELLIGENCE", cover_label)]], colWidths=[17.6*cm], hAlign="LEFT")
    cover_banner.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),BRAND_DARK),("LINEBELOW",(0,0),(-1,-1),3,BRAND_GREEN),("LEFTPADDING",(0,0),(-1,-1),12),("TOPPADDING",(0,0),(-1,-1),13),("BOTTOMPADDING",(0,0),(-1,-1),13)]))
    story.append(cover_banner)
    story.append(Spacer(1, .8 * cm))
    story.append(Paragraph("Executive Business<br/>Diagnostic &amp;<br/>Advisory Report", styles["title"]))
    story.append(Spacer(1, .8 * cm))
    story.append(_p(company, ParagraphStyle("CoverCompany", parent=styles["title"], fontSize=21, leading=26)))
    story.append(_p(f"{industry}  |  Review #{review.get('id')}", styles["subtitle"]))
    story.append(_p(f"Generated: {context.get('generated_at')}", styles["subtitle"]))
    if review.get("created_at"):
        story.append(_p(f"Review created: {review['created_at']}", styles["subtitle"]))
    story.append(Spacer(1, 1.2 * cm))
    story.append(_metric_cards([
        ("BUSINESS HEALTH", f"{_fmt_num(bhi, 2)} / 5", context.get("bhi_status", "Not available")),
        ("PILLAR COVERAGE", _fmt_percent(context.get("weighted_pillar_coverage_pct"), 1), "Configured weight assessed"),
        ("KPI COVERAGE", _fmt_percent(context.get("coverage_pct"), 1), "Configured KPI definitions"),
    ], styles))
    story.append(Spacer(1, 1.3 * cm))
    story.append(_p("Prepared for authorised management and board use. Evidence-led diagnostic; not an audit or assurance opinion.", styles["body"]))
    story.append(PageBreak())
    story.append(Paragraph("Report contents", styles["title"]))
    story.append(_p("Navigate the assessment, evidence, risk priorities and proposed management actions.", styles["body"]))
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("ContentsEntry", parent=styles["body"], fontSize=10.5, leading=23, leftIndent=0, rightIndent=24)]
    toc.dotsMinLevel = 0
    story.append(toc)
    story.append(PageBreak())

    # 2. Executive intelligence summary
    _add_section(story, "1. Executive Intelligence Summary", styles)
    if financial.get("warnings"):
        story.append(_notice("Financial reconciliation required", "Unresolved financial data-quality warnings affect profitability, returns and the financial contribution to the BHI. Treat these scores and apparent financial strengths as provisional; reconcile source statements before relying on them or setting targets.", styles))
    story.append(_p(context.get("executive_summary"), styles["body"]))
    story.append(Spacer(1, 0.2 * cm))

    summary_rows = [
        ["Business Health Index", f"{_fmt_num(bhi, 2)} / 5.00", "Assessment status", context.get("bhi_status", "Not available")],
        ["Overall classification", context.get("bhi_label", "Not available"), "Weighted pillar coverage", _fmt_percent(context.get("weighted_pillar_coverage_pct"), 1)],
        ["Scored KPIs", str(context.get("scored_kpi_count", 0)), "Defined KPIs", str(context.get("expected_kpi_count", 0))],
        ["Pillars fully assessed", f"{len(context.get('assessed_pillars') or [])} / {len(context.get('pillar_weights') or {})}", "KPI coverage", _fmt_percent(context.get("coverage_pct"), 1)],
        ["Priority weaknesses", str(len(context.get("weak_kpis", []))), "Strong KPIs", str(len(context.get("strong_kpis", [])))],
    ]
    summary_table = _table(["Measure", "Result", "Measure", "Result"], summary_rows, [4.0 * cm, 4.8 * cm, 4.0 * cm, 4.5 * cm], styles)
    story.append(_metric_cards([
        ("BUSINESS HEALTH", f"{_fmt_num(bhi, 2)} / 5", context.get("bhi_label", "Not available")),
        ("PRIORITY WEAKNESSES", str(len(context.get("weak_kpis", []))), "Scored KPIs at or below 2"),
        ("STRONG KPIs", str(len(context.get("strong_kpis", []))), "Scored KPIs at or above 4"),
    ], styles))
    story.append(Spacer(1, .25 * cm))
    story.append(summary_table)
    story.append(Spacer(1, 0.35 * cm))
    story.append(Paragraph("Management interpretation", styles["h2"]))
    story.append(_p(context.get("bhi_interpretation"), styles["body"]))

    if context.get("strong_kpis"):
        story.append(Paragraph("Relative strengths (financial results subject to reconciliation)" if financial.get("warnings") else "Relative strengths", styles["h2"]))
        for row in context["strong_kpis"][:3]:
            story.append(_bullet(
                f"{row['name']} ({row['pillar']}) scored {_fmt_num(row['score'], 1)}/5.0. "
                + ("Validate the source financial figures before treating this as a strength." if financial.get("warnings") and str(row.get("pillar", "")).upper() == "FINANCIAL" else "Management should understand and preserve the practices supporting this result."), styles
            ))
    if context.get("weak_kpis"):
        story.append(Paragraph("Immediate management attention", styles["h2"]))
        for row in context["weak_kpis"][:4]:
            story.append(_bullet(
                f"{row['name']} ({row['pillar']}) scored {_fmt_num(row['score'], 1)}/5.0 and should be included in the first corrective-action review.", styles
            ))

    # 3. Business health and pillar performance
    pillar_start = len(story)
    _add_section(story, "2. Business Health and Pillar Performance", styles)
    story.append(_p(
        "Pillar averages are the arithmetic mean of the valid scored KPIs assigned to each pillar. "
        "The Business Health Index is calculated using configured pillar weights normalised across assessed pillars only. "
        "Unassessed pillars are excluded from the BHI denominator and are not treated as zero performance.",
        styles["body"],
    ))
    pillar_rows = []
    configured_weights = context.get("pillar_weights") or {}
    pillar_status = context.get("pillar_status") or {}
    expected_counts = context.get("pillar_expected_kpi_counts") or {}
    valid_counts = context.get("pillar_valid_kpi_counts") or {}
    for pillar, weight in configured_weights.items():
        score = pillar_averages.get(pillar)
        status = pillar_status.get(pillar, "NOT_ASSESSED")
        count = valid_counts.get(pillar, 0)
        expected_count = expected_counts.get(pillar, 0)
        if status == "ASSESSED" and score is not None:
            band, interpretation = _score_band(score)
            score_text = f"{score:.2f}/5.00"
            management_text = f"{band}: {interpretation}"
        elif status == "PARTIALLY_ASSESSED" and score is not None:
            score_text = f"Indicative {score:.2f}/5.00"
            management_text = f"Partial evidence only ({count}/{expected_count} configured KPIs); excluded from BHI until complete."
        elif status == "UNCONFIGURED":
            score_text = "Not assessed"
            management_text = "No KPI definitions are configured for this pillar."
        else:
            score_text = "Not assessed"
            management_text = "No valid scored KPI is available for this pillar."
        pillar_rows.append([pillar.title(), f"{weight * 100.0:.1f}%", score_text, f"{count}/{expected_count}", management_text])
    if pillar_rows:
        story.append(_table(
            ["Pillar", "Configured weight", "Average score", "KPIs", "Management interpretation"],
            pillar_rows,
            [2.5 * cm, 2.4 * cm, 2.4 * cm, 1.0 * cm, 8.7 * cm],
            styles,
            font_size=7.0,
        ))
        if len(pillar_rows) <= 8:
            story[pillar_start:] = [KeepTogether(story[pillar_start:])]
        story.append(Spacer(1, 0.35 * cm))
        chart = _pillar_chart(context.get("assessed_pillar_averages") or {})
        if chart:
            story.append(Image(chart, width=16.8 * cm, height=5.9 * cm, kind="proportional"))
    else:
        story.append(_p("No configured pillar weights are available for this review.", styles["body"]))

    if context.get("bhi_status") == "PROVISIONAL":
        outstanding = ", ".join(context.get("unassessed_pillars") or []) or "one or more configured pillars"
        story.append(_p(
            f"Provisional assessment: {context.get('weighted_pillar_coverage_pct', 0):.1f}% of configured pillar weight is assessed. "
            f"Outstanding pillar(s): {outstanding}. The BHI is normalised over assessed pillar weights only.",
            styles["small"],
        ))

    for warning in context.get("scoring_warnings") or []:
        story.append(_bullet(f"Scoring reconciliation: {warning}", styles))

    story.append(Paragraph("Pillar-by-pillar diagnostic observations", styles["h2"]))
    for pillar, weight in configured_weights.items():
        score = pillar_averages.get(pillar)
        status = pillar_status.get(pillar, "NOT_ASSESSED")
        valid_count = valid_counts.get(pillar, 0)
        expected_count = expected_counts.get(pillar, 0)
        related = [row for row in kpi_rows if row["pillar"] == pillar and _to_float(row.get("score")) is not None]
        drivers = ", ".join(
            f"{row['name']} ({_fmt_num(row['score'], 1)}/5)" for row in related
        ) or "No individual KPI score is available."
        if status == "UNASSESSED" or status == "NOT_ASSESSED" or status == "UNCONFIGURED":
            story.append(_bullet(
                f"{pillar.title()}: not assessed. The configured weight is {weight * 100.0:.1f}%; "
                f"{expected_count} KPI definition(s) are configured and {valid_count} have valid scores. No performance conclusion is drawn.",
                styles,
            ))
        elif status == "PARTIALLY_ASSESSED":
            story.append(_bullet(
                f"{pillar.title()}: partial indicative average {score:.2f}/5.00 based on {valid_count} of {expected_count} configured KPIs. "
                f"This partial result is excluded from the BHI and weighted coverage until all configured KPIs are valid. Evidence: {drivers}.",
                styles,
            ))
        else:
            band, interpretation = _score_band(score)
            story.append(_bullet(
                f"{pillar.title()}: {score:.2f}/5.00 ({band}). {interpretation} Recorded KPI evidence: {drivers}.", styles
            ))

    # 4. KPI scorecard
    kpi_start = len(story)
    _add_section(story, "3. Detailed KPI Performance Scorecard", styles)
    story.append(_p(
        "This scorecard connects each recorded KPI result to its pillar, underlying input value where supplied, "
        "configured scoring direction and score-band interpretation. Missing or invalid values are shown as not assessed, not as zero. A score is a screening signal and does not establish root cause.",
        styles["body"],
    ))
    kpi_table_rows = []
    for row in kpi_rows:
        band, interpretation = _score_band(row.get("score"))
        kpi_table_rows.append([
            row["name"],
            row["pillar"].title(),
            _format_kpi_value(row.get("value"), row.get("unit")),
            _fmt_num(row.get("score"), 1) if row.get("score") is not None else "Not scored",
            (band if row.get("score") is not None else "Not assessed"),
            row.get("direction", "Not specified").replace("_", " ").title(),
        ])
    if kpi_table_rows:
        story.append(_table(
            ["KPI", "Pillar", "Recorded value", "Score", "Assessment", "Scoring direction"],
            kpi_table_rows,
            [4.0 * cm, 2.3 * cm, 2.6 * cm, 1.4 * cm, 2.6 * cm, 3.8 * cm],
            styles,
            font_size=6.9,
        ))
        story.append(Spacer(1, 0.3 * cm))
        if len(kpi_table_rows) <= 8:
            story[kpi_start:] = [KeepTogether(story[kpi_start:])]
        for row in sorted(kpi_rows, key=lambda item: (_to_float(item.get("score")) if _to_float(item.get("score")) is not None else 99)):
            band, interpretation = _score_band(row.get("score"))
            story.append(Paragraph(_paragraph_text(f"{row['name']} - {band}"), styles["h2"]))
            value_text = _format_kpi_value(row.get("value"), row.get("unit"))
            if row.get("score") is None:
                status_text = row.get("reason") or "No valid KPI score is available."
                score_text = "Not assessed"
            else:
                status_text = interpretation
                score_text = f"{_fmt_num(row.get('score'), 1)}/5.0"
            story.append(_p(
                f"Pillar: {row['pillar'].title()}. Recorded value: {value_text}. "
                f"Score: {score_text}. {status_text} "
                f"Scoring direction in the configured KPI definition: {row.get('direction', 'not specified').replace('_', ' ')}.",
                styles["body"],
            ))
    else:
        story.append(_p("No scored KPI results were found for this review. Complete Data Input and Scoring before generating a diagnostic report.", styles["body"]))

    # 5. Financial analysis
    _add_section(story, "4. Financial Health and Intelligence", styles)
    if financial.get("available") and financial.get("data"):
        data = financial.get("data") or {}
        metrics = financial.get("metrics") or {}
        rev = data.get("rev") if isinstance(data.get("rev"), list) else []
        ebitda = data.get("ebitda") if isinstance(data.get("ebitda"), list) else []
        profit = data.get("profit") if isinstance(data.get("profit"), list) else []
        currency_code = financial.get("currency_code") or "Not specified"
        amount_scale = financial.get("amount_scale") or "Not specified"
        basis_text = f"Currency: {currency_code}; amount scale: {amount_scale}."
        unit = f"{currency_code} {amount_scale}" if currency_code not in ("Not specified", "Other") and amount_scale != "Not specified" else "source units"
        story.append(_p(basis_text, styles["small"]))
        if financial.get("warnings"):
            story.append(_notice("Reconciliation required", "The supplied financial values have unresolved validation warnings. Treat profitability, returns and the financial component of the business health assessment as provisional pending source reconciliation.", styles))
        if len(rev) >= 3 and len(ebitda) >= 3 and len(profit) >= 3 and all(value is not None for value in rev[:3] + ebitda[:3] + profit[:3]):
            financial_rows = []
            for index, year_label in enumerate(("Year -2", "Year -1", "Current year")):
                financial_rows.append([
                    year_label,
                    _fmt_money(rev[index], currency_code=currency_code),
                    _fmt_money(ebitda[index], currency_code=currency_code),
                    _fmt_money(profit[index], currency_code=currency_code),
                ])
            story.append(_table(
                ["Period", f"Revenue ({unit})", f"EBITDA ({unit})", f"Net profit ({unit})"],
                financial_rows,
                [3.0 * cm, 5.0 * cm, 5.0 * cm, 5.0 * cm],
                styles,
                font_size=7.4,
            ))
            story.append(Spacer(1, 0.25 * cm))
            chart = _financial_chart(financial)
            if chart:
                story.append(Image(chart, width=16.5 * cm, height=6.1 * cm, kind="proportional"))

        ratio_rows = []
        metric_labels = [
            ("rev_growth_y1", "Revenue growth - Year -1", "percent"),
            ("rev_growth_y2", "Revenue growth - current year", "percent"),
            ("rev_cagr", "Revenue CAGR (two-year period)", "percent"),
            ("ebitda_margin", "EBITDA margin", "percent"),
            ("net_margin", "Net profit margin", "percent"),
            ("roa", "Return on assets", "percent"),
            ("roe", "Return on equity", "percent"),
            ("current_ratio", "Current ratio", "multiple"),
            ("debt_ratio", "Debt-to-assets ratio", "percent"),
            ("free_cash_flow", f"Free cash flow ({unit})", "money"),
        ]
        for key, label, kind in metric_labels:
            value = metrics.get(key)
            if value is None:
                continue
            if kind == "percent":
                display = _fmt_percent(value * 100.0)
            elif kind == "money":
                display = _fmt_money(value, currency_code=currency_code)
            else:
                display = f"{_fmt_num(value, 2)}x"
            ratio_rows.append([label, display])
        if ratio_rows:
            story.append(Paragraph("Financial ratio and trend indicators", styles["h2"]))
            story.append(_table(["Indicator", "Calculated result"], ratio_rows, [10.5 * cm, 7.5 * cm], styles))
        else:
            story.append(_p("Financial statement data was present, but the supplied fields were insufficient to calculate the full three-year ratio set.", styles["body"]))
        story.append(KeepTogether([_p("Profitability, cash flow and balance sheet profile", styles["h2"]), Image(_financial_detail_chart(financial), width=17.5*cm, height=5.8*cm, kind="proportional"), _p("Selected balances are not additive. Amounts follow the supplied reporting basis.", styles["small"])]))
        observations = financial.get("observations") or []
        if observations:
            story.append(Paragraph("Financial interpretation and management implications", styles["h2"]))
            for observation in observations:
                story.append(_bullet(observation, styles))
        warnings = financial.get("warnings") or []
        if warnings:
            story.append(Paragraph("Financial statement validation and reconciliation", styles["h2"]))
            for warning in warnings:
                story.append(_bullet(warning, styles))
        missing_fields = financial.get("missing_fields") or []
        if missing_fields:
            story.append(_p("Fields not supplied: " + "; ".join(missing_fields), styles["small"]))
    else:
        story.append(_p(
            "No saved financial statement payload was found for this review. The financial pillar's KPI scores remain part of the business health assessment, "
            "but detailed three-year income statement, balance sheet, liquidity, leverage and cash-flow analysis cannot be reported from the available records.",
            styles["body"],
        ))

    # Recompute current rule-based findings; never request external AI during an export.
    story.append(Paragraph("Financial findings and saved advisory commentary", styles["h2"]))
    if financial.get("available"):
        from core.finance_advisor import generate_finance_insights
        from core.finance_alerts import generate_finance_alerts
        current = analyze_financials(financial["data"])
        findings = generate_finance_insights(current, allow_ai=False).get("rule_insights", [])
        for item in findings:
            story.append(_bullet(item, styles))
        alerts = generate_finance_alerts(current)
    else:
        current, alerts = {}, []
        story.append(_p("No current financial analysis is available.", styles["body"]))
    narrative = financial_ai.get("ai_analysis")
    status = financial_ai.get("ai_status")
    if status == "generated" and isinstance(narrative, str) and narrative.strip():
        saved_metrics = financial_ai.get("metrics")
        if not isinstance(saved_metrics, dict) or not saved_metrics or not current:
            story.append(_notice("Unverified saved commentary", "Saved commentary is available, but its alignment with current financial figures cannot be verified. Refresh the financial analysis before relying on it.", styles))
        elif saved_metrics != current.get("metrics") or financial_ai.get("data_quality_warnings", []) != current.get("data_quality_warnings", []):
            story.append(_notice("Outdated saved commentary", "The saved metrics or warnings differ from the current analysis. Commentary is withheld until the Financial Analyzer is refreshed.", styles))
            narrative = None
        else:
            story.append(_p("Saved AI commentary: recorded metrics and warnings match the current calculation. This does not establish full source provenance or confirm root causes.", styles["small"]))
        if narrative:
            story.extend(_narrative_flowables(narrative, styles))
    else:
        story.append(_p("No verifiable successful saved AI commentary is available. Current rule-based findings remain separate.", styles["body"]))
    if alerts:
        story.append(Paragraph("Current financial risk signals", styles["h2"]))
        story.append(_table(["Alert level", "Current financial alert"], alerts, [3 * cm, 15 * cm], styles))
    else:
        story.append(_p("No configured current financial alert was identified from the available inputs; this is not assurance of financial stability.", styles["small"]))
    # Continue with the reference comparison on the next available space.

    # 6. Benchmark reference comparison
    _add_section(story, "5. Configured Reference Comparison", styles)
    if context.get("bhi_status") != "FINAL":
        story.append(_p("Overall BHI comparison is omitted because assessment coverage is incomplete. Only fully assessed pillars are compared.", styles["small"]))
    if context.get("benchmarks"):
        benchmark_rows = []
        for item in context["benchmarks"]:
            benchmark_rows.append([
                item.get("metric", ""),
                _fmt_num(item.get("your_score"), 2),
                _fmt_num(item.get("industry_median"), 2),
                _fmt_num(item.get("gap"), 2),
                str(item.get("status", "")).replace("Median", "Reference"),
            ])
        story.append(_table(
            ["Measure", "Review score", "Configured reference", "Gap", "Position"],
            benchmark_rows,
            [4.0 * cm, 2.7 * cm, 3.7 * cm, 2.0 * cm, 5.6 * cm],
            styles,
        ))
        story.append(Spacer(1, 0.25 * cm))
        story.append(_p(
            "Important benchmark limitation: the current application contains configured reference scores for selected industries. "
            "The source, sample size, observation period and geographic coverage of these reference values have not been independently documented in this report. "
            "They are therefore presented as indicative internal reference points, not verified peer-group or market benchmarks. "
            "Management should validate benchmark provenance before using them for external comparisons or board commitments.",
            styles["small"],
        ))
    else:
        story.append(_p(
            f"No configured reference comparison is available for the selected industry ({industry}). "
            "No external peer data was supplied, so this report does not manufacture a sector benchmark.",
            styles["body"],
        ))

    # 7. SWOT
    _add_section(story, "6. Evidence-Based SWOT Assessment", styles)
    swot = context.get("swot") or {}
    swot_blocks = [
        ("Strengths", swot.get("strengths", [])),
        ("Weaknesses", swot.get("weaknesses", [])),
        ("Opportunities", swot.get("opportunities", [])),
        ("Internal exposures", swot.get("internal_exposures", [])),
    ]
    for label, items in swot_blocks:
        story.append(Paragraph(_paragraph_text(label), styles["h2"]))
        for item in items:
            story.append(_bullet(item, styles))
    story.append(Paragraph("External threats and market context", styles["h2"]))
    story.append(_bullet(swot.get("external_threat_note"), styles))
    story.append(_p(
        "This SWOT is derived from the KPI scores and available assessment records. It is not a substitute for a separately evidenced market, "
        "competitor, regulatory, customer research or operating-environment assessment.",
        styles["small"],
    ))

    # 8. Risk register
    _add_section(story, "7. Business Risk Register", styles)
    if risks:
        risk_rows = []
        for risk in risks:
            risk_rows.append([
                risk["severity"],
                risk["risk"],
                risk["evidence"],
                risk["potential_impact"],
                risk["owner"],
            ])
        story.append(_table(
            ["Priority", "Risk signal", "Evidence", "Potential impact", "Suggested owner"],
            risk_rows,
            [1.8 * cm, 4.1 * cm, 3.1 * cm, 5.0 * cm, 4.0 * cm],
            styles,
            font_size=6.8,
        ))
    else:
        story.append(_p("No KPI score below 3.5/5.0 was found in the saved assessment. Continue routine monitoring and validate the completeness of the KPI inputs.", styles["body"]))
    story.append(Spacer(1, 0.3 * cm))
    story.append(_p(
        "Risk ratings in this register are prioritisation signals derived from the KPI score bands. They are not a formal enterprise risk assessment, "
        "and no probability, monetary loss estimate or confirmed root cause is inferred where the underlying evidence is unavailable.",
        styles["small"],
    ))
    # Continue with the root-cause agenda on the same page where space permits.

    # 9. Root-cause investigation agenda
    investigation_start = len(story)
    _add_section(story, "8. Root-Cause Investigation Agenda", styles)
    story.append(_p(
        "The assessment identifies where performance is weak; it does not establish why. The questions and evidence below are a structured investigation agenda. "
        "They are not findings about the company's actual operating conditions.",
        styles["body"],
    ))
    investigation_rows = []
    for item in context.get("investigations") or []:
        investigation_rows.append([
            item["area"],
            item["score"],
            item["questions"],
            item["evidence"],
            item["owner"],
        ])
    if investigation_rows:
        story.append(_table(
            ["KPI / area", "Score", "Questions to validate", "Evidence to collect", "Proposed owner"],
            investigation_rows,
            [2.4 * cm, 1.4 * cm, 5.1 * cm, 5.4 * cm, 3.7 * cm],
            styles,
            font_size=6.6,
        ))
    else:
        story.append(_p("No KPI at or below 3.0/5.0 requires a dedicated root-cause investigation based on the saved scores.", styles["body"]))

    if 0 < len(investigation_rows) <= 4:
        story[investigation_start:] = [KeepTogether(story[investigation_start:])]

    # 10. Strategic recommendations
    _add_section(story, "9. Strategic Recommendations and Management Priorities", styles)
    if recommendations:
        recommendation_rows = []
        for item in recommendations:
            recommendation_rows.append([
                item.get("priority", ""),
                item.get("area", ""),
                item.get("action", ""),
                item.get("owner", ""),
                item.get("timeline", ""),
            ])
        story.append(_table(
            ["Priority", "Performance area", "Recommended intervention", "Proposed owner", "Timing"],
            recommendation_rows,
            [1.8 * cm, 3.0 * cm, 7.8 * cm, 3.5 * cm, 1.9 * cm],
            styles,
            font_size=6.8,
        ))
        story.append(Spacer(1, 0.25 * cm))
        story.append(Paragraph("Proposed measures of success", styles["h2"]))
        for item in recommendations:
            story.append(_bullet(f"{item.get('area')}: {item.get('proposed_measure')}", styles))
    else:
        story.append(_p("No specific recommendation could be generated because no scored KPI results were available.", styles["body"]))

    # 11. 30-60-90 roadmap
    roadmap_start = len(story)
    _add_section(story, "10. 30-60-90 Day Management Implementation Roadmap", styles)
    roadmap_rows = []
    for item in _build_roadmap(recommendations):
        roadmap_rows.append([
            item["period"],
            item["activities"],
            item["owner"],
            item["evidence_of_completion"],
        ])
    for index, (period, activities, owner, evidence) in enumerate(roadmap_rows):
        block = [
            _p(period, styles["h2"]), _p(activities, styles["body"]),
            _p(f"Proposed owner: {owner}", styles["small"]),
            _notice("Evidence of completion", evidence, styles, warning=False),
        ]
        if index == 0:
            story[roadmap_start:] = [KeepTogether(story[roadmap_start:] + block)]
        else:
            story.append(KeepTogether(block))
    story.append(Spacer(1, 0.3 * cm))
    story.append(_p(
        "The roadmap is a proposed management sequence, not a statement that the actions have already been approved or completed. "
        "Management should confirm owners, resources, dependencies and targets before implementation.",
        styles["small"],
    ))

    # 12. Methodology and data limitations
    _add_section(story, "11. Methodology, Data Coverage and Limitations", styles)
    methodology = [
        "KPI scores are recalculated from the selected review's current saved KPI inputs using the authoritative scoring engine and configured KPI definitions. Saved score rows are used as a reconciliation reference, not as an alternative scoring authority.",
        "KPI scoring bands use explicit continuous inclusive/exclusive boundaries. Missing, non-finite, invalid or uncovered values are reported as not assessed; they are not converted to zero.",
        "Pillar averages are the arithmetic mean of valid scored KPIs assigned to each pillar. A pillar qualifies as fully assessed for BHI only when every KPI configured for that pillar has a valid score; partial pillar averages may be shown for diagnosis but are excluded from BHI.",
        "The permanent Business Health Index methodology is the configured-weighted average of fully assessed pillar scores, divided by the sum of configured weights for fully assessed pillars. Weights for partially assessed and unassessed pillars are excluded from the denominator and are not treated as zero performance.",
        "Weighted pillar coverage is the sum of configured weights for assessed pillars divided by the total configured pillar weights. The BHI is labelled provisional whenever weighted pillar coverage is below 100 percent or a configured pillar remains unassessed.",
        "KPI classifications and recommendations are based on configured KPI definitions and scoring bands. A low score identifies a performance signal but does not prove its root cause.",
        "Financial ratios and financial validation warnings are produced by the same financial calculation engine used by the Financial Analyzer. Undefined ratios remain unavailable rather than being reported as zero.",
        "Financial currency and amount scale are shown only when explicitly recorded in the Financial Analyzer source payload; the report does not infer them from company location.",
        "AI commentary is identified as generated only when a successful AI response is recorded. Provider failures are not presented as AI analysis; rules-based findings remain separately identified.",
        "Benchmark comparisons are shown only where the application has a configured industry reference. Current configured references are not represented as externally verified market data.",
    ]
    for item in methodology:
        story.append(_bullet(item, styles))

    story.append(Paragraph("Data coverage snapshot", styles["h2"]))
    coverage_rows = [
        ["KPI definitions configured", str(context.get("expected_kpi_count", 0))],
        ["KPI results available", str(context.get("scored_kpi_count", 0))],
        ["KPI coverage", _fmt_percent(context.get("coverage_pct"), 1)],
        ["Pillars fully assessed", f"{len(context.get('assessed_pillars') or [])} / {len(context.get('pillar_weights') or {})}"],
        ["Partially assessed pillars", str(len(context.get("partially_assessed_pillars") or []))],
        ["Weighted pillar coverage", _fmt_percent(context.get("weighted_pillar_coverage_pct"), 1)],
        ["BHI status", str(context.get("bhi_status", "Not available"))],
        ["Unassessed pillars", ", ".join(context.get("unassessed_pillars") or []) or "None"],
        ["Financial statement payload", "Available" if financial.get("available") else "Not available"],
        ["Financial currency / scale", f"{financial.get('currency_code', 'Not specified')} / {financial.get('amount_scale', 'Not specified')}"],
        ["Financial AI status", str(financial_ai.get("ai_status") or "Not recorded")],
        ["Saved Financial Analyzer insights", str(len(financial_ai.get("insights") or []))],
        ["Saved financial risk alerts", str(len(financial_ai.get("alerts") or []))],
        ["External market / competitor evidence", "Not supplied"],
    ]
    story.append(_table(["Data element", "Status / count"], coverage_rows, [9.0 * cm, 9.0 * cm], styles))
    story.append(Spacer(1, 0.3 * cm))
    story.append(_p(
        "Where data is absent, this report states the limitation rather than inventing a result. "
        "Management should validate source data, reporting period, metric definitions and ownership before relying on the report for material decisions.",
        styles["body"],
    ))

    story.append(Spacer(1, 0.5 * cm))
    story.append(Paragraph("Management conclusion", styles["h2"]))
    story.append(_p(
        f"For {company}, the immediate management task is to protect the areas that are performing well, "
        "validate the causes of weaker KPI results, and execute the proposed 90-day improvement roadmap. "
        "The next assessment should use the same KPI definitions and source-data standards so that movement in the BHI and pillar scores is comparable.",
        styles["body"],
    ))
    decision_start = len(story)
    story.append(Paragraph("Management decisions requested", styles["h2"]))
    decisions = [
        "Confirm an executive sponsor and accountable functional owner for every critical or high-priority KPI.",
        "Authorise the first 30-day root-cause review and access to the source data identified in the investigation agenda.",
        "Require monthly reporting against the agreed interventions and a formal re-assessment at day 90.",
        "Commission a separately sourced industry benchmark or market review before using external peer comparisons for board commitments.",
    ]
    for decision in decisions:
        story.append(_bullet(decision, styles))

    story[decision_start:] = [KeepTogether(story[decision_start:])]

    def page_callback(canvas, doc_):
        _draw_header_footer(canvas, doc_, brand_mode, "EXECUTIVE BUSINESS DIAGNOSTIC REPORT")

    doc.multiBuild(story, onFirstPage=page_callback, onLaterPages=page_callback)
    result = buffer.getvalue()
    buffer.close()
    return result


# ---------------------------------------------------------------------------
# Public API (preserves the existing dashboard function signature)
# ---------------------------------------------------------------------------

def export_report_to_pdf(review_id: int, brand_mode: str = "Chumcred") -> bytes:
    """Return the expanded board-ready PDF for one saved review."""
    context = build_report_context(int(review_id))
    return _render_pdf(context, brand_mode=brand_mode)


def save_financial_ai_report(review_id: int, content: str) -> None:
    """Backward-compatible wrapper; stores content in the canonical ai_reports table."""
    try:
        from db.repository import save_ai_report
        save_ai_report(int(review_id), "financial_analyzer", {"insights": [content or ""], "alerts": []})
    except Exception:
        return


def load_financial_ai_report(review_id: int) -> str:
    """Backward-compatible wrapper around the canonical Financial Analyzer report."""
    try:
        payload = _normalise_ai_payload(load_ai_report(int(review_id), "financial_analyzer") or {})
        parts = [str(item) for item in payload.get("insights", []) if str(item).strip()]
        for item in payload.get("alerts", []):
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                parts.append(f"[{item[0]}] {item[1]}")
            elif isinstance(item, dict):
                parts.append(f"[{item.get('level', 'INFO')}] {item.get('message', '')}")
            else:
                parts.append(str(item))
        return "\n".join(parts)
    except Exception:
        return ""
