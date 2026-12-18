"""Composite scoring: components -> gates -> total.

Three numbers are reported side by side and they are not interchangeable:

  deterministic_100  reproducible; the one to use for regression gating and for
                     comparing runs across time
  quality_100        VLM perception only; comparable within a batch scored by the
                     same model and prompt, and not across models
  total_100          weighted blend for ranking convenience

Fatal gates cap the total instead of zeroing it. Zeroing destroys the ordering among
failing decks, which is the information you need to tell "one text box overflows"
from "nothing renders at all"; capping keeps the veto meaning while preserving it.

Only a `fatal` defect - an unfilled template, a deck of flattened images, or a
graded check that escalated on a deck-wide violation - rescales into the D band.
Legacy `blocker` labels are repair priorities whose graded scores flow through
CSR; they no longer veto or cap a deck.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from core.checks import CheckResult, compute_csr
from .profiles import (DETERMINISTIC_COMPONENTS, Profile, apply_deficit_gain,
                       grade_for, select_profile)

STRUCTURAL_ALPHA = 0.5
STRUCTURAL_TAIL_FRACTION = 0.2
#: Legacy page scoring only (per-slide rows without `page_score`, i.e. archived
#: runs): page = 1 - weighted 1.5-power mean of checker deficits, then a 1.5x
#: deficit gain on the deck. The deduction scheme calibrates its own magnitudes
#: against human labels and takes no extra gain.
STRUCTURAL_L1_DEFICIT_GAIN = 1.5
STRUCTURAL_PAGE_DEFICIT_POWER = 1.5
DEDUCTION_L1_DEFICIT_GAIN = 1.0


L2_MODULE_PARTS: dict[str, tuple[str, ...]] = {
    "intent": ("l2c",),
    "factual": ("l2a", "l2b", "l2d"),
    "organization": ("l2e_intra", "l2e_cross"),
}

L2_MODULE_LABELS = {
    "intent": "用户意图一致性",
    "factual": "事实正确性",
    "organization": "文字组织合理性",
}

L2_MODULE_WEIGHTS: dict[str, float] = {
    "intent": 0.35, "factual": 0.35, "organization": 0.30,
}


def _clamp_unit(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    if not math.isfinite(value):
        return None
    return max(0.0, min(1.0, value))


def _deduction_score_status(value: float | None, provisional: bool) -> str:
    if provisional:
        return "provisional"
    return "complete" if value is not None else "unmeasured"


def l2_deduction_audit(
    modules: dict, measurement_status: str, vacuous: bool = False,
) -> dict:
    rows = []
    for name, item in modules.items():
        value = _clamp_unit(item["value"])
        rows.append({
            "module": name,
            "label": item["label"],
            "score_0_1": value,
            "deduction_100": None if value is None else 100 * (1 - value),
        })
    penalty = sum(row["deduction_100"] or 0 for row in rows)
    observed = any(r["score_0_1"] is not None for r in rows)
    if observed:
        value: float | None = max(0, 100 - penalty)
    elif vacuous and measurement_status == "complete_not_applicable":
        value = 100
    else:
        value = None
    provisional = value is not None and measurement_status == "degraded"
    return {
        "version": "l2-internal-deduction-2.0",
        "base_100": 100,
        "formula": (
            "L2=max(0,100-intent_deduction"
            "-factual_deduction-organization_deduction)"
        ),
        "modules": rows,
        "deduction_100": penalty,
        "score_100": value,
        "score_status": _deduction_score_status(value, provisional),
        "score_scope": (
            "observed_evidence" if provisional else "applicable_parts"
        ),
        "canonical_score_100": None if provisional else value,
    }


_EVIDENCE_PROFILES: dict[str, tuple[str, ...]] = {
    "source_numeric": ("l2a", "l2b"),
    "source_semantic": ("l2b",),
    "spec_only": ("l2c",),
    "deck_only": ("l2e_intra", "l2e_cross"),
}

#: unchanged - a declared-but-unwritten sublayer must not silently take a
#: seat from the ones that do run.
_STUB_PARTS: tuple[str, ...] = ("l2b_crossmodal",)


@dataclass
class L2Summary:
    """Faithfulness outcome. `groundedness` and numeric fidelity are separate on
    purpose: a deck can cite nothing wrong yet still omit most of the source."""
    hallucination_count: int = 0
    contradiction_count: int = 0
    groundedness: float | None = None
    source_coverage: float | None = None
    source_consistency: float | None = None
    l2b_score: float | None = None
    numeric_checked: int = 0
    numeric_passed: int = 0
    hallucination_rate: float = 0.0
    # Unsourced rate among checked figures. Reported for diagnostics and the
    # off-topic-source guard; L2a scoring no longer uses it — inventing a number
    # the source never stated is not this layer's job.
    unmatched_rate: float | None = None
    # Among figures that look like they came from the source, the share written
    # wrong (digit corruption, near-value drift, alignment mismatches).
    miswrite_rate: float | None = None
    miswrite_count: int = 0
    # True when L2a has at least one grounded claim (matched or miswritten) to
    # score. A deck whose every figure is unsourced drops out of the profile
    # rather than scoring 1.0 for inventing nothing wrong.
    numeric_available: bool = False
    # L2c: weighted share of the request's stated requirements that the deck
    # meets. None when the request stated nothing checkable.
    compliance: float | None = None
    unmet_high_count: int = 0
    details: list[dict] = field(default_factory=list)
    profile_id: str | None = None
    low_sample: bool = False
    # Length of the normalized text actually supplied to L2a/L2b.  This is an
    # evidence-volume signal for the outer score, not part of the fidelity
    # verdict itself.  None means an older caller did not report the length.
    source_text_chars: int | None = None
    # Sum of importance weights for L2c requirements that actually received a
    # verdict.  A normal requirement contributes 1, an explicitly hard one 2.
    instruction_verified_weight: float | None = None
    # L2d: share of externally checkable claims that retrieved evidence upheld.
    # None when nothing triggered external verification, or when no retriever
    # was configured — an unchecked claim is not a wrong one.
    external_accuracy: float | None = None
    external_fact_score: dict = field(default_factory=dict)
    external_contradiction_count: int = 0
    # Neither needs any external input, so they are the only parts that are
    # available on a bare deck.
    coherence_intra: float | None = None
    coherence_cross: float | None = None
    coherence_ab: float | None = None
    # Sublayers that ran and determinately had nothing to judge, mapped to why.
    # "Nothing to be faithful to" is a result; "we could not measure" is not, and
    # only the first may drop out of a profile. Without the distinction one deck
    # whose brief was three loose numbers lost its whole L2 verdict, including
    # the 504 figures L2a had checked against that brief.
    not_applicable_parts: dict[str, str] = field(default_factory=dict)
    #: Parts whose inputs existed, so a missing value is an outage rather than an
    #: absent input. Empty means an older caller did not report it, and the
    #: pre-1.4 profile table is used instead — guessing "everything was expected"
    #: would turn every legacy summary into a degraded one.
    expected_parts: set[str] = field(default_factory=set)
    # Valid observations from a sublayer whose remaining work is unfinished.
    # These support a provisional score, never a canonical component.
    partial_values: dict[str, float] = field(default_factory=dict)
    evidence_coverage: dict[str, dict] = field(default_factory=dict)

    def part_values(self) -> dict[str, float | None]:
        semantic = self.l2b_score
        if semantic is None:
            semantic = self.source_coverage
        if semantic is None:
            semantic = self.groundedness  # v1.2 caller compatibility

        external = self.external_accuracy
        if self.external_fact_score:
            audit = self.external_fact_score
            is_eligible = (
                audit.get("status") == "complete"
                and audit.get("rating_eligible")
                and audit.get("score_100") is not None
            )
            external = audit["score_100"] / 100 if is_eligible else None
        return {
            "l2a": (None if not self.numeric_available else _clamp_unit(
                1.0 - (0.0 if self.miswrite_rate is None else self.miswrite_rate))),
            "l2b": _clamp_unit(semantic),
            "l2c": _clamp_unit(self.compliance),
            "l2d": _clamp_unit(external),
            "l2e_intra": _clamp_unit(self.coherence_intra),
            "l2e_cross": _clamp_unit(self.coherence_cross),
        }

    def part_status(self) -> dict[str, str]:
        """Distinguish missing inputs from failed measurements."""
        values = self.part_values()
        observed = self.observed_part_values()
        status = {name: ("scored" if value is not None else
                         "partial" if observed.get(name) is not None else
                         ("not_applicable" if name in self.not_applicable_parts
                          else "not_measured"))
                  for name, value in values.items()}
        status.update({name: "stub" for name in _STUB_PARTS})
        return status

    def observed_part_values(self) -> dict[str, float | None]:
        values = self.part_values()
        for name, value in self.partial_values.items():
            if name in values and values[name] is None and name not in self.not_applicable_parts:
                clamped = _clamp_unit(value)
                if clamped is not None:
                    values[name] = clamped
        return values

    def module_values(self) -> dict[str, dict]:
        """Average the available parts of each module, excluding missing observations."""
        values = self.observed_part_values()
        out: dict[str, dict] = {}
        for module, parts in L2_MODULE_PARTS.items():
            usable = [name for name in parts if values.get(name) is not None]
            out[module] = {
                "label": L2_MODULE_LABELS[module],
                "parts": list(parts),
                "parts_used": usable,
                "value": (sum(values[name] for name in usable) / len(usable)
                          if usable else None),
                "not_applicable": {name: self.not_applicable_parts[name]
                                   for name in parts
                                   if name in self.not_applicable_parts},
            }
        from . import l2_scoring_ab
        if (l2_scoring_ab.enabled() and self.coherence_ab is not None
                and "organization" in out and out["organization"].get("parts_used")):
            out["organization"] = {**out["organization"], "value": self.coherence_ab}
        return out

    def module_weights(self) -> dict[str, float]:
        from .. import framework

        configured = framework.module_weights("l2")
        weights = dict(L2_MODULE_WEIGHTS)
        for module in weights:
            if module in configured:
                weights[module] = configured[module]
        return weights

    def resolved_profile_id(self) -> str | None:
        if self.profile_id in _EVIDENCE_PROFILES:
            return self.profile_id
        parts = self.observed_part_values()
        for name in ("source_numeric", "source_semantic", "spec_only",
                     "deck_only"):
            if any(parts.get(part) is not None
                   for part in _EVIDENCE_PROFILES[name]):
                return name
        return None

    def _expected(self) -> set[str]:
        observed = self.observed_part_values()
        partial = {
            part for part in self.partial_values
            if observed.get(part) is not None
        }
        if self.external_fact_score:
            base = self.expected_parts or _EVIDENCE_PROFILES.get(
                self.resolved_profile_id() or "", ()
            )
            return set(base) | {"l2d"} | partial
        if self.expected_parts:
            return set(self.expected_parts) | partial
        profile_id = self.resolved_profile_id()
        if profile_id is None:
            return partial
        return set(_EVIDENCE_PROFILES[profile_id]) | partial

    def required_parts(self) -> dict[str, float]:
        """Expected parts, less any that determinately had nothing to judge.

        Dropping is renormalisation, which this layer otherwise refuses to do -
        but only a part that reported a determinate "not applicable" is dropped,
        never one that failed. `parts_used` records what actually carried the
        score.
        """
        return {name: 1.0 for name in sorted(self._expected())
                if name not in self.not_applicable_parts}

    def vacuous(self) -> bool:
        """Every sublayer that could have applied ran and had nothing to judge.

        The deck was checked against the brief and the brief asked for nothing
        checkable, so there is no requirement it failed and no figure it could
        have misstated. That is a pass on an empty set, which is worth saying out
        loud rather than leaving blank - and it is not the same as a layer that
        never ran, which reports nothing at all.
        """
        values = self.part_values()
        measured = any(value is not None for value in values.values())
        return bool(not measured and self.not_applicable_parts)

    def missing_parts(self) -> list[str]:
        """Expected, not declared not-applicable, and yet carrying no value.

        This is the outage set. It is the only thing that makes L2 degraded, and
        keeping it separate from "input absent" is the whole reason a deck with
        no source material still gets an L2 score off its organisation.
        """
        values = self.part_values()
        return sorted(name for name in self.required_parts()
                      if values.get(name) is None)

    def measurement_status(self) -> str:
        if self.missing_parts():
            return "degraded"
        modules = self.module_values()
        if any(item["value"] is not None for item in modules.values()):
            return "complete"
        return "complete_not_applicable" if self.vacuous() else "unmeasured"

    def coverage(self) -> dict:
        canonical = self.part_values()
        observed = self.observed_part_values()
        expected = set(self.required_parts()) | {p for p, v in observed.items() if v is not None}
        complete = sorted(p for p in expected if canonical.get(p) is not None)
        partial = sorted(p for p in expected if canonical.get(p) is None and observed.get(p) is not None)
        missing = sorted(expected - set(complete) - set(partial))
        return {'basis': 'sublayers_not_claim_accuracy', 'expected_parts': sorted(expected),
                'complete_parts': complete, 'partial_parts': partial, 'unmeasured_parts': missing,
                'complete_count': len(complete), 'expected_count': len(expected),
                'complete_fraction': len(complete) / len(expected) if expected else None,
                'within_parts': dict(self.evidence_coverage)}

    def score_bounds(self) -> dict | None:
        """Full-score limits with missing canonical sublayers free in [0, 1].

        This is a missing-data interval, not a statistical confidence interval.
        Partial sublayer results remain unknown in these conservative bounds.
        """
        values = self.part_values()
        expected = set(self.required_parts()) | {p for p, v in values.items() if v is not None}
        if not expected or not self.parts_used():
            return None
        lower_penalty = upper_penalty = 0.0
        for parts in L2_MODULE_PARTS.values():
            members = [p for p in parts if p in expected]
            if not members:
                continue
            known = sum(values[p] for p in members if values[p] is not None)
            unknown = sum(values[p] is None for p in members)
            lower_penalty += 100 * (1 - (known + unknown) / len(members))
            upper_penalty += 100 * (1 - known / len(members))
        return {'lower_100': max(0.0, 100 - upper_penalty),
                'upper_100': max(0.0, 100 - lower_penalty),
                'basis': 'unmeasured_parts_range_0_to_1', 'statistical_confidence_interval': False}

    def score_label(self) -> str | None:
        profile_id = self.resolved_profile_id()
        if profile_id is None:
            return "L2/not_applicable" if self.vacuous() else None
        return f"L2/{profile_id}"

    def deduction_audit(self) -> dict:
        from . import l2_scoring_ab
        if l2_scoring_ab.enabled():
            modules = self.module_values()
            degraded = self.measurement_status() == "degraded"
            audit = l2_scoring_ab.audit(
                {name: item["value"] for name, item in modules.items()},
                True,
                labels={name: item["label"] for name, item in modules.items()},
                degraded=degraded,
                vacuous=(not degraded and self.vacuous()),
            )
            audit.update(
                coverage=self.coverage(),
                score_bounds_100=self.score_bounds(),
                score_status=(
                    "complete" if (not degraded and audit["score_100"] is not None)
                    else ("provisional" if degraded else "unmeasured")
                ),
                score_scope="applicable_parts",
                canonical_score_100=None if degraded else audit["score_100"],
            )
            return audit
        audit = l2_deduction_audit(self.module_values(), self.measurement_status(), self.vacuous())
        audit.update(coverage=self.coverage(), score_bounds_100=self.score_bounds())
        return audit

    def score(self) -> float | None:
        """Deduct each module's deficit from L2's own 100-point budget.

        Total-score L1/L2/L3 weighting remains unchanged. Missing expected
        measurements leave a provisional observed-evidence score. Non-applicable
        parts are not penalized. canonical_score() remains strict for composites.
        """
        value = self.deduction_audit()['score_100']
        return None if value is None else value / 100

    def canonical_score(self) -> float | None:
        if self.measurement_status() not in ('complete', 'complete_not_applicable'):
            return None
        return self.score()

    def parts_used(self) -> list[str]:
        values = self.observed_part_values()
        return [name for name in values if values[name] is not None]

    def modules_used(self) -> list[str]:
        return [name for name, item in self.module_values().items()
                if item["value"] is not None]


@dataclass
class L3Summary:
    """VLM perception. `dimensions` maps name -> 1..5."""
    dimensions: dict[str, float] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    # Role-profiled rubrics aggregate pages before dimensions. That result cannot
    # be reconstructed from deck-level dimension means, so carry it explicitly.
    overall_score_5: float | None = None
    model: str | None = None
    prompt_version: str | None = None
    validated: bool = False
    runs: int = 1
    spread: float | None = None
    broken_slides: list[int] = field(default_factory=list)
    slide_count: int = 0
    # Split-score inputs. `slide_quality_5` is the per-page aggregated score
    # (role-weighted, with the bottom-quartile tail) on the same 1..5 scale as
    # `overall_score_5`; it is what the per-page split score is built from.
    # `deck_dimensions_5` / `deck_dimension_weights` carry only the cross-page
    # dimensions (narrative / system_consistency / visual_voice /
    # audience_goal_fit) and the overall-profile weights they entered L3 with,
    # already renormalised to sum to 1 over the deck dimensions alone. The
    # whole-deck split score is built from these. Legacy rubrics populate none
    # of the three, so the split scores degrade to L1-only / L2-only honestly.
    slide_quality_5: float | None = None
    deck_dimensions_5: dict[str, float] = field(default_factory=dict)
    deck_dimension_weights: dict[str, float] = field(default_factory=dict)
    #: Severity-weighted percentage deduction (see l3/quality/deduction_100.py).
    #: Carried so a profile can ask for it as the L3 basis; `None` for legacy
    #: rubrics and for any run that predates the field.
    deduction_100: float | None = None
    evidence_blend: dict | None = None

    def score(self, basis: str = "weighted_5") -> float | None:
        """L3 as a 0..1 component, under the requested basis.

        "deduction_100" is the percentage deduction already on a 0..100 scale;
        it is only used when actually present, so a deck without it degrades to
        the historical basis instead of silently scoring None.
        """
        if self.evidence_blend is not None:
            value = self.evidence_blend.get("score_100")
            return None if value is None else max(0.0, min(1.0, value / 100.0))
        if basis == "deduction_100" and self.deduction_100 is not None:
            return max(0.0, min(1.0, self.deduction_100 / 100.0))
        if self.overall_score_5 is not None:
            return max(0.0, min(1.0, (self.overall_score_5 - 1.0) / 4.0))
        if not self.dimensions:
            return None
        usable = {name: value for name, value in self.dimensions.items()
                  if self.weights.get(name, 1.0) > 0}
        if not usable:
            return None
        weights = {name: self.weights.get(name, 1.0) for name in usable}
        total_weight = sum(weights.values())
        mean5 = sum(usable[name] * weights[name] for name in usable) / total_weight
        return max(0.0, min(1.0, (mean5 - 1.0) / 4.0))

    def slide_score(self) -> float | None:
        """Per-page L3 part, normalised to 0..1. None when the rubric did not
        report a separate slide_quality (legacy rubrics, or L3 unavailable)."""
        if self.slide_quality_5 is None:
            return None
        return max(0.0, min(1.0, (self.slide_quality_5 - 1.0) / 4.0))

    def deck_score(self) -> float | None:
        """Cross-page L3 part, normalised to 0..1. Weighted mean of the deck
        dimensions using their (renormalised) overall-profile weights; None
        when no deck dimension was measured (single-slide deck, legacy rubric,
        or L3 unavailable)."""
        if not self.deck_dimensions_5 or not self.deck_dimension_weights:
            return None
        usable = {name: value for name, value in self.deck_dimensions_5.items()
                  if value is not None
                  and self.deck_dimension_weights.get(name, 0.0) > 0}
        if not usable:
            return None
        weights = {name: self.deck_dimension_weights[name] for name in usable}
        total_weight = sum(weights.values())
        if total_weight <= 0:
            return None
        mean5 = sum(usable[name] * weights[name] for name in usable) / total_weight
        return max(0.0, min(1.0, (mean5 - 1.0) / 4.0))

    def broken_share(self) -> float:
        return len(self.broken_slides) / self.slide_count if self.slide_count else 0.0


@dataclass
class ScoreResult:
    total_100: float
    deterministic_100: float
    quality_100: float | None
    grade: str | None
    passed: bool
    components: dict[str, float | None]
    weights_used: dict[str, float]
    gates: list[dict]
    profile: dict
    profile_reason: str
    blockers: list[str]
    csr: float | None
    weights_renormalized: bool
    notes: list[str]
    csr_report: dict = field(default_factory=dict)
    fatals: list[str] = field(default_factory=list)
    #: What the total actually covers. "hygiene" means no content layer ran, so
    #: the number says nothing about whether the deck is worth reading.
    scope: str = "composite"
    verdict: str = "PASS"
    l1_score_flow: dict = field(default_factory=dict)
    #: The component values the weights actually acted on. Identical to
    #: `components` unless the profile declares a `deficit_gain`.
    components_scored: dict = field(default_factory=dict)
    #: Page-balanced L1 score. ``csr`` remains the checker/object-level audit
    #: metric; this is the value used by the composite L1 component.
    l1_structural: dict = field(default_factory=dict)
    #: Audit trail for any source-length adjustment of the outer L2 weight.
    l2_weight_adjustment: dict = field(default_factory=dict)
    #: Two orthogonal sub-scores that split the total along its natural grain:
    #: `per_page` blends the per-page L1 structural score with the per-page L3
    #: slide_quality; `whole_deck` blends L2 with the cross-page L3 dimensions.
    #: They are diagnostics reported alongside `total_100`, not a replacement:
    #: the total remains the headline for historical comparability. Each entry
    #: carries its own components, weights, gates and an availability flag, so a
    #: reader can tell "L3 was not run" from "L3 ran and scored low".
    split_scores: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "profile_id": self.profile.get("name"),
            "score_label": f"total/{self.profile.get('name')}",
            "parts_used": sorted(self.weights_used),
            "measurement_status": ("degraded" if self.weights_renormalized
                                   else "complete"),
            "total_100": round(self.total_100, 2),
            "deterministic_100": round(self.deterministic_100, 2),
            "quality_100": None if self.quality_100 is None else round(self.quality_100, 2),
            "grade": self.grade,
            "score_scope": self.scope,
            "passed": self.passed,
            "csr": None if self.csr is None else round(self.csr, 4),
            "csr_report": self.csr_report,
            "components": {k: (None if v is None else round(v, 4))
                           for k, v in self.components.items()},
            "components_scored": {k: (None if v is None else round(v, 4))
                                  for k, v in self.components_scored.items()},
            "weights_used": self.weights_used,
            "weights_renormalized": self.weights_renormalized,
            "gates_applied": self.gates,
            "blockers": self.blockers,
            "fatals": self.fatals,
            "profile": self.profile,
            "profile_reason": self.profile_reason,
            "notes": self.notes,
            "verdict": self.verdict,
            "l1_score_flow": self.l1_score_flow,
            "l1_structural": self.l1_structural,
            "l2_weight_adjustment": self.l2_weight_adjustment,
            "split_scores": self.split_scores,
        }


def _weighted(components: dict[str, float | None],
              weights: dict[str, float]) -> tuple[float, dict[str, float], bool]:
    """Blend available components. Renormalises only if the profile asked for a
    component that is absent, and reports that it happened."""
    usable = {k: w for k, w in weights.items()
              if components.get(k) is not None and w > 0}
    total_w = sum(usable.values())
    if total_w <= 0:
        return 0.0, {}, False
    renormalized = abs(total_w - sum(weights.values())) > 1e-9
    value = sum(components[k] * w for k, w in usable.items()) / total_w
    used = {k: round(w / total_w, 4) for k, w in usable.items()}
    return value, used, renormalized


def _l2_evidence_policy(
        profile_id: str | None, l2: L2Summary | None,
        profile: Profile) -> tuple[dict | None, str | None]:
    if profile_id in ("source_numeric", "source_semantic"):
        return {
            "target": profile.l2_source_full_weight_chars,
            "evidence": None if l2 is None else l2.source_text_chars,
            "basis": "source_text_chars",
            "formula": "sqrt(min(source_text_chars / full_weight_chars, 1))",
            "target_key": "full_weight_chars",
            "unavailable": "source_text_chars_unavailable",
            "policy_missing": "profile_has_no_source_length_policy",
        }, None
    if profile_id == "spec_only":
        return {
            "target": profile.l2_instruction_full_weight,
            "evidence": None if l2 is None else l2.instruction_verified_weight,
            "basis": "instruction_verified_weight",
            "formula": (
                "sqrt(min(instruction_verified_weight / full_weight_at, 1))"),
            "target_key": "full_weight_at",
            "unavailable": "instruction_verified_weight_unavailable",
            "policy_missing": "profile_has_no_instruction_evidence_policy",
        }, None
    if profile_id == "deck_only":
        return None, "deck_only_evidence_is_complete"
    return None, "l2_profile_unmeasured"


def _adjust_l2_weight_for_evidence(
        weights: dict[str, float], l2: L2Summary | None,
        profile: Profile) -> tuple[dict[str, float], dict]:
    """Reduce L2's outer confidence when its evidence denominator is small.

    This changes only the outer weight, not the L2 verdict.  The released share
    goes to deterministic layout components so an unvalidated L3 score cannot
    grow past its declared/capped influence.  Spec-only L2c is intentionally
    excluded: request length says nothing about how hard its requirements are.
    """
    profile_id = None if l2 is None else l2.resolved_profile_id()
    base_weight = float(weights.get("l2", 0.0))
    audit = {
        "applied": False,
        "profile_id": profile_id,
        "source_text_chars": None if l2 is None else l2.source_text_chars,
        "instruction_verified_weight": (
            None if l2 is None else l2.instruction_verified_weight),
        "base_l2_weight": round(base_weight, 4),
        "reason": None,
    }
    if base_weight <= 0:
        audit["reason"] = "profile_has_no_l2_weight"
        return weights, audit

    policy, skip_reason = _l2_evidence_policy(profile_id, l2, profile)
    if policy is None:
        audit["reason"] = skip_reason
        return weights, audit

    target = policy["target"]
    evidence = policy["evidence"]
    if not target:
        audit["reason"] = policy["policy_missing"]
        return weights, audit
    if evidence is None:
        # Preserve old programmatic callers and archived re-scoring inputs.  A
        # missing measurement must be visible, but guessing zero would silently
        # change historical scores.
        audit["reason"] = policy["unavailable"]
        return weights, audit

    evidence = max(0.0, float(evidence))
    confidence = math.sqrt(min(evidence / float(target), 1.0))
    effective = base_weight * confidence
    released = base_weight - effective
    adjusted = dict(weights)
    adjusted["l2"] = effective

    recipients = [name for name in ("l1",)
                  if adjusted.get(name, 0.0) > 0]
    recipient_total = sum(adjusted[name] for name in recipients)
    reallocated: dict[str, float] = {}
    if released > 0 and recipient_total > 0:
        for name in recipients:
            share = released * adjusted[name] / recipient_total
            adjusted[name] += share
            reallocated[name] = round(share, 4)

    audit.update({
        "applied": True,
        "basis": policy["basis"],
        policy["target_key"]: target,
        "confidence_ratio": round(confidence, 4),
        "effective_l2_weight": round(effective, 4),
        "released_weight": round(released, 4),
        "reallocated_to": reallocated,
        "formula": policy["formula"],
        "reason": "l2_evidence_confidence",
    })
    return adjusted, audit


def _deduction_page_entry(row: dict) -> dict:
    detail = row.get("deduction") or {}
    return {
        "slide": row.get("slide"),
        "score": round(float(row["page_score"]), 4),
        "deduction": detail.get("deduction"),
        "killed": detail.get("killed"),
        "items_charged": len(detail.get("items") or []),
    }


def _legacy_page_entry(row: dict, weights: dict[str, float]) -> dict | None:
    scores = row.get("checker_scores") or {}
    measured = [
        (float(value), weights[name])
        for name, value in scores.items()
        if name in weights and weights[name] > 0
    ]
    if not measured:
        return None
    weight = sum(item[1] for item in measured)
    deficit = (
        sum(item_weight * (1.0 - value) ** STRUCTURAL_PAGE_DEFICIT_POWER
            for value, item_weight in measured) / weight
    ) ** (1.0 / STRUCTURAL_PAGE_DEFICIT_POWER)
    page_score = 1.0 - deficit
    return {
        "slide": row.get("slide"),
        "score": round(page_score, 4),
        "checkers_measured": len(measured),
        "weight_measured": round(weight, 4),
    }


def _collect_structural_pages(
        rows: list, deduction: bool, weights: dict[str, float]) -> list[dict]:
    if deduction:
        return [_deduction_page_entry(row) for row in rows]
    pages: list[dict] = []
    for row in rows:
        entry = _legacy_page_entry(row, weights)
        if entry is not None:
            pages.append(entry)
    return pages


def structural_tail_score(
        per_slide: dict | None,
        results: list[CheckResult],
        *,
        alpha: float = STRUCTURAL_ALPHA,
        tail_fraction: float = STRUCTURAL_TAIL_FRACTION) -> dict:
    """Blend mean page quality with the mean of the weakest page tail.

    Page scores come from the deduction scheme (`l1_constraints.deduction`):
    each row of the per-slide report carries `page_score`. Rows without it are
    archived runs; for those the legacy page score - one minus the weighted
    1.5-power mean of checker deficits - is recomputed so old inputs re-score
    as they did. ``floor`` keeps a six-page deck's 20% tail to one page rather
    than silently widening it to 33%.
    """
    alpha = max(0.0, min(1.0, float(alpha)))
    tail_fraction = max(0.0, min(1.0, float(tail_fraction)))
    rows = (per_slide or {}).get("slides") or []
    deduction = bool(rows) and all("page_score" in row for row in rows)
    weights = {
        result.name: float(result.weight)
        for result in results
        if result.level != "fatal" and result.weight > 0
    }
    pages = _collect_structural_pages(rows, deduction, weights)
    if not pages:
        return {
            "available": False,
            "alpha": alpha,
            "tail_fraction": tail_fraction,
            "unavailable_reason": "没有可用的逐页 L1 分数",
        }
    tail_count = max(1, math.floor(len(pages) * tail_fraction))
    weakest = sorted(pages, key=lambda item: (item["score"], item["slide"]))[
        :tail_count]
    mean = sum(item["score"] for item in pages) / len(pages)
    lower_tail = sum(item["score"] for item in weakest) / tail_count
    score = alpha * mean + (1.0 - alpha) * lower_tail
    out = {
        "available": True,
        "scheme": "deduction" if deduction else "legacy_power_mean",
        "score": round(score, 4),
        "mean": round(mean, 4),
        "lower_tail": round(lower_tail, 4),
        "alpha": alpha,
        "tail_fraction": tail_fraction,
        "tail_count": tail_count,
        "pages_measured": len(pages),
        "weakest_pages": weakest,
        "page_scores": pages,
        "formula": "alpha * mean(page_score) + (1-alpha) * mean(worst tail)",
        "basis": "raw_deterministic_per_slide",
    }
    if deduction:
        out["deficit_gain"] = DEDUCTION_L1_DEFICIT_GAIN
        out["page_score_formula"] = (
            "1 - min(page_cap, Σ decay^k * B_class * severity * area_weight); "
            "blank / fallback page = 0")
        out["params"] = ((per_slide or {}).get("scoring") or {}).get("params")
    else:
        out["deficit_gain"] = STRUCTURAL_L1_DEFICIT_GAIN
        out["page_deficit_power"] = STRUCTURAL_PAGE_DEFICIT_POWER
        out["page_score_formula"] = (
            "1 - weighted power mean of checker deficits (power=1.5)")
    return out


# --------------------------------------------------------------------------- #
# Split scores: per-page (L1 + per-page L3) and whole-deck (L2 + cross-page L3)
# --------------------------------------------------------------------------- #
#
# These are diagnostics reported alongside `total_100`; they do not replace it
# and they do not affect it. The split follows the natural grain of the layers:
# L1's structural component and L3's slide_quality are both per-page quantities,
# while L2 and L3's deck dimensions (narrative / system_consistency / visual_voice
# / audience_goal_fit) are cross-page. Splitting lets a reader tell "each page is
# clean but the deck tells no story" from "the deck is faithful but each page is
# ugly" - two failures the single total averages together.
#
# Weights are fixed and versioned here. Changing them invalidates comparability
# of the split scores, exactly like changing a profile invalidates the total.
SPLIT_PER_PAGE_WEIGHTS = {"l1": 0.5, "l3_slide": 0.5}
SPLIT_WHOLE_DECK_WEIGHTS = {"l2": 0.33, "l3_deck": 0.67}


def _blend_split(components: dict[str, float | None],
                 weights: dict[str, float]) -> tuple[float | None, dict[str, float], list[str]]:
    """Weighted mean over available components, renormalising and noting drops.

    Returns (score_0_1, weights_used, notes). A missing component degrades to the
    remaining ones rather than scoring zero, so "L3 not run" reads as a smaller
    denominator, not a fabricated pass.
    """
    usable = {k: w for k, w in weights.items()
              if components.get(k) is not None and w > 0}
    total_w = sum(usable.values())
    if total_w <= 0:
        return None, {}, ["无可用分量，分项分未出"]
    notes: list[str] = []
    if abs(total_w - sum(weights.values())) > 1e-9:
        missing = sorted(set(weights) - set(usable))
        notes.append(f"以下分量缺席，权重已在剩余分量上重归一化：{missing}")
    value = sum(components[k] * w for k, w in usable.items()) / total_w
    used = {k: round(w / total_w, 4) for k, w in usable.items()}
    return value, used, notes


def _compute_split_scores(*, scored: dict[str, float | None],
                          l3: L3Summary | None,
                          triggered: list[tuple[float, str, str]],
                          profile: Profile) -> dict:
    """Build the per-page and whole-deck sub-scores from already-scored parts.

    `scored` is the same dict the total is built from (post deficit-gain, post
    so the split reuses the identical L1/L2 numbers the total
    used - it cannot drift from them. The per-page split inherits the
    structural fatal/blocker gate (a flattened deck is a per-page defect); the
    whole-deck split has no cap, matching the current advisory treatment of L2
    findings.
    """
    l3_slide = None if l3 is None else l3.slide_score()
    l3_deck = None if l3 is None else l3.deck_score()

    # simply the L1 component - no fold-in ratio to keep in sync with the total.
    per_page_components = {"l1": scored.get("l1"), "l3_slide": l3_slide}
    pp_raw, pp_used, pp_notes = _blend_split(
        per_page_components, SPLIT_PER_PAGE_WEIGHTS)
    pp_gates: list[dict] = []
    pp_score = None
    if pp_raw is not None:
        pp_score = pp_raw * 100.0
        if triggered:
            ceiling = min(c for c, _, _ in triggered)
            pp_uncapped = round(pp_score, 2)
            pp_score = pp_score / 100.0 * ceiling
            pp_gates.append({
                "gate": "structural_cap",
                "cap": ceiling,
                "effect": f"rescaled into [0,{ceiling:g}]",
                "uncapped": pp_uncapped,
                "reason": "继承总分的 fatal/blocker 结构门控",
            })

    whole_components = {"l2": scored.get("l2"), "l3_deck": l3_deck}
    wd_raw, wd_used, wd_notes = _blend_split(
        whole_components, SPLIT_WHOLE_DECK_WEIGHTS)
    wd_score = None if wd_raw is None else wd_raw * 100.0

    return {
        "per_page": {
            "available": pp_score is not None,
            "score_100": (None if pp_score is None else round(pp_score, 2)),
            "grade": (None if pp_score is None else grade_for(pp_score)),
            "components": {k: (None if v is None else round(v, 4))
                           for k, v in per_page_components.items()},
            "weights_used": pp_used,
            "gates": pp_gates,
            "notes": pp_notes,
            "formula": "0.5 * L1(确定性约束) + 0.5 * L3逐页(slide_quality)",
        },
        "whole_deck": {
            "available": wd_score is not None,
            "score_100": (None if wd_score is None else round(wd_score, 2)),
            "grade": (None if wd_score is None else grade_for(wd_score)),
            "components": {k: (None if v is None else round(v, 4))
                           for k, v in whole_components.items()},
            "weights_used": wd_used,
            "gates": [],
            "notes": wd_notes,
            "formula": "0.33 * L2(忠实) + 0.67 * L3整册(叙事/系统/气质/适配)",
        },
    }


_L2_DROP_REASONS: dict[str, str] = {
    "deck_asserts_nothing": "该 deck 没有任何可判定陈述",
    "source_shares_no_subject": "源材料与 deck 无共同主题，无可核对事实",
    "source_grounds_no_figure": (
        "源材料未坐实 deck 中的任何数字，数值忠实无可核对对象"
    ),
    "request_states_nothing_checkable": "请求未提出可核验的具体要求",
    "deck_cites_no_external_fact": (
        "用户未要求外部核验，PPT 也未声明任何外部出处"
    ),
    "retrieval_found_no_evidence": (
        "检索未命中任何可比对证据，外部核验无分母"
    ),
    "deck_has_one_slide": "单页 deck 没有跨页关系可判",
    "deck_has_no_slide": "deck 没有任何页面",
}


def _append_csr_notes(csr_report: dict, notes: list[str]) -> None:
    if csr_report["errors"]:
        # A crashed checker vanishes from the denominator, quietly inflating CSR.
        # Surfacing it keeps a harness bug from reading as agent success.
        notes.append(
            f"{len(csr_report['errors'])} 个 checker 执行异常并已从 CSR 中剔除，"
            f"CSR 因此偏乐观: {[e['checker'] for e in csr_report['errors']]}"
        )
    if csr_report["degraded_ratio"] > 0:
        notes.append(
            f"{csr_report['degraded_ratio']:.0%} 的 checker 处于 degraded 状态"
        )
    for low in csr_report.get("low_coverage") or []:
        notes.append(
            f"`{low['checker']}` 只测到 {low['coverage']:.0%} 的目标总体，"
            "该项分数与高覆盖率运行不可直接比较，且已禁止其触发总分封顶"
        )


def _evaluate_l1_stage(
        l1_results: list[CheckResult],
        l1_raw_results: list[CheckResult] | None,
        l1_prejudge_results: list[CheckResult] | None,
        l1_per_slide: dict | None,
        notes: list[str]) -> dict:
    csr_report = compute_csr(l1_results)
    csr = csr_report["csr"]
    raw_csr_report = compute_csr(l1_raw_results or l1_results)
    prejudge_csr_report = compute_csr(l1_prejudge_results or l1_results)
    l1_structural = structural_tail_score(
        l1_per_slide, l1_raw_results or l1_results)
    structural_gain = (float(l1_structural.get("deficit_gain", 1.0))
                       if l1_structural.get("available") else 1.0)
    l1_component = (l1_structural.get("score")
                    if l1_structural.get("available") else csr)
    l1_score_flow = {
        "raw_deterministic_csr": raw_csr_report["csr"],
        "after_dedup_csr": prejudge_csr_report["csr"],
        "after_judge_csr": csr,
        "raw_deduction": (None if raw_csr_report["csr"] is None
                          else round(1.0 - raw_csr_report["csr"], 4)),
        "deduplicated_deduction": (
            None if prejudge_csr_report["csr"] is None
            else round(1.0 - prejudge_csr_report["csr"], 4)),
        "judged_deduction": (None if csr is None else round(1.0 - csr, 4)),
    }
    unmeasured_priority = sorted({
        result.name for result in l1_results
        if result.status == "na" and result.level == "blocker"
    })
    _append_csr_notes(csr_report, notes)
    return {
        "csr_report": csr_report,
        "csr": csr,
        "raw_csr": raw_csr_report["csr"],
        "prejudge_csr": prejudge_csr_report["csr"],
        "l1_structural": l1_structural,
        "structural_gain": structural_gain,
        "l1_component": l1_component,
        "l1_score_flow": l1_score_flow,
        "blocker_names": csr_report["blockers_hit"],
        "fatal_names": csr_report.get("fatals_hit") or [],
        "unmeasured_priority": unmeasured_priority,
    }


def _score_components(
        components: dict[str, float | None],
        profile: Profile,
        l1_structural: dict,
        structural_gain: float,
        notes: list[str]) -> dict[str, float | None]:
    scored: dict[str, float | None] = {}
    for key, value in components.items():
        if value is None:
            scored[key] = None
            continue
        gain = profile.deficit_gain.get(key, 1.0)
        if key == "l1":
            gain = max(gain, structural_gain)
        scored[key] = apply_deficit_gain(value, gain)
    if profile.deficit_gain:
        notes.append(
            "本次采用加严口径 " + "、".join(
                f"{k}×{g:g}" for k, g in sorted(profile.deficit_gain.items()))
            + "：同样的缺陷扣分更重，分数与未加严的 profile 不可直接比较"
        )
    if l1_structural.get("scheme") == "deduction":
        notes.append(
            "L1 采用逐页扣分制（每个问题按类别×严重度×面积扣分）："
            "与 1.5 次幂均值 + 1.5× 缺陷倍率的历史 L1 不可直接比较"
        )
    elif (l1_structural.get("available")
            and profile.deficit_gain.get("l1", 1.0) < structural_gain):
        notes.append(
            f"L1 长尾结构分使用 {structural_gain:g}× 缺陷倍率："
            "该口径与未加严的历史 L1 不可直接比较"
        )
    return scored


def _append_l2_weight_note(l2_weight_adjustment: dict, notes: list[str]) -> None:
    if not l2_weight_adjustment.get("applied"):
        return
    if l2_weight_adjustment["basis"] == "source_text_chars":
        evidence_note = (
            f"可核验源文本 {l2_weight_adjustment['source_text_chars']} 字")
    else:
        evidence_note = (
            "L2c 可判定要求权重 "
            f"{l2_weight_adjustment['instruction_verified_weight']:g}")
    notes.append(
        f"L2 外层权重按证据量调整：{evidence_note}，可信系数 "
        f"{l2_weight_adjustment['confidence_ratio']:.4f}，L2 权重由 "
        f"{l2_weight_adjustment['base_l2_weight']:.4f} 降至 "
        f"{l2_weight_adjustment['effective_l2_weight']:.4f}；"
        "释放权重转入确定性 L1，不提高 L3 权重"
    )


def _append_l3_basis_notes(
        l3: L3Summary | None, profile: Profile, notes: list[str]) -> None:
    if l3 is not None and l3.evidence_blend is not None:
        notes.append("L3 采用混合证据分与独立留白扣分；历史维度分仅保留为审计证据")
    elif getattr(profile, "l3_basis", "weighted_5") == "deduction_100":
        if l3 is not None and l3.deduction_100 is not None:
            notes.append(
                f"L3 采用百分制扣分口径（score_100={l3.deduction_100:.2f}），"
                "与历史五分制归一口径的分数不可直接比较")
        else:
            notes.append("本 profile 声明 L3 用百分制扣分，但该报告缺少 "
                         "l3.deduction_100，已回退为五分制归一")


def _total_with_l1(
        value: float | None,
        used: dict[str, float],
        scored: dict[str, float | None],
        profile: Profile,
        structural_gain: float) -> float | None:
    """The total this deck would have scored with a different L1 (pre-dedup,
    pre-judge), so the report can show what each L1 stage cost."""
    if value is None or "l1" not in used:
        return None
    gain = max(profile.deficit_gain.get("l1", 1.0), structural_gain)
    l1_val = apply_deficit_gain(value, gain)
    return 100.0 * sum(
        (l1_val if key == "l1" else float(scored[key])) * weight
        for key, weight in used.items()
        if scored.get(key) is not None or key == "l1"
    )


def _collect_gates_and_priority_notes(
        *,
        fatal_names: list[str],
        blocker_names: list[str],
        unmeasured_priority: list[str],
        csr_report: dict,
        l2: L2Summary | None,
        l3: L3Summary | None,
        profile: Profile,
        notes: list[str]) -> tuple[list[tuple[float, str, str]], list[dict]]:
    triggered: list[tuple[float, str, str]] = []
    advisory: list[dict] = []
    if fatal_names:
        escalated = {e["checker"]: e["reason"]
                     for e in (csr_report.get("escalations") or [])}
        why = ", ".join(
            f"{name}（{escalated[name]}）" if name in escalated else name
            for name in sorted(set(fatal_names))[:5]
        )
        triggered.append(
            (profile.fatal_cap, "fatal", f"触发 fatal（不可用）: {why}"))
    continuous_blockers = sorted(set(blocker_names) - set(fatal_names))
    if continuous_blockers:
        notes.append(
            "以下高优先级问题已按严重程度计入 CSR，仅扣分、不封顶、不否决："
            + ", ".join(continuous_blockers)
        )
    if unmeasured_priority:
        notes.append(
            "以下高优先级检查本次无法测量，不作扣分也不封顶："
            + ", ".join(unmeasured_priority[:5])
        )
    if l3 is not None and l3.broken_slides:
        share = l3.broken_share()
        run_note = f"仅运行 {l3.runs} 轮；" if l3.runs < 2 else "多轮结果一致；"
        notes.append(
            f"L3 标记坏页 {l3.broken_slides}（{share:.0%}），{run_note}"
            "其影响已体现在 L3 分数，评分 v2 不再追加 blocker 封顶")
    for count, eps, gate, why in (
        (getattr(l2, "hallucination_count", 0), profile.halluc_eps,
         "hallucination", "处无源支撑的事实/数值"),
        (getattr(l2, "contradiction_count", 0), profile.contra_eps,
         "contradiction", "处与源材料矛盾"),
    ):
        if l2 is not None and count > eps:
            advisory.append({
                "gate": gate, "reason": f"{count} {why}", "cap": None,
                "effect": "advisory: 已计入 L2 分量扣分，不封顶",
                "uncapped": None,
            })
    return triggered, advisory


def _apply_gate_caps(
        *,
        triggered: list[tuple[float, str, str]],
        advisory: list[dict],
        total: float,
        deterministic: float,
        total_before_dedup: float | None,
        total_before_judge: float | None,
        gates: list[dict],
        notes: list[str]) -> tuple[float, float, float | None, float | None]:
    if triggered:
        ceiling = min(c for c, _, _ in triggered)
        uncapped = {
            "total": round(total, 2),
            "deterministic": round(deterministic, 2),
        }
        # Rescale rather than clip. Clipping collapses every failing deck onto the
        # ceiling, which throws away the ordering the cap was chosen to preserve.
        total = total / 100.0 * ceiling
        deterministic = deterministic / 100.0 * ceiling
        if total_before_dedup is not None:
            total_before_dedup = total_before_dedup / 100.0 * ceiling
        if total_before_judge is not None:
            total_before_judge = total_before_judge / 100.0 * ceiling
        for cap_val, gate, why in triggered:
            gates.append({
                "gate": gate,
                "reason": why,
                "cap": cap_val,
                "effect": (
                    f"rescaled into [0,{ceiling:g}]" if cap_val == ceiling
                    else f"cap {cap_val:g} superseded by stricter {ceiling:g}"
                ),
                "uncapped": uncapped if cap_val == ceiling else None,
            })
    gates.extend(advisory)
    if advisory:
        notes.append(
            "L2 忠实度发现（"
            + "、".join(a["reason"] for a in advisory)
            + "）已计入 L2 分量扣分，不再封顶总分：这批判定尚未做过人类一致性"
              "验证，且「据素材生成」类任务中的标题、提炼与建议本就不在源材料里，"
              "把它们当作编造会系统性误伤。请对照 L2 明细自行判断")
    return total, deterministic, total_before_dedup, total_before_judge


def _append_l2_and_scope_notes(
        l2: L2Summary | None,
        components: dict[str, float | None],
        profile: Profile,
        notes: list[str]) -> None:
    if l2 is not None and components["l2"] is not None:
        dropped = getattr(l2, "not_applicable_parts", None) or {}
        if dropped:
            notes.append(
                "L2 中以下分层「运行了但无可判定对象」，已退出加权并把权重归一到"
                "其余分层："
                + "、".join(
                    f"{name}（{_L2_DROP_REASONS.get(why, why)}）"
                    for name, why in sorted(dropped.items())
                )
                + "；这与「未测到」不同，后者不会得到 L2 分数")
        l2_modules = l2.modules_used() if hasattr(l2, "modules_used") else []
        if l2_modules and len(l2_modules) < len(L2_MODULE_PARTS):
            absent = [L2_MODULE_LABELS[name] for name in L2_MODULE_PARTS
                      if name not in l2_modules]
            notes.append(
                "L2 本次只由 "
                + "、".join(L2_MODULE_LABELS[name] for name in l2_modules)
                + " 构成，" + "、".join(absent)
                + " 没有可判定对象；与三个模块都测到的运行不可直接比较")

    if profile.scope == "hygiene":
        notes.append(
            "本次只跑了确定性排版层（L1），未测内容忠实度与观感。"
            "总分度量的是「排版卫生」，不代表这份 PPT 的内容质量："
            "一份排版干净但没写内容的模板同样可以拿到高分"
        )


def _apply_incomplete_fact_override(
        l2: L2Summary | None,
        grade: str | None,
        passed: bool,
        verdict: str,
        renorm: bool,
        split_scores: dict,
        notes: list[str]) -> tuple[str | None, bool, str, bool]:
    if l2 is None or not l2.external_fact_score:
        return grade, passed, verdict, renorm
    fact_ok = (
        l2.external_fact_score.get("status") == "complete"
        and l2.external_fact_score.get("rating_eligible")
    )
    if fact_ok:
        return grade, passed, verdict, renorm
    reason_text = l2.external_fact_score.get("rating_reason", "incomplete")
    notes.append(
        "事实核验尚不具备评级条件：" + reason_text
        + "；总分仅为已有模块的诊断值，不发布等级或通过结论。"
    )
    whole = split_scores.get("whole_deck", {})
    whole["grade"] = None
    whole.setdefault("notes", []).append(
        "事实核验不完整；当前分数仅作诊断，不发布整稿评级。"
    )
    return None, False, "INCOMPLETE", True


def _blend_weighted_totals(
        scored: dict[str, float | None],
        l2: L2Summary | None,
        l3: L3Summary | None,
        profile: Profile,
        notes: list[str]) -> dict:
    weights, l2_weight_adjustment = _adjust_l2_weight_for_evidence(
        dict(profile.weights), l2, profile)
    _append_l2_weight_note(l2_weight_adjustment, notes)
    raw, used, renorm = _weighted(scored, weights)
    if renorm:
        notes.append(
            f"profile '{profile.name}' 声明了 {sorted(weights)}，"
            f"实际只有 {sorted(used)} 可用，权重已重归一化；跨 profile 的分数不可直接比较"
        )
    det_components = {
        k: v for k, v in scored.items() if k in DETERMINISTIC_COMPONENTS
    }
    det_weights = {
        k: w for k, w in weights.items() if k in DETERMINISTIC_COMPONENTS
    }
    det_raw, _, _ = _weighted(det_components, det_weights)
    quality = None if scored["l3"] is None else scored["l3"] * 100.0
    _append_l3_basis_notes(l3, profile, notes)
    return {
        "total": raw * 100.0,
        "deterministic": det_raw * 100.0,
        "quality": quality,
        "used": used,
        "renorm": renorm,
        "l2_weight_adjustment": l2_weight_adjustment,
    }


def _round_or_none(value: float | None, ndigits: int = 2) -> float | None:
    return None if value is None else round(value, ndigits)


def score_deck(*, l0_passed: bool,
               l1_results: list[CheckResult] | None = None,
               l1_raw_results: list[CheckResult] | None = None,
               l1_prejudge_results: list[CheckResult] | None = None,
               l1_per_slide: dict | None = None,
               l2: L2Summary | None = None,
               l3: L3Summary | None = None,
               profile_name: str | None = None) -> ScoreResult:
    notes: list[str] = []
    gates: list[dict] = []

    l1_stage = _evaluate_l1_stage(
        l1_results or [], l1_raw_results, l1_prejudge_results,
        l1_per_slide, notes,
    )
    csr_report = l1_stage["csr_report"]
    csr = l1_stage["csr"]
    l1_structural = l1_stage["l1_structural"]
    structural_gain = l1_stage["structural_gain"]
    l1_component = l1_stage["l1_component"]
    l1_score_flow = l1_stage["l1_score_flow"]
    blocker_names = l1_stage["blocker_names"]
    fatal_names = l1_stage["fatal_names"]

    components: dict[str, float | None] = {
        "l1": l1_component,
        "l2": None if l2 is None else l2.canonical_score(),
        "l3": None if l3 is None else l3.score(),
    }
    available = {k for k, v in components.items() if v is not None}
    profile, reason = select_profile(available, profile_name)
    if l3 is not None and profile.l3_basis != "weighted_5":
        components["l3"] = l3.score(profile.l3_basis)

    scored = _score_components(
        components, profile, l1_structural, structural_gain, notes)
    blended = _blend_weighted_totals(scored, l2, l3, profile, notes)
    total = blended["total"]
    deterministic = blended["deterministic"]
    quality = blended["quality"]
    used = blended["used"]
    renorm = blended["renorm"]
    l2_weight_adjustment = blended["l2_weight_adjustment"]

    total_before_dedup = _total_with_l1(
        l1_stage["raw_csr"], used, scored, profile, structural_gain)
    total_before_judge = _total_with_l1(
        l1_stage["prejudge_csr"], used, scored, profile, structural_gain)

    if not l0_passed:
        gates.append({"gate": "l0_failed", "effect": "total=0",
                      "reason": "文件不可打开或不可解析，后续所有层均无意义"})
        l1_score_flow.update({"total_before_dedup": 0.0,
                              "total_before_judge": 0.0,
                              "total_after_judge": 0.0})
        return ScoreResult(0.0, 0.0, None, "D", False, components, used, gates,
                           profile.to_dict(), reason, blocker_names, csr, renorm,
                           notes, csr_report, fatal_names, profile.scope,
                           l1_score_flow=l1_score_flow, components_scored=scored,
                           l1_structural=l1_structural,
                           l2_weight_adjustment=l2_weight_adjustment,
                           split_scores={"per_page": {"available": False},
                                         "whole_deck": {"available": False}})

    triggered, advisory = _collect_gates_and_priority_notes(
        fatal_names=fatal_names,
        blocker_names=blocker_names,
        unmeasured_priority=l1_stage["unmeasured_priority"],
        csr_report=csr_report,
        l2=l2,
        l3=l3,
        profile=profile,
        notes=notes,
    )
    total, deterministic, total_before_dedup, total_before_judge = (
        _apply_gate_caps(
            triggered=triggered,
            advisory=advisory,
            total=total,
            deterministic=deterministic,
            total_before_dedup=total_before_dedup,
            total_before_judge=total_before_judge,
            gates=gates,
            notes=notes,
        )
    )

    passed = (
        not fatal_names
        and l1_component is not None
        and l1_component >= profile.csr_threshold
    )
    _append_l2_and_scope_notes(l2, components, profile, notes)

    verdict = (
        "PASS" if passed else ("FAIL_FATAL" if fatal_names else "FAIL_REWORK")
    )
    l1_score_flow.update({
        "total_before_dedup": _round_or_none(total_before_dedup),
        "total_before_judge": _round_or_none(total_before_judge),
        "total_after_judge": round(total, 2),
    })
    split_scores = _compute_split_scores(
        scored=scored, l3=l3, triggered=triggered, profile=profile)
    grade, passed, verdict, renorm = _apply_incomplete_fact_override(
        l2, grade_for(total), passed, verdict, renorm, split_scores, notes)
    profile_record = profile.to_dict()
    if l3 is not None and l3.evidence_blend is not None:
        profile_record["l3_basis"] = "evidence_blend_whitespace"
    return ScoreResult(total, deterministic, quality, grade, passed,
                       components, used, gates, profile_record, reason,
                       blocker_names, csr, renorm, notes, csr_report,
                       fatal_names, profile.scope, verdict,
                       l1_score_flow=l1_score_flow, components_scored=scored,
                       l1_structural=l1_structural,
                       l2_weight_adjustment=l2_weight_adjustment,
                       split_scores=split_scores)
