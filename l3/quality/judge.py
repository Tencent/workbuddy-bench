"""L3: VLM perception scoring against a rubric.

Design commitments that are load-bearing rather than stylistic:

Rendered pixels only. L3 judges what a viewer sees. Scoring XML would make this
layer an expensive duplicate of L1, and a deck that renders differently from its
markup is exactly the case worth catching. With no render, L3 is `unavailable`.

A rationale is mandatory and length-checked. A score with no reason cannot be
debugged or disputed, and a one-word reason is the failure mode in practice, so
short replies are retried once and then recorded as invalid rather than counted.

Per-slide dimensions are scored one call per slide, all dimensions together. Per
dimension per slide would multiply cost by four for no gain: the model looks at
the same image either way. Slide calls (and the whole-deck call) run concurrently
because they do not depend on each other; set PPT_EVAL_L3_SLIDE_WORKERS=1 to
force the old serial schedule.

Repeat runs report spread, they do not average it away. Two runs agreeing to
within 0.2 and two differing by 1.5 must not produce the same headline number
with nothing to distinguish them, and `spread` is what §9's self-consistency
check reads.
"""

from __future__ import annotations

import os
import statistics
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from core.providers import Provider, ProviderUnavailable, Request, extract_json, read_png
from core.scoring.score import L3Summary
from .rubric import Dimension, Rubric, load_rubric

L3_VERSION = "1.0"

# Whole-deck judging sends every slide in one request. Beyond this many images
# the request gets unwieldy and the model's attention thins out; slides are then
# sampled evenly and the sampling is reported.
MAX_DECK_IMAGES = 20

# Per-slide VLM calls are independent. Default 4 keeps a 3-deck outer batch
# from opening ~30 concurrent vision requests. Override with the env var.
ENV_L3_SLIDE_WORKERS = "PPT_EVAL_L3_SLIDE_WORKERS"
DEFAULT_L3_SLIDE_WORKERS = 4


@dataclass
class DimensionScore:
    dimension: str
    score: float | None
    rationale: str = ""
    evidence: list[int] = field(default_factory=list)
    slide: int | None = None
    invalid_reason: str | None = None
    na_reason: str | None = None

    def to_dict(self) -> dict:
        return {"dimension": self.dimension, "slide": self.slide,
                "score": self.score, "rationale": self.rationale,
                "evidence_slide_indices": self.evidence,
                "invalid_reason": self.invalid_reason,
                "na_reason": self.na_reason}


@dataclass
class RunResult:
    """One complete pass over a deck."""
    scores: list[DimensionScore] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def per_dimension(self) -> dict[str, float]:
        """Mean over slides for per-slide dimensions; the single value otherwise."""
        acc: dict[str, list[float]] = {}
        for s in self.scores:
            if s.score is not None:
                acc.setdefault(s.dimension, []).append(s.score)
        return {k: sum(v) / len(v) for k, v in acc.items()}


@dataclass
class L3Result:
    available: bool = False
    unavailable_reason: str | None = None
    rubric: Rubric | None = None
    model: str | None = None
    provider: str | None = None
    runs: list[RunResult] = field(default_factory=list)
    dimensions: dict[str, float] = field(default_factory=dict)
    weighted_5: float | None = None
    spread: float | None = None
    validated: bool = False
    cache_hits: int = 0
    cache_misses: int = 0
    broken_slides: list[int] = field(default_factory=list)
    slide_count: int = 0
    dimension_weights: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> L3Summary:
        return L3Summary(
            dimensions=dict(self.dimensions),
            weights=dict(self.dimension_weights),
            model=self.model,
            prompt_version=None if self.rubric is None else self.rubric.version,
            validated=self.validated,
            runs=len(self.runs),
            spread=self.spread,
            broken_slides=list(self.broken_slides),
            slide_count=self.slide_count,
        )

    def to_dict(self) -> dict:
        return {
            "l3_version": L3_VERSION,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "model": self.model,
            "provider": self.provider,
            "rubric": None if self.rubric is None else self.rubric.to_dict(),
            "l3_validated": self.validated,
            "dimensions_5": {k: round(v, 3) for k, v in self.dimensions.items()},
            "weighted_5": None if self.weighted_5 is None else round(self.weighted_5, 3),
            "runs": len(self.runs),
            "spread": None if self.spread is None else round(self.spread, 3),
            "cache": {"hits": self.cache_hits, "misses": self.cache_misses},
            "broken_slides": self.broken_slides,
            "broken_share": (round(len(self.broken_slides) / self.slide_count, 4)
                             if self.slide_count else None),
            "per_item": [s.to_dict() for run in self.runs for s in run.scores],
            "notes": self.notes,
            "errors": self.errors,
        }


# --------------------------------------------------------------------------- #
# prompt assembly
# --------------------------------------------------------------------------- #

SYSTEM = (
    "你是资深演示文稿设计评审。你只依据给到的图片评判视觉观感，"
    "严格按 rubric 的档位定义打分。"
    "不要评判内容事实是否正确，也不要评判几何硬伤（文字溢出、元素重叠、越界）"
    "与可读性底线（字号过小、对比度不足）——这些已由其他层判定，在此重复扣分是错误的。"
)


def _dimension_block(dim: Dimension, lo: int, hi: int) -> str:
    lines = [f"维度 `{dim.id}`（{lo}-{hi} 分，权重 {dim.weight}）：",
             dim.criteria.strip()]
    if dim.bands:
        lines.append("档位定义：")
        lines += [f"  {band} 分：{dim.bands[band]}"
                  for band in sorted(dim.bands, reverse=True)]
    return "\n".join(lines)


def _contract_block(rubric: Rubric, dims: list[Dimension],
                    scope: str) -> str:
    keys = ", ".join(f'"{d.id}"' for d in dims)
    return (
        f"只输出 JSON，不要任何其他文字。为 {keys} 各输出一个对象：\n"
        f'{{"scores": {{"<维度id>": {{"score": <{rubric.lo}-{rubric.hi} 整数或 null>, '
        f'"rationale": "<至少 {rubric.rationale_min_chars} 字，说明依据>", '
        f'"evidence_slide_indices": [<页码，从 0 开始>], '
        f'"na_reason": "<仅 score 为 null 时说明不适用原因>"}}}}}}\n'
        f"rationale 必须具体指出画面上的依据，不得只写结论。{scope}"
    )


# --------------------------------------------------------------------------- #
# response handling
# --------------------------------------------------------------------------- #

def _parse(raw: str, rubric: Rubric, dims: list[Dimension],
           slide: int | None) -> tuple[list[DimensionScore], list[str]]:
    """Map a model reply onto DimensionScores, flagging contract violations."""
    data = extract_json(raw)
    body = data.get("scores") if isinstance(data, dict) else None
    if body is None and isinstance(data, dict):
        # Some models drop the wrapper and return {"text": {...}, ...} directly.
        body = {k: v for k, v in data.items() if isinstance(v, dict)}
    if not isinstance(body, dict):
        return [], [f"无法解析为 JSON: {str(raw)[:160]}"]

    out: list[DimensionScore] = []
    problems: list[str] = []
    for dim in dims:
        item = body.get(dim.id)
        if not isinstance(item, dict):
            problems.append(f"缺少维度 {dim.id}")
            out.append(DimensionScore(dim.id, None, slide=slide,
                                      invalid_reason="missing"))
            continue

        rationale = str(item.get("rationale") or "").strip()
        if item.get("score") is None:
            na_reason = str(item.get("na_reason") or "").strip()
            if not na_reason:
                problems.append(f"维度 {dim.id} 的 null 分数缺少 na_reason")
                out.append(DimensionScore(dim.id, None, rationale, slide=slide,
                                          invalid_reason="na_reason_missing"))
            else:
                out.append(DimensionScore(dim.id, None, rationale, slide=slide,
                                          na_reason=na_reason))
            continue
        try:
            value = float(item.get("score"))
        except (TypeError, ValueError):
            problems.append(f"维度 {dim.id} 的 score 非数值: {item.get('score')!r}")
            out.append(DimensionScore(dim.id, None, rationale, slide=slide,
                                      invalid_reason="score_not_numeric"))
            continue

        if not rubric.lo <= value <= rubric.hi:
            problems.append(f"维度 {dim.id} 的 score {value} 超出 "
                            f"[{rubric.lo},{rubric.hi}]")
            out.append(DimensionScore(dim.id, None, rationale, slide=slide,
                                      invalid_reason="score_out_of_range"))
            continue

        if len(rationale) < rubric.rationale_min_chars:
            problems.append(f"维度 {dim.id} 的 rationale 仅 {len(rationale)} 字，"
                            f"低于 {rubric.rationale_min_chars}")
            out.append(DimensionScore(dim.id, None, rationale, slide=slide,
                                      invalid_reason="rationale_too_short"))
            continue

        evidence = [int(i) for i in (item.get("evidence_slide_indices") or [])
                    if isinstance(i, (int, float))]
        out.append(DimensionScore(dim.id, value, rationale, evidence, slide))
    return out, problems


def _ask(provider: Provider, req: Request, rubric: Rubric, dims: list[Dimension],
         slide: int | None, errors: list[str]) -> list[DimensionScore]:
    """One call, with a single retry when the output contract is violated.

    Retrying once and then giving up is deliberate: a model that ignores the
    contract twice will keep ignoring it, and an unbounded retry loop turns a
    prompt bug into an unbounded bill.
    """
    scores, problems = _parse(provider.complete(req), rubric, dims, slide)
    if not problems:
        return scores

    retry = Request(
        system=req.system,
        user=(req.user + "\n\n上一次输出不符合要求：" + "；".join(problems[:4])
              + "\n请严格按上述 JSON 结构重新输出。"),
        images=req.images, max_tokens=req.max_tokens,
        temperature=req.temperature, seed=req.seed,
        tags={**req.tags, "retry": 1},
    )
    retried, still = _parse(provider.complete(retry), rubric, dims, slide)
    if still:
        errors.append(
            f"{'第 %d 页' % slide if slide is not None else '整册'}重试后仍不合规: "
            + "；".join(still[:4]))
        # Keep whichever attempt produced more usable scores.
        good_first = sum(1 for s in scores if s.score is not None)
        good_retry = sum(1 for s in retried if s.score is not None)
        return retried if good_retry >= good_first else scores
    return retried


def _slide_workers(n_tasks: int) -> int:
    raw = os.environ.get(ENV_L3_SLIDE_WORKERS)
    if raw is None or raw.strip() == "":
        # A global QPS bucket (PPT_EVAL_QPS) already spaces the sends. More
        # page workers then just keep the bucket full on a long deck instead of
        # finishing 8 slides and idling for half a minute. Without a cap, 4
        # still stops a 3-deck batch from opening ~30 vision requests at once.
        raw = "32" if (os.environ.get("PPT_EVAL_QPS") or "").strip() else str(
            DEFAULT_L3_SLIDE_WORKERS)
    try:
        n = int(raw)
    except ValueError:
        n = DEFAULT_L3_SLIDE_WORKERS
    return max(1, min(n, n_tasks))


def _judge_one_slide(provider: Provider, rubric: Rubric, dims: list[Dimension],
                     index: int, png: str, *, n_slides: int, extra: str,
                     seed: int) -> tuple[list[DimensionScore], list[str]]:
    errors: list[str] = []
    image = read_png(png)
    if image is None:
        return [], [f"第 {index + 1} 页渲染图无法读取: {png}"]
    blocks = "\n\n".join(_dimension_block(d, rubric.lo, rubric.hi) for d in dims)
    anchor_images: list[bytes] = []
    anchor_note = ""
    for dim in dims:
        for band in sorted(dim.anchors, reverse=True):
            data = read_png(dim.anchors[band])
            if data:
                anchor_images.append(data)
                anchor_note += (f"\n第 {len(anchor_images)} 张附图是维度 "
                                f"{dim.id} 的 {band} 分锚点样例。")
    user = (
        f"这是一份演示文稿的第 {index + 1} 页（共 {n_slides} 页）。"
        f"最后一张图是待评页面。{anchor_note}\n\n"
        f"{blocks}\n\n{_contract_block(rubric, dims, '本次只评这一页。')}"
        f"{extra}")
    req = Request(system=SYSTEM, user=user,
                  images=[*anchor_images, image], seed=seed,
                  tags={"layer": "l3", "scope": "slide", "slide": index,
                        "rubric": rubric.fingerprint(), "seed": seed})
    return _ask(provider, req, rubric, dims, index, errors), errors


def _judge_whole_deck(provider: Provider, rubric: Rubric, dims: list[Dimension],
                      pngs, *, extra: str, seed: int
                      ) -> tuple[list[DimensionScore], list[str]]:
    errors: list[str] = []
    sampled = pngs
    note = ""
    if len(pngs) > MAX_DECK_IMAGES:
        step = len(pngs) / MAX_DECK_IMAGES
        sampled = [pngs[int(i * step)] for i in range(MAX_DECK_IMAGES)]
        note = (f"（共 {len(pngs)} 页，已均匀抽取 {len(sampled)} 页："
                f"{[i + 1 for i, _ in sampled]}）")
        errors.append(f"whole_deck 维度基于抽样 {len(sampled)}/{len(pngs)} 页评分")
    images = [img for img in (read_png(p) for _, p in sampled) if img]
    blocks = "\n\n".join(_dimension_block(d, rubric.lo, rubric.hi) for d in dims)
    user = (f"以下是一份演示文稿的全部页面，按顺序给出{note}。\n\n"
            f"{blocks}\n\n"
            f"{_contract_block(rubric, dims, '请就整册通篇评判。')}{extra}")
    req = Request(system=SYSTEM, user=user, images=images, seed=seed,
                  max_tokens=4000,
                  tags={"layer": "l3", "scope": "deck",
                        "slides": [i for i, _ in sampled],
                        "rubric": rubric.fingerprint(), "seed": seed})
    return _ask(provider, req, rubric, dims, None, errors), errors


# --------------------------------------------------------------------------- #
# one pass
# --------------------------------------------------------------------------- #

def _slide_pngs(state: dict) -> list[tuple[int, str]]:
    out = []
    for slide in state.get("slides", []):
        render = slide.get("render") or {}
        png = render.get("png")
        if png and os.path.isfile(png):
            out.append((slide.get("slide_index"), png))
    return out


def _metrics_block(metrics: dict | None) -> str:
    if not metrics:
        return ""
    items = ", ".join(f"{k}={v}" for k, v in sorted(metrics.items())
                      if isinstance(v, (int, float)))
    return f"\n\n客观测量参考（仅供参考，不要据此重复扣分）：{items}" if items else ""


def _run_once(state: dict, rubric: Rubric, provider: Provider, pngs, *,
              seed: int, metrics: dict | None) -> RunResult:
    run = RunResult()
    per_slide = rubric.per_slide()
    # A one-page artefact has no page-to-page sequence. Asking the model to
    # judge opening/progression/closing forces an arbitrary 1-vs-2 decision and
    # measures scale drift rather than coherence.
    whole = rubric.whole_deck() if len(pngs) > 1 else []
    extra = _metrics_block(metrics) if rubric.inject_metrics else ""

    jobs: list = []
    if per_slide:
        jobs.extend(("slide", index, png) for index, png in pngs)
    if whole:
        jobs.append(("deck", None, None))
    if not jobs:
        return run

    def _job(kind, index, png):
        if kind == "slide":
            return _judge_one_slide(
                provider, rubric, per_slide, index, png,
                n_slides=len(pngs), extra=extra, seed=seed)
        return _judge_whole_deck(
            provider, rubric, whole, pngs, extra=extra, seed=seed)

    workers = _slide_workers(len(jobs))
    if workers == 1:
        parts = [_job(*job) for job in jobs]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_job, *job) for job in jobs]
            parts = [fut.result() for fut in futures]

    # Slide jobs were submitted in page order; keep that order so result.json
    # does not shuffle when the pool finishes out of sequence.
    for scores, errors in parts:
        run.scores += scores
        run.errors += errors
    return run


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #

def _merge_l3_evidence(context: dict | None, whitespace, alignment,
                       signals) -> dict | None:
    """Attach the framework evidence rows to the judge context, without scoring them.

    Returns the original object untouched when there is nothing to add, so a
    run without a whitespace pass keeps whatever context it already had.
    """
    extra: dict = {}
    if whitespace is not None and getattr(whitespace, "available", False):
        extra["whitespace"] = (whitespace.to_dict()
                               if hasattr(whitespace, "to_dict") else whitespace)
    if alignment is not None and getattr(alignment, "available", False):
        extra["alignment"] = (alignment.to_dict()
                              if hasattr(alignment, "to_dict") else alignment)
    measured = [r for r in (signals or []) if getattr(r, "status", "") == "ok"]
    if measured:
        extra["signals"] = {r.name: {"score": round(float(r.score), 4),
                                     "message": r.message,
                                     "evidence": r.evidence}
                            for r in measured}
    if not extra:
        return context
    return {**(context or {}), "evidence": {**((context or {}).get("evidence") or {}),
                                            **extra}}


def _execute_legacy_runs(state: dict, rubric: Rubric, provider: Provider,
                         pngs: list[tuple[int, str]], runs: int,
                         seed_base: int, metrics: dict | None,
                         result: L3Result) -> bool:
    for i in range(max(1, runs)):
        try:
            # A different seed per run: repeating an identical request would be
            # served from cache and report a spread of zero, which would look
            # like perfect stability while measuring nothing.
            run = _run_once(state, rubric, provider, pngs, seed=seed_base + i,
                            metrics=metrics)
        except ProviderUnavailable as exc:
            result.unavailable_reason = str(exc)
            return False
        except (OSError, ValueError, TypeError, LookupError, AttributeError,
                RuntimeError, ArithmeticError) as exc:
            result.errors.append(f"第 {i} 轮失败: {type(exc).__name__}: {exc}")
            continue
        result.runs.append(run)
        result.errors += run.errors
    return True


def _slide_is_broken(values: dict[str, float], single_page: bool) -> bool:
    text_bad = values.get("text", 5.0) <= 2.0
    layout_bad = values.get("layout", 5.0) <= 2.0
    return (text_bad and layout_bad) if single_page else (text_bad or layout_bad)


def _compute_broken_slides(runs_list: list[RunResult],
                           single_page: bool) -> list[int]:
    # A page is bad only when text or layout is visibly broken.  With repeated
    # judging it must be called bad in every run before it can become gate
    # evidence; this prevents a single stochastic answer from vetoing a deck.
    broken_by_run: list[set[int]] = []
    for run in runs_list:
        per_slide: dict[int, dict[str, float]] = {}
        for item in run.scores:
            if item.slide is not None and item.score is not None:
                per_slide.setdefault(item.slide, {})[item.dimension] = item.score
        broken_by_run.append({
            slide for slide, values in per_slide.items()
            if _slide_is_broken(values, single_page)
        })
    return sorted(set.intersection(*broken_by_run)) if broken_by_run else []


def _weighted_score(dims: list[Dimension],
                    scores: dict[str, float]) -> float | None:
    usable = [d for d in dims if d.id in scores]
    weight_total = sum(d.weight for d in usable)
    if weight_total <= 0:
        return None
    return sum(scores[d.id] * d.weight for d in usable) / weight_total


def _populate_legacy_aggregates(result: L3Result, rubric: Rubric,
                                inapplicable: set[str],
                                single_page: bool) -> None:
    per_run = [r.per_dimension() for r in result.runs]
    all_dims = {d for pr in per_run for d in pr}
    result.dimensions = {
        d: statistics.fmean([pr[d] for pr in per_run if d in pr])
        for d in sorted(all_dims)
    }
    result.broken_slides = _compute_broken_slides(result.runs, single_page)

    missing = [
        d.id for d in rubric.dimensions
        if d.id not in result.dimensions and d.id not in inapplicable
    ]
    if missing:
        result.notes.append(
            f"维度 {missing} 未获有效评分，加权分已在剩余维度上重归一化；"
            f"该分数与完整评分不可直接比较")

    result.weighted_5 = _weighted_score(rubric.dimensions, result.dimensions)

    if len(result.runs) > 1:
        # Spread of the headline number across runs: what §9's self-consistency
        # check thresholds at 2 points on the 0-100 scale.
        totals = [
            val for val in (_weighted_score(rubric.dimensions, pr) for pr in per_run)
            if val is not None
        ]
        if len(totals) > 1:
            result.spread = statistics.stdev(totals)
    else:
        # Without a second run there is no spread, and a reader has no way to
        # tell a 3-point gap between two decks from the sampling noise of one
        # VLM call. Silence here reads as stability; say so instead.
        result.notes.append(
            "仅评 1 轮，无法估计模型自身的采样噪声（spread 为空）："
            "两份 deck 之间的小幅差距可能全部来自随机性。"
            "需要比较 deck 时用 --l3-runs 3 或更多。")


def _no_render_reason(state: dict) -> str:
    render = state.get("render") or {}
    suffix = f"，{render.get('error')}" if render.get("error") else ""
    return (
        "无渲染图，L3 未运行（L3 只评渲染结果，不评 XML）"
        f"；渲染状态: {render.get('status')}{suffix}"
    )


def run_l3(state: dict, provider: Provider, *,
           rubric: Rubric | str | None = None,
           runs: int = 1,
           metrics: dict | None = None,
           context: dict | None = None,
           l1_flags: list[dict] | None = None,
           validated: bool = False,
           whitespace=None,
           alignment=None,
           signals: list | None = None,
           seed_base: int = 7) -> L3Result:
    """Score a rendered deck. `validated` must stay False until a human alignment
    study exists. It records alignment status without changing layer weights.

    `whitespace` and `signals` are the framework inputs this layer owns but does not
    itself measure: the VLM whitespace pass, and the deterministic evidence row
    (Chinese punctuation / content density and visual focus). They reach the judge as context rather
    than as scores - a dense page or a halfwidth comma is something the judge
    should know about while reading the render, not a deduction applied behind
    its back.
    """
    if not isinstance(rubric, Rubric):
        rubric = load_rubric(rubric)
    context = _merge_l3_evidence(context, whitespace, alignment, signals)
    if rubric.role_profiled:
        from .judge_v3 import run_l3_v3
        return run_l3_v3(
            state, provider, rubric=rubric, runs=runs, context=context,
            l1_flags=l1_flags, validated=validated, seed_base=seed_base)
    result = L3Result(rubric=rubric, model=getattr(provider, "model", None),
                      provider=getattr(provider, "name", None),
                      validated=validated)

    pngs = _slide_pngs(state)
    result.slide_count = len(pngs)
    result.dimension_weights = {dimension.id: dimension.weight
                                for dimension in rubric.dimensions}
    if not pngs:
        result.unavailable_reason = _no_render_reason(state)
        return result

    inapplicable = set()
    if len(pngs) == 1:
        inapplicable = {dimension.id for dimension in rubric.whole_deck()}
        if inapplicable:
            result.notes.append(
                "单页演示不具备页间关系；维度 "
                f"{sorted(inapplicable)} 记为不适用，不参与 L3 加权"
            )

    if not _execute_legacy_runs(state, rubric, provider, pngs, runs,
                                seed_base, metrics, result):
        return result

    if not result.runs:
        suffix = f"：{result.errors[0]}" if result.errors else ""
        result.unavailable_reason = f"所有评分轮次均失败{suffix}"
        return result

    _populate_legacy_aggregates(result, rubric, inapplicable, len(pngs) == 1)
    result.cache_hits = getattr(provider, "hits", 0)
    result.cache_misses = getattr(provider, "misses", 0)
    result.available = result.weighted_5 is not None
    if not result.available:
        result.unavailable_reason = "未获得任何维度的有效评分"
    if not validated:
        result.notes.append(
            "L3 未做人类一致性验证（l3_validated=false）：总分适合用于横向比较"
            "不同模型，不适合支撑「这份 PPT 达到 X 分质量」这类绝对结论")
    return result
