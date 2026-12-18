"""How visible each plate's boundary is in the render.

`text_within_card` reports that text crossed the edge of the card it was
composed on.  That is only something a reader can see if the edge itself is
visible, and the authored fill does not say whether it is: decks routinely
seat content over subtle glows and over gradients whose stops the extractor
cannot resolve at all, and those paint no boundary anywhere near the text.

The measurement is deliberately taken away from the text rather than where it
crosses.  Sampling at the crossing means sampling the glyphs themselves, whose
contrast against the plate is large and says nothing about the plate's own
edge.
"""
from __future__ import annotations

from statistics import median

#: Samples taken along each edge, and the fraction of the edge skipped at both
#: ends so that a rounded corner is never what gets measured.
_SAMPLES = 24
_CORNER_INSET = 0.12

#: How far either side of the boundary the profile reaches.  Wide enough to
#: clear the renderer's antialiasing of the edge, narrow enough that the
#: profile stays on the plate rather than on whatever is sitting on it.
_PROFILE_IN = 0.035

#: Kinds whose bbox is not the painted region, so the "edge" is not there.
_UNBOUNDED = ("group", "connector", "chart", "table")


def _is_plate(shape: dict, slide_w: float, slide_h: float) -> bool:
    """Whether this shape could be the surface some text was composed on."""
    if str(shape.get("type") or "") in _UNBOUNDED:
        return False
    if (shape.get("text") or "").strip() or shape.get("geometry") == "custom":
        return False
    fill = shape.get("fill") or {}
    if not (fill.get("hex") or fill.get("type") or shape.get("type") == "picture"):
        return False
    _x, _y, width, height = shape.get("bbox") or (0.0, 0.0, 0.0, 0.0)
    if min(width, height) < 0.1:
        return False
    return not (width >= slide_w - 0.01 and height >= slide_h - 0.01)


def _edge_visibility(pixels, size, box, edge: str,
                     slide_w: float, slide_h: float) -> int | None:
    """Median colour swing across one edge, or None if it cannot be sampled.

    The swing is the widest channel gap anywhere in a short profile straddling
    the boundary, so a plate whose fill matches the page but which is drawn
    with a stroke still reads as visible.  The median over many samples keeps
    one icon or caption straddling the edge from speaking for the whole side.
    """
    width, height = size
    x, y, box_w, box_h = box
    horizontal = edge in ("left", "right")
    at = (x if edge == "left" else x + box_w) if horizontal else \
         (y if edge == "top" else y + box_h)
    low, high = (y, y + box_h) if horizontal else (x, x + box_w)

    start = low + _CORNER_INSET * (high - low)
    stop = high - _CORNER_INSET * (high - low)
    if stop <= start:
        return None
    px_per_in = width / slide_w if horizontal else height / slide_h
    depth = max(1, int(round(_PROFILE_IN * px_per_in)))

    swings = []
    for step in range(_SAMPLES):
        along = start + (stop - start) * step / (_SAMPLES - 1)
        profile = []
        for offset in range(-depth, depth + 1):
            if horizontal:
                col = int(at / slide_w * width) + offset
                row = int(along / slide_h * height)
            else:
                col = int(along / slide_w * width)
                row = int(at / slide_h * height) + offset
            if 0 <= col < width and 0 <= row < height:
                profile.append(pixels[row * width + col])
        if len(profile) < 3:
            continue
        lows = [min(p[band] for p in profile) for band in range(3)]
        highs = [max(p[band] for p in profile) for band in range(3)]
        swings.append(max(highs[band] - lows[band] for band in range(3)))
    if not swings:
        return None
    return int(median(swings))


def measure_plate_edges(state: dict) -> dict:
    """Publish `plate_edges` on every shape that could be a card.

    Written as a plain per-side number in 0..255 so a checker can ask the one
    question it needs - is the side this text crossed visible - without
    reopening the render.
    """
    from PIL import Image

    slide_w, slide_h = (float(v) for v in state["deck"]["slide_size_in"])
    summary = {"plates": 0, "measured": 0, "unmeasured": 0}

    for slide in state["slides"]:
        plates = [sp for sp in slide.get("shapes") or []
                  if _is_plate(sp, slide_w, slide_h)]
        summary["plates"] += len(plates)
        png = (slide.get("render") or {}).get("png")
        if not plates or not png:
            summary["unmeasured"] += len(plates)
            continue
        try:
            with Image.open(png) as handle:
                image = handle.convert("RGB")
                size = image.size
                pixels = list(image.getdata())
        except (
            OSError,
            ValueError,
            TypeError,
            LookupError,
            AttributeError,
            RuntimeError,
            EOFError,
            SyntaxError,
            Image.DecompressionBombError,
        ):
            summary["unmeasured"] += len(plates)
            continue
        for plate in plates:
            sides = {}
            for edge in ("top", "right", "bottom", "left"):
                value = _edge_visibility(pixels, size, plate["bbox"], edge,
                                         slide_w, slide_h)
                if value is not None:
                    sides[edge] = value
            if sides:
                plate["plate_edges"] = sides
                summary["measured"] += 1
            else:
                summary["unmeasured"] += 1
    return summary
