"""cod2map compile-safety cleanup: duplicate faces, sliver faces and dense hull pieces."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools' / 'black_ops_4' / 'brushes'))
from bo4_brush_compile_safety import clean_planes, merge_dense_parts


def box(size=64.0):
    return np.array([[1, 0, 0, size], [-1, 0, 0, size], [0, 1, 0, size],
                     [0, -1, 0, size], [0, 0, 1, size], [0, 0, -1, size]], float)


def test_clean_box_is_unchanged():
    kept, report = clean_planes(box())
    assert len(kept) == 6 and report['duplicate_faces_removed'] == 0 and report['sliver_faces_removed'] == 0


def test_duplicate_face_keeps_the_outer_plane():
    planes = np.vstack([box(), [1, 0, 0, 64.005]])
    kept, report = clean_planes(planes)
    assert report['duplicate_faces_removed'] == 1 and len(kept) == 6
    assert np.isclose(kept[kept[:, 0] > 0.5][0, 3], 64.005)


def test_sliver_face_removed_only_when_growth_is_small():
    n = np.array([1, 1e-6, 0]); n /= np.linalg.norm(n)
    sliver = np.vstack([box(), [*n, 64.1]])   # almost parallel to +x; the two cross ~100000 units away
    kept, report = clean_planes(sliver)
    assert report['sliver_faces_removed'] == 1 and len(kept) == 6
    assert report['sliver_max_growth'] <= 0.25


def test_dense_parts_become_one_enclosing_piece():
    rng = np.random.default_rng(0)
    parts = [(rng.uniform(-50, 50, (8, 3)), box()) for _ in range(40)]
    merged, count = merge_dense_parts(parts, 32)
    assert count == 40 and len(merged) == 1
    points, equations = merged[0]
    assert len(equations) == 26
    assert (points @ equations[:, :3].T - equations[:, 3] <= 1e-9).all()
    assert merge_dense_parts(parts, 0) == (parts, 0)
    assert merge_dense_parts(parts[:10], 32) == (parts[:10], 0)
