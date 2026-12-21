"""World surfaces: the drawn world of a Cold War map that is not made of models (tunnel walls, floors, tiles, trims, world decals), as
Black Ops 3 models with their materials.

Both routes end in the same data and the same writer:
    live      read_live()                 the loaded map's gfx_map, read from the running game (read-only), then Greyhound's own material
                                          export for the materials the surfaces use
    offline   the map toolkit's cw_gfxworld.py --world   writes the same arrays from the game's files (world.npz + world.json)

    world.npz   pos (V,3) float32   uv (V,2) float32   nrm (V,3) float32 unit   col (V,4) uint8 r g b a
                tri (T,3) uint32 into the vertices   tri_mat (T,) index into materials   tri_bm (T,) brush model (0 = the static world)
    world.json  {"map": name, "materials": [name as the material text names it], "source": "live" | "offline", ...}

write_models(): the static world is cut on a grid (CELL units, by triangle centre) so that every piece is culled and lit on its own and neither a
surface nor a whole piece passes Black Ops 3's 65,535-vertex limit (a cell that would is cut in four); each piece is one model at the map origin, so
placing every piece at 0 0 0 puts the world back together. Brush models other than the world (doors and other movers) are one model each.
The models are written in the folder shape of a Greyhound model export (<piece>/<piece>_LOD0.xmodel_export), so convert.run() and the
package builder take them like any other export.

gfx_map layout (Cold War, the loaded asset; facts from GrayWolf's Games/T9 ReadMap, checked on the live game by the Map Kit's world step and
on the zone by cw_gfxworld.py): vertex count u32 +0xE0, positions +0xE8 (12 bytes each), vertex data +0x108 (20 bytes: u32 colour,
float uv[2], u32 normal 10:10:10, u32), index count u32 +0x128, u16 indices +0x130, brush models count +0x178 / pointer +0x180 (80 bytes:
surface count u32 +24, first surface u32 +28; model 0 = the world), surfaces +0x3B0 (96 bytes: first vertex u32 +12, triangle count u16 +38,
first index u32 +40, material pointer +72).
"""
import json
import os
import struct
import sys
import time
from pathlib import Path

import numpy as np

from . import cast
from . import trace

CELL = float(os.environ.get('CWBO3_WORLD_CELL', '1024'))
SURFACE_LIMIT = 60000          # vertices of one material in one piece (the engine's limit is 65,535)
MATERIAL_LIMIT = 250           # materials of one piece: the model text holds the material number of a triangle in 8 bits (export2bin refuses 256+,
                               # found on the 2026-11-24 chunk tests: 'UINT8X2_ZEROX2: Out of range value for TRI')
POOL_GFX_MAP, POOL_MATERIAL = 0x1B, 0xA
M60 = (1 << 60) - 1
MATERIAL_PREFIXES = ('', 'mc/', 'wc/', 'm/', 'mll/', 'me/', 'mlv/', 'mm/', 'mtl/', 'gfx/', 'mc/mtl_', 'wc/mtl_')          # Cold War's material asset folders


class WorldError(RuntimeError):
    pass


def unpack_vertices(data):
    """20 bytes a vertex -> (colour (V,4) uint8, uv (V,2) float32, normal (V,3) float32 unit)"""
    a = np.frombuffer(data, np.uint8).reshape(-1, 20)
    col = a[:, 0:4].copy()
    uv = a[:, 4:12].copy().view('<f4').reshape(-1, 2)
    n = a[:, 12:16].copy().view('<u4').ravel()
    nrm = np.stack([((n >> s) & 0x3ff).astype(np.float32) / 1023.0 * 2 - 1 for s in (0, 10, 20)], 1)
    ln = np.sqrt((nrm * nrm).sum(1, keepdims=True))
    return col, uv, (nrm / np.where(ln > 0, ln, 1)).astype(np.float32)


def _mapkit():
    """the Map Kit plug-in's game reader and Greyhound runner (the live route reads the game the way the Map Kit does). The ONE door of this
    plug-in into the Map Kit: found by its id where Greyhound looks for plug-ins (siblings.py), put on sys.path after this plug-in's own folders"""
    from .siblings import need, SiblingMissing, missing_line
    try:
        root = need('cold-war-mapkit')
    except SiblingMissing as e:
        raise WorldError(str(e))
    if not (root / 'mapkit_core').is_dir():
        raise WorldError(missing_line('cold-war-mapkit') + ' (%s has no mapkit_core folder)' % root)
    if str(root / 'vendor') not in sys.path:
        sys.path.append(str(root / 'vendor'))
    from mapkit_core import common, gh
    return common, gh


def read_live(work, say=print):
    """The world of the map loaded in the running game -> (arrays dict, info dict). Read-only. work: a scratch folder."""
    common, gh = _mapkit()
    try:
        p = common.process()
    except SystemExit as e:
        raise WorldError('Cold War is not running (%s)' % e)
    pools = gh.list_pools(Path(work) / 'gh_pools')
    r = pools[POOL_GFX_MAP]
    ptr, sz = int(r['pool_ptr'], 16), int(r['asset_size'])
    last = None
    for _ in range(20):          # the game streams the world in: wait until the vertex count stops changing
        q = p.read(ptr, sz)
        vc = struct.unpack_from('<Q', q, 0xE0)[0]
        if vc == last:
            break
        last = vc
        say('waiting for the game to finish loading the world (%d vertices so far)' % vc)
        time.sleep(3)
    u = lambda o: struct.unpack_from('<Q', q, o)[0]
    VC, VP, VD, IC, IP, BC, BP, SP = u(0xE0) & 0xFFFFFFFF, u(0xE8), u(0x108), u(0x128) & 0xFFFFFFFF, u(0x130), u(0x178) & 0xFFFFFFFF, u(0x180), u(0x3B0)
    name_ptr = u(8)
    try:
        map_name = p.read(name_ptr, 96).split(b'\0', 1)[0].decode('ascii', 'replace') if name_ptr else ''
    except OSError:
        map_name = ''
    if VC == 0 or IC == 0:
        return None, dict(map=map_name, note='this map has no drawn world in the game (open-world and zombies maps are terrain plus placed models)')
    if not (0 < VC < 20_000_000 and 0 < IC < 80_000_000 and 0 < BC < 100_000):
        raise WorldError('the world header does not look right for this game build (vertices %d, indices %d, brush models %d)' % (VC, IC, BC))
    brush = np.frombuffer(p.read(BP, BC * 80), '<u4').reshape(-1, 20)
    has = brush[:, 7] != 0xFFFFFFFF
    SC = int((brush[has, 7].astype(np.int64) + brush[has, 6].astype(np.int64)).max())
    pos = np.frombuffer(p.read(VP, VC * 12), '<f4').reshape(-1, 3).copy()
    col, uv, nrm = unpack_vertices(p.read(VD, VC * 20))
    idx = np.frombuffer(p.read(IP, IC * 2), '<u2')
    surf = np.frombuffer(p.read(SP, SC * 96), '<u4').reshape(-1, 24)
    mat_ptr = surf[:, 18].astype(np.uint64) | (surf[:, 19].astype(np.uint64) << np.uint64(32))
    m = pools[POOL_MATERIAL]
    mptr, msz, mcnt = int(m['pool_ptr'], 16), int(m['asset_size']), int(m['pool_size'])
    hashes = {}
    for mp in sorted(set(int(x) for x in mat_ptr)):
        ok = mptr <= mp < mptr + msz * mcnt and (mp - mptr) % msz == 0
        hashes[mp] = (struct.unpack('<Q', p.read(mp, 8))[0] & M60) if ok else 0
    listed = material_names(gh)
    mats, mat_index = [], {}
    tris, tri_mat, tri_bm = [], [], []
    owner = np.full(SC, -1, np.int64)
    for b in range(len(brush)):
        if has[b]:
            owner[int(brush[b, 7]):int(brush[b, 7]) + int(brush[b, 6])] = np.where(owner[int(brush[b, 7]):int(brush[b, 7]) + int(brush[b, 6])] < 0, b, owner[int(brush[b, 7]):int(brush[b, 7]) + int(brush[b, 6])])
    bad = 0
    for i in range(SC):
        count, start, base = int(surf[i, 9] >> 16), int(surf[i, 10]), int(surf[i, 3])
        if not count:
            continue
        if start + 3 * count > IC:
            bad += 1
            continue
        t = idx[start:start + 3 * count].astype(np.int64).reshape(-1, 3) + base
        if t.max() >= VC:
            bad += 1
            continue
        h = hashes[int(mat_ptr[i])]
        name = listed.get(h) or ('xmaterial_%x' % h)
        if name not in mat_index:
            mat_index[name] = len(mats)
            mats.append(name)
        tris.append(t)
        tri_mat.append(np.full(count, mat_index[name], np.int32))
        tri_bm.append(np.full(count, max(int(owner[i]), 0), np.int32))
    if not tris:
        raise WorldError('no world surface could be read (%d surfaces refused)' % bad)
    arrays = dict(pos=pos, uv=uv, nrm=nrm, col=col, tri=np.concatenate(tris).astype('<u4'), tri_mat=np.concatenate(tri_mat), tri_bm=np.concatenate(tri_bm))
    info = dict(map=map_name, source='live', materials=mats, surfaces=SC, surfaces_refused=bad, brush_models=int(BC), vertices=int(VC), triangles=int(len(arrays['tri'])))
    return arrays, info


def material_names(gh):
    """{60-bit hash: the name Greyhound lists the material under}
    (2026-12-05, Express offline vs live) with the SAME name table as the models part (--bo4-name-database gh.NAME_DB): without it Greyhound's
    command line takes its bundled table, which names fewer Cold War materials. Express: 358 world materials came out as xmaterial_<hash> live,
    356 of them named in echo000 (and by the offline route); the models part, exported with echo000, already had them named."""
    code, out, err = gh.run(['assets', 'list', '--type', 'material', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=600)
    d = gh.json_result(out)
    names = {}
    for a in d.get('assets', []):
        n = a['name']
        if n.startswith('xmaterial_'):
            try:
                names[int(n.split('_', 1)[1], 16) & M60] = n
            except ValueError:
                pass
        else:
            h = 0xcbf29ce484222325
            for b in n.lower().encode():
                h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
            names[h & M60] = n
    return names


def listed_names(names):
    """the names Greyhound lists these materials under. A model file names a material without its folder prefix ('mtl_x' for the listed 'mc/mtl_x');
    Greyhound's export takes the listed name only (first live spline run, 2026-11-26: 3 of 67 materials came out when asked for by the bare name)."""
    common, gh = _mapkit()
    by_hash = material_names(gh)
    by_base = {}
    for n in by_hash.values():          # the regular material before its spline variant (splm/...): it converts exactly, the variant only by its surface class
        b = n.split('/', 1)[-1].lower()
        if b not in by_base or (by_base[b].lower().startswith('splm/') and not n.lower().startswith('splm/')):
            by_base[b] = n

    def fnv(text):
        h = 0xcbf29ce484222325
        for c in text.lower().encode():
            h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
        return h & M60

    out = []
    for n in names:
        base = n.split('/', 1)[-1]
        hit = by_base.get(base.lower())
        if hit is None:          # listed as xmaterial_<hash> (Greyhound's name list does not have it): found by the hash of the name under each asset folder prefix
            hit = next((by_hash[fnv(pre + base)] for pre in MATERIAL_PREFIXES if fnv(pre + base) in by_hash), None)
        out.append(hit or n)
    return out


def heartbeat(what, folder, say, every=10.0, function='Greyhound.exe'):
    """a long step that runs inside Greyhound, as a step of the tracer (trace.py): its NOW lines name it, the program doing it, and the
    newest file it has written with the count so far. Returns stop(). (The world's material export ran 14 silent minutes on mp_sm_amsterdam,
    2026-11-27: the window looked stuck.)"""
    import threading
    from . import trace
    stop = threading.Event()
    trace.begin(what, function)

    def newest():
        try:
            n, last, t = 0, '', 0.0
            for d, _ds, fs in os.walk(folder):
                for f in fs:
                    n += 1
                    try:
                        m = os.stat(os.path.join(d, f)).st_mtime
                    except OSError:
                        continue
                    if m > t:
                        t, last = m, f
            return n, last
        except OSError:
            return None, ''
    before = (newest()[0] or 0) if folder and Path(folder).is_dir() else 0

    def beat():
        while not stop.wait(every):
            if folder and Path(folder).is_dir():
                n, last = newest()
                if n is not None:
                    trace.item('%d files written' % max(0, n - before), None, 'newest: %s' % last)
    threading.Thread(target=beat, daemon=True).start()

    def done():
        stop.set()
        trace.end()
    return done


def export_materials_live(names, root, say=print):
    """Greyhound's material export (text + pictures) for the world's materials -> (folder to hand to convert.run, {name: status})"""
    common, gh = _mapkit()
    names = listed_names(names)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    nf = root / 'world_material_names.json'          # Greyhound's --names-file is a JSON array of exact names
    nf.write_text(json.dumps(list(names)), encoding='utf8')
    env_auto = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'          # only the material files here: the set is made by the caller
    stop = heartbeat('exporting %d materials and their pictures' % len(names), root / 'materials', say)
    try:
        code, out, err = gh.run(['assets', 'export', '--type', 'material', '--names-file', nf, '--bo4-name-database', gh.NAME_DB, '--image-format', 'png',
                                 '--image-names', '--export-root', root / 'materials', '--skip-existing', '--json'], timeout=7200)
    finally:
        stop()
        if env_auto is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = env_auto
    d = gh.json_result(out)
    status = {a['name']: a.get('status') for a in d.get('assets', [])}
    c = d.get('counts') or {}
    say('world materials through Greyhound: %s asked, %s exported, %s already there, %s failed' % (len(names), c.get('exported'), c.get('skipped'), c.get('failed')))
    return root / 'materials', status


def save(arrays, info, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(folder / 'world.npz', **arrays)
    (folder / 'world.json').write_text(json.dumps(info, indent=1), encoding='utf8')
    return folder


def load(folder):
    folder = Path(folder)
    z = np.load(folder / 'world.npz')
    return {k: z[k] for k in z.files}, json.loads((folder / 'world.json').read_text(encoding='utf8'))


def _cells(centres, ids, cell):
    """{(i, j): triangle ids} on a square grid over x, y"""
    if not len(ids):          # (2026-11-29, wz_zoo) a map whose static world has no surfaces: all its 5,216 triangles are brush models
        return {}
    key = np.floor(centres[ids, :2] / cell).astype(np.int64)
    order = np.lexsort((key[:, 1], key[:, 0]))
    key, ids = key[order], ids[order]
    cut = np.nonzero(np.any(np.diff(key, axis=0) != 0, axis=1))[0] + 1
    return {(int(k[0]), int(k[1])): part for k, part in zip(key[np.concatenate([[0], cut])], np.split(ids, cut))}


def pieces(arrays, cell=None, limit=SURFACE_LIMIT):
    """-> [(label, triangle ids)]: the static world on a grid, then every other brush model. A cell in which one material has more than `limit`
    vertices is cut in four until it does not."""
    cell = cell or CELL
    tri, tri_mat, tri_bm = arrays['tri'].astype(np.int64), arrays['tri_mat'], arrays['tri_bm']
    centres = arrays['pos'][tri].mean(axis=1)
    out = []

    def too_big(ids):
        used = np.unique(tri_mat[ids])
        if len(used) > MATERIAL_LIMIT:
            return True
        # (2026-12-07, mp_kgb "a sliver of the world geo is missing in game ... looks fine in Radiant") the WHOLE piece is held to the limit
        # too, not only each material in it: 6 KGB pieces had 73,368 .. 179,231 vertices (each material under 60,000), past the 16-bit vertex
        # numbers BO3 uses in game; ICBM and Gas Station had none over 59,478
        if len(np.unique(tri[ids])) > limit:
            return True
        for m in used:
            if len(np.unique(tri[ids[tri_mat[ids] == m]])) > limit:
                return True
        return False

    def cut(ids, size, label):
        if len(ids) and too_big(ids) and size > 16:
            half = size / 2
            for (i, j), part in sorted(_cells(centres, ids, half).items()):
                cut(part, half, '%s_%d%d' % (label, i & 1, j & 1))
        elif len(ids):
            out.append((label, ids))

    world = np.nonzero(tri_bm == 0)[0]
    for (i, j), ids in sorted(_cells(centres, world, cell).items()):
        cut(ids, cell, 'x%s%d_y%s%d' % ('m' if i < 0 else '', abs(i), 'm' if j < 0 else '', abs(j)))
    for b in sorted(set(int(x) for x in np.unique(tri_bm)) - {0}):
        ids = np.nonzero(tri_bm == b)[0]
        if too_big(ids):
            cut(ids, cell, 'bm%d' % b)
        else:
            out.append(('bm%d' % b, ids))
    return out


def winding(arrays, sample=200000):
    """True when the triangles must be written a, c, b for the model text's convention (the face's own normal, by the written order, points
    AWAY from the vertex normals, as in every model file Greyhound and the offline exporter write; measured on those files: dot -0.99)."""
    tri = arrays['tri'].astype(np.int64)
    if len(tri) > sample:
        tri = tri[np.linspace(0, len(tri) - 1, sample).astype(np.int64)]
    p = arrays['pos'][tri].astype(np.float64)
    g = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n = arrays['nrm'][tri].astype(np.float64).sum(axis=1)
    d = (g * n).sum(axis=1)
    d = d[np.abs(d) > 1e-9]
    agree = float((d > 0).mean()) if len(d) else 0.0
    return agree > 0.5, agree


def model_text(arrays, ids, materials, flip):
    """XMODEL_EXPORT text of one piece -> (text, material names used, vertices, bounds)"""
    tri = arrays['tri'].astype(np.int64)[ids]
    mat = arrays['tri_mat'][ids]
    used, inv = np.unique(tri, return_inverse=True)
    tri = inv.reshape(-1, 3)
    if flip:
        tri = tri[:, [0, 2, 1]]
    pos, nrm, uv, col = arrays['pos'][used], arrays['nrm'][used], arrays['uv'][used], arrays['col'][used].astype(np.float64) / 255.0
    mids = [int(m) for m in np.unique(mat)]
    local = {m: i for i, m in enumerate(mids)}
    big = len(used) > 0xFFFF
    vt = 'VERT32' if big else 'VERT'
    out = ['// Cold War world surfaces, written by the Cold War to BO3 plugin', 'MODEL', 'VERSION 6', '', *cast.RIGID, ('NUMVERTS32 %d' if big else 'NUMVERTS %d') % len(used)]
    out += ['%s %d\nOFFSET %f, %f, %f\nBONES 1\nBONE 0 1.000000\n' % (vt, i, p[0], p[1], p[2]) for i, p in enumerate(pos.tolist())]
    corner = ['%s %d\nNORMAL %f %f %f\nCOLOR %f %f %f %f\nUV 1 %f %f' % (vt, i, n[0], n[1], n[2], c[0], c[1], c[2], c[3], t[0], t[1])
              for i, (n, c, t) in enumerate(zip(nrm.tolist(), col.tolist(), uv.tolist()))]
    out.append('NUMFACES %d' % len(tri))
    order = np.argsort(mat, kind='stable')
    # (2026-12-16, Takedown: 8 minutes writing 19 million spline triangles) plain Python lists, not one numpy lookup per corner: the same text
    tri_l, mat_l = tri.tolist(), mat.tolist()
    for k in order.tolist():
        a, b, c = tri_l[k]
        lm = local[mat_l[k]]
        out.append('TRI %d %d 0 0\n%s\n%s\n%s' % (lm, lm, corner[a], corner[b], corner[c]))
    out += ['', 'NUMOBJECTS %d' % len(mids)] + ['OBJECT %d "surf_%d"' % (i, i) for i in range(len(mids))] + ['', 'NUMMATERIALS %d' % len(mids)]
    for i, m in enumerate(mids):
        out += ['MATERIAL %d "%s" "Lambert" "color"' % (i, materials[m])] + cast.MATERIAL_TAIL
    return '\n'.join(out) + '\n', [materials[m] for m in mids], len(used), (pos.min(axis=0).tolist(), pos.max(axis=0).tolist())


def direct_bin():
    """(2026-12-16) world and spline pieces written as XMODEL_BIN straight from their arrays (xmodel_bin.py: the bytes export2bin makes of the
    text, unpacked); CWBO3_DIRECT_BIN=0 writes the XMODEL_EXPORT text as before (the model step then converts it with export2bin)"""
    return os.environ.get('CWBO3_DIRECT_BIN', '').strip().lower() not in ('0', 'off', 'no')


def write_level(d, name, arrays, ids, materials, flip):
    """one piece's only level, <d>/<name>_LOD0: XMODEL_BIN + its modelinfo.json (direct_bin), else the XMODEL_EXPORT text -> (material names,
    vertices, bounds) as model_text gives them"""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    # (review 12-16) a folder written again (a resume, a part made again): the other kind of level file and its info file from an earlier run
    # would win over this one (models.chain reads <level>.modelinfo.json for either kind), so they go first
    for old in ('%s_LOD0.XMODEL_BIN' % name, '%s_LOD0.modelinfo.json' % name, '%s_LOD0.xmodel_export' % name):
        if (d / old).is_file():
            (d / old).unlink()
    if direct_bin():
        from . import xmodel_bin
        try:
            raw, mats, verts, bb, info = xmodel_bin.model_bin(arrays, ids, materials, flip)
        except xmodel_bin.NotLikeText:          # the text, so export2bin treats it as before (it refuses such a piece: left as text, said)
            pass
        else:
            xmodel_bin.write(d / ('%s_LOD0.XMODEL_BIN' % name), raw, info)
            return mats, verts, bb
    text, mats, verts, bb = model_text(arrays, ids, materials, flip)
    (d / ('%s_LOD0.xmodel_export' % name)).write_text(text, encoding='utf8', newline='\n')
    return mats, verts, bb


def write_models(arrays, info, out_root, prefix, say=print, cell=None, kind='world'):
    """The pieces as model folders under out_root -> report rows [{model, triangles, vertices, materials, bounds}]"""
    out_root = Path(out_root)
    flip, agree = winding(arrays)
    rows = []
    parts = pieces(arrays, cell)
    base = prefix[:-len('_' + kind)] if prefix.lower().endswith('_' + kind) else prefix
    trace.begin('writing %d %s pieces (model files)' % (len(parts), kind), 'world.write_models')
    skipped = []
    for k, (label, ids) in enumerate(parts):
        name = ('%s_%s_%s' % (base, kind, label)).lower()
        if all_slivers(arrays, ids):
            # (2026-12-07, mp_kgb: the linker crashed 4 times, null read at +0x3c, on mp_kgb_world_x4_y1 - ONE triangle, 0.19 units wide and
            # 1,000 long; the linker drops it as degenerate and is left with a model of no faces) a piece made only of slivers is not written
            skipped.append('%s (%d sliver triangles)' % (name, len(ids)))
            continue
        mats, verts, bb = write_level(out_root / name, name, arrays, ids, info['materials'], flip)
        rows.append(dict(model=name, triangles=int(len(ids)), vertices=int(verts), materials=mats, bounds=[[round(x, 2) for x in bb[0]], [round(x, 2) for x in bb[1]]],
                         brush_model=int(arrays['tri_bm'][ids[0]])))
        trace.item(k + 1, len(parts), name)
    trace.end()
    if skipped:
        say('   !! %d %s pieces are only sliver triangles the linker drops (a model left with no faces crashes it): not written: %s' % (
            len(skipped), kind, ', '.join(skipped[:8])))
    return rows, dict(faces_written_reversed=bool(flip), faces_agreeing_with_normals=round(agree, 4), sliver_pieces_left_out=skipped)


def all_slivers(arrays, ids, ratio=1e-3):
    """every triangle of the piece is a sliver: 2 x area / (longest edge)^2 under `ratio` (the linker's dropped one: 0.0002), or no area"""
    import numpy as np
    t = arrays['tri'][np.asarray(ids)].astype(np.int64)
    p = arrays['pos']
    a, b, c = p[t[:, 0]].astype(np.float64), p[t[:, 1]].astype(np.float64), p[t[:, 2]].astype(np.float64)
    area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    longest = np.max(np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)]), axis=0)
    return bool(np.all(area2 <= ratio * np.maximum(longest, 1e-9) ** 2))


def prefab(out, set_name, rows, bo3_name=lambda n: n, kind='world'):
    """A Radiant prefab that puts every world piece at the map origin: the world as it stands in Cold War's coordinates."""
    import uuid
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s %s" flags  expanded' % (set_name, kind), '// entity 0', '{', '"classname" "worldspawn"', '}']
    rows = [r for r in rows if not r.get('brush_model')]          # a moving brush model is stored around its own origin: its place on the map is not in the world data
    for i, r in enumerate(rows):
        name = bo3_name(r['model'])
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, set_name + '/' + kind + '/' + name)).upper()
        lines += ['// entity %d' % (i + 1), '{', 'guid "{%s}"' % guid, 'layer "000_Global/%s %s"' % (set_name, kind), '"classname" "misc_model"', '"angles" "0 0 0"',
                  '"model" "%s"' % name, '"origin" "%s"' % (' '.join('%.0f' % v for v in r['origin']) if r.get('origin') else '0 0 0'), '"static" "1"', '}']          # (2026-12-10) a spline placement of its own stands where it was placed (whole units)
    p = Path(out) / 'map_source' / '_prefabs' / set_name / ('%s_%s.map' % (set_name[:-len('_' + kind)] if set_name.lower().endswith('_' + kind) else set_name, kind))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
    return p


@trace.step('the world surfaces')
def run(o, convert, package, say=print):
    """cw_bo3.py world: the world surfaces of a map -> Black Ops 3 set + drag-and-drop package.
        live      (no --from)   the map loaded in the running game; its materials come through Greyhound's material export
        offline   --from FOLDER [--materials FOLDER ...]   world.npz + world.json written earlier (by the map toolkit, or by a live run),
                  with folders that hold the materials' text and pictures
    Everything that could not be exported is listed under 'NOT EXPORTABLE YET' in world_report.json and on the screen."""
    name = (o.set or 'cw_world_' + time.strftime('%Y%m%d_%H%M%S')).lower()
    out = Path(o.out).resolve() if o.out else Path.cwd() / name
    out.mkdir(parents=True, exist_ok=True)
    mat_roots = [str(Path(m).resolve()) for m in (o.materials or [])]
    try:
        if o.source:
            arrays, info = load(o.source)
        else:
            t_read = time.time()
            stop = heartbeat('reading the world surfaces from the game', None, say)
            try:
                arrays, info = read_live(out / '_work', say)
            finally:
                stop()
            if arrays is None:
                say('NOT EXPORTABLE: ' + info['note'])
                (out / 'world_report.json').write_text(json.dumps(dict(set=name, map=info.get('map'), not_exportable_yet=[dict(what='world surfaces', why=info['note'])]), indent=1), encoding='utf8')
                return 0
            save(arrays, info, out / 'world_source')
            t_mat = time.time()
            root, _status = export_materials_live(info['materials'], out / 'greyhound_export', say)
            mat_roots.append(str(root))
    except WorldError as e:
        say('world surfaces were not exported: %s' % e)
        return 2
    say('world of %s: %d triangles, %d vertices, %d materials (%s)' % (info.get('map') or 'the map', len(arrays['tri']), len(arrays['pos']), len(info['materials']), info.get('source')))
    models_root = out / 'world_models'
    rows, how = write_models(arrays, info, models_root, o.prefix or name, say, o.cell)
    res = convert.run([str(models_root)] + mat_roots, out / name, name, image_roots=mat_roots, world_rows=rows)
    done = {r['name'].split('/', 1)[-1]: r for r in res['report']}
    written = {r['name']: r for r in res['model_report'] if r.get('status') == 'written'}
    tri_per = np.bincount(arrays['tri_mat'], minlength=len(info['materials']))
    not_yet = []
    for i, m in enumerate(info['materials']):
        r = done.get(m.split('/', 1)[-1])
        if r is None:
            not_yet.append(dict(what='material ' + m, triangles=int(tri_per[i]), why='no material text was exported for it (its surfaces are in the models and show the default material)'))
        elif r.get('status') not in ('exact', 'approx'):
            not_yet.append(dict(what='material ' + m, triangles=int(tri_per[i]), why='no Black Ops 3 material type takes it yet (%s)' % r.get('status')))
        elif r.get('missing_images'):
            not_yet.append(dict(what='pictures of material ' + m, triangles=int(tri_per[i]), why='not exported: ' + ', '.join(r['missing_images'])))
    for r in rows:
        if r['model'] not in written:
            not_yet.append(dict(what='world piece ' + r['model'], triangles=r['triangles'], why='the model file was not written'))
    movers = [r for r in rows if r.get('brush_model')]
    if movers:
        not_yet.append(dict(what='placement of %d moving brush models (doors, panels: %s ...)' % (len(movers), ', '.join(r['model'] for r in movers[:3])),
                            triangles=sum(r['triangles'] for r in movers),
                            why='their models are exported, but each is stored around its own origin and its place on the map is not read yet: they are left out of the world prefab'))
    report = dict(set=name, map=info.get('map'), source=info.get('source'), triangles=int(len(arrays['tri'])), vertices=int(len(arrays['pos'])), materials=len(info['materials']),
                  pieces=len(rows), pieces_written=sum(1 for r in rows if r['model'] in written), cell=o.cell or CELL, faces=how, world_prefab=res.get('world_prefab'),
                  not_exportable_yet=not_yet, models=rows)
    (out / name / 'world_report.json').write_text(json.dumps(report, indent=1), encoding='utf8')
    package.build(out / name, name, out, source='the world surfaces of %s (%s)' % (info.get('map') or 'a map', info.get('source')),
                  reports=[out / name / 'material_report.json', out / name / 'world_report.json'], zip_=getattr(o, 'zip', False))
    say('world: %d pieces, %d materials -> %s' % (report['pieces_written'], res['materials'], out / (name + '_bo3_package')))
    if not_yet:
        say('NOT EXPORTABLE YET (%d, listed in world_report.json):' % len(not_yet))
        for x in sorted(not_yet, key=lambda x: -x['triangles'])[:12]:
            say('   %s (%d triangles): %s' % (x['what'], x['triangles'], x['why']))
    else:
        say('every world surface and material was exported')
    return 0 if not res['image_failures'] else 2
