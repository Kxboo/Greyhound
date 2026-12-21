"""Vehicle bone poses set in the map, baked into posed copies of BO3 model files (2026-12-06).

Cold War's level designers pose a vehicle with keys on its `vehicleassembly` entity: `br.<bone>` "pitch yaw roll" turns a bone,
`bt.<bone>` "x y z" moves it (inches). Nuketown: the semi trailer's four side doors open and its tailgate dropped, the cab's steered
wheels, the M151's folded windshield. The model files and the game's placement rows hold only the resting pose: the game applies the
keys when it draws. BO3 has no such keys (none in bin\\t7.def.json), so a placed model draws its resting pose: the posed look has to be
baked into a copy of each model the keys move, '<model>_pose_<hash>', and the placements pointed at it.

THE RULE (checked 12-06 on the trailer, the Map Kit's poses.py and research\\vehicle_poses_20261206\\): a key turns the bone RELATIVE TO
ITS PARENT about the bone's own origin: rotation' = key x rest, position' = rest + move. In the bone's own frame the right-hand doors
(mirrored twice) would swing into the trailer; in the parent's frame all four open outward and the tailgate drops outward, one sign.

An XMODEL_BIN keeps its layout: only vertex positions (OFFSET blocks of the vertex list) and corner normals (NORMAL blocks of the faces)
change, so every other block (materials, weights, UVs, colours) is byte for byte the same.
"""
import hashlib
import json
import math
import re
import struct
from pathlib import Path

import numpy as np
from . import trace as _trace

M60 = (1 << 60) - 1


def fnv60(s):
    h = 0xcbf29ce484222325
    for c in s.lower().encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & M60


def pose_keys(props):
    """{bone: {'r': (pitch, yaw, roll) | None, 't': (x, y, z) | None}} from an entity's br. / bt. keys"""
    out = {}
    for k, v in (props or {}).items():
        m = re.match(r'^(br|bt)\.(.+)$', k)
        if not m:
            continue
        try:
            vals = [float(x) for x in str(v).replace(',', ' ').split()]
        except ValueError:
            continue
        if len(vals) == 3:
            out.setdefault(m.group(2), {'r': None, 't': None})['r' if m.group(1) == 'br' else 't'] = tuple(vals)
    return out


def key_hash(keys):
    return hashlib.md5(json.dumps(keys, sort_keys=True).encode()).hexdigest()[:8]


def angles_matrix(p, y, r):
    """Radiant / IW angles (pitch, yaw, roll, degrees) -> 3x3, R = Rz(yaw) Ry(pitch) Rx(roll)"""
    p, y, r = (math.radians(a) for a in (p, y, r))
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    return np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @ np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]]) @ np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])


def find_bone(names, want):
    low = [n.lower() for n in names]
    w = want.lower()
    if w in low:
        return low.index(w)
    hx = 'xstring_%x' % fnv60(want)
    return low.index(hx) if hx in low else None


def skin_matrices(names, parents, W, keys, unit=1.0):
    """W: resting world 4x4 per bone (model space). -> (S per bone = posed x rest^-1, matched {key: bone}, unmatched [keys])"""
    matched, unmatched, K = {}, [], {}
    for bn, kv in keys.items():
        i = find_bone(names, bn)
        if i is None:
            unmatched.append(bn)
            continue
        matched[bn] = i
        M = np.eye(4)
        if kv.get('r'):
            M[:3, :3] = angles_matrix(*kv['r'])
        if kv.get('t'):
            M[:3, 3] = np.array(kv['t']) * unit
        K[i] = M
    n = len(names)
    P = [None] * n
    for i in range(n):
        par = parents[i]
        L = W[i] if par < 0 or par >= n else np.linalg.inv(W[par]) @ W[i]
        if i in K:
            L = L.copy()
            L[:3, :3] = K[i][:3, :3] @ L[:3, :3]
            L[:3, 3] = L[:3, 3] + K[i][:3, 3]
        P[i] = L if par < 0 or par >= n else P[par] @ L
    S = np.stack([P[i] @ np.linalg.inv(W[i]) for i in range(n)]) if n else np.zeros((0, 4, 4))
    return S, matched, unmatched


def _basis(angles):
    """pitch yaw roll -> rows = the local X, Y, Z axes in the parent (Radiant's convention, as cw_vehicles.basis)"""
    pp, yy, rr = (math.radians(float(a)) for a in angles)
    cp, sp, cy, sy, cr, sr = math.cos(pp), math.sin(pp), math.cos(yy), math.sin(yy), math.cos(rr), math.sin(rr)
    return np.array([[cp * cy, cp * sy, -sp], [sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, sr * cp], [cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp]])


def _cod_angles(ax):
    """rows = local axes -> pitch yaw roll (as cw_vehicles.cod_angles)"""
    pitch = math.asin(max(-1.0, min(1.0, -ax[0][2])))
    if math.hypot(ax[0][0], ax[0][1]) < 1e-6:
        pitch = math.copysign(math.pi / 2, pitch)
        yaw, roll = 0.0, math.atan2(ax[1][0] * (1 if pitch > 0 else -1), ax[1][1])
    else:
        yaw, roll = math.atan2(ax[0][1], ax[0][0]), math.atan2(ax[1][2], ax[2][2])
    return [round(math.degrees(a) % 360, 4) for a in (pitch, yaw, roll)]


def pose_parts(text, origin, angles, skeleton, keys, skip_models=(), reach=600.0, tol=1.0):
    """(2026-12-11, Nuketown's semi: the cab_graffiti overlay's yellow wheel paint "sits half inside the tyre") Cold War's keys turn the
    wheel STEER / SPIN bones; the posed copies of the body and its overlay follow them, but the WHEELS are their own placements, hung on
    those bones from the RESTING pose, so paint and wheel disagreed by the steering angle. Every placement within `reach` of the vehicle
    that sits on a bone the keys move gets that bone's pose: model space S = posed x rest^-1 (skin_matrices), applied to its position and
    axes. skeleton: read() of a model with the vehicle's bones. -> (new text, [(model, bone, old origin, new origin)])"""
    names, parents, W = skeleton['names'], skeleton['parents'], skeleton['W']
    S, matched, _un = skin_matrices(names, parents, W, keys)
    moved_bones = {i for i in range(len(names)) if not np.allclose(S[i], np.eye(4), atol=1e-6)}
    if not moved_bones:
        return text, []
    depth = []
    for i in range(len(names)):
        d, j = 0, parents[i]
        while 0 <= j < len(names) and d < 256:
            d, j = d + 1, parents[j]
        depth.append(d)
    E_o, E_r = np.array(origin, float), _basis(angles)
    pos = np.array([W[i][:3, 3] for i in range(len(names))])
    out, done = [], []
    for blk in re.split(r'(?=// entity \d+)', text):
        m_o = re.search(r'"origin" "([-\d.e]+) ([-\d.e]+) ([-\d.e]+)"', blk)
        m_m = re.search(r'"model" "([^"]+)"', blk)
        if not (m_o and m_m) or m_m.group(1) in skip_models or '"misc_model"' not in blk or '"cw_posed"' in blk:          # posed once only
            out.append(blk)
            continue
        o = np.array([float(v) for v in m_o.groups()])
        if np.linalg.norm(o - E_o) > reach:
            out.append(blk)
            continue
        pm = (o - E_o) @ E_r.T                                        # the placement in the vehicle's model space
        near = [i for i in range(len(names)) if np.linalg.norm(pos[i] - pm) <= tol]
        if not near:
            out.append(blk)
            continue
        b = max(near, key=lambda i: depth[i])                         # the deepest bone there: the one the part hangs on
        if b not in moved_bones:
            out.append(blk)
            continue
        m_a = re.search(r'"angles" "([-\d.e]+) ([-\d.e]+) ([-\d.e]+)"', blk)
        R_p = _basis([float(v) for v in m_a.groups()] if m_a else (0, 0, 0))
        S3, St = S[b][:3, :3], S[b][:3, 3]
        pm2 = S3 @ pm + St
        R_pm2 = (R_p @ E_r.T) @ S3.T                                   # the part's axes in model space, posed
        o2 = E_o + pm2 @ E_r
        a2 = _cod_angles(R_pm2 @ E_r)
        nb = blk.replace(m_o.group(0), '"origin" "%s"' % ' '.join('%.4f' % v for v in o2), 1)
        nb = nb.replace(m_a.group(0), '"angles" "%s"' % ' '.join('%g' % v for v in a2), 1) if m_a else \
            nb.replace(m_o.group(0), m_o.group(0), 1).replace('"origin"', '"angles" "%s"\n"origin"' % ' '.join('%g' % v for v in a2), 1)
        nb = nb.replace(m_m.group(0), m_m.group(0) + '\n"cw_posed" "%s"' % names[b], 1)          # a key BO3 ignores: marks it as posed
        out.append(nb)
        done.append((m_m.group(1), names[b], [round(v, 3) for v in o], [round(v, 3) for v in o2]))
    return ''.join(out), done


# ------------------------------------------------------------------ XMODEL_BIN
def _lz4():
    from .renames import lz4block
    return lz4block()


def unpack(data):
    if data[:5] != b'*LZ4*':
        raise ValueError('not an LZ4 XMODEL_BIN')
    return _lz4().decompress(data[9:], uncompressed_size=struct.unpack_from('<I', data, 5)[0])


def pack(d):
    return b'*LZ4*' + struct.pack('<I', len(d)) + _lz4().compress(d, mode='default', store_size=False)


def read(d):
    """a decompressed XMODEL_BIN -> dict(names, parents, W (bone world 4x4), vpos_at (offset of each vertex's xyz), weights [[(bone, w)]],
    corners [(vertex, offset of its normal)])"""
    from .renames import XMB
    o, n = 0, len(d)
    names, parents, W = [], [], []
    cur_bone, bone_vals = None, {}
    vpos_at, weights, corners = [], [], []
    state = 'head'          # head -> bones -> verts -> faces
    corner_v = None
    while o < n:
        h = struct.unpack_from('<H', d, o)[0]
        spec = XMB.get(h)
        if spec is None:
            raise ValueError('unknown block 0x%04X at %d' % (h, o))
        hb, fmt = spec
        start = o
        o += hb
        vals, strs = [], []
        for t in fmt.split():
            if t == 's':
                e = d.index(b'\0', o)
                strs.append(d[o:e].decode('latin-1'))
                o += (e + 1 - o + 3) & ~3
            else:
                at = o
                vals += list(struct.unpack_from('<' + t, d, o))
                o += struct.calcsize('<' + t)
        if h == 0x76BA:          # NUMBONES
            state = 'bones'
        elif h == 0xF099:          # BONE index parent "name"
            names.append(strs[0])
            parents.append(vals[1])
        elif h == 0xDD9A:          # BONE (transform section)
            cur_bone = vals[0]
            bone_vals[cur_bone] = {}
        elif h in (0x950D, 0x2AEC):          # NUMVERTS
            state = 'verts'
        elif h == 0xBE92:          # NUMFACES
            state = 'faces'
        elif h == 0x9383:          # OFFSET
            if state == 'bones' and cur_bone is not None:
                bone_vals[cur_bone]['o'] = vals
            elif state == 'verts':
                vpos_at.append(start + hb)
                weights.append([])
        elif h in (0xDCFD, 0xCCDC, 0xFCBF) and state == 'bones' and cur_bone is not None:
            bone_vals[cur_bone]['xyz'[(0xDCFD, 0xCCDC, 0xFCBF).index(h)]] = [v / 32767.0 for v in vals]
        elif h == 0xF1AB and state == 'verts':          # WEIGHT bone w
            weights[-1].append((vals[0], vals[1]))
        elif h in (0x8F03, 0xB097) and state == 'faces':
            corner_v = vals[0]
        elif h == 0x89EC and state == 'faces':          # NORMAL of a face corner
            corners.append((corner_v, start + hb))
    for i in range(len(names)):
        b = bone_vals.get(i, {})
        M = np.eye(4)
        if 'x' in b:
            M[:3, 0], M[:3, 1], M[:3, 2] = b['x'], b['y'], b['z']
        M[:3, 3] = b.get('o', [0, 0, 0])
        W.append(M)
    return dict(names=names, parents=parents, W=W, vpos_at=vpos_at, weights=weights, corners=corners)


def pose(data, keys):
    """an XMODEL_BIN file's bytes + the keys -> (posed file bytes or None when no posed bone moves a vertex, matched, unmatched, moved)"""
    d = unpack(data)
    m = read(d)
    S, matched, unmatched = skin_matrices(m['names'], m['parents'], m['W'], keys, unit=1.0)          # XMODEL_BIN is in inches like the keys
    if not matched:
        return None, matched, unmatched, 0
    nv = len(m['vpos_at'])
    V = np.array([struct.unpack_from('<3f', d, a) for a in m['vpos_at']], np.float64).reshape(nv, 3)
    M = np.zeros((nv, 4, 4))
    for i, ws in enumerate(m['weights']):
        if not ws:
            ws = [(0, 1.0)]
        tot = sum(w for _, w in ws) or 1.0
        for b, w in ws:
            M[i] += (w / tot) * S[b]
    V2 = np.einsum('vij,vj->vi', M[:, :3, :3], V) + M[:, :3, 3]
    moved = int((np.abs(V2 - V).max(1) > 1e-3).sum())
    if moved == 0:
        return None, matched, unmatched, 0
    out = bytearray(d)
    for i, a in enumerate(m['vpos_at']):
        struct.pack_into('<3f', out, a, *V2[i])
    for v, a in m['corners']:
        if v is None or v >= nv:
            continue
        nrm = np.array(struct.unpack_from('<3h', d, a), np.float64) / 32767.0
        r = M[v, :3, :3] @ nrm
        r /= max(np.linalg.norm(r), 1e-9)
        struct.pack_into('<3h', out, a, *(int(round(max(-1.0, min(1.0, c)) * 32767)) for c in r))
    return pack(bytes(out)), matched, unmatched, moved


def pose_converted(conv, raw, keys, tol=1e-3):
    """The plugin's converter makes models rigid (one bone, tag_origin): the bones and weights are in Greyhound's raw XMODEL_BIN of the SAME
    level only. Same vertices in the same order: the raw file's skeleton poses the converted file's positions and normals.
    -> (posed converted bytes or None, matched, unmatched, moved, why). Refuses (None + why) when the two resting meshes are not the same
    vertex for vertex."""
    dc, dr = unpack(conv), unpack(raw)
    mc, mr = read(dc), read(dr)
    nc, nr = len(mc['vpos_at']), len(mr['vpos_at'])
    if nc != nr:
        return None, {}, [], 0, 'vertex counts differ (%d converted, %d raw)' % (nc, nr)
    Vc = np.array([struct.unpack_from('<3f', dc, a) for a in mc['vpos_at']], np.float64).reshape(nc, 3)
    Vr = np.array([struct.unpack_from('<3f', dr, a) for a in mr['vpos_at']], np.float64).reshape(nr, 3)
    gap = float(np.abs(Vc - Vr).max()) if nc else 0.0
    if gap > tol:
        return None, {}, [], 0, 'resting vertices differ by up to %.4f: not the same order' % gap
    S, matched, unmatched = skin_matrices(mr['names'], mr['parents'], mr['W'], keys, unit=1.0)
    if not matched:
        return None, matched, unmatched, 0, 'no posed bone in this model'
    M = np.zeros((nr, 4, 4))
    for i, ws in enumerate(mr['weights']):
        ws = ws or [(0, 1.0)]
        tot = sum(w for _, w in ws) or 1.0
        for b, w in ws:
            M[i] += (w / tot) * S[b]
    V2 = np.einsum('vij,vj->vi', M[:, :3, :3], Vc) + M[:, :3, 3]
    moved = int((np.abs(V2 - Vc).max(1) > 1e-3).sum())
    if moved == 0:
        return None, matched, unmatched, 0, 'the posed bones move no vertex of this model'
    out = bytearray(dc)
    for i, a in enumerate(mc['vpos_at']):
        struct.pack_into('<3f', out, a, *V2[i])
    for v, a in mc['corners']:
        if v is None or v >= nc:
            continue
        nrm = np.array(struct.unpack_from('<3h', dc, a), np.float64) / 32767.0
        r = M[v, :3, :3] @ nrm
        r /= max(np.linalg.norm(r), 1e-9)
        struct.pack_into('<3h', out, a, *(int(round(max(-1.0, min(1.0, c)) * 32767)) for c in r))
    return pack(bytes(out)), matched, unmatched, moved, None


# (2026-12-06) one entity block = its own '{' line to the next line that is only '}'. The first pattern ([^{}] between braces) never matched
# a real export's entities: each has a guid "{...}" line, so zm_nuke_b's 3 posed vehicles were all 'not at that spot' while the map prefab
# placed them exactly there. The test prefab of 12-06 2 am had no guid lines.
MM = re.compile(r'^\{[ \t]*\r?\n.*?^\}[ \t]*\r?$', re.S | re.M)


def _blocks_at(text, xyz, tol=2.0):
    """misc_model blocks of a prefab whose origin is within tol of xyz -> [(start, end, model)]"""
    out = []
    for m in MM.finditer(text):
        b = m.group(0)
        if '"classname" "misc_model"' not in b:
            continue
        mo, oo = re.search(r'"model" "([^"]+)"', b), re.search(r'"origin" "([^"]+)"', b)
        if not mo or not oo:
            continue
        try:
            o = [float(v) for v in oo.group(1).split()]
        except ValueError:
            continue
        if all(abs(o[k] - xyz[k]) < tol for k in range(3)):
            out.append((m.start(), m.end(), mo.group(1)))
    return out


GDT_ENTRY = r'^\t"%s" \( "xmodel\.gdf" \)\r?\n\t\{\r?\n.*?^\t\}[ \t]*\r?\n'


def _find_entry(bo3, model):
    for g in sorted((bo3 / 'source_data').rglob('*.gdt')):
        t = g.read_bytes().decode('utf-8-sig', errors='replace')
        m = re.search(GDT_ENTRY % re.escape(model), t, re.S | re.M)
        if m:
            return g, t, m
    return None, None, None


def _raw_files(roots, model):
    """Greyhound's raw XMODEL_BIN levels of a model (with bones) under any of the roots"""
    for r in roots:
        d = next((p for p in Path(r).rglob(model) if p.is_dir() and any(p.glob('*_LOD*.XMODEL_BIN'))), None) if Path(r).is_dir() else None
        if d is not None:
            return sorted(d.glob('*_LOD*.XMODEL_BIN'), key=lambda p: int(re.search(r'_LOD(\d+)', p.name).group(1)))
    return []


@_trace.step('vehicle poses (open doors, tailgates)')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def apply(final, name, cache, say=print, raw_roots=(), export_missing=True):
    """the package's placements of posed vehicles -> posed model copies. -> dict(posed=[...], left=[why ...])"""
    from pathlib import Path as _P
    final, cache = _P(final), _P(cache)
    bo3 = final / 'bo3'
    rep = dict(posed=[], left=[], entities=0)
    ef = cache / 'source' / 'entities' / 'entitylist' / 'class_vehicleassembly.json'
    ents = json.loads(ef.read_text(encoding='utf8')) if ef.is_file() else []
    todo = [(i, e, pose_keys(e.get('Properties'))) for i, e in enumerate(ents)]
    todo = [t for t in todo if t[2]]
    rep['entities'] = len(todo)
    if not todo:
        say('vehicle poses: no vehicle of this map is posed by its map entry')
        return rep
    masters = list((bo3 / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    if not masters:
        rep['left'].append('the map prefab %s_cold_war.map is not in the package: %d posed vehicles left in their resting pose' % (name, len(todo)))
        say('!! vehicle poses: ' + rep['left'][-1])
        return rep
    master = masters[0]
    text = master.read_bytes().decode('utf-8-sig', errors='replace')
    bom = master.read_bytes().startswith(b'\xef\xbb\xbf')
    jobs = []          # (entity, keys, [(start, end, model)])
    for i, e, keys in todo:
        p = e['Properties']
        o = p.get('origin') or [e['Position'][k] for k in 'XYZ']
        hits = _blocks_at(text, o)
        if not hits:
            rep['left'].append('%s (%s) at %s: no placement of it at that spot in the map prefab' % (p.get('gdtasset'), p.get('preset'), o))
            continue
        jobs.append((i, e, keys, hits))
    models = sorted({h[2] for _, _, _, hits in jobs for h in hits})
    roots = list(raw_roots) + [final.parent]
    need = [m for m in models if not _raw_files(roots, m)]
    if need and export_missing:
        work = final.parent / '_vehicle_poses_raw'
        work.mkdir(parents=True, exist_ok=True)
        nf = work / 'names.json'
        nf.write_text(json.dumps(need), encoding='utf8')
        say('vehicle poses: reading the bones of %d models from the game (Greyhound, XMODEL_BIN with bones)' % len(need))
        try:
            from . import world
            _c, gh = world._mapkit()
            code, out, err = gh.run(['assets', 'export', '--type', 'model', '--names-file', str(nf), '--bo4-name-database', gh.NAME_DB,
                                     '--model-format', 'xmodel-bin', '--all-lods', '--vertex-colors', '--no-model-images', '--export-root', str(work / 'raw'), '--json'], timeout=1800)
        except Exception as ex:          # noqa: BLE001
            say('!! vehicle poses: the bones could not be read from the game (%s: %s)' % (type(ex).__name__, ex))
        roots.append(work)
    hk = {}
    made = {}
    for model in models:
        raws = _raw_files(roots, model)
        g, gt, gm = _find_entry(bo3, model)
        if g is None:
            rep['left'].append('%s: no xmodel entry in the package GDTs' % model)
            continue
        if not raws:
            rep['left'].append('%s: its bones could not be read (no raw XMODEL_BIN with bones; the game must be running): left in its resting pose' % model)
            continue
        hk[model] = (g, gm.group(0), raws)
    text_new = text
    edits = []
    for i, e, keys, hits in jobs:
        kh = key_hash(keys)
        p = e['Properties']
        for s, t, model in hits:
            if model not in hk:
                continue
            new_name = (model[:63 - 14] + '_pose_' + kh)
            if new_name not in made:
                g, entry, raws = hk[model]
                files = re.findall(r'"([^"\n]+\.xmodel_bin)"', entry, re.I)
                ok, moved_any, why = True, 0, []
                outs = {}
                for f in files:
                    rel = f.replace('\\\\', '\\')
                    src = bo3 / 'model_export' / rel
                    if not src.is_file():
                        ok = False
                        why.append('%s is missing' % rel)
                        break
                    conv = src.read_bytes()
                    res = None
                    for r in raws:
                        res = pose_converted(conv, r.read_bytes(), keys)
                        if res[0] is not None or res[4] in ('no posed bone in this model', 'the posed bones move no vertex of this model'):
                            break
                    new, matched, unmatched, moved, w = res
                    if new is None and w not in ('no posed bone in this model', 'the posed bones move no vertex of this model'):
                        ok = False
                        why.append('%s: %s' % (rel, w))
                        break
                    outs[rel] = new or conv          # a level the keys do not move is copied as it is
                    moved_any += moved
                if not ok or not moved_any:
                    rep['left'].append('%s at %s: %s' % (model, p.get('origin'), '; '.join(why) or 'the keys move no vertex of it'))
                    continue
                folder = re.escape(model)
                for rel, data in outs.items():
                    nrel = re.sub(r'(^|[\\/])%s([\\/])' % folder, lambda m_: m_.group(1) + new_name + m_.group(2), rel)
                    if nrel == rel:
                        nrel = str(Path(rel).parent / new_name / Path(rel).name)
                    dst = bo3 / 'model_export' / nrel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(data)
                new_entry = entry.replace('"%s" (' % model, '"%s" (' % new_name, 1)
                new_entry = re.sub(r'([\\/]{1,2})%s([\\/]{1,2})' % folder, lambda m_: m_.group(1) + new_name + m_.group(2), new_entry)
                gt = g.read_bytes().decode('utf-8-sig', errors='replace')
                end = gt.rstrip().rfind('}')
                body = new_entry if '\r\n' in gt else new_entry.replace('\r\n', '\n')
                g.write_bytes((b'\xef\xbb\xbf' if g.read_bytes().startswith(b'\xef\xbb\xbf') else b'') + (gt[:end] + body + gt[end:]).encode('utf8'))
                made[new_name] = dict(model=model, moved=moved_any, gdt=g.name)
            edits.append((s, t, model, new_name))
            rep['posed'].append(dict(vehicle=p.get('gdtasset'), preset=p.get('preset'), at=p.get('origin'), model=model, posed=new_name, keys=keys))
    for s, t, model, new_name in sorted(edits, reverse=True):
        blk = text_new[s:t].replace('"model" "%s"' % model, '"model" "%s"' % new_name, 1)
        text_new = text_new[:s] + blk + text_new[t:]
    # (2026-12-11) the PARTS hung on posed bones (wheels on steer / spin bones) get the bones' pose too, in every prefab that places them
    parts_posed = 0
    others = {pf: pf.read_bytes().decode('utf-8-sig', errors='replace') for pf in (bo3 / 'map_source' / '_prefabs').rglob('*.map') if pf != master}
    for i, e, keys, hits in jobs:
        p = e['Properties']
        sk = None
        for _s, _t, model in hits:
            for r in (hk.get(model) or (None, None, []))[2]:
                try:
                    cand = read(unpack(r.read_bytes()))
                except Exception:          # noqa: BLE001 - a raw file this reader does not take: the next
                    continue
                if any(find_bone(cand['names'], b) is not None for b in keys):
                    sk = cand
                    break
            if sk:
                break
        if sk is None:
            continue
        ang = p.get('angles') or [0, 0, 0]
        org = p.get('origin') or [e['Position'][k] for k in 'XYZ']
        text_new, done = pose_parts(text_new, org, ang, sk, keys, skip_models=set(made))
        parts_posed += len(done)
        for pf in list(others):
            others[pf], d2 = pose_parts(others[pf], org, ang, sk, keys, skip_models=set(made))
            if d2:
                parts_posed += len(d2)
                pf.write_bytes((b'\xef\xbb\xbf' if pf.read_bytes().startswith(b'\xef\xbb\xbf') else b'') + others[pf].encode('utf8'))
    rep['parts_posed'] = parts_posed
    if parts_posed:
        say('vehicle poses: %d parts hung on posed bones (steered / spun wheels) posed with them' % parts_posed)
    if edits or parts_posed:
        master.write_bytes((b'\xef\xbb\xbf' if bom else b'') + text_new.encode('utf8'))
    (final / 'report').mkdir(exist_ok=True)
    (final / 'report' / 'vehicle_poses.json').write_text(json.dumps(dict(rep, made=made), indent=1), encoding='utf8')
    say('vehicle poses: %d posed vehicles in the map; %d placements now use %d posed model copies (open doors, dropped tailgates, folded windshields)%s'
        % (len(todo), len(edits), len(made), ''.join('\n   !! LEFT IN THE RESTING POSE: ' + x for x in rep['left'])))
    return rep


def posed_points(data):
    """the vertex positions of an XMODEL_BIN (for checks)"""
    d = unpack(data)
    m = read(d)
    return np.array([struct.unpack_from('<3f', d, a) for a in m['vpos_at']], np.float64)
