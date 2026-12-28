<div align="center">

[English](README.md) | 简体中文

# DeskEval-Slides: A Production-Aligned, Fine-Grained Benchmark for AI Presentation Generation

[![Dataset](https://img.shields.io/badge/Dataset-WorkBuddy%20Bench-FFD21E)](https://huggingface.co/datasets/tencent/workbuddy-bench/tree/main)
[![arXiv](https://img.shields.io/badge/arXiv-DeskEval%20Slides-b31b1b?logo=arxiv&logoColor=white)](https://arxiv.org/pdf/2612.31455)

</div>

## 简介

自动生成的演示文稿需要同时满足制作要求、准确使用参考材料，并将内容组织成清晰可读的页面。文字溢出、数据与来源矛盾、图表缺失及跨页视觉不一致等问题，分别从不同维度影响演示文稿的实际可用性。单一的总体印象分难以定位具体缺陷，也难以指导生成系统持续改进。

**DeskEval-Slides** 面向真实办公演示文稿制作场景，将任务指令、参考附件与最终可编辑 PPT 关联起来，从**结构质量（L1）**、**内容可靠性（L2）**和**视觉质量（L3）**三个层级进行细粒度评测，并输出可追溯至页面区域与来源材料的诊断依据。

### 核心特性

- **真实制作场景**：包含 192 道英文任务，覆盖 8 类办公与学术领域，其中 100 道任务附带参考附件（共 192 份参考文件）。
- **三层细粒度评测**：结合本地确定性规则检测、内容与证据核查、视觉设计与留白评审，提供可解释的分项得分。
- **基于证据的缺陷诊断**：将具体问题精准关联至页面区域、任务指令与来源材料，支持从总分追溯至细粒度缺陷。
- **跨模型基准评测**：涵盖 12 个智能体配置，共评测 2,304 份演示文稿。

## 评测框架

[![Evaluation framework](docs/figures/pipeline.png)](docs/figures/pipeline.pdf)

DeskEval-Slides 采用三层递进式评测流水线，各层均采用 0–100 量纲：

- **L1（结构质量）**：基于本地确定性规则检测文字溢出、元素遮挡等版面缺陷。
- **L2（内容可靠性）**：对照任务要求、参考附件与外部检索证据核查内容准确性与完整性。
- **L3（视觉质量）**：结合多模态视觉评审与独立留白测量，评估单页设计、跨页一致性与整体组织结构。

综合得分按如下权重汇总：

```text
Overall = 0.35 × L1 + 0.30 × L2 + 0.35 × L3
```

论文实验所使用的模型、渲染器、评分细则与权重配置详见 [configs/paper-settings.json](configs/paper-settings.json)。评测运行时默认使用 `configs/paper-settings.json` 锁定的中文冻结配置以保证精确复现，同时并列提供 [L3 视觉评分细则英文参考译本](l3/rubrics/rubric_v6_1_whitespace.en.yaml) 与 [留白提示词英文参考译本](l3/whitespace/v4_1b_en/) 供审阅对照（详见[评分细则与提示词语言说明](docs/usage.md#评分细则与提示词语言)）。

## 数据统计

| 维度           | 数量 |
| -------------- | ---: |
| 任务总数       |  192 |
| 应用领域       |    8 |
| 带参考附件任务 |  100 |
| 纯文本任务     |   92 |
| 参考附件总数   |  192 |
| 评测模型数     |   12 |

## 实验结果

下表展示了 12 个智能体配置在 DeskEval-Slides 上的基准评测结果（分数范围 0–100，越高越好；每模型 192 题，无效 deck 计 0 分；总分 = 0.35 × L1 + 0.30 × L2 + 0.35 × L3）：

| 模型                     | 有效样本 / 192 |    L1 |    L2 |    L3 |        总分 |
| ------------------------ | -------------: | ----: | ----: | ----: | ----------: |
| claude-opus-5-5          |            192 | 98.71 | 90.27 | 64.38 |  **84.16** |
| gpt-6-astra              |            192 | 95.93 | 91.60 | 65.10 |      83.84 |
| gpt-6.1-sol              |            192 | 96.74 | 92.17 | 63.70 |      83.81 |
| hy4                      |            192 | 94.99 | 89.26 | 63.69 |      82.32 |
| deepseek-v4.1-flash-1017 |            192 | 95.68 | 84.49 | 65.52 |      81.77 |
| claude-sonnet-5-5        |            192 | 97.53 | 87.85 | 55.37 |      79.87 |
| hy4-flash                |            191 | 93.87 | 86.35 | 58.15 |      79.11 |
| kimi-k3                  |            188 | 94.40 | 84.68 | 54.00 |      77.35 |
| glm-5.3-flash            |            188 | 86.24 | 80.06 | 54.42 |      73.25 |
| qwen3.7-plus             |            191 | 92.19 | 82.45 | 39.66 |      70.88 |
| deepseek-v4-pro          |            187 | 88.45 | 82.40 | 43.17 |      70.79 |
| gpt-5.6-luna             |            139 | 61.13 | 61.75 | 36.39 |      52.66 |

## 数据集

192 道英文任务发布在 Hugging Face 的 [WorkBuddy Bench](https://huggingface.co/datasets/tencent/workbuddy-bench/tree/main)。覆盖工作汇报、培训、营销、个人与学术展示、战略规划、产品与公司介绍、政策与流程、技术与数据 8 类场景，其中 100 道任务附带参考附件，92 道为纯文本任务。

## 快速开始

### 环境依赖

运行环境需安装 **Python 3.11+**、**LibreOffice** 及演示文稿所需字体（支持 Linux / macOS）。在仓库根目录创建虚拟环境并安装依赖：

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

### 运行合成样例（L1）

```sh
python examples/synthetic_case.py work/example
python l1/evaluate.py work/example
```

### 评测自定义 PPT

准备包含原始制作要求的 UTF-8 文本文件，运行单层（如 L1）评测：

```sh
python deskeval score slides.pptx \
  --request task.txt --layers l1 --work work/local
```

评测 WorkBuddy Bench 任务时，可将 `--request task.txt` 换成 `--task-dir path/to/task`。命令会读取 `instruction.md`，并在存在 `environment/workspace.tar.gz` 时自动解包附件。也可用 `--attachments path/to/refs` 指定附件目录或 `.tar.gz` 压缩包。更换输入或配置后，请使用新的 `--work` 目录。

运行全部三层评测时，需配置模型服务（L3 与留白测量需要支持图像输入的多模态模型）及用于网页检索与正文抓取的检索 CLI：

```sh
export PPT_EVAL_LLM_BASE_URL="https://your-api-endpoint/v1"
export PPT_EVAL_LLM_API_KEY="your-api-key"

L2_ALLOW_WEB=1 python deskeval score slides.pptx \
  --request task.txt --work work/full \
  --search-cli python3 --search-arg /absolute/path/to/retriever.py
```

#### 报告语言

`deskeval score` 会在 `--work` 目录中生成 `result.json`、单文件报告 `deck.report.html` 和 Markdown 评分卡 `deck.scorecard.md`。报告默认使用英文（`--lang en`）。生成中文报告的示例：

```sh
python deskeval score slides.pptx --request task.txt --layers l1 --work work/local-zh --lang zh
```

引用证据与模型观察保留原文，报告语言不影响计分。仅当三层评测全部完成时才显示综合总分。如需同时保留两种语言的报告，请使用不同的输出目录。

更多模型配置、分层运行、断点续跑及检索 CLI 接口规范，请参阅[运行与配置文档](docs/usage.md)（[English](docs/usage.en.md)）。

#### 评分模式（`paper` 与 `calibrated`）

- `--profile paper`（*默认*）：严格复现论文 `paper-192x12` 打分口径（详见 `configs/paper-settings.json`）。
- `--profile calibrated`（或设置 `DESKEVAL_PROFILE=calibrated`，*推荐用于日常自测*）：在保留论文基线的基础上开启 v1.1 误报与计分校准——L1 豁免低图层半透明出血背景误报、L3 首尾页及封面/目录/章节/封底页豁免 `template_tendency` 并重归一化权重、L3 对齐误报启用 PPTX 原生几何反证门控与同根因去重、L2 启用 A+B 计分（intent/factual/organization `35/35/30` 扣分上限及不随页数稀释的 L2e 固定严重度扣分）。

```sh
python deskeval score slides.pptx \
  --request task.txt --profile calibrated --work work/calibrated
```

## 项目结构

```text
deskeval              统一评测入口
core/                 共用的解析、留白测量、计分与报告生成
l1/                   结构检查与确定性版面约束
l2/                   内容可靠性评测、检索与运行时规则
l3/                   视觉质量评测、评分细则与留白提示词
configs/              论文配置、评分权重与运行时默认值
examples/             合成样例与演示脚本
docs/                 使用文档与框架图示
tests/                离线回归测试
```

安装引擎后，运行 `python -m unittest discover -s tests` 即可离线测试，无需 API 密钥。测试使用模拟的分层结果检查命令行流程，并验证 L1 计分、L2 规则加载和单文件报告生成。另可运行 `python verify.py` 核对发布文件清单和哈希。

## 引用

如果 DeskEval-Slides 对您的研究有所帮助，欢迎引用我们的论文：

```bibtex
@article{deskeval-slides2026,
  title  = {DeskEval-Slides: A Production-Aligned, Fine-Grained Benchmark for AI Presentation Generation},
  year   = {2026},
  author = {Jiaxin Hong and Jian Hu and Kehan Wang and Yanpei Guo and Xinhao Zhong and Qianyu Li and Mengxuan Wu and Chonghua Liao and Hao Tan and Yinsong Liu and Yunfei Wu and Ziheng Qin and Yuhang Jiang and Xuanlei Zhao and Haiyang Guo and Wanbo Zhang and Zichang Tan and Mingjia Shi and Jason Li and Zheng Zhu and Shangchen Zhou and Kaijing Chen and Mingcai Jiang and Xiao Xiao and Weijie Chen and Zihan Xu and Ke Li and Yongxiang Hua and Zhixiang Wei and Xin Li and Xing Sun and Junyuan Hong and Yixiao Chen and Qiang Lin and Huazhe Xu and Atlas Wang and Haoyu Cao and Ruicheng Feng and Kai Wang},
  url={https://arxiv.org/abs/2612.31455}, 
  journal = {arXiv preprint arXiv:2612.31455},
}
```

## 许可协议

本仓库源代码采用 [Apache License 2.0](LICENSE-APACHE) 与 [MIT License](LICENSE-MIT) 双许可证发布，使用者可任选其一（详见 [LICENSE](LICENSE)）；192 题基准数据集按 CC BY 4.0 协议开放供研究与评测使用。用户自行安装的外部运行时工具及第三方 Python 依赖（如基于 MPL-2.0 的 LibreOffice、基于 GNU AGPL-3.0 或商业许可的 PyMuPDF）不随本源码仓库分发，仍遵循各自上游许可证条款。
