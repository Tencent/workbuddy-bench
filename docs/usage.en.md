English | [简体中文](usage.md)

# Usage and Configuration

## Local synthetic example

Requires Python 3.11+, LibreOffice, the fonts needed for rendering, and the shared Python dependencies across the three evaluation engines. Run the following commands from the repository root inside a dedicated virtual environment. LibreOffice should be available on `PATH` or specified via `PPT_EVAL_LIBREOFFICE`.

```sh
python -m pip install .
python examples/synthetic_case.py work/example
python l1/evaluate.py work/example
```

L1 uses local deterministic rules. Your LibreOffice version and installed fonts affect slide rendering and resulting scores.

## L2 and L3

Set `PPT_EVAL_LLM_BASE_URL` to an OpenAI-compatible API base URL and `PPT_EVAL_LLM_API_KEY` to your API key. Endpoints must support the target models and image inputs where required. External search and web page fetching are executed by a user-supplied retrieval CLI, claim extraction and judgment run via the model API, and citation validation and scoring run locally.

```sh
L2_ALLOW_WEB=1 python l2/evaluate.py work/example --work work/l2-example --search-cli /path/to/retriever
python l3/evaluate.py work/example/turns/001/deliverables/example.pptx work/example/turns/001/request.txt --work work/l3-example
```

Use a separate working directory per case. In the paper configuration, L2 uses RC1 with `deepseek-v4.1-flash`; L3 uses `gemini-3.1-pro-preview` with the frozen `6.1-whitespace-l3` rubric on the original task text and rendered slide images, combined with independent whitespace measurement (`v4_1b`). L3 outputs are reported on a 0–100 scale. To run standalone single-slide whitespace detection, execute `python l3/whitespace/detect.py IMAGE`. Once all three layers are on the 0–100 scale, the overall score is combined as 35% L1 + 30% L2 + 35% L3.

To customize the overall score, add `--weights 20 20 60` to `python deskeval score`. Supply nonnegative L1, L2 and L3 weights with a positive sum. They are normalized automatically. L3 can contribute 0–100% regardless of human alignment status. All three layers must still complete, even when one has zero weight.

Use a new `--work` directory when changing weights. The normalized weights appear in `result.json` under `configuration.weights` and in the reports. Custom totals are not directly comparable to paper totals. When using `core.scoring` directly, set `layers` in `configs/framework_weights.json` instead.

## Rubrics and prompt languages

All benchmark scores and human-alignment metrics reported in the paper were produced with the frozen Chinese rubric and prompts, whose SHA256 digests and fingerprints are pinned in [`configs/paper-settings.json`](../configs/paper-settings.json) and checked by [`verify.py`](../verify.py). Because translating LLM/VLM prompts can slightly shift borderline decisions, the evaluation runtime keeps the frozen Chinese files as its default for exact paper reproduction.

For inspection and audit, full English reference translations are provided alongside the frozen files:

| Component | Frozen paper file (runtime default, `zh`) | English reference translation (`en`) |
| :--- | :--- | :--- |
| L3 visual quality rubric | [`l3/rubrics/rubric_v6_1_whitespace.yaml`](../l3/rubrics/rubric_v6_1_whitespace.yaml) | [`l3/rubrics/rubric_v6_1_whitespace.en.yaml`](../l3/rubrics/rubric_v6_1_whitespace.en.yaml) |
| Whitespace system prompt | [`l3/whitespace/v4_1b/system.txt`](../l3/whitespace/v4_1b/system.txt) | [`l3/whitespace/v4_1b_en/system.txt`](../l3/whitespace/v4_1b_en/system.txt) |
| Whitespace user prompt | [`l3/whitespace/v4_1b/user.txt`](../l3/whitespace/v4_1b/user.txt) | [`l3/whitespace/v4_1b_en/user.txt`](../l3/whitespace/v4_1b_en/user.txt) |
| L2 fidelity config | [`l2/fidelity/l2_rubric_v1.3.yaml`](../l2/fidelity/l2_rubric_v1.3.yaml) (already in English) | — |

## Retrieval CLI protocol

Pass an executable via `--search-cli` or `L2_SEARCH_CLI`. Each invocation processes one retrieval plan read as a UTF-8 JSON object from `stdin`. Each item contains `claim_id`, a structured `claim`, and `suggested_queries`. For `bidirectional-1` plans, the retriever should also look for refuting evidence. Your executable is responsible for running web searches, fetching pages, and extracting body passages.

On success, exit with code `0` and write a single JSON object to `stdout`. Below is an example response when searches succeeded but no body passage was found; a real retriever must echo `plan_id` and every `claim_id` verbatim and populate the actual queries, tool name, and timestamps:

```json
{"schema_version":1,"plan_id":"<plan_id>","claims":[{"claim_id":"<claim_id>","status":"not_found","searches":[{"query":"<actual query>","tool":"<search engine>","searched_at":"<ISO timestamp>"}],"passages":[]}]}
```

When evidence is found, set `status` to `"found"`. Each entry in `passages` must include `text` (body excerpt up to 800 characters), `url`, `source`, `locator`, `retrieved_at`, and `content_kind: "body"`. Exit with a non-zero status code on execution failure. The runner validates responses locally and retries transient failures; failed searches are recorded explicitly rather than counted as missing evidence. Each subprocess runs in an isolated temporary directory and inherits `PATH`, locale variables, and `L2_SEARCH_*` environment variables (which can be used to pass search credentials). Retrieval plans include the claims to verify, suggested queries, and cited URLs.

## Verification and license

Run `python verify.py` to check repository files and prompt digests against `SHA256SUMS.json` and `configs/paper-settings.json`.

Source code is dual-licensed under Apache-2.0 or MIT (see [`LICENSE`](../LICENSE)). Runtime dependencies installed separately include PyMuPDF (governed by GNU AGPL-3.0 or its commercial license); please review upstream third-party license terms before redistribution or closed-source integration.

## Unified CLI (Linux and macOS)

Run from the repository root with Python 3.11+ and installed dependencies. Use separate working directories for offline L1 runs and full three-layer runs:

```sh
python deskeval score slides.pptx --request task.txt --layers l1 --work work/local
L2_ALLOW_WEB=1 python deskeval score slides.pptx --request task.txt --work work/full \
  --search-cli python3 --search-arg /absolute/path/to/retriever.py
```

`result.json` reports per-layer 0–100 scores and measurement statuses, and computes the overall score once all three layers complete. Partial or interrupted runs preserve per-layer state on disk and can be resumed with identical inputs and configuration. When reusing a working directory, `deskeval` verifies the deck, request text, model endpoints, retrieval command, and release version; choose a fresh directory if inputs change or if an older directory lacks identity metadata. Specify your intended retrieval CLI on the initial run.

Paper model names are used by default. You can override per-layer models and endpoints with `--l2-model`, `--l3-model`, `--whitespace-model` and `--l2-base-url`, `--l3-base-url`, `--whitespace-base-url` (or environment variables `L2_API_MODEL/L2_BASE_URL/L2_API_KEY`, `L3_MODEL/L3_BASE_URL/L3_API_KEY`, and `WHITESPACE_MODEL/WHITESPACE_BASE_URL/WHITESPACE_API_KEY`), each falling back to the shared `PPT_EVAL_LLM_*` endpoint and credentials. Select `openai` or `gemini` wire protocols via `--l2-backend`, `--l3-backend`, `--whitespace-backend` (or `L2_BACKEND`, `L3_BACKEND`, `WHITESPACE_BACKEND`). L3 and whitespace require vision-capable endpoints. Model names and endpoint fingerprints are recorded in the output metadata.

Pass multiple arguments to the retrieval executable by repeating `--search-arg=<value>` (invoked without a shell). Run a standalone protocol self-check with:

```sh
python l2/check_search.py --show-stderr python3 /absolute/path/to/retriever.py
```

This release targets Linux and macOS and relies on POSIX file locks and process groups.
