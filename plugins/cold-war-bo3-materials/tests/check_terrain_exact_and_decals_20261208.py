"""2026-12-08 (Gas Station: "the blend can be so jagged"; terrain decals asked for): the terrain made exact where the map touches the ground
(a drawn copy + an invisible collision copy, terrain_contact.py / terrain_grids.py), and Cold War's terrain decals as straight-down volume decals
(terrain_decals.py). Offline, no game, no Black Ops 3."""
import inspect
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import layout, patch, terrain_contact as TC, terrain_decals as TD, terrain_grids, voldecals          # noqa: E402

PATCH = ('{\nguid "{%s}"\nmesh\n{\ntoolFlags;\n%s\n%s2 2 0 0\n(\nv 0 0 0 t 0 0\nv 1 0 0 t 1 0\n)\n(\nv 0 1 0 t 0 1\nv 1 1 0 t 1 1\n)\n}\n}\n')


def test_clip_materials():
    assert TC.clip_material('dirt') == 'dirt_clip_full'
    assert TC.clip_material('asphalt') == 'concrete_clip_full'          # no asphalt clip in BO3: the nearest ground sound
    assert TC.clip_material('unknownthing') == 'clip_full'


def test_collision_copy():
    # (2026-12-11) RETIRED: clip-material terrain copies are refused (terrain collides itself, or is injected); check_terrain_never_clip_20261211
    try:
        TC.collision_copy(Path('a.map'), Path('b.map'), 'base')
    except TC.ClipTerrainRefused:
        return
    raise AssertionError('collision_copy must refuse')

def test_exact_room():
    assert terrain_grids.EXACT_ROOM >= 22000          # Gas Station's pair needed 171,760 against the 150,000 share
    assert 'room' in inspect.getsource(terrain_grids)


def test_ground_range_and_boxes():
    H = np.zeros((65, 65))
    H += np.arange(65)[None, :] * 2.0          # rises 2 units a sample along +x (32 units a sample)
    gs = [(H, 0.0, 0.0, 32.0)]
    lo, hi = TD.ground_range(gs, 1024.0, 1024.0, 1.0, 0.0, 128.0, 32.0)          # 256 long along x: 8 samples -> 16 units of rise
    assert abs(lo - 56.0) < 1e-6 and abs(hi - 72.0) < 1e-6, (lo, hi)
    assert TD.ground_range(gs, -5000.0, -5000.0, 1.0, 0.0, 10.0, 10.0) is None
    # straight down: pitch 90
    a = voldecals.cod_angles([[0, 0, -1], [1, 0, 0], [0, -1, 0]])
    assert abs(a[0] - 90) < 1e-6, a


def test_picture_orientation():
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        across_rows = np.zeros((64, 128, 4), np.uint8)
        across_rows[..., :3] = 128
        across_rows[..., 3] = (np.sin(np.linspace(0, np.pi, 64)) * 255).astype(np.uint8)[:, None]          # the asphalt edge: alpha 0 -> 255 -> 0 down the rows
        across_rows[..., 3] = np.clip(across_rows[..., 3].astype(int) + np.random.RandomState(1).randint(0, 30, (64, 128)), 0, 255)
        Image.fromarray(across_rows).save(Path(d) / 'a.png')
        mask = np.zeros((64, 64), np.uint8)
        mask[:, 8:24] = 230
        mask[:, 40:56] = 230          # tire tracks: two strips down the columns
        Image.fromarray(mask).save(Path(d) / 'b.png')
        assert TD._falloff_runs_along_u(Path(d) / 'a.png') is False
        assert TD._falloff_runs_along_u(Path(d) / 'b.png') is True


def test_wired():
    assert 'terrain_decals' in patch.STEPS
    assert any(s == '_cw_terrain_decals.map' and u == 'decals' for s, u in layout.PREFAB_USE)
    assert any(s == '_terrain_decals' and u == 'decals' for s, u in layout.PART_USE)
    assert TD.layer_of('t9_asphalt_edge_02_decal_dsp') == 'Asphalt (bottom)' and TD.layer_of('xyz') == 'Dirt'


if __name__ == '__main__':
    test_clip_materials(); test_collision_copy(); test_exact_room(); test_ground_range_and_boxes(); test_picture_orientation(); test_wired()
    print('terrain exact + collision copy + terrain decals: ok')
