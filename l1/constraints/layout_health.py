"""Additional high-confidence deterministic layout checks.

These stay deliberately structural. Subjective balance and visual richness are
left to L1-S/L3, while zero-sized content is an authoring defect that XML can
establish without guessing about design intent.
"""

from __future__ import annotations

from core.bbox import bbox_of
from core.checks import CheckResult, checker, na, ok, partial
from .chrome import (
    chrome_reason,
    footer_row_anchors,
    recurring_positions,
    recurring_text_keys,
)

CAT = "geometry"


@checker("nonzero_content_geometry", category=CAT,
         default_level="must", default_weight=1.5)
def nonzero_content_geometry(state: dict,
                             min_extent_in: float = 0.01) -> CheckResult:
    """Visible content objects must have non-zero authored width and height."""
    total = 0
    offenders = []
    for slide in state.get("slides", []):
        # Raw `slide_index`, matching every other checker: the report renderer
        # and the L1 judge add the display offset themselves, so a page number
        # published here comes out one too high and sends the judge to the
        # wrong screenshot.
        index = int(slide.get("slide_index", 0))
        for shape in slide.get("shapes", []):
            kind = str(shape.get("type") or "")
            text = str(shape.get("text") or "").strip()
            if kind not in ("picture", "chart", "table", "textbox", "shape"):
                continue
            # Empty auto-shapes are commonly intentional lines/plates.
            if kind in ("textbox", "shape") and not text:
                continue
            total += 1
            x, y, w, h = bbox_of(shape)
            if w < min_extent_in or h < min_extent_in:
                offenders.append({
                    "slide": index,
                    "shape_id": shape.get("id"),
                    "type": kind,
                    "bbox": [x, y, w, h],
                    "text": text[:80],
                })
    if not total:
        return na("nonzero_content_geometry", "没有可检查的内容对象")
    if not offenders:
        return ok("nonzero_content_geometry",
                  f"{total} 个内容对象均具有有效尺寸",
                  {"checked": total, "offenders": []})
    score = 1.0 - len(offenders) / total
    return partial(
        "nonzero_content_geometry", score,
        f"{len(offenders)}/{total} 个内容对象宽或高接近 0",
        {"checked": total, "offenders": offenders[:50],
         "content_loss": any(item["text"] for item in offenders)},
    )


def _meaningful_shapes(slide: dict, slide_area: float) -> list[dict]:
    shapes = []
    for shape in slide.get("shapes", []):
        kind = str(shape.get("type") or "")
        _x, _y, w, h = bbox_of(shape)
        area = max(0.0, w) * max(0.0, h)
        if kind in ("group", "connector") or area <= 0:
            continue
        # Full-page plates and empty decorative auto-shapes are backgrounds,
        # not content whose margins or visual centre should be judged.
        if area >= slide_area * 0.90:
            continue
        if kind in ("textbox", "shape") and not (shape.get("text") or "").strip():
            continue
        if kind not in ("textbox", "shape", "picture", "chart", "table"):
            continue
        shapes.append(shape)
    return shapes


#: Full bleed is reaching both opposing edges. Authoring tools snap to the
#: slide edge exactly, so this needs no tolerance to speak of.
_BLEED_SLACK_IN = 0.02


def _bleeds(shape: dict, gaps: dict) -> bool:
    """A wordless object spanning edge to edge is a design choice.

    A hero image or colour band running off both sides of the page is how
    covers are built; measuring it against a projector-safe margin describes
    the intent, not a defect. Text is excluded deliberately - a sentence at
    the very edge is the thing this check exists to catch.
    """
    if str(shape.get("text") or "").strip():
        return False
    return ((gaps["left"] <= _BLEED_SLACK_IN
             and gaps["right"] <= _BLEED_SLACK_IN)
            or (gaps["top"] <= _BLEED_SLACK_IN
                and gaps["bottom"] <= _BLEED_SLACK_IN))


@checker("safe_content_margins", category=CAT,
         default_level="must", default_weight=1.5)
def safe_content_margins(state: dict, side_in: float = 0.25,
                         top_in: float = 0.20,
                         bottom_in: float = 0.30) -> CheckResult:
    """Important content keeps a projector-safe margin around all four edges.

    "Important" is doing work here. The margin exists because projectors crop
    the edges, so the question is whether losing this object would cost the
    reader anything. Two kinds of object would not, and both were dominating
    the result: page furniture, and full-bleed imagery, which is placed against
    the edge on purpose. Across a 16-deck corpus 97% of the accusations were
    the former - one deck was charged twice a page for its running footer and
    page number - and they are now recorded as exempt rather than deducted.

    Recognising furniture by position alone turned out to fail on the page
    where it mattered most. Covers are laid out by hand: one deck set its
    footer a quarter inch below the line its body pages held, so five identical
    page numbers were excused and the cover's was reported as the deck's
    defect. `chrome_reason` therefore asks by identity as well as position.

    Identity has a blind spot of its own where a footer is two objects. One
    deck pairs `03 / 15` with a slug that is reworded on every page and
    autosized to fit, so the counter was excused by its text while the slug
    beside it was charged on ten pages; `footer_row` reaches those by asking
    what shares the line the counter already established.

    What survives is text pushed against an edge on one page, which is what a
    reader actually loses.
    """
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    total = 0
    offenders = []
    exempt = []
    for slide in state.get("slides", []):
        row_anchors = footer_row_anchors(slide)
        for shape in _meaningful_shapes(slide, slide_area):
            x, y, w, h = bbox_of(shape)
            gaps = {"left": x, "top": y,
                    "right": sw - (x + w), "bottom": sh - (y + h)}
            floors = {"left": side_in, "right": side_in,
                      "top": top_in, "bottom": bottom_in}
            bad = {edge: round(gap, 3) for edge, gap in gaps.items()
                   if 0 <= gap < floors[edge]}
            total += 1
            if not bad:
                continue
            severity = max((floors[edge] - gaps[edge]) / floors[edge]
                           for edge in bad)
            entry = {
                "slide": slide.get("slide_index"),
                "shape": shape.get("id"),
                "type": shape.get("type"),
                "bbox": [round(v, 3) for v in (x, y, w, h)],
                "edges": bad,
                "severity": round(severity, 4),
                "text": str(shape.get("text") or "")[:80],
            }
            reason = chrome_reason(shape, recurring_pos, recurring_text,
                                    row_anchors)
            if reason:
                entry["exempt_reason"] = reason
            elif _bleeds(shape, gaps):
                entry["exempt_reason"] = "full_bleed"
            if entry.get("exempt_reason"):
                exempt.append(entry)
                continue
            offenders.append(entry)
    tail = {"checked": total, "not_scored": exempt[:20],
            "not_scored_total": len(exempt)}
    if not total:
        return na("safe_content_margins", "没有可检查的内容对象")
    if not offenders:
        message = f"{total} 个内容对象均位于安全区内"
        if exempt:
            message += f"（另有 {len(exempt)} 个页眉页脚/通栏元素贴边，属有意排布，不计分）"
        return ok("safe_content_margins", message, {"offenders": [], **tail})
    weighted = sum(item["severity"] for item in offenders)
    score = max(0.0, 1.0 - weighted / total)
    message = f"{len(offenders)}/{total} 个内容对象过于贴近页面边缘"
    if exempt:
        message += f"；另有 {len(exempt)} 个页眉页脚/通栏元素贴边，不计分"
    return partial(
        "safe_content_margins", score, message,
        {"offenders": offenders[:50],
         "margins_in": {"side": side_in, "top": top_in,
                        "bottom": bottom_in}, **tail},
    )


@checker("shapes_per_slide_max", category=CAT,
         default_level="should", default_weight=0.5)
def shapes_per_slide_max(state: dict, n: int = 36, hard: int = 50) -> CheckResult:
    """Hint when a slide contains many independently editable content objects.

    This is object *count*, which `content_density_balance` cannot see: it
    measures the fraction of the page covered with ink, and thirty small cards
    tiled across a slide can sit comfortably inside its density band while being
    impossible to take in. The two are separate quantities about the same page,
    so neither owns the other's measurement.

    `n` is not a design rule or proof of a visual defect. It is a low-weight
    structural-complexity reminder set from what
    decks actually do. Across 1331 slides the median page carries 15 objects and
    p75 is 21, so the widely quoted limit of 25 charges 12.8% of all pages -
    far too ordinary to be called a defect. p95 is 31, but a 31-object page is
    still a normal card grid once icon and label are counted separately, so
    the bound sits a little above that at 36. The weight is low because the
    count alone never establishes that the page is bad, only that it is worth
    looking at.
    """
    limit = max(1, int(n))
    hard_limit = max(limit + 1, int(hard))
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    page_scores, offenders = [], []
    for slide in state.get("slides", []):
        shapes = _meaningful_shapes(slide, slide_area)
        if not shapes:
            continue
        count = len(shapes)
        if count <= limit:
            page_scores.append(1.0)
            continue
        score = max(0.0, 1.0 - (count - limit) / (hard_limit - limit))
        page_scores.append(score)
        offenders.append({
            "slide": int(slide.get("slide_index", 0)),
            "shapes": count,
            "limit": limit,
            "score": round(score, 4),
        })
    if not page_scores:
        return na("shapes_per_slide_max", "没有可计数的内容对象")
    score = sum(page_scores) / len(page_scores)
    evidence = {"pages_checked": len(page_scores), "limit": limit,
                "offenders": sorted(offenders, key=lambda o: -o["shapes"])[:50]}
    if not offenders:
        return ok("shapes_per_slide_max",
                  f"{len(page_scores)} 页独立内容对象数量均未达到复杂度提醒线（{limit} 个）",
                  evidence)
    worst = max(o["shapes"] for o in offenders)
    return partial("shapes_per_slide_max", score,
                   f"{len(offenders)}/{len(page_scores)} 页独立内容对象偏多；"
                   f"最多一页 {worst} 个。对象数反映编辑结构复杂度，"
                   "请结合页面预览确认是否需要合并或精简",
                   evidence)


def _union_rate(boxes: list[tuple[float, float, float, float]],
                width: float, height: float, grid: int = 80) -> float:
    occupied = bytearray(grid * grid)
    for x, y, w, h in boxes:
        x0 = max(0, min(grid, int(x / width * grid)))
        y0 = max(0, min(grid, int(y / height * grid)))
        x1 = max(0, min(grid, int((x + w) / width * grid + 0.999)))
        y1 = max(0, min(grid, int((y + h) / height * grid + 0.999)))
        for row in range(y0, y1):
            start = row * grid + x0
            occupied[start:row * grid + x1] = b"\x01" * max(0, x1 - x0)
    return sum(occupied) / len(occupied)


def _slide_density_metrics(shapes: list[dict], sw: float,
                           sh: float) -> tuple[float, float, float, float, int]:
    boxes = [bbox_of(shape) for shape in shapes]
    density = _union_rate(boxes, sw, sh)
    areas = [max(0.0, box[2]) * max(0.0, box[3]) for box in boxes]
    area_sum = sum(areas) or 1.0
    cx = sum((box[0] + box[2] / 2) * area
             for box, area in zip(boxes, areas)) / area_sum / sw
    cy = sum((box[1] + box[3] / 2) * area
             for box, area in zip(boxes, areas)) / area_sum / sh
    center_offset = ((cx - 0.5) ** 2 + (cy - 0.5) ** 2) ** 0.5
    text_frames = sum(1 for shape in shapes if (shape.get("text") or "").strip())
    return density, cx, cy, center_offset, text_frames


def _density_and_center_score(density: float, center_offset: float,
                              min_density: float, max_density: float,
                              max_center_offset: float) -> tuple[float, str]:
    if density < min_density:
        density_score = max(0.0, density / min_density)
        reason = "内容过少"
    elif density > max_density:
        density_score = max(0.0, (1.0 - density) / (1.0 - max_density))
        reason = "内容过满"
    else:
        density_score = 1.0
        reason = "页面视觉重心明显偏移"
    center_score = (
        1.0 if center_offset <= max_center_offset
        else max(0.0, 1.0 - (center_offset - max_center_offset) / 0.25)
    )
    return min(density_score, center_score), reason


@checker("content_density_balance", category=CAT,
         default_level="should", default_weight=0.75)
def content_density_balance(state: dict,
                            min_density: float = 0.12,
                            max_density: float = 0.88,
                            max_center_offset: float = 0.22,
                            exempt_sparse_last_slide: bool = True,
                            terminal_max_text_frames: int = 4) -> CheckResult:
    """Flag clear density/visual-centre outliers, except a sparse closing page.

    A deliberately sparse final statement is a presentation role, not an
    under-filled content slide.  The exemption is intentionally narrow: it
    applies only to the actual last slide, only when density is below the lower
    bound, and only when no more than four meaningful text frames remain.
    Dense, off-centre or content-heavy final slides stay in scope.
    """
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    try:
        slide_count = int(state.get("deck", {}).get("slide_count"))
    except (TypeError, ValueError):
        slide_count = 0
    last_slide = slide_count - 1 if slide_count > 1 else None
    page_scores = []
    offenders = []
    exempted = []
    for slide in state.get("slides", []):
        shapes = _meaningful_shapes(slide, slide_area)
        if not shapes:
            continue
        density, cx, cy, center_offset, text_frames = _slide_density_metrics(
            shapes, sw, sh
        )
        sparse_closing = bool(
            exempt_sparse_last_slide
            and last_slide is not None
            and slide.get("slide_index") == last_slide
            and density < min_density
            and text_frames <= terminal_max_text_frames
        )
        if sparse_closing:
            page_scores.append(1.0)
            exempted.append({
                "slide": slide.get("slide_index"),
                "density": round(density, 4),
                "text_frames": text_frames,
                "reason": "稀疏结尾页",
            })
            continue

        page_score, reason = _density_and_center_score(
            density, center_offset, min_density, max_density, max_center_offset
        )
        page_scores.append(page_score)
        if page_score < 0.999:
            offenders.append({
                "slide": slide.get("slide_index"),
                "density": round(density, 4),
                "center": [round(cx, 4), round(cy, 4)],
                "center_offset": round(center_offset, 4),
                "score": round(page_score, 4),
                "reason": reason,
            })
    if not page_scores:
        return na("content_density_balance", "没有足够的可见内容测量密度和重心")
    score = sum(page_scores) / len(page_scores)
    if not offenders:
        return ok("content_density_balance",
                  f"{len(page_scores)} 页内容密度与视觉重心均无明显极端值",
                  {"pages_checked": len(page_scores),
                   "exempted_terminal_slides": exempted})
    return CheckResult(
        "content_density_balance", score >= 0.80, score,
        message=(f"{len(offenders)}/{len(page_scores)} 页存在密度或重心偏移，"
                 "已作为低权重信号交给视觉复核"),
        evidence={"pages_checked": len(page_scores),
                  "offenders": offenders[:50],
                  "exempted_terminal_slides": exempted,
                  "thresholds": {"density": [min_density, max_density],
                                 "max_center_offset": max_center_offset,
                                 "terminal_max_text_frames": terminal_max_text_frames}},
    )
