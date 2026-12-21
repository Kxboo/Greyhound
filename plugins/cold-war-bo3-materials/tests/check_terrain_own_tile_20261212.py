r"""(2026-12-12, zm_sat grid 3 drawn with the outer grid's pictures, then invisible; Tundra grid 2 the same) the terrain reader picked a grid's
tile by its SIZE; two grids of one size (Satellite: grid 3 and the outer grid, 2048 samples) got the same tile. own_tile picks the tile that
gives the frame's common camera with THIS grid's origin. Frames built from Satellite's real saved tile records.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_own_tile_20261212.py
"""
import struct
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / 'cwbo3' / 'terrain_shader'))
sys.modules.setdefault('cw_terrain_surfaces', type(sys)('cw_terrain_surfaces'))
sys.modules['cw_terrain_surfaces'].Process = object
import cw_bake_inputs as B          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


# Satellite's three mappings: origins and sizes as its saved inputs have them; the camera of one frame
origins = [(-4096.0, -4096.0), (-65520.0, -98256.0), (3972.0, -12284.0)]
sizes = [(1024.0, 1024.0), (2048.0, 2048.0), (2048.0, 2048.0)]
C = (1196.3359, -458.2812)


def tile(k, tag):
    t = bytearray(316)
    struct.pack_into('<2f', t, 136, *sizes[k])
    struct.pack_into('<2f', t, 144, origins[k][0] - C[0], origins[k][1] - C[1])
    struct.pack_into('<I', t, 300, tag)
    return bytes(t)


frame = tile(0, 10) + tile(1, 11) + tile(2, 12)
i, cam, why = B.own_tile(frame, origins, sizes, 2)
check('grid 3 gets its OWN tile, not the outer grid\'s (both 2048 wide)', i == 2, (i, why))
check('and the frame\'s camera', cam and abs(cam[0] - C[0]) < 0.01 and abs(cam[1] - C[1]) < 0.01, cam)
i, cam, why = B.own_tile(frame, origins, sizes, 1)
check('the outer grid gets its own tile', i == 1, (i, why))
i, cam, why = B.own_tile(tile(1, 11) + tile(2, 12)[:0] + tile(0, 10), origins, sizes, 2)
check('grid 3 not in view: no tile, never the outer grid\'s', i is None and 'not in the frame' in why, (i, why))
i, cam, why = B.own_tile(tile(1, 11), origins, sizes, 2)
check('one tile of a shared size and nothing else to tell: refused, said', i is None and 'share' in why, (i, why))
i, cam, why = B.own_tile(tile(0, 10) + tile(1, 11), origins, sizes, 0)
check('a grid whose size is its own: as before', i == 0 and abs(cam[0] - C[0]) < 0.01, (i, cam))
order = tile(2, 12) + tile(0, 10) + tile(1, 11)
check('the order of the tiles in the frame does not matter', B.own_tile(order, origins, sizes, 2)[0] == 0 and B.own_tile(order, origins, sizes, 1)[0] == 2)

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
