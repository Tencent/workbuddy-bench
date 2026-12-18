"""Neutral deterministic queries preserving exact URLs, DOIs and source identity."""

from __future__ import annotations

import re

from .evidence_rank import MISS_REASONS, ClaimSpec, claim_spec
from .normalize import normalize_text, quantity_spans

QUERY_PLAN_VERSION = "plan-3.1-paper-first"
MIN_QUERY_CHARS = 4

_CURRENCY_AFTER = re.compile(r"\s*(?:亿元|万元|元|美元|港元|港币|人民币)")
_DANGLING = re.compile(r"(?:约|达|为|至|超过?|近|逾)\s*(?=\s|$)")
_IDENTIFIER = re.compile(r'https?://[^\s<>]+|\b10\.\d{4,9}/[^\s<>]+', re.I)


def strip_values(query: str) -> str:
    """Remove literal values from a query."""
    text = normalize_text(query)
    protected = [m.span() for m in _IDENTIFIER.finditer(text)]
    pieces: list[str] = []
    cursor = 0
    for (start, end), quantity in quantity_spans(text):
        if (any(start < b and end > a for a, b in protected)
                or start < cursor or (quantity.kind == "bare" and "." not in quantity.raw)):
            continue
        pieces.append(text[cursor:start])
        tail = _CURRENCY_AFTER.match(text, end)
        cursor = tail.end() if tail else end
    pieces.append(text[cursor:])
    out = _DANGLING.sub("", " ".join(pieces))
    out = re.sub(r"[+＋~～、，,；;]+(?=\s|$)", " ", out)
    return re.sub(r"\s+", " ", out).strip()


def claim_has_quantities(claim: object, structured: dict | None = None) -> bool:
    """Check whether the claim contains numeric quantities."""
    spec = claim_spec(claim, structured)
    if spec.quantities:
        return True
    value = str(
        (structured or getattr(claim, "structured", None) or {}).get("value")
        or getattr(claim, "value", "") or "")
    return bool(value.strip())


def template_queries(spec: ClaimSpec, time: str = "") -> list[str]:
    """Generate candidate queries from templates."""
    time = strip_values(time)
    if not spec.entity_terms or not time:
        return []
    entity = min(spec.entity_terms, key=len)
    metric = spec.metric_groups[0][0] if spec.metric_groups else ""
    return [" ".join(p for p in (entity, time, metric) if p)]


def _clean_queries(queries: list[str], *, strip: bool) -> list[str]:
    out = []
    for query in queries:
        text = strip_values(query) if strip else normalize_text(query)
        if len(text) >= MIN_QUERY_CHARS:
            out.append(text)
    return out


def plan_queries(claim: object, structured: dict | None,
                 model_queries: list[str], cap: int) -> list[str]:
    """Combine structured and model-generated queries within the query budget."""
    from .papers import queries as paper_queries
    scholarly = paper_queries(claim)
    if scholarly:
        return dedupe(scholarly)[:max(1, cap)]
    spec = claim_spec(claim, structured)
    numeric = claim_has_quantities(claim, structured)
    base = _clean_queries(list(model_queries or []), strip=not numeric)
    if not base:
        fallback = str(getattr(claim, "query", "") or getattr(
            claim, "text", "") or "")
        base = _clean_queries([fallback], strip=not numeric)
    time = str((structured or getattr(claim, "structured", None) or {}).get("time")
               or getattr(claim, "time", "") or "")
    templates = template_queries(spec, time)
    if numeric:
        # Reserve slots before truncating: wrong values must not constrain ALL
        # searches, and an official-source query must not fall off the tail.
        directed = _clean_queries([q for q in base if "site:" in q.lower()], strip=True)
        cited = strip_values(str(getattr(claim, "cited_source", "") or ""))
        source_query = directed[:1] or ([cited] if len(cited) >= MIN_QUERY_CHARS else [])
        neutral = templates
        ordered = neutral[:1] + source_query + _clean_queries(base, strip=True)
    else:
        ordered = []
        for i in range(max(len(base), len(templates))):
            ordered += base[i:i + 1] + templates[i:i + 1]
    return dedupe(ordered)[:max(1, cap)]


def deterministic_expansion(claim, structured, used, cap=2):
    """Preserve original technical wording if structured extraction was lossy."""
    from .papers import queries as paper_queries
    candidates = paper_queries(claim, expansion=True) or [str(getattr(claim, 'cited_source', '') or ''),
                  strip_values(str(getattr(claim, 'text', '') or ''))]
    candidates += _clean_queries(list(getattr(claim, 'queries', []) or []), strip=True)
    seen = {normalize_text(q).lower() for q in used}
    return [q for q in dedupe(candidates) if len(q) >= MIN_QUERY_CHARS
            and normalize_text(q).lower() not in seen][:cap]


def rewrite_queries(claim: object, structured: dict | None,
                    rewritten: list[str], used: list[str], cap: int) -> list[str]:
    """Produce alternative queries for another retrieval pass."""
    queries = _clean_queries(list(rewritten or []), strip=True)
    seen = {re.sub(r"\s+", " ", q).strip().lower() for q in used}
    return [q for q in dedupe(queries)
            if q.lower() not in seen][:max(1, cap)]


def dedupe(queries: list[str]) -> list[str]:
    out, seen = [], set()
    for query in queries:
        key = re.sub(r"\s+", " ", query).strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(query.strip())
    return out


def failure_note(ranking: dict) -> str:
    """Explain why retrieval failed."""
    code = str(ranking.get("miss_reason") or "")
    note = MISS_REASONS.get(code, "")
    if not note:
        return "上一轮没找到可用证据"
    spec = ranking.get("spec") or {}
    if code == "entity_absent" and spec.get("entity_terms"):
        note += f"（主体：{spec['entity_terms'][0]}）"
    elif code == "metric_absent" and spec.get("metric_groups"):
        note += f"（指标：{spec['metric_groups'][0][0]}）"
    elif code == "time_absent" and spec.get("time_label"):
        note += f"（期间：{spec['time_label']}）"
    return note
