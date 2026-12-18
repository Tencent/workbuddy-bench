"""Remove only demonstrable duplicate L1 deductions.

Several checkers can describe the same text box: overflowing text may also
extend off-canvas and collide with its neighbour, and a caption set small and
pale trips both readability floors. Keeping all evidence is useful, charging
the same affected shape three times is not. This pass preserves every check but
scales its deduction by the share of offender shapes not already charged by a
stronger check *in the same family*.

Families matter. Overflow and low contrast on one shape are two separate
defects with two separate fixes, so they must both be charged; too small and
too pale on one shape is one decision about how to de-emphasise it, and
charging it twice is what let six repeated watermark lines cost a deck on both
floors at weight 3.0 each.
"""

from __future__ import annotations

from dataclasses import replace

from core.checks import CheckResult, passed_after_rescore

#: Checks that can describe the same shape for the same underlying reason.
#: Deduplication runs inside a family and never across families.
DEDUP_FAMILIES: tuple[frozenset[str], ...] = (
    # Placement: one badly placed box trips as many of these as it reaches.
    frozenset({"no_overflow", "within_canvas", "no_overlap"}),
    # Legibility: size and contrast are two axes of one judgement, and the
    # contrast floor is already relaxed for large text on exactly that basis.
    frozenset({"min_font_size", "min_contrast"}),
    # Hidden vs partially covered text: the same occluder can trip both.
    frozenset({"no_hidden_text", "no_visual_occlusion"}),
    # One undersized parent can make both its child plate and the child's text
    # cross the same boundary. Preserve both explanations, charge the shared
    # parent/child object only once.
    frozenset({"text_within_card", "nested_card_overflow"}),
)

DEDUP_CHECKERS = frozenset().union(*DEDUP_FAMILIES)

#: (superseded, owner): an offender of `superseded` on a text frame that
#: `owner` already reports on the same page is the same defect seen twice, and
#: is dropped rather than discounted. `card_padding` documents the contract -
#: an edge the ink has crossed is `text_within_card`'s overflow, not a spacing
#: complaint - but it re-derives the card and the crossing with its own
#: tolerances and can still emit frames that `text_within_card` already flags.
#: Human reviewers consistently treat that pair as a single overflow defect.
#
#: Each entry also names the superseded offender's field that identifies the
#: defect, and which owner offender fields carry the same shape ids.
#: `no_hidden_text` by an occluder that `fill_overlap` already reports is that
#: overlap seen once per covered line: an opaque card laid over a figure

#: review accepted the overlap and rejected all 10 per-line hidden-text items
#: on those pages; every hidden-text item it accepted has an occluder no
#: other check reports.
SUPERSEDED_BY: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("card_padding", "text_within_card", "shape", ("shape",)),
    ("no_hidden_text", "fill_overlap", "occluder", ("shapes",)),
)


def _frame_keys(result: CheckResult,
                fields: tuple[str, ...] = ("shape",)) -> set[tuple[int, str]]:
    keys = set()
    for offender in (result.evidence or {}).get("offenders") or []:
        if not isinstance(offender, dict):
            continue
        for field in fields:
            value = offender.get(field)
            values = value if isinstance(value, (list, tuple)) else [value]
            for item in values:
                if item is None:
                    continue
                try:
                    keys.add((int(offender.get("slide")), str(item)))
                except (TypeError, ValueError):
                    continue
    return keys


def supersede_overlapping_offenders(
        results: list[CheckResult]) -> list[CheckResult]:
    """Drop offenders another checker owns (see `SUPERSEDED_BY`).

    Runs on raw results, before both the deck-level dedup and the per-page
    deduction, so the evidence a reviewer sees and the deduction it pays agree.
    The check keeps a record of what was removed. Its score is recomputed from
    the checked-object count when the checker reports one; otherwise the
    deduction is scaled by the share of offenders kept.
    """
    by_name = {r.name: r for r in results}
    out = list(results)
    for superseded, owner, field, owner_fields in SUPERSEDED_BY:
        target, ruling = by_name.get(superseded), by_name.get(owner)
        if (target is None or ruling is None or target.is_fatal()
                or target.status not in ("ok", "degraded")
                or ruling.status not in ("ok", "degraded")):
            continue
        owned = _frame_keys(ruling, owner_fields)
        evidence = dict(target.evidence or {})
        offenders = evidence.get("offenders") or []
        kept, dropped = [], []
        for offender in offenders:
            try:
                key = (None if offender.get(field) is None else
                       (int(offender.get("slide")), str(offender.get(field))))
            except (TypeError, ValueError):
                key = None
            (dropped if key in owned else kept).append(offender)
        if not dropped:
            continue
        count = int(evidence.get("offender_count") or len(offenders))
        checked = evidence.get("checked")
        remaining = max(0, count - len(dropped))
        if checked:
            score = 1.0 - remaining / float(checked)
        else:
            share = len(kept) / len(offenders)
            score = 1.0 - (1.0 - float(target.score)) * share
        score = max(0.0, min(1.0, score))
        evidence["offenders"] = kept
        evidence["offender_count"] = remaining
        evidence["superseded"] = {
            "by": owner,
            "offenders": dropped,
            "raw_score": round(float(target.score), 4),
        }
        message = target.message
        if checked and superseded == "card_padding":
            message = (f"{remaining}/{checked} 个卡片内文本过于贴边"
                       f"（另 {len(dropped)} 个已按 {owner} 计）")
        else:
            message = f"{target.message}（另 {len(dropped)} 个已按 {owner} 计）"
        replaced = replace(target, score=score, evidence=evidence,
                           message=message,
                           passed=passed_after_rescore(target, score))
        out[out.index(target)] = replaced
        by_name[superseded] = replaced
    return out


def _issue_keys(result: CheckResult) -> set[tuple[int, str]]:
    keys: set[tuple[int, str]] = set()
    for offender in (result.evidence or {}).get("offenders") or []:
        if not isinstance(offender, dict):
            continue
        try:
            page = int(offender.get("slide"))
        except (TypeError, ValueError):
            continue
        shapes = offender.get("shapes")
        if not isinstance(shapes, list):
            shapes = []
        shapes = list(shapes) + [
            offender.get("shape") or offender.get("shape_id"),
            offender.get("card"), offender.get("parent"), offender.get("child"),
        ]
        for shape in shapes:
            if shape is not None:
                keys.add((page, str(shape)))
    return keys


def deduplicate_l1_deductions(
        results: list[CheckResult]) -> tuple[list[CheckResult], dict]:
    """Return adjusted checks and a report; never suppress evidence or fatality."""
    replacements: dict[int, CheckResult] = {}
    items: list[dict] = []

    for family in DEDUP_FAMILIES:
        candidates = []
        for index, result in enumerate(results):
            keys = _issue_keys(result)
            penalty = max(0.0,
                          float(result.weight) * (1.0 - float(result.score)))
            if (result.name in family and keys and penalty > 0
                    and not result.is_fatal()):
                candidates.append((index, result, keys, penalty))

        # Charge the strongest measured problem first. Later checkers retain
        # the fraction tied to shapes that have not been charged yet.
        candidates.sort(key=lambda item: (-item[3], item[1].name))
        claimed: set[tuple[int, str]] = set()
        for index, original, keys, penalty in candidates:
            duplicate = keys & claimed
            unique = keys - claimed
            claimed.update(keys)
            if not duplicate:
                continue
            retained_share = len(unique) / len(keys)
            raw_deduction = 1.0 - float(original.score)
            adjusted_deduction = raw_deduction * retained_share
            adjusted_score = 1.0 - adjusted_deduction
            evidence = dict(original.evidence or {})
            evidence["deduplication"] = {
                "raw_score": round(float(original.score), 4),
                "adjusted_score": round(adjusted_score, 4),
                "retained_deduction_share": round(retained_share, 4),
                "duplicate_shapes": [list(key) for key in sorted(duplicate)],
                "unique_shapes": [list(key) for key in sorted(unique)],
            }
            replacements[index] = replace(
                original, score=adjusted_score,
                passed=passed_after_rescore(original, adjusted_score),
                evidence=evidence)
            items.append({
                "checker": original.name,
                "raw_score": round(float(original.score), 4),
                "adjusted_score": round(adjusted_score, 4),
                "raw_weighted_deduction": round(penalty, 4),
                "adjusted_weighted_deduction": round(
                    float(original.weight) * adjusted_deduction, 4),
                "duplicate_shapes": [list(key) for key in sorted(duplicate)],
            })

    adjusted = [replacements.get(index, result)
                for index, result in enumerate(results)]
    return adjusted, {
        "version": "l1-dedup-1.1",
        "policy": "one offender shape is charged once per family "
                  "(placement; legibility)",
        "checks_adjusted": len(items),
        "items": items,
    }
