"""Decode bounded BO4 additional rest placements; dynamic definitions stay review-only.

No process scanning, installation, model export or merging. Native capture entry:
CaptureBO4AdditionalPlacements(Pools, existing_empty_directory, Resolve, &Failure).
Legacy instanced_capture.json is accepted for saved-evidence regression audits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

MASK = (1 << 60) - 1
MAX_INSTANCES = 1_000_000
MAX_BYTES = 64 << 20


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    require(path.stat().st_size <= MAX_BYTES, "JSON input exceeds byte limit")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def u32(data, offset=0):
    return struct.unpack_from("<I", data, offset)[0]


def u64(data, offset=0):
    return struct.unpack_from("<Q", data, offset)[0]


def pointer(row):
    return int(row["pointer"], 16)


class Evidence:
    def __init__(self, root):
        self.root = root.resolve()
        self.used = 0
        self.files = {}

    def blob(self, row, size):
        require(isinstance(size, int) and 0 <= size <= MAX_BYTES, "blob size outside bound")
        require(row.get("status") == ("captured_stable" if size else "empty")
                and row["bytes"] == size, "blob not stable or size mismatch")
        file = (self.root / row["file"]).resolve()
        require(file.is_relative_to(self.root), "evidence path escapes capture")
        require(file.stat().st_size == size, "evidence file size mismatch")
        self.used += size
        require(self.used <= 128 << 20, "total evidence byte limit exceeded")
        data = file.read_bytes()
        require(len(data) == size, "evidence changed while reading")
        digest = hashlib.sha256(data).hexdigest()
        require(not row.get("sha256") or row["sha256"] == digest, "evidence hash mismatch")
        require(not row.get("sha1") or row["sha1"].lower() == hashlib.sha1(data).hexdigest(), "evidence SHA1 mismatch")
        self.files[str(file.relative_to(self.root))] = {"bytes": size, "sha256": digest}
        return data


def model_file_stem(name, *, legacy_spline=False):
    """Byte-equivalent ModelExportNaming::FileStem (Stem then Escape).

    Keep the source identifier separately; this stem is only for exported paths.
    Use UTF-8 bytes so ASCII matching/escaping follows native std::string rules.
    legacy_spline is only for checking old paths against a known raw identity;
    it never decodes percent escapes in runtime identifiers.
    """
    raw = name.encode("utf-8")
    start = 1 if raw.startswith(b"*") else 3 if raw.startswith((b"%2A", b"%2a")) else 0
    if start:
        end = raw.lower().find(b".map", start)
        if end > start and (end + 4 == len(raw) or raw[end+4:end+5] == b"_"):
            raw = raw[start:end]
    if not legacy_spline and raw[:5].lower() == b"splm/":
        raw = b"splm_" + raw[5:]
    escaped = bytearray()
    for byte in raw:
        if byte < 32 or byte in b'%<>:"/\\|?*':
            escaped.extend(f"%{byte:02X}".encode("ascii"))
        else:
            escaped.append(byte)
    return escaped.decode("utf-8")


def model_identity(model, address, evidence):
    require(int(model["address"], 16) == address, "model identity pointer mismatch")
    value = int(model["name_hash60"], 16)
    require(0 <= value <= MASK, "model hash outside 60 bits")
    if "header" in model:
        raw = evidence.blob(model["header"], model["header"]["bytes"])
        require(len(raw) >= 8 and u64(raw) & MASK == value, "model header identity mismatch")
    name = model.get("name")
    require(name is None or isinstance(name, str), "invalid model name")
    source = name or f"xmodel_{value:x}"
    return {"Name": model_file_stem(source), "SourceName": source,
            "NameResolved": bool(name), "ModelHash": f"0x{value:x}"}


def matrix(q):
    x, y, z, w = q
    return [[1-2*y*y-2*z*z, 2*x*y-2*z*w, 2*x*z+2*y*w],
            [2*x*y+2*z*w, 1-2*x*x-2*z*z, 2*y*z-2*x*w],
            [2*x*z-2*y*w, 2*y*z+2*x*w, 1-2*x*x-2*y*y]]


def euler_xyz(q):
    """Extrinsic XYZ matrix Rz*Ry*Rx, matching historical scipy lowercase xyz."""
    r = matrix(q)
    cy = math.hypot(r[0][0], r[1][0])
    y = math.atan2(-r[2][0], cy)
    if cy > 1e-7:
        x, z = math.atan2(r[2][1], r[2][2]), math.atan2(r[1][0], r[0][0])
    else:
        x, z = math.atan2(-r[1][2], r[1][1]), 0.0
    return [math.degrees(v) for v in (x, y, z)]


def vec(values, keys="XYZ"):
    return dict(zip(keys, values))


def decode_instanced(doc, evidence):
    if doc.get("absent"):
        require(doc["instance_count"] == doc["model_group_count"] == 0, "invalid absent instancing")
        return []
    h = evidence.blob(doc["header"], 144)
    count, groups = u32(h), u32(h, 32)
    require(count <= MAX_INSTANCES and groups <= 65536 and (count == 0) == (groups == 0), "instancing count bound")
    require(count == doc["instance_count"] and groups == doc["model_group_count"], "instancing count mismatch")
    require(pointer(doc["groups"]) == u64(h, 40), "group pointer mismatch")
    raw_groups = evidence.blob(doc["groups"], groups * 128)
    resources = {}
    for name, offset, stride, expected in (("instances", 80, 20, count), ("model_constants", 88, 144, groups),
                                           ("draw_records", 96, 12, u32(h, 20))):
        resource = doc["resources"][name]
        rh = evidence.blob(resource["header"], 64)
        require(pointer(resource["header"]) == u64(h, offset), "resource header pointer mismatch")
        require(u32(rh, 8) == resource["stride"] == stride and u32(rh, 12) == resource["count"] == expected
                and expected <= MAX_INSTANCES, "resource count/stride mismatch")
        require(u64(rh) == pointer(resource), "resource data pointer mismatch")
        resources[name] = evidence.blob(resource, expected * stride)
    require(len(doc["model_groups"]) == groups, "model group metadata count mismatch")
    owners = [-1] * count
    models, total_clusters = [], 0
    for i, group in enumerate(doc["model_groups"]):
        require(group["group"] == i, "group ordering mismatch")
        g = raw_groups[i*128:(i+1)*128]
        models.append(model_identity(group["model"], u64(g, 32), evidence))
        n = u32(g, 64)
        total_clusters += n
        require(total_clusters <= MAX_INSTANCES, "cluster count bound")
        require(pointer(group["clusters_capture"]) == u64(g, 72), "cluster pointer mismatch")
        clusters = evidence.blob(group["clusters_capture"], n * 52)
        for k in range(n):
            first, length, copy = u32(clusters, k*52), u32(clusters, k*52+16), u32(clusters, k*52+20)
            require(length and length == copy and first + length <= count, "cluster range/count copy mismatch")
            for index in range(first, first + length):
                require(owners[index] == -1, "overlapping cluster ownership")
                owners[index] = i
    require(all(i >= 0 for i in owners), "unowned instance rows")
    rows = []
    for index in range(count):
        q = struct.unpack_from("<4e", resources["instances"], index*20)
        position = struct.unpack_from("<3f", resources["instances"], index*20+8)
        require(all(math.isfinite(v) for v in (*q, *position)), "nonfinite instanced pose")
        scale = sum(v*v for v in q)
        require(scale > 0, "zero scaled quaternion")
        unit = [v/math.sqrt(scale) for v in q]
        rows.append(dict(models[owners[index]], Position=vec(position), RotationQuaternion=vec(unit, "XYZW"),
                         RotationDegrees=vec(euler_xyz(unit)), ModelScale=vec([scale]*3),
                         RecordSlot=index, GroupIndex=owners[index],
                         PlacementSource="gfxworld_instanced_shader_verified_rest_pose",
                         RuntimeWindDeformationIncluded=False, ScaledQuaternionXYZW=list(q)))
    return rows


def decode_dynamic(doc, evidence, models):
    """All definitions retained, including null models; never promoted to statics."""
    h = evidence.blob(doc["header"], 728)
    count = u32(h, 0x148)
    require(count <= 100000 and count == u32(h, 0x14C) == doc["count"] == doc["count_copy"], "dynamic count/copy mismatch")
    require(doc["stride"] == 392 and pointer(doc["table"]) == u64(h, 0x150), "dynamic table layout mismatch")
    data = evidence.blob(doc["table"], count * 392)
    identities = {}
    rows = []
    for index in range(count):
        offset = index * 392
        q = struct.unpack_from("<4f", data, offset)
        position = struct.unpack_from("<3f", data, offset+16)
        mp = u64(data, offset+32)
        candidate = struct.unpack_from("<f", data, offset+0x14C)[0]
        require(all(math.isfinite(v) for v in (*q, *position, candidate)), "nonfinite dynamic definition")
        require(abs(sum(v*v for v in q)-1) <= .001, "nonunit dynamic definition quaternion")
        if mp and mp not in identities:
            require(mp in models, "dynamic model identity missing")
            identities[mp] = model_identity(models[mp], mp, evidence)
        rows.append({"RecordSlot": index, "Model": identities.get(mp), "ModelPointer": f"0x{mp:x}",
                     "Position": vec(position), "RotationQuaternion": vec(q, "XYZW"),
                     "ScaleCandidate0x14C": candidate, "RawFlags0x144": u32(data, offset+0x144),
                     "RawFlags0x148": u32(data, offset+0x148),
                     "PlacementSource": "dynamic_authored_definition_review",
                     "RuntimeActivationPorted": False})
    return rows


def legacy_models(inventory_path):
    """Recheck the saved pool allocation chain and model hashes, not just JSON flags."""
    inventory = load(inventory_path)
    pool = next(p for p in inventory["pools"] if p["pool_index"] == 4)
    require(pool.get("occupancy_verified") is True and pool.get("headers_stable") is True
            and pool.get("descriptor_stable") is True, "legacy model inventory occupancy not verified/stable")
    base, stride, capacity = int(pool["pool_pointer"], 16), pool["asset_size"], pool["capacity"]
    require(8 <= stride <= 4096 and 0 < capacity <= MAX_INSTANCES, "legacy model pool dimensions outside bounds")
    evidence = Evidence(inventory_path.parent)
    raw = evidence.blob(dict(pool, pointer=pool["pool_pointer"], status="captured_stable"), stride*capacity)
    free, at = set(), int(pool["free_head"], 16)
    while at:
        require(at >= base and at-base < len(raw) and (at-base) % stride == 0, "invalid legacy model free chain")
        slot = (at-base)//stride
        require(slot not in free, "legacy model free chain cycle")
        free.add(slot)
        at = u64(raw, slot*stride)
    require(capacity-len(free) == pool["loaded"] == len(pool["assets"]), "legacy model occupancy count mismatch")
    models, slots = {}, set()
    for model in pool["assets"]:
        slot, address = model["slot"], int(model["address"], 16)
        require(0 <= slot < capacity and slot not in free and slot not in slots
                and address == base+slot*stride, "legacy model metadata not an occupied slot")
        require(u64(raw, slot*stride) & MASK == int(model["name_hash60"], 16), "legacy model header hash mismatch")
        slots.add(slot)
        models[address] = model
    return models, evidence


def decode(capture, output, dynamic_capture=None, model_inventory=None):
    capture, output = Path(capture), Path(output)
    require(not output.exists(), "output directory must be new (no overwrite/merge)")
    doc = load(capture)
    require(model_inventory is None or dynamic_capture is not None, "model inventory requires legacy dynamic capture")
    evidence = Evidence(capture.parent)
    native = doc.get("schema") == "greyhound-bo4-additional-placement-capture-v1"
    if native:
        require(doc.get("complete") is True, "native capture incomplete")
        gfx = evidence.blob(doc["gfxworld_header"], 6832)
        require(u64(gfx) & MASK == int(doc["map_hash"], 16), "map identity mismatch")
        inst = doc["instanced"]
        require((u64(gfx, 0x470) == 0) == bool(inst.get("absent")), "instancing root absence mismatch")
        if not inst.get("absent"):
            require(pointer(inst["header"]) == u64(gfx, 0x470), "instancing root pointer mismatch")
        dynamic = doc["dynamic_review"]
        models = {int(m["address"], 16): m for m in dynamic["models"]}
        require(len(models) == len(dynamic["models"]), "duplicate dynamic model metadata")
    else:
        require(doc.get("schema") == "superterrain-bo4-instanced-v1", "unsupported capture schema")
        require(not doc.get("absent"), "legacy capture cannot claim absent root")
        inst, dynamic, models = doc, None, {}
    rows = decode_instanced(inst, evidence)
    dynamic_evidence = evidence
    inventory_evidence = None
    if dynamic_capture:
        require(not native and model_inventory is not None, "legacy dynamic review requires model inventory; native embeds identities")
        dynamic_capture = Path(dynamic_capture)
        dynamic = load(dynamic_capture)
        require(dynamic.get("schema") == "superterrain-bo4-dynamic-definitions-v1", "unsupported dynamic schema")
        dynamic_evidence = Evidence(dynamic_capture.parent)
        models, inventory_evidence = legacy_models(Path(model_inventory))
    review = decode_dynamic(dynamic, dynamic_evidence, models) if dynamic is not None else []
    requests = {}
    for row in rows:
        request = requests.setdefault(row["ModelHash"], dict((k, row[k]) for k in ("Name", "SourceName", "NameResolved", "ModelHash")))
        request["InstanceCount"] = request.get("InstanceCount", 0) + 1
    report = {"schema": "greyhound-bo4-additional-placements-v1", "complete": True,
              "map_hash": doc.get("map_hash"), "instanced_rows": len(rows), "dynamic_review_rows": len(review),
              "dynamic_null_model_rows": sum(r["Model"] is None for r in review),
              "source_capture_sha256": hashlib.sha256(capture.read_bytes()).hexdigest(),
              "legacy_dynamic_capture_sha256": hashlib.sha256(Path(dynamic_capture).read_bytes()).hexdigest() if dynamic_capture else None,
              "legacy_model_inventory_sha256": hashlib.sha256(Path(model_inventory).read_bytes()).hexdigest() if model_inventory else None,
              "legacy_model_pool_evidence": inventory_evidence.files if inventory_evidence else {},
              "instanced_evidence": evidence.files, "dynamic_evidence": dynamic_evidence.files if dynamic is not None else {},
              "outputs": ["instanced_static_models.json", "dynamic_review.json", "instanced_model_requests.json"],
              "limitations": ["Per-instance rows are preserved; no merge or deduplication against ordinary static placements.",
                              "Rest poses only; runtime wind is not baked. Group bounds are not used to invent transforms.",
                              "Dynamic definitions remain review-only; null models and raw flags are retained.",
                              "Dynamic scale remains a candidate; runtime poses, activation, break state and scripts are not reconstructed.",
                              "Legacy saved captures lack this sidecar's live root/occupancy checks; supplied model names are metadata.",
                              "Stable readback is not an atomic snapshot; no cross-map completeness claim."]}
    output.mkdir(parents=True, exist_ok=False)
    for name, obj in (("instanced_static_models.json", rows), ("dynamic_review.json", review),
                      ("instanced_model_requests.json", sorted(requests.values(), key=lambda r: r["ModelHash"])),
                      ("additional_placements_report.json", report)):
        (output/name).write_text(json.dumps(obj, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory; never overwrite or merge")
    parser.add_argument("--dynamic-capture", type=Path, help="Optional historical dynamic_capture.json")
    parser.add_argument("--model-inventory", type=Path, help="Verified historical inventory for dynamic model identities")
    args = parser.parse_args()
    print(json.dumps(decode(args.capture, args.output, args.dynamic_capture, args.model_inventory), indent=2))


if __name__ == "__main__":
    main()
