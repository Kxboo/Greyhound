"""2026-12-07 (mp_icbm warning beacons): Cold War glass with no picture of its own and a real colorTint (the red / white beacon domes) must be
BO3's glass_colorswatch_tile (tint shown), not glass_nocolor (tint hidden); clear glass stays glass_nocolor; glass with a picture is glass."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert, planner


def q_of(img, tint, amount='0.9'):
    return dict(bo3_techset='glass_nocolor', status='exact', slots={'colorMap': {'cw_image': img}},
                constants={'colorTint': tint, 'specAmount': amount}, notes=[], flags=[])


def test_red_dome_is_colorswatch():
    q = convert.glass_keeps_colour(q_of('$white_diffuse', '0.313726 0.031372 0.000000 1'))
    assert q['bo3_techset'] == convert.TINTED_GLASS, q['bo3_techset']
    assert q['constants']['colorTint'].startswith('0.313726') and q['constants']['specAmount'] == '0.9'
    assert all(q['constants'][k] == '1' for k in ('cg00_x', 'cg00_y', 'cg00_z', 'cg00_w'))
    fields = {f for c in planner.BO3_T[convert.TINTED_GLASS]['constants'] for f in c.get('gdt_fields') or ()}
    assert {'colorTint', 'specAmount', 'cg00_x', 'cg00_y', 'cg00_z', 'cg00_w'} <= fields, fields


def test_clear_glass_stays_nocolor():
    assert convert.glass_keeps_colour(q_of('$white_diffuse', '0.000000 0.000000 0.000000 1'))['bo3_techset'] == 'glass_nocolor'
    assert convert.glass_keeps_colour(q_of('$white_diffuse', '0.010000 0.010000 0.010000 1'))['bo3_techset'] == 'glass_nocolor'


def test_picture_glass_is_glass():
    assert convert.glass_keeps_colour(q_of('t9_glass_frosted_02_c', '1 1 1 1'))['bo3_techset'] == 'glass'


def test_slots_same_as_nocolor():
    tex = lambda t: sorted(x.get('gdt_field') for x in planner.BO3_T[t]['textures'])
    assert tex(convert.TINTED_GLASS) == tex('glass_nocolor')


if __name__ == '__main__':
    test_red_dome_is_colorswatch(); test_clear_glass_stays_nocolor(); test_picture_glass_is_glass(); test_slots_same_as_nocolor()
    print('tinted glass: ok')
