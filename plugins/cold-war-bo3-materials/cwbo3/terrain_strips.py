"""Terrain patches as STRIPS: the same TIN triangles in far fewer patches (2026-12-02, Miami).

Why: the TIN builder writes every pair of triangles as its own 2x2 patch. Miami's terrain was 107,113 patches, and every patch is a draw
surface while compiling (MAX_MAP_DRAW_SURFS = 393,216 in cod2map64.exe, brush sides included) and its own piece of lightmap work.

How: a 2 x N patch (BO3 allows up to 128 x 128: cod2map ParsePatch 'cmp r14d, 0x80') is a strip of N-1 quads, and cod2map splits every
quad on g[r,c+1]-g[r+1,c] (measured on every 2x2 quad of the compiled zm_zoo d3dbsp; tin_builder.quad_patch writes quads that way).
So a run of the builder's convex quads, joined side to side, can be written as one patch when
  * each quad enters and leaves through OPPOSITE sides (its two "column" edges), and
  * at every joint the two quads' diagonals end at DIFFERENT corners of the shared side (a zig-zag): the diagonal ends top-right in
    one quad and bottom-left in the next, which is the only way the g[r,c+1]-g[r+1,c] split runs through a strip.
Every quad of a strip keeps its own material key (material + colliding or not) - a strip never mixes them.
Winding: a strip is transposed (N x 2) when its triangles would face down: the transpose keeps every diagonal and flips the winding.

check() rebuilds the triangles cod2map will draw from every written patch and compares them with the input patches' triangles: the same
set, the same winding, the same material - else it raises. Nothing is dropped: a quad that joins nothing stays a 2x2 patch.

    python terrain_strips.py <terrain.map> <out terrain.map>        (rewrites an existing TIN terrain prefab)
"""
import json
import re
import sys
import uuid
from collections import defaultdict

import numpy as np

MAX_QUADS = 127          # 2 x 128 controls


def read_patches(text):
    """a TIN terrain prefab -> ([(material, noncolliding, grid (rows, cols, 11))], head lines)"""
    out = []
    for blk in re.findall(r'\nmesh\n\{\n(.*?)\n\}\n\}', text, re.S):
        lines = blk.split('\n')
        nonc = any(l.strip() == 'contents nonColliding;' for l in lines)
        i = next(k for k, l in enumerate(lines) if l.strip() == 'toolFlags;')
        material = lines[i + 1].strip()
        rows, cols = map(int, lines[i + 3].split()[:2])
        vs = [[float(x) for x in re.findall(r'-?[\d.]+(?:e-?\d+)?', l)] for l in lines if l.startswith('v ')]
        g = np.asarray(vs, float).reshape(rows, cols, -1)
        out.append((material, nonc, g))
    return out


def tris_of(g):
    """the triangles cod2map draws from a grid: per quad (r, c), split on g[r,c+1]-g[r+1,c] -> [(p0, p1, p2)] (corner rows of g)"""
    out = []
    R, C = g.shape[:2]
    for r in range(R - 1):
        for c in range(C - 1):
            a, b, d, e = g[r, c], g[r, c + 1], g[r + 1, c], g[r + 1, c + 1]
            out.append((a, b, d))
            out.append((b, e, d))
    return out


def _key(t):
    """a triangle by its corners' positions, independent of its starting corner, keeping its winding"""
    p = [tuple(np.round(v[:3], 3)) for v in t]
    k = min(range(3), key=lambda i: p[i])
    return tuple(p[k:] + p[:k])


def _area(t):
    a, b, c = (np.asarray(v[:3]) for v in t)
    return np.linalg.norm(np.cross(b - a, c - a))


def _tris_rounded(g):
    """(2026-12-10, speed: 86 s joining Satellite's biggest grid) the triangles cod2map draws from grid g with a real area, as tuples of the
    corners' positions rounded to 0.001 (the same values _key / the rounding below give, made per grid in one go, not per corner)"""
    P = g[..., :3]
    a, b, d, e = P[:-1, :-1], P[:-1, 1:], P[1:, :-1], P[1:, 1:]
    area1 = np.linalg.norm(np.cross(b - a, d - a), axis=-1)          # (a, b, d), the same numbers as _area
    area2 = np.linalg.norm(np.cross(e - b, d - b), axis=-1)          # (b, e, d)
    R = [[tuple(v) for v in row] for row in np.round(P, 3).tolist()]
    out = []
    for r in range(g.shape[0] - 1):
        for c in range(g.shape[1] - 1):
            if area1[r, c] > 1e-9:
                out.append((R[r][c], R[r][c + 1], R[r + 1][c]))
            if area2[r, c] > 1e-9:
                out.append((R[r][c + 1], R[r + 1][c + 1], R[r + 1][c]))
    return out


def _tris_rounded_many(grids):
    """(2026-12-11, speed: 250,000 calls of _tris_rounded spent ~37 s in tiny numpy calls on Gas Station) _tris_rounded for many grids:
    grids of one shape are stacked and done together (the same arithmetic per element, so the same areas and rounded positions); the
    result is one list per grid, in the given order, equal to _tris_rounded(grid)"""
    out = [None] * len(grids)
    by_shape = defaultdict(list)
    for i, g in enumerate(grids):
        by_shape[g.shape].append(i)
    for shape, idx in by_shape.items():
        G = np.stack([grids[i] for i in idx])
        P = G[..., :3]
        a, b, d, e = P[:, :-1, :-1], P[:, :-1, 1:], P[:, 1:, :-1], P[:, 1:, 1:]
        area1 = (np.linalg.norm(np.cross(b - a, d - a), axis=-1) > 1e-9).tolist()
        area2 = (np.linalg.norm(np.cross(e - b, d - b), axis=-1) > 1e-9).tolist()
        RR = np.round(P, 3).tolist()
        for n, i in enumerate(idx):
            R = [[tuple(v) for v in row] for row in RR[n]]
            A1, A2 = area1[n], area2[n]
            o = []
            for r in range(shape[0] - 1):
                for c in range(shape[1] - 1):
                    if A1[r][c]:
                        o.append((R[r][c], R[r][c + 1], R[r + 1][c]))
                    if A2[r][c]:
                        o.append((R[r][c + 1], R[r + 1][c + 1], R[r + 1][c]))
            out[i] = o
    return out


def _rot(p):
    """_key of a triangle given as rounded positions"""
    k = min(range(3), key=lambda i: p[i])
    return tuple(p[k:] + p[:k])


def quads_of(records):
    """2x2 records -> quads: corners (p00, p01, p10, p11) as vertex rows; diagonal = p01-p10"""
    return [(m, n, g[0, 0], g[0, 1], g[1, 0], g[1, 1]) for m, n, g in records]


def strips(records, say=print):
    """2x2 patches -> strips of up to MAX_QUADS quads. Patches that are not 2x2 pass through unchanged."""
    keep = [r for r in records if r[2].shape[:2] != (2, 2)]
    quads = [r for r in records if r[2].shape[:2] == (2, 2)]
    pid = {}

    Q = []
    for m, n, g in quads:
        R = np.round(g[..., :3], 3).tolist()          # (2026-12-10) rounded once per patch (the same keys)
        c = [pid.setdefault(tuple(R[r][k]), len(pid)) for r, k in ((0, 0), (0, 1), (1, 0), (1, 1))]          # 00 01 10 11
        Q.append(dict(key=(m, n), g=g, v=c, diag=(c[1], c[2])))
    # the 4 sides of a quad, by corner index pairs: top (00,01), bottom (10,11), left (00,10), right (01,11)
    SIDES = ((0, 1), (2, 3), (0, 2), (1, 3))
    side_owner = defaultdict(list)
    for qi, q in enumerate(Q):
        if q['v'][0] == q['v'][3] or len(set(q['v'])) < 4:
            continue          # a single-triangle patch (repeated corner): stays as it is
        for s in SIDES:
            e = tuple(sorted((q['v'][s[0]], q['v'][s[1]])))
            side_owner[e].append((qi, s))
    used = [False] * len(Q)

    def opposite(s):
        return {(0, 1): (2, 3), (2, 3): (0, 1), (0, 2): (1, 3), (1, 3): (0, 2)}[s]

    def diag_end(q, s):
        """the corner of side s that is a diagonal end of quad q"""
        a, b = q['v'][s[0]], q['v'][s[1]]
        return a if a in q['diag'] else b

    def walk(qi, exit_side, limit):
        """from quad qi leaving through exit_side: the quads that follow, [(qj, entry side of qj)]"""
        chain = []
        cur, out_s = qi, exit_side
        while len(chain) < limit:
            q = Q[cur]
            e = tuple(sorted((q['v'][out_s[0]], q['v'][out_s[1]])))
            nxt = [(j, s) for j, s in side_owner.get(e, []) if j != cur and not used[j] and Q[j]['key'] == q['key']
                   and j not in [c for c, _ in chain] and j != qi]
            if len(nxt) != 1:
                break
            j, s = nxt[0]
            if diag_end(Q[j], s) == diag_end(q, out_s):
                break          # both diagonals end at the same corner: a fan, not a zig-zag
            chain.append((j, s))
            cur, out_s = j, opposite(s)
        return chain
    out = list(keep)
    lens = []
    order = sorted(range(len(Q)), key=lambda i: (len([1 for s in SIDES if len(side_owner.get(tuple(sorted((Q[i]['v'][s[0]], Q[i]['v'][s[1]]))), [])) == 2]), i))
    for qi in order:
        if used[qi]:
            continue
        q = Q[qi]
        if len(set(q['v'])) < 4:
            used[qi] = True; out.append((q['key'][0], q['key'][1], q['g'])); lens.append(1); continue
        best = None
        for axis in ((1, 3), (0, 1)):          # leave right (columns) or leave bottom (rows): the two ways a quad can sit in a strip
            fwd = walk(qi, axis, MAX_QUADS - 1)
            for c, _ in fwd:
                used[c] = True
            back = walk(qi, opposite(axis), MAX_QUADS - 1 - len(fwd))
            for c, _ in fwd:
                used[c] = False
            if best is None or len(fwd) + len(back) > len(best[1]) + len(best[2]):
                best = (axis, fwd, back)
        axis, fwd, back = best
        # the strip in order: back reversed (each entered through its side from the start quad), the start quad, fwd
        seq = [(j, opposite(s)) for j, s in reversed(back)] + [(qi, opposite(axis) if back else None)] + [(j, s) for j, s in fwd]
        for j, _ in seq:
            used[j] = True
        grid = _strip_grid(Q, seq, axis, diag_end, opposite)
        out.append((q['key'][0], q['key'][1], grid))
        lens.append(len(seq))
    if say:
        say('terrain strips: %d quad patches -> %d strips (longest %d quads, mean %.1f); %d other patches kept' % (
            len(quads), len(lens), max(lens or [0]), (sum(lens) / max(len(lens), 1)), len(keep)))
    return out


def _strip_grid(Q, seq, axis0, diag_end, opposite):
    """seq: [(quad, the side it was ENTERED through, None for the first)]; builds the 2 x (n+1) grid: column k = (top t_k, bottom u_k)."""
    cols = []
    n = len(seq)
    for k, (qi, entry) in enumerate(seq):
        q = Q[qi]
        if entry is None:
            if n > 1:
                nj, ns = seq[1]
                e_next = {Q[nj]['v'][ns[0]], Q[nj]['v'][ns[1]]}          # the side shared with the next quad
                exit_side = next(s for s in ((0, 1), (2, 3), (0, 2), (1, 3)) if {q['v'][s[0]], q['v'][s[1]]} == e_next)
            else:
                exit_side = axis0
            entry = opposite(exit_side)
        else:
            exit_side = opposite(entry)
        # entry side: its diagonal end is the BOTTOM of the left column; exit side: its diagonal end is the TOP of the right column
        ea, eb = q['v'][entry[0]], q['v'][entry[1]]
        bot_l = diag_end(q, entry); top_l = eb if ea == bot_l else ea
        xa, xb = q['v'][exit_side[0]], q['v'][exit_side[1]]
        top_r = diag_end(q, exit_side); bot_r = xb if xa == top_r else xa
        if k == 0:
            cols.append((top_l, bot_l))
        else:
            if cols[-1] != (top_l, bot_l):
                raise AssertionError('strip joint mismatch')
        cols.append((top_r, bot_r))
    # vertex id -> row of control values, from the quads' own grids (same position = same values)
    vals = {}
    for qi, _ in seq:
        g = Q[qi]['g']
        for idx, (r, c) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))):
            vals.setdefault(Q[qi]['v'][idx], g[r, c].copy())
    grid = np.stack([np.stack([vals[t] for t, _ in cols]), np.stack([vals[b] for _, b in cols])])          # (2, n+1, 11)
    # lightmap coordinates follow the control's place in the grid, as the builder writes them (16 per control)
    for r in range(grid.shape[0]):
        for c in range(grid.shape[1]):
            grid[r, c, 9:11] = 16.0 * c, 16.0 * r
    # texture coordinates: one whole-4096 shift for the strip (the builder's recentre_uv, per patch)
    grid[..., 7:9] -= 4096.0 * np.round(grid[..., 7:9].mean(axis=(0, 1)) / 4096.0)
    return grid


def _winding_fix(records_in, records_out):
    """transposes a strip whose triangles face the other way than its source quads' (the transpose keeps every diagonal)"""
    ref = {}
    for ts in _tris_rounded_many([g for _m, _n, g in records_in]):
        for t in ts:
            ref[frozenset(t)] = _rot(t)
    fixed = []
    want_ts = [i for i, (_m, _n, g) in enumerate(records_out) if g.shape[0] == 2 and g.shape[1] >= 2]
    got = dict(zip(want_ts, _tris_rounded_many([records_out[i][2] for i in want_ts])))
    for i, (m, n, g) in enumerate(records_out):
        ts = got.get(i, [])
        t = ts[0] if ts else None
        if t is not None:
            want = ref.get(frozenset(t))
            if want is not None and want != _rot(t):
                g = np.ascontiguousarray(g.transpose(1, 0, 2))
                for r in range(g.shape[0]):
                    for c in range(g.shape[1]):
                        g[r, c, 9:11] = 16.0 * c, 16.0 * r
        fixed.append((m, n, g))
    return fixed


def check(records_in, records_out):
    """the triangles cod2map draws: same set, same winding, same material and collision flag, nothing lost or added"""
    def bag(recs):
        b = defaultdict(int)
        for (m, n, _g), ts in zip(recs, _tris_rounded_many([g for _m, _n, g in recs])):
            for t in ts:
                b[(m, n, _rot(t))] += 1
        return b
    a, b = bag(records_in), bag(records_out)
    if a != b:
        miss = sum(max(0, v - b.get(k, 0)) for k, v in a.items())
        extra = sum(max(0, v - a.get(k, 0)) for k, v in b.items())
        raise AssertionError('strip check FAILED: %d triangles missing or changed, %d extra (of %d)' % (miss, extra, sum(a.values())))
    return sum(a.values())


def _vertex_lines(grids, number):
    """(2026-12-11, speed: 2.2 million number() calls took ~6 s on Gas Station) every patch vertex line, formatted once per DISTINCT value
    (the same number() / %d text as before, so the same lines); returns one flat list in record, row, column order"""
    if not len(grids):
        return []
    flat = np.concatenate([np.asarray(g, np.float64).reshape(-1, np.shape(g)[-1]) for g in grids])
    F = flat[:, [0, 1, 2, 7, 8, 9, 10]]
    u, inv = np.unique(F, return_inverse=True)
    S = np.array([number(x) for x in u.tolist()], dtype=object)[np.asarray(inv).reshape(F.shape)]
    I = flat[:, 3:7]
    iu, iinv = np.unique(I, return_inverse=True)
    IS = np.array(['%d' % int(x) for x in iu.tolist()], dtype=object)[np.asarray(iinv).reshape(I.shape)]
    return ['v %s %s %s c %s %s %s %s t %s %s %s %s' % (s[0], s[1], s[2], i[0], i[1], i[2], i[3], s[3], s[4], s[5], s[6])
            for s, i in zip(S.tolist(), IS.tolist())]


def write_map(records, path, number):
    lines = ['iwmap 4', '"SuperTerrain" flags expanded active', '{', '"classname" "worldspawn"']
    vl = iter(_vertex_lines([grid for _, _, grid in records], number))
    for material, noncolliding, grid in records:
        rows, cols = grid.shape[:2]
        lines += ['{', 'guid "{%s}"' % str(uuid.uuid4()).upper(), 'mesh', '{', 'layer "SuperTerrain"']
        if noncolliding:
            lines.append('contents nonColliding;')
        lines += ['toolFlags;', material, 'lightmap_gray', f'{rows} {cols} 0 8']
        for _r in range(rows):
            lines.append('(')
            for _c in range(cols):
                lines.append(next(vl))
            lines.append(')')
        lines += ['}', '}']
    open(path, 'w', encoding='utf8', newline='\n').write('\n'.join(lines + ['}', '']))


def _convex(A, B, C, D):
    """polygon A B C D convex in plan (cod2map asserts on concave patch quads: collision.cpp tot_faces == triCount)"""
    turns = [(Q[0] - P[0]) * (R[1] - Q[1]) - (Q[1] - P[1]) * (R[0] - Q[0]) for P, Q, R in ((A, B, C), (B, C, D), (C, D, A), (D, A, B))]
    return all(t > 0 for t in turns) or all(t < 0 for t in turns)


def tri_strips(records, say=print):
    """the triangles of 2x2 patches -> zig-zag strips built from the TRIANGLES (the pairs are chosen as a strip grows, not taken from the
    builder's pairing): strip triangles (a0 b0 a1), (b0 b1 a1), (a1 b1 a2), (b1 b2 a2) ... = grid rows (a...), (b...), every quad
    (a_j a_j+1 b_j+1 b_j) convex in plan. A strip that ends on half a quad repeats its last top corner (as the builder's single-triangle
    patches: cod2map counts the collapsed half). Texture coordinates come from the position (the builder's world / uv_scale), so a strip
    made of several old patches has no seam."""
    keep = [r for r in records if r[2].shape[:2] != (2, 2)]
    pid, P = {}, []

    T, key = [], []
    # (2026-12-11, speed: 240,000 single np.cross calls) the two triangles' areas of every 2x2 patch in one go; an area within a factor 10 of
    # the 1e-9 cut is decided by the old per-triangle sum instead, so every keep / drop is the one the old code made
    sq = [g for _m, _n, g in records if g.shape[:2] == (2, 2)]
    if sq:
        Q = np.stack(sq)[..., :3]
        ar = np.stack([np.linalg.norm(np.cross(Q[:, 0, 1] - Q[:, 0, 0], Q[:, 1, 0] - Q[:, 0, 0]), axis=-1),
                       np.linalg.norm(np.cross(Q[:, 1, 1] - Q[:, 0, 1], Q[:, 1, 0] - Q[:, 0, 1]), axis=-1)], 1)
        sure = (ar > 1e-8) | (ar < 1e-10)
        areas = iter(zip((ar > 1e-9).tolist(), sure.tolist()))
    for m, n, g in records:
        if g.shape[:2] != (2, 2):
            continue
        R = np.round(g[..., :3], 3).tolist()          # (2026-12-10) rounded once per patch (the same keys; corners registered in the old order)
        A = g[..., :3]
        big, ok_ = next(areas)
        for w, (tri, (pa, pb, pc)) in enumerate(((((0, 0), (0, 1), (1, 0)), (A[0, 0], A[0, 1], A[1, 0])), (((0, 1), (1, 1), (1, 0)), (A[0, 1], A[1, 1], A[1, 0])))):
            if not (big[w] if ok_[w] else np.linalg.norm(np.cross(pb - pa, pc - pa)) > 1e-9):
                continue
            ids = []
            for r, c in tri:
                k = tuple(R[r][c])
                if k not in pid:
                    pid[k] = len(P); P.append(np.asarray(g[r, c], float))
                ids.append(pid[k])
            T.append(tuple(ids)); key.append((m, n))
    # uv scale of the builder: t = position / scale (+ whole 4096 shifts per old patch)
    g0 = next(g for _m, _n, g in records if g.shape[:2] == (2, 2))
    dx = g0[0, 1, 0] - g0[0, 0, 0]
    scale = dx / (g0[0, 1, 7] - g0[0, 0, 7]) if abs(g0[0, 1, 7] - g0[0, 0, 7]) > 1e-9 else 8.0
    edge = defaultdict(list)
    for i, t in enumerate(T):
        for k in range(3):
            edge[frozenset((t[k], t[(k + 1) % 3]))].append(i)
    used = [False] * len(T)

    def across(i, a, b):
        """the unused triangle on the other side of edge a-b from triangle i (same key), with its third corner"""
        for j in edge.get(frozenset((a, b)), ()):
            if j != i and not used[j] and key[j] == key[i]:
                c = next(v for v in T[j] if v != a and v != b)
                return j, c
        return None, None

    def free_deg(i):
        t = T[i]
        return sum(1 for k in range(3) if across(i, t[k], t[(k + 1) % 3])[0] is not None)

    def grow(i, a0, b0, a1):
        """strip from triangle i as (a0 b0 a1): its triangles and rows; does not mark anything"""
        tops, bots, tris = [a0, a1], [b0], [i]
        taken = {i}
        while len(tris) < 2 * MAX_QUADS:
            last = tris[-1]
            if len(tris) % 2 == 1:          # next: (b_j, b_j+1, a_j+1) across edge b_j - a_j+1
                bj, aj1 = bots[-1], tops[-1]
                j, c = across(last, bj, aj1)
                if j is None or j in taken:
                    break
                aj = tops[-2]
                if not _convex(P[aj][:2], P[aj1][:2], P[c][:2], P[bj][:2]):
                    break
                bots.append(c)
            else:                          # next: (a_j+1, b_j+1, a_j+2) across edge a_j+1 - b_j+1
                aj1, bj1 = tops[-1], bots[-1]
                j, c = across(last, aj1, bj1)
                if j is None or j in taken:
                    break
                tops.append(c)
            tris.append(j); taken.add(j)
        return tris, tops, bots
    order = sorted(range(len(T)), key=lambda i: (free_deg(i), i))
    out, lens = list(keep), []
    for i in order:
        if used[i]:
            continue
        a, b, c = T[i]
        best = None
        for a0, b0, a1 in ((a, b, c), (b, c, a), (c, a, b)):
            got = grow(i, a0, b0, a1)
            if best is None or len(got[0]) > len(best[0]):
                best = got
        tris, tops, bots = best
        if not key[i][1] and len(tris) > 1 and len(tris) % 2:
            # a COLLIDING strip never ends on half a quad: cod2map counts the collapsed half against its patch collision cap (69,162),
            # so the last triangle goes back to the pool (a later strip or pair takes it)
            tris, tops = tris[:-1], tops[:-1]
        for j in tris:
            used[j] = True
        if len(bots) < len(tops):          # ends on half a quad: its last bottom repeats the last top corner
            bots.append(tops[-1])
        rows = []
        for ids in (tops, bots):
            row = []
            for c_, v in enumerate(ids):
                p = P[v].copy()
                p[3:7] = P[v][3:7]
                p[7], p[8] = p[0] / scale, p[1] / scale
                row.append(p)
            rows.append(row)
        g = np.asarray(rows, float)
        for r in range(g.shape[0]):
            for c_ in range(g.shape[1]):
                g[r, c_, 9:11] = 16.0 * c_, 16.0 * r
        g[..., 7:9] -= 4096.0 * np.round(g[..., 7:9].mean(axis=(0, 1)) / 4096.0)
        out.append((key[i][0], key[i][1], g))
        lens.append(len(tris))
    if say:
        say('terrain strips: %d triangles -> %d strips (longest %d triangles, mean %.1f); %d other patches kept' % (
            len(T), len(lens), max(lens or [0]), sum(lens) / max(len(lens), 1), len(keep)))
    return out


def counted_collision(records):
    """what cod2map counts against its patch collision cap: 2 per quad of every colliding patch"""
    return sum(2 * (g.shape[0] - 1) * (g.shape[1] - 1) for _m, nc, g in records if not nc)


def rewrite(src, dst, say=print):
    def number(value):
        text = ('%.6f' % value).rstrip('0').rstrip('.')
        return '0' if text in ('', '-0') else text
    recs = read_patches(open(src, encoding='utf8').read())
    # colliding patches: the builder's own pairs chained into strips (the patch collision count cannot change: every quad stays a quad,
    # every single stays single); non-colliding backdrop: free triangle strips (no collision cap there)
    coll = [r for r in recs if not r[1]]
    back = [r for r in recs if r[1]]
    out = _winding_fix(recs, (strips(coll, say) if coll else []) + (tri_strips(back, say) if back else []))
    g0 = next(g for _m, _n, g in recs if g.shape[:2] == (2, 2) and abs(g[0, 1, 7] - g[0, 0, 7]) > 1e-9)
    scale = (g0[0, 1, 0] - g0[0, 0, 0]) / (g0[0, 1, 7] - g0[0, 0, 7])
    for _m, _n, g in out:          # texture coordinates from the position (no seam where old patches had other 4096 shifts)
        g[..., 7:9] = g[..., 0:2] / scale
        g[..., 7:9] -= 4096.0 * np.round(g[..., 7:9].mean(axis=(0, 1)) / 4096.0)
    n = check(recs, out)
    write_map(out, dst, number)
    rep = dict(patches_in=len(recs), patches_out=len(out), triangles_checked=n,
               colliding_patches_out=sum(1 for _m, nc, _g in out if not nc),
               counted_collision_in=counted_collision(recs), counted_collision_out=counted_collision(out))
    say('terrain strips: %s' % json.dumps(rep))
    return rep


if __name__ == '__main__':
    rewrite(sys.argv[1], sys.argv[2])
