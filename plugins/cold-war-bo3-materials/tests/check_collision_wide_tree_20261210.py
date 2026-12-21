"""(2026-12-10) wide collision trees: same partitions, fewer nodes, the package stays valid; the node rule for the load limit."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import collision_tree as ct          # noqa: E402
from cwbo3 import terrain_collision as tc       # noqa: E402

ok = bad = 0


def check(what, cond, info=''):
    global ok, bad
    if cond:
        ok += 1; print('ok  ', what)
    else:
        bad += 1; print('BAD ', what, info)


rng = np.random.default_rng(7)
n = 5000
lo = rng.uniform(-4000, 4000, (n, 3)); hi = lo + rng.uniform(1, 64, (n, 3))
mat = rng.integers(0, 5, n)
boxes, refs, roots = tc.tree_arrays(lo, hi, mat)
check('the binary tree has 2 nodes a partition', abs(len(refs) - (2 * n - roots)) <= roots, (len(refs), n, roots))
b, r, rc = ct.widen(boxes, refs, 0, roots)
check('the wide tree keeps the roots', rc == roots and [int(x) for x in r[:rc, 0]] == [int(x) for x in refs[:roots, 0]])
check('the wide tree passes its own check', ct.check(b, r, rc, n) == [], ct.check(b, r, rc, n)[:3])
check('no node has more than 8 children', int(r[:, 1].max()) <= 8, int(r[:, 1].max()))
check('fewer nodes (%d -> %d)' % (len(refs), len(r)), len(r) < 0.75 * len(refs))
# every partition keeps its material
seen = {}
stack = list(range(rc))
while stack:
    x = stack.pop(); m, c, f = (int(v) for v in r[x])
    if c:
        stack.extend(range(f, f + c))
    else:
        seen[f] = m
check('every partition keeps its material', len(seen) == n and all(seen[i] == mat[i] for i in range(n)))
# a broken tree is refused
r2 = r.copy(); r2[rc + 1, 2] = n + 5
r2[rc + 1, 1] = 0
check('a node naming a missing partition is found', ct.check(b, r2, rc, n) != [])

# the package: npz + json rewritten, fingerprint updated, the injector's own checks on the arrays hold
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    parts = np.zeros((n, 4), '<u4'); parts[:, 0] = 1; parts[:, 1] = np.arange(n); parts[:, 2] = 3
    arrays = dict(vertices=np.zeros((3 * n, 3), '<f4'), triangles=np.arange(3 * n, dtype='<u4').reshape(-1, 3), partitions=parts,
                  aabb_bounds=boxes, aabb_refs=refs, model_bounds=np.zeros((1, 6), '<f4'), model_roots=np.asarray([[0, roots]], '<u4'),
                  walkable=np.zeros(((3 * n + 31) // 32) * 4, 'u1'))
    p = td / 'x-world-collision.npz'
    np.savez(p, **arrays)
    (td / 'x-world-collision.json').write_text(json.dumps(dict(package_sha256=hashlib.sha256(p.read_bytes()).hexdigest(), materials=[{}] * 5,
                                                               counts=dict(partitions=n, aabbs=len(refs)))), encoding='utf8')
    res = ct.widen_package(p, say=lambda s: None)
    man = json.loads((td / 'x-world-collision.json').read_text(encoding='utf8'))
    check('the package json has the new fingerprint', man['package_sha256'] == hashlib.sha256(p.read_bytes()).hexdigest())
    check('the package json counts the new nodes', man['counts']['aabbs'] == res['after'] and res['after'] < res['before'])
    with np.load(p) as z:
        rr, bb, mr = z['aabb_refs'], z['aabb_bounds'], z['model_roots']
        check('roots start at 0', int(mr[0, 0]) == 0 and int(mr[0, 1]) == roots)
        ok_children = all((not c) or (f + c <= len(rr)) for _m, c, f in rr.tolist())
        check('every child run is inside the array (the injector checks this)', ok_children)
    res2 = ct.widen_package(p, say=lambda s: None)
    check('a wide package is left as it is', res2['changed'] is False)

check('node rule: Tundra as exported (1.68M nodes) is within what loaded', ct.runtime_line(840049, 1679969)[0] == 'ok')
check('node rule: 2.1M nodes is unproven', ct.runtime_line(900000, 2100000)[0] == 'unproven')
check('node rule: 2.38M nodes is over', ct.runtime_line(1190000, 2380000)[0] == 'over')
src = (ROOT / 'cwbo3' / 'collision.py').read_text(encoding='utf8')
check('every export makes the tree wide (add_to_package)', 'collision_tree.widen_package(final' in src)
check('the warning follows the node count', 'collision_tree.runtime_line(pieces, nodes)' in src)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
