r"""(2026-12-12, zm_sat) a coarser terrain grid is cut where a finer grid draws, and its samples along the cut are held exact
(terrain_overlap). Grids laid out like Satellite: a 64-unit outer grid, an 8-unit grid at an origin that is not on the 64 lattice.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_cut_under_finer_20261212.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import terrain_overlap as TO          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


# coarse: 64 units, origin (-1024, -1024), 33 x 33 samples (32 x 32 cells, -1024 .. 1024)
# fine: 8 units, origin (-300, -260) (not on the 64 lattice), 76 x 66 samples (75 x 65 cells: -300 .. 300, -260 .. 260)
fine_ok = np.ones((65, 75), bool)
fine_ok[30:34, 30:34] = False          # a hole in the finer grid (x -60 .. -28, y -20 .. 12): the coarse cell over it must stay
finer = [dict(origin=(-300.0, -260.0), units=8.0, ok=fine_ok)]
cov = TO.covered_cells((33, 33), (-1024.0, -1024.0), 64.0, finer)
# coarse cells wholly inside x -300..300, y -260..260: x from -256 (cell 12) to 256 (cell 19 ends at 256), y -256 .. 256 -> cells 12..19 both
want = np.zeros((32, 32), bool)
want[12:20, 12:20] = True
want[15, 15] = want[16, 15] = False          # over the finer grid's hole (x -60 .. -28, y -20 .. 12)
check('cells wholly on the finer grid are cut, partly covered ones stay', (cov == want).all(), np.argwhere(cov != want)[:8])
check('a coarse cell over a hole of the finer grid stays', not cov[15, 15] and not cov[16, 15])

with tempfile.TemporaryDirectory() as td:
    st = Path(td) / 'g1'
    h = np.random.default_rng(1).normal(0, 5, (33, 33)).astype(np.float32)
    slots = np.zeros((33, 33), np.int16)
    slots[0, 0] = -1          # a Cold War hole far away: stays a hole, is not counted
    (st.parent / 'g1.json').write_text('{}')
    np.save(str(st) + '_heights.npy', h)
    np.save(str(st) + '_slots.npy', slots)
    n, seam = TO.cut(st, Path(td) / 'g1_cut', (-1024.0, -1024.0), 64.0, finer)
    new = np.load(str(Path(td) / 'g1_cut') + '_slots.npy')
    check('62 cells cut (8 x 8 less the 2 over the hole)', n == 62, n)
    check('cut cells are holes in the new slots, the rest unchanged', (new[:-1, :-1] < 0).sum() == 63 and (new[:-1, :-1][~cov] == slots[:-1, :-1][~cov]).all())
    check('heights unchanged', (np.load(str(Path(td) / 'g1_cut') + '_heights.npy') == h).all())
    check('the seam mask has the heights\' shape', seam is not None and seam.shape == h.shape, None if seam is None else seam.shape)
    check('the seam holds the samples on the cut outline', seam[12, 12] and seam[20, 20] and seam[12, 16] and seam[20, 14])
    check('and one sample outside it', seam[11, 11] and seam[21, 21] and seam[11, 16])
    check('not samples deep inside the cut', not seam[14, 14] and not seam[18, 18])
    check('not samples far outside', not seam[5, 5] and not seam[25, 25])
    n2, seam2 = TO.cut(st, Path(td) / 'g1_cut2', (-1024.0, -1024.0), 64.0, [])
    check('no finer grid: nothing cut, nothing written', n2 == 0 and seam2 is None and not (Path(td) / 'g1_cut2.json').exists())

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
