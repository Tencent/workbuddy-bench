"""Normalised 0–1000 whitespace bounding-box geometry helpers."""

from __future__ import annotations

CONFIG = {
    "model": {"max_defects_per_page": 8},
    "bbox": {
        "min_bbox_size": 30,
        "dedup_bbox_iou": 0.85,
        "dedup_bbox_containment": 0.85,
    },
}


def area(box: list[int]) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def iou(a: list[int], b: list[int]) -> float:
    inter = area([max(a[0], b[0]), max(a[1], b[1]),
                  min(a[2], b[2]), min(a[3], b[3])])
    denom = area(a) + area(b) - inter
    return inter / denom if denom else 0.0


def overlap_over_smaller(a: list[int], b: list[int]) -> float:
    """Intersection share of the smaller box, for nested duplicate regions."""
    inter = area([max(a[0], b[0]), max(a[1], b[1]),
                  min(a[2], b[2]), min(a[3], b[3])])
    smaller = min(area(a), area(b))
    return inter / smaller if smaller else 0.0


def duplicate_region(a: list[int], b: list[int], config: dict) -> bool:
    bbox_config = config["bbox"]
    return bool(
        iou(a, b) > bbox_config["dedup_bbox_iou"]
        or overlap_over_smaller(a, b)
        >= bbox_config.get("dedup_bbox_containment", 0.85)
    )


def valid(box: list[int]) -> bool:
    return len(box) == 4 and box[0] < box[2] and box[1] < box[3]


def normalize_box(box, min_size: int) -> list[int] | None:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        b = [max(0, min(1000, int(round(float(x))))) for x in box]
    except (TypeError, ValueError):
        return None
    if b[0] > b[2]:
        b[0], b[2] = b[2], b[0]
    if b[1] > b[3]:
        b[1], b[3] = b[3], b[1]
    if not valid(b):
        return None
    if b[2] - b[0] < min_size or b[3] - b[1] < min_size:
        return None
    return b
