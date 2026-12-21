"""Volume decals of the loaded map, read from the running game (read-only) -> <cache>/source/volume_decals.json.

Where they are (mp_sm_vault, 2026-11-28; the gfx_map asset of pool 0x1B, as world.py reads it):
    +0x578 u32  number of volume decals
    +0x580 ->   records, 216 bytes each: BO4's GfxVolumeDecal layout (Greyhound tools/black_ops_4/decals/export_bo3.py decode_record)
                +0x00 two floats (meaning unknown)  +0x08 u8 hidden  +0x0C axes (3 x 3 floats)  +0x30 origin  +0x3C world-to-local (3x3 + translation)
                +0x6C half extents  +0x78 edge feather (runtime: 1 - the editor value)  +0x84 reveal atlas rect (x, y, w, h in 0..1)
                +0x94 U of the four corners  +0xA4 V of the four corners  +0xB8 -> material  +0xC0 -> forward material  +0xC8 u32 priority (1..22)
                +0xCC u32 target name  +0xD0 f32 facing threshold (cosine)
    +0x588 ->   one u64 per decal, 0 or 1 (meaning not known yet: kept as 'side')
    +0x590 ->   the reveal atlas image (R8): +0x28 -> its loaded pixels, +0x98 u32 byte size, +0x9C u32 format, +0xA0 u16 width, +0xA2 u16 height

The table is read twice and kept only when both reads agree. Every record is checked (unit axes, world-to-local agreeing with the axes and origin,
material pointer inside the material pool); a table that does not pass is NOT saved, and why is said. When the table is not at +0x578 on a map,
the offsets 0x18 before / after are tried (the BO4 header has it 0x18 earlier); the offset used is written in the file.
"""
import base64
import math
import struct
import time
from pathlib import Path

from .common import M60, write_json

POOL_GFX_MAP, POOL_MATERIAL, POOL_IMAGE = 0x1B, 0xA, 0x10
RECORD = 216
OFFSETS = (0x578, 0x560, 0x590)          # the CW offset first; the BO4 one and the other side of it only when the first does not check out
SCHEMA = 'cw-volume-decals-v1'


def _pool(pools, index):
    r = (pools or {}).get(index)
    if not r:
        return None
    return int(r['pool_ptr'], 16), int(r['asset_size']), int(r['pool_size'])


def _in(pool, v):
    if pool is None:
        return False
    b, s, n = pool
    return b <= v < b + s * n and (v - b) % s == 0


def decode(raw, i):
    r = raw[i * RECORD:(i + 1) * RECORD]
    f = lambda o, n: list(struct.unpack_from('<%df' % n, r, o))          # noqa: E731
    axes, m = f(0x0C, 9), f(0x3C, 12)
    return dict(index=i, head=f(0x00, 2), hidden=r[8], flags_8=r[8:12].hex(), axes=[axes[0:3], axes[3:6], axes[6:9]], origin=f(0x30, 3),
                world_to_local=dict(matrix=[m[0:3], m[3:6], m[6:9]], translation=m[9:12]), half_extents=f(0x6C, 3), edge_feather=f(0x78, 3),
                atlas_rect=f(0x84, 4), u_corners=f(0x94, 4), v_corners=f(0xA4, 4), unknown_b4=r[0xB4:0xB8].hex(),
                material_ptr=struct.unpack_from('<Q', r, 0xB8)[0], forward_material_ptr=struct.unpack_from('<Q', r, 0xC0)[0],
                priority=struct.unpack_from('<I', r, 0xC8)[0], target_name=struct.unpack_from('<I', r, 0xCC)[0], angle_threshold_cos=f(0xD0, 1)[0],
                tail=r[0xD4:0xD8].hex())


def check(d, mat_pool):
    """-> why this record does not look like a volume decal, or None"""
    vals = [x for row in d['axes'] for x in row] + d['origin'] + d['half_extents'] + d['edge_feather'] + d['atlas_rect']
    if not all(math.isfinite(x) for x in vals):
        return 'non-finite numbers'
    ax = d['axes']
    if max(abs(sum(ax[a][k] * ax[b][k] for k in range(3)) - (a == b)) for a in range(3) for b in range(3)) > 2e-3:
        return 'axes are not a rotation'
    h = d['half_extents']
    if min(h) <= 0 or max(h) > 1e6:
        return 'half extents out of range %r' % (h,)
    w2l = d['world_to_local']
    rows, t = w2l['matrix'], w2l['translation']

    def loc(pt):
        return [sum(pt[k] * rows[k][j] for k in range(3)) + t[j] for j in range(3)]
    tol = max(.03, max(h) * .0002) + 1e-4 * max(abs(x) for x in d['origin'])
    if max(abs(x) for x in loc(d['origin'])) > tol:
        return 'world-to-local does not map the origin to 0'
    for a in range(3):
        pt = [d['origin'][k] + ax[a][k] * h[a] for k in range(3)]
        if max(abs(x - (h[a] if j == a else 0)) for j, x in enumerate(loc(pt))) > tol:
            return 'world-to-local disagrees with axis %d' % a
    if not _in(mat_pool, d['material_ptr']):
        return 'material pointer %#x is not in the material pool' % d['material_ptr']
    if d['forward_material_ptr'] and not _in(mat_pool, d['forward_material_ptr']):
        return 'forward material pointer %#x is not in the material pool' % d['forward_material_ptr']
    return None


def _read_table(p, hdr, off, mat_pool):
    count = struct.unpack_from('<I', hdr, off)[0]
    arr, side, atlas = struct.unpack_from('<QQQ', hdr, off + 8)
    if count == 0:
        return dict(count=0, offset=off, records=[], raw=b'', side=[], atlas_ptr=atlas, array_ptr=arr, side_ptr=side), None
    if not (0 < count < 200000) or not arr:
        return None, 'count %d / array %#x do not look like a table' % (count, arr)
    try:
        raw = p.read(arr, count * RECORD)
    except OSError as e:
        return None, 'records unreadable (%s)' % e
    if len(raw) != count * RECORD:
        return None, 'records read short'
    recs = [decode(raw, i) for i in range(count)]
    bad = [(d['index'], check(d, mat_pool)) for d in recs]
    bad = [b for b in bad if b[1]]
    if bad:
        return None, '%d of %d records do not check out (first: record %d, %s)' % (len(bad), count, bad[0][0], bad[0][1])
    sides = []
    if side:
        try:
            sides = list(struct.unpack('<%dQ' % count, p.read(side, count * 8)))
        except OSError:
            sides = []
    return dict(count=count, offset=off, records=recs, raw=raw, side=sides, atlas_ptr=atlas, array_ptr=arr, side_ptr=side), None


def _atlas(p, ptr, img_pool):
    """-> dict(width, height, format, name_hash, pixels_b64) or dict(note=...)"""
    if not ptr:
        return dict(note='the map has no reveal atlas pointer')
    if img_pool is not None and not _in(img_pool, ptr):
        return dict(note='the reveal atlas pointer %#x is not in the image pool' % ptr)
    try:
        r = p.read(ptr, 208)
    except OSError as e:
        return dict(note='the reveal atlas image record is unreadable (%s)' % e)
    lm, size, fmt = struct.unpack_from('<Q', r, 0x28)[0], struct.unpack_from('<I', r, 0x98)[0], struct.unpack_from('<I', r, 0x9C)[0]
    w, h = struct.unpack_from('<HH', r, 0xA0)
    out = dict(name_hash=hex(struct.unpack_from('<Q', r, 0)[0] & M60), width=w, height=h, format=fmt, loaded_size=size)
    if fmt != 61 or size != w * h:
        out['note'] = 'the reveal atlas is not the one-byte-per-pixel picture the maps checked have (format %d, %d bytes for %dx%d): its pixels are not kept' % (fmt, size, w, h)
        return out
    if not lm:
        out['note'] = 'the reveal atlas pixels are not loaded in the game'
        return out
    try:
        px = p.read(lm, size)
    except OSError as e:
        out['note'] = 'the reveal atlas pixels are unreadable (%s)' % e
        return out
    out['pixels_b64'] = base64.b64encode(px).decode('ascii')
    return out


def read(p, pools, names=None, say=print):
    """the running game -> the document saved as volume_decals.json (raises RuntimeError with the reason when nothing trustworthy was read)"""
    g = _pool(pools, POOL_GFX_MAP)
    if g is None:
        raise RuntimeError('the gfx_map pool (0x1B) is not in the pool list')
    mat_pool, img_pool = _pool(pools, POOL_MATERIAL), _pool(pools, POOL_IMAGE)
    ptr, size = g[0], g[1]
    if size < 0x5A0:
        raise RuntimeError('gfx_map is %d bytes: too small for the volume decal table' % size)
    tables, why = [], []
    for attempt in range(2):          # two reads that must agree: a table the game is changing is not kept
        hdr = p.read(ptr, size)
        got = None
        for off in OFFSETS:
            t, w = _read_table(p, hdr, off, mat_pool)
            if t is not None and (t['count'] or off == OFFSETS[0]):
                got = t
                break
            why.append('+%#x: %s' % (off, w or 'empty'))
        if got is None:
            raise RuntimeError('the volume decal table was not found in gfx_map (%s)' % '; '.join(why[-len(OFFSETS):]))
        tables.append(got)
        if attempt == 0:
            time.sleep(0.5)
    a, b = tables
    if a['offset'] != b['offset'] or a['raw'] != b['raw'] or a['side'] != b['side']:
        raise RuntimeError('two reads of the volume decal table disagree (the game is still loading or changing the map): read again')
    t = a
    # material names: the 60-bit hash at +0 of each material record
    hashes = {}
    for d in t['records']:
        for k in ('material_ptr', 'forward_material_ptr'):
            v = d[k]
            if v and v not in hashes:
                hashes[v] = struct.unpack('<Q', p.read(v, 8))[0] & M60
    if names is None and hashes:
        from . import world
        names = world.material_name_table()
    names = names or {}
    unnamed = 0
    for d, side in zip(t['records'], t['side'] or [None] * t['count']):
        mh = hashes.get(d['material_ptr'])
        d['material_hash'] = hex(mh) if mh is not None else None
        d['material'] = names.get(mh) if mh is not None else None
        if mh is not None and d['material'] is None:
            d['material'] = 'xmaterial_%x' % mh          # the name Greyhound lists a material under when its name is not known
        if str(d['material'] or '').startswith('xmaterial_'):
            unnamed += 1
        fh = hashes.get(d['forward_material_ptr'])
        d['forward_material'] = (names.get(fh) or 'xmaterial_%x' % fh) if fh else None
        d['side'] = side
        d.pop('material_ptr')
        d.pop('forward_material_ptr')
    atlas = _atlas(p, t['atlas_ptr'], img_pool)
    if t['count'] and t['offset'] != OFFSETS[0]:
        say('volume decals: the table was at gfx_map +%#x on this map, not at +%#x' % (t['offset'], OFFSETS[0]))
    doc = dict(schema=SCHEMA, captured=time.strftime('%Y-%m-%d %H:%M:%S'), header_offset=hex(t['offset']), count=t['count'], record_bytes=RECORD,
               records=t['records'], atlas=atlas, unnamed_materials=unnamed,
               note='side: one u64 per decal (0/1) at gfx_map +%#x, meaning not known yet' % (t['offset'] + 0x10))
    return doc


def capture(ctx, source):
    """the placements step's hook: reads the table, saves <source>/volume_decals.json -> counts for the step (never raises)"""
    if ctx.pools is None:
        from . import gh
        ctx.pools = gh.list_pools(ctx.cache.work / 'gh_pools')
    doc = read(ctx.proc, ctx.pools, say=ctx.log)
    write_json(Path(source) / 'volume_decals.json', doc, indent=None)
    mats = {d['material'] for d in doc['records']}
    notes = []
    if doc['unnamed_materials']:
        notes.append('%d decals use a material whose name is not known (kept as xmaterial_<hash>)' % doc['unnamed_materials'])
    if doc['atlas'].get('note'):
        notes.append('reveal atlas: ' + doc['atlas']['note'])
    out = dict(volume_decals=doc['count'], volume_decal_materials=len(mats))
    out['volume_decals_note'] = ('%d volume decals, %d materials saved' % (doc['count'], len(mats))) + ('; ' + '; '.join(notes) if notes else '')
    ctx.log('volume decals: ' + out['volume_decals_note'])
    return out


def main(argv=None):
    """python -m mapkit_core.voldecals OUT_FOLDER [--pools FOLDER]: the table of the running game into OUT_FOLDER/volume_decals.json (a test)"""
    import argparse
    from . import gh
    from .common import process
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--pools', help='folder for the pool list (default OUT/../work/gh_pools)')
    a = ap.parse_args(argv)
    out = Path(a.out)
    pools = gh.list_pools(Path(a.pools) if a.pools else out.parent / 'work' / 'gh_pools')
    doc = read(process(), pools)
    write_json(out / 'volume_decals.json', doc, indent=None)
    from collections import Counter
    print('volume decals: %d at gfx_map %s; %d materials; atlas %s' % (doc['count'], doc['header_offset'], len({d['material'] for d in doc['records']}),
                                                                       {k: v for k, v in doc['atlas'].items() if k != 'pixels_b64'}))
    print(Counter(d['material'] for d in doc['records']).most_common())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
