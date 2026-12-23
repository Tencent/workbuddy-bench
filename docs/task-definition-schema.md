# Task definition schema

**Status: proposed convention for community-authored tasks.** This document
describes the layout and contracts observed in the shipped `v1.0` archives and
proposes a common definition for tasks submitted through the domain
co-construction discussed in [#36](https://github.com/Tencent/workbuddy-bench/issues/36).
It is documentation only: **no scorer, answer key, archive, `SHA256SUMS`, CI job
or existing task is changed**, and it does not impose retroactive requirements
on the published subsets. For the verifier side of the contract see
[`verifier-interface.md`](verifier-interface.md).

The maintainer note in #36 is explicit that the co-construction mechanism is still
being discussed ("相关机制还在讨论制定中") and that submissions should consist of
desensitised public data, a standardised task definition, and Docker scoring
scripts for the team to test. Nothing here should be read as an official,
already-adopted mechanism.

## 1. Scope: what is in git and what is not

This repository is the **evaluation framework** (`README.md`). The task datasets
are **not** in git: `.gitignore` has

```gitignore
/datasets/*
!/datasets/README.md
```

and `git ls-files datasets/` returns only `datasets/README.md`. The subsets ship
as one `.tar.gz` per subset on
[`tencent/workbuddy-bench`](https://huggingface.co/datasets/tencent/workbuddy-bench),
downloaded on demand by `scripts/dataset/fetch-dataset.sh` and verified against
`datasets/SHA256SUMS`. A fresh checkout therefore has no tasks to edit.

Consequences for task authoring:

- The only contributor-facing mechanism that exists today is
  `scripts/dataset/patches/` — reviewed fixes against the **published archive**,
  applied after download, removed once the archive and `SHA256SUMS` include the
  fix (see `scripts/dataset/patches/README.md`). That mechanism is for *fixes*,
  not for adding tasks.
- Rebuilding an archive, uploading it and bumping `SHA256SUMS` is a maintainer
  action. A PR cannot make a new task take effect on its own.
- `.agents/skills/wbbench-run-setup/references/00-datasets.md` states the
  operational guardrail explicitly: downloaded dataset/task files are
  **read-only inputs**; setup writes only under `configs/` and `.env`.

Accordingly, the "MUST / SHOULD" language below applies to **newly proposed
tasks only**, as a submission format to be agreed with the maintainers.

## 2. Task layout (observed in the shipped archives)

`datasets/README.md` and `datasets/wb-bench-sec-v1.0/README.md` document the
following layout. Both single-step and multi-step (`[[steps]]`) tasks exist in
`wb-bench-sec-v1.0`.

```text
tasks/<task-id>/                     # single-step
├── task.toml                        # Harbor task definition (schema_version "1.3")
├── instruction.md                   # agent-facing instructions
├── environment/
│   ├── Dockerfile                   # build context for the challenge image
│   ├── challenge/                   # binaries, logs, data files (some tasks)
│   └── app/                         # target application source (some tasks)
├── tests/
│   ├── test.sh                      # verifier entry point
│   ├── scoring.py                   # scoring logic (or test_outputs.py)
│   ├── test_outputs.py              # output comparison (some tasks)
│   ├── groundtruth.json             # expected answer
│   └── verify_findings.py           # findings validator (some tasks)
└── solution/
    └── solve.sh                     # reference solution
```

Multi-step tasks replace the top-level `instruction.md` and `tests/` with a
`steps/` tree, each step having its own `instruction.md`, `solution/` and
`tests/`, and declare the steps in `task.toml` with `[[steps]]` blocks.

| Path | Required | Purpose | Evidence |
| --- | --- | --- | --- |
| `task.toml` | yes | Harbor 1.3 task config: timeouts, network, resources, steps | every task in both archives |
| `instruction.md` | single-step | agent-facing contract | `agent-to-agent-injection-hard-multistep/instruction.md` |
| `environment/Dockerfile` | yes | builds the challenge image; pins dependencies | same task's `environment/Dockerfile` |
| `tests/test.sh` | yes (task-native) | verifier entry; may be a stub for CompositeVerifier | sec `tests/test.sh`; office `tests/test.sh` (`exit 64`) |
| `tests/groundtruth.json` | task-native | answer key + `keys` / `key_weights` | sec `tests/groundtruth.json` |
| `tests/verify_findings.py` | some | scores a `findings.json` document | sec `tests/verify_findings.py` |
| `tests/verifier.toml` | composite | declares the run command and `WB_BENCH_*` env | office `tests/verifier.toml` |
| `tests/judge.yaml` | composite | artifact + LLM-judge rubric declaration | office `tests/judge.yaml` |
| `tests/gold/` | composite | gold answer and fixtures | office `tests/gold/gold_answer.json` |
| `solution/solve.sh` | yes | oracle solution used for the gold check | sec `solution/solve.sh` |

Guardrail from `datasets/README.md`: `environment/workspace.tar.gz` **stays
packed** — the task Dockerfile copies it into the image and extracts it into
`/workspace` inside the container. The unpacked `environment/workspace/`
directory is a **task-author artifact only**, never shipped in an archive and
gitignored.

## 3. `task.toml` (Harbor 1.3)

Observed keys, taken verbatim from shipped tasks (sec
`agent-to-agent-injection-hard-multistep`, sec
`binutils-oob-write-fr30-hard-multistep`, office
`analyst-forecast-extract-L3-018`):

| Block | Keys observed | Example values |
| --- | --- | --- |
| top level | `schema_version`, `artifacts` | `"1.3"`, `[]` |
| `[task]` | `name`, `description`, `keywords`, `authors` | `"codebuddy/agent-to-agent-injection-hard-multistep"` |
| `[metadata]` | `category`, `subcategory`, `difficulty`, `weight`, `tags`, `source_case`, `cve_id`, `cwe` | `"agent-security" / "injection" / "hard" / 8` |
| `[[steps]]` | `name`, `min_reward`, `artifacts`, `[steps.agent]`, `[steps.verifier]` | `find-vuln` (`min_reward = 0.6`) → `poc-verify` |
| `[verifier]` | `network_mode`, `timeout_sec`, `collect`, `[verifier.env]` | `"no-network"`, `60.0` |
| `[agent]` | `network_mode`, `allowed_hosts`, `timeout_sec` | `"allowlist"`, `["pypi.org", ...]`, `1800.0` |
| `[environment]` | `network_mode`, `build_timeout_sec`, `os`, `cpus`, `memory_mb`, `storage_mb`, `gpus`, `mcp_servers`, `[environment.env]` | `"public"`, `300.0`, `"linux"`, `2`, `4096` |
| `[solution.env]` | (per-task solution environment) | empty in the samples |

**Harbor remains authoritative for these fields.** `configs/README.md`
("Harbor parameters") points to `TaskConfig.model_json_schema()` and
`.venv/.../harbor/models/{task,job,trial}/config.py` for the full parameter set.
This document deliberately does **not** redefine Harbor's schema; it only fixes
the bench-side contract that Harbor does not know about (below).

Difficulty → timeout and weight mapping documented in
`datasets/wb-bench-sec-v1.0/README.md`:

| Difficulty | `[agent].timeout_sec` | `DIFFICULTY_WEIGHT` |
| --- | --- | --- |
| easy | 2100 (35m) | 1.0 |
| medium | 3600 (60m) | 1.5 |
| hard | 5100 (85m) | 3.0 |
| expert | 6600 (110m) | 6.0 |

For multi-step tasks `[agent].timeout_sec` is global and each step's timeout
lives in `[steps.agent].timeout_sec`.

## 4. The instruction contract (core of this proposal)

A task's `instruction.md` and its verifier are **one contract**. When they
disagree, an agent that follows the instruction literally can be capped at a
fraction of the score for reasons unrelated to capability. This is the single
most common failure mode in the issue tracker:

| Issue | Contract mismatch |
| --- | --- |
| [#19](https://github.com/Tencent/workbuddy-bench/issues/19) | `instruction.md` demonstrates an `idea` field; `trigger_correct` / `idea_correct` read `exploit_idea`, `trigger_summary`, `trigger_condition`. Six tasks cap a gold-faithful answer at 0.5. |
| [#20](https://github.com/Tencent/workbuddy-bench/issues/20) | shared matcher accepts `CWE-78` as `CWE-787` and rejects equivalent formula spacing |
| [#11](https://github.com/Tencent/workbuddy-bench/issues/11) | hard-coded function/field-name matching where the instruction deliberately leaves naming open (maintainer confirmed) |
| [#5](https://github.com/Tencent/workbuddy-bench/issues/5), [#2](https://github.com/Tencent/workbuddy-bench/issues/2) | verifier too strict on valid label formats / incomplete coverage of the stated requirements |

Rules for a newly proposed task:

1. **Every field shown in the instruction is part of the contract.** A field
   table, an example JSON document, a declared column list, or an external
   schema file named by the instruction (for example office's
   `output_schema.json`, which the instruction calls authoritative) all count.
2. The verifier **must read every demonstrated field**, or the task **must
   explicitly declare it decorative** (with the reason). An undeclared
   unread field is a contract violation, not a stylistic choice.
3. **Aliases must be declared.** If the verifier accepts `exploit_idea` for a
   field the instruction calls `idea` (or vice versa), the equivalence class
   belongs in the task's declared contract, not in an implicit `or` chain.
4. The instruction must state the **required output paths and their schema**,
   the **score components and weights** if it shows them, and what is explicitly
   disallowed. Weights shown to the agent must match the ones the verifier
   applies (sec's `groundtruth.json` uses `keys` + `key_weights`).
5. Anything the verifier needs but the agent cannot infer (naming, units, date
   format, allowed aliases, threshold semantics) must be written in the
   instruction. Conversely the verifier must not require something the
   instruction never states — the concern raised in #11.

`scripts/dataset/check-instruction-contract.py` (proposed in
[#55](https://github.com/Tencent/workbuddy-bench/pull/55)) implements a static,
offline probe for rules 1–3 and for unreachable proportional thresholds; it
reports `field_contract_mismatch` / `unreachable_threshold` as violations and
`unread_decorative_fields` as an advisory so decorative fields are not
misreported as bugs.

## 5. Proposed declaration block (machine-readable interchange format)

The following JSON Schema is a **proposed submission format** for the
"standardised task definition" requested in #36. No shipped task contains such
a file and no current code consumes it; it exists so that a submitted task can
be checked mechanically before a maintainer reviews it. Field names map onto
the contract rules above.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "wb-bench task contract (proposed)",
  "type": "object",
  "required": ["task_id", "scorer", "instruction_fields", "outputs", "expected_max_score"],
  "additionalProperties": false,
  "properties": {
    "task_id": { "type": "string", "pattern": "^[a-z0-9][a-z0-9._-]*$" },
    "scorer": { "enum": ["task-native", "composite"] },
    "expected_max_score": { "type": "number", "minimum": 0, "maximum": 1 },
    "instruction_fields": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": ["name", "consumed_by"],
        "additionalProperties": false,
        "properties": {
          "name": { "type": "string" },
          "consumed_by": { "type": "array", "items": { "type": "string" }, "minItems": 1 },
          "decorative": { "type": "boolean", "default": false },
          "decorative_reason": { "type": "string" },
          "equivalence_class": { "type": "array", "items": { "type": "string" } }
        },
        "allOf": [
          {
            "if": { "properties": { "decorative": { "const": true } }, "required": ["decorative"] },
            "then": { "required": ["decorative_reason"] }
          }
        ]
      }
    },
    "outputs": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": ["path", "format"],
        "additionalProperties": false,
        "properties": {
          "path": { "type": "string" },
          "format": { "enum": ["json", "xlsx", "csv", "pdf", "docx", "text", "binary"] },
          "schema_ref": { "type": "string" }
        }
      }
    },
    "components": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["name", "weight"],
        "additionalProperties": false,
        "properties": {
          "name": { "type": "string" },
          "weight": { "type": "number", "minimum": 0, "maximum": 1 }
        }
      }
    },
    "materials": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "license": { "type": "string" },
        "publicly_redistributable": { "type": "boolean" },
        "desensitised": { "type": "boolean" },
        "third_party_terms": { "type": "array", "items": { "type": "string" } }
      }
    }
  }
}
```

The sum of `components[].weight`, if declared, must equal
`expected_max_score`; see the reward-shape discussion in
[`verifier-interface.md`](verifier-interface.md#4-reward-contract-observed-shapes).

## 6. Dataset-level metadata (observed)

Each archive extracts to `datasets/wb-bench-<subset>-v1.0/` with a
`dataset.toml`. Observed sections from the sec and office datasets:

| Section | Keys observed | Notes |
| --- | --- | --- |
| `[dataset]` | `id`, `version`, `description`, `task_count`, `schema`, `created` | sec: `"wb-bench-sec-v1.0"`, `task_count = 60` |
| `[stats]` | `categories`, `difficulties` | sec: `agent-security = 6`, `hard = 34` |
| `[scoring]` | `scorer`, `description` | sec: `scorer = "task-native"`, "workbuddy LLM judge and diff_capture are not used" |
| `[verifier]` (office) | `schema`, `engine` | `workbuddy.verifier.v1`, `composite` |
| `[runtime]` | `harness_delivery`, `requires_harness_mount`, `base_image`, `[runtime.harness_delivery_by_harness]` | sec: `split-mount`; office: `harness-free` |
| `[layout]` | `task_root`, `environment`, `tests`, `verifier_entry`, `diff_capture`, `workspace_archive`, `grading_tests`, `gold`, `judge_config` | sec: `diff_capture = "none"`; office: `diff_capture = "git"` |

For a newly proposed subset, `[scoring].scorer` must be declared explicitly so
the correct verifier path is chosen; routing a `task-native` dataset through
`CompositeVerifier` raises `VerifierContractError` (documented in
`configs/bench/wb-bench-sec-v1.0.yaml`). `configs/README.md` lists the current
entry point per dataset.

## 7. Materials, licensing and contamination

- The maintainer answer in [#42](https://github.com/Tencent/workbuddy-bench/issues/42)
  states that Tencent-published task statements and input files in
  `wb-bench-office-v1.0` are governed by the **License Terms of WorkBuddy Bench**,
  and that third-party materials individually marked with their own licence must
  follow that licence. Clause 0 excludes use within the EU; clauses 2 and 4
  cover copying and redistribution (redistribution must include a copy of the
  licence text).
- #36 asks for **desensitised public data**, a **standardised task definition**
  and **Docker automatic scoring scripts** that the team can test. Materials
  must therefore be publicly redistributable or desensitised: no private
  prompts, raw traces, company code, credentials, or non-redistributable
  third-party assets.
- The construction should resist deriving the answer from publicly available
  write-ups. The maintainer note in [#9](https://github.com/Tencent/workbuddy-bench/issues/9)
  says only a small subset of tasks traces to a public upstream commit, that
  those tasks were adapted (the original commit diff is not the gold patch), and
  that network-based retrieval is a first-class concern for the next iteration.

## 8. Submission acceptance checks (proposed)

These are the three automatic checks proposed in the #36 discussion for **every
new task**. They extend, rather than replace, the maintainer's own review:

| # | Check | Catches |
| --- | --- | --- |
| (a) | `solution/solve.sh` (the oracle) reaches the declared `expected_max_score` | broken environment, unbuildable image, unreachable thresholds ([#19](https://github.com/Tencent/workbuddy-bench/issues/19) mechanism 2, [#31](https://github.com/Tencent/workbuddy-bench/issues/31)) |
| (b) | the example JSON / field set **demonstrated in `instruction.md`**, submitted as an answer, receives the score the instruction declares | field-contract mismatches such as #19; verifiers that never read a documented field |
| (c) | a no-op answer and a deliberately corrupted answer must **not** reach the maximum | incomplete verifier coverage ([#2](https://github.com/Tencent/workbuddy-bench/issues/2), [#32](https://github.com/Tencent/workbuddy-bench/issues/32)) and early-abort score inflation ([#6](https://github.com/Tencent/workbuddy-bench/issues/6), fixed by [#8](https://github.com/Tencent/workbuddy-bench/pull/8)) |

Supporting evidence worth attaching to a submission: the per-component score
dict before/after any verifier change, a negative control using an
alias-equivalent answer, and a repeated-run determinism check. The offline
reproduction style used for #19 / #26 in
`scripts/dataset/patches/README.md` is a useful template.

Relationship to existing tooling: `check-instruction-contract.py` (#55) covers
rule 1–3 statically; `check-verifiers.py` from
[#37](https://github.com/Tencent/workbuddy-bench/pull/37) probes groundtruth
self-consistency; `scripts/dataset/patches/` fixes files inside a **published**
archive and is not a channel for new tasks. None of these tools is a gate today;
the table is a proposal for the co-construction mechanism, aligned with the
four-layer convention discussed in #36.
