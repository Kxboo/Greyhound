"""The hidden 'spawned by the game' script models go to <map>_cw_spawned.map, which the map prefab does not place; placed models stay.

(2026-12-06, zm_nuke_b "G_Spawn: no free entities": BO3 has 1,024 game entities; 703 hidden script models filled them, as on mp_miami 12-03.)
usage: python -I tests/check_spawned_prefab.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import mapexport as me  # noqa: E402

ok = True
with tempfile.TemporaryDirectory() as td:
    cache = Path(td) / 'cache'
    (cache / 'source').mkdir(parents=True)
    row = lambda i, x: [i, x, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, -1, 0]
    (cache / 'source' / 'instances.json').write_text(json.dumps(dict(names=['static_prop', 'spawned_prop'], rows=dict(static=[row(0, 0.0)], entity=[row(1, 100.0), row(1, 200.0)]))), encoding='utf8')
    path = Path(td) / 'out' / 'zm_test_cold_war.map'
    groups = {}
    written, left = me.cold_war_prefab(path, 'zm_test', cache, {'static_prop': 'static_prop', 'spawned_prop': 'spawned_prop'}, ['_prefabs/x.map'], groups=groups)
    m = path.read_text(encoding='utf8')
    sp = path.with_name('zm_test_cw_spawned.map')
    s = sp.read_text(encoding='utf8') if sp.is_file() else ''
    for what, cond in (('the static model stays in the map prefab', m.count('"model" "static_prop"') == 1),
                       ('no hidden spawned model is placed by the map prefab', '"targetname" "cw_spawned"' not in m and 'spawned by the game' not in m),
                       ('both hidden spawned models are in <map>_cw_spawned.map', s.count('"targetname" "cw_spawned"') == 2 and s.startswith('iwmap 4')),
                       ('the map prefab does not place <map>_cw_spawned.map', '_cw_spawned' not in m),
                       ('nothing counted as left out, all 3 written', written == 3 and not left),
                       ('the group ledger still has them (hidden)', groups.get('cw_spawned', {}).get('count') == 2)):
        ok &= bool(cond)
        print(('ok   ' if cond else 'FAIL ') + what)
print('PASS' if ok else 'FAILED')
sys.exit(0 if ok else 1)
