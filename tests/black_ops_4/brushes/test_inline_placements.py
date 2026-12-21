"""Placement evidence must establish a unique translation without fitting one."""
import copy
import json
import os
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools/black_ops_4/brushes'))
from bo4_inline_placements import prove_inline_placement


def example(origin=(100., -200., 30.), world=True):
    local = np.array([-2., -3., -4., 5., 6., 7.])
    model = dict(index=2, gfx_local_bounds=local.tolist(),
                 clip_bounds=(local + [-1, -1, -1, 1, 1, 1]).tolist(),
                 gfx_world_bounds=(local + np.tile(origin, 2)).tolist() if world else [0.] * 6)
    entities = [dict(index=17, model_index=2, origin=list(origin), angles=[0., 0., 0.])]
    return model, entities, local.reshape(2, 3).copy()


@pytest.mark.parametrize('world', [False, True])
def test_complete_local_geometry_uses_exact_authored_origin(world):
    model, entities, points = example(world=world)
    before = copy.deepcopy((model, entities, points.tolist()))
    proof = prove_inline_placement(model, entities, points)
    assert proof['status'] == 'verified'
    assert proof['source_coordinate_space'] == 'model_local'
    assert proof['translation'] == entities[0]['origin']
    assert proof['gfx_world_bounds_available'] is world
    assert (model, entities, points.tolist()) == before
    json.dumps(proof, allow_nan=False)


@pytest.mark.parametrize('world', [False, True])
def test_source_geometry_already_in_authored_world_is_not_translated_twice(world):
    model, entities, points = example(world=world)
    points += entities[0]['origin']
    proof = prove_inline_placement(model, entities, points)
    assert proof['status'] == 'verified'
    assert proof['source_coordinate_space'] == 'authored_world'
    assert proof['translation'] == [0., 0., 0.]
    assert proof['placed_bounds'] == points.ravel().tolist()


def test_zero_origin_has_equivalent_identity_transform():
    model, entities, points = example(origin=(0., 0., 0.), world=False)
    proof = prove_inline_placement(model, entities, points)
    assert proof['status'] == 'verified'
    assert proof['source_coordinate_space'] == 'identity'
    assert proof['translation'] == [0., 0., 0.]


def test_small_nonzero_origin_cannot_choose_between_competing_transforms():
    model, entities, points = example(origin=(.005, 0., 0.), world=False)
    proof = prove_inline_placement(model, entities, points)
    assert proof['reason'] == 'coordinate_space_ambiguous'
    assert 'translation' not in proof


@pytest.mark.parametrize('change', ['offset', 'subset', 'oversized'])
def test_unknown_offset_or_partial_bounds_are_not_snapped(change):
    model, entities, points = example(world=False)
    if change == 'offset':
        points += [1., 2., 3.]
    elif change == 'subset':
        points[1, 0] -= 1.
    else:
        points[1, 0] += 1.
    proof = prove_inline_placement(model, entities, points)
    assert proof['reason'] == 'complete_owner_bounds_match_neither_coordinate_space'
    assert 'translation' not in proof


def test_conflicting_nonzero_world_bounds_are_not_ignored():
    model, entities, points = example()
    model['gfx_world_bounds'][0] += 1.
    proof = prove_inline_placement(model, entities, points)
    assert proof['reason'] == 'captured_world_bounds_conflict_with_authored_translation'


def test_clip_gfx_join_is_independent_required_evidence():
    model, entities, points = example(world=False)
    model['clip_bounds'][0] += .1
    assert prove_inline_placement(model, entities, points)['reason'] == 'clip_gfx_bounds_join_unverified'


@pytest.mark.parametrize('count', [0, 2])
def test_no_unique_entity_fails_closed(count):
    model, entities, points = example()
    entities = entities * count
    proof = prove_inline_placement(model, entities, points)
    assert proof['reason'] == 'inline_owner_has_no_unique_authored_entity'


@pytest.mark.parametrize('angle', [90., 360., 1e-8])
def test_rotation_is_not_inferred_from_symmetric_bounds(angle):
    model, entities, points = example()
    entities[0]['angles'][1] = angle
    assert prove_inline_placement(model, entities, points)['reason'] == 'inline_rotation_convention_not_verified'


@pytest.mark.parametrize('points', [[], [[0, 0]], [[0, 0, float('nan')]], [[0, 0, float('inf')]]])
def test_invalid_geometry_raises(points):
    model, entities, _ = example()
    with pytest.raises(ValueError):
        prove_inline_placement(model, entities, points)


@pytest.mark.parametrize('key,value', [('gfx_local_bounds', [0] * 5),
                                      ('gfx_world_bounds', [float('nan')] * 6),
                                      ('clip_bounds', [5, 0, 0, -5, 1, 1])])
def test_invalid_bounds_raise(key, value):
    model, entities, points = example()
    model[key] = value
    with pytest.raises(ValueError):
        prove_inline_placement(model, entities, points)


@pytest.mark.parametrize('key,value', [('origin', [0, 0]), ('angles', [0, float('inf'), 0])])
def test_invalid_entity_transform_raises(key, value):
    model, entities, points = example()
    entities[0][key] = value
    with pytest.raises(ValueError):
        prove_inline_placement(model, entities, points)


def test_known_surface_bias_does_not_fit_or_adjust_translation():
    model, entities, points = example(world=False)
    points[:, 2] += .0099
    proof = prove_inline_placement(model, entities, points)
    assert proof['status'] == 'verified'
    assert proof['translation'] == entities[0]['origin']
    points[:, 2] += .0002
    assert prove_inline_placement(model, entities, points)['status'] == 'unsupported'


@pytest.mark.parametrize('extent',[5.,518.,566.])
def test_native_float32_tolerance_endpoint_is_accepted_but_next_value_is_not(extent):
    model, entities, _ = example(world=False)
    local=np.array([-extent]*3+[extent]*3)
    model['gfx_local_bounds']=local.tolist()
    model['clip_bounds']=(local+[-1,-1,-1,1,1,1]).tolist()
    points=(local+[-.01,-.01,-.01,.01,.01,.01]).astype(np.float32).astype(float).reshape(2,3)
    before=points.copy()
    proof=prove_inline_placement(model,entities,points)
    assert proof['status']=='verified'
    assert proof['translation']==entities[0]['origin']
    assert proof['local_bounds_comparison']['policy']=='native_float32_rounded_tolerance_endpoints'
    np.testing.assert_array_equal(points,before)
    points[1,2]=float(np.nextafter(np.float32(points[1,2]),np.float32(np.inf)))
    assert prove_inline_placement(model,entities,points)['status']=='unsupported'


def test_float64_value_cannot_borrow_native_endpoint_rounding_slack():
    model,entities,points=example(world=False)
    # Not a captured float32 value, despite lying inside its rounded endpoint.
    points[1,2]=7.+.0100001
    proof=prove_inline_placement(model,entities,points)
    assert proof['status']=='unsupported'
    assert proof['local_bounds_comparison']['policy']=='strict_binary64_tolerance'


@pytest.mark.parametrize('owner', [0, -1, True, 2.5])
def test_only_inline_integer_owners_are_accepted(owner):
    model, entities, points = example()
    model['index'] = owner
    with pytest.raises(ValueError):
        prove_inline_placement(model, entities, points)


def test_saved_capture_extrema_witnesses():
    """Optional replay of fixtures generated outside the shared repository."""
    filename = os.environ.get('BO4_INLINE_FIXTURE')
    if not filename:
        pytest.skip('Set BO4_INLINE_FIXTURE to audit_inline.py extrema fixture JSON')
    rows = json.loads(Path(filename).read_text())
    assert rows
    for row in rows:
        actual = prove_inline_placement(row['model'], row['entities'], row['extrema_witnesses'])
        assert actual == row['expected']
