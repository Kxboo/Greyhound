"""Spline models (cables, pipes, rails, kerbs: one source model bent along a path, once per placement) as Black Ops 3 models.

Cold War bends these on the graphics card; Black Ops 3 has no such thing, so every placement is baked into its real shape. Greyhound does the
baking from the running game (assets export-splines: one CAST model per placement, in the map's coordinates around the placement's position).
A map has thousands of them (U-Bahn: 1,868 placements of 29 source models, 5.0 million triangles), far too many to be one model each, so the baked
shapes are merged and cut into pieces exactly like the world surfaces (world.py: a grid, at most 60,000 vertices of one material and 250 materials
a piece); every piece is one model standing at the map origin and <set>_splines.map puts them all back.

    cw_bo3.py splines [--cache MAP_KIT_CACHE_FOLDER] [--set NAME] [--out DIR] [--cell N] [--zip]        the map loaded in the running game
    cw_bo3.py splines --from FOLDER --materials FOLDER ...                                              arrays saved earlier (world.npz layout)

--cache: a Map Kit cache of the same map (its source/spline_models.json is the placement list); without it the placements are read from the game now.
NOT EXPORTABLE YET, said in the report: lower levels of detail for the pieces (only the full-detail shape is baked).
"""
import json
import os
import shutil
import time
from pathlib import Path

import numpy as np

from . import cast, world
from . import trace


def read_cast(path):
    """the meshes of a CAST model -> [(positions in inches, normals, uv, colour 0..255 uint8, faces, material name)]"""
    nodes = cast.read(open(path, 'rb').read())
    names = {n.hash: n.text('n') for n in nodes if n.ident == b'matl' and 'n' in n.props}
    out = []
    for n in nodes:
        if n.ident != b'mesh' or 'vp' not in n.props or 'f' not in n.props:
            continue
        vp = n.arr('vp').astype(np.float32) / np.float32(2.54)
        if not len(vp):
            continue
        vn = n.arr('vn').astype(np.float32) if 'vn' in n.props else np.tile(np.float32([0, 0, 1]), (len(vp), 1))
        ln = np.sqrt((vn * vn).sum(axis=1, keepdims=True))
        vn = vn / np.where(ln > 0, ln, 1)
        uv = n.arr('u0').astype(np.float32) if 'u0' in n.props else np.zeros((len(vp), 2), np.float32)
        vc = n.arr('vc').astype('<u4').view(np.uint8).reshape(-1, 4) if 'vc' in n.props else np.full((len(vp), 4), 255, np.uint8)
        f = n.arr('f').astype(np.int64).reshape(-1, 3)
        out.append((vp, vn.astype(np.float32), uv, vc, f, names.get(int(n.arr('m')[0]), 'default') if 'm' in n.props else 'default'))
    return out


def finished_bake(work, wanted):
    """a bake an earlier run finished in this work folder (Greyhound's report says complete and it has at least `wanted` placements),
    newest first -> (folder, rows of its placements.json), or None"""
    for b in sorted(Path(work).glob('bake_*'), reverse=True):
        try:
            rep = json.loads((b / 'spline_export_report.json').read_text(encoding='utf8'))
            baked = json.loads((b / 'placements.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        if rep.get('complete') and not rep.get('failed') and baked and len(baked) >= wanted:
            return b, baked
    return None


def bake_live(work, cache=None, say=print, fresh=False):
    """Greyhound bakes every spline placement of the loaded map -> (folder with one CAST folder per placement, rows of its placements.json).
    A bake that an earlier run finished in this folder is used again (the game is then not needed), unless fresh."""
    common, gh = world._mapkit()
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    placements = Path(cache) / 'source' / 'spline_models.json' if cache else None
    if not placements or not placements.is_file():
        say('reading the placements of the loaded map (no Map Kit cache given)')
        root = work / 'placements'
        code, out, err = gh.placements(root, non_static=True)
        found = sorted(root.rglob('spline_models.json'))
        if not found:
            raise world.WorldError('the placement read gave no spline list (is Cold War running with the map loaded?): ' + (err or out)[-200:])
        placements = found[-1]
    rows = json.loads(Path(placements).read_text(encoding='utf8'))
    if not rows:
        return None, []
    old = None if fresh else finished_bake(work, len(rows))
    if old is not None:
        say('Continuing from the %d spline placements already baked in this folder (the game is not needed for this step).' % len(old[1]))
        return old
    cap = work / 'capture'
    gh.rawfile_capture('cw_pool_01B_gfx_map_headers', ['--cw-splines', '--cw-map-data', '--cw-skip-placements', '--cw-skip-entities', '--cw-skip-collision'], cap)
    ctrl = sorted(cap.glob('black_ops_cw/xrawfiles/cw_pool_01B_*/splined_models.json'))
    if not ctrl:
        raise world.WorldError('the spline paths could not be captured from the game (is Cold War still on this map?)')
    bake = work / ('bake_' + time.strftime('%H%M%S'))          # Greyhound wants a folder that does not exist yet
    t_bake = time.time()
    stop = world.heartbeat('bending %d spline placements' % len(rows), bake, say)
    try:
        # --vertex-colors: without it Greyhound's command line writes every corner white (see bake_numpy below)
        code, out, err = gh.run(['assets', 'export-splines', '--placements', placements, '--spline-controls', ctrl[-1], '--output', bake,
                                 '--model-format', 'cast', '--no-model-images', '--vertex-colors', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=7200)
    finally:
        stop()
    baked = json.loads((bake / 'placements.json').read_text(encoding='utf8')) if (bake / 'placements.json').is_file() else []
    if not baked:
        raise world.WorldError('Greyhound baked no splines: ' + (err or out)[-300:])
    return bake, baked

def paths_fit(instances, segments, rows):
    """(2026-12-16) do these spline buffers belong to this map: every placement's instance inside the instance buffer and that instance's
    segment range inside the segment buffer -> (ok, what was checked or why not)"""
    import numpy as np
    if not instances or len(instances) % 100 or not segments or len(segments) % 192:
        return False, 'buffers of %d / %d bytes (records of 100 / 192)' % (len(instances or b''), len(segments or b''))
    n_i, n_s = len(instances) // 100, len(segments) // 192
    u = np.frombuffer(instances, '<u4').reshape(-1, 25)
    used = sorted({int(r['SplineInstanceIndex']) for r in rows})
    if used[0] < 0 or used[-1] >= n_i:
        return False, 'placements name instance %d, the buffer has %d' % (used[-1], n_i)
    bad = [i for i in used if not (0 <= int(u[i, 9]) < int(u[i, 10]) <= n_s)]
    if bad:
        return False, '%d of %d instances have segments outside the %d segments (e.g. instance %d)' % (len(bad), len(used), n_s, bad[0])
    return True, '%d instances, %d segments; all %d placements fit' % (n_i, n_s, len(rows))


def _paths_offline(cache, work, say):
    """the spline buffers read from the map's prepared zone by the offline toolkit (cw_splines.py) -> ((instances, segments), None) or (None, why)"""
    import subprocess
    import sys
    from . import gamepictures, vehicles
    probe = gamepictures.probe_folder()
    if probe is None or not (probe / 'cw_splines.py').is_file():
        return None, 'the offline toolkit (cw_splines.py) is not set up on this install'
    zone, why = vehicles.zone_for(cache, say) if cache is not None else (None, 'no map cache')
    if not zone:
        return None, 'the map\'s zone was not found (%s)' % why
    out = Path(work) / 'spline_paths_offline'
    out.mkdir(parents=True, exist_ok=True)
    code = ('import sys; sys.path.insert(0, %r); import cw_splines; pz, W = cw_splines.open_zone(%r)\n'
            'B = cw_splines.spline_buffers(pz, W) if W is not None else {"error": "no gfx_map record"}\n'
            'if "error" in B: print("ERROR", B["error"]); sys.exit(3)\n'
            'open(%r, "wb").write(B["instances"]); open(%r, "wb").write(B["segments"]); print("OK", len(B["instances"]), len(B["segments"]))') % (
        str(probe), zone, str(out / 'instances.bin'), str(out / 'segments.bin'))
    r = subprocess.run([sys.executable, '-I', '-c', code], cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not (out / 'instances.bin').is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return None, 'zone %s not read (%s)' % (zone, last or 'exit %d' % r.returncode)
    return ((out / 'instances.bin').read_bytes(), (out / 'segments.bin').read_bytes()), None


def _paths_live(gh, cap, say):
    """the spline buffers from the running game (Greyhound's gfx_map capture): separate files, or Greyhound's packed small_records.bin when it
    read both buffers twice unchanged (its own refusal of a header pool that changed meanwhile does not concern these two)"""
    try:
        gh.rawfile_capture('cw_pool_01B_gfx_map_headers', ['--cw-splines', '--cw-map-data', '--cw-skip-placements', '--cw-skip-entities', '--cw-skip-collision'], cap)
    except Exception as e:          # noqa: BLE001 - what it wrote is still looked at
        say('   spline paths: Greyhound\'s read of the running game stopped (%s: %s); looking at what it wrote' % (type(e).__name__, e))
    found = sorted(Path(cap).glob('black_ops_cw/xrawfiles/cw_pool_01B_*/splines/instances.bin'))
    if found:
        folder = found[-1].parent
        return ((folder / 'instances.bin').read_bytes(), (folder / 'segments.bin').read_bytes()), None
    for ev in sorted(Path(cap).glob('black_ops_cw/xrawfiles/cw_pool_01B_*/evidence.json'), reverse=True):
        try:
            d = json.loads(ev.read_text(encoding='utf8'))
            st = d.get('storage') or {}
            seen = {v.get('source'): v.get('status') for v in d.get('verifications') or []}
            if 'splines/instances.bin' not in st or 'splines/segments.bin' not in st:
                continue
            if seen.get('splines/instances.bin') != 'unchanged' or seen.get('splines/segments.bin') != 'unchanged':
                return None, 'the packed spline buffers were not read twice unchanged (%s / %s)' % (seen.get('splines/instances.bin'), seen.get('splines/segments.bin'))
            def take(k):
                e = st[k]
                blob = (ev.parent / e['file']).read_bytes()
                return blob[int(e['offset']):int(e['offset']) + int(e['bytes'])]
            return (take('splines/instances.bin'), take('splines/segments.bin')), None
        except (OSError, ValueError, KeyError, TypeError) as e:
            return None, 'Greyhound\'s packed records not read (%s)' % e
    return None, 'Greyhound wrote no spline buffers (is Cold War on this map?)'



def bake_numpy(work, cache, say=print):
    """Every spline placement bent HERE, in numpy, instead of one Greyhound model file per placement (mp_sm_amsterdam 2026-11-27: Greyhound
    wrote 9,783 files in 13 minutes; this takes the 80 source models once). Same maths as Greyhound's CWSplineBake (mapkit splinedeform:
    positions, and normals through the bend's Jacobian); checked against Greyhound's own bake of 150 placements of all 80 source models:
    positions within 0.0004 units, normals, uv, colours and triangles identical.
    -> (arrays in the layout of world.npz, material names, placements left out [(name, why)], number of placements) or None when the map
    has no splines.
    The list of spline placements is the one this same export read from the game in its first minute (placements step), or, without it,
    read from the game here. The spline PATHS come from the first source that fits that list (2026-12-16): the prepared zone offline, the
    running game - each one tried and refused is said."""
    import os
    import shutil
    common, gh = world._mapkit()
    from mapkit_core.splinedeform import Splines
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    cache = Path(cache) if cache else None
    # (2026-12-16, mp_hub / cp_ger_hub: THE SPLINES PART WAS NOT MADE) the spline paths came only from the running game: at 10:03 pm Cold War held
    # ANOTHER map in that slot (23 records, matching no prepared map; the hub has 163), Greyhound refused its own read (a header changed while
    # it read) and wrote the small records packed (small_records.bin), which this step did not open. Now: the placement list first, then the
    # paths from the FIRST source that FITS it (every placement's instance and that instance's segments inside the buffers):
    #   1. the map's prepared zone, offline (cw_splines.py of the toolkit; byte-identical to the live read: cp_takedown 19,243 records),
    #   2. the running game (separate files, or Greyhound's packed small_records.bin when it read both buffers twice unchanged),
    #   (2026-12-17) never what an earlier read left in the map's cache.
    # A source that does not fit is said and refused: the splines are never bent along another map's paths.
    # 1. the spline placements: this export's own read of the map, else read from the game now
    src_rows = cache / 'source' / 'spline_models.json' if cache is not None else None
    if src_rows is None or not src_rows.is_file():
        trace.begin('reading the spline placements from the game', 'Greyhound.exe placements')
        root = work / 'placements'
        try:
            gh.placements(root, non_static=True)
        finally:
            trace.end()
        found = sorted(root.rglob('spline_models.json'))
        if not found:
            raise world.WorldError('the spline placements could not be read from the game (is Cold War on this map?)')
        src_rows = found[-1]
    rows = [r for r in json.loads(Path(src_rows).read_text(encoding='utf8')) if isinstance(r.get('SplineInstanceIndex'), int) and r.get('SourceName')]
    if not rows:
        return None
    # 2. the spline paths
    sd = work / 'spline_paths_read'
    sd.mkdir(parents=True, exist_ok=True)
    tried = []
    for label, get in (('the map\'s prepared game files (offline)', lambda: _paths_offline(cache, work, say)),
                       ('the running game', lambda: _paths_live(gh, work / 'spline_paths', say))):
        try:
            got, why = get()
        except Exception as e:          # noqa: BLE001 - said below, the next source is tried
            got, why = None, '%s: %s' % (type(e).__name__, e)
        if got is None:
            tried.append('%s: %s' % (label, why))
            continue
        ok, fit = paths_fit(got[0], got[1], rows)
        if not ok:
            tried.append('%s: DOES NOT FIT this map\'s %d spline placements (%s) - another map\'s paths?' % (label, len(rows), fit))
            continue
        (sd / 'instances.bin').write_bytes(got[0])
        (sd / 'segments.bin').write_bytes(got[1])
        say('   spline paths: from %s (%s)%s' % (label, fit, ('; not used: ' + ' | '.join(tried)) if tried else ''))
        break
    else:
        raise world.WorldError('no source of the spline paths fits this map\'s %d spline placements: %s' % (len(rows), ' | '.join(tried)))
    sp = Splines((sd / 'instances.bin').read_bytes(), (sd / 'segments.bin').read_bytes())
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    names = sorted({r['SourceName'] for r in rows})
    nf = work / 'spline_sources.json'
    nf.write_text(json.dumps(names), encoding='utf8')
    src = work / 'spline_sources'
    trace.begin('exporting the %d source models of the splines once (bent here, not one file per placement)' % len(names), 'Greyhound.exe assets export')
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'
    try:
        # WITH their materials and pictures, as the models part exports models (mp_sm_amsterdam 2026-11-27: exported without, then asked for by
        # material name, 42 of 115 spline materials came back with no text at all - Greyhound's material list does not have a material the game
        # has not loaded - and those splines showed the default texture in Radiant; the model's own export writes them from its material refs)
        # --vertex-colors (2026-12-01, mp_nuketown_cw): Greyhound's command line writes every corner white (255 255 255 255) unless asked
        # (AssetCli.cpp sets exportvtxcolor from this switch), as live.py already knew for the placed models. Without it every spline decal
        # covered its whole triangle: spline piece x0_ym1 had 0 of 81,399 sand-decal corners below alpha 255, the placed fence
        # p9_nt6_wood_fence_painted_128 3,612 of 7,614 (Cold War fades decal layers by vertex alpha). Live check of splm/p9_nt6_wood_fence_128
        # most detailed level: alpha < 255 on 0 corners without the switch, on 4,232 of 6,038 with it (sand decal 1,174 of 1,542).
        code, out, err = gh.run(['assets', 'export', '--type', 'model', '--names-file', nf, '--bo4-name-database', gh.NAME_DB, '--model-format', 'cast',
                                 '--all-lods', '--vertex-colors', '--model-images', '--image-format', 'png', '--image-names', '--global-images', '--flat-materials',
                                 '--export-root', src, '--json'], timeout=3600)
    finally:
        trace.end()
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    xm = src / 'black_ops_cw' / 'xmodels'
    meshes = {}
    for n in names:
        files = sorted((xm / n.replace('/', '_')).glob('*.cast'))
        best, best_v = None, -1
        for f in files:          # the most detailed level = the one with the most vertices (the LOD numbers do not say it reliably)
            try:
                m = read_cast(f)
            except (ValueError, KeyError, IndexError):
                continue
            v = sum(len(x[0]) for x in m)
            if v > best_v:
                best, best_v = m, v
        if best:
            meshes[n] = best
    say('   %d of %d source models read' % (len(meshes), len(names)))
    if meshes and all(int(x[3].min()) == 255 for m in meshes.values() for x in m):          # Greyhound wrote no vertex colours: decals would cover whole triangles
        say('   !! NONE of the %d spline source models has a vertex colour (every corner white): their decals will not fade (Cold War blends them by '
            'vertex alpha). Was the Greyhound export run without --vertex-colors?' % len(meshes))
    P, N, T, C, F, M, O = [], [], [], [], [], [], []
    mats, index, base, left = [], {}, 0, []
    t0 = time.time()
    trace.begin('bending %d spline placements (positions and normals)' % len(rows), 'splinedeform.deform')
    one_call = hasattr(sp, 'deform_with_normals')
    # (2026-12-16) exact normals (Takedown, 1.3 million vertices: median 0 degrees from the six-bend ones, 99.9% within 0.00023; 14 of the 15
    # over 1 degree sit on a segment joint, where the six bends of +-0.001 straddle two segments and blend them - up to 60 degrees off).
    # CWBO3_SPLINE_NORMALS=differences: the six-bend normals, as Greyhound's CWSplineBake makes them
    exact = hasattr(sp, 'deform_exact_normals') and os.environ.get('CWBO3_SPLINE_NORMALS', '').strip().lower() not in ('differences', 'old', '0')
    say('   spline normals: %s' % ('exact (the bend\'s own derivative)' if exact else 'six extra bends per vertex (central differences)'))
    for k, r in enumerate(rows):
        trace.item(k + 1, len(rows), r['SourceName'])
        m = meshes.get(r['SourceName'])
        if not m:
            left.append((r.get('Name') or r['SourceName'], 'its source model was not exported from the game'))
            continue
        try:
            for vp, vn, uv, vc, f, mname in m:
                if exact:          # (2026-12-16, the user) normals from the bend's exact derivative: positions byte-identical, 2.1x faster
                    p, nn, _ok = sp.deform_exact_normals(vp.astype(float), vn.astype(float), r['SplineInstanceIndex'])
                elif one_call:          # (2026-12-16) the position and the normals' six steps in ONE bend: same numbers, 1.6x faster
                    p, nn, _ok = sp.deform_with_normals(vp.astype(float), vn.astype(float), r['SplineInstanceIndex'])
                else:          # a Map Kit from before 12-16 beside this plug-in
                    p = sp.deform(vp.astype(float), r['SplineInstanceIndex'])
                    nn, _ok = sp.deform_normals(vp.astype(float), vn.astype(float), r['SplineInstanceIndex'])
                if mname not in index:
                    index[mname] = len(mats)
                    mats.append(mname)
                P.append(p.astype(np.float32))
                N.append(nn.astype(np.float32))
                T.append(uv)
                C.append(vc)
                F.append(f + base)
                M.append(np.full(len(f), index[mname], np.int32))
                O.append(np.full(len(f), k, np.int32))          # (2026-12-10) which placement each triangle is from (one model per placement)
                base += len(vp)
        except ValueError as e:
            left.append((r.get('Name') or r['SourceName'], 'not bent: %s' % e))
    trace.end()
    if left:
        say('   !! %d of %d spline placements were not bent (listed in the report)' % (len(left), len(rows)))
    if not P:
        return None, mats, left, len(rows), src
    tri = np.concatenate(F).astype('<u4')
    arrays = dict(pos=np.concatenate(P), nrm=np.concatenate(N), uv=np.concatenate(T), col=np.concatenate(C), tri=tri, tri_mat=np.concatenate(M),
                  tri_bm=np.zeros(len(tri), np.int32), owner=np.concatenate(O))
    arrays.update(placement_sources([r.get('SourceName') for r in rows]))          # (2026-12-10) for grouping by source model
    return arrays, mats, left, len(rows), src          # src: the source models' export, with their materials' texts and pictures


def _read_chunk(job):
    """(a process of its own) some baked placements -> their meshes joined: (pos, nrm, uv, col, tri numbered inside this chunk, material number per
    triangle, material names of this chunk in first-seen order, placements left out, number of placements)"""
    bake, rows, first = job if len(job) == 3 else (job[0], job[1], 0)
    P, N, T, C, F, M, O = [], [], [], [], [], [], []
    mats, index, base, left = [], {}, 0, []
    for k_row, r in enumerate(rows):
        d = Path(bake) / r['Name']
        files = sorted(d.glob('*.cast')) if d.is_dir() else []
        if not files:
            left.append((r['Name'], 'no baked model'))
            continue
        lod0 = [f for f in files if f.stem.lower().endswith('_lod0')] or files[:1]          # the bake is the most detailed level
        try:
            meshes = read_cast(lod0[0])
        except (ValueError, KeyError, IndexError) as e:
            left.append((r['Name'], 'not readable: %s' % e))
            continue
        off = np.float32([r['Position']['X'], r['Position']['Y'], r['Position']['Z']])
        for vp, vn, uv, vc, f, name in meshes:
            if name not in index:
                index[name] = len(mats)
                mats.append(name)
            P.append(vp + off)
            N.append(vn)
            T.append(uv)
            C.append(vc)
            F.append(f + base)
            M.append(np.full(len(f), index[name], np.int32))
            O.append(np.full(len(f), first + k_row, np.int32))          # (2026-12-10) which placement each triangle is from
            base += len(vp)
    if not P:
        return None, None, None, None, None, None, mats, left, len(rows), None
    return (np.concatenate(P), np.concatenate(N), np.concatenate(T), np.concatenate(C), np.concatenate(F), np.concatenate(M), mats, left, len(rows),
            np.concatenate(O))


def gather(bake, baked, say=print):
    """the baked placements as one set of arrays in the map's coordinates (the layout of world.npz) -> (arrays, material names, placements left out).
    Read by several processes at once (CWBO3_SPLINE_JOBS sets how many, 1 = one after another); the result is the same either way."""
    import os
    want = os.environ.get('CWBO3_SPLINE_JOBS')
    jobs_n = int(want) if want and want.isdigit() else min(12, max(1, (os.cpu_count() or 2) - 2))
    size = 100
    chunks = [(str(bake), baked[i:i + size], i) for i in range(0, len(baked), size)]
    results = None
    if jobs_n > 1 and len(chunks) > 2:
        try:
            from concurrent.futures import ProcessPoolExecutor
            results, read = [], 0
            with ProcessPoolExecutor(max_workers=jobs_n) as ex:
                for res in ex.map(_read_chunk, chunks):
                    results.append(res)
                    read += res[8]
                    trace.item(read, len(baked), 'baked spline placements read')
        except Exception as e:          # noqa: BLE001 - no process could be started: the same work one after another, and said
            say('!! the baked splines could not be read in parallel (%s: %s): reading one after another, which is slower' % (type(e).__name__, e))
            results = None
    if results is None:
        results, read = [], 0
        for c in chunks:
            results.append(_read_chunk(c))
            read += results[-1][8]
            trace.item(read, len(baked), 'baked spline placements read')
    P, N, T, C, F, M, O = [], [], [], [], [], [], []
    mats, index, base, left = [], {}, 0, []
    for pos, nrm, uv, col, tri, tm, names, lo, _n, own in results:
        left += lo
        if pos is None:
            continue
        remap = np.zeros(len(names), np.int32)
        for k, name in enumerate(names):
            if name not in index:
                index[name] = len(mats)
                mats.append(name)
            remap[k] = index[name]
        P.append(pos)
        N.append(nrm)
        T.append(uv)
        C.append(col)
        F.append(tri + base)
        M.append(remap[tm])
        O.append(own)
        base += len(pos)
    if not P:
        return None, mats, left
    tri = np.concatenate(F).astype('<u4')
    arrays = dict(pos=np.concatenate(P), nrm=np.concatenate(N), uv=np.concatenate(T), col=np.concatenate(C), tri=tri, tri_mat=np.concatenate(M),
                  tri_bm=np.zeros(len(tri), np.int32), owner=np.concatenate(O))
    arrays.update(placement_sources([r.get('SourceName') or r.get('SourceModel') or r.get('Name') for r in baked]))          # (2026-12-10)
    return arrays, mats, left


def per_placement():
    """(2026-12-10, the user: single baked placements for people who want to edit them) Advanced options > Models > Splines"""
    import os
    return os.environ.get('CWBO3_SPLINES_PER_PLACEMENT', '').strip().lower() in ('1', 'on', 'yes')


def grouping():
    """(2026-12-10, the user: "why is it combining models from differing splines") how the bent placements become models
    (Advanced options > Models > Splines, CWBO3_SPLINES_PER_PLACEMENT):
      'source'    (default) one model per source model per area: a cable and a kerb never share a model; nearby placements of one source do
      'cell'      every spline in an area merged into one piece, whatever its source (the way before 12-10: fewest models)
      'placement' every placement its own model (most models; for editing them one by one)"""
    v = os.environ.get('CWBO3_SPLINES_PER_PLACEMENT', '').strip().lower()
    if v in ('1', 'on', 'yes', 'placement'):
        return 'placement'
    if v in ('cell', 'area', 'merged'):
        return 'cell'
    return 'source'


def placement_sources(names):
    """the source model of every placement, as arrays saved with the bent shapes: place_src (index per placement) + src_names"""
    names = [str(n or '?') for n in names]
    uniq = sorted(set(names))
    at = {n: i for i, n in enumerate(uniq)}
    return dict(place_src=np.array([at[n] for n in names], np.int32), src_names=np.array(uniq))


def _source_tag(src, room):
    """a short, model-name-safe tag for a source model (splm/p9_nt6_wood_fence_128 -> p9_nt6_wood_fence_128), at most `room` characters"""
    import hashlib
    import re
    t = re.sub(r'[^a-z0-9_]+', '_', str(src).replace('\\', '/').split('/')[-1].lower()).strip('_') or 'spline'
    if len(t) > room:
        t = t[:max(1, room - 7)].rstrip('_') + '_' + hashlib.sha1(str(src).encode()).hexdigest()[:6]
    return t


def _whole_placements(mini, owner, cell):
    """-> [(label, triangle ids)]: whole placements grouped by the grid cell their CENTRE is in (a cable is never cut at a grid line); a group
    past the piece limits (60,000 vertices, 250 materials) is cut like the world (world.pieces)"""
    tri = mini['tri'].astype(np.int64)
    order = np.argsort(owner, kind='stable')
    keys = owner[order]
    ks, starts = np.unique(keys, return_index=True)
    ends = list(starts[1:]) + [len(keys)]
    groups = {}
    for a, b in zip(starts, ends):
        ids = order[a:b]
        p = mini['pos'][np.unique(tri[ids])]
        c = (p.min(axis=0) + p.max(axis=0)) / 2.0
        groups.setdefault((int(np.floor(c[0] / cell)), int(np.floor(c[1] / cell))), []).append(ids)
    out = []
    for (i, j), lists in sorted(groups.items()):
        ids = np.sort(np.concatenate(lists))
        label = 'x%s%d_y%s%d' % ('m' if i < 0 else '', abs(i), 'm' if j < 0 else '', abs(j))
        used = np.unique(tri[ids])
        if len(used) <= world.SURFACE_LIMIT and len(np.unique(mini['tri_mat'][ids])) <= world.MATERIAL_LIMIT:
            out.append((label, ids))
            continue
        sub = dict(mini, tri=mini['tri'][ids], tri_mat=mini['tri_mat'][ids], tri_bm=np.zeros(len(ids), np.int32))
        for lb, part in world.pieces(sub, cell):
            out.append((label + '_' + lb, ids[part]))
    return out


def write_by_source(arrays, info, out_root, prefix, say=print, cell=None):
    """one model per source model per area: the WHOLE placements of each source model grouped by the grid cell their centre is in, so a piece
    holds only one kind of spline and only placements near each other, and no placement is cut at a grid line (only one past the piece limits).
    Models stand at the map origin like the merged pieces."""
    out_root = Path(out_root)
    flip, agree = world.winding(arrays)
    src_tri = arrays['place_src'][arrays['owner']]
    names = [str(x) for x in arrays['src_names']]
    base = prefix[:-len('_splines')] if prefix.lower().endswith('_splines') else prefix
    rows, skipped = [], []
    present = [int(x) for x in np.unique(src_tri)]
    trace.begin('writing the splines of %d source models (one model per source model per area)' % len(present), 'splines.write_by_source')
    for n_done, s in enumerate(present):
        ids_s = np.nonzero(src_tri == s)[0]
        mini = dict(pos=arrays['pos'], nrm=arrays['nrm'], uv=arrays['uv'], col=arrays['col'], tri=arrays['tri'][ids_s],
                    tri_mat=arrays['tri_mat'][ids_s], tri_bm=np.zeros(len(ids_s), np.int32))
        parts = _whole_placements(mini, arrays['owner'][ids_s], cell or world.CELL)
        longest = max(len(lb) for lb, _ in parts) if parts else 0
        tag = _source_tag(names[s], max(8, 60 - len(base) - len('_spl__') - longest))          # the linker cuts names past 63 characters
        for label, mids in parts:
            name = ('%s_spl_%s_%s' % (base, tag, label)).lower()
            if world.all_slivers(mini, mids):
                skipped.append('%s (%d sliver triangles)' % (name, len(mids)))
                continue
            mats, verts, bb = world.write_level(out_root / name, name, mini, mids, info['materials'], flip)
            rows.append(dict(model=name, triangles=int(len(mids)), vertices=int(verts), materials=mats, source_model=names[s],
                             bounds=[[round(x, 2) for x in bb[0]], [round(x, 2) for x in bb[1]]], brush_model=0))
        trace.item(n_done + 1, len(present), names[s])
    trace.end()
    if skipped:
        say('   !! %d spline pieces are only sliver triangles the linker drops: not written: %s' % (len(skipped), ', '.join(skipped[:8])))
    say('splines: BY SOURCE MODEL, NEARBY: %d models for %d source models (%d placements); a piece never mixes two kinds of spline'
        % (len(rows), len(present), len(arrays['place_src'])))
    return rows, dict(faces_written_reversed=bool(flip), faces_agreeing_with_normals=round(agree, 4), sliver_pieces_left_out=skipped,
                      grouped_by='source model, nearby')


def write_grouped(arrays, info, out_root, prefix, say=print, cell=None):
    """the spline models the chosen way (grouping()); loud when the saved shapes cannot be grouped that way -> (rows, how)"""
    mode = grouping()
    if mode == 'placement' and 'owner' in arrays:
        return write_per_placement(arrays, info, out_root, prefix, say, cell)
    if mode == 'source':
        if 'owner' in arrays and 'place_src' in arrays and 'src_names' in arrays:
            return write_by_source(arrays, info, out_root, prefix, say, cell)
        say('!! splines: the bent shapes read earlier do not say which source model each placement is from (read before 12-10): merged by area '
            'instead. Export the Splines part again (with "Read again") to have one model per source model.')
    elif mode == 'placement':
        say('!! splines: the bent shapes read earlier do not keep their placements apart: merged by area instead')
    return world.write_models(arrays, info, out_root, prefix, say, cell, kind='splines')


def write_per_placement(arrays, info, out_root, prefix, say=print, cell=None):
    """every bent placement as its own model: its vertices around the centre of its own bounds (whole units, so nothing is lost to rounding),
    placed there by the prefab (row 'origin'). A placement past the piece limits (60,000 vertices, 250 materials) is cut like the world, its
    pieces sharing its origin. -> (report rows, the same 'faces' dict as world.write_models)"""
    out_root = Path(out_root)
    flip, agree = world.winding(arrays)
    owner = arrays['owner']
    order = np.argsort(owner, kind='stable')
    keys = owner[order]
    ks, starts = np.unique(keys, return_index=True)
    ends = list(starts[1:]) + [len(keys)]
    base = prefix[:-len('_splines')] if prefix.lower().endswith('_splines') else prefix
    rows, skipped = [], []
    tri_all = arrays['tri'].astype(np.int64)
    trace.begin('writing %d spline placements as one model each' % len(ks), 'splines.write_per_placement')
    for n_done, (k, a, b) in enumerate(zip(ks, starts, ends)):
        ids = order[a:b]
        used, inv = np.unique(tri_all[ids], return_inverse=True)
        pos = arrays['pos'][used]
        off = np.round((pos.min(axis=0) + pos.max(axis=0)) / 2.0).astype(np.float32)
        mini = dict(pos=pos - off, nrm=arrays['nrm'][used], uv=arrays['uv'][used], col=arrays['col'][used],
                    tri=inv.reshape(-1, 3).astype('<u4'), tri_mat=arrays['tri_mat'][ids], tri_bm=np.zeros(len(ids), np.int32))
        # one model per placement: cut (like the world) only when the placement itself is past a piece limit
        if len(used) <= world.SURFACE_LIMIT and len(np.unique(mini['tri_mat'])) <= world.MATERIAL_LIMIT:
            parts = [('', np.arange(len(ids)))]
        else:
            parts = world.pieces(mini, cell)
        for label, mids in parts:
            name = ('%s_spline_%05d%s' % (base, int(k), '' if len(parts) == 1 else '_' + label)).lower()
            if world.all_slivers(mini, mids):
                skipped.append('%s (%d sliver triangles)' % (name, len(mids)))
                continue
            mats, verts, bb = world.write_level(out_root / name, name, mini, mids, info['materials'], flip)
            rows.append(dict(model=name, triangles=int(len(mids)), vertices=int(verts), materials=mats, origin=[float(x) for x in off],
                             bounds=[[round(float(x) + float(o), 2) for x, o in zip(bb[0], off)], [round(float(x) + float(o), 2) for x, o in zip(bb[1], off)]],
                             brush_model=0))
        trace.item(n_done + 1, len(ks), str(int(k)))
    trace.end()
    if skipped:
        say('   !! %d spline placements are only sliver triangles the linker drops: not written: %s' % (len(skipped), ', '.join(skipped[:8])))
    say('splines: ONE MODEL PER PLACEMENT (Advanced options): %d models for %d placements; each is a static model of its own and counts toward '
        'Black Ops 3\'s 65,536 static models' % (len(rows), len(ks)))
    return rows, dict(faces_written_reversed=bool(flip), faces_agreeing_with_normals=round(agree, 4), sliver_pieces_left_out=skipped, per_placement=True)


def bake_materials(bake, baked):
    """the material names the baked placements use, from one placement of each source model (all placements of a model share its materials)"""
    seen, names = set(), []
    for r in baked:
        src = r.get('SourceModel') or r['Name']
        if src in seen:
            continue
        seen.add(src)
        d = Path(bake) / r['Name']
        files = sorted(d.glob('*.cast')) if d.is_dir() else []
        lod0 = [f for f in files if f.stem.lower().endswith('_lod0')] or files[:1]
        try:
            for mesh in (read_cast(lod0[0]) if lod0 else []):
                if mesh[5] not in names:
                    names.append(mesh[5])
        except (ValueError, KeyError, IndexError):
            pass
    return names


def materials_once(names, root, say=print):
    """The materials' text and pictures, read from the game once and remembered (materials_read.json): a later run finds them and does not
    need the game. -> the folder for convert.run. Raises WorldError when they are not there and the game does not give them."""
    root = Path(root)
    mark = root / 'materials_read.json'
    try:
        had = set(json.loads(mark.read_text(encoding='utf8'))) if mark.is_file() else set()
    except ValueError:
        had = set()
    need = [n for n in names if n not in had]          # by the names the models use: asking for the listed names would need the game
    if not need and (root / 'materials').is_dir():
        say('the %d materials of the splines were already read from the game: used again (the game is not needed for this step)' % len(names))
        return root / 'materials'
    folder, status = world.export_materials_live(names, root, say)
    if not status:
        raise world.WorldError('THE MATERIALS OF THE SPLINES WERE NOT READ: the game did not answer (is Cold War still running on this map?). '
                               'The baked shapes are kept: run the export again with the game on this map and only the materials are read.')
    root.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps(sorted(had | set(names))), encoding='utf8')          # asked for and answered; one the game could not give is in the report
    return folder


@trace.step('the spline models')
def run(o, convert, package, say=print):
    name = (o.set or 'cw_splines_' + time.strftime('%Y%m%d_%H%M%S')).lower()
    out = Path(o.out).resolve() if o.out else Path.cwd() / name
    out.mkdir(parents=True, exist_ok=True)
    mat_roots = [str(Path(m).resolve()) for m in (o.materials or [])]
    left = []
    try:
        if o.source:
            arrays, info = world.load(o.source)
            left = [tuple(x) for x in info.get('left') or []]          # the placements the live read could not bake, kept with the capture
        else:
            fresh = bool(getattr(o, 'fresh', False))
            import os
            res = None
            if o.cache and os.environ.get('CWBO3_SPLINE_BAKE', 'here').lower() != 'greyhound':
                t_bend = time.time()
                try:
                    res = bake_numpy(out / '_work', o.cache, say)
                except Exception as e:          # noqa: BLE001 - said, and Greyhound's bake does it the old way
                    say('!! bending the splines here did not work (%s: %s): Greyhound bends them instead (slower: one file per placement)' % (type(e).__name__, e))
                    res = False
                if res is None:
                    say('this map has no spline models: nothing to export')
                    (out / 'splines_report.json').write_text(json.dumps(dict(set=name, splines=0, note='this map has no spline models'), indent=1), encoding='utf8')
                    return 0
                if res and res[0] is not None:
                    arrays, mats, left, n_rows, src_root = res
                    # 1. the regular materials, asked for by name (as on mp_sm_amsterdam, where they converted exactly);
                    # 2. a material the game has not loaded: the copy the source model's own export wrote (its spline variant, splm/...: Cold War's
                    #    spline shader, which converts by its surface class - zm_gob_a 2026-11-27: taking ALL materials that way made every one of
                    #    the 137 a guess); only its text is taken, never the source models themselves (they are not models of the map);
                    # 3. then the game files.
                    def texts(root):
                        return {f[:-4].lower(): os.path.join(d_, f) for d_, _s, fs in os.walk(root) for f in fs if f.endswith('.txt') and not f.endswith('_images_failed.txt')}
                    root = materials_once(mats, out / 'greyhound_export', say)
                    mat_roots.append(str(root))
                    have = texts(root)
                    rest = [m for m in mats if m.split('/', 1)[-1].lower() not in have]
                    from_src = texts(Path(src_root) / 'black_ops_cw' / 'xmodels' / '_mat_info')
                    took = [m for m in rest if m.split('/', 1)[-1].lower() in from_src]
                    if took:
                        keep = out / 'materials_from_source_models'
                        keep.mkdir(parents=True, exist_ok=True)
                        for m in took:
                            b = m.split('/', 1)[-1]
                            shutil.copy2(from_src[b.lower()], keep / (b + '.txt'))
                        mat_roots += [str(keep), str(Path(src_root) / 'black_ops_cw' / 'xmodels' / '_images')]
                    still = [m for m in rest if m not in took]
                    say('   %d of %d spline materials by name%s%s' % (len(mats) - len(rest), len(mats),
                        '; %d the game had not loaded: taken from the source models\' own export (their spline variant)' % len(took) if took else '',
                        '; %d still missing' % len(still) if still else ''))
                    if still:
                        from . import gamepictures
                        root2, line = gamepictures.materials(still, out / 'materials_from_game_files', say)
                        if root2:
                            mat_roots.append(str(root2))
                        say('   ' + line)
                    say('Everything the splines need from the game is on disk now: the game is not needed for the rest of this part.')
                    info = dict(map='', source='live', materials=mats, placements=n_rows, placements_read=n_rows - len(left), bake='bent here (numpy)',
                                left=[list(x) for x in left])
                    world.save(arrays, info, out / 'splines_source')
                elif res:
                    say('!! none of the spline placements could be bent here: Greyhound bends them instead')
                    res = False
            if not res:          # Greyhound bends them (CWBO3_SPLINE_BAKE=greyhound, or the bending here did not work)
                bake, baked = bake_live(out / '_work', o.cache, say, fresh)
                if bake is None:
                    say('this map has no spline models: nothing to export')
                    (out / 'splines_report.json').write_text(json.dumps(dict(set=name, splines=0, note='this map has no spline models'), indent=1), encoding='utf8')
                    return 0
                # Everything that comes from the game is fetched now, before the long work: the materials of the splines (their names are
                # known from one placement of each source model). From here on the game is not needed, and nothing fetched is fetched again.
                root = materials_once(bake_materials(bake, baked), out / 'greyhound_export', say)
                mat_roots.append(str(root))
                say('Everything the splines need from the game is on disk now: the game is not needed for the rest of this part.')
                kept = out / 'splines_source'
                arrays = None
                if not fresh and (kept / 'world.npz').is_file() and (kept / 'world.json').is_file():
                    try:
                        arrays, info = world.load(kept)
                        if info.get('bake') != Path(bake).name or info.get('placements') != len(baked):
                            arrays = None
                    except Exception:          # noqa: BLE001 - a half-written file from a run that was stopped: read the placements again
                        arrays = None
                    if arrays is not None and grouping() != 'cell' and ('owner' not in arrays or 'place_src' not in arrays):
                        arrays = None          # read before placements were kept apart: read again for one model per placement
                    if arrays is not None:
                        left = [tuple(x) for x in info.get('left') or []]
                        say('Continuing from the baked splines already read in this folder (%d placements).' % (info.get('placements_read') or 0))
                if arrays is None:
                    arrays, mats, left = gather(bake, baked, say)
                    if arrays is None:
                        say('NOT EXPORTABLE: none of the %d baked spline placements could be read' % len(baked))
                        return 2
                    info = dict(map='', source='live', materials=mats, placements=len(baked), placements_read=len(baked) - len(left), bake=Path(bake).name, left=[list(x) for x in left])
                    world.save(arrays, info, kept)
                    missing = [m for m in mats if m not in set(bake_materials(bake, baked))]
                    if missing:          # a placement used a material its source model's first placement did not: read those too
                        root = materials_once(mats, out / 'greyhound_export', say)
    except world.WorldError as e:
        say('splines were not exported: %s' % e)
        return 2
    say('splines: %d placements, %d triangles, %d vertices, %d materials' % (info.get('placements_read') or 0, len(arrays['tri']), len(arrays['pos']), len(info['materials'])))
    models_root = out / 'spline_models'
    rows, how = write_grouped(arrays, info, models_root, o.prefix or name, say, o.cell)
    res = convert.run([str(models_root)] + mat_roots, out / name, name, image_roots=mat_roots, world_rows=rows, world_kind='splines')
    done = {r['name'].split('/', 1)[-1]: r for r in res['report']}
    written = {r['name'] for r in res['model_report'] if r.get('status') == 'written'}
    tri_per = np.bincount(arrays['tri_mat'], minlength=len(info['materials']))
    not_yet = [dict(what='lower levels of detail for the spline pieces', triangles=int(len(arrays['tri'])),
                    why='only the full-detail shape is baked: every piece is drawn at full detail at any distance')]
    for i, m in enumerate(info['materials']):
        r = done.get(m.split('/', 1)[-1])
        if r is None:
            not_yet.append(dict(what='material ' + m, triangles=int(tri_per[i]), why='no material text was exported for it (its surfaces show the default material)'))
        elif r.get('status') not in ('exact', 'approx'):
            not_yet.append(dict(what='material ' + m, triangles=int(tri_per[i]), why='no Black Ops 3 material type takes it yet (%s)' % r.get('status')))
        elif r.get('missing_images'):
            not_yet.append(dict(what='pictures of material ' + m, triangles=int(tri_per[i]), why='not exported: ' + ', '.join(r['missing_images'])))
    for r in rows:
        if r['model'] not in written:
            not_yet.append(dict(what='spline piece ' + r['model'], triangles=r['triangles'], why='the model file was not written'))
    for n, why in left[:200]:
        not_yet.append(dict(what='spline placement ' + n, triangles=0, why=why))
    report = dict(set=name, source=info.get('source'), placements=info.get('placements'), placements_read=info.get('placements_read'), triangles=int(len(arrays['tri'])),
                  vertices=int(len(arrays['pos'])), materials=len(info['materials']), pieces=len(rows), pieces_written=sum(1 for r in rows if r['model'] in written),
                  cell=o.cell or world.CELL, faces=how, prefab=res.get('world_prefab'), not_exportable_yet=not_yet, models=rows)
    (out / name / 'splines_report.json').write_text(json.dumps(report, indent=1), encoding='utf8')
    package.build(out / name, name, out, source='the spline models of a map (%s)' % info.get('source'),
                  reports=[out / name / 'material_report.json', out / name / 'splines_report.json'], zip_=getattr(o, 'zip', False))
    say('splines: %d pieces, %d materials -> %s' % (report['pieces_written'], res['materials'], out / (name + '_bo3_package')))
    say('NOT EXPORTABLE YET (%d, listed in splines_report.json):' % len(not_yet))
    for x in sorted(not_yet, key=lambda x: -x['triangles'])[:10]:
        say('   %s: %s' % (x['what'], x['why']))
    return 0 if not res['image_failures'] else 2
