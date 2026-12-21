r"""(2026-12-12, the user: "I DONT WANT TO KEEP BOOTING THE GAME EVERYTIME") every grid's terrain heights are saved in the map cache when they
are read (terrain_grids.save_heights); terrain.run uses them on the next export or terrain patch instead of the game.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_heights_saved_20261212.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import terrain_grids, terrain          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    work, cache = td / 'work', td / 'cw_1234'
    work.mkdir()
    stems = [work / 'terrain', work / 'terrain_g1']
    for s in stems:
        Path(str(s) + '.json').write_text('{"grid": {"units_per_sample": 8}}')
        np.save(str(s) + '_heights.npy', np.zeros((3, 3), np.float32))
        np.save(str(s) + '_slots.npy', np.zeros((3, 3), np.int16))
    said = []
    terrain_grids.save_heights(cache, work, stems, said.append)
    h = cache / 'source' / 'terrain_heights'
    check('every grid saved in the map cache', sorted(f.name for f in h.iterdir()) == sorted(
        ['terrain.json', 'terrain_heights.npy', 'terrain_slots.npy', 'terrain_g1.json', 'terrain_g1_heights.npy', 'terrain_g1_slots.npy']), list(h.iterdir()))
    check('it is said', said and 'saved in the map cache' in said[0], said)
    terrain_grids.save_heights(cache, work, stems, said.append)
    check('saved once: not again when already there', len(said) == 1, said)
    (work / 'terrain_g1_slots.npy').unlink()
    terrain_grids.save_heights(td / 'cw_5678', work, stems, said.append)
    check('a grid missing a file: nothing saved (never half a set)', not (td / 'cw_5678').exists())
    src = (PLUGIN / 'cwbo3' / 'terrain.py').read_text(encoding='utf8')
    check('terrain.run reads the cache before the game', src.index("hcache / 'terrain.json'") < src.index('reading the terrain heights from the running game'))
    src2 = (PLUGIN / 'cwbo3' / 'terrain_grids.py').read_text(encoding='utf8')
    check('grids 2.. come from the copied files before the game', src2.index("rk = subprocess.CompletedProcess([], 0, '', '')") < src2.index('rk = READ_GRID(mapkit, sk, k)'))

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
