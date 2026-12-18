"""Opt-in retrieval without paid search or query-generation providers.

Persist source documents, never facts/verdicts. Every cache hit is reranked with
the same scope, paper-identity and coverage rules as the web backend.
"""
import copy
import hashlib
import http.client
import json
import re
import sqlite3
import threading
import time
import urllib.request
import urllib.error
from html.parser import HTMLParser
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote, urlsplit, urlencode, urljoin

from .retrieval import Passage, chunk_text, rank_passages
from .web_evidence import (WebEvidenceRetriever, MIN_BODY_CHARS, _document_text,
    authority_score, strip_markup, FetchPayload)
from .papers import eligible, inspect, profile, doi_url
from .evidence_rank import rank_evidence, claim_spec, RECALL_K, _grain_ids, _passage_grains
from . import issuer_filings
from .free_transport import fetch_free_document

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


class FreeSearchUnavailable(RuntimeError):
    """Upstream failure, distinct from a valid empty response."""
    def __init__(self, message, errors=None):
        super().__init__(message)
        self.upstream_errors = errors or []
        self.retryable = not self.upstream_errors or any(
            any(term in str(item).lower() for term in ('timeout', 'timed out', '429', '503', 'connection'))
            for item in self.upstream_errors)


class FreeSearchCircuitOpen(RuntimeError):
    """A failed engine is temporarily suppressed, never cached as empty."""


def invalid_body_reason(body, title=''):
    """Conservative rejection of challenge/error bodies, never infer facts."""
    text = str(body or '').strip()
    low = (str(title or '')+' '+text[:4000]).lower()
    markers = ('_waf', 'cf-chl-', 'cf_chl_', 'captcha', 'verify you are human',
               'checking your browser', 'enable javascript and cookies',
               '人机验证', '安全验证', '访问验证')
    if any(x in low for x in markers) and (len(text) < 1200 or
            re.search(r'[A-Za-z0-9+/=_-]{500,}', text) or
            '_waf' in low or 'cf-chl-' in low or 'cf_chl_' in low):
        return 'challenge_payload'
    if len(text) < 500 and re.search(r'^(403 forbidden|access denied|just a moment|服务不可用)', low.strip()):
        return 'error_page'
    if len(text) >= 500 and len(re.sub(r'[A-Za-z0-9+/=_\s-]', '', text)) < len(text)*.005:
        if re.search(r'[A-Za-z0-9+/=_-]{500,}', text):
            return 'opaque_payload'
    return None


class SourceLinks(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links = []
        self.current = None
        self.labels = []
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.current = dict(attrs).get('href')
            self.labels = []
    def handle_data(self, data):
        if self.current:
            self.labels.append(data)
    def handle_endtag(self, tag):
        if tag != 'a' or not self.current:
            return
        url = urljoin(self.base, self.current)
        # Follow the current site and its subordinate asset hosts. No guessed parent domain.
        base_host = (urlsplit(self.base).hostname or '').lower().removeprefix('www.')
        target_host = (urlsplit(url).hostname or '').lower().removeprefix('www.')
        doc_hint = re.search(
            r'(?:/docs|/legal|/terms|/license|documentation|许可|条款|文档)',
            url + ' ' + ' '.join(self.labels),
            re.I,
        )
        same_or_doc = (
            target_host == base_host
            or target_host.endswith('.' + base_host)
            or urlsplit(url).path.lower().endswith('.pdf')
            or bool(doc_hint)
        )
        if urlsplit(url).scheme in ('http', 'https') and same_or_doc:
            self.links.append({'url': url.split('#')[0], 'title': ' '.join(
                self.labels).strip(), 'source_directory_url': self.base})
        self.current = None


def source_name(entity):
    """Source lookup alias only; never change the entity in the assertion."""
    value = re.sub(r'\s*[（(][0-9]{3,6}(?:\.[A-Za-z]{1,5})?[)）]\s*$', '', str(entity)).strip()
    patterns = [r'(?:股份有限公司|有限责任公司|有限公司|控股|集团|股份)$',
                r'[ ,]*(?:holdings?|limited|ltd\.?|incorporated|inc\.?|corporation|corp\.?|plc|group)$']
    for _ in range(3):
        before = value
        for pattern in patterns:
            shorter = re.sub(pattern, '', value, flags=re.I).strip(' ,')
            if len(shorter) >= 2:
                value = shorter
        if value == before:
            break
    return value


def select_source_hits(hits, family, limit=2):
    """Choose directories from the full returned list, not the first hits."""
    def score(hit):
        url = str(hit.get('url') or '')
        parts = urlsplit(url)
        label = url + ' ' + str(hit.get('title') or '')
        hints = (
            r'investor|financial|results|reports|投资者|财务报告|业绩'
            if family == 'financial'
            else r'official|release|announcement|docs|官网|官方|公告'
        )
        return (3*authority_score(url, str(hit.get('title') or ''))+2*bool(re.search(hints, label, re.I))
                - .4*max(0, len((parts.hostname or '').removeprefix('www.').split('.'))-2)
                - .1*len([x for x in parts.path.split('/') if x]))
    ranked = sorted(hits, key=score, reverse=True)
    seen = set()
    out = []
    for hit in ranked:
        host = (urlsplit(str(hit.get('url') or '')).hostname or '').lower().removeprefix('www.')
        if host and host not in seen:
            out.append(hit)
            seen.add(host)
        if len(out) >= limit:
            break
    return out


def source_family(claim):
    text = ' '.join([str(getattr(claim, 'text', '')), str(getattr(claim, 'query', ''))])
    if profile(claim)['dois']:
        return 'paper'
    if re.search(r'收入|营收|利润|财报|业绩|revenue|earnings|interim|annual report', text, re.I):
        return 'financial'
    product_pat = (
        r'发布|版本|模型|产品|开发|开源|许可|软件|终端|'
        r'release|version|model|product|software|license|code|agent|tool'
    )
    if re.search(product_pat, text, re.I):
        return 'product'
    return ''


_DIRECTORY_TERMS = {
    'financial': (
        r'report|result|interim|annual|financial|investor|press.?release|'
        r'业绩|报告|财报|中期|投资者|公告|新闻稿'
    ),
    'product': (
        r'release|news|blog|announcement|docs|setup|install|licen[cs]|legal|terms|'
        r'system|platform|terminal|发布|公告|更新|文档|安装|许可|条款|系统|终端'
    ),
    'paper': r'pdf|full.?text|download|论文|全文',
}

_QUARTER_PATTERNS = (
    r'第一季|一季度|Q1|first quarter',
    r'第二季|二季度|Q2|second quarter',
    r'第三季|三季度|Q3|third quarter',
    r'第四季|四季度|Q4|fourth quarter',
)


def _directory_link_score(hit, record, claim, family, years, link_years, text):
    score = 8 * bool(years & link_years) + 4 * hit['url'].lower().endswith('.pdf')
    base = (urlsplit(record['final_url']).hostname or '').removeprefix('www.')
    target = (urlsplit(hit['url']).hostname or '').removeprefix('www.')
    score += 3 * (target == base or target.endswith('.' + base))
    if family == 'financial':
        score += 3 * bool(re.search(r'financial.?report|财务报告|interim|中期', text, re.I))
        score += 2 * bool(re.search(r'results|业绩', text, re.I))
        period = str((getattr(claim, 'structured', {}) or {}).get('time') or '')
        if re.search(r'上半年|中期|半年度|H1|interim|first half', period, re.I):
            score += 5 * bool(re.search(r'中期|半年度|interim|H1|first half', text, re.I))
        for pat in _QUARTER_PATTERNS:
            if re.search(pat, period, re.I):
                score += 5 * bool(re.search(pat, text, re.I))
    elif family == 'product':
        wanted = str(getattr(claim, 'text', '')) + ' ' + str(getattr(claim, 'structured', {}))
        if re.search(r'开源|协议|许可|license|open.?source', wanted, re.I):
            score += 8 * bool(re.search(r'licen[cs]|legal|terms|open.?source|许可|协议|条款', text, re.I))
        if re.search(r'macOS|Linux|Windows|系统|平台|supported OS', wanted, re.I):
            score += 8 * bool(re.search(
                r'setup|install|system|platform|requirements|安装|设置|系统|平台', text, re.I))
    return score


def directory_links(record, claim, limit=3):
    family = source_family(claim)
    terms = _DIRECTORY_TERMS.get(family, r'pdf|report|报告')
    claim_blob = str(getattr(claim, 'text', '')) + ' ' + str(getattr(claim, 'structured', {}))
    years = set(re.findall(r'20\d{2}', claim_blob))
    scored = []
    for hit in record.get('source_links', []):
        text = hit['url'] + ' ' + hit['title']
        if not re.search(terms, text, re.I):
            continue
        link_years = set(re.findall(r'20\d{2}', text))
        if years and link_years and not years & link_years:
            continue
        score = _directory_link_score(hit, record, claim, family, years, link_years, text)
        scored.append((score, hit))
    scored.sort(key=lambda pair: -pair[0])
    seen = set()
    out = []
    for _, hit in scored:
        if hit['url'] not in seen and hit['url'] != record['final_url']:
            out.append(hit)
            seen.add(hit['url'])
    return out[:limit]


class DocumentStore:
    """Shared SQLite document store. TTL applies to lookup and local search."""
    def __init__(self, path, ttl=604800):
        self.path = str(Path(path).expanduser().resolve())
        self.ttl = float(ttl)
        if self.ttl <= 0:
            raise ValueError('Document TTL must be positive')
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connection() as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS documents '
                '(url TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched_at REAL NOT NULL)'
            )

    def connection(self):
        return closing(sqlite3.connect(self.path, timeout=30, isolation_level=None))

    def get(self, url):
        with self.lock, self.connection() as db:
            row = db.execute('SELECT payload FROM documents WHERE url=? AND fetched_at>?',
                (url, time.time()-self.ttl)).fetchone()
        record = json.loads(row[0]) if row else None
        return record if record and not invalid_body_reason(record.get('body'), record.get('title')) else None

    def put(self, url, payload):
        body = str(payload.get('body') or '')
        if len(body) < MIN_BODY_CHARS or invalid_body_reason(body, payload.get('title', '')):
            return False
        record = {**payload, 'sha256': hashlib.sha256(body.encode()).hexdigest()}
        # Retain original acquisition time on explicitly imported documents.
        stamp = float(record.get('fetched_at', time.time()))
        record['fetched_at'] = stamp
        with self.lock, self.connection() as db:
            db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)',
                (url, json.dumps(record, ensure_ascii=False), stamp))
        return True

    def records(self):
        with self.lock, self.connection() as db:
            rows = db.execute('SELECT payload FROM documents WHERE fetched_at>? ORDER BY url',
                (time.time()-self.ttl,)).fetchall()
        seen = set()
        records = []
        for row in rows:
            record = json.loads(row[0])
            if invalid_body_reason(record.get('body'), record.get('title')):
                continue
            key = (record.get('final_url'), record.get('sha256'))
            if key not in seen:
                records.append(record)
                seen.add(key)
        return records


def passages_for(record):
    url = record['final_url']
    title = record.get('title') or url
    chunks = chunk_text(strip_markup(record['body']))
    issuer = record.get('issuer_filing')
    if issuer:
        context = ''
        out = []
        for passage in _passages(record, url, title, chunks):
            passage.features['issuer_filing'] = {**issuer, 'period_context': context}
            context = issuer_filings.period_header(passage.text) or context
            out.append(passage)
        return out
    return _passages(record, url, title, chunks)


def _passages(record, url, title, chunks):
    return [Passage(text=text, source=title, url=url, locator=f'{url}#chars={offset}',
        retrieved_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(record['fetched_at'])),
        authority=authority_score(url, title), evidence_origin='search',
        features={'document_identity': record.get('document_identity') or {},
            'document_acquisition': record.get('acquisition', 'http_direct'),
            'document_sha256': record.get('sha256', ''),
            'source_directory_url': record.get('source_directory_url', '')})
        for offset, text in chunks]


def rank_view(passages):
    """Swap issuer filings to their ranking view; restore() returns verbatim text."""
    originals = {}
    view = []
    for passage in passages:
        issuer = (passage.features or {}).get('issuer_filing') or {}
        if issuer.get('name'):
            text = issuer_filings.filing_rank_text(passage.text, issuer['name'], issuer.get('period_context', ''))
            originals[(passage.url, text)] = passage.text
            passage = replace(passage, text=text)
        view.append(passage)
    def restore(ranked):
        for passage in ranked:
            original = originals.get((passage.url, passage.text))
            if original is not None:
                passage.text = original
                passage.features = {**(passage.features or {}), 'rank_view': 'issuer_filing_normalized'}
        return ranked
    return view, restore


def crossref_links(doi):
    """Metadata locates documents only; it is never used as fact evidence."""
    url = 'https://api.crossref.org/works/'+quote(doi, safe='')
    req = urllib.request.Request(url, headers={'Accept': 'application/json',
        'User-Agent': 'DeskEval-Slides/1.0'})
    with urllib.request.urlopen(req, timeout=15) as response:
        data = json.load(response)
    message = data.get('message')
    if not isinstance(message, dict) or str(message.get('DOI', '')).lower() != doi.lower():
        raise ValueError('Crossref DOI identity mismatch')
    urls = [message.get('URL', '')]
    urls += [item.get('URL', '') for item in message.get('link', []) if isinstance(item, dict)]
    return list(dict.fromkeys(u for u in urls if urlsplit(u).scheme in ('http', 'https')))


def free_searxng(url, query, n):
    params = urlencode({'q': query, 'format': 'json', 'categories': 'general', 'language': 'all'})
    request = urllib.request.Request(
        url.rstrip('/') + '/search?' + params,
        headers={'Accept': 'application/json', 'User-Agent': 'DeskEval-Slides/1.0'},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        data = json.load(response)
    if not isinstance(data, dict) or not isinstance(data.get('results'), list):
        raise ValueError('Invalid SearXNG response')
    errors = data.get('unresponsive_engines') or []
    hits = [dict(url=str(item['url']), title=str(item.get('title') or ''),
        content=str(item.get('content') or ''), engines=item.get('engines') or [])
        for item in data['results'] if isinstance(item, dict) and item.get('url')][:max(1, n)]
    if not hits and errors:
        raise FreeSearchUnavailable('SearXNG upstream unavailable', errors)
    return hits, errors


def rank_documents(claim, candidates, *, k, structured):
    provenance = {(p.url, p.text): copy.deepcopy(p.features) for p in candidates}
    view, restore = rank_view(candidates)
    ranked, info = rank_evidence(claim, view, k=k, structured=structured)
    for passage in restore(ranked):
        passage.features = {**provenance.get((passage.url, passage.text), {}), **passage.features}
    return ranked, info


class FreeEvidenceRetriever(WebEvidenceRetriever):
    handles_declared_urls = True

    def __init__(self, store_path, *, searxng_url='', document_ttl=604800,
                 fetch_fn=None, search_fn=None, crossref_fn=None,
                 search_interval=.35, search_retries=1, source_discovery=True, document_failure_backoff=60,
                 filing_registry=False, registry_get=None, **kwargs):
        # Never inherit credentials, paid transports, or old per-claim verdict caches.
        forbidden = set(kwargs) & {'api_key', 'name', 'cache_dir'}
        if forbidden:
            raise ValueError('Free backend does not accept '+', '.join(sorted(forbidden)))
        super().__init__(api_key='', name='free', cache_dir=None,
            searxng_url=searxng_url, fetch_fn=fetch_fn, **kwargs)
        self.store = DocumentStore(store_path, document_ttl)
        self.free_search = search_fn
        self.crossref_fn = crossref_fn or crossref_links
        self._doi_links = {}
        self.search_interval = max(0., float(search_interval))
        self.search_retries = min(2, max(0, int(search_retries)))
        self.source_discovery = bool(source_discovery)
        self._source_locations = {}
        self._source_failures = {}
        self._document_failures = {}
        self.document_failure_backoff = max(0., float(document_failure_backoff))
        self._free_stats = {'paid_search_requests': 0, 'searxng_requests': 0,
            'document_fetch_requests': 0, 'document_store_hits': 0,
            'local_index_hits': 0, 'crossref_requests': 0,
            'invalid_documents': 0, 'late_recovered_claims': 0, 'search_retries': 0,
            'search_circuit_skips': 0, 'document_backoff_skips': 0, 'filing_registry_requests': 0}
        self.service_events = []
        self.filing_registry = bool(filing_registry)
        self._registry_get = registry_get or issuer_filings.http_get
        self.registry = issuer_filings.HkexRegistry(get=self._counted_registry_get)
        self._deck_codes = {}
        self._issuers = {}
        self._filings = {}

    def _counted_registry_get(self, url):
        self._increment('filing_registry_requests')
        try:
            text = self._registry_get(url)
        except Exception as exc:
            self._event(service='filing_registry', status='unavailable', url=url,
                error_type=type(exc).__name__, http_status=getattr(exc, 'code', None))
            raise
        self._event(service='filing_registry', status='results', url=url, response_bytes=len(text))
        return text

    def _increment(self, key):
        with self._io_lock:
            self._free_stats[key] += 1

    def _event(self, **item):
        with self._io_lock:
            self.service_events.append(item)

    _search_slots = threading.BoundedSemaphore(2)
    _search_gate = threading.Lock()
    _next_search = {}
    _circuit_state = {}

    def _default_search(self, query, n):
        key = self.searxng_url or self.free_search
        for attempt in range(self.search_retries+1):
            with self._search_slots:
                with self._search_gate:
                    state = self._circuit_state.setdefault(key, {'failures': 0, 'until': 0})
                    if time.monotonic() < state['until']:
                        self._increment('search_circuit_skips')
                        self._event(service='searxng', status='circuit_open', query=query)
                        raise FreeSearchCircuitOpen('Free search circuit open after upstream failures')
                    delay = max(0., self._next_search.get(key, 0)-time.monotonic())
                    if delay:
                        time.sleep(delay)
                    self._next_search[key] = time.monotonic()+self.search_interval
                try:
                    result = self._search_attempt(query, n)
                except _RECOVERABLE_ERRORS as exc:
                    with self._search_gate:
                        state['failures'] += 1
                        if state['failures'] >= 3:
                            state['until'] = time.monotonic() + 30
                            state['failures'] = 0
                    transient = (
                        (isinstance(exc, FreeSearchUnavailable) and exc.retryable)
                        or isinstance(exc, TimeoutError)
                        or (isinstance(exc, urllib.error.HTTPError) and exc.code in (429, 502, 503, 504))
                        or (isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError))
                    )
                    if not transient:
                        raise
                    if attempt >= self.search_retries:
                        # Parent transport also retries URLError; contain the total here.
                        raise FreeSearchUnavailable(
                            'Free search retries exhausted: ' + type(exc).__name__,
                            getattr(exc, 'upstream_errors', []),
                        ) from exc
                else:
                    with self._search_gate:
                        state['failures'] = 0
                        state['until'] = 0
                    return result
            self._increment('search_retries')
            time.sleep(.5*(attempt+1))

    def _search_attempt(self, query, n):
        if not self.searxng_url and self.free_search is None:
            raise RuntimeError('Free web discovery unavailable: configure SearXNG')
        self._increment('searxng_requests')
        try:
            if self.free_search:
                result, errors = self.free_search(query, n), []
            else:
                result, errors = free_searxng(self.searxng_url, query, n)
            sites = re.findall(r'(?<![-\w])site:([a-zA-Z0-9.-]+)', query)
            before = len(result)
            if sites:
                result = [hit for hit in result if any(
                    (urlsplit(str(hit.get('url') or '')).hostname or '').lower() == site.lower()
                    or (urlsplit(str(hit.get('url') or '')).hostname or '').lower().endswith('.'+site.lower())
                    for site in sites)]
            self._event(service='searxng', status='partial_failure' if errors else 'results' if result else 'empty',
                query=query, upstream_errors=errors, site_rejected=before-len(result))
            return result
        except Exception as exc:
            self._event(service='searxng', status='unavailable', error_type=type(exc).__name__, query=query,
                upstream_errors=getattr(exc, 'upstream_errors', []), http_status=getattr(exc, 'code', None))
            raise

    def _body_for_hit(self, hit):
        # TTL is checked on every access; per-session memory cannot revive stale bodies.
        url = str(hit.get('url') or '')
        with self._lock_for(('body', url)):
            return self._body_for_hit_uncached(hit)

    def _fetch_free_body(self, url, captured):
        challenge_tokens = ('EO_Bot_Ssid', '__tst_status', 'cf-chl-')

        def acquire(target):
            payload = self.fetch_fn(target) if self.fetch_fn else fetch_free_document(target)
            captured.append(payload)
            raw = payload.raw if isinstance(payload, FetchPayload) else payload
            sample = (
                raw[:5000].decode('utf-8', errors='replace')
                if isinstance(raw, bytes) else str(raw)[:5000]
            )
            if sample.lstrip().lower().startswith('<script') and any(
                    token in sample for token in challenge_tokens):
                raise ValueError('challenge_script_response')
            return payload

        return _document_text(
            url, cache_dir=None, fetch_fn=acquire, include_identity=True)

    @staticmethod
    def _extract_source_links(content_type, final_url, captured):
        if 'pdf' in content_type.lower() or not captured:
            return []
        payload = captured[0]
        raw = payload.raw if isinstance(payload, FetchPayload) else payload
        html = (
            raw.decode(getattr(payload, 'charset', None) or 'utf-8', errors='replace')
            if isinstance(raw, bytes) else str(raw)
        )
        parser = SourceLinks(final_url)
        parser.feed(html)
        return parser.links[:1000]

    def _record_doc_fetch_error(self, url, exc, captured):
        payload = captured[0] if captured else None
        raw = payload.raw if isinstance(payload, FetchPayload) else payload
        diagnostic = {
            'response_bytes': len(raw) if isinstance(raw, (bytes, str)) else None,
            'content_type': getattr(payload, 'content_type', ''),
            'http_status': getattr(exc, 'code', None),
        }
        exc_text = str(exc)
        if exc_text == 'challenge_script_response':
            reason = 'challenge_script_response'
        elif 'PDF URL' in exc_text and 'HTML/JavaScript' in exc_text:
            reason = 'pdf_returned_html'
        else:
            reason = type(exc).__name__
        invalid = reason in ('challenge_script_response', 'pdf_returned_html')
        if invalid:
            self._increment('invalid_documents')
        self._event(
            service='document',
            status='invalid_body' if invalid else 'unavailable',
            url=url,
            error_type=type(exc).__name__,
            reason=reason,
            **diagnostic,
        )
        error = 'Free document fetch failed: ' + reason
        self._document_failures[url] = (time.monotonic(), error)
        return [], url, error

    def _body_for_hit_uncached(self, hit):
        url = str(hit.get('url') or '')
        if urlsplit(url).scheme not in ('http', 'https'):
            return [], url, 'Free document URL must use HTTP(S)'
        record = self.store.get(url)
        failure = self._document_failures.get(url)
        if not record and failure and time.monotonic() - failure[0] < self.document_failure_backoff:
            self._increment('document_backoff_skips')
            return [], url, failure[1]
        if record:
            self._increment('document_store_hits')
        else:
            self._increment('document_fetch_requests')
            captured = []
            try:
                title, body, final, content_type, identity = self._fetch_free_body(url, captured)
                reason = invalid_body_reason(body, title)
                if reason:
                    self._increment('invalid_documents')
                    self._event(service='document', status='invalid_body', url=url, reason=reason)
                    error = 'Free document rejected: ' + reason
                    self._document_failures[url] = (time.monotonic(), error)
                    return [], final, error
                links = self._extract_source_links(content_type, final, captured)
            except _RECOVERABLE_ERRORS as exc:
                return self._record_doc_fetch_error(url, exc, captured)
            acquisition = getattr(
                captured[0] if captured else None, 'acquisition', 'http_direct')
            extra = {'issuer_filing': hit['issuer_filing']} if hit.get('issuer_filing') else {}
            record = dict(
                title=title, body=body, final_url=final, content_type=content_type,
                document_identity=identity, fetched_at=time.time(),
                acquisition=acquisition, source_links=links,
                source_directory_url=hit.get('source_directory_url', ''),
                **extra,
            )
            if not self.store.put(url, record):
                error = 'Free document has insufficient body'
                self._document_failures[url] = (time.monotonic(), error)
                return [], final, error
            self._document_failures.pop(url, None)
            record = self.store.get(url)
        return passages_for(record), record['final_url'], None

    def _cached_evidence(self, *args, **kwargs):
        return None

    def _cache_evidence(self, *args, **kwargs):
        pass

    def prepare_claims(self, claims):
        # No unvalidated broad-source orchestration; keep original sharing boundaries.
        from .shared_evidence import SharedEvidence
        self._shared = SharedEvidence()
        self._deck_codes = issuer_filings.deck_codes(claims, source_name)

    def _registry_issuer(self, entity, alias):
        key = alias.lower()
        with self._lock_for(('registry_issuer', key)):
            if key in self._issuers:
                return self._issuers[key], None
            if time.monotonic()-self._source_failures.get(('registry', key), -float('inf')) < 60:
                return None, 'Filing registry backoff'
            code = self._deck_codes.get(key, '')
            plain = re.sub(r'\s*[（(][^)）]*[)）]\s*$', '', entity).strip()
            try:
                issuer = self.registry.resolve(
                    code=code,
                    names=() if code else issuer_filings.registry_names([plain]),
                )
            except _RECOVERABLE_ERRORS as exc:
                self._source_failures[('registry', key)] = time.monotonic()
                return None, 'Filing registry unavailable: ' + type(exc).__name__
            if issuer:
                issuer['identity_basis'] = 'deck_stock_code' if code else 'exact_registry_name'
            self._issuers[key] = issuer
            return issuer, None

    def _filing_candidates(self, claim):
        """Issuer's own results announcement for the asserted calendar period."""
        if not self.filing_registry or source_family(claim) != 'financial':
            return [], []
        structured = getattr(claim, 'structured', {}) or {}
        entity = str(getattr(claim, 'canonical_entity', '') or structured.get('entity') or '')
        alias = source_name(entity)
        label = str(structured.get('time') or '')
        grains = list(_grain_ids(label))+(['year'] if 'year' in _passage_grains(label) else [])
        targets = issuer_filings.period_targets(label, grains)
        if not alias or not targets:
            return [], []
        issuer, error = self._registry_issuer(entity, alias)
        if not issuer:
            return [], [error] if error else []
        lang = 'zh' if re.search(r'[\u4e00-\u9fff]', str(getattr(claim, 'text', ''))) else 'en'
        candidates = []
        errors = []
        for end in targets:
            key = (issuer['stock_id'], end.isoformat(), lang)
            with self._lock_for(('registry_filing', key)):
                filings = self._filings.get(key)
                if filings is None:
                    try:
                        filings = self.registry.results_announcements(issuer['stock_id'], end, lang)
                        self._filings[key] = filings
                    except _RECOVERABLE_ERRORS as exc:
                        errors.append('Filing registry unavailable: ' + type(exc).__name__)
                        continue
            for filing in filings[:1]:
                meta = {
                    'registry': 'hkexnews',
                    'stock_code': issuer['code'],
                    'name': issuer['name'],
                    'identity_basis': issuer['identity_basis'],
                    **{k: filing[k] for k in ('title', 'category', 'published', 'period_end')},
                }
                ps, _, error = self._body_for_hit({'url': filing['url'], 'issuer_filing': meta})
                candidates.extend(ps)
                if error:
                    errors.append(error)
        return candidates, errors

    def _local_candidates(self, claim):
        candidates = [p for row in self.store.records() for p in passages_for(row)]
        view, restore = rank_view(eligible(claim, candidates))
        return restore(rank_passages(claim_spec(claim).lexical, view, k=RECALL_K))

    @staticmethod
    def _source_discovery_query(entity, family):
        if family == 'product':
            return '"' + entity.replace('"', '') + '"'
        has_cjk = bool(re.search(r'[\u4e00-\u9fff]', entity))
        if has_cjk:
            suffix = '投资者关系 财务报告' if family == 'financial' else '官方 产品 文档'
        else:
            suffix = (
                'investor relations financial reports'
                if family == 'financial' else 'official product documentation'
            )
        return entity + ' ' + suffix

    def _discover_source_hits(self, entity, family):
        key = (entity.lower(), family)
        with self._lock_for(('source_location', key)):
            hits = self._source_locations.get(key)
            if hits is None and time.monotonic() - self._source_failures.get(key, -float('inf')) < 60:
                hits = []
            if hits is None:
                query = self._source_discovery_query(entity, family)
                result = self._search_one(query)
                if isinstance(result, Exception):
                    hits = []  # Short backoff is not a cached empty search result.
                    self._source_failures[key] = time.monotonic()
                else:
                    hits = select_source_hits(result, family)
                    self._source_locations[key] = hits
            return list(hits)

    def _initial_source_roots(self, claim):
        candidates = []
        records = self.store.records()
        raw_entity = getattr(claim, 'canonical_entity', '') or (
            getattr(claim, 'structured', {}) or {}).get('entity') or ''
        entity = source_name(raw_entity)
        cited = set(getattr(claim, 'cited_urls', []) or [])
        roots = [
            r for r in records
            if r['final_url'] in cited or (
                entity and entity.lower() in (
                    r.get('title', '') + ' ' + r.get('body', '')[:2000]
                ).lower()
            )
        ]
        family = source_family(claim)
        if entity and family in ('financial', 'product') and (self.searxng_url or self.free_search):
            for hit in self._discover_source_hits(entity, family):
                ps, _, _ = self._body_for_hit(hit)
                candidates.extend(ps)
                row = self.store.get(str(hit.get('url') or ''))
                if row:
                    roots.append(row)
        return candidates, roots

    def _crawl_directory_hop(self, claim, roots, seen, candidates):
        next_roots = []
        used = 0
        structured = dict(getattr(claim, 'structured', {}) or {})
        for record in roots:
            for hit in directory_links(record, claim, limit=self.max_urls):
                url = hit['url']
                failure = self._document_failures.get(url)
                if url in seen or (
                        failure and time.monotonic() - failure[0] < self.document_failure_backoff):
                    continue
                seen.add(url)
                used += 1
                ps, _, _ = self._body_for_hit(hit)
                candidates.extend(ps)
                row = self.store.get(url)
                if row:
                    next_roots.append(row)
                _, rank = rank_documents(
                    claim, eligible(claim, candidates),
                    k=self.evidence_k, structured=structured,
                )
                if rank.get('adequate'):
                    return next_roots, True
                if used >= self.max_urls:
                    return next_roots, False
        return next_roots, False

    def _source_candidates(self, claim):
        if not self.source_discovery:
            return []
        # First exploit already acquired/cited directory pages without searching.
        candidates, roots = self._initial_source_roots(claim)
        seen = set()
        # Two bounded directory hops, enough for home -> report list -> PDF.
        for _ in range(2):
            if not roots:
                break
            roots, adequate = self._crawl_directory_hop(claim, roots, seen, candidates)
            if adequate:
                return candidates
        return candidates

    def finalize_claims(self, claims, k=None):
        """Rerank each gap against the completed corpus; no search/model calls."""
        k = self.evidence_k if k is None else max(1, k)
        for claim in claims:
            prior = copy.deepcopy(getattr(claim, 'retrieval_trace', {}) or {})
            if prior.get('ranking', {}).get('adequate'):
                continue
            best, ranking = rank_documents(claim, self._local_candidates(claim), k=k,
                structured=dict(getattr(claim, 'structured', {}) or {}))
            if not ranking.get('adequate'):
                continue
            claim.passages = copy.deepcopy(best)
            self._store_trace(claim, **{**prior, 'ranking': ranking,
                'late_corpus_recheck': {'recovered': True, 'prior_ranking': prior.get('ranking', {}),
                                       'network_requests': 0}})
            self._increment('late_recovered_claims')
            if self._shared is not None:
                self._shared.add(claim, best)

    def _fetch_direct_urls(self, claim, direct, candidates, fetched, errors):
        cited = set(getattr(claim, 'cited_urls', []) or [])
        for url in direct[:self.max_urls]:
            ps, final, error = self._body_for_hit({'url': url})
            if error:
                errors.append(error)
            if ps:
                fetched.append(final)
            candidates.extend(
                replace(p, declared_url=url, evidence_origin='declared_url')
                if url in cited else p
                for p in ps
            )

    def _fetch_crossref_doi_urls(self, dois, direct, candidates, fetched, errors):
        for doi in dois[:self.max_urls]:
            with self._lock_for(('crossref', doi)):
                links = self._doi_links.get(doi)
                if links is None:
                    try:
                        self._increment('crossref_requests')
                        links = self.crossref_fn(doi)
                        self._doi_links[doi] = links
                    except _RECOVERABLE_ERRORS as exc:
                        errors.append('Crossref unavailable: ' + type(exc).__name__)
                        links = []
            for url in links[:self.max_urls]:
                if url in direct:
                    continue
                ps, final, error = self._body_for_hit({'url': url})
                candidates.extend(ps)
                if ps:
                    fetched.append(final)
                if error:
                    errors.append(error)

    def _retrieve_direct_and_doi(self, claim, candidates, k, structured):
        direct = list(dict.fromkeys(getattr(claim, 'cited_urls', []) or []))
        dois = profile(claim)['dois']
        direct += [doi_url(d) for d in dois if doi_url(d) not in direct]
        errors = []
        fetched = []
        self._fetch_direct_urls(claim, direct, candidates, fetched, errors)
        best, ranking = rank_documents(
            claim, eligible(claim, candidates), k=k, structured=structured)
        if not ranking.get('adequate'):
            self._fetch_crossref_doi_urls(dois, direct, candidates, fetched, errors)
            best, ranking = rank_documents(
                claim, eligible(claim, candidates), k=k, structured=structured)
        return best, ranking, fetched, errors

    def _retrieve_filing_stage(self, claim, candidates, k, structured, body_only, errors):
        filing, filing_errors = self._filing_candidates(claim)
        errors.extend(filing_errors)
        if not filing:
            return None
        candidates.extend(filing)
        best, ranking = rank_documents(
            claim, eligible(claim, candidates), k=k, structured=structured)
        if self._shared is not None and not body_only:
            self._shared.add(claim, filing)
        if ranking.get('adequate'):
            self._store_trace(
                claim, strategy='free_issuer_filing', ranking=ranking,
                paper_identity=inspect(claim, candidates), retrieval_errors=errors,
            )
            return copy.deepcopy(best)
        return None

    def retrieve(self, claim, k=None, provider=None, *, body_only=False):
        k = self.evidence_k if k is None else max(1, k)
        structured = dict(getattr(claim, 'structured', {}) or {})
        candidates = self._local_candidates(claim)
        best, ranking = rank_documents(claim, candidates, k=k, structured=structured)
        if ranking.get('adequate'):
            self._increment('local_index_hits')
            self._store_trace(
                claim, strategy='free_local_index', ranking=ranking,
                paper_identity=inspect(claim, candidates), retrieval_errors=[],
            )
            if self._shared is not None and not body_only:
                self._shared.add(claim, best)
            return copy.deepcopy(best)

        best, ranking, fetched, errors = self._retrieve_direct_and_doi(
            claim, candidates, k, structured)
        if self._shared is not None and not body_only:
            self._shared.add(claim, candidates)
        if ranking.get('adequate'):
            self._store_trace(
                claim, strategy='free_direct_source', ranking=ranking,
                urls_fetched=fetched, paper_identity=inspect(claim, candidates),
                retrieval_errors=errors,
            )
            return copy.deepcopy(best)

        filing_hit = self._retrieve_filing_stage(
            claim, candidates, k, structured, body_only, errors)
        if filing_hit is not None:
            return filing_hit

        candidates.extend(self._source_candidates(claim))
        best, ranking = rank_documents(
            claim, eligible(claim, candidates), k=k, structured=structured)
        if ranking.get('adequate'):
            self._store_trace(
                claim, strategy='free_source_directory', ranking=ranking,
                paper_identity=inspect(claim, candidates), retrieval_errors=errors,
            )
            return copy.deepcopy(best)

        fallback = []
        if self.searxng_url or self.free_search is not None:
            # Never pay for model-generated retrieval queries in this mode.
            fallback = super()._retrieve(claim, k=k, provider=None, body_only=True)
        else:
            errors.append('Free web discovery unavailable: SearXNG not configured')
        candidates.extend(fallback)
        best, ranking = rank_documents(
            claim, eligible(claim, candidates), k=k, structured=structured)
        trace = dict(getattr(claim, 'retrieval_trace', {}) or {})
        errors.extend(trace.get('retrieval_errors') or [])
        self._store_trace(
            claim,
            **{
                **trace,
                'strategy': 'free_gap_retrieval',
                'ranking': ranking,
                'paper_identity': inspect(claim, candidates),
                'retrieval_errors': list(dict.fromkeys(errors)),
                'free_discovery_status': 'unavailable' if errors else 'complete',
            },
        )
        return copy.deepcopy(best)

    def usage_summary(self):
        return {**super().usage_summary(), **self._free_stats,
            'free_services': copy.deepcopy(self.service_events)}

    def to_dict(self):
        return {
            **super().to_dict(),
            'mode': 'strict_free',
            'paid_fallback': False,
            'model_query_rewrite': False,
            'document_store': self.store.path,
            'document_ttl_seconds': self.store.ttl,
            'source_discovery': self.source_discovery,
            'document_failure_backoff_seconds': self.document_failure_backoff,
            'search_interval_seconds': self.search_interval,
            'search_retries': self.search_retries,
            'late_corpus_recheck': True,
            'search_circuit_failure_threshold': 3,
            'search_circuit_cooldown_seconds': 30,
            'web_discovery_configured': bool(self.searxng_url or self.free_search),
            'filing_registry': 'hkexnews' if self.filing_registry else None,
            'filing_rank_normalization': issuer_filings.normalization_available(),
        }
