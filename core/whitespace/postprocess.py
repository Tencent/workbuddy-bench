"""Shape content-box helpers shared by layout and visual review checks."""
from __future__ import annotations


def _xywh(shape_or_box) -> tuple[float, float, float, float]:
    box = shape_or_box.get("bbox") if isinstance(shape_or_box, dict) else shape_or_box
    return tuple(float(value) for value in box)


def _area(box) -> float:
    _x, _y, width, height = _xywh(box)
    return max(0.0, width) * max(0.0, height)


def _has_fill(shape: dict) -> bool:
    fill = shape.get("fill") or {}
    return bool(fill.get("hex") or fill.get("type"))


def _content_box(shape: dict) -> tuple[float, float, float, float] | None:
    text = (shape.get("text") or "").strip()
    if text:
        metrics = shape.get("text_metrics") or {}
        for key in ("measured_text_ink_bbox_in", "measured_text_bbox_in"):
            box = metrics.get(key)
            if isinstance(box, (list, tuple)) and len(box) == 4 and _area(box) > 0:
                return _xywh(box)
        return None
    if str(shape.get("type") or "") in ("picture", "chart", "table"):
        return _xywh(shape)
    if str(shape.get("type") or "") == "shape" and _has_fill(shape):
        return _xywh(shape)
    return None
