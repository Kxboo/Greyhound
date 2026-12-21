"""2026-12-03 (mp_miami black / white sea): a water_shore sea must never leave the constants water_shore_base divides by at 0, and Cold War's
foamCtrlMap must not go to BO3's controlMap (it tiles at world-unit UVs and blends the sea to the white shore colour)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert


def test_ocean_base_constants_nonzero():
    c = convert.OCEAN_BASE_CONSTANTS
    for k in ('cg14_x', 'cg14_y', 'cg14_w', 'cg15_w', 'cg17_x'):
        assert float(c[k]) != 0, k
    for k in ('colorTint1', 'colorTint2', 'colorTint3', 'colorTint4', 'backlightScatterColor'):
        assert len(c[k].split()) == 4 and c[k] != '1 1 1 1', k


def test_foam_control_not_bo3_control_map():
    assert 'foamCtrlMap' not in convert.OCEAN_SLOTS
    assert 'controlMap' not in convert.OCEAN_SLOTS.values()
    assert convert.OCEAN_CONTROL_MAP == '$black'


if __name__ == '__main__':
    test_ocean_base_constants_nonzero(); test_foam_control_not_bo3_control_map(); print('ocean constants: ok')
