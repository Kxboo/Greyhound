"""Publish an editable BO3 handoff from one verified BO4 brush/placement run.

This does not export or merge model meshes. Rigid source placements remain
individual misc_model entities; spline identity transforms are never placed.
"""
from __future__ import annotations

import sys as _tool_sys
from pathlib import Path as _ToolPath
TOOLS_ROOT = next(p for p in _ToolPath(__file__).resolve().parents if (p / "tool_bootstrap.py").is_file())
_tool_sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap as _tool_bootstrap
_tool_bootstrap.activate(__file__)

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

from bo4_additional_placements import model_file_stem

CELL_SIZE = 2048
MAX_MODELS_PER_PREFAB = 512
HEADER = 'iwmap 4\n"000_Global" flags active\n{\n"classname" "worldspawn"\n}\n'


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def inventory(path):
    return dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size)


class MaterialStageError(ValueError):
    """Material staging failed after geometry and placements were published."""


def stage_bo3_materials(output, bo3_root=None, enabled=True):
    """Run the material API on retained, published source data and seal its output."""
    output = Path(output).resolve()
    report_path = output/'metadata/export_report.json'
    report = load(report_path)
    workflow = report.get('editable_workflow', {})
    if (report.get('prefab_geometry_verified') is not True or
            workflow.get('status') != 'exported_with_review' or
            workflow.get('source_accounting_verified') is not True):
        raise MaterialStageError('BO3 materials require verified editable publication')
    generated = output/'materials/bo3_generated'
    stage = dict(status='disabled', installed_assets_overwritten=False)
    error = None
    try:
        if enabled:
            # Import through the tools namespace; materials need not be added to
            # the shared bootstrap's flat module search paths.
            from black_ops_4.materials.bo3_material_generator import run_workflow
            result = run_workflow(output, bo3_root=bo3_root)
            if not isinstance(result, dict) or not isinstance(result.get('status'), str) or not result['status']:
                raise ValueError('Generator returned no valid status')
            counts = result.get('counts')
            if not isinstance(counts, dict) or any(type(v) is not int or v < 0 for v in counts.values()):
                raise ValueError('Generator returned invalid counts')
            # Normalize Path values while rejecting non-JSON data and NaNs.
            result = json.loads(json.dumps(result, default=lambda v: str(v) if isinstance(v, Path) else _invalid_material_value(v), allow_nan=False))
            def check_paths(value):
                if value is None:
                    return
                if isinstance(value, dict):
                    for child in value.values():
                        check_paths(child)
                elif isinstance(value, list):
                    for child in value:
                        check_paths(child)
                elif isinstance(value, str) and value:
                    path = Path(value)
                    path = path.resolve() if path.is_absolute() else (output/path).resolve()
                    if not path.is_relative_to(generated.resolve()) or not path.is_file():
                        raise ValueError('Generator file is missing or outside materials/bo3_generated: ' + value)
                else:
                    raise ValueError('Generator returned an invalid file reference')
            for key in ('report', 'gdt', 'manifests'):
                check_paths(result.get(key))
            stage = dict(result, installed_assets_overwritten=False)
            if result['status'].lower() in ('failed', 'error', 'invalid'):
                raise ValueError('Generator reported ' + result['status'])
            gdts = list(generated.rglob('*.gdt')) if generated.is_dir() else []
            if not gdts:
                stage.update(status='no_output', generator_status=result['status'],
                             note='No staged GDT was produced; review generator status and material limitations.')
    except Exception as exc:
        error = exc
        stage.update(status='failed', error=str(exc))
    # Seal every generated dependency, including partial diagnostics on failure.
    embedded = report.setdefault('embedded_data', {})
    if generated.is_dir():
        for path in generated.rglob('*'):
            if path.is_file():
                if not path.resolve().is_relative_to(generated.resolve()):
                    error = ValueError('Generated material dependency escapes its output folder')
                    stage.update(status='failed', error=str(error))
                    continue
                embedded[path.relative_to(output).as_posix()] = inventory(path)
    guide = output/'START_HERE.txt'
    text = guide.read_text(encoding='utf-8')
    text += ('\nBO3 MATERIAL STAGING\n'
             f'Status: {stage["status"]}\n'
             'See export_report.json bo3_materials and materials/bo3_generated for staged GDTs and reports.\n'
             'Review conflicts and unmapped materials before manually registering assets in BO3.\n'
             'Installed assets are never automatically overwritten. Water/glass shader parity is not verified.\n')
    guide.write_text(text, encoding='utf-8')
    embedded['START_HERE.txt'] = inventory(guide)
    report['bo3_materials'] = stage
    save(report_path, report)
    if error is not None:
        raise MaterialStageError('BO3 material staging failed: ' + str(error)) from error
    return stage


def _invalid_material_value(value):
    raise ValueError('Generator returned unsupported data: ' + type(value).__name__)


def vector(row, key):
    values = [float(row[key][axis]) for axis in 'XYZ']
    if not all(math.isfinite(v) for v in values):
        raise ValueError(key + ' contains nonfinite values')
    return values


def number(value):
    if not math.isfinite(value):
        raise ValueError('Nonfinite placement number')
    result = f'{value:.9f}'.rstrip('0').rstrip('.')
    return '0' if result in ('', '-0') else result


def model_reference(row):
    """Normalize known raw identities, without decoding exported percent names."""
    name = row['Name']
    source = row.get('SourceName')
    if not source and isinstance(name, str) and name[:5].lower() == 'splm/':
        source = name
    if isinstance(source, str) and source:
        stem = model_file_stem(source)
        if name in (source, stem, model_file_stem(source, legacy_spline=True)):
            return stem
    return name


def is_spline(row):
    index = row.get('SplineInstanceIndex')
    if (row.get('RequiresSplineDeformation') or index not in (None, 65535)
            or row.get('PlacementSource') == 'spline_deformed_identity_transform'):
        return True
    source = row.get('SourceName')
    if isinstance(source, str) and source:
        # SourceName is an identifier: literal splm%2F and splm_ are distinct.
        return model_file_stem(source) != model_file_stem(source, legacy_spline=True)
    # Without raw identity these prefixes are only a reason to defer, never to
    # infer a runtime name or rename an ambiguous legacy export.
    return str(row.get('Name', '')).lower().startswith(('splm/', 'splm%2f'))


def model_values(row):
    name = model_reference(row)
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.%/\-]+', name):
        raise ValueError('Model name is not safe for a Radiant entity')
    if any(p in ('.', '..') for p in name.split('/')):
        raise ValueError('Model name has relative path components')
    position, rotation, scale = (vector(row, k) for k in ('Position', 'RotationDegrees', 'ModelScale'))
    if scale[0] <= 0 or max(scale)-min(scale) > 1e-6:
        raise ValueError('Nonuniform or nonpositive scale needs a separate model conversion')
    scale_text = number(scale[0])
    if float(scale_text) <= 0:
        raise ValueError('Scale is below the fixed-decimal export precision')
    # Native RotationDegrees is XYZ Euler; BO3 entity angles are pitch/yaw/roll.
    return {'model': name, 'origin': ' '.join(map(number, position)),
            'angles': ' '.join(number(rotation[i]) for i in (1, 2, 0)),
            'modelscale': scale_text}


def sort_rows(rows):
    if not isinstance(rows, list):
        raise ValueError('Placement source must be an array')
    names = defaultdict(set)
    normalized = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Placement row must be an object')
        row = dict(row)
        # Capture status before the exported reference loses the namespace.
        spline = is_spline(row)
        if isinstance(row.get('Name'), str):
            original_name = row['Name']
            row['Name'] = model_reference(row)
            identity = (str(row.get('ModelHash', '')).lower(),
                        row.get('SourceName') or original_name)
            names[row['Name'].lower()].add(identity)
        normalized.append((row, spline))
    groups = dict(static_models=[], instanced_models=[], spline_models=[], review_models=[])
    for index, (row, spline) in enumerate(normalized):
        row['SourceRow'] = index
        if len(names.get(str(row.get('Name', '')).lower(), ())) > 1:
            row['DeferredReason'] = 'Exported model name collides across distinct source identities'
            groups['review_models'].append(row)
            continue
        if spline:
            row['DeferredReason'] = 'Requires the captured spline deformation; identity transform is not a rigid placement'
            groups['spline_models'].append(row)
            continue
        try:
            model_values(row)
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            row['DeferredReason'] = str(error)
            groups['review_models'].append(row)
            continue
        category = ('instanced_models' if row.get('PlacementSource') == 'gfxworld_instanced_shader_verified_rest_pose'
                    else 'static_models')
        groups[category].append(row)
    return groups


def write_models(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = [model_values(row) for row in rows]
    with path.open('w', encoding='utf-8', newline='\n') as out:
        out.write(HEADER)
        for values in expected:
            out.write('{\n"classname" "misc_model"\n')
            out.write(''.join(f'"{key}" "{value}"\n' for key, value in values.items()))
            out.write('}\n')
    actual = []
    for block in re.findall(r'\{([^{}]*)\}', path.read_text(encoding='utf-8')):
        values = dict(re.findall(r'^"([^"]+)" "([^"]*)"$', block, re.M))
        if values.pop('classname', '') == 'misc_model':
            actual.append(values)
    if actual != expected:
        raise ValueError('Published model placements differ from their source: ' + str(path))
    return dict(inventory(path), instances=len(rows), source_rows=[r['SourceRow'] for r in rows],
                geometry_kind='model_placement', serialized_values_verified=True)


def publish_model_prefabs(output, name, rows, category='static_models'):
    if category not in ('static_models', 'instanced_models'):
        raise ValueError('Unknown rigid placement category')
    cells = defaultdict(list)
    for row in rows:
        cells[tuple(math.floor(v/CELL_SIZE) for v in vector(row, 'Position'))].append(row)
    prefabs = {}
    for cell, items in sorted(cells.items()):
        label = '_'.join(('n' if v < 0 else 'p') + str(abs(v)) for v in cell)
        for start in range(0, len(items), MAX_MODELS_PER_PREFAB):
            relative = f'prefabs/placements/{category}/{name}_{label}_{start//MAX_MODELS_PER_PREFAB:03d}.map'
            prefabs[relative] = write_models(output/relative, items[start:start+MAX_MODELS_PER_PREFAB])
    if sum(p['instances'] for p in prefabs.values()) != len(rows):
        raise ValueError('Placement prefab accounting failed')
    return prefabs


def write_master(output, name, group, children):
    if not children:
        return None
    relative = f'prefabs/masters/{name}_master_{group}.map'
    target = output/relative
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('w', encoding='utf-8', newline='\n') as out:
        out.write(HEADER)
        for child in sorted(children):
            path = Path(child)
            if path.parts[0] != 'prefabs' or '..' in path.parts:
                raise ValueError('Prefab reference escapes the exported prefab folder')
            model = f'_prefabs/black_ops_4/{name}/' + Path(*path.parts[1:]).as_posix()
            out.write('{\n"classname" "misc_prefab"\n' + f'"model" "{model}"\n'
                      '"origin" "0 0 0"\n"angles" "0 0 0"\n}\n')
    return relative


def publish(capture, output):
    capture, output = Path(capture), Path(output)
    report_path = output/'metadata/export_report.json'
    report = load(report_path)
    if report.get('status') != 'exported_with_review' or report.get('prefab_geometry_verified') is not True:
        raise ValueError('Editable workflow requires verified brush/patch output')
    if report.get('editable_workflow'):
        raise ValueError('Editable workflow already published; use a fresh output folder')
    name = report['map_name']
    if not re.fullmatch(r'[A-Za-z0-9_-]+', name):
        raise ValueError('Unsafe map name')
    source = output/'placements/source'
    summary = load(source/'placement_report.json')
    evidence = load(capture/'placements/model_placement_capture.json')
    if summary.get('complete') is not True or summary.get('placement_source_unchanged') is not True:
        raise ValueError('Placement capture is incomplete or changed')
    map_hash = int(report['map_hash'], 0)
    if any(int(doc['map_hash'], 0) != map_hash for doc in (summary, evidence)):
        raise ValueError('Geometry and placements belong to different maps')
    rows = load(source/'static_models.json')
    if len(rows) != summary['instances'] or len(rows) != evidence['instance_count']:
        raise ValueError('Placement count differs from captured source')
    from verify_bo4_static_placements import verify_static_rows
    static_verification = verify_static_rows(capture/'placements', evidence, summary, rows)
    static_count = len(rows)
    additional_report = None
    dynamic = []
    additional_capture = capture/'additional_placements/additional_placement_capture.json'
    if additional_capture.is_file():
        from bo4_additional_placements import decode as decode_additional
        additional = source/'additional'
        additional_report = decode_additional(additional_capture, additional)
        if int(additional_report['map_hash'], 0) != map_hash:
            raise ValueError('Additional placements belong to a different map')
        instanced = load(additional/'instanced_static_models.json')
        if len(instanced) != additional_report['instanced_rows']:
            raise ValueError('Additional instance accounting differs')
        rows.extend(instanced)
        dynamic = load(additional/'dynamic_review.json')
    save(output/'placements/dynamic_review.json', dynamic)
    groups = sort_rows(rows)
    for category, items in groups.items():
        save(output/f'placements/{category}.json', items)
    prefabs = publish_model_prefabs(output, name, groups['static_models'])
    prefabs.update(publish_model_prefabs(output, name, groups['instanced_models'], 'instanced_models'))
    unique = {}
    for category, items in groups.items():
        for row in items:
            key = (row.get('SourceName', row.get('Name')), row.get('ModelHash'))
            entry = unique.setdefault(key, dict(Name=row.get('Name'), SourceName=key[0], ModelHash=key[1], instances=0, categories=[]))
            entry['instances'] += 1
            if category not in entry['categories']:
                entry['categories'].append(category)
    save(output/'placements/unique_models.json', sorted(unique.values(), key=lambda r: (-r['instances'], str(r['SourceName']))))
    brush_prefabs = report.get('prefabs', {})
    # The geometry kind alone does not say whether a brush blocks anything.
    # These role folders are the explicit bo4_prefab_layout output contract.
    collision_roots = ('prefabs/clips/', 'prefabs/brushes/baseline_solids/',
                       'prefabs/model clips/clips/', 'prefabs/model clips/baseline_solids/')
    brushes = [p for p, v in brush_prefabs.items() if v['geometry_kind'] == 'brush' and '/review/' not in p]
    masters = {}
    for group, children in (
        ('visuals', [p for p, v in brush_prefabs.items() if v['geometry_kind'] == 'explicit_uv_patch' and '/review/' not in p]),
        ('collision', [p for p in brushes if p.startswith(collision_roots)]),
        ('tools', [p for p in brushes if not p.startswith(collision_roots)]),
        ('models', list(prefabs)),
    ):
        master = write_master(output, name, group, children)
        if master:
            masters[group] = master
    counts = {key: len(items) for key, items in groups.items()}
    deferred = counts['spline_models'] + counts['review_models']
    placed = counts['static_models'] + counts['instanced_models']
    manifest = dict(schema='greyhound-bo4-editable-workflow-v1', profile='bo3_editable', status='exported_with_review',
        map_name=name, map_hash=report['map_hash'], counts=counts, source_instances=len(rows),
        source_static_instances=static_count, source_additional_instances=len(rows)-static_count,
        additional_capture_verified=additional_report is not None,
        static_source_verification=static_verification,
        dynamic_review_records=len(dynamic),
        source_accounting_verified=sum(counts.values()) == len(rows),
        placed_instances=placed, deferred_instances=deferred,
        placement_prefabs=prefabs, masters=masters, unique_models=len(unique),
        cell_size=CELL_SIZE, max_models_per_prefab=MAX_MODELS_PER_PREFAB,
        placement_values_verified=True, numeric_format='fixed decimal, up to 9 places; XYZ Euler reordered to pitch/yaw/roll',
        coordinates='Source world coordinates, without a map-specific offset',
        install_prefab_contents_to=f'map_source/_prefabs/black_ops_4/{name}',
        world_geometry_converted_to_models=False, model_assets_exported=False, compiled=False,
        static_model_limit=dict(limit=65536, rigid_instances=placed,
            remaining_before_other_map_models=65536-placed,
            note='Counts only included rigid placements. Host-map models and later spline/terrain exports also consume this budget.'),
        coverage=dict(editable_surfaces='See geometry verification and material availability in export_report.json',
            static_gfxworld='Captured and sorted', splines='Deferred source rows and binary controls retained under diagnostics/placements',
            additional_instanced_models='Captured rest poses, separately sorted' if additional_report else 'Not present in this saved capture',
            dynamic_models='Authored definitions retained for review; activation and candidate scale are not treated as rigid placements' if additional_report else 'Not present in this saved capture',
            effect_entities='Not captured by this workflow', fx_model_placements='Unresolved; not included in placement completeness counts',
            terrain='Separate TerrainGfx export', model_meshes='Export unique model assets separately and register matching names in BO3',
            materials='Source dependencies and decoded settings; BO3 asset registration and shader parity require review',
            scripts='Not ported'),
        limits=['Spline rows never become rigid models at the origin.',
                'Review geometry and provisional triggers/volumes are separate from the masters.',
                'Spatial sections help editing; they do not reduce the compiled static model count.',
                'Merging meshes is a separate optional step after checking BO3 limits.'])
    save(output/'metadata/editable_workflow.json', manifest)
    start = (
        f'EDITABLE BO4 HANDOFF: {name}\n\n'
        '1. Inspect metadata/editable_workflow.json for captured, deferred and missing scope.\n'
        '   metadata/material_review.txt lists water/glass candidates, source assignments and omissions.\n'
        f'2. Copy the CONTENTS of prefabs into BO3/map_source/_prefabs/black_ops_4/{name}/.\n'
        '3. Open one spatial section to edit, or insert a master at origin 0 0 0, angles 0 0 0, scale 1.\n'
        '   Insert masters OR their child sections; adding both duplicates geometry.\n'
        '4. Export/register the model and material assets before previewing the corresponding geometry.\n'
        '   placements/unique_models.json lists exact model names in descending instance count.\n\n'
        'Material inputs preserve source bindings and raw linear tints. See bo3_materials in the export report for staging status.\n'
        'Use each material record\'s texture_size for editor pixel UVs; emissive/gloss/normal references keep their original roles.\n'
        'Unresolved original material names use xmaterial_<source hash>; legacy source_material aliases remain readable.\n\n'
        'Masters:\n' + ''.join(f'  {group}: {path}\n' for group, path in masters.items()) +
        '\nplacements/static_models.json: rigid source placements.\n'
        'placements/instanced_models.json: additional instanced foliage rest poses, when captured.\n'
        'placements/spline_models.json: deferred spline rows, never placed at their identity transform.\n'
        'placements/review_models.json: invalid or unsupported rigid transforms, with reasons.\n'
        'placements/dynamic_review.json: dynamic definitions for review, never promoted to static placements.\n'
        'placements/source and diagnostics/placements: unchanged source rows, reports and spline controls.\n'
        'prefabs/review: provisional/fallback geometry, available separately and not included in masters.\n\n'
        'The tools master contains traversal and other non-collision-role brush tools; inspect these separately.\n'
        'Terrain is a separate export. Instanced models preserve rest pose; runtime wind is not baked.\n'
        'Separate FX model placements remain unresolved and are not part of the verified placement count.\n'
        'Model meshes, gameplay scripts, sky, volumes, BO3 registration and compilation still need their own steps.\n'
        'World surfaces remain editable patches; collision remains editable brushes. No meshes are merged.\n'
        'Compatible indexed triangles become connected grids. Unpaired triangles retain explicit patch fallbacks; counts are in export_report.json.\n'
        'Spatial splitting does not lower engine counts. Use later optimization only if compilation requires it.\n')
    (output/'START_HERE.txt').write_text(start, encoding='utf-8')
    report['editable_workflow'] = dict(status=manifest['status'], profile='bo3_editable',
        report='metadata/editable_workflow.json', counts=counts, source_accounting_verified=True,
        placement_values_verified=True)
    # Placement files have separate verification semantics from brush/patch
    # geometry. Seal them as handoff dependencies, not verified brush hulls.
    embedded = report.setdefault('embedded_data', {})
    paths = [output/'metadata/editable_workflow.json', output/'START_HERE.txt']
    paths += [output/p for p in prefabs] + [output/p for p in masters.values()]
    paths += [p for p in (output/'placements').rglob('*') if p.is_file()]
    paths += [p for p in (capture/'placements').rglob('*') if p.is_file()]
    if additional_report:
        paths += [p for p in (capture/'additional_placements').rglob('*') if p.is_file()]
    for path in paths:
        relative = path.resolve().relative_to(output.resolve()).as_posix()
        embedded[relative] = inventory(path)
    save(report_path, report)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = publish(args.capture, args.output)
    print(json.dumps({key: result[key] for key in ('status', 'map_name', 'counts', 'source_accounting_verified')}))


if __name__ == '__main__':
    main()
