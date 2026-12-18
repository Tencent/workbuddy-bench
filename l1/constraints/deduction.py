"""Compute per-slide L1 deductions from individual defect instances."""

from __future__ import annotations

import math

DEDUCTION_VERSION = "d28-extraction-and-grazes"

CONTENT = frozenset({
    "within_canvas", "nested_card_overflow", "text_within_card",
    "table_text_overflow", "footer_card_boundary", "no_hidden_text",
    "no_visual_occlusion", "no_overlap", "fill_overlap"})
CRAFT = frozenset({
    "image_aspect_ratio", "image_resolution", "card_padding",
    "nested_card_padding", "orphan_wrap"})
DELIVERY = frozenset({"no_placeholder_text", "embedded_image_decode"})
PAGE_KILL = frozenset({"no_empty_slide"})
WHOLE_PAGE = frozenset({"editable_ratio"})
WHITESPACE = frozenset({"whitespace_service"})

BASE = {"content": 0.45, "craft": 0.08, "delivery": 0.20, "whole_page": 0.30,
        "whitespace": 0.30}
BASE_OVERRIDE = {"orphan_wrap": 0.04}
CONTENT_M_FLOOR = 0.25
DECAY = 0.6
PAGE_CAP = 0.8
W_MIN = 0.6
W_SCALE = 2.0
BODY_SHARE = 0.9 * 0.78
TAIL_FRACTION = 0.2
ALPHA = 0.5

SCORED_CHECKERS = CONTENT | CRAFT | DELIVERY | PAGE_KILL | WHOLE_PAGE | WHITESPACE


def params() -> dict:
    return {"version": DEDUCTION_VERSION, "base": dict(BASE),
            "base_override": dict(BASE_OVERRIDE),
            "content_m_floor": CONTENT_M_FLOOR, "decay": DECAY,
            "page_cap": PAGE_CAP, "w_min": W_MIN, "w_scale": W_SCALE,
            "body_share": round(BODY_SHARE, 4),
            "tail_fraction": TAIL_FRACTION, "alpha": ALPHA}


def g(x, a, b) -> float:
    """0 at or below `a`, 1 at or above `b`, linear in between."""
    if x is None:
        return 0.0
    x = float(x)
    if b <= a:
        return 1.0 if x > a else 0.0
    return max(0.0, min(1.0, (x - a) / (b - a)))


def _num(o: dict, *keys):
    for k in keys:
        v = o.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def _out_of_canvas_share(o: dict, slide_size) -> float:
    box = o.get("effective_bbox") or o.get("bbox")
    if not (isinstance(box, (list, tuple)) and len(box) == 4) or not slide_size:
        return 1.0
    x, y, w, h = (float(v) for v in box)
    sw, sh = (float(v) for v in slide_size)
    area = max(w, 0) * max(h, 0)
    if area <= 0:
        return 1.0
    iw = max(0.0, min(x + w, sw) - max(x, 0.0))
    ih = max(0.0, min(y + h, sh) - max(y, 0.0))
    return 1.0 - iw * ih / area


def _text_card_severity(o: dict) -> float:
    em = _num(o, "overflow_em")
    if em is None:
        pt, size = _num(o, "overflow_pt"), _num(o, "size_pt") or 12.0
        em = (pt / size) if pt is not None else None
    return g(em, 0.3, 2.0) if em is not None else 0.5


def _overflow_severity(name: str, o: dict, ctx: dict) -> float | None:
    if name == "within_canvas":
        return g(_out_of_canvas_share(o, ctx["slide_size"]), 0.02, 0.5)
    if name == "nested_card_overflow":
        inside = _num(o, "inside_share")
        return g(1.0 - inside, 0.2, 0.6) if inside is not None else 0.5
    if name == "text_within_card":
        return _text_card_severity(o)
    if name == "table_text_overflow":
        return _num(o, "severity_score") or 0.5
    if name == "footer_card_boundary":
        out = _num(o, "outside_card_pt")
        return g(out / 14.4, 0.3, 1.0) if out is not None else 0.5
    return None


def _occlusion_severity(name: str, o: dict) -> float | None:
    if name == "no_hidden_text":
        return 1.0
    if name == "no_visual_occlusion":
        hidden, total = _num(o, "hidden_lines"), _num(o, "lines_total")
        if hidden is not None and total:
            return min(1.0, hidden / total)
        return g(_num(o, "coverage"), 0.3, 0.8)
    if name == "no_overlap":
        cov = _num(o, "text_coverage", "coverage", "overlap_share")
        if str(o.get("severity")) == "hard":
            return max(0.6, cov or 0.0)
        return g(cov, 0.05, 0.5)
    if name == "fill_overlap":
        return max(g(_num(o, "overlap_share"), 0.15, 0.5),
                   g(_num(o, "overlap_depth_pt"), 2.0, 12.0))
    return None


def _craft_and_page_severity(name: str, o: dict) -> float:
    if name in ("image_aspect_ratio", "image_resolution"):
        s = _num(o, "score")
        return 1.0 - s if s is not None else 0.5
    if name == "card_padding":
        p = _num(o, "padding_in")
        return 1.0 - max(0.0, min(1.0, p / 0.06)) if p is not None else 0.5
    if name == "nested_card_padding":
        p = _num(o, "min_gap_pt")
        return 1.0 - max(0.0, min(1.0, p / 6.0)) if p is not None else 0.5
    if name == "accent_consistency":
        return g(_num(o, "delta_e00"), 8.0, 18.0)
    if name == "editable_ratio":
        return max(0.0, min(1.0, _num(o, "image_coverage") or 1.0))
    return 1.0


def severity(name: str, o: dict, ctx: dict) -> float:
    """m_i in [0, 1] for one offender of checker `name`."""
    over = _overflow_severity(name, o, ctx)
    if over is not None:
        return over
    occ = _occlusion_severity(name, o)
    if occ is not None:
        return occ
    return _craft_and_page_severity(name, o)


def object_ids(o: dict) -> list[str]:
    ids = []
    for k in ("shape", "shape_id", "child"):
        if o.get(k) is not None:
            ids.append(str(o[k]))
    if isinstance(o.get("shapes"), list):
        ids += [str(v) for v in o["shapes"] if v is not None]
    return list(dict.fromkeys(ids))


def weight(ids: list[str], ctx: dict) -> float:
    areas = [ctx["areas"][i] for i in ids if ctx["areas"].get(i)]
    if not areas or ctx["body_area"] <= 0:
        return 1.0
    share = min(areas) / ctx["body_area"]
    return max(W_MIN, min(1.0, math.sqrt(share) * W_SCALE))


def klass(name: str) -> str | None:
    if name in CONTENT:
        return "content"
    if name in CRAFT:
        return "craft"
    if name in DELIVERY:
        return "delivery"
    if name in WHOLE_PAGE:
        return "whole_page"
    if name in WHITESPACE:
        return "whitespace"
    return None


def _slide_size(deck: dict):
    size = (deck or {}).get("slide_size_in")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        return float(size[0]), float(size[1])
    w, h = (deck or {}).get("slide_width_in"), (deck or {}).get("slide_height_in")
    return (float(w), float(h)) if w and h else (13.333, 7.5)


def _shape_areas(slide: dict) -> dict[str, float]:
    areas: dict[str, float] = {}
    for s in slide.get("shapes") or []:
        bbox = s.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            areas[str(s.get("id"))] = max(0.0, float(bbox[2])) * max(0.0, float(bbox[3]))
    return areas


def _offenders_for_result(r, cls: str) -> list[dict]:
    if cls == "whitespace":
        return [{"_fallback": True}]
    found = [o for o in (r.evidence or {}).get("offenders") or [] if isinstance(o, dict)]
    return found or [{"_fallback": True}]


def _result_deduction_items(r, ctx: dict) -> tuple[str | None, list[dict]]:
    if r.status not in ("ok", "degraded") or r.score >= 1.0:
        return None, []
    if float(getattr(r, "weight", 1.0) or 0.0) <= 0:
        return None, []
    if r.name in PAGE_KILL:
        return r.name, []
    if r.name == "no_placeholder_text" and (r.evidence or {}).get("fallback_slides"):
        return "fallback_slide", []
    cls = klass(r.name)
    if cls is None:
        return None, []
    items = []
    for o in _offenders_for_result(r, cls):
        m = (1.0 - r.score) if o.get("_fallback") else severity(r.name, o, ctx)
        if cls == "content":
            m = max(CONTENT_M_FLOOR, m)
        if m <= 0:
            continue
        ids = object_ids(o)
        w = 1.0 if cls in ("whole_page", "whitespace") else weight(ids, ctx)
        base = BASE_OVERRIDE.get(r.name, BASE[cls])
        items.append({
            "check": r.name, "class": cls, "m": round(m, 4),
            "w": round(w, 4), "p": base * m * w, "ids": ids,
            "text": str(o.get("text") or o.get("reason") or "")[:40],
        })
    return None, items


def _dedup_content_items(items: list[dict]) -> tuple[list[dict], int]:
    charged_objects: set[str] = set()
    kept = []
    deduped = 0
    for it in sorted(items, key=lambda x: -x["p"]):
        if it["class"] == "content" and it["ids"]:
            if charged_objects.intersection(it["ids"]):
                deduped += 1
                continue
            charged_objects.update(it["ids"])
        kept.append(it)
    return kept, deduped


def page_deductions(results, slide: dict, deck: dict) -> dict:
    """Score one page from the slide-local check results run on its view.

    A checker whose configured weight is 0 is disabled and charges nothing; any
    positive weight does not scale the deduction - B_class does.
    """
    sw, sh = _slide_size(deck)
    ctx = {"slide_size": (sw, sh), "body_area": sw * sh * BODY_SHARE,
           "areas": _shape_areas(slide)}
    items = []
    killed = None
    for r in results:
        kill_reason, r_items = _result_deduction_items(r, ctx)
        if kill_reason is not None:
            killed = kill_reason
        items.extend(r_items)

    kept, deduped = _dedup_content_items(items)

    total = 0.0
    by_check: dict[str, int] = {}
    for it in sorted(kept, key=lambda x: -x["p"]):
        k = by_check.get(it["check"], 0)
        it["charged"] = it["p"] * DECAY ** k
        by_check[it["check"]] = k + 1
        total += it["charged"]
    score = 0.0 if killed else 1.0 - min(PAGE_CAP, total)
    return {"score": round(score, 4), "deduction": round(total, 4),
            "killed": killed,
            "items": [{**it, "p": round(it["p"], 4), "charged": round(it["charged"], 4)}
                      for it in sorted(kept, key=lambda x: -x["charged"])],
            "deduped": deduped}


def deck_score(page_scores: list[float]) -> float:
    if not page_scores:
        return float("nan")
    tail_n = max(1, math.floor(len(page_scores) * TAIL_FRACTION))
    tail = sorted(page_scores)[:tail_n]
    return ALPHA * sum(page_scores) / len(page_scores) + (1 - ALPHA) * sum(tail) / tail_n
