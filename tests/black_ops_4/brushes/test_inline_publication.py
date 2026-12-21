"""Publication preserves proved inline translations and distinct legacy evidence."""
import copy
import re

import numpy as np
import pytest

from test_visual_materials import VisualResolver, resolver


ORIGIN = np.array([100., -200., 30.])
LOCAL = np.array([0., 0., 0., 64., 64., 0.])


@pytest.fixture(params=[False, True], ids=['raw', 'editable'])
def editable(request):
    return request.param


def _model(bounds=LOCAL, world=False):
    return dict(index=2, gfx_local_bounds=np.asarray(bounds).tolist(),
                clip_bounds=(np.asarray(bounds) + [-1, -1, -1, 1, 1, 1]).tolist(),
                gfx_world_bounds=(np.asarray(bounds) + np.tile(ORIGIN, 2)).tolist()
                if world else [0.] * 6)


def _entity(legacy=False):
    return dict(index=17, model_index=2, origin=ORIGIN.tolist(), angles=[0., 0., 0.],
                placement_crosscheck='agrees' if legacy else
                'world bounds unavailable or rotation not validated')


def _geometry(tmp_path, offset=(0., 0., 0.)):
    original = resolver(tmp_path, owner=2)
    return VisualResolver(original.positions + offset, original.uv,
                          original.triangles, original.owners, original.surface_ids,
                          original.material_ids, original.materials, original.map_hash,
                          colors=original.colors)


def _assert_published(root, report, expected_points, triangle_ids=(0, 1)):
    """Read actual MAP controls as well as the publisher's reopened verification."""
    assert report['summary']['exported_triangles'] == len(triangle_ids)
    actual = []
    published_ids = []
    for relative, prefab in report['prefabs'].items():
        assert prefab['model_index'] == 2 and prefab['entity_index'] == 17
        assert prefab['coordinates'] == 'world'
        assert prefab['verification']['reopened']
        assert prefab['verification']['status'] in ('passed', 'verified')
        published_ids.extend(prefab['source_triangle_ids'])
        text = (root / relative).read_text()
        actual.extend([list(map(float, value.split()))
                       for value in re.findall(r'^v (.*?) c ', text, re.M)])
    assert sorted(published_ids) == sorted(triangle_ids)
    actual = np.asarray(actual)
    expected = np.asarray(expected_points)
    np.testing.assert_allclose(actual.min(0), expected.min(0), atol=1e-7, rtol=0)
    np.testing.assert_allclose(actual.max(0), expected.max(0), atol=1e-7, rtol=0)
    for point in expected:
        assert np.any(np.all(np.isclose(actual, point, atol=1e-7, rtol=0), axis=1))


def test_verified_local_zero_world_bounds_translates_once(tmp_path, editable):
    visual = _geometry(tmp_path)
    model, entity = _model(), _entity()
    before = copy.deepcopy((model, entity))
    # Model lookup must use its index, rather than its list position.
    report = visual.publish_patches(tmp_path, 'zm_orange_fixture', [entity],
                                    editable=editable, models=[dict(model, index=99), model])
    proof = report['inline_placement_proofs']['2']
    assert proof['status'] == 'verified'
    assert proof['source_coordinate_space'] == 'model_local'
    assert proof['gfx_world_bounds_available'] is False
    assert proof['translation'] == ORIGIN.tolist()
    assert (model, entity) == before
    assert not report['omissions']
    _assert_published(tmp_path, report, visual.positions + ORIGIN)


def test_already_world_helper_wins_over_legacy_translation(tmp_path, editable):
    visual = _geometry(tmp_path, offset=ORIGIN)
    report = visual.publish_patches(tmp_path, 'zm_orange_fixture', [_entity(legacy=True)],
                                    editable=editable, models=[_model(world=True)])
    proof = report['inline_placement_proofs']['2']
    assert proof['status'] == 'verified'
    assert proof['source_coordinate_space'] == 'authored_world'
    assert proof['translation'] == [0., 0., 0.]
    assert 'publication_basis' not in proof
    _assert_published(tmp_path, report, visual.positions)


def test_complete_owner_geometry_proved_before_material_filtering(tmp_path, editable):
    original = _geometry(tmp_path)
    # The omitted material alone supplies the owner's maximum X. An unrelated,
    # unreferenced position must not participate in the placement evidence.
    positions = np.vstack([original.positions,
                           [[100., 0., 0.], [128., 0., 0.], [100., 32., 0.]],
                           [[1e6, 1e6, 1e6]]])
    visual = VisualResolver(positions, np.vstack([original.uv, np.zeros((4, 2))]),
                            [[0, 1, 2], [0, 2, 3], [4, 5, 6]], [2, 2, 2],
                            [0, 0, 1], [0, 0, 1],
                            original.materials + [dict(status='unresolved', hash='0x456',
                                                       reason='fixture_dependency_unavailable')])
    bounds = LOCAL.copy()
    bounds[3] = 128.
    report = visual.publish_patches(tmp_path, 'zm_orange_fixture', [_entity()],
                                    editable=editable, models=[_model(bounds)])
    proof = report['inline_placement_proofs']['2']
    assert proof['status'] == 'verified'
    assert proof['source_bounds'] == bounds.tolist()
    assert proof['translation'] == ORIGIN.tolist()
    assert report['summary']['source_triangles'] == 3
    assert report['summary']['omitted_triangles'] == 1
    assert any(row['reason'] == 'fixture_dependency_unavailable' and
               row['triangle_count'] == 1 for row in report['omissions'])
    _assert_published(tmp_path, report, original.positions + ORIGIN)


@pytest.mark.parametrize('invalid', ['two_entities', 'nonzero_angles'])
def test_unproved_entities_are_omitted_even_with_legacy_agreement(tmp_path, editable, invalid):
    visual = _geometry(tmp_path)
    entities = [_entity(legacy=True)]
    if invalid == 'two_entities':
        entities.append(dict(entities[0], index=18))
        reason = 'inline_owner_has_no_unique_authored_entity'
    else:
        entities[0]['angles'] = [0., 90., 0.]
        reason = 'inline_rotation_convention_not_verified'
    report = visual.publish_patches(tmp_path, 'zm_orange_fixture', entities,
                                    editable=editable, models=[_model()])
    assert report['summary']['exported_triangles'] == 0
    assert report['summary']['omitted_triangles'] == 2
    assert not report['prefabs']
    assert not list(tmp_path.rglob('*.map'))
    assert report['inline_placement_proofs']['2']['status'] == 'unsupported'
    assert report['inline_placement_proofs']['2']['reason'] == reason
    assert report['omissions'][0]['reason'] == reason


def test_existing_ix_bounds_crosscheck_fallback_has_distinct_basis(tmp_path, editable):
    # Reproduce IX's observed >.01 render/model mismatch without widening the
    # helper tolerance; the captured model/world translation still agrees.
    visual = _geometry(tmp_path, offset=(0., 0., .010000228881835938))
    report = visual.publish_patches(tmp_path, 'ix_fixture', [_entity(legacy=True)],
                                    editable=editable, models=[_model(world=True)])
    proof = report['inline_placement_proofs']['2']
    assert proof['status'] == 'unsupported'
    assert proof['reason'] == 'complete_owner_bounds_match_neither_coordinate_space'
    assert proof['source_to_local_bounds_error'] > proof['bounds_tolerance'] == .01
    assert proof['publication_basis'] == 'existing_captured_world_bounds_crosscheck'
    assert proof['published_translation'] == ORIGIN.tolist()
    assert 'translation' not in proof
    assert not report['omissions']
    _assert_published(tmp_path, report, visual.positions + ORIGIN)


def test_malformed_bounds_raise_even_with_legacy_agreement(tmp_path, editable):
    visual = _geometry(tmp_path)
    model = _model(world=True)
    model['gfx_local_bounds'] = [0., 0., 0., 64., 64.]  # Missing sixth component.
    with pytest.raises(ValueError, match='finite ordered six-component bounds'):
        visual.publish_patches(tmp_path, 'zm_orange_fixture', [_entity(legacy=True)],
                               editable=editable, models=[model])
    assert not list(tmp_path.rglob('*.map'))
