"""Ropes and wires in the viewer (2026-12-06): each Cold War rope as a thin tube along its hanging curve.

Where the end points come from: the map's zone (the Cold War to BO3 plug-in's cwbo3\\ropes.py decodes the zone's 488-byte rope records and
writes source/ropes.json into this cache; when that file is missing this step asks that plug-in, if it is installed beside this one and the
map's zone is prepared for offline use). Each rope becomes a model 'cw_rope_<entity index>' placed once (an entity row), so it can be
picked and copied like any model.
"""
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np

from .common import ROOT


def catenary(a, b, length, n=24):
    """the same curve as cwbo3\\ropes.catenary (a rope of `length` hanging between a and b; straight when not longer than the span)"""
    ax, ay, az = a
    bx, by, bz = b
    dx, dy, dz = bx - ax, by - ay, bz - az
    h = math.hypot(dx, dy)
    span = math.sqrt(h * h + dz * dz)
    if length <= span * 1.0005 or h < 1e-3:
        return [(ax + dx * t, ay + dy * t, az + dz * t) for t in (i / (n - 1) for i in range(n))]
    target = math.sqrt(max(length * length - dz * dz, 1e-9))
    lo, hi = 1e-3, 1e7
    for _ in range(200):
        k = math.sqrt(lo * hi)
        if 2 * k * math.sinh(min(h / (2 * k), 700)) > target:
            lo = k
        else:
            hi = k
    k = math.sqrt(lo * hi)
    x0 = h / 2 - k * math.asinh(dz / (2 * k * math.sinh(h / (2 * k))))
    c0 = -k * math.cosh(-x0 / k)
    pts = []
    for i in range(n):
        x = h * i / (n - 1)
        pts.append((ax + dx * x / h, ay + dy * x / h, az + k * math.cosh((x - x0) / k) + c0))
    return pts


def tube(points, radius, sides=4):
    P = np.array(points, float)
    n = len(P)
    pos, idx = [], []
    for i in range(n):
        t = P[min(i + 1, n - 1)] - P[max(i - 1, 0)]
        t /= max(np.linalg.norm(t), 1e-9)
        up = np.array([0, 0, 1.0]) if abs(t[2]) < 0.9 else np.array([1.0, 0, 0])
        u = np.cross(t, up)
        u /= max(np.linalg.norm(u), 1e-9)
        v = np.cross(t, u)
        for s in range(sides):
            ang = 2 * math.pi * s / sides
            pos.append(P[i] + radius * (math.cos(ang) * u + math.sin(ang) * v))
    for i in range(n - 1):
        for s in range(sides):
            a, b = i * sides + s, i * sides + (s + 1) % sides
            c, d = a + sides, b + sides
            idx += [a, b, c, b, d, c]
    return np.array(pos, '<f4'), np.array(idx, '<u4')


def _decode_with_plugin(c):
    """source/ropes.json made by the Cold War to BO3 plug-in (found by its id: siblings.py), when it is installed and the zone is prepared"""
    from .siblings import plugin_dir, missing_line
    other = plugin_dir('cold-war-bo3-materials')
    if other is None or not (other / 'cwbo3' / 'ropes.py').is_file():
        return missing_line('cold-war-bo3-materials', 'ropes (it decodes rope end points from the zone)')[3:]
    if str(other) not in sys.path:
        sys.path.append(str(other))          # after the Map Kit's own folders
    from cwbo3 import gamepictures, ropes, vehicles          # noqa: E402
    zname, why = vehicles.zone_for(c.dir)
    probe = gamepictures.probe_folder()
    zone = probe / ('zone_%s.patched.zone' % zname) if zname and probe else None
    if zone is None or not zone.is_file():
        return 'the map\'s zone is not prepared for offline use (%s)' % (why or 'no zone')
    ropes.write_cache(c.dir, zone, lambda s: None)
    return None


def run(ctx):
    c = ctx.cache
    f = c.source / 'ropes.json'
    if not (c.source / 'entities' / 'entitylist' / 'class_rope.json').is_file():
        return dict(ropes=0, note='no ropes on this map')
    if not f.is_file():
        why = _decode_with_plugin(c)
        if why:
            ctx.log('!! ropes NOT shown: ' + why)
            return dict(ropes=0, ropes_not_shown=why)
    d = json.loads(f.read_text(encoding='utf8'))
    inst = json.loads((c.source / 'instances.json').read_text(encoding='utf8'))
    cat = json.loads((c.source / 'catalog.json').read_text(encoding='utf8'))
    names, rows = inst['names'], inst['rows']
    keep = {i for i, n in enumerate(names) if not n.startswith('cw_rope_')}
    for kind in list(rows):
        rows[kind] = [r for r in rows[kind] if r[0] in keep]          # this step's own rows are made again, never twice
    meshes = c.viewer / 'meshes'
    meshes.mkdir(parents=True, exist_ok=True)
    made = 0
    for r in d.get('ropes', []):
        w = float((r.get('keys') or {}).get('width') or 1)
        pts = catenary(r['start'], r['end'], float(r['length']))
        pos, idx = tube(pts, max(w, 0.5) * 0.5)
        n = 'cw_rope_%s' % r['index']
        with open(meshes / (n + '.bin'), 'wb') as fp:
            fp.write(struct.pack('<4sII', b'PWG1', len(pos), idx.size))
            fp.write(pos.tobytes())
            fp.write(idx.tobytes())
        cat[n] = dict(lods=[dict(tris=int(idx.size // 3), verts=int(len(pos)), surfaces=1, mats=['rope'], lod=0)],
                      bmin=[float(x) for x in pos.min(0)], bmax=[float(x) for x in pos.max(0)], rope=r)
        if n not in names:
            names.append(n)
        rows.setdefault('entity', []).append([names.index(n), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, -1, 0])
        made += 1
    (c.source / 'instances.json').write_text(json.dumps(inst), encoding='utf8')
    (c.source / 'catalog.json').write_text(json.dumps(cat), encoding='utf8')
    lost = d.get('not_found') or []
    for x in lost:
        ctx.log('!! rope not shown: ' + x)
    return dict(ropes=made, ropes_not_found=len(lost))
