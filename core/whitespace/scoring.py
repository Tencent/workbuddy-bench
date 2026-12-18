"""Independent L3 whitespace measurement and versioned score composition.

The detector and verified-area checker retain their historical implementation.
This module owns aggregation only: no model calls, no L1 geometry reruns. Missing
or duplicate pages never silently become zero deductions.
"""
from __future__ import annotations

import copy
import math

VERSION = 'whitespace-l3-1.1'
#: Empty exemptions reproduce 1.0 numerically. Intentionally sparse layouts
#: (cover, agenda, section dividers, deck ends) are excluded from both the mean
#: and the worst-tail denominators instead of counting as zero deductions.
DEFAULTS = {'page_base': 0.30, 'alpha': 0.5, 'tail_fraction': 0.2,
            'exempt_roles': [], 'exempt_boundary': False}


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _exemption(slide, slide_count, roles, exempt_roles, exempt_boundary):
    # A one-slide deck is its own content; exempting it would leave nothing to measure.
    if slide_count < 2:
        return None
    if exempt_boundary and slide in (0, slide_count - 1):
        return 'first_slide' if slide == 0 else 'last_slide'
    role = (roles or {}).get(slide)
    if role in exempt_roles:
        return 'role:' + role
    return None


FORMULA_TEXT = (
    '100 * (alpha * mean(page_base*(1-score)) + (1-alpha) * worst_tail_mean) '
    'over non-exempt pages'
)


def _validate_config(slide_count, config):
    if not isinstance(slide_count, int) or isinstance(slide_count, bool) or slide_count < 0:
        raise ValueError('Invalid slide count')
    cfg = {**DEFAULTS, **(config or {})}
    base, alpha, tail_fraction = (cfg[k] for k in ('page_base', 'alpha', 'tail_fraction'))
    if not all(finite(v) and 0 <= v <= 1 for v in (base, alpha, tail_fraction)):
        raise ValueError('Invalid whitespace aggregation parameters')
    exempt_roles = cfg['exempt_roles']
    valid_roles = (
        isinstance(exempt_roles, (list, tuple))
        and all(isinstance(r, str) for r in exempt_roles)
    )
    if not valid_roles or not isinstance(cfg['exempt_boundary'], bool):
        raise ValueError('Invalid whitespace exemption parameters')
    sorted_roles = sorted(set(exempt_roles))
    params = {k: cfg[k] for k in DEFAULTS} | {'exempt_roles': sorted_roles}
    return base, alpha, tail_fraction, sorted_roles, cfg['exempt_boundary'], params


def _is_valid_page_entry(page: dict) -> bool:
    if page['exempt']:
        return True
    score = page.get('score')
    return page.get('label') in ('NORMAL', 'ISSUE') and finite(score) and 0 <= score <= 1


def _is_complete_measurement(pages: list[dict], indices: list, slide_count: int) -> bool:
    if slide_count <= 0 or len(indices) != slide_count:
        return False
    if not all(isinstance(i, int) and not isinstance(i, bool) for i in indices):
        return False
    if set(indices) != set(range(slide_count)):
        return False
    return all(_is_valid_page_entry(p) for p in pages)


def _compute_penalties(pages: list[dict], base: float) -> list[float]:
    penalties = []
    for page in pages:
        if page['exempt']:
            page['deduction_100'] = 0.0
        else:
            page['deduction_100'] = 100 * base * (1 - page['score'])
            penalties.append(page['deduction_100'])
    return penalties


def from_measurement(evidence, slide_count, *, config=None, roles=None):
    """Aggregate per-page whitespace scores.

    `roles` maps 0-based slide index to the L3 judge's `primary_role`. Pages
    without a role are never exempted by role.
    """
    base, alpha, tail_fraction, exempt_roles, exempt_boundary, params = _validate_config(
        slide_count, config
    )
    pages = copy.deepcopy((evidence or {}).get('pages') or [])
    for page in pages:
        slide_idx = page.get('slide')
        page['exempt'] = _exemption(slide_idx, slide_count, roles, exempt_roles, exempt_boundary)
        page['role'] = (roles or {}).get(slide_idx)
    indices = [p.get('slide') for p in pages]
    complete = _is_complete_measurement(pages, indices, slide_count)
    result = {
        'version': VERSION,
        'owner': 'l3',
        'status': 'complete' if complete else 'incomplete',
        'slide_count': slide_count,
        'measured_pages': len(pages),
        'params': params,
        'measurement': copy.deepcopy(evidence),
        'pages': pages,
        'penalty_100': None,
        'formula': FORMULA_TEXT,
        'missing_slides': sorted(set(range(slide_count)) - set(indices)),
        'exempt_slides': sorted(p['slide'] for p in pages if p['exempt']),
    }
    if not complete:
        return result
    penalties = _compute_penalties(pages, base)
    scored = len(penalties)
    result['scored_pages'] = scored
    if not scored:
        result.update(tail_count=0, penalty_100=0.0, note='no_applicable_pages')
        return result
    tail_n = max(1, math.floor(scored * tail_fraction))
    tail_mean = sum(sorted(penalties, reverse=True)[:tail_n]) / tail_n
    result.update(
        tail_count=tail_n,
        penalty_100=alpha * sum(penalties) / scored + (1 - alpha) * tail_mean,
    )
    return result


def measure(state, detected=None, task_requirements='', *, config=None, roles=None):
    from core.whitespace.measurement import whitespace_service, WHITESPACE_KEY
    from core.whitespace.image_slots import TASK_KEY
    detected = detected if detected is not None else state.get(WHITESPACE_KEY)
    raw_pages = (detected or {}).get('pages') or []
    page_numbers = [p.get('page_no') for p in raw_pages]
    count = len(state.get('slides') or [])
    if (not (detected or {}).get('available') or len(page_numbers) != count
            or not all(isinstance(i, int) and not isinstance(i, bool) for i in page_numbers)
            or set(page_numbers) != set(range(1, count + 1))):
        return from_measurement(None, count, config=config, roles=roles)
    view = {**state, WHITESPACE_KEY: detected, TASK_KEY: task_requirements}
    check = whitespace_service(view)
    return from_measurement(check.evidence, len(state.get('slides') or []), config=config, roles=roles)


def apply_to_blend(base, whitespace, *, weight=1.0):
    if not finite(weight) or weight < 0:
        raise ValueError('Whitespace weight must be finite and nonnegative')
    if base.get('version') != 'l3-evidence-blend-1.0' or not finite(base.get('score_raw')):
        raise ValueError('Expected original evidence blend; refuse double application')
    measured = (whitespace or {}).get('status') == 'complete' and finite((whitespace or {}).get('penalty_100'))
    penalty = weight * whitespace['penalty_100'] if measured else None
    raw = base['score_raw'] - penalty if measured else None
    return {**copy.deepcopy(base), 'version': 'l3-evidence-blend-whitespace-1.0',
            'basis': '60 + 0.4 * highlights - 5 * defect_burden - weight * whitespace_penalty_100',
            'status': 'complete' if measured else 'incomplete_whitespace',
            'base_score_raw': base['score_raw'], 'base_score_100': base['score_100'],
            'score_raw': raw, 'score_100': max(0, min(100, raw)) if raw is not None else None,
            'whitespace': copy.deepcopy(whitespace), 'whitespace_weight': weight,
            'whitespace_deduction_100': penalty}
