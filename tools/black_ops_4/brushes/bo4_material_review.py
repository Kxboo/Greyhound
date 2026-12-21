"""Read-only, standard-library BO4 source material review (no shader conversion).

API: build_material_review(resolver.materials, render_surfaces, source_root=...)
returns a JSON-serializable dict; format_material_review(report) returns brief text.
Surface rows use material_index, triangle_count and optional included_triangles.
Omit included_triangles when publication is unknown: dependency completeness is
never evidence of publication. A partially included surface counts as partial,
not as a wholly included or omitted surface. No geometry/models are loaded.

CLI: python -B bo4_material_review.py --source-root EXPORT --output-dir NEW_DIR
Reads diagnostics/render/render_capture.json and metadata/visual_surfaces.json.
Creates a NEW output directory, refusing to replace existing review artifacts.
"""
import argparse
import copy
import csv
import io
import json
from pathlib import Path
import re
import struct


SCHEMA = 'greyhound-bo4-material-review-v1'
SCOPE = ('Source identity and editor UV evidence only. Target shader conversion '
         'not performed; captured dependencies or editor references do not establish '
         'a BO3-ready shader. No models reviewed.')
SEMANTICS = {'0xA0AB1041': 'colorMap', '0xD8BD9CD3': 'decalMap',
             '0x6D0A6C98': 'glossMap', '0xE9817F0D': 'glossMap',
             '0x59D30D0F': 'normalMap', '0x34614347': 'emissiveMap',
             '0xC089ABAF': 'emissiveMask', '0xC089AC16': 'emissiveMap1',
             '0xC089AC15': 'emissiveMap2', '0xC089AC14': 'emissiveMap3',
             '0xD6B59E75': 'emissiveFlowMap'}


def _count(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(label + ' must be a nonnegative integer')
    return value


def _bounded(rows, limit, label):
    result = []
    for row in rows:
        if len(result) >= limit:
            raise ValueError(label + ' limit exceeded')
        result.append(row)
    return result


def _read(root, relative, limit):
    # Captured filenames are evidence, never arbitrary filesystem access.
    relative = str(relative).replace('\\', '/')
    if not relative or Path(relative).is_absolute() or ':' in relative:
        raise ValueError('sidecar path must be relative')
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('sidecar path escapes source root')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('sidecar byte limit exceeded')
    return raw


def _semantic(value):
    try:
        return f'0x{int(str(value), 0):X}'
    except (TypeError, ValueError):
        return str(value)


def _metadata(text):
    """Read the existing exported material text tables; retain raw constants."""
    result = {'settings': [], 'image_semantics': []}
    section = None
    for row in csv.reader(io.StringIO(text)):
        if not row or not any(row):
            continue
        first = row[0].strip()
        if first == 'semantic':
            section = 'images'
        elif first == 'name' and len(row) > 1 and row[1] == 'type':
            section = 'settings'
        elif ':' in first:
            key, value = first.split(':', 1)
            result[key.strip()] = value.strip()
            section = None
        elif section == 'settings' and len(row) >= 2:
            result['settings'].append(dict(name=first, type=row[1], values=row[2:]))
        elif section == 'images' and len(row) >= 2:
            result['image_semantics'].append(dict(semantic=first, image_name=row[1]))
    return result


def _usage(surfaces):
    result = dict(source_surfaces=0, source_triangles=0, included_surfaces=0,
                  omitted_surfaces=0, partial_surfaces=0, unknown_surfaces=0,
                  included_triangles=0, omitted_triangles=0, unknown_triangles=0)
    for surface in surfaces:
        n = _count(surface['triangle_count'], 'triangle_count')
        result['source_surfaces'] += 1
        result['source_triangles'] += n
        included = surface.get('included_triangles')
        if included is None:
            result['unknown_surfaces'] += 1
            result['unknown_triangles'] += n
            continue
        included = _count(included, 'included_triangles')
        if included > n:
            raise ValueError('included triangles exceed source triangles')
        result['included_triangles'] += included
        result['omitted_triangles'] += n - included
        category = 'included' if included == n else 'omitted' if included == 0 else 'partial'
        result[category + '_surfaces'] += 1
    return result


def build_material_review(materials, render_surfaces=(), *, source_root=None,
                          max_materials=4096, max_surfaces=1000000,
                          max_images=256, max_sidecar_bytes=262144):
    """Build evidence without changing inputs or writing files.

    source_root optionally enables bounded reads of source_metadata_file (or
    metadata_file with .source.json suffix) and metadata_file text. Resolver
    fields take precedence; sidecars only fill absent fields and identity must
    match. Explicit editor_* and uv_* fields are copied verbatim, including new
    reference semantics; they never promote status or assert UV assignment.
    All size limits reject oversized input, rather than silently hiding rows.
    """
    for limit in (max_materials, max_surfaces, max_images, max_sidecar_bytes):
        if _count(limit, 'limit') == 0:
            raise ValueError('limits must be positive')
    materials = _bounded(materials, max_materials, 'materials')
    surfaces = _bounded(render_surfaces, max_surfaces, 'surfaces')
    grouped = [[] for _ in materials]
    for surface in surfaces:
        index = _count(surface['material_index'], 'material_index')
        if index >= len(materials):
            raise ValueError('surface material_index out of range')
        grouped[index].append(surface)
    root = Path(source_root) if source_root is not None else None
    rows = []
    for index, original in enumerate(materials):
        material = copy.deepcopy(original)
        diagnostics, provenance, metadata = [], [], {}
        if root is not None:
            sidecar = material.get('source_metadata_file')
            if not sidecar and material.get('metadata_file'):
                sidecar = str(Path(material['metadata_file']).with_suffix('.source.json'))
            if sidecar:
                try:
                    saved = json.loads(_read(root, sidecar, max_sidecar_bytes))['material']
                    if not material.get('hash') or _semantic(saved.get('hash')) != _semantic(material['hash']):
                        raise ValueError('source sidecar material hash mismatch')
                    for key, value in saved.items():
                        if key in material and material[key] != value:
                            diagnostics.append('sidecar differs: ' + key)
                        material.setdefault(key, value)
                    provenance.append(str(sidecar))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    diagnostics.append('source sidecar: ' + str(error))
            if material.get('metadata_file'):
                try:
                    metadata = _metadata(_read(root, material['metadata_file'], max_sidecar_bytes).decode('utf-8-sig'))
                    provenance.append(material['metadata_file'])
                except (OSError, ValueError) as error:
                    diagnostics.append('material text: ' + str(error))
        images = _bounded(material.get('images', []), max_images, 'images')
        semantics = [_semantic(image.get('semantic')) for image in images]
        has_color = any(s == '0xA0AB1041' or s.lower() == 'colormap' for s in semantics) or any(
            i['semantic'].lower() == 'colormap' for i in metadata.get('image_semantics', []))
        # Absence is meaningful only if an image list was actually supplied.
        no_color = not has_color if 'images' in material else None
        evidence = []
        for field in ('techset_name', 'surface_type', 'surface_type_name'):
            value = material.get(field)
            if value:
                evidence.append((field, str(value)))
        for field in ('Techset', 'SurfaceType', 'Surface Type'):
            if metadata.get(field):
                evidence.append(('metadata.' + field, metadata[field]))
        candidates = []
        for kind, pattern in (('water', r'water'), ('glass', r'glass'),
                              ('emissive', r'emiss(?:ive)?')):
            matches = [dict(field=field, value=value) for field, value in evidence
                       if re.search(r'(?<![a-z])' + pattern + r'(?![a-z])', value, re.I)]
            if matches:
                candidates.append(dict(kind=kind, basis='source_shader_or_surface_label', evidence=matches))
            elif re.search(r'(?<![a-z])' + pattern + r'(?![a-z])', material.get('source_name', ''), re.I):
                candidates.append(dict(kind=kind, basis='source_name_only',
                                       evidence=[dict(field='source_name', value=material['source_name'])]))
            else:
                image_labels = [dict(field='image.' + field, value=image[field])
                                for image in images for field in ('source_name', 'image_name')
                                if image.get(field) and re.search(r'(?<![a-z])' + pattern + r'(?![a-z])', str(image[field]), re.I)]
                if image_labels:
                    candidates.append(dict(kind=kind, basis='source_image_name_only', evidence=image_labels))
        emissive_bindings = [dict(field='image.semantic', value=semantic, label=SEMANTICS.get(semantic, semantic))
                             for semantic in semantics if SEMANTICS.get(semantic, semantic).lower().startswith('emissive')]
        emissive_bindings.extend(dict(field='metadata.image_semantic', value=i['semantic'])
                                 for i in metadata.get('image_semantics', []) if i['semantic'].lower().startswith('emissive'))
        if emissive_bindings:
            candidates.append(dict(kind='emissive', basis='source_image_semantic', evidence=emissive_bindings))
        settings = metadata.get('settings', [])
        tint = [dict(setting=s, source=material.get('metadata_file')) for s in settings
                if 'tint' in s['name'].lower()]
        for key in ('tint', 'color_tint', 'tint_source'):
            if key in material:
                tint.append(dict(field=key, value=material[key], source='material_record'))
        uv = {key: copy.deepcopy(value) for key, value in material.items()
              if key.startswith(('uv_', 'editor_')) or key == 'texture_size'}
        usage = _usage(grouped[index])
        actions = []
        if material.get('status') != 'complete':
            actions.append('Resolve source dependency/editor UV status: ' + str(material.get('reason', 'unknown')))
        if no_color:
            actions.append('No source colorMap binding; inspect source shader and explicit editor UV reference.')
        if candidates:
            actions.append('Review candidate evidence before choosing a target material shader.')
        if usage['unknown_triangles']:
            actions.append('Supply explicit publication counts to account for unknown triangles.')
        rows.append(dict(material_index=index,
                         source={key: material.get(key) for key in (
                             'hash', 'source_name', 'name_resolved', 'identity_proven',
                             'source_hash_alias', 'material', 'techset_hash', 'techset_name',
                             'surface_type', 'surface_type_name')},
                         source_status=material.get('status', 'unknown'), reason=material.get('reason'),
                         editor_uv=dict(evidence=uv, assignment_status=material.get('editor_uv_status', 'not_reported'),
                                        scope='Explicit source/editor evidence only; no validation or status promotion.'),
                         target_shader_conversion='not_performed',
                         images=copy.deepcopy(images), image_semantics=semantics,
                         image_semantic_labels=[SEMANTICS.get(s, s) for s in semantics],
                         source_text_identity={k: metadata[k] for k in ('Name', 'Techset', 'SurfaceType', 'Surface Type') if k in metadata},
                         metadata_image_semantics=metadata.get('image_semantics', []),
                         no_color_map=no_color, named_settings_count=material.get('named_settings_count'),
                         captured_text_settings_count=len(settings) if metadata else None,
                         tint_evidence=tint, settings_confidence=material.get('settings_confidence'),
                         color_constants_encoding=material.get('color_constants_encoding', metadata.get('ColorConstantsEncoding')),
                         candidates=candidates, classification='candidate' if candidates else 'unknown',
                         usage=usage, provenance=provenance, diagnostics=diagnostics, actions=actions))
    return dict(schema=SCHEMA, scope=SCOPE, material_count=len(rows), usage=_usage(surfaces),
                candidate_counts={kind: sum(any(c['kind'] == kind for c in row['candidates']) for row in rows)
                                  for kind in ('water', 'glass', 'emissive')},
                unknown_materials=sum(row['classification'] == 'unknown' for row in rows), materials=rows)


def format_material_review(report, *, max_items=20):
    """Bound the human review; full evidence remains in JSON."""
    _count(max_items, 'max_items')
    usage = report['usage']
    lines = [SCOPE, f"Materials: {report['material_count']}; candidates: {report['candidate_counts']}; "
             f"unclassified: {report['unknown_materials']}.",
             f"Source: {usage['source_surfaces']} surfaces / {usage['source_triangles']} triangles; "
             f"included {usage['included_triangles']}, omitted {usage['omitted_triangles']}, "
             f"publication unknown {usage['unknown_triangles']} triangles."]
    review = sorted(report['materials'], key=lambda r: (r['source_status'] == 'complete',
                                                       not r['candidates'], not r['no_color_map'], r['material_index']))
    for row in review[:max_items]:
        src = row['source']
        tags = ', '.join(c['kind'] + ' (' + c['basis'] + ')' for c in row['candidates']) or 'unknown classification'
        lines.append(f"- {src['source_name'] or src['material'] or src['hash']}: {tags}; "
                     f"source={row['source_status']}; UV assignment={row['editor_uv']['assignment_status']}; "
                     f"UV reference={row['editor_uv']['evidence'].get('uv_reference_semantic', 'not_reported')}; "
                     f"triangles={row['usage']['source_triangles']} "
                     f"(included {row['usage']['included_triangles']}, omitted {row['usage']['omitted_triangles']}, "
                     f"unknown {row['usage']['unknown_triangles']}). " + ' '.join(row['actions']))
    if len(review) > max_items:
        lines.append(f'{len(review) - max_items} further materials in JSON.')
    return '\n'.join(lines) + '\n'


def build_resolver_material_review(resolver, visual_report, *, source_root=None,
                                   max_triangles=4000000, **limits):
    """Review publish_patches' result before sealing, without modifying either.

    Uses resolver.materials/material_ids/surface_ids/owners and the existing
    material_hash/model_index/triangle_index omission contract. Counts become
    known only when every omission and the complete source/exported/omitted
    summary reconcile. Otherwise all publication counts remain unknown.
    UV assignment is verified only on included triangles when accounting
    reconciles and geometry_verified is explicitly True; omitted materials
    have no_published_triangles and unverified publication remains unknown.
    Caller writes the returned dict and format_material_review(dict) as desired.
    This does not select/validate UV references or register target materials.
    """
    count = len(resolver.material_ids)
    if count > max_triangles or len(resolver.surface_ids) != count or len(resolver.owners) != count:
        raise ValueError('resolver triangle array sizes differ or exceed limit')
    omissions = _bounded(visual_report.get('omissions', []), max_triangles, 'omissions')
    by_triangle, by_owner, by_material, by_pair = set(), set(), set(), set()
    supported = True
    for omission in omissions:
        if 'triangle_index' in omission:
            index = _count(omission['triangle_index'], 'triangle_index')
            if index >= count:
                raise ValueError('omission triangle_index out of range')
            by_triangle.add(index)
        elif 'material_hash' in omission:
            key = _semantic(omission['material_hash'])
            if 'model_index' in omission:
                by_pair.add((int(omission['model_index']), key))
            else:
                by_material.add(key)
        elif 'model_index' in omission:
            by_owner.add(int(omission['model_index']))
        else:
            supported = False
    groups = {}
    omitted_count = 0
    for index, (mat, surface, owner) in enumerate(zip(resolver.material_ids, resolver.surface_ids, resolver.owners)):
        mat, surface, owner = int(mat), int(surface), int(owner)
        if not 0 <= mat < len(resolver.materials):
            raise ValueError('resolver material index out of range')
        key = _semantic(resolver.materials[mat].get('hash'))
        omitted = (index in by_triangle or owner in by_owner or key in by_material or (owner, key) in by_pair)
        omitted_count += omitted
        row = groups.setdefault((mat, surface), dict(material_index=mat, surface_index=surface,
                                                     triangle_count=0, included_triangles=0))
        row['triangle_count'] += 1
        row['included_triangles'] += not omitted
    summary = visual_report.get('summary', {})
    reconciled = (supported and summary.get('source_triangles') == count
                  and summary.get('omitted_triangles') == omitted_count
                  and summary.get('exported_triangles') == count - omitted_count)
    if not reconciled:
        for row in groups.values():
            row.pop('included_triangles')
    report = build_material_review(resolver.materials, groups.values(), source_root=source_root, **limits)
    report['publication_summary'] = copy.deepcopy(summary)
    report['publication_accounting'] = 'reconciled' if reconciled else 'unknown_omissions_or_summary_mismatch'
    for row in report['materials']:
        included = row['usage']['included_triangles']
        if not reconciled:
            assignment = 'unknown'
        elif included == 0:
            assignment = 'no_published_triangles'
        elif visual_report.get('geometry_verified') is True:
            assignment = 'verified_on_included_triangles'
        else:
            assignment = 'unknown'
        row['editor_uv']['assignment_status'] = assignment
        row['editor_uv']['scope'] = ('Publication assignment applies only to included triangles; '
                                     'source dependency status is unchanged. Target shader conversion not performed.')
    return report


def read_source_surfaces(source_root, capture, *, max_surfaces=1000000):
    """Read the current captured 96-byte GfxSurface layout, not model geometry."""
    descriptor = capture['arrays']['surfaces']
    count = _count(descriptor['count'], 'surface count')
    if count > max_surfaces or descriptor['stride'] != 96 or descriptor['status'] != 'captured_stable':
        raise ValueError('unsupported or oversized source surface array')
    raw = _read(Path(source_root) / 'diagnostics/render', descriptor['file'], max_surfaces * 96)
    if len(raw) != count * 96:
        raise ValueError('source surface array size differs')
    pointers = {int(m['pointer'], 16): i for i, m in enumerate(capture['materials'])}
    rows = []
    for index, words in enumerate(struct.iter_unpack('<24I', raw)):
        pointer = words[18] | (words[19] << 32)
        if pointer not in pointers:
            raise ValueError('source surface material pointer missing')
        rows.append(dict(surface_index=index, material_index=pointers[pointer],
                         triangle_count=words[9] >> 16))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output_dir.resolve().is_relative_to(args.source_root.resolve()):
        raise ValueError('review output must be outside the source export')
    capture = json.loads(_read(args.source_root, 'diagnostics/render/render_capture.json', 32 * 1024 * 1024))
    surfaces = read_source_surfaces(args.source_root, capture)
    materials = capture['materials']
    publication = None
    try:
        publication = json.loads(_read(args.source_root, 'metadata/visual_surfaces.json', 32 * 1024 * 1024))
    except FileNotFoundError:
        pass
    # Recover only unambiguous whole-material omissions. Partial/owner/individual
    # omissions require explicit per-surface accounting from the caller instead.
    if publication is not None:
        if publication.get('map_hash') != capture.get('map_hash'):
            raise ValueError('publication map hash differs')
        if [m.get('hash') for m in publication['materials']] != [m.get('hash') for m in materials]:
            raise ValueError('publication material identities differ')
        materials = copy.deepcopy(publication['materials'])
        for source, published in zip(capture['materials'], materials):
            # A later source capture may have become unresolved. An older
            # publication must not promote that status while supplying UV data.
            if source.get('status') != 'complete':
                published['status'] = source.get('status', 'unknown')
                published['reason'] = source.get('reason')
        totals = {}
        for surface in surfaces:
            key = _semantic(materials[surface['material_index']]['hash'])
            totals[key] = totals.get(key, 0) + surface['triangle_count']
        omitted = {}
        for omission in publication.get('omissions', []):
            key = _semantic(omission.get('material_hash'))
            omitted[key] = omitted.get(key, 0) + _count(omission.get('triangle_count', 0), 'omitted triangles')
        summary = publication['summary']
        unambiguous = (all(key in totals and n == totals[key] for key, n in omitted.items())
                       and sum(totals.values()) == summary['source_triangles']
                       and sum(omitted.values()) == summary['omitted_triangles']
                       and summary['exported_triangles'] + summary['omitted_triangles'] == summary['source_triangles'])
        if unambiguous:
            for surface in surfaces:
                surface['included_triangles'] = (0 if _semantic(materials[surface['material_index']]['hash']) in omitted
                                                 else surface['triangle_count'])
    report = build_material_review(materials, surfaces, source_root=args.source_root)
    report['publication_summary'] = publication.get('summary') if publication else None
    # Refuse any existing destination, including a preexisting empty directory.
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / 'material_review.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    (args.output_dir / 'material_review.txt').write_text(format_material_review(report), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
