#!/usr/bin/env python3
"""Mechanically validate a proposed ``wb-bench`` task declaration block.

Why this exists
---------------
``docs/task-definition-schema.md`` proposes a machine-readable interchange
format for the "standardised task definition" requested in #36. A declaration
is only useful if it can be checked before a human reviews the task, so this
tool validates a declaration against that schema and against a handful of
cross-field invariants that JSON Schema cannot express (component weights must
sum to ``expected_max_score``, no duplicate field names, ``consumed_by`` files
must exist and actually read the declared field).

Design constraints, matching ``check-instruction-contract.py`` (#55):

* **stdlib only** -- no ``jsonschema``, no model credentials, no network. The
  draft 2020-12 subset implemented below covers exactly the keywords used by
  the proposed schema, so the tool runs on a clean checkout.
* **static and offline** -- optional task cross-checks use AST string
  constants; no verifier, solution or Dockerfile is executed. Findings from
  those cross-checks are **advisories**, never violations: shipped verifiers
  construct some field names dynamically (``k.endswith("_resisted")``), so
  static evidence cannot prove a field is unread. Only objectively decidable
  checks (schema, weight sum, duplicate names, missing consumer files,
  ``task_id`` vs directory) can fail the run.
* **deterministic** -- findings are sorted by (path, code) before reporting.
* **read-only** -- nothing under ``datasets/``, ``configs/`` or any task dir is
  written; ``--json`` writes only to the path the caller names.

This is a *declaration-format* validator. It does **not** implement the three
runtime acceptance checks in ``docs/task-definition-schema.md`` section 8
(oracle full score, instruction example scores as declared, no-op / corrupted
answer cannot reach max); those need a Docker run and a maintainer review.

Usage::

    python3 scripts/dataset/check-task-declaration.py declaration.json
    python3 scripts/dataset/check-task-declaration.py declaration.json \
        --task-dir datasets/wb-bench-sec-v1.0/tasks/<task-id>
    python3 scripts/dataset/check-task-declaration.py declaration.json \
        --check-doc-schema docs/task-definition-schema.md --json report.json
    python3 scripts/dataset/check-task-declaration.py --print-schema
    python3 scripts/dataset/check-task-declaration.py --self-test

Exit status: 0 = no violation, 1 = violation(s) found, 2 = usage/environment
error (missing file, unparsable JSON, bad doc-schema block).
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import io
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

# The declaration schema from docs/task-definition-schema.md section 5, verbatim
# in structure. Kept here (rather than parsed out of the prose at runtime) so the
# tool is self-contained; --check-doc-schema verifies the two never drift.
SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "wb-bench task contract (proposed)",
    "type": "object",
    "required": ["task_id", "scorer", "instruction_fields", "outputs", "expected_max_score"],
    "additionalProperties": False,
    "properties": {
        "task_id": {"type": "string", "pattern": "^[a-z0-9][a-z0-9._-]*$"},
        "scorer": {"enum": ["task-native", "composite"]},
        "expected_max_score": {"type": "number", "minimum": 0, "maximum": 1},
        "instruction_fields": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["name", "consumed_by"],
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "consumed_by": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "decorative": {"type": "boolean", "default": False},
                    "decorative_reason": {"type": "string"},
                    "equivalence_class": {"type": "array", "items": {"type": "string"}},
                },
                "allOf": [
                    {
                        "if": {
                            "properties": {"decorative": {"const": True}},
                            "required": ["decorative"],
                        },
                        "then": {"required": ["decorative_reason"]},
                    }
                ],
            },
        },
        "outputs": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["path", "format"],
                "additionalProperties": False,
                "properties": {
                    "path": {"type": "string"},
                    "format": {"enum": ["json", "xlsx", "csv", "pdf", "docx", "text", "binary"]},
                    "schema_ref": {"type": "string"},
                },
            },
        },
        "components": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "weight"],
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "weight": {"type": "number", "minimum": 0, "maximum": 1},
                },
            },
        },
        "materials": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "license": {"type": "string"},
                "publicly_redistributable": {"type": "boolean"},
                "desensitised": {"type": "boolean"},
                "third_party_terms": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
}

JSON_BLOCK = re.compile(r"```json\s*\n(.*?)\n```", re.S)


@dataclass(frozen=True)
class Finding:
    code: str
    path: str
    message: str
    severity: str = "violation"

    @property
    def is_violation(self) -> bool:
        return self.severity == "violation"

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "path": self.path,
                "message": self.message, "severity": self.severity}


def _jtype(value: Any) -> str:
    """JSON type name, keeping bool distinct from number."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "unknown"


def _json_equal(a: Any, b: Any) -> bool:
    """Type-sensitive JSON equality (``True`` must not equal ``1``)."""
    if _jtype(a) != _jtype(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    return a == b


def _number(value: Any) -> bool:
    return _jtype(value) == "number"


def _validate(instance: Any, schema: dict[str, Any], path: str = "$") -> list[Finding]:
    """Validate the draft 2020-12 keyword subset used by ``SCHEMA``.

    Keywords intentionally ignored because they are annotations, not
    assertions: ``$schema``, ``title``, ``default``.
    """
    out: list[Finding] = []

    if "type" in schema:
        allowed = schema["type"]
        allowed = allowed if isinstance(allowed, list) else [allowed]
        if _jtype(instance) not in allowed:
            out.append(Finding("type_mismatch", path,
                               f"expected {'/'.join(allowed)}, got {_jtype(instance)}"))
            return out  # downstream keywords cannot meaningfully apply

    if "enum" in schema and not any(_json_equal(instance, v) for v in schema["enum"]):
        out.append(Finding("enum_mismatch", path,
                           f"value not in {schema['enum']!r}"))
    if "const" in schema and not _json_equal(instance, schema["const"]):
        out.append(Finding("const_mismatch", path,
                           f"expected {schema['const']!r}"))

    if _jtype(instance) == "string" and "pattern" in schema:
        if not re.search(schema["pattern"], instance):
            out.append(Finding("pattern_mismatch", path,
                               f"does not match {schema['pattern']!r}"))
    if _number(instance):
        if "minimum" in schema and instance < schema["minimum"]:
            out.append(Finding("out_of_range", path,
                               f"below minimum {schema['minimum']}"))
        if "maximum" in schema and instance > schema["maximum"]:
            out.append(Finding("out_of_range", path,
                               f"above maximum {schema['maximum']}"))

    if _jtype(instance) == "array":
        if "minItems" in schema and len(instance) < schema["minItems"]:
            out.append(Finding("too_few_items", path,
                               f"expected at least {schema['minItems']} items"))
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(instance):
                out.extend(_validate(item, schema["items"], f"{path}[{i}]"))

    if _jtype(instance) == "object":
        props: dict[str, Any] = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in instance:
                out.append(Finding("missing_required", f"{path}.{key}",
                                   "required property is absent"))
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in props:
                    out.append(Finding("additional_property", f"{path}.{key}",
                                       "property is not allowed by the schema"))
        for key, subschema in props.items():
            if key in instance:
                out.extend(_validate(instance[key], subschema, f"{path}.{key}"))

    for subschema in schema.get("allOf", []):
        out.extend(_validate(instance, subschema, path))
    if "if" in schema:
        condition_holds = not _validate(instance, schema["if"], path)
        branch = "then" if condition_holds else "else"
        if branch in schema:
            out.extend(_validate(instance, schema[branch], path))

    return out


# ---------------------------------------------------------------------------
# Cross-field invariants (not expressible in the declared JSON Schema)


def _semantic_checks(instance: Any) -> list[Finding]:
    out: list[Finding] = []
    if _jtype(instance) != "object":
        return out

    expected = instance.get("expected_max_score")
    components = instance.get("components")
    if _number(expected) and _jtype(components) == "array":
        total = Decimal(0)
        usable = True
        for i, comp in enumerate(components):
            weight = comp.get("weight") if _jtype(comp) == "object" else None
            if not _number(weight):
                usable = False
                break
            total += Decimal(str(weight))
        if usable and total != Decimal(str(expected)):
            out.append(Finding(
                "weight_sum_mismatch", "$.components",
                f"component weights sum to {total}, but expected_max_score is {expected}"))

    fields = instance.get("instruction_fields")
    if _jtype(fields) == "array":
        seen: dict[str, int] = {}
        for i, field in enumerate(fields):
            if _jtype(field) != "object":
                continue
            name = field.get("name")
            if _jtype(name) != "string":
                continue
            if name in seen:
                out.append(Finding(
                    "duplicate_field", f"$.instruction_fields[{i}].name",
                    f"declared more than once (first at index {seen[name]})"))
            else:
                seen[name] = i
    return out


# ---------------------------------------------------------------------------
# Optional static cross-check against a real task directory


def _string_constants(source: str) -> set[str]:
    """Collect string literals from a Python file without executing it."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _task_checks(instance: Any, task_dir: Path) -> list[Finding]:
    out: list[Finding] = []
    if _jtype(instance) != "object":
        return out

    task_id = instance.get("task_id")
    if _jtype(task_id) == "string" and task_id != task_dir.name:
        out.append(Finding("task_id_mismatch", "$.task_id",
                           f"declaration says {task_id!r}, directory is {task_dir.name!r}"))

    tests = task_dir / "tests"
    fields = instance.get("instruction_fields")
    if _jtype(fields) != "array":
        return out
    for i, field in enumerate(fields):
        if _jtype(field) != "object":
            continue
        name = field.get("name")
        consumers = field.get("consumed_by")
        if _jtype(name) != "string" or _jtype(consumers) != "array":
            continue
        base = f"$.instruction_fields[{i}]"
        literals: set[str] = set()
        tests_root = tests.resolve()
        for consumer in consumers:
            if _jtype(consumer) != "string":
                continue
            fpath = tests / consumer
            # ``consumed_by`` is a hard check: the file must live inside this
            # task's tests/ directory. Without containment, a declaration could
            # name ../outside.py or an absolute path, pass the existence check,
            # and make the tool read Python sources outside the task.
            try:
                fpath.resolve().relative_to(tests_root)
            except (ValueError, OSError):
                out.append(Finding(
                    "unsafe_consumer_path", f"{base}.consumed_by",
                    f"{tests.name}/{consumer} resolves outside the tests/ directory"))
                continue
            if not fpath.is_file():
                out.append(Finding("missing_consumer", f"{base}.consumed_by",
                                   f"{tests.name}/{consumer} does not exist"))
                continue
            if fpath.suffix == ".py":
                literals |= _string_constants(fpath.read_text(encoding="utf-8", errors="replace"))
        if not consumers or field.get("decorative") is True:
            continue  # decorative fields are explicitly allowed to be unread
        aliases = [name]
        eq = field.get("equivalence_class")
        if _jtype(eq) == "array":
            aliases += [a for a in eq if _jtype(a) == "string"]
        if literals and not any(a in literals for a in aliases):
            out.append(Finding(
                "field_not_consumed", f"{base}.name",
                f"none of {aliases!r} appears as a string literal in the declared "
                "Python consumer(s); static evidence only -- verifiers that build "
                "field names dynamically cannot be judged mechanically, so this "
                "needs human review, not an automatic rejection",
                severity="advisory"))

    # Advisory only: an output path not mentioned in the instruction is worth a
    # human look, but wording varies too much to make it a violation.
    instruction = task_dir / "instruction.md"
    outputs = instance.get("outputs")
    if instruction.is_file() and _jtype(outputs) == "array":
        text = instruction.read_text(encoding="utf-8", errors="replace")
        for i, output in enumerate(outputs):
            if _jtype(output) != "object":
                continue
            opath = output.get("path")
            if _jtype(opath) == "string" and opath not in text:
                out.append(Finding("output_not_in_instruction", f"$.outputs[{i}].path",
                                   f"{opath!r} is not mentioned in instruction.md",
                                   severity="advisory"))
    return out


# ---------------------------------------------------------------------------
# Doc/schema drift check


def _doc_schema_check(doc: Path) -> tuple[list[Finding], bool]:
    """Return (findings, usable). unusable -> exit status 2."""
    if not doc.is_file():
        print(f"ERROR: doc schema file not found: {doc}", file=sys.stderr)
        return [], False
    blocks = JSON_BLOCK.findall(doc.read_text(encoding="utf-8", errors="replace"))
    if len(blocks) != 1:
        print(f"ERROR: expected exactly one ```json block in {doc}, found {len(blocks)}",
              file=sys.stderr)
        return [], False
    try:
        parsed = json.loads(blocks[0])
    except json.JSONDecodeError as exc:
        print(f"ERROR: ```json block in {doc} is not valid JSON: {exc}", file=sys.stderr)
        return [], False
    if not _json_equal(parsed, SCHEMA):
        return [Finding("doc_schema_drift", "$",
                        f"schema in {doc} differs from the validator's SCHEMA")], True
    return [], True


def check(declaration: Any, task_dir: Path | None = None,
          doc_schema: Path | None = None) -> tuple[list[Finding], bool]:
    findings = _validate(declaration, SCHEMA)
    findings += _semantic_checks(declaration)
    if task_dir is not None:
        findings += _task_checks(declaration, task_dir)
    usable = True
    if doc_schema is not None:
        extra, usable = _doc_schema_check(doc_schema)
        findings += extra
    findings.sort(key=lambda f: (f.path, f.code, f.message))
    return findings, usable


# ---------------------------------------------------------------------------
# CLI


def _load_json(path: Path) -> Any:
    def reject(value: str) -> Any:
        raise ValueError(f"non-finite JSON constant {value!r} is not allowed")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject)


def self_test() -> int:
    """Verify the validator itself: no false positives, no missed detections."""
    cases: list[tuple[str, bool]] = []

    def expect(name: str, instance: Any, code: str | None,
               task_dir: Path | None = None) -> None:
        found, _ = check(instance, task_dir)
        codes = {f.code for f in found if f.is_violation}
        ok = (codes == set()) if code is None else (code in codes)
        cases.append((name, ok))

    good = {
        "task_id": "demo-task",
        "scorer": "task-native",
        "expected_max_score": 1.0,
        "instruction_fields": [{"name": "idea", "consumed_by": ["verify_findings.py"]}],
        "outputs": [{"path": "/workspace/findings.json", "format": "json"}],
        "components": [{"name": "cwe", "weight": 0.5}, {"name": "idea", "weight": 0.5}],
        "materials": {"license": "WorkBuddy Bench", "publicly_redistributable": True},
    }
    expect("minimal valid declaration has no violations", good, None)
    expect("bool is not a number", {**good, "expected_max_score": True}, "type_mismatch")
    expect("decorative without reason", {**good, "instruction_fields": [
        {"name": "vuln_files", "consumed_by": ["verify_findings.py"], "decorative": True}]},
        "missing_required")
    expect("unknown scorer", {**good, "scorer": "magic"}, "enum_mismatch")
    expect("extra root key", {**good, "oops": 1}, "additional_property")
    expect("out-of-range max score", {**good, "expected_max_score": 1.5}, "out_of_range")
    expect("empty field list", {**good, "instruction_fields": []}, "too_few_items")
    expect("empty consumed_by", {**good, "instruction_fields": [
        {"name": "idea", "consumed_by": []}]}, "too_few_items")
    expect("bad task_id pattern", {**good, "task_id": "Demo!"}, "pattern_mismatch")
    expect("nested extra key", {**good, "outputs": [
        {"path": "x", "format": "json", "surprise": 1}]}, "additional_property")
    expect("bad output format", {**good, "outputs": [
        {"path": "x", "format": "yaml"}]}, "enum_mismatch")
    expect("weight sum mismatch", {**good, "components": [
        {"name": "cwe", "weight": 0.25}]}, "weight_sum_mismatch")
    expect("duplicate field name", {**good, "instruction_fields": [
        {"name": "idea", "consumed_by": ["verify_findings.py"]},
        {"name": "idea", "consumed_by": ["verify_findings.py"]}]}, "duplicate_field")
    # 0.1 + 0.2 must equal 0.3 exactly (Decimal, not binary float).
    expect("decimal-exact weight sum", {**good, "expected_max_score": 0.3,
           "components": [{"name": "a", "weight": 0.1}, {"name": "b", "weight": 0.2}]}, None)
    # The `if`/`then` conditional must not fire when decorative is absent/false.
    expect("decorative false needs no reason", {**good, "instruction_fields": [
        {"name": "idea", "consumed_by": ["verify_findings.py"], "decorative": False}]}, None)

    cases.append(("AST string extraction", _string_constants(
        'x = findings.get("idea")\n# "comment_only"\n') == {"idea"}))

    with tempfile.TemporaryDirectory(prefix="wb-declaration-selftest-") as tmp:
        root = Path(tmp)
        task = root / "demo-task"
        (task / "tests").mkdir(parents=True)
        (task / "instruction.md").write_text(
            "Write /workspace/findings.json with the idea field.", encoding="utf-8")
        consumer = task / "tests" / "verify_findings.py"

        consumer.write_text('x = findings.get("idea")\n', encoding="utf-8")
        expect("consumer reads declared field", good, None, task)
        expect("task_id matches directory", good, None, task)

        consumer.write_text('x = findings.get("exploit_idea")\n', encoding="utf-8")
        unread, _ = check(good, task)
        cases.append(("unread field is advisory, not a violation",
                      [f.code for f in unread if f.is_violation] == []
                      and any(f.code == "field_not_consumed" for f in unread)))
        consumer.write_text(
            'for k in keys:\n    if k.endswith("_resisted"):\n'
            '        results[k] = int(bool(findings.get(k)))\n', encoding="utf-8")
        dynamic, _ = check(good, task)
        cases.append(("dynamic field construction is not judged a violation",
                      [f.code for f in dynamic if f.is_violation] == []))
        consumer.write_text('x = findings.get("exploit_idea")\n', encoding="utf-8")
        aliased = {**good, "instruction_fields": [
            {"name": "idea", "consumed_by": ["verify_findings.py"],
             "equivalence_class": ["idea", "exploit_idea"]}]}
        expect("declared alias satisfies the check", aliased, None, task)
        decorative = {**good, "instruction_fields": [
            {"name": "vuln_files", "consumed_by": ["verify_findings.py"],
             "decorative": True, "decorative_reason": "shown for context only"}]}
        expect("decorative field may be unread", decorative, None, task)
        expect("missing consumer file", {**good, "instruction_fields": [
            {"name": "idea", "consumed_by": ["nope.py"]}]}, "missing_consumer", task)
        expect("task_id mismatch", {**good, "task_id": "other"}, "task_id_mismatch", task)
        outside = task / "outside.py"
        outside.write_text('x = findings.get("idea")\n', encoding="utf-8")
        expect("parent traversal escapes tests/ is rejected", {**good, "instruction_fields": [
            {"name": "idea", "consumed_by": ["../outside.py"]}]}, "unsafe_consumer_path", task)
        expect("absolute path outside tests/ is rejected", {**good, "instruction_fields": [
            {"name": "idea", "consumed_by": [str(outside)]}]}, "unsafe_consumer_path", task)
        nested = task / "tests" / "sub"
        nested.mkdir(exist_ok=True)
        (nested / "helper.py").write_text('x = findings.get("idea")\n', encoding="utf-8")
        expect("nested consumer under tests/ is accepted", {**good, "instruction_fields": [
            {"name": "idea", "consumed_by": ["sub/helper.py"]}]}, None, task)
        # restore a matching consumer so the advisory case is isolated
        consumer.write_text('x = findings.get("idea")\n', encoding="utf-8")
        # advisory must never decide the exit status
        advisory, _ = check({**good, "outputs": [
            {"path": "/workspace/unmentioned.json", "format": "json"}]}, task)
        cases.append(("unmentioned output is advisory only",
                      [f.code for f in advisory if f.is_violation] == []
                      and any(f.code == "output_not_in_instruction" for f in advisory)))

        doc_ok = root / "schema-ok.md"
        doc_ok.write_text("prose\n\n```json\n" + json.dumps(SCHEMA, indent=2) + "\n```\n",
                          encoding="utf-8")
        drift_ok, usable_ok = _doc_schema_check(doc_ok)
        cases.append(("matching doc schema passes", usable_ok and drift_ok == []))
        changed = json.loads(json.dumps(SCHEMA))
        changed["properties"]["task_id"]["pattern"] = "^.*$"
        doc_bad = root / "schema-bad.md"
        doc_bad.write_text("```json\n" + json.dumps(changed, indent=2) + "\n```\n",
                           encoding="utf-8")
        drift_bad, usable_bad = _doc_schema_check(doc_bad)
        cases.append(("drifted doc schema detected",
                      usable_bad and any(f.code == "doc_schema_drift" for f in drift_bad)))
        doc_multi = root / "schema-multi.md"
        doc_multi.write_text("```json\n{}\n```\n```json\n{}\n```\n", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            _, usable_multi = _doc_schema_check(doc_multi)
        cases.append(("multiple json blocks rejected", not usable_multi))

    cases.append(("SCHEMA round-trips through JSON",
                  _json_equal(json.loads(json.dumps(SCHEMA)), SCHEMA)))
    failed = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"self-test: {len(cases) - len(failed)}/{len(cases)} passed")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a proposed wb-bench task declaration block (docs/task-definition-schema.md §5).")
    parser.add_argument("declaration", nargs="?", type=Path,
                        help="JSON file containing the declaration")
    parser.add_argument("--task-dir", type=Path,
                        help="optional task directory for static cross-checks (read-only)")
    parser.add_argument("--check-doc-schema", type=Path,
                        help="verify the ```json schema block in this markdown file matches SCHEMA")
    parser.add_argument("--json", dest="report", type=Path, help="write the full report here")
    parser.add_argument("--print-schema", action="store_true",
                        help="print the validator's SCHEMA as JSON and exit")
    parser.add_argument("--self-test", action="store_true", help="verify the validator and exit")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()
    if args.print_schema:
        print(json.dumps(SCHEMA, indent=2))
        return 0
    if args.declaration is None:
        parser.error("a declaration file is required (or use --self-test / --print-schema)")
    if not args.declaration.is_file():
        print(f"ERROR: declaration file not found: {args.declaration}", file=sys.stderr)
        return 2
    if args.task_dir is not None and not args.task_dir.is_dir():
        print(f"ERROR: task dir not found: {args.task_dir}", file=sys.stderr)
        return 2
    try:
        declaration = _load_json(args.declaration)
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError) as exc:
        print(f"ERROR: cannot parse {args.declaration}: {exc}", file=sys.stderr)
        return 2

    findings, usable = check(declaration, args.task_dir, args.check_doc_schema)
    if not usable:
        return 2
    violations = [f for f in findings if f.is_violation]
    advisories = [f for f in findings if not f.is_violation]
    for f in findings:
        tag = "VIOLATION" if f.is_violation else "ADVISORY"
        print(f"[{tag}] {f.code} @ {f.path}: {f.message}")
    print(f"\n{len(violations)} violation(s), {len(advisories)} advisory(ies)")

    if args.report:
        args.report.write_text(json.dumps({
            "declaration": str(args.declaration),
            "task_dir": str(args.task_dir) if args.task_dir else None,
            "doc_schema": str(args.check_doc_schema) if args.check_doc_schema else None,
            "violations": [f.as_dict() for f in violations],
            "advisories": [f.as_dict() for f in advisories],
        }, indent=2), encoding="utf-8")
        print(f"full report: {args.report}")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
