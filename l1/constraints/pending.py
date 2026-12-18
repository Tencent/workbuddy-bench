"""Checks defined in the framework but not yet implemented."""

from __future__ import annotations

from core.checks import CheckResult, checker, na

CAT = "pending"


@checker("mojibake", category=CAT, default_level="must", default_weight=2.0)
def mojibake(state: dict) -> CheckResult:
    """Detect encoding corruption separately from unavailable fonts or substituted glyphs."""
    return na("mojibake", "字符集乱码检测尚未实现")
