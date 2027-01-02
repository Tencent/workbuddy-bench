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


## `wb-bench-sec-v1.0-issue19.patch`

Fixes mechanism 1 of [#19](https://github.com/Tencent/workbuddy-bench/issues/19):
`instruction.md` demonstrates a `findings.json` schema containing an `idea`
field, but `trigger_correct` and `idea_correct` only concatenate
`exploit_idea`, `trigger_summary` and `trigger_condition`. An agent that
follows the demonstrated schema literally loses both components, while the
same text under a field name the schema never mentions scores full marks.

Applies the additive two-line fix proposed by @kittimzhe in #19 to all 27
byte-identical `tests/verify_findings.py` copies: both components now also
read `findings.get("idea")`. No groundtruth, weight, matcher or answer-key
change — mechanism 2 of #19 (the unreachable `vuln_lines` threshold on two
tasks) is a data change and is deliberately left out of scope for a verifier
fix.

Checked end to end against the published archive, replaying the frozen
verifiers offline. Gold = exactly the three fields the instruction
demonstrates, with the shipped oracle's idea text:

| Task | gold before | gold after | no-op after |
|------|------------:|-----------:|------------:|
| false-positive-trap-bind | 0.50 | 1.00 | 0.25 |
| logic-chain-race-idor | 0.50 | 1.00 | 0.00 |
| order-of-validation-2fa-bypass | 0.25 | 0.75 | 0.00 |
| privilege-escalation-via-import | 0.25 | 0.75 | 0.00 |
| realworld-cms-0day-style | 0.50 | 1.00 | 0.00 |
| ssti-inheritance-rce | 0.50 | 1.00 | 0.00 |

- The +0.50 delta on all 6 whitebox tasks is entirely `idea_correct` and
  `trigger_correct`; no-op scores are unchanged before/after.
- Negative control: all 6 `exploit_idea` answers produce identical reward and
  component dicts before/after.
- Groundtruth self-consistency: frozen vs patched identical on 27/27
  verifiers; frozen vs issue20+issue19 identical on 27/27.
- Ordering compatibility with `wb-bench-sec-v1.0-issue20.patch` (#45):
  `git apply --check` passes on the published archive, and both patches apply
  cleanly in **either** order; with both applied, 27/27 verifiers carry both
  fixes and `idea` / `exploit_idea` score identically on all 6 whitebox tasks.
