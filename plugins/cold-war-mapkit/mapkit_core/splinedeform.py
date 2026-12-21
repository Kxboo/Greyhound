"""Spline deformation for the viewer: applies Cold War's spline segment math to a source mesh in numpy.

The position math is the same as Greyhound's bake_cw_splines.Splines.deform (itself taken from the game's
GpuSplinedModelInstance / GpuSplineSegment compute shader): instance record = 25 floats (100 bytes), segment record
= 48 floats (192 bytes). Doing it here means the viewer needs only the source model and the captured spline buffers,
not one baked, textured CAST folder per spline.
"""
import struct

import numpy as np

EPS = struct.unpack('>d', bytes.fromhex('BE6777A5C0000000'))[0]
SIN_PI = struct.unpack('>d', bytes.fromhex('3E7777A5C0000000'))[0]
AXES = np.array([
    np.eye(3), [[-1, SIN_PI, 0], [-SIN_PI, -1, 0], [0, 0, 1]],
    [[EPS, -1, 0], [1, EPS, 0], [0, 0, 1]], [[EPS, 1, 0], [-1, EPS, 0], [0, 0, 1]],
    [[EPS, 0, -1], [0, 1, 0], [1, 0, EPS]], [[EPS, 0, 1], [0, 1, 0], [-1, 0, EPS]],
])


def normalize(v):
    length = np.linalg.norm(v, axis=-1, keepdims=True)
    if not np.isfinite(length).all() or np.any(length <= 1e-12):
        raise ValueError('zero or nonfinite direction in spline deformation')
    return v / length


class Splines:
    def __init__(self, instances: bytes, segments: bytes):
        if not instances or len(instances) % 100 or not segments or len(segments) % 192:
            raise ValueError('truncated or empty spline records (expected strides 100/192)')
        self.instances = np.frombuffer(instances, '<f4').reshape(-1, 25).astype(float)
        self.indices = np.frombuffer(instances, '<u4').reshape(-1, 25)[:, 9:12]
        self.segments = np.frombuffer(segments, '<f4').reshape(-1, 48).astype(float)

    def deform(self, vertices, index):
        if not 0 <= index < len(self.instances):
            raise ValueError('spline instance index out of range')
        f = self.instances[index]
        begin, end, axis = map(int, self.indices[index])
        if not 0 <= begin < end <= len(self.segments) or axis > 5:
            raise ValueError('invalid segment range or spline axis')
        if not np.isfinite(np.r_[f[:9], f[12:]]).all() or f[0] <= 0 or f[1] <= 0 or f[6] <= 0 or f[12] <= 0:
            raise ValueError('invalid spline extent, length, scale, or transform')
        records = self.segments[begin:end]
        if not np.isfinite(records).all() or np.any(records[:, 1] <= 0) or np.any(np.diff(records[:, 0]) <= 0):
            raise ValueError('invalid segment length, ordering, or coefficients')
        vertices = np.asarray(vertices, dtype=float)
        p = ((vertices * f[12]) @ f[16:25].reshape(3, 3) + f[13:16]) @ AXES[axis]
        p = p * f[6] - f[2:5]
        p[:, 1] += f[8]
        p[:, 2] += f[7]
        distance = p[:, 0] / f[0] * f[1] + f[5]
        selected = np.maximum(0, np.searchsorted(records[:, 0], distance, side='right') - 1)
        g = records[selected]
        t = (distance - g[:, 0]) / g[:, 1]
        u = np.minimum(t, 1)[:, None]
        coeff = g[:, 2:14].reshape(-1, 4, 3)
        der = g[:, 14:23].reshape(-1, 3, 3)
        tangent = normalize(der[:, 0] * u * u + der[:, 1] * u + der[:, 2])
        x, y, z = tangent.T
        side = np.column_stack((-y, x, np.zeros_like(x)))
        vertical_case = np.hypot(x, y) <= float(np.float32(.01))
        side[vertical_case] = np.column_stack((z, np.zeros_like(x), -x))[vertical_case]
        side = normalize(side)
        vertical = np.cross(tangent, side)
        aligned = g[:, 23:32].reshape(-1, 3, 3)
        side = np.einsum('ni,nij->nj', side, aligned)
        vertical = np.einsum('ni,nij->nj', vertical, aligned)
        a = (((g[:, 47:48] * u + g[:, 46:47]) * u + g[:, 45:46]) * u + g[:, 44:45])
        side_bank = np.cos(a) * side - np.sin(a) * vertical
        up_bank = np.sin(a) * side + np.cos(a) * vertical
        t3 = t[:, None]
        center = ((coeff[:, 3] * t3 + coeff[:, 2]) * t3 + coeff[:, 1]) * t3 + coeff[:, 0]
        after = t > 1
        if after.any():          # (2026-12-16) only the rows past the end are worked out (before: every row, then most thrown away); same arithmetic per row
            center[after] = coeff[after].sum(axis=1) + (t3[after] - 1) * g[after][:, 1:2] * np.einsum('ni,nij->nj', tangent[after], aligned[after])
        q = center + p[:, 1:2] * side_bank + p[:, 2:3] * up_bank
        result = np.einsum('ni,nij->nj', q, g[:, 32:41].reshape(-1, 3, 3)) + g[:, 41:44]
        if not np.isfinite(result).all():
            raise ValueError('nonfinite deformed output')
        return result

    def deform_normals(self, vertices, normals, index):
        """the normals of the bent mesh, exactly as Greyhound's CWSplineBake::Normal: the bend's local Jacobian from central differences
        (step 1e-3 along x, y, z, scaled by 500), the normal through its inverse transpose (cofactors / determinant), made unit length.
        -> (normals, ok mask). Where the determinant is not finite or <= 1e-10 Greyhound gives no normal: ok is False there and the
        source normal is kept."""
        v = np.asarray(vertices, dtype=float)
        n = np.asarray(normals, dtype=float)
        rows = []
        for i in range(3):
            step = np.zeros(3)
            step[i] = 1e-3
            rows.append((self.deform(v + step, index) - self.deform(v - step, index)) * 500.0)
        r0, r1, r2 = rows
        c12, c20, c01 = np.cross(r1, r2), np.cross(r2, r0), np.cross(r0, r1)
        det = np.einsum('ni,ni->n', r0, c12)
        ok = np.isfinite(det) & (det > 1e-10)
        safe = np.where(ok, det, 1.0)[:, None]
        out = (c12 * n[:, 0:1] + c20 * n[:, 1:2] + c01 * n[:, 2:3]) / safe
        length = np.linalg.norm(out, axis=1, keepdims=True)
        ok &= np.isfinite(length[:, 0]) & (length[:, 0] > 1e-12)
        out = np.where(ok[:, None], out / np.where(length > 1e-12, length, 1.0), n)
        return out, ok

    def deform_with_normals(self, vertices, normals, index):
        """(2026-12-16, Takedown: 10.5 minutes bending 19,242 placements, 86% of it the normals' six extra bends, each its own call) the
        position bend AND deform_normals in ONE call of deform: the vertices and their six steps (+-1e-3 along x, y, z) stacked, bent
        together, split again. Every row goes through the same arithmetic as before, so positions and normals are the same as deform() then
        deform_normals() (research/export_speed_20261216/spline_bend/compare_bend.py). A row that fails fails the whole call, as before
        (deform_normals raised on its own failing steps). -> (positions, normals, ok mask)"""
        v = np.asarray(vertices, dtype=float)
        n = np.asarray(normals, dtype=float)
        k = len(v)
        parts = [v]
        for i in range(3):
            step = np.zeros(3)
            step[i] = 1e-3
            parts += [v + step, v - step]
        out = self.deform(np.concatenate(parts), index)
        r0, r1, r2 = ((out[(1 + 2 * i) * k:(2 + 2 * i) * k] - out[(2 + 2 * i) * k:(3 + 2 * i) * k]) * 500.0 for i in range(3))
        c12, c20, c01 = np.cross(r1, r2), np.cross(r2, r0), np.cross(r0, r1)
        det = np.einsum('ni,ni->n', r0, c12)
        ok = np.isfinite(det) & (det > 1e-10)
        safe = np.where(ok, det, 1.0)[:, None]
        nn = (c12 * n[:, 0:1] + c20 * n[:, 1:2] + c01 * n[:, 2:3]) / safe
        length = np.linalg.norm(nn, axis=1, keepdims=True)
        ok &= np.isfinite(length[:, 0]) & (length[:, 0] > 1e-12)
        nn = np.where(ok[:, None], nn / np.where(length > 1e-12, length, 1.0), n)
        return out[:k], nn, ok

    def deform_exact_normals(self, vertices, normals, index):
        """(2026-12-16, the user: "spline normals computed exactly instead of with 6 extra bends per vertex") the bend AND the exact
        Jacobian of the bend in one pass: positions with the same arithmetic as deform() (byte for byte), normals through the analytic
        derivative instead of deform_normals' central differences (step 1e-3: six more bends per vertex). The normal maths after the
        Jacobian is deform_normals' own (cofactors / determinant, unit length, the source normal kept where the determinant is not > 1e-10).
        -> (positions, normals, ok mask)"""
        if not 0 <= index < len(self.instances):
            raise ValueError('spline instance index out of range')
        f = self.instances[index]
        begin, end, axis = map(int, self.indices[index])
        if not 0 <= begin < end <= len(self.segments) or axis > 5:
            raise ValueError('invalid segment range or spline axis')
        if not np.isfinite(np.r_[f[:9], f[12:]]).all() or f[0] <= 0 or f[1] <= 0 or f[6] <= 0 or f[12] <= 0:
            raise ValueError('invalid spline extent, length, scale, or transform')
        records = self.segments[begin:end]
        if not np.isfinite(records).all() or np.any(records[:, 1] <= 0) or np.any(np.diff(records[:, 0]) <= 0):
            raise ValueError('invalid segment length, ordering, or coefficients')
        vertices = np.asarray(vertices, dtype=float)
        n_in = np.asarray(normals, dtype=float)
        # ---- positions: deform()'s arithmetic, unchanged
        p = ((vertices * f[12]) @ f[16:25].reshape(3, 3) + f[13:16]) @ AXES[axis]
        p = p * f[6] - f[2:5]
        p[:, 1] += f[8]
        p[:, 2] += f[7]
        distance = p[:, 0] / f[0] * f[1] + f[5]
        selected = np.maximum(0, np.searchsorted(records[:, 0], distance, side='right') - 1)
        g = records[selected]
        t = (distance - g[:, 0]) / g[:, 1]
        u = np.minimum(t, 1)[:, None]
        coeff = g[:, 2:14].reshape(-1, 4, 3)
        der = g[:, 14:23].reshape(-1, 3, 3)
        traw = der[:, 0] * u * u + der[:, 1] * u + der[:, 2]
        tangent = normalize(traw)
        x, y, z = tangent.T
        side0 = np.column_stack((-y, x, np.zeros_like(x)))
        vertical_case = np.hypot(x, y) <= float(np.float32(.01))
        side0[vertical_case] = np.column_stack((z, np.zeros_like(x), -x))[vertical_case]
        side_n = normalize(side0)
        vert_n = np.cross(tangent, side_n)
        aligned = g[:, 23:32].reshape(-1, 3, 3)
        side = np.einsum('ni,nij->nj', side_n, aligned)
        vertical = np.einsum('ni,nij->nj', vert_n, aligned)
        a = (((g[:, 47:48] * u + g[:, 46:47]) * u + g[:, 45:46]) * u + g[:, 44:45])
        ca, sa = np.cos(a), np.sin(a)
        side_bank = ca * side - sa * vertical
        up_bank = sa * side + ca * vertical
        t3 = t[:, None]
        center = ((coeff[:, 3] * t3 + coeff[:, 2]) * t3 + coeff[:, 1]) * t3 + coeff[:, 0]
        after = t > 1
        if after.any():
            center[after] = coeff[after].sum(axis=1) + (t3[after] - 1) * g[after][:, 1:2] * np.einsum('ni,nij->nj', tangent[after], aligned[after])
        q = center + p[:, 1:2] * side_bank + p[:, 2:3] * up_bank
        M = g[:, 32:41].reshape(-1, 3, 3)
        result = np.einsum('ni,nij->nj', q, M) + g[:, 41:44]
        if not np.isfinite(result).all():
            raise ValueError('nonfinite deformed output')
        # ---- the exact derivative. dq/dp_y = side_bank, dq/dp_z = up_bank; dq/dp_x = dt/dp_x * dq/dt, dt/dp_x = f1 / (f0 * segment length)
        dt = (2 * der[:, 0] * u + der[:, 1])          # d traw / du
        tl = np.linalg.norm(traw, axis=1, keepdims=True)
        dT = (dt - tangent * np.einsum('ni,ni->n', tangent, dt)[:, None]) / tl
        ds0 = np.column_stack((-dT[:, 1], dT[:, 0], np.zeros(len(dT))))
        ds0[vertical_case] = np.column_stack((dT[:, 2], np.zeros(len(dT)), -dT[:, 0]))[vertical_case]
        sl = np.linalg.norm(side0, axis=1, keepdims=True)
        dS = (ds0 - side_n * np.einsum('ni,ni->n', side_n, ds0)[:, None]) / sl
        dV = np.cross(dT, side_n) + np.cross(tangent, dS)
        dside = np.einsum('ni,nij->nj', dS, aligned)
        dvert = np.einsum('ni,nij->nj', dV, aligned)
        da = ((3 * g[:, 47:48] * u + 2 * g[:, 46:47]) * u + g[:, 45:46])
        d_side_bank = -sa * da * side + ca * dside - ca * da * vertical - sa * dvert
        d_up_bank = ca * da * side + sa * dside - sa * da * vertical + ca * dvert
        dq_dt = ((3 * coeff[:, 3] * t3 + 2 * coeff[:, 2]) * t3 + coeff[:, 1]) + p[:, 1:2] * d_side_bank + p[:, 2:3] * d_up_bank
        if after.any():          # past the end: a straight line along the end tangent; nothing else changes with t (u stays 1)
            dq_dt[after] = g[after][:, 1:2] * np.einsum('ni,nij->nj', tangent[after], aligned[after])
        dq_dpx = dq_dt * (f[1] / f[0] / g[:, 1])[:, None]
        L = (f[12] * f[16:25].reshape(3, 3)) @ AXES[axis] * f[6]          # dp = dv @ L
        Jp = np.stack([dq_dpx, side_bank, up_bank], axis=1)          # rows: dq/dp_x, dq/dp_y, dq/dp_z
        J = np.einsum('ij,njk->nik', L, np.einsum('nij,njk->nik', Jp, M))          # rows: d result / d v_x, v_y, v_z
        r0, r1, r2 = J[:, 0], J[:, 1], J[:, 2]
        c12, c20, c01 = np.cross(r1, r2), np.cross(r2, r0), np.cross(r0, r1)
        det = np.einsum('ni,ni->n', r0, c12)
        ok = np.isfinite(det) & (det > 1e-10)
        safe = np.where(ok, det, 1.0)[:, None]
        nn = (c12 * n_in[:, 0:1] + c20 * n_in[:, 1:2] + c01 * n_in[:, 2:3]) / safe
        length = np.linalg.norm(nn, axis=1, keepdims=True)
        ok &= np.isfinite(length[:, 0]) & (length[:, 0] > 1e-12)
        nn = np.where(ok[:, None], nn / np.where(length > 1e-12, length, 1.0), n_in)
        return result, nn, ok
