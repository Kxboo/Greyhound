"""(2026-12-16, mp_drive Food Court: terrain showing through the plaza floor) terrain_contact.floor_top / floor_pokes / grow / floors_exact:
the opaque floors over the ground, read with BO3's clockwise winding; decal / glass / cut-out faces never count; faces more than CONTACT
units from Cold War's ground never count; a poke is OUR ground above the floor where Cold War's is not. tin_builder --rendered-out and the
terrain_grids rounds are wired (source checks). Synthetic geometry: the model reader is stood in for."""
import os
import sys
from pathlib import Path

import numpy as np

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import terrain_contact as TC, siege, umbra_roles  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


# a 10 x 10 sample grid, 16 units a sample, origin 0, Cold War's ground flat at z 100
H = np.full((10, 10), 100.0)
H[0, 0] = np.nan
I3 = np.eye(3)


def quad(x0, y0, x1, y1, z, clockwise=True):
    P = np.array([[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]], float)
    T = [[0, 2, 1], [0, 3, 2]] if clockwise else [[0, 1, 2], [0, 2, 3]]          # clockwise seen from above = BO3's up-facing
    return P, T


models = {
    'floor': (quad(20, 20, 100, 100, 100.5), 'mtl_floor', 'lit_detail_plus'),          # opaque floor 0.5 over the ground
    'decal': (quad(100, 20, 140, 60, 100.1), 'mtl_dirt_decal', 'lit_decal'),
    'glass': (quad(100, 70, 140, 100, 100.2), 'mtl_window', 'lit_transparent'),
    'roof': (quad(20, 110, 60, 140, 140.0), 'mtl_roof', 'lit_plus'),          # 40 units up: not on the ground
    'underside': (quad(110, 110, 140, 140, 99.0, clockwise=False), 'mtl_slab', 'lit_plus'),          # faces down
}
TC.placements = lambda dirs: [(n, np.zeros(3), I3, 1.0) for n in models]
TC.model_files = lambda dirs, inst=None: {n: Path(n) for n in models}
TC._material_types = lambda dirs: {m[1]: m[2] for m in models.values()}
siege._load_bin = lambda f: (str(f), None)
umbra_roles._faces = lambda d, f: ({0: models[d][0][1]}, [models[d][1]], models[d][0][0])

top, st = TC.floor_top(['x'], H, (0.0, 0.0), 16.0, [0, 0, 160, 160], say=lambda *a: None)
inside = [(r, c) for r in range(10) for c in range(10) if 20 <= c * 16 <= 100 and 20 <= r * 16 <= 100]
ok(all(abs(top[r, c] - 100.5) < 1e-9 for r, c in inside), 'the opaque floor is found at every sample under it (%d)' % len(inside))
ok(int((~np.isnan(top)).sum()) == len(inside), 'nothing else counts: decal, glass, roof 40 units up, down-facing slab (%d samples)' % int((~np.isnan(top)).sum()))
ok(st['see_through_faces'] == 4, 'decal and glass faces left out and counted (%d)' % st['see_through_faces'])

R = H.copy()
R[3, 3] = 101.0          # ours above the floor, Cold War's is not
R[4, 4] = 100.6
H2 = H.copy()
H2[5, 5] = 100.7
R[5, 5] = 100.8          # Cold War's own ground is above the floor here: not ours to fix
pk = TC.floor_pokes(top, R, H2)
ok(pk[3, 3] and pk[4, 4] and not pk[5, 5] and int(pk.sum()) == 2, 'pokes: ours above the floor where Cold War\'s is not (%d)' % int(pk.sum()))
g = TC.grow(pk)
ok(g[3, 3] and g[2, 3] and g[3, 4] and not g[1, 1] and int(g.sum()) == 8, 'grown by one sample: two crosses sharing 2 samples (%d)' % int(g.sum()))

os.environ['CWBO3_TERRAIN_FLOORS'] = 'exact'
ok(TC.floors_exact(), 'switch: exact')
os.environ['CWBO3_TERRAIN_FLOORS'] = '1'
from cwbo3 import terrain_floors  # noqa: E402
ok(not TC.floors_exact() and terrain_floors.enabled(), 'switch 1 = the old lowering, not this')
os.environ['CWBO3_TERRAIN_FLOORS'] = 'exact'
ok(not terrain_floors.enabled(), 'switch exact does not turn the old lowering on')
os.environ.pop('CWBO3_TERRAIN_FLOORS')
ok(TC.floors_exact() and not terrain_floors.enabled(), 'default: ON (12-16 evening, the user: "make it default"), the old lowering off')
for off in ('0', 'off', 'no'):
    os.environ['CWBO3_TERRAIN_FLOORS'] = off
    ok(not TC.floors_exact() and not terrain_floors.enabled(), 'switch %s = off: neither' % off)
os.environ.pop('CWBO3_TERRAIN_FLOORS')

tb = (PLUG / 'cwbo3' / 'tin_builder.py').read_text(encoding='utf8')
tg = (PLUG / 'cwbo3' / 'terrain_grids.py').read_text(encoding='utf8')
ok("'--rendered-out'" in tb and 'np.save(str(args.rendered_out)' in tb, 'tin_builder saves what it draws per sample (--rendered-out)')
ok('floors_on = TCf.floors_exact()' in tg and "['--rendered-out', str(rend_tmp)] if floors_on else []" in tg, 'terrain_grids asks for it only with the switch on')
ok("for left in (pre / tin_stem / '_rendered.npy', rend_tmp):" in tg, 'the drawn heights never stay in the prefab folder')
ok('CONTINUING WITHOUT round' in tg and 'shutil.copytree(back, pre / tin_stem)' in tg, 'a round over the budgets is undone and said')

# ---- (2026-12-16) the shared rasteriser gives exactly the per-face loop's answer (the floors and the lift hold both use it)
def loop_raster(A, B, C, x0, y0, step, shape, mode, ref=None, lo=None, hi=None):
    out = np.full(shape, np.nan)
    nr, nc = shape
    for i in range(len(A)):
        a, b, c = A[i], B[i], C[i]
        c0 = int(np.ceil((min(a[0], b[0], c[0]) - x0) / step)); c1 = int(np.floor((max(a[0], b[0], c[0]) - x0) / step))
        r0 = int(np.ceil((min(a[1], b[1], c[1]) - y0) / step)); r1 = int(np.floor((max(a[1], b[1], c[1]) - y0) / step))
        if c1 < c0 or r1 < r0:
            continue
        cc, rr = np.meshgrid(np.arange(max(c0, 0), min(c1, nc - 1) + 1), np.arange(max(r0, 0), min(r1, nr - 1) + 1))
        if not cc.size:
            continue
        dd = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(dd) < 1e-9:
            continue
        px, py = x0 + cc * step, y0 + rr * step
        u = ((px - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (py - a[1])) / dd
        v = ((b[0] - a[0]) * (py - a[1]) - (px - a[0]) * (b[1] - a[1])) / dd
        hit = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
        z = a[2] + u * (b[2] - a[2]) + v * (c[2] - a[2])
        if ref is not None:
            h = ref[rr, cc]
            with np.errstate(invalid='ignore'):
                hit &= ~np.isnan(h) & (z - h >= lo) & (z - h <= hi)
        cur = out[rr[hit], cc[hit]]
        better = np.isnan(cur) | ((z[hit] > cur) if mode == 'max' else (z[hit] < cur))
        out[rr[hit], cc[hit]] = np.where(better, z[hit], cur)
    return out


rg = np.random.default_rng(7)
n = 2500
ctr = rg.uniform(-20, 260, (n, 3)); ctr[:, 2] = rg.uniform(-3, 3, n)
size = np.where(rg.random(n) < 0.02, 300.0, rg.choice([0.4, 3.0, 12.0, 40.0], n))
A = ctr + rg.normal(size=(n, 3)) * size[:, None] * [1, 1, 0.05]
B = ctr + rg.normal(size=(n, 3)) * size[:, None] * [1, 1, 0.05]
Cc = ctr + rg.normal(size=(n, 3)) * size[:, None] * [1, 1, 0.05]
shape = (120, 120)
want = loop_raster(A, B, Cc, 3.0, -1.0, 2.0, shape, 'max')
got = np.full(shape, np.nan); TC._raster(A, B, Cc, 3.0, -1.0, 2.0, got, 'max')
ok(np.array_equal(want, got, equal_nan=True) and int((~np.isnan(got)).sum()) > 5000,
   'rasteriser, highest: exactly the per-face loop (%d points; tiny, medium and 300-unit faces)' % int((~np.isnan(got)).sum()))
ref = rg.uniform(-2, 2, shape); ref[5:9, 5:9] = np.nan
want = loop_raster(A, B, Cc, 3.0, -1.0, 2.0, shape, 'min', ref, -1.0, 1.5)
got = np.full(shape, np.nan); TC._raster(A, B, Cc, 3.0, -1.0, 2.0, got, 'min', ref, -1.0, 1.5)
ok(np.array_equal(want, got, equal_nan=True), 'rasteriser, lowest within a window of a reference: exactly the per-face loop')

# ---- (2026-12-16) the lift held under floors (terrain_contact.lift_hold)
import tempfile  # noqa: E402
from PIL import Image  # noqa: E402
TC.forget()
models.clear()
models.update({
    'plaza': (quad(200, 200, 300, 300, 2.1), 'mtl_plaza', 'lit_detail_plus'),          # Cold War 0 + lift 2.01 under it; ours 0.6 + 2.01 above it by > 0.25
    'mound': (quad(350, 350, 450, 450, 1.0), 'mtl_mound', 'lit_plus'),          # Cold War's lifted ground (2.01) covers it: ours keeps the lift
    'sticker': (quad(40, 40, 120, 120, 2.1), 'mtl_sticker_decal', 'lit_decal'),          # see-through: not a floor
})
Hz = np.zeros((40, 40))
tmp = Path(tempfile.mkdtemp())
v = lambda x, y: 'v %g %g 0.6 c 255 255 255 255 t 0 0 0 0' % (x, y)
(tmp / 'terrain.map').write_text('iwmap 4\n{\n"classname" "worldspawn"\n{\nguid "{A}"\nmesh\n{\nlayer "SuperTerrain"\ntoolFlags;\nab_ground\nlightmap_gray\n'
                                 '2 2 0 8\n(\n%s\n%s\n)\n(\n%s\n%s\n)\n}\n}\n}\n' % (v(0, 0), v(624, 0), v(0, 624), v(624, 624)), encoding='latin1')
img = np.zeros((64, 64, 4), np.uint8); img[..., 0] = 11; img[..., 1] = 128; img[..., 2] = 64; img[..., 3] = 255
Image.fromarray(img, 'RGBA').save(tmp / 'g_cw_liftpage.png')
st = TC.lift_hold(['x'], Hz, (0.0, 0.0), 16.0, [0, 0, 512, 512], tmp / 'terrain.map', tmp / 'g_cw_liftpage.png', (0.0, 0.0), 8.0, say=lambda *a: None)
out = np.asarray(Image.open(tmp / 'g_cw_liftpage.png').convert('RGBA'))
B8 = out[..., 2]
ok(B8[31, 31] == 46 and B8[26, 26] == 46, 'under the plaza: the lift held to the room left (2.1 - 0.6 - 0.05 = 1.45 units -> 46 of 255, rounded down) (%d)' % B8[31, 31])
ok(B8[50, 50] == 64, 'under the low floor Cold War\'s own lifted ground covers: the lift is kept (%d)' % B8[50, 50])
ok(B8[10, 10] == 64 and B8[5, 5] == 64, 'under the decal and in the open: kept')
ok(int((B8 != 64).sum()) == st['texels_held'] and st['through_before'] > 0 and st['through_after'] == 0,
   'stats: %d texels held; through the floor before %d, after %d' % (st['texels_held'], st['through_before'], st['through_after']))
ok((out[..., [0, 1, 3]] == img[..., [0, 1, 3]]).all(), 'only the lift channel (B) changes in the picture')
ok('TCf.lift_hold(' in tg and 'THE LIFT WAS NOT HELD UNDER FLOORS' in tg and 'TCf.forget()' in tg, 'terrain_grids holds the lift after the floor rounds, its own try, said')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
