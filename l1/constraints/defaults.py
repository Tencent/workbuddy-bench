"""The default constraint set: universal hard defects, zero declaration cost.

These hold for any deck regardless of task, so they live in code rather than in
per-task data. This is what lets `ppt-eval score deck.pptx` produce a CSR with no
checklist at all, and it removes the largest hidden cost in the original design
(hundreds of hand-written constraint declarations that grow with the task set).

Tasks may override the parameters of any entry here, but cannot delete it.

*Which* checks are default is no longer decided here: `framework.TAXONOMY` owns
that, and this module supplies the parameters and severities for the L1 rows it
declares. Before the framework refactor the membership list lived here, the L1/L1-S
partition lived in `L1S_CHECKER_NAMES` below it, and the display grouping lived
in the report — three places that had to agree and periodically did not.
"""

from __future__ import annotations

from core import framework
from core.checks import Constraint

#: Identity of the default L1 check set and its scoring code. It is part of the
#: L1 score cache key: adding a check (or changing how one scores) changes every
#: L1 score without touching the weight file, so without this a run would
#: replay scores computed before the change. Bump it on any such change.
#:   l1c2: table_text_overflow implemented (was a stub returning na).
#:   l1c3: page scores come from the deduction scheme (`deduction.py`, its own
#:         `DEDUCTION_VERSION` is appended); no_empty_slide runs per page.
from .deduction import DEDUCTION_VERSION as _DEDUCTION_VERSION

L1_CHECKS_VERSION = f"l1c3-{_DEDUCTION_VERSION}"

#:
#: Weight and level are the *fallbacks*: `framework.weight_of` overrides the
#: weight when `configs/framework_weights.json` sets one. The values here are the
#: ones these checks carried before the refactor, so a run with no weight file
#: reproduces the previous scoring.
#:
#: Only a deck that is not really a deck is gated. A single template token is
#: evidence of incomplete delivery, but it is not enough to conclude the whole
#: deck was never filled in.
#:
#: Geometry defects (overflow, off-canvas, overlap) stay `blocker`: they are
#: measured facts about placement, and their cross-page suppression already
#: keeps a single stray box from vetoing a whole deck.
L1_PARAMS: dict[str, tuple[dict, float, str]] = {
    # Bboxes are extracted in inches and rounded for the state contract. A
    # zero tolerance converts harmless EMU/inch rounding drift at a page edge
    # into a blocker, so match no_overflow's 2pt tolerance.
    "within_canvas": ({"tolerance_in": 2.0 / 72.0}, 3.0, "blocker"),
    "nested_card_overflow": ({"tolerance_pt": 2.0,
                              "min_inside_share": 0.80,
                              "min_child_area_share": 0.01}, 1.0, "must"),
    # A frame can hold its text cleanly and still hang off the plate it was
    # drawn on, which no_overflow cannot see.
    "text_within_card": ({"tolerance_pt": 2.0}, 1.5, "must"),
    "table_text_overflow": ({}, 1.5, "must"),
    # A wide source/footer line can cross several card bottoms and therefore
    # belongs to no single plate; text_within_card's ownership model cannot see it.
    "footer_card_boundary": ({"tolerance_pt": 2.0,
                              "min_card_width_share": 0.12,
                              "min_card_height_in": 0.75,
                              "min_horizontal_in": 0.10}, 1.0, "must"),
    # Stale template text hidden under a later opaque shape is not a visible
    # collision, but reporting it helps authors clean up the source deck.
    "no_hidden_text": ({"min_coverage": 0.98}, 1.0, "should"),
    "no_visual_occlusion": ({"min_coverage": 0.30}, 1.5, "must"),
    # Overlap is a conservative text-bounds heuristic: keep the heavy weight,
    # but do not let one uncertain pair cap the whole deck below 59.
    "no_overlap": ({"max_overlap_share": 0.05,
                    "occlusion_coverage": 0.98}, 3.0, "blocker"),
    "fill_overlap": ({"iou_threshold": 0.15,
                      "min_area_share": 0.02}, 1.0, "should"),
    # Both are two-stage: a continuous deduction through the page scores, and a
    # veto only once the defect is the deck's defining property. As flat gates
    # each of them once read a single decorative page as "deck unusable".
    "no_empty_slide": ({"escalate_share": 0.25}, 1.0, "gate"),
    "editable_ratio": ({"min": 0.6}, 3.0, "gate"),
    # titles) - text no deck wants, templates included. Data slots (`XX%`,
    # they are a defect depends on a task intent this layer cannot see.
    "no_placeholder_text": ({}, 2.0, "must"),
    "orphan_wrap": ({"min_chars": 8}, 1.0, "should"),
    "mojibake": ({}, 2.0, "must"),
    # Both are arithmetic on the source pixels the extractor already holds,
    # which is why they are here rather than in the L3 rubric - asking a judge
    # Decks without bitmaps report `na` and drop out of the mean, so an
    # image-free deck is neither rewarded nor charged.
    "image_aspect_ratio": ({"tolerance": 0.08, "hard": 0.60}, 1.5, "should"),
    "image_resolution": ({"min_dpi": 72.0, "hard_dpi": 36.0}, 1.0, "should"),
    "embedded_image_decode": ({}, 1.5, "must"),
    "nested_card_padding": ({"min_padding_pt": 6.0,
                             "overflow_tolerance_pt": 2.0,
                             "min_inside_share": 0.80,
                             "min_child_area_share": 0.01}, 1.0, "should"),
    # Measured and reported, not scored (weight 0, see `deduction.py`). In the
    # 2026-10 review reviewers kept 59-76% of reports in every padding band from
    # 0 to 4.3pt, and disagreed with each other more than with the checker: the
    # call is whether a plate is a card at all, which geometry cannot settle.
    # Text that has crossed the edge is `text_within_card`'s and still scores.
    "card_padding": ({"min_in": 0.06}, 0.0, "should"),
    "accent_consistency": ({"min_delta_e": 8.0, "max_delta_e": 18.0,
                            "hue_tolerance_deg": 20.0}, 1.0, "should"),
}

#: A halfwidth comma and a dense page are context a judge reads, not defects a
#: deck is charged for, and both were previously diluting the deterministic
#: layer with near-ceiling scores.
L3_SIGNAL_PARAMS: dict[str, tuple[dict, float, str]] = {
    "zh_punctuation": ({"min_paragraphs": 8}, 0.0, "should"),
    "content_density_balance": ({"min_density": 0.12, "max_density": 0.88,
                                 "max_center_offset": 0.22}, 0.0, "should"),
    "repeated_card_align": ({"tolerance_in": 0.08,
                             "marker_tolerance_in": 0.04,
                             "title_tolerance_in": 0.05}, 0.0, "should"),
}

DEFAULT_CONSTRAINTS: tuple[tuple[str, dict, float, str], ...] = tuple(
    (dim.checker,
     L1_PARAMS[dim.checker][0],
     framework.weight_of(dim.id, L1_PARAMS[dim.checker][1]),
     L1_PARAMS[dim.checker][2])
    for dim in framework.of_layer("l1")
    if dim.checker and dim.checker in L1_PARAMS
)

#: Measured for evidence, never weighted. Kept separate from
#: `DEFAULT_CONSTRAINTS` so nothing can accidentally fold a signal into CSR.
SIGNAL_CONSTRAINTS: tuple[tuple[str, dict, float, str], ...] = tuple(
    (dim.checker, *L3_SIGNAL_PARAMS[dim.checker])
    for dim in framework.of_layer("l3")
    if dim.checker and dim.checker in L3_SIGNAL_PARAMS
)

#: Registered, deliberately not default.
#:
#: **Low discrimination / always passing:**
#: - `font_size_hierarchy`: generators consistently separate headings from body text.
#: - `nonzero_content_geometry`: zero-sized objects rarely appear in generated decks.
#:
#: **Delegated to other layers or covered elsewhere:**
#: - `no_empty_textbox`: overlaps with `no_empty_slide`.
#: - `text_box_sparse`, `tight_line_spacing`, `edge_decor_bars`,
#:   `shapes_per_slide_max`, `card_text_clearance`: visual craft heuristics
#:   evaluated in L3 instead of hard L1 constraints.
#:
#: **Withdrawn due to XML-estimation ambiguity:**
#: - `min_font_size`: XML-estimated body font sizes have high false-positive
#:   rates on intentionally small labels, captions, and compact cards.
#: - `min_contrast`: resolving effective background colors from OOXML alone
#:   disagrees with rendered gradients and custom-geometry plates.
#: - `safe_content_margins`: page furniture (footers, page numbers, disclaimers,
#:   full-bleed visuals) intentionally sits near canvas edges.
#:   sitting exactly where a designer would put them. The furniture logic itself
#:   survives in `chrome.py` and is load-bearing for `text_within_card`.
#: - `card_content_sparse`: PDF text-layer attribution gaps made populated cards
#:   look empty; XML boxes cannot replace rendered glyph evidence without
#:   reintroducing estimated false positives.
OPT_IN_CHECKERS: tuple[str, ...] = (
    "font_size_hierarchy",
    "nonzero_content_geometry",
    "no_empty_textbox",
    "text_box_sparse",
    "tight_line_spacing",
    "edge_decor_bars",
    "shapes_per_slide_max",
    "card_text_clearance",
    "card_content_sparse",
    "min_font_size",
    "min_contrast",
    "safe_content_margins",
)


def default_constraints() -> list[Constraint]:
    return [Constraint(checker=name, params=dict(params), weight=w, level=level)
            for name, params, w, level in DEFAULT_CONSTRAINTS]


def signal_constraints() -> list[Constraint]:
    """Return evidence-only checks that do not contribute to the score."""
    return [Constraint(checker=name, params=dict(params), weight=w, level=level)
            for name, params, w, level in SIGNAL_CONSTRAINTS]


def default_checker_names() -> set[str]:
    return {name for name, _, _, _ in DEFAULT_CONSTRAINTS}
