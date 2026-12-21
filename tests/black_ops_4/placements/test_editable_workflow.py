"""Verify the BO4 handoff never loses or misplaces source model instances."""
import copy
import json
from pathlib import Path
import struct
import sys
import types
import hashlib

import pytest

TOOLS = Path(__file__).resolve().parents[3] / 'tools'
sys.path.insert(0, str(TOOLS))
import tool_bootstrap
tool_bootstrap.activate(TOOLS / 'tool_bootstrap.py')
from publish_bo4_editable_workflow import publish, sort_rows, publish_model_prefabs, model_values, MAX_MODELS_PER_PREFAB
from publish_bo4_editable_workflow import stage_bo3_materials, MaterialStageError


def material_api(monkeypatch, runner):
    module = types.ModuleType('black_ops_4.materials.bo3_material_generator')
    module.run_workflow = runner
    monkeypatch.setitem(sys.modules, module.__name__, module)


def test_material_stage_runs_on_published_source_and_seals_files_and_guide(tmp_path, monkeypatch):
    capture, output = source_fixture(tmp_path)
    publish(capture, output)
    source = (output/'placements/source/static_models.json').read_bytes()
    bo3 = tmp_path/'read_only_bo3'
    def run(export_root, bo3_root=None):
        assert export_root == output.resolve() and bo3_root == bo3
        assert json.loads((export_root/'metadata/export_report.json').read_text())['editable_workflow']['source_accounting_verified']
        folder = export_root/'materials/bo3_generated'
        folder.mkdir(parents=True)
        for name in ('materials.gdt', 'report.json', 'conflicts.json', 'unmapped.json'):
            (folder/name).write_text('{}')
        return dict(status='staged', report=folder/'report.json', gdt=folder/'materials.gdt',
                    manifests={'conflicts': folder/'conflicts.json', 'unmapped': folder/'unmapped.json'}, counts={'materials': 1})
    material_api(monkeypatch, run)
    result = stage_bo3_materials(output, bo3_root=bo3)
    assert result['status'] == 'staged'
    report = json.loads((output/'metadata/export_report.json').read_text())
    for name in ('START_HERE.txt', 'materials/bo3_generated/materials.gdt', 'materials/bo3_generated/conflicts.json',
                 'materials/bo3_generated/unmapped.json', 'materials/bo3_generated/report.json'):
        assert report['embedded_data'][name]['sha256'] == hashlib.sha256((output/name).read_bytes()).hexdigest()
    assert (output/'placements/source/static_models.json').read_bytes() == source
    assert not bo3.exists()
    # The saved verifier checks generated material entries just like other sealed files.
    from verify_saved_export import verify
    report.update(schema='greyhound-bo4-brush-export-v1', prefabs={'START_HERE.txt': report['embedded_data']['START_HERE.txt']})
    (output/'metadata/export_report.json').write_text(json.dumps(report))
    assert verify(output/'metadata/export_report.json')['status'] == 'passed'
    (output/'materials/bo3_generated/materials.gdt').write_text('tampered')
    assert verify(output/'metadata/export_report.json')['status'] == 'failed'


@pytest.mark.parametrize('status', ['bo3_root_unavailable', 'no_source_materials'])
def test_material_no_output_is_explicit_and_preserves_verified_geometry(tmp_path, monkeypatch, status):
    capture, output = source_fixture(tmp_path)
    publish(capture, output)
    material_api(monkeypatch, lambda *a, **k: dict(status=status, report=None, gdt=None, manifests={}, counts={}))
    stage = stage_bo3_materials(output)
    assert stage['status'] == 'no_output' and stage['generator_status'] == status
    report = json.loads((output/'metadata/export_report.json').read_text())
    assert report['prefab_geometry_verified'] is True
    assert report['editable_workflow']['status'] == 'exported_with_review'


@pytest.mark.parametrize('result', [None, {'status': 'staged', 'counts': {'bad': -1}},
    {'status': 'staged', 'counts': {}, 'gdt': '../outside.gdt'},
    {'status': 'failed', 'counts': {}}])
def test_invalid_material_data_reports_material_stage_failure(tmp_path, monkeypatch, result):
    capture, output = source_fixture(tmp_path)
    publish(capture, output)
    material_api(monkeypatch, lambda *a, **k: result)
    with pytest.raises(MaterialStageError, match='BO3 material staging failed'):
        stage_bo3_materials(output)
    report = json.loads((output/'metadata/export_report.json').read_text())
    assert report['bo3_materials']['status'] == 'failed'
    assert report['editable_workflow']['status'] == 'exported_with_review'
    assert report['prefab_geometry_verified'] is True


def test_material_stage_requires_publication_and_can_be_disabled(tmp_path, monkeypatch):
    capture, output = source_fixture(tmp_path)
    calls = []
    material_api(monkeypatch, lambda *a, **k: calls.append(a))
    with pytest.raises(MaterialStageError, match='verified editable publication'):
        stage_bo3_materials(output)
    publish(capture, output)
    assert stage_bo3_materials(output, enabled=False)['status'] == 'disabled'
    assert not calls


@pytest.mark.parametrize('mode', ['enabled', 'disabled', 'failed'])
def test_editable_runtime_orders_publication_materials_and_final_verification(tmp_path, monkeypatch, mode):
    import export_brushes
    import publish_bo4_editable_workflow as workflow
    import verify_saved_export
    import bo4_brush_export
    capture, output = tmp_path/'capture', tmp_path/'output'
    (capture/'additional_placements').mkdir(parents=True)
    (capture/'additional_placements/additional_placement_capture.json').write_text('{}')
    runtime = tmp_path/'runtime'
    runtime.mkdir()
    (runtime/'manifest.json').write_text('{"files":{}}')
    monkeypatch.setattr(export_brushes, 'HERE', runtime)
    monkeypatch.setattr(export_brushes, 'write_progress', lambda *a: True)
    events = []
    disabled = mode == 'disabled'
    monkeypatch.setattr(bo4_brush_export, 'run', lambda *a, **k: events.append('brushes') or 0)
    def publish_stub(*args):
        events.append('publish')
        (output/'metadata').mkdir(parents=True)
        (output/'metadata/export_report.json').write_text(json.dumps(dict(prefab_geometry_verified=True,
            editable_workflow=dict(status='exported_with_review', source_accounting_verified=True))))
    monkeypatch.setattr(workflow, 'publish', publish_stub)
    def stage(path, bo3_root=None, enabled=True):
        assert path == output.resolve() and bo3_root == tmp_path/'bo3'
        assert enabled is not disabled
        events.append('materials')
        if mode == 'failed':
            raise MaterialStageError('Invalid generator data')
        return {'status': 'disabled' if disabled else 'staged'}
    monkeypatch.setattr(workflow, 'stage_bo3_materials', stage)
    monkeypatch.setattr(verify_saved_export, 'verify', lambda *a: events.append('verify') or {'status': 'passed'})
    args = ['export_brushes', '--game', 'bo4', '--profile', 'bo3_editable', '--capture', str(capture),
            '--output', str(output), '--bo3-root', str(tmp_path/'bo3')]
    if disabled:
        args.append('--no-bo3-materials')
    monkeypatch.setattr(sys, 'argv', args)
    assert export_brushes.main() == (1 if mode == 'failed' else 0)
    assert events == ['brushes', 'publish', 'materials'] + ([] if mode == 'failed' else ['verify'])
    if mode == 'failed':
        report = json.loads((output/'metadata/export_report.json').read_text())
        assert report['prefab_geometry_verified'] is True
        assert report['editable_workflow']['status'] == 'exported_with_review'
        assert report['bo3_materials']['status'] == 'failed'


@pytest.mark.parametrize('game,profile', [('bo4', 'bo3_editable'), ('cw', 'custom'), ('cw', 'bo3_editable')])
def test_rejected_rerun_preserves_existing_handoff_and_progress_bytes(tmp_path, monkeypatch, capsys, game, profile):
    import export_brushes
    capture, output = source_fixture(tmp_path)
    publish(capture, output)
    (capture/'radiant_progress.json').write_bytes(b'{"status":"exported_with_review","percent":100}\r\n')
    (capture/'radiant_error.log').write_bytes(b'Previous diagnostic retained.\r\n')
    before = {p.relative_to(output): p.read_bytes() for p in output.rglob('*') if p.is_file()}
    progress_calls = []
    monkeypatch.setattr(export_brushes, 'write_progress', lambda *a: progress_calls.append(a))
    # No packaged runtime is needed: rejecting an old output precedes its reads.
    monkeypatch.setattr(export_brushes, 'HERE', tmp_path/'absent_runtime')
    monkeypatch.setattr(sys, 'argv', ['export_brushes', '--game', game, '--profile', profile,
        '--capture', str(capture), '--output', str(output)])
    assert export_brushes.main() == 1
    assert 'Output already exists; use a new capture' in capsys.readouterr().err
    assert not progress_calls
    after = {p.relative_to(output): p.read_bytes() for p in output.rglob('*') if p.is_file()}
    assert after == before


def test_preflight_failure_does_not_claim_output_or_replace_capture_diagnostics(tmp_path, monkeypatch, capsys):
    import export_brushes
    capture, output = tmp_path/'capture', tmp_path/'output'
    capture.mkdir()
    (capture/'radiant_progress.json').write_bytes(b'{"stage":"Captured"}\r\n')
    (capture/'radiant_error.log').write_bytes(b'Original capture diagnostic.\r\n')
    before = {p.name: p.read_bytes() for p in capture.iterdir()}
    runtime = tmp_path/'runtime'
    runtime.mkdir()
    (runtime/'manifest.json').write_text('{"files":{"missing.py":"bad_digest"}}')
    monkeypatch.setattr(export_brushes, 'HERE', runtime)
    monkeypatch.setattr(sys, 'argv', ['export_brushes', '--game', 'bo4', '--profile', 'bo3_editable',
        '--capture', str(capture), '--output', str(output)])
    assert export_brushes.main() == 1
    assert 'Brush export preflight failed:' in capsys.readouterr().err
    assert not output.exists()
    assert {p.name: p.read_bytes() for p in capture.iterdir()} == before


def row(**changes):
    result = dict(Name='olive_trunk', SourceName='olive_trunk', ModelHash='0x12',
        Position=dict(X=12.345678, Y=-2048.000001, Z=0),
        RotationDegrees=dict(X=10, Y=20, Z=30), ModelScale=dict(X=.00001, Y=.00001, Z=.00001),
        RequiresSplineDeformation=False, SplineInstanceIndex=None)
    result.update(changes)
    return result


def source_fixture(tmp_path, rows=None):
    output = tmp_path/'export'
    capture = output/'diagnostics'
    rows = copy.deepcopy(rows if rows is not None else [row()])
    root = capture/'placements'
    root.mkdir(parents=True)
    header = bytearray(6832)
    struct.pack_into('<Q', header, 0, 0x123)
    struct.pack_into('<I', header, 0x1BC, len(rows))
    struct.pack_into('<QQ', header, 0x400, 0x20000, 0x30000)
    refs, transforms = bytearray(len(rows)*56), bytearray(len(rows)*64)
    for i, item in enumerate(rows):
        item.update(RecordSlot=i, TransformSlot=i, RotationDegrees=dict.fromkeys('XYZ', 0),
                    RotationQuaternion=dict(X=0,Y=0,Z=0,W=1),
                    BoundsMin=dict.fromkeys('XYZ',-1), BoundsMax=dict.fromkeys('XYZ',1))
        item['Position'] = dict(zip('XYZ',struct.unpack('<3f',struct.pack('<3f',*(item['Position'][a] for a in 'XYZ')))))
        scale = struct.unpack('<f',struct.pack('<f',item['ModelScale']['X']))[0]
        item['ModelScale'] = dict.fromkeys('XYZ',scale)
        item['SplineInstanceIndex'] = 1 if item['RequiresSplineDeformation'] else None
        struct.pack_into('<Q',refs,i*56,0x10000)
        struct.pack_into('<Q',refs,i*56+24,0x30000+i*64)
        struct.pack_into('<H',refs,i*56+0x2E,1 if item['RequiresSplineDeformation'] else 0xffff)
        struct.pack_into('<14fI',transforms,i*64,0,0,0,1,*item['Position'].values(),scale,-1,-1,-1,1,1,1,i)
    for filename, data in [('gfxworld_header.bin',header),('gfx_model_references.bin',refs),
                           ('gfx_model_transforms.bin',transforms),('model_headers.bin',struct.pack('<Q',0x12))]:
        (root/filename).write_bytes(data)
    docs = {
        'metadata/export_report.json': dict(schema='greyhound-bo4-brush-export-v2',
            status='exported_with_review', prefab_geometry_verified=True, map_name='zm_mansion',
            map_hash='0x123', prefabs={}, embedded_data={}),
        'placements/source/placement_report.json': dict(complete=True, placement_source_unchanged=True,
            map_hash='0x123', instances=len(rows), transform_references_bijective=True,
            reverse_reference_indices_match=True),
        'placements/source/static_models.json': rows,
        'diagnostics/placements/model_placement_capture.json': dict(map_hash='0x123', instance_count=len(rows),
            schema='greyhound-bo4-model-placement-capture-v1', readback_unchanged=True,
            reference_stride=56,transform_stride=64,reference_pointer='0x20000',transform_pointer='0x30000',
            reference_file='gfx_model_references.bin',transform_file='gfx_model_transforms.bin',
            models=[dict(pointer='0x10000',hash='0x12',name='olive_trunk',header_offset=0,header_bytes=8)]),
    }
    for name, doc in docs.items():
        path = output/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding='utf-8')
    return capture, output


def test_splines_are_never_placed_as_rigid_models_even_with_legacy_flags():
    rows = [row(), row(RequiresSplineDeformation=True), row(SplineInstanceIndex=4),
            row(Name='splm/source', SourceName='splm/source'), row(Name='splm%2Fsource', SourceName='')]
    before = copy.deepcopy(rows)
    groups = sort_rows(rows)
    assert len(groups['static_models']) == 1
    assert len(groups['spline_models']) == 4
    assert rows == before
    assert sorted(r['SourceRow'] for group in groups.values() for r in group) == list(range(len(rows)))


@pytest.mark.parametrize('name,source,expected,category', [
    ('SpLm/Tree', 'SpLm/Tree', 'splm_Tree', 'spline_models'),
    ('SpLm%2FTree', 'SpLm/Tree', 'splm_Tree', 'spline_models'),
    ('splm_Tree', 'SpLm/Tree', 'splm_Tree', 'spline_models'),
    ('splm_Tree', '*SpLm/Tree.map_variant', 'splm_Tree', 'spline_models'),
    ('SpLm%2FTree', '%2ASpLm/Tree.MAP_variant', 'splm_Tree', 'spline_models'),
    ('SPLM/Tree', None, 'splm_Tree', 'spline_models'),
    ('splm_Tree', None, 'splm_Tree', 'static_models'),
    ('splm_Tree', '', 'splm_Tree', 'static_models'),
    ('Tree', None, 'Tree', 'static_models'),
    ('splm_splm_Tree', 'splm/splm_Tree', 'splm_splm_Tree', 'spline_models'),
    ('splm%2FTree', None, 'splm%2FTree', 'spline_models'),
    ('splm%2fTree', '', 'splm%2fTree', 'spline_models'),
    ('splm%252FTree', 'splm%2FTree', 'splm%252FTree', 'static_models'),
    ('splm%2FTree', 'splm%2FTree', 'splm%252FTree', 'static_models'),
    ('splm_Tree', 'splm_Tree', 'splm_Tree', 'static_models'),
])
def test_spline_identity_and_percent_names_are_never_guessed(name, source, expected, category):
    item = row(Name=name, SplineInstanceIndex=65535)
    if source is None:
        del item['SourceName']
    else:
        item['SourceName'] = source
    original = copy.deepcopy(item)
    groups = sort_rows([item])
    assert groups[category][0]['Name'] == expected
    assert groups[category][0].get('SourceName') == original.get('SourceName')
    assert item == original


@pytest.mark.parametrize('metadata', [
    {'RequiresSplineDeformation': True}, {'SplineInstanceIndex': 3},
    {'PlacementSource': 'spline_deformed_identity_transform'},
])
def test_underscore_names_need_explicit_spline_evidence(metadata):
    item = row(Name='splm_Tree', SourceName='splm_Tree', **metadata)
    groups = sort_rows([item])
    assert len(groups['spline_models']) == 1
    assert groups['spline_models'][0]['Name'] == 'splm_Tree'


@pytest.mark.parametrize('raw_only', [False, True])
def test_normalized_spline_names_colliding_with_literal_names_require_review(raw_only):
    rows = [row(Name='splm%2FTree', SourceName='splm/Tree'),
            row(Name='splm_Tree', SourceName='splm_Tree')]
    if raw_only:
        for item in rows:
            item['Name'] = item.pop('SourceName')
    groups = sort_rows(rows)
    assert len(groups['review_models']) == 2
    assert not groups['static_models'] and not groups['spline_models']
    assert all('collides' in r['DeferredReason'] for r in groups['review_models'])


def test_prefixed_source_and_regular_basename_keep_separate_identities():
    rows = [row(Name='splm%2FTree', SourceName='splm/Tree'),
            row(Name='Tree', SourceName='Tree')]
    groups = sort_rows(rows)
    assert [r['Name'] for r in groups['spline_models']] == ['splm_Tree']
    assert [r['Name'] for r in groups['static_models']] == ['Tree']
    assert not groups['review_models']
    assert sum(map(len, groups.values())) == 2


@pytest.mark.parametrize('map_name', ['zm_mansion', 'zm_towers', 'mp_seaside', 'wz_escape'])
def test_generated_map_references_use_raw_identity_naming(tmp_path, map_name):
    # Exercise serialization directly as well as deferred classification: no
    # map-specific replacement or generic unquoting is allowed.
    rows = [row(Name='SpLm%2FTree', SourceName='SpLm/Tree', SourceRow=0),
            row(Name='splm%252FTree', SourceName='splm%2FTree', SourceRow=1),
            row(Name='splm_Tree_7', SourceName='splm_Tree_7', SourceRow=2)]
    prefabs = publish_model_prefabs(tmp_path, map_name, rows)
    text = '\n'.join((tmp_path/path).read_text() for path in prefabs)
    assert '"model" "splm_Tree_7"' in text
    assert '"model" "splm%252FTree"' in text
    assert '"model" "splm_Tree"' in text
    assert '"model" "SpLm%2FTree"' not in text


@pytest.mark.parametrize('source,name,expected,category', [
    ('SpLm/Tree', 'SpLm%2FTree', 'splm_Tree', 'spline_models'),
    ('SpLm/Tree', 'splm_Tree', 'splm_Tree', 'spline_models'),
    ('splm%2FTree', 'splm%252FTree', 'splm%252FTree', 'static_models'),
    ('splm_Tree', 'splm_Tree', 'splm_Tree', 'static_models'),
])
def test_verified_publication_normalizes_legacy_splines_and_keeps_literal_percent_identity(
        tmp_path, source, name, expected, category):
    capture, output = source_fixture(tmp_path, [row(Name=name, SourceName=source)])
    evidence_path = capture/'placements/model_placement_capture.json'
    evidence = json.loads(evidence_path.read_text())
    evidence['models'][0]['name'] = source
    evidence_path.write_text(json.dumps(evidence))
    original = (output/'placements/source/static_models.json').read_bytes()
    result = publish(capture, output)
    assert result['counts'][category] == 1
    assert (output/'placements/source/static_models.json').read_bytes() == original
    published = json.loads((output/f'placements/{category}.json').read_text())[0]
    assert published['Name'] == expected and published['SourceName'] == source
    unique = json.loads((output/'placements/unique_models.json').read_text())[0]
    assert unique['Name'] == expected and unique['SourceName'] == source
    maps = '\n'.join((output/path).read_text() for path in result['placement_prefabs'])
    if category == 'static_models':
        assert f'"model" "{expected}"' in maps
    else:
        assert result['placed_instances'] == 0 and not maps


def test_legacy_escaped_name_cannot_impersonate_literal_percent_source(tmp_path):
    capture, output = source_fixture(tmp_path, [row(Name='splm%2FTree', SourceName='splm%2FTree')])
    path = capture/'placements/model_placement_capture.json'
    evidence = json.loads(path.read_text())
    evidence['models'][0]['name'] = 'splm%2FTree'
    path.write_text(json.dumps(evidence))
    with pytest.raises(ValueError, match='row model name mismatch'):
        publish(capture, output)


def test_unsafe_and_nonuniform_placements_are_retained_with_reasons():
    rows = [row(ModelScale=dict(X=1,Y=2,Z=1)), row(Name='bad"\nentity'),
            row(Position=dict(X=float('nan'),Y=1,Z=2)), row(Name='../bad')]
    groups = sort_rows(rows)
    assert not groups['static_models']
    assert len(groups['review_models']) == len(rows)
    assert all(r['DeferredReason'] for r in groups['review_models'])


def test_bo3_angle_order_small_scale_and_precision():
    values = model_values(row())
    assert values['angles'] == '20 30 10'
    assert values['origin'] == '12.345678 -2048.000001 0'
    assert values['modelscale'] == '0.00001'


def test_conflicting_model_identities_and_zero_rounded_scales_require_review():
    groups = sort_rows([row(), row(ModelHash='0x13'),
        row(Name='tiny', ModelScale=dict.fromkeys('XYZ', 1e-12))])
    assert not groups['static_models']
    assert len(groups['review_models']) == 3
    assert 'collides' in groups['review_models'][0]['DeferredReason']


def test_spatial_sections_preserve_duplicate_instances_and_have_no_hidden_layers(tmp_path):
    rows = sort_rows([row() for _ in range(MAX_MODELS_PER_PREFAB+2)])['static_models']
    prefabs = publish_model_prefabs(tmp_path, 'zm_test', rows)
    assert sorted(p['instances'] for p in prefabs.values()) == [2, MAX_MODELS_PER_PREFAB]
    assert sorted(i for p in prefabs.values() for i in p['source_rows']) == list(range(len(rows)))
    for path in prefabs:
        text = (tmp_path/path).read_text()
        assert 'n2' in path
        assert 'flags active' in text
        assert 'hidden' not in text and 'ignore' not in text
        assert text.count('"classname" "misc_model"') == prefabs[path]['instances']


@pytest.mark.parametrize('bad', ['hash', 'count', 'incomplete'])
def test_mixed_or_incomplete_captures_cannot_publish(tmp_path, bad):
    capture, output = source_fixture(tmp_path)
    path = output/'placements/source/placement_report.json'
    doc = json.loads(path.read_text())
    doc[dict(hash='map_hash', count='instances', incomplete='complete')[bad]] = dict(hash='0x999', count=2, incomplete=False)[bad]
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        publish(capture, output)
    assert not (output/'metadata/editable_workflow.json').exists()
    assert not (output/'prefabs').exists()


def test_publish_seals_handoff_preserves_source_and_excludes_review_from_masters(tmp_path):
    capture, output = source_fixture(tmp_path, [row(),row(RequiresSplineDeformation=True)])
    original = (output/'placements/source/static_models.json').read_bytes()
    path = output/'metadata/export_report.json'
    report = json.loads(path.read_text())
    for name, kind in [('brushes/visual.map','explicit_uv_patch'), ('clips/clip.map','brush'),
                       ('brushes/traversal/ladder.map','brush'), ('brushes/non_colliding/reference.map','brush'),
                       ('review/triggers.map','brush')]:
        child = output/'prefabs'/name
        child.parent.mkdir(parents=True, exist_ok=True)
        child.write_text('iwmap 4\n')
        report['prefabs']['prefabs/'+name] = dict(geometry_kind=kind)
    path.write_text(json.dumps(report))
    result = publish(capture, output)
    assert result['source_accounting_verified']
    assert result['placed_instances'] == result['deferred_instances'] == 1
    assert result['world_geometry_converted_to_models'] is False
    assert (output/'placements/source/static_models.json').read_bytes() == original
    for master in result['masters'].values():
        text = (output/master).read_text()
        assert '/review/' not in text
        assert '_prefabs/black_ops_4/zm_mansion/' in text
    assert '/traversal/' not in (output/result['masters']['collision']).read_text()
    assert '/non_colliding/' not in (output/result['masters']['collision']).read_text()
    assert '/traversal/' in (output/result['masters']['tools']).read_text()
    report = json.loads(path.read_text())
    assert report['editable_workflow']['status'] == 'exported_with_review'
    assert 'metadata/editable_workflow.json' in report['embedded_data']
    assert 'placements/spline_models.json' in report['embedded_data']
    assert all(p in report['embedded_data'] for p in result['placement_prefabs'])
    with pytest.raises(ValueError, match='already published'):
        publish(capture, output)


@pytest.mark.parametrize('changed', ['duplicate_record','duplicate_transform','position','quaternion','euler','model','spline','truncated'])
def test_changed_native_evidence_cannot_be_sealed_as_verified(tmp_path, changed):
    capture, output = source_fixture(tmp_path,[row(),row()])
    path = output/'placements/source/static_models.json'
    rows = json.loads(path.read_text())
    if changed == 'duplicate_record': rows[1]['RecordSlot'] = 0
    elif changed == 'duplicate_transform': rows[1]['TransformSlot'] = 0
    elif changed == 'position': rows[1]['Position']['X'] += 1
    elif changed == 'quaternion': rows[1]['RotationQuaternion']['Z'] = .5
    elif changed == 'euler': rows[1]['RotationDegrees']['X'] = 30
    elif changed == 'model': rows[1]['ModelHash'] = '0x13'
    elif changed == 'spline': rows[1]['RequiresSplineDeformation'] = True
    else: (capture/'placements/gfx_model_transforms.bin').write_bytes(b'short')
    path.write_text(json.dumps(rows))
    with pytest.raises(ValueError,match='Static placement evidence'):
        publish(capture,output)
    assert not (output/'metadata/editable_workflow.json').exists()


def test_native_additional_capture_is_integrated_without_promoting_dynamic_definitions(tmp_path):
    from test_additional_placements import fixture
    capture, output = source_fixture(tmp_path,[row(),row()])
    path, doc = fixture(capture/'additional_placements')
    doc['map_hash'] = '0x123'
    header = bytearray((path.parent/'gfxworld.bin').read_bytes())
    struct.pack_into('<Q',header,0,0x123)
    (path.parent/'gfxworld.bin').write_bytes(header)
    path.rename(path.parent/'additional_placement_capture.json')
    (path.parent/'additional_placement_capture.json').write_text(json.dumps(doc))
    result = publish(capture,output)
    assert result['source_instances'] == result['placed_instances'] == 4
    assert result['source_additional_instances'] == result['dynamic_review_records'] == 2
    assert result['static_source_verification']['binary_transforms_verified']
    assert result['counts']['static_models'] == result['counts']['instanced_models'] == 2
    assert sum(p['instances'] for p in result['placement_prefabs'].values()) == 4
    assert any('/instanced_models/' in p for p in result['placement_prefabs'])


def test_native_pitch_pole_rule_preserves_exact_float32_source_quaternion(tmp_path):
    capture, output = source_fixture(tmp_path)
    path = output/'placements/source/static_models.json'
    rows = json.loads(path.read_text())
    q = [-.4999999403953552,-.5,-.5,.5000000596046448]
    rows[0]['RotationQuaternion'] = dict(zip('XYZW',q))
    rows[0]['RotationDegrees'] = dict(X=0,Y=-90,Z=-89.99999316981084)
    path.write_text(json.dumps(rows))
    binary = capture/'placements/gfx_model_transforms.bin'
    data = bytearray(binary.read_bytes())
    struct.pack_into('<4f',data,0,*q)
    binary.write_bytes(data)
    result = publish(capture,output)
    assert result['static_source_verification']['maximum_rotation_matrix_error'] < 2e-7
