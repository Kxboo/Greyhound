"""Pack step: turn the decoded data into the files the viewer reads (scene.json, inst.bin, entities, markers, assemblies)."""
import ast
import collections
import glob
import json
import math
import os
import struct
from pathlib import Path

import numpy as np

from . import lods
from .common import read_json, write_json

LIMIT = 65536   # BO3 static model limit, measured by compiling a test map


def model_class(n):
    l = n.lower()
    if 'fxanim' in l or l.endswith('_smod') or (l.endswith('_mod') and 'anim' in l):
        return 'animated'
    if any(k in l for k in ('foliage', 'grass', 'brush', 'bush', 'yucca', 'palm', 'weed', 'tumble')):
        return 'foliage'
    if 'shingle' in l:
        return 'shingles'
    if 'debris' in l or 'rubble' in l or 'splinter' in l:
        return 'debris'
    if l.startswith('veh_'):
        return 'vehicle'
    return 'other'


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


def euler_quat(pitch, yaw, roll):
    qz = [0, 0, math.sin(math.radians(yaw) / 2), math.cos(math.radians(yaw) / 2)]
    qy = [0, math.sin(math.radians(pitch) / 2), 0, math.cos(math.radians(pitch) / 2)]
    qx = [math.sin(math.radians(roll) / 2), 0, 0, math.cos(math.radians(roll) / 2)]
    return _qmul(_qmul(qz, qy), qx)


SUF = {'blk': 'black', 'ylw': 'yellow', 'blu': 'blue', 'org': 'orange', 'wht': 'white', 'red': 'red', 'gry': 'grey'}


def paint_variants(mats):
    return sorted({SUF[m.rsplit('_', 1)[-1]] for m in mats if m.rsplit('_', 1)[-1] in SUF and 'paint' in m})


def pick_part(asm, preset):
    """Part of the assembly that matches the entity's preset (a paint colour), else part 0."""
    preset = (preset or '').lower()
    for p in asm['parts']:
        if preset and preset in p.get('paint_variants', []):
            return p, True
    for p in asm['parts']:
        if preset and any(preset in g.lower() for g in p.get('graffiti', [])):
            return p, True
    return asm['parts'][0], False


def build_entities(c):
    ents = []
    base = c.source / 'entities'
    for sub in ('entitylist', 'triggers'):
        for f in glob.glob(str(base / sub / 'class_*.json')):
            cls = os.path.basename(f)[6:-5]
            for e in read_json(f, []):
                p = e.get('Position')
                pr = e.get('Properties') or {}
                if not p:
                    continue
                a = e.get('SourceAngles') or {'X': 0, 'Y': 0, 'Z': 0}
                ents.append(dict(cls=cls, grp=sub, x=p['X'], y=p['Y'], z=p['Z'], pitch=a['X'], yaw=a['Y'], roll=a['Z'],
                                 ref=e.get('raw_reference_u32'),
                                 name=str(pr.get('targetname') or pr.get('script_noteworthy') or pr.get('model') or '')[:40]))
    return ents


def build_markers(c, vehicle_ents):
    out = dict(fx=[], lights=[], probes=[], vehicles=[], scenes=[])
    for r in read_json(c.source / 'fx_placements.json', []) or []:
        p = r.get('CandidatePosition')
        if p:
            out['fx'].append(p)
    for r in read_json(c.source / 'light_placements.json', []) or []:
        o = (r.get('BO3') or {}).get('origin')
        if o:
            out['lights'].append(o)
    for r in read_json(c.source / 'reflection_probes.json', []) or []:
        o = (r.get('BO3') or {}).get('origin')
        if o:
            out['probes'].append(o)
    for e in vehicle_ents:
        p = e.get('Position')
        if p:
            out['vehicles'].append([p['X'], p['Y'], p['Z']])
    return out


def run(ctx):
    c = ctx.cache
    v = c.viewer
    v.mkdir(parents=True, exist_ok=True)
    cat = read_json(c.source / 'catalog.json', {}) or {}
    inst = read_json(c.source / 'instances.json', {}) or {}
    names, rows = inst.get('names', []), inst.get('rows', {})

    def resolve(n):
        if n in cat and cat[n] and 'lods' in cat[n]:
            return n
        # a baked prefab kept under its full name by an older read (*x.map_<id>_16); not just any name that starts with x (x_02 is another model)
        alias = [k for k in cat if k.lstrip('*').startswith(n + '.map_') and cat[k] and 'lods' in cat[k]]
        return alias[0] if alias else None

    by = collections.defaultdict(list)
    cellby = collections.defaultdict(list)   # per placement: streaming cell id and anchor flag (same order as `by`)
    missing = collections.Counter()
    unexported = []
    res = {i: resolve(n) for i, n in enumerate(names)}
    for kind, rr in rows.items():
        for r in rr:
            n = res.get(r[0])
            if not n:
                missing[names[r[0]]] += 1
                unexported.append(dict(name=names[r[0]], x=r[1], y=r[2], z=r[3]))
                continue
            by[(n, kind)].append(r[1:9])
            cellby[(n, kind)].append((r[9], r[10]) if len(r) > 10 else (-1, 0))
    # vehicle assemblies -> one component model per vehicleassembly entity
    asm_raw = read_json(c.source / 'assemblies_raw.json', {}) or {}
    asm_view = []
    veh_ents = read_json(c.source / 'entities' / 'entitylist' / 'class_vehicleassembly.json', []) or []
    for name, a in asm_raw.items():
        parts = []
        for p in a['parts']:
            mats = ((cat.get(p['model_a']) or {}).get('lods') or [{}])[0].get('mats', []) if cat.get(p['model_a']) else []
            parts.append(dict(index=p['index'], part_name_hash=p['part_name_hash'], model_a=p['model_a'], model_b=p['model_b'],
                              aux_ref=p['aux_ref'], paint_variants=paint_variants(mats),
                              graffiti=sorted(m for m in mats if 'graffiti' in m)[:3]))
        asm_view.append(dict(name=name, slot=a['slot'], name_hash=a['name_hash'], parts=parts, materials=a.get('materials', []), entities=[]))
    asm_by_name = {a['name']: a for a in asm_view}
    asm_rows = collections.defaultdict(list)
    # (2026-12-06) vehicle poses (poses.py): a dest vehicle's body drawn posed when its map entry turns bones (open doors, folded windshield)
    vposes = (read_json(c.source / 'vehicle_poses.json', {}) or {}).get('dest', {})
    skipped_static = 0
    for ei, e in enumerate(veh_ents):
        pr = e.get('Properties', {})
        a = asm_by_name.get(pr.get('gdtasset'))
        if not a or not a['parts']:
            continue
        # (2026-12-06) a 'static' / 'vista' vehicle is already an ordinary static model in the game's own list, at this transform
        # (Nuketown: 4 sedans + the semi trailer). Drawing its assembly body too put two identical meshes in one place (z-fighting).
        if (pr.get('role') or '') in ('static', 'vista') and any(abs(r[1] - e['Position']['X']) < 2 and abs(r[2] - e['Position']['Y']) < 2
                                                                  and abs(r[3] - e['Position']['Z']) < 2 for r in rows.get('static', [])):
            skipped_static += 1
            continue
        part, mapped = pick_part(a, pr.get('preset'))
        a['entities'].append(dict(preset=pr.get('preset') or '', part=part['index'], mapped=mapped))
        name = (vposes.get(str(ei)) or {}).get(part['model_a']) or part['model_a']
        n = resolve(name) if name else None
        if not n:
            continue
        ang = pr.get('angles') or [0, 0, 0]
        ang = ast.literal_eval(ang) if isinstance(ang, str) else ang
        q = euler_quat(*ang)
        P = e['Position']
        asm_rows[n].append([P['X'], P['Y'], P['Z'], q[0], q[1], q[2], q[3], 1.0])
    for n, rr in asm_rows.items():
        by[(n, 'assembly')] = rr
    write_json(v / 'assemblies.json', asm_view)

    models, blob, off = [], [], 0
    cell_blob = []
    for key in sorted(by, key=lambda k: -len(by[k])):
        n, src = key
        a = np.array(by[key], '<f4')
        ci = cat[n]
        models.append(dict(name=n, source=src, cls='vehicle' if src == 'assembly' else model_class(n), count=len(a), offset=off,
                           surfaces=ci['lods'][0]['surfaces'], tris0=ci['lods'][0]['tris'], trisLow=ci['lods'][-1]['tris'],   # tris0: file _LOD0 (simplest); trisLow: the stored mesh (most detailed). Names kept for the viewers
                           
                           lods=len(ci['lods']), imageMB=0))
        blob.append(a.tobytes())
        cc = np.array(cellby[key], '<i4').reshape(-1, 2)
        cell_blob.append(np.where(cc[:, 0] < 0, -1, cc[:, 0] * 2 + cc[:, 1]).astype('<i4').tobytes())
        off += len(a)
    (v / 'inst.bin').write_bytes(b''.join(blob))
    # cells.bin: one i32 per placement in inst.bin order: -1 none, else cell*2 + (1 if this is the cell's stand-in)
    allc = b''.join(cell_blob)
    anchors = sum(1 for i in range(len(allc) // 4) if struct.unpack_from('<i', allc, i * 4)[0] >= 0 and struct.unpack_from('<i', allc, i * 4)[0] & 1)
    if anchors:
        (v / 'cells.bin').write_bytes(allc)
    elif (v / 'cells.bin').exists():
        (v / 'cells.bin').unlink()
    stand_ins = anchors
    # play area: middle of the non-foliage placements
    pts = []
    for m in models:
        if m['cls'] != 'foliage':
            pts.append(np.array(by[(m['name'], m['source'])], '<f4')[:, :2])
    if pts:
        P2 = np.concatenate(pts)
        x0, y0 = np.percentile(P2, 2, axis=0)
        x1, y1 = np.percentile(P2, 98, axis=0)
        play = [float(round(x0, -2)), float(round(y0, -2)), float(round(x1, -2)), float(round(y1, -2))]
    else:
        play = [-2000, -2000, 2000, 2000]
    sp_tris, sp_n = 0, 0
    if (v / 'splines.bin').exists():
        _, nv, ni = struct.unpack('<4sII', (v / 'splines.bin').read_bytes()[:12])
        sp_tris = ni // 3
    sp_n = len(read_json(c.source / 'spline_models.json', []) or [])
    wg = read_json(v / 'world_groups.json', {}) or {}
    cm = read_json(v / 'collision_models.json', []) or []
    ci = (v / 'collision_instances.bin').stat().st_size // 36 if (v / 'collision_instances.bin').exists() else 0
    world = dict(surfaces=len(wg.get('surfaces', [])), triangles=sum(s['tris'] for s in wg.get('surfaces', [])), materials=len(wg.get('materials', [])))
    scene = dict(world=world, collision=dict(models=len(cm), instances=int(ci)), models=models, total=sum(m['count'] for m in models), splines=sp_n, spline_tris=int(sp_tris), missing=dict(missing),
                 play=play, limit=LIMIT)
    write_json(v / 'scene.json', scene)
    nig = set((read_json(c.source / 'models_not_in_game.json', {}) or {}).get('models') or [])          # gamefiles.check: Cold War ships no model for these
    for u in unexported:
        u['not_in_game'] = u['name'] in nig
    write_json(v / 'unexported.json', unexported)
    ents = build_entities(c)
    write_json(v / 'entities.json', ents)
    write_json(v / 'markers.json', build_markers(c, veh_ents))
    if not (v / 'splines.bin').exists():   # maps without splines: an empty mesh so the viewer still loads
        (v / 'splines.bin').write_bytes(struct.pack('<4sII', b'PWG1', 0, 0))
    counts = dict(stand_in_models=stand_ins, rigid_placements=scene['total'], model_groups=len(models), entities=len(ents), unexported_placements=sum(1 for u in unexported if not u['not_in_game']),
                  placements_of_models_not_in_game=sum(1 for u in unexported if u['not_in_game']), play_area=play,
                  vehicles_already_static=skipped_static, vehicles_posed_dest=sum(1 for v_ in vposes.values() if v_))
    def scaled(lo, hi):   # the bar must not reach 100% before the step is really finished: tiers fill 0-70%, the mesh pack 70-98%
        return lambda d, t, msg: ctx.progress(int(1000 * (lo + (hi - lo) * d / max(t, 1))), 1000, msg)
    counts.update(lods.build(v, models, progress=scaled(0.0, 0.70)))
    part_models = sorted({p['model_a'] for a in asm_view for p in a['parts'] if p.get('model_a')} | {p['model_b'] for a in asm_view for p in a['parts'] if p.get('model_b')})
    counts.update(lods.write_meshpack(v, models, part_models, progress=scaled(0.70, 0.98)))
    return counts
