"""Verify whitespace boxes against pixels and slide geometry in normalized 0–1000 coordinates."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from core.whitespace.dedup import source_defects

WHITESPACE_AREA_VERSION = "ws_area_v3_region_dedup"

BODY_BBOX_NORM = (50, 150, 950, 930)

GRID_W = 240
GRID_H = 135

PIXEL_STD_MAX = 5.0

BACKDROP_PICTURE_SHARE = 0.60
ICON_MAX_SHARE = 0.03


@dataclass
class DefectCheck:
    bbox: list[int]
    confidence: float | None
    box_share_of_body: float
    verified_empty: float
    kept: bool
    effective_bboxes: list = field(default_factory=list)
    excluded_share: float = 0.0
    filter_reason: str | None = None
    identity: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            **self.identity,
            "bbox": self.bbox,
            "confidence": self.confidence,
            "box_share_of_body": round(self.box_share_of_body, 4),
            "verified_empty": round(self.verified_empty, 4),
            "kept": self.kept,
            "effective_bboxes": self.effective_bboxes,
            "excluded_share": round(self.excluded_share, 4),
            "filter_reason": self.filter_reason,
        }


@dataclass
class PageArea:
    empty_share: float
    raw_share: float
    basis: str
    defects: list[DefectCheck] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "empty_share": round(self.empty_share, 4),
            "raw_share": round(self.raw_share, 4),
            "basis": self.basis,
            "defects": [d.to_dict() for d in self.defects],
        }


def _cell_slice(box, grid_w: int = GRID_W, grid_h: int = GRID_H):
    x1, y1, x2, y2 = (float(v) for v in box)
    c1 = max(0, min(grid_w, int(np.floor(x1 / 1000.0 * grid_w))))
    c2 = max(0, min(grid_w, int(np.ceil(x2 / 1000.0 * grid_w))))
    r1 = max(0, min(grid_h, int(np.floor(y1 / 1000.0 * grid_h))))
    r2 = max(0, min(grid_h, int(np.ceil(y2 / 1000.0 * grid_h))))
    return slice(r1, r2), slice(c1, c2)


def _valid_box(box) -> list[int] | None:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x1, y1, x2, y2 = (int(round(float(v))) for v in box)
    except (TypeError, ValueError):
        return None
    x1, x2 = max(0, min(1000, x1)), max(0, min(1000, x2))
    y1, y2 = max(0, min(1000, y1)), max(0, min(1000, y2))
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


def pixel_empty_mask(png_path: str | None,
                     std_max: float = PIXEL_STD_MAX) -> np.ndarray | None:
    """True where the render shows no ink. None when the PNG cannot be read."""
    if not png_path:
        return None
    try:
        from PIL import Image

        with Image.open(png_path) as image:
            gray = np.asarray(image.convert("L"), dtype=np.float32)
    except (
        ImportError,
        OSError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        RuntimeError,
        ArithmeticError,
    ):
        return None
    height, width = gray.shape
    ch, cw = height // GRID_H, width // GRID_W
    if ch < 1 or cw < 1:
        return None
    cells = gray[:ch * GRID_H, :cw * GRID_W].reshape(GRID_H, ch, GRID_W, cw)
    return cells.std(axis=(1, 3)) < std_max


def _shape_norm_box(box_in, slide_size_in) -> list[int] | None:
    if not isinstance(box_in, (list, tuple)) or len(box_in) != 4:
        return None
    sw, sh = (float(v) for v in slide_size_in)
    if sw <= 0 or sh <= 0:
        return None
    x, y, w, h = (float(v) for v in box_in)
    return _valid_box([x / sw * 1000, y / sh * 1000,
                       (x + w) / sw * 1000, (y + h) / sh * 1000])


def _text_content_bbox(shape: dict, bbox):
    metrics = shape.get("text_metrics") or {}
    for key in ("measured_text_ink_bbox_in", "measured_text_bbox_in"):
        candidate = metrics.get(key)
        if isinstance(candidate, (list, tuple)) and len(candidate) == 4:
            return candidate
    return bbox


def _shape_content_bbox_in(shape: dict, bbox, share: float):
    if (shape.get("text") or "").strip():
        return _text_content_bbox(shape, bbox)
    kind = str(shape.get("type") or "")
    if kind in ("picture", "chart", "table"):
        if kind == "picture" and share > BACKDROP_PICTURE_SHARE:
            return None
        return bbox
    if kind == "shape" and share <= ICON_MAX_SHARE:
        fill = shape.get("fill") or {}
        if fill.get("hex") or fill.get("type"):
            return bbox
    return None


def content_boxes(slide: dict, slide_size_in) -> list[list[int]]:
    """Normalized boxes that are content for certain, from the authored XML."""
    if not slide_size_in or len(slide_size_in) != 2:
        return []
    slide_area = float(slide_size_in[0]) * float(slide_size_in[1])
    boxes: list[list[int]] = []
    for shape in slide.get("shapes") or []:
        bbox = shape.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        share = (max(0.0, float(bbox[2])) * max(0.0, float(bbox[3]))
                 / slide_area) if slide_area > 0 else 0.0
        box_in = _shape_content_bbox_in(shape, bbox, share)
        norm = _shape_norm_box(box_in, slide_size_in) if box_in else None
        if norm:
            boxes.append(norm)
    return boxes


def empty_mask(slide: dict, slide_size_in, *,
               std_max: float = PIXEL_STD_MAX) -> tuple[np.ndarray, str]:
    render = slide.get("render") or {}
    pixel = pixel_empty_mask(render.get("png"), std_max=std_max)
    mask = (pixel.copy() if pixel is not None
            else np.ones((GRID_H, GRID_W), dtype=bool))
    for box in content_boxes(slide, slide_size_in):
        mask[_cell_slice(box)] = False
    return mask, ("pixel+geometry" if pixel is not None else "geometry")


def _mask_rectangles(mask, original):
    """Decompose retained grid cells into rectangles for the exact display region."""
    active, done = {}, []
    for row in range(mask.shape[0] + 1):
        spans = []
        if row < mask.shape[0]:
            edges = np.diff(np.r_[False, mask[row], False].astype(int))
            spans = list(zip(np.where(edges == 1)[0], np.where(edges == -1)[0]))
        for span in list(active):
            if span not in spans:
                done.append((*span, active.pop(span), row))
        for span in spans:
            active.setdefault(span, row)
    return [[max(original[0], round(x1/GRID_W*1000)), max(original[1], round(y1/GRID_H*1000)),
             min(original[2], round(x2/GRID_W*1000)), min(original[3], round(y2/GRID_H*1000))]
            for x1, x2, y1, y2 in done]


def page_area(slide: dict, defects: list[dict], slide_size_in, *,
              min_verified: float, use_model_confidence: bool = False,
              std_max: float = PIXEL_STD_MAX,
              body_bbox=BODY_BBOX_NORM, exempt_regions=()) -> PageArea:
    """Verified empty share of the body for one page's detector boxes.

    A box is kept when at least `min_verified` of it is empty on both pixel and
    geometry evidence; a box that mostly covers content is a detector miss and
    contributes nothing. Kept boxes are unioned before measuring, so
    overlapping boxes are not counted twice.
    """
    mask, basis = empty_mask(slide, slide_size_in, std_max=std_max)
    body = np.zeros_like(mask)
    body[_cell_slice(body_bbox)] = True
    body_cells = max(1, int(body.sum()))
    exempt = np.zeros_like(mask)
    for item in exempt_regions:
        b = _valid_box(item.get('bbox'))
        if b:
            exempt[_cell_slice(b)] = True

    weight = np.zeros(mask.shape, dtype=np.float32)
    raw = np.zeros(mask.shape, dtype=bool)
    checks: list[DefectCheck] = []
    # Canonical display boxes retain their sources: verify each independently
    # before unioning, including confidence weights and task-slot exclusions.
    for defect in source_defects(defects):
        box = _valid_box(defect.get("bbox"))
        if box is None:
            continue
        region = np.zeros_like(mask)
        region[_cell_slice(box)] = True
        original_cells = int(region.sum())
        excluded = int((region & exempt).sum())
        effective_boxes = [box]
        if excluded:
            region &= body & ~exempt
            effective_boxes = _mask_rectangles(region, box)
        cells = int(region.sum())
        verified = float((region & mask).sum()) / cells if cells else 0.0
        kept = bool(cells) and verified >= min_verified
        conf = defect.get("confidence")
        try:
            conf = None if conf is None else max(0.0, min(1.0, float(conf)))
        except (TypeError, ValueError):
            conf = None
        checks.append(DefectCheck(
            bbox=box, confidence=conf,
            identity={k: defect[k] for k in ("type", "reason_code", "container_id") if k in defect},
            box_share_of_body=float((region & body).sum()) / body_cells,
            verified_empty=verified, kept=kept,
            effective_bboxes=effective_boxes,
            excluded_share=excluded/max(1, original_cells),
            filter_reason=('task_required_image_slot' if excluded and not cells
                           else 'partially_excluded_image_slot' if excluded else None)))
        raw |= region
        if kept:
            w = conf if (use_model_confidence and conf is not None) else 1.0
            weight = np.where(region & mask & body,
                              np.maximum(weight, w), weight)
    return PageArea(
        empty_share=float(weight.sum()) / body_cells,
        raw_share=float((raw & body).sum()) / body_cells,
        basis=basis, defects=checks)


def area_penalty(empty_share: float, tolerance: float, full: float) -> float:
    """0 below `tolerance`, 1 at or above `full`, linear in between."""
    if full <= tolerance:
        return 1.0 if empty_share > tolerance else 0.0
    return max(0.0, min(1.0, (empty_share - tolerance) / (full - tolerance)))
