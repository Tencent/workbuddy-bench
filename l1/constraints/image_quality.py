"""Image fidelity checks: is the picture shown as itself, and at enough pixels?

Both facts are arithmetic on data the extractor already holds - the source
image's pixel dimensions, its crop fractions, and the frame it is drawn into -
so they belong here rather than in the VLM rubric. Until now the L3 prompt asked
the judge to notice "stretched images、low resolution" for itself, which put two
measurable quantities behind a subjective call and violated the rule that every
measurement has exactly one owning layer.

Two properties decide whether a picture is being misused, and they fail
independently:

  * **aspect ratio** - the frame's proportions against the source's. A stretched
    photograph is a defect no amount of resolution fixes.
  * **effective resolution** - source pixels per displayed inch. A pin-sharp
    120x90 thumbnail blown across half a slide is soft on a projector while its
    aspect ratio is perfect.

Crop is read before either judgement. `image.size` is the whole source file, so
a picture cropped to a square reports a 1:1 frame against a 3:2 source and looks
identical to one squashed into a square. Without the crop fractions this check
would fire on the single most common legitimate authoring action.
"""

from __future__ import annotations

from core.bbox import bbox_of
from core.checks import CheckResult, checker, na, ok, partial
from .occlusion import soft_picture_decoration

CAT = "image"


@checker("embedded_image_decode", category=CAT,
         default_level="must", default_weight=1.5)
def embedded_image_decode(state: dict) -> CheckResult:
    """Charge proven malformed embedded images and pictures that show a
    transparency grid baked into their pixels; not renderer failures."""
    grids = _transparency_grid_offenders(state)
    report = state.get("image_diagnostics")
    if report is None and state.get("_pptx_path"):
        from core.extract.image_diagnostics import attach_image_diagnostics
        report = attach_image_diagnostics(state, state["_pptx_path"])
    pages = {int(s.get("slide_index", 0)) for s in state.get("slides", [])}
    measured = []
    if report and report.get("status") == "complete":
        measured = [p for p in report["pictures"] if p["slide"] in pages
                    and p["status"] in {"valid", "invalid"}]
    if not measured and not grids:
        return na("embedded_image_decode",
                  "嵌入图片格式未核验" if not report or report.get("status") != "complete"
                  else "没有可核验格式的嵌入图片")
    offenders = [{**p, "score": 0.0,
                  "reason": "格式错误导致嵌入图片解码失败"}
                 for p in measured if p["status"] == "invalid"] + grids
    checked = len(measured) + len(grids)
    evidence = {"checked": checked, "offenders": offenders,
                "content_loss": bool(offenders), "source": "embedded_image_validation"}
    if not offenders:
        return ok("embedded_image_decode", f"{len(measured)} 张嵌入图片格式核验通过", evidence)
    parts = []
    if len(offenders) > len(grids):
        parts.append("格式错误导致嵌入图片解码失败")
    if grids:
        parts.append(f"{len(grids)} 处图片显示出透明棋盘格")
    return partial("embedded_image_decode", 1 - len(offenders) / checked,
                   f"{len(offenders)}/{checked} 张图片：" + "；".join(parts),
                   evidence)


#: Share of the page showing a two-tone light-grey grid above which the page
#: carries a baked-in transparency checkerboard. Over 9,888 rendered pages
#: the 19 pages of the one deck built from "fake transparent" PNGs score
#: 0.08-0.57 and every other page 0.009 or less.
GRID_MIN_PAGE_SHARE = 0.03
#: Share of a page's grid pixels a picture must hold to be named as the source.
GRID_MIN_PICTURE_SHARE = 0.25


def _grid_mask(png: str):
    """Pixels of a white/light-grey checkerboard and its tile size, or None.

    A tile pixel equals the pixel one tile diagonally away and differs from
    the pixels one tile to the right and below by a light-grey step. The tile
    size is read off the spacing of light-grey vertical edges so only it (and
    its neighbours) is verified.
    """
    try:
        import numpy as np
        from PIL import Image
        rgb = np.asarray(Image.open(png).convert("RGB")).astype(np.int16)
    except (
        ImportError,
        OSError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        RuntimeError,
        ArithmeticError,
    ):
        return None
    grey = rgb.mean(axis=2)
    neutral = (rgb.max(axis=2) - rgb.min(axis=2)) <= 12
    light = (grey >= 170) & neutral
    step = np.abs(grey[:, 1:] - grey[:, :-1])
    edges = light[:, 1:] & light[:, :-1] & (step >= 8) & (step <= 70)
    if edges.mean() < 0.0005:
        return None
    column = edges.sum(axis=0).astype(float)
    column -= column.mean()
    corr = np.correlate(column, column, "full")[len(column) - 1:]
    if len(corr) < 48:
        return None
    period = max(range(4, 48), key=lambda s: corr[s])
    best = None
    for s in sorted({period - 1, period, period + 1, 2 * period}):
        if s < 4 or s >= min(grey.shape):
            continue
        a, right, down, diag = grey[:-s, :-s], grey[:-s, s:], grey[s:, :-s], grey[s:, s:]
        dr, dd = np.abs(a - right), np.abs(a - down)
        mask = (light[:-s, :-s] & neutral[:-s, s:] & (dr >= 8) & (dr <= 70)
                & (dd >= 8) & (dd <= 70) & (np.abs(a - diag) <= 3)
                & (np.abs(right - down) <= 3))
        if best is None or mask.mean() > best[0].mean():
            best = (mask, s)
    return best


def _picture_grid_owners(slide: dict, mask, sw: float,
                         sh: float) -> list[tuple[dict, float]]:
    height, width = mask.shape
    px, py = width / sw, height / sh
    total = float(mask.sum())
    named = []
    for shape in slide.get("shapes") or []:
        if str(shape.get("type") or "") != "picture":
            continue
        x, y, w, h = bbox_of(shape)
        x0, y0 = max(0, int(x * px)), max(0, int(y * py))
        x1, y1 = min(width, int((x + w) * px)), min(height, int((y + h) * py))
        if x1 <= x0 or y1 <= y0:
            continue
        held = float(mask[y0:y1, x0:x1].sum()) / total
        if held >= GRID_MIN_PICTURE_SHARE:
            named.append((shape, held))
    return named


def _slide_grid_offenders(slide: dict, sw: float, sh: float) -> list[dict]:
    png = (slide.get("render") or {}).get("png")
    if not png:
        return []
    # The grid is painted by a picture; a page whose pictures cannot hold
    # the minimum share is not decoded at all.
    picture_area = sum(
        bbox_of(s)[2] * bbox_of(s)[3] for s in slide.get("shapes") or []
        if str(s.get("type") or "") == "picture"
    )
    if picture_area < GRID_MIN_PAGE_SHARE * sw * sh:
        return []
    found = _grid_mask(png)
    if found is None:
        return []
    mask, tile = found
    share = float(mask.mean())
    if share < GRID_MIN_PAGE_SHARE:
        return []
    index = int(slide.get("slide_index", 0))
    named = _picture_grid_owners(slide, mask, sw, sh)
    base = {
        "slide": index, "score": 0.0, "status": "transparency_grid",
        "grid_page_share": round(share, 4), "tile_px": int(tile),
        "reason": "图片自带透明棋盘格（假透明背景）",
    }
    if named:
        return [
            {**base, "shape": shape.get("id"),
             "bbox": [round(v, 3) for v in bbox_of(shape)],
             "grid_share_in_picture": round(held, 4)}
            for shape, held in named
        ]
    import numpy as np

    height, width = mask.shape
    px, py = width / sw, height / sh
    rows, cols = np.nonzero(mask)
    return [{
        **base,
        "bbox": [round(cols.min() / px, 3), round(rows.min() / py, 3),
                 round((cols.max() - cols.min() + 1) / px, 3),
                 round((rows.max() - rows.min() + 1) / py, 3)],
    }]


def _transparency_grid_offenders(state: dict) -> list[dict]:
    size = (state.get("deck") or {}).get("slide_size_in")
    if not (isinstance(size, (list, tuple)) and len(size) == 2):
        return []
    sw, sh = (float(v) for v in size)
    if sw <= 0 or sh <= 0:
        return []
    out = []
    for slide in state.get("slides", []):
        out.extend(_slide_grid_offenders(slide, sw, sh))
    return out

#: Formats that carry no intrinsic resolution. Copied from the extractor so a
#: state produced by an older version (which lacks the field) still behaves.
VECTOR_FORMATS = frozenset({"emf", "wmf", "svg", "eps"})


def _rotated_quarter_turn(shape: dict) -> bool:
    """True when the picture is turned onto its side, swapping displayed axes."""
    try:
        rot = abs(float(shape.get("rotation") or 0.0)) % 180.0
    except (TypeError, ValueError):
        return False
    return 45.0 < rot < 135.0


def _visible_source_px(img: dict) -> tuple[float, float] | None:
    """Source pixels actually shown, after crop. None when unknown."""
    px = img.get("px")
    if not px or len(px) != 2:
        return None
    try:
        width, height = float(px[0]), float(px[1])
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None

    def _crop(side: str) -> float:
        try:
            return min(max(float(img.get(f"crop_{side}") or 0.0), 0.0), 1.0)
        except (TypeError, ValueError):
            return 0.0

    keep_w = 1.0 - _crop("left") - _crop("right")
    keep_h = 1.0 - _crop("top") - _crop("bottom")
    if keep_w <= 0 or keep_h <= 0:
        return None
    return width * keep_w, height * keep_h


def _candidates(state: dict, min_area_share: float):
    """Pictures worth judging, with their slide index and displayed box.

    The index is the raw 0-based `slide_index`, because that is what every other
    checker puts in `offenders[].slide` and what the report renderer and the L1
    judge both offset for themselves. Publishing a display page number here
    would be offset a second time downstream.

    Small decorative marks are skipped on purpose: a 64px logo set at 0.4in is
    both "distorted" and "low DPI" by the letter of the thresholds, and charging
    for it would bury the one stretched photograph that matters.
    """
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    for slide in state.get("slides", []):
        index = int(slide.get("slide_index", 0))
        for shape in slide.get("shapes", []):
            if str(shape.get("type") or "") != "picture":
                continue
            _x, _y, w, h = bbox_of(shape)
            if w <= 0 or h <= 0:
                continue
            if slide_area > 0 and (w * h) / slide_area < min_area_share:
                continue
            img = shape.get("image") or {}
            if img.get("error"):
                continue
            yield index, shape, img, (w, h)


#: Opaque-pixel share at or below which a transparent picture is a glow,
#: watermark or texture rather than an object with a shape to preserve.
TEXTURE_MAX_OPAQUE_SHARE = 0.15
#: Laplacian variance below which a full-page picture is a smooth gradient.
SMOOTH_BACKGROUND_MAX_SHARPNESS = 50.0


def _texture_reason(shape: dict, img: dict, state: dict) -> str | None:
    """Why a picture carries no detail that stretching or upscaling can spoil.

    * a mostly see-through overlay (glow, watermark, line texture);
    * a full-page backdrop that is a smooth gradient - 30 DPI and 60 DPI are
      the same picture when there is nothing in it to resolve.
    """
    alpha = img.get("alpha") or {}
    opaque = alpha.get("opaque_share")
    if isinstance(opaque, (int, float)) and opaque <= TEXTURE_MAX_OPAQUE_SHARE:
        return "transparent_texture"
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    _x, _y, w, h = bbox_of(shape)
    sharp = img.get("sharpness")
    if (sw * sh > 0 and w * h >= 0.90 * sw * sh
            and isinstance(sharp, (int, float))
            and sharp < SMOOTH_BACKGROUND_MAX_SHARPNESS):
        return "smooth_background"
    return None


def _silhouette_band(shape: dict, img: dict, state: dict) -> bool:
    """A transparent strip running across the page (skyline, wave, horizon).

    Stretching such a band along its length changes nothing a reader can
    identify, so only its resolution is judged.
    """
    alpha = img.get("alpha") or {}
    if not isinstance(alpha.get("opaque_share"), (int, float)):
        return False
    sw = float(state["deck"]["slide_size_in"][0])
    _x, _y, w, h = bbox_of(shape)
    return h > 0 and w >= 0.80 * sw and w / h >= 4.0


def _grade(value: float, good: float, bad: float) -> float:
    """1.0 at or better than `good`, 0.0 at or worse than `bad`, linear between."""
    if good == bad:
        return 1.0 if value <= good else 0.0
    if good < bad:                      # smaller is better (distortion)
        if value <= good:
            return 1.0
        if value >= bad:
            return 0.0
        return 1.0 - (value - good) / (bad - good)
    if value >= good:                   # larger is better (dpi)
        return 1.0
    if value <= bad:
        return 0.0
    return (value - bad) / (good - bad)


def _skip_aspect_candidate(index: int, shape: dict, img: dict,
                           small: bool, state: dict,
                           decorations: list[dict]) -> str | None:
    if soft_picture_decoration(shape):
        if not small:
            decorations.append({"slide": index, "shape": shape.get("id")})
        return "decoration"
    reason = _texture_reason(shape, img, state) or (
        "silhouette_band" if _silhouette_band(shape, img, state) else None
    )
    if reason:
        if not small:
            decorations.append({
                "slide": index, "shape": shape.get("id"), "reason": reason,
            })
        return "decoration"
    if str(img.get("format") or "") in VECTOR_FORMATS:
        return "vector"
    return None


def _aspect_ratio_result(measured: int, skipped_vector: int,
                         scores: list[float], decorations: list[dict],
                         offenders: list[dict]) -> CheckResult:
    if not measured:
        return na(
            "image_aspect_ratio",
            "没有可测量原始尺寸的位图" if not skipped_vector
            else f"仅有 {skipped_vector} 张矢量图，不适用比例判定",
        )
    score = sum(scores) / len(scores)
    evidence = {
        "checked": measured, "vector_skipped": skipped_vector,
        "soft_decorations": decorations,
        "offenders": sorted(offenders, key=lambda o: -o["distortion"])[:50],
    }
    if not offenders:
        return ok("image_aspect_ratio", f"{measured} 张图片均按原始比例显示", evidence)
    worst = max(o["distortion"] for o in offenders)
    return partial(
        "image_aspect_ratio", score,
        f"{len(offenders)}/{measured} 张图片被拉伸变形，最严重一张偏离原始比例 {worst:.0%}",
        evidence,
    )


@checker("image_aspect_ratio", category=CAT,
         default_level="should", default_weight=1.5)
def image_aspect_ratio(state: dict, tolerance: float = 0.08,
                       hard: float = 0.60,
                       min_area_share: float = 0.02) -> CheckResult:
    """Pictures are drawn at their own proportions, not squashed to fit a box.

    Distortion is measured symmetrically: `max(r, 1/r) - 1` where `r` is the
    displayed aspect ratio over the source's. Stretching 20% wider and squashing
    20% narrower are the same defect and must score the same, which a plain
    signed ratio does not do.

    The thresholds sit in a gap the data actually has. Over 134 bitmaps from 92
    agent decks the distortion distribution is bimodal: p90 is 0.01 (the frame
    was set from the image, so the ratio is exact) and p95 is already 0.34.
    Almost nothing lives in between, so `tolerance` at 0.08 separates the two
    populations rather than cutting through either. `hard` at 0.60 sits above
    the p95 so the offenders keep their ordering instead of all saturating at
    zero; the p99 of 0.96 still scores 0.
    """
    measured, skipped_vector, offenders, scores = 0, 0, [], []
    decorations: list[dict] = []
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    for index, shape, img, (w, h) in _candidates(state, 0.0):
        small = (w * h) / slide_area < min_area_share
        if small and min(w, h) * 72.0 < _SMALL_PICTURE_MIN_SIDE_PT:
            continue
        skip = _skip_aspect_candidate(index, shape, img, small, state, decorations)
        if skip is not None:
            if skip == "vector" and not small:
                skipped_vector += 1
            continue
        source = _visible_source_px(img)
        if source is None:
            continue
        src_w, src_h = source
        source_ar = (src_h / src_w) if _rotated_quarter_turn(shape) else (src_w / src_h)
        shown_ar = w / h
        ratio = shown_ar / source_ar
        distortion = max(ratio, 1.0 / ratio) - 1.0
        # Small marks stay out unless the bitmap is crushed beyond any reading.
        if small and distortion < _SMALL_PICTURE_MIN_DISTORTION:
            continue

        measured += 1
        score = _grade(distortion, tolerance, hard)
        scores.append(score)
        if score < 1.0:
            offenders.append({
                "slide": index,
                "shape_id": shape.get("id"),
                "distortion": round(distortion, 4),
                "shown_ratio": round(shown_ar, 4),
                "source_ratio": round(source_ar, 4),
                "shown_in": [round(w, 3), round(h, 3)],
                "source_px": [round(src_w), round(src_h)],
                "direction": "拉宽" if ratio > 1 else "压扁",
                "score": round(score, 4),
            })

    return _aspect_ratio_result(
        measured, skipped_vector, scores, decorations, offenders
    )


#: A picture below the area floor is judged only when crushed this far
#: (shown ratio 4x off its source) and at least this tall/wide on screen.
_SMALL_PICTURE_MIN_DISTORTION = 3.0
_SMALL_PICTURE_MIN_SIDE_PT = 6.0


@checker("image_resolution", category=CAT,
         default_level="should", default_weight=1.0)
def image_resolution(state: dict, min_dpi: float = 72.0,
                     hard_dpi: float = 36.0,
                     min_area_share: float = 0.02) -> CheckResult:
    """Pictures carry enough source pixels for the size they are shown at.

    Effective DPI is source pixels (after crop) divided by displayed inches,
    taken as the smaller of the two axes. 72 is one source pixel per layout
    point, PowerPoint's own unit, which is the weakest claim worth making about
    an image; `hard_dpi` halves it.

    96 was the obvious screen baseline to reach for and it is the wrong number
    here. In the same 134-bitmap sample the distribution has a dense mode at
    94.8 DPI - a quarter of all pictures land within 2% of it - so a floor at 96
    cuts straight through a cluster and charges 32% of pictures for sitting a
    percent under an arbitrary line. At 72 the share drops to 3.0%, which is the
    tail this check is meant to find. A threshold placed inside a mode measures
    the mode, not the defect.

    Vector artwork is `na` per picture rather than passing for free: it has no
    resolution to be insufficient, which is not the same as having enough.
    """
    measured, skipped_vector, offenders, scores = 0, 0, [], []
    decorations = []
    sharpness_seen = []
    for index, shape, img, (w, h) in _candidates(state, min_area_share):
        if soft_picture_decoration(shape):
            decorations.append({"slide": index, "shape": shape.get("id")})
            continue
        reason = _texture_reason(shape, img, state)
        if reason:
            decorations.append({"slide": index, "shape": shape.get("id"),
                                "reason": reason})
            continue
        if str(img.get("format") or "") in VECTOR_FORMATS:
            skipped_vector += 1
            continue
        source = _visible_source_px(img)
        if source is None:
            continue
        src_w, src_h = source
        shown_w, shown_h = (h, w) if _rotated_quarter_turn(shape) else (w, h)
        dpi = min(src_w / shown_w, src_h / shown_h)

        measured += 1
        score = _grade(dpi, min_dpi, hard_dpi)
        scores.append(score)
        sharp = img.get("sharpness")
        if isinstance(sharp, (int, float)):
            sharpness_seen.append(float(sharp))
        if score < 1.0:
            offenders.append({
                "slide": index,
                "shape_id": shape.get("id"),
                "effective_dpi": round(dpi, 1),
                "source_px": [round(src_w), round(src_h)],
                "shown_in": [round(w, 3), round(h, 3)],
                # Recorded, never scored - see `_laplacian_variance`. It is here
                # so a future calibration has paired data to work from.
                "sharpness": sharp,
                "score": round(score, 4),
            })

    if not measured:
        return na("image_resolution",
                  "没有可测量原始尺寸的位图" if not skipped_vector
                  else f"仅有 {skipped_vector} 张矢量图，不适用分辨率判定")

    score = sum(scores) / len(scores)
    evidence = {"checked": measured, "vector_skipped": skipped_vector,
                "soft_decorations": decorations,
                "offenders": sorted(offenders,
                                    key=lambda o: o["effective_dpi"])[:50]}
    if sharpness_seen:
        evidence["sharpness_unscored"] = {
            "n": len(sharpness_seen),
            "min": round(min(sharpness_seen), 3),
            "median": round(sorted(sharpness_seen)[len(sharpness_seen) // 2], 3),
            "note": "拉普拉斯方差，仅记录不计分：模糊照片与刻意平滑的渐变底图在此不可区分",
        }
    if not offenders:
        return ok("image_resolution", f"{measured} 张图片的有效分辨率均达标", evidence)
    worst = min(o["effective_dpi"] for o in offenders)
    return partial("image_resolution", score,
                   f"{len(offenders)}/{measured} 张图片有效分辨率不足，"
                   f"最低仅 {worst:.0f} DPI（要求不低于 {min_dpi:.0f}）",
                   evidence)
