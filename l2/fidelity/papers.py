"""Deterministic scholarly queries and explicit citation identity, no API keys.

Document identity is separate from factual support. A DOI in a references list
is not the DOI of the containing paper. Unknown identity stays unknown.
"""
import re
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlsplit
from .normalize import normalize_text

VERSION = 'papers-1'
DOI = re.compile(r'(?<![A-Za-z0-9])10\.\d{4,9}/[^\s<>"，。；]+', re.I)
ACADEMIC = re.compile(r'论文|期刊|课题组|研究团队|研究所|实验室|大学|学院|\b(?:doi|paper|journal|university|laboratory)\b', re.I)
BIBLIOGRAPHY = re.compile(
    r'\b(?:19|20)\d{2}\s*[,;]\s*\d+\s*[,;:]\s*\d+\s*[–-]\s*\d+|\b\d+\s*,\s*\d+\s*[–-]\s*\d+\s*\((?:19|20)\d{2}\)')


def dois(text):
    # URL query/fragment parameters are not part of a DOI path.
    text = re.sub(r'https?://[^\s<>"，。；]+',
                lambda m: unquote(urlsplit(m.group()).path), text, flags=re.I)
    found = []
    for match in DOI.finditer(normalize_text(text)):
        value = match.group().rstrip('.,;:，。；：')
        for opening, closing in [('(', ')'), ('[', ']'), ('{', '}')]:
            while value.endswith(closing) and value.count(closing) > value.count(opening):
                value = value[:-1]
        if value and value.lower() not in found:
            found.append(value.lower())
    return found


def _clean_source_prefix(text):
    return re.sub(r'^(?:来源|出处|source)\s*[:：]\s*', '', normalize_text(text).strip(), flags=re.I)


def profile(claim):
    text = str(getattr(claim, 'text', '') or '')
    citation = str(getattr(claim, 'cited_source', '') or '')
    urls = list(getattr(claim, 'cited_urls', []) or [])
    identifiers = dois(' '.join([text, citation] + urls))
    academic = bool(identifiers or ACADEMIC.search(text + ' ' + citation) or BIBLIOGRAPHY.search(citation))
    titles = re.findall(r'《([^》]{8,300})》|[“"]([^”"]{15,300})[”"]', citation) if academic else []
    titles = [a or b for a, b in titles]
    entity = str((getattr(claim, 'structured', None) or {}).get('entity', ''))
    same_as_citation = bool(citation and _clean_source_prefix(text) == _clean_source_prefix(citation))
    bibliographic = bool(identifiers and (dois(entity) or same_as_citation))
    return {'active': academic, 'dois': identifiers, 'titles': titles,
            'citation': citation, 'bibliographic': bibliographic}


def doi_url(doi):
    return 'https://doi.org/'+quote(doi, safe='/')


def queries(claim, *, expansion=False):
    p = profile(claim)
    if not p['active']:
        return []
    from .query_plan import strip_values
    if p['dois'] and not expansion:
        return ['"'+d+'"' for d in p['dois'][:2]]
    if p['titles'] and not expansion:
        return ['"'+t+'"' for t in p['titles'][:2]]
    # Keep original methods/authors/institutions; generic extracted labels such
    # as "publication time" must not replace the technical proposition.
    text = strip_values(str(getattr(claim, 'text', '') or ''))
    candidates = [text, p['citation']] if expansion else [text]
    return list(dict.fromkeys(q for q in candidates if len(q.strip()) >= 4))


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.dois = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() != 'meta':
            return
        attrs = dict(attrs)
        name = (attrs.get('name') or attrs.get('property') or '').lower()
        if name in ('citation_doi', 'prism.doi', 'dc.identifier'):
            self.dois.extend(dois(attrs.get('content', '')))


def document_identity(text, url='', requested_url=''):
    identifiers = []
    origins = []
    for u in (url, requested_url):
        parts = urlsplit(u)
        if (parts.hostname or '').lower() in ('doi.org', 'dx.doi.org'):
            identifiers += dois(unquote(parts.path))
            origins.append('doi_resolver_url')
    parser = _Meta()
    try:
        parser.feed(text[:30000])
    except (ValueError, AssertionError):
        pass
    if parser.dois:
        identifiers += parser.dois
        origins.append('document_meta')
    # Do not infer identity from body mentions, bibliographies or search snippets.
    return {'dois': sorted(set(identifiers)), 'origins': sorted(set(origins))}


def inspect(claim, passages):
    p = profile(claim)
    if not p['active']:
        return {}
    expected = set(p['dois'])
    documents = {}
    for passage in passages:
        identity = (passage.features or {}).get('document_identity') or document_identity('', passage.url)
        actual = set(identity.get('dois') or [])
        status = ('unverified' if not expected or not actual else
                'matched_identifier' if len(actual) == 1 and actual <= expected else
                'different_identifier' if not actual & expected else 'ambiguous_identifiers')
        documents[(passage.url, status)] = {'url': passage.url, 'status': status, 'dois': sorted(actual)}
    statuses = {d['status'] for d in documents.values()}
    status = ('matched_identifier' if 'matched_identifier' in statuses else
            'different_identifier' if statuses == {'different_identifier'} else
            'no_readable_document' if not passages else 'unverified')
    return {'version': VERSION, 'expected_dois': p['dois'], 'bibliographic': p['bibliographic'],
            'status': status, 'documents': list(documents.values()),
            'note': 'Identifier match is not factual support; unknown identity is not a false citation.'}


def eligible(claim, passages):
    if not profile(claim)['bibliographic']:
        return passages
    return [p for p in passages if inspect(claim, [p])['status'] == 'matched_identifier']
