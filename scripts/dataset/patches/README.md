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
