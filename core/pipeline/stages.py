"""One function per pipeline stage.

Each stage takes the settled `EvalRequest`, whatever earlier stages produced, and
returns its own result. Splitting them out of `evaluate()` makes two things
visible that the single long function hid: what each layer actually depends on,
and which layers are skipped rather than failed.

Heavy imports stay inside the functions. `doctor` and `checkers` import this
module's package but run no stage, and they must keep working on a machine
without a renderer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..l0_exec.gate import HARNESS_ERROR, classify_render_failure, run_l0
from . import workspace as buckets
from .request import EvalRequest
from .workspace import Workspace


@dataclass
class Capabilities:
    """What this run can measure. Layers consult it instead of guessing."""

    available: set[str] = field(default_factory=lambda: {"state"})

    def add(self, name: str) -> None:
        self.available.add(name)

    def __contains__(self, name: str) -> bool:
        return name in self.available


@dataclass
class L1Outcome:
    """L1 across its stages, each kept so the report can price them."""

    raw: list = field(default_factory=list)
    deduplicated: list = field(default_factory=list)
    final: list = field(default_factory=list)
    dedup_report: dict = field(default_factory=dict)
    judge: object | None = None
    per_slide: dict | None = None
    signals: list = field(default_factory=list)


def gate(request: EvalRequest):
    """L0: can the file be opened, parsed, and does it hold slides."""
    return run_l0(request.deck_path, adapter_status=request.adapter_status)


def harness_error_of(l0) -> dict | None:
    """A failure that is ours to fix, not the agent's, so it can be excluded."""
    if l0.error_class != HARNESS_ERROR:
        return None
    return {"error_class": HARNESS_ERROR, "reason": l0.reason}


def extract(request: EvalRequest) -> dict:
    """Read the deck into the state dict every later layer reads."""
    from ..extract import extract_state

    return extract_state(request.deck_path)


def apply_render_caps(state: dict, caps: Capabilities) -> dict:
    """Read capabilities off an already-attached render, and tag harness errors."""
    meta = state.get("render") or {}
    status = meta.get("status")
    if status == "ok":
        caps.add("render")
    elif status == "error":
        meta["harness_error"] = True
    elif classify_render_failure(meta) == HARNESS_ERROR:
        meta["harness_error"] = True
    return meta


def extract_and_render(request: EvalRequest, caps: Capabilities) -> dict:
    """State with the render attached, replayed from cache when it exists."""
    from ..extract.cache import load_or_extract

    state, _meta = load_or_extract(request.deck_path,
                                   cache_root=request.cache_dir,
                                   render=request.do_render)
    apply_render_caps(state, caps)
    return state


def run_l1(state: dict, request: EvalRequest, space: Workspace,
           caps: Capabilities) -> L1Outcome:
    """L1 deterministic hard constraints and deduplication."""
    _ = space
    from l1.constraints import (
        default_constraints,
        deduplicate_l1_deductions,
        per_slide_report,
        signal_constraints,
    )
    from core.checks import Constraint, merge_constraints, run_constraints
    from l1.constraints.dedup import supersede_overlapping_offenders
    from core.whitespace.image_slots import TASK_KEY
    state = {**state, TASK_KEY: request.l3_context.get('task_requirements') or ''}

    declared = [
        Constraint.from_dict(d)
        for d in (request.task.get("constraints") or [])
        if d.get("checker") != "whitespace_service"
    ]
    defaults = [
        c for c in default_constraints()
        if c.checker != "whitespace_service"
    ]
    l1_constraints = merge_constraints(defaults, declared)

    raw = supersede_overlapping_offenders(run_constraints(
        l1_constraints, state, available=caps.available))
    signals = run_constraints(
        signal_constraints(), state, available=caps.available)

    deduplicated, dedup_report = deduplicate_l1_deductions(raw)
    return L1Outcome(
        raw=raw,
        deduplicated=deduplicated,
        final=list(deduplicated),
        dedup_report=dedup_report,
        per_slide=per_slide_report(
            state, l1_constraints, available=caps.available
        ),
        signals=signals,
    )


def run_l2(state: dict, request: EvalRequest, space: Workspace):
    """L2 faithfulness. Absent inputs mean *not measured*, never *passed*."""
    if not request.wants_l2:
        return None
    from l2.fidelity import (L2Config, SourceBundle, build_retriever,
                               run_l2 as _run_l2)
    from ..source_gate import classify_request_source

    vision_model = request.l2c_vision_model
    provider = space.provider(request.l2b_model or vision_model,
                              buckets.TEXT_LLM)
    sources = request.sources
    source_verdict = None
    if request.request_text and not sources:
        source_verdict = classify_request_source(request.request_text, provider)
        if source_verdict.use_as_source:
            sources = SourceBundle(
                prose=request.request_text,
                files=[{"kind": "request", "chars": len(request.request_text)}],
            )
    config = L2Config.from_task(request.task)
    return _run_l2(
        state, sources, config=config,
        request=request.request_text, attachments=request.attachments,
        provider=provider,
        vision_provider=space.provider(vision_model, buckets.VISION_LLM),
        extract_provider=space.shared_provider(
            vision_model, buckets.L2C_REQUIREMENTS, buckets.VISION_LLM),
        retriever=build_retriever(request.rag_corpus or config.rag_corpus,
                                  request.rag_endpoint or config.rag_endpoint,
                                  tavily_key=request.tavily_key or config.tavily_key,
                                  searxng_url=(request.searxng_url
                                               or config.searxng_url),
                                  cache_dir=space.path("l2d_fetch")),
        source_verdict=source_verdict,
        cache_dir=space.path("l2d_fetch"),
        task_id=request.task_id)
