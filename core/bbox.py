"""Shared bbox arithmetic and conservative text-content bounds.

Shape bboxes describe authoring frames, not necessarily visible content.  A
card plate can contain several children, and a text frame can carry one short
line inside a much taller box.  Geometry checks and XML aesthetic proxies use
the helpers here so they do not drift into different interpretations.
"""

from __future__ import annotations

from typing import Sequence

BBox = tuple[float, float, float, float]


def bbox_of(shape: dict) -> BBox:
    x, y, w, h = shape["bbox"]
    return float(x), float(y), float(w), float(h)


def area(box_or_shape: Sequence[float] | dict) -> float:
    box = bbox_of(box_or_shape) if isinstance(box_or_shape, dict) else box_or_shape
    return max(float(box[2]), 0.0) * max(float(box[3]), 0.0)


def intersection_area(a: Sequence[float] | dict,
                      b: Sequence[float] | dict) -> float:
    ab = bbox_of(a) if isinstance(a, dict) else a
    bb = bbox_of(b) if isinstance(b, dict) else b
    ax, ay, aw, ah = (float(v) for v in ab)
    bx, by, bw, bh = (float(v) for v in bb)
    iw = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    ih = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    return iw * ih


def iou(a: Sequence[float] | dict, b: Sequence[float] | dict) -> float:
    inter = intersection_area(a, b)
    if inter <= 0:
        return 0.0
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def containment(a: Sequence[float] | dict,
                b: Sequence[float] | dict) -> tuple[float, float]:
    """Return intersection share of ``a`` and of ``b`` respectively."""
    inter = intersection_area(a, b)
    aa, ba = area(a), area(b)
    return (inter / aa if aa > 0 else 0.0,
            inter / ba if ba > 0 else 0.0)


def contains(outer: Sequence[float] | dict,
             inner: Sequence[float] | dict,
             tolerance_in: float = 0.03) -> bool:
    ob = bbox_of(outer) if isinstance(outer, dict) else outer
    ib = bbox_of(inner) if isinstance(inner, dict) else inner
    ox, oy, ow, oh = (float(v) for v in ob)
    ix, iy, iw, ih = (float(v) for v in ib)
    tol = max(0.0, float(tolerance_in))
    return (
        ix >= ox - tol
        and iy >= oy - tol
        and ix + iw <= ox + ow + tol
        and iy + ih <= oy + oh + tol
    )


def text_content_bbox(shape: dict) -> BBox | None:
    """Return the renderer-attributed text block, never an estimate.

    Actual wrapping and glyph placement are discontinuous at line boundaries;
    an XML character-width model cannot safely stand in for the evaluated
    render.  Callers must treat ``None`` as unmeasured and abstain.
    """
    if not (shape.get("text") or "").strip():
        return None
    tmx = shape.get("text_metrics") or {}
    measured = tmx.get("measured_text_bbox_in")
    if tmx.get("measured") and isinstance(measured, (list, tuple)) \
            and len(measured) == 4:
        mx, my, mw, mh = (float(v) for v in measured)
        if mw > 0 and mh > 0:
            return mx, my, mw, mh
    return None
