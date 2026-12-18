"""Conservative RC1 cross-repetition audit hook. Retains all findings in live runs."""
from functools import wraps

VERSION = 'rc1-repetition-conservative-1'


def apply(result, state, coherence, registry=None):
    _ = (state, coherence, registry)
    pending = dict(decision='pending', check='no_validated_evidence_for_input')
    result.repetition_policy_audit = [
        dict(version=VERSION, finding=finding.to_dict(), review=dict(pending), applied=False)
        for finding in result.findings
        if finding.code == 'cross_repetition'
    ]
    return result


def install_host(agent, coherence, registry=None):
    if getattr(agent, '_rc1_repetition_conservative', False):
        return
    assert coherence.SEVERITY['cross_repetition'] == .5
    assert (coherence.CROSS_BUDGET_FLOOR, coherence.CROSS_BUDGET_RATIO) == (2., .25)
    original = agent.run_host_l2
    serial = coherence.CoherenceResult.to_dict

    @wraps(original)
    def run(session, state, request, space, *args, **kwargs):
        result = original(session, state, request, space, *args, **kwargs)
        apply(result.coherence, state, coherence, registry)
        return result

    @wraps(serial)
    def to_dict(self):
        out = serial(self)
        out['repetition_policy_version'] = VERSION
        out['repetition_policy_audit'] = getattr(self, 'repetition_policy_audit', [])
        return out

    agent.run_host_l2 = run
    coherence.CoherenceResult.to_dict = to_dict
    agent._rc1_repetition_conservative = True
