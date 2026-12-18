"""Text extent estimation, used to precompute overflow in the extraction layer.

This is an *estimate*, not a typesetting engine. It exists so that geometry
checkers stay pure arithmetic over state.json instead of depending on a render.
Consumers must therefore always apply a tolerance (see `no_overflow`).

Width model: a glyph's advance is approximated as a multiple of the font size,
bucketed by script. CJK ideographs are full-width, latin is ~0.5em on average,
digits and spaces slightly narrower. Real fonts vary by roughly +/-10%, which is
why the default tolerance is 2pt rather than 0.
"""

from __future__ import annotations

import unicodedata

DEFAULT_FONT_PT = 18.0
DEFAULT_LINE_SPACING = 1.2
# Extra leading LibreOffice/PowerPoint add below the last line of a paragraph.
PARAGRAPH_SPACING_EM = 0.0

_WIDE_CATEGORIES = {"W", "F"}


def char_width_em(ch: str) -> float:
    """Advance width of one character in em units (multiples of font size)."""
    if ch == "\t":
        return 2.0
    if ch == " ":
        return 0.26
    if unicodedata.east_asian_width(ch) in _WIDE_CATEGORIES:
        return 1.0
    if ch.isdigit():
        return 0.55
    if ch.isupper():
        return 0.68
    if ch in ".,:;!|'i lIjft":
        return 0.30
    return 0.52


def text_width_pt(text: str, font_pt: float, bold: bool = False) -> float:
    """Rendered width of a single unwrapped text run, in points."""
    em = sum(char_width_em(c) for c in text)
    # Bold faces are wider; 3% is the usual synthetic-bold delta.
    return em * font_pt * (1.03 if bold else 1.0)


def wrapped_line_count(text: str, font_pt: float, avail_width_pt: float,
                       bold: bool = False) -> int:
    """Number of lines `text` occupies when wrapped into `avail_width_pt`.

    Wrapping is greedy and breaks on spaces for latin text, but allows breaking
    between any two CJK characters, which matches how both PowerPoint and
    LibreOffice lay out Chinese text.
    """
    if not text:
        return 1
    if avail_width_pt <= 0:
        return 1

    lines = 1
    used = 0.0
    scale = font_pt * (1.03 if bold else 1.0)
    pending = 0.0  # width of the current unbreakable latin word

    for ch in text:
        w = char_width_em(ch) * scale
        breakable = ch.isspace() or unicodedata.east_asian_width(ch) in _WIDE_CATEGORIES

        if breakable:
            if used + pending + w > avail_width_pt and used + pending > 0:
                lines += 1
                used = pending + w
            else:
                used += pending + w
            pending = 0.0
        else:
            pending += w
            if pending > avail_width_pt:
                # A single word longer than the line: hard-break it.
                lines += 1
                used = 0.0
                pending = w
            elif used + pending > avail_width_pt:
                lines += 1
                used = 0.0

    return lines


def paragraph_height_pt(text: str, font_pt: float, avail_width_pt: float,
                        line_spacing: float = DEFAULT_LINE_SPACING,
                        bold: bool = False,
                        space_before_pt: float = 0.0,
                        space_after_pt: float = 0.0) -> tuple[int, float]:
    """Return (line_count, height_pt) for one paragraph."""
    n = wrapped_line_count(text, font_pt, avail_width_pt, bold=bold)
    height = n * font_pt * line_spacing + space_before_pt + space_after_pt
    return n, height


def estimate_text_block(paragraphs: list[dict], avail_width_pt: float) -> dict:
    """Estimate the extent of a whole text frame.

    `paragraphs` items use the shape produced by the extractor:
        {"text": str, "font_pt": float, "bold": bool, "line_spacing": float,
         "space_before_pt": float, "space_after_pt": float}
    """
    total_h = 0.0
    total_lines = 0
    max_line_w = 0.0

    for para in paragraphs:
        font_pt = para.get("font_pt") or DEFAULT_FONT_PT
        spacing = para.get("line_spacing") or DEFAULT_LINE_SPACING
        text = para.get("text") or ""
        bold = bool(para.get("bold"))
        n, h = paragraph_height_pt(
            text, font_pt, avail_width_pt, spacing, bold,
            para.get("space_before_pt") or 0.0,
            para.get("space_after_pt") or 0.0,
        )
        total_lines += n
        total_h += h
        max_line_w = max(max_line_w, min(text_width_pt(text, font_pt, bold),
                                         avail_width_pt if n > 1 else float("inf")))

    return {"lines": total_lines, "height_pt": total_h, "max_line_width_pt": max_line_w}
