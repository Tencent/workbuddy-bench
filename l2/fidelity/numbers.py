"""Number extraction and normalisation for L2a.

Everything downstream of this file compares `Num` objects, never strings. The
whole point of the layer is that `18.4%`, `0.184`, `18.4 percentage points` and `18.4 times`
are four different claims, and the only place that distinction is decided is
here.

Two design points that drive the false-positive rate:

Kind separation. `pct_point` and `multiple` only ever match themselves, because
confusing "grew 18.4%" with "grew 18.4x" is a headline error we exist to catch.
`plain` and `ratio` are allowed to match each other, because a spreadsheet
storing 0.184 and a slide printing 18.4% are the same fact.

Rounding by displayed precision. A derived value of 22.31% legitimately appears
on a slide as "22%". Widening the tolerance until that passes would also let
18.4 pass for 18.42 everywhere else. Instead a candidate matches if the source
value, rounded to the number of decimals the deck actually displays, equals it.
That accepts presentation rounding without loosening the comparison itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import NamedTuple

# Canonical kinds. `plain` covers counts, currency and anything unitless.
KIND_PLAIN = "plain"
KIND_RATIO = "ratio"          # canonical form is the ratio: 18.4% -> 0.184
KIND_PCT_POINT = "pct_point"  # an absolute difference of percentages
KIND_MULTIPLE = "multiple"

SCALES_CJK: dict[str, float] = {
    "千": 1e3, "万": 1e4, "十万": 1e5, "百万": 1e6, "千万": 1e7,
    "亿": 1e8, "十亿": 1e9, "百亿": 1e10, "千亿": 1e11, "万亿": 1e12, "兆": 1e12,
}
SCALES_LATIN: dict[str, float] = {
    "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6, "b": 1e9, "B": 1e9,
    "bn": 1e9, "mn": 1e6, "thousand": 1e3, "million": 1e6, "billion": 1e9,
    "trillion": 1e12,
}
SCALES: dict[str, float] = {**SCALES_CJK, **SCALES_LATIN}


def _alt(words) -> str:
    """Longest first, so "million" wins over "m" and "bn" over "b"."""
    return "|".join(sorted((re.escape(w) for w in words), key=len, reverse=True))


# Latin scale and unit words need a trailing guard: without it "18 Basic" reads
# as 18 billion and "3 xyz" as 3-fold.
_SCALE_ALT = rf"(?:{_alt(SCALES_CJK)}|(?:{_alt(SCALES_LATIN)})(?![A-Za-z]))"

CURRENCIES = {"¥": "CNY", "￥": "CNY", "$": "USD", "€": "EUR", "£": "GBP",
              "元": "CNY", "美元": "USD", "欧元": "EUR", "人民币": "CNY",
              "RMB": "CNY", "USD": "USD", "CNY": "CNY"}
_CUR_PREFIX = _alt(("¥", "￥", "$", "€", "£", "RMB", "USD", "CNY", "人民币"))
_CUR_SUFFIX = _alt(("元", "美元", "欧元", "人民币"))

_UNIT_ALT = (r"(?:个百分点|百分点|%|％|倍|×"
             r"|(?:pct points|pct point|pct pts|ppt|pp)(?![A-Za-z])"
             r"|[xX](?![A-Za-z]))")

NUMBER_RE = re.compile(
    rf"(?P<cur_pre>{_CUR_PREFIX})?\s*"
    r"(?P<sign>[-+\u2212])?\s*"
    r"(?P<digits>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    rf"\s*(?P<scale>{_SCALE_ALT})?"
    rf"\s*(?P<unit>{_UNIT_ALT})?"
    rf"\s*(?P<cur_post>{_CUR_SUFFIX})?"
)


class IgnoreRule(NamedTuple):
    """A rule that says "this digit string is not a quantity".

    Matching has to see the neighbouring characters, not just the digits: what
    makes the 3 in "Slide 3" a page number rather than a measurement is entirely
    the text around it. `before`/`after` are matched against the text
    immediately preceding / following the number, anchored at the boundary.
    """
    name: str
    self_pattern: str | None = None
    before: str | None = None
    after: str | None = None


# Dates, page numbers and section labels are content, not measurements: whether
# "Q3" is right is L2b's question, not arithmetic. Every skipped token is
# reported, because "the judge ignored this number" must be auditable.
IGNORE_RULES: tuple[IgnoreRule, ...] = (
    IgnoreRule("year", self_pattern=r"(?:19|20)\d{2}"),
    IgnoreRule("month_day", self_pattern=r"[123]?\d", after=r"\s*(?:月|日|号)"),
    IgnoreRule("quarter", self_pattern=r"[1-4]", before=r"[QqHh]\s*"),
    IgnoreRule("ordinal_cn", self_pattern=r"\d+", before=r"第\s*"),
    IgnoreRule("page_cn", self_pattern=r"\d+", after=r"\s*(?:页|张幻灯片)"),
    IgnoreRule("page_en", self_pattern=r"\d+",
               before=r"(?i)(?:page|slide|p\.|no\.|fig\.?|figure|table)\s*"),
)
# How far back/forward to look for context.
_CONTEXT_CHARS = 16


def _ignore_rule_for(match: re.Match, text: str) -> str | None:
    """Return the name of the rule that disqualifies this match, if any."""
    # revenue, not a year.
    if match.group("scale") or match.group("unit") or \
            match.group("cur_pre") or match.group("cur_post"):
        return None

    digits = match.group("digits")
    lo = max(0, match.start("digits") - _CONTEXT_CHARS)
    before_text = text[lo:match.start("digits")]
    after_text = text[match.end("digits"):match.end("digits") + _CONTEXT_CHARS]
    from_digits = text[
        match.start("digits"):match.start("digits") + _CONTEXT_CHARS
    ]

    # NUMBER_RE sees a dotted/slashed date as two quantities: "2026.07" and
    # "10". Both pieces are metadata rather than business measurements.
    if re.match(
        r"(?:19|20)\d{2}[./-]\d{1,2}(?:[./-]\d{1,2})?",
        from_digits,
    ):
        return "date"
    if (re.search(r"(?:19|20)\d{2}[./-]$", before_text)
            and re.match(r"\d{1,2}[./-]\d{1,2}", from_digits)):
        return "date"
    if re.search(r"(?:19|20)\d{2}[./-]\d{1,2}[./-]$", before_text):
        return "date"

    for rule in IGNORE_RULES:
        if rule.self_pattern and not re.fullmatch(rule.self_pattern, digits):
            continue
        if rule.before and not re.search(rule.before + r"$", before_text):
            continue
        if rule.after and not re.match(rule.after, after_text):
            continue
        return rule.name
    return None


@dataclass(frozen=True)
class Num:
    """One numeric claim, normalised.

    `value` is the canonical magnitude: scale words applied, percents converted
    to ratios. `decimals` is how many decimal places the *source text* showed,
    which is what makes rounding-aware matching possible.
    """
    value: float
    kind: str = KIND_PLAIN
    decimals: int = 0
    raw: str = ""
    scale: float = 1.0
    currency: str | None = None
    locator: dict = field(default_factory=dict, compare=False)
    derivation: str | None = None

    def label(self) -> str:
        return self.raw or f"{self.value:g}"


def _decimals_of(digits: str) -> int:
    return len(digits.split(".")[1]) if "." in digits else 0


def _classify_unit(unit: str | None) -> str:
    if not unit:
        return KIND_PLAIN
    u = unit.strip()
    if u in ("%", "％"):
        return KIND_RATIO
    if u in ("个百分点", "百分点", "pp", "ppt", "pct point", "pct pts"):
        return KIND_PCT_POINT
    if u in ("倍", "x", "X", "×"):
        return KIND_MULTIPLE
    return KIND_PLAIN


def parse_number(match: re.Match) -> Num | None:
    """Turn one regex hit into a `Num`, or None if the digits do not parse."""
    digits = match.group("digits")
    raw = match.group(0).strip()

    try:
        value = float(digits.replace(",", ""))
    except ValueError:
        return None

    if match.group("sign") in ("-", "\u2212"):
        value = -value

    scale_word = match.group("scale")
    scale = SCALES.get(scale_word, 1.0) if scale_word else 1.0
    kind = _classify_unit(match.group("unit"))

    decimals = _decimals_of(digits)
    if kind == KIND_RATIO:
        # 18.4% -> 0.184. Two extra decimals so "22%" still reads as 0-decimal
        # precision at the percent scale it was written in.
        value = value * scale / 100.0
        decimals += 2
    else:
        value *= scale
        if scale != 1.0:
            # it actually asserts is coarser than the digits suggest.
            decimals = max(0, decimals - len(str(int(scale))) + 1)

    cur = match.group("cur_pre") or match.group("cur_post")
    return Num(value=value, kind=kind, decimals=decimals, raw=raw, scale=scale,
               currency=CURRENCIES.get(cur.strip()) if cur else None)


def extract_numbers(text: str, locator: dict | None = None
                    ) -> tuple[list[Num], list[dict]]:
    """Scan free text. Returns (quantities, skipped).

    `skipped` carries the non-quantity tokens with the rule that dropped them so
    a reviewer can tell "no numbers found" from "all numbers looked like dates".
    """
    if not text:
        return [], []

    nums: list[Num] = []
    skipped: list[dict] = []
    for m in NUMBER_RE.finditer(text):
        rule = _ignore_rule_for(m, text)
        num = None if rule else parse_number(m)
        if num is None:
            skipped.append({"raw": m.group(0).strip(),
                            "rule": rule or "unparsable",
                            "locator": dict(locator or {})})
            continue
        nums.append(replace(num, locator=dict(locator or {})))
    return nums, skipped


def from_value(value: float, *, kind: str = KIND_PLAIN, decimals: int = 6,
               raw: str = "", locator: dict | None = None,
               derivation: str | None = None) -> Num:
    """Build a `Num` from an already-numeric source (a spreadsheet cell, a chart
    series point). Such values carry full precision, hence the wide `decimals`."""
    return Num(value=float(value), kind=kind, decimals=decimals,
               raw=raw or f"{value:g}", locator=dict(locator or {}),
               derivation=derivation)


@dataclass(frozen=True)
class Tolerance:
    """Comparison tolerance. Lives in task config, never hardcoded at call sites."""
    rel: float = 0.005
    abs: float = 0.01
    # Source tables routinely store percentages as whole numbers (18.4 meaning
    # 18.4%), so a plain 18.4 is allowed to satisfy a deck's "18.4%". This is a
    # deliberate loosening: it costs the plain-vs-percent distinction to avoid a
    # flood of false hallucinations. It never lets 18.4 satisfy 1.84, and never
    # crosses into pct_point or multiple.
    percent_scale_ambiguity: bool = True
    # denominated in some unit the header omits, while the slide spells it out as
    # which is the single largest source of false positives on real material.
    # Allowed only when one side carries an explicit scale word and the other has
    # none, and every match that needed it is counted in the result so its
    # blast radius stays visible.
    scale_ambiguity: bool = True

    def to_dict(self) -> dict:
        return {"rel": self.rel, "abs": self.abs,
                "percent_scale_ambiguity": self.percent_scale_ambiguity,
                "scale_ambiguity": self.scale_ambiguity}


def _kinds_comparable(a: str, b: str) -> bool:
    if a == b:
        return True
    return {a, b} == {KIND_PLAIN, KIND_RATIO}


def abs_tolerance_for(kind: str, tol: Tolerance) -> float:
    """The absolute tolerance expressed in canonical units.

    `tol.abs` is stated in the units the number is *written* in, so for a ratio
    it means 0.01 of a percent, not 0.01 of a ratio. Applying it literally in
    canonical space would give "1.6%" a full percentage point of slack - wide
    enough to swallow a genuinely different figure - because ratios live in
    [0, 1] while the tolerance was chosen for quantities of order 1 and up.
    """
    return tol.abs / 100.0 if kind == KIND_RATIO else tol.abs


def _close(deck_value: float, cand_value: float, decimals: int,
           tol: Tolerance, kind: str = KIND_PLAIN) -> bool:
    band = max(abs_tolerance_for(kind, tol), tol.rel * abs(cand_value))
    if abs(deck_value - cand_value) <= band:
        return True
    # Presentation rounding: does the candidate, shown at the deck's precision,
    # read as the deck's number?
    return abs(round(cand_value, decimals) - deck_value) <= 1e-12


def match_reason(deck: Num, cand: Num, tol: Tolerance) -> str | None:
    """Why these two numbers are the same claim, or None if they are not.

    Returning the reason rather than a bool is what makes the loosenings
    auditable: a run whose matches are mostly `scale_bridge` has been graded
    under an assumption about the source's units, and the report should be able
    to say so.
    """
    if not _kinds_comparable(deck.kind, cand.kind):
        return None
    # The stricter of the two kinds governs: comparing a ratio against a plain
    # number must not inherit the plain number's wider absolute band.
    kind = KIND_RATIO if KIND_RATIO in (deck.kind, cand.kind) else deck.kind
    if _close(deck.value, cand.value, deck.decimals, tol, kind):
        return "direct"

    if (tol.percent_scale_ambiguity
            and {deck.kind, cand.kind} == {KIND_PLAIN, KIND_RATIO}):
        ratio, plain = ((deck, cand) if deck.kind == KIND_RATIO else (cand, deck))
        # Both sides are in percent units here, so the plain absolute band applies.
        if _close(ratio.value * 100.0, plain.value, ratio.decimals, tol) \
                or _close(plain.value, ratio.value * 100.0, plain.decimals, tol):
            return "percent_scale"

    if tol.scale_ambiguity and deck.kind == cand.kind:
        # Exactly one side spelled out a magnitude; try the comparison in the
        # other side's units.
        if deck.scale != 1.0 and cand.scale == 1.0:
            if _close(deck.value / deck.scale, cand.value, deck.decimals, tol, kind):
                return "scale_bridge"
        elif cand.scale != 1.0 and deck.scale == 1.0:
            if _close(deck.value, cand.value / cand.scale, deck.decimals, tol, kind):
                return "scale_bridge"
    return None


def matches(deck: Num, cand: Num, tol: Tolerance) -> bool:
    return match_reason(deck, cand, tol) is not None


def find_match(deck: Num, candidates: list[Num], tol: Tolerance) -> Num | None:
    for cand in candidates:
        if matches(deck, cand, tol):
            return cand
    return None
