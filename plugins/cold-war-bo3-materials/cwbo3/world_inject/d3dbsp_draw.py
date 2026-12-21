"""The draw side of a compiled BO3 map (.d3dbsp, IBSP version 95), as decoded on 2026-12-06 (research\\terrain_injection_20261206).

Shared by inject_terrain.py and verify_d3dbsp.py. Reads and writes the file the same way the collision injector does
(collision_core.Bsp: lump directory order kept, every lump padded to 4 bytes, no trailing bytes).

Lumps (names: cod2map64.exe's LUMP_* table):
   0 MATERIALS   72 B   name[64], surface flags, content flags (shared with collision)
   9 TRIANGLES   28 B   draw surfaces ("soups"): +0 u16 material, +2 u8 64, +3 0, +4 u8 1, +5 u8 Umbra flags (bit 1 target,
                        bit 0 occluder), +16 u32 first vertex, +20 u16 vertex count (= the whole vertex base), +22 u16 index count,
                        +24 u32 first index
  10 DRAWVERTS   68 B   position, normal, colour RGBA8, uv, lightmap uv, tangent, binormal
  11 DRAWINDICES u16    relative to the soup's first vertex
  19 AABBTREES   12 B   (first soup, soup count, child count); children = one block of records, blocks written depth first
  20 CELLS      300 B   bounds (6 floats), root tree record (+24), 68 more ints (0 in every map seen)
  32 MODELS      44 B   bounds, u16 first soup, u16 soup count, 4 x u32 (collision)
  64 UMBRA_SCENE        u32 size + one LZ4 block: header (tome "__default__", view bounds, JSON parameters), u32 scene size, the
                        Umbra scene: magic 0xBEEFCAFE, version 15 (100 bytes), every mesh (tag 0), every object (tag 1), tag 4 ...
Review: 'REVIEW - Terrain.md' (route B).
"""
import struct

import numpy as np

try:
    import lz4.block as _lz4
except ImportError:          # the pure-Python fallbacks below are slower, the result is the same format
    _lz4 = None

SOUP = np.dtype([("material", "<u2"), ("b2", "u1"), ("b3", "u1"), ("b4", "u1"), ("b5", "u1"), ("w6", "<u2"),
                 ("d8", "<u4"), ("d12", "<u4"), ("first_vertex", "<u4"), ("vertex_count", "<u2"),
                 ("index_count", "<u2"), ("first_index", "<u4")])
VERT = np.dtype([("xyz", "<f4", 3), ("normal", "<f4", 3), ("color", "u1", 4), ("uv", "<f4", 2),
                 ("lmap", "<f4", 2), ("tangent", "<f4", 3), ("binormal", "<f4", 3)])
TREE = np.dtype([("first", "<i4"), ("count", "<i4"), ("children", "<i4")])
MODEL = struct.Struct("<6fHH4I")
OBJECT = struct.Struct("<2I12f4If6f")
assert SOUP.itemsize == 28 and VERT.itemsize == 68 and TREE.itemsize == 12 and MODEL.size == 44 and OBJECT.size == 100

DRAW_LUMPS = {0, 9, 10, 11, 19, 20, 32, 64}
COLLISION_LUMPS = {0, 16, 22, 23, 26, 27, 28, 30, 31, 32}
IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
FLT_MAX = float(np.finfo(np.float32).max)
UMBRA_RATIO = 156.96855          # object float / soup bounds diagonal: 156.96853..156.96858 on every soup of 5 maps
UMBRA_MAGIC = b"\xfe\xca\xef\xbe"


class Bsp:
    def __init__(self, data):
        if len(data) < 12:
            raise ValueError("truncated .d3dbsp")
        magic, version, count = struct.unpack_from("<4sII", data)
        if magic != b"IBSP" or version != 95 or not 0 < count <= 256:
            raise ValueError("not a BO3 IBSP version 95 file")
        at = 12 + count * 8
        self.order, self.lumps = [], {}
        self.pad = {}          # (2026-12-13, mp_raid) cod2map leaves leftover bytes in the 0-3 alignment bytes after a lump (73 73 after lump 37):
                               # kept and written back, so an unchanged lump round-trips byte for byte
        for i in range(count):
            kind, size = struct.unpack_from("<II", data, 12 + i * 8)
            if kind in self.lumps or at + size > len(data):
                raise ValueError("invalid lump directory")
            self.order.append(kind)
            self.lumps[kind] = bytes(data[at:at + size])
            self.pad[kind] = bytes(data[at + size:at + ((size + 3) & ~3)])
            at += (size + 3) & ~3
        if at != len(data):
            raise ValueError("unexpected trailing bytes")

    def write(self):
        order = self.order + [k for k in self.lumps if k not in self.order]
        head = struct.pack("<4sII", b"IBSP", 95, len(order)) + b"".join(struct.pack("<II", k, len(self.lumps[k])) for k in order)
        body = []
        for k in order:
            need = (-len(self.lumps[k])) % 4
            old = self.pad.get(k, b'')
            body += [self.lumps[k], old if len(old) == need else bytes(need)]
        return head + b"".join(body)


def materials(lump0):
    out = []
    for i in range(0, len(lump0), 72):
        name = lump0[i:i + 64].split(b"\0")[0].decode("ascii", "replace")
        out.append((name,) + struct.unpack_from("<II", lump0, i + 64))
    return out


def models(lump32):
    return [list(MODEL.unpack_from(lump32, i)) for i in range(0, len(lump32), MODEL.size)]


# ------------------------------------------------------------------ AABB trees + cells
def parse_cells(lump19, lump20):
    """-> [dict(head=24 bytes, tail=272 bytes, root=[first, count, [children]])], records visited (all must be)"""
    t = np.frombuffer(lump19, TREE).tolist()
    seen = [0] * len(t)
    cells = []

    def build(i, nxt):
        f, c, k = t[i]
        seen[i] += 1
        node = [f, c, []]
        if k:
            block = list(range(nxt, nxt + k))
            nxt += k
            for j in block:
                if j >= len(t):
                    raise ValueError("tree record %d has children past the end of lump 19" % i)
                child, nxt = build(j, nxt)
                node[2].append(child)
        return node, nxt

    for at in range(0, len(lump20), 300):
        r = struct.unpack_from("<i", lump20, at + 24)[0]
        root, end = build(r, r + 1)
        cells.append(dict(head=lump20[at:at + 24], tail=lump20[at + 28:at + 300], root=root, root_index=r, end=end))
    return cells, seen


def emit_cells(cells):
    out = []

    def emit(node, slot):
        f, c, kids = node
        out[slot] = (f, c, len(kids))
        if kids:
            base = len(out)
            out.extend([None] * len(kids))
            for i, ch in enumerate(kids):
                emit(ch, base + i)

    # (2026-12-21, mp_hijacked_rm: "STOPPED: the input does not pass the decode's own checks") cod2map does not always write the cells'
    # trees in cell order: Hijacked's 2 cells have cell 1's tree (its 6 world surfaces) as record 0 and cell 0's empty tree as record 1.
    # The trees are written back in the order they had (root_index); lump 20 keeps its own order and gets the new root indices.
    order = sorted(range(len(cells)), key=lambda k: (cells[k].get("root_index", k), k))
    roots = [0] * len(cells)
    for k in order:
        roots[k] = len(out)
        out.append(None)
        emit(cells[k]["root"], roots[k])
    l19 = np.array(out, TREE).tobytes() if out else b""
    l20 = b"".join(c["head"] + struct.pack("<i", r) + c["tail"] for c, r in zip(cells, roots))
    return l19, l20, roots


def leaves_of(node, out=None):
    out = [] if out is None else out
    if node[2]:
        for ch in node[2]:
            leaves_of(ch, out)
    else:
        out.append((node[0], node[1]))
    return out


def tree_problems(node, path="root"):
    """children must split their parent's range in order, without gaps"""
    f, c, kids = node
    bad = []
    if kids:
        pos = f
        for i, ch in enumerate(kids):
            if ch[0] != pos:
                bad.append("%s child %d starts at %d, expected %d" % (path, i, ch[0], pos))
            pos = ch[0] + ch[1]
            bad += tree_problems(ch, "%s/%d" % (path, i))
        if pos != f + c:
            bad.append("%s children end at %d, parent ends at %d" % (path, pos, f + c))
    return bad


def tree_depth(node):
    return 1 + max((tree_depth(ch) for ch in node[2]), default=0)


# ------------------------------------------------------------------ LZ4 (one block)
def lz4_decompress(src, size):
    if _lz4 is not None:
        return _lz4.decompress(src, uncompressed_size=size)
    dst, i, n = bytearray(), 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = token & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(dst) - off
        for k in range(ml):
            dst.append(dst[start + k])
    if len(dst) != size:
        raise ValueError("LZ4 block gave %d bytes, %d declared" % (len(dst), size))
    return bytes(dst)


def lz4_compress(data):
    if _lz4 is not None:
        return _lz4.compress(data, store_size=False)
    n = len(data)          # a valid block of one literal-only sequence (no compression)
    head = bytes([min(n, 15) << 4])
    if n >= 15:
        rest = n - 15
        head += b"\xff" * (rest // 255) + bytes([rest % 255])
    return head + data


# ------------------------------------------------------------------ Umbra scene (lump 64)
class Umbra:
    """header | u32 scene size | scene header (100 B) | meshes (tag 0) | objects (tag 1) | rest (tag 4 ..., kept as it is)"""

    def __init__(self, lump):
        self.declared = struct.unpack_from("<I", lump)[0]
        self.compressed = len(lump)
        blob = lz4_decompress(lump[4:], self.declared)
        self.magic = blob.find(UMBRA_MAGIC)
        if self.magic < 4:
            raise ValueError("lump 64: no Umbra scene magic")
        if struct.unpack_from("<I", blob, self.magic - 4)[0] != len(blob) - self.magic:
            raise ValueError("lump 64: scene size field does not match")
        self.version = struct.unpack_from("<I", blob, self.magic + 4)[0]
        self.head = blob[:self.magic - 4]
        self.scene_head = blob[self.magic:self.magic + 100]
        at = self.magic + 100
        self.meshes, self.objects = [], []          # meshes: (start, end, nv, nt) into blob; objects: tuples
        while at < len(blob) - 4:
            tag = struct.unpack_from("<I", blob, at)[0]
            if tag == 0:
                if self.objects:
                    raise ValueError("lump 64: a mesh after an object (not the layout seen in any map)")
                nv = struct.unpack_from("<I", blob, at + 4)[0]
                nt = struct.unpack_from("<I", blob, at + 16 + nv * 12)[0]
                end = at + 24 + nv * 12 + nt * 12
                self.meshes.append((at, end, nv, nt))
                at = end
            elif tag == 1:
                self.objects.append(OBJECT.unpack_from(blob, at + 4))
                at += 4 + OBJECT.size
            else:
                break
        self.rest = blob[at:]
        self.blob = blob

    def mesh(self, k):
        at, _, nv, nt = self.meshes[k]
        v = np.frombuffer(self.blob, "<f4", nv * 3, at + 16).reshape(-1, 3)
        t = np.frombuffer(self.blob, "<u4", nt * 3, at + 20 + nv * 12).reshape(-1, 3)
        return v, t

    def build(self, mesh_blobs, objects):
        scene = self.scene_head + b"".join(mesh_blobs) + b"".join(b"\x01\0\0\0" + OBJECT.pack(*o) for o in objects) + self.rest
        blob = self.head + struct.pack("<I", len(scene)) + scene
        return struct.pack("<I", len(blob)) + lz4_compress(blob), len(blob)

    def mesh_blobs(self):
        return [self.blob[a:b] for a, b, _, _ in self.meshes]


def weld(p):
    """soup triangle corners (3n, 3) float32 -> Umbra mesh: positions welded exactly, first-appearance order (measured: 695 of 695
    soups of zm_basic, mp_miami and zm_giant)"""
    p = np.ascontiguousarray(p, "<f4")
    key = p.view(np.dtype((np.void, 12))).ravel()
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    order = np.argsort(first, kind="stable")
    rank = np.empty(len(order), np.int64)
    rank[order] = np.arange(len(order))
    return p[first[order]], rank[inv.ravel()].reshape(-1, 3).astype("<u4")


def mesh_blob(v, t):
    v = np.ascontiguousarray(v, "<f4")
    t = np.ascontiguousarray(t, "<u4")
    return (struct.pack("<4I", 0, len(v), 1, 12) + v.tobytes() + struct.pack("<I", len(t)) + t.tobytes() + struct.pack("<I", 0))


def umbra_flags(b5):
    return (4 if b5 & 2 else 0) | (1 if b5 & 1 else 0)
