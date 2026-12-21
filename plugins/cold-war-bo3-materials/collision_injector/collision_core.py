"""BO3 version-95 collision library; invoke app.py or backend.py for guarded operations.

Copied from the user-accepted Silver injector, original SHA-256:
1c766f5effab3558a895b16b7d53476716212657f79258624460168d98733606.
The geometry algorithm is retained. The standalone writer is disabled here;
backend.py supplies provenance, clean-base guards, receipts and build locking.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

import numpy as np

AABB = struct.Struct("<6fHHI")
PARTITION = struct.Struct("<HHIII")
LEAF = struct.Struct("<6i")
NODE = struct.Struct("<3i6i")
MODEL = struct.Struct("<6fHH4I")


class Bsp:
    def __init__(self, data):
        if len(data) < 12:
            raise ValueError("Truncated BSP")
        magic, version, count = struct.unpack_from("<4sII", data)
        if magic != b"IBSP" or version != 95 or not 0 < count <= 256:
            raise ValueError("Expected BO3 IBSP version 95")
        at = 12 + count * 8
        self.order = []
        self.lumps = {}
        for i in range(count):
            kind, size = struct.unpack_from("<II", data, 12 + i * 8)
            if kind in self.lumps or at + size > len(data):
                raise ValueError("Invalid BSP lump directory")
            self.order.append(kind)
            self.lumps[kind] = data[at:at + size]
            at += (size + 3) & ~3
        if at != len(data):
            raise ValueError("Unexpected BSP trailing bytes")

    def write(self):
        order = self.order + [k for k in self.lumps if k not in self.order]
        header = struct.pack("<4sII", b"IBSP", 95, len(order))
        header += b"".join(struct.pack("<II", k, len(self.lumps[k])) for k in order)
        body = []
        for kind in order:
            data = self.lumps[kind]
            body.append(data)
            body.append(bytes((-len(data)) % 4))
        return header + b"".join(body)


def records(bsp, kind, record):
    data = bsp.lumps.get(kind, b"")
    if len(data) % record.size:
        raise ValueError("Invalid record size in lump " + str(kind))
    return [list(row) for row in record.iter_unpack(data)]


def packed(rows, record):
    return b"".join(record.pack(*row) for row in rows)


def world_leaves(nodes, leaf_count):
    if not nodes:
        raise ValueError("BSP has no world tree")
    visited = set()
    leaves = set()
    stack = [(0, False)]
    active = set()
    while stack:
        index, exiting = stack.pop()
        if index < 0:
            leaf = -index - 1
            if leaf >= leaf_count:
                raise ValueError("World tree refers to missing leaf")
            leaves.add(leaf)
            continue
        if index >= len(nodes):
            raise ValueError("World tree refers to missing node")
        if exiting:
            active.remove(index)
            visited.add(index)
            continue
        if index in active:
            raise ValueError("Cycle in world tree")
        if index in visited:
            continue
        active.add(index)
        stack.extend([(index, True), (nodes[index][1], False), (nodes[index][2], False)])
    return leaves, visited


def validate_collision(bsp):
    vertices = np.frombuffer(bsp.lumps.get(26, b""), dtype="<f4")
    triangles = np.frombuffer(bsp.lumps.get(27, b""), dtype="<u4")
    unique_indices = np.frombuffer(bsp.lumps.get(16, b""), dtype="<u4")
    if len(vertices) % 3 or len(triangles) % 3 or not np.isfinite(vertices).all():
        raise ValueError("Invalid collision geometry")
    vertex_count = len(vertices) // 3
    tri_count = len(triangles) // 3
    if len(triangles) and int(triangles.max()) >= vertex_count:
        raise ValueError("Collision triangle vertex is out of range")
    if len(unique_indices) and int(unique_indices.max()) >= vertex_count:
        raise ValueError("Unique collision vertex index is out of range")
    walk = bsp.lumps.get(28, b"")
    if len(walk) != ((tri_count * 3 + 31) // 32) * 4:
        raise ValueError("Collision edge-walk array has wrong size")
    materials = bsp.lumps[0]
    if len(materials) % 72:
        raise ValueError("Invalid material table")
    parts = records(bsp, 30, PARTITION)
    aabbs = records(bsp, 31, AABB)
    leaves = records(bsp, 23, LEAF)
    nodes = records(bsp, 22, NODE)
    models = records(bsp, 32, MODEL)
    for border_count, count, first, unique_count, unique_first in parts:
        if border_count or not 0 < count <= 255 or first + count > tri_count:
            raise ValueError("Unsupported or invalid collision partition")
        actual = len(np.unique(triangles[first * 3:(first + count) * 3]))
        if unique_first + unique_count > len(unique_indices):
            raise ValueError("Partition unique vertex range exceeds lump 16")
        used = unique_indices[unique_first:unique_first + unique_count]
        expected = np.unique(triangles[first * 3:(first + count) * 3])
        if unique_count != actual or not np.array_equal(np.sort(used), expected):
            raise ValueError("Partition unique vertex indices differ from its triangles")
    for row in aabbs:
        if not all(math.isfinite(x) for x in row[:6]) or min(row[3:6]) < 0:
            raise ValueError("Invalid collision AABB")
        if row[6] >= len(materials) // 72:
            raise ValueError("Collision AABB material is out of range")
        children, first = row[7:]
        if children:
            if first + children > len(aabbs):
                raise ValueError("Collision AABB children are out of range")
        elif first >= len(parts):
            raise ValueError("Collision AABB partition is out of range")
    for row in leaves:
        if row[1] < 0 or row[2] < 0 or row[1] + row[2] > len(aabbs):
            raise ValueError("Leaf collision roots are out of range")
    for row in models:
        if row[8] + row[9] > len(aabbs):
            raise ValueError("Model collision roots are out of range")
    world_leaves(nodes, len(leaves))
    return dict(vertices=vertex_count, triangles=tri_count, unique_indices=len(unique_indices), partitions=len(parts),
                aabbs=len(aabbs), leaves=len(leaves), models=len(models))


def inject(target, arrays, materials, offset):
    before = dict(target.lumps)
    old_stats = validate_collision(target)
    vertices = np.asarray(arrays["vertices"], dtype="<f4").copy()
    triangles = np.asarray(arrays["triangles"], dtype="<u4")
    source_parts = np.asarray(arrays["partitions"], dtype="<u4")
    bounds = np.asarray(arrays["aabb_bounds"], dtype="<f4").copy()
    refs = np.asarray(arrays["aabb_refs"], dtype="<u4")
    roots = np.asarray(arrays["model_roots"], dtype="<u4")
    if vertices.ndim != 2 or vertices.shape[1] != 3 or triangles.shape[1:] != (3,):
        raise ValueError("Invalid collision package dimensions")
    if not len(vertices) or not len(triangles) or triangles.max() >= len(vertices):
        raise ValueError("Invalid source triangle references")
    if bounds.shape != (len(refs), 6) or refs.shape[1:] != (3,):
        raise ValueError("Invalid collision tree dimensions")
    if roots.ndim != 2 or roots.shape[1] != 2 or not len(roots):
        raise ValueError("Invalid source model roots")
    first_root, root_count = map(int, roots[0])
    if not root_count or first_root + root_count > len(bounds):
        raise ValueError("Invalid source world roots")
    if not np.isfinite(vertices).all() or not np.isfinite(bounds).all() or (bounds[:, 3:] < 0).any():
        raise ValueError("Nonfinite source collision or negative bounds")
    vertices += np.asarray(offset, dtype="<f4")
    bounds[:, :3] += np.asarray(offset, dtype="<f4")
    existing_vertices = np.frombuffer(target.lumps.get(26, b""), dtype="<f4").reshape(-1, 3)
    existing_triangles = np.frombuffer(target.lumps.get(27, b""), dtype="<u4").reshape(-1, 3)
    if len(existing_vertices) >= len(vertices) and len(existing_triangles) >= len(triangles):
        vertex_start = len(existing_vertices) - len(vertices)
        if np.array_equal(existing_vertices[-len(vertices):], vertices) and np.array_equal(
            existing_triangles[-len(triangles):], triangles.astype("<u8") + vertex_start
        ):
            raise ValueError("This collision is already injected. Use the clean compiled BSP.")

    material_bytes = bytearray(target.lumps[0])
    material_keys = {}
    for i in range(0, len(material_bytes), 72):
        raw = bytes(material_bytes[i:i + 72])
        material_keys[(raw[:64].split(b"\0")[0], *struct.unpack_from("<II", raw, 64))] = i // 72
    mapping = []
    for m in materials:
        name = m["name"].encode("utf8")
        if not name or len(name) >= 64 or b"\0" in name:
            raise ValueError("Invalid collision material name")
        key = (name, m["surface"], m["contents"])
        if key not in material_keys:
            material_keys[key] = len(material_bytes) // 72
            material_bytes += name.ljust(64, b"\0") + struct.pack("<II", *key[1:])
        mapping.append(material_keys[key])
    if len(material_bytes) // 72 > 65536:
        raise ValueError("Collision material indices exceed 16 bits")
    target.lumps[0] = bytes(material_bytes)

    parts = records(target, 30, PARTITION)
    trees = records(target, 31, AABB)
    leaves = records(target, 23, LEAF)
    nodes = records(target, 22, NODE)
    models = records(target, 32, MODEL)
    base_vertex = old_stats["vertices"]
    base_triangle = old_stats["triangles"]
    base_part = len(parts)
    base_tree = len(trees)
    base_unique = len(target.lumps.get(16, b"")) // 4
    imported_unique = []
    imported_unique_count = 0

    for count, first, unique_count, unique_first in source_parts:
        if not 0 < count <= 255 or first + count > len(triangles):
            raise ValueError("Invalid source partition")
        used = np.unique(triangles[int(first):int(first + count)].reshape(-1))
        if len(used) != int(unique_count):
            raise ValueError("Source partition unique vertices differ from its triangles")
        parts.append([0, int(count), int(first) + base_triangle, len(used),
                      base_unique + imported_unique_count])
        imported_unique.append((used.astype("<u8") + base_vertex).astype("<u4"))
        imported_unique_count += len(used)
    for box, ref in zip(bounds, refs):
        material, children, first = map(int, ref)
        if material >= len(mapping) or children > 65535:
            raise ValueError("Invalid source AABB fields")
        if children and first + children > len(bounds):
            raise ValueError("Invalid source tree children")
        if not children and first >= len(source_parts):
            raise ValueError("Invalid source partition reference")
        trees.append([*map(float, box), mapping[material], children,
                      first + (base_tree if children else base_part)])

    world_ids, world_nodes = world_leaves(nodes, len(leaves))
    root_sets = {}
    for index in sorted(world_ids):
        leaf = leaves[index]
        key = tuple(leaf[1:3])
        if key not in root_sets:
            previous_first, previous_count = key
            root_copies = [trees[j].copy() for j in range(previous_first, previous_first + previous_count)]
            root_copies.extend(trees[base_tree + j].copy() for j in range(first_root, first_root + root_count))
            root_sets[key] = (len(trees), len(root_copies))
            trees.extend(root_copies)
        leaf[1], leaf[2] = root_sets[key]

    lo = vertices.min(axis=0)
    hi = vertices.max(axis=0)
    for index in world_nodes:
        node = nodes[index]
        node[3:6] = [min(node[3 + a], math.floor(float(lo[a])) - 1) for a in range(3)]
        node[6:9] = [max(node[6 + a], math.ceil(float(hi[a])) + 1) for a in range(3)]
    models[0][:3] = [min(models[0][a], float(lo[a])) for a in range(3)]
    models[0][3:6] = [max(models[0][a + 3], float(hi[a])) for a in range(3)]

    old_bits = np.unpackbits(np.frombuffer(target.lumps.get(28, b""), dtype="u1"), bitorder="little")[:base_triangle * 3]
    new_bits = np.unpackbits(np.asarray(arrays["walkable"], dtype="u1"), bitorder="little")[:len(triangles) * 3]
    total_bits = np.concatenate((old_bits, new_bits))
    padded = np.zeros(((len(total_bits) + 31) // 32) * 32, dtype="u1")
    padded[:len(total_bits)] = total_bits

    target.lumps[16] = target.lumps.get(16, b"") + np.concatenate(imported_unique).tobytes()
    target.lumps[26] = target.lumps.get(26, b"") + vertices.tobytes()
    shifted = triangles.astype("<u8") + base_vertex
    if shifted.max() > 0xFFFFFFFF:
        raise ValueError("Collision vertex indices exceed 32 bits")
    target.lumps[27] = target.lumps.get(27, b"") + shifted.astype("<u4").tobytes()
    target.lumps[28] = np.packbits(padded, bitorder="little").tobytes()
    target.lumps[30] = packed(parts, PARTITION)
    target.lumps[31] = packed(trees, AABB)
    target.lumps[23] = packed(leaves, LEAF)
    target.lumps[22] = packed(nodes, NODE)
    target.lumps[32] = packed(models, MODEL)
    stats = validate_collision(target)
    changed = [k for k in target.lumps if before.get(k) != target.lumps[k]]
    if not set(changed) <= {0, 16, 22, 23, 26, 27, 28, 30, 31, 32}:
        raise ValueError("Injector changed an unrelated BSP lump")
    for kind in (16, 26, 27, 30, 31):
        if not target.lumps[kind].startswith(before.get(kind, b"")):
            raise ValueError("Existing collision prefix was modified")
    return dict(before=old_stats, after=stats, changed_lumps=changed,
                source_world_roots=root_count, destination_world_leaves=len(world_ids),
                terrain_collision_preserved=True, source_inline_models_installed=False,
                static_model_ray_collision_installed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bsp", type=Path, required=True)
    parser.add_argument("--collision", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--offset", type=float, nargs=3, default=[0, 0, 0])
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.out.exists() or args.out.resolve() == args.bsp.resolve():
        raise ValueError("Use a new output path")
    if not all(math.isfinite(v) and abs(v) < 1_000_000 for v in args.offset):
        raise ValueError("Invalid map translation")
    manifest = json.loads(args.collision.with_suffix(".json").read_text(encoding="utf-8-sig"))
    collision_data = args.collision.read_bytes()
    if manifest["schema"] not in ("bo4-world-collision-export-v1", "native-world-collision-export-v1"):
        raise ValueError("Unsupported collision package")
    if hashlib.sha256(collision_data).hexdigest() != manifest["package_sha256"]:
        raise ValueError("Collision package fingerprint mismatch")
    original = args.bsp.read_bytes()
    bsp = Bsp(original)
    with np.load(args.collision, allow_pickle=False) as arrays:
        report = inject(bsp, arrays, manifest["materials"], args.offset)
    output = bsp.write()
    roundtrip = Bsp(output)
    if roundtrip.lumps != bsp.lumps:
        raise ValueError("Injected BSP failed serialization round trip")
    validate_collision(roundtrip)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(args.out.suffix + ".tmp")
    tmp.write_bytes(output)
    tmp.replace(args.out)
    report.update(source_map=manifest["source_map"], offset=args.offset,
                  input_sha256=hashlib.sha256(original).hexdigest(),
                  output_sha256=hashlib.sha256(output).hexdigest(),
                  input_bsp=str(args.bsp), output_bsp=str(args.out),
                  linked=False, gameplay_verified=False)
    report_path = args.report or args.out.with_suffix(".injection.json")
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    raise SystemExit("Use app.py or backend.py; this library has no standalone write command.")

