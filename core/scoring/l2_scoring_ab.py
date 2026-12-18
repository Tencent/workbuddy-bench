"""L2 scoring variant A+B (policy l2-scoring-ab-1). Single source of truth.

Activated when `L2_SCORING_AB=1` or `DESKEVAL_PROFILE=calibrated` (unless
`L2_SCORING_AB=0`). Keeps paper baseline (`paper-192x12`) untouched by default.

A  Module weights become deduction budgets: each module can deduct at most its
   weight (intent 35, factual 35, organization 30) from L2's 100 points.
     L2 = max(0, 100 - sum_m w_m * 100 * (1 - value_m))
   A module with no applicable measurement (value None) deducts nothing.
B  Organization (L2e) value no longer averages page deficits over page count.
   Each finding deducts a fixed number of points per unit of severity,
   independent of deck length:
     value_org = 1 - min(1, POINTS_PER_SEVERITY * sum(severity) / 100)
   so a 1.0-severity finding costs 10% of the organization module (= 3 L2 pts).
"""
from __future__ import annotations

import os

VERSION = "l2-scoring-ab-1"
WEIGHTS = {"intent": 0.35, "factual": 0.35, "organization": 0.30}
POINTS_PER_SEVERITY = 10.0
FORMULA = (
    "L2=max(0,100-0.35*intent_gap-0.35*factual_gap-0.30*organization_gap); "
    "organization_gap=min(100,10*sum(finding severity))"
)
RC1_FORMULA = (
    "L2=max(0,100-intent_deduction-factual_deduction-organization_deduction)"
)


def enabled() -> bool:
    explicit = os.environ.get("L2_SCORING_AB", "").strip().lower()
    if explicit in ("1", "true", "yes"):
        return True
    if explicit in ("0", "false", "no"):
        return False
    return os.environ.get("DESKEVAL_PROFILE", "").strip().lower() == "calibrated"


def module_weight(name: str) -> float:
    return WEIGHTS.get(name, 1.0) if enabled() else 1.0


def organization_value(severities) -> float:
    total = sum(float(s) for s in severities if s is not None and float(s) > 0)
    return max(0.0, 1.0 - min(1.0, POINTS_PER_SEVERITY * total / 100.0))


def deduction(name: str, value: float | None, use_ab: bool) -> float | None:
    if value is None:
        return None
    gap = 100.0 * (1.0 - max(0.0, min(1.0, value)))
    return (WEIGHTS.get(name, 1.0) if use_ab else 1.0) * gap


def audit(
    values: dict[str, float | None],
    use_ab: bool,
    labels: dict[str, str] | None = None,
    degraded: bool = False,
    vacuous: bool = False,
) -> dict:
    """Build a deduction_audit dict with the same shape as the paper baseline."""
    labels = labels or {}
    rows = [
        {
            "module": name,
            "label": labels.get(name, name),
            "score_0_1": value,
            "deduction_100": deduction(name, value, use_ab),
        }
        for name, value in values.items()
    ]
    penalty = sum(row["deduction_100"] or 0 for row in rows)
    has_measured = any(r["score_0_1"] is not None for r in rows)
    if degraded:
        score_100 = None
    elif has_measured:
        score_100 = max(0, 100 - penalty)
    else:
        score_100 = 100 if vacuous else None
    out: dict = {
        "version": VERSION if use_ab else "l2-internal-deduction-1.0",
        "base_100": 100,
        "formula": FORMULA if use_ab else RC1_FORMULA,
        "modules": rows,
        "deduction_100": penalty,
        "score_100": score_100,
    }
    if use_ab:
        out["module_budgets_100"] = {k: 100 * v for k, v in WEIGHTS.items()}
        out["organization_points_per_severity"] = POINTS_PER_SEVERITY
    return out
