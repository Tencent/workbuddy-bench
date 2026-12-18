"""Evidence-aware external fact score. Pure arithmetic; no model confidence as probability."""
from __future__ import annotations
import json
import math
from pathlib import Path

VERSION = 'fact-severity-2.0'
LABELS = {'support', 'contradict', 'unsupported', 'not_found'}


_POLICY_BOUNDS = [
    ('penalty_max_points', 100),
    ('coverage_warning_threshold', 1),
    ('not_found_min_factor', 1),
    ('error_max_points', 8),
    ('group_max_points', 8),
]
_FORMULA = (
    'F=max(0,100-E-P); E=sum(group deductions capped at 8); '
    'P=min(10,sum(w*r*max(0.1,g*q))); independent errors have no aggregate cap'
)


def policy():
    data = json.loads(Path(__file__).with_name('fact_score_policy.json').read_text())
    for name, upper in _POLICY_BOUNDS:
        value = data[name]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= upper:
            raise ValueError('Invalid fact score policy: ' + name)
    if type(data.get('enabled')) is not bool or data.get('version') != VERSION:
        raise ValueError('Invalid fact score policy version/enabled')
    return data


def _validate_unit_header(item, seen):
    uid, w, r, label = item['unit_id'], item['weight'], item['responsibility'], item['verdict']
    if (uid in seen or type(w) is not int or w not in (1, 2, 3)
            or type(r) not in (int, float) or r not in (0, 0.5, 1) or label not in LABELS):
        raise ValueError('Invalid or duplicate fact unit')
    seen.add(uid)
    return uid, w, r, label


def _not_found_contributions(w, r, item, exempt, conf):
    g, q = item['gap'], item['adequacy']
    if any(type(v) not in (int, float) or v not in (0, 0.5, 1) for v in (g, q)):
        raise ValueError('Gap and adequacy must be 0, 0.5 or 1')
    if exempt:
        return 0.0, 0.0, 0.0
    base = w * r * conf['not_found_min_factor']
    evidence = w * r * g * q
    return max(base, evidence), base, evidence


def _record_error_unit(uid, item, conf, error_groups):
    from .fact_severity import BANDS
    severity = item.get('severity')
    points = item.get('error_points')
    if (severity not in BANDS or type(points) not in (int, float)
            or not math.isfinite(points) or not BANDS[severity][0] <= points <= BANDS[severity][1]
            or not item.get('severity_reason')):
        raise ValueError('Explicit, reasoned error severity assessment required')
    error_points = min(conf['error_max_points'], points)
    group = item.get('error_group', uid)
    mode = item.get('error_group_mode', 'single')
    if not isinstance(group, str) or not group or mode not in {'single', 'duplicate', 'same_cause'}:
        raise ValueError('Invalid error group')
    slot = error_groups.setdefault(group, {'group_id': group, 'mode': mode, 'units': [], 'points': []})
    if slot['mode'] != mode or (slot['units'] and mode == 'single'):
        raise ValueError('Conflicting error group metadata')
    slot['units'].append(uid)
    slot['points'].append(error_points)
    return error_points


def _summarize_error_groups(error_groups, conf):
    groups = []
    for group in error_groups.values():
        raw = max(group['points']) if group['mode'] == 'duplicate' else sum(group['points'])
        groups.append({**group, 'deduction_100': min(conf['group_max_points'], raw)})
    return groups, sum(g['deduction_100'] for g in groups)


def _rating_reason(eligible, low_coverage):
    if not eligible:
        return 'no_grounded_facts'
    return 'eligible_low_coverage' if low_coverage else 'eligible'


def calculate(units, config=None):
    """units are already deduplicated, frozen and evidence-validated by fact_review."""
    conf = policy() if config is None else config
    seen = set()
    counts = {'support': 0.0, 'contradict': 0.0, 'unsupported': 0.0}
    wt = ungrounded = 0.0
    rows = []
    error_groups = {}
    from .claim_scope import review
    for original in units:
        item = review(original)
        uid, w, r, label = _validate_unit_header(item, seen)
        wt += w
        if label in counts:
            counts[label] += w
        exempt = bool(item.get("penalty_exempt")) or item.get("reason_code") == "infrastructure_failure"
        contribution, base_contribution, evidence_contribution = (
            _not_found_contributions(w, r, item, exempt, conf)
            if label == 'not_found' else (0.0, 0.0, 0.0)
        )
        ungrounded += contribution
        error_points = (
            _record_error_unit(uid, item, conf, error_groups)
            if label in {'contradict', 'unsupported'} and not exempt else 0.0
        )
        rows.append({**item, 'error_deduction_before_group_cap': error_points,
                     'penalty_weight': contribution,
                     'base_penalty_weight': base_contribution,
                     'evidence_penalty_weight': evidence_contribution,
                     'penalty_exempt': exempt})
    ws, wc, wu = counts['support'], counts['contradict'], counts['unsupported']
    grounded = ws + wc + wu
    accuracy = 100 * ws / grounded if grounded else None
    penalty = min(conf['penalty_max_points'], ungrounded)
    groups, error_penalty = _summarize_error_groups(error_groups, conf)
    coverage = grounded / wt if wt else 0.0
    score = max(0.0, 100 - error_penalty - penalty) if accuracy is not None else None
    eligible = score is not None
    low_coverage = coverage < conf['coverage_warning_threshold']
    return {
        'version': VERSION, 'policy': dict(conf), 'status': 'complete',
        'unit_count': len(rows), 'weighted_support': ws, 'weighted_contradict': wc,
        'weighted_unsupported': wu, 'weighted_total': wt, 'weighted_grounded': grounded,
        'accuracy_100': accuracy, 'accuracy_diagnostic_only': True,
        'error_deduction_100': error_penalty, 'error_groups': groups,
        'not_found_uncapped_100': ungrounded, 'penalty_weight': ungrounded,
        'penalty_100': penalty, 'score_100': score, 'weighted_coverage': coverage,
        'rating_eligible': eligible,
        'rating_reason': _rating_reason(eligible, low_coverage),
        'coverage_warning': low_coverage,
        'formula': _FORMULA,
        'units': rows,
    }
