"""Native collision authority and editable publication regressions."""
import hashlib
import json
from pathlib import Path
import sys
import struct

import numpy as np
import pytest

TOOLS = Path(__file__).resolve().parents[3]/'tools'
sys.path.insert(0, str(TOOLS))
import tool_bootstrap
tool_bootstrap.activate(TOOLS/'tool_bootstrap.py')
from bo4_native_planes import native_equations, partition_native
from build_bo4_brush_hulls import build
from bo4_brush_geometry import serialize_piece, publish_groups
from bo4_prefab_layout import prefab_relative_path
from export_bo4_radiant_brushes import export
from verify_bo4_brush_geometry import verify
from decode_bo4_model_physics import decode as decode_physics
from export_bo4_model_physics_map import export as export_physics
from test_bo4_brush_export import types, REFERENCE
from test_visual_materials import resolver


def test_native_slanted_plane_survives_rounded_vertex_disagreement():
    eq = native_equations([-1, -1, -1, 1, 1, 1], [[1, 1, 0, .99999]])
    parts, cert = partition_native(eq)
    points, planes = parts[0]
    assert not cert['partitioned']
    assert max(points[:, 0]+points[:, 1]) == pytest.approx(.99999)
    assert any(np.allclose(p, [2**-.5, 2**-.5, 0, .99999/2**.5]) for p in planes)
    body, check = serialize_piece(points, planes, np.eye(4), 'clip_player', [], '000_Global', 0)
    assert check['serialized_plane_error'] <= 1e-6
    assert 'clip_player' in body


def test_native_split_has_exact_complementary_volume_and_no_fitted_exterior():
    # A clipped cube has seven active faces; force splitting at six for a small fixture.
    eq = native_equations([-1, -1, -1, 1, 1, 1], [[1, 1, 0, 1]])
    parts, cert = partition_native(eq, limit=6)
    assert cert['partitioned'] and cert['exact_volume_sum']
    assert cert['complementary_halfspace_cuts'] and cert['positive_exact_volumes']
    assert int(cert['source_volume_numerator'])/int(cert['source_volume_denominator']) == 7
    assert all(len(p) <= 6 for _, p in parts)
    for points, planes in parts:
        assert np.max(points@eq[:, :3].T-eq[:, 3]) <= 1e-12
        # Every exterior remains a native plane; new internal planes are axial cuts.
        assert all(np.count_nonzero(p[:3]) == 1 or np.allclose(p, eq[-1]/np.linalg.norm(eq[-1, :3])) for p in planes)


def test_redundant_and_invalid_native_constraints():
    eq = native_equations([-1, -1, -1, 1, 1, 1], [[1, 0, 0, 2], [1, 0, 0, 1]])
    parts, cert = partition_native(eq)
    assert len(parts[0][1]) == 6 and cert['exact_redundant_plane_removal']
    with pytest.raises(ValueError):
        partition_native(native_equations([-1, -1, -1, 1, 1, 1], [[1, 0, 0, -2]]))
    with pytest.raises(ValueError):
        native_equations([0, 0, 0, 0, 1, 1], [])


def test_baseline_is_opt_in_and_does_not_mask_other_contents():
    t = types()
    # The generic category fixture assigns bit 1 to a synthetic clip; native baseline does not.
    t.contents = {n: (0x100000 if b == 1 else b) for n, b in t.contents.items()}
    assert t.choose(1, [0])['visual_required']
    baseline = t.choose_editable(1, [0])
    assert baseline['material'] == 'caulk_shadow'
    assert baseline['original_visual_required']
    assert baseline['role'] == 'baseline_solids'
    assert t.choose(1, [0])['visual_required']  # Cached raw choice unchanged.
    assert t.choose_editable(0x40000001, [0])['visual_required']
    assert prefab_relative_path('fixture_world_baseline_solids.map').as_posix().startswith('brushes/baseline_solids/')
    assert prefab_relative_path('fixture_inline_models_placement_review.map').parts[0] == 'review'
    assert prefab_relative_path('fixture_model_physics_placement_review.map').parts[0] == 'review'


def test_pipeline_uses_native_sides_without_a_vertex_file(tmp_path):
    source = tmp_path/'source'; source.mkdir()
    side = source/'sides.bin'
    # The native source retains both constraints. Normal publication applies
    # the approved compiler cleanup and records the removed face.
    side.write_bytes(np.array([1, .0001, 0, 1.00005, 0], dtype='<f4').tobytes())
    doc = dict(summary={'ownership': {'all_brushes_owned': True}},
        brush_sides={'file': side.name}, sources={side.name: {'sha256': hashlib.sha256(side.read_bytes()).hexdigest()}},
        models=[{'index': 0, 'brush_indices': [0]}], entities=[],
        brushes=[dict(index=0, model_indices=[0], coordinate_space='world', contents_raw='0x1',
            vertex_start=0, vertex_count=8, side_start=0, side_count=1, bounds=[-1, -1, -1, 1, 1, 1])])
    (source/'collision_data.json').write_text(json.dumps(doc))
    build(source)
    hulls = json.loads((source/'brush_hulls.json').read_text())
    assert hulls['summary']['captured_vertex_hulls_used'] is False
    t = types(); t.contents = {n: (0x100000 if b == 1 else b) for n, b in t.contents.items()}
    choice = dict(t.choose_editable(1, [0]), brush_index=0)
    out = tmp_path/'output'
    report = export(source, out, 'fixture', {'rows': [choice]})
    assert report['summary']['source_brush_instances'] == 1
    assert report['rows'][0]['face_count'] == 6
    assert report['rows'][0]['compile_safety']['applied'] is True
    assert report['rows'][0]['compile_safety']['duplicate_faces_removed'] == 1
    assert len(hulls['hulls'][0]['pieces'][0]['equations']) == 7
    assert verify(out, [report], REFERENCE)['geometry_verified']
    side.write_bytes(b'changed')
    with pytest.raises(ValueError, match='sides changed'):
        build(source)


def test_editable_sections_preserve_winding_attributes_and_material(tmp_path):
    r = resolver(tmp_path)
    # 1,026 source triangles exercise the 1,024-triangle section boundary.
    r.triangles = np.tile(r.triangles, (513, 1))
    r.points = r.positions[r.triangles]
    r.surface_ids = np.zeros(1026, dtype=int)
    r.material_ids = np.zeros(1026, dtype=int)
    r.by_owner = {0: np.arange(1026)}
    progress = []
    report = r.publish_patches(tmp_path, 'fixture', [], editable=True,
                               progress=lambda saved, total: progress.append((saved, total)))
    assert report['summary']['exported_triangles'] == 1026
    assert len(report['prefabs']) == 2
    assert all(p.startswith('prefabs/editable/') for p in report['prefabs'])
    assert sorted(p['source_triangles'] for p in report['prefabs'].values()) == [2, 1024]
    assert all(p['verification']['status'] == 'passed' for p in report['prefabs'].values())
    assert all(p['collision'] == 'nonColliding' for p in report['prefabs'].values())
    assert progress[-1] == (1026, 1026)
    assert all(a[0] < b[0] for a, b in zip(progress, progress[1:]))


@pytest.mark.parametrize('side_plane,check_dense', [
    ([1, .0001, 0, 1.00005], False), ([1, 1, 0, 1], True)])
def test_model_native_count_byte_and_low_u16_filter_survive_to_map(tmp_path, side_plane, check_dense):
    blob = bytearray()
    def span(data):
        offset = len(blob); blob.extend(data)
        return dict(pointer=hex(0x100000+offset), bytes=len(data), byte_offset=offset,
                    status='captured_stable', file='model_physics.bin')
    points = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype='<f4')
    vr = span(points.tobytes())
    sr = span(struct.pack('<4fI', *side_plane, 0xabcd0000))
    bh = bytearray(64)
    struct.pack_into('<2Q', bh, 0, int(sr['pointer'], 16), int(vr['pointer'], 16))
    struct.pack_into('<3fI3f', bh, 16, -1, -1, -1, 1, 1, 1, 1)
    struct.pack_into('<HBB', bh, 56, 8, 1, 0x80)
    br = span(bh)
    table = span(struct.pack('<2Q', int(br['pointer'], 16), 0))
    listing = span(struct.pack('<IIQ8x', 1, 1, int(table['pointer'], 16)))
    root = span(struct.pack('<Q24x', int(listing['pointer'], 16)))
    header = bytearray(336); struct.pack_into('<Q', header, 0x60, int(root['pointer'], 16))
    instance = bytearray(96); struct.pack_into('<Q', instance, 0, 0x200000)
    struct.pack_into('<9f', instance, 24, *np.eye(3).ravel())
    struct.pack_into('<6f', instance, 60, -1, -1, -1, 1, 1, 1)
    entry = dict(index=0, kind='brush', brush_pointer=br['pointer'], primitive_pointer='0x0',
                 header=br, vertices=vr, sides=sr, vertex_count=8, side_count=1)
    doc = dict(schema='greyhound-bo4-model-physics-probe-v1', readback_unchanged=True,
        unresolved_references=0, header_file='headers.bin', instance_file='instances.bin',
        instance_stride=96, instance_count=1,
        models=[dict(pointer='0x200000', hash='0x123', slot=0, header_offset=0, header_bytes=336,
            physics=dict(status='captured', pointer=root['pointer'], root=root, list=listing,
                         entry_table=table, entry_count=1, entries=[entry]))])
    for name, data in [('model_physics.bin', blob), ('headers.bin', header), ('instances.bin', instance), ('clipmap_header.bin', b'')]:
        (tmp_path/name).write_bytes(data)
    (tmp_path/'model_physics_probe.json').write_text(json.dumps(doc))
    decode_physics(tmp_path)
    decoded = json.loads((tmp_path/'model_physics_data.json').read_text())
    brush = decoded['models'][0]['entries'][0]
    assert brush['raw_byte_3B'] == 0x80 and brush['side_count'] == 1
    assert brush['native_certificate']['authority'] == 'native_side_planes_and_axial_bounds'
    t = types(); t.contents = {n: (0x100000 if b == 1 else b) for n, b in t.contents.items()}
    report = export_physics(tmp_path, tmp_path/'output', 'fixture', t, np.array([[0, 1]]), editable=True)
    assert report['summary']['source_brush_instances'] == 1
    assert report['rows'][0]['material'] == 'caulk_shadow'
    assert len(report['rows'][0]['expected_planes']) == (7 if check_dense else 6)
    assert report['rows'][0]['compile_safety']['applied'] is True
    if not check_dense:
        return
    # The editable profile also applies the dense-hull threshold; zero keeps
    # the original partition when a caller explicitly disables that repair.
    parts, certificate = partition_native(native_equations(
        [-1, -1, -1, 1, 1, 1], [side_plane]), limit=6)
    brush['native_pieces'] = [dict(points=p.tolist(), equations=e.tolist()) for p, e in parts]
    brush['native_certificate'] = certificate
    (tmp_path/'model_physics_data.json').write_text(json.dumps(decoded))
    split = export_physics(tmp_path, tmp_path/'split', 'fixture', t,
                           np.array([[0, 1]]), editable=True, dense_pieces=1)
    assert len(parts) > 1 and split['summary']['brushes'] == 1
    assert split['summary']['dense_hulls_merged'] == 1
    unmerged = export_physics(tmp_path, tmp_path/'unmerged', 'fixture', t,
                              np.array([[0, 1]]), editable=True, dense_pieces=0)
    assert unmerged['summary']['brushes'] == len(parts)
    assert unmerged['summary']['dense_hulls_merged'] == 0


def test_export_removes_nearly_coincident_native_planes_by_default():
    # The extra plane almost coincides with +x; cod2map rejects such pairs, so the default export drops it
    # (and reports it), while optimize=False keeps the exact native planes.
    eq = native_equations([-1, -1, -1, 1, 1, 1], [[1, .0001, 0, 1.00005]])
    parts, _ = partition_native(eq)
    points, planes = parts[0]
    _, check = serialize_piece(points, planes, np.eye(4), 'caulk_shadow', [], '000_Global', 0)
    assert len(check['expected_planes']) == 6
    assert check['compile_safety']['duplicate_faces_removed'] == 1
    _, exact = serialize_piece(points, planes, np.eye(4), 'caulk_shadow', [], '000_Global', 0, optimize=False)
    assert len(exact['expected_planes']) == 7
    assert exact['compile_safety']['applied'] is False
    assert exact['compile_safety'].keys() == check['compile_safety'].keys()
    assert exact['compile_safety']['duplicate_faces_removed'] == 0
    assert exact['compile_safety']['sliver_faces_removed'] == 0


def test_prefab_map_basename_cannot_escape_output(tmp_path):
    with pytest.raises(ValueError, match='basename'):
        publish_groups(tmp_path, '../outside', '', [], [], 'group')
