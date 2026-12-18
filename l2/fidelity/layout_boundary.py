"""Physical layout belongs outside L2; support pages are not defect locations."""
import copy
import re

VERSION = 'l2-layout-boundary-1'
_LAYOUT = re.compile(
    r'排版|文字重叠|文本重叠|文字溢出|文本溢出|遮挡|压在|叠在|错位|'
    r'对齐|间距|行距|字号|字体大小|字体过小|裁切|裁剪|出界|'
    r'(?:文字|文本|标题|正文|图形|元素).{0,12}(?:重叠|溢出|错位|遮挡)|'
    r'(?:text|textbox).{0,20}(?:overlap|overflow|clipp)', re.I)
_CONTENT = re.compile(
    r'缺少|缺失|遗漏|未提供|未包含|没有.{0,8}(?:图表|章节|内容|数据|总结)|'
    r'矛盾|计算错误|数值错误|口径|事实错误|未覆盖|missing|incorrect|contradict', re.I)
_PAGE = re.compile(r'第\s*(\d+)\s*页|\b[Pp]\s*(\d+)\b')


def layout_only(text):
    return bool(_LAYOUT.search(text or '')) and not _CONTENT.search(text or '')


def has_layout(text):
    return bool(_LAYOUT.search(text or ''))


def gap_text(evidence):
    # Legacy evidence joins delivery evidence and the actual shortfall.
    match = re.search(r'[（(]缺口[：:](.*)', evidence or '', re.S)
    return match.group(1).rstrip('）)') if match else ''


def defect_pages(gap, explicit, valid_pages):
    pages = {int(value) for value in (explicit or [])
             if isinstance(value, int) and not isinstance(value, bool)}
    if not pages:
        pages = {int(a or b) for a, b in _PAGE.findall(gap or '')}
    return sorted(pages & set(valid_pages))


def _apply_gap_boundary(item, gap, valid_pages, meta):
    clauses = [value.strip() for value in re.split(r'[。；;\n]+', gap) if value.strip()]
    visual = [value for value in clauses if layout_only(value)]
    remaining = [value for value in clauses if not layout_only(value)]
    mixed_clause = any(_LAYOUT.search(value) and _CONTENT.search(value) for value in clauses)
    if not (visual or mixed_clause):
        item['gap'] = gap
        return
    meta['excluded_layout'] = visual
    meta['excluded_layout_pages'] = defect_pages(gap, item.get('defect_slides'), valid_pages)
    meta['routed_layer'] = 'L1/L3'
    if not remaining:
        item.update(verdict='met', score_5=5.0, gap='')
        item['evidence'] = str(item.get('evidence') or '').partition('（缺口：')[0]
        meta['boundary_status'] = 'layout_only_removed'
    else:
        # A shared model score cannot be apportioned reliably. Preserve the
        # substantive gap for review without charging an unknown layout part.
        item.update(verdict='not_verifiable', score_5=None, gap='；'.join(remaining))
        meta['boundary_status'] = 'mixed_gap_requires_review'


def normalise_observation(item, valid_pages, requirement_text=''):
    item = copy.deepcopy(item)
    gap = str(item.get('gap') or gap_text(item.get('evidence', ''))).strip()
    coverage = sorted({int(value) for value in item.get('slides', [])
                       if str(value).isdigit() and int(value) in valid_pages})
    meta = dict(coverage_pages=coverage, defect_pages=[], excluded_layout=[],
                excluded_layout_pages=[],
                boundary_version=VERSION, original_verdict=item.get('verdict'),
                original_score_5=item.get('score_5'))
    if (layout_only(requirement_text)
            and not re.search(r'包含|覆盖|章节|图表|数据|总结|include|cover', requirement_text, re.I)):
        item.update(verdict='not_verifiable', score_5=None)
        meta.update(boundary_status='layout_requirement_outside_l2',
                    excluded_layout=[gap or requirement_text])
        item['_boundary'] = meta
        return item
    _apply_gap_boundary(item, gap, valid_pages, meta)
    if item.get('verdict') in ('partial', 'unmet'):
        meta['defect_pages'] = defect_pages(gap, item.get('defect_slides'), valid_pages)
    meta.setdefault('boundary_status', 'unchanged')
    item['_boundary'] = meta
    return item


def annotate_requirement(target, metadata):
    target.measurement.update(
        coverage_pages=sorted({p for item in metadata for p in item['coverage_pages']}),
        defect_pages=sorted({p for item in metadata for p in item['defect_pages']}),
        boundary_observations=metadata,
        boundary_version=VERSION)


def requirement_defect_pages(requirement, slide_count):
    measurement = requirement.get('measurement') or {}
    if 'defect_pages' in measurement:
        return defect_pages('', measurement['defect_pages'], range(1, slide_count + 1))
    # Legacy coverage arrays must never be treated as defect locations.
    return defect_pages(gap_text(requirement.get('evidence', '')),
                        requirement.get('defect_slides'), range(1, slide_count + 1))

import sys as _boundary_sys
from . import layout_boundary_extension as _boundary_extension
_boundary_extension.install(_boundary_sys.modules[__name__])

from . import style_layout_boundary as _style_layout_policy
_style_layout_policy.install(_boundary_sys.modules[__name__])
