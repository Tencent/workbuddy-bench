"""Assembles `result.json`, the machine-readable record of one evaluation.

Everything needed to explain or reproduce a score is recorded inline: toolkit and
schema versions, renderer identity, the font substitutions that occurred, and the
profile weights in force. A score without that context cannot be compared against
anything later, which makes it close to worthless for tracking regressions.
"""

from __future__ import annotations

import datetime as _dt
import platform
import sys
from typing import Any

from .. import __version__

SCHEMA_VERSION = "2.4"


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _as_box(value) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def _union_box(boxes: list[list[float]]) -> list[float]:
    x0 = min(box[0] for box in boxes)
    y0 = min(box[1] for box in boxes)
    x1 = max(box[0] + box[2] for box in boxes)
    y1 = max(box[1] + box[3] for box in boxes)
    return [round(x0, 4), round(y0, 4), round(x1 - x0, 4), round(y1 - y0, 4)]


def _shape_bbox_index(state: dict | None) -> dict[tuple[int, str], list[float]]:
    """(slide_index, shape_id) → authored bbox in inches."""
    index: dict[tuple[int, str], list[float]] = {}
    for slide in (state or {}).get("slides") or []:
        try:
            slide_index = int(slide.get("slide_index"))
        except (TypeError, ValueError):
            continue
        for shape in slide.get("shapes") or []:
            shape_id = shape.get("id")
            box = _as_box(shape.get("bbox"))
            if shape_id is None or box is None:
                continue
            index[(slide_index, str(shape_id))] = box
    return index


def _offender_shape_ids(item: dict) -> list[str]:
    ids = []
    for key in ("shape", "shape_id"):
        if item.get(key) is not None:
            ids.append(str(item[key]))
    raw = item.get("shapes")
    if isinstance(raw, (list, tuple)):
        for shape_id in raw:
            if shape_id is not None:
                ids.append(str(shape_id))
    return ids


def _has_existing_bbox(item: dict) -> bool:
    if _as_box(item.get("bbox")) or _as_box(item.get("effective_bbox")):
        return True
    return any(_as_box(box) for box in (item.get("text_bboxes") or []))


def _attach_named_group_bboxes(
    item: dict, slide: int, index: dict[tuple[int, str], list[float]],
) -> None:
    # Alignment findings distinguish the full comparison group from
    # the actual outlier. Keep both geometries so the report can show
    # context without making every compared object look guilty.
    for ids_key, boxes_key, box_key in (
        ("comparison_shapes", "comparison_bboxes", "comparison_bbox"),
        ("outlier_shapes", "outlier_bboxes", "outlier_bbox"),
    ):
        raw_ids = item.get(ids_key)
        if not isinstance(raw_ids, (list, tuple)):
            continue
        named_boxes = [
            index[(slide, str(shape_id))]
            for shape_id in raw_ids
            if (slide, str(shape_id)) in index
        ]
        if named_boxes:
            item[boxes_key] = named_boxes
            item[box_key] = _union_box(named_boxes)


def _attach_item_bboxes(
    item: dict, index: dict[tuple[int, str], list[float]],
) -> None:
    if _has_existing_bbox(item):
        return
    try:
        slide = int(item.get("slide"))
    except (TypeError, ValueError):
        return
    _attach_named_group_bboxes(item, slide, index)
    boxes = [
        index[key]
        for key in ((slide, sid) for sid in _offender_shape_ids(item))
        if key in index
    ]
    if len(boxes) == 1:
        item["bbox"] = boxes[0]
    elif len(boxes) > 1:
        # Preserve each object for front-end highlighting. The union is
        # retained for older consumers that only understand one bbox.
        item["bboxes"] = boxes
        item["bbox"] = _union_box(boxes)


def _attach_evidence_bboxes(
    evidence: dict, index: dict[tuple[int, str], list[float]],
) -> None:
    """Resolve shape ids in one evidence object to authored slide boxes."""
    for evidence_key in ("offenders", "violations", "pairs",
                         "unverified_candidates"):
        raw_items = evidence.get(evidence_key)
        if not isinstance(raw_items, (list, tuple)):
            continue
        for item in raw_items:
            if isinstance(item, dict):
                _attach_item_bboxes(item, index)
    # Offenders folded into another check by dedup are still findings on the
    # page (the hidden card text under an overlapping card); give them the
    # same geometry so they can be shown and audited.
    superseded = evidence.get("superseded")
    if isinstance(superseded, dict):
        _attach_evidence_bboxes(superseded, index)


def attach_offender_bboxes(state: dict | None, checks: list[dict]) -> None:
    """Copy shape geometry onto L1 offenders that only recorded an id.

    The HTML overlay can then draw a box without keeping the extract state
    around. Existing bbox / text_bboxes fields are left alone.
    """
    index = _shape_bbox_index(state)
    if not index:
        return
    for check in checks:
        evidence = check.get("evidence") if isinstance(check, dict) else None
        if isinstance(evidence, dict):
            _attach_evidence_bboxes(evidence, index)


def environment_block(state: dict | None = None) -> dict:
    render = (state or {}).get("render") or {}
    return {
        "ppt_eval_version": __version__,
        "schema_version": SCHEMA_VERSION,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "renderer": render.get("engine"),
        "renderer_version": render.get("engine_version"),
        "render_dpi": render.get("dpi"),
        # None (unknown) is preserved rather than flattened to [], because "we did
        # not check" and "nothing is missing" have opposite implications for
        # whether this score can be compared with another run.
        "fonts_missing": render.get("fonts_missing"),
        "font_inventory_source": render.get("font_inventory_source"),
        "font_restoration": render.get("font_restoration"),
        "render_status": render.get("status", "not_run"),
        # A status without its reason is not a diagnosis. A run once degraded to
        # the XML proxy because its cache directory was not writable, and the
        # record said only `error`, leaving nothing to work from.
        "render_error": render.get("error"),
        "render_resource_errors": render.get("resource_errors"),
        "embedded_image_diagnostics": (state or {}).get("image_diagnostics"),
        # How much of the geometry in this report is the renderer's own
        # typesetting rather than an estimate of it. Without this a reader
        # cannot tell whether an overflow finding was measured or predicted.
        "text_layer": render.get("text_layer"),
        # Optional portability-defect metadata when provided by the renderer.
        "render_compat_detected": render.get("compat_detected"),
    }


def _resolve_deck_sha256(deck_path: str, state: dict | None) -> str | None:
    sha = ((state or {}).get("extract_meta") or {}).get("source_sha256")
    if sha is not None:
        return sha
    # An L0 failure still needs a fingerprint: without it a bug report about
    # an unopenable deck cannot be tied back to the exact bytes.
    try:
        from ..extract.state import file_sha256

        return file_sha256(deck_path)
    except OSError:
        return None


def _slide_image_paths(state: dict | None) -> list[str]:
    images: list[str] = []
    for slide in (state or {}).get("slides", []):
        png = (slide.get("render") or {}).get("png")
        if png:
            images.append(png)
    return images


def _build_l1_block(
    state: dict | None,
    l1_results: list,
    l1_raw_results: list | None,
    l1_dedup: dict | None,
    l1_per_slide: dict | None,
    l1_judge: Any,
) -> dict[str, Any]:
    l1_checks = [r.to_dict() for r in l1_results]
    attach_offender_bboxes(state, l1_checks)
    block: dict[str, Any] = {"checks": l1_checks}
    if l1_raw_results is not None:
        block["raw_deterministic_checks"] = [
            r.to_dict() for r in l1_raw_results
        ]
    if l1_dedup is not None:
        block["deduplication"] = l1_dedup
    # Where the deductions landed, page by page. Sits beside `checks`
    # rather than inside `score` because nothing reads it back.
    if l1_per_slide is not None:
        block["per_slide"] = l1_per_slide
    if l1_judge is not None:
        block["judge"] = (
            l1_judge.to_dict() if hasattr(l1_judge, "to_dict") else l1_judge
        )
    return block


def _serialize_l2(l2: Any) -> dict:
    if isinstance(l2, dict):
        return l2
    return {
        "hallucination_count": l2.hallucination_count,
        "contradiction_count": l2.contradiction_count,
        "groundedness": l2.groundedness,
        "numeric_checked": l2.numeric_checked,
        "numeric_passed": l2.numeric_passed,
        "details": l2.details,
    }


def _serialize_l3(l3: Any) -> dict:
    if isinstance(l3, dict):
        return l3
    return {
        "dimensions": l3.dimensions,
        "model": l3.model,
        "prompt_version": l3.prompt_version,
        "validated": l3.validated,
        "runs": l3.runs,
        "spread": l3.spread,
    }


def _attach_optional_layers(
    result: dict[str, Any],
    *,
    l2: Any,
    l3: Any,
    whitespace: Any,
    alignment: Any,
    score: Any,
) -> None:
    # L2 and L3 accept either the full layer report (a dict, carrying evidence)
    # or the compact summary the scoring layer consumes. The full report is
    # preferred: a hallucinated figure is only actionable if the record says
    # which slide it was on.
    if l2 is not None:
        result["l2"] = _serialize_l2(l2)
    if l3 is not None:
        result["l3"] = _serialize_l3(l3)
    if whitespace is not None:
        result["whitespace_detect"] = whitespace
    if alignment is not None:
        result["alignment_detect"] = alignment
    if score is not None:
        result["score"] = score.to_dict()


def build_result(*, deck_path: str, task_id: str | None,
                 state: dict | None,
                 l0: dict,
                 l1_results: list | None = None,
                 l1_raw_results: list | None = None,
                 l1_dedup: dict | None = None,
                 l1_judge: Any = None,
                 l1_per_slide: dict | None = None,
                 l1_signals: list | None = None,
                 l2: Any = None,
                 l3: Any = None,
                 whitespace: Any = None,
                 alignment: Any = None,
                 score: Any = None,
                 started_at: str | None = None,
                 harness_error: dict | None = None) -> dict:
    deck = (state or {}).get("deck") or {}
    sha = _resolve_deck_sha256(deck_path, state)

    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "task_id": task_id,
        "deck": {
            "path": deck_path,
            "sha256": sha,
            "slide_count": deck.get("slide_count"),
            "slide_width_in": deck.get("slide_width_in"),
            "slide_height_in": deck.get("slide_height_in"),
        },
        "started_at": started_at or _utc_now(),
        "finished_at": _utc_now(),
        "environment": environment_block(state),
        "l0": l0,
        "harness_error": harness_error,
    }
    slide_images = _slide_image_paths(state)
    if slide_images:
        result["artifacts"] = {"slide_images": slide_images}

    if l1_results is not None:
        result["l1"] = _build_l1_block(
            state, l1_results, l1_raw_results, l1_dedup, l1_per_slide, l1_judge
        )
    if l1_signals:
        # rather than inside it so nothing downstream can mistake a signal for
        # a scored check and fold it into CSR.
        signal_checks = [r.to_dict() for r in l1_signals]
        attach_offender_bboxes(state, signal_checks)
        result["signals"] = {"checks": signal_checks}

    _attach_optional_layers(
        result,
        l2=l2,
        l3=l3,
        whitespace=whitespace,
        alignment=alignment,
        score=score,
    )
    return result
