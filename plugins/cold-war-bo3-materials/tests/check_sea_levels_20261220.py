"""(2026-12-20, Hijacked's striped sea) sea.fit_levels: a sea model keeps only the levels Black Ops 3 draws cleanly (no triangle edge longer than
max(1,024, 10 % of its distance from the play area), at most 60,000 vertices); a model with none has its level cut on a graded grid: same area,
same winding, no T-junctions, attributes interpolated. The GDT entry follows (level lines, BulletCollisionLOD), its line endings kept.
Run: python tests/check_sea_levels_20261220.py  -> 'N ok, 0 bad'"""
import math
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import sea, siege, xmodel_bin          # noqa: E402

ok = bad = 0


def check(cond, what):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print('BAD', what)


def level(pos, tri, col=(255, 0, 0, 255)):
    pos = np.asarray(pos, float)
    arrays = dict(pos=pos, nrm=np.tile([0.0, 0.0, 1.0], (len(pos), 1)), uv=pos[:, :2].copy(), col=np.tile(np.array(col, np.uint8), (len(pos), 1)),
                  tri=np.asarray(tri, np.int64), tri_mat=np.zeros(len(tri), np.int64))
    raw, *_ = xmodel_bin.model_bin(arrays, np.arange(len(tri)), ['sea_mat'], False)
    return raw


def grid(half, step):
    n = int(round(2 * half / step))
    xs = np.linspace(-half, half, n + 1)
    P = [(x, y, 0.0) for y in xs for x in xs]
    T = []
    for j in range(n):
        for i in range(n):
            a, b, c, d = j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i
            T += [(a, c, b), (a, d, c)]
    return P, T


def ring(inner, outer):
    P = [(inner * math.cos(a), inner * math.sin(a), 0.0) for a in np.linspace(0, 2 * math.pi, 9)[:-1]]
    P += [(outer * math.cos(a), outer * math.sin(a), 0.0) for a in np.linspace(0, 2 * math.pi, 9)[:-1]]
    T = []
    for k in range(8):
        a, b, c, d = k, (k + 1) % 8, 8 + (k + 1) % 8, 8 + k
        T += [(a, c, b), (a, d, c)]
    return P, T


def area(P, T):
    V = np.asarray(P, float)[np.asarray(T)][:, :, :2]
    return (V[:, 1, 0] - V[:, 0, 0]) * (V[:, 2, 1] - V[:, 0, 1]) - (V[:, 1, 1] - V[:, 0, 1]) * (V[:, 2, 0] - V[:, 0, 0])


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    md = root / 'model_export' / 'cold_war' / 'm' / 'models'
    fine = grid(8000, 500)
    sliver_P = [(0, 0, 0)] + [(15000 * math.cos(a), 15000 * math.sin(a), 0) for a in np.linspace(0, 2 * math.pi, 33)[:-1]]
    sliver_T = [(0, 1 + (k + 1) % 32, 1 + k) for k in range(32)]
    for mn, lvls in (('sea_near', [fine, (sliver_P, sliver_T)]), ('sea_far', [ring(15000, 2.0e6)])):
        (md / mn).mkdir(parents=True)
        for n, (P, T) in enumerate(lvls):
            sea._save(md / mn / ('LOD%d.xmodel_bin' % n), level(P, T), True)
    g = root / 'm.gdt'
    body = ''.join('\t"%s" ( "xmodel.gdf" )\r\n\t{\r\n%s\t\t"type" "rigid"\r\n\t\t"BulletCollisionLOD" "%s"\r\n\t}\r\n' % (
        mn, ''.join('\t\t"%s" "cold_war\\\\m\\\\models\\\\%s\\\\LOD%d.xmodel_bin"\r\n' % (sea.LEVEL_FIELDS[n], mn, n) for n in range(k)), b)
        for mn, k, b in (('sea_near', 2, 'Medium'), ('sea_far', 1, 'None')))
    sea._write(g, '{\r\n' + body + '}\r\n')
    places = {mn: [(np.array([100.0, -50.0, -320.0]), [0.0, 0.0, 0.0], 1.0)] for mn in ('sea_near', 'sea_far')}
    said = []
    rep = sea.fit_levels({'sea_near': g, 'sea_far': g}, places, root, said.append)
    t = open(g, encoding='utf8', newline='').read()
    check(rep['sea_near'].get('kept') == ['LOD0'], 'near sea: only the fine level kept (%s)' % rep['sea_near'])
    check('LOD1.xmodel_bin' not in t.split('"sea_far"')[0], 'near sea: the sliver level is out of the GDT')
    check('"BulletCollisionLOD" "High"' in t, 'near sea: bullet collision moved to a kept level, in BO3\'s own value (High = level 0)')
    check(t.count('\r\n') == t.count('\n'), 'the GDT keeps its CRLF line endings')
    r = rep['sea_far'].get('rebuilt') or {}
    check(r.get('triangles', 0) > 16, 'far sea rebuilt (%s)' % rep['sea_far'])
    d, packed = sea._load(md / 'sea_far' / 'LOD0.xmodel_bin')
    check(packed, 'the rebuilt level stays packed')
    fc = sea.faces(d)
    P = np.asarray(siege.bin_positions(d), float)
    P0, T0 = ring(15000, 2.0e6)
    a0, a1 = area(P0, T0), area(P, fc['tri'])
    check(abs(abs(a1).sum() / abs(a0).sum() - 1) < 1e-6, 'far sea: same area, within float32 rounding (%.12g vs %.12g)' % (abs(a1).sum(), abs(a0).sum()))
    check(set(np.sign(a1)) == set(np.sign(a0)), 'far sea: winding kept')
    E = {}
    for tri in fc['tri']:
        for k in range(3):
            e = tuple(sorted((int(tri[k]), int(tri[(k + 1) % 3]))))
            E[e] = E.get(e, 0) + 1
    border = np.array([e for e, c in E.items() if c == 1])
    rr = np.linalg.norm(P[border][:, :, :2], axis=2)
    on_ring = ((rr.max(1) < 15000 + 1) | (rr.min(1) > 2.0e6 * math.cos(math.pi / 8) - 1))
    check(max(E.values()) == 2 and on_ring.all(), 'far sea: no T-junctions (open edges only on the ring\'s own borders: %d of %d)' % (on_ring.sum(), len(border)))
    fits, why = sea.level_check(P, fc['tri'], np.zeros(3), 1.0)
    check(fits, 'far sea: every edge within the limit (%s)' % why)
    uv = fc['uv'].reshape(-1, 2)
    w = P[fc['tri'].reshape(-1)][:, :2]
    check(np.abs(uv - w).max() < 1e-2, 'far sea: UVs interpolated (largest error %.3g)' % np.abs(uv - w).max())
    check((fc['col'].reshape(-1, 4) == [255, 0, 0, 255]).all(), 'far sea: colours kept')
    check(any('cut into' in x for x in said) and any('kept' in x for x in said), 'both said in the log')
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
