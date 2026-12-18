"""Move numeric detection into L2b while retaining its frozen coverage policy."""
import copy
import dataclasses
import re
from functools import wraps
from unittest.mock import patch

VERSION = 'rc1-numeric-handoff-1'


def review_numeric(semantic, numeric_review, original, state, full_source):
    calibrated = numeric_review.contradiction_recheck(semantic)

    def review(provider, source, result):
        numeric = [c for c in result.claims if c.label == semantic.CONTRADICT and re.search(r'\d', c.text)]
        ordinary = [c for c in result.claims if c not in numeric]
        normal_result = semantic.SemanticResult(claims=ordinary, prompt_version=result.prompt_version)
        ok = original(provider, source, normal_result)
        result.errors.extend(normal_result.errors)
        # This is the historical numeric-context review, isolated from the
        # nonnumeric v10.2 review and from all later L2b fixes.
        numeric_review.L2B_CONTEXT.state = state
        numeric_review.L2B_CONTEXT.source_full = full_source
        numeric_result = semantic.SemanticResult(claims=numeric, prompt_version=result.prompt_version)
        try:
            ok = calibrated(provider, source, numeric_result) and ok
        except semantic.ProviderUnavailable:
            ok = False
            for c in numeric:
                c.label = semantic.INSUFFICIENT_CONTEXT
                c.contradiction_review = dict(reviewed=False, confirmed=False, policy=VERSION,
                    reason='numeric context review has no archived response; pending')
            numeric_result.errors.append('数字上下文复核缺少存档回答；未确认矛盾，不视为支持')
        result.errors.extend(numeric_result.errors)
        return ok
    return review


def wrap_numeric_run(original, semantic, pool, numeric_review):
    original_split = semantic.split_claims
    original_review = semantic._review_contradictions
    expanded_split = pool.extend(semantic, original_split)

    @wraps(original)
    def run(state, source_text, provider, **kwargs):
        base_claims, _ = original_split(state)
        expanded, _ = expanded_split(state)
        extras = expanded[len(base_claims):]
        reviewer = review_numeric(semantic, numeric_review, original_review, state, source_text)
        # Preserve every legacy first-pass batch. Judge the appended candidate
        # tail separately, so appending does not change the last legacy batch.
        result = original(state, source_text, provider, **kwargs)
        missing_batches = []
        tail = semantic.SemanticResult(claims=extras, prompt_version=result.prompt_version)
        if extras and source_text.strip():
            for start in range(0, len(extras), semantic.BATCH_SIZE):
                batch = extras[start:start+semantic.BATCH_SIZE]
                try:
                    semantic._judge_batch(provider, source_text[:semantic.MAX_SOURCE_CHARS], batch, tail)
                except semantic.ProviderUnavailable:
                    missing_batches.append(start//semantic.BATCH_SIZE)
            reviewer(provider, source_text[:semantic.MAX_SOURCE_CHARS], tail)
            semantic._route_external_claims(tail, kwargs.get('external_citation_slides') or set(),
                                          kwargs.get('external_research_requested', False))
            result.claims.extend(extras)
            result.errors.extend(tail.errors)
            if any(c.label not in semantic.LABELS or
                   (c.initial_label == semantic.CONTRADICT and not c.contradiction_review.get('reviewed'))
                   for c in extras):
                result.measurement_status = 'degraded'
                result.errors.append('新增数字候选尚有未完成核验；不得按已通过处理')
        audit = dict(version=VERSION, candidate_policy=pool.POLICY,
            numeric_context_policy=numeric_review.L2B_RECHECK_VERSION,
            source_policy=result.source_policy, legacy_claim_count=len(base_claims),
            extra_claim_count=len(extras), missing_tail_batches=missing_batches,
            extras=[dict(claim=c.text, locator=c.locator, label=c.label, evidence=c.evidence,
                         review=c.contradiction_review) for c in extras])
        previous = result.to_dict
        def to_dict():
            value = previous()
            value['numeric_handoff'] = copy.deepcopy(audit)
            return value
        result.to_dict = to_dict
        return result
    return run


def report_only(result):
    previous_summary, previous_dict = result.summary, result.to_dict
    def summary():
        out = previous_summary()
        out = dataclasses.replace(out, numeric_available=False,
            expected_parts=set(out.expected_parts or ())-{'l2a'},
            not_applicable_parts={**out.not_applicable_parts, 'l2a': 'numeric_detection_transferred_to_l2b'},
            profile_id=None)
        return dataclasses.replace(out, profile_id=out.resolved_profile_id())
    def to_dict():
        value = previous_dict()
        value['l2a_policy'] = dict(version=VERSION, scored=False, role='diagnostic_only',
            reason='numeric_detection_transferred_to_l2b',
            legacy_value_report_only=previous_summary().part_values().get('l2a'))
        value['l2a']['diagnostic_only'] = True
        value['l2a']['scored'] = False
        return value
    result.summary, result.to_dict = summary, to_dict
    return result


def wrap_host(entry, agent, semantic, fidelity, pool, numeric_review):
    original = fidelity.run_l2b
    numeric_run = wrap_numeric_run(original, semantic, pool, numeric_review)
    @wraps(entry)
    def host(session, state, request, space, *args, **kwargs):
        # A missing optional local task is distinct from an integrity failure.
        # Never downgrade corrupted answers or other replay errors.
        def optional_complete(previous_complete):
            def complete(self, req):
                try:
                    return previous_complete(self, req)
                except agent.ReplayError as exc:
                    if (session.frozen and req.tags.get('layer') == 'l2b' and
                            str(exc) == 'Final replay requested a new task; resume first'):
                        raise semantic.ProviderUnavailable('No archived numeric-handoff answer') from exc
                    raise
            return complete
        with patch.object(fidelity, 'run_l2b', numeric_run), \
             patch.object(agent.HostProvider, 'complete', optional_complete(agent.HostProvider.complete)), \
             patch.object(agent.ApiTaskProvider, 'complete', optional_complete(agent.ApiTaskProvider.complete)):
            result = entry(session, state, request, space, *args, **kwargs)
        return None if result is None else report_only(result)
    return host
