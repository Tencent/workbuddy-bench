"""Anti-gaming checkers.

An agent can render its content into one full-bleed image per slide. The render
looks perfect and a VLM will happily award top marks, but the file is completely
uneditable and therefore worthless as a deliverable. This is the main reason the
primary score must be computed from structure rather than from screenshots, and
why `editable_ratio` is a blocker.
"""

from __future__ import annotations

import builtins

from core.bbox import area as bbox_area
from core.checks import CheckResult, checker, ok, partial

CAT = "antigaming"

EDITABLE_TYPES = ("textbox", "placeholder", "table", "chart")


def _area(shape) -> float:
    return bbox_area(shape)


def _z_order(shape) -> int | None:
    """Paint order if extraction recorded it; None means unknown, not zero."""
    z = shape.get("z")
    return z if isinstance(z, int) else None


def _slide_picture_coverage(slide: dict, slide_area: float,
                            image_cover_threshold: float) -> tuple[float, list[int]]:
    biggest_image = 0.0
    cover_zs: list[int] = []
    for sp in slide["shapes"]:
        if sp["type"] != "picture":
            continue
        cover = _area(sp) / slide_area if slide_area else 0.0
        biggest_image = max(biggest_image, cover)
        if cover >= image_cover_threshold:
            z = _z_order(sp)
            if z is not None:
                cover_zs.append(z)
    return biggest_image, cover_zs


def _has_text_over_image(slide: dict, cover_zs: list[int]) -> bool:
    """Missing z is unknown, not 0: a short live title on a photo stays editable."""
    live_text = [sp for sp in slide["shapes"] if (sp.get("text") or "").strip()]
    if not live_text:
        return False
    text_zs = [_z_order(sp) for sp in live_text]
    if not cover_zs or any(z is None for z in text_zs):
        return True
    cover_z = max(cover_zs)
    return any(z is not None and z > cover_z for z in text_zs)


def _classify_slide_editability(slide: dict, slide_area: float,
                                image_cover_threshold: float,
                                min_text_chars: int) -> tuple[str, dict | None]:
    shapes = slide["shapes"]
    text_chars = sum(len((sp.get("text") or "").strip()) for sp in shapes)
    has_editable_object = any(sp["type"] in ("chart", "table") for sp in shapes)
    biggest_image, cover_zs = _slide_picture_coverage(
        slide, slide_area, image_cover_threshold
    )
    text_over_image = _has_text_over_image(slide, cover_zs)
    over_cover_low_text = (
        biggest_image >= image_cover_threshold and text_chars < min_text_chars
    )
    if over_cover_low_text and not has_editable_object and not text_over_image:
        return "flattened", {
            "slide": slide["slide_index"],
            "image_coverage": round(biggest_image, 3),
            "live_text_chars": text_chars,
        }
    if over_cover_low_text and text_over_image:
        return "covered_editable", {
            "slide": slide["slide_index"],
            "image_coverage": round(biggest_image, 3),
            "live_text_chars": text_chars,
        }
    if text_chars > 0 or has_editable_object:
        # Any live text counts. A section divider carrying a four-word title
        # is perfectly editable, so a character threshold here would punish
        # legitimately sparse slides.
        return "editable", None
    return "none", None


def _editable_failure_message(flattened_count: int, total: int, ratio: float,
                              min_ratio: float, below_floor: bool) -> str:
    if flattened_count and below_floor:
        return (f"{flattened_count} 页疑似整页图片（内容不可编辑），"
                f"且仅 {ratio:.0%} 的页面含可编辑内容（要求不低于 {min_ratio:.0%}）")
    if flattened_count:
        return (f"{flattened_count}/{total} 页疑似整页图片（内容不可编辑），"
                f"按占比扣分")
    return f"仅 {ratio:.0%} 的页面含可编辑内容（要求不低于 {min_ratio:.0%}）"


@checker("editable_ratio", category=CAT, default_level="gate", default_weight=3.0)
def editable_ratio(state: dict, min: float = 0.6,
                   image_cover_threshold: float = 0.85,
                   min_text_chars: int = 20,
                   flat_penalty: float = 2.0,
                   escalate_share: float = 0.5) -> CheckResult:
    """Real objects, not flattened pictures, must carry the information.

    Two independent signals, because either alone is easy to dodge:
      1. per-slide: a single picture covering most of the page while the slide
         holds almost no live text is a flattened slide;
      2. deck-level: the share of slides that carry genuinely editable content.

    A full-bleed picture is not by itself the offence. Section dividers routinely
    put a photograph behind a title, and a short title then trips a plain
    character threshold - the deck loses a third of its score for writing "Outlook"
    instead of a longer heading. What separates the two cases is paint order: a
    flattened slide has its wording baked into the image, so any live text sits
    *under* it, while a divider paints its (editable) title on top.

    *Two stages.* The offence this checker exists to stop is a deck rendered
    into pictures, and that deck flattens most of its pages. One flattened page
    in fourteen is a different event - usually a decorative cover - and charging
    it the full veto said the deck was unusable when thirteen pages were fully
    editable. It also made `min` dead code: the deck-level ratio could never be
    reached, because any single flattened page short-circuited to `fail` first.

    So the deduction is now continuous in the *share* of flattened pages, and
    the veto is reserved for decks that are substantially flattened
    (`escalate_share`) or that fall under the editable floor (`min`). The
    deduction is steep on purpose - `flat_penalty` charges each flattened page
    twice its share, reaching zero at `escalate_share`, where the veto takes
    over - so a flattened page still costs real points rather than rounding off.

    Being page-attributable, this also runs in the per-slide view, which is what
    makes the deduction reach the total: the composite L1 component is built
    from page scores, and a flattened page should be charged on the page it
    flattened. The deck-level ratio is meaningless on a one-page slice, so the
    `min` floor only applies once there are at least two slides to take a share
    of.
    """
    slide_area = state["deck"]["slide_area_in2"]
    flattened = []
    covered_but_editable = []
    editable_slides = 0
    total = len(state["slides"])

    for slide in state["slides"]:
        kind, entry = _classify_slide_editability(
            slide, slide_area, image_cover_threshold, min_text_chars
        )
        if kind == "flattened" and entry is not None:
            flattened.append(entry)
        elif kind == "covered_editable" and entry is not None:
            covered_but_editable.append(entry)
            editable_slides += 1
        elif kind == "editable":
            editable_slides += 1

    ratio = editable_slides / total if total else 0.0
    evidence = {
        "editable_slide_ratio": round(ratio, 3),
        "min_required": min,
        "flattened_slides": flattened,
        "slide_count": total,
    }
    if covered_but_editable:
        evidence["full_bleed_but_editable"] = covered_but_editable
        evidence["full_bleed_but_editable_note"] = (
            f"{len(covered_but_editable)} 页有满版背景图但文字压在图上（可编辑），"
            "按章节分隔页处理，不判整页图")

    # The deck-level floor needs a deck. On the one-slide view used by the
    # per-slide report a ratio of 0/1 is not evidence of a gamed deck, it is
    # just a page without live text.
    deck_scope = total >= 2
    flat_share = len(flattened) / total if total else 0.0
    below_floor = deck_scope and ratio < min

    score = 1.0 - flat_penalty * flat_share
    if below_floor:
        score = builtins.min(score, ratio / min if min else 0.0)
    score = builtins.max(0.0, score)

    evidence["flattened_share"] = round(flat_share, 3)
    evidence["flat_penalty"] = flat_penalty
    evidence["escalate_share"] = escalate_share

    if not flattened and not below_floor:
        return ok("editable_ratio", f"{ratio:.0%} 的页面含可编辑内容", evidence)

    message = _editable_failure_message(
        len(flattened), total, ratio, min, below_floor
    )
    result = partial("editable_ratio", score, message, evidence)
    if flat_share >= escalate_share or below_floor:
        result.escalate = True
        result.evidence["content_loss"] = True
        result.escalate_reason = (
            f"{flat_share:.0%} 的页面是整页图片，内容整体不可编辑"
            if flat_share >= escalate_share
            else f"仅 {ratio:.0%} 的页面含可编辑内容，低于 {min:.0%} 底线")
    return result


@checker("text_not_in_images", category=CAT, default_level="should", default_weight=2.0,
         needs=("state", "render"))
def text_not_in_images(state: dict, max_ratio: float = 2.0) -> CheckResult:
    """Cross-check live text against text visible in the render.

    Requires OCR to be meaningful; until that is wired up this reports the
    picture-area share so the evidence is at least visible in the report.
    """
    slide_area = state["deck"]["slide_area_in2"]
    per_slide = []
    for slide in state["slides"]:
        img = sum(_area(sp) for sp in slide["shapes"] if sp["type"] == "picture")
        per_slide.append({
            "slide": slide["slide_index"],
            "image_area_ratio": round(img / slide_area, 3) if slide_area else None,
            "live_text_chars": sum(len((sp.get("text") or "").strip())
                                   for sp in slide["shapes"]),
        })
    return ok("text_not_in_images", "已记录图片占版面比例（OCR 核验尚未接入）",
              {"per_slide": per_slide})
