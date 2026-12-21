r"""Read the world pieces of an installed (or packaged) Cold War port: every XMODEL_BIN the world prefab places, as triangles per material
with the real per-corner normal, colour and UV. (2026-12-13, world injection test on mp_raid)

XMODEL_BIN (uncompressed LZ4 or LZ4; layouts as cwbo3/uv_repair.py and cwbo3/siege.py read them):
  vertex count 0x950D u16 | 0x2EF0 / 0x2AEC u32, then per vertex 0x8F03 u16 / 0x97B0 u32 index and OFFSET 0x9383? -> siege.bin_positions
  faces: NUMFACES 0xBE92 u32, per face TRI 0x562F + object u8 + material u8, per corner VERT 0x8F03 + u16 (or 0xB097 + pad + u32),
  NORMAL 0x89EC + 3 x i16 (/ 32767), COLOR 0x6DD8 + u16 + RGBA u8, UV 0x1AD4 + u16 count + count x 2 x f32 (the first set is used)
  materials: block 0xA1B2 + count, records 00 A7 <u16 index> <name NUL-padded to 4> ...
"""
import re
import struct
import sys
from pathlib import Path

import numpy as np

NUMFACES = b'\x92\xbe\x00\x00'
MATREC = re.compile(rb'\x00\xa7(..)([\x20-\x7e]{1,255})\x00', re.S)


def lz4_decode(src, size):
    """LZ4 block decoder (the plug-in's material_conflicts.lz4_decode, copied so this folder works on its own)"""
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]; i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]; i += 1; lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]; i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8); i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]; i += 1; ml += b
                if b != 255:
                    break
        ml += 4
        s = len(dst) - off
        if off >= ml:
            dst += dst[s:s + ml]
        else:
            chunk = bytes(dst[s:])
            dst += (chunk * (ml // off + 1))[:ml]
    return bytes(dst[:size])


def decode(path):
    d = Path(path).read_bytes()
    if d[:5] != b'*LZ4*':
        raise ValueError('not an XMODEL_BIN: %s' % path)
    return lz4_decode(d[9:], struct.unpack_from('<I', d, 5)[0])


def bin_positions(d):
    """vertex positions of an uncompressed XMODEL_BIN, in file order (the plug-in's siege.bin_positions, copied)"""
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
        if d[j:j + 2] == b'\x46\xea':
            j += 4 + 8 * struct.unpack_from('<H', d, j + 2)[0]
    return np.array(pos, np.float64)


def material_names(raw):
    h = raw.rfind(b'\xb2\xa1')
    out = {}
    for m in MATREC.finditer(raw, h if h >= 0 else 0):
        if (m.start()) % 4 == 0:
            out.setdefault(struct.unpack('<H', m.group(1))[0], m.group(2).decode('ascii'))
    return out


def faces(raw):
    """-> dict(mat (F,) u8, vidx (F,3), nrm (F,3,3), col (F,3,4) u8, uv (F,3,2)) ; vectorised when every corner has the fixed 32-byte form"""
    first = j = raw.find(NUMFACES)
    while j >= 0 and not (raw[j + 8:j + 10] == b'\x2f\x56' or raw[j + 4:j + 8] == b'\0\0\0\0'):
        j = raw.find(NUMFACES, j + 1)
    if j < 0:
        if first >= 0:
            raise ValueError('no face list of a known layout')
        return None
    nf = struct.unpack_from('<I', raw, j + 4)[0]
    j += 8
    FACE = np.dtype([('tag', '<u2'), ('obj', 'u1'), ('mat', 'u1'),
                     ('c', [('vt', '<u2'), ('vi', '<u2'), ('nt', '<u2'), ('n', '<i2', 3), ('ct', '<u2'), ('cp', '<u2'), ('rgba', 'u1', 4),
                            ('ut', '<u2'), ('un', '<u2'), ('uv', '<f4', 2)], 3)])
    if j + FACE.itemsize * nf <= len(raw):
        a = np.frombuffer(raw, FACE, nf, j)
        c = a['c']
        if ((a['tag'] == 0x562F).all() and (c['vt'] == 0x8F03).all() and (c['nt'] == 0x89EC).all() and (c['ct'] == 0x6DD8).all()
                and (c['ut'] == 0x1AD4).all() and (c['un'] == 1).all()):
            return dict(mat=a['mat'].copy(), vidx=c['vi'].astype(np.int64), nrm=c['n'].astype(np.float64) / 32767.0,
                        col=c['rgba'].copy(), uv=c['uv'].astype(np.float64))
    # general form (32-bit vertex indices, several UV sets): one face at a time
    mat = np.zeros(nf, np.uint8); vidx = np.zeros((nf, 3), np.int64); nrm = np.zeros((nf, 3, 3)); col = np.zeros((nf, 3, 4), np.uint8)
    uv = np.zeros((nf, 3, 2))
    for t in range(nf):
        if raw[j:j + 2] != b'\x2f\x56':
            raise ValueError('face %d: unknown face tag' % t)
        mat[t] = raw[j + 3]
        j += 4
        for k in range(3):
            tg = raw[j:j + 2]
            if tg == b'\x03\x8f':
                vidx[t, k] = struct.unpack_from('<H', raw, j + 2)[0]; j += 4
            elif tg == b'\x97\xb0':
                vidx[t, k] = struct.unpack_from('<I', raw, j + 4)[0]; j += 8
            else:
                raise ValueError('face %d: unknown corner tag %s' % (t, tg.hex()))
            if raw[j:j + 2] != b'\xec\x89':
                raise ValueError('face %d: no normal' % t)
            nrm[t, k] = np.array(struct.unpack_from('<3h', raw, j + 2)) / 32767.0; j += 8
            if raw[j:j + 2] != b'\xd8\x6d':
                raise ValueError('face %d: no colour' % t)
            col[t, k] = np.frombuffer(raw, 'u1', 4, j + 4); j += 8
            if raw[j:j + 2] != b'\xd4\x1a':
                raise ValueError('face %d: no UV' % t)
            n = struct.unpack_from('<H', raw, j + 2)[0]
            uv[t, k] = struct.unpack_from('<2f', raw, j + 4); j += 4 + 8 * n
    return dict(mat=mat, vidx=vidx, nrm=nrm, col=col, uv=uv)


def read_piece(path):
    """one world model file -> {material name: dict(pos (V,3), nrm, col, uv, tris (T,3))} (corners welded when identical)"""
    raw = decode(path)
    pos = bin_positions(raw)
    names = material_names(raw)
    f = faces(raw)
    out = {}
    if f is None:
        return out
    for m in np.unique(f['mat']):
        sel = f['mat'] == m
        vi = f['vidx'][sel].reshape(-1)
        n = f['nrm'][sel].reshape(-1, 3)
        c = f['col'][sel].reshape(-1, 4)
        u = f['uv'][sel].reshape(-1, 2)
        key = np.concatenate([vi[:, None].astype(np.float64), np.round(n, 4), c.astype(np.float64), u], axis=1)
        uk, inv = np.unique(key, axis=0, return_inverse=True)
        out[names.get(int(m), 'material_%d' % m)] = dict(pos=pos[uk[:, 0].astype(np.int64)], nrm=uk[:, 1:4], col=uk[:, 4:8].astype(np.uint8),
                                                        uv=uk[:, 8:10], tris=inv.reshape(-1, 3))
    return out
