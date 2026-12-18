"""Deck-local candidate documents: exact source identity or explicit group IDs.

Sharing never means fact equivalence; every claim is reranked and judged alone.
"""
import threading
from dataclasses import replace
from .evidence_rank import rank_evidence


def source_group(claim):
    source = getattr(claim, 'cited_source', '')
    return ('source', source) if source else None


def keys(claim):
    out = []
    if source_group(claim):
        out.append(source_group(claim))
    out += [('url', u) for u in getattr(claim, 'cited_urls', []) if u]
    group = getattr(claim, 'cross_page_group', '')
    if group:
        out.append(('candidate', group))
    from .papers import profile
    out += [('doi', d) for d in profile(claim)['dois']]
    return out


class SharedEvidence:
    def __init__(self):
        self.pools = {}
        self.lock = threading.Lock()
        self.trace = {'strategy': 'exact-source-candidates-3', 'groups': [], 'claims_served': 0}

    def add(self, claim, passages):
        with self.lock:
            for key in keys(claim):
                pool = self.pools.setdefault(key, {})
                for p in passages:
                    if p.text and p.evidence_origin != 'search_snippet':
                        pool[(p.url, p.source, p.text)] = replace(
                            p, evidence_origin='cross_page_document', declared_url='')

    def prepare(self, claims, backend):
        url_members = {}
        for claim in claims:
            for url in set(getattr(claim, 'cited_urls', []) or []):
                url_members.setdefault(url, []).append(claim)
        for url, members in sorted(url_members.items(), key=lambda x: -len(x[1]))[:6]:
            if len(members) < 2:
                continue
            errors = []
            passages, urls = backend._bodies([{'url': url, 'title': url}], errors=errors)
            for member in members:
                self.add(member, passages)
            self.trace['groups'].append({'url': url, 'members': len(members),
                                         'urls': urls, 'errors': errors})
        grouped = {}
        for c in claims:
            key = source_group(c)
            if key:
                grouped.setdefault(key, []).append(c)
        for key, members in sorted(grouped.items(), key=lambda x: -len(x[1]))[:6]:
            if len(members) < 2:
                continue
            if all(self.retrieve(c, getattr(backend, 'evidence_k', 3), count=False) for c in members):
                continue
            from .papers import profile, doi_url
            identifiers = profile(members[0])['dois']
            if identifiers:
                pool, urls = backend._bodies([{'url': doi_url(d), 'title': ''} for d in identifiers[:backend.max_urls]])
                for c in members:
                    self.add(c, pool)
                self.trace['groups'].append({'doi_prefetch': identifiers, 'members': len(members), 'urls': urls})
                # Claim-specific retrieval handles missing facts without an
                # additional shared broad-source search.
                continue
            from .web_evidence import select_hits
            query = key[1]  # Full citation, including parentheses; no year/type inference.
            hits = backend._search_queries([query])
            selected = select_hits(hits, query, None, limit=backend.max_urls)
            pool, urls = backend._bodies(selected)
            for c in members:
                self.add(c, pool)
            self.trace['groups'].append({'source': query, 'members': len(members), 'urls': urls})

    def retrieve(self, claim, k, require_adequate=True, *, count=True):
        with self.lock:
            candidates = {}
            for key in keys(claim):
                candidates.update(self.pools.get(key, {}))
        if not candidates:
            return None
        from .papers import eligible, inspect
        identity = inspect(claim, list(candidates.values()))
        candidates = {i: p for i, p in enumerate(eligible(claim, list(candidates.values())))}
        if not candidates:
            return None
        best, ranking = rank_evidence(claim, list(candidates.values()), k=k, structured=claim.structured)
        if not require_adequate:
            ranking['value_neutral_recovery'] = True
        if not best or (require_adequate and not ranking['adequate']):
            return None
        if count:
            with self.lock:
                self.trace['claims_served'] += 1
        return best, {'ranking': ranking, 'strategy': 'cross_page_candidates',
                     'paper_identity': identity,
                     'candidate_count': len(candidates), 'shared_keys': [list(k) for k in keys(claim)]}
