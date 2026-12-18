"""Read back the renderer's own typesetting from its layout dump.

`textmetrics` estimates where text lands; this measures it. The difference
matters most at the wrap decision, which is binary and therefore cannot be
approximated: `textmetrics` documents a +/-10% width model, but a frame either
holds the text on one line or breaks it onto two, and being 0.6% too wide
turns a fitting label into a "clipped" one with twice the estimated height.
Downstream that surfaced as `content_loss` on frames whose text is fully
visible.

The renderer's layout pass exports `layout.json` carrying every rendered line
with its bounding box in render pixels alongside the PNGs from the same pass.

Attribution is positional, not textual. The previous pipeline read line boxes out
of a PDF, which had thrown shape identity away, so lines had to be re-attributed
by *spelling out* each frame's text in reading order - with spill windows,
sub/superscript normalisation, and band-merging heuristics to reassemble one
visual line from font-split runs. None of that survives here: the layout dump
reports frames, each with its own lines and its own place on the page, so a
frame's lines are simply the ones the renderer laid out for it.

Line boxes are published for attribution and vertical extent. They are not used
as horizontal ink: a line box includes glyph advance widths and side bearings, so
its right edge can sit beyond the last painted pixel. When a PNG is available,
horizontal extent is measured separately from raster pixels that match the text's
declared colours.
"""

from __future__ import annotations

import json
import re

try:
    from PIL.Image import DecompressionBombError as _PilBombError
except ImportError:
    _PilBombError = OSError  # type: ignore[assignment,misc]

_RASTER_ERRORS = (
    ImportError,
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    EOFError,
    SyntaxError,
    _PilBombError,
)

#: How close a rendered frame must sit to an authored shape to be called the same
#: object, in inches. The renderer derives a frame's placement from the same
#: authored geometry this compares against, so a genuine match is near-exact -
#: observed differences are the transform's integer rounding, about 0.3 render
#: pixels. This is deliberately far below the gap between two distinct shapes,
#: because a wrong attribution invents a defect on an innocent frame.
FRAME_MATCH_TOLERANCE_IN = 0.05


def _load_layout(layout_path: str) -> dict:
    with open(layout_path, encoding="utf-8") as fh:
        return json.load(fh)


def _frame_rect_in(frame: dict, ppi: float) -> tuple[float, float, float, float] | None:
    """Absolute position and size of a rendered frame, in inches."""
    origin = frame.get("origin")
    size = frame.get("size")
    if not origin or not size or ppi <= 0:
        return None
    return (float(origin[0]) / ppi, float(origin[1]) / ppi,
            float(size[0]) / ppi, float(size[1]) / ppi)


def _line_rect_in(frame: dict, line: dict, ppi: float) -> tuple[float, float, float, float]:
    """A line's absolute box in inches.

    Line boxes are reported relative to the frame's own layout space, so the
    frame origin is added back here rather than at every use site.
    """
    ox, oy = float(frame["origin"][0]), float(frame["origin"][1])
    x, y, w, h = (float(v) for v in line["bbox"])
    return ((ox + x) / ppi, (oy + y) / ppi, w / ppi, h / ppi)


def _is_rotated(frame: dict) -> bool:
    """Whether the frame's transform is anything other than an identity.

    A rotated frame's line boxes are stated in its own rotated space, so treating
    them as axis-aligned page coordinates would report boxes that are not where
    the glyphs are. Such frames are left unmeasured rather than mismeasured.
    """
    transform = frame.get("transform")
    if not transform or len(transform) != 4:
        return False
    a, b, c, d = (float(v) for v in transform)
    return abs(a - 1.0) > 1e-6 or abs(d - 1.0) > 1e-6 or abs(b) > 1e-6 or abs(c) > 1e-6


def _compact_ws(value: object) -> str:
    return "".join(str(value).split())


def _frame_matches_native_text(frame: dict, shape: dict) -> bool:
    if "native_text" not in frame:
        return True
    return (
        shape.get("name") == frame.get("name")
        and _compact_ws(shape.get("text", "")) == _compact_ws(frame["native_text"])
    )


def _match_frames(shapes: list[dict], frames: list[dict],
                  ppi: float, inset: set[int] | None = None) -> dict[int, dict]:
    """Map shape index -> rendered frame, by position and size.

    Positional matching rather than an identifier: the layout dump carries
    each frame's placement but no stable handle back to the shape in the package,
    and position plus size *is* an identity here because both sides derive from
    the same authored geometry. Every frame is matched to its nearest unclaimed
    shape, and only within `FRAME_MATCH_TOLERANCE_IN`; anything further apart is
    left unmatched so the frame goes unmeasured instead of borrowing a
    neighbour's box.
    """
    candidates = []
    for f_index, frame in enumerate(frames):
        rect = _frame_rect_in(frame, ppi)
        if rect is None or _is_rotated(frame):
            continue
        for s_index, shape in enumerate(shapes):
            if not _frame_matches_native_text(frame, shape):
                continue
            bbox = shape.get("bbox")
            if not bbox or len(bbox) != 4:
                continue
            distance = max(abs(float(bbox[i]) - rect[i]) for i in range(4))
            if distance <= FRAME_MATCH_TOLERANCE_IN:
                candidates.append((distance, f_index, s_index))

    candidates.sort()
    matched: dict[int, dict] = {}
    used_frames: set[int] = set()
    for _distance, f_index, s_index in candidates:
        if f_index in used_frames or s_index in matched:
            continue
        used_frames.add(f_index)
        matched[s_index] = frames[f_index]
    found = _match_inset_frames(shapes, frames, ppi, matched, used_frames)
    if inset is not None:
        inset.update(found)
    return matched


def _frame_text(frame: dict) -> str:
    return "".join("".join(str(line.get("text") or "") for line in frame.get("lines") or []).split())


def _inset_frame_matches_shape(
    frame: dict,
    rect: tuple[float, float, float, float],
    text: str,
    shape: dict,
    tol: float,
) -> bool:
    bbox = shape.get("bbox")
    if not bbox or len(bbox) != 4:
        return False
    if "native_text" in frame and shape.get("name") != frame.get("name"):
        return False
    if _compact_ws(shape.get("text") or "") != text:
        return False
    fx, fy, fw, fh = rect
    sx, sy, sw, sh = (float(v) for v in bbox)
    return (
        fx >= sx - tol
        and fy >= sy - tol
        and fx + fw <= sx + sw + tol
        and fy + fh <= sy + sh + tol
    )


def _match_inset_frames(shapes: list[dict], frames: list[dict], ppi: float,
                        matched: dict[int, dict], used_frames: set[int]) -> set[int]:
    tol = FRAME_MATCH_TOLERANCE_IN
    pairs: list[tuple[int, int]] = []
    for f_index, frame in enumerate(frames):
        if f_index in used_frames:
            continue
        rect = _frame_rect_in(frame, ppi)
        if rect is None or _is_rotated(frame):
            continue
        text = _frame_text(frame)
        if not text:
            continue
        for s_index, shape in enumerate(shapes):
            if s_index not in matched and _inset_frame_matches_shape(
                frame, rect, text, shape, tol
            ):
                pairs.append((f_index, s_index))
    per_frame: dict[int, int] = {}
    per_shape: dict[int, int] = {}
    for f_index, s_index in pairs:
        per_frame[f_index] = per_frame.get(f_index, 0) + 1
        per_shape[s_index] = per_shape.get(s_index, 0) + 1
    found: set[int] = set()
    for f_index, s_index in pairs:
        if per_frame[f_index] == 1 and per_shape[s_index] == 1:
            used_frames.add(f_index)
            matched[s_index] = frames[f_index]
            found.add(s_index)
    return found


def _is_painted_cover_shape(other: dict) -> bool:
    if other.get("type") == "picture" or bool((other.get("text") or "").strip()):
        return True
    fill = other.get("fill") or {}
    kind = str(fill.get("type") or "").lower()
    alpha = fill.get("alpha")
    has_fill = any(k in kind for k in ("solid", "gradient", "pattern"))
    return has_fill and (alpha is None or float(alpha) >= 0.35)


def _covered_by_later(shapes: list[dict], position: int, band: list[dict]) -> bool:
    shape = shapes[position]
    z = float(shape.get("z") or 0)
    left = min(line["left"] for line in band)
    top = min(line["top"] for line in band)
    right = max(line["right"] for line in band)
    bottom = max(line["bottom"] for line in band)
    area = max((right - left) * (bottom - top), 1e-9)
    for other in shapes:
        if other is shape or float(other.get("z") or 0) <= z:
            continue
        bbox = other.get("bbox")
        if not bbox or len(bbox) != 4 or not _is_painted_cover_shape(other):
            continue
        ox, oy, ow, oh = (float(v) for v in bbox)
        w = min(right, ox + ow) - max(left, ox)
        h = min(bottom, oy + oh) - max(top, oy)
        if w > 0 and h > 0 and w * h >= _COVER_SHARE * area:
            return True
    return False


#: Share of an inset frame's line boxes a later shape must cover for missing
#: ink to be read as painted over rather than as a misplaced frame.
_COVER_SHARE = 0.3


def _lines_of(frame: dict, ppi: float) -> list[dict]:
    """The frame's lines, boxed in inches, with the list marker kept apart.

    The marker is reported separately by the sidecar because a bullet is a box in
    the layout tree like any other and its glyph would otherwise land in the
    middle of the line's text, breaking any comparison against authored content.
    It still occupies space, so it stays in the geometry.
    """
    out = []
    for line in frame.get("lines") or []:
        x, y, w, h = _line_rect_in(frame, line, ppi)
        out.append({
            "text": line.get("text") or "",
            "list_marker": line.get("list_marker"),
            "left": x, "top": y, "right": x + w, "bottom": y + h,
            "width": w, "height": h,
        })
    return out


#: How many decoded pages to hold. Ink is measured frame by frame, and a page
#: carries dozens of frames, so decoding the PNG per frame meant decoding the same
#: two megapixels dozens of times. One page is enough to collapse that, because
#: frames are visited in page order; a few are held so a table's cells, which
#: interleave, do not evict each other.
_PAGE_CACHE_SIZE = 4
_page_cache: dict[str, object] = {}


def _page_pixels(png_path: str):
    """The page as an (h, w, 3) array, decoded once per page rather than per frame."""
    cached = _page_cache.get(png_path)
    if cached is not None:
        return cached
    import numpy as np
    from PIL import Image

    with Image.open(png_path) as source:
        pixels = np.asarray(source.convert("RGB"))
    if len(_page_cache) >= _PAGE_CACHE_SIZE:
        _page_cache.pop(next(iter(_page_cache)))
    _page_cache[png_path] = pixels
    return pixels


#: Below this the declared colour has been diluted enough by `a:alpha` that
#: matching pixels against it would be matching the wrong colour. It is the
#: same floor `geometry` uses to decide a fill is see-through.
INK_OPAQUE_MIN = 0.95


def _run_paints(shape: dict) -> tuple[list[tuple[int, int, int]], list[tuple]]:
    """Opaque run colours, and (colour, opacity) for translucent runs.

    A translucent run is not painted in its declared colour: `a:alpha` blends
    that colour with whatever lies behind, so the declared value names a colour
    that appears nowhere in the crop. Matching it either finds nothing or, when
    a neighbouring frame happens to use the undiluted colour, finds that
    neighbour's glyphs and reports them as these. Translucent runs are therefore
    returned separately and matched against their blend with the background.
    """
    opaque: list[tuple[int, int, int]] = []
    translucent: list[tuple] = []
    for para in shape.get("paragraphs") or []:
        for run in para.get("runs") or []:
            value = str(run.get("color") or "")
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                continue
            rgb = tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
            opacity = float(run.get("opacity", 1.0) or 1.0)
            if opacity >= INK_OPAQUE_MIN:
                if rgb not in opaque:
                    opaque.append(rgb)
            elif opacity >= 0.05:
                key = (rgb, round(opacity, 4))
                if key not in translucent:
                    translucent.append(key)
    return opaque, translucent


#: Two colours this close are the same colour as far as a reader is concerned,
#: so a crop whose background sits within this distance of the declared run
#: colour carries no boundary for this measurement to find.
INK_MIN_SEPARATION_SQ = 24 * 24

#: How much of its own line-box crop one connected component may cover before
#: it is read as something other than a glyph. A single large character can
#: cover a large share of a one-character line box, so this only excludes
#: objects on the scale of the whole band.
INK_MAX_COMPONENT_SHARE = 0.50


def _crop_background(crop, colours):
    """The crop's dominant colour, unless that colour is the text itself.

    Sampled rather than counted in full: the background of a line box is by
    definition the colour most of it is, and every fourth pixel establishes
    that just as well as all of them at a sixteenth of the cost.

    Candidates are considered most-frequent first, ties broken by which appeared
    earliest in scan order. That tie-break is not cosmetic: it is what the
    previous dict-based count did implicitly, and two colours tied for dominant
    can sit on opposite sides of the separation test.
    """
    import numpy as np

    sample = crop[::2, ::2].reshape(-1, 3).astype(np.uint32)
    packed = (sample[:, 0] << 16) | (sample[:, 1] << 8) | sample[:, 2]
    values, first_seen, counts = np.unique(packed, return_index=True,
                                           return_counts=True)
    for index in np.lexsort((first_seen, -counts)):
        value = int(values[index])
        candidate = np.array(((value >> 16) & 255, (value >> 8) & 255,
                              value & 255), dtype=np.int32)
        if colours.shape[0] == 0 or bool(np.all(
                ((candidate - colours) ** 2).sum(axis=1) > INK_MIN_SEPARATION_SQ)):
            return candidate
    return None


def _relative_luminance(rgb) -> float:
    channels = []
    for value in rgb:
        srgb = float(value) / 255.0
        channels.append(srgb / 12.92 if srgb <= 0.04045
                        else ((srgb + 0.055) / 1.055) ** 2.4)
    return (0.2126 * channels[0] + 0.7152 * channels[1]
            + 0.0722 * channels[2])


def _contrast_ratio(a, b) -> float:
    """WCAG contrast ratio, 1.0 for identical colours and 21.0 for black/white."""
    la, lb = _relative_luminance(a), _relative_luminance(b)
    high, low = max(la, lb), min(la, lb)
    return (high + 0.05) / (low + 0.05)


#: Orthogonal neighbours a masked pixel needs before it can vouch for its
#: component. Three of four keeps two-pixel body-type strokes, which have a
#: masked neighbour on three sides, and drops a one-pixel antialiasing rim,
#: which has at most two.
INK_INTERIOR_MIN_NEIGHBOURS = 3

# A component without stroke interior may be punctuation, but needs a pixel
# close to its actual paint (including alpha blending). The broad 90-unit mask
# admits antialiasing; using it alone for punctuation also admits a neighbour's
# detached antialiasing rim. Allow small RGB rounding differences for the seed.
INK_PUNCTUATION_CORE_DISTANCE_SQ = 16 * 16


def _interior_mask(mask):
    """Masked pixels that sit inside a stroke rather than along a colour edge.

    Neighbour counting is done by shifting the mask rather than per pixel. The
    zero padding is what makes an off-image neighbour count as unmasked, which is
    the same boundary rule the per-pixel version applied.
    """
    import numpy as np

    padded = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), dtype=np.uint8)
    padded[1:-1, 1:-1] = mask
    neighbours = (padded[:-2, 1:-1].astype(np.uint8) + padded[2:, 1:-1]
                  + padded[1:-1, :-2] + padded[1:-1, 2:])
    return mask & (neighbours >= INK_INTERIOR_MIN_NEIGHBOURS)


def _band_crop_window(
    band, slide_w: float, slide_h: float, width: int, height: int
) -> tuple[int, int, int, int, tuple[int, int, int, int]] | None:
    left_in = min(line["left"] for line in band)
    top_in = min(line["top"] for line in band)
    right_in = max(line["right"] for line in band)
    bottom_in = max(line["bottom"] for line in band)
    guard = 2
    x0 = max(0, int(left_in / slide_w * width) - guard)
    y0 = max(0, int(top_in / slide_h * height) - guard)
    x1 = min(width, int(right_in / slide_w * width + 0.9999) + guard)
    y1 = min(height, int(bottom_in / slide_h * height + 0.9999) + guard)
    if x1 <= x0 or y1 <= y0:
        return None
    crop_w, crop_h = x1 - x0, y1 - y0
    inner_top = max(0, int(top_in / slide_h * height) - y0)
    inner_bottom = min(crop_h, int(bottom_in / slide_h * height + 0.9999) - y0)
    inner_left = max(0, int(left_in / slide_w * width) - x0)
    inner_right = min(crop_w, int(right_in / slide_w * width + 0.9999) - x0)
    return x0, y0, x1, y1, (inner_top, inner_bottom, inner_left, inner_right)


def _build_ink_masks(signed, background, opaque, opaque_colours, translucent):
    import numpy as np

    threshold_sq = 90 * 90
    background_dist = ((signed - background) ** 2).sum(axis=2)
    if opaque_colours.shape[0]:
        # Distance to every declared run colour at once, then the nearest.
        nearest = (
            (signed[:, :, None, :] - opaque_colours[None, None, :, :]) ** 2
        ).sum(axis=3).min(axis=2)
        mask = (nearest <= threshold_sq) & (nearest < background_dist)
        core_mask = mask & (nearest <= INK_PUNCTUATION_CORE_DISTANCE_SQ)
    else:
        nearest = None
        mask = np.zeros(background_dist.shape, dtype=bool)
        core_mask = np.zeros(background_dist.shape, dtype=bool)
    # Translucent runs match their blend with the background, and only where
    # the blend is nearer than the undiluted colour, so an opaque neighbour in
    # the same declared colour is not claimed.
    blended_colours = []
    for rgb, opacity in translucent:
        blended = np.array([
            int(round(opacity * channel + (1.0 - opacity) * float(base)))
            for channel, base in zip(rgb, background)
        ], dtype=np.int32)
        if int(((blended - background) ** 2).sum()) <= INK_MIN_SEPARATION_SQ:
            continue
        declared = np.array(rgb, dtype=np.int32)
        dist_blend = ((signed - blended) ** 2).sum(axis=2)
        dist_declared = ((signed - declared) ** 2).sum(axis=2)
        hit = (
            (dist_blend <= threshold_sq)
            & (dist_blend < background_dist)
            & (dist_blend <= dist_declared)
        )
        mask |= hit
        core_mask |= hit & (dist_blend <= INK_PUNCTUATION_CORE_DISTANCE_SQ)
        blended_colours.append(tuple(int(v) for v in blended))
    return mask, core_mask, nearest, list(opaque) + blended_colours


def _exclude_neighbour_components(
    keep,
    labels,
    signed,
    own_dist,
    others: tuple,
    crop_origin: tuple[int, int],
    slide_dims: tuple[float, float],
    img_dims: tuple[int, int],
) -> None:
    import numpy as np

    x0, y0 = crop_origin
    slide_w, slide_h = slide_dims
    width, height = img_dims
    crop_h, crop_w = signed.shape[:2]
    for box, other_colours in others:
        if not other_colours:
            continue
        ox0 = int(box[0] / slide_w * width) - x0
        oy0 = int(box[1] / slide_h * height) - y0
        ox1 = int((box[0] + box[2]) / slide_w * width + 0.9999) - x0
        oy1 = int((box[1] + box[3]) / slide_h * height + 0.9999) - y0
        if ox1 <= 0 or oy1 <= 0 or ox0 >= crop_w or oy0 >= crop_h:
            continue
        other = np.array(other_colours, dtype=np.int32)
        other_dist = (
            (signed[:, :, None, :] - other[None, None, :, :]) ** 2
        ).sum(axis=3).min(axis=2)
        for label in np.flatnonzero(keep):
            ys, xs = np.nonzero(labels == label)
            if not (xs.min() >= ox0 and ys.min() >= oy0 and xs.max() < ox1 and ys.max() < oy1):
                continue
            near_other = int((other_dist[ys, xs] <= INK_PUNCTUATION_CORE_DISTANCE_SQ).sum())
            near_own = int((own_dist[ys, xs] <= INK_PUNCTUATION_CORE_DISTANCE_SQ).sum())
            if near_other >= 2 and near_own * 4 < near_other:
                keep[label] = False


def _select_glyph_pixels(
    mask,
    core_mask,
    inner_bounds: tuple[int, int, int, int],
    signed,
    nearest,
    others: tuple,
    crop_origin: tuple[int, int],
    slide_dims: tuple[float, float],
    img_dims: tuple[int, int],
):
    import numpy as np
    from scipy import ndimage

    interior = _interior_mask(mask)
    labels, count = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    if count == 0:
        return None
    crop_h, crop_w = mask.shape[:2]
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    has_interior = np.zeros(count + 1, dtype=bool)
    interior_labels = labels[interior]
    if interior_labels.size:
        has_interior[np.unique(interior_labels)] = True
    on_edge = np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])
    touches_boundary = np.zeros(count + 1, dtype=bool)
    touches_boundary[np.unique(on_edge)] = True

    max_component = max(8, int(crop_w * crop_h * INK_MAX_COMPONENT_SHARE))
    has_core = np.zeros(count + 1, dtype=bool)
    has_core[np.unique(labels[core_mask])] = True
    punctuation = ~has_interior & (sizes >= 2) & has_core
    keep = (has_interior | punctuation) & ~touches_boundary & (sizes <= max_component)
    keep[0] = False  # label 0 is everything unmasked
    inner_top, inner_bottom, inner_left, inner_right = inner_bounds
    if inner_bottom > inner_top and inner_right > inner_left:
        in_band = np.zeros(count + 1, dtype=bool)
        band_labels = labels[inner_top:inner_bottom, inner_left:inner_right]
        if band_labels.size:
            in_band[np.unique(band_labels)] = True
        keep &= in_band
        keep[0] = False
    if others and nearest is not None:
        _exclude_neighbour_components(
            keep, labels, signed, nearest, others, crop_origin, slide_dims, img_dims
        )
    kept = keep[labels]
    return kept if int(kept.sum()) >= 4 else None


def _raster_ink_bbox(shape: dict, band, png_path: str | None,
                     slide_size, others: tuple = ()) -> dict | None:
    """Visible text pixels inside the attributed line band, in inches."""
    opaque, translucent = _run_paints(shape)
    if (not opaque and not translucent) or not png_path or not band:
        return None
    try:
        import numpy as np

        pixels = _page_pixels(png_path)
    except _RASTER_ERRORS:
        return None
    if pixels is None:
        return None

    slide_w, slide_h = (float(v) for v in slide_size)
    height, width = pixels.shape[:2]
    window = _band_crop_window(band, slide_w, slide_h, width, height)
    if window is None:
        return None
    x0, y0, x1, y1, inner_bounds = window
    crop = pixels[y0:y1, x0:x1]
    opaque_colours = (
        np.array(opaque, dtype=np.int32) if opaque else np.zeros((0, 3), dtype=np.int32)
    )
    background = _crop_background(crop, opaque_colours)
    if background is None:
        return None

    signed = crop.astype(np.int32)
    mask, core_mask, nearest, colours = _build_ink_masks(
        signed, background, opaque, opaque_colours, translucent
    )
    if not colours or not mask.any():
        return None

    kept = _select_glyph_pixels(
        mask,
        core_mask,
        inner_bounds,
        signed,
        nearest,
        others,
        (x0, y0),
        (slide_w, slide_h),
        (width, height),
    )
    if kept is None:
        return None

    rows = np.flatnonzero(kept.any(axis=1))
    cols = np.flatnonzero(kept.any(axis=0))
    left = (x0 + int(cols[0])) / width * slide_w
    top = (y0 + int(rows[0])) / height * slide_h
    right = (x0 + int(cols[-1]) + 1) / width * slide_w
    bottom = (y0 + int(rows[-1]) + 1) / height * slide_h
    return {
        "bbox": (left, top, right - left, bottom - top),
        "pixel_in": slide_w / width,
        "background": tuple(int(v) for v in background),
        "contrast": min(float(_contrast_ratio(colour, background)) for colour in colours),
    }


def _split_last_line(band: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separate the last line so its ink is not measured inside the lines above.

    Consecutive line boxes overlap: each one includes leading and descent, so
    the last line's crop still contains the previous line's descenders. Those
    pixels are the same colour as the last line, and the measured box then
    grows up into the line above. The split is the midpoint of that overlap.
    """
    body = [dict(line) for line in band[:-1]]
    last = dict(band[-1])
    prev = body[-1]
    if prev["bottom"] > last["top"]:
        mid = (prev["bottom"] + last["top"]) / 2.0
        if mid > prev["top"]:
            prev["bottom"] = mid
        if mid < last["bottom"]:
            last["top"] = mid
    return body, [last]


def _union_ink(parts: list[dict]) -> dict | None:
    """One bbox covering every measured part, keeping the weakest contrast."""
    if not parts:
        return None
    boxes = [part["bbox"] for part in parts]
    left = min(box[0] for box in boxes)
    top = min(box[1] for box in boxes)
    right = max(box[0] + box[2] for box in boxes)
    bottom = max(box[1] + box[3] for box in boxes)
    chosen = min(parts, key=lambda part: part["contrast"])
    return {"bbox": (left, top, right - left, bottom - top),
            "pixel_in": chosen["pixel_in"],
            "background": chosen["background"],
            "contrast": chosen["contrast"]}


_WS = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WS.sub("", text or "")


def _is_cell_fragment(text: str, cell_texts: set[str]) -> bool:
    """Whether a rendered line continues one of this table's cell strings.

    A wrapped cell continues from the start or the end of its text. The reverse
    test is unsafe: a short cell such as ``13`` or ``where`` can occur inside
    unrelated page numbers, source notes, and prose below the table. A string
    merely occurring inside a cell is not enough either: a chart tick ``99``
    under the table is not a wrapped row of ``Standard: 99 yuan/month``.
    """
    return any(cell.startswith(text) or cell.endswith(text)
               for cell in cell_texts)


def _table_cell_owners(cells: list[list[dict]]) -> dict[str, set[int]]:
    owners: dict[str, set[int]] = {}
    for index, row in enumerate(cells):
        for cell in row:
            text = _norm(cell.get("text") or "")
            if text:
                owners.setdefault(text, set()).add(index)
    return owners


def _collect_table_lines(
    frames: list[dict],
    ppi: float,
    table_box: tuple[float, float, float, float],
    cell_texts: set[str],
    owned_ids: set[int],
) -> tuple[float | None, list[dict], list[str]]:
    x, y, w, h = table_box
    declared_bottom = y + h
    inside = None
    trailing: list[dict] = []
    rendered_texts: list[str] = []
    for frame in frames:
        rect = _frame_rect_in(frame, ppi)
        if rect is None:
            continue
        fx, fy, fw, _fh = rect
        # Contained, not merely intersecting: a full-width footnote crossing
        # under a table overlaps its span without belonging to it.
        if fx < x - 0.02 or fx + fw > x + w + 0.02 or fy < y - 0.05:
            continue
        if id(frame) in owned_ids and fy >= declared_bottom - 0.05:
            continue
        for line in _lines_of(frame, ppi):
            text = _norm(line["text"])
            if not text:
                continue
            rendered_texts.append(text)
            if line["top"] > declared_bottom + 0.02:
                if _is_cell_fragment(text, cell_texts):
                    trailing.append(line)
                continue
            inside = line["bottom"] if inside is None else max(inside, line["bottom"])
    return inside, trailing, rendered_texts


def _table_row_coverage(
    cells: list[list[dict]],
    unique: dict[str, int],
    rendered_texts: list[str],
) -> tuple[set[int], set[int]]:
    rows_seen = {
        index for text, index in unique.items()
        if any(text in rendered or rendered in text for rendered in rendered_texts)
    }
    checkable = {
        index for index, row in enumerate(cells)
        if any(_norm(c.get("text") or "") in unique for c in row)
    }
    return rows_seen, checkable


def _measure_table(shape: dict, frames: list[dict], ppi: float,
                   owned_elsewhere: tuple = ()) -> dict | None:
    """Where a table's ink actually ends, and which rows produced none."""
    table = shape.get("table") or {}
    cells = table.get("cells") or []
    if not cells:
        return None
    x, y, w, h = (float(v) for v in shape["bbox"])
    owners = _table_cell_owners(cells)
    if not owners:
        return None
    unique = {text: next(iter(rows)) for text, rows in owners.items() if len(rows) == 1}

    declared_bottom = y + h
    owned_ids = {id(frame) for frame in owned_elsewhere}
    inside, trailing, rendered_texts = _collect_table_lines(
        frames, ppi, (x, y, w, h), set(owners), owned_ids
    )
    if not rendered_texts:
        return None

    bottom = declared_bottom if inside is None else inside
    for line in sorted(trailing, key=lambda item: item["top"]):
        if line["top"] > bottom + max(line["height"], 0.05):
            break
        bottom = max(bottom, line["bottom"])

    rows_seen, checkable = _table_row_coverage(cells, unique, rendered_texts)
    return {
        "measured": True,
        "ink_bottom_in": round(bottom, 4),
        "rows_total": len(cells),
        "rows_checkable": len(checkable),
        "rows_missing": sorted(checkable - rows_seen),
    }


def _clear_stale_tmx(tmx: dict, include_reason: bool = True) -> None:
    extra = ("horizontal_measurement", "measurement_reason") if include_reason else ("horizontal_measurement",)
    for key in list(tmx):
        if key.startswith("measured_") or key in extra:
            del tmx[key]


def _apply_table_layout(
    sp: dict,
    page: dict | None,
    frames: list[dict],
    cell_frames: list[dict],
    ppi: float,
    owned_elsewhere: tuple,
    png: str | None,
    slide_size,
    summary: dict,
) -> None:
    table = sp.setdefault("table", {})
    cell_lines = []
    table_bottom = sp["bbox"][1] + sp["bbox"][3]
    for frame in cell_frames:
        if frame.get("table_shape_id") != sp.get("id"):
            continue
        for line, raw_line in zip(_lines_of(frame, ppi), frame["lines"]):
            cell = {
                "text": line["text"],
                "bbox_in": [round(line[k], 4) for k in ("left", "top", "width", "height")],
            }
            colour = raw_line.get("color")
            if line["bottom"] > table_bottom and isinstance(colour, int):
                paint = {
                    "paragraphs": [{"runs": [{"text": line["text"], "color": f"#{colour:06X}"}]}]
                }
                ink = _raster_ink_bbox(paint, [line], png, slide_size)
                if ink is not None:
                    cell["ink_bbox_in"] = [round(v, 4) for v in ink["bbox"]]
            cell_lines.append(cell)
    table["measured_cell_lines"] = cell_lines
    table["cell_lines_source"] = "pdf_exact_cell_text"
    measured_table = _measure_table(sp, frames, ppi, owned_elsewhere) if page else None
    if measured_table is None:
        sp.setdefault("table", {})["measured"] = False
        summary["tables_unmeasured"] += 1
    else:
        sp["table"].update(measured_table)
        summary["tables_measured"] += 1


def _record_band_geometry(
    sp: dict, tmx: dict, band: list[dict], slide_h: float
) -> tuple[float, float, str, float]:
    x, y, w, h = (float(v) for v in sp["bbox"])
    left_in = min(line["left"] for line in band)
    top_in = min(line["top"] for line in band)
    bottom_in = max(line["bottom"] for line in band)
    right_in = max(line["right"] for line in band)
    over = (
        max(0.0, bottom_in - slide_h)
        if tmx.get("autofit_grows")
        else max(0.0, bottom_in - (y + h))
    )
    over_left = max(0.0, x - left_in)
    over_right = max(0.0, right_in - (x + w))
    over_h = max(over_left, over_right)
    before = float(tmx.get("overflow_vertical_in") or 0.0)

    tmx["measured"] = True
    tmx["measured_line_count"] = len(band)
    tmx["measured_lines"] = [{
        "text": line["text"],
        "bbox_in": [
            round(line["left"], 4),
            round(line["top"], 4),
            round(line["width"], 4),
            round(line["height"], 4),
        ],
    } for line in band]
    tmx["measured_last_line_width_in"] = round(band[-1]["width"], 4)
    tmx["measured_last_line_text"] = band[-1]["text"]
    tmx["measured_text_left_in"] = round(left_in, 4)
    tmx["measured_text_top_in"] = round(top_in, 4)
    tmx["measured_text_right_in"] = round(right_in, 4)
    tmx["measured_text_bottom_in"] = round(bottom_in, 4)
    tmx["measured_text_bbox_in"] = [
        round(left_in, 4),
        round(top_in, 4),
        round(right_in - left_in, 4),
        round(bottom_in - top_in, 4),
    ]
    edge = "left" if over_left > over_right else "right"
    return over, over_h, edge, before


def _measure_shape_ink(
    sp: dict,
    band: list[dict],
    png: str | None,
    slide_size,
    tmx: dict,
    others: tuple = (),
) -> tuple[dict | None, list[dict]]:
    parts: list[dict] = []
    tmx.pop("measured_last_line_ink_bbox_in", None)
    if len(band) >= 2:
        body_band, last_band = _split_last_line(band)
        body_ink = _raster_ink_bbox(sp, body_band, png, slide_size, others)
        last_ink = _raster_ink_bbox(sp, last_band, png, slide_size, others)
        if body_ink is not None:
            parts.append(body_ink)
        if last_ink is not None:
            parts.append(last_ink)
            tmx["measured_last_line_ink_bbox_in"] = [
                round(float(value), 4) for value in last_ink["bbox"]
            ]
        return _union_ink(parts), parts
    ink = _raster_ink_bbox(sp, band, png, slide_size, others)
    if ink is not None:
        parts.append(ink)
    return ink, parts


def _record_ink_metrics(
    tmx: dict, ink: dict | None, parts: list[dict], summary: dict
) -> None:
    if ink is None:
        tmx.pop("measured_text_ink_bbox_in", None)
        tmx.pop("measured_ink_parts_in", None)
        tmx.pop("measured_ink_pixel_in", None)
        tmx.pop("measured_text_background", None)
        tmx.pop("measured_text_contrast", None)
        tmx["horizontal_measurement"] = "unverified"
        summary["horizontal_ink_unmeasured"] += 1
        return
    tmx["measured_text_ink_bbox_in"] = [round(float(value), 4) for value in ink["bbox"]]
    tmx["measured_ink_parts_in"] = [
        [round(float(value), 4) for value in part["bbox"]] for part in parts
    ]
    tmx["measured_ink_pixel_in"] = round(float(ink["pixel_in"]), 6)
    tmx["measured_text_background"] = "#%02X%02X%02X" % ink["background"]
    tmx["measured_text_contrast"] = round(float(ink["contrast"]), 3)
    tmx["horizontal_measurement"] = "raster_ink"
    summary["horizontal_ink_measured"] += 1


def _slide_line_bands(
    shapes: list[dict], matched: dict[int, dict], ppi: float
) -> dict[int, list[dict]]:
    line_bands: dict[int, list[dict]] = {}
    for pos in range(len(shapes)):
        frame = matched.get(pos)
        found = _lines_of(frame, ppi) if frame else []
        line_bands[pos] = [line for line in found if _norm(line["text"])]
    return line_bands


def _other_line_paints(
    shapes: list[dict], line_bands: dict[int, list[dict]], position: int
) -> tuple:
    return tuple(
        ((line["left"], line["top"], line["width"], line["height"]), _run_paints(shapes[other])[0])
        for other, other_band in line_bands.items()
        if other != position
        for line in other_band
    )


def _apply_shape_text_layout(
    shapes: list[dict],
    position: int,
    line_bands: dict[int, list[dict]],
    inset: set[int],
    reasons: dict[str, str],
    has_page: bool,
    png: str | None,
    slide_size,
    summary: dict,
) -> None:
    sp = shapes[position]
    tmx = sp.get("text_metrics")
    if not tmx or not (sp.get("text") or "").strip():
        return
    _clear_stale_tmx(tmx, include_reason=True)
    band = line_bands.get(position) or []
    if not band:
        tmx["measured"] = False
        default_reason = "frame_not_attributed" if has_page else "missing_layout_page"
        tmx["measurement_reason"] = reasons.get(sp.get("id"), default_reason)
        summary["unmeasured"] += 1
        return

    over, over_h, edge, before = _record_band_geometry(sp, tmx, band, float(slide_size[1]))
    others = _other_line_paints(shapes, line_bands, position)
    ink, parts = _measure_shape_ink(sp, band, png, slide_size, tmx, others)
    if ink is None and position in inset and not _covered_by_later(shapes, position, band):
        _clear_stale_tmx(tmx, include_reason=False)
        tmx["measured"] = False
        tmx["measurement_reason"] = "inset_frame_unverified"
        summary["unmeasured"] += 1
        return
    _record_ink_metrics(tmx, ink, parts, summary)
    tmx["measured_overflow_vertical_in"] = round(over, 4)
    tmx["measured_overflow_horizontal_in"] = round(over_h, 4)
    tmx["measured_overflow_horizontal_edge"] = edge
    summary["measured"] += 1
    if over < before - 1e-6:
        summary["corrected_down"] += 1
    elif over > before + 1e-6:
        summary["corrected_up"] += 1


def _apply_slide_layout(
    slide: dict, page: dict | None, ppi: float, slide_size, summary: dict
) -> None:
    all_frames = (page or {}).get("frames") or []
    cell_frames = [f for f in all_frames if f.get("table_cell_only")]
    frames = [f for f in all_frames if not f.get("table_cell_only")]
    reasons = {
        item["shape"]: item["reason"]
        for item in (page or {}).get("diagnostics", [])
        if item.get("shape") and item.get("reason")
    }
    shapes = slide["shapes"]
    inset: set[int] = set()
    matched = _match_frames(shapes, frames, ppi, inset) if page else {}
    line_bands = _slide_line_bands(shapes, matched, ppi)
    owned_elsewhere = tuple(
        frame for idx, frame in matched.items() if shapes[idx].get("type") != "table"
    )
    png = (slide.get("render") or {}).get("png")

    for position, sp in enumerate(shapes):
        if sp.get("type") == "table":
            _apply_table_layout(
                sp, page, frames, cell_frames, ppi, owned_elsewhere, png, slide_size, summary
            )
        _apply_shape_text_layout(
            shapes, position, line_bands, inset, reasons, bool(page), png, slide_size, summary
        )


def apply_layout(state: dict, layout: dict) -> dict:
    """Annotate every text frame with the overflow the renderer actually produced.

    Writes `measured_*` keys into each `text_metrics`. Existing extraction
    metadata may remain for diagnostics, but detection consumes only these
    renderer-attributed fields.
    """
    summary = {
        "measured": 0,
        "unmeasured": 0,
        "pages": len(layout.get("pages") or []),
        "corrected_down": 0,
        "corrected_up": 0,
        "tables_measured": 0,
        "tables_unmeasured": 0,
        "horizontal_ink_measured": 0,
        "horizontal_ink_unmeasured": 0,
    }
    ppi = float(layout.get("px_per_inch") or 0.0)
    pages = {int(page["index"]): page for page in (layout.get("pages") or [])}
    slide_size = state["deck"]["slide_size_in"]
    for slide in state["slides"]:
        _apply_slide_layout(slide, pages.get(slide["slide_index"]), ppi, slide_size, summary)
    return summary


def measure_overflow(state: dict, layout_path: str) -> dict:
    """Read the renderer's layout dump and measure against it."""
    return apply_layout(state, _load_layout(layout_path))
