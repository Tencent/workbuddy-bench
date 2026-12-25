# 新增 Research 文章

在 `blog-src/<slug>/` 中维护文章源文件。将发布日期、标题、摘要和封面路径写入 `meta.json`，中文正文写入 `body.zh.html`，可选的英文正文写入 `body.en.html`。目录页由构建脚本生成，无需手动插入卡片或指定卡片大小。

中英文共用的插图可以放在 `static/img/research/<slug>/`，正文用同一个站点绝对路径引用。`cover` 同时用于分享卡片和目录封面的回退图，请使用 ASCII 文件名的 PNG 或 JPEG。如果有 WebP 版本，可在 `cover_webp` 填写路径，目录会优先加载它。

## 目录排序与卡片大小

中英文目录使用同一份文章列表。`meta.json` 的 `date` 是**发布日期**，请写成 `YYYY-MM-DD`。文章按该日期从新到旧排列，修改正文不改变顺序。同日发布多篇时，可用 `research_order` 指定先后。数值小的在前，未设置的排在当天已设置的文章之后。草稿可设 `"listed": false`，不占目录位置。

研究与资源共用自适应布局。内容区宽度达到 1120px 时排三列，较窄时排两列，手机每行一张卡片。封面来自作者的原图。放在文章目录里的 SVG 也可以直接填写在 `cover` 字段。卡片将标题中的副标题另起一行，底部显示发布日期和作者。

## 1.0 首页与导航

`site_layout.py` 生成页头、顶部导航和评测集目录。排行榜左侧目录链接到综合得分、分项得分、Token 效率和得分明细。概览及子集保留评测集目录，文章页保留阅读目录。

中文首页模板为根目录的 `index.html`。保留 `meta`、`shell`、`snapshot`、`updates`、`lb` 和 `more` 构建标记。构建脚本会更新这些区域，再同步英文页。概览与子集同样使用中文 HTML 模板。Slides 的中英文正文独立维护。资源页和研究列表由脚本生成。

首页底部「探索更多」的顺序、站内链接和中英文标题在 `site_layout.py` 的 `EXPLORE` 中维护。方形插图放在 `static/img/bench/explore/`。卡片始终排成一行，空间不足时可横向滚动，滚动条隐藏。

首页预告取研究列表首篇文章。更新记录合并其余公开文章和 `data.js` 中的榜单快照，按日期倒序列出最近四条。榜单更新标题取自 `_meta.generated`，日期格式为 `YYYYMMDD`。可在文章 `meta.json` 的 `zh` 和 `en` 中分别设置 `short_title` 作为更新记录的短标题。预告文章在待发布期间不显示日期。

`roster.js` 和 `data.js` 提供实测结果，`app_v2.js` 渲染 1.0 得分表。首页只展示 CodeBuddy Code。原双框架选项卡在 `app_v2.js` 中以注释保留。窄屏先显示 Avg，翻列按钮在模型列表头。

`leaderboard-chart.js` 与得分表共用 `SUMMARY`。综合得分图始终按 Avg 降序，取 Code、Web 和 Office 的算术平均值。Security 单独展示。切换分项时，分项图和得分表一起排序。纵轴按有效分数调整范围，缺测值不计入。悬停或用方向键选中模型可查看全部得分。

`token-efficiency.js` 使用 `TOKEN_STATS` 中同批运行的分数和输出量，需与榜单分别更新。浅灰区域按当前赛道全部实测点的输出量中位数和得分中位数划分。图表只依赖本地脚本。

三张图共用按 `vendor` 映射的机构配色。新增机构时在 `leaderboard-chart.js` 中补充色值，柱状图会自动混入白色。点击机构名、柱子或散点即可聚焦该机构，再次点击或按 Esc 恢复。高亮不影响排序、坐标轴和中位数。

Code、Web、Office 和 Security 页面保留原版的任务介绍与评测方法。成绩汇总在排行榜，构建时按各子集最新高置信度快照生成，优先采用 think 分数。

## 2.0 研究文章与榜单草稿

研究列表顶部的双列宽卡片来自 `blog-src/workbuddy-bench-2-0/`。封面为 `static/img/bench/construction.svg`。文章里的 `"featured": true` 用于置顶并跨两列，`"placeholder": true` 让筹备中的文章隐藏日期、署名和阅读目录，并从站点地图排除。旧的研究预览地址会跳到这篇文章。

发布时补齐中英文正文、署名、日期和摘要，移除 `placeholder`。如需恢复普通卡片，移除 `featured`。排行榜与资源下载仍使用 1.0，发布文章不会切换榜单或添加下载入口。

`blog-src/_v2/` 保存未发布的 2.0 榜单和概览，默认构建跳过该目录。

| 文件或目录 | 内容 |
| --- | --- |
| `overview/` | 中英文数据集介绍与章节 |
| `example.json` | 模拟数据，`scores` 记录基础分和加分，`charts` 记录三个场景的分项数据 |
| `layout.py`、`board.css`、`charts.js` | 榜单、概览、文章入口和分项图表的样稿 |

## 视觉与构建

`model-display.js` 统一管理总榜、Slides 及围棋文章的模型图标。`static/img/bench/models.svg` 只收录实际使用的 [LobeHub Icons](https://lobehub.com/icons)，保留多色图形的图层和渐变。上游版本和 MIT 许可见同目录的 `LICENSE.txt`。新增图标时补充对应的 `symbol` 和品牌映射，同时更新图标文件的缓存版本。

首页跳转到内页时，`site.js` 在当前标签页记录页头还需收起的高度。内页在首次绘制时接续收起动作，原生链接、返回和滚动位置保留。开启“减少动态效果”时直接使用紧凑页头。页面按语言预载本地字体，鼠标停留时最多预取三个站内链接，省流模式下跳过预取。

`wbds-chrome.css` 管理共用布局、颜色和字体。导航与选中态使用炭黑 `#171717`，浅灰底色为 `#F3F3F3`，品牌绿 `#277661` 用于标志和研究入口。`leaderboard.css` 管理排行榜、首页动态和图表，`blog.css` 管理研究与资源卡片，`blog-post.css` 管理文章排版，`wbds-detail.css` 管理子集详情。页头使用 `brand.svg`，独立的紧凑标志、分享图和资源图在 `static/img/bench/`。

中文首页、研究列表和资源页共用字体子集。更新文案后可在构建完成后用 FontTools 和 Brotli 刷新字体，缺少的字形会回退到系统字体。

```sh
cat index.html leaderboard-chart.js token-efficiency.js research/index.html resources.html | \
  python3 -m fontTools.subset static/fonts/notosanssc.woff2 --text-file=/dev/stdin \
  --flavor=woff2 --output-file=static/fonts/notosanssc-ui.woff2
```

在仓库根目录运行以下命令即可生成页面并检查结果。

```sh
python3 blog-src/build.py
python3 blog-src/build.py --check
```
