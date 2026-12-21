r"""Where the map's geometry touches its terrain: those height samples are built EXACT (2026-12-08).

The user (Gas Station in Black Ops 3): "the blend can be so jagged", screenshots of long straight-edged polygons where a floor, a ground
patch or a road edge meets the terrain. Our terrain is a simplified mesh (TIN): in the play area within 2 units of Cold War's height map
(Gas Station p90 1.2), so wherever it rises above Cold War's ground it pokes through whatever Cold War laid ON that ground, and the cut
is a straight line along one of our triangles. Cold War itself draws the height map at every sample (GDC21 "Terrain of CoD": the highest
levels are a regular grid) and bends models that touch it onto it (model skirts).

Here: every height sample with a vertex of a placed model, a world piece or a spline piece within CONTACT units of the ground (bilinear
height between samples) is marked, grown by DILATE samples; the TIN builder (tin_builder.py --fine-mask) then holds those samples to
FINE_TOLERANCE instead of the play area's tolerance. A few samples cost few triangles: the whole play area at Cold War's resolution would
not fit Black Ops 3's draw-surface budget.

    mask, stats = contact_mask([bo3 folders], heights, (x0, y0), units_per_sample, rect, say)
Standard library + numpy only (model files are read with siege.bin_positions)."""
import re
import time
from pathlib import Path

import numpy as np

from . import siege

CONTACT = 4.0          # units: a vertex this close to the ground (above or below) touches it
FINE_TOLERANCE = 0.25          # units: the TIN's error allowed at a touched sample
DILATE = 1          # samples around each touched one (32 units on Gas Station): the TIN edge between exact and loose is outside the contact
MARGIN = 256.0          # units around the rectangle whose geometry is looked at
SKIP_DIRS = ('terrain', 'collision', 'preview', 'fx', 'lights', 'decals', 'entities', 'ropes', 'probes', 'superterrain')
_ENTITY_SPLIT = re.compile(r'(?m)^// entity \d+\s*$')          # an entity's guid "{...}" holds braces: split on Radiant's own entity lines
_KV = re.compile(r'"([^"]+)" "([^"]*)"')
_GDT_X = re.compile(r'^\t"([^"]+)" \( "xmodel\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}', re.M | re.S)


# (2026-12-08) the collision copy of the terrain: drawn by nobody, colliding with everything, with the surface type of its Cold War layer.
# BO3's `<surface>_clip_full` (measured 11-28: contents 0x204336c0 = clip_full + the surface type) exists for these surfaces only
# (bo3-clip-materials-measured); asphalt / gravel ... have none: the nearest ground sound.
CLIP_SURFACES = {'brick', 'carpet', 'cloth', 'concrete', 'dirt', 'glass', 'grass', 'ice', 'metal', 'mud', 'plaster', 'plastic', 'rock', 'sand', 'snow', 'wood'}
CLIP_NEAREST = {'asphalt': 'concrete', 'gravel': 'rock', 'paintedmetal': 'metal', 'foliage': 'grass', 'bark': 'wood', 'ceramic': 'concrete',
                'water': 'mud', 'paper': 'plaster', 'rubber': 'plastic'}
_PATCH = re.compile(r'\{\r?\nguid "\{[^}]*\}"\r?\nmesh\r?\n\{\r?\n(.*?)\r?\n\}\r?\n\}\r?\n', re.S)


def clip_material(surface):
    s = CLIP_NEAREST.get(surface, surface)
    return '%s_clip_full' % s if s in CLIP_SURFACES else 'clip_full'


class ClipTerrainRefused(RuntimeError):
    pass


def collision_copy(src, dst, base):
    """RETIRED (2026-12-11, the user: "THE ONLY WAY terrain should get collision that isn't colliding patches ... should be injecting it").
    A clip-material terrain copy gives players collision but BO3 builds no navmesh on it (zombies stood still on zm_nuke_c) and, kept beside a
    colliding drawn copy, doubles the ground collision (lag). Terrain collision = the drawn patches colliding, or the injection package."""
    raise ClipTerrainRefused('clip-material terrain copies are retired: terrain collides itself, or its collision is injected')


def _collision_copy_retired(src, dst, base):
    """the colliding patches of a TIN prefab (terrain.map) as a collision-only copy: non-colliding patches dropped, every material
    `<base>_<surface>` -> clip_material(surface). -> dict(kept, dropped, materials {clip: patches})"""
    t = Path(src).read_text(encoding='utf8')
    out, kept, dropped, mats = [], 0, 0, {}
    first = _PATCH.search(t)
    if first is None:
        raise ValueError('%s: no patches' % src)
    prefix = t[:first.start()]
    last_end = 0
    for m in _PATCH.finditer(t):
        last_end = m.end()
        body = m.group(1)
        if 'contents nonColliding;' in body:
            dropped += 1
            continue
        lines = body.split('\n')
        i = next(k for k, ln in enumerate(lines) if ln.strip() == 'toolFlags;')
        mat = lines[i + 1].strip()
        surf = mat[len(base) + 1:] if mat.startswith(base + '_') else ''
        clip = clip_material(surf)
        lines[i + 1] = clip + ('\r' if lines[i + 1].endswith('\r') else '')
        mats[clip] = mats.get(clip, 0) + 1
        kept += 1
        out.append(m.group(0).replace(body, '\n'.join(lines), 1))
    Path(dst).write_text(prefix + ''.join(out) + t[last_end:], encoding='utf8', newline='')
    return dict(kept=kept, dropped=dropped, materials=mats)


def _axes(p, y, r):
    """BO3 AnglesToAxis (degrees) -> 3x3, columns forward, left, up"""
    p, y, r = np.radians([p, y, r])
    cp, sp, cy, sy, cr, sr = np.cos(p), np.sin(p), np.cos(y), np.sin(y), np.cos(r), np.sin(r)
    f = np.array([cp * cy, cp * sy, -sp])
    rt = np.array([-sr * sp * cy + cr * sy, -sr * sp * sy - cr * cy, -sr * cp])
    u = np.array([cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp])
    return np.stack([f, -rt, u], 1)


def placements(bo3_dirs):
    """[(model name, origin (3,), 3x3, scale)] of every misc_model in the drawn prefabs of these bo3 folders"""
    out = []
    for b in bo3_dirs:
        root = Path(b) / 'map_source'
        for f in (root.rglob('*.map') if root.is_dir() else []):
            if any(part.lower() in SKIP_DIRS for part in f.relative_to(root).parts[:-1]) or 'gallery' in f.name.lower():
                continue
            t = f.read_text(encoding='utf8', errors='replace')
            if 'misc_model' not in t:
                continue
            for chunk in _ENTITY_SPLIT.split(t)[1:]:
                kv = dict(_KV.findall(chunk))
                if kv.get('classname') != 'misc_model' or not kv.get('model') or kv['model'].startswith('_prefabs'):
                    continue
                try:
                    o = np.array([float(v) for v in kv.get('origin', '0 0 0').split()[:3]])
                    a = [float(v) for v in kv.get('angles', '0 0 0').split()[:3]]
                    s = float(kv.get('modelscale', '1') or 1)
                except ValueError:
                    continue
                out.append((kv['model'], o, _axes(*a), s))
    return out


def model_files(bo3_dirs, bo3_install=None):
    """{xmodel name: its LOD0 file} from the xmodel entries of these folders' GDTs (and the install's, for models defined there)"""
    idx = {}
    for b in list(bo3_dirs) + ([bo3_install] if bo3_install else []):
        sd = Path(b) / 'source_data'
        for g in (sd.rglob('*.gdt') if sd.is_dir() else []):
            try:
                t = g.read_text(encoding='utf8', errors='replace')
            except OSError:
                continue
            if 'xmodel.gdf' not in t:
                continue
            for m in _GDT_X.finditer(t):
                fn = dict(_KV.findall(m.group(2))).get('filename')
                if fn and m.group(1) not in idx:
                    p = Path(b) / 'model_export' / fn.replace('\\\\', '/').replace('\\', '/')
                    if p.is_file():
                        idx[m.group(1)] = p
    return idx


def _heights_at(heights, x0, y0, step, x, y):
    """bilinear height between samples (NaN where a corner is a hole or outside)"""
    c, r = (x - x0) / step, (y - y0) / step
    c0, r0 = np.floor(c).astype(np.int64), np.floor(r).astype(np.int64)
    ok = (c0 >= 0) & (r0 >= 0) & (c0 < heights.shape[1] - 1) & (r0 < heights.shape[0] - 1)
    out = np.full(x.shape, np.nan)
    if ok.any():
        cc, rr, fc, fr = c0[ok], r0[ok], (c - c0)[ok], (r - r0)[ok]
        h00, h01 = heights[rr, cc], heights[rr, cc + 1]
        h10, h11 = heights[rr + 1, cc], heights[rr + 1, cc + 1]
        out[ok] = (h00 * (1 - fc) + h01 * fc) * (1 - fr) + (h10 * (1 - fc) + h11 * fc) * fr
    return out


def contact_mask(bo3_dirs, heights, origin, step, rect, say=print, contact=CONTACT, dilate=DILATE, bo3_install=None):
    """-> (bool array like heights: samples touched by geometry, stats dict)"""
    t0 = time.time()
    x0, y0 = float(origin[0]), float(origin[1])
    rx0, ry0, rx1, ry1 = rect[0] - MARGIN, rect[1] - MARGIN, rect[2] + MARGIN, rect[3] + MARGIN
    mask = np.zeros(heights.shape, bool)
    pl = [p for p in placements(bo3_dirs) if rx0 - 4096 <= p[1][0] <= rx1 + 4096 and ry0 - 4096 <= p[1][1] <= ry1 + 4096]
    files = model_files(bo3_dirs, bo3_install)
    cache, unreadable, missing, touching, verts_seen = {}, set(), set(), set(), 0
    for name, o, R, s in pl:
        if name not in cache:
            f = files.get(name)
            if f is None:
                missing.add(name)
                cache[name] = None
            else:
                try:
                    d, _ = siege._load_bin(f)
                    cache[name] = siege.bin_positions(d)
                except Exception:          # noqa: BLE001 - a model whose file cannot be read is counted and said
                    unreadable.add(name)
                    cache[name] = None
        P = cache[name]
        if P is None or not len(P):
            continue
        W = (P * s) @ R.T + o
        keep = (W[:, 0] >= rx0) & (W[:, 0] <= rx1) & (W[:, 1] >= ry0) & (W[:, 1] <= ry1)
        if not keep.any():
            continue
        W = W[keep]
        verts_seen += len(W)
        h = _heights_at(heights, x0, y0, step, W[:, 0], W[:, 1])
        near = np.abs(W[:, 2] - h) <= contact
        if near.any():
            touching.add(name)
            c = np.rint((W[near, 0] - x0) / step).astype(np.int64)
            r = np.rint((W[near, 1] - y0) / step).astype(np.int64)
            ok = (c >= 0) & (r >= 0) & (c < heights.shape[1]) & (r < heights.shape[0])
            mask[r[ok], c[ok]] = True
    grown = mask.copy()
    for _ in range(dilate):
        g = grown.copy()
        g[1:, :] |= grown[:-1, :]
        g[:-1, :] |= grown[1:, :]
        g[:, 1:] |= grown[:, :-1]
        g[:, :-1] |= grown[:, 1:]
        grown = g
    stats = dict(placements=len(pl), models_touching=len(touching), vertices_looked_at=verts_seen, samples_touched=int(mask.sum()),
                 samples_exact=int(grown.sum()), models_without_file=len(missing), models_unreadable=len(unreadable), seconds=round(time.time() - t0, 1))
    say('   ground contact: %d samples touched by %d models / pieces (of %d placements looked at), %d held exact with their neighbours (%.1f s)%s' % (
        stats['samples_touched'], stats['models_touching'], stats['placements'], stats['samples_exact'], stats['seconds'],
        ('; !! %d models have no file in these folders and %d could not be read: their contact is NOT included (%s)' % (
            len(missing), len(unreadable), ', '.join(sorted(missing | unreadable)[:6]))) if missing or unreadable else ''))
    return grown, stats


# ---- (2026-12-16) terrain under floors, from real data (DEFAULT since 12-16 evening; off: CWBO3_TERRAIN_FLOORS=0) ------------------------------------------
# mp_drive Food Court (-1068, -440), 12-13: the terrain's grey asphalt showed through the plaza floor in BO3, not in Cold War. Measured at 2 units
# (research\terrain_floor_poke_20261216): under the opaque floor Cold War's own ground is above it at 2.9 % of points (1.1 % by more than 0.25),
# ours at 13.1 % (5.0 %); Cold War's draw hole mask has no holes there (decoded, 0 in the play-area grid), so the difference is our simplified
# ground (1 unit near the play area) rising between Cold War's samples. Fix: build as today, find the height samples where OUR drawn ground is
# above an opaque floor laid over it while Cold War's is not, hold Cold War's heights there (FINE_TOLERANCE) and build again (2 rounds). Drive
# offline: 431 -> 38 such samples, Food Court 13.1 % -> 3.4 % (Cold War 2.9 %), colliding triangles 40,206 -> 42,322 of 62,000; nothing else of
# the terrain moves. The old 4-unit lowering (terrain_floors.py, CWBO3_TERRAIN_FLOORS=1) was a guess and stays a separate test.
FLOOR_UP = 0.5          # a face whose normal's z is at least this faces up (60 degrees from level)
SEE_THROUGH = re.compile(r'decal|alphatest|cutout|foliage|vegetation|transparent|glass|water|sprite|particle|tools|nodraw|sky|shadowcaster|'
                         r'backlit|hair|unlit|distortion|refract', re.I)          # materials the ground behind can be seen through: not floors
_MAT = re.compile(r'^\t"([^"\n]+)" \( "material\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}', re.M | re.S)


def floors_exact():
    """(2026-12-16, the user after Drive in game: "make it default") ON unless Advanced options > Terrain under floors: Off
    (CWBO3_TERRAIN_FLOORS=0) or the old Lowered test (=1); 'exact' (the test switch's value) still means on"""
    import os
    v = (os.environ.get('CWBO3_TERRAIN_FLOORS') or '').strip().lower()
    return v not in ('0', 'off', 'no', 'false', '1', 'on', 'yes')


def _material_types(bo3_dirs):
    out = {}
    for b in bo3_dirs:
        sd = Path(b) / 'source_data'
        for g in (sd.rglob('*.gdt') if sd.is_dir() else []):
            try:
                t = g.read_text(encoding='utf8', errors='replace')
            except OSError:
                continue
            for m in _MAT.finditer(t):
                ty = re.search(r'"materialType" "([^"]*)"', m.group(2))
                out.setdefault(m.group(1).lower(), ty.group(1) if ty else '')
    return out


_FACES = {}          # (2026-12-16) bo3 folders -> [placements, {model: (faces, points) of its OPAQUE materials or None}, counts]: read once an export


def _opaque_models(bo3_dirs):
    key = tuple(str(b) for b in bo3_dirs)
    if key not in _FACES:
        _FACES[key] = [placements(bo3_dirs), {}, dict(unreadable=set(), see_through=0), _material_types(bo3_dirs), model_files(bo3_dirs)]
    return _FACES[key]


def forget():
    """drop the model faces read for the floors (memory) once a grid is done"""
    _FACES.clear()


def _floor_faces(bo3_dirs, rect):
    """-> (number of placements near rect, generator of (A, B, C) world triangles: the up-facing faces of OPAQUE materials of each placed model /
    world piece that reach into rect + MARGIN). BO3 model files wind faces clockwise: the face normal is -(B - A) x (C - A) (checked on
    Drive's asphalt: 400 of 400 against the stored normals)."""
    from . import umbra_roles
    pl_all, cache, info, types, files = _opaque_models(bo3_dirs)
    rx0, ry0, rx1, ry1 = rect[0] - MARGIN, rect[1] - MARGIN, rect[2] + MARGIN, rect[3] + MARGIN
    pl = [p for p in pl_all if rx0 - 4096 <= p[1][0] <= rx1 + 4096 and ry0 - 4096 <= p[1][1] <= ry1 + 4096]

    def gen():
        for name, o, R, s in pl:
            if name not in cache:
                f, fx = files.get(name), None
                if f is not None:
                    try:
                        d, _ = siege._load_bin(f)
                        tris, names, P = umbra_roles._faces(d, f)
                        keep = []
                        for mi, tl in tris.items():
                            mn = names[mi] if mi < len(names) else ''
                            if SEE_THROUGH.search(types.get(mn.lower(), '')) or SEE_THROUGH.search(mn):
                                info['see_through'] += len(tl)
                                continue
                            keep += tl
                        fx = (np.asarray(keep, np.int64).reshape(-1, 3), np.asarray(P, float))
                    except Exception:          # noqa: BLE001 - counted and said
                        info['unreadable'].add(name)
                cache[name] = fx
            fx = cache[name]
            if fx is None or not len(fx[0]):
                continue
            T, P = fx
            W = (P * s) @ R.T + o
            A, B, C = W[T[:, 0]], W[T[:, 1]], W[T[:, 2]]
            N = -np.cross(B - A, C - A)
            ln = np.linalg.norm(N, axis=1)
            up = (ln > 1e-9) & (N[:, 2] >= FLOOR_UP * np.maximum(ln, 1e-12))
            xmin = np.minimum(np.minimum(A[:, 0], B[:, 0]), C[:, 0]); xmax = np.maximum(np.maximum(A[:, 0], B[:, 0]), C[:, 0])
            ymin = np.minimum(np.minimum(A[:, 1], B[:, 1]), C[:, 1]); ymax = np.maximum(np.maximum(A[:, 1], B[:, 1]), C[:, 1])
            sel = up & (xmax >= rx0) & (xmin <= rx1) & (ymax >= ry0) & (ymin <= ry1)
            if sel.any():
                yield A[sel], B[sel], C[sel]
    return len(pl), gen()


_BATCH_SIZES = (1, 2, 4, 8, 16, 32, 64)          # faces covering up to K x K grid points are tested K x K at a time; bigger ones one by one


def _raster(A, B, C, x0, y0, step, out, mode='max', ref=None, lo=None, hi=None):
    """the highest (mode 'max') or lowest ('min') z of the triangles (A, B, C: (n, 3) world points) over each grid point (x0 + col step,
    y0 + row step) into `out` (rows, cols; NaN = nothing yet), kept only where lo <= z - ref <= hi when `ref` (an array like out) is given.
    The point test is the per-face loop's it replaces (barycentric, 1e-6 slack, the same arithmetic): the same answer, faces tested in batches.
    -> number of faces that wrote at least one point"""
    nr, nc = out.shape
    n = len(A)
    if not n:
        return 0
    xmin = np.minimum(np.minimum(A[:, 0], B[:, 0]), C[:, 0]); xmax = np.maximum(np.maximum(A[:, 0], B[:, 0]), C[:, 0])
    ymin = np.minimum(np.minimum(A[:, 1], B[:, 1]), C[:, 1]); ymax = np.maximum(np.maximum(A[:, 1], B[:, 1]), C[:, 1])
    c0 = np.ceil((xmin - x0) / step).astype(np.int64); c1 = np.floor((xmax - x0) / step).astype(np.int64)
    r0 = np.ceil((ymin - y0) / step).astype(np.int64); r1 = np.floor((ymax - y0) / step).astype(np.int64)
    ok = (c1 >= c0) & (r1 >= r0)
    c0 = np.maximum(c0, 0); r0 = np.maximum(r0, 0); c1 = np.minimum(c1, nc - 1); r1 = np.minimum(r1, nr - 1)
    dd = (B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
    ok &= (c1 >= c0) & (r1 >= r0) & (np.abs(dd) >= 1e-9)
    size = np.maximum(c1 - c0, r1 - r0) + 1
    wrote = np.zeros(n, bool)
    flat = out.reshape(-1)

    def put(f, rr, cc, inb):
        a0, a1, a2 = A[f, 0][:, None], A[f, 1][:, None], A[f, 2][:, None]
        b0, b1, b2 = B[f, 0][:, None], B[f, 1][:, None], B[f, 2][:, None]
        q0, q1, q2 = C[f, 0][:, None], C[f, 1][:, None], C[f, 2][:, None]
        d = dd[f][:, None]
        px, py = x0 + cc * step, y0 + rr * step
        u = ((px - a0) * (q1 - a1) - (q0 - a0) * (py - a1)) / d
        v = ((b0 - a0) * (py - a1) - (px - a0) * (b1 - a1)) / d
        hit = inb & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
        z = a2 + u * (b2 - a2) + v * (q2 - a2)
        if ref is not None:
            rc, cl = np.minimum(rr, nr - 1), np.minimum(cc, nc - 1)
            h = ref[rc, cl]
            with np.errstate(invalid='ignore'):
                dz = z - h
                hit &= ~np.isnan(h) & (dz >= lo) & (dz <= hi)
        if not hit.any():
            return
        wrote[f] |= hit.any(axis=1)
        idx = (rr * nc + cc)[hit]
        zz = z[hit]
        order = np.lexsort((zz, idx))          # by point, then by height
        idx, zz = idx[order], zz[order]
        if mode == 'max':
            pick = np.r_[idx[1:] != idx[:-1], True]          # the last (highest) of each point
        else:
            pick = np.r_[True, idx[1:] != idx[:-1]]          # the first (lowest)
        idx, zz = idx[pick], zz[pick]
        cur = flat[idx]
        better = np.isnan(cur) | ((zz > cur) if mode == 'max' else (zz < cur))
        flat[idx[better]] = zz[better]

    lo_k = 0
    for K in _BATCH_SIZES:
        sel = np.nonzero(ok & (size > lo_k) & (size <= K))[0]
        lo_k = K
        if not len(sel):
            continue
        oy, ox = np.divmod(np.arange(K * K, dtype=np.int64), K)
        per = max(1, 2000000 // (K * K))
        for s in range(0, len(sel), per):
            f = sel[s:s + per]
            cc = c0[f][:, None] + ox[None, :]
            rr = r0[f][:, None] + oy[None, :]
            put(f, rr, cc, (cc <= c1[f][:, None]) & (rr <= r1[f][:, None]))
    for i in np.nonzero(ok & (size > _BATCH_SIZES[-1]))[0]:
        rr, cc = np.mgrid[r0[i]:r1[i] + 1, c0[i]:c1[i] + 1]
        rr, cc = rr.reshape(1, -1), cc.reshape(1, -1)
        put(np.array([i]), rr, cc, np.ones(rr.shape, bool))
    return int(wrote.sum())


def floor_top(bo3_dirs, heights, origin, step, rect, say=print, contact=CONTACT):
    """-> (array like heights: the height of the highest up-facing face of an OPAQUE material of the package's placed models / world pieces
    over each sample, where that face lies within `contact` units of Cold War's ground there; NaN elsewhere, stats)"""
    t0 = time.time()
    top = np.full(heights.shape, np.nan)
    npl, faces = _floor_faces(bo3_dirs, rect)
    faces_on = 0
    for A, B, C in faces:
        faces_on += _raster(A, B, C, float(origin[0]), float(origin[1]), step, top, 'max', heights, -contact, contact)
    info = _opaque_models(bo3_dirs)[2]
    unreadable = info['unreadable']
    stats = dict(placements=npl, faces_on_ground=faces_on, samples=int((~np.isnan(top)).sum()), see_through_faces=info['see_through'],
                 unreadable=sorted(unreadable)[:6], seconds=round(time.time() - t0, 1))
    say('   terrain under floors: %d samples lie under an opaque floor (%d faces of %d placements; decal / glass / cut-out faces left out) in %.0f s%s' % (
        stats['samples'], faces_on, npl, stats['seconds'], ('; !! %d models could not be read: not counted (%s)' % (
            len(unreadable), ', '.join(stats['unreadable']))) if unreadable else ''))
    return top, stats


def floor_pokes(top, rendered, heights):
    """samples where our drawn ground is above the opaque floor over it while Cold War's own ground is not"""
    has = ~np.isnan(top) & ~np.isnan(rendered) & ~np.isnan(heights)
    with np.errstate(invalid='ignore'):
        return has & (rendered > top) & ~(heights > top)


def grow(mask, n=DILATE):
    g = mask.copy()
    for _ in range(n):
        m = g.copy()
        m[1:, :] |= g[:-1, :]; m[:-1, :] |= g[1:, :]; m[:, 1:] |= g[:, :-1]; m[:, :-1] |= g[:, 1:]
        g = m
    return g


# ---- (2026-12-16) the lift held under floors (with CWBO3_TERRAIN_FLOORS=exact) ----------------------------------------------------------
# The user saw the floors build on Drive in game: "most spots SO much better, still not perfect". Map-wide at 2 units
# (research\terrain_floor_poke_20261216 section 7): the baked lift (Cold War's push, drawn as depth) sits on top of the ground the rounds fixed,
# and 4,229 of the 4,633 points where ours came through a floor and Cold War's lifted ground did not were the lift alone. Holding the lift
# only where Cold War's OWN lifted ground stays under the floor keeps every place Cold War covers a floor with its push (sand over a model's
# edge: 98,763 such points on Drive, mostly debris, the dirt road and rubble); holding it under Cold War's flat ground instead would take those away.
LIFT_MARGIN = 0.05          # units: our lifted ground stays this far under such a floor
LIFT_REACH = 9.0          # units: floors further above Cold War's lifted ground than this are out of any lift's reach (8 at most + our error)


def _terrain_triangles(terrain_map):
    """the triangles cod2map draws from a TIN prefab's terrain.map (terrain_strips' own reading and split) -> A, B, C (n, 3)"""
    from . import terrain_strips
    text = Path(terrain_map).read_text(encoding='latin1').replace('\r\n', '\n')
    tris = []
    for _mat, _nonc, g in terrain_strips.read_patches(text):
        R, C = g.shape[:2]
        if R < 2 or C < 2:
            continue
        a, b, d, e = g[:-1, :-1, :3], g[:-1, 1:, :3], g[1:, :-1, :3], g[1:, 1:, :3]
        tris.append(np.stack([a.reshape(-1, 3), b.reshape(-1, 3), d.reshape(-1, 3)], 1))
        tris.append(np.stack([b.reshape(-1, 3), e.reshape(-1, 3), d.reshape(-1, 3)], 1))
    if not tris:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3))
    T = np.concatenate(tris)
    return T[:, 0], T[:, 1], T[:, 2]


def lift_hold(bo3_dirs, heights, origin, step, rect, terrain_map, lift_png, lift_origin, lift_step, say=print, write=True):
    """the baked lift picture (B = lift / LIFT_RANGE x 255, texel centres at lift_origin + (i + 0.5) lift_step) held so OUR lifted ground
    (the drawn terrain.map + the lift) stays LIFT_MARGIN under every opaque floor that Cold War's own lifted ground (its height map + the same
    lift) stays under. Measured at half a texel over rect; each texel is held to the smallest room of every point whose bilinear read uses it,
    rounded down to the picture's 8-bit step. Nothing else changes. -> stats (the picture is rewritten in place unless write=False)"""
    from PIL import Image
    from . import terrain_lift
    t0 = time.time()
    rng = float(terrain_lift.LIFT_RANGE)
    im = np.array(Image.open(lift_png).convert('RGBA'))
    B8 = im[:, :, 2].copy()
    nt = B8.shape[0]
    lift = B8.astype(np.float32) / 255.0 * rng
    ps = float(lift_step) / 2.0
    xs = np.arange(rect[0], rect[2] + 1e-6, ps); ys = np.arange(rect[1], rect[3] + 1e-6, ps)
    nr, nc = len(ys), len(xs)
    if nr * nc > 80_000_000:
        raise RuntimeError('the play area is %d x %d points at %g units: too many for the lift check' % (nc, nr, ps))
    X0, Y0 = float(xs[0]), float(ys[0])
    # Cold War's height map and the lift, bilinear at every point
    cw = np.empty((nr, nc), np.float32)
    for r in range(0, nr, 256):
        Yb, Xb = np.meshgrid(ys[r:r + 256], xs, indexing='ij')
        cw[r:r + 256] = _heights_at(heights, float(origin[0]), float(origin[1]), step, Xb, Yb)
    fx = (xs - float(lift_origin[0])) / float(lift_step) - 0.5; fy = (ys - float(lift_origin[1])) / float(lift_step) - 0.5
    ix = np.clip(np.floor(fx).astype(np.int64), 0, nt - 2); iy = np.clip(np.floor(fy).astype(np.int64), 0, nt - 2)
    tx = np.clip(fx - ix, 0, 1).astype(np.float32)[None, :]; ty = np.clip(fy - iy, 0, 1).astype(np.float32)[:, None]

    def sample(P):
        return (P[np.ix_(iy, ix)] * (1 - tx) * (1 - ty) + P[np.ix_(iy, ix + 1)] * tx * (1 - ty) +
                P[np.ix_(iy + 1, ix)] * (1 - tx) * ty + P[np.ix_(iy + 1, ix + 1)] * tx * ty)
    push = sample(lift)
    ref = cw + push
    # the lowest opaque floor Cold War's lifted ground stays under, within reach
    low = np.full((nr, nc), np.nan, np.float32)
    npl, faces = _floor_faces(bo3_dirs, rect)
    nf = 0
    for A, B, C in faces:
        nf += _raster(A, B, C, X0, Y0, ps, low, 'min', ref, 0.0, LIFT_REACH)
    # our drawn ground
    mesh = np.full((nr, nc), np.nan, np.float32)
    A, B, C = _terrain_triangles(terrain_map)
    _raster(A, B, C, X0, Y0, ps, mesh, 'max')
    with np.errstate(invalid='ignore'):
        room = np.maximum(low - mesh - LIFT_MARGIN, 0.0)
        need = ~np.isnan(room) & (push > room)
        before = int((~np.isnan(room) & (mesh + push > low + 0.25)).sum())
    cap = np.full(lift.shape, np.inf, np.float32)
    rr, cc = np.nonzero(need)
    if len(rr):
        v = room[rr, cc]
        for dy in (0, 1):
            for dx in (0, 1):
                np.minimum.at(cap, (iy[rr] + dy, ix[cc] + dx), v)
    low8 = np.floor(np.minimum(cap, rng) / rng * 255.0 + 1e-4)
    held = np.isfinite(cap) & (low8 < B8)
    B8n = np.where(held, low8, B8).astype(np.uint8)
    push2 = sample(B8n.astype(np.float32) / 255.0 * rng)
    with np.errstate(invalid='ignore'):
        after = int((~np.isnan(room) & (mesh + push2 > low + 0.25)).sum())
        open_moved = int((np.isnan(low) & (push - push2 > 0.1)).sum())
    st = dict(points=int(nr * nc), floor_points=int((~np.isnan(low)).sum()), faces=nf, through_before=before, through_after=after,
              texels_held=int(held.sum()), texels=int(B8.size),
              lowered_median=round(float(np.median((B8 - B8n)[held]) / 255.0 * rng), 2) if held.any() else 0.0,
              lowered_max=round(float((B8.astype(int) - B8n)[held].max() / 255.0 * rng), 2) if held.any() else 0.0,
              open_points_moved=open_moved, seconds=round(time.time() - t0, 1))
    if write and held.any():
        im[:, :, 2] = B8n
        Image.fromarray(im, 'RGBA').save(lift_png)
    say('   terrain lift under floors: our lifted ground came up through an opaque floor that Cold War\'s own lifted ground stays under at %d '
        'points (half a texel apart); %d after holding %d of %d lift texels (by median %.2f, at most %.2f units); away from floors %d points move '
        'more than 0.1 (%.0f s)' % (before, after, st['texels_held'], st['texels'], st['lowered_median'], st['lowered_max'], open_moved, st['seconds']))
    return st
