"""Metric results expose score and status to aggregators and evidence to reports."""
from __future__ import annotations

from typing import Any


def complete(score: float, **evidence: Any) -> dict[str, Any]:
    return {"score": float(score), "status": "complete", "evidence": dict(evidence)}


def invalid(**evidence: Any) -> dict[str, Any]:
    return {"score": None, "status": "invalid", "evidence": dict(evidence)}
