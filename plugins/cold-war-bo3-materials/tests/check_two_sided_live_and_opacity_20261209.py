"""2026-12-09, two fixes of the user's list:
  * Gas Station's siege flag (mcs/mtl_p8_fxanim_gp_flag_usa_01) is two-sided in Cold War but was written one-sided: the techset byte +0x12 says
    'culled'; the running game's pipeline record (+0x2C bit 1, measured per techset: rules/cw_techset_cull_live.json) says two-sided and wins.
    An ordinary opaque techset measured culled stays one-sided.
  * KGB's p9_rus_mat_plastic_01 (t9_rus_mat_plastic_01, class blend, translucent in Cold War): a transparent BO3 type takes the opacity from the
    colour map's alpha, so Cold War's alphaMap is baked there (before: dropped, the plastic drawn opaque).
Run: python tests/check_two_sided_live_and_opacity_20261209.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert as cv, planner  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, str(detail)[-1500:])


def mat(name, imgs):
    row = cv.db_row(name)
    st = {k: dict(value=v, origin='db') for k, v in row[0][2].items()}
    m = cv.finish_material(name, row[0][0], imgs, st)
    m['surface_class'] = row[0][1]
    return m


cull = cv._cull_table()
check('the live table is loaded and wins over +0x12 for the flag techset', cull.get('ca508dc88d196fe') == 0, cull.get('ca508dc88d196fe'))
check('the barrel techset measured culled', cull.get('7e502a95755c915') == 1)
q = cv.plan(mat('mcs/mtl_p8_fxanim_gp_flag_usa_01', dict(colorMap='i_flag_c', normalMap='i_flag_n', glossMap='i_flag_g')))
check('siege flag: two-sided type', 'nocull' in planner.features_of(q['bo3_techset']) and q.get('two_sided') == 'written', (q['bo3_techset'], q.get('two_sided'), q.get('flags')))
q = cv.plan(mat('mc/mtl_p9_ship_barrel_drum_metal_steel_01', dict(colorMap='$white_diffuse', normalMap='i_n', mixMap='i_m', colorMap1='i_c2')))
check('barrel: stays one-sided', 'nocull' not in planner.features_of(q['bo3_techset']), q['bo3_techset'])
m = mat('mc/t9_rus_mat_plastic_01', dict(colorMap='i_t9_rus_mat_plastic_01_c', normalMap='i_t9_rus_mat_plastic_01_n', glossMap='i_t9_rus_mat_plastic_01_g',
                                        alphaMap='i_t9_rus_mat_plastic_01_a'))
q = cv.plan(m)
col = (q.get('slots') or {}).get('colorMap') or {}
check('plastic: a transparent type', 'transparent' in planner.features_of(q['bo3_techset']), q['bo3_techset'])
check('plastic: alphaMap baked into the colour map alpha', col.get('recipe') == 'decal_alpha_pack' and (col.get('params') or {}).get('alpha_image') == 'i_t9_rus_mat_plastic_01_a', col)
check('plastic: no "alphaMap dropped" flag left', not any('alphaMap' in f and 'dropped' in f for f in q.get('flags') or []), q.get('flags'))
check('plastic: said as opacity', any(n.startswith('opacity: alphaMap.r baked') for n in q.get('notes') or []), q.get('notes'))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
