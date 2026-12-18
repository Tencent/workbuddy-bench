"""Evaluate structural constraints on a case trajectory."""
from __future__ import annotations

from typing import Any

from core.metric_utils import run_scored_metric

NAME = "l1_constraints"


def _score_l1(ctx, conf: dict[str, Any]):
    from core.pipeline.stages import run_l1
    from core.scoring import score_deck

    l1 = run_l1(ctx.state, ctx.request, ctx.space, ctx.caps)
    score = score_deck(
        l0_passed=True,
        l1_results=l1.final,
        l1_raw_results=l1.raw,
        l1_prejudge_results=l1.deduplicated,
        l1_per_slide=l1.per_slide,
        profile_name=str(conf["profile"]),
    )
    if conf.get("l1_details"):
        from core.report.result import build_result
        from release_config import atomic_json

        details = build_result(deck_path=str(ctx.deck), task_id=None, state=ctx.state,
                               l0={"l0_passed": True}, l1_results=l1.final,
                               l1_per_slide=l1.per_slide, score=score)
        atomic_json(conf["l1_details"], details)
    return score


def metric(trajectory: dict[str, Any], conf: dict[str, Any] | None = None) -> dict[str, Any]:
    return run_scored_metric(
        NAME,
        trajectory,
        conf,
        _score_l1,
        unmeasured_reason="l1_unmeasured",
        source="stages.run_l1",
    )
