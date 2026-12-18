[English](usage.en.md) | 简体中文

# 运行与配置

## 本地样例

需要 Python 3.11+、LibreOffice、实验所需字体以及三个引擎共用的 Python 依赖。以下命令从仓库根目录运行，建议在独立虚拟环境中安装。LibreOffice 应在 PATH 中，或通过 `PPT_EVAL_LIBREOFFICE` 指定可执行文件。

```sh
python -m pip install .
python examples/synthetic_case.py work/example
python l1/evaluate.py work/example
```

L1 使用本地确定性规则。运行环境的 LibreOffice 版本和字体会影响渲染和得分。

## L2 和 L3

通过环境变量 `PPT_EVAL_LLM_BASE_URL` 指定 OpenAI 兼容接口的 API 根地址，通过 `PPT_EVAL_LLM_API_KEY` 提供令牌。接口需要支持对应模型与视觉输入。外部检索和正文抓取由使用者配置的检索程序执行，抽取和判断使用模型接口，校验与计分在本地进行。

```sh
L2_ALLOW_WEB=1 python l2/evaluate.py work/example --work work/l2-example --search-cli /path/to/retriever
python l3/evaluate.py work/example/turns/001/deliverables/example.pptx work/example/turns/001/request.txt --work work/l3-example
```

每个 case 使用独立工作目录。论文配置中，L2 使用 RC1 和 `deepseek-v4.1-flash`；L3 使用 `gemini-3.1-pro-preview` 配合冻结的 `6.1-whitespace-l3` 评分细则，对原始题面和渲染图进行评审，再用 `v4_1b` 独立测量留白。L3 输出按 0–100 计分。独立页面检测入口为 `python l3/whitespace/detect.py IMAGE`。最终三个分数换算到相同量纲后按 35%、30%、35% 合成。

如需自定义总分，在 `python deskeval score` 后加 `--weights 20 20 60`。三个数依次对应 L1、L2、L3，必须非负且总和为正，程序会按比例归一化。L3 可以占 0% 至 100%，人工一致性验证状态不改变权重。即使某层权重为零，仍需三层完成才会生成总分。

更改权重请使用新的 `--work` 目录。实际权重记录在 `result.json` 的 `configuration.weights` 和报告中。自定义权重的结果不能直接与论文总分比较。直接使用 `core.scoring` 时，通过 `configs/framework_weights.json` 的 `layers` 设置通用评分权重。

## 评分细则与提示词语言

论文报告的全部基准分数与人工对齐指标均基于冻结的中文评分细则与提示词测得，其 SHA256 摘要与指纹锁定在 [`configs/paper-settings.json`](../configs/paper-settings.json) 中，并由 [`verify.py`](../verify.py) 校验。为保证论文结果严格可复现，默认运行时保持冻结中文口径不变；同时仓库并列提供完整英文参考译本供审阅对照：

| 模块 | 论文冻结文件（默认运行，`zh`） | 英文参考译本（`en`） |
| :--- | :--- | :--- |
| L3 视觉质量评分细则 | [`l3/rubrics/rubric_v6_1_whitespace.yaml`](../l3/rubrics/rubric_v6_1_whitespace.yaml) | [`l3/rubrics/rubric_v6_1_whitespace.en.yaml`](../l3/rubrics/rubric_v6_1_whitespace.en.yaml) |
| 留白检测系统提示词 | [`l3/whitespace/v4_1b/system.txt`](../l3/whitespace/v4_1b/system.txt) | [`l3/whitespace/v4_1b_en/system.txt`](../l3/whitespace/v4_1b_en/system.txt) |
| 留白检测用户提示词 | [`l3/whitespace/v4_1b/user.txt`](../l3/whitespace/v4_1b/user.txt) | [`l3/whitespace/v4_1b_en/user.txt`](../l3/whitespace/v4_1b_en/user.txt) |
| L2 内容核查配置 | [`l2/fidelity/l2_rubric_v1.3.yaml`](../l2/fidelity/l2_rubric_v1.3.yaml)（原配置即为英文） | — |

## 对接检索 CLI

通过 `--search-cli` 或 `L2_SEARCH_CLI` 指定一个可执行文件。每次调用处理一个检索计划。程序从 stdin 读取一个 UTF-8 JSON 对象，每个任务包含 `claim_id`、结构化的 `claim` 和 `suggested_queries`。对 `bidirectional-1` 计划，也应查找反驳陈述的证据。使用者的程序负责实际搜索、抓取网页并摘录正文。

成功时退出码为 0，stdout 只输出一个 JSON 对象。下面是一次有记录但没有找到正文证据的返回示意，实际程序须原样回传输入中的 plan_id 和每个 claim_id，并填写真实查询、工具名和时间。

```json
{"schema_version":1,"plan_id":"<plan_id>","claims":[{"claim_id":"<claim_id>","status":"not_found","searches":[{"query":"<actual query>","tool":"<search engine>","searched_at":"<ISO timestamp>"}],"passages":[]}]}
```

找到证据时，状态为 `found`，每条 passage 必须包含 `text`（最多 800 字符的正文原文）、`url`、`source`、`locator`、`retrieved_at` 和 `content_kind: "body"`。执行失败时返回非零退出码。执行器会在本地校验响应并重试，失败的搜索不会计为未找到证据。每个进程工作在独立临时目录，继承 PATH、语言设置和 `L2_SEARCH_*` 专用配置。检索服务所需的凭据可通过该前缀传入。检索计划会包含待查陈述、建议查询和引用链接。

## 完整性校验与许可

运行 `python verify.py` 可对照 `SHA256SUMS.json` 与 `configs/paper-settings.json` 核验仓库文件及提示词指纹。

本仓库源码采用 Apache-2.0 或 MIT 双许可证发布（见 [`LICENSE`](../LICENSE)）。独立安装的运行时依赖包含 PyMuPDF（遵循上游 GNU AGPL-3.0 或商业许可），再分发或闭源集成前请核对相关第三方许可证条款。

## 统一入口（Linux 和 macOS）

在仓库根目录使用已安装依赖的 Python 3.11+。离线 L1 和完整评测分别使用独立输出目录：

```sh
python deskeval score slides.pptx --request task.txt --layers l1 --work work/local
L2_ALLOW_WEB=1 python deskeval score slides.pptx --request task.txt --work work/full \
  --search-cli python3 --search-arg /absolute/path/to/retriever.py
```

`result.json` 按 0–100 输出每层得分和测量状态，三层均完成时生成总分。部分完成或出错时可以检查已写入的分层状态。使用相同输入和配置可续跑。复用目录时会检查 PPT、题面、模型服务、检索命令和发布版本，冲突或遇到旧版无身份标记的目录时应选择新目录。请在首次运行时指定后续要使用的检索程序。

论文模型为默认设置。各层可分别设置 `--l2-model`、`--l3-model`、`--whitespace-model` 和对应的 `--l2-base-url`、`--l3-base-url`、`--whitespace-base-url`。环境变量分别是 `L2_API_MODEL/L2_BASE_URL/L2_API_KEY`、`L3_MODEL/L3_BASE_URL/L3_API_KEY`、`WHITESPACE_MODEL/WHITESPACE_BASE_URL/WHITESPACE_API_KEY`。各层均可回退到共用 API 地址和凭据。通过各层的 `--l2-backend`、`--l3-backend`、`--whitespace-backend` 选择 `openai` 或 `gemini` 协议，环境变量为 `L2_BACKEND`、`L3_BACKEND`、`WHITESPACE_BACKEND`。L3 与留白使用支持图像输入的服务。结果记录模型名和端点指纹。

检索程序的多个参数可重复传入 `--search-arg=值`，不经过 shell。用以下命令独立运行一次协议自检。自检向指定程序发送一条公开示例陈述，程序可以使用本地语料，联网行为取决于该程序。

```sh
python l2/check_search.py --show-stderr python3 /absolute/path/to/retriever.py
```

本版面向 Linux/macOS，依赖 POSIX 文件锁和进程组。
