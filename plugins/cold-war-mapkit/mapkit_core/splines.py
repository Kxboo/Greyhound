"""Spline step: deform the most detailed LOD (game LOD0) of the source model along the captured spline, no baking.

Cold War deforms spline models on the GPU from two captured buffers (spline instances and segments). The viewer only
needs the shape, so this takes the most detailed LOD (the game's LOD0) of the source model Greyhound exports once per spline *model* (not once per spline
instance), applies the same deformation maths in numpy and merges the result into one mesh. BO3 has no spline
deformation, which is why Greyhound can also bake every instance into its own CAST folder; that slower route is kept
as a fallback (splines_bake.py) and is only used if the captured buffers cannot be read.

Check against the game: every spline placement carries the world bounds the game computed for it. The step compares
the deformed result with them and records the median error in the manifest.
"""
import json
import shutil
import struct

import numpy as np

from . import gh, models, splines_bake
from .splinedeform import Splines


def _capture(ctx):
    c = ctx.cache
    cap = c.work / 'spl_capture'
    gh.rawfile_capture('cw_pool_01B_gfx_map_headers', ['--cw-splines', '--cw-map-data', '--cw-skip-placements',
                                                      '--cw-skip-entities', '--cw-skip-collision'], cap)
    found = sorted(cap.glob('black_ops_cw/xrawfiles/cw_pool_01B_*/splines/instances.bin'))
    if not found:
        raise RuntimeError('spline capture produced no instances.bin')
    folder = found[-1].parent.parent
    out = c.source / 'splines'
    out.mkdir(parents=True, exist_ok=True)
    for f in ('splines/instances.bin', 'splines/segments.bin', 'splined_models.json'):
        src = folder / f
        if not src.exists():
            raise RuntimeError('spline capture is missing ' + f)
        shutil.copy2(src, out / src.name)
    return out


def run(ctx):
    c = ctx.cache
    src = c.source / 'spline_models.json'
    rows = json.loads(src.read_text()) if src.exists() else []
    if not rows:
        return dict(splines=0, note='this map has no splines')
    rows = [r for r in rows if isinstance(r.get('SplineInstanceIndex'), int) and r.get('SourceName')]
    try:
        ctx.progress(0, 1, 'Capturing spline data...')
        out = _capture(ctx)
        sp = Splines((out / 'instances.bin').read_bytes(), (out / 'segments.bin').read_bytes())
        names = sorted({r['SourceName'] for r in rows})
        ctx.progress(0, 1, f'Exporting {len(names)} spline source models (once each, no textures)...')
        cat, failed = models.export_and_convert(ctx, names, label='spline source models')
        meshes = c.viewer / 'meshes'
        cache_mesh, P, I, base, ok, bad, err = {}, [], [], 0, 0, 0, []
        spline_names = []
        index_rows, idx_total = [], 0   # per spline: where its triangles are in splines.bin and its world bounds (lets viewers cull per spline)
        for k, r in enumerate(rows):
            key = models.folder_key(r['SourceName'])
            m = cache_mesh.get(key)
            if m is None:
                f = meshes / (key + '.bin')
                if not f.exists():
                    bad += 1
                    continue
                b = f.read_bytes()
                _, nv, ni = struct.unpack_from('<4sII', b)
                m = cache_mesh[key] = (np.frombuffer(b, '<f4', nv * 3, 12).reshape(-1, 3).astype(float), np.frombuffer(b, '<u4', ni, 12 + nv * 12))
            pos0, idx0 = m
            try:
                p = sp.deform(pos0, r['SplineInstanceIndex'])
            except Exception:
                bad += 1
                continue
            lo, hi = r.get('BoundsMin'), r.get('BoundsMax')
            if lo and hi and len(p):
                # The game's stored bounds are the deformed corners of the model's undeformed bounding box (of its most detailed LOD),
                # not of its deformed vertices, so compare like with like. (Comparing vertices read as a 10 unit 'error' on rock models
                # whose shape does not fill its box; it is not one.)
                lo_, hi_ = pos0.min(0), pos0.max(0)
                corners = np.array([[x, y, z] for x in (lo_[0], hi_[0]) for y in (lo_[1], hi_[1]) for z in (lo_[2], hi_[2])])
                pc = sp.deform(corners, r['SplineInstanceIndex'])
                e = np.abs(np.r_[pc.min(0) - [lo['X'], lo['Y'], lo['Z']], pc.max(0) - [hi['X'], hi['Y'], hi['Z']]])
                err.append(float(np.median(e)))
            spline_names.append(r['SourceName'].replace('splm/', ''))
            index_rows.append((idx_total, len(idx0), *p.min(0), *p.max(0)))
            idx_total += len(idx0)
            P.append(p.astype('<f4'))
            I.append(idx0 + base)
            base += len(p)
            ok += 1
        if not ok:
            raise RuntimeError('no spline instance could be deformed')
        sp_pos = np.concatenate(P)
        sp_idx = np.concatenate(I).astype('<u4')
        c.viewer.mkdir(parents=True, exist_ok=True)
        (c.viewer / 'splines.bin').write_bytes(struct.pack('<4sII', b'PWG1', len(sp_pos), len(sp_idx)) + sp_pos.tobytes() + sp_idx.tobytes())
        (c.viewer / 'splines_info.json').write_text(json.dumps(spline_names))
        rec = np.zeros(len(index_rows), dtype=[('first', '<u4'), ('count', '<u4'), ('b', '<f4', 6)])
        for k, row in enumerate(index_rows):
            rec[k] = (row[0], row[1], row[2:8])
        (c.viewer / 'splines_index.bin').write_bytes(struct.pack('<I', len(rec)) + rec.tobytes())
        return dict(splines=len(rows), merged=ok, spline_failed=bad, spline_source_models=len(names), spline_tris=int(len(sp_idx) // 3),
                    spline_method='deformed in numpy from the most detailed LOD of the source model (no bake)',
                    spline_bounds_median_error=round(float(np.median(err)), 2) if err else None)
    except Exception as e:   # buffers unreadable: fall back to Greyhound's slower per-instance bake
        info = splines_bake.run(ctx)
        info['spline_method'] = 'Greyhound bake (fallback: ' + str(e)[:120] + ')'
        return info
