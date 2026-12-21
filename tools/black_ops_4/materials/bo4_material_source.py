"""Bounded, read-only intake of captured BO4 material identities and bindings."""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import re
import struct
from pathlib import Path


MASK60 = (1 << 60) - 1
SEMANTICS = {
    'colorMap': 0xA0AB1041, 'decalMap': 0xD8BD9CD3, 'normalMap': 0x59D30D0F,
    'normalMapHi0': 0x1ACA7F0E, 'noiseMap': 0x73502222, 'glossMap': 0x6D0A6C98,
    'aoMap': 0x07176BF2, 'revealMap': 0x34D849D5, 'heightMap': 0xFBFD3A43,
    'detailMap': 0xEB529B4D, 'thermalHeatmap': 0x389DD40F,
    'emissiveMap': 0x34614347, 'emissiveMask': 0xC089ABAF,
    'specColorMap': 0xEC443804, 'tintMask': 0x199A03D3,
}


def semantic(value):
    return SEMANTICS[value] if value in SEMANTICS else int(str(value), 0)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def safe_file(root, relative):
    value = str(relative).replace('\\', '/')
    if not value or ':' in value or value.startswith('/'):
        raise ValueError('Captured dependency must be relative')
    path = (Path(root) / value).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError('Captured dependency escapes source root')
    return path


def read_json(path, maximum=64 * 1024 * 1024):
    path = Path(path)
    if path.stat().st_size > maximum:
        raise ValueError('JSON exceeds bounded intake size')
    return json.loads(path.read_text(encoding='utf-8-sig'))


def settings(path):
    """Use declared widths; the fourth CSV component can be padding, not alpha."""
    if path.stat().st_size > 1024 * 1024:
        raise ValueError('Material settings exceed bounded intake size')
    text = path.read_text(encoding='utf-8-sig')
    result, section = {}, False
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 2 and row[:2] == ['name', 'type']:
            section = True
            continue
        if not section or not row or not any(row):
            continue
        if len(row) < 2:
            section = False
            continue
        match = re.fullmatch(r'float([1-4])?', row[1])
        if not match:
            result[row[0]] = {'type': row[1], 'unparsed': row[2:]}
            continue
        width = int(match[1] or 1)
        values = [float(v) for v in row[2:2 + width]]
        if len(values) != width or not all(math.isfinite(v) for v in values):
            raise ValueError('Invalid named constant: ' + row[0])
        if row[0] in result:
            raise ValueError('Duplicate named constant: ' + row[0])
        result[row[0]] = {'type': row[1], 'values': values, 'raw_values': row[2:]}
    return result


def settings_provenance(path):
    """Retain the producer's encoding/confidence, without inventing missing data."""
    if path.stat().st_size > 1024 * 1024:
        raise ValueError('Material settings exceed bounded intake size')
    headers = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, separator, value = line.partition(':')
        if separator and key in ('ColorConstantsEncoding', 'SettingsConfidence', 'AnonymousShaderScales'):
            if key in headers:
                raise ValueError('Duplicate material provenance field: ' + key)
            headers[key] = value.strip()
    return {'constants_encoding': headers.get('ColorConstantsEncoding'),
            'settings_confidence': headers.get('SettingsConfidence'),
            'anonymous_shader_scales': headers.get('AnonymousShaderScales', 'not_recorded')}


def source_material(root, raw_root, record):
    row = copy.deepcopy(record)
    identity = int(row['hash'], 0)
    if identity != (identity & MASK60) or not row.get('identity_proven'):
        raise ValueError('Unproven source material identity')
    if row.get('source_name'):
        name_hash = 0xcbf29ce484222325
        for byte in row['source_name'].encode('utf-8'):
            name_hash = ((name_hash ^ byte) * 0x100000001b3) & 0xffffffffffffffff
        if name_hash & MASK60 != identity:
            raise ValueError('Resolved source name does not match its native hash')
    header_path = safe_file(raw_root, row['header_file'])
    header = header_path.read_bytes()
    if len(header) != 312 or struct.unpack_from('<Q', header)[0] & MASK60 != identity:
        raise ValueError('Raw material header identity differs')
    images = row['images']
    if not isinstance(images, list) or len(images) > 255 or header[0x130] != len(images):
        raise ValueError('Raw material image count differs')
    bindings_path = safe_file(raw_root, row['bindings_file'])
    bindings = bindings_path.read_bytes()
    if len(bindings) != 32 * len(images):
        raise ValueError('Raw material binding size differs')
    for index, image in enumerate(images):
        pointer, role = struct.unpack_from('<QI', bindings, index * 32)
        if pointer != int(image['pointer'], 0) or role != semantic(image['semantic']):
            raise ValueError('Raw image binding identity differs')
        image['semantic_value'] = role
        image['binding_uv_scale'] = list(struct.unpack_from('<2f', bindings, index * 32 + 12))
        image['binding_offset_u16_raw'] = list(struct.unpack_from('<3H', bindings, index * 32 + 22))
        if image.get('status') != 'exported' or not image.get('file'):
            raise ValueError('Image dependency was not captured')
        image['source_file'] = str(safe_file(root, image['file']))
    if row.get('dependencies_complete') is False or row.get('dependency_reason'):
        raise ValueError('Native capture reported incomplete dependencies')
    info_path = safe_file(root, row['metadata_file'])
    row['constants'] = settings(info_path)
    row.update(settings_provenance(info_path))
    row['source_identity'] = f'black_ops_4:material:{identity:x}'
    row['hash'] = f'0x{identity:X}'
    alias = row['material']
    if row.get('source_hash_alias') or re.fullmatch(r'(?:source_material|xmaterial)_[0-9a-fA-F]+', alias):
        alias = f'xmaterial_{identity:x}'
    if not re.fullmatch(r'[A-Za-z0-9_./$-]+', alias) or any(s in ('', '.', '..') for s in alias.split('/')):
        raise ValueError('Unsafe source material alias')
    row['target_name'] = alias
    row['source_files'] = [
        {'file': str(path), 'sha256': digest(path), 'bytes': path.stat().st_size}
        for path in (header_path, bindings_path, info_path)]
    row['dependency_validation'] = 'retained_header_bindings_and_files; live stability is producer evidence'
    return row


def load_source(export_root, selected=None):
    root = Path(export_root).resolve()
    candidates = [root / 'diagnostics/render/render_capture.json', root / 'render/render_capture.json',
                  root / 'render_capture.json']
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise FileNotFoundError('No retained render material capture under ' + str(root))
    doc = read_json(path)
    if doc.get('schema') != 'bo4-brush-render-capture-v1' or doc.get('status') != 'captured':
        raise ValueError('Render material source is incomplete or unsupported')
    rows = doc.get('materials', [])
    if not isinstance(rows, list) or len(rows) > 4096:
        raise ValueError('Material count exceeds bounded intake')
    wanted = {int(str(s), 16) for s in selected} if selected else None
    materials, failures, seen = [], [], set()
    for row in rows:
        identity = int(row['hash'], 0)
        if wanted is not None and identity not in wanted:
            continue
        if identity in seen:
            raise ValueError('Duplicate material source hash in capture')
        seen.add(identity)
        try:
            materials.append(source_material(root, path.parent, row))
        except (KeyError, ValueError, OSError) as error:
            failures.append({'hash': row.get('hash'), 'material': row.get('material'),
                             'status': 'invalid_source', 'reason': str(error)})
    if wanted is not None and seen != wanted:
        raise ValueError('Selected material hashes are absent from source capture')
    return {'source_root': str(root), 'capture_file': str(path), 'capture_sha256': digest(path),
            'map_hash': doc.get('map_hash'), 'materials': materials, 'failures': failures,
            'captured_materials': len(rows), 'selected_materials': len(seen)}
