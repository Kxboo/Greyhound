"""Distance tiers for heavy models (many instances or many triangles): about 12% of the triangles, then a bare blob.

Plain position+index meshes (the viewer has no materials). Needs the `meshoptimizer` Python package; without it the
tiers are skipped and the viewer just draws the full mesh (the most detailed LOD).
"""
import json
import struct
from pathlib import Path

import numpy as np


def _read(path):
    b = path.read_bytes()
    magic, nv, ni = struct.unpack_from('<III', b, 0)
    pos = np.frombuffer(b, np.float32, nv * 3, 12).reshape(-1, 3).copy()
    idx = np.frombuffer(b, np.uint32, ni, 12 + nv * 12).copy()
    return magic, pos, idx


def _weld(pos, idx):
    """Merge vertices at the same position (0.01 in) so edges can collapse. One int64 key per vertex: far faster than np.unique(axis=0)."""
    q = np.round((pos - pos.min(0)) * 100).astype(np.int64)
    if q.max() < (1 << 21):
        key = (q[:, 0] << 42) | (q[:, 1] << 21) | q[:, 2]
        _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    else:
        _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    return pos[first], inv.reshape(-1)[idx].astype(np.uint32)


def _simplify(mo, pos, idx, tris, sloppy):
    dst = np.zeros(len(idx), np.uint32)
    target = max(3, tris * 3)
    if sloppy:
        n = mo.simplify_sloppy(dst, idx, pos, target_index_count=target, target_error=1.0)
    else:
        n = mo.simplify(dst, idx, pos, target_index_count=target, target_error=1.0)
    return dst[:n]


def _compact(pos, idx):
    used, inv = np.unique(idx, return_inverse=True)
    return pos[used], inv.astype(np.uint32)


def _write(path, magic, pos, idx):
    path.write_bytes(struct.pack('<III', magic, len(pos), len(idx)) + pos.astype(np.float32).tobytes() + idx.astype(np.uint32).tobytes())


def is_heavy(m):
    return m['trisLow'] >= 300 or m['trisLow'] * m['count'] >= 150000 or m['count'] >= 500


def _one(args):
    n, src, t1, t2 = args
    import meshoptimizer as mo
    magic, pos, idx = _read(Path(src))
    tris = len(idx) // 3
    wp, wi = _weld(pos, idx)
    a = _simplify(mo, wp, wi, max(40, int(tris * 0.12)), False) if tris > 150 else wi
    b = _simplify(mo, wp, wi, max(12, min(30, tris // 20)), True) if tris > 150 else wi
    for path, ii in ((Path(t1), a), (Path(t2), b)):
        if len(ii) < 3:
            if path == Path(t2):
                lo, hi = wp.min(0), wp.max(0)
                corners = np.array([[x, y, z] for z in (lo[2], hi[2]) for y in (lo[1], hi[1]) for x in (lo[0], hi[0])], np.float32)
                cube = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
                _write(path, magic, corners, np.array(cube, np.uint32))
                continue
            ii = wi
        p2, i2 = _compact(wp, ii)
        _write(path, magic, p2, i2)
    return n


def build(viewer, models, progress=None):
    try:
        import meshoptimizer  # noqa: F401
    except Exception:
        (viewer / 'lod_index.json').write_text('[]')
        return dict(lod_models=0, note='meshoptimizer is not installed; distance tiers skipped')
    from multiprocessing import Pool
    out = viewer / 'meshes_lod'
    out.mkdir(exist_ok=True)
    from .library import Library
    lib = Library()
    jobs, names = [], []
    for m in models:
        if not is_heavy(m):
            continue
        n = m['name']
        src = viewer / 'meshes' / f'{n}.bin'
        if not src.exists():
            continue
        names.append(n)
        t1, t2 = out / f'{n}.t1.bin', out / f'{n}.t2.bin'
        if not (t1.exists() and t2.exists()) and not lib.fetch_tiers(n, out):
            jobs.append((n, str(src), str(t1), str(t2)))
    done = 0
    if jobs:
        with Pool(min(10, len(jobs))) as pool:   # biggest models first so no worker is left holding the largest one at the end
            jobs.sort(key=lambda j: -Path(j[1]).stat().st_size)
            for _ in pool.imap_unordered(_one, jobs):
                done += 1
                if progress:
                    progress(done, len(jobs), f'Building distance tiers {done}/{len(jobs)}...')
    if jobs and progress:
        progress(len(jobs), len(jobs), 'Saving the new distance tiers to the shared library...')
    for j in jobs:
        lib.add_tiers(j[0], out)
    (viewer / 'lod_index.json').write_text(json.dumps(names))
    return dict(lod_models=len(names), tiers_built=len(jobs), tiers_from_library=len(names) - len(jobs))


def write_meshpack(viewer, models, extra_names=(), progress=None):
    """One file with every model's meshes (most detailed LOD + tiers), so a native viewer reads a single file instead of ~3,000.

    meshpack.bin = the PWG1 blobs back to back; meshpack.json = {model name: [[offset, length] or null, x3]} (tiers t0, t1, t2).
    """
    index, pos = {}, 0
    with open(viewer / 'meshpack.bin', 'wb') as out:
        names = [m['name'] for m in models] + [n for n in extra_names if n not in {m['name'] for m in models}]
        for k, n in enumerate(names):
            if progress and k % 100 == 0:
                progress(k, len(names), f'Writing the viewer mesh pack {k}/{len(names)}...')
            entry = []
            for rel in (f'meshes/{n}.bin', f'meshes_lod/{n}.t1.bin', f'meshes_lod/{n}.t2.bin'):
                f = viewer / rel
                if f.exists():
                    b = f.read_bytes()
                    out.write(b)
                    entry.append([pos, len(b)])
                    pos += len(b)
                else:
                    entry.append(None)
            index[n] = entry
    (viewer / 'meshpack.json').write_text(json.dumps(index))
    return dict(meshpack_bytes=pos, meshpack_models=len(index))
