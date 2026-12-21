r"""The TERRAIN decals of a Cold War map (splined / terrain decals: road edges, tire tracks ...) -> Black Ops 3 volume decals that project
onto the ground (2026-12-08; laid on the drawn ground's plane, thin, since the evening of 12-08: see DRAWN_MARGIN).

Cold War draws these INTO the terrain's virtual texture, "no actual mesh" (GDC21 "Terrain of CoD"; Advances 2023: page = terrain layers,
then splined decals, then terrain decals, then volume decals); they are what softens its hard one-material-per-texel edges. They are 48-byte
records of the map's gfx_map (header +0x5C0 on Gas Station: count, pointer), each the world-axis bounding box of a rectangle laid along a
spline + its material (terrain_decal_shapes.recover() gives the rectangle back). Black Ops 3 has no virtual texture; its volume decal is a box
that projects a decal material onto whatever is inside it, so each record becomes one misc_volume_decal:
    X (projection) = into the drawn ground (straight down where there is none), half size = how far that ground misses the box's plane + 2;
    Y / Z = along / across the spline, the decal picture laid U along the spline when its edge falloff runs across V (and the other way
            when the picture is turned), uvBaseAndScale 0 0 1 1 (the picture once per record, as Cold War: consecutive records abut);
    layer = the material's decal layer from Cold War's own files (decallayers.py, as layerSortDecal), else from its name (asphalt, dirt ...).
Inputs (the map's cache): source/terrain_decals/decal_records.bin + decals.json (from the game FILES first: offline_read(), the toolkit's
cw_terrain_decals.py; else from the running game: live_read()), source/terrain_decals/greyhound_export/ (their materials, exported through Greyhound like the volume decals' materials).
Black Ops 3's box also reaches models inside it (Cold War's only the terrain).

DISPLACEMENT (2026-12-08, decoded OFFLINE from the decal materials' own shaders, techset zone pass 5, research\terrain_displacement_20261208):
the pass that paints a decal into the terrain's virtual texture writes, besides colour / normal / AO, a displacement
    d = displacementRange.x + (displacementRange.y - displacementRange.x) x heightMap.r          (heightMap = unk semantic 0xFBFD3A43)
stored as (d + 10) / 20 and alpha-blended over the page by the decal's coverage (colorMap.a; alphaMap.r where the material has one).
Cold War's ground = height map + that displacement. displacement() bakes it into our height grid before the terrain is built (the drawn terrain
and the collision); Black Ops 3's decals cannot move the ground themselves."""
import json
import math
import shutil
import struct
import time
import uuid
from pathlib import Path

import numpy as np

from . import terrain_decal_shapes as shapes
from . import voldecals

PREFAB_SUFFIX = '_cw_terrain_decals.map'
SET_SUFFIX = '_terrain_decals'
REC = 48
LAYER_WORDS = (('asphalt', 'Asphalt (bottom)'), ('road', 'Asphalt (bottom)'), ('concrete', 'Concrete'), ('gravel', 'Gravel'), ('sand', 'Sand'),
               ('mud', 'Mud'), ('snow', 'Snow'), ('grass', 'Grass'), ('dirt', 'Dirt'), ('tire', 'Dirt'), ('rock', 'Rock'))


def live_read(cache, say=print, limit_s=90):
    """Read-only, time-limited: the terrain decal array of the RUNNING game into <cache>/source/terrain_decals (Greyhound's
    GameBlackOpsCW::ExportTerrainDecals rule: the first-asset header of a pool holding (count, pointer) whose 48-byte records point into the
    material pool at +0x20). -> the folder or None"""
    from . import world
    common, gh = world._mapkit()
    t0 = time.time()
    proc = common.process()
    pools = gh.list_pools(Path(cache).parent / '_terrain_decal_live_pools')
    row = lambda i: (int(pools[i]['pool_ptr'], 16), int(pools[i]['asset_size']), int(pools[i]['pool_size']), int(pools[i]['assets_loaded'])) if i in pools else None  # noqa: E731
    mp = row(0x0A)
    if not mp or not mp[0]:
        say('!! terrain decals: the material pool is not listed (is a map loaded?)')
        return None
    lo, sz = mp[0], mp[1]
    hi = lo + sz * mp[2]
    for idx in sorted(pools):
        if time.time() - t0 > limit_s:
            break
        ptr, size, psize, loaded = row(idx)
        if not ptr or not size or not loaded or size > 0x10000 or loaded > psize:
            continue
        try:
            hd = proc.read(ptr, size)
        except Exception:          # noqa: BLE001
            continue
        for off in range(0, len(hd) - 15, 8):
            cnt, p = struct.unpack_from('<QQ', hd, off)
            if not (16 <= cnt <= 1000000) or not (0x10000 <= p <= 0x7FF000000000) or cnt * REC > 64 << 20:
                continue
            try:
                probe = proc.read(p, REC * 8)
            except Exception:          # noqa: BLE001
                continue
            if all(lo <= struct.unpack_from('<Q', probe, k * REC + 0x20)[0] < hi and (struct.unpack_from('<Q', probe, k * REC + 0x20)[0] - lo) % sz == 0
                   for k in range(8)):
                raw = proc.read(p, cnt * REC)
                out = Path(cache) / 'source' / 'terrain_decals'
                out.mkdir(parents=True, exist_ok=True)
                (out / 'decal_records.bin').write_bytes(raw)
                mats = {}
                for i in range(cnt):
                    m = struct.unpack_from('<Q', raw, i * REC + 0x20)[0]
                    mats[m] = mats.get(m, 0) + 1
                rows = []
                for m, n in sorted(mats.items(), key=lambda kv: -kv[1]):
                    head = proc.read(m, 0x40)
                    rows.append(dict(pointer='0x%x' % m, records=n, head=head.hex(), hash60='%x' % (struct.unpack_from('<Q', head, 0)[0] & ((1 << 60) - 1))))
                (out / 'decals.json').write_text(json.dumps(dict(schema='cw-terrain-decals-live-v1', read=time.strftime('%Y-%m-%d %H:%M:%S'), pool='0x%x' % idx,
                                                                 header_offset=off, pointer='0x%x' % p, records=cnt, record_size=REC, materials=rows), indent=1), encoding='utf8')
                say('terrain decals: %d records read from the running game (pool 0x%x, header +0x%x), %d materials (%.0f s)' % (cnt, idx, off, len(rows), time.time() - t0))
                return out
    say('!! terrain decals: no terrain decal array found in the running game (%.0f s)' % (time.time() - t0))
    return None


def _key(m):
    """what a record's +0x20 field holds for this material row: the live material pointer, or (offline) its 60-bit name hash"""
    return int(m['pointer'], 16) if m.get('pointer') else int(m['hash60'], 16)


def offline_read(cache, say=print, zone=None):
    """The terrain decal array from the GAME FILES (the offline toolkit's cw_terrain_decals.py on the map's zone; byte-identical to the live read
    on Gas Station's 493 records) into <cache>/source/terrain_decals. -> the folder or None (said)"""
    import subprocess
    import sys
    from . import gamepictures, vehicles
    probe = gamepictures.probe_folder()
    if probe is None or not (probe / 'cw_terrain_decals.py').is_file():
        say('   terrain decals: the offline toolkit (with cw_terrain_decals.py) is not set up on this install: the game is read instead')
        return None
    if not zone:
        zone, zwhy = vehicles.zone_for(cache)
        if not zone:
            say('   terrain decals: the map\'s zone was not found (%s): the game is read instead' % zwhy)
            return None
    out = Path(cache) / 'source' / 'terrain_decals'
    tmp = out.with_name('terrain_decals_offline_tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_terrain_decals.py'), zone, str(tmp)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not (tmp / 'decal_records.bin').is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        say('   !! terrain decals: not read from the game files (zone %s: %s): the game is read instead' % (zone, last))
        shutil.rmtree(tmp, ignore_errors=True)
        return None
    out.mkdir(parents=True, exist_ok=True)
    for f in ('decal_records.bin', 'decals.json'):
        (tmp / f).replace(out / f)
    shutil.rmtree(tmp, ignore_errors=True)
    d = json.loads((out / 'decals.json').read_text(encoding='utf8'))
    say('terrain decals: %d records read from the game files (zone %s), %d materials%s' % (
        d.get('records', 0), zone, len(d.get('materials') or []), ('; !! %d materials not resolved' % d['unresolved_materials']) if d.get('unresolved_materials') else ''))
    return out


def _falloff_runs_along_u(picture):
    """True when the picture's coverage (alpha, else its red) fades across its WIDTH (image x): its U then runs across the decal"""
    from PIL import Image
    a = np.asarray(Image.open(picture).convert('RGBA')).astype(np.float64)
    ch = a[..., 3] if a[..., 3].min() < 255 else a[..., 0]
    return bool(ch.mean(0).std() > ch.mean(1).std())          # the profile that changes most: the asphalt edge's alpha 0 -> 255 -> 0 down its rows


GROUND_MARGIN = 8.0          # units above / below the ground under a decal its box reaches at least (our terrain's error in the play area is ~2)
GROUND_STRETCH_MAX = 512.0          # a box is not stretched further than this to reach the ground: said instead
# (2026-12-08, the user on Gas Station: the blending is still rough) A BO3 volume decal paints EVERYTHING inside its box; Cold War's terrain
# decals only the terrain. The straight-down boxes were 28 units deep (median), 117 for the deepest tenth (a 256-unit strip on a slope), so
# model bases, curbs and walls near road edges got decal streaks Cold War never draws. Now each box is LAID ON THE PLANE of the ground BO3
# DRAWS under it (the package's drawn terrain: on Gas Station it is 11 units off Cold War's heights outside the play area, by design, and 415
# of the 493 decals lie there) and is only as thick as that ground's miss from the plane + DRAWN_MARGIN, its top and bottom faded over that
# margin (edgeFeatherX). Measured (research\terrain_decals_20261208\decal_box_thickness.py): half depth median 14 -> 6.6, deepest tenth 59 -> 16.
# The picture lands as before: a point on the plane gets the same picture coordinate as straight down (the box's sides are the rectangle's).
DRAWN_MARGIN = 2.0          # units past the drawn ground's worst miss from the box's plane (the drawn mesh read back between its vertices)
MIN_GROUND_SHARE = 0.5          # less of the rectangle on drawn ground than this: the old straight-down box (said)


def drawn_ground(final, name, xy_lo, xy_hi, say=print):
    """an interpolator z(x, y) of the terrain BO3 DRAWS, from the package's terrain prefabs (per grid: the drawn exact copy <..>_tin_exact,
    else <..>_tin), over the box xy_lo .. xy_hi; None when the package has no terrain prefab (said by the caller)"""
    import re
    from scipy.interpolate import LinearNDInterpolator
    root = Path(final) / 'bo3' / 'map_source' / '_prefabs'
    tins = [p for p in root.rglob('terrain.map') if (p.parent.name.endswith('_tin') or '_ground_' in p.parent.name) and name.lower() in p.parent.name.lower()] if root.is_dir() else []
    files = []
    for p in tins:
        ex = p.parent.with_name(p.parent.name + '_exact') / 'terrain.map'
        files.append(ex if ex.is_file() else p)
    vs = []
    for f in files:
        a = np.array(re.findall(rb'^v (\S+) (\S+) (\S+)', f.read_bytes(), re.M), dtype=np.float64)
        if a.size:
            a = a[(a[:, 0] >= xy_lo[0]) & (a[:, 0] <= xy_hi[0]) & (a[:, 1] >= xy_lo[1]) & (a[:, 1] <= xy_hi[1])]
            vs.append(a)
    if not vs or sum(len(a) for a in vs) < 3:
        return None, files
    V = np.unique(np.vstack(vs), axis=0)
    return LinearNDInterpolator(V[:, :2], V[:, 2]), files


def plane_box(zf, cx, cy, ux, uy, L, W, turned):
    """the box laid on the drawn ground under the rectangle -> (origin, (fwd, left, up), half sizes, slope degrees, worst miss) or None"""
    a = np.linspace(-1.0, 1.0, 17)
    A, B = np.meshgrid(a, a)
    dx = (A * L * ux - B * W * uy).ravel()
    dy = (A * L * uy + B * W * ux).ravel()
    z = zf(cx + dx, cy + dy)
    ok = np.isfinite(z)
    if ok.sum() < MIN_GROUND_SHARE * z.size:
        return None
    M = np.c_[np.ones(ok.sum()), dx[ok], dy[ok]]
    c, *_ = np.linalg.lstsq(M, z[ok], rcond=None)
    miss = float(np.abs(z[ok] - M @ c).max())
    n = np.array([-c[1], -c[2], 1.0])
    n /= np.linalg.norm(n)
    fwd = -n
    lh = np.array([-uy, ux, 0.0]) if turned else np.array([ux, uy, 0.0])          # the picture's U: along the spline unless turned
    left = lh - lh.dot(n) * n
    left /= np.linalg.norm(left)
    up = np.cross(fwd, left)
    cz = float(c[0])
    corners = np.array([[sx * L * ux - sy * W * uy, sx * L * uy + sy * W * ux] for sx in (-1, 1) for sy in (-1, 1)])
    d3 = np.c_[corners, corners @ c[1:]]
    half = (miss + DRAWN_MARGIN, float(np.abs(d3 @ left).max()), float(np.abs(d3 @ up).max()))
    return (cx, cy, cz), (fwd, left, up), half, math.degrees(math.acos(min(1.0, n[2]))), miss


def grounds(folder):
    """[(heights, x0, y0, units per sample)] of the terrain grids in a terrain part's _work folder (terrain*.json + _heights.npy)"""
    out = []
    for j in sorted(Path(folder).glob('terrain*.json')) if folder and Path(folder).is_dir() else []:
        h = j.with_name(j.stem + '_heights.npy')
        try:
            g = json.loads(j.read_text(encoding='utf8')).get('grid') or {}
            if h.is_file() and g.get('bounds_min') and g.get('units_per_sample'):
                out.append((np.load(str(h)).astype(np.float64), float(g['bounds_min'][0]), float(g['bounds_min'][1]), float(g['units_per_sample'])))
        except (OSError, ValueError):
            continue
    return out


def ground_range(gs, cx, cy, ux, uy, half_l, half_w, n=9):
    """lowest and highest ground under the rectangle (n x n samples, bilinear), or None where no grid has it"""
    from .terrain_contact import _heights_at
    a = np.linspace(-1.0, 1.0, n)
    A, B = np.meshgrid(a, a)
    X = (cx + A * half_l * ux - B * half_w * uy).ravel()
    Y = (cy + A * half_l * uy + B * half_w * ux).ravel()
    lo = hi = None
    for H, x0, y0, step in gs:
        z = _heights_at(H, x0, y0, step, X, Y)
        z = z[np.isfinite(z)]
        if z.size:
            lo = float(z.min()) if lo is None else min(lo, float(z.min()))
            hi = float(z.max()) if hi is None else max(hi, float(z.max()))
    return None if lo is None else (lo, hi)


def layer_of(name):
    n = name.lower()
    for w, layer in LAYER_WORDS:
        if w in n:
            return layer
    return 'Dirt'


def build(cache, name, final, work, convert, say=print, ground=None):
    """-> ([prefab path under map_source], [not-exportable-yet rows], report). Writes into <final>/bo3 and <final>/report. Never raises.
    ground: the terrain part's _work folder (its height grids): each box is stretched up / down to hold the ground under its rectangle
    (Cold War draws these into the terrain's texture from above, whatever the record's height says; Black Ops 3 draws only inside the box)."""
    from . import package
    cache, final, work = Path(cache), Path(final), Path(work)
    not_yet, report = [], dict(schema='cw-bo3-terrain-decals-v1', map=name)

    def fail(why):
        say('!! TERRAIN DECALS NOT MADE: ' + why)
        not_yet.insert(0, dict(what='the terrain decals of the Cold War map (road edges, tire tracks ... drawn into its terrain)', why='NOT MADE: ' + why))
        report['error'] = why
        _write_report(final, report, package)
        return [], not_yet, report
    try:
        src = cache / 'source' / 'terrain_decals'
        for stale in ('decal_records.bin', 'decals.json'):          # (2026-12-17) read in THIS export or not at all, never an earlier export's
            (src / stale).unlink(missing_ok=True)
        if offline_read(cache, say) is None and live_read(cache, say) is None:
            return fail('not read from the game files (offline toolkit) and not from the game (load the map in Cold War and export again)')
        rec = shapes.load_records(src / 'decal_records.bin')
        doc = json.loads((src / 'decals.json').read_text(encoding='utf8'))
        report['records_from'] = doc.get('schema')
        if not rec['count']:
            say('terrain decals: this map has none')
            _write_report(final, dict(report, decals=0), package)
            return [], [], report
        from . import convert as cv
        db = cv.material_db()
        by_ptr = {_key(m): db.by_hash(m['hash60']) or ('xmaterial_' + m['hash60']) for m in doc['materials']}
        wanted = {n: next(m['hash60'] for m in doc['materials'] if by_ptr[_key(m)] == n) for n in set(by_ptr.values())}
        tmp = work / '_terrain_decal_cache'          # (2026-12-17) their materials from the running game by every export, never kept in the cache
        (tmp / 'source').mkdir(parents=True, exist_ok=True)
        mroot, how, why, missing = voldecals.materials(tmp, wanted, work / 'materials', say)
        if mroot is None:
            return fail('their %d materials were not exported: %s' % (len(wanted), why))
        o = shapes.recover(rec)
        set_name = name + SET_SUFFIX
        set_dir = work / set_name
        if set_dir.exists():
            shutil.rmtree(set_dir)
        res = convert.run([str(mroot)], set_dir, set_name, say=say, image_roots=[str(mroot)])
        conv = {r['name']: r for r in res.get('report') or [] if r}
        bo3 = final / 'bo3'
        for sub in ('source_data', 'texture_assets'):
            for f in sorted((set_dir / sub).rglob('*')) if (set_dir / sub).is_dir() else []:
                if f.is_file():
                    package._place(f, bo3 / f.relative_to(set_dir), True)
        gdt = bo3 / 'source_data' / (set_name + '.gdt')
        if gdt.is_file():
            package.place_techsets(bo3, [gdt.read_text(encoding='utf8', errors='replace')])
        defs, layers = {}, {}          # the material's type, and its decal layer as Cold War's own files give it (decallayers.py)
        for g in (bo3 / 'source_data').rglob('*.gdt'):
            for (kind, n), kv in voldecals._gdt_entries(g).items():
                if kind == 'material':
                    defs.setdefault(n, kv.get('materialType') or '')
                    if kv.get('layerSortDecal'):
                        layers.setdefault(n, kv['layerSortDecal'])
        texts = voldecals._texts_by_name(mroot)
        turned = {}
        for n in wanted:          # which way each picture lies: its coverage fades across V (U along the spline) or across U
            pic = None
            t = texts.get(n)
            if t is not None:
                lines = t.read_text(encoding='utf8', errors='replace').splitlines()
                sem = dict(ln.split(',', 1) for ln in lines if ',' in ln and not ln.startswith(('semantic', 'name,')))
                for key in ('alphaMap', 'colorMap'):
                    img = sem.get(key, '')
                    if img and not img.startswith('$'):
                        cand = next(iter(t.parent.glob(img + '.png')), None)
                        if cand is not None:
                            pic = cand
                            break
            turned[n] = _falloff_runs_along_u(pic) if pic else False
        gs = grounds(ground)
        if not gs:
            say("   !! terrain decals: no terrain height grid given (%s): the boxes keep Cold War's heights; where they miss our ground nothing is drawn" % (ground or 'none'))
        reach = float(max(np.max(o['length']), np.max(o['width']))) if rec['count'] else 0.0
        lo_xy = (float(np.min(rec['x'])) - reach, float(np.min(rec['y'])) - reach)
        hi_xy = (float(np.max(rec['x'])) + reach, float(np.max(rec['y'])) + reach)
        zf, drawn_files = drawn_ground(final, name, lo_xy, hi_xy, say) if rec['count'] else (None, [])
        if zf is None:
            say("   !! terrain decals: the package has no drawn terrain (%s): the boxes go straight down onto Cold War's heights, %d units thick at least "
                "(models inside them get the decal too)" % (', '.join(str(f) for f in drawn_files) or 'no *_tin terrain prefab', 2 * GROUND_MARGIN))
        laid, slopes, misses = [], [], []
        stretched, off_ground, too_far = [], [], []
        ents, rows, left = [], [], []
        for i in range(rec['count']):
            n = by_ptr.get(int(rec['asset'][i]))
            c = conv.get(n or '') or {}
            bo3_name = c.get('bo3')
            row = dict(index=i, material=n, centre=[round(float(rec[k][i]), 2) for k in ('x', 'y', 'z')], status=int(o['status'][i]))
            why = None
            if not bo3_name:
                why = 'its material %s has no Black Ops 3 type (%s)' % (n, c.get('status') or 'not exported')
            elif 'decal' not in defs.get(bo3_name.lower(), '').lower():
                why = 'its material %s is %s, not a decal type' % (bo3_name, defs.get(bo3_name.lower()) or 'not defined in the package')
            if why:
                row.update(written=False, why=why)
                left.append(row)
                rows.append(row)
                continue
            ux, uy = float(o['dir_x'][i]), float(o['dir_y'][i])
            L, W, D = float(o['length'][i]) / 2, float(o['width'][i]) / 2, max(float(rec['depth'][i]) / 2, 1.0)
            cz = float(rec['z'][i])
            on_plane = plane_box(zf, float(rec['x'][i]), float(rec['y'][i]), ux, uy, L, W, bool(turned.get(n))) if zf is not None else None
            if on_plane is not None:          # laid on the drawn ground, as thin as it allows (see DRAWN_MARGIN)
                (_x, _y, cz), (f3, l3, u3), half, slope, miss = on_plane
                fwd, left_ax, up = tuple(map(float, f3)), tuple(map(float, l3)), tuple(map(float, u3))
                laid.append(i)
                slopes.append(slope)
                misses.append(miss)
            else:
                if zf is not None:
                    off_ground.append(i)
                gr = ground_range(gs, float(rec['x'][i]), float(rec['y'][i]), ux, uy, L, W) if gs else None
                if gs and gr is None:
                    if i not in off_ground:
                        off_ground.append(i)
                elif gr is not None:
                    lo, hi = min(cz - D, gr[0] - GROUND_MARGIN), max(cz + D, gr[1] + GROUND_MARGIN)
                    if (hi - lo) / 2 - D > GROUND_STRETCH_MAX:
                        too_far.append(i)
                    elif lo < cz - D - 1e-3 or hi > cz + D + 1e-3:
                        stretched.append((i, round((hi - lo) / 2 - D, 1)))
                        cz, D = (lo + hi) / 2, (hi - lo) / 2
                fwd = (0.0, 0.0, -1.0)
                if turned.get(n):          # the picture's U runs across: Y across, Z along
                    left_ax = (-uy, ux, 0.0)
                    half = (D, W, L)
                else:
                    left_ax = (ux, uy, 0.0)
                    half = (D, L, W)
                up = (fwd[1] * left_ax[2] - fwd[2] * left_ax[1], fwd[2] * left_ax[0] - fwd[0] * left_ax[2], fwd[0] * left_ax[1] - fwd[1] * left_ax[0])
            feather = min(0.5, DRAWN_MARGIN / (2.0 * half[0])) if on_plane is not None else 0.0          # the top / bottom margin fades out
            try:
                ang = voldecals.cod_angles([list(fwd), list(left_ax), list(up)])
            except voldecals.Skip as e:
                row.update(written=False, why=str(e))
                left.append(row)
                rows.append(row)
                continue
            layer = layers.get(bo3_name.lower()) if layers.get(bo3_name.lower()) in voldecals.DECAL_LAYERS else layer_of(n)
            ents.append((i, {'classname': 'misc_volume_decal', 'model': 'vol_decal_cube', 'modeloverridematerial': bo3_name, 'decalEditorSortEnum': '-1',
                             'origin': ' '.join(voldecals.fmt(v) for v in (float(rec['x'][i]), float(rec['y'][i]), cz)), 'angles': ' '.join(map(voldecals.fmt, ang)),
                             'decalLayerSort': layer, 'decalLayerSortEnum': str(voldecals.DECAL_LAYERS.index(layer)), 'decalsize': ' '.join(map(voldecals.fmt, half)),
                             'textureTiling': '1 1', 'uvBaseAndScale': '0 0 1 1', 'revealDataSize': '4x4', 'revealData': '255 ' * 16,
                             'edgeFeatherX': voldecals.fmt(feather), 'edgeFeatherY': '0', 'edgeFeatherZ': '0'}))
            row.update(written=True, bo3_material=bo3_name, layer=layer, length=round(2 * L, 2), width=round(2 * W, 2), turned=bool(turned.get(n)))
            rows.append(row)
        prefabs = []
        if ents:
            pf = bo3 / 'map_source' / '_prefabs' / name / (name + PREFAB_SUFFIX)
            pf.parent.mkdir(parents=True, exist_ok=True)
            lay = '000_Global/%s terrain decals' % name
            lines = ['iwmap 4', '"000_Global" flags  active', '"%s" flags  expanded' % lay, '// entity 0', '{', '"classname" "worldspawn"', '}']
            for k, (i, kv) in enumerate(ents, 1):
                lines += ['// entity %d' % k, '{', 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/terrain_decal/%d' % (name, i))).upper(), 'layer "%s"' % lay]
                lines += ['"%s" "%s"' % kv for kv in kv.items()]
                lines.append('}')
            pf.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
            prefabs.append('_prefabs/%s/%s' % (name, pf.name))
            report['prefab'] = pf.name
        report.update(decals=rec['count'], written=len(ents), left_out=len(left), materials={n: dict(bo3=(conv.get(n) or {}).get('bo3'), type=defs.get(((conv.get(n) or {}).get('bo3') or '').lower()),
                      turned=bool(turned.get(n)), records=int(sum(1 for i in range(rec['count']) if by_ptr.get(int(rec['asset'][i])) == n))) for n in wanted},
                      material_width=o['material_width'] and {('%x' % k): round(v, 2) for k, v in o['material_width'].items()}, rows=rows,
                      source=doc.get('read'))
        say('terrain decals: %d of %d written as misc_volume_decal (%s)  ->  %s' % (
            len(ents), rec['count'], ', '.join('%s %d' % (n, report['materials'][n]['records']) for n in sorted(wanted)), (name + PREFAB_SUFFIX) if ents else 'NO PREFAB'))
        report.update(ground_grids=len(gs), boxes_stretched_to_ground=len(stretched), stretched=[dict(index=i, by=b) for i, b in stretched],
                      off_our_ground=off_ground, too_far_from_ground=too_far, drawn_terrain=[str(f) for f in drawn_files], laid_on_drawn_ground=len(laid))
        if laid:
            th = np.array([2 * (m + DRAWN_MARGIN) for m in misses])
            report.update(laid_slope_deg=dict(median=round(float(np.median(slopes)), 1), max=round(float(max(slopes)), 1)),
                          laid_thickness=dict(median=round(float(np.median(th)), 1), p90=round(float(np.percentile(th, 90)), 1), max=round(float(th.max()), 1)))
            say('   terrain decals: %d of %d boxes laid on the drawn ground (slope median %.1f, at most %.0f degrees), %.0f units thick (median; deepest tenth %.0f, '
                'at most %.0f), their top and bottom %g units faded: models beside the ground are no longer painted' % (
                    len(laid), len(ents), float(np.median(slopes)), max(slopes), float(np.median(th)), float(np.percentile(th, 90)), float(th.max()), DRAWN_MARGIN))
        if zf is not None and off_ground:
            say("   !! terrain decals: %d boxes are not over the drawn terrain (record %s): straight down onto Cold War's heights instead" % (
                len(off_ground), ', '.join(map(str, off_ground[:12]))))
        if stretched:
            say("   terrain decals: %d boxes stretched up / down to reach the ground under them (Cold War's box misses it; most by %.0f units, at most %.0f)" % (
                len(stretched), float(np.median([b for _, b in stretched])), max(b for _, b in stretched)))
        if off_ground and zf is None:
            say("   !! terrain decals: %d lie off our terrain grids (record %s): kept at Cold War's height" % (len(off_ground), ', '.join(map(str, off_ground[:12]))))
        if too_far:
            say("   !! terrain decals: %d are more than %d units from the ground under them (record %s): kept at Cold War's height, NOT stretched" % (
                len(too_far), GROUND_STRETCH_MAX, ', '.join(map(str, too_far[:12]))))
        for r in left[:20]:
            say('   NOT EXPORTABLE YET: terrain decal %d: %s' % (r['index'], r['why']))
        if left:
            not_yet.append(dict(what='%d terrain decals' % len(left), why='LEFT OUT: ' + left[0]['why']))
        disp = [n for n in wanted if any('0xFBFD3A43' in f or 'FBFD3A43' in f for f in (conv.get(n) or {}).get('flags') or [])]
        not_yet.append(dict(what='the displacement of the terrain decals as a decal', why='in the terrain heights instead (terrain step: displacement()); BO3 decals cannot move the ground'))
        _write_report(final, report, package)
        return prefabs, not_yet, report
    except Exception as e:          # noqa: BLE001 - never takes the map down with it; said
        import traceback
        where = traceback.extract_tb(e.__traceback__)[-1]
        return fail('%s: %s (%s line %d)' % (type(e).__name__, e, Path(where.filename).name, where.lineno))


def _write_report(final, report, package):
    try:
        d = Path(final) / 'report'
        d.mkdir(parents=True, exist_ok=True)
        (d / 'terrain_decals_report.json').write_text(package.scrub(json.dumps(report, indent=1, default=lambda v: v.item() if hasattr(v, 'item') else str(v))), encoding='utf8')
    except OSError:
        pass

HEIGHT_SEMANTIC = ('heightMap', 'unk_semantic_0xFBFD3A43', 'unk_semantic_0xfbfd3a43')


def _material_inputs(src):
    """{material name: dict(range=(lo, hi), height=png, coverage=(png, channel), turned=bool)} from the decal materials' Greyhound texts
    (source/terrain_decals/greyhound_export); a material without a height picture or a displacementRange is left out (said by the caller)"""
    out, why = {}, {}
    for n, f in voldecals._texts_by_name(src / 'greyhound_export').items() if (src / 'greyhound_export').is_dir() else []:
        sem, rng = {}, None
        for ln in f.read_text(encoding='utf8', errors='replace').splitlines():
            parts = ln.split(',')
            if len(parts) == 2 and not ln.startswith('semantic'):
                sem[parts[0].strip()] = parts[1].strip()
            if parts[0] == 'displacementRange' and len(parts) >= 4:
                try:
                    rng = (float(parts[2]), float(parts[3]))
                except ValueError:
                    pass
        hp = next((sem[k] for k in HEIGHT_SEMANTIC if sem.get(k) and not sem[k].startswith('$')), None)
        png = lambda img: next(iter(f.parent.glob(img + '.png')), None) if img else None  # noqa: E731
        if rng is None or hp is None or png(hp) is None:
            why[n] = 'no displacementRange' if rng is None else 'no height picture exported'
            continue
        alpha = sem.get('alphaMap')
        cov = (png(alpha), 0) if alpha and not alpha.startswith('$') and png(alpha) else (png(sem.get('colorMap')), 3)
        pic = cov[0]
        out[n] = dict(range=rng, height=png(hp), coverage=cov, turned=_falloff_runs_along_u(pic) if pic else False)
    return out, why


def _picture(path, channel):
    from PIL import Image
    a = np.asarray(Image.open(path).convert('RGBA')).astype(np.float64) / 255.0
    return a[..., channel]


def _bilinear(img, u, v):
    """img sampled at u, v (0..1, wrapping like Cold War's decal sampler; v down the image rows)"""
    hgt, wid = img.shape
    x = (u % 1.0) * wid - 0.5
    y = (v % 1.0) * hgt - 0.5
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0
    x0, x1, y0, y1 = x0 % wid, (x0 + 1) % wid, y0 % hgt, (y0 + 1) % hgt
    return (img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy) + (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy


def displacement(cache, shape, origin, step, say=print):
    """Cold War's terrain-decal displacement on a height grid (rows +y, columns +x, origin = sample [0, 0]) -> (array of units like the
    grid, report) or (None, report). Decals blend in record order: disp = disp x (1 - a) + d x a (the page's alpha blend)."""
    src = Path(cache) / 'source' / 'terrain_decals'
    rep = dict(applied=0)
    if not (src / 'decal_records.bin').is_file() or not (src / 'decals.json').is_file():
        rep['why'] = 'the map has no terrain decals in its cache'
        return None, rep
    rec = shapes.load_records(src / 'decal_records.bin')
    if not rec['count']:
        rep['why'] = 'the map has no terrain decals'
        return None, rep
    doc = json.loads((src / 'decals.json').read_text(encoding='utf8'))
    from . import convert as cv
    db = cv.material_db()
    by_key = {}
    for m in doc.get('materials') or []:
        nm = m.get('name') or db.by_hash(m['hash60']) or ('xmaterial_' + m['hash60'])
        by_key[int(m['pointer'], 16) if m.get('pointer') else int(m['hash60'], 16)] = nm
    inputs, why = _material_inputs(src)
    o = shapes.recover(rec)
    x0, y0 = float(origin[0]), float(origin[1])
    disp = np.zeros(shape, np.float64)
    pics, used, skipped = {}, {}, {}
    for i in range(rec['count']):
        n = by_key.get(int(rec['asset'][i]))
        m = inputs.get(n)
        if m is None:
            skipped[n] = why.get(n, 'its material was not exported')
            continue
        ux, uy = float(o['dir_x'][i]), float(o['dir_y'][i])
        L, W = float(o['length'][i]), float(o['width'][i])
        cx, cy = float(rec['x'][i]), float(rec['y'][i])
        r = 0.5 * math.hypot(L, W)
        c0, c1 = int(math.floor((cx - r - x0) / step)), int(math.ceil((cx + r - x0) / step))
        r0, r1 = int(math.floor((cy - r - y0) / step)), int(math.ceil((cy + r - y0) / step))
        c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, shape[1] - 1), min(r1, shape[0] - 1)
        if c0 > c1 or r0 > r1:
            continue
        C, R = np.meshgrid(np.arange(c0, c1 + 1), np.arange(r0, r1 + 1))
        dx, dy = x0 + C * step - cx, y0 + R * step - cy
        s = dx * ux + dy * uy          # along the spline
        q = -dx * uy + dy * ux          # across it
        inside = (np.abs(s) <= L / 2) & (np.abs(q) <= W / 2)
        if not inside.any():
            continue
        a_u, a_v = (q / W + 0.5, s / L + 0.5) if m['turned'] else (s / L + 0.5, q / W + 0.5)
        key = (n, 'h')
        if key not in pics:
            pics[key] = _picture(m['height'], 0)
            pics[(n, 'a')] = _picture(*m['coverage'])
        h = _bilinear(pics[key], a_u[inside], a_v[inside])
        a = _bilinear(pics[(n, 'a')], a_u[inside], a_v[inside])
        d = m['range'][0] + (m['range'][1] - m['range'][0]) * h
        rr, cc = R[inside], C[inside]
        disp[rr, cc] = disp[rr, cc] * (1 - a) + d * a
        used[n] = used.get(n, 0) + 1
    nz = disp[disp != 0]
    rep.update(applied=sum(used.values()), materials={k: dict(decals=v, range=inputs[k]['range']) for k, v in used.items()},
               skipped=skipped, samples_moved=int(nz.size),
               units=dict(min=round(float(nz.min()), 3), max=round(float(nz.max()), 3), p50=round(float(np.median(nz)), 3)) if nz.size else None)
    say('   terrain decal displacement: %d decals (%s) move %d height samples by %s .. %s units%s' % (
        rep['applied'], ', '.join('%s %d' % kv for kv in sorted(used.items())), rep['samples_moved'],
        rep['units']['min'] if rep['units'] else 0, rep['units']['max'] if rep['units'] else 0,
        ('; !! NOT moved: %s' % ', '.join('%s (%s)' % kv for kv in sorted(skipped.items(), key=str))) if skipped else ''))
    return (disp if used else None), rep
