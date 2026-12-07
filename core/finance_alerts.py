"""Financial risk and data-quality alerts."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def _number(results: dict, key: str):
    value = (results or {}).get(key)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def generate_finance_alerts(results: Dict[str, Any]) -> List[Tuple[str, str]]:
    results = results or {}
    alerts: List[Tuple[str, str]] = []

    rev_cagr = _number(results, "rev_cagr")
    ebitda_margin = _number(results, "ebitda_margin")
    current_ratio = _number(results, "current_ratio")
    debt_ratio = _number(results, "debt_ratio")
    free_cash_flow = _number(results, "free_cash_flow")

    if rev_cagr is not None and rev_cagr < 0:
        alerts.append(("CRITICAL", "Revenue contracted over the supplied two-year period."))
    if ebitda_margin is not None and ebitda_margin < 0.10:
        alerts.append(("HIGH", "Latest EBITDA margin is below 10%; investigate operating profitability."))
    if current_ratio is not None and current_ratio < 1.0:
        alerts.append(("CRITICAL", "Current assets are below current liabilities based on the supplied figures."))
    if debt_ratio is not None and debt_ratio > 0.65:
        alerts.append(("HIGH", "Debt exceeds 65% of the supplied asset value; review leverage and debt-service capacity."))
    if free_cash_flow is not None and free_cash_flow < 0:
        alerts.append(("MEDIUM", "Calculated free cash flow is negative (operating cash flow less capital expenditure)."))

    margins = results.get("ebitda_margin_series") or []
    valid_margins = [float(value) for value in margins if value is not None]
    if len(valid_margins) >= 2 and valid_margins[-1] < valid_margins[0]:
        decline = (valid_margins[0] - valid_margins[-1]) * 100.0
        alerts.append(("MEDIUM", f"EBITDA margin declined by {decline:.2f} percentage points across the supplied periods."))

    growth_earlier = _number(results, "rev_growth_y1")
    growth_latest = _number(results, "rev_growth_y2")
    if growth_earlier is not None and growth_latest is not None and growth_latest < growth_earlier:
        alerts.append(("MEDIUM", "Revenue growth decelerated between the two latest growth periods."))

    for warning in (results.get("data_quality_warnings") or results.get("warnings") or []):
        alerts.append(("REVIEW", str(warning)))

    return alerts
