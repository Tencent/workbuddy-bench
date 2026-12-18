"""Disk cache for the extraction layer.

Keyed on the deck's own hash plus the versions of everything that can change
the artefacts. Rendering plus the metrics engine dominates wall time (the latter
takes minutes per deck), so re-judging while iterating on checkers must not pay
that cost twice.
"""

from __future__ import annotations

import json
import os

from .. import EXTRACT_VERSION
from .render import DEFAULT_DPI, attach_render, renderer_cache_identity
from .state import extract_state, file_sha256
from .image_diagnostics import attach_image_diagnostics

CACHE_DIRNAME = ".ppt_eval_cache"


def cache_key(pptx_path: str, dpi: int = DEFAULT_DPI) -> str:
    # The renderer's identity is in the key because switching renderers changes
    # the pixels for every deck, and the artefacts on disk carry no mark saying
    # which one drew them.
    return (f"{file_sha256(pptx_path)[:16]}_e{EXTRACT_VERSION}"
            f"_r{renderer_cache_identity()}_d{dpi}")


def cache_dir_for(pptx_path: str, root: str | None = None, dpi: int = DEFAULT_DPI) -> str:
    base = root or os.path.join(os.path.dirname(os.path.abspath(pptx_path)), CACHE_DIRNAME)
    return os.path.join(base, cache_key(pptx_path, dpi))


def load_or_extract(pptx_path: str, cache_root: str | None = None,
                    dpi: int = DEFAULT_DPI, render: bool = True,
                    force: bool = False) -> tuple[dict, dict]:
    """Return (state, meta). `meta` carries cache and render diagnostics."""
    cdir = cache_dir_for(pptx_path, cache_root, dpi)
    state_path = os.path.join(cdir, "state.json")
    render_dir = os.path.join(cdir, "renders")

    if not force and os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
        state["_pptx_path"] = os.path.abspath(pptx_path)
        state["_cache_dir"] = cdir
        attach_image_diagnostics(state, pptx_path)
        return state, {"cache": "hit", "cache_dir": cdir}

    os.makedirs(cdir, exist_ok=True)
    state = extract_state(pptx_path)
    state["_pptx_path"] = os.path.abspath(pptx_path)
    state["_cache_dir"] = cdir

    render_meta: dict = {"engine": None, "status": "unavailable",
                         "error": "render skipped"}
    if render:
        render_meta = attach_render(state, pptx_path, out_dir=render_dir, dpi=dpi)

    attach_image_diagnostics(state, pptx_path)

    cache_state = {k: v for k, v in state.items() if not k.startswith("_")}
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(cache_state, fh, ensure_ascii=True, indent=2)

    return state, {"cache": "miss", "cache_dir": cdir, "render": render_meta}
