"""vehicle_poses._blocks_at finds misc_model entities that carry a guid "{...}" line, as a real export writes them, and nothing else.

(2026-12-06, zm_nuke_b) the first pattern skipped every real entity: no posed vehicle was found in the map prefab.
usage: python -I tests/check_vehicle_poses_guid_blocks.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import vehicle_poses as vp  # noqa: E402

PREFAB = '\r\n'.join([
    'iwmap 4', '// entity 0', '{', 'guid "{11111111-2222-3333-4444-555555555555}"', '"classname" "worldspawn"', '// brush 0', '{',
    ' ( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) caulk 64 64 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0', '}', '}',
    '// entity 1', '{', 'guid "{CD89CCE1-9E68-50B9-AE7F-C9D506057BC9}"', 'layer "000_Global/zm_nuke_b vehicles"', '"classname" "misc_model"',
    '"angles" "0 0 0"', '"model" "xmodel_a0fc8e58d895966"', '"origin" "31 -478 -70"', '"static" "1"', '}',
    '// entity 2', '{', 'guid "{7F37DBEA-CDFE-571B-8E66-429C80B8B10D}"', '"classname" "script_model"', '"model" "xmodel_other"', '"origin" "31 -478 -70"', '}',
    '// entity 3', '{', 'guid "{BF05AD5B-F4EA-5011-BB43-AF286B908A70}"', '"classname" "misc_model"', '"model" "xmodel_273954a87d283ce"',
    '"origin" "179.59 110.55 -68.75"', '}', ''])
ok = True
for what, got, want in (
        ('the M151 body at its entity origin (guid line inside)', [h[2] for h in vp._blocks_at(PREFAB, [31.0, -478.0, -70.0])], ['xmodel_a0fc8e58d895966']),
        ('a trailer piece 0.5 units from the entity origin', [h[2] for h in vp._blocks_at(PREFAB, [180.0, 111.0, -69.0])], ['xmodel_273954a87d283ce']),
        ('nothing far away', vp._blocks_at(PREFAB, [5000.0, 0.0, 0.0]), [])):
    good = got == want
    ok &= good
    print(('ok   ' if good else 'FAIL ') + what + ('' if good else ': %r' % (got,)))
s, e, _ = vp._blocks_at(PREFAB, [31.0, -478.0, -70.0])[0]
good = PREFAB[s:e].startswith('{') and PREFAB[s:e].rstrip().endswith('}') and '"model" "xmodel_a0fc8e58d895966"' in PREFAB[s:e] and 'worldspawn' not in PREFAB[s:e]
ok &= good
print(('ok   ' if good else 'FAIL ') + 'the block spans exactly that entity (the model edit stays inside it)')
print('PASS' if ok else 'FAILED')
sys.exit(0 if ok else 1)
