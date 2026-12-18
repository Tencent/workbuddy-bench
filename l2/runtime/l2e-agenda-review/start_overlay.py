"""RC1 L2e agenda detection overlay.

Scoring, page roles, L2b and model routing remain owned by the supplied module.
"""
from __future__ import annotations

from types import FunctionType
import re

VERSION = "rc1-l2e-topic-anchored-start-1"


def _rc1_header_ordinal(header: list[str],
                        entry_by_number: dict[int, AgendaEntry],
                        headings: dict[int, str]) -> int | None:
    for line in header:
        if _PAGE_NUMBER_LINE.fullmatch(line):
            continue
        explicit = next((match for pattern in _ORDINALS[:2]
                         if (match := pattern.match(line.strip()))), None)
        if explicit:
            raw = explicit.group(1)
            ordinal = int(raw) if raw.isdigit() else _cn_number(raw)
            return ordinal if ordinal in entry_by_number else None
        numbered = re.match(r"^\s*(\d{1,2})(?:\s+|[/／、.．]\s*|$)(.*)$", line)
        if not numbered:
            continue
        ordinal = int(numbered.group(1))
        heading = headings.get(ordinal)
        if heading and any(heading in normalize(value) for value in header):
            return ordinal
    return None


def _rc1_unique_topic_parts(entry_by_number: dict[int, AgendaEntry]) -> dict[int, set[str]]:
    topic_parts = {number: _agenda_topic_parts(entry)
                   for number, entry in entry_by_number.items()}
    counts: dict[str, int] = {}
    for parts in topic_parts.values():
        for part in parts:
            counts[part] = counts.get(part, 0) + 1
    return {
        number: parts for number, parts in topic_parts.items()
        if len(parts) >= 2 and all(counts[part] == 1 for part in parts)
    }


def _rc1_assign_topic_starts(pages: list[PageText], roles: dict[int, str],
                             agenda_pages: set[int],
                             entry_by_number: dict[int, AgendaEntry],
                             out: dict[int, list[PageText]]) -> None:
    unique_topics = _rc1_unique_topic_parts(entry_by_number)
    max_agenda_page = max(agenda_pages)
    for page in pages:
        if (page.page <= max_agenda_page
                or roles.get(page.page) in (COVER, CLOSING, "references")):
            continue
        norm_lines = [normalize(line) for line in page.lines]
        matches = [
            number for number, parts in unique_topics.items()
            if any(all(part in line for part in parts) for line in norm_lines)
        ]
        if len(matches) == 1 and matches[0] not in out:
            out[matches[0]] = [page]


def _chapter_start_candidates(pages: list[PageText], roles: dict[int, str],
                              agenda_pages: set[int],
                              entry_by_number: dict[int, AgendaEntry],
                              ) -> dict[int, list[PageText]]:
    out: dict[int, list[PageText]] = {}
    headings = {number: _agenda_heading(entry)
                for number, entry in entry_by_number.items()}
    for page in pages:
        if (page.page in agenda_pages
                or roles.get(page.page) in (COVER, CLOSING, "references")):
            continue
        header = list(dict.fromkeys([page.title, *page.lines[:3]]))
        ordinal = _rc1_header_ordinal(header, entry_by_number, headings)
        if ordinal is not None:
            out.setdefault(ordinal, []).append(page)

    _rc1_assign_topic_starts(pages, roles, agenda_pages, entry_by_number, out)
    return {number: sorted({page.page: page for page in values}.values(),
                           key=lambda page: page.page)
            for number, values in out.items()}


def _agenda_heading(entry: AgendaEntry) -> str:
    heading = _PAGE_RANGE.sub("", entry.lines[0])
    for pattern in _ORDINALS[:2]:
        heading = pattern.sub("", heading, count=1)
    return normalize(heading)


def _agenda_topic_parts(entry: AgendaEntry) -> set[str]:
    heading = _PAGE_RANGE.sub("", entry.lines[0])
    for pattern in _ORDINALS[:2]:
        heading = pattern.sub("", heading, count=1)
    return {normalize(part) for part in re.split(r"与|和|及|、|[&+]", heading)
            if len(normalize(part)) >= 2}


def _chapter_start_evidence(page: PageText, entry: AgendaEntry) -> str:
    parts = _agenda_topic_parts(entry)
    lines = [page.title, *(line for line in page.lines
                          if line != page.title
                          and any(part in normalize(line) for part in parts))]
    return " · ".join(lines[:4])


def _rc1_declared_page_findings(entries: list[AgendaEntry],
                                body_starts: dict[int, list[PageText]],
                                ) -> list[Finding]:
    findings: list[Finding] = []
    for entry in entries:
        candidates = body_starts.get(entry.number) or []
        if not candidates or not entry.declared_pages:
            continue
        if candidates[0].page in entry.declared_pages:
            continue
        start = candidates[0]
        span = (
            f"–{max(entry.declared_pages)}"
            if len(entry.declared_pages) > 1 else ""
        )
        findings.append(Finding(
            "cross_logic_anomaly", CROSS,
            sorted({entry.agenda_page, start.page}),
            f"目录第 {entry.number} 项标注在第 {min(entry.declared_pages)}{span} 页，"
            f"但正文章节从第 {start.page} 页开始",
            evidence=[
                {"page": entry.agenda_page, "text": entry.text},
                {"page": start.page,
                 "text": _chapter_start_evidence(start, entry)},
            ]))
    return findings


def _rc1_best_term_assignment(page: PageText, entries: list[AgendaEntry],
                              terms: dict[int, set[str]],
                              ) -> tuple[PageText, int, int] | None:
    title = normalize(page.title)
    scored = []
    for entry in entries:
        if entry.declared_pages:
            continue
        matched = [term for term in terms.get(entry.number, set()) if term in title]
        if matched:
            scored.append((max(map(len, matched)), len(matched), entry.number))
    scored.sort(reverse=True)
    if not scored or (len(scored) > 1 and scored[0][:2] == scored[1][:2]):
        return None
    length, count, number = scored[0]
    return (page, number, length if count == 1 else length + 2)


def _agenda_order(pages: list[PageText],
                  roles: dict[int, str]) -> list[Finding]:
    """Compare the agenda with the sequence of section starts."""
    entries = _agenda_entries(pages, roles)
    if not entries:
        return []
    agenda_pages = {entry.agenda_page for entry in entries}
    entry_by_number = {entry.number: entry for entry in entries}
    body_starts = _chapter_start_candidates(pages, roles, agenda_pages, entry_by_number)
    findings = _rc1_declared_page_findings(entries, body_starts)

    terms = _agenda_terms(entries)
    assignments = [
        assigned
        for page in pages
        if page.page not in agenda_pages and roles.get(page.page) not in (COVER, CLOSING)
        if (assigned := _rc1_best_term_assignment(page, entries, terms)) is not None
    ]
    findings.extend(_agenda_assignment_findings(assignments, entry_by_number))
    return findings


def install(coherence):
    # P04–P08 is a continuous interval, not two isolated page references.
    coherence._PAGE_RANGE = re.compile(
        r"(?:(?:p(?:age)?\s*|第\s*)(\d{1,3})|"
        r"(\d{1,3})(?=\s*(?:[-–—~至到]\s*\d{1,3})?\s*页))"
        r"\s*(?:[-–—~至到]\s*(?:p(?:age)?\s*)?(\d{1,3}))?\s*(?:页)?",
        re.IGNORECASE)

    names = (
        '_rc1_header_ordinal', '_rc1_unique_topic_parts', '_rc1_assign_topic_starts',
        '_rc1_declared_page_findings', '_rc1_best_term_assignment',
        '_chapter_start_candidates', '_agenda_heading',
        '_agenda_topic_parts', '_chapter_start_evidence', '_agenda_order',
    )
    for name in names:
        function = globals()[name]
        setattr(coherence, name, FunctionType(
            function.__code__, coherence.__dict__, name,
            function.__defaults__, function.__closure__))
    return coherence
