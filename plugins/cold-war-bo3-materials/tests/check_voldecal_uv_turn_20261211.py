r"""(2026-12-11) Volume decals whose texture is turned on the decal are placed with the decal BOX turned instead (voldecals.align_uv):
Black Ops 3's uvBaseAndScale holds an offset and a scale only. Made-up decals turned 90, 180, -90 and 30 degrees -> at random points the
turned box gives the same texture coordinates as Cold War's; quarter / half turns keep the footprint; the reveal grid turns with it;
an axis-aligned decal is unchanged; a sheared one is still left out.
    <Greyhound>\tools\runtime\python.exe -I tests\check_voldecal_uv_turn_20261211.py
"""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import voldecals as V          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def make(deg, h1=40.0, h2=15.0, su=2.0, sv=3.0):
    """a decal whose texture is turned by deg inside its box (u grows along angle deg of the box plane)"""
    t = math.radians(deg)
    A = [[su / (2 * h1) * math.cos(t) * (2 * h1) / (2 * h1), 0], [0, 0]]
    # texture: u = 0.5 + p.(cos t, sin t) * su_per_unit, v = 0.25 + p.(-sin t, cos t) * sv_per_unit
    ku, kv = 0.05, 0.07
    def uv(x, y):
        return (0.5 + ku * (math.cos(t) * x + math.sin(t) * y), 0.25 + kv * (-math.sin(t) * x + math.cos(t) * y))
    corners = [uv(sx * h1, sy * h2) for sx, sy in ((-1, -1), (-1, 1), (1, -1), (1, 1))]
    d = dict(index=0, axes=[[0, 0, -1], [1, 0, 0], [0, -1, 0]], origin=[10, 20, 30], half_extents=[5, h1, h2], edge_feather=[0.8, 0.9, 0.7],
             u_corners=[c[0] for c in corners], v_corners=[c[1] for c in corners], priority=1, angle_threshold_cos=0.5, atlas_rect=[0, 0, 8 / 64, 8 / 64])
    return d, uv


def uv_new(e, xp, yp):
    g = e['half_extents']
    i, j = (xp / g[1] + 1) / 2, (yp / g[2] + 1) / 2
    return (e['u_corners'][0] + i * (e['u_corners'][2] - e['u_corners'][0]), e['v_corners'][0] + j * (e['v_corners'][1] - e['v_corners'][0]))


for deg in (90, 180, -90, 30):
    d, uv = make(deg)
    e, note = V.align_uv(d)
    t = e.get('turned') or {}
    c, s = t.get('cos', 1), t.get('sin', 0)
    worst = 0
    for _ in range(200):
        g = e['half_extents']
        xp, yp = random.uniform(-g[1], g[1]), random.uniform(-g[2], g[2])
        x, y = c * xp - s * yp, s * xp + c * yp
        a, b = uv(x, y), uv_new(e, xp, yp)
        worst = max(worst, abs(a[0] - b[0]), abs(a[1] - b[1]))
    check('%d degrees: the turned box gives the same texture (worst %.1e)' % (deg, worst), note and worst < 1e-6, note)
    su, sv = e['u_corners'][2] - e['u_corners'][0], e['v_corners'][1] - e['v_corners'][0]
    check('%d degrees: axis-aligned positive scale' % deg, su > 0 and sv > 0 and abs(e['u_corners'][1] - e['u_corners'][0]) < 1e-9, (su, sv))
    if deg % 90 == 0:
        check('%d degrees: exact, footprint kept' % deg, t.get('exact') and sorted(e['half_extents'][1:]) == sorted(d['half_extents'][1:]), e['half_extents'])
    else:
        check('%d degrees: said as an approximate turn' % deg, 'approx_turn' in (note or ''), note)
d, uv = make(90)
e, _ = V.align_uv(d)
mask = list(range(64))
m2 = V.turn_mask(mask, 8, e)
check('a quarter turn moves every reveal cell, keeps every value once', sorted(m2) == mask and m2 != mask)
d0, _ = make(0)
e0, n0 = V.align_uv(d0)
check('an axis-aligned decal is left as it is', e0 is d0 and n0 is None)
d, _ = make(90)
d['u_corners'][2] += 3.0
d['u_corners'][3] += 3.0
e, n = V.align_uv(d)
check('a sheared decal is not turned (left out as before)', n is None)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
