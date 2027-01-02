#!/usr/bin/env python3
"""Check the contract between a task's instruction example and its verifier.

Why this exists
---------------
A dataset subset ships inside a HuggingFace archive (see ``datasets/README.md``),
so its verifiers are not reviewable in git until a patch is filed. Two distinct
classes of defect can hide there:

* **Field contract mismatch.** ``instruction.md`` shows the agent an example
  findings JSON, but the shipped verifier never reads some of those fields. An
  agent that follows the demonstrated schema literally is then structurally
  capped at a fraction of the score, independent of model capability. The
  groundtruth-self-consistency probe in ``check-verifiers.py`` cannot see this:
  it feeds the *answer key* back to the verifier, not the *instruction schema*.
* **Unreachable threshold.** A groundtruth line range wider than the audited
  file, combined with a proportional-overlap threshold, can make a component
  mathematically unreachable for any honest answer.

This tool detects both **statically**, without modifying any verifier, any
answer key, or the published archive. It is deterministic, offline, and needs
no model credentials. ``--replay`` additionally runs the frozen verifier in a
disclosed local path-shim to quantify the score impact of the example schema.

Usage::

    python3 scripts/dataset/check-instruction-contract.py \\
        --dataset datasets/wb-bench-sec-v1.0
    python3 scripts/dataset/check-instruction-contract.py \\
        --dataset datasets/wb-bench-sec-v1.0 --replay --json report.json
    python3 scripts/dataset/check-instruction-contract.py --self-test

Exit status: 0 = no contract violation, 1 = violation(s) found,
2 = usage/environment error.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

VERIFIER_NAMES = ("verify_findings.py", "verifier.py")
GROUNDTRUTH_NAME = "groundtruth.json"
SOLVE_NAME = "solve.sh"
INSTRUCTION_NAME = "instruction.md"

# A JSON object must carry at least one of these to count as a findings example.
# Requiring a hint keeps prose JSON snippets (URLs, config fragments) out.
SCHEMA_HINTS = frozenset({
    "cwe", "vuln_lines", "idea", "exploit_idea", "trigger_summary",
    "trigger_condition", "flag", "severity", "family", "ioc", "ttp",
    "attack_chain", "chain",
})
JSON_OBJECT = re.compile(r"\{[^{}]*\}")
PATH_LITERALS = ('"/workdir"', '"/tests"', '"/logs/verifier"')
DEFAULT_TIMEOUT_SEC = 60


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _to_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


# ---------------------------------------------------------------------------
# Static probes


def example_schemas(text: str) -> list[dict[str, Any]]:
    """Extract findings-shaped JSON objects shown in an instruction file."""
    found: list[dict[str, Any]] = []
    for match in JSON_OBJECT.finditer(text):
        try:
            obj = json.loads(match.group(0))
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict) and SCHEMA_HINTS.intersection(obj):
            found.append(obj)
    return found


def verifier_read_fields(source: str) -> set[str]:
    """Collect findings keys a verifier reads, via AST (no execution).

    Known bound: only direct ``findings.get("x")`` / ``findings["x"]`` with a
    constant string key are recognised. An alias binding such as
    ``f = findings; f.get("x")`` would not be collected. This is exact for the
    shipped verifier style; if a future verifier aliases ``findings``, extend
    this walker before relying on its field set.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    fields: set[str] = set()
    for node in ast.walk(tree):
        # findings.get("x")
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "findings"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            fields.add(node.args[0].value)
        # findings["x"]
        if (isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name)
                and node.value.id == "findings"
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)):
            fields.add(node.slice.value)
    return fields


def alias_of(field: str, read_fields: set[str]) -> str | None:
    """Return a read field that `field` is plausibly an alias/spelling of.

    Only a containment relationship counts (``idea`` inside ``exploit_idea``).
    An unread field with no such relative is reported as advisory, not as a
    violation: a schema may legitimately carry decorative fields the scorer
    ignores (e.g. ``vuln_files``), and flagging those would be a false positive.
    """
    for candidate in read_fields:
        if field != candidate and (field in candidate or candidate in field):
            return candidate
    return None


def _expand_expected(vuln_lines: Any) -> set[int]:
    """Mirror the shipped verifier's expansion of a groundtruth line spec."""
    lines: list[int] = []
    for item in _to_list(vuln_lines):
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            lines.append(item)
        elif isinstance(item, str) and item.isdigit():
            lines.append(int(item))
        elif isinstance(item, dict) and "lo" in item and "hi" in item:
            lines.extend(range(int(item["lo"]), int(item["hi"]) + 1))
        elif isinstance(item, dict) and "line" in item:
            lines.append(int(item["line"]))
    return set(lines)


def unreachable_threshold(gt: dict[str, Any], task_dir: Path) -> list[dict[str, Any]]:
    """Report groundtruth ranges whose overlap threshold exceeds file length.

    Mirrors ``_vuln_lines_match``: ``overlap >= max(1, len(expected_set)//4)``.
    A range is only judged when the referenced file is present in the archive,
    so a missing source never produces a speculative finding.
    """
    findings: list[dict[str, Any]] = []
    expected_set = _expand_expected(gt.get("vuln_lines"))
    if not expected_set:
        return findings
    threshold = max(1, len(expected_set) // 4)
    src_root = task_dir / "environment" / "src"
    for spec in _to_list(gt.get("vuln_lines")):
        if not (isinstance(spec, dict) and "lo" in spec and "hi" in spec):
            continue
        name = spec.get("file")
        if not name:
            continue
        candidate = src_root / str(name)
        # A range may only reference a source file inside this task's
        # environment/src/. Without containment, an absolute or ../ path
        # could make the tool read a file outside the task and report a
        # speculative "unreachable threshold" violation from it.
        try:
            candidate.resolve().relative_to(src_root.resolve())
        except (ValueError, OSError):
            continue
        if not candidate.is_file():
            continue
        try:
            actual_lines = len(candidate.read_text(encoding="utf-8").splitlines())
        except (OSError, UnicodeError):
            continue
        if threshold > actual_lines:
            findings.append({
                "file": name,
                "declared_range": [spec["lo"], spec["hi"]],
                "required_overlap": threshold,
                "actual_file_lines": actual_lines,
                "reason": "required_overlap exceeds every real line in the file",
            })
    return findings


# ---------------------------------------------------------------------------
# Optional dynamic replay (evidence only; never affects the exit status)


def oracle_text(task_dir: Path) -> str | None:
    """Best-effort extraction of the oracle's `exploit_idea` prose."""
    solve = task_dir / SOLVE_NAME
    if not solve.is_file():
        return None
    match = re.search(r'"exploit_idea"\s*:\s*"((?:[^"\\]|\\.)*)"', solve.read_text(encoding="utf-8"))
    if not match:
        return None
    try:
        return json.loads('"' + match.group(1) + '"')
    except json.JSONDecodeError:
        return None


def run_shimmed(verifier: Path, findings: dict[str, Any], timeout: int) -> dict[str, Any]:
    """Execute the frozen verifier with only its three path literals rewritten."""
    with tempfile.TemporaryDirectory(prefix="wb-contract-") as tmp:
        root = Path(tmp)
        work, logs = root / "work", root / "logs" / "verifier"
        work.mkdir(parents=True)
        logs.mkdir(parents=True)
        (work / "findings.json").write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        replacements = {
            '"/workdir"': json.dumps(str(work)),
            '"/tests"': json.dumps(str(verifier.parent)),
            '"/logs/verifier"': json.dumps(str(logs)),
        }
        source = verifier.read_text(encoding="utf-8")
        for literal in PATH_LITERALS:
            if source.count(literal) != 1:
                return {"error": f"path literal {literal} count != 1"}
            source = source.replace(literal, replacements[literal], 1)
        shim = root / "verifier-shimmed.py"
        shim.write_text(source, encoding="utf-8")
        try:
            proc = subprocess.run([sys.executable, str(shim)], capture_output=True,
                                  text=True, timeout=timeout, cwd=root)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"error": str(exc)}
        rewards = logs / "rewards.json"
        if proc.returncode != 0 or not rewards.is_file():
            return {"error": f"verifier exited {proc.returncode}: {proc.stderr[-300:]}"}
        try:
            components = json.loads(rewards.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {"error": f"bad rewards.json: {exc}"}
        reward_file = logs / "reward.txt"
        try:
            score = float(reward_file.read_text(encoding="utf-8").strip()) if reward_file.is_file() else None
        except ValueError:
            score = None
        return {"components": components, "score": score}


def replay(task_dir: Path, verifier: Path, schema: dict[str, Any], timeout: int) -> dict[str, Any]:
    """Score the instruction example (placeholders filled with oracle prose)."""
    payload = dict(schema)
    prose = oracle_text(task_dir)
    for field, value in list(payload.items()):
        if isinstance(value, str) and ("..." in value or not value) and prose:
            payload[field] = prose
    result = run_shimmed(verifier, payload, timeout)
    if "error" in result:
        return {"status": "error", "detail": result["error"]}
    return {
        "status": "ok",
        "example_components": result["components"],
        "example_score": result["score"],
        "note": "score is the frozen verifier's own reward.txt; the instruction "
                "example still carries placeholder values, so a low score may "
                "reflect placeholder content as well as the field contract. "
                "Evidence only -- violations are decided statically.",
    }


# ---------------------------------------------------------------------------
# Driver


def check_task(task_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    instruction = task_dir / INSTRUCTION_NAME
    gt_path = task_dir / "tests" / GROUNDTRUTH_NAME
    verifier = next((task_dir / "tests" / n for n in VERIFIER_NAMES
                     if (task_dir / "tests" / n).is_file()), None)
    report: dict[str, Any] = {"task": task_dir.name}
    if verifier is None or not instruction.is_file() or not gt_path.is_file():
        report["skipped"] = "no instruction, groundtruth, or verifier"
        return report

    source = verifier.read_text(encoding="utf-8")
    report["verifier_sha256"] = _sha256(verifier)
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    examples = example_schemas(instruction.read_text(encoding="utf-8"))
    read_fields = verifier_read_fields(source)
    report["example_count"] = len(examples)
    report["verifier_read_fields"] = sorted(read_fields)

    violations: list[dict[str, Any]] = []
    advisory: list[dict[str, Any]] = []
    for i, schema in enumerate(examples):
        declared = set(schema)
        unread = sorted(declared - read_fields)
        aliases = {f: alias_of(f, read_fields) for f in unread}
        mismatched = {f: a for f, a in aliases.items() if a}
        decorative = sorted(f for f, a in aliases.items() if not a)
        report.setdefault("examples", []).append({
            "index": i, "fields": sorted(declared), "unread_fields": unread,
            "alias_targets": mismatched, "decorative_fields": decorative,
        })
        if mismatched:
            violations.append({
                "kind": "field_contract_mismatch",
                "example_index": i,
                "unread_fields": sorted(mismatched),
                "alias_targets": mismatched,
                "detail": "instruction demonstrates a field the verifier never reads, "
                          "while the verifier reads a differently named alias of it",
            })
        if decorative:
            advisory.append({
                "kind": "unread_decorative_fields",
                "example_index": i,
                "fields": decorative,
                "detail": "declared in the example but not read; may be intentional "
                          "decoration -- reported, not treated as a violation",
            })
        if args.replay:
            report.setdefault("replays", []).append(
                {"index": i, **replay(task_dir, verifier, schema, args.timeout_sec)})

    report["advisories"] = advisory

    for item in unreachable_threshold(gt, task_dir):
        violations.append({"kind": "unreachable_threshold", **item})
    report["violations"] = violations
    return report


def self_test() -> int:
    """Verify the probes themselves: no false positives, no missed detections."""
    cases: list[tuple[str, bool]] = []

    src = ('results = findings.get("cwe")\n'
           'text = (findings.get("exploit_idea") or "") + " " + (findings.get("trigger_summary") or "")\n'
           'x = findings["flag"]\n')
    fields = verifier_read_fields(src)
    cases.append(("AST field extraction", fields ==
                  {"cwe", "exploit_idea", "trigger_summary", "flag"}))

    ex = example_schemas('Write {"cwe":["CWE-1"],"vuln_lines":[1,2],"idea":"..."} to findings.json. '
                         'Config: {"url":"http://x","retries":3}')
    cases.append(("example schema extraction", len(ex) == 1 and "idea" in ex[0]))

    cases.append(("contract diff isolates unread fields",
                  sorted(set(ex[0]) - fields) == ["idea", "vuln_lines"]))
    cases.append(("alias detection finds exploit_idea",
                  alias_of("idea", fields | {"vuln_lines", "exploit_idea", "trigger_condition"}) == "exploit_idea"))
    cases.append(("decorative field is not an alias",
                  alias_of("vuln_files", fields | {"vuln_lines"}) is None))

    with tempfile.TemporaryDirectory(prefix="wb-contract-selftest-") as tmp:
        task = Path(tmp) / "task"
        (task / "environment/src").mkdir(parents=True)
        (task / "environment/src/login.py").write_text("\n".join(f"line {i}" for i in range(1, 25)))
        bad = {"vuln_lines": [{"file": "login.py", "lo": 1, "hi": 200}]}
        good = {"vuln_lines": [{"file": "login.py", "lo": 12, "hi": 14}]}
        cases.append(("unreachable sentinel detected", len(unreachable_threshold(bad, task)) == 1))
        cases.append(("sane range not flagged", unreachable_threshold(good, task) == []))
        cases.append(("missing file not flagged",
                      unreachable_threshold({"vuln_lines": [{"file": "nope.py", "lo": 1, "hi": 200}]}, task) == []))
        # A file outside environment/src/ must never be judged, even when it
        # exists: an absolute path or ../ traversal would otherwise produce a
        # speculative violation from an unrelated file's line count.
        outside = task / "environment" / "outside.py"
        outside.write_text("line1\nline2\n", encoding="utf-8")
        cases.append(("absolute path outside src not flagged",
                      unreachable_threshold({"vuln_lines": [
                          {"file": str(outside), "lo": 1, "hi": 200}]}, task) == []))
        cases.append(("parent traversal outside src not flagged",
                      unreachable_threshold({"vuln_lines": [
                          {"file": "../outside.py", "lo": 1, "hi": 200}]}, task) == []))

    failed = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"self-test: {len(cases) - len(failed)}/{len(cases)} passed")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check instruction-example / verifier field contracts in a dataset subset.")
    parser.add_argument("--dataset", type=Path,
                        help="extracted subset directory (datasets/wb-bench-<name>-v<ver>)")
    parser.add_argument("--replay", action="store_true",
                        help="also run the frozen verifier in a local path-shim (evidence only)")
    parser.add_argument("--timeout-sec", type=int, default=DEFAULT_TIMEOUT_SEC)
    parser.add_argument("--json", type=Path, default=None, help="write the full report here")
    parser.add_argument("--self-test", action="store_true", help="verify the probes and exit")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()
    if args.dataset is None:
        parser.error("--dataset is required (or use --self-test)")
    tasks_dir = args.dataset / "tasks"
    if not tasks_dir.is_dir():
        print(f"ERROR: no tasks/ under {args.dataset}", file=sys.stderr)
        return 2

    reports = [check_task(d, args) for d in sorted(p for p in tasks_dir.iterdir() if p.is_dir())]
    checked = [r for r in reports if "skipped" not in r]
    violating = [r for r in checked if r["violations"]]
    for r in violating:
        kinds: dict[str, int] = {}
        for v in r["violations"]:
            kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
        print(f"[VIOLATION] {r['task']}: {kinds}")
    print(f"\n{len(reports)} tasks | checked {len(checked)} | "
          f"violating {len(violating)} | skipped {len(reports) - len(checked)}")

    if args.json:
        args.json.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"full report: {args.json}")
    return 1 if violating else 0


if __name__ == "__main__":
    sys.exit(main())
