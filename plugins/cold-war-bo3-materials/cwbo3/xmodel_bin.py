r"""(2026-12-16, the user: "THATS WHAT I WAS ASKING FOR" - the export's bottlenecks fixed) Black Ops 3's binary model file (XMODEL_BIN)
written straight from a piece's arrays: the bytes export2bin.exe makes of the XMODEL_EXPORT text world.model_text writes, without the text,
its copy, the converter and the second read of the text for faces / materials / bounds.

Decoded on export2bin's own output (research\export_speed_20261216\direct_bin: rounding_probe.py / check_rounding.py, 0 mismatches in
60,000 vertices built from the hard cases; compare_direct_bin.py: real pieces, unpacked bytes identical):
  - the file is '*LZ4*', u32 unpacked size, one LZ4 block; inside, tagged records on 4-byte boundaries (u16 tag, u16 small value);
  - positions and UVs are the float32 of the text's 6-decimal number; normals are that number as float32, x 32767 in float32, rounded half
    away from zero, as i16; colours are the bytes (b / 255 with 6 decimals reads back as b);
  - VERT / NUMVERTS (u16) up to 65,535 vertices, VERT32 / NUMVERTS32 (u32) above, as model_text chooses;
  - every material record ends with the same block (the MATERIAL_TAIL lines of cast.py).
The LZ4 block is python-lz4's (C) when the plug-in has it, else all literals: a different packing than export2bin's, the SAME unpacked bytes
(what the linker reads). A <level>.modelinfo.json beside it gives the model step its faces, materials and bounds (models.level_info), the
bounds counting the bone's OFFSET 0 0 0 as the text's did (cast.export_bounds)."""
import json
import struct

import numpy as np

COMMENT = 'Cold War world surfaces, written by the Cold War to BO3 plugin'          # world.model_text's first line, after '// '


def _pad(s):
    b = s.encode('utf8') + b'\x00'
    return b + b'\x00' * (-len(b) % 4)


def _tag(t, v=0):
    return struct.pack('<HH', t, v)


# the header up to NUMVERTS: comment, MODEL, VERSION 6, NUMBONES 1, BONE 0 -1 "tag_origin", BONE 0, OFFSET 0 0 0, SCALE 1 1 1, X / Y / Z axes
_HEAD = (_tag(0xC355) + _pad(COMMENT) + _tag(0x46C8) + _tag(0x24D1, 6) + _tag(0x76BA, 1) + struct.pack('<HHIi', 0xF099, 0, 0, -1) + _pad('tag_origin')
         + _tag(0xDD9A) + struct.pack('<HH3f', 0x9383, 0, 0, 0, 0) + struct.pack('<HH3f', 0x1C56, 0, 1, 1, 1)
         + struct.pack('<H3h', 0xDCFD, 32767, 0, 0) + struct.pack('<H3h', 0xCCDC, 0, 32767, 0) + struct.pack('<H3h', 0xFCBF, 0, 0, 32767))
# what follows each material's name, "Lambert" and "color": cast.MATERIAL_TAIL as export2bin writes it
_MAT_TAIL = bytes.fromhex(
    'd86d0000000000ff' 'ab6d0000' '00000000' '00000000' '00000000' '0000803f' 'ff370000' '00000000' '00000000' '00000000' '0000803f'
    '65420000' '00000000' '00000000' '00000000' '0000803f' '35c80000' 'cdcc4c3f' '00000000' '0cfe0000' '00000000' '00000000'
    '247e0000' '0000c040' '0000803f' '7c310000' '000080bf' '000080bf' '000080bf' '0000803f' '93e50000' '000080bf' '000080bf' '000080bf'
    '0000803f' '767d0000' '000080bf' '000080bf' 'c7830000' '000080bf' '000080bf' 'd25c0000' '000080bf')


def text6(x):
    """float(('%f' % v)) for every v of x, without formatting each one: the nearest integer to v x 1e6 (half to even, as '%f'), divided by 1e6
    (both exact operands: the division is correctly rounded, as parsing the decimal is). Values whose v x 1e6 lies within 1e-6 of a half
    (or within the product's own rounding error of one, for large values) are formatted one by one, so a rounding of the product never decides a tie. -> float64 array"""
    v = np.asarray(x, np.float64)
    y = v * 1e6
    q = np.rint(y)
    near = np.abs(np.abs(y - np.trunc(y)) - 0.5) < np.maximum(1e-6, np.abs(y) * 4e-16)          # within the product's own rounding of a half
    out = q / 1e6
    if near.any():
        idx = np.nonzero(near.ravel())[0]
        flat = out.reshape(-1)
        vf = v.reshape(-1)
        for i in idx.tolist():
            flat[i] = float('%f' % vf[i])
    return out


def _normal16(n6):
    """the text's normal (its 6-decimal value, text6) as export2bin stores it: float32, x 32767 in float32, half away from zero -> int16"""
    f = np.asarray(n6).astype(np.float32)
    m = np.floor(np.abs(f) * np.float32(32767) + np.float32(0.5)).astype(np.float32)
    return (np.sign(f) * m).astype(np.int16)


class NotLikeText(ValueError):
    """a piece export2bin would not convert (a normal past +-1: "TT_INT16NX3: Out of range value for NORMAL"), or with a value that is not a
    number: written as text instead (world.write_level), so the converter does with it exactly what it did before"""


def model_bin(arrays, ids, materials, flip):
    """the piece world.model_text would write, as export2bin's unpacked XMODEL_BIN -> (bytes, material names used, vertices, bounds, info)
    (bounds and info as the text gives them: cast.export_bounds counts the bone's OFFSET 0 0 0). NotLikeText: write the text."""
    tri = arrays['tri'].astype(np.int64)[ids]
    mat = arrays['tri_mat'][ids]
    used, inv = np.unique(tri, return_inverse=True)
    tri = inv.reshape(-1, 3)
    if flip:
        tri = tri[:, [0, 2, 1]]
    pos, nrm, uv, col = arrays['pos'][used], arrays['nrm'][used], arrays['uv'][used], arrays['col'][used]
    mids = [int(m) for m in np.unique(mat)]
    if not len(tri) or len(mids) > 255:          # (review 12-16) an empty piece, or more materials than a face's one byte holds: the text route
        raise NotLikeText('no triangles' if not len(tri) else '%d materials in one piece (a face stores its material in one byte)' % len(mids))
    local = np.zeros(max(mids) + 1 if mids else 1, np.int64)
    for i, m in enumerate(mids):
        local[m] = i
    nv, nf = len(used), len(tri)
    big = nv > 0xFFFF
    p6, n6, u6 = text6(pos), text6(nrm), text6(uv)
    if not (np.isfinite(p6).all() and np.isfinite(n6).all() and np.isfinite(u6).all()):
        raise NotLikeText('a position, normal or UV that is not a number')
    if (np.abs(n6) > 1.0).any():
        raise NotLikeText('a normal past +-1 (export2bin refuses the text: "Out of range value for NORMAL")')
    out = [_HEAD]
    if big:
        out.append(_tag(0x2AEC) + struct.pack('<I', nv))
        vd = np.dtype([('t0', '<u4'), ('i', '<u4'), ('t1', '<u4'), ('p', '<f4', 3), ('t2', '<u4'), ('t3', '<u4'), ('w', '<f4')])
        vt, ct = 0xB097, np.dtype([('t0', '<u4'), ('i', '<u4')])
    else:
        out.append(_tag(0x950D, nv))
        vd = np.dtype([('t0', '<u2'), ('i', '<u2'), ('t1', '<u4'), ('p', '<f4', 3), ('t2', '<u4'), ('t3', '<u4'), ('w', '<f4')])
        vt, ct = 0x8F03, np.dtype([('t0', '<u2'), ('i', '<u2')])
    v = np.zeros(nv, vd)
    v['t0'], v['i'], v['t1'], v['p'] = vt, np.arange(nv), 0x9383, p6.astype(np.float32)
    v['t2'], v['t3'], v['w'] = 0xEA46 | (1 << 16), 0xF1AB, 1.0
    out.append(v.tobytes())
    # one corner record per vertex (VERT, NORMAL, COLOR, UV 1), then the faces take theirs in material order
    cd = np.dtype([('v', ct), ('nt', '<u2'), ('n', '<i2', 3), ('ctag', '<u4'), ('c', 'u1', 4), ('ut', '<u4'), ('uv', '<f4', 2)])
    c = np.zeros(nv, cd)
    c['v']['t0'], c['v']['i'] = vt, np.arange(nv)
    c['nt'], c['n'] = 0x89EC, _normal16(n6)
    c['ctag'], c['c'] = 0x6DD8, col
    c['ut'], c['uv'] = 0x1AD4 | (1 << 16), u6.astype(np.float32)
    order = np.argsort(mat, kind='stable')
    lm = local[mat[order]]
    fd = np.dtype([('t', '<u2'), ('obj', 'u1'), ('mat', 'u1'), ('c', cd, 3)])
    f = np.zeros(nf, fd)
    f['t'], f['obj'], f['mat'] = 0x562F, lm, lm
    f['c'] = c[tri[order]]
    out.append(_tag(0xBE92) + struct.pack('<I', nf))
    out.append(f.tobytes())
    out.append(_tag(0x62AF, len(mids)))
    out += [_tag(0x87D4, i) + _pad('surf_%d' % i) for i in range(len(mids))]
    out.append(_tag(0xA1B2, len(mids)))
    out += [_tag(0xA700, i) + _pad(materials[m]) + _pad('Lambert') + _pad('color') + _MAT_TAIL for i, m in enumerate(mids)]
    names = [materials[m] for m in mids]
    lo = [min(0.0, float(x)) for x in p6.min(axis=0)] if nv else [0.0, 0.0, 0.0]
    hi = [max(0.0, float(x)) for x in p6.max(axis=0)] if nv else [0.0, 0.0, 0.0]
    info = dict(schema='greyhound-model-info-v1', faces=int(nf), verts=int(nv), bones=1, top_bone_index=0, most_weights=1, materials=names,
                mins=lo, maxs=hi, written_by='cwbo3.xmodel_bin (2026-12-16): the bytes export2bin makes of the text')
    return b''.join(out), names, nv, (pos.min(axis=0).tolist(), pos.max(axis=0).tolist()), info


def write(path, raw, info):
    """the level file ('*LZ4*' + size + LZ4 block) and its <level>.modelinfo.json beside it"""
    from . import material_conflicts as MC
    lz = MC._fast_lz4()
    path = str(path)
    block = None
    if lz is not None:
        try:
            block = lz.compress(raw, store_size=False)
        except Exception:          # noqa: BLE001 - (review 12-16) as write_bin: the all-literals block
            block = None
    if block is not None:
        with open(path, 'wb') as g:
            g.write(b'*LZ4*' + struct.pack('<I', len(raw)) + block)
    else:
        MC.write_bin(path, raw)
    stem = path[:-len('.XMODEL_BIN')] if path.upper().endswith('.XMODEL_BIN') else path
    with open(stem + '.modelinfo.json', 'w', encoding='utf8') as g:
        json.dump(info, g)
