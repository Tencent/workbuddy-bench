"""Compute dimension scores locally from the evidence and severity levels returned by the judge."""

from __future__ import annotations


def _level_table(section: dict, key: str, field_name: str) -> dict[str, float]:
    return {str(name): float((level or {})[field_name])
            for name, level in (section.get(key) or {}).items()}


def severity_levels(cfg: dict) -> dict[str, float]:
    return _level_table(cfg.get("negative") or {}, "severity", "multiplier")


def scope_levels(cfg: dict) -> dict[str, float]:
    return _level_table(cfg.get("negative") or {}, "scope", "multiplier")


def strength_levels(cfg: dict) -> dict[str, float]:
    return _level_table(cfg.get("positive") or {}, "strength", "weight")


def _iou(a: list[int], b: list[int]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)
    return inter / union if union > 0 else 0.0


def _build_scoring_items(cfg: dict, evidence: list[dict]) -> list[dict]:
    negative = cfg.get("negative") or {}
    positive = cfg.get("positive") or {}
    severity = severity_levels(cfg)
    scope = scope_levels(cfg)
    strength = strength_levels(cfg)
    type_weights = {str(k): float(v)
                    for k, v in (negative.get("type_weights") or {}).items()}
    default_type_weight = float(negative.get("default_type_weight", 1.0))
    positive_weights = {str(k): float(v)
                        for k, v in (positive.get("code_weights") or {}).items()}
    items: list[dict] = []
    for index, entry in enumerate(evidence):
        code = entry.get("reason_code")
        polarity = entry.get("polarity")
        if polarity == "negative":
            weight = type_weights.get(code, default_type_weight)
            m_sev = severity[entry["severity"]]
            m_scope = scope[entry["scope"]]
            items.append({
                "index": index, "polarity": "negative", "reason_code": code,
                "severity": entry["severity"], "scope": entry["scope"],
                "w_type": weight, "m_severity": m_sev, "m_scope": m_scope,
                "points": round(weight * m_sev * m_scope, 6),
                "bbox": entry.get("bbox"), "counted": True,
            })
        elif polarity == "positive":
            weight = positive_weights.get(code, 1.0)
            m_strength = strength[entry["strength"]]
            items.append({
                "index": index, "polarity": "positive", "reason_code": code,
                "strength": entry["strength"], "w_pos": weight,
                "m_strength": m_strength,
                "points": round(weight * m_strength, 6), "counted": True,
            })
    return items


def _deduplicate_negatives(items: list[dict], dedup_iou: float) -> list[dict]:
    negatives = sorted((item for item in items if item["polarity"] == "negative"),
                       key=lambda item: -item["points"])
    kept: list[dict] = []
    for item in negatives:
        twin = next((other for other in kept
                     if other["reason_code"] == item["reason_code"]
                     and item["bbox"] and other["bbox"]
                     and _iou(item["bbox"], other["bbox"]) >= dedup_iou), None)
        if twin is not None:
            item["counted"] = False
            item["duplicate_of"] = twin["index"]
        else:
            kept.append(item)
    return kept


def _compute_code_totals(kept: list[dict],
                         per_code_cap: float) -> dict[str, dict]:
    code_totals: dict[str, dict] = {}
    for item in kept:
        total = code_totals.setdefault(
            str(item["reason_code"]), {"raw": 0.0, "capped": 0.0})
        total["raw"] += item["points"]
    for total in code_totals.values():
        total["raw"] = round(total["raw"], 6)
        total["capped"] = round(min(per_code_cap, total["raw"]), 6)
    return code_totals


def compute_dimension_score(cfg: dict, evidence: list[dict], *,
                            lo: float = 1.0, hi: float = 5.0
                            ) -> tuple[float, dict]:
    """Convert evidence severity into a dimension score."""
    negative = cfg.get("negative") or {}
    positive = cfg.get("positive") or {}
    per_code_cap = float(negative.get("per_code_cap", float("inf")))
    max_bonus = float(positive.get("max_bonus", hi - lo))
    dedup_iou = float(cfg.get("dedup_iou", 1.01))
    base = float(cfg.get("base_score", 3.0))

    items = _build_scoring_items(cfg, evidence)
    kept = _deduplicate_negatives(items, dedup_iou)
    code_totals = _compute_code_totals(kept, per_code_cap)
    deduction = sum(total["capped"] for total in code_totals.values())

    bonus_raw = sum(item["points"] for item in items if item["polarity"] == "positive")
    bonus = min(max_bonus, bonus_raw)

    raw_score = base + bonus - deduction
    score = round(min(float(hi), max(float(lo), raw_score)),
                  int(cfg.get("precision", 2)))
    for item in items:
        item.pop("bbox", None)
    return score, {
        "base": base,
        "bonus_raw": round(bonus_raw, 6), "bonus": round(bonus, 6),
        "deduction": round(deduction, 6),
        "code_totals": code_totals,
        "raw_score": round(raw_score, 6), "score": score,
        "items": sorted(items, key=lambda item: item["index"]),
    }
