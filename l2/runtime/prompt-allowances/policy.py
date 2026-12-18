"""Conservative L2c guard: explicit blank slots are not missing deliverables.

No case IDs, industries, requirement IDs or score overrides. Reconcile each
full model observation before the engine aggregates batches. Mixed gaps keep
all their original credit until separately measured; nothing is hidden.
"""
import copy
import json
import re
from contextvars import ContextVar
from dataclasses import replace
from functools import wraps

VERSION = 'l2c-prompt-allowances-1'
CONTEXT = ContextVar('l2c_allowances', default=('', False))
INSTRUCTION = ('\n按完整用户请求核验：明确要求预留的图片位置不以空白或占位框本身扣分；'
               '明确标为 xx/TBD/待定的字段不要求编造确定值。留空授权只适用于对应字段和范围，'
               '已给出的数字、截止日期、必需章节、真实配图要求与其他内容遗漏仍须核验。'
               '混合缺口分别列明，不以留空授权豁免整条要求。')
_MARKER = r'(?:[xXｘＸ]{2,}|\bTBD\b|待填|待定|未提供)'
_BLANK = re.compile(_MARKER + r'|留空|空白|占位|未填', re.I)
_DEFECT = re.compile(
    r'缺少|缺失|遗漏|未覆盖|未包含|未提供|未填|未写|没有|错误|不符|不一致|无法|不足|不完整|'
    r'未体现|未展示|未说明|未交代|未给出|不清|过小|难以|重叠|遮挡|模糊|偏离|missing|incorrect',
    re.I,
)
_IMAGE = re.compile(r'图片|配图|照片|图像|插图|视觉|实拍|图位|image|photo|picture', re.I)
# Residual defects are never removed merely because a placeholder also exists.
_INDEPENDENT = re.compile(
    r'重叠|遮挡|溢出|过小|对比度|辨认|模糊|配色不|颜色不|字体不|错位|截止|日期|章节|'
    r'公式|计算|错误|不一致|未覆盖|未包含|未说明|未交代|未展示|未给出|未体现|遗漏|没有',
    re.I,
)
_UNIT_ONLY = re.compile(r'(?:个|人|款|件|张|元|万元|亿元|万|亿|台|家|%|％|天|年|月|日)+')
_GENERIC_VALUE = re.compile(
    r'^(?:关键|具体|必要|该项|相关|实际|准确|确定)?(?:数据|数值|数字|数量|金额|人数|值)'
    r'(?:仍|尚|还|未|没有|缺失|缺少|填入|填写|给出|提供|缺口|完整|明确|的|为|导致|因此|这使|使得|，|。|\s)*$'
)
_CONSEQUENCE = re.compile(
    r'^(?:使|导致|造成|因此|使得|看起来|显得|视觉上|成稿|削弱|降低|影响|减弱|缺乏|不够|'
    r'未完成|高级感|完整度|完成度|成品感)'
)


def clauses(text):
    return [s.strip() for s in re.split(r'[。；;\n]+', text or '') if s.strip()]


def slots(prompt):
    """Return field anchors derived only from explicit unspecified values."""
    found = []
    for m in re.finditer(_MARKER, prompt, re.I):
        before = re.search(r'[\u4e00-\u9fffA-Za-z]{2,16}$', prompt[:m.start()])
        after = re.match(r'(?:多少)?([\u4e00-\u9fffA-Za-z]{2,16})', prompt[m.end():])
        anchors = []
        if before:
            field = re.sub(r'^(?:其中|包含|包括|要求|填写|填入|提供|展示|列出)', '', before.group())
            if len(field) >= 2:
                anchors.append(field)
        if after:
            field = after.group(1)
            if not _UNIT_ONLY.fullmatch(field):
                anchors.append(field)
        if anchors:
            found.append(dict(quote=prompt[max(0, m.start()-16):m.end()+16], anchors=anchors))
    return found


def image_permissions(prompt):
    permissions = []
    for part in clauses(prompt):
        # Chinese comma separates local authorizations from other requirements.
        for clause in re.split(r'[，,]', part):
            if not _IMAGE.search(clause):
                continue
            if re.search(r'不(?:要|得|允许|可)?\s*(?:预留|保留|留空|留出)|禁止.{0,6}(?:占位|留空)', clause):
                continue
            if not (re.search(r'(?:预留|保留|留出|留空).{0,18}(?:图片|配图|照片|图像|插图)', clause) or
                    re.search(r'(?:图片|配图|照片|图像|插图).{0,18}(?:预留|留空|占位|后补)', clause) or
                    re.search(
                        r'(?:reserve|leave).{0,25}(?:image|photo|picture).{0,20}(?:space|slot|placeholder)',
                        clause, re.I)):
                continue
            pages = [int(p) for p in re.findall(r'第\s*(\d+)\s*页', clause)]
            if '封面' in clause:
                pages.append(1)
            # Unsupported local scope cannot authorize the whole deck.
            local = bool(re.search(r'仅|只在|封面|末页|最后|章节|目录|正文|第.{0,5}页', clause))
            permissions.append(dict(quote=clause, pages=pages, unsupported_scope=local and not pages))
    return permissions


def gap_pages(gap):
    return sorted({int(p) for p in re.findall(r'第\s*(\d+)\s*页', gap)})


def _valid_image_fragment(fragment):
    return bool(
        _BLANK.search(fragment) or _IMAGE.search(fragment) or
        (_CONSEQUENCE.search(fragment) and re.search(r'未完成|高级感|完成度|成品感|完整度', fragment))
    )


def _exempt_image_clause(gap, prompt):
    # Missing content/data as an additional defect is never an image-only gap.
    if re.search(r'缺少|缺失|遗漏|未填|未提供|未包含|未覆盖', gap):
        return None
    # Every independent comma fragment must still describe the empty slot
    # or its claimed unfinished appearance. Unknown criticisms stay active.
    fragments = [s.strip() for s in re.split(r'[，,]', gap) if s.strip()]
    if any(not _valid_image_fragment(f) for f in fragments):
        return None
    pages = gap_pages(gap)
    for permission in image_permissions(prompt):
        if permission['unsupported_scope']:
            continue
        if permission['pages'] and (not pages or not set(pages) <= set(permission['pages'])):
            continue
        return dict(reason='authorized_image_slot', request_quote=permission['quote'])
    return None


def _slot_override_or_concrete(matching, prompt):
    for anchor in matching:
        esc = re.escape(anchor)
        if (re.search(r'(?:估算|计算|补全|补齐|填入|填写|提供具体).{0,12}' + esc, prompt) or
                re.search(esc + r'.{0,10}(?:必须|需要|应当|须|需).{0,8}(?:估算|计算|补全|填入|填写|提供)', prompt)):
            return True
        if re.search(esc + r'\s*(?:数量|金额|人数|为|是|[:：])?\s*\d', prompt):
            return True
    return False


def _exempt_slot_clause(gap, prompt):
    if not re.search(r'待填|待定|TBD|[xX]{2,}|数量未填|金额未填|人数未填|数值未填|数字未填', gap, re.I):
        return None
    fragments = [s.strip() for s in re.split(r'[，,；;。]', gap) if s.strip()]
    for slot in slots(prompt):
        matching = [a for a in slot['anchors'] if a in gap]
        if not matching or _slot_override_or_concrete(matching, prompt):
            continue
        if any(_DEFECT.search(f) and not any(a in f for a in matching) and
               not _GENERIC_VALUE.fullmatch(f) for f in fragments):
            continue
        return dict(reason='explicit_unknown_value', request_quote=slot['quote'], field_anchors=matching)
    return None


def exempt_clause(gap, prompt, has_attachments=False):
    if not _BLANK.search(gap) or _INDEPENDENT.search(gap):
        return None
    if _IMAGE.search(gap) or re.search(r'占位框|虚线框', gap):
        return _exempt_image_clause(gap, prompt)
    if has_attachments:
        return None  # supplied attachments may contain the actual value
    return _exempt_slot_clause(gap, prompt)


def normalise(item, prompt, has_attachments=False):
    item = copy.deepcopy(item)
    gap = str(item.get('gap') or '').strip()
    audit = dict(version=VERSION, original=copy.deepcopy(item), removed=[], retained=[])
    # Never promote unavailable, unmeasured or already satisfied observations.
    if item.get('verdict') not in ('partial', 'unmet') or not gap:
        audit['decision'] = 'unchanged'
        return item, audit
    for part in clauses(gap):
        why = exempt_clause(part, prompt, has_attachments)
        if why:
            audit['removed'].append(dict(gap=part, **why))
        else:
            audit['retained'].append(part)
    if audit['removed'] and not audit['retained']:
        item.update(verdict='met', score_5=5.0, gap='', defect_slides=[])
        audit['decision'] = 'withdraw_authorized_blank_only'
    elif audit['removed']:
        # Original shared score is kept; no guessed partial regrade.
        audit['decision'] = 'mixed_gap_original_score_retained'
    else:
        audit['decision'] = 'unchanged'
    return item, audit



def _slot_label_bbox(label):
    text = str(label.get('text') or '')
    if len(text) > 120 or not _IMAGE.search(text) or not re.search(r'位|预留|占位|拟放|待插|placeholder', text, re.I):
        return None, None
    bbox = label.get('bbox')
    if not bbox or len(bbox) != 4:
        return None, None
    return text, bbox


def _enclosing_frame(bbox, shapes):
    x, y, w, h = bbox
    for frame in shapes:
        box = frame.get('bbox')
        if not box or len(box) != 4 or not frame.get('line') or frame.get('type') != 'shape':
            continue
        fx, fy, fw, fh = box
        if fw < .75 or fh < .5:
            continue
        if fx <= x + .05 and fy <= y + .05 and fx + fw >= x + w - .05 and fy + fh >= y + h - .05:
            return frame, box
    return None, None


def slot_witnesses(state):
    """An explicit image label inside a visible usable frame, not a blank page."""
    output = []
    slides = state.get('slides', [])
    offset = 1 if any(s.get('slide_index') == 0 for s in slides) else 0
    for slide in slides:
        shapes = slide.get('shapes', [])
        for label in shapes:
            text, bbox = _slot_label_bbox(label)
            if bbox is None:
                continue
            frame, box = _enclosing_frame(bbox, shapes)
            if frame is not None:
                output.append(dict(
                    page=int(slide['slide_index']) + offset, label=text,
                    label_shape_id=label.get('id'), frame_shape_id=frame.get('id'), bbox=box,
                ))
    return output


def verify_reserved_slots(state, requirements):
    witnesses = slot_witnesses(state)
    all_pages = {int(s['slide_index'])+(1 if any(t.get('slide_index') == 0 for t in state.get('slides', [])) else 0)
               for s in state.get('slides', [])}
    for req in requirements:
        if req.kind != 'element_present' or req.params.get('element') != 'picture':
            continue
        permissions = image_permissions(req.text)
        if not permissions:
            continue
        # Numeric per-page counts and complicated scopes require a separate model
        # decision; never substitute a weaker presence test for such contracts.
        if re.search(r'至少|不少于|每页.{0,8}[二三四五六七八九十2-9]|多个|两|两个', req.text):
            continue
        permission = permissions[-1]
        if permission['unsupported_scope']:
            continue
        pages = set(permission['pages']) or all_pages
        hits = [w for w in witnesses if w['page'] in pages]
        if not pages or not pages <= {w['page'] for w in hits}:
            continue
        original = dict(verdict=req.verdict, score_5=req.score_5, evidence=req.evidence,
                        kind=req.kind, params=copy.deepcopy(req.params))
        req.verdict = 'met'
        req.score_5 = 5.
        req.verified_by = 'arithmetic_reserved_image_slot'
        req.slides = sorted(pages)
        req.evidence = '用户要求预留图片位置；各要求页均有图片留位标注及实际有边界区域，空位本身不构成图片遗漏。'
        req.measurement.update(prompt_allowances_version=VERSION,
            prompt_allowances=[dict(version=VERSION, decision='reserved_slot_contract_verified', original=original,
                request_quote=permission['quote'], witnesses=hits)])


def install(instructions, fidelity, replay=False):
    """Apply at the real verification/aggregation entry; archives keep request IDs."""
    previous_run = fidelity.run_l2c
    @wraps(previous_run)
    def run(state, prompt, provider, *args, **kwargs):
        token = CONTEXT.set((prompt, bool(kwargs.get('attachments') or (args and args[0]))))
        try:
            return previous_run(state, prompt, provider, *args, **kwargs)
        finally:
            CONTEXT.reset(token)
    fidelity.run_l2c = run
    previous_arithmetic = instructions.verify_arithmetically
    @wraps(previous_arithmetic)
    def arithmetic(state, requirements):
        previous_arithmetic(state, requirements)
        verify_reserved_slots(state, requirements)
    instructions.verify_arithmetically = arithmetic
    previous_verify = instructions.verify_with_model
    @wraps(previous_verify)
    def verify(state, pending, provider, result, *args, **kwargs):
        prompt, attached = CONTEXT.get()
        metadata = {i: [] for i in range(len(pending))}
        class Proxy:
            def __getattr__(self, name):
                return getattr(provider, name)
            def complete(self, request):
                if not replay:
                    request = replace(request, user=request.user+INSTRUCTION+'\n完整用户请求：\n'+prompt)
                data = instructions.extract_json(provider.complete(request))
                items = data.get('results') if isinstance(data, dict) else data
                if isinstance(items, list):
                    for n, item in enumerate(items):
                        if not isinstance(item, dict):
                            continue
                        try:
                            i = int(item.get('index', 0))-1
                        except (TypeError, ValueError):
                            continue
                        if i not in metadata:
                            continue
                        items[n], audit = normalise(item, prompt, attached)
                        metadata[i].append(audit)
                return json.dumps(data, ensure_ascii=False)
        previous_verify(state, pending, Proxy(), result, *args, **kwargs)
        for i, target in enumerate(pending):
            target.measurement['prompt_allowances'] = metadata[i]
            target.measurement['prompt_allowances_version'] = VERSION
    instructions.verify_with_model = verify
