"""Card collisions with repeated hand-drawn bars carrying labels and values."""
import re
from collections import defaultdict

from core.bbox import bbox_of, intersection_area
from .occlusion import opaque_hex

_VALUE_RE = re.compile(r'\d+(?:[.,]\d+)?%?')


def _bar_labels(shapes):
    out = []
    for shape in shapes:
        if not str(shape.get('text') or '').strip() or shape.get('group_id'):
            continue
        if abs(float(shape.get('rotation') or 0)) <= .001:
            out.append(shape)
    return out


def _is_bar_rect(shape, w, h, fill):
    if shape.get('type') != 'shape' or shape.get('text') or shape.get('group_id'):
        return False
    if shape.get('geometry') != 'preset:rect' or fill is None:
        return False
    if abs(float(shape.get('rotation') or 0)) > .001:
        return False
    return .07 <= h <= .2 and w >= max(1, 8 * h)


def _match_bar_labels(bar_box, labels):
    x, y, w, h = bar_box
    mid_y = y + h / 2
    names, values = [], []
    for label in labels:
        lx, ly, lw, lh = bbox_of(label)
        if not ly <= mid_y <= ly + lh:
            continue
        value = str(label.get('text') or '').strip()
        if lx + lw <= x + .02 and 0 <= x - lx - lw <= .4 and len(value) >= 3:
            names.append(label)
        if x + w - .02 <= lx <= x + w + .4 and _VALUE_RE.fullmatch(value):
            values.append(label)
    if len(names) != 1 or len(values) != 1:
        return None
    return names[0], values[0]


def _bar_groups(shapes):
    groups = defaultdict(list)
    labels = _bar_labels(shapes)
    for shape in shapes:
        x, y, w, h = bbox_of(shape)
        fill = opaque_hex(shape.get('fill') or {})
        if not _is_bar_rect(shape, w, h, fill):
            continue
        matched = _match_bar_labels((x, y, w, h), labels)
        if matched is not None:
            key = (round(x, 2), round(w, 2), round(h, 2), fill)
            groups[key].append((shape, matched[0], matched[1]))
    return groups


def _is_regular_bar_group(group):
    if len(group) < 3:
        return False
    group.sort(key=lambda row: bbox_of(row[0])[1])
    ys = [bbox_of(row[0])[1] for row in group]
    height = bbox_of(group[0][0])[3]
    gaps = [b - a for a, b in zip(ys, ys[1:])]
    return min(gaps) >= 1.5 * height and max(gaps) <= 2 * min(gaps)


def _card_group_hits(card, group):
    if card.get('group_id') or abs(float(card.get('rotation') or 0)) > .001:
        return [], []
    if opaque_hex(card.get('fill') or {}) is None:
        return [], []
    card_z = int(card.get('z') or 0)
    _cx, cy, _cw, ch = bbox_of(card)
    hits, shares = [], []
    for bar, name, value in group:
        row_z = max(int(s.get('z') or 0) for s in (bar, name, value))
        if card_z <= row_z:
            continue
        _x, y, w, h = bbox_of(bar)
        share = intersection_area(bar, card) / (w * h)
        depth = max(0, min(y + h, cy + ch) - max(y, cy))
        if .1 <= share <= .8 and depth >= .5 * h:
            hits.append(bar)
            shares.append(share)
    return hits, shares


def bar_chart_contacts(slide, cards):
    groups = _bar_groups(slide.get('shapes') or [])
    out = []
    seen = set()
    for group in groups.values():
        if not _is_regular_bar_group(group):
            continue
        for card in cards:
            hits, shares = _card_group_hits(card, group)
            if len(hits) < 2:
                continue
            ids = [s['id'] for s in hits]
            key = (card['id'], tuple(ids))
            if key in seen:
                continue
            seen.add(key)
            out.append({
                'slide': slide['slide_index'],
                'shapes': ids + [card['id']],
                'types': ['shape'] * (len(ids) + 1),
                'bar_shapes': ids,
                'card': card['id'],
                'overlap_share': round(max(shares), 4),
                'reason_code': 'bar_chart_card_collision',
                'reason': '上层内容卡片压住带类别和数值标注的多行条形图',
                'source': 'repeated_labelled_bars',
            })
    return out
