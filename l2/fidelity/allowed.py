"""The allowed set: source numbers plus everything legitimately derivable.

Without derivations this layer is unusable. If the source says 12.1 and 14.8 and
the slide says "grew 22%", a bare set-membership test calls 22% a
hallucination — and that pattern is most of what a deck does with data, so the
false-positive rate would swamp the signal.

The set is indexed rather than scanned. A few hundred source numbers generate
tens of thousands of derived candidates, and a linear scan per deck number turns
into millions of comparisons. Matching is always a proximity question, so the
index is a sorted array per kind: bisect to a narrow window, then re-check every
candidate in it with the exact `matches` rule. The index only narrows the search;
it never decides a match.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from .numbers import (KIND_MULTIPLE, KIND_PCT_POINT, KIND_PLAIN, KIND_RATIO, Num,
                      Tolerance, abs_tolerance_for, extract_numbers, from_value,
                      match_reason)
from .sources import SourceBundle, Table

ALL_DERIVATIONS = ("sum", "diff", "ratio", "pct_change", "mean", "share", "aggregate")
DEFAULT_DERIVATIONS = ALL_DERIVATIONS


@dataclass
class DeriveLimits:
    """Caps exist so a large workbook degrades in speed-bounded, reported ways
    instead of hanging. Hitting one is recorded in the L2 result."""
    max_source_numbers: int = 400
    max_pairs: int = 120_000
    max_column_len: int = 60


@dataclass
class AllowedSet:
    tol: Tolerance
    by_kind: dict[str, list[tuple[float, Num]]] = field(default_factory=dict)
    truncated: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    # Sorted value arrays, built once in finalise; bisect needs a plain list and
    # rebuilding it per probe was the whole cost the index was meant to remove.
    _values: dict[str, list[float]] = field(default_factory=dict, repr=False)

    def add(self, num: Num) -> None:
        self.by_kind.setdefault(num.kind, []).append((num.value, num))

    def add_all(self, nums, tag: str) -> None:
        for n in nums:
            self.add(n)
        self.counts[tag] = self.counts.get(tag, 0) + len(nums)

    def finalise(self) -> AllowedSet:
        for kind in self.by_kind:
            self.by_kind[kind].sort(key=lambda pair: pair[0])
            self._values[kind] = [v for v, _ in self.by_kind[kind]]
        return self

    def total(self) -> int:
        return sum(len(v) for v in self.by_kind.values())

    def _window(self, deck: Num) -> float:
        """Upper bound on how far a matching candidate can sit from the deck value.

        Covers both match criteria: the tolerance band (whose relative part is
        measured against the *candidate*, hence the inflation) and rounding to
        the deck's displayed precision.
        """
        rel = self.tol.rel * abs(deck.value) / max(1e-12, 1.0 - self.tol.rel)
        rounding = 0.5 * (10.0 ** -deck.decimals)
        # Must not be narrower than the rule it prefilters for, and there is no
        # reason for it to be wider. `abs_tolerance_for` keeps the two in step
        # when the tolerance is reinterpreted per kind.
        return max(abs_tolerance_for(deck.kind, self.tol), rel, rounding) * 1.0001

    def _probe(self, kind: str, centre: float, window: float,
               deck: Num) -> tuple[Num, str] | None:
        entries = self.by_kind.get(kind)
        if not entries:
            return None
        values = self._values.setdefault(kind, [v for v, _ in entries])
        lo = bisect.bisect_left(values, centre - window)
        hi = bisect.bisect_right(values, centre + window)
        fallback: tuple[Num, str] | None = None
        for _, cand in entries[lo:hi]:
            why = match_reason(deck, cand, self.tol)
            if why is None:
                continue
            # Prefer a number the source states outright. Inside a tolerance
            # window some derived value almost always also fits, and reporting
            # true and useless to whoever is reading the report.
            if cand.derivation is None:
                return cand, why
            fallback = fallback or (cand, why)
        return fallback

    def find(self, deck: Num) -> tuple[Num, str] | None:
        """Full `match_reason` semantics, with the search space narrowed.

        Every loosening in `match_reason` needs its own probe centre here,
        because the index is keyed on raw value: a candidate that only matches
        after dividing by 1e8 sits nowhere near the deck value in sorted order.
        """
        window = self._window(deck)
        hit = self._probe(deck.kind, deck.value, window, deck)
        if hit is not None:
            return hit

        if self.tol.scale_ambiguity and deck.scale != 1.0:
            centre = deck.value / deck.scale
            hit = self._probe(deck.kind, centre,
                              window / deck.scale + self.tol.abs, deck)
            if hit is not None:
                return hit

        # plain and ratio are cross-comparable, so the other kind must be probed
        # too, and under percent-scale ambiguity also at the x100 / /100 offsets.
        if deck.kind in (KIND_PLAIN, KIND_RATIO):
            other = KIND_RATIO if deck.kind == KIND_PLAIN else KIND_PLAIN
            hit = self._probe(other, deck.value, window, deck)
            if hit is not None:
                return hit
            if self.tol.percent_scale_ambiguity:
                for centre, scale in ((deck.value / 100.0, 0.01),
                                      (deck.value * 100.0, 100.0)):
                    hit = self._probe(other, centre, window * scale + self.tol.abs, deck)
                    if hit is not None:
                        return hit
        return None


def _numeric_cells(table: Table, index: int) -> list[tuple[int, float]]:
    """Cells in canonical units, so a column headed "Revenue (100 million yuan)" yields 1.21e9 and
    its derived totals land in the same magnitude the slides use."""
    out = []
    for r, cell in enumerate(table.canonical_column(index)):
        if isinstance(cell, (int, float)) and not isinstance(cell, bool):
            out.append((r, float(cell)))
    return out


def _column_derivations(table: Table, limits: DeriveLimits,
                        ops: set[str]) -> list[Num]:
    """Aggregates down a column: totals, means, extrema and share-of-total.

    Column-wise is where real decks get their numbers. A "total" row or an "as %
    of total" column is not reachable from pairwise arithmetic, and both appear
    on nearly every data slide.
    """
    out: list[Num] = []
    width = max((len(r) for r in table.rows), default=0)
    for ci in range(width):
        cells = _numeric_cells(table, ci)
        if len(cells) < 2:
            continue
        label = table.header[ci] if ci < len(table.header) else f"col{ci}"
        where = f"{table.name}!{label}"
        values = [v for _, v in cells]
        total = sum(values)
        _, kind = table.unit_of(ci)
        if kind == KIND_RATIO:
            # A ratio column's cells are already the candidates; summing
            # percentages produces a number nothing on a slide should quote.
            allowed_ops = ops & {"aggregate", "mean"}
            for v in values:
                out.append(from_value(v, kind=KIND_RATIO,
                                      derivation=f"cell({where})"))
            if "mean" in allowed_ops:
                out.append(from_value(total / len(values), kind=KIND_RATIO,
                                      derivation=f"col_mean({where})"))
            continue

        if "aggregate" in ops:
            out.append(from_value(total, raw=f"{total:g}",
                                  derivation=f"col_sum({where})"))
            out.append(from_value(max(values), derivation=f"col_max({where})"))
            out.append(from_value(min(values), derivation=f"col_min({where})"))
        if "mean" in ops:
            out.append(from_value(total / len(values),
                                  derivation=f"col_mean({where})"))
        if "share" in ops and total:
            for _, v in cells:
                out.append(from_value(v / total, kind=KIND_RATIO,
                                      derivation=f"share({v:g}/{total:g} @ {where})"))
        if "sum" in ops and len(values) <= limits.max_column_len:
            # Contiguous runs cover subtotals ("H1 = Q1+Q2") without the blowup
            # of arbitrary subsets.
            for i in range(len(values)):
                acc = values[i]
                for j in range(i + 1, len(values)):
                    acc += values[j]
                    out.append(from_value(acc,
                                          derivation=f"range_sum(rows {i}-{j} @ {where})"))
    return out


def _pairwise(nums: list[Num], limits: DeriveLimits, ops: set[str],
              allowed: AllowedSet, group: str = "") -> list[Num]:
    """Derive over one dimension group.

    Restricting pairs to a group is what keeps derivation from manufacturing
    matches: given a margin of 42.0% and a revenue of 12.1, an unrestricted pass
    emits their quotient 3.47, which then satisfies a slide claiming "3.5x
    growth" under presentation rounding. The number is arithmetically real and
    semantically nonsense, and it turns a fabricated claim into a pass.
    """
    out: list[Num] = []
    base = [n for n in nums if n.kind in (KIND_PLAIN, KIND_RATIO)]
    if len(base) > limits.max_source_numbers:
        allowed.truncated.append(
            f"{group or '源'}数值 {len(base)} 个，超过 "
            f"max_source_numbers={limits.max_source_numbers}，"
            f"派生值仅基于前 {limits.max_source_numbers} 个，可能产生误报")
        base = base[:limits.max_source_numbers]

    pairs = 0
    for i, a in enumerate(base):
        for b in base[i + 1:]:
            if pairs >= limits.max_pairs:
                allowed.truncated.append(
                    f"派生值组合数达到上限 max_pairs={limits.max_pairs}，已停止枚举")
                return out
            pairs += 1
            av, bv = a.value, b.value
            tag_a, tag_b = a.label(), b.label()

            if "sum" in ops:
                out.append(from_value(av + bv, derivation=f"sum({tag_a},{tag_b})"))
            if "diff" in ops:
                for hi, lo, ht, lt in ((av, bv, tag_a, tag_b), (bv, av, tag_b, tag_a)):
                    if a.kind == b.kind == KIND_RATIO:
                        # A difference between two percentages is measured in
                        # percentage points, and saying "%" there is the classic
                        # error this layer exists to catch. Emitting it under the
                        # right kind is what keeps that catchable.
                        out.append(from_value((hi - lo) * 100.0, kind=KIND_PCT_POINT,
                                              derivation=f"diff_pp({ht},{lt})"))
                    else:
                        out.append(from_value(hi - lo, derivation=f"diff({ht},{lt})"))
            if "ratio" in ops:
                for num_, den, nt, dt in ((av, bv, tag_a, tag_b), (bv, av, tag_b, tag_a)):
                    if den:
                        q = num_ / den
                        out.append(from_value(q, derivation=f"ratio({nt}/{dt})"))
                        out.append(from_value(q, kind=KIND_MULTIPLE,
                                              derivation=f"multiple({nt}/{dt})"))
            if "pct_change" in ops:
                for old, new, ot, nt in ((av, bv, tag_a, tag_b), (bv, av, tag_b, tag_a)):
                    if old:
                        out.append(from_value((new - old) / abs(old), kind=KIND_RATIO,
                                              derivation=f"pct_change({ot}->{nt})"))
    return out


def _column_groups(bundle: SourceBundle) -> list[tuple[str, list[Num]]]:
    """One group per numeric table column, in canonical units.

    Cells are grouped by column because that is the unit boundary: values in one
    column are the same quantity measured repeatedly, which is exactly when
    sums, differences and period-over-period changes are meaningful.
    """
    groups: list[tuple[str, list[Num]]] = []
    for table in bundle.tables:
        width = max((len(r) for r in table.rows), default=0)
        for ci in range(width):
            label = (table.header[ci] if ci < len(table.header) and table.header[ci]
                     else f"col{ci}")
            _, kind = table.unit_of(ci)
            cells = [c for c in table.canonical_column(ci)
                     if isinstance(c, (int, float)) and not isinstance(c, bool)]
            if len(cells) < 2:
                continue
            where = f"{table.name}!{label}"
            groups.append((where, [from_value(c, kind=kind, raw=f"{c:g}",
                                              locator={"where": "source_table",
                                                       "column": where})
                                   for c in cells]))
    return groups


def build_allowed_set(source_nums: list[Num], bundle: SourceBundle,
                      tol: Tolerance,
                      derivations: tuple[str, ...] = DEFAULT_DERIVATIONS,
                      limits: DeriveLimits | None = None) -> AllowedSet:
    """`source_nums` are the numbers as literally written anywhere in the sources;
    they are always allowed. Derivations are then generated per dimension group."""
    limits = limits or DeriveLimits()
    ops = set(derivations)
    allowed = AllowedSet(tol=tol)
    allowed.add_all(source_nums, "source")

    groups = _column_groups(bundle)
    for _, cells in groups:
        # Canonical-unit cell values are stated facts, not derivations.
        allowed.add_all(cells, "source_table_canonical")

    if "mean" in ops and source_nums:
        plain = [n.value for n in source_nums if n.kind == KIND_PLAIN]
        if len(plain) >= 2:
            allowed.add_all([from_value(sum(plain) / len(plain),
                                        derivation="mean(all source numbers)")],
                            "derived_mean")

    for table in bundle.tables:
        allowed.add_all(_column_derivations(table, limits, ops), "derived_column")

    # Prose numbers sit in one group: a sentence's figures are related often
    # enough that cross-deriving them is worth the candidates it adds.
    prose_nums, _ = extract_numbers(bundle.prose, {"where": "source_prose"})
    allowed.add_all(_pairwise(prose_nums, limits, ops, allowed, "prose"),
                    "derived_prose_pairwise")
    for where, cells in groups:
        allowed.add_all(_pairwise(cells, limits, ops, allowed, where),
                        "derived_column_pairwise")
    return allowed.finalise()
