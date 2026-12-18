"""Typographic conventions that XML can establish without judging taste.

Two things live here, and neither overlaps `style.py`. `min_font_size` asks
whether text can be read at all; these ask whether it was *set* by someone who
knew the conventions of the script they were writing in, and whether the deck
distinguishes a heading from a body line. Both are craft signals a reader
notices immediately and a floor check cannot see.

Everything below is scored as a rate over the population it applies to, never
against an absolute hit count. A count threshold makes the same defect free on
page 4 and fatal on page 40; "one in six paragraphs" means the same thing in
both decks.
"""

from __future__ import annotations

import re

from core.checks import CheckResult, checker, na, ok, partial
from .style import DEFAULT_FONT_PT, _is_marker_glyph, _run_is_bold, _run_size_pt

CAT = "style"

_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK_RE = re.compile(f"[{_CJK}]")

#: A separator belongs to the clause it introduces, so it is judged by what
#: is conventional bilingual labelling, not a defect - and it was 30% of every
#: hit on the reference corpus before this was split out. The trailing group is
#: the first non-space character, empty at the end of a line.
#:
#: `.` is absent on purpose: it is a decimal point, an abbreviation, a file
#: no run-level rule separates those without a tokenizer.
_HALFWIDTH_SEPARATOR = re.compile(f"(?<=[{_CJK}])([,;:!?])\\s*(.?)")
_LATIN_HEAD = re.compile(r"[A-Za-z0-9]")

#: Brackets are judged by their contents instead, for the same reason and by the
#: accepted practice, around Chinese they are not. Only the opening bracket is
#: matched - counting the closing one too charged every such phrase twice.
_HALFWIDTH_PAREN_AFTER_CJK = re.compile(f"(?<=[{_CJK}])\\(([^)]*)\\)?")

#: with one is nearly always a break inserted in the wrong place rather than a
#: stylistic choice, which is what makes this worth scoring at all.
_LINE_START_FORBIDDEN = set("、。，；：？！）」》】〕｝’”》")

_PUNCT_NAMES = {",": "，", ";": "；", ":": "：", "!": "！", "?": "？"}


def _iter_paragraphs(state: dict):
    """Non-empty paragraphs with the raw 0-based slide index they sit on.

    `offenders[].slide` is a `slide_index` everywhere in this package; the report
    renderer and the L1 judge each add the display offset themselves.
    """
    for slide in state.get("slides", []):
        index = int(slide.get("slide_index", 0))
        for shape in slide.get("shapes", []):
            for para in shape.get("paragraphs") or []:
                text = (para.get("text") or "").strip()
                if text:
                    yield index, shape, para, text


def _halfwidth_violations(text: str) -> list[str]:
    """Halfwidth marks used where the Chinese fullwidth form is required."""
    hits = [_PUNCT_NAMES[m.group(1)]
            for m in _HALFWIDTH_SEPARATOR.finditer(text)
            if not _LATIN_HEAD.match(m.group(2) or "")]
    for m in _HALFWIDTH_PAREN_AFTER_CJK.finditer(text):
        if _CJK_RE.search(m.group(1) or ""):
            hits.append("（")
    return hits


@checker("zh_punctuation", category=CAT,
         default_level="should", default_weight=1.0)
def zh_punctuation(state: dict, min_paragraphs: int = 8) -> CheckResult:
    """Chinese text uses fullwidth punctuation and never opens a line with a mark.

    Only two rules are enforced, both of which a Chinese reader would mark as
    an error rather than a preference, and both scoped by the language of the
    text the mark actually serves rather than by the character in front of it.
    The widely cited "space between Han and Latin" rule is deliberately absent:
    it is a house style, PowerPoint applies optical spacing of its own, and
    enforcing it would charge a large share of perfectly conventional decks.

    A deck with fewer than `min_paragraphs` Chinese paragraphs is `na`. At that
    size one stray comma moves the score by a tenth, which is measurement noise
    dressed up as a finding.
    """
    considered, offenders = 0, []
    counts = {"halfwidth": 0, "line_start": 0}
    for index, shape, _para, text in _iter_paragraphs(state):
        if not _CJK_RE.search(text) or _is_marker_glyph(text):
            continue
        considered += 1
        hits = _halfwidth_violations(text)
        opens_forbidden = text[0] in _LINE_START_FORBIDDEN
        if not hits and not opens_forbidden:
            continue
        reasons = []
        if hits:
            counts["halfwidth"] += len(hits)
            reasons.append("半角标点应为 " + "".join(sorted(set(hits))))
        if opens_forbidden:
            counts["line_start"] += 1
            reasons.append(f"行首禁排字符“{text[0]}”")
        offenders.append({
            "slide": index,
            "shape_id": shape.get("id"),
            "text": text[:60],
            "reasons": reasons,
        })

    if considered < max(1, int(min_paragraphs)):
        return na("zh_punctuation",
                  f"中文段落仅 {considered} 段，不足以判定排版习惯")

    rate = len(offenders) / considered
    evidence = {"paragraphs": considered, "violating_paragraphs": len(offenders),
                "by_rule": counts, "offenders": offenders[:50]}
    if not offenders:
        return ok("zh_punctuation", f"{considered} 段中文标点使用规范", evidence)
    return partial("zh_punctuation", 1.0 - rate,
                   f"{len(offenders)}/{considered} 段中文标点不规范",
                   evidence)


def _slide_text_styles(slide: dict) -> tuple[int, set[tuple[float, bool]]]:
    """Distinct (size, bold) pairs on a slide, and how many shapes carry text.

    Bold counts as hierarchy on its own: a 16pt bold heading over 16pt body is
    differentiated typography, and flagging it for sharing a point size would
    measure one mechanism rather than the effect.
    """
    styles: set[tuple[float, bool]] = set()
    shapes_with_text = 0
    for shape in slide.get("shapes", []):
        has_text = False
        for para in shape.get("paragraphs") or []:
            text = (para.get("text") or "").strip()
            if not text or _is_marker_glyph(text):
                continue
            has_text = True
            runs = para.get("runs") or []
            if not runs:
                size = para.get("font_pt")
                styles.add((round(float(size or DEFAULT_FONT_PT), 1),
                            bool(para.get("bold"))))
                continue
            for run in runs:
                if not (run.get("text") or "").strip():
                    continue
                styles.add((round(_run_size_pt(run, para), 1),
                            _run_is_bold(run, para)))
        shapes_with_text += 1 if has_text else 0
    return shapes_with_text, styles


@checker("font_size_hierarchy", category=CAT,
         default_level="should", default_weight=1.0)
def font_size_hierarchy(state: dict, min_text_shapes: int = 2) -> CheckResult:
    """Content slides distinguish heading from body text typographically.

    A slide where every run shares one size and one weight reads as an
    undifferentiated block: nothing tells the eye where to start. This is the
    one part of "visual hierarchy" that XML settles outright, so it is measured
    here instead of being left to the L3 judge to intuit.

    Slides carrying fewer than `min_text_shapes` text objects are excluded, not
    failed. A section divider or a full-bleed quote is *supposed* to be a single
    typographic voice, and counting it would penalise correct design.
    """
    eligible, flat = 0, []
    for slide in state.get("slides", []):
        index = int(slide.get("slide_index", 0))
        shapes_with_text, styles = _slide_text_styles(slide)
        if shapes_with_text < max(2, int(min_text_shapes)) or not styles:
            continue
        eligible += 1
        if len(styles) == 1:
            size, bold = next(iter(styles))
            flat.append({"slide": index, "text_shapes": shapes_with_text,
                         "only_style": {"size_pt": size, "bold": bold}})

    if not eligible:
        return na("font_size_hierarchy", "没有包含多个文本对象的内容页")

    score = 1.0 - len(flat) / eligible
    evidence = {"eligible_slides": eligible, "flat_slides": flat[:50]}
    if not flat:
        return ok("font_size_hierarchy",
                  f"{eligible} 个内容页均有字号或字重层级", evidence)
    return partial("font_size_hierarchy", score,
                   f"{len(flat)}/{eligible} 个内容页所有文字字号字重完全相同，缺少层级",
                   evidence)
