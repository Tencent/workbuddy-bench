"""Per-slide view of the slide-local L1 checkers.

CSR answers "what share of structural constraints does this deck satisfy",
which is an object-level question: a single clipped text box among 300 frames
moves `no_overflow` from 1.000 to 0.997. That is the correct answer to the
question CSR asks, and the wrong answer to a different one the reader also
has - *which page should I open first*. This module re-runs slide-local
checkers against one slide at a time and records where deductions landed.

Each row carries `page_score`, the page's score under the deduction scheme in
`deduction.py` (every offender charged by class, severity and object area,
not diluted by the objects that passed). The composite layer blends the
all-page mean with the weakest 20% tail of those page scores.

The repair-order headline remains the page's *worst checker*; keeping it next
to the page score prevents the blended number from hiding the named issue an
author should fix.

Scores come from the raw deterministic run, before deduplication and before
the L1 judge. Those two stages adjust a checker's deck-level deduction as a
whole and cannot be attributed back to individual pages, so attributing them
would invent precision the pipeline does not have.
"""

from __future__ import annotations

from core.checks import CheckResult, Constraint, run_constraints
from .chrome import RECURRENCE_KEY, recurrence_context
from .deduction import page_deductions
from .deduction import params as deduction_params
from .dedup import supersede_overlapping_offenders
from .style import ACCENT_KEY, accent_context

#: Checkers whose verdict is a property of one page. Everything else in the
#: default set is deck-level by construction - `zh_punctuation` needs a corpus
#: of paragraphs before its ratio means anything - and slicing the state down to
#: a single slide would not narrow those checks, it would misreport them.
#:
#: The set matches the structural-usability group: geometry that can hide or
#: clip content, plus the readability floors. Restraint and aesthetic checks
#: are excluded on purpose; "this deck uses six accent colours" is not a fact
#: about any one page.
#:
#: Membership here is necessary but not sufficient: `per_slide_report`
#: intersects this set with the constraints the deck was actually evaluated
#: with, so a checker withdrawn from the default profile leaves the table on its
#: own and comes back if a task opts in. That is why `min_contrast` and
#: `safe_content_margins` are still listed after being dropped from scoring.
SLIDE_LOCAL_CHECKERS: frozenset[str] = frozenset({
    "no_overflow",
    "within_canvas",
    "no_overlap",
    "min_font_size",
    "min_contrast",
    "safe_content_margins",
    "nonzero_content_geometry",
    # Both name a page and an object, which is the whole test for belonging
    # here. `text_within_card` reports the plate the text fell off; text buried
    # under a later shape is on one page by construction.
    "text_within_card",
    "nested_card_overflow",
    "footer_card_boundary",
    # A table spilling past its own frame is one table on one page.
    "table_text_overflow",
    "no_hidden_text",
    "no_visual_occlusion",
    # "This page's content is baked into a picture" names a page. Only the
    # deck-level editable floor needs the whole deck, and the checker suspends
    # that floor on a one-slide view. Membership is what lets a flattened page
    # cost anything at all: the composite L1 component is built from page
    # scores, so a deck-level-only deduction would never reach the total.
    "editable_ratio",
    # These used to reach the total through L1-S's own aggregation. With L1-S
    # gone they are ordinary L1 rows, and an L1 row that is not slide-local
    # reaches nothing: the component is `structural_tail_score` over page
    # scores, and CSR is only the fallback for when there is no page view. They
    # pass the membership test above - each names a page and an object - and
    # each was verified to run without error on a one-slide view.
    "fill_overlap",
    "nested_card_padding",
    "card_padding",
    "repeated_card_align",
    "orphan_wrap",
    "image_aspect_ratio",
    "image_resolution",
    "embedded_image_decode",
    "no_placeholder_text",
    # Names the page whose main colour drifted; the deck's reference colour
    # rides along in the view, as the furniture recurrence does.
    "accent_consistency",
    # Only present when the rubric hands whitespace to L1 (see whitespace.py).
    "whitespace_service",
    # A blank page is a fact about that page. Under the deduction scheme it
    # zeroes the page; the deck-level gate still decides when blankness vetoes.
    "no_empty_slide",
})

#: Evidence markers a checker sets when it believes the defect crossed from
#: cosmetic into lost content. They carry no arithmetic here - `score.py`
#: already vetoes on them deck-wide - but they do decide ordering, because a
#: ratio and an assertion are not the same kind of statement. See `_rank_key`.
EVIDENCE_FLAGS: tuple[str, ...] = ("content_loss", "readability_loss")


def _slide_view(state: dict, slide: dict, recurrence: dict,
                accents: dict | None = None) -> dict:
    """The full state narrowed to one slide.

    Everything except the slide list is preserved, so a checker still sees the
    theme, the page size and the render metadata it may depend on. `deck` keeps
    reporting the real `slide_count`; no slide-local checker reads it, and
    rewriting it would misrepresent the deck to anything that does.

    The deck's furniture recurrence rides along for the same reason. It is the
    one input that is genuinely deck-level, and recomputing it here would answer
    "does this repeat across the deck" with a deck of one page - which is to say
    "no", for every footer on every page. See `chrome.recurrence_context`.
    The deck's accent reference is the other such input.
    """
    view = {**state, "slides": [slide], RECURRENCE_KEY: recurrence}
    if accents is not None:
        view[ACCENT_KEY] = accents
    return view


def _rank_key(row: dict) -> tuple:
    """Order pages worst-first, with asserted losses ahead of low ratios.

    Sorting purely by the lowest score reads the deck wrong. On a real 18-page
    deck the top of that list was the cover, at `safe_content_margins` 0.857,
    because one deliberate full-bleed image out of nine objects is a seventh of
    the page's denominator; the page that actually had a line of text clipped
    sat five rows lower at 0.932, since one bad frame out of 39 barely moves a
    ratio. The reader opening the first page in the list would find a design
    choice and miss the defect.

    A ratio and a flag are different kinds of statement. `content_loss` is a
    checker asserting that text is gone, not a proportion of objects, so the
    two cannot share a scale - the same category error as taking `min()` across
    incommensurable checks. Flagged pages therefore form their own tier, and
    scores order pages only within a tier. No threshold, no weight: the tier is
    the flag the checker already set.
    """
    flagged = any(row.get(name) for name in EVIDENCE_FLAGS)
    return (not flagged, row["worst_checker_score"],
            row["mean_checker_score"], row["slide"])


def _flags_of(results: list[CheckResult]) -> dict[str, bool]:
    flags = {name: False for name in EVIDENCE_FLAGS}
    for res in results:
        evidence = res.evidence or {}
        for name in EVIDENCE_FLAGS:
            if evidence.get(name):
                flags[name] = True
    return flags


def _build_slide_row(slide: dict, results: list[CheckResult],
                     deck: dict) -> dict:
    page = page_deductions(results, slide, deck)
    measured = {r.name: r for r in results if r.status in ("ok", "degraded")}
    row: dict = {
        "slide": slide.get("slide_index"),
        "shapes": len(slide.get("shapes") or []),
        "checker_scores": {name: round(float(r.score), 4)
                           for name, r in measured.items()},
        "not_measured": sorted(r.name for r in results
                               if r.status not in ("ok", "degraded")),
        **_flags_of(results),
        "page_score": page["score"],
        "deduction": page,
    }
    if measured:
        worst_name = min(measured, key=lambda n: measured[n].score)
        scores = [r.score for r in measured.values()]
        row["worst_checker"] = worst_name
        row["worst_checker_score"] = round(float(measured[worst_name].score), 4)
        row["mean_checker_score"] = round(sum(scores) / len(scores), 4)
        row["worst_checker_message"] = measured[worst_name].message
    else:
        row["worst_checker"] = None
        row["worst_checker_score"] = None
        row["mean_checker_score"] = None
        row["worst_checker_message"] = ""
    return row


def _attach_ranking_summary(report: dict, rows: list[dict],
                            ranked: list[dict]) -> None:
    if not ranked:
        return
    worst = ranked[0]
    report["worst_slide"] = worst["slide"]
    report["worst_slide_score"] = worst["worst_checker_score"]
    report["worst_slide_checker"] = worst["worst_checker"]
    report["worst_slide_flagged"] = any(worst.get(name) for name in EVIDENCE_FLAGS)
    # A single worst page is a thin basis for a conclusion; the runners-up
    # tell the reader whether the deck has one bad page or a bad section.
    report["weakest_slides"] = [
        {"slide": r["slide"],
         "worst_checker": r["worst_checker"],
         "worst_checker_score": r["worst_checker_score"],
         "mean_checker_score": r["mean_checker_score"],
         "flagged": any(r.get(name) for name in EVIDENCE_FLAGS)}
        for r in ranked[:5]
    ]
    report["content_loss_slides"] = [
        r["slide"] for r in rows
        if any(r.get(name) for name in EVIDENCE_FLAGS)
    ]
    # The lowest number and the first row are not always the same page, and
    # a reader who spots that without being told will read it as a bug.
    lowest = min(ranked, key=lambda r: r["worst_checker_score"])
    report["lowest_scoring_slide"] = lowest["slide"]
    report["lowest_score"] = lowest["worst_checker_score"]


def per_slide_report(state: dict, constraints: list[Constraint],
                     available: set[str] | None = None) -> dict | None:
    """Re-run the slide-local checkers one page at a time.

    `constraints` is the set the deck was actually evaluated with, so a task
    that overrides a threshold or opts a checker in gets the same treatment
    here as it got in CSR, and a checker dropped from the defaults disappears
    from this table without a second list to maintain.
    """
    applicable = [c for c in constraints if c.checker in SLIDE_LOCAL_CHECKERS]
    slides = state.get("slides") or []
    if not applicable or not slides:
        return None

    recurrence = recurrence_context(state)
    accents = accent_context(state)
    deck = state.get("deck") or {}
    rows: list[dict] = []
    for slide in slides:
        results = supersede_overlapping_offenders(run_constraints(
            applicable, _slide_view(state, slide, recurrence, accents),
            available=available))
        rows.append(_build_slide_row(slide, results, deck))

    ranked = [r for r in rows if r["worst_checker_score"] is not None]
    ranked.sort(key=_rank_key)

    report: dict = {
        "basis": "raw_deterministic",
        "checkers": sorted(c.checker for c in applicable),
        "slides_measured": len(ranked),
        "slides": rows,
        "scored": True,
        "scoring": {
            "scheme": "deduction",
            "page_score": ("1 - min(page_cap, Σ decay^k * B_class * m * w); "
                           "blank / fallback page = 0"),
            "deck_score": "0.5 * page mean + 0.5 * worst-20% page mean",
            "deficit_gain": 1.0,
            "tail_count": "max(1, floor(0.2 * pages))",
            "params": deduction_params(),
        },
    }
    _attach_ranking_summary(report, rows, ranked)
    return report
