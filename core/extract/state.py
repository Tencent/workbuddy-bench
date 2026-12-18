"""pptx -> state.json.

The single source of structural truth. Every checker reads this and nothing
else, so checkers stay decoupled and cheap to write.

Conventions that the rest of the codebase depends on:
  * All geometry is in **inches**, origin at the slide's top-left.
  * Group shapes are **flattened** into the top-level shape list with their
    transform applied, and keep a `group_id` so grouping is still visible.
    Without flattening, geometry checks silently miss everything inside groups.
  * `text_metrics.overflow_in` is precomputed here so geometry checkers remain
    pure arithmetic.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any, Iterator

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.exc import PythonPptxError
from pptx.oxml.ns import qn
from pptx.util import Emu, Length

from .. import EXTRACT_VERSION
from . import textmetrics as tm

try:
    from PIL.Image import DecompressionBombError as _PilBombError
except ImportError:
    _PilBombError = OSError  # type: ignore[assignment,misc]

_PPTX_PARSE_ERRORS = (
    PythonPptxError,
    etree.LxmlError,
    _PilBombError,
    ImportError,
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
    EOFError,
    SyntaxError,
)

EMU_PER_INCH = 914400
EMU_PER_PT = 12700

PLACEHOLDER_PATTERNS = (
    "单击此处添加", "单击此处编辑", "点击此处添加", "点击此处编辑",
    "click to add", "click to edit", "添加标题", "添加文本",
    "lorem ipsum", "your text here", "在此处键入", "标题文本",
)


def _in(emu: Any) -> float | None:
    if emu is None:
        return None
    return float(Emu(int(emu)).inches)


def _pt(emu: Any) -> float | None:
    if emu is None:
        return None
    return float(int(emu)) / EMU_PER_PT


# --------------------------------------------------------------------------- #
# theme
# --------------------------------------------------------------------------- #

_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _extract_theme(prs) -> dict:
    """Best-effort theme font/colour scheme. Absent themes are not an error."""
    out: dict[str, Any] = {"fonts": {}, "colors": {}, "color_map": {}}
    try:
        master_part = prs.slide_masters[0].part
        color_map = getattr(prs.slide_masters[0]._element, "clrMap", None)
        if color_map is not None:
            out["color_map"] = dict(color_map.attrib)
        theme_part = None
        for rel in master_part.rels.values():
            if "theme" in rel.reltype:
                theme_part = rel.target_part
                break
        if theme_part is None:
            return out

        root = etree.fromstring(theme_part.blob)
        scheme = root.find(f".//{_A_NS}fontScheme")
        if scheme is not None:
            for tag, key in (("majorFont", "major"), ("minorFont", "minor")):
                node = scheme.find(f"{_A_NS}{tag}/{_A_NS}latin")
                if node is not None:
                    out["fonts"][key] = node.get("typeface")
        clr = root.find(f".//{_A_NS}clrScheme")
        if clr is not None:
            for child in clr:
                name = child.tag.replace(_A_NS, "")
                srgb = child.find(f"{_A_NS}srgbClr")
                if srgb is not None:
                    out["colors"][name] = "#" + str(srgb.get("val", "")).upper()
                    continue
                # dk1/lt1 commonly use a:sysClr rather than a:srgbClr.  The
                # `lastClr` fallback is the resolved RGB value Office renders.
                system = child.find(f"{_A_NS}sysClr")
                if system is not None and system.get("lastClr"):
                    out["colors"][name] = "#" + str(system.get("lastClr")).upper()
    except _PPTX_PARSE_ERRORS:  # theme parsing must never break extraction
        pass
    return out


# --------------------------------------------------------------------------- #
# run / paragraph level
# --------------------------------------------------------------------------- #

def _solid_fill_hex(fill) -> str | None:
    """Hex of a solid fill, or None for gradient/picture/none/inherited fills."""
    try:
        from pptx.enum.dml import MSO_FILL

        if fill is None or fill.type is None:
            return None
        if fill.type != MSO_FILL.SOLID:
            return None
        rgb = getattr(fill.fore_color, "rgb", None)
        return f"#{rgb}" if rgb is not None else None
    except _PPTX_PARSE_ERRORS:
        return None


def _solid_line_color(solid, theme: dict[str, Any] | None) -> tuple[Any, str | None]:
    for tag in ("srgbClr", "schemeClr", "sysClr"):
        color = solid.find(f"{_A_NS}{tag}")
        if color is None:
            continue
        if tag == "srgbClr" and color.get("val"):
            return color, "#" + str(color.get("val")).upper()
        if tag == "schemeClr" and color.get("val"):
            return color, _resolve_scheme(str(color.get("val")), theme)
        if tag == "sysClr" and color.get("lastClr"):
            return color, "#" + str(color.get("lastClr")).upper()
        return color, None
    return None, None


def _line_info(shape, theme: dict[str, Any] | None = None) -> dict | None:
    """The shape's outline, or None when no solid outline is drawn."""
    try:
        sp_pr = shape._element.spPr
    except _PPTX_PARSE_ERRORS:
        return None
    if sp_pr is None:
        return None
    ln = sp_pr.find(f"{_A_NS}ln")
    if ln is None or ln.find(f"{_A_NS}noFill") is not None:
        return None
    solid = ln.find(f"{_A_NS}solidFill")
    if solid is None:
        return None
    color, hexv = _solid_line_color(solid, theme)
    if not hexv:
        return None
    # PowerPoint draws an outline without `w` at its 0.75pt default.
    raw_w = ln.get("w")
    width_pt = 0.75
    if raw_w is not None and str(raw_w).lstrip("-").isdigit():
        width_pt = round(int(raw_w) / EMU_PER_PT, 4)
    alpha = 1.0
    alpha_node = color.find(f"{_A_NS}alpha") if color is not None else None
    if alpha_node is not None and alpha_node.get("val") is not None:
        alpha = round(float(alpha_node.get("val")) / 100000.0, 4)
    return {"hex": hexv, "width_pt": width_pt, "alpha": alpha}


def _fill_info(shape) -> dict:
    info: dict[str, Any] = {"type": None, "hex": None, "alpha": None}
    try:
        fill = shape.fill
        info["type"] = str(fill.type) if fill.type is not None else None
        info["hex"] = _solid_fill_hex(fill)
        if str(info["type"] or "").startswith("GRADIENT"):
            stops = shape._element.spPr.xpath("./a:gradFill/a:gsLst/a:gs")
            opacity = []
            for stop in stops:
                nodes = stop.xpath("./*/a:alpha")
                opacity.append(float(nodes[-1].get("val")) / 100000.0 if nodes else 1.0)
            if opacity:
                # Use the most opaque stop; never average away an opaque band.
                info["alpha"] = round(max(opacity), 4)
        if info["hex"]:
            info["alpha"] = 1.0
            # Inspect the direct fill only. ``.//`` also captures the shape
            # outline's ``a:ln/a:solidFill``; taking its alpha would turn a
            # translucent card with an opaque border into an opaque card.
            alpha_nodes = shape._element.spPr.xpath(
                "./a:solidFill/*/a:alpha"
            )
            if alpha_nodes:
                raw = alpha_nodes[-1].get("val")
                if raw is not None:
                    info["alpha"] = round(float(raw) / 100000.0, 4)
    except _PPTX_PARSE_ERRORS:
        pass
    return info


def _slide_background_hex(slide, prs) -> str | None:
    """Effective slide background, following slide -> layout -> master."""
    for holder in (slide, getattr(slide, "slide_layout", None),
                   getattr(getattr(slide, "slide_layout", None), "slide_master", None)):
        if holder is None:
            continue
        try:
            hexv = _solid_fill_hex(holder.background.fill)
            if hexv:
                return hexv
        except _PPTX_PARSE_ERRORS:
            continue
    # Themes overwhelmingly use lt1 (white) as the page background.
    theme = _extract_theme(prs)
    return theme.get("colors", {}).get("lt1") or "#FFFFFF"


def _resolve_scheme(name: str, theme: dict[str, Any] | None = None) -> str | None:
    theme = theme or {}
    theme_colors = theme.get("colors") or {}
    color_map = theme.get("color_map") or {}
    name = color_map.get(name, name)
    name = {"tx1": "dk1", "bg1": "lt1", "tx2": "dk2", "bg2": "lt2"}.get(name, name)
    return theme_colors.get(name)


def _paragraph_default_color(para, theme: dict[str, Any] | None = None) -> str | None:
    """Effective run colour declared once at paragraph level via ``a:defRPr``.

    Generators routinely stamp a single colour on ``a:pPr/a:defRPr`` and leave
    every ``a:rPr`` unset. python-pptx then reports None at run level, and the
    theme-``tx1`` fallback would turn white-on-dark headers into black-on-dark
    and manufacture contrast violations. Reading ``defRPr`` recovers the colour
    the run actually inherits before falling back to the theme.
    """
    try:
        p_el = para._p
    except _PPTX_PARSE_ERRORS:
        return None
    if p_el is None:
        return None
    sf = p_el.find(f"{_A_NS}pPr/{_A_NS}defRPr/{_A_NS}solidFill")
    if sf is None:
        return None
    srgb = sf.find(f"{_A_NS}srgbClr")
    if srgb is not None and srgb.get("val"):
        return "#" + str(srgb.get("val")).upper()
    sch = sf.find(f"{_A_NS}schemeClr")
    if sch is not None and sch.get("val"):
        return _resolve_scheme(str(sch.get("val")).lower(), theme)
    return None


def _run_opacity(run, para) -> float:
    """How opaque the run's own colour is, 1.0 when nothing says otherwise.

    A generator writing `opacity: 0.09` on a display numeral produces the same
    `srgbClr val="FFFFFF"` as the white heading beside it; only `a:alpha`
    distinguishes the wash behind the heading from the heading. Without this,
    the declared colour describes a shape that is not on the page, which sends
    the raster ink match hunting for pixels that were never painted and lets a
    decorative backdrop be read as a colliding object.

    Read from the run's own `a:rPr` first, then the paragraph's `a:defRPr`,
    which is where a generator that sets the colour once also sets the alpha.
    """
    for element, path in (
        (getattr(getattr(run, "_r", None), "rPr", None), "./a:solidFill/*/a:alpha"),
        (getattr(para, "_p", None), "./a:pPr/a:defRPr/a:solidFill/*/a:alpha"),
    ):
        if element is None:
            continue
        try:
            nodes = element.xpath(path)
        except _PPTX_PARSE_ERRORS:
            continue
        if nodes:
            raw = nodes[-1].get("val")
            if raw is not None:
                try:
                    return round(float(raw) / 100000.0, 4)
                except ValueError:
                    return 1.0
    return 1.0


def _run_color(run, theme: dict[str, Any] | None = None,
               para_default: str | None = None) -> str | None:
    try:
        color = run.font.color
        rgb = getattr(color, "rgb", None) if color is not None else None
        if rgb is not None:
            return f"#{rgb}"
        theme_color = getattr(color, "theme_color", None)
        if theme_color is not None:
            key = str(theme_color).lower().replace("_", "")
            aliases = {
                "dark1": "dk1", "light1": "lt1", "dark2": "dk2", "light2": "lt2",
                "accent1": "accent1", "accent2": "accent2", "accent3": "accent3",
                "accent4": "accent4", "accent5": "accent5", "accent6": "accent6",
                "hyperlink": "hlink", "followedhyperlink": "folHlink",
            }
            for marker, theme_key in aliases.items():
                if marker in key:
                    return _resolve_scheme(theme_key, theme)
        # python-pptx does not expose schemeClr on every inherited run.  Read
        # the direct XML fallback (tx1/bg1 are aliases for dk1/lt1) so a themed
        # deck is measured instead of silently marked NA.
        rpr = getattr(getattr(run, "_r", None), "rPr", None)
        if rpr is not None:
            nodes = rpr.xpath("./a:solidFill/a:schemeClr")
            if nodes:
                scheme = str(nodes[-1].get("val") or "").lower()
                return _resolve_scheme(scheme, theme)
        # A run without its own colour inherits the paragraph's a:defRPr, which
        # is where generators commonly declare a single colour for the whole
        # line. This must win over the theme tx1 fallback.
        if para_default:
            return para_default
        # A completely inherited colour follows the master clrMap's tx1 entry.
        # Unlike a hard-coded dk1 fallback this preserves dark-master themes
        # whose text role maps tx1 to lt1.
        return _resolve_scheme("tx1", theme)
    except _PPTX_PARSE_ERRORS:
        return None


def _inherited_font_pt(shape, para) -> float:
    """Resolve an effective font size, falling back through the usual chain.

    python-pptx returns None whenever the size is inherited from the layout or
    master. Treating None as "unknown" would make min_font_size unusable, so we
    fall back to a placeholder-type-aware default and record that we guessed.
    """
    for run in para.runs:
        if run.font.size is not None:
            return float(run.font.size.pt)
    if para.font.size is not None:
        return float(para.font.size.pt)
    ph_type = None
    try:
        if shape.is_placeholder:
            ph_type = str(shape.placeholder_format.type)
    except _PPTX_PARSE_ERRORS:
        pass
    if ph_type and ("TITLE" in ph_type or "CENTER_TITLE" in ph_type):
        return 44.0
    if ph_type and "SUBTITLE" in ph_type:
        return 32.0
    return tm.DEFAULT_FONT_PT


def _paragraphs(shape, theme: dict[str, Any] | None = None) -> list[dict]:
    out = []
    tf = shape.text_frame
    for para in tf.paragraphs:
        text = "".join(r.text for r in para.runs) or ""
        paragraph_font = para.font.name
        para_default_color = _paragraph_default_color(para, theme)
        font_pt = _inherited_font_pt(shape, para)
        bold = any(bool(r.font.bold) for r in para.runs)
        explicit = any(r.font.size is not None for r in para.runs) or para.font.size is not None
        spacing = tm.DEFAULT_LINE_SPACING
        try:
            if para.line_spacing is not None:
                # python-pptx Length/Emu inherits from int. Test it first:
                # otherwise a 26.7pt absolute line spacing becomes its raw EMU
                # value (338709) times the font size, yielding a fictitious
                # multi-mile text box.
                raw_spacing = para.line_spacing
                spacing = (
                    float(raw_spacing.pt) / max(font_pt, 1.0)
                    if isinstance(raw_spacing, Length)
                    else float(raw_spacing)
                )
                # Values outside this range are malformed XML or an extraction
                # error, not meaningful typography. Keep estimated geometry
                # bounded rather than manufacturing off-canvas violations.
                spacing = min(max(spacing, 0.5), 5.0)
        except _PPTX_PARSE_ERRORS:
            pass
        out.append({
            "text": text,
            "level": int(para.level or 0),
            "alignment": str(para.alignment) if para.alignment is not None else None,
            "font_pt": font_pt,
            "font_pt_explicit": explicit,
            "bold": bold,
            "line_spacing": spacing,
            "space_before_pt": _pt(para.space_before) or 0.0,
            "space_after_pt": _pt(para.space_after) or 0.0,
            "runs": [{
                "text": r.text,
                # A generator may declare the typeface once on a:pPr and leave
                # every a:rPr unset. python-pptx then returns None at run level
                # even though the paragraph has an explicit effective font.
                "font": r.font.name or paragraph_font,
                "size_pt": float(r.font.size.pt) if r.font.size is not None else None,
                "bold": bool(r.font.bold) if r.font.bold is not None else None,
                "color": _run_color(r, theme, para_default_color),
                "opacity": _run_opacity(r, para),
                "hyperlink": _hyperlink_address(r),
            } for r in para.runs],
        })
    return out


def _hyperlink_address(holder) -> str | None:
    """Best-effort external hyperlink target for a run or shape action."""
    try:
        hyperlink = getattr(holder, "hyperlink", None)
        address = getattr(hyperlink, "address", None)
        if address:
            return str(address)
    except _PPTX_PARSE_ERRORS:
        pass
    try:
        action = getattr(holder, "click_action", None)
        hyperlink = getattr(action, "hyperlink", None)
        address = getattr(hyperlink, "address", None)
        return str(address) if address else None
    except _PPTX_PARSE_ERRORS:
        return None


def _text_metrics(shape, paragraphs: list[dict], bbox: list[float]) -> dict:
    """Precompute estimated extent and overflow, in inches."""
    tf = shape.text_frame
    ml = _in(tf.margin_left)
    mr = _in(tf.margin_right)
    mt = _in(tf.margin_top)
    mb = _in(tf.margin_bottom)
    # Zero is an explicit and common choice for tightly authored labels. Using
    # ``value or default`` here replaced it with PowerPoint's conventional
    # padding and manufactured vertical/horizontal overflow across the deck.
    ml = 0.1 if ml is None else ml
    mr = 0.1 if mr is None else mr
    mt = 0.05 if mt is None else mt
    mb = 0.05 if mb is None else mb

    avail_w_in = max(bbox[2] - ml - mr, 0.01)
    avail_h_in = max(bbox[3] - mt - mb, 0.01)
    wrap = tf.word_wrap is not False

    if wrap:
        est = tm.estimate_text_block(paragraphs, avail_w_in * 72.0)
    else:
        # No wrapping: every paragraph is one line, width can exceed the box.
        total_h = 0.0
        max_w = 0.0
        for p in paragraphs:
            fp = p.get("font_pt") or tm.DEFAULT_FONT_PT
            total_h += fp * (p.get("line_spacing") or tm.DEFAULT_LINE_SPACING)
            max_w = max(max_w, tm.text_width_pt(p.get("text") or "", fp, bool(p.get("bold"))))
        est = {"lines": len(paragraphs), "height_pt": total_h, "max_line_width_pt": max_w}

    grows = False
    try:
        grows = tf.auto_size == MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
    except _PPTX_PARSE_ERRORS:
        pass

    est_h_in = est["height_pt"] / 72.0
    est_w_in = est["max_line_width_pt"] / 72.0
    overflow_v = 0.0 if grows else max(0.0, est_h_in - avail_h_in)
    overflow_h = 0.0 if wrap else max(0.0, est_w_in - avail_w_in)

    # A frame with spAutoFit does not overflow - it grows. That is not free: the
    # grown box can run off the slide instead, so the effective extent is
    # published here and `within_canvas` checks against it.
    effective_h = bbox[3]
    effective_w = bbox[2]
    if grows and est_h_in + mt + mb > bbox[3]:
        effective_h = est_h_in + mt + mb
    if not wrap and est_w_in + ml + mr > bbox[2]:
        effective_w = est_w_in + ml + mr

    return {
        "est_lines": est["lines"],
        "est_height_in": round(est_h_in, 4),
        "est_width_in": round(est_w_in, 4),
        "avail_width_in": round(avail_w_in, 4),
        "avail_height_in": round(avail_h_in, 4),
        "effective_width_in": round(effective_w, 4),
        "effective_height_in": round(effective_h, 4),
        "word_wrap": wrap,
        "autofit_grows": grows,
        "overflow_in": round(max(overflow_v, overflow_h), 4),
        "overflow_vertical_in": round(overflow_v, 4),
        "overflow_horizontal_in": round(overflow_h, 4),
        "estimated": True,
    }


# --------------------------------------------------------------------------- #
# chart / table / picture
# --------------------------------------------------------------------------- #

def _extract_chart(shape) -> dict:
    info: dict[str, Any] = {"chart_type": None, "categories": [], "series": [],
                            "has_legend": None, "has_data_labels": None}
    try:
        chart = shape.chart
        info["chart_type"] = str(chart.chart_type)
        info["has_legend"] = bool(chart.has_legend)
        try:
            plot = chart.plots[0]
            info["categories"] = [str(c) for c in plot.categories]
            info["has_data_labels"] = bool(plot.has_data_labels)
        except _PPTX_PARSE_ERRORS:
            pass
        for s in chart.series:
            values = []
            for v in s.values:
                values.append(None if v is None else float(v))
            info["series"].append({"name": getattr(s, "name", None), "values": values})
    except _PPTX_PARSE_ERRORS as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


def _extract_table(shape) -> dict:
    """Cell text plus the declared row heights.

    The row heights are kept because a table's stored `cy` is a lower bound
    rather than its height: rows grow to fit wrapped cell text and nothing
    writes the grown size back. Keeping the declared per-row heights lets
    `textlayer` report the gap between what the file claims and what the
    renderer produced instead of only the total, and gives that measurement a
    scale for "how far apart may two lines be and still be the same table".
    """
    info: dict[str, Any] = {"n_rows": 0, "n_cols": 0, "cells": [],
                            "row_heights_in": []}
    try:
        table = shape.table
        rows = list(table.rows)
        info["n_rows"] = len(rows)
        info["n_cols"] = len(list(table.columns))
        for r in rows:
            info["cells"].append([{"text": c.text} for c in r.cells])
            info["row_heights_in"].append(_in(r.height) or 0.0)
    except _PPTX_PARSE_ERRORS as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


#: Longest edge the sharpness probe decodes to. Every image is normalised to the
#: same working size so the numbers are comparable across a deck; the absolute
#: value is therefore only meaningful relative to this constant.
SHARPNESS_EDGE_PX = 256

#: Formats whose pixels carry no resolution: an EMF/WMF/SVG scales losslessly, so
#: an "effective DPI" computed from its nominal size means nothing.
VECTOR_IMAGE_FORMATS = frozenset({"emf", "wmf", "svg", "eps"})


def _laplacian_variance(blob: bytes) -> float | None:
    """Variance of a 3x3 Laplacian over the image, normalised to one working size.

    Recorded, not scored. A blurred photograph and a deliberately smooth gradient
    plate both land near zero here, and separating them needs a labelled set that
    does not exist yet. Storing it now is what makes calibrating
    it later possible at all.

    The kernel runs on an 8-bit plane with `offset=128`, so responses beyond
    +/-127 clip. That compresses the *sharp* end only, which means the number can
    understate a crisp image but can never manufacture a blurry one.
    """
    try:
        from PIL import Image, ImageFilter, ImageStat
    except _PPTX_PARSE_ERRORS:
        return None
    try:
        import io

        with Image.open(io.BytesIO(blob)) as im:
            # JPEG-only fast path: decodes straight to a reduced size.
            im.draft("L", (SHARPNESS_EDGE_PX, SHARPNESS_EDGE_PX))
            gray = im.convert("L")
        gray.thumbnail((SHARPNESS_EDGE_PX, SHARPNESS_EDGE_PX))
        if gray.width < 3 or gray.height < 3:
            return None
        lap = gray.filter(ImageFilter.Kernel(
            (3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128))
        # PIL leaves the outer ring untouched by the kernel, so those pixels
        # still hold source brightness while the interior holds the response.
        # Left in, a flat pale plate measures ~160 purely from that step, which
        # is a reading of how light the image is, not how sharp.
        lap = lap.crop((1, 1, lap.width - 1, lap.height - 1))
        return round(float(ImageStat.Stat(lap).var[0]), 3)
    except _PPTX_PARSE_ERRORS:
        return None


#: Cells per side of the recorded opacity grid for images with an alpha channel.
ALPHA_GRID = 16
#: Pixel alpha (0-255) at or above which a pixel is treated as hiding glyphs.
OPAQUE_ALPHA = 230


def _alpha_profile(blob: bytes, crops: dict[str, float]) -> dict | None:
    """Coarse opacity map of the displayed part of a transparent image.

    A picture's bbox is not its painted area: PNG overlays, textures and
    cut-out skylines are mostly transparent. Occlusion checks need to know
    which part of the frame actually hides what is beneath. Returns None for
    images without transparency (the whole frame is opaque).
    """
    try:
        import io

        from PIL import Image
    except _PPTX_PARSE_ERRORS:
        return None
    try:
        with Image.open(io.BytesIO(blob)) as im:
            has_alpha = ("A" in im.getbands()
                         or (im.mode == "P" and "transparency" in im.info)
                         or "transparency" in im.info)
            if not has_alpha:
                return None
            alpha = im.convert("RGBA").getchannel("A")
        w, h = alpha.size
        left = int(round(max(0.0, crops.get("left", 0.0)) * w))
        right = int(round(max(0.0, crops.get("right", 0.0)) * w))
        top = int(round(max(0.0, crops.get("top", 0.0)) * h))
        bottom = int(round(max(0.0, crops.get("bottom", 0.0)) * h))
        if w - left - right >= 1 and h - top - bottom >= 1:
            alpha = alpha.crop((left, top, w - right, h - bottom))
        # Preserve the true maximum before downsampling: a small opaque logo
        # must not disappear into a low-opacity average and become decoration.
        alpha_max = alpha.getextrema()[1] / 255.0
        alpha.thumbnail((256, 256))
        mask = alpha.point(lambda v: 255 if v >= OPAQUE_ALPHA else 0)
        grid = mask.resize((ALPHA_GRID, ALPHA_GRID), Image.BOX)
        cells = [round(grid.getpixel((x, y)) / 255.0, 3)
                 for y in range(ALPHA_GRID) for x in range(ALPHA_GRID)]
        hist = alpha.histogram()
        total = sum(hist) or 1
        return {
            "grid_size": ALPHA_GRID,
            "max": round(alpha_max, 6),
            "opaque_grid": cells,
            "opaque_share": round(sum(hist[OPAQUE_ALPHA:]) / total, 4),
            "mean": round(sum(i * c for i, c in enumerate(hist))
                          / total / 255.0, 4),
        }
    except _PPTX_PARSE_ERRORS:
        return None


def _extract_picture(shape) -> dict:
    info: dict[str, Any] = {}
    try:
        image = shape.image
        blob = image.blob
        info["sha256"] = hashlib.sha256(blob).hexdigest()
        info["bytes"] = len(blob)
        info["format"] = (image.ext or "").lower()
        info["px"] = list(image.size)
        # Crop fractions are what make the *displayed* aspect ratio differ from
        # the source's legitimately. Reading them is the difference between
        # "cropped to a square" and "squashed into a square".
        for side in ("left", "right", "top", "bottom"):
            try:
                info[f"crop_{side}"] = float(getattr(shape, f"crop_{side}") or 0.0)
            except _PPTX_PARSE_ERRORS:
                info[f"crop_{side}"] = 0.0
        info["sharpness"] = _laplacian_variance(blob)
        alpha = _alpha_profile(blob, {side: info[f"crop_{side}"] for side in
                                      ("left", "right", "top", "bottom")})
        if alpha is not None:
            info["alpha"] = alpha
    except _PPTX_PARSE_ERRORS as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


# --------------------------------------------------------------------------- #
# shape walking (with group flattening)
# --------------------------------------------------------------------------- #

def _shape_type_name(shape) -> str:
    """The library's name for this shape, or "" when it refuses to give one.

    python-pptx raises NotImplementedError rather than naming a shape type it
    does not recognise, and `getattr(shape, "shape_type", "")` does not cover
    that: the default only applies to AttributeError. One unrecognised shape on
    one slide used to abort extraction for the entire deck, which reads
    downstream as a deck that cannot be opened at all.
    The name is descriptive metadata; `_kind_of` classifies the shape without it.
    """
    try:
        return str(shape.shape_type or "")
    except _PPTX_PARSE_ERRORS:
        return ""


def _kind_of(shape) -> str:
    try:
        st = shape.shape_type
    except _PPTX_PARSE_ERRORS:
        st = None
    if getattr(shape, "has_chart", False):
        return "chart"
    if getattr(shape, "has_table", False):
        return "table"
    if st == MSO_SHAPE_TYPE.PICTURE:
        return "picture"
    if st == MSO_SHAPE_TYPE.LINKED_PICTURE:
        return "picture"
    if st == MSO_SHAPE_TYPE.GROUP:
        return "group"
    if st == MSO_SHAPE_TYPE.LINE:
        return "connector"
    if st == MSO_SHAPE_TYPE.TEXT_BOX:
        return "textbox"
    if getattr(shape, "has_text_frame", False) and (shape.text_frame.text or "").strip():
        return "textbox"
    if getattr(shape, "is_placeholder", False):
        return "placeholder"
    return "shape"


def _role_of(shape, kind: str) -> str:
    try:
        if shape.is_placeholder:
            t = str(shape.placeholder_format.type)
            if "TITLE" in t:
                return "title"
            if "SUBTITLE" in t:
                return "subtitle"
            if "BODY" in t or "OBJECT" in t:
                return "body"
            return t.lower()
    except _PPTX_PARSE_ERRORS:
        pass
    return kind


class _Transform:
    """Maps child coordinates inside a group to slide coordinates."""

    __slots__ = ("ox", "oy", "sx", "sy", "cx0", "cy0")

    def __init__(self, ox=0.0, oy=0.0, sx=1.0, sy=1.0, cx0=0.0, cy0=0.0):
        self.ox, self.oy, self.sx, self.sy, self.cx0, self.cy0 = ox, oy, sx, sy, cx0, cy0

    def apply(self, x, y, w, h):
        return (
            self.ox + (x - self.cx0) * self.sx,
            self.oy + (y - self.cy0) * self.sy,
            w * self.sx,
            h * self.sy,
        )

    def compose(self, group) -> "_Transform":
        gx, gy = _in(group.left) or 0.0, _in(group.top) or 0.0
        gw, gh = _in(group.width) or 0.0, _in(group.height) or 0.0
        # python-pptx exposes no child offset/extent on GroupShape, so read
        # a:chOff/a:chExt from the group's xfrm. Falling back to (0, 0) would
        # shift every child of a group whose chOff equals its off - the
        # common authoring form - by the group offset a second time.
        cx0 = cy0 = 0.0
        cw, ch = gw, gh
        try:
            xfrm = group._element.grpSpPr.find(qn("a:xfrm"))
            off = xfrm.find(qn("a:chOff")) if xfrm is not None else None
            ext = xfrm.find(qn("a:chExt")) if xfrm is not None else None
            if off is not None and ext is not None:
                cx0 = _in(int(off.get("x"))) or 0.0
                cy0 = _in(int(off.get("y"))) or 0.0
                cw = _in(int(ext.get("cx"))) or 0.0
                ch = _in(int(ext.get("cy"))) or 0.0
        except (AttributeError, TypeError, ValueError):
            cx0 = cy0 = 0.0
            cw, ch = gw, gh
        sx = (gw / cw) if cw else 1.0
        sy = (gh / ch) if ch else 1.0
        gx, gy, _, _ = self.apply(gx, gy, gw, gh)
        return _Transform(gx, gy, self.sx * sx, self.sy * sy, cx0, cy0)


def _walk(shapes, transform: _Transform, group_id: str | None,
          z_start: int) -> Iterator[tuple[Any, _Transform, str | None, int]]:
    z = z_start
    for shape in shapes:
        if _kind_of(shape) == "group":
            child_tf = transform.compose(shape)
            gid = f"g{z}"
            yield shape, transform, group_id, z  # keep the group itself, marked
            z += 1
            for item in _walk(shape.shapes, child_tf, gid, z):
                z = item[3] + 1
                yield item
        else:
            yield shape, transform, group_id, z
            z += 1


def _shape_geometry(shape) -> str | None:
    try:
        sp_pr = shape._element.spPr
        if getattr(sp_pr, "custGeom", None) is not None:
            return "custom"
        if getattr(sp_pr, "prstGeom", None) is not None:
            return f"preset:{sp_pr.prstGeom.get('prst') or ''}"
    except _PPTX_PARSE_ERRORS:
        return None
    return None


def _placeholder_meta(shape) -> tuple[bool, str | None]:
    try:
        is_ph = bool(shape.is_placeholder)
        ph_type = str(shape.placeholder_format.type) if is_ph else None
        return is_ph, ph_type
    except _PPTX_PARSE_ERRORS:
        return False, None


def _populate_shape_text(
    shape, st: dict[str, Any], theme: dict[str, Any] | None
) -> None:
    has_tf = bool(getattr(shape, "has_text_frame", False))
    st["text"] = (shape.text_frame.text if has_tf else "") or ""
    if has_tf:
        paragraphs = _paragraphs(shape, theme)
        st["paragraphs"] = paragraphs
        st["text_metrics"] = _text_metrics(shape, paragraphs, st["bbox"])
        st["fonts"] = sorted({
            r["font"] for p in paragraphs for r in p["runs"] if r["font"]
        })
        st["font_sizes_pt"] = sorted({
            p["font_pt"] for p in paragraphs if (p["text"] or "").strip()
        })
        st["hyperlinks"] = sorted({
            r["hyperlink"]
            for p in paragraphs
            for r in p["runs"]
            if r.get("hyperlink")
        })
    else:
        st["paragraphs"] = []
        st["fonts"] = []
        st["font_sizes_pt"] = []
        st["hyperlinks"] = []
    shape_link = _hyperlink_address(shape)
    if shape_link and shape_link not in st["hyperlinks"]:
        st["hyperlinks"].append(shape_link)


def _populate_shape_payload(shape, kind: str, st: dict[str, Any]) -> None:
    if kind == "chart":
        st["chart"] = _extract_chart(shape)
    elif kind == "table":
        st["table"] = _extract_table(shape)
    elif kind == "picture":
        st["image"] = _extract_picture(shape)


def _shape_state(shape, transform: _Transform, group_id: str | None,
                 z: int, sid: str, theme: dict[str, Any] | None = None) -> dict:
    kind = _kind_of(shape)
    x = _in(shape.left) or 0.0
    y = _in(shape.top) or 0.0
    w = _in(shape.width) or 0.0
    h = _in(shape.height) or 0.0
    x, y, w, h = transform.apply(x, y, w, h)
    is_ph, ph_type = _placeholder_meta(shape)

    st: dict[str, Any] = {
        "id": sid,
        "type": kind,
        "role": _role_of(shape, kind),
        "bbox": [round(x, 4), round(y, 4), round(w, 4), round(h, 4)],
        "z": z,
        "group_id": group_id,
        "rotation": float(getattr(shape, "rotation", 0.0) or 0.0),
        "name": getattr(shape, "name", None),
        "shape_type": _shape_type_name(shape),
        "geometry": _shape_geometry(shape),
        "is_placeholder": is_ph,
        "placeholder_type": ph_type,
        "fill": _fill_info(shape),
        "line": _line_info(shape, theme),
    }
    _populate_shape_text(shape, st, theme)
    _populate_shape_payload(shape, kind, st)
    return st


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #

def extract_state(pptx_path: str) -> dict:
    """Parse a .pptx into the state dict. Raises on unopenable files (L0's job)."""
    prs = Presentation(pptx_path)
    theme = _extract_theme(prs)
    sw = _in(prs.slide_width) or 13.333
    sh = _in(prs.slide_height) or 7.5
    slide_area = sw * sh

    slides = []
    for idx, slide in enumerate(prs.slides):
        shapes = []
        counter = 0
        for shape, tf, gid, z in _walk(slide.shapes, _Transform(), None, 0):
            counter += 1
            sid = f"s{idx}_{counter}"
            shapes.append(_shape_state(shape, tf, gid, z, sid, theme))

        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text or ""
        except _PPTX_PARSE_ERRORS:
            pass

        layout = None
        try:
            layout = slide.slide_layout.name
        except _PPTX_PARSE_ERRORS:
            pass

        slides.append({
            "slide_index": idx,
            "layout": layout,
            "background_hex": _slide_background_hex(slide, prs),
            "shapes": shapes,
            "notes": notes,
            "render": None,
        })

    state = {
        "schema_version": "1.0",
        "deck": {
            "slide_count": len(slides),
            "slide_width_in": round(sw, 4),
            "slide_height_in": round(sh, 4),
            "slide_size_in": [round(sw, 4), round(sh, 4)],
            "slide_area_in2": round(slide_area, 4),
            "theme": theme,
        },
        "slides": slides,
        "extract_meta": {
            "extract_version": EXTRACT_VERSION,
            "source_file": os.path.basename(pptx_path),
            # Absolute, because the renderer runs later and possibly from a
            # different working directory.
            "source_path": os.path.abspath(pptx_path),
            "source_sha256": file_sha256(pptx_path),
            "renderer": None,
            "fonts_missing": [],
            "unrendered_shape_kinds": [],
        },
    }
    _annotate_deck_aggregates(state)
    return state


def _annotate_deck_aggregates(state: dict) -> None:
    """Deck-level rollups that many checkers want, computed once."""
    fonts: set[str] = set()
    sizes: list[float] = []
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            fonts.update(sp.get("fonts") or [])
            sizes.extend(sp.get("font_sizes_pt") or [])
    # Explicitly declared typefaces only. Text that inherits from the theme is
    # not represented here, so this is not the count L1-S scores.
    state["deck"]["fonts_used"] = sorted(fonts)
    state["deck"]["font_family_count_xml"] = len(fonts)
    state["deck"]["font_sizes_pt"] = sorted(set(sizes))


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_shapes(state: dict, kinds: tuple[str, ...] | None = None) -> Iterator[tuple[dict, dict]]:
    """Yield (slide, shape) pairs, optionally filtered by shape type."""
    for slide in state["slides"]:
        for shape in slide["shapes"]:
            if kinds is None or shape["type"] in kinds:
                yield slide, shape


def all_text(state: dict) -> str:
    parts = []
    for _, shape in iter_shapes(state):
        if shape.get("text"):
            parts.append(shape["text"])
        if shape["type"] == "table":
            for row in shape.get("table", {}).get("cells", []):
                parts.extend(c.get("text", "") for c in row)
    return "\n".join(parts)
