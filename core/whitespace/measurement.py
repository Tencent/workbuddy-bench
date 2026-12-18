"""Score measured whitespace on eligible slides, excluding unavailable predictions."""

from __future__ import annotations

from core.checks import CheckResult, checker, na, ok, partial
from core.whitespace.dedup import deduplicate_defects
from .whitespace_area import WHITESPACE_AREA_VERSION, area_penalty, page_area
from .image_slots import TASK_KEY, task_policy, image_slots

CAT = "layout"

WHITESPACE_KEY = "_whitespace_detect"

WHITESPACE_SCORING_VERSION = WHITESPACE_AREA_VERSION

DEFAULT_TOLERANCE = 0.08
DEFAULT_FULL = 0.35
DEFAULT_MIN_VERIFIED = 0.60


def _slide_size(state: dict):
    deck = state.get("deck") or {}
    size = deck.get("slide_size_in")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        return size
    w, h = deck.get("slide_width_in"), deck.get("slide_height_in")
    return [w, h] if w and h else None


def _label_mode_offenders(index, page: dict, row: dict,
                          issue_page_score: float) -> list[dict]:
    row["score"] = float(issue_page_score)
    active, _ = deduplicate_defects(page.get("defects") or [])
    if active:
        return [{**d, "slide": index, "bbox": d.get("bbox"),
                 "confidence": d.get("confidence")} for d in active]
    return [{"slide": index, "bbox": None, "confidence": page.get("confidence")}]


def _area_mode_offenders(slide: dict, index, page: dict, row: dict,
                         slide_size, policy: dict, params: dict) -> list[dict]:
    exemptions, pending = image_slots(slide, slide_size, policy)
    area = page_area(
        slide, page.get("defects") or [], slide_size,
        min_verified=params["min_verified"],
        exempt_regions=exemptions,
        use_model_confidence=params["use_model_confidence"],
    )
    penalty = area_penalty(area.empty_share, params["tolerance"], params["full"])
    row.update(area.to_dict())
    row.update(exempt_regions=exemptions, exemption_pending=pending)
    row["penalty"] = round(penalty, 4)
    row["score"] = round(1.0 - penalty, 4)
    page_offenders = []
    if penalty > 0:
        page_offenders = [
            {**d.identity, "slide": index, "bbox": bbox, "source_bbox": d.bbox,
             "confidence": d.confidence,
             "verified_empty": round(d.verified_empty, 4),
             "empty_share": round(area.empty_share, 4)}
            for d in area.defects if d.kept for bbox in d.effective_bboxes
        ]
    # Do this after verification: a rejected representative must
    # not suppress a valid source. Also handles pre-fix detections
    # loaded directly from frozen page-result caches.
    page_offenders, row["offender_deduplication"] = deduplicate_defects(page_offenders)
    return page_offenders


def _summarize_whitespace_pages(page_rows: list[dict]) -> tuple[float, list[int], list[int]]:
    score = sum(r["score"] for r in page_rows) / len(page_rows)
    issue_slides = sorted({r["slide"] for r in page_rows if r["label"] == "ISSUE"})
    charged_slides = sorted({r["slide"] for r in page_rows if r["score"] < 1.0})
    return score, issue_slides, charged_slides


@checker("whitespace_service", category=CAT, default_level="should", default_weight=1.0)
def whitespace_service(state: dict, mode: str = "area",
                       tolerance: float = DEFAULT_TOLERANCE,
                       full: float = DEFAULT_FULL,
                       min_verified: float = DEFAULT_MIN_VERIFIED,
                       use_model_confidence: bool = False,
                       issue_page_score: float = 0.5) -> CheckResult:
    """Mean per-page whitespace score over pages the detector labelled.

    UNCERTAIN pages and pages the service failed on are not measured, so they
    leave the denominator. On a one-slide view this is that page's score.
    """
    evidence = state.get(WHITESPACE_KEY) or {}
    if not evidence.get("available"):
        return na("whitespace_service", "留白检测不可用")
    pages = {page.get("page_no"): page for page in evidence.get("pages") or []
             if isinstance(page, dict)}
    slide_size = _slide_size(state)
    policy = task_policy(state.get(TASK_KEY))
    area_params = {
        "tolerance": tolerance, "full": full,
        "min_verified": min_verified,
        "use_model_confidence": use_model_confidence,
    }

    page_rows: list[dict] = []
    offenders: list[dict] = []
    for slide in state.get("slides") or []:
        index = slide.get("slide_index")
        page = pages.get(index + 1) if isinstance(index, int) else None
        if not page or page.get("label") not in ("NORMAL", "ISSUE"):
            continue
        row = {"slide": index, "label": page["label"],
               "reason_code": page.get("reason_code"),
               "confidence": page.get("confidence"), "score": 1.0}
        if page["label"] == "ISSUE":
            if mode == "label":
                offenders += _label_mode_offenders(index, page, row, issue_page_score)
            else:
                offenders += _area_mode_offenders(
                    slide, index, page, row, slide_size, policy, area_params
                )
        page_rows.append(row)

    if not page_rows:
        return na("whitespace_service", "没有可用的逐页留白结论")
    score, issue_slides, charged_slides = _summarize_whitespace_pages(page_rows)
    detail = {"mode": mode, "version": WHITESPACE_SCORING_VERSION,
              "image_slot_policy": policy,
              "params": area_params,
              "pages": page_rows, "offenders": offenders,
              "issue_slides": issue_slides,
              "charged_slides": charged_slides,
              "measured_pages": len(page_rows),
              "model": evidence.get("model"),
              "prompt_version": evidence.get("prompt_version")}
    charged = len(charged_slides)
    if not charged:
        return ok("whitespace_service",
                  f"{len(page_rows)} 页无需扣分的留白"
                  f"（检测 ISSUE {len(issue_slides)} 页）", detail)
    return partial("whitespace_service", score,
                   f"{charged}/{len(page_rows)} 页留白扣分", detail)
