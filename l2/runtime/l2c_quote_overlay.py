"""RC1 L2c quote-recovery overlay."""

import re
import unicodedata
from functools import wraps

VERSION = 'rc1-l2c-ordered-native-fragments-1'
QUOTED = re.compile(r'“([^”\n]+)”|「([^」\n]+)」|"([^"\n]+)"')
SEPARATOR = re.compile(r'[|｜]|…+|⋯+|\.{3,}')
NUMBER = re.compile(r'(?:[<>≤≥+−-]\s*)?\d+(?:[.,]\d+)*(?:\s*[%‰])?')


def literal(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).casefold()


def numbers(text):
    return [literal(value) for value in NUMBER.findall(unicodedata.normalize('NFKC', text))]


def source_span(fragment, block):
    if literal(fragment) == literal(block):
        return block.strip()
    # Do not anchor a partial fragment inside a larger word or number.
    pattern = r'\s*'.join(map(re.escape, literal(fragment)))
    match = re.search(r'(?<![A-Za-z0-9])' + pattern + r'(?![A-Za-z0-9])', block, re.I)
    return match.group() if match else None


def exact_fragments(quote, blocks):
    """Split an existing quote across successive native blocks on one page."""
    key = literal(quote)
    if not key or any(key in literal(block) for block in blocks):
        return []
    words = SEPARATOR.sub(' ', quote).split()
    keys = [literal(word) for word in words]
    start, fragments = 0, []
    for block in blocks:
        native = literal(block)
        prefix, end, span = '', start, None
        for i in range(start, len(keys)):
            prefix += keys[i]
            if prefix not in native:
                break
            # Short fragments and pure numbers must match a complete block.
            if prefix == native or (len(prefix) >= 4 and not NUMBER.fullmatch(prefix)):
                candidate = source_span(' '.join(words[start:i + 1]), block)
                if candidate:
                    end, span = i + 1, candidate
        if span is not None:
            fragments.append(span)
            start = end
        if start == len(words):
            break
    if (len(fragments) < 2 or start != len(words)
            or numbers(SEPARATOR.sub(' ', quote)) != numbers(' '.join(fragments))):
        return []
    return fragments


def native_pages(deck_path):
    from pptx import Presentation

    def blocks(shapes):
        for shape in shapes:
            if hasattr(shape, 'shapes'):
                yield from blocks(shape.shapes)
            if shape.has_text_frame:
                yield shape.text
            if shape.has_table:
                for row in shape.table.rows:
                    yield from (cell.text for cell in row.cells)

    return {i: tuple(blocks(slide.shapes))
            for i, slide in enumerate(Presentation(deck_path).slides, 1)}


def recover(evidence, cited_pages, pages):
    repairs = []
    for match in QUOTED.finditer(evidence.partition('（缺口：')[0]):
        quote = next(value for value in match.groups() if value is not None)
        candidates = [p for p in sorted(set(cited_pages)) if p in pages]
        if any(literal(quote) in literal(block) for p in candidates for block in pages[p]):
            continue
        matches = [(p, exact_fragments(quote, pages[p])) for p in candidates]
        matches = [(p, parts) for p, parts in matches if parts]
        if len(matches) == 1:
            page, fragments = matches[0]
            repair = {'page': page, 'original_quote': quote, 'fragments': fragments}
            if repair not in repairs:
                repairs.append(repair)
    return repairs


def wrap_host_l2(frozen_entry):
    @wraps(frozen_entry)
    def run(session, state, request, space, original=None):
        result = frozen_entry(session, state, request, space, original)
        if result is None:
            return result
        targets = [r for r in result.instructions.requirements if r.verified_by == 'model'
                   and r.slides and QUOTED.search(r.evidence)]
        if targets:
            pages = native_pages(request.deck_path)
            for target in targets:
                repairs = recover(target.evidence, target.slides, pages)
                if repairs:
                    target.measurement = {**target.measurement,
                        'ordered_quote_fragments': {'version': VERSION, 'repairs': repairs}}
        return result

    return run
