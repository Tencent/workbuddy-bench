"""Structure checkers: pure assertions over the shape inventory.

These are the easiest to write and the most stable, so they are worth exhausting
before reaching for anything model-based.
"""

from __future__ import annotations

from core.checks import CheckResult, checker, fail, na, ok, partial

CAT = "structure"

KIND_ALIASES = {
    "chart": ("chart",),
    "table": ("table",),
    "image": ("picture",),
    "picture": ("picture",),
    "text": ("textbox", "placeholder"),
    "title": ("title",),
}


@checker("no_empty_slide", category=CAT, default_level="gate", default_weight=1.0)
def no_empty_slide(state: dict, escalate_share: float = 0.25) -> CheckResult:
    """Every slide must carry something a reader can consume.

    Two stages, for the same reason `editable_ratio` has them: a page that was
    left blank is content that was promised and not delivered, but one stray
    empty page at the end of a twenty-page deck is a different event from a
    deck that is mostly empty. The deduction is continuous in the share of
    blank pages; the veto waits until `escalate_share` of the deck is blank,
    at which point the missing content is the deck's defining property rather
    than a loose end.
    """
    empties = []
    for slide in state["slides"]:
        has_text = any((sp.get("text") or "").strip() for sp in slide["shapes"])
        has_visual = any(sp["type"] in ("chart", "table", "picture")
                         for sp in slide["shapes"])
        if not has_text and not has_visual:
            empties.append(slide["slide_index"])
    total = len(state["slides"])
    if not empties:
        return ok("no_empty_slide", f"全部 {total} 页均有实际内容")
    share = len(empties) / total
    result = partial("no_empty_slide", 1.0 - share,
                     f"{len(empties)}/{total} 页为空白页",
                     {"empty_slides": empties,
                      "empty_share": round(share, 3),
                      "escalate_share": escalate_share})
    if share >= escalate_share:
        result.escalate = True
        result.evidence["content_loss"] = True
        result.escalate_reason = f"{share:.0%} 的页面没有任何内容"
    return result


@checker("slide_count_between", category=CAT, default_level="must", default_weight=2.0)
def slide_count_between(state: dict, min: int = 1, max: int = 999) -> CheckResult:
    """Deck length must fall inside the requested range.

    The parameters are named `min`/`max` because that is the vocabulary task files
    use, so the builtins are rebound to locals here rather than called.
    """
    lo, hi = int(min), int(max)
    n = state["deck"]["slide_count"]
    if lo <= n <= hi:
        return ok("slide_count_between", f"共 {n} 页，落在 [{lo}, {hi}] 区间内")
    # Partial credit by distance: 9 slides against a target of 8-12 is a very
    # different outcome from 2, and a binary result would hide that.
    span = hi - lo if hi > lo else 1
    dist = (lo - n) if n < lo else (n - hi)
    score = 1.0 - dist / span
    score = 0.0 if score < 0.0 else score
    return partial("slide_count_between", score,
                   f"共 {n} 页，超出 [{lo}, {hi}] 区间",
                   {"actual": n, "min": lo, "max": hi}, pass_at=1.0)


@checker("slide_has", category=CAT, default_level="must", default_weight=2.0)
def slide_has(state: dict, index: int = 0, kind: str = "chart",
              count: int = 1) -> CheckResult:
    """A specific slide must contain at least `count` objects of `kind`."""
    kinds = KIND_ALIASES.get(str(kind).lower(), (str(kind).lower(),))
    if index < 0 or index >= len(state["slides"]):
        return fail("slide_has", f"第 {index} 页不存在",
                    {"slide_count": len(state["slides"])})
    slide = state["slides"][index]
    if "title" in kinds:
        found = sum(1 for sp in slide["shapes"] if sp["role"] == "title"
                    and (sp.get("text") or "").strip())
    else:
        found = sum(1 for sp in slide["shapes"] if sp["type"] in kinds)
    if found >= count:
        return ok("slide_has", f"第 {index} 页含 {found} 个 {kind}")
    score = found / count if count else 0.0
    return partial("slide_has", score,
                   f"第 {index} 页含 {found} 个 {kind}，要求 {count} 个",
                   {"found": found, "expected": count, "kind": kind})


@checker("deck_has", category=CAT, default_level="should", default_weight=1.0)
def deck_has(state: dict, kind: str = "chart", count: int = 1) -> CheckResult:
    """The deck as a whole must contain at least `count` objects of `kind`."""
    kinds = KIND_ALIASES.get(str(kind).lower(), (str(kind).lower(),))
    found = sum(1 for sl in state["slides"] for sp in sl["shapes"]
                if sp["type"] in kinds)
    if found >= count:
        return ok("deck_has", f"全篇含 {found} 个 {kind}")
    score = found / count if count else 0.0
    return partial("deck_has", score, f"全篇含 {found} 个 {kind}，要求 {count} 个",
                   {"found": found, "expected": count})


@checker("uses_layout", category=CAT, default_level="should", default_weight=1.0)
def uses_layout(state: dict, name: str = "", slides: tuple = ()) -> CheckResult:
    """Declared slides must use a specific layout."""
    if not name:
        return na("uses_layout", "未声明版式")
    targets = list(slides) if slides else [sl["slide_index"] for sl in state["slides"]]
    bad = []
    for idx in targets:
        if idx < 0 or idx >= len(state["slides"]):
            bad.append({"slide": idx, "layout": None, "reason": "missing slide"})
            continue
        actual = state["slides"][idx].get("layout")
        if (actual or "").strip().lower() != name.strip().lower():
            bad.append({"slide": idx, "layout": actual})
    if not bad:
        return ok("uses_layout", f"{len(targets)} 页均使用版式“{name}”")
    score = 1.0 - len(bad) / len(targets)
    return partial("uses_layout", score,
                   f"{len(bad)}/{len(targets)} 页未使用版式“{name}”",
                   {"offenders": bad[:20], "expected": name})


@checker("has_speaker_notes", category=CAT, default_level="should", default_weight=1.0)
def has_speaker_notes(state: dict, min_chars: int = 20,
                      scope: str = "all_slides") -> CheckResult:
    """Slides should carry speaker notes of a minimum length."""
    short = []
    total = 0
    for slide in state["slides"]:
        total += 1
        notes = (slide.get("notes") or "").strip()
        if len(notes) < min_chars:
            short.append({"slide": slide["slide_index"], "chars": len(notes)})
    if not total:
        return na("has_speaker_notes", "无页面")
    if not short:
        return ok("has_speaker_notes", f"全部 {total} 页备注均不少于 {min_chars} 字")
    score = 1.0 - len(short) / total
    return partial("has_speaker_notes", score,
                   f"{len(short)}/{total} 页备注少于 {min_chars} 字",
                   {"offenders": short[:20]})
