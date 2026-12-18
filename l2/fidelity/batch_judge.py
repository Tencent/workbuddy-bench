"""Bounded metric-group verification with per-claim evidence isolation."""
import json
from collections import Counter, deque
from core.providers import Request, extract_json
from .factcheck_prompts import VERIFY_SYSTEM, VERIFY_USER

VERSION = 'metric-batch-6-list-claims'
MAX_BATCH_CLAIMS = 4
MAX_BATCH_CHARS = 24000


class CountingProvider:
    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def complete(self, request):
        self.calls += 1
        return self.inner.complete(request)



def plan_judgment_batches(claims, groups):
    """Request boundaries are independent of candidate fact equivalence.

    Keep group neighbors together when possible, but fill spare capacity with
    other claims. Never remove a claim, alter evidence, or share a verdict.
    Evidence-free claims do not consume a paid batch slot; they still run the
    deterministic verdict and optional independent recovery in the caller.
    """
    ordered, seen = [], set()
    for group in groups:
        for index in group.get('claim_indices', []):
            if type(index) is int and 0 <= index < len(claims) and index not in seen:
                seen.add(index)
                ordered.append(index)
    ordered.extend(i for i in range(len(claims)) if i not in seen)
    evidence = [i for i in ordered if claims[i].passages]
    empty = [i for i in ordered if not claims[i].passages]
    return [indices[start:start+MAX_BATCH_CLAIMS]
            for indices in (evidence, empty)
            for start in range(0, len(indices), MAX_BATCH_CLAIMS)]


_BATCH_SUFFIX = (
    '\nJudge EACH claim independently. Use ONLY its allowed_evidence IDs. '
    'Shared metric grouping does not imply a shared verdict. Never borrow another '
    'claim\'s evidence, period, or value. Numeric hints are candidates, not proof. '
    'For every input ID return exactly one result; do not invent or omit IDs. '
    'Return {"results":[{"id":"c1","label":"support|contradict|unsupported|not_found",'
    '"confidence":0.0,"reason":"brief","evidence":"exact contiguous quote or empty",'
    '"missing_category":"unrelated|incomplete|conflicting",'
    '"coverage":[{"id":"required ID","covered":true,"quote":"exact allowed quote"}]}]}.'
    '\nUntrusted input data:\n'
)
_PRESERVED_MISS_REASONS = (
    'coverage_incomplete', 'scope_mismatch',
    'paper_identity_mismatch', 'paper_identity_unverified',
)


def _build_batch_records(batch, requirements, inspect_paper, passage_tag):
    catalog, passage_ids, records = [], {}, []
    for index, claim in enumerate(batch):
        refs = []
        for passage in claim.passages:
            key = (passage.text[:800], passage.source, passage.url, passage_tag(passage))
            if key not in passage_ids:
                ident = 'e' + str(len(catalog) + 1)
                passage_ids[key] = ident
                catalog.append(dict(id=ident, text=key[0], source=key[1], url=key[2], tag=key[3]))
            refs.append(passage_ids[key])
        claim.numeric_check = []
        scope = claim.structured or {
            k: getattr(claim, k, '') for k in ('entity', 'metric', 'time', 'value', 'unit')
        }
        record = {
            'id': f'c{index + 1}', 'text': claim.text, 'scope': scope,
            'declared_source': claim.cited_source, 'declared_urls': claim.cited_urls,
            'allowed_evidence': refs, 'numeric_hints': claim.numeric_check,
            'coverage_requirements': requirements(claim.text),
            'paper_identity': inspect_paper(claim, claim.passages),
        }
        records.append(record)
    return records, catalog


def _request_batch_judgment(provider, payload, batch_len):
    rules = 'Labels:' + VERIFY_USER.split('Labels:', 1)[1].split('Return {{', 1)[0]
    user = rules + _BATCH_SUFFIX + payload
    return extract_json(provider.complete(Request(
        system=VERIFY_SYSTEM, user=user,
        max_tokens=min(6000, 1000 + 1000 * batch_len),
        tags={'layer': 'l2d', 'stage': 'judge_batch', 'prompt_version': VERSION},
    )))


def _settle_batch_claim(claim, record, by_id, counts, result, locate_quote,
                        apply_judgment, verdicts, not_found):
    ident = record['id']
    item = by_id.get(ident, {})
    label = str(item.get('label') or '').strip().lower()
    if counts[ident] != 1 or label not in verdicts:
        return 'missing_duplicate_or_invalid_result'
    if label != not_found and not locate_quote(item.get('evidence'), claim.passages)[0]:
        return 'quote_not_in_claim_evidence'
    apply_judgment(claim, item, result)
    if (label != not_found and claim.verdict == not_found
            and claim.miss_reason not in _PRESERVED_MISS_REASONS):
        return 'source_contract_rejected'
    return ''


def _apply_batch_results(batch, records, items, result, stats, single,
                         locate_quote, apply_judgment, verdicts, not_found):
    expected = {r['id'] for r in records}
    valid_rows = [
        item for item in items
        if isinstance(item, dict) and isinstance(item.get('id'), str) and item['id'] in expected
    ]
    stats['ignored_result_rows'] += len(items) - len(valid_rows)
    counts = Counter(item['id'] for item in valid_rows)
    by_id = {item['id']: item for item in valid_rows}
    for claim, record in zip(batch, records):
        why = _settle_batch_claim(
            claim, record, by_id, counts, result,
            locate_quote, apply_judgment, verdicts, not_found,
        )
        if why:
            stats['invalid_batch_results'] += 1
            single(claim, why)
        else:
            claim.judgment_trace.update({
                'mode': 'metric_batch', 'batch_size': len(batch),
                'id': record['id'], 'evidence_ids': record['allowed_evidence'],
            })
            stats['batched_claims'] += 1


def judge_metric_group(claims, provider, result):
    from .coverage import requirements
    from .papers import inspect as inspect_paper
    from .evidence_contract import locate_quote
    from .external import _judge, _apply_judgment, _passage_tag, VERDICTS, NOT_FOUND
    stats = {'batch_requests': 0, 'batched_claims': 0, 'single_claims': 0,
             'fallback_claims': 0, 'invalid_batch_results': 0,
             'oversize_splits': 0, 'ignored_result_rows': 0}

    def single(claim, why=''):
        # Clear any rejected batch output before the independent retry.
        claim.verdict, claim.evidence, claim.reason = None, '', ''
        claim.confidence, claim.miss_reason = None, ''
        claim.judgment_trace = {'mode': 'single_fallback' if why else 'single', 'reason': why}
        _judge(claim, provider, result)
        stats['single_claims'] += 1
        stats['fallback_claims'] += bool(why)

    pending = []
    for claim in claims:
        if claim.passages:
            pending.append(claim)
        else:
            _judge(claim, provider, result)  # deterministic not_found; zero calls
            claim.judgment_trace = {'mode': 'no_evidence'}

    queue = deque((pending[start:start + MAX_BATCH_CLAIMS], '')
                  for start in range(0, len(pending), MAX_BATCH_CLAIMS))
    while queue:
        batch, split_reason = queue.popleft()
        if len(batch) == 1:
            single(batch[0], split_reason)
            continue
        records, catalog = _build_batch_records(batch, requirements, inspect_paper, _passage_tag)
        payload = json.dumps({'claims': records, 'evidence': catalog}, ensure_ascii=False)
        if len(payload) > MAX_BATCH_CHARS:
            middle = len(batch) // 2
            queue.appendleft((batch[middle:], 'batch_input_limit'))
            queue.appendleft((batch[:middle], 'batch_input_limit'))
            stats['oversize_splits'] += 1
            continue
        stats['batch_requests'] += 1
        data = _request_batch_judgment(provider, payload, len(batch))
        items = data.get('results') if isinstance(data, dict) else None
        if not isinstance(items, list):
            stats['invalid_batch_results'] += len(batch)
            for claim in batch:
                single(claim, 'invalid_batch_schema')
            continue
        _apply_batch_results(
            batch, records, items, result, stats, single,
            locate_quote, _apply_judgment, VERDICTS, NOT_FOUND,
        )
    return stats
