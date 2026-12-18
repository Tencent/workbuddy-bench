"""Exact v10.8.7 numeric-context review components; no later fixes or score policy."""
import re
import threading

L2B_RECHECK_VERSION = 'l2b-recheck-1.2'

L2B_RECHECK_SOURCE_MAX = 80_000

L2B_CLAIM_TYPES = ('fact', 'goal_or_plan', 'quoted_view', 'self_note', 'other')

L2B_RECHECK_LABELS = ('contradict', 'support', 'unsupported_factual', 'insufficient_context')

L2B_RECHECK_WORKERS = 4

L2B_CONTEXT = threading.local()

L2B_RECHECK_SYSTEM = "你是独立的事实矛盾复核员。不要沿用首轮结论，只依据源材料和 PPT 原页重新判断。"

L2B_RECHECK_USER = (
    """源材料（全文）：
<<<SOURCE
{source}
SOURCE>>>

源材料中与该陈述的数字相关的段落（按数字检索，便于定位；可能为空）：
{passages}

该陈述所在的 PPT 页面全文：
<<<PAGE
{page}
PAGE>>>

待复核陈述：{claim}

首轮认为它与源材料矛盾。请按顺序独立判断：
1. claim_type：这句话在 PPT 里是什么？
   fact = 对现状、事实、数据的陈述；凡是在说「源材料里有什么、没有什么、数据怎么来的」的话（如“源材料未提供百分比”），也是 fact；
   goal_or_plan = 目标、计划、建议、方案设计、里程碑、“将要/应当/拟”；
   quoted_view = PPT 引用后加以反驳或分析的观点、误区、他人原话；
   self_note = 仅限 PPT 对自身制作方式的说明：已隐去人名、图为示意、数字已取整、内部资料不外传等；
   other = 标题、口号、提问等。
2. same_subject：源材料里与它对照的内容，是否针对同一对象、同一指标、同一时间范围、同一统计口径？
   分项与总计、某一项活动与全部活动、不同年份或时段、不同范围的统计，都不是同一口径。
3. supported_somewhere：源材料中是否有任何一处（任意一份文件、任意段落）与这句话一致或能支持它？
   换一种说法描述同一件事也算支持。但必须能在源材料里找到支持它的原文；找不到原文就是 false。
4. source_conflict：源材料不同位置是否对这件事本身给出了不一致的说法？
5. label：
   - contradict：
     · claim_type=fact：same_subject=true、supported_somewhere=false，且源材料明确给出了不能与它同时成立的说法；
     · 数字写成别的值：PPT 与源材料说的是同一对象、同一指标的同一个数（包括带「超过/约/不少于/近」等限定词的数），
       但 PPT 写的数值与源材料不同（例如源材料“超过 1,400 家”，PPT 写“超过 1,040 家”），一律判 contradict，
       不要用“超过 1,400 也就超过 1,040、两者能同时成立”之类的推理放过；
       只有取整或约数（如 1,437 写成“约 1,400”、9.8% 写成“近 10%”）不算；
     · claim_type=goal_or_plan：方案或计划违反了源材料明确写出的规则、要求、权限或约束（只是与现状不同不算）；
   - support：源材料有一处支持它（包括源材料内部不一致、PPT 与其中一处一致的情况）；
   - unsupported_factual：源材料没有谈到这件事；
   - insufficient_context：凭现有材料判断不了。
6. evidence：逐字摘录源材料原文（保持原文语言，不要翻译、不要改写、不要概括，不超过 120 字）：
   label 为 contradict 时摘录与之冲突的原文（不要摘录陈述本身）；为 support 时摘录支持它的原文；其余情况留空。
只输出 JSON：
"""
    '{{"claim_type":"fact","same_subject":true,"supported_somewhere":false,'
    '"source_conflict":false,"label":"contradict","evidence":"……","reason":"……"}}'
)


def _l2b_norm(text):
    return re.sub(r'[\s\u3000"“”‘’\'`*]+', '', str(text or '')).lower()


def _l2b_numbers(text):
    return sorted({x.strip('.,') for x in re.findall(r'\d[\d,.]*%?', text or '') if len(x.strip('.,%')) >= 2})


def l2b_related_passages(claim, source, limit=6, width=160):
    spans = []
    for num in _l2b_numbers(claim):
        for m in re.finditer(r'(?<![\d.])' + re.escape(num) + r'(?![\d])', source):
            spans.append((max(0, m.start() - width), min(len(source), m.end() + width)))
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return ['…' + re.sub(r'\s+', ' ', source[a:b]) + '…' for a, b in merged[:limit]]


def l2b_page_text(state, locator, limit=1500):
    try:
        idx = int((locator or {}).get('slide'))
    except (TypeError, ValueError):
        return '（未取到页面）'
    for sl in (state or {}).get('slides', []):
        if int(sl.get('slide_index', -1)) == idx:
            body = ' | '.join((sh.get('text') or '').strip()
                              for sh in sl.get('shapes', []) if (sh.get('text') or '').strip())
            notes = (sl.get('notes') or '').strip()
            text = re.sub(r'\s+', ' ', body) + (f' [演讲者备注] {re.sub(chr(92) + "s+", " ", notes)}' if notes else '')
            return text[:limit] or '（该页无文字）'
    return '（未取到页面）'


def l2b_evidence_check(evidence, claim, source):
    """Conflicting evidence must quote the source and must not be the claim itself."""
    ev, cl, src = _l2b_norm(evidence), _l2b_norm(claim), _l2b_norm(source)
    if len(ev) < 8:
        return 'evidence_missing'
    if len(cl) >= 8 and cl in ev:
        return 'evidence_is_the_claim'
    parts = [p for p in re.split(r'…|\.\.\.|……', str(evidence or '')) if len(_l2b_norm(p)) >= 8]
    if not parts or not any(_l2b_norm(p) in src for p in parts):
        return 'evidence_not_verbatim_in_source'
    return None


def l2b_support_check(evidence, source):
    """A claimed supporting quote must be verbatim in the source."""
    ev, src = _l2b_norm(evidence), _l2b_norm(source)
    if len(ev) < 8:
        return 'support_evidence_missing'
    parts = [p for p in re.split(r'…|\.\.\.|……', str(evidence or '')) if len(_l2b_norm(p)) >= 8]
    if not parts or not any(_l2b_norm(p) in src for p in parts):
        return 'support_evidence_not_verbatim'
    return None


def derive_l2b_label(data, claim, source, initial_evidence=''):
    """Mechanical label from the recheck answers; returns (label, evidence_check)."""
    kind = data['claim_type']
    # A heading can contain a factual error. Only resolve this inconsistent
    # classification when the existing review explicitly establishes a conflict.
    # Quoted views and self-notes retain their exemption; no new inference/call.
    if (kind == 'other' and data['label'] == 'contradict'
            and data['same_subject'] is True
            and data['supported_somewhere'] is False
            and data['source_conflict'] is False):
        why = l2b_evidence_check(data.get('evidence'), claim, source)
        return ('insufficient_context', why) if why else ('contradict', None)
    if kind not in ('fact', 'goal_or_plan'):
        return 'not_scored', None
    if data['supported_somewhere'] or data['label'] == 'support':
        why = l2b_support_check(data.get('evidence'), source)
        if why is None:
            return 'support', None
        # v10.7.2: an unquotable "support" is not scored either way. The 1.1 fallback that revived


        return 'insufficient_context', why
    if not data['same_subject']:
        return ('unsupported_factual' if kind == 'fact' else 'not_scored'), None
    if data['label'] == 'contradict':
        why = l2b_evidence_check(data.get('evidence'), claim, source)
        return ('insufficient_context', why) if why else ('contradict', None)
    if kind == 'goal_or_plan':
        return 'not_scored', None
    return data['label'], None


def contradiction_recheck(semantic):
    from core.providers import Request, extract_json

    def review(provider, source, result):
        state = getattr(L2B_CONTEXT, 'state', None)
        full = getattr(L2B_CONTEXT, 'source_full', None) or source
        todo = [c for c in result.claims if c.label == semantic.CONTRADICT]

        def one(claim):
            passages = l2b_related_passages(claim.text, full)
            req = Request(system=L2B_RECHECK_SYSTEM,
                          user=L2B_RECHECK_USER.format(
                              source=full[:L2B_RECHECK_SOURCE_MAX], claim=claim.text,
                              page=l2b_page_text(state, claim.locator),
                              passages='\n'.join(f'- {p}' for p in passages) or '（无）'),
                          max_tokens=2000,
                          tags={'layer': 'l2b', 'stage': 'contradiction_recheck',
                                'prompt_version': L2B_RECHECK_VERSION})
            return claim, extract_json(provider.complete(req)), len(passages)

        complete = True
        if not todo:
            return complete
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(L2B_RECHECK_WORKERS, len(todo))) as pool:
            answers = list(pool.map(one, todo))
        for claim, data, n_passages in answers:
            initial_evidence = claim.evidence
            ok = (
                isinstance(data, dict) and data.get('claim_type') in L2B_CLAIM_TYPES
                and data.get('label') in L2B_RECHECK_LABELS
                and all(isinstance(data.get(k), bool)
                        for k in ('same_subject', 'supported_somewhere', 'source_conflict'))
            )
            if not ok:
                complete = False
                result.errors.append('矛盾复核（v10.7）未返回有效结构')
                claim.contradiction_review = {'reviewed': False, 'policy': L2B_RECHECK_VERSION}
                continue
            label, why = derive_l2b_label(data, claim.text, full, initial_evidence)
            claim.label = label
            claim.evidence = str(data.get('evidence') or claim.evidence)[:300]
            claim.contradiction_review = {
                'reviewed': True, 'policy': L2B_RECHECK_VERSION,
                'label_policy': L2B_LABEL_POLICY, 'confirmed': label == semantic.CONTRADICT,
                'review_label': label, 'model_label': data['label'], 'claim_type': data['claim_type'],
                'same_subject': data['same_subject'], 'supported_somewhere': data['supported_somewhere'],
                'source_conflict': data['source_conflict'], 'evidence_check': why,
                'related_passages': n_passages, 'reason': str(data.get('reason') or '')[:200],
                'source_chars_sent': min(len(full), L2B_RECHECK_SOURCE_MAX), 'source_chars_total': len(full),
                'initial_evidence': str(initial_evidence or '')[:300],
                'evidence': claim.evidence}
        return complete
    return review

L2B_LABEL_POLICY = 'l2b-label-2-heading-factual-conflict'
