"""The orchestrator: run every available layer over one deck.

With argument reconciliation in `EvalRequest`, cache layout in `Workspace` and
each layer behind a named stage, what is left here is the pipeline itself - and
the order is now the whole content of the function, which is what a reader comes
to this file to find.
"""

from __future__ import annotations

from . import stages
from .request import EvalRequest
from .stages import Capabilities
from .workspace import Workspace


def evaluate(deck_path: str, **kwargs) -> dict:
    """Run every available layer over one deck and return `result.json`.

    L2 requires source material and L3 requires a render plus a model. Each is
    skipped when its inputs are absent, and the omission is recorded rather than
    scored: the profile selector then picks a profile that does not claim the
    missing layer, so a total is never quietly computed as though a layer had
    passed.

    Accepts the same keyword arguments as `EvalRequest.build`.
    """
    from ..report import build_result
    from ..report.result import _utc_now
    from ..scoring import score_deck

    started = _utc_now()
    request = EvalRequest.build(deck_path, **kwargs)

    l0 = stages.gate(request)
    if not l0.passed:
        # Nothing downstream is meaningful once the file will not open.
        return build_result(
            deck_path=deck_path, task_id=request.task_id, state=None,
            l0=l0.to_dict(),
            score=score_deck(l0_passed=False, profile_name=request.profile),
            started_at=started, harness_error=stages.harness_error_of(l0))

    space = Workspace(deck_path, request.cache_dir, request.shared_cache_dir)
    caps = Capabilities()

    state = stages.extract_and_render(request, caps)

    l1 = stages.run_l1(state, request, space, caps)
    l2 = stages.run_l2(state, request, space)

    score = score_deck(
        l0_passed=True,
        l1_results=l1.final,
        l1_raw_results=l1.raw,
        l1_prejudge_results=l1.deduplicated,
        l1_per_slide=l1.per_slide,
        l2=l2.summary() if l2 else None,
        l3=None,
        profile_name=request.profile)

    return build_result(
        deck_path=deck_path, task_id=request.task_id, state=state,
        l0=l0.to_dict(), l1_results=l1.final, l1_raw_results=l1.raw,
        l1_dedup=l1.dedup_report, l1_judge=l1.judge,
        l1_per_slide=l1.per_slide, l1_signals=l1.signals, score=score,
        started_at=started,
        l2=l2.to_dict() if l2 else None)
