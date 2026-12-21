"""Cold War xanims read offline from a prepared zone, and posed on their model's skeleton. EXPERIMENTAL (2026-12-07, for cwbo3.scenes).

The record (0x120 bytes; field places from Greyhound's BOCWXAnim, GameBlackOpsCWAssetLayouts.h): +0x08 bone ids (u32 string index each),
+0x18 delta parts (root motion), +0x38 notifications (0x20 each), +0x58 data bytes, +0x68 random data bytes, +0x70 name hash, +0x78 data ints,
+0x88 data shorts, +0x90 random data shorts, +0xA8 stream record (0 = the keys are in the zone), +0xB0 frame rate f32, +0xCC random shorts
count, +0xD4 data bytes count, +0xD8 ints count, +0xDC shorts count, +0xE4 random bytes count, +0xEC nine bone counts u16 (none / 2D / 3D
rotated, 2D / 3D static rotated, byte / short / static / none translated), +0xFE total bones, +0x100 notification count, +0x104 frames u16.
+0x48 effects the clip carries on a bone (0x20 each: fx name hash u64, 0 u32, bone string index u32, 1 u32, string index u32, 0 u64; the count is
the byte at +0x117). Found 2026-12-07 on mp_sm_central: both warning beacon spins carry a spot light (the beam that sweeps the wall) and a lens
flare on the reflector bone 543; every other clip of the zone has +0x48 = 0 and +0x117 = 0. The list is not only effects: mp_sm_finance's
camera pan has one entry with hash 0 (strings 507 / 60, bone 2): whether a hash names an effect is for the caller to check (scene_fx does).
An inline (all ff) pointer's data is where the zone walk recorded it (PZone.tgt); a block pointer is placed by PZone.block_target.
The keys are decoded in Greyhound's stage order (CoDXAnimTranslator.cpp, Cold War: QuatPackingA rotations, min/size translations, a frame
index is a byte when the clip has at most 255 frames, else a short from the data shorts; no inline index tables).
Bones are matched to the model's skeleton by string index (both are indices into the same zone's string table): no bone name is needed.
Checked on mp_sm_central: the warning beacon's spin (38 frames, bone 543) and the security camera's pan (540 frames, bone 523).
"""
import math
import struct

import numpy as np

INLINE = 0xFFFFFFFFFFFFFFFF
M63 = 0x7FFFFFFFFFFFFFFF


def quat_a(v):
    """QuatPackingA (u64) -> (x, y, z, w)"""
    axis, ws = v & 3, v >> 63
    v >>= 2

    def s20(x):
        x &= 0xFFFFF
        return x - 0x100000 if x > 0x7FFFF else x
    x, y, z = (s20(v >> s) / 1048575.0 * 1.41421 for s in (0, 20, 40))
    w = math.sqrt(max(0.0, 1 - x * x - y * y - z * z))
    w = -w if ws else w
    return [(w, x, y, z), (x, y, z, w), (y, z, w, x), (z, w, x, y)][axis]


def quat_2da(v):
    """QuatPacking2DA (u32) -> (0, 0, z, w): a rotation about the bone's Z"""
    ws = (v >> 30) & 1
    z = struct.unpack('<f', struct.pack('<I', v & 0xBFFFFFFF))[0]
    w = math.sqrt(max(0.0, 1 - z * z))
    return (0.0, 0.0, z, -w if ws else w)


class _Cur:
    def __init__(self, raw, at):
        self.raw, self.at = raw, at

    def take(self, fmt):
        v = struct.unpack_from(fmt, self.raw, self.at)
        self.at += struct.calcsize(fmt)
        return v if len(v) > 1 else v[0]


def read(pz, R):
    """the xanim record at zone position R -> dict(name, frames, rate, bones [string index], rot {bone: [(frame, q)]}, trans {bone: [(frame, xyz)]},
    notes, delta, problems). Raises ValueError when a data array cannot be placed."""
    raw = pz.raw
    u16 = lambda o: struct.unpack_from('<H', raw, R + o)[0]          # noqa: E731
    u32 = lambda o: struct.unpack_from('<I', raw, R + o)[0]          # noqa: E731
    u64 = lambda o: struct.unpack_from('<Q', raw, R + o)[0]          # noqa: E731
    counts = [u16(0xEC + 2 * i) for i in range(9)]
    total, frames, nnotes, nfx = u16(0xFE), u16(0x104), raw[R + 0x100], raw[R + 0x117]
    sizes = {0x08: 4 * total, 0x58: u32(0xD4), 0x68: u32(0xE4), 0x78: 4 * u32(0xD8), 0x88: 2 * u32(0xDC), 0x90: 2 * u32(0xCC), 0x38: 0x20 * nnotes,
             0x48: 0x20 * nfx}
    problems = []
    if u64(0xA8):
        raise ValueError('its keys are streamed from the game packages (not in the zone): not read yet')

    def at(off):
        p, size = u64(off), sizes[off]
        if p == 0 or size == 0:
            return None
        if p == INLINE:
            t = pz.tgt.get(R + off)
        else:
            t = pz.block_target(p, size)
            if t is None:
                t = pz.tgt.get(R + off)
        if t is None or t < 0:
            raise ValueError('its data at +0x%x (%d bytes) could not be placed in the zone' % (off, size))
        return t
    ids = struct.unpack_from('<%dI' % total, raw, at(0x08)) if total else ()
    cur = {k: _Cur(raw, at(k)) if at(k) is not None else None for k in (0x58, 0x68, 0x78, 0x88, 0x90)}
    B, RB, I, S, RS = (cur[k] for k in (0x58, 0x68, 0x78, 0x88, 0x90))
    big_frames, big_bones = frames > 255, total > 255
    idx = (lambda: S.take('<H')) if big_frames else (lambda: B.take('<B'))          # noqa: E731
    bone_no = (lambda: S.take('<H')) if big_bones else (lambda: B.take('<B'))          # noqa: E731
    rot, trans = {}, {}
    none_r, r2, r3, s2, s3, tn, tp, ts, _tz = counts
    b = 0
    for _ in range(none_r):
        rot[b] = [(0, (0.0, 0.0, 0.0, 1.0))]
        b += 1
    for _ in range(r2):
        n = S.take('<H') + 1
        keys = [RS.take('<I') for _k in range(n)]
        rot[b] = [(idx(), quat_2da(k)) for k in keys]
        b += 1
    for _ in range(r3):
        n = S.take('<H') + 1
        keys = [RS.take('<Q') for _k in range(n)]
        rot[b] = [(idx(), quat_a(k)) for k in keys]
        b += 1
    for _ in range(s2):
        rot[b] = [(0, quat_2da(S.take('<I')))]
        b += 1
    for _ in range(s3):
        rot[b] = [(0, quat_a(S.take('<Q')))]
        b += 1
    for _ in range(tn):          # byte translations: bone, key count, min / size (ints), then 3 random bytes per key
        bone = bone_no()
        n = S.take('<H') + 1
        mn, sz = I.take('<3f'), I.take('<3f')
        vals = [RB.take('<3B') for _k in range(n)]
        trans[bone] = [(idx(), tuple(sz[j] * v[j] + mn[j] for j in range(3))) for v in vals]
    for _ in range(tp):          # short translations: 3 random shorts per key
        bone = bone_no()
        n = S.take('<H') + 1
        mn, sz = I.take('<3f'), I.take('<3f')
        vals = [RS.take('<3H') for _k in range(n)]
        trans[bone] = [(idx(), tuple(sz[j] * v[j] + mn[j] for j in range(3))) for v in vals]
    for _ in range(ts):
        xyz = I.take('<3f')
        trans[bone_no()] = [(0, tuple(xyz))]
    notes = []
    na = at(0x38)
    for k in range(nnotes if na is not None else 0):
        h, tag = struct.unpack_from('<QI', raw, na + 0x20 * k)
        notes.append(dict(hash='%x' % (h & 0xFFFFFFFFFFFFFFF), tag=tag, frame=int(frames * struct.unpack_from('<f', raw, na + 0x20 * k + 0x18)[0])))
    fx = []
    if nfx and u64(0x48):
        try:
            fa = at(0x48)
        except ValueError as e:
            fa = None
            problems.append('effects on bones: %s' % e)
        for k in range(nfx if fa is not None else 0):
            h, _z, bone, flag, sidx, _z2 = struct.unpack_from('<QIIIIQ', raw, fa + 0x20 * k)
            fx.append(dict(fx=h & M63, bone=bone, flag=flag, string=sidx))
    delta = u64(0x18) not in (0,)
    for name, c, want in (('data shorts', S, sizes[0x88]), ('random shorts', RS, sizes[0x90]), ('data ints', I, sizes[0x78]), ('random bytes', RB, sizes[0x68])):
        if c is not None and c.at - at({'data shorts': 0x88, 'random shorts': 0x90, 'data ints': 0x78, 'random bytes': 0x68}[name]) != want:
            problems.append('%s: %d of %d bytes used' % (name, c.at - at({'data shorts': 0x88, 'random shorts': 0x90, 'data ints': 0x78, 'random bytes': 0x68}[name]), want))
    return dict(name=u64(0x70) & M63, frames=frames, rate=struct.unpack_from('<f', raw, R + 0xB0)[0], bones=list(ids), rot=rot, trans=trans,
                notes=notes, fx=fx, delta=delta, problems=problems)


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def _qrot(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    t = 2 * np.cross(u, v)
    return np.asarray(v) + w * t + np.cross(u, t)


def _sample(keys, f, slerp):
    """value of a key list [(frame, value)] at frame f (linear; quaternions normalised lerp along the short way)"""
    if len(keys) == 1 or f <= keys[0][0]:
        return keys[0][1]
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f <= f1:
            t = 0.0 if f1 == f0 else (f - f0) / (f1 - f0)
            if slerp:
                d = sum(a * c for a, c in zip(v0, v1))
                s = -1.0 if d < 0 else 1.0
                q = tuple(a * (1 - t) + s * c * t for a, c in zip(v0, v1))
                n = math.sqrt(sum(c * c for c in q)) or 1.0
                return tuple(c / n for c in q)
            return tuple(a * (1 - t) + c * t for a, c in zip(v0, v1))
    return keys[-1][1]


def pose(anim, skeleton):
    """model-space bone poses for every frame -> (rest (N,3), rest rotations (N,4), positions (F,N,3), rotations (F,N,4)). skeleton = PZone.skeleton()
    bones (id, parent, lpos, lrot, pos, rot). A bone the clip names takes its rotation / translation from the clip (a named bone without
    rotation keys is turned to identity, as Greyhound does); every other bone keeps its bind pose. Frames 0..frames (the last = the first
    of the next loop)."""
    bones = skeleton['bones']
    by_id = {b['id']: i for i, b in enumerate(bones)}
    rot_of, tr_of, missing = {}, {}, []
    for k, sid in enumerate(anim['bones']):
        i = by_id.get(sid)
        if i is None:
            missing.append(sid)
            continue
        if k in anim['rot']:
            rot_of[i] = anim['rot'][k]
    for k, keys in anim['trans'].items():
        if 0 <= k < len(anim['bones']) and anim['bones'][k] in by_id:
            tr_of[by_id[anim['bones'][k]]] = keys
    n, F = len(bones), anim['frames'] + 1
    P = np.zeros((F, n, 3))
    Q = np.zeros((F, n, 4))
    for f in range(F):
        for i, b in enumerate(bones):
            lr = _sample(rot_of[i], f, True) if i in rot_of else b['lrot']
            # (2026-12-12, mp_satellite parachute: 768 of 768 translation tracks are ~0 at frame 0 while rotations equal the bind pose)
            # Cold War world clips are RELATIVE (Greyhound CoDXAnimTranslator: WraithAnimationType::Relative): a translation key is
            # ADDED to the bone's rest position, rotations are absolute. Taken as a position it pulled every keyed bone onto its parent.
            lp = tuple(float(x) for x in np.add(b['lpos'], _sample(tr_of[i], f, False))) if i in tr_of else b['lpos']
            p = b['parent']
            if p < 0:
                Q[f, i], P[f, i] = lr, lp
            else:
                Q[f, i] = _qmul(tuple(Q[f, p]), lr)
                P[f, i] = P[f, p] + _qrot(tuple(Q[f, p]), np.array(lp, float))
    rest = np.array([b['pos'] for b in bones], float)
    rest_q = np.array([b['rot'] for b in bones], float)
    return rest, rest_q, P, Q, missing


def siege_frames(rest_q, P, Q):
    """BO3 siege form (nodes rotate about their rest position, rest rotation identity): q = Q_f * inverse(Q_rest), positions absolute"""
    inv = rest_q * np.array([-1, -1, -1, 1.0])
    out = np.zeros_like(Q)
    for f in range(Q.shape[0]):
        for i in range(Q.shape[1]):
            out[f, i] = _qmul(tuple(Q[f, i]), tuple(inv[i]))
    out /= np.linalg.norm(out, axis=2, keepdims=True)
    return P, out
