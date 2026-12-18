"""Standalone HTML report.

Two rules shape this file. First, every number shown carries how it was obtained:
a pixel measurement and a structural proxy standing in for an uninstalled model
look identical as bare floats, and conflating them is how a fallback quietly
becomes a finding. Second, a measurement is never presented as a score unless it
actually entered the composite - the evidence tables are explicitly labelled as
not scored.

Slide renders are embedded as data URLs so the single file can be downloaded or
emailed without an assets directory following it around.
"""

from __future__ import annotations

import base64
import html
import io
import math
import os
import re
from pathlib import Path

from .labels import (
    L1_CHECK_LABELS, L1_EN, l1_check_name, l1_finding_name,
    l2_finding_name, l2_module_name,
    l2_not_applicable_reason, l2_part_name, l2_part_status_name,
    l2_request_source_verdict_name, l2_role_name,
    l3_dim_name, l3_profile_name, l3_reason_code, l3_reason_codes,
    l3_role_name, l3_style_tags,
    whitespace_label_name, whitespace_page_type_name, whitespace_reason_name,
    dedup_note as _dedup_note,
)

CATEGORY_LABELS = {
    "geometry": "几何 / 版面",
    "content": "内容完整性",
    "antigaming": "反作弊",
    "pending": "待实现",
    "style": "样式 / 可读性",
    "structure": "结构",
    "image": "图像",
    "other": "其他",
}


L1_LEVEL_LABELS = {
    "fatal": ("致命项", "未通过说明这份文件不可用，总分降入不合格区间"),
    "blocker": ("高优先级", "按问题严重程度连续扣分，不封顶、不单独否决"),
    "must": ("重要项", "未通过会降低 L1 得分"),
    "should": ("建议项", "用于提示可继续优化的部分"),
}

def _e(value) -> str:
    return html.escape("" if value is None else str(value))


def _fmt(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return f"{value:.{digits}f}"
    return str(value)


def _tone(score: float | None, maximum: float = 100.0) -> str:
    if score is None:
        return "#95a5a6"
    ratio = score / maximum
    if ratio >= 0.8:
        return "#2ecc71"
    if ratio >= 0.6:
        return "#f39c12"
    return "#e74c3c"


def _image_data_url(path: str) -> str | None:
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def _thumbnail_data_url(path: str, max_width: int = 720) -> str | None:
    """Embed a readable comparison image without duplicating full-size PNG bytes."""
    try:
        from PIL import Image
        with Image.open(path) as source:
            image = source.convert("RGB")
            if image.width > max_width:
                height = max(1, round(image.height * max_width / image.width))
                image = image.resize(
                    (max_width, height), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
        raw = output.getvalue()
    except (ImportError, OSError, ValueError):
        return _image_data_url(path)
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


# ---------------------------------------------------------------- score section

def _l1_score_flow_hint(result: dict) -> str:
    flow = ((result.get("score") or {}).get("l1_score_flow")) or {}
    if not flow:
        return ""
    return (
        '<div class="hint">L1 分数流：原始 CSR '
        f'<b>{_fmt(flow.get("raw_deterministic_csr"), 4)}</b> → 去重后 '
        f'<b>{_fmt(flow.get("after_dedup_csr"), 4)}</b> → 模型复核后 '
        f'<b>{_fmt(flow.get("after_judge_csr"), 4)}</b>；总分 '
        f'{_fmt(flow.get("total_before_dedup"))} → '
        f'{_fmt(flow.get("total_before_judge"))} → '
        f'{_fmt(flow.get("total_after_judge"))}</div>'
    )


def _csr_rows(result: dict, lang="zh") -> str:
    report = ((result.get("score") or {}).get("csr_report")) or {}
    by_cat = report.get("csr_by_category") or {}
    rows = []
    for key, value in by_cat.items():
        percent = max(0.0, min(100.0, value * 100))
        rows.append(
            f'<div class="score-row"><div class="score-label">'
            f'{_e(key.capitalize() if lang == "en" else CATEGORY_LABELS.get(key, key))}</div>'
            f'<div class="score-bar-wrap"><div class="score-bar" '
            f'style="width:{percent:.1f}%;background:{_tone(percent)}"></div></div>'
            f'<div class="score-val">{percent:.1f}</div></div>'
        )
    facts = [
        ("关键项得分", report.get("blocker_satisfied_rate"), "ratio"),
        ("重要项得分", report.get("must_satisfied_rate"), "ratio"),
        ("建议项得分", report.get("should_satisfied_rate"), "ratio"),
        ("参与评分", report.get("constraints_counted"), "count"),
        ("未评估", report.get("constraints_na"), "count"),
        ("近似检查占比", report.get("degraded_ratio"), "ratio"),
    ]
    chips = []
    english = ("Critical", "Required", "Recommended", "Measured", "Not assessed", "Approximate")
    for label, (name, value, kind) in zip(english, facts):
        if value is None:
            continue
        if lang == "en":
            name = label
        shown = f"{value:.1%}" if kind == "ratio" else str(int(value))
        chips.append(f'<span class="chip">{_e(name)} <b>{_e(shown)}</b></span>')
    return "".join(rows) + (
        f'<div class="chips">{"".join(chips)}</div>' if chips else "")


# ------------------------------------------------------------------- L1 section

def _offender_text(evidence: dict) -> str:
    offenders = (evidence.get("offenders") or evidence.get("violations")
                 or evidence.get("pairs") or [])
    positions = []
    for offender in offenders[:4]:
        if not isinstance(offender, dict):
            continue
        bits = []
        slide = offender.get("slide")
        if slide is not None:
            bits.append(f"第 {int(slide) + 1} 页")
        shape = offender.get("shape") or offender.get("shape_id")
        if shape is not None:
            bits.append(f"元素 {shape}")
        if offender.get("text"):
            bits.append(f"文字“{str(offender['text'])[:30]}”")
        if offender.get("contrast") is not None:
            bits.append(f"对比度 {_fmt(offender['contrast'], 2)}:1")
        if offender.get("size_pt") is not None:
            bits.append(f"字号 {_fmt(offender['size_pt'], 1)}pt")
        for key in ("a", "b", "name"):
            if offender.get(key) is not None:
                bits.append(f"{key}={offender[key]}")
        detail = offender.get("value") or offender.get("ratio")
        if detail is not None:
            bits.append(f"值={_fmt(detail, 3)}")
        if bits:
            positions.append(" ".join(bits))
    extra = len(offenders) - len(positions)
    text = "；".join(positions)
    if extra > 0:
        text += f"（另有 {extra} 处）"
    return text


def _issue_pages(evidence: dict) -> list[int]:
    """0-based slide indices that carry an offender, in first-seen order."""
    pages = []
    seen = set()
    for item in _iter_offenders(evidence or {}):
        try:
            slide = int(item.get("slide"))
        except (TypeError, ValueError):
            continue
        if slide < 0 or slide in seen:
            continue
        seen.add(slide)
        pages.append(slide)
    return pages


def _page_chips(pages: list[int], *, label: str = "问题页") -> str:
    if not pages:
        return ""
    shown = pages[:16]
    chips = "".join(
        f'<a class="page-chip" href="#slide-{n + 1}">{n + 1}</a>'
        for n in shown
    )
    extra = (f'<span class="page-chip more">+{len(pages) - 16}</span>'
             if len(pages) > 16 else "")
    return (f'<div class="l1-pages">{_e(label)} {chips}{extra}</div>')


def _l1_geometry_summary(checker: str, passed: bool, evidence: dict) -> str | None:
    count = len(evidence.get("offenders") or [])
    if checker == "no_overflow":
        if passed:
            return ("未发现文字纵向溢出或丢行。横向越过不可见文本框边界"
                    "本身不计分；越卡片、碰撞和越画布由对应检查负责。")
        return (f"当前渲染结果中有 {count} 个文本框存在文字纵向溢出，"
                "可能发生裁切或丢行，需要调整框高度、字号或内容。")
    if checker == "within_canvas":
        if passed:
            return "所有页面元素均位于画布范围内。"
        return f"发现 {count} 个元素超出页面边界；本项会按严重程度连续扣分。"
    if checker == "no_overlap":
        if passed:
            return "检测到的边框重叠没有压到实际文字，不影响阅读。"
        return f"发现 {count} 处文字内容互相遮挡，需要调整元素位置或尺寸。"
    if checker == "no_hidden_text":
        if passed:
            return "未发现被后绘制色块或图片完全覆盖的文字。"
        return f"发现 {count} 处隐藏文字；不影响当前阅读，但建议清理源文件中的残留图层。"
    return None


def _l1_content_summary(checker: str, passed: bool, evidence: dict) -> str | None:
    if checker == "no_placeholder_text":
        fallback = evidence.get("fallback_slides") or []
        if fallback:
            pages = "、".join(str(int(item["slide"]) + 1) for item in fallback)
            return (f"第 {pages} 页的原始内容被生成流程替换成了兜底说明，"
                    "这些页没有交付任何内容，按整页失效计分。")
        if not passed:
            return "发现未替换的模板占位文字。"
        return "未发现模板占位文字或未替换的示例内容。"
    if checker == "no_empty_textbox":
        return "所有文本框都包含实际内容。"
    if checker == "editable_ratio":
        ratio = evidence.get("editable_slide_ratio")
        if isinstance(ratio, (int, float)):
            return f"{ratio:.0%} 的页面保留了可编辑文字或对象。"
        return None
    if checker == "no_empty_slide":
        return "每一页都包含实际内容。"
    return None


def _l1_style_summary(checker: str, evidence: dict) -> str | None:
    if checker == "min_font_size":
        hard = int(evidence.get("hard_violations") or 0)
        soft = int(evidence.get("soft_violations") or 0)
        hard_pt = evidence.get("hard_pt")
        if hard:
            floor = f"{_fmt(hard_pt, 1)}pt" if hard_pt is not None else "硬性下限"
            return f"发现 {hard} 处文字低于 {floor}，需要优先放大。"
        if soft:
            return (
                f"没有文字低于硬性下限；但有 {soft} 处小于建议字号 12pt，"
                "投屏阅读时可能偏小。"
            )
        return "所有可核验文字均达到建议字号。"
    if checker == "min_contrast":
        soft = len(evidence.get("offenders") or [])
        hard = evidence.get("hard_violations") or 0
        if hard:
            return f"发现 {hard} 处严重低对比文字，需要优先修复。"
        if soft:
            return f"整体通过；发现 {soft} 处轻微低对比文字，建议结合页面预览确认。"
        return "文字与背景的对比度均达到要求。"
    return None


def _l1_summary(check: dict) -> str:
    if check.get("status") == "na":
        return "本项没有获得可用测量，因此未参与计分；不能据此判断为通过或未通过。"
    checker = check.get("checker") or ""
    evidence = check.get("evidence") or {}
    passed = bool(check.get("passed"))
    summary = (
        _l1_geometry_summary(checker, passed, evidence)
        or _l1_content_summary(checker, passed, evidence)
        or _l1_style_summary(checker, evidence)
    )
    if summary is not None:
        return summary
    return check.get("message") or "检查已完成。"


def _l1_tone(check: dict) -> tuple[str, str]:
    passed = check.get("passed")
    status = check.get("status")
    score = check.get("score")
    if status not in ("ok", "degraded"):
        return "未评估", "muted"
    if not passed:
        return "未通过", "fail"
    if isinstance(score, (int, float)) and score < 1:
        return "通过，有提示", "notice"
    return "通过", "pass"


def _l1_item_fields(check: dict, tone: str, dedup: str, en: bool):
    checker = check.get("checker")
    if en:
        title = L1_EN.get(checker, checker or "Check")
        mark = {"fail": "Issue", "pass": "Pass", "notice": "Review", "muted": "Not applicable"}[tone]
        level, level_tip = check.get("level") or "", ""
        category = (check.get("category") or "").capitalize()
        summary = "Deduplicated findings are counted once." if dedup else ""
        return title, "", mark, level, level_tip, category, summary
    mark, _ = _l1_tone(check)
    title, purpose = L1_CHECK_LABELS.get(checker, (checker or "未命名检查", "基础质量检查"))
    level, level_tip = L1_LEVEL_LABELS.get(check.get("level"), (check.get("level") or "未分级", ""))
    category = CATEGORY_LABELS.get(check.get("category"), check.get("category"))
    return title, purpose, mark, level, level_tip, category, _l1_summary(check)


def _l1_item_html(check: dict, lang: str = "zh") -> str:
    _, tone = _l1_tone(check)
    checker = check.get("checker")
    evidence = check.get("evidence") or {}
    detail = _offender_text(evidence)
    score = check.get("score")
    score_text = "—" if score is None or tone == "muted" else f"{score * 100:.1f}%"
    dedup = _dedup_note(evidence)
    pages = _issue_pages(evidence)
    show_pages = bool(pages) and tone in ("fail", "notice")
    en = lang == "en"
    title, purpose, mark, level, level_tip, category, summary = _l1_item_fields(check, tone, dedup, en)
    if en:
        technical = f'<div class="hint mono">{_e(checker)}</div>'
    else:
        technical = (
            '<details class="l1-tech"><summary>查看技术信息</summary>'
            f'<div><span class="mono">{_e(checker)}</span> · '
            f'原始结果：{_e(check.get("message")) or "—"}'
            + (f'<br>{_e(detail)}' if detail else "")
            + (f'<br>去重：{_e(dedup)}' if dedup else "")
            + '</div></details>'
        )
    return (
        f'<div class="l1-item {tone}">'
        '<div class="l1-head"><div>'
        f'<span class="l1-name">{_e(title)}</span>'
        f'<span class="l1-purpose">{_e(purpose)}</span></div>'
        f'<span class="l1-status">{_e(mark)}</span></div>'
        '<div class="l1-meta">'
        f'<span>{_e(category)}</span>'
        f'<span title="{_e(level_tip)}">{_e(level)}</span>'
        f'<span>{"Weight" if en else "权重"} {_fmt(check.get("weight"), 1)}</span>'
        f'<span>{"Score" if en else "得分"} {_e(score_text)}</span>'
        '</div>'
        f'<div class="l1-conclusion">{_e(summary)}</div>'
        f'{_page_chips(pages, label="Slides" if en else "问题页") if show_pages else ""}'
        f'{technical}</div>'
    )


_CATEGORY_ORDER = (
    "geometry", "content", "style", "image", "antigaming", "structure",
    "pending", "other",
)


_L1_HIDDEN_CHECKERS = frozenset({"whitespace_service"})


def _visible_l1_checks(checks: list[dict]) -> list[dict]:
    return [c for c in checks if c.get("checker") not in _L1_HIDDEN_CHECKERS]


def _visible_worst(row: dict) -> tuple[str | None, float | None]:
    """Lowest per-page checker that is still shown as an L1 problem."""
    ranked = []
    for name, value in (row.get("checker_scores") or {}).items():
        if name in _L1_HIDDEN_CHECKERS or not isinstance(value, (int, float)):
            continue
        ranked.append((name, float(value)))
    if not ranked:
        return None, None
    name, value = min(ranked, key=lambda item: (item[1], item[0]))
    return name, value


def _l1_group_open(items: list[dict], *, any_fail: bool) -> bool:
    if not any_fail:
        return True
    return any(_l1_tone(item)[1] in ("fail", "notice") for item in items)



def _l1_table_overview(checks: list[dict]) -> tuple[str, bool]:
    counted = [c for c in checks if c.get("status") in ("ok", "degraded")]
    passed_count = sum(1 for c in counted if c.get("passed"))
    failed_count = sum(1 for c in counted if not c.get("passed"))
    notices = sum(
        1 for c in counted
        if c.get("passed") and isinstance(c.get("score"), (int, float))
        and c.get("score") < 1
    )
    if failed_count:
        overview = (
            f'<div class="warn-box">共检查 {len(counted)} 项：'
            f'<b>{failed_count} 项未通过</b>、{passed_count} 项通过。'
            '未通过项已排在最前面；相同类别已归组，可点击收起。</div>'
        )
    elif notices:
        overview = (
            f'<div class="ok-box">共检查 {len(counted)} 项，全部达到通过条件；'
            f'其中 <b>{notices} 项有轻微提示</b>，可结合页面预览确认。</div>'
        )
    else:
        overview = f'<div class="ok-box">共检查 {len(counted)} 项，全部通过。</div>'
    return overview, failed_count > 0



def _l1_group_details(category: str, items: list[dict], *, any_fail: bool, lang: str) -> str:
    label = CATEGORY_LABELS.get(category, category or "其他")
    fail_n = sum(1 for item in items if _l1_tone(item)[1] == "fail")
    notice_n = sum(1 for item in items if _l1_tone(item)[1] == "notice")
    bits = [f"{len(items)} 项"]
    if fail_n:
        bits.append(f"{fail_n} 项未通过")
    if notice_n:
        bits.append(f"{notice_n} 项有提示")
    if lang == "en":
        label = (category or "Other").replace("_", " ").capitalize()
        bits = [f"{len(items)} checks", f"{fail_n} failed", f"{notice_n} for review"]
    open_attr = " open" if _l1_group_open(items, any_fail=any_fail) else ""
    return (
        f'<details class="l1-group"{open_attr}>'
        f'<summary><span class="l1-group-name">{_e(label)}</span>'
        f'<span class="l1-group-count">{" · ".join(bits)}</span></summary>'
        f'<div class="l1-grid">{"".join(_l1_item_html(item, lang) for item in items)}'
        '</div></details>'
    )



def _grouped_l1_table(result: dict, lang: str) -> str:
    checks = _visible_l1_checks((result.get("l1") or {}).get("checks") or [])
    if not checks:
        empty_msg = "No checks available." if lang == "en" else "未运行 L1 约束。"
        return f'<div class="empty">{empty_msg}</div>'

    overview, any_fail = _l1_table_overview(checks)
    if lang == "en":
        measured = [c for c in checks if c.get("status") in ("ok", "degraded")]
        failed = sum(not c.get("passed") for c in measured)
        overview = (f'<div class="{"warn-box" if any_fail else "ok-box"}">{len(measured)} assessed · '
                    f'<b>{failed} failed</b> · {len(measured) - failed} passed</div>')
    ordered = sorted(checks, key=lambda c: (c.get("passed") is not False,
                                            c.get("score") or 0))
    grouped: dict[str, list[dict]] = {}
    for check in ordered:
        grouped.setdefault(check.get("category") or "other", []).append(check)

    def group_rank(category: str) -> tuple[int, int]:
        items = grouped[category]
        has_issue = 0 if _l1_group_open(items, any_fail=True) else 1
        order = (_CATEGORY_ORDER.index(category)
                 if category in _CATEGORY_ORDER else 99)
        return (has_issue, order)

    groups_html = [
        _l1_group_details(category, grouped[category], any_fail=any_fail, lang=lang)
        for category in sorted(grouped, key=group_rank)
    ]
    return (
        overview
        + ('<div class="l1-help">Critical and required checks use severity-based deductions.</div>'
           if lang == "en" else '<div class="l1-help">评分 v2 中关键项与重要项都按严重程度连续扣分；'
           '只有 fatal / L0 才会触发硬性降分规则。</div>')
        + '<div class="l1-groups">' + "".join(groups_html) + "</div>"
    )



def _l1_table(result: dict, lang: str = "zh") -> str:
    checks = _visible_l1_checks((result.get("l1") or {}).get("checks") or [])
    groups = []
    for tone, en, zh in (("fail", "Issues", "未通过项"), ("notice", "Review", "需关注"),
                         ("pass", "Passed", "已通过"), ("muted", "Not assessed", "未评估")):
        subset = [c for c in checks if _l1_tone(c)[1] == tone]
        if not subset:
            continue
        subset.sort(key=lambda c: c.get("score") or 0)
        opened = " open" if tone in ("fail", "notice") else ""
        cards = "".join(_l1_item_html(c, lang) for c in subset)
        groups.append(
            f'<details class="l1-group {tone}"{opened}>'
            f'<summary><span class="l1-group-name">{en if lang == "en" else zh}</span>'
            f'<span class="l1-group-count">{len(subset)}</span></summary>'
            f'<div class="l1-grid">{cards}</div></details>')
    return '<div class="l1-groups">' + "".join(groups) + "</div>"


def _pct_cell(value) -> str:
    """A per-page checker score. Anything short of 1.0 has to be visible."""
    if value is None:
        return '<td style="color:#b0b7c3">—</td>'
    percent = float(value) * 100
    if percent >= 99.995:
        return '<td style="color:#8a94a6">100%</td>'
    weight = "600" if percent < 90 else "500"
    return (f'<td style="color:{_tone(percent)};font-weight:{weight}">'
            f'{percent:.1f}%</td>')


def _l1_structural_box(score_block: dict) -> str:
    structural = score_block.get("l1_structural") or {}
    if not structural.get("available"):
        return ""
    scored_l1 = (score_block.get("components_scored") or {}).get(
        "l1", structural.get("score"))
    scored_l1_text = ("待补齐检测" if scored_l1 is None
                      else f"{scored_l1 * 100:.1f}%")
    weak_pages = "、".join(
        f"第 {int(item['slide']) + 1} 页"
        for item in structural.get("weakest_pages") or []
        if item.get("slide") is not None
    )
    return (
        '<div class="ok-box">L1 采用长尾页权重：'
        f'<b>{structural.get("alpha", 0.5):.0%}</b> 全页均值 + '
        f'<b>{1 - structural.get("alpha", 0.5):.0%}</b> 最差 '
        f'{structural.get("tail_fraction", 0.2):.0%} 页面均值。'
        f'全页均值 <b>{structural.get("mean", 0) * 100:.1f}%</b>，'
        f'长尾均值 <b>{structural.get("lower_tail", 0) * 100:.1f}%</b>，'
        f'基础 L1 <b>{structural.get("score", 0) * 100:.1f}%</b>；'
        f'经 {structural.get("deficit_gain", 1):g}× 缺陷倍率后，'
        f'计分 L1 <b>{scored_l1_text}</b>'
        + (f'；长尾页面：{_e(weak_pages)}。' if weak_pages else "。")
        + '</div>'
    )


def _l1_find_focus_row(rows: list[dict]) -> tuple | None:
    focus = None
    for row in rows:
        name, value = _visible_worst(row)
        if name is None or value is None or value >= 1:
            continue
        flagged = bool(row.get("content_loss") or row.get("readability_loss"))
        key = (0 if flagged else 1, value, row.get("slide"))
        if focus is None or key < focus[0]:
            focus = (key, row, name, value)
    return focus


def _l1_lowest_slide_hint(rows: list[dict], worst_slide: object) -> str:
    lowest = None
    lowest_score = None
    for row in rows:
        name, value = _visible_worst(row)
        if name is None or value is None:
            continue
        if lowest_score is None or value < lowest_score:
            lowest, lowest_score = row.get("slide"), value
    if lowest is not None and lowest != worst_slide and lowest_score is not None:
        return (
            f'<div class="hint">全篇数值最低的是第 {int(lowest) + 1} 页'
            f'（{lowest_score * 100:.1f}%），但它只是某个'
            '比例偏低，没有被判定为内容丢失。占比类分数在元素少的页面上'
            '天然更敏感：封面上一张通栏配图，就能占掉九分之一的分母。</div>'
        )
    return ""


def _l1_focus_boxes(rows: list[dict]) -> str:
    focus = _l1_find_focus_row(rows)
    if focus is None:
        return ""
    _, row, checker, score = focus
    worst_slide = row.get("slide")
    score_text = "—" if score is None else f"{score * 100:.1f}%"
    note = ""
    if row.get("content_loss") or row.get("readability_loss"):
        note = ('该页被检查项标记为存在内容丢失，'
                '因此排在只是得分偏低的页面之前。')
    warn = (
        f'<div class="warn-box">最需要先看的是<b>第 {int(worst_slide) + 1} 页</b>，'
        f'其最低的检查项是「{_e(l1_check_name(checker))}」，得分 '
        f'<b>{_e(score_text)}</b>。{note}</div>'
    )
    return warn + _l1_lowest_slide_hint(rows, worst_slide)


def _l1_weakest_chips(report: dict, rows: list[dict]) -> str:
    weakest = report.get("weakest_slides") or []
    if len(weakest) <= 1:
        return ""
    chips = []
    for item in weakest:
        slide = item.get("slide")
        row = next((candidate for candidate in rows
                    if candidate.get("slide") == slide), None)
        name, value = _visible_worst(row or {})
        if name is None or value is None or value >= 1:
            continue
        chips.append(
            f'<span class="chip">第 {int(slide) + 1} 页 '
            f'<b>{value * 100:.0f}%</b> '
            f'{_e(l1_check_name(name))}'
            + ('<b style="color:#c0392b"> 内容丢失</b>'
               if item.get("flagged") else "")
            + '</span>'
        )
    chips_html = "".join(chips)
    if not chips_html:
        return ""
    return (f'<div class="grp-title">最需要先看的几页</div>'
            f'<div class="chips">{chips_html}</div>')


def _l1_per_slide_row(row: dict, checkers: list[str]) -> str:
    slide = row.get("slide")
    cells = [f'<td><b>{"—" if slide is None else int(slide) + 1}</b></td>',
             f'<td style="color:#8a94a6">{row.get("shapes", 0)}</td>']
    scores = row.get("checker_scores") or {}
    for name in checkers:
        cells.append(_pct_cell(scores.get(name)))
    worst, worst_score = _visible_worst(row)
    if worst_score is not None and worst_score >= 1:
        worst = None
    cells.append(f'<td>{_e(l1_check_name(worst)) if worst else "—"}</td>')
    marks = [label for name, label in
             (("content_loss", "内容丢失"), ("readability_loss", "不可读"))
             if row.get(name)]
    cells.append(f'<td style="color:#c0392b">'
                 f'{"、".join(marks) if marks else ""}</td>')
    return "<tr>" + "".join(cells) + "</tr>"


def _l1_per_slide_block(result: dict) -> str:
    """Which pages the L1 deductions landed on and their long-tail aggregate."""
    report = (result.get("l1") or {}).get("per_slide") or {}
    score_block = result.get("score") or {}
    rows = report.get("slides") or []
    if not rows:
        return '<div class="empty">未生成逐页统计。</div>'

    checkers = [name for name in (report.get("checkers") or [])
                if name not in _L1_HIDDEN_CHECKERS]
    parts = [
        _l1_structural_box(score_block),
        _l1_focus_boxes(rows),
    ]
    flagged = report.get("content_loss_slides") or []
    if flagged:
        pages = "、".join(f"第 {int(n) + 1} 页" for n in flagged)
        parts.append(
            f'<div class="issue"><span class="sev">内容丢失</span>'
            f'{_e(pages)}上的检查项报告了文字被裁切或被遮挡。'
            '<div class="hint">该情况已由 L1 的否决规则处理，此处仅标注落在哪几页。'
            '</div></div>'
        )
    parts.append(_l1_weakest_chips(report, rows))

    head = "".join(f"<th>{_e(l1_check_name(name))}</th>" for name in checkers)
    body = "".join(_l1_per_slide_row(row, checkers) for row in rows)
    parts.append(
        '<div class="grp-title">逐页检查项得分</div>'
        '<div class="twrap"><table><thead><tr><th>页</th><th>元素数</th>'
        + head + '<th>最弱项</th><th>标记</th></tr></thead><tbody>'
        + body + '</tbody></table></div>'
    )
    parts.append(
        '<div class="hint">分数取自去重与模型复核<b>之前</b>的确定性检查结果。'
        '后两步调整的是每个检查项在整册上的扣分幅度，无法拆回到具体页面，'
        '因此这里不做分摊。页面分由已测逐页检查项的加权 1.5 次幂缺陷均值计算，'
        '可突出单项严重失败而不直接取最低项；'
        'CSR 仍保留为检查项/对象级审计指标，综合评分中的 L1 使用上面的长尾页分。</div>'
    )
    return "".join(parts)


_JUDGE_ASSESSMENT = {"accurate": "扣分相称", "overstated": "高估了",
                     "understated": "低估了", "uncertain": "判断不了"}


def _l1_judge_block(result: dict) -> str:
    judge = (result.get("l1") or {}).get("judge") or {}
    if not judge:
        return '<div class="empty">未配置 L1 视觉复核。</div>'
    if not judge.get("available"):
        return (f'<div class="empty">未执行：'
                f'{_e(judge.get("unavailable_reason") or "无可复核项")}</div>')
    rows = []
    for item in judge.get("items") or []:
        rows.append(
            '<tr>'
            f'<td class="mono">{_e(item.get("checker"))}</td>'
            f'<td>{_e(_JUDGE_ASSESSMENT.get(item.get("assessment"), "—"))}</td>'
            f'<td>{_fmt(item.get("raw_deduction"), 4)}</td>'
            f'<td>{_fmt(item.get("adjusted_deduction"), 4)}</td>'
            f'<td>{_fmt(item.get("applied_multiplier"), 2)}</td>'
            f'<td>{_fmt(item.get("confidence"), 2)}</td>'
            f'<td>{_e(item.get("rationale"))}</td>'
            '</tr>'
        )
    return (
        f'<div class="ok-box">模型 {_e(judge.get("model"))} 只复核已有扣分的幅度是否'
        '与画面相称，高估和低估都会调整；不新增问题、不改 fatal/L0。</div>'
        '<table><thead><tr><th>检查项</th><th>复核结论</th><th>原始扣分</th>'
        '<th>调整后扣分</th><th>实际倍率</th><th>置信度</th><th>理由</th>'
        '</tr></thead><tbody>'
        + "".join(rows) + '</tbody></table>'
    )


# ----------------------------------------------------------------- L1-S section

def _text_layer_note(info: dict | None) -> str:
    """Say how many frames were measured rather than estimated.

    An overflow finding means different things depending on which it was, so
    the ratio belongs next to the renderer identity, not buried in evidence.
    """
    if not info:
        return "未读取渲染文字层，文本范围全部为结构估算"
    if info.get("status") != "ok":
        return f"渲染文字层不可用（{info.get('error') or info.get('status')}），改用结构估算"
    measured = int(info.get("measured") or 0)
    total = measured + int(info.get("unmeasured") or 0)
    return (f"{measured}/{total} 个文本框按渲染实测，"
            f"其中 {int(info.get('corrected_down') or 0)} 个推翻了估算的溢出、"
            f"{int(info.get('corrected_up') or 0)} 个查出估算漏报的溢出")


def _render_compat_note(info: dict | None) -> str:
    """Flag markup that not every renderer draws, found in the delivered file.

    Silence here would be the wrong kind of clean: this is a portability defect
    the report does not score, and without a note it disappears from the record.
    The deck is rendered as delivered, so this describes what the file contains,
    not a change made to it.
    """
    if not info or not info.get("repaired"):
        return ""
    parts = []
    if info.get("blips_patched"):
        slides = info.get("slides") or []
        pages = "、".join(f"P{n}" for n in slides[:8])
        if len(slides) > 8:
            pages += f" 等 {len(slides)} 页"
        parts.append(f"{int(info['blips_patched'])} 处图片只用了微软 SVG 扩展引用"
                     f"（{pages}）")
    if info.get("colors_converted"):
        parts.append(f"{int(info['colors_converted'])} 处半透明色写成了 8 位十六进制")
    return (f'<b>可移植性提示</b>：{"；".join(parts)}。'
            'PowerPoint 能正常显示这些写法，部分渲染器不能；'
            '本次按交付原样渲染，未做任何改写，该缺陷本报告不计分；')


# ------------------------------------------------------------------- L2 / L3

def _request_prompt_block(l2: dict) -> str:
    request = l2.get("request") or {}
    text = request.get("text") if isinstance(request, dict) else ""
    if not text:
        return ""

    total = request.get("total_chars")
    count_text = f"共 {total} 字符" if isinstance(total, int) else "长度未知"
    if request.get("truncated"):
        count_text += f"，此处展示前 {request.get('shown_chars')} 字符"

    gate = l2.get("request_source_gate") or {}
    verdict = ""
    if gate.get("available") and gate.get("verdict"):
        verdict = ("　｜　源材料判定："
                   + l2_request_source_verdict_name(gate.get("verdict")))
        if request.get("used_as_source"):
            verdict += "（本次同时当作源材料送入事实正确性）"
    why = (gate.get("why") or "").strip() if gate.get("available") else ""

    return (
        '<details class="source-details" open>'
        f'<summary>用户原始请求（意图与要求清单的唯一来源）· {_e(count_text)}</summary>'
        '<div class="source-meta">下面三个模块里，「用户意图一致性」逐条核对这段文字'
        f'有没有被照做。{_e(verdict)}</div>'
        + (f'<div class="source-meta">判定理由：{_e(why)}</div>' if why else "")
        + f'<pre class="source-preview">{_e(text)}</pre>'
        '</details>'
    )


def _source_prompt_preview(l2: dict) -> str:
    sources = l2.get("sources") or {}
    preview = sources.get("prompt_preview") or {}
    text = preview.get("text") if isinstance(preview, dict) else ""
    if not text:
        return ""

    names = []
    for source_file in sources.get("files") or []:
        path = source_file.get("path") if isinstance(source_file, dict) else None
        if path:
            names.append(os.path.basename(path))
    source_names = "、".join(names) or "未命名源材料"
    shown = preview.get("shown_chars")
    total = preview.get("total_chars") or sources.get("text_chars")
    count_text = (
        f"展示 {shown}/{total} 字符"
        if isinstance(shown, int) and isinstance(total, int) else "有限长度预览"
    )
    if preview.get("truncated"):
        count_text += "，其余内容已省略"

    return (
        '<details class="source-details">'
        f'<summary>查看用于 L2 核验的源内容摘要 · {_e(source_names)}</summary>'
        f'<div class="source-meta">{_e(count_text)}。L2 只判断 PPT 是否忠于这些源内容，'
        '不验证源内容本身是否符合现实。</div>'
        f'<pre class="source-preview">{_e(text)}</pre>'
        '</details>'
    )


_VERDICT_MARK = {"met": "✓", "partial": "◐", "unmet": "✗", "not_verifiable": "－"}


def _l2c_requirement_row(req: dict) -> str:
    mark = _VERDICT_MARK.get(req.get("verdict"), "?")
    text = _e(req.get("text"))
    if req.get("importance") == "high":
        text = f"<b>[硬性]</b> {text}"
    verified_by = {
        "arithmetic": "算术核验",
        "model": "模型判定",
        "model+arithmetic": "模型识别 + 覆盖率计算",
    }.get(req.get("verified_by"), "未判定")
    slides = req.get("slides") or []
    where = ("　第 " + ", ".join(str(s) for s in slides[:6]) + " 页"
             if slides else "")
    grade = ("—" if req.get("score_5") is None
             else f'{_fmt(req.get("score_5"), 2)}/5')
    return (
        f"<tr><td>{mark}</td><td>{text}</td><td>{_e(grade)}</td>"
        f"<td>{_e(verified_by)}</td>"
        f"<td>{_e(req.get('evidence') or '')}{_e(where)}</td></tr>"
    )


def _l2c_block(l2c: dict) -> str:
    head = f'<div class="grp-title">{_e(l2_part_name("l2c"))}</div>'
    if not l2c:
        return ""
    if l2c.get("available") and l2c.get("applicable") is False:
        why = l2c.get("not_applicable_reason") or "没有可核验的具体要求"
        return (head + '<div class="empty">已评测但不适用：'
                f'{_e(why)}。本层不发布分数，也不按通过计。'
                f'状态 {_e(l2c.get("measurement_status") or "complete_not_applicable")}。'
                '</div>')
    if not l2c.get("available"):
        completeness = l2c.get("completeness") or {}
        return (head + '<div class="empty">未运行：'
                f'{_e(l2c.get("unavailable_reason") or "未提供用户请求")}。'
                f'状态 {_e(l2c.get("measurement_status") or "unmeasured")}；'
                f'页 {completeness.get("observed_page_count")}/'
                f'{completeness.get("expected_page_count")}，批次 '
                f'{completeness.get("observed_batches")}/'
                f'{completeness.get("expected_batches")}。这不是通过，是未测。</div>')

    chips = "".join(
        f'<span class="chip">{_e(name)} <b>{_e(value)}</b></span>'
        for name, value in (
            ("达成率", _fmt(l2c.get("compliance"), 3)),
            ("分档", (f'{_fmt(l2c.get("score_5"), 2)}/5'
                    if l2c.get("score_5") is not None else None)),
            ("抽出要求", l2c.get("requirements_total")),
            ("可核验", l2c.get("requirements_verified")),
            ("earned/verified", (
                f'{_fmt(l2c.get("earned_weight"), 2)}/'
                f'{_fmt(l2c.get("verified_weight"), 2)}')),
            ("附件图片", l2c.get("attachments_loaded")),
            ("硬性要求未达成", l2c.get("unmet_high_count")))
        if value is not None)

    rows = "".join(
        _l2c_requirement_row(req) for req in (l2c.get("requirements") or [])
    )
    table = ('<div class="twrap"><table><thead><tr><th></th><th>要求</th>'
             "<th>分档</th><th>判定依据</th><th>结论</th></tr></thead><tbody>"
             + rows + "</tbody></table></div>")
    note = ('<div class="hint">要求清单由模型从请求原文抽取，抽错了这里看得见；'
            '页数、图表/表格/备注是否存在、字面关键词由程序直接核验，不经模型。</div>')
    return head + f'<div class="chips">{chips}</div>' + table + note


def _l2_modules_block(l2: dict) -> str:
    audit = l2.get('deduction_audit') or {}
    if audit:
        rows = ''.join('<li>' + _e(row['label']) + '：扣 ' + \
                       _fmt(row['deduction_100'], 2) + ' 分</li>' for row in audit['modules'])
        if audit.get('score_status') == 'provisional':
            coverage = audit.get('coverage') or {}
            bounds = audit.get('score_bounds_100') or {}
            interval = ('；未测项补齐后的范围 ' + _fmt(bounds.get('lower_100'), 2) + '–'
                        + _fmt(bounds.get('upper_100'), 2)) if bounds else ''
            return ('<div class="hint"><b>L2 暂定分：' + _fmt(audit.get('score_100'), 2)
                    + '</b>（仅已核验证据）。完整分层 '
                    + str(coverage.get('complete_count', 0)) + '/' + str(coverage.get('expected_count', 0))
                    + interval + '。未测项未判为通过或错误；该分不参与完整总分合成。<ul>' + rows + '</ul></div>')
        return ('<div class="hint"><b>L2内部扣分</b>：100 − ' + _fmt(audit['deduction_100'], 2)
                + ' = ' + _fmt(audit['score_100'], 2) + '（最低0分）。总分仍按原L1/L2/L3权重合成。<ul>' + rows + '</ul></div>')
    # Summarize L2 modules here; individual cards contain the evidence.
    modules = l2.get("modules") or {}
    if not modules:
        return ""
    status = l2.get("part_status") or {}
    rows = []
    for name in ("intent", "factual", "organization"):
        item = modules.get(name) or {}
        value = item.get("value")
        parts = "、".join(
            f'{l2_part_name(part)}<span class="muted">（'
            f'{l2_part_status_name(status.get(part))}）</span>'
            for part in (item.get("parts") or []))
        rows.append(
            "<tr>"
            f"<td><b>{_e(l2_module_name(name))}</b></td>"
            f'<td>{"—" if value is None else _fmt(value, 3)}</td>'
            f'<td>{_fmt(item.get("weight"), 2)}</td>'
            f"<td>{parts}</td></tr>")
    missing = l2.get("missing_parts") or []
    warn = ""
    if missing:
        warn = ('<div class="warn-box">以下分层的输入齐备却没有拿到结果，'
                'L2 因此不发布 canonical 分数：'
                + "、".join(_e(l2_part_name(p)) for p in missing)
                + "。这是故障，不是这份 deck 的问题。</div>")
    return (
        warn
        + '<div class="twrap"><table><thead><tr><th>模块</th><th>模块分</th>'
        "<th>权重</th><th>构成分层</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table></div>"
        + '<div class="hint">模块分是其可用分层的等权平均；没有输入的分层退出加权，'
        "剩下的模块重新归一化。「未测」不是通过。</div>"
    )


def _l2_module_section(l2: dict, name: str, body: str) -> str:
    module = (l2.get("modules") or {}).get(name) or {}
    if not module:
        return ""
    body = body or '<div class="empty">本模块没有任何分层结果。</div>'
    value = module.get("value")
    status = l2.get("part_status") or {}
    parts = "、".join(
        f'{_e(l2_part_name(part))}（{_e(l2_part_status_name(status.get(part)))}）'
        for part in (module.get("parts") or []))
    weight_tag = (
        "L2内直接扣分" if l2.get("deduction_audit")
        else "权重 " + _fmt(module.get("weight"), 2)
    )
    return (
        '<div class="l2-module">'
        '<div class="l2-module-head">'
        f'<span class="l2-module-name">{_e(l2_module_name(name))}</span>'
        f'<span class="l2-module-tag">模块分 '
        f'{"—" if value is None else _fmt(value, 3)}</span>'
        f'<span class="l2-module-tag">{weight_tag}</span>'
        "</div>"
        + (f'<div class="l2-module-parts">构成分层：{parts}</div>' if parts else "")
        + body
        + "</div>"
    )


def _l2_has_source(l2: dict) -> bool:
    sources = l2.get("sources") or {}
    return bool(sources.get("files") or sources.get("tables")
                or sources.get("text_chars"))


def _l2_factual_gap_rows(l2: dict, module: dict) -> str:
    not_applicable = l2.get("parts_not_applicable") or {}
    fallback = {
        "l2a": next(iter((l2.get("l2a") or {}).get("notes") or []), None),
        "l2b": (l2.get("l2b") or {}).get("unavailable_reason"),
        "l2d": (l2.get("l2d") or {}).get("unavailable_reason"),
    }
    status = l2.get("part_status") or {}
    rows = []
    for part in module.get("parts") or []:
        reason = (
            l2_not_applicable_reason(not_applicable.get(part))
            or fallback.get(part)
            or "未给出原因"
        )
        rows.append(
            "<tr>"
            f"<td>{_e(l2_part_name(part))}</td>"
            f"<td>{_e(l2_part_status_name(status.get(part)))}</td>"
            f"<td>{_e(reason)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _l2_factual_gap(l2: dict) -> str:
    module = (l2.get("modules") or {}).get("factual") or {}
    if module.get("value") is not None:
        return ""

    has_source = _l2_has_source(l2)
    gate = l2.get("request_source_gate") or {}
    headline = ("本模块没有发布分数：这次运行没有拿到任何可比对的源材料。"
                if not has_source else
                "本模块没有发布分数：源材料在，但没有一个分层测出可用结果。")
    if not has_source and gate.get("available") and gate.get("verdict"):
        headline += ("用户只提供了请求文本，"
                     + l2_request_source_verdict_name(gate.get("verdict")) + "，"
                     "因此它只能当要求用，不能当事实基准用。")
    why = (gate.get("why") or "").strip() if gate.get("available") else ""
    rows = _l2_factual_gap_rows(l2, module)

    weight = _fmt(module.get("weight"), 2)
    return (
        f'<div class="warn-box">{_e(headline)}'
        + (f'<div class="hint">源材料判定理由：{_e(why)}</div>' if why else "")
        + "</div>"
        + ('<div class="twrap"><table><thead><tr><th>分层</th><th>状态</th>'
           "<th>为什么没有结论</th></tr></thead><tbody>"
           + rows + "</tbody></table></div>" if rows else "")
        + f'<div class="hint">未测不是通过：这份 deck 的数字与论述<b>没有被核对过</b>，'
        f"报告不能据此说它准确。本模块的权重 {weight} 已退出加权，"
        "由另外两个模块重新归一化承担。</div>"
    )


def _l2_factual_issue_row(detail: dict) -> str:
    sev = _e(detail.get("reason") or detail.get("kind") or "issue")
    msg = _e(detail.get("raw") or detail.get("message") or detail.get("text"))
    source_val = detail.get("source_value")
    src = f" ← {_e(source_val)}" if source_val is not None else ""
    loc = _e(detail.get("locator") or detail.get("slide"))
    return (
        f'<div class="issue"><span class="sev">{sev}</span>{msg}{src}'
        f'<div class="hint">{loc}</div></div>'
    )


def _l2_factual_block(l2: dict) -> str:
    l2a = l2.get("l2a") or {}
    l2b = l2.get("l2b") or {}
    flat = {
        "miswrite_count": l2a.get("numbers_miswritten", l2.get("miswrite_count")),
        "fidelity_rate": l2a.get("fidelity_rate"),
        "numeric_checked": l2a.get("numbers_checked", l2.get("numeric_checked")),
        "numeric_passed": l2a.get("numbers_matched", l2.get("numeric_passed")),
        "unsourced": l2a.get("hallucinated_total", l2.get("hallucination_count")),
        "source_coverage": l2b.get("source_coverage"),
        "source_consistency": l2b.get("source_consistency"),
        "contradiction_rate": l2b.get("contradiction_rate"),
        "external_routed": l2b.get("external_routed_count") or None,
    }
    chips = "".join(
        f'<span class="chip">{_e(name)} <b>{_fmt(flat.get(key), 3)}</b></span>'
        for name, key in (("写错数", "miswrite_count"),
                          ("源数字忠实率", "fidelity_rate"),
                          ("核验数值数", "numeric_checked"),
                          ("写对数", "numeric_passed"),
                          ("无源(不入分)", "unsourced"),
                          ("源覆盖率", "source_coverage"),
                          ("源一致率", "source_consistency"),
                          ("矛盾率", "contradiction_rate"),
                          ("外部引用转交 L2d", "external_routed"))
        if flat.get(key) is not None
    )
    details = l2a.get("miswritten") or l2a.get("hallucinated") or l2.get("details") or []
    rows = "".join(
        _l2_factual_issue_row(d) for d in details[:15] if isinstance(d, dict)
    )
    against_source = ""
    if chips and _l2_has_source(l2):
        against_source = (
            '<div class="grp-title">L2a / L2b 与用户源材料比对</div>'
            + _source_prompt_preview(l2) + f'<div class="chips">{chips}</div>'
            + (rows or '<div class="ok-box">未发现相对源材料写错的数值。</div>'))
    return _l2_factual_gap(l2) + against_source + _l2d_block(l2.get("l2d") or {})


def _l2d_claim_sources(passages: list) -> str:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for passage in passages:
        url = passage.get("url") or passage.get("locator") or ""
        label = passage.get("source") or url or "—"
        grouped.setdefault((str(label), str(url)), []).append(passage)
    sources = []
    for (label, url), items in grouped.items():
        origin = (
            "声明 URL" if any(
                item.get("evidence_origin") == "declared_url" for item in items)
            else "外部检索")
        display = f"{label} ({url})" if url and url != label else label
        snippets = "".join(
            f'<div>{_e(str(item.get("text") or "")[:180])}</div>'
            for item in items)
        sources.append(
            f"<details><summary>{_e(display)} · {origin} · "
            f"{len(items)} 个片段</summary>{snippets}</details>")
    return "".join(sources) or "—"


def _l2d_claim_statement_cell(claim: dict) -> str:
    queries = "；".join(
        claim.get("queries")
        or ([claim.get("query")] if claim.get("query") else []))
    miss = (f'<div class="hint">未命中原因：{_e(claim["miss_reason_text"])}</div>'
            if claim.get("miss_reason_text") else "")
    occurrences = claim.get("occurrences") or []
    repeated = ""
    if len(occurrences) > 1:
        occ_rows = "".join(
            f'<div>第 {_e(occ.get("slide"))} 页：{_e(occ.get("text"))}</div>'
            for occ in occurrences
        )
        repeated = (
            f"<details><summary>同一事实出现 {len(occurrences)} 次（只计分一次）"
            f"</summary>{occ_rows}</details>"
        )
    return (
        f'{_e(claim.get("text"))}'
        f'{repeated}<div class="hint">查询 {_e(queries or "—")}</div>{miss}'
    )


def _l2d_claim_row(claim: dict) -> str:
    source = _l2d_claim_sources(claim.get("passages") or [])
    cited_urls = claim.get("cited_urls") or []
    cited = _e(claim.get("cited_source") or "—")
    if cited_urls:
        cited += '<div class="hint">' + "<br>".join(
            _e(url) for url in cited_urls) + "</div>"
    pages = "、".join(
        str(p) for p in (claim.get("slides") or [claim.get("slide")])
        if p is not None
    ) or "—"
    return (
        "<tr>"
        f"<td>{_l2d_claim_statement_cell(claim)}</td>"
        f"<td>{_e(pages)}</td>"
        f"<td>{cited}</td>"
        f'<td>{_e(claim.get("evidence") or "—")}<div class="hint">'
        f"{source}</div></td></tr>"
    )


def _l2d_evidence_groups(claims: list[dict]) -> str:
    groups = (
        ("contradict", "检索证据反对", "negative", True),
        ("unsupported", "声明出处不支持（计分）", "negative", True),
        ("support", "检索证据支持", "positive", False),
        ("not_found", "尚未核实（证据缺口另行审计）", "unscored", False),
    )
    blocks = []
    for verdict, title, tone, expanded in groups:
        items = [claim for claim in claims
                 if claim.get("verdict") == verdict]
        if not items:
            continue
        rows = "".join(_l2d_claim_row(claim) for claim in items)
        open_attr = " open" if expanded else ""
        blocks.append(
            f'<details class="l2d-evidence-group {tone}"{open_attr}>'
            f'<summary><span>{_e(title)}</span>'
            f'<span class="l2d-evidence-count">{len(items)} 条</span></summary>'
            '<div class="twrap"><table><thead><tr><th>断言</th><th>页</th>'
            '<th>页面声明的出处</th><th>检索证据</th>'
            f'</tr></thead><tbody>{rows}</tbody></table></div></details>')
    return (
        '<div class="l2d-evidence-groups">' + "".join(blocks) + "</div>"
        if blocks else '<div class="empty">没有可展示的外部核验证据。</div>')


def _l2d_metric_groups(l2d: dict) -> str:
    """Group related metrics visually, never turn partial support into a pass."""
    claims = l2d.get('claims') or []
    labels = {'support': '支持', 'contradict': '反对', 'unsupported': '出处不支持',
              'not_found': '未找到证据'}
    priority = {'contradict': 0, 'unsupported': 1, 'not_found': 2, 'support': 3}
    blocks = []
    for group in l2d.get('metric_groups') or []:
        members = [claims[i] for i in group['claim_indices']]
        verdicts = [c.get('verdict') for c in members]
        rank = min(priority.get(v, 4) for v in verdicts)
        tone = 'negative' if rank < 2 else 'unscored' if rank == 2 else 'positive'
        counts = '、'.join(f'{labels[v]} {verdicts.count(v)}' for v in labels if v in verdicts)
        rows = ''.join(_l2d_claim_row({**c, 'text':
            f'【{labels.get(c.get("verdict"), "未判定")}】{c.get("text", "")}'}) for c in members)
        pages = '、'.join(str(p) for p in group.get('slides', []))
        opened = ' open' if rank < 2 else ''
        block = (f'<details class="l2d-evidence-group {tone}"{opened}>'
                 f'<summary><span>{_e(group["label"])} · 第 {_e(pages)} 页</span>'
                 f'<span class="l2d-evidence-count">{_e(counts)}</span></summary>'
                 '<div class="twrap"><table><thead><tr><th>原子断言及判定</th><th>页</th>'
                 '<th>页面声明的出处</th><th>检索证据</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div></details>')
        blocks.append((rank, block))
    return ('<div class="hint">跨页相似断言按候选组展示（不代表事实等价），展开可见各自判定；'
            '组数不是计分断言数，任一错误不会被同组正确项掩盖。</div>'
            '<div class="l2d-evidence-groups">'
            + ''.join(b for _, b in sorted(blocks, key=lambda item: item[0])) + '</div>')


_L2D_AUDIT_KEYS = (
    "unit_id", "claim_ids", "verdict", "weight", "responsibility",
    "gap", "adequacy", "base_penalty_weight", "evidence_penalty_weight",
    "penalty_weight", "penalty_exempt", "gap_reason", "adequacy_guards",
)
_L2D_AUDIT_HEADERS = (
    "单元", "断言索引（从0起）", "判定", "w", "r", "g", "q",
    "基础惩罚权重", "证据惩罚权重", "实际惩罚权重（取较大者）",
    "故障/冲突豁免", "理由", "证据守卫",
)


def _l2d_status_guard(head: str, l2d: dict, retriever: dict) -> str | None:
    if l2d.get("available") and l2d.get("applicable") is False:
        why = (l2_not_applicable_reason(l2d.get("not_applicable_reason"))
               or l2d.get("not_applicable_reason") or "没有需要外部核验的断言")
        return (head + '<div class="empty">已评测但不适用：' + _e(why)
                + "。本层不发布分数，也不按通过计。</div>")
    if not l2d.get("available"):
        return (head + '<div class="empty">未运行：'
                + _e(l2d.get("unavailable_reason") or "无可用检索源")
                + f'。检索后端 {_e(retriever.get("name") or "无")}；'
                "这不是通过，是未测。</div>")
    return None


def _l2d_unverified_risks_html(risks: list) -> str:
    if not risks:
        return ""
    items = "；".join(
        f'第 {_e(risk.get("slide") or "—")} 页「{_e(str(risk.get("text"))[:60])}」'
        f'——{_e(risk.get("miss_reason_text") or "")}'
        for risk in risks[:8]
    )
    return (
        '<div class="hint">未能核实的具体断言（惩罚见事实评分审计，供人工复核）：'
        + items + "</div>"
    )


def _l2d_severity_v2_notes(audit: dict) -> str:
    parts = []
    for group in audit.get("error_groups", []):
        parts.append(
            f'<div>{_e(str(group.get("units")))}：{_e(str(group.get("mode")))}'
            f'，扣 {_e(_fmt(group.get("deduction_100"), 3))}</div>'
        )
    for unit in audit.get("units", []):
        if unit.get("severity"):
            parts.append(
                f'<div>{_e(str(unit.get("unit_id")))}：{_e(str(unit.get("severity")))}'
                f'，原始扣分 {_e(str(unit.get("error_points")))}'
                f'；{_e(str(unit.get("severity_reason")))}'
                f'；同源理由：{_e(str(unit.get("error_group_reason")))}</div>'
            )
    return "".join(parts)


def _l2d_fact_audit_block(audit: dict) -> tuple[str, str]:
    metrics = [
        ("已核实准确性 A", audit.get("accuracy_100")),
        ("无依据陈述惩罚 P", audit.get("penalty_100")),
        ("事实分 F（0–100）", audit.get("score_100")),
        ("加权覆盖率", audit.get("weighted_coverage")),
    ]
    extra_chips = "".join(
        f'<span class="chip">{_e(key)} <b>{_e(_fmt(val, 3))}</b></span>'
        for key, val in metrics
    )
    note = (
        '<div class="hint">事实评分 ' + _e(audit.get("version"))
        + "：F = max(0, A − P)，A = 100×Ws/(Ws+Wc+Wu)，P = K×Σ(w×r×max(b,g×q))/Wt。"
        + "not_found 不进入准确率分母；有举证责任的未核实事实承担基础惩罚；证据缺口可提高惩罚，工具故障豁免。"
        + "权重在检索前确定，同一事实只计一次。评级状态："
        + _e(audit.get("rating_reason")) + "；低覆盖率仅提示，不阻止计分。</div>"
    )
    if audit.get("version") == "fact-severity-2.0":
        note = (
            '<div class="hint">事实分 F = max(0, 100 − 明确错误扣分 E − not_found扣分 P)。'
            "单项错误最多8分；重复错误取最高一次，同源组累计最多8分；独立错误累计不另设上限。"
            "P=min(10, Σ(w×r×max(0.1,g×q)))，工具故障豁免。准确性A仅供诊断，不参与计分。</div>"
            + _l2d_severity_v2_notes(audit)
        )
        deduction_val = _e(_fmt(audit.get("error_deduction_100"), 3))
        extra_chips += f'<span class="chip">明确错误扣分 E <b>{deduction_val}</b></span>'
    rows = "".join(
        "<tr>"
        + "".join(f"<td>{_e(str(unit.get(k, '—')))}</td>" for k in _L2D_AUDIT_KEYS)
        + "</tr>"
        for unit in audit.get("units", [])
    )
    headers = "".join(f"<th>{label}</th>" for label in _L2D_AUDIT_HEADERS)
    note += (
        "<details><summary>逐项事实评分审计（w / r / g / q）</summary>"
        f"<table><thead><tr>{headers}</tr></thead>"
        f"<tbody>{rows}</tbody></table></details>"
    )
    return extra_chips, note


def _l2d_block(l2d: dict) -> str:
    head = '<div class="grp-title">L2d 外部源检索核验</div>'
    if not l2d:
        return ""
    retriever = l2d.get("retriever") or {}
    guard = _l2d_status_guard(head, l2d, retriever)
    if guard is not None:
        return guard

    chips = "".join(
        f'<span class="chip">{_e(name)} <b>{_e(value)}</b></span>'
        for name, value in (
            ("检索命中准确率", _fmt(l2d.get("accuracy"), 3)),
            ("计分断言", f'{l2d.get("claims_grounded")}/{l2d.get("claims_total")}'),
            ("展示指标组", l2d.get("metric_groups_total")),
            ("检索命中率", _fmt(l2d.get("retrieval_coverage"), 3)),
            ("置信", "低（有证据的断言不足 3 条）"
             if l2d.get("low_confidence") else None),
            ("检索后端", retriever.get("name")),
            ("可复现", "是" if retriever.get("reproducible") else "否"))
        if value is not None)

    evidence_groups = (
        _l2d_metric_groups(l2d) if l2d.get("metric_groups")
        else _l2d_evidence_groups(l2d.get("claims") or [])
    )
    evidence_groups += _l2d_unverified_risks_html(l2d.get("unverified_risks") or [])
    note = (
        '<div class="hint">触发原因：'
        + _e("、".join(l2d.get("trigger") or []) or "—")
        + "。准确率 = support / (support + contradict + unsupported)；"
        "明确反对与声明出处不支持均记 0 分，但分别展示。「检索未命中」只报不扣分——"
        "召回不了多半是语料不覆盖，不是 deck 在编造。"
        "取证优先使用可逐字追溯的搜索摘要或共享正文，证据不足时补查正文。"
        + ("" if retriever.get("reproducible") else
           "本次用的是联网检索，结果随时间变化，这一分只在同一天同一端点下可比。")
        + "</div>"
    )
    audit = l2d.get("fact_score") or {}
    if audit:
        extra_chips, note = _l2d_fact_audit_block(audit)
        chips += extra_chips
    return head + f'<div class="chips">{chips}</div>' + note + evidence_groups


def _l2_detector_name(detector: str | None) -> str:
    return {"rule": "规则", "model": "模型", "hybrid": "规则＋模型"}.get(
        detector or "", "未知")


def _l2_evidence_text(item: object) -> str:
    if isinstance(item, dict):
        page = item.get("page")
        text = item.get("text") or ""
        return f"第 {page} 页：{text}" if page is not None else str(text)
    return str(item)


def _l2e_block(l2e: dict) -> str:
    head = '<div class="grp-title">L2e 页内与跨页文字组织</div>'
    if not l2e:
        return ""
    if not l2e.get("available"):
        return (head + '<div class="empty">未运行：'
                + _e(l2e.get("unavailable_reason") or "未知原因")
                + "。这不是通过，是未测。</div>")

    chips = "".join(
        f'<span class="chip">{_e(name)} <b>{_e(value)}</b></span>'
        for name, value in (
            ("页内", _fmt(l2e.get("intra_score"), 3)),
            ("跨页", _fmt(l2e.get("cross_score"), 3)),
            ("页内问题", len(l2e.get("intra_findings") or [])),
            ("规则判定", (l2e.get("findings_by_detector") or {}).get("rule")),
            ("模型判定", (l2e.get("findings_by_detector") or {}).get("model")),
            ("规则＋模型", (l2e.get("findings_by_detector") or {}).get("hybrid")))
        if value is not None)

    def finding_rows(findings: list) -> str:
        out = []
        for item in findings:
            slides = "、".join(str(s) for s in (item.get("slides") or [])) or "—"
            evidence = "<br>".join(
                _e(_l2_evidence_text(e)) for e in (item.get("evidence") or []))
            out.append(
                "<tr>"
                f'<td>{_e(l2_finding_name(item.get("code")))}</td>'
                f"<td>{_e(slides)}</td>"
                f'<td>{_fmt(item.get("severity"), 2)}</td>'
                f'<td>{_e(_l2_detector_name(item.get("detector")))}</td>'
                f'<td>{_e(item.get("detail"))}'
                + (f'<div class="hint">{evidence}</div>' if evidence else "")
                + "</td></tr>")
        return "".join(out)

    def table(title: str, findings: list, empty: str) -> str:
        if not findings:
            return f'<div class="ok-box">{_e(title)}：{_e(empty)}</div>'
        return (f'<div class="row-note"><b>{_e(title)}</b></div>'
                '<div class="twrap"><table><thead><tr><th>问题</th><th>页</th>'
                "<th>权重</th><th>来源</th><th>说明</th></tr></thead><tbody>"
                + finding_rows(findings) + "</tbody></table></div>")

    load_rows = "".join(
        "<tr>"
        f'<td>{item.get("page")}</td>'
        f'<td>{_e(l2_role_name(item.get("role")))}</td>'
        f'<td>{item.get("chars")}</td>'
        f'<td>{item.get("lines")}</td>'
        f'<td>{_e("–".join(str(v) for v in (item.get("band_chars") or [])))}</td>'
        f'<td>{_e(_LOAD_STATE_LABELS.get(item.get("state"), "—"))}</td></tr>'
        for item in (l2e.get("information_load") or []))
    load = (
        '<details class="subfold"><summary>逐页信息量（按页面角色定区间）</summary>'
        '<div class="twrap"><table><thead><tr><th>页</th><th>角色</th>'
        "<th>字数</th><th>段落数</th><th>该角色字数区间</th><th>判定</th>"
        "</tr></thead><tbody>" + load_rows + "</tbody></table></div></details>"
        if load_rows else "")

    warn = ""
    if l2e.get("rules_only"):
        warn = ('<div class="warn-box">语义判断未运行，本层只覆盖规则能查的部分'
                '（信息量、重复、章节序号）；页内语义矛盾、页间 claim 互斥与数值'
                "候选语义裁决本次没有测。</div>")
    return (head + warn + f'<div class="chips">{chips}</div>'
            + table("页内", l2e.get("intra_findings") or [],
                    "信息量在该角色的合理区间内，且未发现页内重复或矛盾")
            + '<div class="hint">跨页文字问题已移到下方“跨页问题”统一展示，'
            "可与跨页视觉一致性结论对照阅读。</div>"
            + load
            + '<div class="hint">这一层不比对任何外部输入，只判断这些文字自己是否'
            "自洽，因此它在没有源材料、没有用户请求时照常成立。"
            "「规则」来源的结论可复现；「模型」与「规则＋模型」来源的语义裁决"
            "不可视为完全可复现。</div>")


_LOAD_STATE_LABELS = {"ok": "合理", "overload": "过载", "sparse": "过空"}


def _l2_block(result: dict) -> str:
    l2 = result.get("l2")
    if not l2:
        return ('<div class="warn-box">L2 未运行。'
                '因此本报告<b>无法判断数字与论述是否忠于事实，无法判断是否照做了要求，'
                '也无法判断这些文字自己是否自洽</b>。</div>')
    if not l2.get("available"):
        why = (l2.get("unavailable_reason")
               or (l2.get("l2c") or {}).get("unavailable_reason")
               or "未提供源材料，也未提供用户请求")
        return (f'<div class="empty">L2 未运行：{_e(why)}。'
                '这不是通过，是未测。</div>')

    return (_request_prompt_block(l2)
            + _l2_modules_block(l2)
            + _l2_module_section(l2, "intent", _l2c_block(l2.get("l2c") or {}))
            + _l2_module_section(l2, "factual", _l2_factual_block(l2))
            + _l2_module_section(l2, "organization",
                                 _l2e_block(l2.get("l2e") or {})))


_L2_ISSUE_TAGS = {
    "l2a": "L2a 数值",
    "l2b": "L2b 论述",
    "l2c": "L2c 要求",
    "l2d": "L2d 外部源",
    "l2e_intra": "L2e 页内",
    "l2e_cross": "L2e 跨页",
}


def _l2_locator_index(locator: dict, slide_count: int) -> int | None:
    """L2a/L2b quote the extractor's `slide_index`, which is already 0-based."""
    try:
        index = int((locator or {}).get("slide"))
    except (TypeError, ValueError):
        return None
    return index if 0 <= index < slide_count else None


def _l2_page_index(page, slide_count: int) -> int | None:
    """L2c/L2d/L2e quote the page number a reader sees, so it loses one."""
    try:
        index = int(page) - 1
    except (TypeError, ValueError):
        return None
    return index if 0 <= index < slide_count else None


def _append_page_issue(issues: dict[int, list[dict]],
                       index: int | None, item: dict) -> None:
    if index is not None:
        issues.setdefault(index, []).append(item)


def _collect_l2ab_page_issues(l2: dict, slide_count: int,
                              issues: dict[int, list[dict]]) -> None:
    numeric = l2.get("l2a") or {}
    for item in ([] if numeric.get("diagnostic_only") else numeric.get("miswritten") or []):
        if not isinstance(item, dict):
            continue
        source = item.get("source_value")
        _append_page_issue(
            issues,
            _l2_locator_index(item.get("locator") or {}, slide_count),
            {
                "part": "l2a",
                "title": "数值与源材料不一致",
                "detail": (f'{item.get("raw")}'
                           + (f'（源：{source}）' if source is not None else "")),
                "note": item.get("reason") or "",
            },
        )

    for item in ((l2.get("l2b") or {}).get("contradictions") or []):
        if not isinstance(item, dict):
            continue
        _append_page_issue(
            issues,
            _l2_locator_index(item.get("locator") or {}, slide_count),
            {
                "part": "l2b",
                "title": "论述与源材料矛盾",
                "detail": item.get("claim") or "",
                "note": item.get("evidence") or "",
            },
        )


def _collect_l2c_page_issues(l2: dict, slide_count: int,
                             issues: dict[int, list[dict]]) -> None:
    for req in ((l2.get("l2c") or {}).get("requirements") or []):
        if not isinstance(req, dict) or req.get("verdict") not in ("unmet",
                                                                   "partial"):
            continue
        pages = [p for p in (req.get("slides") or []) if isinstance(p, int)]
        for page in pages:
            _append_page_issue(issues, _l2_page_index(page, slide_count), {
                "part": "l2c",
                "title": ("要求未满足" if req.get("verdict") == "unmet"
                          else "要求仅部分满足"),
                "detail": req.get("text") or "",
                "note": req.get("evidence") or "",
                "related": [p for p in pages if p != page],
            })


def _collect_l2d_page_issues(l2: dict, slide_count: int,
                             issues: dict[int, list[dict]]) -> None:
    for claim in ((l2.get("l2d") or {}).get("claims") or []):
        if not isinstance(claim, dict) or claim.get("verdict") != "contradict":
            continue
        _append_page_issue(issues, _l2_page_index(claim.get("slide"), slide_count), {
            "part": "l2d",
            "title": "外部检索证据反对",
            "detail": claim.get("text") or "",
            "note": claim.get("evidence") or "",
        })


def _collect_l2e_page_issues(l2: dict, slide_count: int,
                             issues: dict[int, list[dict]], *,
                             include_cross: bool) -> None:
    l2e = l2.get("l2e") or {}
    findings = list(l2e.get("intra_findings") or [])
    if include_cross:
        findings += list(l2e.get("cross_findings") or [])
    for item in findings:
        if not isinstance(item, dict):
            continue
        pages = [p for p in (item.get("slides") or []) if isinstance(p, int)]
        for page in pages:
            _append_page_issue(issues, _l2_page_index(page, slide_count), {
                "part": ("l2e_intra" if item.get("scope") == "intra"
                         else "l2e_cross"),
                "title": l2_finding_name(item.get("code")),
                "detail": item.get("detail") or "",
                "note": "；".join(
                    _l2_evidence_text(v) for v in (item.get("evidence") or [])),
                "related": [p for p in pages if p != page],
                "detector": _l2_detector_name(item.get("detector")),
            })


def _l2_page_issues(l2: dict, slide_count: int, *,
                    include_cross: bool = True) -> dict[int, list[dict]]:
    """Associate findings with the slides they reference."""
    issues: dict[int, list[dict]] = {}
    _collect_l2ab_page_issues(l2, slide_count, issues)
    _collect_l2c_page_issues(l2, slide_count, issues)
    _collect_l2d_page_issues(l2, slide_count, issues)
    _collect_l2e_page_issues(l2, slide_count, issues, include_cross=include_cross)
    return issues


def _l2_issue_cards(issues: list[dict]) -> str:
    cards = []
    for item in issues:
        related = item.get("related") or []
        detector = item.get("detector")
        cards.append(
            '<div class="l2-issue">'
            '<div class="l2-issue-head">'
            f'<span class="l2-issue-tag">'
            f'{_e(_L2_ISSUE_TAGS.get(item["part"], item["part"]))}</span>'
            f'<b>{_e(item.get("title"))}</b>'
            + (f'<span class="hint"> · {_e(detector)}</span>' if detector else "")
            + "</div>"
            + (f'<div class="l2-issue-detail">{_e(item.get("detail"))}</div>'
               if item.get("detail") else "")
            + (f'<div class="hint">关联页：'
               f'{"、".join(str(p) for p in related)}</div>' if related else "")
            + (f'<div class="hint">{_e(item.get("note"))}</div>'
               if item.get("note") else "")
            + "</div>"
        )
    return "".join(cards)


def _l2_page_panel(issues: list[dict]) -> str:
    """The L2 card shown beside one page in the slide preview. Clean pages get nothing."""
    if not issues:
        return ""
    return (
        '<div class="l2-page">'
        '<div class="l2-page-head"><b>L2 文字问题</b>'
        f'<span class="l2-page-count">{len(issues)} 处</span></div>'
        + _l2_issue_cards(issues)
        + "</div>"
    )


def _ai_template_level(score: float) -> str:
    """Return the reader-facing strength level for a 0–100 tendency score."""
    if score <= 24:
        return "低"
    if score <= 49:
        return "中"
    return "高"

AI_SWAP_LABELS = {
    "layout_still_works": "换成别的内容，这套版式基本不用改",
    "partly_depends_on_content": "部分设计贴合内容，但整体框架仍较通用",
    "strongly_depends_on_content": "版式明显围绕这页的具体内容设计",
}

AI_DIAGNOSTIC_LABELS = {
    "ai_repeated_title_subtitle_cards": "多页反复使用“标题＋副标题＋卡片”的固定组合",
    "ai_floating_card_default": "内容主要装在常见的悬浮卡片里",
    "ai_equal_weight_modules": "各模块看起来一样重要，没有拉开主次",
    "ai_generic_tech_decoration": "科技线条、光点等装饰与主题关系不大",
    "ai_gradient_glow_without_semantic_role": "渐变和发光主要是装饰，没有帮助表达内容",
    "ai_glassmorphism_without_semantic_role": "玻璃质感主要是装饰，没有帮助表达内容",
    "ai_generic_abstract_heading": "标题偏空泛，没有直接说出这页的重点",
    "ai_generic_slogan_copy": "文案像通用口号，换个主题也能成立",
    "ai_decorative_chart_without_evidence": "图表更像装饰，缺少数据或证据支撑",
    "ai_generic_concept_image": "配图比较通用，没有体现当前主题的独特信息",
    "ai_content_layout_interchangeable": "换成其他内容，当前版式基本不用调整",
    "ai_missing_specific_design_rationale": "看不出为什么这页内容必须这样排",
    "custom_direct_conclusion_title": "标题直接说出了本页结论",
    "content_shaped_layout": "版式结构跟着内容关系做了调整",
    "evidence_driven_visual": "图表或视觉形式由具体数据和证据决定",
    "role_specific_composition": "排版方式符合这页承担的具体任务",
    "domain_specific_asset": "使用了与行业或主题直接相关的素材",
    "selective_visual_emphasis": "重点信息得到了有选择的突出",
    "semantic_visual_metaphor": "视觉比喻与页面要表达的意思相呼应",
}


AI_CAUSALITY_SUMMARIES = {
    0: "内容—视觉因果性较弱：换成别的主题，这套版式基本也能直接套用。",
    1: "内容—视觉因果性一般：部分设计贴合本页内容，但整体框架仍比较通用。",
    2: "内容—视觉因果性较强：结构、图表或视觉重点明显围绕本页内容设计。",
}


def _ai_plain_feedback(local: dict) -> tuple[str, list[str], list[str]]:
    """Explain professional diagnostic terms in direct reader-facing language."""
    causality = local.get("content_visual_causality")
    summary = AI_CAUSALITY_SUMMARIES.get(causality)
    if not summary:
        swap = local.get("swap_test")
        summary = AI_SWAP_LABELS.get(swap, "暂时无法判断这页的版式是否贴合内容。")
    risks = [AI_DIAGNOSTIC_LABELS.get(code, code)
             for code in (local.get("ai_style_codes") or [])]
    strengths = [AI_DIAGNOSTIC_LABELS.get(code, code)
                 for code in (local.get("content_shaped_codes") or [])]
    return summary, risks, strengths


def _ai_local_template_level(local: dict) -> str:
    causality = local.get("content_visual_causality")
    if causality == 0:
        return "高"
    if causality == 1:
        return "中"
    if causality == 2:
        return "低"
    swap = local.get("swap_test")
    if swap == "layout_still_works":
        return "高"
    if swap == "partly_depends_on_content":
        return "中"
    if swap == "strongly_depends_on_content":
        return "低"
    return "待判断"


def _score_row(label: str, value: float, *, maximum: float = 100.0,
               tag: str = "", invert: bool = False) -> str:
    percent = max(0.0, min(100.0, value / maximum * 100))
    shown = 100.0 - percent if invert else percent
    color = _tone(shown)
    tag_html = f'<span class="wtag">{_e(tag)}</span>' if tag else ""
    unit = "/2" if maximum == 2 else ""
    digits = 2 if maximum <= 5 else (0 if maximum == 100 else 2)
    return (
        f'<div class="score-row"><div class="score-label">{_e(label)}{tag_html}</div>'
        f'<div class="score-bar-wrap"><div class="score-bar" '
        f'style="width:{percent:.1f}%;background:{color}"></div></div>'
        f'<div class="score-val">{_fmt(value, digits)}{unit}</div></div>'
    )


def _ai_template_slide_table(slides: list) -> str:
    slide_rows = []
    for slide in slides:
        local = slide.get("ai_style_local") or {}
        if not local:
            continue
        try:
            page = int(slide.get("slide_index", 0)) + 1
        except (TypeError, ValueError):
            page = None
        page_cell = (f'<a class="page-chip" href="#slide-{page}">{page}</a>'
                     if isinstance(page, int) else "—")
        summary, ai_codes, shaped_codes = _ai_plain_feedback(local)
        local_level = _ai_local_template_level(local)
        slide_rows.append(
            "<tr>"
            f"<td>{page_cell}</td>"
            f'<td>{_e(l3_role_name(slide.get("primary_role")))}</td>'
            f'<td><b>{_e(local_level)}</b><div class="hint">{_e(summary)}</div></td>'
            f'<td>{_e("；".join(ai_codes) or "没有发现明显的套模板问题")}</td>'
            f'<td>{_e("；".join(shaped_codes) or "暂未发现明显的内容定制设计")}'
            + (f'<div class="hint">{_e(local.get("content_shaped_visual_move"))}</div>'
               if local.get("content_shaped_visual_move") else "")
            + "</td></tr>"
        )
    if not slide_rows:
        return ""
    return (
        '<div class="grp-title">逐页 AI 模板化倾向</div>'
        '<div class="twrap"><table><thead><tr>'
        '<th>页</th><th>角色</th><th>结论（高 / 中 / 低）</th>'
        '<th>为什么像模板</th><th>哪些设计贴合内容</th></tr></thead><tbody>'
        + "".join(slide_rows) + "</tbody></table></div>"
    )


def _ai_template_panel(l3: dict, *, per_slide_on_pages: bool = False) -> str:
    score = l3.get("ai_template_tendency")
    if not isinstance(score, (int, float)):
        return ""
    diag = l3.get("ai_template_diagnostics") or {}
    level = _ai_template_level(float(score))
    if score <= 24:
        headline, box = "AI 模板化倾向较低", "ok-box"
    elif score <= 49:
        headline, box = "AI 模板化倾向中等", "warn-box"
    elif score <= 74:
        headline, box = "AI 模板化倾向较高", "issue"
    else:
        headline, box = "AI 模板化倾向很突出", "issue"
    gate_passed = bool(diag.get("strong_core_gate"))
    gate_text = (
        "核心门槛已触发：模板标准化较高，且内容—视觉因果性较弱；"
        "也就是多页沿用相似框架，版式很少随具体内容变化。"
        if gate_passed else
        "核心门槛未触发：虽然出现通用模板元素，但内容—视觉因果性仍然存在；"
        "也就是部分页面会根据内容调整结构或重点。"
    )
    color = _tone(100.0 - max(0.0, min(100.0, float(score))))
    weight = l3.get("ai_template_weight")
    weight_label = (f"计入 L3 {_fmt(float(weight) * 100, 0)}%"
                    if isinstance(weight, (int, float)) else "诊断")

    rows = [_score_row(
        "AI 模板化倾向分数", float(score),
        tag="分数越高，模板标准化和装饰默认化越明显，内容定制程度越弱",
        invert=True,
    )]
    axes = (
        ("模板标准化（是否反复套同一框架）", diag.get("template_standardization"),
         "越高表示越多页面只替换文字和数字", True),
        ("装饰默认化（是否重复使用通用装饰）", diag.get("decorative_defaultness"),
         "越高表示装饰与具体主题、数据或证据的关系越弱", True),
        ("内容特异性（设计是否针对具体内容）", diag.get("content_specificity"),
         "越高表示视觉形式越针对当前主题、数据或证据", False),
        ("叙事节奏变化（构图是否随页面任务变化）", diag.get("narrative_rhythm_variation"),
         "越高表示构图和信息密度越会随页面任务变化", False),
        ("内容—视觉因果性（版式是否由内容决定）", diag.get("mean_content_visual_causality"),
         "越高表示换掉内容后，当前设计越难原样照搬", False),
    )
    axis_rows = [
        _score_row(name, float(value), maximum=2, tag=tag, invert=invert)
        for name, value, tag, invert in axes
        if isinstance(value, (int, float))
    ]
    slides = [] if per_slide_on_pages else (l3.get("slide_results") or [])
    slide_table = _ai_template_slide_table(slides)
    return (
        '<details class="subfold" open><summary><strong>AI 模板化倾向</strong>'
        f'<span class="score-inline" style="color:{color}">{_e(level)} · {int(round(score))}/100</span>'
        f'<span class="chip" style="margin-left:8px">{_e(weight_label)}</span>'
        '</summary>'
        '<div class="hint">专业定义：AI 模板化倾向指模板标准化、装饰默认化较高，且内容—视觉因果性较弱。'
        '简单说，就是页面是否主要靠通用框架批量套用；它不是“由 AI 生成”的概率。</div>'
        f'<div class="{box}"><b>结论：{_e(headline)}（{int(round(score))}/100）</b><br>{_e(gate_text)}</div>'
        + "".join(rows)
        + ('<div class="grp-title">AI 模板化倾向诊断依据</div>' + "".join(axis_rows)
           if axis_rows else "")
        + slide_table
        + "</details>"
    )


def _l3_blend_chip_values(l3: dict, blend: dict) -> list[tuple[str, object]]:
    has_ws = bool(blend.get("whitespace"))
    return [
        ("历史维度聚合（1–5）" if blend else "L3 总分", _fmt(l3.get("weighted_5"), 3)),
        ("L3 混合分（0–100）", _fmt(blend.get("score_100"), 2) if blend else None),
        ("独立留白扣分", _fmt(blend.get("whitespace_deduction_100"), 2) if has_ws else None),
        ("留白权重", _fmt(blend.get("whitespace_weight"), 2) if has_ws else None),
    ]


def _l3_summary_chips(l3: dict, blend: dict, rubric: dict, *,
                      anchorless_preview: bool) -> str:
    tendency = l3.get("ai_template_tendency")
    tendency_val = (
        f"{_ai_template_level(float(tendency))} · {int(round(tendency))}/100"
        if isinstance(tendency, (int, float)) else None
    )
    profile = l3.get("overall_profile")
    chip_values = [
        ("模型", l3.get("model")),
        ("调用后端", l3.get("provider")),
        ("量表版本", rubric.get("version")),
        ("聚合方式", l3_profile_name(profile) if profile else None),
        *_l3_blend_chip_values(l3, blend),
        ("沟通指数", _fmt(l3.get("communication_index"), 3)),
        ("审美指数", _fmt(l3.get("aesthetic_index"), 3)),
        ("精致度", _fmt(l3.get("polish_index"), 3)),
        ("美感", _fmt(l3.get("beauty_index"), 3)),
        ("美页比例", _fmt(l3.get("beautiful_slide_ratio"), 3)),
        ("5 分页比例", _fmt(l3.get("exceptional_slide_ratio"), 3)),
        ("Anchor set", l3.get("anchor_set_version")),
        ("Anchor hash", l3.get("anchor_set_hash")),
        ("历史五分制等级" if blend else "L3 等级", l3.get("grade")),
        ("历史五分制通过" if blend else "L3 通过", _fmt(l3.get("quality_passed"))),
        ("AI 模板化倾向", tendency_val),
        ("重复次数", l3.get("runs")),
        ("离散度", _fmt(l3.get("spread"), 3)),
        ("人工验证", None if anchorless_preview else _fmt(l3.get("l3_validated"))),
    ]
    chips = "".join(
        f'<span class="chip">{_e(name)} <b>{_e(value)}</b></span>'
        for name, value in chip_values if value is not None
    )
    broken = l3.get("broken_slides") or []
    if broken:
        chips += (f'<span class="chip">多轮一致坏页 <b>'
                  f'{_e(", ".join(str(int(page) + 1) for page in broken))}</b></span>')
    return chips


def _l3_item_observations_html(evidence_list: list) -> str:
    observations = []
    for obs in evidence_list:
        if not isinstance(obs, dict) or not obs.get("observation"):
            continue
        indices = [
            int(index) + 1 for index in (obs.get("slide_indices") or [])
            if isinstance(index, int) and not isinstance(index, bool)
        ]
        page_prefix = (
            "第" + "/".join(str(index) for index in indices) + "页："
            if indices else ""
        )
        observations.append(page_prefix + str(obs.get("observation") or ""))
    joined = "；".join(observations)
    return '<br><span class="hint">证据：' + _e(joined) + "</span>" if joined else ""


def _l3_dimension_block(key: str, value: float, weight_text: str,
                        items: list[dict]) -> str:
    percent = value / 5 * 100
    detail = []
    for item in items:
        slide = item.get("slide")
        where = f"第 {int(slide) + 1} 页" if isinstance(slide, int) else "整册"
        codes = l3_reason_codes(item.get("reason_codes") or [])
        evidence_html = _l3_item_observations_html(item.get("evidence") or [])
        detail.append(
            f'<div class="rat"><span class="rat-head">{where} · '
            f'{_fmt(item.get("score"), 2)}/5'
            f'{" · " + _e(codes) if codes else ""}</span>'
            f'{_e(item.get("rationale"))}'
            f'{evidence_html}'
            f'</div>'
        )
    return (
        f'<div class="score-row"><div class="score-label">'
        f'{_e(l3_dim_name(key))}<span class="wtag">权重 '
        f'{_e(weight_text)}</span></div>'
        f'<div class="score-bar-wrap"><div class="score-bar" '
        f'style="width:{percent:.1f}%;background:{_tone(value, 5)}"></div></div>'
        f'<div class="score-val">{value:.2f}</div></div>'
        + "".join(detail)
    )


def _l3_dimension_blocks(l3: dict, rubric: dict, *,
                         per_slide_on_pages: bool) -> str:
    dimensions = l3.get("dimensions_5") or {}
    role_profiled = str(rubric.get("protocol") or "").startswith("role_profiled")
    weights = {d.get("id"): d.get("weight") for d in (rubric.get("dimensions") or [])}
    per_item: list = l3.get("per_item") or []
    blocks = []
    for key, value in sorted(dimensions.items(), key=lambda kv: kv[1]):
        if value is None:
            continue
        weight_text = "按页面角色加权" if role_profiled else _fmt(weights.get(key), 2)
        items = [
            i for i in per_item
            if i.get("dimension") == key
            and (not per_slide_on_pages or not isinstance(i.get("slide"), int))
        ]
        blocks.append(_l3_dimension_block(key, value, weight_text, items))
    return "".join(blocks)


def _l3_slide_table(slide_results: list) -> str:
    slide_rows = []
    for slide in slide_results:
        flags = " · 关键页" if slide.get("key_slide") else ""
        critical = l3_reason_codes(slide.get("critical_issues") or [])
        adjudication = slide.get("holistic_adjudication") or {}
        adjudication_text = "—"
        if adjudication:
            adjudication_text = (
                f"{adjudication.get('severity') or '—'} · "
                f"LLM {_fmt(adjudication.get('holistic_score'), 2)}"
            )
            if adjudication.get("rationale"):
                adjudication_text += " · " + str(adjudication["rationale"])
        slide_rows.append(
            "<tr>"
            f'<td>{int(slide.get("slide_index", 0)) + 1}</td>'
            f'<td>{_e(l3_role_name(slide.get("primary_role")))}{_e(flags)}</td>'
            f'<td>{_fmt(slide.get("base_slide_score"), 2)}</td>'
            f'<td>{_fmt(slide.get("slide_score"), 2)}</td>'
            f'<td>{_e(adjudication_text)}</td>'
            f'<td>{_e(l3_style_tags(slide.get("style_tags") or []))}</td>'
            f'<td>{_e(critical or slide.get("style_intent_summary"))}</td>'
            "</tr>"
        )
    if not slide_rows:
        return ""
    return (
        '<div class="grp-title">逐页角色化评分</div><div class="twrap"><table>'
        '<thead><tr><th>页</th><th>角色</th><th>权重基线 /5</th>'
        '<th>最终页分 /5</th><th>综合裁决</th>'
        '<th>风格标签</th><th>视觉意图 / 严重问题</th></tr></thead><tbody>'
        + "".join(slide_rows) + "</tbody></table></div>"
    )


def _l3_block(result: dict, *, per_slide_on_pages: bool = False) -> str:
    l3 = result.get("l3") or {}
    if not l3:
        return '<div class="empty">本次未请求 L3。</div>'
    if not l3.get("available"):
        return f'<div class="empty">L3 不可用：{_e(l3.get("unavailable_reason"))}</div>'
    blend = l3.get("evidence_blend") or result.get("l3_blend") or {}
    dimensions = l3.get("dimensions_5") or {}
    rubric = l3.get("rubric") or {}
    anchorless_preview = str(l3.get("anchor_mode") or "").startswith("anchorless_")

    chips = _l3_summary_chips(
        l3, blend, rubric, anchorless_preview=anchorless_preview)
    moved = (
        '<div class="hint" style="margin:4px 0 10px">各页评语与 AI 模板化倾向结论已写在下方「逐页预览」'
        '对应页右侧，可对照页面阅读；本节保留整册维度均分与页分总表。</div>'
        if per_slide_on_pages else ""
    )
    dim_blocks = _l3_dimension_blocks(
        l3, rubric, per_slide_on_pages=per_slide_on_pages)
    slide_table = _l3_slide_table(l3.get("slide_results") or [])
    ai_panel = _ai_template_panel(l3, per_slide_on_pages=per_slide_on_pages)
    radar = _radar(dimensions)
    main = f'<div class="chips">{chips}</div>{moved}{dim_blocks}'
    if "<svg" in radar:
        main = (
            f'<div class="l3-layout"><div class="l3-main">{main}</div>'
            f'<div class="radar">{radar}</div></div>'
        )
    return main + slide_table + ai_panel


def _radar(dimensions: dict) -> str:
    if not dimensions:
        return '<div class="empty">本次未启用 L3 VLM，暂无主观维度雷达图。</div>'
    preferred = (
        "message_clarity", "composition", "visual_encoding", "typography",
        "production_craft", "formal_aesthetics",
    )
    keys = [key for key in preferred if key in dimensions]
    if len(keys) < 3:
        keys = [k for k in ("text", "image", "layout", "color", "coherence")
                if k in dimensions]
    if len(keys) < 3:
        return '<div class="empty">有效维度不足 3 个，无法绘制雷达图。</div>'
    cx = cy = 150
    radius = 104

    def point(index: int, scale: float) -> tuple[float, float]:
        angle = -math.pi / 2 + 2 * math.pi * index / len(keys)
        return (cx + radius * scale * math.cos(angle),
                cy + radius * scale * math.sin(angle))

    rings = []
    for level in range(1, 6):
        pts = " ".join(f"{x:.1f},{y:.1f}"
                       for x, y in (point(i, level / 5) for i in range(len(keys))))
        rings.append(f'<polygon points="{pts}" fill="none" stroke="#e8edf1"/>')
    axes, labels, data_pts = [], [], []
    for i, key in enumerate(keys):
        x, y = point(i, 1)
        axes.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" '
                    'stroke="#e8edf1"/>')
        lx, ly = point(i, 1.22)
        labels.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" '
            f'font-size="11" fill="#34495e">{_e(l3_dim_name(key))}'
            f'<tspan x="{lx:.1f}" dy="13" fill="#27ae60" font-weight="700">'
            f'{dimensions[key]:.2f}</tspan></text>'
        )
        data_pts.append(point(i, max(0, min(5, dimensions[key])) / 5))
    polygon = " ".join(f"{x:.1f},{y:.1f}" for x, y in data_pts)
    return (
        '<svg width="360" height="330" viewBox="0 0 300 320">'
        + "".join(rings + axes)
        + f'<polygon points="{polygon}" fill="rgba(46,204,113,.20)" '
          'stroke="#2ecc71" stroke-width="2"/>'
        + "".join(labels) + "</svg>"
    )


def _as_box(value) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return [x, y, w, h]


def _box_to_pct(box: list[float], slide_w: float, slide_h: float) -> dict | None:
    if slide_w <= 0 or slide_h <= 0:
        return None
    x, y, w, h = box
    x0 = min(slide_w, max(0.0, x))
    y0 = min(slide_h, max(0.0, y))
    x1 = min(slide_w, max(0.0, x + w))
    y1 = min(slide_h, max(0.0, y + h))
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        return None
    return {
        "left": x0 / slide_w * 100,
        "top": y0 / slide_h * 100,
        "width": (x1 - x0) / slide_w * 100,
        "height": (y1 - y0) / slide_h * 100,
    }


def _offender_regions(item: dict, slide_w: float, slide_h: float) -> list[dict]:
    boxes: list[list[float]] = []
    # Text collisions already carry exact rendered text boxes. Other findings
    # may name multiple authored shapes (for example two overlapping fills),
    # which result.py expands into ``bboxes`` for one box per object.
    for key in ("outlier_bboxes", "text_bboxes", "bboxes", "shape_bboxes"):
        for raw in item.get(key) or []:
            box = _as_box(raw)
            if box:
                boxes.append(box)
        if boxes:
            break
    if not boxes:
        for key in ("effective_bbox", "bbox"):
            box = _as_box(item.get(key))
            if box:
                boxes.append(box)
                break
    regions = []
    for box in boxes:
        pct = _box_to_pct(box, slide_w, slide_h)
        if pct:
            regions.append(pct)
    return regions


def _mark_detail(item: dict) -> str:
    bits = []
    text = (item.get("text") or "").strip()
    if text:
        bits.append(text[:28] + ("…" if len(text) > 28 else ""))
    if item.get("overflow_pt") is not None:
        bits.append(f"溢出 {_fmt(item.get('overflow_pt'), 1)}pt")
    if item.get("contrast") is not None:
        bits.append(f"对比度 {_fmt(item.get('contrast'), 2)}:1")
    if item.get("size_pt") is not None:
        bits.append(f"{_fmt(item.get('size_pt'), 1)}pt")
    if item.get("reason"):
        bits.append(str(item["reason"]))
    return " · ".join(bits)


def _iter_offenders(evidence: dict):
    for key in ("offenders", "violations", "pairs"):
        raw = (evidence or {}).get(key)
        if not isinstance(raw, (list, tuple)):
            continue
        for item in raw:
            if isinstance(item, dict):
                yield item


def _iter_unverified_candidates(evidence: dict):
    raw = (evidence or {}).get("unverified_candidates")
    if not isinstance(raw, (list, tuple)):
        return
    for item in raw:
        if isinstance(item, dict):
            yield item


def _deck_inches(result: dict) -> tuple[float, float]:
    deck = result.get("deck") or {}
    try:
        slide_w = float(deck.get("slide_width_in") or 13.333)
        slide_h = float(deck.get("slide_height_in") or 7.5)
    except (TypeError, ValueError):
        return 13.333, 7.5
    return slide_w, slide_h


_SOFT_MODULES = frozenset({"文本缺陷", "图片素材质量", "卡片规整度", "配色一致性"})


def _mark_severity(checker: str | None) -> str:
    from .. import framework

    module = framework.module_of_checker(checker or "")
    return "soft" if module in _SOFT_MODULES else "hard"


def _collect_slide_marks(result: dict, slide_count: int) -> dict[int, list[dict]]:
    """Failed L1 findings, grouped by 0-based slide index, ready to overlay."""
    from l1.constraints.deduction import object_ids
    slide_w, slide_h = _deck_inches(result)
    by_slide: dict[int, list[dict]] = {}
    for check in (result.get("l1") or {}).get("checks") or []:
        if check.get("status") not in ("ok", "degraded"):
            continue
        checker = check.get("checker")
        if checker in _L1_HIDDEN_CHECKERS:
            continue
        title = l1_finding_name(checker)
        severity = _mark_severity(checker)
        evidence = check.get("evidence") or {}
        items = ([] if check.get("passed") else list(_iter_offenders(evidence)))
        candidates = list(_iter_unverified_candidates(evidence))
        for item, unverified in [(item, False) for item in items] + [
                (item, True) for item in candidates]:
            try:
                slide = int(item.get("slide"))
            except (TypeError, ValueError):
                continue
            if slide < 0 or (slide_count and slide >= slide_count):
                continue
            regions = _offender_regions(item, slide_w, slide_h)
            by_slide.setdefault(slide, []).append({
                "title": ("待复核：" + title if unverified else title),
                "checker": checker,
                "object_ids": object_ids(item),
                "detail": _mark_detail(item),
                "page_level": not regions,
                "regions": regions,
                "unverified": unverified,
                "severity": severity,
            })
    numbered: dict[int, list[dict]] = {}
    for slide, marks in by_slide.items():
        ordered = sorted(marks, key=lambda m: (not m["page_level"],
                                               m.get("severity") != "hard",
                                               m["title"]))
        for index, mark in enumerate(ordered, start=1):
            mark["n"] = index
        numbered[slide] = ordered[:30]
    return numbered


def _mark_classes(mark: dict) -> tuple[str, str]:
    if mark.get("unverified"):
        return "ann-box ann-box-unverified", "ann-num ann-num-unverified"
    if mark.get("severity") == "soft":
        return "ann-box ann-box-soft", "ann-num ann-num-soft"
    return "ann-box", "ann-num"


def _overlay_boxes(marks: list[dict], lang="zh") -> str:
    parts = []
    page_stack = []
    for mark in marks:
        n = mark["n"]
        number = f"U-{n}" if mark.get("unverified") else f"L1-{n}"
        title = _e(mark["title"])
        box_class, num_class = _mark_classes(mark)
        if mark["page_level"]:
            page_stack.append(
                f'<div class="ann-page"><span class="{num_class} static">'
                f'{number}</span>{title} · {"Full slide" if lang == "en" else "全页"}</div>'
            )
            continue
        for region in mark["regions"]:
            parts.append(
                f'<div class="{box_class}" style="left:{region["left"]:.2f}%;'
                f'top:{region["top"]:.2f}%;width:{region["width"]:.2f}%;'
                f'height:{region["height"]:.2f}%;z-index:{20 + n}">'
                f'<span class="{num_class}">{number}</span></div>'
            )
    if page_stack:
        parts.append(f'<div class="ann-page-stack">{"".join(page_stack)}</div>')
    return "".join(parts)


def _slide_legend(marks: list[dict], lang="zh") -> str:
    if not marks:
        return ""
    items = []
    for mark in marks:
        number = f"U-{mark['n']}" if mark.get("unverified") else f"L1-{mark['n']}"
        if mark["page_level"]:
            where = "全页"
        elif mark.get("unverified"):
            where = "图中橙色虚线框"
        elif mark.get("severity") == "soft":
            where = "图中灰色虚线框"
        else:
            where = "图中红框"
        if lang == "en":
            where = "Full slide" if mark["page_level"] else "See highlighted region"
        detail = _e(mark["detail"]) if mark["detail"] else where
        _, num_class = _mark_classes(mark)
        item_class = "page-legend-item"
        if mark.get("unverified"):
            item_class += " pending"
        elif mark.get("severity") == "soft":
            item_class += " soft"
        items.append(
            f'<div class="{item_class}">'
            f'<span class="{num_class} static">{number}</span>'
            f'<div><b>{_e(mark["title"])}</b>'
            f'<div class="hint">{detail}</div></div></div>'
        )
    return f'<div class="page-legend">{"".join(items)}</div>'


def _norm_box_to_pct(box) -> dict | None:
    """Convert a 0–1000 [x1,y1,x2,y2] box to overlay percentages."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return {
        "left": x1 / 10.0,
        "top": y1 / 10.0,
        "width": (x2 - x1) / 10.0,
        "height": (y2 - y1) / 10.0,
    }


def _whitespace_scored_evidence(result: dict) -> tuple[dict | None, set]:
    scored = next(
        (
            check for check in (result.get("l1") or {}).get("checks") or []
            if check.get("checker") == "whitespace_service"
            and (check.get("evidence") or {}).get("mode") == "area"
        ),
        None,
    )
    blend = (result.get("l3") or {}).get("evidence_blend") or result.get("l3_blend") or {}
    independent = blend.get("whitespace")
    if independent is not None:
        scored = {"evidence": independent.get("measurement") or {}}
    exempt = {
        p.get("slide") for p in (independent or {}).get("pages") or []
        if p.get("exempt")
    }
    return scored, exempt


def _whitespace_charged_offenders(result: dict) -> tuple[bool, dict[int, list[dict]]]:
    scored, exempt = _whitespace_scored_evidence(result)
    charged: dict[int, list[dict]] = {}
    if scored is not None:
        for offender in (scored.get("evidence") or {}).get("offenders") or []:
            slide = offender.get("slide")
            box = offender.get("bbox")
            if isinstance(slide, int) and slide not in exempt and isinstance(box, (list, tuple)):
                charged.setdefault(slide, []).append(offender)
    return scored is not None, charged


def _whitespace_slide_entry(page: dict, *, has_scored: bool,
                            charged: dict[int, list[dict]]) -> tuple[int, dict] | None:
    try:
        page_no = int(page.get("page_no"))
    except (TypeError, ValueError):
        return None
    if page_no < 1:
        return None
    slide = page_no - 1
    if not has_scored:
        return slide, {**page, "filtered_defects": []}
    visible = charged.get(slide, [])
    if not visible:
        return None
    defects = [
        {
            "bbox": item["bbox"],
            "confidence": item.get("confidence"),
            "reason_code": page.get("reason_code"),
        }
        for item in visible
    ]
    if not defects:
        return None
    return slide, {**page, "defects": defects, "filtered_defects": []}


def _whitespace_by_slide(result: dict) -> dict[int, dict]:
    by_slide: dict[int, dict] = {}
    has_scored, charged = _whitespace_charged_offenders(result)
    for page in (result.get("whitespace_detect") or {}).get("pages") or []:
        entry = _whitespace_slide_entry(
            page, has_scored=has_scored, charged=charged)
        if entry is not None:
            by_slide[entry[0]] = entry[1]
    return by_slide


def _overlay_whitespace_boxes(page: dict | None) -> str:
    if not page:
        return ""
    parts = []
    defects = page.get("defects") or []
    if page.get("label") == "ISSUE" and not defects:
        reason = whitespace_reason_name(page.get("reason_code"))
        parts.append(
            f'<div class="ann-page-stack-w">'
            f'<div class="ann-page-w"><span class="ann-num-w static">WS</span>'
            f'{_e(reason)} · 无框</div></div>'
        )
        return "".join(parts)
    for index, defect in enumerate(defects, start=1):
        region = _norm_box_to_pct(defect.get("bbox"))
        if not region:
            continue
        number = defect.get("raw_index") or index
        parts.append(
            f'<div class="ann-box-w" style="left:{region["left"]:.2f}%;'
            f'top:{region["top"]:.2f}%;width:{region["width"]:.2f}%;'
            f'height:{region["height"]:.2f}%;">'
            f'<span class="ann-num-w">W{number}</span></div>'
        )
    return "".join(parts)


def _whitespace_slide_legend(page: dict | None) -> str:
    if not page:
        return ""
    label = page.get("label") or "UNCERTAIN"
    title = whitespace_label_name(label)
    reason = whitespace_reason_name(page.get("reason_code"))
    page_type = whitespace_page_type_name(page.get("page_type"))
    items = [
        f'<div class="page-legend-item ws">'
        f'<span class="ann-num-w static">WS</span>'
        f'<div><b>{_e(title)}</b>'
        f'<div class="hint">{_e(page_type)} · {_e(reason)}</div></div></div>'
    ]
    for index, defect in enumerate(page.get("defects") or [], start=1):
        conf = defect.get("confidence")
        conf_bit = (f' · 置信 {conf:.2f}'
                    if isinstance(conf, (int, float)) else "")
        number = defect.get("raw_index") or index
        items.append(
            f'<div class="page-legend-item ws">'
            f'<span class="ann-num-w static">W{number}</span>'
            f'<div><b>过分留白框</b>'
            f'<div class="hint">图中品红框{conf_bit}</div></div></div>'
        )
    if page.get("error"):
        items.append(
            f'<div class="page-legend-item ws">'
            f'<div><b>调用失败</b>'
            f'<div class="hint">{_e(page["error"])}</div></div></div>'
        )
    return f'<div class="page-legend ws">{"".join(items)}</div>'


def _whitespace_applicable_pages(result: dict) -> tuple[list, set]:
    ws = result.get("whitespace_detect") or {}
    independent = ((result.get("l3") or {}).get("evidence_blend")
                   or result.get("l3_blend") or {}).get("whitespace") or {}
    exempt = {p.get("slide") for p in independent.get("pages") or [] if p.get("exempt")}
    exempt_page_numbers = {str(i + 1) for i in exempt}
    applicable = [p for p in ws.get("pages") or [] if str(p.get("page_no")) not in exempt_page_numbers]
    return applicable, exempt


def _whitespace_page_row(page: dict) -> str:
    label = page.get("label")
    tone = {"ISSUE": "fail", "UNCERTAIN": "notice"}.get(label, "ok")
    n_box = len(page.get("defects") or [])
    n_filtered = len(page.get("filtered_defects") or [])
    n_raw = n_box + n_filtered
    return (
        "<tr>"
        f'<td>P{page.get("page_no")}</td>'
        f'<td class="{tone}">{_e(whitespace_label_name(label))}</td>'
        f'<td>{_e(whitespace_page_type_name(page.get("page_type")))}</td>'
        f'<td>{_e(whitespace_reason_name(page.get("reason_code")))}</td>'
        f'<td>{n_box} / {n_raw}'
        + (f'（过滤 {n_filtered}）' if n_filtered else "")
        + '</td>'
        f'<td>{_fmt(page.get("confidence"), 2)}</td>'
        "</tr>"
    )


def _whitespace_block(result: dict) -> str:
    ws = result.get("whitespace_detect")
    if not ws:
        return '<div class="empty">本轮未跑留白检测。</div>'
    if not ws.get("available"):
        return (f'<div class="empty">留白检测未测：'
                f'{_e(ws.get("unavailable_reason") or "未知原因")}</div>')
    applicable, exempt = _whitespace_applicable_pages(result)
    issue = [p.get("page_no") for p in applicable if p.get("label") == "ISSUE"]
    uncertain = [p.get("page_no") for p in applicable if p.get("label") == "UNCERTAIN"]
    page_count = int(ws.get("page_count") or len(ws.get("pages") or []))
    rows = [_whitespace_page_row(page) for page in applicable]
    table = (
        '<table><thead><tr><th>页</th><th>判定</th><th>版式</th>'
        '<th>原因</th><th>有效框 / 原始框</th><th>置信</th></tr></thead><tbody>'
        + "".join(rows) + "</tbody></table>"
        if rows else '<div class="empty">没有逐页结果。</div>'
    )
    exempt_note = (
        "；已过滤首尾及封面／章节过渡／结尾页："
        + "、".join(f"P{i + 1}" for i in sorted(exempt))
        + "（不显示留白框，不参与留白扣分及聚合分母）"
        if exempt else ""
    )
    return (
        '<div class="warn-box">独立留白检测'
        f'（{_e(ws.get("prompt_version") or "whitespace")}）：'
        '<b>检测结果作为 L3 视觉质量的独立留白扣分依据；'
        '豁免页与已过滤区域不参与扣分。</b> 坐标为 0–1000 归一化框。</div>'
        f'<div class="hint">模型 {_e(ws.get("model") or "—")} · '
        f'prompt {_e(ws.get("prompt_version") or "—")} · '
        f'共 {page_count} 页，适用 {len(applicable)} 页，ISSUE {len(issue)} 页'
        + (f'、不确定 {len(uncertain)} 页' if uncertain else "")
        + exempt_note
        + '</div>'
        + table
    )


def _alignment_block(result: dict) -> str:
    alignment = result.get("alignment_detect")
    if not alignment:
        return '<div class="empty">本轮未跑对齐专判。</div>'
    if not alignment.get("available"):
        return (f'<div class="empty">对齐专判未测：'
                f'{_e(alignment.get("unavailable_reason") or "未知原因")}</div>')
    rows = []
    for page in alignment.get("pages") or []:
        findings = page.get("findings") or []
        decisions = page.get("candidates") or []
        details = "；".join(
            f"{item.get('verdict')}: "
            f"{item.get('observation') or item.get('relation_type') or ''}"
            for item in decisions) or "没有可展示的裁决"
        tone = "fail" if findings else (
            "notice" if page.get("label") == "UNCERTAIN" else "ok")
        rows.append(
            "<tr>"
            f'<td>P{page.get("page_no")}</td>'
            f'<td>{int(page.get("candidate_count") or 0)}</td>'
            f'<td class="{tone}">{_e(page.get("label") or "—")}</td>'
            f'<td>{_fmt(page.get("alignment_score"), 1)}</td>'
            f'<td>{_e(details)}</td>'
            "</tr>")
    table = (
        '<table><thead><tr><th>页</th><th>规则候选</th><th>VLM 结论</th>'
        '<th>对齐子分</th><th>依据</th></tr></thead><tbody>'
        + "".join(rows) + "</tbody></table>"
        if rows else '<div class="empty">没有规则候选，因此未调用对齐 VLM。</div>')
    return (
        '<div class="warn-box">规则只负责生成可比较关系；视觉模型查看原页与'
        '带参考线的局部放大图后裁决。<b>仅确认的 ISSUE 会向下修正 L3 构图分，'
        '规则候选本身不扣分。</b></div>'
        f'<div class="hint">模型 {_e(alignment.get("model") or "—")} · '
        f'prompt {_e(alignment.get("prompt_version") or "—")} · '
        f'ISSUE {len(alignment.get("issue_pages") or [])} 页</div>'
        + table)


L3_REGION_LABELS = {
    "full-slide": "全页", "full_slide": "全页",
    "top-left": "左上", "top_left": "左上", "top": "顶部",
    "top-right": "右上", "top_right": "右上",
    "left": "左侧", "center": "中部", "right": "右侧",
    "bottom-left": "左下", "bottom_left": "左下", "bottom": "底部",
    "bottom-right": "右下", "bottom_right": "右下",
    "title": "标题区", "header": "页眉", "footer": "页脚",
}


def _l3_has_page_items(result: dict) -> bool:
    l3 = result.get("l3") or {}
    if any(isinstance((item or {}).get("slide"), int)
           for item in (l3.get("per_item") or [])):
        return True
    return bool(l3.get("slide_results"))


def _l3_evidence_boxes(items: list[dict]) -> list[dict]:
    """Collect the localized evidence used by the visual judge."""
    boxes: list[dict] = []
    for item in items:
        for obs in item.get("evidence") or []:
            if not isinstance(obs, dict):
                continue
            if obs.get("polarity") != "negative":
                continue
            region = _norm_box_to_pct(obs.get("bbox"))
            if not region:
                continue
            boxes.append({
                "region": region,
                "dimension": item.get("dimension"),
                "reason_code": obs.get("reason_code"),
                "polarity": obs.get("polarity"),
                "observation": obs.get("observation") or "",
            })
    return boxes


_DEFECT_SEVERITY_CN = {"minor": "轻微", "moderate": "中等", "severe": "严重"}


def _l3_defect_pass_boxes(slide_meta: dict | None) -> list[dict]:
    order = {"severe": 0, "moderate": 1, "minor": 2}
    boxes = []
    for defect in (slide_meta or {}).get("defect_pass") or []:
        region = _norm_box_to_pct(defect.get("bbox"))
        if not region:
            continue
        boxes.append({
            "region": region,
            "dimension": defect.get("dimension"),
            "reason_code": defect.get("reason_code"),
            "polarity": "negative",
            "severity": defect.get("severity"),
            "source": "defect_pass",
            "observation": defect.get("observation") or "",
        })
    return sorted(boxes, key=lambda box: order.get(box["severity"], 3))


def _deduplicate_l3_whitespace_boxes(
        boxes: list[dict], whitespace_page: dict | None) -> list[dict]:
    """Hide duplicate L3 whitespace overlays when the detector owns the box.

    This only changes report rendering. The L3 dimension result and textual
    evidence remain available for scoring and audit. Filtered whitespace boxes
    are intentionally excluded because they are not active detector findings.
    """
    if not whitespace_page:
        return boxes
    detector_regions = [
        region
        for defect in (whitespace_page.get("defects") or [])
        if isinstance(defect, dict)
        for region in [_norm_box_to_pct(defect.get("bbox"))]
        if region
    ]
    if not detector_regions:
        return boxes

    def overlap_over_smaller(first: dict, second: dict) -> float:
        first_right = first["left"] + first["width"]
        first_bottom = first["top"] + first["height"]
        second_right = second["left"] + second["width"]
        second_bottom = second["top"] + second["height"]
        width = max(
            0.0, min(first_right, second_right)
            - max(first["left"], second["left"]))
        height = max(
            0.0, min(first_bottom, second_bottom)
            - max(first["top"], second["top"]))
        intersection = width * height
        smaller = min(
            first["width"] * first["height"],
            second["width"] * second["height"],
        )
        return intersection / smaller if smaller > 0 else 0.0

    return [
        box for box in boxes
        if box.get("reason_code") != "comp_whitespace"
        or not any(
            overlap_over_smaller(box["region"], detector_region) >= 0.5
            for detector_region in detector_regions
        )
    ]


def _overlay_l3_boxes(boxes: list[dict]) -> str:
    parts = []
    for index, box in enumerate(boxes, start=1):
        region = box["region"]
        tone = "" if box.get("polarity") == "negative" else " ann-box-l3-pos"
        parts.append(
            f'<div class="ann-box-l3{tone}" style="left:{region["left"]:.2f}%;'
            f'top:{region["top"]:.2f}%;width:{region["width"]:.2f}%;'
            f'height:{region["height"]:.2f}%;">'
            f'<span class="ann-num-l3">L3-{index}</span></div>'
        )
    return "".join(parts)


def _l3_box_legend(boxes: list[dict]) -> str:
    if not boxes:
        return ""
    items = []
    for index, box in enumerate(boxes, start=1):
        code = l3_reason_code(box.get("reason_code")) or "—"
        dim = l3_dim_name(box.get("dimension"))
        if box.get("source") == "defect_pass":
            severity = _DEFECT_SEVERITY_CN.get(box.get("severity"), box.get("severity"))
            code = f"质检·{severity}｜{code}"
        elif box.get("source") == "l1_dedup_fallback":
            code = "定位保留（L3 不重复扣分）｜" + code
        items.append(
            f'<div class="page-legend-item l3box">'
            f'<span class="ann-num-l3 static">L3-{index}</span>'
            f'<div><b>{_e(code)}</b>'
            f'<div class="hint">{_e(dim)} · {_e(box["observation"])}</div>'
            f'</div></div>'
        )
    return f'<div class="page-legend">{"".join(items)}</div>'


_ANNOTATION_LAYERS = (
    ("l1", "L1 内容事故", "border:2px solid #e74c3c"),
    ("soft", "L1 工艺问题", "border:1.5px dashed #8a97a3"),
    ("pending", "待复核", "border:2px dashed #f59e0b"),
    ("l3", "L3 问题定位", "border:2px solid #2563eb"),
    ("ws", "过分留白", "border:2px solid #c2185b"),
    ("wsf", "已过滤留白", "border:1px dashed rgba(194,24,91,.28)"),
)


def _toggle_items(present: set[str], scope: str, *, lang: str = "zh") -> str:
    english = {"l1": "L1 defects", "soft": "L1 refinements", "pending": "Needs review",
               "l3": "L3 findings", "ws": "Excess whitespace", "wsf": "Filtered whitespace"}
    return "".join(
        f'<label class="ann-toggle-item">'
        f'<input type="checkbox" class="ann-toggle" data-scope="{scope}"'
        f' data-layer="{key}" checked>'
        f'<span class="ann-swatch" style="{style}"></span>{_e(english[key] if lang == "en" else name)}</label>'
        for key, name, style in _ANNOTATION_LAYERS if key in present
    )


def _page_toggles(present: set[str], lang="zh") -> str:
    items = _toggle_items(present, "page", lang=lang)
    return f'<div class="ann-toggles page-toggles">{items}</div>' if items else ""


def _global_toggles(present: set[str], lang="zh") -> str:
    items = _toggle_items(present, "all", lang=lang)
    if not items:
        return ""
    title = "All slides: " if lang == "en" else "全部页面："
    hint = "Adjust individual layers below. Click a slide to zoom." if lang == "en" else "每页可单独勾选 · 点击渲染图可放大"
    return (f'<div class="ann-toggles">{title}{items}'
            f'<span class="hint" style="margin-left:auto">'
            f'{hint}</span></div>')


def _l3_group_per_item(result: dict) -> dict[int, list[dict]]:
    grouped: dict[int, list[dict]] = {}
    for item in ((result.get("l3") or {}).get("per_item") or []):
        if not isinstance(item, dict):
            continue
        slide = item.get("slide")
        if not isinstance(slide, int):
            continue
        grouped.setdefault(slide, []).append(item)
    return grouped


def _l3_index_slide_results(result: dict) -> dict[int, dict]:
    indexed: dict[int, dict] = {}
    for slide in ((result.get("l3") or {}).get("slide_results") or []):
        if not isinstance(slide, dict):
            continue
        try:
            indexed[int(slide.get("slide_index"))] = slide
        except (TypeError, ValueError):
            continue
    return indexed


def _l3_flatten_dimension_results(meta: dict) -> list[dict]:
    dims = meta.get("dimension_results") or {}
    if not isinstance(dims, dict):
        return []
    items = []
    for key, payload in dims.items():
        if not isinstance(payload, dict):
            continue
        row = dict(payload)
        row.setdefault("dimension", key)
        items.append(row)
    return items


def _l3_score_band(score) -> str:
    if not isinstance(score, (int, float)):
        return "mid"
    if score >= 4.0:
        return "high"
    if score >= 2.5:
        return "mid"
    return "low"


L3_DIM_PEEK_MAX = 2


def _l3_dim_summary(title_html: str, right_html: str, peek_html: str = "") -> str:
    return (
        '<summary class="l3-dim-sum">'
        f'<span class="l3-dim-head"><span>{title_html}</span>{right_html}</span>'
        f'{peek_html}</summary>'
    )


def _l3_ordinal_alignment_evidence(item: dict) -> list[str]:
    rows = []
    for candidate in item.get("ordinal_alignment_candidates") or []:
        direction = "偏高" if candidate["direction"] == "high" else "偏低"
        pairs = "、".join(
            f'{p["ordinal"]} {p["title"]} {abs(p["offset_pt"]):.2f} pt'
            for p in candidate["pairs"]
        )
        rows.append(
            f'<div class="l3-ev">序号对齐待复核（不计分） · '
            f'{_e(direction)} · {_e(pairs)}</div>'
        )
    return rows


def _l3_collect_dim_evidence(item: dict) -> tuple[list[str], list[str]]:
    evidence: list[str] = []
    negatives: list[str] = []
    seen: set[tuple[str, str]] = set()
    for obs in item.get("evidence") or []:
        if not isinstance(obs, dict):
            continue
        text = (obs.get("observation") or "").strip()
        if not text:
            continue
        region_key = obs.get("region") or ""
        region = L3_REGION_LABELS.get(region_key, region_key)
        prefix = f"{region}：" if region else ""
        polarity = obs.get("polarity") or ""
        if (polarity, prefix + text) in seen:
            continue
        seen.add((polarity, prefix + text))
        cls = (" pos" if polarity == "positive"
               else " neg" if polarity == "negative" else "")
        if polarity == "negative":
            negatives.append(prefix + text)
        evidence.append(f'<div class="l3-ev{cls}">{_e(prefix + text)}</div>')
    evidence.extend(_l3_ordinal_alignment_evidence(item))
    for audit in item.get("l1_dedup_audit") or []:
        original = audit.get("original_evidence") or {}
        evidence.append('<div class="hint">已撤销本条 L3 重复扣分：'
                        + _e(original.get("observation")) + '</div>')
    return evidence, negatives


def _l3_dim_peek_html(negatives: list[str]) -> str:
    if not negatives:
        return ""
    shown = negatives[:L3_DIM_PEEK_MAX]
    rest = len(negatives) - len(shown)
    more = (f'<span class="l3-ev neg l3-dim-peek-more">还有 {rest} 条负面证据</span>'
            if rest > 0 else "")
    return (
        '<span class="l3-dim-peek">'
        + "".join(f'<span class="l3-ev neg">{_e(text)}</span>' for text in shown)
        + more
        + '</span>'
    )


def _l3_dim_card(item: dict) -> str:
    score = item.get("score")
    band = _l3_score_band(score)
    color = _tone(score, 5) if isinstance(score, (int, float)) else "#95a5a6"
    rationale = (item.get("rationale") or item.get("unjudgeable_reason") or "").strip()
    codes = l3_reason_codes(item.get("reason_codes") or [])
    evidence, negatives = _l3_collect_dim_evidence(item)
    peek_html = _l3_dim_peek_html(negatives)
    suggested = item.get("model_suggested_score")
    cap_hint = ""
    if isinstance(suggested, (int, float)) and isinstance(score, (int, float)) \
            and abs(float(suggested) - float(score)) > 1e-9:
        cap_hint = (
            f'<div class="hint">判官原始 {_fmt(suggested, 1)} → 规则修正 '
            f'{_fmt(score, 1)}</div>')
    return (
        f'<details class="l3-dim {band}">'
        + _l3_dim_summary(
            _e(l3_dim_name(item.get("dimension"))),
            f'<span class="l3-dim-score" style="color:{color}">{_fmt(score, 1)}/5</span>',
            peek_html,
        )
        + (f'<div class="l3-dim-body">{_e(rationale)}</div>' if rationale else "")
        + cap_hint
        + (f'<div class="hint">{_e(codes)}</div>' if codes else "")
        + "".join(evidence)
        + "</details>"
    )


def _l3_slide_score(items: list[dict], meta: dict) -> float | None:
    score = meta.get("slide_score")
    if isinstance(score, (int, float)):
        return score
    scored = [i.get("score") for i in items
              if isinstance(i.get("score"), (int, float))]
    return sum(scored) / len(scored) if scored else None


def _l3_page_meta_line(meta: dict) -> str:
    role = l3_role_name(meta.get("primary_role")) if meta.get("primary_role") else ""
    flags = " · 关键页" if meta.get("key_slide") else ""
    tags = l3_style_tags(meta.get("style_tags") or [])
    bits = []
    if role and role != "—":
        bits.append(role + flags)
    elif flags:
        bits.append(flags.strip(" ·"))
    if tags and tags != "—":
        bits.append(tags)
    return f'<div class="l3-page-meta">{_e(" · ".join(bits))}</div>' if bits else ""


def _l3_adjudication_card(meta: dict, score: float | None) -> str:
    adjudication = meta.get("holistic_adjudication") or {}
    if not adjudication:
        return ""
    severity_labels = {
        "none": "无重大问题",
        "minor": "轻微、可补偿",
        "major": "重大问题",
        "critical": "核心任务失败",
    }
    severity = severity_labels.get(
        adjudication.get("severity"), adjudication.get("severity") or "—")
    base_score = meta.get("base_slide_score")
    return (
        '<details class="l3-dim neutral">'
        + _l3_dim_summary('<b>页面综合裁决</b>',
                          f'<span class="chip">{_e(severity)}</span>')
        + f'<div class="l3-dim-body">权重基线 {_fmt(base_score, 2)}/5 · '
        f'LLM 综合观感 {_fmt(adjudication.get("holistic_score"), 2)}/5 · '
        f'最终 {_fmt(score, 2)}/5</div>'
        f'<div class="hint">{_e(adjudication.get("rationale") or "")}</div>'
        '</details>'
    )


def _l3_ai_local_card(local: dict) -> str:
    if not local:
        return ""
    summary, ai_codes, shaped_codes = _ai_plain_feedback(local)
    local_level = _ai_local_template_level(local)
    move = str(local.get("content_shaped_visual_move") or "").strip()
    details = []
    if ai_codes:
        details.append("为什么像模板：" + "；".join(ai_codes))
    if shaped_codes:
        details.append("做得好的地方：" + "；".join(shaped_codes))
    return (
        '<details class="l3-dim neutral">'
        + _l3_dim_summary('<b>AI 模板化倾向</b>',
                          f'<span class="chip">结论：{_e(local_level)}</span>')
        + f'<div class="l3-dim-body"><b>{_e(summary)}</b></div>'
        + (f'<div class="l3-dim-body">{_e("；".join(details))}</div>'
           if details else "")
        + (f'<div class="hint">具体表现：{_e(move)}</div>' if move else "")
        + '</details>'
    )


def _l3_page_panel(items: list[dict], meta: dict | None) -> str:
    meta = meta or {}
    if not items:
        items = _l3_flatten_dimension_results(meta)
    if not items and not meta:
        return ""
    score = _l3_slide_score(items, meta)
    intent = (meta.get("style_intent_summary") or "").strip()
    head_score = (
        f'<span class="l3-page-score" style="color:{_tone(score, 5)}">'
        f'{_fmt(score, 2)}/5</span>'
        if score is not None else ""
    )
    ordered = sorted(
        items,
        key=lambda item: (
            not isinstance(item.get("score"), (int, float)),
            item.get("score") if isinstance(item.get("score"), (int, float)) else 0,
        ),
    )
    return (
        '<div class="l3-page">'
        f'<div class="l3-page-head"><b>L3 观感</b>{head_score}</div>'
        + _l3_page_meta_line(meta)
        + (f'<div class="hint">{_e(intent)}</div>' if intent else "")
        + _l3_adjudication_card(meta, score)
        + _l3_ai_local_card(meta.get("ai_style_local") or {})
        + "".join(_l3_dim_card(item) for item in ordered)
        + "</div>"
    )


def _slide_page_layers(marks: list[dict], l3_boxes: list[dict],
                       ws_page: dict | None) -> set[str]:
    page_layers: set[str] = set()
    for mark in marks:
        page_layers.add("pending" if mark.get("unverified")
                        else ("soft" if mark.get("severity") == "soft"
                              else "l1"))
    if l3_boxes:
        page_layers.add("l3")
    if ws_page and (ws_page.get("defects") or ws_page.get("label") == "ISSUE"):
        page_layers.add("ws")
    if ws_page and ws_page.get("filtered_defects"):
        page_layers.add("wsf")
    return page_layers


def _slide_side_panel(marks: list[dict], l3_boxes: list[dict],
                      ws_page: dict | None, l2_issues_page: list[dict],
                      l3_items_page: list[dict], l3_meta_page: dict | None,
                      cross_refs_page: list[dict]) -> str:
    legend = _slide_legend(marks)
    l3_box_legend = _l3_box_legend(l3_boxes)
    ws_legend = _whitespace_slide_legend(ws_page)
    l3_panel = _l3_page_panel(l3_items_page, l3_meta_page)
    l2_panel = _l2_page_panel(l2_issues_page)
    cross_panel = _cross_page_pointer(cross_refs_page)
    extras = [x for x in (l3_box_legend, ws_legend, l2_panel, l3_panel,
                          cross_panel) if x]
    if legend and extras:
        legend = '<div class="grp-title" style="margin-top:0">L1 问题</div>' + legend
    if l3_box_legend:
        l3_box_legend = ('<div class="grp-title l3-leg-title">L3 问题定位</div>'
                         + l3_box_legend)
    if ws_legend and any((legend, l3_box_legend, l2_panel, l3_panel, cross_panel)):
        ws_legend = '<div class="grp-title ws-leg-title">留白检测</div>' + ws_legend
    if not (legend or extras):
        return ""
    return (f'<div class="page-side">{legend}{l3_box_legend}'
            f'{ws_legend}{l2_panel}{l3_panel}{cross_panel}</div>')


def _mark_covers_region(mark: dict, checks: set, ids: set, region: dict) -> bool:
    if (mark.get('unverified') or not ids or mark.get('checker') not in checks
            or ids != set(mark.get('object_ids') or []) or not mark.get('regions')):
        return False
    # The same object must also be visibly in this region.
    rs = mark['regions']
    left = min(r['left'] for r in rs)
    top = min(r['top'] for r in rs)
    right = max(r['left'] + r['width'] for r in rs)
    bottom = max(r['top'] + r['height'] for r in rs)
    inter_w = max(0, min(right, region['left'] + region['width']) - max(left, region['left']))
    inter_h = max(0, min(bottom, region['top'] + region['height']) - max(top, region['top']))
    return (inter_w * inter_h) / (region['width'] * region['height']) >= .6


def _l1_audit_drawn(audit: dict, marks: list[dict], region: dict) -> bool:
    for flag in audit.get('l1_flags') or []:
        checks = {r.get('check') for r in flag.get('charge_refs') or []}
        ids = set(flag.get('object_ids') or [])
        if any(_mark_covers_region(mark, checks, ids, region) for mark in marks):
            return True
    return False


def _l3_dedup_fallback_boxes(items: list[dict], marks: list[dict]) -> list[dict]:
    """Keep the original L3 locator unless its charged L1 instance is drawn.

    Scoring ownership and visible localization are separate: a hidden checker,
    missing geometry or the report's L1 display limit must never erase both.
    Unknown historical instance identity therefore retains the original box.
    """
    boxes, seen = [], set()
    for item in items:
        for audit in item.get('l1_dedup_audit') or []:
            obs = audit.get('original_evidence') or {}
            region = _norm_box_to_pct(obs.get('bbox'))
            if not region or obs.get('polarity') != 'negative':
                continue
            if _l1_audit_drawn(audit, marks, region):
                continue
            key = (item.get('dimension'), obs.get('reason_code'),
                   tuple(obs.get('bbox') or []), obs.get('observation'))
            if key not in seen:
                seen.add(key)
                boxes.append(dict(region=region, dimension=item.get('dimension'),
                                  reason_code=obs.get('reason_code'), polarity='negative',
                                  observation=obs.get('observation') or '', source='l1_dedup_fallback'))
    return boxes



def _slide_ws_header_note(ws_page: dict | None) -> str:
    if not ws_page:
        return ""
    ws_label = ws_page.get("label")
    filtered_count = len(ws_page.get("filtered_defects") or [])
    filtered_bit = f' · {filtered_count} 已过滤' if filtered_count else ""
    if ws_label == "ISSUE":
        return (f'<span class="page-ws">留白 ISSUE · '
                f'{len(ws_page.get("defects") or [])} 有效框{filtered_bit}</span>')
    if ws_label == "UNCERTAIN":
        return '<span class="page-ws-u">留白不确定</span>'
    if ws_label == "NORMAL":
        return f'<span class="page-ws-ok">留白正常{filtered_bit}</span>'
    return ""



def _slide_header_notes(marks: list[dict], page_l2: list[dict],
                        ws_page: dict | None, l3_items_page: list[dict],
                        meta: dict, lang="zh") -> str:
    notes = []
    en = lang == "en"
    failed_marks = [mark for mark in marks if not mark.get("unverified")]
    pending_marks = [mark for mark in marks if mark.get("unverified")]
    if failed_marks:
        notes.append(f'<span class="page-flag">{len(failed_marks)} {"issues" if en else "处未通过"}</span>')
    if pending_marks:
        notes.append(f'<span class="page-pending">{len(pending_marks)} {"to review" if en else "处待复核"}</span>')
    if page_l2:
        notes.append(f'<span class="page-l2">L2 {len(page_l2)} {"findings" if en else "处文字问题"}</span>')
    ws_note = _slide_ws_header_note(ws_page)
    if ws_note:
        notes.append(f'<span class="page-ws">Whitespace: {_e(ws_page.get("label"))}</span>' if en else ws_note)
    page_score = _l3_slide_score(l3_items_page, meta)
    if page_score is not None:
        role = l3_role_name(meta.get("primary_role")) if meta.get("primary_role") else ""
        if en:
            role = meta.get("primary_role") or ""
        role_bit = f' · {_e(role)}' if role and role != "—" else ""
        notes.append(
            f'<span class="page-l3">L3 {_fmt(page_score, 2)}/5{role_bit}</span>'
        )
    return "".join(notes)



def _slide_l3_boxes(index: int, result: dict, l3_items: dict, l3_meta: dict,
                    ws_page: dict | None, marks: list[dict]) -> list[dict]:
    l3_boxes = _l3_evidence_boxes(l3_items.get(index) or [])
    if not (result.get("l3_visualization_provenance") or {}).get("historical_reference"):
        l3_boxes = _deduplicate_l3_whitespace_boxes(l3_boxes, ws_page)
    l3_boxes += _l3_defect_pass_boxes(l3_meta.get(index))
    l3_boxes += _l3_dedup_fallback_boxes(l3_items.get(index) or [], marks)
    return l3_boxes


def _english_l3_boxes_html(boxes: list[dict]) -> list[str]:
    parts = []
    for n, box in enumerate(boxes, 1):
        title = str(box.get("reason_code") or box.get("dimension") or "Visual issue").replace("_", " ")
        if box.get("source") == "l1_dedup_fallback":
            title = "Reference only (no L3 deduction) · " + title
        parts.append(
            '<div class="page-legend-item l3box">'
            f'<span class="ann-num-l3 static">L3-{n}</span><div><b>{_e(title)}</b>'
            f'<div class="hint">{_e(box.get("observation"))}</div></div></div>'
        )
    return parts


def _english_dim_card_html(dim: dict) -> str:
    name = str(dim.get("dimension") or "Dimension").replace("_", " ").capitalize()
    observations = []
    for obs in dim.get("evidence") or []:
        tone = {"positive": "pos", "negative": "neg"}.get(obs.get("polarity"), "")
        observations.append(f'<div class="l3-ev {tone}">{_e(obs.get("observation"))}</div>')
    for audit in dim.get("l1_dedup_audit") or []:
        original = audit.get("original_evidence") or {}
        observations.append('<div class="hint">No duplicate L3 deduction: '
                            + _e(original.get("observation")) + '</div>')
    score = dim.get("score")
    color = _tone(score, 5) if isinstance(score, (int, float)) else "#95a5a6"
    score_html = f'<span class="l3-dim-score" style="color:{color}">{_fmt(score, 1)}/5</span>'
    return (
        f'<details class="l3-dim {_l3_score_band(score)}">'
        + _l3_dim_summary(_e(name), score_html)
        + f'<div class="l3-dim-body">{_e(dim.get("rationale"))}</div>'
        + "".join(observations) + '</details>'
    )


def _english_l3_panel_html(dimensions: list[dict], meta: dict) -> list[str]:
    if not (dimensions or meta):
        return []
    score = _l3_slide_score(dimensions, meta)
    page_color = _tone(score, 5) if isinstance(score, (int, float)) else "#95a5a6"
    parts = [
        '<div class="l3-page"><div class="l3-page-head"><b>L3 Visual quality</b>'
        f'<span class="l3-page-score" style="color:{page_color}">{_fmt(score)}/5</span></div>'
        f'<div class="l3-page-meta">{_e(meta.get("primary_role"))}</div>'
        f'<div class="hint">{_e(meta.get("style_intent_summary"))}</div>'
    ]
    ordered = sorted(dimensions, key=lambda d: d.get("score") if d.get("score") is not None else 6)
    parts.extend(_english_dim_card_html(dim) for dim in ordered)
    parts.append('</div>')
    return parts


def _english_slide_panel(marks, boxes, whitespace, issues, dimensions, refs, meta):
    parts = [_slide_legend(marks, "en"), *_english_l3_boxes_html(boxes)]
    if whitespace:
        parts.append(f'<div class="grp-title">Whitespace · {_e(whitespace.get("label"))}</div>')
        for n, item in enumerate(whitespace.get("defects") or [], 1):
            parts.append(f'<p>W{n} · {_e(item.get("reason_code") or "Excess whitespace")}</p>')
    for issue in issues:
        parts.append(f'<div class="l2-issue"><b>{_e(issue.get("part")).upper()}</b> '
                     f'{_e(issue.get("detail"))}<div class="hint">{_e(issue.get("note"))}</div></div>')
    parts.extend(_english_l3_panel_html(dimensions, meta))
    for ref in refs:
        pages = ", ".join(map(str, ref["pages"]))
        parts.append(f'<a class="cross-ref" href="#{_e(ref["anchor"])}">Cross-slide finding · {_e(pages)}</a>')
    return f'<div class="page-side">{"".join(parts)}</div>' if any(parts) else ""


def _review_notes(result, page, en):
    notes = []
    for review in result.get("reviewed_corrections") or []:
        if review.get("page") != page:
            continue
        heading = "Manual review" if en else "人工复核"
        if review.get("removed_finding"):
            heading += " · Finding withdrawn" if en else " · 已撤销误报"
        distance = (review.get("measurement") or {}).get("min_solid_ink_pixel_distance")
        detail = _e(review.get("reason"))
        if distance is not None:
            detail += (" Minimum ink separation: " if en else " 可见笔画最小间距：") + _fmt(distance, 0) + " px"
        notes.append(f'<details class="overlap-review"><summary>{heading}</summary><p>{detail}</p></details>')
    return "".join(notes)


def _render_slide_side(result, index, marks, l3_boxes, ws_page, page_l2,
                       l3_items_page, l3_meta_page, refs, en):
    if en:
        for mark in marks:
            code = mark["checker"]
            mark["title"] = L1_EN.get(code, code)
            mark["detail"] = mark["detail"].replace("溢出 ", "Overflow ").replace("对比度 ", "Contrast ")
        side = _english_slide_panel(marks, l3_boxes, ws_page, page_l2, l3_items_page, refs, l3_meta_page or {})
    else:
        side = _slide_side_panel(marks, l3_boxes, ws_page, page_l2, l3_items_page, l3_meta_page, refs)
    review = _review_notes(result, index + 1, en)
    if review:
        start = '<div class="page-side">'
        side = start + review + (side.removeprefix(start) if side else '</div>')
    return side


def _render_slide_image(url, label, marks, l3_boxes, ws_page, page_layers, lang, en):
    if not url:
        return ""
    overlay = _overlay_boxes(marks, lang) + _overlay_l3_boxes(l3_boxes)
    if not en or (ws_page or {}).get("defects"):
        overlay += _overlay_whitespace_boxes(ws_page)
    return (
        f'<div class="ann-stage">{_page_toggles(page_layers, lang)}'
        f'<div class="ann-frame"><img src="{url}" alt="{label}">'
        f'{overlay}</div></div>'
    )


def _render_single_slide_card(index, path, result, ctx, layers, lang):
    en = lang == "en"
    url = _image_data_url(path) if path else None
    label = f"Slide {index + 1}" if en else f"第 {index + 1} 页"
    marks = ctx["marks"].get(index) or []
    ws_page = ctx["ws"].get(index)
    l3_meta_page = ctx["l3_meta"].get(index)
    l3_items_page = ctx["l3_items"].get(index) or _l3_flatten_dimension_results(l3_meta_page or {})
    page_l2 = ctx["l2"].get(index) or []
    l3_boxes = _slide_l3_boxes(index, result, {index: l3_items_page}, ctx["l3_meta"], ws_page, marks)
    page_layers = _slide_page_layers(marks, l3_boxes, ws_page)
    side = _render_slide_side(
        result, index, marks, l3_boxes, ws_page, page_l2,
        l3_items_page, l3_meta_page, ctx["cross"].get(index) or [], en,
    )
    if url:
        layers |= page_layers
    image = _render_slide_image(url, label, marks, l3_boxes, ws_page, page_layers, lang, en)
    body = (f'<div class="page-annot">{image}{side}</div>' if side else image) if image else side
    page_score = ctx["pages"].get(index, {}).get("page_score")
    note = _slide_header_notes(marks, page_l2, ws_page, l3_items_page, l3_meta_page or {}, lang)
    if page_score is not None and not l3_items_page and not l3_meta_page:
        note = f'<span class="page-l3" style="color:{_tone(page_score, 1)}">L1 · {100*page_score:.1f} / 100</span>'
    if path:
        note += f'<span class="mono">{_e(os.path.basename(path))}</span>'
    return (
        f'<div class="page-card" id="slide-{index + 1}">'
        f'<div class="page-header"><b>{label}</b><span>{note}</span></div>'
        f'{body}</div>'
    )


def _slide_cards(slide_images: list, result: dict | None = None,
                 layers: set[str] | None = None, lang="zh") -> str:
    result = result or {}
    layers = layers if layers is not None else set()
    ctx = {
        "marks": _collect_slide_marks(result, len(slide_images)),
        "ws": _whitespace_by_slide(result),
        "l3_items": _l3_group_per_item(result),
        "l3_meta": _l3_index_slide_results(result),
        "l2": _l2_page_issues(result.get("l2") or {}, len(slide_images), include_cross=False),
        "cross": _cross_page_refs_by_slide(result, len(slide_images)),
        "pages": {
            row["slide"]: row
            for row in ((result.get("l1") or {}).get("per_slide") or {}).get("slides") or []
        },
    }
    return "".join(
        _render_single_slide_card(index, path, result, ctx, layers, lang)
        for index, path in enumerate(slide_images)
    )


def _deck_visual_consistency_item(result: dict) -> dict | None:
    l3 = result.get("l3") or {}
    deck_dimensions = l3.get("deck_dimension_results") or {}
    item = deck_dimensions.get("deck_visual_consistency")
    if isinstance(item, dict):
        return item
    for candidate in l3.get("per_item") or []:
        if (isinstance(candidate, dict)
                and candidate.get("dimension") == "deck_visual_consistency"):
            return candidate
    return None


def _legacy_cross_page_indices(region, slide_count: int) -> list[int]:
    """Recover 1-based page references from pre-v4.1 free-text regions."""
    text = str(region or "")
    if not re.search(r"(?i)\bslide\b|\bP\d|页", text):
        return []
    page_numbers: list[int] = []
    for start, end in re.findall(
            r"(?i)(\d+)\s*[-–—至到]\s*(?:slide\s*|P\s*|第\s*)?(\d+)",
            text):
        first, last = int(start), int(end)
        if first <= last and last - first <= slide_count:
            page_numbers.extend(range(first, last + 1))
    page_numbers.extend(int(value) for value in re.findall(r"\d+", text))
    indices = set()
    for page_number in page_numbers:
        index = page_number - 1
        if 0 <= index < slide_count:
            indices.add(index)
    return sorted(indices)


def _cross_page_grid(
        indices: list[int], slide_images: list, alt_prefix: str, lang="zh") -> str:
    pages = []
    for index in indices:
        if not (0 <= index < len(slide_images)) or not slide_images[index]:
            continue
        url = _thumbnail_data_url(slide_images[index])
        if not url:
            continue
        title = f"Slide {index + 1}" if lang == "en" else f"第 {index + 1} 页"
        pages.append(
            '<figure class="cross-page">'
            f'<div class="ann-frame"><img src="{url}" '
            f'alt="{_e(alt_prefix)}{title}"></div>'
            f'<figcaption><a href="#slide-{index + 1}">'
            f'{title}</a></figcaption></figure>'
        )
    if not pages:
        if lang == "en":
            return '<div class="cross-page-missing">No comparison images available.</div>'
        return '<div class="cross-page-missing">该条问题没有可用的对比页码或渲染图。</div>'
    return '<div class="cross-page-grid">' + "".join(pages) + "</div>"


_CROSS_TEXT_ANCHOR = "cross-text"
_CROSS_VISUAL_ANCHOR = "cross-visual"


def _cross_page_text_issues(result: dict, slide_count: int) -> list[dict]:
    findings = ((result.get("l2") or {}).get("l2e") or {}).get(
        "cross_findings") or []
    issues: list[dict] = []
    for number, item in enumerate(findings, 1):
        if not isinstance(item, dict):
            continue
        indices: list[int] = []
        for page in item.get("slides") or []:
            index = _l2_page_index(page, slide_count)
            if index is not None and index not in indices:
                indices.append(index)
        issues.append({"number": number, "indices": indices, "item": item})
    return issues


def _cross_page_text_section(
        result: dict, slide_images: list, lang="zh") -> tuple[str, int]:
    """Show L2e cross-page claims beside every page used for the comparison."""
    rows = []
    en = lang == "en"
    for issue in _cross_page_text_issues(result, len(slide_images)):
        number, indices, item = (
            issue["number"], issue["indices"], issue["item"])
        page_chips = "".join(
            f'<a class="page-chip" href="#slide-{index + 1}">'
            f'{index + 1}</a>' for index in indices
        ) or "—"
        claims = []
        evidence = list(item.get("evidence") or [])
        pages = [index + 1 for index in indices]
        for position, raw in enumerate(evidence):
            if isinstance(raw, dict):
                page = raw.get("page")
                claim = raw.get("text") or ""
            else:
                page = pages[position] if position < len(pages) else None
                claim = str(raw)
            label = f"第 {page} 页 claim" if page is not None else "页面 claim"
            if en:
                label = f"Slide {page}" if page is not None else "Claim"
            claims.append(
                f'<div class="cross-claim"><b>{_e(label)}: </b>{_e(claim)}</div>')
        claim_body = (
            '<div class="cross-claims">' + "".join(claims) + "</div>"
            if claims else "")
        detector = _l2_detector_name(item.get("detector"))
        meta = [
            f"问题 {number}",
            l2_finding_name(item.get("code")),
            f"L2 · {detector}",
        ]
        if en:
            meta = [f"L2 · Issue {number}", str(item.get("code") or "Coherence").replace("_", " ")]
        grid = _cross_page_grid(indices, slide_images, "" if en else "跨页文字问题涉及的", lang)
        rows.append(
            f'<div class="cross-issue-row" id="{_CROSS_TEXT_ANCHOR}-{number}">'
            f'<div>{grid}</div>'
            '<div class="cross-issue-card cross-issue-text">'
            f'<div class="cross-issue-title">{_e(" · ".join(meta))}</div>'
            f'<div class="cross-page-links"><span>{"Compare" if en else "对比页"}</span>{page_chips}</div>'
            f'<div class="cross-observation">{_e(item.get("detail") or "")}</div>'
            f'{claim_body}</div></div>'
        )
    if not rows:
        return (
            '<div class="cross-ok"><b>未发现章节错序、页间 claim 互斥或整段复述。</b></div>',
            0,
        )
    return "".join(rows), len(rows)


def _cross_page_visual_issues(result: dict, slide_count: int) -> list[dict]:
    item = _deck_visual_consistency_item(result)
    if not item:
        return []
    issues: list[dict] = []
    for evidence in item.get("evidence") or []:
        if not isinstance(evidence, dict):
            continue
        code = str(evidence.get("reason_code") or "")
        polarity = evidence.get("polarity")
        if polarity == "positive":
            continue
        if polarity != "negative" and (not code or code.startswith("deck_pos_")):
            continue
        indices: list[int] = []
        for raw_index in evidence.get("slide_indices") or []:
            if (isinstance(raw_index, int) and not isinstance(raw_index, bool)
                    and 0 <= raw_index < slide_count
                    and raw_index not in indices):
                indices.append(raw_index)
        if not indices:
            indices = _legacy_cross_page_indices(
                evidence.get("region"), slide_count)
        issues.append({
            "number": len(issues) + 1,
            "indices": indices,
            "evidence": evidence,
            "code": code,
        })
    return issues


def _cross_page_visual_section(
        result: dict, slide_images: list, lang="zh") -> tuple[str, int]:
    """Show each negative cross-page finding beside the pages it compares."""
    item = _deck_visual_consistency_item(result)
    if not item:
        return (
            '<div class="empty">本次没有“跨页视觉系统一致性”评测结果。</div>',
            0,
        )

    issues = _cross_page_visual_issues(result, len(slide_images))
    if not issues:
        rationale = str(item.get("rationale") or "").strip()
        detail = (
            f'<div class="hint" style="margin-top:6px">{_e(rationale)}</div>'
            if rationale else ""
        )
        return (
            '<div class="cross-ok"><b>未发现需要对照展示的跨页视觉问题。</b>'
            f'{detail}</div>',
            0,
        )

    rows = []
    rationale = str(item.get("rationale") or "").strip()
    score = item.get("score")
    confidence = item.get("confidence")
    for issue in issues:
        number, indices = issue["number"], issue["indices"]
        evidence, code = issue["evidence"], issue["code"]
        en = lang == "en"
        page_grid = _cross_page_grid(indices, slide_images, "" if en else "跨页视觉问题涉及的", lang)
        page_chips = "".join(
            f'<a class="page-chip" href="#slide-{index + 1}">'
            f'{index + 1}</a>' for index in indices
        ) or "—"
        observation = str(evidence.get("observation") or "").strip()
        code_name = l3_reason_code(code) if code else "跨页视觉问题"
        meta = [f"问题 {number}", code_name]
        if en:
            meta = [f"L3 · Issue {number}", (code or "Visual consistency").replace("_", " ")]
        if isinstance(score, (int, float)):
            meta.append(f"{_fmt(score, 1)}/5")
        if confidence:
            meta.append(f"Confidence: {confidence}" if en else f"置信度 {confidence}")
        rows.append(
            f'<div class="cross-issue-row" id="{_CROSS_VISUAL_ANCHOR}-{number}">'
            f'<div>{page_grid}</div>'
            '<div class="cross-issue-card">'
            f'<div class="cross-issue-title">{_e(" · ".join(meta))}</div>'
            f'<div class="cross-page-links"><span>{"Compare" if en else "对比页"}</span>{page_chips}</div>'
            f'<div class="cross-observation">{_e(observation)}</div>'
            + (
                f'<div class="cross-rationale"><b>{"Rationale: " if en else "整套判断："}</b>{_e(rationale)}</div>'
                if rationale else ""
            )
            + '</div></div>'
        )
    return "".join(rows), len(issues)


def _cross_page_refs_by_slide(result: dict,
                              slide_count: int) -> dict[int, list[dict]]:
    """Index cross-page findings by the slides they reference."""
    refs: dict[int, list[dict]] = {}
    groups = (
        ("内容", _CROSS_TEXT_ANCHOR,
         [(issue["number"], issue["indices"],
           l2_finding_name((issue["item"] or {}).get("code")))
          for issue in _cross_page_text_issues(result, slide_count)]),
        ("视觉", _CROSS_VISUAL_ANCHOR,
         [(issue["number"], issue["indices"],
           l3_reason_code(issue["code"]) if issue["code"] else "跨页视觉问题")
          for issue in _cross_page_visual_issues(result, slide_count)]),
    )
    for kind, anchor, issues in groups:
        for number, indices, name in issues:
            for index in indices:
                refs.setdefault(index, []).append({
                    "kind": kind,
                    "name": name,
                    "anchor": f"{anchor}-{number}",
                    "pages": [other + 1 for other in indices if other != index],
                })
    return refs


def _cross_page_pointer(refs: list[dict]) -> str:
    if not refs:
        return ""
    rows = []
    for ref in refs:
        pages = ref["pages"]
        compare = (f'<span class="hint">对照第 '
                   f'{"、".join(str(page) for page in pages)} 页</span>'
                   if pages else "")
        rows.append(
            f'<a class="cross-ref" href="#{ref["anchor"]}">'
            f'<span class="cross-ref-kind">{_e(ref["kind"])}</span>'
            f'<span class="cross-ref-name">{_e(ref["name"])}</span>'
            f'{compare}</a>'
        )
    return (
        '<div class="page-cross">'
        '<div class="page-cross-head"><b>跨页问题</b>'
        f'<span class="page-cross-count">{len(refs)} 项涉及本页</span></div>'
        + "".join(rows)
        + '<div class="hint">跨页结论要对照多页才成立，完整依据在“跨页问题”卡片，'
          "点条目可跳过去。</div>"
        '</div>'
    )


def _cross_page_section(
        result: dict, slide_images: list, lang="zh") -> tuple[str, int]:
    """Put textual claim conflicts and visual consistency in one place."""
    text_body, text_count = _cross_page_text_section(result, slide_images, lang)
    visual_body, visual_count = _cross_page_visual_section(result, slide_images, lang)
    if lang == "zh":
        intro, text_title, visual_title = "点击页码可跳到逐页预览。", "内容与叙事（L2）", "视觉系统一致性（L3）"
    else:
        intro = "Select a slide number to open the preview."
        text_title, visual_title = "Content and narrative (L2)", "Visual consistency (L3)"
        if not text_count:
            text_body = '<div class="cross-ok"><b>No cross-slide text findings recorded.</b></div>'
        if not visual_count:
            rationale = (_deck_visual_consistency_item(result) or {}).get("rationale")
            visual_body = ('<div class="cross-ok"><b>No cross-slide visual findings recorded.</b>'
                           f'<div class="hint">{_e(rationale)}</div></div>')
    body = (f'<div class="cross-intro">{intro}</div>'
            f'<div class="grp-title">{text_title}</div>{text_body}'
            f'<div class="grp-title">{visual_title}</div>{visual_body}')
    return body, text_count + visual_count


# Inline both resources so the exported report works offline as a single file.
CSS = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
SCRIPT = Path(__file__).with_name("report.js").read_text(encoding="utf-8")


def _fold_card(title: str, body: str, *, badge: str = "",
               opened: bool = False, anchor: str = "") -> str:
    """A full-width report section that can be collapsed."""
    open_attr = " open" if opened else ""
    anchor_attr = f' id="{_e(anchor)}"' if anchor else ""
    return (
        f'<details class="card layer-card"{anchor_attr}{open_attr}>'
        f'<summary class="layer-head"><span class="section-title">{_e(title)}</span>'
        f'{badge}</summary>'
        f'<div class="layer-body">{body}</div></details>'
    )


def _sub_fold_card(title: str, body: str, *, badge: str = "") -> str:
    """A collapsed sub-section nested inside a layer card."""
    return (
        '<details class="subfold">'
        f'<summary class="subfold-head"><span>{_e(title)}</span>{badge}</summary>'
        f'<div class="subfold-body">{body}</div></details>'
    )


def _signals_card(result: dict) -> str:
    """Display measured evidence without counting it toward the score.

    Collapsed by default and badged unscored rather than given a score-shaped
    number, because everything else on this page is a score and a reader
    skimming it will assume this is one too.
    """
    checks = (result.get("signals") or {}).get("checks") or []
    if not checks:
        return ""
    rows = []
    for check in checks:
        name = l1_check_name(check.get("checker"))
        score = check.get("score")
        value = ("未测" if check.get("status") == "na"
                 else (f"{float(score):.3f}"
                       if isinstance(score, (int, float)) else "—"))
        rows.append(
            '<div class="l1-item l1s-item notice">'
            f'<div class="l1-title">{_e(name)}'
            f'<span class="l1s-share">{_e(value)}</span></div>'
            f'<div class="l1-purpose">{_e(check.get("message") or "")}</div>'
            '</div>')
    return (
        '<details class="l1s-card">'
        '<summary><span>证据信号'
        '<span class="l1s-share">不计分</span></span>'
        f'<span class="layer-score muted">{len(rows)} 项</span></summary>'
        f'<div class="l1-grid">{"".join(rows)}</div></details>'
    )


def _historical_bbox_note(visual_provenance: dict) -> str:
    if not visual_provenance.get("historical_reference"):
        return ""
    revision = (
        _e(visual_provenance["evidence_revision"])
        if visual_provenance.get("evidence_revision")
        else "原证据和分数未重新判定。"
    )
    return (
        '<div class="warn-box">蓝色 L3 框是历史判定的参考定位：原评测使用 '
        f'{_e(visual_provenance.get("evidence_renderer"))}，当前页面使用 '
        f'{_e(visual_provenance.get("display_renderer"))}。'
        '框保留原始 0–1000 归一化坐标，跨渲染环境可能有视觉偏移；'
        f'{revision}没有合成总分。</div>'
    )


def _l2_run_state(l2: dict) -> str:
    l2_parts = [
        name for name, key, flag in (
            ("L2a", "l2a", "numeric_measurable"),
            ("L2b", "l2b", "available"),
            ("L2c", "l2c", "available"),
            ("L2d", "l2d", "available"),
            ("L2e", "l2e", "available"),
        )
        if (l2.get(key) or {}).get(flag)
    ]
    return "＋".join(l2_parts) if l2_parts else "未测"


def _font_usage_table(items: list) -> str:
    status_map = {
        "exact": "原字体",
        "approved_substitute": "认可替代",
        "risky_substitute": "高风险替代",
        "missing": "缺失",
    }
    font_rows = []
    for item in items:
        pages = "、".join(str(p) for p in (item.get("pages") or [])) or "—"
        item_status = status_map.get(
            item.get("status"), item.get("status") or "未知")
        font_rows.append(
            "<tr>"
            f"<td>{_e(item.get('font'))}</td>"
            f"<td>{_e(item.get('resolved_font') or '—')}</td>"
            f"<td>{_e(item_status)}</td><td>{_e(pages)}</td>"
            f"<td>{_fmt(item.get('characters'), 0)}</td></tr>"
        )
    if not font_rows:
        return '<div class="empty">没有可展示的字体使用记录。</div>'
    return (
        '<table><thead><tr><th>原字体</th><th>实际字体</th><th>状态</th>'
        '<th>影响页</th><th>字符数</th></tr></thead><tbody>'
        + "".join(font_rows) + "</tbody></table>"
    )


def _font_section_data(env: dict) -> tuple[str, str, str]:
    fonts_missing = env.get("fonts_missing")
    if fonts_missing is None:
        font_note = "未检查"
    elif fonts_missing:
        font_note = ", ".join(fonts_missing)
    else:
        font_note = "无缺失"
    font_restore = env.get("font_restoration") or {}
    font_status_labels = {
        "complete": "全部原字体可用",
        "substituted": "部分使用已认可替代字体",
        "degraded": "存在高风险替代或缺失",
        "unknown": "未能确认",
    }
    font_status = font_status_labels.get(
        font_restore.get("status"), font_restore.get("status") or "未检查"
    )
    font_table = _font_usage_table(font_restore.get("items") or [])
    font_body = (
        f'<div class="warn-box"><b>{_e(font_status)}</b>；共识别 '
        f'{_fmt(font_restore.get("fonts_used"), 0)} 种实际使用字体。'
        f'字体包：<span class="mono">{_e(font_restore.get("font_bundle_id") or "未知")}</span>。'
        '高风险替代或缺失可能影响相关页面的换行、溢出和视觉判断。</div>'
        f'{font_table}'
    )
    return font_note, font_status, font_body


def _l3_section_body(result: dict, *, per_slide_on_pages: bool) -> str:
    ws = result.get("whitespace_detect") or {}
    ws_badge = ""
    if ws.get("available"):
        ws_pages, _ = _whitespace_applicable_pages(result)
        ws_badge = (
            f'<span class="layer-score muted">ISSUE '
            f'{sum(p.get("label") == "ISSUE" for p in ws_pages)}/'
            f'{len(ws_pages)}</span>'
            if ws_pages else '<span class="layer-score muted">不适用</span>'
        )
    alignment = result.get("alignment_detect") or {}
    alignment_badge = ""
    if alignment.get("available"):
        alignment_badge = (
            f'<span class="layer-score muted">ISSUE '
            f'{len(alignment.get("issue_pages") or [])}/'
            f'{int(alignment.get("page_count") or 0)}</span>'
        )
    blend = (result.get("l3") or {}).get("evidence_blend") or result.get("l3_blend") or {}
    ws_title = (
        "过分留白检测（L3 独立扣分项）"
        if blend.get("whitespace")
        else "过分留白检测（按本报告规则版本计分）"
    )
    # card instead of as siblings of it.
    return (
        _l3_block(result, per_slide_on_pages=per_slide_on_pages)
        + _sub_fold_card(ws_title, _whitespace_block(result), badge=ws_badge)
        + _sub_fold_card("对齐混合裁决（规则候选 + VLM 复核）",
                         _alignment_block(result), badge=alignment_badge)
    )


def _boundary_disclaimer_html(result: dict, env: dict, l3: dict,
                              l2_state: str, font_note: str,
                              font_status: str) -> str:
    signal_count = len((result.get("signals") or {}).get("checks") or [])
    l3_validation_boundary = (
        "" if str(l3.get("anchor_mode") or "").startswith("anchorless_") else
        f'<b>L3 validated={str(bool(l3.get("l3_validated"))).lower()}</b>：'
        '未经人工一致性验证，观感分适合同模型同 rubric 下横向比较，'
        '不宜作为绝对质量结论。<br>'
    )
    signal_note = (
        f'<b>证据信号 {signal_count} 项</b>：'
        '中文标点规范与内容密度每次运行都测量，用于解释 L3 的判断，'
        '本身权重为零，不参与任何加权。<br>'
        if signal_count else ""
    )
    return (
        '<div class="disclaimer">'
        f'<b>L2 本次运行了 {l2_state}</b>：未运行的子层不代表通过，只代表没测。'
        'L2a/L2b 判断内容是否忠于用户给的源材料，L2d 判断挂着外部出处的说法在外部'
        '资料里站不站得住，L2c 判断是否照做了用户要求，L2e 判断这些文字自己是否'
        '自洽——五者互不替代。<br>'
        f'{l3_validation_boundary}'
        + signal_note
        + f'渲染器：{_e(env.get("renderer"))} {_e(env.get("renderer_version"))}'
        f' @ {_fmt(env.get("render_dpi"), 0)}dpi，状态 {_e(env.get("render_status"))}；'
        f'{_render_compat_note(env.get("render_compat_detected"))}'
        f'文字排版：{_e(_text_layer_note(env.get("text_layer")))}；'
        f'字体缺失：{_e(font_note)}（来源 {_e(env.get("font_inventory_source"))}）；'
        f'字体还原状态：{_e(font_status)}。<br>'
        f'工具版本：ppt_eval {_e(env.get("ppt_eval_version"))}，'
        f' schema {_e(env.get("schema_version"))}，Python {_e(env.get("python"))}。'
        '</div>'
    )


def _banner_badges(rows, total, grade, score, color, tr):
    if total is None:
        parts = []
        for key, row in rows.items():
            value = row.get("score_100")
            label = _fmt(value) if value is not None else _report_status(row, tr)
            parts.append(f'<span class="grade-badge" style="color:{_tone(value)}">{key.upper()} · {_e(label)}</span>')
        return "".join(parts)
    if grade and score.get("verdict") != "INCOMPLETE":
        return f'<span class="grade-badge" style="color:{color}">{_e(grade)}</span>'
    if len(rows) == 3:
        return (f'<span class="grade-badge" style="color:{color}">—'
                f'<span class="grade-desc">{tr("Not graded", "未定级")}</span></span>')
    return ""


def _banner_note(result, rows, score, tr):
    if score.get("verdict") == "INCOMPLETE" and "layers" not in result:
        return tr("Incomplete evidence. Scores are diagnostic only.", "证据不完整，分数仅供诊断。")
    if any(row.get("status") == "provisional" for row in rows.values()):
        return tr("Provisional result based on available evidence.", "暂定分，仅依据已核验证据。")
    return ""


def _report_banner(result, rows, total, names, tr):
    """A layer score is never a substitute for an unavailable composite."""
    score = result.get("score") or {}
    headline = tr("Overall score", "综合得分")
    grade = score.get("grade") if "layers" not in result else None
    if total is None and len(rows) == 1:
        key, row = next(iter(rows.items()))
        headline, total = names[key], row.get("score_100")
    elif total is None:
        headline = tr("Layer scores", "分层得分")
    color = _tone(total)
    main = ""
    if total is not None:
        main = (f'<span class="top-score" style="color:{color}">{_fmt(total)}</span>'
                '<span class="top-unit">/ 100</span>')
    badges = _banner_badges(rows, total, grade, score, color, tr)
    gauge = (f'<div class="gauge"><div style="width:{max(0,min(total,100)):.2f}%;background:{color}"></div></div>'
             if total is not None else "")
    note = _banner_note(result, rows, score, tr)
    heading = f'<b>{headline}</b>' if len(rows) != 3 or total is None else ""
    return (f'<div class="card top"><div class="top-header">{heading}{main}{badges}</div>'
            f'{gauge}<div class="hint">{note}</div></div>')


def _report_status(row, tr):
    status = row.get("status") or "unavailable"
    return tr(status.capitalize(), {"pending": "待完成", "complete": "已完成", "error": "错误",
                                    "provisional": "暂定", "measured": "已测量"}.get(status, "未测"))


def _l1_per_slide_summary(result, pages, lang, tr):
    from .localized import _table

    ordered = sorted(pages, key=lambda p: p.get("page_score") if p.get("page_score") is not None else 2)
    entries = []
    for page in ordered:
        i = page["slide"] + 1
        value = page.get("page_score")
        label = tr(f"Slide {i}", f"第 {i} 页")
        score_text = _fmt(100 * value, 1) if value is not None else "—"
        entries.append(f'<a class="page-chip" href="#slide-{i}">{label} · {score_text}</a>')
    brief = tr("Slide scores · lowest first", "逐页得分 · 从低到高")
    out = f'<div class="grp-title">{brief}</div><div class="l1-pages">{"".join(entries)}</div>'
    if lang == "zh":
        breakdown = _l1_per_slide_block(result)
    else:
        rows = [
            (p["slide"] + 1, L1_EN.get(d.get("check"), d.get("check")), _fmt(100 * d["charged"]))
            for p in pages
            for d in (p.get("deduction") or {}).get("items") or []
            if d.get("charged")
        ]
        breakdown = _table(["Slide", "Check", "Points deducted (slide)"], rows, True)
    return out + _sub_fold_card(tr("Scoring details", "逐页计分明细"), breakdown)


def _l1_layer_details(result, lang, tr, full):
    body = _grouped_l1_table(result, lang) if full else _l1_table(result, lang)
    l1 = result.get("l1") or {}
    category_scores = _csr_rows(result, lang)
    if full and lang == "zh":
        return (body + '<div class="grp-title">分类得分</div>' + category_scores
                + _l1_score_flow_hint(result) + _signals_card(result)
                + '<details class="subfold" open><summary>L1 逐页长尾分布（参与 L1 计分）</summary>'
                + _l1_per_slide_block(result) + '</details>'
                + '<details class="subfold"><summary>L1 扣分合理性复核</summary>'
                + _l1_judge_block(result) + '</details>')
    if category_scores:
        body += _sub_fold_card(tr("Category scores", "分类得分"), category_scores)
    pages = (l1.get("per_slide") or {}).get("slides") or []
    if pages:
        body += _l1_per_slide_summary(result, pages, lang, tr)
    if lang == "zh":
        body += _signals_card(result)
        if l1.get("judge"):
            body += _sub_fold_card("L1 扣分合理性复核", _l1_judge_block(result))
    return body


def _non_l1_layer_details(result, key, lang, tr, has_images, full):
    from .localized import _table, content_panel, layer_sections, visual_panel

    per_slide = has_images and _l3_has_page_items(result)
    if full and result.get(key):
        if lang == "en":
            return content_panel(result[key]) if key == "l2" else visual_panel(result)
        return _l2_block(result) if key == "l2" else _l3_section_body(result, per_slide_on_pages=per_slide)
    sections = [
        f'<div class="grp-title">{_e(title)}</div>' + _table(headers, data, True)
        for title, headers, data in layer_sections(result, key, tr)
        if data
    ]
    if lang == "zh" and result.get(key):
        audit = _l2_block(result) if key == "l2" else _l3_section_body(result, per_slide_on_pages=per_slide)
        sections.append(_sub_fold_card("详细判定依据", audit))
    reason = (result.get(key) or {}).get("unavailable_reason")
    if reason:
        sections.insert(0, f'<div class="warn-box">{_e(reason)}</div>')
    return "".join(sections)


def _layer_details(result, key, lang, tr, has_images, full):
    if key == "l1":
        return _l1_layer_details(result, lang, tr, full)
    return _non_l1_layer_details(result, key, lang, tr, has_images, full)


def _reproducibility_card(result, lang, tr, full):
    from .localized import _table

    env = result.get("environment") or {}
    if full and lang == "zh":
        font_note, font_status, _ = _font_section_data(env)
        info = _boundary_disclaimer_html(
            result, env, result.get("l3") or {},
            _l2_run_state(result.get("l2") or {}), font_note, font_status,
        )
        return _fold_card(tr("Evaluation scope and reproducibility", "评测边界与可复现信息"), info)
    deck = result.get("deck") or {}
    config = result.get("configuration") or {}
    fields = [
        (tr("Profile", "评测模式"), result.get("preset") or (result.get("score") or {}).get("profile_id")),
        ("SHA256", deck.get("sha256") or config.get("deck")),
        (tr("Release", "发布版本"), config.get("release")),
        (tr("Renderer", "渲染器"), env.get("renderer") or env.get("render_status")),
        (tr("Render error", "渲染错误"), env.get("render_error")),
        ("L3", (result.get("l3") or {}).get("model")),
        ("Python", env.get("python")),
        (tr("Evaluated", "评测时间"), result.get("finished_at")),
    ]
    fields.extend((key.upper(), value.get("model")) for key, value in (config.get("services") or {}).items())
    rows = [(name, value) for name, value in fields if value]
    note = tr("Source quotations and model observations retain their original language.",
              "引用证据与模型观察保留原文。")
    info = f'<div class="hint">{note}</div>'
    if rows:
        info += _table([tr("Field", "项目"), tr("Value", "内容")], rows, True)
    return _fold_card(tr("Evaluation scope and reproducibility", "评测边界与可复现信息"), info)


def _font_restoration_card(env, lang, tr, full):
    from .localized import _table

    restoration = env.get("font_restoration") or {}
    if not (full or restoration or env.get("fonts_missing")):
        return ""
    font_rows = [
        (item.get("font"), item.get("resolved_font") or "—", item.get("status") or "—")
        for item in restoration.get("items") or []
    ]
    font_rows.extend((name, "—", tr("Missing", "缺失")) for name in env.get("fonts_missing") or [])
    fonts = _table([tr("Font", "字体"), tr("Resolved font", "实际字体"), tr("Status", "状态")], font_rows, True)
    _, status, zh_fonts = _font_section_data(env)
    badge = tr(restoration.get("status") or "Not checked", status)
    return _fold_card(
        tr("Font restoration", "字体还原情况"),
        fonts if lang == "en" else zh_fonts,
        badge=f'<span class="layer-score muted">{_e(badge)}</span>',
    )


def _audit_cards(result, lang, tr, full):
    env = result.get("environment") or {}
    return (
        _reproducibility_card(result, lang, tr, full)
        + _font_restoration_card(env, lang, tr, full)
    )


def _resolve_slide_images(result, slide_images):
    deck = result.get("deck") or {}
    images = list(
        slide_images if slide_images is not None
        else (result.get("artifacts") or {}).get("slide_images") or []
    )
    page_rows = ((result.get("l1") or {}).get("per_slide") or {}).get("slides") or []
    l3_slides = (result.get("l3") or {}).get("slide_results") or []
    count = max(len(images), deck.get("slide_count") or 0, len(page_rows), len(l3_slides))
    images.extend([None] * (count - len(images)))
    return images, count


def _report_header_meta(result, deck, count, full, tr):
    title = tr("Presentation Evaluation Report", "PPT 评测报告")
    meta = [_e(Path(deck.get("path") or "deck").name)]
    heading = title
    if full:
        source = result.get("merge_provenance") or {}
        heading = " · ".join(str(source[k]) for k in ("cohort", "title") if source.get(k)) or title
        meta[0] = tr("File: ", "文件：") + meta[0]
    if count:
        meta.append(tr(f"{count} slide" if count == 1 else f"{count} slides", f"页数：{count}"))
    if full:
        l2_state = _l2_run_state(result.get("l2") or {}).replace("未测", tr("Not measured", "未测"))
        meta.extend([
            'SHA256: <span class="mono">' + _e((deck.get("sha256") or "—")[:16]) + '</span>',
            "L2: " + _e(l2_state),
            tr("L3 model: ", "L3 模型：") + _e((result.get("l3") or {}).get("model") or "—"),
        ])
        if result.get("finished_at"):
            meta.append(tr("Generated ", "生成于 ") + _e(result["finished_at"]))
    if result.get("preset"):
        meta.append(_e(result["preset"]))
    return heading, meta


def _warning_banners(result, images, tr):
    banners = []
    if (result.get("environment") or {}).get("render_status") == "unavailable" and not any(images):
        warning = tr("Rendering failed. Pixel-based checks and slide previews are unavailable.",
                     "渲染失败，本次缺少依赖渲染图的检查和页面预览。")
        banners.append(f'<div class="warn-box">{warning}</div>')
    provenance = result.get("l3_visualization_provenance") or {}
    if provenance.get("historical_reference"):
        en_note = '<div class="warn-box">Historical L3 boxes may be displaced by renderer differences.</div>'
        banners.append(tr(en_note, _historical_bbox_note(provenance)))
    return banners


def _layer_card_section(result, key, name, row, rows_count, count, lang, tr, has_images, full):
    from .navigation import evidence_index, link_references

    value = row.get("score_100")
    caption = f"{_fmt(value)} / 100" if value is not None else _e(_report_status(row, tr))
    badge = f'<span class="layer-score" style="color:{_tone(value)}">{caption}</span>'
    body = _layer_details(result, key, lang, tr, has_images, full)
    if full:
        weights = result.get("report_weights") or (result.get("score") or {}).get("weights_used") or {}
        weight = weights.get(key)
        caption = tr("Weight ", "权重 ") + _fmt(weight) if weight is not None else ""
        is_prov = row.get("status") == "provisional" or (result.get(key) or {}).get("score_status") == "provisional"
        if is_prov:
            caption = tr("Provisional", "暂定分 · 仅已核验证据")
        if value is not None:
            badge = (f'<span class="layer-score" style="color:{_tone(value)}">{value:.1f}'
                     f'<span class="unit">{tr("/ 100", "分")}</span></span>')
        badge = f'<span class="layer-score-meta">{badge}<span class="layer-weight">{caption}</span></span>'
        body = evidence_index(result, key, count, tr) + link_references(body, count)
    if not body:
        return ""
    opened = not full and (key == "l1" or rows_count == 1)
    return _fold_card(name, body, badge=badge, anchor=key, opened=opened)


def _preview_and_cross_sections(result, images, count, lang, tr, full):
    sections = []
    cross, issues = _cross_page_section(result, images, lang)
    if issues or full:
        badge = (f'<span class="page-flag">{issues}</span>' if issues else
                 f'<span class="layer-score muted">{tr("No findings", "无问题")}</span>')
        sections.append(_fold_card(tr("Cross-slide findings", "跨页问题"), cross,
                                   badge=badge, opened=bool(issues)))
    drawn = set()
    slides = _slide_cards(images, result, drawn, lang)
    if slides or count or full:
        missing = not any(images) or 'class="ann-frame"' not in slides
        hint = tr("Slide previews unavailable. Check LibreOffice and the render log.",
                  "没有可用的页面预览，请检查 LibreOffice 和渲染日志。")
        controls = f'<p class="hint">{hint}</p>' if missing else _global_toggles(drawn, lang)
        sections.append(_fold_card(
            tr("Slide previews", "逐页预览"),
            controls + f'<div id="slides">{slides}</div>',
            opened=True,
            anchor="preview",
            badge=f'<span class="layer-score muted">{count} {tr("slides", "页")}</span>',
        ))
    return sections


def render_html(result: dict, *, slide_images: list | None = None, lang: str = "en") -> str:
    """Use one interactive layout for kernel results and command-line runs."""
    from .localized import _layers

    if lang not in ("en", "zh"):
        raise ValueError("Report language must be en or zh")

    def tr(en, zh):
        return en if lang == "en" else zh

    deck = result.get("deck") or {}
    images, count = _resolve_slide_images(result, slide_images)
    rows, total = _layers(result)
    full = all(key in rows for key in ("l1", "l2", "l3"))
    names = {
        "l1": tr("L1 · Structural quality", "L1 · 基础质量检查"),
        "l2": tr("L2 · Content reliability", "L2 · 内容忠实度"),
        "l3": tr("L3 · Visual quality", "L3 · 主观观感与评判理由"),
    }
    if full:
        names = {key: name.replace(" · ", " ") for key, name in names.items()}
    heading, meta = _report_header_meta(result, deck, count, full, tr)
    sections = [_report_banner(result, rows, total, names, tr), *_warning_banners(result, images, tr)]
    has_images = any(images)
    for key, name in names.items():
        if key in rows:
            card = _layer_card_section(result, key, name, rows[key], len(rows), count, lang, tr, has_images, full)
            if card:
                sections.append(card)
    sections.extend(_preview_and_cross_sections(result, images, count, lang, tr, full))
    sections.append(_audit_cards(result, lang, tr, full))

    doc_title = tr("L1/L2/L3 Full Report", "L1/L2/L3 完整报告") if full else meta[0]
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(heading)} · {doc_title}</title>
<style>{CSS}</style></head><body><div class="wrap">
<h1>{_e(heading)}</h1>
<div class="meta">{" ｜ ".join(meta)}</div>
{"".join(sections)}
</div>
<div class="zoom-overlay" id="zoom" hidden>
  <div class="zoom-inner"></div>
  <div class="zoom-tip">{tr("Click anywhere or press Esc to close", "点击任意处或按 Esc 关闭")}</div>
</div>
<div id="evidence-return-bar" class="evidence-return-bar" hidden><span id="evidence-return-label"></span>
<button type="button" data-evidence-return>{tr("Return to evidence", "返回刚才的证据")}</button></div>
<script>{SCRIPT}</script>
</body></html>"""
