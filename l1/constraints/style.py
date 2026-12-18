"""Style checkers: readability floors and declared brand rules.

Two distinct jobs live here and must not be confused:
  * Floors (`min_font_size`, `min_contrast`) check only that text is *readable
    at all*; whether the typography is attractive above the floor belongs to L3,
    and L3 must not penalise the same defect a second time. They are estimated
    from XML, so by default they deduct (via CSR) rather than veto: a single
    weak label lowers the score and is surfaced, but only a deck-wide share of
    hard violations, via escalation, is strong enough to disqualify the deck.
  * Brand rules (`fonts_in_whitelist`, `colors_within_palette`) only apply when
    a task or brand spec declares them, which is why they are not in the default
    set.
"""

from __future__ import annotations

import colorsys
import re

from core.colorutil import contrast_ratio, delta_e00, parse_hex
from .chrome import PAGE_METADATA_RE
from .occlusion import (
    fully_occluded,
    has_visual_fill,
    opaque_hex,
    opaque_occluders,
)
from core.checks import CheckResult, checker, na, ok, partial

CAT = "style"

BODY_ROLES = ("body", "textbox", "shape", "placeholder")
#: Lines that exist to attribute or annotate, not to be read as content. These
#: run small by convention in every publication, so counting them as
#: readability defects measures the convention rather than the deck.
_ANNOTATION_RE = re.compile(
    r"^\s*(?:来源|資料來源|资料来源|数据来源|数据源|出处|备注|注释|注|图注|表注|说明|"
    r"source|sources|note|notes|fig\.?|figure|table|ref\.?|reference)"
    r"\s*[:：.、]",
    re.IGNORECASE,
)

DEFAULT_FONT_PT = 18.0

# WCAG 1.4.3 treats >=18pt (or >=14pt bold) as "large text" and lowers its
# requirement from 4.5:1 to 3.0:1, because larger glyphs carry more of their own
# legibility. Our floors sit far below AA on purpose - they ask "can this be
# read at all", not "is this compliant" - but the size distinction is the same
# physical fact, so the same 3.0/4.5 relaxation is applied to the hard floor.
LARGE_TEXT_PT = 18.0
LARGE_BOLD_PT = 14.0
LARGE_TEXT_RELAXATION = 3.0 / 4.5

# The relaxation has a floor of its own. Size helps up to a point, but below
# roughly 1.5:1 the luminance step is too small to resolve a glyph edge at any
# practical display size, so 18pt light grey on white is not "large text getting
# a discount", it is invisible. Clamped by `hard_ratio` so a caller who
# deliberately lowers the hard tier still gets what they asked for.
INVISIBLE_RATIO = 1.5

# A very large, very short glyph is a section numeral, a badge or a watermark:
# it is chrome that happens to be a character. WCAG puts purely decorative text
# outside its scope, and judging it against a body-text floor is what turned a
# finished pastel deck into a D. Both bounds must hold, and every exemption is
# recorded so a reviewer can overrule it.
DECORATIVE_PT = 40.0
DECORATIVE_MAX_CHARS = 3

# Bullet and list markers are chrome regardless of size: a coloured ● or ▶ in
# front of a line is an ornament, not text to be read, so its contrast against
# the page carries no legibility meaning. Counting a 12pt amber bullet as
# "invisible body text" is what let a handful of list markers sink an otherwise
# readable deck. A run is treated as a marker only when it is short and made up
# entirely of these glyphs (optionally with surrounding punctuation/space),
# never when it also carries words.
_MARKER_CHARS = set(
    "•‧·・･∙⋅◦‣⁃●○◎◉◌◍◐◑◒◓◆◇◈■□▪▫▬▮▰▲△▴▵▶▷▸▹►◄◀◁◂◃"
    "★☆✦✧✩✪❖✱✲✳❋❂◈♦♢▸➤➔➢➣➜➙»›※"
)
_MARKER_MAX_CHARS = 4

# Escalation to the fatal band requires the defect to be deck-wide, not merely
# present, and requires enough measurement coverage to believe the share.
ESCALATION_HARD_SHARE = 0.30
MIN_COVERAGE_FOR_ESCALATION = 0.6
LOW_COVERAGE = 0.6
MIN_RUNS_FOR_ESCALATION = 30
MIN_HARD_VIOLATIONS_FOR_ESCALATION = 3

# A run of prose is content at risk when it is too small; a three-character
# badge or a ten-character source line is not. The soft tier counts only prose,
# which is what stops the floor from firing on 40-56% of every healthy deck.
PROSE_MIN_CHARS = 8


def _compact(text: str) -> str:
    return "".join((text or "").split())


def _is_annotation(text: str) -> bool:
    return bool(_ANNOTATION_RE.match(text or ""))


def _is_marker_glyph(text: str) -> bool:
    """True when a run is only bullet/list-marker glyphs, hence decorative."""
    compact = _compact(text)
    return (bool(compact)
            and len(compact) <= _MARKER_MAX_CHARS
            and all(ch in _MARKER_CHARS for ch in compact))


#: A footer strip: sitting in the bottom half-inch and no taller than that.
#: Running headers are caught by `_SHORT_LABEL_MAX` instead, being short.
_FURNITURE_BAND_IN = 0.5
_FURNITURE_HEIGHT_IN = 0.4
_SHORT_LABEL_MAX = 4


def _furniture_reason(shape: dict, text: str, slide_h: float) -> str | None:
    """Why this text is page furniture rather than content at risk.

    Both readability floors need this and they must agree on it. They measure
    different things - one size, one contrast - but "is the reader meant to
    read this" has a single answer, and letting the two drift apart is how
    `min_contrast` came to charge a deck full price for a 2.99:1 step numeral
    that `min_font_size` had already ruled out of scope.
    """
    _, y, _, h = shape.get("bbox") or (0.0, 0.0, 0.0, 0.0)
    if y >= slide_h - _FURNITURE_BAND_IN and h <= _FURNITURE_HEIGHT_IN:
        return "page_furniture"
    if len(_compact(text)) <= _SHORT_LABEL_MAX:
        return "short_label"
    if _is_annotation(text):
        return "annotation_line"
    if shape.get("type") in ("chart", "table"):
        return "chart_or_table_label"
    return None


def _run_size_pt(run: dict, para: dict) -> float:
    """Effective size for a run: its own, else the paragraph's, else the default."""
    for value in (run.get("size_pt"), para.get("font_pt")):
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return DEFAULT_FONT_PT


def _run_is_bold(run: dict, para: dict) -> bool:
    if run.get("bold") is not None:
        return bool(run["bold"])
    return bool(para.get("bold"))


def _is_large_text(size_pt: float, bold: bool) -> bool:
    return size_pt >= LARGE_TEXT_PT or (bold and size_pt >= LARGE_BOLD_PT)


def _hard_floor(hard_ratio: float, large: bool) -> float:
    if not large:
        return hard_ratio
    return max(min(INVISIBLE_RATIO, hard_ratio), hard_ratio * LARGE_TEXT_RELAXATION)


def _effective_background(slide: dict, shape: dict) -> tuple[int, int, int] | None:
    """Nearest solid backdrop behind a text shape.

    Prefers the shape's own fill, then any lower-z shape that fully contains it,
    then the slide background. Custom geometry is not treated as a rectangular
    backdrop: a thin accent path can have the same XML bounding box as its whole
    card. Gradients and images return None, which the caller treats as unknown
    rather than as a failure.
    """
    own_fill = shape.get("fill") or {}
    own = opaque_hex(own_fill)
    if own:
        return own
    if has_visual_fill(own_fill):
        return None

    sx, sy, sw, sh = shape["bbox"]
    candidates: list[tuple[int, tuple[int, int, int] | None]] = []
    for other in slide["shapes"]:
        if other["id"] == shape["id"] or other.get("z", 0) >= shape.get("z", 0):
            continue
        # A custom path's bbox describes its coordinate canvas, not the region
        # actually painted by the path. It cannot establish a backdrop.
        if other.get("geometry") == "custom":
            continue
        ox, oy, ow, oh = other["bbox"]
        if not (ox <= sx and oy <= sy and
                ox + ow >= sx + sw and oy + oh >= sy + sh):
            continue
        fill = other.get("fill") or {}
        hexv = opaque_hex(fill)
        if hexv:
            candidates.append((int(other.get("z", 0)), hexv))
        elif has_visual_fill(fill) or other.get("type") == "picture":
            # The nearest real container exists, but its rendered colour cannot
            # be reduced to one trustworthy RGB value.
            candidates.append((int(other.get("z", 0)), None))
    if candidates:
        return max(candidates, key=lambda item: item[0])[1]
    return parse_hex(slide.get("background_hex"))


def _classify_font_paragraph(slide_idx: int, sp: dict, para: dict,
                             slide_h: float, pt: float,
                             hard_pt: float) -> tuple[str, dict] | None:
    size = para.get("font_pt")
    if size is None or size >= pt - 1e-9:
        return None
    text = (para.get("text") or "").strip()
    compact = _compact(text)
    exempt_reason = _furniture_reason(sp, text, slide_h)
    is_prose = len(compact) >= PROSE_MIN_CHARS and exempt_reason is None
    is_hard = size < hard_pt - 1e-9 and exempt_reason is None
    entry = {
        "slide": slide_idx, "shape": sp["id"],
        "size_pt": size, "min_pt": pt,
        "severity": "hard" if is_hard else "soft",
        "text": text[:50],
    }
    if exempt_reason:
        entry["exempt_reason"] = exempt_reason
    if not para.get("font_pt_explicit"):
        return "inherited", entry
    if is_hard or is_prose:
        return "offender", entry
    entry["severity"] = "not_scored"
    return "not_scored", entry


def _collect_font_size_entries(state: dict, pt: float, hard_pt: float,
                               scope: str) -> tuple[int, list[dict], list[dict], list[dict]]:
    offenders: list[dict] = []
    inherited: list[dict] = []
    not_scored: list[dict] = []
    total = 0
    slide_h = float(state["deck"]["slide_size_in"][1])
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            if scope == "body" and sp["role"] in ("title", "subtitle"):
                continue
            for para in sp.get("paragraphs") or []:
                if not (para.get("text") or "").strip():
                    continue
                total += 1
                classified = _classify_font_paragraph(
                    slide["slide_index"], sp, para, slide_h, pt, hard_pt
                )
                if classified is None:
                    continue
                bucket, entry = classified
                if bucket == "inherited":
                    inherited.append(entry)
                elif bucket == "offender":
                    offenders.append(entry)
                else:
                    not_scored.append(entry)
    return total, offenders, inherited, not_scored


def _font_size_ok_message(total: int, pt: float, not_scored: list[dict],
                          inherited: list[dict]) -> str:
    msg = f"{total} 段文字字号均不低于 {pt}pt"
    extra = []
    if not_scored:
        extra.append(f"{len(not_scored)} 处短标签/图注低于底线，按约定不计分")
    if inherited:
        extra.append(f"{len(inherited)} 处继承字号低于底线，不计入")
    if extra:
        msg += "（" + "；".join(extra) + "）"
    return msg


@checker("min_font_size", category=CAT, default_level="blocker", default_weight=2.0)
def min_font_size(state: dict, pt: float = 12.0, hard_pt: float = 9.0,
                  scope: str = "body") -> CheckResult:
    """Body text must not fall below the readability floor.

    Two tiers, because one threshold cannot serve both jobs: 11pt body text is a
    nit worth a deduction, 6pt body text is content nobody can read. The hard
    tier marks the result failed and drives escalation; at the default `must`
    level neither tier vetoes on its own, so a marginal caption cannot fail an
    otherwise sound deck while a deck-wide floor of unreadable text still can.

    The soft tier counts prose only. Measured across eight professionally built
    decks this floor fired on 11-56% of all paragraphs, and the offenders were
    axis labels, legends, badges, page numbers and source lines - every one of
    which runs small by publishing convention. A check that fires on half of a
    known-good population is describing the population, not a defect. Short
    labels and annotation lines are therefore recorded as `not_scored` rather
    than deducted; they remain visible for review but stop dominating the score.

    Sizes inherited from the layout are reported separately: they are guesses
    made by the extractor, so counting them as violations would blame the agent
    for our own uncertainty.
    """
    total, offenders, inherited, not_scored = _collect_font_size_entries(
        state, pt, hard_pt, scope
    )
    evidence_tail = {
        "inherited_below_floor": inherited[:10],
        "not_scored": not_scored[:20],
        "not_scored_total": len(not_scored),
    }
    if not total:
        return ok("min_font_size", "无正文文字需要检查")
    if not offenders:
        msg = _font_size_ok_message(total, pt, not_scored, inherited)
        return ok("min_font_size", msg, evidence_tail)

    hard = [o for o in offenders if o["severity"] == "hard"]
    soft = [o for o in offenders if o["severity"] == "soft"]
    score = max(0.0, 1.0 - (len(hard) + 0.5 * len(soft)) / total)
    msg = f"{len(offenders)}/{total} 段文字字号低于 {pt}pt"
    if hard:
        msg += f"，其中 {len(hard)} 段低于 {hard_pt}pt 硬底线（最小 {min(o['size_pt'] for o in hard)}pt）"
    if not_scored:
        msg += f"；另有 {len(not_scored)} 处短标签/图注不计分"

    result = CheckResult(
        "min_font_size", not hard, score, message=msg,
        evidence={"offenders": (hard + soft)[:20],
                  "hard_violations": len(hard),
                  "soft_violations": len(soft),
                  "hard_pt": hard_pt,
                  **evidence_tail},
    )
    hard_share = len(hard) / total if total else 0.0
    if (hard_share >= ESCALATION_HARD_SHARE
            and len(hard) >= MIN_HARD_VIOLATIONS_FOR_ESCALATION
            and total >= MIN_RUNS_FOR_ESCALATION):
        result.escalate = True
        result.evidence["readability_loss"] = True
        result.escalate_reason = (
            f"{hard_share:.0%} 的正文段落低于 {hard_pt}pt 硬底线，整册不可读")
    return result


def _append_occluded_exemptions(exempt: list[dict], slide_idx: int, sp: dict,
                                hidden_share: float, covering: dict | None) -> None:
    occluder_id = covering.get("id") if covering else None
    for para in sp.get("paragraphs") or []:
        for run in para.get("runs") or []:
            text = (run.get("text") or "").strip()
            if not text:
                continue
            exempt.append({
                "slide": slide_idx,
                "shape": sp["id"],
                "text": text[:40],
                "severity": "not_scored",
                "exempt_reason": "fully_occluded",
                "coverage": round(hidden_share, 4),
                "occluder": occluder_id,
            })


def _build_contrast_entry(slide_idx: int, sp: dict, run: dict,
                          bg: tuple[int, int, int], cr: float, ratio: float,
                          size_pt: float, floor: float, large: bool,
                          text: str) -> dict:
    entry = {
        "slide": slide_idx, "shape": sp["id"],
        "contrast": round(cr, 2), "min": ratio,
        "size_pt": round(size_pt, 1),
        "hard_floor": round(floor, 2),
        "fg": run.get("color"),
        "bg": f"#{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}",
        "text": text[:40],
    }
    if large:
        entry["large_text"] = True
    return entry


def _classify_low_contrast_run(slide_idx: int, sp: dict, para: dict, run: dict,
                               bg: tuple[int, int, int], cr: float,
                               ratio: float, hard_ratio: float,
                               slide_h: float) -> tuple[str, dict]:
    text = (run.get("text") or "").strip()
    size_pt = _run_size_pt(run, para)
    bold = _run_is_bold(run, para)
    large = _is_large_text(size_pt, bold)
    floor = _hard_floor(hard_ratio, large)
    entry = _build_contrast_entry(
        slide_idx, sp, run, bg, cr, ratio, size_pt, floor, large, text
    )

    marker = _is_marker_glyph(text)
    if marker or (size_pt >= DECORATIVE_PT and len(_compact(text)) <= DECORATIVE_MAX_CHARS):
        entry["severity"] = "not_scored"
        entry["exempt_reason"] = "decorative_marker" if marker else "decorative_glyph"
        return "exempt", entry

    metadata = bool(PAGE_METADATA_RE.fullmatch(text))
    furniture = _furniture_reason(sp, text, slide_h)
    is_prose = len(_compact(text)) >= PROSE_MIN_CHARS and furniture is None
    is_hard = cr < floor - 1e-9 and not metadata and furniture is None
    if furniture:
        entry["exempt_reason"] = furniture
    if cr < floor - 1e-9 and metadata:
        entry["hard_exempt_reason"] = "date_or_page_metadata"

    if not (is_hard or is_prose):
        entry["severity"] = "not_scored"
        entry.setdefault("exempt_reason", "below_prose_length")
        return "exempt", entry

    entry["severity"] = "hard" if is_hard else "soft"
    if not is_hard:
        entry["shortfall"] = round(
            min(1.0, (ratio - cr) / max(1e-6, ratio - floor)), 4
        )
    return "offender", entry


def _measure_shape_contrast(slide: dict, sp: dict, slide_h: float,
                            ratio: float, hard_ratio: float,
                            offenders: list[dict],
                            exempt: list[dict]) -> tuple[int, int]:
    checked = 0
    unresolved = 0
    bg = _effective_background(slide, sp)
    for para in sp.get("paragraphs") or []:
        for run in para.get("runs") or []:
            if not (run.get("text") or "").strip():
                continue
            fg = parse_hex(run.get("color"))
            if fg is None or bg is None:
                unresolved += 1
                continue
            checked += 1
            cr = contrast_ratio(fg, bg)
            if cr >= ratio - 1e-9:
                continue
            bucket, entry = _classify_low_contrast_run(
                slide["slide_index"], sp, para, run, bg, cr, ratio, hard_ratio, slide_h
            )
            if bucket == "exempt":
                exempt.append(entry)
            else:
                offenders.append(entry)
    return checked, unresolved


def _collect_contrast_runs(state: dict, ratio: float,
                           hard_ratio: float) -> tuple[int, int, list[dict], list[dict]]:
    offenders: list[dict] = []
    exempt: list[dict] = []
    checked = 0
    unresolved = 0
    slide_h = float(state["deck"]["slide_size_in"][1])
    for slide in state["slides"]:
        occluders = opaque_occluders(slide)
        for sp in slide["shapes"]:
            if not (sp.get("text") or "").strip():
                continue
            is_hidden, hidden_share, covering = fully_occluded(sp, occluders)
            if is_hidden:
                _append_occluded_exemptions(
                    exempt, slide["slide_index"], sp, hidden_share, covering
                )
                continue
            sp_checked, sp_unresolved = _measure_shape_contrast(
                slide, sp, slide_h, ratio, hard_ratio, offenders, exempt
            )
            checked += sp_checked
            unresolved += sp_unresolved
    return checked, unresolved, offenders, exempt


def _no_checked_contrast_result(exempt: list[dict], unresolved: int) -> CheckResult:
    if exempt and not unresolved:
        return ok(
            "min_contrast",
            f"全部 {len(exempt)} 处文字均不在计分范围内",
            {"unresolved_runs": 0,
             "runs_measured": 0,
             "runs_total": 0,
             "coverage": None,
             "not_scored": exempt[:20],
             "not_scored_total": len(exempt)},
        )
    detail = (f"{unresolved} 处文字颜色继承自主题，无法解析"
              if unresolved else "所有页面均无文字")
    return na("min_contrast", f"无法从 XML 解析对比度：{detail}")


def _finalize_contrast_offenders(offenders: list[dict], exempt: list[dict],
                                 checked: int, coverage: float, cov_note: str,
                                 ratio: float, hard_ratio: float,
                                 tail: dict) -> CheckResult:
    hard = [o for o in offenders if o["severity"] == "hard"]
    soft = [o for o in offenders if o["severity"] == "soft"]
    deducted = len(hard) + 0.5 * sum(o.get("shortfall", 1.0) for o in soft)
    score = max(0.0, 1.0 - deducted / checked)
    msg = f"{len(offenders)}/{checked} 处文字对比度低于 {ratio}:1"
    if hard:
        msg += (f"，其中 {len(hard)} 处低于硬底线"
                f"（最低 {min(o['contrast'] for o in hard)}:1）")
    if exempt:
        msg += f"；{len(exempt)} 处装饰性或完全遮挡文字不计分"
    msg += cov_note

    result = CheckResult(
        "min_contrast", not hard, score, message=msg,
        evidence={"offenders": (hard + soft)[:20],
                  "hard_violations": len(hard),
                  "soft_violations": len(soft),
                  "hard_ratio": hard_ratio,
                  **tail},
    )
    result.coverage = coverage
    if coverage < LOW_COVERAGE:
        result.status = "degraded"

    hard_share = len(hard) / checked if checked else 0.0
    if (hard_share >= ESCALATION_HARD_SHARE
            and len(hard) >= MIN_HARD_VIOLATIONS_FOR_ESCALATION
            and checked >= MIN_RUNS_FOR_ESCALATION
            and coverage >= MIN_COVERAGE_FOR_ESCALATION):
        result.escalate = True
        result.evidence["readability_loss"] = True
        result.escalate_reason = (
            f"{hard_share:.0%} 的已测文字低于硬底线（覆盖率 {coverage:.0%}），"
            f"整册不可读")
    return result


@checker("min_contrast", category=CAT, default_level="blocker", default_weight=2.0)
def min_contrast(state: dict, ratio: float = 3.0,
                 hard_ratio: float = 2.0) -> CheckResult:
    """Text must clear the readability contrast floor against its backdrop.

    Tiered like `min_font_size`: 2.8:1 is a deduction, 1.3:1 is invisible text.
    At the default `must` level neither tier vetoes on its own; the score just
    reflects the violations, and only a deck-wide share of hard violations, via
    escalation, reaches the fatal band.

    Five qualifications, each of which was a false-accusation source:

    *Size.* WCAG asks 4.5:1 of normal text and 3.0:1 of large text because
    bigger glyphs carry more of their own legibility. Applying one flat floor to
    both made the check simultaneously too lax on body copy and too harsh on
    display type. The hard floor is now relaxed by the same 3.0/4.5 factor for
    large runs.

    *Role.* A 60pt three-character section numeral is chrome, and WCAG puts
    decorative text outside its scope. Judging `One` on a pastel plate against a
    body-text floor is what pushed a finished deck from 84 to 50.

    *Furniture.* Page numbers, running footers, four-character labels, source
    lines and chart/axis text run quiet by publishing convention, exactly as
    they run small. `min_font_size` has excluded them from its soft tier for
    that reason; this floor did not, and 73% of its violations across a
    16-deck corpus were such labels. Both floors now share
    `_furniture_reason`, so a deck cannot be exempt from one and charged by
    the other.

    *Distance.* The soft tier is graded by how far under the floor a run sits,
    because 3.0:1 is a convention rather than a cliff. Flat half-weight made
    2.99:1 cost what 2.1:1 costs; one deck lost 19% of this check to eleven
    runs that all measured 2.99. Hard violations are ungraded - below the hard
    floor the text is not legible at any discount.

    *Coverage.* Runs whose colour or backdrop cannot be resolved are skipped -
    guessing would produce exactly the false accusations this layer avoids - but
    skipping silently made a score computed over 26% of the text look identical
    to one computed over all of it. Coverage is now reported, low coverage marks
    the check `degraded`, and a thinly-measured check may not escalate.
    """
    checked, unresolved, offenders, exempt = _collect_contrast_runs(
        state, ratio, hard_ratio
    )
    if not checked:
        return _no_checked_contrast_result(exempt, unresolved)

    population = checked + unresolved
    coverage = checked / population
    cov_note = f"（已测 {checked}/{population} 个 run，覆盖率 {coverage:.0%}）"
    tail = {
        "unresolved_runs": unresolved,
        "runs_measured": checked,
        "runs_total": population,
        "coverage": round(coverage, 4),
        "not_scored": exempt[:20],
        "not_scored_total": len(exempt),
    }

    if not offenders:
        msg = f"{checked} 处文字对比度均达到 {ratio}:1{cov_note}"
        if exempt:
            msg += f"；{len(exempt)} 处装饰性或完全遮挡文字不计分"
        res = ok("min_contrast", msg, tail)
        res.coverage = coverage
        if coverage < LOW_COVERAGE:
            res.status = "degraded"
        return res

    return _finalize_contrast_offenders(
        offenders, exempt, checked, coverage, cov_note, ratio, hard_ratio, tail
    )


@checker("fonts_in_whitelist", category=CAT, default_level="should", default_weight=2.0)
def fonts_in_whitelist(state: dict, fonts: tuple = ()) -> CheckResult:
    """Only declared typefaces may be used."""
    allowed = {str(f).lower() for f in fonts}
    if not allowed:
        return na("fonts_in_whitelist", "未声明字体白名单")
    used = state["deck"].get("fonts_used") or []
    if not used:
        return na("fonts_in_whitelist", "XML 中未显式声明字体")
    bad = sorted(f for f in used if f.lower() not in allowed)
    score = 1.0 - len(bad) / len(used)
    if not bad:
        return ok("fonts_in_whitelist", f"{len(used)} 种字体均在白名单内",
                  {"used": used})
    return partial("fonts_in_whitelist", score,
                   f"{len(bad)} 种字体不在白名单内：{bad}",
                   {"offenders": bad, "used": used, "allowed": sorted(allowed)})


#: Deck-level accent reference carried into one-slide views, like the furniture
#: recurrence: a single page cannot tell which red is the deck's red.
ACCENT_KEY = "deck_accents"
#: A fill counts as an accent when it is clearly coloured: tints, near-blacks
#: and greys are surfaces and text, not the colour the deck is identified by.
ACCENT_MIN_SATURATION = 0.45
ACCENT_LIGHTNESS = (0.20, 0.75)
ACCENT_MIN_ALPHA = 0.9


def _hls(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    hue, lightness, saturation = colorsys.rgb_to_hls(*(c / 255.0 for c in rgb))
    return hue * 360.0, lightness, saturation


def _slide_accent(slide: dict) -> dict | None:
    """The page's largest solid accent fill, by painted area."""
    areas: dict[str, float] = {}
    owner: dict[str, dict] = {}
    for shape in slide.get("shapes") or []:
        fill = shape.get("fill") or {}
        rgb = parse_hex(fill.get("hex"))
        alpha = fill.get("alpha")
        if rgb is None or (isinstance(alpha, (int, float))
                           and float(alpha) < ACCENT_MIN_ALPHA):
            continue
        _hue, lightness, saturation = _hls(rgb)
        if (saturation < ACCENT_MIN_SATURATION
                or not ACCENT_LIGHTNESS[0] <= lightness <= ACCENT_LIGHTNESS[1]):
            continue
        key = str(fill["hex"]).upper()
        _x, _y, width, height = (shape.get("bbox") or [0, 0, 0, 0])[:4]
        area = max(0.0, float(width)) * max(0.0, float(height))
        areas[key] = areas.get(key, 0.0) + area
        if area > float(owner.get(key, {}).get("_area", -1.0)):
            owner[key] = {"_area": area, "id": shape.get("id"),
                          "bbox": shape.get("bbox")}
    if not areas:
        return None
    colour = max(areas, key=areas.get)
    return {"color": colour, "shape": owner[colour]["id"],
            "bbox": owner[colour]["bbox"]}


def accent_context(state: dict) -> dict:
    """Each page's dominant accent, for replay against one page at a time."""
    return {"by_slide": {slide.get("slide_index"): accent
                         for slide in state.get("slides") or []
                         if (accent := _slide_accent(slide)) is not None}}


@checker("accent_consistency", category=CAT, default_level="should",
         default_weight=1.0)
def accent_consistency(state: dict, min_delta_e: float = 8.0,
                       max_delta_e: float = 18.0,
                       hue_tolerance_deg: float = 20.0,
                       min_reference_slides: int = 3,
                       drift_deficit: float = 0.5) -> CheckResult:
    """A page's main colour should be the deck's main colour, not a near miss.

    The deck's reference is the dominant accent the most pages share. A page
    whose dominant accent has the same hue but sits `min_delta_e`..`max_delta_e`
    away reads as the same colour printed wrong (for example, cover and closing
    using #E63F26 while every content page uses #C42819, ΔE00 9.1).
    Below the floor the drift is not visible when flipping pages, which is not a
    side-by-side comparison; above the ceiling it is a deliberate second tone of
    the palette (#2196F3 / #0D47A1 at 29.8), and other hues are other accents.

    A drift is cosmetic, so a page costs `drift_deficit`, not its whole score.
    """
    context = state.get(ACCENT_KEY) or accent_context(state)
    by_slide = context.get("by_slide") or {}
    counts: dict[str, int] = {}
    for accent in by_slide.values():
        counts[accent["color"]] = counts.get(accent["color"], 0) + 1
    if not counts:
        return na("accent_consistency", "没有可识别的主色填充")
    reference = max(counts, key=lambda colour: (counts[colour], colour))
    if counts[reference] < min_reference_slides:
        return na("accent_consistency",
                  f"主色 {reference} 只出现在 {counts[reference]} 页，不足以作为基准")
    reference_rgb = parse_hex(reference)
    reference_hue = _hls(reference_rgb)[0]
    offenders = []
    total = 0
    for slide in state.get("slides") or []:
        accent = by_slide.get(slide.get("slide_index"))
        if accent is None:
            continue
        total += 1
        rgb = parse_hex(accent["color"])
        hue_gap = abs(_hls(rgb)[0] - reference_hue)
        hue_gap = min(hue_gap, 360.0 - hue_gap)
        drift = delta_e00(rgb, reference_rgb)
        if hue_gap <= hue_tolerance_deg and min_delta_e <= drift < max_delta_e:
            offenders.append({
                "slide": slide.get("slide_index"),
                "shape": accent["shape"],
                "bbox": accent["bbox"],
                "color": accent["color"],
                "reference": reference,
                "reference_slides": counts[reference],
                "delta_e00": round(drift, 1),
            })
    if not total:
        return na("accent_consistency", "本页没有主色填充")
    evidence = {"reference": reference, "reference_slides": counts[reference],
                "offenders": offenders[:20]}
    if not offenders:
        return ok("accent_consistency",
                  f"{total} 页主色与全篇主色 {reference} 一致", evidence)
    score = max(0.0, 1.0 - drift_deficit * len(offenders) / total)
    pages = "、".join(str(o["slide"] + 1) for o in offenders[:6])
    return partial(
        "accent_consistency", score,
        f"第 {pages} 页主色与全篇主色 {reference} 不一致"
        f"（ΔE00 {offenders[0]['delta_e00']}）",
        evidence,
    )


def _collect_declared_colors(state: dict) -> dict[str, int]:
    seen: dict[str, int] = {}
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            fill_hex = sp.get("fill", {}).get("hex")
            if fill_hex:
                seen[fill_hex] = seen.get(fill_hex, 0) + 1
            for para in sp.get("paragraphs") or []:
                for run in para.get("runs") or []:
                    color = run.get("color")
                    if color:
                        seen[color] = seen.get(color, 0) + 1
    return seen


@checker("colors_within_palette", category=CAT, default_level="should", default_weight=2.0)
def colors_within_palette(state: dict, palette: tuple = (),
                          tolerance_de00: float = 6.0) -> CheckResult:
    """Text and fill colours must stay within the declared brand palette.

    Matching uses CIEDE2000 rather than exact hex equality, because a colour one
    step off in the theme is perceptually the brand colour and failing it would
    be pedantic.
    """
    targets = [t for p in palette if (t := parse_hex(p))]
    if not targets:
        return na("colors_within_palette", "未声明品牌色板")

    seen = _collect_declared_colors(state)
    if not seen:
        return na("colors_within_palette", "XML 中未显式声明颜色")

    offenders = []
    for hexv, count in seen.items():
        rgb = parse_hex(hexv)
        if rgb is None:
            continue
        best = min(delta_e00(rgb, t) for t in targets)
        if best > tolerance_de00:
            offenders.append({"color": hexv, "uses": count, "delta_e00": round(best, 2)})
    score = 1.0 - len(offenders) / len(seen)
    if not offenders:
        return ok("colors_within_palette",
                  f"{len(seen)} 种颜色与色板色差均在 ΔE00 {tolerance_de00} 以内")
    offenders.sort(key=lambda o: -o["uses"])
    return partial("colors_within_palette", score,
                   f"{len(offenders)}/{len(seen)} 种颜色超出品牌色板",
                   {"offenders": offenders[:20], "palette": list(palette)})
