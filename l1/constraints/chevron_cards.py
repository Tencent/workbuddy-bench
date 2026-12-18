"""Match repeated notched cards to their filled paths in the render PDF."""
from __future__ import annotations

from itertools import pairwise

from core.bbox import bbox_of
from core.colorutil import parse_hex
from .occlusion import opaque_hex

# PDF coordinates are in points. Allow for renderer rounding when joining
# segments and matching a rendered outline to the authored frame.
_PATH_TOL_PT = 0.75


def _closed_line_vertices(drawing):
    items = drawing["items"]
    if len(items) not in (4, 5, 6) or any(item[0] != "l" for item in items):
        return None
    if any(a[2] != b[1] for a, b in pairwise(items)):
        return None
    vertices = [items[0][1], *(item[2] for item in items)]
    # A PDF fill implicitly closes the path even without a closing segment.
    if vertices[0] == vertices[-1]:
        vertices.pop()
    if len(vertices) not in (5, 6) or len({tuple(p) for p in vertices}) != len(vertices):
        return None
    return vertices


def _undirected_edges(points):
    return {
        frozenset((tuple(a), tuple(b)))
        for a, b in pairwise([*points, points[0]])
    }


def _split_horizontal_edges(vertices, x0, y0, y1):
    top = sorted((p for p in vertices if abs(p.y - y0) <= _PATH_TOL_PT), key=lambda p: p.x)
    bottom = sorted((p for p in vertices if abs(p.y - y1) <= _PATH_TOL_PT), key=lambda p: p.x)
    if len(top) != 2 or len(bottom) != 2:
        return None
    if abs(top[0].x - x0) > _PATH_TOL_PT or abs(bottom[0].x - x0) > _PATH_TOL_PT:
        return None
    if abs(top[1].x - bottom[1].x) > _PATH_TOL_PT:
        return None
    middle = sorted((p for p in vertices if p not in top and p not in bottom), key=lambda p: p.x)
    return top, bottom, middle


def _valid_notch_geometry(notch, middle, top, x0, y0, x1, y1):
    mid_y = (y0 + y1) / 2
    if not (x0 + 2 < notch.x < x0 + 0.25 * (x1 - x0)):
        return False
    if not all(abs(p.y - mid_y) <= _PATH_TOL_PT for p in middle):
        return False
    right_tip = middle[-1] if len(middle) == 2 else top[1]
    return abs(right_tip.x - x1) <= _PATH_TOL_PT


def _left_notch(drawing):
    """Return the inward vertex of a simple left-notched arrow or end cap."""
    vertices = _closed_line_vertices(drawing)
    if vertices is None:
        return None
    x0, y0, x1, y1 = drawing["rect"]
    edges = _split_horizontal_edges(vertices, x0, y0, y1)
    if edges is None:
        return None
    top, bottom, middle = edges
    notch = middle[0]
    if not _valid_notch_geometry(notch, middle, top, x0, y0, x1, y1):
        return None
    # Reject crossed paths and compound decorations with the same bounds.
    outline = [*top, *middle[1:], *reversed(bottom), notch]
    if _undirected_edges(vertices) != _undirected_edges(outline):
        return None
    return notch


def _notched_paths(page):
    paths = []
    for drawing in page.get_drawings():
        fill = drawing.get("fill")
        if not fill or len(fill) != 3 or drawing.get("fill_opacity") != 1:
            continue
        notch = _left_notch(drawing)
        if notch is not None:
            paths.append((drawing["rect"], notch, tuple(round(c * 255) for c in fill)))
    return paths


def _adjacent_same_row(card, other) -> bool:
    if other is card or other[3] != card[3]:
        return False
    if abs(other[1].y0 - card[1].y0) > _PATH_TOL_PT:
        return False
    if abs(other[1].y1 - card[1].y1) > _PATH_TOL_PT:
        return False
    return min(abs(other[1].x0 - card[1].x1), abs(card[1].x0 - other[1].x1)) <= 2


def _page_cards(page, shapes):
    paths = _notched_paths(page)
    cards = []
    for shape, fill in shapes:
        x, y, w, h = (72 * v for v in bbox_of(shape))
        target = (x, y, x + w, y + h)
        matches = [
            (rect, notch) for rect, notch, rgb in paths
            if rgb == fill and all(abs(a - b) <= _PATH_TOL_PT for a, b in zip(rect, target))
        ]
        if len(matches) == 1:
            rect, notch = matches[0]
            cards.append((shape, rect, notch, fill))

    # A solitary freeform can be decoration. Only opt in adjacent, equally
    # tall notched fills in the same row, and only for text painted on them.
    return [card for card in cards if any(_adjacent_same_row(card, other) for other in cards)]


def rendered_chevron_cards(state):
    """Index candidate cards by slide using the same PDF as the text layer."""
    pdf = (state.get("render") or {}).get("pdf")
    if not pdf:
        return {}
    pages = {}
    for slide in state["slides"]:
        shapes = []
        for shape in slide["shapes"]:
            if (shape.get("geometry") == "custom" and not shape.get("text")
                    and not shape.get("rotation")):
                fill = opaque_hex(shape.get("fill") or {})
                if fill:
                    shapes.append((shape, fill))
        if len(shapes) >= 2:
            pages[slide["slide_index"]] = shapes
    if not pages:
        return {}
    try:
        import pymupdf

        with pymupdf.open(pdf) as doc:
            return {index: _page_cards(doc[index], shapes)
                    for index, shapes in pages.items() if 0 <= index < len(doc)}
    except (ImportError, OSError, RuntimeError, ValueError):
        # Cached state can outlive the render PDF. The existing rectangle
        # checks still run, but there is no trustworthy freeform boundary.
        return {}


def _sloped_left_edge(rect, notch, y: float) -> float:
    slope_t = (
        (y - rect.y0) / (notch.y - rect.y0) if y <= notch.y
        else (rect.y1 - y) / (rect.y1 - notch.y)
    )
    return rect.x0 + (notch.x - rect.x0) * slope_t


def _chevron_line_inputs(shape, ink_bbox):
    metrics = shape.get("text_metrics") or {}
    lines = metrics.get("measured_lines") or []
    if not metrics.get("measured") or len(lines) != 1 or ink_bbox is None:
        return None
    background = parse_hex(metrics.get("measured_text_background"))
    line = lines[0].get("bbox_in")
    if not background or not line or len(line) != 4:
        return None
    return background, line


def chevron_left_crossing(shape, ink_bbox, cards, tolerance_pt):
    """Return the matched card and PDF line penetration at the ink's height."""
    inputs = _chevron_line_inputs(shape, ink_bbox)
    if inputs is None:
        return None
    background, line = inputs

    frame_left = 72 * bbox_of(shape)[0]
    line_left, _, line_width, _ = (72 * v for v in line)
    ink_x, ink_y, ink_w, ink_h = (72 * v for v in ink_bbox)
    y = ink_y + ink_h / 2
    matches = []
    for card, rect, notch, fill in cards:
        if (card.get("z", 0) >= shape.get("z", 0) or background != fill
                or abs(frame_left - rect.x0) > tolerance_pt
                or not rect.y0 <= ink_y < ink_y + ink_h <= rect.y1):
            continue
        left = _sloped_left_edge(rect, notch, y)
        if (left < ink_x + ink_w / 2 < rect.x1
                and left < line_left + line_width / 2 < rect.x1):
            matches.append((card, min(left - line_left, left - frame_left)))
    return matches[0] if len(matches) == 1 else None
