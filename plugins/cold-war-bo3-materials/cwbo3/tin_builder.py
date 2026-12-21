# A self-contained copy of the Terrain Reconstructor's tools/bo3/tin_patch_terrain.py, made by the plugin author's vendor script (2026-11-26):
# the same code, with its two small helpers written into this file. Needs numpy, scipy and pydelatin.
"""Whole-map terrain as a TIN of single-triangle patches, all visible and all colliding.

BO3 caps colliding patch triangles (69,162 compile; 83,200 assert in cod2map's
curve/terrain collision), and a patch is a grid whose rows span its whole width,
so grids waste the cap on flat ground. A TIN (pydelatin's greedy insertion over
Cold War's exact collision heights) puts small triangles where the ground bends
and large ones where it is flat: about half the triangles of the best grid fit.

Neighbouring TIN triangles pair into one 2x2 patch. cod2map always splits a 2x2 mesh on
g[0,1]-g[1,0] (every quad of the compiled zm_zoo d3dbsp), so the pair is written with its
shared edge there and draws exactly the two TIN triangles. A triangle left without a partner
is a 2x2 patch whose last row repeats a corner; cod2map still counts it as two.
Its material is <material>_<surface> for the Cold War surface under the centroid,
so the visible ground is the collision and the navmesh, with Cold War's footsteps.
Triangles over a Cold War hole are left out.

--exact-holes cuts holes along Cold War's own outline instead: hole bit (r, c) removes the cell from
sample (r, c) to (r+1, c+1), and dropping whole TIN triangles by their centroid sample missed that by up
to 144 units on zm_silver. Every outline corner becomes a vertex; outline edges are unit grid edges, so
no other grid point lies in their diametral circle and a plain Delaunay triangulation always contains
them. Triangles inside a hole then drop exactly, and the worst sample of any triangle over its local
tolerance is inserted until none is. --hole-heights gives the real heights at hole samples (the
collision read leaves them NaN), which the outline corners need.

It also writes source_data/superterrain/<material>_surfaces.gdt: one copy of the installed
shader material per surface used (tools/bo3/cw_terrain_shader/install_bo3.py makes <material>).

usage (pydelatin is not a repo dependency):
    uv run --with pydelatin python tools/bo3/tin_patch_terrain.py \
        SURFACES.json MAP_SOURCE --stem zm_zoo_terrain --material zm_zoo_terrain --budget 69000
"""
import argparse
import heapq
import json
import sys
import uuid
from pathlib import Path

import numpy as np
from pydelatin import Delatin
from scipy.ndimage import distance_transform_edt
from scipy.spatial import Delaunay

import re          # noqa: E402

# ---- the two helpers the builder imports in its own repository, written in here so this file runs on its own ----------------------------
def number(value: float) -> str:
    text = ("%.6f" % value).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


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


def serialize(records):
    lines=['iwmap 4', '"SuperTerrain" flags expanded active', '{', '"classname" "worldspawn"']
    vl = iter(_vertex_lines([grid for _, grid in records], number))
    for (material, noncolliding), grid in records:
        rows,cols=grid.shape[:2]
        lines += ['{', 'guid "{%s}"' % str(uuid.uuid4()).upper(), 'mesh', '{', 'layer "SuperTerrain"']
        if noncolliding: lines.append('contents nonColliding;')
        lines += ['toolFlags;', material, 'lightmap_gray', f'{rows} {cols} 0 8']
        for _r in range(rows):
            lines.append('(')
            for _c in range(cols):
                lines.append(next(vl))
            lines.append(')')
        lines += ['}', '}']
    return '\n'.join(lines+['}', ''])


def write_surface_materials(source_data, material, surfaces):
    """<material>_<surface> copies of the shader material, differing only in surfaceType.

    They share its techset, images and cg00 origin, so every copy draws the same pixels;
    the surfaceType picks footsteps and impacts. Collision must be drawn geometry: noDraw
    and clip surfaces never reach the navmesh."""
    pattern = re.compile(r'\t"' + re.escape(material) + r'" \( "material\.gdf" \)\r?\n\t\{.*?\r?\n\t\}', re.S)
    for gdt in sorted((source_data / 'superterrain').glob('*.gdt')):
        match = pattern.search(gdt.read_bytes().decode())
        if match:
            break
    else:
        raise ValueError(f'No GDT under {source_data / "superterrain"} defines {material}')
    entry = match.group(0).replace('\r\n', '\n')
    if '"surfaceType"' not in entry:
        raise ValueError(f'{material} has no surfaceType key to vary')
    rows = ['{']
    for surface in surfaces:
        copy = entry.replace(f'"{material}" (', f'"{material}_{surface}" (', 1)
        rows.append(re.sub(r'"surfaceType" "[^"]*"', f'"surfaceType" "{surface}"', copy))
    rows.append('}')
    path = source_data / 'superterrain' / f'{material}_surfaces.gdt'
    path.write_bytes(('\n'.join(rows) + '\n').replace('\n', '\r\n').encode())
    return path
# ---------------------------------------------------------------------------------------------------------------------------------------

SURFACES = ('none bark brick carpet cloth concrete dirt flesh foliage glass grass gravel ice metal mud '
            'paper plaster rock sand snow water wood asphalt ceramic plastic rubber cushion fruit '
            'paintedmetal player tallgrass riotshield').split()
UV_SCALE = 8.0  # world units per texel; the Cold War shader ignores UVs, plain materials need ~0.5
TOLERANCES = (4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 40, 44, 48, 56, 64)  # BO4 cells are 16 units
FAR_STEPS = (40, 48, 64, 80, 96, 128)  # --exact-holes: looser tolerances away from the play area, tried when the patches do not fit


def convex(A, B, C, D):
    """Quad A B C D (diagonal A-C) is convex in plan: the other diagonal B-D splits it without a fold."""
    turns = [(Q[0] - P[0]) * (R[1] - Q[1]) - (Q[1] - P[1]) * (R[0] - Q[0])
             for P, Q, R in ((A, B, C), (B, C, D), (C, D, A), (D, A, B))]
    return all(t > 0 for t in turns) or all(t < 0 for t in turns)


def pair_triangles(verts, tris):
    """Join neighbours across a shared edge into convex quads (a, b, c, d), shared edge a-c.
    cod2map asserts in collision.cpp (tot_faces == triCount) on concave patch quads.
    Greedy minimum degree: the triangle with the fewest free neighbours pairs first, with its
    neighbour of fewest free neighbours, which leaves few singles on a triangulation.
    Returns the quads and the triangles left without a partner."""
    # (2026-12-11, speed) the shared edges and the convex test for all of them at once: the same pairs (an edge owned by exactly two
    # triangles), the same turn arithmetic as convex(); the order of `near` does not change the result (heap and min compare whole tuples)
    near = [[] for _ in tris]
    TT = np.asarray(tris, np.int64).reshape(-1, 3)
    if len(TT):
        u = np.concatenate([TT[:, 0], TT[:, 1], TT[:, 2]])
        v = np.concatenate([TT[:, 1], TT[:, 2], TT[:, 0]])
        own = np.tile(np.arange(len(TT)), 3)
        lo, hi = np.minimum(u, v), np.maximum(u, v)
        o = np.lexsort((own, hi, lo))
        lo, hi, own = lo[o], hi[o], own[o]
        start = np.r_[True, (lo[1:] != lo[:-1]) | (hi[1:] != hi[:-1])]
        gid = np.cumsum(start) - 1
        cnt = np.bincount(gid)
        first = np.nonzero(start)[0]
        two = first[cnt == 2]
        I, J, A_, C_ = own[two], own[two + 1], lo[two], hi[two]
        B_ = TT[I].sum(1) - A_ - C_
        D_ = TT[J].sum(1) - A_ - C_
        P = verts[:, :2]
        A, B, C, D = P[A_], P[B_], P[C_], P[D_]
        turns = [(Q[:, 0] - Pp[:, 0]) * (R[:, 1] - Q[:, 1]) - (Q[:, 1] - Pp[:, 1]) * (R[:, 0] - Q[:, 0])
                 for Pp, Q, R in ((A, B, C), (B, C, D), (C, D, A), (D, A, B))]
        Tn = np.stack(turns, 1)
        ok = (Tn > 0).all(1) | (Tn < 0).all(1)
        for i, j, a, c in zip(I[ok].tolist(), J[ok].tolist(), A_[ok].tolist(), C_[ok].tolist()):
            near[i].append((j, (a, c)))
            near[j].append((i, (a, c)))
    free = [True] * len(tris)
    degree = [len(n) for n in near]
    heap = [(degree[i], i) for i in range(len(tris))]
    heapq.heapify(heap)
    quads, matched = [], set()

    def take(i):
        free[i] = False
        for k, _ in near[i]:
            if free[k]:
                degree[k] -= 1
                heapq.heappush(heap, (degree[k], k))
    while heap:
        d, i = heapq.heappop(heap)
        if not free[i] or d != degree[i]:
            continue
        options = [(degree[j], j, edge) for j, edge in near[i] if free[j]]
        if not options:
            free[i] = False
            continue
        _, j, (a, c) = min(options)
        take(i)
        take(j)
        matched |= {i, j}
        quads.append((a, next(v for v in tris[i] if v not in (a, c)), c, next(v for v in tris[j] if v not in (a, c))))
    return quads, [t for k, t in enumerate(tris) if k not in matched]


def recentre_uv(grid):
    """Shift a patch's texels by whole 4096s (seamless for any texture up to 4096 wide): world/uv_scale
    reached +-131072 on zm_tungsten, against zoo's +-4096."""
    grid[..., 7:9] -= 4096.0 * np.round(grid[..., 7:9].mean(axis=(0, 1)) / 4096.0)
    return grid


def quad_patch(a, b, c, d, uv_scale=UV_SCALE):
    """2x2 grid [b a; c d]: the shared edge a-c on cod2map's g[0,1]-g[1,0] diagonal, so it
    draws triangles (b, a, c) and (a, d, c). Transposing keeps that diagonal and fixes the winding."""
    cells = {(0, 0): b, (0, 1): a, (1, 0): c, (1, 1): d}
    if np.cross(a - b, c - b)[2] > 0:
        cells = {(0, 0): b, (0, 1): c, (1, 0): a, (1, 1): d}
    grid = np.zeros((2, 2, 11))
    for (r, q), p in cells.items():
        grid[r, q, :3] = p
        grid[r, q, 3:7] = 255
        grid[r, q, 7:9] = p[0] / uv_scale, p[1] / uv_scale
        grid[r, q, 9:11] = 16.0 * q, 16.0 * r
    return recentre_uv(grid)


def _fill(P, uv_scale):
    """n x 2 x 2 x 3 corner positions -> n x 2 x 2 x 11 patch grids (as quad_patch / triangle_patch fill them, then recentre_uv)"""
    n = len(P)
    G = np.zeros((n, 2, 2, 11))
    G[..., :3] = P
    G[..., 3:7] = 255
    G[..., 7] = P[..., 0] / uv_scale
    G[..., 8] = P[..., 1] / uv_scale
    G[:, :, 1, 9] = 16.0
    G[:, 1, :, 10] = 16.0
    for i in range(n):          # recentre_uv per patch: its own mean over the four corners, exactly as before
        G[i, ..., 7:9] -= 4096.0 * np.round(G[i, ..., 7:9].mean(axis=(0, 1)) / 4096.0)
    return G


def quad_patches(W, quads, uv_scale=UV_SCALE):
    """(2026-12-11, speed) quad_patch for every quad at once: same cells, same winding test, same values"""
    Q = np.asarray(quads, np.int64).reshape(-1, 4)
    a, b, c, d = W[Q[:, 0]], W[Q[:, 1]], W[Q[:, 2]], W[Q[:, 3]]
    u, v = a - b, c - b
    flip = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) > 0
    P = np.empty((len(Q), 2, 2, 3))
    P[:, 0, 0], P[:, 1, 1] = b, d
    P[:, 0, 1] = np.where(flip[:, None], c, a)
    P[:, 1, 0] = np.where(flip[:, None], a, c)
    return _fill(P, uv_scale)


def triangle_patches(W, tris, uv_scale=UV_SCALE):
    """(2026-12-11, speed) triangle_patch for every triangle at once"""
    T = np.asarray(tris, np.int64).reshape(-1, 3)
    a, b, c = W[T[:, 0]], W[T[:, 1]], W[T[:, 2]]
    u, v = b - a, c - a
    flip = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) > 0
    P = np.empty((len(T), 2, 2, 3))
    P[:, 0, 0] = np.where(flip[:, None], b, a)
    P[:, 0, 1] = np.where(flip[:, None], a, b)
    P[:, 1, 0], P[:, 1, 1] = c, c
    return _fill(P, uv_scale)


def triangle_patch(a, b, c, uv_scale=UV_SCALE):
    """2x2 grid [a b; c c], wound like the builder's patches (cross of column and row steps points down)."""
    if np.cross(b - a, c - a)[2] > 0:
        a, b = b, a
    grid = np.zeros((2, 2, 11))
    for (r, q), p in {(0, 0): a, (0, 1): b, (1, 0): c, (1, 1): c}.items():
        grid[r, q, :3] = p
        grid[r, q, 3:7] = 255
        grid[r, q, 7:9] = p[0] / uv_scale, p[1] / uv_scale
        grid[r, q, 9:11] = 16.0 * q, 16.0 * r
    return recentre_uv(grid)


def raster(xy, tris, batch=2000000):
    """Every grid sample inside or on each triangle, many triangles at once (2026-12-07, Gas Station: the one-triangle-at-a-time
    loops took most of a ~10 minute build over ~480,000 triangles). Triangles are grouped by bounding box, rounded up to powers of
    two, and evaluated together. Yields (t, X, Y, w0, w1, w2): t indexes tris, w are the barycentric weights at sample (X, Y).
    The same test as the loops it replaces: a sample is on a triangle when all three weights are >= -1e-9, so edges and
    corners count for every triangle that has them; the samples of one triangle always come in one batch, in row order."""
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    if not len(tris):
        return
    P = np.asarray(xy, np.float64)[:, :2][tris]  # n x 3 x 2
    lo = np.floor(P.min(1)).astype(np.int64)
    hi = np.floor(P.max(1)).astype(np.int64)
    box = np.left_shift(1, np.ceil(np.log2(hi - lo + 1)).astype(np.int64))  # n x 2: bucket width and height
    keys = box[:, 0] * (1 << 32) + box[:, 1]
    for key in np.unique(keys):
        bw, bh = int(key >> 32), int(key & 0xffffffff)
        idx = np.nonzero(keys == key)[0]
        oy, ox = np.divmod(np.arange(bw * bh, dtype=np.int64), bw)
        per = max(1, batch // (bw * bh))
        for s in range(0, len(idx), per):
            ii = idx[s:s + per]
            X, Y = lo[ii, 0, None] + ox, lo[ii, 1, None] + oy
            (x0, y0), (x1, y1), (x2, y2) = [(P[ii, k, 0, None], P[ii, k, 1, None]) for k in range(3)]
            with np.errstate(divide='ignore', invalid='ignore'):
                det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
                w0 = ((y1 - y2) * (X - x2) + (x2 - x1) * (Y - y2)) / det
                w1 = ((y2 - y0) * (X - x2) + (x0 - x2) * (Y - y2)) / det
                w2 = 1 - w0 - w1
                on = (X <= hi[ii, 0, None]) & (Y <= hi[ii, 1, None]) & (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
            r, c = np.nonzero(on)
            yield ii[r], X[r, c], Y[r, c], w0[r, c], w1[r, c], w2[r, c]


def exact_hole_tin(seed, true, hole_cell, tolerance_at):
    """Seed vertices (x, y) plus every hole-outline corner, Delaunay-triangulated, hole cells dropped, then
    refined until every covered sample is within tolerance_at of true. Returns verts (x, y, z) and triangles."""
    padded = np.pad(hole_cell[:-1, :-1], 1, constant_values=False)  # padded[r+1, c+1] is cell (r, c)
    around = np.stack([padded[:-1, :-1], padded[:-1, 1:], padded[1:, :-1], padded[1:, 1:]])  # cells at corner (r, c)
    rows, cols = np.nonzero(around.any(0) & ~around.all(0))
    points = {(int(x), int(y)) for x, y in seed} | set(zip(cols.tolist(), rows.tolist()))
    # (2026-12-11, speed) a triangle's check depends only on its three corners (their samples, heights and tolerances): one that passed
    # a round and is still in the next triangulation passes again, so only the NEW triangles are rastered. Same result, round by round.
    passed = set()
    while True:
        xy = np.array(sorted(points), np.float64)
        tris = Delaunay(xy).simplices
        centre = xy[tris].mean(1)
        tris = tris[~hole_cell[np.floor(centre[:, 1]).astype(int), np.floor(centre[:, 0]).astype(int)]]
        z = true[xy[:, 1].astype(int), xy[:, 0].astype(int)]
        ixy = xy.astype(np.int64)
        corner = ixy[tris]                                            # n x 3 x 2: the corners by grid position (stable between rounds)
        cs = np.sort(corner[:, :, 0] * (1 << 32) + corner[:, :, 1], axis=1)
        keys = [tuple(r) for r in cs.tolist()]
        fresh = np.array([k not in passed for k in keys], bool)
        worst = set()
        bad_tris = set()
        for t, X, Y, w0, w1, w2 in raster(xy, tris[fresh]):
            t = np.nonzero(fresh)[0][t]
            zt = z[tris[t]]
            over = np.abs(w0 * zt[:, 0] + w1 * zt[:, 1] + w2 * zt[:, 2] - true[Y, X]) / tolerance_at[Y, X]
            bad = over > 1
            if bad.any():  # per triangle its worst sample (the first in row order on a tie, as argmax picked)
                t, X, Y, over = t[bad], X[bad], Y[bad], over[bad]
                o = np.lexsort((-over, t))
                first = o[np.r_[True, t[o][1:] != t[o][:-1]]]
                worst |= set(zip(X[first].tolist(), Y[first].tolist()))
                bad_tris.update(t[first].tolist())
        for i in np.nonzero(fresh)[0].tolist():
            if i not in bad_tris:
                passed.add(keys[i])
        if not worst:
            return np.c_[xy, z], list(tris)
        points |= worst


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('surfaces', type=Path, help='cw_terrain_surfaces.py JSON (its _heights.npy and _slots.npy beside it)')
    ap.add_argument('map_source', type=Path)
    ap.add_argument('--stem', required=True)
    ap.add_argument('--material', required=True)
    ap.add_argument('--budget', type=int, default=62000,
                    help='colliding triangles; the real cap depends on shape (zoo 61,424 clean, 68,808 asserted)')
    ap.add_argument('--focus-rect', type=float, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'),
                    help='world rectangle held to a tighter tolerance (the playable area)')
    ap.add_argument('--min-tolerance', type=float, default=0.0, help='skip tolerances finer than this')
    ap.add_argument('--max-outside', type=float, default=64.0, help='loosest tolerance allowed outside the focus')
    ap.add_argument('--ramp', type=float, default=1024.0, help='world units over which the tolerance eases out')
    ap.add_argument('--uv-scale', type=float, default=UV_SCALE,
                    help='world units per texel (0.5 tiles a 1024 texture every 512 units)')
    ap.add_argument('--collide-rect', type=float, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'),
                    help='only patches inside collide; the rest is free nonColliding backdrop. zm_tungsten '
                         '(to +-65536) lost 8.5%% of its collision behind collision.cpp:1653 asserts; zoo (+-32747) none')
    ap.add_argument('--max-patches', type=int, default=150000, help='drawn patches, colliding or not')
    ap.add_argument('--focus-colliding', action='store_true',
                    help='hold the samples the source collides on to the tighter tolerance (BO4 sectors)')
    ap.add_argument('--exact-holes', action='store_true',
                    help='cut holes along the Cold War cell outline (needs --focus-rect, --tolerance, --hole-heights)')
    ap.add_argument('--hole-heights', type=Path, help='.npy heights at every sample, holes included (capture_height.npy)')
    ap.add_argument('--tolerance', type=float, help='--exact-holes: tolerance outside the focus')
    ap.add_argument('--focus-tolerance', type=float, default=1.5, help='--exact-holes: tolerance inside the focus')
    ap.add_argument('--fine-mask', type=Path, help='--exact-holes: .npy bool array like the heights: samples held to --fine-tolerance (terrain_contact.py:'
                                                   ' where the map\'s geometry touches the ground)')
    ap.add_argument('--fine-tolerance', type=float, default=0.25, help='tolerance at the --fine-mask samples')
    ap.add_argument('--rendered-out', type=Path, help='(2026-12-16) save the height BO3 draws at every sample (.npy, NaN where nothing): '
                                                     'terrain_contact.floor_pokes compares it with the floors laid over the ground')
    args = ap.parse_args()
    if args.exact_holes and not (args.focus_rect and args.tolerance and args.hole_heights):
        raise SystemExit('--exact-holes needs --focus-rect, --tolerance and --hole-heights')
    if (args.map_source / '_prefabs' / 'superterrain' / args.stem).exists():
        raise SystemExit(f'{args.stem} already exists under _prefabs/superterrain; pick another --stem')
    meta = json.loads(args.surfaces.read_text())
    grid = meta['grid']
    stem = str(args.surfaces)[:-len('.json')]
    heights, slots = np.load(stem + '_heights.npy'), np.load(stem + '_slots.npy')
    surface_of_slot = {L['slot']: SURFACES[L['surface_type']] for L in meta['layers']}
    noncolliding = set(meta.get('noncolliding_slots', []))  # bo4_tin_inputs: drawn, never collided
    ox, oy = grid['bounds_min'][:2]
    step = grid['units_per_sample']
    # Hole samples take the nearest real height: triangles on a hole's edge keep vertices inside it,
    # and a flat median fill stood them up as walls (925 vertices on zm_tungsten, collision.cpp:1131).
    nearest = distance_transform_edt(np.isnan(heights), return_distances=False, return_indices=True)
    filled = heights[tuple(nearest)].astype(np.float64)

    # A tighter tolerance over the focus: pydelatin takes one tolerance, so the heights it fits
    # are scaled by a weight (gain inside, 1 outside, easing linearly over --ramp); its one
    # tolerance T then means T/gain inside. Vertices keep the true heights.
    rows_i, cols_i = np.mgrid[0:filled.shape[0], 0:filled.shape[1]]
    if args.focus_rect:
        fx0, fy0, fx1, fy1 = [(v - o) / step for v, o in zip(args.focus_rect, (ox, oy, ox, oy))]
        dist = np.hypot(np.clip(np.maximum(fx0 - cols_i, cols_i - fx1), 0, None),
                        np.clip(np.maximum(fy0 - rows_i, rows_i - fy1), 0, None)) * step
        ease = np.clip(1 - dist / args.ramp, 0, 1)
        gains = (12, 10, 8, 6, 5, 4, 3, 2)
    elif args.focus_colliding:
        solid = (slots >= 0) & ~np.isin(slots, list(noncolliding))
        ease = np.clip(1 - distance_transform_edt(~solid) * step / args.ramp, 0, 1)
        gains = (12, 10, 8, 6, 5, 4, 3, 2)
    else:
        ease, gains = np.zeros(filled.shape), (1,)
    base = filled - np.median(filled)

    def fit(gain, tolerance):
        weight = 1 + (gain - 1) * ease
        tin = Delatin(base * weight, width=filled.shape[1], height=filled.shape[0], max_error=tolerance)
        verts, tris = np.asarray(tin.vertices, np.float64), np.asarray(tin.triangles)
        verts[:, 1] = filled.shape[0] - 1 - verts[:, 1]  # pydelatin counts y up from the last row
        verts[:, 2] = filled[verts[:, 1].astype(int), verts[:, 0].astype(int)]  # true heights
        centre = verts[tris, :2].mean(1) if len(tris) else np.zeros((0, 2))
        r, c = np.round(centre[:, 1]).astype(int), np.round(centre[:, 0]).astype(int)
        kept = list(tris[~np.isnan(heights[r, c]) & (slots[r, c] >= 0)])  # a Cold War hole under the centroid: map geometry fills it
        return verts, kept

    # (2026-12-11, speed: 390,000 per-patch calls of tiny numpy means took ~12 s on Gas Station) the slot and collision of every patch,
    # computed for all patches at once by prime(); the same arithmetic as slot_at / collides below (same means in the same order, the
    # same truncation / round-half-even), which stay the reference and answer anything not primed.
    slot_cache, coll_cache = {}, {}

    def prime(patches):
        nc = np.array(sorted(noncolliding), np.int64) if noncolliding else np.zeros(0, np.int64)
        groups = {}
        for p_ in patches:
            k_ = tuple(int(i) for i in p_)
            if k_ not in slot_cache:
                groups.setdefault(len(k_), []).append(k_)
        for _n, ks in groups.items():
            A = np.array(ks, np.int64)
            V = verts[A]
            if args.exact_holes:
                r, c = V[:, :, 1].mean(1).astype(np.int64), V[:, :, 0].mean(1).astype(np.int64)
            else:
                r, c = np.round(V[:, :, 1].mean(1)).astype(np.int64), np.round(V[:, :, 0].mean(1)).astype(np.int64)
                neg = slots[r, c] < 0
                r = np.where(neg, np.round(V[:, 0, 1]).astype(np.int64), r)
                c = np.where(neg, np.round(V[:, 0, 0]).astype(np.int64), c)
            sl = slots[r, c].astype(np.int64)
            col = ~np.isin(sl, nc)
            if args.collide_rect:
                x0, y0, x1, y1 = args.collide_rect
                X, Y = ox + V[:, :, 0] * step, oy + V[:, :, 1] * step
                col &= ((X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)).all(1)
            for k_, s_, c_ in zip(ks, sl.tolist(), col.tolist()):
                slot_cache[k_], coll_cache[k_] = s_, c_

    def slot_at(ids):
        k_ = tuple(int(i) for i in ids)
        if k_ in slot_cache:
            return slot_cache[k_]
        return _slot_at(ids)

    def collides(ids):
        k_ = tuple(int(i) for i in ids)
        if k_ in coll_cache:
            return coll_cache[k_]
        return _collides(ids)

    def _slot_at(ids):
        if args.exact_holes:  # the cell under the centroid; never a hole, since no triangle crosses an outline
            return int(slots[int(verts[list(ids), 1].mean()), int(verts[list(ids), 0].mean())])
        r, c = int(round(verts[list(ids), 1].mean())), int(round(verts[list(ids), 0].mean()))
        if slots[r, c] < 0:
            r, c = int(round(verts[ids[0], 1])), int(round(verts[ids[0], 0]))
        return int(slots[r, c])

    def _collides(ids):
        if _slot_at(ids) in noncolliding:
            return False
        if not args.collide_rect:
            return True
        x0, y0, x1, y1 = args.collide_rect
        x, y = ox + verts[list(ids), 0] * step, oy + verts[list(ids), 1] * step
        return bool((x >= x0).all() and (x <= x1).all() and (y >= y0).all() and (y <= y1).all())

    best = None
    if args.exact_holes:
        true = heights.astype(np.float64)
        given = np.load(args.hole_heights)
        h, w = min(true.shape[0], given.shape[0]), min(true.shape[1], given.shape[1])
        true[:h, :w] = np.where(np.isnan(true[:h, :w]), given[:h, :w], true[:h, :w])
        true = true[tuple(distance_transform_edt(np.isnan(true), return_distances=False, return_indices=True))]
        # (2026-12-07, Gas Station: 239,186 patches at 32 units on the horizon, budget 150,000) the drawn patches are mostly the far
        # terrain. When they do not fit, the tolerance away from the play area loosens step by step (FAR_STEPS, up to --max-outside)
        # inside this one run; the play area keeps --focus-tolerance and the colliding count is checked at every step. After the first
        # exact pass, patches per seed triangle is known: a step whose quick seed fit already shows too many patches is skipped.
        fars = [args.tolerance] + [t for t in FAR_STEPS if args.tolerance < t <= args.max_outside]
        ratio = None
        fine = None
        if args.fine_mask:          # (2026-12-08) samples the map's geometry touches: held to --fine-tolerance (terrain_contact.py)
            fine = np.load(args.fine_mask).astype(bool)
            if fine.shape != true.shape:
                raise SystemExit(f'--fine-mask is {fine.shape}, the heights are {true.shape}')

        def tolerance_map(t):
            t = np.broadcast_to(np.asarray(t, np.float64), true.shape)
            return np.where(fine, np.minimum(t, args.fine_tolerance), t) if fine is not None else t
        for n, tolerance in enumerate(fars):
            gain = tolerance / args.focus_tolerance
            seed, seed_kept = fit(gain, tolerance)
            if ratio and n + 1 < len(fars) and ratio * len(seed_kept) > args.max_patches:
                print(f'about {int(ratio * len(seed_kept))} patches at {tolerance} units away from the play area: trying {fars[n + 1]}', file=sys.stderr, flush=True)
                continue
            verts, kept = exact_hole_tin(seed[:, :2], true, slots < 0, tolerance_map(tolerance / (1 + (gain - 1) * ease)))
            quads, singles = pair_triangles(verts, kept)
            prime(quads + [tuple(t) for t in singles])
            counted = 2 * sum(collides(p) for p in quads + [tuple(t) for t in singles])
            if counted > args.budget:
                raise SystemExit(f'exact holes need {counted} colliding triangles, over --budget {args.budget}')
            need = len(quads) + len(singles)
            if need <= args.max_patches:
                break
            ratio = need / max(len(seed_kept), 1)
            if n + 1 < len(fars):
                print(f'{need} patches at {tolerance} units away from the play area, over --max-patches {args.max_patches}: trying {fars[n + 1]}', file=sys.stderr, flush=True)
        else:          # (2026-11-30) the drawn patches are a budget too: the caller tries a coarser play area
            raise SystemExit(f'exact holes need {need} patches even at {fars[-1]} units away from the play area, over --max-patches {args.max_patches}')
        best = (tolerance / gain, gain, tolerance, verts, kept, quads, singles, counted)
    for gain in gains if best is None else ():  # per gain, the tightest outside tolerance that fits; keep the tightest focus
        for tolerance in TOLERANCES:
            if tolerance < args.min_tolerance:
                continue
            if tolerance > args.max_outside:
                break
            verts, kept = fit(gain, tolerance)
            all_collide = not args.collide_rect and not noncolliding
            if len(kept) > 2 * args.max_patches or (all_collide and len(kept) > args.budget):
                continue  # skip hopeless fits
            quads, singles = pair_triangles(verts, kept)
            # cod2map counts a single-triangle patch's collapsed half too: every patch is two.
            counted = 2 * sum(collides(p) for p in quads + [tuple(t) for t in singles])
            if counted <= args.budget and len(quads) + len(singles) <= args.max_patches:
                if best is None or tolerance / gain < best[0]:
                    best = (tolerance / gain, gain, tolerance, verts, kept, quads, singles, counted)
                break
    if best is None:
        raise SystemExit('no tolerance fits the triangle budget')
    _, gain, tolerance, verts, kept, quads, singles, counted = best
    world = np.c_[ox + verts[:, 0] * step, oy + verts[:, 1] * step, verts[:, 2]]
    records, used = [], {}
    prime(list(quads) + [tuple(t) for t in singles])

    def material_at(ids):
        slot = slot_at(ids)
        name = args.material if slot in noncolliding else f'{args.material}_{surface_of_slot.get(slot, "grass")}'
        used[name] = used.get(name, 0) + 1
        return name
    QG = quad_patches(world, quads, args.uv_scale) if len(quads) else []
    for quad, grid in zip(quads, QG):
        records.append(((material_at(quad), not collides(quad)), grid))
    TG = triangle_patches(world, singles, args.uv_scale) if len(singles) else []
    for tri, grid in zip(singles, TG):
        records.append(((material_at(tuple(tri)), not collides(tri)), grid))

    # Error of the TIN surface at every exact sample it covers (holes excluded).
    rendered = np.full(heights.shape, np.nan)
    kt = np.asarray(kept, np.int64).reshape(-1, 3)
    for t, X, Y, w0, w1, w2 in raster(verts, kt):
        zt = verts[kt[t], 2]
        rendered[Y, X] = w0 * zt[:, 0] + w1 * zt[:, 1] + w2 * zt[:, 2]
    both = ~np.isnan(heights) & ~np.isnan(rendered)
    err = np.abs(rendered - heights)[both]
    if args.rendered_out:
        np.save(str(args.rendered_out), rendered.astype(np.float32))
    stats = lambda e: {f'p{q}': round(float(np.percentile(e, q)), 3) for q in (50, 90, 99, 100)} if np.size(e) else None          # a focus over everything leaves no 'outside'
    focus_stats = None
    if args.focus_rect:
        inside = (cols_i >= fx0) & (cols_i <= fx1) & (rows_i >= fy0) & (rows_i <= fy1)
        focus_stats = {'focus': stats(np.abs(rendered - heights)[both & inside]),
                       'outside': stats(np.abs(rendered - heights)[both & ~inside])}
    elif args.focus_colliding:
        focus_stats = {'colliding': stats(np.abs(rendered - heights)[both & solid]),
                       'drawn_only': stats(np.abs(rendered - heights)[both & ~solid])}
    out = args.map_source / '_prefabs' / 'superterrain' / args.stem
    out.mkdir(parents=True, exist_ok=False)
    (out / 'terrain.map').write_text(serialize(records))
    master = ['iwmap 4', '"script_startingnumber" 0', '"SuperTerrain" flags expanded  active',
              '"_prefabs" flags prefab expanded', f'"_prefabs/superterrain/{args.stem}/terrain.map" flags prefab expanded',
              '// entity 0', '{', f'guid "{{{str(uuid.uuid4()).upper()}}}"', '"classname" "worldspawn"', '}',
              '// entity 1', '{', f'guid "{{{str(uuid.uuid4()).upper()}}}"', 'layer "SuperTerrain"',
              '"classname" "misc_prefab"', f'"model" "_prefabs/superterrain/{args.stem}/terrain.map"', '"origin" "0 0 0"', '}']
    (out.parent / f'{args.stem}_master.map').write_text('\n'.join(master) + '\n')
    report = {'stem': args.stem, 'tolerance_units': tolerance, 'focus_gain': gain,
              'focus_tolerance_units': round(tolerance / gain, 3), 'focus_rect': args.focus_rect,
              'height_error_by_area': focus_stats, 'tin_triangles': len(kept),
              'quad_patches': len(quads), 'single_triangle_patches': len(singles),
              'counted_collision_triangles': counted, 'collide_rect': args.collide_rect, 'patches': len(records),
              'controls': 4 * len(records), 'materials': used,
              'note': 'quads draw the TIN diagonal (cod2map splits g[0,1]-g[1,0]); error below is what BO3 draws',
              'height_error_units': {f'p{q}': round(float(np.percentile(err, q)), 3) for q in (50, 90, 99, 100)}}
    if args.fine_mask:          # (2026-12-08) the error where the map's geometry touches the ground
        fm = np.load(args.fine_mask).astype(bool)
        report['fine_mask'] = {'samples': int(fm.sum()), 'tolerance_units': args.fine_tolerance,
                               'error_units': stats(np.abs(rendered - heights)[both & fm])}
    surfaces = sorted(n[len(args.material) + 1:] for n in used if n != args.material)
    if surfaces:
        report['surface_gdt'] = str(write_surface_materials(args.map_source.parent / 'source_data', args.material, surfaces))
    (out / 'tin_report.json').write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
