"""Conservative speech-act check for frequency/attendance cross-page claims.

This is a detection guard, not a score policy. It consumes validated quotations
and complete native page text. Unknown or mixed obligations retain the finding.
No case identifiers, page numbers, activity names or score thresholds are used.
"""
import re
from functools import wraps

VERSION = 'rc1-cross-claim-roles-1'
RECORD = re.compile(r'打卡|签到|登记|记录|填报')
PARTICIPATION = re.compile(r'参与|参加|资格|计入|计次|有效')
FREQUENCY = re.compile(r'每天|每日|每周|每月|每次|每晚|每[日周月]一次|连续|全勤|频次|频率')
SUFFICIENT = re.compile(r'(?:即|就|便)可(?:以)?(?:计入|计次|参与|参加|获得资格)|(?:参与|参加).{0,8}(?:即可|就算|即算)')
INTERRUPTION = re.compile(r'断天|中断|漏[签打记报]|缺[签打记报]|未连续|不连续|未[签打记报]|漏掉')
NON_DISQUALIFYING = re.compile(r'不影响.{0,12}(?:参与|参加|资格|计入|计次)|仍可.{0,8}(?:参与|参加|计入)|不会取消.{0,8}资格')
MANDATORY = re.compile(r'必须|务必|强制|要求|须|需|不得|不能|不可|才(?:可|能|算)|方可|仅当|否则|不予|取消|不计入|无效|前提|必要条件|必备|门槛')
NEGATED_MANDATORY = re.compile(r'不要求|不需要|无需|不必|不须|不是必须|并非强制|非强制|不取消|不会取消|不影响')
ATTENDANCE_WAIVER = re.compile(r'不要求全勤|无需全勤|不必全勤|无需连续|不要求连续')
ENCOURAGED_ACTION = re.compile(
    r'(?:鼓励|建议|提倡|推荐|自愿|可选|非强制|无需|不必)(?:大家|参与者)?(?:每天|每日|每周|每月|每晚|每次)?(?:坚持|积极|自觉)?(?:打卡|签到|登记|记录|填报)')
OTHER_SCOPE = re.compile(r'(?:其他|其它|另一|另外).{0,6}(?:参与|参加|活动|项目|资格)')


def _compact(text):
    return re.sub(r'\s+', '', text or '')


def _mandatory(line):
    """Explicit record obligation or frequency-based participation obligation.

    Negative modal phrases are removed before testing. An obligation elsewhere
    on either cited page vetoes withdrawal even if an optional slogan coexists.
    """
    value = NEGATED_MANDATORY.sub('', line)
    return bool(MANDATORY.search(value) and
                (RECORD.search(value) or
                 (FREQUENCY.search(value) and PARTICIPATION.search(value))))


def _classify_evidence_item(text):
    if not FREQUENCY.search(text):
        return 'no_frequency'
    if PARTICIPATION.search(text) and SUFFICIENT.search(text):
        return 'participation_threshold'
    if RECORD.search(text) and not PARTICIPATION.search(text) and not _mandatory(text):
        return 'encouragement' if ENCOURAGED_ACTION.search(text) else 'recording_method'
    return None


def _pair_claims(evidence, slides, audit):
    if (len(evidence) != 2 or len(set(slides)) != 2 or
            any(not isinstance(e, dict) for e in evidence)):
        return None
    if {e.get('page') for e in evidence} != set(slides):
        return None
    record_claim = None
    threshold_claim = None
    for item in evidence:
        role = _classify_evidence_item(_compact(item.get('text', '')))
        if role == 'no_frequency':
            return None
        if role is None:
            audit['reason'] = 'same_action_or_explicit_obligation'
            return None
        if role == 'participation_threshold':
            threshold_claim = item
        else:
            record_claim = item
        audit['claims'].append(dict(page=item['page'], text=item['text'], role=role))
    if record_claim is None or threshold_claim is None:
        audit['reason'] = 'roles_not_distinct'
        return None
    return record_claim


def _qualifier_kind(line, is_record_page, record_actions):
    if (not is_record_page or not record_actions.intersection(RECORD.findall(line))
            or OTHER_SCOPE.search(line)):
        return None
    if INTERRUPTION.search(line) and NON_DISQUALIFYING.search(line):
        return 'interruption_does_not_disqualify'
    if ENCOURAGED_ACTION.search(line):
        return 'optional_or_encouraged_recording'
    return None


def _scan_slide_lines(page_number, lines, record_page, record_actions, audit):
    is_record_page = page_number == record_page
    for raw in lines:
        line = _compact(raw)
        if ATTENDANCE_WAIVER.search(line):
            audit['attendance_limitations'].append(dict(page=page_number, text=raw))
        # PPT labels and predicates can be in separate text boxes. A modal
        # on the recording page with unresolved attachment therefore vetoes
        # automatic withdrawal instead of being treated as unrelated text.
        if (_mandatory(line) or
                (is_record_page and MANDATORY.search(NEGATED_MANDATORY.sub('', line)))):
            audit['obligation_veto'].append(dict(page=page_number, text=raw))
        # The qualifier must refer to the cited record action on its own
        # page. A waiver for another action/page is insufficient evidence.
        kind = _qualifier_kind(line, is_record_page, record_actions)
        if kind:
            audit['qualifiers'].append(dict(page=page_number, text=raw, kind=kind))


def review(finding, pages):
    if finding.code != 'cross_claim_conflict' or finding.scope != 'cross':
        return None
    audit = dict(version=VERSION, finding=finding.to_dict(), decision='retain',
                 reason='outside_frequency_role_scope', claims=[], qualifiers=[],
                 attendance_limitations=[], obligation_veto=[])
    if not (FREQUENCY.search(finding.detail) and RECORD.search(finding.detail)):
        return audit
    # More than two claims may contain an additional real conflict. No partial
    # deletion or implicit rewriting of a model finding is allowed here.
    by_page = {p.page: p for p in pages}
    record_claim = _pair_claims(finding.evidence, finding.slides, audit)
    if record_claim is None:
        return audit
    if any(page not in by_page for page in finding.slides):
        audit['reason'] = 'missing_full_page_context'
        return audit
    record_actions = set(RECORD.findall(record_claim['text']))
    for page_number in finding.slides:
        _scan_slide_lines(
            page_number, by_page[page_number].lines,
            record_claim['page'], record_actions, audit,
        )
    if audit['obligation_veto']:
        audit['reason'] = 'explicit_obligation_in_full_context'
    elif audit['qualifiers']:
        audit.update(decision='withdraw', reason='distinct_roles_with_explicit_record_qualification')
    else:
        audit['reason'] = 'insufficient_record_qualification'
    return audit


def install(coherence):
    if getattr(coherence, '_rc1_cross_claim_roles', False):
        return
    original_model = coherence._run_model
    original_dict = coherence.CoherenceResult.to_dict

    @wraps(original_model)
    def model(pages, provider, result):
        roles, findings = original_model(pages, provider, result)
        retained = []
        audits = []
        for finding in findings:
            audit = review(finding, pages)
            if audit:
                audits.append(audit)
            if not audit or audit['decision'] == 'retain':
                retained.append(finding)
        result.claim_policy_audit = audits
        return roles, retained

    @wraps(original_dict)
    def to_dict(self):
        data = original_dict(self)
        data['claim_policy_audit'] = getattr(self, 'claim_policy_audit', [])
        data['claim_policy_version'] = VERSION
        return data

    coherence._run_model = model
    coherence.CoherenceResult.to_dict = to_dict
    coherence._rc1_cross_claim_roles = True
