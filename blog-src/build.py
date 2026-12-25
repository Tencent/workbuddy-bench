#!/usr/bin/env python3
"""Build blog pages from blog-src/<slug>/ into the static site.

Each post directory holds:
  meta.json       shared fields plus per-language title/summary; optional research_order breaks ties on the same publication date
  body.zh.html    article body fragment (required)
  body.en.html    article body fragment (optional)
  assets/         optional; copied next to the generated page

Outputs (paths relative to the site root):
  research/<slug>/index.html           zh page
  cn/research/<slug>/index.html        redirect alias to the zh page
  en-US/research/<slug>/index.html     en page, only when body.en.html exists
  research/index.html, en-US/research/index.html   list pages (skipped when no listed post)
  blog/..., en-US/blog/..., cn/blog/...            redirect aliases for the old /blog/ URLs
  index.html, resources.html, overview.html, code.html, web.html, office.html, security.html,
  special-tracks.html, deskeval-slides.html
                                       zh core pages (head metadata, navigation and leaderboards)
  en-US/<core>.html, cn/<core>.html    en core pages and zh redirect aliases
  robots.txt, sitemap.xml              site index files

Usage:
  python3 blog-src/build.py              build posts and sync site outputs
  python3 blog-src/build.py <slug> ...   build the given posts (list & site files are still synced)
  python3 blog-src/build.py --check      validate posts and site outputs without writing
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import site_layout as layout

SRC = Path(__file__).resolve().parent
SITE = SRC.parent
CNAME = (SITE / "CNAME").read_text(encoding="utf-8").strip() if (SITE / "CNAME").exists() else ""
ORIGIN = f"https://{CNAME}" if CNAME else ""
DEFAULT_OG_IMAGE = f"{ORIGIN}/static/img/bench/share.png"

L10N = {
    "zh": {
        "html_lang": "zh-Hans", "locale": "cn", "blog": "/research/",
        "toc": "目录", "read": "已读", "minutes": "{n} 分钟阅读",
        "by": "作者：", "back": "全部文章", "index_title": "研究",
        "index_sub": "WorkBuddy Bench 团队在智能体评测上的研究、方法与工程实践。",
        "zh_only": "",
    },
    "en": {
        "html_lang": "en-US", "locale": "en-US", "blog": "/en-US/research/",
        "toc": "Contents", "read": "Read", "minutes": "{n} min read",
        "by": "By ", "back": "All posts", "index_title": "Research",
        "index_sub": "Research, methods, and engineering from the WorkBuddy Bench team on evaluating agents.",
        "zh_only": "Chinese only",
    },
}

CSS = ["wbds-detail.css", "blog-post.css", "wbviz.css"]
JS = ["site.js", "wbviz.js", "rough.js", "blog-post.js"]
INDEX_CSS = ["wbds-chrome.css", "blog.css"]
INDEX_JS = ["site.js"]

ICON_BACK = '<svg class="ic-back" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 8H3M7 4L3 8l4 4"/></svg>'

esc = html.escape


def format_title(title: str) -> str:
    s = esc(title)
    for sep in ("：", ": "):
        if sep in s:
            head, tail = s.split(sep, 1)
            if tail.strip():
                colon = "：" if sep == "：" else ":"
                return f'{head}{colon}<span class="title-sub">{tail.lstrip()}</span>'
    return s


def version(name: str) -> str:
    p = SITE / name
    return hashlib.md5(p.read_bytes()).hexdigest()[:8] if p.exists() else "0"


def assets(css: list[str], js: list[str]) -> tuple[str, str]:
    links = "\n".join(f'  <link rel="stylesheet" href="/{c}?v={version(c)}">' for c in css)
    scripts = "\n".join(f'  <script src="/{j}?v={version(j)}"></script>' for j in js)
    return links, scripts


def font_preloads(lang: str, *, compact: bool = False) -> str:
    # On the Chinese landing pages prioritize the small UI font. Let CSS request
    # Inter once it has arrived so both downloads don't compete with the first paint.
    fonts = ["inter-latin"]
    if lang == "zh":
        fonts = ["notosanssc-ui"] if compact else ["inter-latin", "notosanssc"]
    return "\n  ".join(
        f'<link rel="preload" as="font" type="font/woff2" href="/static/fonts/{font}.woff2" crossorigin>'
        for font in fonts
    )


def post_url(slug: str, lang: str) -> str:
    return f"/research/{slug}/" if lang == "zh" else f"/en-US/research/{slug}/"


def language_redirect(lang: str, path: str) -> str:
    """Resolve legacy ?lang= links before paint, preserving other parameters and anchors."""
    other = "en" if lang == "zh" else "zh"
    target = json.dumps(layout.local(other, path)).replace("<", r"\u003c")
    return f"""<script>(() => {{
    const url = new URL(location.href);
    if (url.protocol === 'file:' || url.searchParams.get('lang') !== '{other}') return;
    url.pathname = {target};
    url.searchParams.delete('lang');
    location.replace(url.href);
  }})();</script>"""


def alternates(slug: str | None, langs: list[str]) -> str:
    def url(lang: str) -> str:
        return f"{ORIGIN}{post_url(slug, lang) if slug else L10N[lang]['blog']}"
    out = []
    if "zh" in langs:
        out.append(f'  <link rel="alternate" hreflang="zh-Hans" href="{url("zh")}">')
    if "en" in langs:
        out.append(f'  <link rel="alternate" hreflang="en" href="{url("en")}">')
        out.append(f'  <link rel="alternate" hreflang="en-US" href="{url("en")}">')
    default_lang = "en" if "en" in langs else "zh"
    out.append(f'  <link rel="alternate" hreflang="x-default" href="{url(default_lang)}">')
    return "\n".join(out)


# ---------------------------------------------------------------- validation

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def text_of(body: str) -> str:
    body = re.sub(r"<(script|style|svg|pre)\b.*?</\1>", " ", body, flags=re.S | re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", body))


def check_body(slug: str, lang: str, body: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warns: list[str] = []
    where = f"{slug}/body.{lang}.html"
    for tag in ("<html", "<head", "<body", "<h1", "<style", "<link "):
        if tag in body.lower():
            errors.append(f"{where}: body fragment must not contain {tag}…>")
    for svg in re.findall(r"<svg\b.*?</svg>", body, flags=re.S | re.I):
        hits = []
        for attr in re.findall(r'\b(?:fill|stroke|style|stop-color)="([^"]*)"', svg):
            hits += HEX_RE.findall(attr) + re.findall(r"\brgba?\([^)]*\)", attr)
        if hits:
            errors.append(f"{where}: literal colors inside <svg> ({sorted(set(hits))[:4]}); use the palette classes")
    for m in re.finditer(r'<script type="application/json">(.*?)</script>', body, flags=re.S):
        try:
            json.loads(m.group(1))
        except json.JSONDecodeError as e:
            errors.append(f"{where}: figure JSON does not parse ({e})")
    ids = set(re.findall(r'\bid="([^"]+)"', body))
    for ref in re.findall(r'<a class="cite" href="#([^"]+)"', body):
        if ref not in ids:
            errors.append(f"{where}: citation #{ref} has no matching <li id=\"{ref}\"> in .sources")
    for cls in ("lead", "post-deck", "fig__no", "highlight-box", "article-deck"):
        if re.search(rf'class="[^"]*\b{cls}\b', body):
            errors.append(f"{where}: class .{cls} is not part of the template")
    for fig in re.findall(r'<figure class="fig[^"]*">(.*?)</figure>', body, flags=re.S):
        if "<figcaption" in fig and "wb-chart" not in fig and "compare--data" not in fig and "<table" not in fig and "pv-shell" not in fig:
            warns.append(f"{where}: figcaption on a non-data figure; captions are for data charts only")
    return errors, warns


def ensure_h2_ids(body: str) -> str:
    n = 0

    def repl(m: re.Match) -> str:
        nonlocal n
        n += 1
        attrs = m.group(1)
        if re.search(r"\bid=", attrs):
            return m.group(0)
        return f'<h2 id="chapter-{n}"{attrs}>'
    return re.sub(r"<h2\b([^>]*)>", repl, body)


def reading_minutes(body: str, lang: str) -> int:
    txt = text_of(body)
    if lang == "zh":
        units = len(re.findall(r"[\u4e00-\u9fff]", txt)) / 420
    else:
        units = len(re.findall(r"[A-Za-z]+", txt)) / 230
    figs = body.count('class="wb-viz') + body.count('class="wb-replay') + body.count('data-pv=')
    return max(1, math.ceil(units + figs * 0.5))


# ---------------------------------------------------------------- pages

TEAM = "WorkBuddy Bench Team"


def byline(meta: dict, lang: str) -> tuple[str, str]:
    """(people, team); legacy posts list the team itself under `authors`."""
    team = meta.get("team", TEAM)
    people = [a for a in meta.get("authors", []) if a != team]
    return ("、" if lang == "zh" else ", ").join(people), team


def json_ld(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    safe = (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    return f'  <script type="application/ld+json">{safe}</script>'


def post_json_ld(meta: dict, lang: str, canonical: str, og_img_url: str) -> str:
    t = L10N[lang]
    m = meta[lang]
    team = meta.get("team", TEAM)
    people = [a for a in meta.get("authors", []) if a != team]
    author_list: list[dict] = [{"@type": "Person", "name": p} for p in people]
    author_list.append({"@type": "Organization", "name": team, "url": f"{ORIGIN}/"})
    doc: dict = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": m["title"],
    }
    if m.get("summary"):
        doc["description"] = m["summary"]
    doc.update({
        "datePublished": meta["date"],
        "inLanguage": t["html_lang"],
        "url": canonical,
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
        "image": [og_img_url],
        "author": author_list,
        "publisher": {
            "@type": "Organization",
            "name": "Tencent WorkBuddy Bench",
            "url": f"{ORIGIN}/",
            "logo": {"@type": "ImageObject", "url": f"{ORIGIN}/static/img/wb-icon.png"},
        },
    })
    return json_ld(doc)


def post_asset_url(slug: str, path: str) -> str:
    """Resolve an article-relative asset or a shared site-root asset."""
    return path if path.startswith("/") else post_url(slug, "zh") + path


def post_content(meta: dict, lang: str, body: str) -> str:
    t = L10N[lang]
    m = meta[lang]
    title = m["title"]
    back_content = f'{ICON_BACK}<span>{esc(t["back"])}</span>'
    if meta.get("placeholder"):
        return f"""  <main class="bench-content">
  <article class="post post-pending">
    <header class="post-head"><h1>{format_title(title)}</h1></header>
    <div class="pending-art"><img src="{esc(meta['cover'])}" width="1280" height="480" alt=""></div>
{body.strip()}
    <footer class="post-end">
      <span>{esc(m['summary'])}</span>
      <a class="post-back" href="{t['blog']}">{back_content}</a>
    </footer>
  </article>"""

    minutes = m.get("minutes") or reading_minutes(body, lang)
    people, team = byline(meta, lang)
    authors = f"{people} · {team}" if people else team
    head_by = f'<strong>{esc(people)}</strong><span class="post-byline__team">{esc(team)}</span>' if people else f"<strong>{esc(team)}</strong>"
    hero = render_hero(meta)
    inline_toc = f"""    <details class="post-toc-inline">
      <summary>{t['toc']}</summary>
      <ol></ol>
    </details>

""" if meta.get("inline_toc", True) else ""
    subtitle = f'\n      <p class="post-alt">{esc(m["subtitle"])}</p>' if m.get("subtitle") else ""
    return f"""  <nav class="post-toc" aria-label="{t['toc']}">
    <span class="post-toc__label">{t['toc']}</span>
    <ol></ol>
    <div class="post-toc__meta">{t['read']} <span data-read-pct>0%</span></div>
  </nav>

{layout.CONTENT}
  <article class="post">
    <header class="post-head">
      <a class="post-back post-head__back" href="{t['blog']}">{back_content}</a>
{hero}      <h1>{format_title(title)}</h1>{subtitle}
      <div class="post-byline">
        {head_by}
        <div class="post-kicker">
          <time datetime="{meta['date']}">{meta['date']}</time>
          <span>{t['minutes'].format(n=minutes)}</span>
        </div>
      </div>
      <div class="ruler" aria-hidden="true"></div>
    </header>

{inline_toc}{body.strip()}

    <footer class="post-end">
      <span>{t['by']}{esc(authors)}</span>
      <a class="post-back" href="{t['blog']}">{back_content}</a>
    </footer>
  </article>"""


def render_post(meta: dict, lang: str, body: str, langs: list[str]) -> str:
    t = L10N[lang]
    m = meta[lang]
    slug = meta["slug"]
    title = m["title"]
    summary = m.get("summary", "")
    pending = meta.get("placeholder", False)
    post_css = ["wbds-detail.css", "blog-post.css"]
    post_js = ["site.js"]
    if re.search(r'\bwb-(?:viz|chart|replay)\b', body):
        post_css.append("wbviz.css")
        post_js.append("wbviz.js")
    if "data-rough" in body:
        post_js.append("rough.js")
    if not pending:
        post_js.append("blog-post.js")
    if "data-pv=" in body:
        post_css.append("pelican-viz.css")
        post_js.append("pelican-viz.js")
    go_figures = 'class="goban-fig"' in body
    if go_figures:
        post_js.append("model-display.js")
    links, scripts = assets(post_css + ["wbds-chrome.css"], post_js)
    if go_figures:
        # Both translations share the same figures. Load the CSS before first paint.
        path = f"/research/{slug}/assets/goban-figures"
        src = f"blog-src/{slug}/assets/goban-figures"
        links += f'\n  <link rel="stylesheet" href="{path}.css?v={version(src + ".css")}">'
        body = re.sub(r'(<script defer src="[^"]*goban-figures\.js)\?v=[^"]+',
                      rf'\1?v={version(src + ".js")}', body)
    if "data-state-scroll" in body:
        # Reserve the final layout while parsing and let the browser restore scroll instantly.
        links += """
  <script>
    document.documentElement.classList.add('state-pending');
    window.addEventListener('pageshow', function () {
      requestAnimationFrame(function () { document.documentElement.classList.remove('state-pending'); });
    }, { once: true });
  </script>"""
        scroll = (SRC / "state-scroll.js").read_text(encoding="utf-8")
        scripts = f"  <script>\n{scroll}  </script>\n{scripts}"
    robots = '\n  <meta name="robots" content="noindex">' if not meta.get("listed", True) else ""
    raster = meta.get("cover") and not meta["cover"].endswith(".svg")
    if raster:
        og_img_url = ORIGIN + post_asset_url(slug, meta["cover"])
    elif (SRC / slug / "assets" / "cover.png").is_file():
        og_img_url = f"{ORIGIN}{post_url(slug, 'zh')}assets/cover.png"
    else:
        og_img_url = DEFAULT_OG_IMAGE
    canonical = f"{ORIGIN}{post_url(slug, lang)}"
    ld = "" if pending else post_json_ld(meta, lang, canonical, og_img_url)
    return f"""<!DOCTYPE html>
<html lang="{t['html_lang']}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  {language_redirect(lang, post_url(slug, "zh")) if len(langs) > 1 else ""}
  {font_preloads(lang)}
  <title>{esc(title)} — Tencent WorkBuddy Bench</title>
  <meta name="description" content="{esc(summary)}">{robots}
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="Tencent WorkBuddy Bench">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(summary)}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{og_img_url}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(summary)}">
  <meta name="twitter:image" content="{og_img_url}">
  <link rel="icon" type="image/png" href="/static/img/wb-icon.png?v=6">
  <link rel="canonical" href="{canonical}">
{alternates(slug, langs)}
{ld}
{links}
</head>
<body class="post-page" data-locale="{t['locale']}">
<!-- generated by blog-src/build.py from blog-src/{slug}/; edit the source, not this file -->

{layout.shell(lang, post_url(slug, "zh"), len(langs) > 1, article_toc=not pending)}

{post_content(meta, lang, body)}

{layout.END}

{scripts}
</body>
</html>
"""


def render_alias(target: str, title: str) -> str:
    full_title = title if "Tencent WorkBuddy Bench" in title else f"{title} — Tencent WorkBuddy Bench"
    is_en = target.startswith("/en-US/")
    html_lang = "en-US" if is_en else "zh-Hans"
    msg = f'Redirecting to <a href="{target}">{target}</a>…' if is_en else f'正在跳转到 <a href="{target}">{target}</a>…'
    return f"""<!DOCTYPE html>
<html lang="{html_lang}">
<head>
  <meta charset="UTF-8">
  <title>{esc(full_title)}</title>
  <meta name="robots" content="noindex">
  <link rel="canonical" href="{ORIGIN}{target}">
  <meta http-equiv="refresh" content="0; url={target}">
  <script>window.location.replace("{target}" + window.location.search + window.location.hash);</script>
</head>
<body>
  <p>{msg}</p>
</body>
</html>
"""


def render_hero(meta: dict) -> str:
    hero = meta.get("hero_cover")
    if not hero:
        return ""
    root = post_url(meta["slug"], "zh")
    alt = esc(hero.get("alt", ""))
    width, height = (int(v) for v in hero["size"])
    attrs = f'width="{width}" height="{height}" alt="{alt}" decoding="async"'
    outer_style = "margin:14px 0 22px"
    image_style = ""
    if hero.get("aspect"):
        x, y = (int(v) for v in hero["aspect"])
        position_y = min(100, max(0, int(hero.get("position_y", 50))))
        outer_style += f";aspect-ratio:{x}/{y};overflow:hidden;border-radius:6px;border:1px solid var(--wb-border-subtle)"
        image_style = f' style="height:100%;object-fit:cover;object-position:center {position_y}%;border:0;border-radius:0"'
    return f"""      <div class="fig post-cover" style="{outer_style}">
        <img src="{root}{esc(hero["light"])}" {attrs}{image_style}>
      </div>
"""


def cover_html(p: dict, *, eager: bool = False) -> str:
    cover = p["meta"].get("cover")
    if not cover:
        return ""
    if cover.endswith(".svg") and not cover.startswith("/"):
        path = p["dir"] / cover
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""
    dimensions = p["meta"].get("cover_size")
    size = f' width="{int(dimensions[0])}" height="{int(dimensions[1])}"' if dimensions else ""
    position = p["meta"].get("cover_position_y")
    crop = f' style="object-position:center {min(100, max(0, int(position)))}%"' if position is not None else ""
    url = post_asset_url(p["meta"]["slug"], cover)
    img = f'<img src="{esc(url)}"{size}{crop} alt="" loading="{"eager" if eager else "lazy"}">'
    webp = p["meta"].get("cover_webp")
    if webp:
        source = post_asset_url(p["meta"]["slug"], webp)
        return f'<picture><source type="image/webp" srcset="{esc(source)}">{img}</picture>'
    return img


def research_cards(posts: list[dict], listed: list[dict]) -> list[dict]:
    # Feature the forthcoming article without publishing its draft in the sitemap.
    featured = [p for p in posts if p["meta"].get("featured") and
                (p["meta"].get("placeholder") or p in listed)]
    return featured + [p for p in listed if not p["meta"].get("featured")]


def render_index(lang: str, cards: list[dict]) -> str:
    t = L10N[lang]
    links, scripts = assets(INDEX_CSS, INDEX_JS)

    def card(p: dict, *, eager: bool) -> str:
        meta = p["meta"]
        show = lang if lang in p["langs"] else "zh"
        text = meta[show]
        flag = f'<span class="bl-flag">{esc(t["zh_only"])}</span>' if show != lang and t["zh_only"] else ""
        credits = ""
        if not meta.get("placeholder"):
            people, team = byline(meta, lang)
            credits = f'<time datetime="{meta["date"]}">{meta["date"]}</time><span>{esc(people or team)}</span>'
        title = esc(text["title"])
        for separator in ("：", ": ", "? "):
            if separator in title:
                head, tail = title.split(separator, 1)
                if separator == "? " or (lang == "zh" and head.endswith("吗")):
                    head += "？" if lang == "zh" else "?"
                title = f'{head}<span class="title-sub">{tail}</span>'
                break
        art = cover_html(p, eager=eager)
        if art:
            art = art.replace("<svg ", '<svg preserveAspectRatio="xMidYMid slice" ', 1)
            art = f'<div class="bl-art">{art}</div>'
        else:
            art = '<div class="bl-art is-blank" aria-hidden="true"></div>'
        classes = "bench-card bench-feature" if meta.get("featured") else "bench-card"
        return f"""      <a class="{classes}" href="{post_url(meta['slug'], show)}">
        {art}<div class="bl-copy">
          <h2>{title}</h2>
          <div class="bl-credits">{credits}{layout.ARROW}</div>{flag}
        </div>
      </a>"""

    langs = ["zh", "en"]
    canonical = f"{ORIGIN}{t['blog']}"
    return f"""<!DOCTYPE html>
<html lang="{t['html_lang']}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  {language_redirect(lang, "/research/")}
  {font_preloads(lang, compact=True)}
  <title>{t['index_title']} — Tencent WorkBuddy Bench</title>
  <meta name="description" content="{esc(t['index_sub'])}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="Tencent WorkBuddy Bench">
  <meta property="og:title" content="{t['index_title']} — Tencent WorkBuddy Bench">
  <meta property="og:description" content="{esc(t['index_sub'])}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{DEFAULT_OG_IMAGE}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{t['index_title']} — Tencent WorkBuddy Bench">
  <meta name="twitter:description" content="{esc(t['index_sub'])}">
  <meta name="twitter:image" content="{DEFAULT_OG_IMAGE}">
  <link rel="icon" type="image/png" href="/static/img/wb-icon.png?v=6">
  <link rel="canonical" href="{canonical}">
{alternates(None, langs)}
{links}
</head>
<body class="blog-page" data-locale="{t['locale']}">
<!-- generated by blog-src/build.py; edit blog-src/, not this file -->

{layout.shell(lang, "/research/")}
  <main class="bench-content">
    <div class="bench-heading"><h1>{t['index_title']}</h1></div>
    <div class="bench-cards posts">
{chr(10).join(card(p, eager=i < 2) for i, p in enumerate(cards))}
    </div>
{layout.END}

{scripts}
</body>
</html>
"""


# ---------------------------------------------------------------- site sync & checks

LANDING_PAGES = {"index.html", "resources.html"}
CORE_PAGES = [
    ("index.html", "/", "/en-US/"),
    ("resources.html", "/resources.html", "/en-US/resources.html"),
    ("overview.html", "/overview.html", "/en-US/overview.html"),
    ("code.html", "/code.html", "/en-US/code.html"),
    ("web.html", "/web.html", "/en-US/web.html"),
    ("office.html", "/office.html", "/en-US/office.html"),
    ("security.html", "/security.html", "/en-US/security.html"),
    ("special-tracks.html", "/special-tracks.html", "/en-US/special-tracks.html"),
    ("deskeval-slides.html", "/deskeval-slides.html", "/en-US/deskeval-slides.html"),
]

CORE_META = {
    "index.html": {
        "zh": {
            "title": "Tencent WorkBuddy Bench 1.0 — 智能体评测排行榜",
            "desc": "查看 WorkBuddy Bench 1.0 在 Code、Web、Office 与 Security 四个赛道的模型综合得分、分项得分与 Token 效率。",
        },
        "en": {
            "title": "Tencent WorkBuddy Bench 1.0 — Agent Leaderboard",
            "desc": "Compare overall scores, track scores and token efficiency on WorkBuddy Bench 1.0 across Code, Web, Office and Security.",
        },
    },
    "resources.html": {
        "zh": {"title": "资源 — Tencent WorkBuddy Bench", "desc": "获取 WorkBuddy Bench 1.0 的项目代码、评测数据集和技术报告。"},
        "en": {"title": "Resources — Tencent WorkBuddy Bench", "desc": "Get the WorkBuddy Bench 1.0 source code, dataset and technical report."},
    },
    "overview.html": {
        "zh": {
            "title": "基准概览与评测方法 — Tencent WorkBuddy Bench",
            "desc": "Tencent WorkBuddy Bench 套件总览与评测口径：基于真实工作逆向构建角色化任务，覆盖 Code、Web、Office 与 Security 四大方向。",
        },
        "en": {
            "title": "Overview & Methodology — Tencent WorkBuddy Bench",
            "desc": "Suite overview and evaluation protocol for Tencent WorkBuddy Bench: role-played real-world tasks spanning Code, Web, Office, and Security.",
        },
    },
    "code.html": {
        "zh": {
            "title": "Code 仓库级软件工程评测 — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Code 赛道：基于真实代码仓库与多角色需求构建仓库级软件工程任务，在隔离沙箱中通过隐藏测试端到端计分。",
        },
        "en": {
            "title": "Code Track — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Code track: repository-level software engineering tasks grounded in real codebases and multi-role requirements, scored with hidden tests in sandboxes.",
        },
    },
    "web.html": {
        "zh": {
            "title": "Web 前端与交互工程评测 — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Web 赛道：覆盖页面构建、交互状态闭环、数据可视化与前端测试的端到端工程任务，结合规则检查、多模态与智能体裁判评分。",
        },
        "en": {
            "title": "Web Track — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Web track: interactive front-end and GUI engineering tasks evaluated end-to-end with deterministic rule checks, multimodal, and agent judges.",
        },
    },
    "office.html": {
        "zh": {
            "title": "Office 办公数据与文档工作流评测 — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Office 赛道：跨 xlsx、csv、pdf 与 docx 等混合格式文件的真实办公工作流任务，由确定性规则检查与基于证据的裁判融合计分。",
        },
        "en": {
            "title": "Office Track — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Office track: mixed-format file workflow tasks over xlsx, csv, pdf, and docx artifacts, scored with deterministic rule checks and evidence-grounded judges.",
        },
    },
    "security.html": {
        "zh": {
            "title": "Security 红蓝安全对抗评测 — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Security 赛道：覆盖漏洞复现、恶意软件分析、安全运营与智能体攻击面的红蓝双栈安全评测，采用隔离容器程序化验证。",
        },
        "en": {
            "title": "Security Track — Tencent WorkBuddy Bench",
            "desc": "WorkBuddy Bench Security track: red- and blue-team tasks spanning vulnerability reproduction, malware analysis, security operations, and agent security with programmatic verification.",
        },
    },
    "special-tracks.html": {
        "zh": {
            "title": "专项评测 — Tencent WorkBuddy Bench",
            "desc": "专项评测聚焦智能体在专业场景中的工作表现，首期收录 DeskEval 系列的 Slides 评测。",
        },
        "en": {
            "title": "Special Tracks — Tencent WorkBuddy Bench",
            "desc": "Special Tracks collects carefully curated topical evaluations that explore the capabilities and limits of AI agents across professional domains and real work tasks. The current series is DeskEval.",
        },
    },
    "deskeval-slides.html": {
        "zh": {
            "title": "DeskEval Slides 演示文稿评测 — Tencent WorkBuddy Bench",
            "desc": "DeskEval-Slides 通过 192 道真实办公任务，从渲染有效性、结构、内容和视觉四个方面评测智能体生成的演示文稿。",
        },
        "en": {
            "title": "DeskEval Slides presentation benchmark — Tencent WorkBuddy Bench",
            "desc": "DeskEval-Slides evaluates AI-generated presentations across 192 real office tasks, from L0 render validity and L1 structure to L2 content reliability and L3 visual quality.",
        },
    },
}

META_BEGIN = "<!-- meta:begin -->"
META_END = "<!-- meta:end -->"
LB_BEGIN = "<!-- lb:begin -->"
LB_END = "<!-- lb:end -->"


def home_json_ld(lang: str, canonical: str, desc: str) -> str:
    doc = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite",
                "@id": f"{canonical}#website",
                "url": canonical,
                "name": "Tencent WorkBuddy Bench",
                "alternateName": ["WorkBuddy Bench", "WorkBuddyBench"],
                "inLanguage": L10N[lang]["html_lang"],
                "description": desc,
            },
            {
                "@type": "Organization",
                "@id": f"{ORIGIN}/#org",
                "name": "Tencent WorkBuddy Bench",
                "url": f"{ORIGIN}/",
                "logo": {"@type": "ImageObject", "url": f"{ORIGIN}/static/img/wb-icon.png"},
                "sameAs": [
                    "https://github.com/Tencent/workbuddy-bench",
                    "https://huggingface.co/datasets/tencent/workbuddy-bench",
                ],
            },
        ],
    }
    return json_ld(doc).lstrip()


def core_paths(fname: str) -> tuple[str, str]:
    for fn, zh_p, en_p in CORE_PAGES:
        if fn == fname:
            return zh_p, en_p
    raise KeyError(fname)


def render_core_meta(fname: str, lang: str, src_html: str) -> str:
    if META_BEGIN not in src_html or META_END not in src_html:
        raise RuntimeError(f"{fname}: missing {META_BEGIN} … {META_END} markers")
    m_ind = re.search(r"^([ \t]*)" + re.escape(META_BEGIN), src_html, flags=re.M)
    pad = m_ind.group(1) if m_ind else ""
    zh_path, en_path = core_paths(fname)
    zh_url = f"{ORIGIN}{zh_path}"
    en_url = f"{ORIGIN}{en_path}"
    canonical = zh_url if lang == "zh" else en_url
    info = CORE_META[fname][lang]
    title = info["title"]
    desc = info["desc"]
    image = DEFAULT_OG_IMAGE
    og_loc = "zh_CN" if lang == "zh" else "en_US"
    og_alt = "en_US" if lang == "zh" else "zh_CN"
    lines = [
        language_redirect(lang, zh_path),
        font_preloads(lang, compact=fname in LANDING_PAGES),
        f"<title>{esc(title)}</title>",
        f'<meta name="description" content="{esc(desc)}">',
        f'<link rel="canonical" href="{canonical}">',
        f'<link rel="alternate" hreflang="zh-Hans" href="{zh_url}">',
        f'<link rel="alternate" hreflang="en" href="{en_url}">',
        f'<link rel="alternate" hreflang="en-US" href="{en_url}">',
        f'<link rel="alternate" hreflang="x-default" href="{en_url}">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Tencent WorkBuddy Bench">',
        f'<meta property="og:locale" content="{og_loc}">',
        f'<meta property="og:locale:alternate" content="{og_alt}">',
        f'<meta property="og:title" content="{esc(title)}">',
        f'<meta property="og:description" content="{esc(desc)}">',
        f'<meta property="og:url" content="{canonical}">',
        f'<meta property="og:image" content="{image}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{esc(title)}">',
        f'<meta name="twitter:description" content="{esc(desc)}">',
        f'<meta name="twitter:image" content="{image}">',
    ]
    if fname == "index.html":
        lines.append(home_json_ld(lang, canonical, desc))
    body = "\n".join(f"{pad}{ln}" for ln in lines)
    i = src_html.index(META_BEGIN) + len(META_BEGIN)
    j = src_html.index(META_END)
    return f"{src_html[:i]}\n{body}\n{pad}{src_html[j:]}"


def leaderboard_data(posts: list[dict], listed: list[dict]) -> dict:
    js = r"""
const fs = require("fs");
const vm = require("vm");
const site = process.argv[1];
const appEl = { innerHTML: "" };
const ctx = {
  window: {},
  document: {
    getElementById(id) { return id === "app" ? appEl : null; },
    querySelectorAll() { return []; },
  },
};
ctx.window.document = ctx.document;
vm.createContext(ctx);
for (const name of ["roster.js", "data.js", "model-display.js", "app_v2.js"]) {
  vm.runInContext(fs.readFileSync(site + "/" + name, "utf8"), ctx, { filename: name });
}
if (!appEl.innerHTML || !appEl.innerHTML.includes("<table")) {
  throw new Error("leaderboard render returned empty markup");
}
const { rows } = vm.runInContext("SUMMARY", ctx);
process.stdout.write(JSON.stringify({
  board: appEl.innerHTML.trim(), snapshot: ctx.window.LEADERBOARD_DATA._meta,
  models: rows.length, providers: new Set(rows.map(row => row.model.vendor)).size,
}));
"""
    res = subprocess.run(
        ["node", "-e", js, str(SITE)],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(res.stdout)
    data["featured"] = next(iter(research_cards(posts, listed)), None)
    data["published"] = listed
    return data


def home_updates(src: str, data: dict, lang: str) -> str:
    """Keep a forthcoming feature out of the dated publication history."""
    zh = lang == "zh"
    date = esc(data["snapshot"]["generated"])
    stats = f"""<p class="board-stats">
          <span><b>{data["models"]}</b> {"个模型" if zh else "models"}</span>
          <span><b>{data["providers"]}</b> {"家机构" if zh else "providers"}</span>
          <time datetime="{date}">{"更新于" if zh else "Updated"} {date}</time>
        </p>"""

    feature = ""
    post = data["featured"]
    if post:
        meta = post["meta"]
        show = lang if lang in post["langs"] else "zh"
        label = "研究预告" if zh else "Coming soon"
        if not meta.get("placeholder"):
            label = "最新研究" if zh else "Latest research"
        feature = f"""<a class="board-feature" href="{post_url(meta['slug'], show)}">
        <div class="feature-art">{cover_html(post, eager=True)}<span>{label}</span></div>
        <h2>{esc(meta[show]["title"])}{layout.ARROW}</h2>
      </a>"""

    heading = "更新记录" if zh else "Changelog"
    snapshot = f"{'榜单更新' if zh else 'Leaderboard update'} {date.replace('-', '')}"
    changes = [(date, "#leaderboard", snapshot, snapshot)]
    for p in data["published"]:
        meta = p["meta"]
        if p is post or meta.get("placeholder"):
            continue
        show = lang if lang in p["langs"] else "zh"
        article = meta[show]
        changes.append((meta["date"], post_url(meta["slug"], show),
                        article.get("short_title", article["title"]), article["title"]))
    entries = []
    for stamp, url, title, full in sorted(changes, key=lambda c: c[0], reverse=True)[:4]:
        entries.append(f'          <li><a href="{esc(url)}" title="{esc(full)}">'
                       f'<time datetime="{esc(stamp)}">{esc(stamp[5:])}</time>'
                       f'<span>{esc(title)}</span></a></li>')
    updates = f"""{feature}
      <section class="board-changes">
        <h2>{heading}</h2>
        <ol>
{chr(10).join(entries)}
        </ol>
      </section>"""

    for key, block, indent in (("snapshot", stats, "        "), ("updates", updates, "      "),
                               ("more", layout.explore(lang), "    ")):
        begin, end = f"<!-- {key}:begin -->", f"<!-- {key}:end -->"
        i, j = src.index(begin) + len(begin), src.index(end)
        src = f"{src[:i]}\n{indent}{block}\n{indent}{src[j:]}"
    return src


def insert_board(fname: str, src: str, board: str) -> str:
    if LB_BEGIN not in src or LB_END not in src:
        raise RuntimeError(f"{fname}: missing <!-- lb:begin --> … <!-- lb:end --> markers")
    i = src.index(LB_BEGIN) + len(LB_BEGIN)
    j = src.index(LB_END, i)
    return f"{src[:i]}\n          {board}\n          {src[j:]}"


def render_resources(lang: str) -> str:
    fname = "resources.html"
    path, _ = core_paths(fname)
    css, js = assets(INDEX_CSS, INDEX_JS)
    page = f"""<!DOCTYPE html>
<html lang="{L10N[lang]['html_lang']}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  {META_BEGIN}
  {META_END}
  <link rel="icon" type="image/png" href="/static/img/wb-icon.png">
{css}
</head>
<body class="resource-page">
<!-- generated by blog-src/build.py -->
{layout.shell(lang, path)}
  <main class="bench-content">
{layout.resources(lang)}
{layout.END}
{js}
</body>
</html>
"""
    return render_core_meta(fname, lang, page)


def update_shell(src: str, lang: str, path: str) -> str:
    begin, end = "<!-- shell:begin -->", "<!-- shell:end -->"
    i, j = src.index(begin) + len(begin), src.index(end)
    return refresh_versions(f"{src[:i]}\n{layout.shell(lang, path)}\n  {src[j:]}")


def render_core_zh(fname: str, src_html: str, data: dict) -> str:
    if fname == "resources.html":
        return render_resources("zh")
    out = render_core_meta(fname, "zh", src_html)
    if fname == "index.html":
        out = insert_board(fname, out, f'<div id="app">\n{data["board"]}\n          </div>')
        out = home_updates(out, data, "zh")
    return update_shell(out, "zh", core_paths(fname)[0])


def render_core_en(fname: str, zh_html: str, data: dict) -> str:
    if fname == "resources.html":
        return render_resources("en")
    zh_path, _ = core_paths(fname)
    if fname == "deskeval-slides.html":
        # Slides has independently maintained English content.
        src = (SITE / "en-US" / fname).read_text(encoding="utf-8")
        return update_shell(render_core_meta(fname, "en", src), "en", zh_path)
    out = render_core_meta(fname, "en", zh_html)
    if '<html lang="zh-Hans"' not in out:
        raise RuntimeError(f"{fname}: missing <html lang=\"zh-Hans\"")
    out = out.replace('<html lang="zh-Hans"', '<html lang="en-US"', 1)

    m_body = re.search(r'<body class="lang-zh([^"]*)">', out)
    if not m_body:
        raise RuntimeError(f"{fname}: missing <body class=\"lang-zh...\">")
    notice = f"<!-- generated by blog-src/build.py from {fname}; edit {fname}, not this file -->"
    out = (
        out[:m_body.start()]
        + f'<body class="lang-en{m_body.group(1)}">\n  {notice}'
        + out[m_body.end():]
    )

    out = re.sub(
        r'\b(href|src)=(["\'])(static/|wbds-|site\.js|lang\.js|roster\.js|data\.js|app_v2\.js|report/)',
        r"\1=\2/\3",
        out,
    )
    out = re.sub(r'(["\'])(static/img/)', r"\1/\2", out)
    out = out.replace('href="/"', 'href="/en-US/"')
    out = re.sub(r'href="/(#[^"]*)"', r'href="/en-US/\1"', out)
    out = re.sub(
        r'href="(overview|code|web|office|security|special-tracks|deskeval-slides)\.html(#[^"]*)?"',
        lambda m: f'href="/en-US/{m.group(1)}.html{m.group(2) or ""}"',
        out,
    )
    out = out.replace('href="en-US/research/"', 'href="/en-US/research/"')
    out = out.replace('href="research/"', 'href="/research/"')
    if fname == "index.html":
        out = home_updates(out, data, "en")
    return update_shell(out, "en", zh_path)


def render_robots_txt() -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {ORIGIN}/sitemap.xml\n"


def render_sitemap_xml(listed: list[dict]) -> str:
    urls = [f"{ORIGIN}{zh_p}" for _, zh_p, _ in CORE_PAGES]
    urls += [f"{ORIGIN}{en_p}" for _, _, en_p in CORE_PAGES]
    if listed:
        urls.append(f"{ORIGIN}/research/")
        urls.append(f"{ORIGIN}/en-US/research/")
        for p in listed:
            slug = p["meta"]["slug"]
            for lang in p["langs"]:
                urls.append(f"{ORIGIN}{post_url(slug, lang)}")
    entries = "\n".join(f"  <url><loc>{esc(u)}</loc></url>" for u in urls)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )


def refresh_versions(src: str) -> str:
    return re.sub(
        r'((?:href|src)=")/?(wbds-detail\.css|wbds-chrome\.css|leaderboard\.css|leaderboard-chart\.js|token-efficiency\.js|site\.js|lang\.js|roster\.js|data\.js|app_v2\.js|model-display\.js|deskeval-slides/assets/(?:wb-theme\.css|site-app\.js))\?v=[^"]+',
        lambda m: f'{m[1]}/{m[2]}?v={version(m[2])}',
        src,
    )


def supplementary_pages():
    path = SITE / "404.html"
    nav = "\n      ".join(
        [layout.navigation(lang, None, None) for lang in ("zh", "en")] +
        [layout.language_switch(lang) for lang in ("zh", "en")]
    )
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"<!-- nav:begin -->.*?<!-- nav:end -->",
                    f"<!-- nav:begin -->\n      {nav}\n      <!-- nav:end -->", source, flags=re.S)
    yield path, refresh_versions(source)

    # Preserve bookmarks from the previous preview without publishing a version switch.
    for folder, lang in (("", "zh"), ("cn", "zh"), ("en-US", "en")):
        for old, page in (("base.html", "index.html"), ("pro-overview.html", "overview.html")):
            target = layout.local(lang, core_paths(page)[0])
            yield SITE / folder / old, render_alias(target, CORE_META[page][lang]["title"])
        for section in ("blog", "research"):
            old = SITE / folder / section / "workbuddy-bench-pro/index.html"
            yield old, render_alias(post_url("workbuddy-bench-2-0", lang), "WorkBuddy Bench 2.0")


def check_site(posts: list[dict], listed: list[dict]) -> list[str]:
    errors: list[str] = []

    # 1. Self-check JSON-LD escaping & unlisted post invariants
    tricky = json_ld({"t": "</script><!-- & \u2028\u2029"})
    body_ld = re.search(r"<script type=\"application/ld\+json\">(.*)</script>", tricky)
    if not body_ld:
        errors.append("json_ld: wrapper missing")
    else:
        raw_ld = body_ld.group(1)
        if any(tok in raw_ld for tok in ("</script", "<!--", "&", "\u2028", "\u2029")):
            errors.append("json_ld: unsafe characters were not escaped")
        if json.loads(raw_ld)["t"] != "</script><!-- & \u2028\u2029":
            errors.append("json_ld: round-trip value mismatch")

    unlisted_meta = {
        "slug": "_unlisted-probe",
        "date": "2026-12-03",
        "listed": False,
        "authors": ["Tester"],
        "zh": {"title": "Unlisted </script> Probe", "summary": "Summary & <tag>"},
    }
    unlisted_html = render_post(unlisted_meta, "zh", "<p>Body</p>", ["zh"])
    if '<meta name="robots" content="noindex">' not in unlisted_html:
        errors.append("render_post: unlisted post missing noindex meta")
    if "</script><!--" in unlisted_html or "Unlisted </script>" in unlisted_html.split("</head>")[0].split("application/ld+json")[1]:
        errors.append("render_post: JSON-LD did not escape </script>")
    sm_with_listed_only = render_sitemap_xml(listed)
    if "_unlisted-probe" in sm_with_listed_only or "/blog/" in sm_with_listed_only or "/cn/" in sm_with_listed_only:
        errors.append("sitemap.xml: contains excluded paths")
    if "lastmod" in sm_with_listed_only or "dateModified" in unlisted_html:
        errors.append("metadata: unexpected lastmod/dateModified emitted")

    for post in posts:
        meta = post["meta"]
        if meta.get("featured") and meta.get("cover", "").startswith("/"):
            if not (SITE / meta["cover"].lstrip("/")).is_file():
                errors.append(f'missing featured cover: {meta["cover"]}')
        if meta.get("placeholder") and post_url(meta["slug"], "zh") in sm_with_listed_only:
            errors.append(f'unpublished article in sitemap: {meta["slug"]}')

    # Local assets are deployed with the static pages, including the inline brand image.
    for asset in [*INDEX_CSS, *INDEX_JS, *CSS, *JS, "static/img/bench/share.png", "static/img/bench/compact.svg",
                  "static/img/bench/app.png", "static/img/wb-icon.png",
                  "leaderboard.css", "leaderboard-chart.js", "token-efficiency.js", "app_v2.js",
                  "model-display.js", "static/img/bench/models.svg",
                  "static/fonts/inter-latin.woff2", "static/fonts/notosanssc.woff2", "static/fonts/notosanssc-ui.woff2"]:
        if not (SITE / asset).is_file():
            errors.append(f"missing site asset: {asset}")
    for slug, _, _, _, url in layout.RESOURCES:
        if not (SITE / layout.ART.lstrip("/") / f"{slug}.svg").is_file():
            errors.append(f"missing resource illustration: {slug}")
        if url.startswith("/") and not (SITE / url.lstrip("/")).is_file():
            errors.append(f"missing resource: {url}")
    for art, url, _, _ in layout.EXPLORE:
        if not (SITE / layout.ART.lstrip("/") / "explore" / f"{art}.svg").is_file():
            errors.append(f"missing homepage illustration: {art}")
        for lang in ("zh", "en"):
            target = layout.local(lang, url) + ("index.html" if url.endswith("/") else "")
            if not (SITE / target.lstrip("/")).is_file():
                errors.append(f"missing homepage destination: {target}")

    # 2. Check core templates and generated site outputs for drift
    data = leaderboard_data(posts, listed)
    expected_files: list[tuple[Path, str]] = [
        (SITE / "robots.txt", render_robots_txt()),
        (SITE / "sitemap.xml", sm_with_listed_only),
    ]
    for fname, zh_path, _ in CORE_PAGES:
        src_path = SITE / fname
        src_html = src_path.read_text(encoding="utf-8") if src_path.exists() else ""
        zh_expected = render_core_zh(fname, src_html, data)
        if zh_expected != src_html:
            errors.append(f"{fname}: head metadata or leaderboard is out of sync (run blog-src/build.py)")
        expected_files.append((SITE / "en-US" / fname, render_core_en(fname, zh_expected, data)))
        expected_files.append((SITE / "cn" / fname, render_alias(zh_path, CORE_META[fname]["zh"]["title"])))
    expected_files.extend([
        (SITE / "special-series.html", render_alias("/special-tracks.html", CORE_META["special-tracks.html"]["zh"]["title"])),
        (SITE / "en-US/special-series.html", render_alias("/en-US/special-tracks.html", CORE_META["special-tracks.html"]["en"]["title"])),
        (SITE / "cn/special-series.html", render_alias("/special-tracks.html", CORE_META["special-tracks.html"]["zh"]["title"])),
    ])

    expected_files.extend(supplementary_pages())
    for p in posts:
        meta, slug = p["meta"], p["meta"]["slug"]
        for lang, body in p["bodies"].items():
            out = SITE / ("research" if lang == "zh" else "en-US/research") / slug / "index.html"
            expected_files.append((out, render_post(meta, lang, body, p["langs"])))
        expected_files.append((SITE / "cn/research" / slug / "index.html", render_alias(post_url(slug, "zh"), meta["zh"]["title"])))
        for old, lang in (("blog", "zh"), ("cn/blog", "zh"), ("en-US/blog", "en")):
            lg = lang if lang in p["bodies"] else "zh"
            expected_files.append((SITE / old / slug / "index.html", render_alias(post_url(slug, lg), meta[lg]["title"])))
    cards = research_cards(posts, listed)
    if cards:
        expected_files.extend([
            (SITE / "research/index.html", render_index("zh", cards)),
            (SITE / "en-US/research/index.html", render_index("en", cards)),
            (SITE / "cn/research/index.html", render_alias("/research/", "研究")),
            (SITE / "blog/index.html", render_alias("/research/", "研究")),
            (SITE / "cn/blog/index.html", render_alias("/research/", "研究")),
            (SITE / "en-US/blog/index.html", render_alias("/en-US/research/", "Research")),
        ])
    for path, content in expected_files:
        if not path.is_file():
            errors.append(f"{path.relative_to(SITE)}: missing generated file")
        elif path.read_text(encoding="utf-8") != content:
            errors.append(f"{path.relative_to(SITE)}: generated file is out of date (run blog-src/build.py)")

    # 3. Check core pages metadata, canonical URLs, links, and noindex pages
    titles, descs = set(), set()
    core_checks = [
        *((SITE / fn, zh_p, False) for fn, zh_p, _ in CORE_PAGES),
        *((SITE / "en-US" / fn, en_p, True) for fn, _, en_p in CORE_PAGES),
    ]
    for page_path, canon_path, is_en in core_checks:
        if not page_path.is_file():
            continue
        rel_label = str(page_path.relative_to(SITE))
        txt = page_path.read_text(encoding="utf-8")
        # 2.0 may be promoted as research, but the board and its data remain 1.0.
        public = re.sub(r"<!-- updates:begin -->.*?<!-- updates:end -->", "", txt, flags=re.S)
        if any(x in public for x in ("Bench Pro", "Bench 2.0", "基础版", "pro-overview.html", "workbuddy-bench-pro/")):
            errors.append(f"{rel_label}: stale version or link to unpublished content")
        if page_path.name == "index.html":
            for marker in ('class="bench-intro"', 'class="board-index"', 'class="board-changes"',
                           'class="lb-table"', 'class="edition">1.0<', 'id="avg-exclusion"'):
                if marker not in txt:
                    errors.append(f"{rel_label}: missing leaderboard content {marker}")
            cursor = 0
            for key in ("metrics", "capabilities", "token-efficiency", "leaderboard"):
                position = txt.find(f'id="{key}"')
                if position <= cursor or f'href="#{key}"' not in txt:
                    errors.append(f"{rel_label}: missing or misplaced section {key}")
                cursor = position
            if data["featured"]:
                slug = data["featured"]["meta"]["slug"]
                lang = "en" if is_en and "en" in data["featured"]["langs"] else "zh"
                if f'class="board-feature" href="{post_url(slug, lang)}"' not in txt:
                    errors.append(f"{rel_label}: missing featured research link")
            if not (0 <= txt.find('src="/app_v2.js?') < txt.find('src="/leaderboard-chart.js?')
                    < txt.find('src="/token-efficiency.js?')):
                errors.append(f"{rel_label}: check leaderboard script order")
            if any(marker in txt for marker in ('id="takeaways"', '核心结论', 'Key Takeaways')):
                errors.append(f"{rel_label}: outdated leaderboard copy")
        mt = re.search(r"<title>([^<]+)</title>", txt)
        md = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', txt)
        mc = re.search(r'<link\s+rel="canonical"\s+href="([^"]+)"', txt)
        if not mt or not mt.group(1).strip():
            errors.append(f"{rel_label}: missing <title>")
        elif mt.group(1) in titles:
            errors.append(f"{rel_label}: duplicate <title>")
        else:
            titles.add(mt.group(1))
        if not md or not md.group(1).strip():
            errors.append(f"{rel_label}: missing meta description")
        elif md.group(1) in descs:
            errors.append(f"{rel_label}: duplicate meta description")
        else:
            descs.add(md.group(1))
        expected_canon = f"{ORIGIN}{canon_path}"
        if not mc or mc.group(1) != expected_canon:
            errors.append(f"{rel_label}: canonical {mc.group(1) if mc else None!r} != {expected_canon!r}")
        if re.search(r'href="[^"]*index\.html', txt):
            errors.append(f"{rel_label}: contains non-canonical index.html href")
        if is_en and re.search(r'\b(?:href|src)="(?:static/|wbds-|site\.js|lang\.js|roster\.js|data\.js|app_v2\.js|report/)', txt):
            errors.append(f"{rel_label}: contains unrewritten relative asset URL")

    for noindex_page in [SITE / "404.html", *sorted((SITE / "static/figures").rglob("*.html"))]:
        txt = noindex_page.read_text(encoding="utf-8")
        if not re.search(r'<meta\s+name="robots"\s+content="noindex"', txt, flags=re.I):
            errors.append(f"{noindex_page.relative_to(SITE)}: missing noindex meta")
    return errors


# ---------------------------------------------------------------- driver

def load(post_dir: Path) -> tuple[dict | None, dict[str, str], list[str]]:
    errors: list[str] = []
    meta_path = post_dir / "meta.json"
    if not meta_path.exists():
        return None, {}, [f"{post_dir.name}: missing meta.json"]
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return None, {}, [f"{post_dir.name}/meta.json: {e}"]
    meta.setdefault("slug", post_dir.name)
    bodies = {}
    for lang in ("zh", "en"):
        p = post_dir / f"body.{lang}.html"
        if p.exists():
            bodies[lang] = p.read_text(encoding="utf-8")
            if lang not in meta or "title" not in meta.get(lang, {}):
                errors.append(f"{post_dir.name}: body.{lang}.html exists but meta.json has no {lang}.title")
    if "zh" not in bodies:
        errors.append(f"{post_dir.name}: missing body.zh.html")
    if meta.get("placeholder"):
        meta["listed"] = False
    elif "date" not in meta:
        errors.append(f"{post_dir.name}/meta.json: missing date")
    return meta, bodies, errors


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(f"  wrote {path.relative_to(SITE)}")


def serve_site(port: int) -> int:
    import functools
    import http.server

    class PagesHandler(http.server.SimpleHTTPRequestHandler):
        def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
            nf = SITE / "404.html"
            if code == 404 and nf.is_file() and self.command != "HEAD":
                body = nf.read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().send_error(code, message, explain)

    handler = functools.partial(PagesHandler, directory=str(SITE))
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    with http.server.ThreadingHTTPServer(("0.0.0.0", port), handler) as httpd:
        print(f"serving {SITE} on http://0.0.0.0:{port}/ (with 404.html fallback)", flush=True)
        httpd.serve_forever()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--check", action="store_true", help="validate only")
    ap.add_argument("--serve", type=int, metavar="PORT", help="serve static site with GitHub Pages 404.html fallback")
    args = ap.parse_args()
    if args.serve:
        return serve_site(args.serve)

    dirs = sorted(
        d for d in SRC.iterdir()
        if d.is_dir() and (not d.name.startswith("_") or d.name in args.slugs) and (d / "meta.json").exists()
    )
    all_errors: list[str] = []
    posts = []
    for d in dirs:
        meta, bodies, errors = load(d)
        all_errors += errors
        if meta is None:
            continue
        for lang, body in bodies.items():
            e, w = check_body(d.name, lang, body)
            all_errors += e
            for msg in w:
                print(f"  warn: {msg}")
            bodies[lang] = ensure_h2_ids(body)
        posts.append({"dir": d, "meta": meta, "bodies": bodies, "langs": sorted(bodies)})

    listed = [p for p in posts if p["meta"].get("listed", True) and not p["dir"].name.startswith("_")]
    listed.sort(key=lambda p: p["meta"].get("research_order", math.inf))
    listed.sort(key=lambda p: p["meta"]["date"], reverse=True)

    if all_errors:
        print("build failed:")
        for e in all_errors:
            print(f"  error: {e}")
        return 1
    if args.check:
        site_errors = check_site(posts, listed)
        if site_errors:
            print("check failed:")
            for e in site_errors:
                print(f"  error: {e}")
            return 1
        print(f"ok: {len(posts)} post(s) and site outputs valid")
        return 0

    selected = [p for p in posts if not args.slugs or p["meta"]["slug"] in args.slugs or p["dir"].name in args.slugs]
    for p in selected:
        meta, slug = p["meta"], p["meta"]["slug"]
        print(f"{slug}:")
        for lang, body in p["bodies"].items():
            out = SITE / ("research" if lang == "zh" else "en-US/research") / slug / "index.html"
            write(out, render_post(meta, lang, body, p["langs"]))
        write(SITE / "cn/research" / slug / "index.html", render_alias(post_url(slug, "zh"), meta["zh"]["title"]))
        for old, lang in (("blog", "zh"), ("cn/blog", "zh"), ("en-US/blog", "en")):
            if lang not in p["bodies"]:
                lang = "zh"
            if (SITE / old / slug).is_dir():
                shutil.rmtree(SITE / old / slug)
            write(SITE / old / slug / "index.html", render_alias(post_url(slug, lang), meta[lang]["title"]))
        src_assets = p["dir"] / "assets"
        if src_assets.is_dir():
            for lang, body in p["bodies"].items():
                dst = SITE / ("research" if lang == "zh" else "en-US/research") / slug / "assets"
                if dst.exists():
                    shutil.rmtree(dst)
                if lang == "zh":
                    shutil.copytree(src_assets, dst)
                    print(f"  copied {dst.relative_to(SITE)}/")
                else:
                    used = [f for f in src_assets.iterdir() if f.is_file()
                            and re.search(rf'["\'(](?:\./)?assets/{re.escape(f.name)}\b', body)]
                    if used:
                        dst.mkdir(parents=True, exist_ok=True)
                        for f in used:
                            shutil.copy2(f, dst / f.name)
                        print(f"  copied {dst.relative_to(SITE)}/")

        src_images = p["dir"] / "images"
        if src_images.is_dir():
            for lang, body in p["bodies"].items():
                dst = SITE / ("research" if lang == "zh" else "en-US/research") / slug / "images"
                if dst.exists():
                    shutil.rmtree(dst)
                used = [f for f in src_images.rglob("*") if f.is_file() and f"images/{f.relative_to(src_images).as_posix()}" in body]
                if used:
                    dst.mkdir(parents=True, exist_ok=True)
                    for f in used:
                        rel = f.relative_to(src_images)
                        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, dst / rel)
                    print(f"  copied {dst.relative_to(SITE)}/")

    cards = research_cards(posts, listed)
    if cards:
        print("index:")
        write(SITE / "research/index.html", render_index("zh", cards))
        write(SITE / "en-US/research/index.html", render_index("en", cards))
        write(SITE / "cn/research/index.html", render_alias("/research/", "研究"))
        write(SITE / "blog/index.html", render_alias("/research/", "研究"))
        write(SITE / "cn/blog/index.html", render_alias("/research/", "研究"))
        write(SITE / "en-US/blog/index.html", render_alias("/en-US/research/", "Research"))
    else:
        print("index: no listed post, list pages left untouched")

    print("site:")
    data = leaderboard_data(posts, listed)
    for fname, zh_path, _ in CORE_PAGES:
        src_path = SITE / fname
        src_html = src_path.read_text(encoding="utf-8") if src_path.exists() else ""
        zh_out = render_core_zh(fname, src_html, data)
        if zh_out != src_html:
            write(src_path, zh_out)
        write(SITE / "en-US" / fname, render_core_en(fname, zh_out, data))
        write(SITE / "cn" / fname, render_alias(zh_path, CORE_META[fname]["zh"]["title"]))
    write(SITE / "special-series.html", render_alias("/special-tracks.html", CORE_META["special-tracks.html"]["zh"]["title"]))
    write(SITE / "en-US/special-series.html", render_alias("/en-US/special-tracks.html", CORE_META["special-tracks.html"]["en"]["title"]))
    write(SITE / "cn/special-series.html", render_alias("/special-tracks.html", CORE_META["special-tracks.html"]["zh"]["title"]))
    write(SITE / "robots.txt", render_robots_txt())
    write(SITE / "sitemap.xml", render_sitemap_xml(listed))

    for path, content in supplementary_pages():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            write(path, content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
