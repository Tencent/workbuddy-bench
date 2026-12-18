"""Exact claim deduplication only; never infer aliases, units or equivalence."""
import json

VERSION = 'exact-claim-4'


def normalize_entities(claims, provider=None):
    # No alias model call or canonical override, including cached aliases.
    for claim in claims:
        claim.canonical_entity = ''
    return {'status': 'disabled', 'groups': []}


def fact_key(claim):
    fields = ('entity', 'metric', 'geo', 'time', 'value', 'unit')
    structured = claim.structured or {}
    values = tuple(str(structured.get(k, getattr(claim, k, ''))) for k in fields)
    if not claim.text or not all(values[i] for i in (0, 1, 3, 4)):
        return None
    # Preserve full text, all extracted qualifiers, citation identity and URLs.
    return (values[0], values[1], values[2], values[3], values[4], values[5],
            claim.text, json.dumps(structured, sort_keys=True, ensure_ascii=False),
            claim.cited_source, getattr(claim, 'citation_id', None),
            tuple(sorted(claim.cited_urls)))


def equivalent(a, b):
    key = fact_key(a)
    return key is not None and key == fact_key(b)


def deduplicate_claims(claims):
    output = []
    for claim in claims:
        if not claim.occurrences:
            claim.occurrences = [{'slide': claim.slide, 'text': claim.text,
                'cited_source': claim.cited_source, 'citation_id': claim.citation_id,
                'cited_urls': list(claim.cited_urls), 'structured': dict(claim.structured)}]
        match = next((rep for rep in output if equivalent(rep, claim)
                      and rep.verdict == claim.verdict), None)
        if match is None:
            output.append(claim)
        else:
            for occurrence in claim.occurrences:
                if occurrence not in match.occurrences:
                    match.occurrences.append(occurrence)
    return output
