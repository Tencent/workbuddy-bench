"""Loading source material for L2.

Two things come out of a source bundle and they are used differently:

`text`   free prose, fed to L2a-1's set-membership test and to L2b's entailment
`tables` structured grids, kept as grids because L2a-2 has to compare a chart
         series to a column *in order*, which is impossible once a spreadsheet
         has been flattened into a bag of numbers

Formats absent from the environment degrade with a named reason rather than
silently contributing nothing: a source file that failed to load looks exactly
like a source file with no numbers in it, and those two must never be confused.
"""

from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field

from .numbers import KIND_PLAIN, KIND_RATIO, SCALES

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".text"}
CSV_SUFFIXES = {".csv", ".tsv"}
XLSX_SUFFIXES = {".xlsx", ".xlsm"}
JSON_SUFFIXES = {".json", ".jsonl"}
PDF_SUFFIXES = {".pdf"}
DOCX_SUFFIXES = {".docx"}
SOURCE_PREVIEW_CHARS = 800


# Reading the header is the principled way to close that gap; the scale bridge in
# `numbers.match_reason` is only the fallback for headers that say nothing.
_HEADER_UNIT_RE = re.compile(r"[（(\[【]\s*([^)）\]】]{1,16})\s*[)）\]】]\s*$")
_SCALE_IN_UNIT = re.compile("|".join(sorted((re.escape(s) for s in SCALES),
                                           key=len, reverse=True)))


def column_unit(header: str | None) -> tuple[float, str]:
    """(scale, kind) implied by a column header. (1.0, plain) when it says nothing."""
    if not header:
        return 1.0, KIND_PLAIN
    text = str(header).strip()
    inner = _HEADER_UNIT_RE.search(text)
    # Units appear parenthesised far more often than not; accepting a bare
    unit = inner.group(1).strip() if inner else ""
    if not unit:
        return 1.0, KIND_PLAIN
    if unit in ("%", "％") or "百分比" in unit or unit.lower() in ("pct", "percent"):
        return 1.0, KIND_RATIO
    m = _SCALE_IN_UNIT.search(unit)
    if m:
        return SCALES[m.group(0)], KIND_PLAIN
    return 1.0, KIND_PLAIN


@dataclass
class Table:
    """A grid from a spreadsheet or CSV.

    `name` is addressable from task config as "file.xlsx!Sheet1", which is the
    only locator L2a-2 asks the checklist author to write.
    """
    name: str
    header: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    origin: str = ""

    def unit_of(self, index: int) -> tuple[float, str]:
        return column_unit(self.header[index] if index < len(self.header) else None)

    def column(self, index: int) -> list:
        return [r[index] if index < len(r) else None for r in self.rows]

    def canonical_column(self, index: int) -> list:
        """Cells with the header's unit applied, so they compare against slide
        text directly. Non-numeric cells pass through untouched."""
        scale, kind = self.unit_of(index)
        if scale == 1.0 and kind == KIND_PLAIN:
            return self.column(index)
        factor = scale / (100.0 if kind == KIND_RATIO else 1.0)
        return [c * factor if isinstance(c, (int, float))
                and not isinstance(c, bool) else c
                for c in self.column(index)]

    def column_by_name(self, label: str) -> list | None:
        for i, h in enumerate(self.header):
            if str(h).strip() == str(label).strip():
                return self.column(i)
        return None

    def to_text(self) -> str:
        """Flattened form, so table numbers also satisfy the L2a-1 set test."""
        lines = ["\t".join(str(h) for h in self.header)] if self.header else []
        lines += ["\t".join("" if c is None else str(c) for c in r) for r in self.rows]
        return "\n".join(lines)


@dataclass
class SourceBundle:
    """Loaded source material.

    `prose` and `tables` are kept apart, and `text` is the concatenation. The
    split matters for derivation: two numbers in the same paragraph may
    plausibly be added or divided, whereas a margin percentage and a revenue
    figure from different columns have no meaningful quotient. Deriving across
    everything manufactures candidates that accidentally match wrong numbers on
    the slides, which reads as a clean deck.
    """
    prose: str = ""
    tables: list[Table] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Everything as flat text: what L2b entails against, and the fallback
        candidate pool for numbers whose column context is unknown."""
        parts = [self.prose] + [f"\n[{t.name}]\n{t.to_text()}\n" for t in self.tables]
        return "".join(parts)

    @property
    def available(self) -> bool:
        return bool(self.prose.strip() or self.tables)

    def table(self, ref: str) -> Table | None:
        """Resolve "q3.xlsx!Sheet1", "Sheet1" or a bare filename."""
        ref = ref.strip()
        for t in self.tables:
            if t.name == ref:
                return t
        for t in self.tables:
            if t.name.endswith("!" + ref) or t.name.split("!")[0] == ref:
                return t
        return None

    def to_dict(self) -> dict:
        text = self.text.strip()
        preview = text[:SOURCE_PREVIEW_CHARS]
        return {
            "files": self.files,
            "tables": [{"name": t.name, "header": t.header, "rows": len(t.rows)}
                       for t in self.tables],
            "text_chars": len(self.text),
            "prompt_preview": {
                "text": preview,
                "shown_chars": len(preview),
                "total_chars": len(text),
                "truncated": len(text) > len(preview),
            } if preview else None,
            "errors": self.errors,
        }


def _load_csv(path: str, bundle: SourceBundle) -> None:
    delim = "\t" if path.lower().endswith(".tsv") else ","
    base = os.path.basename(path)
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.reader(fh, delimiter=delim) if any(c.strip() for c in r)]
    if not rows:
        return
    header, body = rows[0], rows[1:]
    bundle.tables.append(Table(name=f"{base}!{base}", header=header,
                               rows=[_coerce_row(r) for r in body], origin=path))


def _coerce_row(row: list) -> list:
    """Numeric-looking cells become floats so L2a-2 compares numbers, not strings."""
    out = []
    for cell in row:
        if isinstance(cell, (int, float)) or cell is None:
            out.append(cell)
            continue
        s = str(cell).strip().replace(",", "")
        try:
            out.append(float(s) if s and s.lower() not in ("nan", "-", "n/a") else cell)
        except ValueError:
            out.append(cell)
    return out


def _load_xlsx(path: str, bundle: SourceBundle) -> None:
    try:
        from openpyxl import load_workbook
    except ImportError:
        bundle.errors.append({"file": path, "error": "openpyxl_missing",
                              "detail": "xlsx 源材料未加载；pip install openpyxl"})
        return
    base = os.path.basename(path)
    # data_only: we want the computed values, not "=SUM(B2:B7)". A workbook saved
    # by a tool that never evaluated its formulas yields None here, which is
    # reported below rather than read as zero.
    wb = load_workbook(path, data_only=True, read_only=True)
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        rows = [r for r in rows if any(c is not None and str(c).strip() for c in r)]
        if not rows:
            continue
        header = ["" if c is None else str(c) for c in rows[0]]
        body = [_coerce_row(r) for r in rows[1:]]
        if body and all(all(c is None for c in r) for r in body):
            bundle.errors.append({"file": path, "sheet": ws.title,
                                  "error": "formula_values_absent",
                                  "detail": "工作表只有公式、无缓存值，数值无法参与比对"})
        bundle.tables.append(Table(name=f"{base}!{ws.title}", header=header,
                                   rows=body, origin=path))
    wb.close()


def _load_json(path: str, bundle: SourceBundle) -> None:
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    # Dumping the JSON back as text is enough for the set-membership test; every
    # number in it becomes a candidate regardless of nesting.
    bundle.prose += f"\n[{os.path.basename(path)}]\n{raw}\n"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return
    # A list of flat records is a table in all but name, and L2a-2 can use it.
    if isinstance(data, list) and data and all(isinstance(d, dict) for d in data):
        header = list(data[0].keys())
        base = os.path.basename(path)
        bundle.tables.append(Table(
            name=f"{base}!{base}", header=header,
            rows=[_coerce_row([d.get(k) for k in header]) for d in data],
            origin=path))


def _load_pdf(path: str, bundle: SourceBundle) -> None:
    """Text layer of a PDF. Attaching a report or an article as reference
    material is the ordinary case, and until now every one of them was rejected
    as a binary file - which reads identically to "no source material given",
    silently switching L2a and L2b off for the whole run.

    A scanned PDF has no text layer and no amount of parsing will produce one;
    that is reported as its own condition rather than as an empty document,
    because "we could not read this" and "this said nothing" must not read
    alike.
    """
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf  # older wheels
        except ImportError:
            bundle.errors.append({"file": path, "error": "pymupdf_missing",
                                  "detail": "PDF 源材料未加载；pip install pymupdf"})
            return
    base = os.path.basename(path)
    with pymupdf.open(path) as doc:
        pages = [page.get_text("text") for page in doc]
    text = "\n".join(pages).strip()
    if not text:
        bundle.errors.append({
            "file": path, "error": "pdf_no_text_layer",
            "detail": f"{len(pages)} 页 PDF 无文字层（可能是扫描件），"
                      f"内容无法参与 L2 比对"})
        return
    bundle.prose += f"\n[{base}]\n{text}\n"


def _load_docx(path: str, bundle: SourceBundle) -> None:
    """Paragraph and table text from a .docx, read straight from the OOXML.

    python-docx is not a dependency and does not need to be: the document part
    is one XML entry in the zip, and L2 only wants its text.
    """
    import zipfile
    from xml.etree import ElementTree

    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as zf:
        try:
            xml = zf.read("word/document.xml")
        except KeyError:
            bundle.errors.append({"file": path, "error": "docx_no_document_part",
                                  "detail": "缺少 word/document.xml，不是有效的 docx"})
            return
    root = ElementTree.fromstring(xml)
    paragraphs = []
    for para in root.iter(f"{ns}p"):
        run = "".join(node.text or "" for node in para.iter(f"{ns}t"))
        if run.strip():
            paragraphs.append(run)
    if not paragraphs:
        bundle.errors.append({"file": path, "error": "docx_empty",
                              "detail": "文档没有可读文字"})
        return
    bundle.prose += f"\n[{os.path.basename(path)}]\n" + "\n".join(paragraphs) + "\n"


def load_sources(paths: list[str] | str | None) -> SourceBundle:
    """Load files and/or directories. Unknown suffixes are read as text if they
    decode, and reported if they do not."""
    bundle = SourceBundle()
    if not paths:
        return bundle
    if isinstance(paths, str):
        paths = [paths]

    expanded: list[str] = []
    for p in paths:
        if os.path.isdir(p):
            for root, _dirs, names in os.walk(p):
                expanded += [os.path.join(root, n) for n in sorted(names)
                             if not n.startswith(".")]
        else:
            expanded.append(p)

    for path in expanded:
        if not os.path.isfile(path):
            bundle.errors.append({"file": path, "error": "not_found"})
            continue
        suffix = os.path.splitext(path)[1].lower()
        try:
            if suffix in CSV_SUFFIXES:
                _load_csv(path, bundle)
            elif suffix in XLSX_SUFFIXES:
                _load_xlsx(path, bundle)
            elif suffix in JSON_SUFFIXES:
                _load_json(path, bundle)
            elif suffix in PDF_SUFFIXES:
                _load_pdf(path, bundle)
            elif suffix in DOCX_SUFFIXES:
                _load_docx(path, bundle)
            else:
                with open(path, encoding="utf-8") as fh:
                    bundle.prose += f"\n[{os.path.basename(path)}]\n{fh.read()}\n"
                if suffix not in TEXT_SUFFIXES:
                    bundle.errors.append({"file": path, "error": "read_as_text",
                                          "detail": f"未知扩展名 {suffix}，按纯文本读取"})
        except UnicodeDecodeError:
            bundle.errors.append({"file": path, "error": "not_text",
                                  "detail": "二进制文件，无法作为源材料读取"})
            continue
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError,
                RuntimeError, LookupError, ArithmeticError) as exc:
            # one bad file must not kill the run
            bundle.errors.append({"file": path, "error": type(exc).__name__,
                                  "detail": str(exc)[:200]})
            continue
        bundle.files.append({"path": path, "suffix": suffix,
                             "size": os.path.getsize(path)})
    return bundle
