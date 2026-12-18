"""Deterministic visual-craft checks.

These detect authored anti-patterns (padding bars, stacked edge stripes,
plate-on-plate collisions, empty text frames). They are structural enough to
reuse the L1 registry, but they describe craft rather than lost content, so
defaults.py routes them into L1-S.
"""

from __future__ import annotations

import re
import unicodedata
from statistics import median

from core.bbox import bbox_of, intersection_area, text_content_bbox
from core.checks import CheckResult, checker, na, ok, partial
from .chrome import (
    chrome_reason,
    footer_row_anchors,
    recurring_positions,
    recurring_text_keys,
)
from .geometry import (
    _card_under,
    _connector_glyphs_only,
    _last_run_size_pt,
    _scenery_tiles,
    _matching_text_plate,
    _measured_text_ink_bbox,
)
from .occlusion import opaque_intersection_area, soft_picture_decoration
from .bar_chart_contacts import bar_chart_contacts

CAT = "geometry"


def _area(shape: dict) -> float:
    _, _, w, h = bbox_of(shape)
    return max(0.0, w) * max(0.0, h)


def _has_text(shape: dict) -> bool:
    return bool((shape.get("text") or "").strip())


def _is_fill(shape: dict) -> bool:
    kind = str(shape.get("type") or "")
    if kind in ("picture", "chart", "table"):
        return True
    fill = shape.get("fill") or {}
    return bool(fill.get("hex") or fill.get("type"))


def _near_footer(shape: dict, slide_h: float) -> bool:
    _x, y, _w, h = bbox_of(shape)
    return y >= slide_h * 0.90 and h <= 40.0 / 96.0


def _slide_number_shapes(slide: dict) -> list[dict]:
    out = []
    for shape in slide.get("shapes") or []:
        text = shape.get("text") or ""
        if _has_text(shape) and any(ch.isdigit() for ch in text):
            out.append(shape)
    return out


def _bare_wide_bar_box(
    shape: dict, slide_w: float, slide_h: float,
    min_width_share: float, max_height_in: float,
) -> tuple[float, float, float, float] | None:
    if str(shape.get("type") or "") in ("group", "connector"):
        return None
    if not _is_fill(shape) or _has_text(shape):
        return None
    x, y, w, h = bbox_of(shape)
    if w < min_width_share * slide_w or h > max_height_in or h <= 6.0 / 96.0:
        return None
    if y <= 120.0 / 96.0 or y + h >= slide_h - 60.0 / 96.0:
        return None
    return x, y, w, h


def _bar_has_nearby_number(bar_cy: float, numbers: list[dict]) -> bool:
    for num in numbers:
        _, ny, _, nh = bbox_of(num)
        if abs(ny + nh / 2.0 - bar_cy) < 42.0 / 96.0:
            return True
    return False


@checker("bare_wide_bar", category=CAT, default_level="should", default_weight=1.0)
def bare_wide_bar(state: dict, min_width_share: float = 0.40,
                  max_height_in: float = 50.0 / 96.0) -> CheckResult:
    """A wide, short, wordless fill used to pad coverage is a craft defect."""
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        numbers = _slide_number_shapes(slide)
        for shape in slide.get("shapes") or []:
            box = _bare_wide_bar_box(
                shape, sw, sh, min_width_share, max_height_in,
            )
            if box is None:
                continue
            x, y, w, h = box
            total += 1
            if _bar_has_nearby_number(y + h / 2.0, numbers):
                continue
            offenders.append({
                "slide": slide.get("slide_index"),
                "shape": shape.get("id"),
                "bbox": [round(x, 3), round(y, 3), round(w, 3), round(h, 3)],
            })
    n_slides = max(1, len(state.get("slides") or []))
    if not total and not offenders:
        return na("bare_wide_bar", "没有可检查的宽填充条")
    if not offenders:
        return ok("bare_wide_bar", "未发现无字宽条凑留白")
    scored_slides = {item["slide"] for item in offenders}
    score = max(0.0, 1.0 - len(scored_slides) / n_slides)
    return partial(
        "bare_wide_bar", score,
        f"{len(offenders)} 处无字宽条，像是为了凑覆盖而不是承载内容",
        {"offenders": offenders[:20]},
    )


def _edge_decor_bar_side(
    shape: dict, slide_w: float, slide_h: float,
    thin_in: float, long_share: float,
) -> str | None:
    if not _is_fill(shape) or _has_text(shape):
        return None
    x, y, w, h = bbox_of(shape)
    if min(w, h) > thin_in or min(w, h) <= 6.0 / 96.0:
        return None
    if w >= h:
        if w < long_share * slide_w:
            return None
        if y <= 60.0 / 96.0:
            return "top"
        if y + h >= slide_h - 60.0 / 96.0:
            return "bottom"
        return None
    if h < long_share * slide_h:
        return None
    if x <= 60.0 / 96.0:
        return "left"
    if x + w >= slide_w - 60.0 / 96.0:
        return "right"
    return None


@checker("edge_decor_bars", category=CAT, default_level="should", default_weight=1.0)
def edge_decor_bars(state: dict, thin_in: float = 50.0 / 96.0,
                    long_share: float = 0.60) -> CheckResult:
    """More than one slide edge wearing a padding stripe is a craft defect."""
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    offenders = []
    for slide in state.get("slides") or []:
        edges: dict[str, list] = {"top": [], "bottom": [], "left": [], "right": []}
        for shape in slide.get("shapes") or []:
            side = _edge_decor_bar_side(shape, sw, sh, thin_in, long_share)
            if side is not None:
                edges[side].append(shape.get("id"))
        active = {side: names for side, names in edges.items() if names}
        if len(active) >= 2:
            offenders.append({
                "slide": slide.get("slide_index"),
                "edges": sorted(active),
                "shapes": [name for names in active.values() for name in names],
            })
    n_slides = max(1, len(state.get("slides") or []))
    if not offenders:
        return ok("edge_decor_bars", "未发现多边贴边装饰条")
    score = max(0.0, 1.0 - len(offenders) / n_slides)
    return partial(
        "edge_decor_bars", score,
        f"{len(offenders)} 页在超过一条边上使用贴边装饰条凑留白",
        {"offenders": offenders[:20]},
    )


def _inline_text_cards(slide: dict, slide_area: float) -> list[dict]:
    out = []
    for shape in slide.get("shapes") or []:
        if shape.get("type") not in ("shape", "textbox") or shape.get("group_id"):
            continue
        if not _has_text(shape) or not _painted_content_plate(shape):
            continue
        if min(bbox_of(shape)[2:]) >= .15 and _area(shape) < .25 * slide_area:
            out.append(shape)
    return out


def _is_unfilled_background_card(card: dict) -> bool:
    fill_type = str((card.get("fill") or {}).get("type") or "").upper()
    return fill_type.startswith("BACKGROUND")


def _prepare_slide_fill_scene(
    slide: dict, slide_area: float, slide_size: tuple[float, float],
    min_area_share: float, background_regions: list[dict],
    unfilled_frames: list[dict],
) -> dict:
    slide_idx = slide.get("slide_index")
    cards = [
        card for card in _content_cards(slide, slide_area, min_area_share)
        if not _corner_bleed_plate(card, slide_size)
    ]
    inline = _inline_text_cards(slide, slide_area)
    inline_ids = {str(c.get("id")) for c in inline}
    cards.extend(inline)
    unfilled = [c for c in cards if _is_unfilled_background_card(c)]
    unfilled_frames.extend(
        {"slide": slide_idx, "shape": c.get("id")} for c in unfilled
    )
    cards.extend(_placed_pictures(slide, slide_area, slide_size, min_area_share))
    owners = _card_owners(cards)
    cards_by_id = {str(c.get("id")): c for c in cards}
    cards = [c for c in cards if c not in unfilled]
    backgrounds = _edge_background_regions(slide, cards, slide_size)
    background_regions.extend(
        {
            "slide": slide_idx,
            "shape": shape_id,
            "reason": "贴边通栏底层背景；除明确角落页码外，内容均由独立上层卡片承载",
        }
        for shape_id in sorted(backgrounds)
    )
    cards = [card for card in cards if str(card.get("id")) not in backgrounds]
    scenery = _scenery_tiles(slide, slide_size=slide_size)
    if scenery:
        background_regions.extend(
            {
                "slide": slide_idx,
                "shape": c.get("id"),
                "reason": "大型无文字绘图组（插画场景）的组成色块",
            }
            for c in cards if str(c.get("id")) in scenery
        )
        cards = [card for card in cards if str(card.get("id")) not in scenery]
    return {
        "cards": cards,
        "inline_ids": inline_ids,
        "owners": owners,
        "cards_by_id": cards_by_id,
        "canvases": _illustration_canvases(slide, cards),
        "bridges": _bridging_plaques(cards, slide),
    }


def _eligible_fill_peer_pair(
    first: dict, second: dict, first_id: str, second_id: str,
    inline_ids: set[str], owners: dict[str, str],
) -> bool:
    if first_id in inline_ids or second_id in inline_ids:
        if not (
            first_id in inline_ids
            and second_id in inline_ids
            and _aligned_text_card_peers(first, second)
        ):
            return False
    if owners.get(first_id) == second_id or owners.get(second_id) == first_id:
        return False
    return owners.get(first_id) == owners.get(second_id)


def _surface_composite_reason(
    first: dict, second: dict, slide: dict,
    common_parent: dict | None, with_picture: bool,
) -> str | None:
    if (with_picture and common_parent is not None
            and _framed_picture_caption(first, second, common_parent)):
        return "同一容器内沿底边通栏的图片说明条"
    if _shared_surface_layers(first, second, slide):
        return "完全内嵌、共享上层内容的底衬/边框层"
    if _offset_shadow_plate(first, second, slide):
        return "同尺寸小幅错位的硬投影底板"
    if _card_layers(first, second, slide):
        return "四边对齐（≤11pt）的同一卡片边框/卡面/投影层"
    if with_picture and _picture_caption_band(first, second, slide):
        return "与配图左右齐边、压住配图底边的图片说明条"
    return None


def _cutout_or_canvas_disposition(
    first: dict, second: dict, slide: dict,
    canvases: list[dict], with_picture: bool,
) -> tuple[bool, str | None]:
    if _is_cutout(first) and _is_cutout(second):
        return True, "透明抠图元素叠放（外接框相交不代表像素相交）"
    if with_picture and _ornament_cutout_layer(first, second, slide):
        return True, "透明抠图装饰与卡片叠放，未遮挡卡片内容"
    if with_picture and _seated_picture_pair(first, second):
        return True, None
    for canvas in canvases:
        if _inside(first, canvas) and _inside(second, canvas):
            return True, f"插画场景 {canvas.get('id')} 内部的图层"
    return False, None


def _classify_fill_pair(
    first: dict, second: dict, slide: dict,
    scene: dict, slide_size: tuple[float, float],
) -> tuple[bool, bool, str | None]:
    first_id, second_id = str(first.get("id")), str(second.get("id"))
    owners = scene["owners"]
    if not _eligible_fill_peer_pair(
        first, second, first_id, second_id, scene["inline_ids"], owners,
    ):
        return True, False, None
    if frozenset((first_id, second_id)) in scene["bridges"]:
        return True, False, "居中压在两侧对称面板内缘上的标题牌，未遮挡面板内容"
    if _cutout_over_artwork(first, second, slide):
        return True, False, "带透明背景的抠图叠放在画面上，未盖住文字，属拼贴构图"
    with_picture = "picture" in (
        str(first.get("type") or ""), str(second.get("type") or ""),
    )
    if with_picture and (
        _is_page_region(first, slide_size) or _is_page_region(second, slide_size)
    ):
        return True, with_picture, None
    common_parent = scene["cards_by_id"].get(owners.get(first_id))
    reason = _surface_composite_reason(
        first, second, slide, common_parent, with_picture,
    )
    if reason is not None:
        return True, with_picture, reason
    skip, reason = _cutout_or_canvas_disposition(
        first, second, slide, scene["canvases"], with_picture,
    )
    return skip, with_picture, reason


def _pair_fill_overlap_hit(
    slide_index: int | None, first: dict, second: dict, with_picture: bool,
    iou_threshold: float, edge_crossing_share: float,
    edge_span_threshold: float, edge_depth_pt: float, seated_share: float,
) -> dict | None:
    inter = intersection_area(first, second)
    smaller = min(_area(first), _area(second))
    if inter <= 0 or smaller <= 0:
        return None
    share = inter / smaller
    if with_picture and share >= seated_share:
        return None
    fx, fy, fw, fh = bbox_of(first)
    sx, sy, sw_box, sh_box = bbox_of(second)
    overlap_w = max(0.0, min(fx + fw, sx + sw_box) - max(fx, sx))
    overlap_h = max(0.0, min(fy + fh, sy + sh_box) - max(fy, sy))
    edge_depth_in = min(overlap_w, overlap_h)
    edge_span = max(
        overlap_w / max(1e-9, min(fw, sw_box)),
        overlap_h / max(1e-9, min(fh, sh_box)),
    )
    boundary_crossing = bool(
        share >= edge_crossing_share
        and edge_depth_in * 72.0 > edge_depth_pt
        and edge_span >= edge_span_threshold
    )
    if share < iou_threshold and not boundary_crossing:
        return None
    if share >= 0.98 and _same_box(first, second):
        return None
    subject = "配图与卡片" if with_picture else "同级内容卡片"
    reason = (
        f"{subject}边界互相穿插"
        if boundary_crossing and share < iou_threshold
        else f"{subject}互相压叠"
    )
    return {
        "slide": slide_index,
        "shapes": [first.get("id"), second.get("id")],
        "types": [first.get("type"), second.get("type")],
        "overlap_share": round(share, 4),
        "overlap_depth_pt": round(edge_depth_in * 72.0, 1),
        "edge_span": round(edge_span, 4),
        "reason": reason,
    }


def _evaluate_slide_fill_pairs(
    slide: dict, scene: dict, slide_size: tuple[float, float],
    thresholds: tuple[float, float, float, float, float],
    composite_layers: list[dict], offenders: list[dict],
    affected: set[tuple[int, str]],
) -> int:
    cards = scene["cards"]
    slide_idx = slide.get("slide_index")
    slide_num = int(slide_idx or 0)
    iou_th, cross_share, span_th, depth_pt, seated_sh = thresholds
    pairs = 0
    for i, first in enumerate(cards):
        for second in cards[i + 1:]:
            first_id, second_id = str(first.get("id")), str(second.get("id"))
            skip, with_picture, comp_reason = _classify_fill_pair(
                first, second, slide, scene, slide_size,
            )
            if comp_reason is not None:
                composite_layers.append({
                    "slide": slide_idx,
                    "shapes": [first_id, second_id],
                    "reason": comp_reason,
                })
            if skip:
                continue
            pairs += 1
            hit = _pair_fill_overlap_hit(
                slide_idx, first, second, with_picture,
                iou_th, cross_share, span_th, depth_pt, seated_sh,
            )
            if hit is None:
                continue
            affected.add((slide_num, first_id))
            affected.add((slide_num, second_id))
            offenders.append(hit)
    return pairs


@checker("fill_overlap", category=CAT, default_level="should", default_weight=1.0)
def fill_overlap(state: dict, iou_threshold: float = 0.15,
                 min_area_share: float = 0.02,
                 edge_crossing_share: float = 0.04,
                 edge_span_threshold: float = 0.50,
                 edge_depth_pt: float = 2.0,
                 seated_share: float = 0.90) -> CheckResult:
    """Peer content cards must not collide with each other."""
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    slide_size = (sw, sh)
    thresholds = (
        iou_threshold, edge_crossing_share,
        edge_span_threshold, edge_depth_pt, seated_share,
    )
    offenders: list[dict] = []
    pairs = 0
    total_cards = 0
    background_regions: list[dict] = []
    composite_layers: list[dict] = []
    unfilled_frames: list[dict] = []
    affected: set[tuple[int, str]] = set()
    for slide in state.get("slides") or []:
        scene = _prepare_slide_fill_scene(
            slide, slide_area, slide_size, min_area_share,
            background_regions, unfilled_frames,
        )
        cards = scene["cards"]
        total_cards += len(cards)
        pairs += _evaluate_slide_fill_pairs(
            slide, scene, slide_size, thresholds,
            composite_layers, offenders, affected,
        )
        slide_num = int(slide.get("slide_index") or 0)
        for hit in bar_chart_contacts(slide, cards):
            offenders.append(hit)
            pairs += 1
            total_cards += len(hit["bar_shapes"])
            affected.update((slide_num, name) for name in hit["shapes"])
    evidence = {
        "background_regions": background_regions,
        "unfilled_frames": unfilled_frames,
        "composite_layers": composite_layers,
        "pairs_compared": pairs,
        "cards_compared": total_cards,
        "affected_cards": len(affected),
    }
    if not pairs:
        result = na("fill_overlap", "没有可比较的同级卡片与配图")
        result.evidence = evidence
        return result
    if not offenders:
        return ok("fill_overlap", f"已比较 {pairs} 对同级卡片与配图，无明显互压", evidence)
    score = max(0.0, 1.0 - len(affected) / max(1, total_cards))
    return partial(
        "fill_overlap", score,
        f"{len(offenders)} 对同级卡片与配图互相压叠（涉及 {len(affected)} 个对象）",
        {"offenders": offenders, **evidence},
    )


CARD_GEOMETRIES = {
    "preset:rect", "preset:roundRect", "preset:round1Rect",
    "preset:round2SameRect", "preset:round2DiagRect",
}


def _aligned_text_card_peers(first: dict, second: dict) -> bool:
    """Aligned independent labels, excluding near-coincident layers/badges."""
    _x, y, _w, h = bbox_of(first)
    _qx, qy, _qw, qh = bbox_of(second)
    eps = 1.0 / 72.0
    row = abs(y - qy) <= eps and abs(h - qh) <= eps
    if not row:
        return False
    if str(first.get("text") or "").strip() == str(second.get("text") or "").strip():
        return False
    if (first.get("geometry") == second.get("geometry") == "preset:rect"
            and first.get("fill") == second.get("fill")
            and not any((shape.get("line") or {}).get("hex")
                        for shape in (first, second))):
        return False
    return intersection_area(first, second) < .8 * min(_area(first), _area(second))


def _same_box(first: dict, second: dict, tolerance_in: float = 1.0 / 96.0) -> bool:
    return all(abs(float(a) - float(b)) <= tolerance_in
               for a, b in zip(bbox_of(first), bbox_of(second)))


def _carries_content(plate: dict, slide: dict) -> bool:
    """A card is a plate with independently visible content layered above."""
    plate_z = int(plate.get("z") or 0)
    for other in slide.get("shapes") or []:
        if other is plate or int(other.get("z") or 0) <= plate_z:
            continue
        if not ((other.get("text") or "").strip()
                or str(other.get("type") or "") in ("picture", "chart", "table")):
            continue
        other_area = _area(other)
        if (other_area > 0
                and intersection_area(plate, other) >= 0.50 * other_area):
            return True
    return False


def _is_page_region(shape: dict, slide_size: tuple[float, float],
                    span_share: float = 0.98) -> bool:
    """A band or panel that spans the page, i.e. a layout region, not a card."""
    slide_w, slide_h = slide_size
    _x, _y, width, height = bbox_of(shape)
    return (width >= span_share * slide_w or height >= span_share * slide_h)


def _painted_content_plate(shape: dict) -> bool:
    """An opaque authored surface, rather than an unfilled text-frame box."""
    if (str(shape.get("geometry") or "") not in CARD_GEOMETRIES
            or abs(float(shape.get("rotation") or 0)) > .001
            or shape.get("group_id") is not None):
        return False
    fill = shape.get("fill") or {}
    kind = str(fill.get("type") or "").lower()
    if not (fill.get("hex") or "solid" in kind or "gradient" in kind):
        return False
    alpha = fill.get("alpha")
    return alpha is None or float(alpha) >= 0.85


def _is_unoutlined_region_plate(region: dict) -> bool:
    if str(region.get("type") or "") != "shape" or _has_text(region):
        return False
    if (region.get("group_id") is not None
            or abs(float(region.get("rotation") or 0)) > .001):
        return False
    if not _painted_content_plate(region):
        return False
    line = region.get("line") or {}
    if float(line.get("width_pt") or 0) <= 0:
        return True
    alpha = line.get("alpha")
    return alpha is not None and float(alpha) <= .05


def _spans_slide_edge(
    region: dict, slide_size: tuple[float, float], tolerance: float,
) -> bool:
    slide_w, slide_h = slide_size
    x, y, w, h = bbox_of(region)
    spans_width = x <= tolerance and x + w >= slide_w - tolerance
    spans_height = y <= tolerance and y + h >= slide_h - tolerance
    touch_v = y <= tolerance or y + h >= slide_h - tolerance
    touch_h = x <= tolerance or x + w >= slide_w - tolerance
    return (spans_width and touch_v) or (spans_height and touch_h)


def _region_below_all_peers(
    region: dict, region_z: int, cards: list[dict],
) -> bool:
    has_peer = False
    for card in cards:
        if card is region or intersection_area(region, card) <= 1e-9:
            continue
        if int(card.get("z") or 0) <= region_z:
            return False
        has_peer = True
    return has_peer


def _payload_supported_by_plate(
    content: dict, content_z: int, region_z: int,
    box: tuple, area: float, plates: list[dict],
) -> bool:
    for plate in plates:
        plate_z = int(plate.get("z") or 0)
        if not region_z < plate_z <= content_z:
            continue
        if plate is not content and plate_z >= content_z:
            continue
        if intersection_area(plate, box) >= .98 * area:
            return True
    return False


def _region_has_direct_content(
    region: dict, region_z: int, payloads: list[dict],
    plates: list[dict], slide: dict, slide_size: tuple[float, float],
) -> bool:
    for content in payloads:
        content_z = int(content.get("z") or 0)
        if (content_z <= region_z
                or _small_corner_page_number(content, slide, slide_size)):
            continue
        box = text_content_bbox(content) if _has_text(content) else None
        if box is None:
            box = bbox_of(content)
        area = max(0.0, box[2]) * max(0.0, box[3])
        if area <= 0 or intersection_area(region, box) <= 1e-9:
            continue
        if not _payload_supported_by_plate(
            content, content_z, region_z, box, area, plates,
        ):
            return True
    return False


def _edge_background_regions(slide: dict, cards: list[dict],
                             slide_size: tuple[float, float]) -> set[str]:
    """Recognize only unoutlined, edge-spanning backdrops with no direct content."""
    tolerance = 2.0 / 72.0
    shapes = slide.get("shapes") or []
    plates = [shape for shape in shapes if _painted_content_plate(shape)]
    payloads = [
        shape for shape in shapes
        if _has_text(shape)
        or str(shape.get("type") or "") in ("picture", "chart", "table")
    ]
    backgrounds: set[str] = set()
    for region in cards:
        if not _is_unoutlined_region_plate(region):
            continue
        if not _spans_slide_edge(region, slide_size, tolerance):
            continue
        region_z = int(region.get("z") or 0)
        if not _region_below_all_peers(region, region_z, cards):
            continue
        if not _region_has_direct_content(
            region, region_z, payloads, plates, slide, slide_size,
        ):
            backgrounds.add(str(region.get("id")))
    return backgrounds


def _small_corner_page_number(shape: dict, slide: dict,
                              slide_size: tuple[float, float]) -> bool:
    """Exclude only tiny numeric corner furniture equal to this page's number.

    No general footer/near-edge exemption: prose, dates, metric values and
    section numerals remain content. This uses the original slide index, which
    also survives a per-slide scoring view.
    """
    text = str(shape.get("text") or "").strip()
    if not re.fullmatch(r"[0-9]{1,3}", text):
        return False
    if slide.get("slide_index") is None or int(text) != int(slide["slide_index"]) + 1:
        return False
    x, y, w, h = bbox_of(shape)
    sw, sh = slide_size
    sizes = [float(size) for size in shape.get("font_sizes_pt") or []]
    for paragraph in shape.get("paragraphs") or []:
        if paragraph.get("font_pt"):
            sizes.append(float(paragraph["font_pt"]))
        sizes.extend(float(run["size_pt"]) for run in paragraph.get("runs") or []
                     if run.get("size_pt"))
    return bool(sizes and max(sizes) <= 10.0 and w <= .6 and h <= .25
                and y >= .95 * sh and (x + w <= .1 * sw or x >= .9 * sw))


def _placed_pictures(slide: dict, slide_area: float,
                     slide_size: tuple[float, float],
                     min_area_share: float = 0.01) -> list[dict]:
    """Discrete images placed on the page, excluding page-spanning artwork.

    A photo occupies the same layout role as a card and collides with one the
    same way, but it is not a filled autoshape so ``_content_cards`` never saw
    it. Artwork that runs the full height or width of the page is a backdrop or
    a split-screen half; whatever is laid over it is composition, and the deck
    that reads as a defect is the one where a discrete, inset photo and a
    discrete, inset card fight for the same rectangle.
    """
    out = []
    for shape in slide.get("shapes") or []:
        if str(shape.get("type") or "") != "picture":
            continue
        if soft_picture_decoration(shape):
            continue
        share = _area(shape) / max(slide_area, 1e-9)
        if share < min_area_share or share >= 0.85:
            continue
        if _is_page_region(shape, slide_size):
            continue
        out.append(shape)
    return out


def _cutout_over_artwork(first: dict, second: dict, slide: dict,
                         max_text_cover: float = 0.02) -> bool:
    pass
    for picture, other in ((first, second), (second, first)):
        if not _is_cutout(picture) or picture.get("rotation"):
            continue
        pic_z, other_z = int(picture.get("z") or 0), int(other.get("z") or 0)
        if pic_z <= other_z:
            continue
        for content in slide.get("shapes") or []:
            if content is picture or not _has_text(content):
                continue
            if not other_z <= int(content.get("z") or 0) < pic_z:
                continue
            box = text_content_bbox(content) or bbox_of(content)
            area = max(0.0, box[2]) * max(0.0, box[3])
            if area <= 0 or intersection_area(other, box) <= 1e-9:
                continue
            if opaque_intersection_area(box, picture) > max_text_cover * area:
                return False
        return True
    return False


def _corner_bleed_plate(shape: dict, slide_size: tuple[float, float],
                        min_out_in: float = 0.05) -> bool:
    pass
    if str(shape.get("type") or "") != "shape" or _has_text(shape):
        return False
    slide_w, slide_h = slide_size
    x, y, w, h = bbox_of(shape)
    out = (-x, -y, x + w - slide_w, y + h - slide_h)
    return sum(value > min_out_in for value in out) >= 2


def _content_cards(slide: dict, slide_area: float,
                   min_area_share: float = 0.01) -> list[dict]:
    cards = []
    for shape in slide.get("shapes") or []:
        if str(shape.get("type") or "") != "shape" or _has_text(shape):
            continue
        if str(shape.get("geometry") or "") not in CARD_GEOMETRIES:
            continue
        if not _is_fill(shape):
            continue
        fill = shape.get("fill") or {}
        try:
            alpha = fill.get("alpha")
            if alpha is not None and float(alpha) < 0.85:
                continue
        except (TypeError, ValueError):
            continue
        share = _area(shape) / max(slide_area, 1e-9)
        if share < min_area_share or share >= 0.85:
            continue
        if not _carries_content(shape, slide):
            continue
        cards.append(shape)
    return cards


def _framed_picture_caption(first: dict, second: dict, parent: dict) -> bool:
    """A full-width footer on a shared frame is an authored image caption.

    Require containment, common owner (caller), foreground z-order, and exact
    alignment to the parent's bottom/side edges. A separate card protruding
    from a photo remains a collision. Text hidden by the band stays covered by
    the independent visual-occlusion checks.
    """
    picture, band = (first, second) if first.get("type") == "picture" else (second, first)
    if picture.get("type") != "picture" or band.get("type") != "shape":
        return False
    if int(band.get("z") or 0) <= int(picture.get("z") or 0):
        return False
    if any(s.get("rotation") or s.get("group_id") for s in (picture, band, parent)):
        return False
    px, py, pw, ph = bbox_of(parent)
    bx, by, bw, bh = bbox_of(band)
    ix, iy, iw, ih = bbox_of(picture)
    eps = .5 / 72.0
    return bool(ph > 0 and 0 < bh <= .25 * ph
                and abs(bx-px) <= eps and abs(bx+bw-px-pw) <= eps
                and abs(by+bh-py-ph) <= eps
                and ix >= px-eps and iy >= py-eps
                and ix+iw <= px+pw+eps and iy+ih <= py+ph+eps)


def _is_cutout(shape: dict, max_opaque_share: float = 0.75) -> bool:
    """A measured transparent PNG cut-out whose bbox is mostly empty pixels.

    Images without alpha evidence are never cut-outs: the bbox of an opaque
    photo is its painted area and must keep colliding like a card.
    """
    if shape.get("type") != "picture":
        return False
    alpha = (shape.get("image") or {}).get("alpha") or {}
    share = alpha.get("opaque_share")
    return isinstance(share, (int, float)) and 0 <= share <= max_opaque_share


def _is_payload_shape(shape: dict) -> bool:
    return _has_text(shape) or shape.get("type") in ("picture", "chart", "table")


def _payload_box_and_area(
    shape: dict,
) -> tuple[tuple[float, float, float, float], float]:
    box = (text_content_bbox(shape) if _has_text(shape) else None) or bbox_of(shape)
    return box, max(0.0, box[2]) * max(0.0, box[3])


def _cutout_covers_card_content(
    picture: dict, card: dict, pic_z: int, card_z: int,
    slide: dict, max_content_cover: float,
) -> bool:
    for content in slide.get("shapes") or []:
        if content is picture or content is card or not _is_payload_shape(content):
            continue
        if not card_z < int(content.get("z") or 0) < pic_z:
            continue
        box, area = _payload_box_and_area(content)
        if area <= 0 or intersection_area(card, box) < 0.5 * area:
            continue
        if opaque_intersection_area(box, picture) > max_content_cover * area:
            return True
    return False


def _ornament_cutout_layer(first: dict, second: dict, slide: dict,
                           max_hidden_share: float = 0.50,
                           max_content_cover: float = 0.02) -> bool:
    """A transparent cut-out ornament layered with a card is composition."""
    picture, card = (
        (first, second) if first.get("type") == "picture" else (second, first)
    )
    if picture.get("type") != "picture" or card.get("type") != "shape":
        return False
    if not _is_cutout(picture) or picture.get("rotation"):
        return False
    pic_z, card_z = int(picture.get("z") or 0), int(card.get("z") or 0)
    ink = opaque_intersection_area(bbox_of(picture), picture)
    if ink <= 0:
        return True
    if pic_z < card_z:
        return opaque_intersection_area(bbox_of(card), picture) <= max_hidden_share * ink
    return not _cutout_covers_card_content(
        picture, card, pic_z, card_z, slide, max_content_cover,
    )


def _covers_content(upper: dict, lower: dict, slide: dict,
                    max_cover: float = 0.02) -> bool:
    """Whether ``upper`` paints over any payload carried by ``lower``."""
    low_z, up_z = int(lower.get("z") or 0), int(upper.get("z") or 0)
    for content in slide.get("shapes") or []:
        if content is upper or content is lower or not _is_payload_shape(content):
            continue
        if not low_z < int(content.get("z") or 0) < up_z:
            continue
        box, area = _payload_box_and_area(content)
        if area <= 0 or intersection_area(lower, box) < 0.5 * area:
            continue
        if intersection_area(upper, box) > max_cover * area:
            return True
    return False


def _unrotated_flat_shapes(cards: list[dict]) -> list[dict]:
    return [
        c for c in cards
        if c.get("type") == "shape"
        and not c.get("rotation")
        and c.get("group_id") is None
    ]


def _is_mirrored_bridge_pair(
    upper: dict, ux: float, uw: float,
    left: dict, right: dict, slide: dict,
    tolerance_in: float, max_depth_share: float,
) -> bool:
    (lx, ly, lw, lh), (rx, ry, rw, rh) = bbox_of(left), bbox_of(right)
    if lx > rx:
        left, right = right, left
        (lx, ly, lw, lh), (rx, ry, rw, rh) = (rx, ry, rw, rh), (lx, ly, lw, lh)
    centre = ux + uw / 2.0
    mid_x = (lx + lw / 2.0 + rx + rw / 2.0) / 2.0
    mirrored = (
        abs(lw - rw) <= tolerance_in
        and abs(lh - rh) <= tolerance_in
        and abs(ly - ry) <= tolerance_in
        and abs(mid_x - centre) <= tolerance_in
    )
    if not mirrored:
        return False
    left_depth = lx + lw - ux
    right_depth = ux + uw - rx
    shallow_tuck = (
        0 < left_depth <= max_depth_share * lw
        and 0 < right_depth <= max_depth_share * rw
        and abs(left_depth - right_depth) <= tolerance_in
    )
    if not shallow_tuck:
        return False
    return not (
        _covers_content(upper, left, slide)
        or _covers_content(upper, right, slide)
    )


def _bridging_plaques(cards: list[dict], slide: dict,
                      tolerance_in: float = 0.05,
                      max_depth_share: float = 0.25) -> set[frozenset]:
    """A centred plaque laid over the inner edges of two mirrored side panels."""
    out: set[frozenset] = set()
    shapes = _unrotated_flat_shapes(cards)
    for upper in shapes:
        ux, _uy, uw, _uh = bbox_of(upper)
        uz = int(upper.get("z") or 0)
        lowers = [
            c for c in shapes
            if c is not upper
            and int(c.get("z") or 0) < uz
            and intersection_area(upper, c) > 0
        ]
        for i, left in enumerate(lowers):
            for right in lowers[i + 1:]:
                if _is_mirrored_bridge_pair(
                    upper, ux, uw, left, right, slide,
                    tolerance_in, max_depth_share,
                ):
                    out.add(frozenset((str(upper.get("id")), str(left.get("id")))))
                    out.add(frozenset((str(upper.get("id")), str(right.get("id")))))
    return out


def _picture_seated_overflow(picture: dict, card: dict,
                             tolerance_in: float) -> tuple[str, float] | None:
    pass
    if picture.get("type") != "picture" or card.get("type") != "shape":
        return None
    if picture.get("rotation") or card.get("rotation"):
        return None
    px, py, pw, ph = bbox_of(card)
    cx, cy, cw, ch = bbox_of(picture)
    overflow = {
        "left": px - cx, "right": cx + cw - (px + pw),
        "top": py - cy, "bottom": cy + ch - (py + ph),
    }
    out = [(edge, value) for edge, value in overflow.items() if value > tolerance_in]
    if intersection_area(card, picture) < 0.5 * max(_area(picture), 1e-9):
        return None
    if len(out) == 1:
        return out[0]
    # Two edges out is a picture nudged off a same-size backing plate. That is


    # it was rejudged as overflow.
    if not out:
        return _rounded_corner_leak(picture, card)
    return None


#: PowerPoint's default roundRect adjustment: corner radius as a share of the
#: shorter side. The extract does not record per-shape adjustments.
_ROUND_RECT_DEFAULT_RADIUS = 0.16667
#: How far a square corner must stand past the arc to be seen: 2-4pt leaks


_CORNER_LEAK_MIN_IN = 6.0 / 72.0


def _rounded_corner_leak(picture: dict, card: dict) -> tuple[str, float] | None:
    pass
    if card.get("geometry") != "preset:roundRect" or picture.get("geometry") not in (None, "preset:rect"):
        return None
    if _is_cutout(picture) or _area(picture) < 0.6 * _area(card):
        return None
    px, py, pw, ph = bbox_of(card)
    cx, cy, cw, ch = bbox_of(picture)
    r = _ROUND_RECT_DEFAULT_RADIUS * min(pw, ph)
    worst = 0.0
    for x, y, ox, oy in ((cx, cy, px + r, py + r), (cx + cw, cy, px + pw - r, py + r),
                         (cx, cy + ch, px + r, py + ph - r), (cx + cw, cy + ch, px + pw - r, py + ph - r)):
        # Only a corner inside the arc's quadrant can leave through the arc.
        if (x - ox) * (cx + cw / 2 - ox) > 0 or (y - oy) * (cy + ch / 2 - oy) > 0:
            continue
        worst = max(worst, ((x - ox) ** 2 + (y - oy) ** 2) ** 0.5 - r)
    if worst <= _CORNER_LEAK_MIN_IN:
        return None
    return "corner", worst


_SEATED_PICTURE_TOLERANCE_IN = 2.0 / 72.0


def _seated_picture_pair(first: dict, second: dict) -> bool:
    """Picture drawn above the card it starts in; reported as overflow.

    A transparent chart export qualifies only when its painted pixels (not
    just its bbox) leave the card by more than the tolerance, so a cut-out
    whose empty margin crosses an edge stays a composition question.
    """
    picture, card = (first, second) if first.get("type") == "picture" else (second, first)
    if int(picture.get("z") or 0) <= int(card.get("z") or 0):
        return False
    if soft_picture_decoration(picture):
        return False
    seat = _picture_seated_overflow(picture, card, _SEATED_PICTURE_TOLERANCE_IN)
    if seat is None:
        return False
    if not _is_cutout(picture):
        return True

    # transparent chart export filling its card is the card's payload.
    if _area(picture) < 0.5 * _area(card):
        return False
    edge, _value = seat
    px, py, pw, ph = bbox_of(card)
    cx, cy, cw, ch = bbox_of(picture)
    t = _SEATED_PICTURE_TOLERANCE_IN
    outside = {
        "left": (cx, cy, max(0.0, px - t - cx), ch),
        "right": (px + pw + t, cy, max(0.0, cx + cw - (px + pw + t)), ch),
        "top": (cx, cy, cw, max(0.0, py - t - cy)),
        "bottom": (cx, py + ph + t, cw, max(0.0, cy + ch - (py + ph + t))),
    }[edge]
    if outside[2] <= 0 or outside[3] <= 0:
        return False
    ink = opaque_intersection_area(bbox_of(picture), picture)
    return ink > 0 and opaque_intersection_area(outside, picture) > 0.02 * ink


def _caption_band_geometry_ok(
    picture: dict, band: dict, max_height_share: float,
) -> bool:
    ix, iy, iw, ih = bbox_of(picture)
    bx, by, bw, bh = bbox_of(band)
    eps = .5 / 72.0
    aligned = abs(bx - ix) <= eps and abs(bx + bw - ix - iw) <= eps
    on_bottom = iy + .5 * ih <= by < iy + ih and by + bh >= iy + ih - eps
    if not (ih > 0 and aligned and on_bottom):
        return False
    return min(bh, iy + ih - by) <= max_height_share * ih


def _band_carries_caption_text(band: dict, slide: dict) -> bool:
    band_z = int(band.get("z") or 0)
    for shape in slide.get("shapes") or []:
        if (
            _has_text(shape)
            and int(shape.get("z") or 0) > band_z
            and _inside(shape, band, .9)
        ):
            return True
    return False


def _picture_caption_band(first: dict, second: dict, slide: dict,
                          max_height_share: float = 0.35) -> bool:
    """A text band laid flush across a photo's bottom edge, without a frame."""
    picture, band = (
        (first, second) if first.get("type") == "picture" else (second, first)
    )
    if picture.get("type") != "picture" or band.get("type") != "shape":
        return False
    if _is_cutout(picture) or int(band.get("z") or 0) <= int(picture.get("z") or 0):
        return False
    if picture.get("rotation") or picture.get("group_id"):
        return False
    if band.get("rotation") or band.get("group_id"):
        return False
    if not _caption_band_geometry_ok(picture, band, max_height_share):
        return False
    return _band_carries_caption_text(band, slide)


def _inside(child: dict, parent: dict, share: float = 0.80) -> bool:
    area = _area(child)
    return area > 0 and intersection_area(child, parent) >= share * area


def _illustration_canvases(slide: dict, cards: list[dict],
                           min_cutouts: int = 3, max_text_chars: int = 24) -> list[dict]:
    """Painted panels that hold a picture assembled from shapes and cut-outs.

    A stage or sign-in-wall concept is drawn from overlapping rectangles and
    transparent PNGs on one plate; its layers are artwork, not peer cards.
    The panel must contain several measured cut-outs and at most one short
    label, so an icon card with real body text never qualifies.
    """
    shapes = slide.get("shapes") or []
    out = []
    for panel in cards:
        if panel.get("type") != "shape":
            continue
        z = int(panel.get("z") or 0)
        above = [s for s in shapes if s is not panel and int(s.get("z") or 0) > z
                 and _inside(s, panel)]
        cutouts = sum(1 for s in above if _is_cutout(s))
        texts = [s for s in above if _has_text(s)]
        chars = sum(len((s.get("text") or "").strip()) for s in texts)
        if cutouts >= min_cutouts and len(texts) <= 1 and chars <= max_text_chars:
            out.append(panel)
    return out


def _ordered_painted_plate_pair(
    first: dict, second: dict,
) -> tuple[dict, dict, int, int] | None:
    for shape in (first, second):
        if shape.get("type") != "shape" or not _painted_content_plate(shape):
            return None
    lower, upper = sorted((first, second), key=lambda s: int(s.get("z") or 0))
    low_z, high_z = int(lower.get("z") or 0), int(upper.get("z") or 0)
    if low_z >= high_z:
        return None
    return lower, upper, low_z, high_z


def _box_within(
    inner: tuple[float, float, float, float],
    outer: tuple[float, float, float, float],
    eps: float = 1e-4,
) -> bool:
    lx, ly, lw, lh = outer
    ux, uy, uw, uh = inner
    return (
        ux >= lx - eps
        and uy >= ly - eps
        and ux + uw <= lx + lw + eps
        and uy + uh <= ly + lh + eps
    )


def _shared_surface_layers(first: dict, second: dict, slide: dict) -> bool:
    """Two painted layers of one card, with no independently covered payload."""
    ordered = _ordered_painted_plate_pair(first, second)
    if ordered is None:
        return False
    lower, upper, low_z, high_z = ordered
    if not _box_within(bbox_of(upper), bbox_of(lower)):
        return False
    shared = 0
    for content in slide.get("shapes") or []:
        if not _is_payload_shape(content) or int(content.get("z") or 0) <= low_z:
            continue
        box, area = _payload_box_and_area(content)
        if not area or intersection_area(lower, box) < .5 * area:
            continue
        if (int(content.get("z") or 0) <= high_z
                or intersection_area(upper, box) < .98 * area):
            return False
        shared += 1
    return shared > 0


def _offset_shadow_geometry_ok(
    lower: dict, upper: dict, max_offset_in: float, size_tolerance_in: float,
) -> bool:
    lx, ly, lw, lh = bbox_of(lower)
    ux, uy, uw, uh = bbox_of(upper)
    if abs(lw - uw) > size_tolerance_in or abs(lh - uh) > size_tolerance_in:
        return False
    dx, dy = abs(lx - ux), abs(ly - uy)
    return dx <= max_offset_in and dy <= max_offset_in and (dx + dy) > 1e-4


def _offset_shadow_plate(first: dict, second: dict, slide: dict,
                         max_offset_in: float = 0.25,
                         size_tolerance_in: float = 0.02) -> bool:
    ordered = _ordered_painted_plate_pair(first, second)
    if ordered is None:
        return False
    lower, upper, low_z, high_z = ordered
    if not _offset_shadow_geometry_ok(
        lower, upper, max_offset_in, size_tolerance_in,
    ):
        return False
    for content in slide.get("shapes") or []:
        if content is lower or content is upper or not _is_payload_shape(content):
            continue
        if not low_z < int(content.get("z") or 0) <= high_z:
            continue
        box, area = _payload_box_and_area(content)
        if area and intersection_area(lower, box) >= .5 * area:
            return False
    return True


def _is_unrotated_card_shape(shape: dict) -> bool:
    return (
        str(shape.get("type") or "") == "shape"
        and str(shape.get("geometry") or "") in CARD_GEOMETRIES
        and abs(float(shape.get("rotation") or 0)) <= .001
    )


def _has_intervening_payload(
    lower: dict, upper: dict, low_z: int, high_z: int, slide: dict,
) -> bool:
    for content in slide.get("shapes") or []:
        if content is lower or content is upper or not _is_payload_shape(content):
            continue
        if not low_z < int(content.get("z") or 0) < high_z:
            continue
        box, area = _payload_box_and_area(content)
        if area and intersection_area(lower, box) >= .5 * area:
            return True
    return False


def _card_layers(first: dict, second: dict, slide: dict,
                 max_edge_in: float = 0.15) -> bool:
    if not (_is_unrotated_card_shape(first) and _is_unrotated_card_shape(second)):
        return False
    lower, upper = sorted((first, second), key=lambda s: int(s.get("z") or 0))
    low_z, high_z = int(lower.get("z") or 0), int(upper.get("z") or 0)
    if low_z >= high_z or _has_text(lower):
        return False
    lx, ly, lw, lh = bbox_of(lower)
    ux, uy, uw, uh = bbox_of(upper)
    edge_delta = max(
        abs(lx - ux), abs(ly - uy),
        abs(lx + lw - ux - uw), abs(ly + lh - uy - uh),
    )
    if edge_delta > max_edge_in:
        return False
    return not _has_intervening_payload(lower, upper, low_z, high_z, slide)


def _card_owners(cards: list[dict], min_inside_share: float = 0.80) -> dict[str, str]:
    """Infer the nearest lower-z card that owns each mostly-inside card."""
    owners: dict[str, str] = {}
    for child in cards:
        child_area = _area(child)
        if child_area <= 0:
            continue
        cx, cy, cw, ch = bbox_of(child)
        center_x, center_y = cx + cw / 2.0, cy + ch / 2.0
        candidates = []
        for parent in cards:
            if parent is child or int(parent.get("z") or 0) >= int(child.get("z") or 0):
                continue
            parent_area = _area(parent)
            if parent_area < 1.15 * child_area:
                continue
            px, py, pw, ph = bbox_of(parent)
            if not (px <= center_x <= px + pw and py <= center_y <= py + ph):
                continue
            inside = intersection_area(parent, child) / child_area
            if inside >= min_inside_share:
                candidates.append((parent_area, parent))
        if candidates:
            owners[str(child.get("id"))] = str(min(candidates, key=lambda x: x[0])[1].get("id"))
    return owners


def _eligible_text_card_parent(
    child: dict, parent: dict, slide_size: tuple[float, float], eps: float,
) -> bool:
    if int(parent.get("z") or 0) >= int(child.get("z") or 0):
        return False
    if not _painted_content_plate(parent) or _is_page_region(parent, slide_size):
        return False
    if _area(parent) < 2.0 * _area(child) or intersection_area(parent, child) <= 0:
        return False
    return not _box_within(bbox_of(child), bbox_of(parent), eps)


def _aligned_text_card_sibling_inside(
    child: dict, peer: dict, parent: dict, eps: float,
) -> bool:
    if peer is child or int(peer.get("z") or 0) <= int(parent.get("z") or 0):
        return False
    if not _box_within(bbox_of(peer), bbox_of(parent), eps):
        return False
    x, y, w, h = bbox_of(child)
    qx, qy, qw, qh = bbox_of(peer)
    if abs(h - qh) > eps:
        return False
    max_h = max(h, qh)
    row = (
        abs(y - qy) <= eps
        and (child.get("fill") or {}) == (peer.get("fill") or {})
        and min(abs(x - (qx + qw)), abs(qx - (x + w))) <= max_h
    )
    column = (
        abs(x - qx) <= eps
        and abs(w - qw) <= eps
        and min(abs(y - (qy + qh)), abs(qy - (y + h))) <= max_h
    )
    return row or column


def _repeated_text_card_parent(child: dict, labels: list[dict],
                               cards: list[dict], slide_size: tuple[float, float],
                               tolerance_in: float) -> dict | None:
    """Recover a row/column label's owner even after its centre leaves it."""
    candidates = [
        parent for parent in cards
        if _eligible_text_card_parent(child, parent, slide_size, tolerance_in)
        and any(
            _aligned_text_card_sibling_inside(child, peer, parent, tolerance_in)
            for peer in labels
        )
    ]
    return min(candidates, key=_area) if candidates else None


def _page_frame(shape: dict, slide_area: float,
                min_area_share: float = 0.40) -> bool:
    """An unpainted outline enclosing most of the page: a border, not a card."""
    kind = str((shape.get("fill") or {}).get("type") or "").upper()
    unpainted = (not kind or kind.startswith("BACKGROUND")
                 or kind.startswith("NONE"))
    return bool(unpainted and slide_area > 0
                and _area(shape) >= min_area_share * slide_area)


def _recover_text_card_owners(
    slide: dict, cards: list[dict], by_id: dict[str, dict],
    owners: dict[str, str], slide_area: float,
    slide_size: tuple[float, float], min_area_floor: float, tolerance_in: float,
) -> None:
    text_cards = [
        shape for shape in slide.get("shapes") or []
        if shape.get("type") in ("shape", "textbox")
        and _has_text(shape)
        and _painted_content_plate(shape)
        and _area(shape) >= min_area_floor * slide_area
        and not _is_page_region(shape, slide_size)
    ]
    for child in text_cards:
        parent = _repeated_text_card_parent(
            child, text_cards, cards, slide_size, tolerance_in,
        )
        if parent is not None:
            child_id = str(child.get("id"))
            by_id[child_id] = child
            owners[child_id] = str(parent.get("id"))


def _best_overflow_parent(
    child: dict, cards: list[dict], current_parent_area: float,
    slide_size: tuple[float, float], tolerance_in: float,
) -> dict | None:
    child_area = _area(child)
    cx, cy, cw, ch = bbox_of(child)
    center_x, center_y = cx + cw / 2.0, cy + ch / 2.0
    child_z = int(child.get("z") or 0)
    candidates = []
    for parent in cards:
        if parent is child or int(parent.get("z") or 0) >= child_z:
            continue
        parent_area = _area(parent)
        if (parent_area < 2.0 * child_area
                or parent_area >= current_parent_area
                or _is_page_region(parent, slide_size)):
            continue
        px, py, pw, ph = bbox_of(parent)
        if not (px <= center_x <= px + pw and py <= center_y <= py + ph):
            continue
        if intersection_area(parent, child) / child_area < 0.50:
            continue
        if not _box_within((cx, cy, cw, ch), (px, py, pw, ph), tolerance_in):
            candidates.append((parent_area, parent))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def _recover_overflowing_owners(
    overflow_candidates: list[dict], cards: list[dict],
    by_id: dict[str, dict], owners: dict[str, str],
    slide_size: tuple[float, float], tolerance_in: float,
) -> None:
    for child in overflow_candidates:
        if _area(child) <= 0:
            continue
        child_id = str(child.get("id"))
        current_parent = by_id.get(owners.get(child_id, ""))
        current_area = (
            _area(current_parent) if current_parent is not None else float("inf")
        )
        parent = _best_overflow_parent(
            child, cards, current_area, slide_size, tolerance_in,
        )
        if parent is not None:
            owners[child_id] = str(parent.get("id"))


def _inside_other_canvas(
    parent: dict, child: dict, canvases: list[dict],
) -> bool:
    return any(
        canvas is not parent and _inside(parent, canvas) and _inside(child, canvas)
        for canvas in canvases
    )


def _exempt_nested_card_pair(
    slide: dict, parent: dict, child: dict,
    parent_id: str, child_id: str, slide_size: tuple[float, float],
    slide_area: float, canvases: list[dict], scenery: set[str],
) -> bool:
    if _inside_other_canvas(parent, child, canvases):
        return True
    if _is_page_region(parent, slide_size) or _page_frame(parent, slide_area):
        return True
    if _card_layers(parent, child, slide):
        return True
    return parent_id in scenery or child_id in scenery


def _card_overflow_offender(
    slide_index: int | None, parent_id: str, child_id: str,
    parent: dict, child: dict, tolerance_in: float,
) -> dict | None:
    px, py, pw, ph = bbox_of(parent)
    cx, cy, cw, ch = bbox_of(child)
    overflow = {
        "left": max(0.0, px - cx),
        "right": max(0.0, cx + cw - (px + pw)),
        "top": max(0.0, py - cy),
        "bottom": max(0.0, cy + ch - (py + ph)),
    }
    bad = {edge: value for edge, value in overflow.items() if value > tolerance_in}
    if not bad:
        return None
    max_edge, max_over = max(bad.items(), key=lambda item: item[1])
    inside = intersection_area(parent, child) / max(_area(child), 1e-9)
    return {
        "slide": slide_index,
        "shapes": [parent_id, child_id],
        "parent": parent_id,
        "child": child_id,
        "inside_share": round(inside, 4),
        "overflow_edges_pt": {
            edge: round(value * 72.0, 1) for edge, value in bad.items()
        },
        "overflow_edge": max_edge,
        "overflow_pt": round(max_over * 72.0, 1),
        "reason": "子卡片越出父卡片边界",
    }


def _seated_picture_overflow_offenders(
    slide: dict, cards: list[dict], canvases: list[dict],
    slide_size: tuple[float, float],
) -> list[dict]:
    hits = []
    for picture in slide.get("shapes") or []:
        if picture.get("type") != "picture":
            continue
        seats = [
            card for card in cards
            if _seated_picture_pair(picture, card)
            and not _is_page_region(card, slide_size)
            and not _inside_other_canvas(card, picture, canvases)
        ]
        if not seats:
            continue
        card = min(seats, key=_area)
        edge, value = _picture_seated_overflow(
            picture, card, _SEATED_PICTURE_TOLERANCE_IN,
        )
        inside = intersection_area(card, picture) / max(_area(picture), 1e-9)
        hits.append({
            "slide": slide.get("slide_index"),
            "shapes": [str(card.get("id")), str(picture.get("id"))],
            "parent": str(card.get("id")),
            "child": str(picture.get("id")),
            "inside_share": round(inside, 4),
            "overflow_edges_pt": {edge: round(value * 72.0, 1)},
            "overflow_edge": edge,
            "overflow_pt": round(value * 72.0, 1),
            "reason": "配图越出所在卡片边界",
        })
    return hits


@checker("nested_card_overflow", category=CAT, default_level="must",
         default_weight=1.0)
def nested_card_overflow(state: dict, tolerance_pt: float = 2.0,
                         min_inside_share: float = 0.80,
                         min_child_area_share: float = 0.01) -> CheckResult:
    """A child content card must stay inside its inferred parent card."""
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_size = (sw, sh)
    slide_area = sw * sh
    tolerance_in = float(tolerance_pt) / 72.0
    min_floor = min(min_child_area_share, 0.003)
    offenders = []
    total_nested = 0
    for slide in state.get("slides") or []:
        cards = _content_cards(slide, slide_area, min_child_area_share)
        overflow_candidates = _content_cards(slide, slide_area, min_floor)
        by_id = {str(card.get("id")): card for card in overflow_candidates}
        owners = _card_owners(cards, min_inside_share)
        _recover_text_card_owners(
            slide, cards, by_id, owners, slide_area,
            slide_size, min_floor, tolerance_in,
        )
        _recover_overflowing_owners(
            overflow_candidates, cards, by_id, owners, slide_size, tolerance_in,
        )
        canvases = _illustration_canvases(slide, cards)
        scenery = _scenery_tiles(slide, slide_size=slide_size)
        total_nested += len(owners)
        for child_id, parent_id in owners.items():
            child, parent = by_id[child_id], by_id[parent_id]
            if _exempt_nested_card_pair(
                slide, parent, child, parent_id, child_id,
                slide_size, slide_area, canvases, scenery,
            ):
                continue
            hit = _card_overflow_offender(
                slide.get("slide_index"), parent_id, child_id,
                parent, child, tolerance_in,
            )
            if hit is not None:
                offenders.append(hit)
        pic_hits = _seated_picture_overflow_offenders(
            slide, cards, canvases, slide_size,
        )
        total_nested += len(pic_hits)
        offenders.extend(pic_hits)
    if not total_nested:
        return na("nested_card_overflow", "没有可确认父子关系的内容卡片")
    if not offenders:
        return ok("nested_card_overflow",
                  f"已检查 {total_nested} 个嵌套内容卡片，均位于父卡片内")
    score = max(0.0, 1.0 - len(offenders) / total_nested)
    worst = max(offenders, key=lambda item: item["overflow_pt"])
    return partial(
        "nested_card_overflow", score,
        f"{len(offenders)}/{total_nested} 个子卡片越出父卡片"
        f"（最多 {worst['overflow_pt']:.1f}pt，第 {worst['slide'] + 1} 页）",
        {"offenders": offenders, "nested_cards": total_nested,
         "tolerance_pt": tolerance_pt,
         "min_inside_share": min_inside_share},
    )


def _is_plain_rect_shape(shape: dict) -> bool:
    return (
        str(shape.get("geometry", "")) in ("preset:rect", "rect", "preset:roundRect")
        and not shape.get("rotation")
        and not shape.get("group_id")
    )


def _parent_align_tolerance_in(parent: dict) -> float:
    try:
        stroke_in = float(((parent.get("line") or {}).get("width_pt")) or 0.0) / 72.0
    except (TypeError, ValueError):
        stroke_in = 0.0
    return 0.5 / 72.0 + max(0.0, min(stroke_in, 3.0 / 72.0))


def _rect_flush_tile(
    aligned: list[bool], gaps: tuple[float, float, float, float],
    cw: float, ch: float, pw: float, ph: float, min_padding_in: float,
) -> bool:
    if (aligned[0] or aligned[1]) and (aligned[2] or aligned[3]):
        return True
    if (aligned[0] and aligned[1]) or (aligned[2] and aligned[3]):
        return True
    return cw >= 0.85 * pw and ch >= 0.85 * ph and max(gaps) < min_padding_in


def _intentional_edge_band(parent: dict, child: dict,
                           min_padding_in: float) -> bool:
    """Exclude authored header/footer bands and side rails from padding taste."""
    px, py, pw, ph = bbox_of(parent)
    cx, cy, cw, ch = bbox_of(child)
    gaps = (cx - px, px + pw - (cx + cw), cy - py, py + ph - (cy + ch))
    if _is_plain_rect_shape(parent) and _is_plain_rect_shape(child):
        align_tol = _parent_align_tolerance_in(parent)
        aligned = [abs(gap) <= align_tol for gap in gaps]
        if _rect_flush_tile(aligned, gaps, cw, ch, pw, ph, min_padding_in):
            return True
    horizontal_band = (
        cw >= 0.85 * pw and ch <= 0.30 * ph and min(gaps[2], gaps[3]) < min_padding_in
    )
    vertical_band = (
        ch >= 0.85 * ph and cw <= 0.30 * pw and min(gaps[0], gaps[1]) < min_padding_in
    )
    return horizontal_band or vertical_band


#: Gap, in inches, within which a child edge is laid flush on its parent's.
_PARTITION_FLUSH_IN = 0.5 / 72.0


def _partition_band(gaps: dict) -> bool:
    """Child laid flush with both opposite edges of its parent."""
    flush = _PARTITION_FLUSH_IN
    return ((abs(gaps["left"]) <= flush and abs(gaps["right"]) <= flush)
            or (abs(gaps["top"]) <= flush and abs(gaps["bottom"]) <= flush))


@checker("nested_card_padding", category=CAT, default_level="should",
         default_weight=1.0)
def nested_card_padding(state: dict, min_padding_pt: float = 6.0,
                        overflow_tolerance_pt: float = 2.0,
                        min_inside_share: float = 0.80,
                        min_child_area_share: float = 0.01) -> CheckResult:
    """Nested content cards should keep visible breathing room from parents.

    Boundary crossing is a structural L1 defect owned by
    ``nested_card_overflow``. This L1-S check starts only after the child is
    safely inside, then asks whether the remaining inset is visually cramped.
    """
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_area = sw * sh
    min_padding_in = float(min_padding_pt) / 72.0
    overflow_tol = float(overflow_tolerance_pt) / 72.0
    offenders = []
    eligible = 0
    for slide in state.get("slides") or []:
        cards = _content_cards(slide, slide_area, min_child_area_share)
        by_id = {str(card.get("id")): card for card in cards}
        owners = _card_owners(cards, min_inside_share)
        scenery = _scenery_tiles(slide, slide_size=(sw, sh))
        for child_id, parent_id in owners.items():
            child, parent = by_id[child_id], by_id[parent_id]
            px, py, pw, ph = bbox_of(parent)
            cx, cy, cw, ch = bbox_of(child)
            gaps = {
                "left": cx - px,
                "right": px + pw - (cx + cw),
                "top": cy - py,
                "bottom": py + ph - (cy + ch),
            }
            # Let L1 own real boundary failures, including anything beyond its
            # tolerance. Do not duplicate the same geometry problem in L1-S.
            if any(value < -overflow_tol for value in gaps.values()):
                continue
            if _intentional_edge_band(parent, child, min_padding_in):
                continue
            if _card_layers(parent, child, slide):
                continue
            if parent_id in scenery or child_id in scenery:
                continue
            eligible += 1
            # A strip flush with both opposite edges of its parent is a

            # edge to edge across each pixel-art card, rejudged not a
            # defect), not a child card squeezed against them.
            if _partition_band(gaps):
                continue
            tight = {edge: value for edge, value in gaps.items()
                     if -overflow_tol <= value < min_padding_in}
            if not tight:
                continue
            min_edge, min_gap = min(tight.items(), key=lambda item: item[1])
            offenders.append({
                "slide": slide.get("slide_index"),
                "shapes": [parent_id, child_id],
                "parent": parent_id,
                "child": child_id,
                "tight_edges_pt": {edge: round(max(0.0, value) * 72.0, 1)
                                   for edge, value in tight.items()},
                "nearest_edge": min_edge,
                "min_gap_pt": round(max(0.0, min_gap) * 72.0, 1),
                "recommended_padding_pt": float(min_padding_pt),
                "reason": "子卡片距离父卡片边缘过近",
            })
    if not eligible:
        return na("nested_card_padding", "没有可检查内边距的嵌套内容卡片")
    if not offenders:
        return ok("nested_card_padding",
                  f"已检查 {eligible} 个嵌套内容卡片，均保留至少 {min_padding_pt:g}pt 间距")
    score = max(0.0, 1.0 - len(offenders) / eligible)
    worst = min(offenders, key=lambda item: item["min_gap_pt"])
    return partial(
        "nested_card_padding", score,
        f"{len(offenders)}/{eligible} 个嵌套卡片过于贴边"
        f"（最小 {worst['min_gap_pt']:.1f}pt，第 {worst['slide'] + 1} 页；"
        f"建议至少 {min_padding_pt:g}pt）",
        {"offenders": offenders, "nested_cards_checked": eligible,
         "min_padding_pt": min_padding_pt,
         "overflow_tolerance_pt": overflow_tolerance_pt},
    )


def _last_text_size_pt(shape: dict) -> float | None:
    size_pt = None
    for para in shape.get("paragraphs") or []:
        for run in para.get("runs") or []:
            if run.get("size_pt"):
                size_pt = float(run["size_pt"])
        if size_pt is None and para.get("font_pt"):
            size_pt = float(para["font_pt"])
    return size_pt


def _sparse_text_box_ratio(
    shape: dict, slide_h: float, min_height_in: float,
    recurring_pos, recurring_text, row_anchors,
) -> float | None:
    text = (shape.get("text") or "").strip()
    if len(text) <= 2:
        return None
    _x, _y, w, h = bbox_of(shape)
    if h < min_height_in or _near_footer(shape, slide_h):
        return None
    if chrome_reason(shape, recurring_pos, recurring_text, row_anchors):
        return None
    size_pt = _last_text_size_pt(shape)
    if size_pt is not None and size_pt >= 30:
        return None
    if w >= 300.0 / 96.0 and h <= 70.0 / 96.0:
        return None
    measured_box = text_content_bbox(shape)
    if measured_box is None or h <= 0:
        return None
    return float(measured_box[3]) / h


@checker("text_box_sparse", category=CAT, default_level="should", default_weight=1.0)
def text_box_sparse(state: dict, sparse_ratio: float = 0.35,
                    min_height_in: float = 44.0 / 96.0) -> CheckResult:
    """A tall text frame holding very little ink is a craft defect."""
    _sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        row_anchors = footer_row_anchors(slide)
        for shape in slide.get("shapes") or []:
            ratio = _sparse_text_box_ratio(
                shape, sh, min_height_in,
                recurring_pos, recurring_text, row_anchors,
            )
            if ratio is None:
                continue
            total += 1
            if ratio < sparse_ratio:
                text = (shape.get("text") or "").strip()
                offenders.append({
                    "slide": slide.get("slide_index"),
                    "shape": shape.get("id"),
                    "fill_ratio": round(ratio, 4),
                    "text": text[:60],
                })
    if not total:
        return na("text_box_sparse", "没有可检查的文本框填充率")
    if not offenders:
        return ok("text_box_sparse", f"{total} 个文本框文字填充率正常")
    score = max(0.0, 1.0 - len(offenders) / total)
    return partial(
        "text_box_sparse", score,
        f"{len(offenders)}/{total} 个文本框文字过少、框体过大",
        {"offenders": offenders[:20], "sparse_ratio": sparse_ratio},
    )


def _content_box(shape: dict):
    if _has_text(shape):
        return text_content_bbox(shape)
    if str(shape.get("type") or "") in ("picture", "chart", "table"):
        return bbox_of(shape)
    # Icons, badges and authored decorative marks are visible card content too.
    # Ignoring them makes a deliberately illustrated card look text-only and
    # greatly overstates its empty region. Candidate card plates themselves are
    # removed by `_owned_card_content` before this helper is consulted.
    if str(shape.get("type") or "") == "shape" and _is_fill(shape):
        return bbox_of(shape)
    return None


def _union_area(boxes: list[tuple[float, float, float, float]]) -> float:
    """Exact union area for the small axis-aligned rectangle sets on a card."""
    xs = sorted({x for bx in boxes for x in (bx[0], bx[0] + bx[2])})
    total = 0.0
    for left, right in zip(xs, xs[1:]):
        if right <= left:
            continue
        intervals = sorted(
            (y, y + h) for x, y, w, h in boxes
            if w > 0 and h > 0 and x < right and x + w > left
        )
        covered = 0.0
        if intervals:
            start, end = intervals[0]
            for next_start, next_end in intervals[1:]:
                if next_start > end:
                    covered += max(0.0, end - start)
                    start, end = next_start, next_end
                else:
                    end = max(end, next_end)
            covered += max(0.0, end - start)
        total += (right - left) * covered
    return total


def _clip_box(box, outer):
    x, y, w, h = (float(v) for v in box)
    ox, oy, ow, oh = (float(v) for v in outer)
    x0, y0 = max(x, ox), max(y, oy)
    x1, y1 = min(x + w, ox + ow), min(y + h, oy + oh)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1 - x0, y1 - y0


def _owned_card_content(
    slide: dict, cards: list[dict],
) -> dict[str, list[tuple[dict, tuple]]]:
    """Assign visible content to the smallest lower-z card containing it."""
    card_ids = {str(card.get("id")) for card in cards}
    owned = {str(card.get("id")): [] for card in cards}
    for shape in slide.get("shapes") or []:
        if str(shape.get("id")) in card_ids:
            continue
        content_box = _content_box(shape)
        if content_box is None:
            continue
        content_area = max(0.0, content_box[2]) * max(0.0, content_box[3])
        if content_area <= 0:
            continue
        center_x = content_box[0] + content_box[2] / 2.0
        center_y = content_box[1] + content_box[3] / 2.0
        candidates = []
        for card in cards:
            if int(card.get("z") or 0) >= int(shape.get("z") or 0):
                continue
            cx, cy, cw, ch = bbox_of(card)
            if not (cx <= center_x <= cx + cw and cy <= center_y <= cy + ch):
                continue
            inside = intersection_area(content_box, card) / content_area
            if inside >= 0.80:
                candidates.append((_area(card), card))
        if candidates:
            owner = min(candidates, key=lambda item: item[0])[1]
            owned[str(owner.get("id"))].append((shape, content_box))
    return owned


def _max_font_pt(shapes: list[dict]) -> float:
    values = []
    for shape in shapes:
        values.extend(float(v) for v in (shape.get("font_sizes_pt") or [])
                      if isinstance(v, (int, float)))
        for para in shape.get("paragraphs") or []:
            value = para.get("font_pt")
            if isinstance(value, (int, float)):
                values.append(float(value))
            values.extend(float(run["size_pt"])
                          for run in (para.get("runs") or [])
                          if isinstance(run.get("size_pt"), (int, float)))
    return max(values, default=0.0)


def _centered_metric_card(card: dict, content: list[tuple[dict, tuple]],
                          envelope) -> bool:
    """Spare compact centred labels and recognisable numeric KPI cards."""
    shapes = [shape for shape, _box in content]
    compact = "".join(re.sub(r"\s+", "", shape.get("text") or "")
                      for shape in shapes)
    if len(content) > 4 or len(compact) > 80:
        return False
    cx, cy, cw, ch = bbox_of(card)
    ex, ey, ew, eh = envelope
    offset_x = abs((ex + ew / 2.0) - (cx + cw / 2.0)) / max(cw, 1e-9)
    offset_y = abs((ey + eh / 2.0) - (cy + ch / 2.0)) / max(ch, 1e-9)
    compact_centred = (
        _area(card) <= 12.0
        and len(content) <= 3
        and offset_x <= 0.15
        and offset_y <= 0.15
    )
    numeric_kpi = (
        len(content) <= 3
        and len(compact) <= 40
        and _max_font_pt(shapes) >= 24.0
        and bool(re.search(r"\d", compact))
    )
    return compact_centred or numeric_kpi


_RESERVED_SLOT_RE = re.compile(
    r"(?:照片|美照|图片|视频|影像|素材).{0,8}(?:粘贴|放置|上传|插入|占位|区域|区)"
    r"|(?:粘贴|放置|上传|插入).{0,8}(?:照片|美照|图片|视频|影像|素材)"
)


def _reserved_content_slot(content: list[tuple[dict, tuple]]) -> bool:
    """Recognise authored media slots whose blank body is intentional."""
    text = " ".join(str(shape.get("text") or "") for shape, _box in content)
    return bool(_RESERVED_SLOT_RE.search(re.sub(r"\s+", "", text)))


def _vertical_clusters(content: list[tuple[dict, tuple]], join_gap_in: float):
    """Merge nearby vertical ink intervals into meaningful content bands."""
    rows = []
    for shape, box in content:
        x, y, w, h = (float(value) for value in box)
        if w <= 0 or h <= 0:
            continue
        rows.append({
            "x0": x, "y0": y, "x1": x + w, "y1": y + h,
            "shape_ids": [str(shape.get("id"))],
        })
    rows.sort(key=lambda row: (row["y0"], row["y1"], row["x0"]))
    clusters = []
    small_gaps = []
    for row in rows:
        if not clusters:
            clusters.append(row)
            continue
        previous = clusters[-1]
        gap = row["y0"] - previous["y1"]
        if gap <= join_gap_in:
            if gap > 0:
                small_gaps.append(gap)
            previous["x0"] = min(previous["x0"], row["x0"])
            previous["y0"] = min(previous["y0"], row["y0"])
            previous["x1"] = max(previous["x1"], row["x1"])
            previous["y1"] = max(previous["y1"], row["y1"])
            previous["shape_ids"].extend(row["shape_ids"])
        else:
            clusters.append(row)
    return clusters, small_gaps


def _cluster_bbox(cluster: dict) -> tuple[float, float, float, float]:
    return (
        cluster["x0"], cluster["y0"],
        cluster["x1"] - cluster["x0"],
        cluster["y1"] - cluster["y0"],
    )


def _same_size_grid_ids(cards: list[dict], min_count: int = 4,
                        tolerance: float = 0.08) -> set[str]:
    """Return cards that form a repeated same-size grid on one slide."""
    repeated = set()
    for card in cards:
        _x, _y, width, height = bbox_of(card)
        peers = []
        for other in cards:
            _ox, _oy, other_width, other_height = bbox_of(other)
            if (abs(other_width - width) <= tolerance * max(width, 1e-9)
                    and abs(other_height - height)
                    <= tolerance * max(height, 1e-9)):
                peers.append(other)
        if len(peers) < min_count:
            continue
        xs = {round(bbox_of(peer)[0], 2) for peer in peers}
        ys = {round(bbox_of(peer)[1], 2) for peer in peers}
        if len(xs) >= 2 and len(ys) >= 2:
            repeated.update(str(peer.get("id")) for peer in peers)
    return repeated


def _same_size_peer_ids(cards: list[dict], tolerance: float = 0.05) -> set[str]:
    """Return strictly same-size cards aligned as a row or column pair.

    Two-card layouts are common, but unequal editorial panels must not gain the
    same trailing-space exemption.  Keep this tighter than `_panel_groups`,
    whose wider tolerance is intentionally useful for outlier comparisons.
    """
    repeated = set()
    for orientation in ("row", "column"):
        for group in _panel_groups(cards, orientation):
            for card in group:
                _x, _y, width, height = bbox_of(card)
                peers = []
                for other in group:
                    _ox, _oy, other_width, other_height = bbox_of(other)
                    if (abs(other_width - width)
                            <= tolerance * max(width, 1e-9)
                            and abs(other_height - height)
                            <= tolerance * max(height, 1e-9)):
                        peers.append(other)
                if len(peers) >= 2:
                    repeated.update(str(peer.get("id")) for peer in peers)
    return repeated


def _slide_sparse_card_context(
    slide: dict, slide_area: float, min_card_area_share: float,
) -> dict:
    cards = _content_cards(slide, slide_area, min_card_area_share)
    nested_owners = _card_owners(cards)
    cards_by_id = {str(card.get("id")): card for card in cards}
    children_by_parent: dict[str, list[dict]] = {}
    for child_id, parent_id in nested_owners.items():
        child = cards_by_id.get(child_id)
        if child is not None:
            children_by_parent.setdefault(parent_id, []).append(child)
    repeated_ids: set[str] = set()
    for orientation in ("row", "column"):
        for group in _panel_groups(cards, orientation):
            if len(group) >= 3:
                repeated_ids.update(str(card.get("id")) for card in group)
    repeated_ids.update(_same_size_grid_ids(cards))
    return {
        "cards": cards,
        "children_by_parent": children_by_parent,
        "repeated_ids": repeated_ids,
        "trailing_repeated_ids": repeated_ids | _same_size_peer_ids(cards),
        "owned": _owned_card_content(slide, cards),
    }


def _clip_card_content(
    content: list[tuple[dict, tuple]],
    card_box: tuple[float, float, float, float],
) -> tuple[list[tuple], list[tuple[dict, tuple]]]:
    boxes = []
    clipped_content = []
    for shape, box in content:
        clipped = _clip_box(box, card_box)
        if clipped is not None:
            boxes.append(clipped)
            clipped_content.append((shape, clipped))
    return boxes, clipped_content


def _eligible_sparse_card_layout(
    card: dict, slide_size: tuple[float, float], slide_area: float,
    ctx: dict, cfg: dict,
) -> dict | None:
    card_area = _area(card)
    if card_area <= 0:
        return None
    area_share = card_area / max(slide_area, 1e-9)
    if not cfg["min_card_area_share"] <= area_share <= cfg["max_card_area_share"]:
        return None
    card_box = bbox_of(card)
    _cx, _cy, card_w, card_h = card_box
    aspect_ratio = max(card_w, card_h) / max(min(card_w, card_h), 1e-9)
    if aspect_ratio > cfg["max_card_aspect_ratio"]:
        return None
    sw, sh = slide_size
    if intersection_area(card_box, (0.0, 0.0, sw, sh)) / card_area < 0.90:
        return None
    card_id = str(card.get("id"))
    nested_children = ctx["children_by_parent"].get(card_id) or []
    if any(_area(ch) / card_area > cfg["max_nested_anchor_share"] for ch in nested_children):
        return None
    content = list(ctx["owned"].get(card_id) or [])
    content.extend((child, bbox_of(child)) for child in nested_children)
    if _reserved_content_slot(content):
        return None
    boxes, clipped_content = _clip_card_content(content, card_box)
    if not boxes:
        return None
    clusters, small_gaps = _vertical_clusters(
        clipped_content, cfg["cluster_join_gap_in"],
    )
    if not clusters:
        return None
    return {
        "card_id": card_id,
        "card_area": card_area,
        "card_box": card_box,
        "content": content,
        "boxes": boxes,
        "clipped_content": clipped_content,
        "clusters": clusters,
        "small_gaps": small_gaps,
    }


def _internal_sparse_candidates(
    clusters: list[dict], card_box: tuple[float, float, float, float],
    normal_gap: float, repeated: bool, cfg: dict,
) -> list[dict]:
    cx, _cy, cw, ch = card_box
    candidates = []
    for upper, lower in zip(clusters, clusters[1:]):
        gap_in = max(0.0, lower["y0"] - upper["y1"])
        gap_ratio = gap_in / max(ch, 1e-9)
        gap_x0 = max(cx, min(upper["x0"], lower["x0"]))
        gap_x1 = min(cx + cw, max(upper["x1"], lower["x1"]))
        gap_width = max(0.0, gap_x1 - gap_x0)
        width_ratio = gap_width / max(cw, 1e-9)
        rhythm_multiple = gap_in / max(normal_gap, 0.12)
        if (gap_in < cfg["min_internal_gap_in"]
                or gap_ratio < cfg["min_internal_gap_ratio"]
                or width_ratio < cfg["min_gap_width_ratio"]
                or rhythm_multiple < cfg["min_rhythm_multiple"]):
            continue
        repeated_override = bool(
            repeated
            and gap_in >= cfg["repeated_override_gap_in"]
            and gap_ratio >= cfg["repeated_override_gap_ratio"]
        )
        if repeated and not repeated_override:
            continue
        candidates.append({
            "gap_kind": "internal",
            "gap_in": gap_in,
            "gap_ratio": gap_ratio,
            "width_ratio": width_ratio,
            "rhythm_multiple": rhythm_multiple,
            "gap_box": (gap_x0, upper["y1"], gap_width, gap_in),
            "upper": upper,
            "lower": lower,
            "repeated_layout": repeated,
            "repeated_override": repeated_override,
            "reason": "卡片上下内容之间存在明显的内部空白断带",
        })
    return candidates


def _trailing_sparse_candidate(
    last_cluster: dict, card_box: tuple[float, float, float, float],
    envelope: tuple[float, float, float, float],
    clipped_count: int, normal_gap: float, trailing_repeated: bool, cfg: dict,
) -> dict | None:
    _cx, cy, cw, ch = card_box
    x0, _y0, trailing_w, _eh = envelope
    trailing_gap = max(0.0, cy + ch - last_cluster["y1"])
    trailing_ratio = trailing_gap / max(ch, 1e-9)
    trailing_width = max(0.0, trailing_w)
    trailing_width_ratio = trailing_width / max(cw, 1e-9)
    trailing_rhythm = trailing_gap / max(normal_gap, 0.12)
    trailing_override = bool(
        trailing_repeated
        and trailing_gap >= cfg["repeated_override_gap_in"]
        and trailing_ratio >= cfg["repeated_override_gap_ratio"]
    )
    if trailing_repeated and not trailing_override:
        return None
    if (clipped_count < cfg["min_trailing_content_shapes"]
            or trailing_gap < cfg["min_trailing_gap_in"]
            or trailing_ratio < cfg["min_trailing_gap_ratio"]
            or trailing_width_ratio < cfg["min_gap_width_ratio"]
            or trailing_rhythm < cfg["min_rhythm_multiple"]):
        return None
    return {
        "gap_kind": "trailing_bottom",
        "gap_in": trailing_gap,
        "gap_ratio": trailing_ratio,
        "width_ratio": trailing_width_ratio,
        "rhythm_multiple": trailing_rhythm,
        "gap_box": (x0, last_cluster["y1"], trailing_width, trailing_gap),
        "upper": last_cluster,
        "lower": None,
        "repeated_layout": trailing_repeated,
        "repeated_override": trailing_override,
        "reason": "卡片内容结束后到卡片底边存在大块尾随留白",
    }


def _sparse_gap_severity(candidate: dict, cfg: dict) -> float:
    severity_floor = (
        cfg["min_internal_gap_ratio"]
        if candidate["gap_kind"] == "internal"
        else cfg["min_trailing_gap_ratio"]
    )
    ratio_sev = min(1.0, max(
        0.0,
        (candidate["gap_ratio"] - severity_floor) / max(0.42 - severity_floor, 1e-9),
    ))
    rhythm_floor = cfg["min_rhythm_multiple"]
    rhythm_sev = min(1.0, max(
        0.0,
        (candidate["rhythm_multiple"] - rhythm_floor) / max(6.0 - rhythm_floor, 1e-9),
    ))
    width_floor = cfg["min_gap_width_ratio"]
    width_sev = min(1.0, max(
        0.0,
        (candidate["width_ratio"] - width_floor) / max(0.95 - width_floor, 1e-9),
    ))
    return 0.50 * ratio_sev + 0.30 * rhythm_sev + 0.20 * width_sev


def _measurement_source_for_content(content: list[tuple[dict, tuple]]) -> str:
    for shape, _box in content:
        if _has_text(shape) and (shape.get("text_metrics") or {}).get("measured"):
            return "rendered"
    return "authored_geometry"


def _build_sparse_card_offender(
    slide_index: int, layout: dict,
    envelope: tuple[float, float, float, float],
    candidate: dict, severity: float,
) -> dict:
    card_id = layout["card_id"]
    card_area = layout["card_area"]
    content = layout["content"]
    gap_in = candidate["gap_in"]
    gap_ratio = candidate["gap_ratio"]
    is_internal = candidate["gap_kind"] == "internal"
    lower = candidate["lower"]
    lower_bbox = (
        [round(v, 4) for v in _cluster_bbox(lower)] if lower is not None else None
    )
    return {
        "slide": slide_index,
        "card": card_id,
        "content_shapes": [str(shape.get("id")) for shape, _box in content],
        "comparison_shapes": [card_id],
        "outlier_bboxes": [[round(v, 4) for v in candidate["gap_box"]]],
        "content_bbox": [round(v, 4) for v in envelope],
        "content_area_share": round(_union_area(layout["boxes"]) / card_area, 4),
        "content_envelope_share": round(envelope[2] * envelope[3] / card_area, 4),
        "gap_kind": candidate["gap_kind"],
        "gap_axis": "vertical",
        "largest_empty_edge": "internal" if is_internal else "bottom",
        "largest_empty_gap_pt": round(gap_in * 72.0, 1),
        "largest_empty_gap_ratio": round(gap_ratio, 4),
        "internal_gap_pt": round(gap_in * 72.0, 1),
        "internal_gap_ratio": round(gap_ratio, 4),
        "trailing_gap_pt": None if is_internal else round(gap_in * 72.0, 1),
        "gap_width_ratio": round(candidate["width_ratio"], 4),
        "rhythm_multiple": round(candidate["rhythm_multiple"], 2),
        "upper_cluster_bbox": [
            round(v, 4) for v in _cluster_bbox(candidate["upper"])
        ],
        "lower_cluster_bbox": lower_bbox,
        "repeated_layout": candidate["repeated_layout"],
        "repeated_override": candidate["repeated_override"],
        "severity": round(severity, 4),
        "measurement_source": _measurement_source_for_content(content),
        "reason": candidate["reason"],
    }


def _evaluate_sparse_card(
    slide_index: int, card: dict, layout: dict, ctx: dict, cfg: dict,
) -> tuple[float, dict] | None:
    boxes = layout["boxes"]
    small_gaps = layout["small_gaps"]
    normal_gap = sorted(small_gaps)[len(small_gaps) // 2] if small_gaps else 0.25
    x0 = min(box[0] for box in boxes)
    y0 = min(box[1] for box in boxes)
    x1 = max(box[0] + box[2] for box in boxes)
    y1 = max(box[1] + box[3] for box in boxes)
    envelope = (x0, y0, x1 - x0, y1 - y0)
    if _centered_metric_card(card, layout["content"], envelope):
        return None
    card_id = layout["card_id"]
    clusters = layout["clusters"]
    card_box = layout["card_box"]
    candidates = _internal_sparse_candidates(
        clusters, card_box, normal_gap, card_id in ctx["repeated_ids"], cfg,
    )
    trailing = _trailing_sparse_candidate(
        clusters[-1], card_box, envelope, len(layout["clipped_content"]),
        normal_gap, card_id in ctx["trailing_repeated_ids"], cfg,
    )
    if trailing is not None:
        candidates.append(trailing)
    if not candidates:
        return None
    candidate = max(candidates, key=lambda item: item["gap_in"])
    severity = _sparse_gap_severity(candidate, cfg)
    if severity < cfg["min_report_severity"]:
        return None
    return severity, _build_sparse_card_offender(
        slide_index, layout, envelope, candidate, severity,
    )


def _sparse_deck_score(slide_severities: dict[int, float]) -> float:
    severities = list(slide_severities.values())
    tail_n = max(1, (len(severities) + 4) // 5)
    tail = sorted(severities, reverse=True)[:tail_n]
    defect = (
        0.5 * (sum(severities) / len(severities))
        + 0.5 * (sum(tail) / len(tail))
    )
    return max(0.0, 1.0 - defect)


@checker("card_content_sparse", category=CAT, default_level="should",
         default_weight=1.0)
def card_content_sparse(state: dict, min_internal_gap_ratio: float = 0.18,
                        min_internal_gap_in: float = 0.80,
                        min_trailing_gap_ratio: float = 0.20,
                        min_trailing_gap_in: float = 0.90,
                        min_trailing_content_shapes: int = 2,
                        min_gap_width_ratio: float = 0.60,
                        min_rhythm_multiple: float = 2.5,
                        repeated_override_gap_ratio: float = 0.32,
                        repeated_override_gap_in: float = 1.25,
                        cluster_join_gap_in: float = 0.45,
                        min_card_area_share: float = 0.02,
                        max_card_area_share: float = 0.60,
                        max_card_aspect_ratio: float = 3.0,
                        max_nested_anchor_share: float = 0.20,
                        min_report_severity: float = 0.45) -> CheckResult:
    """Find a large internal band or unused tail below real card content."""
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    slide_size = (sw, sh)
    slide_area = sw * sh
    cfg = {
        "min_internal_gap_ratio": min_internal_gap_ratio,
        "min_internal_gap_in": min_internal_gap_in,
        "min_trailing_gap_ratio": min_trailing_gap_ratio,
        "min_trailing_gap_in": min_trailing_gap_in,
        "min_trailing_content_shapes": min_trailing_content_shapes,
        "min_gap_width_ratio": min_gap_width_ratio,
        "min_rhythm_multiple": min_rhythm_multiple,
        "repeated_override_gap_ratio": repeated_override_gap_ratio,
        "repeated_override_gap_in": repeated_override_gap_in,
        "cluster_join_gap_in": cluster_join_gap_in,
        "min_card_area_share": min_card_area_share,
        "max_card_area_share": max_card_area_share,
        "max_card_aspect_ratio": max_card_aspect_ratio,
        "max_nested_anchor_share": max_nested_anchor_share,
        "min_report_severity": min_report_severity,
    }
    offenders = []
    eligible = 0
    slide_severities: dict[int, float] = {}
    for slide in state.get("slides") or []:
        ctx = _slide_sparse_card_context(slide, slide_area, min_card_area_share)
        slide_index = int(slide.get("slide_index") or 0)
        for card in ctx["cards"]:
            layout = _eligible_sparse_card_layout(
                card, slide_size, slide_area, ctx, cfg,
            )
            if layout is None:
                continue
            eligible += 1
            evaluated = _evaluate_sparse_card(slide_index, card, layout, ctx, cfg)
            if evaluated is None:
                continue
            severity, offender = evaluated
            slide_severities[slide_index] = max(
                slide_severities.get(slide_index, 0.0), severity,
            )
            offenders.append(offender)
    if not eligible:
        return na("card_content_sparse", "没有可检查内容占用的卡片")
    if not offenders:
        return ok("card_content_sparse", f"已检查 {eligible} 张内容卡片，未发现过度留白")
    score = _sparse_deck_score(slide_severities)
    worst = max(offenders, key=lambda item: item["severity"])
    return partial(
        "card_content_sparse", score,
        f"{len(offenders)}/{eligible} 张内容卡片存在明显留白区域"
        f"（最明显为第 {worst['slide'] + 1} 页，"
        f"{worst['internal_gap_pt']:.1f}pt）",
        {"offenders": offenders[:20], "cards_checked": eligible,
         "min_internal_gap_ratio": min_internal_gap_ratio,
         "min_trailing_gap_ratio": min_trailing_gap_ratio,
         "min_trailing_gap_in": min_trailing_gap_in,
         "min_trailing_content_shapes": min_trailing_content_shapes,
         "min_gap_width_ratio": min_gap_width_ratio,
         "min_rhythm_multiple": min_rhythm_multiple,
         "repeated_override_gap_ratio": repeated_override_gap_ratio,
         "repeated_override_gap_in": repeated_override_gap_in,
         "cluster_join_gap_in": cluster_join_gap_in,
         "max_card_aspect_ratio": max_card_aspect_ratio,
         "min_internal_gap_in": min_internal_gap_in,
         "min_report_severity": min_report_severity,
         "scoring_mode": "shadow"},
    )


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _cjk_ratio(text: str) -> float:
    compact = _compact(text)
    if not compact:
        return 0.0
    wide = sum(1 for ch in compact
               if unicodedata.east_asian_width(ch) in {"W", "F"})
    return wide / len(compact)


def _is_card_panel(shape: dict, slide_area: float) -> bool:
    if _has_text(shape):
        return False
    if str(shape.get("type") or "") not in ("shape", "placeholder"):
        return False
    if not _is_fill(shape):
        return False
    area = _area(shape)
    _, _, w, h = bbox_of(shape)
    return 0.025 <= area / slide_area <= 0.45 and w >= 1.0 and h >= 0.65


def _spans_page_width(panel: dict, slide_w: float) -> bool:
    """Whether the panel is a full-bleed band running edge to edge."""
    x, _y, w, _h = bbox_of(panel)
    return x <= 0.02 * slide_w and x + w >= 0.98 * slide_w


def _inside_panel(shape: dict, panel: dict) -> bool:
    px, py, pw, ph = bbox_of(panel)
    x, y, w, h = bbox_of(shape)
    cx, cy = x + w / 2.0, y + h / 2.0
    return px <= cx <= px + pw and py <= cy <= py + ph


def _panel_groups(panels: list[dict], orientation: str) -> list[list[dict]]:
    """Connected components of visually repeated panels in a row or column.

    Grouping deliberately uses a wider tolerance than defect scoring: otherwise
    the shifted card that should be reported is excluded from its comparison
    group before it can become an outlier.
    """
    neighbours = {i: set() for i in range(len(panels))}
    for i, left in enumerate(panels):
        lx, ly, lw, lh = bbox_of(left)
        for j in range(i + 1, len(panels)):
            right = panels[j]
            rx, ry, rw, rh = bbox_of(right)
            similar_w = abs(lw - rw) <= max(0.22, 0.18 * min(lw, rw))
            similar_h = abs(lh - rh) <= max(0.18, 0.18 * min(lh, rh))
            if not (similar_w and similar_h):
                continue
            if orientation == "row":
                aligned_band = abs((ly + lh / 2) - (ry + rh / 2)) <= max(
                    0.38, 0.25 * min(lh, rh))
                separated = lx + lw <= rx + 0.05 or rx + rw <= lx + 0.05
            else:
                aligned_band = abs((lx + lw / 2) - (rx + rw / 2)) <= max(
                    0.38, 0.20 * min(lw, rw))
                separated = ly + lh <= ry + 0.05 or ry + rh <= ly + 0.05
            if aligned_band and separated:
                neighbours[i].add(j)
                neighbours[j].add(i)
    groups = []
    unseen = set(neighbours)
    while unseen:
        seed = unseen.pop()
        component = {seed}
        stack = [seed]
        while stack:
            current = stack.pop()
            linked = neighbours[current] & unseen
            unseen -= linked
            component |= linked
            stack.extend(linked)
        if len(component) >= 2:
            axis = 0 if orientation == "row" else 1
            groups.append(sorted((panels[i] for i in component),
                                 key=lambda shape: bbox_of(shape)[axis]))
    return groups


def _dedupe_panels(panels: list[dict]) -> list[dict]:
    """Collapse coincident fill/border layers into one logical card."""
    kept = []
    for panel in sorted(panels, key=lambda shape: (shape.get("z") or 0, -_area(shape))):
        area = _area(panel)
        if area <= 0:
            continue
        if any(intersection_area(panel["bbox"], other["bbox"])
               >= 0.92 * min(area, _area(other)) for other in kept):
            continue
        kept.append(panel)
    return kept


def _text_role(shape: dict) -> tuple | None:
    text = _compact(shape.get("text") or "")
    if not text or len(text) > 80:
        return None
    paragraphs = shape.get("paragraphs") or []
    sizes = [float(p.get("font_pt")) for p in paragraphs
             if isinstance(p.get("font_pt"), (int, float))]
    font_pt = max(sizes) if sizes else 14.0
    bold = any(bool(p.get("bold")) for p in paragraphs)
    kind = "number" if re.search(r"\d", text) and len(text) <= 24 else (
        "short" if len(text) <= 24 else "body")
    return (round(font_pt / 2.0), bold, kind)


def _text_groups(texts: list[dict], orientation: str) -> list[list[dict]]:
    """Repeated standalone text roles; three examples establish a consensus."""
    by_role: dict[tuple, list[dict]] = {}
    for shape in texts:
        role = _text_role(shape)
        if role is not None:
            by_role.setdefault(role, []).append(shape)
    groups = []
    for candidates in by_role.values():
        neighbours = {i: set() for i in range(len(candidates))}
        for i, first in enumerate(candidates):
            fx, fy, fw, fh = bbox_of(first)
            for j in range(i + 1, len(candidates)):
                sx, sy, sw, sh = bbox_of(candidates[j])
                if orientation == "row":
                    close = abs((fy + fh / 2) - (sy + sh / 2)) <= max(
                        0.30, 0.70 * min(fh, sh))
                    separated = fx + fw <= sx + 0.03 or sx + sw <= fx + 0.03
                else:
                    close = abs(fx - sx) <= 0.30
                    separated = fy + fh <= sy + 0.03 or sy + sh <= fy + 0.03
                if close and separated:
                    neighbours[i].add(j)
                    neighbours[j].add(i)
        unseen = set(neighbours)
        while unseen:
            seed = unseen.pop()
            component = {seed}
            stack = [seed]
            while stack:
                current = stack.pop()
                linked = neighbours[current] & unseen
                unseen -= linked
                component |= linked
                stack.extend(linked)
            if len(component) >= 3:
                axis = 0 if orientation == "row" else 1
                groups.append(sorted((candidates[i] for i in component),
                                     key=lambda shape: bbox_of(shape)[axis]))
    return groups


def _has_inline_leader(shape: dict, texts: list[dict]) -> bool:
    """Whether ``shape`` continues a same-line label instead of starting a column.

    Agenda subtitles are commonly authored as separate text boxes immediately
    after variable-width titles.  Their left edges intentionally move with the
    title, so treating them as a repeated column creates false alignment hits.
    """
    x, y, _w, h = bbox_of(shape)
    center_y = y + h / 2.0
    for other in texts:
        if other is shape:
            continue
        ox, oy, ow, oh = bbox_of(other)
        gap = x - (ox + ow)
        if not -0.03 <= gap <= 0.30:
            continue
        if abs(center_y - (oy + oh / 2.0)) <= max(0.10, 0.45 * min(h, oh)):
            return True
    return False


def _text_column_alignment_hit(slide: int, group_number: int,
                               shapes: list[dict],
                               tolerance_in: float) -> dict | None:
    boxes = [bbox_of(shape) for shape in shapes]
    guides = (
        ("同类文本左边缘", [box[0] for box in boxes]),
        ("同类文本中线", [box[0] + box[2] / 2.0 for box in boxes]),
        ("同类文本右边缘", [box[0] + box[2] for box in boxes]),
    )
    role, values = min(guides, key=lambda guide: max(guide[1]) - min(guide[1]))
    return _alignment_hit(
        slide, group_number, role, shapes, values, tolerance_in)


def _alignment_hit(slide: int, group_number: int, role: str,
                   shapes: list[dict], values: list[float],
                   tolerance_in: float) -> dict | None:
    spread = max(values) - min(values)
    if spread <= tolerance_in:
        return None
    baseline = median(values)
    outliers = [shape for shape, value in zip(shapes, values)
                if abs(value - baseline) > tolerance_in]
    compared_ids = [shape.get("id") for shape in shapes
                    if shape.get("id") is not None]
    selected = outliers if len(shapes) >= 3 and outliers else shapes
    selected_ids = [shape.get("id") for shape in selected
                    if shape.get("id") is not None]
    hit = {
        "slide": slide,
        "group": group_number,
        "role": role,
        "spread_in": round(spread, 3),
        "baseline_in": round(baseline, 3),
        "comparison_shapes": compared_ids,
        "outlier_shapes": selected_ids if selected is outliers else [],
        "selection": "outliers" if selected is outliers else "group",
    }
    if len(selected_ids) == 1:
        hit["shape"] = selected_ids[0]
    elif selected_ids:
        hit["shapes"] = selected_ids
    return hit


_ORDERED_MARKER_RE = re.compile(
    r"^(?:"
    r"\d{1,2}|\d{1,3}[.、．)]|[(（]\d{1,3}[)）]|"
    r"[A-Za-z][.)、]|[IVXLCDMivxlcdm]{1,5}[.)、]|"
    r"[一二三四五六七八九十百]+[、.．)]|第[一二三四五六七八九十百\d]+|"
    r"[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳]"
    r")$"
)
_UNORDERED_MARKERS = frozenset({
    "•", "·", "∙", "◦", "▪", "▫", "■", "□", "●", "○", "◆", "◇",
    "▶", "▷", "▸", "▹", "✓", "✔", "—", "–", "-",
})
_ENCLOSED_ORDERED_MARKERS = frozenset(
    "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳")


def _marker_kind(shape: dict) -> str | None:
    """Return ordered/unordered for a standalone visual list marker."""
    text = _compact(shape.get("text") or "")
    if _ORDERED_MARKER_RE.fullmatch(text):
        return "ordered"
    if text in _UNORDERED_MARKERS:
        return "unordered"
    return None


def _first_line_box(shape: dict) -> tuple[float, float, float, float]:
    """Rendered first-line box, falling back to the authored text frame."""
    lines = (shape.get("text_metrics") or {}).get("measured_lines") or []
    box = lines[0].get("bbox_in") if lines else None
    if isinstance(box, (list, tuple)) and len(box) == 4:
        return tuple(float(value) for value in box)
    return tuple(float(value) for value in bbox_of(shape))


def _first_line_visual_center(shape: dict) -> float:
    """Optical centre of the first rendered line.

    A plain ``1.`` and adjacent Chinese copy can share a text-frame top while
    their painted glyphs sit visibly above/below one another.  Single-line
    raster ink catches that case.  For wrapped copy, clip the full ink box to
    the first rendered line.
    """
    _x, line_y, _w, line_h = _first_line_box(shape)
    ink = _measured_text_ink_bbox(shape)
    if ink is None:
        return line_y + line_h / 2.0
    _ix, ink_y, _iw, ink_h = (float(value) for value in ink)
    top = max(line_y, ink_y)
    bottom = min(line_y + line_h, ink_y + ink_h)
    if bottom <= top:
        return line_y + line_h / 2.0
    return (top + bottom) / 2.0


def _vertical_ink_span(shape: dict) -> tuple[float, float]:
    ink = _measured_text_ink_bbox(shape)
    if ink is not None:
        return float(ink[1]), float(ink[1]) + float(ink[3])
    _x, y, _w, h = bbox_of(shape)
    return y, y + h


def _nearest_stacked_peer(stack: list[dict], peers: list[dict]) -> dict | None:
    top = min(_vertical_ink_span(shape)[0] for shape in stack)
    bottom = max(_vertical_ink_span(shape)[1] for shape in stack)
    nearest = None
    for shape in peers:
        if shape in stack:
            continue
        span_top, span_bottom = _vertical_ink_span(shape)
        gap = span_top - bottom if span_top >= top else top - span_bottom
        if -0.02 <= gap <= 0.25 and (nearest is None or gap < nearest[0]):
            nearest = (gap, shape)
    return nearest[1] if nearest is not None else None


def _item_block_center(body: dict, texts: list[dict],
                       excluded: set[int]) -> float | None:
    """Optical centre of the text block a list marker introduces."""
    left = _first_line_box(body)[0]
    stack = [body]
    peers = [
        shape for shape in texts
        if id(shape) not in excluded and shape is not body
        and abs(_first_line_box(shape)[0] - left) <= 0.20
    ]
    for _ in range(2):
        peer = _nearest_stacked_peer(stack, peers)
        if peer is None:
            break
        stack.append(peer)
    lines = (body.get("text_metrics") or {}).get("measured_lines") or []
    if len(stack) == 1 and len(lines) < 2:
        return None
    top = min(_vertical_ink_span(shape)[0] for shape in stack)
    bottom = max(_vertical_ink_span(shape)[1] for shape in stack)
    return (top + bottom) / 2.0


def _marker_pairs(texts: list[dict]) -> list[tuple[str, dict, dict]]:
    """Pair standalone list markers with the nearest first line to their right."""
    markers = [(shape, _marker_kind(shape)) for shape in texts]
    marker_shapes = {id(shape) for shape, kind in markers if kind}
    pairs = []
    for marker, kind in markers:
        if kind is None:
            continue
        mx, _my, mw, mh = bbox_of(marker)
        marker_center = _first_line_visual_center(marker)
        candidates = []
        for body in texts:
            if id(body) in marker_shapes:
                continue
            bx, _by, _bw, bh = bbox_of(body)
            gap = bx - (mx + mw)
            if not -0.04 <= gap <= 0.90:
                continue
            body_center = _first_line_visual_center(body)
            offset = abs(marker_center - body_center)
            if offset > max(0.30, 0.75 * max(mh, bh)):
                continue
            candidates.append((offset, max(0.0, gap), bx, body))
        if candidates:
            pairs.append((kind, marker, min(candidates, key=lambda item: item[:3])[3]))
    return pairs


def _list_pair_groups(
        pairs: list[tuple[str, dict, dict]],
        marker_x_tolerance: float = 0.28,
        body_x_tolerance: float = 0.35,
) -> list[list[tuple[str, dict, dict]]]:
    """Group peers at one list level; nested indentation remains separate."""
    groups = []
    remaining = set(range(len(pairs)))
    while remaining:
        seed = remaining.pop()
        component = {seed}
        stack = [seed]
        while stack:
            current = stack.pop()
            kind, marker, body = pairs[current]
            mx = bbox_of(marker)[0]
            bx = _first_line_box(body)[0]
            linked = {
                other for other in remaining
                if pairs[other][0] == kind
                and abs(bbox_of(pairs[other][1])[0] - mx) <= marker_x_tolerance
                and abs(_first_line_box(pairs[other][2])[0] - bx) <= body_x_tolerance
            }
            remaining -= linked
            component |= linked
            stack.extend(linked)
        if len(component) >= 2:
            groups.append(sorted(
                (pairs[index] for index in component),
                key=lambda pair: bbox_of(pair[1])[1]))
    return groups


def _non_consecutive_plain_numbers(kind: str, marker_texts: list[str]) -> bool:
    if kind != "ordered":
        return False
    if not all(re.fullmatch(r"\d{1,2}", text) for text in marker_texts):
        return False
    values = [int(text) for text in marker_texts]
    return any(right != left + 1 for left, right in zip(values, values[1:]))


def _marker_pair_anchor_hit(
    slide_index: int, group_number: int, kind: str, label: str,
    markers: list[dict], bodies: list[dict], centre_anchored: list[bool],
    texts: list[dict], paired: set[int], tolerance_in: float,
) -> dict | None:
    bad_pairs = []
    for marker, body, use_centre in zip(markers, bodies, centre_anchored):
        marker_center = _first_line_visual_center(marker)
        offset = abs(marker_center - _first_line_visual_center(body))
        block_center = _item_block_center(body, texts, paired - {id(body)})
        if block_center is not None:
            offset = min(offset, abs(marker_center - block_center))
        allowed = (
            max(tolerance_in, 0.35 * _first_line_box(marker)[3])
            if use_centre else tolerance_in
        )
        if offset > allowed:
            bad_pairs.append((marker, body, offset))
    if not bad_pairs:
        return None
    ids = [
        shape.get("id")
        for marker, body, _delta in bad_pairs
        for shape in (marker, body)
        if shape.get("id") is not None
    ]
    compared = [
        shape.get("id")
        for marker, body in zip(markers, bodies)
        for shape in (marker, body)
        if shape.get("id") is not None
    ]
    return {
        "slide": slide_index,
        "group": group_number,
        "role": f"{label}与正文首行",
        "relation_type": f"{kind}_marker_text",
        "issue_type": "vertical_anchor",
        "max_offset_in": round(max(delta for _, _, delta in bad_pairs), 3),
        "shapes": ids,
        "comparison_shapes": compared,
        "outlier_shapes": ids,
        "selection": "outliers",
    }


def _list_grid_hits(
    slide_index: int, group_number: int, kind: str, label: str,
    markers: list[dict], bodies: list[dict],
    enclosed: bool, tolerance_in: float,
) -> list[dict]:
    marker_guides = [
        bbox_of(marker)[0] + (
            bbox_of(marker)[2] / 2.0 if enclosed else bbox_of(marker)[2]
        )
        for marker in markers
    ]
    body_guides = [_first_line_box(body)[0] for body in bodies]
    gaps = [
        _first_line_box(body)[0] - (bbox_of(marker)[0] + bbox_of(marker)[2])
        for marker, body in zip(markers, bodies)
    ]
    out = []
    for role, shapes, values in (
        (f"{label}列", markers, marker_guides),
        (f"{label}正文起始线", bodies, body_guides),
        (f"{label}与正文间距", markers, gaps),
    ):
        hit = _alignment_hit(
            slide_index, group_number, role, shapes, values, tolerance_in,
        )
        if hit:
            hit["relation_type"] = f"{kind}_list_grid"
            hit["issue_type"] = "list_grid"
            out.append(hit)
    return out


def _list_alignment_hits(
        slide_index: int,
        texts: list[dict],
        first_group_number: int,
        tolerance_in: float,
) -> tuple[list[dict], int]:
    """Check pair anchors and the shared grid of ordered/unordered lists."""
    pairs = _marker_pairs(texts)
    groups = _list_pair_groups(pairs)
    paired = {id(shape) for _kind, marker, body in pairs for shape in (marker, body)}
    hits = []
    for offset, group in enumerate(groups):
        group_number = first_group_number + offset
        kind = group[0][0]
        markers = [pair[1] for pair in group]
        bodies = [pair[2] for pair in group]
        marker_texts = [_compact(marker.get("text") or "") for marker in markers]
        if _non_consecutive_plain_numbers(kind, marker_texts):
            continue
        centre_anchored = [
            kind == "unordered" or text in _ENCLOSED_ORDERED_MARKERS
            for text in marker_texts
        ]
        label = "有序编号" if kind == "ordered" else "无序标记"
        anchor_hit = _marker_pair_anchor_hit(
            slide_index, group_number, kind, label,
            markers, bodies, centre_anchored, texts, paired, tolerance_in,
        )
        if anchor_hit is not None:
            hits.append(anchor_hit)
        hits.extend(_list_grid_hits(
            slide_index, group_number, kind, label,
            markers, bodies, all(centre_anchored), tolerance_in,
        ))
    return hits, len(groups)


def _font_size(shape: dict) -> float:
    return max(
        (float(para.get("font_pt")) for para in shape.get("paragraphs") or []
         if isinstance(para.get("font_pt"), (int, float))),
        default=0.0,
    )


def _panel_title(panel: dict, texts: list[dict]) -> dict | None:
    """Pick the strongest upper text role inside one repeated card."""
    px, py, pw, ph = bbox_of(panel)
    candidates = []
    for shape in texts:
        if not _inside_panel(shape, panel):
            continue
        x, y, w, _h = _first_line_box(shape)
        if w > pw * 1.15 or y > py + ph * 0.45:
            continue
        font_pt = _font_size(shape)
        bold = any(bool(para.get("bold"))
                   for para in shape.get("paragraphs") or [])
        candidates.append((
            font_pt + (2.0 if bold else 0.0),
            -(y - py), -(x - px), shape,
        ))
    return max(candidates, default=(0.0, 0.0, 0.0, None))[-1]


#: Two titles sharing a design anchor drift by fractions of an inch. Past a
#: quarter of the card, the pair is not one role measured twice: `_panel_title`
#: has ranked a stat value over the real heading in one card, and the offset
#: then describes that pick rather than the layout. Proposing it anyway spends
#: a VLM call to have the pairing thrown out, and the adjudicator sometimes
#: confirms the number instead.
_MAX_TITLE_ANCHOR_SHARE = 0.25


def _card_title_alignment_hits(
        slide_index: int,
        panel_groups: list[list[dict]],
        texts: list[dict],
        first_group_number: int,
        tolerance_in: float,
) -> tuple[list[dict], int]:
    """Compare title anchors relative to each repeated card, not the page."""
    hits = []
    groups_checked = 0
    for offset, panels in enumerate(panel_groups):
        titles = [_panel_title(panel, texts) for panel in panels]
        if any(title is None for title in titles):
            continue
        title_shapes = [title for title in titles if title is not None]
        sizes = [_font_size(title) for title in title_shapes]
        if min(sizes, default=0.0) <= 0 or max(sizes) - min(sizes) > max(
                1.5, 0.15 * min(sizes)):
            continue
        groups_checked += 1
        rel_left = [
            _first_line_box(title)[0] - bbox_of(panel)[0]
            for panel, title in zip(panels, title_shapes)
        ]
        rel_top = [
            _first_line_box(title)[1] - bbox_of(panel)[1]
            for panel, title in zip(panels, title_shapes)
        ]
        group_number = first_group_number + offset
        for role, values, extent in (
            ("重复卡片标题左锚点", rel_left,
             min(bbox_of(panel)[2] for panel in panels)),
            ("重复卡片标题上锚点", rel_top,
             min(bbox_of(panel)[3] for panel in panels)),
        ):
            if max(values) - min(values) > extent * _MAX_TITLE_ANCHOR_SHARE:
                continue
            hit = _alignment_hit(
                slide_index, group_number, role, title_shapes,
                values, tolerance_in)
            if hit:
                hit["relation_type"] = "repeated_card_title"
                hit["issue_type"] = "relative_anchor"
                hits.append(hit)
    return hits, groups_checked


def _panel_has_foreground_content(panel: dict, all_shapes: list[dict]) -> bool:
    panel_z = panel.get("z") or 0
    for candidate in all_shapes:
        if candidate is panel or (candidate.get("z") or 0) <= panel_z:
            continue
        if not _inside_panel(candidate, panel):
            continue
        if _has_text(candidate) or str(candidate.get("type") or "") == "picture":
            return True
    return False


def _build_card_cohort_groups(
    panels: list[dict], slide_w: float,
) -> list[tuple[str, list[dict]]]:
    inset = [panel for panel in panels if not _spans_page_width(panel, slide_w)]
    bleed = [panel for panel in panels if _spans_page_width(panel, slide_w)]
    cohorts = (inset, bleed)
    rows = [
        ("card_row", grp)
        for cohort in cohorts for grp in _panel_groups(cohort, "row")
    ]
    cols = [
        ("card_column", grp)
        for cohort in cohorts for grp in _panel_groups(cohort, "column")
    ]
    return rows + cols


def _slide_alignment_groups(
    all_shapes: list[dict], slide_w: float, slide_h: float,
) -> tuple[list[dict], list[tuple[str, list[dict]]], list[tuple[str, list[dict]]]]:
    slide_area = slide_w * slide_h
    texts = [shape for shape in all_shapes if _has_text(shape)]
    panels = _dedupe_panels([
        shape for shape in all_shapes
        if _is_card_panel(shape, slide_area)
        and _panel_has_foreground_content(shape, all_shapes)
    ])
    standalone_texts = [
        shape for shape in texts
        if not any(_inside_panel(shape, panel) for panel in panels)
        and not _near_footer(shape, slide_h)
    ]
    column_texts = [
        shape for shape in standalone_texts
        if not _has_inline_leader(shape, standalone_texts)
    ]
    card_groups = _build_card_cohort_groups(panels, slide_w)
    text_rows = [
        ("text_row", grp) for grp in _text_groups(standalone_texts, "row")
    ]
    text_cols = [
        ("text_column", grp) for grp in _text_groups(column_texts, "column")
    ]
    return texts, card_groups, card_groups + text_rows + text_cols


def _card_column_alignment_hits(
    slide_index: int, group_number: int,
    group: list[dict], tolerance_in: float,
) -> list[dict]:
    hits = []
    hit = _alignment_hit(
        slide_index, group_number, "卡片左边缘", group,
        [bbox_of(panel)[0] for panel in group], tolerance_in,
    )
    if hit:
        hits.append(hit)
    ordered = sorted(group, key=lambda shape: bbox_of(shape)[1])
    gaps = [
        bbox_of(lower)[1] - (bbox_of(upper)[1] + bbox_of(upper)[3])
        for upper, lower in zip(ordered, ordered[1:])
    ]
    heights = [bbox_of(panel)[3] for panel in ordered]
    if (len(gaps) >= 2
            and max(heights) - min(heights) <= 0.12
            and max(gaps) - min(gaps) > tolerance_in):
        ids = [
            panel.get("id") for panel in ordered if panel.get("id") is not None
        ]
        hits.append({
            "slide": slide_index,
            "group": group_number,
            "role": "垂直间距",
            "spread_in": round(max(gaps) - min(gaps), 3),
            "shapes": ids,
            "comparison_shapes": ids,
            "outlier_shapes": [],
            "selection": "group",
        })
    return hits


def _panel_child_texts(panel: dict, texts: list[dict]) -> list[dict]:
    px, py, pw, ph = bbox_of(panel)
    children = []
    for shape in texts:
        tx, ty, tw, th = bbox_of(shape)
        if tw > pw * 1.15:
            continue
        cx, cy = tx + tw / 2.0, ty + th / 2.0
        if px <= cx <= px + pw and py <= cy <= py + ph:
            children.append(shape)
    return sorted(children, key=lambda sp: bbox_of(sp)[1])


def _is_rate_role_row(samples: list[str]) -> bool:
    return all(
        re.search(r"(?:同比|环比|\bYoY\b|\bMoM\b)", text, flags=re.IGNORECASE)
        for text in samples
    )


def _is_headline_metric_sample(text: str) -> bool:
    if len(_compact(text)) > 12:
        return False
    if text.strip() == "回升":
        return True
    return bool(
        re.search(r"\d", text)
        and any(unit in text for unit in ("亿", "%", "万亿"))
    )


def _card_row_layer_role(
    row_index: int, samples: list[str], rate_role: bool,
) -> str:
    if rate_role:
        return "增速"
    if all(_is_headline_metric_sample(text) for text in samples):
        return "主数字"
    return f"第 {row_index + 1} 层文本"


def _card_row_child_text_hits(
    slide_index: int, group_number: int, group: list[dict],
    texts: list[dict], tolerance_in: float,
) -> list[dict]:
    child_rows = [_panel_child_texts(panel, texts) for panel in group]
    counts = [len(row) for row in child_rows]
    row_count = min(counts) if counts else 0
    if row_count < 2 or max(counts) != row_count:
        return []
    hits = []
    for row_index in range(row_count):
        row_shapes = [row[row_index] for row in child_rows]
        samples = [(shape.get("text") or "") for shape in row_shapes]
        rate_role = _is_rate_role_row(samples)
        if row_index >= 2 and not rate_role:
            continue
        tops = [bbox_of(shape)[1] for shape in row_shapes]
        if max(tops) - min(tops) <= tolerance_in:
            continue
        role = _card_row_layer_role(row_index, samples, rate_role)
        hit = _alignment_hit(
            slide_index, group_number, role, row_shapes, tops, tolerance_in,
        )
        if hit:
            hits.append(hit)
    return hits


def _card_row_gap_hit(
    slide_index: int, group_number: int,
    group: list[dict], tolerance_in: float,
) -> dict | None:
    ordered = sorted(group, key=lambda shape: bbox_of(shape)[0])
    gaps = [
        bbox_of(right)[0] - (bbox_of(left)[0] + bbox_of(left)[2])
        for left, right in zip(ordered, ordered[1:])
    ]
    widths = [bbox_of(panel)[2] for panel in ordered]
    if not (
        len(gaps) >= 2
        and max(widths) - min(widths) <= 0.12
        and max(gaps) - min(gaps) > tolerance_in
    ):
        return None
    ids = [panel.get("id") for panel in ordered if panel.get("id") is not None]
    return {
        "slide": slide_index,
        "group": group_number,
        "role": "水平间距",
        "spread_in": round(max(gaps) - min(gaps), 3),
        "shapes": ids,
        "comparison_shapes": ids,
        "outlier_shapes": [],
        "selection": "group",
    }


def _card_row_alignment_hits(
    slide_index: int, group_number: int, group: list[dict],
    texts: list[dict], tolerance_in: float,
) -> list[dict]:
    hits = []
    top_hit = _alignment_hit(
        slide_index, group_number, "卡片上边缘", group,
        [bbox_of(panel)[1] for panel in group], tolerance_in,
    )
    if top_hit:
        hits.append(top_hit)
    hits.extend(_card_row_child_text_hits(
        slide_index, group_number, group, texts, tolerance_in,
    ))
    gap_hit = _card_row_gap_hit(slide_index, group_number, group, tolerance_in)
    if gap_hit is not None:
        hits.append(gap_hit)
    return hits


def _group_alignment_hits(
    slide_index: int, group_number: int, group_kind: str,
    group: list[dict], texts: list[dict], tolerance_in: float,
) -> list[dict]:
    if group_kind == "card_row":
        return _card_row_alignment_hits(
            slide_index, group_number, group, texts, tolerance_in,
        )
    if group_kind == "card_column":
        return _card_column_alignment_hits(
            slide_index, group_number, group, tolerance_in,
        )
    if group_kind == "text_row":
        hit = _alignment_hit(
            slide_index, group_number, "同类文本上边缘", group,
            [bbox_of(shape)[1] for shape in group], tolerance_in,
        )
        return [hit] if hit else []
    hit = _text_column_alignment_hit(
        slide_index, group_number, group, tolerance_in,
    )
    return [hit] if hit else []


@checker("repeated_card_align", category=CAT, default_level="should",
         default_weight=1.0)
def repeated_card_align(state: dict, tolerance_in: float = 0.08,
                        marker_tolerance_in: float = 0.04,
                        title_tolerance_in: float = 0.05) -> CheckResult:
    """Repeated local groups and list markers should share visual anchors."""
    sw, sh = (float(v) for v in state["deck"]["slide_size_in"])
    offenders = []
    group_slides = 0
    groups_checked = 0
    for slide in state.get("slides") or []:
        all_shapes = list(slide.get("shapes") or [])
        texts, card_groups, groups = _slide_alignment_groups(all_shapes, sw, sh)
        slide_index = int(slide.get("slide_index", 0))
        list_hits, list_group_count = _list_alignment_hits(
            slide_index, texts, len(groups) + 1, marker_tolerance_in,
        )
        title_hits, title_group_count = _card_title_alignment_hits(
            slide_index, [grp for _kind, grp in card_groups], texts,
            len(groups) + list_group_count + 1, title_tolerance_in,
        )
        extra_group_count = list_group_count + title_group_count
        if not groups and not extra_group_count:
            continue
        group_slides += 1
        slide_hits = list_hits + title_hits
        groups_checked += len(groups) + extra_group_count
        for group_number, (group_kind, group) in enumerate(groups, 1):
            slide_hits.extend(_group_alignment_hits(
                slide_index, group_number, group_kind,
                group, texts, tolerance_in,
            ))
        offenders.extend(slide_hits)
    if not group_slides:
        return na("repeated_card_align", "没有可比较的重复对象组")
    bad_slides = {item["slide"] for item in offenders}
    if not offenders:
        return ok("repeated_card_align",
                  f"{group_slides} 页、{groups_checked} 组重复对象的对齐与间距一致",
                  {"groups_checked": groups_checked,
                   "pages_checked": group_slides})
    score = max(0.0, 1.0 - len(bad_slides) / group_slides)
    return partial(
        "repeated_card_align", score,
        f"{len(bad_slides)}/{group_slides} 页重复对象或列表未对齐",
        {"offenders": offenders[:40], "tolerance_in": tolerance_in,
         "marker_tolerance_in": marker_tolerance_in,
         "title_tolerance_in": title_tolerance_in,
         "groups_checked": groups_checked},
    )


def _shape_max_para_font_pt(shape: dict, default: float = 14.0) -> float:
    return max(
        (
            float(para.get("font_pt"))
            for para in shape.get("paragraphs") or []
            if isinstance(para.get("font_pt"), (int, float))
        ),
        default=default,
    )


def _orphan_wrap_hit(
    slide_index: int | None, shape: dict, min_chars: int,
    recurring_pos, recurring_text, row_anchors,
) -> tuple[bool, dict | None]:
    text = (shape.get("text") or "").strip()
    if len(_compact(text)) < min_chars or _cjk_ratio(text) < 0.5:
        return False, None
    if chrome_reason(shape, recurring_pos, recurring_text, row_anchors):
        return False, None
    tmx = shape.get("text_metrics") or {}
    if tmx.get("word_wrap") is False or not tmx.get("measured"):
        return False, None
    line_count = int(tmx.get("measured_line_count") or 0)
    last_width_in = tmx.get("measured_last_line_width_in")
    if line_count < 2 or not isinstance(last_width_in, (int, float)):
        return False, None
    font_pt = _shape_max_para_font_pt(shape)
    last_width_pt = float(last_width_in) * 72.0
    if not 0 < last_width_pt < 1.7 * font_pt:
        return True, None
    return True, {
        "slide": slide_index,
        "shape": shape.get("id"),
        "text": text[:60],
        "last_line": str(tmx.get("measured_last_line_text") or ""),
        "last_line_width_pt": round(last_width_pt, 1),
        "source": "rendered",
    }


@checker("orphan_wrap", category=CAT, default_level="should", default_weight=1.0)
def orphan_wrap(state: dict, min_chars: int = 8) -> CheckResult:
    """A rendered Chinese wrap leaving a very short final line is a defect."""
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        row_anchors = footer_row_anchors(slide)
        slide_idx = slide.get("slide_index")
        for shape in slide.get("shapes") or []:
            counted, hit = _orphan_wrap_hit(
                slide_idx, shape, min_chars,
                recurring_pos, recurring_text, row_anchors,
            )
            if counted:
                total += 1
            if hit is not None:
                offenders.append(hit)
    if not total:
        return na("orphan_wrap", "没有可检查换行的中文段落")
    if not offenders:
        return ok("orphan_wrap", f"{total} 个中文文本框未见单字孤行")
    score = max(0.0, 1.0 - len(offenders) / total)
    return partial(
        "orphan_wrap", score,
        f"{len(offenders)}/{total} 个文本框存在渲染实测短孤行",
        {"offenders": offenders},
    )


def _first_tight_para_spacing(shape: dict, min_multiple: float) -> float | None:
    for para in shape.get("paragraphs") or []:
        if not (para.get("text") or "").strip():
            continue
        spacing = para.get("line_spacing")
        if spacing is None:
            continue
        try:
            value = float(spacing)
        except (TypeError, ValueError):
            continue
        if value < min_multiple:
            return value
    return None


@checker("tight_line_spacing", category=CAT, default_level="should",
         default_weight=1.0)
def tight_line_spacing(state: dict, min_multiple: float = 0.9) -> CheckResult:
    """Paragraphs that wrap should not be set tighter than 0.9×."""
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        row_anchors = footer_row_anchors(slide)
        for shape in slide.get("shapes") or []:
            text = (shape.get("text") or "").strip()
            if not text or chrome_reason(
                shape, recurring_pos, recurring_text, row_anchors,
            ):
                continue
            tmx = shape.get("text_metrics") or {}
            if not tmx.get("measured") or int(tmx.get("measured_line_count") or 0) < 2:
                continue
            total += 1
            tight = _first_tight_para_spacing(shape, min_multiple)
            if tight is not None:
                offenders.append({
                    "slide": slide.get("slide_index"),
                    "shape": shape.get("id"),
                    "line_spacing": round(tight, 3),
                    "text": text[:60],
                })
    if not total:
        return na("tight_line_spacing", "没有可检查行距的多行文本")
    if not offenders:
        return ok("tight_line_spacing", f"{total} 个多行文本框行距正常")
    score = max(0.0, 1.0 - len(offenders) / total)
    return partial(
        "tight_line_spacing", score,
        f"{len(offenders)}/{total} 个文本框行距小于 {min_multiple:g} 倍",
        {"offenders": offenders[:20], "min_multiple": min_multiple},
    )


def _opaque_plate(shape: dict, slide_size) -> bool:
    """A filled shape that paints a surface, not a tint or the page itself."""
    if str(shape.get("type") or "") != "shape":
        return False
    fill = shape.get("fill") or {}
    if not fill.get("hex"):
        return False
    alpha = fill.get("alpha")
    if isinstance(alpha, (int, float)) and float(alpha) < 0.9:
        return False
    slide_w, slide_h = slide_size
    _x, _y, width, height = bbox_of(shape)
    return not (width >= slide_w - 0.01 and height >= slide_h - 0.01)


def _shape_plate_clearances(
    slide_index: int | None, shape: dict, plates: list[dict], min_in: float,
) -> tuple[int, list[dict]]:
    ink = (shape.get("text_metrics") or {}).get("measured_text_ink_bbox_in")
    if not (isinstance(ink, (list, tuple)) and len(ink) == 4):
        return 0, []
    tx, _ty, tw, _th = bbox_of(shape)
    ink_top = float(ink[1])
    shape_z = int(shape.get("z") or 0)
    checked = 0
    hits = []
    for plate in plates:
        if int(plate.get("z") or 0) >= shape_z:
            continue
        px, py, pw, ph = bbox_of(plate)
        if min(tx + tw, px + pw) - max(tx, px) <= 0.05 * tw:
            continue
        gap = ink_top - (py + ph)
        if gap < 0:
            continue
        checked += 1
        if gap < min_in:
            hits.append({
                "slide": slide_index,
                "shape": shape.get("id"),
                "card": plate.get("id"),
                "clearance_pt": round(gap * 72.0, 2),
                "text": (shape.get("text") or "")[:60],
            })
    return checked, hits


@checker("card_text_clearance", category=CAT, default_level="should",
         default_weight=1.0)
def card_text_clearance(state: dict, min_pt: float = 2.0) -> CheckResult:
    """A card should not crowd the line printed directly beneath it."""
    slide_size = state["deck"]["slide_size_in"]
    min_in = float(min_pt) / 72.0
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        plates = [
            s for s in slide.get("shapes") or [] if _opaque_plate(s, slide_size)
        ]
        if not plates:
            continue
        slide_idx = slide.get("slide_index")
        for shape in slide.get("shapes") or []:
            checked, hits = _shape_plate_clearances(
                slide_idx, shape, plates, min_in,
            )
            total += checked
            offenders.extend(hits)
    if not total:
        return na("card_text_clearance", "本 deck 没有落在卡片下方的文字")
    if not offenders:
        return ok("card_text_clearance", f"{total} 处卡片下方文字间距充足")
    worst = min(o["clearance_pt"] for o in offenders)
    return partial(
        "card_text_clearance", max(0.0, 1.0 - len(offenders) / total),
        f"{len(offenders)}/{total} 处文字与上方卡片间距不足（最窄 {worst}pt）",
        {"offenders": offenders[:20], "min_pt": min_pt},
    )


#: `text_within_card`'s default crossing tolerance (2pt).
CARD_EDGE_TOUCH_IN = 2.0 / 72.0


#: Ink closer than this to a table-cell edge reaches the rule line.
GRID_CELL_MIN_PADDING_IN = 0.02


def _is_grid_cell(card: dict, slide: dict, max_gutter_in: float = 0.15,
                  align_in: float = 0.03) -> bool:
    """A plate that abuts an equally sized neighbour, as table cells do."""
    cx, cy, cw, ch = bbox_of(card)
    for other in slide.get("shapes") or []:
        if other is card or str(other.get("type") or "") != "shape":
            continue
        if _has_text(other) or not _is_fill(other):
            continue
        ox, oy, ow, oh = bbox_of(other)
        if abs(oy - cy) < align_in and abs(oh - ch) < align_in:
            if (-align_in < ox - (cx + cw) < max_gutter_in
                    or -align_in < cx - (ox + ow) < max_gutter_in):
                return True
        if abs(ox - cx) < align_in and abs(ow - cw) < align_in:
            if (-align_in < oy - (cy + ch) < max_gutter_in
                    or -align_in < cy - (oy + oh) < max_gutter_in):
                return True
    return False


def _corroborated_vertical_overflow(
    shape: dict, card_box: tuple[float, float, float, float],
) -> bool:
    tmx = shape.get("text_metrics") or {}
    line_box = tmx.get("measured_text_bbox_in")
    if not (isinstance(line_box, (list, tuple)) and len(line_box) == 4):
        return False
    _cx, cy, _cw, ch = card_box
    _sx, sy, _sw, sh = bbox_of(shape)
    _lx, ly, _lw, lh = (float(value) for value in line_box)
    size_pt = _last_run_size_pt(shape) or 0.0
    allowed = max(2.0 / 72.0, 0.2 * size_pt / 72.0)
    over_top = ly < cy - allowed and sy < cy - allowed
    over_bottom = ly + lh > cy + ch + allowed and sy + sh > cy + ch + allowed
    return over_top or over_bottom


def _repeated_compact_pill(
    card: dict, cw: float, ch: float, slide: dict,
) -> bool:
    fill = (card.get("fill") or {}).get("hex")
    peers = 0
    for other in slide.get("shapes") or []:
        if str(other.get("type") or "") != "shape":
            continue
        _ox, _oy, ow, oh = bbox_of(other)
        same_pill = (
            (other.get("fill") or {}).get("hex") == fill
            and oh <= 0.5
            and ow <= 1.5
            and abs(oh - ch) <= 0.20 * max(ch, 1e-9)
            and 0.5 * cw <= ow <= 2.0 * cw
        )
        if same_pill:
            peers += 1
            if peers >= 3:
                return True
    return False


def _exempt_compact_label_plate(
    card: dict, card_box: tuple[float, float, float, float],
    shape: dict, slide: dict,
) -> bool:
    tmx = shape.get("text_metrics") or {}
    if int(tmx.get("measured_line_count") or 0) > 1:
        return False
    _cx, _cy, cw, ch = card_box
    if ch <= 0.35 and cw / max(ch, 1e-9) >= 4.0:
        return True
    if ch <= 0.5 and cw <= 1.5:
        return _repeated_compact_pill(card, cw, ch, slide)
    return False


def _card_text_worst_padding(
    card_box: tuple[float, float, float, float],
    text_box: tuple[float, float, float, float],
) -> float | None:
    cx, cy, cw, ch = card_box
    tx, ty, tw, th = text_box
    paddings = (tx - cx, ty - cy, (cx + cw) - (tx + tw), (cy + ch) - (ty + th))
    if sum(gap >= 0 for gap in paddings) < 3:
        return None
    inside = [max(gap, 0.0) for gap in paddings if gap >= -CARD_EDGE_TOUCH_IN]
    return min(inside)


def _eligible_card_padding_target(
    slide: dict, shape: dict, slide_size,
    scenery: set[str], recurring_pos, recurring_text, row_anchors,
) -> tuple[dict, str, float] | None:
    if not _has_text(shape):
        return None
    if chrome_reason(shape, recurring_pos, recurring_text, row_anchors):
        return None
    if _connector_glyphs_only(shape.get("text")):
        return None
    ink_box = _measured_text_ink_bbox(shape)
    text_box = ink_box or text_content_bbox(shape)
    if text_box is None:
        return None
    card = (
        _matching_text_plate(slide, shape, slide_size, text_box)
        or _card_under(slide, shape, slide_size)
    )
    if card is None or str(card.get("id")) in scenery:
        return None
    card_box = bbox_of(card)
    if _corroborated_vertical_overflow(shape, card_box):
        return None
    if _exempt_compact_label_plate(card, card_box, shape, slide):
        return None
    worst = _card_text_worst_padding(card_box, text_box)
    if worst is None:
        return None
    basis = "raster_ink" if ink_box else "text_frame"
    return card, basis, worst


@checker("card_padding", category=CAT, default_level="should", default_weight=1.0)
def card_padding(state: dict, min_in: float = 0.06) -> CheckResult:
    """Text still on its card should keep a small inset from the plate edge."""
    slide_size = state["deck"]["slide_size_in"]
    recurring_pos = recurring_positions(state)
    recurring_text = recurring_text_keys(state)
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        row_anchors = footer_row_anchors(slide)
        scenery = _scenery_tiles(slide, slide_size=tuple(slide_size))
        for shape in slide.get("shapes") or []:
            target = _eligible_card_padding_target(
                slide, shape, slide_size, scenery,
                recurring_pos, recurring_text, row_anchors,
            )
            if target is None:
                continue
            card, basis, worst = target
            total += 1
            limit = (
                min(min_in, GRID_CELL_MIN_PADDING_IN)
                if _is_grid_cell(card, slide) else min_in
            )
            if worst < limit:
                offenders.append({
                    "slide": slide.get("slide_index"),
                    "shape": shape.get("id"),
                    "card": card.get("id"),
                    "padding_in": round(worst, 4),
                    "padding_basis": basis,
                    "text": (shape.get("text") or "")[:60],
                })
    if not total:
        return na("card_padding", "没有落在卡片上的文本")
    if not offenders:
        return ok("card_padding", f"{total} 个卡片内文本均保留内边距")
    score = max(0.0, 1.0 - len(offenders) / total)
    return partial(
        "card_padding", score,
        f"{len(offenders)}/{total} 个卡片内文本过于贴边",
        {"offenders": offenders, "min_in": min_in,
         "checked": total, "offender_count": len(offenders)},
    )
