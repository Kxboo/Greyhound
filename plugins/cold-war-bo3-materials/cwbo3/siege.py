"""Cold War siege animations (_smod + _sanim) -> Black Ops 3 siege models, siege_anim_source files and placements. EXPERIMENTAL (2026-12-02).

How Cold War ties an animation to a model (decoded on Nuketown, all 48 sanims / 103 placements; see knowledge/siege_animation_lessons.md):
  * gfx_map holds one 72-byte row per animated placement: quat xyzw f32 | origin xyz f32 | scale f32 | 8 x 0 | sanim ref u64 (hi 0x40000000,
    lo = asset list slot) | static model index u32 | phase f32 (-1 = random) | 8 x 0 | id u32. The ref names the sanim asset, so the link comes
    from data, never from names (11 of Nuketown's 103 rows are wrong by name: curtains_dmg_rt_01 plays the lt_01 sanim).
  * sanim record: +0x08 name hash, +0x28 bounds, +0x50 nodes u32, +0x54 frames u32, +0x58 rate f32, +0x70 inline name\\0. After the name: 8 bytes
    pointer, then at name_end+0x51 a header of u32 (16N, 8N, 8N, 0, ROT, POS, N, F, TOTAL, ...). At name_end+0x81 (base) the rest pose of every
    node: N x (x, y, z f32, 0). Rotations at base+ROT: F x N x (x, y, z, w half float), absolute. Positions at base+POS: F x N x (x, y, z, 0 half
    float), the offset from the rest position. Blocks padded to 256 bytes.
  * A node's pose at frame f = rotation q[f,n] about its rest position b[n], moved by p[f,n]: v' = q (v - b) + b + p. Checked on the tarp (the one
    asset both games ship): Cold War's rest positions equal Black Ops 3's siege node positions bit for bit; the mesh deformed this way keeps its
    edges (2-3 % stretch, cloth) where every other reading tears it.
  * The model: Greyhound's XMODEL_EXPORT of a _smod has one fake bone and vertex weights naming nodes 0..N-1 (the same numbering as the sanim).

Black Ops 3 side (Treyarch's t7_fxanim GDTs, the stock tarp): an xmodel 'rigid' with 'isSiege 1' whose XMODEL_BIN carries, after the usual
data, a siege section: 0x1fc2 u32 count, per node 0xf099 idx/parent -1/name, 0x9383 position, 0xef69 quaternion, then 0xb35e u32 vertex count and
per vertex 0x8f03 idx (or 0xb097 for 32-bit), 0xea46 weight count, 0xf1ab node u16 + weight f32. The sanim.gdf asset points at a
.siege_anim_source zip (index.json + data/positions F x N x 3 f32 + data/quaternions F x N x 4 f32, absolute, rest pose = the model's nodes).
Placed as misc_model with "siege_anim" "<sanim>".
"""
import io
import json
import re
import struct
import uuid
import zipfile
from pathlib import Path

import numpy as np

try:
    import lz4.block as _lz4
except ImportError:          # Greyhound's own Python has no lz4 (2026-12-02, mp_sm_market): the plain-Python reader/writer below is used instead
    _lz4 = None
from .material_conflicts import lz4_decode as _plain_decode, lz4_encode_literal as _plain_encode          # standard library only, ships with the plugin
from . import trace as _trace

ROW = 0x48


# ---------------------------------------------------------------- Cold War zone
def read_sanim(b, slot=None):
    """one sanim record (bytes from its start) -> dict(name, nodes, frames, rate, rest (N,3), quats (F,N,4), offsets (F,N,3))
    (2026-12-06, zm_mauer) the name is usually inline at +0x70 (text + NUL; the header starts 0x51 after the NUL). Two of Mauer's three sanims
    carry NO inline name: +0x70 holds the pointer marker ff x8 and the header sits at +0xC0 (found by its own counts in all three records).
    Such a record is named cw_sanim_<slot>."""
    n, f = struct.unpack_from('<II', b, 0x50)
    rate = struct.unpack_from('<f', b, 0x58)[0]
    if b[0x70:0x78] == b'\xff' * 8:
        name, hdr = 'cw_sanim_%s' % (slot if slot is not None else 'unnamed'), 0xC0
    else:
        ne = b.index(b'\0', 0x70)
        name, hdr = b[0x70:ne].decode('ascii', 'replace'), ne + 0x51
    h = struct.unpack_from('<9I', b, hdr)
    # header[2] = the bytes of one frame of positions: 8 per node (half floats, the usual) or 16 per node (32-bit floats: 2026-12-10, mp_tundra
    # p9_fxanim_mp_tundra_debris_metal_sanim, 1 of the map's 36; read as half floats it gave NaN and was refused as "positions have a 4th value")
    if h[0] != 16 * n or h[1] != 8 * n or h[2] not in (8 * n, 16 * n) or h[6] != n or h[7] != f:
        raise ValueError('%s: sanim header does not match (nodes %d frames %d header %s)' % (name, n, f, h))
    pos_type, pos_size = ('<f2', 8) if h[2] == 8 * n else ('<f4', 16)
    base = hdr + 0x30
    rest = np.frombuffer(b[base:base + 16 * n], '<f4').reshape(n, 4)[:, :3].astype(np.float64)
    q = np.frombuffer(b[base + h[4]:base + h[4] + 8 * n * f], '<f2').astype(np.float64).reshape(f, n, 4)
    p = np.frombuffer(b[base + h[5]:base + h[5] + pos_size * n * f], pos_type).astype(np.float64).reshape(f, n, 4)
    bad = []
    if not np.isfinite(q).all() or np.abs(np.linalg.norm(q, axis=2) - 1).max() > 0.01:
        bad.append('rotations are not unit quaternions')
    if not np.isfinite(p).all():
        bad.append('positions are not numbers (%s)' % ('32-bit' if pos_size == 16 else 'half floats'))
    elif np.abs(p[..., 3]).max() != 0:
        bad.append('positions have a 4th value')
    if bad:
        raise ValueError('%s: %s' % (name, '; '.join(bad)))
    q = q / np.linalg.norm(q, axis=2, keepdims=True)
    return dict(name=name, nodes=n, frames=f, rate=rate, rest=rest, quats=q, offsets=p[..., :3])


def zone_index(tsv):
    """{type: [(asset index, start, end)]} from a zone .tsv (first listing of each index only)"""
    out = {}
    for ln in open(tsv, encoding='utf8', errors='replace'):
        p = ln.rstrip('\n').split('\t')
        if len(p) >= 5 and ':' not in p[0] and p[0].isdigit():
            out.setdefault(p[1], []).append((int(p[0]), int(p[3]), int(p[4])))
    return out


def siege_rows(gfx, sanim_slots):
    """the gfx_map rows (bytes of the gfx_map record) that link a placement to a sanim. sanim_slots: asset indices of the zone's sanims.
    -> [dict(origin, quat, scale, sanim_slot, static_index, phase, id)]"""
    neg = struct.pack('<f', -1.0)
    rows, i = [], gfx.find(neg)
    while i >= 0:
        o = i - 0x34
        if o >= 0 and gfx[o + 0x2c:o + 0x30] == b'\x00\x00\x00\x40':
            q = struct.unpack_from('<4f', gfx, o)
            scale = struct.unpack_from('<f', gfx, o + 0x1c)[0]
            # a placement has a size: scale 0 is not a row (mp_miami row 0: origin 0 0 1, scale 0, ref = the bits of 1.0, static index 0x3fffffd6)
            if abs(sum(x * x for x in q) - 1) < 2e-3 and scale > 0:
                lo = struct.unpack_from('<I', gfx, o + 0x28)[0]
                rows.append(dict(quat=q, origin=struct.unpack_from('<3f', gfx, o + 0x10), scale=struct.unpack_from('<f', gfx, o + 0x1c)[0],
                                 ref=lo, static_index=struct.unpack_from('<I', gfx, o + 0x30)[0], phase=-1.0, id=struct.unpack_from('<I', gfx, o + 0x40)[0]))
        i = gfx.find(neg, i + 1)
    # the ref's low dword is (asset slot - 1) * 16 + K for one zone-wide K: solve K from the sanim slots
    slots = sorted(sanim_slots)
    best = None
    # (2026-12-02, mp_miami) every row proposes K, the K most rows agree on wins: the FIRST row alone was a false match there (origin 0 0 1, ref
    # 0x3f800000 = the float 1.0) and its K linked 0 of the 187 real rows
    have = set(slots)
    for k in {r['ref'] - 16 * (s - 1) for r in rows for s in slots}:
        hit = sum(((r['ref'] - k) % 16 == 0 and (r['ref'] - k) // 16 + 1 in have) for r in rows)
        if best is None or hit > best[0]:
            best = (hit, k)
    if rows:
        k = best[1]
        for r in rows:
            d = r['ref'] - k
            r['sanim_slot'] = d // 16 + 1 if d % 16 == 0 else None
    return rows


# ---------------------------------------------------------------- Black Ops 3 files
def anim_source(sanim, node_names, path):
    """write a .siege_anim_source (zip) in Black Ops 3's absolute form: positions = rest + offset, rotations as stored"""
    n, f = sanim['nodes'], sanim['frames']
    pos = (sanim['rest'][None] + sanim['offsets']).astype('<f4')
    q = sanim['quats'].astype('<f4')
    index = {"animation": {"frames": str(f), "loop": "1", "nodes": str(n), "speed": "0"},
             "data": {"data/positions": {"byteSize": str(pos.nbytes), "byteStride": str(n * 12)},
                      "data/quaternions": {"byteSize": str(q.nbytes), "byteStride": str(n * 16)}},
             "info": {"argJson": "{}", "source": "Cold War sanim %s (cwbo3.siege)" % sanim['name']},
             "nodes": [{"name": x} for x in node_names]}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('data/positions', pos.tobytes())
        z.writestr('data/quaternions', q.tobytes())
        z.writestr('index.json', json.dumps(index))


def node_names(model, n):
    return ['tag_origin'] + ['%s_n%02d' % (model[:40], i) for i in range(1, n)]


def export_weights(path):
    """Greyhound XMODEL_EXPORT -> (positions (V,3), [[(node, weight)]] per vertex)"""
    pos, w = [], []
    state = None
    for ln in open(path, encoding='utf8', errors='replace'):
        if ln.startswith('NUMVERTS'):
            state = 'v'
        elif ln.startswith('NUMFACES'):
            break
        elif state == 'v':
            if ln.startswith('OFFSET'):
                pos.append([float(x) for x in ln[7:].split(',')]); w.append([])
            elif ln.startswith('BONE '):
                a, b = ln.split()[1:3]
                w[-1].append((int(a), float(b)))
    return np.array(pos, np.float64), w


def cast_index_bytes(path):
    """how many bytes a Greyhound CAST keeps each weight's node number in (1, 2 or 4; the largest over its meshes), or None without weights"""
    from . import cast
    w = [n.arr('wb').dtype.itemsize for n in cast.read(open(path, 'rb').read()) if n.ident == b'mesh' and 'wb' in n.props]
    return max(w) if w else None


def cast_weights(path):
    """Greyhound CAST model -> (positions (V,3) in inches, [[(node, weight)]] per vertex), vertices in the order cast.to_export writes them
    (meshes one after the other). CAST keeps the weights as 'wb' (node per influence) / 'wv' (weight), 'mi' influences per vertex."""
    from . import cast
    nodes = cast.read(open(path, 'rb').read())
    meshes = [n for n in nodes if n.ident == b'mesh' and 'vp' in n.props and 'f' in n.props]
    pos, w = [], []
    for n in meshes:
        vp = n.arr('vp').astype(np.float64) / 2.54
        pos.append(vp)
        if 'wb' not in n.props:
            w += [[(0, 1.0)] for _ in range(len(vp))]
            continue
        mi = int(n.arr('mi')[0]) if 'mi' in n.props else 1
        wb = n.arr('wb').astype(np.int64).reshape(len(vp), mi)
        wv = n.arr('wv').astype(np.float64).reshape(len(vp), mi) if 'wv' in n.props else np.ones((len(vp), 1))
        for b, v in zip(wb, wv):
            w.append([(int(x), float(y)) for x, y in zip(b, v) if y > 0])
    return (np.concatenate(pos) if pos else np.zeros((0, 3))), w


def _load_bin(p):
    b = Path(p).read_bytes()
    if b[:5] != b'*LZ4*':
        return b, False
    size = struct.unpack_from('<I', b, 5)[0]
    if _lz4 is None:
        return _plain_decode(b[9:], size), True
    return _lz4.decompress(b[9:], uncompressed_size=size), True


def bin_positions(d):
    """vertex positions of an (uncompressed) XMODEL_BIN, in file order"""
    # the vertex count: 16-bit tag 0x950d, or 32-bit 0xf02e / 0x2aec (0x2aec in big models such as the Miami buses, 2026-12-03).
    # A tag is taken only when a vertex tag follows it: these 2-byte tags also occur inside data (the bus has a false 0x950d).
    nv = None
    for tag, cnt_at, fmt, first in ((b'\x0d\x95', 2, '<H', 4), (b'\x2e\xf0', 4, '<I', 8), (b'\xec\x2a', 4, '<I', 8)):
        k = d.find(tag)
        while k >= 0:
            if d[k + first:k + first + 2] in (b'\x03\x8f', b'\x97\xb0'):
                nv, j = struct.unpack_from(fmt, d, k + cnt_at)[0], k + first
                break
            k = d.find(tag, k + 1)
        if nv is not None:
            break
    if nv is None:
        raise ValueError('XMODEL_BIN: no vertex count tag followed by a vertex')
    pos = []
    while len(pos) < nv:
        tag = d[j:j + 2]
        if tag == b'\x03\x8f':
            j += 4
        elif tag == b'\x97\xb0':
            j += 8
        else:
            raise ValueError('XMODEL_BIN vertex %d: unexpected tag %s at %d' % (len(pos), tag.hex(), j))
        if d[j:j + 2] != b'\x83\x93':
            raise ValueError('XMODEL_BIN vertex %d: no position at %d' % (len(pos), j))
        pos.append(struct.unpack_from('<3f', d, j + 4))
        j += 16
        if d[j:j + 2] == b'\x46\xea':          # weights
            j += 4 + 8 * struct.unpack_from('<H', d, j + 2)[0]
    return np.array(pos, np.float64)


def siege_section(names, rest, weights):
    out = bytearray(b'\xc2\x1f\x00\x00' + struct.pack('<I', len(names)))
    for i, nm in enumerate(names):
        out += b'\x99\xf0\x00\x00' + struct.pack('<ii', i, -1)
        s = nm.encode('ascii') + b'\0'
        s += b'\0' * ((4 - len(s) % 4) % 4)
        out += s
        out += b'\x83\x93\x00\x00' + struct.pack('<3f', *rest[i])
        out += b'\x69\xef\x00\x00' + struct.pack('<4f', 0, 0, 0, 1)
    out += b'\x5e\xb3\x00\x00' + struct.pack('<I', len(weights))
    big = len(weights) > 0xffff
    for v, ww in enumerate(weights):
        out += (b'\x97\xb0\x00\x00' + struct.pack('<I', v)) if big else (b'\x03\x8f' + struct.pack('<H', v))
        out += b'\x46\xea' + struct.pack('<H', len(ww))
        for nd, wt in ww:
            out += b'\xab\xf1' + struct.pack('<H', nd) + struct.pack('<f', wt)
    return bytes(out)


def write_siege_bin(src_bin, dst_bin, names, rest, weights):
    d, packed = _load_bin(src_bin)
    if d.find(b'\xc2\x1f\x00\x00') >= 0 and d.find(b'\x5e\xb3\x00\x00') >= 0:
        raise ValueError('%s already has a siege section' % src_bin)
    d = d + siege_section(names, rest, weights)
    Path(dst_bin).parent.mkdir(parents=True, exist_ok=True)
    if packed:
        # without the lz4 package the block holds the data as literals: a valid LZ4 block (material_conflicts writes BINs the same way), only larger
        Path(dst_bin).write_bytes(b'*LZ4*' + struct.pack('<I', len(d)) + (_lz4.compress(d, store_size=False) if _lz4 is not None else _plain_encode(d)))
    else:
        Path(dst_bin).write_bytes(d)


def match_levels(bins, exports):
    """pair each installed LOD bin with the Greyhound export of the same vertices (same count, same positions within 0.01)"""
    raw = [(e, *(cast_weights(e) if str(e).lower().endswith('.cast') else export_weights(e))) for e in exports]
    out = []
    for b in bins:
        d, _ = _load_bin(b)
        bp = bin_positions(d)
        hit = None
        for e, p, w in raw:
            if len(p) == len(bp) and len(p) and np.abs(p - bp).max() < 0.01:
                hit = (e, w)
                break
        out.append((b, hit, len(bp)))
    return out


def _rotate(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    t = 2 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def district_bounds(zone, keys, skip=None):
    """district static placement records (72 bytes: 8 x 0 | quat 4f | origin 3f | scale f | bounds min 3f | max 3f | index u32 | radius f) for
    (quat, origin, static index) keys -> {static index: (min, max)}. One pass over the zone; the siege rows themselves (gfx_map, skip) also hold
    quat + origin and are passed over; a record counts only when its own index is the asked one."""
    # keyed on the origin and the record's own index (the record's rotation can differ from the row's in the last bit: 5 of 7 on Nuketown)
    want = {}
    for q, o, i in keys:
        want.setdefault(struct.pack('<3f', *o), set()).add(i)
    out, ch, off = {}, 64 << 20, 0
    with open(zone, 'rb') as f:
        total = sum(len(v) for v in want.values())
        while len(out) < total:
            f.seek(off)
            b = f.read(ch + 128)
            if len(b) < 72:
                break
            for kb, sis in want.items():
                j = b.find(kb)
                while 0 <= j < ch:
                    a = off + j
                    # the key starts at the record's origin (record + 24): scale +12, bounds +16 / +28, index +40
                    if not (skip and skip[0] <= a < skip[1]) and j + 44 <= len(b):
                        si = struct.unpack_from('<I', b, j + 40)[0]
                        if si in sis:
                            out[si] = (np.array(struct.unpack_from('<3f', b, j + 16)), np.array(struct.unpack_from('<3f', b, j + 28)))
                    j = b.find(kb, j + 1)
            if len(b) < ch:
                break
            off += ch
    return out


# ---------------------------------------------------------------- build (installed map, or a package's bo3 folder)
_ENT = re.compile(r'// entity \d+\r?\n\{\r?\n(.*?)\r?\n\}\r?\n', re.S)


def _entities(text):
    for m in _ENT.finditer(text):
        kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', m.group(1), re.M))
        yield m, kv


def sanim_node_names(sanim_name, n):
    base = re.sub(r'_sanim$|_smod$', '', sanim_name)[:40]
    return ['tag_origin'] + ['%s_n%02d' % (base, i) for i in range(1, n)]


_CV = re.compile(r'_cv[0-9a-f]{6,8}$')


def source_model(base):
    """(2026-12-10, mp_tundra: 2 siege models "no installed model levels", 27 placements still) a per-placement colour copy (colour_sets.py,
    <model>_cv<hash>) is the Cold War model <model> with other colours: its weights come from <model>'s Greyhound export"""
    return _CV.sub('', base)


def model_levels(bo3, name, base):
    """the LOD*.xmodel_bin of a package model: models/<base>, or colour_sets/<base> for a colour copy (it keeps its colours)"""
    root = Path(bo3) / 'model_export' / 'cold_war' / name
    return _levels(root / 'models' / base) or _levels(root / 'colour_sets' / base)


def _levels(mdir):
    seen = {}
    for p in sorted(Path(mdir).glob('LOD*')) if Path(mdir).is_dir() else []:
        if p.suffix.lower() == '.xmodel_bin':
            seen.setdefault(p.name.lower(), p)
    return [seen[k] for k in sorted(seen)]


def build(bo3, name, zone, tsv, raw_models, prefab, say=print, files=None, refetch=None):
    """Write siege models + animations + a prefab for every animated placement of one map.
    bo3: the folder to write into (a package's bo3/ or the Black Ops III folder). prefab: the map's model prefab; its misc_models are matched to
    the siege rows by position, and the animated ones are moved out of it into siege/<name>_siege_still.map (the animated copies go into
    siege/<name>_siege.map). raw_models: Greyhound XMODEL_EXPORT folder of the _smod models (<model>/<model>_LOD<k>.XMODEL_EXPORT).
    files: list that collects every written path (relative to bo3). Returns a ledger; every row is either written or listed with its reason."""
    bo3 = Path(bo3)
    files = files if files is not None else []
    idx = zone_index(tsv)
    sanims = {}
    with open(zone, 'rb') as z:
        for slot, s, e in idx.get('sanim', []):
            z.seek(s)
            try:
                sanims[slot] = read_sanim(z.read(e - s), slot)
            except ValueError as ex:
                say('!! sanim %d not decoded: %s' % (slot, ex))
        gm = idx.get('gfx_map', [])
        if not gm:
            say('!! no gfx_map in %s: no siege animations' % tsv)
            return None
        z.seek(gm[0][1])
        gfx = z.read(gm[0][2] - gm[0][1])
    rows = siege_rows(gfx, [s for s, _, _ in idx.get('sanim', [])])
    say('siege: %d sanims decoded, %d animated placements in the map data' % (len(sanims), len(rows)))
    led = dict(rows=len(rows), written=0, missing=[])
    if not rows:
        return led
    pf = Path(prefab)
    text = pf.read_text(encoding='utf8')
    ents = [(m, kv) for m, kv in _entities(text) if kv.get('classname') == 'misc_model' and 'origin' in kv]
    org = np.array([[float(x) for x in kv['origin'].split()] for _, kv in ents])
    used, shared = {}, []
    for r in rows:
        s = sanims.get(r.get('sanim_slot'))
        if s is None:
            led['missing'].append(('row %d' % r['id'], 'its sanim (slot %s) is not decoded' % r.get('sanim_slot')))
            continue
        d = np.linalg.norm(org - np.array(r['origin']), axis=1)
        near = [int(k) for k in np.flatnonzero(d <= 0.1) if int(k) not in used]
        if not near:
            led['missing'].append((s['name'], 'no free placed model at %s (nearest %.2f away)' % (tuple(round(x, 2) for x in r['origin']), d.min())))
            continue
        if len(near) > 1:          # several props on one pivot (Nuketown: halloween light sets, pumpkin ribbons on a house): decided by data below
            shared.append((r, s, near))
            continue
        used[near[0]] = (r, s)
    # (2026-12-02) props sharing one pivot and rotation: the row's static model index names the district placement record (72 bytes: 8 x 0, quat,
    # origin, scale, world bounds min/max, its own index u32, radius). Those bounds are measured from the placed mesh, so the model whose mesh,
    # placed the same way, fits them is the one. Names never decide (11 of Nuketown's 103 rows are wrong by name). Not clear-cut -> left still, said.
    if shared:
        bounds = district_bounds(zone, [(r['quat'], r['origin'], r['static_index']) for r, _, _ in shared], skip=(gm[0][1], gm[0][2]))
        mesh = {}
        for r, s, near in shared:
            bb = bounds.get(r['static_index'])
            if bb is None:
                led['missing'].append((s['name'], '%d props share its pivot and its placement record was not found in the zone' % len(near)))
                continue
            fit = []
            for k in near:          # every prop on the pivot competes (not only the ones left): the pick must win on its own, never by elimination
                m = ents[k][1]['model']
                base = m[:-len('_' + name)] if m.endswith('_' + name) else m
                if base not in mesh:
                    lv = model_levels(bo3, name, base)
                    mesh[base] = bin_positions(_load_bin(lv[0])[0]) if lv else None
                if mesh[base] is None or not len(mesh[base]):
                    continue
                w = _rotate(r['quat'], mesh[base] * r['scale']) + np.array(r['origin'])
                fit.append((max(np.abs(w.min(0) - bb[0]).max(), np.abs(w.max(0) - bb[1]).max()), k, base))
            fit.sort()
            if fit and fit[0][1] in used:
                led['missing'].append((s['name'], 'its placement bounds fit %s best, which another row already took' % fit[0][2]))
                continue
            if not fit or (len(fit) > 1 and fit[0][0] * 2 > fit[1][0]):
                led['missing'].append((s['name'], '%d props share its pivot and the placement bounds do not single one out (%s)' % (
                    len(near), ', '.join('%s %.1f' % (b, e) for e, _, b in fit[:3]))))
                continue
            used[fit[0][1]] = (r, s)
            led.setdefault('shared_pivot', []).append(dict(sanim=s['name'], model=fit[0][2], static_index=r['static_index'], bounds_error=round(fit[0][0], 2),
                                                           next_best=round(fit[1][0], 2) if len(fit) > 1 else None))
    # one siege model per (model, sanim): its nodes are that sanim's rest pose (Cold War skins with the sanim's rest pose too)
    pairs, per_model = {}, {}
    for k, (r, s) in used.items():
        pairs.setdefault((ents[k][1]['model'], s['name']), []).append(k)
    for model, sn in pairs:
        per_model.setdefault(model, []).append(sn)
    gdt, written_models = [], {}
    for (model, sn), ks in sorted(pairs.items()):
        s = next(v for v in sanims.values() if v['name'] == sn)
        base = model[:-len('_' + name)] if model.endswith('_' + name) else model          # a map-only name (installer rename) -> the Cold War name
        siege_name = base + '_siege' + ('' if len(per_model[model]) == 1 else '_%d' % sorted(per_model[model]).index(sn))
        bins = model_levels(bo3, name, base)
        src = source_model(base)
        exports = sorted(Path(raw_models, src).glob('*.XMODEL_EXPORT')) or sorted(Path(raw_models, src).glob('*.cast'))
        if not bins or not exports:
            led['missing'].append((siege_name, 'no %s (%d placements stay still)' % (
                'installed model levels' if not bins else 'Greyhound XMODEL_EXPORT with weights', len(ks))))
            continue
        names = sanim_node_names(sn, s['nodes'])
        out_files, problem = [], None
        if s['nodes'] > 256 and any(str(e).lower().endswith('.cast') and cast_index_bytes(e) == 1 for e in exports):
            # (2026-12-02) a CAST that keeps the node numbers in ONE byte cannot hold this animation's nodes (more than 256): it was written by a
            # Greyhound whose CAST writer sized them from the bone count. Only this model is exported again, as XMODEL_EXPORT (whole numbers).
            again = refetch(source_model(base)) if refetch else []
            if again:
                say('siege: %s plays %s (%d nodes) but its CAST keeps node numbers in one byte: exported again as XMODEL_EXPORT' % (base, sn, s['nodes']))
                exports = again
        for b, hit, nv in match_levels(bins, exports):
            if not hit:
                # (2026-12-16, Amsterdam: 0 of 88 animated placements, 51 models "no export with the same N vertices") what Greyhound DID export is
                # said too, so the log shows the cause without exporting again; the exports are kept for this map (report/experimental/siege_models)
                got = []
                for e in exports:
                    try:
                        got.append('%s %d' % (Path(e).name, len((cast_weights(e) if str(e).lower().endswith('.cast') else export_weights(e))[0])))
                    except Exception:          # noqa: BLE001 - said
                        got.append('%s unreadable' % Path(e).name)
                problem = '%s: no export with the same %d vertices (Greyhound exported %s)' % (b.name, nv, ', '.join(got) or 'nothing')
                break
            top = max((n for ww in hit[1] for n, _ in ww), default=0)
            if top >= s['nodes']:
                problem = '%s: a vertex names node %d, the sanim has %d nodes' % (b.name, top, s['nodes'])
                break
            if s['nodes'] > 256 and str(hit[0]).lower().endswith('.cast') and cast_index_bytes(hit[0]) == 1:
                problem = ('%s: the weights come from a CAST that keeps node numbers in one byte; this sanim has %d nodes, so they would be cut '
                           '(update Greyhound, or export XMODEL_EXPORT)' % (b.name, s['nodes']))
                break
            rel = Path('model_export') / 'cold_war' / name / 'siege' / siege_name / b.name
            write_siege_bin(b, bo3 / rel, names, s['rest'], hit[1])
            files.append(str(rel))
            out_files.append('cold_war\\\\%s\\\\siege\\\\%s\\\\%s' % (name, siege_name, b.name))
        if problem:
            led['missing'].append((siege_name, problem + ' (%d placements stay still)' % len(ks)))
            continue
        keys = ['filename', 'mediumLod', 'lowLod', 'lowestLod', 'lod4File', 'lod5File', 'lod6File', 'lod7File']
        entry = {'filename': out_files[0], 'type': 'rigid', 'isSiege': '1', 'scale': '1', 'BulletCollisionLOD': 'None'}
        entry.update({keys[i]: f for i, f in enumerate(out_files) if i})
        gdt.append('\t"%s" ( "xmodel.gdf" )\n\t{\n%s\t}\n' % (siege_name, ''.join('\t\t"%s" "%s"\n' % kv for kv in entry.items())))
        written_models[(model, sn)] = siege_name
    # animations: one per sanim; boneLayout = the first siege model that plays it (node names come from the sanim, so every model playing it agrees)
    anims = {}
    for (model, sn), siege_name in sorted(written_models.items()):
        if sn in anims:
            continue
        s = next(v for v in sanims.values() if v['name'] == sn)
        an = sn + '_' + name if sn.startswith('p7_') else sn          # a Black Ops 3 era name: kept apart from Treyarch's
        rel = Path('xanim_export') / 'cold_war' / name / (an + '.siege_anim_source')
        anim_source(s, sanim_node_names(sn, s['nodes']), bo3 / rel)
        files.append(str(rel))
        anims[sn] = an
        gdt.append('\t"%s" ( "sanim.gdf" )\n\t{\n%s\t}\n' % (an, ''.join('\t\t"%s" "%s"\n' % kv for kv in {
            'animationFile': 'cold_war\\\\%s\\\\%s.siege_anim_source' % (name, an), 'boneLayout': siege_name, 'compression': '0', 'loop': '1',
            'precision': 'default', 'rotationCompression': '0.01', 'rotationCompressionCombo': '0.01', 'stream': '0',
            'translationCompression': '0.01', 'translationCompressionCombo': '0.01'}.items())))
    grel = Path('source_data') / 'cold_war' / name / ('%s_siege.gdt' % name)
    (bo3 / grel).parent.mkdir(parents=True, exist_ok=True)
    (bo3 / grel).write_text('{\n' + ''.join(gdt) + '}\n', encoding='utf8', newline='')
    files.append(str(grel))
    # prefabs: the animated placements (Treyarch's mp_combine way: siege_anim, static_shadow 1, spawnflags +32) and the still ones they replace
    anim_ents, still_ents, take = [], [], []
    for k, (r, s) in sorted(used.items()):
        m, kv = ents[k]
        key = (kv['model'], s['name'])
        if key not in written_models:
            continue
        take.append(k)
        still_ents.append(m.group(1))
        body = m.group(1)
        body = re.sub(r'^"model" "[^"]*"', '"model" "%s"' % written_models[key], body, flags=re.M)
        sf = int(kv.get('spawnflags', '0') or 0) | 32
        body = re.sub(r'^"spawnflags" "[^"]*"\r?\n?', '', body, flags=re.M)
        body = re.sub(r'^guid "\{[^}]*\}"\r?\n', '', body, flags=re.M)
        body = body.rstrip('\r\n') + '\n"siege_anim" "%s"\n"static_shadow" "1"\n"spawnflags" "%d"' % (anims[s['name']], sf)
        anim_ents.append(body)

    def prefab_text(bodies):
        return ('iwmap 4\n"script_startingnumber" 0\n"000_Global" flags  active\n// entity 0\n{\n"classname" "worldspawn"\n}\n'
                + ''.join('// entity %d\n{\n%s\n}\n' % (i + 1, b.strip('\r\n')) for i, b in enumerate(bodies)))
    sdir = pf.parent / 'siege'
    sdir.mkdir(exist_ok=True)
    (sdir / ('%s_siege.map' % name)).write_text(prefab_text(anim_ents), encoding='utf8', newline='')
    (sdir / ('%s_siege_still.map' % name)).write_text(prefab_text(still_ents), encoding='utf8', newline='')
    try:
        rel_dir = sdir.relative_to(bo3)
    except ValueError:
        rel_dir = sdir
    files += [str(rel_dir / ('%s_siege.map' % name)), str(rel_dir / ('%s_siege_still.map' % name))]
    # the model prefab loses the animated placements (they live in the two siege prefabs now)
    out, last = [], 0
    for k in sorted(take, key=lambda k: ents[k][0].start()):
        m = ents[k][0]
        out.append(text[last:m.start()])
        last = m.end()
    out.append(text[last:])
    body = ''.join(out)
    # 2026-12-02 (mp_sm_market): the animated prefab is placed by the map's own prefab, like the lights and effects (Nuketown had it added by hand)
    sref = '_prefabs/cold_war/%s/siege/%s_siege.map' % (name, name)
    if anim_ents and ('"model" "%s"' % sref) not in body:
        n = len(re.findall(r'^// entity \d+', body, re.M))
        nl = '\r\n' if '\r\n' in body else '\n'
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, 'cwbo3-siege-prefab/' + name)).upper()
        ent = ['// entity %d' % n, '{', 'guid "{%s}"' % guid, 'layer "000_Global/%s world"' % name, '"classname" "misc_prefab"', '"angles" "0 0 0"',
               '"model" "%s"' % sref, '"origin" "0 0 0"', '}']
        body = body.rstrip('\r\n') + nl + nl.join(ent) + nl
        say('siege: the animated prefab is placed by %s (layer "%s world")' % (pf.name, name))
    pf.write_text(body, encoding='utf8', newline='')
    led.update(written=len(anim_ents), models=len(written_models), anims=len(anims), placements_moved=len(take))
    say('siege: %d of %d animated placements written (%d siege models, %d animations); moved out of %s into siege/%s_siege.map (still copies: %s_siege_still.map)'
        % (len(anim_ents), len(rows), len(written_models), len(anims), pf.name, name, name))
    if led['missing']:
        say('!! %d siege models / rows NOT written (their placements stay still props):' % len(led['missing']))
        for a, why in led['missing']:
            say('   %s: %s' % (a, why))
    still_rows = sum(len(pairs[(m, sn)]) for (m, sn) in pairs if (m, sn) not in written_models)
    if len(anim_ents) + still_rows + len([1 for a, w in led['missing'] if not w.endswith('stay still)')]) != len(rows):
        say('!! ledger: %d rows in, %d animated, %d left still, %d unmatched: the counts do not add up' % (
            len(rows), len(anim_ents), still_rows, len([1 for a, w in led['missing'] if not w.endswith('stay still)')])))
    return led


def needed_models(zone, tsv, prefab, name):
    """the Cold War model names (as the prefab places them, map-only suffix removed) of the animated placements: what to export with weights"""
    idx = zone_index(tsv)
    gm = idx.get('gfx_map', [])
    if not gm:
        return []
    with open(zone, 'rb') as z:
        z.seek(gm[0][1])
        rows = siege_rows(z.read(gm[0][2] - gm[0][1]), [s for s, _, _ in idx.get('sanim', [])])
    ents = [kv for _, kv in _entities(Path(prefab).read_text(encoding='utf8')) if kv.get('classname') == 'misc_model' and 'origin' in kv]
    org = np.array([[float(x) for x in kv['origin'].split()] for kv in ents]) if ents else np.zeros((0, 3))
    out = set()
    for r in rows:
        if not len(org):
            break
        d = np.linalg.norm(org - np.array(r['origin']), axis=1)
        for k in np.flatnonzero(d <= 0.1):
            m = ents[int(k)]['model']
            out.add(source_model(m[:-len('_' + name)] if m.endswith('_' + name) else m))          # a colour copy: its Cold War model
    return sorted(out)


def restore_still(prefab, name, say=print):
    """(2026-12-10) the step run a second time (a patch after a reader fix): the placements an earlier run moved into siege/<name>_siege_still.map
    go back into the map prefab exactly as they were, so the new run rebuilds EVERY animated placement (it rewrites the siege prefabs; before,
    it would have kept only the ones it newly found and lost the rest). -> how many came back"""
    prefab = Path(prefab)
    still = prefab.parent / 'siege' / ('%s_siege_still.map' % name)
    if not still.is_file() or not prefab.is_file():
        return 0
    bodies = [m.group(1) for m in re.finditer(r'(?ms)^// entity \d+\r?\n\{\r?\n(.*?)\r?\n\}\r?$', still.read_text(encoding='utf8'))
              if '"classname" "worldspawn"' not in m.group(1)]
    if not bodies:
        return 0
    text = prefab.read_bytes().decode('utf8')
    eol = '\r\n' if '\r\n' in text else '\n'
    have = set(re.findall(r'^guid "(\{[^}]*\})"', text, re.M))
    back = [x for x in bodies if not any(g in have for g in re.findall(r'^guid "(\{[^}]*\})"', x, re.M))]
    k = len(re.findall(r'^// entity \d+', text, re.M))
    add = ''.join('// entity %d%s{%s%s%s}%s' % (k + i, eol, eol, x.replace('\r\n', '\n').replace('\n', eol), eol, eol) for i, x in enumerate(back))
    prefab.write_bytes((text.rstrip('\r\n') + eol + add).encode('utf8'))
    still.write_text('iwmap 4\n"000_Global" flags  active\n// entity 0\n{\n"classname" "worldspawn"\n}\n', encoding='utf8', newline='')
    say('siege: %d placements an earlier run had animated are back in %s, so every animated placement is made again' % (len(back), prefab.name))
    return len(back)


@_trace.step('siege: animated models and their animations')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def for_package(final, name, cache, say=print):
    """EXPERIMENTAL 'siege' kind of a map export: after layout.apply (the package is laid out cold_war/<map>/...). Finds the map's zone (the
    offline toolkit), exports the animated models as CAST with their weights (Greyhound, offline or live), and writes siege models, animations and
    the siege prefabs into the package. -> ledger or None. Everything left out is said."""
    from . import gamepictures, vehicles, world
    final = Path(final)
    bo3 = final / 'bo3'
    prefab = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    if not prefab.is_file():
        say('!! EXPERIMENTAL SIEGE ANIMATIONS NOT MADE: the package has no %s' % prefab.relative_to(final))
        return None
    zone, why = vehicles.zone_for(cache)
    probe = gamepictures.probe_folder()
    zf = probe / ('zone_%s.patched.zone' % zone) if (probe and zone) else None
    tsv = probe / 'patched' / ('%s.tsv' % zone) if (probe and zone) else None
    if not zf or not zf.is_file() or not tsv.is_file():
        say('!! EXPERIMENTAL SIEGE ANIMATIONS NOT MADE: the map\'s zone is not prepared for offline reading (%s)' % (why or 'no zone file / .tsv'))
        return None
    restore_still(prefab, name, say)
    names = needed_models(zf, tsv, prefab, name)
    if not names:
        say('siege animations: none on this map (no animated placement in its map data)')
        return dict(rows=0, written=0, missing=[])
    work = final / 'report' / 'experimental' / 'siege_models'
    if work.exists():
        import shutil
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    nf = work / 'names.json'
    nf.write_text(json.dumps(names), encoding='utf8')
    _common, gh = world._mapkit()
    import os
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'          # Greyhound must not make a materials package of its own from these
    def export(model_names, fmt, root):
        lst = work / ('names_%s.json' % fmt)
        lst.write_text(json.dumps(model_names), encoding='utf8')
        return gh.run(['assets', 'export', '--type', 'model', '--names-file', str(lst), '--bo4-name-database', gh.NAME_DB, '--model-format', fmt,
                       '--all-lods', '--vertex-colors', '--no-model-images', '--export-root', str(root), '--json'], timeout=3600)

    try:
        # CAST: one small binary file per level, the fast route. Greyhound sizes the weight node numbers from the largest one used (CastExport.cpp,
        # 2026-12-02); an older Greyhound sized them from the bone count (one fake bone -> one byte), which cut nodes above 255 (mp_sm_market
        # pennants, 598 nodes). build() checks every animation over 256 nodes against its CAST and exports only those models again as XMODEL_EXPORT.
        say('siege animations: exporting the %d animated models with their node weights (CAST)' % len(names))
        code, out, err = export(names, 'cast', work / 'raw')
    finally:
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    raw = work / 'raw' / 'black_ops_cw' / 'xmodels'
    if not raw.is_dir():
        say('!! EXPERIMENTAL SIEGE ANIMATIONS NOT MADE: Greyhound exported none of the %d animated models (%s)' % (len(names), (err or out or '')[-200:]))
        return None

    def refetch(base):          # one model again as XMODEL_EXPORT (whole node numbers), only when build() finds its CAST too narrow
        keep = os.environ.get('CWBO3_AUTO')
        os.environ['CWBO3_AUTO'] = 'off'
        try:
            export([base], 'xmodel-export', work / 'raw_text')
        finally:
            if keep is None:
                os.environ.pop('CWBO3_AUTO', None)
            else:
                os.environ['CWBO3_AUTO'] = keep
        return sorted((work / 'raw_text' / 'black_ops_cw' / 'xmodels' / base).glob('*.XMODEL_EXPORT'))
    files = []
    led = build(bo3, name, zf, tsv, raw, prefab, say, files, refetch=refetch)
    (final / 'report' / 'siege_animations.json').write_text(json.dumps(dict(ledger=led, files=files), indent=1, default=str), encoding='utf8')
    import shutil
    if any('no export with the same' in str(m) for m in (led or {}).get('missing') or []):
        say('   siege: Greyhound\'s exports of these models are KEPT for a look (some did not match the model files): %s' % (work / 'raw').relative_to(final))
    else:
        shutil.rmtree(work / 'raw', ignore_errors=True)          # the exported copies were only needed for their weights
        shutil.rmtree(work / 'raw_text', ignore_errors=True)
    return led
