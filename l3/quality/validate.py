"""Zero-annotation validation for L3.

Four checks, in descending order of information value:

1. Pairwise discrimination against synthetic degradations. The ordering is
   constructed, so no human labels it. Target: >= 0.85 pairwise accuracy.
2. Self-consistency: the same decks scored three times, standard deviation of
   the headline number. Target: <= 2 points on the 0-100 scale.
3. Cross-model agreement: Spearman between two judges. Not a correctness measure
   but an upper bound on credibility - if two capable models disagree, neither
   score means much. Target: >= 0.6.
4. Anchor self-evaluation: feed the rubric's own anchor images back to the judge.
   Near-free coarse calibration. Target: the 5-point anchor scores >= 4.3, the
   1-point anchor <= 1.8.

What these cannot do, stated plainly because the report must repeat it: none of
them validates *calibration*. A judge that rates every deck 1.5 points too
generously passes all four. Until a human alignment study exists, the total is
usable for ranking models against each other and not for claiming a deck is
"85-point quality".
"""

from __future__ import annotations

import os
import statistics
from dataclasses import dataclass, field
from typing import Callable

from .degrade import DEGRADATIONS, build_suite
from .judge import L3Result
from .rubric import Rubric

# Thresholds from the design (§9). Data, so a report can show target vs actual.
TARGET_PAIRWISE_ACCURACY = 0.85
TARGET_SELF_CONSISTENCY_SD = 2.0
TARGET_CROSS_MODEL_RHO = 0.6
TARGET_ANCHOR_HIGH = 4.3
TARGET_ANCHOR_LOW = 1.8

# A deck scored by `Scorer(pptx_path, seed)`. The caller supplies extraction,
# rendering and judging; this module only compares the numbers that come back.
Scorer = Callable[[str, int], L3Result]


def _headline(result: L3Result) -> float | None:
    """The 0-100 number the checks operate on, mapped from the rubric scale."""
    if result.weighted_5 is None or result.rubric is None:
        return None
    lo, hi = result.rubric.lo, result.rubric.hi
    return (result.weighted_5 - lo) / (hi - lo) * 100.0


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Rank correlation with tie-averaged ranks. Hand-rolled to avoid pulling in
    scipy for one formula."""
    if len(xs) != len(ys) or len(xs) < 3:
        return None

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                out[order[k]] = avg
            i = j + 1
        return out

    rx, ry = ranks(xs), ranks(ys)
    n = len(xs)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return None if den == 0 else num / den


@dataclass
class CheckOutcome:
    name: str
    passed: bool | None = None
    value: float | None = None
    target: float | None = None
    detail: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"check": self.name, "passed": self.passed,
                "value": None if self.value is None else round(self.value, 4),
                "target": self.target, "detail": self.detail, "notes": self.notes}


@dataclass
class ValidationReport:
    rubric: Rubric | None = None
    model: str | None = None
    checks: list[CheckOutcome] = field(default_factory=list)

    @property
    def l3_validated(self) -> bool:
        """Always False. These checks establish discrimination and stability, not
        agreement with human judgement, and `l3_validated` means the latter."""
        return False

    def to_dict(self) -> dict:
        return {
            "rubric": None if self.rubric is None else self.rubric.to_dict(),
            "model": self.model,
            "l3_validated": self.l3_validated,
            "l3_validated_note": (
                "零标注套件只能证明区分力与稳定性，不能证明标定。"
                "即使四项全过，若模型系统性虚高，绝对分值仍不可采信；"
                "人工对齐研究是唯一能给出 l3_validated=true 的途径"),
            "checks": [c.to_dict() for c in self.checks],
        }


# --------------------------------------------------------------------------- #
# 1. pairwise discrimination
# --------------------------------------------------------------------------- #

def pairwise_discrimination(decks: list[str], scorer: Scorer, work_dir: str, *,
                            degradations: list[str] | None = None,
                            seed: int = 1) -> CheckOutcome:
    out = CheckOutcome("pairwise_discrimination", target=TARGET_PAIRWISE_ACCURACY)
    correct = total = 0

    for deck in decks:
        base = scorer(deck, seed)
        base_score = _headline(base)
        if base_score is None:
            out.notes.append(f"{os.path.basename(deck)} 原版未获有效评分"
                             f"（{base.unavailable_reason}），该 deck 已跳过")
            continue

        variants = build_suite(deck, os.path.join(work_dir, "variants"),
                               names=degradations, seed=seed)
        for record in variants:
            name = record["degradation"]
            if "error" in record:
                out.notes.append(f"{name} 生成失败: {record['error']}")
                continue
            worse = scorer(record["output"], seed)
            worse_score = _headline(worse)
            if worse_score is None:
                out.notes.append(f"{os.path.basename(record['output'])} "
                                 f"未获有效评分，该对已跳过")
                continue

            total += 1
            ok = base_score > worse_score
            correct += int(ok)
            targets = DEGRADATIONS[name].targets
            # Did the judge lose points on the dimension the operator attacked?
            # A pair ordered correctly for the wrong reason is worth knowing
            # about: it suggests the rubric's dimensions are not separating.
            drops = {d: round(base.dimensions.get(d, 0) - worse.dimensions.get(d, 0), 3)
                     for d in base.dimensions}
            hit = any(drops.get(t, 0) > 0 for t in targets)
            out.detail.append({
                "deck": os.path.basename(deck), "degradation": name,
                "original_100": round(base_score, 2),
                "degraded_100": round(worse_score, 2),
                "ordered_correctly": ok,
                "expected_dimensions": list(targets),
                "dimension_drops": drops,
                "dropped_on_expected_dimension": hit,
            })

    if total:
        out.value = correct / total
        out.passed = out.value >= TARGET_PAIRWISE_ACCURACY
        out.notes.append(f"{correct}/{total} 对排序正确")
        mis = [d for d in out.detail if d["ordered_correctly"]
               and not d["dropped_on_expected_dimension"]]
        if mis:
            out.notes.append(
                f"{len(mis)}/{correct} 对总分排序正确，但扣分未落在预期维度上"
                f"（{sorted({d['degradation'] for d in mis})}），"
                f"提示 rubric 维度之间区分不足：排序对了，理由却不对")
    else:
        out.notes.append("没有可比较的对，检查未执行")
    return out


# --------------------------------------------------------------------------- #
# 2. self-consistency
# --------------------------------------------------------------------------- #

def self_consistency(decks: list[str], scorer: Scorer, *,
                     runs: int = 3) -> CheckOutcome:
    out = CheckOutcome("self_consistency", target=TARGET_SELF_CONSISTENCY_SD)
    sds: list[float] = []
    for deck in decks:
        # Distinct seeds, otherwise identical requests are served from the
        # response cache and the measured spread is zero by construction.
        scores = [s for s in (_headline(scorer(deck, 100 + i)) for i in range(runs))
                  if s is not None]
        if len(scores) < 2:
            out.notes.append(f"{os.path.basename(deck)} 有效轮次不足，已跳过")
            continue
        sd = statistics.stdev(scores)
        sds.append(sd)
        out.detail.append({"deck": os.path.basename(deck),
                           "scores_100": [round(s, 2) for s in scores],
                           "sd": round(sd, 3)})
    if sds:
        out.value = max(sds)
        out.passed = out.value <= TARGET_SELF_CONSISTENCY_SD
        out.notes.append(f"取最差 deck 的标准差；均值 {statistics.fmean(sds):.2f}")
    return out


# --------------------------------------------------------------------------- #
# 3. cross-model agreement
# --------------------------------------------------------------------------- #

def cross_model(decks: list[str], scorer_a: Scorer, scorer_b: Scorer, *,
                seed: int = 1) -> CheckOutcome:
    out = CheckOutcome("cross_model_agreement", target=TARGET_CROSS_MODEL_RHO)
    xs, ys = [], []
    for deck in decks:
        a, b = _headline(scorer_a(deck, seed)), _headline(scorer_b(deck, seed))
        if a is None or b is None:
            out.notes.append(f"{os.path.basename(deck)} 有一方未获评分，已跳过")
            continue
        xs.append(a)
        ys.append(b)
        out.detail.append({"deck": os.path.basename(deck),
                           "model_a_100": round(a, 2), "model_b_100": round(b, 2)})
    rho = spearman(xs, ys)
    if rho is None:
        out.notes.append(f"样本量 {len(xs)} 不足 3，无法计算 Spearman")
        return out
    out.value = rho
    out.passed = rho >= TARGET_CROSS_MODEL_RHO
    # Systematic offset is invisible to a rank correlation and worth reporting
    # alongside it, since it is exactly what human alignment would catch.
    out.notes.append(f"两模型均分差 {statistics.fmean(xs) - statistics.fmean(ys):+.2f} "
                     f"分；Spearman 对这种系统性偏移不敏感")
    return out


# --------------------------------------------------------------------------- #
# 4. anchor self-evaluation
# --------------------------------------------------------------------------- #

def anchor_self_eval(rubric: Rubric, anchor_scorer: Callable[[str, str], float | None]
                     ) -> CheckOutcome:
    """`anchor_scorer(dimension_id, image_path) -> score` on the rubric scale."""
    out = CheckOutcome("anchor_self_eval")
    checked = 0
    failures = 0
    for dim in rubric.dimensions:
        for band, path in sorted(dim.anchors.items()):
            score = anchor_scorer(dim.id, path)
            if score is None:
                out.notes.append(f"{dim.id} band {band} 锚点评分失败")
                continue
            checked += 1
            if band >= rubric.hi:
                ok = score >= TARGET_ANCHOR_HIGH
            elif band <= rubric.lo:
                ok = score <= TARGET_ANCHOR_LOW
            else:
                ok = abs(score - band) <= 1.0
            failures += int(not ok)
            out.detail.append({"dimension": dim.id, "band": band,
                               "score": round(score, 2), "as_expected": ok,
                               "anchor": os.path.basename(path)})
    if not checked:
        out.notes.append("未找到可评分的锚点图，本项未执行。请检查 rubric 的锚点配置和图片路径。")
        return out
    out.value = (checked - failures) / checked
    out.passed = failures == 0
    out.notes.append(f"{checked - failures}/{checked} 个锚点落在预期档位")
    return out


# --------------------------------------------------------------------------- #
# driver
# --------------------------------------------------------------------------- #

def validate_l3(decks: list[str], scorer: Scorer, rubric: Rubric, work_dir: str, *,
                model: str | None = None,
                runs: int = 3,
                degradations: list[str] | None = None,
                scorer_b: Scorer | None = None,
                anchor_scorer: Callable[[str, str], float | None] | None = None,
                ) -> ValidationReport:
    report = ValidationReport(rubric=rubric, model=model)
    report.checks.append(
        pairwise_discrimination(decks, scorer, work_dir,
                                degradations=degradations))
    report.checks.append(self_consistency(decks, scorer, runs=runs))
    if scorer_b is not None:
        report.checks.append(cross_model(decks, scorer, scorer_b))
    if anchor_scorer is not None:
        report.checks.append(anchor_self_eval(rubric, anchor_scorer))
    return report
