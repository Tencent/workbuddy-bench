"""Shared static site components. All paths are relative to the site root."""
import json
import math
from html import escape
from pathlib import Path

SRC = Path(__file__).resolve().parent
ART = "/static/img/bench"
# Keep one SVG viewport and rendering path for the entire header, including the collapsed home page.
BRAND = (SRC / "brand.svg").read_text(encoding="utf-8").strip()
PRO_POST = json.loads((SRC / "workbuddy-bench-pro/meta.json").read_text(encoding="utf-8"))
PRO_SCENARIOS = ("Code", "Web", "Office")
ARROW = """<svg class="jump" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 16 16 4M5 4H16V15"/></svg>"""
NAV = [
    ("/", "Benchmark", "Benchmark", "M4 19V12H7V19H4ZM10.5 19V4H13.5V19ZM17 19V8H20V19Z"),
    ("/research/", "研究", "Research", "M5 3H15L20 8V21H5ZM14.5 3.5V8.5H19.25M9 12H16M9 16H14"),
    ("/resources.html", "资源", "Resources", "M3.5 3.5H10V10H3.5ZM14 3.5H20.5V10H14ZM3.5 14H10V20.5H3.5ZM14 14H20.5V20.5H14Z"),
]
RESOURCES = [
    ("github", "项目代码", "Source code", "GitHub", "https://github.com/Tencent/workbuddy-bench"),
    ("hugging-face", "评测数据集", "Dataset", "Hugging Face", "https://huggingface.co/datasets/tencent/workbuddy-bench"),
    ("report", "技术报告", "Technical report", "PDF", "/report/main.pdf"),
]


def local(lang, path):
    return path if lang == "zh" else "/en-US" + path


def directory(lang, path):
    zh = lang == "zh"

    def link(url, name):
        state = ' aria-current="page"' if url == path else ""
        return f'<a href="{local(lang, url)}"{state}>{name}</a>'

    overview = "概览" if zh else "Overview"
    tracks = [(f"/{name.lower()}.html", name) for name in ("Code", "Web", "Office", "Security")]
    # Keep the specialty's children under their parent, separate from the core tracks.
    if path not in ("/", "/pro-overview.html"):
        tracks.insert(0, ("/overview.html", overview))
    items = [link(url, name) for url, name in tracks]
    special = link("/special-tracks.html", "专项评测" if zh else "Special tracks")
    if path in ("/special-tracks.html", "/deskeval-slides.html"):
        child = link("/deskeval-slides.html", "Slides")
        special = f'<div class="bench-special">{special}<div class="bench-subtracks">{child}</div></div>'
    items.append(special)
    return f"""    <nav class="bench-directory" aria-label="{"评测集" if zh else "Benchmark versions"}">
      <h2>{"评测集目录" if zh else "Benchmarks"}</h2>
      {link("/", "Pro")}
      <div class="bench-tracks">{link("/pro-overview.html", overview)}</div>
      {link("/base.html", "基础版" if zh else "Base")}
      <div class="bench-tracks">
        {chr(10).join(items)}
      </div>
    </nav>"""


def shell(lang, path, bilingual=True):
    """Open the page through the primary sidebar. Append the local TOC before CONTENT."""
    zh = lang == "zh"
    section = "/"
    if path.startswith("/research/"):
        section = "/research/"
    elif path == "/resources.html":
        section = path
    languages = ""
    if bilingual:
        def switch(code, label):
            state = ' aria-current="page"' if code == lang else ""
            return f'<a data-language="{code}" href="{local(code, path)}"{state}>{label}</a>'
        languages = f"""<nav class="bench-langs" aria-label="{'语言' if zh else 'Language'}">
        {switch('zh', '中文')}<span aria-hidden="true">/</span>{switch('en', 'EN')}
      </nav>"""
    links = []
    for url, cn, en, icon in NAV:
        state = ""
        if url == section:
            state = ' aria-current="page"' if path == url else ' aria-current="true"'
        label = cn if zh else en
        if url == "/research/":
            label = f'<span>{label}<span class="bench-new" aria-hidden="true">NEW</span></span>'
        links.append(f"""<a href="{local(lang, url)}"{state}>
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="{icon}"/></svg>
        {label}</a>""")
    # Read the outgoing mast's actual size before the first paint. No navigation delay.
    arrival = "" if path == "/" else """  <script>
    try {
      const entry = sessionStorage.getItem('bench:fold');
      if (entry) {
        sessionStorage.removeItem('bench:fold');
        const { path, time, height, progress } = JSON.parse(entry);
        if (path === location.pathname && Date.now() - time < 5000 && CSS.registerProperty &&
            !matchMedia('(prefers-reduced-motion: reduce)').matches &&
            performance.getEntriesByType('navigation')[0]?.type === 'navigate') {
          const root = document.documentElement;
          root.style.setProperty('--fold-distance', height + 'px');
          root.style.setProperty('--fold-start', progress);
          root.classList.add('from-home');
          requestAnimationFrame(() => requestAnimationFrame(() => root.style.setProperty('--fold-state', 'running')));
          root.addEventListener('animationend', function finish(event) {
            if (event.animationName !== 'bench-fold') return;
            root.classList.remove('from-home');
            root.removeEventListener('animationend', finish);
          });
        }
      }
    } catch (_) {}
  </script>
"""
    return f"""{arrival}  <div class="bench-spacer" aria-hidden="true"></div>
  <header class="bench-mast">
    <div class="bench-width bench-bar">
      <a class="bench-brand" href="{local(lang, '/')}">{BRAND}</a>
      {languages}
      <button class="bench-menu" type="button" aria-expanded="false" aria-controls="bench-side" aria-label="{'导航菜单' if zh else 'Navigation menu'}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M2 6H22M2 12H22M2 18H22"/></svg>
      </button>
    </div>
  </header>
  <div class="bench-width bench-layout">
  <aside class="bench-side" id="bench-side">
    <nav class="bench-nav" aria-label="{'主导航' if zh else 'Main navigation'}">
      {chr(10).join(links)}
    </nav>
{directory(lang, path) if section == "/" else ""}"""


CONTENT = """  </aside>
  <main class="bench-content">"""
END = """  </main>
  </div>"""


def feature(lang):
    zh = lang == "zh"
    href = local(lang, f"/research/{PRO_POST['slug']}/")
    label = "研究文章" if zh else "Research"
    if PRO_POST.get("placeholder"):
        label += " · 筹备中" if zh else " · Coming soon"
    return f"""    <a class="bench-feature" href="{href}">
      <div class="feature-art"><img src="{PRO_POST['cover']}" width="1280" height="480" alt=""></div>
      <div class="feature-copy"><p>{label}</p><h2>{escape(PRO_POST[lang]['title'])}</h2></div>
      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2 12H22M15 5L22 12L15 19"/></svg>
    </a>"""


def score_labels(lang):
    return ("基础分", "加分") if lang == "zh" else ("Base", "Bonus")


def pro_note(lang):
    return ("评测框架 cbc-2.190 · 各模型均使用最高思考档位" if lang == "zh" else
            "Harness cbc-2.190 · Highest reasoning effort for each model")


def score_scale(models):
    # Both halves share a scale. The next multiple of ten is a plotting limit only.
    peak = max(max(m["scores"]) for m in models)
    return max(1, math.ceil(peak / 10)) * 10


def score_pair(scores, scale):
    base, bonus = scores
    return f"""<div class="pro-chart">
              <span class="pro-bar is-base" aria-hidden="true" style="width:{base/scale:.5%}"></span>
              <span class="pro-score"><span>{base:.2f}</span> + <span>{bonus:.2f}</span></span>
              <span class="pro-bar is-bonus" aria-hidden="true" style="width:{bonus/scale:.5%}"></span>
            </div>"""


def pro_charts(lang, models):
    base_label, bonus_label = score_labels(lang)
    effort = "思考程度" if lang == "zh" else "Reasoning effort"
    level = "最高" if lang == "zh" else "Highest"
    peak = max(sum(m["charts"][key]) for m in models for key in PRO_SCENARIOS)
    scale = max(1, math.ceil(peak / 20)) * 20
    figures = []
    for key in PRO_SCENARIOS:
        bars = []
        # These illustrative values never enter the leaderboard calculation.
        for m in sorted(models, key=lambda row: sum(row["charts"][key]), reverse=True):
            base, bonus = m["charts"][key]
            name = escape(m["label"])
            bars.append(f"""          <button type="button" class="pro-column"
            aria-label="{key} · {name}, {effort} {level}, {base_label} {base:.2f}, {bonus_label} {bonus:.2f}"
            data-model="{name}" data-base="{base:.2f}" data-bonus="{bonus:.2f}"
            style="--height-ratio:{(base+bonus)/scale:.6f}">
            <span class="pro-stack" aria-hidden="true">
              <span class="stack-bonus" style="flex:{bonus}"></span>
              <span class="stack-base" style="flex:{base}"></span>
            </span>
            <span class="pro-mark">{m["icon"]}</span>
          </button>""")
        figures.append(f"""      <figure class="pro-figure">
        <figcaption>{key}</figcaption>
        <div class="pro-plot">
{chr(10).join(bars)}
        </div>
      </figure>""")
    return f"""    <div class="pro-charts" data-nosnippet>
{chr(10).join(figures)}
    </div>
    <div class="pro-tip" hidden role="tooltip" data-nosnippet>
      <strong></strong>
      <div>{effort}<span>{level}</span></div>
      <div class="stack-base">{base_label}<b></b></div>
      <div class="stack-bonus">{bonus_label}<b></b></div>
    </div>"""


def pro(lang, models):
    zh = lang == "zh"
    base_label, bonus_label = score_labels(lang)
    scale = score_scale(models)
    rows = []
    for entry in models:
        base, bonus = entry["scores"]
        rows.append(f"""        <tr>
          <th scope="row"><div>{entry["model"]}</div></th>
          <td class="pro-value" aria-label="{base_label} {base:.2f}, {bonus_label} {bonus:.2f}">
            {score_pair(entry["scores"], scale)}
          </td>
        </tr>""")
    return f"""    <div class="bench-heading">
      <h1>{"Pro 排行榜" if zh else "Pro leaderboard"}</h1>
      <p id="example">{"模拟数据" if zh else "Simulated scores"}</p>
    </div>
    <div class="pro-results" data-nosnippet>
    <table class="pro-board" aria-describedby="example pro-note">
      <thead><tr>
        <th scope="col">{"模型" if zh else "Model"}</th>
        <th class="pro-value" scope="col">
          <div class="pro-chart">
            <span class="pro-key is-base">{base_label}</span>
            <span class="pro-heading">{"评测得分" if zh else "Score"}</span>
            <span class="pro-key is-bonus">{bonus_label}</span>
          </div>
        </th>
      </tr></thead>
      <tbody>
{chr(10).join(rows)}
      </tbody>
    </table>
    <p id="pro-note">{pro_note(lang)}</p>
    </div>
{pro_charts(lang, models)}
{feature(lang)}"""


def pro_overview(lang, body):
    zh = lang == "zh"
    return f"""    <header class="pro-intro">
      <div class="bench-heading">
        <h1>{"Pro 概览" if zh else "Pro overview"}</h1>
        <a href="{local(lang, '/')}">{"排行榜" if zh else "Leaderboard"}
          <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 10H17M11 4L17 10L11 16"/></svg>
        </a>
      </div>
    </header>
    <div class="pro-dataset">
{body.strip()}
    </div>
{feature(lang)}"""


def harness_table(rows):
    body = "\n".join(
        f"""            <tr>
              <th scope="row"><div>{row["model"]}</div></th>
              <td>{row["cbc"]:.2f}</td><td>{row["cc"]:.2f}</td>
            </tr>""" for row in rows
    )
    return f"""<table class="harness-table" aria-labelledby="harness-title">
          <thead><tr>
            <th scope="col"><span class="en">Model</span><span class="zh">模型</span></th>
            <th scope="col">CodeBuddy <span>Code</span></th>
            <th scope="col">Claude <span>Code</span></th>
          </tr></thead>
          <tbody>
{body}
          </tbody>
        </table>"""


def resources(lang):
    zh = lang == "zh"
    cards = []
    for slug, cn, en, dest, url in RESOURCES:
        edition = ""
        if slug in ("github", "hugging-face"):
            edition = "<small>（基础版）</small>" if zh else "<small> (Base)</small>"
        cards.append(f"""      <a class="bench-card" href="{url}">
        <div class="resource-art"><img src="{ART}/{slug}.svg" width="448" height="150" alt=""></div>
        <div class="resource-label"><h2>{cn if zh else en}{edition}</h2><span>{dest}</span>{ARROW}</div>
      </a>""")
    return f"""    <div class="bench-heading"><h1>{"资源" if zh else "Resources"}</h1></div>
    <div class="bench-cards resources">
{chr(10).join(cards)}
    </div>"""
