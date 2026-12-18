"""Conservative PDF evidence gate for inline unordered-marker alignment.

Only fully matched, horizontal, ungrouped text frames and same-family/same-size
bullet/body spans are supported. Font baselines validate normal inline typesetting;
this is not an ink-centroid test for arbitrary icons or mixed-font symbols.
"""
import copy
import re
from .deduction import compute_dimension_score

CODE = 'comp_unordered_marker_alignment'
VERSION = 'pdf-inline-marker-gate-1'


def compact(text):
    return re.sub(r'\s+', '', text)


def family(font):
    return re.sub(r'(bold|italic|regular|mt|ps|[-+])', '', font.lower())


def _pending(reason):
    return {'status': 'pending', 'reason': reason, 'version': VERSION}


def _matching_bullet_shapes(slide, box, size):
    shapes = []
    for shape in slide.get('shapes', []):
        b = shape.get('bbox')
        if not b or '•' not in shape.get('text', ''):
            continue
        x, y, w, h = b
        # Candidate must point to one complete text frame; loose page-wide boxes are ambiguous.
        cx, cy = (x + w / 2) / size[0] * 1000, (y + h / 2) / size[1] * 1000
        if box[0] - 15 <= cx <= box[2] + 15 and box[1] - 15 <= cy <= box[3] + 15:
            shapes.append(shape)
    return shapes


def _extract_shape_lines(page, shape):
    x, y, w, h = [v * 72 for v in shape['bbox']]
    lines = []
    for block in page.get_text('dict')['blocks']:
        for line in block.get('lines', []):
            a, b, c, d = line['bbox']
            if x - 1 <= a and c <= x + w + 1 and y - 1 <= b and d <= y + h + 1:
                if line.get('dir') != (1.0, 0.0) and line.get('dir') != [1.0, 0.0]:
                    return None, 'rotated_pdf_line'
                lines.append(line)
    lines.sort(key=lambda l: (l['bbox'][1], l['bbox'][0]))
    return lines, None


def _compatible_font_metrics(marker, body):
    return (
        family(marker['font']) == family(body['font'])
        and abs(marker['size'] - body['size']) <= 0.1
        and abs(marker['ascender'] - body['ascender']) <= 0.01
        and abs(marker['descender'] - body['descender']) <= 0.01
    )


def _extract_bullet_pairs(lines):
    pairs = []
    for line in lines:
        spans = [s for s in line['spans'] if s['text'].strip()]
        if not spans or not spans[0]['text'].lstrip().startswith('•'):
            continue
        if spans[0]['text'].strip() != '•' or len(spans) < 2:
            return None, 'marker_not_separable'
        marker, body = spans[:2]
        if not _compatible_font_metrics(marker, body):
            return None, 'unsupported_font_metrics'
        offset = abs(marker['origin'][1] - body['origin'][1])
        tolerance = max(1.0, 0.2 * body['size'])
        pairs.append({
            'marker': marker['text'].strip(),
            'first_line': body['text'],
            'offset_pt': round(offset, 4),
            'tolerance_pt': round(tolerance, 4),
            'marker_baseline_pt': marker['origin'][1],
            'body_baseline_pt': body['origin'][1],
        })
    return pairs, None


def verify_candidate(evidence, slide, page, size):
    obs = evidence.get('observation', '')
    if not re.search(r'vertical|垂直|基线|高于|低于|偏高|偏低', obs, re.I):
        return _pending('unsupported_or_unspecified_alignment_axis')
    if hasattr(page, 'rect') and (
        abs(page.rect.width - size[0] * 72) > 1
        or abs(page.rect.height - size[1] * 72) > 1
    ):
        return _pending('pdf_page_size_mismatch')
    box = evidence.get('bbox')
    if not isinstance(box, list) or len(box) != 4:
        return _pending('missing_candidate_bbox')
    shapes = _matching_bullet_shapes(slide, box, size)
    if len(shapes) != 1:
        return _pending('ambiguous_or_missing_text_frame')
    shape = shapes[0]
    if shape.get('group_id') is not None or shape.get('rotation', 0):
        return _pending('unsupported_transform')
    lines, line_err = _extract_shape_lines(page, shape)
    if line_err is not None:
        return _pending(line_err)
    matched_text = compact(''.join(s['text'] for l in lines for s in l['spans']))
    if matched_text != compact(shape['text']):
        return _pending('incomplete_pdf_text_match')
    pairs, pair_err = _extract_bullet_pairs(lines)
    if pair_err is not None:
        return _pending(pair_err)
    if len(pairs) != shape['text'].count('•'):
        return _pending('incomplete_marker_pairs')
    confirmed = any(p['offset_pt'] > p['tolerance_pt'] for p in pairs)
    return {
        'version': VERSION,
        'status': 'confirmed' if confirmed else 'within_tolerance',
        'shape_id': shape['id'],
        'method': 'full_text_match_same_font_inline_baselines',
        'pairs': pairs,
    }


def gate_dimension(dimension, slide, page, size, cfg):
    """Return a derived dimension; original model evidence remains in audit."""
    out = copy.deepcopy(dimension)
    audit = []
    effective = []
    for ev in out.get('evidence', []):
        if ev.get('polarity') == 'negative' and ev.get('reason_code') == CODE:
            check = verify_candidate(ev, slide, page, size) if page is not None else {
                                     'version': VERSION, 'status': 'pending', 'reason': 'pdf_unavailable'}
            audit.append({'original_evidence': copy.deepcopy(ev), 'verification': check})
            if check['status'] != 'confirmed':
                continue
        effective.append(ev)
    if not audit:
        return out
    out['evidence'] = effective
    out['reason_codes'] = list(dict.fromkeys(e['reason_code'] for e in effective if e.get('reason_code')))
    out['score'], out['deduction'] = compute_dimension_score(cfg, effective)
    out['alignment_geometry_audit'] = audit
    out['alignment_measurement_status'] = 'pending' if any(
        a['verification']['status'] == 'pending' for a in audit) else 'complete'
    out['rationale'] = '项目符号对齐已通过 PDF 几何门槛复核；原模型判断及逐项测量见 alignment_geometry_audit。'
    return out


def apply_to_run(rubric, run, state):
    if not rubric.config.get('alignment_geometry_gate', {}).get('enabled'):
        return False
    import contextlib
    try:
        import fitz
        render_cfg = state.get('render', {})
        engine = str(render_cfg.get('engine', ''))
        doc = (
            fitz.open(render_cfg.get('pdf', ''))
            if engine.startswith('libreoffice') else None
        )
    except (ImportError, OSError, ValueError, TypeError, LookupError,
            AttributeError, RuntimeError):
        doc = None
    pending = False
    with doc if doc is not None else contextlib.nullcontext():
        for slide in run.slides:
            native = next(
                (s for s in state.get('slides', [])
                 if s['slide_index'] == slide.slide_index),
                {},
            )
            page = (
                doc[slide.slide_index]
                if doc is not None and slide.slide_index < len(doc) else None
            )
            for dim in slide.dimension_results.values():
                updated = gate_dimension(
                    dim.to_dict(), native, page,
                    state['deck']['slide_size_in'], rubric.deduction_scoring,
                )
                if 'alignment_geometry_audit' not in updated:
                    continue
                dim.evidence = updated['evidence']
                dim.reason_codes = updated['reason_codes']
                dim.score = updated['score']
                dim.rationale = updated['rationale']
                for key in ('deduction', 'alignment_geometry_audit',
                            'alignment_measurement_status'):
                    dim.extra[key] = updated[key]
                pending |= updated['alignment_measurement_status'] == 'pending'
    return pending
