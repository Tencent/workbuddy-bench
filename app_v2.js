// Base leaderboard. The static build and the browser use the same model marks
// and score rendering. Score data and harness membership live in data.js and roster.js.

// The Base leaderboard displays CodeBuddy Code only.
const BASE_HARNESSES = {
  cbc: { label: "CodeBuddy Code", scores: "scores" },
  // claude: { label: "Claude Code", scores: "scores_cc" },
};

// ---- public model roster + tracks (single source: roster.js) ----
const PUBLIC_MODELS = (window.WB_ROSTER || []).filter(m => m.home !== false);
const TRACKS = window.WB_TRACKS;

const PLACEHOLDER = "—";

// ---- score helpers ----
// Score strings may carry multiple reasoning-mode runs, e.g.
// "92.51%(think) / 91.05%(nothink)". Policy: think is the default assumption —
// when a think value exists, use it (unmarked); only fall back to nothink when
// no think value is present for that cell.
const SCORE_PART_RE = /(\d+(?:\.\d+)?)\s*%\s*(?:\((think|nothink)\))?/g;
function parseScoreParts(v) {
  if (typeof v !== "string") return [];
  const out = [];
  let m;
  SCORE_PART_RE.lastIndex = 0;
  while ((m = SCORE_PART_RE.exec(v))) out.push({ v: parseFloat(m[1]), mode: m[2] || "" });
  return out;
}
// The value to display/sort/rank on: think value if present, else nothink,
// else the lone unmarked value.
function pctValue(v) {
  const parts = parseScoreParts(v);
  if (!parts.length) return null;
  const think = parts.find(p => p.mode === "think");
  if (think) return think.v;
  const nothink = parts.find(p => p.mode === "nothink");
  if (nothink) return nothink.v;
  return parts[0].v;
}
function trackHeaderLabel(t) { return t.short; }
function isHighConfidence(row) {
  return typeof row.notes === "string" && row.notes.trim().startsWith("HIGH confidence");
}
function primaryRow(bench) {
  if (!bench) return null;
  // Rows are chronological; the last HIGH-confidence row is the current scored snapshot.
  const hi = (bench.rows || []).filter(isHighConfidence);
  return hi.length ? hi[hi.length - 1] : null;
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

// ---- state ----
let BENCH = {};
let harness = BASE_HARNESSES.cbc;
let SUMMARY = null, MAXIMA = null, SORT = { key: "__avg", dir: -1 };

// ---- build summary ----
function buildSummary() {
  const cols = TRACKS.map(t => ({ track: t, row: primaryRow(BENCH[t.name]) })).filter(c => c.row);
  const rows = PUBLIC_MODELS.map(m => {
    const cells = {};
    let sum = 0, n = 0, anyCell = false;
    cols.forEach(c => {
      const map = m.real && c.row[harness.scores];
      const pv = map ? pctValue(map[m.key]) : null;
      if (pv != null) anyCell = true;
      if (pv != null && !c.track.preview) { sum += pv; n++; }
      // Column sorting and ties use displayed precision. Avg uses the original scores.
      cells[c.track.name] = pv == null ? null : Number(pv.toFixed(1));
    });
    return { model: m, cells, avg: n ? sum / n : null, cov: n, placeholder: !anyCell };
  })
  // Models with zero scores in the active harness view are dropped from the
  // board entirely (no all-"—" placeholder rows). Partial coverage still
  // shows, with "—" only for the missing tracks.
  .filter(r => !r.placeholder);
  const coreN = cols.filter(c => !c.track.preview).length;
  return { cols, rows, coreN };
}
function columnMaxima(summary) {
  const max = {};
  summary.cols.forEach(c => {
    let mx = -Infinity;
    summary.rows.forEach(r => { const pv = r.cells[c.track.name]; if (pv != null && pv > mx) mx = pv; });
    max[c.track.name] = mx;
  });
  let mxAvg = -Infinity, mxAvgKey = null;
  summary.rows.forEach(r => { if (r.avg != null && r.avg > mxAvg) { mxAvg = r.avg; mxAvgKey = r.model.key; } });
  max.__avg = mxAvg; max.__avgKey = mxAvgKey;
  return max;
}

// ---- renderers ----
/* Previous two-harness selector. Insert above .lb-card to restore it.
function renderToolbar() {
  return `<div class="seg lb-scaffold">
    ${Object.entries(BASE_HARNESSES).map(([key, entry]) => `
      <button data-scaffold="${key}" class="${entry === harness ? "active" : ""}">${escapeHtml(entry.label)}</button>
    `).join("")}
  </div>`;
}
*/

function renderSummary() {
  const { cols, rows, coreN } = SUMMARY;
  const sorted = [...rows].sort((a, b) => {
    // placeholder rows always sink to the bottom
    if (a.placeholder !== b.placeholder) return a.placeholder ? 1 : -1;
    let av, bv;
    if (SORT.key === "__model") {
      av = a.model.label.toLowerCase(); bv = b.model.label.toLowerCase();
      return av < bv ? SORT.dir : av > bv ? -SORT.dir : 0;
    }
    if (SORT.key === "__avg") { av = a.avg; bv = b.avg; }
    else { av = a.cells[SORT.key]; bv = b.cells[SORT.key]; }
    av = av == null ? -Infinity : av; bv = bv == null ? -Infinity : bv;
    return (av - bv) * SORT.dir;
  });

  // Show every evaluated model inline (no top-N collapse) — the page scrolls
  // naturally instead of the leaderboard living in its own tall inner scroll box.
  const visible = sorted;

  const direction = key => SORT.key === key ? ` aria-sort="${SORT.dir === -1 ? "descending" : "ascending"}"` : "";
  const sortedCls = key => SORT.key === key ? " is-sorted" : "";
  const head = `
    <tr>
      <th class="col-model sortable${sortedCls("__model")}" data-sort="__model"${direction("__model")}>Models (${rows.length})
        <span class="lb-step">
          <button type="button" aria-label="上一列 / Previous column" disabled><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M13 4L7 10L13 16"/></svg></button>
          <button type="button" aria-label="下一列 / Next column"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7 4L13 10L7 16"/></svg></button>
        </span>
      </th>
      ${cols.map(c => {
        const label = trackHeaderLabel(c.track);
        const abbreviated = label !== c.track.short;
        const title = abbreviated ? `${c.track.short} — ${c.track.metric}` : c.track.metric;
        return `<th class="c-track sortable${sortedCls(c.track.name)}" data-sort="${escapeHtml(c.track.name)}" title="${escapeHtml(title)}"${direction(c.track.name)}>${escapeHtml(label)}</th>`;
      }).join("")}
      <th class="col-avg sortable${sortedCls("__avg")}" data-sort="__avg"${direction("__avg")}>Avg</th>
    </tr>`;

  const body = visible.map(r => {
    const cells = cols.map(c => {
      const v = r.cells[c.track.name];
      if (v == null) return `<td class="c-track cell-empty">${PLACEHOLDER}</td>`;
      const best = v === MAXIMA[c.track.name];
      return `<td class="c-track cell-score${best ? " cell-best" : ""}">${v.toFixed(1)}</td>`;
    }).join("");
    const avgBest = r.avg != null && r.avg === MAXIMA.__avg;
    const partial = r.avg != null && r.cov < coreN;
    const avgCell = r.avg == null
      ? `<td class="col-avg"><span class="cell-empty">${PLACEHOLDER}</span></td>`
      : `<td class="col-avg" title="mean of ${r.cov}/${coreN} core tracks${partial ? " (partial coverage)" : ""}"><span class="avgnum${avgBest ? " best" : ""}${partial ? " avg-partial" : ""}">${r.avg.toFixed(1)}${partial ? "<sup>*</sup>" : ""}</span></td>`;
    return `
      <tr class="mrow${r.placeholder ? " row-placeholder" : ""}" data-model="${escapeHtml(r.model.key)}">
        <td class="col-model"><div class="mc">${window.WBModel.render(r.model.label, r.model.brand || r.model.vendor)}</div></td>
        ${cells}
        ${avgCell}
      </tr>`;
  }).join("");

  const partialNote = rows.some(r => r.avg != null && r.cov < coreN)
    ? '<span class="zh"> * 表示仅覆盖部分核心项。</span><span class="en"> * marks partial coverage.</span>' : "";
  const noteLines = [
    { en: `Some models refuse certain Security tasks, requiring separate analysis; Security is therefore excluded from Avg.`,
      zh: `Security 赛道部分模型存在拒答情况，需独立分析，故不并入 Avg。` },
    { en: `Code uses hidden-test scores; Web uses rubric scoring with rule, LLM/VLM and agent judges; Office blends rule checks and an LLM judge with per-task weights.`,
      zh: `Code 采用隐藏测试得分；Web 采用 rule、LLM/VLM 和 agent judge 的 rubric 评分；Office 采用 Rule 检查与 LLM Judge 的按任务加权融合评分。` },
    { en: `Scores are 3-run averages in think mode.`,
      zh: `当前分数为 3 次运行平均，均为 think 模式。` },
    { en: `Model settings: reasoning effort defaults to high, and each model runs with its provider-default inference hyperparameters.`,
      zh: `模型设置：reasoning effort 默认为 high，各模型使用其默认推理超参。` },
    { en: `Harness settings: the context window is unified at 200k with a unified auto-compaction threshold; the WebSearch and AskUserQuestion tools are disabled.`,
      zh: `harness 设置：上下文窗口统一为 200k，自动压缩阈值统一；禁用 WebSearch 与 AskUserQuestion 工具。` },
    { en: `To facilitate automated testing, we evaluate on the CodeBuddy Code harness; the harness in WorkBuddy is derived from the same codebase as the CodeBuddy Code harness.`,
      zh: `为方便自动化测试，我们基于 CodeBuddy Code harness 进行评测；WorkBuddy 中的 harness 为 CodeBuddy Code harness 的同源衍生。` },
    // Former second harness version: claude-code:2.1.187.
    { en: `Evaluation uses codebuddy-code:2.109.3. Results may vary across versions.`,
      zh: `评测使用 codebuddy-code:2.109.3，版本更新可能影响结果。` },
    { en: `The Hy (Hunyuan) endpoint in this evaluation is served first-party by its provider; the other models are accessed through third-party serving endpoints, whose parameter configuration and request handling may affect metrics.`,
      zh: `本次评测中 Hy（混元）端点由其提供方第一方部署；其余模型通过第三方推理端点接入，第三方的参数配置与请求处理可能影响指标。` },
    { en: `This leaderboard is a research preview intended solely for research purposes and will continue to evolve with models and harnesses.`,
      zh: `本榜单为 research preview，仅供研究用途，后续将随模型与评测框架持续演进。` },
    { en: `This is the Leaderboard metrics snapshot v1.3, updated on December 18, 2026.`,
      zh: `当前为 Leaderboard 指标快照 v1.3，更新于 2026 年 12 月 18 日。` },
  ];
  const note = `<ul class="lb-note-list">${noteLines.map(l => `<li class="lb-note-line"><span class="en">${l.en}</span><span class="zh">${l.zh}</span></li>`).join("")}</ul>`;

  return `
    <div class="lb-card">
      <table class="lb-table" style="--scores:${cols.length + 1}"><thead>${head}</thead><tbody>${body}</tbody></table>
    </div>
    <div class="lb-note">
      <p><span class="zh">Avg 为已测核心项的算术平均值，不含 Security。</span><span class="en">Avg is the mean of evaluated core tracks, excluding Security.</span>${partialNote}</p>
      <details><summary><span class="zh">评测说明</span><span class="en">Evaluation notes</span></summary>${note}</details>
    </div>`;
}

function repaintSummary() {
  const app = document.getElementById("app");
  const offset = app.querySelector?.(".lb-card")?.scrollLeft;
  const expanded = app.querySelector?.(".lb-note details")?.open;
  app.innerHTML = renderSummary();
  if (offset) app.querySelector(".lb-card").scrollLeft = offset;
  if (expanded) app.querySelector(".lb-note details").open = true;
  wire();
}
function repaint(initial = false) {
  SUMMARY = buildSummary();
  MAXIMA = columnMaxima(SUMMARY);
  // The static HTML already contains the initial rows. Bind controls without
  // replacing them (keep the reader's focus and horizontal scroll position).
  if (initial && document.querySelector?.("#app .lb-table")) {
    wire();
    return;
  }
  repaintSummary();
}

let tableResize;
function wire() {
  const buttons = document.querySelectorAll(".lb-step button");
  if (buttons.length) {
    const card = document.querySelector(".lb-card");
    const update = () => {
      buttons[0].disabled = card.scrollLeft < 1;
      buttons[1].disabled = card.scrollLeft + card.clientWidth >= card.scrollWidth - 1;
    };
    buttons.forEach((button, i) => button.addEventListener("click", () => {
      const width = card.querySelector("th.c-track").getBoundingClientRect().width;
      card.scrollBy({ left: i ? width : -width });
    }));
    card.addEventListener("scroll", update, { passive: true });
    tableResize?.disconnect();
    tableResize = new ResizeObserver(update);
    tableResize.observe(card);
    update();
  }
  /* Previous two-harness toolbar events.
  document.querySelectorAll(".lb-scaffold button[data-scaffold]").forEach(b => {
    b.addEventListener("click", () => {
      harness = BASE_HARNESSES[b.dataset.scaffold];
      SORT = { key: "__avg", dir: -1 };
      repaint();
    });
  });
  */
  document.querySelectorAll(".lb-table th.sortable").forEach(th => {
    th.addEventListener("click", event => {
      if (event.target.closest(".lb-step")) return;
      const key = th.dataset.sort;
      if (SORT.key === key) SORT.dir = -SORT.dir;
      else SORT = { key, dir: key === "__model" ? 1 : -1 };
      repaintSummary();
    });
  });
}

function render(data) {
  BENCH = {};
  (data.benchmarks || []).forEach(b => { BENCH[b.name] = b; });
  repaint(true);
}

// Data is inlined via data.js (window.LEADERBOARD_DATA) — no fetch, works from file://.
if (window.LEADERBOARD_DATA) {
  render(window.LEADERBOARD_DATA);
} else {
  document.getElementById("app").innerHTML =
    `<p style="text-align:center;color:var(--wb-text-tertiary)">Could not find <code>data.js</code> (window.LEADERBOARD_DATA). ` +
    `Make sure <code>data.js</code> is loaded before <code>app_v2.js</code>.</p>`;
}
