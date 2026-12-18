"""Calibrated L3 post-processing (activated under `--profile calibrated`).

Controlled by `DESKEVAL_PROFILE=calibrated` or `DESKEVAL_L3_CALIBRATION=1`
(disable explicitly via `DESKEVAL_L3_CALIBRATION=0`). Keeps the `paper-192x12`
baseline untouched by default.

Calibrations included:
1. `template_tendency` boundary & structural-role exemption
   (`template-boundary-agenda-section-1`): first/last slide (when `count > 1`)
   and `cover` / `agenda` / `section` / `closing` slides do not participate in
   `template_tendency` scoring or negative deduction, with slide weights
   renormalized.
2. Native PPTX geometry counter-evidence gate (`pptx-alignment-gate-1`):
   refutes false `comp_*_alignment` VLM claims when authored PPTX shape/textbox
   geometry proves exact alignment (<= 3.5 pt vertical center/top offset for
   markers, or aligned left/gap anchors for proportional/stepped card stacks
   or aligned card outer bounds).
3. Alignment root-cause deduplication (`alignment-root-cause-dedup-1`): merges
   repeated per-item alignment restatements on the same slide so multi-bullet
   lists are not charged repeatedly for one design choice.
"""
from __future__ import annotations

import copy
import difflib
import math
import os
import re
from typing import Any

EXEMPT_TEMPLATE_ROLES = frozenset({"cover", "agenda", "section", "closing"})
TEMPLATE_POLICY_VERSION = "template-boundary-agenda-section-1"
ALIGN_GATE_VERSION = "pptx-alignment-gate-1"
ALIGN_DEDUP_VERSION = "alignment-root-cause-dedup-1"

ALIGNMENT_CODES = frozenset({
    "comp_element_alignment",
    "comp_numbering_alignment",
    "comp_ordered_marker_alignment",
    "comp_unordered_marker_alignment",
    "comp_repeated_title_alignment",
})
MARKER_ALIGNMENT_CODES = frozenset({
    "comp_numbering_alignment",
    "comp_ordered_marker_alignment",
    "comp_unordered_marker_alignment",
})
SCOPES = ("localized", "regional", "page_wide")
SEVERITY_RANK = {"minor": 0, "moderate": 1, "severe": 2}

_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"|“[^”]*”|‘[^’]*’|「[^」]*」|（[^）]*）|\([^)]*\)")
_DIGITS_RE = re.compile(r"\d+")
_SPACE_PUNCT_RE = re.compile(r"[\s,，.。;；:：、/\-–—]+")
_LOCATION_RE = re.compile(
    r"左右两个|左右两侧|左侧|右侧|中间|中央|左栏|右栏|左列|右列|左边|右边|上方|下方|顶部|底部|右上角|左上角|"
    r"右下角|左下角|第[一二三四五六七八九十]+(?:张|个|项|列|栏|行|条)?|编号|序号|"
    r"[橙蓝黄绿红紫灰黑白青粉]色|"
    r"\b(?:left|right|middle|central|center|centre|upper|bottom|top|first|second|third|fourth|fifth|"
    r"sixth|last|column|row|card|section|panel|box|orange|blue|yellow|green|red|purple|grey|gray|"
    r"black|white|teal|pink|the|in|of|a|an)\b",
    re.I,
)
_CROSS_REF_RE = re.compile(
    r"^\s*(?:similar(?:ly)?\s+to\b|likewise\b|as\s+in\s+the\b|与.{0,8}类似|同.{0,6}(?:一样|相同))",
    re.I,
)
_MARKER_TEXT_RE = re.compile(
    r"^(?:[0-9]{1,2}[.)、]?|[A-Za-z][.)、]?|[一二三四五六七八九十]{1,2}[、.]?|[①②③④⑤⑥⑦⑧⑨⑩]|[•·▪▸►★☆✦✧❖])$"
)
_MARKER_GEOM_SET = frozenset({
    "ellipse", "oval", "star4", "star5", "star6", "star8", "diamond",
    "roundRect", "rect", "triangle", "rightArrow", "chevron",
})


def calibration_enabled() -> bool:
    explicit = os.environ.get("DESKEVAL_L3_CALIBRATION", "").strip().lower()
    if explicit in ("1", "true", "yes"):
        return True
    if explicit in ("0", "false", "no"):
        return False
    return os.environ.get("DESKEVAL_PROFILE", "").strip().lower() == "calibrated"


def _obs_text(ev: dict[str, Any]) -> str:
    val = ev.get("observation")
    return val if isinstance(val, str) else ""


def _same_claim_key(text: str) -> str:
    return _SPACE_PUNCT_RE.sub("", _DIGITS_RE.sub("", _QUOTED_RE.sub("", text))).casefold()


def _instance_key(text: str) -> str:
    return _SPACE_PUNCT_RE.sub("", _LOCATION_RE.sub("", _DIGITS_RE.sub("", _QUOTED_RE.sub("", text)))).casefold()


def _seq_ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if (a and b) else 0.0


def _alignment_relation(a: dict[str, Any], b: dict[str, Any], instance_ratio: float = 0.85) -> str | None:
    if a.get("reason_code") != b.get("reason_code") or a.get("reason_code") not in ALIGNMENT_CODES:
        return None
    if a.get("polarity") != "negative" or b.get("polarity") != "negative":
        return None
    ta, tb = _obs_text(a), _obs_text(b)
    if not ta or not tb:
        return None
    if _same_claim_key(ta) == _same_claim_key(tb):
        return "same_claim"
    if _CROSS_REF_RE.search(ta) or _CROSS_REF_RE.search(tb):
        return "same_root_cause"
    if _seq_ratio(_instance_key(ta), _instance_key(tb)) >= instance_ratio:
        return "same_root_cause"
    return None


def _ev_rank(ev: dict[str, Any]) -> tuple[int, int]:
    sev = SEVERITY_RANK.get(str(ev.get("severity") or ""), 1)
    sc = SCOPES.index(ev["scope"]) if ev.get("scope") in SCOPES else 0
    return (sev, sc)


def _merge_alignment_group(
    items: list[dict[str, Any]], grp: list[int], promote_scope: bool
) -> tuple[dict[str, Any], dict[str, Any]]:
    kinds = {_alignment_relation(items[i], items[j]) for n, i in enumerate(grp) for j in grp[n + 1 :]}
    kind = "same_root_cause" if "same_root_cause" in kinds else "same_claim"
    rep = max(grp, key=lambda i: (_ev_rank(items[i]), -i))
    merged = copy.deepcopy(items[rep])
    scope_before = merged.get("scope")
    if promote_scope and kind == "same_root_cause" and scope_before in SCOPES[:-1]:
        merged["scope"] = SCOPES[SCOPES.index(scope_before) + 1]
    merged["dedup_version"] = ALIGN_DEDUP_VERSION
    merged["dedup_kind"] = kind
    merged["source_bboxes"] = [items[i].get("bbox") for i in grp if isinstance(items[i].get("bbox"), list)]
    merged["source_evidence"] = [copy.deepcopy(items[i]) for i in grp]
    audit = {
        "kind": kind,
        "reason_code": merged.get("reason_code"),
        "representative_index": rep,
        "source_indices": list(grp),
        "scope_before": scope_before,
        "scope_after": merged.get("scope"),
    }
    return merged, audit


def deduplicate_alignment_evidence(
    evidence: list[dict[str, Any]], *, promote_scope: bool = True
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    items = list(evidence or [])
    groups: list[list[int]] = []
    for idx, item in enumerate(items):
        if item.get("reason_code") not in ALIGNMENT_CODES or item.get("polarity") != "negative":
            groups.append([idx])
            continue
        matches = [g for g in groups if all(_alignment_relation(items[j], item) for j in g)]
        if matches:
            matches[0].append(idx)
        else:
            groups.append([idx])

    active: list[dict[str, Any]] = []
    audit_groups: list[dict[str, Any]] = []
    for grp in groups:
        if len(grp) == 1:
            active.append(copy.deepcopy(items[grp[0]]))
        else:
            merged, audit = _merge_alignment_group(items, grp, promote_scope)
            active.append(merged)
            audit_groups.append(audit)
    return active, {
        "version": ALIGN_DEDUP_VERSION,
        "input_count": len(items),
        "output_count": len(active),
        "suppressed_count": len(items) - len(active),
        "groups": audit_groups,
    }


def _shape_pt_box(shape: dict[str, Any]) -> tuple[float, float, float, float] | None:
    raw = shape.get("bbox")
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        x, y, w, h = (float(v) * 72.0 for v in raw)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
        return None
    return (x, y, x + w, y + h)


def _ev_pt_box(
    ev: dict[str, Any], sw_in: float, sh_in: float, pad_pt: float = 18.0
) -> tuple[float, float, float, float] | None:
    raw = ev.get("bbox")
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    sw_pt, sh_pt = sw_in * 72.0, sh_in * 72.0
    return (
        max(0.0, (x1 / 1000.0) * sw_pt - pad_pt),
        max(0.0, (y1 / 1000.0) * sh_pt - pad_pt),
        min(sw_pt, (x2 / 1000.0) * sw_pt + pad_pt),
        min(sh_pt, (y2 / 1000.0) * sh_pt + pad_pt),
    )


def _box_intersects(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _is_marker_candidate(shape: dict[str, Any], box: tuple[float, float, float, float]) -> bool:
    w, h = box[2] - box[0], box[3] - box[1]
    if w > 90.0 or h > 72.0:
        return False
    txt = (shape.get("text") or "").strip()
    if txt:
        return bool(_MARKER_TEXT_RE.fullmatch(txt))
    if shape.get("type") == "picture":
        return w <= 36.0 and h <= 36.0
    geom = str(shape.get("geometry") or "").removeprefix("preset:")
    fill = shape.get("fill") or {}
    return geom in _MARKER_GEOM_SET and bool(fill.get("hex") or fill.get("type")) and w <= 42.0 and h <= 42.0


def _is_body_text_candidate(shape: dict[str, Any], box: tuple[float, float, float, float]) -> bool:
    txt = re.sub(r"\s+", "", str(shape.get("text") or ""))
    if len(txt) < 2 or _MARKER_TEXT_RE.fullmatch(txt):
        return False
    return (box[2] - box[0]) >= 36.0


def _marker_pair_aligned(
    m_box: tuple[float, float, float, float],
    body_boxes: list[tuple[float, float, float, float]],
    tol_pt: float = 3.5,
) -> float | None:
    m_cy, m_top = 0.5 * (m_box[1] + m_box[3]), m_box[1]
    nearby = [
        b for b in body_boxes
        if b[0] >= m_box[0] - 6.0
        and (b[0] - m_box[2]) <= 72.0
        and b[3] >= m_box[1] - 24.0
        and b[1] <= m_box[3] + 24.0
    ]
    if not nearby:
        return None
    best = min(min(abs(m_cy - 0.5 * (b[1] + b[3])), abs(m_top - b[1])) for b in nearby)
    if best <= tol_pt:
        return round(best, 2)
    nearby_sorted = sorted(nearby, key=lambda b: b[1])
    for i in range(len(nearby_sorted) - 1):
        b1, b2 = nearby_sorted[i], nearby_sorted[i + 1]
        if abs(b1[0] - b2[0]) <= 8.0 and 0.0 <= (b2[1] - b1[3]) <= 18.0:
            diff = abs(m_cy - 0.5 * (b1[1] + b2[3]))
            if diff <= tol_pt + 1.0:
                return round(diff, 2)
    return None


def _verify_marker_alignment_claim(
    ev: dict[str, Any], slide_state: dict[str, Any], sw_in: float, sh_in: float
) -> dict[str, Any] | None:
    roi = _ev_pt_box(ev, sw_in, sh_in, pad_pt=20.0)
    markers: list[tuple[float, float, float, float]] = []
    bodies: list[tuple[float, float, float, float]] = []
    for sp in slide_state.get("shapes") or []:
        b = _shape_pt_box(sp)
        if b is None:
            continue
        if _is_body_text_candidate(sp, b):
            bodies.append(b)
        if (roi is None or _box_intersects(b, roi)) and _is_marker_candidate(sp, b):
            markers.append(b)
    if not markers or not bodies:
        return None
    offsets: list[float] = []
    for mb in markers:
        off = _marker_pair_aligned(mb, bodies, tol_pt=3.5)
        if off is None:
            return None
        offsets.append(off)
    if len(markers) >= 2:
        col_clusters = {round(0.5 * (mb[0] + mb[2]) / 3.0) for mb in markers}
        row_clusters = {round(0.5 * (mb[1] + mb[3]) / 3.0) for mb in markers}
        if len(col_clusters) >= len(markers) and len(row_clusters) >= len(markers):
            return None
    return {
        "version": ALIGN_GATE_VERSION,
        "decision": "refute",
        "kind": "marker_geometry_aligned",
        "marker_count": len(markers),
        "max_offset_pt": max(offsets),
    }


def _collect_card_plates(
    slide_state: dict[str, Any], roi: tuple[float, float, float, float] | None, sw_in: float, sh_in: float
) -> list[tuple[float, float, float, float]]:
    max_area = 0.65 * (sw_in * sh_in * 72.0 * 72.0)
    plates: list[tuple[float, float, float, float]] = []
    for sp in slide_state.get("shapes") or []:
        if (sp.get("text") or "").strip() or sp.get("type") in ("picture", "group", "connector"):
            continue
        fill, line = sp.get("fill") or {}, sp.get("line") or {}
        if not (fill.get("hex") or line.get("hex")):
            continue
        b = _shape_pt_box(sp)
        if b is None:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if w >= 72.0 and h >= 32.0 and (w * h) <= max_area and (roi is None or _box_intersects(b, roi)):
            plates.append(b)
    return plates


def _check_stepped_tier_cards(plates: list[tuple[float, float, float, float]]) -> dict[str, Any] | None:
    by_h: dict[int, list[tuple[float, float, float, float]]] = {}
    for b in plates:
        by_h.setdefault(round((b[3] - b[1]) / 3.0), []).append(b)
    for grp in by_h.values():
        if len(grp) < 3:
            continue
        grp_s = sorted(grp, key=lambda b: b[1])
        left_span = max(b[0] for b in grp_s) - min(b[0] for b in grp_s)
        heights = [b[3] - b[1] for b in grp_s]
        gaps = [grp_s[i + 1][1] - grp_s[i][3] for i in range(len(grp_s) - 1)]
        widths = [b[2] - b[0] for b in grp_s]
        steps = [widths[i + 1] - widths[i] for i in range(len(widths) - 1)]
        monotonic = (all(s < -18.0 for s in steps) or all(s > 18.0 for s in steps)) and (max(steps) - min(steps) <= 6.0)
        if left_span <= 2.0 and (max(heights) - min(heights) <= 2.0) and (max(gaps) - min(gaps) <= 3.0) and monotonic:
            return {
                "version": ALIGN_GATE_VERSION,
                "decision": "refute",
                "kind": "intentional_stepped_tier_cards",
                "card_count": len(grp_s),
                "left_span_pt": round(left_span, 2),
            }
    return None


def _verify_card_element_claim(
    ev: dict[str, Any], slide_state: dict[str, Any], sw_in: float, sh_in: float
) -> dict[str, Any] | None:
    obs = _obs_text(ev)
    if not re.search(r"卡片|色块|矩形|容器|cards?|boxes|blocks", obs, re.I):
        return None
    plates = _collect_card_plates(slide_state, _ev_pt_box(ev, sw_in, sh_in, pad_pt=24.0), sw_in, sh_in)
    if len(plates) < 2:
        return None
    if re.search(r"宽度不一致|右(?:侧)?边缘未对齐|不等宽|width|right\s+edge", obs, re.I):
        verdict = _check_stepped_tier_cards(plates)
        if verdict:
            return verdict
    clean = obs.replace("文字卡片", "卡片")
    if (
        not re.search(r"内部|内边距|文字|文本|标题|编号|图标|间距|宽度|左边缘|右边缘", clean, re.I)
        and re.search(r"顶(?:部|端|边)|上边缘|底(?:部|边)|下边缘|高度不一致|高低不一", clean, re.I)
    ):
        top_span = max(b[1] for b in plates) - min(b[1] for b in plates)
        bot_span = max(b[3] for b in plates) - min(b[3] for b in plates)
        if top_span <= 1.5 and bot_span <= 1.5:
            return {
                "version": ALIGN_GATE_VERSION,
                "decision": "refute",
                "kind": "card_outer_bounds_aligned",
                "card_count": len(plates),
                "top_span_pt": round(top_span, 2),
                "bottom_span_pt": round(bot_span, 2),
            }
    return None


def verify_alignment_evidence_item(
    ev: dict[str, Any], slide_state: dict[str, Any] | None, sw_in: float, sh_in: float
) -> dict[str, Any] | None:
    if not isinstance(ev, dict) or ev.get("polarity") != "negative" or not slide_state:
        return None
    code = str(ev.get("reason_code") or "")
    if code in MARKER_ALIGNMENT_CODES:
        return _verify_marker_alignment_claim(ev, slide_state, sw_in, sh_in)
    if code == "comp_element_alignment":
        return _verify_card_element_claim(ev, slide_state, sw_in, sh_in)
    return None


def filter_slide_alignment_evidence(
    evidence: list[dict[str, Any]],
    slide_state: dict[str, Any] | None,
    sw_in: float,
    sh_in: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    refuted: list[dict[str, Any]] = []
    for ev in evidence or []:
        verdict = verify_alignment_evidence_item(ev, slide_state, sw_in, sh_in)
        if verdict and verdict.get("decision") == "refute":
            refuted.append({"evidence": copy.deepcopy(ev), "audit": verdict})
        else:
            kept.append(ev)
    deduped, dedup_audit = deduplicate_alignment_evidence(kept)
    return deduped, refuted, dedup_audit


def template_exempt_reason(slide_index: int, role: str | None, total_slides: int) -> str | None:
    if total_slides > 1:
        if slide_index == 0:
            return "first_page"
        if slide_index == total_slides - 1:
            return "last_page"
    if (role or "") in EXEMPT_TEMPLATE_ROLES:
        return f"role:{role}"
    return None


def renormalize_template_exempt_weights(weights: dict[str, Any]) -> dict[str, float]:
    out = {k: float(v) for k, v in weights.items()}
    exempt_w = out.pop("template_tendency", 0.0)
    kept_sum = sum(out.values())
    if exempt_w > 0 and kept_sum > 0:
        return {k: v / kept_sum for k, v in out.items()}
    return out


def _recompute_dim_result(dim: Any, rubric: Any, new_evidence: list[dict[str, Any]]) -> None:
    from .deduction import compute_dimension_score

    dim.evidence = new_evidence
    dim.reason_codes = list(
        dict.fromkeys(str(e.get("reason_code")) for e in new_evidence if isinstance(e, dict) and e.get("reason_code"))
    )
    sc, ded = compute_dimension_score(rubric.deduction_scoring, new_evidence, lo=rubric.lo, hi=rubric.hi)
    dim.score = sc
    dim.extra["deduction"] = ded


def apply_calibration_to_v3_run(rubric: Any, run: Any, state: dict[str, Any]) -> None:
    deck = state.get("deck") or {}
    sw_in = float(deck.get("slide_width_in") or 13.333)
    sh_in = float(deck.get("slide_height_in") or 7.5)
    state_slides = state.get("slides") or []
    total_slides = len(run.slides)
    for slide in run.slides:
        s_idx = int(slide.slide_index)
        s_state = state_slides[s_idx] if 0 <= s_idx < len(state_slides) else None
        comp_dim = slide.dimension_results.get("composition_alignment")
        if comp_dim is not None and comp_dim.score is not None and "experience_alignment_audit" not in comp_dim.extra:
            deduped, refuted, dedup_audit = filter_slide_alignment_evidence(comp_dim.evidence, s_state, sw_in, sh_in)
            comp_dim.extra["experience_alignment_audit"] = {
                "version": ALIGN_GATE_VERSION, "refuted": refuted, "dedup": dedup_audit,
            }
            if refuted or dedup_audit.get("suppressed_count", 0) > 0:
                _recompute_dim_result(comp_dim, rubric, deduped)
        reason = template_exempt_reason(s_idx, slide.primary_role, total_slides)
        t_dim = slide.dimension_results.get("template_tendency") if reason is not None else None
        if t_dim is not None and not str(t_dim.unjudgeable_reason or "").startswith("template_exempt"):
            orig = t_dim.to_dict()
            t_dim.score = None
            t_dim.evidence = []
            t_dim.reason_codes = []
            t_dim.unjudgeable_reason = f"template_exempt:{reason}"
            t_dim.rationale = "页面类型豁免：封面/目录/章节过渡/首尾页不参与模板化倾向计分。"
            t_dim.extra = {
                "deduction": {"items": [], "exempt": True},
                "template_exemption": {
                    "policy_version": TEMPLATE_POLICY_VERSION, "reason": reason, "original": orig,
                },
            }
