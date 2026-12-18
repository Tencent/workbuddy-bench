"""Calculate the deduction-only L3 score on a 100-point scale."""
from __future__ import annotations

DEFAULT_K = 45.0
FLOOR = 0.0
VERSION = "l3-deduction-100-1.0"


def _iter_dimension_dicts(l3: dict):
    per_item = l3.get("per_item")
    if isinstance(per_item, list) and per_item:
        for item in per_item:
            if isinstance(item, dict):
                yield item
        return
    for slide in l3.get("slide_results") or []:
        for dim in (slide.get("dimension_results") or {}).values():
            if isinstance(dim, dict):
                yield dim
    for dim in (l3.get("deck_dimension_results") or {}).values():
        if isinstance(dim, dict):
            yield dim


def _slide_count(l3: dict) -> int:
    slides = l3.get("slide_results")
    if isinstance(slides, list) and slides:
        return len(slides)
    count = l3.get("slide_count")
    if isinstance(count, int) and count > 0:
        return count
    pages = {item.get("slide") for item in (l3.get("per_item") or [])
             if isinstance(item, dict) and isinstance(item.get("slide"), int)}
    return len(pages) or 0


def compute_l3_deduction_100(l3: dict | None, *, k: float = DEFAULT_K,
                             floor: float = FLOOR) -> dict | None:
    """Return the L3 breakdown or None if the layer or slide count is unavailable."""
    if not isinstance(l3, dict) or not l3.get("available"):
        return None
    n_slides = _slide_count(l3)
    if n_slides <= 0:
        return None

    penalty_total = 0.0
    severity_counts = {"minor": 0, "moderate": 0, "severe": 0, "other": 0}
    counted_items = 0
    for dim in _iter_dimension_dicts(l3):
        deduction = dim.get("deduction")
        if not isinstance(deduction, dict):
            continue
        for item in deduction.get("items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("polarity") != "negative" or not item.get("counted"):
                continue
            points = item.get("points")
            if not isinstance(points, (int, float)):
                continue
            penalty_total += float(points)
            counted_items += 1
            severity = item.get("severity")
            severity_counts[severity if severity in severity_counts else "other"] += 1

    penalty_per_slide = penalty_total / n_slides
    score = 100.0 - k * penalty_per_slide
    score = max(floor, min(100.0, score))
    return {
        "version": VERSION,
        "k": k,
        "floor": floor,
        "n_slides": n_slides,
        "counted_negative_items": counted_items,
        "severity_counts": severity_counts,
        "penalty_total": round(penalty_total, 4),
        "penalty_per_slide": round(penalty_per_slide, 4),
        "score_100": round(score, 2),
        "formula": "clamp(100 - k * (Σ counted negative points / n_slides), floor, 100)",
    }
