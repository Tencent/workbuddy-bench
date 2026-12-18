"""L1 deterministic constraints.

Importing this package registers every checker, which is what makes name-based
lookup from task declarations work.
"""

from core.checks import (
    CHECKER_META,
    CHECKERS,
    CheckResult,
    Constraint,
    checker,
    compute_csr,
    merge_constraints,
    run_constraints,
)
from core.whitespace import measurement as whitespace
from . import (  # noqa: F401
    antigaming,
    content,
    geometry,
    image_quality,
    layout_health,
    pending,
    structure,
    style,
    typography,
    visual_craft,
)
from .defaults import (
    DEFAULT_CONSTRAINTS,
    SIGNAL_CONSTRAINTS,
    default_checker_names,
    default_constraints,
    signal_constraints,
)
from .dedup import deduplicate_l1_deductions
from .per_slide import SLIDE_LOCAL_CHECKERS, per_slide_report

__all__ = [
    "CHECKERS", "CHECKER_META", "CheckResult", "Constraint", "checker",
    "compute_csr", "default_checker_names", "default_constraints",
    "DEFAULT_CONSTRAINTS", "deduplicate_l1_deductions", "merge_constraints",
    "per_slide_report", "run_constraints", "signal_constraints",
    "SIGNAL_CONSTRAINTS", "SLIDE_LOCAL_CHECKERS",
]
