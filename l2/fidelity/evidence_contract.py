"""Deterministic quote location; no fuzzy facts, number or unit substitution."""
import re


def locate_quote(quote, passages):
    if not isinstance(quote, str) or not quote.strip():
        return '', False
    for passage in passages:
        text = passage.text[:800]
        if quote in text:
            return quote, False
    # Collapse whitespace runs only, keeping offsets into the original text.
    target = re.sub(r'\s+', ' ', quote).strip()
    for passage in passages:
        text = passage.text[:800]
        chars, starts, ends = [], [], []
        for match in re.finditer(r'\s+|\S', text):
            chars.append(' ' if match.group().isspace() else match.group())
            starts.append(match.start())
            ends.append(match.end())
        pos = ''.join(chars).find(target)
        if pos >= 0:
            return text[starts[pos]:ends[pos + len(target) - 1]], True
    return '', False
