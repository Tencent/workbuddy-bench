"""Bounded evidence coverage contract, not a semantic truth oracle.

No named entities, benchmark values or case IDs. Only high-risk linguistic
operators require extra structured output, within the existing model request.
"""
import re
from .evidence_contract import locate_quote
from .normalize import normalize_text, quantities

VERSION = 'coverage-1'
OPERATORS = {
    'universal': re.compile(r'全部|所有|均|每(?:个|种|项|一)|\b(?:all|every|each)\b', re.I),
    'superlative': re.compile(
        r'最高|最低|最大|最小|最优|首个|唯一|\b(?:highest|lowest|best|largest|smallest|only|first)\b',
        re.I,
    ),
    'comparison': re.compile(
        r'优于|劣于|相比|相较|比.{1,30}(?:更|高|低|快|慢)'
        r'|\b(?:better|worse|higher|lower|faster|slower)\s+than\b',
        re.I,
    ),
}
RANGE = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)\s*(?:[–—~～]|-(?!\d{2}-)|至|到|\bto\b)\s*(\d+(?:\.\d+)?)(?![\d.])', re.I)
NUMBER = re.compile(r'(?<![\d.])\d+(?:\.\d+)?(?![\d.])')


def requirements(text):
    text = normalize_text(text)
    checks = [{'id': kind, 'kind': kind, 'text': text} for kind, pattern in OPERATORS.items()
            if pattern.search(text)]
    # Do not interpret ISO dates, DOI/URL paths or identifier ranges as values.
    clean = re.sub(r'https?://\S+|\b10\.\d{4,9}/\S+|(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', '', text)
    for index, match in enumerate(RANGE.finditer(clean)):
        checks.append({'id': f'range_{index}', 'kind': 'range', 'text': match.group(),
                       'bounds': list(match.groups())})
    parts = [p.strip() for p in re.split(r'[，,；;]|以及|并且|同时', clean) if p.strip()]
    numeric = [p for p in parts if NUMBER.search(p)]
    if len(numeric) > 1:
        checks += [{'id': f'part_{i}', 'kind': 'part', 'text': p} for i, p in enumerate(numeric)]
    else:
        clauses = [p.strip() for p in re.split(r'；|;|并且|同时', clean) if len(p.strip()) >= 6]
        if len(clauses) > 1:
            checks += [{'id': f'part_{i}', 'kind': 'part', 'text': p} for i, p in enumerate(clauses)]
    return checks


def _valid_member_list(members):
    if not isinstance(members, list) or len(members) < 2 or not all(isinstance(m, dict) for m in members):
        return None
    names = [m.get('name') for m in members]
    if not all(isinstance(n, str) and len(n.strip()) >= 2 for n in names):
        return None
    return names if len(set(names)) == len(names) else None


def _valid_enumerated_population(kind, proof, claim):
    if kind not in ('universal', 'superlative'):
        return False
    members = proof.get('members', [])
    names = _valid_member_list(members)
    if names is None:
        return False
    population = proof.get('population_text', '')
    scope = normalize_text(claim.text + ' ' + str((claim.structured or {}).get('entity', '')))
    if not isinstance(population, str) or not population or population not in scope:
        return False
    entity = normalize_text(str((claim.structured or {}).get('entity', ''))).strip()
    operator = OPERATORS[kind].search(normalize_text(claim.text))
    prefix = normalize_text(claim.text)[:operator.start()].strip(' :：()（）') if operator else ''
    if population not in (entity, prefix):
        return False
    listed = [s.strip() for s in re.split(r'、|,|，|\band\b|和|与', population) if s.strip()]
    if len(listed) != len(names) or set(listed) != set(names):
        return False
    for member in members:
        located, _ = locate_quote(member.get('quote'), claim.passages)
        if not located or member['name'] not in normalize_text(located):
            return False
    return True


def _numeric_part_covered(requirement, quote):
    wanted = set(NUMBER.findall(requirement['text']))
    found = set(NUMBER.findall(normalize_text(quote)))
    provided = quantities(quote)
    for q in quantities(requirement['text']):
        if any(q.kind == p.kind and abs(q.value - p.value) <= 1e-12 * max(abs(q.value), 1)
               for p in provided):
            wanted -= set(NUMBER.findall(q.raw))
    return wanted <= found


def _check_requirement(requirement, supplied, claim):
    matches = [c for c in supplied if isinstance(c, dict) and c.get('id') == requirement['id']]
    if len(matches) != 1 or matches[0].get('covered') is not True:
        return None, 'missing_or_uncovered'
    proof = matches[0]
    quote, _ = locate_quote(proof.get('quote'), claim.passages)
    if not quote:
        return None, 'quote_not_in_allowed_evidence'
    kind = requirement['kind']
    if kind in OPERATORS and not OPERATORS[kind].search(quote):
        if not _valid_enumerated_population(kind, proof, claim):
            return None, 'quantifier_or_comparator_not_demonstrated'
    if kind == 'range':
        found = set(NUMBER.findall(normalize_text(quote)))
        if not all(bound in found for bound in requirement['bounds']):
            return None, 'range_endpoints_not_both_quoted'
    if kind == 'part' and not _numeric_part_covered(requirement, quote):
        return None, 'numeric_part_not_quoted'
    return quote, None


def validate(claim, data):
    required = requirements(claim.text)
    if not required:
        return {'required': [], 'complete': True, 'failures': []}
    supplied = data.get('coverage')
    supplied = supplied if isinstance(supplied, list) else []
    failures = []
    accepted = []
    for requirement in required:
        quote, error = _check_requirement(requirement, supplied, claim)
        if error is not None:
            failures.append({'id': requirement['id'], 'reason': error})
        else:
            accepted.append({'id': requirement['id'], 'quote': quote})
    return {'version': VERSION, 'required': required, 'complete': not failures,
            'failures': failures, 'accepted': accepted}
