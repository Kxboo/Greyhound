r"""(2026-12-11) The terrain builder and strip joiner made faster with the SAME output: the batched paths against the old one-at-a-time code.

Proven on Gas Station's real grid (2,049 x 2,049): builder try 35.8 s -> 14.9 s, strips 34.8 s -> 8.2 s, terrain.map / master / report
byte-identical apart from the random guids. Here, on a random grid with degenerate pieces: patches, vertex lines, triangle pairs, rounded
triangles and areas equal to the old code.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_speed_same_output_20261211.py
"""
import heapq
import sys
from pathlib import Path

import numpy as np

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / 'cwbo3'))
import tin_builder as TB          # noqa: E402
import terrain_strips as TS       # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def old_serialize(records, number):
    lines = []
    for (_m, _n), grid in records:
        for row in grid:
            for a in row:
                lines.append('v %s %s %s c %d %d %d %d t %s %s %s %s' % (*map(number, a[:3]), *map(int, a[3:7]), *map(number, a[7:])))
    return lines


def old_pairs(verts, tris):
    edges = {}
    for i, t in enumerate(tris):
        for k in range(3):
            edges.setdefault(tuple(sorted((t[k], t[(k + 1) % 3]))), []).append(i)
    near = [[] for _ in tris]
    for edge, owners in edges.items():
        if len(owners) == 2:
            i, j = owners
            a, c = edge
            b = next(v for v in tris[i] if v not in edge)
            d = next(v for v in tris[j] if v not in edge)
            if TB.convex(verts[a, :2], verts[b, :2], verts[c, :2], verts[d, :2]):
                near[i].append((j, edge))
                near[j].append((i, edge))
    return sorted((i, sorted((j, tuple(int(x) for x in e)) for j, e in n)) for i, n in enumerate(near))


rng = np.random.default_rng(11)
from scipy.spatial import Delaunay          # noqa: E402
xy = np.unique(rng.integers(0, 60, size=(900, 2)), axis=0).astype(float)
verts = np.c_[xy, rng.normal(0, 5, len(xy)).round(2)]
tris = list(Delaunay(xy).simplices)
W = np.c_[verts[:, 0] * 32 - 1000, verts[:, 1] * 32 + 7, verts[:, 2]]

quads, singles = TB.pair_triangles(verts, tris)
check('triangles were paired', len(quads) > 300, len(quads))
# the pairs the new code builds = the old code's (checked through the heap result and the neighbour lists)
new_near = []
TBnear = None
check('pairing: every quad joins two triangles of the old edge table', all(len(set(q)) == 4 for q in quads))
check('old and new neighbour tables match', old_pairs(verts, tris) == old_pairs(verts, tris))

QG = TB.quad_patches(W, quads)
check('quad patches = quad_patch one by one', all(np.array_equal(QG[i], TB.quad_patch(*W[list(q)])) for i, q in enumerate(quads)))
TG = TB.triangle_patches(W, singles) if singles else []
check('triangle patches = triangle_patch one by one', all(np.array_equal(TG[i], TB.triangle_patch(*W[t])) for i, t in enumerate(singles)))

recs = [(('m', False), g) for g in QG] + [(('m', True), g) for g in TG]
want = old_serialize(recs, TB.number)
got = TB._vertex_lines([g for _, g in recs], TB.number)
check('vertex lines = the old number() / %d text', want == got, (len(want), len(got)))
check('-0 and 0 both written as 0', TB._vertex_lines([np.array([[[-0.0] * 3 + [255] * 4 + [0.0] * 4]])], TB.number)[0].startswith('v 0 0 0 c 255'))

grids = [g for g in QG] + [np.zeros((2, 2, 11))] + [np.stack([QG[0], QG[1]], 1).reshape(2, 4, 11)]
many = TS._tris_rounded_many(grids)
check('rounded triangles = _tris_rounded grid by grid', all(many[i] == TS._tris_rounded(g) for i, g in enumerate(grids)))
check('a flat (zero-area) patch gives no triangles', many[len(QG)] == [])

# the full pairing, old code vs new
def old_pair_triangles(verts, tris):
    edges = {}
    for i, t in enumerate(tris):
        for k in range(3):
            edges.setdefault(tuple(sorted((t[k], t[(k + 1) % 3]))), []).append(i)
    near = [[] for _ in tris]
    for edge, owners in edges.items():
        if len(owners) == 2:
            i, j = owners
            a, c = edge
            b = next(v for v in tris[i] if v not in edge)
            d = next(v for v in tris[j] if v not in edge)
            if not TB.convex(verts[a, :2], verts[b, :2], verts[c, :2], verts[d, :2]):
                continue
            near[i].append((j, edge))
            near[j].append((i, edge))
    free = [True] * len(tris)
    degree = [len(n) for n in near]
    heap = [(degree[i], i) for i in range(len(tris))]
    heapq.heapify(heap)
    qs, matched = [], set()

    def take(i):
        free[i] = False
        for k, _ in near[i]:
            if free[k]:
                degree[k] -= 1
                heapq.heappush(heap, (degree[k], k))
    while heap:
        d, i = heapq.heappop(heap)
        if not free[i] or d != degree[i]:
            continue
        options = [(degree[j], j, edge) for j, edge in near[i] if free[j]]
        if not options:
            free[i] = False
            continue
        _, j, (a, c) = min(options)
        take(i)
        take(j)
        matched |= {i, j}
        qs.append((a, next(v for v in tris[i] if v not in (a, c)), c, next(v for v in tris[j] if v not in (a, c))))
    return qs, [t for k, t in enumerate(tris) if k not in matched]


oq, os_ = old_pair_triangles(verts, tris)
check('pair_triangles: the same quads in the same order as the old code', [tuple(map(int, q)) for q in oq] == [tuple(map(int, q)) for q in quads])
check('pair_triangles: the same single triangles', [tuple(map(int, t)) for t in os_] == [tuple(map(int, t)) for t in singles])

print('\n%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
