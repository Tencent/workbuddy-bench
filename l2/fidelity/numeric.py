"""L2a: deterministic numeric fidelity. No LLM anywhere in this file.

What this layer scores is whether the deck wrote a source figure *wrong*. A
number the deck invented and the source never stated is reported as unsourced,
but it does not enter the score: creative briefs, page chrome and illustrative
ratios are not fabrications of the brief's facts. What costs marks is a figure
that looks like a corrupted copy of something the source did say — 238 against
a unique source 283 — or a chart point that fails an explicit source-table
alignment.

L2a-1 walks every deck number against the allowed set built from the source.
Exact (or tolerance) hits count as faithful; unique near-misses count as
miswrites; everything else is unsourced and ignored by the score.

L2a-2 (alignment, opt-in) asks the question membership cannot: are the numbers
attached to the right things? Plotting August's 14.8 on September's bar uses
only real source numbers, so membership is satisfied and the chart is still
wrong. Catching that needs one line of task config naming the source table.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from .allowed import AllowedSet, DeriveLimits, DEFAULT_DERIVATIONS, build_allowed_set
from .numbers import (KIND_PLAIN, KIND_RATIO, SCALES_CJK, Num, Tolerance,
                      extract_numbers, from_value, matches)
from .sources import SourceBundle, Table


@dataclass
class NumericResult:
    checked: int = 0
    matched: int = 0
    hallucinated: list[dict] = field(default_factory=list)
    #: Deck figures that look like a corrupted copy of a unique source figure,
    #: or that failed an explicit chart/table alignment. These are what the
    #: score is built from; unsourced figures are not.
    miswritten: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    alignment: list[dict] = field(default_factory=list)
    allowed_size: int = 0
    allowed_counts: dict[str, int] = field(default_factory=dict)
    truncated: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    match_reasons: dict[str, int] = field(default_factory=dict)
    #: Whether the source carried any numbers at all. A creative brief makes
    #: every deck figure unsourced, which is a statement about the brief, not
    #: the deck — such a run is "not measured".
    measurable: bool = False
    # Matches that needed a unit assumption rather than plain arithmetic. Listed
    # so a reviewer can see what the score depended on; a run where most numbers
    # matched this way was graded under a guess about the source's units.
    loose_matches: list[dict] = field(default_factory=list)
    derived_matches: list[dict] = field(default_factory=list)
    #: Figures the engine could not confirm but also cannot call a miswrite,
    #: because reaching them needs a derivation deeper than it performs. They
    #: are reported like unsourced numbers and do not enter the score.
    unverified: list[dict] = field(default_factory=list)

    @property
    def grounded(self) -> int:
        """Figures the score can say something about: faithful or miswritten."""
        return self.matched + len(self.miswritten)

    @property
    def hallucination_rate(self) -> float:
        """Unsourced rate among checked figures. Reported, not scored: inventing
        a number the source never stated is outside this layer's job."""
        return len(self.hallucinated) / max(self.checked, 1)

    @property
    def unmatched_rate(self) -> float:
        """Share of checked figures the source did not account for. Kept for
        diagnostics and the off-topic-source guard; the score ignores it."""
        return 1.0 - (self.matched / max(self.checked, 1))

    @property
    def miswrite_rate(self) -> float | None:
        """Among figures that look source-grounded, the share written wrong."""
        if not self.grounded:
            return None
        return len(self.miswritten) / self.grounded

    @property
    def fidelity_rate(self) -> float | None:
        """Among figures that look source-grounded, the share written right."""
        if not self.grounded:
            return None
        return self.matched / self.grounded

    @property
    def alignment_rate(self) -> float | None:
        """Fraction of declared series that align point for point."""
        if not self.alignment:
            return None
        ok = sum(1 for a in self.alignment if a["aligned"])
        return ok / len(self.alignment)

    def to_dict(self) -> dict:
        return {
            "numbers_checked": self.checked,
            "numbers_matched": self.matched,
            "numbers_miswritten": len(self.miswritten),
            "numbers_grounded": self.grounded,
            "fidelity_rate": (None if self.fidelity_rate is None
                              else round(self.fidelity_rate, 4)),
            "miswrite_rate": (None if self.miswrite_rate is None
                              else round(self.miswrite_rate, 4)),
            "miswritten": self.miswritten[:50],
            "number_hallucination_rate": round(self.hallucination_rate, 4),
            "hallucinated": self.hallucinated[:50],
            "hallucinated_total": len(self.hallucinated),
            "unmatched_rate": round(self.unmatched_rate, 4),
            "unverified": self.unverified[:30],
            "unverified_total": len(self.unverified),
            "skipped_non_quantities": self.skipped[:30],
            "skipped_total": len(self.skipped),
            "numeric_measurable": self.measurable,
            "series_alignment_rate": (None if self.alignment_rate is None
                                      else round(self.alignment_rate, 4)),
            "alignment": self.alignment,
            "allowed_set_size": self.allowed_size,
            "allowed_set_composition": self.allowed_counts,
            "match_reasons": self.match_reasons,
            "loose_matches": self.loose_matches[:30],
            "loose_matches_total": len(self.loose_matches),
            "derived_matches": self.derived_matches[:30],
            "truncated": self.truncated,
            "notes": self.notes,
        }


# --------------------------------------------------------------------------- #
# deck-side extraction
# --------------------------------------------------------------------------- #

def _extract_shape_paragraphs(shape: dict, loc_base: dict, nums: list[Num],
                              skipped: list[dict]) -> None:
    for pi, para in enumerate(shape.get("paragraphs") or []):
        text = para.get("text") or ""
        if not text.strip():
            continue
        n, s = extract_numbers(text, {**loc_base, "where": "text",
                                      "paragraph": pi, "snippet": text[:120]})
        nums += n
        skipped += s


def _extract_shape_chart(chart: dict, loc_base: dict, nums: list[Num]) -> None:
    cats = chart.get("categories") or []
    for sj, series in enumerate(chart.get("series") or []):
        s_name = series.get("name") or f"#{sj}"
        for vi, value in enumerate(series.get("values") or []):
            if value is None:
                continue
            nums.append(from_value(value, locator={
                **loc_base, "where": "chart_series", "series": s_name,
                "category": cats[vi] if vi < len(cats) else None, "point": vi,
            }))


def _extract_shape_table(table: dict, loc_base: dict, nums: list[Num],
                         skipped: list[dict]) -> None:
    for ri, row in enumerate(table.get("cells") or []):
        for ci, cell in enumerate(row):
            text = (cell or {}).get("text") or ""
            if not text.strip():
                continue
            n, s = extract_numbers(text, {**loc_base, "where": "table_cell",
                                          "row": ri, "col": ci})
            nums += n
            skipped += s


def deck_numbers(state: dict) -> tuple[list[Num], list[dict]]:
    """Every numeric claim the deck makes, with where it was made.

    Chart series and table cells are read as numbers, not as text, because a
    chart's underlying value has full precision while its data label may be
    rounded; comparing the real value against the source is the stronger test.
    """
    nums: list[Num] = []
    skipped: list[dict] = []

    for slide in state.get("slides", []):
        si = slide.get("slide_index")
        for shape in slide.get("shapes", []):
            loc_base = {"slide": si, "shape_id": shape.get("id"),
                        "shape_name": shape.get("name")}
            _extract_shape_paragraphs(shape, loc_base, nums, skipped)
            chart = shape.get("chart")
            if chart:
                _extract_shape_chart(chart, loc_base, nums)
            table = shape.get("table")
            if table:
                _extract_shape_table(table, loc_base, nums, skipped)

        notes = slide.get("notes")
        if notes:
            # Speaker notes are authored content and can hallucinate just as
            # readily as the slide body.
            n, s = extract_numbers(notes, {"slide": si, "where": "notes"})
            nums += n
            skipped += s

    return nums, skipped


# --------------------------------------------------------------------------- #
# units the deck declares about itself
# --------------------------------------------------------------------------- #

_SCALE_ALT_CJK = "|".join(sorted((re.escape(w) for w in SCALES_CJK), key=len,
                                 reverse=True))
# A magnitude stated once for a whole chart or column rather than beside each
# word, so `parse_number` cannot see it and every such figure reads as fabricated.
_UNIT_DECL_RE = re.compile(
    rf"单位\s*[:：]\s*(?P<decl>{_SCALE_ALT_CJK})"
    rf"|[（(【\[]\s*(?P<paren>{_SCALE_ALT_CJK})\s*[^)）】\]]{{0,4}}[)）】\]]"
    rf"|(?P<cur>{_SCALE_ALT_CJK})\s*(?:元|美元|人民币)"
)


def _scales_in(text: str) -> set[float]:
    out: set[float] = set()
    for m in _UNIT_DECL_RE.finditer(text or ""):
        word = m.group("decl") or m.group("paren") or m.group("cur")
        if word in SCALES_CJK:
            out.add(SCALES_CJK[word])
    return out


def declared_scales(state: dict) -> dict[object, tuple[float, ...]]:
    """Magnitudes each slide states about its own figures, keyed by slide index.

    Read from the places a unit is normally factored out of the numbers: chart
    series and axis names, table headers, and any `Unit:` line.
    """
    out: dict[object, set[float]] = {}
    for slide in state.get("slides", []):
        found: set[float] = set()
        for shape in slide.get("shapes", []):
            found |= _scales_in(shape.get("text") or "")
            chart = shape.get("chart") or {}
            for key in ("title", "x_axis_title", "y_axis_title"):
                found |= _scales_in(str(chart.get(key) or ""))
            for series in chart.get("series") or []:
                found |= _scales_in(str(series.get("name") or ""))
            table = shape.get("table") or {}
            for row in (table.get("cells") or [])[:1]:
                for cell in row:
                    found |= _scales_in((cell or {}).get("text") or "")
        if found:
            out[slide.get("slide_index")] = found
    return {k: tuple(sorted(v)) for k, v in out.items()}


def _rescaled(num: Num, scale: float) -> Num:
    # unit; the precision it claims is coarser than its digits suggest.
    decimals = max(0, num.decimals - len(str(int(scale))) + 1)
    return replace(num, value=num.value * scale, decimals=decimals, scale=scale)


def _retry_at_declared_scale(num: Num, allowed: AllowedSet,
                             slide_scales: dict) -> tuple[Num, str] | None:
    """Second chance for a bare figure under a heading that states its unit.

    Tried only after the face-value probe has already failed, and only for plain
    quantities that carry no scale word of their own, so it can retire a false
    hallucination but never manufacture a match the direct comparison rejected.
    Every hit is reported as a loose match: it was graded under the deck's own
    claim about its units.
    """
    if num.kind != KIND_PLAIN or num.scale != 1.0:
        return None
    for scale in slide_scales.get(num.locator.get("slide"), ()):
        hit = allowed.find(_rescaled(num, scale))
        if hit is not None:
            return hit[0], "unit_declared"
    return None


# --------------------------------------------------------------------------- #
# L2a-1: faithful vs miswritten vs unsourced
# --------------------------------------------------------------------------- #

# A unmatched deck figure counts as a miswrite only when exactly one source
# figure sits close enough to look like the same fact written wrong. Wider than
# this and the two numbers are different facts; narrower and `find` would have
# matched already.
_MISWRITE_REL_LO = 0.008
_MISWRITE_REL_HI = 0.30


def _digit_core(value: float) -> str:
    """Significant digits only — used to catch transpositions like 283↔238."""
    if value == 0:
        return "0"
    text = f"{abs(value):.12g}"
    return "".join(ch for ch in text if ch.isdigit()).lstrip("0") or "0"


def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _looks_like_corruption(deck: Num, cand: Num) -> str | None:
    """Why this unmatched deck figure looks like `cand` written wrong."""
    if cand.value == 0:
        return None
    rel = abs(deck.value - cand.value) / abs(cand.value)
    digits_deck, digits_cand = _digit_core(deck.value), _digit_core(cand.value)
    edits = _edit_distance(digits_deck, digits_cand)
    same_order = abs(deck.value) == 0 or (
        abs(cand.value) > 0
        and 0.1 <= abs(deck.value) / abs(cand.value) <= 10.0
    )

    # Digit transposition / single-digit typo on numbers long enough to be facts.
    if (len(digits_deck) >= 2 and len(digits_cand) >= 2
            and abs(len(digits_deck) - len(digits_cand)) <= 1
            and edits <= 2 and same_order and rel <= _MISWRITE_REL_HI):
        return "digit_corruption"

    # Same magnitude, outside match tolerance, close enough to be the same fact.
    if same_order and _MISWRITE_REL_LO < rel <= _MISWRITE_REL_HI:
        return "near_value"

    # Forgot or invented a trailing zero / decade slip that scale_ambiguity
    # did not already absorb as a match.
    if digits_deck and digits_cand and digits_deck.rstrip("0") == digits_cand.rstrip("0"):
        ratio = abs(deck.value) / abs(cand.value)
        if any(abs(ratio - f) < 0.02 for f in (10.0, 0.1, 100.0, 0.01)):
            return "decade_slip"
    return None


def find_miswrite(deck: Num, allowed: AllowedSet) -> tuple[Num, str] | None:
    """Return the source figure this deck number appears to distort.

    Ambiguity kills the call when several source figures sit equally nearby —
    we cannot say which fact was mistyped, and inventing a miswrite would be
    worse than leaving the number unsourced. A single clear nearest neighbour
    (substantially closer than the runner-up) is enough.
    """
    kinds = [deck.kind]
    if deck.kind in (KIND_PLAIN, KIND_RATIO):
        other = KIND_RATIO if deck.kind == KIND_PLAIN else KIND_PLAIN
        kinds.append(other)

    hits: list[tuple[float, Num, str]] = []
    seen: set[float] = set()
    for kind in kinds:
        for _, cand in allowed.by_kind.get(kind, ()):
            # Prefer what the source states outright; derived neighbours of a
            # mistyped figure are usually just arithmetic shadows of the same
            # corruption and would destroy uniqueness.
            if cand.derivation is not None:
                continue
            key = round(cand.value, 12)
            if key in seen:
                continue
            why = _looks_like_corruption(deck, cand)
            if why is None:
                continue
            seen.add(key)
            rel = (abs(deck.value - cand.value) / abs(cand.value)
                   if cand.value else float("inf"))
            hits.append((rel, cand, why))

    if not hits:
        return None
    hits.sort(key=lambda row: row[0])
    best_rel, best_cand, best_why = hits[0]
    if len(hits) == 1:
        return best_cand, best_why
    second_rel = hits[1][0]
    # Clear winner: at least 1.5× closer than the next candidate, and separated
    # by a few points of relative error so a dense series (12.1 / 14.8 / 16.0)
    # does not turn every in-between typo into "ambiguous".
    if second_rel >= max(1.5 * best_rel, best_rel + 0.03):
        return best_cand, best_why
    return None


def _beyond_derivation_depth(num: Num, structured_source: bool) -> bool:
    """Is this a figure the engine is not equipped to reach, rather than a lie?

    Shares are the case that matters. "The second R&D division accounts for 39.4%" is
    (21247155.84 + 18194175.00) / 100217883.95 — a sum feeding a ratio, two
    steps, where derivation stops at one. Closing that by emitting every
    sum-over-total would put ~1500 candidates into [0, 1] and let any percentage
    whatsoever match, destroying the layer's discrimination on exactly the
    figures decks most often get wrong. So the gap is declared instead of
    papered over, and only for the shape of number it actually applies to: a
    proportion, from a source with no table structure to aggregate over.
    """
    if structured_source or num.kind != KIND_RATIO:
        return False
    return 0.0 < num.value < 1.0


def check_existence(state: dict, allowed: AllowedSet,
                    result: NumericResult,
                    structured_source: bool = True) -> NumericResult:
    nums, skipped = deck_numbers(state)
    result.skipped = skipped
    result.checked = len(nums)
    slide_scales = declared_scales(state)

    for num in nums:
        hit = allowed.find(num)
        if hit is None:
            hit = _retry_at_declared_scale(num, allowed, slide_scales)
        if hit is None:
            entry = {
                "value": num.value,
                "raw": num.raw,
                "kind": num.kind,
                "locator": num.locator,
            }
            if _beyond_derivation_depth(num, structured_source):
                entry["reason"] = ("占比类数值需要「先求和再求占比」两步推导，"
                                   "散文源材料无表结构可聚合，本引擎推导不到")
                result.unverified.append(entry)
                continue
            distorted = find_miswrite(num, allowed)
            if distorted is not None:
                cand, why = distorted
                entry["reason"] = why
                entry["source"] = cand.label() if hasattr(cand, "label") else cand.raw
                entry["source_value"] = cand.value
                result.miswritten.append(entry)
            else:
                result.hallucinated.append(entry)
            continue
        cand, why = hit
        result.matched += 1
        result.match_reasons[why] = result.match_reasons.get(why, 0) + 1
        if why != "direct":
            result.loose_matches.append({
                "raw": num.raw, "reason": why,
                "source": cand.label(), "derivation": cand.derivation,
                "locator": num.locator,
            })
        elif cand.derivation:
            result.derived_matches.append({
                "raw": num.raw, "derivation": cand.derivation,
                "locator": num.locator,
            })
    return result


def _harvest_alignment_miswrites(result: NumericResult) -> None:
    """Turn L2a-2 value mismatches into scored miswrites.

    Membership cannot see a correctly-sourced figure sitting on the wrong bar;
    alignment can, and those failures are exactly "the source had it, the deck
    wrote it wrong" — so they join the score rather than sitting as a side note.
    """
    for entry in result.alignment:
        for m in entry.get("mismatches") or []:
            if m.get("kind") != "value_mismatch":
                continue
            result.miswritten.append({
                "value": m.get("deck"),
                "raw": str(m.get("deck")),
                "kind": KIND_PLAIN,
                "locator": {"slide": entry.get("slide"),
                            "where": "chart_series",
                            "series": m.get("series"),
                            "category": m.get("category")},
                "reason": "alignment_value_mismatch",
                "source_value": m.get("source"),
                "source": entry.get("source"),
            })


# --------------------------------------------------------------------------- #
# L2a-2 alignment
# --------------------------------------------------------------------------- #

_UNIT_SUFFIX_RE = re.compile(r"[（(\[【][^)）\]】]{1,16}[)）\]】]\s*$")


def _norm_label(x) -> str:
    """Compare labels ignoring case, spacing and a trailing unit parenthetical.

    A chart series is named "Revenue" while the column it came from is headed
    "Revenue (100 million yuan)". Treating those as different labels reports every well-formed
    source as unmappable.
    """
    s = str(x).strip()
    s = _UNIT_SUFFIX_RE.sub("", s).strip()
    return s.lower().replace(" ", "").replace("　", "")


def _table_series(table: Table) -> tuple[list[str], dict[str, tuple[list, list]]]:
    """Read a source grid as categories (first column) plus named value columns.

    Each column is returned twice, as written and with the header's unit applied.
    A chart may plot either form — 12.1 against a column headed "Revenue (100 million yuan)", or
    1.21e9 — and both are the same data correctly transcribed, so alignment
    accepts either and reports which one it used.
    """
    categories = [str(r[0]).strip() if r and r[0] is not None else ""
                  for r in table.rows]
    series: dict[str, tuple[list, list]] = {}
    width = max((len(r) for r in table.rows), default=0)
    for ci in range(1, width):
        label = (table.header[ci] if ci < len(table.header) and table.header[ci]
                 else f"col{ci}")
        series[str(label)] = (table.column(ci), table.canonical_column(ci))
    return categories, series


def _cell_matches(deck_value, raw_cell, canon_cell, tol: Tolerance) -> bool:
    """Accept the same kind-bridging L2a-1 uses for membership.

    Chart series store raw numbers. A point of 0.184 against a source cell of
    18.4 (percent stored as a whole number) is the same claim; forcing
    KIND_PLAIN on the deck side used to miss it.
    """
    decks = [from_value(deck_value, kind=KIND_PLAIN),
             from_value(deck_value, kind=KIND_RATIO)]
    for cell in (raw_cell, canon_cell):
        if not (isinstance(cell, (int, float)) and not isinstance(cell, bool)):
            continue
        cells = [from_value(cell, kind=KIND_PLAIN),
                 from_value(cell, kind=KIND_RATIO)]
        if any(matches(deck, cand, tol) for deck in decks for cand in cells):
            return True
    return False


def _resolve_series_column(s_name, src_series: dict):
    if s_name:
        target = _norm_label(s_name)
        for label, cols in src_series.items():
            if _norm_label(label) == target:
                return cols
    if len(src_series) == 1:
        # Single-column source: the mapping is unambiguous even if the
        # series was left unnamed.
        return next(iter(src_series.values()))
    return None


def _align_series_points(series: dict, column: tuple[list, list],
                         deck_cats: list[str], cat_map: dict[str, int],
                         tol: Tolerance, mismatches: list[dict]) -> None:
    s_name = series.get("name")
    raw_col, canon_col = column
    for vi, value in enumerate(series.get("values") or []):
        cat = deck_cats[vi] if vi < len(deck_cats) else None
        row = cat_map.get(_norm_label(cat)) if cat is not None else vi
        if row is None or row >= len(raw_col):
            mismatches.append({
                "kind": "category_missing_in_source",
                "series": s_name, "category": cat, "point": vi,
            })
            continue
        expected = raw_col[row]
        if not isinstance(expected, (int, float)):
            mismatches.append({
                "kind": "source_cell_not_numeric",
                "series": s_name, "category": cat, "value": value,
                "source_cell": expected,
            })
            continue
        if value is None or not _cell_matches(value, expected, canon_col[row], tol):
            mismatches.append({
                "kind": "value_mismatch", "series": s_name,
                "category": cat, "point": vi,
                "deck": value, "source": expected,
            })


def _align_one_chart(shape: dict, src_cats: list[str],
                     src_series: dict, tol: Tolerance,
                     slide_no, ref: str) -> dict:
    chart = shape["chart"]
    deck_cats = [str(c) for c in (chart.get("categories") or [])]
    entry: dict = {
        "slide": slide_no, "source": ref, "aligned": False,
        "mismatches": [],
        "shape_id": shape.get("id"),
        "shape_name": shape.get("name"),
        "deck_categories": deck_cats,
        "source_categories": src_cats,
    }

    cat_map: dict[str, int] = {}
    for i, c in enumerate(src_cats):
        cat_map.setdefault(_norm_label(c), i)

    if deck_cats and [_norm_label(c) for c in deck_cats] != \
            [_norm_label(c) for c in src_cats[:len(deck_cats)]]:
        entry["mismatches"].append({
            "kind": "category_order",
            "detail": "类别顺序与源表不一致；即使数值都在源中，图仍是错的",
        })

    for series in chart.get("series") or []:
        s_name = series.get("name")
        column = _resolve_series_column(s_name, src_series)
        if column is None:
            entry["mismatches"].append({
                "kind": "series_not_mapped", "series": s_name,
                "detail": f"series '{s_name}' 在源表列名中无对应: {list(src_series)}",
            })
            continue
        _align_series_points(
            series, column, deck_cats, cat_map, tol, entry["mismatches"]
        )

    entry["aligned"] = not entry["mismatches"]
    return entry


def check_alignment(state: dict, bundle: SourceBundle, declarations: list[dict],
                    tol: Tolerance, result: NumericResult) -> NumericResult:
    """Compare declared charts / tables against a source grid, point for point.

    Category *order* is part of the comparison. A chart whose values are all
    correct but whose categories are permuted is a wrong chart, and order is the
    only thing that distinguishes the two.

    Each chart on the slide gets its own alignment entry. Reusing one dict for
    every chart on a multi-chart slide used to overwrite categories and mix
    mismatches so a bad second chart could invalidate a good first one.
    """
    for decl in declarations:
        slide_no = decl.get("slide")
        ref = decl.get("source", "")
        table = bundle.table(ref) if ref else None
        base: dict = {"slide": slide_no, "source": ref, "aligned": False,
                      "mismatches": []}

        if table is None:
            base["error"] = "source_table_not_found"
            base["detail"] = (f"声明的源表 '{ref}' 未在源材料中找到；"
                              f"可用: {[t.name for t in bundle.tables]}")
            result.alignment.append(base)
            continue

        slide = next((s for s in state.get("slides", [])
                      if s.get("slide_index") == slide_no), None)
        if slide is None:
            base["error"] = "slide_not_found"
            result.alignment.append(base)
            continue

        charts = [sh for sh in slide.get("shapes", []) if sh.get("chart")]
        if not charts:
            base["error"] = "no_chart_on_slide"
            base["detail"] = "该页没有图表；对位检查无对象（页面可能是图片化的图表）"
            result.alignment.append(base)
            continue

        src_cats, src_series = _table_series(table)
        for shape in charts:
            result.alignment.append(
                _align_one_chart(shape, src_cats, src_series, tol,
                                 slide_no, ref))
    return result


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #

def run_l2a(state: dict, bundle: SourceBundle, *,
            tol: Tolerance | None = None,
            derivations: tuple[str, ...] = DEFAULT_DERIVATIONS,
            limits: DeriveLimits | None = None,
            chart_alignment: list[dict] | None = None) -> NumericResult:
    tol = tol or Tolerance()
    result = NumericResult()

    if not bundle.available:
        result.notes.append("无源材料，L2a 未运行（不是通过，是未测）")
        return result

    source_nums, _ = extract_numbers(bundle.text, {"where": "source"})
    if not source_nums:
        # A creative brief ("make me a deck about X") carries no figures to check
        # against. Running existence here would flag every number the deck states
        # as fabricated and score 0, which measures the brief, not the deck.
        result.notes.append(
            "源材料中不含任何数字，L2a 无法判定数值忠实度（未测，不是不通过）")
        return result

    result.measurable = True
    allowed = build_allowed_set(source_nums, bundle, tol, derivations, limits)
    result.allowed_size = allowed.total()
    result.allowed_counts = dict(allowed.counts)
    result.truncated = list(allowed.truncated)

    structured = bool(bundle.tables)
    if not structured:
        result.notes.append(
            "源材料无表结构（纯文本/散文），列聚合与占比派生不可用，"
            "占比类数值只能记「无法核验」而非「幻觉」")
    check_existence(state, allowed, result, structured_source=structured)
    if chart_alignment:
        check_alignment(state, bundle, chart_alignment, tol, result)
        _harvest_alignment_miswrites(result)
    if result.grounded == 0 and result.checked > 0:
        result.notes.append(
            "幻灯片上的数字均无法锚定到源材料中的具体事实"
            "（无匹配也无唯一近邻写错），L2a 无可评分对象；"
            "无源数字已记录但不入分")
    return result
