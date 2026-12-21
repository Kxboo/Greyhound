"""Re-reads a compiled BO3 map (.d3dbsp) and checks every rule the 2026-12-06 decode found for its draw surfaces, culling tree,
models and Umbra scene. Read only. Run it on the original and on an injected copy: both must pass.

    python verify_d3dbsp.py <file.d3dbsp> [--base <original.d3dbsp>] [--json out.json]

--base also compares an injected file with the map it was made from: every lump outside 0 9 10 11 19 20 32 64 byte-identical,
the old records kept (prefixes), the brush models' surfaces shifted, the collision lumps untouched.

HARD checks (FAIL = exit 1) are the rules seen on every map so far; NOTE lines are facts that are reported, not judged.
Review: 'REVIEW - Terrain.md' (route B).
"""
import argparse
import json
import struct
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from d3dbsp_draw import (Bsp, SOUP, VERT, TREE, MODEL, DRAW_LUMPS, COLLISION_LUMPS, IDENTITY, Umbra, materials, models,  # noqa: E402
                         parse_cells, emit_cells, leaves_of, tree_problems, tree_depth, weld, umbra_flags)

# where the collision injector lives (CWBO3_COLLISION_CORE overrides): the plug-in's own collision_injector folder, two levels up from
# cwbo3\world_inject; in a package (installer\inject_world) it is not there and the check is only noted. Only imported, never changed.
COLLISION_CORE_DEFAULT = str(Path(__file__).resolve().parents[2] / "collision_injector")


class Report:
    def __init__(self):
        self.rows, self.facts = [], {}

    def check(self, name, ok, detail=""):
        self.rows.append(("PASS" if ok else "FAIL", name, str(detail)))
        return ok

    def note(self, name, value):
        self.facts[name] = value

    @property
    def failed(self):
        return [r for r in self.rows if r[0] == "FAIL"]


def soup_bounds(soups, verts, idx):
    """per soup (min, max) of the positions its triangles use"""
    fi = soups["first_index"].astype(np.int64)
    ic = soups["index_count"].astype(np.int64)
    fv = soups["first_vertex"].astype(np.int64)
    lo = np.zeros((len(soups), 3), np.float32)
    hi = np.zeros((len(soups), 3), np.float32)
    if not len(idx):
        return lo, hi
    owner = np.repeat(np.arange(len(soups)), ic)
    order = np.argsort(fi, kind="stable")
    gi = np.concatenate([np.arange(fi[s], fi[s] + ic[s]) for s in order]) if len(order) else np.zeros(0, np.int64)
    own = np.repeat(order, ic[order])
    p = verts["xyz"][idx[gi].astype(np.int64) + fv[own]]
    starts = np.concatenate([[0], np.cumsum(ic[order])[:-1]])
    nz = ic[order] > 0
    lo[order[nz]] = np.minimum.reduceat(p, starts[nz], axis=0)
    hi[order[nz]] = np.maximum.reduceat(p, starts[nz], axis=0)
    del owner
    return lo, hi


def check(data, rep=None, umbra_sample=None):
    """data: bytes of a .d3dbsp -> Report"""
    rep = rep or Report()
    bsp = Bsp(data)
    rep.check("IBSP 95, lump directory valid, no trailing bytes", True)
    rep.check("writes back byte-identical (the reader / writer round trip)", bsp.write() == data)
    L = bsp.lumps
    for k, size in ((0, 72), (9, 28), (10, 68), (11, 2), (19, 12), (20, 300), (32, 44)):
        rep.check("lump %d is whole %d-byte records" % (k, size), k in L and len(L[k]) % size == 0, "%d bytes" % len(L.get(k, b"")))
    mats = materials(L[0])
    soups = np.frombuffer(L[9], SOUP)
    verts = np.frombuffer(L[10], VERT)
    idx = np.frombuffer(L[11], "<u2")
    mods = models(L[32])
    n0_first, n0 = mods[0][6], mods[0][7]
    rep.note("materials", len(mats))
    rep.note("draw surfaces (lump 9)", len(soups))
    rep.note("world surfaces (model 0)", n0)
    rep.note("draw vertices (lump 10)", len(verts))
    rep.note("draw triangles (lump 11)", len(idx) // 3)
    rep.note("models", len(mods))
    fi = soups["first_index"].astype(np.int64)
    ic = soups["index_count"].astype(np.int64)
    fv = soups["first_vertex"].astype(np.int64)
    vc = soups["vertex_count"].astype(np.int64)
    # lump 9 / 11
    rep.check("every surface's material is in lump 0", len(soups) == 0 or int(soups["material"].max()) < len(mats))
    rep.check("index counts are whole triangles", bool(np.all(ic % 3 == 0)))
    tiles = len(soups) == 0 or (fi[0] == 0 and bool(np.all(fi[1:] == fi[:-1] + ic[:-1])) and int(fi[-1] + ic[-1]) == len(idx))
    rep.check("index ranges tile lump 11 in surface order", tiles)
    # lump 10: vertex bases (soups sharing a first vertex share its whole vertex count)
    bases = {}
    same = True
    for a, b in zip(fv.tolist(), vc.tolist()):
        if bases.setdefault(a, b) != b:
            same = False
    rep.check("surfaces sharing a vertex base give the same vertex count", same)
    ext = sorted(bases.items())
    vt = not ext or (ext[0][0] == 0 and all(ext[j + 1][0] == ext[j][0] + ext[j][1] for j in range(len(ext) - 1))
                     and ext[-1][0] + ext[-1][1] == len(verts))
    rep.check("vertex bases tile lump 10", vt, "%d bases" % len(ext))
    rep.check("vertex bases hold at most 65,535 vertices", not ext or max(b for _, b in ext) <= 65535,
              "largest %d" % (max(b for _, b in ext) if ext else 0))
    bm = {}
    for a, m in zip(fv.tolist(), soups["material"].tolist()):
        bm.setdefault(a, set()).add(m)
    rep.check("one material per vertex base", all(len(s) == 1 for s in bm.values()))
    bad = 0
    if len(soups):
        owner = np.repeat(np.arange(len(soups)), ic)
        bad = int(np.unique(owner[idx[:int(ic.sum())].astype(np.int64) >= vc[owner]]).size)
    rep.check("every index is inside its surface's vertex base", bad == 0, "%d surfaces out of range" % bad)
    for f, want in (("b2", 64), ("b3", 0), ("b4", 1), ("w6", 0), ("d12", 0)):
        vals = sorted(set(soups[f].tolist()))
        rep.check("surface field %s = %d (as on every map seen)" % (f, want), vals in ([], [want]), vals[:6])
    rep.note("surface field d8 values (0 on our maps; zm_giant's decals 1..517: decal sorting)", sorted(set(soups["d8"].tolist()))[:8])
    rep.note("surface Umbra flags (byte 5) counts", {str(k): int(v) for k, v in zip(*np.unique(soups["b5"], return_counts=True))})
    rep.note("largest surface: indices", int(ic.max()) if len(ic) else 0)
    # vertices
    rep.check("vertex fields finite", bool(np.isfinite(verts["xyz"]).all() and np.isfinite(verts["normal"]).all()
                                           and np.isfinite(verts["uv"]).all() and np.isfinite(verts["tangent"]).all()))
    nl = np.linalg.norm(verts["normal"], axis=1)
    rep.check("normals are unit length", len(nl) == 0 or float(np.abs(nl - 1).max()) < 1e-3, "worst %.5f" % (float(np.abs(nl - 1).max()) if len(nl) else 0))
    if len(verts):
        d = np.abs(np.einsum("ij,ij->i", verts["normal"], verts["tangent"]))
        rep.note("tangent . normal, 99th percentile", float(np.percentile(d, 99)))
        bn = np.einsum("ij,ij->i", np.cross(verts["normal"], verts["tangent"]), verts["binormal"])
        rep.note("binormal = cross(normal, tangent) share", float((bn > 0.99).mean()))
        rep.note("white vertex colour share", float((verts["color"].view("<u4").ravel() == 0xFFFFFFFF).mean()))
    # winding: cod2map's face normal (p1-p0)x(p2-p0) points AWAY from the vertex normal
    if len(soups):
        own = np.repeat(np.arange(len(soups)), ic)[::3][::max(1, len(idx) // 3 // 200000)]
        tri0 = np.arange(0, len(idx), 3)[::max(1, len(idx) // 3 // 200000)]
        g = idx[tri0[:, None] + np.arange(3)[None, :]].astype(np.int64) + fv[own][:, None]
        p = verts["xyz"][g].astype(np.float64)
        fn = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        ln = np.linalg.norm(fn, axis=1)
        ok = ln > 1e-6
        dots = np.einsum("ij,ij->i", fn[ok] / ln[ok, None], verts["normal"][g[ok, 0]])
        rep.note("winding: median dot(face normal, vertex normal) (cod2map: about -1)", float(np.median(dots)) if len(dots) else None)
        rep.note("winding: share of triangles facing like cod2map's", float((dots < 0).mean()) if len(dots) else None)
    # models
    rep.check("model 0 = the world, from surface 0", n0_first == 0 and n0 <= len(soups), (n0_first, n0))
    rep.check("model 0 surface count fits u16", n0 <= 65535)
    br = [(m[6], m[7]) for m in mods[1:]]
    rep.check("brush models' surfaces lie after model 0's", all(f >= n0 and f + c <= len(soups) for f, c in br),
              "first surfaces %s" % sorted(set(f for f, _ in br))[:6])
    covered = np.zeros(len(soups), np.int32)
    for f, c in [(0, n0)] + br:
        covered[f:f + c] += 1
    rep.check("no surface in two models", bool((covered <= 1).all()))
    rep.note("surfaces of brush models", int(sum(c for _, c in br)))
    lo, hi = soup_bounds(soups[:n0], verts, idx)
    if n0:
        m0lo, m0hi = np.array(mods[0][:3]), np.array(mods[0][3:6])
        inside = bool(np.all(lo.min(0) >= m0lo - 1) and np.all(hi.max(0) <= m0hi + 1))
        rep.check("model 0 bounds hold every world surface", inside, "surfaces %s..%s, model %s..%s" % (
            lo.min(0).round(1).tolist(), hi.max(0).round(1).tolist(), m0lo.tolist(), m0hi.tolist()))
    # trees + cells
    try:
        cells, seen = parse_cells(L[19], L[20])
        rep.check("every tree record belongs to exactly one cell tree", all(s == 1 for s in seen), "%d records" % len(seen))
        l19, l20, _ = emit_cells(cells)
        rep.check("trees + cells write back byte-identical (depth-first blocks)", l19 == L[19] and l20 == L[20])
        probs = [p for c in cells for p in tree_problems(c["root"])]
        rep.check("tree children split their parent's range in order", not probs, probs[:3])
        rng = sorted((c["root"][0], c["root"][1]) for c in cells)
        tile = rng and rng[0][0] == 0 and all(rng[j + 1][0] == rng[j][0] + rng[j][1] for j in range(len(rng) - 1)) and rng[-1][0] + rng[-1][1] == n0
        rep.check("cells tile model 0's surfaces", bool(tile), rng[:4])
        lv = sorted(x for c in cells for x in leaves_of(c["root"]))
        lt = lv and lv[0][0] == 0 and all(lv[j + 1][0] == lv[j][0] + lv[j][1] for j in range(len(lv) - 1)) and lv[-1][0] + lv[-1][1] == n0
        rep.check("tree leaves tile model 0's surfaces", bool(lt), "%d leaves" % len(lv))
        rep.note("cells", len(cells))
        rep.note("tree records / max depth / max children / largest leaf", [len(seen), max(tree_depth(c["root"]) for c in cells),
                 max((len(n[2]) for n in _walk([c["root"] for c in cells])), default=0), max((c for _, c in lv), default=0)])
    except (ValueError, IndexError, RecursionError) as e:
        rep.check("trees + cells readable", False, e)
    # lump 64
    try:
        u = Umbra(L[64])
        rep.check("lump 64: one LZ4 block decompresses to its declared size, scene size field right", True,
                  "%d -> %d bytes" % (u.compressed, u.declared))
        rep.note("Umbra scene: compressed / uncompressed bytes", [u.compressed, u.declared])
        rep.note("Umbra scene: version, meshes, objects", [u.version, len(u.meshes), len(u.objects)])
        rep.check("lump 64: scene version 15", u.version == 15, u.version)
        surf = [o for o in u.objects if o[0] < 0x10000]
        rep.check("lump 64: world-surface objects are ids 0..model-0 count-1, in order, first", [o[0] for o in surf] == list(range(n0))
                  and [o[0] for o in u.objects[:n0]] == list(range(n0)), "%d objects, model 0 has %d" % (len(surf), n0))
        rep.check("lump 64: world-surface object k uses mesh k", all(o[1] == o[0] for o in surf))
        rep.check("lump 64: world-surface objects have the identity transform", all(tuple(o[2:14]) == IDENTITY for o in surf))
        fl = [o for o in surf if o[14] != umbra_flags(int(soups["b5"][o[0]]))]
        rep.check("lump 64: object flags = surface byte 5 (4 target, 1 occluder)", not fl, "%d differ" % len(fl))
        f3 = {}
        for o in surf:
            f3[str(tuple(o[15:18]))] = f3.get(str(tuple(o[15:18])), 0) + 1
        rep.note("lump 64: world-surface object fields after the flags (0, 1, 0 on our maps; zm_giant has 56 with 0, 2, 0)", f3)
        rep.check("lump 64: every object's mesh exists", all(o[1] < len(u.meshes) for o in u.objects))
        diag = np.linalg.norm(hi - lo, axis=1).astype(np.float64)
        ratios = np.array([o[18] / diag[o[0]] for o in surf if diag[o[0]] > 1e-3])
        rep.check("lump 64: object float = 156.96855 x surface bounds diagonal", len(ratios) == 0 or (ratios.min() > 156.9684 and ratios.max() < 156.9687),
                  "%.5f..%.5f" % (ratios.min(), ratios.max()) if len(ratios) else "")
        pick = range(n0) if umbra_sample is None else sorted(set(np.linspace(0, n0 - 1, min(n0, umbra_sample)).astype(int).tolist()) | set(range(max(0, n0 - 400), n0)))
        miss = 0
        for k in pick:
            s = soups[k]
            g = idx[int(s["first_index"]):int(s["first_index"]) + int(s["index_count"])].astype(np.int64) + int(s["first_vertex"])
            wv, wt = weld(verts["xyz"][g])
            mv, mt = u.mesh(k)
            if not (len(wv) == len(mv) and np.array_equal(wv, mv) and np.array_equal(wt, mt)):
                miss += 1
        rep.check("lump 64: mesh k = surface k's triangles, welded by position (checked %d)" % len(pick), miss == 0, "%d differ" % miss)
        rep.note("lump 64: meshes after the world surfaces (decal box, occluders)", len(u.meshes) - n0)
        rep.note("lump 64: objects that are not world surfaces", len(u.objects) - len(surf))
        rep.note("lump 64: bytes after the objects (tag %s)" % (struct.unpack_from("<I", u.rest)[0] if len(u.rest) >= 4 else None), len(u.rest))
    except (ValueError, struct.error) as e:
        rep.check("lump 64 readable", False, e)
    return rep


def _walk(nodes):
    for n in nodes:
        yield n
        yield from _walk(n[2])


def compare(new, old, rep):
    """an injected file against the map it was made from"""
    a, b = Bsp(new), Bsp(old)
    other = sorted(k for k in set(a.lumps) | set(b.lumps) if k not in DRAW_LUMPS and a.lumps.get(k) != b.lumps.get(k))
    rep.check("BASE: every lump outside 0 9 10 11 19 20 32 64 unchanged", not other, other)
    rep.check("BASE: lump order kept", a.order[:len(b.order)] == b.order)
    coll = sorted(k for k in COLLISION_LUMPS - {0, 32} if a.lumps.get(k) != b.lumps.get(k))
    rep.check("BASE: collision lumps 16 22 23 26 27 28 30 31 unchanged", not coll, coll)
    rep.check("BASE: old material rows kept (lump 0 prefix)", a.lumps[0][:len(b.lumps[0])] == b.lumps[0],
              "+%d rows" % ((len(a.lumps[0]) - len(b.lumps[0])) // 72))
    ma, mb = models(a.lumps[32]), models(b.lumps[32])
    n0, k = mb[0][7], ma[0][7] - mb[0][7]
    sa, sb = np.frombuffer(a.lumps[9], SOUP), np.frombuffer(b.lumps[9], SOUP)
    rep.check("BASE: old world surfaces unchanged", a.lumps[9][:n0 * 28] == b.lumps[9][:n0 * 28])
    old_br, new_br = sb[n0:].copy(), sa[n0 + k:].copy()
    p = int(sb["first_index"][n0]) if len(sb) > n0 else len(b.lumps[11]) // 2
    added_idx = (len(a.lumps[11]) - len(b.lumps[11])) // 2
    if len(old_br):
        old_br["first_index"] += added_idx
    rep.check("BASE: brush-model surfaces kept, first index shifted by the added indices", old_br.tobytes() == new_br.tobytes(), "%d surfaces" % len(old_br))
    rep.check("BASE: old indices kept (lump 11 before and after the insert)", a.lumps[11][:p * 2] == b.lumps[11][:p * 2]
              and a.lumps[11][(p + added_idx) * 2:] == b.lumps[11][p * 2:])
    rep.check("BASE: old vertices kept (lump 10 prefix)", a.lumps[10][:len(b.lumps[10])] == b.lumps[10])
    rows_ok = all(r_a[:6] == r_b[:6] and r_a[6] == r_b[6] + k and r_a[7:] == r_b[7:] for r_a, r_b in zip(ma[1:], mb[1:]))
    rep.check("BASE: brush models only shifted by the added surfaces", len(ma) == len(mb) and rows_ok, "+%d surfaces" % k)
    rep.check("BASE: model 0's collision fields unchanged", ma[0][8:] == mb[0][8:])
    ua, ub = Umbra(a.lumps[64]), Umbra(b.lumps[64])
    same_old = all(ua.blob[x0:x1] == ub.blob[y0:y1] for (x0, x1, _, _), (y0, y1, _, _) in zip(ua.meshes[:n0], ub.meshes[:n0]))
    tail_ok = all(ua.blob[x0:x1] == ub.blob[y0:y1] for (x0, x1, _, _), (y0, y1, _, _) in zip(ua.meshes[n0 + k:], ub.meshes[n0:]))
    rep.check("BASE: Umbra meshes of the old surfaces and the extra meshes kept", same_old and tail_ok and len(ua.meshes) == len(ub.meshes) + k)
    shifted = [o[:1] + ((o[1] + k) if o[1] >= n0 else o[1],) + o[2:] for o in ub.objects]
    rep.check("BASE: old Umbra objects kept (mesh refs past the world shifted)", ua.objects[:n0] == shifted[:n0] and ua.objects[n0 + k:] == shifted[n0:])
    rep.check("BASE: Umbra header and the bytes after the objects kept", ua.head == ub.head and ua.rest == ub.rest and ua.scene_head == ub.scene_head)
    rep.note("BASE: added world surfaces / vertices / triangles / material rows", [k, (len(a.lumps[10]) - len(b.lumps[10])) // 68,
             added_idx // 3, (len(a.lumps[0]) - len(b.lumps[0])) // 72])
    return rep


def collision_check(data, rep):
    """the collision injector's own validator, when its file is found (read only)"""
    import os
    core = Path(os.environ.get("CWBO3_COLLISION_CORE") or COLLISION_CORE_DEFAULT)
    if not (core / "collision_core.py").is_file():
        rep.note("collision_core.validate_collision", "not run: collision_core.py not found (set CWBO3_COLLISION_CORE)")
        return
    sys.path.insert(0, str(core))
    sys.dont_write_bytecode = True          # nothing is written into the plugin folder, not even a .pyc
    try:
        import collision_core
        stats = collision_core.validate_collision(collision_core.Bsp(data))
        rep.check("collision injector's validate_collision passes", True, stats)
    except Exception as e:          # noqa: BLE001 - reported as a failed check
        rep.check("collision injector's validate_collision passes", False, "%s: %s" % (type(e).__name__, e))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--base", type=Path, help="the map the file was injected from")
    ap.add_argument("--json", type=Path, help="write the report here too")
    ap.add_argument("--umbra-sample", type=int, default=None, help="check only this many Umbra meshes (+ the last 400); default all")
    args = ap.parse_args()
    t0 = time.time()
    data = args.file.read_bytes()
    rep = check(data, umbra_sample=args.umbra_sample)
    collision_check(data, rep)
    if args.base:
        compare(data, args.base.read_bytes(), rep)
    print("verify %s (%s bytes)" % (args.file, format(len(data), ",")))
    for status, name, detail in rep.rows:
        print("  %s  %s%s" % (status, name, ("  [%s]" % detail) if detail and status == "FAIL" or detail and len(detail) < 90 else ""))
    for k, v in rep.facts.items():
        print("  NOTE  %s: %s" % (k, v))
    n_fail = len(rep.failed)
    print("RESULT: %s (%d checks, %d failed) in %.1f s" % ("PASS" if not n_fail else "FAIL", len(rep.rows), n_fail, time.time() - t0))
    if args.json:
        args.json.write_text(json.dumps(dict(file=str(args.file), result="PASS" if not n_fail else "FAIL", checks=rep.rows, notes=rep.facts),
                                        indent=1, default=str), encoding="utf8")
    return 0 if not n_fail else 1


if __name__ == "__main__":
    sys.exit(main())
