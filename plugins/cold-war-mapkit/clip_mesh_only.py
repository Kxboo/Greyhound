"""Collision meshes only: Greyhound's cross-map clip decoder minus the brush-hull and float-triangle branches mapkit never uses.

Usage: clip_mesh_only.py <capture folder> --output-dir <dir>
Writes clip-mesh-candidates.obj and export-report.json (the same files mapkit read from the full decoder).
The full decoder spends about two thirds of its time on the two unused branches and then raises if any brush hull is
incomplete, so a lean run is both faster and does not fail for reasons that do not matter here.
"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent   # the bundled runtime's ._pth does not add the script folder to sys.path
for _p in (_HERE / 'vendor', _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import argparse  # noqa: E402
import json  # noqa: E402

from mapkit_core.common import BRUSH_TOOLS  # noqa: E402  (CW_BRUSH_TOOLS, else <Greyhound>\tools\cold_war\brushes)

sys.path.insert(0, str(BRUSH_TOOLS))
import export_cross_map_cw_geometry as g  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('capture', type=Path)
    ap.add_argument('--output-dir', type=Path, required=True)
    a = ap.parse_args()
    a.output_dir.mkdir(parents=True, exist_ok=True)
    models = json.loads((a.capture / 'clip_map_models.json').read_text(encoding='utf-8'))['models']
    path, reports, nv, nf = g.write_mesh_obj(a.capture, models, a.output_dir)
    decoded = [x for x in reports if x['status'] == 'decoded']
    (a.output_dir / 'export-report.json').write_text(json.dumps(dict(
        source=str(a.capture), mesh=dict(models_total=len(models), models_decoded=len(decoded), vertices=nv, triangle_candidates=nf,
                                         obj=str(path), models=reports))), encoding='utf-8')
    print(json.dumps(dict(mesh_decoded=len(decoded), models=len(models), vertices=nv, triangles=nf)))


if __name__ == '__main__':
    main()
