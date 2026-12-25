"""WorkBuddy Bench 2.0 mockups. Kept out of the public build."""
import json
import math
from html import escape
from pathlib import Path

from site_layout import local

SRC = Path(__file__).resolve().parent
V2_POST = json.loads((SRC.parent / "workbuddy-bench-2-0/meta.json").read_text(encoding="utf-8"))
V2_SCENARIOS = ("Code", "Web", "Office")


def feature(lang):
    zh = lang == "zh"
    href = local(lang, f"/research/{V2_POST['slug']}/")
    label = "研究文章" if zh else "Research"
    if V2_POST.get("placeholder"):
        label += " · 筹备中" if zh else " · Coming soon"
    return f"""    <a class="bench-feature" href="{href}">
      <div class="feature-art"><img src="{V2_POST['cover']}" width="1280" height="480" alt=""></div>
      <div class="feature-copy"><p>{label}</p><h2>{escape(V2_POST[lang]['title'])}</h2></div>
      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2 12H22M15 5L22 12L15 19"/></svg>
    </a>"""


def score_labels(lang):
    return ("基础分", "加分") if lang == "zh" else ("Base", "Bonus")


def v2_note(lang):
    return ("评测框架 cbc-2.190 · 各模型均使用最高思考档位" if lang == "zh" else
            "Harness cbc-2.190 · Highest reasoning effort for each model")


def score_scale(models):
    # Both halves share a scale. The next multiple of ten is a plotting limit only.
    peak = max(max(m["scores"]) for m in models)
    return max(1, math.ceil(peak / 10)) * 10


def score_pair(scores, scale):
    base, bonus = scores
    return f"""<div class="v2-chart">
              <span class="v2-bar is-base" aria-hidden="true" style="width:{base/scale:.5%}"></span>
              <span class="v2-score"><span>{base:.2f}</span> + <span>{bonus:.2f}</span></span>
              <span class="v2-bar is-bonus" aria-hidden="true" style="width:{bonus/scale:.5%}"></span>
            </div>"""


def v2_charts(lang, models):
    base_label, bonus_label = score_labels(lang)
    effort = "思考程度" if lang == "zh" else "Reasoning effort"
    level = "最高" if lang == "zh" else "Highest"
    peak = max(sum(m["charts"][key]) for m in models for key in V2_SCENARIOS)
    scale = max(1, math.ceil(peak / 20)) * 20
    figures = []
    for key in V2_SCENARIOS:
        bars = []
        # These illustrative values never enter the leaderboard calculation.
        for m in sorted(models, key=lambda row: sum(row["charts"][key]), reverse=True):
            base, bonus = m["charts"][key]
            name = escape(m["label"])
            bars.append(f"""          <button type="button" class="v2-column"
            aria-label="{key} · {name}, {effort} {level}, {base_label} {base:.2f}, {bonus_label} {bonus:.2f}"
            data-model="{name}" data-base="{base:.2f}" data-bonus="{bonus:.2f}"
            style="--height-ratio:{(base+bonus)/scale:.6f}">
            <span class="v2-stack" aria-hidden="true">
              <span class="stack-bonus" style="flex:{bonus}"></span>
              <span class="stack-base" style="flex:{base}"></span>
            </span>
            <span class="v2-mark">{m["icon"]}</span>
          </button>""")
        figures.append(f"""      <figure class="v2-figure">
        <figcaption>{key}</figcaption>
        <div class="v2-plot">
{chr(10).join(bars)}
        </div>
      </figure>""")
    return f"""    <div class="v2-charts" data-nosnippet>
{chr(10).join(figures)}
    </div>
    <div class="v2-tip" hidden role="tooltip" data-nosnippet>
      <strong></strong>
      <div>{effort}<span>{level}</span></div>
      <div class="stack-base">{base_label}<b></b></div>
      <div class="stack-bonus">{bonus_label}<b></b></div>
    </div>"""


def v2(lang, models):
    zh = lang == "zh"
    base_label, bonus_label = score_labels(lang)
    scale = score_scale(models)
    rows = []
    for entry in models:
        base, bonus = entry["scores"]
        rows.append(f"""        <tr>
          <th scope="row"><div>{entry["model"]}</div></th>
          <td class="v2-value" aria-label="{base_label} {base:.2f}, {bonus_label} {bonus:.2f}">
            {score_pair(entry["scores"], scale)}
          </td>
        </tr>""")
    return f"""    <div class="bench-heading">
      <h1>{"2.0 排行榜" if zh else "2.0 leaderboard"}</h1>
      <p id="example">{"模拟数据" if zh else "Simulated scores"}</p>
    </div>
    <div class="v2-results" data-nosnippet>
    <table class="v2-board" aria-describedby="example v2-note">
      <thead><tr>
        <th scope="col">{"模型" if zh else "Model"}</th>
        <th class="v2-value" scope="col">
          <div class="v2-chart">
            <span class="v2-key is-base">{base_label}</span>
            <span class="v2-heading">{"评测得分" if zh else "Score"}</span>
            <span class="v2-key is-bonus">{bonus_label}</span>
          </div>
        </th>
      </tr></thead>
      <tbody>
{chr(10).join(rows)}
      </tbody>
    </table>
    <p id="v2-note">{v2_note(lang)}</p>
    </div>
{v2_charts(lang, models)}
{feature(lang)}"""


def v2_overview(lang, body):
    zh = lang == "zh"
    return f"""    <header class="v2-intro">
      <div class="bench-heading">
        <h1>{"2.0 概览" if zh else "2.0 overview"}</h1>
        <a href="{local(lang, '/')}">{"排行榜" if zh else "Leaderboard"}
          <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 10H17M11 4L17 10L11 16"/></svg>
        </a>
      </div>
    </header>
    <div class="v2-dataset">
{body.strip()}
    </div>
{feature(lang)}"""
