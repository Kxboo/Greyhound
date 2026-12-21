"""Greyhound CAST models -> XMODEL_EXPORT text, so a model export in the format Greyhound writes by default goes into Black Ops 3 too.

    <model>.cast or <model>_LOD<n>.cast   ->   <model>_LOD<n>.xmodel_export   (rigid: one bone, tag_origin; the mesh is in its bind pose)

CAST positions are centimetres, BO3 model files are inches (x / 2.54). Faces keep Greyhound's order reversed, as its own XMODEL writer does.
Bones are not carried: Radiant asserts on a bone list whose parent comes after the child, which Cold War skeletons have, and map props are
static. The material names are the ones in the CAST file; models.py rewrites them to the names the material GDT uses.
"""
import math
import os
import re
import struct

import numpy as np

TYPES = {b'b': (np.uint8, 1), b'h': (np.uint16, 1), b'i': (np.uint32, 1), b'l': (np.uint64, 1), b'f': (np.float32, 1), b'd': (np.float64, 1),
         b'2v': (np.float32, 2), b'3v': (np.float32, 3), b'4v': (np.float32, 4)}
NAME = re.compile(r'^(?P<name>.+?)(?:_LOD(?P<n>\d+))?\.cast$', re.I)
RIGID = ['NUMBONES 1', 'BONE 0 -1 "tag_origin"', '', 'BONE 0', 'OFFSET 0.000000, 0.000000, 0.000000', 'SCALE 1.000000, 1.000000, 1.000000',
         'X 1.000000, 0.000000, 0.000000', 'Y 0.000000, 1.000000, 0.000000', 'Z 0.000000, 0.000000, 1.000000', '']
MATERIAL_TAIL = ['COLOR 0.000000 0.000000 0.000000 1.000000', 'TRANSPARENCY 0.000000 0.000000 0.000000 1.000000', 'AMBIENTCOLOR 0.000000 0.000000 0.000000 1.000000',
                 'INCANDESCENCE 0.000000 0.000000 0.000000 1.000000', 'COEFFS 0.800000 0.000000', 'GLOW 0.000000 0', 'REFRACTIVE 6 1.000000',
                 'SPECULARCOLOR -1.000000 -1.000000 -1.000000 1.000000', 'REFLECTIVECOLOR -1.000000 -1.000000 -1.000000 1.000000', 'REFLECTIVE -1 -1.000000',
                 'BLINN -1.000000 -1.000000', 'PHONG -1.000000', '']


class Node:
    def __init__(self, ident, hash_, props, children):
        self.ident, self.hash, self.props, self.children = ident, hash_, props, children

    def arr(self, n):
        k, c, r = self.props[n]
        d, w = TYPES[k]
        v = np.frombuffer(r, d)
        return v.reshape(c, w) if w > 1 else v

    def text(self, n):
        return self.props[n][2].rstrip(b'\0').decode('utf8', 'replace')

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


def read(data):
    """the nodes of a CAST file, flat"""
    magic, _ver, count, _flags = struct.unpack_from('<4sIII', data)
    if magic != b'cast':
        raise ValueError('not a CAST file')

    def node(off):
        ident, size, h, pc, cc = struct.unpack_from('<4sIQII', data, off)
        end = off + size
        off += 24
        props = {}
        for _ in range(pc):
            kind, ns, n = struct.unpack_from('<2sHI', data, off)
            kind = kind.rstrip(b'\0')
            off += 8
            name = data[off:off + ns].decode()
            off += ns
            if kind == b's':
                stop = data.find(b'\0', off, end) + 1
            else:
                d, w = TYPES[kind]
                stop = off + n * w * np.dtype(d).itemsize
            props[name] = (kind, n, data[off:stop])
            off = stop
        ch = []
        for _ in range(cc):
            c, off = node(off)
            ch.append(c)
        return Node(ident, h, props, ch), end

    out, off = [], 16
    for _ in range(count):
        n, off = node(off)
        out += list(n.walk())
    return out


def to_export(path):
    """-> (XMODEL_EXPORT text, material names, faces, (mins, maxs)) or None when the file has no geometry"""
    nodes = read(open(path, 'rb').read())
    names = {n.hash: n.text('n') for n in nodes if n.ident == b'matl' and 'n' in n.props}
    meshes = [n for n in nodes if n.ident == b'mesh' and 'vp' in n.props and 'f' in n.props]
    if not meshes or not sum(len(n.arr('vp')) for n in meshes):
        return None
    out = ['// Greyhound CAST model, converted by the Cold War to BO3 plugin', 'MODEL', 'VERSION 6', '', *RIGID]
    verts, tris, mats = [], [], []
    for s, n in enumerate(meshes):
        vp = n.arr('vp').astype(np.float64) / 2.54
        vn = n.arr('vn').astype(np.float64) if 'vn' in n.props else np.tile([0.0, 0.0, 1.0], (len(vp), 1))
        ln = np.sqrt((vn * vn).sum(axis=1, keepdims=True))
        vn = vn / np.where(ln > 0, ln, 1.0)
        uv = n.arr('u0').astype(np.float64) if 'u0' in n.props else np.zeros((len(vp), 2))
        vc = (n.arr('vc').astype('<u4').view(np.uint8).reshape(-1, 4) if 'vc' in n.props else np.full((len(vp), 4), 255, np.uint8)) / 255.0
        material = names.get(int(n.arr('m')[0]), 'default') if 'm' in n.props else 'default'
        if material not in mats:
            mats.append(material)
        first = len(verts)
        verts += [np.concatenate([vp[i], vn[i], vc[i], uv[i]]) for i in range(len(vp))]
        for a, b, c in n.arr('f').astype(np.int64).reshape(-1, 3):
            tris.append((s, mats.index(material), first + int(a), first + int(c), first + int(b)))
    big = len(verts) > 0xFFFF
    vt = 'VERT32' if big else 'VERT'
    out.append(('NUMVERTS32 %d' if big else 'NUMVERTS %d') % len(verts))
    for i, v in enumerate(verts):
        out += ['%s %d' % (vt, i), 'OFFSET %f, %f, %f' % (v[0], v[1], v[2]), 'BONES 1', 'BONE 0 1.000000', '']
    out.append('NUMFACES %d' % len(tris))
    for obj, mat, a, b, c in tris:
        out.append('TRI %d %d 0 0' % (obj, mat))
        for i in (a, b, c):
            v = verts[i]
            out += ['%s %d' % (vt, i), 'NORMAL %f %f %f' % (v[3], v[4], v[5]), 'COLOR %f %f %f %f' % (v[6], v[7], v[8], v[9]), 'UV 1 %f %f' % (v[10], v[11])]
    out += ['', 'NUMOBJECTS %d' % len(meshes)] + ['OBJECT %d "surf_%d"' % (s, s) for s in range(len(meshes))] + ['', 'NUMMATERIALS %d' % len(mats)]
    for i, mat in enumerate(mats):
        out += ['MATERIAL %d "%s" "Lambert" "color"' % (i, mat)] + MATERIAL_TAIL
    p = np.array([v[:3] for v in verts])
    return '\n'.join(out) + '\n', mats, len(tris), (p.min(axis=0).tolist(), p.max(axis=0).tolist())


def convert(folders, tmp, have=()):
    """Every CAST model under the folders that has no XMODEL file of its own -> <tmp>/<model>/<model>_LOD<n>.xmodel_export.
    have: (directory, model name) pairs that already have XMODEL levels. -> {model name: (mins, maxs)} and the list of files left out"""
    bounds, left = {}, []
    taken = {(os.path.normcase(d), n.lower()) for d, n in have}
    for r in folders:
        for d, dirs, fs in os.walk(r):
            dirs[:] = [x for x in dirs if x not in ('_images', '_mat_info')]
            for f in sorted(fs):
                m = NAME.match(f)
                if not m or (os.path.normcase(d), m['name'].lower()) in taken:
                    continue
                try:
                    res = to_export(os.path.join(d, f))
                except (ValueError, struct.error, KeyError) as e:
                    left.append((os.path.join(d, f), 'not readable: %s' % e))
                    continue
                if res is None:
                    left.append((os.path.join(d, f), 'no geometry in the file (the game had not loaded the mesh)'))
                    continue
                text, _mats, _faces, bb = res
                dst = os.path.join(tmp, m['name'])
                os.makedirs(dst, exist_ok=True)
                with open(os.path.join(dst, '%s_LOD%d.xmodel_export' % (m['name'], int(m['n'] or 0))), 'w', encoding='utf8', newline='\n') as g:
                    g.write(text)
                if not int(m['n'] or 0) or m['name'] not in bounds:
                    bounds[m['name']] = bb
    return bounds, left


def export_bounds(path):
    """(mins, maxs) of an XMODEL_EXPORT, from its OFFSET lines; None when there are none"""
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    with open(path, encoding='utf8', errors='replace') as f:
        for ln in f:
            if ln.startswith('OFFSET'):
                try:
                    v = [float(x) for x in ln[6:].replace(',', ' ').split()[:3]]
                except ValueError:
                    continue
                lo = [min(a, b) for a, b in zip(lo, v)]
                hi = [max(a, b) for a, b in zip(hi, v)]
            elif ln.startswith('NUMFACES'):
                break
    return (lo, hi) if lo[0] != math.inf else None
