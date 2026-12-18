"""v10.8.7 L2b claim pool: table rows and labelled short figures.

Since L2a is report-only (v10.8.6), L2b is the only measure of figure errors, yet the engine's
``split_claims`` reads paragraphs only: table cells never become claims, and a figure standing in
its own text box ("240") is dropped as ``too_short``. On the 14 injected figure errors 3 of the 5
misses stopped there.

Extra claims are appended after the engine's own list, so every earlier L2b batch is byte-identical
and replays; only the tail batch(es) are new requests.

  table_row        one claim per data row that contains a digit: "header: cell; header: cell".
  labelled_figure  a skipped unit (too_short / no_words) holding a digit, joined with the nearest
                   text on the same slide (the label under/over a KPI number).
"""
from __future__ import annotations

import re

POLICY = 'rc1-l2b-numeric-pool-1'
_DIGIT = re.compile(r'\d')
_FIGURE_REASONS = {'too_short', 'no_words'}
MAX_LABEL_CHARS = 120
#: A label further than this (inches, bbox edge to edge) is not the figure's label.
MAX_LABEL_GAP = 0.8


def _clean(text) -> str:
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def _table_rows(shape, max_chars):
    cells = ((shape.get('table') or {}).get('cells')) or []
    if len(cells) < 2:
        return []
    header = [_clean(c.get('text')) for c in cells[0]]
    out = []
    for r, row in enumerate(cells[1:], start=1):
        vals = [_clean(c.get('text')) for c in row]
        if not any(_DIGIT.search(v) for v in vals):
            continue
        parts = [f'{h}: {v}' if h and h != v else v for h, v in zip(header, vals) if v]
        if len(parts) < 2:
            continue
        text = '；'.join(parts)
        if len(text) > max_chars:  # keep the row; trim the longest free-text cells first
            text = text[:max_chars - 1] + '…'
        out.append((r, text))
    return out


def _gap(a, b):
    if not a or not b:
        return None
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = max(0.0, max(ax, bx) - min(ax + aw, bx + bw))
    dy = max(0.0, max(ay, by) - min(ay + ah, by + bh))
    return (dx * dx + dy * dy) ** 0.5


_STEP = re.compile(r'(?:[A-Za-z]{1,3}\s?|第|No\.?\s?|#)?0?\d[.)、:：]?|(?:Step|Lesson|Lab|Part)\s?\d{1,2}', re.I)


def _is_quantity(figure: str) -> bool:
    """A KPI-style figure, not a list index / step badge ("1", "02", "L3", "Step 2")."""
    if re.fullmatch(r'(?:图位|图号|图片|插图|照片|photo|image|figure|fig\.?|slide|page)\s*[#号]?\s*\d{1,3}',
                    figure, re.I):
        return False
    if _STEP.fullmatch(figure):
        return False
    if re.fullmatch(r'\d{1,2}|\d{1,3}\s*/\s*\d{1,3}', figure):  # page / step / item numbers, "02 / 19"
        return False
    digits = len(_DIGIT.findall(figure))
    return digits >= 2 or bool(re.search(r'[%％‰.,¥$€£×xX]|万|亿|千|百', figure))


def _label_for(shape, slide, figure):
    best = None
    for other in slide.get('shapes', []):
        if other is shape or other.get('type') == 'table':
            continue
        text = _clean(other.get('text'))
        if not text or text == figure or not re.search(r'[^\W\d_]', text):
            continue
        gap = _gap(shape.get('bbox'), other.get('bbox'))
        if gap is None or gap > MAX_LABEL_GAP:
            continue
        if best is None or gap < best[0]:
            best = (gap, text)
    return best and best[1][:MAX_LABEL_CHARS]


def extend(semantic, original):
    """Wrap ``semantic.split_claims``: engine claims first, then the extra ones."""

    def split_claims(state):
        claims, skipped = original(state)
        seen = {c.text.lower() for c in claims}
        extra, used = [], set()
        by_shape = {}
        for slide in state.get('slides', []):
            for shape in slide.get('shapes', []):
                by_shape[(slide.get('slide_index'), shape.get('id'))] = (slide, shape)
                if shape.get('type') != 'table':
                    continue
                for r, text in _table_rows(shape, semantic.MAX_CLAIM_CHARS):
                    if text.lower() in seen:
                        continue
                    seen.add(text.lower())
                    extra.append(semantic.Claim(text=text, locator={
                        'slide': slide.get('slide_index'), 'shape_id': shape.get('id'), 'role': 'table',
                        'row': r, 'claim_source': 'table_row'}))
        for i, s in enumerate(skipped):
            if s.get('reason') not in _FIGURE_REASONS or not _DIGIT.search(s.get('text') or ''):
                continue
            loc = s.get('locator') or {}
            hit = by_shape.get((loc.get('slide'), loc.get('shape_id')))
            if not hit:
                continue
            slide, shape = hit
            figure = _clean(s['text'])
            if not _is_quantity(figure):
                continue
            label = _label_for(shape, slide, figure)
            if not label:
                continue
            text = f'{figure}（{label}）'
            if text.lower() in seen or len(text) > semantic.MAX_CLAIM_CHARS:
                continue
            seen.add(text.lower())
            used.add(i)
            extra.append(semantic.Claim(text=text, locator={**loc, 'claim_source': 'labelled_figure'}))
        rest = [s for i, s in enumerate(skipped) if i not in used]
        return claims + extra, rest

    split_claims.claim_pool_policy = POLICY
    return split_claims
