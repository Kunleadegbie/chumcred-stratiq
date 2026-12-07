"""Validated three-year financial analysis for Chumcred StratIQ.

Ratio outputs (margins, growth, ROA, ROE and debt ratio) are decimal
fractions. Presentation layers must multiply them by 100 to display percent.
Missing or undefined values remain None; they are never substituted with zero.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _series(data: dict, key: str) -> List[Optional[float]]:
    raw = data.get(key)
    if not isinstance(raw, (list, tuple)):
        raw = []
    values = [_number(value) for value in list(raw)[:3]]
    return (values + [None, None, None])[:3]


def _ratio(numerator: Any, denominator: Any) -> Optional[float]:
    n = _number(numerator)
    d = _number(denominator)
    if n is None or d is None or d == 0:
        return None
    return n / d


def _positive_denominator_ratio(numerator: Any, denominator: Any) -> Optional[float]:
    n = _number(numerator)
    d = _number(denominator)
    if n is None or d is None or d <= 0:
        return None
    return n / d


def calc_cagr(start: Any, end: Any, years: int = 2) -> Optional[float]:
    start_value = _number(start)
    end_value = _number(end)
    if start_value is None or end_value is None or start_value <= 0 or end_value < 0 or years <= 0:
        return None
    return (end_value / start_value) ** (1 / years) - 1


def analyze_financials(data: dict) -> Dict[str, Any]:
    """Calculate available financial metrics and return explicit validation flags."""
    data = data if isinstance(data, dict) else {}
    revenue = _series(data, "rev")
    ebitda = _series(data, "ebitda")
    net_profit = _series(data, "profit")

    scalar_keys = (
        "assets", "equity", "current_assets", "current_liabilities",
        "debt", "ocf", "capex",
    )
    scalars = {key: _number(data.get(key)) for key in scalar_keys}

    missing_fields = []
    for key, label, values in (
        ("rev", "Revenue", revenue),
        ("ebitda", "EBITDA", ebitda),
        ("profit", "Net profit", net_profit),
    ):
        for index, value in enumerate(values):
            if value is None:
                missing_fields.append(f"{label} (period {index + 1})")
    scalar_labels = {
        "assets": "Total assets",
        "equity": "Equity",
        "current_assets": "Current assets",
        "current_liabilities": "Current liabilities",
        "debt": "Total debt",
        "ocf": "Operating cash flow",
        "capex": "Capital expenditure",
    }
    for key, value in scalars.items():
        if value is None:
            missing_fields.append(scalar_labels[key])

    data_quality_warnings: List[str] = []
    trend_warnings: List[str] = []

    for index, value in enumerate(revenue):
        if value is not None and value < 0:
            data_quality_warnings.append(f"Revenue is negative in period {index + 1}; verify the source statement and sign convention.")
    for key, label in (("assets", "Total assets"), ("equity", "Equity"), ("current_assets", "Current assets"), ("current_liabilities", "Current liabilities"), ("debt", "Total debt")):
        value = scalars[key]
        if value is not None and value < 0:
            data_quality_warnings.append(f"{label} is negative; verify the source statement and sign convention.")

    rev_growth_y1 = _positive_denominator_ratio(
        (revenue[1] - revenue[0]) if revenue[0] is not None and revenue[1] is not None else None,
        revenue[0],
    )
    rev_growth_y2 = _positive_denominator_ratio(
        (revenue[2] - revenue[1]) if revenue[1] is not None and revenue[2] is not None else None,
        revenue[1],
    )
    rev_cagr = calc_cagr(revenue[0], revenue[2], 2)

    ebitda_margin_series = [
        _positive_denominator_ratio(ebitda[index], revenue[index])
        for index in range(3)
    ]
    net_margin_series = [
        _positive_denominator_ratio(net_profit[index], revenue[index])
        for index in range(3)
    ]

    latest_profit = net_profit[2]
    metrics: Dict[str, Optional[float]] = {
        "rev_growth_y1": rev_growth_y1,
        "rev_growth_y2": rev_growth_y2,
        "rev_cagr": rev_cagr,
        "ebitda_margin": ebitda_margin_series[2],
        "ebitda_margin_series": ebitda_margin_series,
        "net_margin": net_margin_series[2],
        "net_margin_series": net_margin_series,
        "roa": _positive_denominator_ratio(latest_profit, scalars["assets"]),
        "roe": _positive_denominator_ratio(latest_profit, scalars["equity"]),
        "current_ratio": _positive_denominator_ratio(scalars["current_assets"], scalars["current_liabilities"]),
        "debt_ratio": _positive_denominator_ratio(scalars["debt"], scalars["assets"]),
        "free_cash_flow": (
            scalars["ocf"] - scalars["capex"]
            if scalars["ocf"] is not None and scalars["capex"] is not None
            else None
        ),
    }

    # Accounting reconciliation warnings are prompts for investigation, not
    # automatic declarations that the submitted financial statements are wrong.
    comparable_periods = [
        index for index in range(3)
        if revenue[index] is not None and ebitda[index] is not None and net_profit[index] is not None
    ]
    if comparable_periods:
        net_profit_above_ebitda = [
            index for index in comparable_periods
            if net_profit[index] > ebitda[index]
        ]
        if len(net_profit_above_ebitda) == len(comparable_periods):
            data_quality_warnings.append(
                "Net profit exceeds EBITDA in every supplied comparable period. This can occur because of non-operating gains or other adjustments, but management should reconcile interest, tax, depreciation/amortisation and exceptional items to the source statements."
            )

        identity_matches = []
        for index in comparable_periods:
            tolerance = max(0.01, abs(revenue[index]) * 0.0001)
            if abs((revenue[index] - ebitda[index]) - net_profit[index]) <= tolerance:
                identity_matches.append(index)
        if len(identity_matches) == len(comparable_periods) and len(comparable_periods) >= 2:
            data_quality_warnings.append(
                "Net profit equals revenue less EBITDA in every supplied comparable period (within tolerance). This is not a standard accounting identity; verify that EBITDA, net profit and operating expense lines have been mapped to the correct source rows."
            )

    valid_margins = [value for value in ebitda_margin_series if value is not None]
    if len(valid_margins) >= 2 and valid_margins[-1] < valid_margins[0]:
        decline_pp = (valid_margins[0] - valid_margins[-1]) * 100.0
        trend_warnings.append(
            f"EBITDA margin has declined by {decline_pp:.2f} percentage points across the supplied periods; investigate the drivers of margin compression."
        )

    if rev_growth_y1 is not None and rev_growth_y2 is not None and rev_growth_y2 < rev_growth_y1:
        trend_warnings.append(
            f"Revenue growth decelerated from {rev_growth_y1 * 100.0:.2f}% to {rev_growth_y2 * 100.0:.2f}% between the two latest growth periods, although the current growth rate may remain positive."
        )

    assets = scalars["assets"]
    if assets is not None and assets > 0:
        if scalars["current_assets"] is not None and scalars["current_assets"] > assets:
            data_quality_warnings.append("Current assets exceed total assets; reconcile the balance-sheet classifications and reporting periods.")
        if scalars["debt"] is not None and scalars["debt"] > assets:
            data_quality_warnings.append("Total debt exceeds total assets; verify the debt and asset balances and their reporting periods.")
        if scalars["equity"] is not None and scalars["equity"] > assets:
            data_quality_warnings.append("Equity exceeds total assets; verify the balance-sheet classifications and reporting periods.")

    observations: List[str] = []
    if rev_cagr is not None:
        observations.append(
            f"Revenue recorded an estimated two-year CAGR of {rev_cagr * 100.0:.2f}% based on the three supplied periods. Management should test the durability and profitability of the growth drivers."
        )
    if metrics["ebitda_margin"] is not None:
        observations.append(
            f"The latest-period EBITDA margin is {metrics['ebitda_margin'] * 100.0:.2f}%. Compare this with the approved plan, historical performance and a verified peer benchmark."
        )
    if metrics["net_margin"] is not None:
        observations.append(
            f"The latest-period net profit margin is {metrics['net_margin'] * 100.0:.2f}%. Reconcile the contribution of operating costs, finance costs, tax and non-operating items."
        )
    if metrics["current_ratio"] is not None:
        observations.append(
            f"The calculated current ratio is {metrics['current_ratio']:.2f}x. Interpret it alongside working-capital timing, cash availability and the maturity profile of current liabilities."
        )
    if metrics["debt_ratio"] is not None:
        observations.append(
            f"Debt represents {metrics['debt_ratio'] * 100.0:.2f}% of the supplied asset value. Review maturities, interest costs, covenants and cash-flow capacity before assessing leverage risk."
        )
    if metrics["free_cash_flow"] is not None:
        fcf = metrics["free_cash_flow"]
        direction = "positive" if fcf > 0 else ("negative" if fcf < 0 else "neutral")
        observations.append(
            f"Calculated free cash flow is {direction} at {fcf:,.2f} in the same monetary unit as the supplied statements (operating cash flow less capital expenditure)."
        )

    observations.extend(trend_warnings)

    has_three_years = all(value is not None for value in revenue + ebitda + net_profit)
    has_financial_values = any(
        value is not None
        for value in (revenue + ebitda + net_profit + list(scalars.values()))
    )
    return {
        **metrics,
        "metrics": metrics,
        "warnings": data_quality_warnings,
        "data_quality_warnings": data_quality_warnings,
        "trend_warnings": trend_warnings,
        "missing_fields": missing_fields,
        "observations": observations,
        "has_three_years": has_three_years,
        "available": has_financial_values,
    }

def derive_financial_kpis(results: dict) -> Dict[str, float]:
    """Return only the two financial KPIs derived from statements.

    Customer churn, operating cost ratio and employee attrition are manual
    assessment inputs and are deliberately never included in this payload.
    """
    results = results or {}
    payload: Dict[str, float] = {}
    revenue_growth = _number(results.get("rev_growth_y2"))
    net_margin = _number(results.get("net_margin"))
    if revenue_growth is not None:
        payload["FIN_REV_GROWTH"] = round(revenue_growth * 100.0, 2)
    if net_margin is not None:
        payload["FIN_PROFIT_MARGIN"] = round(net_margin * 100.0, 2)
    return payload

