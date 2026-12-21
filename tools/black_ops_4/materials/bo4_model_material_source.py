"""Read-only, bounded intake of Greyhound BO4 model material TXT exports.

Only metadata bytes are hashed. Image paths are dependencies, never pixel or mesh
validation. Missing images do not invalidate constants. No UV/sampler information
is present in this format. Conflicting definitions are excluded from materials
and retained in failures with complete witnesses.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from pathlib import Path

MASK60 = (1 << 60) - 1
MAX_METADATA_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_MODELS = 16384
MAX_METADATA_FILES = 65536
MAX_DIRECTORY_ENTRIES = 65536
MAX_CONSTANTS = 1024
MAX_IMAGES = 255
IMAGE_EXTENSIONS = ('.png', '.dds', '.tga', '.tif', '.tiff', '.jpg', '.jpeg')
# Exact recorded binding names, not guesses derived from image filenames.
SEMANTICS = dict(zip(
    ('thermalHeatmap normalMap colorMap tintMask aoMap glossMap detailMap '
     'specColorMapThick alphaMaskMap mixMap detailMap1 detailMap2 detailMap3 '
     'colorMapDetail2 colorMapDetail3 normalMapHi0 noiseMap specColorMap '
     'specularMapDetail2 specularMapDetail3 glossMapDetail2 glossMapDetail3 '
     'emissiveMap flickerLookupMap revealMap thicknessMap tintMask1 flowMap '
     'rColorRamp decalMap breakUpMap BaseColorMap baseColor velveteenMask '
     'alphaMap emissiveMap1 emissiveMap2 emissiveMap3 colorMap00 foamBase '
     'detailNormal1 detailNormal2 detailNormal3 detailNormal4 detailNormalMask '
     'colorMap2 heightMap emissiveMask').split(),
    (0x389DD40F, 0x59D30D0F, 0xA0AB1041, 0x199A03D3, 0x7176BF2,
     0x6D0A6C98, 0xEB529B4D, 0xE86F76D9, 0x338272BC, 0x4429A80,
     0x55A604DC, 0x55A604DF, 0x55A604DE, 0x80951342, 0x80951343,
     0x1ACA7F0E, 0x73502222, 0xEC443804, 0x4ED66430, 0x4ED66431,
     0x56B697BB, 0x56B697BA, 0x34614347, 0x53A3FCE2, 0x34D849D5,
     0x2335512A, 0x4CDA7E02, 0x6592A6E, 0x4E82BD61, 0xD8BD9CD3,
     0x8875EE6, 0x2BE9AF4, 0x52BD8CA8, 0x6FB66F22, 0xA301628,
     0xC089AC16, 0xC089AC15, 0xC089AC14, 0x77B02241, 0xCCF4C850,
     0x95DF2A73, 0x95DF2A70, 0x95DF2A71, 0x95DF2A76, 0xD4A24996,
     0xB60D1853, 0xFBFD3A43, 0xC089ABAF)))


def _inside(root, path):
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError('Path escapes source root: ' + str(path))
    return resolved


def _component(value):
    if (not value or value in ('.', '..') or value.rstrip(' .') != value
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)):
        raise ValueError('Unsafe path component: ' + repr(value))
    if value.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL',
            *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        raise ValueError('Reserved path component: ' + value)
    return value


def _child(root, parent, name):
    """Join one component to a validated parent; resolve reparse targets only."""
    path = parent / name
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        return _inside(root, path)
    return path


def _entries(root, directory, info_cache=None):
    # Callers pass an already validated absolute directory. Windows scandir
    # caches attributes from FindFirstFile, avoiding ancestry resolution for
    # every ordinary child. Resolve all reparse points, including junctions.
    result = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if len(result) >= MAX_DIRECTORY_ENTRIES:
                raise ValueError('Directory entry count exceeds intake bound')
            info = entry.stat(follow_symlinks=False)
            path = Path(entry.path)
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                _inside(root, path)  # Keep the exported alias, validate its target.
                info = entry.stat(follow_symlinks=True)
            if info_cache is not None:
                info_cache[path] = info
            result.append(path)
    return sorted(result, key=lambda p: p.name)


def _identity(name):
    match = re.fullmatch(r'xmaterial_([0-9a-fA-F]{1,15})', name)
    if match:
        return int(match[1], 16)
    value = 0xCBF29CE484222325
    for byte in name.encode('utf-8'):
        value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return value & MASK60


def _semantic(name):
    if name in SEMANTICS:
        return f'0x{SEMANTICS[name]:x}'
    match = re.fullmatch(r'(?:unk_semantic_)?0x([0-9a-fA-F]{1,8})', name)
    return f'0x{int(match[1], 16):x}' if match else name


def _root_snapshot(paths):
    result = []
    for path in paths:
        info = path.lstat()
        result.append((str(path), info.st_dev, info.st_ino, info.st_mode,
                       getattr(info, 'st_file_attributes', 0) & 0x400))
    return result


def _parse(text):
    headers, constants, images, seen = {}, {}, [], set()
    section = None
    for line_number, row in enumerate(csv.reader(io.StringIO(text), strict=True), 1):
        if not row or not any(cell.strip() for cell in row):
            continue
        if row == ['semantic', 'image_name']:
            section = 'images'
            continue
        if row == ['name', 'type', 'x', 'y', 'z', 'w']:
            section = 'constants'
            continue
        if len(row) == 1 and ':' in row[0]:
            key, value = row[0].split(':', 1)
            if section is not None or key in headers or not value.strip():
                raise ValueError(f'Invalid or duplicate header at line {line_number}')
            # The writer inserts one delimiter space; native Name bytes after
            # that delimiter are identity evidence, including case/whitespace.
            headers[key] = (value[1:] if value.startswith(' ') else value) if key == 'Name' else value.strip()
            continue
        if section == 'images':
            if len(row) != 2 or not all(row):
                raise ValueError(f'Malformed image binding at line {line_number}')
            role = _semantic(row[0])
            if role in seen or len(images) >= MAX_IMAGES:
                raise ValueError('Duplicate semantic or image count exceeds bound: ' + row[0])
            seen.add(role)
            _component(row[1])
            images.append({'semantic': role, 'semantic_name': row[0],
                           'image_name': row[1], 'builtin': row[1].startswith('$')})
        elif section == 'constants':
            match = re.fullmatch(r'float([1-4])?', row[1]) if len(row) >= 2 else None
            if not match or not row[0] or len(row) > 6:
                raise ValueError(f'Malformed constant at line {line_number}')
            width = int(match[1] or 1)
            if len(row) < 2 + width:
                raise ValueError('Truncated constant: ' + row[0])
            values = [float(v) for v in row[2:]]
            if not all(math.isfinite(v) for v in values):
                raise ValueError('Nonfinite constant: ' + row[0])
            if row[0] in constants or len(constants) >= MAX_CONSTANTS:
                raise ValueError('Duplicate constant or count exceeds bound: ' + row[0])
            constants[row[0]] = {'type': row[1], 'values': values[:width],
                                 'raw_values': row[2:]}
        else:
            raise ValueError(f'Unexpected metadata row at line {line_number}')
    if not headers.get('Techset'):
        raise ValueError('Missing Techset header')
    return headers, constants, images


def _signature(row):
    # Dependencies vary between folders; padding and serialization order do not
    # change material meaning. Confidence and unknown headers remain significant.
    return json.dumps({'source_name': row['source_name'], 'techset': row['techset_name'],
        'metadata': row['metadata'],
        'constants': {k: {f: v[f] for f in ('type', 'values')}
                      for k, v in row['constants'].items()},
        'images': sorted((i['semantic'], i['image_name']) for i in row['images'])},
        sort_keys=True, separators=(',', ':'))


def load_model_source(root, selected=None, *, resolve_images=True):
    """Return canonical rows and failures without reading meshes/image payloads.

    selected is an iterable of native hashes (integers, hex strings), canonical
    source identities, exact source Names, or exact TXT target stems. None means
    all; an empty iterable selects none. Selection still inventories all TXT.
    resolve_images=False retains binding names/semantics without inspecting image
    paths at all. Default True resolves dependencies only for selected rows.
    source_files inventories metadata; inventory_digest covers relative paths,
    byte counts and metadata hashes only (and is portable between export roots).
    Global resource/path bounds raise ValueError; individual bad TXT files are
    failures. Conflicts are checked across the complete inventory before filtering.
    """
    requested_root = Path(os.path.abspath(root))
    root = requested_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Source root must be a directory')
    ancestors = sorted({requested_root, root, *requested_root.parents, *root.parents}, key=str)
    root_snapshot = _root_snapshot(ancestors)
    wanted = None if selected is None else set()
    if isinstance(selected, (str, bytes)):
        raise ValueError('selected must be an iterable of selectors, not a string')
    for item in selected if selected is not None else ():
        if isinstance(item, int):
            if not 0 <= item <= MASK60:
                raise ValueError('Selected hash is outside native 60-bit range')
            wanted.add(f'0x{item:x}')
        else:
            value = str(item)
            wanted.add(value)
            if re.fullmatch(r'(?:0x)?[0-9a-fA-F]{1,15}', value):
                wanted.remove(value)
                wanted.add(f'0x{int(value, 16):x}')
    rows, failures, inventory, total_bytes, models = [], [], [], 0, 0
    for folder in _entries(root, root):
        if not folder.is_dir():
            continue
        _component(folder.name)
        models += 1
        if models > MAX_MODELS:
            raise ValueError('Model directory count exceeds intake bound')
        metadata = _child(root, folder, '_mat_info')
        if not metadata.exists():
            if any(p.suffix.lower() in ('.cast', '.xmodel_export', '.xmodel_bin')
                   for p in _entries(root, folder)):
                failures.append({'status': 'missing_model_metadata',
                                 'model_names': [folder.name], 'source_files': [],
                                 'reason': 'Model files exist without a _mat_info directory'})
            continue
        count_before = len(inventory)
        metadata_stats = {}
        for path in _entries(root, metadata, metadata_stats):
            info = metadata_stats[path]
            if path.suffix.lower() != '.txt' or not stat.S_ISREG(info.st_mode):
                continue
            if len(inventory) >= MAX_METADATA_FILES:
                raise ValueError('Metadata file count exceeds intake bound')
            witness = {'file': str(path), 'relative_path': path.relative_to(root).as_posix(),
                       'bytes': info.st_size}
            inventory.append(witness)
            try:
                _component(path.stem)
                if witness['bytes'] > MAX_METADATA_BYTES:
                    raise ValueError('Metadata exceeds size bound')
                total_bytes += witness['bytes']
                if total_bytes > MAX_TOTAL_BYTES:
                    raise ValueError('Total metadata bytes exceed intake bound')
                with path.open('rb') as stream:
                    payload = stream.read(MAX_METADATA_BYTES + 1)
                if len(payload) > MAX_METADATA_BYTES or len(payload) != witness['bytes']:
                    raise ValueError('Metadata size changed during intake or exceeds bound')
                witness['sha256'] = hashlib.sha256(payload).hexdigest()
                headers, constants, images = _parse(payload.decode('utf-8-sig'))
                name = headers.get('Name')
                if not name:
                    if not re.fullmatch(r'xmaterial_[0-9a-fA-F]{1,15}', path.stem):
                        raise ValueError('Missing Name and no exact xmaterial hash fallback')
                    name = path.stem
                identity = _identity(name)
                issues = []
                image_files = {}
                selectors = {f'0x{identity:x}', f'black_ops_4:material:{identity:x}', name, path.stem}
                inspect_images = resolve_images and (wanted is None or bool(selectors & wanted))
                if inspect_images:
                    image_dir = _child(root, _child(root, folder, '_images'), path.stem)
                    if image_dir.exists():
                        for candidate in _entries(root, image_dir):
                            image_files.setdefault(candidate.name.casefold(), []).append(candidate)
                for image in images:
                    candidates = []
                    for extension in IMAGE_EXTENSIONS:
                        for candidate in image_files.get((image['image_name'] + extension).casefold(), []):
                            if candidate.is_file():
                                candidates.append(str(candidate))
                    image['candidate_files'] = candidates
                    if len(candidates) == 1:
                        image['source_file'] = candidates[0]
                    elif inspect_images and (not image['builtin'] or candidates):
                        issues.append({'semantic': image['semantic'],
                            'image_name': image['image_name'],
                            'status': 'missing_image' if not candidates else 'ambiguous_image',
                            'candidate_files': candidates})
                row = {'hash': f'0x{identity:X}',
                    'source_identity': f'black_ops_4:material:{identity:x}',
                    'source_name': name, 'target_name': path.stem,
                    'techset_name': headers['Techset'], 'constants': constants,
                    'source_files': [dict(witness)], 'model_names': [folder.name],
                    'images': images, 'metadata': headers,
                    'settings_confidence': headers.get('SettingsConfidence'),
                    'constants_encoding': headers.get('ColorConstantsEncoding'),
                    'color_constants_encoding': headers.get('ColorConstantsEncoding'),
                    'binding_uv_state': 'absent_from_txt',
                    'binding_sampler_state': 'absent_from_txt',
                    'image_dependencies_checked': inspect_images,
                    'image_dependency_issues': issues}
                rows.append(row)
            except (ValueError, OSError, UnicodeError, csv.Error) as error:
                failures.append({'status': 'invalid_source', 'source_files': [dict(witness)],
                                 'model_names': [folder.name], 'reason': str(error)})
            if total_bytes > MAX_TOTAL_BYTES:
                raise ValueError('Total metadata bytes exceed intake bound')
        if len(inventory) == count_before:
            failures.append({'status': 'missing_model_metadata',
                             'model_names': [folder.name], 'source_files': [],
                             'reason': '_mat_info contains no TXT metadata'})
    groups = {}
    for row in rows:
        groups.setdefault((row['source_identity'], row['target_name']), []).append(row)
    conflicted = set()
    by_identity, by_target = {}, {}
    for key, values in groups.items():
        by_identity.setdefault(key[0], []).extend(values)
        by_target.setdefault(key[1].casefold(), []).extend(values)
    for category, buckets in (('source_identity', by_identity), ('target_name', by_target)):
        for alias, values in buckets.items():
            if len({_signature(v) for v in values}) > 1:
                failures.append({'status': 'source_alias_conflict' if category == 'target_name'
                                 else 'conflicting_material', 'key_kind': category,
                                 'key': alias, 'witnesses': values})
                conflicted.update((v['source_identity'], v['target_name']) for v in values)
    materials, matched = [], set()
    selected_count = 0
    for key, values in groups.items():
        row = values[0]
        selectors = {row['hash'].lower(), row['source_identity'], row['source_name'], row['target_name']}
        if wanted is not None and not (selectors & wanted):
            continue
        matched.update(selectors & (wanted or set()))
        selected_count += 1
        if key in conflicted:
            continue
        dependency_issues = [dict(issue, model_names=list(v['model_names']))
                             for v in values for issue in v['image_dependency_issues']]
        row['source_files'] = [f for v in values for f in v['source_files']]
        row['model_names'] = sorted({n for v in values for n in v['model_names']})
        for image in row['images']:
            candidates = sorted({p for v in values for i in v['images']
                                 if i['semantic'] == image['semantic'] for p in i['candidate_files']})
            image['candidate_files'] = candidates
            image.pop('source_file', None)
            if len(candidates) == 1:
                image['source_file'] = candidates[0]
        row['image_dependency_issues'] = dependency_issues
        materials.append(row)
    for selector in sorted((wanted or set()) - matched):
        failures.append({'status': 'selection_absent', 'selector': selector})
    unselected_failure_counts = {}
    if wanted is not None:
        relevant = []
        for failure in failures:
            witnesses = failure.get('witnesses')
            # Malformed files retain blocking visibility: a broken Name can
            # prevent proving that the file is unrelated to selected hashes.
            if witnesses and not any({v['hash'].lower(), v['source_identity'],
                    v['source_name'], v['target_name']} & wanted for v in witnesses):
                status = failure['status']
                unselected_failure_counts[status] = unselected_failure_counts.get(status, 0) + 1
            else:
                relevant.append(failure)
        failures = relevant
    portable_inventory = [{k: v for k, v in entry.items() if k != 'file'} for entry in inventory]
    inventory_hash = hashlib.sha256(json.dumps(portable_inventory, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()
    if _root_snapshot(ancestors) != root_snapshot:
        raise ValueError('Source root or ancestor identity/reparse state changed during intake')
    return {'source_root': str(root), 'source_kind': 'model_metadata',
            'materials': materials, 'failures': failures,
            'captured_materials': len(inventory), 'selected_materials': selected_count,
            'source_files': inventory, 'inventory_digest': inventory_hash,
            'unselected_failures': sum(unselected_failure_counts.values()),
            'unselected_failure_counts': unselected_failure_counts,
            'model_directories': models, 'metadata_bytes': total_bytes}
