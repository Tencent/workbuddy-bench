"""Rubric loading and validation.

Validation is strict and happens at load. A rubric whose weights do not sum to 1
or whose dimension ids collide produces scores that look fine and mean something
other than what the author intended, and the only place to catch that is before
the first model call.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

import yaml

DEFAULT_RUBRIC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "rubrics", "rubric_v6_1_whitespace.yaml")

PER_SLIDE = "per_slide"
WHOLE_DECK = "whole_deck"


class RubricError(ValueError):
    """A rubric that cannot be trusted to produce meaningful scores."""


@dataclass
class Dimension:
    id: str
    weight: float
    criteria: str
    granularity: str = PER_SLIDE
    bands: dict[int, str] = field(default_factory=dict)
    note: str = ""
    anchors: dict[int, str] = field(default_factory=dict)
    # Excluded from `passed` regardless of score. Used for dimensions whose
    # agreement with human judgement is too weak to gate on.
    advisory: bool = False
    name: str = ""
    excludes: str = ""
    reason_codes: tuple[str, ...] = ()
    defect_checklist: tuple[str, ...] = ()


@dataclass
class Rubric:
    version: str
    scale: tuple[int, int]
    dimensions: list[Dimension]
    inject_metrics: bool = False
    required_fields: tuple[str, ...] = ("score", "rationale", "evidence_slide_indices")
    rationale_min_chars: int = 30
    path: str = ""
    protocol: str = "legacy"
    config: dict = field(default_factory=dict, repr=False)
    source_hash: str = ""

    @property
    def lo(self) -> int:
        return self.scale[0]

    @property
    def hi(self) -> int:
        return self.scale[1]

    @property
    def step(self) -> float:
        """Return the score increment."""
        raw = (self.config.get("score_scale") or {}).get("step")
        return 1.0 if raw is None else float(raw)

    def positive_evidence_ceiling(self, positive_count: int) -> float:
        """Return the score ceiling for positive evidence."""
        table = self.positive_evidence_ceilings
        if not table:
            return 5.0 if positive_count >= 2 else (
                4.0 if positive_count >= 1 else 3.0)
        applicable = [count for count in table if count <= positive_count]
        if not applicable:
            return float(self.lo)
        return table[max(applicable)]

    @property
    def positive_evidence_ceilings(self) -> dict[int, float]:
        raw = (self.config.get("score_scale") or {}).get(
            "positive_evidence_ceilings") or {}
        return {int(key): float(value) for key, value in raw.items()}

    @property
    def defect_scoring(self) -> dict:
        """Return defect scoring settings."""
        cfg = self.config.get("defect_scoring") or {}
        return cfg if cfg.get("enabled") else {}

    @property
    def deduction_scoring(self) -> dict:
        """Return deduction settings."""
        cfg = self.config.get("deduction_scoring") or {}
        return cfg if cfg.get("enabled") else {}

    def defect_ceiling(self, severities: list[str]) -> float | None:
        """Return the score ceiling imposed by defects."""
        cfg = self.defect_scoring
        if not cfg or not severities:
            return None
        levels = {name: float(level["ceiling"])
                  for name, level in cfg["levels"].items()}
        ceiling = min(levels[name] for name in severities)
        for rule in cfg.get("escalation") or []:
            threshold = levels[rule["severity"]]
            count = sum(levels[name] <= threshold for name in severities)
            if count >= int(rule["min_count"]):
                ceiling = min(ceiling, float(rule["ceiling"]))
        return ceiling

    def by_id(self, dim_id: str) -> Dimension | None:
        return next((d for d in self.dimensions if d.id == dim_id), None)

    def per_slide(self) -> list[Dimension]:
        return [d for d in self.dimensions if d.granularity == PER_SLIDE]

    def whole_deck(self) -> list[Dimension]:
        return [d for d in self.dimensions if d.granularity == WHOLE_DECK]

    def fingerprint(self) -> str:
        """Identifies the rubric for cache keys and for `result.json`."""
        if self.protocol != "legacy":
            return f"{self.version}|{self.protocol}|{self.source_hash}"
        parts = [self.version, str(self.inject_metrics)]
        parts += [f"{d.id}:{d.weight}:{len(d.criteria)}" for d in self.dimensions]
        return "|".join(parts)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "scale": list(self.scale),
            "inject_metrics": self.inject_metrics,
            "rationale_min_chars": self.rationale_min_chars,
            "protocol": self.protocol,
            "dimensions": [{"id": d.id, "weight": d.weight,
                            "granularity": d.granularity,
                            "advisory": d.advisory,
                            "anchors": len(d.anchors)}
                           for d in self.dimensions],
            "path": self.path,
        }

    @property
    def role_profiled(self) -> bool:
        return self.protocol.startswith("role_profiled")

    @property
    def anchor_gated_v32(self) -> bool:
        return self.protocol == "role_profiled_v32"


def _bands(raw: dict, dim_id: str, scale: tuple[int, int]) -> dict[int, str]:
    bands: dict[int, str] = {}
    for key, value in (raw.get("bands") or {}).items():
        try:
            band = int(key)
        except (TypeError, ValueError):
            raise RubricError(f"维度 {dim_id} 的 band 键必须是整数: {key}") from None
        if not scale[0] <= band <= scale[1]:
            raise RubricError(f"维度 {dim_id} 的 band {band} 超出 scale {scale}")
        bands[band] = str(value)
    return bands


def _require_unit_weights(label: str, weights: dict, expected: set[str]) -> None:
    actual = set(weights)
    if actual != expected:
        raise RubricError(
            f"{label} 的维度集合不完整: missing={sorted(expected - actual)}, "
            f"extra={sorted(actual - expected)}")
    try:
        total = sum(float(value) for value in weights.values())
    except (TypeError, ValueError):
        raise RubricError(f"{label} 含非数值权重") from None
    if abs(total - 1.0) > 1e-6:
        raise RubricError(f"{label} 权重之和必须为 1.0，实际 {total:.6f}")


def _validate_holistic_scalars(cfg: dict) -> None:
    for key in ("blend_weight", "max_downward_delta", "max_upward_delta"):
        try:
            value = float(cfg[key])
        except (KeyError, TypeError, ValueError):
            raise RubricError(
                f"aggregation.per_slide.holistic_adjudication.{key} "
                "必须是数值") from None
        if key == "blend_weight" and not 0.0 <= value <= 1.0:
            raise RubricError("holistic_adjudication.blend_weight 必须在 [0,1]")
        if key != "blend_weight" and value < 0.0:
            raise RubricError(f"holistic_adjudication.{key} 不得为负数")


def _validate_holistic_fields(cfg: dict) -> dict:
    fields = cfg.get("fields") or {}
    required_fields = {
        "severity", "impact_scope", "core_task_impact", "compensability"}
    if set(fields) != required_fields:
        raise RubricError(
            "holistic_adjudication.fields 必须完整定义 "
            f"{sorted(required_fields)}")
    for field_name, values in fields.items():
        if (not isinstance(values, list) or not values
                or len({str(value) for value in values}) != len(values)):
            raise RubricError(
                f"holistic_adjudication.fields.{field_name} "
                "必须是无重复的非空数组")
    return fields


def _validate_holistic_clauses(severity: str, rule: dict,
                               fields: dict) -> None:
    for clause in ("require", "require_any"):
        for field_name, accepted in (rule.get(clause) or {}).items():
            if field_name not in fields:
                raise RubricError(
                    f"holistic_adjudication.{severity}.{clause} "
                    f"含未知字段 {field_name}")
            accepted_values = (
                accepted if isinstance(accepted, list) else [accepted]
            )
            invalid = (
                {str(value) for value in accepted_values}
                - {str(value) for value in fields[field_name]}
            )
            if invalid:
                raise RubricError(
                    f"holistic_adjudication.{severity}.{clause}."
                    f"{field_name} 含非法值 {sorted(invalid)}")


def _validate_holistic_adjudication(raw: dict) -> None:
    cfg = ((((raw.get("aggregation") or {}).get("per_slide") or {})
            .get("holistic_adjudication")) or {})
    if not cfg or not bool(cfg.get("enabled", False)):
        return
    _validate_holistic_scalars(cfg)
    fields = _validate_holistic_fields(cfg)
    severity_values = {str(value) for value in fields["severity"]}
    score_cfg = raw.get("score_scale") or {}
    lo = float(score_cfg.get("min", 1))
    hi = float(score_cfg.get("max", 5))
    for severity, rule in (cfg.get("severity_rules") or {}).items():
        if severity not in severity_values:
            raise RubricError(
                f"holistic_adjudication.severity_rules 含非法严重度 {severity}")
        try:
            ceiling = float(rule["slide_score_max"])
        except (KeyError, TypeError, ValueError):
            raise RubricError(
                f"holistic_adjudication.severity_rules.{severity} "
                "缺少数值 slide_score_max") from None
        if not lo <= ceiling <= hi:
            raise RubricError(
                f"holistic_adjudication.severity_rules.{severity} "
                "slide_score_max 超出评分范围")
        _validate_holistic_clauses(severity, rule, fields)


def _validate_score_scale(score_cfg: dict, scale: tuple[int, int]) -> None:
    if "step" in score_cfg:
        try:
            step = float(score_cfg["step"])
        except (TypeError, ValueError):
            raise RubricError("score_scale.step 必须是数值") from None
        if step <= 0:
            raise RubricError(f"score_scale.step 必须为正数，实际 {step}")
        span = scale[1] - scale[0]
        if abs(round(span / step) - span / step) > 1e-9:
            raise RubricError(
                f"score_scale.step={step} 无法整除量程 {scale}")

    table = score_cfg.get("positive_evidence_ceilings")
    if table is None:
        return
    if not isinstance(table, dict) or not table:
        raise RubricError("score_scale.positive_evidence_ceilings 必须是非空映射")
    parsed: dict[int, float] = {}
    for key, value in table.items():
        try:
            count, ceiling = int(key), float(value)
        except (TypeError, ValueError):
            raise RubricError(
                "score_scale.positive_evidence_ceilings 的键必须是证据条数、"
                f"值必须是分数，实际 {key!r}: {value!r}") from None
        if count < 0:
            raise RubricError(
                f"score_scale.positive_evidence_ceilings 含负的证据条数 {count}")
        if not scale[0] <= ceiling <= scale[1]:
            raise RubricError(
                f"score_scale.positive_evidence_ceilings[{count}]={ceiling} "
                f"超出量程 {scale}")
        parsed[count] = ceiling
    if 0 not in parsed:
        raise RubricError(
            "score_scale.positive_evidence_ceilings 必须定义 0 条正向证据的天花板")
    ordered = [parsed[count] for count in sorted(parsed)]
    if ordered != sorted(ordered):
        raise RubricError(
            "score_scale.positive_evidence_ceilings 必须随证据条数单调不减")


def _validate_defect_scoring(cfg: dict, scale: tuple[int, int]) -> None:
    if not cfg or not cfg.get("enabled"):
        return
    levels = cfg.get("levels") or {}
    if not isinstance(levels, dict) or not levels:
        raise RubricError("defect_scoring.levels 必须是非空映射")
    for name, level in levels.items():
        try:
            ceiling = float((level or {})["ceiling"])
        except (KeyError, TypeError, ValueError):
            raise RubricError(
                f"defect_scoring.levels.{name} 缺少数值 ceiling") from None
        if not scale[0] <= ceiling <= scale[1]:
            raise RubricError(
                f"defect_scoring.levels.{name}.ceiling={ceiling} 超出量程 {scale}")
    if str(cfg.get("default_severity")) not in levels:
        raise RubricError("defect_scoring.default_severity 必须是 levels 中的一项")
    for rule in cfg.get("escalation") or []:
        if str(rule.get("severity")) not in levels:
            raise RubricError(
                f"defect_scoring.escalation 含未知严重度 {rule.get('severity')}")
        try:
            int(rule["min_count"])
            float(rule["ceiling"])
        except (KeyError, TypeError, ValueError):
            raise RubricError(
                "defect_scoring.escalation 每条必须有 min_count 与 ceiling") from None


def _validate_deduction_level_group(cfg: dict, section: str, key: str,
                                    field_name: str) -> None:
    levels = (cfg.get(section) or {}).get(key) or {}
    if not isinstance(levels, dict) or not levels:
        raise RubricError(f"deduction_scoring.{section}.{key} 必须是非空映射")
    for name, level in levels.items():
        try:
            value = float((level or {})[field_name])
        except (KeyError, TypeError, ValueError):
            raise RubricError(
                f"deduction_scoring.{section}.{key}.{name} 缺少数值 "
                f"{field_name}") from None
        if value <= 0:
            raise RubricError(
                f"deduction_scoring.{section}.{key}.{name}.{field_name} 必须为正数")
        if not str((level or {}).get("meaning") or "").strip():
            raise RubricError(
                f"deduction_scoring.{section}.{key}.{name} 缺少 meaning")
    default_key = {
        "severity": "default_severity",
        "scope": "default_scope",
        "strength": "default_strength",
    }[key]
    if str((cfg.get(section) or {}).get(default_key)) not in levels:
        raise RubricError(
            f"deduction_scoring.{section}.{default_key} 必须是 {key} 中的一项")


def _validate_deduction_weight_table(cfg: dict, section: str, key: str,
                                     owner_by_code: dict[str, str]) -> None:
    table = (cfg.get(section) or {}).get(key) or {}
    unknown = sorted(
        str(code) for code in table if str(code) not in owner_by_code
    )
    if unknown:
        raise RubricError(
            f"deduction_scoring.{section}.{key} 含未登记的 reason_code {unknown}")
    for code, value in table.items():
        try:
            if float(value) < 0:
                raise ValueError
        except (TypeError, ValueError):
            raise RubricError(
                f"deduction_scoring.{section}.{key}.{code} 必须是非负数") from None


def _validate_deduction_scoring(cfg: dict, scale: tuple[int, int],
                                owner_by_code: dict[str, str]) -> None:
    if not cfg or not cfg.get("enabled"):
        return
    try:
        base = float(cfg["base_score"])
    except (KeyError, TypeError, ValueError):
        raise RubricError("deduction_scoring.base_score 必须是数值") from None
    if not scale[0] <= base <= scale[1]:
        raise RubricError(f"deduction_scoring.base_score={base} 超出量程 {scale}")
    for section, key, field_name in (("negative", "severity", "multiplier"),
                                     ("negative", "scope", "multiplier"),
                                     ("positive", "strength", "weight")):
        _validate_deduction_level_group(cfg, section, key, field_name)
    for section, key in (("negative", "type_weights"), ("positive", "code_weights")):
        _validate_deduction_weight_table(cfg, section, key, owner_by_code)
    for key in ("per_code_cap", "default_type_weight"):
        value = (cfg.get("negative") or {}).get(key)
        if value is not None and float(value) <= 0:
            raise RubricError(f"deduction_scoring.negative.{key} 必须为正数")
    if int(cfg.get("max_evidence", 6)) < 1:
        raise RubricError("deduction_scoring.max_evidence 至少为 1")


def _validate_non_compensatory(cfg: dict, slide_ids: set[str],
                               deck_ids: set[str]) -> None:
    if not cfg or not cfg.get("enabled"):
        return
    unknown = (set(cfg.get("gated_dimensions") or []) - slide_ids) | (
        set(cfg.get("gated_deck_dimensions") or []) - deck_ids)
    if unknown:
        raise RubricError(
            f"aggregation.non_compensatory 含未知维度 {sorted(unknown)}")
    for key in ("tail_fraction", "mean_weight", "tail_weight", "slack"):
        try:
            float(cfg[key])
        except (KeyError, TypeError, ValueError):
            raise RubricError(
                f"aggregation.non_compensatory.{key} 必须是数值") from None
    if not 0.0 < float(cfg["tail_fraction"]) <= 1.0:
        raise RubricError("aggregation.non_compensatory.tail_fraction 必须在 (0,1]")
    if abs(float(cfg["mean_weight"]) + float(cfg["tail_weight"]) - 1.0) > 1e-6:
        raise RubricError(
            "aggregation.non_compensatory 的 mean_weight + tail_weight 必须为 1")


def _collect_metric_ownership(ownership: dict) -> dict[str, str]:
    owner_by_code: dict[str, str] = {}
    for owner, codes in ownership.items():
        for code in codes or []:
            code_str = str(code)
            if code_str in owner_by_code:
                raise RubricError(
                    f"reason_code {code_str} 被 "
                    f"{owner_by_code[code_str]} 和 {owner} 重复拥有")
            owner_by_code[code_str] = str(owner)
    return owner_by_code


def _load_role_profiled_dimensions(raw: dict, scale: tuple[int, int],
                                   ownership: dict) -> list[Dimension]:
    dims: list[Dimension] = []
    seen: set[str] = set()
    expected_bands = set(range(scale[0], scale[1] + 1))
    for granularity, section in ((PER_SLIDE, "slide_dimensions"),
                                 (WHOLE_DECK, "deck_dimensions")):
        entries = raw.get(section) or {}
        if not isinstance(entries, dict) or not entries:
            raise RubricError(f"{section} 不能为空")
        for raw_id, entry in entries.items():
            dim_id = str(raw_id)
            if dim_id in seen:
                raise RubricError(f"维度 id 重复: {dim_id}")
            seen.add(dim_id)
            definition = str(entry.get("definition") or "").strip()
            if not definition:
                raise RubricError(f"维度 {dim_id} 缺少 definition")
            bands = _bands(entry, dim_id, scale)
            if set(bands) != expected_bands:
                raise RubricError(
                    f"维度 {dim_id} 必须完整定义 {sorted(expected_bands)} 档，"
                    f"实际 {sorted(bands)}")
            dims.append(Dimension(
                id=dim_id, weight=0.0, criteria=definition,
                granularity=granularity, bands=bands,
                name=str(entry.get("name") or dim_id),
                excludes=str(entry.get("excludes") or ""),
                reason_codes=tuple(str(code) for code in ownership.get(dim_id) or []),
                defect_checklist=tuple(
                    str(item) for item in entry.get("defect_checklist") or []),
            ))
    return dims


def _validate_role_and_overall_profiles(raw: dict, slide_ids: set[str],
                                        deck_ids: set[str]) -> None:
    roles = set((raw.get("page_roles") or {}).keys())
    profiles = raw.get("page_role_profiles") or {}
    if not roles or set(profiles) != roles:
        raise RubricError("page_roles 与 page_role_profiles 必须一一对应")
    for role, profile in profiles.items():
        _require_unit_weights(
            f"page_role_profiles.{role}", profile.get("weights") or {}, slide_ids)

    overall_profiles = ((raw.get("aggregation") or {})
                        .get("overall_profiles") or {})
    expected_overall = {"slide_quality", *deck_ids}
    if not overall_profiles:
        raise RubricError("aggregation.overall_profiles 不能为空")
    for name, profile in overall_profiles.items():
        _require_unit_weights(
            f"aggregation.overall_profiles.{name}",
            profile.get("weights") or {}, expected_overall)


def _validate_role_profiled_scoring_blocks(raw: dict, scale: tuple[int, int],
                                           owner_by_code: dict[str, str],
                                           slide_ids: set[str],
                                           deck_ids: set[str]) -> None:
    _validate_holistic_adjudication(raw)
    defect_cfg = raw.get("defect_scoring") or {}
    _validate_defect_scoring(defect_cfg, scale)
    deduction = raw.get("deduction_scoring") or {}
    if deduction.get("enabled") and defect_cfg.get("enabled"):
        raise RubricError("deduction_scoring 不能与 defect_scoring 同时启用")
    _validate_deduction_scoring(deduction, scale, owner_by_code)
    defect_pass = raw.get("defect_pass") or {}
    if defect_pass.get("enabled"):
        if not defect_cfg.get("enabled"):
            raise RubricError("defect_pass 需要同时启用 defect_scoring")
        pass_dims = defect_pass.get("dimensions") or []
        unknown = set(pass_dims) - slide_ids
        if unknown or not pass_dims:
            raise RubricError(
                f"defect_pass.dimensions 必须是非空的单页维度列表，未知 {sorted(unknown)}")
    _validate_non_compensatory(
        ((raw.get("aggregation") or {}).get("non_compensatory")) or {},
        slide_ids, deck_ids)


def _load_role_profiled(raw: dict, path: str, source_hash: str) -> Rubric:
    score_cfg = raw.get("score_scale") or {}
    scale = (int(score_cfg.get("min", 1)), int(score_cfg.get("max", 5)))
    if scale[0] >= scale[1]:
        raise RubricError(f"score_scale 必须满足 min < max，实际: {scale}")
    _validate_score_scale(score_cfg, scale)

    ownership = raw.get("metric_ownership") or {}
    owner_by_code = _collect_metric_ownership(ownership)
    dims = _load_role_profiled_dimensions(raw, scale, ownership)

    slide_ids = {d.id for d in dims if d.granularity == PER_SLIDE}
    deck_ids = {d.id for d in dims if d.granularity == WHOLE_DECK}
    _validate_role_and_overall_profiles(raw, slide_ids, deck_ids)
    _validate_role_profiled_scoring_blocks(
        raw, scale, owner_by_code, slide_ids, deck_ids)

    contract = raw.get("output_contract") or {}
    rationale_cfg = contract.get("rationale_chars") or {}
    version = str(raw.get("version") or "0")
    return Rubric(
        version=version, scale=scale, dimensions=dims,
        inject_metrics=bool((raw.get("l1_context") or {}).get(
            "inject_metric_values", False)),
        required_fields=tuple(contract.get("dimension_result_required") or ()),
        rationale_min_chars=int(rationale_cfg.get("min", 20)),
        path=os.path.abspath(path),
        protocol="role_profiled_v32" if version.startswith("3.2") else "role_profiled",
        config=raw, source_hash=source_hash,
    )


def _apply_configured_weights(raw: dict) -> list[str]:
    """Overlay `configs/framework_weights.json`'s L3 dimension weights on a rubric.

    A single weight per dimension is applied to *every* page role, replacing the
    role-specific profile. That is a real loss of expressiveness - the rubric's
    own profiles let a data page value visual encoding more than a cover does -
    so it happens only for dimensions the file actually names, and the rest of
    each role's profile keeps its declared proportions.

    Runs before validation, because `_require_unit_weights` demands profiles sum
    to 1 and an externally supplied set almost never will. Renormalising here
    means the file can be written in whatever units are natural (3.0, 1.5, …)
    rather than in shares that have to be recomputed by hand on every edit.
    """
    from core import framework

    configured = {dim.id: framework.weight_of(dim.id)
                  for dim in framework.of_layer("l3")}
    configured = {k: v for k, v in configured.items() if v is not None}
    if not configured:
        return []

    notes: list[str] = []
    profiles = raw.get("page_role_profiles") or {}
    for role, profile in profiles.items():
        weights = profile.get("weights") or {}
        touched = [k for k in weights if k in configured]
        if not touched:
            continue
        merged = {k: (configured[k] if k in configured else float(v))
                  for k, v in weights.items()}
        total = sum(merged.values())
        if total <= 0:
            raise RubricError(
                f"page_role_profiles.{role} 的配置权重之和为 {total}，无法归一化")
        profile["weights"] = {k: v / total for k, v in merged.items()}
        notes.append(role)
    if notes:
        raw["_configured_weight_roles"] = sorted(notes)
        raw["_configured_weight_dimensions"] = sorted(
            set(configured) & {k for p in profiles.values()
                               for k in (p.get("weights") or {})})
    return notes


def _load_dimension_anchors(anchors_cfg: dict, dim_id: str,
                            anchor_dir: str) -> dict[int, str]:
    anchors: dict[int, str] = {}
    for band, fname in (anchors_cfg.get(dim_id) or {}).items():
        fname_str = str(fname)
        full = fname_str if os.path.isabs(fname_str) else os.path.join(anchor_dir, fname_str)
        if not os.path.isfile(full):
            raise RubricError(
                f"维度 {dim_id} band {band} 的锚点图不存在: {full}")
        anchors[int(band)] = full
    return anchors


def _load_legacy_dimension(entry: dict, seen: set[str],
                           scale_tuple: tuple[int, int],
                           anchors_cfg: dict, anchor_dir: str) -> Dimension:
    dim_id = str(entry.get("id") or "").strip()
    if not dim_id:
        raise RubricError("存在没有 id 的维度")
    if dim_id in seen:
        raise RubricError(f"维度 id 重复: {dim_id}")
    seen.add(dim_id)

    gran = entry.get("granularity", PER_SLIDE)
    if gran not in (PER_SLIDE, WHOLE_DECK):
        raise RubricError(f"维度 {dim_id} 的 granularity 非法: {gran}")

    bands = _bands(entry, dim_id, scale_tuple)
    anchors = _load_dimension_anchors(anchors_cfg, dim_id, anchor_dir)
    criteria = str(entry.get("criteria") or "").strip()
    if not criteria:
        raise RubricError(f"维度 {dim_id} 缺少 criteria")

    note = str(entry.get("note") or "")
    return Dimension(
        id=dim_id, weight=float(entry.get("weight", 0.0)), criteria=criteria,
        granularity=gran, bands=bands, note=note, anchors=anchors,
        # A dimension whose own note says it disagrees with humans should not
        # be able to fail a deck. Declaring that in the rubric rather than
        # hardcoding the id keeps the policy where the reasoning is.
        advisory=bool(entry.get("advisory", "不进 passed" in note)),
    )


def _load_legacy_rubric(raw: dict, path: str, source_hash: str) -> Rubric:
    scale = raw.get("scale") or [1, 5]
    if not (isinstance(scale, (list, tuple)) and len(scale) == 2
            and scale[0] < scale[1]):
        raise RubricError(f"scale 必须是 [lo, hi] 且 lo < hi，实际: {scale}")

    scale_tuple = (int(scale[0]), int(scale[1]))
    contract = raw.get("output_contract") or {}
    anchors_cfg = raw.get("anchors") or {}
    anchor_dir = anchors_cfg.get("dir") or "anchors"
    if not os.path.isabs(anchor_dir):
        anchor_dir = os.path.join(os.path.dirname(os.path.abspath(path)), anchor_dir)

    seen: set[str] = set()
    dims = [
        _load_legacy_dimension(entry, seen, scale_tuple, anchors_cfg, anchor_dir)
        for entry in (raw.get("dimensions") or [])
    ]
    if not dims:
        raise RubricError("rubric 中没有任何维度")

    total = sum(d.weight for d in dims)
    if abs(total - 1.0) > 1e-6:
        raise RubricError(
            f"维度权重之和必须为 1.0，实际 {total:.4f}: "
            f"{{{', '.join(f'{d.id}={d.weight}' for d in dims)}}}")

    return Rubric(
        version=str(raw.get("version") or "0"),
        scale=scale_tuple,
        dimensions=dims,
        inject_metrics=bool(raw.get("inject_metrics", False)),
        required_fields=tuple(contract.get("required")
                              or ("score", "rationale", "evidence_slide_indices")),
        rationale_min_chars=int(contract.get("rationale_min_chars", 30)),
        path=os.path.abspath(path), source_hash=source_hash,
    )


def load_rubric(path: str | None = None) -> Rubric:
    path = path or DEFAULT_RUBRIC
    if not os.path.isfile(path):
        raise RubricError(f"rubric 文件不存在: {path}")
    with open(path, "rb") as fh:
        source = fh.read()
    source_hash = hashlib.sha256(source).hexdigest()[:16]
    raw = yaml.safe_load(source.decode("utf-8")) or {}

    if raw.get("slide_dimensions") or raw.get("page_role_profiles"):
        _apply_configured_weights(raw)
        return _load_role_profiled(raw, path, source_hash)

    return _load_legacy_rubric(raw, path, source_hash)
