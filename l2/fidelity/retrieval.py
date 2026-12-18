"""Retrieve external evidence for L2d from local or remote sources."""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol

from .normalize import normalize_text

CHUNK_CHARS = 600
CHUNK_OVERLAP = 120

ENV_SEARCH_URL = "PPT_EVAL_RAG_SEARCH_URL"
ENV_SEARCH_KEY = "PPT_EVAL_RAG_SEARCH_KEY"
ENV_CORPUS = "PPT_EVAL_RAG_CORPUS"
ENV_TAVILY_KEY = "PPT_EVAL_TAVILY_API_KEY"
ENV_SEARXNG_URL = "PPT_EVAL_SEARXNG_URL"

BM25_K1 = 1.5
BM25_B = 0.75

_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_LATIN_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_\-]*|\d+(?:\.\d+)?%?")


def tokenize(text: str) -> list[str]:
    """Use bigrams for Chinese text and word tokens for Latin text and numbers."""
    text = normalize_text(text)
    tokens = [m.group(0).lower() for m in _LATIN_TOKEN.finditer(text)]
    cjk_runs = re.findall(r"[\u4e00-\u9fff\u3400-\u4dbf]+", text)
    for run in cjk_runs:
        if len(run) == 1:
            tokens.append(run)
            continue
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def is_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


@dataclass
class Passage:
    """A retrievable text excerpt and its source metadata."""

    text: str
    source: str
    score: float = 0.0
    locator: str = ""
    retrieved_at: str = ""
    url: str = ""
    authority: float | None = None
    evidence_origin: str = "search"
    declared_url: str = ""
    features: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {
            "text": self.text[:600],
            "source": self.source,
            "score": round(float(self.score), 4),
            "locator": self.locator,
            "retrieved_at": self.retrieved_at,
            "url": self.url,
            "authority": self.authority,
            "evidence_origin": self.evidence_origin,
            "declared_url": self.declared_url,
        }
        if self.features:
            out["features"] = self.features
        return out


class Retriever(Protocol):
    name: str
    available: bool
    reproducible: bool

    def search(self, query: str, k: int = 4) -> list[Passage]:
        ...

    def retrieve(self, claim: object, k: int = 3, provider=None) -> list[Passage]:
        ...


@dataclass
class NullRetriever:
    """Mark retrieval as unavailable rather than reporting a search with no matches."""

    reason: str = (f"未配置外部检索源（l2.rag_corpus / l2.searxng_url / "
                   f"l2.rag_endpoint、{ENV_CORPUS}、{ENV_SEARXNG_URL}、"
                   f"{ENV_TAVILY_KEY} 或 {ENV_SEARCH_URL}）")
    name: str = "null"
    available: bool = False
    reproducible: bool = True

    def search(self, query: str, k: int = 4) -> list[Passage]:
        return []

    def retrieve(self, claim: object, k: int = 3, provider=None) -> list[Passage]:
        return []


@dataclass
class LocalCorpusRetriever:
    """Rank passages from a local corpus with BM25."""

    chunks: list[Passage] = field(default_factory=list)
    name: str = "local_corpus"
    available: bool = False
    reproducible: bool = True
    errors: list[dict] = field(default_factory=list)
    _df: Counter = field(default_factory=Counter, repr=False)
    _tokens: list[Counter] = field(default_factory=list, repr=False)
    _lengths: list[int] = field(default_factory=list, repr=False)
    _avg_len: float = 0.0

    @classmethod
    def from_paths(cls, paths: list[str] | str | None) -> "LocalCorpusRetriever":
        from .sources import load_sources

        retriever = cls()
        if not paths:
            return retriever
        bundle = load_sources(paths)
        retriever.errors = list(bundle.errors)
        for entry in bundle.files:
            path = entry.get("path") or ""
            retriever._index_text(_file_text(bundle, path), os.path.basename(path))
        for table in bundle.tables:
            retriever._index_text(table.to_text(), table.name)
        retriever._finalize()
        return retriever

    def _index_text(self, text: str, source: str) -> None:
        for offset, chunk in _chunks(text):
            self.chunks.append(Passage(text=chunk, source=source,
                                       locator=f"chars {offset}-{offset + len(chunk)}",
                                       evidence_origin="local_corpus"))

    def _finalize(self) -> None:
        for passage in self.chunks:
            counts = Counter(tokenize(passage.text))
            self._tokens.append(counts)
            self._lengths.append(sum(counts.values()) or 1)
            self._df.update(counts.keys())
        total = len(self.chunks)
        self._avg_len = (sum(self._lengths) / total) if total else 0.0
        self.available = total > 0

    def search(self, query: str, k: int = 4) -> list[Passage]:
        if not self.available:
            return []
        q_terms = Counter(tokenize(query))
        total = len(self.chunks)
        scored: list[tuple[float, int]] = []
        for index, counts in enumerate(self._tokens):
            length = self._lengths[index]
            score = 0.0
            for term, q_count in q_terms.items():
                freq = counts.get(term, 0)
                if not freq:
                    continue
                df = self._df.get(term, 0)
                idf = math.log(1.0 + (total - df + 0.5) / (df + 0.5))
                denominator = freq + BM25_K1 * (
                    1.0 - BM25_B + BM25_B * length / (self._avg_len or 1.0))
                score += idf * freq * (BM25_K1 + 1.0) / denominator * min(q_count, 3)
            if score > 0:
                scored.append((score, index))
        scored.sort(key=lambda item: (-item[0], item[1]))
        out = []
        for score, index in scored[:max(1, k)]:
            passage = self.chunks[index]
            out.append(Passage(text=passage.text, source=passage.source,
                               score=score, locator=passage.locator,
                               url=passage.url, authority=passage.authority,
                               evidence_origin=passage.evidence_origin,
                               declared_url=passage.declared_url))
        return out

    def retrieve(self, claim: object, k: int = 3, provider=None) -> list[Passage]:
        if isinstance(claim, str):
            return self.search(claim, k=k)
        from .evidence_rank import RECALL_K, claim_spec, rerank

        spec = claim_spec(claim)
        candidates = self.search(spec.lexical, k=max(RECALL_K, k))
        ranked, info = rerank(claim, candidates, k, spec=spec)
        _store_ranking(claim, info)
        return ranked

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "available": self.available,
            "reproducible": self.reproducible,
            "chunks": len(self.chunks),
            "sources": sorted({c.source for c in self.chunks}),
            "errors": self.errors,
        }


@dataclass
class HttpSearchRetriever:
    """Query an external endpoint whose results may change over time."""

    url: str
    api_key: str = ""
    timeout: float = 20.0
    name: str = "http_search"
    available: bool = True
    reproducible: bool = False
    errors: list[str] = field(default_factory=list)

    def search(self, query: str, k: int = 4) -> list[Passage]:
        payload = json.dumps({"query": query, "top_k": max(1, k)}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.url, data=payload, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self.errors.append(f"检索端点调用失败: {type(exc).__name__}: {exc}")
            return []
        items = data.get("results") if isinstance(data, dict) else data
        if not isinstance(items, list):
            self.errors.append("检索端点未返回 results 列表")
            return []
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        out = []
        for rank, item in enumerate(items[:max(1, k)]):
            if not isinstance(item, dict):
                continue
            body = str(item.get("snippet") or item.get("content")
                       or item.get("text") or "").strip()
            if not body:
                continue
            url = str(item.get("url") or item.get("source") or "")
            out.append(Passage(
                text=body[:1200],
                source=url or "search",
                score=float(item.get("score") or (1.0 / (rank + 1))),
                locator=str(item.get("title") or url),
                retrieved_at=stamp,
                url=url,
                evidence_origin="search"))
        return out

    def retrieve(self, claim: object, k: int = 3, provider=None) -> list[Passage]:
        return self.search(_claim_query(claim), k=k)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "available": self.available,
            "reproducible": self.reproducible,
            "endpoint": self.url,
            "errors": self.errors,
        }


def rank_passages(query: str, passages: list[Passage], k: int = 3) -> list[Passage]:
    """Rank evidence passages for the query."""
    if not passages or not (query or "").strip():
        return []
    tokens = [Counter(tokenize(p.text)) for p in passages]
    lengths = [sum(c.values()) or 1 for c in tokens]
    df: Counter = Counter()
    for counts in tokens:
        df.update(counts.keys())
    avg_len = sum(lengths) / len(lengths)
    q_terms = Counter(tokenize(query))
    total = len(passages)
    scored: list[tuple[float, int]] = []
    for index, counts in enumerate(tokens):
        length = lengths[index]
        score = 0.0
        for term, q_count in q_terms.items():
            freq = counts.get(term, 0)
            if not freq:
                continue
            idf = math.log(1.0 + (total - df.get(term, 0) + 0.5)
                           / (df.get(term, 0) + 0.5))
            denominator = freq + BM25_K1 * (
                1.0 - BM25_B + BM25_B * length / (avg_len or 1.0))
            score += idf * freq * (BM25_K1 + 1.0) / denominator * min(q_count, 3)
        if score > 0:
            scored.append((score, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    out = []
    for score, index in scored[:max(1, k)]:
        passage = passages[index]
        out.append(Passage(
            text=passage.text, source=passage.source, score=score,
            locator=passage.locator, retrieved_at=passage.retrieved_at,
            url=passage.url, authority=passage.authority,
            evidence_origin=passage.evidence_origin,
            declared_url=passage.declared_url, features=dict(passage.features or {})))
    return out


@dataclass
class CitationAwareRetriever:
    """Fetch deck-declared URLs first, then delegate to the configured backend."""

    delegate: Retriever
    cache_dir: str | None = None
    name: str = "declared_url_first"
    available: bool = True
    reproducible: bool = False
    errors: list[str] = field(default_factory=list)

    def search(self, query: str, k: int = 4) -> list[Passage]:
        return self.delegate.search(query, k=k)

    def retrieve(self, claim: object, k: int = 3, provider=None) -> list[Passage]:
        from .web_evidence import retrieve_cited_urls

        direct, trace, errors = retrieve_cited_urls(
            claim, k=k, cache_dir=self.cache_dir,
            fetch_fn=getattr(self.delegate, "fetch_fn", None))
        self.errors.extend(errors)
        if trace.get("matched"):
            _merge_retrieval_trace(claim, trace)
            return direct

        fallback: list[Passage] = []
        if getattr(self.delegate, "available", False):
            retrieve = getattr(self.delegate, "retrieve", None)
            if callable(retrieve):
                try:
                    fallback = retrieve(claim, k=k, provider=provider)
                except TypeError:
                    fallback = retrieve(claim, k=k)
            else:
                fallback = self.delegate.search(_claim_query(claim), k=k)
        _merge_retrieval_trace(claim, trace)
        return fallback

    def to_dict(self) -> dict:
        delegate = retriever_to_dict(self.delegate)
        return {
            "name": self.name,
            "available": True,
            "reproducible": False,
            "strategy": "declared_url_then_fallback",
            "fallback": delegate,
            "errors": self.errors,
        }


def citation_aware_retriever(
        retriever: Retriever, *, cache_dir: str | None = None) -> Retriever:
    if getattr(retriever, "handles_declared_urls", False):
        return retriever
    if isinstance(retriever, CitationAwareRetriever):
        return retriever
    effective_cache = cache_dir or getattr(retriever, "cache_dir", None)
    return CitationAwareRetriever(retriever, cache_dir=effective_cache)


def _store_ranking(claim: object, info: dict) -> None:
    if not hasattr(claim, "retrieval_trace"):
        return
    trace = dict(getattr(claim, "retrieval_trace", None) or {})
    trace["ranking"] = info
    claim.retrieval_trace = trace


def _merge_retrieval_trace(claim: object, direct: dict) -> None:
    if not hasattr(claim, "retrieval_trace"):
        return
    prior = dict(getattr(claim, "retrieval_trace", None) or {})
    prior["declared_url"] = direct
    claim.retrieval_trace = prior
    fetched = list(direct.get("urls_fetched") or [])
    for url in getattr(claim, "urls_fetched", None) or []:
        if url not in fetched:
            fetched.append(url)
    if hasattr(claim, "urls_fetched"):
        claim.urls_fetched = fetched


def retrieve_passages(retriever: Retriever, claim: object, k: int = 3,
                      provider=None) -> list[Passage]:
    """Retrieve and rank candidate evidence passages."""
    retrieve = getattr(retriever, "retrieve", None)
    if callable(retrieve):
        try:
            return retrieve(claim, k=k, provider=provider)
        except TypeError:
            return retrieve(claim, k=k)
    return retriever.search(_claim_query(claim), k=k)


def _claim_query(claim: object) -> str:
    if isinstance(claim, str):
        return claim
    queries = getattr(claim, "queries", None) or []
    if queries:
        return str(queries[0])
    return str(getattr(claim, "query", None)
               or getattr(claim, "text", None) or "")


def _free_retriever(searxng_url, document_store):
    from .free_evidence import FreeEvidenceRetriever
    store = (
        document_store
        or os.environ.get("PPT_EVAL_FREE_DOCUMENT_STORE")
        or "work/cache/l2d-free-documents.sqlite3"
    )
    ttl = float(os.environ.get("PPT_EVAL_FREE_DOCUMENT_TTL_SECONDS", "604800"))
    registry = os.environ.get("PPT_EVAL_FREE_FILING_REGISTRY", "").strip().lower()
    return FreeEvidenceRetriever(
        store,
        searxng_url=(searxng_url or os.environ.get(ENV_SEARXNG_URL) or "").strip(),
        document_ttl=ttl,
        filing_registry=registry == "hkex",
    )


def _network_retriever(endpoint, tavily_key, searxng_url, cache_dir):
    from .web_evidence import WebEvidenceRetriever
    searxng = (searxng_url or os.environ.get(ENV_SEARXNG_URL) or "").strip()
    if searxng:
        return WebEvidenceRetriever.searxng(searxng, cache_dir=cache_dir)
    key = (tavily_key or os.environ.get(ENV_TAVILY_KEY) or "").strip()
    if key:
        return WebEvidenceRetriever(api_key=key, cache_dir=cache_dir)
    url = endpoint or os.environ.get(ENV_SEARCH_URL) or ""
    if url:
        return HttpSearchRetriever(
            url=url,
            api_key=os.environ.get(ENV_SEARCH_KEY, ""),
        )
    return None


def build_retriever(corpus: list[str] | str | None = None,
                    endpoint: str | None = None, *,
                    tavily_key: str | None = None,
                    searxng_url: str | None = None,
                    cache_dir: str | None = None,
                    mode: str | None = None,
                    document_store: str | None = None) -> Retriever:
    """Prefer a reproducible local corpus before considering configured search services."""
    selected_mode = (
        mode or os.environ.get("PPT_EVAL_RETRIEVAL_MODE") or "auto"
    ).strip().lower()
    if selected_mode not in ("auto", "free"):
        raise ValueError("Retrieval mode must be auto or free")
    if selected_mode == "free":
        return _free_retriever(searxng_url, document_store)
    corpus = corpus or os.environ.get(ENV_CORPUS) or None
    if corpus:
        local = LocalCorpusRetriever.from_paths(corpus)
        if local.available:
            return local
    network = _network_retriever(endpoint, tavily_key, searxng_url, cache_dir)
    if network is not None:
        return network
    if corpus:
        return NullRetriever(reason=f"语料 {corpus} 中没有可索引的文本")
    return NullRetriever()


def retriever_to_dict(retriever: Retriever) -> dict:
    to_dict = getattr(retriever, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    return {
        "name": getattr(retriever, "name", "unknown"),
        "available": bool(getattr(retriever, "available", False)),
        "reproducible": bool(getattr(retriever, "reproducible", True)),
        "reason": getattr(retriever, "reason", None),
    }


def _file_text(bundle, path: str) -> str:
    marker = f"\n[{os.path.basename(path)}]\n"
    start = bundle.prose.find(marker)
    if start < 0:
        return bundle.prose
    start += len(marker)
    nxt = bundle.prose.find("\n[", start)
    return bundle.prose[start:nxt if nxt > 0 else len(bundle.prose)]


def chunk_text(text: str) -> list[tuple[int, str]]:
    return _chunks(text)


def _chunks(text: str) -> list[tuple[int, str]]:
    text = (text or "").strip()
    if not text:
        return []
    out: list[tuple[int, str]] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + CHUNK_CHARS)
        if end < len(text):
            floor = start + int(CHUNK_CHARS * 0.6)
            boundary = max(text.rfind("\n", floor, end), text.rfind("。", floor, end),
                           text.rfind(". ", floor, end))
            if boundary > start:
                end = boundary + 1
        out.append((start, text[start:end]))
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return out
