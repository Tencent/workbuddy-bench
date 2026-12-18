"""Value-neutral evidence recall and scope-first ranking, with auditable features.

Reject exclusively different years, retain unknown/mixed-year comparisons for
the verifier. Matching the disputed value never earns a ranking bonus.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .normalize import Quantity, normalize_text, quantities, quantity_matches
from .retrieval import Passage, rank_passages

RANK_VERSION = "rank-4.1-local-scope"
RECALL_K = 20
PER_URL = 2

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

# Mixed-year comparisons remain ambiguous; the verifier must resolve their scope.
_TIME_GRAINS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("q1", ("第一季", "一季度", "第1季", "1q", "q1")),
    ("q2", ("第二季", "二季度", "第2季", "2q", "q2")),
    ("q3", ("第三季", "三季度", "第3季", "3q", "q3")),
    ("q4", ("第四季", "四季度", "第4季", "4q", "q4")),
    ("h1", ("上半年", "中期", "h1", "1h")),
    ("h2", ("下半年", "h2", "2h")),
)
_YEAR_GRAIN = ("全年", "全年度", "年度业绩", "年报")

_ENTITY_SUFFIX = re.compile(
    r"(控股|集团|股份有限公司|有限责任公司|有限公司|股份|公司|科技|"
    r"研究团队|团队|课题组|研究组|"
    r"holdings?|group|limited|ltd\.?|inc\.?|corp\.?|co\.?)$", re.I)
_ENTITY_SPLIT = re.compile(
    r"[/、,，;；|()（）]|(?<=[\u4e00-\u9fff])\s+|\s+(?=[\u4e00-\u9fff])")
_METRIC_SPLIT = re.compile(r"[及和与、/,，;；]|以及|及其")
_METRIC_NOISE = re.compile(
    r"(?:19|20)\d{2}\s*年?|第?[一二三四1-4]\s*季度?|上半年|下半年|全年|年度|"
    r"中期|同比|环比|增长率?|增速|增幅|下降|提升|变化|规模为|达到?|约")


@dataclass
class ClaimSpec:
    entity_terms: list[str] = field(default_factory=list)
    metric_groups: list[tuple[str, ...]] = field(default_factory=list)
    quantities: list[Quantity] = field(default_factory=list)
    lexical: str = ""
    key_terms: list[str] = field(default_factory=list)
    time_grain_ids: tuple[str, ...] = ()
    time_label: str = ""
    scope_text: str = ""

    def to_dict(self) -> dict:
        return {
            "entity_terms": self.entity_terms,
            "metric_groups": [list(group[:4]) for group in self.metric_groups],
            "quantities": [q.raw for q in self.quantities],
            "key_terms": self.key_terms,
            "time_grain_ids": list(self.time_grain_ids),
            "time_label": self.time_label,
        }


def _extract_entity_terms(claim: object, structured: dict) -> list[str]:
    entity = str(structured.get("entity") or getattr(claim, "entity", "") or "")
    entity_terms: list[str] = []
    lower_seen: set[str] = set()
    candidates = [entity.strip()]
    for part in _ENTITY_SPLIT.split(entity):
        part = part.strip()
        candidates += [part, _ENTITY_SUFFIX.sub("", part).strip()]
    for value in candidates:
        low = value.lower()
        if len(value) >= 2 and low not in lower_seen:
            entity_terms.append(value)
            lower_seen.add(low)
    return entity_terms


def _extract_metric_groups(claim: object, structured: dict) -> tuple[list[tuple[str, ...]], str]:
    metric = str(structured.get("metric") or getattr(claim, "metric", "") or "")
    raw_metrics = [_METRIC_NOISE.sub("", part).strip() for part in _METRIC_SPLIT.split(metric)]
    groups: list[tuple[str, ...]] = []
    seen: set[str] = set()
    for term in raw_metrics:
        if len(term) >= 2 and term.lower() not in seen:
            groups.append((term,))
            seen.add(term.lower())
    raw_aliases = getattr(claim, "metric_aliases", None) or []
    aliases = tuple(dict.fromkeys(
        s for s in (str(a).strip() for a in raw_aliases) if s and s.lower() not in seen
    ))
    if aliases and len(groups) == 1:
        groups[0] = groups[0] + aliases
    elif aliases:
        groups.append(aliases)
    return groups, metric


def _extract_unique_quantities(text: str, structured: dict) -> list[Quantity]:
    values = quantities(f"{structured.get('value') or ''}{structured.get('unit') or ''} {text}")
    unique_values: list[Quantity] = []
    for quantity in values:
        if not any(quantity_matches(quantity, seen_q) for seen_q in unique_values):
            unique_values.append(quantity)
    return unique_values


def claim_spec(claim: object, structured: dict | None = None) -> ClaimSpec:
    structured = dict(structured or getattr(claim, "structured", None) or {})
    text = str(getattr(claim, "text", "") or "")
    entity_terms = _extract_entity_terms(claim, structured)
    groups, metric = _extract_metric_groups(claim, structured)
    unique_values = _extract_unique_quantities(text, structured)

    raw_keys = getattr(claim, "key_terms", None) or []
    key_terms = list(dict.fromkeys(
        s for s in (str(t).strip() for t in raw_keys) if len(s) >= 2
    ))[:4]

    lexical_parts = entity_terms + [term for group in groups for term in group[:3]]
    lexical_parts += key_terms + [text, str(getattr(claim, "query", "") or "")]
    lexical = " ".join(dict.fromkeys(p for p in lexical_parts if p))
    time_label = str(structured.get("time") or getattr(claim, "time", "") or "")
    time_grain_ids = _grain_ids(time_label)
    # Retrieval must be neutral to the asserted value, including key phrases.
    from .query_plan import strip_values
    key_terms = list(dict.fromkeys(t for t in (strip_values(k) for k in key_terms) if t))
    lexical = strip_values(lexical)
    return ClaimSpec(
        entity_terms, groups, unique_values, lexical, key_terms,
        time_grain_ids, time_label, text + ' ' + metric)


def _token_in(haystack: str, token: str) -> bool:
    token = normalize_text(token).lower()
    if not token:
        return False
    if re.fullmatch(r"[a-z0-9]+", token):
        return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z])",
                         haystack) is not None
    return token in haystack


def _grain_ids(text: str) -> tuple[str, ...]:
    low = normalize_text(text).lower()
    found = []
    for grain_id, tokens in _TIME_GRAINS:
        if any(_token_in(low, token) for token in tokens):
            found.append(grain_id)
    return tuple(found)


def _passage_grains(text: str) -> set[str]:
    found = set(_grain_ids(text))
    low = normalize_text(text).lower()
    if any(_token_in(low, token) for token in _YEAR_GRAIN):
        found.add("year")
    return found


def _contains(haystack: str, term: str) -> bool:
    term = normalize_text(term).lower()
    if not term:
        return False
    if re.fullmatch(r"[a-z0-9&/\- ]+", term):
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])",
                         haystack) is not None
    return term in haystack


def _metric_contains(text, term):
    if _contains(text, term):
        return True
    # Same literal components in a different order, not synonym inference.
    parts = re.findall(r'[a-z][a-z0-9-]*|[\u4e00-\u9fff]+',
                       _METRIC_NOISE.sub('', normalize_text(term)).lower())
    return len(parts) > 1 and all(_contains(text, p) for p in parts)


def _year_match(text, label):
    expected = set(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', label))
    observed = set(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', text))
    if not expected or not observed:
        return 0.5
    if not expected & observed:
        return 0.0
    return 1.0 if observed <= expected else 0.5


def _time_feature(passage_text: str, spec: ClaimSpec) -> float:
    if not spec.time_grain_ids:
        return 0.0
    grains = _passage_grains(passage_text)
    if set(spec.time_grain_ids) & grains:
        return 1.0
    return 0.0 if grains else 0.5


def _value_and_quant_features(text: str, spec: ClaimSpec) -> tuple[float, float]:
    found = quantities(text)
    hits = [target for target in spec.quantities
            if any(quantity_matches(target, q) for q in found)]
    value = 1.0 if any(q.strong for q in hits) else (0.4 if hits else 0.0)
    target_kinds = {target.kind for target in spec.quantities}
    quantitative = float(any(q.kind != 'bare' and q.kind in target_kinds for q in found))
    return value, quantitative


def passage_features(passage: Passage, spec: ClaimSpec, max_bm25: float) -> dict:
    text = normalize_text(passage.text)
    low = text.lower()
    body_entity = (
        1.0 if spec.entity_terms and any(_contains(low, term) for term in spec.entity_terms)
        else 0.0
    )
    from .scope_alignment import binding
    local = binding(passage.text, spec, _contains, _metric_contains)
    entity = body_entity if local['local_entity'] is None else local['local_entity']
    metric = (
        sum(1 for group in spec.metric_groups if any(_metric_contains(low, t) for t in group))
        / len(spec.metric_groups)
    ) if spec.metric_groups else 0.0
    key = (
        sum(1 for term in spec.key_terms if _contains(low, term)) / len(spec.key_terms)
    ) if spec.key_terms else 0.0
    value, quantitative = _value_and_quant_features(text, spec)
    return {
        "bm25": round(passage.score / max_bm25, 4) if max_bm25 > 0 else 0.0,
        "bm25_raw": round(float(passage.score), 4),
        "entity": entity,
        "body_entity": body_entity,
        "entity_binding": local['binding'],
        "basis_conflict": local['local_basis_conflict'],
        "metric": round(metric, 4),
        "key": round(key, 4),
        "value": value,
        "quantitative": quantitative,
        "time": _time_feature(passage.text, spec),
        "year": _year_match(text, spec.time_label),
        "declared": 1.0 if passage.evidence_origin == "declared_url" else 0.0,
        "authority": float(passage.authority or 0.0),
    }


def tier_score(features: dict) -> float:
    """Score the source tier."""
    return round(
        1000 * float(features.get("entity") or 0)
        - 2000 * bool(features.get('basis_conflict'))
        + 100 * float(features.get("metric") or 0)
        + 20 * float(features.get("year", 0.5))
        + 10 * float(features.get("time") or 0)
        + 2 * float(features.get("quantitative") or 0)
        + 1 * float(features.get("key") or 0)
        + 0.01 * float(features.get("declared") or 0)
        + 0.001 * float(features.get("bm25") or 0)
        + 0.0001 * float(features.get("authority") or 0), 4)


def rerank(claim: object, candidates: list[Passage], k: int = 3, *,
           structured: dict | None = None,
           spec: ClaimSpec | None = None) -> tuple[list[Passage], dict]:
    """Reorder passages by evidence quality."""
    spec = spec or claim_spec(claim, structured)
    max_bm25 = max((p.score for p in candidates), default=0.0)
    scored: list[Passage] = []
    for passage in candidates:
        features = passage_features(passage, spec, max_bm25)
        if (passage.features or {}).get('document_identity'):
            features['document_identity'] = passage.features['document_identity']
        if features['year'] == 0.0:
            continue
        scored.append(Passage(
            text=passage.text, source=passage.source,
            score=tier_score(features),
            locator=passage.locator, retrieved_at=passage.retrieved_at,
            url=passage.url, authority=passage.authority,
            evidence_origin=passage.evidence_origin,
            declared_url=passage.declared_url, features=features))
    scored.sort(key=lambda p: -p.score)
    ranked = _cap_per_url(scored, k)
    info = {
        "rank_version": RANK_VERSION,
        "candidates": len(candidates),
        "year_rejected": len(candidates) - len(scored),
        "spec": spec.to_dict(),
        "adequate": adequate(ranked, spec),
    }
    info["miss_reason"] = miss_reason(ranked, info, spec)
    return ranked, info


def rank_evidence(claim: object, chunks: list[Passage], k: int = 3, *,
                  structured: dict | None = None) -> tuple[list[Passage], dict]:
    spec = claim_spec(claim, structured)
    candidates = rank_passages(spec.lexical, chunks, k=max(RECALL_K, k))
    return rerank(claim, candidates, k, spec=spec)


def adequate(passages: list[Passage], spec: ClaimSpec) -> bool:
    """Check whether retrieved evidence is sufficient for review."""
    return any(_passage_adequate(p.features or {}, spec) for p in passages)


def _passage_adequate(features: dict, spec: ClaimSpec) -> bool:
    if features.get('basis_conflict'):
        return False
    if spec.entity_terms and not features.get("entity"):
        return False
    if features.get('year', 0.5) == 0.0:
        return False
    value = float(features.get("value") or 0)
    if spec.time_grain_ids:
        if float(features.get("time") or 0) == 1.0 and (
                features.get("metric") or float(features.get("key") or 0) >= 0.5):
            return True
        return False
    if spec.quantities:
        weak_ok = value > 0 and not spec.metric_groups
        return bool(features.get("metric")) or weak_ok
    if spec.key_terms:
        return float(features.get("key") or 0) >= 0.5
    return bool(features.get("bm25_raw"))


def _has_feature_truthy(features: list[dict], key: str) -> bool:
    return any(bool(f.get(key)) for f in features)


def _has_feature_ge(features: list[dict], key: str, threshold: float) -> bool:
    return any(float(f.get(key) or 0) >= threshold for f in features)


def _feature_gap_reason(features: list[dict], spec: ClaimSpec) -> str:
    has_metric = _has_feature_truthy(features, "metric")
    if spec.metric_groups and not has_metric and _has_feature_truthy(features, "body_entity"):
        return 'metric_absent'
    if spec.entity_terms and not _has_feature_truthy(features, "entity"):
        return "entity_absent"
    if spec.quantities and spec.metric_groups and has_metric and not _has_feature_truthy(features, "value"):
        return "value_absent"
    if (spec.time_grain_ids and has_metric
            and not _has_feature_ge(features, "time", 1.0)
            and not _has_feature_ge(features, "value", 1.0)):
        return "time_absent"
    if spec.metric_groups and not has_metric:
        return "metric_absent"
    return "weak_match"


def miss_reason(ranked: list[Passage], info: dict, spec: ClaimSpec) -> str:
    """Explain why the evidence was insufficient."""
    if not ranked and info.get('year_rejected'):
        return 'year_mismatch'
    if not info.get("candidates") or not ranked:
        return "no_candidates"
    if info.get('adequate'):
        return 'adequate'
    features = [p.features or {} for p in ranked]
    return _feature_gap_reason(features, spec)


def _cap_per_url(passages: list[Passage], k: int) -> list[Passage]:
    picked: list[Passage] = []
    counts: dict[str, int] = {}
    rest: list[Passage] = []
    for passage in passages:
        key = passage.url or passage.source
        if counts.get(key, 0) < PER_URL:
            picked.append(passage)
            counts[key] = counts.get(key, 0) + 1
        else:
            rest.append(passage)
        if len(picked) >= k:
            return picked
    return (picked + rest)[:k]
