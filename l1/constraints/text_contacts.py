"""Raster-confirmed interior strokes across individual text lines."""
import math
import re

from core.bbox import bbox_of
from core.colorutil import parse_hex
from .drawn_tables import _painted_contact, drawn_table_overflows
from .occlusion import opaque_hex

_CURRENCY_RE = re.compile(r'\s*[$€£¥￥]\s*\d[\d,.]*\s*')


def _connector_stroke(shape, x, y, w, h):
    line = shape.get("line") or {}
    thickness = float(line.get("width_pt") or 0) / 72
    if h > .001 or not line.get("hex") or float(line.get("alpha", 1) or 0) < .85:
        return None
    if not 0 < thickness <= 4 / 72:
        return None
    return x, y - thickness / 2, w, thickness


def _stroke(shape, min_width=.3):
    if shape.get("text") or shape.get("group_id"):
        return None
    if abs(float(shape.get("rotation") or 0)) > .1:
        return None
    x, y, w, h = bbox_of(shape)
    if w < min_width or h < 0:
        return None
    kind, geom = shape.get("type"), shape.get("geometry")
    if kind == "connector" and geom == "preset:line":
        return _connector_stroke(shape, x, y, w, h)
    if (kind == "shape" and geom == "preset:rect"
            and opaque_hex(shape.get("fill") or {}) is not None
            and 0 < h <= 6 / 72 and w >= 4 * h):
        return x, y, w, h
    return None


def _stroke_cuts_glyph_edge(box, part, lines, pixel):
    _x, y, _w, h = box
    _ix, iy, _iw, ih = part
    flush = 1.5 * pixel
    top_cut = abs((y + h) - iy) <= flush
    bottom_cut = abs(y - (iy + ih)) <= flush
    if not (top_cut or bottom_cut):
        return False
    for lb in lines:
        if not lb or len(lb) != 4:
            continue
        _lx, ly, _lw, lh = lb
        if not (ly <= iy + ih / 2 <= ly + lh):
            continue
        # The glyph band of the line: its box minus a quarter of leading/descent.
        g_top, g_bottom = ly + .15 * lh, ly + lh - .25 * lh
        if top_cut and g_top < y + h / 2 and ih < .9 * (g_bottom - g_top):
            return True
        if bottom_cut and g_bottom > y + h / 2 and ih < .9 * (g_bottom - g_top):
            return True
    return False


def _stroke_colour(stroke):
    if stroke.get("type") == "connector":
        return parse_hex((stroke.get("line") or {}).get("hex"))
    return parse_hex((stroke.get("fill") or {}).get("hex"))


#: A same-coloured stroke this short can still sink a short label.
_UNVERIFIED_STROKE_MIN_IN = .15
#: Largest colour distance (0..441) at which a stroke is "the text's colour":
#: glyphs and stroke merge into one blob and the raster measurement abstains.
_SAME_COLOUR_MAX = 24.0


def _text_run_colours(text):
    colours = [
        parse_hex(r.get('color'))
        for p in text.get('paragraphs') or []
        for r in p.get('runs') or []
        if r.get('color')
    ]
    return [c for c in colours if c is not None]


def _unverified_text_info(text, excluded_shapes):
    if text.get('id') in excluded_shapes or not str(text.get('text') or '').strip():
        return None
    if text.get('group_id') or abs(float(text.get('rotation') or 0)) > .1:
        return None
    tm = text.get('text_metrics') or {}
    if tm.get('horizontal_measurement') != 'unverified':
        return None
    if _CURRENCY_RE.fullmatch(str(text.get('text') or '')):
        return None
    lines = [
        line.get('bbox_in') for line in tm.get('measured_lines') or []
        if isinstance(line.get('bbox_in'), (list, tuple)) and len(line['bbox_in']) == 4
    ]
    colours = _text_run_colours(text)
    if not lines or not colours:
        return None
    return lines, colours


def _same_colour_hits(stroke, box, text_z, lines, colours):
    if int(stroke.get('z') or 0) <= text_z:
        return []
    sc = _stroke_colour(stroke)
    if sc is None or min(math.dist(sc, c) for c in colours) > _SAME_COLOUR_MAX:
        return []
    x, y, w, h = box
    hits = []
    for lx, ly, lw, lh in lines:
        g_top, g_bottom = ly + .25 * lh, ly + .75 * lh
        width = max(0., min(x + w, lx + lw) - max(x, lx))
        if lw > 0 and g_top <= y + h / 2 <= g_bottom and width >= .5 * lw:
            hits.append([lx, ly, lw, lh])
    return hits


def unverified_stroke_contacts(slide, excluded_shapes=()):
    shapes = slide.get("shapes") or []
    strokes = []
    for shape in shapes:
        box = _stroke(shape, _UNVERIFIED_STROKE_MIN_IN)
        if box is not None:
            strokes.append((shape, box))
    out = []
    for text in shapes:
        info = _unverified_text_info(text, excluded_shapes)
        if info is None:
            continue
        lines, colours = info
        text_z = int(text.get('z') or 0)
        for stroke, box in strokes:
            hits = _same_colour_hits(stroke, box, text_z, lines, colours)
            if not hits:
                continue
            out.append({
                'slide': slide['slide_index'],
                'shape': text['id'],
                'text': str(text.get('text') or '')[:160],
                'occluder': stroke['id'],
                'occluders': [stroke['id']],
                'occluder_type': stroke['type'],
                'reason_code': 'same_colour_stroke_crossing',
                'reason': '同色线条穿过文字，字形与线条粘连无法辨认',
                'coverage': 1.0,
                'text_bboxes': hits,
                'stroke_bbox_in': list(box),
                'source': 'pdf_line_box',
            })
            break
    return out


def _single_line_ink_parts(tm):
    lines = [line.get('bbox_in') for line in tm.get('measured_lines') or []]
    parts = []
    for part in tm.get('measured_ink_parts_in') or []:
        if len(part) != 4:
            continue
        crossed_lines = sum(
            1 for b in lines if b and part[1] <= b[1] + b[3] / 2 <= part[1] + part[3]
        )
        if crossed_lines <= 1:
            parts.append(part)
    return lines, parts


def _is_currency_strikethrough(text, x, w):
    if not _CURRENCY_RE.fullmatch(str(text.get('text') or '')):
        return False
    tx, _ty, tw, _th = bbox_of(text)
    return x >= tx - .1 and x + w <= tx + tw + .1


def _is_stroke_plate_framed(shapes, text, y, h, pixel):
    tx, ty, tw, _th = bbox_of(text)
    text_z = int(text.get('z') or 0)
    for plate in shapes:
        if plate.get('type') != 'shape' or plate.get('text'):
            continue
        if plate.get('geometry') not in ('preset:rect', 'preset:roundRect'):
            continue
        if int(plate.get('z') or 0) >= text_z or opaque_hex(plate.get('fill') or {}) is None:
            continue
        px, py, pw, ph = bbox_of(plate)
        if (px <= tx and tx + tw <= px + pw and py <= ty < py + ph
                and abs(py + ph - (y + h / 2)) <= max(pixel, h)):
            return True
    return False


def _stroke_part_contacts(box, parts, lines, pixel):
    x, y, w, h = box
    contacts = []
    for part in parts:
        if not isinstance(part, (list, tuple)) or len(part) != 4:
            continue
        ix, iy, iw, ih = part
        if iw <= 0:
            continue
        margin = max(pixel, .25 * ih)
        width = max(0, min(x + w, ix + iw) - max(x, ix))
        if width < .5 * iw:
            continue
        # A strike through the glyph body, not a nearby underline or descender graze.
        if (y > iy + margin and y + h < iy + ih - margin) or _stroke_cuts_glyph_edge(
            box, part, lines, pixel
        ):
            contacts.append(part)
    return contacts


def _first_stroke_contact(slide, text, strokes, shapes):
    tm = text.get('text_metrics') or {}
    pixel = float(tm.get('measured_ink_pixel_in') or 0)
    if tm.get('horizontal_measurement') != 'raster_ink' or not 0 < pixel <= 1 / 72:
        return None
    lines, parts = _single_line_ink_parts(tm)
    text_z = int(text.get('z') or 0)
    for stroke, box in strokes:
        x, y, w, h = box
        if int(stroke.get('z') or 0) <= text_z or _is_currency_strikethrough(text, x, w):
            continue
        if _is_stroke_plate_framed(shapes, text, y, h, pixel):
            continue
        contacts = _stroke_part_contacts(box, parts, lines, pixel)
        if contacts and _painted_contact(slide, text, stroke, box, contacts, pixel):
            return stroke, box, contacts
    return None


def text_stroke_contacts(slide, excluded_shapes=()):
    shapes = slide.get("shapes") or []
    strokes = []
    for shape in shapes:
        box = _stroke(shape)
        if box is not None:
            strokes.append((shape, box))
    if not strokes:
        return []
    table_owned = {o['shape'] for o in drawn_table_overflows(slide)[1]}
    excluded = set(excluded_shapes) | table_owned
    out = []
    for text in shapes:
        if text.get('id') in excluded or not str(text.get('text') or '').strip():
            continue
        if text.get('group_id') or abs(float(text.get('rotation') or 0)) > .1:
            continue
        hit = _first_stroke_contact(slide, text, strokes, shapes)
        if hit is None:
            continue
        stroke, box, contacts = hit
        h = box[3]
        out.append({
            'slide': slide['slide_index'],
            'shape': text['id'],
            'text': str(text.get('text') or '')[:160],
            'occluder': stroke['id'],
            'occluders': [stroke['id']],
            'occluder_type': stroke['type'],
            'reason_code': 'glyph_stroke_crossing',
            'reason': '线条或短色条穿过实际文字笔画',
            'coverage': round(max(min(1, h / p[3]) for p in contacts), 4),
            'text_bboxes': contacts,
            'stroke_bbox_in': list(box),
            'source': 'raster_ink',
        })
    return out


def _marker_pixels(slide, text, marker, pixel):
    """Confirm painted marker and adjacent text in the same raster line."""
    import numpy as np

    from core.extract.textlayer import _page_pixels

    color = parse_hex((marker.get('fill') or {}).get('hex'))
    bg = parse_hex((text.get('text_metrics') or {}).get('measured_text_background'))
    colors = _text_run_colours(text)
    if color is None or bg is None or not colors:
        return False
    try:
        pixels = _page_pixels(slide['render']['png'])
    except (KeyError, OSError, ValueError):
        return False
    x, y, w, h = bbox_of(marker)

    def crop(left, top, right, bottom):
        return pixels[
            max(0, int(top / pixel)):max(0, int(bottom / pixel)),
            max(0, int(left / pixel)):max(0, int(right / pixel)),
        ].astype(float)

    core = crop(x + .25 * w, y + .25 * h, x + .75 * w, y + .75 * h)
    adjacent = crop(x + w, y - pixel, x + w + 2 * h, y + h + 2 * pixel)
    if not core.size or not adjacent.size:
        return False
    dc = np.linalg.norm(core - np.array(color), axis=2)
    db = np.linalg.norm(core - np.array(bg), axis=2)
    if np.count_nonzero((dc < 55) & (dc + 20 < db)) < 2:
        return False
    bgdist = np.linalg.norm(adjacent - np.array(bg), axis=2)
    return any(
        np.count_nonzero((np.linalg.norm(adjacent - np.array(c), axis=2) < 65) & (bgdist > 40)) >= 2
        for c in colors
    )


def _bullet_markers(shapes):
    markers = []
    for shape in shapes:
        if shape.get('type') != 'shape' or shape.get('geometry') != 'preset:ellipse':
            continue
        if shape.get('text') or shape.get('group_id'):
            continue
        if abs(float(shape.get('rotation') or 0)) > .1 or opaque_hex(shape.get('fill') or {}) is None:
            continue
        _x, _y, w, h = bbox_of(shape)
        if .04 <= w <= .15 and .04 <= h <= .15 and .8 <= w / h <= 1.25:
            markers.append(shape)
    return markers


def _line_marker_hit(slide, text, line, markers, pixel):
    box = line.get('bbox_in')
    value = str(line.get('text') or '').lstrip()
    if not box or not value or value[0] in '•●○▪◦-–—':
        return None
    lx, ly, lw, lh = box
    text_z = int(text.get('z') or 0)
    for marker in markers:
        if int(marker.get('z') or 0) <= text_z:
            continue
        x, y, w, h = bbox_of(marker)
        if not (x + .15 * w <= lx <= x + .55 * w and ly + .2 * lh <= y + h / 2 <= ly + .8 * lh):
            continue
        if h <= .75 * lh and lw >= 4 * w and _marker_pixels(slide, text, marker, pixel):
            return marker, box
    return None


def _shape_marker_contacts(slide, text, markers, excluded_shapes):
    if text.get('id') in excluded_shapes or not text.get('text'):
        return None
    if text.get('group_id') or abs(float(text.get('rotation') or 0)) > .1:
        return None
    tm = text.get('text_metrics') or {}
    pixel = float(tm.get('measured_ink_pixel_in') or 0)
    if tm.get('horizontal_measurement') != 'raster_ink' or not 0 < pixel <= 1 / 72:
        return None
    contacts = []
    for line in tm.get('measured_lines') or []:
        hit = _line_marker_hit(slide, text, line, markers, pixel)
        if hit is not None:
            contacts.append(hit)
    if len(contacts) < 2:
        return None
    # A repeated bullet column, not unrelated annotation dots.
    xs = [bbox_of(m)[0] for m, _ in contacts]
    if max(xs) - min(xs) > 1 / 72 or len({m['id'] for m, _ in contacts}) < 2:
        return None
    return contacts


def text_marker_contacts(slide, excluded_shapes=()):
    """Repeated external bullet circles must not occupy the line's first glyph.

    Require literal PDF line attribution and raster evidence. A single dot,
    an authored bullet character, or a marker placed before the line stays out.
    """
    shapes = slide.get('shapes') or []
    markers = _bullet_markers(shapes)
    if len(markers) < 2:
        return []
    out = []
    for text in shapes:
        contacts = _shape_marker_contacts(slide, text, markers, excluded_shapes)
        if contacts is None:
            continue
        out.append({
            'slide': slide['slide_index'],
            'shape': text['id'],
            'text': str(text['text'])[:160],
            'occluder': contacts[0][0]['id'],
            'occluders': [m['id'] for m, _ in contacts],
            'occluder_type': 'shape',
            'reason_code': 'list_marker_glyph_overlap',
            'reason': '独立列表圆点压住多行首字笔画',
            'coverage': round(max(bbox_of(m)[2] / b[2] for m, b in contacts), 4),
            'text_bboxes': [b for _, b in contacts],
            'source': 'raster_and_pdf_lines',
        })
    return out
