"""Assess text organization within slides and across the deck."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import combinations

from core.pages import page_offset
from core.providers import Provider, ProviderUnavailable, Request, extract_json

PROMPT_VERSION = "l2e-1.3"
NUMERIC_PROMPT_VERSION = "l2e-numeric-1.1"

INTRA, CROSS = "intra", "cross"
RULE, MODEL, HYBRID = "rule", "model", "hybrid"

COVER, AGENDA, SECTION, CONTENT, DATA, CLOSING = (
    "cover", "agenda", "section", "content", "data", "closing")
ROLES = (COVER, AGENDA, SECTION, CONTENT, DATA, CLOSING)

#:
#:
#:
LOAD_BANDS: dict[str, tuple[int, int, int]] = {
    COVER: (4, 140, 18),
    AGENDA: (12, 320, 40),
    SECTION: (2, 100, 20),
    CONTENT: (40, 640, 52),
    DATA: (16, 560, 52),
    CLOSING: (2, 160, 20),
}

OVERLOAD_MARGIN = 1.25
OVERLOAD_FULL_RATIO = 1.75

LATIN_TOKEN_UNITS = 2

_REFERENCE_PAGE_RE = re.compile(
    r"参\s*考\s*文\s*献|参考资料|资料来源|引用文献|references?|bibliography|works\s+cited",
    re.IGNORECASE)
_LATIN_TOKEN = re.compile(r"[A-Za-z0-9]+(?:['’.\-][A-Za-z0-9]+)*")
_CJK_CHAR = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")

SEVERITY: dict[str, float] = {
    "intra_info_overload": 0.5,
    "intra_info_sparse": 0.3,
    "intra_repetition": 0.4,
    "intra_contradiction": 1.0,
    "cross_section_order": 1.0,
    "cross_numeric_conflict": 1.0,
    "cross_claim_conflict": 1.0,
    "cross_repetition": 0.5,
    "cross_logic_anomaly": 0.5,
}

CROSS_BUDGET_RATIO = 0.25
CROSS_BUDGET_FLOOR = 2.0

NEAR_DUPLICATE = 0.85
MIN_DEDUP_CHARS = 12

FURNITURE_SHARE = 0.6
FURNITURE_MIN_PAGES = 3

MODEL_MAX_TOKENS = 8000
MAX_OUTLINE_CHARS = 12_000
MAX_NUMERIC_CANDIDATES = 40

_RECOVERABLE_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
)

_PUNCT = re.compile(r"[\s\u3000，。、；：！？,.;:!?（）()\[\]【】「」“”\"'·・\-—_/|]+")
_NUMBER = re.compile(
    r"(?<![\d.])(?P<value>[+-]?\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>万亿元|亿元|万元|千元|百万元|%|％|万亿|亿|万|千|百万|"
    r"个百分点|百分点|pct|港元|美元|人民币|元|人|家|个|倍|天|小时|分钟|"
    r"MPa|GPa|pt|px|GB|MB|km|kg)?")
_CONTEXT_WINDOW = 48
_HAS_WORD = re.compile(r"[\u4e00-\u9fffA-Za-z]")
_CLAUSE_BREAK = re.compile(r"[，,。；;！？!?\n]")
_ORDINAL_PREFIX = re.compile(
    r"(?:part|chapter|section|module|unit|lesson|step)\s*$", re.IGNORECASE)
_PAGE_PREFIX = re.compile(r"(?:p|page|页)\s*$", re.IGNORECASE)
_GENERIC_NUMERIC_LABELS = {
    "同比", "同比增长", "同比下降", "同比提升",
    "环比", "环比增长", "环比下降", "环比提升",
    "增长", "下降", "提升", "增加", "减少", "连续", "连续个",
}
_SCALED_UNITS = {
    "千": Decimal("1000"),
    "千元": Decimal("1000"),
    "万": Decimal("10000"),
    "万元": Decimal("10000"),
    "百万": Decimal("1000000"),
    "百万元": Decimal("1000000"),
    "亿": Decimal("100000000"),
    "亿元": Decimal("100000000"),
    "万亿": Decimal("1000000000000"),
    "万亿元": Decimal("1000000000000"),
}
_UNIT_DIMENSIONS = {
    "%": "ratio", "％": "ratio", "倍": "ratio",
    "pct": "ratio_delta", "百分点": "ratio_delta", "个百分点": "ratio_delta",
    "千": "scaled", "千元": "scaled", "万": "scaled", "万元": "scaled",
    "百万": "scaled", "百万元": "scaled", "亿": "scaled",
    "亿元": "scaled", "万亿": "scaled", "万亿元": "scaled", "元": "scaled",
    "港元": "scaled", "美元": "scaled", "人民币": "scaled",
    "人": "count", "家": "count", "个": "count",
    "天": "duration", "小时": "duration", "分钟": "duration",
    "GB": "data", "MB": "data", "km": "length", "kg": "mass",
    "MPa": "pressure", "GPa": "pressure", "pt": "length", "px": "length",
}

_ORDINALS = (
    re.compile(r"第\s*([一二三四五六七八九十百\d]+)\s*[章节篇部分讲课]"),
    re.compile(r"(?:part|chapter|section|module|unit)\s*([0-9]{1,2})", re.IGNORECASE),
    re.compile(r"^\s*(\d{1,2})\s*[/／]\s*\d{1,2}\s*$"),
    re.compile(r"^\s*0(\d)\s*$"),
    re.compile(r"^\s*(\d{1,2})\s*[、.．]\s*\S"),
)

_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
              "八": 8, "九": 9, "十": 10}

_AGENDA_RE = re.compile(r"目\s*录|议\s*程|大\s*纲|本章内容|contents?|agenda|outline",
                        re.IGNORECASE)
_CLOSING_RE = re.compile(r"谢\s*谢|感谢|敬请|thank|q\s*&\s*a|问答|联系我们|contact",
                         re.IGNORECASE)
_AGENDA_ITEM_RE = re.compile(
    r"^\s*0?([1-9]\d?)(?=\s|[、.．:：\-—]|$)"
    r"\s*(?:[、.．:：\-—]\s*)?(.*)$")
_PAGE_NUMBER_LINE = re.compile(r"^\s*\d{1,3}\s*[/／]\s*\d{1,3}\s*$")
_PAGE_RANGE = re.compile(
    r"(?:(?:p(?:age)?\s*|第\s*)(\d{1,3})|"
    r"(\d{1,3})(?=\s*(?:[-–—~至到]\s*\d{1,3})?\s*页))"
    r"\s*(?:[-–—~至到]\s*(\d{1,3}))?\s*(?:页)?",
    re.IGNORECASE)
_AGENDA_TERM_SPLIT = re.compile(
    r"[\s\u3000·・、，,；;：:/|—\-（）()【】\[\]《》<>]+")
_MODEL_TOC_CLAIM = re.compile(
    r"目\s*录|议\s*程|大\s*纲|contents?|agenda|outline", re.IGNORECASE)

ROLE_CN = {COVER: "封面", AGENDA: "目录页", SECTION: "章节页",
           CONTENT: "内容页", DATA: "数据页", CLOSING: "收束页"}


def _role_cn(role: str) -> str:
    return ROLE_CN.get(role, role)


@dataclass
class Finding:
    """A text organization issue within or across slides."""

    code: str
    scope: str
    slides: list[int] = field(default_factory=list)
    detail: str = ""
    detector: str = RULE
    evidence: list[object] = field(default_factory=list)
    weight: float | None = None

    @property
    def severity(self) -> float:
        if self.weight is not None:
            return self.weight
        return SEVERITY.get(self.code, 0.5)

    def to_dict(self) -> dict:
        evidence = []
        for item in self.evidence[:4]:
            if isinstance(item, dict):
                clean = {
                    key: value
                    for key, value in item.items()
                    if key in {"page", "text", "value", "unit"}
                    and isinstance(value, (str, int, float))
                }
                if clean.get("text"):
                    clean["text"] = str(clean["text"])[:160]
                evidence.append(clean)
            else:
                evidence.append(str(item)[:160])
        return {
            "code": self.code,
            "scope": self.scope,
            "slides": self.slides,
            "detail": self.detail[:300],
            "detector": self.detector,
            "severity": self.severity,
            "evidence": evidence,
        }


@dataclass
class CoherenceResult:
    available: bool = False
    measurement_status: str = "unmeasured"
    unavailable_reason: str | None = None
    rules_only: bool = False
    findings: list[Finding] = field(default_factory=list)
    roles: dict[int, str] = field(default_factory=dict)
    role_source: dict[int, str] = field(default_factory=dict)
    load: list[dict] = field(default_factory=list)
    slide_count: int = 0
    furniture: list[str] = field(default_factory=list)
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    numeric_candidates: int = 0
    numeric_review_status: str = "not_run"
    errors: list[str] = field(default_factory=list)

    def of_scope(self, scope: str) -> list[Finding]:
        return [f for f in self.findings if f.scope == scope]

    @property
    def intra_score(self) -> float | None:
        """Cap deductions at one per slide before averaging the remaining scores."""
        if not self.available or not self.slide_count:
            return None
        deductions: dict[int, float] = {}
        for finding in self.of_scope(INTRA):
            for slide in finding.slides or []:
                deductions[slide] = deductions.get(slide, 0.0) + finding.severity
        total = sum(1.0 - min(1.0, deductions.get(page, 0.0))
                    for page in self.pages)
        return total / self.slide_count

    @property
    def cross_score(self) -> float | None:
        if not self.available or not self.slide_count:
            return None
        if self.slide_count < 2:
            return None
        budget = max(CROSS_BUDGET_FLOOR, CROSS_BUDGET_RATIO * self.slide_count)
        spent = sum(f.severity for f in self.of_scope(CROSS))
        return max(0.0, 1.0 - spent / budget)

    @property
    def score(self) -> float | None:
        parts = [s for s in (self.intra_score, self.cross_score) if s is not None]
        return sum(parts) / len(parts) if parts else None

    @property
    def ab_score(self) -> float | None:
        if self.intra_score is None and self.cross_score is None:
            return None
        from core.scoring import l2_scoring_ab
        return l2_scoring_ab.organization_value(
            f.severity for f in self.findings if f.scope in (INTRA, CROSS)
        )

    @property
    def pages(self) -> list[int]:
        return sorted(self.roles) or []

    @property
    def nothing_to_judge(self) -> str | None:
        if self.available and not self.slide_count:
            return "deck_has_no_slide"
        return None

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "measurement_status": self.measurement_status,
            "unavailable_reason": self.unavailable_reason,
            "rules_only": self.rules_only,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "slide_count": self.slide_count,
            "intra_score": (None if self.intra_score is None
                            else round(self.intra_score, 4)),
            "cross_score": (None if self.cross_score is None
                            else round(self.cross_score, 4)),
            "score": None if self.score is None else round(self.score, 4),
            "page_roles": [{"page": page, "role": self.roles[page],
                            "role_from": self.role_source.get(page, RULE)}
                           for page in self.pages],
            "information_load": self.load,
            "findings_total": len(self.findings),
            "findings_by_detector": {
                RULE: sum(1 for f in self.findings if f.detector == RULE),
                MODEL: sum(1 for f in self.findings if f.detector == MODEL),
                HYBRID: sum(1 for f in self.findings if f.detector == HYBRID)},
            "numeric_candidates": self.numeric_candidates,
            "numeric_review_status": self.numeric_review_status,
            "intra_findings": [f.to_dict() for f in self.of_scope(INTRA)],
            "cross_findings": [f.to_dict() for f in self.of_scope(CROSS)],
            "running_furniture": self.furniture[:10],
            "errors": self.errors,
        }


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

def normalize(text: str) -> str:
    return _PUNCT.sub("", (text or "")).lower()


def bigrams(text: str) -> set[str]:
    norm = normalize(text)
    if len(norm) < 2:
        return {norm} if norm else set()
    return {norm[i:i + 2] for i in range(len(norm) - 1)}


def similarity(left: str, right: str) -> float:
    a, b = bigrams(left), bigrams(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class PageText:
    page: int
    title: str = ""
    lines: list[str] = field(default_factory=list)
    chars: int = 0
    has_chart: bool = False
    has_table: bool = False
    notes: str = ""

    @property
    def body(self) -> str:
        return "\n".join(self.lines)


def page_texts(state: dict) -> list[PageText]:
    """Extract text for each slide."""
    offset = page_offset(state)
    pages: list[PageText] = []
    for slide in state.get("slides", []):
        page = PageText(page=int(slide.get("slide_index", 0)) + offset,
                        notes=(slide.get("notes") or "").strip())
        for shape in slide.get("shapes", []):
            kind = shape.get("type")
            page.has_chart = page.has_chart or kind == "chart"
            page.has_table = page.has_table or kind == "table"
            text = (shape.get("text") or "").strip()
            role = str(shape.get("role") or "").lower()
            if not text:
                continue
            if not page.title and role in ("title", "ctr_title", "subtitle"):
                page.title = re.sub(r"\s+", " ", text)[:120]
            for line in (ln.strip() for ln in text.splitlines()):
                if line:
                    page.lines.append(line)
        if not page.title and page.lines:
            page.title = page.lines[0][:120]
        page.chars = sum(len(normalize(line)) for line in page.lines)
        pages.append(page)
    return pages


def infer_role(page: PageText, index: int, total: int) -> str:
    """Infer the slide role from its content."""
    joined = " ".join(page.lines)
    if _AGENDA_RE.search(page.title or "") or (
            _AGENDA_RE.search(joined) and page.chars < 400):
        return AGENDA
    if index == 0:
        return COVER
    if index == total - 1 and _CLOSING_RE.search(joined):
        return CLOSING
    if _ordinal_of(page) is not None and page.chars <= LOAD_BANDS[SECTION][1]:
        return SECTION
    if page.has_chart or page.has_table:
        return DATA
    if page.chars <= LOAD_BANDS[SECTION][1] and len(page.lines) <= 3:
        return SECTION
    return CONTENT


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

def reading_units(text: str) -> int:
    """Group content into reading units."""
    return (len(_CJK_CHAR.findall(text or ""))
            + LATIN_TOKEN_UNITS * len(_LATIN_TOKEN.findall(text or "")))


def _overload_weight(ratio: float) -> float:
    span = OVERLOAD_FULL_RATIO - 1.0
    share = min(1.0, max(0.0, (ratio - 1.0) / span))
    return round(SEVERITY["intra_info_overload"] * share, 3)


def _load_findings(pages: list[PageText], roles: dict[int, str],
                   bands: dict[str, tuple[int, int, int]],
                   furniture: set[str] | None = None,
                   ) -> tuple[list[Finding], list[dict]]:
    findings: list[Finding] = []
    load: list[dict] = []
    furniture = furniture or set()
    for page in pages:
        role = roles.get(page.page, CONTENT)
        low, high, max_lines = bands.get(role, bands[CONTENT])
        body = [line for line in page.lines
                if normalize(line) not in furniture
                and not _PAGE_NUMBER_LINE.fullmatch(line)]
        units = sum(reading_units(line) for line in body)
        reference = bool(_REFERENCE_PAGE_RE.search(page.title or ""))
        ratio = max(units / high if high else 0.0,
                    len(body) / max_lines if max_lines else 0.0)
        state = "ok"
        if reference:
            state = "reference"
        elif units > high * OVERLOAD_MARGIN or len(body) > max_lines:
            state = "overload"
            findings.append(Finding(
                "intra_info_overload", INTRA, [page.page],
                f"{_role_cn(role)}正文约 {units} 字 / {len(body)} 段"
                f"（不含页眉页脚，英文按词折算），"
                f"该角色的合理上限是 {high} 字 / {max_lines} 段",
                weight=_overload_weight(ratio)))
        elif page.chars < low:
            state = "sparse"
            findings.append(Finding(
                "intra_info_sparse", INTRA, [page.page],
                f"{_role_cn(role)}只有 {page.chars} 字，低于该角色的下限 {low} 字"))
        load.append({"page": page.page, "role": role, "chars": page.chars,
                     "reading_units": units, "body_lines": len(body),
                     "lines": len(page.lines), "band_chars": [low, high],
                     "band_lines": max_lines, "state": state})
    return findings, load


def _intra_repetition(pages: list[PageText], furniture: set[str]) -> list[Finding]:
    findings: list[Finding] = []
    for page in pages:
        lines = [ln for ln in page.lines
                 if len(normalize(ln)) >= MIN_DEDUP_CHARS
                 and normalize(ln) not in furniture]
        seen: list[str] = []
        duplicates: list[tuple[str, str]] = []
        for line in lines:
            match = next((s for s in seen if similarity(s, line) >= NEAR_DUPLICATE),
                         None)
            if match is not None:
                duplicates.append((match, line))
            else:
                seen.append(line)
        if duplicates:
            findings.append(Finding(
                "intra_repetition", INTRA, [page.page],
                f"同一页出现 {len(duplicates)} 处近似重复的文字",
                evidence=[f"「{a}」≈「{b}」" for a, b in duplicates[:3]]))
    return findings


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #


def running_furniture(pages: list[PageText]) -> set[str]:
    """Identify repeated page furniture."""
    if len(pages) < FURNITURE_MIN_PAGES:
        return set()
    counts: dict[str, int] = {}
    for page in pages:
        for norm in {normalize(ln) for ln in page.lines if normalize(ln)}:
            counts[norm] = counts.get(norm, 0) + 1
    threshold = max(FURNITURE_MIN_PAGES, int(FURNITURE_SHARE * len(pages)))
    return {text for text, count in counts.items() if count >= threshold}


def _cross_repetition(pages: list[PageText], furniture: set[str]) -> list[Finding]:
    bodies: list[tuple[PageText, str]] = []
    for page in pages:
        kept = [ln for ln in page.lines if normalize(ln) not in furniture]
        body = "\n".join(kept)
        if len(normalize(body)) >= MIN_DEDUP_CHARS * 2:
            bodies.append((page, body))
    findings: list[Finding] = []
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            left, right = bodies[i], bodies[j]
            if similarity(left[1], right[1]) >= NEAR_DUPLICATE:
                findings.append(Finding(
                    "cross_repetition", CROSS, [left[0].page, right[0].page],
                    f"第 {left[0].page} 页与第 {right[0].page} 页正文近似相同",
                    evidence=[left[1][:160], right[1][:160]]))
    return findings


def _ordinal_of(page: PageText) -> int | None:
    for candidate in ([page.title] + page.lines[:3]):
        for pattern in _ORDINALS:
            match = pattern.search(candidate or "")
            if not match:
                continue
            raw = match.group(1)
            if raw.isdigit():
                return int(raw)
            value = _cn_number(raw)
            if value is not None:
                return value
    return None


def _cn_number(text: str) -> int | None:
    if text in _CN_DIGITS:
        return _CN_DIGITS[text]
    if text.startswith("十"):
        return 10 + (_CN_DIGITS.get(text[1:], 0) if len(text) > 1 else 0)
    if text.endswith("十") and len(text) == 2:
        return _CN_DIGITS.get(text[0], 0) * 10
    if len(text) == 3 and text[1] == "十":
        return _CN_DIGITS.get(text[0], 0) * 10 + _CN_DIGITS.get(text[2], 0)
    return None


def _section_order(pages: list[PageText], roles: dict[int, str]) -> list[Finding]:
    numbered = [(p.page, _ordinal_of(p)) for p in pages
                if roles.get(p.page) in (SECTION, AGENDA, CONTENT)]
    numbered = [(page, value) for page, value in numbered
                if value is not None and roles.get(page) == SECTION]
    if len(numbered) < 2:
        return []
    inversions = [(numbered[i], numbered[i + 1])
                  for i in range(len(numbered) - 1)
                  if numbered[i + 1][1] < numbered[i][1]]
    if not inversions:
        return []
    detail = "；".join(
        f"第 {b[0]} 页是章节 {b[1]}，却排在第 {a[0]} 页的章节 {a[1]} 之后"
        for a, b in inversions[:3])
    return [Finding("cross_section_order", CROSS,
                    sorted({p for pair in inversions for p, _ in pair}),
                    detail)]


@dataclass(frozen=True)
class AgendaEntry:
    """An agenda item used to check section order."""

    number: int
    agenda_page: int
    lines: tuple[str, ...]
    declared_pages: frozenset[int]

    @property
    def text(self) -> str:
        return " · ".join(self.lines)


def _declared_pages(text: str) -> frozenset[int]:
    pages: set[int] = set()
    for match in _PAGE_RANGE.finditer(text):
        start = int(match.group(1) or match.group(2))
        end = int(match.group(3) or start)
        if end < start or end - start > 50:
            continue
        pages.update(range(start, end + 1))
    return frozenset(pages)


def _agenda_entries(pages: list[PageText],
                    roles: dict[int, str]) -> list[AgendaEntry]:
    entries: list[AgendaEntry] = []
    for page in pages:
        if (roles.get(page.page) != AGENDA
                and not _AGENDA_RE.search(page.title + "\n" + page.body)):
            continue
        current_number: int | None = None
        current_lines: list[str] = []

        def flush() -> None:
            if current_number is None or not current_lines:
                return
            text = " ".join(current_lines)
            entries.append(AgendaEntry(
                current_number, page.page, tuple(current_lines),
                _declared_pages(text)))

        for line in page.lines:
            if _PAGE_NUMBER_LINE.fullmatch(line):
                continue
            match = _AGENDA_ITEM_RE.fullmatch(line)
            if match:
                flush()
                current_number = int(match.group(1))
                current_lines = [match.group(2).strip()] if match.group(2).strip() else []
            elif current_number is not None and not _AGENDA_RE.fullmatch(line.strip()):
                current_lines.append(line.strip())
        flush()
    if len(entries) < 2:
        return []
    increasing = sum(
        right.number > left.number
        for left, right in zip(entries, entries[1:]))
    return entries if increasing >= len(entries) - 1 else []


def _chapter_ordinal_of(page: PageText) -> int | None:
    patterns = _ORDINALS[:2] + (_ORDINALS[3],)
    for candidate in [page.title] + page.lines[:3]:
        for pattern in patterns:
            match = pattern.search(candidate or "")
            if not match:
                continue
            raw = match.group(1)
            return int(raw) if raw.isdigit() else _cn_number(raw)
    return None


def _agenda_terms(entries: list[AgendaEntry]) -> dict[int, set[str]]:
    raw: dict[int, set[str]] = {}
    counts: dict[str, int] = {}
    for entry in entries:
        terms = {
            normalize(part)
            for line in entry.lines
            for part in _AGENDA_TERM_SPLIT.split(
                _PAGE_RANGE.sub("", line))
            if len(normalize(part)) >= 2
            and not normalize(part).isdigit()
        }
        raw[entry.number] = terms
        for term in terms:
            counts[term] = counts.get(term, 0) + 1
    return {
        number: {term for term in terms if counts.get(term) == 1}
        for number, terms in raw.items()
    }


def _assign_agenda_topics(
        pages: list[PageText], roles: dict[int, str],
        entries: list[AgendaEntry], agenda_pages: set[int],
) -> list[tuple[PageText, int, int]]:
    terms = _agenda_terms(entries)
    assignments: list[tuple[PageText, int, int]] = []
    for page in pages:
        if page.page in agenda_pages or roles.get(page.page) in (COVER, CLOSING):
            continue
        title = normalize(page.title)
        scored = []
        for entry in entries:
            matched = [term for term in terms.get(entry.number, set())
                       if term in title]
            if matched:
                scored.append((max(map(len, matched)), len(matched), entry.number))
        scored.sort(reverse=True)
        if not scored or (len(scored) > 1 and scored[0][:2] == scored[1][:2]):
            continue
        length, count, number = scored[0]
        assignments.append((page, number, length if count == 1 else length + 2))
    return assignments


def _agenda_assignment_findings(
        assignments: list[tuple[PageText, int, int]],
        entry_by_number: dict[int, AgendaEntry],
) -> list[Finding]:
    findings: list[Finding] = []
    for left, right in zip(assignments, assignments[1:]):
        if right[1] >= left[1] or min(left[2], right[2]) < 4:
            continue
        left_entry = entry_by_number[left[1]]
        right_entry = entry_by_number[right[1]]
        findings.append(Finding(
            "cross_logic_anomaly", CROSS,
            sorted({left_entry.agenda_page, left[0].page, right[0].page}),
            f"正文第 {right[0].page} 页对应目录第 {right[1]} 项，"
            f"却排在目录第 {left[1]} 项对应的第 {left[0].page} 页之后",
            evidence=[
                {"page": left[0].page, "text": left[0].title},
                {"page": right[0].page, "text": right[0].title},
                {"page": left_entry.agenda_page, "text": left_entry.text},
                {"page": right_entry.agenda_page, "text": right_entry.text},
            ]))
    return findings


def _agenda_order(pages: list[PageText],
                  roles: dict[int, str]) -> list[Finding]:
    """Compare the agenda with the sequence of section starts."""
    entries = _agenda_entries(pages, roles)
    if not entries:
        return []
    agenda_pages = {entry.agenda_page for entry in entries}
    entry_by_number = {entry.number: entry for entry in entries}
    body_starts = {
        ordinal: page
        for page in pages
        if page.page not in agenda_pages
        and (ordinal := _chapter_ordinal_of(page)) in entry_by_number
    }

    findings: list[Finding] = []
    for entry in entries:
        start = body_starts.get(entry.number)
        if start is None or not entry.declared_pages:
            continue
        if start.page not in entry.declared_pages:
            findings.append(Finding(
                "cross_logic_anomaly", CROSS,
                sorted({entry.agenda_page, start.page}),
                f"目录第 {entry.number} 项标注在第 "
                f"{min(entry.declared_pages)}"
                + (f"–{max(entry.declared_pages)}" if len(entry.declared_pages) > 1 else "")
                + f" 页，但正文章节从第 {start.page} 页开始",
                evidence=[
                    {"page": entry.agenda_page, "text": entry.text},
                    {"page": start.page,
                     "text": start.title or start.lines[0]},
                ]))

    assignments = _assign_agenda_topics(pages, roles, entries, agenda_pages)
    findings.extend(_agenda_assignment_findings(assignments, entry_by_number))
    return findings


@dataclass(frozen=True)
class NumericMention:
    """A numeric expression and its context."""

    id: str
    page: int
    line: str
    raw: str
    unit: str
    value: Decimal
    before: str
    after: str

    @property
    def canonical_value(self) -> Decimal:
        return self.value * _SCALED_UNITS.get(self.unit, Decimal(1))

    @property
    def unit_dimension(self) -> str | None:
        return _UNIT_DIMENSIONS.get(self.unit)

    @property
    def value_semantics(self) -> str:
        before = normalize(self.before)
        if re.search(r"(?:突破|超过|超出|高于|大于|至少|不低于|逾)$", before):
            return "lower_bound"
        if re.search(r"(?:低于|小于|至多|不高于|不超过)$", before):
            return "upper_bound"
        if re.search(r"(?:约|大约|近|约为|约达)$", before):
            return "approximate"
        return "exact"

    def prompt_dict(self) -> dict:
        return {
            "page": self.page,
            "text": self.line[:180],
            "target_context": (
                f"{self.before} [[TARGET:{self.raw}{self.unit}]] {self.after}"
            )[:180],
            "raw_value": self.raw,
            "unit": self.unit or None,
            "value_semantics": self.value_semantics,
            "before": self.before,
            "after": self.after,
        }


@dataclass(frozen=True)
class NumericCandidate:
    id: str
    left: NumericMention
    right: NumericMention
    matched_on: str

    def prompt_dict(self) -> dict:
        return {
            "id": self.id,
            "matched_on": self.matched_on,
            "left": self.left.prompt_dict(),
            "right": self.right.prompt_dict(),
        }


def _clause_before(line: str, start: int) -> str:
    parts = _CLAUSE_BREAK.split(line[:start])
    return (parts[-1] if parts else line[:start])[-_CONTEXT_WINDOW:].strip()


def _clause_after(line: str, end: int) -> str:
    parts = _CLAUSE_BREAK.split(line[end:])
    return (parts[0] if parts else line[end:])[:_CONTEXT_WINDOW].strip()


def _non_metric_role(line: str, match: re.Match) -> str | None:
    """Settle syntax whose number role is deterministic before asking a model."""
    prefix = line[:match.start()]
    suffix = line[match.end():]
    if _ORDINAL_PREFIX.search(prefix):
        return "ordinal"
    if re.search(r"第\s*$", prefix) and re.match(
            r"\s*[章节篇部分讲课步项题名位次]", suffix):
        return "ordinal"
    if _PAGE_PREFIX.search(prefix):
        return "page"
    if re.search(r"第\s*$", prefix) and re.match(r"\s*页", suffix):
        return "page"
    # P03–04: the second number has no P immediately before it, but the same
    # compact range still makes its role unambiguous.
    compact = re.sub(r"\s+", "", line)
    if re.search(r"(?:P|PAGE)\d{1,3}[-–—~至到]\d{1,3}", compact,
                 re.IGNORECASE):
        return "page"
    if re.fullmatch(r"\d{1,3}[/／]\d{1,3}", compact):
        return "page"
    stripped = line.strip()
    if re.fullmatch(r"0?\d{1,3}", stripped):
        return "ordinal"
    if re.match(r"\s*[、.．)]", suffix) and not prefix.strip():
        return "ordinal"
    return None


def _mention_keys(mention: NumericMention) -> list[str]:
    """Candidate keys, deliberately bidirectional.

    They only generate pairs; equality of a key is never itself a verdict.
    """
    keys = []
    before = normalize(mention.before)
    after = normalize(mention.after)
    if (len(before) >= 2 and _HAS_WORD.search(before)
            and before not in _GENERIC_NUMERIC_LABELS):
        keys.append(f"before:{before}")
    if (len(after) >= 2 and _HAS_WORD.search(after)
            and after not in _GENERIC_NUMERIC_LABELS):
        keys.append(f"after:{after}")
    return keys


def _claims_can_coexist(left: NumericMention, right: NumericMention) -> bool:
    """Whether comparison operators make two different numbers compatible."""
    lv, rv = left.canonical_value, right.canonical_value
    if left.value_semantics == "lower_bound" and rv > lv:
        return True
    if right.value_semantics == "lower_bound" and lv > rv:
        return True
    if left.value_semantics == "upper_bound" and rv < lv:
        return True
    if right.value_semantics == "upper_bound" and lv < rv:
        return True
    if "approximate" in {left.value_semantics, right.value_semantics}:
        baseline = max(abs(lv), abs(rv), Decimal(1))
        if abs(lv - rv) / baseline <= Decimal("0.05"):
            return True
    return False


def _extract_numeric_mentions(
        pages: list[PageText], furniture: set[str]) -> list[NumericMention]:
    mentions: list[NumericMention] = []
    for page in pages:
        for line in page.lines:
            if normalize(line) in furniture:
                continue
            for match in _NUMBER.finditer(line):
                if _non_metric_role(line, match):
                    continue
                unit = match.group("unit") or ""
                raw = match.group("value").replace(",", "")
                try:
                    value = Decimal(raw)
                except InvalidOperation:
                    continue
                mentions.append(NumericMention(
                    id=f"m{len(mentions) + 1}",
                    page=page.page,
                    line=line,
                    raw=raw,
                    unit=unit,
                    value=value,
                    before=_clause_before(line, match.start()),
                    after=_clause_after(line, match.end()),
                ))
    return mentions


def _pair_is_non_conflicting(left: NumericMention, right: NumericMention) -> bool:
    if left.page == right.page:
        return True
    if (left.unit_dimension and right.unit_dimension
            and left.unit_dimension != right.unit_dimension):
        return True
    # Unit scaling and textual precision are deterministic; a model is
    # only needed to decide whether the two mentions denote one fact.
    if left.canonical_value == right.canonical_value:
        return True
    return _claims_can_coexist(left, right)


def _numeric_candidate_pairs(
        pages: list[PageText], furniture: set[str]) -> list[NumericCandidate]:
    mentions = _extract_numeric_mentions(pages, furniture)
    by_key: dict[str, list[NumericMention]] = {}
    for mention in mentions:
        for key in _mention_keys(mention):
            by_key.setdefault(key, []).append(mention)

    pairs: dict[tuple[str, str], tuple[NumericMention, NumericMention, str]] = {}
    for key, group in by_key.items():
        for left, right in combinations(group, 2):
            if _pair_is_non_conflicting(left, right):
                continue
            pair_key = tuple(sorted((left.id, right.id)))
            existing = pairs.get(pair_key)
            if existing is None or key.startswith("before:"):
                pairs[pair_key] = (left, right, key)

    ordered = sorted(
        pairs.values(),
        key=lambda item: (
            0 if item[2].startswith("before:") else 1,
            item[0].page, item[1].page, item[0].id, item[1].id,
        ),
    )[:MAX_NUMERIC_CANDIDATES]
    return [
        NumericCandidate(f"c{i}", left, right, matched_on=key)
        for i, (left, right, key) in enumerate(ordered, 1)
    ]


NUMERIC_SYSTEM = (
    "你是数值事实的语义裁决器。程序已经提取了两页上的数字候选；"
    "你只判断它们是否描述同一实体、同一指标、同一时间和同一统计口径。"
    "不要做算术，程序会负责单位换算和数值比较。"
)

NUMERIC_USER_TEMPLATE = """候选对：
{candidates}

逐对判断。严格遵守：
- 每侧只判断 target_context 中 [[TARGET:...]] 标出的数字；同一行的其他数字不是候选值。
- CHAPTER/PART/章节编号、页码、题号、日期、年份、证券代码、版本号不是指标值。
- 目标值与实际值、不同年份、不同地区、不同业务、不同对象、累计值与单期值不可比。
- 同义表达可以是同一指标，但必须能从两条原文确认实体、时间与口径一致。
- 宁可判为不可比，也不要猜测缺失上下文。

每个候选都返回一项；role 只能是 metric、ordinal、page、date、identifier、other。
只有两边 role 都是 metric，且 same_metric、same_scope、comparable 都为 true，
confidence 才允许 high。

只输出 JSON：
{{"decisions":[
  {{"id":"c1","left_role":"metric","right_role":"metric",
    "same_metric":true,"same_scope":true,"comparable":true,
    "metric":"规范化指标名","scope":"实体/时间/范围/口径",
    "confidence":"high","reason":"一句话依据"}}
]}}"""


def _is_confirmed_numeric_decision(item: dict) -> bool:
    roles_ok = (
        str(item.get("left_role") or "").lower() == "metric"
        and str(item.get("right_role") or "").lower() == "metric"
    )
    flags_ok = (
        item.get("same_metric") is True
        and item.get("same_scope") is True
        and item.get("comparable") is True
    )
    return roles_ok and flags_ok and str(item.get("confidence") or "").lower() == "high"


def _accepted_numeric_decisions(
        decisions: object, by_id: dict[str, NumericCandidate],
) -> list[tuple[NumericCandidate, str, str]]:
    accepted: list[tuple[NumericCandidate, str, str]] = []
    for item in decisions or []:
        if not isinstance(item, dict):
            continue
        candidate = by_id.get(str(item.get("id") or ""))
        if candidate is None or not _is_confirmed_numeric_decision(item):
            continue
        metric = str(item.get("metric") or "").strip() or "同一指标"
        scope = str(item.get("scope") or "").strip()
        accepted.append((candidate, metric, scope))
    return accepted


def _build_numeric_findings(
        accepted: list[tuple[NumericCandidate, str, str]]) -> list[Finding]:
    groups: dict[tuple[str, str], list[NumericCandidate]] = {}
    labels: dict[tuple[str, str], tuple[str, str]] = {}
    for candidate, metric, scope in accepted:
        key = (normalize(metric), normalize(scope))
        groups.setdefault(key, []).append(candidate)
        labels[key] = (metric, scope)

    findings: list[Finding] = []
    for key, group in groups.items():
        metric, scope = labels[key]
        mentions: dict[str, NumericMention] = {}
        for candidate in group:
            mentions[candidate.left.id] = candidate.left
            mentions[candidate.right.id] = candidate.right
        ordered = sorted(mentions.values(), key=lambda m: (m.page, m.id))
        pages = sorted({mention.page for mention in ordered})
        if len(pages) < 2:
            continue
        values = "、".join(
            f"第 {mention.page} 页 {mention.raw}{mention.unit}"
            for mention in ordered[:4])
        detail = f"「{metric}」在同一口径下写成不同数值：{values}"
        if scope:
            detail += f"（{scope}）"
        findings.append(Finding(
            "cross_numeric_conflict", CROSS, pages, detail,
            detector=HYBRID,
            evidence=[
                {"page": mention.page, "text": mention.line,
                 "value": mention.raw, "unit": mention.unit}
                for mention in ordered[:4]
            ],
        ))
    return findings


def _run_numeric_model(
        candidates: list[NumericCandidate], provider: Provider,
        result: CoherenceResult) -> list[Finding]:
    if not candidates:
        result.numeric_review_status = "not_needed"
        return []
    result.numeric_candidates = len(candidates)
    request = Request(
        system=NUMERIC_SYSTEM,
        user=NUMERIC_USER_TEMPLATE.format(
            candidates=json.dumps(
                [c.prompt_dict() for c in candidates], ensure_ascii=False)),
        max_tokens=4000,
        tags={"layer": "l2e", "stage": "numeric_adjudication",
              "prompt_version": NUMERIC_PROMPT_VERSION,
              "candidates": len(candidates)},
    )
    data = extract_json(provider.complete(request))
    if not isinstance(data, dict):
        raise ValueError("数值候选裁决未返回可解析的 JSON")

    by_id = {candidate.id: candidate for candidate in candidates}
    accepted = _accepted_numeric_decisions(data.get("decisions"), by_id)
    findings = _build_numeric_findings(accepted)
    result.numeric_review_status = "complete"
    return findings


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #

SYSTEM = (
    "你是演示文稿的内容编辑。只读文字，不看版式。判断这份 PPT 的文字组织是否自洽："
    "每一页内部有没有自相矛盾，页与页之间有没有互斥的说法或错乱的逻辑顺序。"
    "你只报**文字本身**的问题，不评价设计、配色、字号，也不评价内容好不好。"
)

USER_TEMPLATE = """PPT 文字提纲（共 {pages} 页，页码为真实页码）：
<<<OUTLINE
{outline}
OUTLINE>>>

先给每一页判一个角色，再报问题。

角色六选一：cover（封面）、agenda（目录/议程）、section（章节过渡页）、
content（内容页）、data（以数据图表为主的页）、closing（收束页）。

问题四类，只报你能在提纲里指出原文的：
- intra_contradiction：同一页内部两句话不能同时成立（数字打架、结论与前提相反、
  同一对象两种说法）。注意：并列的不同对象不是矛盾，措辞不同但意思一致不是矛盾。
- cross_claim_conflict：两页对同一件事给出互斥的说法。
- cross_logic_anomaly：页序违背内容自身的语义逻辑（例如结论出现在它依据的分析
  之前、承前启后的指代找不到前文）。
- cross_repetition：一页的主要内容在另一页被整段复述，且不是有意的回顾或小结。

不要报：标题与正文的正常概括关系、同一术语的重复出现、页眉页脚、「下一页将介绍」
这类过渡语。不要判断目录/议程与正文的页码、归属或顺序；这部分由程序另行核验。
宁可少报。

**只输出你确认成立的问题。** detail 写「冲突是什么」，不要写推导过程：如果你分析之后
认为这里其实不构成问题（时间对得上、属于不同阶段、只是措辞不同），就直接不要输出这
一条，而不是输出一条然后在 detail 里说明它不是问题。

每条给出 slides（涉及的真实页码数组）、detail（一句话说明冲突本身）、evidence。
evidence 必须是带真实页码的原文对象，跨页问题至少给两个不同页面的证据；不要把目录页
里的多条目录项冒充成对应正文页证据。text 必须逐字来自所标页面，最多两条。

每条 finding 的 evidence 必须直接展示 detail 所说的冲突双方，保留构成冲突的字段
与必要上下文。例如冲突是同一文献的卷号、页码不一致，必须引用两页的文献信息，
不能引用性能数据。slides 必须与这两条证据的页码一致，detail 中用于说明冲突的
页码也必须一致，不要把不同候选问题的描述、页码和证据混在同一条 finding 中。
输出前检查：仅看 evidence，是否能理解 detail 描述的冲突；不能则重新选择证据。

只输出 JSON，不要任何其他文字：
{{"pages": [{{"page": 1, "role": "cover"}}],
  "findings": [{{"code": "intra_contradiction", "slides": [3],
                "detail": "……",
                "evidence": [{{"page":3,"text":"页面原文"}}]}}]}}"""

#:
_SELF_NEGATED = re.compile(
    r"并非矛盾|不构成矛盾|不算矛盾|没有矛盾|不矛盾|"
    r"并不冲突|不构成冲突|没有冲突|不冲突|不互斥|"
    r"时间相符|完全相符|前后一致|逻辑一致|并无不一致|"
    r"not\s+a\s+(?:real\s+)?(?:contradiction|conflict)|no\s+(?:actual\s+)?conflict")

MODEL_CODES = {"intra_contradiction", "cross_claim_conflict",
               "cross_logic_anomaly", "cross_repetition"}


def _outline(pages: list[PageText]) -> tuple[str, bool]:
    lines = []
    for page in pages:
        body = re.sub(r"\s+", " ", page.body)
        lines.append(f"[第 {page.page} 页] {body}"[:500])
    out = "\n".join(lines)
    if len(out) <= MAX_OUTLINE_CHARS:
        return out, True
    budget = max(0, MAX_OUTLINE_CHARS - (len(lines) - 1))
    per_line, remainder = divmod(budget, len(lines))
    compacted = [line[:per_line + (1 if i < remainder else 0)]
                 for i, line in enumerate(lines)]
    return "\n".join(compacted), False


def _request_coherence_json(
        pages: list[PageText], outline: str, provider: Provider) -> dict:
    request = Request(
        system=SYSTEM,
        user=USER_TEMPLATE.format(pages=len(pages), outline=outline),
        max_tokens=MODEL_MAX_TOKENS,
        tags={"layer": "l2e", "prompt_version": PROMPT_VERSION,
              "pages": len(pages)},
    )
    data = extract_json(provider.complete(request))
    if not isinstance(data, dict):
        retry = Request(
            system=request.system,
            user=request.user + "\n\n上一次输出不是有效 JSON，请只输出 JSON 对象。",
            max_tokens=request.max_tokens,
            tags={**request.tags, "retry": 1})
        data = extract_json(provider.complete(retry))
    if not isinstance(data, dict):
        raise ValueError("模型未返回可解析的 JSON")
    return data


def _parse_model_roles(
        raw_pages: object, valid_pages: set[int]) -> dict[int, str]:
    roles: dict[int, str] = {}
    for item in raw_pages or []:
        if not isinstance(item, dict):
            continue
        try:
            page = int(item.get("page"))
        except (TypeError, ValueError):
            continue
        role = str(item.get("role") or "").strip().lower()
        if page in valid_pages and role in ROLES:
            roles[page] = role
    return roles


def _extract_finding_evidence(
        raw_evidence: object, slides: list[int],
        page_by_number: dict[int, PageText],
) -> tuple[list[dict], set[int]]:
    evidence: list[dict] = []
    evidence_pages: set[int] = set()
    for raw in raw_evidence or []:
        if not isinstance(raw, dict):
            continue
        try:
            evidence_page = int(raw.get("page"))
        except (TypeError, ValueError):
            continue
        text = str(raw.get("text") or "").strip()
        page_text = page_by_number.get(evidence_page)
        needle = normalize(text.replace("...", "").replace("…", ""))
        haystack = normalize(page_text.body) if page_text else ""
        if (evidence_page not in slides or len(needle) < 4
                or needle not in haystack):
            continue
        evidence.append({"page": evidence_page, "text": text[:160]})
        evidence_pages.add(evidence_page)
    return evidence, evidence_pages


def _parse_model_finding(
        item: object, valid_pages: set[int],
        page_by_number: dict[int, PageText],
        agenda_pages: set[int], result: CoherenceResult,
) -> Finding | None:
    if not isinstance(item, dict):
        return None
    code = str(item.get("code") or "").strip()
    if code not in MODEL_CODES:
        return None
    slides = [int(s) for s in (item.get("slides") or [])
              if str(s).strip().lstrip("-").isdigit()
              and int(s) in valid_pages]
    if not slides:
        return None
    scope = INTRA if code.startswith("intra_") else CROSS
    if scope == CROSS and len(slides) < 2:
        return None
    detail = str(item.get("detail") or "")[:300]
    if (code == "cross_logic_anomaly"
            and (_MODEL_TOC_CLAIM.search(detail)
                 or agenda_pages.intersection(slides))):
        result.errors.append(
            f"模型报了目录/议程异常（第 {sorted(set(slides))} 页），"
            "该问题已交由确定性目录核验，模型结论已丢弃")
        return None
    if _SELF_NEGATED.search(detail):
        result.errors.append(
            f"模型报了 {code}（第 {sorted(set(slides))} 页）但在说明里自述不成立，已丢弃")
        return None
    evidence, evidence_pages = _extract_finding_evidence(
        item.get("evidence"), slides, page_by_number)
    if scope == CROSS and len(evidence_pages) < 2:
        result.errors.append(
            f"模型报了 {code}（第 {sorted(set(slides))} 页）但没有两个页面的"
            "可复核原文证据，已丢弃")
        return None
    return Finding(code, scope, sorted(set(slides)), detail,
                   detector=MODEL, evidence=evidence)


def _run_model(pages: list[PageText], provider: Provider,
               result: CoherenceResult) -> tuple[dict[int, str], list[Finding]]:
    outline, complete = _outline(pages)
    if not complete:
        result.errors.append(
            f"文字提纲超过 {MAX_OUTLINE_CHARS} 字，已按页均摊压缩；"
            "长页的尾部内容未进入语义判断")
    data = _request_coherence_json(pages, outline, provider)
    valid_pages = {p.page for p in pages}
    page_by_number = {p.page: p for p in pages}
    agenda_pages = {
        page.page for index, page in enumerate(pages)
        if infer_role(page, index, len(pages)) == AGENDA
    }
    roles = _parse_model_roles(data.get("pages"), valid_pages)
    findings: list[Finding] = []
    for item in data.get("findings") or []:
        finding = _parse_model_finding(
            item, valid_pages, page_by_number, agenda_pages, result)
        if finding is not None:
            findings.append(finding)
    return roles, findings


def _dedupe(findings: list[Finding]) -> list[Finding]:
    out: list[Finding] = []
    for finding in findings:
        clash = next(
            (f for f in out
             if f.code == finding.code and set(f.slides) & set(finding.slides)),
            None)
        if clash is None:
            out.append(finding)
        elif clash.detector == MODEL and finding.detector == RULE:
            out[out.index(clash)] = finding
    return out


# --------------------------------------------------------------------------- #

def run_l2e(state: dict, provider: Provider, *,
            load_bands: dict[str, tuple[int, int, int]] | None = None,
            use_model: bool = True) -> CoherenceResult:
    """Run rules before model review and retain rule findings as rules_only if the model fails."""
    result = CoherenceResult(model=getattr(provider, "model", None))
    pages = page_texts(state)
    result.slide_count = len(pages)
    if not pages:
        result.available = True
        result.measurement_status = "complete"
        return result

    bands = {**LOAD_BANDS, **(load_bands or {})}
    rule_roles = {p.page: infer_role(p, i, len(pages))
                  for i, p in enumerate(pages)}
    result.roles = dict(rule_roles)
    result.role_source = {page: RULE for page in rule_roles}

    model_findings: list[Finding] = []
    numeric_findings: list[Finding] = []
    if not use_model:
        result.rules_only = True
        result.errors.append("语义判断未运行：本次配置为不调模型")
    else:
        try:
            model_roles, model_findings = _run_model(pages, provider, result)
            for page, role in model_roles.items():
                result.roles[page] = role
                result.role_source[page] = MODEL
        except ProviderUnavailable as exc:
            result.rules_only = True
            result.numeric_review_status = "unavailable"
            result.errors.append(f"语义判断未运行：{exc}")
        except _RECOVERABLE_ERRORS as exc:
            result.rules_only = True
            result.numeric_review_status = "failed"
            result.errors.append(
                f"语义判断失败: {type(exc).__name__}: {str(exc)[:160]}")
        else:
            try:
                candidates = _numeric_candidate_pairs(
                    pages, running_furniture(pages))
                numeric_findings = _run_numeric_model(
                    candidates, provider, result)
            except _RECOVERABLE_ERRORS as exc:
                result.numeric_review_status = "failed"
                result.errors.append(
                    "数值候选裁决失败: "
                    f"{type(exc).__name__}: {str(exc)[:160]}")

    furniture = running_furniture(pages)
    result.furniture = sorted(furniture)[:20]

    load_findings, load = _load_findings(pages, result.roles, bands, furniture)
    result.load = load

    findings = (load_findings
                + _intra_repetition(pages, furniture)
                + _section_order(pages, result.roles)
                + _agenda_order(pages, result.roles)
                + numeric_findings
                + _cross_repetition(pages, furniture)
                + model_findings)
    result.findings = _dedupe(findings)

    result.available = True
    result.measurement_status = "complete"
    return result
