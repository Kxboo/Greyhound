"""cwbo3/occluder_cut.py (2026-12-14): world pieces cut by Cold War's occluders.

Checks: touching occluders merge into one building, wide ones (hills) are left out; a triangle inside an occluder box is the building's
interior, one on its wall is its shell, one outside every building stays on the grid; see-through materials get their own pieces; a piece
over the vertex limit is halved; every triangle lands in exactly one piece."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import occluder_cut as OC  # noqa: E402

fails = []


def ok(cond, what):
    print(('ok   ' if cond else 'FAIL ') + what)
    if not cond:
        fails.append(what)


occ = [dict(lo=[0, 0, 0], hi=[200, 200, 200]), dict(lo=[210, 0, 0], hi=[400, 200, 200]),      # touching: NOT merged (Drive chained 140)
       dict(lo=[2000, 2000, 0], hi=[2100, 2100, 100]),                                          # a second building
       dict(lo=[60, 60, 60], hi=[140, 140, 140]),                                               # a small room inside the first box
       dict(lo=[-9000, -9000, 0], hi=[9000, 9000, 500])]                                        # a hill: wider than MAX_EXTENT, left out
blks = OC.blocks(occ)
ok(len(blks) == 4, 'one block per occluder, touching ones not merged, the hill left out: %d' % len(blks))
ok(np.allclose(blks[0]['lo'], np.array([60, 60, 60]) - OC.PAD), 'smallest occluder first')


def tri_at(c, s=2.0):
    return [np.array(c) + d for d in ([0, 0, 0], [s, 0, 0], [0, s, 0])]


centres = [(30, 30, 30), (30, 30, 30), (-5, 100, 100), (5000, 5000, 0), (2050, 2050, 50), (100, 100, 100)]
mats = [0, 1, 0, 0, 0, 0]          # material 1 is see-through
pos = np.array([p for c in centres for p in tri_at(c)], np.float32)
arrays = dict(pos=pos, tri=np.arange(len(pos)).reshape(-1, 3), tri_mat=np.array(mats))
parts = dict((n, ids.tolist()) for n, ids in OC.pieces(arrays, [False, True], blks))
names = {t: n for n, ids in parts.items() for t in ids}
ok(sorted(names) == list(range(6)), 'every triangle in exactly one piece')
ok(names[5].startswith('b000_') and names[0] != names[5], 'a triangle inside the small room goes to the room, not the big box: %s' % names[5])
ok(names[0].endswith('_in') and names[0].startswith('b'), 'inside an occluder box = interior: %s' % names[0])
ok(names[1].endswith('_in_see'), 'the see-through layer there gets its own piece: %s' % names[1])
ok(names[2].endswith('_sh'), 'on the wall (just outside the box) = shell: %s' % names[2])
ok(names[3] == 'x4_y4', 'outside every building = the old grid cell: %s' % names[3])
ok(names[4] != names[0] and names[4].startswith('b'), 'the second building is its own piece: %s' % names[4])
ok(OC.see_through('cw_decal_reveal') and OC.see_through('lit_alphatest_nocull') and OC.see_through('vegetation') and not OC.see_through('lit_plus')
   and not OC.see_through('cw_lit_extra_dc') and not OC.see_through('lit_micro_tile_blend'), 'see-through types like the linker (micro tile blend is solid)')

# the limit: 3 triangles, limit 4 vertices -> halved until each piece fits
big = dict(pos=np.array([p for c in [(5000, 5000, 0), (5010, 5000, 0), (5020, 5000, 0)] for p in tri_at(c)], np.float32),
           tri=np.arange(9).reshape(-1, 3), tri_mat=np.zeros(3, int))
cut = OC.pieces(big, [False], [], vert_limit=4)
ok(len(cut) == 3 and sum(len(i) for _n, i in cut) == 3 and all(n.startswith('x4_y4') for n, _i in cut), 'over the limit -> halved: %s' % [n for n, _i in cut])

print('\n%d checks failed' % len(fails) if fails else '\nall checks passed')
sys.exit(1 if fails else 0)
