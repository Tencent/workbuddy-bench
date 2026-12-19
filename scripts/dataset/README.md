# Dataset tooling

Helpers for working with the subsets shipped as HuggingFace archives (see
`../../datasets/README.md` and `fetch-dataset.sh`).

| tool | purpose |
|---|---|
| `fetch-dataset.sh` | download a subset, verify it against `SHA256SUMS`, extract into `datasets/` |
| `patches/` | reviewed fixes against the published archive, applied after download |
| `check-instruction-contract.py` | check that the JSON schema shown in a task's `instruction.md` is actually understood by that task's verifier |

## `check-instruction-contract.py`

A task's instruction and its verifier are a contract. When they disagree, an
agent that follows the instruction literally can be capped at a fraction of the
score for reasons unrelated to capability. Because verifiers live inside the HF
archives, these mismatches are not visible in git until someone files a patch.

The check is **static, deterministic and offline** — it does not modify any
verifier, any answer key, or the published archive, and needs no model
credentials.

```bash
./scripts/dataset/fetch-dataset.sh sec
python3 scripts/dataset/check-instruction-contract.py \
    --dataset datasets/wb-bench-sec-v1.0
python3 scripts/dataset/check-instruction-contract.py \
    --dataset datasets/wb-bench-sec-v1.0 --replay --json report.json
python3 scripts/dataset/check-instruction-contract.py --self-test
```

What it reports per task:

- **`field_contract_mismatch`** — the instruction example demonstrates a field
  the verifier never reads, while the verifier reads a differently named alias
  of it (e.g. `idea` vs `exploit_idea`). The verifier's field set is collected
  by AST, so nothing is executed. Only containment-shaped aliases count; an
  unread field with no such relative is an **`unread_decorative_fields`**
  advisory (e.g. `vuln_files`), never a violation.
- **`unreachable_threshold`** — a groundtruth line range wider than the audited
  file, where the verifier's proportional overlap threshold exceeds every real
  line in that file. Threshold expansion mirrors the shipped
  `_vuln_lines_match`. A missing source file is skipped rather than guessed.
- **`--replay`** (optional) runs the frozen verifier in a disclosed local
  path-shim (only its three absolute path literals rewritten) and reports its
  own `reward.txt`. This is evidence only: instruction examples contain
  placeholder values, so a low replay score can reflect placeholder content as
  well as the field contract. Exit status is decided by the static probes.

Exit status: `0` no violation, `1` violation(s) found, `2` usage/environment
error. `--self-test` verifies the probes themselves against synthetic fixtures,
including a negative control for decorative fields.

### Scope and relationship to other tools

This covers the verifier family that reads a `findings.json` document via
`tests/verify_findings.py` (or `tests/verifier.py`). Tasks whose deterministic
grading lives in `tests/grading/eval_core.py` are skipped, not silently
misjudged.

It complements `check-verifiers.py` from #37: that tool probes *groundtruth
self-consistency* (feeding the answer key back to the verifier), which by design
cannot see an instruction-schema mismatch — its documented `trigger_correct`
limitation is exactly this class. This tool probes the *instruction schema* side
of the contract. It does not replace the patch convention in `patches/`: it
finds contract shapes, while a patch fixes them.
