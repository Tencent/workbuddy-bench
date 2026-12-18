"""Display names for L1 checks and L3 rubric vocabulary.

Machine identifiers stay English in task files, evidence and `result.json`.
Readers should never have to learn those identifiers, so both the HTML report
and the scorecard resolve them through this one table.
"""

from __future__ import annotations

L1_EN = {
    "accent_consistency": "Accent color consistency",
    "aligned_within": "Element alignment",
    "bare_wide_bar": "Empty horizontal bars",
    "bullets_per_slide_max": "Bullet count per slide",
    "card_content_sparse": "Unused space in cards",
    "card_padding": "Card padding",
    "card_text_clearance": "Spacing between cards and text",
    "chars_per_bullet_max": "Bullet length",
    "colors_within_palette": "Color palette compliance",
    "content_density_balance": "Content density and balance",
    "deck_has": "Required deck elements",
    "edge_decor_bars": "Decorative bars along slide edges",
    "editable_ratio": "Editable content ratio",
    "embedded_image_decode": "Embedded image rendering",
    "fill_overlap": "Overlapping cards",
    "font_size_hierarchy": "Font size hierarchy",
    "fonts_in_whitelist": "Approved fonts",
    "footer_card_boundary": "Footers crossing card boundaries",
    "has_speaker_notes": "Speaker notes",
    "image_aspect_ratio": "Image aspect ratio",
    "image_resolution": "Image resolution",
    "margin_at_least": "Minimum margins",
    "min_contrast": "Text contrast",
    "min_font_size": "Minimum font size",
    "mojibake": "Character encoding errors",
    "nested_card_overflow": "Nested card overflow",
    "nested_card_padding": "Nested card padding",
    "no_empty_slide": "Blank slides",
    "no_empty_textbox": "Empty text boxes",
    "no_hidden_text": "Hidden text",
    "no_overflow": "Text overflow",
    "no_overlap": "Overlapping text",
    "no_placeholder_text": "Unfilled placeholders",
    "no_visual_occlusion": "Text obscured by graphics",
    "nonzero_content_geometry": "Zero-sized content",
    "orphan_wrap": "Single-character line breaks",
    "repeated_card_align": "Repeated card alignment",
    "safe_content_margins": "Content outside safe margins",
    "shapes_per_slide_max": "Shape count per slide",
    "slide_contains_all": "Required slide content",
    "slide_count_between": "Slide count",
    "slide_has": "Required slide elements",
    "table_text_overflow": "Table text overflow",
    "text_box_sparse": "Oversized text boxes",
    "text_not_in_images": "Text embedded in images",
    "text_within_card": "Text outside cards",
    "tight_line_spacing": "Line spacing",
    "uses_layout": "Required layout",
    "whitespace_service": "Excess whitespace",
    "within_canvas": "Elements outside the slide",
    "zh_punctuation": "Chinese punctuation",
}

#: checker id -> (display name, what the check looks at)
L1_CHECK_LABELS: dict[str, tuple[str, str]] = {
    "whitespace_service": ("留白不过量", "根据视觉定位区域及实际空白面积检查过分留白"),
    "embedded_image_decode": ("嵌入图片显示正常", "检查嵌入图片是否因格式错误而无法解码，或显示出自带的透明棋盘格"),
    "no_overflow": ("文字未溢出文本框", "检查文字是否完整显示在文本框内"),
    "text_within_card": ("文字未溢出卡片", "检查文字是否掉出所在色块，落到页面底色上"),
    "footer_card_boundary": ("页脚未切穿内容卡片",
                              "检查来源说明、单位或页脚是否横跨内容卡片底边"),
    "within_canvas": ("元素未超出页面", "检查文字、图片和形状是否位于页面范围内"),
    "no_overlap": ("文字没有互相遮挡", "检查元素重叠是否压到实际文字内容"),
    "no_hidden_text": ("没有被遮挡的文字", "检查是否有文字被色块或图片完全覆盖"),
    "no_visual_occlusion": ("文字未被图、表或色块挡住",
                            "检查文字是否被更高图层的图片、图表或实心色块压住"),
    "bare_wide_bar": ("没有无字宽条凑留白", "检查是否用很宽的无字色条填充版面"),
    "edge_decor_bars": ("没有多边贴边装饰条", "检查是否在超过一条边上加装饰条凑留白"),
    "fill_overlap": ("同级卡片没有互相压叠", "检查承载独立内容的同级卡片是否碰撞"),
    "nested_card_overflow": ("子卡片没有越出父卡片",
                               "检查嵌套内容卡片是否跨出父卡片边界"),
    "nested_card_padding": ("嵌套卡片留有内边距",
                              "检查子卡片与父卡片边缘是否过于贴近"),
    "text_box_sparse": ("文本框没有过大过空", "检查文字是否只占文本框很小一部分"),
    "card_content_sparse": ("卡片内容留白不过量",
                              "检查内容之间或内容末尾是否出现大块无效留白"),
    "repeated_card_align": ("对齐候选关系",
                            "规则只定位编号/标记、重复标题等候选，最终由视觉模型复核"),
    "orphan_wrap": ("没有单字孤行", "检查中文换行是否把单个字留在最后一行"),
    "tight_line_spacing": ("行距不过紧", "检查多行段落的行距是否小于 0.9 倍"),
    "card_padding": ("卡片内文字不贴边", "检查卡片内文字与色块边缘是否保留内边距"),
    "accent_consistency": ("跨页主色一致",
                           "检查各页主色是否与全篇主色一致，而不是同色相的近似色"),
    "card_text_clearance": ("卡片下方文字间距充足",
                            "检查页脚等文字与上方色块之间是否留有间距"),
    "no_placeholder_text": ("没有模板残留", "检查是否还存在“单击添加标题”等占位文字"),
    "no_empty_textbox": ("没有空文本框", "检查文本框是否都有实际内容"),
    "editable_ratio": ("内容保持可编辑", "检查页面是否被整体截图或图片替代"),
    "min_font_size": ("字号达到可读标准", "检查正文和标注是否小于最低字号"),
    "min_contrast": ("文字对比度", "检查文字与背景的明暗差是否足够"),
    "no_empty_slide": ("没有空白页", "检查每一页是否都有实际内容"),
    "table_text_overflow": ("表格文本未溢出表格框",
                            "检查单元格文字是否超出自身表格边界"),
    "mojibake": ("没有字符集乱码", "检查是否存在编码错误导致的乱码字符"),
    "nonzero_content_geometry": ("内容对象尺寸有效",
                                 "检查是否存在宽或高近乎为零的内容对象"),
    "safe_content_margins": ("内容不贴边",
                             "检查内容对象与页面边缘是否留有安全边距"),
    "content_density_balance": ("内容密度与重心均衡",
                                "检查单页内容是否过密过疏、视觉重心是否明显偏移"),
    "shapes_per_slide_max": ("单页独立对象数量适中",
                             "提示页面中独立可编辑内容对象是否明显偏多"),
    "image_aspect_ratio": ("图片比例未失真",
                           "检查图片显示比例是否偏离原图（已扣除裁剪）"),
    "image_resolution": ("图片分辨率足够",
                         "检查图片原始像素相对显示尺寸是否偏低"),
    "zh_punctuation": ("中文标点规范",
                       "检查是否误用半角标点、以及行首禁排字符"),
    "font_size_hierarchy": ("字号层级清晰",
                            "检查内容页是否用字号或字重区分标题与正文"),
    "margin_at_least": ("页边距充足", "检查内容与页面边缘的最小间距"),
    "aligned_within": ("对齐到位", "检查是否存在差一点点没对齐的元素"),
    "text_not_in_images": ("文字未被图片化", "检查正文是否被整体做成图片"),
    "slide_contains_all": ("关键词齐备", "检查指定关键词是否出现在要求的范围内"),
    "bullets_per_slide_max": ("单页要点不过多", "检查每页要点条数是否超出上限"),
    "chars_per_bullet_max": ("单条要点不过长", "检查每条要点字数是否超出上限"),
    "slide_count_between": ("页数符合要求", "检查总页数是否落在要求区间内"),
    "slide_has": ("指定页含指定元素", "检查指定页是否包含要求的图表等元素"),
    "deck_has": ("全篇含指定元素", "检查整份文件是否包含要求的元素"),
    "uses_layout": ("使用指定版式", "检查页面是否套用了要求的版式"),
    "has_speaker_notes": ("备注齐备", "检查每页演讲者备注是否达到最少字数"),
    "fonts_in_whitelist": ("字体在白名单内", "检查所用字体是否超出允许范围"),
    "colors_within_palette": ("配色在品牌色板内", "检查所用颜色是否偏离品牌色"),
}

DEFAULT_L1_LABEL = ("未命名检查", "基础质量检查")

#: checker id -> how a *failure* is named on the annotated slide.
#: when drawn on a red box, so the overlay uses this table instead.
L1_FINDING_LABELS: dict[str, str] = {
    "whitespace_service": "过分留白",
    "embedded_image_decode": "嵌入图片解码失败或显示透明棋盘格",
    "no_overflow": "文字溢出文本框",
    "text_within_card": "文字溢出卡片",
    "footer_card_boundary": "页脚切穿内容卡片",
    "within_canvas": "元素超出页面",
    "no_overlap": "文字互相遮挡",
    "no_hidden_text": "文字被完全遮挡",
    "no_visual_occlusion": "文字被图、表或色块挡住",
    "bare_wide_bar": "无字宽条凑留白",
    "edge_decor_bars": "多边贴边装饰条",
    "fill_overlap": "同级卡片互相压叠",
    "nested_card_overflow": "子卡片越出父卡片",
    "nested_card_padding": "嵌套卡片过于贴边",
    "text_box_sparse": "文本框过大过空",
    "card_content_sparse": "卡片内出现大块留白",
    "repeated_card_align": "重复对象或列表未对齐",
    "orphan_wrap": "单字孤行",
    "tight_line_spacing": "行距过紧",
    "card_padding": "卡片内文字贴边",
    "accent_consistency": "主色与全篇不一致",
    "card_text_clearance": "文字与上方卡片间距不足",
    "no_placeholder_text": "存在模板残留",
    "no_empty_textbox": "存在空文本框",
    "editable_ratio": "内容不可编辑",
    "min_font_size": "字号过小",
    "min_contrast": "文字对比度不足",
    "no_empty_slide": "存在空白页",
    "table_text_overflow": "表格文本溢出表格框",
    "mojibake": "存在字符集乱码",
    "nonzero_content_geometry": "内容对象尺寸无效",
    "safe_content_margins": "内容贴边",
    "content_density_balance": "内容密度或重心失衡",
    "shapes_per_slide_max": "单页独立对象偏多",
    "image_aspect_ratio": "图片比例失真",
    "image_resolution": "图片分辨率不足",
    "zh_punctuation": "中文标点不规范",
    "font_size_hierarchy": "字号层级不清晰",
    "margin_at_least": "页边距不足",
    "aligned_within": "对齐不到位",
    "text_not_in_images": "文字被图片化",
    "slide_contains_all": "关键词缺失",
    "bullets_per_slide_max": "单页要点过多",
    "chars_per_bullet_max": "单条要点过长",
    "slide_count_between": "页数不符合要求",
    "slide_has": "指定页缺少指定元素",
    "deck_has": "全篇缺少指定元素",
    "uses_layout": "未使用指定版式",
    "has_speaker_notes": "备注不足",
    "fonts_in_whitelist": "字体不在白名单内",
    "colors_within_palette": "配色偏离品牌色板",
}


def l1_check_label(checker: str | None) -> tuple[str, str]:
    name, purpose = L1_CHECK_LABELS.get(checker or "", DEFAULT_L1_LABEL)
    return (name if checker or name else DEFAULT_L1_LABEL[0]), purpose


def l1_check_name(checker: str | None) -> str:
    """Display name alone, falling back to the identifier when unmapped."""
    label = L1_CHECK_LABELS.get(checker or "")
    return label[0] if label else (checker or DEFAULT_L1_LABEL[0])


def l1_finding_name(checker: str | None) -> str:
    """Name a failed check as a defect, for slide overlays and legends."""
    finding = L1_FINDING_LABELS.get(checker or "")
    if finding:
        return finding
    return l1_check_name(checker)


L2_MODULE_LABELS: dict[str, str] = {
    "intent": "用户意图一致性",
    "factual": "事实正确性",
    "organization": "文字组织合理性",
}

L2_PART_LABELS: dict[str, str] = {
    "l2a": "L2a 数值与用户源匹配",
    "l2b": "L2b 论述与用户源匹配",
    "l2b_crossmodal": "L2b 跨模态内容忠实度",
    "l2c": "L2c 逐项意图实现",
    "l2d": "L2d 外部源检索核验",
    "l2e_intra": "L2e 页内文字组织",
    "l2e_cross": "L2e 跨页文字组织",
}

L2_PART_STATUS_LABELS: dict[str, str] = {
    "scored": "计分",
    "partial": "部分核验计分",
    "not_applicable": "无可判定对象",
    "not_measured": "未测",
    "stub": "未实现",
}

L2_FINDING_LABELS: dict[str, str] = {
    "intra_info_overload": "页内信息量超出该角色的合理上限",
    "intra_info_sparse": "页内信息量低于该角色的合理下限",
    "intra_repetition": "页内内容重复",
    "intra_contradiction": "页内语义矛盾",
    "cross_section_order": "章节顺序错乱",
    "cross_logic_anomaly": "页间组织逻辑异常",
    "cross_claim_conflict": "页间 claim 互斥",
    "cross_numeric_conflict": "同名指标在不同页数值打架",
    "cross_repetition": "页间内容重复",
}

L2_EXTERNAL_VERDICT_LABELS: dict[str, str] = {
    "support": "检索证据支持",
    "contradict": "检索证据反对",
    "unsupported": "声明出处不支持（计分）",
    "not_found": "检索未命中（不计分）",
}

L2_REQUEST_SOURCE_VERDICTS: dict[str, str] = {
    "source": "请求本身含成体系的事实数字，已当作源材料使用",
    "spec": "请求里的数字只描述要交付的 PPT 本身，不是可核验的世界事实",
    "thin": "请求只有零星可核验事实，样本过小",
    "none": "请求里没有可核验的事实数字",
}

L2_NOT_APPLICABLE_REASONS: dict[str, str] = {
    "deck_asserts_nothing": "deck 没有任何可判定陈述",
    "source_shares_no_subject": "源材料与 deck 无共同主题",
    "source_grounds_no_figure": "源材料未坐实 deck 中的任何数字",
    "claims_routed_to_external": "相关陈述均声明外部出处，已交由 L2d 核验",
    "request_states_nothing_checkable": "请求未提出可核验的具体要求",
    "deck_cites_no_external_fact": "用户未要求外部核验，PPT 也未声明外部出处",
    "retrieval_found_no_evidence": "检索未命中任何可比对证据",
    "deck_has_one_slide": "单页 deck 没有跨页关系",
    "deck_has_no_slide": "deck 没有任何页面",
}


def l2_module_name(module: str | None) -> str:
    return L2_MODULE_LABELS.get(module or "", module or "—")


def l2_part_name(part: str | None) -> str:
    return L2_PART_LABELS.get(part or "", part or "—")


def l2_part_status_name(status: str | None) -> str:
    return L2_PART_STATUS_LABELS.get(status or "", status or "—")


def l2_finding_name(code: str | None) -> str:
    return L2_FINDING_LABELS.get(code or "", code or "—")


def l2_external_verdict_name(verdict: str | None) -> str:
    return L2_EXTERNAL_VERDICT_LABELS.get(verdict or "", verdict or "—")


def l2_not_applicable_reason(reason: str | None) -> str:
    return L2_NOT_APPLICABLE_REASONS.get(reason or "", reason or "")


def l2_request_source_verdict_name(verdict: str | None) -> str:
    return L2_REQUEST_SOURCE_VERDICTS.get(verdict or "", verdict or "—")


# ---------------------------------------------------------------------------
# L3 rubric vocabulary. Machine ids stay English in result.json; reports
# resolve them here so a reader never has to learn the protocol names.
# ---------------------------------------------------------------------------

L3_DIM_LABELS: dict[str, str] = {
    "text": "文字",
    "image": "图像",
    "layout": "排版",
    "color": "色彩",
    "coherence": "连贯性",
    "message_clarity": "信息主旨与层级",
    "composition": "功能性版式与阅读路径",
    "visual_encoding": "视觉编码与信息承载",
    "typography": "字体系统与文本节奏",
    "production_craft": "制作完成度",
    "formal_aesthetics": "形式美与审美意图",
    "narrative": "叙事结构",
    "system_consistency": "跨页设计系统一致性",
    "visual_voice": "视觉气质与审美身份",
    "audience_goal_fit": "目标与受众适配",
    "information_hierarchy": "信息组织与内容层级",
    "composition_alignment": "构图、空间与对齐",
    "typography_readability": "文字排版与可读性",
    "visual_expression": "图片、图标与视觉表达",
    "color_perception": "配色与视觉观感",
    "style_fit": "视觉风格与主题适配",
    "template_tendency": "模板化倾向",
    "deck_information_hierarchy": "整体信息组织与内容层级",
    "deck_visual_consistency": "跨页视觉系统一致性",
    "deck_audience_fit": "整套主题与受众适配",
}

L3_ROLE_LABELS: dict[str, str] = {
    "cover": "封面",
    "agenda": "目录",
    "section": "章节页",
    "statement": "观点页",
    "explanation": "说明页",
    "data": "数据页",
    "process_structure": "流程结构页",
    "comparison": "对比页",
    "case_scene": "案例场景页",
    "closing": "收束页",
    "appendix": "附录",
}

L2_ROLE_LABELS: dict[str, str] = {
    "cover": "封面",
    "agenda": "目录",
    "section": "章节页",
    "content": "内容页",
    "data": "数据页",
    "closing": "收束页",
}

L3_STYLE_LABELS: dict[str, str] = {
    "minimal": "极简",
    "corporate": "商务",
    "editorial": "编辑",
    "data_dense": "数据密集",
    "technical": "技术",
    "academic": "学术",
    "playful": "活泼",
    "illustrative": "插画",
    "photographic": "摄影",
    "brand_led": "品牌主导",
    "luxury_or_premium": "奢华",
    "experimental": "实验",
    "neutral": "中性",
    "mixed": "混杂",
}

L3_PROFILE_LABELS: dict[str, str] = {
    "single_slide": "单页",
    "multi_slide_standard_with_explicit_context": "多页·标准·有明确上下文",
    "multi_slide_standard_without_explicit_context": "多页·标准·无明确上下文",
    "multi_slide_visual_priority_with_explicit_context": "多页·高视觉优先级·有明确上下文",
    "multi_slide_visual_priority_without_explicit_context": "多页·高视觉优先级·无明确上下文",
}

L3_REASON_LABELS: dict[str, str] = {
    "msg_unclear_takeaway": "主旨不清",
    "msg_generic_or_missing_title": "标题空泛或缺失",
    "msg_competing_points": "多个观点互相抢戏",
    "msg_redundant_detail": "细节冗余",
    "msg_weak_information_hierarchy": "信息层级偏弱",
    "comp_weak_focal_path": "焦点或阅读路径弱",
    "comp_poor_grouping": "分组不清",
    "comp_spacing_rhythm": "间距节奏差",
    "comp_density_imbalance": "疏密失衡",
    "comp_unstable_balance": "重心不稳",
    "viz_missing_when_required": "该有的可视化缺失",
    "viz_wrong_form_for_relation": "图形形式与关系不匹配",
    "viz_mapping_ambiguous": "视觉映射含义不清",
    "viz_mapping_incorrect": "视觉映射错误",
    "viz_decorative_only": "视觉仅作装饰",
    "viz_weak_semantic_mapping": "语义映射弱",
    "viz_weak_annotation": "标注不足",
    "viz_visibly_misleading": "视觉编码明显误导",
    "type_weak_hierarchy": "字体层级弱",
    "type_inconsistent_emphasis": "强调方式不一致",
    "type_too_many_styles": "文字样式过多",
    "type_poor_line_length_or_breaks": "行长或断行差",
    "type_poor_text_rhythm": "文本节奏差",
    "craft_media_low_quality": "素材清晰度差",
    "craft_bad_crop_or_distortion": "裁切或变形差",
    "craft_icon_or_illustration_mismatch": "图标/插画风格不统一",
    "craft_inconsistent_strokes_corners_or_effects": "描边圆角或效果不统一",
    "craft_asset_integration_rough": "素材融合粗糙",
    "craft_unfinished_micro_details": "微观细节未完成",
    "aest_pos_deliberate_restraint": "克制有意图",
    "aest_pos_strong_proportion": "比例关系有力",
    "aest_pos_rhythmic_repetition": "重复形成节奏",
    "aest_pos_effective_visual_tension": "对比张力有效",
    "aest_pos_unified_variety": "统一中有变化",
    "aest_pos_expressive_negative_space": "留白成为形式",
    "aest_pos_memorable_visual_motif": "视觉母题有记忆点",
    "aest_pos_resolved_color_relationship": "色彩关系成立",
    "aest_neg_arbitrary_decoration": "装饰随意",
    "aest_neg_awkward_proportion": "比例生硬",
    "aest_neg_flat_monotony": "形式单调",
    "aest_neg_visual_noise": "视觉噪音",
    "aest_neg_style_collision": "风格互相冲突",
    "aest_neg_unresolved_visual_tension": "对比未解决",
    "aest_neg_generic_template_dependence": "依赖通用模板",
    "aest_neg_unresolved_color_relationship": "色彩关系未解决",
    "story_weak_opening": "开场弱",
    "story_missing_progression": "缺少递进",
    "story_repetition_or_gap": "重复或缺口",
    "story_abrupt_transition": "过渡突兀",
    "story_weak_closure_or_ask": "收束或行动号召弱",
    "system_grid_drift": "网格漂移",
    "system_typography_drift": "字体系统漂移",
    "system_palette_drift": "色板漂移",
    "system_component_drift": "组件漂移",
    "system_mixed_visual_language": "混用多套视觉语言",
    "voice_pos_clear_identity": "气质可识别",
    "voice_pos_purposeful_section_variation": "章节变化有目的",
    "voice_pos_cohesive_media_language": "媒介语言统一",
    "voice_pos_memorable_system_motif": "系统母题有记忆点",
    "voice_pos_tone_sustained_across_deck": "语气贯穿整套",
    "voice_neg_generic_identity": "气质普通",
    "voice_neg_competing_tones": "多种语气互相竞争",
    "voice_neg_random_section_variation": "章节变化随意",
    "voice_neg_media_language_fragmentation": "媒介语言碎裂",
    "voice_neg_identity_absent": "没有视觉身份",
    "fit_wrong_depth": "信息深度不匹配",
    "fit_wrong_tone": "语气不匹配",
    "fit_visual_tone_mismatch": "视觉语气不匹配",
    "fit_missing_decision_information": "缺少决策信息",
    "fit_unclear_call_to_action": "行动号召不清",
    "fit_mismatch_with_stated_goal": "与既定目标不符",
    "info_redundant_title": "同页标题冗余重复",
    "info_content_repetition": "内容重复或结构雷同",
    "info_logic_anomaly": "内容组织与逻辑异常",
    "info_pos_structure_reveals_content": "结构本身解读了内容",
    "comp_container_padding": "容器内边距不合理",
    "comp_whitespace": "留白异常",
    "comp_layout_chaos": "排版混乱",
    "comp_element_alignment": "元素对齐问题",
    "comp_numbering_alignment": "编号与内容未对齐",
    "comp_ordered_marker_alignment": "有序编号与正文未对齐",
    "comp_unordered_marker_alignment": "无序标记与正文未对齐",
    "comp_repeated_title_alignment": "重复卡片标题未对齐",
    "comp_pos_expressive_space": "空间关系构成表达",
    "type_low_legibility": "文字自身可读性不足",
    "type_background_interference": "背景干扰文字识别",
    "type_pos_expressive_type_system": "字体系统有表达力",
    "viz_image_misuse": "图片使用不当",
    "viz_icon_quality": "图标设计质量不足",
    "viz_decoration_interference": "装饰与背景素材干扰",
    "viz_pos_carries_meaning": "图像承担了表达",
    "color_palette_incoherent": "配色体系不协调",
    "color_intensity_misuse": "颜色强度或透明度不当",
    "color_poor_texture": "整体视觉质感差",
    "color_pos_resolved_relationship": "色彩关系成立",
    "style_slide_semantic_mismatch": "单页风格与内容语义不匹配",
    "style_pos_reinforces_content": "风格强化了内容语气",
    "tmpl_generic_template": "模板化倾向",
    "tmpl_decorative_defaultness": "装饰默认化",
    "tmpl_pos_content_shaped_layout": "版面由内容决定",
    "deck_content_repetition": "跨页内容重复或结构雷同",
    "deck_logic_anomaly": "整体组织与逻辑异常",
    "deck_pos_designed_progression": "推进关系是设计过的",
    "deck_style_inconsistency": "跨页视觉风格不一致（旧版）",
    "deck_media_language_drift": "图片、插画或图标语言漂移",
    "deck_section_style_break": "前后章节风格割裂",
    "deck_boundary_page_disconnect": "首尾页与正文视觉脱节",
    "deck_palette_drift": "跨页色板漂移",
    "deck_luminance_drift": "背景明度无目的跳变",
    "deck_system_drift": "设计系统漂移",
    "deck_system_fragmentation": "多套视觉系统拼接",
    "deck_pos_recognizable_identity": "视觉系统有识别度",
    "deck_theme_audience_mismatch": "整套主题/风格与受众不匹配",
    "deck_missing_decision_information": "缺少决策信息",
    "deck_pos_fits_stated_goal": "与声明目标相称",
}


def l3_dim_name(dim_id: str | None) -> str:
    return L3_DIM_LABELS.get(dim_id or "", dim_id or "未命名维度")


def l3_role_name(role: str | None) -> str:
    return L3_ROLE_LABELS.get(role or "", role or "—")


def l2_role_name(role: str | None) -> str:
    return L2_ROLE_LABELS.get(role or "", role or "—")


def l3_style_tag(tag: str | None) -> str:
    return L3_STYLE_LABELS.get(tag or "", tag or "")


def l3_style_tags(tags) -> str:
    return " / ".join(l3_style_tag(tag) for tag in (tags or []) if tag) or "—"


def l3_profile_name(name: str | None) -> str:
    return L3_PROFILE_LABELS.get(name or "", name or "—")


def l3_reason_code(code: str | None) -> str:
    return L3_REASON_LABELS.get(code or "", code or "")


def l3_reason_codes(codes) -> str:
    return "、".join(l3_reason_code(code) for code in (codes or []) if code)


WHITESPACE_REASON_LABELS = {
    "NONE": "无过分留白",
    "UNDERFILLED_CONTAINER": "容器未填满",
    "GLOBAL_IMBALANCE": "全局失衡",
    "TOP_VOID": "顶部空洞",
    "BOTTOM_VOID": "底部空洞",
    "COLUMN_MISMATCH": "栏间不齐",
    "CONTENT_TRUNCATION": "内容截断",
    "INTENTIONAL_SPARSE": "有意留白",
    "AMBIGUOUS_CONTAINER": "容器模糊",
    "DECORATIVE_LAYOUT": "装饰性版式",
    "RENDER_QUALITY": "渲染质量",
}

WHITESPACE_PAGE_TYPE_LABELS = {
    "COVER": "封面",
    "SECTION": "章节页",
    "SINGLE_COLUMN": "单栏",
    "TWO_COLUMN": "双栏",
    "CARD_GRID": "卡片网格",
    "CHART_OR_DIAGRAM": "图/表",
    "FULL_BLEED": "满版",
    "OTHER": "其他",
}

WHITESPACE_LABEL_TEXT = {
    "NORMAL": "正常",
    "ISSUE": "过分留白",
    "UNCERTAIN": "不确定",
}


def whitespace_reason_name(code: str | None) -> str:
    return WHITESPACE_REASON_LABELS.get(code or "", code or "—")


def whitespace_page_type_name(page_type: str | None) -> str:
    return WHITESPACE_PAGE_TYPE_LABELS.get(page_type or "", page_type or "—")


def whitespace_label_name(label: str | None) -> str:
    return WHITESPACE_LABEL_TEXT.get(label or "", label or "—")


def dedup_note(ev: dict | None) -> str:
    """Explain a score lifted by L1 deduplication."""
    info = (ev or {}).get("deduplication")
    if not info:
        return ""
    dup = len(info.get("duplicate_shapes") or [])
    uniq = len(info.get("unique_shapes") or [])
    if not dup:
        return ""
    if not uniq:
        return f"{dup} 处与同族中更重的一项落在同一批对象上，扣分已并入该项"
    return (f"{dup} 处与同族中更重的一项重合，扣分已并入该项；"
            f"本项只对其余 {uniq} 处计分")
