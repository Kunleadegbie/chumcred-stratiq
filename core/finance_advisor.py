"""Rules-based financial interpretation with an optional AI narrative layer."""

from __future__ import annotations

from typing import Any, Dict, List

from core.gpt_engine import generate_gpt_response


def _value(results: dict, key: str):
    value = (results or {}).get(key)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _pct(value):
    return "Not available" if value is None else f"{value * 100.0:.2f}%"


def build_prompt(results: dict, rule_insights: List[str]) -> str:
    results = results or {}
    return f"""You are preparing financial commentary for an executive management report.

Use only the financial evidence below. Do not invent a currency, reporting year,
industry benchmark, root cause, or cash-flow coverage measure. Percentage ratios
are stored internally as decimal fractions and are displayed here as percentages.

Financial indicators:
- Revenue growth, earlier period: {_pct(_value(results, 'rev_growth_y1'))}
- Revenue growth, latest period: {_pct(_value(results, 'rev_growth_y2'))}
- Revenue CAGR: {_pct(_value(results, 'rev_cagr'))}
- EBITDA margin, latest period: {_pct(_value(results, 'ebitda_margin'))}
- Net profit margin, latest period: {_pct(_value(results, 'net_margin'))}
- Return on assets: {_pct(_value(results, 'roa'))}
- Return on equity: {_pct(_value(results, 'roe'))}
- Debt-to-assets ratio: {_pct(_value(results, 'debt_ratio'))}
- Current ratio: {(_value(results, 'current_ratio') if _value(results, 'current_ratio') is not None else 'Not available')}x
- Free cash flow: {(_value(results, 'free_cash_flow') if _value(results, 'free_cash_flow') is not None else 'Not available')} in the supplied monetary unit

Rule-based findings:
{chr(10).join('- ' + item for item in rule_insights) if rule_insights else '- No rule-based findings supplied.'}

Data-quality and reconciliation warnings:
{chr(10).join('- ' + str(item) for item in (results.get('data_quality_warnings') or [])) or '- None recorded.'}

Prepare:
1. A concise executive interpretation of the observed financial position.
2. Material financial risks and trends supported by the figures.
3. Opportunities for management investigation, clearly labelled as hypotheses.
4. Practical recommendations with measurable follow-up evidence.

Do not describe the company as financially stable solely because no threshold was breached.
Do not claim a root cause without evidence. Identify any important limitations.
"""


def generate_finance_insights(results: Dict[str, Any], *, allow_ai: bool = True) -> Dict[str, Any]:
    results = results or {}
    rule_insights: List[str] = []

    ebitda_margin = _value(results, "ebitda_margin")
    debt_ratio = _value(results, "debt_ratio")
    current_ratio = _value(results, "current_ratio")
    rev_cagr = _value(results, "rev_cagr")
    net_margin = _value(results, "net_margin")

    if ebitda_margin is not None and ebitda_margin < 0.10:
        rule_insights.append("Latest EBITDA margin is below 10%; investigate operating profitability and cost drivers.")
    if debt_ratio is not None and debt_ratio > 0.70:
        rule_insights.append("Debt exceeds 70% of the supplied asset value; review leverage, maturities and debt-service capacity.")
    if current_ratio is not None and current_ratio < 1.20:
        rule_insights.append("Current ratio is below 1.20x; review working-capital timing and near-term obligations.")
    if rev_cagr is not None and rev_cagr < 0.05:
        rule_insights.append("Two-year revenue CAGR is below 5%; investigate growth drivers and market conditions.")
    if net_margin is not None and net_margin < 0:
        rule_insights.append("Latest net profit margin is negative; reconcile operating performance, finance costs, tax and non-operating items.")

    margin_series = results.get("ebitda_margin_series") or []
    valid_margins = [float(x) for x in margin_series if x is not None]
    if len(valid_margins) >= 2 and valid_margins[-1] < valid_margins[0]:
        rule_insights.append(
            f"EBITDA margin declined by {(valid_margins[0] - valid_margins[-1]) * 100.0:.2f} percentage points across the supplied periods."
        )

    growth_earlier = _value(results, "rev_growth_y1")
    growth_latest = _value(results, "rev_growth_y2")
    if growth_earlier is not None and growth_latest is not None and growth_latest < growth_earlier:
        rule_insights.append(
            f"Revenue growth decelerated from {growth_earlier * 100.0:.2f}% to {growth_latest * 100.0:.2f}% across the two latest growth periods."
        )

    warnings = list(results.get("data_quality_warnings") or results.get("warnings") or [])
    if warnings:
        rule_insights.append(f"{len(warnings)} financial data-quality or reconciliation warning(s) require management review.")
    if not rule_insights:
        rule_insights.append(
            "No configured financial threshold breach was identified in the available indicators; this is not, by itself, evidence of overall financial stability."
        )

    ai_text = generate_gpt_response(build_prompt(results, rule_insights)) if allow_ai else None
    ai_status = ("generated" if ai_text else "unavailable") if allow_ai else "not_run"

    display_insights = ["Rule-based findings: " + "; ".join(rule_insights)]
    if ai_text:
        display_insights.append("AI-generated commentary: " + ai_text)
    elif not allow_ai:
        display_insights.append(
            "AI commentary was not run because the three-year income statement is incomplete. Complete the source inputs before requesting AI interpretation."
        )
    else:
        display_insights.append(
            "AI commentary was not generated because the AI service was unavailable or not configured. Rule-based findings are shown separately."
        )

    return {
        "insights": display_insights,
        "rule_insights": rule_insights,
        "ai_analysis": ai_text,
        "ai_status": ai_status,
    }
