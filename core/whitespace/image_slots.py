"""Conservative task-authorized image-slot detection; no model or network calls."""
import re

from .whitespace_area import _shape_norm_box

TASK_KEY = '_whitespace_task_requirements'
_REQUEST = re.compile(
    r'预留图片(?:插入)?位置|'
    r'(?:reserve|leave)\s+(?:image\s+insertion\s+positions|(?:image|picture)\s+(?:slots|placeholders))',
    re.I,
)
_LABEL = re.compile(
    r'(?:image\s+placeholder|picture\s+placeholder|'
    r'insert\s+(?:[a-z][a-z\s/&-]{0,40}\s+)?image|'
    r'图片位置|图片占位(?:符)?|插入图片)',
    re.I,
)
_SELF_CONTAINED_EN = re.compile(r'(?:[□▢☐]\s*)?image\s*:\s*.{3,80}', re.I | re.S)


def task_policy(text):
    text = str(text or '')
    for match in _REQUEST.finditer(text):
        # An explicit negative near the request never grants an exemption.
        clause = re.split(r'[。；;.!?\n]', text[:match.start()])[-1]
        if re.search(r'\b(?:not|never|without)\b|不要|不得|无需|不需要|禁止', clause, re.I):
            continue
        return {'allow_image_slots': True, 'basis': match.group(0)}
    return {'allow_image_slots': False, 'basis': None}


def _slot_norm_box(shape, size):
    if shape.get('group_id') is not None or shape.get('rotation', 0):
        return None
    try:
        return _shape_norm_box(shape.get('bbox'), size)
    except (TypeError, ValueError):
        return None


def _box_contains(outer, inner):
    return (outer[0] <= inner[0] and outer[1] <= inner[1]
            and outer[2] >= inner[2] and outer[3] >= inner[3])


def _is_self_contained_slot(label, label_text):
    if not ('图片预留位' in label_text or _SELF_CONTAINED_EN.fullmatch(label_text)):
        return False
    if label.get('type') != 'textbox' or label.get('geometry') not in ('preset:rect', 'preset:roundRect'):
        return False
    return bool((label.get('fill') or {}).get('hex')) and bool((label.get('line') or {}).get('hex'))


def _label_slot_method(label):
    label_text = str(label.get('text') or '').strip()
    if (label.get('is_placeholder') and 'PICTURE' in str(label.get('placeholder_type'))
            and label.get('type') != 'picture' and not label.get('text')):
        return 'native'
    if _is_self_contained_slot(label, label_text):
        return 'labelled_container'
    if _LABEL.fullmatch(label_text):
        return 'label_and_container'
    return None


def _is_external_slot_container(shape):
    if shape.get('type') != 'shape' or shape.get('text'):
        return False
    if shape.get('geometry') not in ('preset:rect', 'preset:roundRect'):
        return False
    return bool((shape.get('fill') or {}).get('hex') or (shape.get('line') or {}).get('hex'))


def _slot_candidates(label, lb, method, shapes, size, allow_nested):
    if not lb:
        return []
    self_owned = method in ('native', 'labelled_container')
    pool = [label] if self_owned else shapes
    candidates = []
    for shape in pool:
        b = _slot_norm_box(shape, size)
        if not b or not _box_contains(b, lb):
            continue
        share = (b[2] - b[0]) * (b[3] - b[1]) / 1e6
        if not .03 <= share <= .60:
            continue
        if not self_owned and not _is_external_slot_container(shape):
            continue
        candidates.append((shape, b))
    if allow_nested and len(candidates) > 1:
        # Only a unique innermost container is safe; equal or crossing boxes remain ambiguous.
        candidates = [
            (s, b) for s, b in candidates
            if all(other is s or (ob != b and _box_contains(ob, b)) for other, ob in candidates)
        ]
    return candidates


def _container_has_media(b, label, shapes, size):
    for shape in shapes:
        if shape is label or shape.get('type') not in ('picture', 'chart', 'table'):
            continue
        sb = _slot_norm_box(shape, size)
        if sb and min(sb[2], b[2]) > max(sb[0], b[0]) and min(sb[3], b[3]) > max(sb[1], b[1]):
            return True
    return False


def image_slots(slide, size, policy, *, allow_nested=False):
    """Return verified container regions and ambiguous/unsupported labels for audit."""
    if not policy.get('allow_image_slots'):
        return [], []
    shapes = slide.get('shapes') or []
    regions, pending = [], []
    for label in shapes:
        method = _label_slot_method(label)
        if method is None:
            continue
        lb = _slot_norm_box(label, size)
        candidates = _slot_candidates(label, lb, method, shapes, size, allow_nested)
        if len(candidates) != 1:
            pending.append({'shape': label.get('id'), 'reason': 'ambiguous_or_missing_container'})
            continue
        container, b = candidates[0]
        if _container_has_media(b, label, shapes, size):
            pending.append({'shape': label.get('id'), 'reason': 'container_contains_media'})
            continue
        if not any(r['bbox'] == b for r in regions):
            regions.append({
                'bbox': b,
                'reason': 'task_required_image_slot',
                'label_shape': label.get('id'),
                'container_shape': container.get('id'),
                'task_basis': policy['basis'],
                'method': method,
            })
    return regions, pending
