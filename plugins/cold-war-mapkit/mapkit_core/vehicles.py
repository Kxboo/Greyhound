"""Vehicle assemblies (pool 0xD4): which part models a vehicle entity is built from, and its material list.

Reads the assembly records the map's vehicleassembly entities point at (by gdtasset name). The part models are added to
the model export list so the viewer can place them. Layout was measured on the current Cold War build.
"""
import json
import struct

from . import gh
from .common import M60, fnv64, hash_variants, read_json, write_json
from .world import material_name_table

POOL_ASM, POOL_XMODEL = 0xD4, 0x6


def model_name_table():
    code, out, err = gh.run(['assets', 'list', '--type', 'model', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=900)
    H = {}
    for a in gh.json_result(out).get('assets', []):
        n = a['name']
        if n.startswith('xmodel_'):
            try:
                H[int(n.split('_', 1)[1], 16) & M60] = n
            except ValueError:
                pass
        else:
            H[fnv64(n) & M60] = n
    return H


def entity_assets(cache):
    f = cache.source / 'entities' / 'entitylist' / 'class_vehicleassembly.json'
    rows = read_json(f, []) or []
    return rows


def run(ctx):
    c, p, pools = ctx.cache, ctx.proc, ctx.pools
    ents = entity_assets(c)
    names = sorted({e['Properties'].get('gdtasset') for e in ents if e.get('Properties', {}).get('gdtasset')})
    if not names:
        write_json(c.source / 'assemblies_raw.json', {})
        return dict(assemblies=0, note='no vehicle assemblies on this map')
    r = pools[POOL_ASM]
    ptr, sz, cnt = int(r['pool_ptr'], 16), int(r['asset_size']), int(r['pool_size'])
    blob = p.read(ptr, sz * cnt)
    want = {}
    for n in names:
        for h in hash_variants(n):
            want[h] = n
    found = {}
    for rec in range(cnt):
        h = struct.unpack_from('<Q', blob, rec * sz)[0]
        if h in want:
            found[want[h]] = (rec, ptr + rec * sz, blob[rec * sz:(rec + 1) * sz])
    HM, HMat = model_name_table(), material_name_table()
    ranges = []
    for i, row in pools.items():
        s, e = int(row['pool_ptr'], 16), int(row['pool_ptr'], 16) + int(row['asset_size']) * int(row['pool_size'])
        ranges.append((s, e, i, int(row['asset_size'])))

    def ref(a):
        for s, e, i, asz in ranges:
            if s <= a < e:
                rec = (a - s) // asz
                return i, struct.unpack('<Q', p.read(s + rec * asz, 8))[0]
        return None

    def model_name(a):
        x = ref(a) if a else None
        if not x:
            return None
        return HM.get(x[1] & M60) or 'xmodel_%x' % (x[1] & M60)

    out = {}
    for name, (slot, addr, b) in found.items():
        q = struct.unpack('<27Q', b)
        N = q[6]
        ps = [q[i] for i in range(7, 19, 2)]
        if not (0 < N < 64):
            continue
        a0 = struct.unpack('<%dQ' % (9 * N), p.read(ps[0], 72 * N))
        a1 = struct.unpack('<%dQ' % (8 * N), p.read(ps[1], 64 * N))
        a3 = struct.unpack('<%dQ' % (8 * N), p.read(ps[3], 64 * N))
        mc, mp = q[20], q[21]
        mats = []
        if mc and mc < 4096:
            for x in struct.unpack('<%dQ' % mc, p.read(mp, 8 * mc)):
                rr = ref(x) if x else None
                mats.append(HMat.get(rr[1] & M60) if rr else None)
        parts = []
        for e in range(N):
            aux = ref(a3[e * 8 + 4]) if a3[e * 8 + 4] else None
            parts.append(dict(index=e, part_name_hash=hex(a0[e * 9]), model_a=model_name(a1[e * 8 + 3]), model_b=model_name(a3[e * 8 + 3]),
                              aux_ref=dict(pool=aux[0], hash=hex(aux[1])) if aux else None))
        out[name] = dict(slot=slot, address=hex(addr), name_hash=hex(struct.unpack('<Q', b[:8])[0]), parts=parts,
                         materials=[m for m in mats if m])
    write_json(c.source / 'assemblies_raw.json', out)
    return dict(assemblies=len(out), assembly_names_requested=len(names),
                part_models=len({p_['model_a'] for a in out.values() for p_ in a['parts'] if p_['model_a']}))
