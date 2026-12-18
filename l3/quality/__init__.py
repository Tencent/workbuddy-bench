"""L3 subjective quality: how the rendered deck looks to a viewer.

The judge scores rendered images. Human alignment is recorded separately
from the configured layer weights and does not change them. The default
rubric is `l3/rubrics/rubric_v6_1_whitespace.yaml`.
"""

from __future__ import annotations

from .degrade import DEGRADATIONS, apply_degradation, build_suite
from .judge import L3_VERSION, L3Result, run_l3
from .rubric import Rubric, RubricError, load_rubric
from .validate import ValidationReport, validate_l3

__all__ = [
    "run_l3", "L3Result", "L3_VERSION",
    "load_rubric", "Rubric", "RubricError",
    "DEGRADATIONS", "apply_degradation", "build_suite",
    "validate_l3", "ValidationReport",
]
