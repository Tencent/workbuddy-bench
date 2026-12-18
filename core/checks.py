"""Checker registry and the CSR aggregation.

Judging logic lives in code; tasks contain only declarations. Adding a
constraint therefore never requires touching task data, and fixing one checker
improves every task at once.

Levels carry the severity that a weight alone cannot express:
    should  - counts toward CSR, never vetoes
    must    - counts toward CSR, does not by itself veto
    blocker - legacy priority label; counts toward CSR as a continuous
              deduction and is highlighted for repair, but never vetoes
    gate    - a framework gate. Stays out of the CSR mean exactly like `fatal`,
              but vetoes only on its own escalation rather than on any
              deduction. This is the level for a graded check whose *question*
              is pass/fail ("is this deck editable at all") while its
              *measurement* is continuous: a flat veto on one flattened cover
              page called a thirteen-page editable deck unusable.
    fatal   - forces passed=false *and* rescales the total into the failing
              band, because the deck is not usable at all. A gate is not also
              a weight: `fatal` checks stay out of the CSR mean so they cannot
              be charged twice on failure, nor dilute the rest on success.

The blocker/fatal split exists because one switch cannot carry both meanings. A
finished deck with a handful of weak-contrast labels and an untouched template
with 28 unfilled placeholders both used to trip "blocker" and both landed near
49, which told the reader nothing about which one to throw away. `fatal` is
reserved for defects that disqualify the artefact outright; everything else is
a deduction with a veto attached.

A graded checker may also promote its own failure by setting `escalate`, which
is how "3 runs are slightly under the floor" stays a deduction while "half the
deck is invisible" reaches the fatal band. Escalation is a statement about the
measured distribution, so a checker must not escalate on evidence it knows to
be thin - see `min_contrast`'s coverage guard.

`status` separates "not applicable" (drop from both numerator and denominator)
from "measured but untrustworthy" (`degraded`, e.g. a font was substituted).
Degraded checks still count, but the run reports `degraded_ratio` so a
systematically compromised environment cannot masquerade as an agent failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Literal

Level = Literal["must", "should", "blocker", "fatal", "gate"]
Status = Literal["ok", "na", "degraded", "error"]

#: Levels that veto `passed` on their own. Only `fatal` additionally rescales
#: the total without needing the checker's own escalation.
VETO_LEVELS: frozenset[str] = frozenset({"fatal"})

#: Levels held out of the CSR weighted mean. A gate answers a pass/fail
#: question, so letting it also hold continuous weight charges it twice on
#: failure and — far more often — dilutes every real defect on success.
GATE_LEVELS: frozenset[str] = frozenset({"fatal", "gate"})

CHECKERS: dict[str, Callable] = {}
CHECKER_META: dict[str, dict] = {}


@dataclass
class CheckResult:
    name: str
    passed: bool
    score: float
    weight: float = 1.0
    level: Level = "must"
    message: str = ""
    evidence: dict = field(default_factory=dict)
    status: Status = "ok"
    category: str = "other"
    #: Set by a graded checker when the measured violation is severe and
    #: widespread enough to disqualify the deck, promoting this failure to
    #: fatal treatment. `escalate_reason` records why, so the 41-point
    #: consequence is always auditable.
    escalate: bool = False
    escalate_reason: str = ""
    #: Share of the relevant population the checker was actually able to
    #: measure. None means "not applicable to this checker". A score built on
    #: 26% of the text does not mean the same thing as one built on all of it.
    coverage: float | None = None
    #: Threshold used by ``partial()``. Later rescoring (dedup / L1 judge)
    #: must re-evaluate ``passed`` against this, not against a magic 0.9999.
    pass_at: float = 1.0

    def is_fatal(self) -> bool:
        if self.passed:
            return False
        if self.level == "fatal":
            return True
        # A checker cannot promote an ordinary deduction merely by toggling a
        # flag. Escalation needs auditable evidence that content is actually
        # lost or the deck is broadly unreadable.
        evidence = self.evidence or {}
        return bool(self.escalate and (
            evidence.get("content_loss") or evidence.get("readability_loss")))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "checker": self.name,
            "category": self.category,
            "level": self.level,
            "status": self.status,
            "passed": self.passed,
            "score": round(float(self.score), 4),
            "weight": self.weight,
            "message": self.message,
            "evidence": self.evidence,
        }
        if self.coverage is not None:
            out["coverage"] = round(float(self.coverage), 4)
        if self.escalate:
            out["escalated"] = True
            out["escalate_reason"] = self.escalate_reason
        return out


def checker(name: str, category: str = "other",
            needs: tuple[str, ...] = ("state",),
            default_level: Level = "must", default_weight: float = 1.0):
    """Register a checker.

    `needs` declares data dependencies so the runner can skip or degrade a check
    instead of crashing: "state" is always available, "render" requires PNGs and
    "metrics" requires the aesthetic engine.
    """
    def deco(fn: Callable) -> Callable:
        if name in CHECKERS:
            raise ValueError(f"duplicate checker name: {name}")
        fn._checker_name = name  # type: ignore[attr-defined]
        CHECKERS[name] = fn
        CHECKER_META[name] = {
            "category": category,
            "needs": needs,
            "default_level": default_level,
            "default_weight": default_weight,
            "doc": (fn.__doc__ or "").strip(),
        }
        return fn
    return deco


def ok(name: str, message: str = "", evidence: dict | None = None,
       score: float = 1.0) -> CheckResult:
    return CheckResult(name, True, score, message=message, evidence=evidence or {})


def fail(name: str, message: str, evidence: dict | None = None,
         score: float = 0.0) -> CheckResult:
    return CheckResult(name, False, score, message=message, evidence=evidence or {})


def partial(name: str, score: float, message: str = "",
            evidence: dict | None = None, pass_at: float = 1.0) -> CheckResult:
    """A continuous result. Passing requires `score >= pass_at`.

    Continuous scores are what make CSR more informative than a pass/fail count:
    satisfying 9 of 12 sub-conditions reads as 0.75 instead of a flat failure,
    so small improvements are visible.
    """
    score = max(0.0, min(1.0, float(score)))
    return CheckResult(name, score >= pass_at, score,
                       message=message, evidence=evidence or {},
                       pass_at=float(pass_at))


def passed_after_rescore(original: CheckResult, score: float) -> bool:
    """Recompute ``passed`` after a later adjustment of ``score``.

    A graded check that already passed must stay passed: judging or
    deduplicating a small leftover deduction must not flip it to a binary
    failure. A check that failed is re-tested against its original
    ``pass_at``, not against a hard-coded 0.9999 cutoff.
    """
    if original.evidence.get("measurement_complete") is False:
        return False
    if original.passed:
        return True
    return float(score) >= float(original.pass_at)


def na(name: str, message: str = "不适用") -> CheckResult:
    return CheckResult(name, True, 0.0, message=message, status="na")


def error(name: str, message: str) -> CheckResult:
    return CheckResult(name, False, 0.0, message=message, status="error")


# --------------------------------------------------------------------------- #
# execution
# --------------------------------------------------------------------------- #

@dataclass
class Constraint:
    checker: str
    params: dict = field(default_factory=dict)
    weight: float | None = None
    level: Level | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "Constraint":
        return cls(checker=d["checker"], params=dict(d.get("params") or {}),
                   weight=d.get("weight"), level=d.get("level"))


def merge_constraints(defaults: Iterable[Constraint],
                      task: Iterable[Constraint]) -> list[Constraint]:
    """Task constraints override same-named defaults rather than adding to them.

    Scoring the same checker twice is double counting, so the registry refuses
    it outright instead of silently summing the weights.
    """
    merged: dict[str, Constraint] = {c.checker: c for c in defaults}
    for c in task:
        merged[c.checker] = c
    return list(merged.values())


def run_constraints(constraints: list[Constraint], state: dict,
                    available: set[str] | None = None,
                    metrics: dict | None = None) -> list[CheckResult]:
    available = available if available is not None else {"state"}
    results: list[CheckResult] = []

    for c in constraints:
        fn = CHECKERS.get(c.checker)
        if fn is None:
            results.append(error(c.checker, f"未知检查项“{c.checker}”"))
            continue
        meta = CHECKER_META[c.checker]
        weight = c.weight if c.weight is not None else meta["default_weight"]
        level = c.level or meta["default_level"]

        missing = [n for n in meta["needs"] if n not in available]
        if missing:
            res = na(c.checker, f"需要 {missing}，本次运行不可用")
        else:
            try:
                kwargs = dict(c.params)
                if "metrics" in meta["needs"]:
                    kwargs["metrics"] = metrics or {}
                res = fn(state, **kwargs)
            except TypeError as exc:
                res = error(c.checker, f"参数错误：{exc}")
            except (
                OSError,
                ValueError,
                LookupError,
                AttributeError,
                RuntimeError,
                ArithmeticError,
                ImportError,
            ) as exc:
                res = error(c.checker, f"{type(exc).__name__}: {exc}")

        res.name = c.checker
        res.weight = weight
        res.level = level
        res.category = meta["category"]
        results.append(res)

    return results


def _partition_measured(results: list[CheckResult]) -> tuple[list[CheckResult], list[CheckResult]]:
    counted, gates = [], []
    for r in results:
        if r.status not in ("ok", "degraded"):
            continue
        if r.level in GATE_LEVELS:
            gates.append(r)
        else:
            counted.append(r)
    return counted, gates


def _weighted_rate(subset: list[CheckResult]) -> float | None:
    if not subset:
        return None
    w = sum(r.weight for r in subset)
    return round(sum(r.weight * r.score for r in subset) / w, 4) if w else None


def _level_rate(measured: list[CheckResult], *levels: str) -> float | None:
    return _weighted_rate([r for r in measured if r.level in levels])


def _csr_by_category(counted: list[CheckResult]) -> dict[str, float]:
    by_cat: dict[str, dict] = {}
    for r in counted:
        agg = by_cat.setdefault(r.category, {"w": 0.0, "ws": 0.0})
        agg["w"] += r.weight
        agg["ws"] += r.weight * r.score
    return {k: round(v["ws"] / v["w"], 4) for k, v in by_cat.items() if v["w"]}


def _priority_and_fatal(measured: list[CheckResult]) -> tuple[list[str], list[str], list[dict]]:
    priority = [
        r.name for r in measured
        if r.level in ("blocker", "fatal", "gate") and not r.passed
    ]
    fatal = [r for r in measured if r.is_fatal()]
    escalations = [
        {"checker": r.name, "level": r.level, "reason": r.escalate_reason}
        for r in fatal if r.escalate
    ]
    return priority, [r.name for r in fatal], escalations


def _low_coverage_entries(measured: list[CheckResult]) -> list[dict]:
    return [
        {"checker": r.name, "coverage": round(r.coverage, 4)}
        for r in measured
        if r.coverage is not None and r.coverage < 0.6
    ]


def _status_counts_and_errors(results: list[CheckResult]) -> tuple[int, float, list[dict]]:
    degraded = sum(1 for r in results if r.status == "degraded")
    na_count = sum(1 for r in results if r.status == "na")
    errors = [{"checker": r.name, "message": r.message} for r in results if r.status == "error"]
    degraded_ratio = round(degraded / len(results), 4) if results else 0.0
    return na_count, degraded_ratio, errors


def compute_csr(results: list[CheckResult]) -> dict:
    """Weighted constraint satisfaction rate, the deterministic main metric.

    `fatal` checks are measured and reported but do not enter the weighted mean.
    They already act through the gate, which rescales the whole total; letting
    them also hold continuous weight makes them count twice on failure and, far
    more often, dilute everyone else on success. Measured over 26 decks,
    `editable_ratio` alone held 16% of the weight while scoring 1.000 on every
    single one - pure denominator with no discriminating power, shrinking what
    a real readability or geometry defect is worth by about a fifth.
    """
    counted, gates = _partition_measured(results)
    # Gate checks are excluded from the mean but must still be able to fire, so
    # every downstream list is built from the full measured set.
    measured = counted + gates
    blockers_hit, fatals_hit, escalations = _priority_and_fatal(measured)
    na_count, degraded_ratio, errors = _status_counts_and_errors(results)

    return {
        "csr": _weighted_rate(counted),
        "csr_by_category": _csr_by_category(counted),
        "must_satisfied_rate": _level_rate(measured, "must"),
        "should_satisfied_rate": _level_rate(measured, "should"),
        "blocker_satisfied_rate": _level_rate(measured, "blocker", "fatal", "gate"),
        "blockers_hit": blockers_hit,
        "fatals_hit": fatals_hit,
        "escalations": escalations,
        "low_coverage": _low_coverage_entries(measured),
        "constraints_counted": len(counted),
        "constraints_gated": [r.name for r in gates],
        "constraints_na": na_count,
        "degraded_ratio": degraded_ratio,
        "errors": errors,
    }
