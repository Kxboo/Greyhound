"""The terrain decals' rectangles (Cold War splined / terrain decals: 48-byte records of the map's gfx_map, drawn INTO the terrain's
virtual texture, "no actual mesh"), recovered from their records (2026-12-08).

A self-contained copy of the SuperTerrain project's tools/decals/decals.py (load_records ... recover, unchanged), so the plug-in needs
nothing outside itself. The 48-byte record holds the world-axis BOUNDING BOX of an oriented rectangle laid along the spline (half extents),
not its rotation: recover() inverts the box against the spline's own direction and each material's single authored width.

    rec = load_records('decal_records.bin'); o = recover(rec)
    -> o['dir_x'], o['dir_y'] (unit, along the spline), o['length'], o['width'] (FULL sizes; consecutive centres step by one length),
       o['status'] (2 = pinned by the material's width, 1 = inverted against the tangent, 0 = a lone record taken at face value)
"""
import numpy as np

RECORD = 48

# Material image semantics, as written into decals.json by the exporter.
SEM_COLOUR = 0xA0AB1041
SEM_NORMAL = 0x59D30D0F
SEM_MASK = 0x0A301628          # gradient / falloff mask -- the decal's opacity
SEM_AO = 0x07176BF2
SEM_GLOSS = 0xE9817F0D
SEM_REVEAL = 0x199A03D3

# A run of records whose centres jump further than this is a different spline,
# or further than RUN_BREAK_FACTOR times the family's own median step.
RUN_BREAK = 500.0
RUN_BREAK_FACTOR = 2.5
# |cos^2 - sin^2| below this leaves the 2x2 too ill-conditioned to invert.
WELL_CONDITIONED = 0.15
# Two segments belong to the same spline only if their ends actually meet.  A
# gap wider than this fraction of their mean length is a different spline.
ABUT_BREAK_FRACTION = 0.25


def load_records(path):
    raw = open(path, "rb").read()
    count = len(raw) // RECORD
    floats = np.frombuffer(raw[:count * RECORD], dtype="<f4").reshape(count, 12)
    words = np.frombuffer(raw[:count * RECORD], dtype="<u4").reshape(count, 12)
    pointer = ((words[:, 9].astype(np.uint64) << np.uint64(32))
               | words[:, 8].astype(np.uint64))
    return {
        "id": words[:, 0],
        "size_class": words[:, 1],
        # Stored as half extents; every consumer wants the full footprint.
        "extent_x": floats[:, 2].astype(np.float64) * 2.0,
        "extent_y": floats[:, 3].astype(np.float64) * 2.0,
        "depth": floats[:, 4].astype(np.float64) * 2.0,
        "x": floats[:, 5].astype(np.float64),
        "y": floats[:, 6].astype(np.float64),
        "z": floats[:, 7].astype(np.float64),
        "asset": pointer,
        "flags": words[:, 10],
        "count": count,
    }


def _runs(x, y):
    """Split one material's records into splines.

    A fixed break distance is no good on its own: the jump between splines in
    one family is shorter than the ordinary step of another.  Breaking relative
    to the family's own median step catches both.
    """
    step = np.hypot(np.diff(x), np.diff(y))
    moving = step[step > 1e-6]
    limit = RUN_BREAK
    if moving.size:
        limit = min(limit, max(RUN_BREAK_FACTOR * float(np.median(moving)), 1.0))
    breaks = np.flatnonzero(step > limit) + 1
    return np.concatenate(([0], breaks, [len(x)]))


def _tangents(x, y, starts):
    """Signed unit tangent per record, central differenced inside each run."""
    dx = np.zeros_like(x)
    dy = np.zeros_like(y)
    for lo, hi in zip(starts[:-1], starts[1:]):
        if hi - lo >= 2:
            dx[lo:hi] = np.gradient(x[lo:hi])
            dy[lo:hi] = np.gradient(y[lo:hi])
    return dx, dy, np.hypot(dx, dy)


def _chords(x, y, starts):
    """Direction to the neighbouring record, straight from the positions.

    The differenced tangent is an average and goes wrong wherever the ids jump
    between splines.  A chord is just the vector between two centres, so it is
    exact wherever a neighbour exists -- which makes it the right thing to
    resolve the rotation's sign against, even though its magnitude says nothing.
    """
    cx = np.zeros_like(x)
    cy = np.zeros_like(y)
    for lo, hi in zip(starts[:-1], starts[1:]):
        if hi - lo < 2:
            continue
        cx[lo:hi - 1] = np.diff(x[lo:hi])
        cy[lo:hi - 1] = np.diff(y[lo:hi])
        # The last record of a run looks backwards instead.
        cx[hi - 1] = x[hi - 1] - x[hi - 2]
        cy[hi - 1] = y[hi - 1] - y[hi - 2]
    length = np.hypot(cx, cy)
    live = length > 1e-6
    return (np.where(live, cx / np.where(live, length, 1.0), 0.0),
            np.where(live, cy / np.where(live, length, 1.0), 0.0), live)


def _solve_with_tangent(a, b, c, s):
    """Invert the bounding box directly; exact wherever |cos| != |sin|."""
    det = c * c - s * s
    usable = np.abs(det) > WELL_CONDITIONED
    safe = np.where(usable, det, 1.0)
    length = (a * c - b * s) / safe
    width = (b * c - a * s) / safe
    return length, width, usable & (length > 0.0) & (width > 0.0)


def _solve_with_width(a, b, width, prior, samples=512):
    """Recover the rotation from the footprint alone, given the known width.

    Roots of a*sin t - b*cos t + W*cos 2t on [0, pi/2].  `prior` is the
    differenced tangent's angle and is only consulted to pick between roots
    when the curve crosses zero more than once.
    """
    grid = np.linspace(0.0, np.pi * 0.5, samples)
    values = (a[:, None] * np.sin(grid)[None, :]
              - b[:, None] * np.cos(grid)[None, :]
              + width[:, None] * np.cos(2.0 * grid)[None, :])
    crossing = np.signbit(values[:, :-1]) != np.signbit(values[:, 1:])

    index = np.arange(samples - 1)
    target = np.clip(prior / (np.pi * 0.5) * (samples - 1), 0, samples - 2)
    distance = np.where(crossing, np.abs(index[None, :] - target[:, None]),
                        float(samples * 2))
    bracket = np.argmin(distance, axis=1)
    found = crossing.any(axis=1)
    bracket = np.where(found, bracket, 0)

    step = grid[1] - grid[0]
    low = grid[bracket]
    high = low + step

    def evaluate(t):
        return a * np.sin(t) - b * np.cos(t) + width * np.cos(2.0 * t)

    low_value = evaluate(low)
    for _ in range(48):
        mid = (low + high) * 0.5
        mid_value = evaluate(mid)
        take_lower = np.signbit(mid_value) != np.signbit(low_value)
        high = np.where(take_lower, mid, high)
        low = np.where(take_lower, low, mid)
        low_value = np.where(take_lower, low_value, mid_value)
    angle = (low + high) * 0.5

    c, s = np.cos(angle), np.sin(angle)
    # Read the length off whichever equation the angle conditions best.
    length = np.where(c >= s,
                      (a - width * s) / np.maximum(c, 1e-6),
                      (b - width * c) / np.maximum(s, 1e-6))
    return c, s, length, found


def _all_roots(a, b, width, samples=512):
    """Every root of the footprint equation on [0, pi/2], per record.

    The equation is satisfied by up to two rotations, and both reproduce the
    bounding box exactly -- the box alone cannot tell them apart.  Returning
    all of them lets the caller decide with information the box does not carry.
    """
    grid = np.linspace(0.0, np.pi * 0.5, samples)
    values = (a[:, None] * np.sin(grid)[None, :]
              - b[:, None] * np.cos(grid)[None, :]
              + width[:, None] * np.cos(2.0 * grid)[None, :])
    crossing = np.signbit(values[:, :-1]) != np.signbit(values[:, 1:])
    step = grid[1] - grid[0]

    def refine(bracket):
        low = grid[bracket]
        high = low + step
        low_value = a * np.sin(low) - b * np.cos(low) + width * np.cos(2.0 * low)
        for _ in range(48):
            mid = (low + high) * 0.5
            mid_value = (a * np.sin(mid) - b * np.cos(mid)
                         + width * np.cos(2.0 * mid))
            take = np.signbit(mid_value) != np.signbit(low_value)
            high = np.where(take, mid, high)
            low = np.where(take, low, mid)
            low_value = np.where(take, low_value, mid_value)
        return (low + high) * 0.5

    order = np.argsort(~crossing, axis=1, kind="stable")
    count = crossing.sum(axis=1)
    first = refine(order[:, 0])
    second = refine(order[:, 1] if crossing.shape[1] > 1 else order[:, 0])
    second = np.where(count >= 2, second, first)
    return first, second, count


def _consensus_axis(x, y, ux, uy, radius, rounds=3):
    """Settle ambiguous rotations against the local road direction.

    A lone segment -- a corner return through an intersection is exactly that
    -- has no usable tangent, so the root chosen from a differenced tangent is
    a coin flip, and the wrong one lays a full-width slab diagonally across the
    junction.  Its neighbours do know which way the road runs, so the choice is
    made to agree with them.  Directions are compared as axes, doubled so that
    a rectangle and its 180-degree twin count as the same thing.
    """
    keep = np.ones(len(x), dtype=bool)
    for _ in range(rounds):
        cos2 = ux * ux - uy * uy
        sin2 = 2.0 * ux * uy
        changed = 0
        for i in range(len(x)):
            near = ((np.abs(x - x[i]) < radius[i])
                    & (np.abs(y - y[i]) < radius[i]))
            near[i] = False
            if not near.any():
                continue
            mc = cos2[near].mean()
            ms = sin2[near].mean()
            if mc * mc + ms * ms < 1e-8:
                continue
            if cos2[i] * mc + sin2[i] * ms < 0.0:
                keep[i] = False
                changed += 1
        if not changed:
            break
    return keep


def recover(records):
    """Per-record oriented rectangle: centre, unit direction, length, width.

    status is 2 where the material's own width pinned the rotation, 1 where the
    bounding box was inverted against the differenced tangent, and 0 where the
    record stands alone and the box had to be taken at face value.
    """
    n = records["count"]
    dir_x = np.zeros(n)
    dir_y = np.zeros(n)
    length = np.zeros(n)
    width = np.zeros(n)
    status = np.zeros(n, dtype=np.uint8)
    runs = 0
    widths = {}
    ambiguous_switched = {}

    ex, ey = records["extent_x"], records["extent_y"]
    for pointer in np.unique(records["asset"]):
        rows = np.flatnonzero(records["asset"] == pointer)
        rows = rows[np.argsort(records["id"][rows])]
        x, y = records["x"][rows], records["y"][rows]
        starts = _runs(x, y)
        dx, dy, dlen = _tangents(x, y, starts)
        chord_x, chord_y, has_chord = _chords(x, y, starts)
        runs += len(starts) - 1

        live = dlen > 1e-6
        ux = np.where(live, dx / np.where(live, dlen, 1.0), 1.0)
        uy = np.where(live, dy / np.where(live, dlen, 1.0), 0.0)
        c, s = np.abs(ux), np.abs(uy)

        a, b = ex[rows], ey[rows]
        L, W, solved = _solve_with_tangent(a, b, c, s)
        solved &= live
        row_status = np.where(solved, 1, 0).astype(np.uint8)

        # One authored width per material: take it from the records the tangent
        # conditioned best, then let it pin the rotation of every record.
        confident = solved & (np.abs(c * c - s * s) > 0.5)
        if confident.sum() >= 4:
            material_width = float(np.median(W[confident]))
            widths[int(pointer)] = material_width
            prior = np.arctan2(s, np.maximum(c, 1e-9))
            fixed = np.full(len(rows), material_width)
            fit_c, fit_s, fit_l, found = _solve_with_width(a, b, fixed, prior)
            usable = found & (fit_l > 0.0)
            L = np.where(usable, fit_l, L)
            W = np.where(usable, material_width, W)
            # The solve gives |cos| and |sin|; only the quadrant is left, and a
            # rectangle has just two candidates.  Score both against the chord
            # to the neighbouring record rather than against the differenced
            # tangent: a tangent corrupted by a spline jump mirrors the
            # rectangle, and a mirrored segment is exactly the one that reads as
            # slanted the wrong way across the road.
            fallback_x = np.where(live, ux, 1.0)
            fallback_y = np.where(live, uy, 0.0)
            ref_x = np.where(has_chord, chord_x, fallback_x)
            ref_y = np.where(has_chord, chord_y, fallback_y)
            straight = np.abs(fit_c * ref_x + fit_s * ref_y)
            mirrored = np.abs(fit_c * ref_x - fit_s * ref_y)
            lean_s = np.where(straight >= mirrored, fit_s, -fit_s)
            # Flip the pair as a whole so it points along the run, not against.
            forward = (fit_c * ref_x + lean_s * ref_y) >= 0.0
            pick_x = np.where(forward, fit_c, -fit_c)
            pick_y = np.where(forward, lean_s, -lean_s)
            ux = np.where(usable, pick_x, ux)
            uy = np.where(usable, pick_y, uy)
            row_status = np.where(usable, 2, row_status)

            # The footprint equation has up to two roots and both reproduce the
            # box exactly, so a record with no usable tangent -- a corner return
            # through an intersection is exactly that -- picks one at random.
            # The wrong root lays a full-width slab diagonally across the
            # junction, which is the fanning seen at 25,37.  Neighbouring
            # segments do know which way the road runs, so settle it with them.
            root_a, root_b, root_count = _all_roots(a, b, fixed)
            chosen = np.arctan2(np.abs(pick_y), np.abs(pick_x))
            far = np.abs(root_a - chosen) > np.abs(root_b - chosen)
            alt = np.where(far, root_a, root_b)
            alt_c, alt_s = np.cos(alt), np.sin(alt)
            alt_l = np.where(alt_c >= alt_s,
                             (a - material_width * alt_s) / np.maximum(alt_c, 1e-6),
                             (b - material_width * alt_c) / np.maximum(alt_s, 1e-6))
            alt_straight = np.abs(alt_c * ref_x + alt_s * ref_y)
            alt_mirror = np.abs(alt_c * ref_x - alt_s * ref_y)
            alt_lean = np.where(alt_straight >= alt_mirror, alt_s, -alt_s)
            alt_fwd = (alt_c * ref_x + alt_lean * ref_y) >= 0.0
            alt_x = np.where(alt_fwd, alt_c, -alt_c)
            alt_y = np.where(alt_fwd, alt_lean, -alt_lean)

            ambiguous = usable & (root_count >= 2) & (alt_l > 0.0)
            if ambiguous.any():
                radius = np.maximum(L, material_width) * 1.5
                cos2 = ux * ux - uy * uy
                sin2 = 2.0 * ux * uy
                switched = 0
                for i in np.flatnonzero(ambiguous):
                    near = ((np.abs(x - x[i]) < radius[i])
                            & (np.abs(y - y[i]) < radius[i]))
                    near[i] = False
                    if near.sum() < 2:
                        continue
                    mc, ms = cos2[near].mean(), sin2[near].mean()
                    if mc * mc + ms * ms < 1e-6:
                        continue
                    keep_score = cos2[i] * mc + sin2[i] * ms
                    alt_score = ((alt_x[i] ** 2 - alt_y[i] ** 2) * mc
                                 + (2.0 * alt_x[i] * alt_y[i]) * ms)
                    if alt_score > keep_score:
                        ux[i], uy[i], L[i] = alt_x[i], alt_y[i], alt_l[i]
                        cos2[i] = ux[i] * ux[i] - uy[i] * uy[i]
                        sin2[i] = 2.0 * ux[i] * uy[i]
                        switched += 1
                ambiguous_switched[int(pointer)] = switched

        # Isolated records: no neighbours, so the footprint is all there is.
        alone = row_status == 0
        if alone.any():
            long_x = a[alone] >= b[alone]
            L[alone] = np.where(long_x, a[alone], b[alone])
            W[alone] = np.where(long_x, b[alone], a[alone])
            ux[alone] = np.where(long_x, 1.0, 0.0)
            uy[alone] = np.where(long_x, 0.0, 1.0)

        dir_x[rows], dir_y[rows] = ux, uy
        length[rows] = np.maximum(L, 1e-3)
        width[rows] = np.maximum(W, 1e-3)
        status[rows] = row_status

    residual = (np.abs(length * np.abs(dir_x) + width * np.abs(dir_y) - ex)
                + np.abs(length * np.abs(dir_y) + width * np.abs(dir_x) - ey))
    return {
        "dir_x": dir_x, "dir_y": dir_y,
        "length": length, "width": width,
        "status": status, "runs": runs, "residual": residual,
        "material_width": widths,
        "ambiguous_switched": ambiguous_switched,
    }
