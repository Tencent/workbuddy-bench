"""Normalize numeric expressions for comparison between claims and evidence."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    return _THOUSANDS.sub("", text)


_UNIT_SCALE = {
    "万亿": 1e12, "千亿": 1e11, "百亿": 1e10, "亿": 1e8, "千万": 1e7,
    "百万": 1e6, "万": 1e4, "千": 1e3,
    "trillion": 1e12, "tn": 1e12, "billion": 1e9, "bn": 1e9,
    "million": 1e6, "mn": 1e6, "thousand": 1e3,
}
_PERCENT = ("%", "个百分点")
_MULTIPLE = ("倍", "×", "x", "fold")
_COUNT_UNITS = "次|个|家|款|台|辆|人|项|篇|名|座|所"
_NUMBER = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*"
    r"(万亿|千亿|百亿|亿|千万|百万|万|千|trillion|billion|million|thousand"
    r"|tn|bn|mn)?\s*"
    r"(%|个百分点|percentage\s+points?|倍|×|x(?![A-Za-z0-9])|-?fold|"
    + _COUNT_UNITS + r")?",
    re.I)
_CN_MULTIPLE = re.compile(r"([两二三四五六七八九十])\s*倍")
_CN_SMALL = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9, "十": 10}
_SCIENTIFIC = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*[×xX*]\s*10\s*\^?\s*([−\-–]?\d+)")
_URL_NOISE = re.compile(
    r"https?://\S+|(?:%[0-9A-Fa-f]{2}){2,}%?|[?&][\w.\-]+=[^\s&]*")

STRONG_KINDS = ("amount", "scientific", "count")


@dataclass(frozen=True)
class Quantity:
    value: float
    kind: str
    raw: str

    @property
    def strong(self) -> bool:
        return self.kind.split(":")[0] in STRONG_KINDS


def _bare_number(number: str) -> bool:
    if "." in number:
        return True
    value = int(number)
    return len(number) >= 3 and not (1900 <= value <= 2100 and len(number) == 4)


def quantity_spans(text: str) -> list[tuple[tuple[int, int], Quantity]]:
    """Locate quantities and their offsets in text."""
    text = normalize_text(text)
    out: list[tuple[tuple[int, int], Quantity]] = []
    for match in _SCIENTIFIC.finditer(text):
        exponent = int(re.sub(r"[−–]", "-", match.group(2)))
        out.append((match.span(), Quantity(
            float(match.group(1)) * 10 ** exponent, "scientific",
            match.group(0).strip())))
    blank = lambda m: " " * len(m.group(0))  # noqa: E731
    masked = _URL_NOISE.sub(blank, _SCIENTIFIC.sub(blank, text))
    for match in _CN_MULTIPLE.finditer(masked):
        out.append((match.span(), Quantity(
            float(_CN_SMALL[match.group(1)]), "multiple", match.group(0))))
    for match in _NUMBER.finditer(masked):
        number, unit, suffix = match.group(1), match.group(2), match.group(3)
        scale = _UNIT_SCALE[unit.lower()] if unit else 1.0
        value = float(number) * scale
        raw = match.group(0).strip()
        low = (suffix or "").lower()
        if low.startswith(_PERCENT) or low.startswith("percentage"):
            quantity = Quantity(float(number), "percent", raw)
        elif low.lstrip("-").startswith(_MULTIPLE):
            quantity = Quantity(value, "multiple", raw)
        elif suffix:
            quantity = Quantity(value, f"count:{suffix}", raw)
        elif unit:
            quantity = Quantity(value, "amount", raw)
        elif _bare_number(number):
            quantity = Quantity(value, "bare", raw)
        else:
            continue
        out.append((match.span(), quantity))
    out.sort(key=lambda item: item[0])
    return out


def quantities(text: str) -> list[Quantity]:
    """Extract normalized quantities from text."""
    return [quantity for _, quantity in quantity_spans(text)]


def quantity_matches(a: Quantity, b: Quantity) -> bool:
    """Compare normalized numeric values."""
    if a.kind != b.kind:
        return False
    if a.kind == "percent":
        return abs(a.value - b.value) <= 0.5
    base = max(abs(a.value), abs(b.value))
    return base > 0 and abs(a.value - b.value) <= base * 0.005
