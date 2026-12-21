"""World pieces cut by Cold War's own occluders (TEST, 2026-12-14; not used by any export yet).

Why: world.pieces() cuts the static world on a plain grid (1,024-unit cells, quartered at BO3's vertex limit). A grid square cuts across
buildings, so one piece holds a building's inside, its walls and the street beside it; to Umbra that piece is ONE object, visible when any
corner of it is, and its own walls can never hide the rest of it. Mixed solid and see-through materials make every piece "partial" too.

How (all from the map's own data, no per-map numbers):
  blocks   Cold War's occluder meshes (cpu_occlusion_data, the shapes Cold War itself hides things behind), the ones no wider than
           MAX_EXTENT (wider ones are hills / terrain blockers), each grown by PAD: one block per occluder, smallest first. NOT merged
           where they touch: on mp_drive 140 touching walls and stalls chained into one 3,385 x 5,153 block = the whole play area.
  assign   a triangle (by its centre) inside a block's box belongs to the SMALLEST such block (the most specific wall or building):
           INTERIOR when it is INSET inside the occluder box (rooms, ceilings: hidden by the walls when seen from outside), SHELL otherwise
           (walls, roof, trims). Every other triangle stays on the old grid (streets, ground, vista).
  layers   solid and see-through materials (decals, cut-outs, glass, water, ...) go to separate pieces, so a solid piece is a full Umbra
           occluder and the see-through one never occludes.
  limits   a piece over BO3's limits (60,000 vertices, 250 materials) is halved at the median of its longest axis until it fits.
"""
import numpy as np

MAX_EXTENT = 3000.0          # occluders wider (x or y) than this are hills / terrain blockers, not buildings
PAD = 24.0                   # facades, gutters and trims just outside an occluder box still belong to its building
INSET = 12.0                 # this far inside an occluder box = the building's interior
CELL = 1024.0                # the old grid, for everything outside the buildings
VERT_LIMIT = 60000           # BO3: 16-bit vertex numbers per piece (world.SURFACE_LIMIT)
MAT_LIMIT = 250              # export2bin: 8-bit material numbers (world.MATERIAL_LIMIT)
SEE_THROUGH = ('decal', 'alphatest', 'glass', 'shadowcaster', 'water', 'vegetation', 'transparent', 'effect', 'reveal', 'flag', 'cloth')


def see_through(material_type):
    """True for material types BO3's linker never uses as occluders (decals, cut-outs, glass, ...)."""
    t = (material_type or '').lower()
    return any(s in t for s in SEE_THROUGH)


def blocks(occluders, max_extent=MAX_EXTENT, pad=PAD):
    """occluders: [{'lo': [x,y,z], 'hi': [x,y,z]}] -> [{'lo', 'hi', 'boxes': [(lo, hi)]}], one per occluder no wider than max_extent,
    smallest box first (assign() gives a triangle to the first block that holds it = the smallest)."""
    boxes = [(np.array(o['lo'], float), np.array(o['hi'], float)) for o in occluders]
    boxes = [(lo, hi) for lo, hi in boxes if max(hi[0] - lo[0], hi[1] - lo[1]) <= max_extent]
    boxes.sort(key=lambda b: (float(np.prod(b[1] - b[0] + 2 * pad)), float(b[0][0]), float(b[0][1])))
    return [dict(lo=lo - pad, hi=hi + pad, boxes=[(lo, hi)]) for lo, hi in boxes]


def assign(centres, blks, inset=INSET):
    """-> (block index per triangle, -1 = none; interior flag per triangle)"""
    label = np.full(len(centres), -1, np.int64)
    inside = np.zeros(len(centres), bool)
    for k, b in enumerate(blks):
        m = (label < 0) & np.all(centres >= b['lo'], axis=1) & np.all(centres <= b['hi'], axis=1)
        if not m.any():
            continue
        label[m] = k
        idx = np.nonzero(m)[0]
        c = centres[idx]
        hit = np.zeros(len(idx), bool)
        for lo, hi in b['boxes']:
            hit |= np.all(c >= lo + inset, axis=1) & np.all(c <= hi - inset, axis=1)
        inside[idx[hit]] = True
    return label, inside


def _cell_name(i, j):
    return 'x%s%d_y%s%d' % ('m' if i < 0 else '', abs(i), 'm' if j < 0 else '', abs(j))


def pieces(arrays, see, blks, cell=CELL, vert_limit=VERT_LIMIT, mat_limit=MAT_LIMIT):
    """arrays: pos (V,3), tri (T,3), tri_mat (T,); see: bool per material. -> [(label, triangle ids)] covering every triangle once."""
    tri = arrays['tri'].astype(np.int64)
    mat = arrays['tri_mat']
    centres = arrays['pos'][tri].mean(axis=1)
    label, inside = assign(centres, blks)
    seeflag = np.asarray(see, bool)[mat]
    gi = np.floor(centres[:, :2] / cell).astype(np.int64)
    gi[label >= 0] = 0                                   # a building's triangles are not split by the grid
    rows = np.stack([label, inside.astype(np.int64), gi[:, 0], gi[:, 1], seeflag.astype(np.int64)], axis=1)
    uniq, inv = np.unique(rows, axis=0, return_inverse=True)
    inv = inv.ravel()
    order = np.argsort(inv, kind='stable')
    bounds = np.searchsorted(inv[order], np.arange(len(uniq) + 1))
    keys = {}
    for u, (k, ins, i, j, s) in enumerate(uniq.tolist()):
        base = ('b%03d_%s' % (k, 'in' if ins else 'sh')) if k >= 0 else _cell_name(i, j)
        keys[base + ('_see' if s else '')] = order[bounds[u]:bounds[u + 1]]
    out = []

    def too_big(ids):
        return len(np.unique(tri[ids])) > vert_limit or len(np.unique(mat[ids])) > mat_limit

    def split(name, ids):
        if len(ids) > 1 and too_big(ids):
            c = centres[ids]
            ax = int(np.argmax(c.max(axis=0) - c.min(axis=0)))
            order = ids[np.argsort(c[:, ax], kind='stable')]
            half = len(order) // 2
            split(name + 'a', order[:half])
            split(name + 'b', order[half:])
        else:
            out.append((name, ids))
    for name in sorted(keys):
        split(name, np.asarray(keys[name], np.int64))
    return out
