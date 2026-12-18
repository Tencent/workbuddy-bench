"""Record the activated font manifest and the fonts actually embedded in PDF.

This audit does not assert per-glyph equivalence to PowerPoint. It catches the
unintended CJK handwriting substitution seen on this macOS renderer.
"""
import collections
import hashlib
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile


def _profile_bytes():
    explicit = os.environ.get('PPT_EVAL_FONT_PROFILE')
    if explicit:
        return Path(explicit).read_bytes()
    for parent in Path(__file__).resolve().parents:
        candidate = parent / 'config/macos-libreoffice-fonts.json'
        if candidate.is_file():
            return candidate.read_bytes()
    return b''


def _font_aliases():
    data = _profile_bytes()
    if data:
        aliases = json.loads(data)['aliases']
        if not aliases or not all(isinstance(k, str) and isinstance(v, str) and k and v
                                  for k, v in aliases.items()):
            raise ValueError('Invalid font aliases in the evaluation profile')
        return aliases
    return {'Source Han Sans SC': '思源黑体', 'Source Han Serif SC': '思源宋体',
            'PingFang SC': '苹方-简', 'Songti SC': '宋体-简'}


FONT_ALIASES = _font_aliases()


def configure_profile(profile):
    """Pin equivalent localized family names in this job's profile only."""
    from xml.sax.saxutils import escape
    pairs = ''.join('<node oor:name="_' + str(i) + '" oor:op="replace">'
                    '<prop oor:name="ReplaceFont"><value>' + escape(source) + '</value></prop>'
                    '<prop oor:name="SubstituteFont"><value>' + escape(target) + '</value></prop>'
                    '<prop oor:name="Always"><value>true</value></prop>'
                    '<prop oor:name="OnScreenOnly"><value>false</value></prop></node>'
                    for i, (source, target) in enumerate(FONT_ALIASES.items()))
    dest = Path(profile) / 'user/registrymodifications.xcu'
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text('<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry">'
                    '<item oor:path="/org.openoffice.Office.Common/Font/Substitution">'
                    '<prop oor:name="Replacement" oor:op="fuse"><value>true</value></prop></item>'
                    '<item oor:path="/org.openoffice.Office.Common/Font/Substitution/FontPairs">'
                    + pairs + '</item></oor:items>')


def manifest_digest():
    path = os.environ.get('PPT_EVAL_FONT_MANIFEST')
    if not path:
        return 'unverified'
    data = Path(path).read_bytes()
    manifest = json.loads(data)
    for entry in manifest['files']:
        if hashlib.sha256(Path(entry['path']).read_bytes()).hexdigest() != entry['sha256']:
            raise ValueError('Activated font bytes changed: ' + Path(entry['path']).name)
    # Profile changes (including aliases) must never reuse a differently rendered cache.
    return hashlib.sha256(data + b'\0' + _profile_bytes()).hexdigest()


def _declared_slide_fonts(pptx):
    declared = set()
    with zipfile.ZipFile(pptx) as archive:
        for name in archive.namelist():
            if name.startswith('ppt/slides/slide') and name.endswith('.xml'):
                for node in ET.fromstring(archive.read(name)).iter():
                    family = node.get('typeface', '')
                    if family and not family.startswith('+'):
                        declared.add(family)
    return declared


def _actual_pdf_font_counts(pdf):
    import fitz
    counts = collections.Counter()
    with fitz.open(pdf) as doc:
        for page in doc:
            for block in page.get_text('dict', flags=0)['blocks']:
                for line in block.get('lines', []):
                    for span in line['spans']:
                        counts[span['font']] += len(span['text'])
    return counts


def _unexpected_cjk_fonts(counts, declared):
    unwanted = ('hannotate', 'hanzi', 'wawa', 'yuppy', 'weibei', 'baoli', 'stkaiti', 'dfwawa')
    declared_lower = [d.lower() for d in declared]
    unexpected = []
    for font_name in counts:
        low = font_name.lower()
        matched = [token for token in unwanted if token in low]
        if matched and not any(token in dec for dec in declared_lower for token in matched):
            unexpected.append(font_name)
    return unexpected


def _enforce_strict_font_audit(declared, counts, unexpected):
    if manifest_digest() == 'unverified' or unexpected:
        raise ValueError(
            'Unverified font environment or unexpected CJK font: ' + ', '.join(unexpected)
        )
    lower_counts = [f.lower() for f in counts]
    if 'Microsoft YaHei' in declared and not any('microsoftyahei' in f for f in lower_counts):
        raise ValueError('Microsoft YaHei was declared but is absent from PDF')
    required = [
        ('Source Han Sans SC', 'sourcehansanssc'),
        ('思源黑体', 'sourcehansanssc'),
        ('Source Han Serif SC', 'sourcehanserifsc'),
        ('思源宋体', 'sourcehanserifsc'),
    ]
    for source, actual in required:
        if source in declared and not any(actual in f for f in lower_counts):
            raise ValueError(source + ' was declared but is absent from PDF')


def audit(pptx, pdf):
    declared = _declared_slide_fonts(pptx)
    counts = _actual_pdf_font_counts(pdf)
    unexpected = _unexpected_cjk_fonts(counts, declared)
    if os.environ.get('PPT_EVAL_REQUIRE_FONT_AUDIT') == '1':
        _enforce_strict_font_audit(declared, counts, unexpected)
    return {
        'version': 'pdf-font-audit-1',
        'status': 'audited' if not unexpected else 'unexpected_substitution',
        'manifest_sha256': manifest_digest(),
        'declared_slide_fonts': sorted(declared),
        'actual_pdf_fonts': dict(counts),
        'unexpected_cjk_fonts': unexpected,
        'equivalent_family_aliases': FONT_ALIASES,
        'limitation': 'PDF inventory audit; no claim of per-glyph equivalence to native PowerPoint.',
    }
