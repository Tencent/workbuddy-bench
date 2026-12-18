"""Search, filter and rank evidence passages for external claims."""

from __future__ import annotations

import copy
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import Callable
from urllib.parse import urlencode, urlparse

from core.providers import Provider, Request, extract_json
from .evidence_rank import RANK_VERSION, rank_evidence
from .query_plan import (
    QUERY_PLAN_VERSION,
    failure_note,
    plan_queries,
    rewrite_queries,
    deterministic_expansion,
)
from .retrieval import Passage, _claim_query, chunk_text, tokenize

TAVILY_URL = "https://api.tavily.com/search"
PROMPT_VERSION = "l2d-web-1.6-paper-identity"

MAX_ROUNDS = 2
ROUND1_QUERIES = 3
ROUND2_QUERIES = 2
MAX_RESULTS = 8
MAX_URLS = 3
EVIDENCE_K = 3
FETCH_TIMEOUT = 8.0
SEARCH_TIMEOUT = 10.0
MIN_BODY_CHARS = 80
MAX_FETCH_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 200

_RECOVERABLE_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
    AssertionError,
    http.client.HTTPException,
    sqlite3.Error,
)

NORMALIZE_SYSTEM = (
    "你只负责把事实断言结构化并写出检索式，不做真假判断。"
)

REWRITE_USER = """断言：{claim}

上一轮检索没拿到足够的证据。问题：{reason}
已用过的查询：
{used}

请针对上述问题另给 {n} 条不同的查询：不要问句；保留年份、报告期、专名和指标名。
不以断言的争议金额、百分比限定答案；保留 DOI、URL 等完整标识符。
不要编数字。尽量换权威站 site:，或换英文/官方用语。
只输出 JSON：{{"queries":["..."]}}"""

TIER1_SUFFIXES = (
    ".gov", ".gov.cn", ".gouv.fr", ".gob.mx", ".go.jp", ".bund.de",
)
TIER1_HOSTS = {
    "kba.de", "destatis.de", "bundesbank.de", "ec.europa.eu", "europa.eu",
    "oecd.org", "imf.org", "worldbank.org", "who.int", "un.org", "stats.gov.cn",
    "sec.gov", "bls.gov", "census.gov", "data.gov", "ons.gov.uk",
    "ir.tesla.com", "investor.apple.com", "tencent.com", "hkexnews.hk",
}
TIER2_HINTS = (
    "verband", "association", "institute", "university", "research",
    ".edu", ".ac.", "行业协会", "统计局", "白皮书",
)
TIER3_HOSTS = {
    "reuters.com", "bloomberg.com", "ft.com", "wsj.com", "nytimes.com",
    "bbc.com", "theguardian.com", "apnews.com", "npr.org", "economist.com",
    "caixin.com", "xinhuanet.com", "people.com.cn",
}
SEARCH_PAGE_HOSTS = {
    "google.com", "google.com.hk", "bing.com", "search.yahoo.com",
    "baidu.com", "sogou.com", "so.com", "duckduckgo.com",
}


SearchFn = Callable[[str, int], list[dict]]
FetchFn = Callable[[str], object]


@dataclass
class FetchPayload:
    raw: bytes
    content_type: str
    charset: str
    final_url: str


class _BodyExtractor(HTMLParser):
    _skip = {"script", "style", "nav", "footer", "header", "aside",
             "noscript", "svg", "form", "iframe"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._skip:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in {"p", "br", "div", "li", "h1", "h2", "h3", "tr"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in self._skip and self._skip_depth:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip_depth:
            return
        text = re.sub(r"\s+", " ", data).strip()
        if not text:
            return
        if self._in_title:
            self.title = (self.title + " " + text).strip()
            return
        self._chunks.append(text)

    def body(self) -> str:
        raw = " ".join(self._chunks)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", raw)).strip()


def html_to_text(html: str) -> tuple[str, str]:
    parser = _BodyExtractor()
    try:
        parser.feed(html or "")
        parser.close()
    except _RECOVERABLE_ERRORS:
        pass
    return parser.title, parser.body()


_MD_LINK = re.compile(r"!?\[([^\]\n]{0,200})\]\([^)\n]{0,500}\)")
_URL_JUNK = re.compile(
    r"https?://\S+|(?:\.\./|\./|//)[\w./?=&%#\-]+|[A-Za-z0-9+/=_\-]{40,}")


def strip_markup(text: str) -> str:
    """Keep readable text while discarding links, paths and long encoded tokens."""
    text = _MD_LINK.sub(lambda m: m.group(1), text or "")
    text = _URL_JUNK.sub(" ", text)
    return re.sub(r"[ \t]{2,}", " ", text)


def host_of(url: str) -> str:
    try:
        return urlparse(url).hostname or ""
    except ValueError:
        return ""


def authority_score(url: str, title: str = "") -> float:
    host = host_of(url).lower().removeprefix("www.")
    hay = f"{host} {title}".lower()
    if any(host == h or host.endswith("." + h) for h in TIER1_HOSTS):
        return 1.0
    if any(host.endswith(suf) for suf in TIER1_SUFFIXES):
        return 1.0
    if any(hint in hay for hint in TIER2_HINTS):
        return 0.75
    if any(host == h or host.endswith("." + h) for h in TIER3_HOSTS):
        return 0.5
    return 0.2


def lexical_overlap(query: str, text: str) -> float:
    q = set(tokenize(query))
    if not q:
        return 0.0
    t = set(tokenize(text))
    return len(q & t) / len(q)


def freshness_score(text: str, year: str | None) -> float:
    if not year:
        return 0.5
    return 1.0 if year in (text or "") else 0.3


def period_score(title: str, query: str, year: str | None) -> float:
    """Downrank explicitly wrong report periods; unknown titles stay neutral.

    A future report often repeats last year's figures: snippet year presence is
    not proof that the report itself covers the requested period.
    """
    digits = str.maketrans("零〇一二三四五六七八九", "00123456789")
    title = re.sub(r"[二一][零〇一二三四五六七八九]{3}(?=年)",
                   lambda m: m.group().translate(digits), title).lower()
    years = re.findall(r"(?:19|20)\d{2}", title)
    if year and years and year not in years:
        return -3.0

    def grains(text):
        text = text.lower()
        out = set()
        for code, pattern in (
            ("h1", r"上半年|中期|interim|first half|六月三十日|june 30|30 june"),
            ("q1", r"第一季|一季度|q1|1q|first quarter"),
            ("q2", r"第二季|二季度|q2|2q|second quarter"),
            ("q3", r"第三季|三季度|q3|3q|third quarter"),
            ("q4", r"第四季|四季度|q4|4q|fourth quarter"),
            ("year", r"全年|年度|annual|full.year"),
        ):
            if re.search(pattern, text):
                out.add(code)
        # Interim and Q2 releases commonly contain both periods.
        if out & {"h1", "q2"}:
            out.update(("h1", "q2"))
        return out

    target, actual = grains(query), grains(title)
    if target and actual:
        return 0.5 if target & actual else -2.0
    return 0.0


def source_score(hit: dict, query: str, year: str | None = None) -> float:
    url = str(hit.get("url") or "")
    title = str(hit.get("title") or "")
    snippet = str(hit.get("content") or hit.get("snippet") or "")
    tavily = float(hit.get("score") or 0.0)
    return (authority_score(url, title)
            + freshness_score(f"{title} {snippet}", year)
            + lexical_overlap(query, f"{title} {snippet}")
            + min(1.0, tavily)
            + period_score(title, query, year))


def is_search_page(url: str) -> bool:
    host = host_of(url).lower().removeprefix("www.")
    return any(host == item or host.endswith("." + item)
               for item in SEARCH_PAGE_HOSTS)


def filter_hits(hits: list[dict], query: str, year: str | None = None,
                limit: int = MAX_URLS) -> list[dict]:
    return select_hits(hits, query, year, limit=limit)


def select_hits(hits: list[dict], query: str, year: str | None = None, *,
                limit: int = MAX_URLS,
                exclude: set[str] | None = None) -> list[dict]:
    """Select candidate sources for passage retrieval."""
    ranked = []
    seen: set[str] = set(exclude or ())
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        url = str(hit.get("url") or "").strip()
        if not url or url in seen or is_search_page(url):
            continue
        seen.add(url)
        ranked.append((source_score(hit, query, year), hit))
    ranked.sort(key=lambda item: -item[0])
    return [hit for _, hit in ranked[:max(1, limit)]]


def tavily_search(api_key: str, query: str, max_results: int = MAX_RESULTS,
                  timeout: float = SEARCH_TIMEOUT) -> list[dict]:
    payload = json.dumps({
        "api_key": api_key,
        "query": query,
        "max_results": max(1, max_results),
        "include_raw_content": True,
    }).encode("utf-8")
    request = urllib.request.Request(
        TAVILY_URL, data=payload,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    items = data.get("results") if isinstance(data, dict) else data
    return [item for item in items if isinstance(item, dict)] if isinstance(
        items, list) else []


def searxng_search(base_url: str, query: str, max_results: int = MAX_RESULTS,
                   timeout: float = SEARCH_TIMEOUT) -> list[dict]:
    """Query a SearXNG instance with JSON output enabled."""
    url = (base_url.rstrip("/") + "/search?"
           + urlencode({"q": query, "format": "json"}))
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "DeskEval-Slides/1.0",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    items = data.get("results") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    unresponsive = data.get("unresponsive_engines") or []
    if not items and unresponsive:
        raise RuntimeError("SearXNG 上游引擎全部无响应: " + "; ".join(
            ":".join(str(part) for part in item) if isinstance(item, list)
            else str(item) for item in unresponsive))
    out = []
    for item in items:
        if not isinstance(item, dict) or not item.get("url"):
            continue
        out.append({
            "url": str(item["url"]),
            "title": str(item.get("title") or ""),
            "content": str(item.get("content") or ""),
            "score": float(item.get("score") or 0.0),
            "engines": list(item.get("engines") or []),
        })
        if len(out) >= max(1, max_results):
            break
    top = max((hit["score"] for hit in out), default=0.0)
    for hit in out:
        hit["score"] = round(hit["score"] / top, 4) if top > 0 else 0.0
    return out


def _validate_public_url(url: str) -> None:
    """Reject schemes and destinations that could turn deck links into SSRF."""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("只允许 http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("URL 不得包含账号凭据")
    host = (parsed.hostname or "").strip().lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        raise ValueError("URL 缺少有效公网主机")
    try:
        addresses = {
            item[4][0] for item in socket.getaddrinfo(
                host, parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM)
        }
    except OSError as exc:
        raise ValueError(f"URL 主机无法解析: {host}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise ValueError(f"URL 指向非公网地址: {address}")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_document(url: str, timeout: float = FETCH_TIMEOUT) -> FetchPayload:
    _validate_public_url(url)
    request = urllib.request.Request(
        url, headers={"User-Agent": "DeskEval-Slides/1.0"})
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    with opener.open(request, timeout=timeout) as response:
        raw = response.read(MAX_FETCH_BYTES + 1)
        if len(raw) > MAX_FETCH_BYTES:
            raise ValueError(f"响应体超过 {MAX_FETCH_BYTES} 字节上限")
        final_url = response.geturl()
        _validate_public_url(final_url)
        content_type = response.headers.get_content_type() or ""
        charset = response.headers.get_content_charset() or "utf-8"
    return FetchPayload(raw, content_type, charset, final_url)


def fetch_url(url: str, timeout: float = FETCH_TIMEOUT) -> str:
    """Compatibility helper for callers that only handle HTML text."""
    payload = fetch_document(url, timeout=timeout)
    return payload.raw.decode(payload.charset, errors="replace")


def _pdf_text(raw: bytes) -> str:
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - compatibility with older wheels
        import fitz as pymupdf
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        pages = [
            doc[index].get_text("text")
            for index in range(min(len(doc), MAX_PDF_PAGES))
        ]
    return "\n".join(pages).strip()


def _cached_document_tuple(
        cached: object, url: str, include_identity: bool) -> tuple | None:
    if not (isinstance(cached, dict) and cached.get("body")):
        return None
    from .papers import document_identity
    values = (
        str(cached.get("title") or ""),
        str(cached.get("body") or ""),
        str(cached.get("final_url") or url),
        str(cached.get("content_type") or ""),
    )
    if not include_identity:
        return values
    ident = (
        cached.get("document_identity")
        or document_identity("", values[2], url)
    )
    return values + (ident,)


def _unpack_fetched_payload(
        fetched: object, url: str) -> tuple[bytes, str, str, str]:
    if isinstance(fetched, FetchPayload):
        return fetched.raw, fetched.content_type, fetched.charset, fetched.final_url
    if isinstance(fetched, bytes):
        return fetched, "", "utf-8", url
    return str(fetched or "").encode("utf-8"), "text/html", "utf-8", url


def _document_text(
        url: str, *, cache_dir: str | None = None,
        fetch_fn: FetchFn | None = None, include_identity: bool = False) -> tuple:
    from .papers import document_identity
    cached = _json_cache_read(cache_dir, "document", url)
    cached_hit = _cached_document_tuple(cached, url, include_identity)
    if cached_hit is not None:
        return cached_hit

    fetched = fetch_fn(url) if fetch_fn is not None else fetch_document(url)
    raw, content_type, charset, final_url = _unpack_fetched_payload(fetched, url)

    is_pdf = (
        content_type.lower() == "application/pdf"
        or raw.startswith(b"%PDF")
        or urlparse(final_url).path.lower().endswith(".pdf")
    )
    if is_pdf:
        if "html" in content_type.lower() and b"%PDF" not in raw[:1024]:
            raise ValueError("PDF URL 返回 HTML/JavaScript 页面，未取得真实 PDF 正文")
        title = os.path.basename(urlparse(final_url).path) or host_of(final_url)
        body = _pdf_text(raw)
        content_type = "application/pdf"
        identity = document_identity("", final_url, url)
    else:
        html = raw.decode(charset or "utf-8", errors="replace")
        title, body = html_to_text(html)
        content_type = content_type or "text/html"
        identity = document_identity(html, final_url, url)

    _json_cache_write(cache_dir, "document", url, {
        "title": title,
        "body": body,
        "final_url": final_url,
        "document_identity": identity,
        "content_type": content_type,
    })
    values = (title, body, final_url, content_type)
    return values + (identity,) if include_identity else values


def _json_cache_read(cache_dir: str | None, bucket: str,
                     key: str) -> dict | list | None:
    if not cache_dir:
        return None
    path = os.path.join(cache_dir, bucket, f"{_digest(key)}.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _json_cache_write(cache_dir: str | None, bucket: str,
                      key: str, value: dict | list) -> None:
    if not cache_dir:
        return
    path = os.path.join(cache_dir, bucket, f"{_digest(key)}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + f".tmp{os.getpid()}-{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False)
    os.replace(tmp, path)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _year_of(claim: object, structured: dict) -> str | None:
    time_val = str(structured.get("time") or getattr(claim, "time", "") or "")
    match = re.search(r"(19|20)\d{2}", time_val) or re.search(
        r"(19|20)\d{2}", getattr(claim, "text", "") or "")
    return match.group(0) if match else None


def retrieve_cited_urls(
        claim: object, *, k: int = EVIDENCE_K,
        cache_dir: str | None = None,
        fetch_fn: FetchFn | None = None
) -> tuple[list[Passage], dict, list[str]]:
    """Fetch and rank deck-declared URLs before any broad search backend."""
    cited_urls = list(dict.fromkeys(
        str(url).strip() for url in (getattr(claim, "cited_urls", None) or [])
        if str(url).strip()))[:MAX_URLS]
    if not cited_urls:
        return [], {"matched": False, "urls_fetched": [], "attempts": []}, []

    cache_key = json.dumps({
        "version": PROMPT_VERSION,
        "rank_version": RANK_VERSION,
        "text": getattr(claim, "text", ""),
        "query": getattr(claim, "query", ""),
        "structured": getattr(claim, "structured", None) or {},
        "metric_aliases": list(getattr(claim, "metric_aliases", None) or []),
        "key_terms": list(getattr(claim, "key_terms", None) or []),
        "cited_urls": cited_urls,
        "k": k,
    }, ensure_ascii=False, sort_keys=True)
    cached = _json_cache_read(cache_dir, "declared_evidence", cache_key)
    if isinstance(cached, dict):
        passages = _passages_from_cache(cached.get("passages") or [])
        trace = cached.get("trace") if isinstance(cached.get("trace"), dict) else {}
        return passages[:k], trace, []

    chunks: list[Passage] = []
    attempts: list[dict] = []
    fetched: list[str] = []
    errors: list[str] = []
    for declared_url in cited_urls:
        try:
            title, body, final_url, content_type, identity = _document_text(
                declared_url, cache_dir=cache_dir, fetch_fn=fetch_fn, include_identity=True)
            if len(body.strip()) < MIN_BODY_CHARS:
                attempts.append({
                    "url": declared_url, "status": "no_readable_text",
                    "content_type": content_type,
                })
                continue
            publisher = title or host_of(final_url) or declared_url
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            chunks.extend(Passage(
                text=piece,
                source=publisher,
                locator=final_url,
                retrieved_at=stamp,
                url=final_url,
                authority=authority_score(final_url, publisher),
                evidence_origin="declared_url",
                declared_url=declared_url,
                features={'document_identity': identity},
            ) for _, piece in chunk_text(strip_markup(body)))
            fetched.append(final_url)
            attempts.append({
                "url": declared_url, "final_url": final_url,
                "status": "fetched", "content_type": content_type,
            })
        except _RECOVERABLE_ERRORS as exc:
            message = (
                f"声明 URL 抓取失败（{declared_url[:80]}）: "
                f"{type(exc).__name__}: {exc}")
            errors.append(message)
            attempts.append({
                "url": declared_url, "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            })

    from .papers import eligible, inspect
    ranked, ranking = rank_evidence(claim, eligible(claim, chunks), k=k)
    matched = bool(ranking["adequate"])
    passages = ranked[:k] if matched else []
    trace = {
        "matched": matched,
        "urls_fetched": fetched,
        "attempts": attempts,
        "ranking": ranking,
        "paper_identity": inspect(claim, chunks),
    }
    _json_cache_write(cache_dir, "declared_evidence", cache_key, {
        "passages": [passage.to_dict() for passage in passages],
        "trace": trace,
    })
    return passages, trace, errors


def _passages_from_cache(items) -> list[Passage]:
    passages: list[Passage] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        try:
            passages.append(Passage(**{
                key: item.get(key)
                for key in (
                    "text", "source", "score", "locator", "retrieved_at",
                    "url", "authority", "evidence_origin", "declared_url")
            }, features=dict(item.get("features") or {})))
        except TypeError:
            continue
    return passages


def _parse_queries(payload, limit: int = ROUND2_QUERIES) -> list[str]:
    if isinstance(payload, dict):
        items = payload.get("queries") or []
    elif isinstance(payload, list):
        items = payload
    else:
        items = []
    out, seen = [], set()
    for item in items:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if not text or text.lower() in seen:
            continue
        seen.add(text.lower())
        out.append(text[:200])
        if len(out) >= max(1, limit):
            break
    return out


def _complete_json(provider: Provider, user: str, stage: str) -> dict:
    request = Request(
        system=NORMALIZE_SYSTEM, user=user, max_tokens=1200,
        tags={"layer": "l2d", "stage": stage, "prompt_version": PROMPT_VERSION},
    )
    data = extract_json(provider.complete(request))
    if isinstance(data, dict):
        return data
    retry = Request(
        system=request.system,
        user=request.user + "\n请只输出一个 JSON 对象。",
        max_tokens=request.max_tokens,
        tags={**request.tags, "retry": 1},
    )
    data = extract_json(provider.complete(retry))
    return data if isinstance(data, dict) else {}


@dataclass
class WebEvidenceRetriever:
    """Retrieve evidence from configured search services and track failures per query."""

    api_key: str = field(repr=False)
    cache_dir: str | None = None
    searxng_url: str = ""
    search_fn: SearchFn | None = None
    fetch_fn: FetchFn | None = None
    max_rounds: int = MAX_ROUNDS
    round1_queries: int = ROUND1_QUERIES
    round2_queries: int = ROUND2_QUERIES
    max_results: int = MAX_RESULTS
    max_urls: int = MAX_URLS
    search_workers: int = 2
    fetch_workers: int = 3
    evidence_k: int = EVIDENCE_K
    name: str = "tavily"
    available: bool = True
    reproducible: bool = False
    errors: list[str] = field(default_factory=list)
    _io_lock: object = field(default_factory=threading.Lock, repr=False)
    _key_locks: dict = field(default_factory=dict, repr=False)
    _body_cache: dict = field(default_factory=dict, repr=False)
    _search_memory: dict = field(default_factory=dict, repr=False)
    _evidence_memory: dict = field(default_factory=dict, repr=False)
    _shared: object = field(default=None, repr=False)
    _usage: dict = field(default_factory=lambda: {
        'search_requests': 0, 'search_cache_hits': 0, 'body_loads': 0,
        'body_cache_hits': 0, 'evidence_memory_hits': 0}, repr=False)

    def _lock_for(self, key):
        with self._io_lock:
            return self._key_locks.setdefault(key, threading.Lock())

    def prepare_claims(self, claims):
        from .shared_evidence import SharedEvidence
        self._shared = SharedEvidence()
        try:
            self._shared.prepare(claims, self)
        except _RECOVERABLE_ERRORS as exc:
            # Optional prefetch cannot prevent independent claim retrieval.
            self.errors.append(f'shared prefetch failed: {type(exc).__name__}')

    def usage_summary(self):
        return {**self._usage, 'shared': self._shared.trace if self._shared else {}}

    @classmethod
    def searxng(cls, base_url: str, *,
                cache_dir: str | None = None) -> "WebEvidenceRetriever":
        return cls(api_key="", cache_dir=cache_dir,
                   searxng_url=base_url.strip(), name="searxng")

    def to_dict(self) -> dict:
        out = {
            "name": self.name,
            "available": self.available,
            "reproducible": self.reproducible,
            "errors": self.errors,
        }
        if self.searxng_url:
            out["endpoint"] = self.searxng_url
        return out

    def _cache_namespace(self) -> str:
        return "" if self.name == "tavily" else f"{self.name}|"

    def search(self, query: str, k: int = 4) -> list[Passage]:
        """Search for evidence relevant to a claim."""
        claim = SimpleNamespace(
            text=query, query=query, queries=[query], structured={})
        return self.retrieve(claim, k=k, provider=None)

    def retrieve(self, claim: object, k: int | None = None,
                 provider: Provider | None = None, *, body_only: bool = False) -> list[Passage]:
        k = self.evidence_k if k is None else max(1, k)
        # Exact inputs only. Group membership alone never permits cache reuse.
        # Coalesce concurrent repeated assertions even without a disk cache.
        if body_only or not hasattr(claim, 'retrieval_trace'):
            return self._retrieve(claim, k, provider, body_only=body_only)
        key = (self._evidence_key(claim, dict(getattr(claim, 'structured', None) or {}),
                                  list(getattr(claim, 'queries', None) or [])),
               k, self.round1_queries, self.round2_queries,
               getattr(claim, 'cross_page_group', ''),
               tuple(getattr(claim, name, '') for name in
                     ('entity', 'metric', 'geo', 'time', 'value', 'unit')))
        with self._lock_for(('evidence', key)):
            cached = self._evidence_memory.get(key)
            if cached is not None:
                passages, trace = copy.deepcopy(cached)
                self._store_trace(claim, **trace)
                claim.retrieval_trace['evidence_memory_hit'] = True
                with self._io_lock:
                    self._usage['evidence_memory_hits'] += 1
                return passages
            passages = self._retrieve(claim, k, provider, body_only=False)
            trace = getattr(claim, 'retrieval_trace', {})
            # Failed/incomplete transport work must remain retryable.
            if not trace.get('retrieval_errors'):
                self._evidence_memory[key] = copy.deepcopy((passages, trace))
            return passages

    def _retrieve_cached_or_shared(
            self, claim, cache_structured: dict, cache_queries: list[str],
            k: int, body_only: bool) -> list[Passage] | None:
        if body_only:
            return None
        from .papers import eligible, inspect
        cached = self._cached_evidence(
            claim, cache_structured, cache_queries, k=k)
        if cached is not None:
            passages, trace = cached
            if self._shared is not None:
                self._shared.add(claim, passages)
            self._store_trace(claim, **trace)
            return passages[:k]
        if self._shared is None:
            return None
        shared = self._shared.retrieve(claim, k)
        if shared is not None:
            passages, trace = shared
            trace["paper_identity"] = inspect(claim, passages)
            passages = eligible(claim, passages)
            if passages:
                self._store_trace(claim, **trace)
                return passages
        return None

    def _retrieve_doi_direct(
            self, claim, dois: list[str], structured: dict, k: int,
            body_only: bool, local_errors: list[str],
    ) -> tuple[list[Passage], list[str], set[str], list[Passage], dict, list[dict]]:
        if not dois:
            return [], [], set(), [], {}, []
        from .papers import doi_url, eligible
        doi_start = time.monotonic()
        hits = [{"url": doi_url(d), "title": ""} for d in dois[:self.max_urls]]
        pool, urls_fetched = self._bodies(hits, errors=local_errors)
        urls_tried = {h["url"] for h in hits}
        if self._shared is not None and not body_only:
            self._shared.add(claim, pool)
        best, ranking = rank_evidence(
            claim, eligible(claim, pool), k=k, structured=structured)
        trace = [{
            "phase": "doi_direct", "queries": [],
            "fetched_urls": list(urls_fetched),
            "seconds": round(time.monotonic() - doi_start, 4),
        }]
        return pool, urls_fetched, urls_tried, best, ranking, trace

    def _round2_queries(
            self, claim, paper: dict, structured: dict, used: list[str],
            provider: Provider | None, local_errors: list[str], ranking: dict,
    ) -> list[str]:
        can_expand = paper["active"] or (
            structured.get("entity") and structured.get("metric"))
        queries = (
            deterministic_expansion(claim, structured, used, self.round2_queries)
            if can_expand else []
        )
        action = "deterministic_expansion"
        rewritable = (
            not queries and not paper["active"] and provider is not None
            and not local_errors and ranking.get("miss_reason") in {
                "entity_absent", "metric_absent", "weak_match", "no_candidates",
            }
        )
        if rewritable:
            rewritten = self._rewrite(claim, provider, used, failure_note(ranking))
            queries = rewrite_queries(
                claim, structured, rewritten, used, self.round2_queries)
            action = "model_rewrite"
        with self._io_lock:
            self._usage[action] = self._usage.get(action, 0) + bool(queries)
        return queries

    def _run_search_round(
            self, claim, structured: dict, queries: list[str],
            urls_tried: set[str], urls_fetched: list[str], pool: list[Passage],
            round_trace: list[dict], k: int, body_only: bool,
            local_errors: list[str],
    ) -> tuple[list[Passage], dict]:
        from .papers import eligible
        search_start = time.monotonic()
        hits = self._search_queries(queries, errors=local_errors)
        round_info = {
            "search_seconds": round(time.monotonic() - search_start, 4),
            "queries": list(queries),
            "candidates": [
                {"url": hit.get("url"), "title": hit.get("title")}
                for hit in hits
            ],
        }
        round_trace.append(round_info)
        year = _year_of(claim, structured)
        selected = select_hits(
            hits, " ".join(queries), year, limit=self.max_urls,
            exclude=urls_tried)
        round_info["selected_urls"] = [hit.get("url") for hit in selected]
        urls_tried.update(str(hit.get("url") or "") for hit in selected)
        body_start = time.monotonic()
        chunks, fetched = self._bodies(selected, errors=local_errors)
        round_info["body_seconds"] = round(time.monotonic() - body_start, 4)
        if self._shared is not None and not body_only:
            self._shared.add(claim, chunks)
        round_info["fetched_urls"] = fetched
        urls_fetched.extend(url for url in fetched if url not in urls_fetched)
        pool.extend(chunks)
        return rank_evidence(
            claim, eligible(claim, pool), k=k, structured=structured)

    def _retrieve(self, claim, k, provider, *, body_only=False):
        from .papers import inspect, profile
        paper = profile(claim)
        structured = dict(getattr(claim, "structured", None) or {})
        cache_structured = dict(structured)
        queries = list(getattr(claim, "queries", None) or [])
        cache_queries = list(queries)
        early = self._retrieve_cached_or_shared(
            claim, cache_structured, cache_queries, k, body_only)
        if early is not None:
            return early

        used: list[str] = []
        rounds = 0
        local_errors: list[str] = []
        pool, urls_fetched, urls_tried, best, ranking, round_trace = (
            self._retrieve_doi_direct(
                claim, paper["dois"], structured, k, body_only, local_errors)
        )

        for round_i in range(max(1, self.max_rounds)):
            if ranking.get("adequate"):
                break
            rounds = round_i + 1
            if round_i == 0:
                if not queries:
                    queries = [_claim_query(claim)]
                queries = plan_queries(
                    claim, structured, queries, self.round1_queries)
            else:
                queries = self._round2_queries(
                    claim, paper, structured, used,
                    provider, local_errors, ranking)
                if not queries:
                    break

            queries = [q for q in queries if q]
            used.extend(queries)
            best, ranking = self._run_search_round(
                claim, structured, queries, urls_tried, urls_fetched,
                pool, round_trace, k, body_only, local_errors)
            if ranking["adequate"]:
                break

        trace = {
            "structured": structured,
            "queries": used,
            "urls_fetched": urls_fetched,
            "rounds": rounds,
            "ranking": ranking,
            "snippet_selection": None,
            "body_fallback": True,
            "search_trace": round_trace,
            "retrieval_errors": local_errors,
            "paper_identity": inspect(claim, pool),
        }
        self._store_trace(claim, **trace)
        if not body_only and not local_errors:
            self._cache_evidence(
                claim, cache_structured, cache_queries, best, trace, k=k)
        return best[:k]

    def _rewrite(self, claim: object, provider: Provider,
                 used: list[str], reason: str = "") -> list[str]:
        try:
            data = _complete_json(
                provider,
                REWRITE_USER.format(
                    claim=getattr(claim, "text", None) or _claim_query(claim),
                    reason=reason or "没找到可用证据",
                    used="\n".join(f"- {q}" for q in used),
                    n=self.round2_queries),
                "query_rewrite")
        except _RECOVERABLE_ERRORS as exc:
            self.errors.append(f"query 改写失败: {type(exc).__name__}: {exc}")
            return []
        return _parse_queries(data, self.round2_queries)

    def _search_queries(self, queries: list[str], errors=None) -> list[dict]:
        hits, seen = [], set()
        workers = min(max(1, self.search_workers), max(1, len(queries)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            batches = list(pool.map(self._search_one, queries))
        for query, batch in zip(queries, batches):
            if isinstance(batch, Exception):
                message = (
                    f"Tavily 失败（{query[:40]}）: "
                    f"{type(batch).__name__}: {batch}")
                self.errors.append(message)
                if errors is not None:
                    errors.append(message)
                continue
            for hit in batch or []:
                if not isinstance(hit, dict):
                    continue
                url = str(hit.get("url") or "")
                if not url or url in seen:
                    continue
                seen.add(url)
                hits.append(hit)
        return hits

    def _search_one(self, query: str) -> list[dict] | Exception:
        # Parallel claims must not send the same uncached search twice.
        with self._lock_for(('search', query)):
            return self._search_one_locked(query)

    def _search_one_locked(self, query: str) -> list[dict] | Exception:
        if query in self._search_memory:
            with self._io_lock:
                self._usage['search_cache_hits'] += 1
            return self._search_memory[query]
        cache_key = (f"{self._cache_namespace()}{PROMPT_VERSION}|"
                     f"{self.max_results}|{query}")
        cached = _json_cache_read(self.cache_dir, "search", cache_key)
        if isinstance(cached, list):
            with self._io_lock:
                self._usage['search_cache_hits'] += 1
            clean = [item for item in cached if isinstance(item, dict)]
            self._search_memory[query] = clean
            return clean
        search = self.search_fn or self._default_search
        for attempt in range(2):
            with self._io_lock:
                self._usage['search_requests'] += 1
            try:
                batch = search(query, self.max_results)
                break
            except _RECOVERABLE_ERRORS as exc:
                retryable = isinstance(exc, (TimeoutError, urllib.error.URLError)
                                       ) and not isinstance(exc, urllib.error.HTTPError)
                if attempt or not retryable:
                    return exc
                with self._io_lock:
                    self._usage['search_retries'] = self._usage.get('search_retries', 0)+1
        clean = [item for item in (batch or []) if isinstance(item, dict)]
        self._search_memory[query] = clean
        _json_cache_write(self.cache_dir, "search", cache_key, clean)
        return clean

    def _default_search(self, query: str, n: int) -> list[dict]:
        if self.searxng_url:
            return searxng_search(self.searxng_url, query, max_results=n)
        return tavily_search(self.api_key, query, max_results=n)

    def _body_for_hit(self, hit: dict) -> tuple[list[Passage], str, str | None]:
        url = str(hit.get('url') or '')
        with self._lock_for(('body', url)):
            cached = self._body_cache.get(url)
            if cached is not None and (cached[0] or len(str(hit.get('raw_content') or '')) < MIN_BODY_CHARS):
                with self._io_lock:
                    self._usage['body_cache_hits'] += 1
                return cached
            with self._io_lock:
                self._usage['body_loads'] += 1
            outcome = self._body_for_hit_uncached(hit)
            if outcome[0] or host_of(url) in ('doi.org', 'dx.doi.org'):
                self._body_cache[url] = outcome
            return outcome

    def _body_for_hit_uncached(self, hit: dict) -> tuple[list[Passage], str, str | None]:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        url = str(hit.get("url") or "")
        title = str(hit.get("title") or '')
        raw = str(hit.get("raw_content") or "").strip()
        final_url = url
        identity = None
        if len(raw) < MIN_BODY_CHARS:
            try:
                page_title, body, final_url, _, identity = _document_text(
                    url, cache_dir=self.cache_dir, fetch_fn=self.fetch_fn, include_identity=True)
            except _RECOVERABLE_ERRORS as exc:
                return [], "", (
                    f"抓取失败（{url[:80]}）: {type(exc).__name__}: {exc}")
            title = title or page_title
            raw = body
        if len(raw) < MIN_BODY_CHARS:
            return [], "", None
        authority = authority_score(final_url, title)
        publisher = title or host_of(final_url) or final_url
        from .papers import document_identity
        identity = identity or document_identity(raw, final_url, url)
        passages = [
            Passage(
                text=piece, source=publisher, locator=final_url,
                retrieved_at=stamp, url=final_url, authority=authority,
                evidence_origin="search", features={'document_identity': identity})
            for _, piece in chunk_text(strip_markup(raw))
        ]
        return passages, final_url, None

    def _bodies(self, hits: list[dict], errors=None) -> tuple[list[Passage], list[str]]:
        selected = hits[:self.max_urls]
        workers = min(max(1, self.fetch_workers), max(1, len(selected)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(self._body_for_hit, selected))
        chunks: list[Passage] = []
        fetched: list[str] = []
        for passages, url, error in outcomes:
            if error:
                self.errors.append(error)
                if errors is not None:
                    errors.append(error)
            if passages:
                chunks.extend(passages)
                fetched.append(url)
        return chunks, fetched

    def _evidence_key(self, claim: object, structured: dict,
                      queries: list[str], k: int | None = None) -> str:
        payload = {
            "strategy": "cross-page-candidates-3",
            "version": PROMPT_VERSION,
            "rank_version": RANK_VERSION,
            "query_plan": QUERY_PLAN_VERSION,
            "text": getattr(claim, "text", ""),
            "cited_source": getattr(claim, "cited_source", ""),
            "cited_urls": list(getattr(claim, "cited_urls", []) or []),
            "query": getattr(claim, "query", ""),
            "queries": queries,
            "key_terms": list(getattr(claim, "key_terms", None) or []),
            "structured": structured,
            "metric_aliases": list(getattr(claim, "metric_aliases", None) or []),
            "max_rounds": self.max_rounds,
            "max_results": self.max_results,
            "max_urls": self.max_urls,
            "evidence_k": self.evidence_k if k is None else k,
        }
        if self._cache_namespace():
            payload["backend"] = self.name
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

    def _cached_evidence(self, claim: object, structured: dict,
                         queries: list[str], k: int | None = None) -> tuple[list[Passage], dict] | None:
        data = _json_cache_read(
            self.cache_dir, "evidence",
            self._evidence_key(claim, structured, queries, k=k))
        if not isinstance(data, dict):
            return None
        passages = _passages_from_cache(data.get("passages") or [])
        trace = data.get("trace") if isinstance(data.get("trace"), dict) else {}
        return passages, trace

    def _cache_evidence(self, claim: object, structured: dict,
                        queries: list[str], passages: list[Passage],
                        trace: dict, k: int | None = None) -> None:
        _json_cache_write(
            self.cache_dir, "evidence",
            self._evidence_key(claim, structured, queries, k=k),
            {"passages": [p.to_dict() for p in passages], "trace": trace})

    @staticmethod
    def _store_trace(claim: object, **trace) -> None:
        if not hasattr(claim, "retrieval_trace"):
            return
        claim.retrieval_trace = trace
        if hasattr(claim, "queries"):
            claim.queries = list(trace.get("queries") or [])
        if hasattr(claim, "structured") and trace.get("structured"):
            claim.structured = trace["structured"]
        if hasattr(claim, "search_rounds"):
            claim.search_rounds = int(trace.get("rounds") or 0)
        if hasattr(claim, "urls_fetched"):
            claim.urls_fetched = list(trace.get("urls_fetched") or [])
