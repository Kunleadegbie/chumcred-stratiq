"""Authoritative KPI scoring and normalised weighted BHI calculation.

Percent-based KPI values are stored as percentage points (for example, 28.57
means 28.57%). Missing or invalid values are never converted to zero.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional

from core.kpi_registry import load_kpis, load_pillar_weights


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def score_value(value: Any, rules: list) -> Optional[float]:
    """Return the configured score, respecting inclusive/exclusive bounds."""
    number = _number(value)
    if number is None:
        return None

    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        minimum = _number(rule.get("min")) if rule.get("min") is not None else None
        maximum = _number(rule.get("max")) if rule.get("max") is not None else None
        min_exclusive = (
            _number(rule.get("min_exclusive"))
            if rule.get("min_exclusive") is not None else None
        )
        max_exclusive = (
            _number(rule.get("max_exclusive"))
            if rule.get("max_exclusive") is not None else None
        )

        if minimum is not None and number < minimum:
            continue
        if maximum is not None and number > maximum:
            continue
        if min_exclusive is not None and number <= min_exclusive:
            continue
        if max_exclusive is not None and number >= max_exclusive:
            continue

        score = _number(rule.get("score"))
        return score

    # A value not covered by any rule is unscored, not a zero score.
    return None


def _normalise_weights(weights: Dict[str, Any]) -> Dict[str, float]:
    normalised: Dict[str, float] = {}
    for pillar, raw_weight in (weights or {}).items():
        weight = _number(raw_weight)
        if weight is None or weight < 0:
            raise ValueError(f"Invalid configured weight for pillar {pillar!r}.")
        normalised[str(pillar).strip().upper()] = weight
    if not normalised or sum(normalised.values()) <= 0:
        raise ValueError("At least one positive pillar weight must be configured.")
    return normalised


def compute_scorecard(
    kpi_inputs: Optional[dict],
    *,
    kpi_definitions: Optional[dict] = None,
    pillar_weights: Optional[dict] = None,
) -> Dict[str, Any]:
    """Compute KPI scores, pillar averages, provisional/final BHI and coverage.

    BHI = sum(pillar score * configured pillar weight) / sum(weights for
    assessed pillars). A pillar is assessed for BHI only when every KPI
    configured for that pillar has a valid input and a matching scoring band.
    Partial pillar averages remain visible but are excluded from BHI and
    weighted assessment coverage.
    """
    inputs = kpi_inputs if isinstance(kpi_inputs, dict) else {}
    definitions = kpi_definitions if isinstance(kpi_definitions, dict) else load_kpis()
    weights = _normalise_weights(
        pillar_weights if isinstance(pillar_weights, dict) else load_pillar_weights()
    )

    rows = []
    pillar_values: Dict[str, list] = {}
    pillar_expected_counts: Dict[str, int] = {}
    unmapped_inputs = sorted(set(inputs) - set(definitions))

    for config in definitions.values():
        config = config if isinstance(config, dict) else {}
        pillar = str(config.get("pillar") or "UNKNOWN").strip().upper()
        if pillar != "UNKNOWN":
            pillar_expected_counts[pillar] = pillar_expected_counts.get(pillar, 0) + 1

    for kpi_id, config in definitions.items():
        config = config if isinstance(config, dict) else {}
        pillar = str(config.get("pillar") or "UNKNOWN").strip().upper()
        name = config.get("name") or str(kpi_id)
        unit = config.get("unit") or "number"
        direction = config.get("direction") or "not specified"

        if kpi_id not in inputs or inputs.get(kpi_id) is None:
            value = None
            score = None
            status = "MISSING"
            reason = "No KPI value was supplied."
        else:
            value = _number(inputs.get(kpi_id))
            if value is None:
                score = None
                status = "INVALID"
                reason = "The supplied KPI value is not a finite number."
            else:
                min_value = _number(config.get("min_value")) if config.get("min_value") is not None else None
                max_value = _number(config.get("max_value")) if config.get("max_value") is not None else None
                if min_value is not None and value < min_value:
                    score = None
                    status = "INVALID"
                    reason = f"Value is below the permitted minimum of {min_value:g}."
                elif max_value is not None and value > max_value:
                    score = None
                    status = "INVALID"
                    reason = f"Value exceeds the permitted maximum of {max_value:g}."
                else:
                    score = score_value(value, config.get("scoring_rules") or [])
                    if score is None:
                        status = "UNSCORED"
                        reason = "Value is not covered by the configured scoring bands."
                    else:
                        status = "SCORED"
                        reason = None

        row = {
            "kpi_id": str(kpi_id),
            "name": str(name),
            "pillar": pillar,
            "value": value,
            "score": score,
            "unit": unit,
            "direction": direction,
            "status": status,
            "reason": reason,
            "scoring_rules": config.get("scoring_rules") or [],
        }
        rows.append(row)

        if status == "SCORED" and score is not None and pillar != "UNKNOWN":
            pillar_values.setdefault(pillar, []).append(score)

    pillar_scores = {
        pillar: round(sum(scores) / len(scores), 2)
        for pillar, scores in pillar_values.items()
        if scores
    }
    pillar_valid_counts = {
        pillar: len(scores) for pillar, scores in pillar_values.items()
    }
    pillar_status = {}
    for pillar in weights:
        expected_count = pillar_expected_counts.get(pillar, 0)
        valid_count = pillar_valid_counts.get(pillar, 0)
        if expected_count == 0:
            pillar_status[pillar] = "UNCONFIGURED"
        elif valid_count == 0:
            pillar_status[pillar] = "NOT_ASSESSED"
        elif valid_count < expected_count:
            pillar_status[pillar] = "PARTIALLY_ASSESSED"
        else:
            pillar_status[pillar] = "ASSESSED"

    # A pillar contributes to BHI only when every configured KPI in that
    # pillar has a valid, scored input. Partial pillar averages are displayed
    # for diagnosis but do not contribute to BHI or weighted coverage.
    assessed_pillar_scores = {
        pillar: pillar_scores[pillar]
        for pillar, status in pillar_status.items()
        if status == "ASSESSED" and pillar in pillar_scores and weights.get(pillar, 0.0) > 0
    }
    partially_assessed_pillars = [
        pillar for pillar, status in pillar_status.items()
        if status == "PARTIALLY_ASSESSED"
    ]

    total_configured_weight = sum(weights.values())
    assessed_weight = sum(weights.get(pillar, 0.0) for pillar in assessed_pillar_scores)
    weighted_total = sum(
        assessed_pillar_scores[pillar] * weights.get(pillar, 0.0)
        for pillar in assessed_pillar_scores
    )

    bhi = round(weighted_total / assessed_weight, 2) if assessed_weight > 0 else None
    weighted_coverage_pct = (
        round((assessed_weight / total_configured_weight) * 100.0, 2)
        if total_configured_weight > 0 else 0.0
    )

    expected_kpis = len(definitions)
    scored_kpis = sum(1 for row in rows if row["status"] == "SCORED")
    kpi_coverage_pct = (
        round((scored_kpis / expected_kpis) * 100.0, 2)
        if expected_kpis else 0.0
    )

    unassessed_pillars = [
        pillar for pillar, status in pillar_status.items()
        if weights.get(pillar, 0.0) > 0 and status in ("NOT_ASSESSED", "UNCONFIGURED")
    ]
    unweighted_pillars = [
        pillar for pillar in pillar_scores
        if weights.get(pillar, 0.0) <= 0
    ]
    complete = (
        weighted_coverage_pct >= 99.999
        and not unassessed_pillars
        and not partially_assessed_pillars
        and not unweighted_pillars
    )

    return {
        "kpi_rows": rows,
        "pillar_scores": pillar_scores,
        "assessed_pillar_scores": assessed_pillar_scores,
        "pillar_weights": weights,
        "pillar_status": pillar_status,
        "pillar_expected_kpi_counts": pillar_expected_counts,
        "pillar_valid_kpi_counts": pillar_valid_counts,
        "partially_assessed_pillars": partially_assessed_pillars,
        "bhi": bhi,
        "bhi_status": "FINAL" if complete else "PROVISIONAL",
        "weighted_assessment_coverage_pct": weighted_coverage_pct,
        "kpi_coverage_pct": kpi_coverage_pct,
        "scored_kpi_count": scored_kpis,
        "expected_kpi_count": expected_kpis,
        "assessed_pillars": sorted(assessed_pillar_scores),
        "unassessed_pillars": unassessed_pillars,
        "unweighted_pillars": unweighted_pillars,
        "unmapped_inputs": unmapped_inputs,
    }


def compute_scores(kpi_inputs: dict):
    """Backward-compatible tuple API used by earlier application code."""
    scorecard = compute_scorecard(kpi_inputs)
    scored_rows = [
        {
            "kpi_id": row["kpi_id"],
            "value": row["value"],
            "score": row["score"],
            "pillar": row["pillar"],
        }
        for row in scorecard["kpi_rows"]
        if row["status"] == "SCORED"
    ]
    return scored_rows, scorecard["pillar_scores"], scorecard["bhi"]
