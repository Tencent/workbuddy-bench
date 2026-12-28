<div align="center">

English | [简体中文](README.zh-CN.md)

# DeskEval-Slides: A Production-Aligned, Fine-Grained Benchmark for AI Presentation Generation

[![Dataset](https://img.shields.io/badge/Dataset-WorkBuddy%20Bench-FFD21E)](https://huggingface.co/datasets/tencent/workbuddy-bench/tree/main)
[![arXiv](https://img.shields.io/badge/arXiv-DeskEval%20Slides-b31b1b?logo=arxiv&logoColor=white)](https://arxiv.org/pdf/2612.31455)

</div>

## Overview

Automatically generated presentations must satisfy user instructions, ground claims in reference materials, and organize content into clear, readable slides. Text overflow, contradictions against source data, missing charts, and cross-slide visual inconsistency degrade usability along distinct dimensions. A single overall impression score offers limited signal for localizing specific defects or guiding system improvement.

**DeskEval-Slides** targets real-world presentation workflows by connecting task instructions and reference attachments to the final editable slide deck. It evaluates presentations across three fine-grained layers—**structural quality (L1)**, **content reliability (L2)**, and **visual quality (L3)**—with diagnostic evidence traceable to specific slide regions and source materials.

### Key Features

- **Production-aligned tasks**: 192 English tasks spanning 8 professional and academic domains, including 100 attachment-grounded tasks (192 reference files in total).
- **Three-layer fine-grained evaluation**: Combines deterministic layout checks, source- and web-grounded content verification, and visual design and whitespace assessment into interpretable component scores.
- **Evidence-based diagnosis**: Links detected issues directly to slide regions, task requirements, and reference materials, supporting drill-down from deck-level scores to actionable defects.
- **Cross-model benchmark**: Evaluates 2,304 generated presentations across 12 agent configurations.

## Evaluation framework

[![Evaluation framework](docs/figures/pipeline.png)](docs/figures/pipeline.pdf)

DeskEval-Slides employs a three-layer progressive evaluation pipeline, with each layer scored on a 0–100 scale:

- **L1 (Structural Quality)**: Detects layout defects such as text overflow and element occlusion via local deterministic rules.
- **L2 (Content Reliability)**: Verifies factual accuracy and requirement coverage against task instructions, reference attachments, and retrieved web evidence.
- **L3 (Visual Quality)**: Evaluates single-slide design, cross-slide consistency, and deck-level organization by combining multimodal visual review with independent whitespace measurement.

The overall score aggregates the three layers as:

```text
Overall = 0.35 × L1 + 0.30 × L2 + 0.35 × L3
```

Models, renderer settings, scoring rubrics, and weights used in the paper experiments are specified in [configs/paper-settings.json](configs/paper-settings.json). While the evaluation runtime defaults to the frozen Chinese prompts pinned in `configs/paper-settings.json` for exact score reproduction, full English reference translations are provided for the [L3 visual rubric](l3/rubrics/rubric_v6_1_whitespace.en.yaml) and [whitespace prompts](l3/whitespace/v4_1b_en/) (see [Rubrics and prompt languages](docs/usage.en.md#rubrics-and-prompt-languages)).

## Benchmark statistics

| Dimension              | Count |
| ---------------------- | ----: |
| Total tasks            |   192 |
| Domains                |     8 |
| Tasks with attachments |   100 |
| Text-only tasks        |    92 |
| Reference attachments  |   192 |
| Evaluated models       |    12 |

## Benchmark results

Benchmark results for 12 agent configurations on DeskEval-Slides (0–100 scale, higher is better; 192 tasks per model, invalid decks scored zero; Overall = 0.35 × L1 + 0.30 × L2 + 0.35 × L3):

| Model                    | Valid / 192 |    L1 |    L2 |    L3 |   Overall |
| ------------------------ | ----------: | ----: | ----: | ----: | --------: |
| claude-opus-5-5          |         192 | 98.71 | 90.27 | 64.38 | **84.16** |
| gpt-6-astra              |         192 | 95.93 | 91.60 | 65.10 |     83.84 |
| gpt-6.1-sol              |         192 | 96.74 | 92.17 | 63.70 |     83.81 |
| hy4                      |         192 | 94.99 | 89.26 | 63.69 |     82.32 |
| deepseek-v4.1-flash-1017 |         192 | 95.68 | 84.49 | 65.52 |     81.77 |
| claude-sonnet-5-5        |         192 | 97.53 | 87.85 | 55.37 |     79.87 |
| hy4-flash                |         191 | 93.87 | 86.35 | 58.15 |     79.11 |
| kimi-k3                  |         188 | 94.40 | 84.68 | 54.00 |     77.35 |
| glm-5.3-flash            |         188 | 86.24 | 80.06 | 54.42 |     73.25 |
| qwen3.7-plus             |         191 | 92.19 | 82.45 | 39.66 |     70.88 |
| deepseek-v4-pro          |         187 | 88.45 | 82.40 | 43.17 |     70.79 |
| gpt-5.6-luna             |         139 | 61.13 | 61.75 | 36.39 |     52.66 |

## Dataset

The 192 English tasks are published on Hugging Face as [WorkBuddy Bench](https://huggingface.co/datasets/tencent/workbuddy-bench/tree/main). They span 8 domains: work reports, training, marketing, personal and academic presentations, strategic planning, product and company introductions, policy and process, and technology and data. Among them, 100 tasks include reference attachments and 92 are text-only tasks.

## Quick start

### Prerequisites

Install **Python 3.11+**, **LibreOffice**, and the fonts required for rendering presentations (Linux and macOS supported). Create a virtual environment and install dependencies from the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

### Run a synthetic example (L1)

```sh
python examples/synthetic_case.py work/example
python l1/evaluate.py work/example
```

### Evaluate a custom presentation

Prepare a UTF-8 text file containing the original task instructions and run single-layer (e.g., L1) evaluation:

```sh
python deskeval score slides.pptx \
  --request task.txt --layers l1 --work work/local
```

For a WorkBuddy Bench task, replace `--request task.txt` with `--task-dir path/to/task`. The CLI reads `instruction.md` and, if present, `environment/workspace.tar.gz`. Use `--attachments path/to/refs` to supply a directory or a `.tar.gz` archive instead. Choose a new `--work` directory when inputs or settings change.

To run all three layers, configure a model endpoint (L3 and whitespace measurement require vision-capable multimodal models) and a retrieval CLI for web search and page fetching:

```sh
export PPT_EVAL_LLM_BASE_URL="https://your-api-endpoint/v1"
export PPT_EVAL_LLM_API_KEY="your-api-key"

L2_ALLOW_WEB=1 python deskeval score slides.pptx \
  --request task.txt --work work/full \
  --search-cli python3 --search-arg /absolute/path/to/retriever.py
```

#### Report language

`deskeval score` writes `deck.report.html` (standalone HTML) and `deck.scorecard.md` (Markdown) alongside `result.json` in the `--work` directory. Reports default to English (`--lang en`). For Chinese, run:

```sh
python deskeval score slides.pptx --request task.txt --layers l1 --work work/local-zh --lang zh
```

Source quotations and model observations keep their original language. Language does not affect scoring. Only complete three-layer runs have an overall score. Use separate output directories to keep both editions.

For model configuration, per-layer execution, resuming runs, and the retrieval CLI specification, see the [usage and configuration guide](docs/usage.en.md) ([简体中文](docs/usage.md)).

#### Scoring profiles (`paper` vs `calibrated`)

- `--profile paper` *(default)*: Strictly reproduces the `paper-192x12` scoring protocol (see `configs/paper-settings.json`).
- `--profile calibrated` *(or `DESKEVAL_PROFILE=calibrated`, recommended for everyday evaluation)*: Enables v1.1 false-positive and scoring calibrations on top of the paper baseline—exempting low-layer translucent bleed backgrounds in L1, exempting boundary and structural slides (`cover`/`agenda`/`section`/`closing`) from L3 `template_tendency`, adding native PPTX geometry counter-evidence gating and root-cause deduplication for L3 alignment claims, and applying L2 A+B scoring (`35/35/30` module deduction budgets and page-count-independent L2e severity deduction).

```sh
python deskeval score slides.pptx \
  --request task.txt --profile calibrated --work work/calibrated
```

## Repository structure

```text
deskeval              Unified evaluation entry point
core/                 Shared extraction, whitespace measurement, scoring and reports
l1/                   Structural checks and deterministic layout constraints
l2/                   Content reliability, retrieval and runtime rules
l3/                   Visual quality, rubrics and whitespace prompts
configs/              Paper settings, scoring weights and runtime defaults
examples/             Synthetic examples and demo scripts
docs/                 Usage guides and framework figures
tests/                Offline regression tests
```

Run `python -m unittest discover -s tests` after installing the engine. The tests exercise the CLI with simulated layer responses, check L1 scoring and L2 rule loading, and render a standalone report. No API keys are required. Run `python verify.py` separately to check the release inventory and hashes.

## Citation and license

If you find DeskEval-Slides useful for your research, please consider citing our work (the full paper link and formal BibTeX entry will be updated upon publication):

```bibtex
@article{deskeval-slides2026,
  title  = {DeskEval-Slides: A Production-Aligned, Fine-Grained Benchmark for AI Presentation Generation},
  year   = {2026},
  author = {Jiaxin Hong and Jian Hu and Kehan Wang and Yanpei Guo and Xinhao Zhong and Qianyu Li and Mengxuan Wu and Chonghua Liao and Hao Tan and Yinsong Liu and Yunfei Wu and Ziheng Qin and Yuhang Jiang and Xuanlei Zhao and Haiyang Guo and Wanbo Zhang and Zichang Tan and Mingjia Shi and Jason Li and Zheng Zhu and Shangchen Zhou and Kaijing Chen and Mingcai Jiang and Xiao Xiao and Weijie Chen and Zihan Xu and Ke Li and Yongxiang Hua and Zhixiang Wei and Xin Li and Xing Sun and Junyuan Hong and Yixiao Chen and Qiang Lin and Huazhe Xu and Atlas Wang and Haoyu Cao and Ruicheng Feng and Kai Wang},
  url={https://arxiv.org/abs/2612.31455}, 
  journal = {arXiv preprint arXiv:2612.31455},
}
```

Source code in this repository is dual-licensed under the [Apache License 2.0](LICENSE-APACHE) or the [MIT License](LICENSE-MIT), at your option (see [LICENSE](LICENSE)). The 192-task benchmark dataset is released under CC BY 4.0 for research and evaluation. External runtime tools and Python dependencies installed separately (including LibreOffice under MPL-2.0 and PyMuPDF under GNU AGPL-3.0 or its commercial license) remain governed by their respective upstream licenses.
