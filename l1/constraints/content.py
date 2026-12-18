"""Content checkers: placeholder residue, keyword coverage, length control."""

from __future__ import annotations

import re

from core.extract.state import PLACEHOLDER_PATTERNS
from core.checks import CheckResult, checker, fail, ok, partial

CAT = "content"

_STRUCTURED_PLACEHOLDER_RE = re.compile(
    r"[\[【]\s*[^]\】]{0,40}"
    r"(?:请填写|待填写|团队|部门|姓名|项目[ABCDX]?名称|项目定位|"
    r"核心指标|目标|数值|日期|YYYY|MM|DD|X{1,4})"
    r"[^]\】]{0,40}\s*[\]】]",
    re.IGNORECASE,
)
_BARE_X_PLACEHOLDER_RE = re.compile(
    r"(?<![A-Za-z])\+?X{2,}(?:\.\d+)?%?(?![A-Za-z])",
    re.IGNORECASE,
)
_DEBUG_TITLE_RE = re.compile(r"^\s*(?:shapes?|slides?|slide\s*count)\s*:\s*\d+\s*$",
                             re.IGNORECASE)
# All three cues must sit in one frame, and the rest of the page must be near
_FALLBACK_SELF_RE = re.compile(r"本页|此页|该页|this\s+(?:slide|page)", re.IGNORECASE)
_FALLBACK_FAIL_RE = re.compile(
    r"安全版式|兜底|降级|未通过|失败|fallback|failed|replaced", re.IGNORECASE)
_FALLBACK_PIPELINE_RE = re.compile(
    r"生成|编译|渲染|校验|脚本|generat|render|compil|validat", re.IGNORECASE)
FALLBACK_MAX_OTHER_CHARS = 40


def generation_fallback_slides(state: dict) -> dict[int, str]:
    """Slides the generator replaced with a failure notice, by slide index."""
    found: dict[int, str] = {}
    for slide in state.get("slides") or []:
        texts = [(sp.get("text") or "").strip() for sp in slide.get("shapes") or []]
        texts = [text for text in texts if text]
        for text in texts:
            if not (_FALLBACK_SELF_RE.search(text) and _FALLBACK_FAIL_RE.search(text)
                    and _FALLBACK_PIPELINE_RE.search(text)):
                continue
            other = sum(len(re.sub(r"\s+", "", item)) for item in texts if item is not text)
            if other <= FALLBACK_MAX_OTHER_CHARS:
                found[int(slide["slide_index"])] = text[:120]
                break
    return found


@checker("no_placeholder_text", category=CAT, default_level="blocker", default_weight=2.0)
def no_placeholder_text(state: dict, extra_patterns: tuple = ()) -> CheckResult:
    """Catch unfilled template prompts such as "click to add title".

    Two very different things used to be charged here, and only one of them is
    task-independent.

    *Authoring-tool residue* - PowerPoint's own "Click to add title", `lorem
    ipsum`, a debug title like `Shapes: 10` - means the agent never touched the
    frame. No deck wants it, not even a deck whose purpose is to be a template:
    a template author writes their own instruction text. This is scored.

    *Data slots* - `XX%`, `[Enter a team name]` - are a deliberate device whenever
    the deck is meant to be filled in per audience. On the corpus this check
    fired on exactly one deck, and that deck annotated its own slots in plain
    text ("Replace figures with approved school data"). Charging it was wrong, and charging it
    a flat 0.0 cost that deck 8.85 CSR points off two shapes out of 87. These
    are now reported and not scored.

    The remaining deduction is proportional to the deck, like every other
    content check: one stale frame in eighty is not the same defect as eighty.
    """
    patterns = tuple(p.lower() for p in PLACEHOLDER_PATTERNS) + tuple(
        str(p).lower() for p in extra_patterns)
    candidates: list[dict] = []
    data_slots: list[dict] = []
    texted = 0
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            text = (sp.get("text") or "").strip()
            if not text:
                continue
            texted += 1
            low = text.lower()
            structured = _STRUCTURED_PLACEHOLDER_RE.search(text)
            bare_x = _BARE_X_PLACEHOLDER_RE.search(text)
            if structured or bare_x:
                match = structured or bare_x
                data_slots.append({
                    "slide": slide["slide_index"], "shape": sp["id"],
                    "pattern": "data_slot",
                    "matched": match.group(0),
                    "text": text[:80],
                })
                continue
            if _DEBUG_TITLE_RE.match(text):
                candidates.append({
                    "slide": slide["slide_index"], "shape": sp["id"],
                    "pattern": "debug_title", "text": text[:80],
                })
                continue
            for pat in patterns:
                if pat in low:
                    candidates.append({"slide": slide["slide_index"], "shape": sp["id"],
                                       "pattern": pat, "text": text[:80]})
                    break

    offenders = candidates

    slot_note = (f"；另有 {len(data_slots)} 处待填数据位（如 "
                 f"{data_slots[0]['matched']}），只提示不计分"
                 if data_slots else "")
    evidence = {"data_slots": data_slots[:20], "note": None,
                "scored_candidates": len(candidates),
                "data_slot_count": len(data_slots)}

    fallback = generation_fallback_slides(state)
    if fallback:
        evidence["fallback_slides"] = [
            {"slide": index, "text": text} for index, text in sorted(fallback.items())]
        evidence["offenders"] = (evidence["fallback_slides"] + offenders)[:20]
        object_score = 1.0 - len(offenders) / max(1, texted)
        page_score = 1.0 - len(fallback) / max(1, len(state["slides"]))
        pages = "、".join(str(index + 1) for index in sorted(fallback))
        return partial("no_placeholder_text", min(object_score, page_score),
                       f"第 {pages} 页被生成流程替换为兜底说明，整页没有交付内容"
                       + slot_note, evidence)

    if not offenders:
        return ok("no_placeholder_text", "未发现模板残留文字" + slot_note, evidence)

    evidence["offenders"] = offenders[:20]
    score = 1.0 - len(offenders) / max(1, texted)
    return partial("no_placeholder_text", score,
                   f"{len(offenders)}/{texted} 个对象仍残留创作工具占位文字"
                   + slot_note, evidence)


@checker("no_empty_textbox", category=CAT, default_level="must", default_weight=1.0)
def no_empty_textbox(state: dict) -> CheckResult:
    """Empty text frames are leftovers from generation, not layout devices."""
    offenders = []
    total = 0
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            if sp["type"] not in ("textbox", "placeholder"):
                continue
            if not sp.get("paragraphs"):
                continue
            total += 1
            if not (sp.get("text") or "").strip():
                offenders.append({"slide": slide["slide_index"], "shape": sp["id"],
                                  "bbox": [round(v, 3) for v in sp["bbox"]]})
    if not total:
        return ok("no_empty_textbox", "无文本框")
    if not offenders:
        return ok("no_empty_textbox", f"{total} 个文本框均有实际内容")
    score = 1.0 - len(offenders) / total
    return partial("no_empty_textbox", score,
                   f"{len(offenders)}/{total} 个文本框为空",
                   {"offenders": offenders[:20]})


@checker("slide_contains_all", category=CAT, default_level="should", default_weight=2.0)
def slide_contains_all(state: dict, keywords: tuple = (),
                       slide: int | None = None) -> CheckResult:
    """Required keywords must appear, on a given slide or anywhere in the deck."""
    keywords = [str(k) for k in keywords]
    if not keywords:
        return ok("slide_contains_all", "未声明关键词")

    def text_of(sl) -> str:
        parts = [(sp.get("text") or "") for sp in sl["shapes"]]
        for sp in sl["shapes"]:
            if sp["type"] == "table":
                for row in sp.get("table", {}).get("cells", []):
                    parts.extend(c.get("text", "") for c in row)
        return "\n".join(parts)

    if slide is None:
        haystack = "\n".join(text_of(sl) for sl in state["slides"])
        scope = "deck"
        scope_label = "全篇"
    else:
        if slide < 0 or slide >= len(state["slides"]):
            return fail("slide_contains_all", f"第 {slide} 页不存在",
                        {"slide_count": len(state["slides"])})
        haystack = text_of(state["slides"][slide])
        scope = f"slide {slide}"
        scope_label = f"第 {slide} 页"

    found = [k for k in keywords if k in haystack]
    missing = [k for k in keywords if k not in found]
    score = len(found) / len(keywords)
    msg = f"{scope_label}命中 {len(found)}/{len(keywords)} 个关键词"
    if missing:
        return partial("slide_contains_all", score, msg,
                       {"missing": missing, "found": found, "scope": scope})
    return ok("slide_contains_all", msg, {"found": found, "scope": scope})


@checker("bullets_per_slide_max", category=CAT, default_level="should", default_weight=1.0)
def bullets_per_slide_max(state: dict, n: int = 6) -> CheckResult:
    """Cap bullet count per slide; density is a readability constraint."""
    offenders = []
    for slide in state["slides"]:
        count = 0
        for sp in slide["shapes"]:
            if sp["role"] in ("title", "subtitle"):
                continue
            for para in sp.get("paragraphs") or []:
                if (para.get("text") or "").strip():
                    count += 1
        if count > n:
            offenders.append({"slide": slide["slide_index"], "bullets": count, "max": n})
    total = len(state["slides"])
    if not offenders:
        return ok("bullets_per_slide_max", f"全部 {total} 页要点数均不超过 {n} 条")
    score = 1.0 - len(offenders) / total
    return partial("bullets_per_slide_max", score,
                   f"{len(offenders)}/{total} 页要点数超过 {n} 条",
                   {"offenders": offenders})


@checker("chars_per_bullet_max", category=CAT, default_level="should", default_weight=1.0)
def chars_per_bullet_max(state: dict, n: int = 40) -> CheckResult:
    """Cap characters per bullet; long bullets are prose in disguise."""
    offenders = []
    total = 0
    for slide in state["slides"]:
        for sp in slide["shapes"]:
            if sp["role"] in ("title", "subtitle"):
                continue
            for para in sp.get("paragraphs") or []:
                text = (para.get("text") or "").strip()
                if not text:
                    continue
                total += 1
                if len(text) > n:
                    offenders.append({"slide": slide["slide_index"], "shape": sp["id"],
                                      "chars": len(text), "text": text[:60]})
    if not total:
        return ok("chars_per_bullet_max", "无要点需要检查")
    if not offenders:
        return ok("chars_per_bullet_max", f"{total} 条要点字数均不超过 {n} 字")
    score = 1.0 - len(offenders) / total
    return partial("chars_per_bullet_max", score,
                   f"{len(offenders)}/{total} 条要点字数超过 {n} 字",
                   {"offenders": offenders[:20]})
