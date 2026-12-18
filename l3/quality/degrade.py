"""Synthetic degradation: build decks that are definitely worse than an original.

This is the highest-value piece of L3 validation because the ground truth is
constructed rather than observed. Nobody has to label anything: a deck with its
palette replaced by high-saturation complements is worse than the same deck
unmodified, and if the judge cannot order that pair it has no discriminative
power at all.

The severity of every operator is deliberately capped below L1's hard limits. If
a degradation shrank body text to 8pt, `min_font_size` would fire, the deck would
be capped by a blocker, and the pair would be ordered correctly by the
deterministic layer while telling us nothing about the VLM. The point is to
degrade *perception only*, leaving every hard constraint satisfied.

Each operator returns a note describing what it did, which goes into the
validation report so a failed pair can be inspected.
"""

from __future__ import annotations

import copy
import os
import random
from dataclasses import dataclass

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Emu, Pt

# Body text floor used by the operators. L1's soft floor is 12pt, so staying at
# or above it guarantees no readability blocker fires.
L1_MIN_FONT_PT = 12.0
SHRINK_TARGET_PT = 13.0

# Two palettes, split by role and both verified against L1's contrast floor.
#
# The obvious choice - saturated cyan and lime on white - drops below 3:1 and
# fires `min_contrast`. That would order the pair by blocker before the VLM was
# consulted, so the test would pass while measuring nothing. Text colours are
# therefore dark enough to clear 4.5:1 on white and 3:1 on any fill below, and
# fills are light enough to clear it against dark text. The result is genuinely
# ugly - clashing hues at full saturation - and fully readable, which is exactly
# the split this operator needs.
CLASH_TEXT = [RGBColor(0x66, 0x00, 0xCC), RGBColor(0x00, 0x7A, 0x00),
              RGBColor(0xB3, 0x47, 0x00), RGBColor(0x00, 0x33, 0xCC),
              RGBColor(0x8B, 0x00, 0x00), RGBColor(0xD5, 0x00, 0x32)]
CLASH_FILL = [RGBColor(0xFF, 0xF2, 0x00), RGBColor(0x7B, 0xFF, 0xE0),
              RGBColor(0xFF, 0xAE, 0xCF), RGBColor(0xD9, 0xFF, 0x66),
              RGBColor(0xFF, 0xD1, 0xA3)]

FONT_SOUP = ["Arial Black", "Courier New", "Comic Sans MS", "Times New Roman",
             "Impact"]


@dataclass
class Degradation:
    name: str
    description: str
    # Dimensions this operator is expected to damage. Used by the validation
    # report to say whether the judge lost points in the right place.
    targets: tuple[str, ...]


DEGRADATIONS: dict[str, Degradation] = {
    "clash_palette": Degradation(
        "clash_palette", "主色替换为高饱和互补撞色（保持对比度合规）", ("color",)),
    "misalign": Degradation(
        "misalign", "所有元素随机偏移 6-10pt，破坏网格对齐", ("layout",)),
    "font_soup": Degradation(
        "font_soup", "字体替换为 5 种混排", ("text", "color")),
    "squeeze_whitespace": Degradation(
        "squeeze_whitespace", "元素外扩，留白压缩", ("layout",)),
    "shrink_body": Degradation(
        "shrink_body", f"正文字号降到 {SHRINK_TARGET_PT}pt（仍在 L1 底线之上）",
        ("text",)),
    "shuffle_order": Degradation(
        "shuffle_order", "打乱页序（仅用于测 coherence）", ("coherence",)),
}


def _iter_shapes(slide):
    """Flatten groups so operators reach every leaf shape."""
    stack = list(slide.shapes)
    while stack:
        shape = stack.pop()
        if shape.shape_type is not None and getattr(shape, "shape_type", None) == 6:
            try:
                stack += list(shape.shapes)
                continue
            except (AttributeError, ValueError):
                pass
        yield shape


def _runs(shape):
    if not getattr(shape, "has_text_frame", False):
        return
    for para in shape.text_frame.paragraphs:
        for run in para.runs:
            yield para, run


def _clash_palette(prs, rng: random.Random) -> str:
    touched = 0
    for slide in prs.slides:
        for shape in _iter_shapes(slide):
            for _para, run in _runs(shape):
                run.font.color.rgb = rng.choice(CLASH_TEXT)
                touched += 1
            try:
                if shape.fill.type is not None and shape.fill.type == 1:
                    shape.fill.fore_color.rgb = rng.choice(CLASH_FILL)
                    touched += 1
            except (AttributeError, ValueError, TypeError):
                pass
    return f"改色 {touched} 处"


def _misalign(prs, rng: random.Random) -> str:
    # 6-10pt is enough to destroy a grid while keeping everything on canvas, so
    # `within_canvas` does not fire and turn this into an L1 test.
    touched = 0
    for slide in prs.slides:
        for shape in _iter_shapes(slide):
            try:
                dx = Pt(rng.uniform(6, 10) * rng.choice((-1, 1)))
                dy = Pt(rng.uniform(6, 10) * rng.choice((-1, 1)))
                shape.left = Emu(max(0, int(shape.left) + int(dx)))
                shape.top = Emu(max(0, int(shape.top) + int(dy)))
                touched += 1
            except (AttributeError, TypeError, ValueError):
                pass
    return f"偏移 {touched} 个元素"


def _font_soup(prs, rng: random.Random) -> str:
    touched = 0
    for slide in prs.slides:
        for shape in _iter_shapes(slide):
            for _para, run in _runs(shape):
                run.font.name = rng.choice(FONT_SOUP)
                touched += 1
    return f"改字体 {touched} 处，共 {len(FONT_SOUP)} 种混排"


def _squeeze_whitespace(prs, rng: random.Random) -> str:
    """Grow every shape toward the canvas edges, collapsing margins.

    Growth is clamped to the slide so nothing crosses the boundary: this must
    read as "cramped", not as "off canvas", or L1 catches it first.
    """
    del rng
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    touched = 0
    for slide in prs.slides:
        for shape in _iter_shapes(slide):
            try:
                grow_w = int(shape.width * 0.16)
                grow_h = int(shape.height * 0.16)
                left = max(0, int(shape.left) - grow_w // 2)
                top = max(0, int(shape.top) - grow_h // 2)
                shape.left, shape.top = Emu(left), Emu(top)
                shape.width = Emu(min(int(shape.width) + grow_w, sw - left))
                shape.height = Emu(min(int(shape.height) + grow_h, sh - top))
                touched += 1
            except (AttributeError, TypeError, ValueError):
                pass
    return f"外扩 {touched} 个元素"


def _shrink_body(prs, rng: random.Random) -> str:
    """Drop body text to just above L1's floor.

    Titles are left alone: shrinking them changes the visual hierarchy in a way
    that reads as a layout defect, muddying which dimension the operator tests.
    """
    del rng
    touched = 0
    for slide in prs.slides:
        for shape in _iter_shapes(slide):
            if getattr(shape, "name", "") and "Title" in shape.name:
                continue
            for para, run in _runs(shape):
                current = run.font.size or para.font.size
                if current is not None and current.pt <= SHRINK_TARGET_PT:
                    continue
                run.font.size = Pt(SHRINK_TARGET_PT)
                touched += 1
    return f"缩小 {touched} 处正文至 {SHRINK_TARGET_PT}pt（L1 底线 {L1_MIN_FONT_PT}pt 之上）"


def _shuffle_order(prs, rng: random.Random) -> str:
    """Reorder slides by rewriting the presentation's slide id list.

    python-pptx exposes no reorder API, so the underlying XML list is permuted
    directly; the slide parts themselves are untouched.
    """
    id_list = prs.slides._sldIdLst  # no public reorder API exists
    entries = list(id_list)
    if len(entries) < 3:
        return "页数不足 3，未打乱"
    shuffled = entries[:]
    for _ in range(20):
        rng.shuffle(shuffled)
        if shuffled != entries:
            break
    for entry in entries:
        id_list.remove(entry)
    for entry in shuffled:
        id_list.append(entry)
    return f"重排 {len(entries)} 页"


_OPERATORS = {
    "clash_palette": _clash_palette,
    "misalign": _misalign,
    "font_soup": _font_soup,
    "squeeze_whitespace": _squeeze_whitespace,
    "shrink_body": _shrink_body,
    "shuffle_order": _shuffle_order,
}


def apply_degradation(src_pptx: str, name: str, out_pptx: str, *,
                      seed: int = 0) -> dict:
    """Write a degraded copy of `src_pptx`. Returns a record of what changed."""
    if name not in _OPERATORS:
        raise KeyError(f"未知劣化算子 '{name}'；可用: {sorted(_OPERATORS)}")
    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    prs = Presentation(src_pptx)
    detail = _OPERATORS[name](prs, random.Random(seed))
    prs.save(out_pptx)
    meta = DEGRADATIONS[name]
    return {"degradation": name, "description": meta.description,
            "targets": list(meta.targets), "detail": detail,
            "source": os.path.abspath(src_pptx), "output": os.path.abspath(out_pptx),
            "seed": seed}


def build_suite(src_pptx: str, out_dir: str, *,
                names: list[str] | None = None, seed: int = 0) -> list[dict]:
    """One degraded variant per operator, alongside the untouched original."""
    names = names or list(_OPERATORS)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src_pptx))[0]
    records = []
    for name in names:
        out = os.path.join(out_dir, f"{stem}__{name}.pptx")
        try:
            records.append(apply_degradation(src_pptx, name, out, seed=seed))
        except (OSError, ValueError, TypeError, LookupError, AttributeError,
                RuntimeError, ArithmeticError) as exc:
            records.append({"degradation": name, "error":
                            f"{type(exc).__name__}: {exc}",
                            "source": os.path.abspath(src_pptx)})
    return records


__all__ = ["DEGRADATIONS", "apply_degradation", "build_suite", "copy"]
