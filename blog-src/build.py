#!/usr/bin/env python3
"""Build blog pages from blog-src/<slug>/ into the static site.

Each post directory holds:
  meta.json       shared fields plus per-language title/summary
  body.zh.html    article body fragment (required)
  body.en.html    article body fragment (optional)
  assets/         optional; copied next to the generated page

Outputs (paths relative to the site root):
  research/<slug>/index.html           zh page
  cn/research/<slug>/index.html        redirect alias to the zh page
  en-US/research/<slug>/index.html     en page, only when body.en.html exists
  research/index.html, en-US/research/index.html   list pages (skipped when no listed post)
  blog/..., en-US/blog/..., cn/blog/...            redirect aliases for the old /blog/ URLs

Usage:
  python3 blog-src/build.py              build every post
  python3 blog-src/build.py <slug> ...   build the given posts (list pages are still rebuilt)
  python3 blog-src/build.py --check      validate only, write nothing
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import re
import shutil
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
SITE = SRC.parent
CNAME = (SITE / "CNAME").read_text(encoding="utf-8").strip() if (SITE / "CNAME").exists() else ""
ORIGIN = f"https://{CNAME}" if CNAME else ""
DEFAULT_OG_IMAGE = f"{ORIGIN}/static/img/wb-bench.png"

L10N = {
    "zh": {
        "html_lang": "zh-Hans", "locale": "cn", "blog": "/research/",
        "nav": ["排行榜", "概览", "研究", "论文", "代码", "数据集", "技能包"],
        "home": "Tencent WorkBuddy Bench 首页", "lang_label": "语言切换", "theme": "切换明暗主题",
        "toc": "目录", "read": "已读", "minutes": "{n} 分钟阅读",
        "by": "作者：", "back": "← 全部文章", "index_title": "研究",
        "index_sub": "WorkBuddy Bench 团队在智能体评测上的研究、方法与工程实践。",
        "zh_only": "",
        "all_posts": "更多文章", "short_minutes": "{n} 分钟",
    },
    "en": {
        "html_lang": "en-US", "locale": "en-US", "blog": "/en-US/research/",
        "nav": ["Leaderboard", "Overview", "Research", "Paper", "Code", "Dataset", "Skill Bundle"],
        "home": "Tencent WorkBuddy Bench home", "lang_label": "Language switcher", "theme": "Toggle theme",
        "toc": "Contents", "read": "Read", "minutes": "{n} min read",
        "by": "By ", "back": "← All posts", "index_title": "Research",
        "index_sub": "Research, methods, and engineering from the WorkBuddy Bench team on evaluating agents.",
        "zh_only": "Chinese only",
        "all_posts": "More posts", "short_minutes": "{n} min",
    },
}

CSS = ["wbds-detail.css", "wbds-chrome.css", "blog-post.css", "wbviz.css"]
JS = ["site.js", "blog.js", "wbviz.js", "blog-post.js"]
INDEX_CSS = ["wbds-detail.css", "wbds-chrome.css", "blog-post.css", "wbviz.css", "blog.css"]
INDEX_JS = ["site.js", "blog.js"]

THEME_INIT = ("<script>(function(){try{var t=localStorage.getItem('cbTheme');var d=(t==='dark'||(t==null&&"
              "window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches));"
              "document.documentElement.setAttribute('data-theme',d?'dark':'light');}catch(e){}})();</script>")

ICON_MOON = '<svg class="ic-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>'
ICON_SUN = '<svg class="ic-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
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


def topbar(lang: str) -> str:
    t = L10N[lang]
    hrefs = ["/index.html#leaderboard", "/overview.html", t["blog"], "/report/main.pdf",
             "https://github.com/Tencent/workbuddy-bench",
             "https://huggingface.co/datasets/tencent/workbuddy-bench",
             "https://github.com/Tencent/workbuddy-bench/tree/main/.agents/skills"]
    current = ' class="is-current"'
    nav = "\n".join(
        f'        <a{current if i == 2 else ""} href="{h}">{esc(n)}</a>'
        for i, (n, h) in enumerate(zip(t["nav"], hrefs))
    )
    zh_active = ' class="active"' if lang == "zh" else ""
    en_active = ' class="active"' if lang == "en" else ""
    return f"""  <nav class="topbar">
    <div class="bar-inner">
      <a class="topbar__brand" href="/index.html" aria-label="{esc(t['home'])}">
        <img class="theme-logo--light" src="/static/img/wb-bench.png?v=2" alt="Tencent WorkBuddy Bench">
        <img class="theme-logo--dark" src="/static/img/wb-bench-light.png?v=2" alt="Tencent WorkBuddy Bench">
      </a>
      <div class="topbar__nav">
{nav}
      </div>
      <div class="topbar__controls">
        <div class="seg lang-toggle" aria-label="{esc(t['lang_label'])}">
          <button type="button" data-blog-locale="cn"{zh_active}>中文</button>
          <button type="button" data-blog-locale="en-US"{en_active}>EN</button>
        </div>
        <button class="theme-toggle" id="themeToggle" aria-label="{esc(t['theme'])}">
          {ICON_MOON}
          {ICON_SUN}
        </button>
      </div>
    </div>
  </nav>"""


FOOTER = """  <footer class="site-footer">
    <div class="site-footer__inner">
      <p class="site-footer__byline">Tencent Youtu Lab · Keen &amp; Yunding Security Lab · WorkBuddy</p>
    </div>
  </footer>"""


def post_url(slug: str, lang: str) -> str:
    return f"/research/{slug}/" if lang == "zh" else f"/en-US/research/{slug}/"


def alternates(slug: str | None, langs: list[str]) -> str:
    def url(lang: str) -> str:
        return f"{ORIGIN}{post_url(slug, lang) if slug else L10N[lang]['blog']}"
    out = []
    if "zh" in langs:
        out.append(f'  <link rel="alternate" hreflang="zh-Hans" href="{url("zh")}">')
    if "en" in langs:
        out.append(f'  <link rel="alternate" hreflang="en-US" href="{url("en")}">')
    out.append(f'  <link rel="alternate" hreflang="x-default" href="{url("zh" if "zh" in langs else "en")}">')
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
        if "<figcaption" in fig and "wb-chart" not in fig and "compare--data" not in fig and "<table" not in fig:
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
    figs = body.count('class="wb-viz') + body.count('class="wb-replay')
    return max(1, math.ceil(units + figs * 0.5))


# ---------------------------------------------------------------- pages

TEAM = "WorkBuddy Bench Team"


def byline(meta: dict, lang: str) -> tuple[str, str]:
    """(people, team); legacy posts list the team itself under `authors`."""
    team = meta.get("team", TEAM)
    people = [a for a in meta.get("authors", []) if a != team]
    return ("、" if lang == "zh" else ", ").join(people), team


def render_post(meta: dict, lang: str, body: str, langs: list[str]) -> str:
    t = L10N[lang]
    m = meta[lang]
    slug = meta["slug"]
    title = m["title"]
    minutes = m.get("minutes") or reading_minutes(body, lang)
    people, team = byline(meta, lang)
    authors = f"{people} · {team}" if people else team
    head_by = f'<strong>{esc(people)}</strong><span class="post-byline__team">{esc(team)}</span>' if people else f"<strong>{esc(team)}</strong>"
    back_label = t["back"].removeprefix("← ")
    links, scripts = assets(CSS, JS)
    robots = '\n  <meta name="robots" content="noindex">' if not meta.get("listed", True) else ""
    raster = meta.get("cover") and not meta["cover"].endswith(".svg")
    if raster:
        og_img_url = f"{ORIGIN}{post_url(slug, 'zh')}{meta['cover']}"
    elif (SRC / slug / "assets" / "cover.png").is_file():
        og_img_url = f"{ORIGIN}{post_url(slug, 'zh')}assets/cover.png"
    else:
        og_img_url = DEFAULT_OG_IMAGE
    canonical = f"{ORIGIN}{post_url(slug, lang)}"
    subtitle = f'\n      <p class="post-alt">{esc(m["subtitle"])}</p>' if m.get("subtitle") else ""
    return f"""<!DOCTYPE html>
<html lang="{t['html_lang']}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(title)} — Tencent WorkBuddy Bench</title>
  <meta name="description" content="{esc(m.get('summary', ''))}">{robots}
  <meta property="og:type" content="article">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(m.get('summary', ''))}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{og_img_url}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" type="image/png" href="/static/img/wb-icon.png?v=6">
  <link rel="canonical" href="{canonical}">
{alternates(slug, langs)}
{links}
  {THEME_INIT}
</head>
<body class="post-page" data-locale="{t['locale']}">
<!-- generated by blog-src/build.py from blog-src/{slug}/; edit the source, not this file -->

{topbar(lang)}

  <nav class="post-toc" aria-label="{t['toc']}">
    <a class="post-back post-toc__back" href="{t['blog']}">{ICON_BACK}<span>{back_label}</span></a>
    <span class="post-toc__label">{t['toc']}</span>
    <ol><span class="post-toc__progress"></span></ol>
    <div class="post-toc__meta">{t['read']} <span data-read-pct>0%</span></div>
  </nav>

  <article class="post">
    <header class="post-head">
      <a class="post-back post-head__back" href="{t['blog']}">{ICON_BACK}<span>{back_label}</span></a>
      <div class="post-kicker">
        <time datetime="{meta['date']}">{meta['date']}</time>
        <span>{t['minutes'].format(n=minutes)}</span>
      </div>
      <h1>{format_title(title)}</h1>{subtitle}
      <div class="post-byline">{head_by}</div>
      <div class="ruler" aria-hidden="true"></div>
    </header>

    <details class="post-toc-inline">
      <summary>{t['toc']}</summary>
      <ol></ol>
    </details>

{body.strip()}

    <footer class="post-end">
      <span>{t['by']}{esc(authors)}</span>
      <a href="{t['blog']}">{t['back']}</a>
    </footer>
  </article>

{FOOTER}

{scripts}
</body>
</html>
"""


def render_alias(target: str, title: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-Hans">
<head>
  <meta charset="UTF-8">
  <title>{esc(title)} — Tencent WorkBuddy Bench</title>
  <link rel="canonical" href="{ORIGIN}{target}">
  <meta http-equiv="refresh" content="0; url={target}">
  <script>window.location.replace("{target}" + window.location.search + window.location.hash);</script>
</head>
<body>
  <p>正在跳转到 <a href="{target}">{target}</a>…</p>
</body>
</html>
"""


def cover_html(p: dict) -> str:
    cover = p["meta"].get("cover")
    if not cover:
        return ""
    if cover.endswith(".svg"):
        path = p["dir"] / cover
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""
    return f'<img src="{post_url(p["meta"]["slug"], "zh")}{cover}" alt="" loading="lazy">'


def render_index(lang: str, posts: list[dict]) -> str:
    t = L10N[lang]
    links, scripts = assets(INDEX_CSS, INDEX_JS)

    def view(p: dict) -> dict:
        m = p["meta"]
        show = lang if lang in p["langs"] else "zh"
        flags = []
        if show != lang and t["zh_only"]:
            flags.append(t["zh_only"])
        return {"m": m, "mm": m[show], "href": post_url(m["slug"], show), "minutes": p["minutes"][show],
                "flags": "".join(f'<span class="bl-flag">{esc(f)}</span>' for f in flags),
                "authors": " · ".join(x for x in byline(m, lang) if x),
                "people": byline(m, lang)[0], "team": byline(m, lang)[1]}

    def card(p: dict, size: str) -> str:
        r = view(p)
        title = format_title(r["mm"]["title"]) if size == "big" else esc(r["mm"]["title"])
        tag = "h2" if size == "big" else "h3"
        art = cover_html(p) if size != "grid" else ""
        if size != "grid":
            art = art.replace("<svg ", '<svg preserveAspectRatio="xMidYMid slice" ', 1)
            art = f'<div class="bl-art">{art}</div>' if art else '<div class="bl-art is-blank" aria-hidden="true"></div>'
        who = esc(r["people"] or r["team"])
        return f"""      <a class="bl-card bl-card--{size}" href="{r['href']}">
        {art}<div class="bl-card__body">
          <div class="bl-meta"><time datetime="{r['m']['date']}">{r['m']['date']}</time>{r['flags']}</div>
          <{tag} class="bl-card__title">{title}</{tag}>
          <p class="bl-card__sum">{esc(r['mm'].get('summary', ''))}</p>
          <div class="bl-card__foot"><span>{who}</span><span>{t['short_minutes'].format(n=r['minutes'])}</span></div>
        </div>
      </a>"""

    feat = posts[:3]
    side = "".join(card(p, "side") for p in feat[1:])
    side_html = f'\n      <div class="bl-feat__side">\n{side}\n      </div>' if side else ""
    lead_html = f"""    <section class="bl-feat{'' if side else ' is-solo'}">
{card(feat[0], "big")}{side_html}
    </section>"""

    rest = posts[3:]
    list_html = ""
    if rest:
        list_html = f"""

    <section class="bl-all" aria-labelledby="bl-all-h">
      <div class="bl-all__bar">
        <h2 id="bl-all-h">{t['all_posts']}<span class="bl-count">{len(rest)}</span></h2>
      </div>
      <div class="bl-grid">
{chr(10).join(card(p, "grid") for p in rest)}
      </div>
    </section>"""

    langs = ["zh", "en"]
    canonical = f"{ORIGIN}{t['blog']}"
    return f"""<!DOCTYPE html>
<html lang="{t['html_lang']}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{t['index_title']} — Tencent WorkBuddy Bench</title>
  <meta name="description" content="{esc(t['index_sub'])}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{t['index_title']} — Tencent WorkBuddy Bench">
  <meta property="og:description" content="{esc(t['index_sub'])}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{DEFAULT_OG_IMAGE}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" type="image/png" href="/static/img/wb-icon.png?v=6">
  <link rel="canonical" href="{canonical}">
{alternates(None, langs)}
{links}
  {THEME_INIT}
</head>
<body class="blog-page" data-locale="{t['locale']}">
<!-- generated by blog-src/build.py; edit blog-src/, not this file -->

{topbar(lang)}

  <main class="bl">
    <h1 class="bl-h1">{t['index_title']}</h1>

{lead_html}{list_html}
  </main>

{FOOTER}

{scripts}
</body>
</html>
"""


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
    for key in ("date",):
        if key not in meta:
            errors.append(f"{post_dir.name}/meta.json: missing {key}")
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
        posts.append({"dir": d, "meta": meta, "bodies": bodies, "langs": sorted(bodies),
                      "minutes": {lg: meta.get(lg, {}).get("minutes") or reading_minutes(b, lg) for lg, b in bodies.items()}})

    if all_errors:
        print("build failed:")
        for e in all_errors:
            print(f"  error: {e}")
        return 1
    if args.check:
        print(f"ok: {len(posts)} post(s) valid")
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
                    used = [f for f in src_assets.iterdir() if f.is_file() and f"assets/{f.name}" in body]
                    if used:
                        dst.mkdir(parents=True, exist_ok=True)
                        for f in used:
                            shutil.copy2(f, dst / f.name)
                        print(f"  copied {dst.relative_to(SITE)}/")

    listed = [p for p in posts if p["meta"].get("listed", True)]
    listed.sort(key=lambda p: p["meta"]["date"], reverse=True)
    if listed:
        print("index:")
        write(SITE / "research/index.html", render_index("zh", listed))
        write(SITE / "en-US/research/index.html", render_index("en", listed))
        write(SITE / "cn/research/index.html", render_alias("/research/", "研究"))
        write(SITE / "blog/index.html", render_alias("/research/", "研究"))
        write(SITE / "cn/blog/index.html", render_alias("/research/", "研究"))
        write(SITE / "en-US/blog/index.html", render_alias("/en-US/research/", "Research"))
    else:
        print("index: no listed post, list pages left untouched")

    nf = SITE / "404.html"
    if nf.is_file():
        nf_src = nf.read_text(encoding="utf-8")
        nf_out = re.sub(
            r"/(wbds-detail\.css|wbds-chrome\.css|site\.js|lang\.js)\?v=[^\"']+",
            lambda m: f"/{m.group(1)}?v={version(m.group(1))}",
            nf_src,
        )
        if nf_out != nf_src:
            write(nf, nf_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
