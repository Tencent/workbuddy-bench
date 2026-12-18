"""Validate embedded picture bytes without repairing the evaluated document.

Unknown formats and inaccessible files are diagnostics, never author penalties.
A usable alternative (e.g. a PNG fallback for an SVG) prevents a decode-failure
claim. Source validation also works when historical render logs are unavailable.
"""
from __future__ import annotations

import io
import posixpath
import zipfile
import xml.etree.ElementTree as ET

NS = {
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'svg': 'http://schemas.microsoft.com/office/drawing/2016/SVG/main',
}
VERSION = '1'


def _rels(archive, part):
    folder, name = posixpath.split(part)
    relpart = posixpath.join(folder, '_rels', name + '.rels')
    if relpart not in archive.namelist():
        return {}
    return {r.get('Id'): posixpath.normpath(posixpath.join(folder, r.get('Target', ''))).lstrip('/')
            for r in ET.fromstring(archive.read(relpart))
            if r.get('TargetMode') != 'External'}


def _validate(archive, part):
    if part not in archive.namelist():
        return 'unknown', 'embedded resource missing'
    data = archive.read(part)
    suffix = posixpath.splitext(part)[1].lower()
    if suffix == '.svg':
        try:
            root = ET.fromstring(data)
            if root.tag != '{http://www.w3.org/2000/svg}svg':
                return 'invalid', 'SVG root element or namespace is invalid'
        except ET.ParseError as exc:
            return 'invalid', str(exc)
        return 'valid', ''
    if suffix in {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp'}:
        try:
            from PIL import Image, UnidentifiedImageError
        except ImportError:
            return 'unknown', 'bitmap validator unavailable'
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.load()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            return 'invalid', str(exc)
        return 'valid', ''
    return 'unknown', 'format not validated'


def inspect_embedded_images(pptx_path):
    result = {'version': VERSION, 'status': 'complete', 'pictures': []}
    try:
        with zipfile.ZipFile(pptx_path) as archive:
            pres = 'ppt/presentation.xml'
            links = _rels(archive, pres)
            slide_ids = ET.fromstring(archive.read(pres)).findall('p:sldIdLst/p:sldId', NS)
            for index, slide_id in enumerate(slide_ids):
                part = links[slide_id.get('{%s}id' % NS['r'])]
                slide = ET.fromstring(archive.read(part))
                rels = _rels(archive, part)
                for picture_index, pic in enumerate(slide.findall('.//p:pic', NS)):
                    refs = []
                    for node in pic.findall('.//a:blip', NS) + pic.findall('.//svg:svgBlip', NS):
                        rid = node.get('{%s}embed' % NS['r'])
                        if rid and rid in rels and rels[rid] not in refs:
                            refs.append(rels[rid])
                    alternatives = []
                    for resource in refs:
                        status, error = _validate(archive, resource)
                        alternatives.append({'resource': resource, 'status': status, 'error': error})
                    statuses = [a['status'] for a in alternatives]
                    status = ('valid' if 'valid' in statuses else
                              'invalid' if statuses and all(s == 'invalid' for s in statuses)
                              else 'unknown')
                    result['pictures'].append({'slide': index, 'picture_index': picture_index,
                                               'status': status, 'alternatives': alternatives})
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        result['status'] = 'unavailable'
        result['error'] = str(exc)[:300]
    return result


def attach_image_diagnostics(state, pptx_path):
    report = inspect_embedded_images(pptx_path)
    pictures = {int(s.get('slide_index', 0)): [x for x in s.get('shapes', [])
                                             if x.get('type') == 'picture']
                for s in state.get('slides', [])}
    for item in report['pictures']:
        shapes = pictures.get(item['slide'], [])
        if item['picture_index'] < len(shapes):
            shape = shapes[item['picture_index']]
            item.update(shape_id=shape.get('id'), bbox=shape.get('bbox'))
    state['image_diagnostics'] = report
    return report
