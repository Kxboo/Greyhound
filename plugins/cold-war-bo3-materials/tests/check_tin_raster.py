"""tin_builder's bulk rasterizer gives what the one-triangle-at-a-time loop gave (2026-12-07, Gas Station: the loop took most of a
~10 minute build), and terrain_grids counts the patch budget as draw surfaces after the strips (239,186 builder patches -> 144,204 strips).
Synthetic heights with a hole; needs numpy, scipy and pydelatin (the plugin's own Python has them)."""
import sys
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from cwbo3 import tin_builder as tb          # noqa: E402
from pydelatin import Delatin          # noqa: E402


def loop_tin(seed, true, hole_cell, tolerance_at):
    """the 2026-11-26 exact_hole_tin, verbatim apart from its name"""
    from scipy.spatial import Delaunay
    padded = np.pad(hole_cell[:-1, :-1], 1, constant_values=False)
    around = np.stack([padded[:-1, :-1], padded[:-1, 1:], padded[1:, :-1], padded[1:, 1:]])
    rows, cols = np.nonzero(around.any(0) & ~around.all(0))
    points = {(int(x), int(y)) for x, y in seed} | set(zip(cols.tolist(), rows.tolist()))
    while True:
        xy = np.array(sorted(points), np.float64)
        tris = Delaunay(xy).simplices
        centre = xy[tris].mean(1)
        tris = tris[~hole_cell[np.floor(centre[:, 1]).astype(int), np.floor(centre[:, 0]).astype(int)]]
        z = true[xy[:, 1].astype(int), xy[:, 0].astype(int)]
        worst = []
        for t in tris:
            (x0, y0), (x1, y1), (x2, y2) = xy[t]
            X, Y = np.meshgrid(np.arange(int(min(x0, x1, x2)), int(max(x0, x1, x2)) + 1),
                               np.arange(int(min(y0, y1, y2)), int(max(y0, y1, y2)) + 1))
            det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            w0 = ((y1 - y2) * (X - x2) + (x2 - x1) * (Y - y2)) / det
            w1 = ((y2 - y0) * (X - x2) + (x0 - x2) * (Y - y2)) / det
            on = (w0 >= -1e-9) & (w1 >= -1e-9) & (1 - w0 - w1 >= -1e-9)
            over = np.where(on, np.abs(w0 * z[t[0]] + w1 * z[t[1]] + (1 - w0 - w1) * z[t[2]] - true[Y, X]) / tolerance_at[Y, X], 0)
            k = np.unravel_index(np.argmax(over), over.shape)
            if over[k] > 1:
                worst.append((int(X[k]), int(Y[k])))
        if not worst:
            return np.c_[xy, z], list(tris)
        points |= set(worst)


rng = np.random.default_rng(7)
n = 160
yy, xx = np.mgrid[0:n, 0:n].astype(float)
true = 40 * np.sin(xx / 17) * np.cos(yy / 23) + 15 * np.sin((xx + 2 * yy) / 9) + rng.normal(0, 0.6, (n, n))
hole = np.zeros((n, n), bool)
hole[50:80, 60:95] = True
hole[110:118, 20:31] = True
tol = np.full((n, n), 1.5)
tol[:, n // 2:] = 6.0
tin = Delatin(true - np.median(true), width=n, height=n, max_error=9)
seed = np.asarray(tin.vertices, np.float64)
seed[:, 1] = n - 1 - seed[:, 1]
va, ka = loop_tin(seed[:, :2], true, hole, tol)
vb, kb = tb.exact_hole_tin(seed[:, :2], true, hole, tol)
problems = []
if not (va.shape == vb.shape and np.array_equal(va, vb)):
    problems.append('vertices differ: %s vs %s' % (va.shape, vb.shape))
if not (len(ka) == len(kb) and np.array_equal(np.asarray(ka), np.asarray(kb))):
    problems.append('triangles differ: %d vs %d' % (len(ka), len(kb)))
# every sample of a kept triangle once at least, as the loop saw it
seen = np.zeros((n, n), bool)
for t, X, Y, *_ in tb.raster(vb, kb):
    seen[Y, X] = True
covered = ~hole[:n - 1, :n - 1]
if not seen[:n - 1, :n - 1][covered].all():
    problems.append('raster missed %d covered samples' % int((~seen[:n - 1, :n - 1] & covered).sum()))

grids = (root / 'cwbo3' / 'terrain_grids.py').read_text(encoding='utf8')
for needle, why in (("STRIP_GUARD = 0.5", 'the builder refuses only past budget / STRIP_GUARD'),
                    ("srep = terrain_strips.rewrite(str(tm), str(tm)", 'strips inside each try'),
                    ("kinds.append('surfaces')", 'a try over the draw surfaces left is refused after the strips'),
                    ("'--max-outside', str(max(FAR_MAX, ot))", 'far tolerance may loosen up to FAR_MAX')):
    if needle not in grids:
        problems.append('terrain_grids.py: missing ' + why)
if grids.count('terrain_strips.rewrite(') != 1:
    problems.append('terrain_grids.py: strips must run once per try, not again after the ladder')
builder = (root / 'cwbo3' / 'tin_builder.py').read_text(encoding='utf8')
if 'for t in tris:\n' in builder.replace('\r\n', '\n') or 'for tri in kept:\n' in builder.replace('\r\n', '\n'):
    problems.append('tin_builder.py: a one-triangle-at-a-time loop is back')
print('tin raster: %d triangles, %d vertices, loop and bulk identical' % (len(kb), len(vb)) if not problems else '\n'.join(problems))
sys.exit(1 if problems else 0)
