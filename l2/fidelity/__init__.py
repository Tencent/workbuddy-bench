"""Evaluate numeric accuracy, source fidelity, instructions, external facts and coherence."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.providers import NullProvider, Provider
from core.scoring.score import L2Summary
from core.source_gate import RequestSourceVerdict, classify_request_source
from .allowed import DEFAULT_DERIVATIONS, DeriveLimits
from .coherence import CoherenceResult, run_l2e
from .external import ExternalResult, external_trigger, run_l2d
from .instructions import InstructionResult, run_l2c
from .numbers import Tolerance
from .numeric import NumericResult, run_l2a
from .retrieval import Retriever, build_retriever
from .web_evidence import WebEvidenceRetriever
from .semantic import SHARED_SUBJECT_MIN_SUPPORT, SemanticResult, run_l2b
from .sources import SourceBundle, load_sources

L2_VERSION = "1.6"

REQUEST_PREVIEW_CHARS = 4000

__all__ = ["L2Config", "L2Result", "run_l2", "run_l2c", "run_l2d", "run_l2e",
           "load_sources", "build_retriever", "Tolerance", "SourceBundle",
           "InstructionResult", "ExternalResult", "CoherenceResult",
           "WebEvidenceRetriever",
           "L2_VERSION", "RequestSourceVerdict", "classify_request_source"]


@dataclass
class L2Config:
    """Everything task-tunable. Tolerances and derivations belong in task.yaml,
    never hardcoded at a call site (§7.1 point 3)."""
    tolerance: Tolerance = field(default_factory=Tolerance)
    derivations: tuple[str, ...] = DEFAULT_DERIVATIONS
    limits: DeriveLimits = field(default_factory=DeriveLimits)
    chart_alignment: list[dict] = field(default_factory=list)
    run_semantic: bool = True
    run_instructions: bool = True
    run_external: bool = True
    run_coherence: bool = True
    coherence_use_model: bool = True
    load_bands: dict = field(default_factory=dict)
    rag_corpus: list[str] = field(default_factory=list)
    rag_endpoint: str | None = None
    tavily_key: str | None = None
    searxng_url: str | None = None
    source_policy: str = "coverage"

    @classmethod
    def from_task(cls, task: dict | None) -> L2Config:
        """Read the `l2:` block of a task definition.

        ```yaml
        l2:
          tolerance: {rel: 0.005, abs: 0.01}
          allow_derivations: [sum, diff, ratio, pct_change, mean]
          chart_alignment:
            - slide: 3
              source: "q3.xlsx!Sheet1"
          rag_corpus: [refs/]          # L2d external evidence corpus (preferred for reproducibility)
          # Alternatively, set PPT_EVAL_TAVILY_API_KEY
          searxng_url: http://127.0.0.1:8888   # or PPT_EVAL_SEARXNG_URL
          coherence:
            use_model: true
            load_bands: {cover: [4, 140, 6]}
        ```
        """
        block = ((task or {}).get("l2") or {})
        tol_raw = block.get("tolerance") or {}
        tol = Tolerance(
            rel=float(tol_raw.get("rel", Tolerance.rel)),
            abs=float(tol_raw.get("abs", Tolerance.abs)),
            percent_scale_ambiguity=bool(
                tol_raw.get("percent_scale_ambiguity",
                            Tolerance.percent_scale_ambiguity)),
        )
        derivations = tuple(block.get("allow_derivations") or DEFAULT_DERIVATIONS)
        lim_raw = block.get("limits") or {}
        limits = DeriveLimits(
            max_source_numbers=int(lim_raw.get("max_source_numbers",
                                               DeriveLimits.max_source_numbers)),
            max_pairs=int(lim_raw.get("max_pairs", DeriveLimits.max_pairs)),
            max_column_len=int(lim_raw.get("max_column_len",
                                           DeriveLimits.max_column_len)),
        )
        coherence = block.get("coherence") or {}
        raw_bands = coherence.get("load_bands") or {}
        bands = {}
        for role, band in raw_bands.items():
            try:
                low, high, lines = (int(v) for v in band)
            except (TypeError, ValueError):
                continue
            bands[str(role)] = (low, high, lines)
        corpus = block.get("rag_corpus")
        tavily = block.get("tavily_key")
        searxng = block.get("searxng_url")
        return cls(tolerance=tol, derivations=derivations, limits=limits,
                   chart_alignment=list(block.get("chart_alignment") or []),
                   run_semantic=bool(block.get("run_semantic", True)),
                   run_instructions=bool(block.get("run_instructions", True)),
                   run_external=bool(block.get("run_external", True)),
                   run_coherence=bool(block.get("run_coherence", True)),
                   coherence_use_model=bool(coherence.get("use_model", True)),
                   load_bands=bands,
                   rag_corpus=([corpus] if isinstance(corpus, str)
                               else list(corpus or [])),
                   rag_endpoint=block.get("rag_endpoint") or None,
                   tavily_key=(str(tavily).strip() if tavily else None),
                   searxng_url=(str(searxng).strip() if searxng else None),
                   source_policy=(str(block.get("source_policy") or "coverage")
                                  if str(block.get("source_policy") or "coverage")
                                  in ("coverage", "consistency") else "coverage"))


@dataclass
class L2Result:
    numeric: NumericResult
    semantic: SemanticResult
    bundle: SourceBundle
    config: L2Config
    instructions: InstructionResult = field(default_factory=InstructionResult)
    external: ExternalResult = field(default_factory=ExternalResult)
    coherence: CoherenceResult = field(default_factory=CoherenceResult)
    available: bool = False
    use_for_l2a: bool = True
    use_for_l2b: bool = True
    low_sample: bool = False
    source_verdict: RequestSourceVerdict | None = None
    request_text: str = ""

    @property
    def source_off_topic(self) -> bool:
        """The source is not the material this deck was built from.

        L2a alone cannot tell a fabricated figure from a figure whose source was
        never supplied - both look like "not found". L2b can: if it also found
        nothing to confirm and nothing to contradict, the two texts are about
        different things, and the honest reading of 0/50 matched is "not
        measured" rather than "50 fabrications". Scoring it the other way cost
        one deck 30 points for numbers nobody had checked.
        """
        return (self.semantic.available
                and self.semantic.measurement_status == "complete"
                and self.semantic.no_shared_subject
                and self.numeric.matched / max(self.numeric.checked, 1)
                < SHARED_SUBJECT_MIN_SUPPORT)

    def request_preview(self) -> dict | None:
        """Return a short preview of the task instructions."""
        text = (self.request_text or "").strip()
        if not text:
            return None
        shown = text[:REQUEST_PREVIEW_CHARS]
        return {
            "text": shown,
            "shown_chars": len(shown),
            "total_chars": len(text),
            "truncated": len(text) > len(shown),
            "used_as_source": bool(self.source_verdict
                                   and self.source_verdict.use_as_source),
        }

    def expected_parts(self) -> set[str]:
        """Identify which parts have inputs so a failed measurement is not mistaken for a skip."""
        expected: set[str] = set()
        if self.use_for_l2a and self.numeric.measurable:
            expected.add("l2a")
        if self.config.run_semantic and self.use_for_l2b and self.bundle.available:
            expected.add("l2b")
        if self.config.run_instructions and self.instructions.requirements:
            expected.add("l2c")
        if (self.external.applicable and self.external.trigger
                and self.external.retriever.get("available")):
            expected.add("l2d")
        if self.config.run_coherence and self.coherence.slide_count:
            expected.add("l2e_intra")
            if self.coherence.slide_count > 1:
                expected.add("l2e_cross")
        return expected

    def _coherence_not_applicable(self) -> dict[str, str]:
        if not self.config.run_coherence:
            return {}
        if not self.coherence.slide_count:
            return {"l2e_intra": "deck_has_no_slide",
                    "l2e_cross": "deck_has_no_slide"}
        if self.coherence.slide_count == 1:
            return {"l2e_cross": "deck_has_one_slide"}
        return {}

    def _off_topic_summary(self) -> L2Summary:
        not_applicable = {"l2a": "source_shares_no_subject",
                          "l2b": "source_shares_no_subject"}
        not_applicable.update(self._coherence_not_applicable())
        if self.external.nothing_to_judge:
            not_applicable["l2d"] = self.external.nothing_to_judge
        return L2Summary(
            numeric_available=False,
            compliance=(self.instructions.compliance
                        if self.instructions.available else None),
            unmet_high_count=len(self.instructions.unmet_high),
            external_accuracy=self.external.accuracy,
            external_fact_score=self.external.fact_score,
            external_contradiction_count=len(self.external.contradicted),
            coherence_intra=self.coherence.intra_score,
            coherence_cross=self.coherence.cross_score,
            coherence_ab=self.coherence.ab_score,
            not_applicable_parts=not_applicable,
            expected_parts=self.expected_parts() - {"l2a", "l2b"},
            profile_id=self.profile_id,
        )

    def _regular_not_applicable(self, grounded: int) -> dict[str, str]:
        not_applicable: dict[str, str] = {}
        if self.semantic.nothing_to_judge:
            not_applicable["l2b"] = self.semantic.nothing_to_judge
        if self.instructions.available and self.instructions.applicable is False:
            not_applicable["l2c"] = "request_states_nothing_checkable"
        if self.use_for_l2a and self.numeric.measurable and grounded == 0:
            not_applicable["l2a"] = "source_grounds_no_figure"
        if self.external.nothing_to_judge:
            not_applicable["l2d"] = self.external.nothing_to_judge
        not_applicable.update(self._coherence_not_applicable())
        return not_applicable

    def summary(self) -> L2Summary:
        """Adapt to the scoring layer's contract."""
        if self.source_off_topic:
            return self._off_topic_summary()
        grounded = self.numeric.grounded
        semantic_complete = (self.semantic.available
                             and self.semantic.measurement_status == "complete")
        not_applicable = self._regular_not_applicable(grounded)
        profile = self.profile_id
        return L2Summary(
            not_applicable_parts=not_applicable,
            expected_parts=self.expected_parts(),
            external_accuracy=self.external.accuracy,
            external_fact_score=self.external.fact_score,
            external_contradiction_count=len(self.external.contradicted),
            coherence_intra=self.coherence.intra_score,
            coherence_cross=self.coherence.cross_score,
            coherence_ab=self.coherence.ab_score,
            hallucination_count=len(self.numeric.hallucinated),
            contradiction_count=self.semantic.contradiction_count,
            groundedness=(self.semantic.groundedness if semantic_complete else None),
            source_coverage=(self.semantic.source_coverage
                             if semantic_complete else None),
            source_consistency=(self.semantic.source_consistency
                                if semantic_complete else None),
            l2b_score=(self.semantic.primary_score if semantic_complete else None),
            numeric_checked=self.numeric.checked,
            numeric_passed=self.numeric.matched,
            hallucination_rate=self.numeric.hallucination_rate,
            unmatched_rate=self.numeric.unmatched_rate,
            miswrite_rate=self.numeric.miswrite_rate,
            miswrite_count=len(self.numeric.miswritten),
            numeric_available=(self.use_for_l2a and self.numeric.measurable
                               and grounded > 0),
            compliance=(self.instructions.compliance
                        if self.instructions.available else None),
            unmet_high_count=len(self.instructions.unmet_high),
            details=self.numeric.miswritten[:20] or self.numeric.hallucinated[:20],
            profile_id=profile,
            low_sample=self.low_sample,
            source_text_chars=(len(self.bundle.text)
                               if profile in ("source_numeric", "source_semantic")
                               else None),
            instruction_verified_weight=(
                self.instructions.observed_weight if profile == "spec_only" else None),
        )

    @property
    def profile_id(self) -> str | None:
        """Select the evidence profile used to adjust confidence in the L2 score."""
        if self.use_for_l2a and self.numeric.measurable:
            return "source_numeric"
        if self.use_for_l2b and self.bundle.available:
            return "source_semantic"
        if self.instructions.requirements:
            return "spec_only"
        if self.coherence.available and self.coherence.slide_count:
            return "deck_only"
        return None

    def to_dict(self) -> dict:
        summary = self.summary()
        measurement_status = summary.measurement_status()
        if (self.instructions.available and not self.instructions.applicable
                and measurement_status != "degraded"):
            measurement_status = "complete_not_applicable"
        modules = summary.module_values()
        from core.scoring import l2_scoring_ab
        ab_on = l2_scoring_ab.enabled()
        return {
            "l2_version": L2_VERSION,
            "available": self.available,
            "deduction_audit": summary.deduction_audit(),
            "modules": {
                name: {**item,
                       "weight": l2_scoring_ab.WEIGHTS.get(name) if ab_on else None,
                       "legacy_weight_not_used": summary.module_weights().get(name),
                       "deduction_100": (
                           None if item["value"] is None
                           else round(l2_scoring_ab.module_weight(name) * 100 * (1 - item["value"]), 4)
                       ),
                       "value": (None if item["value"] is None
                                 else round(item["value"], 4))}
                for name, item in modules.items()},
            "part_status": summary.part_status(),
            "missing_parts": summary.missing_parts(),
            "canonical_available": summary.score() is not None,
            "measurement_status": measurement_status,
            "profile_id": summary.resolved_profile_id(),
            "score_label": summary.score_label(),
            "parts_used": summary.parts_used(),
            "parts_not_applicable": dict(summary.not_applicable_parts),
            "score": (None if summary.score() is None
                      else round(summary.score(), 4)),
            "source_routing": {
                "use_for_l2a": self.use_for_l2a,
                "use_for_l2b": self.use_for_l2b,
                "low_sample": self.low_sample,
            },
            "request_source_gate": (self.source_verdict.to_dict()
                                    if self.source_verdict else None),
            "source_off_topic": self.source_off_topic,
            "request": self.request_preview(),
            "sources": self.bundle.to_dict(),
            "config": {
                "tolerance": self.config.tolerance.to_dict(),
                "allow_derivations": list(self.config.derivations),
                "chart_alignment_declared": len(self.config.chart_alignment),
                "source_policy": self.config.source_policy,
                "run_external": self.config.run_external,
                "run_coherence": self.config.run_coherence,
                "coherence_use_model": self.config.coherence_use_model,
                "load_bands_overridden": sorted(self.config.load_bands),
            },
            "l2a": self.numeric.to_dict(),
            "l2b": self.semantic.to_dict(),
            "l2c": self.instructions.to_dict(),
            "l2d": self.external.to_dict(),
            "l2e": self.coherence.to_dict(),
        }


def _source_routing_flags(bundle: SourceBundle,
                          source_verdict: RequestSourceVerdict | None) -> tuple[bool, bool]:
    request_only_bundle = (
        bundle.available and bool(bundle.files)
        and all(item.get("kind") == "request" for item in bundle.files)
    )
    if source_verdict is not None and request_only_bundle:
        return source_verdict.use_for_l2a, source_verdict.use_for_l2b
    return bundle.available, bundle.available


def _run_semantic_stage(state: dict, bundle: SourceBundle, provider: Provider,
                        config: L2Config, use_for_l2b: bool,
                        request: str | None) -> SemanticResult:
    external_reasons, external_citations = external_trigger(request, state)
    external_citation_slides = {
        int(item["slide_index"]) for item in external_citations
        if item.get("slide_index") is not None
    }
    if config.run_semantic and bundle.available and use_for_l2b:
        return run_l2b(
            state, bundle.text, provider,
            source_policy=config.source_policy,
            external_citation_slides=external_citation_slides,
            external_research_requested=("user_requested_external_source" in external_reasons),
        )
    semantic_reason = (
        "无源材料" if not bundle.available
        else "task 中 run_semantic=false" if not config.run_semantic
        else "请求文字未通过源材料门"
    )
    return SemanticResult(unavailable_reason=semantic_reason)


def _run_instructions_stage(state: dict, request: str | None, provider: Provider,
                            vision_provider: Provider | None,
                            extract_provider: Provider | None,
                            attachments: list[str] | str | None,
                            config: L2Config) -> InstructionResult:
    if config.run_instructions and (request or "").strip():
        return run_l2c(
            state, request, vision_provider or provider,
            attachments=attachments, extract_provider=extract_provider,
        )
    reason = (
        "未提供用户请求文本" if (request or "").strip() == ""
        else "task 中 run_instructions=false"
    )
    return InstructionResult(unavailable_reason=reason)


def _run_external_stage(state: dict, provider: Provider, retriever: Retriever | None,
                        request: str | None, cache_dir: str | None,
                        task_id: str | None, config: L2Config) -> ExternalResult:
    if not config.run_external:
        return ExternalResult(unavailable_reason="task 中 run_external=false")
    active_retriever = (
        retriever if retriever is not None
        else build_retriever(
            config.rag_corpus, config.rag_endpoint,
            tavily_key=config.tavily_key, searxng_url=config.searxng_url,
            cache_dir=cache_dir,
        )
    )
    return run_l2d(
        state, provider, retriever=active_retriever, request_text=request,
        cache_dir=cache_dir, task_id=task_id,
    )


def _run_coherence_stage(state: dict, provider: Provider,
                         config: L2Config) -> CoherenceResult:
    if config.run_coherence:
        return run_l2e(
            state, provider, load_bands=config.load_bands,
            use_model=config.coherence_use_model,
        )
    return CoherenceResult(unavailable_reason="task 中 run_coherence=false")


def run_l2(state: dict, sources: list[str] | str | SourceBundle | None, *,
           config: L2Config | None = None,
           provider: Provider | None = None,
           vision_provider: Provider | None = None,
           extract_provider: Provider | None = None,
           request: str | None = None,
           attachments: list[str] | str | None = None,
           retriever: Retriever | None = None,
           source_verdict: RequestSourceVerdict | None = None,
           cache_dir: str | None = None,
           task_id: str | None = None) -> L2Result:
    """`sources` is material the deck must not misstate; `request` is what the
    user asked for. They are usually different documents and are never merged:
    treating a brief as reference material makes every figure in the deck a
    hallucination, and treating reference material as a brief invents
    requirements nobody stated.

    `retriever` is a third, separate thing again: evidence about the world, used
    only by L2d and only when the run is entitled to look for it.
    """
    config = config or L2Config()
    bundle = sources if isinstance(sources, SourceBundle) else load_sources(sources)
    numeric = run_l2a(state, bundle, tol=config.tolerance,
                      derivations=config.derivations, limits=config.limits,
                      chart_alignment=config.chart_alignment)
    provider = provider or NullProvider()
    use_for_l2a, use_for_l2b = _source_routing_flags(bundle, source_verdict)
    semantic = _run_semantic_stage(
        state, bundle, provider, config, use_for_l2b, request
    )
    instructions = _run_instructions_stage(
        state, request, provider, vision_provider, extract_provider, attachments, config
    )
    external = _run_external_stage(
        state, provider, retriever, request, cache_dir, task_id, config
    )
    coherence = _run_coherence_stage(state, provider, config)

    return L2Result(
        numeric=numeric, semantic=semantic, bundle=bundle,
        config=config, instructions=instructions,
        external=external, coherence=coherence,
        available=(bundle.available or instructions.available
                   or external.available or coherence.available),
        use_for_l2a=use_for_l2a,
        use_for_l2b=use_for_l2b,
        low_sample=bool(source_verdict and source_verdict.low_sample),
        source_verdict=source_verdict,
        request_text=request or "",
    )
