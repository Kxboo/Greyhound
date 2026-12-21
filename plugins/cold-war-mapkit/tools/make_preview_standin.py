"""TEST TOOL. Makes a material-preview file (GHPREV1, the format `Greyhound.exe assets preview --out` writes) from a model that was already
exported (its XMODEL_EXPORT text and the PNG colour pictures beside it), so the viewer's "Show materials" can be tried without the game.

    python tools/make_preview_standin.py <exported model folder> <out file> [--max-texture 512]

The file says "standIn": true in its metadata, and the viewer shows that. Needs PIL and numpy (Greyhound's bundled Python has both).
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def read_export(path):
    """-> (positions [n,3], corners [(vert, normal, colour, uv)] three per face, material index per face, material names)"""
    pos, corners, face_mat, mats = [], [], [], {}
    cur_mat, corner, in_faces = 0, None, False
    for ln in open(path, encoding='utf8', errors='replace'):
        t = ln.split()
        if not t:
            continue
        k = t[0]
        if k == 'NUMFACES':
            in_faces = True
        elif k == 'OFFSET' and not in_faces:
            pos.append([float(x.rstrip(',')) for x in t[1:4]])
        elif k == 'TRI':
            cur_mat = int(t[2])
            face_mat.append(cur_mat)
        elif k in ('VERT', 'VERT32') and in_faces:
            corner = [int(t[1]), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0), (0.0, 0.0)]
            corners.append(corner)
        elif k == 'NORMAL' and corner is not None:
            corner[1] = tuple(float(x) for x in t[1:4])
        elif k == 'COLOR' and corner is not None and in_faces and len(t) >= 5:
            corner[2] = tuple(float(x) for x in t[1:5])
        elif k == 'UV' and corner is not None:
            corner[3] = (float(t[2]), float(t[3]))
        elif k == 'MATERIAL':
            mats[int(t[1])] = ln.split('"')[1]
            in_faces = False
            corner = None
        elif k == 'NUMOBJECTS':
            corner = None
    return pos, corners, face_mat, mats


def colour_picture(folder, material):
    """the PNG of the material's colour map, or None"""
    for txt in list(folder.glob('_mat_info/%s.txt' % material)) + list(folder.glob('_images/%s/*.txt' % material)) + list(folder.parent.glob('_mat_info/%s.txt' % material)):
        name, mode = None, None
        for ln in txt.read_text(encoding='utf8', errors='replace').splitlines():
            ln = ln.strip()
            if ln == 'semantic,image_name':
                mode = 'img'
            elif ln == 'name,type,x,y,z,w':
                mode = None
            elif mode == 'img' and ln.startswith('colorMap,'):
                name = ln.split(',', 1)[1].replace('\\', '/').split('/')[-1]
        if name:
            for root in (folder / '_images' / material, folder / '_images', folder.parent / '_images' / material, folder.parent / '_images'):
                f = root / (name + '.png')
                if f.is_file():
                    return f, name
    return None, None


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    folder, out = Path(sys.argv[1]), Path(sys.argv[2])
    cap = int(sys.argv[sys.argv.index('--max-texture') + 1]) if '--max-texture' in sys.argv else 512
    lods = sorted(folder.glob('*_LOD*.XMODEL_EXPORT'), key=lambda f: -f.stat().st_size)
    if not lods:
        sys.exit('no XMODEL_EXPORT in ' + str(folder))
    pos, corners, face_mat, mats = read_export(lods[0])
    buf = bytearray()
    meta = dict(kind='model', standIn=True, assetName=folder.name, game='Black Ops Cold War', lod=0, sourceLodCount=len(lods), lodFallback=False, vertexStride=36, upAxis='Z', meshes=[], textures=[])

    def append(b):
        buf.extend(b'\0' * ((4 - len(buf) % 4) % 4))
        o = len(buf)
        buf.extend(b)
        return o
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    nv = nt = 0
    for mi in sorted(set(face_mat)):
        index, verts, idx = {}, [], []
        for f, fm in enumerate(face_mat):
            if fm != mi:
                continue
            for c in corners[f * 3:f * 3 + 3]:
                key = (c[0], c[1], c[3])
                if key not in index:
                    index[key] = len(verts)
                    p = pos[c[0]]
                    col = bytes(int(max(0.0, min(1.0, x)) * 255 + 0.5) for x in c[2])
                    verts.append(struct.pack('<3f3f2f', *p, *c[1], *c[3]) + col)
                    lo, hi = np.minimum(lo, p), np.maximum(hi, p)
                idx.append(index[key])
        if not idx:
            continue
        vo = append(b''.join(verts))
        io = append(struct.pack('<%dI' % len(idx), *idx))
        meta['meshes'].append(dict(vertexOffset=vo, vertexCount=len(verts), indexOffset=io, indexCount=len(idx), texture=-1, materialName=mats.get(mi, 'Neutral'), sourceSubmesh=len(meta['meshes'])))
        nv += len(verts)
        nt += len(idx) // 3
    seen, missing, tex_bytes = {}, 0, 0
    for m in meta['meshes']:
        f, name = colour_picture(folder, m['materialName'])
        if f is None:
            missing += 1
            continue
        if str(f) not in seen:
            im = Image.open(f).convert('RGBA')
            src = im.size
            if max(im.size) > cap:
                s = cap / max(im.size)
                im = im.resize((max(1, round(im.size[0] * s)), max(1, round(im.size[1] * s))), Image.LANCZOS)
            raw = im.tobytes()
            seen[str(f)] = len(meta['textures'])
            meta['textures'].append(dict(offset=append(raw), byteLength=len(raw), width=im.size[0], height=im.size[1], sourceWidth=src[0], sourceHeight=src[1],
                                         hasAlpha=im.getchannel('A').getextrema()[0] < 255, firstSlice=0, name=name, format='rgba8'))
            tex_bytes += len(raw)
        m['texture'] = seen[str(f)]
        m['imageName'] = name
    c, e = (lo + hi) / 2, (hi - lo) / 2
    meta.update(vertexCount=nv, triangleCount=nt, missingTextures=missing, textureBytes=tex_bytes, byteLength=len(buf),
                bounds=dict(min=lo.tolist(), max=hi.tolist(), center=c.tolist(), radius=max(0.001, float(np.linalg.norm(e)))))
    text = json.dumps(meta).encode('utf8')
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'wb') as g:
        g.write(b'GHPREV1\n')
        g.write(struct.pack('<I', len(text)))
        g.write(text)
        g.write(b'\0' * ((4 - (12 + len(text)) % 4) % 4))
        g.write(struct.pack('<Q', len(buf)))
        g.write(buf)
    print('%s: %d surfaces, %d vertices, %d triangles, %d pictures (%d surfaces without one), %.0f KB' % (out.name, len(meta['meshes']), nv, nt, len(meta['textures']), missing, out.stat().st_size / 1024))


if __name__ == '__main__':
    main()
