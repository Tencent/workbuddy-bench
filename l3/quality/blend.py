"""Evidence blend shared by live scoring and frozen-evidence replay."""
import math
from .judge_v3 import V3DimensionResult, V3SlideResult, V3DeckResult, V3Run, _aggregate
from .deduction_100 import compute_l3_deduction_100, _iter_dimension_dicts


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _has_valid_deductions(dims):
    measured = [d for d in dims if number(d.get('score'))]
    if not measured:
        return False
    return all(
        isinstance(d.get('deduction'), dict)
        and isinstance(d['deduction'].get('items'), list)
        for d in measured
    )


def _dimension_from_dict(d):
    score = d.get('score')
    deduction = d.get('deduction') or {}
    if score is not None:
        v = deduction.get('bonus')
        if not number(v) or not 0 <= v <= 2:
            raise ValueError('Missing/invalid recorded positive bonus')
        score = 3 + v
    return V3DimensionResult(
        dimension=d['dimension'],
        score=score,
        confidence=d.get('confidence', 'low'),
        evidence=d.get('evidence', []),
        reason_codes=d.get('reason_codes', []),
        rationale=d.get('rationale', ''),
        extra={'deduction': deduction},
    )


def _build_replay_run(slides, deck):
    run = V3Run()
    for s in slides:
        dim_results = {
            k: _dimension_from_dict(d)
            for k, d in s['dimension_results'].items()
        }
        run.slides.append(V3SlideResult(
            slide_index=s['slide_index'],
            primary_role=s['primary_role'],
            role_confidence=s.get('role_confidence', 'low'),
            key_slide=s.get('key_slide', False),
            style_tags=s.get('style_tags', []),
            style_intent_summary=s.get('style_intent_summary', ''),
            dimension_results=dim_results,
        ))
    if deck:
        run.deck = V3DeckResult(
            [], '', {k: _dimension_from_dict(d) for k, d in deck.items()}
        )
    return run


def _profile_context(profile):
    # Only the profile switches affect aggregation; the judge's original context
    # remains in its source record. Reconstruct switches, never infer new intent.
    context = {}
    if '_high_' in profile:
        context['visual_priority'] = 'high'
    if profile.endswith('_with_explicit_context'):
        context.update(audience='recorded', presentation_goal='recorded')
    return context


def compute_base(l3, rubric):
    if not l3 or not l3.get('available'):
        return None
    slides = l3.get('slide_results') or []
    if not slides:
        return None
    if not _has_valid_deductions(list(_iter_dimension_dicts(l3))):
        return None
    profile = l3.get('overall_profile')
    if profile not in rubric.config['aggregation']['overall_profiles']:
        raise ValueError('Missing aggregation profile')
    run = _build_replay_run(slides, l3.get('deck_dimension_results') or {})
    aggregation = _aggregate(rubric, run, len(slides), _profile_context(profile))
    if aggregation is None:
        return None
    positive = (aggregation['overall_score'] - 3) * 50
    audit = compute_l3_deduction_100(l3)
    if audit is None:
        return None
    density = audit['penalty_per_slide']
    raw = 60 + 0.4 * positive - 5 * density
    return {
        'version': 'l3-evidence-blend-1.0',
        'basis': '60 + 0.4 * highlights - 5 * defect_burden',
        'highlights': positive,
        'defect_burden': density,
        'score_raw': raw,
        'score_100': max(0, min(100, raw)),
        'deduction_100_original': audit['score_100'],
        'weights': {'base': 60, 'positive': 0.4, 'negative': 5},
        'rubric_fingerprint': rubric.fingerprint(),
    }


def compute(l3, rubric, whitespace=None):
    base = compute_base(l3, rubric)
    if base is None:
        return None
    if rubric.config.get("l3_score_basis") != "evidence_blend_whitespace":
        return base
    for dimension in _iter_dimension_dicts(l3):
        if any(item.get('reason_code') == 'comp_whitespace'
               for item in (dimension.get('deduction') or {}).get('items', [])):
            raise ValueError('Whitespace already charged by L3 judge')
    from core.whitespace.scoring import apply_to_blend
    return apply_to_blend(base, whitespace, weight=rubric.config["whitespace_scoring"]["weight"])
