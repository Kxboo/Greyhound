"""Spline step: capture the spline inputs, let Greyhound bake the deformed models, merge them into one viewer mesh.

Per-spline CAST folders are converted and deleted immediately; only <cache>/viewer/splines.bin (all splines merged,
placed at their positions) and the small splined_models.json stay.
"""
import json
import shutil
import struct
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from . import gh
from .models import convert_dir


def run(ctx):
    c = ctx.cache
    src = c.source / 'spline_models.json'
    if not src.exists():
        return dict(splines=0, note='placements step produced no spline_models.json')
    placements = json.loads(src.read_text())
    if not placements:
        return dict(splines=0, note='this map has no baked splines')
    ctx.progress(0, 1, 'Capturing spline inputs...')
    cap = c.work / 'spl_capture'
    gh.rawfile_capture('cw_pool_01B_gfx_map_headers', ['--cw-splines', '--cw-map-data', '--cw-skip-placements',
                                                      '--cw-skip-entities', '--cw-skip-collision'], cap)
    found = sorted(cap.glob('black_ops_cw/xrawfiles/cw_pool_01B_*/splined_models.json'))
    if not found:
        raise RuntimeError('spline capture produced no splined_models.json')
    ctrl = c.source / 'splined_models.json'
    shutil.copy2(found[-1], ctrl)
    ctx.progress(0, 1, f'Baking {len(placements)} spline models (about a minute)...')
    bake = c.work / 'spl_bake'
    code, out, err = gh.run(['assets', 'export-splines', '--placements', src, '--spline-controls', ctrl, '--output', bake,
                             '--model-format', 'cast', '--no-model-images', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=3600)
    baked = json.loads((bake / 'placements.json').read_text()) if (bake / 'placements.json').exists() else []
    if not baked:
        raise RuntimeError('Greyhound baked no splines: ' + (err or out)[-300:])
    tmp = c.work / 'spl_meshes'
    tmp.mkdir(parents=True, exist_ok=True)
    dirs = [d for d in bake.iterdir() if d.is_dir() and d.name.startswith('splm_')]
    ctx.progress(0, len(dirs), 'Converting baked splines...')
    with Pool(6) as pool:
        for _ in pool.imap_unordered(convert_dir, [(d, tmp) for d in dirs], chunksize=8):
            pass
    P, I, base, used, tris = [], [], 0, 0, 0
    for r in baked:
        f = tmp / (r['Name'] + '.bin')
        if not f.exists():
            continue
        b = f.read_bytes()
        _, nv, ni = struct.unpack_from('<4sII', b)
        pos = np.frombuffer(b, '<f4', nv * 3, 12).reshape(-1, 3) + np.array([r['Position']['X'], r['Position']['Y'], r['Position']['Z']], 'f4')
        idx = np.frombuffer(b, '<u4', ni, 12 + nv * 12) + base
        P.append(pos)
        I.append(idx)
        base += nv
        used += 1
        tris += ni // 3
    sp = np.concatenate(P).astype('<f4') if P else np.zeros((0, 3), '<f4')
    si = np.concatenate(I).astype('<u4') if I else np.zeros(0, '<u4')
    c.viewer.mkdir(parents=True, exist_ok=True)
    (c.viewer / 'splines.bin').write_bytes(struct.pack('<4sII', b'PWG1', len(sp), len(si)) + sp.tobytes() + si.tobytes())
    return dict(splines=len(baked), merged=used, spline_tris=int(tris))
