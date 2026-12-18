"""Physical-only style consequences; uncertain and independent gaps are retained."""
import copy
import re
VERSION = 'style-layout-ownership-1'
PHYSICAL = re.compile(r'(?:文字|文本|标题|英文|字样|该行|这行|“[^”]+”|「[^」]+」).{0,150}(?:叠压|重叠|截断|遮挡|裁切)')
CONTENT = re.compile(r'缺少|缺失|未提供|未体现|不符|偏离|文字量|大段|字数|要点|不足|过于|不够|未说明|未覆盖|没有|不完整|不充分|不深入')
STYLE = re.compile(r'风格|视觉观感')
COVER = re.compile(r'整体.{0,12}(?:呈现|符合|满足)|风格.{0,8}(?:符合|满足)')
EFFECT = re.compile(r'^(?:因此|从而)?破坏了?.{0,15}(?:视觉风格|观感|整洁度|简洁性)$')
EXPLICIT = re.compile(r'可读|清晰可见|易读|无遮挡|不重叠|字号|字体|字数|要点|readab|legib', re.I)


def clauses(text):
    result, buf, depth = [], [], 0
    for char in text:
        if char in '“「（(':
            depth += 1
        if char in '”」）)':
            depth = max(0, depth-1)
        if char in '，,；;。\n' and not depth:
            if ''.join(buf).strip():
                result.append(''.join(buf).strip())
            buf = []
        else:
            buf.append(char)
    if ''.join(buf).strip():
        result.append(''.join(buf).strip())
    return result


def normalise(item, requirement):
    out = copy.deepcopy(item)
    if item.get('verdict') not in ('partial', 'unmet'):
        return out
    gap, evidence = str(item.get('gap', '')), str(item.get('evidence', ''))
    if not STYLE.search(requirement) or EXPLICIT.search(requirement):
        return out
    if CONTENT.search(gap) or not COVER.search(evidence):
        return out
    if any(item.get(k) for k in ('truncated', 'gap_truncated', 'evidence_truncated')):
        return out
    # Ellipses inside quoted slide text are literal text; outside quotes they
    # can indicate an incomplete observation and must not license withdrawal.
    unquoted = re.sub(r'“[^”]*”|「[^」]*」', '', gap + evidence)
    if re.search(r'\.\.\.|…', unquoted):
        return out
    parts = clauses(gap)
    if not parts or not any(PHYSICAL.search(x) for x in parts):
        return out
    if not all(PHYSICAL.search(x) or EFFECT.fullmatch(x) for x in parts):
        return out
    out.update(verdict='met', score_5=5.0, gap='')
    out['style_layout_audit'] = dict(version=VERSION, original=copy.deepcopy(item),
        decision='physical_only_gap', routed_layer='L1/L3')
    return out


def install(boundary):
    if getattr(boundary, '_style_layout_installed', False):
        return
    original = boundary.normalise_observation
    def wrapped(item, valid_pages, requirement_text=''):
        cleaned = original(item, valid_pages, requirement_text)
        if cleaned['_boundary']['boundary_status'] != 'unchanged':
            return cleaned
        candidate = normalise(item, requirement_text)
        audit = candidate.get('style_layout_audit')
        if not audit:
            return cleaned
        cleaned.update(verdict='met', score_5=5.0, gap='')
        cleaned['_boundary'].update(boundary_status='layout_only_removed',
            style_layout_audit=audit, defect_pages=[], excluded_layout=[item['gap']],
            excluded_layout_pages=boundary.defect_pages(item['gap'], item.get('defect_slides'), valid_pages),
            routed_layer='L1/L3')
        return cleaned
    boundary.normalise_observation = wrapped
    boundary._style_layout_installed = True
