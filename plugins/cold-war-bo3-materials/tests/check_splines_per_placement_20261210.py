r"""(2026-12-10) Advanced options > Models > Splines: "One model per placement" (the user: for people who want to edit them in Radiant).

Each bent placement becomes one model around the centre of its bounds (whole units) and the splines prefab places it there; a placement past the
piece limits is cut like the world. Here: fake bent splines (3 placements, one of them past 60,000 vertices) written both ways ->
every triangle is in the same place in the world, one model per small placement, the big one cut, origins in the prefab.
    <Greyhound>\tools\runtime\python.exe -I tests\check_splines_per_placement_20261210.py
"""
import os
os.environ['CWBO3_DIRECT_BIN'] = '0'          # (2026-12-16) this test reads the pieces' text: the text route (xmodel_bin's own test checks the binary)
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import splines as S, world as W          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def strip(n_quads, x0, y0, mat):
    xs = np.arange(n_quads + 1, dtype=np.float32) * 4.0
    pos = np.concatenate([np.stack([x0 + xs, np.full_like(xs, y0), np.full_like(xs, 10.25)], 1),
                          np.stack([x0 + xs, np.full_like(xs, y0 + 2.5), np.full_like(xs, 10.25)], 1)])
    n = n_quads + 1
    tri = []
    for i in range(n_quads):
        tri += [(i, i + 1, n + i), (i + 1, n + i + 1, n + i)]
    return pos, np.asarray(tri), mat


rng = [(strip(10, 1000.3, -2000.7, 0)), (strip(40, -15000.6, 3000.2, 1)), (strip(31000, 100.0, 100.0, 0))]
P, N, T, C, F, M, O, base = [], [], [], [], [], [], [], 0
for k, (pos, tri, mat) in enumerate(rng):
    P.append(pos); N.append(np.tile([0, 0, 1], (len(pos), 1)).astype(np.float32)); T.append(np.zeros((len(pos), 2), np.float32))
    C.append(np.full((len(pos), 4), 255, np.uint8)); F.append(tri + base); M.append(np.full(len(tri), mat, np.int32)); O.append(np.full(len(tri), k, np.int32))
    base += len(pos)
tri = np.concatenate(F).astype('<u4')
arrays = dict(pos=np.concatenate(P), nrm=np.concatenate(N), uv=np.concatenate(T), col=np.concatenate(C), tri=tri, tri_mat=np.concatenate(M),
              tri_bm=np.zeros(len(tri), np.int32), owner=np.concatenate(O))
info = dict(materials=['mc/test_cable', 'mc/test_pipe'])
tmp = Path(tempfile.mkdtemp(prefix='cw_splines_pp_'))
try:
    rows, how = S.write_per_placement(arrays, info, tmp / 'models', 'mp_t_splines', say=lambda *a: None)
    names = [r['model'] for r in rows]
    check('the two small placements are one model each', 'mp_t_spline_00000' in names and 'mp_t_spline_00001' in names, names[:6])
    check('the placement past 60,000 vertices is cut into pieces', sum(1 for n in names if n.startswith('mp_t_spline_00002_')) >= 2, names)
    check('every triangle is written once', sum(r['triangles'] for r in rows) == len(tri))
    check('origins are whole units', all(float(v).is_integer() for r in rows for v in r['origin']))

    def world_pts(r):
        t = (tmp / 'models' / r['model'] / ('%s_LOD0.xmodel_export' % r['model'])).read_text(encoding='utf8')
        v = np.array([[float(x) for x in m] for m in re.findall(r'OFFSET ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)', t)])
        return v + np.asarray(r['origin']) if len(v) else v
    mine = np.concatenate([world_pts(r) for r in rows])
    ref_rows, _ = W.write_models(arrays, info, tmp / 'merged', 'mp_t_splines', say=lambda *a: None, kind='splines')
    ref = np.concatenate([world_pts(dict(r, origin=[0, 0, 0])) | 0 if False else (lambda rr: (lambda t: np.array([[float(x) for x in m] for m in re.findall(r'OFFSET ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)', t)]))(
        (tmp / 'merged' / rr['model'] / ('%s_LOD0.xmodel_export' % rr['model'])).read_text(encoding='utf8')))(r) for r in ref_rows])
    a = np.unique(np.round(mine, 3), axis=0)
    b = np.unique(np.round(ref, 3), axis=0)
    check('the same points in the world as the merged pieces (to 0.001 units)', a.shape == b.shape and np.allclose(a, b, atol=2e-3), (a.shape, b.shape))
    out = tmp / 'set'
    p = W.prefab(out, 'mp_t_splines', rows, kind='splines')
    txt = p.read_text(encoding='utf8')
    r0 = next(r for r in rows if r['model'] == 'mp_t_spline_00000')
    check('the prefab places each model at its own origin', '"origin" "%s"' % ' '.join('%.0f' % v for v in r0['origin']) in txt, txt[:400])
    os.environ.pop('CWBO3_SPLINES_PER_PLACEMENT', None)
    check('off by default', not S.per_placement())
    os.environ['CWBO3_SPLINES_PER_PLACEMENT'] = '1'
    check('on with the Advanced option', S.per_placement())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
