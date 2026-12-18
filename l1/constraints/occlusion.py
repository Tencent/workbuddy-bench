"""Shared helpers for reasoning about fully hidden text.

PowerPoint keeps shapes that are visually covered by later opaque objects in
the XML tree.  Geometry and contrast checks must distinguish that hidden text
from two visible text regions colliding with each other.
"""

from __future__ import annotations

import os

from core.bbox import area, intersection_area, text_content_bbox
from core.colorutil import parse_hex


def _bleed_decoration_exempt_enabled() -> bool:
    explicit = os.environ.get("DESKEVAL_L1_SOFT_BLEED_EXEMPT", "").strip().lower()
    if explicit in ("1", "true", "yes"):
        return True
    if explicit in ("0", "false", "no"):
        return False
    return os.environ.get("DESKEVAL_PROFILE", "").strip().lower() == "calibrated"


def soft_picture_decoration(shape: dict) -> bool:
    if shape.get("type") != "picture":
        return False
    if (shape.get("text") or "").strip():
        return False
    alpha = (shape.get("image") or {}).get("alpha") or {}
    peak, mean = alpha.get("max"), alpha.get("mean")
    if (isinstance(peak, (int, float)) and isinstance(mean, (int, float))
            and 0 <= peak <= .35 and 0 <= mean <= .05):
        return True
    if not _bleed_decoration_exempt_enabled():
        return False
    opaque_share = alpha.get("opaque_share")
    z_val = shape.get("z")
    return (isinstance(z_val, int) and z_val <= 3
            and isinstance(opaque_share, (int, float))
            and isinstance(mean, (int, float))
            and 0.0 <= opaque_share <= 0.02 and 0.0 <= mean <= 0.08)


def has_visual_fill(fill: dict) -> bool:
    """Whether a fill paints something, even if its colour is unresolved."""
    kind = str(fill.get("type") or "")
    return bool(kind and not kind.startswith("BACKGROUND"))


def opaque_hex(fill: dict) -> tuple[int, int, int] | None:
    """Return the RGB value only for a fully opaque solid fill."""
    rgb = parse_hex(fill.get("hex"))
    alpha = fill.get("alpha")
    try:
        opaque = alpha is None or float(alpha) >= 0.999
    except (TypeError, ValueError):
        opaque = False
    return rgb if rgb and opaque else None


def opaque_occluders(slide: dict) -> list[dict]:
    """Return higher-layer objects capable of fully hiding text.

    This deliberately scans the raw shape list.  Geometry's content filtering
    removes textless plates as decoration, but those plates are exactly the
    objects that can mask stale template text.  Custom paths are excluded
    because their XML bbox describes a coordinate canvas rather than the
    painted pixels.
    """
    out: list[dict] = []
    for shape in slide.get("shapes") or []:
        if (shape.get("text") or "").strip():
            continue
        if shape.get("z") is None or shape.get("geometry") == "custom":
            continue
        fill = shape.get("fill") or {}
        if opaque_hex(fill) is not None:
            out.append(shape)
            continue
        if shape.get("type") == "picture":
            out.append(shape)
    return out


def opaque_intersection_area(box, other: dict) -> float:
    """Area of ``box`` actually painted over by ``other``.

    For pictures carrying an opacity grid (transparent PNG overlays,
    cut-outs) only the opaque cells count; everything else is the plain bbox
    intersection.
    """
    alpha = ((other.get("image") or {}).get("alpha")
             if other.get("type") == "picture" else None)
    grid = (alpha or {}).get("opaque_grid")
    n = int((alpha or {}).get("grid_size") or 0)
    if (not grid or n <= 0 or len(grid) != n * n
            or float(other.get("rotation") or 0.0) % 360 != 0):
        return intersection_area(box, other)
    ox, oy, ow, oh = (float(v) for v in other["bbox"])
    if ow <= 0 or oh <= 0:
        return 0.0
    bx, by, bw, bh = (float(v) for v in box)
    cw, ch = ow / n, oh / n
    total = 0.0
    c0 = max(0, int((bx - ox) // cw))
    c1 = min(n - 1, int((bx + bw - ox) // cw))
    r0 = max(0, int((by - oy) // ch))
    r1 = min(n - 1, int((by + bh - oy) // ch))
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            share = float(grid[r * n + c])
            if share <= 0:
                continue
            cell = (ox + c * cw, oy + r * ch, cw, ch)
            total += share * intersection_area(box, cell)
    return total


def text_occlusion(shape: dict, occluders: list[dict]) -> tuple[float, dict | None]:
    """Return maximum text-bbox coverage by one higher-z opaque object."""
    text_box = text_content_bbox(shape)
    text_area = area(text_box) if text_box is not None else 0.0
    if text_area <= 0:
        return 0.0, None

    shape_z = int(shape.get("z") or 0)
    best_share = 0.0
    best: dict | None = None
    for other in occluders:
        if int(other.get("z") or 0) <= shape_z:
            continue
        share = opaque_intersection_area(text_box, other) / text_area
        if share > best_share:
            best_share = share
            best = other
    return min(best_share, 1.0), best


def fully_occluded(shape: dict, occluders: list[dict],
                   min_coverage: float = 0.98) -> tuple[bool, float, dict | None]:
    """Whether one higher-z opaque object covers the visible text estimate."""
    share, other = text_occlusion(shape, occluders)
    return share >= min_coverage, share, other
