"""Evaluate content fidelity on a case trajectory."""
from __future__ import annotations

from typing import Any

from core.metric_utils import run_scored_metric

NAME = "l2_fidelity"


def _score_l2(ctx, conf: dict[str, Any]):
    from core.pipeline.stages import run_l2
    from core.scoring import score_deck

    l2 = run_l2(ctx.state, ctx.request, ctx.space)
    summary = l2.summary() if l2 else None
    return score_deck(l0_passed=True, l2=summary, profile_name=str(conf["profile"]))


def metric(trajectory: dict[str, Any], conf: dict[str, Any] | None = None) -> dict[str, Any]:
    return run_scored_metric(
        NAME,
        trajectory,
        conf,
        _score_l2,
        unmeasured_reason="l2_unmeasured",
        source="stages.run_l2",
    )
