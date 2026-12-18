"""Render and measure slides with the paper LibreOffice backend."""
from __future__ import annotations
import os
import subprocess
import zipfile
from .libreoffice import identity as renderer_cache_identity, render_deck

DEFAULT_DPI = 144
RENDER_ENGINE = renderer_cache_identity()
_HARNESS_ERRORS = (
    ImportError,
    OSError,
    subprocess.SubprocessError,
    zipfile.BadZipFile,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
)


class RenderUnavailable(RuntimeError):
    pass


def missing_fonts(state):
    return [], "unverified-libreoffice"


def _measure_text_layer(state: dict, layout_path: str | None) -> dict:
    """Replace estimated text extents with the renderer's, and say so.

    The status is recorded rather than inferred from the presence of the
    `measured_*` keys, because "the layout was unreadable" and "this frame's text
    could not be located in it" are different failures and only the second one
    is about a particular frame.
    """
    if not layout_path or not os.path.exists(layout_path):
        return {"status": "unavailable",
                "error": "no layout kept from this render"}
    try:
        from .textlayer import measure_overflow

        summary = measure_overflow(state, layout_path)
    except _HARNESS_ERRORS as exc:
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    summary["status"] = "ok"
    summary["layout"] = layout_path
    return summary


def _measure_plate_edges(state: dict) -> dict:
    """Measure how visible each candidate card's boundary is in the render."""
    try:
        from .plates import measure_plate_edges

        summary = measure_plate_edges(state)
    except _HARNESS_ERRORS as exc:
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    summary["status"] = "ok"
    return summary


def attach_render(state: dict, pptx_path: str | None = None,
                  out_dir: str | None = None, dpi: int = DEFAULT_DPI) -> dict:
    """Render and write the results into `state["render"]`. Never raises.

    `state["render"]` is the single place downstream code reads renderer identity
    from, so the key names here are the same ones `report.result` records.

    `status` distinguishes three outcomes that must not be conflated:
      unavailable - no renderer on this machine; degrade, blame nobody
      error       - the renderer or this code failed; a harness problem
      degraded    - rendered, but the output is not trustworthy
    """
    src = pptx_path or state.get("extract_meta", {}).get("source_path")
    meta: dict = {"engine": None, "engine_version": None, "dpi": dpi,
                  "status": "unavailable", "error": None, "pages": []}

    if not src:
        meta["status"] = "error"
        meta["error"] = "no source path recorded in state; cannot locate the deck"
        state["render"] = meta
        return meta

    if out_dir is None:
        out_dir = os.path.join(os.path.dirname(src), "_render",
                               os.path.splitext(os.path.basename(src))[0])

    try:
        info = render_deck(src, out_dir, dpi=dpi,
                           expected_pages=state["deck"]["slide_count"])
        meta.update(info)
        meta["status"] = "ok"
        for page in info["pages"]:
            if page["index"] < len(state["slides"]):
                state["slides"][page["index"]]["render"] = {
                    "png": page["png"], "px": page["px"],
                }
        if len(info["pages"]) != state["deck"]["slide_count"]:
            meta["status"] = "degraded"
            meta["error"] = (f"rendered {len(info['pages'])} pages but deck has "
                             f"{state['deck']['slide_count']}")
        meta["text_layer"] = _measure_text_layer(state, info.get("layout"))
        meta["plate_edges"] = _measure_plate_edges(state)
    except RenderUnavailable as exc:
        meta["error"] = str(exc)
    except _HARNESS_ERRORS as exc:
        # Not a missing renderer: something here is broken. Reporting it as
        # `unavailable` would disguise a harness bug as an environment gap, which
        # is how a defect like a wrong state key survives unnoticed.
        meta["status"] = "error"
        meta["error"] = f"{type(exc).__name__}: {exc}"

    missing, source = missing_fonts(state)
    if meta.get('font_audit'):
        missing = meta['font_audit']['unexpected_cjk_fonts']
        source = 'actual-pdf-inventory; see font_audit for scope and limitations'
    meta["fonts_missing"] = missing
    meta["font_inventory_source"] = source

    state["render"] = meta
    return meta
