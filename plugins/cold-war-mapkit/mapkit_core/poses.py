"""Vehicle bone poses set in the map (2026-12-06): posed copies of the models they move, for the viewer.

Cold War's level designers pose a vehicle with keys on its `vehicleassembly` entity:
    br.<bone>  "pitch yaw roll"   the bone turned, in the bone's own frame (Radiant's angle order)
    bt.<bone>  "x y z"            the bone moved, in inches, in the bone's own frame
Nuketown: the semi trailer's four side doors swung open (br.tag_door_*_d0 "0 175 0" / "0 185 0") and its tailgate dropped
(br.tag_tailgate_d0 "0 112 0"); the cab's steered wheels; the M151's folded windshield. The model files and the game's placement rows
hold only the bind pose (the static trailer's mesh is byte-identical to the trailer body; every placement row ends -1, 0): the game
applies the keys when it draws. So every tool that exports the model gets the doors shut. This step bakes the keys into a posed copy
of each model they move, '<model>@pose_<hash>', and points those placements at it.

Which placements: a `static` / `vista` vehicle is an ordinary static model in the game's own list, at the entity's transform (the body and
the layers on top, e.g. the trailer's graffiti); a `dest` vehicle is spawned by the game and drawn from its assembly by the pack step,
which reads source/vehicle_poses.json written here.

Bone names: a key names a bone by text; bones Greyhound could not name are 'xstring_<fnv1a-60 of the name>', matched by hash.
"""
import hashlib
import json
import math
import re
import shutil
import struct
from pathlib import Path

import numpy as np

from .castlib import read_cast

M60 = (1 << 60) - 1
CM = 2.54          # CAST from Greyhound is in centimetres; keys and the viewer use inches
INCH = 1 / 2.54
FILE = 'vehicle_poses.json'
SIGN = 1.0          # the sense of a key's turn (checked on the trailer doors: see check_open())


def fnv60(s):
    h = 0xcbf29ce484222325
    for c in s.lower().encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & M60


def pose_keys(props):
    """{bone name: {'r': (pitch, yaw, roll) or None, 't': (x, y, z) or None}} from an entity's br. / bt. keys"""
    out = {}
    for k, v in (props or {}).items():
        m = re.match(r'^(br|bt)\.(.+)$', k)
        if not m:
            continue
        try:
            vals = [float(x) for x in str(v).replace(',', ' ').split()]
        except ValueError:
            continue
        if len(vals) != 3:
            continue
        e = out.setdefault(m.group(2), {'r': None, 't': None})
        e['r' if m.group(1) == 'br' else 't'] = tuple(vals)
    return out


def key_hash(keys):
    return hashlib.md5(json.dumps(keys, sort_keys=True).encode()).hexdigest()[:8]


def angles_matrix(p, y, r):
    """Radiant / IW angles (pitch, yaw, roll in degrees) -> 3x3: R = Rz(yaw) Ry(pitch) Rx(roll)"""
    p, y, r = (math.radians(a) for a in (p, y, r))
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return Rz @ Ry @ Rx


def quat_matrix(q):
    x, y, z, w = (float(v) for v in q)
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def mat4(R, t):
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = t
    return M


def skeleton(roots):
    """[(name, parent, local 4x4)] in file order (parents come first)"""
    out = []
    for r in roots:
        for n in r.walk():
            if n.kind == 'Bone':
                par = int(n.arr('p')[0]) if 'p' in n.props else -1
                if par >= 0x7FFFFFFF:
                    par = -1
                lp = n.arr('lp').reshape(-1) if 'lp' in n.props else np.zeros(3)
                lr = n.arr('lr').reshape(-1) if 'lr' in n.props else np.array([0, 0, 0, 1.0])
                out.append((n.str('n'), par, mat4(quat_matrix(lr), lp)))
    return out


def find_bone(names, want):
    low = [n.lower() for n in names]
    w = want.lower()
    if w in low:
        return low.index(w)
    hx = 'xstring_%x' % fnv60(want)
    if hx in low:
        return low.index(hx)
    return None


def skin_matrices(bones, keys, sign=None):
    """posed world x bind world inverse per bone; -> (S [n,4,4], matched {key bone: index}, unmatched [names])"""
    sign = SIGN if sign is None else sign
    names = [b[0] for b in bones]
    matched, unmatched, local_key = {}, [], {}
    for bn, kv in keys.items():
        i = find_bone(names, bn)
        if i is None:
            unmatched.append(bn)
            continue
        matched[bn] = i
        K = np.eye(4)
        if kv.get('r'):
            p, y, r = kv['r']
            K[:3, :3] = angles_matrix(sign * p, sign * y, sign * r)
        if kv.get('t'):
            K[:3, 3] = np.array(kv['t']) * CM
        local_key[i] = K
    n = len(bones)
    W, P = [None] * n, [None] * n
    for i, (_, par, L) in enumerate(bones):
        # the key turns the bone RELATIVE TO ITS PARENT, about its own origin: rotation' = key x rest, position' = rest + move.
        # Checked 12-06 on the semi trailer (sense_check.py / door_extents.py): the right-hand door bones are mirrored twice (180 about X
        # at the hinge and again at the door), so in the bone's own frame "185" swings them INTO the trailer; in the parent's frame all
        # four side doors open outward and the tailgate drops outward to a ramp, with one sign.
        if i in local_key:
            K = local_key[i]
            Lp = L.copy()
            Lp[:3, :3] = K[:3, :3] @ L[:3, :3]
            Lp[:3, 3] = L[:3, 3] + K[:3, 3]
        else:
            Lp = L
        W[i] = L if par < 0 else W[par] @ L
        P[i] = Lp if par < 0 else P[par] @ Lp
    S = np.stack([P[i] @ np.linalg.inv(W[i]) for i in range(n)]) if n else np.zeros((0, 4, 4))
    return S, matched, unmatched


def pose_mesh(n, S):
    """one CAST mesh node -> posed (vp, vn) in the file's units"""
    vp = n.arr('vp').astype(np.float64)
    vn = n.arr('vn').astype(np.float64) if 'vn' in n.props else None
    if 'wb' not in n.props or not len(S):
        return vp, vn
    mi = int(n.arr('mi')[0]) if 'mi' in n.props else 1
    wb = n.arr('wb').astype(np.int64).reshape(len(vp), mi)
    wv = n.arr('wv').astype(np.float64).reshape(len(vp), mi) if 'wv' in n.props else np.ones((len(vp), 1))
    M = np.einsum('vk,vkij->vij', wv, S[wb])          # blended 4x4 per vertex
    out = np.einsum('vij,vj->vi', M[:, :3, :3], vp) + M[:, :3, 3]
    if vn is not None:
        vn = np.einsum('vij,vj->vi', M[:, :3, :3], vn)
        vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-9)
    return out, vn


def pose_lod(path, keys, sign=None):
    """the viewer's mesh of one posed LOD file -> (info like models.lod_info, pos in inches, idx, matched, unmatched, moved vertices)"""
    roots = read_cast(Path(path).read_bytes())
    bones = skeleton(roots)
    S, matched, unmatched = skin_matrices(bones, keys, sign)
    tris = verts = surfaces = moved = 0
    P, I, base, mats = [], [], 0, []
    for r in roots:
        for n in r.walk():
            if n.kind == 'Material' and 'n' in n.props:
                try:
                    mats.append(n.str('n'))
                except Exception:          # noqa: BLE001
                    pass
            if n.kind == 'Mesh':
                vp0 = n.arr('vp')
                vp, _ = pose_mesh(n, S)
                moved += int((np.abs(vp - vp0).max(1) > 1e-3).sum())
                f = n.arr('f').astype(np.uint32).reshape(-1, 3)
                tris += len(f)
                verts += len(vp)
                surfaces += 1
                P.append(vp * INCH)
                I.append(f + base)
                base += len(vp)
    pos = np.concatenate(P).astype('<f4') if P else np.zeros((0, 3), '<f4')
    idx = np.concatenate(I).astype('<u4') if I else np.zeros((0, 3), '<u4')
    return dict(tris=tris, verts=verts, surfaces=surfaces, mats=sorted(set(mats))), pos, idx, matched, unmatched, moved


def most_detailed(folder):
    files = sorted(Path(folder).glob(Path(folder).name + '_LOD*.cast'), key=lambda p: int(re.search(r'_LOD(\d+)', p.name).group(1)))
    return files[-1] if files else None


def _ents(c):
    f = c.source / 'entities' / 'entitylist' / 'class_vehicleassembly.json'
    try:
        return json.loads(f.read_text(encoding='utf8'))
    except Exception:          # noqa: BLE001
        return []


def run(ctx):
    """the posed copies for the viewer (needs the game for the CAST export of the few models the keys move)"""
    from . import gh
    from .models import folder_key
    c = ctx.cache
    ents = [(i, e) for i, e in enumerate(_ents(c)) if pose_keys(e.get('Properties'))]
    if not ents:
        (c.source / FILE).write_text(json.dumps(dict(posed=[], note='no vehicle bone poses on this map')), encoding='utf8')
        return dict(posed_vehicles=0)
    inst = json.loads((c.source / 'instances.json').read_text(encoding='utf8'))
    cat = json.loads((c.source / 'catalog.json').read_text(encoding='utf8'))
    names, rows = inst['names'], inst['rows']
    asm_raw = json.loads((c.source / 'assemblies_raw.json').read_text(encoding='utf8')) if (c.source / 'assemblies_raw.json').exists() else {}
    base_of = lambda n: n.split('@pose_')[0]          # noqa: E731
    jobs = []          # (entity index, role, keys, [(kind, row index)] or None, [model names])
    for ei, e in ents:
        p = e['Properties']
        keys = pose_keys(p)
        o = np.array(p.get('origin') or [e['Position'][k] for k in 'XYZ'], float)
        role = p.get('role') or ''
        here = []
        for kind, rr in rows.items():
            for ri, r in enumerate(rr):
                if abs(r[1] - o[0]) < 2 and abs(r[2] - o[1]) < 2 and abs(r[3] - o[2]) < 2:
                    here.append((kind, ri))
        if here:
            mods = sorted({base_of(names[rows[k][ri][0]]) for k, ri in here})
        else:          # a dest vehicle: the pack draws its assembly's body part
            a = asm_raw.get(p.get('gdtasset')) or {}
            mods = sorted({pp['model_a'] for pp in a.get('parts', [])[:1] if pp.get('model_a')})
            # the part the pack picks follows the preset; pose every part model the assembly has, the pack uses the one it picks
            mods = sorted({pp['model_a'] for pp in a.get('parts', []) if pp.get('model_a')}) or mods
        jobs.append((ei, role, keys, here or None, mods))
    want = sorted({m for j in jobs for m in j[4]})
    work = c.work / 'poses_cast'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    nf = work / 'names.json'
    nf.write_text(json.dumps(want))
    ctx.progress(0, 2, 'Exporting the %d models the vehicle poses move...' % len(want))
    code, out, err = gh.export_models(str(nf), None, str(work / 'cast'))
    folders = {d.name.lower(): d for d in (work / 'cast').rglob('*') if d.is_dir() and any(d.glob('*_LOD*.cast'))}
    meshes = c.viewer / 'meshes'
    meshes.mkdir(parents=True, exist_ok=True)
    report, made = [], {}
    dest_map = {}
    for ei, role, keys, here, mods in jobs:
        kh = key_hash(keys)
        posed_names = {}
        for m in mods:
            d = folders.get(folder_key(m).lower())
            f = most_detailed(d) if d else None
            if f is None:
                report.append(dict(entity=ei, model=m, result='NOT EXPORTED by Greyhound: left in its resting pose'))
                continue
            info, pos, idx, matched, unmatched, moved = pose_lod(f, keys)
            if not matched or moved == 0:
                report.append(dict(entity=ei, model=m, result='no posed bone moves this model (keys %s)' % sorted(keys), unmatched=unmatched))
                continue
            pn = '%s@pose_%s' % (m, kh)
            if pn not in made:
                with open(meshes / (pn + '.bin'), 'wb') as fp:
                    fp.write(struct.pack('<4sII', b'PWG1', len(pos), idx.size))
                    fp.write(pos.tobytes())
                    fp.write(idx.tobytes())
                e0 = dict(cat.get(m) or {})
                e0['posed_from'] = m
                e0['pose'] = keys
                if pos.size:
                    e0['bmin'], e0['bmax'] = [float(x) for x in pos.min(0)], [float(x) for x in pos.max(0)]
                cat[pn] = e0
                made[pn] = dict(model=m, moved_vertices=moved, bones=sorted(matched), not_found=unmatched)
            posed_names[m] = pn
            report.append(dict(entity=ei, model=m, posed=pn, moved_vertices=moved, bones=sorted(matched), not_found=unmatched))
        if here:
            for kind, ri in here:
                n0 = base_of(names[rows[kind][ri][0]])
                pn = posed_names.get(n0)
                if pn:
                    if pn not in names:
                        names.append(pn)
                    rows[kind][ri][0] = names.index(pn)
        else:
            dest_map[str(ei)] = posed_names
    (c.source / 'instances.json').write_text(json.dumps(inst), encoding='utf8')
    (c.source / 'catalog.json').write_text(json.dumps(cat), encoding='utf8')
    (c.source / FILE).write_text(json.dumps(dict(dest=dest_map, report=report, made=made), indent=1), encoding='utf8')
    shutil.rmtree(work, ignore_errors=True)
    for r in report:
        ctx.log('pose: entity %s %s: %s' % (r['entity'], r['model'], r.get('posed') or r.get('result')))
    # a key is NOT FOUND only when no model of its vehicle has that bone (a wheel model has no door bones: that is not a miss)
    lost = []
    for ei, role, keys, here, mods in jobs:
        hit = {b for r in report if r['entity'] == ei for b in r.get('bones', [])}
        lost += ['entity %d: %s' % (ei, k) for k in sorted(keys) if k not in hit and not any(
            r['entity'] == ei and k not in (r.get('unmatched') or r.get('not_found') or []) and 'result' in r for r in report)]
    if lost:
        ctx.log('!! vehicle pose keys whose bone no model of the vehicle has (LEFT OUT): ' + '; '.join(lost))
    return dict(posed_vehicles=len(ents), posed_models=len(made), pose_lines=len(report), pose_keys_not_found=lost)


def check_open(cast_file, keys):
    """(the sense check) for the trailer: where the side-door vertices end up for SIGN +1 and -1: open doors must stand OUTSIDE the walls"""
    roots = read_cast(Path(cast_file).read_bytes())
    bones = skeleton(roots)
    res = {}
    for s in (1.0, -1.0):
        S, matched, _ = skin_matrices(bones, keys, s)
        ys, zs = [], []
        for r in roots:
            for n in r.walk():
                if n.kind == 'Mesh' and 'wb' in n.props:
                    vp0 = n.arr('vp')
                    vp, _ = pose_mesh(n, S)
                    mv = np.abs(vp - vp0).max(1) > 1e-3
                    ys.append(vp[mv, 1])
                    zs.append(vp[mv, 2])
        y = np.concatenate(ys) if ys else np.zeros(0)
        res[s] = dict(moved=int(len(y)), abs_y_min=float(np.abs(y).min()) if len(y) else None, abs_y_median=float(np.median(np.abs(y))) if len(y) else None)
    return res
