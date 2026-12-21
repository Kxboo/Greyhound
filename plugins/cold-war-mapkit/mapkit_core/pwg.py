"""The viewer's mesh files, smaller: PWG2 (read by cw_view next to the old PWG1).

PWG1 (old):  b'PWG1' u32 nv u32 ni | nv x 3 f32 positions | ni x u32 indices          (12 bytes a vertex, 4 an index)
PWG2:        b'PWG2' u32 nv u32 ni u8 mode u8 0 u8 0 u8 0 f32 step i32 ox i32 oy i32 oz u32 len_pos u32 len_idx | pos blob | idx blob

    mode 0  LOSSLESS: the positions are the exact f32 values. Blob: zlib of the 12-byte vertices split into byte planes (all first bytes,
            all second bytes ...), which puts the alike bytes together; the numbers come back bit for bit.
    mode 1  GRID: every position is snapped to one grid of `step` units shared by every file of every map (default 1/32 unit), so two
            pieces that meet at the same point still meet after snapping (no cracks). Stored as whole grid steps from (ox, oy, oz),
            each vertex as the difference to the one before it (zigzag), byte planes, zlib. Largest error: step / 2 on each axis.

Indices in both: each as the difference to the one before it (zigzag), as u16 planes when every difference fits, else u32, then zlib.
Placements (inst.bin: where each model is, its rotation and scale) are not touched: they stay f32.
"""
import struct
import zlib

import numpy as np

MAGIC1, MAGIC2 = b'PWG1', b'PWG2'
LOSSLESS, GRID = 0, 1
STEP = 1.0 / 32
LEVEL = 6


def _zigzag(a):
    a = a.astype(np.int64)
    return ((a << 1) ^ (a >> 63)).astype(np.uint64)


def _unzigzag(u):
    u = u.astype(np.uint64)
    return ((u >> np.uint64(1)).astype(np.int64)) ^ (-(u & np.uint64(1)).astype(np.int64))


def _planes(arr_bytes, width):
    """bytes of n items of `width` bytes -> the bytes in planes (byte 0 of each item, then byte 1 ...)"""
    a = np.frombuffer(arr_bytes, np.uint8).reshape(-1, width)
    return a.T.copy().tobytes()


def _unplanes(b, width):
    a = np.frombuffer(b, np.uint8).reshape(width, -1)
    return a.T.copy().tobytes()


def _enc_idx(idx):
    d = _zigzag(np.diff(idx.astype(np.int64), prepend=0))
    wide = bool(d.size) and int(d.max()) > 0xFFFF
    raw = d.astype(np.uint32 if wide else np.uint16).tobytes()
    return bytes([1 if wide else 0]) + zlib.compress(_planes(raw, 4 if wide else 2), LEVEL)


def _dec_idx(b, ni):
    wide = b[0] == 1
    raw = _unplanes(zlib.decompress(b[1:]), 4 if wide else 2)
    d = np.frombuffer(raw, np.uint32 if wide else np.uint16)[:ni]
    return np.cumsum(_unzigzag(d)).astype(np.uint32)


def encode(pos, idx, mode=GRID, step=STEP):
    """pos (n, 3) f32, idx (m,) u32 -> PWG2 bytes"""
    pos = np.ascontiguousarray(pos, np.float32).reshape(-1, 3)
    idx = np.ascontiguousarray(idx, np.uint32).reshape(-1)
    nv, ni = len(pos), len(idx)
    o = (0, 0, 0)
    if mode == LOSSLESS:
        pb = zlib.compress(_planes(pos.tobytes(), 12), LEVEL)
    else:
        g = np.round(pos.astype(np.float64) / step).astype(np.int64)
        o = tuple(int(x) for x in (g.min(0) if nv else (0, 0, 0)))
        g -= np.array(o, np.int64)
        d = _zigzag(np.diff(g, axis=0, prepend=np.zeros((1, 3), np.int64)).reshape(-1))
        pb = zlib.compress(_planes(d.astype(np.uint32).tobytes(), 4), LEVEL)
    ib = _enc_idx(idx)
    head = MAGIC2 + struct.pack('<IIBBBBfiiiII', nv, ni, mode, 0, 0, 0, step, o[0], o[1], o[2], len(pb), len(ib))
    return head + pb + ib


def decode(b):
    """PWG1 or PWG2 bytes -> (pos (n, 3) f32, idx (m,) u32)"""
    if b[:4] == MAGIC1:
        nv, ni = struct.unpack_from('<II', b, 4)
        return np.frombuffer(b, np.float32, nv * 3, 12).reshape(-1, 3), np.frombuffer(b, np.uint32, ni, 12 + nv * 12)
    nv, ni, mode, _a, _b, _c, step, ox, oy, oz, lp, li = struct.unpack_from('<IIBBBBfiiiII', b, 4)
    at = 4 + struct.calcsize('<IIBBBBfiiiII')
    pb, ib = b[at:at + lp], b[at + lp:at + lp + li]
    if mode == LOSSLESS:
        pos = np.frombuffer(_unplanes(zlib.decompress(pb), 12), np.float32).reshape(-1, 3)
    else:
        d = np.frombuffer(_unplanes(zlib.decompress(pb), 4), np.uint32).astype(np.uint64)
        g = np.cumsum(_unzigzag(d).reshape(-1, 3), axis=0) + np.array((ox, oy, oz), np.int64)
        pos = (g.astype(np.float64) * step).astype(np.float32)
    return pos, _dec_idx(ib, ni)


def pwg1(pos, idx):
    pos = np.ascontiguousarray(pos, np.float32).reshape(-1, 3)
    idx = np.ascontiguousarray(idx, np.uint32).reshape(-1)
    return MAGIC1 + struct.pack('<II', len(pos), len(idx)) + pos.tobytes() + idx.tobytes()
