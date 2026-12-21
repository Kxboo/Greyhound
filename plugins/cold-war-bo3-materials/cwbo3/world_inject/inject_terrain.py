"""PROTOTYPE (2026-12-06): put Cold War's terrain into a compiled BO3 map (.d3dbsp) as world draw surfaces, after cod2map and
before the light step / link (route B of 'REVIEW - Terrain.md'). The terrain then no longer depends on Radiant patches and their
compile limits. Nothing here compiles, lights, links or starts a game.

    python inject_terrain.py <in.d3dbsp> <out.d3dbsp> <terrain source> [<source> ...] [--material NAME[,NAME...]]
                             [--max-error UNITS] [--max-block CELLS] [--offset X Y Z] [--occluder] [--dry-run]
                             [--max-triangles N] [--replace-compiled] [--receipt FILE]

Terrain sources (terrain_sources.py): a height grid .json (+ _heights.npy, _slots.npy) as the exporter reads it from the game: the
1:1 source; a Map Kit viewer terrain .bin; or the export's TIN terrain prefab .map. --material: the material the export writes for
that grid (the translated Cold War terrain shader material, e.g. mp_nuketown_cw_terrain_terrain_grass for grid 1 and
..._terrain_m1_terrain_grass for grid 2); one for all, or one per grid, comma separated. A .map source keeps its patches' materials.

What changes (decode: research\\terrain_injection_20261206):
   0  material rows: reused when the name is there, else appended (surface type from the name, contents 1, as cod2map writes)
   9  new surfaces at the end of model 0's range: per material, Morton-ordered runs of at most 2,000 triangles (cod2map's own
      top out near 2,033), packed into vertex bases of at most 65,535 vertices; byte 5 = 2 (Umbra target, as cod2map writes
      for nonColliding patches) or 3 with --occluder
  10  vertices appended: position, normal (smooth, area weighted), white, uv = world / 8192 shifted by whole numbers per base
      (what cod2map writes for our patches), lightmap uv (patch corners for a .map source, cell parity for a grid, else 0),
      tangent (+x made perpendicular), binormal = cross(normal, tangent); winding as cod2map's (face normal away from the normal)
  11  indices inserted after model 0's (brush-model surfaces move up)
  32  model 0's surface count and bounds; brush models' first surface + K
  19/20 the last cell's tree gets the terrain as a quadtree (leaves of at most 16 surfaces) beside its old root
  64  one Umbra mesh (the surface's triangles, welded by position) + one object (id = surface, identity, flags 4/5,
      156.96855 x bounds diagonal) per new surface, inserted where cod2map puts world surfaces; recompressed as one LZ4 block

Safety: the input is never changed. <out> must not exist, unless --replace-compiled and it is byte-identical to <in> (the user copies
the compiled map to a backup and injects from the backup back onto it). Refuses when cod2map or the linker is running, when the
input already holds this terrain, and when any lump outside 0 9 10 11 19 20 32 64 would change. The written file is read back
and checked with verify_d3dbsp.py's rules before it replaces anything. A receipt (JSON) goes to work/receipts/ beside this script
(never beside a game file) unless --receipt.
Review: 'REVIEW - Terrain.md' (route B).
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from d3dbsp_draw import (Bsp, SOUP, VERT, MODEL, DRAW_LUMPS, IDENTITY, FLT_MAX, UMBRA_RATIO, Umbra, materials, models,  # noqa: E402
                         parse_cells, emit_cells, weld, mesh_blob, umbra_flags)
import terrain_sources  # noqa: E402
import verify_d3dbsp  # noqa: E402

MAX_SOUP_TRIS = 2000
MAX_BASE_VERTS = 65535
LEAF_SOUPS = 16
UV_SCALE = 8192.0          # compiled patch uv = world / 8192 (+ whole numbers), measured on mp_miami's terrain
# BO3 surface types (surface flags >> 20): the ones measured in lump 0 of our compiled maps are marked *
SURFACE_TYPES = {"bark": 1, "brick": 2, "carpet": 3, "cloth": 4, "concrete": 5, "dirt": 6, "flesh": 7, "foliage": 8, "glass": 9,
                 "grass": 10, "gravel": 11, "ice": 12, "metal": 13, "mud": 14, "paper": 15, "plaster": 16, "rock": 17, "sand": 18,
                 "snow": 19, "water": 20, "wood": 21, "asphalt": 22}          # * dirt 6, grass 10, mud 14, rock 17, sand 18, asphalt 22
BUSY = ("cod2map64.exe", "cod2map.exe", "linker_modtools.exe", "blackops3.exe", "radiant_modtools.exe")
# zm_giant (Treyarch, stock): the biggest compiled map we have, as a yardstick
GIANT = dict(surfaces=12403, triangles=940419, vertices=948101, umbra_scene_bytes=21670523)
DRAW_RECORDS_PER_VIEW = 4608          # the compat mod: BO3 drops a view's opaque draw records past this


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def busy_tools():
    try:
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace").stdout.lower()
    except OSError:
        return []
    return [t for t in BUSY if '"%s"' % t in out]


def morton(xy, lo, hi):
    q = ((xy - lo) / np.maximum(hi - lo, 1e-9) * 65535).clip(0, 65535).astype(np.uint64)

    def spread(v):
        v = (v | (v << np.uint64(8))) & np.uint64(0x00FF00FF)
        v = (v | (v << np.uint64(4))) & np.uint64(0x0F0F0F0F)
        v = (v | (v << np.uint64(2))) & np.uint64(0x33333333)
        v = (v | (v << np.uint64(1))) & np.uint64(0x55555555)
        return v
    return spread(q[:, 0]) | (spread(q[:, 1]) << np.uint64(1))


def surface_flags_for(name):
    for word, n in SURFACE_TYPES.items():
        if name.lower().endswith("_" + word):
            return n << 20, word
    return 0, None


def prepare_real(piece, offset):
    """(2026-12-13, world injection) a piece with its OWN per-vertex data (nrm, uv, col: world model files): kept as it is; the winding per
    triangle by cod2map's rule ((p1-p0) x (p2-p0) points AWAY from the vertex normals); tangent + binormal from the UVs; zero-area out"""
    pos = np.asarray(piece["pos"], np.float64) + np.asarray(offset, np.float64)
    tris = np.asarray(piece["tris"], np.int64)
    n = np.asarray(piece["nrm"], np.float64)
    n = n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    uv = np.asarray(piece["uv"], np.float64)
    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    keep = np.linalg.norm(fn, axis=1) > 1e-6
    dropped = int((~keep).sum())
    tris, fn = tris[keep], fn[keep]
    agree = (fn * n[tris].sum(axis=1)).sum(axis=1) > 0
    tris[agree] = tris[agree][:, [0, 2, 1]]
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    e1, e2 = pos[b] - pos[a], pos[c] - pos[a]
    d1, d2 = uv[b] - uv[a], uv[c] - uv[a]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(det) > 1e-12, 1.0 / np.where(np.abs(det) > 1e-12, det, 1.0), 0.0)
    T = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * r[:, None]
    B = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * r[:, None]
    tacc, bacc = np.zeros_like(pos), np.zeros_like(pos)
    for k in range(3):
        for ax in range(3):
            tacc[:, ax] += np.bincount(tris[:, k], weights=T[:, ax], minlength=len(pos))
            bacc[:, ax] += np.bincount(tris[:, k], weights=B[:, ax], minlength=len(pos))
    t = tacc - n * (n * tacc).sum(axis=1)[:, None]
    tl = np.linalg.norm(t, axis=1)
    alt = np.where(np.abs(n[:, 0:1]) < 0.9, [[1.0, 0.0, 0.0]], [[0.0, 1.0, 0.0]])
    alt = alt - n * (n * alt).sum(axis=1)[:, None]
    t = np.where(tl[:, None] > 1e-9, t / np.maximum(tl, 1e-12)[:, None], alt / np.linalg.norm(alt, axis=1)[:, None])
    bb = bacc - n * (n * bacc).sum(axis=1)[:, None] - t * (t * bacc).sum(axis=1)[:, None]
    bl = np.linalg.norm(bb, axis=1)
    bb = np.where(bl[:, None] > 1e-9, bb / np.maximum(bl, 1e-12)[:, None], np.cross(n, t))
    return dict(material=piece["material"], pos=pos, tris=tris, normal=n, tangent=t, binormal=bb,
                lmap=np.zeros((len(pos), 2), np.float32), uv=uv.astype(np.float32), color=np.asarray(piece["col"], np.uint8),
                b5=piece.get("b5"), dropped=dropped, what=piece["what"], stats=piece.get("stats", {}))


def prepare(piece, offset):
    """smooth normals, cod2map winding, tangent frame; zero-area triangles out"""
    if "nrm" in piece:
        return prepare_real(piece, offset)
    pos = np.asarray(piece["pos"], np.float64) + np.asarray(offset, np.float64)
    tris = np.asarray(piece["tris"], np.int64)
    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    area2 = np.linalg.norm(fn, axis=1)
    keep = area2 > 1e-6
    dropped = int((~keep).sum())
    tris, fn = tris[keep], fn[keep]
    up = fn[:, 2] < 0          # height fields: every face points up for the normals
    fn[up] *= -1
    tris[up] = tris[up][:, [0, 2, 1]]
    # normals: welded by position, so pieces with split vertices (TIN patches) are smooth across their seams
    key = np.ascontiguousarray(pos.astype("<f4")).view(np.dtype((np.void, 12))).ravel()
    _, grp = np.unique(key, return_inverse=True)
    grp = grp.ravel()
    acc = np.zeros((grp.max() + 1, 3))
    for k in range(3):
        g = grp[tris[:, k]]
        for c in range(3):
            acc[:, c] += np.bincount(g, weights=fn[:, c], minlength=len(acc))
    n = acc[grp]
    ln = np.linalg.norm(n, axis=1)
    n = np.where(ln[:, None] > 1e-12, n / np.maximum(ln, 1e-12)[:, None], [0.0, 0.0, 1.0])
    x = np.array([1.0, 0.0, 0.0])
    t = x[None, :] - n * n[:, :1]
    tl = np.linalg.norm(t, axis=1)
    t = np.where(tl[:, None] > 1e-6, t / np.maximum(tl, 1e-12)[:, None], np.cross([0.0, 1.0, 0.0], n))
    t /= np.linalg.norm(t, axis=1)[:, None]
    b = np.cross(n, t)
    tris = tris[:, [0, 2, 1]]          # cod2map: (p1-p0) x (p2-p0) points away from the vertex normal (measured on 7 maps)
    lmap = piece.get("lmap")
    return dict(material=piece["material"], pos=pos, tris=tris, normal=n, tangent=t, binormal=b,
                lmap=np.zeros((len(pos), 2), np.float32) if lmap is None else np.asarray(lmap, np.float32),
                dropped=dropped, what=piece["what"], stats=piece.get("stats", {}))


def build_surfaces(pieces, b5, lo, hi):
    """-> new soups (list of dicts with local indices into their base), bases (vertex arrays)"""
    soups, bases = [], []
    for pc in pieces:
        tris = pc["tris"]
        cen = pc["pos"][tris].mean(axis=1)[:, :2]
        order = np.argsort(morton(cen, lo, hi), kind="stable")
        tris = tris[order]
        runs = [tris[i:i + MAX_SOUP_TRIS] for i in range(0, len(tris), MAX_SOUP_TRIS)]
        mask = np.zeros(len(pc["pos"]), bool)
        cur, cur_n = [], 0

        def close():
            if not cur:
                return
            allv = np.unique(np.concatenate([r.ravel() for r in cur]))
            remap = np.full(len(pc["pos"]), -1, np.int64)
            remap[allv] = np.arange(len(allv))
            p = pc["pos"][allv]
            shift = np.round((p[:, :2] / UV_SCALE).mean(axis=0))
            base = dict(material=pc["material"], pos=p, normal=pc["normal"][allv], tangent=pc["tangent"][allv],
                        binormal=pc["binormal"][allv], lmap=pc["lmap"][allv],
                        uv=pc["uv"][allv] if pc.get("uv") is not None else p[:, :2] / UV_SCALE - shift,
                        color=pc["color"][allv] if pc.get("color") is not None else None)
            bases.append(base)
            for r in cur:
                q = pc["pos"][r]
                soups.append(dict(base=len(bases) - 1, material=pc["material"], local=remap[r], b5=pc.get("b5") or b5,
                                  lo=q.reshape(-1, 3).min(0), hi=q.reshape(-1, 3).max(0)))
            mask[allv] = False
        for r in runs:
            u = np.unique(r)
            new = int((~mask[u]).sum())
            if cur_n + new > MAX_BASE_VERTS:
                close()
                cur, cur_n = [], 0
                new = len(u)
            mask[u] = True
            cur.append(r)
            cur_n += new
        close()
    return soups, bases


def quadtree(first, count):
    if count <= LEAF_SOUPS:
        return [first, count, []]
    parts = 4
    step = math.ceil(count / parts)
    kids = [quadtree(first + i, min(step, count - i)) for i in range(0, count, step)]
    return [first, count, kids]


def add_empty_surface_lumps(bsp, say=print):
    """(2026-12-06, zm_nuke_b compiled without its TIN terrain prefab) a map with NO world draw surfaces: cod2map writes no lumps 9 / 10 / 11
    at all. They are added EMPTY where cod2map puts them in every compiled map that has surfaces (right after lump 8, before 19: zm_basic,
    mp_nuketown_cw, zm_miami), and only when no model (world or brush) has a surface. The terrain is then appended to them as usual.
    Returns the file with the empty lumps (the base every later check compares with)."""
    mods = models(bsp.lumps[32])
    if any(m[7] for m in mods):
        raise SystemExit("STOPPED: lumps 9 / 10 / 11 are missing but a model has surfaces: not a compiled map this prototype knows")
    if 8 not in bsp.order or 19 not in bsp.order or bsp.order.index(8) > bsp.order.index(19):
        raise SystemExit("STOPPED: lumps 9 / 10 / 11 are missing and lumps 8 / 19 are not where cod2map puts them: not a compiled map this prototype knows")
    at = bsp.order.index(8) + 1
    bsp.order[at:at] = [9, 10, 11]
    for k in (9, 10, 11):
        bsp.lumps[k] = b""
    say("!! this compiled map has NO world draw surfaces (cod2map wrote no lumps 9 / 10 / 11): they were added EMPTY after lump 8, where "
        "cod2map puts them, and the terrain goes into them", flush=True)
    return bsp.write()


def inject(raw, pieces, args, say=print):
    t0 = time.time()
    bsp = Bsp(raw)
    L = bsp.lumps
    if not any(k in L for k in (9, 10, 11)):
        raw = add_empty_surface_lumps(bsp, say)
        bsp = Bsp(raw)
        L = bsp.lumps
    for k in DRAW_LUMPS:
        if k not in L:
            raise SystemExit("STOPPED: lump %d is missing from the input: not a compiled map this prototype knows" % k)
    before = verify_d3dbsp.check(raw, umbra_sample=200)
    if before.failed:
        raise SystemExit("STOPPED: the input does not pass the decode's own checks: %s" % before.failed[:3])
    old_soups = np.frombuffer(L[9], SOUP)
    old_verts_n = len(L[10]) // 68
    mods = models(L[32])
    n0 = mods[0][7]
    if mods[0][6] != 0:
        raise SystemExit("STOPPED: model 0 does not start at surface 0")
    prepared = [prepare(pc, args.offset) for pc in pieces]
    allp = np.concatenate([p["pos"] for p in prepared])
    lo, hi = allp[:, :2].min(0), allp[:, :2].max(0)
    b5 = 3 if args.occluder else 2
    soups, bases = build_surfaces(prepared, b5, lo, hi)
    K = len(soups)
    if n0 + K > 65535:
        raise SystemExit("STOPPED: model 0 would have %d surfaces, over the u16 limit 65,535" % (n0 + K))
    # ---- lump 0
    mat_bytes = bytearray(L[0])
    rows = materials(L[0])
    index_of, mat_report = {}, []
    for name in dict.fromkeys(s["material"] for s in soups):
        enc = name.encode("ascii")
        if not enc or len(enc) >= 64:
            raise SystemExit("STOPPED: material name %r cannot be a lump 0 row" % name)
        hit = next((i for i, r in enumerate(rows) if r[0] == name), None)
        if hit is None:
            flags, word = surface_flags_for(name)
            hit = len(mat_bytes) // 72
            mat_bytes += enc.ljust(64, b"\0") + np.array([flags, 1], "<u4").tobytes()
            mat_report.append(dict(name=name, row=hit, added=True, surface_flags=hex(flags), surface_type=word, contents="0x1"))
        else:
            mat_report.append(dict(name=name, row=hit, added=False, surface_flags=hex(rows[hit][1]), contents=hex(rows[hit][2])))
        index_of[name] = hit
    if len(mat_bytes) // 72 > 65535:
        raise SystemExit("STOPPED: more than 65,535 material rows")
    # ---- lump 10 (bases appended)
    vblocks, base_first = [], []
    at = old_verts_n
    for bs in bases:
        v = np.zeros(len(bs["pos"]), VERT)
        v["xyz"] = bs["pos"]
        v["normal"] = bs["normal"]
        v["color"] = 255 if bs.get("color") is None else bs["color"]
        v["uv"] = bs["uv"]
        v["lmap"] = bs["lmap"]
        v["tangent"] = bs["tangent"]
        v["binormal"] = bs["binormal"]
        base_first.append(at)
        at += len(v)
        vblocks.append(v)
    new_vert_bytes = b"".join(v.tobytes() for v in vblocks)
    probe = new_vert_bytes[:68 * 16]
    if probe and probe in L[10]:
        raise SystemExit("STOPPED: this compiled map is already injected (the first new vertices are in lump 10 already). Compile again for a clean map (or put back the copy of the compiled map made beside it: <map>.d3dbsp.before_world_inject).")
    # ---- soup order: Morton of the surface centres, so each tree node is one area
    cen = np.array([(s["lo"][:2] + s["hi"][:2]) / 2 for s in soups])
    sorder = np.argsort(morton(cen, lo, hi), kind="stable")
    soups = [soups[i] for i in sorder]
    p_index = int(old_soups["first_index"][n0]) if len(old_soups) > n0 else len(L[11]) // 2
    if p_index != int(old_soups["index_count"][:n0].astype(np.int64).sum()):
        raise SystemExit("STOPPED: model 0's indices do not end where the brush models' begin")
    new_rec = np.zeros(K, SOUP)
    idx_parts = []
    cursor = p_index
    for i, s in enumerate(soups):
        r = new_rec[i]
        r["material"] = index_of[s["material"]]
        r["b2"], r["b3"], r["b4"], r["b5"] = 64, 0, 1, s["b5"]
        r["first_vertex"] = base_first[s["base"]]
        r["vertex_count"] = len(bases[s["base"]]["pos"])
        r["index_count"] = s["local"].size
        r["first_index"] = cursor
        cursor += s["local"].size
        idx_parts.append(s["local"].astype("<u2").ravel())
    added_idx = cursor - p_index
    brush = old_soups[n0:].copy()
    brush["first_index"] += added_idx
    L9 = L[9][:n0 * 28] + new_rec.tobytes() + brush.tobytes()
    L11 = L[11][:p_index * 2] + b"".join(x.tobytes() for x in idx_parts) + L[11][p_index * 2:]
    L10 = L[10] + new_vert_bytes
    # ---- lump 32
    m = [list(r) for r in mods]
    zlo, zhi = allp.min(0), allp.max(0)
    m[0][:3] = [min(m[0][a], math.floor(float(zlo[a])) - 1) for a in range(3)]
    m[0][3:6] = [max(m[0][3 + a], math.ceil(float(zhi[a])) + 1) for a in range(3)]
    m[0][7] = n0 + K
    for r in m[1:]:
        if r[6] < n0:
            raise SystemExit("STOPPED: a brush model starts inside model 0's surfaces")
        r[6] += K
        if r[6] > 65535:
            raise SystemExit("STOPPED: a brush model's first surface would pass 65,535")
    L32 = b"".join(MODEL.pack(*r) for r in m)
    # ---- lumps 19 / 20
    cells, seen = parse_cells(L[19], L[20])
    # the new surfaces join the cell whose range ends at model 0's last surface (the largest one on a tie). (2026-12-21) not "the cell
    # that starts last": on mp_hijacked_rm both cells start at surface 0 and that picked the EMPTY one
    last = max(range(len(cells)), key=lambda i: (cells[i]["root"][0] + cells[i]["root"][1], cells[i]["root"][1]))
    old_root = cells[last]["root"]
    if old_root[0] + old_root[1] != n0:
        raise SystemExit("STOPPED: the last cell does not end at model 0's last surface")
    sub = quadtree(n0, K)
    if old_root[2] and len(old_root[2]) < 8:          # room beside the old root's children (cod2map writes up to 9)
        new_root = [old_root[0], old_root[1] + K, old_root[2] + [sub]]
        tree_how = "terrain subtree added as child %d of the last cell's root" % len(old_root[2])
    else:
        new_root = [old_root[0], old_root[1] + K, [old_root, sub]]
        tree_how = "the last cell's root wrapped: new root over (old root, terrain subtree)"
    cells[last]["root"] = new_root
    L19, L20, roots = emit_cells(cells)
    # ---- lump 64
    u = Umbra(L[64])
    ids = [o[0] for o in u.objects[:n0]]
    if ids != list(range(n0)) or any(o[1] != o[0] for o in u.objects[:n0]):
        raise SystemExit("STOPPED: lump 64's first objects are not the world surfaces 0..%d with their own meshes" % (n0 - 1))
    old_meshes = u.mesh_blobs()
    new_meshes, new_objects = [], []
    for i, s in enumerate(soups):
        bs = bases[s["base"]]
        wv, wt = weld(bs["pos"][s["local"]].reshape(-1, 3).astype("<f4"))
        new_meshes.append(mesh_blob(wv, wt))
        diag = float(np.linalg.norm(wv.max(0).astype(np.float64) - wv.min(0).astype(np.float64)))
        new_objects.append((n0 + i, n0 + i) + IDENTITY + (umbra_flags(s["b5"]), 0, 1, 0, float(np.float32(UMBRA_RATIO * diag)),
                                                          FLT_MAX, FLT_MAX, FLT_MAX, -FLT_MAX, -FLT_MAX, -FLT_MAX))
    objs = [o[:1] + ((o[1] + K) if o[1] >= n0 else o[1],) + o[2:] for o in u.objects]
    L64, usize = u.build(old_meshes[:n0] + new_meshes + old_meshes[n0:], objs[:n0] + new_objects + objs[n0:])
    # ---- assemble, check, report
    before_lumps = dict(L)
    bsp.lumps.update({0: bytes(mat_bytes), 9: L9, 10: L10, 11: L11, 19: L19, 20: L20, 32: L32, 64: L64})
    changed = sorted(k for k in bsp.lumps if before_lumps.get(k) != bsp.lumps[k])
    if not set(changed) <= DRAW_LUMPS:
        raise SystemExit("STOPPED: a lump outside 0 9 10 11 19 20 32 64 would change: %s" % changed)
    out = bsp.write()
    rep = verify_d3dbsp.check(out, umbra_sample=200)
    verify_d3dbsp.compare(out, raw, rep)
    tris_total = sum(len(p["tris"]) for p in prepared)
    report = dict(
        seconds=round(time.time() - t0, 1),
        pieces=[dict(material=p["material"], what=p["what"], triangles=int(len(p["tris"])), vertices=int(len(p["pos"])),
                     zero_area_left_out=p["dropped"], stats=p["stats"]) for p in prepared],
        materials=mat_report,
        added=dict(surfaces=K, vertex_bases=len(bases), vertices=int(sum(len(b["pos"]) for b in bases)), triangles=int(tris_total),
                   indices=int(added_idx), umbra_meshes=K, umbra_objects=K),
        surface_sizes=dict(triangles_max=int(max(s["local"].shape[0] for s in soups)), triangles_median=float(np.median([s["local"].shape[0] for s in soups])),
                           base_vertices_max=int(max(len(b["pos"]) for b in bases))),
        umbra_flags=dict(byte5=b5, object_flags=umbra_flags(b5), meaning="target + occluder" if b5 == 3 else "target only (as cod2map writes nonColliding patches)"),
        tree=dict(how=tree_how, cell=last, cells=len(cells), records_before=len(seen), records_after=len(L19) // 12),
        lumps_changed=changed,
        sizes_bytes={str(k): [len(before_lumps[k]), len(bsp.lumps[k])] for k in sorted(DRAW_LUMPS)},
        file_bytes=[len(raw), len(out)],
        umbra_scene_bytes=dict(before=[u.compressed, u.declared], after=[len(L64), usize]),
        totals_after=dict(surfaces=len(L9) // 28, world_surfaces=n0 + K, vertices=len(L10) // 68, triangles=len(L11) // 6),
        limits={
            "world surfaces (u16 in lump 32) <= 65,535": n0 + K,
            "vertices per base (u16) <= 65,535": int(max(len(b["pos"]) for b in bases)),
            "indices per surface (u16) <= 65,535": int(max(s["local"].size for s in soups)),
            "material rows <= 65,535": len(mat_bytes) // 72,
            "zm_giant (stock) for scale: %d surfaces, %d triangles, %d vertices, Umbra scene %d bytes" % (
                GIANT["surfaces"], GIANT["triangles"], GIANT["vertices"], GIANT["umbra_scene_bytes"]):
                [len(L9) // 28, len(L11) // 6, len(L10) // 68, usize],
            "draw records a view can hold (compat mod: %d opaque); terrain surfaces if all were in view" % DRAW_RECORDS_PER_VIEW: K,
        },
        checks=dict(passed=len(rep.rows) - len(rep.failed), failed=[list(r) for r in rep.failed]),
    )
    return out, report, rep


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("sources", type=Path, nargs="+")
    ap.add_argument("--material", default="", help="material per grid, comma separated (one = all grids)")
    ap.add_argument("--max-error", type=float, default=0.0, help="height-grid source: merge flat blocks within this many units (0 = every sample)")
    ap.add_argument("--max-block", type=int, default=64, help="height-grid source: largest merged block, in cells (power of two)")
    ap.add_argument("--rect", type=float, nargs=4, metavar=("X0", "Y0", "X1", "Y1"), help="height-grid source: the play area + margin; blocks touching it keep --max-error, farther out the error grows to --far-error (the same rule as terrain_collision.py)")
    ap.add_argument("--far-error", type=float, default=None, help="height-grid source with --rect: allowed error far from it (32 = the TIN prefab's far value)")
    ap.add_argument("--ramp", type=float, default=4096.0, help="units from --rect over which the error grows to --far-error")
    ap.add_argument("--offset", type=float, nargs=3, default=(0.0, 0.0, 0.0), help="BO3 = Cold War + offset (the prefab origin)")
    ap.add_argument("--occluder", action="store_true", help="also make the terrain an Umbra occluder (byte 5 = 3)")
    ap.add_argument("--max-triangles", type=int, default=1_500_000,
                    help="stop when the map would draw more triangles than this (default 1,500,000; zm_giant draws 940,419; 0 = no limit)")
    ap.add_argument("--dry-run", action="store_true", help="build and check everything, write nothing")
    ap.add_argument("--replace-compiled", action="store_true", help="<output> may exist if it is byte-identical to <input> (its backup)")
    ap.add_argument("--receipt", type=Path, help="where the JSON receipt goes (default: work/receipts/ beside this script)")
    args = ap.parse_args()
    t0 = time.time()
    if args.input.resolve() == args.output.resolve():
        raise SystemExit("STOPPED: <output> must not be <input>: inject from a backup copy")
    raw = args.input.read_bytes()
    if args.output.exists() and not args.dry_run:
        if not args.replace_compiled:
            raise SystemExit("STOPPED: %s exists. Give a new path, or --replace-compiled when it is the compiled map and <input> its byte-identical backup" % args.output)
        if sha256(args.output.read_bytes()) != sha256(raw):
            raise SystemExit("STOPPED: %s is not byte-identical to %s: it is not the map this backup was taken from (a new compile? "
                             "an earlier injection?). Nothing written." % (args.output, args.input))
    if not args.dry_run:
        busy = busy_tools()
        if busy:
            raise SystemExit("STOPPED: %s is running: wait until it has finished" % ", ".join(busy))
    mats = [m.strip() for m in args.material.split(",") if m.strip()]
    print("reading the terrain source(s)...", flush=True)
    pieces = terrain_sources.load(args.sources, mats, args.max_error, args.max_block, rect=args.rect, far_error=args.far_error, ramp=args.ramp)
    print("injecting into %s (%s bytes)..." % (args.input.name, format(len(raw), ",")), flush=True)
    out, report, rep = inject(raw, pieces, args)
    for m in report["materials"]:
        if m["added"]:
            print("!! material %s is NOT in this map's lump 0: a row was added for it. It must exist as a material asset (its GDT installed), "
                  "or the link fails or draws the default material. Terrain materials this map has: %s" % (
                      m["name"], ", ".join(r[0] for r in materials(Bsp(raw).lumps[0]) if "terrain" in r[0].lower()) or "none"), flush=True)
    after = report["totals_after"]["triangles"]
    if args.max_triangles and after > args.max_triangles:
        raise SystemExit("STOPPED: the map would draw %s triangles, over --max-triangles %s (zm_giant, the biggest stock map we have, "
                         "draws %s). Use --max-error (1.5 is the compat mod's value) or raise --max-triangles. Nothing written."
                         % (format(after, ","), format(args.max_triangles, ","), format(GIANT["triangles"], ",")))
    report.update(input=str(args.input), input_sha256=sha256(raw), output=str(args.output), sources=[str(s) for s in args.sources],
                  offset=list(args.offset), dry_run=args.dry_run, linked=False, seen_in_game=False,
                  started=time.strftime("%Y-%m-%d %I:%M:%S %p"))
    if rep.failed:
        for r in rep.failed:
            print("  FAIL  %s  [%s]" % (r[1], r[2]))
        raise SystemExit("STOPPED: the injected map does not pass the checks above. Nothing written.")
    report["output_sha256"] = sha256(out)
    if not args.dry_run:
        tmp = args.output.with_name(args.output.name + ".terrain.tmp")
        with open(tmp, "xb") as f:
            f.write(out)
            f.flush()
            os.fsync(f.fileno())
        if args.output.exists() and sha256(args.output.read_bytes()) != sha256(raw):
            tmp.unlink()
            raise SystemExit("STOPPED: %s changed while injecting. Nothing written." % args.output)
        os.replace(tmp, args.output)
        if sha256(args.output.read_bytes()) != report["output_sha256"]:
            raise SystemExit("!! %s does not read back as written" % args.output)
    report["seconds_total"] = round(time.time() - t0, 1)
    receipt = args.receipt or (HERE / "work" / "receipts" / ("%s_%s.terrain_injection.json" % (args.input.stem, time.strftime("%Y%m%d_%H%M%S"))))
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(report, indent=1, default=str), encoding="utf8")
    a = report["added"]
    print("added %d world surfaces (%d vertex bases): %s triangles, %s vertices; %s -> %s bytes; %d checks passed; %.1f s" % (
        a["surfaces"], a["vertex_bases"], format(a["triangles"], ","), format(a["vertices"], ","), format(len(raw), ","),
        format(len(out), ","), report["checks"]["passed"], report["seconds_total"]))
    print(("DRY RUN: nothing written. " if args.dry_run else "written: %s. " % args.output) + "receipt: %s" % receipt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
