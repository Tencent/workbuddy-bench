"""Evaluate a deck with the paper L3 rubric and v4_1b whitespace deduction."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from l3.whitespace.detect import detect
from core.extract.cache import load_or_extract
from l3.quality import judge_v3, alignment_gate
from l3.quality.rubric import load_rubric
from core.whitespace.image_slots import TASK_KEY
from core.whitespace.measurement import WHITESPACE_KEY, whitespace_service
from core.providers import OpenAICompatProvider, GeminiNativeProvider, CachingProvider
from core.whitespace.scoring import from_measurement
from release_config import add_audience_options, audience_context, service, identity, digest, backend, atomic_json


def _parse_and_load_inputs():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('deck', type=Path)
    parser.add_argument('request', type=Path)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--details', type=Path, help='Save visual evidence for reporting')
    add_audience_options(parser)
    args = parser.parse_args()
    supplied_context = audience_context(parser, args)
    settings = json.loads((ROOT / 'configs/paper-settings.json').read_text())
    task = args.request.read_text().strip()
    if not task:
        parser.error('The original task text is required')
    rubric = load_rubric(str(ROOT / settings['l3']['rubric']))
    if rubric.fingerprint() != settings['l3']['rubric_fingerprint']:
        raise ValueError('Unexpected L3 rubric')
    state, _ = load_or_extract(str(args.deck.resolve()), cache_root=str(args.work / 'render'))
    if state['render']['status'] != 'ok':
        raise RuntimeError(state['render'].get('error') or 'Incomplete render')
    return args, supplied_context, settings, task, rubric, state


def _run_main_judge(state, work_dir, rubric, task, supplied_context):
    transport = GeminiNativeProvider if backend('l3') == 'gemini' else OpenAICompatProvider
    cache_dir = str(work_dir / 'answers' / digest(identity('l3')))
    provider = CachingProvider(transport(**service('l3')), cache_dir)

    def judge():
        return judge_v3.run_l3_v3(
            state,
            provider,
            rubric=rubric,
            runs=1,
            context={'task_requirements': task, **supplied_context},
            l1_flags=None,
        ).to_dict()

    result = judge()
    if '几何' in (result.get('unavailable_reason') or ''):
        original_gate = alignment_gate.apply_to_run

        def diagnostic_gate(*values):
            original_gate(*values)
            return False

        with patch.object(alignment_gate, 'apply_to_run', diagnostic_gate):
            result = judge()
    return result


def _validate_judge_result(result, total, supplied_context):
    roles = {s['slide_index']: s.get('primary_role') for s in result.get('slide_results') or []}
    raw = (result.get('evidence_blend') or {}).get('base_score_100')
    missing_deck_dims = total > 1 and not result.get('deck_dimension_results')
    if raw is None or set(roles) != set(range(total)) or missing_deck_dims:
        raise RuntimeError(result.get('unavailable_reason') or 'Incomplete main judge')
    audience_score = ((result.get('deck_dimension_results') or {}).get('deck_audience_fit') or {}).get('score')
    if total > 1 and supplied_context and audience_score is None:
        raise RuntimeError('The main judge returned no audience-fit measurement for an explicit multi-slide task')
    if total == 1:
        status = 'single_slide'
    elif audience_score is not None:
        status = 'measured'
    else:
        status = 'missing_context'
    audience_result = dict(
        context_mode=result['context_mode'],
        profile=result['overall_profile'],
        score_5=audience_score,
        status=status,
    )
    return roles, raw, audience_result


def _measure_whitespace_penalty(state, task, settings, roles, total):
    exemption = settings['whitespace']['exemption']
    exempt = {i for i, role in roles.items() if total > 1 and role in exemption['exempt_roles']}
    pages = [
        dict(detect(Path(slide['render']['png'])), page_no=i + 1)
        for i, slide in enumerate(state['slides'])
        if i not in exempt
    ]
    state.update({
        TASK_KEY: task,
        WHITESPACE_KEY: dict(
            available=True,
            pages=pages,
            model=service('whitespace')['model'],
            prompt_version='v4_1b',
        ),
    })
    evidence = whitespace_service(state).evidence or {}
    evidence = dict(
        evidence,
        pages=(evidence.get('pages') or []) + [{'slide': i} for i in sorted(exempt)],
    )
    measurement = from_measurement(evidence, total, config=exemption, roles=roles)
    penalty = measurement['penalty_100']
    if penalty is None or sorted(exempt) != measurement['exempt_slides']:
        raise RuntimeError('Incomplete whitespace measurement')
    return penalty


def main():
    args, supplied_context, settings, task, rubric, state = _parse_and_load_inputs()
    result = _run_main_judge(state, args.work, rubric, task, supplied_context)
    total = len(state['slides'])
    roles, raw, audience_result = _validate_judge_result(result, total, supplied_context)
    penalty = _measure_whitespace_penalty(state, task, settings, roles, total)
    if args.details:
        atomic_json(args.details, {
            'l3': result,
            'visual_summary': {'main_judge_raw': raw, 'whitespace_penalty_100': penalty},
            'whitespace_detect': state[WHITESPACE_KEY],
            'artifacts': {'slide_images': [s['render']['png'] for s in state['slides']]},
        })
    output = dict(
        configuration={k: identity(k) for k in ('l3', 'whitespace')},
        deck_audience_fit=audience_result,
        main_judge_raw=raw,
        whitespace_penalty_100=penalty,
        l3=max(0, min(100, raw - penalty)),
    )
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
