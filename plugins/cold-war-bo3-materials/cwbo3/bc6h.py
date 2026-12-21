"""BC6H (the HDR block format Cold War's skies are stored in) -> float pixels, with numpy only.

decode_dds(path) -> (rgb float32 array (h, w, 3), w, h)   for a DDS with a DX10 header and format BC6H_UF16 (95) or BC6H_SF16 (96).
Checked bit for bit against a reference decoder on Cold War's 8192 x 4096 zm_silver skies (tools/test_bc6h.py runs it again when that
decoder is on the PC). The bit layout of the 14 block modes is the format's own (Microsoft's BC6H description)."""
import struct
from pathlib import Path

import numpy as np

# field ids: 0 rw 1 rx 2 ry 3 rz 4 gw 5 gx 6 gy 7 gz 8 bw 9 bx 10 by 11 bz 12 d (the shape)
RW, RX, RY, RZ, GW, GX, GY, GZ, BW, BX, BY, BZ, D = range(13)


def _r(f, a, b):
    return [(f, i) for i in (range(a, b + 1) if b >= a else range(a, b - 1, -1))]


def _one(f, i):
    return [(f, i)]


# per mode: (bits of the mode number, regions, transformed, endpoint bits, (delta bits r, g, b), the fields bit by bit after the mode number)
MODES = {
    0x00: (2, 2, True, 10, (5, 5, 5), _one(GY, 4) + _one(BY, 4) + _one(BZ, 4) + _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 4) + _one(GZ, 4) + _r(GY, 0, 3) + _r(GX, 0, 4) + _one(BZ, 0) + _r(GZ, 0, 3) + _r(BX, 0, 4) + _one(BZ, 1) + _r(BY, 0, 3) + _r(RY, 0, 4) + _one(BZ, 2) + _r(RZ, 0, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x01: (2, 2, True, 7, (6, 6, 6), _one(GY, 5) + _one(GZ, 4) + _one(GZ, 5) + _r(RW, 0, 6) + _one(BZ, 0) + _one(BZ, 1) + _one(BY, 4) + _r(GW, 0, 6) + _one(BY, 5) + _one(BZ, 2) + _one(GY, 4) + _r(BW, 0, 6) + _one(BZ, 3) + _one(BZ, 5) + _one(BZ, 4) + _r(RX, 0, 5) + _r(GY, 0, 3) + _r(GX, 0, 5) + _r(GZ, 0, 3) + _r(BX, 0, 5) + _r(BY, 0, 3) + _r(RY, 0, 5) + _r(RZ, 0, 5) + _r(D, 0, 4)),
    0x02: (5, 2, True, 11, (5, 4, 4), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 4) + _one(RW, 10) + _r(GY, 0, 3) + _r(GX, 0, 3) + _one(GW, 10) + _one(BZ, 0) + _r(GZ, 0, 3) + _r(BX, 0, 3) + _one(BW, 10) + _one(BZ, 1) + _r(BY, 0, 3) + _r(RY, 0, 4) + _one(BZ, 2) + _r(RZ, 0, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x06: (5, 2, True, 11, (4, 5, 4), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 3) + _one(RW, 10) + _one(GZ, 4) + _r(GY, 0, 3) + _r(GX, 0, 4) + _one(GW, 10) + _r(GZ, 0, 3) + _r(BX, 0, 3) + _one(BW, 10) + _one(BZ, 1) + _r(BY, 0, 3) + _r(RY, 0, 3) + _one(BZ, 0) + _one(BZ, 2) + _r(RZ, 0, 3) + _one(GY, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x0A: (5, 2, True, 11, (4, 4, 5), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 3) + _one(RW, 10) + _one(BY, 4) + _r(GY, 0, 3) + _r(GX, 0, 3) + _one(GW, 10) + _one(BZ, 0) + _r(GZ, 0, 3) + _r(BX, 0, 4) + _one(BW, 10) + _r(BY, 0, 3) + _r(RY, 0, 3) + _one(BZ, 1) + _one(BZ, 2) + _r(RZ, 0, 3) + _one(BZ, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x0E: (5, 2, True, 9, (5, 5, 5), _r(RW, 0, 8) + _one(BY, 4) + _r(GW, 0, 8) + _one(GY, 4) + _r(BW, 0, 8) + _one(BZ, 4) + _r(RX, 0, 4) + _one(GZ, 4) + _r(GY, 0, 3) + _r(GX, 0, 4) + _one(BZ, 0) + _r(GZ, 0, 3) + _r(BX, 0, 4) + _one(BZ, 1) + _r(BY, 0, 3) + _r(RY, 0, 4) + _one(BZ, 2) + _r(RZ, 0, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x12: (5, 2, True, 8, (6, 5, 5), _r(RW, 0, 7) + _one(GZ, 4) + _one(BY, 4) + _r(GW, 0, 7) + _one(BZ, 2) + _one(GY, 4) + _r(BW, 0, 7) + _one(BZ, 3) + _one(BZ, 4) + _r(RX, 0, 5) + _r(GY, 0, 3) + _r(GX, 0, 4) + _one(BZ, 0) + _r(GZ, 0, 3) + _r(BX, 0, 4) + _one(BZ, 1) + _r(BY, 0, 3) + _r(RY, 0, 5) + _r(RZ, 0, 5) + _r(D, 0, 4)),
    0x16: (5, 2, True, 8, (5, 6, 5), _r(RW, 0, 7) + _one(BZ, 0) + _one(BY, 4) + _r(GW, 0, 7) + _one(GY, 5) + _one(GY, 4) + _r(BW, 0, 7) + _one(GZ, 5) + _one(BZ, 4) + _r(RX, 0, 4) + _one(GZ, 4) + _r(GY, 0, 3) + _r(GX, 0, 5) + _r(GZ, 0, 3) + _r(BX, 0, 4) + _one(BZ, 1) + _r(BY, 0, 3) + _r(RY, 0, 4) + _one(BZ, 2) + _r(RZ, 0, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x1A: (5, 2, True, 8, (5, 5, 6), _r(RW, 0, 7) + _one(BZ, 1) + _one(BY, 4) + _r(GW, 0, 7) + _one(BY, 5) + _one(GY, 4) + _r(BW, 0, 7) + _one(BZ, 5) + _one(BZ, 4) + _r(RX, 0, 4) + _one(GZ, 4) + _r(GY, 0, 3) + _r(GX, 0, 4) + _one(BZ, 0) + _r(GZ, 0, 3) + _r(BX, 0, 5) + _r(BY, 0, 3) + _r(RY, 0, 4) + _one(BZ, 2) + _r(RZ, 0, 4) + _one(BZ, 3) + _r(D, 0, 4)),
    0x1E: (5, 2, False, 6, (6, 6, 6), _r(RW, 0, 5) + _one(GZ, 4) + _one(BZ, 0) + _one(BZ, 1) + _one(BY, 4) + _r(GW, 0, 5) + _one(GY, 5) + _one(BY, 5) + _one(BZ, 2) + _one(GY, 4) + _r(BW, 0, 5) + _one(GZ, 5) + _one(BZ, 3) + _one(BZ, 5) + _one(BZ, 4) + _r(RX, 0, 5) + _r(GY, 0, 3) + _r(GX, 0, 5) + _r(GZ, 0, 3) + _r(BX, 0, 5) + _r(BY, 0, 3) + _r(RY, 0, 5) + _r(RZ, 0, 5) + _r(D, 0, 4)),
    0x03: (5, 1, False, 10, (10, 10, 10), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 9) + _r(GX, 0, 9) + _r(BX, 0, 9)),
    0x07: (5, 1, True, 11, (9, 9, 9), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 8) + _one(RW, 10) + _r(GX, 0, 8) + _one(GW, 10) + _r(BX, 0, 8) + _one(BW, 10)),
    0x0B: (5, 1, True, 12, (8, 8, 8), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 7) + _r(RW, 11, 10) + _r(GX, 0, 7) + _r(GW, 11, 10) + _r(BX, 0, 7) + _r(BW, 11, 10)),
    0x0F: (5, 1, True, 16, (4, 4, 4), _r(RW, 0, 9) + _r(GW, 0, 9) + _r(BW, 0, 9) + _r(RX, 0, 3) + _r(RW, 15, 10) + _r(GX, 0, 3) + _r(GW, 15, 10) + _r(BX, 0, 3) + _r(BW, 15, 10)),
}
SHAPES = [0xCCCC, 0x8888, 0xEEEE, 0xECC8, 0xC880, 0xFEEC, 0xFEC8, 0xEC80, 0xC800, 0xFFEC, 0xFE80, 0xE800, 0xFFE8, 0xFF00, 0xFFF0, 0xF000,
          0xF710, 0x008E, 0x7100, 0x08CE, 0x008C, 0x7310, 0x3100, 0x8CCE, 0x088C, 0x3110, 0x6666, 0x366C, 0x17E8, 0x0FF0, 0x718E, 0x399C]
ANCHOR2 = [15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2]
W3 = np.array([0, 9, 18, 27, 37, 46, 55, 64], np.int64)
W4 = np.array([0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64], np.int64)


def _bits(lo, hi, pos, n):
    """n bits starting at bit `pos` of each 128-bit block (lo, hi are uint64 arrays; pos an int or an int array per block) -> int64"""
    pos = np.asarray(pos, np.uint64)
    one = np.uint64(1)
    a = np.where(pos < 64, lo >> np.minimum(pos, np.uint64(63)), hi >> np.minimum(np.where(pos >= 64, pos - np.uint64(64), np.uint64(0)), np.uint64(63)))
    over = (pos < 64) & (pos + np.uint64(n) > 64)          # the field runs from the low word into the high one
    sh = np.where(over, np.uint64(64) - pos, np.uint64(0))
    a = np.where(over, a | (hi << np.minimum(sh, np.uint64(63))), a)
    return (a & ((one << np.uint64(n)) - one)).astype(np.int64)


def _sext(v, bits):
    m = np.int64(1) << np.int64(bits - 1)
    return (v ^ m) - m


def _unq(c, bits, signed):
    """the format's unquantization of an endpoint component to 16 bits"""
    c = c.astype(np.int64)
    if not signed:
        if bits >= 15:
            return c
        full = (np.int64(1) << np.int64(bits)) - 1
        return np.where(c == 0, 0, np.where(c == full, 0xFFFF, ((c << 15) + 0x4000) >> (bits - 1)))
    if bits >= 16:
        return c
    s = c < 0
    a = np.abs(c)
    full = (np.int64(1) << np.int64(bits - 1)) - 1
    u = np.where(a == 0, 0, np.where(a >= full, 0x7FFF, ((a << 15) + 0x4000) >> (bits - 1)))
    return np.where(s, -u, u)


def decode_blocks(data, w, h, signed=False):
    """BC6H blocks (bytes, (h/4)*(w/4)*16) -> float32 (h, w, 3)"""
    bw, bh = (w + 3) // 4, (h + 3) // 4
    blk = np.frombuffer(data, '<u8', bw * bh * 2).reshape(-1, 2)
    lo, hi = blk[:, 0].copy(), blk[:, 1].copy()
    n = len(lo)
    out = np.zeros((n, 16, 3), np.float32)
    m2 = (lo & np.uint64(3)).astype(np.int64)
    m5 = (lo & np.uint64(31)).astype(np.int64)
    mode = np.where(m2 < 2, m2, m5)
    px = np.arange(16)
    for code, (mbits, regions, transformed, epb, delta, layout) in MODES.items():
        sel = np.nonzero(mode == code)[0]
        if not len(sel):
            continue
        l, hgh = lo[sel], hi[sel]
        f = np.zeros((13, len(sel)), np.int64)
        for k, (fid, bit) in enumerate(layout):
            f[fid] |= _bits(l, hgh, mbits + k, 1) << bit
        e = np.zeros((len(sel), 4, 3), np.int64)          # endpoints w, x, y, z
        for ch, (b0, db) in enumerate(zip((RW, GW, BW), delta)):
            base = f[b0]
            e[:, 0, ch] = base
            for j in range(1, 4 if regions == 2 else 2):
                v = f[b0 + j]
                if transformed:
                    v = (base + _sext(v, db)) & ((np.int64(1) << np.int64(epb)) - 1)
                e[:, j, ch] = v
        if signed:
            e = _sext(e, epb)
        e = _unq(e, epb, signed)
        if regions == 2:
            shape = f[D]
            masks = np.array(SHAPES, np.int64)[shape]
            subset = (masks[:, None] >> px[None, :]) & 1          # (blocks, 16)
            anchor2 = np.array(ANCHOR2, np.int64)[shape]
            ibits, pos0, weights = 3, 82, W3
        else:
            subset = np.zeros((len(sel), 16), np.int64)
            anchor2 = np.full(len(sel), -1, np.int64)
            ibits, pos0, weights = 4, 65, W4
        # index bits: every pixel has ibits, an anchor pixel one less (its top bit is 0)
        is_anchor = (px[None, :] == 0) | (px[None, :] == anchor2[:, None])
        nb = np.where(is_anchor, ibits - 1, ibits)
        start = pos0 + np.concatenate([np.zeros((len(sel), 1), np.int64), np.cumsum(nb, 1)[:, :-1]], 1)
        idx = np.zeros((len(sel), 16), np.int64)
        for p in range(16):
            full = _bits(l, hgh, start[:, p], ibits)
            idx[:, p] = np.where(is_anchor[:, p], full & ((1 << (ibits - 1)) - 1), full)
        wgt = weights[idx]                                  # (blocks, 16)
        a = np.take_along_axis(e, (subset * 2)[:, :, None].repeat(3, 2), 1)          # endpoint 0 of the pixel's region
        b = np.take_along_axis(e, (subset * 2 + 1)[:, :, None].repeat(3, 2), 1)
        c = (a * (64 - wgt[:, :, None]) + b * wgt[:, :, None] + 32) >> 6
        if signed:
            c = np.where(c < 0, -((-c * 31) >> 5), (c * 31) >> 5)
            half = np.where(c < 0, (-c) | 0x8000, c).astype(np.uint16)
        else:
            half = ((c * 31) >> 6).astype(np.uint16)
        out[sel] = half.view(np.float16).astype(np.float32)
    img = out.reshape(bh, bw, 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 3)
    return img[:h, :w]


def decode_dds(path):
    d = Path(path).read_bytes()
    if d[:4] != b'DDS ' or d[84:88] != b'DX10':
        raise ValueError('not a DDS file with a DX10 header: %s' % path)
    h, w = struct.unpack_from('<II', d, 12)
    fmt = struct.unpack_from('<I', d, 128)[0]
    if fmt not in (95, 96):
        raise ValueError('the picture is not BC6H (its format number is %d): %s' % (fmt, path))
    return decode_blocks(d[148:], w, h, signed=fmt == 96), w, h


def write_exr(path, rgb):
    """float RGB (h, w, 3) -> an uncompressed half-float RGBA EXR (alpha 1), the form Black Ops 3 takes for an HDR picture"""
    h, w, _ = rgb.shape

    def attr(n, t, v):
        return n.encode() + b'\0' + t.encode() + b'\0' + struct.pack('<i', len(v)) + v
    chans = b''.join(c.encode() + b'\0' + struct.pack('<i', 1) + b'\0\0\0\0' + struct.pack('<ii', 1, 1) for c in 'ABGR') + b'\0'
    hdr = (b'\x76\x2f\x31\x01' + struct.pack('<i', 2) + attr('channels', 'chlist', chans) + attr('compression', 'compression', b'\0') +
           attr('dataWindow', 'box2i', struct.pack('<4i', 0, 0, w - 1, h - 1)) + attr('displayWindow', 'box2i', struct.pack('<4i', 0, 0, w - 1, h - 1)) +
           attr('lineOrder', 'lineOrder', b'\0') + attr('pixelAspectRatio', 'float', struct.pack('<f', 1)) +
           attr('screenWindowCenter', 'v2f', struct.pack('<ff', 0, 0)) + attr('screenWindowWidth', 'float', struct.pack('<f', 1)) + b'\0')
    line = 8 + w * 2 * 4
    start = len(hdr) + 8 * h
    half = np.clip(rgb, 0, 65504).astype('<f2')
    rows = np.empty((h, line), np.uint8)
    rows[:, :8] = np.frombuffer(b''.join(struct.pack('<ii', y, w * 2 * 4) for y in range(h)), np.uint8).reshape(h, 8)
    planes = np.stack([np.ones((h, w), '<f2'), half[..., 2], half[..., 1], half[..., 0]], 1)          # A B G R, each a row of w halves
    rows[:, 8:] = planes.reshape(h, -1).view(np.uint8)
    with open(path, 'wb') as f:
        f.write(hdr)
        f.write(b''.join(struct.pack('<Q', start + y * line) for y in range(h)))
        f.write(rows.tobytes())


def halve(rgb, width):
    """box average down to `width` (a power-of-two step), in linear float: the picture keeps its energy"""
    h, w, _ = rgb.shape
    f = max(1, w // width)
    if f == 1:
        return rgb
    return rgb[:h // f * f, :w // f * f].reshape(h // f, f, w // f, f, 3).mean((1, 3), dtype=np.float32)
