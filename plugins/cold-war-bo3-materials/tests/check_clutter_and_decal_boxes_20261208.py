r"""Checks for the 12-08 night fixes (Gas Station: "blending still rough", pebble patches floating in game):
  1. terrain decal boxes laid on the drawn ground's plane, thin (terrain_decals.plane_box)
  2. Cold War's placed clutter as static rows, never twice (clutter.rows) and wired into the export / patch
  3. the skirt bend is off unless asked (skirts.BEND)
    python tests\check_clutter_and_decal_boxes_20261208.py
"""
import importlib
import json
import math
import os
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
bad = 0


def say(ok, text):
    global bad
    bad += not ok
    print('%-4s %s' % ('ok' if ok else 'BAD', text))


# 1. plane_box: a 20-degree slope, the rectangle along +x (not turned) and along a diagonal (turned)
from cwbo3 import terrain_decals as TD  # noqa: E402
c1, c2 = math.tan(math.radians(20)), 0.1
zf = lambda x, y: 100.0 + c1 * (np.asarray(x) - 50.0) + c2 * (np.asarray(y) - 20.0)  # noqa: E731
for turned, (ux, uy) in ((False, (1.0, 0.0)), (True, (math.sqrt(0.5), math.sqrt(0.5)))):
    L, W = 128.0, 32.0
    (_x, _y, cz), (f, l, u), half, slope, miss = TD.plane_box(zf, 50.0, 20.0, ux, uy, L, W, turned)
    n = np.array([-c1, -c2, 1.0]) / np.linalg.norm([-c1, -c2, 1.0])
    corners = [(50 + sx * L * ux - sy * W * uy, 20 + sx * L * uy + sy * W * ux) for sx in (-1, 1) for sy in (-1, 1)]
    inside = all(abs(np.dot(np.array([x - 50, y - 20, float(zf(x, y)) - cz]), a)) <= h + 1e-6 for x, y in corners for a, h in ((l, half[1]), (u, half[2])))
    say(abs(cz - 100.0) < 1e-6 and miss < 1e-6 and abs(half[0] - TD.DRAWN_MARGIN) < 1e-6 and np.allclose(f, -n) and abs(np.dot(l, n)) < 1e-9
        and abs(np.dot(u, n)) < 1e-9 and inside,
        'decal box on a %s sloped plane: centre on the ground, %g thick (margin only), axes in the plane, every corner inside%s' % (
            '20-degree', 2 * half[0], ' (turned picture)' if turned else ''))
bump = lambda x, y: zf(x, y) + 3.0 * np.sin(np.asarray(x) / 20.0)  # noqa: E731
r = TD.plane_box(bump, 50.0, 20.0, 1.0, 0.0, 128.0, 32.0, False)
say(r is not None and 2.5 < r[4] < 3.5 and abs(r[2][0] - (r[4] + TD.DRAWN_MARGIN)) < 1e-6, 'a bumpy ground makes the box exactly as thick as the bumps + the margin')
say(TD.plane_box(lambda x, y: np.full(np.shape(x), np.nan), 0, 0, 1, 0, 10, 10, False) is None, 'no drawn ground under a decal: no plane box (the straight-down box is used, said)')

# 2. clutter rows
from cwbo3 import clutter  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    cache = Path(td)
    (cache / 'source').mkdir()
    doc = dict(schema=clutter.SCHEMA, models=['can', 'rock'], instances=[[0, 0, 0, 0, 0, 0, 0, 1, 1.0], [0, 100, 0, 0, 0, 0, 0, 1, 1.2],
                                                                       [1, 0.5, 0, 0, 0, 0, 0, 1, 1.0], [1, 300, 0, 0, 0, 0, 0, 1, 1.0]], procedural=[dict(model='grass', rules=[3])])
    (cache / 'source' / clutter.FILE).write_text(json.dumps(doc), encoding='utf8')
    names = ['can', 'tree']
    existing = [[0, 0.4, 0.0, 0.0, 0, 0, 0, 1, 1.0], [1, 300, 0, 0, 0, 0, 0, 1, 1.0]]
    rows, led = clutter.rows(cache, names, existing)
    say(led['already_placed'] == 1 and led['added'] == 3 and names == ['can', 'tree', 'rock'] and [r[0] for r in rows] == [0, 2, 2]
        and abs(rows[0][8] - 1.2) < 1e-9 and len(rows[0]) == 11,
        'clutter: an instance with the same model within %g units is not placed twice; another model there or a new model is added (static row of 11)' % clutter.SAME_SPOT)
    say(clutter.layer('mp_x', 'p8_cactus_vista_optimized').endswith('clutter (vista)') and clutter.layer('mp_x', 'oil_can') == '000_Global/mp_x clutter',
        'clutter layers: vista models on their own layer')
src = (HERE / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
say('clutter.rows(cache' in src and "d['clutter'] = dict(led, start=" in src and 'clutter.layer(name, nm)' in src and 'clutter.build(cache, say)' in src
    and 'd = instances(cache)          # (2026-12-08) with the clutter rows' in src,
    'clutter wired into the export: placements, static model limit, prefab layers, read before the parts')
from cwbo3 import patch  # noqa: E402
say('clutter' in patch.STEPS and hasattr(patch, 'clutter_step') and hasattr(patch, 'fetch_models'), 'patch step "clutter" (models made like attached parts)')
from cwbo3 import gamepictures  # noqa: E402
probe = gamepictures.probe_folder()
# (2026-12-10) a fresh install has no reader folder until its first "Prepare": then only the bundled zip below is checked
if probe is not None:
    say((probe / 'cw_clutter.py').is_file(), 'the offline toolkit has cw_clutter.py (%s)' % probe)
mk = HERE.parent / 'cold-war-mapkit' / 'offline_toolkit.zip'
if mk.is_file():
    with zipfile.ZipFile(mk) as z:
        say(any(n.replace('\\', '/').endswith('cw_offline_probe/cw_clutter.py') for n in z.namelist()), 'the Map Kit\'s offline_toolkit.zip ships cw_clutter.py')

# 3. the skirt bend
os.environ.pop('CWBO3_SKIRT_BEND', None)
import cwbo3.skirts as sk  # noqa: E402
importlib.reload(sk)
off = sk.BEND is False
os.environ['CWBO3_SKIRT_BEND'] = 'on'
importlib.reload(sk)
on = sk.BEND is True
os.environ.pop('CWBO3_SKIRT_BEND', None)
importlib.reload(sk)
say(off and on, 'skirt bend off by default, CWBO3_SKIRT_BEND=on turns it on')
sys.exit(1 if bad else 0)
