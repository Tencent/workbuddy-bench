"""Detect a text line whose erased suffix/prefix ends flush with a photo edge."""
from core.bbox import bbox_of, intersection_area
from .occlusion import opaque_intersection_area, soft_picture_decoration


def _eligible_pictures(slide):
    out = []
    for shape in slide.get('shapes') or []:
        if shape.get('type') != 'picture' or shape.get('group_id'):
            continue
        if abs(float(shape.get('rotation') or 0)) <= .001 and not soft_picture_decoration(shape):
            out.append(shape)
    return out


def _line_ink_parts(tm, lh, ly):
    return [
        p for p in tm.get('measured_ink_parts_in') or []
        if len(p) == 4 and .25 * lh <= p[3] <= 1.1 * lh
        and p[2] >= .2 and ly <= p[1] + p[3] / 2 <= ly + lh
    ]


def _is_line_clipped_by_pic(line_box, parts, pic, pixel):
    lx, ly, lw, lh = line_box
    x, y, w, h = bbox_of(pic)
    inter = intersection_area(line_box, pic)
    if inter <= 0 or opaque_intersection_area(line_box, pic) < .95 * inter:
        return None
    if max(0, min(ly + lh, y + h) - max(ly, y)) < .5 * lh:
        return None
    pad = max(2 / 72, .05 * lw)
    right = lx + .2 < x < lx + lw - pad
    left = lx + pad < x + w < lx + lw - .2
    for part in parts:
        if right and abs(part[0] + part[2] - x) <= 1.5 * pixel and part[0] < x - .2:
            return inter / (lw * lh)
        if left and abs(part[0] - x - w) <= 1.5 * pixel and part[0] + part[2] > x + w + .2:
            return inter / (lw * lh)
    return None


def _shape_clipped_contacts(text, pictures, pixel):
    tm = text.get('text_metrics') or {}
    text_z = int(text.get('z') or 0)
    contacts, ids, shares = [], [], []
    for line in tm.get('measured_lines') or []:
        box = line.get('bbox_in')
        if not box or len(box) != 4:
            continue
        _lx, ly, lw, lh = box
        if lw < .4 or lh <= 0:
            continue
        # Combined multi-line ink boxes do not establish a clipped line.
        parts = _line_ink_parts(tm, lh, ly)
        for pic in pictures:
            if int(pic.get('z') or 0) <= text_z:
                continue
            share = _is_line_clipped_by_pic(box, parts, pic, pixel)
            if share is not None:
                contacts.append(line)
                ids.append(pic['id'])
                shares.append(share)
                break
    return contacts, ids, shares


def picture_clipped_lines(slide, excluded_shapes=()):
    pictures = _eligible_pictures(slide)
    out = []
    for text in slide.get('shapes') or []:
        if not text.get('text') or text.get('id') in excluded_shapes:
            continue
        if text.get('group_id') or abs(float(text.get('rotation') or 0)) > .001:
            continue
        tm = text.get('text_metrics') or {}
        pixel = float(tm.get('measured_ink_pixel_in') or 0)
        if tm.get('horizontal_measurement') != 'raster_ink' or not 0 < pixel <= 1 / 72:
            continue
        contacts, ids, shares = _shape_clipped_contacts(text, pictures, pixel)
        if contacts:
            covers = list(dict.fromkeys(ids))
            out.append({
                'slide': slide['slide_index'],
                'shape': text['id'],
                'text': str(text['text'])[:160],
                'occluder': covers[0],
                'occluders': covers,
                'occluder_type': 'picture',
                'reason_code': 'picture_edge_erased_text',
                'reason': '文字在上层图片边缘被截断，PDF 原文仍延伸至图片内',
                'coverage': round(max(shares), 4),
                'text_bboxes': [line['bbox_in'] for line in contacts],
                'source': 'pdf_line_and_raster_edge',
            })
    return out
