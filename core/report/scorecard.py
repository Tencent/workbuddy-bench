"""Renders `scorecard.md`, the human-facing view of one evaluation.

Ordered for the question people actually arrive with: what did I get, what broke,
and where. Failures are listed with slide index and measured values so a defect
can be located in the deck without opening `result.json`.
"""

from __future__ import annotations

MISS_REASONS = {
    "coverage_incomplete": "限定词、比较范围或复合事实的覆盖检查未通过（不等于断言为假）",
    "scope_mismatch": "引用与断言的年份、报告期或统计口径不一致",
    "paper_not_located": "本次检索未定位到可读论文正文，不代表论文不存在",
    "paper_identity_mismatch": "候选文献的明确标识符与声明 DOI 不一致",
    "paper_identity_unverified": "尚未确认候选正文属于声明的论文",
    "paper_data_incomplete": "已匹配声明论文的标识符，但正文缺少本条断言所需的数据或条件",
    "retrieval_failed": "本条断言存在检索或抓取失败，证据可能不完整",
    "quote_invalid": "模型引用无法在证据中逐字定位（已尝试修复）",
    "source_contract_rejected": "声明来源与引用证据不满足出处核验约束",
    "evidence_unrelated": "材料与本条断言的主体、指标或口径不对应",
    "evidence_incomplete": "材料相关，但缺少足以判断本条断言的信息",
    "evidence_conflict": "证据之间存在尚未解决的冲突",
    "no_candidates": "没有搜到或抓到可读的正文",
    "entity_absent": "资料里没有出现断言的主体",
    "value_absent": "找到了讲这个指标的资料，但没有出现断言里的数值",
    "time_absent": "找到了主体和指标，但片段没有出现断言的期间",
    "year_mismatch": "候选正文只出现其他年份，未匹配断言年份",
    "metric_absent": "资料里没有出现断言的指标",
    "weak_match": "资料只是话题相近",
    "adequate": "证据看起来足够，由判定给出结论",
    "judged_not_covered": "证据看起来足够，但判定认为片段没覆盖断言",
}
from .labels import (
    dedup_note as _dedup_note,
    l1_check_name, l3_dim_name, l3_profile_name, l3_reason_codes,
    l3_role_name,
    whitespace_label_name, whitespace_page_type_name, whitespace_reason_name,
)

CATEGORY_LABELS = {
    "geometry": "几何/版面",
    "content": "内容完整性",
    "style": "样式/可读性",
    "structure": "结构",
    "antigaming": "反作弊",
    "other": "其他",
}

LEVEL_LABELS = {"fatal": "致命", "gate": "门禁", "blocker": "高优先级",
                "must": "必须", "should": "建议"}

SCOPE_LABELS = {
    "hygiene": ("排版卫生分", "只覆盖 L1 确定性约束，未测内容忠实度与观感"),
    "composite": ("综合分", "排名用；含非确定性成分"),
}

_VERDICT_MARK = {"met": "✓", "partial": "◐", "unmet": "✗",
                 "not_verifiable": "－"}

_VERIFIED_BY_LABELS = {
    "arithmetic": "算术核验",
    "model": "模型判定",
    "model+arithmetic": "模型识别 + 覆盖率计算",
}


def _fmt(v, nd=2):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


LOCATOR_KEYS = ("slide", "shape", "size_pt", "contrast", "severity",
                "overflow_v_in", "overflow_h_in", "iou", "coverage",
                "image_coverage", "live_text_chars", "text")

OFFENDER_KEYS = ("offenders", "flattened_slides", "pairs", "violations")


def _offender_lines(ev: dict, limit: int = 3) -> list[str]:
    """Render individual offenders, because the locator is the actionable part.

    Collapsing these to `list[1]` hid the one thing needed to fix the deck: which
    slide and which shape.
    """
    lines: list[str] = []
    for key in OFFENDER_KEYS:
        items = ev.get(key)
        if not isinstance(items, list) or not items:
            continue
        for item in items[:limit]:
            if not isinstance(item, dict):
                lines.append(f"  - {item}")
                continue
            bits = [f"{k}={item[k]!r}" if k == "text" else f"{k}={item[k]}"
                    for k in LOCATOR_KEYS if k in item]
            for k, v in item.items():
                if k not in LOCATOR_KEYS:
                    bits.append(f"{k}={v}")
            lines.append("  - " + ", ".join(bits))
        if len(items) > limit:
            lines.append(f"  - …另有 {len(items) - limit} 处同类问题")
    return lines


def _evidence_line(ev: dict) -> str:
    """Condense the non-offender evidence into one line."""
    parts = []
    for k, v in ev.items():
        if k in OFFENDER_KEYS:
            if isinstance(v, list) and v:
                parts.append(f"{k}={len(v)}")
            continue
        if isinstance(v, (list, dict)):
            if not v:
                continue
            v = f"{len(v)} 项"
        parts.append(f"{k}={v}")
    line = ", ".join(parts)
    return line if len(line) <= 300 else line[:297] + "..."


def _glyph_holes(restoration) -> list[str]:
    """Characters an installed font will draw as a box.

    Worth its own note rather than a line in the font table: the deck looks
    correct by every family-level measure, and the defect is only visible in
    the pixels, so a reader comparing two scores would never think to look.
    """
    notes = []
    for item in (restoration or {}).get("items") or []:
        for weight, cover in (item.get("glyph_coverage") or {}).items():
            if cover.get("status") != "missing_glyphs":
                continue
            face = f"{item.get('font')}{'（粗体）' if weight == 'bold' else ''}"
            notes.append(
                f"字体 {face} 无法绘制 {cover['missing_count']} 个已使用字符"
                f"（{' '.join(cover.get('missing', []))}"
                f"{'：' + cover['missing_text'] if cover.get('missing_text') else ''}）"
                "，渲染为方块；该字体已安装，故不会回退到其他字体"
            )
    return notes


def _loc(locator: dict) -> str:
    """Human-readable position. A hallucinated figure is only actionable if the
    reader can find it."""
    if not locator:
        return ""
    where = locator.get("where")
    slide = locator.get("slide")
    head = f"第 {slide} 页" if slide is not None else ""
    if where == "chart_series":
        return (f"{head} 图表 series `{locator.get('series')}`"
                f" / 类别 `{locator.get('category')}`")
    if where == "table_cell":
        return f"{head} 表格 r{locator.get('row')}c{locator.get('col')}"
    if where == "notes":
        return f"{head} 备注"
    return head or str(where or "")


def _l2_source_summary_lines(src: dict) -> tuple[bool, list[str]]:
    has_source = bool(src.get("files") or src.get("text_chars"))
    lines: list[str] = []
    if has_source:
        lines.append(f"- 源材料：{len(src.get('files') or [])} 个文件，"
                     f"{len(src.get('tables') or [])} 张表，"
                     f"{src.get('text_chars')} 字符")
    else:
        lines.append("- 未提供源材料，L2a／L2b 未运行")
    for err in (src.get("errors") or [])[:5]:
        lines.append(f"  - ⚠ {err.get('file')}: {err.get('error')} "
                     f"{err.get('detail', '')}")
    return has_source, lines


def _l2_non_canonical_note(l2: dict) -> str:
    if l2.get("score_status") == "provisional":
        return "- 核验尚未完整，已输出基于已核验证据的暂定分。"
    return "- 输入或批次不完整，尚无可计分证据。"


def _l2_section(l2: dict | None) -> list[str]:
    if not l2 or not isinstance(l2, dict):
        return []

    lines = ["## L2 看字的", ""]
    if not l2.get("available"):
        why = ((l2.get("l2c") or {}).get("unavailable_reason")
               or "未提供源材料，也未提供用户请求")
        lines += [f"- 未运行：{why}。**这不是通过，是未测**", ""]
        return lines

    lines.append(f"- L2 profile：`{l2.get('profile_id')}`；"
                 f"measurement_status：`{l2.get('measurement_status')}`；"
                 f"parts_used：{l2.get('parts_used')}")
    lines += _l2_module_lines(l2)
    if not l2.get("canonical_available"):
        lines.append(_l2_non_canonical_note(l2))

    src = l2.get("sources") or {}
    has_source, src_lines = _l2_source_summary_lines(src)
    lines += src_lines
    if has_source:
        lines += _l2ab_lines(l2.get("l2a") or {}, l2.get("l2b") or {}, src)
    lines += _l2c_lines(l2.get("l2c") or {})
    lines += _l2d_lines(l2.get("l2d") or {})
    lines += _l2e_lines(l2.get("l2e") or {})
    return lines


def _l2_audit_lines(audit: dict) -> list[str]:
    if audit.get("score_status") == "provisional":
        coverage = audit.get("coverage") or {}
        bounds = audit.get("score_bounds_100") or {}
        return [
            "", "### L2 暂定分", "",
            f"{_fmt(audit.get('score_100'), 2)} / 100，仅基于已核验证据；完整分层 "
            f"{coverage.get('complete_count', 0)}/"
            f"{coverage.get('expected_count', 0)}。",
            f"未测项补齐后的分数范围：{_fmt(bounds.get('lower_100'), 2)}–"
            f"{_fmt(bounds.get('upper_100'), 2)}；不是统计置信区间。",
            "未测项未判为通过或错误；暂定分不参与完整总分合成。", "",
            *[f"- {row['label']}：当前证据扣分 {_fmt(row['deduction_100'], 2)}"
              for row in audit["modules"]],
        ]
    return [
        "", "### L2内部扣分", "",
        f"100 − {audit['deduction_100']:.2f} = {_fmt(audit['score_100'], 2)}；"
        "总分仍按原L1/L2/L3权重合成。", "",
        *[f"- {row['label']}：扣 {_fmt(row['deduction_100'], 2)} 分"
          for row in audit["modules"]],
    ]


def _l2_module_lines(l2: dict) -> list[str]:
    audit = l2.get("deduction_audit") or {}
    if audit:
        return _l2_audit_lines(audit)
    modules = l2.get("modules") or {}
    if not modules:
        return []
    status = l2.get("part_status") or {}
    status_cn = {"scored": "计分", "not_applicable": "无可判定对象",
                 "not_measured": "未测", "stub": "未实现"}
    lines = ["", "| 模块 | 模块分 | 权重 | 构成分层 |", "|---|---:|---:|---|"]
    for name in ("intent", "factual", "organization"):
        item = modules.get(name) or {}
        parts = "、".join(
            f"{part}（{status_cn.get(status.get(part), '?')}）"
            for part in (item.get("parts") or []))
        lines.append(f"| {item.get('label') or name} | "
                     f"{_fmt(item.get('value'), 3)} | "
                     f"{_fmt(item.get('weight'), 2)} | {parts} |")
    lines.append("")
    missing = l2.get("missing_parts") or []
    if missing:
        lines.append(f"- ⚠ 输入齐备却没拿到结果的分层：{missing}。"
                     "这是故障，不是这份 deck 的问题")
    return lines


def _l2d_unavailable_lines(d: dict, retriever: dict) -> list[str] | None:
    if d.get("available") and d.get("applicable") is False:
        return [
            f"- 已评测但不适用：{d.get('not_applicable_reason')}。"
            "本层不发布分数，也不按通过计。", "",
        ]
    if not d.get("available"):
        return [
            f"- 状态 `{d.get('measurement_status') or 'unmeasured'}`："
            f"{d.get('unavailable_reason') or '无可用检索源'}"
            f"（检索后端 `{retriever.get('name') or '无'}`）。"
            "**这不是通过，是未测**", "",
        ]
    return None


def _l2d_severity_v2_lines(audit: dict) -> list[str]:
    lines = [
        f"- 明确错误扣分 E={audit.get('error_deduction_100')}；"
        f"not_found封顶前={audit.get('not_found_uncapped_100')}"
    ]
    for group in audit.get("error_groups", []):
        lines.append(
            f"- 错误组 {group['group_id']} {group['mode']} "
            f"{group['units']}：扣 {group['deduction_100']}"
        )
    for unit in audit.get("units", []):
        if unit.get("severity"):
            lines.append(
                f"- {unit['unit_id']} 严重程度={unit['severity']} "
                f"原始扣分={unit['error_points']}；"
                f"{unit.get('severity_reason')}；"
                f"同源理由={unit.get('error_group_reason')}"
            )
    return lines


def _l2d_unit_line(unit: dict) -> str:
    reason = unit.get("gap_reason", unit.get("importance_reason", ""))
    return (
        f"  - `{unit['unit_id']}` claims={unit['claim_ids']} {unit['verdict']}："
        f"w={unit['weight']} r={unit['responsibility']} "
        f"g={unit.get('gap', 0)} q={unit.get('adequacy', 0)}；"
        f"基础权重={unit.get('base_penalty_weight', 0)} "
        f"证据权重={unit.get('evidence_penalty_weight', 0)} "
        f"豁免={unit.get('penalty_exempt', False)}；"
        f"惩罚权重={unit['penalty_weight']}；{reason}；"
        f"守卫={unit.get('adequacy_guards', [])}"
    )


def _l2d_fact_score_lines(audit: dict) -> list[str]:
    if not audit:
        return ["- 旧版规则：检索未命中只报不扣分"]
    is_v2 = audit.get("version") == "fact-severity-2.0"
    formula_line = (
        "- F=max(0,100−E−P)；单项/同源组最多8分，重复取最高一次；"
        "独立错误累计不设额外上限；P=min(10,Σ(w×r×max(0.1,g×q)))。"
        "A仅供诊断。"
        if is_v2
        else "- F=max(0,A−P)；A=100×Ws/(Ws+Wc+Wu)；"
             "P=K×Σ(w×r×max(b,g×q))/Wt。"
    )
    lines = [
        f"- 事实评分 `{audit.get('version')}`："
        f"A={_fmt(audit.get('accuracy_100'), 3)}，"
        f"P={_fmt(audit.get('penalty_100'), 3)}，"
        f"**F={_fmt(audit.get('score_100'), 3)}/100**；"
        f"加权覆盖率={_fmt(audit.get('weighted_coverage'), 3)}；"
        f"评级状态 `{audit.get('rating_reason')}`",
        formula_line,
        "- not_found 不进入准确率分母；有举证责任时至少扣基础分，工具故障豁免。",
    ]
    if is_v2:
        lines += _l2d_severity_v2_lines(audit)
    for unit in audit.get("units", []):
        lines.append(_l2d_unit_line(unit))
    return lines


def _l2d_miss_and_risk_lines(d: dict) -> list[str]:
    lines: list[str] = []
    miss_counts = d.get("miss_reason_counts") or {}
    if miss_counts:
        ranked = sorted(miss_counts.items(), key=lambda kv: -kv[1])
        lines.append("- 未命中原因：" + "，".join(
            f"{MISS_REASONS.get(code, code)} {n} 条"
            for code, n in ranked))
    for risk in (d.get("unverified_risks") or [])[:8]:
        lines.append(f"  - 待复核（第 {risk.get('slide') or '—'} 页）："
                     f"{risk.get('text')} —— {risk.get('miss_reason_text')}")
    return lines


def _l2d_claim_table_lines(claims: list, header: str) -> list[str]:
    if not claims:
        return []
    lines = ["", header, "|---:|---|---|"]
    for claim in claims[:10]:
        lines.append(f"| {claim.get('slide') or '—'} | {claim.get('text')} | "
                     f"{claim.get('evidence')} |")
        queries = claim.get("queries") or []
        urls = list(dict.fromkeys(
            p.get("url") for p in (claim.get("passages") or [])
            if p.get("url")))
        cited_urls = claim.get("cited_urls") or []
        if queries or urls or cited_urls:
            lines.append(
                f"  - query: {queries or claim.get('query')}; "
                f"声明 URL: {cited_urls}; 取证 URL: {urls}")
    return lines


def _l2d_lines(d: dict) -> list[str]:
    lines = ["", "### L2d 外部源检索核验", ""]
    retriever = d.get("retriever") or {}
    early = _l2d_unavailable_lines(d, retriever)
    if early is not None:
        return lines + early

    repro_note = (
        "可复现" if retriever.get("reproducible")
        else "**结果随时间变化，不可跨时间比较**"
    )
    lines.append(f"- 触发原因：{d.get('trigger')}；检索后端 "
                 f"`{retriever.get('name')}`，{repro_note}")
    lines.append(f"- 抽出 {d.get('claims_total')} 条需外部核验的断言，"
                 f"其中 {d.get('claims_grounded')} 条有资格计分，"
                 f"**准确率 {_fmt(d.get('accuracy'), 3)}**"
                 f"（检索命中率 {_fmt(d.get('retrieval_coverage'), 3)}）")
    lines.append("- 公式：support / (support + contradict + unsupported)；"
                 "明确反对与声明出处不支持均记 0 分，但分别报告")
    if d.get("low_confidence"):
        lines.append(f"- **低置信**：只有 {d.get('claims_grounded')} 条断言查到了证据，"
                     "准确率波动大")
    lines += _l2d_fact_score_lines(d.get("fact_score") or {})
    lines += _l2d_miss_and_risk_lines(d)
    lines.append("- 联网路径：搜索摘要只筛选 URL，终证是抓取后的正文片段")
    lines += _l2d_claim_table_lines(
        d.get("contradictions") or [],
        "| 页 | 与检索证据相悖的断言 | 证据 |",
    )
    lines += _l2d_claim_table_lines(
        d.get("unsupported_claims") or [],
        "| 页 | 声明出处未支持的断言 | 原文暴露的错引 |",
    )
    lines.append("")
    return lines


def _l2e_lines(e: dict) -> list[str]:
    lines = ["", "### L2e 文字组织合理性（页内 / 跨页）", ""]
    if not e.get("available"):
        lines += [f"- 状态 `{e.get('measurement_status') or 'unmeasured'}`："
                  f"{e.get('unavailable_reason') or '未运行'}。**这不是通过，是未测**", ""]
        return lines

    detectors = e.get("findings_by_detector") or {}
    lines.append(f"- 页内 {_fmt(e.get('intra_score'), 3)}、"
                 f"跨页 {_fmt(e.get('cross_score'), 3)}；"
                 f"共 {e.get('findings_total')} 处问题"
                 f"（规则 {detectors.get('rule', 0)}、模型 {detectors.get('model', 0)}、"
                 f"规则＋模型 {detectors.get('hybrid', 0)}）")
    if e.get("rules_only"):
        lines.append("- ⚠ 语义判断未运行，本次只覆盖规则能查的部分；"
                     "页内语义矛盾、页间 claim 互斥与数值候选语义裁决没有测")

    findings = (e.get("intra_findings") or []) + (e.get("cross_findings") or [])
    if not findings:
        lines += ["- 未发现信息量失衡、内容重复、章节错序或页间互斥", ""]
        return lines
    lines.append("")
    lines.append("| 尺度 | 问题 | 页 | 权重 | 来源 | 说明 |")
    lines.append("|---|---|---|---:|---|---|")
    for item in findings[:30]:
        slides = "、".join(str(s) for s in (item.get("slides") or [])) or "—"
        detector = {
            "rule": "规则", "model": "模型", "hybrid": "规则＋模型",
        }.get(item.get("detector"), "未知")
        lines.append(f"| {'页内' if item.get('scope') == 'intra' else '跨页'} | "
                     f"{item.get('code')} | {slides} | "
                     f"{_fmt(item.get('severity'), 2)} | "
                     f"{detector} | "
                     f"{item.get('detail')} |")
    lines.append("")
    lines.append("这一层不比对任何外部输入，只判断这些文字自己是否自洽，"
                 "因此在没有源材料、没有用户请求时照常成立。")
    lines.append("")
    return lines


def _l2_source_preview_lines(src: dict) -> list[str]:
    preview = src.get("prompt_preview") or {}
    preview_text = preview.get("text") if isinstance(preview, dict) else ""
    if not preview_text:
        return []
    names = [
        str(f.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1]
        for f in (src.get("files") or []) if isinstance(f, dict)
    ]
    shown = preview.get("shown_chars")
    total = preview.get("total_chars") or src.get("text_chars")
    lines = [
        "",
        f"<details><summary>查看用于 L2 核验的源内容摘要"
        f"（{'、'.join(n for n in names if n) or '未命名源材料'}；"
        f"{shown}/{total} 字符"
        f"{'，其余已省略' if preview.get('truncated') else ''}）</summary>",
        "",
        "```text",
        *preview_text.splitlines(),
        "```",
        "",
        "L2 只判断 PPT 是否忠于这些源内容，不验证源内容本身是否符合现实。",
        "",
        "</details>",
    ]
    return lines


def _l2a_header_lines(a: dict) -> list[str]:
    rate = a.get("fidelity_rate")
    mis_rate = a.get("miswrite_rate")
    lines = [
        "",
        "### L2a 数值忠实（确定性）",
        "",
        f"- 核验 {a.get('numbers_checked')} 个数值，"
        f"锚定到源事实 {a.get('numbers_grounded', a.get('numbers_matched'))} 个"
        f"（写对 {a.get('numbers_matched')}，"
        f"**写错 {a.get('numbers_miswritten', 0)}**）"
        + (f"；fidelity = {_fmt(rate, 4)}，miswrite_rate = {_fmt(mis_rate, 4)}"
           if rate is not None else "；无可评分的源锚定数字")
        + (f"；另有无源 {a.get('hallucinated_total')} 处（记录，不入分）"
           if a.get("hallucinated_total") else "")
        + (f"，无法核验 {a['unverified_total']} 处（记录，不入分）"
           if a.get("unverified_total") else ""),
    ]
    if a.get("series_alignment_rate") is not None:
        lines.append(f"- L2a-2 对位：{_fmt(a['series_alignment_rate'], 3)}")
    return lines


def _l2a_finding_lines(a: dict) -> list[str]:
    lines: list[str] = []
    if a.get("miswritten"):
        lines.append("")
        lines.append("| 幻灯片数值 | 疑似源数值 | 原因 | 位置 |")
        lines.append("|---|---|---|---|")
        for h in a["miswritten"][:12]:
            lines.append(
                f"| `{h.get('raw')}` | `{h.get('source_value', h.get('source'))}` "
                f"| {h.get('reason')} | {_loc(h.get('locator'))} |"
            )
        if a.get("numbers_miswritten", 0) > 12:
            lines.append(f"\n（另有 {a['numbers_miswritten'] - 12} 处，见 result.json）")

    if a.get("hallucinated"):
        lines.append("")
        lines.append(f"- 无源数字 {a.get('hallucinated_total')} 处（不入分，仅记录）：")
        for h in a["hallucinated"][:8]:
            lines.append(f"  - `{h.get('raw')}` {_loc(h.get('locator'))}")
        if a.get("hallucinated_total", 0) > 8:
            lines.append(f"  - …另有 {a['hallucinated_total'] - 8} 处")

    if a.get("unverified"):
        lines.append("")
        lines.append(f"- **{a.get('unverified_total')} 处无法核验**（不入分——"
                     "引擎推导不到，不等于写错）：")
        for u in a["unverified"][:8]:
            lines.append(f"  - `{u.get('raw')}` {_loc(u.get('locator'))}"
                         + (f"　{u.get('reason')}" if u.get("reason") else ""))
    return lines


def _l2a_alignment_and_loose_lines(a: dict) -> list[str]:
    lines: list[str] = []
    for entry in (a.get("alignment") or []):
        if entry.get("aligned"):
            continue
        lines.append("")
        lines.append(f"- 第 {entry.get('slide')} 页对位失败（源 `{entry.get('source')}`）"
                     + (f"：{entry.get('detail')}" if entry.get("detail") else ""))
        for m in (entry.get("mismatches") or [])[:6]:
            if m.get("kind") == "value_mismatch":
                lines.append(f"  - 类别 `{m.get('category')}`：图上 {m.get('deck')}，"
                             f"源表 {m.get('source')}")
            else:
                lines.append(f"  - {m.get('kind')}：{m.get('detail', '')}"
                             f"{m.get('series', '')}")

    # The loosenings that a match may have relied on. Reported because a run
    # where most numbers matched only after assuming a unit was graded on that
    # assumption, and the reader should be able to see it.
    loose = a.get("loose_matches_total") or 0
    if loose:
        reasons = a.get("match_reasons") or {}
        lines.append("")
        lines.append(f"- {loose} 个数值是在放宽单位假设后才判为通过（{reasons}）；"
                     "若源表列名标注了单位，这些放宽都不需要发生")
        for m in (a.get("loose_matches") or [])[:5]:
            deriv = f"，{m['derivation']}" if m.get("derivation") else ""
            lines.append(f"  - `{m.get('raw')}` ← {m.get('source')} "
                         f"（{m.get('reason')}{deriv}）")

    for t in (a.get("truncated") or []):
        lines.append(f"- ⚠ {t}")
    return lines


def _l2b_lines(b: dict) -> list[str]:
    lines = ["", "### L2b 语义忠实（模型判定）", ""]
    if not b.get("available"):
        lines.append(f"- 未运行：{b.get('unavailable_reason') or '未配置模型'}。"
                     "L2 分量此时仅由 L2a 构成，与含 L2b 的运行不可直接比较")
    else:
        lines.append(f"- 模型 {b.get('model')}，计分 {b.get('claims_scored')}/"
                     f"{b.get('claims_total')} 条陈述")
        lines.append(f"- source_coverage = {_fmt(b.get('source_coverage'), 3)}　"
                     f"source_consistency = {_fmt(b.get('source_consistency'), 3)}　"
                     f"contradiction_rate = {_fmt(b.get('contradiction_rate'), 3)}")
        lines.append(f"- 主分策略 `{b.get('source_policy')}`，"
                     f"primary_score = {_fmt(b.get('primary_score'), 3)}；"
                     f"分布：{b.get('label_counts')}")
        if b.get("external_routed_count"):
            lines.append(
                f"- {b['external_routed_count']} 条用户源未覆盖但声明外部出处的陈述"
                "未在 L2b 扣分，已转交 L2d 核验")
        for item in (b.get("contradictions") or [])[:6]:
            lines.append(f"  - ✗ {_loc(item.get('locator'))}「{item.get('claim')}」")
            if item.get("evidence"):
                lines.append(f"    源：{item['evidence']}")
    for err in (b.get("errors") or [])[:3]:
        lines.append(f"- ⚠ {err}")
    lines.append("")
    return lines


def _l2ab_lines(a: dict, b: dict, src: dict) -> list[str]:
    lines = _l2_source_preview_lines(src)
    lines += _l2a_header_lines(a)
    lines += _l2a_finding_lines(a)
    lines += _l2a_alignment_and_loose_lines(a)
    lines += _l2b_lines(b)
    return lines


def _l2c_unavailable_lines(c: dict) -> list[str] | None:
    if not c.get("available"):
        completeness = c.get("completeness") or {}
        return [
            f"- 状态 `{c.get('measurement_status') or 'unmeasured'}`："
            f"{c.get('unavailable_reason') or '未提供用户请求'}。"
            "**这不是通过，是未测**",
            f"- 完整性：页 {completeness.get('observed_page_count')}/"
            f"{completeness.get('expected_page_count')}，批次 "
            f"{completeness.get('observed_batches')}/"
            f"{completeness.get('expected_batches')}，要求批次 "
            f"{completeness.get('observed_requirement_batches')}/"
            f"{completeness.get('expected_requirement_batches')}",
            "",
        ]
    if c.get("applicable") is False:
        why = c.get("not_applicable_reason") or "没有可核验的具体要求"
        return [f"- 已评测但不适用：{why}。本层不发布分数，也不按通过计。", ""]
    return None


def _l2c_requirement_row(req: dict) -> str:
    mark = _VERDICT_MARK.get(req.get("verdict"), "?")
    star = "**（硬性）** " if req.get("importance") == "high" else ""
    by = _VERIFIED_BY_LABELS.get(req.get("verified_by"), "未判定")
    slides = req.get("slides") or []
    where = f"　第 {', '.join(str(s) for s in slides[:6])} 页" if slides else ""
    grade = "—" if req.get("score_5") is None else f"{req['score_5']}/5"
    return (f"| {mark} | {star}{req.get('text')} | {grade} | {by} | "
            f"{req.get('evidence') or ''}{where} |")


def _l2c_lines(c: dict) -> list[str]:
    lines = ["", "### 用户意图一致性 · L2c 逐项意图实现（要求由模型抽取，逐条核验）", ""]
    early = _l2c_unavailable_lines(c)
    if early is not None:
        return lines + early

    lines.append(f"- 从用户请求中抽出 {c.get('requirements_total')} 条要求，"
                 f"其中 {c.get('requirements_verified')} 条可核验，"
                 f"**达成率 {_fmt(c.get('compliance'), 3)}，"
                 f"分档 {_fmt(c.get('score_5'), 2)}/5**")
    lines.append(f"- 公式：earned_weight {_fmt(c.get('earned_weight'), 2)} / "
                 f"verified_weight {_fmt(c.get('verified_weight'), 2)}；无 smoothing")
    attachments = c.get("attachments") or []
    if attachments:
        names = "、".join(str(a.get("name") or "?") for a in attachments)
        lines.append(f"- 已将 {len(attachments)} 张用户附件图片加入视觉核验：{names}")
    if c.get("unmet_high_count"):
        lines.append(f"- ⚠ 有 {c['unmet_high_count']} 条被用户标为硬性的要求未达成")
    lines.append(f"- 分布：{c.get('verdict_counts')}")
    lines.append("")
    lines.append("| | 要求 | 分档 | 判定依据 | 结论 |")
    lines.append("|---|---|---:|---|---|")
    for req in (c.get("requirements") or []):
        lines.append(_l2c_requirement_row(req))
    lines.append("")
    lines.append("要求清单由模型从请求原文抽取，抽错了这里看得见；"
                 "页数、图表/表格/备注是否存在、字面关键词由程序直接核验，不经模型。")
    for err in (c.get("errors") or [])[:3]:
        lines.append(f"- ⚠ {err}")
    lines.append("")
    return lines


def _l3_ai_template_lines(l3: dict) -> list[str]:
    if l3.get("ai_template_tendency") is None:
        return []
    lines = [
        f"- AI 模板化倾向：{l3.get('ai_template_tendency')} / 100 · "
        f"{l3.get('ai_template_label')}（不是 AI 生成概率）"
    ]
    if all(l3.get(key) is not None for key in (
            "ai_template_quality_score", "ai_template_weight",
            "overall_before_ai_template", "weighted_5")):
        ai_weight = float(l3["ai_template_weight"])
        delta = float(l3["weighted_5"]) - float(l3["overall_before_ai_template"])
        lines.append(
            "- AI 计分：非模板化质量 "
            f"{_fmt(l3.get('ai_template_quality_score'), 2)} / 5 × "
            f"{_fmt(ai_weight * 100, 0)}%；原有 L3 "
            f"{_fmt(l3.get('overall_before_ai_template'), 3)} / 5 × "
            f"{_fmt((1 - ai_weight) * 100, 0)}% → 加权 L3 "
            f"{_fmt(l3.get('weighted_5'), 3)} / 5"
            f"（变化 {delta:+.3f}）")
    ai_diag = l3.get("ai_template_diagnostics") or {}
    lines.append(
        "- AI 风诊断轴："
        f"模板标准化 {_fmt(ai_diag.get('template_standardization'), 0)} / 2；"
        f"装饰默认化 {_fmt(ai_diag.get('decorative_defaultness'), 0)} / 2；"
        f"内容特异性 {_fmt(ai_diag.get('content_specificity'), 0)} / 2；"
        f"叙事节奏变化 {_fmt(ai_diag.get('narrative_rhythm_variation'), 0)} / 2；"
        f"内容—视觉因果 {_fmt(ai_diag.get('mean_content_visual_causality'), 2)} / 2")
    return lines


def _l3_slide_table_lines(slides: list) -> list[str]:
    if not slides:
        return []
    lines = [
        "",
        "| 页 | 角色 | 权重基线 /5 | LLM 综合 /5 | 最终页分 /5 | 综合裁决 | 严重问题 |",
        "|---:|---|---:|---:|---:|---|---|",
    ]
    for slide in slides:
        adjudication = slide.get("holistic_adjudication") or {}
        lines.append(
            f"| {int(slide.get('slide_index', 0)) + 1} | "
            f"{l3_role_name(slide.get('primary_role'))} | "
            f"{_fmt(slide.get('base_slide_score'), 2)} | "
            f"{_fmt(adjudication.get('holistic_score'), 2)} | "
            f"{_fmt(slide.get('slide_score'), 2)} | "
            f"{adjudication.get('severity') or '—'} | "
            f"{l3_reason_codes(slide.get('critical_issues') or []) or '—'} |"
        )
    return lines


def _l3_role_profiled_lines(l3: dict) -> list[str]:
    lines = [
        f"- 聚合方式：{l3_profile_name(l3.get('overall_profile'))}",
        f"- 沟通指数 {_fmt(l3.get('communication_index'), 2)} / 5；"
        f"审美指数 {_fmt(l3.get('aesthetic_index'), 2)} / 5",
    ]
    if l3.get("beauty_index") is not None:
        lines.append(
            f"- 精致度 {_fmt(l3.get('polish_index'), 2)} / 5；"
            f"美感 {_fmt(l3.get('beauty_index'), 2)} / 5；"
            f"美页比例 {_fmt(l3.get('beautiful_slide_ratio'), 2)}；"
            f"5 分页比例 {_fmt(l3.get('exceptional_slide_ratio'), 2)}")
    lines += _l3_ai_template_lines(l3)
    if l3.get("anchor_set_version"):
        lines.append(
            f"- Anchor set {l3.get('anchor_set_version')} / "
            f"{l3.get('anchor_set_hash')}")
    lines.append(
        f"- L3 quality grade={l3.get('grade') or '—'}；"
        f"quality_passed={l3.get('quality_passed')}"
        "（与全框架最终 passed 分开）"
    )
    lines += _l3_slide_table_lines(l3.get("slide_results") or [])
    return lines


def _l3_stability_and_rationale_lines(l3: dict) -> list[str]:
    lines: list[str] = []
    broken = l3.get("broken_slides") or []
    if broken:
        lines.append(
            f"- 多轮一致判为坏页：{', '.join(str(int(x) + 1) for x in broken)}"
            f"（占 {_fmt(l3.get('broken_share'), 2)}）")
    if l3.get("spread") is not None:
        lines.append(f"- {l3.get('runs')} 轮之间标准差 {_fmt(l3['spread'], 2)}"
                     "（自一致性目标 ≤ 2 分，见 validate-l3）")
    cache = l3.get("cache") or {}
    if cache.get("hits") or cache.get("misses"):
        lines.append(f"- 模型调用缓存：命中 {cache.get('hits')}，新调用 {cache.get('misses')}")

    # One rationale per dimension, so the score can be argued with.
    items = [i for i in (l3.get("per_item") or []) if i.get("rationale")]
    if items:
        lines.extend(["", "<details><summary>评分理由（每维度取一例）</summary>", ""])
        seen: set[str] = set()
        for item in items:
            if item["dimension"] in seen:
                continue
            seen.add(item["dimension"])
            where = ("整册" if item.get("slide") is None
                     else f"第 {int(item['slide']) + 1} 页")
            lines.append(
                f"- **{l3_dim_name(item['dimension'])}** {item.get('score')} 分"
                f"（{where}）：{item['rationale']}")
        lines.extend(["", "</details>"])
    return lines


def _l3_section(l3: dict | None) -> list[str]:
    if not l3 or not isinstance(l3, dict):
        return []

    rubric = l3.get("rubric") or {}
    anchorless_preview = str(l3.get("anchor_mode") or "").startswith("anchorless_")
    tag = ("" if l3.get("l3_validated") or anchorless_preview
           else "　⚠ 未做人类一致性验证")
    lines = [f"## L3 主观观感（{l3.get('model') or '?'}"
             f"　rubric {rubric.get('version', '?')}）{tag}", ""]

    if not l3.get("available"):
        lines += [f"- 未运行：{l3.get('unavailable_reason')}", ""]
        return lines

    dims = l3.get("dimensions_5") or {}
    lines.extend(["| 维度 | 分数 /5 |", "|---|---|"])
    for k, v in dims.items():
        lines.append(f"| {l3_dim_name(k)} | {_fmt(v, 2)} |")
    lines.append("")
    lines.append(f"- 加权 {_fmt(l3.get('weighted_5'), 2)} / 5")
    if str(rubric.get("protocol") or "").startswith("role_profiled"):
        lines += _l3_role_profiled_lines(l3)
    lines += _l3_stability_and_rationale_lines(l3)
    for err in (l3.get("errors") or [])[:3]:
        lines.append(f"- ⚠ {err}")
    lines.append("")
    return lines


def _signals_section(signals: dict | None) -> list[str]:
    """Show evidence measured on every run but excluded from scoring.

    Printed with the scores next to them precisely because they look like
    scores and are not - a reader who finds Chinese punctuation at 0.62 needs to see in
    the same table that it moved the total by zero.
    """
    checks = (signals or {}).get("checks") or []
    if not checks:
        return []
    lines = [
        "## 证据信号（不计分）", "",
        "以下项目每次运行都会测量，用于解释 L3 的判断，本身不参与任何加权。", "",
        "| 项目 | 测量值 | 说明 |", "|---|---|---|",
    ]
    for check in checks:
        name = l1_check_name(check.get("checker"))
        value = ("未测" if check.get("status") == "na"
                 else _fmt(check.get("score"), 3))
        lines.append(f"| {name} | {value} | {check.get('message', '')} |")
    lines.append("")
    return lines


def _whitespace_page_row(page: dict) -> str:
    active = len(page.get("defects") or [])
    filtered = len(page.get("filtered_defects") or [])
    filt_note = f"（过滤 {filtered}）" if filtered else ""
    return (
        f"| P{page.get('page_no')} | "
        f"{whitespace_label_name(page.get('label'))} | "
        f"{whitespace_page_type_name(page.get('page_type'))} | "
        f"{whitespace_reason_name(page.get('reason_code'))} | "
        f"{active} / {active + filtered}{filt_note} |"
    )


def _whitespace_section(ws: dict | None) -> list[str]:
    if not ws or not isinstance(ws, dict):
        return []
    lines = ["## 过分留白检测（有效结果进入 L3 构图评分）", ""]
    if not ws.get("available"):
        lines += [f"- 未运行：{ws.get('unavailable_reason') or '未知'}", ""]
        return lines
    issue = ws.get("issue_pages") or []
    lines.append(
        f"- 模型 `{ws.get('model') or '?'}` · prompt `{ws.get('prompt_version') or '?'}`"
        f" · 后处理 `{ws.get('postprocess_version') or 'none'}`"
    )
    issue_str = f"（{', '.join('P' + str(n) for n in issue)}）" if issue else ""
    lines.append(f"- {int(ws.get('page_count') or 0)} 页中 ISSUE {len(issue)} 页{issue_str}")
    lines.extend(["", "| 页 | 判定 | 版式 | 原因 | 有效框 / 原始框 |", "|---|---|---|---|---|"])
    for page in ws.get("pages") or []:
        lines.append(_whitespace_page_row(page))
    lines.append("")
    return lines


def _alignment_page_row(page: dict) -> str:
    observations = "；".join(
        f"{item.get('verdict')}: "
        f"{item.get('observation') or item.get('relation_type') or ''}"
        for item in page.get("candidates") or []) or "没有可展示的裁决"
    return (
        f"| P{page.get('page_no')} | {page.get('candidate_count', 0)} | "
        f"{page.get('label') or '—'} | "
        f"{_fmt(page.get('alignment_score'), 1)} | {observations} |"
    )


def _alignment_section(alignment: dict | None) -> list[str]:
    if not alignment or not isinstance(alignment, dict):
        return []
    lines = ["## 对齐混合裁决（规则候选 + VLM 复核）", ""]
    if not alignment.get("available"):
        return lines + [
            f"- 未运行：{alignment.get('unavailable_reason') or '未知'}", ""]
    lines.append(
        f"- 模型 `{alignment.get('model') or '?'}` · "
        f"prompt `{alignment.get('prompt_version') or '?'}` · "
        f"ISSUE {len(alignment.get('issue_pages') or [])} 页")
    lines += ["", "| 页 | 候选数 | VLM 结论 | 对齐子分 | 确认依据 |",
              "|---|---:|---|---:|---|"]
    for page in alignment.get("pages") or []:
        lines.append(_alignment_page_row(page))
    return lines + [""]


def _verdict_label(score: dict) -> str:
    if score.get("verdict") == "INCOMPLETE":
        return "INCOMPLETE（事实评分不完整，不发布评级）"
    if score.get("passed"):
        return "PASS"
    if score.get("verdict") == "FAIL_FATAL" or score.get("fatals"):
        return "FAIL（不可用，需重做）"
    return "FAIL（需整改）"


def _header_lines(result: dict, score: dict, deck: dict) -> list[str]:
    verdict = _verdict_label(score)
    lines = [
        f"# PPT 评测记分卡 — {verdict}",
        "",
        f"- 文件：`{deck.get('path')}`",
        f"- 指纹：`{(deck.get('sha256') or '')[:16]}`　页数：{_fmt(deck.get('slide_count'))}",
    ]
    if result.get("task_id"):
        lines.append(f"- 任务：`{result['task_id']}`")
    lines.append("")
    return lines


def _score_overview_lines(result: dict, score: dict) -> list[str]:
    scope = score.get("score_scope") or "composite"
    scope_label, scope_note = SCOPE_LABELS.get(scope, SCOPE_LABELS["composite"])
    lines = [
        "## 分数",
        "",
        "| 指标 | 数值 | 说明 |",
        "|---|---|---|",
        f"| {scope_label} | **{_fmt(score.get('total_100'))}** / 100 "
        f"（{score.get('grade') or '—'}） | {scope_note} |",
    ]
    judge = (result.get("l1") or {}).get("judge") or {}
    if judge.get("available"):
        lines.append(f"| 基础分（含 L1 视觉复核） | {_fmt(score.get('deterministic_100'))} / 100 "
                     "| 含模型校准，不再是完全可复现分数 |")
    else:
        lines.append(f"| 确定性分 | {_fmt(score.get('deterministic_100'))} / 100 "
                     "| 可复现；用于回归门禁与跨时间比较 |")
    q = score.get("quality_100")
    q_note = "仅同模型同 prompt 内可比" if q is not None else "本次未启用 VLM"
    lines.append(f"| 观感分 | {_fmt(q)} / 100 | {q_note} |")
    lines.append(f"| CSR | {_fmt(score.get('csr'), 4)} | 加权约束满足率 |")
    flow = score.get("l1_score_flow") or {}
    if flow:
        lines.append(f"| L1 原始确定性 CSR | {_fmt(flow.get('raw_deterministic_csr'), 4)} | "
                     "checker 原始结果，未去重、未经过模型 |")
        lines.append(f"| L1 去重后 CSR | {_fmt(flow.get('after_dedup_csr'), 4)} | "
                     "同一对象在同族内（排布／可读性）只计一次扣分 |")
        lines.append(f"| L1 模型复核后 CSR | {_fmt(flow.get('after_judge_csr'), 4)} | "
                     "最终参与总分的 L1 |")
        lines.append(f"| 总分变化 | {_fmt(flow.get('total_before_dedup'))} → "
                     f"{_fmt(flow.get('total_before_judge'))} → "
                     f"{_fmt(flow.get('total_after_judge'))} | 原始 → 去重 → 模型复核 |")
    lines.append("")

    prof = score.get("profile") or {}
    if prof:
        w = ", ".join(f"{k}={v}" for k, v in (score.get("weights_used") or {}).items())
        lines.append(f"计分口径：`{prof.get('name')}` v{prof.get('version')}"
                     f"（{prof.get('deterministic_share', 0):.0%} 确定性）　权重：{w or '—'}")
        lines.append("")
    return lines


def _split_score_notes_lines(
        pp: dict, wd: dict, pp_comp: dict, wd_comp: dict) -> list[str]:
    lines: list[str] = []
    for tag, part in (("逐页", pp), ("整份", wd)):
        for note in part.get("notes") or []:
            lines.append(f"- {tag}分：{note}")
        for gate_item in part.get("gates") or []:
            un = gate_item.get("uncapped")
            tail = f"（应用规则前={un}）" if un is not None else ""
            lines.append(
                f"- {tag}分门控：**{gate_item.get('gate')}** → "
                f"{gate_item.get('effect')}{tail}：{gate_item.get('reason') or ''}")
    if pp.get("available") and not pp_comp.get("l3_slide"):
        lines.append("- 逐页分未含 L3：本次未启用 VLM 或 rubric 未报告 slide_quality，"
                     "逐页分仅由 L1 构成")
    if wd.get("available") and not wd_comp.get("l3_deck"):
        lines.append("- 整份分未含 L3：单页 deck 无跨页维度，或未启用 VLM，"
                     "整份分仅由 L2 构成")
    if not wd.get("available"):
        lines.append("- 整份分未出：本次既无 L2 也无跨页 L3 维度")
    return lines


def _split_part_row(label: str, part: dict, comp_text: str) -> str:
    weights_used = part.get("weights_used") or {}
    w_str = ", ".join(f"{k}={v}" for k, v in weights_used.items()) or "—"
    return (
        f"| {label} | **{_fmt(part.get('score_100'))}** / 100 "
        f"（{part.get('grade') or '—'}） | {comp_text} | "
        f"权重 {w_str}；{part.get('formula') or ''} |"
    )


def _split_scores_section_lines(score: dict) -> list[str]:
    split = score.get("split_scores") or {}
    pp = split.get("per_page") or {}
    wd = split.get("whole_deck") or {}
    if not (pp.get("available") or wd.get("available")):
        return []
    pp_comp = pp.get("components") or {}
    wd_comp = wd.get("components") or {}
    pp_comp_text = (
        f"L1={_fmt(pp_comp.get('l1'))}、L3逐页={_fmt(pp_comp.get('l3_slide'))}"
    )
    wd_comp_text = (
        f"L2={_fmt(wd_comp.get('l2'))}、L3整册={_fmt(wd_comp.get('l3_deck'))}"
    )
    lines = [
        "## 分项分数（逐页 / 整份）",
        "",
        "总分按其天然粒度拆成两个正交子分，与总分并列展示、互不影响。"
        "逐页分回答「每一页做得好不好」，整份分回答「整份对不对、连不连贯」。",
        "",
        "| 子分 | 分数 | 等级 | 构成 | 说明 |",
        "|---|---|---|---|---|",
        _split_part_row("逐页分", pp, pp_comp_text),
        _split_part_row("整份分", wd, wd_comp_text),
        "",
    ]
    lines += _split_score_notes_lines(pp, wd, pp_comp, wd_comp)
    lines.append("")
    return lines


def _gates_section_lines(score: dict) -> list[str]:
    applied = list(score.get("gates_applied") or [])
    if not applied:
        return []
    lines = ["## 严重问题降分规则", ""]
    for g in applied:
        un = g.get("uncapped") or {}
        tail = (f"（应用规则前 total={_fmt(un.get('total'))}、"
                f"det={_fmt(un.get('deterministic'))}）" if un else "")
        lines.append(f"- **{g['gate']}** → {g['effect']}{tail}：{g.get('reason', '')}")
    lines.append("")
    return lines


def _l0_failed_lines(l0: dict) -> list[str]:
    err_cls = l0.get("error_class") or "agent_error"
    infra = ("　（基础设施问题，不计入 agent 成绩）"
             if l0.get("error_class") == "harness_error" else "")
    return [
        "## L0 可执行性：未通过",
        "",
        f"- {l0.get('reason') or '文件无法解析'}",
        f"- 归因：`{err_cls}`{infra}",
        "",
        "后续各层不再评估：结构不可读时任何度量都没有意义。",
    ]


def _failed_check_lines(check: dict) -> list[str]:
    lvl = LEVEL_LABELS.get(check.get("level"), check.get("level"))
    cat = CATEGORY_LABELS.get(check.get("category"), check.get("category"))
    tags = []
    if check.get("escalated"):
        tags.append("已升级为致命：判定不可用")
    elif check.get("level") == "blocker":
        tags.append("高优先级整改；评分 v2 仅连续扣分，不封顶")
    elif check.get("level") in ("must", "should"):
        tags.append("扣分，不影响通过判定")
    if check.get("coverage") is not None:
        tags.append(f"测量覆盖率 {check['coverage']:.0%}")
    suffix = f" · {' · '.join(tags)}" if tags else ""
    lines = [
        f"### {l1_check_name(check['checker'])} `{check['checker']}` — "
        f"{lvl} · {cat} · 得分 {_fmt(check.get('score'), 3)}{suffix}",
        "",
        f"{check.get('message', '')}",
    ]
    if check.get("escalate_reason"):
        lines.extend(["", f"升级依据：{check['escalate_reason']}"])
    evidence = check.get("evidence") or {}
    note = _dedup_note(evidence)
    if note:
        lines.extend(["", f"去重：{note}"])
    offenders = _offender_lines(evidence)
    if offenders:
        lines.extend(["", "```", *offenders, "```"])
    ev = _evidence_line(evidence)
    if ev:
        lines.extend(["", f"其他证据：`{ev}`"])
    lines.append("")
    return lines


def _l1_passed_checks_lines(counted: list[dict]) -> list[str]:
    passed_checks = [c for c in counted if c.get("passed")]
    if not passed_checks:
        return []
    lines = [f"<details><summary>已通过的约束（{len(passed_checks)}）</summary>", ""]
    for check in passed_checks:
        note = _dedup_note(check.get("evidence") or {})
        dedup_str = f"（去重：{note}）" if note else ""
        lines.append(
            f"- {l1_check_name(check['checker'])} `{check['checker']}` "
            f"{_fmt(check.get('score'), 3)} — {check.get('message', '')}{dedup_str}")
    lines.extend(["", "</details>", ""])
    return lines


def _l1_unscored_checks_lines(checks: list[dict]) -> list[str]:
    skipped = [c for c in checks if c.get("status") == "na"]
    errored = [c for c in checks if c.get("status") == "error"]
    if not (skipped or errored):
        return []
    lines = ["## 未参与计分", ""]
    for check in errored:
        lines.append(f"- {l1_check_name(check['checker'])} `{check['checker']}` "
                     f"**执行异常** — {check.get('message', '')}")
    for check in skipped:
        lines.append(f"- {l1_check_name(check['checker'])} `{check['checker']}` "
                     f"不适用 — {check.get('message', '')}")
    lines.append("")
    return lines


def _l1_constraints_section_lines(result: dict) -> list[str]:
    checks = [c for c in ((result.get("l1") or {}).get("checks") or [])
              if c.get("checker") != "whitespace_service"]
    counted = [c for c in checks if c.get("status") in ("ok", "degraded")]
    failed = [c for c in counted if not c.get("passed")]

    order = {"fatal": 0, "blocker": 1, "must": 2, "should": 3}
    failed.sort(key=lambda c: (order.get(c.get("level"), 4), -c.get("weight", 1)))

    lines = [f"## 未通过的约束（{len(failed)} / {len(counted)}）", ""]
    if not failed:
        lines.extend(["全部通过。", ""])
    else:
        for check in failed:
            lines += _failed_check_lines(check)

    lines += _l1_passed_checks_lines(counted)
    lines += _l1_unscored_checks_lines(checks)
    return lines


def _l1_weakest_row(item: dict, slide_rows: dict) -> str | None:
    slide = item.get("slide")
    page = "—" if slide is None else int(slide) + 1
    checker = item.get("worst_checker")
    checker_score = item.get("worst_checker_score")
    scores = (slide_rows.get(slide) or {}).get("checker_scores") or {}
    visible = [
        (name, float(value))
        for name, value in scores.items()
        if name != "whitespace_service" and isinstance(value, (int, float))
    ]
    if checker == "whitespace_service" and visible:
        checker, checker_score = min(visible, key=lambda pair: (pair[1], pair[0]))
    elif checker == "whitespace_service":
        return None
    flag = "内容丢失" if item.get("flagged") else ""
    return (
        f"| {page} | {l1_check_name(checker)} `{checker}` | "
        f"{_fmt(checker_score, 3)} | "
        f"{_fmt(item.get('mean_checker_score'), 3)} | {flag} |"
    )


def _l1_structural_formula_line(result: dict) -> str:
    structural = (result.get("score") or {}).get("l1_structural") or {}
    if not structural.get("available"):
        return "本次没有足够逐页数据，L1 回退使用 CSR。"
    pages = "、".join(
        f"第 {int(item['slide']) + 1} 页"
        for item in structural.get("weakest_pages") or []
        if item.get("slide") is not None)
    scored_l1 = ((result.get("score") or {}).get("components_scored") or {}).get("l1")
    alpha = structural.get("alpha", 0.5)
    return (
        f"基础 L1 = {alpha:.0%} × 全页均值 "
        f"{_fmt(structural.get('mean'), 4)} + "
        f"{1 - alpha:.0%} × 最差 "
        f"{structural.get('tail_fraction', 0.2):.0%} 页面均值 "
        f"{_fmt(structural.get('lower_tail'), 4)} = "
        f"**{_fmt(structural.get('score'), 4)}**；再使用 "
        f"{_fmt(structural.get('deficit_gain'), 2)}× 缺陷倍率，"
        f"计分 L1 = **{_fmt(scored_l1, 4)}**。"
        + (f" 长尾页面：{pages}。" if pages else "")
    )


def _l1_per_slide_section_lines(result: dict) -> list[str]:
    per_slide = (result.get("l1") or {}).get("per_slide") or {}
    weakest = per_slide.get("weakest_slides") or []
    if not weakest:
        return []
    lines = [
        "## L1 逐页长尾分布",
        "",
        _l1_structural_formula_line(result),
        "",
        "| 页 | 最弱检查项 | 该项得分 | 本页各项均分 | 标记 |",
        "|---:|---|---:|---:|---|",
    ]
    slide_rows = {
        row.get("slide"): row for row in (per_slide.get("slides") or [])
    }
    for item in weakest:
        row_str = _l1_weakest_row(item, slide_rows)
        if row_str is not None:
            lines.append(row_str)
    lines.append("")
    lowest = per_slide.get("lowest_scoring_slide")
    if lowest is not None and lowest != per_slide.get("worst_slide"):
        lines.append(f"标记为内容丢失的页面排在前面。全篇数值最低的是第 "
                     f"{int(lowest) + 1} 页"
                     f"（{_fmt(per_slide.get('lowest_score'), 3)}），"
                     "但它只是某个比例偏低：占比类分数在元素少的页面上天然更敏感。")
        lines.append("")
    flagged = per_slide.get("content_loss_slides") or []
    if flagged:
        pages = "、".join(f"第 {int(n) + 1} 页" for n in flagged)
        lines.append(f"报告了文字裁切或遮挡的页面：{pages}。"
                     "该情况已由 L1 否决规则处理，此处仅标注位置。")
        lines.append("")
    lines.append("分数取自去重与模型复核之前的确定性检查结果。页面分使用已测逐页"
                 "检查项的加权 1.5 次幂缺陷均值，突出严重失败但不直接取最低项；"
                 "CSR 继续作为检查项/对象级审计指标保留。")
    lines.append("")
    return lines


def _l1_judge_section_lines(result: dict) -> list[str]:
    judge = (result.get("l1") or {}).get("judge") or {}
    if not judge:
        return []
    lines = ["## L1 扣分合理性复核", ""]
    if judge.get("available"):
        lines.append(f"模型 `{judge.get('model')}` 复核了 "
                     f"{len(judge.get('items') or [])} 项已有扣分；"
                     "只校准扣分幅度，不新增问题、不改 fatal/L0。")
        lines.extend([
            "",
            "| 检查项 | 原始扣分 | 调整后扣分 | 实际倍率 | 置信度 | 理由 |",
            "|---|---:|---:|---:|---:|---|",
        ])
        for item in judge.get("items") or []:
            lines.append(f"| `{item.get('checker')}` | "
                         f"{_fmt(item.get('raw_deduction'), 4)} | "
                         f"{_fmt(item.get('adjusted_deduction'), 4)} | "
                         f"{_fmt(item.get('applied_multiplier'), 2)} | "
                         f"{_fmt(item.get('confidence'), 2)} | "
                         f"{item.get('rationale') or ''} |")
    else:
        lines.append(f"未执行：{judge.get('unavailable_reason') or '无可复核项'}")
    lines.append("")
    return lines


def _caveats_section_lines(score: dict, env: dict) -> list[str]:
    notes = list(score.get("notes") or [])
    if env.get("fonts_missing"):
        notes.append(f"渲染时缺失字体 {env['fonts_missing']}，已发生替换，"
                     "版面度量与观感判断均受影响")
    elif env.get("fonts_missing") is None and env.get("render_status") == "ok":
        notes.append("无法清点本机字体，因此无法判断是否发生字形替换；"
                     "该分数不可与已知字体集下的分数比较")
    for hole in _glyph_holes(env.get("font_restoration")):
        notes.append(hole)
    if env.get("render_status") not in ("ok", None):
        reason = env.get("render_error")
        reason_tail = (f"；原因：{reason}" if reason
                       else "；未记录原因，这本身是需要修的缺陷")
        notes.append(f"渲染状态 `{env.get('render_status')}`：依赖渲染的度量已降级{reason_tail}")
    text_layer = env.get("text_layer") or {}
    if env.get("render_status") == "ok" and text_layer.get("status") != "ok":
        notes.append("未能读取渲染文字层，文本溢出只能按结构估算；"
                     "估算不足以断言内容丢失，相关判定已降级为提示")
    if not notes:
        return []
    lines = ["## 需要注意", ""]
    for note in notes:
        lines.append(f"- {note}")
    lines.append("")
    return lines


def _footer_lines(result: dict, env: dict) -> list[str]:
    return [
        "---",
        "",
        f"`ppt_eval {env.get('ppt_eval_version')}`　"
        f"渲染器 `{env.get('renderer') or 'none'} "
        f"{env.get('renderer_version') or ''}`　"
        f"schema `{result.get('schema_version')}`",
    ]


def render_scorecard(result: dict, *, lang: str = "en") -> str:
    if lang != "zh" or "layers" in result:
        from .localized import render
        return render(result, lang)
    score = result.get("score") or {}
    env = result.get("environment") or {}
    deck = result.get("deck") or {}
    l0 = result.get("l0") or {}

    lines = _header_lines(result, score, deck)
    lines += _score_overview_lines(result, score)
    lines += _split_scores_section_lines(score)
    lines += _gates_section_lines(score)

    if not l0.get("l0_passed", True):
        lines += _l0_failed_lines(l0)
        return "\n".join(lines) + "\n"

    lines += _l1_constraints_section_lines(result)
    lines += _l1_per_slide_section_lines(result)
    lines += _l1_judge_section_lines(result)
    lines += _signals_section(result.get("signals"))
    lines += _l2_section(result.get("l2"))
    lines += _l3_section(result.get("l3"))
    lines += _whitespace_section(result.get("whitespace_detect"))
    lines += _alignment_section(result.get("alignment_detect"))
    lines += _caveats_section_lines(score, env)
    lines += _footer_lines(result, env)
    return "\n".join(lines) + "\n"
