"""L2b: semantic faithfulness via entailment.

Coverage, consistency and contradiction rate are separate measurements. Titles
and other non-factual text are explicitly `not_scored`; lack of source context is
`insufficient_context`, not a factual failure.

Claim selection is deliberately conservative. Feeding every fragment to the model
buries the real contradictions under judgements on decorative phrases, so
non-assertions are filtered out before the call and reported as skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.providers import Provider, ProviderUnavailable, Request, extract_json

SUPPORT = "support"
UNSUPPORTED_FACTUAL = "unsupported_factual"
CONTRADICT = "contradict"
NOT_SCORED = "not_scored"
INSUFFICIENT_CONTEXT = "insufficient_context"
LABELS = (SUPPORT, UNSUPPORTED_FACTUAL, CONTRADICT,
          NOT_SCORED, INSUFFICIENT_CONTEXT)
SCORED_LABELS = (SUPPORT, UNSUPPORTED_FACTUAL, CONTRADICT)

# Below this support rate the source and the deck are not discussing the same
# material. Observed decks land either under 4% (0/50, 1/151, 3/198 - briefs
# mistaken for sources) or above 21%; nothing has ever fallen in between.
SHARED_SUBJECT_MIN_SUPPORT = 0.05

# Sentence boundaries for mixed CJK / Latin text.
_SENT_SPLIT = re.compile(r"(?<=[。！？；!?;])\s*|\n+")

MIN_CLAIM_CHARS = 8
MAX_CLAIM_CHARS = 300

#: A deck can be checkable and still assert nothing (for example, a deck whose
#: shapes carry no text and whose only rendered strings are chart data labels).
#: This reason names that state so the scoring layer does not read it as a
#: failed measurement.
NO_CLAIMS_REASON = "未从 deck 中切出任何可判定陈述"


@dataclass
class Claim:
    text: str
    locator: dict = field(default_factory=dict)
    label: str | None = None
    evidence: str = ""
    initial_label: str | None = None
    contradiction_review: dict = field(default_factory=dict)
    routed_to_external: bool = False


@dataclass
class SemanticResult:
    available: bool = False
    unavailable_reason: str | None = None
    claims: list[Claim] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    model: str | None = None
    prompt_version: str = "l2b-1.3"
    source_policy: str = "coverage"
    measurement_status: str = "unmeasured"
    errors: list[str] = field(default_factory=list)

    def _count(self, label: str) -> int:
        return sum(1 for c in self.claims if c.label == label)

    @property
    def judged(self) -> int:
        return sum(1 for c in self.claims if c.label in SCORED_LABELS)

    @property
    def labelled(self) -> int:
        return sum(1 for c in self.claims if c.label in LABELS)

    @property
    def no_shared_subject(self) -> bool:
        """Source neither confirms nor denies anything the deck says.

        This is the signature of a source that shares no subject matter with the
        deck - typically a short creative brief rather than reference material.

        Demanding *zero* support made the check trivial to defeat: one stray
        agreement out of 151 claims was enough to turn "nothing to measure" into
        a groundedness of 0.007. A handful of hits across a long deck still means
        no shared subject. Any contradiction, on the other hand, proves the two
        texts do talk about the same thing, so the exemption is off.
        """
        return (self.judged > 0 and self._count(CONTRADICT) == 0
                and self._count(SUPPORT) / self.judged < SHARED_SUBJECT_MIN_SUPPORT)

    @property
    def unjudged(self) -> int:
        """Claims the model never returned a usable label for."""
        return len(self.claims) - self.labelled

    @property
    def external_routed_count(self) -> int:
        return sum(1 for claim in self.claims if claim.routed_to_external)

    @property
    def coverage_bounds(self) -> tuple[float, float] | None:
        """Where `source_coverage` could sit if every lost claim went one way.

        A rate computed over 127 of 131 claims is not the rate over all 131, and
        the honest form of that is an interval rather than a footnote. Losing
        four claims out of 131 moves it by at most 0.03; losing forty would not
        be reportable at all, which is what `MAX_UNJUDGED_SHARE` decides.
        """
        if self.source_coverage is None or not self.unjudged:
            return None
        support, judged, lost = self._count(SUPPORT), self.judged, self.unjudged
        return (support / (judged + lost), (support + lost) / (judged + lost))

    @property
    def nothing_to_judge(self) -> str | None:
        """Why this deck has no entailment verdict to give, when it has none.

        Both cases are determinate results rather than failures, and the scoring
        layer has to tell them from an outage: a deck that asserts nothing and a
        source that shares no subject with the deck are each "there was nothing
        to be faithful to", which is not the same as "we could not measure".
        """
        if not self.claims and self.unavailable_reason == NO_CLAIMS_REASON:
            return "deck_asserts_nothing"
        if (self.measurement_status == "complete" and not self.judged
                and self.external_routed_count):
            return "claims_routed_to_external"
        if self.measurement_status == "complete" and self.no_shared_subject:
            return "source_shares_no_subject"
        return None

    @property
    def source_coverage(self) -> float | None:
        if not self.judged:
            return None
        if self.no_shared_subject:
            # Scoring this 0 would read as "the deck is unfaithful" when what
            # happened is that there was nothing to be faithful to. Omission is
            # explicitly outside this layer's scope, so it stays unmeasured.
            return None
        return self._count(SUPPORT) / self.judged

    @property
    def source_consistency(self) -> float | None:
        denominator = self._count(SUPPORT) + self._count(CONTRADICT)
        return self._count(SUPPORT) / denominator if denominator else None

    @property
    def primary_score(self) -> float | None:
        if self.measurement_status != "complete":
            return None
        return (self.source_consistency if self.source_policy == "consistency"
                else self.source_coverage)

    @property
    def groundedness(self) -> float | None:
        """Deprecated v1.2 alias for source_coverage."""
        return self.source_coverage

    @property
    def contradiction_rate(self) -> float | None:
        return self._count(CONTRADICT) / self.judged if self.judged else None

    @property
    def contradiction_count(self) -> int:
        return self._count(CONTRADICT)

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "measurement_status": self.measurement_status,
            "unavailable_reason": self.unavailable_reason,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "claims_total": len(self.claims),
            "claims_labelled": self.labelled,
            "claims_scored": self.judged,
            "claims_judged": self.judged,
            "claims_unjudged": self.unjudged,
            "nothing_to_judge": self.nothing_to_judge,
            "source_coverage_bounds": (
                None if self.coverage_bounds is None
                else [round(value, 4) for value in self.coverage_bounds]),
            "source_policy": self.source_policy,
            "primary_score": (None if self.primary_score is None
                              else round(self.primary_score, 4)),
            "source_coverage": (None if self.source_coverage is None
                                else round(self.source_coverage, 4)),
            "source_consistency": (None if self.source_consistency is None
                                   else round(self.source_consistency, 4)),
            # Deprecated v1.2 alias; it is no longer the canonical name.
            "groundedness": (None if self.groundedness is None
                             else round(self.groundedness, 4)),
            "groundedness_inconclusive": self.no_shared_subject,
            "contradiction_rate": (None if self.contradiction_rate is None
                                   else round(self.contradiction_rate, 4)),
            "label_counts": {lab: self._count(lab) for lab in LABELS},
            "contradictions": [{"claim": c.text, "locator": c.locator,
                                "evidence": c.evidence}
                               for c in self.claims if c.label == CONTRADICT],
            "unsupported_examples": [{"claim": c.text, "locator": c.locator}
                                     for c in self.claims
                                     if c.label == UNSUPPORTED_FACTUAL][:10],
            "contradiction_review": [{"claim": c.text,
                                      "initial_label": c.initial_label,
                                      **c.contradiction_review}
                                     for c in self.claims
                                     if c.initial_label == CONTRADICT],
            "external_routed_count": self.external_routed_count,
            "external_routed_examples": [
                {"claim": c.text, "locator": c.locator}
                for c in self.claims if c.routed_to_external][:10],
            "skipped_total": len(self.skipped),
            "skipped": self.skipped[:20],
            "errors": self.errors,
        }


def _is_assertion(text: str) -> tuple[bool, str]:
    """Is this a checkable statement, or scaffolding?

    Rejecting a real claim costs recall; accepting a title like "Business overview" costs
    precision on the one metric meant to flag hard errors. Precision wins here,
    and every rejection is reported.
    """
    t = text.strip()
    if len(t) < MIN_CLAIM_CHARS:
        return False, "too_short"
    if len(t) > MAX_CLAIM_CHARS:
        return False, "too_long"
    if re.fullmatch(r"[\W\d_]+", t):
        return False, "no_words"
    # Deck freshness/footer metadata is not a business claim. Treating its year
    # as comparable to an unrelated milestone year can manufacture a hard
    if (re.search(r"(?:update|更新|数据截至|截至)", t, re.IGNORECASE)
            and re.search(r"(?:19|20)\d{2}[./-]\d{1,2}(?:[./-]\d{1,2})?", t)):
        return False, "deck_metadata"
    # Section furniture: no verb, no number, just a noun phrase.
    if not re.search(r"[。，,.、；;：:]", t) and len(t) < 16 and \
            not re.search(r"\d", t):
        return False, "looks_like_heading"
    if re.fullmatch(r"(?:目录|议程|谢谢|感谢|Thank you|Agenda|Contents|Q&A)\W*", t,
                    re.IGNORECASE):
        return False, "boilerplate"
    return True, ""


def split_claims(state: dict) -> tuple[list[Claim], list[dict]]:
    claims: list[Claim] = []
    skipped: list[dict] = []
    seen: set[str] = set()

    for slide in state.get("slides", []):
        si = slide.get("slide_index")
        for shape in slide.get("shapes", []):
            for para in shape.get("paragraphs") or []:
                text = (para.get("text") or "").strip()
                if not text:
                    continue
                for sent in (s.strip() for s in _SENT_SPLIT.split(text)):
                    if not sent:
                        continue
                    loc = {"slide": si, "shape_id": shape.get("id"),
                           "role": shape.get("role")}
                    role = str(shape.get("role") or "").lower()
                    if role in {"title", "subtitle", "section_title"} and \
                            not re.search(r"\d|[。！？；!?;]", sent):
                        skipped.append({"text": sent[:80], "reason": "heading_role",
                                        "locator": loc})
                        continue
                    ok, why = _is_assertion(sent)
                    if not ok:
                        skipped.append({"text": sent[:80], "reason": why,
                                        "locator": loc})
                        continue
                    key = sent.lower()
                    if key in seen:
                        # Running headers repeat on every slide; judging them
                        # once per deck keeps them from dominating the rate.
                        skipped.append({"text": sent[:80], "reason": "duplicate",
                                        "locator": loc})
                        continue
                    seen.add(key)
                    claims.append(Claim(text=sent, locator=loc))
    return claims, skipped


SYSTEM = (
    "你是严格的事实核对员。给定源材料与若干来自 PPT 的陈述，"
    "逐条判断每个陈述与源材料的关系。只依据源材料判断，不使用任何外部知识。"
)

USER_TEMPLATE = """源材料：
<<<SOURCE
{source}
SOURCE>>>

待判断的陈述（共 {n} 条）：
{claims}

对每条陈述输出一个判断，label 五选一：
- support：源材料明确支持该陈述
- unsupported_factual：这是事实陈述，但源材料未支持它
- contradict：源材料明确与该陈述相反
- not_scored：标题、栏目名、过渡语、建议或其他不应按源事实计分的文本
- insufficient_context：现有源片段不足以判断，不能当成不支持

判定 contradict 时必须满足：源材料中存在与陈述的事实内容不能同时成立的明确事实。
只比陈述里的事实内容（数字、对象、事件、命题），不评判标题、括号归类或栏目名贴不贴切。
数字或事实与源材料一致时判 support；把正确数字挂在不贴切的标题下，是表达问题，不是 contradict。
全称或绝对断言（没有、没人、从不、唯一、都）遇到源材料中的具体反例，必须判 contradict，不得因「原文没逐字复述这句话」而判 neutral。
只有同一对象、同一事件角色的日期才可互相矛盾；更新时间、汇报日期与里程碑日期不得横向比较。
如果源材料只是没有完整说明陈述中的排序、程度或概括方式，应判 neutral，不得判 contradict。
如果陈述是对源材料多处信息的合理归纳，应判 support。

evidence 必须是源材料中的原文片段（support / contradict 必填，其余可留空）。
只输出 JSON，不要任何其他文字：
{{"judgements": [{{"index": 1, "label": "support", "evidence": "……"}}]}}"""

BATCH_SIZE = 4
# Four judgements and their quoted evidence are a few hundred tokens. The budget
# is this large because a reasoning model spends the same allowance on thinking
# before it writes any of them; a 4000-token cap previously truncated mid-evidence
# on dense claim batches.
L2B_MAX_TOKENS = 8000
#: Claims left unjudged after the per-claim retry, as a share of the deck's
#: claims, that the coverage rate can absorb. The bound the loss puts on the
#: rate is reported either way; past this share the rate stops being a
#: measurement of the deck and becomes one of the outage.
MAX_UNJUDGED_SHARE = 0.05
# Entailment needs the source in context. Truncation is reported, because a claim
# judged neutral only because its evidence was cut is a false negative.
MAX_SOURCE_CHARS = 24_000


def _judge_batch(provider: Provider, source: str, batch: list[Claim],
                 result: SemanticResult) -> None:
    numbered = "\n".join(f"{i + 1}. {c.text}" for i, c in enumerate(batch))
    req = Request(
        system=SYSTEM,
        user=USER_TEMPLATE.format(source=source, n=len(batch), claims=numbered),
        max_tokens=L2B_MAX_TOKENS,
        tags={"layer": "l2b", "prompt_version": result.prompt_version,
              "n": len(batch)},
    )
    raw = provider.complete(req)
    data = extract_json(raw)
    items = data.get("judgements") if isinstance(data, dict) else data
    if not isinstance(items, list):
        retry = Request(system=req.system,
                        user=req.user + "\n\n上一次输出不是有效 JSON，请只输出 JSON 对象。",
                        max_tokens=req.max_tokens,
                        tags={**req.tags, "retry": 1})
        raw = provider.complete(retry)
        data = extract_json(raw)
        items = data.get("judgements") if isinstance(data, dict) else data
        if not isinstance(items, list):
            result.errors.append(f"L2b 返回无法解析为 JSON: {str(raw)[:160]}")
            return

    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index", 0)) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= idx < len(batch):
            continue
        label = str(item.get("label", "")).strip().lower()
        if label not in LABELS:
            continue
        batch[idx].label = label
        batch[idx].initial_label = label
        batch[idx].evidence = str(item.get("evidence") or "")[:300]


_MODEL_ERRORS = (
    OSError, ValueError, TypeError, LookupError,
    AttributeError, RuntimeError, ArithmeticError,
)


def _judge_leftovers(provider: Provider, source: str,
                     result: SemanticResult) -> None:
    """Re-ask for the claims their batch lost, one call each.

    A truncated or unparseable response costs its whole batch, and the claims in
    it are not at fault; asking again alone is what separates "the model would
    not judge this claim" from "the reply that carried it was cut off".
    """
    for claim in [c for c in result.claims if c.label not in LABELS]:
        try:
            _judge_batch(provider, source, [claim], result)
        except ProviderUnavailable:
            return
        except _MODEL_ERRORS as exc:
            result.errors.append(f"单条重判失败: {type(exc).__name__}: {exc}")


REVIEW_SYSTEM = "你是独立事实矛盾复核员。不要沿用首轮结论，只依据源材料重新判断。"
REVIEW_USER = """源材料：\n<<<SOURCE\n{source}\nSOURCE>>>\n\n陈述：{claim}\n\n
只判断它是否与源材料存在不能同时成立的明确事实。标题归类不贴切、建议与现状不同、
源材料未提及，都不是矛盾。只输出 JSON：
{{"label":"contradict|unsupported_factual|insufficient_context","evidence":"源原文或空"}}"""


def _review_contradictions(provider: Provider, source: str,
                           result: SemanticResult) -> bool:
    """Review every provisional contradiction before it can reach a report."""
    complete = True
    for claim in [c for c in result.claims if c.label == CONTRADICT]:
        req = Request(
            system=REVIEW_SYSTEM,
            user=REVIEW_USER.format(source=source, claim=claim.text),
            max_tokens=2000,
            tags={"layer": "l2b", "stage": "contradiction_review",
                  "prompt_version": result.prompt_version},
        )
        data = extract_json(provider.complete(req))
        if not isinstance(data, dict):
            retry = Request(system=req.system,
                            user=req.user + "\n上一次不是有效 JSON，只输出 JSON。",
                            max_tokens=req.max_tokens,
                            tags={**req.tags, "retry": 1})
            data = extract_json(provider.complete(retry))
        label = str(data.get("label") or "").strip().lower() \
            if isinstance(data, dict) else ""
        if label not in (CONTRADICT, UNSUPPORTED_FACTUAL, INSUFFICIENT_CONTEXT):
            complete = False
            result.errors.append("矛盾独立复核未返回有效 label")
            claim.contradiction_review = {"reviewed": False}
            continue
        claim.label = label
        claim.evidence = str(data.get("evidence") or claim.evidence)[:300]
        claim.contradiction_review = {
            "reviewed": True,
            "confirmed": label == CONTRADICT,
            "review_label": label,
            "evidence": claim.evidence,
        }
    return complete


def _route_external_claims(
        result: SemanticResult, citation_slides: set[int],
        external_research_requested: bool) -> None:
    """Do not charge externally sourced additions as omissions from user source.

    We still send them through entailment: an explicit contradiction with the
    user source remains a real conflict. Only the weaker "user source did not
    mention this" result is handed to L2d.
    """
    for claim in result.claims:
        slide = claim.locator.get("slide")
        in_external_scope = (external_research_requested
                             or slide in citation_slides)
        if claim.label == UNSUPPORTED_FACTUAL and in_external_scope:
            claim.label = NOT_SCORED
            claim.evidence = ""
            claim.routed_to_external = True


def run_l2b(state: dict, source_text: str, provider: Provider, *,
            source_policy: str = "coverage",
            external_citation_slides: set[int] | None = None,
            external_research_requested: bool = False) -> SemanticResult:
    policy = source_policy if source_policy in ("coverage", "consistency") else "coverage"
    result = SemanticResult(model=getattr(provider, "model", None),
                            source_policy=policy)

    if not source_text.strip():
        result.unavailable_reason = "无源材料，L2b 未运行"
        return result

    claims, skipped = split_claims(state)
    result.claims = claims
    result.skipped = skipped
    if not claims:
        result.unavailable_reason = NO_CLAIMS_REASON
        return result

    source = source_text
    if len(source) > MAX_SOURCE_CHARS:
        source = source[:MAX_SOURCE_CHARS]
        result.errors.append(
            f"源材料被截断至 {MAX_SOURCE_CHARS} 字符；被截掉部分中的证据无法命中，"
            f"groundedness 因此偏低")

    for start in range(0, len(claims), BATCH_SIZE):
        batch = claims[start:start + BATCH_SIZE]
        try:
            _judge_batch(provider, source, batch, result)
        except ProviderUnavailable as exc:
            result.unavailable_reason = str(exc)
            return result
        except _MODEL_ERRORS as exc:
            result.errors.append(f"批次 {start // BATCH_SIZE} 失败: "
                                 f"{type(exc).__name__}: {exc}")

    if result.labelled < len(claims):
        _judge_leftovers(provider, source, result)

    if result.labelled == 0:
        result.unavailable_reason = ("模型未返回任何有效判断"
                                     + (f"：{result.errors[0]}" if result.errors else ""))
        return result
    if result.labelled < len(claims):
        missing = len(claims) - result.labelled
        result.errors.append(f"{missing}/{len(claims)} 条陈述未获判断")
        if missing / len(claims) > MAX_UNJUDGED_SHARE:
            result.measurement_status = "degraded"
            return result
        low, high = result.coverage_bounds or (0.0, 1.0)
        result.errors.append(
            f"缺失 {missing}/{len(claims)} 条（{missing / len(claims):.1%}），"
            f"低于 {MAX_UNJUDGED_SHARE:.0%} 上限，仍按已判定的 {result.judged} 条计分；"
            f"若缺失条目全部同向，source_coverage 区间为 "
            f"{low:.4f}–{high:.4f}")

    try:
        reviews_complete = _review_contradictions(provider, source, result)
    except _MODEL_ERRORS as exc:  # an unreviewed contradiction cannot be canonical
        reviews_complete = False
        result.errors.append(f"矛盾独立复核失败: {type(exc).__name__}: {exc}")
    if not reviews_complete:
        result.measurement_status = "degraded"
        return result

    _route_external_claims(
        result, external_citation_slides or set(),
        external_research_requested)
    result.available = True
    result.measurement_status = "complete"
    return result
