r"""(2026-12-12) TEST switch "Glass panes (test)": Cold War's window glass entities are placed with glass_clip collision.

Raid lost 46 window panes and Drive 8: each is a `glass` entity naming a brush model that the world part exported (<map>_world_bm<N>) but did not
place. glass_entities.py places the model at the entity's origin / angles and moves the pane's brushes from the entity's frame to the map.
Here: a fake package (world report + map prefab) and two glass entities (one turned 90 degrees, one whose model was not exported).
    <Greyhound>\tools\runtime\python.exe -I tests\check_glass_entities_20261212.py
"""
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import entity_translate, glass_entities as G, patch          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:400]))
    ok, bad = ok + bool(cond), bad + (not cond)


def box(hx, hy, hz):
    return [[1, 0, 0, hx], [-1, 0, 0, hx], [0, 1, 0, hy], [0, -1, 0, hy], [0, 0, 1, hz], [0, 0, -1, hz]]


ROWS = [
    dict(list='entities', index=10, keys=dict(classname='glass', type='t9_glass_dirty_mp'), origin=[100.0, 200.0, 50.0], angles=[0.0, 0.0, 0.0],
         brush_model=1, brushes=[dict(planes=box(0.5, 25, 34))]),
    dict(list='entities', index=11, keys=dict(classname='glass', type='t9_glass_dirty_mp'), origin=[-40.0, 0.0, 0.0], angles=[0.0, 90.0, 0.0],
         brush_model=2, brushes=[dict(planes=box(0.5, 25, 34))]),
    dict(list='entities', index=12, keys=dict(classname='glass', type='t9_glass_clean_01'), origin=[0.0, 0.0, 0.0], angles=[0.0, 0.0, 0.0],
         brush_model=9, brushes=[dict(planes=box(0.5, 25, 34))]),
    dict(list='entities', index=13, keys=dict(classname='trigger_multiple'), origin=[0.0, 0.0, 0.0], angles=[0.0, 0.0, 0.0]),
]

# the plane maths
p = G.to_world([1, 0, 0, 0.5], [100, 200, 50], [0, 0, 0])
check('a plane moves with the origin (x = 0.5 at origin 100 -> x = 100.5)', abs(p[0] - 1) < 1e-9 and abs(p[3] - 100.5) < 1e-9, p)
p = G.to_world([1, 0, 0, 0.5], [-40, 0, 0], [0, 90, 0])
check('a plane turns with yaw 90 (+x face -> +y face at y = 0.5)', abs(p[1] - 1) < 1e-9 and abs(p[0]) < 1e-9 and abs(p[3] - 0.5) < 1e-9, p)

tmp = Path(tempfile.mkdtemp(prefix='cw_glass_'))
try:
    final = tmp / 'mp_test_bo3_package'
    (final / 'report' / 'world').mkdir(parents=True)
    (final / 'report' / 'world' / 'world_report.json').write_text(json.dumps(dict(models=[
        dict(model='mp_test_world_bm1', brush_model=1), dict(model='mp_test_world_bm2', brush_model=2), dict(model='mp_test_world_xm1_y1', brush_model=0)])),
        encoding='utf8')
    master = final / 'bo3' / 'map_source' / '_prefabs' / 'cold_war' / 'mp_test' / 'mp_test_cold_war.map'
    master.parent.mkdir(parents=True)
    master.write_bytes(b'iwmap 4\r\n"000_Global" flags  active\r\n// entity 0\r\n{\r\n"classname" "worldspawn"\r\n}\r\n')
    entity_translate.rows_for = lambda cache, say=print, zone=None: (ROWS, 'test rows')
    said = []
    import os
    os.environ['CWBO3_GLASS'] = 'solid'          # the first version (pane models + glass_clip): CWBO3_GLASS=solid
    led = G.apply(final, 'mp_test', tmp / 'cache', say=said.append)
    check('3 glass entities seen, 2 placed (the third pane was not exported)', led and led['glass'] == 3 and led['placed'] == 2, led)
    check('   the missing one is said', any('brush model 9' in s and '!!' in s for s in said), said)
    pf = master.parent / 'glass' / 'mp_test_cw_glass.map'
    check('the glass prefab is written', pf.is_file())
    t = pf.read_text(encoding='utf8')
    check('   two misc_models of the exported panes', t.count('"classname" "misc_model"') == 2 and '"model" "mp_test_world_bm1"' in t and '"model" "mp_test_world_bm2"' in t, t[:600])
    check('   at their entity origins, the turned one with its angles', '"origin" "100 200 50"' in t and '"angles" "0 90 0"' in t, t)
    check('   2 brushes, every side glass_clip', t.count('// brush') == 2 and t.count(' glass_clip ') == 12, t.count(' glass_clip '))
    check('   CRLF like every iwmap file', b'\r\n' in pf.read_bytes() and b'\r\r' not in pf.read_bytes())
    planes = []          # each side's plane from its three points: (p3 - p1) x (p2 - p1) = outward normal (entity_translate.side)
    for m3 in re.findall(r'\( (\S+) (\S+) (\S+) \) \( (\S+) (\S+) (\S+) \) \( (\S+) (\S+) (\S+) \)', t):
        a, b, c = [tuple(float(x) for x in m3[i:i + 3]) for i in (0, 3, 6)]
        u, v = [c[i] - a[i] for i in range(3)], [b[i] - a[i] for i in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        L = sum(x * x for x in n) ** 0.5
        n = tuple(x / L for x in n)
        planes.append((round(n[0], 4), round(n[1], 4), round(n[2], 4), round(sum(n[i] * a[i] for i in range(3)), 3)))
    first = planes[:6]
    check("   the first pane's brush sits at the pane: x 99.5 .. 100.5, y 175 .. 225, z 16 .. 84",
          {(1.0, 0.0, 0.0, 100.5), (-1.0, 0.0, 0.0, -99.5), (0.0, 1.0, 0.0, 225.0), (0.0, -1.0, 0.0, -175.0), (0.0, 0.0, 1.0, 84.0),
           (0.0, 0.0, -1.0, -16.0)} == {tuple(0.0 if abs(x) < 1e-9 else x for x in q) for q in first}, first)
    second = planes[6:12]
    check("   the turned pane's brush is turned: thin along y (-0.5 .. 0.5), wide along x (-65 .. -15)",
          {(0.0, 1.0, 0.0, 0.5), (0.0, -1.0, 0.0, 0.5), (-1.0, 0.0, 0.0, 65.0), (1.0, 0.0, 0.0, -15.0)} <= {tuple(0.0 if abs(x) < 1e-9 else x for x in q) for q in second}, second)
    m = master.read_text(encoding='utf8')
    check('the map prefab places it once, in its own layer', m.count('mp_test_cw_glass.map') == 1 and 'mp_test glass (TEST)' in m)
    G.apply(final, 'mp_test', tmp / 'cache', say=said.append)
    check('   running it again does not place it twice', master.read_text(encoding='utf8').count('mp_test_cw_glass.map') == 1)
    check('report/glass.json is written', json.loads((final / 'report' / 'glass.json').read_text(encoding='utf8'))['placed'] == 2)
    check('"glass" is a patch step that prepares the game files', 'glass' in patch.STEPS and 'glass' in patch.GAME_FILE_STEPS)

    # (2026-12-13) BREAKABLE (the switch's first setting): one BO3 glass entity per pane brush, Treyarch's way (mp_combine window prefab)
    os.environ['CWBO3_GLASS'] = '1'
    check('CWBO3_GLASS=1 means breakable, solid means the first version, unset means BREAKABLE (default since 12-13), 0 means off',
          G.mode() == 'breakable' and (os.environ.update(CWBO3_GLASS='solid') or G.mode()) == 'solid'
          and (os.environ.pop('CWBO3_GLASS') and G.mode()) == 'breakable' and (os.environ.update(CWBO3_GLASS='0') or G.mode()) is None)
    os.environ['CWBO3_GLASS'] = '1'
    final2 = tmp / 'mp_test2_bo3_package'
    (final2 / 'report' / 'world').mkdir(parents=True)
    master2 = final2 / 'bo3' / 'map_source' / '_prefabs' / 'cold_war' / 'mp_test2' / 'mp_test2_cold_war.map'
    master2.parent.mkdir(parents=True)
    master2.write_bytes(b'iwmap 4\r\n"000_Global" flags  active\r\n// entity 0\r\n{\r\n"classname" "worldspawn"\r\n}\r\n')
    said2 = []
    led2 = G.apply(final2, 'mp_test2', tmp / 'cache', say=said2.append)
    t2 = (master2.parent / 'glass' / 'mp_test2_cw_glass.map').read_text(encoding='utf8')
    nb = sum(1 for r in ROWS if (r.get('keys') or {}).get('classname') == 'glass' and r.get('brushes'))
    check('breakable: every pane with brushes is placed, its model not needed', led2['how'] == 'breakable' and led2['placed'] == nb, led2)
    check('   one glass entity per brush, type glass_t7_clear_mp', t2.count('"classname" "glass"') == led2['brushes'] and t2.count('"type" "glass_t7_clear_mp"') == led2['brushes'], t2[:500])
    check('   every brush side is t7_glass_dirty_streaks (no glass_clip, no pane model)', ' glass_clip ' not in t2 and 'misc_model' not in t2
          and t2.count(' t7_glass_dirty_streaks ') == 6 * led2['brushes'], t2.count(' t7_glass_dirty_streaks '))
    check('   the brush sits inside its glass entity (entity, then its brush)', '"classname" "glass"' in t2 and '// brush 0' in t2)
    check('   the export line says breakable', any('BREAKABLE BO3 glass' in s for s in said2), said2)
    app = card_text()
    if app:
        check('the export card has the switch "Glass panes": Breakable (default) / Off / Solid', '"CWBO3_GLASS", "Glass panes", [["", "Breakable (default)"], ["0", "Off"], ["solid", "Solid panes (do not break)"]]' in app)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
