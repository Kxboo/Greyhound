"""Constants-only regression tests; no installed assets are written.

Set BO3_CONSTANTS_ROOT to opt into validation of all recorded installed targets.
Use pytest --basetemp on the export drive and Python -B on low-space machines.
"""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parents[3]
MODULE = REPO / 'tools/black_ops_4/materials/bo3_material_constants.py'
spec = importlib.util.spec_from_file_location('bo3_material_constants', MODULE)
planner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(planner)
CATALOGUE = json.loads(planner.RULES_PATH.read_text())

# Literal target expression witnesses, independent of the conversion code.
SNIPPETS = {
    'color_base': '''Color( "colorTint" )
{
    value = "srgb_to_linear( <colorTint> )"
}
''',
    'lit_base_stub': '''float2( "glossRange" )
{
    x = <glossRangeMin>
    y = <glossRangeMax>
}
''',
    'micro_tile_mix_base': '''Color( "colorTint1" )
{
    value = "srgb_to_linear( <colorTint1> )"
}
float2( "glossRange2" )
{
    x = <glossRangeMin2>
    y = <glossRangeMax2>
}
''',
    'specular_base': '''Color( "specColorTint" )
{
    value = "srgb_to_linear( <specColorTint> )"
}
''',
    'micro_tile_mix_advanced_base': '''Color( "specColorTint1" )
{
    value = "srgb_to_linear( <specColorTint1> )"
}
''',
    'lit_micro_tile_triple_mix_advanced': '''Color( "colorTint2" )
{
    value = "srgb_to_linear( <colorTint2> )"
}
Color( "specColorTint2" )
{
    value = "srgb_to_linear( <colorTint3> )"
}
float2( "glossRange3" )
{
    x = <glossRangeMin3>
    y = <glossRangeMax3>
}
''',
    'emissive_base': '''Color( "emissiveTint1" )
{
    value = "srgb_to_linear( <colorTint1> )"
}
''',
    'reveal_base': '''float1( "alphaRevealSoftEdge" )
{
    x = <alphaRevealSoftEdge>
}
float1( "alphaRevealRamp" )
{
    x = <alphaRevealRamp>
}
float2( "alphaRevealParms" )
{
    x = <alphaRevealSoftEdge>
    y = <alphaRevealRamp>
}
''',
}


@pytest.fixture
def traced_install(tmp_path, monkeypatch):
    """Small audited target fixtures; hashes also exercise changed-file refusal."""
    doc = copy.deepcopy(CATALOGUE)
    names = ['lit', 'lit_detail', 'lit_emissive', 'lit_decal_reveal',
             'lit_micro_tile_blend_plus', 'lit_micro_tile_triple_mix_advanced',
             'lit_decal_normal', 'glass', 'lit_multidetail_plus_cc']
    doc['targets'] = {n: doc['targets'][n] for n in names}
    used = {r for t in doc['targets'].values() for r in t['rules']}
    doc['rules'] = {r: doc['rules'][r] for r in used}
    files = {}
    for rule in doc['rules'].values():
        for output in rule['outputs']:
            ref = output['evidence']
            text = SNIPPETS[Path(ref['file']).stem]
            files[ref['file']] = text
            lines = [line.strip() for line in text.splitlines()]
            decl = ('Color' if rule['conversion'] == 'linear_to_srgb'
                    else rule['source_types'][0]) + '( "' + rule['source_name'] + '" )'
            ref['declaration_line'] = lines.index(decl) + 1
            ref['line'] = lines.index(ref['expression'], ref['declaration_line']) + 1
    awi = []
    for field in doc['fields'].values():
        field['evidence']['line'] = len(awi) + 1
        awi.append(field['evidence']['expression'])
    files['deffiles/material.awi'] = '\n'.join(awi) + '\n'
    for target in doc['targets'].values():
        files.setdefault(target['root'], '// fixture target\n')
        refs = {o['evidence']['file'] for r in target['rules']
                for o in doc['rules'][r]['outputs']}
        target['files'] = sorted(refs | {target['root'], 'deffiles/material.awi'})
    doc['files'] = {}
    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode('utf-8')
        path.write_bytes(data)
        doc['files'][relative] = {'sha256': hashlib.sha256(data).hexdigest()}
    monkeypatch.setattr(planner, '_catalogue', lambda: (doc, {'role': 'test_catalogue'}))
    return tmp_path, doc


def constant(kind, *values, raw=None):
    result = {'type': kind, 'values': list(values)}
    if raw is not None:
        result['raw_values'] = raw
    return result


def material(**constants):
    return {'constants': constants, 'constants_encoding': planner.ENCODING,
            'settings_confidence': planner.CONFIDENCE, 'source_kind': 'model_metadata'}


def plan(install, source, target='lit', **fields):
    return planner.plan_constants(source, dict(materialType=target, **fields), install[0])


def test_base_tint_native_width_padding_and_gloss(traced_install):
    source = material(colorTint=constant('float3', .0262413323, .0262413323, .0262413323,
                                        raw=['.0262413323'] * 3 + ['0']),
                      glossRange=constant('float2', 0, 6))
    before = copy.deepcopy(source)
    result = plan(traced_install, source)
    assert result['issues'] == []
    assert result['updates'] == {'colorTint': '0.176470994 0.176470994 0.176470994 1',
                                 'glossRangeMin': '0', 'glossRangeMax': '6'}
    assert result['missing_source_constants'] == []
    assert result['unmapped_source_constants'] == []
    assert result['rendering_verified'] is False
    assert source == before
    tint = next(t for t in result['transfers'] if t['source_name'] == 'colorTint')
    assert tint['alpha_origin'] == 'explicit_target_default_alpha_1'
    for witness in tint['evidence']:
        path = Path(witness['path'])
        assert hashlib.sha256(path.read_bytes()).hexdigest() == witness['sha256']
        assert path.read_text().splitlines()[witness['line'] - 1].strip() == witness['expression']


def test_effective_defaults_are_correctable_and_authored_alpha_survives(traced_install):
    source = material(colorTint=constant('float3', 0, 1, .0031308))
    fields = {'materialType': 'lit', 'colorTint': '1 1 1 0.27'}
    result = planner.plan_constants(source, fields, traced_install[0])
    assert not result['issues']
    assert result['updates']['colorTint'] == '0 1 0.040449936 0.27'
    assert result['transfers'][0]['alpha_origin'] == 'preserved_effective_target_alpha'
    assert fields['colorTint'] == '1 1 1 0.27'


def test_float4_alpha_is_source_data_and_matching_fields_are_not_updates(traced_install):
    source = material(colorTint=constant('float4', 1, 0, 0, .3))
    result = plan(traced_install, source, colorTint='1.000 0 0 0.3')
    assert not result['updates'] and not result['issues']
    assert result['transfers'][0]['alpha_origin'] == 'captured_float4'
    assert plan(traced_install, source, colorTint='1 0 0 1')['updates']['colorTint'] == '1 0 0 0.3'


def test_micro_layers_are_scoped_to_consuming_target(traced_install):
    source = material(colorTint1=constant('float3', 0, 0, 1),
                      glossRange2=constant('float2', 1, 8.5))
    mix = plan(traced_install, source, 'lit_micro_tile_blend_plus')
    assert not mix['issues']
    assert mix['updates'] == {'colorTint1': '0 0 1 1', 'glossRangeMin2': '1', 'glossRangeMax2': '8.5'}
    base = plan(traced_install, source, 'lit_detail')
    assert not base['updates']
    assert base['unmapped_source_constants'] == ['colorTint1', 'glossRange2']


def test_triple_specular_role_is_color_tint_3_not_spec_color_tint_2(traced_install):
    result = plan(traced_install, material(
        colorTint2=constant('float4', 1, 0, 0, .6),
        specColorTint2=constant('float3', .21404114048223255, 0, 1),
        glossRange3=constant('float2', 2, 12)), 'lit_micro_tile_triple_mix_advanced')
    assert not result['issues']
    assert result['updates'] == {'colorTint2': '1 0 0 0.6', 'colorTint3': '0.5 0 1 1',
                                 'glossRangeMin3': '2', 'glossRangeMax3': '12'}
    assert 'specColorTint2' not in result['updates']


def test_emissive_source_does_not_alias_layer_source(traced_install):
    source = material(emissiveTint1=constant('float3', 0, .21404114048223255, 1),
                      colorTint1=constant('float3', 1, 0, 0))
    result = plan(traced_install, source, 'lit_emissive')
    assert result['updates']['colorTint1'] == '0 0.5 1 1'
    assert result['unmapped_source_constants'] == ['colorTint1']
    mix = plan(traced_install, source, 'lit_micro_tile_blend_plus')
    assert mix['updates']['colorTint1'] == '1 0 0 1'
    assert mix['unmapped_source_constants'] == ['emissiveTint1']


def test_missing_reveal_is_nonfatal_and_never_writes_defaults(traced_install):
    result = plan(traced_install, material(), 'lit_decal_reveal')
    assert not result['issues'] and not result['updates']
    assert {'alphaRevealParms', 'alphaRevealSoftEdge', 'alphaRevealRamp'} <= set(result['missing_source_constants'])
    assert all(isinstance(n, str) for n in result['missing_source_constants'])
    empty = plan(traced_install, {'constants': {}, 'settings_confidence': 'unavailable'}, 'lit')
    assert not empty['issues'] and empty['missing_source_constants'] == ['colorTint', 'glossRange']


def test_reveal_packed_split_and_scalar_alternatives(traced_install):
    result = plan(traced_install, material(alphaRevealParms=constant('float2', .2, .7)),
                  'lit_decal_reveal')
    assert not result['issues']
    assert result['updates'] == {'alphaRevealSoftEdge': '0.2', 'alphaRevealRamp': '0.7'}
    assert result['missing_source_constants'] == ['colorTint', 'glossRange']
    scalars = plan(traced_install, material(alphaRevealSoftEdge=constant('float', .2),
                                          alphaRevealRamp=constant('float1', .7)), 'lit_decal_reveal')
    assert scalars['updates'] == result['updates']
    assert scalars['missing_source_constants'] == result['missing_source_constants']


def test_conflicting_reveal_representations_reject_entire_packed_vector(traced_install):
    result = plan(traced_install, material(alphaRevealParms=constant('float2', .2, .7),
                                          alphaRevealSoftEdge=constant('float', .3)),
                  'lit_decal_reveal')
    assert not result['updates'] and not result['transfers']
    assert result['issues'][0]['code'] == 'conflicting_source_constants'
    assert result['unmapped_source_constants'] == ['alphaRevealParms', 'alphaRevealSoftEdge']
    same = plan(traced_install, material(alphaRevealParms=constant('float2', .2, .7),
                                        alphaRevealSoftEdge=constant('float', .2)), 'lit_decal_reveal')
    assert not same['issues'] and len(same['transfers']) == 3


@pytest.mark.parametrize('bad', [
    constant('float3', 1, 1, 1, 0), constant('float2', 1, 1),
    constant('float3', float('nan'), 0, 0), constant('float3', float('inf'), 0, 0),
    constant('float3', -0.1, 0, 0), constant('float3', 2, 0, 0),
    constant('float3', True, 0, 0), constant('float3', 1, 0, 0, raw=['0', '0', '0', '0']),
])
def test_bad_source_colors_block_with_actual_dimensions(traced_install, bad):
    result = plan(traced_install, material(colorTint=bad))
    assert not result['updates'] and result['issues'][0]['code'] == 'invalid_constant'


@pytest.mark.parametrize('values', [(-1, 4), (1, 18), (8, 3)])
def test_gloss_bounds_and_order_do_not_clamp(traced_install, values):
    result = plan(traced_install, material(glossRange=constant('float2', *values)))
    assert not result['updates'] and result['issues']


@pytest.mark.parametrize('field,value', [('constants_encoding', 'srgb'),
                                        ('constants_encoding', None),
                                        ('settings_confidence', 'guessed')])
def test_unknown_encoding_or_binding_confidence_is_blocking(traced_install, field, value):
    source = material(colorTint=constant('float3', 1, 0, 0))
    source[field] = value
    result = plan(traced_install, source)
    assert not result['updates'] and result['issues']


@pytest.mark.parametrize('value', ['1 1 1', '1 1 1 nan', '1 1 1 2'])
def test_invalid_effective_target_alpha_is_not_overwritten(traced_install, value):
    result = plan(traced_install, material(colorTint=constant('float3', 1, 0, 0)), colorTint=value)
    assert not result['updates'] and result['issues']


def test_target_without_consumers_and_unknown_target_do_not_guess(traced_install):
    source = material(colorTint=constant('float3', 1, 0, 0),
                      glossRange=constant('float2', 0, 7), unk_constant_123=constant('float', 1))
    for target in ['lit_decal_normal', 'lit_custom', '../../lit', 'water_shore_nonflat']:
        result = plan(traced_install, source, target)
        assert not result['updates'] and not result['issues']
        assert result['unmapped_source_constants'] == sorted(source['constants'])


def test_changed_include_or_schema_blocks_all_updates(traced_install):
    root, doc = traced_install
    path = root / next(o['evidence']['file'] for r in doc['rules'].values()
                       if r['source_name'] == 'colorTint' for o in r['outputs'])
    path.write_text(path.read_text() + '\n#if UNVERIFIED\n#endif\n')
    result = plan(traced_install, material(colorTint=constant('float3', 1, 0, 0)))
    assert not result['updates'] and result['issues'][0]['code'] == 'target_evidence_unavailable'


def test_unapproved_equation_and_category_conflict_are_blocking(traced_install):
    root, doc = traced_install
    rule = next(r for r in doc['rules'].values() if r['source_name'] == 'colorTint')
    rule['conversion'] = 'sqrt'
    assert plan(traced_install, material())['issues']
    assert plan(traced_install, material(), materialCategory='Water')['issues'][0]['code'] == 'target_category_conflict'


def test_batch_reuses_shared_reads_but_rechecks_edits(traced_install, monkeypatch):
    root, doc = traced_install
    reads = []
    original = planner._read

    def counted(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(planner, '_read', counted)
    batch = planner.ConstantPlanner(root)
    source = material(colorTint=constant('float3', 0, .21404114048223255, 1))
    one = batch(source, {'materialType': 'lit'}, root)
    count = len(reads)
    assert one['updates']['colorTint'] == '0 0.5 1 1'
    assert batch(source, {'materialType': 'lit'}, root) == one
    assert len(reads) == count
    two = batch(source, {'materialType': 'lit_detail'}, root)
    assert not two['issues']
    assert len(reads) == count + 1  # only the additional target root, no shared rereads
    relative = next(o['evidence']['file'] for r in doc['rules'].values()
                    if r['source_name'] == 'colorTint' for o in r['outputs'])
    path = root / relative
    path.write_text(path.read_text() + '// edited\n')
    stale = batch(source, {'materialType': 'lit'}, root)
    assert not stale['updates'] and stale['issues'][0]['code'] == 'target_evidence_unavailable'
    assert len(reads) == count + 2
    with pytest.raises(ValueError, match='different BO3'):
        batch(source, {'materialType': 'lit'}, root / 'other')


def test_batch_change_during_plan_discards_result(traced_install, monkeypatch):
    root, doc = traced_install
    batch = planner.make_batch_planner(root)
    original = planner._convert

    def mutate(*args, **kwargs):
        value = original(*args, **kwargs)
        awi = root / 'deffiles/material.awi'
        awi.write_text(awi.read_text() + '// changed during conversion\n')
        return value

    monkeypatch.setattr(planner, '_convert', mutate)
    result = batch(material(colorTint=constant('float3', 0, 0, 1)), {'materialType': 'lit'})
    assert not result['updates'] and not result['transfers']
    assert result['issues'][0]['code'] == 'evidence_changed_during_plan'


def test_report_edits_cannot_mutate_batch_validation(traced_install):
    batch = planner.ConstantPlanner(traced_install[0])
    source = material(colorTint=constant('float3', 0, 0, 1))
    one = batch(source, {'materialType': 'lit'})
    one['evidence'][0]['role'] = 'edited-catalogue-evidence'
    one['evidence'][-1]['path'] = 'edited-report'
    one['transfers'][0]['evidence'][0]['line'] = 10000
    two = batch(source, {'materialType': 'lit'})
    assert two['evidence'][0]['role'] != 'edited-catalogue-evidence'
    assert two['evidence'][-1]['path'] != 'edited-report'
    assert two['transfers'][0]['evidence'][0]['line'] != 10000


def test_batch_revalidates_touched_but_unchanged_file(traced_install, monkeypatch):
    root, doc = traced_install
    batch = planner.ConstantPlanner(root)
    assert not batch(material(), {'materialType': 'lit'})['issues']
    path = root / 'deffiles/material.awi'
    info = path.stat()
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
    reads = []
    original = planner._read

    def counted(p):
        reads.append(p)
        return original(p)

    monkeypatch.setattr(planner, '_read', counted)
    assert not batch(material(), {'materialType': 'lit'})['issues']
    assert reads == [path]


@pytest.mark.parametrize('target', sorted(CATALOGUE['targets']))
def test_real_install_target_evidence_when_opted_in(target):
    root = os.environ.get('BO3_CONSTANTS_ROOT')
    if not root:
        pytest.skip('Set BO3_CONSTANTS_ROOT for the read-only installed evidence check')
    result = planner.plan_constants(material(), {'materialType': target}, root)
    assert result['issues'] == []
    assert result['updates'] == {}
    assert result['status'] == 'candidate'
