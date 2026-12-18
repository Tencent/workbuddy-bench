"""Role-profiled L3 judging for rubric v3 and later.

The legacy judge intentionally stays untouched: v3 changes the response protocol,
aggregation order and audit evidence, not just dimension names. Keeping this
implementation separate makes score comparability boundaries executable.
"""

from __future__ import annotations

import io
import math
import os
import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from core.providers import Provider, ProviderUnavailable, Request, extract_json, read_png
from core.scoring.score import L3Summary
from .deduction import compute_dimension_score
from .deduction_100 import compute_l3_deduction_100
from .rubric import Dimension, Rubric


def resolve_ai_template_tendency(
    deck_gate: dict, slides: list[dict], role_weights: dict
) -> dict:
    if len(slides) < 2:
        return {
            "score": None,
            "label": None,
            "mean_causality": None,
            "standardization_factor": None,
            "causality_deficit": None,
            "core": None,
            "support": None,
            "strong_core_gate": False,
        }
    values = []
    for slide in slides:
        role = slide.get("primary_role")
        causality = (slide.get("ai_style_local") or {}).get("content_visual_causality", 0)
        values.append((float(causality), float(role_weights.get(role, 1.0))))
    total = sum(weight for _, weight in values)
    mean_causality = sum(value * weight for value, weight in values) / total
    standardization = float(deck_gate.get("template_standardization", 0)) / 2
    decorative = float(deck_gate.get("decorative_defaultness", 0)) / 2
    specificity_deficit = 1 - float(deck_gate.get("content_specificity", 0)) / 2
    rhythm_deficit = 1 - float(deck_gate.get("narrative_rhythm_variation", 0)) / 2
    causality_deficit = 1 - mean_causality / 2
    core = min(standardization, causality_deficit)
    support = (decorative + specificity_deficit + rhythm_deficit) / 3
    risk = round(100 * (0.70 * core + 0.30 * support))
    if core < 0.50:
        risk = min(risk, 49)
    risk = max(0, min(100, risk))
    label = (
        "low" if risk <= 24
        else "visible" if risk <= 49
        else "strong" if risk <= 74
        else "dominant"
    )
    return {
        "score": risk,
        "label": label,
        "mean_causality": round(mean_causality, 4),
        "standardization_factor": round(standardization, 4),
        "causality_deficit": round(causality_deficit, 4),
        "core": round(core, 4),
        "support": round(support, 4),
        "strong_core_gate": core >= 0.50,
    }

MAX_DECK_IMAGES = 20
CONTACT_SHEET_TARGET_SLIDES = 16
CONTACT_SHEET_CELL_WIDTH = 320
CONTACT_SHEET_LABEL_HEIGHT = 26
CONTACT_SHEET_GAP = 10
CONFIDENCE = {"low", "medium", "high"}
ENV_MAX_DECK_IMAGES = "PPT_EVAL_MAX_DECK_IMAGES"
ENV_RETRY_ATTEMPT = "PPT_EVAL_L3_RETRY_ATTEMPT"


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


#:
SLIM_SLIDE_JUDGE = _env_flag("PPT_EVAL_L3_SLIM_SLIDES", False)
SKIP_DECK_VLM = _env_flag("PPT_EVAL_L3_SKIP_DECK", False)


@dataclass
class V3DimensionResult:
    dimension: str
    score: float | None
    confidence: str = "low"
    evidence: list[dict] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)
    rationale: str = ""
    unjudgeable_reason: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {
            "dimension": self.dimension,
            "score": self.score,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "reason_codes": self.reason_codes,
            "rationale": self.rationale,
            "unjudgeable_reason": self.unjudgeable_reason,
        }
        out.update(self.extra)
        return out


@dataclass
class V3SlideResult:
    slide_index: int
    primary_role: str
    role_confidence: str
    key_slide: bool
    style_tags: list[str]
    style_intent_summary: str
    dimension_results: dict[str, V3DimensionResult]
    normalizations: list[str] = field(default_factory=list)
    base_slide_score: float | None = None
    slide_score: float | None = None
    critical_issues: list[str] = field(default_factory=list)
    holistic_adjudication: dict | None = None
    ai_style_local: dict | None = None
    score_ceiling: float | None = None
    ceiling_reason: str | None = None
    defect_pass: list[dict] | None = None

    def to_dict(self) -> dict:
        return {
            "slide_index": self.slide_index,
            "defect_pass": self.defect_pass,
            "primary_role": self.primary_role,
            "role_confidence": self.role_confidence,
            "key_slide": self.key_slide,
            "style_tags": self.style_tags,
            "style_intent_summary": self.style_intent_summary,
            "dimension_results": {
                key: value.to_dict() for key, value in self.dimension_results.items()
            },
            "normalizations": self.normalizations,
            "base_slide_score": (
                None if self.base_slide_score is None
                else round(self.base_slide_score, 3)),
            "slide_score": (None if self.slide_score is None
                            else round(self.slide_score, 3)),
            "critical_issues": self.critical_issues,
            "holistic_adjudication": self.holistic_adjudication,
            "ai_style_local": self.ai_style_local,
            "score_ceiling": self.score_ceiling,
            "ceiling_reason": self.ceiling_reason,
        }


@dataclass
class V3DeckResult:
    style_tags: list[str]
    style_intent_summary: str
    dimension_results: dict[str, V3DimensionResult]
    normalizations: list[str] = field(default_factory=list)
    ai_template_gate: dict | None = None

    def to_dict(self) -> dict:
        return {
            "deck_style_tags": self.style_tags,
            "style_intent_summary": self.style_intent_summary,
            "dimension_results": {
                key: value.to_dict() for key, value in self.dimension_results.items()
            },
            "normalizations": self.normalizations,
            "ai_template_gate": self.ai_template_gate,
        }


@dataclass
class V3Run:
    slides: list[V3SlideResult] = field(default_factory=list)
    deck: V3DeckResult | None = None
    errors: list[str] = field(default_factory=list)


def _opt_round(value, digits: int = 3):
    return None if value is None else round(value, digits)


def _collect_v3_per_item(slide_results, deck_result):
    per_item = []
    for slide in slide_results:
        for dim in slide.dimension_results.values():
            item = dim.to_dict()
            item["slide"] = slide.slide_index
            per_item.append(item)
    if deck_result:
        for dim in deck_result.dimension_results.values():
            item = dim.to_dict()
            item["slide"] = None
            per_item.append(item)
    return per_item


def _deck_payload_fields(deck_result):
    if deck_result is None:
        return {
            "deck_dimension_results": {},
            "ai_template_gate": None,
            "deck_style_tags": [],
            "style_intent_summary": "",
        }
    return {
        "deck_dimension_results": {
            key: value.to_dict()
            for key, value in deck_result.dimension_results.items()
        },
        "ai_template_gate": deck_result.ai_template_gate,
        "deck_style_tags": deck_result.style_tags,
        "style_intent_summary": deck_result.style_intent_summary,
    }


@dataclass
class V3Result:
    available: bool = False
    unavailable_reason: str | None = None
    rubric: Rubric | None = None
    model: str | None = None
    provider: str | None = None
    runs: list[V3Run] = field(default_factory=list)
    dimensions: dict[str, float] = field(default_factory=dict)
    dimension_weights: dict[str, float] = field(default_factory=dict)
    weighted_5: float | None = None
    slide_quality: float | None = None
    bottom_quartile_score: float | None = None
    communication_index: float | None = None
    aesthetic_index: float | None = None
    legacy_aesthetic_index: float | None = None
    polish_index: float | None = None
    beauty_index: float | None = None
    beautiful_slide_ratio: float | None = None
    exceptional_slide_ratio: float | None = None
    ai_template_tendency: int | None = None
    ai_template_label: str | None = None
    ai_template_diagnostics: dict = field(default_factory=dict)
    ai_template_quality_score: float | None = None
    ai_template_weight: float = 0.0
    overall_before_ai_template: float | None = None
    anchor_mode: str | None = None
    anchor_set_version: str | None = None
    anchor_set_hash: str | None = None
    resolver_versions: dict = field(default_factory=dict)
    context_mode: str = "missing"
    overall_profile: str | None = None
    non_compensatory: dict | None = None
    grade: str | None = None
    quality_passed: bool | None = None
    confidence: str = "low"
    slide_results: list[V3SlideResult] = field(default_factory=list)
    deck_result: V3DeckResult | None = None
    strengths: list[dict] = field(default_factory=list)
    priority_issues: list[dict] = field(default_factory=list)
    broken_slides: list[int] = field(default_factory=list)
    slide_count: int = 0
    spread: float | None = None
    validated: bool = False
    cache_hits: int = 0
    cache_misses: int = 0
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    evidence_blend: dict | None = None

    def summary(self) -> L3Summary:
        # Split-score inputs. slide_quality is the per-page aggregated score on
        # the same 1..5 scale as weighted_5. The deck dimensions and their
        # overall-profile weights (renormalised over the deck dims alone) feed
        # the whole-deck split. Both are None/empty for single-slide decks and
        # for legacy rubrics, where the split degrades to L1-only / L2-only.
        deck_dims: dict[str, float] = {}
        deck_weights: dict[str, float] = {}
        if self.deck_result is not None and self.overall_profile:
            profile_weights = (((self.rubric.config.get("aggregation") or {})
                                 .get("overall_profiles") or {})
                                .get(self.overall_profile) or {}).get("weights") or {}
            deck_ids = {d.id for d in (self.rubric.whole_deck()
                                       if self.rubric else [])}
            for dim_id, res in self.deck_result.dimension_results.items():
                if dim_id in deck_ids and res.score is not None:
                    deck_dims[dim_id] = float(res.score)
                    w = float(profile_weights.get(dim_id, 0.0))
                    if w > 0:
                        deck_weights[dim_id] = w
            total_w = sum(deck_weights.values())
            if total_w > 0:
                deck_weights = {k: round(v / total_w, 4)
                                for k, v in deck_weights.items()}
            else:
                deck_dims, deck_weights = {}, {}
        # Same single source as the report payload, so the component a profile
        # asks for and the number printed in the report can never disagree.
        deduction = compute_l3_deduction_100(self._payload())
        return L3Summary(
            evidence_blend=self.evidence_blend,
            dimensions=dict(self.dimensions),
            weights=dict(self.dimension_weights),
            overall_score_5=self.weighted_5,
            deduction_100=(None if deduction is None
                           else deduction.get("score_100")),
            model=self.model,
            prompt_version=None if self.rubric is None else self.rubric.version,
            validated=self.validated,
            runs=len(self.runs),
            spread=self.spread,
            broken_slides=list(self.broken_slides),
            slide_count=self.slide_count,
            slide_quality_5=self.slide_quality,
            deck_dimensions_5=deck_dims,
            deck_dimension_weights=deck_weights,
        )

    def to_dict(self) -> dict:
        payload = self._payload()
        payload["deduction_100"] = compute_l3_deduction_100(payload)
        if self.evidence_blend is not None:
            payload["evidence_blend"] = self.evidence_blend
        return payload

    def _payload(self) -> dict:
        per_item = _collect_v3_per_item(self.slide_results, self.deck_result)
        deck_fields = _deck_payload_fields(self.deck_result)
        broken_share = (
            round(len(self.broken_slides) / self.slide_count, 4)
            if self.slide_count else None
        )
        return {
            "l3_version": "2.0",
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "model": self.model,
            "provider": self.provider,
            "rubric": None if self.rubric is None else self.rubric.to_dict(),
            "l3_validated": self.validated,
            "context_mode": self.context_mode,
            "overall_profile": self.overall_profile,
            "non_compensatory": self.non_compensatory,
            "overall_score": _opt_round(self.weighted_5),
            "weighted_5": _opt_round(self.weighted_5),
            "grade": self.grade,
            "quality_passed": self.quality_passed,
            "confidence": self.confidence,
            "slide_quality_summary": {
                "score": _opt_round(self.slide_quality),
                "bottom_quartile_score": _opt_round(self.bottom_quartile_score),
            },
            "communication_index": _opt_round(self.communication_index),
            "aesthetic_index": _opt_round(self.aesthetic_index),
            "legacy_aesthetic_index": _opt_round(self.legacy_aesthetic_index),
            "polish_index": _opt_round(self.polish_index),
            "beauty_index": _opt_round(self.beauty_index),
            "beautiful_slide_ratio": _opt_round(self.beautiful_slide_ratio, 4),
            "exceptional_slide_ratio": _opt_round(self.exceptional_slide_ratio, 4),
            "ai_template_tendency": self.ai_template_tendency,
            "ai_template_label": self.ai_template_label,
            "ai_template_diagnostics": self.ai_template_diagnostics,
            "ai_template_quality_score": _opt_round(self.ai_template_quality_score),
            "ai_template_weight": round(self.ai_template_weight, 4),
            "overall_before_ai_template": _opt_round(self.overall_before_ai_template),
            "anchor_mode": self.anchor_mode,
            "anchor_set_version": self.anchor_set_version,
            "anchor_set_hash": self.anchor_set_hash,
            "resolver_versions": self.resolver_versions,
            "dimensions_5": {
                key: round(value, 3) for key, value in self.dimensions.items()
            },
            "deck_dimension_results": deck_fields["deck_dimension_results"],
            "ai_template_gate": deck_fields["ai_template_gate"],
            "slide_results": [slide.to_dict() for slide in self.slide_results],
            "deck_style_tags": deck_fields["deck_style_tags"],
            "style_intent_summary": deck_fields["style_intent_summary"],
            "strengths": self.strengths,
            "priority_issues": self.priority_issues,
            "runs": len(self.runs),
            "spread": _opt_round(self.spread),
            "cache": {"hits": self.cache_hits, "misses": self.cache_misses},
            "broken_slides": self.broken_slides,
            "broken_share": broken_share,
            "per_item": per_item,
            "notes": self.notes,
            "errors": self.errors,
        }



SYSTEM = (
    "你是资深演示文稿设计评审。只依据渲染图片和显式上下文评分。"
    "严格遵守 metric ownership：L1 已负责字号阈值、对比度、重叠、溢出和越界，"
    "L3 不得对 L1 已定位的同一对象和同一视觉后果重复扣分；"
    "但不得因此豁免同页其他区域的构图混乱、视觉拥挤或对齐问题。"
    + ("先识别页面角色，再依据完整档位给分。" if SLIM_SLIDE_JUDGE else
       "先识别页面角色和视觉意图，再记录证据，最后依据完整档位给分。")
    +     "不因极简、繁复、商务、活泼、奢华或实验等风格类别本身加减分。"
)


def _system_prompt(rubric: Rubric) -> str:
    override = str(rubric.config.get("judge_system") or "").strip()
    return override or SYSTEM


def _contact_sheet(
        pages: list[tuple[int, str]]) -> bytes | None:
    """Render ordered slide thumbnails with visible 1-based page labels."""
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError:
        return None
    if not pages:
        return None

    columns = max(1, math.ceil(math.sqrt(len(pages))))
    rows = math.ceil(len(pages) / columns)
    cell_width = CONTACT_SHEET_CELL_WIDTH
    thumb_height = round(cell_width * 9 / 16)
    cell_height = CONTACT_SHEET_LABEL_HEIGHT + thumb_height
    gap = CONTACT_SHEET_GAP
    sheet = Image.new(
        "RGB",
        (gap + columns * (cell_width + gap),
         gap + rows * (cell_height + gap)),
        (30, 30, 34),
    )
    draw = ImageDraw.Draw(sheet)
    for position, (slide_index, path) in enumerate(pages):
        column = position % columns
        row = position // columns
        x = gap + column * (cell_width + gap)
        y = gap + row * (cell_height + gap)
        draw.rectangle(
            [x, y, x + cell_width - 1, y + cell_height - 1],
            fill=(245, 245, 245),
        )
        draw.text((x + 8, y + 6), f"P{slide_index + 1}", fill=(24, 24, 28))
        try:
            with Image.open(path) as source:
                image = source.convert("RGB")
                fitted = ImageOps.contain(
                    image, (cell_width, thumb_height),
                    method=Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            draw.text(
                (x + 8, y + CONTACT_SHEET_LABEL_HEIGHT + 8),
                "render unavailable", fill=(140, 30, 30))
            continue
        image_x = x + (cell_width - fitted.width) // 2
        image_y = (
            y + CONTACT_SHEET_LABEL_HEIGHT
            + (thumb_height - fitted.height) // 2
        )
        sheet.paste(fitted, (image_x, image_y))

    output = io.BytesIO()
    sheet.save(output, format="JPEG", quality=88, optimize=True)
    return output.getvalue()


def _deck_request_images(
        pngs: list[tuple[int, str]], max_images: int
        ) -> tuple[list[bytes], list[list[int]], list[int]]:
    """Compact every page into contact sheets, then spend spare slots on key pages."""
    if not pngs:
        return [], [], []
    max_images = max(1, max_images)
    wanted_sheets = math.ceil(len(pngs) / CONTACT_SHEET_TARGET_SLIDES)
    sheet_count = max(1, min(max_images, wanted_sheets))
    chunk_size = math.ceil(len(pngs) / sheet_count)
    chunks = [
        pngs[start:start + chunk_size]
        for start in range(0, len(pngs), chunk_size)
    ]
    images: list[bytes] = []
    sheet_pages: list[list[int]] = []
    for chunk in chunks:
        encoded = _contact_sheet(chunk)
        if encoded is None:
            continue
        images.append(encoded)
        sheet_pages.append([index for index, _ in chunk])

    spare = max(0, max_images - len(images))
    candidates = [pngs[0]]
    if len(pngs) > 1:
        candidates.append(pngs[-1])
    if len(pngs) > 2:
        candidates.append(pngs[round((len(pngs) - 1) / 2)])
    key_pages: list[int] = []
    seen: set[int] = set()
    for index, path in candidates:
        if len(key_pages) >= spare or index in seen:
            continue
        data = read_png(path)
        if data is None:
            continue
        seen.add(index)
        key_pages.append(index)
        images.append(data)
    return images, sheet_pages, key_pages


def _context_mode(context: dict | None) -> str:
    context = context or {}
    goal = bool(str(context.get("presentation_goal") or "").strip())
    audience = bool(str(context.get("audience") or "").strip())
    return "explicit" if goal and audience else ("partial" if goal or audience else "missing")


def _context_block(context: dict | None, *, for_slide: bool = False) -> str:
    context = context or {}
    mode = _context_mode(context)
    lines = [f"显式上下文模式：{mode}。"]
    for key in ("task_requirements", "presentation_goal", "audience", "brand_constraints",
                "visual_priority"):
        value = context.get(key)
        if value:
            lines.append(f"{key}: {value}")
    if mode != "explicit":
        if for_slide:
            lines.append("不得自行编造缺失的受众或目标。")
        else:
            lines.append("不得自行编造缺失的受众或目标；audience_goal_fit 必须为 null。")
    return "\n".join(lines)


def _whitespace_disabled_for_judge(rubric: Rubric) -> bool:
    if rubric.by_id("composition_alignment") is None:
        return True
    if rubric.config.get("whitespace_owner") == "l1":
        return True
    return rubric.config.get("whitespace_scoring", {}).get("mode") == "independent_area"


def _format_slide_whitespace(rule: str, evidence: dict, target_page: int) -> str:
    page = next(
        (item for item in (evidence.get("pages") or [])
         if isinstance(item, dict) and item.get("page_no") == target_page),
        None,
    )
    if page is None:
        return f"{rule}\n本页无可用留白测量。"
    boxes = [
        item.get("bbox") for item in (page.get("defects") or [])
        if isinstance(item, dict) and item.get("bbox")
    ]
    return (
        f"{rule}\n本页留白测量：label={page.get('label') or 'UNCERTAIN'}，"
        f"reason_code={page.get('reason_code') or 'NONE'}，"
        f"confidence={page.get('confidence')}，"
        f"有效异常框（0-1000 xyxy）={boxes}。"
    )


def _whitespace_evidence_block(rubric: Rubric, context: dict | None,
                               slide_index: int | None = None) -> str:
    """Serialize independent whitespace evidence for composition scoring only."""
    if _whitespace_disabled_for_judge(rubric):
        return ""
    evidence = ((context or {}).get("evidence") or {}).get("whitespace") or {}
    if not isinstance(evidence, dict) or not evidence.get("available"):
        return ""
    rule = (
        "留白检测是独立测量证据，不是最终判决。仅用于 "
        "composition_alignment 的 comp_whitespace 判断；必须结合页面图片，"
        "不得机械照抄 ISSUE，不得在其他维度重复扣分。"
    )
    if slide_index is None:
        issue_pages = evidence.get("issue_pages") or []
        return (
            f"{rule}\n整套留白摘要：{int(evidence.get('page_count') or 0)} 页，"
            f"有效 ISSUE {len(issue_pages)} 页，页码={issue_pages}。"
        )
    return _format_slide_whitespace(rule, evidence, slide_index + 1)


def _alignment_evidence_block(rubric: Rubric, context: dict | None,
                              slide_index: int | None = None) -> str:
    """Tell the general judge that alignment has a separate visual adjudicator."""
    if rubric.by_id("composition_alignment") is None:
        return ""
    evidence = ((context or {}).get("evidence") or {}).get("alignment") or {}
    if not isinstance(evidence, dict) or not evidence.get("available"):
        return ""
    rule = (
        "对齐采用独立的“几何候选→标注裁剪→VLM 复核”链路。"
        "composition_alignment 在本次主判中只评构图与空间，不要再次因对齐候选扣分；"
        "系统会在主判后聚合已确认的对齐结果。"
    )
    if slide_index is None:
        return (
            f"{rule}\n对齐专判 ISSUE 页（1-based）="
            f"{evidence.get('issue_pages') or []}。")
    page_no = slide_index + 1
    page = next(
        (item for item in evidence.get("pages") or []
         if isinstance(item, dict) and item.get("page_no") == page_no),
        None)
    if page is None:
        return f"{rule}\n本页没有规则候选，不据此推断对齐好坏。"
    return (
        f"{rule}\n本页对齐专判：label={page.get('label')}，"
        f"alignment_score={page.get('alignment_score')}，"
        f"confirmed_findings={len(page.get('findings') or [])}。"
    )


def _roles_block(rubric: Rubric) -> str:
    roles = rubric.config.get("page_roles") or {}
    lines = ["页面角色（按应该表达的信息关系，而非当前已有元素判定）："]
    for role, cfg in roles.items():
        lines.append(f"- {role}: {cfg.get('definition', '')}")
    lines.append("冲突时优先：data > process_structure > comparison > "
                 "case_scene > explanation。")
    return "\n".join(lines)


def _dimension_block(dim: Dimension, *, slim: bool = False,
                     deduction: bool = False) -> str:
    lines = [
        f"维度 {dim.id}（{dim.name}）",
        f"定义：{dim.criteria}",
    ]
    if not slim:
        if dim.excludes:
            lines.append(f"不负责：{dim.excludes}")
        if dim.defect_checklist:
            lines.append("必查缺陷（逐条检查，发现即写成带 severity 的负向证据）：")
            lines += [f"- {item}" for item in dim.defect_checklist]
    lines.append("档位参考（用于判断证据强弱，不需要打分）：" if deduction else "档位：")
    for band in sorted(dim.bands, reverse=True):
        lines.append(f"{band}: {dim.bands[band]}")
    if not slim:
        lines.append("合法 reason_codes: " + (
            ", ".join(dim.reason_codes) if dim.reason_codes else "无"))
    return "\n".join(lines)


def _scale_calibration_block(
        rubric: Rubric, *, with_evidence_ceilings: bool = True) -> str:
    cfg = rubric.config.get("score_scale") or {}
    meaning = cfg.get("global_meaning") or {}
    rules = cfg.get("calibration_rules") or []
    if not meaning and not rules:
        return ""

    lines = [f"分值含义（{rubric.lo}–{rubric.hi}）："]
    lines += [f"{band}: {meaning[band]}" for band in sorted(meaning, reverse=True)]

    step = rubric.step
    if step < 1.0:
        allowed = _allowed_scores(rubric)
        lines.append(
            f"合法分值：{allowed}。"
            + str(cfg.get("half_step_meaning") or "").strip())

    ceilings = rubric.positive_evidence_ceilings if with_evidence_ceilings else {}
    if ceilings:
        lines.append(
            "正向证据天花板（硬性，超出会被自动压回）："
            + "；".join(
                f"{count} 条正向证据最高 {ceilings[count]:g} 分"
                for count in sorted(ceilings)))

    defects = rubric.defect_scoring
    if defects and with_evidence_ceilings:
        levels = defects["levels"]
        lines.append(
            "缺陷严重度与封顶（硬性，维度分超出会被自动压回）：" + "；".join(
                f"{name}={level['meaning']}最高 {float(level['ceiling']):g} 分"
                for name, level in levels.items()))
        lines += [
            f"- 同一维度有 {int(rule['min_count'])} 条及以上 {rule['severity']} "
            f"或更严重的问题，最高 {float(rule['ceiling']):g} 分"
            for rule in defects.get("escalation") or []]

    if rules:
        lines.append("校准规则：")
        lines += [f"- {rule}" for rule in rules]
    return "\n".join(lines)


def _deduction_block(rubric: Rubric, *, for_deck: bool = False) -> str:
    cfg = rubric.deduction_scoring
    negative = cfg.get("negative") or {}
    positive = cfg.get("positive") or {}

    def levels(table: dict) -> list[str]:
        return [
            f"- {name}：" + str(
                (level.get("deck_meaning") if for_deck else None)
                or level["meaning"]).strip()
            for name, level in table.items()]

    lines = ["本轮不打分：只记录证据，并为每条证据选择档位；分数由系统根据证据计算。",
             "负向证据的 severity（严重度）："]
    lines += levels(negative.get("severity") or {})
    lines.append("负向证据的 scope（影响范围）：")
    lines += levels(negative.get("scope") or {})
    lines.append("正向证据的 strength（强度）：")
    lines += levels(positive.get("strength") or {})
    rules = cfg.get("rules") or []
    if rules:
        lines.append("证据规则：")
        lines += [f"- {rule}" for rule in rules]
    return "\n".join(lines)


def _allowed_scores(rubric: Rubric) -> str:
    step = rubric.step
    count = round((rubric.hi - rubric.lo) / step) + 1
    values = [rubric.lo + index * step for index in range(count)]
    return "、".join(f"{value:g}" for value in values)


def _score_format_rule(rubric: Rubric) -> str:
    if rubric.step >= 1.0:
        return f"必须是 {rubric.lo} 到 {rubric.hi} 的整数"
    return f"必须取自 {_allowed_scores(rubric)}（允许 0.5 半档）"


def _style_block(rubric: Rubric) -> str:
    cfg = rubric.config.get("aesthetic_judging") or {}
    intent = cfg.get("style_intent") or {}
    axes = cfg.get("formal_axes") or {}
    lines = [
        "style_tags 只描述意图且不计分；每页/整套最多 3 个。合法标签：" +
        ", ".join(intent.get("allowed_tags") or []),
        "形式轴：" + "；".join(f"{key}={value}" for key, value in axes.items()),
        "审美防偏规则：",
    ]
    lines.extend(f"- {rule}" for rule in cfg.get("guardrails") or [])
    return "\n".join(lines)


def _positive_evidence_rule(rubric: Rubric) -> str:
    prefixes = tuple((rubric.config.get("reason_code_rules") or {})
                     .get("positive_prefixes") or ())
    if not prefixes:
        return "正向证据的 reason_code 可为 null。"
    owners = [dim.id for dim in (rubric.per_slide() + rubric.whole_deck())
              if any(code.startswith(prefixes) for code in dim.reason_codes)]
    if not owners:
        return "正向证据的 reason_code 可为 null。"
    all_dims = {dim.id for dim in rubric.per_slide() + rubric.whole_deck()}
    if set(owners) == all_dims:
        return ("正向证据必须使用本维度以 "
                + "、".join(prefixes) + " 开头的 reason_code。")
    return ("正向证据在 " + "/".join(owners) + " 中必须使用本维度对应的 "
            + "、".join(prefixes) + " 代码，其他维度可使用 null。")


def _bbox_annotations(rubric: Rubric) -> dict[str, str]:
    value = rubric.config.get("evidence_annotation")
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def _bbox_contract(rubric: Rubric) -> str:
    annotations = _bbox_annotations(rubric)
    if not annotations:
        return ""
    spec = rubric.config.get("evidence_bbox") or {}
    min_size = int(spec.get("min_size") or 20)
    lines = [
        "以下 reason_code 的证据必须附带 bbox，指出页面上的具体位置：",
    ]
    lines += [f"- {code}：{what}" for code, what in annotations.items()]
    lines.append(
        f'bbox 格式 "bbox":[x1,y1,x2,y2]，整数 0-1000，原点在图片左上角，'
        f"x1<x2、y1<y2，每边不小于 {min_size}。"
    )
    lines.append(
        "第一个数是横坐标：x 从左边缘往右量，y 从上边缘往下量。"
        "不要写成 [y1,x1,y2,x2]。例如页面左下角的一小块是 [60,820,180,900]，"
        "顶部标题栏偏左的一小块是 [170,20,420,60]。"
    )
    lines += [f"- {rule}" for rule in (spec.get("rules") or [])]
    lines.append("其他 reason_code 不需要 bbox，写 null 或省略。")
    return "\n".join(lines)


def _evidence_contract(rubric: Rubric, *, for_deck: bool = False) -> str:
    positive_rule = (
        "formal_aesthetics 正向证据使用 aest_base_/aest_qual_ 代码，"
        "visual_voice 正向证据使用 voice_pos_ 代码，其他功能维度正向证据可为 null。"
        if rubric.anchor_gated_v32 else _positive_evidence_rule(rubric)
    )
    bbox_contract = _bbox_contract(rubric)
    cross_slide = rubric.config.get("deck_cross_slide_evidence") or {}
    cross_slide_contract = ""
    if for_deck and cross_slide:
        codes = ", ".join(cross_slide.get("slide_indices_required_for") or [])
        minimum = int(cross_slide.get("min_slide_indices") or 2)
        cross_slide_contract = (
            f"整套跨页证据中，以下 reason_code 的每条 evidence 必须额外包含 "
            f'"slide_indices":[至少 {minimum} 个互不重复的 0-based 原始页码]：'
            f"{codes}。observation 必须明确比较这些页面，不能只写笼统形容词。"
        )
    if rubric.deduction_scoring:
        cfg = rubric.deduction_scoring
        severities = "|".join((cfg["negative"]).get("severity") or {})
        scopes = "|".join((cfg["negative"]).get("scope") or {})
        strengths = "|".join((cfg["positive"]).get("strength") or {})
        max_items = int(cfg.get("max_evidence", 6))
        head = (
            '每个 dimension_result 格式（不要输出 score）：{"evidence":['
            '{"region":"top-left|center|full-slide等","observation":"只写可见事实",'
            '"polarity":"positive|negative|neutral","reason_code":"合法代码或null",'
            f'"severity":"{severities}（仅 negative 填写，其余为 null）",'
            f'"scope":"{scopes}（仅 negative 填写，其余为 null）",'
            f'"strength":"{strengths}（仅 positive 填写，其余为 null）",'
            '"bbox":[x1,y1,x2,y2]或null}],'
            '"confidence":"high|medium|low",'
            '"reason_codes":["证据中出现的全部非空代码"],'
            '"rationale":"20到180字"}。'
            f"每个维度 1 到 {max_items} 条 evidence：先写负向证据，按严重度从高到低，"
            "再写正向证据；既没有问题也没有亮点时写一条 neutral。"
        )
        return (
            head +
            "负向证据必须使用本维度合法 reason_code；neutral 必须为 null。"
            + positive_rule +
            "reason_codes 必须与 evidence 非空代码集合完全一致。"
            + cross_slide_contract
            + (f"\n{bbox_contract}" if bbox_contract else "")
        )
    if rubric.defect_scoring:
        severities = "|".join(rubric.defect_scoring["levels"])
        head = (
            '每个 dimension_result 格式（先写 evidence 再给 score）：{"evidence":['
            '{"region":"top-left|center|full-slide等","observation":"只写可见事实",'
            '"polarity":"positive|negative|neutral","reason_code":"合法代码或null",'
            f'"severity":"{severities}（仅 negative 填写，其余为 null）",'
            '"bbox":[x1,y1,x2,y2]或null}],'
            '"score":1到5或null,"confidence":"high|medium|low",'
            '"reason_codes":["证据中出现的全部非空代码"],'
            '"rationale":"20到180字"}。'
            "evidence 按严重度从高到低排列，先写发现的问题，再写正向证据；"
            "score 不得高于负向证据严重度对应的封顶。"
        )
    else:
        head = (
            '每个 dimension_result 格式：{"score":1到5或null,'
            '"confidence":"high|medium|low","evidence":['
            '{"region":"top-left|center|full-slide等","observation":"只写可见事实",'
            '"polarity":"positive|negative|neutral","reason_code":"合法代码或null",'
            '"bbox":[x1,y1,x2,y2]或null}],'
            '"reason_codes":["证据中出现的全部非空代码"],'
            '"rationale":"20到180字"}。'
        )
    return (
        head +
        "负向证据必须使用本维度合法 reason_code；neutral 必须为 null。"
        + positive_rule +
        "reason_codes 必须与 evidence 非空代码集合完全一致。"
        "4 分至少一条正向可见证据；5 分至少两条正向可见证据。"
        + cross_slide_contract
        + (f"\n{bbox_contract}" if bbox_contract else "")
    )


def _ai_slide_contract(rubric: Rubric) -> str:
    if not rubric.anchor_gated_v32:
        return ""
    catalog = rubric.config.get("diagnostic_code_catalog") or {}
    ai_codes = ", ".join(catalog.get("ai_style_local") or [])
    shaped_codes = ", ".join(catalog.get("content_shaped") or [])
    return (
        "AI 模板化倾向只作诊断，不进入本页分数，也不是 AI 生成概率。"
        "顶层 ai_style_local 必须包含 content_visual_causality=0|1|2、"
        "swap_test=layout_still_works|partly_depends_on_content|"
        "strongly_depends_on_content、ai_style_codes 数组、content_shaped_codes 数组、"
        "content_shaped_visual_move。最后一项必须具体描述内容如何塑造视觉；"
        "若未观察到，也要明确写出未观察到内容特异视觉动作。"
        f"ai_style_codes 合法值：{ai_codes}。"
        f"content_shaped_codes 合法值：{shaped_codes}。"
        "单个卡片、渐变、无衬线字体、深色背景或插画不能单独触发高倾向。"
    )


def _ai_deck_contract(rubric: Rubric) -> str:
    if not rubric.anchor_gated_v32:
        return ""
    return (
        "AI 模板化倾向只作诊断，不进入 overall_score，也不是 AI 生成概率。"
        "顶层 ai_template_gate 必须包含 template_standardization、"
        "decorative_defaultness、content_specificity、narrative_rhythm_variation，"
        "四项都只能是整数 0|1|2。判断必须同时考虑跨页标准化和内容—视觉因果；"
        "高规整但内容特异、或低规整但设计较差，都不能自动判为高倾向。"
    )


def _holistic_adjudication_contract(rubric: Rubric) -> str:
    cfg = (((rubric.config.get("aggregation") or {}).get("per_slide") or {})
           .get("holistic_adjudication") or {})
    if not bool(cfg.get("enabled", False)):
        return ""
    return (
        "完成 primary_role 和全部维度的分数、证据后，再做一次页面整体裁决。"
        "这不是再算一遍加权平均：要判断某个重大缺陷是否因覆盖全页、破坏该角色的"
        "核心任务或不可由其他优点补偿，而被平均分掩盖。不能发明维度证据之外的新事实，"
        "必须用 evidence_refs 引用前面 dimension_results 中的证据（索引从 0 开始）。"
        "severity=none 表示没有实质问题；minor 表示局部且可补偿；"
        "major 表示全页视觉完整性明显受损或角色核心任务明显降级；"
        "critical 仅用于角色核心任务已经失败且不可补偿。"
        "impact_scope 只能是 localized|page_wide；core_task_impact 只能是 "
        "none|degraded|failed；compensability 只能是 "
        "compensable|partly_compensable|non_compensable。"
        "holistic_score 是结合页面图、角色及全部维度证据后的 1–5 综合观感分，"
        "可为小数；不要因为单个低分维度就机械判 major/critical。"
        '顶层 holistic_adjudication 格式：{"holistic_score":1到5,'
        '"severity":"none|minor|major|critical",'
        '"impact_scope":"localized|page_wide",'
        '"core_task_impact":"none|degraded|failed",'
        '"compensability":"compensable|partly_compensable|non_compensable",'
        '"dominant_dimension":"维度id或null",'
        '"evidence_refs":[{"dimension":"维度id","evidence_index":0}],'
        '"rationale":"20到180字"}。'
    )


def _slide_max_tokens(rubric: Rubric) -> int:
    if rubric.deduction_scoring:
        per_item = 150 * max(0, int(rubric.deduction_scoring.get("max_evidence", 6)) - 3)
        return 800 + (650 + per_item) * len(rubric.per_slide())
    if SLIM_SLIDE_JUDGE:
        return 1200
    holistic_extra = 500 if _holistic_adjudication_contract(rubric) else 0
    return 800 + 650 * len(rubric.per_slide()) + holistic_extra


def _slide_prompt(rubric: Rubric, index: int, count: int,
                  context: dict | None, l1_flags: list[dict] | None) -> str:
    flags = [flag for flag in (l1_flags or []) if flag.get("slide") == index]
    flag_text = (
        "本页 L1 已拥有的缺陷实例 flags（bbox 为 0-1000 坐标；"
        "仅 bbox 内同一缺陷不可重复扣分，bbox 外仍须正常判断；"
        "localized=false 时不得据此豁免整页）：" + str(flags)
        if flags else "本页没有注入 L1 缺陷 flag。")
    head = (
        f"待评页面是第 {index + 1} 页，共 {count} 页；slide_index 必须输出 {index}。\n"
        f"{_context_block(context, for_slide=True)}\n"
        f"{_whitespace_evidence_block(rubric, context, index)}\n"
        f"{_alignment_evidence_block(rubric, context, index)}\n"
        f"{flag_text}\n\n"
        f"{_roles_block(rubric)}\n\n"
    )
    tail = (f"所有 {len(rubric.per_slide())} 个维度都必须出现；"
            f"角色权重为 0 的维度 score 可为 null，"
            f"其余维度{_score_format_rule(rubric)}。")

    if rubric.deduction_scoring:
        tail = (f"所有 {len(rubric.per_slide())} 个维度都必须出现，"
                "每个维度按上面的格式给出证据，不要输出 score。")
        dims = "\n\n".join(
            _dimension_block(dim, deduction=True) for dim in rubric.per_slide())
        return (
            f"{head}{_deduction_block(rubric)}\n\n"
            f"{_style_block(rubric)}\n\n{dims}\n\n"
            f"{_evidence_contract(rubric)}\n"
            '只输出一个 JSON 对象：{"slide_index":0,"primary_role":"角色",'
            '"role_confidence":"high|medium|low","key_slide":false,'
            '"style_tags":["neutral"],"style_intent_summary":"一句可见意图总结",'
            '"dimension_results":{"维度id":{...}}}。'
            + tail
        )

    if SLIM_SLIDE_JUDGE:
        dims = "\n\n".join(
            _dimension_block(dim, slim=True) for dim in rubric.per_slide())
        calibration = _scale_calibration_block(
            rubric, with_evidence_ceilings=False)
        return (
            f"{head}{calibration}\n\n{dims}\n\n"
            "逐页只根据档位给分，不要输出证据、rationale、reason_codes、"
            "confidence、style_tags、style_intent_summary、formal_axes_observed "
            "或 ai_style_local。\n"
            '只输出一个 JSON 对象：{"slide_index":0,"primary_role":"角色",'
            '"key_slide":false,'
            '"dimension_results":{"维度id":{"score":1到5或null}}}。'
            + tail
        )

    dims = "\n\n".join(_dimension_block(dim) for dim in rubric.per_slide())
    ai_example = (
        ',"ai_style_local":{"content_visual_causality":1,'
        '"swap_test":"partly_depends_on_content","ai_style_codes":[],'
        '"content_shaped_codes":[],"content_shaped_visual_move":"具体观察"}'
        if rubric.anchor_gated_v32 else "")
    holistic_example = (
        ',"holistic_adjudication":{"holistic_score":3.0,'
        '"severity":"minor","impact_scope":"localized",'
        '"core_task_impact":"none","compensability":"compensable",'
        '"dominant_dimension":"维度id",'
        '"evidence_refs":[{"dimension":"维度id","evidence_index":0}],'
        '"rationale":"综合裁决理由"}'
        if _holistic_adjudication_contract(rubric) else "")
    return (
        f"{head}{_scale_calibration_block(rubric)}\n\n"
        f"{_style_block(rubric)}\n\n{dims}\n\n"
        f"{_evidence_contract(rubric)}\n"
        f"{_holistic_adjudication_contract(rubric)}\n"
        f"{_ai_slide_contract(rubric)}\n"
        '只输出一个 JSON 对象：{"slide_index":0,"primary_role":"角色",'
        '"role_confidence":"high|medium|low","key_slide":false,'
        '"style_tags":["neutral"],"style_intent_summary":"一句可见意图总结",'
        '"dimension_results":{"维度id":{...}}'
        + holistic_example + ai_example + '}。'
        + tail
    )


def _defect_pass_cfg(rubric: Rubric) -> dict:
    cfg = rubric.config.get("defect_pass") or {}
    return cfg if cfg.get("enabled") and rubric.defect_scoring else {}


def _defect_pass_dimensions(rubric: Rubric) -> list[Dimension]:
    wanted = _defect_pass_cfg(rubric).get("dimensions") or []
    return [dim for dim in rubric.per_slide() if dim.id in wanted]


def _defect_pass_prompt(rubric: Rubric, index: int, count: int,
                        context: dict | None,
                        l1_flags: list[dict] | None) -> str:
    levels = rubric.defect_scoring["levels"]
    flags = [flag for flag in (l1_flags or []) if flag.get("slide") == index]
    flag_text = (
        "L1 已定位并扣分的缺陷（bbox 内的同一对象不要再列）：" + str(flags)
        if flags else "L1 没有在本页定位缺陷。")
    positive = tuple((rubric.config.get("reason_code_rules") or {})
                     .get("positive_prefixes") or ())
    dims = []
    for dim in _defect_pass_dimensions(rubric):
        codes = [code for code in dim.reason_codes if not code.startswith(positive)]
        dims.append(
            f"维度 {dim.id}（{dim.name}）\n"
            + "\n".join(f"- {item}" for item in dim.defect_checklist)
            + f"\n合法 reason_code: {', '.join(codes)}")
    severity = "\n".join(
        f"- {name}：{level['meaning']}" for name, level in levels.items())
    return (
        f"待检页面是第 {index + 1} 页，共 {count} 页；slide_index 必须输出 {index}。\n"
        f"{_whitespace_evidence_block(rubric, context, index)}\n"
        f"{_alignment_evidence_block(rubric, context, index)}\n"
        f"{flag_text}\n\n"
        "你在做上线前的视觉质检。对下面每个维度，都必须指出这一页在该维度上最明显的一处不足，"
        "再判断它的严重度。任何页面都有不足；只有确实挑不出任何可见问题时才写 none。"
        "未填充的占位符、提示用户自行添加内容的文字、明显没写完的内容一律 severe。\n\n"
        f"严重度：\n- none：挑不出可见问题\n{severity}\n\n"
        + "\n\n".join(dims) + "\n\n"
        "bbox 为 [x1,y1,x2,y2]，0-1000 整数，原点在左上角，先横坐标后纵坐标；"
        "无法定位时写 null。\n"
        '只输出一个 JSON 对象：{"slide_index":0,"issues":[{"dimension":"维度id",'
        '"reason_code":"合法代码或null","severity":"none|'
        + "|".join(levels) + '","observation":"只写可见事实",'
        '"bbox":[x1,y1,x2,y2]或null}]}，每个维度恰好一条。'
    )


def _parse_defect_pass(raw: str, rubric: Rubric, index: int
                       ) -> tuple[list[dict] | None, list[str]]:
    data = extract_json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        return None, [f"第 {index + 1} 页缺陷质检无法解析 JSON 或缺少 issues 数组"]
    levels = rubric.defect_scoring["levels"]
    dims = {dim.id: dim for dim in _defect_pass_dimensions(rubric)}
    defects: list[dict] = []
    seen: set[str] = set()
    for item in data["issues"]:
        if not isinstance(item, dict):
            continue
        dim = dims.get(str(item.get("dimension") or ""))
        severity = str(item.get("severity") or "").lower()
        observation = str(item.get("observation") or "").strip()
        if dim is None or dim.id in seen or severity not in levels or not observation:
            continue
        seen.add(dim.id)
        code = item.get("reason_code")
        code = str(code) if code in dim.reason_codes else None
        defects.append({
            "dimension": dim.id, "reason_code": code, "severity": severity,
            "observation": observation,
            "bbox": _evidence_bbox(item.get("bbox"), rubric),
        })
    return defects, []


def _apply_defect_pass(rubric: Rubric, slide: V3SlideResult,
                       defects: list[dict]) -> None:
    """Cap each dimension by the judge's own defects plus the defect pass's."""
    slide.defect_pass = defects
    for dim_id, result in slide.dimension_results.items():
        if result.score is None:
            continue
        severities = [item["severity"] for item in result.evidence
                      if item.get("polarity") == "negative" and item.get("severity")]
        severities += [item["severity"] for item in defects
                       if item["dimension"] == dim_id]
        ceiling = rubric.defect_ceiling(severities)
        if ceiling is not None and result.score > ceiling:
            result.extra["score_before_defect_pass"] = result.score
            slide.normalizations.append(
                f"dimension {dim_id} capped from {result.score:g} to {ceiling:g}: "
                f"defect pass {sorted(severities)}")
            result.score = ceiling


def _deck_prompt(
        rubric: Rubric, count: int, context: dict | None,
        observed: list[int], contact_sheet_pages: list[list[int]] | None = None,
        key_pages: list[int] | None = None) -> str:
    deduction = bool(rubric.deduction_scoring)
    dims = "\n\n".join(_dimension_block(dim, deduction=deduction)
                       for dim in rubric.whole_deck())
    contact_sheet_pages = contact_sheet_pages or []
    key_pages = key_pages or []
    if contact_sheet_pages:
        ranges = "；".join(
            f"缩略图{number + 1}=页码 {[index + 1 for index in pages]}"
            for number, pages in enumerate(contact_sheet_pages)
        )
        note = (
            f"前 {len(contact_sheet_pages)} 张图是按原顺序排列的整套缩略图，"
            f"缩略图标签 P1/P2… 是 1-based 展示页码；{ranges}。"
            f"随后是高清关键页（1-based）：{[index + 1 for index in key_pages]}。"
            "证据中的 slide_indices 必须使用 0-based 原始页码。"
        )
    else:
        note = (
            "" if len(observed) == count
            else f"本次均匀抽样页码（0-based）：{observed}。"
        )
    ai_example = (
        ',"ai_template_gate":{"template_standardization":1,'
        '"decorative_defaultness":1,"content_specificity":1,'
        '"narrative_rhythm_variation":1}'
        if rubric.anchor_gated_v32 else "")
    return (
        f"以下图片来自一份共 {count} 页的演示文稿。{note}\n"
        f"{_context_block(context)}\n"
        f"{_whitespace_evidence_block(rubric, context)}\n\n"
        f"{_alignment_evidence_block(rubric, context)}\n\n"
        + (f"{_deduction_block(rubric, for_deck=True)}\n\n" if deduction
           else f"{_scale_calibration_block(rubric)}\n\n") +
        f"{_style_block(rubric)}\n\n{dims}\n\n"
        f"{_evidence_contract(rubric, for_deck=True)}\n"
        f"{_ai_deck_contract(rubric)}\n"
        '只输出一个 JSON 对象：{"deck_style_tags":["neutral"],'
        '"style_intent_summary":"整套视觉意图总结",'
        '"dimension_results":{"维度id":{...}}' + ai_example + '}。'
        + (_deduction_deck_tail(rubric) if deduction else (
            "visual_voice 还需 voice_evidence_categories 数组，合法值只能是："
            "identity, section_variation, media_language, recurring_motif, "
            "tone_continuity。"
            "context_mode 非 explicit 时 audience_goal_fit 必须为 null。"))
    )


def _deduction_deck_tail(rubric: Rubric) -> str:
    context_dims = _dim_role(rubric, "context_dependent_deck_dimensions")
    return (f"所有 {len(rubric.whole_deck())} 个维度都必须出现，不要输出 score；"
            + ("context_mode 非 explicit 时 " + "、".join(context_dims)
               + " 直接写 null。" if context_dims else ""))


def _confidence(value) -> str:
    value = str(value or "").lower()
    return value if value in CONFIDENCE else "low"


def _normalize_style_tags(value, allowed: set[str], label: str
                          ) -> tuple[list[str], list[str]]:
    supplied = (
        [str(tag) for tag in value]
        if isinstance(value, list) else []
    )
    tags = list(dict.fromkeys(
        tag for tag in supplied if tag in allowed
    ))[:3]
    if not tags:
        fallback = "neutral" if "neutral" in allowed else sorted(allowed)[0]
        tags = [fallback]
    notes = []
    if tags != supplied:
        notes.append(
            f"{label} style_tags normalized: invalid, duplicate, or excess "
            "tags were filtered; empty results fall back to neutral.")
    return tags, notes


def _as_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no", ""}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _evidence_bbox(value, rubric: Rubric) -> list[int] | None:
    from core.whitespace.schema import normalize_box

    spec = rubric.config.get("evidence_bbox") or {}
    return normalize_box(value, int(spec.get("min_size") or 20))


_BBOX_OFF_CONTENT_MAX = 0.5
_BBOX_ON_CONTENT_MIN = 0.8


def _content_anchored_codes(rubric: Rubric) -> set[str]:
    """Return reason codes that require evidence on visible slide objects."""
    spec = rubric.config.get("evidence_bbox") or {}
    return {str(code) for code in (spec.get("content_anchored_codes") or ())}


def _slide_content_boxes(state: dict, index: int) -> list[tuple[float, ...]]:
    from core.whitespace.postprocess import _content_box

    size = (state.get("deck") or {}).get("slide_size_in") or []
    if len(size) != 2:
        return []
    slide_w, slide_h = (float(value) for value in size)
    if slide_w <= 0 or slide_h <= 0:
        return []
    slide = next((item for item in state.get("slides") or []
                  if int(item.get("slide_index", -1)) == index), None)
    if slide is None:
        return []
    boxes = []
    for shape in slide.get("shapes") or []:
        box = _content_box(shape)
        if box is None:
            continue
        x, y, width, height = box
        if width <= 0 or height <= 0:
            continue
        if width * height >= 0.9 * slide_w * slide_h:
            continue
        boxes.append((
            x / slide_w * 1000.0, y / slide_h * 1000.0,
            (x + width) / slide_w * 1000.0, (y + height) / slide_h * 1000.0,
        ))
    return boxes


def _box_on_content(box, content: list[tuple[float, ...]]) -> float:
    area = (box[2] - box[0]) * (box[3] - box[1])
    if area <= 0:
        return 0.0
    best = 0.0
    for other in content:
        width = min(box[2], other[2]) - max(box[0], other[0])
        height = min(box[3], other[3]) - max(box[1], other[1])
        if width > 0 and height > 0:
            best = max(best, width * height / area)
    return best


_BBOX_EDGE_TOLERANCE = 15
_BBOX_EDGE_FIT_MIN = 3
_BBOX_EDGE_MISS_MAX = 1


def _edge_fit(box, content: list[tuple[float, ...]]) -> int:
    return sum(
        any(abs(float(box[side]) - other[side]) <= _BBOX_EDGE_TOLERANCE
            for other in content)
        for side in range(4))


def _reads_transposed(box, flipped, content: list[tuple[float, ...]]) -> bool:
    if (_box_on_content(box, content) < _BBOX_OFF_CONTENT_MAX
            and _box_on_content(flipped, content) >= _BBOX_ON_CONTENT_MIN):
        return True
    return (_edge_fit(flipped, content) >= _BBOX_EDGE_FIT_MIN
            and _edge_fit(box, content) <= _BBOX_EDGE_MISS_MAX)


def _repair_evidence_bboxes(state: dict, slide: V3SlideResult,
                            rubric: Rubric) -> None:
    """Check predicted boxes against measured content before correcting axis order."""
    codes = _content_anchored_codes(rubric)
    if not codes:
        return
    content = _slide_content_boxes(state, slide.slide_index)
    if not content:
        return
    for result in slide.dimension_results.values():
        for observation in result.evidence:
            box = observation.get("bbox")
            code = observation.get("reason_code")
            if str(code) not in codes:
                continue
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            flipped = [box[1], box[0], box[3], box[2]]
            if flipped == list(box):
                continue
            if not _reads_transposed(box, flipped, content):
                continue
            observation["bbox"] = flipped
            observation["bbox_normalization"] = "axis_order_transposed"
            slide.normalizations.append(
                f"slide {slide.slide_index + 1} {code} bbox 轴序写反，"
                f"按 [y1,x1,y2,x2] 从 {list(box)} 修正为 {flipped}")


def _quantize_score(score: float, rubric: Rubric, dim: Dimension,
                    normalizations: list[str]) -> float:
    """Round a score to the configured scale."""
    step = rubric.step
    clamped = min(float(rubric.hi), max(float(rubric.lo), score))
    steps = round((clamped - rubric.lo) / step)
    quantized = rubric.lo + steps * step
    if abs(quantized - score) > 1e-9:
        normalizations.append(
            f"dimension {dim.id} score quantized from {score:g} "
            f"to {quantized:g} (step {step:g})")
    return quantized


def _dimension_is_null(item, required, deduction_cfg, unjudgeable, evidence) -> bool:
    if deduction_cfg:
        return not required or (unjudgeable is not None and not evidence)
    return item.get("score") is None


def _null_dimension_result(dim, required, confidence, rationale, unjudgeable, problems):
    if required:
        problems.append(f"维度 {dim.id} 在当前角色/上下文中不可为 null")
    if not unjudgeable:
        unjudgeable = "rubric_profile_weight_zero"
    return V3DimensionResult(
        dim.id, None, confidence, [], [], rationale, unjudgeable), problems


def _parse_initial_score_l3(item, dim, rubric, deduction_cfg, problems, normalizations):
    if deduction_cfg:
        return None, None, True
    try:
        score = float(item.get("score"))
        model_suggested_score = score
    except (TypeError, ValueError):
        return None, None, False
    if not rubric.lo <= score <= rubric.hi:
        problems.append(f"维度 {dim.id} score={score} 超出 [{rubric.lo},{rubric.hi}]")
    score = _quantize_score(score, rubric, dim, normalizations)
    return score, model_suggested_score, True


def _normalize_rationale_l3(rationale, dim, rubric, problems, normalizations):
    max_chars = int(((rubric.config.get("output_contract") or {})
                    .get("rationale_chars") or {}).get("max", 180))
    if not rationale:
        problems.append(f"维度 {dim.id} rationale 不能为空")
    elif len(rationale) < rubric.rationale_min_chars:
        # Rationale length is a presentation constraint, not evidence that the
        # dimension score is unusable. Models routinely miss the floor by one
        # or two Chinese characters even after a retry; rejecting that slide
        # makes the entire deck unavailable while preserving no extra truth.
        normalizations.append(
            f"dimension {dim.id} accepted short rationale "
            f"({len(rationale)}<{rubric.rationale_min_chars})")
    elif len(rationale) > max_chars:
        original_length = len(rationale)
        rationale = rationale[:max_chars].rstrip()
        normalizations.append(
            f"dimension {dim.id} rationale truncated "
            f"from {original_length} to {len(rationale)} chars")
    return rationale


def _trim_evidence_l3(evidence, dim, deduction_cfg, problems, normalizations):
    max_items = int(deduction_cfg.get("max_evidence", 6)) if deduction_cfg else 3
    if not isinstance(evidence, list) or not evidence:
        problems.append(f"维度 {dim.id} evidence 必须有 1–{max_items} 条")
        return []
    if len(evidence) > max_items:
        normalizations.append(
            f"dimension {dim.id} evidence truncated from {len(evidence)} to {max_items}")
        return evidence[:max_items]
    return evidence


def _positive_code_prefixes_l3(dim, rubric):
    if dim.id == "formal_aesthetics":
        return (("aest_base_", "aest_qual_")
                if rubric.anchor_gated_v32 else ("aest_pos_",))
    if dim.id == "visual_voice":
        return ("voice_pos_",)
    return ()


def _parse_slide_indices_l3(raw_slide_indices, slide_count):
    slide_indices = []
    if not isinstance(raw_slide_indices, list):
        return slide_indices
    for raw_index in raw_slide_indices:
        if (isinstance(raw_index, bool)
                or not isinstance(raw_index, (int, float))
                or int(raw_index) != raw_index):
            continue
        index = int(raw_index)
        if index < 0 or (slide_count is not None and index >= slide_count):
            continue
        if index not in slide_indices:
            slide_indices.append(index)
    return slide_indices


def _validate_evidence_fields_l3(
    dim, number, region, observation, polarity, code, valid_codes, problems, rubric,
):
    if not region or not observation or polarity not in {"positive", "negative", "neutral"}:
        problems.append(f"维度 {dim.id} evidence[{number}] 字段不完整")
    if code is not None and code not in valid_codes:
        problems.append(f"维度 {dim.id} 使用非法 reason_code {code}")
    if polarity == "negative" and code is None:
        problems.append(f"维度 {dim.id} 负向证据缺少 reason_code")
    if polarity == "neutral" and code is not None:
        problems.append(f"维度 {dim.id} neutral 证据 reason_code 必须为 null")
    if polarity != "positive":
        return 0
    positive_prefixes = _positive_code_prefixes_l3(dim, rubric)
    if positive_prefixes and (code is None or not code.startswith(positive_prefixes)):
        problems.append(f"维度 {dim.id} 正向审美证据缺少正向 reason_code")
    return 1


def _populate_scoring_levels_l3(
    entry, obs, polarity, deduction_cfg, defect_cfg, dim, number,
    normalizations, severities,
):
    if deduction_cfg and polarity in {"negative", "positive"}:
        section = "negative" if polarity == "negative" else "positive"
        fields = (("severity", "scope") if polarity == "negative"
                  else ("strength",))
        for field_name in fields:
            allowed = deduction_cfg[section][field_name]
            value = str(obs.get(field_name) or "").lower()
            if value not in allowed:
                fallback = str(deduction_cfg[section][f"default_{field_name}"])
                normalizations.append(
                    f"dimension {dim.id} evidence[{number}] {field_name} "
                    f"{value or 'missing'} -> {fallback}")
                value = fallback
            entry[field_name] = value
    if defect_cfg and polarity == "negative":
        severity = str(obs.get("severity") or "").lower()
        if severity not in defect_cfg["levels"]:
            fallback = str(defect_cfg["default_severity"])
            normalizations.append(
                f"dimension {dim.id} evidence[{number}] severity "
                f"{severity or 'missing'} -> {fallback}")
            severity = fallback
        entry["severity"] = severity
        severities.append(severity)


def _clean_one_evidence_l3(
    obs, number, dim, rubric, slide_count, valid_codes, bbox_required,
    cross_slide_required, min_cross_slides, deduction_cfg, defect_cfg,
    problems, normalizations, seen_codes, severities,
):
    if not isinstance(obs, dict):
        problems.append(f"维度 {dim.id} evidence[{number}] 不是对象")
        return None, 0
    region = str(obs.get("region") or "").strip()
    observation = str(obs.get("observation") or "").strip()
    polarity = str(obs.get("polarity") or "").lower()
    code = obs.get("reason_code")
    code = None if code in (None, "") else str(code)
    positive_delta = _validate_evidence_fields_l3(
        dim, number, region, observation, polarity, code, valid_codes, problems, rubric)
    if code:
        seen_codes.add(code)
    slide_indices = _parse_slide_indices_l3(obs.get("slide_indices"), slide_count)
    if code in cross_slide_required and len(slide_indices) < min_cross_slides:
        problems.append(
            f"维度 {dim.id} 的 {code} 证据必须给出至少 "
            f"{min_cross_slides} 个合法 slide_indices")
    bbox = _evidence_bbox(obs.get("bbox"), rubric)
    if code in bbox_required and bbox is None:
        # The observation, polarity and reason code still constitute valid
        # scoring evidence. A missing locator should suppress only the
        # overlay, not every L3 score in the deck. Keep it auditable in the
        # normalization notes and on the evidence item.
        normalizations.append(
            f"dimension {dim.id} {code} evidence[{number}] "
            f"retained without valid bbox ({bbox_required[code]})")
    entry = {
        "region": region, "observation": observation,
        "polarity": polarity, "reason_code": code,
    }
    _populate_scoring_levels_l3(
        entry, obs, polarity, deduction_cfg, defect_cfg, dim, number,
        normalizations, severities)
    if slide_indices:
        entry["slide_indices"] = slide_indices
    if bbox is not None:
        entry["bbox"] = bbox
    elif code in bbox_required:
        entry["bbox_unavailable_reason"] = "model_missing_or_invalid"
    return entry, positive_delta


def _clean_evidence_items_l3(
    evidence, dim, rubric, slide_count, problems, normalizations,
):
    valid_codes = set(dim.reason_codes)
    bbox_required = {code: what for code, what in _bbox_annotations(rubric).items()
                     if code in valid_codes}
    cross_slide_cfg = rubric.config.get("deck_cross_slide_evidence") or {}
    cross_slide_required = set(
        cross_slide_cfg.get("slide_indices_required_for") or [])
    min_cross_slides = int(cross_slide_cfg.get("min_slide_indices") or 2)
    seen_codes: set[str] = set()
    positive = 0
    severities: list[str] = []
    cleaned: list[dict] = []
    deduction_cfg = rubric.deduction_scoring
    defect_cfg = rubric.defect_scoring
    for number, obs in enumerate(evidence):
        entry, delta = _clean_one_evidence_l3(
            obs, number, dim, rubric, slide_count, valid_codes, bbox_required,
            cross_slide_required, min_cross_slides, deduction_cfg, defect_cfg,
            problems, normalizations, seen_codes, severities)
        if entry is None:
            continue
        positive += delta
        cleaned.append(entry)
    return cleaned, seen_codes, positive, severities


def _apply_score_ceilings_l3(
    score, cleaned, positive, severities, reason_codes,
    dim, rubric, extra, normalizations, deduction_cfg,
):
    if deduction_cfg:
        score, extra["deduction"] = compute_dimension_score(
            deduction_cfg, cleaned, lo=rubric.lo, hi=rubric.hi)
    else:
        evidence_ceiling = rubric.positive_evidence_ceiling(positive)
        if score > evidence_ceiling:
            original = score
            score = evidence_ceiling
            normalizations.append(
                f"dimension {dim.id} capped from {original:g} to {score:g}: "
                f"only {positive} positive evidence item(s)")
    defect_ceiling = rubric.defect_ceiling(severities)
    if defect_ceiling is not None and score > defect_ceiling:
        original = score
        score = defect_ceiling
        normalizations.append(
            f"dimension {dim.id} capped from {original:g} to {score:g}: "
            f"defects {sorted(severities)}")
    code_ceilings = rubric.config.get("reason_code_score_ceilings") or {}
    active_ceilings = [
        float(code_ceilings[code]) for code in reason_codes
        if code in code_ceilings
    ]
    if active_ceilings and score > min(active_ceilings):
        original = score
        score = min(active_ceilings)
        matched = sorted(code for code in reason_codes if code in code_ceilings)
        normalizations.append(
            f"dimension {dim.id} capped from {original:g} to {score:g}: "
            f"reason code ceiling {matched}")
    return score


def _apply_formal_axes_l3(item, score, rubric, extra, problems, normalizations):
    axes = [str(value) for value in (item.get("formal_axes_observed") or [])]
    allowed = set(((rubric.config.get("aesthetic_judging") or {})
                  .get("formal_axes") or {}).keys())
    if not axes or any(axis not in allowed for axis in axes):
        problems.append("formal_aesthetics 缺少合法 formal_axes_observed")
    if score >= 5 and len(set(axes)) < 2:
        original = score
        score = 4.0
        normalizations.append(
            f"dimension formal_aesthetics capped from {original:g} to 4: "
            "fewer than two formal axes")
    extra["formal_axes_observed"] = axes
    return score


def _apply_voice_categories_l3(item, score, extra, problems, normalizations):
    cats = [str(value) for value in
            (item.get("voice_evidence_categories") or [])]
    allowed = {"identity", "section_variation", "media_language",
               "recurring_motif", "tone_continuity"}
    if not cats or any(cat not in allowed for cat in cats):
        problems.append("visual_voice 缺少合法 voice_evidence_categories")
    if score >= 5 and len(set(cats)) < 2:
        original = score
        score = 4.0
        normalizations.append(
            f"dimension visual_voice capped from {original:g} to 4: "
            "fewer than two evidence categories")
    extra["voice_evidence_categories"] = cats
    return score


def _apply_aesthetic_axis_rules_l3(
    item, dim, rubric, score, model_suggested_score, extra, problems, normalizations,
):
    if dim.id == "formal_aesthetics":
        score = _apply_formal_axes_l3(
            item, score, rubric, extra, problems, normalizations)
    elif dim.id == "visual_voice":
        score = _apply_voice_categories_l3(
            item, score, extra, problems, normalizations)
    if rubric.anchor_gated_v32 and dim.id in {"formal_aesthetics", "visual_voice"}:
        extra.update({
            "model_suggested_score": model_suggested_score,
            "resolved_score": score,
            "cap_reasons": [],
            "anchor_mode": "anchorless_uncalibrated_preview",
        })
    return score


def _finalize_dimension_l3(
    item, dim, rubric, *, score, model_suggested_score, rationale, reason_codes,
    evidence, confidence, unjudgeable, deduction_cfg, slide_count,
    problems, normalizations,
):
    rationale = _normalize_rationale_l3(
        rationale, dim, rubric, problems, normalizations)
    evidence = _trim_evidence_l3(
        evidence, dim, deduction_cfg, problems, normalizations)
    cleaned, seen_codes, positive, severities = _clean_evidence_items_l3(
        evidence, dim, rubric, slide_count, problems, normalizations)
    if set(reason_codes) != seen_codes:
        normalizations.append(
            f"dimension {dim.id} reason_codes synchronized to evidence: "
            f"{sorted(reason_codes)} -> {sorted(seen_codes)}")
        reason_codes = sorted(seen_codes)
    extra = {}
    score = _apply_score_ceilings_l3(
        score, cleaned, positive, severities, reason_codes,
        dim, rubric, extra, normalizations, deduction_cfg)
    score = _apply_aesthetic_axis_rules_l3(
        item, dim, rubric, score, model_suggested_score,
        extra, problems, normalizations)
    if model_suggested_score is not None and abs(score - model_suggested_score) > 1e-9:
        extra.setdefault("model_suggested_score", model_suggested_score)
    if normalizations:
        extra["normalizations"] = normalizations
    return V3DimensionResult(
        dim.id, score, confidence, cleaned, reason_codes,
        rationale, unjudgeable, extra), problems


def _parse_dimension(item, dim: Dimension, rubric: Rubric, *,
                     required: bool,
                     audit: bool = True,
                     slide_count: int | None = None
                     ) -> tuple[V3DimensionResult, list[str]]:
    problems: list[str] = []
    normalizations: list[str] = []
    if item is None and rubric.deduction_scoring and not required:
        item = {}
    if not isinstance(item, dict):
        return V3DimensionResult(dim.id, None), [f"缺少维度 {dim.id}"]

    rationale = str(item.get("rationale") or "").strip()
    reason_codes = [str(code) for code in (item.get("reason_codes") or [])]
    evidence = item.get("evidence") or []
    confidence = _confidence(item.get("confidence"))
    unjudgeable = str(item.get("unjudgeable_reason") or "").strip() or None
    deduction_cfg = rubric.deduction_scoring

    if _dimension_is_null(item, required, deduction_cfg, unjudgeable, evidence):
        return _null_dimension_result(
            dim, required, confidence, rationale, unjudgeable, problems)

    score, model_suggested_score, ok = _parse_initial_score_l3(
        item, dim, rubric, deduction_cfg, problems, normalizations)
    if not ok:
        return V3DimensionResult(dim.id, None), [f"维度 {dim.id} score 非数值"]
    if not audit and not deduction_cfg:
        return V3DimensionResult(dim.id, score, "medium", [], [], "",
                                 unjudgeable), problems
    return _finalize_dimension_l3(
        item, dim, rubric, score=score,
        model_suggested_score=model_suggested_score,
        rationale=rationale, reason_codes=reason_codes, evidence=evidence,
        confidence=confidence, unjudgeable=unjudgeable,
        deduction_cfg=deduction_cfg, slide_count=slide_count,
        problems=problems, normalizations=normalizations)


def _parse_holistic_score_and_fields(value, rubric, cfg, problems):
    raw_score = value.get("holistic_score")
    if (isinstance(raw_score, bool)
            or not isinstance(raw_score, (int, float))
            or not rubric.lo <= float(raw_score) <= rubric.hi):
        problems.append(
            f"holistic_adjudication.holistic_score 必须在 "
            f"[{rubric.lo},{rubric.hi}]")
        score = float(rubric.lo)
    else:
        score = float(raw_score)
    allowed_values = {
        field_name: {str(item) for item in values}
        for field_name, values in (cfg.get("fields") or {}).items()
    }
    parsed = {"holistic_score": score}
    for field_name in (
            "severity", "impact_scope", "core_task_impact", "compensability"):
        allowed = allowed_values.get(field_name) or set()
        field_value = str(value.get(field_name) or "")
        if field_value not in allowed:
            problems.append(
                f"holistic_adjudication.{field_name} 非法: {field_value!r}")
            field_value = sorted(allowed)[0] if allowed else ""
        parsed[field_name] = field_value
    return parsed


def _clean_holistic_evidence_refs(refs, results, problems, parsed, rubric):
    cleaned_refs = []
    if not isinstance(refs, list):
        problems.append("holistic_adjudication.evidence_refs 必须是数组")
        refs = []
    for number, ref in enumerate(refs):
        if not isinstance(ref, dict):
            problems.append(
                f"holistic_adjudication.evidence_refs[{number}] 格式非法")
            continue
        dim_id = str(ref.get("dimension") or "")
        evidence_index = ref.get("evidence_index")
        result = results.get(dim_id)
        if (result is None or isinstance(evidence_index, bool)
                or not isinstance(evidence_index, int)
                or not 0 <= evidence_index < len(result.evidence)):
            problems.append(
                f"holistic_adjudication.evidence_refs[{number}] 未引用合法证据")
            continue
        cleaned = {"dimension": dim_id, "evidence_index": evidence_index}
        if cleaned not in cleaned_refs:
            cleaned_refs.append(cleaned)
    if not cleaned_refs and not (
            rubric.defect_scoring and parsed.get("severity") == "none"):
        problems.append("holistic_adjudication 至少需要一条合法 evidence_ref")
    return cleaned_refs


def _enforce_holistic_severity_rule(parsed, cfg):
    severity_rule = (cfg.get("severity_rules") or {}).get(parsed["severity"])
    if not (severity_rule and not _matches_holistic_rule(parsed, severity_rule)):
        return
    requested_severity = parsed["severity"]
    fallback = "minor"
    if requested_severity == "critical":
        major_rule = (cfg.get("severity_rules") or {}).get("major")
        if major_rule and _matches_holistic_rule(parsed, major_rule):
            fallback = "major"
    parsed["severity"] = fallback
    parsed.setdefault("normalizations", []).append(
        f"severity demoted from {requested_severity} to {fallback}: "
        "impact fields do not satisfy rubric rule")


def _parse_holistic_adjudication(
        value, rubric: Rubric, role: str,
        results: dict[str, V3DimensionResult], problems: list[str]
        ) -> dict | None:
    cfg = (((rubric.config.get("aggregation") or {}).get("per_slide") or {})
           .get("holistic_adjudication") or {})
    if not bool(cfg.get("enabled", False)) or SLIM_SLIDE_JUDGE:
        return None
    if not isinstance(value, dict):
        problems.append("缺少 holistic_adjudication")
        return None

    parsed = _parse_holistic_score_and_fields(value, rubric, cfg, problems)

    dominant = value.get("dominant_dimension")
    if dominant is not None:
        dominant = str(dominant)
        if dominant not in results:
            problems.append(
                "holistic_adjudication.dominant_dimension 不是单页维度")
            dominant = None
    parsed["dominant_dimension"] = dominant

    parsed["evidence_refs"] = _clean_holistic_evidence_refs(
        value.get("evidence_refs"), results, problems, parsed, rubric)

    rationale = str(value.get("rationale") or "").strip()
    if not rationale:
        problems.append("holistic_adjudication.rationale 不能为空")
    max_chars = int((((rubric.config.get("output_contract") or {})
                     .get("rationale_chars") or {}).get("max", 180)))
    parsed["rationale"] = rationale[:max_chars]
    parsed["role"] = role

    _enforce_holistic_severity_rule(parsed, cfg)
    return parsed



def _axis_0_2(value, label: str, problems: list[str]) -> int:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or value not in (0, 1, 2)):
        problems.append(f"{label} 必须是整数 0|1|2")
        return 0
    return int(value)


def _parse_ai_template_gate(value, rubric: Rubric,
                            problems: list[str]) -> dict | None:
    if not rubric.anchor_gated_v32:
        return None
    if not isinstance(value, dict):
        problems.append("缺少 ai_template_gate")
        return None
    axes = ((rubric.config.get("ai_template_judging") or {})
            .get("deck_axes") or {})
    return {
        axis: _axis_0_2(value.get(axis), f"ai_template_gate.{axis}", problems)
        for axis in axes
    }


def _parse_slide(raw: str, rubric: Rubric, index: int
                 ) -> tuple[V3SlideResult | None, list[str]]:
    data = extract_json(raw)
    if not isinstance(data, dict):
        return None, [f"第 {index + 1} 页无法解析 JSON"]
    if isinstance(data.get("slide"), dict):
        data = data["slide"]
    role = str(data.get("primary_role") or "")
    profiles = rubric.config.get("page_role_profiles") or {}
    problems: list[str] = []
    if role not in profiles:
        return None, [f"第 {index + 1} 页 primary_role 非法: {role!r}"]
    allowed_tags = set((((rubric.config.get("aesthetic_judging") or {})
                        .get("style_intent") or {}).get("allowed_tags") or []))
    if "style_tags" in data:
        tags, normalizations = _normalize_style_tags(
            data.get("style_tags"), allowed_tags, f"slide {index + 1}")
    else:
        fallback = "neutral" if "neutral" in allowed_tags else (
            sorted(allowed_tags)[0] if allowed_tags else "neutral")
        tags, normalizations = [fallback], []
    summary = str(data.get("style_intent_summary") or "").strip()
    body = data.get("dimension_results")
    if not isinstance(body, dict):
        return None, [f"第 {index + 1} 页缺少 dimension_results"]
    weights = profiles[role]["weights"]
    results: dict[str, V3DimensionResult] = {}
    for dim in rubric.per_slide():
        item = body.get(dim.id)
        if isinstance(item, (int, float)) or item is None:
            item = {"score": item}
        result, errs = _parse_dimension(
            item, dim, rubric,
            required=float(weights[dim.id]) > 0,
            audit=not SLIM_SLIDE_JUDGE)
        results[dim.id] = result
        problems.extend(errs)
    holistic = _parse_holistic_adjudication(
        data.get("holistic_adjudication"), rubric, role, results, problems)
    return V3SlideResult(
        slide_index=index, primary_role=role,
        role_confidence=_confidence(data.get("role_confidence")),
        key_slide=_as_bool(data.get("key_slide"), False),
        style_tags=tags, style_intent_summary=summary,
        dimension_results=results,
        normalizations=normalizations,
        holistic_adjudication=holistic,
        ai_style_local=None), problems


def _parse_deck(raw: str, rubric: Rubric, context_mode: str,
                slide_count: int | None = None
                ) -> tuple[V3DeckResult | None, list[str]]:
    data = extract_json(raw)
    if not isinstance(data, dict):
        return None, ["整套评分无法解析 JSON"]
    if isinstance(data.get("deck"), dict):
        data = data["deck"]
    allowed_tags = set((((rubric.config.get("aesthetic_judging") or {})
                        .get("style_intent") or {}).get("allowed_tags") or []))
    problems: list[str] = []
    tags, normalizations = _normalize_style_tags(
        data.get("deck_style_tags"), allowed_tags, "deck")
    summary = str(data.get("style_intent_summary") or "").strip()
    if not summary:
        problems.append("整套缺少 style_intent_summary")
    body = data.get("dimension_results")
    if not isinstance(body, dict):
        return None, ["整套缺少 dimension_results"]
    results: dict[str, V3DimensionResult] = {}
    context_dependent = set(_dim_role(rubric, "context_dependent_deck_dimensions"))
    for dim in rubric.whole_deck():
        required = dim.id not in context_dependent or context_mode == "explicit"
        result, errs = _parse_dimension(body.get(dim.id), dim, rubric,
                                        required=required,
                                        slide_count=slide_count)
        results[dim.id] = result
        problems.extend(errs)
    ai_template_gate = _parse_ai_template_gate(
        data.get("ai_template_gate"), rubric, problems)
    return V3DeckResult(
        tags, summary, results, normalizations=normalizations,
        ai_template_gate=ai_template_gate), problems


def _ask(provider: Provider, request: Request, parser, errors: list[str],
         rubric: Rubric | None = None):
    parsed, problems = parser(provider.complete(request))
    if not problems:
        return parsed
    model = str(getattr(provider, "model", "") or "").lower()
    guardrail = ""
    if any(name in model for name in ("claude", "sonnet", "opus", "haiku")):
        guardrail = (
            "\n为避免输出再次截断：每个维度最多保留 1 条最关键 evidence；"
            "observation、rationale、style_intent_summary 各不超过 60 个汉字；"
            "reason_codes 去重。不得省略任何必填字段或维度。")
    elif "gemini" in model:
        guardrail = (
            (f"\n注意三点：每个维度必须附 1–"
             f"{int(rubric.deduction_scoring.get('max_evidence', 6))} 条 evidence，"
             if rubric is not None and rubric.deduction_scoring else
             "\n注意三点：每个已给出 score 的维度必须附 1–3 条 evidence，")
            + "不得为空数组；polarity 为 negative 的 evidence 必须填 reason_code，"
            "且只能从该维度给定的 reason_codes 里选；整段回复只能是一个 JSON 对象，"
            "闭合括号之后不得再出现任何字符。")
    retry = Request(
        system=request.system,
        user=(request.user + "\n\n上一次输出不合规：" +
              "；".join(problems[:8]) + guardrail
              + "\n请修正并只输出完整 JSON。"),
        images=request.images, max_tokens=request.max_tokens,
        temperature=request.temperature, seed=request.seed,
        tags={**request.tags, "retry": 1},
    )
    retried, still = parser(provider.complete(retry))
    if still:
        errors.append("重试后仍不合规：" + "；".join(still[:8]))
        return None
    return retried


def _slide_pngs(state: dict) -> list[tuple[int, str]]:
    out = []
    for slide in state.get("slides", []):
        png = (slide.get("render") or {}).get("png")
        index = slide.get("slide_index")
        if isinstance(index, int) and png and os.path.isfile(png):
            out.append((index, png))
    return out


def _workers(count: int) -> int:
    raw = os.environ.get("PPT_EVAL_L3_SLIDE_WORKERS", "4")
    try:
        value = int(raw)
    except ValueError:
        value = 4
    return max(1, min(value, count))


def _max_deck_images() -> int:
    """Maximum images in the whole-deck VLM call after contact-sheet compaction.

    Sending too many full-size PNGs in one request can cause multimodal models
    to return empty content or stall. Every page appears in one of these slots
    through ordered contact sheets; any spare slots carry full-size
    cover/middle/closing pages.
    """
    raw = (os.environ.get(ENV_MAX_DECK_IMAGES) or "").strip()
    if not raw:
        return MAX_DECK_IMAGES
    try:
        return max(2, int(raw))
    except ValueError:
        return MAX_DECK_IMAGES


def _request_tags(tags: dict) -> dict:
    attempt = (os.environ.get(ENV_RETRY_ATTEMPT) or "").strip()
    if not attempt or attempt == "0":
        return tags
    return {**tags, "batch_retry_attempt": attempt}


def _run_once(state: dict, rubric: Rubric, provider: Provider,
              pngs: list[tuple[int, str]], *, seed: int,
              context: dict | None, l1_flags: list[dict] | None) -> V3Run:
    run = V3Run()
    mode = _context_mode(context)
    slide_jobs = [("slide", index, path) for index, path in pngs]
    deck_job = None
    if not SKIP_DECK_VLM and len(pngs) > 1:
        deck_job = ("deck", None, None)

    def execute(job):
        kind, index, path = job
        local_errors: list[str] = []
        try:
            if kind == "slide":
                image = read_png(path)
                if image is None:
                    return kind, None, [f"第 {index + 1} 页渲染图无法读取"]
                request = Request(
                    system=_system_prompt(rubric),
                    user=_slide_prompt(rubric, index, len(pngs), context, l1_flags),
                    images=[image], seed=seed,
                    max_tokens=_slide_max_tokens(rubric),
                    tags=_request_tags({
                        "layer": "l3", "scope": "slide", "slide": index,
                        "rubric": rubric.fingerprint(), "seed": seed,
                    }),
                )
                value = _ask(
                    provider, request,
                    lambda raw: _parse_slide(raw, rubric, index), local_errors,
                    rubric)
                if value is not None and _defect_pass_cfg(rubric):
                    critic = Request(
                        system=str(_defect_pass_cfg(rubric).get("system") or "").strip()
                        or _system_prompt(rubric),
                        user=_defect_pass_prompt(
                            rubric, index, len(pngs), context, l1_flags),
                        images=[image], seed=seed, max_tokens=3000,
                        tags=_request_tags({
                            "layer": "l3", "scope": "defect_pass",
                            "slide": index, "rubric": rubric.fingerprint(),
                            "seed": seed,
                        }),
                    )
                    defects = _ask(
                        provider, critic,
                        lambda raw: _parse_defect_pass(raw, rubric, index),
                        local_errors)
                    if defects is None:
                        value.normalizations.append("defect pass unavailable")
                    else:
                        _apply_defect_pass(rubric, value, defects)
                return kind, value, local_errors

            cap = _max_deck_images()
            images, contact_sheet_pages, key_pages = _deck_request_images(
                pngs, cap)
            if not images:
                return kind, None, ["整册缩略图和关键页均无法读取"]
            request = Request(
                system=_system_prompt(rubric),
                user=_deck_prompt(rubric, len(pngs), context,
                                  [index for index, _ in pngs],
                                  contact_sheet_pages, key_pages),
                images=images, seed=seed, max_tokens=7000,
                tags=_request_tags({
                    "layer": "l3", "scope": "deck",
                    "slides": [index for index, _ in pngs],
                    "contact_sheets": contact_sheet_pages,
                    "full_size_pages": key_pages,
                    "rubric": rubric.fingerprint(), "seed": seed,
                }),
            )
            value = _ask(
                provider, request,
                lambda raw: _parse_deck(
                    raw, rubric, mode, slide_count=len(pngs)), local_errors,
                rubric)
            return kind, value, local_errors
        except ProviderUnavailable as exc:
            where = f"第 {index + 1} 页" if kind == "slide" else "整册"
            return kind, None, local_errors + [f"{where} VLM 失败: {exc}"]

    parts = []
    if slide_jobs:
        with ThreadPoolExecutor(max_workers=_workers(len(slide_jobs))) as pool:
            parts.extend(
                future.result() for future in
                [pool.submit(execute, job) for job in slide_jobs]
            )
    if deck_job is not None:
        parts.append(execute(deck_job))
    for kind, value, errors in parts:
        run.errors.extend(errors)
        if kind == "slide" and value is not None:
            _repair_evidence_bboxes(state, value, rubric)
            run.slides.append(value)
        elif kind == "deck" and value is not None:
            run.deck = value
    run.slides.sort(key=lambda item: item.slide_index)
    return run


def _weighted(values: list[tuple[float, float]]) -> float | None:
    total = sum(weight for _, weight in values if weight > 0)
    if total <= 0:
        return None
    return sum(value * weight for value, weight in values if weight > 0) / total


def _bottom(values: list[tuple[float, float]], fraction: float,
            minimum: int) -> float | None:
    if not values:
        return None
    count = max(minimum, math.ceil(len(values) * fraction))
    selected = sorted(values, key=lambda pair: pair[0])[:count]
    return _weighted(selected)


#: v3.2 hardcoded these dimension ids. A rubric may now name them itself via
#: run through the same judge. The defaults reproduce v3.2 exactly, so an
#: existing rubric that declares nothing behaves as it always did.
_V3_ROLE_DEFAULTS = {
    "narrative": "narrative",
    "audience_fit": "audience_goal_fit",
    "context_dependent_deck_dimensions": ("audience_goal_fit",),
    "aesthetic_index": {"formal": "formal_aesthetics",
                        "craft": "production_craft",
                        "voice": "visual_voice"},
}


def _dim_role(rubric: Rubric, key: str):
    roles = rubric.config.get("dimension_roles") or {}
    return roles.get(key, _V3_ROLE_DEFAULTS[key])


#: v3.2 declares its critical rules as prose (`when: "visual_encoding has
#: reason_code ..."`), which the judge cannot evaluate, so it hardcoded them
#: instead. A rubric that spells the same rules out in structured form drives
#: the judge directly; one that does not gets these, which are the v3.2 rules
#: verbatim. Without the fallback, generalising the judge would silently
#: disarm both gates on the rubric they were written for.
_V3_SLIDE_CRITICAL_RULES = (
    {"id": "critical_misleading_visual",
     "when_dimension": "visual_encoding",
     "when_reason_code": "viz_visibly_misleading",
     "effects": {"dimension_score_max": 1, "slide_score_max": 2.5}},
    {"id": "critical_no_message_on_key_slide",
     "when_dimension": "message_clarity",
     "when_key_slide": True,
     "when_dimension_score": 1,
     "effects": {"slide_score_max": 2.5}},
)

_V3_DECK_CRITICAL_RULES = (
    {"id": "critical_no_story",
     "when_deck_dimension": "narrative",
     "when_dimension_score": 1,
     "when_min_slide_count": 4,
     "effects": {"overall_score_max": 2.99}},
)


def _critical_rules(rubric: Rubric, key: str,
                    fallback: tuple[dict, ...]) -> list[dict]:
    declared = [rule for rule in (rubric.config.get("critical_rules") or [])
                if rule.get(key)]
    return declared or [dict(rule) for rule in fallback]


def _slide_critical_issues(slide, rules: list[dict]) -> list[str]:
    """Apply the rubric's declared per-slide critical rules to one page.

    A critical rule is a statement about a dimension and its evidence, so it
    belongs next to the dimensions in the rubric rather than in the judge. v3.2
    already declared these under `critical_rules` and then ignored the
    declaration; reading it is what lets a rubric with different dimension ids
    keep the same gating behaviour.
    """
    hits: list[str] = []
    for rule in rules:
        result = slide.dimension_results.get(rule["when_dimension"])
        if result is None:
            continue
        code = rule.get("when_reason_code")
        if code is not None and code not in result.reason_codes:
            continue
        if rule.get("when_key_slide") and not slide.key_slide:
            continue
        target = rule.get("when_dimension_score")
        if target is not None and (result.score is None
                                   or result.score > float(target)):
            continue
        if code is None and target is None and not rule.get("when_key_slide"):
            continue
        ceiling = (rule.get("effects") or {}).get("dimension_score_max")
        if ceiling is not None and result.score is not None:
            result.score = min(result.score, float(ceiling))
        hits.append(str(rule.get("id")))
    return hits


def _matches_holistic_rule(adjudication: dict, rule: dict) -> bool:
    for field_name, allowed in (rule.get("require") or {}).items():
        values = allowed if isinstance(allowed, list) else [allowed]
        if adjudication.get(field_name) not in values:
            return False
    require_any = rule.get("require_any") or {}
    if require_any and not any(
            adjudication.get(field_name) in (
                allowed if isinstance(allowed, list) else [allowed])
            for field_name, allowed in require_any.items()):
        return False
    return True


def _apply_holistic_adjudication(
        rubric: Rubric, slide: V3SlideResult, base_score: float
        ) -> tuple[float, list[str]]:
    cfg = (((rubric.config.get("aggregation") or {}).get("per_slide") or {})
           .get("holistic_adjudication") or {})
    adjudication = slide.holistic_adjudication
    if not bool(cfg.get("enabled", False)) or not adjudication:
        return base_score, []

    blend = min(1.0, max(0.0, float(cfg.get("blend_weight", 0.0))))
    max_down = max(0.0, float(cfg.get("max_downward_delta", 0.0)))
    max_up = max(0.0, float(cfg.get("max_upward_delta", 0.0)))
    delta = float(adjudication["holistic_score"]) - base_score
    bounded_delta = min(max_up, max(-max_down, delta))
    score = base_score + blend * bounded_delta

    applied_caps: list[dict] = []
    critical: list[str] = []
    severity = str(adjudication.get("severity") or "none")
    rule = (cfg.get("severity_rules") or {}).get(severity) or {}
    if rule and _matches_holistic_rule(adjudication, rule):
        ceiling = rule.get("slide_score_max")
        if ceiling is not None:
            score = min(score, float(ceiling))
            applied_caps.append({
                "severity": severity,
                "slide_score_max": float(ceiling),
            })
        if bool(rule.get("counts_as_critical", False)):
            critical.append(
                "holistic_" + severity + ":" +
                str(adjudication.get("dominant_dimension") or "page"))

    adjudication["aggregation"] = {
        "base_score": round(base_score, 6),
        "bounded_holistic_score": round(base_score + bounded_delta, 6),
        "blend_weight": blend,
        "applied_caps": applied_caps,
        "final_score": round(score, 6),
    }
    return score, critical


def _profile_name(rubric: Rubric, count: int, context_mode: str,
                  context: dict | None) -> str:
    if count == 1:
        return "single_slide"
    priority = "high" if (context or {}).get("visual_priority") == "high" else "standard"
    suffix = "with_explicit_context" if context_mode == "explicit" else "without_explicit_context"
    return f"multi_slide_{priority}_{suffix}"


def _grade(rubric: Rubric, score: float) -> str:
    bands = (rubric.config.get("aggregation") or {}).get("grade_bands") or {}
    for name, cfg in sorted(
            bands.items(), key=lambda item: float(item[1]["min"]), reverse=True):
        if score >= float(cfg["min"]):
            return str(name)
    return "E"


def _dimension_means(rubric: Rubric, slides: list[V3SlideResult],
                     deck: V3DeckResult | None) -> dict[str, float]:
    aggregation = rubric.config.get("aggregation") or {}
    importance = aggregation.get("slide_importance_weights") or {}
    means: dict[str, float] = {}
    for dim in rubric.per_slide():
        values = []
        for slide in slides:
            result = slide.dimension_results[dim.id]
            weight = float((rubric.config["page_role_profiles"]
                            [slide.primary_role]["weights"])[dim.id])
            if result.score is None or weight <= 0:
                continue
            slide_weight = float(importance[slide.primary_role])
            if slide.key_slide:
                slide_weight *= float(importance.get("key_slide_multiplier", 1.0))
            values.append((result.score, slide_weight * weight))
        value = _weighted(values)
        if value is not None:
            means[dim.id] = value
    if deck:
        for dim_id, result in deck.dimension_results.items():
            if result.score is not None:
                means[dim_id] = result.score
    return means


def _alignment_pages_map(evidence: dict) -> dict:
    return {
        int(page["page_no"]): page
        for page in evidence.get("pages") or []
        if isinstance(page, dict) and isinstance(page.get("page_no"), int)
    }


def _append_alignment_finding_l3(
    result, finding, penalties, code_by_relation, source_version,
) -> float:
    severity = str(finding.get("severity") or "minor")
    penalty = float(penalties.get(severity, penalties.get("minor", 0.5)))
    relation = str(finding.get("relation_type") or "")
    code = code_by_relation.get(relation, "comp_element_alignment")
    bbox = finding.get("bbox")
    observation = str(finding.get("observation") or
                      "对齐专判确认候选关系存在可见错位")
    offset = finding.get("measured_offset_in")
    if isinstance(offset, (int, float)):
        observation += f"（实测偏移 {offset:.2f} 英寸 ≈ {offset * 72:.0f} pt）"
    result.evidence.append({
        "region": "localized",
        "observation": observation,
        "polarity": "negative",
        "reason_code": code,
        "bbox": bbox,
        "source": source_version,
    })
    if code not in result.reason_codes:
        result.reason_codes.append(code)
    return penalty


def _apply_alignment_to_slide_l3(
    slide, page, result, rubric, dimension_id, penalties,
    code_by_relation, source_version,
):
    space_score = float(result.score)
    findings = page.get("findings") or []
    max_penalty = 0.0
    for finding in findings:
        max_penalty = max(
            max_penalty,
            _append_alignment_finding_l3(
                result, finding, penalties, code_by_relation, source_version))
    result.score = max(float(rubric.lo), space_score - max_penalty)
    result.extra["space_score"] = round(space_score, 3)
    result.extra["alignment_score"] = page.get("alignment_score")
    result.extra["alignment_penalty"] = round(max_penalty, 3)
    result.extra["alignment_candidate_count"] = page.get("candidate_count", 0)
    if not findings:
        return
    result.rationale = (
        result.rationale.rstrip("。") +
        f"；对齐专判确认 {len(findings)} 组可见错位，聚合下调"
        f" {max_penalty:g} 分。"
    )[:180]
    slide.normalizations.append(
        f"alignment hybrid: {dimension_id} {space_score:g} -> "
        f"{result.score:g} ({len(findings)} confirmed)")


def _apply_alignment_adjudication(
        rubric: Rubric, run: V3Run, context: dict | None) -> None:
    """Merge the dedicated alignment VLM into the space score, downward only."""
    cfg = ((rubric.config.get("aggregation") or {})
           .get("alignment_aggregation") or {})
    if not bool(cfg.get("enabled", False)):
        return
    dimension_id = str(cfg.get("target_dimension") or "composition_alignment")
    evidence = ((context or {}).get("evidence") or {}).get("alignment") or {}
    if not isinstance(evidence, dict) or not evidence.get("available"):
        return
    pages = _alignment_pages_map(evidence)
    penalties = cfg.get("confirmed_issue_penalty") or {
        "minor": 0.5, "major": 1.0}
    code_by_relation = {
        "ordered_marker_text": "comp_ordered_marker_alignment",
        "ordered_list_grid": "comp_ordered_marker_alignment",
        "unordered_marker_text": "comp_unordered_marker_alignment",
        "unordered_list_grid": "comp_unordered_marker_alignment",
        "repeated_card_title": "comp_repeated_title_alignment",
    }
    source_version = str(evidence.get("prompt_version") or "alignment_hybrid")
    for slide in run.slides:
        result = slide.dimension_results.get(dimension_id)
        page = pages.get(slide.slide_index + 1)
        if result is None or result.score is None or not page:
            continue
        _apply_alignment_to_slide_l3(
            slide, page, result, rubric, dimension_id, penalties,
            code_by_relation, source_version)



_FALLBACK_SELF_RE = re.compile(r"本页|此页|该页|this\s+(?:slide|page)", re.IGNORECASE)
_FALLBACK_FAIL_RE = re.compile(
    r"安全版式|兜底|降级|未通过|失败|fallback|failed|replaced", re.IGNORECASE
)
_FALLBACK_PIPELINE_RE = re.compile(
    r"生成|编译|渲染|校验|脚本|generat|render|compil|validat", re.IGNORECASE
)
FALLBACK_MAX_OTHER_CHARS = 40


def _generation_fallback_slides(state: dict) -> dict[int, str]:
    found: dict[int, str] = {}
    for slide in state.get("slides") or []:
        texts = [
            (sp.get("text") or "").strip()
            for sp in slide.get("shapes") or []
        ]
        texts = [text for text in texts if text]
        for text in texts:
            has_cues = (
                _FALLBACK_SELF_RE.search(text)
                and _FALLBACK_FAIL_RE.search(text)
                and _FALLBACK_PIPELINE_RE.search(text)
            )
            if not has_cues:
                continue
            other = sum(
                len(re.sub(r"\s+", "", item))
                for item in texts if item is not text
            )
            if other <= FALLBACK_MAX_OTHER_CHARS:
                found[int(slide["slide_index"])] = text[:120]
                break
    return found


def _cap_fallback_slides(rubric: Rubric, run: V3Run, state: dict) -> None:
    """A page the generator replaced with a failure notice scores the floor.

    The judge reads such a page as a tidy, sparse "system page" and grades its
    two lines of text on their own terms; nothing the deck promised is on it.
    """
    fallback = _generation_fallback_slides(state)
    for slide in run.slides:
        if slide.slide_index not in fallback:
            continue
        slide.score_ceiling = float(rubric.lo)
        slide.ceiling_reason = "generation_fallback_slide"
        slide.normalizations.append(
            f"slide {slide.slide_index + 1} 是生成流程的兜底替换页，"
            f"单页分封顶 {rubric.lo:g}")


def _functional_component(rubric: Rubric, slides: list[V3SlideResult],
                          importance: dict) -> float | None:
    included = set(((((rubric.config.get("aggregation") or {})
                      .get("diagnostic_indices") or {})
                     .get("communication_index") or {})
                    .get("functional_slide_component") or {})
                   .get("included_dimensions")
                   or {"message_clarity", "composition",
                       "visual_encoding", "typography"})
    values = []
    for slide in slides:
        role_weights = rubric.config["page_role_profiles"][slide.primary_role]["weights"]
        usable = [(slide.dimension_results[key].score, float(role_weights[key]))
                  for key in included
                  if key in slide.dimension_results
                  and key in role_weights
                  and slide.dimension_results[key].score is not None
                  and float(role_weights[key]) > 0]
        score = _weighted([(float(value), weight) for value, weight in usable])
        if score is None:
            continue
        weight = float(importance[slide.primary_role])
        if slide.key_slide:
            weight *= float(importance.get("key_slide_multiplier", 1.0))
        values.append((score, weight))
    if not values:
        return None
    cfg = rubric.config["aggregation"]["slide_quality"]
    mean = _weighted(values)
    bottom = _bottom(values, float(cfg["bottom_quartile_fraction"]),
                     int(cfg["min_bottom_slides"]))
    return (float(cfg["weighted_mean_weight"]) * mean +
            float(cfg["bottom_quartile_mean_weight"]) * bottom)


def _ai_template_component(rubric: Rubric, run: V3Run) -> dict | None:
    cfg = rubric.config.get("ai_template_scoring") or {}
    if not bool(cfg.get("enabled", False)):
        return None
    if not run.deck or not run.deck.ai_template_gate or len(run.slides) < 2:
        return None
    weight = float(cfg.get("weight_in_l3", 0.0))
    if not 0.0 <= weight <= 1.0:
        raise ValueError("ai_template_scoring.weight_in_l3 必须在 [0,1]")
    role_weights = (((rubric.config.get("aggregation") or {})
                     .get("slide_importance_weights")) or {})
    slides = [
        {"primary_role": slide.primary_role,
         "ai_style_local": slide.ai_style_local}
        for slide in run.slides
    ]
    resolved = resolve_ai_template_tendency(
        run.deck.ai_template_gate, slides, role_weights)
    tendency = resolved.get("score")
    if tendency is None:
        return None
    quality_cfg = cfg.get("quality_transform") or {}
    quality_at_zero = float(quality_cfg.get("quality_at_tendency_0", 5.0))
    quality_at_hundred = float(quality_cfg.get("quality_at_tendency_100", 1.0))
    quality = (quality_at_zero +
               (quality_at_hundred - quality_at_zero) * float(tendency) / 100.0)
    return {
        "tendency": int(tendency),
        "label": resolved.get("label"),
        "quality_score": quality,
        "weight": weight,
        "resolver": resolved,
    }


def _non_compensatory_gate(rubric: Rubric, slides: list[V3SlideResult],
                           components: dict, overall: float) -> dict | None:
    """Cap overall by the weakest gated dimension, page tail included.

    The weighted mean lets a run of clean pages hide one broken dimension; the
    human rule ("any dimension poor fails the deck") does not. Each gated slide
    dimension is blended from its applicable-page mean and the mean of its
    worst `tail_fraction` pages, both weighted the same way as
    `_dimension_means`.
    """
    cfg = (rubric.config.get("aggregation") or {}).get("non_compensatory") or {}
    if not cfg.get("enabled"):
        return None
    importance = rubric.config["aggregation"]["slide_importance_weights"]
    mean_weight = float(cfg["mean_weight"])
    tail_weight = float(cfg["tail_weight"])
    blends: dict[str, dict] = {}
    for dim_id in cfg.get("gated_dimensions") or []:
        values = []
        for slide in slides:
            result = slide.dimension_results.get(dim_id)
            weight = float(rubric.config["page_role_profiles"]
                           [slide.primary_role]["weights"][dim_id])
            if result is None or result.score is None or weight <= 0:
                continue
            slide_weight = float(importance[slide.primary_role])
            if slide.key_slide:
                slide_weight *= float(importance.get("key_slide_multiplier", 1.0))
            values.append((float(result.score), slide_weight * weight))
        mean = _weighted(values)
        if mean is None:
            continue
        tail = _bottom(values, float(cfg["tail_fraction"]),
                       int(cfg.get("min_tail_slides") or 1))
        blends[dim_id] = {
            "mean": round(mean, 3), "tail": round(tail, 3),
            "score": round(mean_weight * mean + tail_weight * tail, 3),
        }
    for dim_id in cfg.get("gated_deck_dimensions") or []:
        value = components.get(dim_id)
        if isinstance(value, (int, float)):
            blends[dim_id] = {"score": round(float(value), 3)}
    if not blends:
        return None
    weakest = min(blends, key=lambda key: blends[key]["score"])
    ceiling = blends[weakest]["score"] + float(cfg["slack"])
    return {
        "dimensions": blends,
        "weakest_dimension": weakest,
        "ceiling": round(ceiling, 3),
        "overall_before": round(overall, 3),
        "overall_after": min(overall, ceiling),
        "capped": overall > ceiling,
    }


def _slide_base_parts_l3(slide, weights, run):
    parts = []
    for dim_id, weight in weights.items():
        result = slide.dimension_results[dim_id]
        if float(weight) > 0 and result.score is None:
            run.errors.append(
                f"第 {slide.slide_index + 1} 页必评维度 {dim_id} 缺分")
            return None
        if result.score is not None:
            parts.append((result.score, float(weight)))
    return parts


def _critical_score_ceilings_l3(critical, slide_rules):
    matched = {str(rule.get("id")): rule for rule in slide_rules}
    return [
        float((matched[issue].get("effects") or {})["slide_score_max"])
        for issue in critical
        if issue in matched
        and (matched[issue].get("effects") or {}).get("slide_score_max") is not None
    ]


def _score_one_aggregate_slide_l3(rubric, slide, slide_rules, importance, run):
    from .experience_calibration import (
        calibration_enabled,
        renormalize_template_exempt_weights,
        template_exempt_reason,
    )
    weights = rubric.config["page_role_profiles"][slide.primary_role]["weights"]
    if calibration_enabled() and template_exempt_reason(
        int(slide.slide_index), slide.primary_role, len(run.slides)
    ) is not None:
        weights = renormalize_template_exempt_weights(weights)
    critical = _slide_critical_issues(slide, slide_rules)
    parts = _slide_base_parts_l3(slide, weights, run)
    if parts is None:
        return None
    base_score = sum(value * weight for value, weight in parts)
    slide.base_slide_score = base_score
    score, holistic_critical = _apply_holistic_adjudication(
        rubric, slide, base_score)
    critical.extend(holistic_critical)
    ceilings = _critical_score_ceilings_l3(critical, slide_rules)
    if ceilings:
        score = min(score, min(ceilings))
    if slide.score_ceiling is not None:
        score = min(score, slide.score_ceiling)
        critical.append(str(slide.ceiling_reason or "score_ceiling"))
    slide.slide_score = score
    slide.critical_issues = critical
    weight = float(importance[slide.primary_role])
    if slide.key_slide:
        weight *= float(importance.get("key_slide_multiplier", 1.0))
    return score, weight


def _aggregate_slide_values_l3(rubric, run, importance):
    slide_values = []
    all_critical = []
    slide_rules = _critical_rules(rubric, "when_dimension", _V3_SLIDE_CRITICAL_RULES)
    for slide in run.slides:
        scored = _score_one_aggregate_slide_l3(
            rubric, slide, slide_rules, importance, run)
        if scored is None:
            return None
        score, weight = scored
        all_critical.extend(slide.critical_issues)
        slide_values.append((score, weight))
    return slide_values, all_critical


def _apply_deck_critical_rules_l3(rubric, components, count, overall, all_critical):
    for rule in _critical_rules(rubric, "when_deck_dimension",
                                _V3_DECK_CRITICAL_RULES):
        dim_id = rule["when_deck_dimension"]
        floor = int(rule.get("when_min_slide_count") or 0)
        target = rule.get("when_dimension_score")
        value = components.get(dim_id)
        matched = (value == target if value is None or target is None
                   else value <= float(target))
        if count >= floor and matched:
            all_critical.append(str(rule.get("id")))
            ceiling = (rule.get("effects") or {}).get("overall_score_max")
            if ceiling is not None:
                overall = min(overall, float(ceiling))
    return overall


def _compute_overall_components_l3(
    rubric, run, aggregation, slide_quality, count, context, all_critical,
):
    mode = _context_mode(context)
    profile_name = _profile_name(rubric, count, mode, context)
    profile = aggregation["overall_profiles"][profile_name]["weights"]
    components = {"slide_quality": slide_quality}
    if run.deck:
        components.update({
            dim_id: result.score
            for dim_id, result in run.deck.dimension_results.items()
        })
    usable = {key: float(weight) for key, weight in profile.items()
              if float(weight) > 0 and components.get(key) is not None}
    total_w = sum(usable.values())
    if total_w <= 0:
        run.errors.append(f"overall profile {profile_name} 没有可用分量")
        return None
    overall = sum(float(components[key]) * weight
                  for key, weight in usable.items()) / total_w
    overall_before_ai = overall
    ai_component = _ai_template_component(rubric, run)
    if ai_component is not None and ai_component["weight"] > 0:
        ai_weight = float(ai_component["weight"])
        overall = ((1.0 - ai_weight) * overall +
                   ai_weight * float(ai_component["quality_score"]))
    non_compensatory = _non_compensatory_gate(
        rubric, run.slides, components, overall)
    if non_compensatory is not None:
        overall = non_compensatory["overall_after"]
    overall = _apply_deck_critical_rules_l3(
        rubric, components, count, overall, all_critical)
    return (components, profile_name, overall, overall_before_ai,
            ai_component, non_compensatory, mode)


def _communication_index_l3(functional, narrative, audience, profile_name, mode):
    if functional is None:
        return None
    if profile_name == "single_slide" or narrative is None:
        return functional
    if mode == "explicit" and audience is not None:
        return (0.75 * functional +
                0.15 * float(narrative) +
                0.10 * float(audience))
    return 0.82 * functional + 0.18 * float(narrative)


def _aesthetic_index_l3(means, aesthetic_roles, count):
    formal = means.get(aesthetic_roles.get("formal"))
    craft = means.get(aesthetic_roles.get("craft"))
    voice = means.get(aesthetic_roles.get("voice"))
    if formal is None or craft is None:
        return None
    if count == 1 or voice is None:
        return 0.8 * formal + 0.2 * craft
    return 0.65 * formal + 0.20 * craft + 0.15 * float(voice)


def _aggregate_pass_summary_l3(aggregation, run, overall, bottom, all_critical, means):
    pass_cfg = aggregation["pass_rule"]
    key_scores = [slide.slide_score for slide in run.slides if slide.key_slide]
    passed = (
        overall >= float(pass_cfg["overall_score_min"])
        and bottom >= float(pass_cfg["bottom_quartile_score_min"])
        and (not key_scores or min(key_scores) >= float(pass_cfg["key_slide_score_min"]))
        and len(all_critical) <= int(pass_cfg["critical_issue_count_max"])
    )
    strengths = [
        {"dimension": key, "score": round(value, 3)}
        for key, value in sorted(means.items(), key=lambda item: item[1], reverse=True)
        if value >= 4.0
    ][:5]
    issues = [
        {"dimension": key, "score": round(value, 3)}
        for key, value in sorted(means.items(), key=lambda item: item[1])
        if value < 3.0
    ][:5]
    confidence_order = {"low": 0, "medium": 1, "high": 2}
    confidences = [
        result.confidence for slide in run.slides
        for result in slide.dimension_results.values() if result.score is not None
    ]
    if run.deck:
        confidences.extend(result.confidence for result in
                           run.deck.dimension_results.values()
                           if result.score is not None)
    confidence = min(confidences, key=lambda value: confidence_order[value])
    return passed, strengths, issues, confidence


def _aggregate(rubric: Rubric, run: V3Run, count: int,
               context: dict | None) -> dict | None:
    if len(run.slides) != count:
        run.errors.append(
            f"v3 聚合需要全部渲染页，实际 slides={len(run.slides)}/{count}")
        return None
    if count > 1 and run.deck is None and not SKIP_DECK_VLM:
        run.errors.append(
            f"v3 聚合需要整套结果，实际 deck={run.deck is not None}")
        return None
    aggregation = rubric.config["aggregation"]
    importance = aggregation["slide_importance_weights"]
    scored = _aggregate_slide_values_l3(rubric, run, importance)
    if scored is None:
        return None
    slide_values, all_critical = scored

    slide_cfg = aggregation["slide_quality"]
    role_mean = _weighted(slide_values)
    bottom = _bottom(slide_values, float(slide_cfg["bottom_quartile_fraction"]),
                     int(slide_cfg["min_bottom_slides"]))
    slide_quality = (
        float(slide_cfg["weighted_mean_weight"]) * role_mean +
        float(slide_cfg["bottom_quartile_mean_weight"]) * bottom)

    overall_pack = _compute_overall_components_l3(
        rubric, run, aggregation, slide_quality, count, context, all_critical)
    if overall_pack is None:
        return None
    (components, profile_name, overall, overall_before_ai,
     ai_component, non_compensatory, mode) = overall_pack

    means = _dimension_means(rubric, run.slides, run.deck)
    functional = _functional_component(rubric, run.slides, importance)
    narrative = components.get(_dim_role(rubric, "narrative"))
    audience = components.get(_dim_role(rubric, "audience_fit"))
    communication = _communication_index_l3(
        functional, narrative, audience, profile_name, mode)
    aesthetic = _aesthetic_index_l3(
        means, _dim_role(rubric, "aesthetic_index"), count)
    passed, strengths, issues, confidence = _aggregate_pass_summary_l3(
        aggregation, run, overall, bottom, all_critical, means)

    return {
        "overall_score": overall,
        "non_compensatory": non_compensatory,
        "overall_before_ai_template": overall_before_ai,
        "ai_template_component": ai_component,
        "slide_quality": slide_quality,
        "bottom": bottom,
        "communication": communication,
        "aesthetic": aesthetic,
        "profile": profile_name,
        "grade": _grade(rubric, overall),
        "passed": passed,
        "dimensions": means,
        "strengths": strengths,
        "issues": issues,
        "confidence": confidence,
    }


_RUN_L3_CATCH = (
    ValueError, TypeError, KeyError, AttributeError, RuntimeError,
    OSError, ImportError, ArithmeticError, LookupError,
)


def _run_l3_v3_attempt_l3(
    state, rubric, provider, pngs, seed, context, l1_flags, result, number,
):
    try:
        run = _run_once(
            state, rubric, provider, pngs, seed=seed,
            context=context, l1_flags=l1_flags)
    except ProviderUnavailable as exc:
        result.unavailable_reason = str(exc)
        return None, True
    except _RUN_L3_CATCH as exc:
        result.errors.append(
            f"第 {number + 1} 轮失败: {type(exc).__name__}: {exc}")
        return None, False
    _apply_alignment_adjudication(rubric, run, context)
    from .experience_calibration import apply_calibration_to_v3_run, calibration_enabled
    if calibration_enabled():
        apply_calibration_to_v3_run(rubric, run, state)
    from .alignment_gate import apply_to_run
    if apply_to_run(rubric, run, state):
        result.runs.append(run)
        result.slide_results = run.slides
        result.unavailable_reason = (
            '项目符号对齐候选缺少可靠几何证据，待核验；不发布完整 L3 分数')
        return None, True
    _cap_fallback_slides(rubric, run, state)
    result.runs.append(run)
    result.errors.extend(run.errors)
    return _aggregate(rubric, run, len(pngs), context), False


def _fill_ai_template_fields_l3(result, aggregates):
    ai_components = [value["ai_template_component"] for value in aggregates
                     if value.get("ai_template_component") is not None]
    if not ai_components:
        return
    result.overall_before_ai_template = statistics.fmean(
        value["overall_before_ai_template"] for value in aggregates)
    tendency = round(statistics.fmean(
        value["tendency"] for value in ai_components))
    result.ai_template_tendency = tendency
    result.ai_template_label = (
        "low" if tendency <= 24 else
        "visible" if tendency <= 49 else
        "strong" if tendency <= 74 else "dominant")
    result.ai_template_quality_score = statistics.fmean(
        value["quality_score"] for value in ai_components)
    result.ai_template_weight = statistics.fmean(
        value["weight"] for value in ai_components)


def _mean_optional_l3(values):
    return statistics.fmean(values) if values else None


def _aggregate_dimension_means_l3(aggregates):
    keys = sorted({
        key for aggregate in aggregates for key in aggregate["dimensions"]
    })
    return {
        key: statistics.fmean([
            aggregate["dimensions"][key] for aggregate in aggregates
            if key in aggregate["dimensions"]
        ])
        for key in keys
    }


def _collect_normalization_notes_l3(result):
    normalization_notes = []
    for run in result.runs:
        for slide in run.slides:
            normalization_notes.extend(slide.normalizations)
            for dimension in slide.dimension_results.values():
                normalization_notes.extend(
                    f"slide {slide.slide_index + 1}: {note}"
                    for note in dimension.extra.get("normalizations", []))
        if run.deck:
            normalization_notes.extend(run.deck.normalizations)
            for dimension in run.deck.dimension_results.values():
                normalization_notes.extend(
                    f"deck: {note}"
                    for note in dimension.extra.get("normalizations", []))
    return normalization_notes


def _assign_core_aggregate_fields_l3(result, aggregates, rubric):
    result.weighted_5 = statistics.fmean(
        value["overall_score"] for value in aggregates)
    _fill_ai_template_fields_l3(result, aggregates)
    result.slide_quality = statistics.fmean(
        value["slide_quality"] for value in aggregates)
    result.bottom_quartile_score = statistics.fmean(
        value["bottom"] for value in aggregates)
    result.communication_index = _mean_optional_l3([
        value["communication"] for value in aggregates
        if value["communication"] is not None])
    result.aesthetic_index = _mean_optional_l3([
        value["aesthetic"] for value in aggregates
        if value["aesthetic"] is not None])
    result.dimensions = _aggregate_dimension_means_l3(aggregates)
    result.dimension_weights = {key: 1.0 for key in result.dimensions}
    first = aggregates[0]
    result.overall_profile = first["profile"]
    result.non_compensatory = first.get("non_compensatory")
    result.grade = _grade(rubric, result.weighted_5)
    result.quality_passed = all(value["passed"] for value in aggregates)
    result.confidence = first["confidence"]
    result.strengths = first["strengths"]
    result.priority_issues = first["issues"]


def _assign_run_meta_fields_l3(result, aggregates, rubric):
    result.notes.extend(dict.fromkeys(_collect_normalization_notes_l3(result)))
    if SKIP_DECK_VLM:
        skipped = "、".join(dim.name or dim.id for dim in rubric.whole_deck())
        result.notes.append(
            "整套 VLM 已跳过；L3 overall 仅由逐页 slide_quality 构成，"
            f"{skipped} 未测。")
    result.slide_results = result.runs[0].slides
    result.deck_result = result.runs[0].deck
    broken_sets = [
        {slide.slide_index for slide in run.slides
         if slide.slide_score is not None and slide.slide_score < 2.5}
        for run in result.runs
    ]
    result.broken_slides = (
        sorted(set.intersection(*broken_sets)) if broken_sets else [])
    if len(aggregates) > 1:
        result.spread = statistics.stdev(
            value["overall_score"] for value in aggregates)
    else:
        result.notes.append(
            "仅评 1 轮，无法估计模型自身采样噪声；小幅分差不可直接解释为质量差异。")


def _apply_whitespace_evidence_blend_l3(result, state, rubric, context):
    if rubric.config.get("l3_score_basis") != "evidence_blend_whitespace":
        return
    from core.whitespace.scoring import measure
    from .blend import compute
    whitespace = ((context or {}).get("evidence") or {}).get("whitespace")
    roles = {slide.slide_index: slide.primary_role for slide in result.slide_results}
    measured = measure(state, whitespace, (context or {}).get("task_requirements", ""),
                       config=rubric.config.get("whitespace_scoring"), roles=roles)
    result.evidence_blend = compute(result._payload(), rubric, measured)
    if result.evidence_blend is None or result.evidence_blend.get("score_100") is None:
        result.available = False
        result.unavailable_reason = "L3 independent whitespace evidence incomplete"


def _finalize_l3_v3_result_l3(result, aggregates, rubric, state, context, validated):
    _assign_core_aggregate_fields_l3(result, aggregates, rubric)
    _assign_run_meta_fields_l3(result, aggregates, rubric)
    result.available = True
    _apply_whitespace_evidence_blend_l3(result, state, rubric, context)
    if not validated:
        result.notes.append(
            f"rubric v{rubric.version} 的审美维度尚未经过人类一致性验证。")
    return result


def run_l3_v3(state: dict, provider: Provider, *, rubric: Rubric,
              runs: int = 1, context: dict | None = None,
              l1_flags: list[dict] | None = None,
              validated: bool = False, seed_base: int = 7) -> V3Result:
    result = V3Result(
        rubric=rubric, model=getattr(provider, "model", None),
        provider=getattr(provider, "name", None), validated=validated,
        context_mode=_context_mode(context),
    )
    pngs = _slide_pngs(state)
    result.slide_count = len(pngs)
    if not pngs:
        render = state.get("render") or {}
        result.unavailable_reason = (
            "无渲染图，L3 v3 未运行；渲染状态: "
            f"{render.get('status')}" +
            (f"，{render.get('error')}" if render.get("error") else ""))
        return result

    aggregates = []
    for number in range(max(1, runs)):
        aggregate, stop = _run_l3_v3_attempt_l3(
            state, rubric, provider, pngs, seed_base + number,
            context, l1_flags, result, number)
        if stop:
            return result
        if aggregate is not None:
            aggregates.append(aggregate)

    if not aggregates:
        result.unavailable_reason = (
            "未获得完整、符合 v3 输出契约的评分" +
            (f"：{result.errors[0]}" if result.errors else ""))
        return result

    _finalize_l3_v3_result_l3(
        result, aggregates, rubric, state, context, validated)
    result.cache_hits = getattr(provider, "hits", 0)
    result.cache_misses = getattr(provider, "misses", 0)
    return result
