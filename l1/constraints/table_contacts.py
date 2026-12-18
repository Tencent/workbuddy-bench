"""Local opaque covers over literally attributed native-table cell lines."""
from core.bbox import bbox_of, intersection_area
from .occlusion import opaque_hex


def _opaque_rect_covers(slide):
    out = []
    for shape in slide.get('shapes') or []:
        if shape.get('type') not in ('shape', 'textbox') or shape.get('group_id'):
            continue
        if shape.get('geometry') not in ('preset:rect', 'preset:roundRect'):
            continue
        if abs(float(shape.get('rotation') or 0)) <= .1 and opaque_hex(shape.get('fill') or {}) is not None:
            out.append(shape)
    return out


def _eligible_table_info(table, excluded_shapes):
    if table.get('type') != 'table' or table.get('id') in excluded_shapes:
        return None
    if table.get('group_id') or abs(float(table.get('rotation') or 0)) > .1:
        return None
    info = table.get('table') or {}
    if not (info.get('measured') or info.get('cell_lines_source') == 'pdf_exact_cell_text'):
        return None
    return info


def _line_cover_hit(line_box, table_z, table_area, covers):
    x, y, w, h = line_box
    for cover in covers:
        if int(cover.get('z') or 0) <= table_z:
            continue
        cx, cy, cw, ch = bbox_of(cover)
        # A local callout, not a replacement full-table/page panel.
        if cw * ch >= .5 * table_area:
            continue
        iw = max(0, min(x + w, cx + cw) - max(x, cx))
        ih = max(0, min(y + h, cy + ch) - max(y, cy))
        share = intersection_area(line_box, cover) / (w * h)
        if iw >= .5 * w and ih > 2 / 72 and share >= .3:
            return cover['id'], share
    return None


def table_cell_contacts(slide, excluded_shapes=()):
    covers = _opaque_rect_covers(slide)
    out = []
    for table in slide.get('shapes') or []:
        info = _eligible_table_info(table, excluded_shapes)
        if info is None:
            continue
        _tx, _ty, tw, th = bbox_of(table)
        table_area = tw * th
        table_z = int(table.get('z') or 0)
        contacts, occluders, shares = [], [], []
        for line in info.get('measured_cell_lines') or []:
            box = line.get('bbox_in')
            if not box or len(box) != 4 or not str(line.get('text') or '').strip():
                continue
            if box[2] <= 0 or box[3] <= 0:
                continue
            hit = _line_cover_hit(box, table_z, table_area, covers)
            if hit is not None:
                contacts.append(line)
                occluders.append(hit[0])
                shares.append(hit[1])
        if contacts:
            ids = list(dict.fromkeys(occluders))
            out.append({
                'slide': slide['slide_index'],
                'shape': table['id'],
                'text': ' | '.join(line['text'] for line in contacts)[:160],
                'occluder': ids[0],
                'occluders': ids,
                'occluder_type': 'shape',
                'reason_code': 'table_cell_local_cover',
                'reason': '上层不透明色块遮挡表格单元格文字',
                'coverage': round(max(shares), 4),
                'text_bboxes': [line['bbox_in'] for line in contacts],
                'covered_cell_lines': contacts,
                'source': 'pdf_exact_cell_text',
            })
    return out
