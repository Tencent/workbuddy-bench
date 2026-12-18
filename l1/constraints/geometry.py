"""Geometry checkers: pure arithmetic over bboxes, no rendering needed.

Text overflow, element overlap and out-of-canvas placement are frequent defects
in agent-generated decks. Overflow and out-of-canvas placement are hard facts;
overlap is a conservative heuristic because authoring bboxes also describe
intentional card containers and padded text frames. All remain deterministic
and are deliberately excluded from L3.
"""

from __future__ import annotations

import re
import math

from core.bbox import (
    area as bbox_area,
    bbox_of,
    containment,
    contains,
    intersection_area,
    iou,
    text_content_bbox,
)
from core.checks import CheckResult, checker, na, ok, partial
from core.colorutil import delta_e00, parse_hex
from .chevron_cards import chevron_left_crossing, rendered_chevron_cards
from .chrome import (
    chrome_reason,
    footer_row_anchors,
    recurring_positions,
    recurring_text_keys,
)
from .occlusion import (
    fully_occluded,
    has_visual_fill,
    opaque_hex,
    opaque_intersection_area,
    opaque_occluders,
    soft_picture_decoration,
)
from .drawn_tables import drawn_table_overflows
from .text_contacts import text_stroke_contacts, text_marker_contacts, unverified_stroke_contacts
from .table_contacts import table_cell_contacts
from .picture_clipping import picture_clipped_lines

CAT = "geometry"

_RENDER_LOAD_ERRORS = (
    ImportError,
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
)

FOOTER_METADATA_RE = re.compile(
    r"(?:数据|资料|信息)?来源\s*[:：]|(?:^|[｜|·;；])\s*单位\s*[:：]|"
    r"(?:^|\s)(?:source|sources)\s*[:：]",
    re.IGNORECASE,
)


def _bbox(shape):
    return bbox_of(shape)


def _effective_bbox(shape):
    """Bbox including only renderer-measured text/table growth.

    A text frame with spAutoFit does not clip its text, it expands. The stored
    height is then a lie, and the real defect shows up as content running off the
    slide rather than as overflow.

    A table's stored height is a lower bound for the same reason and without the
    `spAutoFit` marker to announce it: row heights are minimums that grow when
    cell text wraps, and the grown size is never written back. That one is only
    resolved against a measurement (`extract.textlayer`), never an estimate,
    because nothing in the file says how tall a wrapped row became.
    """
    x, y, w, h = _bbox(shape)
    tmx = shape.get("text_metrics") or {}
    table = shape.get("table") or {}
    if table.get("measured"):
        h = max(h, float(table.get("ink_bottom_in") or 0.0) - y)
    measured = tmx.get("measured_text_bbox_in")
    if (tmx.get("measured") and isinstance(measured, (list, tuple))
            and len(measured) == 4):
        mx, my, mw, mh = (float(value) for value in measured)
        left, top = min(x, mx), min(y, my)
        right, bottom = max(x + w, mx + mw), max(y + h, my + mh)
        return left, top, right - left, bottom - top
    return x, y, w, h


def _table_overflow(slide: dict, sp: dict, slide_h: float, tol_in: float):
    """A table whose rendered rows ran past the box the file declares for it.

    Split out from the text-frame path because the failure is not the same one.
    A frame that overflows still draws every line it has, just outside its box;
    a table that outgrows its frame pushes its last rows off the bottom of the
    slide, where they are not drawn at all. So the row census, not the distance,
    is what decides whether content was lost - a table can hang 0.9in past its
    frame with every row visible, and that is a layout defect, not a missing one.

    The distance tier is measured in rows, not points. `no_overflow`'s 2pt
    tolerance is calibrated for a text frame, where any excess is drift; for a
    table the excess is real growth, and a few points of it is what every table
    does, because row heights are minimums and the reported line box hangs a
    descent below the last glyph. On this corpus the two harmless tables sit at
    4.7pt and 5.3pt past their frames with nothing clipped or collided, which a
    2pt floor reports and a fitted point threshold could only separate from the
    65pt real defect by being fitted to three samples.

    One declared row height is the scale-free line and it is the one that means
    something: below it the frame still bounds the table as drawn, above it at
    least a full row's worth of content sits somewhere the layout did not
    allocate, such as table rows spilling across the footnote
    and the page footer. The threshold separates harmless descent from real
    overflow cleanly without being fitted to individual samples.
    """
    table = sp.get("table") or {}
    if not table.get("measured"):
        return None
    _, y, _, h = sp["bbox"]
    over = float(table.get("ink_bottom_in") or 0.0) - (float(y) + float(h))
    missing = list(table.get("rows_missing") or [])
    heights = [float(v) for v in (table.get("row_heights_in") or []) if v]
    row_in = max(heights) if heights else 0.0
    if over <= max(tol_in, row_in) and not missing:
        return None
    entry = {
        "slide": slide["slide_index"], "shape": sp["id"],
        "overflow_in": round(max(over, 0.0), 3),
        "overflow_pt": round(max(over, 0.0) * 72.0, 1),
        "severity": "hard" if missing else "soft",
        "source": "rendered",
        "kind": "table",
        "declared_bottom_in": round(float(y) + float(h), 3),
        "ink_bottom_in": round(float(table.get("ink_bottom_in") or 0.0), 3),
        "rows_total": table.get("rows_total"),
        "rows_missing": missing,
        "row_height_in": round(row_in, 3),
    }
    if missing:
        entry["text"] = f"表格末尾 {len(missing)} 行未渲染出来（共 {table.get('rows_total')} 行）"
        entry["reason"] = ("表格行高随单元格换行自动增长，实际高度超出声明框，"
                           "末尾行被挤出页面下沿")
    else:
        entry["text"] = f"表格实际高度超出声明框 {round(over * 72.0, 1)}pt，行内容仍完整"
    return entry


def table_overflow_severity(entry: dict, full_rows: float = 3.0) -> float:
    """0–1 severity of one `_table_overflow` hit, in declared rows.

    The hit already means at least one row past the frame, so the ramp starts
    there: one row of spill is 0, `full_rows` rows or more is 1. Rows the
    renderer never drew are lost content and always 1.
    """
    if entry.get("rows_missing"):
        return 1.0
    row_in = float(entry.get("row_height_in") or 0.0)
    over = float(entry.get("overflow_in") or 0.0)
    if row_in <= 0:
        return 1.0 if over > 0 else 0.0
    rows = over / row_in
    if full_rows <= 1.0:
        return 1.0 if rows > 1.0 else 0.0
    return max(0.0, min(1.0, (rows - 1.0) / (full_rows - 1.0)))


@checker("table_text_overflow", category=CAT, default_level="must",
         default_weight=1.5)
def table_text_overflow(state: dict, tolerance_pt: float = 2.0,
                        full_rows: float = 3.0,
                        min_severity: float = 0.25) -> CheckResult:
    """Table text must stay inside its frame or recovered drawn row boundary.

    Rows grow with their content, and the renderer keeps drawing past the
    authored frame; nothing else records that, because the frame stays where
    it was authored. Only tables whose rendered rows were attributed in the
    text layer are measured - an unmeasured table's declared height is a
    known-wrong lower bound, so it is left out rather than judged.

    Drawn tables require repeated rules/columns and raster-confirmed glyph
    contact. Their measured units are text cells; native units remain tables.

    Per hit the deduction is `max(min_severity, table_overflow_severity)`:
    a spill past one full row is already a visible layout defect even when
    every row is still on the page.
    """
    tol_in = float(tolerance_pt) / 72.0
    slide_h = float(state["deck"]["slide_size_in"][1])
    measured, offenders = 0, []
    for slide in state.get("slides") or []:
        for sp in slide.get("shapes") or []:
            if sp.get("type") != "table" or not (sp.get("table") or {}).get("measured"):
                continue
            measured += 1
            entry = _table_overflow(slide, sp, slide_h, tol_in)
            if entry:
                entry["severity_score"] = round(max(
                    float(min_severity),
                    table_overflow_severity(entry, full_rows)), 4)
                offenders.append(entry)
    drawn_cells = 0
    for slide in state.get("slides") or []:
        count, hits = drawn_table_overflows(slide, float(min_severity))
        drawn_cells += count
        offenders.extend(hits)
    measured += drawn_cells
    if not measured:
        return na("table_text_overflow", "没有可实测的表格")
    if not offenders:
        return ok("table_text_overflow", f"{measured} 个表格或自绘单元格未发现文字越界",
                  {"measured_tables": measured - drawn_cells, "measured_drawn_cells": drawn_cells})
    deducted = sum(o["severity_score"] for o in offenders)
    lost = [o for o in offenders if o.get("rows_missing")]
    evidence = {"offenders": offenders, "measured_tables": measured - drawn_cells, "measured_drawn_cells": drawn_cells,
                "full_rows": full_rows, "min_severity": min_severity}
    if lost:
        evidence["content_loss"] = True
    return partial(
        "table_text_overflow", max(0.0, 1.0 - deducted / measured),
        f"{len(offenders)}/{measured} 个表格或自绘单元格文字越界"
        + (f"（{len(lost)} 个表格末尾行未显示）" if lost else ""),
        evidence)


def _area(shape) -> float:
    return bbox_area(shape)


def _intersection_minor_axis(a, b) -> float:
    """Shorter side of the overlap rectangle, 0 when the boxes are disjoint."""
    ax, ay, aw, ah = (float(v) for v in a)
    bx, by, bw, bh = (float(v) for v in b)
    width = min(ax + aw, bx + bw) - max(ax, bx)
    height = min(ay + ah, by + bh) - max(ay, by)
    if width <= 0.0 or height <= 0.0:
        return 0.0
    return min(width, height)


_GLYPH_CONTACT_MAX_DEPTH_PT = 8.0
_GLYPH_INK_DISTANCE_SQ = 48 ** 2
_GLYPH_GRAZE_MAX_DEPTH_SHARE = 0.35
#: Ink density (of the upper line's densest row) the upper line may keep in
#: the rows just above a shared strip for the crossing to be a descender

#: the line body.
_GLYPH_GRAZE_MAX_BODY_DENSITY = 0.50


def _upper_body_at_overlap(ink, box_a, box_b, x0: int, y0: int) -> bool:
    """Whether the upper box's ink is still dense right above the shared rows.

    Boxes are pixel (x0, y0, x1, y1) on the page; ``ink`` is the boolean ink
    crop whose origin is (x0, y0). Only stacked lines (the shared strip wider
    than tall) are judged; corner crossings are left to the component test.
    """
    if (box_a[1] + box_a[3]) > (box_b[1] + box_b[3]):  # centres, doubled
        box_a, box_b = box_b, box_a
    sx0, sx1 = max(box_a[0], box_b[0]), min(box_a[2], box_b[2])
    sy0, sy1 = max(box_a[1], box_b[1]), min(box_a[3], box_b[3])
    if sx1 - sx0 <= sy1 - sy0 or sy0 - box_a[1] < 3:
        return False
    rows = ink[box_a[1] - y0:sy0 - y0, sx0 - x0:sx1 - x0].sum(axis=1)
    peak = float(rows.max()) if rows.size else 0.0
    if peak <= 0:
        return False
    return float(rows[-2:].mean()) / peak > _GLYPH_GRAZE_MAX_BODY_DENSITY


#: Glyphs that reach below the baseline. A line without any of them has no
#: descender to graze the next line with.
_DESCENDER_GLYPHS = frozenset("gjpqyQ,;()[]{}|/_µ")


def _upper_part_text(shape_a: dict, part_a, shape_b: dict, part_b) -> str:
    """Text of the line(s) in whichever ink part sits higher on the page.

    Measured lines overlapping the part's rows are used; the whole frame's
    text stands in when no line geometry was measured.
    """
    if (float(part_a[1]) + float(part_a[3]) / 2.0
            > float(part_b[1]) + float(part_b[3]) / 2.0):
        shape_a, part_a = shape_b, part_b
    top, bottom = float(part_a[1]), float(part_a[1]) + float(part_a[3])
    texts = []
    for line in (shape_a.get("text_metrics") or {}).get("measured_lines") or []:
        box = line.get("bbox_in") if isinstance(line, dict) else None
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            continue
        if float(box[1]) < bottom and float(box[1]) + float(box[3]) > top:
            texts.append(str(line.get("text") or ""))
    return "".join(texts) if texts else str(shape_a.get("text") or "")


def _stacked_without_descender(box_a, box_b, upper_text: str | None) -> bool:
    if upper_text is None or not any(ch.isalnum() for ch in upper_text):
        return False
    if _DESCENDER_GLYPHS.intersection(upper_text):
        return False
    a_bottom = float(box_a[1]) + float(box_a[3])
    b_bottom = float(box_b[1]) + float(box_b[3])
    width = (
        min(float(box_a[0]) + float(box_a[2]), float(box_b[0]) + float(box_b[2]))
        - max(float(box_a[0]), float(box_b[0]))
    )
    height = min(a_bottom, b_bottom) - max(float(box_a[1]), float(box_b[1]))
    return width > height


def _glyph_boxes_can_graze(box_a, box_b, upper_text: str | None) -> bool:
    minor = _intersection_minor_axis(box_a, box_b)
    if minor * 72.0 > _GLYPH_CONTACT_MAX_DEPTH_PT:
        return False
    if _stacked_without_descender(box_a, box_b, upper_text):
        return False
    max_depth = _GLYPH_GRAZE_MAX_DEPTH_SHARE * min(float(box_a[3]), float(box_b[3]))
    return minor <= max_depth


def _load_slide_pixels(png: str):
    import numpy as np
    from core.extract.textlayer import _page_pixels
    return np, _page_pixels(png)


def _load_glyph_render(png: str):
    import numpy as np
    from scipy import ndimage
    from core.extract.textlayer import _page_pixels
    return np, ndimage, _page_pixels(png)


def _box_to_render_px(box, slide_w: float, slide_h: float,
                      width: int, height: int) -> tuple[int, int, int, int]:
    x, y, w, h = (float(v) for v in box)
    return (
        int(x / slide_w * width),
        int(y / slide_h * height),
        int((x + w) / slide_w * width + 0.9999),
        int((y + h) / slide_h * height + 0.9999),
    )


def _core_ink_floor(distance, mask) -> float:
    values = distance[mask]
    peak = float(values.max()) if values.size else 0.0
    return max(_GLYPH_INK_DISTANCE_SQ, 0.25 * peak)


def _crop_glyph_ink(np_mod, pixels, px_a, px_b, x0: int, y0: int, x1: int, y1: int):
    ax0, ay0, ax1, ay1 = px_a
    bx0, by0, bx1, by1 = px_b
    crop = pixels[y0:y1, x0:x1].astype(np_mod.int32)
    quantised = (crop // 8).reshape(-1, 3)
    values, counts = np_mod.unique(quantised, axis=0, return_counts=True)
    background = values[int(counts.argmax())] * 8 + 4
    distance = ((crop - background[None, None, :]) ** 2).sum(axis=2)
    yy, xx = np_mod.mgrid[y0:y1, x0:x1]
    in_a = (xx >= ax0) & (xx < ax1) & (yy >= ay0) & (yy < ay1)
    in_b = (xx >= bx0) & (xx < bx1) & (yy >= by0) & (yy < by1)
    # Glyph cores only: anti-aliased halos (under half of a side's strongest
    # ink contrast) bridge two glyphs a pixel apart without them touching.
    floor_a = _core_ink_floor(distance, in_a & ~in_b)
    floor_b = _core_ink_floor(distance, in_b & ~in_a)
    floor = np_mod.where(
        in_a & ~in_b, floor_a,
        np_mod.where(in_b & ~in_a, floor_b, min(floor_a, floor_b)),
    )
    return distance > floor, in_a, in_b


def _prepare_glyph_crop(slide: dict, slide_size, box_a, box_b, abstain: bool):
    png = (slide.get("render") or {}).get("png")
    if not png or not slide_size:
        return False, None
    try:
        np_mod, _ndimage, pixels = _load_glyph_render(png)
    except _RENDER_LOAD_ERRORS:
        return abstain, None
    height, width = pixels.shape[:2]
    slide_w, slide_h = (float(v) for v in slide_size)
    if slide_w <= 0 or slide_h <= 0:
        return abstain, None
    px_a = _box_to_render_px(box_a, slide_w, slide_h, width, height)
    px_b = _box_to_render_px(box_b, slide_w, slide_h, width, height)
    x0, y0 = max(0, min(px_a[0], px_b[0])), max(0, min(px_a[1], px_b[1]))
    x1, y1 = min(width, max(px_a[2], px_b[2])), min(height, max(px_a[3], px_b[3]))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return abstain, None
    ink, in_a, in_b = _crop_glyph_ink(np_mod, pixels, px_a, px_b, x0, y0, x1, y1)
    return True, (ink, in_a, in_b, px_a, px_b, x0, y0, width / (slide_w * 72.0))


def _glyphs_apart(slide: dict, slide_size, box_a, box_b,
                  upper_text: str | None = None,
                  pixel_only: bool = False, fused_only: bool = False) -> bool:
    if not pixel_only and not _glyph_boxes_can_graze(box_a, box_b, upper_text):
        return False
    fallback, crop_data = _prepare_glyph_crop(slide, slide_size, box_a, box_b, pixel_only)
    if crop_data is None:
        return fallback
    ink, in_a, in_b, px_a, px_b, x0, y0, px_per_pt = crop_data
    if not pixel_only and _upper_body_at_overlap(ink, px_a, px_b, x0, y0):
        return False
    if not pixel_only and not fused_only and _lines_interpenetrate(
            ink, in_a, in_b, (px_a[1] + px_a[3]) <= (px_b[1] + px_b[3])):
        return False
    return _ink_components_apart(ink, in_a, in_b, px_per_pt, fused_only)


#: Rows the upper line's own ink may reach past the lower line's ink top
#: before the two lines share rows (anti-aliasing and rounding: 1px).
_INTERPENETRATION_MIN_PX = 2


def _lines_interpenetrate(ink, in_a, in_b, a_is_upper: bool) -> bool:
    pass
    import numpy as np
    from scipy import ndimage
    labels, count = ndimage.label(ink & (in_a | in_b))
    if count == 0:
        return False
    index = np.arange(1, count + 1)
    only_a = ndimage.sum(in_a & ~in_b, labels, index) > 0
    only_b = ndimage.sum(in_b & ~in_a, labels, index) > 0
    own_a = np.concatenate(([False], only_a & ~only_b))[labels]
    own_b = np.concatenate(([False], only_b & ~only_a))[labels]
    shared_cols = np.flatnonzero((in_a & in_b).any(axis=0))
    if shared_cols.size == 0:
        return False
    cols = slice(int(shared_cols.min()), int(shared_cols.max()) + 1)
    upper, lower = (own_a, own_b) if a_is_upper else (own_b, own_a)
    upper_rows = np.flatnonzero(upper[:, cols].any(axis=1))
    lower_rows = np.flatnonzero(lower[:, cols].any(axis=1))
    if upper_rows.size == 0 or lower_rows.size == 0:
        return False
    return int(upper_rows.max()) - int(lower_rows.min()) >= _INTERPENETRATION_MIN_PX


def _ink_components_apart(ink, in_a, in_b, px_per_pt: float,
                          fused_only: bool = False) -> bool:
    """No ink component joins the two boxes' exclusive areas, and none of
    glyph size sits wholly in their shared area (whose owner is unknown).
    With ``fused_only`` only the first clause counts."""
    import numpy as np
    from scipy import ndimage
    labels, count = ndimage.label(ink & (in_a | in_b))
    if count == 0:
        return fused_only
    index = np.arange(1, count + 1)
    only_a = ndimage.sum(in_a & ~in_b, labels, index) > 0
    only_b = ndimage.sum(in_b & ~in_a, labels, index) > 0
    sizes = ndimage.sum(np.ones_like(labels), labels, index)
    # A detached i-dot or accent sitting in the shared rows is too small to be
    # a glyph printed over another; anything larger stays ambiguous.
    glyph = sizes > (2.5 * px_per_pt) ** 2
    if not fused_only and np.any(~only_a & ~only_b & glyph):
        return False
    # Any glyph touching a glyph of the other frame is a collision: a

    # 2026-10-29 as a defect) as much as a title printed over its body.
    if np.any(only_a & only_b):
        return False
    return True


def _glyphs_touch(slide: dict, slide_size, box_a, box_b) -> bool:
    """Ink boxes overlapping by less than the collision floor still collide
    when the render shows their glyphs fused. Abstains to False (no
    collision) without a render, as the box overlap alone is noise."""
    png = (slide.get("render") or {}).get("png")
    if not png or not slide_size:
        return False
    return not _glyphs_apart(slide, slide_size, box_a, box_b, pixel_only=True)


def _glyphs_fused(slide: dict, slide_size, box_a, box_b) -> bool:
    """A single ink component runs from one box's exclusive area into the
    other's. Abstains to False without a render: a line slot alone is no
    evidence of a collision."""
    png = (slide.get("render") or {}).get("png")
    if not png or not slide_size:
        return False
    return not _glyphs_apart(slide, slide_size, box_a, box_b,
                             pixel_only=True, fused_only=True)


def _iou(a, b) -> float:
    return iou(a, b)


def _has_text(shape: dict) -> bool:
    return bool((shape.get("text") or "").strip())


def _scenery_tiles(slide: dict, min_members: int = 40,
                   slide_size: tuple[float, float] | None = None,
                   min_bands: int = 3, span_share: float = 0.98,
                   max_ornament_in2: float = 0.5) -> set[str]:
    pass
    members: dict[str, list[dict]] = {}
    for shape in slide.get("shapes") or []:
        gid = shape.get("group_id")
        if gid is not None:
            members.setdefault(str(gid), []).append(shape)
    out: set[str] = set()
    for group in members.values():
        if any(_has_text(s) or s.get("type") in ("picture", "chart", "table")
               for s in group):
            continue
        bands = False
        if slide_size is not None and len(group) >= min_bands:
            slide_w, slide_h = slide_size
            spans = 0
            ornaments_only = True
            for s in group:
                _x, _y, w, h = bbox_of(s)
                if w >= span_share * slide_w or h >= span_share * slide_h:
                    spans += 1
                elif w * h > max_ornament_in2:
                    ornaments_only = False
            bands = spans >= min_bands and ornaments_only
        if len(group) < min_members and not bands:
            continue
        out.update(str(s.get("id")) for s in group)
    return out


def _is_chrome_and_label(a: dict, b: dict) -> bool:
    """A coincident visual shape plus its text label is one authored object."""
    if _has_text(a) == _has_text(b):
        return False
    a_share, b_share = containment(a, b)
    same_place = _iou(a, b) >= 0.9 or min(a_share, b_share) >= 0.9
    return same_place


def _is_container_pair(a: dict, b: dict,
                       tolerance_in: float = 0.03) -> bool:
    """A filled, textless plate behind a contained child is deliberate."""
    for outer, inner in ((a, b), (b, a)):
        if not contains(outer, inner, tolerance_in):
            continue
        if _has_text(outer) or not (outer.get("fill") or {}).get("hex"):
            continue
        if outer.get("z") is not None and inner.get("z") is not None:
            if int(outer["z"]) >= int(inner["z"]):
                continue
        return True
    return False


def _is_decoration(shape, slide_area: float) -> bool:
    """Background plates and full-bleed art are expected to sit under content."""
    if shape["type"] in ("group", "connector"):
        return True
    covers_page = _area(shape) >= 0.9 * slide_area
    has_text = bool((shape.get("text") or "").strip())
    if covers_page and not has_text:
        return True
    # Textless auto-shapes are plates, accents, masks or ornamental geometry.
    # Their authored bbox may intentionally bleed beyond the slide; cropping
    # them is a visual design choice, not missing content. Pictures, charts and
    # tables remain content and are still checked.
    if shape["type"] == "shape" and not has_text:
        return True
    return False


def _content_shapes(slide, slide_area, ignore_kinds=()):
    out = []
    for sp in slide["shapes"]:
        if sp["type"] in ignore_kinds or sp["type"] == "group":
            continue
        if _is_decoration(sp, slide_area):
            continue
        if _area(sp) <= 0:
            continue
        out.append(sp)
    return out


def _horizontal_overflow_entry(slide: dict, sp: dict, over_h: float, size_in: float) -> dict:
    return {
        "slide": slide["slide_index"], "shape": sp["id"],
        "overflow_in": round(over_h, 3),
        "overflow_pt": round(over_h * 72.0, 1),
        "overflow_em": round(over_h / size_in, 2) if size_in else None,
        "overflow_axis": "horizontal",
        "size_pt": round(size_in * 72.0, 1) or None,
        "severity": "diagnostic",
        "source": "rendered",
        "reason": ("文本框横向边界不可见；仅在造成越卡片、"
                   "文字碰撞或越画布时由对应检查计分"),
        "text": (sp.get("text") or "")[:60],
    }


def _vertical_overflow_entry(slide: dict, sp: dict, over_v: float,
                             size_in: float, hard: bool) -> dict:
    return {
        "slide": slide["slide_index"], "shape": sp["id"],
        "overflow_in": round(over_v, 3),
        "overflow_pt": round(over_v * 72.0, 1),
        "overflow_em": round(over_v / size_in, 2) if size_in else None,
        "overflow_axis": "vertical",
        "size_pt": round(size_in * 72.0, 1) or None,
        "severity": "hard" if hard else "soft",
        "source": "rendered",
        "text": (sp.get("text") or "")[:60],
    }


def _measured_frame_overflow(slide: dict, sp: dict, sh: float, tol_in: float,
                             hard_in: float, descent_em: float,
                             line_em: float) -> tuple[dict | None, dict | None] | None:
    tmx = sp.get("text_metrics")
    if not tmx or not (sp.get("text") or "").strip() or not bool(tmx.get("measured")):
        return None
    over_v = float(tmx.get("measured_overflow_vertical_in") or 0.0)
    over_h = float(tmx.get("measured_overflow_horizontal_in") or 0.0)
    if tmx.get("autofit_grows"):
        _, y, _, h = sp.get("bbox") or (0.0, 0.0, 0.0, 0.0)
        eff_h = float(tmx.get("effective_height_in") or h)
        off_slide = (float(y) + eff_h) - sh
        if off_slide > over_v:
            over_v = off_slide
    size_in = (_last_run_size_pt(sp) or 0.0) / 72.0
    room = max(tol_in, descent_em * size_in)
    horiz = _horizontal_overflow_entry(slide, sp, over_h, size_in) if over_h > room else None
    vert = None
    if over_v > room:
        hard = over_v > max(hard_in, line_em * size_in)
        vert = _vertical_overflow_entry(slide, sp, over_v, size_in, hard)
    return horiz, vert


def _no_overflow_clean_result(total: int, measured_count: int,
                              horizontal_extensions: list,
                              uncertain: list, basis: str) -> CheckResult:
    message = f"{total} 个文本对象文字均完整显示（{basis}）"
    if horizontal_extensions:
        message += (f"（另有 {len(horizontal_extensions)} 个对象横向越过"
                    "不可见文本框边界；本项不计分，可见后果由越卡片、"
                    "碰撞和越画布检查负责）")
    if uncertain:
        message += f"（另有 {len(uncertain)} 个缺字体文本框仅作提醒）"
    return ok("no_overflow", message,
              {"uncertain_missing_font": uncertain[:20],
               "horizontal_extensions": horizontal_extensions[:50],
               "horizontal_extension_count": len(horizontal_extensions),
               "measured_frames": measured_count, "total_frames": total})


@checker("no_overflow", category=CAT, default_level="blocker", default_weight=3.0)
def no_overflow(state: dict, tolerance_pt: float = 2.0,
                hard_pt: float = 8.0, descent_em: float = 0.5,
                line_em: float = 1.0) -> CheckResult:
    """Text must fit inside its own frame."""
    tol_in = float(tolerance_pt) / 72.0
    hard_in = float(hard_pt) / 72.0
    sh = float(state["deck"]["slide_size_in"][1])
    offenders = []
    horizontal_extensions = []
    uncertain: list = []
    total = 0
    measured_count = 0
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            if sp.get("type") == "table":
                if not (sp.get("table") or {}).get("measured"):
                    continue
                total += 1
                measured_count += 1
                entry = _table_overflow(slide, sp, sh, tol_in)
                if entry:
                    offenders.append(entry)
                continue
            frame_res = _measured_frame_overflow(
                slide, sp, sh, tol_in, hard_in, descent_em, line_em)
            if frame_res is None:
                continue
            total += 1
            measured_count += 1
            horiz, vert = frame_res
            if horiz is not None:
                horizontal_extensions.append(horiz)
            if vert is not None:
                offenders.append(vert)
    if not total:
        return ok("no_overflow", "无文本框需要检查")
    basis = "按渲染实测"
    if not offenders:
        return _no_overflow_clean_result(
            total, measured_count, horizontal_extensions, uncertain, basis)
    hard_offenders = [o for o in offenders if o["severity"] == "hard"]
    score = 1.0 - float(len(offenders)) / total
    evidence = {
        "offenders": offenders[:50],
        "horizontal_extensions": horizontal_extensions[:50],
        "horizontal_extension_count": len(horizontal_extensions),
        "uncertain_missing_font": uncertain[:20],
        "tolerance_pt": tolerance_pt,
        "hard_pt": hard_pt,
        "descent_em": descent_em,
        "line_em": line_em,
        "measured_frames": measured_count,
        "total_frames": total,
    }
    if hard_offenders:
        evidence["content_loss"] = True
    return partial("no_overflow", score,
                   f"{len(offenders)}/{total} 个文本对象文字纵向溢出（{basis}）"
                   + (f"（{len(hard_offenders)} 处内容被裁切/移出画布）"
                      if hard_offenders else ""),
                   evidence)


def _is_painted(shape: dict) -> bool:
    """Whether the shape puts any colour on the page."""
    fill = shape.get("fill") or {}
    return bool(opaque_hex(fill) or has_visual_fill(fill)
                or shape.get("type") == "picture")


def _is_rule_like_plate(shape: dict,
                        max_thickness_pt: float = 4.0,
                        min_aspect: float = 8.0) -> bool:
    """Whether a painted rectangle is a rule rather than a text container.

    Thin rules often cross a title by design.  Their top edge is therefore a
    terrible ownership anchor: treating a 1.5pt full-width rule as a card made
    the title appear to overflow a zero-height container.
    """
    _x, _y, width, height = bbox_of(shape)
    short, long = min(width, height), max(width, height)
    return bool(
        short > 0.0
        and short * 72.0 <= max_thickness_pt
        and long / short >= min_aspect
    )


def _is_footer_furniture_pair(text: dict, plate: dict,
                              slide_size) -> bool:
    """A short text label authored on a wide bottom footer band.

    This is page furniture, not content owned by a card.  The distinction
    matters for right-aligned footer slugs: their authored frame commonly ends
    exactly at the band's edge, while the renderer's final glyph line box can
    extend a few points farther.  Charging that as ``text_within_card`` reports
    an invisible authoring boundary, not a visible defect.

    Placement alone is intentionally not enough.  Both objects must carry the
    narrow footer signature: a very wide, very short plate in the bottom 16% of
    the page, and a short text line starting on that plate.  A bottom content
    card remains in scope as soon as it is taller or less band-like.
    """
    slide_w, slide_h = slide_size
    _tx, ty, _tw, th = bbox_of(text)
    _px, py, pw, ph = bbox_of(plate)
    # A slug is one line. Text the renderer wrapped onto a second line has
    # outgrown the band it was written on, and that line is what spills off it

    # bar onto the white page, where it can no longer be read).
    lines = (text.get("text_metrics") or {}).get("measured_line_count")
    if isinstance(lines, int) and lines >= 2:
        return False
    return bool(
        py >= 0.84 * slide_h
        and ph <= 0.08 * slide_h
        and pw >= 0.75 * slide_w
        and ty >= py - 0.01
        and ty <= py + ph + 0.01
        and th <= 0.08 * slide_h
    )


#: Full-width marks that reserve a whole em but paint only its leading third.
#: A line ending in one of these reports a line-box right edge up to ~0.7em
#: beyond its last painted pixel, with nothing drawn in between.
_TRAILING_FULL_WIDTH = "。，、；：！？》）】」』〉”’…—"


def _trailing_full_width_slack_in(shape: dict, size_pt: float | None) -> float:
    """How far past the last glyph this line's box may legitimately reach.

    Only the final mark matters, and only when it is full width: Latin
    punctuation is proportionally set, so its advance and its ink end together.
    """
    if not size_pt:
        return 0.0
    metrics = shape.get("text_metrics") or {}
    line = (metrics.get("measured_last_line_text") or "").rstrip()
    if not line or line[-1] not in _TRAILING_FULL_WIDTH:
        return 0.0
    return float(size_pt) / 72.0


#: A painted plate this large that still hosts several smaller content cards is
#: a section/timeline backdrop, not the card a label "sits on". Charging a
#: timeline date against that panel's left edge invents an
#: overflow the reader never sees as leaving a card.
_REGION_BACKDROP_MIN_AREA_SHARE = 0.35
_REGION_BACKDROP_MIN_NESTED = 2
_REGION_NESTED_MAX_AREA_SHARE = 0.25


def _is_nested_card_candidate(other: dict, plate_id, plate_box: tuple,
                              plate_area: float, slide_area: float) -> bool:
    if other.get("id") == plate_id:
        return False
    if str(other.get("type") or "") != "shape" or not _is_painted(other):
        return False
    if (other.get("text") or "").strip():
        return False
    nx, ny, nw, nh = bbox_of(other)
    nested_area = max(0.0, nw) * max(0.0, nh)
    if nested_area <= 0 or nested_area >= 0.90 * plate_area:
        return False
    if nested_area >= _REGION_NESTED_MAX_AREA_SHARE * slide_area:
        return False
    ox, oy, ow, oh = plate_box
    tol = 0.02
    return bool(
        nx >= ox - tol and ny >= oy - tol
        and nx + nw <= ox + ow + tol
        and ny + nh <= oy + oh + tol
    )


def _is_region_backdrop(slide: dict, plate: dict, slide_size) -> bool:
    """True when `plate` is a large section backdrop hosting nested content cards."""
    slide_w, slide_h = (float(v) for v in slide_size)
    slide_area = slide_w * slide_h
    ox, oy, ow, oh = bbox_of(plate)
    plate_area = max(0.0, ow) * max(0.0, oh)
    if plate_area < _REGION_BACKDROP_MIN_AREA_SHARE * slide_area:
        return False
    nested = 0
    plate_id = plate.get("id")
    plate_box = (ox, oy, ow, oh)
    for other in slide.get("shapes") or []:
        if _is_nested_card_candidate(other, plate_id, plate_box, plate_area, slide_area):
            nested += 1
            if nested >= _REGION_BACKDROP_MIN_NESTED:
                return True
    return False


def _is_eligible_card_plate(other: dict, shape: dict,
                            slide_w: float, slide_h: float) -> bool:
    if other["id"] == shape["id"] or other.get("z", 0) >= shape.get("z", 0):
        return False
    if not _is_painted(other) or other.get("geometry") == "custom":
        return False
    if _is_rule_like_plate(other):
        return False
    _ox, _oy, ow, oh = bbox_of(other)
    return not (ow >= slide_w - 0.01 and oh >= slide_h - 0.01)


def _is_cropped_tint_ornament(other_box: tuple, slide_w: float,
                              slide_h: float, low_alpha: bool) -> bool:
    if not low_alpha:
        return False
    _ox, _oy, ow, oh = other_box
    other_area = max(0.0, ow) * max(0.0, oh)
    slide_area = slide_w * slide_h
    visible_area = intersection_area(other_box, (0.0, 0.0, slide_w, slide_h))
    visible_share = visible_area / other_area if other_area > 0 else 0.0
    return other_area >= 0.20 * slide_area and visible_share < 0.65


def _higher_z_shape(current: dict | None, candidate: dict) -> dict:
    if current is None or candidate.get("z", 0) > current.get("z", 0):
        return candidate
    return current


def _card_under(slide: dict, shape: dict, slide_size) -> dict | None:
    """The painted plate a text frame starts on, or None if it sits on the page."""
    slide_w, slide_h = slide_size
    x, y, w, _h = bbox_of(shape)
    card = None
    tint = None
    for other in slide["shapes"]:
        if not _is_eligible_card_plate(other, shape, slide_w, slide_h):
            continue
        ox, oy, ow, oh = bbox_of(other)
        alpha = (other.get("fill") or {}).get("alpha")
        low_alpha = isinstance(alpha, (int, float)) and float(alpha) <= 0.25
        if _is_cropped_tint_ornament((ox, oy, ow, oh), slide_w, slide_h, low_alpha):
            continue
        if _is_region_backdrop(slide, other, slide_size):
            continue
        if not _plate_holds_frame((x, w), (ox, ow)) or not (oy <= y + 1e-3 <= oy + oh):
            continue
        if low_alpha:
            tint = _higher_z_shape(tint, other)
        else:
            card = _higher_z_shape(card, other)
    return card or tint


def _card_under_offslide_frame(slide: dict, shape: dict, ink_bbox, slide_size) -> dict | None:
    if ink_bbox is None:
        return None
    sw, _sh = (float(v) for v in slide_size)
    x, y, w, h = bbox_of(shape)
    if -0.01 <= x and x + w <= sw + 0.01:
        return None
    ix, _iy, iw, _ih = ink_bbox
    proxy = dict(shape, bbox=[ix, y, iw, h])
    return _card_under(slide, proxy, slide_size)


_BADGE_MAX_PAGE_AREA_SHARE = 0.03
_BADGE_MIN_TEXT_OVERLAP_SHARE = 0.50
_BADGE_BACKGROUND_DELTA_E = 3.0


def _is_same_fill_lower_shape(other: dict, shape: dict, background: tuple) -> bool:
    if other.get("id") == shape.get("id"):
        return False
    if int(other.get("z") or 0) >= int(shape.get("z") or 0):
        return False
    if str(other.get("type") or "") != "shape" or not _is_painted(other):
        return False
    fill = parse_hex((other.get("fill") or {}).get("hex"))
    return fill is not None and delta_e00(background, fill) <= _BADGE_BACKGROUND_DELTA_E


def _matching_text_plate(slide: dict, shape: dict, slide_size,
                         text_box: tuple) -> dict | None:
    """Prefer the small painted plate the rendered glyphs actually sit on."""
    background = parse_hex(
        (shape.get("text_metrics") or {}).get("measured_text_background"))
    if background is None:
        return None
    slide_area = float(slide_size[0]) * float(slide_size[1])
    tx, ty, tw, th = (float(value) for value in text_box)
    text_area = max(0.0, tw) * max(0.0, th)
    if text_area <= 0:
        return None
    centre = (tx + tw / 2.0, ty + th / 2.0)
    matches = []
    for other in slide.get("shapes") or []:
        if not _is_same_fill_lower_shape(other, shape, background):
            continue
        ox, oy, ow, oh = bbox_of(other)
        plate_area = max(0.0, ow) * max(0.0, oh)
        if plate_area <= 0 or plate_area > _BADGE_MAX_PAGE_AREA_SHARE * slide_area:
            continue
        if not (ox <= centre[0] <= ox + ow and oy <= centre[1] <= oy + oh):
            continue
        if intersection_area(text_box, (ox, oy, ow, oh)) < _BADGE_MIN_TEXT_OVERLAP_SHARE * text_area:
            continue
        matches.append((plate_area, -int(other.get("z") or 0), other))
    return min(matches, key=lambda item: (item[0], item[1]))[2] if matches else None


def _text_vertical_bounds(shape: dict) -> tuple[float, float] | None:
    """Top/bottom of renderer-attributed visible glyph ink, or ``None``.

    PDF line boxes include descent and line-leading regions that contain no
    painted pixels. When a raster ink box is available it is the evaluated
    visual boundary and must take precedence for card-edge decisions.
    """
    ink = _measured_text_ink_bbox(shape)
    if ink is not None:
        _x, y, _w, h = ink
        return y, y + h
    tmx = shape.get("text_metrics") or {}
    measured_top = tmx.get("measured_text_top_in")
    measured_bottom = tmx.get("measured_text_bottom_in")
    if (not tmx.get("measured") or measured_top is None
            or measured_bottom is None):
        return None
    return float(measured_top), float(measured_bottom)


def _has_measured_text_bbox(shape: dict) -> bool:
    tmx = shape.get("text_metrics") or {}
    box = tmx.get("measured_text_bbox_in")
    return bool(tmx.get("measured") and isinstance(box, (list, tuple))
                and len(box) == 4)


def _measured_text_ink_bbox(shape: dict):
    """Raster-verified visible ink bbox, never a PDF typographic line box."""
    tmx = shape.get("text_metrics") or {}
    box = tmx.get("measured_text_ink_bbox_in")
    if (tmx.get("horizontal_measurement") == "raster_ink"
            and isinstance(box, (list, tuple)) and len(box) == 4):
        return tuple(float(value) for value in box)
    return None


#: A renderer line is lost when painted ink spans less than this share of it.
#: Under half so a line box's side bearings and trailing space cannot trip it;
#: a stray dot left by the mask still does.
_LOST_LINE_INK_WIDTH_SHARE = 0.5


def _lost_line_boxes(shape: dict, parts: list) -> list:
    """Renderer lines of a frame that the raster measured no ink for.

    Ink measurement masks out every neighbouring frame's line boxes, so the
    line that collides with a neighbour is the one left with nothing to
    measure (for example, a label printed over a neighbouring figure leaves
    only a separate line's ink in its frame). Comparing ink only would
    then find the two frames apart precisely because they collide.
    """
    lost = []
    for line in (shape.get("text_metrics") or {}).get("measured_lines") or []:
        box = line.get("bbox_in") if isinstance(line, dict) else None
        # A bullet or a display quote mark on its own line is not a line of

        if (not isinstance(box, (list, tuple)) or len(box) != 4
                or not any(ch.isalnum() for ch in str(line.get("text") or ""))):
            continue
        lx, ly, lw, lh = (float(value) for value in box)
        if lw <= 0 or lh <= 0:
            continue
        spanned = 0.0
        for px, py, pw, ph in parts:
            if min(ly + lh, py + ph) - max(ly, py) > 0:
                spanned += max(0.0, min(lx + lw, px + pw) - max(lx, px))
        if spanned / lw < _LOST_LINE_INK_WIDTH_SHARE:
            lost.append((lx, ly, lw, lh))
    return lost


def _alnum_line_boxes(shape: dict) -> list:
    lines = []
    for line in (shape.get("text_metrics") or {}).get("measured_lines") or []:
        box = line.get("bbox_in") if isinstance(line, dict) else None
        if (isinstance(box, (list, tuple)) and len(box) == 4
                and any(ch.isalnum() for ch in str(line.get("text") or ""))):
            lines.append(tuple(float(v) for v in box))
    return lines


_ABUT_MIN_DEPTH_SHARE = 0.15


def _abutting_line_slots(shape: dict, parts: list, other_parts: list,
                         other: dict | None = None) -> list:
    pass
    pixel = _ink_pixel_in(shape)
    if not pixel:
        return []
    flush = INK_PENETRATION_MIN_PX * pixel
    lines = _alnum_line_boxes(shape)
    other_lines = _alnum_line_boxes(other) if other is not None else None
    out = []
    for px, py, pw, ph in parts:
        for qx, qy, qw, qh in other_parts:
            if min(px + pw, qx + qw) - max(px, qx) <= 0:
                continue
            below = abs((py + ph) - qy) <= flush   # this part ends where the other starts
            above = abs(py - (qy + qh)) <= flush
            if not (below or above):
                continue
            edge = py + ph if below else py
            if other_lines is not None and not any(
                    oy + max(flush, _ABUT_MIN_DEPTH_SHARE * oh) < edge
                    < oy + oh - max(flush, _ABUT_MIN_DEPTH_SHARE * oh)
                    and min(ox + ow, qx + qw) - max(ox, qx) > 0
                    for ox, oy, ow, oh in other_lines):
                continue
            for lx, ly, lw, lh in lines:
                margin = max(flush, _ABUT_MIN_DEPTH_SHARE * lh)
                if (ly + margin < edge < ly + lh - margin
                        and min(lx + lw, qx + qw) - max(lx, qx) > 0
                        and (lx, ly, lw, lh) not in out):
                    out.append((lx, ly, lw, lh))
    return out


def _collision_boxes(shape: dict, fallback):
    """Ink boxes to collide, and the basis they were measured on.

    A multi-line frame contributes the lines above and its last line as two
    boxes, so a short last line does not leave an empty corner of the union
    for a neighbour to collide with. The boxes belong to one frame and are
    never compared with each other. Without raster ink the line box stands in.
    """
    tmx = shape.get("text_metrics") or {}
    boxes = []
    if tmx.get("horizontal_measurement") == "raster_ink":
        for box in tmx.get("measured_ink_parts_in") or []:
            if not (isinstance(box, (list, tuple)) and len(box) == 4):
                continue
            x, y, w, h = (float(value) for value in box)
            if w > 0 and h > 0:
                boxes.append((x, y, w, h))
    if boxes:
        return boxes, "raster_ink"
    ink = _measured_text_ink_bbox(shape)
    if ink is not None:
        return [ink], "raster_ink"
    return [fallback], "pdf_line_box"


def _fused_inline_slots(slide, slide_size, a, b, slot_a, slot_b):
    """Recover fused strokes between a display number and its inline label."""
    (left, number), (right, _) = sorted(((slot_a, a), (slot_b, b)), key=lambda item: item[0][0])
    if not left[0] < right[0] < left[0] + left[2] < right[0] + right[2]:
        return None
    if left[3] < 2 * right[3] or not re.fullmatch(
            r"[+−-]?\d[\d,，]*(?:[.．]\d+)?", (number.get("text") or "").strip()):
        return None
    vertical_overlap = min(left[1] + left[3], right[1] + right[3]) - max(left[1], right[1])
    if vertical_overlap < .75 * min(left[3], right[3]):
        return None
    if any(len((shape.get("text_metrics") or {}).get("measured_lines") or []) != 1
           for shape in (a, b)):
        return None
    # For very different type sizes, the bigger glyph can extend outside
    # the smaller line's crop. The fused component touches that crop's edge
    # and is discarded by ink attribution. Require a component joining the
    # two PDF slots on the full render before recovering the collision.
    if not _glyphs_fused(slide, slide_size, slot_a, slot_b):
        return None
    overlap = intersection_area(slot_a, slot_b)
    return overlap / min(bbox_area(slot_a), bbox_area(slot_b)), overlap, slot_a, slot_b


#: Share of an inner frame's ink box that must lie in the leading between two
#: lines of another frame before it counts as printed into that paragraph.
_INTERLEAVE_MIN_COVERAGE = 0.8


def _line_glyph_bands(shape: dict) -> list[tuple[float, float, float, float]]:
    """PDF line boxes trimmed to their glyph band (leading and descent off)."""
    bands = []
    for line in (shape.get("text_metrics") or {}).get("measured_lines") or []:
        box = line.get("bbox_in") if isinstance(line, dict) else None
        if isinstance(box, (list, tuple)) and len(box) == 4 and box[2] > 0 and box[3] > 0:
            x, y, w, h = (float(v) for v in box)
            bands.append((x, y + .15 * h, w, .65 * h))
    return bands


def _interleaved_part(outer: dict, inner_boxes: list):
    """An ink box of another frame printed between two lines of `outer`.

    Raster attribution gives each pixel to one frame, so a caption printed into
    the leading of a paragraph comes back as ink boxes that abut the
    paragraph's line ink without sharing any area, and the part-intersection
    test never sees it (for example, a source caption sitting between two
    consecutive body lines with 0.0pt gap). The test here is positional instead: the inner box
    sits between the glyph bands of two consecutive lines of `outer` that it
    overlaps horizontally. A caption under a single-line numeral has no line
    below it and is untouched. Returns (coverage, area, slot, part) or None.
    """
    bands = _line_glyph_bands(outer)
    if len(bands) < 2:
        return None
    for part in inner_boxes:
        px, py, pw, ph = (float(v) for v in part)
        if pw <= 0 or ph <= 0:
            continue
        mid = py + ph / 2.0

        def overlaps(band):
            shared = min(px + pw, band[0] + band[2]) - max(px, band[0])
            return shared >= 0.5 * min(pw, band[2])

        above = [b for b in bands if b[1] + b[3] <= mid and overlaps(b)]
        below = [b for b in bands if b[1] >= mid and overlaps(b)]
        if not above or not below:
            continue
        upper = max(above, key=lambda b: b[1])
        lower = min(below, key=lambda b: b[1])
        left = min(upper[0], lower[0])
        right = max(upper[0] + upper[2], lower[0] + lower[2])
        slot = (left, upper[1], right - left, lower[1] + lower[3] - upper[1])
        area = intersection_area((px, py, pw, ph), slot)
        coverage = area / (pw * ph)
        if coverage >= _INTERLEAVE_MIN_COVERAGE:
            return coverage, area, slot, (px, py, pw, ph)
    return None


def _frame_is_painted(shape: dict) -> bool:
    """Whether the frame itself is visible: a fill or an outline is drawn."""
    fill = shape.get("fill") or {}
    kind = str(fill.get("type") or "").lower()
    alpha = fill.get("alpha")
    if ("solid" in kind or "gradient" in kind) and (
            alpha is None or float(alpha) >= 0.05):
        return True
    line = shape.get("line") or {}
    width = line.get("width_pt")
    return isinstance(width, (int, float)) and float(width) > 0


#: Share of a line box below the glyphs when no unclipped line of the same
#: frame is available to measure it on.
_LINE_BOTTOM_AIR_SHARE = 0.12
#: Clipped ink stops within this many ems of the canvas edge: strokes touching
#: the edge are dropped, the rest of the glyph row is not.
_CLIPPED_REACH_EM = 2.0


def _max_font_in(shape: dict) -> float:
    sizes = [float(run.get("size_pt") or para.get("font_pt") or 0)
             for para in shape.get("paragraphs") or []
             for run in para.get("runs") or [{}]]
    sizes += [float(para.get("font_pt") or 0) for para in shape.get("paragraphs") or []]
    return max(sizes + [0.0]) / 72.0


def _line_bottom_air(shape: dict) -> float | None:
    """Line-box air below the glyphs, measured on the frame's unclipped lines."""
    tmx = shape.get("text_metrics") or {}
    lines = [line.get("bbox_in") for line in tmx.get("measured_lines") or []]
    parts = tmx.get("measured_ink_parts_in") or []
    if len(lines) < 2 or len(parts) < 2 or not all(
            isinstance(box, (list, tuple)) and len(box) == 4 for box in lines):
        return None
    body_bottom = float(lines[-2][1]) + float(lines[-2][3])
    ink_bottom = float(parts[0][1]) + float(parts[0][3])
    air = body_bottom - ink_bottom
    return air if air >= 0 else None


def _finite_positive_line_box(metrics: dict):
    line = metrics.get("measured_text_bbox_in")
    if not metrics.get("measured") or not isinstance(line, (list, tuple)) or len(line) != 4:
        return None
    vals = tuple(float(v) for v in line)
    if all(math.isfinite(v) for v in vals) and vals[2] > 0 and vals[3] > 0:
        return vals
    return None


def _estimated_textbox_canvas_box(shape: dict, metrics: dict):
    est_h = metrics.get("est_height_in")
    if metrics.get("measured") or not metrics.get("estimated"):
        return None
    if not str(shape.get("shape_type") or "").startswith("TEXT_BOX") or shape.get("is_placeholder"):
        return None
    if float(shape.get("rotation") or 0.0) % 360.0:
        return None
    if not isinstance(est_h, (int, float)) or est_h <= 0:
        return None
    if not (float(metrics.get("overflow_in") or 0.0) <= 0.0):
        return None
    bx, by, bw, bh = (float(v) for v in shape["bbox"])
    return (bx, by, bw, float(est_h)) if est_h < bh else None


def _clipped_bottom_air(shape: dict, line) -> float:
    lines = (shape.get("text_metrics") or {}).get("measured_lines") or []
    last = (lines[-1].get("bbox_in") if lines else None) or line
    air = _line_bottom_air(shape)
    return _LINE_BOTTOM_AIR_SHARE * float(last[3]) if air is None else air


def _extend_clipped_ink_box(shape: dict, ink: tuple,
                            slide_size: tuple[float, float] | None):
    line = (shape.get("text_metrics") or {}).get("measured_text_bbox_in")
    if slide_size is None or not isinstance(line, (list, tuple)) or len(line) != 4:
        return ink
    sw, sh = (float(value) for value in slide_size)
    left, top = ink[0], ink[1]
    right, bottom = ink[0] + ink[2], ink[1] + ink[3]
    lx, ly, lw, lh = (float(value) for value in line)
    reach = _CLIPPED_REACH_EM * _max_font_in(shape)
    if lx < 0 < left <= reach:
        left = lx
    if lx + lw > sw > right >= sw - reach:
        right = lx + lw
    if ly + lh > sh > bottom - 1e-6 and bottom >= sh - reach:
        bottom = max(bottom, ly + lh - _clipped_bottom_air(shape, line))
    return (left, top, right - left, bottom - top)


def _rotated_unmeasured_box(shape: dict, box):
    rotation = float(shape.get("rotation") or 0.0) % 360.0
    if rotation > 1e-3 and not (shape.get("text_metrics") or {}).get("measured"):
        x, y, w, h = (float(v) for v in box)
        theta = math.radians(rotation)
        cos_t, sin_t = abs(math.cos(theta)), abs(math.sin(theta))
        rw, rh = w * cos_t + h * sin_t, w * sin_t + h * cos_t
        cx, cy = x + w / 2.0, y + h / 2.0
        return (cx - rw / 2.0, cy - rh / 2.0, rw, rh)
    return box


def _canvas_box(shape: dict, slide_size: tuple[float, float] | None = None):
    """The extent of a shape that is actually drawn, for the canvas check."""
    if (shape.get("text") or "").strip() and not _frame_is_painted(shape):
        ink = _measured_text_ink_bbox(shape)
        if ink is not None:
            return _extend_clipped_ink_box(shape, ink, slide_size)
        metrics = shape.get("text_metrics") or {}
        uninked = (_finite_positive_line_box(metrics)
                   or _estimated_textbox_canvas_box(shape, metrics))
        if uninked is not None:
            return uninked
    return _rotated_unmeasured_box(shape, _effective_bbox(shape))


#: Opacity at or below which a run is a wash laid down behind the composition
#: rather than an object in it. Matches the fill threshold `_is_see_through`
#: uses, for the same reason: below roughly a third, what the reader sees is
#: mostly whatever is behind. Generators reach for this deliberately - the
#: oversized section numeral behind a heading is written at 0.09 to 0.28.
WASH_OPACITY_MAX = 0.35

#: Contrast ratio below which measured glyphs carry no edge against the surface
#: they were painted on. WCAG's floor for large text is 3.0; this is far under
#: it, so nothing legible is caught. Measured against the colour the render
#: actually put behind the glyphs, not an inferred background - guessing the
#: background is what made `min_contrast` unusable, not the quantity itself.
WASH_CONTRAST_MAX = 1.6


def _run_opacities(shape: dict) -> list[float]:
    return [float(run.get("opacity", 1.0) or 1.0)
            for para in (shape.get("paragraphs") or [])
            for run in (para.get("runs") or [])
            if (run.get("text") or "").strip()]


def _parse_six_hex_rgb(value, text_val) -> tuple[int, int, int] | None:
    if not (isinstance(value, str) and str(text_val or "").strip()):
        return None
    clean = value.lstrip("#")
    if len(clean) != 6:
        return None
    try:
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    except ValueError:
        return None


def _run_colours(shape: dict) -> list[tuple[int, int, int]]:
    colours = []
    for paragraph in shape.get("paragraphs") or []:
        for run in paragraph.get("runs") or []:
            rgb = _parse_six_hex_rgb(run.get("color"), run.get("text"))
            if rgb is not None and rgb not in colours:
                colours.append(rgb)
    return colours


#: How close a measured background must be to the other party's run colour to
#: be read as that party's ink rather than the page.
_BACKGROUND_IS_INK_DELTA_E = 3.0


def _union_box(boxes) -> tuple[float, float, float, float]:
    left = min(float(box[0]) for box in boxes)
    top = min(float(box[1]) for box in boxes)
    right = max(float(box[0]) + float(box[2]) for box in boxes)
    bottom = max(float(box[1]) + float(box[3]) for box in boxes)
    return (left, top, right - left, bottom - top)


def _blended_run_matches_bg(other: dict, background: tuple,
                            other_background: tuple) -> bool:
    for paragraph in other.get("paragraphs") or []:
        for run in paragraph.get("runs") or []:
            opacity = run.get("opacity")
            colour = parse_hex(run.get("color"))
            if not (run.get("text") or "").strip() or colour is None:
                continue
            if not (0 < (opacity or 0) < 1):
                continue
            blended = tuple(round(opacity * value + (1 - opacity) * base)
                            for value, base in zip(colour, other_background))
            if delta_e00(background, blended) <= _BACKGROUND_IS_INK_DELTA_E:
                return True
    return False


def _background_is_other_ink(shape: dict, other: dict) -> bool:
    """Was this frame's "background" sampled off the other frame's glyphs?"""
    background = parse_hex(
        (shape.get("text_metrics") or {}).get("measured_text_background"))
    if background is None:
        return False
    if any(delta_e00(background, colour) <= _BACKGROUND_IS_INK_DELTA_E
           for colour in _run_colours(other)):
        return True
    other_background = parse_hex(
        (other.get("text_metrics") or {}).get("measured_text_background"))
    a, b = text_content_bbox(shape), text_content_bbox(other)
    if other_background is None or a is None or b is None or intersection_area(a, b) <= 0:
        return False
    return _blended_run_matches_bg(other, background, other_background)


def _backdrop_reason(shape: dict, other: dict | None = None) -> str | None:
    """Why this frame's text is a backdrop rather than a colliding object.

    A collision needs two parties the reader can see. A display numeral set at
    9% opacity behind a section heading, or one painted three shades off its
    own background, overlaps that heading by every geometric measure and by
    none that matters: the heading is exactly as readable as it would be on
    the bare page, which is what the author intended when they put it there.

    Both tests answer the same question from the two places the answer can
    come from. Opacity is declared, so it is available even when the render
    could not be matched; contrast is measured, so it catches the frames whose
    colour is simply close to the background with no alpha involved.
    """
    opacities = _run_opacities(shape)
    if opacities and max(opacities) <= WASH_OPACITY_MAX:
        return f"不透明度 {max(opacities):.0%}"
    tmx = shape.get("text_metrics") or {}
    contrast = tmx.get("measured_text_contrast")
    if contrast is not None and float(contrast) < WASH_CONTRAST_MAX:
        if other is not None and _background_is_other_ink(shape, other):
            return None
        return f"与背景对比度 {float(contrast):.2f}"
    return None


#: An ink edge is located to within one render pixel, and glyph antialiasing
#: paints a halo half a pixel past the outline, so the raster box is
#: systematically a shade larger than the glyphs. A penetration under this many
#: pixels is the measurement's own resolution, not something a reader can see.
INK_PENETRATION_MIN_PX = 1.5


def _ink_pixel_in(shape: dict) -> float | None:
    tmx = shape.get("text_metrics") or {}
    pixel = tmx.get("measured_ink_pixel_in")
    try:
        pixel = float(pixel)
    except (TypeError, ValueError):
        return None
    return pixel if pixel > 0 else None


def _unpainted_line_bottom(shape: dict, painted_bottom: float) -> float | None:
    """Bottom of the lowest renderer line that has no painted ink at all.

    A line counts as unpainted when its vertical centre lies below every
    painted glyph. Returns None when every attributed line carries ink.
    """
    tmx = shape.get("text_metrics") or {}
    bottom = None
    for line in tmx.get("measured_lines") or []:
        box = line.get("bbox_in") if isinstance(line, dict) else None
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        if not (line.get("text") or "").strip():
            continue
        top, height = float(box[1]), float(box[3])
        if height <= 0 or top + height / 2.0 <= painted_bottom:
            continue
        line_bottom = top + height
        if bottom is None or line_bottom > bottom:
            bottom = line_bottom
    return bottom


def _reaches_painted_text(shape: dict, top: float, bottom: float,
                          slide: dict | None = None) -> bool:
    """Does the band [top, bottom] actually land on painted glyphs?

    A PDF line box carries leading above the ascenders and descent below the
    baseline, neither of which contains ink. A card row whose top edge lands in
    that empty strip crosses the line *box* without touching the text: for
    instance, a card row starting slightly inside an intro paragraph's line box
    with sub-pixel overlap into its ink box (under one pixel at 144dpi) still
    shows a clear white gap in the render.

    Abstains to True when no raster ink was measured: without it there is no
    evidence the band misses the glyphs, and the authored geometry stands.

    A later opaque band can also *erase* the glyphs it covers. In that case the
    ink box stops exactly at the band's near edge while the PDF line boxes still
    place text inside the band (for example, a footer colour bar truncating the
    last line at its top). Treating "no ink inside the band" as "band misses the
    text" would systematically miss that occlusion.
    """
    ink = _measured_text_ink_bbox(shape)
    pixel = _ink_pixel_in(shape)
    if ink is None or pixel is None:
        return True
    _ix, iy, _iw, ih = ink
    ink_bottom = iy + ih
    band_top, band_bottom = float(top), float(bottom)
    flush = INK_PENETRATION_MIN_PX * pixel
    overlap = min(band_bottom, ink_bottom) - max(band_top, iy)
    if overlap > flush:
        return True
    truncated_at_top = (
        abs(ink_bottom - band_top) <= flush and band_bottom > ink_bottom + flush)
    truncated_at_bottom = (
        abs(iy - band_bottom) <= flush and band_top < iy - flush)
    if not (truncated_at_top or truncated_at_bottom):
        return False
    for line in (shape.get("text_metrics") or {}).get("measured_lines") or []:
        box = line.get("bbox_in")
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            continue
        _lx, ly, _lw, lh = (float(value) for value in box)
        if min(band_bottom, ly + lh) - max(band_top, ly) > flush:
            return True
    return False


def _last_line_and_ink_sliver(shape: dict):
    tm = shape.get("text_metrics") or {}
    pixel = _ink_pixel_in(shape)
    ink = tm.get("measured_last_line_ink_bbox_in")
    lines = tm.get("measured_lines") or []
    if tm.get("horizontal_measurement") != "raster_ink" or pixel is None:
        return None
    if not 0 < pixel <= 1 / 72 or not ink or len(ink) != 4 or not lines:
        return None
    line = lines[-1]
    box = line.get("bbox_in")
    if not box or len(box) != 4 or sum(c.isalnum() for c in str(line.get("text") or "")) < 8:
        return None
    return box, ink, pixel


def _erased_last_line_sliver(shape: dict, band_top: float, band_bottom: float) -> bool:
    """A heavily erased last line can stop two pixels before a filled card."""
    sliver = _last_line_and_ink_sliver(shape)
    if sliver is None:
        return False
    (_, y, w, h), (_ix, iy, iw, ih), pixel = sliver
    if not (w > 0 and h > 0 and 0 < ih < 0.25 * h and iw >= 0.25 * w):
        return False
    if not (y <= iy < iy + ih <= y + h and 0 <= band_top - iy - ih <= 2 * pixel):
        return False
    return bool(y + 0.25 * h <= band_top <= y + 0.75 * h and band_bottom >= y + h)


#: Share of its own line box a line must keep painted to count as rendered.
LINE_INK_MIN_SHARE = 0.35
HIDDEN_LINE_MIN_COVERED_WIDTH = 0.80
HIDDEN_LINE_COVER_MIN_HEIGHT_SHARE = 0.50


def _line_ink_shares(lines: list, ink_top: float, ink_bottom: float) -> list | None:
    boxes = []
    for line in lines:
        box = line.get("bbox_in")
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            return None
        lx, ly, lw, lh = (float(value) for value in box)
        if lw <= 0 or lh <= 0:
            return None
        painted = max(0.0, min(ly + lh, ink_bottom) - max(ly, ink_top))
        boxes.append((line, (lx, ly, lw, lh), painted / lh))
    if all(share < LINE_INK_MIN_SHARE for _line, _box, share in boxes):
        return None
    return boxes


def _line_covering_visuals(line_box: tuple[float, float, float, float],
                           visuals: list[dict], shape_z: int) -> tuple[float, list[dict]]:
    lx, ly, lw, lh = line_box
    spans = []
    covers = []
    for visual in visuals:
        if int(visual.get("z") or 0) <= shape_z or not _hides_glyphs(visual):
            continue
        vx, vy, vw, vh = bbox_of(visual)
        if min(ly + lh, vy + vh) - max(ly, vy) < HIDDEN_LINE_COVER_MIN_HEIGHT_SHARE * lh:
            continue
        left, right = max(lx, vx), min(lx + lw, vx + vw)
        if right > left:
            spans.append((left, right))
            covers.append(visual)
    return _merged_interval_length(spans) / lw, covers


def _hidden_lines(shape: dict, visuals: list[dict]) -> list[dict]:
    """Lines the renderer laid out but painted nothing for, under a later cover."""
    tmx = shape.get("text_metrics") or {}
    lines = tmx.get("measured_lines") or []
    ink = _measured_text_ink_bbox(shape)
    if ink is None or len(lines) < 2:
        return []
    _ix, ink_top, _iw, ink_h = ink
    boxes = _line_ink_shares(lines, ink_top, ink_top + ink_h)
    if not boxes:
        return []
    shape_z = int(shape.get("z") or 0)
    hidden = []
    for line, line_box, share in boxes:
        if share >= LINE_INK_MIN_SHARE:
            continue
        covered, covers = _line_covering_visuals(line_box, visuals, shape_z)
        if covered < HIDDEN_LINE_MIN_COVERED_WIDTH:
            continue
        hidden.append({
            "text": (line.get("text") or "")[:80],
            "line_bbox_in": [round(value, 4) for value in line_box],
            "painted_share": round(share, 4),
            "covered_width_share": round(covered, 4),
            "covers": [item.get("id") for item in covers],
            "cover_types": sorted({str(item.get("type") or "shape") for item in covers}),
        })
    return hidden


def _hides_glyphs(shape: dict) -> bool:
    """Can this object paint over text rather than tint it?"""
    if str(shape.get("type") or "") in ("picture", "chart", "table"):
        return True
    fill = shape.get("fill") or {}
    try:
        alpha = fill.get("alpha")
        if alpha is not None and float(alpha) < 0.65:
            return False
    except (TypeError, ValueError):
        return False
    return bool(opaque_hex(fill) or has_visual_fill(fill))


#: How far an authored frame may hang off the plate said to hold it, as a
#: share of the plate's width.  A container is sized around its content, so a
#: frame reaching well past it was never laid out inside it - the two merely
#: overlap.  Decorative backdrops behind a centred title routinely overhang far
#: beyond 10%, whereas genuine card overflows stay within this bound.
_CARD_OVERHANG_SHARE = 0.10


def _plate_holds_frame(frame: tuple[float, float],
                       plate: tuple[float, float]) -> bool:
    """Whether a plate is wide enough, and placed right, to own a text frame.

    Subsumes the older "plate spans 90% of the frame" test, which asked about
    size but not position: a narrow accent chip fails both, while a wide
    ornament sitting a third of the way off the frame failed only this one.
    """
    x, w = frame
    ox, ow = plate
    centre = x + w / 2.0
    return bool(
        ox <= centre <= ox + ow
        and max(ox - x, (x + w) - (ox + ow)) <= _CARD_OVERHANG_SHARE * ow
    )


def _wrapped_out_of_furniture(shape: dict) -> bool:
    pass
    lines = (shape.get("text_metrics") or {}).get("measured_line_count")
    return isinstance(lines, int) and lines >= 2


def _card_crossing_text_top(slide: dict, shape: dict, slide_size,
                            text_top: float, text_bottom: float) -> dict | None:
    """Find a plate whose top edge cuts through text that starts above it."""
    slide_w, slide_h = slide_size
    x, _y, w, _h = bbox_of(shape)
    card = None
    for other in slide["shapes"]:
        if other["id"] == shape["id"] or other.get("z", 0) >= shape.get("z", 0):
            continue
        if not _is_painted(other):
            continue
        if other.get("geometry") == "custom":
            continue
        if _is_rule_like_plate(other):
            continue
        ox, oy, ow, oh = bbox_of(other)
        if ow >= slide_w - 0.01 and oh >= slide_h - 0.01:
            continue
        if _is_region_backdrop(slide, other, slide_size):
            continue
        if not _plate_holds_frame((x, w), (ox, ow)):
            continue
        if not (text_top < oy - 1e-3 and text_bottom > oy + 1e-3):
            continue
        if card is None or other.get("z", 0) > card.get("z", 0):
            card = other
    return card


def _last_run_size_pt(shape: dict) -> float | None:
    """Type size of the final line, in points.

    Runs carry the size under `size_pt` and paragraphs under `font_pt`; the run
    is preferred because a paragraph that changes size mid-way reports only its
    first value, and it is the last run that sets the height of the last line.
    """
    found = None
    for para in shape.get("paragraphs") or []:
        here = None
        for run in para.get("runs") or []:
            if run.get("size_pt"):
                here = float(run["size_pt"])
        if here is None and para.get("font_pt"):
            here = float(para["font_pt"])
        found = here if here is not None else found
    return found


#: Colour swing, in 0..255, below which a plate's edge paints nothing a reader
#: can see.  Measured by `extract.plates` on the render: faint unresolved
#: gradients and near-invisible glows fall below this threshold, while genuine
#: visible card edges exceed it.
_EDGE_VISIBLE_MIN = 6


def _across_visible_edges(card: dict, candidates: list) -> list:
    pass
    visible = card.get("plate_edges")
    if not visible:
        return candidates
    return [item for item in candidates
            if visible.get(item[0], _EDGE_VISIBLE_MIN) >= _EDGE_VISIBLE_MIN]


def _is_same_colour_opaque_plate(other: dict, fill: tuple, text_z: int) -> bool:
    if int(other.get("z") or 0) >= text_z:
        return False
    if str(other.get("type") or "") != "shape" or not _is_painted(other):
        return False
    if other.get("geometry") == "custom" or other.get("rotation"):
        return False
    other_fill = parse_hex((other.get("fill") or {}).get("hex"))
    if other_fill is None or delta_e00(fill, other_fill) > _BADGE_BACKGROUND_DELTA_E:
        return False
    alpha = (other.get("fill") or {}).get("alpha")
    return not (isinstance(alpha, (int, float)) and float(alpha) < 0.85)


def _patches_same_bar(other_box: tuple, card_box: tuple, merged_box: tuple) -> bool:
    if intersection_area(other_box, merged_box) <= 1e-6:
        return False
    ox, oy, ow, oh = other_box
    cx0, cy0, cw0, ch0 = card_box
    same_columns = abs(ox - cx0) <= 0.02 and abs(ow - cw0) <= 0.02
    same_rows = abs(oy - cy0) <= 0.02 and abs(oh - ch0) <= 0.02
    return same_columns or same_rows


def _merged_same_fill_plate(slide: dict, card: dict, text_z: int) -> dict:
    """The surface a reader sees when one plate is pieced from same-colour parts."""
    fill = parse_hex((card.get("fill") or {}).get("hex"))
    if fill is None:
        return card
    card_box = bbox_of(card)
    x0, y0, w, h = card_box
    x1, y1 = x0 + w, y0 + h
    merged = False
    for other in slide.get("shapes") or []:
        if other is card or not _is_same_colour_opaque_plate(other, fill, text_z):
            continue
        other_box = bbox_of(other)
        if not _patches_same_bar(other_box, card_box, (x0, y0, x1 - x0, y1 - y0)):
            continue
        ox, oy, ow, oh = other_box
        x0, y0 = min(x0, ox), min(y0, oy)
        x1, y1 = max(x1, ox + ow), max(y1, oy + oh)
        merged = True
    if not merged:
        return card
    out = {key: value for key, value in card.items() if key != "plate_edges"}
    out["bbox"] = [x0, y0, x1 - x0, y1 - y0]
    return out


_CARD_MIN_THICKNESS_PT = 6.0
_CONNECTOR_GLYPHS = frozenset("▼▲►◄▶◀▸◂▾▴→←↑↓↔↕⇄⇆⇒⇐⇓⇑⟶⟵➜➔➝➞❯❮›‹»«>< \u00a0\t\n")


def _connector_glyphs_only(text) -> bool:
    """Text made only of arrow/chevron glyphs (a flow connector)."""
    text = str(text or "")
    return bool(text.strip()) and all(ch in _CONNECTOR_GLYPHS for ch in text)


def _on_own_badge(shape: dict, card: dict, ink_box) -> bool:
    pass
    own = parse_hex((shape.get("fill") or {}).get("hex"))
    if own is None or not _is_painted(shape):
        return False
    alpha = (shape.get("fill") or {}).get("alpha")
    if isinstance(alpha, (int, float)) and float(alpha) < 0.85:
        return False
    if ink_box is None or not contains(shape, ink_box):
        return False
    card_fill = parse_hex((card.get("fill") or {}).get("hex"))
    if card_fill is not None and delta_e00(own, card_fill) <= _BADGE_BACKGROUND_DELTA_E:
        return False
    return _straddles_card_edge(shape, card)


#: A deliberate edge badge is centred on the edge it crosses; within this share
#: of its half-size the centre counts as on the edge.
_BADGE_STRADDLE_SHARE = 0.20


def _straddles_card_edge(shape: dict, card: dict) -> bool:
    pass
    x, y, w, h = bbox_of(shape)
    cx0, cy0, cw, ch = bbox_of(card)
    if w <= 0 or h <= 0:
        return False
    mx, my = x + w / 2.0, y + h / 2.0
    for edge in (cy0, cy0 + ch):
        if y < edge < y + h and abs(my - edge) <= _BADGE_STRADDLE_SHARE * h / 2.0:
            return True
    for edge in (cx0, cx0 + cw):
        if x < edge < x + w and abs(mx - edge) <= _BADGE_STRADDLE_SHARE * w / 2.0:
            return True
    return False


def _own_plate_left_by_ink(shape: dict, ink_box, slide_size, tol_in: float,
                           descent_em: float) -> dict | None:
    pass
    if ink_box is None or shape.get("type") == "picture":
        return None
    if not _is_painted(shape) or shape.get("geometry") == "custom":
        return None
    if _is_rule_like_plate(shape):
        return None
    alpha = (shape.get("fill") or {}).get("alpha")
    if isinstance(alpha, (int, float)) and float(alpha) < 0.85:
        return None
    x, y, w, h = bbox_of(shape)
    if w >= slide_size[0] - 0.01 and h >= slide_size[1] - 0.01:
        return None
    ink_x, ink_y, ink_w, ink_h = ink_box
    vertical_allowed = max(
        tol_in, float(descent_em) * (_last_run_size_pt(shape) or 0.0) / 72.0)
    if (y - ink_y > vertical_allowed
            or ink_y + ink_h - (y + h) > vertical_allowed
            or x - ink_x > tol_in
            or ink_x + ink_w - (x + w) > tol_in):
        return shape
    return None


def _table_card_overflows(slide: dict, slide_size, tol_in: float,
                          scenery: set[str]) -> tuple[int, list[dict]]:
    count = 0
    hits = []
    for band, table_shape in _table_overflow_bands(slide, tol_in):
        card = _card_under(slide, table_shape, slide_size)
        if card is None or str(card.get("id")) in scenery:
            continue
        count += 1
        _cx, cy, _cw, ch = bbox_of(card)
        over = band[1] + band[3] - (cy + ch)
        if over <= tol_in or not _across_visible_edges(card, [("bottom", over, tol_in)]):
            continue
        hits.append({
            "slide": slide["slide_index"], "shape": table_shape["id"],
            "card": card["id"],
            "overflow_in": round(over, 3),
            "overflow_pt": round(over * 72.0, 1),
            "overflow_edge": "bottom",
            "table_overflow_in": round(band[3], 4),
            "horizontal_basis": None,
            "source": "rendered",
            "text": "表格文字溢出所在卡片",
        })
    return count, hits


def _chevron_card_hit(slide: dict, sp: dict, card: dict | None, ink_bbox,
                      slide_chevrons, tolerance_pt: float) -> tuple[bool, dict | None]:
    crossing = None
    if (slide_chevrons and (card is None or card.get("geometry") == "custom")
            and not _connector_glyphs_only(sp.get("text"))):
        crossing = chevron_left_crossing(sp, ink_bbox, slide_chevrons, tolerance_pt)
    if crossing is None or not (card is None or crossing[1] > tolerance_pt):
        return False, None
    chevron, over_pt = crossing
    if over_pt <= tolerance_pt:
        return True, None
    return True, {
        "slide": slide["slide_index"],
        "shape": sp["id"],
        "card": chevron["id"],
        "overflow_in": round(over_pt / 72, 3),
        "overflow_pt": round(over_pt, 1),
        "overflow_edge": "left",
        "overflow_by_edge_pt": {"left": round(over_pt, 1)},
        "horizontal_basis": "pdf_line_chevron_contour",
        "source": "rendered",
        "text": (sp.get("text") or "")[:60],
    }


def _resolve_l1_owned_card(slide: dict, sp: dict, slide_size, ink_bbox,
                           ownership_box, vertical_bounds: tuple[float, float],
                           tol_in: float, descent_em: float) -> tuple[dict | None, bool]:
    text_top, bottom = vertical_bounds
    card = (
        _own_plate_left_by_ink(sp, ink_bbox, slide_size, tol_in, descent_em)
        or _matching_text_plate(slide, sp, slide_size, ownership_box)
        or _card_under(slide, sp, slide_size)
    )
    offslide_owner = False
    if card is None:
        card = _card_under_offslide_frame(slide, sp, ink_bbox, slide_size)
        offslide_owner = card is not None
    card = card or _card_crossing_text_top(slide, sp, slide_size, text_top, bottom)
    return card, offslide_owner


def _is_single_line_on_thin_card(sp: dict, card: dict) -> bool:
    if min(bbox_of(card)[2], bbox_of(card)[3]) * 72.0 > _CARD_MIN_THICKNESS_PT:
        return False
    lines = (sp.get("text_metrics") or {}).get("measured_lines") or []
    return len(lines) <= 1 and "\n" not in str(sp.get("text") or "").strip()


def _filter_l1_owned_card(slide: dict, sp: dict, card: dict | None, ink_bbox,
                          slide_size, scenery: set[str]) -> dict | None:
    if card is None or str(card.get("id")) in scenery:
        return None
    if _is_footer_furniture_pair(sp, card, slide_size) or _on_own_badge(sp, card, ink_bbox):
        return None
    if _is_single_line_on_thin_card(sp, card) or _connector_glyphs_only(sp.get("text")):
        return None
    merged = _merged_same_fill_plate(slide, card, int(sp.get("z") or 0))
    if ink_bbox is not None and intersection_area(ink_bbox, bbox_of(merged)) <= 1e-6:
        return None
    return merged


def _corroborated_measured_box_vertical(sp: dict, card_box: tuple, ink_bbox,
                                        tol_in: float, vertical_allowed: float) -> list:
    measured_box = (sp.get("text_metrics") or {}).get("measured_text_bbox_in")
    if not (isinstance(measured_box, (list, tuple)) and len(measured_box) == 4):
        return []
    _cx, cy, _cw, ch = card_box
    _sx, sy, _sw, sheight = bbox_of(sp)
    _mx, my, _mw, mh = (float(value) for value in measured_box)
    line_bottom = my + mh
    ink_flush = INK_PENETRATION_MIN_PX * (_ink_pixel_in(sp) or (1.0 / 144.0))
    extra = []
    if sy < cy - tol_in and (ink_bbox is None or ink_bbox[1] <= cy + ink_flush):
        extra.append(("top", cy - my, vertical_allowed))
    if sy + sheight > cy + ch + tol_in or line_bottom > sy + sheight + tol_in:
        card_bottom = cy + ch
        if ink_bbox is None or ink_bbox[1] + ink_bbox[3] >= card_bottom - ink_flush:
            extra.append(("bottom", line_bottom - card_bottom, vertical_allowed))
    return extra


def _vertical_card_candidates_l1(sp: dict, card_box: tuple,
                                 vertical_bounds: tuple[float, float],
                                 ink_bbox, pdf_bbox: bool, tol_in: float,
                                 vertical_allowed: float) -> tuple[list, str, bool]:
    text_top, bottom = vertical_bounds
    _cx, cy, _cw, ch = card_box
    pixel_step = INK_PENETRATION_MIN_PX * (_ink_pixel_in(sp) or (1.0 / 144.0))
    ink_allowed = min(vertical_allowed, pixel_step) if ink_bbox is not None else vertical_allowed
    candidates = [
        ("top", cy - text_top, ink_allowed),
        ("bottom", bottom - (cy + ch), ink_allowed),
    ]
    vertical_basis = "raster_ink" if ink_bbox is not None else "pdf_line_box"
    if not pdf_bbox:
        return candidates, vertical_basis, False
    extra = _corroborated_measured_box_vertical(
        sp, card_box, ink_bbox, tol_in, vertical_allowed)
    if ink_bbox is not None:
        unpainted_bottom = _unpainted_line_bottom(
            sp, ink_bbox[1] + ink_bbox[3] + pixel_step)
        if unpainted_bottom is not None and unpainted_bottom - (cy + ch) > vertical_allowed:
            extra.append(("bottom", unpainted_bottom - (cy + ch), vertical_allowed))
    candidates.extend(extra)
    return candidates, vertical_basis, bool(extra)


def _horizontal_card_candidates(sp: dict, card_box: tuple, text_box: tuple,
                                ink_bbox, pdf_bbox: bool, size_pt: float | None,
                                tol_in: float, offslide_owner: bool = False
                                ) -> tuple[list, str | None, bool]:
    cx, _cy, cw, _ch = card_box
    text_left, _ty, text_width, _th = text_box
    text_right = text_left + text_width
    sx, _sy, swidth, _sh = bbox_of(sp)
    candidates = []
    horizontal_basis = None
    if ink_bbox is not None:
        ink_left, _iy, ink_width, _ih = ink_bbox
        candidates.extend([
            ("left", cx - ink_left, tol_in),
            ("right", ink_left + ink_width - (cx + cw), tol_in),
        ])
        horizontal_basis = "raster_ink"
    frame_crosses = bool(
        not offslide_owner and (sx < cx - tol_in or sx + swidth > cx + cw + tol_in))
    tmx = sp.get("text_metrics") or {}
    run_overruns_frame = bool(
        not tmx.get("word_wrap")
        and float(tmx.get("measured_overflow_horizontal_in") or 0.0) > tol_in)
    pdf_corroborated = bool(pdf_bbox and (frame_crosses or run_overruns_frame))
    if pdf_corroborated:
        right_allowed = tol_in
        slack = _trailing_full_width_slack_in(sp, size_pt)
        if slack and ink_bbox is not None and ink_bbox[0] + ink_bbox[2] - (cx + cw) <= tol_in:
            right_allowed = max(right_allowed, slack)
        candidates.extend([
            ("left", cx - text_left, tol_in),
            ("right", text_right - (cx + cw), right_allowed),
        ])
    return candidates, horizontal_basis, pdf_corroborated


def _build_l1_card_offender(slide_index: int, sp: dict, card: dict,
                            candidates: list, size_pt: float | None,
                            vertical_info: tuple[str, bool],
                            horizontal_info: tuple[str | None, bool]) -> dict | None:
    candidates = _across_visible_edges(card, candidates)
    if not candidates:
        return None
    edge, over, allowed = max(candidates, key=lambda item: item[1] - item[2])
    if over <= allowed:
        return None
    edge_max = max(value for name, value, _allow in candidates if name == edge)
    over = edge_max
    vertical_basis, vertical_pdf_corroborated = vertical_info
    horizontal_basis, pdf_corroborated = horizontal_info
    offender = {
        "slide": slide_index, "shape": sp["id"],
        "card": card["id"],
        "overflow_in": round(over, 3),
        "overflow_pt": round(over * 72.0, 1),
        "overflow_em": round(over * 72.0 / size_pt, 2) if size_pt else None,
        "overflow_edge": edge,
        "overflow_by_edge_pt": {
            name: round(max(0.0, value) * 72.0, 1)
            for name, value, _allowed in candidates
        },
        "size_pt": size_pt,
        "source": "rendered",
        "text": (sp.get("text") or "")[:60],
    }
    if edge in ("top", "bottom"):
        offender["vertical_basis"] = (
            "pdf_line_corroborated"
            if vertical_pdf_corroborated and over == edge_max
            else vertical_basis
        )
    if card.get("plate_edges"):
        offender["card_edge_visibility"] = card["plate_edges"].get(edge)
    if edge in ("left", "right"):
        offender["horizontal_basis"] = (
            "pdf_line_corroborated"
            if pdf_corroborated and over == edge_max
            else horizontal_basis
        )
    return offender


def _eval_l1_shape_within_card(slide: dict, sp: dict, slide_size, scenery: set[str],
                               slide_chevrons, tol_in: float, tolerance_pt: float,
                               descent_em: float, unmeasured: list) -> tuple[int, dict | None]:
    vertical_bounds = _text_vertical_bounds(sp)
    if vertical_bounds is None:
        card = _card_under(slide, sp, slide_size)
        if card is not None and not _is_footer_furniture_pair(sp, card, slide_size):
            reason = (sp.get("text_metrics") or {}).get(
                "measurement_reason", "no_rendered_text_bounds")
            unmeasured.append({"slide": slide["slide_index"], "shape": sp["id"],
                               "card": card["id"], "reason": reason})
        return 0, None
    text_box = text_content_bbox(sp)
    if text_box is None:
        return 0, None
    pdf_bbox = _has_measured_text_bbox(sp)
    ink_bbox = _measured_text_ink_bbox(sp)
    card, offslide_owner = _resolve_l1_owned_card(
        slide, sp, slide_size, ink_bbox, ink_bbox or text_box,
        vertical_bounds, tol_in, descent_em)
    handled, chevron_offender = _chevron_card_hit(
        slide, sp, card, ink_bbox, slide_chevrons, tolerance_pt)
    if handled:
        return 1, chevron_offender
    card = _filter_l1_owned_card(slide, sp, card, ink_bbox, slide_size, scenery)
    if card is None:
        return 0, None
    card_box = bbox_of(card)
    size_pt = _last_run_size_pt(sp)
    vertical_allowed = max(tol_in, float(descent_em) * (size_pt or 0.0) / 72.0)
    v_cands, v_basis, v_corroborated = _vertical_card_candidates_l1(
        sp, card_box, vertical_bounds, ink_bbox, pdf_bbox, tol_in, vertical_allowed)
    h_cands, h_basis, h_corroborated = _horizontal_card_candidates(
        sp, card_box, text_box, ink_bbox, pdf_bbox, size_pt, tol_in, offslide_owner)
    offender = _build_l1_card_offender(
        slide["slide_index"], sp, card, v_cands + h_cands, size_pt,
        (v_basis, v_corroborated), (h_basis, h_corroborated))
    return 1, offender


def _finalize_l1_text_within_card(total: int, measured_count: int, unmeasured: list,
                                  offenders: list[dict], tolerance_pt: float,
                                  descent_em: float) -> CheckResult:
    eligible = total + len(unmeasured)
    coverage = measured_count / eligible if eligible else None
    evidence = {"total_on_card": eligible, "measured": measured_count,
                "unmeasured": unmeasured, "measurement_complete": not unmeasured}
    suffix = (f"；另有 {len(unmeasured)} 个卡片文字对象未完成测量，不能判定通过"
              if unmeasured else "")
    if not total:
        msg = "卡片文字未完成渲染测量" if unmeasured else "本 deck 没有落在卡片上的文字"
        result = na("text_within_card", msg)
        result.evidence = evidence
        if unmeasured:
            result.passed = False
        result.coverage = coverage
        return result
    basis = "按渲染实测"
    if not offenders:
        result = ok("text_within_card",
                    f"已测量的 {total} 个文字对象未超出所在卡片（{basis}）" + suffix,
                    evidence)
        result.coverage = coverage
        if unmeasured:
            result.status = "degraded"
            result.passed = False
        return result
    score = 1.0 - len(offenders) / total
    worst = max(offenders, key=lambda o: o["overflow_pt"])
    result = partial(
        "text_within_card", score,
        f"{len(offenders)}/{total} 个文字对象溢出所在卡片"
        f"（最多 {worst['overflow_pt']:.1f}pt，第 {worst['slide'] + 1} 页；{basis}）" + suffix,
        {"offenders": offenders, **evidence,
         "tolerance_pt": tolerance_pt, "descent_em": descent_em})
    result.coverage = coverage
    if unmeasured:
        result.status = "degraded"
    return result


@checker("text_within_card", category=CAT, default_level="must",
         default_weight=1.5)
def text_within_card(state: dict, tolerance_pt: float = 2.0,
                     descent_em: float = 0.2) -> CheckResult:
    """Text sitting on a card must stay on it."""
    tol_in = float(tolerance_pt) / 72.0
    slide_size = state["deck"]["slide_size_in"]
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    offenders: list[dict] = []
    total = 0
    measured_count = 0
    unmeasured: list = []
    chevrons = rendered_chevron_cards(state)
    for slide in state["slides"]:
        slide_chevrons = chevrons.get(slide["slide_index"], ())
        occluders = opaque_occluders(slide)
        row_anchors = footer_row_anchors(slide)
        scenery = _scenery_tiles(slide, slide_size=tuple(slide_size))
        t_count, t_hits = _table_card_overflows(slide, slide_size, tol_in, scenery)
        total += t_count
        measured_count += t_count
        offenders.extend(t_hits)
        for sp in slide["shapes"]:
            if not _has_text(sp) or fully_occluded(sp, occluders)[0]:
                continue
            if (chrome_reason(sp, recurring_pos, recurring_text, row_anchors)
                    and not _wrapped_out_of_furniture(sp)):
                continue
            counted, offender = _eval_l1_shape_within_card(
                slide, sp, slide_size, scenery, slide_chevrons,
                tol_in, tolerance_pt, descent_em, unmeasured)
            total += counted
            measured_count += counted
            if offender is not None:
                offenders.append(offender)
    return _finalize_l1_text_within_card(
        total, measured_count, unmeasured, offenders, tolerance_pt, descent_em)


def _footer_candidate(shape: dict, slide_w: float, slide_h: float,
                      recurring_pos: set, recurring_text: set,
                      row_anchors: list) -> tuple[bool, str | None]:
    """Identify bottom-of-page metadata without calling all low text a footer.

    Placement alone is insufficient: a final bullet can sit in the same strip.
    The candidate therefore needs either explicit source/unit vocabulary,
    independently inferred page-furniture identity, or the visual signature of
    a wide, short, small-type footer line.
    """
    text = str(shape.get("text") or "").strip()
    if not text:
        return False, None
    _x, y, w, h = bbox_of(shape)
    if y < 0.78 * slide_h or h > 0.10 * slide_h:
        return False, None
    if FOOTER_METADATA_RE.search(text):
        return True, "metadata_text"
    chrome = chrome_reason(shape, recurring_pos, recurring_text, row_anchors)
    if chrome in ("footer_placeholder", "page_furniture", "page_number",
                  "footer_row"):
        return True, chrome
    size_pt = _last_run_size_pt(shape)
    if (w >= 0.35 * slide_w and h <= 0.08 * slide_h
            and size_pt is not None and size_pt <= 14.0):
        return True, "wide_small_footer"
    # Repeated body figures can be labelled `running_text`; only accept that
    # weaker identity when it is in the true footer strip.
    if chrome == "running_text" and y >= 0.90 * slide_h:
        return True, chrome
    return False, None


def _footer_content_cards(slide: dict, footer: dict, slide_w: float,
                          slide_h: float, text_box: tuple,
                          min_card_width_share: float,
                          min_card_height_in: float,
                          min_horizontal_in: float) -> list[dict]:
    """Painted content plates horizontally touched by this footer's ink."""
    tx, _ty, tw, _th = text_box
    cards = []
    for other in slide.get("shapes") or []:
        if other.get("id") == footer.get("id"):
            continue
        if int(other.get("z") or 0) >= int(footer.get("z") or 0):
            continue
        if not _is_painted(other) or other.get("type") == "picture":
            continue
        cx, _cy, cw, ch = bbox_of(other)
        if cw >= slide_w - 0.01 and ch >= slide_h - 0.01:
            continue
        if cw < min_card_width_share * slide_w or ch < min_card_height_in:
            continue
        horizontal = min(tx + tw, cx + cw) - max(tx, cx)
        if horizontal < min_horizontal_in:
            continue
        cards.append(other)
    return cards


def _footer_ink_box(footer: dict) -> tuple | None:
    """Rendered glyph ink of the footer, tighter than the line box.

    The line box carries ascent/leading above the glyphs; using it made a
    footer whose ink sat entirely below a card look like it cut 3pt into it.
    """
    ink = (footer.get("text_metrics") or {}).get("measured_text_ink_bbox_in")
    if isinstance(ink, (list, tuple)) and len(ink) == 4:
        x, y, w, h = (float(v) for v in ink)
        if w > 0 and h > 0:
            return x, y, w, h
    return None


def _footer_own_plate(slide: dict, footer: dict, card: dict,
                      ink_box: tuple, slack_in: float = 0.02) -> bool:
    """Whether the footer ink sits on an opaque plate drawn over the card edge.

    A pill label (the footer's own fill, or a shape stacked between card and
    footer) hides the card's bottom edge behind the text, so nothing is cut.
    """
    ix, iy, iw, ih = ink_box
    card_z = int(card.get("z") or 0)
    footer_z = int(footer.get("z") or 0)
    for plate in slide.get("shapes") or []:
        if plate.get("id") == card.get("id"):
            continue
        z = int(plate.get("z") or 0)
        if plate.get("id") != footer.get("id") and not (card_z < z < footer_z):
            continue
        fill = plate.get("fill") or {}
        if not opaque_hex(fill):
            continue
        alpha = fill.get("alpha")
        if alpha is not None and float(alpha) < 0.95:
            continue
        px, py, pw, ph = bbox_of(plate)
        if (px - slack_in <= ix and ix + iw <= px + pw + slack_in
                and py - slack_in <= iy and iy + ih <= py + ph + slack_in):
            return True
    return False


def _footer_crosses_card_side(card: dict, ink_box, tol: float) -> str | None:
    """A note line laid inside a card's bottom margin that runs out its side.

    When a caveat spans two side-by-side table cards inside their bottom
    padding, neither card's bottom edge is straddled, yet the cards' rounded
    corners and side borders cut through the text. The ink
    must sit wholly within the card's height and run past a side edge by more
    than noise while also starting or ending inside the card.
    """
    if ink_box is None:
        return None
    cx, cy, cw, ch = bbox_of(card)
    ix, iy, iw, ih = ink_box
    if not (cy + tol < iy and iy + ih < cy + ch + tol):
        return None
    # In the card's bottom padding, not anywhere on a tall panel behind the

    # runs behind the footer line is page composition).
    if cy + ch - (iy + ih) > _FOOTER_SIDE_MAX_GAP_IN:
        return None
    left_in, right_in = ix - cx, cx + cw - (ix + iw)
    edges = card.get("plate_edges") or {}
    if left_in > tol and right_in < -tol and edges.get("right", _EDGE_VISIBLE_MIN) >= _EDGE_VISIBLE_MIN:
        return "right"
    if right_in > tol and left_in < -tol and edges.get("left", _EDGE_VISIBLE_MIN) >= _EDGE_VISIBLE_MIN:
        return "left"
    return None


#: How far above a card's bottom edge a note may end and still be "in its
#: bottom padding" for the side-crossing test.
_FOOTER_SIDE_MAX_GAP_IN = 0.25


def _footer_card_hit_l1(slide: dict, footer: dict, reason: str | None,
                        text_box: tuple, ink_box: tuple | None,
                        edge_tol: float, card: dict) -> dict | None:
    tx, ty, tw, th = text_box
    vy, vh = (ink_box[1], ink_box[3]) if ink_box else (ty, th)
    text_bottom = vy + vh
    cx, cy, cw, ch = bbox_of(card)
    stroke = card.get("line") or {}
    half_stroke = float(stroke.get("width_pt") or 0) / 144.0 if stroke.get("hex") else 0.0
    card_bottom = cy + ch + half_stroke
    inside = card_bottom - vy
    outside = text_bottom - card_bottom
    side = None
    if inside <= edge_tol or outside <= edge_tol:
        side = _footer_crosses_card_side(card, ink_box, edge_tol)
        if side is None:
            return None
    if ink_box and _footer_own_plate(slide, footer, card, ink_box):
        return None
    horizontal = min(tx + tw, cx + cw) - max(tx, cx)
    entry = {
        "slide": slide["slide_index"],
        "shape": footer["id"],
        "card": card["id"],
        "text": str(footer.get("text") or "")[:100],
        "candidate_reason": reason,
        **({"crossed_edge": side} if side else {}),
        "inside_card_pt": round(inside * 72.0, 1),
        "outside_card_pt": round(outside * 72.0, 1),
        "horizontal_overlap_in": round(horizontal, 3),
        "card_bottom_in": round(card_bottom, 4),
        "text_bbox": [round(v, 4) for v in text_box],
        "card_bbox": [round(v, 4) for v in (cx, cy, cw, ch)],
    }
    return entry


@checker("footer_card_boundary", category=CAT, default_level="must",
         default_weight=1.0)
def footer_card_boundary(state: dict, tolerance_pt: float = 2.0,
                         min_card_width_share: float = 0.12,
                         min_card_height_in: float = 0.75,
                         min_horizontal_in: float = 0.10) -> CheckResult:
    """A footer/source line must not cut through a content card's bottom edge."""
    slide_w, slide_h = (float(v) for v in state["deck"]["slide_size_in"])
    tol_in = float(tolerance_pt) / 72.0
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    total = 0
    offenders: list[dict] = []
    affected: set[tuple[int, str]] = set()

    for slide in state.get("slides") or []:
        row_anchors = footer_row_anchors(slide)
        for footer in slide.get("shapes") or []:
            candidate, reason = _footer_candidate(
                footer, slide_w, slide_h, recurring_pos, recurring_text, row_anchors)
            text_box = text_content_bbox(footer) if candidate else None
            if text_box is None:
                continue
            cards = _footer_content_cards(
                slide, footer, slide_w, slide_h, text_box,
                float(min_card_width_share), float(min_card_height_in),
                float(min_horizontal_in))
            if not cards:
                continue
            total += 1
            ink_box = _footer_ink_box(footer)
            pixel = _ink_pixel_in(footer) if ink_box else None
            edge_tol = INK_PENETRATION_MIN_PX * pixel if pixel else tol_in
            for card in cards:
                hit = _footer_card_hit_l1(
                    slide, footer, reason, text_box, ink_box, edge_tol, card)
                if hit is not None:
                    affected.add((int(slide["slide_index"]), str(footer["id"])))
                    offenders.append(hit)

    if not total:
        return na("footer_card_boundary", "本 deck 没有同时出现页脚候选与内容卡片")
    if not offenders:
        return ok("footer_card_boundary",
                  f"{total} 个页脚候选均未切穿内容卡片底边",
                  {"footer_candidates": total, "tolerance_pt": tolerance_pt})
    affected_count = len(affected)
    score = 1.0 - affected_count / total
    worst = max(offenders, key=lambda item: item["inside_card_pt"])
    return partial(
        "footer_card_boundary", score,
        f"{affected_count}/{total} 个页脚切穿内容卡片底边"
        f"（涉及 {len(offenders)} 张卡片，最多切入 "
        f"{worst['inside_card_pt']:.1f}pt，第 {worst['slide'] + 1} 页）",
        {
            "offenders": offenders,
            "footer_candidates": total,
            "affected_footers": affected_count,
            "cards_crossed": len(offenders),
            "tolerance_pt": tolerance_pt,
            "min_card_width_share": min_card_width_share,
            "min_card_height_in": min_card_height_in,
            "min_horizontal_in": min_horizontal_in,
        })


#: Share of a picture that must stay on the page for an edge crossing to count
#: as an intentional bleed rather than lost content.
PICTURE_BLEED_MIN_VISIBLE = 0.5
#: Largest share of fully opaque pixels a bleeding picture may have.
PICTURE_BLEED_MAX_OPAQUE = 0.6


#: A plate spanning this share of the slide along an edge is a band (header,
#: footer, side bar) composed to bleed off that edge, not a card.
_CARD_BLEED_BAND_SHARE = 0.90
_CARD_GEOMETRIES = frozenset({"preset:rect", "preset:roundRect"})



_CARD_CROP_MIN_IN = 0.10


def _is_unrotated_textless_plate(sp: dict) -> bool:
    if sp.get("type") != "shape" or (sp.get("text") or "").strip():
        return False
    return _is_painted(sp) and not (float(sp.get("rotation") or 0.0) % 360.0)


def _single_edge_card_crop(sp: dict, slide_area: float, sw: float,
                           sh: float, tol: float):
    if not _is_unrotated_textless_plate(sp) or sp.get("geometry") not in _CARD_GEOMETRIES:
        return None
    x, y, w, h = bbox_of(sp)
    if w <= 0 or h <= 0 or w * h >= 0.5 * slide_area:
        return None
    if x + w <= 0 or y + h <= 0 or x >= sw or y >= sh:
        return None
    if w >= _CARD_BLEED_BAND_SHARE * sw or h >= _CARD_BLEED_BAND_SHARE * sh:
        return None
    raw = {"left": max(0.0, -x - tol), "top": max(0.0, -y - tol),
           "right": max(0.0, x + w - sw - tol), "bottom": max(0.0, y + h - sh - tol)}
    out_in = {k: v for k, v in raw.items() if v > 1e-6}
    if len(out_in) != 1 or max(out_in.values()) < _CARD_CROP_MIN_IN:
        return None
    return (x, y, w, h), out_in


def _carried_text_ids(texts: list[dict], card_box: tuple, card_z: int,
                      sw: float, sh: float) -> list[str]:
    x, y, w, h = card_box
    carried = []
    for text in texts:
        if int(text.get("z") or 0) <= card_z:
            continue
        tx, ty, tw, th = _canvas_box(text, (sw, sh))
        cx, cy = tx + tw / 2.0, ty + th / 2.0
        if x <= cx <= x + w and y <= cy <= y + h:
            carried.append(str(text.get("id")))
    return carried


def _cropped_text_cards(slide: dict, slide_area: float, slide_size,
                        tol: float) -> list[dict]:
    sw, sh = (float(v) for v in slide_size)
    texts = [sp for sp in slide.get("shapes") or []
             if (sp.get("text") or "").strip() and sp.get("type") != "group"]
    out = []
    for sp in slide.get("shapes") or []:
        crop_info = _single_edge_card_crop(sp, slide_area, sw, sh, tol)
        if crop_info is None:
            continue
        card_box, out_in = crop_info
        carried = _carried_text_ids(texts, card_box, int(sp.get("z") or 0), sw, sh)
        if not carried:
            continue
        out.append({
            "slide": slide["slide_index"], "shape": sp["id"],
            "out_in": {k: round(v, 3) for k, v in out_in.items()},
            "bbox": [round(v, 3) for v in sp["bbox"]],
            "effective_bbox": [round(v, 3) for v in card_box],
            "measurement": "authored_geometry",
            "carried_text": carried,
            "reason": "承载文字的卡片超出页面边界",
        })
    return out


def _is_bleeding_cutout_picture(sp: dict, box: tuple, sw: float, sh: float) -> bool:
    x, y, w, h = box
    if str(sp.get("type") or "") != "picture" or w <= 0 or h <= 0:
        return False
    alpha = (sp.get("image") or {}).get("alpha") or {}
    opaque_share = alpha.get("opaque_share")
    if not isinstance(opaque_share, (int, float)) or opaque_share > PICTURE_BLEED_MAX_OPAQUE:
        return False
    vis_w = max(0.0, min(x + w, sw) - max(x, 0.0))
    vis_h = max(0.0, min(y + h, sh) - max(y, 0.0))
    return vis_w * vis_h >= PICTURE_BLEED_MIN_VISIBLE * w * h


def _canvas_offender_entry(slide_index: int, sp: dict, box: tuple,
                           sw: float, sh: float, tol: float) -> dict | None:
    x, y, w, h = box
    out = {
        "left": max(0.0, -x - tol), "top": max(0.0, -y - tol),
        "right": max(0.0, (x + w) - sw - tol),
        "bottom": max(0.0, (y + h) - sh - tol),
    }
    if max(out.values()) <= 1e-6:
        return None
    rendered = bool(_has_measured_text_bbox(sp) or (sp.get("table") or {}).get("measured"))
    return {
        "slide": slide_index, "shape": sp["id"],
        "out_in": {k: round(v, 3) for k, v in out.items() if v > 1e-6},
        "bbox": [round(v, 3) for v in sp["bbox"]],
        "effective_bbox": [round(v, 3) for v in box],
        "measurement": "rendered" if rendered else "authored_geometry",
    }


@checker("within_canvas", category=CAT, default_level="blocker", default_weight=3.0)
def within_canvas(state: dict, tolerance_in: float = 2.0 / 72.0) -> CheckResult:
    """No content may extend past the slide edges."""
    sw, sh = state["deck"]["slide_size_in"]
    slide_area = state["deck"]["slide_area_in2"]
    tol = float(tolerance_in)
    offenders = []
    decorations = []
    total = 0
    for slide in state["slides"]:
        for sp in _content_shapes(slide, slide_area):
            if soft_picture_decoration(sp):
                decorations.append({"slide": slide["slide_index"], "shape": sp["id"]})
                continue
            box = _canvas_box(sp, (sw, sh))
            x, y, w, h = box
            if x + w <= 0 or y + h <= 0 or x >= sw or y >= sh:
                continue
            if _is_bleeding_cutout_picture(sp, box, sw, sh):
                decorations.append({"slide": slide["slide_index"],
                                    "shape": sp["id"], "reason": "bleed"})
                continue
            total += 1
            entry = _canvas_offender_entry(slide["slide_index"], sp, box, sw, sh, tol)
            if entry is not None:
                offenders.append(entry)
        cropped = _cropped_text_cards(slide, slide_area, (sw, sh), tol)
        total += len(cropped)
        offenders.extend(cropped)
    if not total:
        return ok("within_canvas", "无内容对象", {"soft_decorations": decorations})
    if not offenders:
        return ok("within_canvas", f"{total} 个对象均在页面范围内",
                  {"soft_decorations": decorations})
    score = 1.0 - len(offenders) / total
    return partial("within_canvas", score,
                   f"{len(offenders)}/{total} 个对象超出页面边界",
                   {"offenders": offenders, "slide_size_in": [sw, sh],
                    "soft_decorations": decorations})


def _table_overflow_bands(slide: dict,
                          min_depth_in: float) -> list[tuple[tuple, dict]]:
    """Where each table's rendered text spills below its authored frame.

    A table sizes its rows to the authored frame, but the renderer sets the
    cells to whatever the content needs and simply carries on past the bottom
    edge. Nothing else in the extractor notices: the text lives under
    ``shape["table"]["cells"]`` rather than ``shape["text"]``, so a table is
    invisible to every checker that walks text frames, and the frame itself
    stays exactly where it was authored. The band returned here is the only
    record that a table is drawing outside its own box.
    """
    bands = []
    for shape in slide.get("shapes") or []:
        if str(shape.get("type") or "") != "table":
            continue
        table = shape.get("table") or {}
        ink_bottom = table.get("ink_bottom_in")
        if not table.get("measured") or not isinstance(ink_bottom, (int, float)):
            continue
        x, y, width, height = bbox_of(shape)
        depth = float(ink_bottom) - (y + height)
        if width <= 0 or depth <= min_depth_in:
            continue
        bands.append(((x, y + height, width, depth), shape))
    return bands


def _unverified_overlap_candidate(slide_index: int, a: dict, b: dict,
                                  max_overlap_share: float) -> dict | None:
    authored_intersection = intersection_area(bbox_of(a), bbox_of(b))
    smaller_authored = min(bbox_area(a), bbox_area(b))
    authored_share = (authored_intersection / smaller_authored
                      if smaller_authored > 1e-9 else 0.0)
    if authored_share < max_overlap_share:
        return None
    return {
        "slide": slide_index,
        "shapes": [a["id"], b["id"]],
        "types": [a["type"], b["type"]],
        "structural_overlap_share": round(authored_share, 4),
        "reason_code": "render_attribution_failed",
        "reason": ("渲染文字归属失败；XML 对象框相交，"
                   "仅列为待复核候选，不计分"),
        "source": "xml_structural_candidate",
    }


def _pair_collision_basis(basis_a: str, basis_b: str) -> str:
    if basis_a == "raster_ink" and basis_b == "raster_ink":
        return "raster_ink"
    if "raster_ink" in (basis_a, basis_b):
        return "mixed_raster_pdf"
    return "pdf_line_box"


def _lost_and_abutting_boxes(a: dict, b: dict, boxes_a: list, boxes_b: list,
                             basis_a: str, basis_b: str) -> tuple[list, list]:
    lost_a = _lost_line_boxes(a, boxes_a) if basis_a == "raster_ink" else []
    lost_b = _lost_line_boxes(b, boxes_b) if basis_b == "raster_ink" else []
    if basis_a == "raster_ink" and basis_b == "raster_ink":
        lost_a += [box for box in _abutting_line_slots(a, boxes_a, boxes_b, b)
                   if box not in lost_a]
        lost_b += [box for box in _abutting_line_slots(b, boxes_b, boxes_a, a)
                   if box not in lost_b]
    return lost_a, lost_b


def _part_pair_collides_l1(slide: dict, slide_size, pair_shapes: tuple[dict, dict],
                           part_a, part_b, lost_pair: tuple[list, list],
                           pixel_checkable: bool, min_collision_pt: float) -> float:
    part_intersection = intersection_area(part_a, part_b)
    if part_intersection <= 1e-6:
        return 0.0
    lost_a, lost_b = lost_pair
    depth_pt = _intersection_minor_axis(part_a, part_b) * 72.0
    if part_a in lost_a or part_b in lost_b:
        if not (pixel_checkable and depth_pt >= min_collision_pt
                and _glyphs_fused(slide, slide_size, part_a, part_b)):
            return 0.0
    shallow = depth_pt < min_collision_pt
    if shallow:
        if not (pixel_checkable and _glyphs_touch(slide, slide_size, part_a, part_b)):
            return 0.0
    elif pixel_checkable:
        a, b = pair_shapes
        if _glyphs_apart(slide, slide_size, part_a, part_b,
                         upper_text=_upper_part_text(a, part_a, b, part_b)):
            return 0.0
    return part_intersection


def _fallback_raster_collision(slide: dict, slide_size, a: dict, b: dict,
                               boxes_a: list, boxes_b: list, text_a, text_b):
    inner_b = _interleaved_part(a, boxes_b)
    inner_a = None if inner_b else _interleaved_part(b, boxes_a)
    if inner_b:
        coverage, area, slot, part = inner_b
        return (coverage, area, slot, part), "raster_ink", [slot], [part]
    if inner_a:
        coverage, area, slot, part = inner_a
        return (coverage, area, part, slot), "raster_ink", [part], [slot]
    fused = _fused_inline_slots(slide, slide_size, a, b, text_a, text_b)
    if fused is not None:
        return fused, "raster_fused_inline_slots", [text_a], [text_b]
    return None, "raster_ink", [], []


def _best_colliding_parts_l1(slide: dict, slide_size, a: dict, b: dict,
                             text_a, text_b, min_collision_pt: float):
    boxes_a, basis_a = _collision_boxes(a, text_a)
    boxes_b, basis_b = _collision_boxes(b, text_b)
    basis = _pair_collision_basis(basis_a, basis_b)
    pixel_checkable = basis == "raster_ink"
    lost_a, lost_b = _lost_and_abutting_boxes(a, b, boxes_a, boxes_b, basis_a, basis_b)
    best = None
    hit_a: list = []
    hit_b: list = []
    min_pt = float(min_collision_pt)
    for part_a in boxes_a + lost_a:
        for part_b in boxes_b + lost_b:
            inter = _part_pair_collides_l1(
                slide, slide_size, (a, b), part_a, part_b,
                (lost_a, lost_b), pixel_checkable, min_pt)
            if inter <= 0.0:
                continue
            smaller = min(bbox_area(part_a), bbox_area(part_b))
            coverage = inter / smaller if smaller > 1e-9 else 0.0
            if part_a not in hit_a:
                hit_a.append(part_a)
            if part_b not in hit_b:
                hit_b.append(part_b)
            if best is None or coverage > best[0]:
                best = (coverage, inter, part_a, part_b)
    if best is None and basis == "raster_ink":
        best, basis, hit_a, hit_b = _fallback_raster_collision(
            slide, slide_size, a, b, boxes_a, boxes_b, text_a, text_b)
    return best, basis, hit_a, hit_b


def _hidden_pair_entries(slide_index: int, a: dict, b: dict,
                         occluders: list, occlusion_coverage: float) -> list[dict]:
    entries = []
    for shape in (a, b):
        is_hidden, share, covering = fully_occluded(shape, occluders, occlusion_coverage)
        if is_hidden:
            entries.append({
                "slide": slide_index,
                "shape": shape["id"],
                "text": (shape.get("text") or "")[:80],
                "coverage": round(share, 4),
                "occluder": covering.get("id") if covering else None,
            })
    return entries


def _record_pair_collision(acc: dict, slide_index: int, a: dict, b: dict,
                           best: tuple, basis: str, hits: tuple[list, list],
                           hard_text_coverage: float) -> None:
    text_coverage, text_intersection, box_a, box_b = best
    hit_a, hit_b = hits
    a_share, b_share = containment(_effective_bbox(a), _effective_bbox(b))
    overlap_share = max(a_share, b_share)
    acc["bad_shapes"].update((a["id"], b["id"]))
    severity = "hard" if text_coverage >= hard_text_coverage else "soft"
    if severity == "hard":
        acc["hard_collisions"] += 1
    collision_weight = 2.0 + 8.0 * min(text_coverage, 1.0)
    for shape in (a, b):
        sid = shape["id"]
        acc["bad_shape_weights"][sid] = max(
            acc["bad_shape_weights"].get(sid, 0.0), collision_weight)
    acc["offenders"].append({
        "slide": slide_index,
        "shapes": [a["id"], b["id"]],
        "types": [a["type"], b["type"]],
        "severity": severity,
        "source": "rendered",
        "measurement": basis,
        "overlap_share": round(overlap_share, 4),
        "shape_iou": round(_iou(a, b), 4),
        "text_iou": round(iou(box_a, box_b), 4),
        "text_coverage": round(text_coverage, 4),
        "text_intersection_in2": round(text_intersection, 4),
        "collision_depth_pt": round(_intersection_minor_axis(box_a, box_b) * 72.0, 2),
        "text_bboxes": [
            [round(v, 4) for v in _union_box(hit_a)],
            [round(v, 4) for v in _union_box(hit_b)],
        ],
    })


def _check_shape_pair_l1(slide: dict, slide_size, a: dict, b: dict,
                         occluders: list, cfg: tuple[float, float, float, float],
                         acc: dict) -> None:
    if a.get("group_id") and a.get("group_id") == b.get("group_id"):
        return
    if _is_chrome_and_label(a, b) or _is_container_pair(a, b):
        return
    if not (_has_text(a) and _has_text(b)):
        return
    max_overlap_share, occlusion_coverage, hard_text_coverage, min_collision_pt = cfg
    text_a, text_b = text_content_bbox(a), text_content_bbox(b)
    if text_a is None or text_b is None:
        cand = _unverified_overlap_candidate(slide["slide_index"], a, b, max_overlap_share)
        if cand is not None:
            acc["unverified_candidates"].append(cand)
        return
    if not (_has_measured_text_bbox(a) and _has_measured_text_bbox(b)):
        return
    backdrop = [(shape["id"], reason) for shape, reason in
                ((a, _backdrop_reason(a, b)), (b, _backdrop_reason(b, a))) if reason]
    if backdrop:
        acc["backdrop_pairs"].append({
            "slide": slide["slide_index"], "shapes": [a["id"], b["id"]],
            "backdrop": backdrop[0][0], "reason": backdrop[0][1],
        })
        return
    best, basis, hit_a, hit_b = _best_colliding_parts_l1(
        slide, slide_size, a, b, text_a, text_b, min_collision_pt)
    if best is None:
        return
    acc["pairs"] += 1
    hidden_pair = _hidden_pair_entries(
        slide["slide_index"], a, b, occluders, occlusion_coverage)
    if hidden_pair:
        acc["hidden"].extend(hidden_pair)
        return
    _record_pair_collision(
        acc, slide["slide_index"], a, b, best, basis, (hit_a, hit_b), hard_text_coverage)


def _best_cell_part_hit(slide: dict, slide_size, cells: list, parts: list,
                        min_pt: float):
    hits = []
    for cell in cells:
        box = cell["ink_bbox_in"]
        for part in parts:
            depth = _intersection_minor_axis(box, part) * 72.0
            if depth >= min_pt and not _glyphs_apart(slide, slide_size, box, part):
                hits.append((intersection_area(box, part), depth, cell, part))
    return max(hits, key=lambda hit: hit[1]) if hits else None


def _collect_table_cell_overlaps(slide: dict, slide_size, shapes: list,
                                 min_collision_pt: float, hard_text_coverage: float,
                                 acc: dict) -> set[str]:
    measured_tables: set[str] = set()
    min_pt = float(min_collision_pt)
    for table_shape in slide.get("shapes") or []:
        if table_shape.get("type") != "table":
            continue
        cells = [line for line in (table_shape.get("table") or {}).get("measured_cell_lines") or []
                 if line.get("ink_bbox_in")]
        if not cells:
            continue
        table_id = table_shape["id"]
        measured_tables.add(table_id)
        for sp in shapes:
            text_box = text_content_bbox(sp)
            if not _has_text(sp) or text_box is None or _backdrop_reason(sp):
                continue
            parts, basis = _collision_boxes(sp, text_box)
            if basis != "raster_ink":
                continue
            hit = _best_cell_part_hit(slide, slide_size, cells, parts, min_pt)
            if hit is None:
                continue
            area, depth, cell, part = hit
            box = cell["ink_bbox_in"]
            coverage = area / min(bbox_area(box), bbox_area(part))
            acc["pairs"] += 1
            hard = coverage >= hard_text_coverage
            acc["hard_collisions"] += int(hard)
            weight = 2.0 + 8.0 * min(coverage, 1.0)
            for shape_id in (table_id, sp["id"]):
                acc["bad_shapes"].add(shape_id)
                acc["bad_shape_weights"][shape_id] = max(
                    acc["bad_shape_weights"].get(shape_id, 0.0), weight)
            acc["offenders"].append({
                "slide": slide["slide_index"], "shapes": [table_id, sp["id"]],
                "types": ["table", sp["type"]], "severity": "hard" if hard else "soft",
                "source": "rendered", "measurement": "raster_cell_ink",
                "reason": "表格单元格文字与外部文本重叠",
                "text": cell["text"], "text_bboxes": [box],
                "text_coverage": round(coverage, 4),
                "collision_depth_pt": round(depth, 2),
                "text_intersection_in2": round(area, 4),
            })
    return measured_tables


def _struck_shapes_for_band(shapes: list, table_shape: dict,
                            band: tuple, min_pt: float) -> list:
    struck = []
    for sp in shapes:
        if sp is table_shape or not _has_text(sp):
            continue
        text_box = text_content_bbox(sp)
        if text_box is None or not _has_measured_text_bbox(sp):
            continue
        intersection = intersection_area(band, text_box)
        if intersection <= 1e-6:
            continue
        depth = _intersection_minor_axis(band, text_box) * 72.0
        if depth >= min_pt:
            struck.append((sp, text_box, intersection, depth))
    return struck


def _collect_table_band_overlaps(slide: dict, shapes: list, measured_tables: set[str],
                                 tolerance_pt: float, min_collision_pt: float,
                                 acc: dict) -> None:
    min_pt = float(min_collision_pt)
    for band, table_shape in _table_overflow_bands(slide, float(tolerance_pt) / 72.0):
        if table_shape["id"] in measured_tables:
            continue
        struck = _struck_shapes_for_band(shapes, table_shape, band, min_pt)
        if not struck:
            continue
        acc["pairs"] += 1
        acc["hard_collisions"] += 1
        acc["bad_shapes"].add(table_shape["id"])
        table_weight = 0.0
        for sp, text_box, intersection, _depth in struck:
            acc["bad_shapes"].add(sp["id"])
            covered = intersection / max(bbox_area(text_box), 1e-9)
            weight = 2.0 + 8.0 * min(covered, 1.0)
            table_weight = max(table_weight, weight)
            acc["bad_shape_weights"][sp["id"]] = max(
                acc["bad_shape_weights"].get(sp["id"], 0.0), weight)
        acc["bad_shape_weights"][table_shape["id"]] = max(
            acc["bad_shape_weights"].get(table_shape["id"], 0.0), table_weight)
        worst = max(struck, key=lambda item: item[3])
        acc["offenders"].append({
            "slide": slide["slide_index"],
            "shapes": [table_shape["id"]] + [item[0]["id"] for item in struck],
            "types": [table_shape["type"]],
            "severity": "hard",
            "source": "rendered",
            "reason": "表格文字溢出表格框，压住下方文字",
            "table_overflow_in": round(band[3], 4),
            "struck_text_objects": len(struck),
            "collision_depth_pt": round(worst[3], 2),
            "text_intersection_in2": round(sum(item[2] for item in struck), 4),
            "text_bboxes": [[round(v, 4) for v in band],
                            [round(v, 4) for v in worst[1]]],
            "text": (worst[0].get("text") or "")[:60],
        })


def _finalize_no_overlap(acc: dict, total_text_shapes: int, eligible: int,
                         slice_offenders: bool = False) -> CheckResult:
    coverage = total_text_shapes / eligible if eligible else None
    unverified = acc["unverified_candidates"]
    candidate_note = f"；另有 {len(unverified)} 处结构候选待复核" if unverified else ""
    base_evidence = {
        "unverified_candidates": unverified[:50],
        "backdrop_pairs": acc["backdrop_pairs"][:20],
        "measured_text_objects": total_text_shapes,
        "eligible_text_objects": eligible,
    }
    if not acc["pairs"]:
        result = ok("no_overlap", "无实测文字碰撞" + candidate_note, base_evidence)
        result.coverage = coverage
        return result
    hidden = acc["hidden"]
    uncertain = acc["uncertain_missing_font"]
    offenders = acc["offenders"]
    if not offenders:
        if hidden:
            result = ok(
                "no_overlap",
                f"{len(hidden)} 处文字被完全遮挡，已从可见碰撞中排除" + candidate_note,
                {**base_evidence, "hidden_text": hidden[:20],
                 "uncertain_missing_font": uncertain[:20]})
            result.coverage = coverage
            return result
        message = f"{acc['pairs']} 对重叠文本框未压到可靠的文字行"
        if uncertain:
            message += f"（另有 {len(uncertain)} 对因字体缺失仅作提醒）"
        result = ok("no_overlap", message + candidate_note,
                    {**base_evidence, "uncertain_missing_font": uncertain[:20]})
        result.coverage = coverage
        return result
    score = max(
        0.0,
        1.0 - sum(acc["bad_shape_weights"].values()) / max(total_text_shapes, 1),
    )
    evidence = {
        **base_evidence,
        "offenders": offenders[:20] if slice_offenders else offenders,
        "hidden_text": hidden[:20],
        "hard_collisions": acc["hard_collisions"],
        "uncertain_missing_font": uncertain[:20],
    }
    if acc["hard_collisions"]:
        evidence["readability_loss"] = True
    result = partial("no_overlap", score,
                     f"{len(offenders)} 处文字碰撞，波及 "
                     f"{len(acc['bad_shapes'])}/{total_text_shapes} 个实测文本对象"
                     + candidate_note,
                     evidence)
    result.coverage = coverage
    return result


@checker("no_overlap", category=CAT, default_level="blocker", default_weight=3.0)
def no_overlap(state: dict, max_overlap_share: float = 0.05,
               occlusion_coverage: float = 0.98,
               hard_text_coverage: float = 0.25,
               tolerance_pt: float = 2.0,
               min_collision_pt: float = 1.5,
               ignore_kinds: tuple = ()) -> CheckResult:
    """Text content must not unintentionally cover other text content."""
    slide_area = state["deck"]["slide_area_in2"]
    slide_size = state["deck"].get("slide_size_in")
    acc = {
        "offenders": [], "unverified_candidates": [], "backdrop_pairs": [],
        "hidden": [], "pairs": 0, "bad_shapes": set(),
        "bad_shape_weights": {}, "hard_collisions": 0,
        "uncertain_missing_font": [],
    }
    eligible = 0
    total_text_shapes = 0
    cfg = (max_overlap_share, occlusion_coverage, hard_text_coverage, min_collision_pt)
    for slide in state["slides"]:
        shapes = _content_shapes(slide, slide_area, tuple(ignore_kinds))
        occluders = opaque_occluders(slide)
        total_text_shapes += sum(
            1 for sp in shapes if _has_text(sp) and _has_measured_text_bbox(sp))
        eligible += sum(1 for sp in shapes if _has_text(sp))
        for i in range(len(shapes)):
            for j in range(i + 1, len(shapes)):
                _check_shape_pair_l1(
                    slide, slide_size, shapes[i], shapes[j], occluders, cfg, acc)
        measured_tables = _collect_table_cell_overlaps(
            slide, slide_size, shapes, min_collision_pt, hard_text_coverage, acc)
        _collect_table_band_overlaps(
            slide, shapes, measured_tables, tolerance_pt, min_collision_pt, acc)
    return _finalize_no_overlap(acc, total_text_shapes, eligible, slice_offenders=False)


def _unverified_glyph_band_occlusion(shape: dict, occluders: list) -> tuple[float, dict | None]:
    tm = shape.get("text_metrics") or {}
    if tm.get("horizontal_measurement") != "unverified":
        return 0.0, None
    bands = _line_glyph_bands(shape)
    if not bands:
        return 0.0, None
    total = sum(b[2] * b[3] for b in bands)
    z = int(shape.get("z") or 0)
    best, best_cover = 0.0, None
    for other in occluders:
        if int(other.get("z") or 0) <= z:
            continue
        covered = sum(opaque_intersection_area(b, other) for b in bands) / total
        if covered > best:
            best, best_cover = covered, other
    return min(best, 1.0), best_cover


_MASKED_MAX_INK_WIDTH_SHARE = 0.5
_MASKED_MIN_SELF_COLOUR_SHARE = 0.7
_MASKED_COLOUR_DISTANCE_SQ = 40 ** 2


def _last_line_ink_width(tm: dict, single_line: bool) -> float:
    ink = (tm.get("measured_text_ink_bbox_in") if single_line
           else tm.get("measured_last_line_ink_bbox_in"))
    if isinstance(ink, (list, tuple)) and len(ink) == 4:
        return float(ink[2])
    return 0.0


def _candidate_masked_last_line(shape: dict):
    tm = shape.get("text_metrics") or {}
    width = tm.get("measured_last_line_width_in")
    lines = [line.get("bbox_in") for line in tm.get("measured_lines") or []
             if isinstance(line, dict)]
    if not tm.get("measured") or not lines:
        return None
    if not isinstance(width, (int, float)) or width <= 0:
        return None
    if (tm.get("measured_overflow_vertical_in") or 0) > 0.02:
        return None
    if abs(float(shape.get("rotation") or 0)) > 0.1:
        return None
    last = lines[-1]
    if not (isinstance(last, (list, tuple)) and len(last) == 4):
        return None
    if _last_line_ink_width(tm, len(lines) == 1) >= _MASKED_MAX_INK_WIDTH_SHARE * float(width):
        return None
    return last, float(width)


def _colour_masked_share(slide: dict, slide_size, shape: dict) -> float | None:
    """Share of the last line's glyph band painted in the text's own colour."""
    cand = _candidate_masked_last_line(shape)
    if cand is None:
        return None
    last, width = cand
    colours = _run_colours(shape)
    png = (slide.get("render") or {}).get("png")
    if not colours or not png or not slide_size:
        return None
    try:
        np_mod, pixels = _load_slide_pixels(png)
    except _RENDER_LOAD_ERRORS:
        return None
    height, px_width = pixels.shape[:2]
    slide_w, slide_h = (float(v) for v in slide_size)
    x, y, w, h = (float(v) for v in last)
    w = min(w, width)
    y, h = y + 0.15 * h, 0.65 * h
    x0, y0 = max(0, int(x / slide_w * px_width)), max(0, int(y / slide_h * height))
    x1 = min(px_width, int((x + w) / slide_w * px_width + 0.9999))
    y1 = min(height, int((y + h) / slide_h * height + 0.9999))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    crop = pixels[y0:y1, x0:x1, :3].astype(np_mod.int32)
    near = np_mod.zeros(crop.shape[:2], dtype=bool)
    for rgb in colours:
        dist_sq = ((crop - np_mod.array(rgb)[None, None, :]) ** 2).sum(axis=2)
        near |= dist_sq <= _MASKED_COLOUR_DISTANCE_SQ
    return float(near.mean())


@checker("no_hidden_text", category=CAT, default_level="should",
         default_weight=1.0)
def no_hidden_text(state: dict, min_coverage: float = 0.98) -> CheckResult:
    """Report text fully covered by a later opaque shape, or painted in the
    colour of the surface beneath it (see `_colour_masked_share`).

    Hidden template layers are useful authoring evidence but not a visible text
    collision.  This check therefore remains advisory: it names the stale or
    masked content without vetoing an otherwise readable deck.

    A deck that was scanned and came back clean scores 1.000 and enters the
    weighted mean like any other check. Abstaining on a clean result used to
    keep it out of the CSR denominator entirely, which made "scanned, nothing
    found" indistinguishable from "never measured" in the scorecard. Only a
    deck with no text at all is still `na`, because then there is genuinely
    nothing to measure.
    """
    offenders = []
    total = 0
    slide_size = state["deck"].get("slide_size_in")
    for slide in state["slides"]:
        occluders = opaque_occluders(slide)
        for shape in slide.get("shapes") or []:
            if not _has_text(shape):
                continue
            total += 1
            is_hidden, share, covering = fully_occluded(
                shape, occluders, min_coverage
            )
            if not is_hidden:
                glyph_share, glyph_cover = _unverified_glyph_band_occlusion(shape, occluders)
                if glyph_share >= min_coverage:
                    is_hidden, share, covering = True, glyph_share, glyph_cover
            if not is_hidden:
                masked = _colour_masked_share(slide, slide_size, shape)
                if masked is not None and masked >= _MASKED_MIN_SELF_COLOUR_SHARE:
                    offenders.append({
                        "slide": slide["slide_index"],
                        "shape": shape["id"],
                        "text": (shape.get("text") or "")[:80],
                        "coverage": round(masked, 4),
                        "occluder": None,
                        "occluder_type": None,
                        "occluder_fill": None,
                        "reason": "colour_masked",
                    })
                continue
            fill = (covering or {}).get("fill") or {}
            offenders.append({
                "slide": slide["slide_index"],
                "shape": shape["id"],
                "text": (shape.get("text") or "")[:80],
                "coverage": round(share, 4),
                "occluder": covering.get("id") if covering else None,
                "occluder_type": covering.get("type") if covering else None,
                "occluder_fill": fill.get("hex"),
            })
    if not total:
        return na("no_hidden_text", "无文本对象")
    if not offenders:
        return ok("no_hidden_text",
                  f"已检查 {total} 个文本对象，未发现被遮挡文字")
    score = max(0.0, 1.0 - len(offenders) / total)
    return partial(
        "no_hidden_text",
        score,
        f"{len(offenders)}/{total} 个文本对象被完全遮挡",
        {"offenders": offenders},
    )


def _is_opaque_rect_textbox_cover(shape: dict, kind: str) -> bool:
    if kind not in ("shape", "textbox"):
        return False
    if shape.get("geometry") not in ("preset:rect", "preset:roundRect"):
        return False
    if shape.get("group_id") or abs(float(shape.get("rotation") or 0)) > 0.1:
        return False
    return opaque_hex(shape.get("fill") or {}) is not None


def _has_cover_fill(fill: dict) -> bool:
    try:
        alpha = fill.get("alpha")
        if alpha is not None and float(alpha) < 0.35:
            return False
    except (TypeError, ValueError):
        return False
    return bool(opaque_hex(fill) or has_visual_fill(fill))


def _is_foreground_cover(shape: dict, slide_area: float) -> bool:
    """A later object that can hide glyphs, not a page plate or hairline."""
    if soft_picture_decoration(shape):
        return False
    kind = str(shape.get("type") or "")
    if kind in ("group", "connector"):
        return False
    area = _area(shape)
    if area <= 100.0 / (96.0 * 96.0) or area >= 0.90 * slide_area:
        return False
    if kind in ("picture", "chart", "table"):
        return True
    if (shape.get("text") or "").strip():
        return _is_opaque_rect_textbox_cover(shape, kind)
    if shape.get("geometry") == "custom":
        return False
    _, _, w, h = bbox_of(shape)
    if min(w, h) < 8.0 / 96.0 and not (w >= 4.0 * h and h >= 2.0 / 96.0):
        return False
    return _has_cover_fill(shape.get("fill") or {})


def _is_boundary_plate(shape: dict, slide_area: float) -> bool:
    """A visible fill whose authored edge can collide with rendered text.

    Unlike an occluder, a low-alpha card does not hide glyphs and must not be
    fed into the ordinary coverage branch.  Its boundary is nevertheless an
    exact authored edge: when two or more aligned cards start inside the PDF
    glyph box, the text has visibly entered the card row.  Keep these plates
    only for the aggregate edge-crossing branch.
    """
    kind = str(shape.get("type") or "")
    if kind in ("group", "connector", "picture", "chart", "table"):
        return False
    area = _area(shape)
    if area <= 100.0 / (96.0 * 96.0) or area >= 0.90 * slide_area:
        return False
    if (shape.get("text") or "").strip() or shape.get("geometry") == "custom":
        return False
    _, _, width, height = bbox_of(shape)
    if min(width, height) < 8.0 / 96.0:
        return False
    fill = shape.get("fill") or {}
    try:
        alpha = fill.get("alpha")
        if alpha is not None and float(alpha) <= 0.0:
            return False
    except (TypeError, ValueError):
        return False
    return bool(fill.get("hex") or has_visual_fill(fill))


def _plate_between(slide: dict, text_box, lower_z: int, upper_z: int) -> bool:
    """True when an opaque plate is stacked between two layers under the text."""
    for shape in slide.get("shapes") or []:
        z = shape.get("z")
        if z is None or not (int(lower_z) < int(z) < int(upper_z)):
            continue
        if (shape.get("text") or "").strip() or shape.get("geometry") == "custom":
            continue
        if opaque_hex(shape.get("fill") or {}) is None:
            continue
        if contains(shape, text_box):
            return True
    return False


def _merged_interval_length(intervals: list[tuple[float, float]]) -> float:
    """Length of an axis-aligned interval union."""
    spans = sorted((float(start), float(end)) for start, end in intervals
                   if float(end) > float(start))
    if not spans:
        return 0.0
    total = 0.0
    start, end = spans[0]
    for next_start, next_end in spans[1:]:
        if next_start <= end:
            end = max(end, next_end)
            continue
        total += end - start
        start, end = next_start, next_end
    return total + end - start


def _rect_union_area(rects: list[tuple[float, float, float, float]]) -> float:
    """Exact union area for the small axis-aligned sets used by this check."""
    boxes = [(float(x), float(y), float(w), float(h))
             for x, y, w, h in rects if float(w) > 0 and float(h) > 0]
    xs = sorted({x for x, _y, w, _h in boxes}
                | {x + w for x, _y, w, _h in boxes})
    total = 0.0
    for left, right in zip(xs, xs[1:]):
        if right <= left:
            continue
        vertical = [(y, y + h) for x, y, w, h in boxes
                    if x < right and x + w > left]
        total += (right - left) * _merged_interval_length(vertical)
    return total


def _group_aligned_edge_peers(
        peers: list[tuple[float, dict, tuple[float, float, float, float]]],
        edge_tolerance: float,
) -> list[list[tuple[dict, tuple[float, float, float, float]]]]:
    groups: list[list[tuple[dict, tuple[float, float, float, float]]]] = []
    current: list[tuple[dict, tuple[float, float, float, float]]] = []
    anchor: float | None = None
    for edge, visual, clipped in peers:
        if anchor is None or edge - anchor <= edge_tolerance:
            current.append((visual, clipped))
            if anchor is None:
                anchor = edge
            continue
        if len(current) >= 2:
            groups.append(current)
        current = [(visual, clipped)]
        anchor = edge
    if len(current) >= 2:
        groups.append(current)
    return groups


def _aligned_occluder_groups(
        text_box: tuple[float, float, float, float],
        visuals: list[dict], shape_z: int,
        edge_tolerance: float,
) -> list[list[tuple[dict, tuple[float, float, float, float]]]]:
    """Group later plates whose aligned edge collectively crosses text."""
    tx, ty, tw, th = text_box
    right, bottom = tx + tw, ty + th
    candidates: list[tuple[str, float, dict, tuple[float, float, float, float]]] = []
    for visual in visuals:
        if int(visual.get("z") or 0) <= shape_z or contains(visual, text_box):
            continue
        vx, vy, vw, vh = bbox_of(visual)
        ix0, iy0 = max(tx, vx), max(ty, vy)
        ix1, iy1 = min(right, vx + vw), min(bottom, vy + vh)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        clipped = (ix0, iy0, ix1 - ix0, iy1 - iy0)
        if ty < vy < bottom:
            candidates.append(("top", vy, visual, clipped))
        if ty < vy + vh < bottom:
            candidates.append(("bottom", vy + vh, visual, clipped))

    groups: list[list[tuple[dict, tuple[float, float, float, float]]]] = []
    for edge_kind in ("top", "bottom"):
        peers = sorted(
            ((edge, visual, clipped)
             for kind, edge, visual, clipped in candidates if kind == edge_kind),
            key=lambda item: (item[0], item[2][0], str(item[1].get("id") or "")),
        )
        groups.extend(_group_aligned_edge_peers(peers, edge_tolerance))
    return groups


#: A glyph band at least this much inside a card is "on" it ...
_STRADDLE_ON_SHARE = 0.6
#: ... and at most this much is "off" it.
_STRADDLE_OFF_SHARE = 0.1


def _lines_straddle_plate(shape: dict, plate: dict, slide_width: float) -> float | None:
    """Share of `shape`'s glyph bands on `plate` when the paragraph straddles
    the card's edge: at least one line on the card and one off it.

    Text wholly on a card (its own surface) and text wholly beside one are
    composition. A paragraph cut in two by a card edge is neither: one part of
    it reads on the card, the rest on the page. Page-wide bands are excluded,
    since a heading running across a header band is an authored layout.
    """
    if not _has_text(shape) or shape is plate:
        return None
    if plate.get("group_id") and plate.get("group_id") == shape.get("group_id"):
        return None
    px, py, pw, ph = bbox_of(plate)
    if slide_width > 0 and pw >= 0.9 * slide_width:
        return None
    bands = _line_glyph_bands(shape)
    if len(bands) < 2:
        return None
    on, off = [], []
    first_on = None
    for band in sorted(bands, key=lambda b: b[1]):
        area = band[2] * band[3]
        if area <= 0:
            continue
        share = intersection_area(band, (px, py, pw, ph)) / area
        if first_on is None:
            first_on = share >= _STRADDLE_ON_SHARE
        if share >= _STRADDLE_ON_SHARE:
            on.append(area)
        elif share <= _STRADDLE_OFF_SHARE:
            off.append(area)
    # Text that starts on the card owns it; lines running off the bottom are
    # an overflow, which `text_within_card` reports.
    if first_on or not on or not off:
        return None
    return sum(on) / (sum(on) + sum(off))


def _measured_line_boxes(shape: dict, fallback) -> list:
    """Per-line boxes the renderer laid out, or the whole block if it has none."""
    boxes = []
    for line in (shape.get("text_metrics") or {}).get("measured_lines") or []:
        box = line.get("bbox_in")
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            continue
        lx, ly, lw, lh = (float(value) for value in box)
        if lw > 0 and lh > 0:
            boxes.append((lx, ly, lw, lh))
    return boxes or [fallback]


def _band_line_coverage(shape: dict, text_box, rects) -> tuple[float, float]:
    """Best (area share, width share) any single line of `shape` gives up to `rects`.

    How much of the text a crossing band eats is a fact about the line it
    crosses, not about the block. Dividing by the whole block's area answers a
    different question and understates the damage in proportion to how tall
    the frame is: a row of cards running across the bottom of a two-line
    title's second line can cover 8% of that line while only covering 3.8% of
    the whole block (under the 5% floor), leaving visible border-glyph clashes
    unreported.

    The *width* share stays a block-level measure, and callers pass their own.
    It answers whether the band runs across the text rather than clipping a
    corner of it, and a paragraph's short tail line is spanned by anything
    wide enough to sit under the paragraph at all - which is how pills tucked
    under a closing line, tangent to the glyphs with no
    visible contact, would otherwise be read as cutting through them.
    """
    best = (0.0, 0.0)
    for lx, ly, lw, lh in _measured_line_boxes(shape, text_box):
        clipped = []
        for rx, ry, rw, rh in rects:
            ix0, iy0 = max(lx, rx), max(ly, ry)
            ix1, iy1 = min(lx + lw, rx + rw), min(ly + lh, ry + rh)
            if ix1 > ix0 and iy1 > iy0:
                clipped.append((ix0, iy0, ix1 - ix0, iy1 - iy0))
        if not clipped:
            continue
        share = _rect_union_area(clipped) / (lw * lh)
        if share <= best[0]:
            continue
        width = _merged_interval_length(
            [(rect[0], rect[0] + rect[2]) for rect in clipped]) / lw
        best = (share, width)
    return best


#: Share of a text box a cut-out's opaque cells must cover to occlude it.
_CUTOUT_TEXT_COVER_MAX = 0.02
#: Opaque-pixel share at or below which a picture is a cut-out.
_CUTOUT_MAX_OPAQUE = 0.75


def kind_is_cutout(shape: dict) -> bool:
    """A picture with a measured opacity grid that is mostly transparent."""
    if str(shape.get("type") or "") != "picture":
        return False
    alpha = (shape.get("image") or {}).get("alpha") or {}
    share = alpha.get("opaque_share")
    return (bool(alpha.get("opaque_grid")) and isinstance(share, (int, float))
            and 0 <= share <= _CUTOUT_MAX_OPAQUE)


#: How deep a band must cut into one rendered line's glyphs to count as
#: crossing that line, rather than being tangent to it.
_BAND_BITE_MIN_SHARE = 0.20
_BAND_BITE_MIN_PT = 2.0


def _valid_line_boxes(tm: dict) -> list:
    out = []
    for item in tm.get("measured_lines") or []:
        box = item.get("bbox_in")
        if isinstance(box, (list, tuple)) and len(box) == 4:
            out.append(box)
    return out


def _part_bite_spans_and_depth(part_box: tuple, line_h: float, rects) -> tuple[list, float]:
    px, py, pw, ph = part_box
    spans, depth = [], 0.0
    for rx, ry, rw, rh in rects:
        x0, x1 = max(px, rx), min(px + pw, rx + rw)
        y0, y1 = max(py, ry), min(py + ph, ry + rh)
        if x1 <= x0 or y1 <= y0:
            continue
        if ry <= py and ry + rh >= py + ph:
            continue
        spans.append((x0, x1))
        depth = max(depth, min(y1 - y0, line_h))
    return spans, depth


def _band_bitten_ink_parts(shape: dict, rects, min_width_share: float) -> list:
    tm = shape.get("text_metrics") or {}
    if tm.get("horizontal_measurement") != "raster_ink":
        return []
    bitten = []
    lines = _valid_line_boxes(tm)
    for part in tm.get("measured_ink_parts_in") or []:
        if not (isinstance(part, (list, tuple)) and len(part) == 4):
            continue
        px, py, pw, ph = (float(v) for v in part)
        if pw <= 0 or ph <= 0:
            continue
        line_count = max(1, sum(1 for b in lines if py <= b[1] + b[3] / 2 <= py + ph))
        line_h = ph / line_count
        spans, depth = _part_bite_spans_and_depth((px, py, pw, ph), line_h, rects)
        if not spans:
            continue
        if (_merged_interval_length(spans) / pw >= min_width_share
                and depth * 72.0 >= _BAND_BITE_MIN_PT
                and depth >= _BAND_BITE_MIN_SHARE * line_h):
            bitten.append([px, py, pw, ph])
    return bitten


_TAIL_MAX_PAINTED_SHARE = 0.6
_TAIL_MIN_COVERED_SHARE = 0.6
_TAIL_MIN_LINE_SHARE = 0.3


def _alnum_measured_line_boxes(tm: dict) -> list:
    out = []
    for item in tm.get("measured_lines") or []:
        box = item.get("bbox_in")
        if (isinstance(box, (list, tuple)) and len(box) == 4
                and any(ch.isalnum() for ch in str(item.get("text") or ""))):
            out.append(box)
    return out


def _single_line_ink_parts(ly: float, lh: float, parts: list, lines: list) -> list:
    out = []
    for part in parts:
        if not (ly <= part[1] + part[3] / 2 <= ly + lh):
            continue
        shared = sum(1 for b in lines if part[1] <= b[1] + b[3] / 2 <= part[1] + part[3])
        if shared == 1:
            out.append(part)
    return out


def _rect_covers_missing_tail(line_box: tuple, painted_left: float,
                              painted_right: float, rect, pixel: float) -> bool:
    lx, ly, lw, lh = line_box
    if (painted_right - painted_left) >= _TAIL_MAX_PAINTED_SHARE * lw:
        return False
    rx, ry, rw, rh = rect
    if painted_right > rx + 2 * pixel:
        return False
    if not (rx < lx + lw and rx + rw >= lx + lw - 0.02):
        return False
    tall = min(ly + lh, ry + rh) - max(ly, ry)
    covered = intersection_area(line_box, rect) / (lw * lh)
    return tall >= _TAIL_MIN_COVERED_SHARE * lh and covered >= _TAIL_MIN_LINE_SHARE


def _covered_line_tail(shape: dict, rect) -> list:
    tm = shape.get("text_metrics") or {}
    if tm.get("horizontal_measurement") != "raster_ink":
        return []
    lines = _alnum_measured_line_boxes(tm)
    parts = [p for p in tm.get("measured_ink_parts_in") or []
             if isinstance(p, (list, tuple)) and len(p) == 4]
    pixel = _ink_pixel_in(shape) or 1 / 144
    out = []
    for lx, ly, lw, lh in (tuple(float(v) for v in b) for b in lines):
        if lw <= 0 or lh <= 0:
            continue
        own = _single_line_ink_parts(ly, lh, parts, lines)
        if not own:
            continue
        painted_right = max(p[0] + p[2] for p in own)
        painted_left = min(p[0] for p in own)
        if _rect_covers_missing_tail((lx, ly, lw, lh), painted_left, painted_right, rect, pixel):
            out.append([lx, ly, lw, lh])
    return out


_OCCLUSION_REASON_LABELS = {
    "text_crosses_picture_edge": "文字跨越图片边缘",
    "text_straddles_card_edge": "段落跨越卡片边缘",
    "background_rule_crossing": "底层线条横穿文字",
    "aggregate_wide_band_crossing": "同排色块横穿文字",
    "wide_band_crossing": "宽色条横穿文字",
}


def _best_single_table_occluder(overflow_box: tuple, table_z: int, visuals: list[dict],
                                min_depth: float, min_width_share: float):
    tx, frame_bottom, tw, overflow_h = overflow_box
    ink_bottom = frame_bottom + overflow_h
    best_state = (0.0, None, None, 0.0, 0.0)
    for visual in visuals:
        if int(visual.get("z") or 0) <= table_z:
            continue
        vx, vy, vw, vh = bbox_of(visual)
        overlap_w = max(0.0, min(tx + tw, vx + vw) - max(tx, vx))
        overlap_h = max(0.0, min(ink_bottom, vy + vh) - max(frame_bottom, vy))
        width_share = overlap_w / tw
        if overlap_h <= min_depth or width_share < min_width_share:
            continue
        share = (overlap_w * overlap_h) / (tw * overflow_h)
        if share > best_state[0]:
            best_state = (share, visual, [visual], overlap_h, width_share)
    return best_state


def _best_group_table_occluder(overflow_box: tuple, table_z: int, visuals: list[dict],
                               aggregate_edge_tol: float, min_depth: float,
                               min_width_share: float, best_state: tuple):
    _tx, _fb, tw, overflow_h = overflow_box
    for group in _aligned_occluder_groups(overflow_box, visuals, table_z, aggregate_edge_tol):
        group_shapes = [item[0] for item in group]
        clipped = [item[1] for item in group]
        union_share = _rect_union_area(clipped) / (tw * overflow_h)
        union_width = _merged_interval_length(
            [(rect[0], rect[0] + rect[2]) for rect in clipped]) / tw
        union_depth = max(rect[3] for rect in clipped)
        if (union_depth > min_depth and union_width >= min_width_share
                and union_share > best_state[0]):
            best_state = (union_share, group_shapes[0], group_shapes, union_depth, union_width)
    return best_state


def _table_overflow_occlusion_hit(slide: dict, table_shape: dict, visuals: list[dict],
                                  min_depth: float, min_width_share: float,
                                  aggregate_edge_tol: float) -> tuple[bool, dict | None]:
    table = table_shape.get("table") or {}
    ink_bottom = table.get("ink_bottom_in")
    if not table.get("measured") or not isinstance(ink_bottom, (int, float)):
        return False, None
    tx, ty, tw, th = bbox_of(table_shape)
    frame_bottom = ty + th
    overflow_h = float(ink_bottom) - frame_bottom
    if tw <= 0 or overflow_h <= min_depth:
        return True, None
    table_z = int(table_shape.get("z") or 0)
    overflow_box = (tx, frame_bottom, tw, overflow_h)
    best_state = _best_single_table_occluder(
        overflow_box, table_z, visuals, min_depth, min_width_share)
    best_state = _best_group_table_occluder(
        overflow_box, table_z, visuals, aggregate_edge_tol, min_depth, min_width_share, best_state)
    best_share, best, best_occluders, best_depth, best_width_share = best_state
    if best is None:
        return True, None
    best_occluders = best_occluders or [best]
    cells = table.get("cells") or []
    last_row = cells[-1] if cells else []
    preview = " | ".join(str(cell.get("text") or "")
                         for cell in last_row if isinstance(cell, dict))
    return True, {
        "slide": slide.get("slide_index"),
        "shape": table_shape.get("id"),
        "text": preview[:80],
        "coverage": round(best_share, 4),
        "reason_code": "table_ink_occluded",
        "reason": "表格溢出文字被下方色块遮挡",
        "occluder": best.get("id"),
        "occluders": [item.get("id") for item in best_occluders],
        "occluder_type": best.get("type"),
        "table_ink_overflow_pt": round(overflow_h * 72.0, 1),
        "occluded_depth_pt": round(best_depth * 72.0, 1),
        "width_share": round(best_width_share, 4),
    }


def _unverified_occlusion_candidate(slide: dict, shape: dict,
                                    visuals: list[dict]) -> dict | None:
    frame = bbox_of(shape)
    frame_area = bbox_area(frame)
    shape_z = int(shape.get("z") or 0)
    candidate_occluders = []
    for visual in visuals:
        if int(visual.get("z") or 0) <= shape_z or contains(visual, frame):
            continue
        if frame_area > 0 and intersection_area(frame, visual) / frame_area >= 0.02:
            candidate_occluders.append(visual)
    if not candidate_occluders:
        return None
    return {
        "slide": slide.get("slide_index"),
        "shape": shape.get("id"),
        "text": (shape.get("text") or "")[:80],
        "occluder": candidate_occluders[0].get("id"),
        "occluders": [item.get("id") for item in candidate_occluders],
        "reason_code": "render_attribution_failed",
        "reason": ("渲染文字归属失败；XML 对象框与后置视觉对象"
                   "相交，仅列为待复核候选，不计分"),
        "source": "xml_structural_candidate",
    }


def _hidden_lines_offender(slide: dict, shape: dict, hidden: list[dict]) -> dict:
    measured_lines = (shape.get("text_metrics") or {}).get("measured_lines") or []
    return {
        "slide": slide.get("slide_index"),
        "shape": shape.get("id"),
        "text": hidden[0]["text"] or (shape.get("text") or "")[:80],
        "coverage": round(len(hidden) / len(measured_lines or [1]), 4),
        "reason_code": "line_ink_missing",
        "reason": f"{len(hidden)} 行文字被上层对象完全盖住，渲染中没有留下任何笔画",
        "occluder": hidden[0]["covers"][0],
        "occluders": sorted({cover for item in hidden for cover in item["covers"]}),
        "occluder_type": hidden[0]["cover_types"][0],
        "hidden_lines": hidden,
        "lines_total": len(measured_lines),
    }


def _is_thin_shape_rule(visual: dict, vw: float, vh: float) -> bool:
    if str(visual.get("type") or "") != "shape":
        return False
    short = min(vw, vh)
    return short > 0.0 and short * 72.0 <= 4.0 and max(vw, vh) / short >= 8.0


def _foreground_visual_hit_l1(slide: dict, shape: dict, text_box: tuple,
                              text_area: float, visual: dict, share: float,
                              width_share: float, cfg: dict):
    if (kind_is_cutout(visual)
            and opaque_intersection_area(text_box, visual)
            <= _CUTOUT_TEXT_COVER_MAX * text_area):
        return None
    vx, vy, vw, vh = bbox_of(visual)
    line_share, _lw = _band_line_coverage(shape, text_box, [(vx, vy, vw, vh)])
    has_vis_text = _has_text(visual)
    wide_band = (
        str(visual.get("type") or "") != "chart"
        and line_share >= cfg["band_min_coverage"]
        and width_share >= cfg["band_min_width_share"]
        and (_reaches_painted_text(shape, vy, vy + vh, slide)
             or (has_vis_text and _erased_last_line_sliver(shape, vy, vy + vh)))
    )
    bitten = ([] if wide_band else _band_bitten_ink_parts(
        shape, [(vx, vy, vw, vh)], cfg["band_min_width_share"]))
    if not wide_band and not bitten:
        bitten = _covered_line_tail(shape, (vx, vy, vw, vh))
    wide_band = wide_band or bool(bitten)
    min_cov = cfg["min_coverage"]
    if not (share >= min_cov or wide_band):
        return None
    cand_share = max(share, line_share) if wide_band and has_vis_text else share
    reason = "wide_band_crossing" if wide_band else "area_coverage"
    return (cand_share, visual, [visual], reason, bitten if share < min_cov else [])


def _background_rule_hit_l1(slide: dict, shape: dict, text_box: tuple,
                            shape_z: int, visual: dict, visual_z: int,
                            share: float, band_min_coverage: float):
    if _plate_between(slide, text_box, visual_z, shape_z):
        return None
    vx, vy, vw, vh = bbox_of(visual)
    line_share, line_width = _band_line_coverage(shape, text_box, [(vx, vy, vw, vh)])
    if not (line_share >= band_min_coverage and line_width >= 0.50
            and _reaches_painted_text(shape, vy, vy + vh, slide)):
        return None
    return (max(share, line_share), visual, [visual], "background_rule_crossing", [])


def _picture_edge_hit(slide: dict, text_box: tuple, shape_z: int, visual: dict,
                      visual_z: int, share: float, width_share: float, cfg: dict):
    if str(visual.get("type") or "") != "picture" or share < cfg["picture_edge_min_coverage"]:
        return None
    if _plate_between(slide, text_box, visual_z, shape_z):
        return None
    tx, ty, tw, th = text_box
    vx, vy, vw, vh = bbox_of(visual)
    tol = cfg["picture_edge_tol"]
    min_par = cfg["picture_edge_min_parallel_share"]
    vertical = max(0.0, min(ty + th, vy + vh) - max(ty, vy))
    height_share = vertical / th if th > 0 else 0.0
    crosses_h = width_share >= min_par and (
        ty + tol < vy < ty + th - tol or ty + tol < vy + vh < ty + th - tol)
    crosses_v = height_share >= min_par and (
        tx + tol < vx < tx + tw - tol or tx + tol < vx + vw < tx + tw - tol)
    if not (crosses_h or crosses_v):
        return None
    return (share, visual, [visual], "text_crosses_picture_edge", [])


def _best_visual_occluder_l1(slide: dict, shape: dict, text_box: tuple,
                             text_area: float, shape_z: int,
                             visuals: list[dict], cfg: dict):
    tx, _ty, tw, _th = text_box
    own_surface = (opaque_hex(shape.get("fill") or {}) is not None
                   and contains(shape, text_box))
    best_state = (0.0, None, None, None, [])
    for visual in visuals:
        visual_z = int(visual.get("z") or 0)
        if visual_z == shape_z or contains(visual, text_box):
            continue
        if own_surface and visual_z < shape_z:
            continue
        share = intersection_area(text_box, visual) / text_area
        vx, _vy, vw, vh = bbox_of(visual)
        width_share = max(0.0, min(tx + tw, vx + vw) - max(tx, vx)) / tw if tw > 0 else 0.0
        if visual_z > shape_z:
            cand = _foreground_visual_hit_l1(
                slide, shape, text_box, text_area, visual, share, width_share, cfg)
        elif _is_thin_shape_rule(visual, vw, vh):
            cand = _background_rule_hit_l1(
                slide, shape, text_box, shape_z, visual, visual_z,
                share, cfg["band_min_coverage"])
        else:
            cand = _picture_edge_hit(
                slide, text_box, shape_z, visual, visual_z, share, width_share, cfg)
        if cand is not None and cand[0] > best_state[0]:
            best_state = cand
    return best_state


def _best_boundary_plate_hit_l1(slide: dict, shape: dict, text_box: tuple,
                                text_area: float, shape_z: int,
                                boundary_plates: list[dict], slide_width: float,
                                cfg: dict, best_state: tuple):
    for plate in boundary_plates:
        straddle = _lines_straddle_plate(shape, plate, slide_width)
        if straddle is not None and straddle > best_state[0]:
            best_state = (straddle, plate, [plate], "text_straddles_card_edge", [])
    tw = text_box[2]
    for group in _aligned_occluder_groups(
            text_box, boundary_plates, shape_z, cfg["aggregate_edge_tol"]):
        group_shapes = [item[0] for item in group]
        clipped = [item[1] for item in group]
        union_share = _rect_union_area(clipped) / text_area
        union_width = _merged_interval_length(
            [(rect[0], rect[0] + rect[2]) for rect in clipped]) / tw
        line_share, _lw = _band_line_coverage(shape, text_box, clipped)
        block_hit = (
            union_share >= cfg["min_coverage"]
            or (line_share >= cfg["band_min_coverage"]
                and union_width >= cfg["band_min_width_share"]
                and any(_reaches_painted_text(shape, rect[1], rect[1] + rect[3], slide)
                        for rect in clipped))
        )
        bitten = ([] if block_hit else _band_bitten_ink_parts(
            shape, clipped, cfg["band_min_width_share"]))
        if (block_hit or bool(bitten)) and union_share > best_state[0]:
            best_state = (
                union_share, group_shapes[0], group_shapes,
                "aggregate_wide_band_crossing", bitten,
            )
    return best_state


def _occlusion_text_bboxes_extra(shape: dict, best: dict, best_bitten: list) -> dict:
    if _has_text(best):
        lines = (shape.get("text_metrics") or {}).get("measured_lines") or []
        boxes = [
            line["bbox_in"] for line in lines
            if isinstance(line.get("bbox_in"), (list, tuple))
            and len(line["bbox_in"]) == 4
            and intersection_area(line["bbox_in"], best) > 0
        ]
        return {"text_bboxes": boxes}
    if best_bitten:
        return {"text_bboxes": [[round(v, 4) for v in part] for part in best_bitten]}
    return {}


def _build_text_occlusion_offender_l1(slide: dict, shape: dict, best_state: tuple) -> dict | None:
    best_share, best, best_occluders, best_reason, best_bitten = best_state
    if best is None:
        return None
    best_occluders = best_occluders or [best]
    return {
        "slide": slide.get("slide_index"),
        "shape": shape.get("id"),
        "text": (shape.get("text") or "")[:80],
        "coverage": round(best_share, 4),
        "reason_code": best_reason,
        "reason": _OCCLUSION_REASON_LABELS.get(best_reason, "前景元素遮挡文字"),
        "occluder": best.get("id"),
        "occluders": [item.get("id") for item in best_occluders],
        "occluder_type": best.get("type"),
        **_occlusion_text_bboxes_extra(shape, best, best_bitten),
    }


def _append_contact_occlusions(slides: list, offenders: list[dict]) -> None:
    for slide in slides:
        sidx = slide["slide_index"]
        already = {o["shape"] for o in offenders if o["slide"] == sidx}
        offenders.extend(text_stroke_contacts(slide, already))
        already.update(o["shape"] for o in offenders if o["slide"] == sidx)
        offenders.extend(unverified_stroke_contacts(slide, already))
        already.update(o["shape"] for o in offenders if o["slide"] == sidx)
        offenders.extend(text_marker_contacts(slide, already))
        offenders.extend(table_cell_contacts(slide, already))
        already.update(o["shape"] for o in offenders if o["slide"] == sidx)
        offenders.extend(picture_clipped_lines(slide, already))


def _finalize_visual_occlusion(offenders: list[dict], unverified_candidates: list,
                               measured_total: int, eligible_total: int,
                               evidence_cfg: dict, slice_offenders: bool) -> CheckResult:
    if not eligible_total:
        return na("no_visual_occlusion", "无文本对象")
    coverage = measured_total / eligible_total
    candidate_note = (f"；另有 {len(unverified_candidates)} 处结构候选待复核"
                      if unverified_candidates else "")
    evidence = {
        "unverified_candidates": unverified_candidates[:50],
        "measured_objects": measured_total,
        "eligible_objects": eligible_total,
        **evidence_cfg,
    }
    if not offenders:
        result = ok("no_visual_occlusion",
                    f"已实测 {measured_total}/{eligible_total} 个对象，"
                    "未发现图片、图表或色块遮挡" + candidate_note,
                    evidence)
        result.coverage = coverage
        return result
    score = max(0.0, 1.0 - len(offenders) / max(measured_total, 1))
    evidence["offenders"] = offenders[:20] if slice_offenders else offenders
    if any(item["coverage"] >= 0.50
           and item["reason_code"] != "text_crosses_picture_edge"
           for item in offenders):
        evidence["content_loss"] = True
    result = partial(
        "no_visual_occlusion", score,
        f"{len(offenders)}/{measured_total} 个实测对象被图片、图表或色块部分遮挡"
        + candidate_note,
        evidence,
    )
    result.coverage = coverage
    return result


def _eval_slide_text_occlusion_l1(slide: dict, shape: dict, visuals: list[dict],
                                  boundary_plates: list[dict], slide_width: float,
                                  cfg: dict, offenders: list[dict],
                                  unverified_candidates: list) -> int:
    text_box = text_content_bbox(shape)
    if text_box is None:
        cand = _unverified_occlusion_candidate(slide, shape, visuals)
        if cand is not None:
            unverified_candidates.append(cand)
        return 0
    text_area = bbox_area(text_box)
    if text_area <= 0:
        return 1
    hidden = _hidden_lines(shape, visuals)
    if hidden:
        offenders.append(_hidden_lines_offender(slide, shape, hidden))
        return 1
    shape_z = int(shape.get("z") or 0)
    best_state = _best_visual_occluder_l1(
        slide, shape, text_box, text_area, shape_z, visuals, cfg)
    best_state = _best_boundary_plate_hit_l1(
        slide, shape, text_box, text_area, shape_z,
        boundary_plates, slide_width, cfg, best_state)
    entry = _build_text_occlusion_offender_l1(slide, shape, best_state)
    if entry is not None:
        offenders.append(entry)
    return 1


@checker("no_visual_occlusion", category=CAT, default_level="must",
         default_weight=1.5)
def no_visual_occlusion(state: dict, min_coverage: float = 0.30,
                        band_min_coverage: float = 0.05,
                        band_min_width_share: float = 0.80,
                        aggregate_edge_tolerance_pt: float = 2.0,
                        table_ink_min_depth_pt: float = 2.0,
                        table_ink_min_width_share: float = 0.50,
                        picture_edge_min_coverage: float = 0.15,
                        picture_edge_tolerance_pt: float = 2.0,
                        picture_edge_min_parallel_share: float = 0.50) -> CheckResult:
    """Text must not be partially covered by a later picture, chart, table or fill."""
    slide_area = float(state["deck"].get("slide_area_in2") or 0.0)
    if slide_area <= 0:
        sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
        slide_area = sw * sh
    slide_width = float((state["deck"].get("slide_size_in") or (0.0, 0.0))[0] or 0.0)
    cfg = {
        "min_coverage": min_coverage,
        "band_min_coverage": band_min_coverage,
        "band_min_width_share": band_min_width_share,
        "aggregate_edge_tol": float(aggregate_edge_tolerance_pt) / 72.0,
        "table_ink_min_depth": float(table_ink_min_depth_pt) / 72.0,
        "table_ink_min_width_share": table_ink_min_width_share,
        "picture_edge_min_coverage": picture_edge_min_coverage,
        "picture_edge_tol": float(picture_edge_tolerance_pt) / 72.0,
        "picture_edge_min_parallel_share": picture_edge_min_parallel_share,
    }
    offenders: list[dict] = []
    unverified_candidates: list[dict] = []
    measured_total = 0
    eligible_total = 0
    slides = state.get("slides") or []
    for slide in slides:
        shapes = slide.get("shapes") or []
        visuals = [s for s in shapes if _is_foreground_cover(s, slide_area)]
        boundary_plates = [s for s in shapes if _is_boundary_plate(s, slide_area)]
        for shape in shapes:
            if str(shape.get("type") or "") == "table":
                eligible_total += 1
                was_measured, hit = _table_overflow_occlusion_hit(
                    slide, shape, visuals, cfg["table_ink_min_depth"],
                    table_ink_min_width_share, cfg["aggregate_edge_tol"])
                measured_total += int(was_measured)
                if hit is not None:
                    offenders.append(hit)
        for shape in shapes:
            if not _has_text(shape):
                continue
            eligible_total += 1
            measured_total += _eval_slide_text_occlusion_l1(
                slide, shape, visuals, boundary_plates, slide_width,
                cfg, offenders, unverified_candidates)
    _append_contact_occlusions(slides, offenders)
    evidence_cfg = {
        "min_coverage": min_coverage,
        "band_min_coverage": band_min_coverage,
        "band_min_width_share": band_min_width_share,
        "aggregate_edge_tolerance_pt": aggregate_edge_tolerance_pt,
        "table_ink_min_depth_pt": table_ink_min_depth_pt,
        "table_ink_min_width_share": table_ink_min_width_share,
    }
    return _finalize_visual_occlusion(
        offenders, unverified_candidates, measured_total, eligible_total,
        evidence_cfg, slice_offenders=False)


@checker("margin_at_least", category=CAT, default_level="should", default_weight=1.0)
def margin_at_least(state: dict, inches: float = 0.3) -> CheckResult:
    """Content should keep a minimum breathing margin from the slide edge."""
    sw, sh = state["deck"]["slide_size_in"]
    slide_area = state["deck"]["slide_area_in2"]
    offenders = []
    total = 0
    for slide in state["slides"]:
        for sp in _content_shapes(slide, slide_area):
            total += 1
            x, y, w, h = _bbox(sp)
            gaps = {"left": x, "top": y, "right": sw - (x + w), "bottom": sh - (y + h)}
            worst = min(gaps.values())
            if worst < inches - 1e-6:
                offenders.append({"slide": slide["slide_index"], "shape": sp["id"],
                                  "min_margin_in": round(worst, 3)})
    if not total:
        return ok("margin_at_least", "无内容对象")
    score = 1.0 - len(offenders) / total
    return partial("margin_at_least", score,
                   f"{len(offenders)}/{total} 个对象距页面边缘不足 {inches} 英寸",
                   {"offenders": offenders[:20]}, pass_at=1.0)


@checker("aligned_within", category=CAT, default_level="should", default_weight=1.0)
def aligned_within(state: dict, tolerance_pt: float = 4.0,
                   min_group: int = 3) -> CheckResult:
    """Shapes that nearly share an edge should share it exactly.

    Near-misses are what make a deck look sloppy; exact alignment or a clearly
    different position both read as deliberate.
    """
    tol_in = float(tolerance_pt) / 72.0
    slide_area = state["deck"]["slide_area_in2"]
    offenders = []
    considered = 0
    for slide in state["slides"]:
        shapes = _content_shapes(slide, slide_area)
        for edge, idx in (("left", 0), ("top", 1)):
            values = sorted((round(sp["bbox"][idx], 4), sp["id"]) for sp in shapes)
            for i in range(len(values) - 1):
                delta = abs(values[i + 1][0] - values[i][0])
                if 1e-6 < delta <= tol_in:
                    considered += 1
                    offenders.append({
                        "slide": slide["slide_index"], "edge": edge,
                        "shapes": [values[i][1], values[i + 1][1]],
                        "delta_pt": round(delta * 72.0, 2),
                    })
    if not offenders:
        return ok("aligned_within", f"未发现 {tolerance_pt}pt 以内的准对齐偏差")
    score = max(0.0, 1.0 - len(offenders) / 10.0)
    return partial("aligned_within", score,
                   f"{len(offenders)} 处准对齐偏差（相差在 {tolerance_pt}pt 内但未真正对齐）",
                   {"offenders": offenders[:20]})
