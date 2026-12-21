r"""(2026-12-13) Cold War's cut-out grass stays cut-out in Black Ops 3, and a built-in all-white alphaMap is not reported as lost.

mp_drive p9_vnm_rice_paddy_berm_grass_01 (and the river / wheat grass) drew as SOLID cards: their Cold War family is alpha-tested and they carry
a thicknessMap, so the backlit rule made them opaque lit_backlit and dropped their alphaMap. Now: backlit_alphatest -> fxanim_backlit_alphatest
(BO3's backlit alpha-test type), the alphaMap baked into colorMap.a by convert.alpha_cutout. 14 more materials of mp_drive were flagged
"alphaMap ... dropped" for Cold War's built-in $white_reveal (no cut-out at all): now a note that nothing is lost.
Fixture: the three Cold War material records as the converter reads them from the game files (tests/fixtures/backlit_cutout_materials_20261213.json).
    <Greyhound>\tools\runtime\python.exe -I tests\check_backlit_cutout_20261213.py
"""
import json
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import convert, planner          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:400]))
    ok, bad = ok + bool(cond), bad + (not cond)


mats = json.loads((PLUGIN / 'tests' / 'fixtures' / 'backlit_cutout_materials_20261213.json').read_text(encoding='utf8'))
check('the backlit cut-out family exists and forbids see-through types', planner.RULES['families'].get('backlit_alphatest', {}).get('forbid_features') == ['transparent'])
for name in ('mtl_p9_vnm_rice_paddy_berm_grass_01', 'mtl_p9_foliage_grass_wheat_01_leaves_alpha'):
    m = mats[name]
    q = planner.plan_material(m)
    check('%s: family backlit_alphatest -> fxanim_backlit_alphatest (was opaque lit_backlit*)' % name,
          q.get('rule_family') == 'backlit_alphatest' and q.get('bo3_techset') == 'fxanim_backlit_alphatest', (q.get('rule_family'), q.get('bo3_techset'), q.get('flags')))
    check('   its alphaMap is handed to the bake (flagged as no slot)', any('alphaMap' in f and 'has no slot' in f for f in q.get('flags', [])), q.get('flags'))
    q2 = convert.alpha_cutout(dict(q, slots=dict(q.get('slots') or {})), m)
    col = (q2.get('slots') or {}).get('colorMap') or {}
    check('   the cut-out is baked into colorMap alpha (recipe decal_alpha_pack with its alphaMap)', col.get('recipe') == 'decal_alpha_pack' and col.get('params', {}).get('alpha_image') == m['images']['alphaMap'], col)
m = mats['mtl_p9_usa_trash_debris_plastic_02']
q = planner.plan_material(m)
check('a built-in $white_reveal alphaMap is not reported as dropped', not any('alphaMap' in f and 'dropped' in f for f in q.get('flags', [])), q.get('flags'))
check('   it is a note: nothing lost', any('built-in $white_reveal (no cut-out): nothing lost' in n for n in q.get('notes', [])), q.get('notes'))
check('   and the material keeps its type family (not made cut-out)', q.get('rule_family') != 'backlit_alphatest' and 'alphatest' not in planner.features_of(q.get('bo3_techset') or 'lit'))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
