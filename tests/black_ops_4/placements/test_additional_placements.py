"""Synthetic byte fixtures; no game, workspace captures or process attachment."""
import importlib.util
import json
import math
from pathlib import Path
import struct

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("bo4_additional", ROOT / "tools/black_ops_4/placements/bo4_additional_placements.py")
sidecar = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sidecar)


def fixture(root, poses=None):
    root.mkdir()
    poses = poses or [(0, 0, 0, 2, 10, 20, 30), (0, 0, 0, 2, 10, 20, 30)]
    count = len(poses)
    def blob(name, data, pointer):
        (root/name).write_bytes(data)
        return {"file": name, "bytes": len(data), "pointer": hex(pointer), "status": "captured_stable" if data else "empty"}
    h = bytearray(144)
    struct.pack_into("<I", h, 0, count)
    struct.pack_into("<I", h, 32, 1)
    struct.pack_into("<Q", h, 40, 0x20000)
    g = bytearray(128)
    struct.pack_into("<Q", g, 32, 0x40000)
    struct.pack_into("<I", g, 64, 1)
    struct.pack_into("<Q", g, 72, 0x30000)
    cluster = bytearray(52)
    struct.pack_into("<II", cluster, 16, count, count)
    model_header = struct.pack("<Q", 0xf000000000000123)
    model = {"address": "0x40000", "name_hash60": "0x123", "name": "same_model",
             "header": blob("model.bin", model_header, 0x40000)}
    resources = {}
    for name, offset, stride, n, data in [
        ("instances", 80, 20, count, b"".join(struct.pack("<4e3f", *p) for p in poses)),
        ("model_constants", 88, 144, 1, bytes(144)), ("draw_records", 96, 12, 0, b"")]:
        rh = bytearray(64)
        at = 0x50000+offset*256
        struct.pack_into("<QII", rh, 0, at+64, stride, n)
        struct.pack_into("<Q", h, offset, at)
        row = blob(name+".bin", data, at+64)
        row.update(stride=stride, count=n, header=blob(name+"_header.bin", rh, at))
        resources[name] = row
    inst = {"instance_count": count, "model_group_count": 1, "header": blob("header.bin", h, 0x10000),
            "groups": blob("groups.bin", g, 0x20000), "resources": resources,
            "model_groups": [{"group": 0, "model": model, "clusters_capture": blob("clusters.bin", cluster, 0x30000)}]}
    gh = bytearray(6832)
    struct.pack_into("<Q", gh, 0, 0x42)
    struct.pack_into("<Q", gh, 0x470, 0x10000)
    ch = bytearray(728)
    struct.pack_into("<IIQ", ch, 0x148, 2, 2, 0x80000)
    d = bytearray(392*2)
    for i in range(2):
        struct.pack_into("<4f3f", d, i*392, 0, 0, 0, 1, 100+i, 200, 300)
        struct.pack_into("<IIf", d, i*392+0x144, 0xdead, 0xbeef, 1.25)
    struct.pack_into("<Q", d, 32, 0x40000)  # Second row deliberately has no model.
    dynamic = {"count": 2, "count_copy": 2, "stride": 392, "models": [model],
               "header": blob("clipmap.bin", ch, 0x90000), "table": blob("dynamic.bin", d, 0x80000)}
    doc = {"schema": "greyhound-bo4-additional-placement-capture-v1", "complete": True, "map_hash": "0x42",
           "gfxworld_header": blob("gfxworld.bin", gh, 0xa0000), "instanced": inst, "dynamic_review": dynamic}
    capture = root/"capture.json"
    capture.write_text(json.dumps(doc))
    return capture, doc


def save(capture, doc):
    capture.write_text(json.dumps(doc))


def test_preserves_identical_instances_and_separates_dynamic_review(tmp_path):
    capture, _ = fixture(tmp_path/"source")
    report = sidecar.decode(capture, tmp_path/"out")
    assert report["instanced_rows"] == report["dynamic_review_rows"] == 2
    rows = sidecar.load(tmp_path/"out/instanced_static_models.json")
    assert [r["RecordSlot"] for r in rows] == [0, 1]
    assert all(r["ModelScale"] == dict(X=4, Y=4, Z=4) for r in rows)
    assert all(r["RotationQuaternion"]["W"] == 1 for r in rows)
    requests = sidecar.load(tmp_path/"out/instanced_model_requests.json")
    assert len(requests) == 1 and requests[0]["InstanceCount"] == 2
    review = sidecar.load(tmp_path/"out/dynamic_review.json")
    assert review[1]["Model"] is None
    assert review[0]["RawFlags0x144"] == 0xdead and review[0]["ScaleCandidate0x14C"] == 1.25
    assert "ModelScale" not in review[0] and review[0]["PlacementSource"].endswith("_review")
    assert report["dynamic_null_model_rows"] == 1
    assert len(sidecar.load(tmp_path/"out/instanced_static_models.json")) == 2
    with pytest.raises(ValueError, match="must be new"):
        sidecar.decode(capture, tmp_path/"out")


@pytest.mark.parametrize("mutation,pattern", [
    ("gap", "unowned"), ("overlap", "overlapping"), ("copy", "count copy"),
    ("truncated", "size mismatch"), ("hash", "hash mismatch"), ("sha1", "SHA1 mismatch"),
    ("outside", "escapes"), ("stride", "stride mismatch"),
    ("model", "identity pointer"), ("model_hash", "header identity"),
    ("dynamic_copy", "dynamic count"), ("dynamic_model", "identity missing"),
    ("incomplete", "incomplete"), ("root", "root pointer"),
])
def test_rejects_corrupt_evidence_without_publishing(tmp_path, mutation, pattern):
    capture, doc = fixture(tmp_path/"source")
    inst = doc["instanced"]
    cluster_path = capture.parent/"clusters.bin"
    if mutation in ("gap", "copy"):
        c = bytearray(cluster_path.read_bytes())
        struct.pack_into("<I", c, 16, 1)
        if mutation == "gap": struct.pack_into("<I", c, 20, 1)
        cluster_path.write_bytes(c)
    elif mutation == "overlap":
        cluster_path.write_bytes(cluster_path.read_bytes()*2)
        inst["model_groups"][0]["clusters_capture"]["bytes"] = 104
        g = bytearray((capture.parent/"groups.bin").read_bytes()); struct.pack_into("<I", g, 64, 2)
        (capture.parent/"groups.bin").write_bytes(g)
    elif mutation == "truncated": cluster_path.write_bytes(b"short")
    elif mutation == "hash": inst["header"]["sha256"] = "0"*64
    elif mutation == "sha1": inst["header"]["sha1"] = "0"*40
    elif mutation == "outside": inst["header"]["file"] = "../outside.bin"
    elif mutation == "stride": inst["resources"]["instances"]["stride"] = 24
    elif mutation == "model": inst["model_groups"][0]["model"]["address"] = "0x40001"
    elif mutation == "model_hash": inst["model_groups"][0]["model"]["name_hash60"] = "0x124"
    elif mutation == "dynamic_copy": doc["dynamic_review"]["count_copy"] = 1
    elif mutation == "dynamic_model": doc["dynamic_review"]["models"] = []
    elif mutation == "incomplete": doc["complete"] = False
    elif mutation == "root": inst["header"]["pointer"] = "0x10001"
    save(capture, doc)
    with pytest.raises(ValueError, match=pattern):
        sidecar.decode(capture, tmp_path/"out")
    assert not (tmp_path/"out").exists()


@pytest.mark.parametrize("q", [(0, 0, 0, 0), (math.nan, 0, 0, 1), (math.inf, 0, 0, 1)])
def test_rejects_invalid_scaled_quaternions(tmp_path, q):
    capture, _ = fixture(tmp_path/"source", [(*q, 1, 2, 3)])
    with pytest.raises(ValueError, match="nonfinite|zero scaled"):
        sidecar.decode(capture, tmp_path/"out")


@pytest.mark.parametrize("q", [(0, 0, math.sqrt(.5), math.sqrt(.5)), (0, math.sqrt(.5), 0, math.sqrt(.5)),
                               (0, -math.sqrt(.5), 0, math.sqrt(.5)), (.5, .5, .5, .5)])
def test_euler_reconstructs_unit_quaternion_matrix(q):
    x, y, z = map(math.radians, sidecar.euler_xyz(q))
    sx, cx, sy, cy, sz, cz = math.sin(x), math.cos(x), math.sin(y), math.cos(y), math.sin(z), math.cos(z)
    expected = [[cz*cy, cz*sy*sx-sz*cx, cz*sy*cx+sz*sx],
                [sz*cy, sz*sy*sx+cz*cx, sz*sy*cx-cz*sx], [-sy, cy*sx, cy*cx]]
    assert max(abs(a-b) for ra, rb in zip(expected, sidecar.matrix(q)) for a, b in zip(ra, rb)) < 1e-7


def test_legacy_schema_reads_bytes_not_predecoded_rows(tmp_path):
    capture, doc = fixture(tmp_path/"source")
    legacy = dict(doc["instanced"], schema="superterrain-bo4-instanced-v1")
    legacy["model_groups"][0]["model"]["name"] = None
    save(capture, legacy)
    sidecar.decode(capture, tmp_path/"out")
    rows = sidecar.load(tmp_path/"out/instanced_static_models.json")
    assert len(rows) == 2 and rows[0]["Name"] == "xmodel_123" and not rows[0]["NameResolved"]
    assert sidecar.load(tmp_path/"out/dynamic_review.json") == []


def test_absent_instancing_root_is_explicit_and_preserves_dynamic_review(tmp_path):
    capture, doc = fixture(tmp_path/"source")
    doc["instanced"] = {"absent": True, "instance_count": 0, "model_group_count": 0}
    gfx = bytearray((capture.parent/"gfxworld.bin").read_bytes())
    struct.pack_into("<Q", gfx, 0x470, 0)
    (capture.parent/"gfxworld.bin").write_bytes(gfx)
    save(capture, doc)
    report = sidecar.decode(capture, tmp_path/"out")
    assert report["instanced_rows"] == 0 and report["dynamic_review_rows"] == 2


def test_empty_dynamic_table_stays_empty(tmp_path):
    capture, doc = fixture(tmp_path/"source")
    dynamic = doc["dynamic_review"]
    dynamic.update(count=0, count_copy=0, models=[])
    dynamic["table"].update(bytes=0, status="empty")
    (capture.parent/"dynamic.bin").write_bytes(b"")
    clip = bytearray((capture.parent/"clipmap.bin").read_bytes())
    struct.pack_into("<II", clip, 0x148, 0, 0)
    (capture.parent/"clipmap.bin").write_bytes(clip)
    save(capture, doc)
    assert sidecar.decode(capture, tmp_path/"out")["dynamic_review_rows"] == 0


def legacy_inventory(root, model):
    raw = bytearray(32)
    struct.pack_into("<Q", raw, 0, 0x123)  # Slot 0 occupied, slot 1 free and terminates.
    (root/"pool.bin").write_bytes(raw)
    pool = {"pool_index": 4, "pool_pointer": "0x40000", "asset_size": 16, "capacity": 2,
            "loaded": 1, "occupancy_verified": True, "headers_stable": True, "descriptor_stable": True,
            "free_head": "0x40010", "bytes": 32, "file": "pool.bin",
            "sha256": sidecar.hashlib.sha256(raw).hexdigest(), "assets": [dict(model, slot=0)]}
    inventory = root/"inventory.json"
    inventory.write_text(json.dumps({"pools": [pool]}))
    return inventory, pool


def test_legacy_dynamic_inventory_checks_raw_allocation_and_hashes(tmp_path):
    capture, doc = fixture(tmp_path/"source")
    legacy = dict(doc["instanced"], schema="superterrain-bo4-instanced-v1")
    save(capture, legacy)
    dynamic_path = capture.parent/"dynamic_capture.json"
    dynamic = dict(doc["dynamic_review"], schema="superterrain-bo4-dynamic-definitions-v1")
    dynamic_path.write_text(json.dumps(dynamic))
    inventory, pool = legacy_inventory(capture.parent, dynamic["models"][0])
    report = sidecar.decode(capture, tmp_path/"out", dynamic_path, inventory)
    assert report["dynamic_review_rows"] == 2 and report["legacy_model_inventory_sha256"]
    assert report["legacy_model_pool_evidence"]["pool.bin"]["bytes"] == 32
    pool["free_head"] = "0x40000"  # Claimed model now in free chain; raw qword is not a valid next pointer.
    inventory.write_text(json.dumps({"pools": [pool]}))
    with pytest.raises(ValueError, match="free chain"):
        sidecar.decode(capture, tmp_path/"bad", dynamic_path, inventory)
    assert not (tmp_path/"bad").exists()


def test_decoder_cli_executes_saved_capture(tmp_path):
    import subprocess
    import sys
    capture, _ = fixture(tmp_path/"source")
    result = subprocess.run([sys.executable, str(SPEC.origin), "--capture", str(capture),
                             "--output", str(tmp_path/"cli")], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["instanced_rows"] == 2
    assert sidecar.load(tmp_path/"cli/additional_placements_report.json")["complete"]


@pytest.mark.parametrize("source,expected", [
    ("*doorframe_single_4.map_psh7ma2cqrgytjnmi6llllbdbn_16", "doorframe_single_4"),
    ("%2Adoorframe_single_4.map_build_16", "doorframe_single_4"),
    ("%2adoorframe_single_4.MAP_build_16", "doorframe_single_4"),
    ("*_zm_silver_terrain_vista.map_a_16", "_zm_silver_terrain_vista"),
    ("p8_wmd_generator", "p8_wmd_generator"),
    ("xmodel_adb096a827c177f", "xmodel_adb096a827c177f"),
    ("ordinary.map_name", "ordinary.map_name"),
    ("*x.maple", "%2Ax.maple"), ("*.map_bad", "%2A.map_bad"),
    ("*folder/thing.map_id", "folder%2Fthing"),
    ("*stairs.map_a", "stairs"), ("*stairs.map_b", "stairs"),
    ("*stairs.map", "stairs"), ("*stairs.map_extra.map_other", "stairs"),
    ('a%<>:"/\\|?*\x00\x1f', 'a%25%3C%3E%3A%22%2F%5C%7C%3F%2A%00%1F'),
    ("İモデル/é", "İモデル%2Fé"), ("*İモデル.MAP_tail", "İモデル"),
    ("splm/Tree", "splm_Tree"), ("SpLm/Tree/Branch", "splm_Tree%2FBranch"),
    ("SPLM/İモデル%2Fé", "splm_İモデル%252Fé"),
    ("*SpLm/Tree.MAP_variant", "splm_Tree"),
    ("%2ASPLM/Tree.map", "splm_Tree"),
    ("splm/", "splm_"), ("splm_/Tree", "splm_%2FTree"),
    ("splm%2FTree", "splm%252FTree"), ("splm%2fTree", "splm%252fTree"),
    ("splm_Tree", "splm_Tree"), ("x/splm/Tree", "x%2Fsplm%2FTree"),
    ("splm/Tree%<>:\"\\|?*\x00\x1f", "splm_Tree%25%3C%3E%3A%22%5C%7C%3F%2A%00%1F"),
])
def test_file_stem_matches_native_naming_vectors(source, expected):
    # Same contract and core vectors as tests/shared/native/model_export_naming_test.cpp.
    assert sidecar.model_file_stem(source) == expected


@pytest.mark.parametrize('source,expected', [
    ('*folder/door.MAP_variant_16', 'folder%2Fdoor'),
    ('SpLm/Tree/Branch%2F', 'splm_Tree%2FBranch%252F'),
    ('splm%2FTree', 'splm%252FTree'),
])
def test_all_published_model_names_are_normalized_and_source_is_exact(tmp_path, source, expected):
    capture, doc = fixture(tmp_path/"source")
    doc["instanced"]["model_groups"][0]["model"]["name"] = source
    doc["dynamic_review"]["models"][0]["name"] = source
    save(capture, doc)
    sidecar.decode(capture, tmp_path/"out")
    static = sidecar.load(tmp_path/"out/instanced_static_models.json")
    requests = sidecar.load(tmp_path/"out/instanced_model_requests.json")
    review = sidecar.load(tmp_path/"out/dynamic_review.json")
    for row in [*static, *requests, review[0]["Model"]]:
        assert row["Name"] == expected
        assert row["SourceName"] == source
    assert len(static) == 2 and requests[0]["InstanceCount"] == 2
