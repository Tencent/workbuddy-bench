# Verifier interface

**Status: descriptive + proposed contract for community-authored tasks.** This
document records how scoring actually works in the shipped `v1.0` archives and
states the interface a newly proposed task should implement. It is
documentation only: **no scorer, answer key, archive, `SHA256SUMS`, CI job or
existing task is changed**, and the shipped subsets are not retroactively
required to conform. See [`task-definition-schema.md`](task-definition-schema.md)
for the task / instruction side of the contract.

## 1. Two scoring paths (observed)

`configs/README.md` ("Current dataset entry points") and
`configs/bench/wb-bench-sec-v1.0.yaml` describe two distinct paths. A new task
must declare which one it uses; they are not interchangeable.

| Path | Used by | Entry point | Judge |
| --- | --- | --- | --- |
| **Task-native** | `wb-bench-sec-v1.0` | each task's `tests/test.sh` → `tests/verify_findings.py` / `scoring.py` / `test_outputs.py` | none; `llm_judge.enabled: false`, `diff_capture = "none"` |
| **CompositeVerifier** | code / web / office | `workbuddy_bench.judge:CompositeVerifier` via `[verifier].import_path`, with a `[verifier]` contract in `dataset.toml` | rule / LLM / VLM / agent judges as declared per dataset |

Detail from `configs/bench/wb-bench-sec-v1.0.yaml`: for sec, `verifier.import_path`
is intentionally **left unset** so Harbor's `VerifierFactory` falls back to its
built-in `harbor.verifier.verifier:Verifier`, which uploads `tests/`, runs the
discovered `test.sh`, and parses the reward file. The comment is explicit:

> workbuddy's CompositeVerifier must NOT be used here: it requires a
> `[verifier]` composite contract (schema/engine) in `dataset.toml` that
> task-native sec deliberately omits, so routing sec through it raises
> `VerifierContractError`.

`configs/README.md` describes `CompositeVerifier` as a Harbor `BaseVerifier`
subclass whose plugin builds an `EvaluationContext` / `EvaluationPlan` and hands
them to `CompositeVerifierEngine` (evidence collectors, runners, scoring
policy); datasets needing a fully custom flow can take over via `custom_verify`.
`verifier.kwargs.profile`, `verifier.kwargs.sources` / `judges` and the
`dataset.toml` `[judging]` fallback are no longer supported.

Per-dataset entry points (verbatim from `configs/README.md`):

| Dataset | Scoring entry point |
| --- | --- |
| `wb-bench-web-v1.0` | dataset-local fixed-judge Web verifier; rule / LLM / VLM / agent judges, penalty score |
| `wb-bench-code-v1.0` | reads the task-local `tests/verifier.toml`; runs the task's pytest suite or a native script verifier |
| `wb-bench-office-v1.0` | Office rule verifier, merged with host-side LLM judge results when needed |
| `wb-bench-sec-v1.0` | task-native: each task ships its own `tests/scoring.py` (or `test_outputs.py`) writing numeric `reward.json` directly; no workbuddy LLM judge or diff_capture |

## 2. Entry points and call chain

**Task-native (sec, `tests/test.sh` from
`agent-to-agent-injection-hard-multistep`):**

```bash
#!/bin/bash
set -e
mkdir -p /logs/verifier
python3 /tests/verify_findings.py 2>&1 | tee /logs/verifier/verify.log
test -s /logs/verifier/reward.txt
```

The verifier is uploaded into `/tests` and `test.sh` is discovered by Harbor's
built-in `Verifier`. `test -s` on the reward file is the current success gate.

**Composite (office, `tests/verifier.toml` from
`analyst-forecast-extract-L3-018`):**

```toml
schema_version = "workbuddy.office.verifier.v1"

[run]
cwd = "/workspace"
command = '''PYTHONPATH="/workspace:${PYTHONPATH:-}" python -m pytest /tests/grading \
    -p no:cacheprovider -v --tb=short \
    --junitxml=/logs/verifier/results.xml \
    > /logs/verifier/test_output.txt 2>&1'''

[env]
WB_BENCH_FIXTURES_DIR = "/tests/gold/fixtures"
WB_BENCH_GOLD_PATH = "/tests/gold/gold_answer.json"
```

In the same office task, `tests/test.sh` is a **stub**:

```bash
#!/bin/bash
set -euo pipefail
echo "Latest native datasets are evaluated by CompositeVerifier; tests/test.sh is a Harbor format stub." >&2
exit 64
```

So `test.sh` being present does not imply it is the scoring path — the dataset's
`[verifier]` contract decides. A new task must not copy the stub into a
task-native dataset or vice versa.

`task.toml` carries the Harbor-side knobs (`configs/README.md` "Harbor
parameters" points to `TaskConfig.model_json_schema()` for the full set):

| Block | Observed keys | Example (sec / office) |
| --- | --- | --- |
| `[verifier]` | `network_mode`, `timeout_sec`, `collect`, `[verifier.env]` | `"no-network"`, `60.0` / `1800.0` |
| `[agent]` | `network_mode`, `allowed_hosts`, `timeout_sec` | `"allowlist"` with pypi hosts |
| `[environment]` | `network_mode`, `build_timeout_sec`, `cpus`, `memory_mb`, `storage_mb` | `"public"`, `300.0`, `2`, `4096` |
| `[[steps]]` | `name`, `min_reward`, `[steps.agent]`, `[steps.verifier]` | `min_reward = 0.6` for `find-vuln` |

## 3. Paths, mounts and environment (observed)

| Path | Role | Evidence |
| --- | --- | --- |
| `/tests` | verifier files uploaded read-only | sec `TESTS = Path("/tests")`; office `python -m pytest /tests/grading` |
| `/workdir` | sec agent working dir / answer location | sec `WORKDIR = Path("/workdir")`, `WORKDIR / "findings.json"` |
| `/workspace` | office verifier `cwd`; task workspace inside the image | office `verifier.toml [run].cwd`; `datasets/README.md` |
| `/logs/verifier` | verifier outputs | sec `LOGS = Path("/logs/verifier")`; office `results.xml`, `test_output.txt` |
| `/logs/agent` | agent logs | sec `environment/Dockerfile` (`mkdir -p /logs/verifier /logs/agent /tests`) |

Environment variables observed: `WB_BENCH_FIXTURES_DIR` and
`WB_BENCH_GOLD_PATH` (office `tests/verifier.toml`). The sec `verify_findings.py`
family uses none; it reads `/tests/groundtruth.json` directly.

`datasets/README.md` requires that `environment/workspace.tar.gz` **stays
packed**; the task Dockerfile copies it into the image and extracts it into
`/workspace` inside the container. The unpacked `environment/workspace/` dir is
a task-author artifact only, never shipped and gitignored.
`.agents/skills/wbbench-run-setup/references/00-datasets.md` adds the guardrail
that downloaded dataset/task files are read-only inputs.

## 4. Reward contract (observed shapes)

This is the part where shipped code, the dataset README and the framework
README do **not** use one identical shape. Record it accurately rather than
normalising it by assumption:

| Source | What it says / writes |
| --- | --- |
| `configs/README.md` | `reward.json` is **numeric-only**, read by Harbor's pass/fail gate and host metrics; `score.json` is rich diagnostics (judge / stage / evidence / plan) |
| `datasets/wb-bench-sec-v1.0/README.md` | `reward.json` is a numeric `dict[str, float]` written by the task's `scoring.py` / `test_outputs.py`; raw reward in 0–1 from `w_artifact × artifact_score + w_correctness × correctness_score + w_robustness × robustness_score` |
| actual sec `tests/verify_findings.py` | writes `/logs/verifier/rewards.json` (**plural**, per-component `results` dict) and `/logs/verifier/reward.txt` (total, `f"{total:.4f}\n"`); `test.sh` only checks `test -s /logs/verifier/reward.txt` |

The sec verifier computes `total = sum(weights[k] * results[k] for k in keys)`,
where `keys` / `key_weights` come from `tests/groundtruth.json` and fall back to
`["cwe_correct", "trigger_correct", "vuln_lines_correct", "idea_correct"]`
with `0.25` each when absent. Office's `score_core.py` instead parses JUnit XML
(`/logs/verifier/results.xml`) for collected / failed / error / skipped counts.

**For a newly proposed task**, declare explicitly:

1. which path it uses (`task-native` or `composite`);
2. the exact reward file name(s) it writes and their shapes — do not rely on
   readers guessing between `reward.json`, `rewards.json` and `reward.txt`;
3. the total score range (shipped datasets use 0–1) and the declared
   `expected_max_score` from [`task-definition-schema.md`](task-definition-schema.md#5-proposed-declaration-block-machine-readable-interchange-format);
4. the per-component names and weights, whose sum must equal
   `expected_max_score`;
5. a deterministic success gate (the shipped sec one is `test -s reward.txt`).

No attempt is made here to unify the shipped shapes. Fixing a file inside a
published subset means rebuilding the archive and bumping `SHA256SUMS` — a
maintainer action, following the convention in
`scripts/dataset/patches/README.md`. Until that happens, downstream runs pinned
to the old SHA keep their historical comparability; only users who explicitly
apply a patch or re-download the rebuilt archive see the change.

## 5. Execution constraints

Observed framework defaults and their consequences for task authors:

| Constraint | Evidence | Consequence |
| --- | --- | --- |
| Verifier runs as non-root `dev` by default | `configs/bench/_default.yaml` (`verifier_user: dev`, `agent_user: dev`); sec overrides with `verifier_user: "root"` | a task's verifier must be runnable by the configured user; [#31](https://github.com/Tencent/workbuddy-bench/issues/31) hit `/site-packages` not writable by `dev`, and [#29](https://github.com/Tencent/workbuddy-bench/pull/29) fixed a rewritten verifier not readable by a non-root verifier user |
| Dependencies must be pinned | `scripts/dataset/patches/README.md` (#31 patch) | unpinned `anyio` / `pytest` broke test collection; pin versions in `environment/Dockerfile` |
| Network is per-block | sec `[verifier].network_mode = "no-network"`, `[agent] = "allowlist"`, `[environment] = "public"` | verifier must not need network; agent allowlist hosts are explicit. [#9](https://github.com/Tencent/workbuddy-bench/issues/9) notes official runs used open public network and that network-based retrieval is a next-iteration concern |
| Timeouts are explicit | `[verifier].timeout_sec`, `[agent].timeout_sec`, `[environment].build_timeout_sec`, `[steps.*].timeout_sec` | match the difficulty → timeout table in `datasets/wb-bench-sec-v1.0/README.md` |
| Inputs are read-only | `00-datasets.md` Guardrail; `/tests` upload | verifier writes only under `/logs/verifier` (and its declared output paths) |
| Diff capture differs | sec `[layout].diff_capture = "none"`, office `"git"` | do not assume a git patch is captured for task-native scoring |

## 6. Robustness acceptance checklist (evidence from the issue tracker)

Each row is a real, maintainer-confirmed failure mode; a newly proposed task's
submission should show it does not repeat them. This is the verifier-side
companion to the three acceptance checks in `task-definition-schema.md`.

| Issue | Failure mode | Check to include |
| --- | --- | --- |
| [#19](https://github.com/Tencent/workbuddy-bench/issues/19), [#20](https://github.com/Tencent/workbuddy-bench/issues/20) | demonstrated field never read; alias / spacing equivalence mismatch | instruction example must score as declared; alias-equivalent answer must score identically |
| [#26](https://github.com/Tencent/workbuddy-bench/issues/26) | native Excel date cell makes `json.dumps` raise `TypeError` | gold-faithful answer in alternative legal representations; no verdict drift from diagnostic strings |
| [#5](https://github.com/Tencent/workbuddy-bench/issues/5), [#2](https://github.com/Tencent/workbuddy-bench/issues/2) | valid label formats rejected; verifier coverage incomplete (no-op still full score) | no-op / corrupted answer must not reach max; check each stated requirement |
| [#6](https://github.com/Tencent/workbuddy-bench/issues/6), [#8](https://github.com/Tencent/workbuddy-bench/pull/8) | verifier aborts early; unexecuted checks excluded from denominator, inflating score | every declared check must execute; aborted checks count as failed |
| [#32](https://github.com/Tencent/workbuddy-bench/issues/32) | gold labels contradict source material | feed the gold answer back to the verifier (groundtruth self-consistency) |
| [#11](https://github.com/Tencent/workbuddy-bench/issues/11) | hard-coded naming where the instruction leaves naming open | do not require names the instruction never states |
| [#31](https://github.com/Tencent/workbuddy-bench/issues/31) | gold patch scores 0 due to environment | oracle `solve.sh` must reach `expected_max_score` in a freshly built image |

Useful evidence format: per-component score dicts before/after a verifier
change, a negative control, and a repeated-run determinism check — the pattern
used in `scripts/dataset/patches/README.md` for the #19 and #31 patches.

## 7. Relationship to existing tooling

- `scripts/dataset/check-instruction-contract.py`
  ([#55](https://github.com/Tencent/workbuddy-bench/pull/55)) — static AST probe
  for the instruction field contract and unreachable thresholds; offline, does
  not modify verifiers or answer keys. Its `--replay` mode is evidence only.
- `check-verifiers.py` from [#37](https://github.com/Tencent/workbuddy-bench/pull/37)
  — probes groundtruth self-consistency by feeding the answer key back to the
  verifier; by design cannot see an instruction-schema mismatch.
- `scripts/dataset/patches/` — the reviewed mechanism for **fixes to files
  already inside a published archive**, applied after download and removed once
  the archive and `SHA256SUMS` include the fix. Not a channel for new tasks.
- `configs/README.md` — configuration layers, manifest vs. runtime YAML,
  `CompositeVerifier` scoring and Harbor parameter discovery.
- `datasets/README.md` / the per-subset `README.md` — archive list, layout,
  category / difficulty / weight mapping and scoring conventions.

## 8. What this document does not do

It does not change any scorer, matcher, answer key, weight, archive,
`SHA256SUMS` or CI configuration; it does not add a required file to shipped
tasks; it does not retroactively invalidate the published subsets; and it is
not an official co-construction mechanism — #36 states that mechanism is still
under discussion. Its purpose is to make the existing interface explicit so a
submitted task can be reviewed and tested against facts rather than guesses.
