"""Extend admitted L2 ownership with conservative, evidence-backed physical-gap review."""
import copy
import re
VERSION = 'l2-layout-boundary-2-complete-observation'
_PHYSICAL = re.compile(
    r'(?:标题|文字|文本|正文|方块|流程|元素|图形).*(?:严重重叠|相互重叠|压住|遮挡|溢出|裁切)'
    r'|(?:严重|相互)重叠|(?:text|title|textbox).*(?:overlap|clipp|overflow)',
    re.I,
)
_COVERED = re.compile(
    r'(?:均|全部|完整|充分).{0,6}(?:在场|覆盖|呈现|提供|包含|满足)'
    r'|(?:all|fully).{0,24}(?:covered|present|provided|satisfied)',
    re.I,
)
_SUBSTANTIVE = re.compile(
    r'不充分|不完整|不深入|分析不足|解释不足|未说明|未解释|未分析|未体现'
    r'|需要.{0,6}(?:深化|补充)|缺乏|不符|偏离|insufficient|incomplete|not addressed',
    re.I,
)
_EFFECT = re.compile(
    r'^(?:该页|此处|因此|导致|使得|因果链条|的|其|\s)*(?:阅读性|可读性|辨识度|文字辨认|阅读|识别)'
    r'.{0,12}(?:受损|困难|降低|不清|影响)$'
)
_READABILITY = re.compile(r'可读|清晰可见|易读|无遮挡|不重叠|阅读性|readab|legib', re.I)


def _retain_reason(boundary, item, gap, evidence, requirement_text):
    if boundary._CONTENT.search(gap) or _SUBSTANTIVE.search(gap):
        return 'independent_content_gap'
    clauses = [x.strip(' ，,') for x in re.split(r'[。；;\n]+', gap) if x.strip(' ，,')]
    if any(not (_PHYSICAL.search(x) or _EFFECT.fullmatch(x)) for x in clauses):
        return 'unclassified_gap_clause'
    if (item.get('truncated') or item.get('gap_truncated')
            or item.get('evidence_truncated') or re.search(r'\.\.\.|…', gap + evidence)):
        return 'incomplete_observation'
    if _READABILITY.search(requirement_text):
        return 'explicit_readability_requirement'
    if not _COVERED.search(evidence):
        return 'coverage_not_explicitly_established'
    return None


def install(boundary):
    if getattr(boundary, '_complete_observation_installed', False):
        return
    original = boundary.normalise_observation

    def normalise(item, valid_pages, requirement_text=''):
        cleaned = original(item, valid_pages, requirement_text)
        # Previously admitted routes are preserved; this extension covers their missed physical observations.
        if cleaned['_boundary']['boundary_status'] != 'unchanged':
            return cleaned
        gap = str(item.get('gap') or boundary.gap_text(item.get('evidence', ''))).strip()
        if not _PHYSICAL.search(gap):
            return cleaned
        audit = cleaned['_boundary']
        audit.update(extension_version=VERSION, original_observation=copy.deepcopy(item))
        evidence = str(item.get('evidence') or '').partition('（缺口：')[0]
        reason = _retain_reason(boundary, item, gap, evidence, requirement_text)
        if reason is not None:
            audit.update(extension_decision='retain_for_review', review_reason=reason)
            return cleaned
        cleaned.update(verdict='met', score_5=5.0, gap='', evidence=evidence)
        excluded_pages = boundary.defect_pages(gap, item.get('defect_slides'), valid_pages)
        audit.update(
            boundary_status='layout_only_removed',
            extension_decision='withdraw_physical_only_gap',
            defect_pages=[],
            excluded_layout=[gap],
            excluded_layout_pages=excluded_pages,
            routed_layer='L1/L3',
        )
        return cleaned

    boundary.normalise_observation = normalise
    boundary._complete_observation_installed = True
