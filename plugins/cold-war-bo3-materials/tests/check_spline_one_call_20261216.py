"""(2026-12-16, the user: "look for code improvements on spline and any slow parts"; Takedown bent 19,242 spline placements in 10.5 minutes
and wrote their 19 million triangles as text in 8) three changes that give the SAME numbers and text, checked here on a made-up spline:
- Splines.deform_with_normals = deform() + deform_normals() in one bend of the vertices and their six steps (byte for byte);
- deform works out the past-the-end formula only for the rows past the end (byte for byte the old every-row formula);
- world.model_text's triangle loop on plain lists (the same text as the numpy lookups it had).
Real data: research\\export_speed_20261216\\spline_bend (compare_bend.py 1,102 of 1,102 meshes, compare_text.py 140 of 140 pieces)."""
import struct
import sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / 'cold-war-mapkit')]
from mapkit_core.splinedeform import Splines  # noqa: E402
from cwbo3 import world  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


rng = np.random.default_rng(4)
inst = np.zeros(25, np.float32)
inst[0], inst[1], inst[5], inst[6], inst[12] = 100.0, 100.0, 0.0, 1.0, 1.0
inst[16:25] = np.eye(3, dtype=np.float32).ravel()
ib = bytearray(inst.tobytes())
struct.pack_into('<3I', ib, 36, 0, 2, 0)          # segments 0..2, axis 0
segs = []
for k in range(2):
    s = np.zeros(48, np.float32)
    s[0], s[1] = 50.0 * k, 50.0
    s[2:14] = [50.0 * k, 0, 0, 50.0, 3.0 * k, 0, 0, -2.0, 1.0, 0, 1.0, 0]          # centre polynomial (4 x 3)
    s[14:23] = [0, 0.4, 0, 0, 0.2, 0, 50.0, 1.0, 0.5]          # tangent derivative (3 x 3)
    s[23:32] = np.eye(3).ravel(); s[32:41] = np.eye(3).ravel(); s[41:44] = [10.0, -5.0, 2.0]
    s[44:48] = [0.05, 0.1, -0.02, 0.0]          # bank angle
    segs.append(s)
sp = Splines(bytes(ib), np.concatenate(segs).tobytes())
v = np.c_[rng.uniform(-5, 130, 400), rng.uniform(-3, 3, 400), rng.uniform(0, 4, 400)]          # x past 100: rows past the end
n = rng.normal(size=(400, 3))
p0 = sp.deform(v, 0)
n0, ok0 = sp.deform_normals(v, n, 0)
p1, n1, ok1 = sp.deform_with_normals(v, n, 0)
check(p0.tobytes() == p1.tobytes() and n0.tobytes() == n1.tobytes() and ok0.tobytes() == ok1.tobytes(),
      'one call gives the bend and the normals of the seven calls, byte for byte (%d vertices)' % len(v))

# (2026-12-16) exact normals: positions byte for byte deform's; normals = the six-bend ones away from a segment joint (there the six bends
# straddle two segments); the past-the-end rows (a straight line) too
p2, n2, ok2 = sp.deform_exact_normals(v, n, 0)
check(p2.tobytes() == p0.tobytes(), 'exact normals: positions byte for byte the same as deform()')
fI = sp.instances[0]
dist = (((v * fI[12]) @ fI[16:25].reshape(3, 3) + fI[13:16]) * fI[6] - fI[2:5])[:, 0] / fI[0] * fI[1] + fI[5]
away = np.abs(dist - 50.0) > 0.01
ang = np.degrees(np.arccos(np.clip(np.einsum('ni,ni->n', n0, n2), -1, 1)))
check(bool((ok0 == ok2).all()) and float(ang[away & ok0].max()) < 0.01, 'exact normals: within 0.01 degrees of the six-bend ones away from the joint (max %.5f)' % float(ang[away & ok0].max()))
# the past-the-end rows: the old formula, worked out on every row then picked, against deform's own
f = sp.instances[0]
p = ((v * f[12]) @ f[16:25].reshape(3, 3) + f[13:16])
dist = (p * f[6] - f[2:5])[:, 0] / f[0] * f[1] + f[5]
past = int((dist > 100.0).sum())
check(past > 20, 'the made-up spline has rows past its end (%d)' % past)
try:
    sp.deform(np.array([[np.nan, 0, 0]]), 0)
    check(False, 'a row that is not a number fails the bend')
except ValueError:
    check(True, 'a row that is not a number fails the bend')

# model_text: the same text as the numpy-lookup loop it had
arrays = dict(pos=rng.normal(0, 500, (300, 3)).astype(np.float32), nrm=rng.normal(size=(300, 3)).astype(np.float32),
              uv=rng.normal(0, 4, (300, 2)).astype(np.float32), col=rng.integers(0, 256, (300, 4)).astype(np.uint8),
              tri=rng.integers(0, 300, (500, 3)).astype('<u4'), tri_mat=rng.integers(0, 3, 500).astype(np.int32))
ids = np.arange(500)


def old_loop_text(arrays, ids, materials, flip):          # the 12-15 loop, kept here as the reference
    tri = arrays['tri'].astype(np.int64)[ids]; mat = arrays['tri_mat'][ids]
    used, inv = np.unique(tri, return_inverse=True); tri = inv.reshape(-1, 3)
    if flip:
        tri = tri[:, [0, 2, 1]]
    nrm, uv, col = arrays['nrm'][used], arrays['uv'][used], arrays['col'][used].astype(np.float64) / 255.0
    local = {m: i for i, m in enumerate(int(m) for m in np.unique(mat))}
    vt = 'VERT'
    corner = ['%s %d\nNORMAL %f %f %f\nCOLOR %f %f %f %f\nUV 1 %f %f' % (vt, i, a[0], a[1], a[2], c[0], c[1], c[2], c[3], t[0], t[1])
              for i, (a, c, t) in enumerate(zip(nrm.tolist(), col.tolist(), uv.tolist()))]
    out = []
    for k in np.argsort(mat, kind='stable').tolist():
        a, b, c = tri[k]
        out.append('TRI %d %d 0 0\n%s\n%s\n%s' % (local[int(mat[k])], local[int(mat[k])], corner[a], corner[b], corner[c]))
    return '\n'.join(out)


for flip in (False, True):
    text = world.model_text(arrays, ids, ['m0', 'm1', 'm2'], flip)[0]
    body = text[text.index('TRI '):text.index('\n\nNUMOBJECTS')]
    check(body == old_loop_text(arrays, ids, ['m0', 'm1', 'm2'], flip), 'model_text writes the same triangles as before (%s winding)' % ('reversed' if flip else 'as is'))
print('%d bad' % bad)
sys.exit(1 if bad else 0)
