r"""(2026-12-13) Model levels whose texture coordinates are not numbers (NaN / infinity) stop Black Ops 3's linker.

mp_drive: p9_rm_drv_projector_vintage, as Greyhound wrote it from Cold War, has UVs that are not numbers in four of its five levels (LOD0 99
corners, LOD3 13,860). The linker builds every vertex's tangent from its UVs, and stops on the first broken one: 377 asserts
"(fabs( Vec3LengthSq( vert->tangent ) - 1 ) < 0.001f * 2)" (buildmds.cpp:2729..2733) and the link did not finish.

repair(raw): every corner whose UV is not a number gets the mean of its triangle's good corners (0 0 when none is good): the triangle keeps a
colour from its own picture instead of a broken one. Nothing else in the file changes. The faces of an XMODEL_BIN, read from NUMFACES (0xBE92):
    TRI 0x562F + u16 | per corner: VERT 0x8F03 + u16 (or 0xB097 + u16 pad + u32) | NORMAL 0x89EC + 3 x i16 | COLOR 0x6DD8 + u16 + 4 x u8 |
    UV 0x1AD4 + u16 count + count x 2 x f32.
"""
import math
import re
import struct
from pathlib import Path

import numpy as np

NUMFACES = b'\x92\xbe\x00\x00'


def _uv_records(raw):
    """-> list of triangles, each 3 x (offset of the corner's first UV float, count of UV sets); raises ValueError on an unknown layout"""
    # (2026-12-13, mp_drive p8_nt4_hanging_light_01_on LOD1) the 4 tag bytes also occur inside vertex data: the face list is the hit that a
    # triangle record (0x562F) follows (or a count of 0)
    first = j = raw.find(NUMFACES)
    while j >= 0 and not (raw[j + 8:j + 10] == b'\x2f\x56' or raw[j + 4:j + 8] == b'\0\0\0\0'):
        j = raw.find(NUMFACES, j + 1)
    if j < 0:
        if first >= 0:          # the marker is there, but no face list of a known layout follows it: said, never taken as "no faces"
            raise ValueError('no face list of a known layout (the face marker first at byte %d)' % first)
        return []
    nf = struct.unpack_from('<I', raw, j + 4)[0]
    j += 8
    tris = []
    for t in range(nf):
        if raw[j:j + 2] != b'\x2f\x56':
            raise ValueError('face %d: unknown face tag %s at byte %d' % (t, raw[j:j + 2].hex(), j))
        j += 4
        tri = []
        for _c in range(3):
            tg = raw[j:j + 2]
            if tg == b'\x03\x8f':
                j += 4
            elif tg == b'\x97\xb0':
                j += 8
            else:
                raise ValueError('face %d: unknown corner tag %s at byte %d' % (t, tg.hex(), j))
            if raw[j:j + 2] != b'\xec\x89':
                raise ValueError('face %d: no normal at byte %d' % (t, j))
            j += 8
            if raw[j:j + 2] != b'\xd8\x6d':
                raise ValueError('face %d: no colour at byte %d' % (t, j))
            j += 8
            if raw[j:j + 2] != b'\xd4\x1a':
                raise ValueError('face %d: no UV at byte %d' % (t, j))
            n = struct.unpack_from('<H', raw, j + 2)[0]
            tri.append((j + 4, n))
            j += 4 + 8 * n
        tris.append(tri)
    return tris


def repair(raw):
    """-> (repaired bytes, corners repaired). Raw is an UNCOMPRESSED XMODEL_BIN.
    (2026-12-16, the user: Amsterdam's export sat 20+ minutes on one silent line) the common face layout (one UV set, short vertex tags: what our
    converter writes) is checked in ONE read of all its corners; only the triangles with a broken corner go through the same per-triangle
    arithmetic as before, so the result is byte for byte the same (tests/check_uv_repair_fast_20261216.py). Other layouts: the face-by-face walk."""
    j = _face_list(raw)
    fast = _fast_faces(raw, j) if j >= 0 else None
    if fast is not None:
        offs = fast[0]
        if not len(offs):
            return raw, 0
        buf = np.frombuffer(raw, np.uint8)
        uv = buf[offs[:, :, None] + np.arange(8)[None, None, :]].copy().view('<f4').reshape(len(offs), 3, 2)
        good_c = np.isfinite(uv).all(-1)          # (faces, 3): this corner's UV is a number
        bad = np.nonzero(~good_c.all(1))[0]
        if not len(bad):
            return raw, 0
        out, fixed = bytearray(raw), 0
        for t in bad:          # the same arithmetic as the face-by-face loop below
            good = [uv[t, c] for c in range(3) if good_c[t, c]]
            fill = np.mean(good, axis=0) if good else np.zeros(2)
            for c in range(3):
                if not good_c[t, c]:
                    struct.pack_into('<2f', out, int(offs[t, c]), float(fill[0]), float(fill[1]))
                    fixed += 1
        return bytes(out), fixed
    tris = _uv_records(raw)
    if not tris:
        return raw, 0
    out, fixed = bytearray(raw), 0
    for tri in tris:
        n = min(c[1] for c in tri)
        for s in range(n):
            uvs = [np.frombuffer(raw, '<f4', 2, off + 8 * s) for off, _n in tri]
            good = [u for u in uvs if np.isfinite(u).all()]
            if len(good) == 3:
                continue
            fill = np.mean(good, axis=0) if good else np.zeros(2)
            for (off, _n), u in zip(tri, uvs):
                if not np.isfinite(u).all():
                    struct.pack_into('<2f', out, off + 8 * s, float(fill[0]), float(fill[1]))
                    fixed += 1
    return bytes(out), fixed


def repair_file(p, backup_dir=None):
    """repairs one XMODEL_BIN in place (a copy goes to backup_dir first when given) -> corners repaired (0: the file is not touched)"""
    from .material_conflicts import read_bin, write_bin
    p = Path(p)
    raw = read_bin(p)
    new, fixed = repair(raw)
    if fixed:
        if backup_dir:
            b = Path(backup_dir) / p.parent.name / p.name
            b.parent.mkdir(parents=True, exist_ok=True)
            if not b.exists():
                b.write_bytes(p.read_bytes())
        write_bin(p, new)
    return fixed


def _model_files(root):
    return [p for p in sorted(Path(root).rglob('*')) if p.is_file() and p.suffix.lower() == '.xmodel_bin']


class _Progress:
    """(2026-12-16, the user: "looks like it's stuck?") a line a minute while a pass over every model file runs"""
    def __init__(self, what, total, say, every=60.0):
        import time
        self.time, self.what, self.total, self.say, self.every = time.time, what, total, say, every
        self.t0 = self.last = self.time()

    def tick(self, i):
        now = self.time()
        if now - self.last >= self.every:
            self.last = now
            self.say('   %s: %d of %d model files (%.0f s)' % (self.what, i, self.total, now - self.t0))

    def secs(self):
        return self.time() - self.t0


def repair_tree(root, say=print, backup_dir=None):
    """every XMODEL_BIN under root -> {relative file: corners repaired}; files it cannot read are said"""
    root, done = Path(root), {}
    files = _model_files(root)
    say('UV check: %d model files, UVs that are not numbers first (they stop the linker), then the half-float move...' % len(files))
    pr = _Progress('UV check (not numbers)', len(files), say)
    for i, p in enumerate(files, 1):
        try:
            n = repair_file(p, backup_dir)
        except ValueError as e:
            say('   !! UV check: %s not read (%s)' % (p.relative_to(root), e))
            continue
        finally:
            pr.tick(i)
        if n:
            done[str(p.relative_to(root))] = n
            say('   UVs that were not numbers: %d corners repaired in %s' % (n, p.relative_to(root)))
    say('UV check: %d model files read in %.0f s; %d had UVs that were not numbers (repaired)' % (len(files), pr.secs(), len(done)))
    return done


# ---- (2026-12-13) HALF-FLOAT UVs. The user on Raid's terrace: tile lines jogged and the floor "distorting" in game, right in Radiant. Black Ops 3 keeps a
# MODEL's texture coordinates as 16-bit half floats (proof: Greyhound's own BO3 model reader, GameBlackOps3.cpp: HalfFloats::ToFloat(UVU / UVV));
# Radiant draws the model file's 32-bit floats. Cold War's world surfaces have 32-bit UVs far from 0 (Raid: 431,992 of 2,906,909 world triangles
# at 16 or more, t9_rai_ground_marble to 114, trims to 110,467 = past the half range): a half float steps 1/64 of a repeat at 16-32, 1/32 at 32-64,
# so each corner lands somewhere else and the pattern shears from triangle to triangle. Fix: every triangle with a UV of HALF_FROM or more is moved
# by a whole number of repeats toward 0 - pictures repeat, so it looks the same - in steps that are a multiple of the material's PERIOD (the
# smallest whole number P with P x every UV scale of its GDT entry whole: detail / reveal / Cold War detail colour layers do not slide). Triangles in
# one cell of CELL repeats get the same shift, so they keep their shared corners (Raid: +6.1% vertices, no piece past 65,000). Measured on Raid:
# 431,992 -> 4,853 triangles at 16 or more (single triangles spanning more than that: said).
HALF_FROM = 4.0
CELL = 2.0
SCALE_FIELD = re.compile(r'^(detailScale\d?[XY]|detailScale[XY]\d|revealScale[XY]|colorDetailScale[XY]|scale[XY])$')
_FACE = np.dtype([('tag', '<u2'), ('obj', 'u1'), ('mat', 'u1'),
                  ('c', [('vt', '<u2'), ('vi', '<u2'), ('nt', '<u2'), ('n', '<i2', 3), ('ct', '<u2'), ('cp', '<u2'), ('rgba', 'u1', 4),
                         ('ut', '<u2'), ('un', '<u2'), ('uv', '<f4', 2)], 3)])


def material_period(kv):
    """the smallest whole number of repeats a material's UVs can move without any of its layers sliding (None: no such number up to 128)"""
    sc = []
    for k, v in (kv or {}).items():
        if SCALE_FIELD.match(k) or ((kv.get('materialType') or '').startswith('cw_lit_extra') and k in ('cg00_x', 'cg00_y')):
            try:
                sc.append(float(v))
            except ValueError:
                pass
    for per in range(1, 129):
        if all(abs(per * x - round(per * x)) < 1e-3 for x in sc if x):
            return per
    return None


def _face_list(raw):
    """byte offset of the face list's NUMFACES marker (the hit a triangle record follows, or a count of 0); -1 when there is none"""
    j = raw.find(NUMFACES)
    while j >= 0 and not (raw[j + 8:j + 10] == b'\x2f\x56' or raw[j + 4:j + 8] == b'\0\0\0\0'):
        j = raw.find(NUMFACES, j + 1)
    return j


def _fast_faces(raw, j):
    """the face list at j read in one go when every face has the common fixed-size layout (short vertex tag, normal, colour, ONE UV set)
    -> (offsets (F, 3) of each corner's first UV float, material byte (F,)); None for any other layout"""
    nf = struct.unpack_from('<I', raw, j + 4)[0]
    j += 8
    if j + _FACE.itemsize * nf <= len(raw):
        a = np.frombuffer(raw, _FACE, nf, j)
        c = a['c']
        if ((a['tag'] == 0x562F).all() and (c['vt'] == 0x8F03).all() and (c['nt'] == 0x89EC).all() and (c['ct'] == 0x6DD8).all()
                and (c['ut'] == 0x1AD4).all() and (c['un'] == 1).all()):
            start = j + _FACE.itemsize * np.arange(nf, dtype=np.int64)
            return start[:, None] + 4 + 32 * np.arange(3)[None, :] + 24, a['mat'].astype(np.int64)
    return None


def _corner_uv_offsets(raw):
    """-> (offsets (F, 3) of each corner's first UV float, material byte (F,)) for faces with ONE UV set; None if the file has another layout"""
    j = _face_list(raw)
    if j < 0:
        return None
    fast = _fast_faces(raw, j)
    if fast is not None:
        return fast
    tris = _uv_records(raw)          # the general layout: one face at a time
    if any(n != 1 for tri in tris for _o, n in tri):
        return None
    j = raw.find(NUMFACES)
    while raw[j + 8:j + 10] != b'\x2f\x56':
        j = raw.find(NUMFACES, j + 1)
    mats, k = [], j + 8
    for tri in tris:
        mats.append(raw[k + 3])
        k = tri[2][0] + 8
    return np.array([[o for o, _n in tri] for tri in tris], np.int64), np.array(mats, np.int64)


def _material_names(raw):
    """{index: name} of an XMODEL_BIN's material records ('00 A7' + u16 index + name, 4-aligned), any record size; None if not found"""
    out = {}
    for m in re.finditer(rb'\x00\xa7(..)([\x20-\x7e]{1,255})\x00', raw, re.S):
        if m.start() % 4:
            continue
        k = struct.unpack('<H', m.group(1))[0]
        if k == len(out):
            out[k] = m.group(2).decode('latin1')
    return out or None


def recentre(raw, period_of):
    """-> (bytes, report). period_of(material name) -> whole number or None (that material's triangles are left, said in the report)."""
    rep = dict(triangles=0, moved=0, left_at_16=0, max_left=0.0, no_period={})
    co = _corner_uv_offsets(raw)
    names = _material_names(raw)
    if co is None or names is None:
        rep['refused'] = 'more than one UV set or an unknown face layout' if co is None else 'no material list found'
        return raw, rep
    offs, mats = co
    rep['triangles'] = len(offs)
    if not len(offs):
        return raw, rep
    buf = np.frombuffer(raw, np.uint8)
    idx = offs[:, :, None] + np.arange(8)[None, None, :]
    uv = buf[idx].copy().view('<f4').reshape(len(offs), 3, 2).astype(np.float64)
    big = np.abs(uv).reshape(len(offs), -1).max(1)
    want = np.isfinite(big) & (big >= HALF_FROM)
    if not want.any():
        return raw, rep
    shift = np.zeros((len(offs), 2))
    for m in np.unique(mats[want]):
        sel = want & (mats == m)
        per = period_of(names.get(int(m), ''))
        if per is None:
            rep['no_period'][names.get(int(m), str(m))] = int(sel.sum())
            continue
        c = per * max(1, math.ceil(CELL / per))
        shift[sel] = c * np.round(uv[sel].mean(1) / c)
    moved = np.abs(shift).max(1) > 0
    if not moved.any():
        return raw, rep
    new = (uv - shift[:, None, :]).astype('<f4')
    out = np.frombuffer(bytearray(raw), np.uint8).copy()
    out[idx[moved].reshape(-1)] = new[moved].view(np.uint8).reshape(-1)
    left = np.abs(new.astype(np.float64)).reshape(len(offs), -1).max(1)
    rep.update(moved=int(moved.sum()), left_at_16=int((np.isfinite(left) & (left >= 16)).sum()), max_left=float(np.nanmax(left)) if len(left) else 0.0)
    return out.tobytes(), rep


def _period_lookup(entries):
    """material name -> its period (material_period of its GDT entry; no entry: a material without layers here, period 1), cached"""
    cache = {}

    def period_of(n):
        if n.lower() not in cache:
            e = entries.get(('material', n.lower()))
            cache[n.lower()] = material_period(e[1]) if e else 1
        return cache[n.lower()]
    return period_of


def _say_precision(say, tot, n_files, secs):
    say('UV precision (BO3 keeps model UVs as half floats): %d triangles moved to whole repeats near 0 in %d model files; %d triangles still span '
        '16 or more repeats (one triangle that big cannot be moved closer) (%d files read in %.0f s)' % (
            tot['moved'], tot['files'], tot['left_at_16'], n_files, secs))
    if tot['other_layout']:
        say('   !! UV precision: %d model files NOT checked (more than one UV set or another face layout), e.g. %s' % (
            len(tot['other_layout']), ', '.join(tot['other_layout'][:3])))
    for k, n in sorted(tot['no_period'].items()):
        say('   !! UV precision: %s (%d triangles) NOT moved: no whole-repeat step keeps its layers in place' % (k, n))


def _count_precision(tot, rel, rep):
    if rep.get('refused'):          # skinned / animated models (siege) have another face layout; said once at the end
        tot['other_layout'].append(rel)
    for k, n in rep['no_period'].items():
        tot['no_period'][k] = tot['no_period'].get(k, 0) + n


def recentre_tree(root, entries, say=print, backup_dir=None):
    """every XMODEL_BIN under root (a package's or the game's model_export/cold_war/<map>) -> {relative file: report of the changed ones}.
    entries: {(kind, name lower): (name, fields, gdt)} (colour_sets.gdt_entries) for the materials' periods."""
    from .material_conflicts import read_bin, write_bin
    period_of = _period_lookup(entries)
    root, done = Path(root), {}
    tot = dict(files=0, moved=0, left_at_16=0, no_period={}, other_layout=[])
    files = _model_files(root)
    pr = _Progress('UV precision (half floats)', len(files), say)
    for i, p in enumerate(files, 1):
        pr.tick(i)
        try:
            raw = read_bin(p)
            new, rep = recentre(raw, period_of)
        except ValueError as e:
            say('   !! UV precision: %s not read (%s)' % (p.relative_to(root), e))
            continue
        _count_precision(tot, str(p.relative_to(root)), rep)
        if new is raw:
            continue
        if backup_dir:
            b = Path(backup_dir) / p.relative_to(root)
            b.parent.mkdir(parents=True, exist_ok=True)
            if not b.exists():
                b.write_bytes(p.read_bytes())
        write_bin(p, new)
        if read_bin(p) != new:
            raise RuntimeError('UV precision: %s did not read back as written' % p)
        done[str(p.relative_to(root))] = rep
        tot['files'] += 1; tot['moved'] += rep['moved']; tot['left_at_16'] += rep['left_at_16']
    _say_precision(say, tot, len(files), pr.secs())
    return done


def check_tree(root, entries, say=print, backup_dir=None, precision_backup_dir=None):
    """(2026-12-16, the user: "yes" to one read; Takedown spent 9.6 + 7.5 minutes reading its 19,273 model files twice, 56% of it the disk and 31%
    the LZ4 unpacking) repair_tree and recentre_tree in ONE pass: each model file is read and unpacked once, its UVs that are not numbers
    repaired, then the half-float move, and it is written once (when either changed it). The result is byte for byte that of repair_tree then
    recentre_tree (research/uv_check_speed_20261216/compare_one_read.py, tests/check_uv_one_read_20261216.py); the same lines are said.
    backup_dir: originals of the files with UVs that were not numbers (as repair_tree); precision_backup_dir: the files as they were before the
    move (as recentre_tree). -> (repaired {relative file: corners}, moved {relative file: report})"""
    from .material_conflicts import read_bin, write_bin
    period_of = _period_lookup(entries)
    root, fixed, done = Path(root), {}, {}
    tot = dict(files=0, moved=0, left_at_16=0, no_period={}, other_layout=[])
    files = _model_files(root)
    say('UV check: %d model files, each read once: UVs that are not numbers (they stop the linker), then the half-float move...' % len(files))
    pr = _Progress('UV check + precision', len(files), say)
    for i, p in enumerate(files, 1):
        pr.tick(i)
        rel = p.relative_to(root)
        try:
            raw = read_bin(p)
        except ValueError as e:
            say('   !! UV check: %s not read (%s)' % (rel, e))
            continue
        try:
            first, n = repair(raw)
        except ValueError as e:          # as repair_tree: said, the file left as it is for that check; the move still looks at it
            say('   !! UV check: %s not read (%s)' % (rel, e))
            first, n = raw, 0
        if n:
            fixed[str(rel)] = n
            say('   UVs that were not numbers: %d corners repaired in %s' % (n, rel))
        else:
            first = raw
        try:
            new, rep = recentre(first, period_of)
        except ValueError as e:
            say('   !! UV precision: %s not read (%s)' % (rel, e))
            new, rep = first, None
        if rep is not None:
            _count_precision(tot, str(rel), rep)
        moved = new is not first
        if not (n or moved):
            continue
        if n and backup_dir:
            b = Path(backup_dir) / p.parent.name / p.name
            b.parent.mkdir(parents=True, exist_ok=True)
            if not b.exists():
                b.write_bytes(p.read_bytes())
        if moved and precision_backup_dir:
            b = Path(precision_backup_dir) / rel
            b.parent.mkdir(parents=True, exist_ok=True)
            if not b.exists():
                if n:
                    write_bin(b, first)          # the file as repair_tree would have left it
                else:
                    b.write_bytes(p.read_bytes())
        write_bin(p, new)
        if moved:
            if read_bin(p) != new:
                raise RuntimeError('UV precision: %s did not read back as written' % p)
            done[str(rel)] = rep
            tot['files'] += 1; tot['moved'] += rep['moved']; tot['left_at_16'] += rep['left_at_16']
    secs = pr.secs()
    say('UV check: %d model files read in %.0f s; %d had UVs that were not numbers (repaired)' % (len(files), secs, len(fixed)))
    _say_precision(say, tot, len(files), secs)
    return fixed, done
