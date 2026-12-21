r"""(2026-12-11) Two Nuketown reports from a user:
  - "glass material issues being overlayed": the bus's glass_reflection (family forward_lit_transparent) came out OPAQUE
    (lit_micro_tile_blend_plus, black) -> the transparent family now requires a transparent type and never an emissive one;
  - "radiant tool materials appearing in game" on the stove / ceiling fan: Cold War materials with Black Ops 3's own names (mtl_p7_*)
    -> written as cw_mtl_p7_* (convert.bo3_material_name, the one name the models and GDTs both use).
    <Greyhound>\tools\runtime\python.exe -I tests\check_glass_and_p7_names_20261211.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert, planner          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


rf = planner.RULES['families']['forward_lit_transparent']
for need in ({'colorMap'}, {'colorMap', 'normalMap'}, {'colorMap', 'normalMap', 'glossMap'}, {'colorMap', 'tintMask'}):
    c = [x[3] for x in planner.pick_target('forward_lit_transparent', need, rf)]
    check('transparent family %s -> a transparent type (%s)' % (sorted(need), c[0] if c else None),
          bool(c) and all('transparent' in planner.features_of(t) and 'emissive' not in planner.features_of(t) for t in c), c[:4])
check('lit_micro_tile_blend_plus (opaque) is never a transparent-family choice',
      all(x[3] != 'lit_micro_tile_blend_plus' for x in planner.pick_target('forward_lit_transparent', {'colorMap'}, rf)))
for n, want in (('mc/mtl_p7_con_dark_grey', 'cw_mtl_p7_con_dark_grey'), ('mc/mtl_p7_zm_tra_stove_kitchen_black', 'cw_mtl_p7_zm_tra_stove_kitchen_black'),
                ('mc/water_cutaway', 'cw_water_cutaway'), ('mc/mtl_p9_nt6_mailbox_box_01', 'mtl_p9_nt6_mailbox_box_01')):
    check('%s -> %s' % (n, want), convert.bo3_material_name(n) == want, convert.bo3_material_name(n))
check('names stay within the linker\'s 63 characters', len(convert.bo3_material_name('mc/mtl_p7_' + 'x' * 80)) <= 63)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
