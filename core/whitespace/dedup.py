"""Group repeated whitespace evidence without discarding its measured footprint.

The representative is a display/issue identity, not a replacement for the
source regions used by area scoring. Keep those regions and their individual
confidences so deduplication cannot change the verified union or exemptions.
"""
from __future__ import annotations

import copy
import math

from .schema import CONFIG, area, duplicate_region

VERSION = "whitespace-region-dedup-1"


def source_defects(defects):
    """Expand our own groups; ordinary detector records pass through unchanged."""
    for defect in defects or []:
        if defect.get("dedup_version") == VERSION and defect.get("source_defects"):
            yield from source_defects(defect["source_defects"])
        else:
            yield defect


def _number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _compatible(a, b):
    # Explicitly different pages, reasons or containers are independent issues.
    for key in ("slide", "page_no", "type", "reason_code", "container_id"):
        if a.get(key) != b.get(key):
            return False
    return duplicate_region(a["bbox"], b["bbox"], CONFIG)


def deduplicate_defects(defects):
    """Return canonical findings and an index-based audit (never mutate input).

    Tight boxes are grouped first. A broad box that bridges independent groups
    is left ambiguous instead of swallowing both. Complete-link matching avoids
    transitive chains joining distinct regions. Within a group prefer verified
    empty share, then confidence, then the tighter box, with deterministic ties.
    """
    raw = list(source_defects(defects))
    groups = []
    for index in sorted(range(len(raw)), key=lambda i: (area(raw[i]["bbox"]),
                                                       tuple(raw[i]["bbox"]), i)):
        matches = [g for g in groups if all(_compatible(raw[index], raw[j]) for j in g)]
        if len(matches) == 1:
            matches[0].append(index)
        else:
            groups.append([index])
    groups.sort(key=min)
    active, audit = [], []
    for group in groups:
        representative = min(group, key=lambda i: (
            -_number(raw[i].get("verified_empty")),
            -_number(raw[i].get("confidence")), area(raw[i]["bbox"]),
            tuple(raw[i]["bbox"]), i))
        item = copy.deepcopy(raw[representative])
        if len(group) > 1:
            item["dedup_version"] = VERSION
            item["source_defects"] = [copy.deepcopy(raw[i]) for i in sorted(group)]
        active.append(item)
        audit.append({"representative_index": representative, "source_indices": sorted(group)})
    return active, {"version": VERSION, "input_count": len(raw),
                    "output_count": len(active), "suppressed_count": len(raw)-len(active),
                    "groups": audit}
