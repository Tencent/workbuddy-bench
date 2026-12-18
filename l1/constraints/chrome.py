"""What on a page is furniture rather than content.

Several checkers need to know whether an object is a running footer, a page
number or a header slug, because none of them is content the reader would miss.
They must not each answer it differently: `min_contrast` once charged a deck
full price for a step numeral that `min_font_size` had already ruled out of
scope, and that is what a shared vocabulary prevents.

The signals here are about *identity* - what the object is - so they are safe
for every caller. Signals about *placement* are not: "sits in the bottom half
inch" identifies a footer for a readability floor, but `safe_content_margins`
is measuring distance to the edge, and excusing everything near an edge would
delete the check. Placement-based tests therefore stay with their caller.
"""

from __future__ import annotations

import re

from core.bbox import bbox_of

#: OOXML can say this outright. A deck built by hand, or by a generator that
#: uses the format properly, marks its footer, page number and date as
#: placeholders, and then no guessing is required at all. Machine-written decks
#: mostly do not - across two 18-deck corpora not one carried these, every
#: footer being a plain textbox with its page number typed in - which is why
#: the heuristics below still have to exist.
_FURNITURE_PLACEHOLDERS = ("FOOTER", "HEADER", "SLIDE_NUMBER", "DATE")


def placeholder_furniture(shape: dict) -> str | None:
    """The deck declaring, in the file format, that this is page furniture."""
    kind = str(shape.get("placeholder_type") or "")
    for name in _FURNITURE_PLACEHOLDERS:
        if name in kind:
            return "footer_placeholder"
    return None


#: narrow - nothing that could be a sentence, and a bare number is excluded
#: because a large lone numeral is usually a section marker.
_PAGE_COUNTER_PAT = (r"(?:P|PAGE\s*)?\d{1,3}\s*/\s*\d{1,3}|"
                     r"第\s*\d{1,3}\s*页(?:\s*/\s*\d{1,3})?|"
                     r"-\s*\d{1,3}\s*-")

#: A date span such as "2019—2024". It belongs with page metadata for the
#: readability floors, but it is kept apart from the counter above because it
#: says nothing about *where* it sits: a cover routinely sets a year span in
#: display type, so it must not be allowed to anchor a footer line.
_YEAR_SPAN_PAT = r"(?:19|20)\d{2}\s*[—–~至-]\s*(?:19|20)\d{2}"

PAGE_COUNTER_RE = re.compile(rf"\s*(?:{_PAGE_COUNTER_PAT})\s*", re.IGNORECASE)
PAGE_METADATA_RE = re.compile(
    rf"\s*(?:{_YEAR_SPAN_PAT}|{_PAGE_COUNTER_PAT})\s*", re.IGNORECASE)


def is_page_metadata(text: str) -> bool:
    return bool(PAGE_METADATA_RE.fullmatch(text or ""))


def is_page_counter(text: str) -> bool:
    return bool(PAGE_COUNTER_RE.fullmatch(text or ""))


#: An object must hold across at least this share of the pages before it counts
#: as furniture, with a floor so a three-page deck cannot make anything
#: recurrent by accident.
RECURRENCE_SHARE = 1 / 3
RECURRENCE_MIN_PAGES = 3


def recurrence_threshold(page_count: int) -> int:
    return max(RECURRENCE_MIN_PAGES, int(page_count * RECURRENCE_SHARE))


#: Where a caller may park the deck-wide recurrence result so that a checker
#: re-run against a single page still knows what the deck's furniture is.
#: Populated by `recurrence_context`; read by the two `recurring_*` functions.
RECURRENCE_KEY = "chrome_recurrence"


#: Furniture is a slug, not a paragraph. A long block repeating verbatim is
#: something else - duplicated content, most likely - and should not be waved
#: through a layout check on the strength of repeating.
_TEXT_KEY_MAX_CHARS = 40
_DIGITS_RE = re.compile(r"\d+")


def text_key(shape: dict) -> str | None:
    """A running slug's identity, with its counter masked out.

    "01 / 06" and "04 / 06" are one footer wearing different numbers, so the
    digits have to go before the two can be recognised as the same object.
    """
    text = "".join(str(shape.get("text") or "").split())
    if not text or len(text) > _TEXT_KEY_MAX_CHARS:
        return None
    return _DIGITS_RE.sub("#", text)


def recurring_text_keys(state: dict) -> set[str]:
    """Short strings that reappear, counter aside, across much of the deck.

    This is the counterpart to recognising furniture by position, and it exists
    because position alone is brittle exactly where decks are least uniform.
    A cover routinely sets its footer a quarter inch off the body pages' line,
    and a rule keyed on coordinates then reads the one page whose furniture is
    most obviously furniture as the one page carrying a margin defect.
    """
    cached = (state.get(RECURRENCE_KEY) or {}).get("text_keys")
    if cached is not None:
        return cached
    slides = state.get("slides") or []
    seen: dict[str, set] = {}
    for slide in slides:
        for shape in slide.get("shapes") or []:
            key = text_key(shape)
            if key:
                seen.setdefault(key, set()).add(slide.get("slide_index"))
    threshold = recurrence_threshold(len(slides))
    return {key for key, pages in seen.items() if len(pages) >= threshold}


#: Position tolerance for calling two boxes "the same box on another page".
#: A running footer drifts by a hair between pages; a twentieth of an inch is
#: below what anyone would author deliberately.
_RECURRENCE_GRID_IN = 0.05


def position_key(shape: dict) -> tuple:
    return tuple(round(v / _RECURRENCE_GRID_IN) for v in bbox_of(shape))


def recurring_positions(state: dict) -> set[tuple]:
    """Boxes that hold the same position across a large share of the pages.

    This is what a running header, a footer and a page number have in common
    and what one-off content does not. Keying on recurrence rather than on
    "near an edge" matters: a body frame that happens to sit low on a single
    slide is a real margin defect, and a band-based rule would excuse it.
    """
    cached = (state.get(RECURRENCE_KEY) or {}).get("positions")
    if cached is not None:
        return cached
    slides = state.get("slides") or []
    seen: dict[tuple, set] = {}
    for slide in slides:
        for shape in slide.get("shapes") or []:
            seen.setdefault(position_key(shape), set()).add(
                slide.get("slide_index"))
    threshold = recurrence_threshold(len(slides))
    return {key for key, pages in seen.items() if len(pages) >= threshold}


def recurrence_context(state: dict) -> dict:
    """The deck's furniture recurrence, for replay against one page at a time.

    Recurrence is the whole basis of furniture detection here, and it is the one
    thing a single page cannot see. `per_slide` re-runs checkers on a one-slide
    view to say *which page* a deduction landed on; computed there, every
    threshold falls back to `RECURRENCE_MIN_PAGES` against a page count of one,
    nothing recurs, and every footer on the deck reads as content. The per-page
    table would then contradict the deck-level score it is supposed to explain -
    and it would do so worst on well-built decks, which are exactly the ones
    with consistent furniture.

    Passing the deck's answer down is not a shortcut for speed. It is what keeps
    the two runs asking the same question.
    """
    return {"positions": recurring_positions(state),
            "text_keys": recurring_text_keys(state)}


#: How far two boxes' tops may differ and still be one typeset line. A footer is
#: set once and its baseline repeats exactly; this is slack for unit conversion,
#: not room for drift. Measured: every footer/counter pair in a 34-deck corpus
#: agreed on top and height to the third decimal.
FOOTER_ROW_TOL_IN = 0.06


def footer_row_anchors(slide: dict) -> list[tuple]:
    """Boxes on this page that are furniture by identity, with no inference.

    Only the two signals that read the deck's own declaration qualify: an OOXML
    placeholder, or text that is a page counter and can be nothing else. The
    weaker, inferred signals are excluded on purpose - anchoring a line on a
    guess would let one wrong guess excuse everything beside it.
    """
    out = []
    for shape in slide.get("shapes") or []:
        if (placeholder_furniture(shape)
                or is_page_counter(str(shape.get("text") or "").strip())):
            out.append(bbox_of(shape))
    return out


def shares_footer_row(shape: dict, anchors: list[tuple]) -> bool:
    """Whether this box sits on the same typeset line as the page counter.

    A footer is usually two objects, not one: `03 / 15` at the right and a
    section slug at the left. Recurrence recognises the counter and misses the
    slug, because the slug's text changes every page and, being autosized, so
    does its width - `Day 1 · Boutique mindset` and `Day 2 · Four-dimensional matrix` share a left
    edge and a baseline but no bounding box. One deck was charged on ten pages
    for the half of its footer that reads as prose, while the half beside it
    went free.

    The claim is transitive from an identity signal rather than from being near
    an edge, which is what keeps it clear of the circularity this whole module
    exists to avoid: it says "this is part of the footer that page declared",
    not "this is low on the page". The height bound is what makes it a line
    rather than a region - a paragraph overlapping the footer's baseline is not
    part of the footer.
    """
    _, y, _, h = bbox_of(shape)
    return any(abs(y - ay) <= FOOTER_ROW_TOL_IN and h <= ah + FOOTER_ROW_TOL_IN
               for _ax, ay, _aw, ah in anchors)


#: Tallest a recurring box may be and still be running furniture. A header or
#: footer is one typeset line; this allows a generous two at body size before
#: the box stops being a line and starts being a paragraph.
FURNITURE_MAX_HEIGHT_IN = 0.40


def chrome_reason(shape: dict, recurring_pos: set, recurring_text: set,
                  row_anchors: list) -> str | None:
    """Why this object is page furniture, in order of how sure we can be.

    The first test is the deck simply telling us, and it is worth asking even
    though machine-written decks never do, because it costs nothing and is the
    right answer whenever it fires. The rest are inference, and each covers a
    gap in the one before it: position catches a footer that holds its line,
    the page-number pattern catches one that does not, recurring text catches a
    header slug that is neither numbered nor perfectly aligned, and the footer
    row catches the other half of a footer whose counter has already been
    identified - the case none of the first four can reach, because a slug that
    is reworded and resized on every page recurs in neither position nor text.

    Placement is conspicuously absent, and every caller depends on that. For
    `safe_content_margins`, which measures distance to the edge, "anything in
    the bottom strip" would excuse every violation it can see. For
    `text_within_card` the trap is subtler but the same shape: a footer grazing
    the card above it and a bullet that fell out of that card have identical
    geometry, and only identity tells them apart.

    Recurrence does carry one bound, and it is about being a line rather than
    about being near an edge, so it narrows the exemption instead of widening
    it. A templated deck repeats its *content* slots as faithfully as its
    furniture: a deck can put the third bullet of its right-hand panel at the
    same coordinates on every topic slide, and reading that as a running footer
    excused a paragraph that visibly overruns its panel. A footer is one
    typeset line; a two-line paragraph in a repeated slot is a template, and
    the deck's real footer on those same pages is 0.19in tall against the
    bullet's 0.66in.
    """
    _x, _y, _w, height = bbox_of(shape)
    return (placeholder_furniture(shape)
            or ("page_furniture"
                if (position_key(shape) in recurring_pos
                    and height <= FURNITURE_MAX_HEIGHT_IN)
                else None)
            or ("page_number"
                if is_page_metadata(str(shape.get("text") or "").strip())
                else None)
            or ("running_text" if text_key(shape) in recurring_text else None)
            or ("footer_row" if shares_footer_row(shape, row_anchors)
                else None))
