"""2026-12-09: volume decals whose Cold War facing differs from BO3's fixed 60 degrees stay LEFT OUT by default, for accuracy (the user: "we
dropped them cause of accuracy"; Gas Station 119 of 267, among them the orange wall-top paint). CWBO3_VOLDECAL_FACING=wide writes the wider
ones (and up to 7 degrees narrower) for a TEST only.
Run: python tests/check_voldecal_facing_20261209.py"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import voldecals  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


def rec(cos):
    return dict(hidden=0, forward_material=None, target_name=0, angle_threshold_cos=cos, u_corners=[0.0, 0.0, 1.0, 1.0],
                v_corners=[0.0, 1.0, 0.0, 1.0], priority=13, edge_feather=[0.0, 0.0, 0.0], half_extents=[0.4, 54.9, 7.9], atlas_rect=[0, 0, 0, 0],
                axes=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], origin=[712.7, -55.2, 22.1])


def facing_reviews(cos):
    _kv, review = voldecals.keys(rec(cos), None)
    return [r for r in review if 'facing' in r]


os.environ.pop('CWBO3_VOLDECAL_FACING', None)
check('default: cos 0.5 (BO3\'s own 60 degrees) written', facing_reviews(0.5) == [])
check('default: cos -0.309 (108 degrees, the orange wall tops) LEFT OUT for accuracy', len(facing_reviews(-0.309)) == 1)
# (12-11, the user: "ensure nothing like that is dropped") a THIN box (this one is 0.8 deep) with a narrower threshold is placed;
# a thick one stays out; up to 70 degrees wide is placed; far wider (the 108-degree wall tops) stays out for accuracy
check('default: cos 0.5592 (56 degrees) on a thin box WRITTEN', facing_reviews(0.5592) == [])
check('default: cos 0.866 (30 degrees) on a thin box WRITTEN', facing_reviews(0.866) == [])
check('default: cos 0.4067 (66 degrees, tyre tracks) WRITTEN', facing_reviews(0.4067) == [])
_r = rec(0.866); _r['half_extents'] = [40.0, 54.9, 7.9]
check('default: cos 0.866 on an 80-unit-deep box LEFT OUT', len([r for r in voldecals.keys(_r, None)[1] if 'facing' in r]) == 1)
os.environ['CWBO3_VOLDECAL_FACING'] = 'wide'
check('test switch wide: cos -0.309 written', facing_reviews(-0.309) == [])
check('test switch wide: cos 0.5592 written', facing_reviews(0.5592) == [])
check('test switch wide: cos 0.6293 (51 degrees) on a thin box written', facing_reviews(0.6293) == [])
os.environ.pop('CWBO3_VOLDECAL_FACING', None)
src = Path(voldecals.__file__).read_text(encoding='utf8')
check('the module says the wide switch is for a test only', 'TEST ONLY, never the default' in src)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
