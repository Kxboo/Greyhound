"""World inject: cells whose trees are stored out of cell order (2026-12-21, mp_hijacked_rm: "STOPPED: the input does not pass the decode's
own checks: trees + cells write back byte-identical").

cod2map does not always write the cells' AABB trees (lump 19) in the order of the cells (lump 20): Hijacked's cell 1 tree (its 6 world
surfaces) is record 0 and cell 0's empty tree is record 1; zm_towers and zm_white are the same. Checks: such a layout writes back byte for
byte; a tree that grows keeps the other cells' trees in their order; the new surfaces join the cell that ends at model 0's last surface,
not an empty cell that also starts at 0."""
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cwbo3' / 'world_inject'))
from d3dbsp_draw import TREE, parse_cells, emit_cells, leaves_of  # noqa: E402

fails = []


def ok(cond, what):
    print(('ok   ' if cond else 'FAIL ') + what)
    if not cond:
        fails.append(what)


def lumps(records, roots):
    l19 = np.array(records, TREE).tobytes()
    l20 = b''.join(struct.pack('<6f', *([float(i)] * 6)) + struct.pack('<i', r) + bytes(272) for i, r in enumerate(roots))
    return l19, l20


# Hijacked as compiled: cell 0 -> record 1 (empty), cell 1 -> record 0 (6 surfaces)
l19, l20 = lumps([(0, 6, 0), (0, 0, 0)], [1, 0])
cells, seen = parse_cells(l19, l20)
ok(seen == [1, 1], 'every tree record belongs to one cell')
a, b, _ = emit_cells(cells)
ok(a == l19 and b == l20, "mp_hijacked_rm's layout (cell 1's tree first) writes back byte-identical")

# deeper trees out of order: cell 0 -> record 3 (leaf over 10..14), cell 1 -> record 0 (root over 0..9 with 2 children)
l19, l20 = lumps([(0, 10, 2), (0, 4, 0), (4, 6, 0), (10, 5, 0)], [3, 0])
cells, seen = parse_cells(l19, l20)
a, b, _ = emit_cells(cells)
ok(seen == [1] * 4 and a == l19 and b == l20, 'a tree with children stored before an earlier cell\'s tree writes back byte-identical')

# in cell order (most maps): unchanged
l19, l20 = lumps([(0, 4, 0), (4, 3, 2), (4, 1, 0), (5, 2, 0)], [0, 1])
cells, _ = parse_cells(l19, l20)
a, b, _ = emit_cells(cells)
ok(a == l19 and b == l20, 'trees in cell order still write back byte-identical')

# the injector's cell choice (inject_terrain.inject): the cell that ENDS at model 0's last surface, the larger one on a tie
l19, l20 = lumps([(0, 6, 0), (0, 0, 0)], [1, 0])
cells, _ = parse_cells(l19, l20)
n0 = 6
src = (ROOT / 'cwbo3' / 'world_inject' / 'inject_terrain.py').read_text(encoding='utf-8')
key = 'key=lambda i: (cells[i]["root"][0] + cells[i]["root"][1], cells[i]["root"][1])'
ok(key in src, 'inject_terrain picks the cell by where it ends, then by size')
last = max(range(len(cells)), key=lambda i: (cells[i]['root'][0] + cells[i]['root'][1], cells[i]['root'][1]))
ok(last == 1 and cells[last]['root'][0] + cells[last]['root'][1] == n0, "on Hijacked's layout that is cell 1 (6 surfaces), not the empty cell 0")

# a grown tree keeps the other cell's tree where it was in the order (after it), and every leaf is still there
cells[last]['root'] = [0, 9, [cells[last]['root'], [6, 3, []]]]
a, b, roots = emit_cells(cells)
t = np.frombuffer(a, TREE).tolist()
ok(roots == [3, 0] and t[0] == (0, 9, 2) and t[3] == (0, 0, 0), 'the grown tree stays first, the empty cell\'s tree after it: %s %s' % (roots, t))
back, seen = parse_cells(a, b)
ok(seen == [1] * len(t) and sorted(leaves_of(back[1]['root'])) == [(0, 6), (6, 3)], 'the grown layout reads back: every record once, both leaves')

print('%d bad' % len(fails))
sys.exit(1 if fails else 0)
