"""The sea in Black Ops 3's own water_shore type, measured against both shaders (2026-12-02, mp_miami ocean).

Cold War's ocean shader is BO3's water_shore carried forward, with one difference in WHERE it reads its coordinates:
    Cold War   normal layers and Gerstner waves from the vertex's WORLD x / y; the coastline (foam control) picture from the mesh UV (0..1 over the map)
    BO3        normal layers, waves AND the shore picture from the mesh UV (water_shore vs_main: o7 / o8 = UV * normalUV + scroll * time; wave phase =
               dot(UV, waveK.xy) - frequency * time; shore UV = UV * shoreUVControl.xy + shoreUVControl.zw)
So the sea's meshes get UV = world x / y (minus one shared centre, to keep the half-float UVs precise), and shoreUVControl gives the coastline
picture its Cold War UV back (fitted per material, exact when Cold War's UV is a straight scale + offset of world x / y, which is checked).
Each sea model must be placed once (its UVs become its world position); a model placed more than once is said and left as it is.

The waves: both games weight each wave by the vertex colour's red (BO3 vs_main: amplitude * COLOR.x), so the shore fade carries over as it is.
Cold War moves a wave toward -direction (phase k (d . p + c t)); BO3 toward +direction (dot(UV, K) - w t): BO3's angle = Cold War's + 180. The
sideways Gerstner move is steepness * amplitude * direction * cos in BO3 and amplitude * direction * cos in Cold War: steepness 1. (BO3 keeps
amplitude >= 0, so the up / down part is half a wave out of phase: the same moving sea.) What BO3 cannot do: Cold War flattens the waves within
~390 units of the camera (wave_flatten_constants) and adds shore waves (shoreWaveControlMap): said, not written.
"""
import json
import math
import re
import struct
from pathlib import Path

import numpy as np
from . import trace as _trace

SEA_TYPES = ('water_shore', 'cw_ocean')          # every water_shore* type takes its coordinates from the mesh UV; so do our cw_ocean* types (their vertex
                                                # stage is water_shore's: the swell's phase is read from the UV; 2026-12-19 cw_ocean_fft)
HALF_SAFE = 30000.0                   # the largest UV written (half floats hold 65,504; kept well below)


def _load(p):
    from .siege import _load_bin
    return _load_bin(p)


def _save(p, d, packed):
    from . import siege
    if packed:
        enc = siege._lz4.compress(d, store_size=False) if siege._lz4 is not None else siege._plain_encode(d)
        Path(p).write_bytes(b'*LZ4*' + struct.pack('<I', len(d)) + enc)
    else:
        Path(p).write_bytes(d)


def corners(d):
    """the triangle corners of an (uncompressed) XMODEL_BIN -> [(vertex index, offset of the corner's first UV)], in file order"""
    from .siege import bin_positions
    i = d.find(b'\x2f\x56\x00\x00')
    while i >= 0 and d[i + 4:i + 6] not in (b'\x03\x8f', b'\x97\xb0'):          # (2026-12-19) a false match inside the vertex data (Hijacked's sea
        i = d.find(b'\x2f\x56\x00\x00', i + 1)          # LOD0, 102,787 vertices: 'its triangles could not be read', its UVs stayed Cold War's)
    out, cur, j = [], None, i
    if i < 0:
        return out
    while j + 2 <= len(d):
        tag = d[j:j + 2]
        if tag == b'\x2f\x56':
            j += 4
        elif tag == b'\x03\x8f':
            cur = struct.unpack_from('<H', d, j + 2)[0]
            j += 4
        elif tag == b'\x97\xb0':
            cur = struct.unpack_from('<I', d, j + 4)[0]
            j += 8
        elif tag in (b'\xec\x89', b'\xd8\x6d'):
            j += 8
        elif tag == b'\xd4\x1a':
            n = struct.unpack_from('<H', d, j + 2)[0]
            out.append((cur, j + 4))
            j += 4 + 8 * n
        else:
            break          # the next section (materials, objects ...)
    return out


def _placements(master):
    """{model: [(origin, angles, scale)]} of the misc_model / script_model entities of the map's prefab"""
    out = {}
    for m in re.finditer(r'^\{\r?\n(.*?)^\}', Path(master).read_text(encoding='utf8', errors='replace'), re.M | re.S):
        kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', m.group(1), re.M))
        if kv.get('classname') in ('misc_model', 'script_model') and kv.get('model') and 'origin' in kv:
            out.setdefault(kv['model'], []).append((np.array([float(x) for x in kv['origin'].split()]),
                                                    [float(x) for x in kv.get('angles', '0 0 0').split()], float(kv.get('modelscale', '1'))))
    return out


def _to_world(pos, origin, angles, scale):
    from .experimental import _axes
    f, l, u = _axes(*angles)
    return origin + scale * (pos[:, :1] * np.array(f) + pos[:, 1:2] * np.array(l) + pos[:, 2:3] * np.array(u))


def _gdt_blocks(sd):
    for g in sorted(Path(sd).rglob('*.gdt')):
        t = g.read_text(encoding='utf8', errors='replace')
        for m in re.finditer(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}\r?\n', t, re.M | re.S):
            yield g, m


# (2026-12-20, Hijacked in game: black lines in screen rows over the sea, in big straight-edged areas, with Treyarch's water shader as with ours)
# Black Ops 3 draws a flat surface's own depth more than once (a depth pass, then the colour pass; shadows from the coarsest level: ShadowLOD
# "Auto" in xmodel.awi). On triangles whose corners lie tens of thousands of units from the spot drawn, the depths differ by rounding and the
# colour pass loses in thin rows. Cold War's sea levels keep fine triangles where you play and fan out into slivers up to 21,978 units long
# (Hijacked LOD5..7); its far sea ring is 16 triangles 3.16 million units long: exactly where the lines were. And a level over 65,535 vertices
# is missing in game (Hijacked's sea LOD0: 102,787). So every sea model keeps only the levels Black Ops 3 draws cleanly, and a model with none
# (the far ring) is cut on a grid that grows with the distance from the play area.
EDGE_NEAR = 1024.0          # a sea triangle's longest edge near the play area ...
EDGE_SHARE = 0.1            # ... or this share of its distance from it, whichever is larger (a triangle then spans ~6 degrees seen from there)
LEVEL_VERTS = 60000         # world pieces' lesson (2026-12-07, KGB): over 65,535 vertices a model level is missing in game
LEVEL_FIELDS = ('filename', 'mediumLod', 'lowLod', 'lowestLod', 'lod4File', 'lod5File', 'lod6File', 'lod7File')


def _read(p):
    with open(p, encoding='utf8', errors='replace', newline='') as f:          # newline='': a CRLF GDT stays CRLF
        return f.read()


def _write(p, t):
    with open(p, 'w', encoding='utf8', newline='') as f:
        f.write(t)


def faces(d):
    """the faces of an (uncompressed) XMODEL_BIN with ONE UV set -> dict(tri (F, 3) vertex indices, mat (F,), nrm (F, 3, 3), col (F, 3, 4),
    uv (F, 3, 2)); None for another layout"""
    i = d.find(b'\x2f\x56\x00\x00')
    while i >= 0 and d[i + 4:i + 6] not in (b'\x03\x8f', b'\x97\xb0'):
        i = d.find(b'\x2f\x56\x00\x00', i + 1)
    if i < 4:
        return None
    nf = struct.unpack_from('<I', d, i - 4)[0]
    tri, mat, nrm, col, uv = [], [], [], [], []
    j = i
    try:
        for _ in range(nf):
            if d[j:j + 2] != b'\x2f\x56':
                return None
            mat.append(d[j + 3])
            j += 4
            for _c in range(3):
                if d[j:j + 2] == b'\x03\x8f':
                    tri.append(struct.unpack_from('<H', d, j + 2)[0])
                    j += 4
                elif d[j:j + 2] == b'\x97\xb0':
                    tri.append(struct.unpack_from('<I', d, j + 4)[0])
                    j += 8
                else:
                    return None
                if d[j:j + 2] != b'\xec\x89' or d[j + 8:j + 10] != b'\xd8\x6d' or d[j + 16:j + 18] != b'\xd4\x1a':
                    return None
                if struct.unpack_from('<H', d, j + 18)[0] != 1:
                    return None
                nrm.append(struct.unpack_from('<3h', d, j + 2))
                col.append(tuple(d[j + 12:j + 16]))
                uv.append(struct.unpack_from('<2f', d, j + 20))
                j += 28
    except struct.error:
        return None
    return dict(tri=np.array(tri, np.int64).reshape(-1, 3), mat=np.array(mat, np.int64), nrm=np.array(nrm, np.float64).reshape(-1, 3, 3),
                col=np.array(col, np.float64).reshape(-1, 3, 4), uv=np.array(uv, np.float64).reshape(-1, 3, 2))


def _limit(dist):
    return np.maximum(EDGE_NEAR, EDGE_SHARE * np.asarray(dist, float))


def level_check(pos, tri, centre, s=1.0):
    """-> (fits, why): a level fits when it has at most LEVEL_VERTS vertices and no triangle edge longer than _limit(distance of the
    triangle's nearest corner from the centre). pos / centre in model units, s = the placement's scale (the limits are world units)"""
    if len(pos) > LEVEL_VERTS:
        return False, '%d vertices (over %d: missing in game)' % (len(pos), LEVEL_VERTS)
    if not len(tri):
        return False, 'no triangles'
    V = np.asarray(pos, float)[tri][:, :, :2] * s
    e = np.max(np.stack([np.linalg.norm(V[:, (k + 1) % 3] - V[:, k], axis=1) for k in range(3)], 1), 1)
    near = np.min(np.linalg.norm(V - np.asarray(centre, float)[:2] * s, axis=2), 1)
    over = e / _limit(near)
    if (over > 1.0 + 1e-6).any():
        return False, 'triangles up to %.0f units long (%d over the limit, worst %.1fx)' % (e.max(), int((over > 1.0 + 1e-6).sum()), over.max())
    return True, 'longest edge %.0f' % e.max()


def _cuts(lo, hi, c, s=1.0):
    """cut lines along one axis (model units): spaced _limit(distance) / sqrt 2 outward from the centre c, so a cell's diagonal fits the limit"""
    out = [c]
    for sg in (1.0, -1.0):
        d = 0.0
        while True:
            d += float(_limit(d * s)) / s / math.sqrt(2.0)
            x = c + sg * d
            out.append(x)
            if (sg > 0 and x >= hi) or (sg < 0 and x <= lo):
                break
    return np.array(sorted(out))


def rebuild(d, centre, s=1.0):
    """an (uncompressed) sea level cut on the graded grid -> (arrays for xmodel_bin.model_bin, material names) or (None, why).
    Every triangle is cut by the same grid lines and each new corner is computed from the ORIGINAL edge it lies on, so both neighbours get the
    same point (no T-junctions); normals, colours and UVs are interpolated in the original triangle, its winding is kept."""
    from .siege import bin_positions
    from .uv_repair import _material_names
    f = faces(d)
    pos = np.asarray(bin_positions(d), np.float64)
    names = _material_names(d)
    if f is None or names is None or not len(pos):
        return None, 'its faces could not be read (one UV set expected)'
    xs = _cuts(pos[:, 0].min(), pos[:, 0].max(), centre[0], s)
    ys = _cuts(pos[:, 1].min(), pos[:, 1].max(), centre[1], s)
    key, P, N, C, U, T, M = {}, [], [], [], [], [], []
    for t in range(len(f['tri'])):
        A3 = pos[f['tri'][t]]
        A = A3[:, :2]
        area2 = (A[1, 0] - A[0, 0]) * (A[2, 1] - A[0, 1]) - (A[1, 1] - A[0, 1]) * (A[2, 0] - A[0, 0])
        if abs(area2) < 1e-9:
            continue

        def bary(x, y):
            l0 = ((A[1, 0] - x) * (A[2, 1] - y) - (A[1, 1] - y) * (A[2, 0] - x)) / area2
            l1 = ((A[2, 0] - x) * (A[0, 1] - y) - (A[2, 1] - y) * (A[0, 0] - x)) / area2
            return np.array([l0, l1, 1.0 - l0 - l1])

        def vid(x, y):
            k = (round(x, 3), round(y, 3))
            if k not in key:
                w = bary(x, y)
                key[k] = len(P)
                P.append((x, y, float(w @ A3[:, 2])))
                n = w @ f['nrm'][t]
                N.append(n / (np.linalg.norm(n) or 1.0))
                C.append(np.clip(np.rint(w @ f['col'][t]), 0, 255))
                U.append(w @ f['uv'][t])
            return key[k]
        i0 = max(0, int(np.searchsorted(xs, A[:, 0].min(), 'right')) - 1)
        i1 = min(len(xs) - 1, int(np.searchsorted(xs, A[:, 0].max(), 'left')))
        j0 = max(0, int(np.searchsorted(ys, A[:, 1].min(), 'right')) - 1)
        j1 = min(len(ys) - 1, int(np.searchsorted(ys, A[:, 1].max(), 'left')))
        edges = []
        for a, b in ((0, 1), (1, 2), (2, 0)):          # canonical endpoint order: both neighbours compute a crossing the same way
            p, q = tuple(A[a]), tuple(A[b])
            edges.append((p, q) if p <= q else (q, p))
        for i in range(i0, i1):
            x0, x1 = xs[i], xs[i + 1]
            for j in range(j0, j1):
                y0, y1 = ys[j], ys[j + 1]
                pts = [(A[k, 0], A[k, 1]) for k in range(3) if x0 <= A[k, 0] <= x1 and y0 <= A[k, 1] <= y1]
                pts += [(cx, cy) for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)) if (bary(cx, cy) >= -1e-12).all()]
                for p, q in edges:
                    for X in (x0, x1):
                        if (p[0] - X) * (q[0] - X) < 0:
                            y = p[1] + (X - p[0]) / (q[0] - p[0]) * (q[1] - p[1])
                            if y0 <= y <= y1:
                                pts.append((X, y))
                    for Y in (y0, y1):
                        if (p[1] - Y) * (q[1] - Y) < 0:
                            x = p[0] + (Y - p[1]) / (q[1] - p[1]) * (q[0] - p[0])
                            if x0 <= x <= x1:
                                pts.append((x, Y))
                pts = list({(round(x, 3), round(y, 3)): (x, y) for x, y in pts}.values())
                if len(pts) < 3:
                    continue
                cx_, cy_ = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
                pts.sort(key=lambda p: math.atan2(p[1] - cy_, p[0] - cx_))
                if area2 < 0:
                    pts = pts[::-1]          # the original triangle's winding
                ids = [vid(x, y) for x, y in pts]
                for k in range(1, len(ids) - 1):
                    a_, b_, c_ = P[ids[0]], P[ids[k]], P[ids[k + 1]]
                    if abs((b_[0] - a_[0]) * (c_[1] - a_[1]) - (b_[1] - a_[1]) * (c_[0] - a_[0])) > 1e-6:
                        T.append((ids[0], ids[k], ids[k + 1]))
                        M.append(int(f['mat'][t]))
    if not T:
        return None, 'nothing left after cutting'
    mats = [names.get(k, 'surf_%d' % k) for k in range(max(M) + 1)]
    return dict(pos=np.array(P), nrm=np.array(N), uv=np.array(U), col=np.array(C).astype(np.uint8), tri=np.array(T, np.int64),
                tri_mat=np.array(M, np.int64)), mats


def _to_model(w, origin, angles, scale):
    from .experimental import _axes
    R = np.array(_axes(*angles))          # rows: forward, left, up
    return (np.asarray(w, float) - origin) @ R.T / scale


def fit_levels(entries, places, root, say=print, backup=None):
    """entries {model: its GDT}: each sea model keeps only the levels Black Ops 3 draws cleanly (level_check); a model with none gets its
    finest level that can be cut rebuilt on the graded grid (rebuild). The GDT entry's level lines, and a BulletCollisionLOD / ShadowLOD naming
    a level, follow. root = the folder model_export lies in; backup = a folder for the files changed (installed maps). -> {model: report}"""
    from . import xmodel_bin
    from .siege import bin_positions
    out = {}
    for mn, g in sorted(entries.items()):
        t = _read(g)
        m = re.search(r'^\t"%s" \( "xmodel\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}' % re.escape(mn), t, re.M | re.S)
        if not m:
            continue
        body = m.group(1)
        lv = sorted([(k, v) for k, v in re.findall(r'^\t\t"(%s)" "([^"]*)"' % '|'.join(LEVEL_FIELDS), body, re.M) if v],
                    key=lambda kv: LEVEL_FIELDS.index(kv[0]))
        pl = places.get(mn) or []
        if not lv or len(pl) != 1:
            continue
        origin, angles, sc = pl[0]
        res, keep, files = [], [], []
        for n, (_k, v) in enumerate(lv):
            fp = Path(root) / 'model_export' / v.replace('\\\\', '\\').replace('\\', '/')
            if not fp.is_file():
                res.append((n, False, 'file missing'))
                continue
            d, packed = _load(fp)
            pos = np.asarray(bin_positions(d), float)
            fc = faces(d)
            if fc is None:
                res.append((n, False, 'faces not read'))
                continue
            w = _to_world(pos, origin, angles, sc)
            cw = np.clip(np.zeros(2), w[:, :2].min(0), w[:, :2].max(0))          # the play area: the point of the sea nearest the map's middle
            cm = _to_model(np.r_[cw, origin[2]], origin, angles, sc)
            ok, why = level_check(pos, fc['tri'], cm, sc)
            res.append((n, ok, why))
            files.append((n, fp, d, packed, cm, len(fc['tri'])))
            if ok:
                keep.append(n)
        rep = dict(levels=[dict(level=n, fits=ok, why=why) for n, ok, why in res])
        rebuilt = None
        if not keep:
            for n, fp, d, packed, cm, nt in files:
                arrays, mats = rebuild(d, cm, sc)
                why = mats if arrays is None else None
                if arrays is not None and len(arrays['pos']) > LEVEL_VERTS:
                    why = '%d vertices after cutting' % len(arrays['pos'])
                if why is None:
                    ok, w2 = level_check(arrays['pos'], arrays['tri'], cm, sc)
                    why = None if ok else w2 + ' after cutting'
                if why is not None:
                    rep.setdefault('rebuild_failed', []).append('LOD%d: %s' % (n, why))
                    continue
                raw, *_ = xmodel_bin.model_bin(arrays, np.arange(len(arrays['tri'])), mats, False)
                if backup:
                    bk = Path(backup) / fp.relative_to(Path(root))
                    bk.parent.mkdir(parents=True, exist_ok=True)
                    if not bk.exists():
                        bk.write_bytes(fp.read_bytes())
                _save(fp, raw, packed)
                rebuilt = dict(level=n, triangles_before=int(nt), triangles=int(len(arrays['tri'])), vertices=int(len(arrays['pos'])), why=w2)
                rep['rebuilt'] = rebuilt
                keep = [n]
                break
        if not keep:
            say('!! sea %s: no level Black Ops 3 draws cleanly and none could be rebuilt (%s): left as it was, its stripes stay' % (
                mn, '; '.join(rep.get('rebuild_failed', [])) or '; '.join('LOD%d %s' % (n, w) for n, _o, w in res)))
            out[mn] = rep
            continue
        if keep != list(range(len(lv))):
            nl = '\r\n' if '\r\n' in t else '\n'
            nb = ''.join('\t\t"%s" "%s"%s' % (LEVEL_FIELDS[i], lv[n][1], nl) for i, n in enumerate(keep))
            nb += re.sub(r'^\t\t"(%s)" "[^"]*"\r?\n' % '|'.join(LEVEL_FIELDS), '', body, flags=re.M)

            def relevel(mm):          # (2026-12-20 link: "Lod 'LOD2' does not exist") levels 0..3 are stored High / Medium / Low / Lowest
                from .models import BULLET_LOD
                if mm.group(2) not in BULLET_LOD:
                    return mm.group(0)          # None, Custom, Auto
                old = BULLET_LOD.index(mm.group(2))
                return '%s"%s"' % (mm.group(1), BULLET_LOD[keep.index(old) if old in keep else len(keep) - 1])
            nb = re.sub(r'^(\t\t"(?:BulletCollisionLOD|ShadowLOD)" )"([^"]*)"', relevel, nb, flags=re.M)
            if backup:
                bk = Path(backup) / Path(g).name
                Path(backup).mkdir(parents=True, exist_ok=True)
                if not bk.exists():
                    bk.write_bytes(Path(g).read_bytes())
            _write(g, t[:m.start(1)] + nb + t[m.end(1):])
            rep['kept'] = ['LOD%d' % n for n in keep]
        dropped = [(n, w) for n, ok, w in res if n not in keep]
        if rebuilt:
            say('   sea %s: no level Black Ops 3 draws cleanly (%s): LOD%d cut into %d triangles, %d vertices (was %d; %s)' % (
                mn, '; '.join('LOD%d %s' % (n, w) for n, _o, w in res), rebuilt['level'], rebuilt['triangles'], rebuilt['vertices'],
                rebuilt['triangles_before'], rebuilt['why']))
        elif dropped:
            say('   sea %s: levels %s kept; left out: %s' % (mn, ', '.join('LOD%d' % n for n in keep), '; '.join('LOD%d %s' % (n, w) for n, w in dropped)))
        out[mn] = rep
    return out


@_trace.step('sea')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def apply(final, name, say=print):
    """the package's water_shore seas -> world UVs + shoreUVControl + wave directions. -> report dict"""
    final = Path(final)
    bo3 = final / 'bo3'
    master = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    rep = dict(materials={}, models={}, left=[])
    sea_mats = {}
    models = {}
    for g, m in _gdt_blocks(bo3 / 'source_data'):
        body = m.group(3)
        if m.group(2) == 'material':
            t = re.search(r'"materialType" "([^"]+)"', body)
            if t and t.group(1).startswith(SEA_TYPES):
                sea_mats[m.group(1)] = g
        elif m.group(2) == 'xmodel':
            files = [v.replace('\\\\', '/').replace('\\', '/') for k, v in re.findall(r'^\t\t"(filename|mediumLod|lowLod|lowestLod|lod\dFile)" "([^"]+)"', body, re.M)]
            models[m.group(1)] = [bo3 / 'model_export' / f for f in files if f]
    if not sea_mats:
        return rep
    places = _placements(master) if master.is_file() else {}
    # which models carry a sea material (its name is in the model file)
    users = {}
    for mn, files in models.items():
        if not files or not files[0].is_file():
            continue
        d, _ = _load(files[0])
        for mat in sea_mats:
            if mat.encode() in d:
                users.setdefault(mat, []).append(mn)
    # (2026-12-20) only the levels Black Ops 3 draws cleanly, the far ring rebuilt (fit_levels); the UV step below then takes the kept files
    gdt_of = {}
    for g, m in _gdt_blocks(bo3 / 'source_data'):
        if m.group(2) == 'xmodel':
            gdt_of.setdefault(m.group(1), g)
    sea_models = {mn: gdt_of[mn] for mns in users.values() for mn in mns if mn in gdt_of}
    rep['levels'] = fit_levels(sea_models, places, bo3, say)
    for g, m in _gdt_blocks(bo3 / 'source_data'):
        if m.group(2) == 'xmodel' and m.group(1) in sea_models:
            files = [v.replace('\\\\', '/').replace('\\', '/') for k, v in re.findall(r'^\t\t"(filename|mediumLod|lowLod|lowestLod|lod\dFile)" "([^"]+)"', m.group(3), re.M)]
            models[m.group(1)] = [bo3 / 'model_export' / f for f in files if f]
    try:          # what an earlier run did (re-runs start from Cold War's UVs again, never from the world UVs written last time)
        _b = json.loads((final / 'report' / 'sea.json').read_text(encoding='utf8'))
        before, before_models = _b.get('materials') or {}, set(_b.get('models') or {})
    except (OSError, ValueError):
        before, before_models = {}, set()
    for mat, mns in sorted(users.items()):
        pts_w, pts_uv, todo = [], [], []
        prev = before.get(mat) or {}
        pw = prev.get('written') or {}
        for mn in sorted(mns):
            pl = places.get(mn) or []
            if len(pl) != 1:
                rep['left'].append('%s: placed %d times (its UVs can only be one world position): left with its own UVs' % (mn, len(pl)))
                continue
            for f in models[mn]:
                if not f.is_file():
                    continue
                d, packed = _load(f)
                from .siege import bin_positions
                pos = bin_positions(d)
                cs = corners(d)
                if not cs or any(v is None or v >= len(pos) for v, _ in cs):
                    rep['left'].append('%s %s: its triangles could not be read' % (mn, f.name))
                    continue
                w = _to_world(pos, *pl[0])
                vi = np.array([v for v, _ in cs])
                uv = np.array([struct.unpack_from('<2f', d, o) for _, o in cs])
                if (mn in (prev.get('model_names') or []) or (not prev.get('model_names') and mn in before_models)) and 'cg13_x' in pw:          # written by an earlier run: Cold War's UV back
                    uv = np.c_[uv[:, 0] / float(pw['cg13_x']) + float(pw['cg13_z']), uv[:, 1] / float(pw['cg13_y']) + float(pw['cg13_w'])]
                pts_w.append(w[vi, :2])
                pts_uv.append(uv)
                todo.append((mn, f, d, packed, cs, w))
        if not todo:
            continue
        W, U = np.concatenate(pts_w), np.concatenate(pts_uv)
        # the centre: the point of the sea nearest the middle of the map (the play area is there), so the part you see has the most precise UVs
        lo, hi = W.min(0), W.max(0)
        centre = np.round(np.clip(np.zeros(2), lo, hi) / 64) * 64
        far = float(np.abs(W - centre).max())
        # BO3 keeps model UVs at reduced precision (half floats: 65,504 at most): a sea wider than that gets UV = world / scale, and the tiles,
        # wavelengths and wave speeds of its material follow (mp_miami vista: 1.57 million units wide)
        scale = 1.0
        while far / scale > HALF_SAFE:
            scale *= 2.0
        Wc = (W - centre) / scale
        # Cold War's UV as a straight scale + offset of world x / y (checked): u = a x + c, v = b y + d
        A = np.c_[Wc, np.ones(len(Wc))]
        cu, *_ = np.linalg.lstsq(A, U[:, 0], rcond=None)
        cv, *_ = np.linalg.lstsq(A, U[:, 1], rcond=None)
        err = max(np.abs(A @ cu - U[:, 0]).max(), np.abs(A @ cv - U[:, 1]).max())
        cross = max(abs(cu[1]) / max(abs(cu[0]), 1e-12), abs(cv[0]) / max(abs(cv[1]), 1e-12))
        uspan = float(max(np.ptp(U[:, 0]), np.ptp(U[:, 1]))) or 1.0
        fit_ok = err < 2e-3 * uspan and cross < 1e-3 and abs(cu[0]) > 0 and abs(cv[1]) > 0
        for mn, f, d, packed, cs, w in todo:
            b = bytearray(d)
            for v, o in cs:
                struct.pack_into('<2f', b, o, float((w[v, 0] - centre[0]) / scale), float((w[v, 1] - centre[1]) / scale))
            _save(f, bytes(b), packed)
            rep['models'][mn] = rep['models'].get(mn, 0) + 1
        info = dict(models=len({t[0] for t in todo}), files=len(todo), model_names=sorted({t[0] for t in todo}), centre=centre.tolist(), uv_scale=scale,
                    uv_fit_error=float(err), cross_terms=float(cross))
        g = sea_mats[mat]
        t = g.read_text(encoding='utf8', errors='replace')
        mm = re.search(r'^\t"%s" \( "material\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}\r?\n' % re.escape(mat), t, re.M | re.S)
        body = mm.group(1)
        nl = '\r\n' if '\r\n' in t else '\n'
        sets = {}

        def val(k):
            x = re.search(r'^\t\t"%s" "([^"]*)"' % re.escape(k), body, re.M)
            return float(x.group(1)) if x else None
        if fit_ok:          # BO3 shore UV = UV * (1 / cg13_x, 1 / cg13_y) + (cg13_z, cg13_w)
            sets.update(cg13_x='%.9g' % (1.0 / cu[0]), cg13_y='%.9g' % (1.0 / cv[1]), cg13_z='%.9g' % cu[2], cg13_w='%.9g' % cv[2])
        else:
            rep['left'].append('%s: its Cold War UV is not a straight scale + offset of world x / y (largest error %.4g, cross %.3g): the coastline '
                               'picture keeps BO3\'s default mapping' % (mat, err, cross))
        # the UV scale: tiles and wavelengths in UV units, the wave speed so that BO3's frequency sqrt(386.22 * 2 pi / wavelength) * speed stays
        # Cold War's (the values as the converter wrote them = scale 1; a value an earlier run already scaled is taken back first)
        old_s = float(prev.get('uv_scale') or 1.0)
        for k in ['cg10_x', 'cg11_x', 'cg12_x'] + ['waterVertexGerstnerWave%s%d' % (s, i) for s in ('Wavelength', 'Speed') for i in range(4)]:
            v = val(k)
            if v is None:
                continue
            was_scaled = k in pw and abs(float(pw[k]) - v) <= 1e-6 * max(1.0, abs(v))
            un = (v * old_s if 'Speed' not in k else v * math.sqrt(old_s)) if was_scaled else v
            if scale != 1.0 or was_scaled:
                sets[k] = '%.9g' % (un / scale if 'Speed' not in k else un / math.sqrt(scale))
        if len({t[0] for t in todo}) < len(mns) and val('waterVertexGerstnerWaves') == 1:
            sets['waterVertexGerstnerWaves'] = '0'          # a piece kept its 0..1 UVs: waves on it would not be Cold War's
            rep['left'].append('%s: waves switched OFF: %d of its %d models could not get world UVs' % (mat, len(mns) - len({t[0] for t in todo}), len(mns)))
        for k, v in sets.items():
            if re.search(r'^\t\t"%s" "[^"]*"' % re.escape(k), body, re.M):
                body = re.sub(r'^(\t\t"%s" )"[^"]*"' % re.escape(k), lambda x, v=v: x.group(1) + '"%s"' % v, body, flags=re.M)
            else:
                body += '\t\t"%s" "%s"%s' % (k, v, nl)
        t = t[:mm.start(1)] + body + t[mm.end(1):]
        g.write_text(t, encoding='utf8', newline='')
        info['written'] = sets
        rep['materials'][mat] = info
        say('sea %s: %d models (%d files) now use world UVs%s (centre %s); coastline picture mapping %s' % (
            mat, info['models'], info['files'], '' if scale == 1 else ' / %g (the sea is %d units across: tiles, wavelengths and speeds follow)' % (scale, 2 * far),
            ' '.join('%g' % x for x in centre), 'fitted exactly (largest error %.2g of a %.3g UV span)' % (err, uspan) if fit_ok else 'NOT fitted (see above)'))
    for x in rep['left']:
        say('!! sea: ' + x)
    if rep['materials']:
        say('   sea: NOT carried over (BO3\'s water_shore has no input for it): Cold War flattens the waves within ~390 units of the camera, and its '
            'shore waves (shoreWaveControlMap)')
    (final / 'report' / 'sea.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    return rep
