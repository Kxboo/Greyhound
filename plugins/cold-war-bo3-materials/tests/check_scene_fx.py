"""2026-12-07 (mp_icbm warning beacons: the beam that sweeps the wall is an effect the spin clip carries on the reflector bone).
scene_fx: a bone that turns steadily is a spin (rate, axis, whole-ms element life), a pan or a still bone is not; the effect copy lives and
turns as asked; the effect sits on the bone (the beacon's bulb, 5.5 units out along the beacon's axis)."""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import scene_fx          # noqa: E402


def _clip(angles_deg, axis=(0, 0, 1)):
    """F frames of one bone (index 0) turning by angles_deg about axis, at (0, 0, 5.5)"""
    ax = np.array(axis, float) / np.linalg.norm(axis)
    Q = np.array([[list(ax * math.sin(math.radians(a) / 2)) + [math.cos(math.radians(a) / 2)]] for a in angles_deg])
    P = np.zeros((len(angles_deg), 1, 3))
    P[:, 0, 2] = 5.5
    return P, Q


def test_beacon_spin():
    P, Q = _clip([-360.0 * f / 38 for f in range(39)])          # clockwise seen from +Z, one turn in 38 frames at 30 a second
    m = scene_fx.spin_of(P, Q, 0, 38, 30.0)
    assert m['kind'] == 'spin', m
    assert np.allclose(m['axis'], (0, 0, -1), atol=1e-6), m['axis']
    assert abs(m['deg_per_s'] - 360 / (38 / 30)) < 0.01 and abs(m['turns'] - 1) < 1e-6
    assert scene_fx.life_ms(m['clip_ms'], m['turns']) == (3800, 3.0)


def test_pan_and_still_are_not_spins():
    P, Q = _clip([17 * math.sin(2 * math.pi * f / 540) for f in range(541)])
    assert scene_fx.spin_of(P, Q, 0, 540, 30.0)['kind'] == 'other'
    P, Q = _clip([0.0] * 10)
    assert scene_fx.spin_of(P, Q, 0, 9, 30.0)['kind'] == 'still'


ELEM = ('{\n\tname "%s";\n\tspawnLooping 100 0;\n\tspawnLoopingSpawnCount 1 0;\n\tspawnOneShot 100 0;\n\tspawnDelayMsec 0 0;\n'
        '\tlifeSpanMsec 100 0;\n\tspawnAngleYaw 0 0;\n\tangleVelYaw 0 0;\n\tlightFovGraph 90\n}\n')


def test_slices_seamless():
    sl = scene_fx.slices(3800, -284.2105)
    assert len(sl) == 24, len(sl)          # 3 turns in 45-degree pieces
    assert sl[0][0] == 0 and sum(s[1] for s in sl) == 3800
    for (b0, l0, a0), (b1, _l1, a1) in zip(sl, sl[1:]):
        assert b0 + l0 == b1 and abs(a0 + -284.2105 * l0 / 1000.0 - a1) < 1e-6          # each piece ends where the next begins
        assert abs(-284.2105 * l0 / 1000.0) <= 45.0 + 0.5


def test_spin_efx():
    src = 'iwfx 3\n\n\tefPriority 45;\n' + ELEM % 'looping_dynamicLight2_0' + ELEM % 'looping_lensFlare_0'
    out = scene_fx.spin_efx(src, 3800, -284.2105)
    assert out.startswith('iwfx 3\n\n\tefPriority 45;\n')
    assert out.count('\tname ') == 48 and '\tname "looping_dynamicLight2_0_s23";' in out and '\tname "looping_lensFlare_0_s00";' in out
    assert out.count('\tspawnLooping 3800 0;') == 48 and out.count('\tangleVelYaw -284.2105 0;') == 48
    assert '\tspawnDelayMsec 0 0;' in out and '\tspawnDelayMsec 158 0;' in out and '\tlifeSpanMsec 158 0;' in out
    assert '\tspawnAngleYaw -44.9053 0;' in out          # slice 1 starts 158 ms in: -284.2105 * 0.158
    assert out.count('\tlightFovGraph 90') == 48
    try:
        scene_fx.spin_efx('iwfx 3\n{\n\tname "x";\n}\n', 3800, 1.0)
    except ValueError:
        pass
    else:
        raise AssertionError('an effect without lifeSpanMsec must be refused')


def test_bone_pose_beacon():
    pos, ang = scene_fx.bone_pose((412.951, 345.068, 240), (90, 315, 0), 1.0, (0, 0, 5.5), (0, 0, 0, 1))
    assert np.allclose(pos, (416.84, 341.18, 240), atol=0.01), pos          # Cold War's own bulb light 17 stands here
    assert ang is not None


if __name__ == '__main__':
    test_beacon_spin(); test_pan_and_still_are_not_spins(); test_slices_seamless(); test_spin_efx(); test_bone_pose_beacon()
    print('scene effects: ok')
