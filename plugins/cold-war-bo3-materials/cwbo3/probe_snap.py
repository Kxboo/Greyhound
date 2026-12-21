r"""Probe boxes stop at the room's inner surfaces (2026-12-08). A FAILED TEST, kept for the record; used by nothing.
On KGB it made the probes WORSE (the user: ceilings were no longer probed: a face moved onto the ceiling puts the ceiling on the box's edge).
Reverted 1:02 pm with the two settings tests after it; see research\probe_snap_20261208\README.md and REVIEW - Sky and lighting.md.


The user on KGB: light leaking from the ceiling was a probe, not a light. A Black Ops 3 reflection probe does two jobs (docs_modtools\Probe\
Reflection_Probes.pdf): the reflection cube AND the diffuse GI bounce grid laid inside its box ("GI bounce is calculated for every point within
a regular grid inside the probe bounds"). Cold War draws its boxes out to the far side of the slab: KGB probe 26 reaches z 148 (the ceiling
slab's top) while its room's ceiling is at z 136 (the map's collision); its 5 neighbours the same. In Black Ops 3 the grid's top layer then
sits inside the slab and takes light from the wrong side. Black Ops 3's own way is to snap the box to the room's surfaces (ALT+click).

The rule, deliberately SUBTLE (the user: "should be subtle to fix these edge cases"): a box face of a PROBE (never a child box: Cold War's
connectors through doorways and walls) moves only when, between the capture point and that face, ONE FLAT surface covers most of the face (COVERAGE) and the face overshoots it by at most MAX_GAP (a slab / wall thickness) and the box keeps 80% of its size
on that axis. The face then goes onto that surface. Everything else stays as Cold War drew it. Subtract children with a negative size (the origin outside the box)
are written centred on their box: the same box, positive sizes.

    report = snap_prefab(prefab_in, prefab_out, collision_npz, say)        axis-aligned boxes (no 'angles'); turned ones are left and counted
"""
import re
from pathlib import Path

import numpy as np

MAX_GAP = 24.0          # units: the most a face may overshoot the surface (Cold War's slabs / walls are 8-16 thick on KGB)
MIN_GAP = 1.0           # units: less than this is not worth a change
COVERAGE = 0.75         # of the face's sample rays that must stop at the surface
FLAT = 4.0              # units: p10 .. p90 of those stops (one flat surface, not beams or furniture)
SAMPLES = 7             # rays per side of a face (7 x 7), inset 10% from its edges
KEEP = 0.8              # a box keeps at least this much of its size along the axis a face moves on
_ENTITY = re.compile(r'(?m)^// entity \d+\s*$')
_KV = re.compile(r'^"([^"]+)" "([^"]*)"\s*$', re.M)


def _vec(s):
    return [float(x) for x in s.split()[:3]]


def _fmt(v):
    return ' '.join(('%.3f' % x).rstrip('0').rstrip('.') for x in v)


class Collision:
    """the map's world collision (the collision package npz: vertices, triangles); rays along world axes"""

    def __init__(self, npz):
        z = np.load(str(npz))
        self.V = z['vertices'].astype(np.float64)
        self.T = z['triangles'].astype(np.int64)
        A, B, C = self.V[self.T[:, 0]], self.V[self.T[:, 1]], self.V[self.T[:, 2]]
        self.lo = np.minimum(np.minimum(A, B), C)
        self.hi = np.maximum(np.maximum(A, B), C)

    def near(self, lo, hi):
        """the triangles whose bounds touch the box lo..hi -> (A, B, C)"""
        m = np.all(self.hi >= np.asarray(lo), 1) & np.all(self.lo <= np.asarray(hi), 1)
        t = self.T[m]
        return self.V[t[:, 0]], self.V[t[:, 1]], self.V[t[:, 2]]

    @staticmethod
    def first_hits(tri, starts, axis, sign, limit):
        """rays from starts along +/- world axis -> distance to the first triangle within limit (inf where none)"""
        A, B, C = tri
        out = np.full(len(starts), np.inf)
        if not len(A):
            return out
        u_ax, v_ax = [k for k in range(3) if k != axis]
        e0, e1 = B - A, C - A
        den = e0[:, u_ax] * e1[:, v_ax] - e0[:, v_ax] * e1[:, u_ax]
        ok = np.abs(den) > 1e-9
        A, e0, e1, den = A[ok], e0[ok], e1[ok], den[ok]
        for i, s in enumerate(starts):
            wu, wv = s[u_ax] - A[:, u_ax], s[v_ax] - A[:, v_ax]
            a = (wu * e1[:, v_ax] - wv * e1[:, u_ax]) / den
            b = (e0[:, u_ax] * wv - e0[:, v_ax] * wu) / den
            inside = (a >= -1e-6) & (b >= -1e-6) & (a + b <= 1 + 1e-6)
            if not inside.any():
                continue
            h = A[inside, axis] + a[inside] * e0[inside, axis] + b[inside] * e1[inside, axis]
            d = (h - s[axis]) * sign
            d = d[(d > 1e-3) & (d <= limit)]
            if d.size:
                out[i] = d.min()
        return out


def snap_box(col, origin, size_min, size_max, start=None, linked=()):
    """one axis-aligned box -> (new size_min, new size_max, [face changes]). start: where the rays begin (the capture point; default the
    box centre); a face is tried only when start lies inside the box on that axis. linked: [(lo, hi)] of the probe's own child boxes: a face one
    of them crosses (it carries on past the face) is where the probe joins its connector (a doorway) and is never moved"""
    o = np.asarray(origin, float)
    smin, smax = np.asarray(size_min, float).copy(), np.asarray(size_max, float).copy()
    lo, hi = o - smin, o + smax
    s0 = np.asarray(start if start is not None else (lo + hi) / 2, float)
    tri = col.near(lo - 1, hi + 1)
    changes = []
    for axis in range(3):
        if not (lo[axis] < s0[axis] < hi[axis]):
            continue
        u_ax, v_ax = [k for k in range(3) if k != axis]
        f = np.linspace(0.1, 0.9, SAMPLES)
        U, Vv = np.meshgrid(lo[u_ax] + f * (hi[u_ax] - lo[u_ax]), lo[v_ax] + f * (hi[v_ax] - lo[v_ax]))
        for sign in (1, -1):
            face = hi[axis] if sign > 0 else lo[axis]
            if any(clo[axis] < face - 1 and chi[axis] > face + 1 and clo[u_ax] < hi[u_ax] and chi[u_ax] > lo[u_ax] and clo[v_ax] < hi[v_ax] and chi[v_ax] > lo[v_ax]
                   for clo, chi in linked):
                continue
            reach = (face - s0[axis]) * sign
            starts = np.zeros((U.size, 3))
            starts[:, axis] = s0[axis]
            starts[:, u_ax], starts[:, v_ax] = U.ravel(), Vv.ravel()
            d = col.first_hits(tri, starts, axis, sign, reach)
            got = d[np.isfinite(d)]
            cov = got.size / d.size
            if cov < COVERAGE:
                continue
            p10, p90 = np.percentile(got, [10, 90])
            if p90 - p10 > FLAT:
                continue
            gap = reach - p90          # how far the face lies past the surface
            if not (MIN_GAP <= gap <= MAX_GAP) or (hi[axis] - lo[axis] - gap) < KEEP * (hi[axis] - lo[axis]):
                continue
            new_face = s0[axis] + sign * p90
            if sign > 0:
                smax[axis] = new_face - o[axis]
            else:
                smin[axis] = o[axis] - new_face
            changes.append(dict(face=('+' if sign > 0 else '-') + 'xyz'[axis], old=round(float(face), 2), new=round(float(new_face), 2),
                                gap=round(float(gap), 2), coverage=round(cov, 2)))
            hi, lo = o + smax, o - smin
    return smin, smax, changes


def snap_prefab(prefab_in, prefab_out, npz, say=print):
    """the probe prefab with its boxes snapped (see the module text) -> report dict. prefab_out may be prefab_in."""
    text = Path(prefab_in).read_text(encoding='utf8')
    nl = '\r\n' if '\r\n' in text[:2000] else '\n'
    col = Collision(npz)
    parts = _ENTITY.split(text)
    heads = _ENTITY.findall(text)
    rep = dict(probes=0, faces_moved=0, recentred=0, turned_left=0, changes=[])
    kids = {}          # targetname of a probe -> its child boxes [(lo, hi)]
    for body in parts[1:]:
        kv = dict(_KV.findall(body))
        if kv.get('classname') == 'reflection_probe' and kv.get('target') and kv.get('subtract') != '1' and 'size_min' in kv:
            o, a, b = np.array(_vec(kv['origin'])), np.array(_vec(kv['size_min'])), np.array(_vec(kv['size_max']))
            kids.setdefault(kv['target'], []).append((np.minimum(o - a, o + b), np.maximum(o - a, o + b)))
    out = [parts[0]]
    for head, body in zip(heads, parts[1:]):
        kv = dict(_KV.findall(body))
        if kv.get('classname') == 'reflection_probe' and 'size_min' in kv and 'size_max' in kv:
            rep['probes'] += 1
            if kv.get('angles') and any(abs(float(x)) > 1e-4 for x in kv['angles'].split()):
                rep['turned_left'] += 1
            elif any(k.startswith('facePlane') for k in kv) or kv.get('box') == '0':
                pass          # face shapes: their planes would have to move too; left
            else:
                o, smin, smax = _vec(kv['origin']), _vec(kv['size_min']), _vec(kv['size_max'])
                new = dict()
                if kv.get('subtract') == '1':
                    if min(smin + smax) < 0:          # the same box, centred: positive sizes
                        lo = [a - b for a, b in zip(o, smin)]
                        hi = [a + b for a, b in zip(o, smax)]
                        c = [(a + b) / 2 for a, b in zip(lo, hi)]
                        half = [(b - a) / 2 for a, b in zip(lo, hi)]
                        new = dict(origin=_fmt(c), size_min=_fmt(half), size_max=_fmt(half))
                        rep['recentred'] += 1
                        rep['changes'].append(dict(probe=kv.get('cw_probe_index'), recentred=True, origin=(kv['origin'], new['origin'])))
                elif kv.get('target') is not None:
                    rep['children_left'] = rep.get('children_left', 0) + 1          # child boxes are Cold War's connectors through doorways / walls: left
                else:
                    nmin, nmax, ch = snap_box(col, o, smin, smax, o, kids.get(kv.get('targetname'), ()))          # a probe: the rays start at its capture point
                    if ch:
                        new = dict(size_min=_fmt(nmin), size_max=_fmt(nmax))
                        rep['faces_moved'] += len(ch)
                        rep['changes'].append(dict(probe=kv.get('cw_probe_index'), faces=ch))
                for k, v in new.items():
                    body = re.sub(r'(?m)^"%s" "[^"]*"' % re.escape(k), '"%s" "%s"' % (k, v), body, count=1)
        out.append(head + body)
    Path(prefab_out).write_text(''.join(out), encoding='utf8', newline='')
    if nl == '\r\n':
        pass          # the parts keep their own line ends (split / join changes none)
    say('probe snap: %d probes, %d faces moved onto the room surface (gap 1..%g, coverage >= %g), %d subtract boxes centred, %d turned boxes left' % (
        rep['probes'], rep['faces_moved'], MAX_GAP, COVERAGE, rep['recentred'], rep['turned_left']))
    return rep
