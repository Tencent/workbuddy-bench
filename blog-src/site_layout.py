"""Shared static site components. All paths are relative to the site root."""
from pathlib import Path

SRC = Path(__file__).resolve().parent
ART = "/static/img/bench"
# Keep one SVG viewport and rendering path for the entire header, including the collapsed home page.
BRAND = (SRC / "brand.svg").read_text(encoding="utf-8").strip()
ARROW = """<svg class="jump" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 16 16 4M5 4H16V15"/></svg>"""
NAV = [
    ("/", "排行榜", "Leaderboard"),
    ("/overview.html", "概览", "Overview"),
    ("/research/", "研究", "Research"),
    ("/resources.html", "资源", "Resources"),
]
EXPLORE = [
    ("overview", "/overview.html", "评测集概览", "Overview"),
    ("slides", "/special-tracks.html", "专项评测", "Special tracks"),
    ("research", "/research/", "研究文章", "Research"),
    ("resources", "/resources.html", "项目资源", "Resources"),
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

    tracks = [("/overview.html", "概览" if zh else "Overview")]
    tracks.extend((f"/{name.lower()}.html", name) for name in ("Code", "Web", "Office", "Security"))
    items = [link(url, name) for url, name in tracks]
    special = link("/special-tracks.html", "专项评测" if zh else "Special tracks")
    if path in ("/special-tracks.html", "/deskeval-slides.html"):
        child = link("/deskeval-slides.html", "Slides")
        special = f'<div class="bench-special">{special}<div class="bench-subtracks">{child}</div></div>'
    items.append(special)
    return f"""    <nav class="bench-directory" aria-label="{"评测集" if zh else "Dataset"}">
      <h2>{"评测集目录" if zh else "Dataset"} <span class="edition">1.0</span></h2>
      {chr(10).join(items)}
    </nav>"""


def navigation(lang, section, path):
    links = []
    for url, cn, en in NAV:
        state = ""
        if url == section:
            state = ' aria-current="page"' if path == url else ' aria-current="true"'
        label = cn if lang == "zh" else en
        if url == "/research/":
            label = f'{label}<span class="bench-new" aria-hidden="true">NEW</span>'
        links.append(f'<a href="{local(lang, url)}"{state}>{label}</a>')
    name = "主导航" if lang == "zh" else "Main navigation"
    return f'<nav class="bench-nav {lang}" aria-label="{name}">{"".join(links)}</nav>'


def language_switch(lang, path=None):
    """Show the current language and link directly to the other translation."""
    if lang == "zh":
        label, action = "中文", "中文，切换到英文"
        code, locale, hint = "en", "en-US", "Switch to English"
    else:
        label, action = "EN", "EN, switch to Chinese"
        code, locale, hint = "zh", "zh-Hans", "切换到中文"
    if path is None:
        tag = "button"
        attrs = f'class="bench-langs {lang}" type="button" data-lang-btn="{code}"'
    else:
        tag = "a"
        attrs = f'class="bench-langs" data-language="{code}" href="{local(code, path)}" hreflang="{locale}"'
    return f"""<{tag} {attrs} translate="no" title="{hint}" aria-label="{action}">
        <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.55" aria-hidden="true">
          <circle cx="10" cy="10" r="8.6"/>
          <ellipse cx="10" cy="10" rx="3.7" ry="8.6"/>
          <path d="M1.4 10h17.2"/>
        </svg>
        <span>{label}</span>
      </{tag}>"""


def shell(lang, path, bilingual=True, *, article_toc=True):
    """Overview and articles have a local directory. The three other tabs use the full page."""
    zh = lang == "zh"
    section = path if path in ("/", "/resources.html") else "/overview.html"
    if path.startswith("/research/"):
        section = "/research/"
    side = ""
    menu = ""
    if section == "/overview.html" or (section == "/research/" and section != path and article_toc):
        side = '\n  <aside class="bench-side" id="bench-side">'
        if section == "/overview.html":
            side += "\n" + directory(lang, path)
        menu = f"""<button class="bench-menu" type="button" aria-expanded="false" aria-controls="bench-side" aria-label="{'目录' if zh else 'Contents'}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M2 6H22M2 12H22M2 18H22"/></svg>
      </button>"""
    languages = language_switch(lang, path) if bilingual else ""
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
      {navigation(lang, section, path)}
      {menu}{languages}
    </div>
  </header>
  <div class="bench-width bench-layout{'' if side else ' bench-wide'}">{side}"""


CONTENT = """  </aside>
  <main class="bench-content">"""
END = """  </main>
  </div>"""


def explore(lang):
    zh = lang == "zh"
    cards = []
    for art, url, cn, en in EXPLORE:
        cards.append(f"""        <a class="bench-card" href="{local(lang, url)}">
          <img src="{ART}/explore/{art}.svg" width="320" height="320" loading="lazy" alt="">
          <span>{cn if zh else en}{ARROW}</span>
        </a>""")
    return f"""<nav class="board-more" id="more" aria-labelledby="more-title">
      <div class="chart-head">
        <h2 id="more-title">{"探索更多" if zh else "Explore more"}</h2>
      </div>
      <div class="more-links">
{chr(10).join(cards)}
      </div>
    </nav>"""


def resources(lang):
    zh = lang == "zh"
    cards = []
    for slug, cn, en, dest, url in RESOURCES:
        edition = ""
        if slug in ("github", "hugging-face"):
            edition = "<small>（1.0）</small>" if zh else "<small> (1.0)</small>"
        cards.append(f"""      <a class="bench-card" href="{url}">
        <div class="resource-art"><img src="{ART}/{slug}.svg" width="448" height="150" alt=""></div>
        <div class="resource-label"><h2>{cn if zh else en}{edition}</h2><span>{dest}</span>{ARROW}</div>
      </a>""")
    return f"""    <div class="bench-heading"><h1>{"资源" if zh else "Resources"}</h1></div>
    <div class="bench-cards resources">
{chr(10).join(cards)}
    </div>"""
