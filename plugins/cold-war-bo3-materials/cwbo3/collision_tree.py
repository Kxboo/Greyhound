r"""WIDE collision trees (2026-12-10): fewer AABB nodes for the same collision.

Why: an injected map hangs Black Ops III at load when its collision tree is too big. The compat mod's measurements (findings\bo3.md
"Collision") split by NODE count, not by partitions: every map that loaded had <= 1.97 M AABB nodes (BO1 Five 479 k partitions / 1.97 M nodes,
zm_miami 457 k / 0.91 M, BO1 Moon 525 k / 1.13 M), every map that hung had >= 2.38 M (1.19 M / 2.38 M; 947 k / 3.84 M). The hang is a fixed
per-client pool (findings). The exporters build BINARY trees: 2 nodes per partition. Black Ops III's own compiler writes nodes with up to 9
children (mp_nuketown84, zm_miami's compile) and up to 36 (mp_sector), and the injector copies the child count as it is (u16). So the same
partitions under nodes of up to 8 children need ~1.14 nodes each instead of 2: Tundra 1.68 M -> ~0.96 M, with every triangle kept.

    python -m cwbo3.collision_tree <package.npz> [--out <new.npz>] [--children 8]

The tree is rebuilt from the binary one: each node takes as its children the up-to-8 subtrees found by opening its largest descendants first,
laid out next to each other (the injector needs a node's children in one run). Boxes are the original ones (each still holds its whole subtree).
Checked: every partition is reached exactly once, every child box lies inside its parent, the roots are the same.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

CHILDREN = 8                      # what Black Ops III's compiler commonly writes (up to 9; 36 seen on mp_sector)
NODES_LOADED = 1970000            # the most AABB nodes a map was seen to load with (BO1 Five, compat findings)
NODES_HUNG = 2380000              # the fewest AABB nodes a map was seen to hang with


def widen(bounds, refs, first_root, root_count, k=CHILDREN):
    """binary (or any) tree -> tree with up to k children per node. bounds (n,6) = centre xyz + half size xyz, refs (n,3) = material,
    children, first. -> (bounds, refs, root_count) with the roots first."""
    bounds = np.asarray(bounds, dtype='<f4'); refs = np.asarray(refs, dtype=np.int64)
    vol = np.prod(np.maximum(bounds[:, 3:6].astype('f8'), 1e-6), axis=1)
    out_b, out_r = [], []
    # roots keep their order and their place at the front
    queue = []
    for i in range(first_root, first_root + root_count):
        out_b.append(bounds[i]); out_r.append([int(refs[i, 0]), 0, 0]); queue.append((len(out_r) - 1, i))
    head = 0
    while head < len(queue):
        slot, src = queue[head]; head += 1
        mat, nch, first = (int(x) for x in refs[src])
        if not nch:
            out_r[slot] = [mat, 0, first]
            continue
        front = list(range(first, first + nch))
        while len(front) < k:
            # open the largest internal node of the frontier while the result still fits in k
            best = -1; bv = -1.0
            for j, n in enumerate(front):
                c = int(refs[n, 1])
                if c and len(front) - 1 + c <= k and vol[n] > bv:
                    best, bv = j, vol[n]
            if best < 0:
                break
            n = front.pop(best)
            front[best:best] = list(range(int(refs[n, 2]), int(refs[n, 2]) + int(refs[n, 1])))
        base = len(out_r)
        out_r[slot] = [mat, len(front), base]
        for n in front:
            out_b.append(bounds[n]); out_r.append([0, 0, 0]); queue.append((len(out_r) - 1, n))
    return np.asarray(out_b, dtype='<f4'), np.asarray(out_r, dtype='<u4'), root_count


def check(bounds, refs, root_count, n_parts):
    """every partition reached exactly once from the roots; every child box inside its parent (+0.01) -> list of problems"""
    seen = np.zeros(n_parts, np.int64)
    stack = list(range(root_count)); bad = []
    lo = bounds[:, :3].astype('f8') - bounds[:, 3:6]; hi = bounds[:, :3].astype('f8') + bounds[:, 3:6]
    visited = 0
    while stack:
        n = stack.pop(); visited += 1
        mat, c, f = (int(x) for x in refs[n])
        if not c:
            if f >= n_parts:
                bad.append('node %d names partition %d of %d' % (n, f, n_parts)); continue
            seen[f] += 1; continue
        if f + c > len(refs):
            bad.append('node %d children past the end' % n); continue
        ch = np.arange(f, f + c)
        if ((lo[ch] < lo[n] - 0.01).any() or (hi[ch] > hi[n] + 0.01).any()) and len(bad) < 20:
            bad.append('node %d: a child box is outside it' % n)
        stack.extend(ch.tolist())
    if visited != len(refs):
        bad.append('%d of %d nodes are reached from the roots' % (visited, len(refs)))
    if (seen != 1).any():
        bad.append('%d partitions not reached exactly once' % int((seen != 1).sum()))
    return bad


def widen_package(npz, out=None, k=CHILDREN, say=print):
    """rewrites a collision package (npz + its json beside it) with a wide tree -> dict(before=, after=, out=). out None = in place."""
    npz = Path(npz); out = Path(out) if out else npz
    side = npz.with_suffix('.json')
    with np.load(npz, allow_pickle=False) as z:
        arrays = {k_: z[k_] for k_ in z.files}
    roots = arrays['model_roots']
    first_root, root_count = int(roots[0, 0]), int(roots[0, 1])
    before = len(arrays['aabb_refs'])
    if before and int(np.asarray(arrays['aabb_refs'])[:, 1].max()) > 2:
        say('collision tree: already wide (nodes of up to %d children): left as it is' % int(np.asarray(arrays['aabb_refs'])[:, 1].max()))
        return dict(before=before, after=before, out=str(npz), changed=False)
    b, r, rc = widen(arrays['aabb_bounds'], arrays['aabb_refs'], first_root, root_count, k)
    bad = check(b, r, rc, len(arrays['partitions']))
    if bad:
        raise RuntimeError('the wide collision tree failed its check, the package is unchanged: ' + '; '.join(bad[:5]))
    arrays['aabb_bounds'], arrays['aabb_refs'] = b, r
    arrays['model_roots'] = np.asarray([[0, rc]], dtype='<u4')
    tmp = out.with_name(out.stem + '.widening.npz')
    np.savez(tmp, **arrays)
    sha = hashlib.sha256(tmp.read_bytes()).hexdigest()
    info = json.loads(side.read_text(encoding='utf-8-sig')) if side.is_file() else {}
    if info:
        info['package_sha256'] = sha
        info['arrays'] = {k_: list(v.shape) for k_, v in arrays.items()}
        if isinstance(info.get('counts'), dict):
            info['counts']['aabbs'] = len(r)
        info['collision_tree'] = dict(children_max=k, aabbs_binary=before, aabbs=len(r), note='wide tree (cwbo3.collision_tree): same partitions')
    try:
        os.replace(tmp, out)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise RuntimeError('%s could not be replaced (%s: is it open in another program?): the package is unchanged' % (out, e))
    if info:
        out.with_suffix('.json').write_text(json.dumps(info, indent=1), encoding='utf8')
    say('collision tree: %s -> %s nodes (up to %d children a node, as Black Ops III\'s compiler writes; every partition kept)'
        % (format(before, ','), format(len(r), ','), k))
    return dict(before=before, after=len(r), out=str(out), changed=True)


def runtime_line(partitions, aabbs):
    """what the measured runtime limits say about a package -> (level, line): level 'ok' / 'unproven' / 'over'"""
    p, n = int(partitions), int(aabbs)
    if n >= NODES_HUNG:
        return 'over', ('!! COLLISION PACKAGE: %s tree nodes (%s partitions): at or past %s nodes, where Black Ops III was seen to HANG at load. '
                        'Do not inject it as it is' % (format(n, ','), format(p, ','), format(NODES_HUNG, ',')))
    if n > NODES_LOADED:
        return 'unproven', ('!! COLLISION PACKAGE: %s tree nodes (%s partitions): between the most seen to load (%s) and the fewest seen to hang (%s): '
                            'NOT PROVEN, try it on a compiled copy first' % (format(n, ','), format(p, ','), format(NODES_LOADED, ','), format(NODES_HUNG, ',')))
    return 'ok', ('collision package: %s tree nodes (%s partitions): within what Black Ops III was seen to load (%s nodes)'
                  % (format(n, ','), format(p, ','), format(NODES_LOADED, ',')))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('package'); ap.add_argument('--out'); ap.add_argument('--children', type=int, default=CHILDREN)
    a = ap.parse_args()
    res = widen_package(a.package, a.out, a.children)
    with np.load(res['out'], allow_pickle=False) as z:
        print(runtime_line(len(z['partitions']), len(z['aabb_refs']))[1])
