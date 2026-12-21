"""Brush + collision step (Greyhound's own Radiant brush export and clip-map decoder).

1. `assets export --type rawfile --name cw_pool_018_clip_map_headers --cw-radiant-brushes ...` captures the clip map.
2. The reference / volume / trigger brush prefabs are turned into hull meshes for the viewer.
3. Greyhound's cross-map clip-mesh decoder (tools/cold_war/brushes) gives the collision mesh candidates, which are
   combined with the captured collision instances.
4. Kept: the small .map prefabs (BO3 can import them) and the viewer meshes. The 100+ MB of diagnostics and per-model
   collision prefabs are deleted.
"""
import itertools
import json
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path

import numpy as np

from . import gh
from .common import BRUSH_TOOLS, PY

PL = re.compile(r'\(\s*([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s*\)\s*\(\s*([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s*\)\s*\(\s*([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s*\)')


def parse_brushes(text):
    cur, out = [], []
    for ln in text.splitlines():
        m = PL.match(ln.strip())
        if m:
            cur.append([float(v) for v in m.groups()])
        else:
            if len(cur) >= 4:
                out.append(cur)
            cur = []
    if len(cur) >= 4:
        out.append(cur)
    return out


_TRIPLES = {}


def _triples(n):
    r = _TRIPLES.get(n)
    if r is None:
        r = _TRIPLES[n] = np.array(list(itertools.combinations(range(n), 3)), dtype=np.int64)
    return r


def hull(planes):
    """Convex hull of a brush from its planes: every plane triple's intersection, kept if it lies inside all planes (vectorised)."""
    g = np.asarray(planes, float).reshape(-1, 3, 3)
    n = np.cross(g[:, 1] - g[:, 0], g[:, 2] - g[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-9
    if ok.sum() < 4:
        return None
    N = n[ok] / ln[ok, None]
    D = np.einsum('ij,ij->i', N, g[ok, 0])
    T = _triples(len(N))
    A = N[T]
    det = np.linalg.det(A)
    good = np.abs(det) > 1e-9
    if not good.any():
        return None
    T, A = T[good], A[good]
    V = np.linalg.solve(A, D[T][..., None])[..., 0]
    c = V.mean(0)
    sc = N @ c - D
    sgn = np.where(np.abs(sc) > 1e-6, np.sign(sc), 1.0)
    s = (V @ N.T - D) * sgn
    V = V[(s >= -1e-3).all(axis=1)]
    if len(V) < 4:
        return None
    G = np.unique(np.round(V, 3), axis=0)
    tris = []
    for i in range(len(N)):
        idx = np.nonzero(np.abs(G @ N[i] - D[i]) < 1e-2)[0]
        if len(idx) < 3:
            continue
        pts = G[idx]
        cc = pts.mean(0)
        u = pts[0] - cc
        u /= np.linalg.norm(u) or 1
        w = np.cross(N[i], u)
        ang = np.arctan2((pts - cc) @ w, (pts - cc) @ u)
        o = idx[np.argsort(ang)]
        for k in range(1, len(o) - 1):
            tris.append([o[0], o[k], o[k + 1]])
    return G, np.array(tris, np.uint32)


def build_brush_layers(brush_dir, map_name, viewer):
    out = {}
    for key, f in (('reference', 'nonblocking_reference'), ('volumes', 'volumes'), ('triggers', 'triggers')):
        path = brush_dir / f'{map_name}_{f}.map'
        bs = parse_brushes(path.read_text(errors='ignore')) if path.exists() else []
        P, I, base, n = [], [], 0, 0
        for b in bs:
            h = hull(b)
            if not h:
                continue
            v, t = h
            P.append(v)
            I.append(t + base)
            base += len(v)
            n += 1
        pos = np.concatenate(P).astype('<f4') if P else np.zeros((0, 3), '<f4')
        idx = np.concatenate(I).astype('<u4').ravel() if I else np.zeros(0, '<u4')
        (viewer / f'brush_{key}.bin').write_bytes(struct.pack('<4sII', b'PWG1', len(pos), len(idx)) + pos.tobytes() + idx.tobytes())
        out[key] = dict(brushes=len(bs), drawn=n, tris=len(idx) // 3)
    (viewer / 'brushes.json').write_text(json.dumps(out))
    return out


def build_collision(clip_obj, diag, report, viewer):
    models, cur, verts, faces, off = {}, None, [], [], 0

    def flush():
        if cur is not None and faces:
            f = np.array(faces) - off - 1
            models[cur] = (np.array(verts, 'f4'), f.astype('u4'))
    with open(clip_obj) as fh:
        for ln in fh:
            if ln.startswith('o '):
                flush()
                m = re.match(r'o mesh_(\d+)_', ln.strip())
                cur = int(m.group(1)) if m else None
                off += len(verts)
                verts, faces = [], []
            elif ln.startswith('v '):
                verts.append([float(x) for x in ln.split()[1:4]])
            elif ln.startswith('f '):
                faces.append([int(x.split('/')[0]) for x in ln.split()[1:4]])
    flush()
    order = sorted(models)
    slot = {m: i for i, m in enumerate(order)}
    blob, meta = bytearray(), []
    for m in order:
        v, f = models[m]
        meta.append(dict(model=m, nv=len(v), ni=int(f.size), off=len(blob)))
        blob += v.astype('<f4').tobytes() + f.astype('<u4').ravel().tobytes()
    (viewer / 'collision_models.bin').write_bytes(bytes(blob))
    (viewer / 'collision_models.json').write_text(json.dumps(meta))
    d = json.loads(Path(diag).read_text())
    rows, skipped = [], 0
    for i in d['instances']:
        mi = i['model_index']
        if mi not in slot:
            skipped += 1
            continue
        s = i.get('uniform_scale', 1.0) or 1.0
        rows.append([slot[mi]] + i['position'] + i['quaternion_xyzw'] + [s])
    np.array(rows, '<f4').tofile(viewer / 'collision_instances.bin')
    names = {}
    try:
        rep = json.loads(Path(report).read_text())
        for x in rep['mesh']['models']:
            names[x['index']] = x.get('label') or x.get('name') or ''
    except Exception:
        pass
    (viewer / 'collision_names.json').write_text(json.dumps(names))
    return dict(collision_models=len(order), collision_instances=len(rows), collision_instances_without_mesh=skipped)


def find_diag(work):
    """Where Greyhound put the clip-map capture: brushes/cw_map_*/diagnostics (Radiant mode) or xrawfiles/cw_pool_018_* (plain capture)."""
    for pat in ('black_ops_cw/brushes/cw_map_*/diagnostics', 'black_ops_cw/xrawfiles/cw_pool_018_*'):
        hits = sorted(Path(work).glob(pat))
        for h in reversed(hits):
            if (h / 'collision_world_instances.json').exists() and (h / 'clip_map_models.json').exists():
                return h
    return None


def run(ctx):
    """Lean by default: capture the clip map (about 30 s) and decode only the collision meshes (about 1 min).

    Greyhound's Radiant brush conversion (reference / volume / trigger prefab .map files) is skipped: on a big map it took
    over 10 minutes of the 12 the step used, and it is not needed for collision. Pass option radiant_brushes=True to get it.
    """
    c = ctx.cache
    deep = bool(ctx.opts.get('radiant_brushes'))
    work = c.work / 'brush_capture'
    ctx.progress(0, 3, 'Capturing the clip map (collision)...' if not deep else 'Capturing brushes and collision (Radiant conversion: big maps take 10+ minutes)...')
    import threading
    res = {}
    flags = ['--cw-map-data', '--cw-float-triangles', '--cw-model-triangles'] + (['--cw-radiant-brushes'] if deep else [])

    def capture():
        res['r'] = gh.rawfile_capture('cw_pool_018_clip_map_headers', flags, work)
    th = threading.Thread(target=capture, daemon=True)
    t_cap = time.time()
    th.start()
    while th.is_alive():
        th.join(4)
        if th.is_alive():
            stage = ''
            for f in work.glob('black_ops_cw/brushes/cw_map_*/diagnostics/radiant_progress.json'):
                try:
                    j = json.loads(f.read_text())
                    stage = f" - Greyhound: {j.get('stage', '')} {j.get('percent', '')}%"
                except Exception:
                    pass
            ctx.progress(0, 3, f'Capturing the clip map ({int(time.time() - t_cap)} s so far){stage}')
    code, out, err = res['r']
    ctx.log(f'clip map capture finished (exit {code}) in {time.time() - t_cap:.0f}s')
    diag = find_diag(work)
    if diag is None:
        raise RuntimeError(f'clip map capture failed (Greyhound exit {code}) and wrote no collision data; is the game on this map and finished loading? ' + ((err or out) or '')[-200:])
    if code not in (0, None):
        ctx.log('Greyhound reported exit %s but the collision data was written, continuing' % code)
    c.viewer.mkdir(parents=True, exist_ok=True)
    coll = c.work / 'collision'
    ctx.progress(1, 3, 'Decoding collision meshes...')
    t0 = time.time()
    if deep:
        script = BRUSH_TOOLS / 'export_cross_map_cw_geometry.py'
        cmd = [PY, str(script), str(diag), '--output-dir', str(coll)]
    else:
        cmd = [PY, str(Path(__file__).resolve().parent.parent / 'clip_mesh_only.py'), str(diag), '--output-dir', str(coll)]
    dec = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(BRUSH_TOOLS), text=True, errors='replace')
    bdir = diag.parent if deep else diag
    layers = build_brush_layers(bdir, bdir.name, c.viewer)   # no .map files in lean mode: empty layers
    if deep:
        ctx.log(f'brush hull meshes built: {layers}')
    out_text = dec.communicate()[0]
    ctx.log(f'collision decoder finished (exit {dec.returncode}) after {time.time() - t0:.1f}s' + (': ' + out_text[-300:] if dec.returncode else ''))
    counts = dict(brush_layers=layers, brush_layers_skipped=not deep)
    if (coll / 'clip-mesh-candidates.obj').exists():
        t1 = time.time()
        counts.update(build_collision(coll / 'clip-mesh-candidates.obj', diag / 'collision_world_instances.json', coll / 'export-report.json', c.viewer))
        ctx.log(f'collision meshes packed in {time.time() - t1:.1f}s')
    else:
        raise RuntimeError('collision decode produced no mesh: ' + out_text[-300:])
    if deep:
        keep = c.source / 'brushes'
        keep.mkdir(parents=True, exist_ok=True)
        for f in bdir.glob('*.map'):
            shutil.copy2(f, keep / f.name)
        if (bdir / 'README.txt').exists():
            shutil.copy2(bdir / 'README.txt', keep / 'README.txt')
    return counts
