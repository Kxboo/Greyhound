"""Stage auditable BO3 GDTs from retained BO4 materials; never edit installed assets.

Profiles and per-source-hash overrides are JSON. Unknown mappings, conflicting
material names and incomplete dependencies are reported, never silently replaced.
All paths in the generated image definitions point at this standalone package.
"""
from __future__ import annotations

import sys
from pathlib import Path
TOOLS_ROOT = next(p for p in Path(__file__).resolve().parents if (p / 'tool_bootstrap.py').is_file())
sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap
tool_bootstrap.activate(__file__)

import argparse
from collections import Counter
import copy
import datetime
import hashlib
import html
import json
import math
import os
import re
import shutil

from bo4_material_source import digest, load_source, read_json, safe_file, semantic


SCHEMA = 'greyhound-bo3-material-package-v1'
PROFILE_PATH = Path(__file__).with_name('bo3_material_profiles.json')
DEFAULT_BO3_ROOT = Path(r'C:\Program Files (x86)\Steam\steamapps\common\Call of Duty Black Ops III')


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def asset_name(value):
    if not isinstance(value, str) or len(value) > 160 or not re.fullmatch(r'[A-Za-z0-9_./$-]+', value):
        raise ValueError('Invalid target asset name')
    if any(part in ('', '.', '..') for part in value.split('/')):
        raise ValueError('Invalid target asset path')
    return value


def number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError('Nonfinite material value')
    return format(value, '.9g') if value else '0'


def convert_constant(constant, rule):
    values = list(constant.get('values', []))
    if not values:
        raise ValueError('Named constant lacks a supported numeric width')
    if 'source_component' in rule:
        component = rule['source_component']
        if type(component) is not int or not 0 <= component < len(values):
            raise ValueError('Constant component exceeds its actual source width')
        values = [values[component]]
    op = rule.get('conversion', 'identity')
    if op == 'linear_to_srgb':
        if len(values) not in (3, 4):
            raise ValueError('Color conversion needs RGB or RGBA, not scalar/padding')
        if min(values[:3]) < 0:
            raise ValueError('Negative source color needs an explicit mapping')
        values[:3] = [12.92*v if v <= .0031308 else 1.055*v**(1/2.4)-.055 for v in values[:3]]
    elif op == 'radians_to_degrees':
        values = [math.degrees(v) for v in values]
    elif op == 'sqrt':
        if min(values) < 0:
            raise ValueError('Negative source value cannot be square rooted')
        values = [math.sqrt(v) for v in values]
    elif op != 'identity':
        raise ValueError('Unknown constant conversion: ' + op)
    width = rule.get('target_width', len(values))
    if width == 4 and len(values) == 3 and 'alpha_default' in rule:
        values.append(float(rule['alpha_default']))
    if width != len(values):
        raise ValueError('Constant width mismatch; no padding or alpha guessed')
    return ' '.join(number(v) for v in values)


def match_profile(material, profile):
    match = profile.get('source_match', {})
    identity = str(material['techset_hash']).lower() if material.get('techset_hash') else ''
    name = material.get('techset_name', '')
    families = match.get('techset_families', [])
    names = match.get('techset_names', [])
    hashes = match.get('techset_hashes', [])
    if not (families or names or hashes):
        return False  # Bindings alone do not prove a shader family.
    if not (name in names or identity in [str(h).lower() for h in hashes] or name.split('#')[0] in families):
        return False
    roles = {i['semantic_value'] for i in material['images']}
    allowed = {semantic(v) for v in match.get('allowed_semantics',
                [b['source_semantic'] for b in profile.get('bindings', [])])}
    allowed.update(semantic(v) for v in match.get('ignored_semantics', []))
    return (roles.issubset(allowed) and
            all(semantic(v) in roles for v in match.get('required_semantics', [])) and
            not any(semantic(v) in roles for v in match.get('forbidden_semantics', [])))


def choose_profile(material, profiles, override):
    by_id = {p['id']: p for p in profiles}
    if len(by_id) != len(profiles):
        raise ValueError('Duplicate profile identifier')
    if override.get('skip'):
        return None, 'disabled_by_override'
    if 'profile' in override:
        if override['profile'] not in by_id:
            raise ValueError('Override refers to an unknown profile')
        return copy.deepcopy(by_id[override['profile']]), 'explicit_source_override'
    matches = [p for p in profiles if match_profile(material, p)]
    if len(matches) != 1:
        return None, 'unmapped_shader' if not matches else 'ambiguous_profiles:' + ','.join(p['id'] for p in matches)
    return copy.deepcopy(matches[0]), 'source_techset_and_bindings'


def canonical_value(value, spec=None):
    value = str(value if value is not None else '')
    kind = (spec or {}).get('type', '').lower()
    if kind not in ('bool', 'boolean', 'float', 'int', 'integer', 'color',
                    'vec2', 'vec3', 'vec4', 'vector2', 'vector3', 'vector4'):
        return value
    pieces = value.split()
    if pieces:
        try:
            numbers = tuple(float(v) for v in pieces)
            if all(math.isfinite(v) for v in numbers):
                return numbers
        except ValueError:
            pass
    return value


def effective_fields(catalogue, kind, fields):
    result = {key: row['default'] for key, row in catalogue.field_schema(kind, fields).items()
              if 'default' in row and row['default'] is not None}
    result.update(fields)
    return result


def field_differences(catalogue, kind, proposed, existing, omit=()):
    a, b = effective_fields(catalogue, kind, proposed), effective_fields(catalogue, kind, existing)
    schema = catalogue.field_schema(kind, proposed)
    return sorted(key for key in a.keys() | b.keys() if key not in omit and
                  canonical_value(a.get(key, ''), schema.get(key)) != canonical_value(b.get(key, ''), schema.get(key)))


def image_fingerprint(path):
    from PIL import Image
    path = Path(path)
    before = path.stat()
    with Image.open(path) as im:
        if im.width * im.height > 64 * 1024 * 1024:
            raise ValueError('Image exceeds bounded pixel count')
        rgba = im.convert('RGBA')
        result = {'width': im.width, 'height': im.height,
                  'pixels_sha256': hashlib.sha256(rgba.tobytes()).hexdigest(), 'file_sha256': digest(path)}
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('Image changed during content comparison')
    return result


def existing_image_file(record, bo3_root):
    if record.get('image_file'):
        return Path(record['image_file'])
    value = record.get('effective_fields', {}).get('baseImage', '')
    if not value:
        return None
    value = str(value).replace('\\', '/')
    path = Path(value)
    if path.is_absolute():
        return path
    # BO3 baseImage paths are relative to the installation, not the GDT file.
    if value.startswith('../'):
        return (Path(bo3_root) / 'bin' / value).resolve()
    return (Path(bo3_root) / value).resolve()


class ImagePlanner:
    def __init__(self, catalogue, output, bo3_root):
        self.catalogue, self.output, self.bo3_root = catalogue, output, bo3_root
        self.assets, self.evidence, self.by_content, self.fingerprints = {}, [], {}, {}
        self.registered = set()

    def checkpoint(self):
        return (copy.deepcopy(self.assets), dict(self.by_content), set(self.registered))

    def rollback(self, checkpoint):
        self.assets, self.by_content, self.registered = checkpoint

    def fingerprint(self, path):
        path = Path(path).resolve()
        if path not in self.fingerprints:
            self.fingerprints[path] = image_fingerprint(path)
        return self.fingerprints[path]

    def plan(self, image, fields):
        source = Path(image['source_file'])
        fp = self.fingerprint(source)
        if [fp['width'], fp['height']] != [image['width'], image['height']]:
            raise ValueError('Decoded image dimensions differ from capture')
        fields = {k: str(v) for k, v in fields.items()}
        fields.setdefault('type', 'image')
        fields.setdefault('imageType', 'Texture')
        if 'semantic' not in fields or 'coreSemantic' not in fields:
            raise ValueError('Profile must specify image semantic and coreSemantic')
        errors = self.catalogue.validate_fields('image', fields)
        if errors:
            raise ValueError('Invalid BO3 image fields: ' + json.dumps(errors))
        interpretation = effective_fields(self.catalogue, 'image', fields)
        interpretation.pop('baseImage', None)
        content_key = hashlib.sha256(json.dumps([fp['width'], fp['height'], fp['pixels_sha256'], interpretation],
                                    sort_keys=True).encode()).hexdigest()
        candidate = asset_name(image.get('image_name') or f"ximage_{int(image['hash'], 0):x}")
        event = {'source_hash': image.get('hash'), 'source_name': image.get('source_name'),
                 'source_file': str(source), 'fingerprint': fp, 'interpretation': fields,
                 'same_name_candidates': [], 'content_key': content_key}
        existing = self.catalogue.lookup('image', candidate)
        equivalent = []
        for record in existing:
            item = {'id': record.get('id'), 'gdt_path': record.get('gdt_path'), 'issues': record.get('issues', [])}
            differences = field_differences(self.catalogue, 'image', fields, record.get('effective_fields', {}), ('baseImage',))
            item['field_differences'] = differences
            target_file = existing_image_file(record, self.bo3_root)
            if not item['issues'] and not differences and target_file and target_file.is_file():
                try:
                    other = self.fingerprint(target_file)
                    item['pixel_match'] = all(other[k] == fp[k] for k in ('width', 'height', 'pixels_sha256'))
                    item['file'] = str(target_file)
                    item['fingerprint'] = other
                    if item['pixel_match']:
                        equivalent.append(record)
                except (OSError, ValueError) as error:
                    item['read_error'] = str(error)
            event['same_name_candidates'].append(item)
        if len(existing) == len(equivalent) == 1:
            self.by_content.setdefault(content_key, candidate)
            self.registered.add(candidate)
            self.evidence.append(dict(event, target_name=candidate, decision='reuse_registered_equivalent'))
            return candidate
        if content_key in self.by_content:
            target = self.by_content[content_key]
            self.evidence.append(dict(event, target_name=target, decision='reuse_planned_equivalent'))
            return target
        target = candidate
        if existing or target in self.assets:
            target = candidate[:100] + '_gh_' + content_key[:16]
        # A suffix is not a bypass around existing registrations.
        suffixed = self.catalogue.lookup('image', target) if target != candidate else []
        if suffixed or (target in self.assets and self.assets[target]['content_key'] != content_key):
            raise ValueError('Generated image identity already registered differently: ' + target)
        relative = 'images/' + fp['file_sha256'][:32] + '.png'
        fields['baseImage'] = (self.output / relative).as_posix()
        if len(fields['baseImage']) >= 240:
            raise ValueError('Image path is too long; choose a shorter output directory')
        self.assets[target] = {'name': target, 'asset_type': 'image', 'fields': fields,
                               'source_file': str(source), 'file': relative, 'content_key': content_key,
                               'file_sha256': fp['file_sha256']}
        self.by_content[content_key] = target
        self.evidence.append(dict(event, target_name=target,
                                  decision='new_conflict_safe_name' if existing else 'new_image'))
        return target


def write_gdt(path, assets):
    lines = ['{']
    for asset in sorted(assets, key=lambda a: (a['asset_type'], a['name'])):
        name = asset_name(asset['name'])
        if asset['asset_type'] not in ('material', 'image'):
            raise ValueError('Unexpected generated asset type')
        lines += [f'\t{json.dumps(name)} ( "{asset["asset_type"]}.gdf" )', '\t{']
        for key, value in sorted(asset['fields'].items()):
            if any(c in str(value) for c in '\r\n\0'):
                raise ValueError('Multiline/control GDT values are not supported')
            lines.append('\t\t' + json.dumps(str(key)) + ' ' + json.dumps(str(value), ensure_ascii=True))
        lines.append('\t}')
    lines.append('}')
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def write_review(path, report):
    """Offline review page; source names/values are escaped, never executed."""
    escape = lambda value: html.escape(str(value if value is not None else ''))
    labels = {'generated': 'Ready for APE test', 'reused': 'Using existing', 'conflict': 'Name conflict',
              'unmapped': 'Needs mapping', 'blocked': 'Needs attention', 'invalid_source': 'Source incomplete'}
    cards = []
    for row in report['materials']:
        status = row['status']
        fields = row.get('fields', {})
        table = ''.join('<tr><td>' + escape(k) + '</td><td>' + escape(v) + '</td></tr>'
                        for k, v in sorted(fields.items()))
        constants = ''.join('<tr><td>' + escape(c['source_name']) + '</td><td>' +
                             escape(c['source'].get('values')) + '</td><td>' + escape(c['target_field']) +
                             '</td><td>' + escape(c['target_value']) + '</td></tr>'
                             for c in row.get('converted_constants', []))
        title = row.get('target_name') or row.get('material') or row.get('hash')
        search = ' '.join(str(row.get(k, '')) for k in ('target_name', 'source_name', 'hash', 'profile', 'reason'))
        cards.append(f'<article data-status="{escape(status)}" data-search="{escape(search.lower())}">'
                     f'<div class="row"><h2>{escape(title)}</h2><span class="tag {escape(status)}">'
                     f'{escape(labels[status])}</span></div><p>{escape(row.get("source_name"))} '
                     f'<code>{escape(row.get("hash"))}</code></p>'
                     f'<p>{escape(row.get("reason", "Candidate conversion; compare in APE and in game."))}</p>'
                     f'<details><summary>Material settings</summary><p>Profile: {escape(row.get("profile"))}</p>'
                     f'<p>Source shader: {escape(row.get("source_techset"))}</p><table>{table}</table>'
                     f'<h3>Transferred constants</h3><table><tr><th>Source</th><th>Raw values</th>'
                     f'<th>BO3 field</th><th>BO3 value</th></tr>{constants}</table>'
                     f'<p>Unmapped constants: {escape(", ".join(row.get("unmapped_source_constants", [])))}</p>'
                     f'<p>Unbound source images: {len(row.get("unbound_source_images", []))}</p></details></article>')
    counts = report['counts']
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Greyhound material review</title><style>
:root{color-scheme:dark;font:16px system-ui;background:#10141b;color:#e8edf4}body{max-width:1050px;margin:40px auto;padding:0 20px}
h1{font-size:30px;letter-spacing:-.6px}h2{font-size:17px;margin:0;overflow-wrap:anywhere}h3{font-size:15px}p{line-height:1.5;color:#aeb9c9}
.row{display:flex;align-items:center;justify-content:space-between;gap:14px}article{background:#19212d;border:1px solid #303e51;padding:18px;margin:12px 0;border-radius:9px}
.tag{font-size:12px;white-space:nowrap;padding:5px 8px;border-radius:5px;background:#3d3546;color:#e3c3ec}.generated,.reused{background:#163f3a;color:#a3e5cc}.conflict,.blocked{background:#4a3529;color:#ffd0a9}
input,select{font:inherit;padding:11px;background:#19212d;color:inherit;border:1px solid #465973;border-radius:6px}input{flex:1;min-width:140px}
.controls{display:flex;gap:10px;position:sticky;top:0;background:#10141b;padding:12px 0}table{width:100%;font-size:13px;border-collapse:collapse}td,th{text-align:left;padding:7px;border-bottom:1px solid #303e51;overflow-wrap:anywhere}
td:first-child{width:32%}summary{cursor:pointer;color:#96cfff}a{color:#96cfff}code{font-size:12px;color:#8b9daf}[hidden]{display:none!important}@media(max-width:650px){.row{align-items:start;flex-direction:column}.controls{flex-wrap:wrap}}
</style><h1>Review BO3 materials</h1>'''
    page += ('<p>' + escape(counts['source_materials']) + ' source materials · ' +
             escape(counts.get('generated', 0)) + ' new candidates · ' + escape(counts.get('reused', 0)) +
             ' existing materials reused</p><p>Generated files are kept together in this folder. '
             'Installed BO3 assets are unchanged. Candidate shaders still need an APE and in-game check.</p>'
             '<p><a href="materials.gdt">GDT</a> · <a href="README.txt">Edit / regenerate / remove</a> · '
             '<a href="report.json">Full evidence</a> · <a href="overrides.json">Overrides</a></p>'
             '<div class="controls"><input id="search" placeholder="Find a material, hash or profile" aria-label="Find material">'
             '<select id="status" aria-label="Filter status"><option value="">All materials</option>' +
             ''.join(f'<option value="{k}">{v}</option>' for k, v in labels.items()) + '</select></div>' +
             '<p id="visible" aria-live="polite"></p>' + ''.join(cards))
    page += '''<script>const q=document.querySelector('#search'),s=document.querySelector('#status'),cards=[...document.querySelectorAll('article')];
function filter(){let n=0;for(const c of cards){c.hidden=!!(s.value&&s.value!==c.dataset.status)||!c.dataset.search.includes(q.value.trim().toLowerCase());if(!c.hidden)n++}document.querySelector('#visible').textContent=n+' materials shown'}q.addEventListener('input',filter);s.addEventListener('change',filter);filter();</script></html>'''
    path.write_text(page, encoding='utf-8')


def build_material(material, profile, override, planner, catalogue):
    fields = {k: str(v) for k, v in profile['target'].items()}
    if 'category' in fields:
        fields['materialCategory'] = fields.pop('category')
    fields.update({k: str(v) for k, v in override.get('fields', {}).items()})
    used, bindings, converted = set(), [], []
    rules = override.get('bindings', profile.get('bindings', []))
    for rule in rules:
        role = semantic(rule['source_semantic'])
        rows = [im for im in material['images'] if im['semantic_value'] == role]
        if not rows and rule.get('required', True) is False:
            continue
        if len(rows) != 1:
            raise ValueError('Missing or ambiguous source binding: ' + str(rule['source_semantic']))
        image = rows[0]
        if image['binding_uv_scale'] != [1, 1] or any(image['binding_offset_u16_raw']):
            raise ValueError('Nonidentity source image UV transform needs a verified mapping')
        slot = rule['target_slot']
        if any(b['target_slot'] == slot for b in bindings):
            raise ValueError('Profile assigns the same target slot twice')
        target = planner.plan(image, rule['image_fields'])
        fields[slot] = target
        used.add(role)
        bindings.append({'source_semantic': image['semantic'], 'source_image_hash': image.get('hash'),
                         'target_slot': slot, 'target_image': target})
    for rule in profile.get('constants', []):
        name = rule['source_name']
        if name not in material['constants']:
            continue
        if rule['target_field'] in override.get('fields', {}):
            continue
        value = convert_constant(material['constants'][name], rule)
        fields[rule['target_field']] = value
        converted.append({'source_name': name, 'source': material['constants'][name],
                          'target_field': rule['target_field'], 'target_value': value,
                          'conversion': rule.get('conversion', 'identity')})
    errors = catalogue.validate_fields('material', fields)
    if errors:
        raise ValueError('Invalid BO3 material fields: ' + json.dumps(errors))
    unbound = [{'semantic': im['semantic'], 'image_hash': im.get('hash'), 'image_name': im.get('image_name')}
               for im in material['images'] if im['semantic_value'] not in used]
    return fields, bindings, converted, unbound


def generate(source_root, output, bo3_root, *, selected=None, profiles_path=None, overrides_path=None, catalogue=None):
    source_root, output, bo3_root = Path(source_root).resolve(), Path(output).resolve(), Path(bo3_root).resolve()
    if output.exists():
        raise ValueError('Output must be new; preserve edited GDTs and regenerate into a new folder')
    if output == source_root or source_root.is_relative_to(output) or output.is_relative_to(bo3_root):
        raise ValueError('Generated package must be separate from source and installed BO3 assets')
    source = load_source(source_root, selected)
    profiles_path = Path(profiles_path or PROFILE_PATH)
    profile_doc = read_json(profiles_path, 4 * 1024 * 1024)
    profiles = profile_doc['profiles']
    overrides = read_json(overrides_path, 4 * 1024 * 1024) if overrides_path else {'materials': {}}
    if not isinstance(overrides.get('materials'), dict):
        raise ValueError('Overrides need a materials object keyed by source hash')
    overrides_by_hash = {int(k, 16): v for k, v in overrides['materials'].items()}
    if catalogue is None:
        from bo3_gdt_catalogue import Bo3Catalogue
        with Bo3Catalogue(bo3_root) as catalogue:
            return _generate(source, output, bo3_root, profiles_path, profile_doc, overrides,
                             overrides_by_hash, catalogue)
    return _generate(source, output, bo3_root, profiles_path, profile_doc, overrides,
                     overrides_by_hash, catalogue)


def _generate(source, output, bo3_root, profiles_path, profile_doc, overrides, overrides_by_hash, catalogue):
    if getattr(catalogue, 'issues', []):
        raise ValueError('BO3 catalogue cannot establish duplicate safety: ' + json.dumps(catalogue.issues))
    planner = ImagePlanner(catalogue, output, bo3_root)
    constant_planner = None
    if getattr(catalogue, 'root', None):
        from bo3_material_constants import make_batch_planner
        constant_planner = make_batch_planner(bo3_root)
    results, assets, used_images = list(source['failures']), [], set()
    aliases = Counter(m['target_name'].casefold() for m in source['materials'])
    for material in source['materials']:
        row = {'source_identity': material['source_identity'], 'hash': material['hash'],
               'source_name': material.get('source_name'), 'target_name': material['target_name'],
               'source_techset': material.get('techset_name'), 'source_techset_hash': material.get('techset_hash'),
               'source_files': material['source_files'], 'source_constants': material['constants'],
               'unmapped_source_constants': sorted(material['constants']),
               'unbound_source_images': [{'semantic': im['semantic'], 'image_hash': im.get('hash'),
                    'image_name': im.get('image_name')} for im in material['images']],
               'original_editor_texture_size': material.get('texture_size')}
        results.append(row)
        override = overrides_by_hash.get(int(material['hash'], 0), {})
        checkpoint = planner.checkpoint()
        image_events_start = len(planner.evidence)
        try:
            if aliases[material['target_name'].casefold()] != 1:
                raise ValueError('Multiple source hashes share a target material alias')
            profile, basis = choose_profile(material, profile_doc['profiles'], override)
            if profile is None:
                row.update(status='unmapped', reason=basis)
                continue
            row.update(profile=profile['id'], mapping_basis=basis,
                       mapping_status=profile.get('status', 'candidate'), mapping_evidence=profile.get('evidence', []))
            fields, bindings, constants, unbound = build_material(material, profile, override, planner, catalogue)
            if constant_planner is not None and material.get('settings_confidence') and material.get('constants_encoding'):
                constant_review = constant_planner(material, effective_fields(catalogue, 'material', fields), bo3_root)
                row['missing_source_constants'] = constant_review['missing_source_constants']
                row['constant_mapping_evidence'] = constant_review['evidence']
                row['constant_mapping_limitations'] = constant_review.get('limitations', [])
                if constant_review['issues']:
                    raise ValueError('Named constant mapping needs review: ' + json.dumps(constant_review['issues']))
                explicit = {c['target_field']: c['target_value'] for c in constants}
                for transfer in constant_review['transfers']:
                    field, value = transfer['target_field'], transfer['target_value']
                    if field in override.get('fields', {}):
                        continue
                    if field in explicit:
                        schema = catalogue.field_schema('material', fields).get(field)
                        if canonical_value(explicit[field], schema) != canonical_value(value, schema):
                            raise ValueError('Profile and traced target constant disagree: ' + field)
                        continue
                    fields[field] = value
                    constants.append(transfer)
                errors = catalogue.validate_fields('material', fields)
                if errors:
                    raise ValueError('Invalid traced constant fields: ' + json.dumps(errors))
            row.update(fields=fields, bindings=bindings, converted_constants=constants,
                       unbound_source_images=unbound,
                       unmapped_source_constants=sorted(set(material['constants']) - {c['source_name'] for c in constants}))
            name = material['target_name']
            candidates = catalogue.lookup('material', name)
            # Full source names and hash aliases can already be registered under
            # another spelling. Report the required map rebind instead of making
            # a second declaration or silently changing the geometry's name.
            known_aliases = {material.get('source_name'), f"xmaterial_{int(material['hash'], 0):x}",
                             f"source_material_{int(material['hash'], 0):x}"} - {name, None, ''}
            registered_aliases = []
            if not candidates:
                for alias in sorted(known_aliases):
                    for record in catalogue.lookup('material', alias):
                        registered_aliases.append({'name': alias, 'id': record.get('id'),
                            'gdt_path': record.get('gdt_path'), 'issues': record.get('issues', [])})
                if registered_aliases:
                    row.update(status='conflict', reason='registered_legacy_alias_requires_explicit_rebind',
                               registered_aliases=registered_aliases)
                    continue
            diffs = [{'id': c.get('id'), 'gdt_path': c.get('gdt_path'), 'issues': c.get('issues', []),
                      'field_differences': field_differences(catalogue, 'material', fields, c.get('effective_fields', {}))}
                     for c in candidates]
            row['existing_candidates'] = diffs
            if candidates:
                if len(candidates) == 1 and not diffs[0]['issues'] and not diffs[0]['field_differences'] and all(
                        binding['target_image'] in planner.registered for binding in bindings):
                    row.update(status='reused', reason='registered_effective_fields_and_bound_images_match')
                else:
                    reason = ('registered_material_dependencies_unproven' if len(candidates) == 1 and
                              not diffs[0]['issues'] and not diffs[0]['field_differences'] else
                              'registered_material_differs_or_is_ambiguous')
                    row.update(status='conflict', reason=reason)
                continue
            assets.append({'name': name, 'asset_type': 'material', 'fields': fields})
            used_images.update(b['target_image'] for b in bindings)
            row.update(status='generated', review_required=True,
                       validation='schema_and_source_binding_checked; APE compile and rendered equivalence not established')
        except (ValueError, KeyError, OSError) as error:
            row.update(status='blocked', reason=str(error))
        finally:
            accepted = row.get('status') in ('generated', 'reused')
            for event in planner.evidence[image_events_start:]:
                event.update(material_hash=material['hash'], material_status=row.get('status'), accepted=accepted)
            if not accepted:
                planner.rollback(checkpoint)
    images = [a for name, a in planner.assets.items() if name in used_images]
    output.mkdir(parents=True)
    for image in images:
        target = output / image['file']
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copyfile(image['source_file'], target)
        if digest(target) != image['file_sha256'] or digest(image['source_file']) != image['file_sha256']:
            raise ValueError('Generated image copy verification failed')
    assets += [{'name': a['name'], 'asset_type': 'image', 'fields': a['fields']} for a in images]
    gdt = output / 'materials.gdt'
    write_gdt(gdt, assets)
    save(output / 'profiles.json', profile_doc)
    save(output / 'overrides.json', overrides)
    counts = dict(Counter(r['status'] for r in results))
    counts.update(source_materials=source['selected_materials'], captured_materials=source['captured_materials'],
                  generated_images=len(images), image_reuses=sum(e['accepted'] and e['decision'].startswith('reuse')
                                                                 for e in planner.evidence))
    report = {'schema': SCHEMA, 'status': 'staged_with_review', 'source': {k: v for k, v in source.items()
              if k not in ('materials', 'failures')}, 'bo3_root': str(bo3_root),
              'profiles_source': str(profiles_path), 'profiles_sha256': digest(profiles_path),
              'counts': counts, 'materials': results, 'images': planner.evidence,
              'installed_assets_overwritten': False, 'database_modified': False, 'compiled': False,
              'scope': 'Retained BO4 world-render materials only. Model/FX/terrain-only materials require their own source intake. '
                       'Candidate GDTs preserve explicit source bindings; schema validation is not rendering parity.'}
    save(output / 'report.json', report)
    save(output / 'assets.json', assets)
    write_review(output / 'review.html', report)
    guide = ('BO3 MATERIALS - STAGED FOR REVIEW\n\n'
             f'Source: {source["source_root"]}\nGDT: {gdt}\n\n'
             'materials.gdt contains only new, unambiguous mapped assets. Existing equivalent registrations are reused.\n'
             'Open review.html for the searchable material list. report.json contains the full evidence.\n'
             'Water/glass profiles are candidate conversions until APE compilation and in-game comparison pass.\n'
             'No existing BO3 assets or database entries were changed. No model meshes or terrain were exported.\n\n'
             'EDIT: Edit this copy of profiles.json, or overrides.json keyed by original material hash.\n'
             'Per-material override fields: profile, fields (BO3 field/value), bindings (explicit source-to-slot rules), skip.\n'
             'QUICK REGENERATE: edit overrides.json/profiles.json, then double-click Regenerate_materials.cmd.\n'
             'It creates a new sibling folder and preserves this one.\n'
             'REGENERATE: run bo3_material_generator.py generate --source <source above> --output <new folder>\n'
             '  --bo3-root <BO3 root> --profiles <this profiles.json> --overrides <this overrides.json>.\n'
             'Each run uses a new folder so your edits remain intact. Regenerate after moving the package: baseImage paths are absolute.\n'
             'REMOVE: this folder contains all generated files. Since nothing was installed, removing it removes the generated package.\n'
             'Do not remove source captures or reused installed assets. manifest.json inventories owned files.\n\n'
             'Use a small selected GDT in APE for the next render check before installing a full map set.\n')
    (output / 'README.txt').write_text(guide, encoding='utf-8')
    # The launcher contains no asset names or user-authored settings. The Python
    # entry point reads these as data and creates a fresh sibling, never deletes.
    quote_cmd = lambda value: str(value).replace('%', '%%')
    launcher = ('@echo off\nsetlocal DisableDelayedExpansion\nset "PYTHONDONTWRITEBYTECODE=1"\n'
                'set "PYTHONUTF8=1"\nset "TEMP=%~dp0temp"\nset "TMP=%TEMP%"\n'
                'if not exist "%TEMP%" mkdir "%TEMP%"\n' +
                f'"{quote_cmd(sys.executable)}" -B "{quote_cmd(Path(__file__).resolve())}" regenerate --package "%~dp0."\n'
                'echo.\npause\n')
    (output / 'Regenerate_materials.cmd').write_text(launcher, encoding='utf-8')
    inventory = [{'file': p.relative_to(output).as_posix(), 'sha256': digest(p), 'bytes': p.stat().st_size}
                 for p in sorted(output.rglob('*')) if p.is_file()]
    manifest = {'schema': SCHEMA, 'package_root': str(output), 'source_root': source['source_root'],
                'files': inventory, 'assets': [{'type': a['asset_type'], 'name': a['name']} for a in assets],
                'external_reuses': [e for e in planner.evidence if e['accepted'] and e['decision'] == 'reuse_registered_equivalent'],
                'source_capture_sha256': source['capture_sha256'], 'installed': False}
    save(output / 'manifest.json', manifest)
    verification = verify_package(output, catalogue=catalogue)
    save(output / 'verification.json', verification)
    return {'status': report['status'], 'counts': counts, 'report': str(output / 'report.json'), 'gdt': str(gdt),
            'manifests': {'ownership': str(output / 'manifest.json'), 'verification': str(output / 'verification.json')}}


def verify_package(output, catalogue=None):
    output = Path(output).resolve()
    manifest = read_json(output / 'manifest.json')
    if manifest.get('schema') != SCHEMA or Path(manifest['package_root']).resolve() != output:
        raise ValueError('Package identity differs')
    for entry in manifest['files']:
        path = safe_file(output, entry['file'])
        if path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']:
            raise ValueError('Generated package changed: ' + entry['file'])
    external_checked = set()
    for event in manifest.get('external_reuses', []):
        matches = [c for c in event.get('same_name_candidates', []) if c.get('pixel_match')]
        if len(matches) != 1 or matches[0].get('issues') or matches[0].get('field_differences'):
            raise ValueError('Registered image reuse lacks unambiguous evidence')
        item = matches[0]
        path = Path(item['file'])
        if path not in external_checked:
            if digest(path) != item['fingerprint']['file_sha256']:
                raise ValueError('Reused installed image changed: ' + str(path))
            external_checked.add(path)
    assets = read_json(output / 'assets.json')
    identities = [(a['asset_type'], a['name']) for a in assets]
    if len(set(identities)) != len(identities):
        raise ValueError('Duplicate generated asset identity')
    # The catalogue parser provides independent syntax and escape handling.
    from bo3_gdt_catalogue import parse_gdt
    parsed = parse_gdt(output / 'materials.gdt')
    expected = {(a['asset_type'], a['name']): a['fields'] for a in assets}
    observed = {(a['asset_type'], a['name']): a['own_fields'] for a in parsed}
    if expected != observed:
        raise ValueError('GDT readback differs from generated asset declarations')
    if catalogue:
        for asset in assets:
            errors = catalogue.validate_fields(asset['asset_type'], asset['fields'])
            if errors:
                raise ValueError('GDT schema validation failed: ' + json.dumps(errors))
    return {'status': 'passed', 'owned_files': len(manifest['files']), 'assets': len(assets),
            'external_image_files_verified': len(external_checked),
            'independent_gdt_readback': True, 'schema_checked': catalogue is not None,
            'compiled': False, 'rendered_equivalence': False}


def run_workflow(export_root, bo3_root=None):
    root = Path(export_root).resolve()
    bo3 = Path(bo3_root or os.environ.get('GREYHOUND_BO3_ROOT') or DEFAULT_BO3_ROOT)
    if not (bo3 / 'gdtdb/gdt.db').is_file():
        return {'status': 'unavailable', 'counts': {}, 'reason': 'BO3 GDT database unavailable; configure GREYHOUND_BO3_ROOT'}
    overrides = root / 'materials/bo3_generator_overrides.json'
    return generate(root, root / 'materials/bo3_generated', bo3,
                    overrides_path=overrides if overrides.is_file() else None)


def regenerate(package, output=None):
    package = Path(package).resolve()
    manifest = read_json(package / 'manifest.json')
    report = read_json(package / 'report.json')
    if manifest.get('schema') != SCHEMA or report.get('schema') != SCHEMA:
        raise ValueError('Not a Greyhound material package')
    if Path(manifest['package_root']).resolve() != package:
        raise ValueError('Package was moved; use generate with explicit source/output paths')
    if output is None:
        suffix = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        output = package.parent / ('materials_' + suffix)
    selected = [row['hash'] for row in report['materials']]
    return generate(manifest['source_root'], output, report['bo3_root'], selected=selected,
                    profiles_path=safe_file(package, 'profiles.json'),
                    overrides_path=safe_file(package, 'overrides.json'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    gen = sub.add_parser('generate')
    gen.add_argument('--source', type=Path, required=True)
    gen.add_argument('--output', type=Path, required=True)
    gen.add_argument('--bo3-root', type=Path, default=DEFAULT_BO3_ROOT)
    gen.add_argument('--select', action='append', help='Original material hash; repeat for a small pilot')
    gen.add_argument('--profiles', type=Path)
    gen.add_argument('--overrides', type=Path)
    verify = sub.add_parser('verify')
    verify.add_argument('--package', type=Path, required=True)
    regen = sub.add_parser('regenerate', help='Apply edited package rules into a new folder, preserving the old one')
    regen.add_argument('--package', type=Path, required=True)
    regen.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.action == 'verify':
        result = verify_package(args.package)
    elif args.action == 'regenerate':
        result = regenerate(args.package, args.output)
    else:
        result = generate(args.source, args.output, args.bo3_root, selected=args.select,
                          profiles_path=args.profiles, overrides_path=args.overrides)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
