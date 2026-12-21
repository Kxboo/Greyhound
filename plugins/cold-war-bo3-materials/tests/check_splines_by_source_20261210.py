r"""(2026-12-10) Splines grouped BY SOURCE MODEL, NEARBY (the new default; the user: "why is it combining models for other models from differing
splines"). A piece holds the placements of ONE source model in one area; two kinds of spline in the same spot are two models.
Here: fake bent splines (a cable and a kerb side by side, the same cable far away, a huge cable past 60,000 vertices) ->
no model mixes two sources, near placements of one source share a model, far ones do not, every triangle is written once,
the points are the same as the merged pieces, names fit the linker's 63 characters, the three modes switch by the Advanced option,
and shapes read before 12-10 (no source per placement) fall back to merged pieces, said loudly.
    <Greyhound>\tools\runtime\python.exe -I tests\check_splines_by_source_20261210.py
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


LONG = 'splm/p9_a_very_long_source_model_name_for_a_power_cable_that_goes_on_and_on_01'
places = [  # (shape, source model)
    (strip(10, 1000.3, -2000.7, 0), LONG),                       # cable A, here
    (strip(12, 1010.0, -1990.0, 1), 'splm/p9_kerb_concrete_01'),  # kerb, same spot
    (strip(8, 960.0, -1950.0, 0), LONG),                         # cable B, near A (same 1,024 cell)
    (strip(40, -15000.6, 3000.2, 0), LONG),                      # cable C, far away
    (strip(31000, 100.0, 100.0, 0), 'splm/p9_cable_huge'),       # past 60,000 vertices
]
P, N, T, C, F, M, O, base = [], [], [], [], [], [], [], 0
for k, ((pos, tri, mat), _src) in enumerate(places):
    P.append(pos); N.append(np.tile([0, 0, 1], (len(pos), 1)).astype(np.float32)); T.append(np.zeros((len(pos), 2), np.float32))
    C.append(np.full((len(pos), 4), 255, np.uint8)); F.append(tri + base); M.append(np.full(len(tri), mat, np.int32)); O.append(np.full(len(tri), k, np.int32))
    base += len(pos)
tri = np.concatenate(F).astype('<u4')
arrays = dict(pos=np.concatenate(P), nrm=np.concatenate(N), uv=np.concatenate(T), col=np.concatenate(C), tri=tri, tri_mat=np.concatenate(M),
              tri_bm=np.zeros(len(tri), np.int32), owner=np.concatenate(O))
arrays.update(S.placement_sources([s for _, s in places]))
info = dict(materials=['mc/test_cable', 'mc/test_concrete'])
tmp = Path(tempfile.mkdtemp(prefix='cw_splines_src_'))
said = []
try:
    rows, how = S.write_by_source(arrays, info, tmp / 'models', 'zm_moscow_splines', say=said.append)
    names = [r['model'] for r in rows]

    def tris_of(r):
        t = (tmp / 'models' / r['model'] / ('%s_LOD0.xmodel_export' % r['model'])).read_text(encoding='utf8')
        v = np.array([[float(x) for x in m] for m in re.findall(r'OFFSET ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)', t)])
        return v
    src_tri = arrays['place_src'][arrays['owner']]
    check('every model holds ONE source model', all(r.get('source_model') for r in rows))
    by = {}
    for r in rows:
        by.setdefault(r['source_model'], []).append(r)
    check('the kerb is its own model, apart from the cable beside it', len(by.get('splm/p9_kerb_concrete_01', [])) == 1, names)
    near = [r for r in by[LONG] if r['bounds'][0][0] < 1100 and r['bounds'][1][0] > 900]
    check('two near placements of one source share a model (A + B)', len(near) == 1 and near[0]['triangles'] == 20 + 16, [(r['model'], r['triangles']) for r in by[LONG]])
    check('the far placement of the same source is another model', len(by[LONG]) == 2, [(r['model'], r['triangles']) for r in by[LONG]])
    check('the huge one is cut into pieces (60,000 vertices)', len(by.get('splm/p9_cable_huge', [])) >= 2)
    check('every triangle is written once', sum(r['triangles'] for r in rows) == len(tri), (sum(r['triangles'] for r in rows), len(tri)))
    check('names fit the linker (63 characters)', all(len(n) <= 63 for n in names), max(names, key=len))
    check('names say the source model', any('p9_kerb_concrete_01' in n for n in names), names)
    check('no two models share a name', len(set(names)) == len(names))
    mine = np.concatenate([tris_of(r) for r in rows])
    ref_rows, _ = W.write_models(arrays, info, tmp / 'merged', 'zm_moscow_splines', say=lambda *a: None, kind='splines')
    ref = np.concatenate([np.array([[float(x) for x in m] for m in re.findall(r'OFFSET ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)',
                          (tmp / 'merged' / r['model'] / ('%s_LOD0.xmodel_export' % r['model'])).read_text(encoding='utf8'))]) for r in ref_rows])
    a, b = np.unique(np.round(mine, 3), axis=0), np.unique(np.round(ref, 3), axis=0)
    check('the same points in the world as the merged pieces', a.shape == b.shape and np.allclose(a, b, atol=2e-3), (a.shape, b.shape))
    check('said in the log', any('BY SOURCE MODEL' in x for x in said), said)
    p = W.prefab(tmp / 'set', 'zm_moscow_splines', rows, kind='splines')
    txt = p.read_text(encoding='utf8')
    check('the prefab places every model', all(n in txt for n in names))

    for v, want in (('', 'source'), ('cell', 'cell'), ('1', 'placement')):
        os.environ['CWBO3_SPLINES_PER_PLACEMENT'] = v
        check('option %r -> %s' % (v, want), S.grouping() == want, S.grouping())
    os.environ['CWBO3_SPLINES_PER_PLACEMENT'] = ''
    old = {k: v for k, v in arrays.items() if k not in ('place_src', 'src_names')}
    said.clear()
    rows2, _ = S.write_grouped(old, info, tmp / 'old', 'zm_moscow_splines', say=said.append)
    check('shapes read before 12-10: merged by area, said loudly', any(x.startswith('!!') for x in said) and all('_splines_' in r['model'] for r in rows2), said)
    os.environ['CWBO3_SPLINES_PER_PLACEMENT'] = 'cell'
    said.clear()
    rows3, _ = S.write_grouped(arrays, info, tmp / 'cell', 'zm_moscow_splines', say=said.append)
    check('"cell" still merges by area', all('_splines_' in r['model'] for r in rows3) and not said, said)
finally:
    os.environ.pop('CWBO3_SPLINES_PER_PLACEMENT', None)
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
