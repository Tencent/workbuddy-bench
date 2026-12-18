"""Define the evaluation hierarchy. Load weights separately from configs/framework_weights.json."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

GATE = "gate"
SCORE = "score"
SIGNAL = "signal"

IMPLEMENTED = "implemented"
STUB = "stub"


@dataclass(frozen=True)
class SubItem:
    """A diagnostic reason within a dimension, not an independently scored defect."""

    code: str
    label: str
    evidence: str = ""


@dataclass(frozen=True)
class Dimension:
    """A scored dimension in the evaluation framework."""

    id: str
    #: "l0" | "l1" | "l2" | "l3"
    layer: str
    module: str
    label: str
    role: str
    checker: str | None = None
    status: str = IMPLEMENTED
    sub_items: tuple[SubItem, ...] = field(default_factory=tuple)

    @property
    def scored(self) -> bool:
        return self.role == SCORE and self.status == IMPLEMENTED

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(item.code for item in self.sub_items)


# --------------------------------------------------------------------------- #
# L0
# --------------------------------------------------------------------------- #

_L0: tuple[Dimension, ...] = (
    Dimension("pptx_openable", "l0", "前置检查", "PPTX 可正常打开", GATE),
)


# --------------------------------------------------------------------------- #
#
# --------------------------------------------------------------------------- #

_L1: tuple[Dimension, ...] = (
    Dimension("within_canvas", "l1", "内容越界", "对象不越出画布", SCORE,
              checker="within_canvas"),
    Dimension("nested_card_overflow", "l1", "内容越界", "嵌套卡片不越界", SCORE,
              checker="nested_card_overflow"),
    Dimension("text_within_card", "l1", "内容越界", "卡片内文本不越界", SCORE,
              checker="text_within_card"),
    Dimension("table_text_overflow", "l1", "内容越界",
              "无表格文本溢出自身表格框", SCORE,
              checker="table_text_overflow"),
    Dimension("footer_card_boundary", "l1", "内容越界", "页脚不切穿卡片边界", SCORE,
              checker="footer_card_boundary"),
    Dimension("no_hidden_text", "l1", "对象遮挡", "无隐藏文本", SCORE,
              checker="no_hidden_text"),
    Dimension("no_visual_occlusion", "l1", "对象遮挡", "文本无明显色块遮挡", SCORE,
              checker="no_visual_occlusion"),
    Dimension("no_overlap", "l1", "对象遮挡", "文字无有害重叠", SCORE,
              checker="no_overlap"),
    Dimension("fill_overlap", "l1", "对象遮挡", "色块重叠", SCORE,
              checker="fill_overlap"),
    Dimension("no_empty_slide", "l1", "整页失效", "无空白幻灯片", GATE,
              checker="no_empty_slide"),
    Dimension("editable_ratio", "l1", "整页失效", "可编辑内容比例", GATE,
              checker="editable_ratio"),
    Dimension("no_placeholder_text", "l1", "文本缺陷", "无占位文本", SCORE,
              checker="no_placeholder_text"),
    Dimension("orphan_wrap", "l1", "文本缺陷", "孤行换行", SCORE,
              checker="orphan_wrap"),
    Dimension("mojibake", "l1", "文本缺陷", "字符集乱码", SCORE,
              checker="mojibake", status=STUB),
    Dimension("image_aspect_ratio", "l1", "图片素材质量", "图片宽高比", SCORE,
              checker="image_aspect_ratio"),
    Dimension("image_resolution", "l1", "图片素材质量", "图片分辨率", SCORE,
              checker="image_resolution"),
    Dimension("embedded_image_decode", "l1", "图片素材质量", "嵌入图片格式", SCORE,
              checker="embedded_image_decode"),
    Dimension("nested_card_padding", "l1", "卡片规整度", "父子卡片内边距", SCORE,
              checker="nested_card_padding"),
    Dimension("card_padding", "l1", "卡片规整度", "卡片内文字边距", SCORE,
              checker="card_padding"),
    # Cross-page dominant-colour drift is not a hard defect. Palette roles and
    # intentional tone changes belong to L3; retain the legacy checker for audit.
    # `repeated_card_align` used to be a scored row here. It kept inventing
    # group, so the call moved to L3: the checker now feeds the
    # `alignment_candidates` evidence signal below, and composition_alignment
    # decides whether a candidate is a defect or the layout's point.
)


# --------------------------------------------------------------------------- #
#
#
# --------------------------------------------------------------------------- #

_L2: tuple[Dimension, ...] = (
    Dimension("l2c_instructions", "l2", "用户意图一致性", "逐项意图实现", SCORE,
              sub_items=(
                  SubItem("intent_requirement_extracted", "意图抽取"),
                  SubItem("intent_requirement_met", "意图实现核验"),
              )),
    Dimension("l2a_numeric", "l2", "事实正确性", "数值与用户源匹配", SCORE,
              sub_items=(SubItem("fact_source_numeric", "数值与源比对"),)),
    Dimension("l2b_semantic", "l2", "事实正确性", "论述与用户源匹配", SCORE,
              sub_items=(SubItem("fact_source_semantic", "论述与源蕴含"),)),
    Dimension("l2d_external", "l2", "事实正确性", "外部源检索核验", SCORE,
              sub_items=(
                  SubItem("fact_external_supported", "检索证据支持"),
                  SubItem("fact_external_contradicted", "检索证据反对"),
                  SubItem("fact_external_unsupported", "声明出处不支持"),
              )),
    Dimension("l2b_crossmodal", "l2", "事实正确性", "跨模态内容忠实度", SCORE,
              status=STUB),
    Dimension("l2e_intra_slide", "l2", "文字组织合理性", "页内文字组织", SCORE,
              sub_items=(
                  SubItem("intra_info_overload", "按页面角色看信息量过载"),
                  SubItem("intra_info_sparse", "按页面角色看信息量过空"),
                  SubItem("intra_repetition", "页内内容重复"),
                  SubItem("intra_contradiction", "页内语义矛盾"),
              )),
    Dimension("l2e_cross_slide", "l2", "文字组织合理性", "跨页文字组织", SCORE,
              sub_items=(
                  SubItem("cross_section_order", "页间逻辑矛盾·章节错序"),
                  SubItem("cross_logic_anomaly", "页间逻辑矛盾·组织异常"),
                  SubItem("cross_claim_conflict", "页间 claim 互斥"),
                  SubItem("cross_numeric_conflict", "页间同名指标数值打架"),
                  SubItem("cross_repetition", "页间内容重复"),
              )),
)


# --------------------------------------------------------------------------- #
#
#
# --------------------------------------------------------------------------- #

_L3_EVIDENCE: tuple[Dimension, ...] = (
    Dimension("zh_punctuation", "l3", "证据", "中文标点规范", SIGNAL,
              checker="zh_punctuation"),
    Dimension("content_density_balance", "l3", "证据", "内容密度与视觉重心", SIGNAL,
              checker="content_density_balance"),
    Dimension("alignment_candidates", "l3", "证据", "对齐候选关系", SIGNAL,
              checker="repeated_card_align"),
    Dimension("palette_extraction", "l3", "证据", "主色板提取", SIGNAL),
)

_L3_SLIDE: tuple[Dimension, ...] = (
    Dimension(
        "information_hierarchy", "l3", "单页评测", "信息组织与内容层级", SCORE,
        sub_items=(
            SubItem("info_content_repetition", "内容重复或结构雷同"),
            SubItem("info_logic_anomaly", "内容组织与逻辑异常"),
        )),
    Dimension(
        "composition_alignment", "l3", "单页评测", "构图、空间与对齐", SCORE,
        sub_items=(
            SubItem("comp_container_padding", "容器内边距不合理", "框对应容器"),
            SubItem("comp_whitespace", "留白", "框“异常空白区域”"),
            SubItem("comp_layout_chaos", "排版混乱", "由局部元素导致，框相关区域"),
            SubItem("comp_element_alignment", "元素对齐",
                    "框涉及对齐问题的元素；含同类重复卡片/文本组的边缘、基线与间距"),
            SubItem("comp_numbering_alignment", "编号与内容对齐",
                    "分别框编号和对应文本/内容"),
        )),
    Dimension(
        "typography_readability", "l3", "单页评测", "文字排版与可读性", SCORE,
        sub_items=(
            SubItem("type_low_legibility", "文字自身可读性不足", "框具体文字区域"),
            SubItem("type_background_interference", "背景干扰文字识别",
                    "框被影响的文字区域"),
        )),
    Dimension(
        "visual_expression", "l3", "单页评测", "图片、图标与视觉表达", SCORE,
        sub_items=(
            SubItem("viz_image_misuse", "图片使用不当", "框图片"),
            SubItem("viz_icon_quality", "图标设计质量不足", "框图标"),
            SubItem("viz_decoration_interference", "装饰与背景素材干扰",
                    "框干扰区域或装饰元素"),
        )),
    Dimension(
        "color_perception", "l3", "单页评测", "配色与视觉观感", SCORE,
        sub_items=(
            SubItem("color_palette_incoherent", "配色体系不协调"),
            SubItem("color_intensity_misuse", "颜色强度或透明度不当"),
            SubItem("color_poor_texture", "整体视觉质感差"),
        )),
    Dimension(
        "style_fit", "l3", "单页评测", "视觉风格与主题适配", SCORE,
        sub_items=(
            SubItem("style_slide_semantic_mismatch", "单页风格与内容语义不匹配"),
        )),
    Dimension(
        "template_tendency", "l3", "单页评测", "模板化倾向", SCORE,
        sub_items=(
            SubItem("tmpl_generic_template", "模版化倾向"),
        )),
)

_L3_DECK: tuple[Dimension, ...] = (
    Dimension(
        "deck_information_hierarchy", "l3", "整套评测",
        "整体信息组织与内容层级", SCORE,
        sub_items=(
            SubItem("deck_content_repetition", "内容重复或结构雷同"),
            SubItem("deck_logic_anomaly", "内容组织与逻辑异常"),
        )),
    Dimension(
        "deck_visual_consistency", "l3", "整套评测",
        "跨页视觉系统一致性", SCORE,
        sub_items=(
            SubItem("deck_media_language_drift", "图片、插画或图标语言漂移"),
            SubItem("deck_section_style_break", "前后章节风格割裂"),
            SubItem("deck_boundary_page_disconnect", "首尾页与正文视觉脱节"),
            SubItem("deck_palette_drift", "跨页色板漂移"),
            SubItem("deck_luminance_drift", "背景明度无目的跳变"),
            SubItem("deck_system_drift", "设计系统漂移"),
            SubItem("deck_system_fragmentation", "多套视觉系统拼接"),
        )),
    Dimension(
        "deck_audience_fit", "l3", "整套评测",
        "整套主题与受众适配", SCORE,
        sub_items=(
            SubItem("deck_theme_audience_mismatch", "整套主题/风格与受众不匹配"),
        )),
)


L2_DIMENSION_PARTS: dict[str, str] = {
    "l2c_instructions": "l2c",
    "l2a_numeric": "l2a",
    "l2b_semantic": "l2b",
    "l2d_external": "l2d",
    "l2e_intra_slide": "l2e_intra",
    "l2e_cross_slide": "l2e_cross",
}

L2_MODULE_KEYS: dict[str, str] = {
    "用户意图一致性": "intent",
    "事实正确性": "factual",
    "文字组织合理性": "organization",
}


TAXONOMY: tuple[Dimension, ...] = (
    _L0 + _L1 + _L2 + _L3_EVIDENCE + _L3_SLIDE + _L3_DECK
)

BY_ID: dict[str, Dimension] = {d.id: d for d in TAXONOMY}


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

def of_layer(layer: str) -> tuple[Dimension, ...]:
    return tuple(d for d in TAXONOMY if d.layer == layer)


def of_module(layer: str, module: str) -> tuple[Dimension, ...]:
    return tuple(d for d in TAXONOMY if d.layer == layer and d.module == module)


def modules_of(layer: str) -> tuple[str, ...]:
    """Return the modules belonging to a layer."""
    seen: list[str] = []
    for d in TAXONOMY:
        if d.layer == layer and d.module not in seen:
            seen.append(d.module)
    return tuple(seen)


def checker_ids(layer: str, *roles: str) -> tuple[str, ...]:
    """Return the checker identifiers declared by the framework."""
    wanted = set(roles) or {GATE, SCORE, SIGNAL}
    return tuple(d.checker for d in TAXONOMY
                 if d.layer == layer and d.checker and d.role in wanted)


def dimension_for_checker(name: str) -> Dimension | None:
    return next((d for d in TAXONOMY if d.checker == name), None)


def module_of_checker(name: str) -> str | None:
    dim = dimension_for_checker(name)
    return dim.module if dim else None


def dimension_for_reason_code(code: str) -> Dimension | None:
    return next((d for d in TAXONOMY if code in d.reason_codes), None)


def sub_item(code: str) -> SubItem | None:
    for dim in TAXONOMY:
        for item in dim.sub_items:
            if item.code == code:
                return item
    return None


def stubs() -> tuple[Dimension, ...]:
    """Return framework entries without an implementation."""
    return tuple(d for d in TAXONOMY if d.status == STUB)


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

WEIGHTS_FILENAME = "framework_weights.json"


@lru_cache(maxsize=1)
def _weights() -> dict:
    path = (Path(__file__).resolve().parent.parent
            / "configs" / WEIGHTS_FILENAME)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def reload_weights() -> None:
    """Refresh the cached framework weights."""
    _weights.cache_clear()


def weight_of(dimension_id: str, default: float | None = None) -> float | None:
    """Use the configured dimension weight or the checker default."""
    value = (_weights().get("dimensions") or {}).get(dimension_id)
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def layer_weights(default: dict[str, float] | None = None) -> dict[str, float] | None:
    """Return the configured layer weights."""
    value = _weights().get("layers")
    if not isinstance(value, dict) or not value:
        return default
    try:
        return {str(k): float(v) for k, v in value.items()}
    except (TypeError, ValueError):
        return default


def module_weights(layer: str) -> dict[str, float]:
    """Return the configured module weights."""
    value = (_weights().get("modules") or {}).get(layer)
    if not isinstance(value, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in value.items():
        try:
            out[str(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return out
