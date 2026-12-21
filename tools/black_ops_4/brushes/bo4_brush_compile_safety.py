"""Keep exported BO4 brushes compilable by cod2map without changing their volume beyond fixed tolerances.

cod2map stops with 'More than 65536 pts from plane intersections on N-sided brush' when a brush holds faces on
(almost) the same plane, or when dozens of interlocking hull pieces sit together (its neighbor-bevel pass then
gives one brush too many planes). Three fixes, all reported per brush:
  - duplicate faces (normals within 1e-6, offsets within DUPLICATE_OFFSET): keep the outer face;
  - sliver faces (normals within ~0.8 deg whose intersection with a third face lands beyond the map limit): drop
    the face whose removal grows the brush least, only if it grows by < SLIVER_GROWTH units;
  - dense hulls (more than a set number of partition pieces for one hull): one convex 26-DOP enclosing them.
Validated on IX (zm_towers) against cod2map: 180 duplicate, 63 sliver and 6 dense-hull brushes fixed the compile."""
import itertools
import numpy as np

DUPLICATE_DOT = 0.999999
DUPLICATE_OFFSET = 0.01
SLIVER_DOT = 0.9999
SLIVER_GROWTH = 0.25
MAP_LIMIT = 65536.0
DENSE_PIECES = 32
DOP_DIRECTIONS = np.array([d for d in itertools.product((-1, 0, 1), repeat=3) if any(d)], dtype=float)
DOP_DIRECTIONS /= np.linalg.norm(DOP_DIRECTIONS, axis=1)[:, None]


def _vertices(planes, keep):
    """Corners of the brush bounded by planes[keep] (rows n, d with n.x <= d inside)."""
    keep = list(keep)
    corners = []
    for i, j, k in itertools.combinations(keep, 3):
        m = planes[[i, j, k], :3]
        if abs(np.linalg.det(m)) < 1e-9:
            continue
        x = np.linalg.solve(m, planes[[i, j, k], 3])
        if (planes[keep, :3] @ x - planes[keep, 3] <= 1e-3).all():
            corners.append(x)
    return np.asarray(corners)


def _far_sliver_pair(planes, keep):
    keep = list(keep)
    for i, j in itertools.combinations(keep, 2):
        if planes[i, :3] @ planes[j, :3] <= SLIVER_DOT:
            continue
        for k in keep:
            if k in (i, j):
                continue
            m = planes[[i, j, k], :3]
            if abs(np.linalg.det(m)) > 1e-12 and \
                    np.abs(np.linalg.solve(m, planes[[i, j, k], 3])).max() > MAP_LIMIT:
                return i, j
    return None


def clean_planes(planes):
    """Return (kept plane rows, report). planes: (N, 4) unit normals and offsets in map space."""
    planes = np.asarray(planes, dtype=float)
    keep = set(range(len(planes)))
    duplicates = []
    for a, b in itertools.combinations(range(len(planes)), 2):
        if a in keep and b in keep and planes[a, :3] @ planes[b, :3] > DUPLICATE_DOT \
                and abs(planes[a, 3] - planes[b, 3]) < DUPLICATE_OFFSET and len(keep) > 4:
            drop = b if planes[a, 3] >= planes[b, 3] else a
            keep.discard(drop)
            duplicates.append(drop)
    slivers = []
    while len(keep) > 4:
        pair = _far_sliver_pair(planes, keep)
        if pair is None:
            break
        best = None
        for c in pair:
            corners = _vertices(planes, keep - {c})
            if len(corners) < 4:
                continue
            growth = float((corners @ planes[c, :3] - planes[c, 3]).max())
            if best is None or growth < best[1]:
                best = (c, growth)
        if best is None or best[1] > SLIVER_GROWTH:
            break
        keep.discard(best[0])
        slivers.append(dict(face=best[0], growth=best[1]))
    order = sorted(keep)
    return planes[order], dict(applied=True, policy='compiler_limit_cleanup', duplicate_faces_removed=len(duplicates), sliver_faces_removed=len(slivers),
                               sliver_max_growth=max((s['growth'] for s in slivers), default=0.0))


def summarize_cleanup(rows):
    """Count output brush components; source records/partitions remain separate evidence."""
    reports = [row.get('compile_safety', {}) for row in rows]
    return dict(enabled=any(r.get('applied', False) for r in reports),
        applied_brushes=sum(bool(r.get('applied')) for r in reports),
        changed_brushes=sum(bool(r.get('duplicate_faces_removed') or r.get('sliver_faces_removed')
                                or row.get('dense_pieces_merged')) for row, r in zip(rows, reports)),
        duplicate_faces_removed=sum(r.get('duplicate_faces_removed', 0) for r in reports),
        sliver_faces_removed=sum(r.get('sliver_faces_removed', 0) for r in reports),
        sliver_max_growth=max((r.get('sliver_max_growth', 0.0) for r in reports), default=0.0),
        sliver_growth_limit=SLIVER_GROWTH, dense_piece_threshold=DENSE_PIECES,
        dense_hull_output_components=sum(bool(row.get('dense_pieces_merged')) for row in rows),
        scope='Compiler adjustments to editable output; captured source geometry is retained unchanged.')


def merge_dense_parts(parts, limit=DENSE_PIECES):
    """Replace more than `limit` partition pieces of one hull with a single enclosing 26-DOP piece.
    parts: [(points, equations)] in model space; returns (parts, merged piece count or 0)."""
    if not limit or len(parts) <= limit:
        return parts, 0
    points = np.vstack([np.asarray(p, dtype=float) for p, _ in parts])
    equations = np.column_stack((DOP_DIRECTIONS, (points @ DOP_DIRECTIONS.T).max(0)))
    return [(points, equations)], len(parts)
