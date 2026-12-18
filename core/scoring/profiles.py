"""Scoring profiles: versioned weights and gate thresholds.

Weights are versioned data, not constants in code, because changing them
invalidates comparability with every historical result. `result.json` records
which profile produced a score so that mistake is at least detectable.

Unavailable components are handled by *selecting a matching profile* rather than
renormalising a mismatched one. Renormalising would give a deck with no source
material the same L2 contribution as one whose numbers were all verified correct,
which hides exactly the difference the layer exists to measure.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

# Components: l1 (deterministic constraints), l2 (faithfulness),
#             l3 (VLM perception)
DETERMINISTIC_COMPONENTS = ("l1", "l2")

GRADE_BANDS = (("S+", 95.0), ("S", 90.0), ("A", 80.0), ("B", 70.0),
               ("C", 60.0), ("D", 0.0))


def apply_deficit_gain(value: float, gain: float) -> float:
    """Charge `gain` times as much for the same shortfall from full marks.

    A component whose scores all sit between 0.97 and 1.00 cannot separate two
    producers no matter how much weight it carries, because the weight multiplies
    a difference that has already been squeezed flat. Steepening the deduction
    re-opens that range.

    What this does *not* do is create information. Signal and measurement noise are
    stretched by the same factor, so a steeper curve is worth applying only to a
    component measured precisely - on a noisy one it widens the gaps and the error
    bars together, and separates nobody.
    """
    return max(0.0, min(1.0, 1.0 - gain * (1.0 - value)))


@dataclass
class Profile:
    name: str
    version: str
    weights: dict[str, float]
    requires: tuple[str, ...]
    description: str = ""
    #: component -> multiplier on its deduction, applied before weighting. 1.0 is
    #: the historical behaviour and stays the default for every v1 profile, so
    #: their scores remain comparable with everything already archived.
    deficit_gain: dict[str, float] = field(default_factory=dict)
    #: "hygiene" when no content layer contributes, i.e. the total measures
    #: typographic hygiene only. Recorded because the grade letter invites a
    #: reading the number cannot support: a clean but unwritten template scores
    #: in the 80s on L1 + L1-S alone.
    scope: str = "composite"
    csr_threshold: float = 0.80
    halluc_eps: float = 0.0
    contra_eps: float = 0.0
    # Only truly unusable artefacts are gated. `blocker_cap` remains serialized
    # for old consumers but is deprecated and never applied by scoring v2.
    fatal_cap: float = 59.0
    blocker_cap: float = 79.0
    halluc_cap: float = 69.0
    contra_cap: float = 74.0
    # A source-based L2 score estimated from a very small reference can look
    # precise while resting on only a handful of checkable claims.  When set,
    # L2 reaches its declared outer weight at this many extracted source
    # characters; below it the weight is multiplied by sqrt(chars / target).
    # The released share is reassigned to deterministic layout evidence, never
    # to the unvalidated L3 component.
    l2_source_full_weight_chars: int | None = None
    # Spec-only L2c has the same denominator problem in a different unit: one
    # satisfied requirement is not enough evidence for a full outer L2 seat.
    # `verified_weight` already counts normal requirements as 1 and explicit
    # hard requirements as 2, so it is the natural confidence denominator.
    l2_instruction_full_weight: float | None = None
    #: Which L3 number enters the total. "weighted_5" is the historical basis
    #: (the 1..5 perception mean, normalised as (x-1)/4) and stays the default so
    #: every archived score keeps its meaning. "deduction_100" uses the
    #: severity-weighted percentage deduction (l3.deduction_100.score_100 / 100)
    #: instead, which separates producers far better because it is built from
    #: recorded negative evidence rather than two layers of averaging.
    l3_basis: str = "weighted_5"

    def deterministic_share(self) -> float:
        return sum(w for k, w in self.weights.items() if k in DETERMINISTIC_COMPONENTS)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "version": self.version,
            "weights": self.weights,
            "deficit_gain": self.deficit_gain or None,
            "l3_basis": self.l3_basis,
            "scope": self.scope,
            "deterministic_share": round(self.deterministic_share(), 4),
            "csr_threshold": self.csr_threshold,
            "gates": {"fatal_cap": self.fatal_cap,
                      "blocker_cap": self.blocker_cap,
                      "halluc_cap": self.halluc_cap,
                      "contra_cap": self.contra_cap},
            "l2_source_length_policy": (
                None if self.l2_source_full_weight_chars is None else {
                    "basis": "extracted_source_text_chars",
                    "full_weight_chars": self.l2_source_full_weight_chars,
                    "curve": "sqrt(min(chars / full_weight_chars, 1))",
                    "released_weight_target": "deterministic_layout",
                }
            ),
            "l2_instruction_evidence_policy": (
                None if self.l2_instruction_full_weight is None else {
                    "basis": "l2c_verified_requirement_weight",
                    "full_weight_at": self.l2_instruction_full_weight,
                    "curve": "sqrt(min(verified_weight / full_weight_at, 1))",
                    "released_weight_target": "deterministic_layout",
                }
            ),
        }


PROFILES: dict[str, Profile] = {
    # judged dimension. The seat L1-S used to hold has therefore gone back to
    # L1 in every profile below, which is what `l1s_in_l1` was already
    # approximating - a near-ceiling craft layer given its own 20-40% of the
    # total flattened every real gap between producers.
    #
    # What runs with no VLM and no source material: fully reproducible.
    "deterministic_only": Profile(
        name="deterministic_only", version="3.0",
        weights={"l1": 1.00},
        requires=("l1",),
        scope="hygiene",
        description="无 VLM、无源材料；只测排版卫生，总分 100% 确定性可复现",
    ),
    "default": Profile(
        name="default", version="3.0",
        weights={"l1": 0.70, "l3": 0.30},
        requires=("l1", "l3"),
        description="裸跑 + VLM；确定性占比 70%",
    ),
    "v1_with_source": Profile(
        name="v1_with_source", version="4.0",
        weights={"l1": 0.40, "l2": 0.20, "l3": 0.40},
        requires=("l1", "l2", "l3"),
        l2_source_full_weight_chars=2000,
        l2_instruction_full_weight=5.0,
        description=(
            "有源默认口径：L1 40%、L2 最多 20%、L3 40%；"
            "源文本不足 2000 字或 L2c 可判定要求权重不足 5 时，"
            "按平方根曲线降低 L2 外层权重并转给 L1"
        ),
    ),
    "v1_prompt_fidelity": Profile(
        name="v1_prompt_fidelity", version="3.0",
        weights={"l1": 0.45, "l2": 0.25, "l3": 0.30},
        requires=("l1", "l2", "l3"),
        description="用户请求作为 L2 源材料",
    ),
    "v1_with_source_no_vlm": Profile(
        name="v1_with_source_no_vlm", version="3.0",
        weights={"l1": 0.65, "l2": 0.35},
        requires=("l1", "l2"),
        description="有源材料、无 VLM；总分 100% 确定性",
    ),
    "v1_data_heavy": Profile(
        name="v1_data_heavy", version="3.0",
        weights={"l1": 0.35, "l2": 0.40, "l3": 0.25},
        requires=("l1", "l2", "l3"),
        description="数据图表类；数值权重最高",
    ),
    "v1_layout_repair": Profile(
        name="v1_layout_repair", version="3.0",
        weights={"l1": 0.75, "l3": 0.25},
        requires=("l1", "l3"),
        description="排版修复；无源材料",
    ),
    # ---- v2: built for comparing producers rather than grading one deck. -----
    # L1 scores tend to cluster near the top, while L2 carries higher sampling
    # variance across runs. Both v2 profiles therefore steepen the precisely
    # measured layers and reduce L2 weight. Neither is in AUTO_ORDER: a v2
    # score is not comparable with an archived v1 score, so it has to be asked
    # for by name.
    "v2_strict": Profile(
        name="v2_strict", version="3.0",
        weights={"l1": 0.40, "l2": 0.20, "l3": 0.40},
        requires=("l1", "l2", "l3"),
        deficit_gain={"l1": 2.0, "l2": 1.3},
        description="对比口径：L1 缺陷按 2 倍计扣",
    ),
    "v2_strict_layout": Profile(
        name="v2_strict_layout", version="3.0",
        weights={"l1": 0.55, "l2": 0.20, "l3": 0.25},
        requires=("l1", "l2", "l3"),
        deficit_gain={"l1": 2.0},
        description="对比口径：版式层占更高份额",
    ),
    # Widens the total's range by charging CSR shortfalls five times over.
    # Because steepening amplifies both signal and run-to-run variance, read
    # small score differences cautiously when ranking producers.
    "v2_spread": Profile(
        name="v2_spread", version="3.0",
        weights={"l1": 0.45, "l2": 0.35, "l3": 0.20},
        requires=("l1", "l2", "l3"),
        deficit_gain={"l1": 5.0, "l2": 1.3},
        description=(
            "对比口径·拉开分差：CSR 缺陷按 5 倍计扣。"
            "总分极差比 v2_strict 大一倍以上，但相邻名次的差多数仍在重复运行噪声"
            "（约 3.6 分）以内，只可用于分档、不可用于判定中间名次的高低"
        ),
    ),
    # L3 on the percentage-deduction basis. The 1..5 perception mean is flattened
    # by two layers of averaging (per dimension, then per page), which left all
    # producers inside ~0.14 points of each other on the 5-point scale. The
    # deduction basis is built from the negative evidence the judge already
    # recorded (severity x scope, normalised per slide), which separates them by
    # roughly 20 points at deck level. Not in AUTO_ORDER for the same reason as
    # the other v2/v3 profiles: a score on this basis is not comparable with an
    # archived v1 score and has to be asked for by name.
    "v3_l3_deduction": Profile(
        name="v3_l3_deduction", version="1.0",
        weights={"l1": 0.40, "l2": 0.20, "l3": 0.40},
        requires=("l1", "l2", "l3"),
        l3_basis="deduction_100",
        description=(
            "对照口径：L3 改用百分制扣分（l3.deduction_100.score_100，"
            "clamp(100 - 45 x 每页净扣分, 0, 100)）；其余与 v1_with_source 一致。"
            "该口径未经人工一致性验证，且与五分制归一的历史分数不可直接比较"
        ),
    ),
}

# Preference order when auto-selecting. Richer profiles first so a run uses
# everything it actually has available.
AUTO_ORDER = ("v1_with_source", "v1_with_source_no_vlm", "default",
              "deterministic_only")


def _apply_configured_weights(profile: Profile) -> tuple[Profile, str]:
    """Overlay `configs/framework_weights.json`'s outer weights onto a profile.

    Only keys the profile already declares are overridden, and the result is
    renormalised. A weight file that names L2 must not hand a seat to a layer a
    no-source profile deliberately does not measure - that is the failure the
    profile *selector* exists to prevent, and a config file is not allowed to
    reintroduce it through the back door.
    """
    from .. import framework

    configured = framework.layer_weights()
    if not configured:
        return profile, ""
    overlaid = {k: configured.get(k, w) for k, w in profile.weights.items()}
    total = sum(overlaid.values())
    if total <= 0:
        return profile, ""
    normalised = {k: w / total for k, w in overlaid.items()}
    if all(abs(normalised[k] - profile.weights[k]) < 1e-9 for k in profile.weights):
        return profile, ""
    touched = sorted(k for k in profile.weights if k in configured)
    return replace(profile, weights=normalised), (
        f"外层权重按 configs/{framework.WEIGHTS_FILENAME} 覆盖（{'、'.join(touched)}）："
        + "、".join(f"{k} {profile.weights[k]:.2f}→{normalised[k]:.2f}"
                    for k in sorted(profile.weights))
    )


def select_profile(available: set[str],
                   requested: str | None = None) -> tuple[Profile, str]:
    """Pick a profile whose required components are all present.

    Returns (profile, reason). An explicit request wins even if components are
    missing; the caller then has to renormalise and flag it, which is loud on
    purpose.
    """
    if requested:
        prof = PROFILES.get(requested)
        if prof is None:
            raise KeyError(f"unknown scoring profile '{requested}'; "
                           f"known: {sorted(PROFILES)}")
        reason = "explicitly requested"
    else:
        for name in AUTO_ORDER:
            candidate = PROFILES[name]
            if all(c in available for c in candidate.requires):
                prof = candidate
                reason = f"auto-selected from available components {sorted(available)}"
                break
        else:
            prof, reason = PROFILES["deterministic_only"], "fallback: L1 only"

    prof, override = _apply_configured_weights(prof)
    return prof, (f"{reason}；{override}" if override else reason)


def grade_for(score_100: float | None) -> str | None:
    if score_100 is None:
        return None
    for label, floor in GRADE_BANDS:
        if score_100 >= floor:
            return label
    return "D"
