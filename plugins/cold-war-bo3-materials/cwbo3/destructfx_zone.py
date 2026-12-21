r"""The lights Cold War's destructible props play while they are whole (police light bars, hazard blinkers, head and tail lights), read
from the map's zone. Offline: the game is not needed. Run by cwbo3/destructfx.py with the offline toolkit's folder first:

    python -I destructfx_zone.py <toolkit folder> <zone name> <entity list folder> <instances.json> <out.json>

What the game does (decoded 2026-12-03 on mp_miami, see knowledge/vehicle_lights_and_spinning_props.md):
* A script_model with a "destructibledef" key is a destructible: the game builds it from that asset (zone asset type 4). The model it shows is
  the entity's own "model"; the same model can carry different destructibles (mp_miami: one Soap & Suds van flashes, three do not).
* The destructible record is a header and pieces of 0x258 bytes. A piece's field at +0x50 is the effect the piece plays while it is whole:
  {u64 effect (asset ref, type 51 = fx), u32 the piece's bone, u32 the effect's own tag (0 = the piece's bone)}. On mp_miami every effect a
  destructible names sits in that field (20 of 20, 5 of 30 destructibles), and every one of them is a looping light.
* A bone id is looked up in the entity model's skeleton first, then in the skeletons of the models its attachment table hangs on it (the
  police light bar is an attached model: its tags carry the siren effects). Same lookups as cw_vehicles.py.
* The entity is placed with the exact transform of the Map Kit's capture (instances.json, kind 'entity'), matched by model and position; the
  rounded "origin" / "angles" keys of the entity are used only when no capture row matches (said per row).
A row that does not decode is said and left out. Nothing is guessed from a name.
"""
import json
import math
import os
import struct
import sys

M60 = (1 << 60) - 1
DESTRUCTIBLE_TYPE, MODEL_TYPE, FX_TYPE = 4, 6, 51
PIECE, PIECE_FX = 0x258, 0x50


def fnv60(name):
    v = 0xcbf29ce484222325
    for c in name.lower().encode():
        v = ((v ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return v & M60


def zone_strings(raw):
    """the zone's script strings by id (the bone and tag ids index them). Cold War stores many of them scrambled: only plain ones are
    returned, as names to show; a missing name changes nothing."""
    try:
        n = struct.unpack_from('<Q', raw, 0)[0]
        if not 0 < n < 200000:
            return {}
        o = 0x40
        while struct.unpack_from('<Q', raw, o)[0] == 0xFFFFFFFFFFFFFFFF:
            o += 8
        out = {}
        for i in range(n):
            e = raw.find(b'\0', o)
            if e < 0:
                break
            s = bytes(raw[o + 3:e]) if e - o > 3 else b''
            if s.startswith((b'tag_', b'j_')) and all(32 <= c < 127 for c in s):
                out[i] = s.decode()
            o = e + 1
        return out
    except struct.error:
        return {}


def main():
    probe, zone, ents_dir, inst_file, out_file = sys.argv[1:6]
    sys.path.insert(0, probe)
    import numpy as np
    import cw_pzones as Z
    from cw_vehicles import Vehicles, quat_axes, basis, under, cod_angles
    pz = next((z for z in Z.PZones(names=[zone]).zones), None)
    if pz is None:
        sys.exit('zone %s is not prepared on this PC' % zone)
    V = Vehicles(pz)
    pos, T = np.asarray(pz.pos), np.asarray(pz.T)
    ends = np.sort(pos[pos >= 0])
    heads = {}
    for j in np.nonzero(pos >= 0)[0]:
        t = int(T[j])
        if t in (DESTRUCTIBLE_TYPE, MODEL_TYPE):
            heads.setdefault((t, pz.u64(int(pos[j])) & M60), int(j))
    names = zone_strings(pz.raw)

    def record_end(p):
        k = int(np.searchsorted(ends, p, side='right'))
        return int(ends[k]) if k < len(ends) else len(pz.raw)

    inst = json.load(open(inst_file, encoding='utf8'))
    inames = inst.get('names') or []
    by_hash = {fnv60(n): n for n in inames}
    ent_rows = [r for r in (inst.get('rows') or {}).get('entity') or []]

    ents = []
    for f in sorted(os.listdir(ents_dir)):
        if f.endswith('.json'):
            for e in json.load(open(os.path.join(ents_dir, f), encoding='utf8')):
                p = e.get('Properties') or {}
                if p.get('destructibledef'):
                    ents.append(p)
    out = dict(schema='cw-destructible-fx-v1', zone=zone, entities=len(ents), destructibles={}, placements=[], left_out=[])
    skel_cache, att_cache = {}, {}

    def skeleton(m):
        if m not in skel_cache:
            skel_cache[m] = V.skeleton(m) or {}
        return skel_cache[m]

    def find_tag(model, tag):
        """tag id -> (position, axes) in the model's space, through the model's own skeleton or one of its attached models'"""
        sk = skeleton(model)
        if tag in sk:
            o, ax = sk[tag]
            return (np.asarray(o, float), np.asarray(ax, float)), 'the model\'s skeleton'
        if model not in att_cache:
            att_cache[model] = V.attachments(model)
        for r in att_cache[model]:
            csk = skeleton(r['model'])
            if tag not in csk:
                continue
            if r['bone'] == 0:
                at = (np.zeros(3), np.eye(3))
            elif r['bone'] in sk:
                at = (np.asarray(sk[r['bone']][0], float), np.asarray(sk[r['bone']][1], float))
            else:
                continue
            child = under((np.asarray(r['offset'], float), basis(r['angles'])), at)
            o, ax = csk[tag]
            return under((np.asarray(o, float), np.asarray(ax, float)), child), 'attached model %s' % V.model_name(r['model'])
        return None, None

    for p in ents:
        dname = p['destructibledef']
        d = heads.get((DESTRUCTIBLE_TYPE, fnv60(dname)))
        org = [float(x) for x in p.get('origin') or (0, 0, 0)]
        if d is None:
            out['left_out'].append(dict(destructible=dname, origin=org, why='the destructible is not in this zone'))
            continue
        R = int(pos[d]); E = record_end(R)
        fx = []
        for o in range(R, E - 15):
            q = pz.u64(o)
            if q >> 60 != 4 or q & 0x0FFFFFFF00000000 or not q & 0xFFFFFFFF:
                continue
            k = pz.eref(q)
            if k is None or k < 0 or int(T[k]) != FX_TYPE or pos[k] < 0:
                continue
            a, b = struct.unpack_from('<II', pz.raw, o + 8)
            h = pz.u64(int(pos[k]))
            fx.append(dict(offset=o - R, field=(o - R) % PIECE, effect='%016x' % h, piece_bone=a, fx_tag=b))
        out['destructibles'][dname] = dict(size=E - R, effects=fx)
        if not fx:
            continue
        mh = p.get('model')
        try:
            mh = int(str(mh), 16) & M60 if str(mh).startswith('0x') else fnv60(str(mh))
        except ValueError:
            mh = None
        model = heads.get((MODEL_TYPE, mh)) if mh is not None else None
        mname = by_hash.get(mh) if mh is not None else None
        if model is None:
            out['left_out'] += [dict(destructible=dname, origin=org, effect=x['effect'], why='the entity\'s model %s is not in this zone' % p.get('model')) for x in fx]
            continue
        # the exact transform: the capture's entity row of this model nearest the rounded origin key
        best = None
        if mname in inames:
            ni = [i for i, n in enumerate(inames) if n == mname]
            for r in ent_rows:
                if r[0] in ni:
                    dd = math.dist(r[1:4], org)
                    if dd < 3.0 and (best is None or dd < best[0]):
                        best = (dd, r)
        if best is not None:
            eo, eax, how = np.asarray(best[1][1:4], float), quat_axes(*best[1][4:8]), 'capture row'
        else:
            eo, eax, how = np.asarray(org, float), basis(p.get('angles') or (0, 0, 0)), 'rounded origin / angles keys (no capture row matched)'
        for x in fx:
            if x['field'] != PIECE_FX:
                out['left_out'].append(dict(destructible=dname, origin=org, effect=x['effect'],
                                            why='the effect is in another field of the destructible (+%#x, not a piece\'s looping light): not decoded, not placed' % x['offset']))
                continue
            tag = x['fx_tag'] or x['piece_bone']
            local, src = find_tag(model, tag)
            if local is None:
                out['left_out'].append(dict(destructible=dname, origin=org, effect=x['effect'], tag=tag,
                                            why='tag %d is in neither the model\'s skeleton nor an attached model\'s' % tag))
                continue
            wo, wax = under(local, (eo, eax))
            out['placements'].append(dict(destructible=dname, model=mname or V.model_name(model), effect=x['effect'], tag=tag, tag_name=names.get(tag, ''),
                                          tag_from=src, piece_bone=x['piece_bone'], piece_bone_name=names.get(x['piece_bone'], ''),
                                          origin=[round(float(v), 4) for v in wo], angles=cod_angles(wax), entity_origin=org, transform=how))
    json.dump(out, open(out_file, 'w', encoding='utf8'), indent=1)
    print(json.dumps(dict(entities=len(ents), with_effects=sum(1 for v in out['destructibles'].values() if v['effects']), placements=len(out['placements']),
                          left_out=len(out['left_out']))))


if __name__ == '__main__':
    main()
