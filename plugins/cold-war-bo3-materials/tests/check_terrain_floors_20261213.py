r"""(2026-12-13) Terrain under a floor is lowered (and its lift cleared) only where the floor covers it on every side.

mp_drive's plaza (-1068, -440): the terrain ran at the floor's height and poked through in blocky patches. terrain_floors lowers terrain
points that Cold War's collision floors cover, only when every triangle at that point is covered (floor edges keep their heights), and clears
the lift there. Here: a 5 x 5 terrain fan of patches, a collision floor over the middle 3 x 3, a lift picture.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_floors_20261213.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import terrain_floors as TF          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def patch(mat, a, b, c):
    v = lambda p: 'v %s %s %s c 255 255 255 255 t 0 0 0 0' % p          # noqa: E731
    return '{\nguid "{0}"\nmesh\n{\nlayer "SuperTerrain"\ntoolFlags;\n%s\nlightmap_gray\n2 2 0 8\n(\n%s\n%s\n)\n(\n%s\n%s\n)\n}\n}\n' % (mat, v(a), v(b), v(c), v(c))


tmp = Path(tempfile.mkdtemp(prefix='cw_tfloor_'))
try:
    S = 16
    pts = {(i, j): (i * S, j * S, 0.25) for i in range(5) for j in range(5)}
    fmt = lambda p: (str(p[0]), str(p[1]), str(p[2]))          # noqa: E731
    body = ''
    for i in range(4):
        for j in range(4):
            body += patch('mp_t_terrain_terrain_asphalt', fmt(pts[i, j]), fmt(pts[i + 1, j]), fmt(pts[i, j + 1]))
            body += patch('mp_t_terrain_terrain_asphalt', fmt(pts[i + 1, j]), fmt(pts[i + 1, j + 1]), fmt(pts[i, j + 1]))
    final = tmp / 'pkg'
    tm = final / 'bo3' / 'map_source' / '_prefabs' / 'cold_war' / 'mp_t' / 'terrain' / 'mp_t_ground_play_area' / 'terrain.map'
    tm.parent.mkdir(parents=True)
    tm.write_bytes(('iwmap 4\n' + body).replace('\n', '\r\n').encode('utf8'))
    # Cold War's floor: a flat square at z 0 over x, y 8 .. 56 (covers the points 1..3 of 0..4 in both directions)
    col = tmp / 'collision'          # (2026-12-17) this export's own collision, handed to apply (never read from the map cache)
    col.mkdir(parents=True)
    V = np.array([[8, 8, 0], [56, 8, 0], [56, 56, 0], [8, 56, 0]], np.float32)
    F = np.array([[0, 2, 1], [0, 3, 2]], np.uint32)
    np.savez(col / 'mp_t-world-collision.npz', vertices=V, triangles=F)
    sh = final / 'bo3' / 'share' / 'raw' / 'shaders_stable'
    sh.mkdir(parents=True)
    (sh / 'cw_terrain_mp_t_terrain.hlsl').write_text('static const float4 kCwLiftPage = float4(0.0, 0.0, 0.015625, 0.015625);\n', encoding='utf8')
    from PIL import Image
    lp = final / 'bo3' / 'texture_assets' / 'cold_war' / 'mp_t' / 'terrain' / 'mp_t_terrain_cw_liftpage.png'
    lp.parent.mkdir(parents=True)
    img = np.zeros((16, 16, 4), np.uint8)
    img[..., 2] = 200
    img[..., 3] = 255
    Image.fromarray(img, 'RGBA').save(lp)
    said = []
    rep = TF.apply(final, 'mp_t', col / 'mp_t-world-collision.npz', said.append, backup=tmp / 'backup')
    t = tm.read_text(encoding='utf8')
    low = {(int(x), int(y)) for x, y, z in __import__('re').findall(r'v (\S+) (\S+) (\S+) c', t) if abs(float(z) - (0.25 - TF.DROP)) < 1e-6}
    check('only the point fully inside the floor is lowered (32, 32): its neighbours touch the floor edge', low == {(32, 32)}, sorted(low))
    check('   lowered by DROP units', ('v 32 32 %s c' % TF._num(0.25 - TF.DROP)) in t)
    check('   the file keeps CRLF', b'\r\n' in tm.read_bytes() and b'\r\r' not in tm.read_bytes())
    check('   the original is backed up', (tmp / 'backup' / 'map_source' / '_prefabs' / 'cold_war' / 'mp_t' / 'terrain' / 'mp_t_ground_play_area' / 'terrain.map').is_file())
    a = np.array(Image.open(lp))
    cleared = np.argwhere(a[..., 2] == 0)
    xs, ys = cleared[:, 1] * 4 + 2, cleared[:, 0] * 4 + 2
    check('the lift is cleared only under the lowered triangles (x, y within 16 .. 48)', len(cleared) > 0 and xs.min() >= 16 and xs.max() <= 48 and ys.min() >= 16 and ys.max() <= 48, (len(cleared), xs.min() if len(xs) else None, xs.max() if len(xs) else None))
    check('   the rest of the lift is untouched', int((a[..., 2] == 200).sum()) == 256 - len(cleared))
    check('the step says what it did', any('terrain under floors: 1 terrain points' in s for s in said), said)
    rep2 = TF.apply(final, 'mp_t', col / 'mp_t-world-collision.npz', said.append)
    check('a second run changes nothing more (the lowered point no longer fights the floor)', TF._num(0.25 - TF.DROP) in tm.read_text(encoding='utf8') and TF._num(0.25 - 2 * TF.DROP) not in tm.read_text(encoding='utf8'))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
