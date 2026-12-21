"""Conservative, lossless indexed triangle lattices for Radiant ``mesh``.

No spatial welding, plane fitting, subdivision, normal-based winding reversal,
or renderer integration occurs here. Callers supply outward triangle winding
(the native BO4 reversal belongs at the capture boundary). Vertex IDs must
already distinguish UV/color/normal seams and disconnected coincident islands.
``triangle_groups`` may contain (owner, material, surface/seam) tuples; different
groups never join. Pass ``seam_edges`` to cut additional indexed edges.

Only source triangles whose *directed* connectivity matches Radiant's fixed
cell diagonal enter a patch. A curved cell is allowed because its two source
triangles survive exactly. Extraction is deterministic and bounded, not an
optimal rectangle cover. Unpaired/unsafe triangles are returned unchanged,
with reasons, for the caller's explicit fallback policy. Consumers must handle
both result.patches and result.fallback; rendering just patches is incomplete.

Normals are retained as evidence and seam IDs are preserved. Radiant's mesh
syntax has no arbitrary vertex-normal field, so its recomputed shading cannot
be claimed to reproduce source shader normals. Lightmaps below are new target
coordinates, not recovered baked lighting. Corvid's Patch.Triangulate confirms
the cell order used here; see the task's surface_review source citations.
"""
from collections import defaultdict
from dataclasses import dataclass
import operator
import re

import numpy as np


def _cyclic(triangle):
    a, b, c = map(int, triangle)
    return min((a, b, c), (b, c, a), (c, a, b))


def _edge(a, b):
    return (min(a, b), max(a, b))


def _readonly(value, dtype):
    result = np.array(value, dtype=dtype, copy=True)
    result.setflags(write=False)
    return result


@dataclass(frozen=True)
class ConnectedPatch:
    """Rows of original vertex IDs; source IDs are two per row-major cell."""

    vertex_ids: tuple
    triangle_ids: tuple
    group: object

    @property
    def dimensions(self):
        return len(self.vertex_ids), len(self.vertex_ids[0])

    def cell_triangles(self):
        for top, bottom in zip(self.vertex_ids, self.vertex_ids[1:]):
            for column in range(len(top) - 1):
                a, b = top[column:column + 2]
                c, d = bottom[column:column + 2]
                yield (c, b, a)
                yield (c, d, b)


@dataclass(frozen=True)
class TriangleFallback:
    triangle_id: int
    vertex_ids: tuple
    group: object
    reason: str


@dataclass(frozen=True)
class ConnectedSurfaces:
    positions: np.ndarray
    uv: np.ndarray
    colors: np.ndarray
    normals: object
    triangles: np.ndarray
    groups: tuple
    patches: tuple
    fallback: tuple

    def audit(self):
        """Verify exactly-once coverage, oriented cells, and group boundaries."""
        seen = np.zeros(len(self.triangles), dtype=np.int64)
        for patch in self.patches:
            cells = tuple(patch.cell_triangles())
            if len(cells) != len(patch.triangle_ids):
                raise ValueError('Patch cell/source count differs')
            for source_id, cell in zip(patch.triangle_ids, cells):
                if not 0 <= source_id < len(seen):
                    raise ValueError('Patch source ID out of range')
                if (_cyclic(cell) != _cyclic(self.triangles[source_id])
                        or patch.group != self.groups[source_id]):
                    raise ValueError('Patch changed source winding/topology/group')
                seen[source_id] += 1
        for item in self.fallback:
            i = item.triangle_id
            if not 0 <= i < len(seen):
                raise ValueError('Fallback source ID out of range')
            if (item.vertex_ids != tuple(self.triangles[i])
                    or item.group != self.groups[i]):
                raise ValueError('Fallback changed source triangle/group')
            seen[i] += 1
        if np.any(seen != 1):
            raise ValueError('Source triangles missing or covered multiple times')
        return dict(source_triangles=len(seen),
                    patch_triangles=sum(len(p.triangle_ids) for p in self.patches),
                    fallback_triangles=len(self.fallback), patches=len(self.patches),
                    multi_cell_patches=sum(len(p.triangle_ids) > 2 for p in self.patches))


def build_connected_surfaces(positions, uv, triangles, *, colors=None, normals=None,
                             triangle_groups=None, seam_edges=(), max_dimension=16):
    """Extract exact rectangular cells using indexed adjacency only.

    Limits are vertex dimensions, including the shared boundary row/column.
    The default 16 is a conservative workflow bound, not an asserted BO3 limit.
    Attributes are per indexed vertex, RGBA must be integral bytes. Invalid
    arrays raise; finite degenerate triangles remain explicit fallbacks.
    """
    try:
        limit = operator.index(max_dimension)
    except TypeError as error:
        raise ValueError('max_dimension must be an integer >= 2') from error
    if isinstance(max_dimension, bool) or limit < 2:
        raise ValueError('max_dimension must be an integer >= 2')
    xyz = _readonly(positions, float)
    tex = _readonly(uv, float)
    raw_tri = np.asarray(triangles)
    if raw_tri.size == 0:
        raw_tri = np.empty((0, 3), dtype=np.int64)
    if raw_tri.ndim != 2 or raw_tri.shape[1] != 3 or raw_tri.dtype.kind not in 'iu':
        raise ValueError('triangles must be an integer N x 3 array')
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or tex.shape != (len(xyz), 2)
            or not np.isfinite(xyz).all() or not np.isfinite(tex).all()):
        raise ValueError('Invalid positions/UVs')
    if raw_tri.size and (raw_tri.min() < 0 or raw_tri.max() >= len(xyz)):
        raise ValueError('Triangle vertex index out of range')
    tri = _readonly(raw_tri, np.int64)
    rgba = np.asarray(colors if colors is not None else np.full((len(xyz), 4), 255))
    if (rgba.shape != (len(xyz), 4) or not np.isfinite(rgba).all()
            or np.any((rgba < 0) | (rgba > 255)) or np.any(rgba != np.floor(rgba))):
        raise ValueError('RGBA must be integral bytes per vertex')
    rgba = _readonly(rgba, np.uint8)
    norm = None if normals is None else _readonly(normals, float)
    if norm is not None and (norm.shape != xyz.shape or not np.isfinite(norm).all()):
        raise ValueError('Invalid per-vertex normal evidence')
    groups = tuple(triangle_groups) if triangle_groups is not None else (0,) * len(tri)
    if len(groups) != len(tri):
        raise ValueError('One hashable group is required per triangle')
    try:
        for group in groups:
            hash(group)
    except TypeError as error:
        raise ValueError('Triangle groups must be hashable') from error
    cuts = set()
    for pair in seam_edges:
        if len(pair) != 2:
            raise ValueError('Seam edges require two vertex IDs')
        try:
            a, b = map(operator.index, pair)
        except TypeError as error:
            raise ValueError('Invalid seam edge') from error
        if a == b or min(a, b) < 0 or max(a, b) >= len(xyz):
            raise ValueError('Invalid seam edge')
        cuts.add(_edge(a, b))

    edges = defaultdict(list)
    oriented = [_cyclic(t) for t in tri]
    reasons = {}
    duplicates = defaultdict(list)
    for i, (a, b, c) in enumerate(tri):
        duplicates[(groups[i], tuple(sorted((a, b, c))))].append(i)
        cross = np.cross(xyz[b] - xyz[a], xyz[c] - xyz[a])
        if not np.isfinite(cross).all():
            raise ValueError('Triangle arithmetic exceeds finite coordinate range')
        if not np.any(cross):
            reasons[i] = 'degenerate_source_triangle'
        for x, y in ((a, b), (b, c), (c, a)):
            edges[(groups[i], _edge(int(x), int(y)))].append((i, int(x), int(y)))
    for ids in duplicates.values():
        if len(ids) > 1:
            for i in ids:
                reasons[i] = 'duplicate_source_triangle'
    for entries in edges.values():
        reason = None
        if len(entries) > 2:
            reason = 'nonmanifold_source_edge'
        elif len(entries) == 2 and entries[0][1:] == entries[1][1:]:
            reason = 'inconsistent_source_winding'
        if reason:
            for i, _, _ in entries:
                reasons.setdefault(i, reason)

    available = set(range(len(tri))) - reasons.keys()

    def across(a, b, group, used, extra=()):
        if _edge(a, b) in cuts:
            return None
        entries = edges.get((group, _edge(a, b)), ())
        if len(entries) != 2:
            return None
        candidates = [i for i, _, _ in entries
                      if i in available and i not in used and i not in extra]
        if len(candidates) != 1:
            return None
        i = candidates[0]
        other = next((int(v) for v in tri[i] if v != a and v != b), None)
        return (i, other) if other is not None else None

    def grow(seed, rotation):
        t = tuple(map(int, tri[seed]))
        c, b, a = t[rotation:] + t[:rotation]
        group = groups[seed]
        found = across(c, b, group, {seed})
        if found is None:
            return None
        second, d = found
        if d in (a, b, c) or oriented[second] != _cyclic((c, d, b)):
            return None
        grid = [[a, b], [c, d]]
        used = {seed, second}
        vertices = {a, b, c, d}

        def extend(down):
            # Each prospective strip is transactional: partial strips do not
            # consume triangles or vertices if they fail to close a rectangle.
            count = len(grid[0]) if down else len(grid)
            strip, extra, ids = [], set(), set()
            for k in range(count - 1):
                a = grid[-1][k] if down else grid[k][-1]
                edge_end = grid[-1][k + 1] if down else grid[k + 1][-1]
                first = across(a, edge_end, group, used, ids)
                if first is None:
                    return False
                i, new = first
                b, c = (edge_end, new) if down else (new, edge_end)
                if oriented[i] != _cyclic((c, b, a)):
                    return False
                ids.add(i)
                second = across(c, b, group, used, ids)
                if second is None:
                    return False
                j, d = second
                if oriented[j] != _cyclic((c, d, b)):
                    return False
                if k and new != strip[-1]:
                    return False
                # Adjacent cells in this new strip also share an edge.
                # That edge was not traversed by either diagonal lookup.
                if k and _edge(a, new) in cuts:
                    return False
                if (not k and new in vertices) or d in vertices or d in extra or d == new:
                    return False
                if not k:
                    strip.append(new)
                    extra.add(new)
                strip.append(d)
                extra.add(d)
                ids.update((i, j))
            if down:
                grid.append(strip)
            else:
                for row, vertex in zip(grid, strip):
                    row.append(vertex)
            used.update(ids)
            vertices.update(extra)
            return True

        while True:
            right = extend(False)
            down = extend(True)
            if not right and not down:
                break
        # Map final row-major cells back to their exact directed source IDs.
        by_triangle = {oriented[i]: i for i in used}
        patch = ConnectedPatch(tuple(map(tuple, grid)), (), group)
        ids = tuple(by_triangle[_cyclic(cell)] for cell in patch.cell_triangles())
        return ConnectedPatch(patch.vertex_ids, ids, group)

    # Start on exposed corners before interior triangles. This avoids carving
    # an otherwise intact rectangular island from an arbitrary capture order.
    # Vertex IDs break ties, making shuffled/cyclic source order immaterial
    # for nonduplicate triangles. This remains a conservative greedy cover.
    def seed_order(i):
        a, b, c = map(int, tri[i])
        exposed = sum(len(edges[(groups[i], _edge(x, y))]) == 1
                      or _edge(x, y) in cuts
                      for x, y in ((a, b), (b, c), (c, a)))
        return -exposed, oriented[i], i

    patches = []
    for seed in sorted(available, key=seed_order):
        if seed not in available:
            continue
        candidates = [p for rotation in range(3) if (p := grow(seed, rotation)) is not None]
        if candidates:
            best = max(candidates, key=lambda p: len(p.triangle_ids))
            # Recover a region first, then tile it. Stopping growth at the
            # output size can strand half-cells on otherwise regular grids.
            rows, columns = best.dimensions
            for r in range(0, rows - 1, limit - 1):
                end_r = min(r + limit, rows)
                for c in range(0, columns - 1, limit - 1):
                    end_c = min(c + limit, columns)
                    vertices = tuple(row[c:end_c] for row in best.vertex_ids[r:end_r])
                    ids = tuple(best.triangle_ids[2 * (y * (columns - 1) + x) + half]
                                for y in range(r, end_r - 1)
                                for x in range(c, end_c - 1) for half in range(2))
                    patches.append(ConnectedPatch(vertices, ids, best.group))
            available.difference_update(best.triangle_ids)
    fallback = tuple(TriangleFallback(i, tuple(map(int, t)), groups[i],
                                      reasons.get(i, 'no_rectangular_pair'))
                     for i, t in enumerate(tri) if i in available or i in reasons)
    result = ConnectedSurfaces(xyz, tex, rgba, norm, tri, groups, tuple(patches), fallback)
    result.audit()
    return result


def render_connected_patch(result, patch, material, texture_size):
    """Serialize one connected mesh; explicit fallback records are NOT emitted.

    Source attributes use 17 significant digits. No interpolated vertices or
    colors are introduced. The caller supplies proven material identity and UV
    reference dimensions. No arbitrary source-normal export is possible here.
    """
    size = np.asarray(texture_size, dtype=float)
    if (not isinstance(material, str) or not re.fullmatch(r'[A-Za-z0-9_/-]+', material)
            or size.shape != (2,) or not np.isfinite(size).all() or np.any(size <= 0)):
        raise ValueError('Invalid material/texture dimensions')
    rows, columns = patch.dimensions
    first = next(patch.cell_triangles())
    a, b, c = result.positions[list(first)]
    geometric_normal = np.cross(b - a, c - a)
    lm_axes = [axis for axis in range(3) if axis != int(np.argmax(abs(geometric_normal)))]
    lines = ['{', 'mesh', '{', 'contents nonColliding;', 'toolFlags;', material,
             'lightmap_gray', f'{rows} {columns} 16 8']
    for row in patch.vertex_ids:
        lines.append('(')
        for i in row:
            xyz = ' '.join(format(float(v), '.17g') for v in result.positions[i])
            scaled = result.uv[i] * size
            if not np.isfinite(scaled).all():
                raise ValueError('Texture coordinate scaling exceeds finite range')
            uv = ' '.join(format(float(v), '.17g') for v in scaled)
            color = ' '.join(str(int(v)) for v in result.colors[i])
            # Deterministic target-only lightmap projection. Geometry and base
            # texture interpolation remain those of the original source cells.
            lm = ' '.join(format(float(v), '.17g') for v in result.positions[i, lm_axes] / 16)
            lines.append(f'v {xyz} c {color} t {uv} {lm}')
        lines.append(')')
    return '\n'.join(lines + ['}', '}']) + '\n'
