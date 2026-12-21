"""Compare an Aperion BO4 port with captured material settings; stage corrections.

The log describes converter decisions, not shader equivalence. This tool reads
the actual GDTs, checks the read-only BO3 catalogue, and retains before/after
files on the export drive. It never registers or overwrites installed assets.
"""
from __future__ import annotations

import sys
from pathlib import Path
TOOLS_ROOT = next(p for p in Path(__file__).resolve().parents if (p / 'tool_bootstrap.py').is_file())
sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap
tool_bootstrap.activate(__file__)

import argparse
from collections import Counter, defaultdict
import datetime
import hashlib
import html
import json
import os
import re

from bo3_gdt_catalogue import Bo3Catalogue, parse_gdt, _parse, _TOKEN, _unquote
from bo4_material_source import digest, read_json, safe_file

SCHEMA = 'greyhound-bo3-port-material-review-v1'
DEFAULT_BO3_ROOT = Path(r'C:\Program Files (x86)\Steam\steamapps\common\Call of Duty Black Ops III')
MAX_LOG_BYTES = 32 * 1024 * 1024


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def safe_name(value):
    if not re.fullmatch(r'[A-Za-z0-9_$%.-]+', value) or value in ('.', '..'):
        raise ValueError('Unsafe model/author name in port input: ' + value)
    return value


def read_log(path):
    path = Path(path).resolve()
    if path.stat().st_size > MAX_LOG_BYTES:
        raise ValueError('Aperion log exceeds bounded intake size')
    text = path.read_text(encoding='utf-8-sig')
    if not re.search(r'^\[Info\] Game: bo4 -> t8 \|', text, re.M):
        raise ValueError('Select an Aperion BO4 to BO3 log')
    authors = re.findall(r'^\[Info\] Author: ([^\r\n]+)$', text, re.M)
    if len(set(authors)) != 1:
        raise ValueError('Log must identify exactly one output author')
    author = safe_name(authors[0])
    models, events, existing = set(), defaultdict(list), set()
    counts = Counter()
    for line, value in enumerate(text.splitlines(), 1):
        model = re.match(r'^\[Detail\] ([^/:]+): \d+ LOD\(s\) will convert', value)
        if model:
            models.add(safe_name(model[1]))
        witness = re.match(r'^\[(?:Detail|Note)\] ([^/:]+)/([^:]+): (.*)$', value)
        if witness:
            model_name, material, message = witness.groups()
            kind = ('unclassified_binding' if 'cannot classify' in message else
                    'dropped_binding' if 'binding dropped' in message else
                    'shader_selection' if ' [maps=[' in message else None)
            if kind:
                counts[kind] += 1
                event = {'line': line, 'model': model_name, 'kind': kind, 'message': message}
                if kind == 'shader_selection':
                    event['materialType'] = message.split(' ', 1)[0]
                events[material].append(event)
        if 'using the' in value and '.gdt)' in value:
            match = re.search(r'\(([^\r\n]+\.gdt)\)', value)
            if match:
                existing.add(match[1])
    return {'path': str(path), 'sha256': digest(path), 'bytes': path.stat().st_size,
            'author': author, 'models': sorted(models), 'events': dict(events),
            'existing_gdts': sorted(existing), 'event_counts': dict(counts)}


def detect_source(log_path):
    parent = Path(log_path).resolve().parent
    candidates = []
    for root in (parent / 'bo4', parent):
        if root.is_dir() and any(p.is_dir() and (p / '_mat_info').is_dir() for p in root.iterdir()):
            candidates.append(root)
    if len(candidates) != 1:
        raise ValueError('Save the log beside the exported bo4 folder, or pass --source explicitly')
    return candidates[0]


def discover_gdts(log, bo3_root):
    root = Path(bo3_root).resolve()
    output_root = root / '_custom' / log['author'] / 'models/t8'
    paths = {output_root / name / (name + '.gdt') for name in log['models']}
    # Aperion may reuse a material from the preceding batch before gdtdb has
    # been rebuilt. Read current GDT declarations in the same output namespace,
    # not every model/image payload and not an unverified name cache.
    if output_root.is_dir():
        for path in output_root.glob('*/*.gdt'):
            paths.add(path)
            if len(paths) > 32768:
                raise ValueError('Port GDT namespace exceeds bounded intake size')
    paths.update(Path(p.replace('\\', '/')) for p in log['existing_gdts'])
    result = []
    for path in sorted(paths):
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError('Log GDT reference escapes the BO3 root: ' + str(path))
        if resolved.is_file():
            result.append(resolved)
    return result


class TargetIndex:
    """Combine current batch GDTs with registered definitions, without rescanning meshes."""
    def __init__(self, paths, catalogue, wanted_names=None):
        self.catalogue = catalogue
        self.wanted_names = set(wanted_names) if wanted_names is not None else None
        # Material defaults are not conditional (image compression defaults are).
        # Copy strings once, rather than deep-copying the entire enum schema for
        # every material in every port GDT.
        self.defaults = {k: r['default'] for k, r in catalogue.field_schema('material').items()
                         if r.get('default') is not None}
        self.by_name = defaultdict(list)
        self.files = {}
        self.issues = []
        self.cache = {}
        for path in paths:
            self.read(path)

    def read(self, path):
        path = Path(path).resolve()
        key = str(path)
        if key in self.files:
            return
        try:
            start = path.stat()
            with path.open('rb') as stream:
                raw = stream.read(Bo3Catalogue.MAX_FILE_BYTES + 1)
            if len(raw) > Bo3Catalogue.MAX_FILE_BYTES:
                raise ValueError('GDT exceeds bounded intake size')
            before = hashlib.sha256(raw).hexdigest()
            blocks = _parse(raw.decode('utf-8-sig'))
            end = path.stat()
            if (start.st_size, start.st_mtime_ns, start.st_ctime_ns) != (end.st_size, end.st_mtime_ns, end.st_ctime_ns):
                raise ValueError('GDT changed during reading')
            self.files[key] = {'path': key, 'sha256': before, 'bytes': len(raw)}
            for block in blocks:
                if self.wanted_names is not None and block['name'] not in self.wanted_names:
                    continue
                if block['asset_type'] == 'material':
                    fields = block['own_fields']
                    effective = dict(self.defaults)
                    effective.update(fields)
                    self.by_name[block['name']].append(dict(block, gdt_path=key,
                        effective_fields=effective, indexed=False, source_sha256=before))
                elif block['parent']:
                    # Inherited rows require the catalogue to establish asset type and parents.
                    self.by_name[block['name']].append(dict(block, gdt_path=key,
                        effective_fields={}, indexed=False, source_sha256=before,
                        issues=[*block['issues'], {'code': 'unresolved_inherited_definition'}]))
        except (OSError, ValueError, UnicodeError) as error:
            self.issues.append({'gdt_path': key, 'error': str(error)})

    def lookup(self, name):
        if name in self.cache:
            return self.cache[name]
        registered = self.catalogue.lookup('material', name)
        merged = {(r['gdt_path'], r.get('line')): dict(r) for r in self.by_name.get(name, [])}
        for row in registered:
            path = row.get('gdt_path')
            if not path:
                continue
            path = str(Path(path).resolve())
            self.read(path)
            line = row.get('provenance', {}).get('line')
            merged[(path, line)] = dict(row, gdt_path=path, line=line, indexed=True,
                source_sha256=self.files.get(path, {}).get('sha256'))
        result = list(merged.values())
        self.cache[name] = result
        return result


def patch_gdt_text(text, changes):
    """Replace only selected scalar/vector fields; preserve every other byte of text."""
    tokens = [m for m in _TOKEN.finditer(text) if not m[0].startswith(('//', '/*'))]
    # Independent parser rejects unsupported syntax and duplicate fields first.
    blocks = _parse(text)
    if any(b['issues'] for b in blocks):
        raise ValueError('Cannot patch a GDT with duplicate fields')
    edits, seen, i = [], set(), 1
    while i < len(tokens) - 1:
        name = _unquote(tokens[i][0])
        opener = tokens[i + 1][0]
        asset_type = _unquote(tokens[i + 2][0]) if opener == '(' else None
        fields = changes.get(name) if asset_type == 'material.gdf' else None
        if fields is not None:
            if name in seen:
                raise ValueError('Ambiguous material declaration: ' + name)
            seen.add(name)
        i += 5
        found = set()
        while tokens[i][0] != '}':
            key = _unquote(tokens[i][0])
            if fields is not None and key in fields:
                edits.append((tokens[i + 1].start(), tokens[i + 1].end(), json.dumps(fields[key])))
                found.add(key)
            i += 2
        if fields is not None:
            newline = '\r\n' if '\r\n' in text else '\n'
            additions = ''.join('    ' + json.dumps(k) + ' ' + json.dumps(v) + newline
                                for k, v in sorted(fields.items()) if k not in found)
            if additions:
                edits.append((tokens[i].start(), tokens[i].start(), additions))
        i += 1
    if seen != set(changes):
        raise ValueError('Selected direct material declarations are missing')
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def validate_patch(before, after, changes):
    a, b = _parse(before), _parse(after)
    if len(a) != len(b):
        raise ValueError('GDT declaration count changed')
    for original, proposed in zip(a, b):
        if any(original[k] != proposed[k] for k in ('name', 'asset_type', 'parent', 'issues')):
            raise ValueError('GDT declaration identity changed')
        expected = dict(original['own_fields'])
        if original['asset_type'] == 'material':
            expected.update(changes.get(original['name'], {}))
        if proposed['own_fields'] != expected:
            raise ValueError('A field outside the correction plan changed')
    return True


def equivalent(a, b):
    if a == b:
        return True
    try:
        aa, bb = [float(v) for v in str(a).split()], [float(v) for v in str(b).split()]
        return len(aa) == len(bb) and bool(aa) and all(abs(x-y) <= 1e-7 * max(1, abs(x), abs(y)) for x, y in zip(aa, bb))
    except ValueError:
        return False


def shader_concerns(material, fields):
    source = material.get('techset_name') or ''
    family = source.split('#', 1)[0].split('/', 1)[-1]
    target = fields.get('materialType', '')
    concerns = []
    if not source or source.startswith('techset_'):
        concerns.append('Source techset name is unresolved; target shader equivalence is unknown')
    if 'water' in family and 'water' not in target:
        concerns.append('Source uses a water techset; the port selected ' + target)
    if family.startswith('glass') and not target.startswith('glass'):
        concerns.append('Source uses a glass techset; the port selected ' + target)
    return concerns


def write_review(path, report):
    esc = lambda value: html.escape(str(value))
    cards = []
    for row in report['materials']:
        fields = ''.join('<tr><td>' + esc(c['field']) + '</td><td>' + esc(c.get('before')) + '</td><td>' +
                         esc(c['after']) + '</td></tr>' for c in row.get('changes', []))
        notes = row.get('issues', []) + row.get('shader_concerns', [])
        events = ''.join('<li>Log line ' + str(e['line']) + ': ' + esc(e['message']) + '</li>'
                         for e in row.get('log_events', []) if e['kind'] != 'shader_selection')
        cards.append('<article data-status="' + esc(row['status']) + '" data-search="' +
                     esc((str(row.get('target_name', '')) + ' ' + str(row.get('source_techset', ''))).lower()) + '">' +
                     '<h2>' + esc(row.get('target_name') or row.get('material') or row.get('hash')) + '</h2><p>' +
                     esc(row['status'].replace('_', ' ')) + ' · ' + esc(row.get('source_techset', '')) + '</p>' +
                     '<p>' + esc('; '.join(str(v) for v in notes)) + '</p><details><summary>Compare values and evidence</summary>' +
                     '<p>Target: ' + esc(row.get('target_type', 'unresolved')) + '</p><table><tr><th>Field</th><th>Ported value</th>' +
                     '<th>Captured value converted for BO3</th></tr>' + fields + '</table><p>Untransferred source constants: ' +
                     esc(', '.join(row.get('unmapped_source_constants', []))) + '</p><p>Target controls missing from capture: ' +
                     esc(', '.join(row.get('missing_source_constants', []))) + '</p><ul>' + events + '</ul></details></article>')
    counts = report['counts']
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Review ported materials</title><style>
:root{font:16px system-ui;color-scheme:dark;background:#10141b;color:#e8edf4}body{max-width:1060px;margin:40px auto;padding:0 20px}
h1{font-size:30px}h2{font-size:18px;overflow-wrap:anywhere}p{line-height:1.5;color:#b8c4d4}a{color:#91caff}
article{padding:18px;margin:12px 0;background:#19212d;border:1px solid #34445a;border-radius:8px}summary{cursor:pointer}
table{width:100%;font-size:13px;border-collapse:collapse}td,th{text-align:left;padding:8px;border-bottom:1px solid #34445a;overflow-wrap:anywhere}
input,select{font:inherit;background:#19212d;color:inherit;padding:10px;border:1px solid #536681;border-radius:5px}
.filters{display:flex;gap:10px;flex-wrap:wrap;position:sticky;top:0;background:#10141b;padding:10px 0}[hidden]{display:none!important}
</style><h1>Review ported materials</h1>'''
    page += '<p>' + esc(counts.get('source_materials', 0)) + ' materials checked · ' + esc(counts.get('correction_candidate', 0)) + \
            ' correction candidates · ' + esc(counts.get('changed_fields', 0)) + ' field changes</p>'
    page += ('<p>Before and after GDT copies are in this folder. Installed assets are unchanged. '
             'Corrections transfer captured values into the current target shader; shader and in-game appearance still need review.</p>'
             '<p><a href="README.txt">Use / edit / remove</a> · <a href="report.json">Full evidence</a> · '
             '<a href="corrections.json">Correction plan</a> · <a href="overrides.json">Overrides</a></p>')
    statuses = sorted({r['status'] for r in report['materials']})
    page += '<div class="filters"><input id="query" aria-label="Find material" placeholder="Find material or techset"><select id="status" aria-label="Filter"><option value="">All materials</option>'
    page += ''.join('<option value="' + esc(s) + '">' + esc(s.replace('_', ' ')) + '</option>' for s in statuses)
    page += '</select></div><p id="visible"></p>' + ''.join(cards)
    page += '''<script>const q=document.querySelector('#query'),s=document.querySelector('#status'),cards=[...document.querySelectorAll('article')];function filter(){let n=0;for(const c of cards){c.hidden=!!(s.value&&c.dataset.status!==s.value)||!c.dataset.search.includes(q.value.toLowerCase());if(!c.hidden)n++}document.querySelector('#visible').textContent=n+' materials shown'}q.oninput=filter;s.onchange=filter;filter();</script></html>'''
    path.write_text(page, encoding='utf-8')


def review(log_path, output=None, *, source_root=None, bo3_root=None, selected=None, overrides_path=None,
           catalogue=None, source_loader=None, constants_planner=None):
    log = read_log(log_path)
    source_root = Path(source_root or detect_source(log_path)).resolve()
    bo3_root = Path(bo3_root or os.environ.get('GREYHOUND_BO3_ROOT') or DEFAULT_BO3_ROOT).resolve()
    output = Path(output or (Path(log_path).resolve().parent / ('material_review_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')))).resolve()
    if output.exists():
        raise ValueError('Output must be a new folder; existing review edits are preserved')
    if output.is_relative_to(bo3_root) or source_root.is_relative_to(output) or output.is_relative_to(source_root):
        raise ValueError('Review output must be separate from exported models and the BO3 installation')
    if source_loader is None:
        from bo4_model_material_source import load_model_source
        source_loader = lambda root, selected=None: load_model_source(root, selected=selected, resolve_images=False)
    if constants_planner is None:
        from bo3_material_constants import make_batch_planner
        constants_planner = make_batch_planner(bo3_root)
    source = source_loader(source_root, selected=selected)
    overrides = read_json(overrides_path) if overrides_path else {'materials': {}}
    if set(overrides) != {'materials'} or not isinstance(overrides['materials'], dict):
        raise ValueError('Overrides require a materials object keyed by source hash')
    if catalogue is None:
        with Bo3Catalogue(bo3_root) as cat:
            # A shared stock GDT can contain thousands of unrelated definitions.
            # This streaming review does not need the generator's larger caches.
            cat.MAX_FILE_CACHE = 16
            cat.MAX_LOOKUP_CACHE = 128
            return _review(source, log, output, bo3_root, overrides, cat, constants_planner, selected)
    return _review(source, log, output, bo3_root, overrides, catalogue, constants_planner, selected)


def _review(source, log, output, bo3_root, overrides, catalogue, planner, selected):
    if catalogue.issues:
        raise ValueError('BO3 catalogue is unavailable: ' + json.dumps(catalogue.issues))
    index = TargetIndex(discover_gdts(log, bo3_root), catalogue,
                        wanted_names={m['target_name'] for m in source['materials']})
    rows = []
    for failure in source['failures']:
        row = dict(failure)
        if failure.get('status') in ('conflicting_material', 'source_alias_conflict'):
            row.update(status='source_alias_conflict' if failure.get('status') == 'source_alias_conflict' or failure.get('key_kind') == 'target_name' else 'source_data_conflict',
                target_name=failure.get('key'),
                issues=['Distinct source material definitions share this export name; preserve their identities before assigning one BO3 material'])
            row['unmapped_source_constants'] = sorted({name for witness in failure.get('witnesses', []) for name in witness.get('constants', {})})
        else:
            row.update(status='invalid_source', issues=[failure.get('reason', 'Source selection is unavailable')])
        rows.append(row)
    plans = defaultdict(dict)
    port_namespace = (bo3_root / '_custom' / log['author'] / 'models/t8').resolve()
    aliases = Counter(r['target_name'] for r in source['materials'])
    for material in source['materials']:
        row = {'hash': material['hash'], 'source_name': material.get('source_name'),
               'source_techset': material.get('techset_name'), 'target_name': material['target_name'],
               'source_files': material['source_files'], 'source_constants': material['constants'],
               'source_images': material.get('images', []), 'model_names': material.get('model_names', []),
               'log_events': log['events'].get(material['target_name'], []),
               'unmapped_source_constants': sorted(material['constants']), 'issues': []}
        rows.append(row)
        try:
            override = overrides['materials'].get(material['hash'], {})
            if set(override) - {'skip', 'preserve_fields'}:
                raise ValueError('Supported overrides: skip, preserve_fields')
            if override.get('skip'):
                row.update(status='skipped', issues=['Skipped by per-material override'])
                continue
            if aliases[material['target_name']] != 1:
                raise ValueError('Multiple source identities use the same target material name')
            candidates = index.lookup(material['target_name'])
            row['existing_candidates'] = [{'gdt_path': c.get('gdt_path'), 'line': c.get('line'),
                'indexed': c.get('indexed'), 'issues': c.get('issues', [])} for c in candidates]
            if len(candidates) != 1:
                row.update(status='not_found' if not candidates else 'ambiguous_target')
                continue
            target = candidates[0]
            if target.get('issues'):
                row.update(status='target_needs_review', issues=target['issues'])
                continue
            if target.get('parent'):
                row.update(status='target_needs_review', issues=['Inherited target requires a separate child-field correction'])
                continue
            if not Path(target['gdt_path']).resolve().is_relative_to(bo3_root):
                raise ValueError('Registered GDT is outside the selected BO3 installation')
            fields = target['effective_fields']
            row.update(target_type=fields.get('materialType'), gdt_path=target['gdt_path'],
                       shader_concerns=shader_concerns(material, fields))
            result = planner(material, fields, bo3_root)
            row.update({k: result.get(k, []) for k in ('transfers', 'unmapped_source_constants', 'missing_source_constants', 'evidence')})
            row['issues'].extend(result.get('issues', []))
            preserved = override.get('preserve_fields', [])
            if not isinstance(preserved, list) or not all(isinstance(v, str) for v in preserved):
                raise ValueError('preserve_fields must be a list of BO3 field names')
            changes = {k: str(v) for k, v in result.get('updates', {}).items()
                       if k not in preserved and not equivalent(fields.get(k), v)}
            row['preserved_fields'] = preserved
            row['changes'] = [{'field': k, 'before': fields.get(k), 'before_authored': k in target['own_fields'], 'after': v}
                              for k, v in sorted(changes.items())]
            if row['shader_concerns'] or row['issues']:
                row.update(status='shader_review_required')
                continue
            if changes and not Path(target['gdt_path']).resolve().is_relative_to(port_namespace):
                row.update(status='existing_asset_review_required',
                    issues=['This reused definition is outside the author BO4 port namespace; compare its images and other users before replacing it'])
                continue
            proposed = dict(target['own_fields'], **changes)
            errors = catalogue.validate_fields('material', proposed)
            if errors:
                row.update(status='target_needs_review', issues=errors)
                continue
            if changes:
                plans[target['gdt_path']][material['target_name']] = changes
                row.update(status='correction_candidate', rendering_verified=False)
            else:
                row.update(status='values_match' if row['transfers'] else 'no_supported_constants')
        except (ValueError, KeyError, OSError) as error:
            row.update(status='blocked', issues=[str(error)])
    output.mkdir(parents=True)
    corrections = []
    for path, changes in sorted(plans.items()):
        original = Path(path)
        recorded = index.files[path]
        raw = original.read_bytes()
        if hashlib.sha256(raw).hexdigest() != recorded['sha256']:
            raise ValueError('Installed GDT changed since inspection: ' + path)
        has_bom = raw.startswith(b'\xef\xbb\xbf')
        before = raw.decode('utf-8-sig')
        after = patch_gdt_text(before, changes)
        validate_patch(before, after, changes)
        short = hashlib.sha256(path.encode('utf-8')).hexdigest()[:16]
        before_file = output / 'before' / (short + '.gdt')
        after_file = output / 'after' / (short + '.gdt')
        before_file.parent.mkdir(exist_ok=True)
        after_file.parent.mkdir(exist_ok=True)
        before_file.write_bytes(raw)
        after_file.write_bytes((b'\xef\xbb\xbf' if has_bom else b'') + after.encode('utf-8'))
        corrections.append({'installed_gdt': path, 'original_sha256': recorded['sha256'],
            'before': before_file.relative_to(output).as_posix(), 'after': after_file.relative_to(output).as_posix(),
            'after_sha256': digest(after_file), 'materials': changes})
    counts = dict(Counter(r['status'] for r in rows))
    counts.update(source_materials=source['selected_materials'], source_metadata_files=len(source.get('source_files', [])),
                  changed_gdts=len(corrections), changed_fields=sum(len(fields) for change in corrections for fields in change['materials'].values()),
                  inspected_gdts=len(index.files))
    counts['unselected_source_issues'] = source.get('unselected_failures', 0)
    mappings = {}
    for row in rows:
        key = (row.get('source_techset'), row.get('target_type'))
        group = mappings.setdefault(key, {'source_techset': key[0], 'target_type': key[1],
            'materials': 0, 'statuses': Counter(), 'untransferred_constants': Counter(),
            'log_binding_losses': 0, 'examples': [], 'equivalence_verified': False})
        group['materials'] += 1
        group['statuses'][row['status']] += 1
        group['untransferred_constants'].update(row.get('unmapped_source_constants', []))
        group['log_binding_losses'] += sum(e['kind'] in ('dropped_binding', 'unclassified_binding') for e in row.get('log_events', []))
        if len(group['examples']) < 5:
            group['examples'].append(row.get('target_name') or row.get('hash'))
    report = {'schema': SCHEMA, 'status': 'staged_for_review', 'source_root': source['source_root'], 'bo3_root': str(bo3_root),
              'log': {k: v for k, v in log.items() if k not in ('events', 'models', 'existing_gdts')},
              'counts': counts, 'materials': rows, 'catalogue_issues': index.issues,
              'gdts': list(index.files.values()), 'installed_assets_modified': False,
              'compiled': False, 'rendering_verified': False,
              'limits': ['Named constants only; no guessed anonymous shader values.',
                        'Existing target shader selection is not proof of source shader equivalence.',
                        'Image pixels are not compared in this metadata-only pass; existing image reuse can differ from the captured texture.',
                        'Log binding losses are evidence; image channels, source UV transforms and samplers are not reconstructed.',
                        'Before/after files are replacements for existing GDTs, not new registrations.']}
    save(output / 'report.json', report)
    save(output / 'mapping_evidence.json', {'schema': SCHEMA, 'purpose': 'Observed source-to-target choices, not automatic mapping rules',
        'mappings': sorted(mappings.values(), key=lambda row: (-row['materials'], str(row['source_techset']), str(row['target_type'])))})
    save(output / 'corrections.json', {'schema': SCHEMA, 'files': corrections})
    save(output / 'overrides.json', overrides)
    save(output / 'request.json', {'log_path': log['path'], 'source_root': source['source_root'], 'bo3_root': str(bo3_root), 'selected': selected})
    write_review(output / 'review.html', report)
    (output / 'README.txt').write_text(
        'REVIEW PORTED BO4 MATERIALS\n\nOpen review.html for the comparisons. corrections.json maps short before/after filenames to their original GDTs.\n'
        'Each after GDT preserves all model/image declarations and changes only the listed material fields. No images or meshes are copied.\n'
        'Do not import these alongside the originals: they declare the same assets. Review a small replacement in APE and in game before adopting it.\n'
        'The original GDTs in BO3 have not been changed. before/ contains byte-exact snapshots for comparison.\n\n'
        'EDIT: overrides.json accepts source-hash keys, e.g. {"materials":{"0x123":{"preserve_fields":["colorTint"],"skip":false}}}.\n'
        'Use Regenerate_review.cmd after editing overrides. A fresh sibling folder preserves this review.\n'
        'REMOVE: remove this review folder to discard its proposed corrections; it owns no installed assets.\n\n'
        'Missing reveal values, unclassified bindings and shader-family mismatches stay visible in report.json. Defaults are never presented as decoded source values.\n', encoding='utf-8')
    quote = lambda value: str(value).replace('%', '%%')
    (output / 'Regenerate_review.cmd').write_text('@echo off\nsetlocal DisableDelayedExpansion\n'
        'set "PYTHONDONTWRITEBYTECODE=1"\nset "PYTHONUTF8=1"\nset "TEMP=%~dp0temp"\nset "TMP=%TEMP%"\n'
        'if not exist "%TEMP%" mkdir "%TEMP%"\n' +
        f'"{quote(sys.executable)}" -B "{quote(Path(__file__).resolve())}" regenerate --package "%~dp0."\n'
        'echo.\npause\n', encoding='utf-8')
    manifest = {'schema': SCHEMA, 'package_root': str(output), 'files': [
        {'file': p.relative_to(output).as_posix(), 'sha256': digest(p), 'bytes': p.stat().st_size}
        for p in sorted(output.rglob('*')) if p.is_file()], 'installed_assets_modified': False}
    save(output / 'manifest.json', manifest)
    verification = verify_package(output)
    save(output / 'verification.json', verification)
    return {'status': report['status'], 'counts': counts, 'report': str(output / 'report.json'),
            'review': str(output / 'review.html'), 'output': str(output), 'verification': verification}


def verify_package(package):
    package = Path(package).resolve()
    manifest = read_json(package / 'manifest.json')
    if manifest.get('schema') != SCHEMA or Path(manifest['package_root']).resolve() != package:
        raise ValueError('Material review manifest does not match its folder')
    for row in manifest['files']:
        if digest(safe_file(package, row['file'])) != row['sha256']:
            raise ValueError('Review file changed: ' + row['file'])
    corrections = read_json(package / 'corrections.json')
    checked = 0
    for change in corrections['files']:
        before, after = safe_file(package, change['before']), safe_file(package, change['after'])
        if digest(before) != change['original_sha256'] or digest(after) != change['after_sha256']:
            raise ValueError('Correction payload checksum mismatch')
        validate_patch(before.read_text(encoding='utf-8-sig'), after.read_text(encoding='utf-8-sig'), change['materials'])
        checked += 1
    return {'status': 'passed', 'files': len(manifest['files']), 'gdt_pairs_checked': checked,
            'unrelated_gdt_fields_preserved': True, 'compiled': False, 'rendering_verified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    rev = sub.add_parser('review')
    rev.add_argument('--log', required=True, type=Path)
    rev.add_argument('--source', type=Path)
    rev.add_argument('--output', type=Path)
    rev.add_argument('--bo3-root', type=Path)
    rev.add_argument('--select', action='append')
    rev.add_argument('--overrides', type=Path)
    ver = sub.add_parser('verify')
    ver.add_argument('--package', required=True, type=Path)
    regen = sub.add_parser('regenerate')
    regen.add_argument('--package', required=True, type=Path)
    args = parser.parse_args()
    if args.action == 'verify':
        result = verify_package(args.package)
    elif args.action == 'regenerate':
        request = read_json(args.package / 'request.json')
        result = review(**request, overrides_path=args.package / 'overrides.json')
    else:
        result = review(args.log, args.output, source_root=args.source, bo3_root=args.bo3_root,
                        selected=args.select, overrides_path=args.overrides)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
