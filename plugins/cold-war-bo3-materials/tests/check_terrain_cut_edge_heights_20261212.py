"""(2026-12-12, zm_sat seam) a finer grid's cell whose far corners have no height is not drawn, so it must not cut the coarser grid under it."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from cwbo3 import terrain_overlap as TO

ok = bad = 0
def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('ok   ' if cond else 'BAD  ') + name)

with tempfile.TemporaryDirectory() as d:
    fine = Path(d) / 'fine'          # 5x5 samples at 8 units from 0: last column has no heights (like zm_sat grid 1 at x 4096)
    h = np.zeros((5, 5), np.float32); h[:, 4] = np.nan
    np.save(str(fine) + '_heights.npy', h); np.save(str(fine) + '_slots.npy', np.zeros((5, 5), np.int16))
    dr = TO.drawn_cells(fine)
    check('cells with a corner without height are not drawn', dr[:, 3].sum() == 0 and dr[:, :3].all())
    # a coarse grid at the same 8 units, offset by half a sample: its cell 20-28 straddles the fine grid's undrawn last cell
    cov = TO.covered_cells((5, 5), (20.0, 4.0), 8.0, [dict(origin=(0.0, 0.0), units=8.0, ok=dr)])
    check('the straddling coarse column is NOT cut (no open strip)', not cov[:, 0].any())
    cov2 = TO.covered_cells((3, 3), (4.0, 4.0), 8.0, [dict(origin=(0.0, 0.0), units=8.0, ok=dr)])
    check('a coarse cell wholly over drawn cells is still cut', bool(cov2[0, 0]))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
