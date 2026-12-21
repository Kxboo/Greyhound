"""Check the installed Greyhound conversion bundle without a running game."""

# Support direct execution and the isolated packaged Python runtime.
import sys as _tool_sys
from pathlib import Path as _ToolPath
TOOLS_ROOT = next(p for p in _ToolPath(__file__).resolve().parents if (p / "tool_bootstrap.py").is_file())
_tool_sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap as _tool_bootstrap
_tool_bootstrap.activate(__file__)
REPO_ROOT = TOOLS_ROOT.parent
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys


def verify(bundle):
    bundle = Path(bundle).resolve()
    checks = []

    def check(name, operation):
        try:
            detail = operation()
            checks.append(dict(name=name, passed=True, detail=detail))
        except Exception as error:
            checks.append(dict(name=name, passed=False, error=str(error)))

    def integrity():
        manifest = json.loads((bundle / 'manifest.json').read_text())
        files = manifest['files']
        required = {'shared/runtime/export_brushes.py', 'shared/runtime/verify_runtime.py', 'shared/runtime/verify_saved_export.py', 'black_ops_3/reference/bo3_reference.json',
                    'black_ops_4/brushes/bo4_brush_export.py',
                    'black_ops_4/brushes/bo4_material_review.py',
                    'black_ops_4/brushes/bo4_inline_placements.py',
                    'black_ops_4/brushes/bo4_connected_surfaces.py',
                    'black_ops_4/brushes/bo4_connected_export.py',
                    'black_ops_4/brushes/bo4_connected_verifier.py',
                    'black_ops_4/materials/bo3_material_generator.py',
                    'black_ops_4/materials/bo4_material_source.py',
                    'black_ops_4/materials/bo4_model_material_source.py',
                    'black_ops_4/materials/bo3_port_materials.py',
                    'black_ops_4/materials/bo3_material_constants.py',
                    'black_ops_4/materials/bo3_constant_rules.json',
                    'black_ops_4/materials/bo3_material_profiles.json',
                    'black_ops_3/materials/bo3_gdt_catalogue.py',
                    'black_ops_4/placements/publish_bo4_editable_workflow.py',
                    'black_ops_4/placements/bo4_additional_placements.py',
                    'black_ops_4/placements/verify_bo4_static_placements.py',
                    'black_ops_4/decals/export_bo3.py',
                    'black_ops_4/capture/export_terrain.py',
                    'black_ops_4/capture/export_baked_terrain.py',
                    'black_ops_4/capture/build_bo4_terrain_cast.py',
                    'black_ops_4/decals/bo3_stock_template_v1.json',
                    'black_ops_4/brushes/bo4_brush_geometry.py', 'black_ops_4/brushes/verify_bo4_brush_geometry.py',
                    'black_ops_4/brushes/bo4_brush_visual_materials.py', 'shared/brushes/certified_brush_partition.py',
                    'cold_war/brushes/export_cw_radiant_brushes.py',
                    'cold_war/brushes/export_cw_model_collmaps.py',
                    'cold_war/brushes/cw_brush_reconstruction.py',
                    'cold_war/brushes/cw_collision_role_policy.py',
                    'cold_war/brushes/export_cw_render_surfaces.py', 'shared/brushes/render_surface_patches.py',
                    'shared/brushes/stock_material_metadata.py', 'shared/brushes/material_comparison_report.py',
                    'shared/brushes/cw_export_layout.py', 'shared/brushes/exact_geometry.py', 'shared/brushes/bo3_map_planes.py',
                    'cold_war/brushes/cw_export_layout_impl.py', 'cold_war/brushes/cw_material_comparison_report.py',
                    'cold_war/brushes/cw_exact_vertex_hull.py', 'cold_war/brushes/cw_brush_hull.py',
                    'cold_war/brushes/exact_cw_brush_halfspaces.py', 'cold_war/brushes/cw_canonical_map_planes.py',
                    'cold_war/terrain/bake.py', 'cold_war/terrain/run_composition.exe', 'cold_war/terrain/finalize.py'}
        if not required.issubset(files):
            raise ValueError('Manifest omits required tools: ' + ', '.join(sorted(required - files.keys())))
        for name, digest in files.items():
            path = (bundle / name).resolve()
            if not path.is_relative_to(bundle) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('Missing or changed packaged file: ' + name)
        return dict(files=len(files), version=manifest['version'])

    check('converter_integrity', integrity)
    for name in ('numpy', 'scipy', 'PIL'):
        check(name, lambda name=name: importlib.import_module(name).__version__)
    for name in ('exact_geometry', 'bo3_map_planes', 'cw_export_layout_impl', 'cw_material_comparison_report',
                 'cw_export_layout', 'material_comparison_report', 'cw_exact_vertex_hull', 'cw_brush_hull',
                 'exact_cw_brush_halfspaces', 'cw_canonical_map_planes', 'cw_brush_reconstruction', 'cw_collision_role_policy', 'stock_material_metadata', 'export_cw_render_surfaces', 'export_cw_radiant_brushes', 'export_cw_model_collmaps',
                 'export_cw_bo3_trigger_entities', 'export_cw_bo3_navigation', 'export_cw_navigation_tools', 'export_cw_volume_connections', 'bo4_brush_export',
                 'certified_brush_partition', 'bo4_brush_geometry', 'verify_bo4_brush_geometry', 'bo4_brush_visual_materials',
                 'bo4_inline_placements', 'bo4_connected_surfaces', 'bo4_connected_export', 'bo4_connected_verifier',
                 'bo3_material_generator', 'bo4_material_source', 'bo3_gdt_catalogue',
                 'bo4_model_material_source', 'bo3_port_materials', 'bo3_material_constants',
                 'decode_cw_float_collision_triangles', 'decode_bo4_model_collision', 'publish_bo4_editable_workflow', 'bo4_additional_placements'):
        check(name, lambda name=name: str(importlib.import_module(name).__file__))

    def catalogue():
        data = json.loads((TOOLS_ROOT / 'black_ops_3/reference/bo3_reference.json').read_text())
        names = {material['name'] for material in data['materials']}
        required = {'clip', 'mantle_on', 'mantle_over', 'ladder', 'mount', 'volume', 'nodraw_notsolid'}
        if not required.issubset(names):
            raise ValueError('BO3 catalogue missing: ' + ', '.join(sorted(required - names)))
        return dict(materials=len(names))

    check('bo3_material_catalogue', catalogue)

    def material_profiles():
        data = json.loads((TOOLS_ROOT / 'black_ops_4/materials/bo3_material_profiles.json').read_text(encoding='utf-8'))
        profiles = data['profiles']
        if not profiles or len({p['id'] for p in profiles}) != len(profiles):
            raise ValueError('Material profiles are missing or ambiguous')
        for profile in profiles:
            if not profile.get('evidence') or not profile.get('source_match') or not profile.get('target'):
                raise ValueError('Material profile lacks source or target evidence: ' + profile['id'])
        return dict(version=data.get('version'), profiles=len(profiles))

    check('bo3_material_generator_profiles', material_profiles)
    # These are the entry points actually launched by the native terrain exporter.
    for helper in ('shared/capture/organize_export.py', 'shared/capture/finalize_research_capture.py',
                   'black_ops_4/decals/export_bo3.py',
                   'black_ops_4/capture/export_terrain.py',
                    'black_ops_4/capture/export_baked_terrain.py',
                   'black_ops_4/materials/bo3_material_generator.py',
                   'black_ops_4/materials/bo3_port_materials.py',
                   'cold_war/terrain/bake.py', 'cold_war/terrain/finalize.py'):
        def help_check(helper=helper):
            path = bundle / helper
            # Isolated Python ignores PYTHONDONTWRITEBYTECODE. Avoid creating
            # bytecode for the whole scientific runtime during a read-only check.
            result = subprocess.run([sys.executable, '-B', '-I', str(path), '--help'],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise ValueError(result.stderr.strip() or result.stdout.strip())
            return str(path)
        check(helper, help_check)
    return dict(schema='greyhound-runtime-check-v1',
                status='passed' if all(row['passed'] for row in checks) else 'failed',
                bundle=str(bundle), python=sys.executable, checks=checks,
                scope='Installed files, imports, catalogue and helper entry points. Live capture and BO3 compilation are not exercised.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = verify(TOOLS_ROOT)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
