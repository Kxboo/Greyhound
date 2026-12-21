"""The Cold War map's CLIP MAP as a Radiant prefab, made by every map export (2026-12-07; the user on mp_kgb / mp_icbm: "I want the
clipmap prefab etc so I can place them", then "build it into the export").

    map_source/_prefabs/cold_war/<map>/collision/<map>_clipmap.map  (+ .ledger.json)   placed by the map prefab (layer 000_Global/<map> clip map)

(2026-12-07, the user before installing mp_icbm: "include icbm clipmap before i install") the map prefab places it, the same as the entities
prefab: one misc_prefab at 0 0 0. Before that date it was not placed and the user added it in Radiant (mp_kgb).

Layers: <map> clip map/level (partition 0: the level's ground, walls, floors), <map> clip map/brush model NNN (doors, panels, mode
pieces: placed and compiled they would block for good), <map> clip map/climb (ladders, mantles, mount: BO3's own climb tools), and
<map> clip map/climb from placed models (climb pieces of the placed models' collision, from the export's collision package; a piece
that is the same as a clip-map climb brush is not written twice).

Material: the brush's own contents with its sides' surface -> the stock BO3 clip (bo3_brushes.stock_for in the map toolkit; a side with
a climb type makes the brush that climb tool); contents with no stock clip -> clip_full, counted. A brush side's stored material is
(side material index, low 10 bits) | (the brush's contents << 10). Every brush is written or counted with its reason.

Needs the offline map toolkit (collision.probe_folder: its cw_world_partition.py and collision_any/deps/exporter/bo3_brushes.py) and
scipy (Greyhound's own Python has it). Without them: NOT MADE, said where the user looks.
"""
import collections
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

CLIMB_NAMES = {'ladder', 'ladder_metal', 'ladder_wood', 'mantle_on', 'mantle_over', 'mount_mantle_on', 'mount_mantle_over', 'wall_climb',
               'pipe_climb', 'mount'}


WATER = 0x20          # Cold War's water contents bit (Raid's pool and jacuzzi: 3 brushes of contents exactly 0x20), as in BO3


def axis_bounds(planes):
    """(min, max) of a Cold War clip brush: its bounding box is among its planes (axis normals); the corners of every plane triple otherwise"""
    import itertools
    import numpy as np
    lo, hi = [None] * 3, [None] * 3
    for n, d in planes:
        n = [float(x) for x in n]
        for a in range(3):
            if abs(n[a]) > 0.9999 and all(abs(n[b]) < 1e-4 for b in range(3) if b != a):
                if n[a] > 0:
                    hi[a] = d / n[a]
                else:
                    lo[a] = d / n[a]
    if None not in lo and None not in hi:
        return lo, hi
    pts = []
    for p, q, r in itertools.combinations(planes, 3):
        A = np.array([p[0], q[0], r[0]], float)
        if abs(np.linalg.det(A)) < 1e-9:
            continue
        x = np.linalg.solve(A, np.array([p[1], q[1], r[1]], float))
        if all(np.dot(np.asarray(s[0], float), x) <= s[1] + 1e-3 for s in planes):
            pts.append(x)
    pts = np.array(pts)
    return list(pts.min(0)), list(pts.max(0))


# (2026-12-12) Treyarch's underwater box of zm_advanced's pool (map_source\zm\zm_advanced.map, the same in MidgetBlaster's t7_water_example):
# underwater fog + its water bloom / colour, in every lighting state. Its x / y are the water brush's, bottom to top.
UNDERWATER_KEYS = [('BANK_1', '1'), ('BANK_2', '1'), ('BANK_3', '1'), ('BANK_4', '1'), ('LIGHTSTATE_1', '1'), ('LIGHTSTATE_2', '1'),
                   ('LIGHTSTATE_3', '1'), ('LIGHTSTATE_4', '1'), ('USE_BLOOM', '1'), ('USE_COLOR', '1'), ('USE_UNDERWATER', '1'),
                   ('bloom_lvi', 'mp_freerun_04_water'), ('color_lvi', 'mp_freerun_04_water'), ('underwater_absorptionRGB', '0.5 0.032 0.011'),
                   ('underwater_mix', '0.899999976158142'), ('underwater_halfdistance', '450'), ('blend_maxs', '4 4 4'), ('blend_mins', '4 4 4'),
                   ('bloom_mix', '1'), ('color_mix', '1'), ('lut_index', '1'), ('lut_mix', '1'), ('placement_offset', '72'), ('ukko_index', '1'),
                   ('ukko_mix', '1'), ('spawnflags', '106751')]


def water_boxes_text(water, layer, first_entity):
    """the underwater pbg_box of every water volume, as entities after the worldspawn"""
    out = []
    for k, (lo, hi) in enumerate(water):
        c = [(a + b) / 2.0 for a, b in zip(lo, hi)]
        f = lambda v: ' '.join(('%.3f' % x).rstrip('0').rstrip('.') for x in v)          # noqa: E731
        out += ['// entity %d' % (first_entity + k), '{', 'layer "000_Global/%s"' % layer, '"classname" "pbg_box"', '"origin" "%s"' % f(c),
                '"size_min" "%s"' % f([c[a] - lo[a] for a in range(3)]), '"size_max" "%s"' % f([hi[a] - c[a] for a in range(3)])]
        out += ['"%s" "%s"' % kv for kv in UNDERWATER_KEYS] + ['}']
    return ('\n'.join(out) + '\n') if out else ''


def fallback_clip(contents):
    """(2026-12-07, before ICBM's clip map went into its map) contents with no stock BO3 clip: the clip that blocks what Cold War blocks and no
    more - before, all of them were clip_full, so bullet / sight-only brushes (KGB: 3,085 of contents 0x3080) blocked players too.
    Cold War bits: 0x1 solid, 0x10000 player, 0x20000 AI, 0x2000 bullets, 0x1000 sight, 0x80 missiles."""
    c = int(contents)
    if c & 0x1:
        return 'clip_full'
    if c & 0x10000:
        return 'clip_full' if c & 0x2000 else 'clip_player'
    if c & 0x2000:
        return 'clip_weapon'
    if c & 0x80:
        return 'clip_missile'
    if c & 0x1000:
        return 'nosight_noclip'
    if c & 0x20000:
        return 'clip_ai'
    return None


def place(final, name, say=print):
    """the clip map prefab into the map prefab (misc_prefab at 0 0 0, its own layer) -> True when placed now or already there"""
    from .patch import _append
    import uuid
    final = Path(final)
    masters = list((final / 'bo3' / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    clip = masters[0].parent / 'collision' / ('%s_clipmap.map' % name) if masters else None
    if not masters or not clip.is_file():
        say('!! CLIP MAP NOT PLACED: %s' % ('the map prefab is not in the package' if not masters else 'the clip map prefab was not made'))
        return False
    rel = clip.relative_to(final / 'bo3' / 'map_source').as_posix()
    layer = '000_Global/%s clip map' % name
    body = '\n'.join(['guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/clipmap_prefab' % name)).upper(), 'layer "%s"' % layer,
                      '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % rel, '"origin" "0 0 0"'])
    if ('"model" "%s"' % rel) in masters[0].read_text(encoding='utf8'):
        say('clip map: already placed by the map prefab (%s)' % rel)
        return True
    added, _had = _append(masters[0], [body], {layer}, say)
    say('clip map: placed by the map prefab (misc_prefab %s, layer %s)' % (rel, layer) if added else 'clip map: already placed by the map prefab')
    return True


_B = None


def _worker_init(exp):
    """a worker process: the toolkit's brush maker, loaded once"""
    global _B
    if str(exp) not in sys.path:
        sys.path.insert(0, str(exp))
    import bo3_brushes as B
    B.reuse_qhull_message_file()
    _B = B


def _faces_chunk(job):
    return [_B.brush_from_planes(planes) for planes in job]


def _all_faces(B, exp, jobs, say):
    """(2026-12-10, speed: 11,329 brushes took 40 s one after another on Nuketown) brush_from_planes for every brush, on all CPU cores; the
    results in the same order as one after another (CWBO3_CLIP_JOBS=1: one after another, as before) -> [(faces, why)]"""
    n_jobs = int(os.environ.get('CWBO3_CLIP_JOBS') or 0) or max(1, min(8, (os.cpu_count() or 2) - 1))
    if not os.environ.get('CWBO3_CLIP_JOBS'):          # (2026-12-11) no more workers than the memory free NOW holds (~0.45 GB each, 1 GB left over)
        try:
            from . import machine
            free = machine.free_memory_gb()
            if free:
                n_jobs = max(1, min(n_jobs, int(max(free - 1.0, 0.0) // 0.45)))
        except Exception:          # noqa: BLE001 - not measurable: the count as before
            pass
    if n_jobs <= 1 or len(jobs) < 400:
        return [B.brush_from_planes(planes) for planes in jobs]
    from concurrent.futures import ProcessPoolExecutor
    size = max(50, len(jobs) // (n_jobs * 8))
    chunks = [jobs[k:k + size] for k in range(0, len(jobs), size)]
    try:
        with ProcessPoolExecutor(max_workers=n_jobs, initializer=_worker_init, initargs=(str(exp),)) as ex:
            out = []
            for part in ex.map(_faces_chunk, chunks):
                out.extend(part)
        return out
    except Exception as e:          # noqa: BLE001 - one after another instead, said
        say('   clip map prefab: the brushes were made one after another (%s: %s)' % (type(e).__name__, e))
        return [B.brush_from_planes(planes) for planes in jobs]


def _partitions(probe, zone, out, say):
    """(2026-12-10, speed: 33 s on Nuketown, every export) the zone's clip map read by the toolkit, KEPT beside the prepared zone and used again
    while that zone file and the reader are the same (a game update or a new reader reads it again) -> (npz path, why)"""
    zf = Path(probe) / ('zone_%s.patched.zone' % zone)
    tool = Path(probe) / 'cw_world_partition.py'
    keep_dir = Path(probe) / 'clipmap_cache'
    kept, stamp_f = keep_dir / ('%s_all_partitions.npz' % zone), keep_dir / ('%s_all_partitions.json' % zone)
    try:
        stamp = dict(zone=zone, zone_size=zf.stat().st_size, zone_mtime=int(zf.stat().st_mtime), tool_size=tool.stat().st_size, tool_mtime=int(tool.stat().st_mtime))
    except OSError:
        stamp = None
    if stamp and kept.is_file() and stamp_f.is_file():
        try:
            if json.loads(stamp_f.read_text(encoding='utf8')) == stamp:
                shutil.copy2(kept, out)
                say('   clip map: read earlier from %s (kept; read again after a game update)' % zone)
                return out, ''
        except (OSError, ValueError):
            pass
    r = subprocess.run([sys.executable, '-I', str(tool), zone, str(out), '--all'], capture_output=True, text=True, errors='replace', cwd=str(probe))
    if r.returncode or not Path(out).is_file():
        return None, 'reading the clip map of %s failed: %s' % (zone, (r.stderr or r.stdout).strip().splitlines()[-1:] or 'no output')
    if stamp:
        try:
            keep_dir.mkdir(exist_ok=True)
            shutil.copy2(out, kept)
            stamp_f.write_text(json.dumps(stamp), encoding='utf8')
        except OSError:
            pass
    return out, ''


def make(final, name, zone, work, say=print, package_npz=None):
    """-> dict(made, why, brushes, climb, file) ; says what it did"""
    from . import collision
    import numpy as np
    final, work = Path(final), Path(work)
    probe = collision.probe_folder()
    exp = probe / 'collision_any' / 'deps' / 'exporter' if probe else None
    if not probe or not (probe / 'cw_world_partition.py').is_file() or not (exp / 'bo3_brushes.py').is_file():
        why = 'the offline map toolkit (cw_world_partition.py, bo3_brushes.py) is not set up on this install'
        say('!! CLIP MAP PREFAB NOT MADE: ' + why)
        return dict(made=False, why=why)
    masters = list((final / 'bo3' / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    if not masters:
        why = 'the map prefab is not in the package'
        say('!! CLIP MAP PREFAB NOT MADE: ' + why)
        return dict(made=False, why=why)
    work.mkdir(parents=True, exist_ok=True)
    npz = work / ('%s_all_partitions.npz' % zone)
    got, why = _partitions(probe, zone, npz, say)
    if got is None:
        say('!! CLIP MAP PREFAB NOT MADE: %s' % why)
        return dict(made=False, why=why)
    if str(exp) not in sys.path:
        sys.path.insert(0, str(exp))
    import bo3_brushes as B
    d = np.load(npz)
    BPl, BPf, BPn, BPp, BPm = (d[k] for k in ('brush_planes', 'brush_plane_first', 'brush_plane_count', 'brush_partition', 'brush_plane_material'))
    mats = d['materials']
    L_LEVEL, L_CLIMB = '%s clip map/level' % name, '%s clip map/climb (ladders, mantles, mount)' % name
    L_WATER = '%s clip map/water (swim)' % name          # (2026-12-12) Cold War's water volumes: clip_water + an underwater pbg_box each
    water = []
    B.reuse_qhull_message_file()
    brushes, layers, ledger, notes, mat_count, climb_boxes = [], set(), collections.Counter(), collections.Counter(), collections.Counter(), []
    Vw, Tw, Kw, Bw, Pw = d['vertices'], d['triangles'], d['kind'], d['brush'], d['partition']
    # (2026-12-10) the brushes' faces up front, on all cores (the loop below then only looks them up; same results, same order)
    want = [i for i in range(len(BPf)) if not int(BPp[i])]
    faces_of = dict(zip(want, _all_faces(B, exp, [[(BPl[j, :3], float(BPl[j, 3])) for j in range(int(BPf[i]), int(BPf[i]) + int(BPn[i]))] for i in want], say)))
    try:
        for i in range(len(BPf)):
            f0, n = int(BPf[i]), int(BPn[i])
            if int(BPp[i]):
                # (2026-12-07, ICBM / KGB) a brush model's brushes are stored around ITS OWN origin: written as they are they were solid
                # boxes up to 1,330 x 690 x 1,020 units at the map's 0 0 0 (flag triggers, ambient_package sound volumes, a nav volume). The
                # entities that own them are written by the entity translator with their real shapes and places.
                ledger['left out: brush model %d (stored around its own origin; its entity places it)' % int(BPp[i])] += 1
                continue
            planes = [(BPl[j, :3], float(BPl[j, 3])) for j in range(f0, f0 + n)]
            side = BPm[f0:f0 + n].astype(np.int64)
            contents, idx = int(side[0]) >> 10, side & 0x3ff
            if int(idx.max()) >= len(mats):
                ledger['not written: side material index outside the table'] += 1
                continue
            surfaces = [int(mats[int(k)][0]) for k in idx]
            climb = [s for s in surfaces if B.climb_tool(s)[0]]
            surface = climb[0] if climb else collections.Counter(surfaces).most_common(1)[0][0]
            if contents & WATER and not contents & 0x1:
                mat, _exact, note = 'clip_water', True, None          # (2026-12-12) swim water: BO3's own clip_water, as zm_advanced's pool
            else:
                mat, _exact, note = B.stock_for(contents, surface)
            if not mat:
                mat = fallback_clip(contents)
                notes['no stock clip for contents %#x: %s' % (contents, mat or 'left out (blocks nothing BO3 has a clip for)')] += 1
                if not mat:
                    ledger['left out: contents %#x block nothing a BO3 clip stands for' % contents] += 1
                    continue
            elif note:
                notes[note] += 1
            faces, why = faces_of[i] if i in faces_of else B.brush_from_planes(planes)
            if not faces:
                ledger['not written: ' + str(why)] += 1
                continue
            if mat in CLIMB_NAMES:
                layer = L_CLIMB
                sel = (Kw == 0) & (Bw == int(d['brush_index'][i])) & (Pw == int(BPp[i]))
                if sel.any():
                    q = Vw[Tw[sel].ravel()]
                    climb_boxes.append((q.min(0) - 1.0, q.max(0) + 1.0))
            elif mat == 'clip_water':
                layer = L_WATER
                water.append(axis_bounds(planes))
            elif int(BPp[i]):
                layer = '%s clip map/brush model %03d' % (name, int(BPp[i]))
            else:
                layer = L_LEVEL
            layers.add(layer)
            brushes.append((faces, mat, layer))
            mat_count[mat] += 1
            ledger['written'] += 1
        if sum(ledger.values()) != len(BPf):
            raise RuntimeError('clip map prefab ledger does not add up: %d brushes, %d counted' % (len(BPf), sum(ledger.values())))
        placed = collections.Counter()
        if package_npz and Path(package_npz).is_file() and Path(package_npz).with_suffix('.json').is_file():
            z = np.load(package_npz)
            pm = json.loads(Path(package_npz).with_suffix('.json').read_text(encoding='utf8'))['materials']
            refs, parts, T, V = z['aabb_refs'], z['partitions'], z['triangles'], z['vertices']
            L_PLACED = '%s clip map/climb from placed models' % name
            for mi, m in enumerate(pm):
                mat = B.stock_for(m['contents'], m['surface'])[0]
                if mat not in CLIMB_NAMES:
                    continue
                seen = set()
                for _m, _c, first in refs[(refs[:, 0] == mi) & (refs[:, 1] == 0)]:
                    if int(first) in seen:
                        continue
                    seen.add(int(first))
                    cnt, t0 = int(parts[first][0]), int(parts[first][1])
                    tri = T[t0:t0 + cnt]
                    if not len(tri):
                        placed['not written: empty piece'] += 1
                        continue
                    used = np.unique(tri.ravel())
                    pts = V[used].astype(np.float64)
                    if any(np.all(pts.min(0) >= lo) and np.all(pts.max(0) <= hi) for lo, hi in climb_boxes):
                        placed['the same piece as a clip-map climb brush (%s)' % mat] += 1
                        continue
                    remap = {int(v): k for k, v in enumerate(used)}
                    tris = [[remap[int(x)] for x in t] for t in tri]
                    faces = None
                    for fn in (B.brush_faces, B.thin_brush_faces):
                        try:
                            faces = fn(pts, tris)
                        except Exception:
                            faces = None
                        # (2026-12-07, mp_kgb: Radiant closed when the prefab was placed) a FLAT piece came back from brush_faces as ONE
                        # face - not a closed brush. A brush needs 4 faces at least: a flat piece is a thin slab, or it is left out and said
                        if faces and len(faces) >= 4:
                            break
                        faces = None
                    if not faces:
                        placed['not written: no brush from its triangles (%s)' % mat] += 1
                        continue
                    layers.add(L_PLACED)
                    brushes.append((faces, mat, L_PLACED))
                    mat_count[mat + ' (placed models)'] += 1
                    placed['written ' + mat] += 1
    finally:
        B.cleanup_qhull_message_files()
    out = masters[0].parent / 'collision' / ('%s_clipmap.map' % name)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(B.prefab_text(brushes, layers) + water_boxes_text(water, L_WATER, 1), encoding='utf8', newline='\n')
    climb = {k: v for k, v in mat_count.items() if k.split(' ')[0] in CLIMB_NAMES}
    rep = dict(map=name, zone=zone, brushes_in=int(len(BPf)), ledger=dict(ledger), placed_climb_pieces=dict(placed), notes=dict(notes),
               layers=sorted(layers), materials=dict(mat_count.most_common()), climb=climb,
               water=[dict(min=[round(x, 2) for x in lo], max=[round(x, 2) for x in hi]) for lo, hi in water])
    out.with_suffix('.ledger.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    lost = {k: v for k, v in list(ledger.items()) + list(placed.items()) if k.startswith('not written')}
    bm_out = sum(v for k, v in ledger.items() if k.startswith('left out: brush model'))
    say('clip map prefab: %d of %d clip-map brushes written in %d layers%s%s -> %s' % (
        ledger['written'], len(BPf), len(layers),
        ('; climb: ' + ', '.join('%s %d' % kv for kv in sorted(climb.items()))) if climb else '; no ladders, mantles or mount',
        ('; %d brushes of brush models left out (stored around their own origin: triggers, volumes, door pieces - their entities place them)' % bm_out) if bm_out else '',
        out.relative_to(final)))
    if water:
        say('   clip map prefab: %d swim water volume%s (Cold War contents 0x20) -> clip_water + an underwater pbg_box each (Treyarch\'s zm_advanced '
            'pool settings), layer "%s"' % (len(water), '' if len(water) == 1 else 's', L_WATER))
    if mat_count.get('clip_full'):
        say('   clip map prefab: %d brushes as clip_full (their Cold War contents have no stock clip; the ledger lists the contents)' % mat_count['clip_full'])
    if lost:
        say('   !! clip map prefab: NOT written: ' + '; '.join('%s x%d' % kv for kv in lost.items()))
    placed_ok = place(final, name, say)
    return dict(made=True, placed=placed_ok, brushes=ledger['written'], climb=climb, file=str(out.relative_to(final)), lost=lost)
