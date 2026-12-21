"""(Moved into the exporter 2026-12-07 from research\terrain_inject_20261206, for mp_sm_gas_station: the terrain is drawn by
non-colliding patches when its collision does not fit the compile at 2 units, and collides through the injection instead - terrain_grids.)

Cold War's terrain as COLLISION, appended to a map's collision package (the .npz + .json that inject_collision.bat injects).

The export's collision package holds the clip map, the level's own triangles and the props, but not the terrain ("terrain_exported":
false): the ground only collided through the compiled TIN patches. This adds the terrain from the same height grids the drawn-terrain
injector uses (terrain_sources.grid_piece, the same --max-error and the same mesh), so the drawn and the colliding ground match triangle for
triangle. Then the TIN prefab is no longer needed for walking.

What each triangle gets:
  - surface and contents: Cold War's own words for the triangle's terrain layer (the grid json's layer table: surfaceFlags, contents),
    the same bits Black Ops 3 uses (collision_any exporter / package_edit.py). Blocks never merge across layers (split_slots).
  - winding: cross(b - a, c - a) into the ground, BO3's rule (export_cw_collision.bo3_winding).
  - walkable edge bits: set where the front normal's z >= 0.7 (export_cw_collision.walkable_bits).
  - partitions: one layer each, at most 16 triangles and 18 vertices, in Morton order of the grid cells (BO3's own maximum).
The per-material bounding trees are rebuilt over all pieces, the original pieces keeping their material (package_edit.tree_arrays layout).

NOT the navmesh: Black Ops 3 builds zombie paths only from collision compiled in Radiant (REVIEW - BO3 limits.md, G4). Injected ground
is walkable for players but zombies find no path on it.

usage: python -I terrain_collision.py <package.npz> <grid.json> [<grid.json> ...] --out <new package.npz> [--max-error 1.5] [--max-block 64]
       [--rect X0 Y0 X1 Y1 --far-error 32 [--ramp 4096]]   (the play area + 2048, as the export's collision rect)
Review: REVIEW - Terrain.md (route B: terrain collision)."""
import argparse
import hashlib
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

try:
    from . import terrain_sources
except ImportError:          # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import terrain_sources  # noqa: E402

MAX_TRIS, MAX_VERTS = 16, 18
WALKABLE_NORMAL_Z = 0.7


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    path = Path(path)
    raw = path.read_bytes()
    man = json.loads(path.with_suffix('.json').read_bytes().decode('utf-8-sig'))
    if man.get('package_sha256') != sha256(raw):
        raise SystemExit('%s: the package and its .json disagree (sha256)' % path)
    if man.get('terrain_exported'):
        raise SystemExit('%s already holds terrain (terrain_exported true): start from the package without it' % path)
    with np.load(io.BytesIO(raw), allow_pickle=False) as z:
        arrays = {k: z[k] for k in z.files}
    return raw, man, arrays


def partition_materials(arrays, n_materials):
    """material per partition, reached from the world root (-1 = not in the tree), as package_edit.world_partition_materials"""
    refs = arrays['aabb_refs'].astype(np.int64)
    out = np.full(len(arrays['partitions']), -1, np.int64)
    first, count = map(int, arrays['model_roots'][0])
    stack = list(range(first, first + count))
    while stack:
        node = stack.pop()
        mat, children, start = map(int, refs[node])
        if mat >= n_materials:
            raise SystemExit('collision tree material out of range')
        if children:
            stack.extend(range(start, start + children))
        else:
            out[start] = mat
    return out


def part_bounds(v, tri, parts):
    c = v[tri]
    lo_t, hi_t = c.min(1), c.max(1)
    s = parts[:, 1].astype(np.int64)
    if not (s[0] == 0 and np.all(np.diff(s) == parts[:-1, 0]) and int(s[-1] + parts[-1, 0]) == len(tri)):
        raise SystemExit('partitions are not contiguous and ordered')
    return np.minimum.reduceat(lo_t, s, 0), np.maximum.reduceat(hi_t, s, 0)


def tree_arrays(low, high, material):
    """per-material binary AABB trees, roots first (package_edit.tree_arrays)"""
    low, high = np.asarray(low, 'float64'), np.asarray(high, 'float64')
    material = np.asarray(material, '<u4')
    groups = [np.flatnonzero(material == m) for m in np.unique(material)]
    boxes, refs = [None] * len(groups), [None] * len(groups)
    jobs = [(i, g, int(material[g[0]])) for i, g in enumerate(groups)]
    center = (low + high) / 2
    while jobs:
        node, ids, mat = jobs.pop()
        lo, hi = low[ids].min(0), high[ids].max(0)
        mid = ((lo + hi) / 2).astype('<f4')
        half = np.nextafter(np.maximum(hi - mid, mid - lo).astype('<f4'), np.float32(np.inf))
        boxes[node] = [*mid.tolist(), *half.tolist()]
        if len(ids) == 1:
            refs[node] = [mat, 0, int(ids[0])]
        else:
            axis = int(np.argmax(np.ptp(center[ids], axis=0)))
            at = len(ids) // 2
            order = np.argpartition(center[ids, axis], at)
            first = len(boxes)
            boxes.extend([None, None])
            refs.extend([None, None])
            refs[node] = [mat, 2, first]
            jobs.append((first, ids[order[:at]], mat))
            jobs.append((first + 1, ids[order[at:]], mat))
    return np.asarray(boxes, '<f4'), np.asarray(refs, '<u4'), len(groups)


def morton(r, c):
    def spread(x):
        x = x.astype(np.uint64) & np.uint64(0xFFFF)
        x = (x | (x << np.uint64(8))) & np.uint64(0x00FF00FF)
        x = (x | (x << np.uint64(4))) & np.uint64(0x0F0F0F0F)
        x = (x | (x << np.uint64(2))) & np.uint64(0x33333333)
        x = (x | (x << np.uint64(1))) & np.uint64(0x55555555)
        return x
    return spread(r) | (spread(c) << np.uint64(1))


def terrain_pieces(piece, mat_of_slot):
    """-> (vertices float64, triangles int64 in BO3 winding, partitions [count, first, unique, 0], material per partition, ledger)"""
    pos, tris, slot, quad, rc = piece['pos'], piece['tris'], piece['tri_slot'], piece['tri_quad'], piece['quad_rc']
    if (slot < 0).any():
        raise SystemExit('a terrain triangle sits on a hole cell')
    # BO3 winding: cross(b - a, c - a) points into the ground (down)
    cz = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])[:, 2]
    tris = np.where((cz > 0)[:, None], tris[:, [0, 2, 1]], tris)
    mat = np.array([mat_of_slot[int(s)] for s in slot.tolist()], np.int64) if len(slot) else np.zeros(0, np.int64)
    # order: by material, then Morton order of the quad's cell; a quad's two triangles stay together
    key_q = morton(rc[:, 0], rc[:, 1])
    order = np.lexsort((np.arange(len(tris)) >= len(tris) // 2, key_q[quad], mat))          # quad's first triangle, then its second
    tris, mat, quad = tris[order], mat[order], quad[order]
    parts, pmat = [], []
    start, cur, verts = 0, None, set()
    i, n = 0, len(tris)
    while i < n:
        j = i + 1
        while j < n and quad[j] == quad[i] and mat[j] == mat[i]:
            j += 1
        group = tris[i:j]          # the quad's triangles (1 or 2)
        gv = set(group.ravel().tolist())
        if cur is not None and (mat[i] != cur or (i - start) + len(group) > MAX_TRIS or len(verts | gv) > MAX_VERTS):
            parts.append([i - start, start, len(verts), 0])
            pmat.append(cur)
            start, verts = i, set()
        cur = int(mat[i])
        verts |= gv
        i = j
    if n:
        parts.append([n - start, start, len(verts), 0])
        pmat.append(cur)
    return tris, np.asarray(parts, np.int64), np.asarray(pmat, np.int64)


def walk_bits(v, t):
    n = -np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])          # front normal under BO3 winding
    nz = n[:, 2] / np.maximum(np.linalg.norm(n, axis=1), 1e-12)
    return np.repeat((nz >= WALKABLE_NORMAL_Z).astype('u1'), 3)


def crop_piece(piece, rect):
    """(2026-12-07) only the terrain inside rect collides (the play area + margin: nobody reaches farther out). -> (piece, triangles cut)"""
    if rect is None:
        return piece, 0
    pos, tris = piece['pos'], piece['tris']
    c = pos[tris].mean(1)
    keep = (c[:, 0] >= rect[0]) & (c[:, 0] <= rect[2]) & (c[:, 1] >= rect[1]) & (c[:, 1] <= rect[3])
    out = dict(piece)
    for k in ('tris', 'tri_slot', 'tri_quad'):
        out[k] = piece[k][keep]
    # only the vertices the kept triangles use: the whole grid has millions (Gas Station 2,554,810) and BO3 injects at most 262,144
    used, inv = np.unique(out['tris'], return_inverse=True)
    out['pos'] = pos[used]
    out['tris'] = inv.reshape(out['tris'].shape).astype(out['tris'].dtype)
    return out, int((~keep).sum())


def append(package, grids, out, max_error=1.5, max_block=64, rect=None, far_error=None, ramp=4096.0, crop=None, say=print):
    """the terrain of `grids` (cw-terrain-surfaces-v1 json + _heights.npy + _slots.npy) appended to the collision package `package`, written to
    `out` (+ .json). crop [x0, y0, x1, y1]: only terrain triangles whose middle lies inside it are kept. -> dict(triangles, pieces, cut, ...)"""
    t0 = time.time()
    out = Path(out)
    if out.exists() or out.with_suffix('.json').exists():
        raise SystemExit('%s exists: give a new name' % out)
    raw, man, A = load(package)
    mats = [dict(m) for m in man['materials']]
    by_key = {}
    for i, m in enumerate(mats):
        by_key.setdefault((m['surface'], m['contents']), i)
    pm = partition_materials(A, len(mats))
    V0, T0, P0 = len(A['vertices']), len(A['triangles']), len(A['partitions'])
    say('base package: %d vertices, %d triangles, %d pieces (%d in the world tree), %d materials' % (V0, T0, P0, int((pm >= 0).sum()), len(mats)))
    allv, allt, allp, allm, ledger = [], [], [], [], []
    v_off, t_off = V0, T0
    cut_all = 0
    for g in grids:
        piece = terrain_sources.grid_piece(g, None, max_error, max_block, say=say, split_slots=True, rect=rect, far_error=far_error, ramp=ramp)
        piece, cut = crop_piece(piece, crop)
        cut_all += cut
        mat_of_slot, layer_rows = {}, []
        for L in piece['layers']:
            s, c = int(L['surfaceFlags'], 16), int(L['contents'], 16)
            key = (s, c)
            if key not in by_key:
                by_key[key] = len(mats)
                mats.append(dict(name='cw_clip_%x_%x' % (c, s), contents=c, surface=s))
            mat_of_slot[int(L['slot'])] = by_key[key]
            layer_rows.append(dict(slot=L['slot'], surface=L.get('surface'), surfaceFlags=L['surfaceFlags'], contents=L['contents'],
                                   material=mats[by_key[key]]['name']))
        used = set(np.unique(piece['tri_slot']).tolist())
        missing = sorted(used - set(mat_of_slot))
        if missing:
            raise SystemExit('%s: triangles use layer slots %s that the grid\'s layer table does not have' % (g, missing))
        zero = [s for s in used if mats[mat_of_slot[s]]['contents'] == 0]
        if zero:          # Cold War does not collide with these layers: left out, loudly
            sel = np.isin(piece['tri_slot'], zero, invert=True)
            say('   !! %d triangles of layers %s left out: contents 0 (no collision in Cold War either)' % (int((~sel).sum()), zero))
            piece = dict(piece)
            for k in ('tris', 'tri_slot', 'tri_quad'):
                piece[k] = piece[k][sel]
        tris, parts, pmat = terrain_pieces(piece, mat_of_slot)
        if not len(tris) or np.ndim(parts) != 2:
            # (2026-12-10, mp_tundra: "IndexError: too many indices for array" and NO terrain collision at all) a grid with no triangle in the
            # collision rectangle (its play-area part is covered by a finer grid) adds nothing: said and skipped, the other grids still go in
            say('   grid %s: no triangles inside the collision rectangle (a finer grid covers that ground): nothing to add from it' % Path(g).name)
            ledger.append(dict(grid=Path(g).name, triangles=0, pieces=0, cut_outside_crop=cut, crop=crop, note='nothing inside the collision rectangle'))
            continue
        allv.append(piece['pos'])
        allt.append(tris + v_off)
        p = parts.copy()
        p[:, 1] += t_off
        allp.append(p)
        allm.append(pmat)
        st = piece['stats']
        ledger.append(dict(grid=Path(g).name, samples=st['samples'], units_per_sample=st['units_per_sample'], hole_cells=st['hole_cells'],
                           triangles=int(len(tris)), vertices=int(len(piece['pos'])), pieces=int(len(parts)), cut_outside_crop=cut, crop=crop,
                           height_error_units=st['height_error_units'], height_error_in_rect=st.get('height_error_in_rect'), max_error_asked=max_error,
                           graded=st.get('graded'), split_slots=True, layers=layer_rows,
                           layer_triangles={str(k): int(v) for k, v in zip(*np.unique(piece['tri_slot'], return_counts=True))}))
        say('   grid %s: %d triangles in %d pieces (max %d triangles, %d vertices a piece)%s' % (
            Path(g).name, len(tris), len(parts), int(parts[:, 0].max()) if len(parts) else 0, int(parts[:, 2].max()) if len(parts) else 0,
            ('; %d triangles outside the collision rectangle left out (nobody reaches them)' % cut) if cut else ''))
        v_off += len(piece['pos'])
        t_off += len(tris)
    newv = np.concatenate(allv).astype(np.float64)
    newt = np.concatenate(allt)
    newp = np.concatenate(allp)
    newm = np.concatenate(allm)
    V = np.concatenate([A['vertices'].astype('<f4'), newv.astype('<f4')])
    T = np.concatenate([A['triangles'].astype('<u4'), newt.astype('<u4')])
    P = np.concatenate([A['partitions'].astype('<u4'), newp.astype('<u4')])
    # every new partition's unique count, checked against the arrays as written
    for cnt, first, uniq, _ in newp[:: max(1, len(newp) // 2000)]:
        if len(np.unique(T[first:first + cnt])) != uniq:
            raise SystemExit('a terrain piece\'s unique-vertex count is wrong')
    # walkable bits: the base's own bits kept exactly, the terrain's appended
    base_bits = np.unpackbits(A['walkable'], bitorder='little')[:T0 * 3]
    bits = np.concatenate([base_bits, walk_bits(V.astype(np.float64), T[T0:].astype(np.int64))])
    padded = np.zeros(((len(bits) + 31) // 32) * 32, 'u1')
    padded[:len(bits)] = bits
    walk = np.packbits(padded, bitorder='little')
    # trees: the base's world pieces with their materials + the terrain pieces
    lo, hi = part_bounds(V.astype(np.float64), T.astype(np.int64), P.astype(np.int64))
    pmat_all = np.concatenate([pm, newm])
    ids = np.flatnonzero(pmat_all >= 0)
    boxes, refs, roots = tree_arrays(lo[ids], hi[ids], pmat_all[ids])
    leaf = refs[:, 1] == 0
    refs[leaf, 2] = ids[refs[leaf, 2]]
    arrays = dict(A)
    arrays.update(vertices=V, triangles=T, partitions=P, walkable=walk, aabb_bounds=boxes, aabb_refs=refs,
                  model_roots=np.asarray([[0, roots]], '<u4'))
    buf = io.BytesIO()
    np.savez(buf, **arrays)
    data = buf.getvalue()
    with np.load(io.BytesIO(data), allow_pickle=False) as chk:
        if not all(np.array_equal(chk[k], v) for k, v in arrays.items()):
            raise SystemExit('read-back check failed')
    m2 = dict(man)
    tri_terrain = int(len(newt))
    m2.update(materials=mats, package_sha256=sha256(data), arrays={k: list(v.shape) for k, v in arrays.items()},
              counts=dict(man.get('counts') or {}, vertices=len(V), triangles=len(T), partitions=len(P), aabbs=len(boxes)),
              terrain_exported=True,
              terrain=dict(added_utc=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'), tool='cwbo3/terrain_collision.py',
                           base_package_sha256=man.get('package_sha256'), base_counts=man.get('counts'),
                           triangles=tri_terrain, vertices=int(len(newv)), pieces=int(len(newp)), grids=ledger, cut_outside_crop=cut_all,
                           note='the same mesh as the drawn-terrain injector (terrain_sources.grid_piece, split_slots); not in the navmesh (G4)'))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    out.with_suffix('.json').write_text(json.dumps(m2, indent=1) + '\n', encoding='utf8')
    say('written %s: %d triangles (%d terrain), %d pieces, %d tree nodes, %d materials (%d new), %.1f MB, %.0f s' % (
        out, len(T), tri_terrain, len(P), len(boxes), len(mats), len(mats) - len(man['materials']), len(data) / 2 ** 20, time.time() - t0))
    return dict(triangles=tri_terrain, total_triangles=int(len(T)), pieces=int(len(newp)), cut=cut_all, megabytes=round(len(data) / 2 ** 20, 1),
                seconds=round(time.time() - t0), grids=ledger)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('package')
    ap.add_argument('grids', nargs='+')
    ap.add_argument('--out', required=True)
    ap.add_argument('--max-error', type=float, default=1.5)
    ap.add_argument('--max-block', type=int, default=64)
    ap.add_argument('--rect', type=float, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'), help='the play area + margin: exact (--max-error) there, '
                    'coarser farther out (--far-error); give the SAME values to inject_terrain.py so drawn and colliding ground match')
    ap.add_argument('--far-error', type=float, default=None)
    ap.add_argument('--ramp', type=float, default=4096.0)
    ap.add_argument('--crop', type=float, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'), help='only terrain inside this rectangle collides')
    a = ap.parse_args()
    append(a.package, a.grids, a.out, a.max_error, a.max_block, a.rect, a.far_error, a.ramp, a.crop)


if __name__ == '__main__':
    main()
