"""Shared report sections for HTML and Markdown. Never translate source evidence."""
from html import escape
from pathlib import Path
import re

from . import html as view
from . import labels


def _number(value):
    return f"{value:.2f}" if isinstance(value, (int, float)) else "—"


def _name(code):
    return str(code).replace("_", " ").capitalize() if code else "—"


def _md(value):
    text = " ".join(str(value).splitlines())
    return re.sub(r"([\\|`*_\[\]])", r"\\\1", escape(text, quote=False))


def _table(headers, rows, html):
    if html:
        def cells(tag, values):
            return "<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in values) + "</tr>"
        body = "".join(cells("td", row) for row in rows)
        return (f'<div class="twrap"><table><thead>{cells("th", headers)}</thead>'
                f'<tbody>{body}</tbody></table></div>')
    return "\n".join("| " + " | ".join(map(_md, row)) + " |"
                     for row in [headers, ["---"] * len(headers), *rows])


def _layers(result):
    if "layers" in result:
        return result["layers"], result.get("total_100")
    score = result.get("score") or {}
    components = {**(score.get("components") or {}), **(score.get("components_scored") or {})}
    rows = {}
    for key in ("l1", "l2", "l3"):
        value = components.get(key)
        if value is not None or result.get(key):
            rows[key] = dict(score_100=value * 100 if value is not None else None,
                             status="measured" if value is not None else "unavailable")
    return rows, score.get("total_100")


def _content_evidence(key, item, tr):
    evidence = item.get("evidence") or item.get("reason") or ""
    if key == "l2d":
        sources = list(item.get("cited_urls") or [])
        for passage in item.get("passages") or []:
            if isinstance(passage, dict):
                sources.extend([passage.get("source"), passage.get("url"), passage.get("text")])
        parts = [evidence, item.get("miss_reason_text"), *sources]
        evidence = " · ".join(str(v) for v in parts if v)
    if item.get("source_value") is not None:
        evidence = f"{tr('Source', '来源')}: {item['source_value']} {evidence}"
    return evidence


def _content_page(key, item):
    # Extractor locators are zero-based; model citations are one-based.
    if key in ("l2a", "l2b"):
        index = (item.get("locator") or {}).get("slide")
        return str(index + 1) if isinstance(index, int) else ""
    pages = item.get("slides") or [item.get("slide")]
    return ", ".join(str(p) for p in pages if isinstance(p, int))


def _content_verdict(code, tr):
    if not code:
        return ""
    zh = {
        "met": "满足",
        "unmet": "未满足",
        "partial": "部分满足",
        "support": "支持",
        "contradict": "反驳",
        "not_found": "未找到证据",
    }
    return tr(_name(code), zh.get(code, labels.l2_finding_name(code)))


def _content_row(key, title, item, tr):
    code = item.get("code") or item.get("verdict")
    text = item.get("text") or item.get("claim") or item.get("detail") or item.get("raw", "—")
    evidence = _content_evidence(key, item, tr)
    page = _content_page(key, item)
    verdict = _content_verdict(code, tr)
    return (page or "—", f"{key.upper()} · {title}", verdict, text, evidence)


def _content(l2, tr):
    rows = []
    specs = (
        ("l2a", "miswritten", tr("Numeric mismatch", "数值不一致")),
        ("l2b", "contradictions", tr("Source contradiction", "与源材料矛盾")),
        ("l2c", "requirements", tr("Requirement", "制作要求")),
        ("l2d", "claims", tr("External claim", "外部事实")),
        ("l2e", "intra_findings", tr("Slide coherence", "页内组织")),
        ("l2e", "cross_findings", tr("Deck coherence", "跨页组织")),
    )
    for key, field, title in specs:
        for item in (l2.get(key) or {}).get(field) or []:
            if isinstance(item, dict):
                rows.append(_content_row(key, title, item, tr))
    return rows


def content_panel(l2):
    """Keep source material and the three L2 modules in the same reading order."""
    parts = []
    for title, source in (("Original request", l2.get("request")),
                          ("Reference materials", (l2.get("sources") or {}).get("prompt_preview"))):
        if isinstance(source, dict) and source.get("text"):
            parts.append(f'<details class="source-details" open><summary>{title}</summary>'
                         f'<pre class="source-preview">{escape(source["text"])}</pre></details>')
    audit = l2.get("deduction_audit") or {}
    if audit.get("score_100") is not None:
        parts.append(f'<div class="hint">L2 score: {_number(audit["score_100"])} / 100 · '
                     f'Deductions: {_number(audit.get("deduction_100"))}</div>')
    if l2.get("unavailable_reason"):
        parts.append(f'<div class="warn-box">{escape(str(l2["unavailable_reason"]))}</div>')
    findings = _content(l2, lambda en, zh: en)
    for key, title, codes in (("intent", "Instruction following", ("L2C",)),
                              ("factual", "Factual accuracy", ("L2A", "L2B", "L2D")),
                              ("organization", "Content organization", ("L2E",))):
        module = (l2.get("modules") or {}).get(key) or {}
        rows = [row for row in findings if row[1].startswith(codes)]
        status = [f"{code.upper()}: {_name(state)}" for code, state in (l2.get("part_status") or {}).items()
                  if code.upper().startswith(codes)]
        if not (module or rows or status):
            continue
        parts.append(f'<div class="l2-module"><div class="l2-module-head">'
                     f'<span class="l2-module-name">{title}</span>'
                     f'<span class="l2-module-tag">Score: {_number(module.get("value"))}</span>'
                     f'<span class="l2-module-tag">Deduction: {_number(module.get("deduction_100"))}</span></div>'
                     f'<div class="l2-module-parts">{escape(" · ".join(status))}</div>')
        if rows:
            parts.append(_table(["Slide", "Check", "Verdict", "Claim or requirement", "Evidence"], rows, True))
        parts.append("</div>")
    return "".join(parts)


def _visual_dimension_rows(l3):
    deck_dims = l3.get("deck_dimension_results") or {}
    scores = l3.get("dimensions_5") or l3.get("dimensions") or {}
    values = {}
    for key, record in {**deck_dims, **scores}.items():
        score = record.get("score") if isinstance(record, dict) else record
        if isinstance(score, (float, int)):
            values[key] = score
    parts = []
    for key, score in sorted(values.items(), key=lambda pair: (pair[1], pair[0])):
        width = max(0, min(100, score * 20))
        tone = view._tone(score, 5)
        parts.append(
            f'<div class="score-row"><div class="score-label">{escape(_name(key))}'
            '<span class="wtag">Score out of 5</span></div><div class="score-bar-wrap">'
            f'<div class="score-bar" style="width:{width:.1f}%;'
            f'background:{tone}"></div></div>'
            f'<span class="score-val" style="color:{tone}">{_number(score)}</span></div>'
        )
        rationale = (deck_dims.get(key) or {}).get("rationale")
        if rationale:
            parts.append(f'<div class="rat"><b class="rat-head">Deck assessment</b>{escape(rationale)}</div>')
    return parts


def _visual_audit_folds(result, l3):
    parts = []
    for key, label in (("priority_issues", "Priority issues"), ("strengths", "Strengths")):
        if l3.get(key):
            table = _table(["Observations"], [(v,) for v in l3[key]], True)
            parts.append(view._sub_fold_card(label, table))
    for key, label in (("whitespace_detect", "Whitespace inspection"), ("alignment_detect", "Alignment review")):
        block = result.get(key) or {}
        rows = [(p.get("page_no"), p.get("label"), p.get("reason_code") or "—") for p in block.get("pages") or []]
        body = _table(["Slide", "Result", "Reason"], rows, True) if rows else "No page records."
        parts.append(view._sub_fold_card(label, body))
    return parts


def visual_panel(result):
    """Show the recorded dimension distribution, deck evidence and slide scores."""
    l3 = result["l3"]
    if l3.get("unavailable_reason"):
        return f'<div class="warn-box">{escape(str(l3["unavailable_reason"]))}</div>'
    summary = result.get("visual_summary") or {}
    details = (
        ("Model", l3.get("model")),
        ("Provider", l3.get("provider")),
        ("Before deductions", summary.get("main_judge_raw")),
        ("Whitespace deduction", summary.get("whitespace_penalty_100")),
    )
    chips = "".join(
        f'<span class="chip">{name} <b>{escape(str(v))}</b></span>'
        for name, v in details if v is not None
    )
    parts = [f'<div class="chips">{chips}</div>', *_visual_dimension_rows(l3)]
    slides = [
        (
            s["slide_index"] + 1,
            _name(s.get("primary_role")),
            _number(s.get("base_slide_score")),
            _number(s.get("slide_score")),
            s.get("style_intent_summary") or "—",
        )
        for s in l3.get("slide_results") or []
        if isinstance(s.get("slide_index"), int)
    ]
    if slides:
        parts.append('<div class="grp-title">Scores by slide and role</div>')
        parts.append(_table(["Slide", "Role", "Base / 5", "Final / 5", "Visual intent"], slides, True))
    parts.extend(_visual_audit_folds(result, l3))
    return "".join(parts)


def _run_detail_rows(result, score, status, tr):
    info = []
    if result.get("report_weights") and result.get("total_100") is not None:
        weights = result["report_weights"]
        info.append((tr("Overall weights", "总分权重"),
                     ", ".join(f"{key.upper()} {weights[key]:.2%}" for key in ("l1", "l2", "l3"))))
    if score.get("measurement_status"):
        info.append((tr("Measurement", "测量状态"), status(score["measurement_status"])))
    for key in ("l0", "l2", "l3"):
        block = result.get(key) or {}
        reason = block.get("unavailable_reason") or (block.get("reason") if key == "l0" else None)
        if reason:
            info.append((key.upper(), reason))
    if result.get("harness_error"):
        info.append((tr("Evaluation error", "评测错误"), result["harness_error"]))
    return info


def _l1_check_rows(result, status, tr):
    l1 = result.get("l1") or {}
    checks = []
    for item in l1.get("checks") or []:
        code = item.get("checker") or item.get("name")
        name = tr(labels.L1_EN.get(code, _name(code)), labels.l1_check_name(code))
        passed = item.get("passed")
        item_status = item.get("status")
        verdict = status(item_status)
        if passed is not None and item_status in (None, "ok", "degraded"):
            verdict = tr("Pass", "通过") if passed else tr("Issue", "发现问题")
        if item_status == "degraded":
            verdict += tr(" (degraded)", "（降级）")
        value = item.get("score") if item_status in (None, "ok", "degraded") else None
        pages = ", ".join(str(i + 1) for i in view._issue_pages(item.get("evidence") or {}))
        note = item.get("message") or item.get("reason") or ""
        checks.append((name, verdict, _number(value), tr(pages or "—", note)))
    return checks


def _sections(result, tr):
    score = result.get("score") or {}
    rows, _ = _layers(result)
    names = {
        "l1": tr("Structural quality", "结构质量"),
        "l2": tr("Content reliability", "内容可靠性"),
        "l3": tr("Visual quality", "视觉质量"),
    }
    statuses = {
        "complete": "已完成", "pending": "待完成", "error": "错误", "measured": "已测量",
        "unavailable": "不可用", "provisional": "暂定", "not_run": "未运行", "partial": "部分完成",
        "na": "不适用", "degraded": "降级", "skipped": "已跳过",
    }

    def status(key):
        return tr("Not applicable" if key == "na" else _name(key), statuses.get(key, key or "—"))

    layer_rows = [
        (
            key.upper(),
            name,
            status(rows.get(key, {}).get("status", "not_run")),
            _number(rows.get(key, {}).get("score_100")),
        )
        for key, name in names.items()
    ]
    yield (
        tr("Score overview", "评分概览"),
        [tr("Layer", "层级"), tr("Dimension", "维度"), tr("Status", "状态"), tr("Score / 100", "分数 / 100")],
        layer_rows,
    )

    info = _run_detail_rows(result, score, status, tr)
    if info:
        yield tr("Run details", "运行详情"), [tr("Item", "项目"), tr("Details", "说明")], info

    checks = _l1_check_rows(result, status, tr)
    if checks:
        yield (
            "L1 · " + names["l1"],
            [tr("Check", "检查项"), tr("Result", "结果"),
             tr("Score / 1", "得分 / 1"), tr("Affected slides", "原始说明")],
            checks,
        )
    yield from layer_sections(result, "l2", tr)
    yield from layer_sections(result, "l3", tr)


def layer_sections(result, key, tr):
    if key == "l3":
        yield from _visual_sections(result, tr)
        return
    l2 = result.get("l2") or {}
    modules = l2.get("modules") or {}
    if modules:
        headers = [tr("Module", "模块"), tr("Score / 1", "得分 / 1"), tr("Weight", "权重")]
        module_rows = [
            (tr(_name(k), labels.l2_module_name(k)), _number(v.get("value")), _number(v.get("weight")))
            for k, v in modules.items() if isinstance(v, dict)
        ]
        yield tr("L2 · Content reliability", "L2 · 内容可靠性"), headers, module_rows
    if l2.get("part_status"):
        yield tr("L2 coverage", "L2 测量覆盖"), [tr("Part", "分项"), tr("Status", "状态")], [
            (k.upper(), tr(_name(v), labels.l2_part_status_name(v))) for k, v in l2["part_status"].items()]
    content = _content(l2, tr)
    if content:
        yield tr("L2 findings and evidence", "L2 诊断与证据"), [
            tr("Slide", "页码"), tr("Category", "类别"), tr("Verdict", "判定"),
            tr("Original text", "原文"), tr("Evidence", "证据")], content


def _visual_sections(result, tr):
    rows, _ = _layers(result)
    visual = result.get("visual_summary") or {}
    audience = (rows.get("l3") or {}).get("deck_audience_fit") or {}
    values = []
    if visual:
        values.extend([(tr("Visual score before deductions", "留白扣分前得分"), _number(visual.get("main_judge_raw"))),
                       (tr("Whitespace deduction", "留白扣分"), _number(visual.get("whitespace_penalty_100")))])
    if audience:
        values.append((tr("Audience fit / 5", "受众适配 / 5"), _number(audience.get("score_5"))))
    if values:
        yield tr("L3 · Visual quality", "L3 · 视觉质量"), [tr("Measure", "指标"), tr("Value", "数值")], values
    l3 = result.get("l3") or {}
    dimensions = []
    scores = l3.get("dimensions_5") or l3.get("dimensions") or {}
    for key, val in {**scores, **(l3.get("deck_dimension_results") or {})}.items():
        value = val.get("score") if isinstance(val, dict) else val
        dimensions.append((tr(_name(key), labels.l3_dim_name(key)), _number(value)))
    if dimensions:
        yield tr("L3 dimensions", "L3 维度"), [tr("Dimension", "维度"), tr("Score", "得分")], dimensions
    for field, heading in (("priority_issues", tr("Priority issues", "优先改进项")),
                           ("strengths", tr("Strengths", "亮点"))):
        if l3.get(field):
            yield heading, [tr("Original observations", "原始观察")], [(text,) for text in l3[field]]


def _slide_l1_ws_rows(page, local, ws, tr):
    rows = []
    if page.get("page_score") is not None:
        rows.append(("L1", tr("Page score / 1", "单页得分 / 1"), _number(page["page_score"])))
    for mark in local:
        key = "U" if mark["unverified"] else "L1"
        code = mark["checker"]
        title = tr(labels.L1_EN.get(code, _name(code)), labels.l1_finding_name(code))
        rows.append((f'{key}-{mark["n"]}', title, tr("Review", "待复核") if key == "U" else ""))
    if ws:
        ws_label = tr(_name(ws.get("label")), labels.whitespace_label_name(ws.get("label")))
        rows.append(("WS", tr("Whitespace", "留白"), ws_label))
    return rows


def _slide_l3_rows(i, result, dims, meta, ws, local, tr):
    rows = []
    for dim in dims:
        key = dim.get("dimension")
        rows.append(("L3", tr(_name(key), labels.l3_dim_name(key)), _number(dim.get("score"))))
    boxes = view._slide_l3_boxes(i, result, {i: dims}, meta, ws, local)
    for n, box in enumerate(boxes, 1):
        code = box.get("reason_code") or box.get("dimension")
        title = tr(_name(code), labels.l3_reason_code(code))
        if box.get("source") == "l1_dedup_fallback":
            title += tr(" · Reference only", " · 仅供定位")
        rows.append((f"L3-{n}", title, box.get("observation") or ""))
    for dim in dims:
        for obs in dim.get("evidence") or []:
            if isinstance(obs, dict) and obs.get("observation") and not obs.get("bbox"):
                code = obs.get("reason_code") or dim.get("dimension")
                rows.append(("L3", tr(_name(code), labels.l3_reason_code(code)), obs["observation"]))
    return rows


def _slides(result, images, tr):
    marks = view._collect_slide_marks(result, len(images))
    spaces = view._whitespace_by_slide(result)
    items = view._l3_group_per_item(result)
    meta = view._l3_index_slide_results(result)
    pages = {
        r["slide"]: r
        for r in ((result.get("l1") or {}).get("per_slide") or {}).get("slides") or []
        if isinstance(r.get("slide"), int)
    }
    indices = sorted(
        set(range(len(images))) | marks.keys() | spaces.keys() | items.keys() | meta.keys() | pages.keys()
    )
    for i in indices:
        if i < 0:
            continue
        slide = f"{tr('Slide', '第')} {i + 1}{tr('', ' 页')}"
        local = marks.get(i, [])
        ws = spaces.get(i)
        dims = items.get(i) or view._l3_flatten_dimension_results(meta.get(i, {}))
        rows = _slide_l1_ws_rows(pages.get(i, {}), local, ws, tr)
        rows.extend(_slide_l3_rows(i, result, dims, meta, ws, local, tr))
        if rows:
            headers = [tr("Key", "编号"), tr("Finding / measure", "问题或指标"), tr("Evidence / value", "证据或数值")]
            yield slide, _table(headers, rows, False)


def render(result, lang):
    if lang not in ("en", "zh"):
        raise ValueError("Report language must be en or zh")

    def tr(en, zh):
        return en if lang == "en" else zh

    title = tr("Presentation Evaluation Report", "PPT 评测报告")
    deck = Path((result.get("deck") or {}).get("path") or "deck").name
    _, total = _layers(result)
    overall = tr("Overall score", "综合得分")
    value = _number(total) + " / 100" if total is not None else tr("Not available", "暂无总分")
    note = tr("Source text and model observations are shown in their original language.",
              "引用文本与模型观察保留原始语言。")
    sections = [(heading, _table(headers, rows, False)) for heading, headers, rows in _sections(result, tr)]
    images = (result.get("artifacts") or {}).get("slide_images") or []
    sections.extend(_slides(result, images, tr))
    body = "\n\n".join(f"## {heading}\n\n{content}" for heading, content in sections)
    return f"# {title} · {_md(deck)}\n\n**{overall}: {value}**\n\n{note}\n\n{body}\n"
