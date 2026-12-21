r"""Terrain of a Cold War map, every height grid of it (2026-11-30).

A map's terrain collision can hold more than one height grid. Nuketown has two: the desert (64 units a sample, the whole map, with a hole
where the town is) and the town (32 units a sample, filling that hole), each with its own TerrainGfx mapping (its own textures and blending).
Only grid 0 was read before, so the town was a hole in Black Ops 3. Here every grid is one piece:

* its heights read from the running game (cw_terrain_surfaces.py --grid k), its material from its own mapping (shader_material(mapping=k)),
  checked to be that grid's (same origin and cell size), plain materials when it cannot be made - said, never silent;
* built with EXACT holes: cut along Cold War's own cell outline, so no triangle reaches into a hole and no ground around one is lost
  (a triangle whose middle fell in a hole used to be dropped whole: 1,486 samples of Nuketown's desert, up to 2,240 units from the hole);
* tight near the play area, easing out to the horizon (the far hills cannot be seen closely); looser only when a budget says so, and each
  looser try is said;
* collision only inside the play area's collision rectangle (the same one the world collision uses): the rest is drawn only
  (contents nonColliding). The colliding-triangle budget (about 62,000) and the patch budget (150,000 DRAW SURFACES, counted after the
  patches are joined into strips) are shared, the finest grid first.
"""
import json
import os
import shutil
import subprocess
import re
import sys
import time
import uuid
from pathlib import Path

import numpy as np

# (tolerance near the play area, tolerance at the horizon) tried in this order: the first that fits the budgets is kept
TRIES = ((0.5, 16), (1, 24), (2, 32), (4, 40), (8, 48), (16, 64), (32, 64))
RAMP = 8192          # world units over which the tolerance eases from near to far
# (2026-12-07) the builder loosens the far tolerance itself, up to this, when its patches are hopeless; the play area keeps its near
# tolerance. Measured on Gas Station it barely helps (239,186 patches at 32 units on the horizon, 193,181 at 128): the patches sit in the
# 8,192-unit band around the play area, not at the horizon. Zoo was 36 far.
FAR_MAX = 128
# (2026-12-07) the patch budget is cod2map's real limit, DRAW SURFACES (MAX_MAP_DRAW_SURFS 393,216: every brush side and every terrain
# patch), so it is counted after the strips. Gas Station: 239,186 builder patches -> 144,204 strips, under 150,000; the old check on the
# builder's 2x2 patches refused that build and sent it to ~70 minutes of coarser tries. The builder itself refuses only past the budget
# divided by this (strips measured: 0.57 Miami, 0.60 Gas Station).
STRIP_GUARD = 0.5
# (2026-12-07, mp_sm_gas_station: ~70 minutes of tries, then 16 units near the play area; the user: "if it doesn't [fit], maybe it should be non
# colliding etc. so we don't waste time fitting") the compiled terrain collides only while it is this fine near the play area. When it does not
# fit there, the drawn terrain is built NON-COLLIDING at the finest tolerance the patch budget allows, and the terrain's collision goes into the
# injection package instead (terrain_collision.py, Cold War's surface types). One decision, no search through coarser colliding tries.
COLLIDE_MAX_NEAR = 2.0
# (2026-12-08, the user on Gas Station: "the blend can be so jagged", straight-edged polygons where the ground meets floors / patches) where
# the map's geometry touches the ground (terrain_contact.py) the DRAWN terrain is held to this; the colliding build cannot (Gas Station:
# 78,530 colliding triangles at 0.25, 67,058 at 1.0, cap ~62,000), so it becomes an invisible collision copy (<surface>_clip_full).
FINE_TOLERANCE = 0.25
# (2026-12-08) the exact drawn copy + the collision copy may pass the 150,000 terrain share by this much, all grids together: Gas Station
# 153,615 + 18,145 = 171,760 against 150,000, while its whole map (terrain 144,204 + clip map 49,342 brush sides + entities 765) was 194,365
# of cod2map's 393,216. With the pair: ~221,921. The rest of a map is not known when its terrain is built: the package check counts it.
EXACT_ROOM = 40000


def READ_GRID(mapkit, stem, k):
    """height grid k from the running game (read-only); a test can put another reader here"""
    return subprocess.run([sys.executable, str(mapkit), str(stem), '--grid', str(k)], capture_output=True, text=True, errors='replace')


def save_heights(cache, work, stems, say=print):
    """(2026-12-12) every grid's heights (<stem>.json, _heights.npy, _slots.npy as read from the game) into <cache>/source/terrain_heights,
    once: later exports and terrain patches of the map read them there instead of the game (terrain.run)"""
    if not cache:
        return
    dst = Path(cache) / 'source' / 'terrain_heights'
    files = [Path(str(s) + x) for s in stems for x in ('.json', '_heights.npy', '_slots.npy')]
    if not all(f.is_file() for f in files):
        return
    if dst.is_dir() and all((dst / f.name).is_file() and (dst / f.name).stat().st_size == f.stat().st_size for f in files):
        return          # already there (this run used them)
    try:
        dst.mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.copy2(f, dst / f.name)
        say('the terrain heights of all %d grid(s) are saved in the map cache: later exports and terrain patches of this map do not read the game for them' % len(stems))
    except OSError as e:
        say('!! the terrain heights could not be saved in the map cache (%s): the next terrain rebuild reads the game again' % e)


def build(o, name, out, work, stem, meta, saved, mapkit, package, say):
    from . import terrain as T
    count = int(meta.get('grid_count') or 1)
    grids = [dict(k=0, stem=stem, meta=meta)]
    not_yet = []
    for k in range(1, count):
        sk = work / ('terrain_g%d' % k)
        if saved:
            say('!! TERRAIN GRID %d OF %d IS LEFT OUT: the heights came from a file that holds grid 1 only' % (k + 1, count))
            not_yet.append(dict(what='terrain grid %d of %d' % (k + 1, count), why='LEFT OUT: the heights came from a file that holds grid 1 only'))
            continue
        if Path(str(sk) + '.json').is_file() and Path(str(sk) + '_heights.npy').is_file() and Path(str(sk) + '_slots.npy').is_file():
            rk = subprocess.CompletedProcess([], 0, '', '')          # (2026-12-12) from the map cache (terrain.run copied it in)
        else:
            rk = READ_GRID(mapkit, sk, k)
        if rk.returncode or not Path(str(sk) + '.json').is_file():
            why = (rk.stderr or rk.stdout).strip()[-240:]
            say('!! TERRAIN GRID %d OF %d IS LEFT OUT: it could not be read (%s)' % (k + 1, count, why))
            not_yet.append(dict(what='terrain grid %d of %d' % (k + 1, count), why='LEFT OUT: it could not be read: ' + why))
            continue
        grids.append(dict(k=k, stem=sk, meta=json.loads(Path(str(sk) + '.json').read_text(encoding='utf8'))))
    save_heights(getattr(o, 'cache', None), work, [g['stem'] for g in grids], say)
    say('the terrain has %d height grid(s): %s' % (count, '; '.join('grid %d: %s units a sample, from %s' % (
        g['k'] + 1, g['meta']['grid']['units_per_sample'], g['meta']['grid']['bounds_min'][:2]) for g in grids)))
    tools, py, why = T.find_tin()
    if tools is None:
        say('NOT EXPORTABLE YET on this install: terrain (TIN method): ' + why)
        (out / 'terrain_report.json').write_text(json.dumps(dict(set=name, method='TIN', not_exportable_yet=[dict(what='terrain', why=why)]), indent=1), encoding='utf8')
        return 2
    from scipy.ndimage import distance_transform_edt          # the TIN builder's own requirement (find_tin checked it)
    set_dir = out / name
    pre = set_dir / 'map_source' / '_prefabs' / 'superterrain'
    pre.mkdir(parents=True, exist_ok=True)
    gdt_dir = set_dir / 'source_data' / 'superterrain'
    gdt_dir.mkdir(parents=True, exist_ok=True)
    collide = getattr(o, 'collide_rect', None)          # the play area's collision rectangle (mapexport); none: all of the terrain collides
    budget_left = o.budget or 62000
    patches_left = getattr(o, 'max_patches', None) or 150000
    exact_room = [EXACT_ROOM]          # what the exact pairs may take past the terrain share, all grids together
    pieces = []
    lift_done = [False]          # (2026-12-10) the baked terrain lift: for the finest grid under the play area only
    finer_built = []          # (2026-12-12) the grids built so far (finer first): a coarser grid is cut where one of them draws (terrain_overlap)
    for g in sorted(grids, key=lambda g: g['meta']['grid']['units_per_sample']):          # the finest grid (the play area) gets the budgets first
        k, gm = g['k'], g['meta']['grid']
        lift_play = None
        # (2026-12-10, Satellite: its play area spans 3 grids and only the coarse far grid got the lift) EVERY grid that has a part of the play
        # area is baked, over that part only (its square is that part + the fade distance)
        if collide:
            ov = [max(collide[0], gm['bounds_min'][0]), max(collide[1], gm['bounds_min'][1]), min(collide[2], gm['bounds_max'][0]), min(collide[3], gm['bounds_max'][1])]
            if ov[0] < ov[2] and ov[1] < ov[3]:
                lift_play, lift_done[0] = ov, True
        gname = name if k == 0 else '%s_m%d' % (name, k)
        shader, shader_why = None, None
        sfx_k = '' if not k else '_m%d' % k
        kept_inputs = Path(getattr(o, 'cache', None) or '.') / 'source' / ('terrain_shader_inputs' + sfx_k)
        if o.material or (saved and not (getattr(o, 'cache', None) and T._inputs_ok(kept_inputs))):
            # (2026-12-07) heights from a file: the game is not read - but the shader inputs an earlier run kept in the map's cache are still used
            shader_why = 'a material was given' if o.material else 'the heights came from a file, so the game was not read (and the map cache keeps no shader inputs)'
        else:
            shader, shader_why = T.shader_material(gname, work, set_dir, mapkit.parent, say, cache=getattr(o, 'cache', None), map_hash=meta.get('map_hash'), mapping=k,
                                                   lift_play=lift_play, lift_grid=gm)
            shader_why = package.scrub(shader_why) if shader_why else shader_why
            if shader:          # the mapping baked must be this grid's (same origin, same cell), or its pictures land in the wrong place
                sfx = '' if not k else '_m%d' % k
                try:
                    mp = json.loads((work / ('terrain_shader_inputs' + sfx) / 'fixture.json').read_text(encoding='utf8')).get('mapping') or {}
                except (OSError, ValueError):
                    mp = {}
                if mp and (list(mp.get('origin') or [])[:2] != list(gm['bounds_min'][:2]) or mp.get('cell') != gm['units_per_sample']):
                    shader, shader_why = None, 'TerrainGfx mapping %d (origin %s, cell %s) is not height grid %d (origin %s, %s units a sample)' % (
                        k, mp.get('origin'), mp.get('cell'), k + 1, gm['bounds_min'][:2], gm['units_per_sample'])
        if shader is None and not o.material:
            say('!! THE OWN TEXTURES AND BLENDING OF TERRAIN GRID %d WERE NOT MADE: %s. It is made with plain materials (one flat colour per surface type) instead.' % (k + 1, shader_why))
        elif shader:
            say('terrain grid %d: its own material is made: %s' % (k + 1, shader))
        base = o.material or shader or (gname + '_ground')
        if shader is None and not o.material:
            fields = dict(materialCategory='Geometry', materialType='lit', template='material.template', usage='<not in editor>', surfaceType='dirt',
                          colorMap='$white_diffuse', normalMap='$identitynormalmap', colorTint='0.42 0.39 0.33 1', glossRangeMin='0', glossRangeMax='2', glossSurfaceType='<custom>')
            (gdt_dir / (base + '.gdt')).write_bytes(('{\n\t"%s" ( "material.gdf" )\n\t{\n%s\t}\n}\n' % (base, ''.join('\t\t"%s" "%s"\n' % kv for kv in fields.items()))).replace('\n', '\r\n').encode())
        decal_disp = None
        if getattr(o, 'cache', None) and os.environ.get('CWBO3_DECAL_DISPLACEMENT', '1') != '0':
            # (2026-12-08) Cold War's ground = height map + the terrain decals' displacement (decoded offline from their own shaders,
            # terrain_decals.displacement): baked into a copy of the grid, so the drawn terrain, its collision and the contact check all have it
            from . import terrain_decals as TDd
            hh = np.load(str(g['stem']) + '_heights.npy')
            dd, decal_disp = TDd.displacement(o.cache, hh.shape, gm['bounds_min'][:2], gm['units_per_sample'], say)
            if dd is not None:
                ns = work / ('terrain_g%d_displaced' % k)
                shutil.copy2(str(g['stem']) + '.json', str(ns) + '.json')
                shutil.copy2(str(g['stem']) + '_slots.npy', str(ns) + '_slots.npy')
                np.save(str(ns) + '_heights.npy', (hh + np.where(np.isnan(hh), 0.0, dd)).astype(hh.dtype))
                g = dict(g, stem=ns)
        seam_path = None
        if finer_built and os.environ.get('CWBO3_TERRAIN_CUT_UNDER_FINER', '1') != '0':
            # (2026-12-12, zm_sat: the outer grid's sand poked through grid 3 and stepped up to 30 units at its border) cut where a finer grid
            # draws, Cold War's heights held along the cut
            from . import terrain_overlap as TO
            cs = work / ('terrain_g%d_cut' % k)
            ncut, seam = TO.cut(g['stem'], cs, gm['bounds_min'][:2], gm['units_per_sample'], finer_built)
            if ncut:
                g = dict(g, stem=cs)
                seam_path = work / ('terrain_g%d_seam.npy' % k)
                np.save(str(seam_path), seam)
                say('   terrain grid %d: %d of its cells lie under a finer grid and are left out (Cold War shows the finer grid there); '
                    '%d samples along the cut held to %s units, so the two meet' % (k + 1, ncut, int(seam.sum()), FINE_TOLERANCE))
        h = np.load(str(g['stem']) + '_heights.npy')
        filled = work / ('terrain_g%d_filled.npy' % k)
        np.save(str(filled), h[tuple(distance_transform_edt(np.isnan(h), return_distances=False, return_indices=True))].astype(np.float32))
        x0, y0 = gm['bounds_min'][:2]
        x1, y1 = gm['bounds_max'][:2]
        coll = list(collide) if collide else [x0, y0, x1, y1]
        focus = [max(coll[0], x0), max(coll[1], y0), min(coll[2], x1), min(coll[3], y1)]
        if focus[0] >= focus[2] or focus[1] >= focus[3]:          # no part of this grid is in the collision rectangle: drawn only
            focus, coll = [x0, y0, x0 + gm['units_per_sample'], y0 + gm['units_per_sample']], [0, 0, 0, 0]
        tin_stem = gname + '_tin'
        built, tried = None, []
        collide_area = coll[2] > coll[0] and coll[3] > coll[1]
        far_of = dict(TRIES)
        far_floor = [0.0]          # a build had to loosen the far terrain to this: a finer play area only adds patches, so it starts there
        strips = os.environ.get('CWBO3_TERRAIN_STRIPS', '1') != '0'          # default ON since the 2026-12-03 compile test (328 of 328 triangles)
        kinds = []          # why each try failed: 'collision', 'patches' (the builder's guard), 'surfaces' (after the strips), 'other'

        from . import terrain_contact as TCf
        floors_on = TCf.floors_exact() and bool(getattr(o, 'contact_from', None))
        rend_tmp = work / ('terrain_g%d_rendered_tmp.npy' % k)
        def attempt(ft, coll_try, stem=None, fine=None, room=None):
            """one build at ft units near the play area, joined into strips -> its tin_report (it fits) or None (said why).
            stem: another prefab folder than the grid's own (the exact drawn copy); fine: a contact mask (.npy) held to FINE_TOLERANCE;
            room: the draw surfaces it may take (default: the patches left)"""
            room = patches_left if room is None else room
            fine = fine or seam_path          # (2026-12-12) the samples along a cut under a finer grid (terrain_overlap)
            ot = max(far_of[ft], far_floor[0])
            ot = int(ot) if float(ot).is_integer() else ot
            drawn_only = not (coll_try[2] > coll_try[0])
            st = stem or tin_stem
            d = pre / st
            shutil.rmtree(d, ignore_errors=True)
            (pre / (st + '_master.map')).unlink(missing_ok=True)
            cap = int(room / STRIP_GUARD) if strips else room
            cmd = [str(py), str(tools), str(g['stem']) + '.json', str(set_dir / 'map_source'), '--stem', st, '--material', base,
                   '--budget', str(max(budget_left, 0)), '--max-patches', str(max(cap, 0)), '--exact-holes', '--focus-rect'] + [str(v) for v in focus] + [
                   '--tolerance', str(ot), '--focus-tolerance', str(ft), '--ramp', str(RAMP), '--max-outside', str(max(FAR_MAX, ot)),
                   '--hole-heights', str(filled), '--collide-rect'] + [str(v) for v in coll_try] + (
                   ['--fine-mask', str(fine), '--fine-tolerance', str(FINE_TOLERANCE)] if fine else []) + (
                   ['--rendered-out', str(rend_tmp)] if floors_on else [])          # (2026-12-16) what BO3 draws per sample, for terrain under floors
            say('   terrain grid %d: building (%s units near the play area, easing to %s at the horizon%s)...' % (k + 1, ft, ot, ', drawn only' if drawn_only else ''))
            t0 = time.time()
            r = subprocess.run(cmd, cwd=str(tools.parent), capture_output=True, text=True, errors='replace')
            took = time.time() - t0
            for line in (r.stderr or '').splitlines():          # the builder's own steps (far tolerance loosened ...)
                if 'away from the play area' in line:
                    say('      ' + line.strip())
            if r.returncode == 0 and (d / 'tin_report.json').is_file():
                rep = json.loads((d / 'tin_report.json').read_text(encoding='utf8'))
                if floors_on and rend_tmp.is_file():          # kept with its build (the ladder copies / restores the folder); removed before the end
                    shutil.move(str(rend_tmp), str(d / '_rendered.npy'))
                far = rep.get('tolerance_units')
                say('   terrain grid %d: built in %d s: %s patches, %s colliding triangles%s' % (
                    k + 1, took, rep.get('patches'), rep.get('counted_collision_triangles'),
                    '; the far terrain was loosened to %s units at the horizon' % far if far and float(far) > float(ot) else ''))
                if strips:
                    # (2026-12-02, Miami: 107,113 patches) the builder's 2x2 patches joined into strips: the same triangles (checked one by one),
                    # the same patch collision count, ~43% fewer draw surfaces. Confirmed 2026-12-03 (cod2map test map, 20 strips, 328 of 328
                    # compiled triangles identical, same winding). Done here, inside each try, because the budget is draw surfaces.
                    from . import terrain_strips
                    t1 = time.time()
                    tm = d / 'terrain.map'
                    srep = terrain_strips.rewrite(str(tm), str(tm), say=lambda s: say('      ' + s))
                    rep['patches_before_strips'], rep['patches'] = rep.get('patches'), srep['patches_out']
                    (d / 'tin_report.json').write_text(json.dumps(rep, indent=1) + '\n', encoding='utf8')
                    say('   terrain grid %d: joined into strips in %d s: %s draw surfaces (budget left %d)' % (k + 1, time.time() - t1, rep['patches'], room))
                if int(rep.get('patches') or 0) > room:
                    last = '%s draw surfaces%s, over the %d left' % (rep['patches'], ' after the strips' if strips else '', room)
                    tried.append('%s / %s: %s' % (ft, ot, last))
                    kinds.append('surfaces')
                    say('   terrain grid %d: that does not fit (%s)' % (k + 1, last))
                    return None
                if far:
                    far_floor[0] = max(far_floor[0], float(far))
                return rep
            last = ((r.stderr or r.stdout).strip().splitlines() or ['no message'])[-1][:200]
            tried.append('%s / %s: %s' % (ft, ot, last))
            kinds.append('collision' if 'colliding triangles' in last else 'patches' if 'patches' in last else 'other')
            say('   terrain grid %d: that does not fit, after %d s (%s)' % (k + 1, took, last))
            return None

        def ladder(coll_try, metric, budget, coarser, skip_2=False):
            """(2026-12-07, the user: "this makes no sense when zoo came out fine" - zoo was ONE build at 3 units near, 36 far) COARSE FIRST: 2 units;
            finer (1, then 0.5) only while the last build's own count, grown by the measured step (Gas Station: x1.28 from 2 to 1, x1.16 from
            1 to 0.5), stays under the budget; the best build that fitted is kept. When 2 units does not fit: coarser (4, 8 ...) if `coarser`.
            `skip_2`: 2 units already failed on the builder's patch guard (the same count drawn only), so the drawn-only ladder starts at 4."""
            keep = pre / (tin_stem + '_keep')
            best = None if skip_2 else attempt(2, coll_try)
            if best is None:
                for ft in ((4, 8, 16, 32) if coarser else ()):
                    best = attempt(ft, coll_try)
                    if best is not None:
                        return best
                return None
            shutil.rmtree(keep, ignore_errors=True)
            shutil.copytree(pre / tin_stem, keep)
            count = float(best.get(metric) or 0)
            restore = False
            # (2026-12-10, speed: a user's Nuketown built grid 1 three times, ~1 min 20 s each, at a quarter of its budget) clear room for the
            # finest (both measured steps, x1.485, under 85 % of the budget): straight to 0.5 units. The same 0.5-unit build the ladder ends
            # on (attempt depends only on its own arguments and the far floor, which only a loosened build raises); not fitting: the ladder.
            steps_ = ((1, 1.28), (0.5, 1.16))
            if os.environ.get('CWBO3_TERRAIN_LADDER') != '1' and count * 1.28 * 1.16 <= budget * 0.97 * 0.85:
                say('   terrain grid %d: room for the finest (about %d of %d): 0.5 units directly' % (k + 1, count * 1.28 * 1.16, budget))
                b = attempt(0.5, coll_try)
                if b is not None:
                    best, count, steps_ = b, float(b.get(metric) or 0), ()
                    shutil.rmtree(keep, ignore_errors=True)
                    shutil.copytree(pre / tin_stem, keep)
            for ft, grow in steps_:
                if count * grow > budget * 0.97:
                    say('   terrain grid %d: %s units would need about %d (budget %d): %s units kept' % (k + 1, ft, count * grow, budget, best.get('focus_tolerance_units')))
                    break
                b = attempt(ft, coll_try)
                if b is None:
                    restore = True
                    break
                best, restore = b, False
                count = float(b.get(metric) or 0)
                shutil.rmtree(keep, ignore_errors=True)
                shutil.copytree(pre / tin_stem, keep)
            if restore:          # the finer try did not fit: the kept build goes back where the prefab is read from
                shutil.rmtree(pre / tin_stem, ignore_errors=True)
                shutil.copytree(keep, pre / tin_stem)
            shutil.rmtree(keep, ignore_errors=True)
            return best

        injected = False
        # (2026-12-11, speed: Nuketown's 131 km outer grid was built 3 times, 32-40 s + 25-39 s strips each, 2 -> 1 -> 0.5 units) a grid whose
        # whole play-area part lies inside a FINER grid built before it (the outer grid has a hole there; its fineness only reaches the thin
        # ring where the grids meet) goes STRAIGHT to the build the ladder ends on, 0.5 units, in one try: the same output, one build.
        # That try not fitting falls back to the full ladder. CWBO3_TERRAIN_LADDER=1: the old ladder.
        covered = collide_area and any(
            pc['units_per_sample'] < gm['units_per_sample'] and pc['bounds'][0][0] <= focus[0] and pc['bounds'][0][1] <= focus[1]
            and pc['bounds'][1][0] >= focus[2] and pc['bounds'][1][1] >= focus[3] for pc in pieces)
        if covered and os.environ.get('CWBO3_TERRAIN_LADDER') != '1':
            say('   terrain grid %d: its play-area part is drawn by a finer grid: the finest build (0.5 units) directly' % (k + 1))
            built = attempt(0.5, coll)
            if built is None:
                built = ladder(coll, 'counted_collision_triangles', max(budget_left, 1), coarser=False)
        elif collide_area:
            built = ladder(coll, 'counted_collision_triangles', max(budget_left, 1), coarser=False)
        if built is None:
            kind = kinds[-1] if kinds else 'other'
            if collide_area:
                injected = True
                why = {'collision': 'its collision does not fit the compile at %s units near the play area (%d colliding triangles left)' % (COLLIDE_MAX_NEAR, budget_left),
                       'patches': 'at %s units near the play area it needs more patches than the builder allows (%d draw surfaces left)' % (COLLIDE_MAX_NEAR, patches_left),
                       'surfaces': 'at %s units near the play area it needs more draw surfaces than the %d left' % (COLLIDE_MAX_NEAR, patches_left)}.get(
                           kind, 'the colliding build at %s units failed (%s)' % (COLLIDE_MAX_NEAR, tried[-1] if tried else 'no message'))
                say('   terrain grid %d: %s: the terrain is DRAWN only (non-colliding patches, as fine as the patch budget allows) and its collision goes into '
                    'the injection package (inject_collision.bat), with the Cold War surface types. Bots get no navmesh on it (BO3 builds the navmesh from '
                    'compiled collision only)' % (k + 1, why))
            built = ladder([0, 0, 0, 0], 'patches', max(patches_left, 1), coarser=True, skip_2=collide_area and kind == 'patches')
        if built is None:
            say('!! TERRAIN GRID %d IS LEFT OUT: no tolerance fits the budgets left (%d colliding triangles, %d patches): %s' % (k + 1, budget_left, patches_left, ' | '.join(tried)[-400:]))
            not_yet.insert(0, dict(what='TERRAIN GRID %d' % (k + 1), why='LEFT OUT: no tolerance fits the budgets left: ' + ' | '.join(tried)[-300:]))
            continue
        exact = None
        # (2026-12-11, the user: "no clips for terrain! ever really") the exact-contact split below made the drawn ground nonColliding and
        # moved collision to a coarser copy on *_clip_full: players walk on clip, but BO3 builds NO navmesh on it (zm_nuke_c: zombies spawned
        # and stood still; zm_nuke_b, exported before the split, worked). The terrain is ONE colliding drawn build again. The old split only
        # NEVER again (the user, 12-11): terrain collision is the drawn patches colliding, or injection - never clip copies.
        if False and collide_area and not injected and getattr(o, 'contact_from', None):          # the split is retired; kept only as history
            # (2026-12-08) exact where the map's geometry touches the ground: a DRAWN-only copy held to FINE_TOLERANCE there, and the
            # colliding build becomes an invisible collision copy (its colliding patches only, on <surface>_clip_full)
            from . import terrain_contact as TC
            cm, cst = TC.contact_mask(o.contact_from, h, gm['bounds_min'][:2], gm['units_per_sample'], coll, say=say,
                                      bo3_install=getattr(o, 'contact_install', None))
            if cst['samples_exact']:
                mpath = work / ('terrain_g%d_contact.npy' % k)
                np.save(str(mpath), cm)
                ft_b = built.get('focus_tolerance_units')
                ft_b = int(ft_b) if float(ft_b).is_integer() else ft_b
                tm = pre / tin_stem / 'terrain.map'
                cc = TC.collision_copy(tm, pre / tin_stem / 'terrain_collision_only.map', base)          # its size first: the room the drawn copy has
                room = patches_left + exact_room[0] - cc['kept']
                exact = attempt(ft_b if ft_b in far_of else COLLIDE_MAX_NEAR, [0, 0, 0, 0], stem=tin_stem + '_exact', fine=mpath, room=room)
                if exact is None or int(exact.get('patches') or 0) + cc['kept'] > patches_left + exact_room[0]:
                    say('!! TERRAIN GRID %d IS NOT EXACT WHERE THE MAP TOUCHES THE GROUND: the exact drawn copy (%s draw surfaces) and the collision copy '
                        '(%d) do not fit the %d left (%d terrain share + %d room for the pair): the one colliding build is kept (play area within %s units)' % (
                            k + 1, (exact or {}).get('patches') or 'over %d' % room, cc['kept'], patches_left + exact_room[0], patches_left, exact_room[0], ft_b))
                    not_yet.append(dict(what='terrain grid %d exact where the map touches the ground' % (k + 1),
                                        why='NOT MADE: over the draw-surface room (%s + %d collision copy, %d left)' % (
                                            (exact or {}).get('patches') or 'over %d' % room, cc['kept'], patches_left + exact_room[0])))
                    shutil.rmtree(pre / (tin_stem + '_exact'), ignore_errors=True)
                    (pre / (tin_stem + '_exact_master.map')).unlink(missing_ok=True)
                    (pre / tin_stem / 'terrain_collision_only.map').unlink(missing_ok=True)
                    exact = None
                else:
                    os.replace(pre / tin_stem / 'terrain_collision_only.map', tm)
                    built.update(patches=cc['kept'], drawn=False, collision_copy=cc, materials=cc['materials'])
                    say('   terrain grid %d: EXACT where the map touches the ground: %s samples held to %s units (error there p99 %s, worst %s), drawn by '
                        'a copy with no collision (%s draw surfaces); the collision is the %s-unit build, invisible (%d patches on %s)' % (
                            k + 1, (exact.get('fine_mask') or {}).get('samples'), FINE_TOLERANCE,
                            ((exact.get('fine_mask') or {}).get('error_units') or {}).get('p99'), ((exact.get('fine_mask') or {}).get('error_units') or {}).get('p100'),
                            exact.get('patches'), ft_b, cc['kept'], ', '.join('%s %d' % kv for kv in sorted(cc['materials'].items()))))
        if floors_on and focus[0] < focus[2] and focus[1] < focus[3] and not covered:          # a grid whose play area a finer grid draws has no floor of its own
            # (2026-12-16, default; off: CWBO3_TERRAIN_FLOORS=0; terrain_contact.floor_top) where OUR drawn ground is above an opaque floor laid
            # over it and Cold War's ground is not, Cold War's heights are held (FINE_TOLERANCE) and the grid is built again at the same tolerance;
            # two rounds. A build that does not fit the budgets is undone: today's build stays, said.
            rp = pre / tin_stem / '_rendered.npy'
            try:
                if not rp.is_file():
                    raise RuntimeError('the build left no drawn heights')
                top, fst = TCf.floor_top(o.contact_from, h, gm['bounds_min'][:2], gm['units_per_sample'], focus, say=say)
                R = np.load(str(rp)).astype(float)
                cw_above = int((~np.isnan(top) & ~np.isnan(h) & (h > np.where(np.isnan(top), np.inf, top))).sum())
                pk = TCf.floor_pokes(top, R, h)
                fe = dict(floor_samples=fst['samples'], cold_war_above_floor=cw_above, ours_above_where_cold_war_is_not=[int(pk.sum())], kept=False)
                held = np.zeros(h.shape, bool)
                coll_b = coll if (collide_area and not injected) else [0, 0, 0, 0]
                ft_b = built.get('focus_tolerance_units')
                ft_b = int(ft_b) if float(ft_b).is_integer() else ft_b
                if ft_b not in far_of:
                    raise RuntimeError('the build\'s tolerance %s is not one the terrain step builds at' % ft_b)
                for rnd in range(2):
                    if not pk.any():
                        break
                    held |= TCf.grow(pk)
                    fm = held | (np.load(str(seam_path)) if seam_path else False)
                    fpath = work / ('terrain_g%d_floors.npy' % k)
                    np.save(str(fpath), fm)
                    back = pre / (tin_stem + '_before_floors')
                    shutil.rmtree(back, ignore_errors=True)
                    shutil.copytree(pre / tin_stem, back)
                    b2 = attempt(ft_b, coll_b, fine=fpath)
                    if b2 is None:
                        shutil.rmtree(pre / tin_stem, ignore_errors=True)
                        shutil.copytree(back, pre / tin_stem)
                        shutil.rmtree(back, ignore_errors=True)
                        say('!! TERRAIN GRID %d: CONTINUING WITHOUT round %d of terrain under floors: holding Cold War\'s heights at %d more samples does '
                            'not fit the budgets (%s): the build before it is kept' % (k + 1, rnd + 1, int(pk.sum()), tried[-1] if tried else 'no message'))
                        not_yet.append(dict(what='terrain grid %d under floors, round %d' % (k + 1, rnd + 1), why='over the budgets: the build before it is kept'))
                        break
                    shutil.rmtree(back, ignore_errors=True)
                    built, fe['kept'] = b2, True
                    R = np.load(str(rp)).astype(float)
                    pk = TCf.floor_pokes(top, R, h)
                    fe['ours_above_where_cold_war_is_not'].append(int(pk.sum()))
                fe['held_samples'] = int(held.sum())
                built['floors_exact'] = fe
                say('   terrain grid %d: under floors: %d samples under opaque floors; our ground above a floor where Cold War\'s is not: %s samples '
                    '(rounds); Cold War\'s own ground is above a floor at %d (it does the same there); %d samples held to Cold War\'s heights; '
                    '%s colliding triangles, %s draw surfaces' % (k + 1, fe['floor_samples'], ' -> '.join(map(str, fe['ours_above_where_cold_war_is_not'])),
                                                                  cw_above, fe['held_samples'], built.get('counted_collision_triangles'), built.get('patches')))
                # (2026-12-16, after the user's look in game) the baked lift drawn on top of that ground, held under the floors Cold War's own
                # lifted ground stays under (terrain_contact.lift_hold); its own try: a failure leaves the lift as baked, said
                lp = next(Path(set_dir).rglob(gname + '_cw_liftpage.png'), None) if lift_play else None
                if lp is None:
                    say('   terrain grid %d: no baked lift picture for this grid (Terrain lift off, or not baked): no lift to hold under floors' % (k + 1))
                else:
                    try:
                        from . import terrain_lift as TLf
                        l_origin, l_step, l_size = TLf.square(lift_play)
                        from PIL import Image as _Im
                        with _Im.open(lp) as _im:
                            if _im.size != (l_size, l_size):
                                raise RuntimeError('the lift picture is %d x %d, its square says %d' % (_im.size[0], _im.size[1], l_size))
                        fe['lift_held'] = TCf.lift_hold(o.contact_from, h, gm['bounds_min'][:2], gm['units_per_sample'], focus, pre / tin_stem / 'terrain.map',
                                                        lp, l_origin, l_step, say=say)
                    except Exception as e:          # noqa: BLE001 - the lift stays as baked; said
                        say('!! TERRAIN GRID %d: THE LIFT WAS NOT HELD UNDER FLOORS (%s: %s): it is drawn as baked' % (k + 1, type(e).__name__, e))
                        not_yet.append(dict(what='terrain grid %d: lift held under floors' % (k + 1), why='%s: %s' % (type(e).__name__, e)))
            except Exception as e:          # noqa: BLE001 - the terrain as built stays; said
                say('!! TERRAIN GRID %d: TERRAIN UNDER FLOORS NOT DONE (%s: %s): the terrain is as before' % (k + 1, type(e).__name__, e))
                not_yet.append(dict(what='terrain grid %d under floors' % (k + 1), why='%s: %s' % (type(e).__name__, e)))
            finally:
                TCf.forget()          # the model faces read for the floors (memory)
        for left in (pre / tin_stem / '_rendered.npy', rend_tmp):          # never shipped with the prefab
            try:
                left.unlink()
            except OSError:
                pass
        if built.get('surface_gdt'):          # the builder writes where it put the file on this PC: kept as the place inside the package
            built['surface_gdt'] = 'source_data/superterrain/' + Path(built['surface_gdt']).name
            (pre / tin_stem / 'tin_report.json').write_text(json.dumps(built, indent=1) + '\n', encoding='utf8')
        if exact is not None:
            if exact.get('surface_gdt'):
                exact['surface_gdt'] = 'source_data/superterrain/' + Path(exact['surface_gdt']).name
            (pre / (tin_stem + '_exact') / 'tin_report.json').write_text(json.dumps(exact, indent=1) + '\n', encoding='utf8')
            (pre / (tin_stem + '_exact_master.map')).unlink(missing_ok=True)
        (pre / (tin_stem + '_master.map')).unlink(missing_ok=True)          # one master for all the pieces, below
        budget_left -= int(built.get('counted_collision_triangles') or 0)
        patches_left -= int(built.get('patches') or 0)
        e = built.get('height_error_units') or {}
        area = built.get('height_error_by_area') or {}
        say('terrain grid %d: %s draw surfaces, %s colliding triangles; height error against Cold War: near the play area worst %s, everywhere median %s, worst %s' % (
            k + 1, built.get('patches'), built.get('counted_collision_triangles'), (area.get('focus') or {}).get('p100'), e.get('p50'), e.get('p100')))
        if shader is None and not o.material:
            not_yet.insert(0, dict(what='the own textures and blending of terrain grid %d' % (k + 1), why='NOT MADE (%s): one plain material per Cold War surface type is written instead' % shader_why))
        pieces.append(dict(grid=k + 1, units_per_sample=gm['units_per_sample'], bounds=[gm['bounds_min'], gm['bounds_max']], stem=tin_stem, material=shader or base,
                           collision='injected' if injected else ('compiled' if collide_area else 'none'), collision_rect=coll if injected else None,
                           grid_json=str(g['stem']) + '.json' if injected else None,
                           material_why_plain=None if shader else shader_why, tolerance_near=built.get('focus_tolerance_units'), tolerance_far=built.get('tolerance_units'),
                           triangles=built.get('tin_triangles'), patches=built.get('patches'), colliding_triangles=built.get('counted_collision_triangles'),
                           height_error_units=e, height_error_by_area=area, materials=built.get('materials'), decal_displacement=decal_disp))
        from . import terrain_overlap as TO
        finer_built.append(dict(origin=gm['bounds_min'][:2], units=gm['units_per_sample'], ok=TO.drawn_cells(g['stem'])))
        if exact is not None:          # (2026-12-08) the drawn copy: exact where the map touches the ground, no collision
            pieces[-1]['material'] = 'clip (the collision copy: <surface>_clip_full, not drawn)'
            pieces[-1]['drawn'] = False
            patches_left -= int(exact.get('patches') or 0)
            if patches_left < 0:          # the pair took some of the room past the terrain share: the next grids have that much less
                exact_room[0] = max(exact_room[0] + patches_left, 0)
                patches_left = 0
            pieces.append(dict(grid=k + 1, units_per_sample=gm['units_per_sample'], bounds=[gm['bounds_min'], gm['bounds_max']], stem=tin_stem + '_exact',
                               material=shader or base, collision='none: the drawn copy (exact where the map touches the ground)', collision_rect=None,
                               grid_json=None, material_why_plain=None if shader else shader_why, tolerance_near=exact.get('focus_tolerance_units'),
                               tolerance_far=exact.get('tolerance_units'), triangles=exact.get('tin_triangles'), patches=exact.get('patches'),
                               colliding_triangles=0, height_error_units=exact.get('height_error_units') or {},
                               height_error_by_area=exact.get('height_error_by_area') or {}, materials=exact.get('materials'), fine_mask=exact.get('fine_mask')))
    if not pieces:
        say('NOT EXPORTABLE: no terrain grid could be built')
        return 2
    # (2026-12-11, the user: "fix the prefab names, it's so confusing, simple naming") the builder's own names (<set>_m1_tin = grid 2, the
    # triangulated-irregular-network method) become <map>_ground_play_area (a grid with collision: players and zombies walk on it) and
    # <map>_ground_far (drawn only, outside the play area); more grids of a kind get _2, _3 ... The master is <map>_ground.map.
    base_map = name[:-len('_terrain')] if name.lower().endswith('_terrain') else name
    seen_kind = {}
    for pc in pieces:
        kind = 'play_area' if pc.get('collision') in ('compiled', 'injected') else 'far'
        seen_kind[kind] = seen_kind.get(kind, 0) + 1
        new = '%s_ground_%s%s' % (base_map, kind, '' if seen_kind[kind] == 1 else '_%d' % seen_kind[kind])
        if (pre / pc['stem']).is_dir() and new != pc['stem']:
            shutil.rmtree(pre / new, ignore_errors=True)
            os.replace(pre / pc['stem'], pre / new)
        pc['builder_stem'], pc['stem'] = pc['stem'], new
    master = ['iwmap 4', '"script_startingnumber" 0', '"SuperTerrain" flags expanded  active', '"_prefabs" flags prefab expanded'] + [
        '"_prefabs/superterrain/%s/terrain.map" flags prefab expanded' % pc['stem'] for pc in pieces] + ['// entity 0', '{', '"classname" "worldspawn"', '}']
    for i, pc in enumerate(pieces):
        master += ['// entity %d' % (i + 1), '{', 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/terrain/' + pc['stem'])).upper(), 'layer "SuperTerrain"',
                   '"classname" "misc_prefab"', '"model" "_prefabs/superterrain/%s/terrain.map"' % pc['stem'], '"origin" "0 0 0"', '}']
    master_name = base_map + '_ground.map'
    (pre / master_name).write_text('\n'.join(master) + '\n', encoding='utf8')
    # (2026-12-12, Satellite: Cold War's picture 110 went in three times, 3 x 255.8 MB resident, and BO3 crashed loading the map)
    # grids share their identical control pictures (terrain_share)
    if os.environ.get('CWBO3_TERRAIN_SHARE_PICTURES', '1') != '0':
        from . import terrain_share
        try:
            terrain_share.share(set_dir, say)
        except (OSError, RuntimeError) as e:
            say('!! THE TERRAIN GRIDS KEEP THEIR OWN COPIES OF IDENTICAL PICTURES (%s): a big map can crash BO3 while it loads' % e)
    not_yet.append(dict(what='ground cover (grass, small stones)', why='not part of the terrain patches'))
    for said in T.REDUCED:
        not_yet.insert(0, dict(what='terrain layer textures not loaded', why=said) if 'layer textures' in said else dict(what='a terrain picture smaller than in Cold War', why=said))
    if any(pc['material_why_plain'] is None for pc in pieces):
        not_yet.append(dict(what='how the terrain material looks in game', why='Cold War\'s terrain shader is translated instruction for instruction and needs the map to be lit; it has to be seen in Radiant / in game to be judged'))
    if len(pieces) > 1:
        not_yet.append(dict(what='where two terrain grids meet', why='they overlap by up to one sample of the coarser grid, as in Cold War, and their heights there can differ a little: a thin step can show'))
    worst = max(float((pc['height_error_units'] or {}).get('p100') or 0) for pc in pieces)
    report = dict(set=name, method='TIN (triangulated irregular network): the only terrain method for now',
                  what_it_is='triangles of different sizes fitted to Cold War\'s collision heights, one piece per height grid; tight near the play area, easing out to the horizon',
                  map_hash=meta.get('map_hash'), grids=count, pieces=pieces, collide_rect=collide,
                  triangles=sum(pc['triangles'] or 0 for pc in pieces), patches=sum(pc['patches'] or 0 for pc in pieces),
                  colliding_triangles_counted=sum(pc['colliding_triangles'] or 0 for pc in pieces),
                  height_error_units=dict(worst=worst), prefab='map_source/_prefabs/superterrain/' + master_name,
                  materials={m: n for pc in pieces for m, n in (pc['materials'] or {}).items()},
                  terrain_material=', '.join(pc['material'] for pc in pieces),
                  terrain_material_why_plain=next((pc['material_why_plain'] for pc in pieces if pc['material_why_plain']), None),
                  not_exportable_yet=not_yet)
    (set_dir / 'terrain_report.json').write_text(json.dumps(report, indent=1), encoding='utf8')
    package.build(set_dir, name, out, source='the terrain of a map by the TIN method (an approximation: see terrain_report.json for its height error)',
                  reports=[set_dir / 'terrain_report.json'], zip_=getattr(o, 'zip', False))
    say('terrain: %d piece(s), %s triangles in %s patches, %s colliding -> %s' % (len(pieces), report['triangles'], report['patches'], report['colliding_triangles_counted'], out / (name + '_bo3_package')))
    say('NOT EXPORTABLE YET (%d, listed in terrain_report.json):' % len(not_yet))
    for x in not_yet:
        say('   %s: %s' % (x['what'], x['why']))
    return 0
