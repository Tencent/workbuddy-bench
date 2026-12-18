"""Headless LibreOffice PDF renderer with measured PDF line boxes.

Frames use authored geometry; text lines come exclusively from the exported PDF.
Ambiguous and rotated text stays unmeasured. Exact native-table cell lines
are retained separately for local occlusion; they do not measure whole rows.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import unicodedata
import zipfile


def binary():
    return (os.environ.get('PPT_EVAL_LIBREOFFICE') or shutil.which('libreoffice')
            or shutil.which('soffice') or shutil.which('/Applications/LibreOffice.app/Contents/MacOS/soffice'))


def identity():
    exe = binary()
    if not exe:
        return 'libreoffice-unavailable'
    version = subprocess.run([exe, '--version'], capture_output=True, text=True, timeout=15).stdout.strip()
    fonts = subprocess.run(['fc-list', ':', 'family', 'style', 'file'], capture_output=True,
                           text=True, timeout=15).stdout if shutil.which('fc-list') else ''
    from .font_check import manifest_digest
    payload = (
        Path(__file__).read_bytes()
        + Path(__file__).with_name('font_check.py').read_bytes()
        + version.encode()
        + '\n'.join(sorted(fonts.splitlines())).encode()
        + manifest_digest().encode()
    )
    digest = hashlib.sha256(payload).hexdigest()
    return 'libreoffice-pdf-'+digest[:16]


def normalized(text):
    # Preserve authored punctuation and literal bullet glyphs. Stripping each
    # PDF fragment destroys line-end hyphens and internal paragraph bullets.
    return ''.join(unicodedata.normalize('NFKC', text).split()).casefold()


#: Unicode super/subscript code points. LibreOffice draws them from a fallback
#: font as a separate span laid over the line, so the line's own span lacks

_SCRIPT_CHARS = set('¹²³')|{chr(c) for c in range(0x2070, 0x20A0)}


def _without_scripts(text):
    return normalized(''.join(ch for ch in text if ch not in _SCRIPT_CHARS))


def _text_matches(line_text, shape_text):
    text = normalized(line_text)
    if text in normalized(shape_text):
        return True
    return (any(ch in _SCRIPT_CHARS for ch in shape_text)
            and _without_scripts(line_text) in _without_scripts(shape_text))


def _horizontal_spans(page):
    spans = []
    for block in page.get_text('rawdict')['blocks']:
        for line in block.get('lines', []):
            if tuple(line.get('dir', (1, 0))) != (1, 0):
                continue
            for span in line.get('spans', []):
                if any(c['c'].strip() for c in span.get('chars', [])):
                    spans.append(span)
    return spans


def _span_split_cuts(spans, index, span):
    chars = span['chars']
    cuts = {0, len(chars)}
    for other_index, other in enumerate(spans):
        if other_index == index or abs(other['origin'][1] - span['origin'][1]) > 2:
            continue
        for glyph in other['chars']:
            if not glyph['c'].strip():
                continue
            gx = glyph['origin'][0]
            if not chars[0]['origin'][0] < gx < chars[-1]['origin'][0]:
                continue
            for j in range(1, len(chars)):
                if chars[j - 1]['bbox'][2] < gx < chars[j]['origin'][0]:
                    cuts.add(j)
    return sorted(cuts)


def pdf_fragments(page):
    """Keep glyph positions, including fallback symbols inserted inside spans.

    PDF spans are font runs, not necessarily consecutive pieces of a sentence.
    Split a run only where a different run inserts a glyph into a physical gap;
    attribution can then match each contiguous piece without dropping symbols.
    """
    spans = _horizontal_spans(page)
    result = []
    for index, span in enumerate(spans):
        chars = span['chars']
        cuts = _span_split_cuts(spans, index, span)
        for start, end in zip(cuts, cuts[1:]):
            part = chars[start:end]
            text = ''.join(c['c'] for c in part)
            if not text.strip():
                continue
            result.append({
                'text': text,
                'bbox': _union_boxes([c['bbox'] for c in part]),
                'baseline': span['origin'][1],
                'font_size': span['size'],
                'font': span['font'],
                'color': span.get('color'),
                'chars': part,
            })
    return result


def _union_boxes(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _script_neighbour(script, body):
    """A smaller, shifted run immediately beside a body run, not a new line."""
    size = body['font_size']
    small = script['font_size']
    shift = abs(script['baseline']-body['baseline'])
    if not (small <= .8*size and .08*size < shift <= .45*size):
        return False
    a, b = script['bbox'], body['bbox']
    vertical = min(a[3], b[3])-max(a[1], b[1])
    gap = max(a[0]-b[2], b[0]-a[2])
    return vertical >= .3*min(a[3]-a[1], b[3]-b[1]) and -1 <= gap <= .5*size


def _glyph_pair_valid(a, b):
    if a['fragment'] == b['fragment']:
        return True
    advance = b['origin'][0] - a['origin'][0]
    gap = b['bbox'][0] - a['bbox'][2]
    if advance <= .1:
        return False
    if gap < -1:
        symbol = any(unicodedata.category(c).startswith('S') for c in a['c'] + b['c'])
        size = min(a['size'], b['size'])
        if not (symbol and a['font'] != b['font'] and gap >= -.35 * size and advance >= .5 * size):
            return False
    return True


def _join_glyph_row(row):
    """Read by glyph origin, allowing only bounded fallback-symbol bearings.

    Bounds from unrelated text runs overlapping by more than 1pt remain
    ambiguous. A different-font symbol can have an oversized font box even
    when its origin and the following glyph are well separated. Full authored
    text equality is still required by the caller.
    """
    glyphs = []
    for index, frag in enumerate(row):
        sort_x = float('-inf')
        for char in frag['chars']:
            # Ligature expansions can share an origin or move backwards by
            # rounding fractions. Preserve the PDF's order within each run.
            sort_x = max(sort_x, char['origin'][0])
            glyphs.append(dict(char, fragment=index, font=frag['font'],
                               size=frag['font_size'], sort_x=sort_x))
    glyphs.sort(key=lambda c: c['sort_x'])
    visible = [g for g in glyphs if g['c'].strip()]
    if not all(_glyph_pair_valid(a, b) for a, b in zip(visible, visible[1:])):
        return None
    result = []
    for glyph in glyphs:
        if result and glyph['bbox'][0] - result[-1]['bbox'][2] <= max(4., 1.5 * glyph['size']):
            result[-1]['text'] += glyph['c']
            result[-1]['bbox'] = _union_boxes([result[-1]['bbox'], glyph['bbox']])
        else:
            result.append({'text': glyph['c'], 'bbox': list(glyph['bbox'])})
    return [line for line in result if line['text'].strip()]


def _group_baseline_rows(fragments):
    rows = []
    for frag in sorted(fragments, key=lambda f: (f['baseline'], f['bbox'][0])):
        matches = [
            row for row in rows
            if all(
                abs(frag['baseline'] - other['baseline'])
                <= max(.75, min(2., .2 * min(frag['font_size'], other['font_size'])))
                for other in row
            )
        ]
        if len(matches) > 1:
            return None
        if matches:
            matches[0].append(frag)
        else:
            rows.append([frag])
    return rows


def _attach_script_rows(rows):
    bodies = []
    for row in sorted(rows, key=lambda r: max(f['font_size'] for f in r), reverse=True):
        matches = [
            body for body in bodies
            if all(any(_script_neighbour(f, b) for b in body) for f in row)
        ]
        if len(matches) > 1:
            return None
        if matches:
            matches[0].extend(row)
        else:
            bodies.append(list(row))
    return sorted(bodies, key=lambda r: min(f['bbox'][1] for f in r))


def _append_row_fragments(row, result):
    if all(f.get('chars') for f in row):
        lines = _join_glyph_row(row)
        if lines is None:
            return False
        result.extend(lines)
        return True
    row.sort(key=lambda f: f['bbox'][0])
    for frag in row:
        if result and result[-1].get('_row') is row:
            last = result[-1]
            gap = frag['bbox'][0] - last['bbox'][2]
            # Significant overlap is ambiguous; large gaps remain separate line boxes.
            if gap < -1:
                return False
            if gap <= max(4., 1.5 * frag['font_size']):
                last['text'] += frag['text']
                a, b = last['bbox'], frag['bbox']
                last['bbox'] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                continue
        result.append({'text': frag['text'], 'bbox': list(frag['bbox']), '_row': row})
    return True


def ordered_lines(fragments):
    """Reassemble only inside an already attributed frame; reject ambiguous rows."""
    if not fragments or any('baseline' not in f for f in fragments):
        return fragments
    rows = _group_baseline_rows(fragments)
    if rows is None:
        return None
    # Attach each script row only to a unique body row. Baselines of ordinary
    # wrapped lines remain separate; no reading order is inferred from text.
    rows = _attach_script_rows(rows)
    if rows is None:
        return None
    result = []
    for row in rows:
        if not _append_row_fragments(row, result):
            return None
    return [{'text': f['text'], 'bbox': f['bbox']} for f in result]


def _rotated_group(shape, by_z):
    """Whether any enclosing group is rotated (its children's text is too)."""
    gid = shape.get('group_id')
    seen = set()
    while gid is not None and gid not in seen:
        seen.add(gid)
        try:
            group = by_z.get(int(str(gid)[1:]))
        except ValueError:
            return True
        if group is None:
            return True
        if abs(float(group.get('rotation') or 0)) > .001:
            return True
        gid = group.get('group_id')
    return False


def _trace_wrapped_cell_chain(lines, texts, exact, start_idx, cell):
    chain = [start_idx]
    prefix = texts[start_idx]
    while prefix != cell:
        a, b, c, d = lines[chain[-1]]['bbox']
        next_lines = []
        for j in range(chain[-1] + 1, len(lines)):
            e, f, g, _ = lines[j]['bbox']
            if f - d > .6 * (d - b):
                break
            aligned = min(abs(a - e), abs(c - g), abs((a + c - e - g) / 2)) <= 3
            if (j not in exact and f >= d - 1 and texts[j]
                    and aligned and cell.startswith(prefix + texts[j])):
                next_lines.append(j)
        if len(next_lines) != 1:
            break
        chain.append(next_lines[0])
        prefix += texts[chain[-1]]
    return tuple(chain) if prefix == cell else None


def _collect_wrapped_chains(lines, texts, cells, exact):
    wrapped = set()
    for i in range(len(lines)):
        if i in exact or not texts[i]:
            continue
        for cell in cells:
            if cell == texts[i] or not cell.startswith(texts[i]):
                continue
            chain = _trace_wrapped_cell_chain(lines, texts, exact, i, cell)
            if chain is not None:
                wrapped.add(chain)
    return wrapped


def _accept_table_chains(lines, exact, wrapped, bottom):
    accepted = set(exact)
    extent = max((lines[i]['bbox'][3] for i in exact), default=bottom)
    for chain in sorted(wrapped):
        _, top, _, end = lines[chain[0]]['bbox']
        disjoint = not any(
            set(chain).intersection(other) for other in wrapped if other != chain
        )
        if top <= extent + end - top and disjoint:
            accepted.update(chain)
            extent = max(extent, lines[chain[-1]]['bbox'][3])
    return [lines[i] for i in sorted(accepted)]


def _table_cell_lines(table, unmatched):
    """Attribute literal cells and adjacent lines that reconstruct a wrapped cell."""
    x, y, w, h = (v * 72 for v in table['bbox'])
    bottom = y + h
    lines = sorted(
        (
            line for line in unmatched
            if line['bbox'][0] >= x - 1.5
            and line['bbox'][2] <= x + w + 1.5
            and line['bbox'][1] >= y - 1.5
            and line['bbox'][3] <= bottom + max(36, h / 2)
        ),
        key=lambda line: line['bbox'][1],
    )
    texts = [normalized(line['text']) for line in lines]
    cells = {
        normalized(cell.get('text') or '')
        for row in (table.get('table') or {}).get('cells') or []
        for cell in row
    }
    exact = {
        i for i, line in enumerate(lines)
        if texts[i] in cells and line['bbox'][3] <= bottom + 36
    }
    wrapped = _collect_wrapped_chains(lines, texts, cells, exact)
    return _accept_table_chains(lines, exact, wrapped, bottom)


def _slide_text_candidates(slide):
    diagnostics = []
    candidates = []
    by_z = {
        shape.get('z'): shape
        for shape in slide.get('shapes', [])
        if shape.get('type') == 'group'
    }
    for shape in slide.get('shapes', []):
        text = shape.get('text', '')
        bbox = shape.get('bbox')
        if not text or not bbox:
            continue
        # Group children are measured like any frame once the group transform
        # is honoured; only rotation (own or inherited) defeats line matching.
        rotated = abs(float(shape.get('rotation') or 0)) > .001 or _rotated_group(shape, by_z)
        if rotated or shape.get('is_table'):
            diagnostics.append({'shape': shape.get('id'), 'reason': 'unsupported_rotated_or_table'})
            continue
        candidates.append(shape)
    return candidates, diagnostics


def _assign_initial_pdf_lines(candidates, pdf_lines, diagnostics):
    assigned = {i: [] for i in range(len(candidates))}
    unmatched = []
    for line in pdf_lines:
        text = normalized(line['text'])
        x0, y0, x1, y1 = line['bbox']
        if not text:
            continue
        matches = []
        for i, shape in enumerate(candidates):
            if not _text_matches(line['text'], shape['text']):
                continue
            x, y, w, h = [v * 72 for v in shape['bbox']]
            overlap = max(0, min(x + w, x1) - max(x, x0)) * max(0, min(y + h, y1) - max(y, y0))
            area = max((x1 - x0) * (y1 - y0), 1)
            if overlap / area < .5:
                continue
            distance = abs(x0 - x) + abs(y0 - y)
            matches.append((overlap / area, -distance, i))
        matches.sort(reverse=True)
        if not matches:
            unmatched.append(line)
            continue
        ambiguous = (
            len(matches) > 1
            and abs(matches[0][0] - matches[1][0]) < .01
            and abs(matches[0][1] - matches[1][1]) < 2
        )
        if ambiguous:
            diagnostics.append({'reason': 'pdf_line_ambiguous', 'text': line['text'][:80]})
            continue
        assigned[matches[0][2]].append(line)
    return assigned, unmatched


def _continuation_matches_shape(line, shape, assigned_lines, tail):
    previous = ordered_lines(assigned_lines)
    if not previous:
        return False
    prefix = ''.join(normalized(item['text']) for item in previous)
    full = normalized(shape['text'])
    if not full.startswith(prefix + normalized(line['text'])):
        return False
    a, b, c, d = line['bbox']
    x, _y, w, _h = [value * 72 for value in shape['bbox']]
    last = previous[-1]['bbox']
    line_height = max(d - b, last[3] - last[1], 1.)
    # A continuation can also be the rest of the row just recovered:
    # an overflowing line is split into pieces wherever a colliding
    # second line runs through the subtitle as "cost pr|essur|e, ...").
    same_row = False
    if tail is not None:
        t = tail['bbox']
        same_row = (
            abs(b - t[1]) <= 1
            and abs(d - t[3]) <= 1
            and -1 <= a - t[2] <= max(4., 1.5 * line.get('font_size', 0.))
        )
    if not same_row and (b < last[1] + 1 or b - last[3] > 1.5 * line_height):
        return False
    if not same_row and max(0, min(x + w, c) - max(x, a)) / max(c - a, 1.) < .8:
        return False
    return True


def _recover_overflow_continuations(candidates, assigned, unmatched, diagnostics):
    recovered = {}
    for line in sorted(unmatched, key=lambda item: (item['bbox'][1], item['bbox'][0])):
        matches = [
            i for i, shape in enumerate(candidates)
            if _continuation_matches_shape(line, shape, assigned[i], recovered.get(i))
        ]
        if len(matches) == 1:
            recovered[matches[0]] = line
            assigned[matches[0]].append(line)
            diagnostics.append({
                'shape': candidates[matches[0]].get('id'),
                'reason': 'pdf_overflow_continuation_recovered',
                'text': line['text'][:80],
            })
        else:
            diagnostics.append({
                'reason': 'pdf_line_ambiguous' if matches else 'pdf_line_unmatched',
                'text': line['text'][:80],
            })


def _build_candidate_frame(shape, assigned_lines, dpi, diagnostics):
    lines = ordered_lines(assigned_lines)
    if lines is None:
        diagnostics.append({'shape': shape.get('id'), 'reason': 'ambiguous_pdf_row_unmeasured'})
        return None
    if not lines:
        diagnostics.append({'shape': shape.get('id'), 'reason': 'no_pdf_text_attributed'})
        return None
    if ''.join(normalized(line['text']) for line in lines) != normalized(shape['text']):
        diagnostics.append({
            'shape': shape.get('id'),
            'reason': 'partial_pdf_text_unmeasured',
            'attributed_text': ''.join(line['text'] for line in lines),
        })
        return None
    x, y, w, h = shape['bbox']
    scale = dpi / 72
    frame_lines = [
        {
            'text': line['text'],
            'bbox': [
                (line['bbox'][0] - x * 72) * scale,
                (line['bbox'][1] - y * 72) * scale,
                (line['bbox'][2] - line['bbox'][0]) * scale,
                (line['bbox'][3] - line['bbox'][1]) * scale,
            ],
        }
        for line in lines
    ]
    return {
        'name': shape.get('name'),
        'native_text': shape['text'],
        'origin': [x * dpi, y * dpi],
        'size': [w * dpi, h * dpi],
        'lines': frame_lines,
    }


def _append_table_cell_frames(slide, assigned, unmatched, dpi, frames):
    used = {id(line) for lines in assigned.values() for line in lines}
    tables = [
        shape for shape in slide.get('shapes', [])
        if shape.get('type') == 'table'
        and not shape.get('group_id')
        and abs(float(shape.get('rotation') or 0)) <= .001
    ]
    unused = [line for line in unmatched if id(line) not in used]
    ownership = {}
    for table in tables:
        for line in _table_cell_lines(table, unused):
            ownership.setdefault(id(line), []).append(table)
    scale = dpi / 72
    for line in unused:
        owners = ownership.get(id(line), [])
        if len(owners) != 1:
            continue
        a, b, c, d = line['bbox']
        frames.append({
            'table_cell_only': True,
            'table_shape_id': owners[0]['id'],
            'origin': [a * scale, b * scale],
            'size': [(c - a) * scale, (d - b) * scale],
            'lines': [{
                'text': line['text'],
                'bbox': [0, 0, (c - a) * scale, (d - b) * scale],
                'color': line.get('color'),
            }],
        })


def layout_for_slide(slide, pdf_lines, dpi):
    frames = []
    candidates, diagnostics = _slide_text_candidates(slide)
    assigned, unmatched = _assign_initial_pdf_lines(candidates, pdf_lines, diagnostics)
    # An overflowing suffix can leave its authored frame entirely. Recover it
    # only as a unique, geometrically continuous continuation of anchored text.
    # Never relax the initial geometry match or guess between duplicate texts.
    _recover_overflow_continuations(candidates, assigned, unmatched, diagnostics)
    for i, shape in enumerate(candidates):
        frame = _build_candidate_frame(shape, assigned[i], dpi, diagnostics)
        if frame is not None:
            frames.append(frame)
    # Keep only literal, uniquely positioned table-cell lines that were not
    # claimed by ordinary text frames (including overflow continuations).
    _append_table_cell_frames(slide, assigned, unmatched, dpi, frames)
    return frames, diagnostics


def _cached_render_info(manifest, out, key, reuse):
    if not (reuse and manifest.exists()):
        return None
    cached = json.loads(manifest.read_text())
    info = cached['info']
    pngs_exist = all(Path(p['png']).is_file() for p in info['pages'])
    if cached.get('key') == key and (out / 'layout.json').exists() and pngs_exist:
        return dict(info, reused=True)
    return None


def render_deck(pptx_path, out_dir, dpi=144, timeout=300, expected_pages=None, reuse=True):
    from ..render import RenderUnavailable
    from ..state import extract_state
    import fitz
    src = Path(pptx_path).resolve()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    exe = binary()
    if not exe:
        raise RenderUnavailable('LibreOffice is not installed')
    with zipfile.ZipFile(src) as z:
        if any(n.lower().endswith('vbaproject.bin') for n in z.namelist()):
            raise RenderUnavailable('Macro-bearing input rejected')
    key = {'sha256': hashlib.sha256(src.read_bytes()).hexdigest(), 'engine': identity(), 'dpi': dpi}
    manifest = out/'libreoffice_manifest.json'
    cached_info = _cached_render_info(manifest, out, key, reuse)
    if cached_info is not None:
        return cached_info
    state = extract_state(str(src))
    profile = out/'profile'
    profile.mkdir(exist_ok=True)
    from .font_check import configure_profile
    configure_profile(profile)
    args = [exe, '-env:UserInstallation='+profile.as_uri(), '--headless', '--nologo', '--nodefault', '--nolockcheck',
          '--convert-to', 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}',
          '--outdir', str(out), str(src)]
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise RenderUnavailable(f'LibreOffice timed out after {timeout}s')
    (out/'conversion.log').write_text(stdout+'\n'+stderr)
    pdf = out/(src.stem+'.pdf')
    if proc.returncode or not pdf.exists() or not pdf.read_bytes().startswith(b'%PDF-'):
        raise RenderUnavailable('LibreOffice PDF conversion failed: '+stderr[-500:])
    from .font_check import audit
    font_audit = audit(src, pdf)
    (out/'font-audit.json').write_text(json.dumps(font_audit, ensure_ascii=False, indent=2))
    pages = []
    layout_pages = []
    diagnostics = []
    with fitz.open(pdf) as doc:
        if expected_pages is not None and len(doc) != expected_pages:
            raise RenderUnavailable('PDF page count differs from PPTX')
        for i, page in enumerate(doc):
            png = out/f'slide_{i:03d}.png'
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            pix.save(png)
            pages.append({'index': i, 'png': str(png), 'px': [pix.width, pix.height]})
            lines = pdf_fragments(page)
            frames, issues = layout_for_slide(state['slides'][i], lines, dpi)
            layout_pages.append({'index': i, 'frames': frames, 'diagnostics': issues})
            diagnostics.extend(dict(page=i, **item) for item in issues)
    layout = {'version': 'libreoffice-pdf-lines-6', 'px_per_inch': dpi, 'pages': layout_pages,
            'slide_size_in': state['deck'].get('slide_size_in'), 'diagnostics': diagnostics}
    (out/'layout.json').write_text(json.dumps(layout, ensure_ascii=True, indent=2))
    version = subprocess.run([exe, '--version'], capture_output=True, text=True, timeout=15).stdout.strip()
    info = {'engine': key['engine'], 'engine_version': version, 'engine_path': exe, 'dpi': dpi, 'pages': pages,
          'layout': str(out/'layout.json'), 'pdf': str(pdf), 'reused': False, 'resource_errors': [],
          'layout_measurement': 'PDF text lines matched to authored frames; ambiguous/unmatched lines omitted',
          'unsupported': ['table-cell frames', 'group child frames', 'rotated text'],
          'diagnostics': diagnostics, 'font_resolution': font_audit['status'],
          'font_audit': font_audit}
    manifest.write_text(json.dumps({'key': key, 'info': info}, ensure_ascii=True, indent=2))
    return info
