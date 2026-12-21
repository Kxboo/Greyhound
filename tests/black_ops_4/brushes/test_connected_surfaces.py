"""Exact cell topology and attributes, independent of renderer wiring."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import re
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools/black_ops_4/brushes'))
from bo4_connected_surfaces import build_connected_surfaces, render_connected_patch


def lattice(rows=4, columns=5, curved=True):
    xyz = np.array([(c * 1.125, r * 2.25, (c*c + r*c - r*r) / 32 if curved else 0)
                    for r in range(rows) for c in range(columns)])
    uv = np.array([(c / 8 - .25, r / 4 + .125)
                   for r in range(rows) for c in range(columns)])
    rgba = np.array([[(i * 13) % 256, (i * 27) % 256, 127, (i * 31) % 256]
                     for i in range(len(xyz))], dtype=np.uint8)
    tri = []
    for r in range(rows - 1):
        for c in range(columns - 1):
            a = r * columns + c
            b, d, e = a + 1, a + columns, a + columns + 1
            tri.extend([(d, b, a), (d, e, b)])
    return xyz, uv, np.array(tri), rgba


def oriented(t):
    a, b, c = map(int, t)
    return min((a, b, c), (b, c, a), (c, a, b))


def independent_coverage(result):
    actual = Counter()
    for patch in result.patches:
        for cell in patch.cell_triangles():
            actual[(patch.group, oriented(cell))] += 1
    for fallback in result.fallback:
        actual[(fallback.group, oriented(fallback.vertex_ids))] += 1
    expected = Counter((g, oriented(t)) for g, t in zip(result.groups, result.triangles))
    assert actual == expected
    return result.audit()


@pytest.mark.parametrize('curved', [False, True])
def test_whole_lattice_serializes_as_one_connected_mesh(curved):
    xyz, uv, tri, rgba = lattice(curved=curved)
    normals = np.arange(len(xyz) * 3).reshape(-1, 3) / 16
    result = build_connected_surfaces(xyz, uv, tri, colors=rgba, normals=normals)
    assert independent_coverage(result)['multi_cell_patches'] == 1
    assert not result.fallback and len(result.patches) == 1
    patch = result.patches[0]
    assert patch.dimensions == (4, 5)
    assert len(patch.triangle_ids) == 24
    np.testing.assert_array_equal(result.normals, normals)
    text = render_connected_patch(result, patch, 'source/wall', [1024, 512])
    assert text.count('\nmesh\n') == 1 and '\n4 5 16 8\n' in text
    # Read emitted tokens independently, including all four color components.
    emitted = re.findall(r'^v (.*?) c (.*?) t (.*?)$', text, re.M)
    for vertex, (p, color, tex) in zip(np.array(patch.vertex_ids).ravel(), emitted):
        np.testing.assert_array_equal(np.fromstring(p, sep=' '), xyz[vertex])
        np.testing.assert_array_equal(np.fromstring(color, sep=' '), rgba[vertex])
        np.testing.assert_array_equal(np.fromstring(tex, sep=' ')[:2] / [1024, 512], uv[vertex])
    # No caller arrays are mutated or held as writable shared views.
    before = result.positions.copy()
    xyz[:] = 0
    np.testing.assert_array_equal(result.positions, before)
    assert not result.positions.flags.writeable


@pytest.mark.parametrize('seed', range(6))
def test_shuffled_cyclic_rotations_and_reverse_winding(seed):
    xyz, uv, tri, rgba = lattice(6, 7)
    rng = np.random.default_rng(seed)
    tri = tri[rng.permutation(len(tri))]
    tri = np.array([np.roll(t, int(rng.integers(3))) for t in tri])
    if seed % 2:
        tri = tri[:, ::-1]
    result = build_connected_surfaces(xyz, uv, tri, colors=rgba)
    independent_coverage(result)
    assert not result.fallback
    assert any(len(p.triangle_ids) > 2 for p in result.patches)
    again = build_connected_surfaces(xyz, uv, tri, colors=rgba)
    assert result.patches == again.patches


def test_disconnected_coincident_islands_and_attribute_seams_never_weld():
    xyz, uv, tri, rgba = lattice(3, 4)
    n = len(xyz)
    result = build_connected_surfaces(np.concatenate([xyz, xyz]),
                                      np.concatenate([uv, uv + .375]),
                                      np.concatenate([tri, tri + n]),
                                      colors=np.concatenate([rgba, 255 - rgba]))
    independent_coverage(result)
    assert len(result.patches) == 2
    for p in result.patches:
        assert all(v < n for row in p.vertex_ids for v in row) or all(v >= n for row in p.vertex_ids for v in row)


@pytest.mark.parametrize('boundary', ['owner', 'material', 'normal_seam'])
def test_explicit_groups_and_edge_cuts(boundary):
    xyz, uv, tri, _ = lattice(3, 5)
    if boundary == 'normal_seam':
        result = build_connected_surfaces(xyz, uv, tri, seam_edges=[(2, 7), (7, 12)])
    else:
        groups = [(int(min(t % 5) >= 2), 'mat') if boundary == 'owner'
                  else (0, 'right' if min(t % 5) >= 2 else 'left') for t in tri]
        result = build_connected_surfaces(xyz, uv, tri, triangle_groups=groups)
    independent_coverage(result)
    assert len(result.patches) >= 2
    for patch in result.patches:
        columns = {v % 5 for row in patch.vertex_ids for v in row}
        assert not (min(columns) < 2 < max(columns))


def test_dimension_bound_splits_with_shared_boundary_vertices():
    xyz, uv, tri, _ = lattice(9, 11)
    result = build_connected_surfaces(xyz, uv, tri, max_dimension=4)
    independent_coverage(result)
    assert not result.fallback
    assert len(result.patches) > 1
    assert all(max(p.dimensions) <= 4 for p in result.patches)


@pytest.mark.parametrize('cut', [(6, 11), (7, 12), (11, 12), (7, 8)])
def test_partial_interior_seams_never_become_internal_patch_edges(cut):
    xyz, uv, tri, _ = lattice(5, 5)
    result = build_connected_surfaces(xyz, uv, tri, seam_edges=[cut])
    independent_coverage(result)
    for patch in result.patches:
        edges = Counter(tuple(sorted((int(a), int(b))))
                        for t in patch.cell_triangles()
                        for a, b in zip(t, np.roll(t, -1)))
        assert edges[tuple(sorted(cut))] <= 1


def test_holes_irregular_fans_and_single_triangle_are_accounted_for():
    xyz, uv, tri, _ = lattice(5, 6)
    # Remove one cell and one half-cell without filling holes or inventing faces.
    tri = np.delete(tri, [14, 15, 30], axis=0)
    result = build_connected_surfaces(xyz, uv, tri)
    independent_coverage(result)
    assert any(len(p.triangle_ids) > 2 for p in result.patches)
    lone = build_connected_surfaces(xyz, uv, tri[:1])
    assert len(lone.fallback) == 1 and not lone.patches
    assert lone.fallback[0].vertex_ids == tuple(tri[0])
    assert lone.fallback[0].reason == 'no_rectangular_pair'
    independent_coverage(lone)


def test_alternate_diagonals_do_not_change_curved_triangle_planes():
    xyz, uv, tri, _ = lattice(4, 5)
    # Flip a diagonal on a nonplanar source cell. Every resulting output cell
    # must still reproduce actual source triples, never a guessed bilinear quad.
    a, b, c, d = 6, 7, 11, 12
    tri[10:12] = [(c, d, a), (a, d, b)]
    result = build_connected_surfaces(xyz, uv, tri)
    independent_coverage(result)


@pytest.mark.parametrize('kind,reason', [
    ('nonmanifold', 'nonmanifold_source_edge'),
    ('winding', 'inconsistent_source_winding'),
    ('duplicate', 'duplicate_source_triangle'),
    ('degenerate', 'degenerate_source_triangle'),
])
def test_unsafe_triangles_remain_explicit_original_fallbacks(kind, reason):
    xyz = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 1], [2, 1, 0.]])
    triangles = {'nonmanifold': [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
                 'winding': [(0, 1, 2), (0, 1, 3)],
                 'duplicate': [(0, 1, 2), (2, 0, 1)],
                 'degenerate': [(0, 0, 1)]}[kind]
    result = build_connected_surfaces(xyz, xyz[:, :2], triangles)
    independent_coverage(result)
    assert not result.patches and len(result.fallback) == len(triangles)
    assert all(f.reason == reason for f in result.fallback)


def test_audit_rejects_omission_duplication_and_winding_change():
    xyz, uv, tri, _ = lattice()
    result = build_connected_surfaces(xyz, uv, tri)
    for broken in [replace(result, patches=()), replace(result, patches=result.patches * 2)]:
        with pytest.raises(ValueError, match='missing or covered multiple'):
            broken.audit()
    patch = result.patches[0]
    broken = replace(patch, vertex_ids=tuple(reversed(patch.vertex_ids)))
    with pytest.raises(ValueError, match='winding/topology'):
        replace(result, patches=(broken,)).audit()


@pytest.mark.parametrize('kwargs', [
    {'max_dimension': 1}, {'max_dimension': 2.5}, {'max_dimension': True},
    {'colors': [[1.5] * 4] * 20}, {'normals': [[0, 1]] * 20},
    {'triangle_groups': [0]}, {'triangle_groups': [[]] * 24},
    {'seam_edges': [(0, 100)]}, {'seam_edges': [(0.5, 1)]},
])
def test_bad_attributes_and_bounds_raise(kwargs):
    xyz, uv, tri, _ = lattice()
    with pytest.raises(ValueError):
        build_connected_surfaces(xyz, uv, tri, **kwargs)


@pytest.mark.parametrize('triangles', [[[0, 1, 99]], [[0., 1., 2.]], [[-1, 1, 2]], [[0, 1]]])
def test_bad_triangle_arrays_raise(triangles):
    xyz, uv, _, _ = lattice()
    with pytest.raises(ValueError):
        build_connected_surfaces(xyz, uv, triangles)


def test_empty_input_and_material_validation():
    empty = build_connected_surfaces(np.empty((0, 3)), np.empty((0, 2)), [])
    assert empty.audit()['source_triangles'] == 0
    xyz, uv, tri, _ = lattice()
    result = build_connected_surfaces(xyz, uv, tri)
    for mat, size in [('bad\nmesh', [32, 32]), ('good', [0, 32]), ('good', [float('nan'), 32])]:
        with pytest.raises(ValueError):
            render_connected_patch(result, result.patches[0], mat, size)


def test_irregular_fan_and_closed_topology_keep_all_source_faces():
    angles = np.arange(7) * 2 * np.pi / 7
    xyz = np.vstack([[0, 0, .25], np.column_stack([np.cos(angles), np.sin(angles), angles / 10])])
    fan = [(0, i + 1, (i + 1) % 7 + 1) for i in range(7)]
    result = build_connected_surfaces(xyz, xyz[:, :2], fan)
    independent_coverage(result)
    assert result.fallback  # An odd triangle count cannot be all two-triangle cells.
    tetra = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)]
    independent_coverage(build_connected_surfaces(xyz[:4], xyz[:4, :2], tetra))


def test_random_missing_cells_seams_and_winding_have_exact_coverage():
    xyz, uv, tri, rgba = lattice(8, 9)
    for seed in range(25):
        rng = np.random.default_rng(seed)
        selected = tri[rng.random(len(tri)) > .2].copy()
        flipped = rng.random(len(selected)) < .1
        selected[flipped] = selected[flipped, ::-1]
        groups = [int(g) for g in rng.integers(0, 2, len(selected))]
        result = build_connected_surfaces(xyz, uv, selected, colors=rgba,
                                          triangle_groups=groups, max_dimension=3)
        independent_coverage(result)
