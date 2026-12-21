"""2026-12-08 (Gas Station: "blend just like Cold War, down to the vertex"): Cold War's model skirts, decoded from its own shaders
(research\\skirt_shaders_20261208), as a map's own type cw_skirt_<terrain> (skirts.py + bo3_techsets/templates). Offline."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import patch, skirts          # noqa: E402

TPL = Path(__file__).resolve().parents[1] / 'bo3_techsets' / 'templates'


def cw_weight(z, ground, rng, edge, ramp, mask, nz):
    """Cold War's pixel shader (road 02a9f43f9023a092), written out once more in Python"""
    import math
    up = min(max((nz - 0.34) * 10.0, 0.0), 1.0)
    a = 1.0 - min(max((z - ground - rng[0]) / max(0.001, rng[1]), 0.0), 1.0)
    v = min(max(a * 0.998 + 0.001, 0.0), 1.0)
    r = min(max(ramp, 0.0), 1.0)
    lo = min(max((1 - v) - edge * math.pow(v, r), 0.0), 1.0)
    hi = min(max((1 - v) + edge * math.pow(max(1 - v, 1e-8), r), 0.0), 1.0)
    return min(max((mask - lo) / max(hi - lo, 1e-8), 0.0), 1.0) * up


def test_constants():
    c = skirts.constants('splm/mtl_p9_sm_gas_road_2lane_asphalt_flat_01')
    assert c and c['range'] == [32.0, 32.0] and c['blend'] and not c['bend'], c
    c = skirts.constants('mc/mtl_p9_sm_gas_patch_rock_dirt_pile_01')
    assert c and c['morph_range'] == [8.0, 12.0] and c['morph_offset'] == -10.0 and c['bend'], c
    assert skirts.constants('clt/mtl_p8_foliage_weeds_bunch_01_skirt') is None          # all zero: does nothing in Cold War


def test_weight_shape():
    # the road: on the ground everywhere, so the breakup mask alone decides (its edge rows white -> the shoulders take the terrain)
    assert cw_weight(0, 0, (32, 32), 1.0, 0.1, 1.0, 1.0) == 1.0
    assert cw_weight(0, 0, (32, 32), 1.0, 0.1, 0.0, 1.0) == 0.0
    # a pebble patch: full terrain at the ground, its own look 2.2 units up
    assert cw_weight(0.0, 0.0, (0.2, 2.0), 0.5, 0.5, 0.5, 1.0) > 0.9
    assert cw_weight(2.3, 0.0, (0.2, 2.0), 0.5, 0.5, 0.5, 1.0) < 0.05
    assert cw_weight(0.0, 0.0, (0.2, 2.0), 0.5, 0.5, 0.5, 0.2) == 0.0          # a wall: no blend


def test_templates():
    h = (TPL / 'cw_skirt.hlsl').read_text(encoding='utf8')
    d = (TPL / 'cw_skirt.techsetdef').read_text(encoding='utf8')
    assert '@TERRAIN@' in h and '@TERRAIN@' in d
    for k in ('skirtBlendRange', 'skirtBlendShape', 'skirtTile', 'skirtMorph', 'cwTerrainOrigin'):
        assert k in h and ('"%s"' % k) in d, k
    for f in ['colorMap%02d' % i for i in range(16)] + ['causticMap', 'alphaRevealMap', 'cg04_w']:
        assert '<%s' % f in d, f
    assert 'CwKeepAlive' in h and '0.34' in h and '0.998' in h


def test_wired():
    assert 'skirts' in patch.STEPS


if __name__ == '__main__':
    test_constants(); test_weight_shape(); test_templates(); test_wired()
    print('skirts (blend + bend): ok')
