"""Terrain step: the collision height grid straight from the game (about a second), as a viewer mesh with its holes cut out.

No terrain textures or layer images are exported or kept; this is only the surface shape. The full-resolution height
and surface-type grids are kept as small .npy files in source/ in case a later BO3 conversion wants them.
"""
import json
import struct

import numpy as np


def _fill_holes(h, bad):
    """Heights for hole samples (only so the triangles that straddle a hole edge have a sane third corner): repeated neighbour averaging, no scipy."""
    h = h.copy()
    todo = bad.copy()
    h[todo] = np.nan
    for _ in range(400):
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


def build_mesh(heights, grid, stride=4):
    """Terrain surface with its holes cut out.

    The game's collision grid marks tunnel mouths, cave openings and the map edge as hole samples. Flat parts are drawn
    at `stride` samples per quad; any block that touches a hole is drawn at full resolution and every triangle with two or
    more hole corners is left out, so the openings are really open. Edges between coarse and full-resolution blocks are
    pinned to the coarse edge so there are no cracks.
    """
    ups = grid['units_per_sample']
    bmin = grid['bounds_min']
    h = np.asarray(heights, np.float32)
    bad = ~np.isfinite(h)
    R, C = h.shape
    br, bc = (R - 1 + stride - 1) // stride, (C - 1 + stride - 1) // stride   # blocks of stride x stride cells
    padded = np.zeros((br * stride + 1, bc * stride + 1), bool)
    padded[:R, :C] = bad
    padded[R:, :] = True   # outside the grid counts as hole so edge blocks stay in range
    padded[:, C:] = True
    hp = np.full(padded.shape, np.nan, np.float32)
    hp[:R, :C] = h
    # a block is "fine" when any of its (stride+1)^2 samples is a hole (windows overlap on shared edges)
    fine = np.zeros((br, bc), bool)
    for i in range(stride + 1):
        for j in range(stride + 1):
            fine |= padded[i:i + br * stride:stride, j:j + bc * stride:stride]
    filled = _fill_holes(hp, padded) if padded.any() else hp
    # pin the shared edge of a fine block to the straight line between its corners wherever the neighbour is coarse
    pinned = filled.copy()
    for bi in range(br):
        for bj in np.nonzero(fine[bi])[0]:
            r0, c0 = bi * stride, bj * stride
            for side, (nbi, nbj) in enumerate(((bi - 1, bj), (bi + 1, bj), (bi, bj - 1), (bi, bj + 1))):
                if 0 <= nbi < br and 0 <= nbj < bc and not fine[nbi, nbj]:
                    t = np.arange(stride + 1) / stride
                    if side < 2:
                        r = r0 if side == 0 else r0 + stride
                        a, b = filled[r, c0], filled[r, c0 + stride]
                        pinned[r, c0:c0 + stride + 1] = a + (b - a) * t
                    else:
                        c = c0 if side == 2 else c0 + stride
                        a, b = filled[r0, c], filled[r0 + stride, c]
                        pinned[r0:r0 + stride + 1, c] = a + (b - a) * t
    W = hp.shape[1]
    tris = []
    # coarse blocks: two triangles between the block corners
    bi, bj = np.nonzero(~fine)
    a = (bi * stride) * W + bj * stride
    b, c, d = a + stride, a + stride * W, a + stride * W + stride
    tris.append(np.stack([a, b, c, b, d, c], 1).reshape(-1, 3))
    # fine blocks: every cell, minus triangles whose corners are mostly holes
    fi, fj = np.nonzero(fine)
    if len(fi):
        di, dj = np.mgrid[0:stride, 0:stride]
        ri = (fi[:, None] * stride + di.ravel()[None, :]).ravel()
        cj = (fj[:, None] * stride + dj.ravel()[None, :]).ravel()
        keep = (ri < R - 1) & (cj < C - 1)
        ri, cj = ri[keep], cj[keep]
        a = ri * W + cj
        b, c, d = a + 1, a + W, a + W + 1
        flat = padded.ravel()
        for t in ((a, b, c), (b, d, c)):
            holes = flat[t[0]].astype(np.int8) + flat[t[1]] + flat[t[2]]
            ok = holes < 2
            tris.append(np.stack([t[0][ok], t[1][ok], t[2][ok]], 1))
    idx = np.concatenate(tris).astype('<u4')
    used, inv = np.unique(idx.ravel(), return_inverse=True)
    rr, cc = np.divmod(used, W)
    pos = np.stack([bmin[0] + cc * ups, bmin[1] + rr * ups, pinned.ravel()[used]], axis=-1).astype('<f4')
    return pos, inv.astype('<u4')


def run(ctx):
    c = ctx.cache
    if ctx.terrain is None:   # this map has no readable height grid: an empty terrain, and the step still counts as done
        c.viewer.mkdir(parents=True, exist_ok=True)
        (c.viewer / 'terrain.bin').write_bytes(struct.pack('<4sII', b'PWG1', 0, 0))
        return dict(terrain_vertices=0, terrain_tris=0, skipped='terrain grid not readable on this map')
    meta, slots, heights = ctx.terrain   # decoded once during identify
    # (2026-12-06) every height grid of the map, one mesh each, drawn together: a map's terrain sector can hold several (Nuketown: the
    # 64-unit desert with a hole under the town + the 32-unit town; Miami: 2). Until now only grid 0 was drawn: the town had no ground.
    grids = list(getattr(ctx, 'terrain_grids', None) or [ctx.terrain])
    all_pos, all_idx, metas, failed, base = [], [], [], [], 0
    for k, g in enumerate(grids):
        if isinstance(g, tuple) and g and g[0] == 'failed':
            failed.append('grid %s: %s' % (g[1], g[2]))
            ctx.log('!! terrain grid %s NOT READ: %s' % (g[1], g[2]))
            continue
        gm, gs, gh = g
        p, i = build_mesh(gh, gm['grid'])
        all_pos.append(p)
        all_idx.append(i + base)
        base += len(p)
        metas.append(dict(gm, grid_index=k))
        if ctx.opts.get('keep_source'):   # full-resolution grids (24 MB) only when asked for
            sfx = '' if k == 0 else '_grid%d' % k
            np.save(c.source / ('terrain_heights%s.npy' % sfx), np.asarray(gh, np.float32))
            np.save(c.source / ('terrain_slots%s.npy' % sfx), np.asarray(gs))
    pos = np.concatenate(all_pos).astype('<f4')
    idx = np.concatenate(all_idx).astype('<u4')
    c.viewer.mkdir(parents=True, exist_ok=True)
    (c.viewer / 'terrain.bin').write_bytes(struct.pack('<4sII', b'PWG1', len(pos), len(idx)) + pos.tobytes() + idx.tobytes())
    c.source.mkdir(parents=True, exist_ok=True)
    (c.source / 'terrain_surfaces.json').write_text(json.dumps(dict(meta, grids=metas)))
    g = meta['grid']
    lo = np.min([m['grid']['bounds_min'][:2] for m in metas], 0).tolist()
    hi = np.max([m['grid']['bounds_max'][:2] for m in metas], 0).tolist()
    out = dict(terrain_vertices=len(pos), terrain_tris=len(idx) // 3, bounds_min=g['bounds_min'], bounds_max=g['bounds_max'],
               layers=len(meta.get('layers', [])), terrain_grids=len(metas), terrain_grids_area=[lo, hi])
    if failed:
        out['terrain_grids_not_read'] = failed
    return out
