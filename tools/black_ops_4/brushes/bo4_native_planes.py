"""Exact native halfspace intersections; never fit planes to rounded vertices.

BO4 constraints use n.x <= d. Integer ratios preserve the captured float32
parameters exactly. Splits add complementary axial cuts only when needed for
the target face limit; they do not simplify or merge source brushes.
"""
from fractions import Fraction
from itertools import combinations
from math import gcd, lcm

import numpy as np


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def primitive(row):
    values = [Fraction(float(x)) for x in row]
    denominator = lcm(*(x.denominator for x in values))
    integers = [x.numerator*(denominator//x.denominator) for x in values]
    divisor = gcd(*integers)
    return tuple(x//divisor for x in integers)


def native_equations(bounds, sides):
    bounds = np.asarray(bounds, dtype=float)
    sides = np.asarray(sides, dtype=float).reshape(-1, 4)
    if (bounds.shape != (6,) or not np.isfinite(bounds).all() or
            np.any(bounds[:3] >= bounds[3:]) or not np.isfinite(sides).all() or
            np.any(np.linalg.norm(sides[:, :3], axis=1) == 0)):
        raise ValueError('Invalid native brush bounds/planes')
    return np.vstack((np.c_[-np.eye(3), -bounds[:3]], np.c_[np.eye(3), bounds[3:]], sides))


def vertices(rows):
    points = set()
    for a, b, c in combinations(rows, 3):
        bc, ca, ab = cross(b[:3], c[:3]), cross(c[:3], a[:3]), cross(a[:3], b[:3])
        determinant = dot(a[:3], bc)
        if not determinant:
            continue
        numerator = tuple(a[3]*bc[i]+b[3]*ca[i]+c[3]*ab[i] for i in range(3))
        if determinant < 0:
            determinant, numerator = -determinant, tuple(-x for x in numerator)
        if any(dot(p[:3], numerator) > p[3]*determinant for p in rows):
            continue
        points.add(tuple(Fraction(x, determinant) for x in numerator))
    if len(points) < 4:
        raise ValueError('Native halfspaces have no bounded volume')
    return points


def facets(rows, points):
    for row in dict.fromkeys(rows):
        tight = [p for p in points if dot(row[:3], p) == row[3]]
        if len(tight) < 3:
            continue
        axis = max(range(3), key=lambda i: abs(row[i]))
        u, v = (axis+1) % 3, (axis+2) % 3
        ordered = sorted(tight, key=lambda p: (p[u], p[v]))
        def turn(a, b, c):
            return (b[u]-a[u])*(c[v]-a[v])-(b[v]-a[v])*(c[u]-a[u])
        chains = []
        for sequence in (ordered, ordered[::-1]):
            chain = []
            for point in sequence:
                while len(chain) >= 2 and turn(chain[-2], chain[-1], point) <= 0:
                    chain.pop()
                chain.append(point)
            chains.append(chain[:-1])
        polygon = chains[0]+chains[1]
        if len(polygon) >= 3:
            yield row, polygon if row[axis] > 0 else polygon[::-1]


def volume(rows, points):
    return sum((dot(poly[0], cross(poly[i], poly[i+1]))/6
                for _, poly in facets(rows, points) for i in range(1, len(poly)-1)), Fraction(0))


def partition_native(equations, limit=64):
    equations = np.asarray(equations, dtype=float)
    if limit < 6 or equations.ndim != 2 or equations.shape[1] != 4 or not np.isfinite(equations).all():
        raise ValueError('Invalid native partition request')
    if np.any(np.linalg.norm(equations[:, :3], axis=1) == 0):
        raise ValueError('Zero native normal')
    rows = list(dict.fromkeys(primitive(p) for p in equations))
    original = vertices(rows)
    source_volume = volume(rows, original)
    if source_volume <= 0:
        raise ValueError('Native halfspaces have no positive volume')
    leaves, cuts = [], []
    def visit(constraints, points, depth):
        active = {row for row, _ in facets(constraints, points)}
        selected = [row for row in constraints if row in active]
        if vertices(selected) != points:
            raise ValueError('Native redundant-plane removal changed geometry')
        if len(selected) <= limit:
            leaves.append((selected, points))
            return
        if depth >= 12:
            raise ValueError('Native partition depth exceeded')
        lo = [min(p[i] for p in points) for i in range(3)]
        hi = [max(p[i] for p in points) for i in range(3)]
        axis = max(range(3), key=lambda i: hi[i]-lo[i])
        middle = (lo[axis]+hi[axis])/2
        normal = [0, 0, 0]; normal[axis] = middle.denominator
        cut = (*normal, middle.numerator)
        children = [selected+[cut], selected+[tuple(-x for x in cut)]]
        child_points = [vertices(child) for child in children]
        child_volumes = [volume(c, p) for c, p in zip(children, child_points)]
        if min(child_volumes) <= 0 or sum(child_volumes) != volume(selected, points):
            raise ValueError('Native complementary cuts changed exact volume')
        cuts.append(dict(axis=axis, numerator=str(middle.numerator), denominator=str(middle.denominator)))
        for child, child_vertices in zip(children, child_points):
            visit(child, child_vertices, depth+1)
    visit(rows, original, 0)
    if sum(volume(r, p) for r, p in leaves) != source_volume:
        raise ValueError('Native partition union volume changed')
    result = []
    for constraints, points in leaves:
        eq = np.asarray(constraints, dtype=float)
        eq /= np.linalg.norm(eq[:, :3], axis=1)[:, None]
        result.append((np.asarray(sorted(points), dtype=float), eq))
    return result, dict(authority='native_side_planes_and_axial_bounds',
        partitioned=bool(cuts), source_constraints=len(rows), pieces=len(result),
        exact_redundant_plane_removal=True, exact_volume_sum=True,
        complementary_halfspace_cuts=True, positive_exact_volumes=True,
        source_volume_numerator=str(source_volume.numerator),
        source_volume_denominator=str(source_volume.denominator), cuts=cuts)
