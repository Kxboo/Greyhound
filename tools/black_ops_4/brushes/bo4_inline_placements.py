"""Prove translation-only inline placement from complete owner geometry.

Call ``prove_inline_placement(model, entities, source_points)`` with one decoded
clip/Gfx model, ALL decoded entities, and ONLY the vertices referenced by ALL
render triangles owned by that model (before material filtering/chunking).
Ownership and capture stability must already have been validated by the caller.
The result is JSON serializable. Apply ``source_points + result['translation']``
only when status is ``verified``; never promote the legacy placement_crosscheck.
The returned translation is always the authored origin or exactly zero, never
a displacement fitted from bounds. This proves an authored pose, not runtime
motion, an Euler convention, or arbitrary geometry inside a bounding box.
"""
from __future__ import annotations

import numpy as np


# Existing collision model join and inline bounds tolerances, in source units.
# A complete six-extrema match is required, rather than mere containment.
BOUNDS_TOLERANCE = .01
CLIP_JOIN_TOLERANCE = 1e-4


def _bounds_match(observed, expected):
    """Compare native float32 extrema against rounded tolerance endpoints.

    For example float32(518 + .01) is 518.010009765625. Rejecting that
    endpoint against a binary64 .01 would reject the intended native bound.
    Only exactly float32-representable observations receive endpoint rounding;
    no extra whole ULP, global epsilon, or position/translation adjustment is
    applied. Non-native numeric inputs retain the original strict comparison.
    """
    lower, upper = expected - BOUNDS_TOLERANCE, expected + BOUNDS_TOLERANCE
    with np.errstate(over='ignore', invalid='ignore'):
        native = observed.astype(np.float32).astype(float)
        rounded_lower = lower.astype(np.float32).astype(float)
        rounded_upper = upper.astype(np.float32).astype(float)
    use_rounding = bool(np.array_equal(observed, native)
                        and np.isfinite(rounded_lower).all() and np.isfinite(rounded_upper).all())
    if use_rounding:
        effective_lower = np.minimum(lower, rounded_lower)
        effective_upper = np.maximum(upper, rounded_upper)
    else:
        effective_lower, effective_upper = lower, upper
    return bool(np.all((observed >= effective_lower) & (observed <= effective_upper))), dict(
        policy='native_float32_rounded_tolerance_endpoints' if use_rounding else 'strict_binary64_tolerance',
        tolerance=BOUNDS_TOLERANCE,
        lower_endpoint_slack=(lower-effective_lower).tolist(),
        upper_endpoint_slack=(effective_upper-upper).tolist())


def _bounds(value):
    result = np.asarray(value, dtype=float)
    if (result.shape != (6,) or not np.isfinite(result).all()
            or np.any(result[:3] > result[3:])):
        raise ValueError('Expected finite ordered six-component bounds')
    return result


def prove_inline_placement(model, entities, source_points):
    """Return verified translation plus evidence, or unsupported with a reason.

    Required model keys: index (>0), clip_bounds, gfx_local_bounds,
    gfx_world_bounds. Required entity keys: model_index, index, origin, angles.
    All-zero gfx_world_bounds mean unavailable in this capture layout. When
    available, they must independently agree with local bounds + authored
    origin. Missing world bounds alone cannot establish a placement: the full
    owner geometry must uniquely match local bounds, or local bounds + origin.
    Nonzero rotations, repeated entities and distinguishable competing poses
    are unsupported. Invalid numeric/layout inputs raise ValueError.
    """
    owner = model['index']
    if not isinstance(owner, int) or isinstance(owner, bool) or owner <= 0:
        raise ValueError('Expected an inline model index greater than zero')
    local = _bounds(model['gfx_local_bounds'])
    clip = _bounds(model['clip_bounds'])
    world = _bounds(model['gfx_world_bounds'])
    points = np.asarray(source_points, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 3 or not len(points)
            or not np.isfinite(points).all()):
        raise ValueError('Expected nonempty finite Nx3 complete owner geometry')
    source = np.r_[points.min(0), points.max(0)]
    result = dict(schema='greyhound-bo4-inline-placement-proof-v1',
                  status='unsupported', model_index=owner,
                  bounds_tolerance=BOUNDS_TOLERANCE,
                  source_bounds=source.tolist(), gfx_local_bounds=local.tolist(),
                  gfx_world_bounds=world.tolist(), clip_bounds=clip.tolist(),
                  scope='authored translation only; runtime motion not applied')

    def reject(reason):
        return dict(result, reason=reason)

    join_error = float(np.max(np.abs(clip - local - [-1, -1, -1, 1, 1, 1])))
    result['clip_gfx_join_error'] = join_error
    if join_error > CLIP_JOIN_TOLERANCE:
        return reject('clip_gfx_bounds_join_unverified')
    rows = [row for row in entities if row.get('model_index') == owner]
    if len(rows) != 1:
        return reject('inline_owner_has_no_unique_authored_entity')
    entity = rows[0]
    origin = np.asarray(entity['origin'], dtype=float)
    angles = np.asarray(entity['angles'], dtype=float)
    if (origin.shape != (3,) or angles.shape != (3,)
            or not np.isfinite(np.r_[origin, angles]).all()):
        raise ValueError('Expected finite three-component entity origin/angles')
    result.update(entity_index=entity['index'], authored_origin=origin.tolist(),
                  authored_angles=angles.tolist())
    if np.any(angles != 0):
        return reject('inline_rotation_convention_not_verified')
    authored_world = local + np.tile(origin, 2)
    world_available = bool(np.any(world != 0))
    result['gfx_world_bounds_available'] = world_available
    if world_available:
        error = float(np.max(np.abs(world - authored_world)))
        result['gfx_world_bounds_translation_error'] = error
        matches, comparison = _bounds_match(world, authored_world)
        result['gfx_world_bounds_comparison'] = comparison
        if not matches:
            return reject('captured_world_bounds_conflict_with_authored_translation')
    local_error = float(np.max(np.abs(source - local)))
    source_error = float(np.max(np.abs(source - authored_world)))
    result.update(source_to_local_bounds_error=local_error,
                  source_to_authored_world_bounds_error=source_error)
    matches_local, local_comparison = _bounds_match(source, local)
    matches_world, world_comparison = _bounds_match(source, authored_world)
    result.update(local_bounds_comparison=local_comparison, authored_world_bounds_comparison=world_comparison)
    if not matches_local and not matches_world:
        return reject('complete_owner_bounds_match_neither_coordinate_space')
    if matches_local and matches_world:
        if np.any(origin != 0):
            return reject('coordinate_space_ambiguous')
        space, translation = 'identity', np.zeros(3)
    elif matches_local:
        space, translation = 'model_local', origin
    else:
        space, translation = 'authored_world', np.zeros(3)
    result.update(status='verified', source_coordinate_space=space,
                  translation=translation.tolist(),
                  placed_bounds=(source + np.tile(translation, 2)).tolist(),
                  proof_basis='complete owner extrema + clip/Gfx join + unique authored entity')
    return result
