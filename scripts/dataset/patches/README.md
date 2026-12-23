# Dataset patches

Datasets are not tracked in git (see `datasets/README.md`); they ship as archives
on HuggingFace. Fixes to dataset files are recorded here as patches against the
published archive, so they can be reviewed in git before the archive is rebuilt
and re-uploaded.

Apply after downloading (from the repo root):

```bash
./scripts/dataset/fetch-dataset.sh code
git apply scripts/dataset/patches/wb-bench-code-v1.0-issue31.patch
```

Once the HuggingFace archive and `SHA256SUMS` include a fix, its patch no longer
applies and should be removed.

## `wb-bench-code-v1.0-issue31.patch`

Fixes [#31](https://github.com/Tencent/workbuddy-bench/issues/31): two tasks
scored 0 for every agent, including the gold patch.

- `feature-medium-add_support_for_dependencies`: the Dockerfile installed
  `anyio` and `pytest` unpinned. The repo runs pytest with warnings as errors, so
  anyio>=4.15 (`anyio.abc.BlockingPortal` alias deprecated) and pytest>=9.1
  (`CallSpec2` deprecated) break test collection. Pinned `anyio<4.15` and
  `pytest<9.1`.
- `bug_fix-medium-properly_render_double_braces`: `tests/conftest.py` writes
  `subcover.pth` into site-packages, which the non-root verifier user (`dev`)
  cannot do. site-packages is now `chmod 1777` (sticky: new files allowed,
  installed files cannot be removed).
- `shared/verifier/rule.py`: the prepare step now also writes
  `/logs/verifier/pre_injected_agent.patch`, the pre-injection snapshot of the
  agent's changes that `tests/test_requires_test_changes.py` reads. The shared
  verifier never wrote it, so that test always failed. That capped
  `add_support_for_dependencies` at 0.75 even after the environment fixes.

Checked end to end: the image built from the Dockerfile, a `dev` user, then the
shared verifier's own prepare and judge commands run as `dev`:

| Task | gold before | gold after | no-op after |
|------|------------:|-----------:|------------:|
| add_support_for_dependencies | 0.0 | 1.0 | 0.0 |
| properly_render_double_braces | 0.0 | 1.0 | 0.25 |


## `wb-bench-sec-v1.0-issue20.patch`

Fixes [#20](https://github.com/Tencent/workbuddy-bench/issues/20): the shared `_str_eq_or_in` matcher accepted a CWE identifier that is a prefix of another (`CWE-78` satisfying `CWE-787`) and rejected an equivalent formula fragment when only spaces changed (`(h_A-h_B)` vs `(h_A - h_B)`).

Applies the corrected helper to all 27 byte-identical `tests/verify_findings.py` copies:

- CWE identifier candidates match only as whole tokens (a bare prefix never satisfies a longer identifier).
- Non-identifier candidates keep the original substring semantics, plus whitespace-normalized containment for spacing-equivalent formulas.

Checked end to end, in a network-disabled container with the unmodified runner contract:

| case | input | component | before | after |
|---|---|---|---:|---:|
| prefix identifier | `CWE-78` (expected `CWE-787`) | cwe_correct | 1 | 0 |
| spacing variant | `(h_A-h_B)` (expected `(h_A - h_B)`) | flag_correct | 0 | 1 |
| exact identifier | `CWE-787` | cwe_correct | 1 | 1 |
| spaced formula | `(h_A - h_B)` | flag_correct | 1 | 1 |

Groundtruth self-consistency across all 27 verifiers: frozen vs patched produce identical rewards for each task's own answer key (27/27), so the patch changes verdicts only on the two buggy shapes.
