"""L2 layout ownership and defect-location boundary overlay."""
import json
from dataclasses import replace
from functools import wraps
from l2.fidelity.layout_boundary import normalise_observation, annotate_requirement, has_layout


def install(instructions, coherence):
    original_verify = instructions.verify_with_model

    @wraps(original_verify)
    def verify(state, pending, provider, result, *args, **kwargs):
        offset = instructions.page_offset(state)
        valid = {int(s['slide_index']) + offset for s in state['slides']}
        metadata = {i: [] for i in range(len(pending))}

        class Proxy:
            def __getattr__(self, name):
                return getattr(provider, name)

            def complete(self, request):
                request = replace(request, user=request.user +
                    '\n物理排版缺陷不进入 L2 判定或扣分，纯排版要求交由版式层。'
                    'slides 是覆盖页，defect_slides 只列实际缺口页，未知留空。')
                raw = provider.complete(request)
                data = instructions.extract_json(raw)
                items = data.get('results') if isinstance(data, dict) else data
                if not isinstance(items, list):
                    return raw
                for i, item in enumerate(items):
                    if not isinstance(item, dict):
                        continue
                    try:
                        index = int(item.get('index', 0)) - 1
                    except (ValueError, TypeError):
                        continue
                    if index not in metadata:
                        continue
                    clean = normalise_observation(item, valid, pending[index].text)
                    metadata[index].append(clean.pop('_boundary'))
                    items[i] = clean
                return json.dumps(data, ensure_ascii=False)

        original_verify(state, pending, Proxy(), result, *args, **kwargs)
        for i, target in enumerate(pending):
            annotate_requirement(target, metadata[i])

    instructions.verify_with_model = verify
    original_model = coherence._run_model

    @wraps(original_model)
    def model(pages, provider, result):
        roles, findings = original_model(pages, provider, result)
        retained = [finding for finding in findings if not has_layout(finding.detail)]
        if len(retained) != len(findings):
            result.errors.append('含排版的模型发现未计入 L2；混合内容缺陷需分开复核')
        return roles, retained

    coherence._run_model = model
