"""Terrain sources for inject_terrain.py: every reader returns a list of pieces, one per Cold War height grid (or per material).

A piece is a dict:
    material  the BO3 material name the surfaces get (the translated Cold War terrain shader material the export writes)
    pos       float64 (V, 3) BO3 world positions
    tris      int64   (T, 3) vertex indices (any winding: the injector orients them as cod2map does)
    lmap      float32 (V, 2) lightmap uv, or None (written as 0, 0)
    what      one line: where it came from and how
    stats     dict of counts and measured errors

Readers (picked by the file):
  *.json  cw-terrain-surfaces-v1 height grid as the exporter reads it from the game (`<stem>.json`, `<stem>_heights.npy`,
          `<stem>_slots.npy`; the exporter keeps them in parts\\terrain\\_work\\ when CWBO3_KEEP_WORK=1). THE 1:1 SOURCE: every sample
          of Cold War's height grid, holes cut on Cold War's own cell outline (tin_builder.py --exact-holes rule: hole bit (r, c)
          removes cell (r, c)-(r+1, c+1)). --max-error E > 0 merges flat square blocks (2..max-block cells) into two triangles
          where every sample is within E units (checked against the true heights); 0 = every sample, no merging.
  *.bin   Map Kit viewer terrain (PWG1: positions + triangles, every grid of the map; holes already cut). NOT 1:1: flat blocks
          are drawn every 4 samples (mapkit_core\\terrain.py build_mesh). Grids are told apart by their vertex ranges.
  *.map   the export's TIN terrain prefab (terrain.map, or the <set>_tin_master.map that places them): the same triangles cod2map
          draws from those patches (quads split on g[r,c+1]-g[r+1,c], terrain_strips.py), material per patch, lightmap uv per
          patch corner (lu, lv / 16). NOT 1:1 either: the TIN is fitted to the compile budgets (0.5 near, 16-32 units far).

Review: 'REVIEW - Terrain.md' (route B).
"""
import json
import re
import struct
from pathlib import Path

import numpy as np


# ------------------------------------------------------------------ the 1:1 height grid
def _fill(h):
    """Heights for hole samples (only so triangles on a hole's edge have a sane corner): repeated neighbour averaging, no scipy
    (the Map Kit's own _fill_holes)."""
    h = h.astype(np.float64)
    todo = ~np.isfinite(h)
    for _ in range(4096):
        if not todo.any():
            break
        pad = np.pad(h, 1, constant_values=np.nan)
        nb = np.stack([pad[:-2, 1:-1], pad[2:, 1:-1], pad[1:-1, :-2], pad[1:-1, 2:]])
        ok = np.isfinite(nb)
        mean = np.where(ok, nb, 0).sum(0) / np.maximum(ok.sum(0), 1)
        grow = todo & ok.any(0)
        h[grow] = mean[grow]
        todo &= ~grow
    h[~np.isfinite(h)] = np.nanmin(h) if np.isfinite(h).any() else 0.0
    return h


def _block_surface(zc, S):
    """two triangles over an S x S block from its corner heights (..., 4) = a (r, c), b (r, c+S), c (r+S, c), d (r+S, c+S), split on
    b-c like build_mesh / cod2map's g[r,c+1]-g[r+1,c] -> heights at the (S+1) x (S+1) samples (..., S+1, S+1)"""
    t = np.arange(S + 1) / S
    v, u = np.meshgrid(t, t, indexing='ij')          # v down the rows, u along the columns
    za, zb, zcc, zd = (zc[..., k, None, None] for k in range(4))
    lower = za + u * (zb - za) + v * (zcc - za)
    upper = zd + (1 - u) * (zcc - zd) + (1 - v) * (zb - zd)
    return np.where(u + v <= 1, lower, upper)


def grid_piece(json_path, material, max_error=0.0, max_block=64, say=print, split_slots=True, rect=None, far_error=None, ramp=4096.0):
    """split_slots (2026-12-06, for terrain collision): a coarse block is merged only when all its cells have the same Cold War surface
    layer (slot), so every triangle has one exact surface (footsteps, impacts). The drawn and the colliding terrain use this same mesh, so
    they match triangle for triangle. The piece also gets tri_slot: the layer slot of each triangle (a cell's slot = its (r, c) sample, as
    the hole rule) and layers: the grid's layer table.
    rect [x0, y0, x1, y1] + far_error (2026-12-06): graded error. A block touching rect is held to max_error; farther out the allowed
    error grows linearly with the block's distance from rect, reaching far_error at `ramp` units (the TIN prefab's graded rule; nobody
    reaches the far desert). Without rect every block is held to max_error."""
    json_path = Path(json_path)
    meta = json.loads(json_path.read_text(encoding='utf8'))
    if meta.get('schema') != 'cw-terrain-surfaces-v1':
        raise ValueError('%s: not a cw-terrain-surfaces-v1 height grid' % json_path)
    stem = str(json_path)[:-len('.json')]
    g = meta['grid']
    ups = float(g['units_per_sample'])
    x0, y0 = map(float, g['bounds_min'][:2])
    true = np.load(stem + '_heights.npy').astype(np.float64)
    slots = np.load(stem + '_slots.npy')
    if true.shape != slots.shape:
        raise ValueError('%s: heights %s and slots %s differ in shape' % (json_path.name, true.shape, slots.shape))
    k = int(meta.get('grid_index') or 0)
    filled_path = json_path.parent / ('terrain_g%d_filled.npy' % k)
    if filled_path.is_file() and np.load(filled_path, mmap_mode='r').shape == true.shape:
        Z = np.load(filled_path).astype(np.float64)
        fill_how = 'hole heights from the exporter (%s)' % filled_path.name
    else:
        Z = _fill(true)
        fill_how = 'hole heights by neighbour averaging (no %s beside the grid)' % filled_path.name
    Z = np.where(np.isfinite(true), true, Z)
    R, C = Z.shape

    def _distance(i, j, S):
        """distance of blocks (i, j) of size S cells from rect (0 = touching or inside; 0 everywhere without rect)"""
        if rect is None:
            return np.zeros(np.shape(i), np.float64)
        bx0, bx1 = x0 + j * S * ups, x0 + (j * S + S) * ups
        by0, by1 = y0 + i * S * ups, y0 + (i * S + S) * ups
        dx = np.maximum(np.maximum(rect[0] - bx1, bx0 - rect[2]), 0.0)
        dy = np.maximum(np.maximum(rect[1] - by1, by0 - rect[3]), 0.0)
        return np.hypot(dx, dy)

    def _tolerance(i, j, S):
        """allowed error of blocks (i, j) of size S cells: max_error near rect, growing to far_error at `ramp` units from it"""
        if rect is None or far_error is None or far_error <= max_error:
            return max_error
        return max_error + (far_error - max_error) * np.clip(_distance(i, j, S) / max(ramp, 1.0), 0.0, 1.0)

    hole = slots[:-1, :-1] < 0                      # (R-1, C-1) cells; tin_builder --exact-holes rule
    covered = np.zeros((R - 1, C - 1), bool)        # cells inside an accepted coarse block
    Zp = Z.copy()                                   # pinned heights (fine vertices on a coarse block's edge)
    accepted = []                                   # (rows, cols, S) of accepted blocks per level
    if max_error > 0:
        S = 1
        while S * 2 <= max_block:
            S *= 2
        while S >= 2:
            nbr, nbc = (R - 1) // S, (C - 1) // S
            if nbr and nbc:
                cells_h = hole[:nbr * S, :nbc * S].reshape(nbr, S, nbc, S).any(axis=(1, 3))
                cells_c = covered[:nbr * S, :nbc * S].reshape(nbr, S, nbc, S).any(axis=(1, 3))
                cand = ~cells_h & ~cells_c
                if split_slots:          # one surface layer per block, where players walk (inside rect; everywhere without rect)
                    cs = slots[:nbr * S, :nbc * S].reshape(nbr, S, nbc, S)
                    ii, jj = np.meshgrid(np.arange(nbr), np.arange(nbc), indexing='ij')
                    cand &= (cs.max(axis=(1, 3)) == cs.min(axis=(1, 3))) | (_distance(ii, jj, S) > 0)
                bi, bj = np.nonzero(cand)
                ok = np.zeros(len(bi), bool)
                for s0 in range(0, len(bi), 4096):          # in batches: (n, S+1, S+1) samples each
                    i, j = bi[s0:s0 + 4096], bj[s0:s0 + 4096]
                    rr = (i * S)[:, None] + np.arange(S + 1)[None, :]
                    cc = (j * S)[:, None] + np.arange(S + 1)[None, :]
                    corners = np.stack([Zp[i * S, j * S], Zp[i * S, j * S + S], Zp[i * S + S, j * S], Zp[i * S + S, j * S + S]], -1)
                    surf = _block_surface(corners, S)
                    tz = true[rr[:, :, None], cc[:, None, :]]
                    err = np.where(np.isfinite(tz), np.abs(surf - tz), 0.0).max(axis=(1, 2))
                    ok[s0:s0 + 4096] = err <= _tolerance(i, j, S)
                bi, bj = bi[ok], bj[ok]
                for i, j in zip(bi.tolist(), bj.tolist()):
                    covered[i * S:i * S + S, j * S:j * S + S] = True
                if len(bi):          # pin the edges of this level's blocks to the straight line between their corners
                    t = np.arange(S + 1) / S
                    r0, c0 = bi * S, bj * S
                    for (ra, ca, rb, cb, alongr) in ((r0, c0, r0, c0 + S, False), (r0 + S, c0, r0 + S, c0 + S, False),
                                                     (r0, c0, r0 + S, c0, True), (r0, c0 + S, r0 + S, c0 + S, True)):
                        za, zb = Zp[ra, ca], Zp[rb, cb]
                        line = za[:, None] + (zb - za)[:, None] * t[None, :]
                        if alongr:
                            Zp[ra[:, None] + np.arange(S + 1)[None, :], ca[:, None]] = line
                        else:
                            Zp[ra[:, None], ca[:, None] + np.arange(S + 1)[None, :]] = line
                    accepted.append((bi * S, bj * S, S))
            S //= 2
    # triangles: coarse blocks, then every remaining non-hole cell (1:1)
    used = np.zeros((R, C), bool)
    quads = []          # (r, c, S) arrays
    for r0, c0, S in accepted:
        quads.append((r0, c0, np.full(len(r0), S)))
    fr, fc = np.nonzero(~covered & ~hole)
    quads.append((fr, fc, np.ones(len(fr), np.int64)))
    r0 = np.concatenate([q[0] for q in quads]).astype(np.int64)
    c0 = np.concatenate([q[1] for q in quads]).astype(np.int64)
    S = np.concatenate([q[2] for q in quads]).astype(np.int64)
    a, b, c, d = (r0, c0), (r0, c0 + S), (r0 + S, c0), (r0 + S, c0 + S)
    for p in (a, b, c, d):
        used[p] = True
    vid = np.full((R, C), -1, np.int64)
    rows, cols = np.nonzero(used)
    vid[rows, cols] = np.arange(len(rows))
    ia, ib, ic, idd = vid[a], vid[b], vid[c], vid[d]
    tris = np.concatenate([np.stack([ia, ib, ic], 1), np.stack([ib, idd, ic], 1)])
    qslot = slots[r0, c0].astype(np.int64)
    tri_slot = np.concatenate([qslot, qslot])
    tri_quad = np.concatenate([np.arange(len(r0)), np.arange(len(r0))])          # the quad (block or cell) of each triangle
    pos = np.stack([x0 + cols * ups, y0 + rows * ups, Zp[rows, cols]], 1)
    lmap = np.stack([cols & 1, rows & 1], 1).astype(np.float32)
    # measured error of the result against Cold War's samples (holes excluded): coarse block interiors interpolated, fine vertices as written
    surf = Zp.copy()
    for r0_, c0_, S_ in accepted:
        for s0 in range(0, len(r0_), 4096):
            i, j = r0_[s0:s0 + 4096], c0_[s0:s0 + 4096]
            rr = i[:, None] + np.arange(S_ + 1)[None, :]
            cc = j[:, None] + np.arange(S_ + 1)[None, :]
            corners = np.stack([Zp[i, j], Zp[i, j + S_], Zp[i + S_, j], Zp[i + S_, j + S_]], -1)
            surf[rr[:, :, None], cc[:, None, :]] = _block_surface(corners, S_)
    e = np.abs(surf - true)[np.isfinite(true)]
    e_in = None
    if rect is not None:          # the error where it must hold: samples inside rect
        sx = x0 + np.arange(C) * ups
        sy = y0 + np.arange(R) * ups
        inside = ((sy >= rect[1]) & (sy <= rect[3]))[:, None] & ((sx >= rect[0]) & (sx <= rect[2]))[None, :]
        ein = np.abs(surf - true)[inside & np.isfinite(true)]
        e_in = dict(samples=int(len(ein)), p99=float(np.percentile(ein, 99)) if len(ein) else 0.0, max=float(ein.max()) if len(ein) else 0.0)
    stats = dict(grid_index=k, samples=[R, C], units_per_sample=ups, hole_cells=int(hole.sum()), cells=int((R - 1) * (C - 1)),
                 coarse_blocks={str(S_): int(len(r_)) for r_, _, S_ in accepted}, fine_cells=int(len(fr)),
                 triangles=int(len(tris)), vertices=int(len(pos)), max_error_asked=max_error, split_slots=bool(split_slots),
                 graded=dict(rect=list(rect), far_error=far_error, ramp=ramp) if rect is not None and far_error else None,
                 height_error_in_rect=e_in,
                 height_error_units=dict(p50=float(np.percentile(e, 50)) if len(e) else 0.0,
                                         p99=float(np.percentile(e, 99)) if len(e) else 0.0,
                                         max=float(e.max()) if len(e) else 0.0),
                 hole_heights=fill_how)
    what = ('height grid %d of %s: %d x %d samples, %s units a sample, %s; %s' % (
        k, json_path.name, R, C, ups, 'every sample (1:1)' if max_error <= 0 else 'flat blocks merged within %s units' % max_error, fill_how))
    say('   %s -> %d triangles, %d vertices, height error vs Cold War: max %.3f units%s' % (
        what, len(tris), len(pos), stats['height_error_units']['max'],
        '; inside the rect (%d samples): max %.3f, 99%% within %.3f' % (e_in['samples'], e_in['max'], e_in['p99']) if e_in else ''))
    return dict(material=material, pos=pos, tris=tris, lmap=lmap, what=what, stats=stats, tri_slot=tri_slot, tri_quad=tri_quad,
                quad_rc=np.stack([r0, c0], 1), layers=meta.get('layers') or [])


# ------------------------------------------------------------------ Map Kit viewer mesh
def pwg1_pieces(path, materials, say=print):
    raw = Path(path).read_bytes()
    magic, nv, ni = struct.unpack_from('<4sII', raw)
    if magic != b'PWG1':
        raise ValueError('%s: not a PWG1 terrain mesh' % path)
    pos = np.frombuffer(raw, '<f4', nv * 3, 12).reshape(-1, 3).astype(np.float64)
    tris = np.frombuffer(raw, '<u4', ni, 12 + nv * 12).reshape(-1, 3).astype(np.int64)
    # grids are written one after the other (mapkit_core terrain.run): a split is where every later triangle uses only later vertices
    hi = np.maximum.accumulate(tris.max(1))
    lo = np.minimum.accumulate(tris.min(1)[::-1])[::-1]
    cuts = [0] + (np.nonzero(hi[:-1] < lo[1:])[0] + 1).tolist() + [len(tris)]
    if len(materials) not in (1, len(cuts) - 1):
        raise ValueError('%s holds %d grid(s); give one material for all, or one per grid (comma separated), not %d'
                         % (Path(path).name, len(cuts) - 1, len(materials)))
    out = []
    for k in range(len(cuts) - 1):
        t = tris[cuts[k]:cuts[k + 1]]
        used = np.unique(t)
        remap = np.full(len(pos), -1, np.int64)
        remap[used] = np.arange(len(used))
        p = pos[used]
        what = 'Map Kit viewer terrain %s, grid %d of %d (NOT 1:1: flat blocks every 4 samples)' % (Path(path).name, k + 1, len(cuts) - 1)
        stats = dict(grid_index=k, triangles=int(len(t)), vertices=int(len(used)), bounds=[p.min(0).tolist(), p.max(0).tolist()])
        say('   %s -> %d triangles, %d vertices' % (what, len(t), len(used)))
        out.append(dict(material=materials[min(k, len(materials) - 1)], pos=p, tris=remap[t], lmap=None, what=what, stats=stats))
    return out


# ------------------------------------------------------------------ the export's TIN prefab
_V = re.compile(r'-?\d+(?:\.\d+)?(?:e-?\d+)?')


def _map_root(path):
    for p in Path(path).resolve().parents:
        if p.name.lower() == 'map_source':
            return p
    return None


def tin_pieces(path, materials=None, say=print):
    """terrain.map (or a master .map placing them as misc_prefab at 0 0 0) -> one piece per material"""
    path = Path(path)
    text = path.read_text(encoding='utf8', errors='replace')
    files = []
    if 'mesh\n{' not in text.replace('\r', ''):
        root = _map_root(path)
        for m in re.findall(r'"model"\s+"([^"]+\.map)"', text):
            f = (root / m) if root else (path.parent / m)
            if not f.is_file():
                raise ValueError('%s places %s, which is not found (looked in %s)' % (path.name, m, f))
            files.append(f)
        origins = re.findall(r'"origin"\s+"([^"]+)"', text)
        if any(any(abs(float(v)) > 1e-6 for v in o.split()) for o in origins):
            raise ValueError('%s places a prefab away from 0 0 0: not supported by this prototype' % path.name)
    else:
        files = [path]
    per = {}
    degenerate = 0
    for f in files:
        t = f.read_text(encoding='utf8', errors='replace').replace('\r', '')
        for blk in re.findall(r'\nmesh\n\{\n(.*?)\n\}\n\}', t, re.S):
            lines = blk.split('\n')
            i = next(k for k, ln in enumerate(lines) if ln.strip() == 'toolFlags;')
            mat = lines[i + 1].strip()
            rows, cols = map(int, lines[i + 3].split()[:2])
            vs = [[float(x) for x in _V.findall(ln)] for ln in lines if ln.startswith('v ')]
            gr = np.asarray(vs, float).reshape(rows, cols, -1)          # x y z r g b a u v lu lv
            P, Q = [], []
            for r in range(rows - 1):          # terrain_strips.tris_of: per quad, split on g[r,c+1]-g[r+1,c]
                for c in range(cols - 1):
                    A, B, D, E = gr[r, c], gr[r, c + 1], gr[r + 1, c], gr[r + 1, c + 1]
                    P += [A, B, D]
                    P += [B, E, D]
            P = np.asarray(P)
            tri = P[:, :3].reshape(-1, 3, 3)
            area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
            keep = np.repeat(area > 1e-6, 3)
            degenerate += int((area <= 1e-6).sum())
            per.setdefault(mat, []).append(P[keep])
    out = []
    for mat, chunks in per.items():
        P = np.concatenate(chunks)
        # corners shared by (position, lightmap corner): cod2map's lightmap uv per patch corner is kept, repeated corners are one vertex
        rec = np.ascontiguousarray(np.concatenate([P[:, :3], P[:, 9:11]], 1).astype('<f4'))
        _, first, inv = np.unique(rec.view(np.dtype((np.void, 20))).ravel(), return_index=True, return_inverse=True)
        pos = P[first, :3]
        lmap = (P[first, 9:11] / 16.0).astype(np.float32)           # cod2map: patch lightmap corners 0 / 16 -> 0 / 1 (measured on mp_miami)
        tris = inv.ravel().reshape(-1, 3).astype(np.int64)
        name = mat if not materials else materials[0]
        what = 'TIN terrain prefab %s, material %s (NOT 1:1: fitted to the compile budgets)' % (path.name, mat)
        stats = dict(triangles=int(len(tris)), vertices=int(len(pos)), source_material=mat)
        out.append(dict(material=name, pos=pos, tris=tris, lmap=lmap, what=what, stats=stats))
        say('   %s -> %d triangles' % (what, len(tris)))
    if degenerate:
        say('   %d zero-area triangles of the patches left out (single-triangle patches repeat a corner)' % degenerate)
    return out


def load(sources, materials, max_error=0.0, max_block=64, say=print, rect=None, far_error=None, ramp=4096.0):
    """sources: list of paths; materials: list of names (one for all, or one per grid / source)"""
    pieces = []
    for n, s in enumerate(sources):
        s = Path(s)
        ext = s.suffix.lower()
        if ext == '.json':
            if not materials:
                raise ValueError('a height grid needs --material (the terrain material the export wrote for that grid)')
            pieces.append(grid_piece(s, materials[min(n, len(materials) - 1)], max_error, max_block, say, rect=rect, far_error=far_error, ramp=ramp))
        elif ext == '.bin':
            if not materials:
                raise ValueError('a Map Kit terrain mesh needs --material (one, or one per grid)')
            pieces += pwg1_pieces(s, materials, say)
        elif ext == '.map':
            pieces += tin_pieces(s, materials, say)
        else:
            raise ValueError('unknown terrain source %s (use a height grid .json, a Map Kit terrain .bin or a TIN prefab .map)' % s)
    return pieces
