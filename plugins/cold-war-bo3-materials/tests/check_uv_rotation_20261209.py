"""2026-12-09: Cold War's layer UV rotation (rotateUVs1..3, radians) is written to BO3's uvRotationRate.. fields (degrees).
BO3's micro-tile blend / mix types define rotateUVs_k = radians( <uvRotationRate..> ) (micro_tile_mix_base.techsetdef); the converter could not
run that formula backwards, so every layer rotation was dropped ("rotateUVsN read but not written"). Run: python tests/check_uv_rotation_20261209.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert, planner  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


f, fn = convert._expr_fn('radians( <uvRotationRate> )')
check('radians formula parses', f == 'uvRotationRate' and fn is not None and abs(fn(90.0) - 1.5707963) < 1e-6, (f, fn))
check('other function names still refused', convert._expr_fn('sqrt( <x> )') == (None, None))
c = next(k for k in planner.BO3_T['lit_micro_tile_blend_plus']['constants'] if k['name'] == 'rotateUVs1')
inv = convert.invert_components(c['components'], [1.5707963])
check('90 degrees from pi/2', inv and abs(float(inv[0]['uvRotationRate']) - 90.0) < 0.01, inv)
inv = convert.invert_components(c['components'], [-0.401])
check('negative angle', inv and abs(float(inv[0]['uvRotationRate']) + 22.9756) < 0.01, inv)
q = dict(bo3_techset='lit_micro_tile_triple_mix_advanced', constants={}, flags=[])
m = dict(settings={'rotateUVs1': {'value': [1.5707963]}, 'rotateUVs2': {'value': [0.0]}, 'rotateUVs3': {'value': [0.785398]}})
done = convert.copy_named_constants(q, m)
check('three layers written', set(done) == {'rotateUVs1', 'rotateUVs2', 'rotateUVs3'} and abs(float(q['constants']['uvRotationRate2']) - 45.0) < 0.01, q)
check('no read-but-not-written flag left', not any('rotateUVs' in x for x in q['flags']), q['flags'])
q = dict(bo3_techset='lit_micro_tile_blend_plus', constants={'uvRotationRate': '12'}, flags=[])
convert.copy_named_constants(q, dict(settings={'rotateUVs1': {'value': [1.5707963]}}))
check('a field already set is kept', q['constants']['uvRotationRate'] == '12', q)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
