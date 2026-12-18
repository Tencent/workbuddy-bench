"""Link reported findings to slide previews without changing any score records."""
from html import escape
import re

from lxml import etree, html

from .labels import L1_EN, l1_check_name, l3_dim_name


def _pages(values, count, *, zero_based=False):
    pages = []
    for value in values or ():
        if isinstance(value, bool):
            continue
        try:
            page = int(value) + int(zero_based)
        except (TypeError, ValueError):
            continue
        if 1 <= page <= count and page not in pages:
            pages.append(page)
    return pages


def _l2c_findings(l2, tr):
    for item in (l2.get("l2c") or {}).get("requirements") or []:
        if item.get("verdict") in ("partial", "unmet"):
            yield (
                tr("Requirement: ", "用户意图：") + str(item.get("text") or ""),
                item.get("evidence") or item.get("gap") or tr("Unmet requirement", "要求未完全满足"),
                item.get("slides"),
            )


def _l2ab_findings(l2, count, tr):
    specs = (
        ("l2a", "miswritten", tr("Numeric mismatch", "数字源核对")),
        ("l2b", "contradictions", tr("Contradiction", "源材料核对：反对")),
        ("l2b", "unsupported_examples", tr("Unsupported claim", "源材料核对：缺少支持")),
    )
    for part, field, title in specs:
        block = l2.get(part) or {}
        if block.get("diagnostic_only"):
            continue
        for item in block.get(field) or []:
            if not isinstance(item, dict):
                continue
            loc = item.get("locator") or {}
            detail = (
                item.get("claim")
                or item.get("text")
                or loc.get("snippet")
                or item.get("reason")
                or item.get("raw")
            )
            yield title, detail, _pages([loc.get("slide")], count, zero_based=True)


def _l2d_findings(l2, tr):
    for item in (l2.get("l2d") or {}).get("claims") or []:
        assessment = item.get("fact_assessment") or {}
        charged = not assessment.get("penalty_exempt") and all(
            (assessment.get(k) or 0) > 0 for k in ("gap", "responsibility", "weight")
        )
        if charged or item.get("verdict") in ("contradict", "unsupported"):
            parts = (item.get("text"), item.get("reason") or item.get("why"))
            detail = "\n".join(str(v) for v in parts if v)
            slides = item.get("slides") or [item.get("slide")]
            yield tr("External verification", "外部事实核验"), detail, slides


def _l2e_findings(l2, tr):
    specs = (
        ("intra_findings", tr("Slide coherence", "页内组织")),
        ("cross_findings", tr("Deck coherence", "页间组织")),
    )
    for field, title in specs:
        for item in (l2.get("l2e") or {}).get(field) or []:
            if item.get("severity", 1) > 0:
                yield title, item.get("detail"), item.get("slides")


def _content_findings(l2, count, tr):
    yield from _l2c_findings(l2, tr)
    yield from _l2ab_findings(l2, count, tr)
    yield from _l2d_findings(l2, tr)
    yield from _l2e_findings(l2, tr)


def _l1_findings(block, count, tr):
    from .html import _issue_pages

    for check in block.get("checks") or []:
        code = check.get("checker")
        if code == "whitespace_service" or check.get("status") not in ("ok", "degraded"):
            continue
        if check.get("passed") and (check.get("score") is None or check["score"] >= 1):
            continue
        pages = _pages(_issue_pages(check.get("evidence") or {}), count, zero_based=True)
        name = tr(L1_EN.get(code, code), l1_check_name(code))
        yield name, tr(name, check.get("message") or name), pages


def _l3_obs_indices(item, obs, count):
    from .html import _legacy_cross_page_indices

    if type(item.get("slide")) is int:
        return [item["slide"]]
    indices = obs.get("slide_indices")
    if indices:
        return indices
    return (
        _legacy_cross_page_indices(obs.get("region"), count)
        or _legacy_cross_page_indices(obs.get("observation"), count)
    )


def _l3_item_findings(item, count, tr):
    audit_items = (item.get("deduction") or {}).get("items") or []
    audit = {entry.get("index"): entry for entry in audit_items}
    code = item.get("dimension") or "L3"
    base_title = tr(code.replace("_", " ").capitalize(), l3_dim_name(code))
    for i, obs in enumerate(item.get("evidence") or []):
        if not isinstance(obs, dict) or obs.get("polarity") != "negative":
            continue
        indices = _l3_obs_indices(item, obs, count)
        title = base_title
        entry = audit.get(i) or {}
        if entry and not (entry.get("counted") and entry.get("points", 0) > 0):
            title += tr(" · Unscored", " · 未计分证据")
        yield title, obs.get("observation"), _pages(indices, count, zero_based=True)


def _l3_findings(block, count, tr):
    for item in block.get("per_item") or []:
        yield from _l3_item_findings(item, count, tr)
    ws = (block.get("evidence_blend") or {}).get("whitespace") or {}
    for page in ws.get("pages") or []:
        if not page.get("exempt") and (page.get("deduction_100") or 0) > 0:
            yield (
                tr("Whitespace", "留白扣分"),
                tr("Whitespace deduction applied", "原留白审计将本页列为实际扣分页"),
                _pages([page.get("slide")], count, zero_based=True),
            )


def _findings(result, key, count, tr):
    block = result.get(key) or {}
    if key == "l1":
        yield from _l1_findings(block, count, tr)
    elif key == "l2":
        yield from _content_findings(block, count, tr)
    elif key == "l3":
        yield from _l3_findings(block, count, tr)


def _link(page, label):
    return (f'<a class="evidence-page-link" data-evidence-page="{page}" '
            f'href="#slide-{page}">{label}</a>')


def evidence_index(result, key, count, tr):
    rows = []
    seen = set()
    for title, text, values in _findings(result, key, count, tr):
        pages = _pages(values, count)
        identity = (title, str(text), tuple(pages))
        if not text or identity in seen:
            continue
        seen.add(identity)
        links = "".join(_link(p, tr(f"Slide {p}", f"第 {p} 页")) for p in pages)
        if not links:
            links = ('<a class="evidence-page-link" href="#preview" data-evidence-preview="true">'
                     + tr("Deck preview", "未标明具体页 · 整册预览") + "</a>")
        rows.append(f'<li class="evidence-jump-item" id="evidence-{key}-{len(rows)+1}">'
                    f'<div class="evidence-jump-kind">{escape(str(title))}</div>'
                    f'<div class="evidence-jump-detail">{escape(str(text))}</div>'
                    f'<div class="evidence-jump-pages">{links}</div></li>')
    heading = tr(f"Negative evidence · {len(rows)}", f"负面证据页码索引 · {len(rows)} 条")
    hint = tr("Select a slide to inspect its annotations. Evidence counts are not deduction counts.",
              "点击页码展开原页及标注；跨页证据可逐页查看。索引用于定位原证据，条数不等同计分问题数。")
    return (f'<details class="evidence-page-index" data-evidence-layer="{key}">'
            f'<summary>{heading}</summary><p class="evidence-jump-note">{hint}</p>'
            f'<ol>{"".join(rows)}</ol></details>')


_REFERENCE = re.compile(r"第\s*\d+(?:\s*[,，、/–—至到-]\s*\d+)*\s*页|"
                        r"(?<![\w])(?:[Pp]\s*|[Ss]lides?\s+)\d+(?:\s*[-–—/、,，]\s*[Pp]?\s*\d+)*")


def _build_page_span(value, count):
    span = etree.Element("span", {"class": "evidence-inline-pages"})
    end = 0
    for number in re.finditer(r"\d+", value):
        raw = number.group()
        if len(raw) > 8 or not 1 <= int(raw) <= count:
            continue
        page = str(int(raw))
        if len(span) > 0:
            span[-1].tail = value[end:number.start()]
        else:
            span.text = value[:number.start()]
        attrs = {
            "class": "evidence-inline-page",
            "href": "#slide-" + page,
            "data-evidence-page": page,
        }
        etree.SubElement(span, "a", attrs).text = raw
        end = number.end()
    if len(span) == 0:
        return None
    span[-1].tail = value[end:]
    return span


def _annotate_text_node(text, count):
    matches = list(_REFERENCE.finditer(text))
    if not matches:
        return
    node = text.getparent()
    container = node.getparent() if text.is_tail else node
    index = container.index(node) + 1 if text.is_tail else 0
    last = 0
    for match in matches:
        span = _build_page_span(match.group(), count)
        if span is None:
            continue
        if last:
            container[index - 1].tail = text[last:match.start()]
        elif text.is_tail:
            node.tail = text[:match.start()]
        else:
            node.text = text[:match.start()]
        container.insert(index, span)
        index += 1
        last = match.end()
        span.tail = text[last:]


def _link_table_slides(root, count):
    headers = ("Slide", "Slides", "页", "页面", "涉及页")
    for table in root.iter("table"):
        for i, th in enumerate(table.xpath("./thead/tr/th | ./tr/th")):
            if th.text_content().strip() not in headers:
                continue
            for cell in table.xpath(f"./tbody/tr/td[{i+1}] | ./tr/td[{i+1}]"):
                value = cell.text_content().strip()
                if cell.xpath(".//a") or not re.fullmatch(r"[Pp]?\d{1,8}", value):
                    continue
                page = int(value.lstrip("Pp"))
                if 1 <= page <= count:
                    cell.text = None
                    del cell[:]
                    cell.append(html.fragment_fromstring(_link(page, value)))


def link_references(body, count):
    """Annotate text nodes only. Leave source snippets, existing links and SVG intact."""
    if not body or not count:
        return body
    root = html.fragment_fromstring(body, create_parent="div")
    xpath = (
        ".//text()[not(ancestor::a or ancestor::pre or ancestor::code"
        " or ancestor::svg or ancestor::script or ancestor::style)]"
    )
    for text in root.xpath(xpath):
        _annotate_text_node(text, count)
    _link_table_slides(root, count)
    return html.tostring(root, encoding="unicode")[5:-6]
