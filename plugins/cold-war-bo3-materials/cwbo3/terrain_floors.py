r"""(2026-12-13) Terrain under a floor: lowered a few units and no lift there, so the floor always draws on top.

mp_drive, the plaza at (-1068, -440) (the user: "areas of the terrain poking out ... blocky and looks bad",
_prefabs/cold_war/mp_drive/terrain/mp_drive_ground_play_area/terrain.map): Cold War's terrain runs under the plaza at the floor's own height
(within +-0.5 units of the drawn floor; 3 points above it, 19 within the 2 units the baked lift raises). Two surfaces that close fight, and the
terrain's asphalt layer came through in patches shaped by its triangles and the lift picture's 4-unit texels.

The covering floor is Cold War's own COLLISION (the map's world collision as read from the game, which has no terrain in it): what a player
stands on. Decals and glass do not collide, so they never count, and wherever terrain is lowered a floor holds the player. A terrain point is
covered when an upward-facing collision triangle lies above it within REACH units (or at most ABOVE units below it). A point is LOWERED by DROP
units only when it and every point it shares a triangle with are covered: the triangles at a floor's edge keep their heights, so curbs and
rims meet the terrain as before. The lift picture's B channel (the lift) is cleared under the lowered triangles only.
The terrain's collision is not changed by this (it is written separately); the floor's own collision stays on top.
    terrain_floors.apply(final, name, cache, say)   (export: after the terrain and collision steps; patch step terrain_floors)
"""
import json
import re
import shutil
import time
from pathlib import Path

import numpy as np

DROP = 4.0          # units the covered terrain goes down
REACH = 8.0         # a floor up to this far above the terrain covers it (the edge guard: every neighbour covered)
FIGHT = 2.5         # a point is lowered only when a floor is this close above it: the 2 units the lift raises + 0.5. Once lowered it is
                    # DROP under the floor and no longer fights: running this again changes nothing
ABOVE = 2.0         # ... or this far below it (the terrain pokes up through the floor: mp_drive 1.1 units)
CELL = 64.0         # the floor index's cells (units)
PATCH = re.compile(r'(mesh\s*\{\s*(?:layer "[^"]*"\s*)?(?:toolFlags;\s*)?)(\S+)(\s+\S+\s+2 2 \d+ \d+\s*\()(.*?)(\)\s*\()(.*?)(\)\s*\})', re.S)
VERT = re.compile(r'v (\S+) (\S+) (\S+) c')


def enabled():
    """OFF by default (2026-12-13, the user: "this fix needs to come from real data"): a guess until Cold War's own reason is found;
    on only with Advanced options > Terrain under floors: Lowered (CWBO3_TERRAIN_FLOORS=1)"""
    import os
    return (os.environ.get('CWBO3_TERRAIN_FLOORS') or '').strip().lower() in ('1', 'on', 'yes')


def floor_index(npz):
    """the upward-facing triangles of a collision package -> (A, B, C, {cell: [triangle]}) or None"""
    z = np.load(npz)
    V, F = z['vertices'].astype(np.float64), z['triangles'].astype(np.int64)
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(B - A, C - A)
    up = n[:, 2] / (np.linalg.norm(n, axis=1) + 1e-12)
    keep = np.abs(up) > 0.7
    A, B, C = A[keep], B[keep], C[keep]
    lo = np.floor(np.minimum(np.minimum(A, B), C)[:, :2] / CELL).astype(np.int64)
    hi = np.floor(np.maximum(np.maximum(A, B), C)[:, :2] / CELL).astype(np.int64)
    idx = {}
    for i in range(len(A)):
        for cx in range(lo[i, 0], hi[i, 0] + 1):
            for cy in range(lo[i, 1], hi[i, 1] + 1):
                idx.setdefault((cx, cy), []).append(i)
    return A, B, C, idx


def covered(fl, x, y, z, reach=REACH):
    """a floor triangle above (x, y) within `reach` (or at most ABOVE below the terrain point)"""
    A, B, C, idx = fl
    for i in idx.get((int(np.floor(x / CELL)), int(np.floor(y / CELL))), ()):
        a, b, c = A[i], B[i], C[i]
        v0, v1 = b - a, c - a
        d = v0[0] * v1[1] - v1[0] * v0[1]
        if abs(d) < 1e-9:
            continue
        px, py = x - a[0], y - a[1]
        u = (px * v1[1] - v1[0] * py) / d
        w = (v0[0] * py - px * v0[1]) / d
        if u < -1e-6 or w < -1e-6 or u + w > 1 + 1e-6:
            continue
        fz = a[2] + u * v0[2] + w * v1[2]
        if z - ABOVE <= fz <= z + reach:
            return True
    return False


def _num(v):
    s = ('%.6f' % v).rstrip('0').rstrip('.')
    return s if s not in ('-0', '') else '0'


def lower_text(text, fl):
    """one terrain .map -> (new text, lowered points, covered points, [lowered triangles as 3 x (x, y)], materials of the lowered)"""
    patches = []
    for m in PATCH.finditer(text):
        vs = [tuple(v) for v in VERT.findall(m.group(4) + m.group(6))]
        tri = list(dict.fromkeys((v[0], v[1]) for v in vs))
        patches.append((m.group(2), tri, {(v[0], v[1]): float(v[2]) for v in vs}))
    zs = {}
    for _mat, tri, z in patches:
        zs.update(z)
    cov = {k: covered(fl, float(k[0]), float(k[1]), zv) for k, zv in zs.items()}
    fight = {k: covered(fl, float(k[0]), float(k[1]), zv, FIGHT) for k, zv in zs.items() if cov[k]}
    nbr = {}
    for _mat, tri, _z in patches:
        for k in tri:
            nbr.setdefault(k, set()).update(tri)
    low = {k for k, c in fight.items() if c and all(cov.get(n, False) for n in nbr.get(k, ()))}
    tris, mats = [], set()
    for mat, tri, _z in patches:          # the lift is cleared under every triangle that lies wholly under a floor
        if len(tri) >= 3 and all(cov.get(k, False) for k in tri[:3]):
            tris.append((mat, [(float(k[0]), float(k[1])) for k in tri[:3]]))
            mats.add(mat)
    if not low:
        return text, 0, sum(cov.values()), tris, mats

    def sub(m):
        k = (m.group(1), m.group(2))
        if k not in low:
            return m.group(0)
        return 'v %s %s %s c' % (m.group(1), m.group(2), _num(float(m.group(3)) - DROP))
    return VERT.sub(sub, text), len(low), sum(cov.values()), tris, mats


def _lift_pages(bo3):
    """{terrain material prefix (e.g. mp_drive_terrain_m1): (lift page png, origin x, origin y, units)} from the terrain shaders"""
    out = {}
    for h in sorted((bo3 / 'share' / 'raw' / 'shaders_stable').glob('cw_terrain_*.hlsl')):
        m = re.search(r'kCwLiftPage = float4\(([-\d.e]+), ([-\d.e]+), ([-\d.e]+), ([-\d.e]+)\)', h.read_text(encoding='utf8', errors='replace'))
        if not m:
            continue
        prefix = h.stem[len('cw_terrain_'):]
        png = next(iter(sorted((bo3 / 'texture_assets').rglob(prefix + '_cw_liftpage.png'))), None)
        if png is not None and float(m.group(3)) > 0:
            out[prefix] = (png, float(m.group(1)), float(m.group(2)), 1.0 / float(m.group(3)))
    return out


def clear_lift(page, tris, backup=None):
    """the lift (B) cleared in the texels whose centre lies inside a lowered triangle -> texels cleared"""
    from PIL import Image
    png, ox, oy, units = page
    im = np.array(Image.open(png).convert('RGBA'))
    size = im.shape[0]
    step = units / size
    hit = 0
    for t in tris:
        p = np.array(t[1] if isinstance(t, tuple) else t)
        c0, c1 = int(np.floor((p[:, 0].min() - ox) / step)), int(np.ceil((p[:, 0].max() - ox) / step))
        r0, r1 = int(np.floor((p[:, 1].min() - oy) / step)), int(np.ceil((p[:, 1].max() - oy) / step))
        c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, size - 1), min(r1, size - 1)
        if c0 > c1 or r0 > r1:
            continue
        C, R = np.meshgrid(np.arange(c0, c1 + 1), np.arange(r0, r1 + 1))
        X, Y = ox + (C + 0.5) * step, oy + (R + 0.5) * step
        a, b, c = p
        d = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(d) < 1e-9:
            continue
        u = ((X - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (Y - a[1])) / d
        w = ((b[0] - a[0]) * (Y - a[1]) - (X - a[0]) * (b[1] - a[1])) / d
        inside = (u >= 0) & (w >= 0) & (u + w <= 1)
        rr, cc = R[inside], C[inside]
        hit += int((im[rr, cc, 2] > 0).sum())
        im[rr, cc, 2] = 0
    if hit:
        if backup:
            Path(backup).mkdir(parents=True, exist_ok=True)
            b = Path(backup) / Path(png).name
            if not b.exists():
                shutil.copy2(png, b)
        Image.fromarray(im, 'RGBA').save(png)
    return hit


def apply(final, name, npz, say=print, backup=None):
    """every terrain prefab of the package -> report dict (also report/terrain_floors.json). npz: Cold War's world collision read for THIS
    export (no terrain in it); (2026-12-17) never one an earlier export left in the map's cache"""
    final = Path(final)
    t0 = time.time()
    rep = dict(rule='terrain under a floor: %g units lower, no lift (Cold War collision floors; edges kept)' % DROP, files={}, lift={})
    if npz is None or not Path(npz).is_file():
        say('!! terrain under floors: NOT checked: no Cold War collision was read for this map (the floors are taken from it)')
        rep['not_done'] = 'no collision was read for this map'
        return rep
    fl = floor_index(npz)
    bo3 = final / 'bo3'
    all_tris, all_mats = [], set()
    for f in sorted((bo3 / 'map_source' / '_prefabs').rglob('terrain.map')) + sorted((bo3 / 'map_source' / '_prefabs').rglob('*_ground*.map')):
        if 'terrain' not in f.parts:
            continue
        raw = f.read_bytes()
        text = raw.decode('utf8', errors='replace')
        new, n_low, n_cov, tris, mats = lower_text(text, fl)
        rel = str(f.relative_to(bo3)).replace('\\', '/')
        rep['files'][rel] = dict(points_covered=n_cov, points_lowered=n_low, triangles_lowered=len(tris))
        if n_low or tris:
            all_tris += tris
            all_mats |= mats
        if n_low:
            if backup:
                b = Path(backup) / f.relative_to(bo3)
                b.parent.mkdir(parents=True, exist_ok=True)
                if not b.exists():
                    shutil.copy2(f, b)
            nl = '\r\n' if b'\r\n' in raw else '\n'
            f.write_bytes(new.replace('\r\n', '\n').replace('\n', nl).encode('utf8'))
    pages = _lift_pages(bo3)
    for prefix, page in pages.items():
        own = [t for t in all_tris if t[0].startswith(prefix + '_terrain_')]          # this grid's own triangles (mp_drive_terrain_m1_terrain_asphalt)
        if own:
            rep['lift'][prefix] = clear_lift(page, own, (Path(backup) / 'lift') if backup else None)
    low = sum(v['points_lowered'] for v in rep['files'].values())
    say('terrain under floors: %d terrain points under Cold War\'s floors lowered %g units (%d triangles), the lift cleared in %d texels; '
        'floor edges kept (%.0f s)' % (low, DROP, len(all_tris), sum(rep['lift'].values()), time.time() - t0))
    rdir = final / 'report'
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / 'terrain_floors.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    return rep
