# 新增 Research 文章

在 `blog-src/<slug>/` 中维护文章源文件：`meta.json` 放发布日期、标题、摘要和封面路径，`body.zh.html` 放中文正文，`body.en.html` 放可选的英文正文。目录页由构建脚本生成，无需手动插入卡片或指定卡片大小。

中英文共用的插图可以放在 `static/img/research/<slug>/`，正文用同一个站点绝对路径引用。`cover` 同时用于分享卡片和目录封面的回退图，请使用 ASCII 文件名的 PNG 或 JPEG；如另有 WebP，可在 `cover_webp` 填写路径，目录会优先加载它。

## 目录排序与卡片大小

中英文目录使用同一份文章列表。`meta.json` 的 `date` 是**发布日期**，请写成 `YYYY-MM-DD`。文章按该日期从新到旧排列；修改正文不改变顺序。同日发布多篇时，可用 `research_order` 指定先后：数值小的在前，未设置的排在当天已设置的文章之后。草稿可设 `"listed": false`，不占目录位置。

研究与资源共用双列布局，手机每行一张卡片。封面来自作者的原图。放在文章目录里的 SVG 也可以直接填写在 `cover` 字段。卡片将标题中的副标题另起一行，底部显示发布日期和作者。

## 编辑 Pro 概览与研究文章

两个页面都在对应目录的 `body.zh.html` 和 `body.en.html` 中维护正文。在每个 `<h2>` 后补充段落、列表或示例。中英文的同一章节共用相同的 `id`，方便切换语言后定位。

| 页面 | 源目录 | 内容 |
| --- | --- | --- |
| Pro 概览 | `blog-src/pro-overview/` | 数据集介绍、任务来源与分布、数据格式和示例 |
| Pro 研究文章 | `blog-src/workbuddy-bench-pro/` | 设计动机、任务构建、评测流程、评分与结果分析 |

保存后在仓库根目录运行 `python3 blog-src/build.py`。构建会覆盖生成的页面，请直接编辑上述源文件。

## 站点构建

`site_layout.py` 生成站点共用的页头、导航和评测集目录。Pro 首页、Pro 概览（`pro-overview.html`）与资源页由脚本生成。基础版榜单、基础版概览（`overview.html`）及子集保留中文 HTML 模板，构建时同步导航、元数据、榜单、英文页面和旧地址跳转。Slides 的两种语言各自维护正文。

`pro-example.json` 存放 Pro 模拟数据。总榜按文件顺序展示模型，`scores` 依次为基础分和加分，均显示两位小数。基础分向左延伸，加分向右延伸，两侧使用同一比例尺。

每个模型的 `charts` 分别存放 Code、Web、Office 的基础分和加分，独立于总榜。三图共用纵向比例尺，各自按堆叠高度降序排列。深绿表示基础分，浅绿表示加分。`pro-charts.js` 只在首页加载，支持悬浮、点按和键盘查看详情。发布前请替换总榜和三张图的模拟数据，核对模型顺序、框架版本和思考档位，更新模拟提示和页面描述。

首页、Pro 概览与研究页共用 `workbuddy-bench-pro/meta.json` 的文章标题和封面。研究页首张卡片横跨两列，封面与普通卡片等高，白底区域预留日期和作者。设有 `"placeholder": true` 时，**填写的正文也会显示在页面上**，页尾标注筹备状态，暂不显示署名与日期，文章不进入站点地图。正式发布时补齐两种语言的正文、摘要、作者和发布日期 `date`，移除 `placeholder`。研究页只展示一次这篇文章。

基础版实测结果来自 `roster.js`、`data.js` 和 `app_v2.js`。基础版总榜与 Token 效率图只展示 CodeBuddy Code 的数据。总榜直接显示表头，窄屏的翻列按钮位于模型列表头。原双框架选项卡、对比结论和图例代码以注释形式保留在 `app_v2.js` 和 `base.html` 中。

Code、Web、Office、Security 子集各自对比 CodeBuddy Code 与 Claude Code。构建时按各子集最新高置信度快照筛选两个框架均有成绩的公开模型，优先采用 think 分数，按 CodeBuddy Code 得分降序排列。

`model-display.js` 统一管理 Pro 总榜和子图、基础版、各子集及围棋文章的模型图标。`marks` 把品牌名映射到图形 ID 和颜色。`static/img/bench/models.svg` 只收录实际使用的 [LobeHub Icons](https://lobehub.com/icons)，上游版本与 MIT 许可见同目录的 `LICENSE.txt`。增加模型时只需将对应的 24 × 24 单色 SVG 路径放入独立的 `symbol`，再补上映射。数据中的模型标识保持原样。

首页跳转到内页时，`site.js` 在当前标签页记录页头还需收起的高度。内页在首次绘制时接续收起动作，原生链接、返回和滚动位置保留。开启“减少动态效果”时直接使用紧凑页头。页面按语言预载本地字体，鼠标停留时最多预取三个站内链接，省流模式下跳过预取。

`wbds-chrome.css` 管理共用布局与字体，`blog.css` 管理三个主入口，`blog-post.css` 管理文章排版，`wbds-detail.css` 管理子集详情和双框架对比。全站页头共用 `brand.svg`，首页滚动收起后与内页使用相同的紧凑状态。`static/img/bench/` 存放独立导出的紧凑标志、分享图、Pro 标志解构图和三张资源图。字体子集和开源许可在 `static/fonts/`，新字形可回退到系统字体。

中文首页、Pro 概览、研究目录和资源页共用较小的 `notosanssc-ui.woff2`，其余页面继续使用原字库。更新这四页文案后，如需刷新字体子集，可在构建完成后使用安装了 FontTools 和 Brotli 的 Python 运行以下命令。未收录的字形会回退到系统字体。

```sh
cat index.html pro-overview.html research/index.html resources.html | \
  python3 -m fontTools.subset static/fonts/notosanssc.woff2 --text-file=/dev/stdin \
  --flavor=woff2 --output-file=static/fonts/notosanssc-ui.woff2
```

在仓库根目录运行以下命令，生成页面并检查结果：

```sh
python3 blog-src/build.py
python3 blog-src/build.py --check
```
