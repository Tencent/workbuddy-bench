"""Verify externally checkable statements against retrieved evidence."""

from __future__ import annotations

import http.client
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from core.pages import page_offset
from core.providers import Provider, ProviderUnavailable, Request, extract_json
from .evidence_rank import MISS_REASONS
from .retrieval import (
    NullRetriever,
    Retriever,
    citation_aware_retriever,
    retrieve_passages,
    retriever_to_dict,
)

PROMPT_VERSION = "l2d-2.3-uncited-facts"

SUPPORT = "support"
CONTRADICT = "contradict"
UNSUPPORTED = "unsupported"
NOT_FOUND = "not_found"
VERDICTS = (SUPPORT, CONTRADICT, UNSUPPORTED, NOT_FOUND)

REQUEST_WANTS_EXTERNAL = re.compile(
    r"最新(?:的)?(?:数据|数字|进展|情况|政策|版本|统计)|"
    r"联网|上网|检索|查(?:一下|阅|证|找)?(?:资料|文献|数据|来源)|搜索引擎|"
    r"引用(?:权威|公开|官方|真实)?(?:来源|出处|文献|数据)|标注来源|注明出处|"
    r"权威(?:来源|机构|数据)|公开数据|真实数据|事实核查|核实|"
    r"search\s+(?:the\s+)?web|cite\s+(?:your\s+)?sources?|up[- ]to[- ]date\s+data|"
    r"latest\s+(?:data|figures|statistics)", re.IGNORECASE)

DECK_CITES_EXTERNAL = re.compile(
    r"(?:数据|资料|图片|信息|内容)?来源\s*[:：]|出处\s*[:：]|引自|转引自|"
    r"据\s*[^\s，。]{2,20}\s*(?:报道|披露|统计|测算|发布|数据)|"
    r"根据\s*[^\s，。]{2,24}\s*(?:报告|白皮书|年报|统计|公报|指南|标准)|"
    r"Source\s*[:：]|According to\s+|\[\d{1,2}\]\s*[^\s]|参考文献", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

_IDENTITY_FACT = re.compile(
    r"开源|协议|许可证|许可协议|license|MIT|Apache|GPL|BSD|"
    r"跨平台|终端原生|"
    r"macOS|Linux|Windows|"
    r"(?:推出|发布|出品)|"
    r"由.{1,20}(?:推出|开发|发布|出品)",
    re.IGNORECASE)

# Limit input per extraction call, never the number of claims in a deck.
EXTRACT_CHUNK_CHARS = 6000
MAX_PASSAGES = 3
CLAIM_WORKERS = 4
JUDGE_WORKERS = 4
EXTRACT_MAX_TOKENS = 6000
JUDGE_MAX_TOKENS = 2000
MAX_OUTLINE_CHARS = 8_000
MIN_GROUNDED = 3
RISK_MISS_REASONS = ("value_absent", "entity_absent")

_RECOVERABLE_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
    http.client.HTTPException,
    sqlite3.Error,
)


@dataclass
class ExternalClaim:
    text: str
    slide: int | None = None
    query: str = ""
    queries: list[str] = field(default_factory=list)
    cited_source: str = ""
    citation_id: str = ""
    cited_urls: list[str] = field(default_factory=list)
    why: str = ""
    entity: str = ""
    metric: str = ""
    geo: str = ""
    time: str = ""
    value: str = ""
    unit: str = ""
    structured: dict = field(default_factory=dict)
    metric_aliases: list[str] = field(default_factory=list)
    key_terms: list[str] = field(default_factory=list)
    search_rounds: int = 0
    urls_fetched: list[str] = field(default_factory=list)
    retrieval_trace: dict = field(default_factory=dict)
    verdict: str | None = None
    evidence: str = ""
    passages: list = field(default_factory=list)
    miss_reason: str = ""
    confidence: float | None = None
    reason: str = ""
    numeric_check: list[dict] = field(default_factory=list)
    occurrences: list[dict] = field(default_factory=list)
    canonical_entity: str = ''
    judgment_trace: dict = field(default_factory=dict)
    cross_page_group: str = ''
    fact_assessment: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "text": self.text[:300],
            "slide": self.slide,
            "slides": sorted({o['slide'] for o in self.occurrences
                              if o.get('slide') is not None}) or (
                                  [self.slide] if self.slide is not None else []),
            "occurrences": self.occurrences,
            "canonical_entity": self.canonical_entity,
            "judgment_trace": self.judgment_trace,
            "cross_page_group": self.cross_page_group,
            "fact_assessment": self.fact_assessment,
            "query": self.query,
            "queries": self.queries[:8],
            "cited_source": self.cited_source,
            "citation_id": self.citation_id,
            "cited_urls": self.cited_urls[:8],
            "why": self.why,
            "structured": self.structured or {
                "entity": self.entity, "metric": self.metric,
                "geo": self.geo, "time": self.time,
                "value": self.value, "unit": self.unit,
            },
            "metric_aliases": self.metric_aliases[:6],
            "key_terms": self.key_terms[:4],
            "search_rounds": self.search_rounds,
            "urls_fetched": self.urls_fetched[:12],
            "retrieval_trace": self.retrieval_trace,
            "verdict": self.verdict,
            "evidence": self.evidence[:300],
            "miss_reason": self.miss_reason,
            "confidence": self.confidence,
            "reason": self.reason,
            "numeric_check": self.numeric_check,
            "miss_reason_text": MISS_REASONS.get(self.miss_reason, ""),
            "passages": [p.to_dict() for p in self.passages],
        }


@dataclass
class ExternalResult:
    available: bool = False
    applicable: bool = True
    not_applicable_reason: str | None = None
    unavailable_reason: str | None = None
    measurement_status: str = "unmeasured"
    trigger: list[str] = field(default_factory=list)
    claims: list[ExternalClaim] = field(default_factory=list)
    retriever: dict = field(default_factory=dict)
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    errors: list[str] = field(default_factory=list)
    extraction_batches: int = 0
    extraction_batches_completed: int = 0
    entity_resolution: dict = field(default_factory=dict)
    retrieval_stats: dict = field(default_factory=dict)
    judgment_stats: dict = field(default_factory=dict)
    verification_groups: list[dict] = field(default_factory=list)
    model_calls: list[dict] = field(default_factory=list)
    fact_score: dict = field(default_factory=dict)

    def _count(self, verdict: str) -> int:
        return sum(1 for c in self.claims if c.verdict == verdict)

    @property
    def grounded(self) -> int:
        """Check whether evidence supports the claim."""
        return (self._count(SUPPORT) + self._count(CONTRADICT)
                + self._count(UNSUPPORTED))

    @property
    def accuracy(self) -> float | None:
        if self.measurement_status != "complete" or not self.grounded:
            return None
        return self._count(SUPPORT) / self.grounded

    @property
    def retrieval_coverage(self) -> float | None:
        """Report the share of claims covered by retrieval."""
        judged = sum(1 for c in self.claims if c.verdict in VERDICTS)
        return self.grounded / judged if judged else None

    @property
    def low_confidence(self) -> bool:
        return self.accuracy is not None and self.grounded < MIN_GROUNDED

    @property
    def miss_reason_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for claim in self.claims:
            if claim.verdict == NOT_FOUND:
                key = claim.miss_reason or "unknown"
                counts[key] = counts.get(key, 0) + 1
        return counts

    @property
    def unverified_risks(self) -> list[ExternalClaim]:
        return [c for c in self.claims if c.verdict == NOT_FOUND
                and c.miss_reason in RISK_MISS_REASONS]

    @property
    def contradicted(self) -> list[ExternalClaim]:
        return [c for c in self.claims if c.verdict == CONTRADICT]

    @property
    def unsupported_claims(self) -> list[ExternalClaim]:
        return [c for c in self.claims if c.verdict == UNSUPPORTED]

    @property
    def nothing_to_judge(self) -> str | None:
        if not self.applicable:
            return self.not_applicable_reason or "deck_cites_no_external_fact"
        if self.measurement_status == "complete" and not self.grounded and not self.fact_score:
            return "retrieval_found_no_evidence"
        return None

    def to_dict(self) -> dict:
        from .claim_groups import group_claims
        serialized_claims = [c.to_dict() for c in self.claims]
        metric_groups = self.verification_groups or group_claims(serialized_claims)
        from .claim_dedup import VERSION as DEDUP_VERSION
        return {
            "available": self.available,
            "applicable": self.applicable,
            "not_applicable_reason": self.not_applicable_reason,
            "unavailable_reason": self.unavailable_reason,
            "measurement_status": self.measurement_status,
            "trigger": self.trigger,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "retriever": self.retriever,
            "claims_total": len(self.claims),
            "metric_groups": metric_groups,
            "metric_groups_total": len(metric_groups),
            "claims_before_dedup": sum(max(1, len(c.occurrences)) for c in self.claims),
            "dedup_version": DEDUP_VERSION,
            "entity_resolution": self.entity_resolution,
            "retrieval_stats": self.retrieval_stats,
            "judgment_stats": self.judgment_stats,
            "model_calls": self.model_calls,
            "claims_grounded": self.grounded,
            "fact_score": self.fact_score,
            "accuracy": (None if self.accuracy is None
                         else round(self.accuracy, 4)),
            "retrieval_coverage": (None if self.retrieval_coverage is None
                                   else round(self.retrieval_coverage, 4)),
            "low_confidence": self.low_confidence,
            "verdict_counts": {v: self._count(v) for v in VERDICTS},
            "miss_reason_counts": self.miss_reason_counts,
            "unverified_risks": [c.to_dict() for c in self.unverified_risks],
            "contradictions": [c.to_dict() for c in self.contradicted],
            "unsupported_claims": [
                c.to_dict() for c in self.unsupported_claims],
            "claims": serialized_claims,
            "errors": self.errors,
            "extraction_batches": self.extraction_batches,
            "extraction_batches_completed": self.extraction_batches_completed,
        }


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

def _shape_line_records(shape: dict) -> list[tuple[str, list[str]]]:
    text = (shape.get("text") or "").strip()
    line_records: list[tuple[str, list[str]]] = []
    for paragraph in shape.get("paragraphs") or []:
        line = str(paragraph.get("text") or "").strip()
        run_urls = _dedupe_urls(
            run.get("hyperlink")
            for run in (paragraph.get("runs") or [])
            if isinstance(run, dict))
        if line:
            line_records.append((line, run_urls))
    if line_records:
        return line_records
    return [(line.strip(), []) for line in text.splitlines() if line.strip()]


def deck_citations(state: dict) -> list[dict]:
    """Collect references declared in the presentation."""
    offset = page_offset(state)
    hits: list[dict] = []
    for slide in state.get("slides", []):
        page = int(slide.get("slide_index", 0)) + offset
        for shape in slide.get("shapes", []):
            shape_urls = _dedupe_urls(shape.get("hyperlinks") or [])
            for line, run_urls in _shape_line_records(shape):
                match = DECK_CITES_EXTERNAL.search(line) if line else None
                visible_urls = _urls_in_text(line)
                if not (match or visible_urls):
                    continue
                linked_urls = (run_urls or shape_urls) if match else []
                urls = _dedupe_urls(visible_urls + linked_urls)
                hits.append({
                    "citation_id": f"C{len(hits) + 1}",
                    "slide": page,
                    "text": line[:300],
                    "source_text": line[:300],
                    "marker": (
                        match.group(0)[:40] if match else "explicit_url"),
                    "urls": urls,
                    "slide_index": slide.get("slide_index"),
                })
    return hits


def _urls_in_text(text: str) -> list[str]:
    return _dedupe_urls(match.group(0) for match in URL_RE.finditer(text or ""))


def _dedupe_urls(values) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        url = str(value or "").strip().rstrip(
            ".,;:!?，。；：！？)]}】》")
        if not URL_RE.fullmatch(url) or url.lower() in seen:
            continue
        seen.add(url.lower())
        out.append(url)
    return out


def external_trigger(request_text: str | None,
                     state: dict) -> tuple[list[str], list[dict]]:
    """Determine whether the claim requires external verification."""
    reasons: list[str] = []
    if REQUEST_WANTS_EXTERNAL.search(request_text or ""):
        reasons.append("user_requested_external_source")
    citations = deck_citations(state)
    if citations:
        reasons.append("deck_cites_external_source")
    # Missing citations are not evidence that a deck contains no facts.
    # Screen every textual deck; extraction decides which claims need search.
    if any((shape.get("text") or "").strip() or
           any((paragraph.get("text") or "").strip()
               for paragraph in shape.get("paragraphs") or [])
           for slide in state.get("slides", [])
           for shape in slide.get("shapes", [])):
        reasons.append("deck_requires_fact_screening")
    return reasons, citations


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

EXTRACT_SYSTEM = (
    "你是事实核查的选题员。给定一份 PPT 的文字提纲，挑出其中**需要拿外部资料才能"
    "核实**的事实断言。你只做挑选和改写检索式，不做真假判断。"
)

EXTRACT_USER = """PPT 文字提纲（共 {pages} 页）：
<<<OUTLINE
{outline}
OUTLINE>>>

{cited}
{scope}

完整抽取当前页/片段中需要外部核验的事实断言，不做 Top-N 抽样。严格遵守：
- 只收**可以被外部公开资料证实或证伪**的断言：具体数字、市场规模、排名、时间、
  法规条款、产品参数、机构名称、已发生的事件。
- 优先收挂着出处的断言（「来源：XX」「据 XX 报道」），它们是 deck 自己声明要外部
  负责的内容。
- 不收：主观评价、设计口号、对未来的建议与规划、方法论描述、用户自己在需求里给
  定的内容、页面标题与栏目名。
- 不收无法界定真假的模糊说法（「行业高速增长」没有数字时不要收）。
- 产品身份即使没有数字也要收：谁开发/出品、是否开源、许可协议、支持哪些系统、
  运行形态（终端/CLI/IDE）。
- 公司/机构介绍即使没有数字或引用也要筛查：实际业务、产品服务、成立背景、
  所在地、资质、客户、合作关系、行业地位等可核实属性均应抽取。
  用户只提供名称不代表正文属性由用户提供；不得因名称陌生、缺少附件或没有数字
  就假定企业虚构或跳过检索。名称可能含简称或集团等修饰，检索时确认实体对应关系，
  不直接把近似名称视为同一实体。仅明确标为虚构/假设的内容不作为现实事实核验。
- 同一句话里的不同指标拆成多条（收入一条、经营利润一条），value 只填该条的数。
  不要把整段捆成一条，导致后半句的利润进不了核验。同一主体、期间、口径、指标、
  数值重复出现才去重；不同季度或不同口径必须保留。金额和同比增幅也分开核验。
- 自查当前页每个具体金额、比例、日期和产品属性是否都被抽取或属于上述排除范围。
  不能因已经抽到足够多条而跳过后面的经营利润等指标。

每条给出：
- text：断言原文（照抄，可截断到 100 字以内）
- slide：页码（整数）
- query：一条 8-30 字的检索词，含专名、年份/报告期和指标名，不要写成问句。
  数字类必须带上该条指标的具体数值和单位（如 1845.04亿元、713.86亿元）；
  没有数字的产品身份只写专名和属性（开源/许可/平台），不要编数字
- queries：2-4 条检索词（数字类同样带数值）；尽量含一条 site: 权威站定向。
  没有就给空数组
- entity / metric / geo / time / value / unit：结构化字段，没有就空字符串
- metric_aliases：该指标在财报、新闻里可能出现的其他写法（中英文均可，最多 4 个，
  如「经营利润」→「经营盈利」「operating profit」）。没有就给空数组
- key_terms：能证明资料说的就是这件事的 2-4 个短语（原文里会出现的写法，
  如「多文件编辑」「3倍」「邻苯二甲酸纤维素」）。不要只写主体名
- citation_id：若断言由下方某条页面出处负责，填写对应的 C 编号；否则空字符串
- cited_source：该断言在页面上声明的出处，没有就留空字符串
- why：一句话说明为什么它需要外部核验

只输出 JSON，不要任何其他文字：
{{"claims": [{{"text": "……", "slide": 3, "query": "……", "queries": [],
                "entity": "", "metric": "", "geo": "", "time": "",
                "value": "", "unit": "", "metric_aliases": [], "key_terms": [],
                "citation_id": "C1",
                "cited_source": "", "why": "……"}}]}}"""


def _outline(state: dict, offset: int | None = None) -> str:
    offset = page_offset(state) if offset is None else offset
    lines = []
    for slide in state.get("slides", []):
        texts = [re.sub(r"\s+", " ", (sh.get("text") or "").strip())
                 for sh in slide.get("shapes", [])]
        body = " | ".join(t for t in texts if t)
        lines.append(f"[第 {int(slide.get('slide_index', 0)) + offset} 页] {body}")
    return "\n".join(lines)


def extract_claims(state: dict, provider: Provider, citations: list[dict],
                   result: ExternalResult, *,
                   citation_only: bool = False) -> list[ExternalClaim]:
    """Extract all pages in bounded batches, preserving original page numbers."""
    offset = page_offset(state)
    context = _outline({"slides": state.get("slides", [])[:1]}, offset)[:1200]
    batches = []
    for slide in state.get("slides", []):
        body = " | ".join(str(sh.get("text") or "").strip()
                          for sh in slide.get("shapes", []) if sh.get("text"))
        if not body.strip():
            continue
        page = int(slide.get("slide_index", 0)) + offset
        page_citations = [c for c in citations if c.get("slide") == page]
        # Overlap keeps statements crossing a long-page boundary readable.
        for start in range(0, len(body), EXTRACT_CHUNK_CHARS - 300):
            chunk = body[start:start + EXTRACT_CHUNK_CHARS]
            batch = {"slides": [{"slide_index": slide.get("slide_index", 0),
                                  "shapes": [{"text": chunk}]}]}
            batches.append((batch, page_citations, page))
            if start + EXTRACT_CHUNK_CHARS >= len(body):
                break
    result.extraction_batches = len(batches)

    def extract_one(batch):
        fragment, refs, page = batch
        partial = ExternalResult()
        try:
            claims = _extract_chunk(fragment, provider, refs, partial,
                                    citation_only=citation_only, offset=offset,
                                    context=context)
            # Responses referring to context pages are not new claims.
            return [c for c in claims if c.slide == page], partial.errors
        except _RECOVERABLE_ERRORS as exc:
            return [], [f"第 {page} 页抽取失败: {type(exc).__name__}: {exc}"]

    if not batches:
        return []
    with ThreadPoolExecutor(max_workers=min(CLAIM_WORKERS, len(batches))) as pool:
        outcomes = list(pool.map(extract_one, batches))
    claims, seen = [], set()
    for items, errors in outcomes:
        result.errors.extend(errors)
        if not errors:
            result.extraction_batches_completed += 1
        for claim in items:
            key = (claim.slide, re.sub(r"\s+", "", claim.text).lower())
            if key not in seen:
                seen.add(key)
                claims.append(claim)
    from .claim_dedup import deduplicate_claims, normalize_entities
    result.entity_resolution = normalize_entities(claims, provider)
    return deduplicate_claims(claims)


def _format_extract_prompt_parts(
        citations: list[dict], *, citation_only: bool) -> tuple[str, str]:
    cited = ""
    if citations:
        listed = "\n".join(
            f"- {c['citation_id']}，第 {c['slide']} 页：{c['text']}"
            + (f"；URL：{'、'.join(c.get('urls') or [])}"
               if c.get("urls") else "")
            for c in citations)
        cited = "页面上已经声明了出处的句子（这些优先收）：\n" + listed + "\n"
    scope = ""
    if citation_only:
        scope = (
            "本次仅因 deck 自己声明外部出处而触发：优先收上述出处所负责的事实；"
            "其他页只收产品身份（谁开发、是否开源、许可协议、支持系统、运行形态），"
            "不要收其他页上没有出处的数字、排名或市场规模。\n")
    return cited, scope


def _request_extracted_claims(
        state: dict, offset: int | None, cited: str, scope: str,
        context: str, provider: Provider) -> list | None:
    user_prompt = (
        EXTRACT_USER.format(
            pages=len(state.get("slides", [])),
            outline=_outline(state, offset), cited=cited, scope=scope)
        + "\n全局主体背景（仅用于补全省略的主体，不抽取背景中的断言）：\n" + context
    )
    request = Request(
        system=EXTRACT_SYSTEM,
        user=user_prompt,
        max_tokens=EXTRACT_MAX_TOKENS,
        tags={"layer": "l2d", "stage": "extract",
              "prompt_version": PROMPT_VERSION},
    )
    data = extract_json(provider.complete(request))
    items = data.get("claims") if isinstance(data, dict) else data
    if not isinstance(items, list):
        retry = Request(
            system=request.system,
            user=request.user + "\n\n上一次输出不是有效 JSON，请只输出 "
                                "{\"claims\": [...]}。",
            max_tokens=request.max_tokens,
            tags={**request.tags, "retry": 1})
        data = extract_json(provider.complete(retry))
        items = data.get("claims") if isinstance(data, dict) else data
    return items if isinstance(items, list) else None


def _index_citations(
        citations: list[dict]) -> tuple[dict[str, dict], dict[int, list[dict]]]:
    by_id = {
        str(c.get("citation_id")): c for c in citations if c.get("citation_id")}
    by_page: dict[int, list[dict]] = {}
    for citation in citations:
        if citation.get("slide") is not None:
            by_page.setdefault(int(citation["slide"]), []).append(citation)
    return by_id, by_page


def _resolve_claim_citation(
        raw: dict, slide: int | None,
        citations_by_id: dict[str, dict],
        citations_by_page: dict[int, list[dict]]) -> dict | None:
    citation = citations_by_id.get(str(raw.get("citation_id") or "").strip())
    if citation is not None and int(citation.get("slide", -1)) != slide:
        citation = None
    page_citations = citations_by_page.get(slide, []) if slide is not None else []
    if citation is None and len(page_citations) == 1:
        citation = page_citations[0]
    return citation


def _short_field(raw: dict, key: str, limit: int) -> str:
    return str(raw.get(key) or "")[:limit]


def _extract_structured_fields(raw: dict) -> dict[str, str]:
    return {
        "entity": _short_field(raw, "entity", 80),
        "metric": _short_field(raw, "metric", 80),
        "geo": _short_field(raw, "geo", 80),
        "time": _short_field(raw, "time", 40),
        "value": _short_field(raw, "value", 40),
        "unit": _short_field(raw, "unit", 20),
    }


def _build_external_claim(
        raw: dict, text: str, slide: int | None,
        citation: dict | None, structured: dict[str, str],
) -> ExternalClaim:
    queries = [str(q).strip()[:200] for q in (raw.get("queries") or [])
               if str(q).strip()]
    fallback_q = queries[0] if queries else text
    query = str(raw.get("query") or fallback_q)[:120].strip()
    if query and query not in queries:
        queries = [query] + queries
    citation_dict = citation or {}
    cited_src = raw.get("cited_source") or citation_dict.get("source_text") or ""
    return ExternalClaim(
        text=text[:300], slide=slide, query=query, queries=queries[:4],
        cited_source=str(cited_src)[:300],
        citation_id=str(citation_dict.get("citation_id") or ""),
        cited_urls=list(citation_dict.get("urls") or [])[:8],
        why=_short_field(raw, "why", 200),
        entity=structured["entity"], metric=structured["metric"],
        geo=structured["geo"], time=structured["time"],
        value=structured["value"], unit=structured["unit"],
        structured=structured,
        metric_aliases=_string_list(raw.get("metric_aliases")),
        key_terms=_string_list(raw.get("key_terms")),
    )


def _coerce_extracted_claim(
        raw: object, citations_by_id: dict[str, dict],
        citations_by_page: dict[int, list[dict]],
        citation_only: bool, seen: set[str],
) -> tuple[ExternalClaim, bool] | None:
    if not isinstance(raw, dict):
        return None
    text = str(raw.get("text") or "").strip()
    if not text:
        return None
    try:
        slide = int(raw.get("slide"))
    except (TypeError, ValueError):
        slide = None
    citation = _resolve_claim_citation(
        raw, slide, citations_by_id, citations_by_page)
    structured = _extract_structured_fields(raw)
    is_identity = False
    if citation_only and citation is None:
        if not _is_identity_fact(text, structured):
            return None
        is_identity = True
    key = re.sub(r"[^\w\u4e00-\u9fff]+", "", text.lower())
    if key in seen:
        return None
    seen.add(key)
    return _build_external_claim(raw, text, slide, citation, structured), is_identity


def _extract_chunk(state: dict, provider: Provider, citations: list[dict],
                   result: ExternalResult, *, citation_only: bool = False,
                   offset: int | None = None, context: str = "") -> list[ExternalClaim]:
    cited, scope = _format_extract_prompt_parts(
        citations, citation_only=citation_only)
    items = _request_extracted_claims(
        state, offset, cited, scope, context, provider)
    if items is None:
        result.errors.append("claim 抽取未返回可解析 JSON")
        return []

    cited_claims: list[ExternalClaim] = []
    identity_claims: list[ExternalClaim] = []
    seen: set[str] = set()
    citations_by_id, citations_by_page = _index_citations(citations)
    for raw in items:
        parsed = _coerce_extracted_claim(
            raw, citations_by_id, citations_by_page, citation_only, seen)
        if parsed is None:
            continue
        claim, is_identity = parsed
        (identity_claims if is_identity else cited_claims).append(claim)
    return cited_claims + identity_claims


def _is_identity_fact(text: str, structured: dict | None = None) -> bool:
    blob = text
    if structured:
        blob = " ".join(
            [text] + [str(structured.get(key) or "") for key in
                      ("entity", "metric", "value", "unit")])
    return bool(_IDENTITY_FACT.search(blob))


def _string_list(value, limit: int = 4) -> list[str]:
    items = value if isinstance(value, list) else []
    return [str(a).strip()[:40] for a in items if str(a).strip()][:limit]


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

def _passage_tag(passage) -> str:
    tag = ("声明URL直取" if getattr(passage, "evidence_origin", "") == "declared_url"
           else "外部检索")
    features = getattr(passage, "features", None) or {}
    if (float(getattr(passage, "authority", 0) or 0) >= 1.0
            and features.get("entity") and features.get("metric")):
        tag += "；权威对应"
    return tag


def _miss_reason(claim: ExternalClaim) -> str:
    trace = claim.retrieval_trace or {}
    if trace.get('retrieval_errors'):
        return 'retrieval_failed'
    paper = trace.get('paper_identity') or (trace.get('declared_url') or {}).get('paper_identity') or {}
    if not claim.passages and paper:
        if paper.get('status') == 'different_identifier':
            return 'paper_identity_mismatch'
        if paper.get('status') == 'unverified':
            return 'paper_identity_unverified'
        if paper.get('status') == 'no_readable_document':
            return 'paper_not_located'
    ranking = (trace.get("ranking")
               or (trace.get("declared_url") or {}).get("ranking") or {})
    code = str(ranking.get("miss_reason") or "")
    if not code and not claim.passages:
        return "no_candidates"
    return "judged_not_covered" if code == 'adequate' else code or 'evidence_incomplete'


def _judge(claim: ExternalClaim, provider: Provider,
           result: ExternalResult) -> None:
    from .factcheck_prompts import VERIFY_SYSTEM, VERIFY_USER
    import json
    if not claim.passages:
        claim.verdict = NOT_FOUND
        claim.evidence = "检索无命中"
        claim.miss_reason = _miss_reason(claim)
        return
    passages = "\n\n".join(
        f"[{i + 1}] {_passage_tag(p)}"
        f"；来源 {p.source}"
        f"{f'（{p.url}）' if getattr(p, 'url', '') else ''}\n{p.text[:800]}"
        for i, p in enumerate(claim.passages))
    claim.numeric_check = []
    from .coverage import requirements
    from .papers import inspect as inspect_paper
    request = Request(
        system=VERIFY_SYSTEM,
        user=VERIFY_USER.format(
            claim=claim.text,
            context=json.dumps(claim.structured or {
                "entity": claim.entity, "metric": claim.metric,
                "time": claim.time, "value": claim.value,
                "unit": claim.unit}, ensure_ascii=False),
            cited_source=claim.cited_source or "未声明",
            cited_urls="；".join(claim.cited_urls) or "未声明",
            passages=passages,
            numeric=json.dumps(claim.numeric_check, ensure_ascii=False))
            + '\nCoverage requirements: ' + json.dumps(requirements(claim.text), ensure_ascii=False)
            + '\nPaper identity (not factual evidence): ' + \
                                 json.dumps(inspect_paper(claim, claim.passages), ensure_ascii=False),
        max_tokens=JUDGE_MAX_TOKENS,
        tags={"layer": "l2d", "stage": "judge",
              "evidence_version": "body-coverage-4",
              "prompt_version": PROMPT_VERSION},
    )
    data = extract_json(provider.complete(request))
    if not isinstance(data, dict):
        retry = Request(system=request.system,
                        user=request.user + "\n上一次不是有效 JSON，只输出 JSON。",
                        max_tokens=request.max_tokens,
                        tags={**request.tags, "retry": 1})
        data = extract_json(provider.complete(retry))
    _apply_judgment(claim, data, result)
    if claim.miss_reason == 'quote_invalid':
        repair = Request(system=request.system,
            user=request.user + '\nYour previous quote was not an exact substring. '
                 'Re-evaluate independently. Copy one contiguous quote verbatim, preserving '
                 'spaces and punctuation; otherwise return not_found. Do not force support.',
            max_tokens=request.max_tokens, tags={**request.tags, 'stage': 'quote_repair'})
        repaired = extract_json(provider.complete(repair))
        _apply_judgment(claim, repaired, result)
        claim.judgment_trace['quote_repair_attempted'] = True


def _check_quote_and_source_contract(
        claim: ExternalClaim, label: str, evidence: str,
) -> tuple[str, str, str]:
    failure = ''
    # Enforce the evidence contract, not just the prompt's instruction.
    from .evidence_contract import locate_quote
    located, normalized = locate_quote(evidence, claim.passages)
    if label != NOT_FOUND and not located:
        label = NOT_FOUND
        failure = 'quote_invalid'
        claim.reason = "判定引用无法在提供的证据中逐字定位；" + claim.reason
        evidence = ""
    elif label != NOT_FOUND:
        evidence = located
        if normalized:
            claim.judgment_trace['quote_whitespace_normalized'] = True
    has_declared_evidence = any(
        getattr(passage, "evidence_origin", "") == "declared_url"
        for passage in claim.passages)
    if label == UNSUPPORTED and (
            not claim.cited_urls or not has_declared_evidence or not evidence):
        label = NOT_FOUND
        failure = 'source_contract_rejected'
        evidence = ""
    return label, evidence, failure


def _check_paper_and_scope_guards(
        claim: ExternalClaim, label: str, evidence: str, failure: str,
) -> tuple[str, str, str]:
    if label in (SUPPORT, CONTRADICT) and evidence:
        from .papers import inspect as inspect_paper, profile
        quoted = [p for p in claim.passages if evidence in p.text[:800]]
        identity = inspect_paper(claim, quoted)
        if identity:
            claim.judgment_trace['paper_identity'] = identity
        if profile(claim)['bibliographic'] and identity.get('status') != 'matched_identifier':
            claim.judgment_trace['paper_identity_rejected'] = {
                'raw_label': label, 'raw_quote': evidence, 'raw_reason': claim.reason}
            label = NOT_FOUND
            failure = (
                'paper_identity_mismatch'
                if identity.get('status') == 'different_identifier'
                else 'paper_identity_unverified'
            )
            evidence = ''
            claim.confidence = None
            claim.reason = '未确认引用正文属于声明 DOI 对应的论文，不能据此判定该书目信息。'
    if label in (SUPPORT, CONTRADICT) and evidence:
        from .scope_alignment import (
            quote_basis_conflict, quote_period_conflict, quote_year_conflict,
        )
        if (quote_basis_conflict(claim, evidence)
                or quote_year_conflict(claim, evidence)
                or quote_period_conflict(claim, evidence)):
            claim.judgment_trace['scope_guard'] = {
                'raw_label': label, 'raw_quote': evidence,
                'raw_reason': claim.reason,
                'reason': 'explicit_year_period_or_basis_mismatch',
            }
            label = NOT_FOUND
            failure = 'scope_mismatch'
            evidence = ''
            claim.confidence = None
            claim.reason = '引用与断言的明确年份、报告期或统计口径不一致，不能据此支持或反对。'
    return label, evidence, failure


def _check_support_coverage(
        claim: ExternalClaim, data: dict,
        label: str, evidence: str, failure: str,
) -> tuple[str, str, str]:
    if label != SUPPORT:
        return label, evidence, failure
    from .coverage import validate
    coverage = validate(claim, data)
    claim.judgment_trace['coverage'] = coverage
    if not coverage['complete']:
        claim.judgment_trace['coverage_rejected'] = {
            'raw_label': label, 'raw_quote': evidence, 'raw_reason': claim.reason}
        label = NOT_FOUND
        failure = 'coverage_incomplete'
        evidence = ''
        claim.confidence = None
        claim.reason = '尚未完成全部限定条件的证据覆盖检查；不能把局部证据当作整条断言的支持。'
    return label, evidence, failure


def _resolve_judgment_miss_reason(
        claim: ExternalClaim, data: dict, failure: str) -> str:
    if failure:
        return failure
    if claim.retrieval_trace.get('retrieval_errors'):
        return 'retrieval_failed'
    category = str(data.get('missing_category') or '')
    mapped = {
        'unrelated': 'evidence_unrelated',
        'incomplete': 'evidence_incomplete',
        'conflicting': 'evidence_conflict',
    }.get(category)
    if category == 'incomplete':
        from .papers import inspect as inspect_paper
        if inspect_paper(claim, claim.passages).get('status') == 'matched_identifier':
            mapped = 'paper_data_incomplete'
    return mapped or _miss_reason(claim)


def _finalize_judgment_fields(
        claim: ExternalClaim, data: dict,
        label: str, evidence: str, failure: str) -> None:
    if label != NOT_FOUND and evidence:
        from .normalize import quantities
        if quantities(claim.text):
            # Keep the original model explanation for audit only, not display.
            claim.judgment_trace['unvalidated_model_reason'] = claim.reason
            claim.reason = {
                'support': '所引原文支持该断言；数值和单位见原文引用。',
                'contradict': '所引原文与该断言不一致；数值和单位见原文引用。',
                'unsupported': '所引声明来源不支持该断言的归属或含义。',
            }[label]
    identity = claim.judgment_trace.get('paper_identity') or {}
    if (label in (SUPPORT, CONTRADICT)
            and identity.get('expected_dois')
            and identity.get('status') != 'matched_identifier'):
        note = (
            '引用正文的明确 DOI 与声明 DOI 不同'
            if identity.get('status') == 'different_identifier'
            else '尚未确认引用正文属于声明 DOI 对应论文'
        )
        claim.reason += '；引用身份提示：' + note + '，事实判定不代表出处核验通过。'
    claim.verdict = label
    claim.evidence = evidence
    claim.miss_reason = (
        _resolve_judgment_miss_reason(claim, data, failure)
        if label == NOT_FOUND else ''
    )


def _apply_judgment(claim, data, result):
    """Identical evidence contract for single and batch verdicts."""
    label = (str(data.get("label") or "").strip().lower()
             if isinstance(data, dict) else "")
    if label not in VERDICTS:
        result.errors.append(f"断言未获有效判定：{claim.text[:40]}")
        return
    evidence = str(data.get("evidence") or "") if isinstance(data, dict) else ""
    claim.reason = str(data.get("reason") or "")[:600]
    confidence = data.get("confidence")
    if isinstance(confidence, (int, float)) and 0 <= confidence <= 1:
        claim.confidence = float(confidence)
    label, evidence, failure = _check_quote_and_source_contract(
        claim, label, evidence)
    label, evidence, failure = _check_paper_and_scope_guards(
        claim, label, evidence, failure)
    label, evidence, failure = _check_support_coverage(
        claim, data, label, evidence, failure)
    _finalize_judgment_fields(claim, data, label, evidence, failure)


def recover_from_pool(claim, shared, provider, result):
    """One independent retry when peers provide different candidate evidence."""
    from dataclasses import asdict
    found = shared.retrieve(claim, MAX_PASSAGES, require_adequate=False)
    if not found:
        return False
    passages, trace = found
    before = {(p.url, p.text) for p in claim.passages}
    if {(p.url, p.text) for p in passages} == before:
        return False
    prior = {'verdict': claim.verdict, 'miss_reason': claim.miss_reason,
             'reason': claim.reason, 'passages': [asdict(p) for p in claim.passages]}
    claim.passages = passages
    claim.verdict, claim.evidence, claim.reason, claim.miss_reason = None, '', '', ''
    claim.confidence = None
    claim.retrieval_trace['cross_page_recovery'] = {**trace, 'prior': prior}
    claim.judgment_trace['cross_page_recovery'] = True
    _judge(claim, provider, result)
    return True


def _retrieve_claims(claims: list[ExternalClaim], retriever: Retriever,
                     provider: Provider, result: ExternalResult) -> None:
    def retrieve_one(claim: ExternalClaim) -> str | None:
        prior = getattr(claim, "_task_pool_prior", None)
        error = None
        try:
            claim.passages = retrieve_passages(
                retriever, claim, k=MAX_PASSAGES, provider=provider)
        except _RECOVERABLE_ERRORS as exc:
            claim.passages = []
            claim.retrieval_trace["retrieval_errors"] = [type(exc).__name__]
            error = (
                f"检索失败（{claim.query[:40]}）: "
                f"{type(exc).__name__}: {exc}")
        if prior and isinstance(claim.retrieval_trace, dict):
            claim.retrieval_trace["task_pool_prior"] = prior
        return error

    workers = min(CLAIM_WORKERS, len(claims)) or 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        errors = list(pool.map(retrieve_one, claims))
    result.errors.extend(error for error in errors if error)


def _judge_indices(claims: list[ExternalClaim], batches: list[list[int]],
                   provider: Provider, result: ExternalResult,
                   shared) -> tuple[list, list]:
    from .batch_judge import judge_metric_group, CountingProvider

    group_stats: list[dict] = []

    def judge_one(indices: list[int]) -> tuple[str, str] | None:
        counted = CountingProvider(provider)
        stats: dict = {}
        try:
            members = [claims[i] for i in indices]
            stats = judge_metric_group(members, counted, result)
            for claim in members:
                if claim.verdict == NOT_FOUND and shared is not None:
                    if recover_from_pool(claim, shared, counted, result):
                        stats["cross_page_retries"] = stats.get("cross_page_retries", 0) + 1
        except ProviderUnavailable as exc:
            return "provider", str(exc)
        except _RECOVERABLE_ERRORS as exc:
            return "error", f"判定失败: {type(exc).__name__}: {exc}"
        finally:
            group_stats.append({**stats, "model_calls": counted.calls})
        return None

    if not batches:
        return [], group_stats
    workers = min(JUDGE_WORKERS, len(batches))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(judge_one, batches))
    return outcomes, group_stats


def _provider_failure(outcomes) -> str | None:
    for outcome in outcomes:
        if outcome and outcome[0] == "provider":
            return outcome[1]
    return None


def _record_judgment_errors(outcomes, result: ExternalResult) -> None:
    for outcome in outcomes:
        if outcome and outcome[0] == "error":
            result.errors.append(outcome[1])


def _extract_and_filter_l2d_claims(
        state: dict, provider: Provider, citations: list[dict],
        reasons: list[str], result: ExternalResult,
) -> list[ExternalClaim] | None:
    try:
        claims = extract_claims(
            state, provider, citations, result,
            citation_only=(reasons == ["deck_cites_external_source"]))
    except ProviderUnavailable as exc:
        result.unavailable_reason = str(exc)
        return None
    except _RECOVERABLE_ERRORS as exc:
        result.unavailable_reason = f"claim 抽取失败: {type(exc).__name__}: {exc}"
        return None

    result.claims = claims
    if result.errors:
        result.measurement_status = "degraded"
        result.unavailable_reason = "断言抽取不完整：" + "; ".join(result.errors)
        return None
    if not claims:
        result.available = True
        result.applicable = False
        result.not_applicable_reason = "未抽出任何需要外部核验的事实断言"
        result.measurement_status = "complete_not_applicable"
        return None
    return claims


def _prepare_l2d_units_and_backend(
        claims: list[ExternalClaim], provider: Provider, state: dict,
        retriever: Retriever, result: ExternalResult,
) -> tuple[dict, list | None, object] | None:
    from .fact_score import policy
    from .fact_review import prepare_units
    try:
        fact_policy = policy()
        fact_units = None
        if fact_policy['enabled']:
            result.fact_score = {
                'version': fact_policy['version'], 'status': 'pending',
                'rating_eligible': False, 'rating_reason': 'incomplete',
            }
            fact_units = prepare_units(claims, provider, state)
    except _RECOVERABLE_ERRORS as exc:
        result.fact_score = {
            'status': 'error', 'rating_eligible': False,
            'rating_reason': 'fact_preparation_failed',
        }
        result.measurement_status = 'degraded'
        result.unavailable_reason = f'事实计分单元准备失败: {type(exc).__name__}: {exc}'
        return None

    backend = getattr(retriever, "delegate", retriever)
    from .cross_page import candidate_groups, assign_groups
    result.verification_groups = candidate_groups(claims, provider)
    assign_groups(claims, result.verification_groups)
    result.retriever = retriever_to_dict(retriever)
    return fact_policy, fact_units, backend


def _partition_pool_settled_claims(
        claims: list[ExternalClaim], judgment_batches: list[list[int]],
        task_key: str, pool_info: dict,
) -> tuple[list[ExternalClaim], list[list[int]]]:
    from .task_pool import release_for_web, settled_without_web
    retry = [i for i, claim in enumerate(claims) if not settled_without_web(claim)]
    kept_support = 0
    for claim in claims:
        declared = (claim.retrieval_trace.get("declared_url") or {}).get("matched")
        if claim.verdict == SUPPORT and not declared:
            claim.retrieval_trace["task_pool"] = {
                "kept": "support",
                "task_id": task_key,
                "documents": pool_info["documents_before"],
            }
            kept_support += 1
    for index in retry:
        release_for_web(claims[index])
    pool_info["kept"] = len(claims) - len(retry)
    pool_info["kept_support"] = kept_support
    pool_info["researched"] = len(retry)
    retry_set = set(retry)
    web_batches = [
        [i for i in batch if i in retry_set]
        for batch in judgment_batches
    ]
    return [claims[i] for i in retry], [b for b in web_batches if b]


def _run_task_pool_prepass(
        claims: list[ExternalClaim], judgment_batches: list[list[int]],
        evidence_pool, task_key: str, fetch_dir: str | None,
        pool_info: dict, provider: Provider, result: ExternalResult,
        group_stats: list[dict],
) -> tuple[list[ExternalClaim], list[list[int]], str | None]:
    if evidence_pool is None:
        return claims, judgment_batches, None
    if not pool_info["documents_before"]:
        pool_info["kept_support"] = 0
        pool_info["researched"] = len(claims)
        return claims, judgment_batches, None

    pool_backend = evidence_pool.retriever(task_key, fetch_dir)
    pool_view: Retriever = pool_backend
    if any(claim.cited_urls for claim in claims):
        pool_view = citation_aware_retriever(pool_backend, cache_dir=fetch_dir)
    errors_before = len(result.errors)
    _retrieve_claims(claims, pool_view, provider, result)
    outcomes, stats = _judge_indices(
        claims, judgment_batches, provider, result, None)
    group_stats.extend(stats)
    failed = _provider_failure(outcomes)
    if failed:
        return [], [], failed
    result.errors = result.errors[:errors_before]
    web_claims, web_batches = _partition_pool_settled_claims(
        claims, judgment_batches, task_key, pool_info)
    return web_claims, web_batches, None


def _run_web_retrieval_and_judge(
        claims: list[ExternalClaim], web_claims: list[ExternalClaim],
        web_batches: list[list[int]], retriever: Retriever, backend,
        provider: Provider, result: ExternalResult,
        group_stats: list[dict],
) -> str | None:
    if web_claims:
        if hasattr(backend, 'prepare_claims'):
            backend.prepare_claims(web_claims)
        _retrieve_claims(web_claims, retriever, provider, result)
    if hasattr(backend, 'finalize_claims'):
        backend.finalize_claims(claims, k=MAX_PASSAGES)
    shared = getattr(backend, '_shared', None)
    if shared is not None:
        for claim in claims:
            shared.add(claim, claim.passages)
    if web_claims:
        outcomes, stats = _judge_indices(
            claims, web_batches, provider, result, shared)
        group_stats.extend(stats)
        failed = _provider_failure(outcomes)
        if failed:
            return failed
        _record_judgment_errors(outcomes, result)
    return None


def _finalize_l2d_result(
        claims: list[ExternalClaim], metric_groups: list[dict],
        judgment_batches: list[list[int]], experimental_deck_batches: bool,
        group_stats: list[dict], backend, fact_units: list | None,
        fact_policy: dict, provider: Provider,
        result: ExternalResult,
) -> ExternalResult:
    from .fact_review import assess_gaps
    scheduling = (
        'experimental_deck_batches'
        if experimental_deck_batches else 'metric_groups'
    )
    stat_keys = {k for item in group_stats for k in item}
    result.judgment_stats = {
        'metric_groups': len(metric_groups),
        'judgment_batches': len(judgment_batches),
        'scheduling': scheduling,
        **{key: sum(item.get(key, 0) for item in group_stats) for key in stat_keys},
    }
    unjudged = [c for c in claims if c.verdict not in VERDICTS]
    if unjudged:
        result.measurement_status = "degraded"
        result.unavailable_reason = (
            f"{len(unjudged)}/{len(claims)} 条断言未获判定，canonical L2d 不发布")
        return result
    if hasattr(backend, 'usage_summary'):
        result.retrieval_stats = backend.usage_summary()
    if fact_units is not None:
        try:
            result.fact_score = assess_gaps(claims, fact_units, provider, fact_policy)
        except _RECOVERABLE_ERRORS as exc:
            result.fact_score.update(
                status='error', rating_eligible=False,
                rating_reason='fact_gap_review_failed')
            result.measurement_status = 'degraded'
            result.unavailable_reason = f'事实证据缺口审查失败: {type(exc).__name__}: {exc}'
            return result
    result.available = True
    result.measurement_status = "complete"
    return result


def _ingest_task_pool_finally(
        evidence_pool, task_key: str, fetch_dir: str | None,
        pool_info: dict, result: ExternalResult) -> None:
    if evidence_pool is None:
        return
    try:
        pool_info["ingested"] = evidence_pool.ingest_cache(task_key, fetch_dir)
        pool_info["documents_after"] = evidence_pool.count(task_key)
    except _RECOVERABLE_ERRORS as exc:
        pool_info["ingest_error"] = f"{type(exc).__name__}: {exc}"
    result.retrieval_stats = {**result.retrieval_stats, "task_pool": pool_info}
    result.retriever = {
        **result.retriever,
        "task_pool": {
            "task_id": task_key,
            "documents": pool_info.get(
                "documents_after", pool_info.get("documents_before", 0)),
        },
    }


def run_l2d(state: dict, provider: Provider, *,
            retriever: Retriever | None = None,
            request_text: str | None = None,
            cache_dir: str | None = None,
            task_id: str | None = None,
            experimental_deck_batches: bool = False) -> ExternalResult:
    """Review external claims against retrieved evidence and record retrieval failures."""
    result = ExternalResult(model=getattr(provider, "model", None))
    from .telemetry import MeasuredProvider
    provider = MeasuredProvider(provider)
    result.model_calls = provider.records
    retriever = retriever or NullRetriever()

    reasons, citations = external_trigger(request_text, state)
    result.trigger = reasons
    result.retriever = retriever_to_dict(retriever)
    if not reasons:
        result.available = True
        result.applicable = False
        result.not_applicable_reason = (
            "无可筛查文字、无外部出处且用户未要求外部核验")
        result.measurement_status = "complete_not_applicable"
        return result

    if any(citation.get("urls") for citation in citations):
        retriever = citation_aware_retriever(retriever, cache_dir=cache_dir)
    result.retriever = retriever_to_dict(retriever)
    if not getattr(retriever, "available", False):
        result.unavailable_reason = getattr(
            retriever, "reason", "无可用检索源")
        return result

    claims = _extract_and_filter_l2d_claims(
        state, provider, citations, reasons, result)
    if claims is None:
        return result

    prepared = _prepare_l2d_units_and_backend(
        claims, provider, state, retriever, result)
    if prepared is None:
        return result
    fact_policy, fact_units, backend = prepared

    from .batch_judge import plan_judgment_batches
    from .task_pool import open_task_pool

    metric_groups = result.verification_groups
    # Cross-group batching is experimental: frozen-evidence paid evaluation
    # showed verdict drift. Preserve default request boundaries until validated.
    judgment_batches = (plan_judgment_batches(claims, metric_groups)
                        if experimental_deck_batches else
                        [group['claim_indices'] for group in metric_groups])
    task_key = str(task_id or "").strip()
    try:
        evidence_pool = open_task_pool() if task_key else None
    except _RECOVERABLE_ERRORS:
        evidence_pool = None
    fetch_dir = cache_dir or getattr(backend, "cache_dir", None)
    pool_info = {"task_id": task_key, "enabled": evidence_pool is not None}
    if evidence_pool is not None:
        pool_info["documents_before"] = evidence_pool.count(task_key)

    group_stats: list[dict] = []
    try:
        web_claims, web_batches, failed = _run_task_pool_prepass(
            claims, judgment_batches, evidence_pool, task_key,
            fetch_dir, pool_info, provider, result, group_stats)
        if failed:
            result.unavailable_reason = failed
            result.measurement_status = "degraded"
            return result

        failed = _run_web_retrieval_and_judge(
            claims, web_claims, web_batches, retriever, backend,
            provider, result, group_stats)
        if failed:
            result.unavailable_reason = failed
            result.measurement_status = "degraded"
            return result

        return _finalize_l2d_result(
            claims, metric_groups, judgment_batches,
            experimental_deck_batches, group_stats, backend,
            fact_units, fact_policy, provider, result)
    finally:
        _ingest_task_pool_finally(
            evidence_pool, task_key, fetch_dir, pool_info, result)
