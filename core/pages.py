"""Human-facing page numbers.

Extraction stores 0-based ``slide_index``. Reports, VLM prompts and L2c
arithmetic convert that to a 1-based page number when the deck starts at 0.
Keeping the conversion in one place stops L1, L1-judge and L2c drifting apart.
"""

from __future__ import annotations


def page_offset(state: dict) -> int:
    indices = [s.get("slide_index") for s in state.get("slides", [])
               if isinstance(s.get("slide_index"), int)]
    return 1 if indices and min(indices) == 0 else 0


def display_page(slide: dict, state: dict | None = None,
                 offset: int | None = None) -> int:
    if offset is None:
        offset = page_offset(state or {"slides": [slide]})
    idx = slide.get("slide_index", 0)
    return int(idx) + offset if isinstance(idx, int) else int(offset)
