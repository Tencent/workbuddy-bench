"""Local sentence/table-row scope features. Unknown is not a contradiction."""
import re
from .normalize import normalize_text

SPLIT = re.compile(r'\n+|[。！？；;]|(?<=[.!?])\s+(?=[A-Z])')
BOILERPLATE = re.compile(
    r'开发者社区|控制台|登录|首页|导航|copyright|sign in|log in|navigation|developer\s+(?:portal|community)', re.I)
ANAPHORA = re.compile(r'公司|集团|本期|该|其|\b(?:it|its|the company|the group)\b', re.I)
REPORT_ROW = re.compile(r'^(?:\d{4}\s*年?|[1-4][qQ]\d{4})\s*(?:财务摘要|financial (?:summary|highlights))', re.I)


def units(text):
    rows = []
    header = ''
    for raw in SPLIT.split(normalize_text(text)):
        row = raw.strip()
        if not row:
            continue
        if row.startswith('|'):
            if re.fullmatch(r'[|\s:\-]+', row):
                continue
            if not header:
                header = row
            elif any(ch.isdigit() for ch in row):
                row = header+' '+row
        else:
            header = ''
        rows.append(row)
    return rows


def bases(text):
    text = normalize_text(text).lower()
    out = set()
    for label, pattern in [('non_ifrs', r'non[-\s]?ifrs|非国际财务报告准则'),
                          ('non_gaap', r'non[-\s]?gaap|非公认会计准则')]:
        if re.search(pattern, text):
            out.add(label)
            text = re.sub(pattern, ' ', text)
    for label, pattern in [('ifrs', r'(?<![a-z])ifrs(?![a-z])|国际财务报告准则'), ('gaap', r'(?<![a-z])gaap(?![a-z])|公认会计准则'),
                          ('forecast', r'预计|预测|预期|\bforecast|\bprojected'),
                          ('actual', r'实际|\bactual'), ('excluding', r'剔除|不含|扣除|\bexcluding'),
                          ('including', r'包含|包括|计入|\bincluding')]:
        if re.search(pattern, text):
            out.add(label)
    for mode, pattern in [('including', r'(?:包含|包括|计入)\s*([^，。；;、\n]{1,40}?)(?:的|后|前|[，。；;]|$)'),
                         ('excluding', r'(?:剔除|不含|扣除)\s*([^，。；;、\n]{1,40}?)(?:的|后|前|[，。；;]|$)')]:
        for match in re.finditer(pattern, text):
            out.add(mode+':'+match.group(1).strip())
    return out


def conflict(expected, observed):
    pairs = [('ifrs', 'non_ifrs'), ('non_ifrs', 'ifrs'), ('gaap', 'non_gaap'),
           ('non_gaap', 'gaap'), ('actual', 'forecast'), ('forecast', 'actual')]
    for item in expected:
        for a, b in [('including:', 'excluding:'), ('excluding:', 'including:')]:
            if item.startswith(a):
                pairs.append((item, b+item[len(a):]))
    return any(a in expected and b not in expected and b in observed and a not in observed
               for a, b in pairs)


def _anchor_indices(rows, spec, contains, metric_contains):
    anchors = []
    for index, row in enumerate(rows):
        lowered = row.lower()
        metric_hit = any(
            metric_contains(lowered, term)
            for group in spec.metric_groups
            for term in group
        )
        key_hit = any(contains(lowered, term) for term in spec.key_terms)
        if metric_hit or key_hit:
            anchors.append(index)
    return anchors


def _expected_bases(spec):
    fallback = ' '.join(term for group in spec.metric_groups for term in group)
    return bases(getattr(spec, 'scope_text', '') or fallback)


def _entity_score(rows, index, spec, contains):
    row = rows[index]
    direct = (
        not BOILERPLATE.search(row)
        and any(contains(row.lower(), term) for term in spec.entity_terms)
    )
    if direct:
        return 1.0
    if index <= 0:
        return 0.0
    previous = rows[index - 1]
    contextual = (
        not BOILERPLATE.search(previous)
        and len(previous) > 8
        and (ANAPHORA.search(row) or row.startswith('|') or REPORT_ROW.search(row))
        and any(contains(previous.lower(), term) for term in spec.entity_terms)
    )
    return 0.75 if contextual else 0.0


def _binding_label(score):
    if score == 1:
        return 'direct'
    if score:
        return 'adjacent_context'
    return 'unresolved'


def binding(text, spec, contains, metric_contains):
    rows = units(text)
    anchors = _anchor_indices(rows, spec, contains, metric_contains)
    if not spec.metric_groups and not spec.key_terms:
        return {
            'local_entity': None,
            'binding': 'unresolved',
            'local_basis_conflict': False,
        }
    expected = _expected_bases(spec)
    scores = [_entity_score(rows, index, spec, contains) for index in anchors]
    mismatches = [conflict(expected, bases(rows[index])) for index in anchors]
    score = max(scores, default=0.0)
    return {
        'local_entity': score,
        'binding': _binding_label(score),
        'local_basis_conflict': bool(mismatches) and all(mismatches),
    }


def quote_basis_conflict(claim, quote):
    expected = bases(claim.text+' '+str((claim.structured or {}).get('metric', '')))
    return conflict(expected, bases(quote))


def quote_year_conflict(claim, quote):
    year_pattern = r'(?<!\d)(?:19|20)\d{2}(?!\d)'
    expected = set(re.findall(year_pattern, str((claim.structured or {}).get('time', ''))))
    found = set(re.findall(year_pattern, quote))
    return bool(expected and found and not expected & found)


def quote_period_conflict(claim, quote):
    from .evidence_rank import _passage_grains
    expected = _passage_grains(str((claim.structured or {}).get('time', '') or getattr(claim, 'time', '')))
    found = _passage_grains(quote)
    return bool(expected and found and not expected & found)
