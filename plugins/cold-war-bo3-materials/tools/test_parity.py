"""Every Nuketown material must get the same plan from the plugin as from the reviewed planner (techset_map v2)."""
import json
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import planner  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _local import folder  # noqa: E402
MAP = folder('techset_map', sys.argv[1] if len(sys.argv) > 1 else None, 'the techset_map review folder')
ref = {p['name']: p for p in json.loads((MAP / 'review_20261124' / 'v2' / 'material_plan.json').read_text(encoding='utf8'))}
mats = []
for s in ('cw/materials.json', 'plan/materials_extended.json'):
    mats += json.loads((MAP / s).read_text(encoding='utf8'))['materials']
bad, n, seen = [], 0, set()
for m in mats:
    if m['name'] in seen:
        continue
    seen.add(m['name'])
    m = dict(m, techset='%x' % (int(m['techset'], 16) & 0x0fffffffffffffff))
    got, want = planner.plan_material(m), ref[m['name']]
    n += 1
    for k in ('status', 'bo3_techset', 'slots', 'constants', 'bake', 'flags'):
        if got.get(k) != want.get(k):
            bad.append((m['name'], k, got.get(k), want.get(k)))
            break
print(f'{n} materials compared, {len(bad)} differ')
for b in bad[:8]:
    print('  ', b[0], b[1], str(b[2])[:160], '| want', str(b[3])[:160])
sys.exit(bool(bad))
