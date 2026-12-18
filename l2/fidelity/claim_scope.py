"""Local consistency gate. Never promotes a claim to support."""
from copy import deepcopy
import re
VERSION = 'claim-scope-consistency-1'
EXCLUSIVE = re.compile(r'只有|仅有|仅限|全部|所有|分别为|仅包括|\b(?:only|exclusively|all|exactly)\b', re.I)
OMISSION = re.compile(r'omitting|omission|lists only|而非仅|遗漏|漏列', re.I)
ADDITION = re.compile(r'列出|lists?|industries|行业|领域|categories', re.I)


def review(unit, claims=()):
    row = deepcopy(unit)
    if row.get('scope_review'):
        return row
    if row.get('verdict') not in {'contradict', 'unsupported'}:
        return row
    reasons = []
    if row.get('responsibility') == 0:
        reasons.append('nonfactual_responsibility_conflicts_with_error')
    texts = ' '.join(c.get('text', '') for c in claims)
    rationale = ' '.join(c.get('reason', '') for c in claims)+' '+row.get('severity_reason', '')
    # A rationale explicitly resting on omission cannot establish exclusivity
    # absent an original exhaustive assertion. Ambiguity is held, not cleared.
    if (row.get('verdict') == 'contradict' and texts and not EXCLUSIVE.search(texts)
            and OMISSION.search(rationale) and ADDITION.search(rationale)):
        reasons.append('omission_rationale_without_explicit_exclusivity')
    if reasons:
        row['scope_review'] = {'version': VERSION, 'status': 'pending_review', 'reasons': reasons,
                             'original': deepcopy(unit), 'decision': 'hold_penalty_not_verified_support'}
        row['penalty_exempt'] = True
        row['reason_code'] = 'claim_scope_pending_review'
    return row

PROMPT = '''\nPreserve assertion scope: distinguish advice, factual premises, examples, partial lists,
exhaustive lists and exclusive claims. Split a recommendation from its factual rationale.
A disclaimer does not exempt factual premises. Never insert "only" or completeness absent
literal wording or explicit context. Additional members in a source do not refute a partial
list. Contradict requires two propositions that cannot both be true under matching entity,
time, geography, metric and basis. If exclusivity or comparability is unresolved use not_found.
In reason state original assertion scope and the specific incompatible propositions.
'''
