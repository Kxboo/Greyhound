"""(2026-12-12, zm_sat, the user: "whats up with these harsh edges on terrain", screenshot at grid 3) a coarser terrain grid is CUT where a finer
grid draws, and held exact along the cut.

Cold War's big outer grid (64 units a sample) also has ground under the town (grid 1) and under grid 3 (8 units); Cold War shows the finer one
there. The export drew both: the outer grid's simplified triangles (up to 32 units off, far from the play area) reached across grid 3 and
poked through it (measured on zm_sat: over 16 % of grid 3, up to 9.4 units higher = the white sand patches), and along grid 3's border the
two surfaces differed by up to 25-30 units (the hard edge).

cut(...) marks a coarse cell a hole when ONE finer grid built before it covers the whole cell with its own drawn (non-hole) cells; cells only
partly covered stay (the grids overlap by up to one coarse cell, as in Cold War). Every coarse sample within one cell of a cut is returned
in a mask the builder holds to its fine tolerance (--fine-mask), so the coarse surface keeps Cold War's own heights where it meets the finer grid.
"""
import shutil

import numpy as np


def _sat(a):
    s = np.zeros((a.shape[0] + 1, a.shape[1] + 1), np.int64)
    s[1:, 1:] = a.astype(np.int64).cumsum(0).cumsum(1)
    return s


def covered_cells(shape, origin, units, finer):
    """bool (H-1, W-1): coarse cell (r, c) lies wholly on the drawn cells of one grid in `finer`
    (finer: dicts origin (x, y), units, ok = bool cells (h-1, w-1) that grid draws)"""
    H, W = shape
    out = np.zeros((H - 1, W - 1), bool)
    cx0 = origin[0] + units * np.arange(W - 1)
    cy0 = origin[1] + units * np.arange(H - 1)
    for f in finer:
        ok, fu, (fx, fy) = f['ok'], float(f['units']), f['origin']
        if ok.size == 0:
            continue
        s = _sat(~ok)          # count of NOT drawn cells
        eps = 1e-6 * fu
        j0 = np.floor((cx0 - fx) / fu + eps).astype(np.int64)
        j1 = np.ceil((cx0 + units - fx) / fu - eps).astype(np.int64) - 1
        i0 = np.floor((cy0 - fy) / fu + eps).astype(np.int64)
        i1 = np.ceil((cy0 + units - fy) / fu - eps).astype(np.int64) - 1
        cols = (j0 >= 0) & (j1 < ok.shape[1]) & (j1 >= j0)
        rows = (i0 >= 0) & (i1 < ok.shape[0]) & (i1 >= i0)
        if not cols.any() or not rows.any():
            continue
        J0, J1, I0, I1 = np.clip(j0, 0, ok.shape[1] - 1), np.clip(j1, 0, ok.shape[1] - 1), np.clip(i0, 0, ok.shape[0] - 1), np.clip(i1, 0, ok.shape[0] - 1)
        bad = (s[I1[:, None] + 1, J1[None, :] + 1] - s[I0[:, None], J1[None, :] + 1] - s[I1[:, None] + 1, J0[None, :]] + s[I0[:, None], J0[None, :]])
        out |= (bad == 0) & rows[:, None] & cols[None, :]
    return out


def seam_samples(cut, shape):
    """bool like the heights: samples on a cut cell's corners or one sample away from one, outside the cut"""
    H, W = shape
    corner = np.zeros((H, W), bool)
    for dr in (0, 1):
        for dc in (0, 1):
            corner[dr:dr + H - 1, dc:dc + W - 1] |= cut
    inner = np.zeros((H, W), bool)          # samples whose four cells are all cut: inside, not on the seam
    inner[1:-1, 1:-1] = cut[:-1, :-1] & cut[:-1, 1:] & cut[1:, :-1] & cut[1:, 1:]
    ring = corner & ~inner
    grown = np.zeros_like(ring)
    p = np.pad(ring, 1)
    for dr in (0, 1, 2):          # the 8 neighbours too (a corner of the cut's outline has its outside sample diagonally)
        for dc in (0, 1, 2):
            grown |= p[dr:dr + H, dc:dc + W]
    return grown & ~inner


def cut(stem, out_stem, origin, units, finer):
    """writes out_stem (.json, _heights.npy, _slots.npy) with the covered cells as holes; returns (cells cut, seam mask or None)"""
    h = np.load(str(stem) + '_heights.npy')
    slots = np.load(str(stem) + '_slots.npy')
    cov = covered_cells(h.shape, origin, units, finer) & (slots[:-1, :-1] >= 0)
    n = int(cov.sum())
    if not n:
        return 0, None
    new = slots.copy()
    new[:-1, :-1][cov] = -1
    shutil.copy2(str(stem) + '.json', str(out_stem) + '.json')
    np.save(str(out_stem) + '_heights.npy', h)
    np.save(str(out_stem) + '_slots.npy', new)
    return n, seam_samples(cov, h.shape)


def drawn_cells(stem):
    """bool (h-1, w-1): the cells this grid draws: a material slot AND a height on all four corners. (2026-12-12, zm_sat, the user:
    "a noticable seam") grid 1's last sample column (x 4096) has no heights, so its last cells (4088-4096) are never built; counted by
    the slot alone they "covered" grid 3's column 4084-4092, which was cut: a 4-unit open strip 8,000 units long showed the dark skirt."""
    ok = np.load(str(stem) + '_slots.npy')[:-1, :-1] >= 0
    h = np.isfinite(np.load(str(stem) + '_heights.npy'))
    return ok & h[:-1, :-1] & h[1:, :-1] & h[:-1, 1:] & h[1:, 1:]
