"""Conservative row-boundary recovery for tables drawn from text and rules."""
from __future__ import annotations

from core.bbox import bbox_of


def _connector_rule(shape, x, y, w, h):
    line = shape.get("line") or {}
    width = float(line.get("width_pt") or 0) / 72
    alpha = float(line.get("alpha", 1) or 0)
    if h > .001 or not line.get("hex") or alpha < .8 or not 0 < width <= 2 / 72:
        return None
    return x, y - width / 2, w, width


def _rect_rule(shape, x, y, w, h):
    fill = shape.get("fill") or {}
    if h <= 0 or not str(fill.get("type", "")).startswith("SOLID"):
        return None
    if not fill.get("hex") or float(fill.get("alpha", 1) or 0) < .8:
        return None
    return x, y, w, h


def _rule(shape):
    if shape.get("text") or shape.get("group_id"):
        return None
    if abs(float(shape.get("rotation") or 0)) > .1:
        return None
    x, y, w, h = bbox_of(shape)
    if w < 1.0 or h < 0 or h > 2 / 72 or w < 20 * h:
        return None
    kind, geom = shape.get("type"), shape.get("geometry")
    if kind == "connector" and geom == "preset:line":
        return _connector_rule(shape, x, y, w, h)
    if kind == "shape" and geom == "preset:rect":
        return _rect_rule(shape, x, y, w, h)
    return None


def _group_rules(shapes):
    groups = []
    for shape in shapes:
        box = _rule(shape)
        if box is None:
            continue
        match = next(
            (g for g in groups if abs(g[0][1][0] - box[0]) <= 2 / 72
             and abs(g[0][1][2] - box[2]) <= 2 / 72),
            None,
        )
        if match is None:
            groups.append([(shape, box)])
        else:
            match.append((shape, box))
    return groups


def _table_text_shapes(shapes):
    out = []
    for shape in shapes:
        if not str(shape.get("text") or "").strip() or shape.get("group_id"):
            continue
        if shape.get("type") not in ("shape", "textbox"):
            continue
        if abs(float(shape.get("rotation") or 0)) <= .1 and not (shape.get("fill") or {}).get("hex"):
            out.append(shape)
    return out


def _group_rows(group, texts):
    group.sort(key=lambda item: item[1][1])
    if len(group) < 2:
        return None
    gaps = [b[1][1] - a[1][1] for a, b in zip(group, group[1:])]
    if min(gaps) < .2:
        return None
    # Row ownership is authored position, not overflowing rendered ink.
    rows = []
    for i, (rule, (x, y, w, h)) in enumerate(group):
        top = group[i - 1][1][1] if i else y - gaps[0]
        row = []
        for text in texts:
            tx, ty, tw, _th = bbox_of(text)
            if x - 2 / 72 <= tx and tx + tw <= x + w + 2 / 72 and top + h < ty < y:
                row.append(text)
        rows.append((rule, (x, y, w, h), row))
    return rows


def _recurring_anchors(rows):
    candidates = []
    for _, _, row in rows:
        for text in row:
            tx = bbox_of(text)[0]
            if not any(abs(tx - a) <= 2 / 72 for a in candidates):
                candidates.append(tx)
    anchors = [
        a for a in candidates
        if sum(any(abs(bbox_of(t)[0] - a) <= 2 / 72 for t in row) for _, _, row in rows) >= 2
    ]
    if len(anchors) < 2 or max(anchors) - min(anchors) < .5:
        return None
    return anchors


def _row_cells(rule, box, row, anchors):
    out = []
    for text in row:
        if not any(abs(bbox_of(text)[0] - a) <= 2 / 72 for a in anchors):
            continue
        tm = text.get("text_metrics") or {}
        if tm.get("horizontal_measurement") != "raster_ink":
            continue
        parts = tm.get("measured_ink_parts_in") or []
        pixel = float(tm.get("measured_ink_pixel_in") or 0)
        if parts and 0 < pixel <= 1 / 72:
            out.append((text, rule, box, parts, pixel))
    return out


def drawn_table_cells(slide):
    """Return cells with a bottom rule, only with two repeated text columns.

    Two matching horizontal rules and two recurring columns establish rows.
    A page rule, isolated underline, chart grid, or single-column list alone
    does not establish a table. Only actual raster text ink is measurable.
    """
    shapes = slide.get("shapes") or []
    groups = _group_rules(shapes)
    texts = _table_text_shapes(shapes)
    cells = []
    for group in groups:
        rows = _group_rows(group, texts)
        if rows is None:
            continue
        anchors = _recurring_anchors(rows)
        if anchors is None:
            continue
        for rule, box, row in rows:
            cells.extend(_row_cells(rule, box, row, anchors))
    return cells


def _text_run_colors(text, parse_hex):
    colors = [
        parse_hex(run.get("color"))
        for para in text.get("paragraphs") or []
        for run in para.get("runs") or []
        if run.get("color")
    ]
    return [c for c in colors if c is not None]


def _crop_has_contact(crop, colors, rule_color, background, np):
    dr = np.linalg.norm(crop - np.array(rule_color), axis=2)
    db = np.linalg.norm(crop - np.array(background), axis=2)
    for color in colors:
        dt = np.linalg.norm(crop - np.array(color), axis=2)
        if np.count_nonzero((dt < 65) & (dt + 20 < dr) & (dt + 20 < db)) >= 2:
            return True
    return False


def _painted_contact(slide, text, rule, box, parts, pixel):
    """Reject ink boxes polluted by the rule or an adjacent row background."""
    import numpy as np

    from core.colorutil import parse_hex
    from core.extract.textlayer import _page_pixels

    colors = _text_run_colors(text, parse_hex)
    rule_color = parse_hex(
        (rule.get("fill") or {}).get("hex") or (rule.get("line") or {}).get("hex")
    )
    background = parse_hex((text.get("text_metrics") or {}).get("measured_text_background"))
    png = (slide.get("render") or {}).get("png")
    if not colors or rule_color is None or background is None or not png:
        return False
    try:
        pixels = _page_pixels(png)
    except (OSError, ValueError):
        return False
    _x, y, _w, h = box
    # The rule may overwrite the touching glyph; sample immediately above it
    # as well as inside its stroke. Allow at most one raster pixel of air.
    top = max(0, int(y / pixel) - 1)
    bottom = min(pixels.shape[0], int((y + h) / pixel) + 1)
    if bottom <= top:
        return False
    for ix, _iy, iw, _ih in parts:
        left = max(0, int(ix / pixel))
        right = min(pixels.shape[1], int((ix + iw) / pixel) + 1)
        if right <= left:
            continue
        crop = pixels[top:bottom, left:right].astype(float)
        if _crop_has_contact(crop, colors, rule_color, background, np):
            return True
    return False


def _is_solid_fill(fill):
    return (
        str(fill.get("type", "")).startswith("SOLID")
        and bool(fill.get("hex"))
        and float(fill.get("alpha", 1) or 0) >= .8
    )


def _is_plate_framed(shapes, text, y, h, pixel):
    tx, ty, tw, _th = bbox_of(text)
    text_z = int(text.get("z") or 0)
    for plate in shapes:
        if int(plate.get("z") or 0) >= text_z or plate.get("type") != "shape" or plate.get("text"):
            continue
        if plate.get("geometry") not in ("preset:rect", "preset:roundRect"):
            continue
        if not _is_solid_fill(plate.get("fill") or {}):
            continue
        px, py, pw, ph = bbox_of(plate)
        if (px <= tx and tx + tw <= px + pw and py <= ty < py + ph
                and abs(py + ph - (y + h / 2)) <= max(pixel, h)):
            return True
    return False


def _rule_ink_contacts(parts, box, pixel):
    x, y, w, h = box
    return [
        p for p in parts
        if len(p) == 4 and p[1] < y + h and p[1] + p[3] >= y - pixel
        and p[0] >= x - pixel and p[0] + p[2] <= x + w + pixel
    ]


def _is_covered_by_later_fill(shapes, text, rule, y, contacts, pixel):
    text_z = int(text.get("z") or 0)
    for other in shapes:
        if other is rule or int(other.get("z") or 0) <= text_z:
            continue
        if not _is_solid_fill(other.get("fill") or {}):
            continue
        ox, oy, ow, oh = bbox_of(other)
        if oh <= 2 / 72 or not oy - pixel <= y <= oy + oh + pixel:
            continue
        if any(min(ix + iw, ox + ow) - max(ix, ox) >= .5 * iw for ix, _iy, iw, _ih in contacts):
            return True
    return False


def drawn_table_overflows(slide, min_severity=.25):
    cells = drawn_table_cells(slide)
    shapes = slide.get("shapes") or []
    offenders = []
    seen = set()
    for text, rule, (x, y, w, h), parts, pixel in cells:
        # Rules painted before the text may be decorative graph paper or
        # chart grids. This path only measures later row boundaries.
        if int(rule.get("z") or 0) <= int(text.get("z") or 0):
            continue
        # A divider coincident with a filled cell/card's outer edge already
        # has a measurable surface for text_within_card/card_padding.
        if _is_plate_framed(shapes, text, y, h, pixel):
            continue
        contacts = _rule_ink_contacts(parts, (x, y, w, h), pixel)
        if not contacts or text['id'] in seen:
            continue
        if _is_covered_by_later_fill(shapes, text, rule, y, contacts, pixel):
            continue
        if not _painted_contact(slide, text, rule, (x, y, w, h), contacts, pixel):
            continue
        seen.add(text['id'])
        depth = max(p[1] + p[3] - y for p in contacts)
        line_height = max(p[3] for p in contacts)
        pos_depth = max(0, depth)
        offenders.append({
            "slide": slide["slide_index"],
            "shape": text["id"],
            "boundary": rule["id"],
            "kind": "drawn_table",
            "source": "raster_ink",
            "text": str(text.get("text") or "")[:160],
            "reason": "自绘表格文字接触或穿过行分隔线",
            "boundary_bbox_in": [round(v, 4) for v in (x, y, w, h)],
            "ink_parts_in": contacts,
            "text_bboxes": contacts,
            "overflow_in": round(pos_depth, 4),
            "overflow_pt": round(pos_depth * 72, 2),
            "severity_score": round(max(min_severity, min(1, pos_depth / line_height)), 4),
        })
    return len(cells), offenders
