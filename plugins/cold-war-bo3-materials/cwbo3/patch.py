"""cw_bo3.py patch: brings a FINISHED map package up to the fixes made after it was exported, without exporting the map again.

    lights     the experimental lights from the map's cache (no game needed): written, laid out, placed by the map's prefab
    attached   parts the game spawns on dynamic / entity props (attachments.py): their models (from earlier sets, then the game files, offline),
               then one entity each, appended to <map>_cold_war.map with the same guids a fresh export writes
    siege      the experimental animated props again (siege.for_package; safe to repeat: what an earlier run moved is not moved twice)
    material   one or more materials converted again from the running game (Greyhound's material export) and swapped into the package's GDT
    lods       LODBiasPercent from Cold War's per-model LOD scale (models.lod_bias; from the map's prepared zone, no game) into the models' xmodel
               entries, and the report of the models BO3 still cuts nearer. --also names more GDTs to update the same way, e.g. the installed
               copies (each copied to the backup first; only that one line per entry changes)
    dupes / names / pictures / stubs   repairs found by comparing the live and the offline route (repair.py): one model made twice under two letter
               cases, hashed names -> real names (only where the real name's own hash matches), pictures and stub models the live game gave too small,
               from a package or set the offline route made (--from). --installed changes the installed copy too; --undo <backup> puts it all back.
    vehicle_lights  the looping effects Cold War's destructible props play while whole (police light bars, blinkers, head lights; destructfx.py),
               read from the map's prepared zone (no game) and written into the package's effect prefab; --also-prefab names more effect
               prefabs to update the same way, e.g. the installed <map>_cw_fx.map (copied to the backup first). Running it again changes nothing.

Every step says what it did and what it left out; a step that stops is said loudly and the others still run. The package's text files are
backed up first (--backup). The installer is not run.
"""
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

STEPS = ('lights', 'attached', 'siege', 'material', 'sea', 'terrain', 'minimap', 'fx_brightness', 'lods', 'vehicle_lights',
         'dupes', 'names', 'pictures', 'stubs',          # these four: repair.py (2026-12-05)
         'ramps',          # (2026-12-06) ramps.py: 1-pixel-tall water ramps padded to multiples of 4
         'vehicle_poses',          # (2026-12-06) vehicle_poses.py: vehicles posed by their map entry (open doors, tailgates) as posed model copies
         'ropes',          # (2026-12-06) ropes.py: BO3 rope entities with their end points from the map's zone
         'entities',          # (2026-12-06) entity_translate.py: triggers, volumes, structs, spawns, sound pieces (rules/cw_entity_recipes.json)
         'sounds',          # (2026-12-06) audio.py: Cold War's sounds for the emitters / rooms / step and bump triggers (Cold War running for the files)
         'collision',          # (2026-12-06) collision.py: the collision package + inject_collision.bat, for a package made without it (zm_mauer: no world part)
         'cookie_limit',          # (2026-12-07) lights.cap_spot_cookies: Radiant's 256 spot lights with a cookie (zm_mauer 654, Express 350)
         'scenes',          # (2026-12-07) scenes.py: Cold War prop scenes (beacons, cameras) as looping siege models, from the game files
         'scene_fx',          # (2026-12-07) scene_fx.py: effects the scenes' clips carry on bones (the beacons' sweeping beams), spinning with the bone
         'volume_decals',          # (2026-12-10) voldecals.py: the volume decals again (a user's export lost its graffiti: Cold War was closed during packaging)
         'terrain_decals',          # (2026-12-08) terrain_decals.py: the terrain decals (road edges, tire tracks) as straight-down volume decals
         'skirts',          # (2026-12-08) skirts.py: model bases blend into the terrain like Cold War (cw_skirt_<terrain> type)
         'extras',          # (2026-12-09) extras.py: Cold War's detail colour + weather grime (cw_lit_extra types)
         'glow_glass',          # (2026-12-08) glow_glass.py: lamp glass lit by a Cold War light inside its fixture glows (lit_emissive)
         'colour_sets',          # (2026-12-09) colour_sets.py: Cold War's per-placement material colours (oil drums, mailboxes) as model + material copies
         'clutter',          # (2026-12-08) clutter.py: the props Cold War draws through its clutter system (oil cans, hub caps, grass, cacti ...)
         'shadow_brushes',          # (2026-12-14) shadow_brushes.py: TEST - Cold War's shadow-only boxes as BO3 shadowcaster brushes
         'glass',          # (2026-12-12) glass_entities.py: TEST - Cold War's window panes (glass entities) placed with glass_clip collision
         'clipmap',          # (2026-12-12) clipmap_prefab.py: the clip map prefab again (swim water -> clip_water + underwater box; climb pieces)
         'uvs',          # (2026-12-13) uv_repair.py: model UVs that are not numbers (they stop the linker: buildmds.cpp tangent asserts)
         'fx_models',          # (2026-12-15) fxmodels.refresh_materials: effect-model materials again (cut-out foliage cards, two-sided, Cold War tint)
         'gloss_range',          # (2026-12-16) gloss_range.py: glossRange on lit_decal (no gloss slot) from Cold War's roughness - Drive's wet-looking decals
         'terrain_floors')          # (2026-12-13) terrain_floors.py: terrain under a Cold War floor lowered + no lift there (mp_drive's plaza)

# (2026-12-13) the steps that never write or rewrite a model file: a patch made only of these skips the UV precision pass at its end
NO_MODEL_STEPS = frozenset(('lights', 'fx_brightness', 'fx_models', 'gloss_range', 'vehicle_lights', 'entities', 'sounds', 'collision', 'cookie_limit', 'volume_decals',
                            'terrain_decals', 'minimap', 'ramps', 'clipmap', 'pictures', 'glow_glass', 'terrain_floors', 'shadow_brushes'))


# the steps that read Cold War's own files through the offline toolkit (the reader folder, the map's prepared zone)
GAME_FILE_STEPS = frozenset(('attached', 'siege', 'terrain', 'pictures', 'vehicle_poses', 'ropes', 'entities', 'sounds', 'collision', 'scenes',
                             'scene_fx', 'volume_decals', 'terrain_decals', 'skirts', 'colour_sets', 'clutter', 'glass', 'clipmap'))


def ensure_game_files(cache, steps, say):
    """(2026-12-10, a user's clutter patch on a newly extracted Greyhound: "the offline toolkit with cw_clutter.py is not set up on this install")
    steps that read Cold War's own files set the offline side up FIRST, the way the export does (Map Kit offline.prepare_for_export: unpacks the
    tools the Map Kit brings, finds Cold War or asks for it, prepares this one map, tells this plug-in). -> one line for the report, '' when
    nothing had to be done"""
    need = sorted(set(steps) & GAME_FILE_STEPS)
    if not need or os.environ.get('CWBO3_NO_GAME_FILES') == '1':
        return ''
    from . import gamepictures, world
    try:
        h = json.loads((Path(cache) / 'manifest.json').read_text(encoding='utf8')).get('map_hash')
    except (OSError, ValueError):
        h = None
    try:
        world._mapkit()
        from mapkit_core import offline as off
        st = off.state_for_map(h) if h else None
    except Exception as e:          # noqa: BLE001 - said; the steps still run and say what they could not read
        if gamepictures.probe_folder() is None:
            say('!! GAME FILES: the offline side could not be checked (%s: %s): %s may come out incomplete' % (type(e).__name__, e, ', '.join(need)))
            return 'game files: NOT checked (%s)' % e
        return ''
    if st is None:
        if gamepictures.probe_folder() is None:
            say('!! GAME FILES: the map id is not in the cache\'s manifest, so the offline side cannot be set up for it: %s may come out incomplete' % ', '.join(need))
            return 'game files: NOT set up (no map id)'
        return ''
    if st.get('ready') and gamepictures.probe_folder() is not None:
        return ''
    if not st.get('zone') and st.get('toolkit'):
        say('!! GAME FILES: not usable for this map (%s): %s may come out incomplete' % (st.get('why'), ', '.join(need)))
        return 'game files: not usable (%s)' % st.get('why')
    say('')
    say('Game files: NOT READY for this map (%s). %s read Cold War\'s own files, so they are set up first: once per map, a few minutes, '
        'nothing is sent anywhere.' % (st.get('why'), ', '.join(need)))
    t0 = time.time()
    try:
        rc = off.prepare_for_export(st.get('zone') or 'loaded', st.get('cw'))
    except Exception as e:          # noqa: BLE001 - said
        rc = 'stopped: %s: %s' % (type(e).__name__, e)
    after = off.state_for_map(h)
    if after.get('ready') and gamepictures.probe_folder() is not None:
        say('Game files: ready for %s (%.0f s). The patch goes on.' % (after.get('zone'), time.time() - t0))
        return 'game files: set up for %s first' % after.get('zone')
    say('!! GAME FILES ARE NOT READY (%s; setup %s): %s may come out incomplete. Fix what the lines above say, then run the patch again.' % (
        after.get('why'), rc, ', '.join(need)))
    return 'game files: NOT ready (%s)' % after.get('why')


def world_collision(cache, say, work):
    """Cold War's world collision, read fresh from the game files by the offline toolkit (2026-12-17: never one an earlier export left in the
    map's cache); the zone comes from the map id (a map with no drawn world has no world report to name it). -> (npz, zone)"""
    from . import collision, mapexport, playarea, vehicles
    zone, why = vehicles.zone_for(cache)
    if not zone:
        raise RuntimeError('the Cold War name of the map is not known: %s' % why)
    plan = mapexport.play_area_plan(cache, 'auto')
    keep_rect = playarea.collision_rect(plan) if plan is not None else None
    if keep_rect:
        say('collision: kept in the play area + %d units (x %.0f .. %.0f, y %.0f .. %.0f); placements outside it are left out and listed' % (
            plan['rect'][0] - keep_rect[0], keep_rect[0], keep_rect[2], keep_rect[1], keep_rect[3]))
    npz, why_not = collision.make_package(zone, Path(work) / 'collision', say, keep_rect)
    if npz is None or not Path(npz).is_file():
        raise RuntimeError(str(why_not or 'no collision package was made'))
    return npz, zone


def collision_step(final, name, cache, say, work):
    """the collision package + inject_collision.bat into a finished package, as the export's collision step does. -> one line for the report"""
    from . import collision
    npz, zone = world_collision(cache, say, work)
    npz, tline = collision.add_terrain(npz, Path(work) / 'terrain', Path(work) / 'collision_terrain', final, say)          # (2026-12-07)
    if tline:
        say(tline)
    info = collision.add_to_package(final, npz, [name], zone, say)
    line = 'collision: %s triangles in %s pieces from the game files (%s) -> inject_collision.bat' % (info['triangles'], info['pieces'], zone)
    say(line)
    return line


def ramps_step(final, bk, say, installed=False):
    """pictures of the package (and with --installed of the installed copy) whose sides are not multiples of 4: thin ramps padded (originals to
    the backup), other odd sizes listed. Same file names, so no GDT changes; Black Ops 3 converts the picture again when it next loads it."""
    from . import ramps
    rep = ramps.patch_tree(final / 'bo3', say, Path(bk) / 'ramps_package', 'package: ')
    line = 'ramps: %d thin pictures padded in the package' % len(rep['padded'])
    if installed:
        inst = final / 'installer'
        into, rec = inst / 'installed_into.txt', inst / 'installed_files.txt'
        if not (into.is_file() and rec.is_file()):
            say('!! --installed: no installer records (installed_into.txt / installed_files.txt): only the package was changed')
            return line + '; installed copy NOT changed (no installer records)'
        bo3 = Path(into.read_text(encoding='utf-8-sig').strip())
        done, odd = [], []
        for rel in rec.read_text(encoding='utf-8-sig', errors='replace').splitlines():
            rel = rel.strip().lstrip('﻿')
            if not rel.lower().endswith('.png') or not (bo3 / rel).is_file():
                continue
            r = ramps.fix_file(bo3 / rel, Path(bk) / 'ramps_installed', rel)
            if r and r[0] == 'padded':
                done.append('%s %dx%d -> %dx%d' % (rel, *r[1], *r[2]))
            elif r and r[0] == 'odd':
                odd.append('%s %dx%d' % (rel, *r[1]))
        say('installed copy: %d thin pictures padded%s' % (len(done), ''.join('\n    ' + x for x in done[:12])))
        if odd:
            say('!! installed copy: %d odd-size pictures that are not thin ramps, left as they are:%s' % (len(odd), ''.join('\n    ' + x for x in odd[:12])))
        line += ', %d in the installed copy (Radiant / the linker convert them again on the next load)' % len(done)
    if rep['odd']:
        line += '; %d other odd-size pictures LEFT AS THEY ARE (listed above)' % len(rep['odd'])
    return line


def _backup(final, dest, say):
    """every text file of the package (prefabs, GDTs, reports, scripts) -> dest, same relative paths"""
    n = 0
    for f in Path(final).rglob('*'):
        if f.is_file() and f.suffix.lower() in ('.map', '.gdt', '.json', '.txt', '.csc', '.gsc', '.zone', '.bat', '.ps1', '.klf'):
            to = Path(dest) / f.relative_to(final)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to)
            n += 1
    say('backup: %d text files of the package copied to %s' % (n, dest))


def _entities(text):
    return list(re.finditer(r'^// entity \d+\r?\n\{\r?\n(.*?)^\}\r?\n?', text, re.M | re.S))


def _append(master, bodies, layers, say):
    """appends entity bodies (without the // entity line and braces) to the map's prefab; declares new layers at the top"""
    text = master.read_bytes().decode('utf8')          # (2026-12-14) bytes: read_text turned CRLF into LF, so a CRLF prefab came back LF
    nl = '\r\n' if '\r\n' in text else '\n'
    have_guids = set(re.findall(r'^guid "\{([^}]+)\}"', text, re.M))
    fresh = [b for b in bodies if (re.search(r'^guid "\{([^}]+)\}"', b, re.M) or [None, None])[1] not in have_guids]
    n = len(re.findall(r'^// entity \d+', text, re.M))
    add = []
    for b in fresh:
        add += ['// entity %d' % n, '{'] + b.strip('\r\n').split('\n') + ['}']
        n += 1
    decl = ['"%s" flags  expanded' % x for x in sorted(layers) if ('"%s" flags' % x) not in text]
    if decl:
        at = text.index('// entity 0')
        text = text[:at] + nl.join(decl) + nl + text[at:]
    if add:
        text = text.rstrip('\r\n') + nl + nl.join(x.rstrip('\r') for x in add) + nl
    master.write_text(text, encoding='utf8', newline='')
    return len(fresh), len(bodies) - len(fresh)


def _bo3_names(final):
    """{Cold War model name: Black Ops 3 model name} of the models the package has (its model report + every xmodel its GDTs define)"""
    out = {}
    for rep in sorted((Path(final) / 'report').rglob('material_report.json')):
        try:
            for r in json.loads(rep.read_text(encoding='utf8')).get('model_report') or []:
                if r.get('status') == 'written' and r.get('name') and r.get('bo3'):
                    out.setdefault(r['name'], r['bo3'])
        except (OSError, ValueError):
            pass
    sd = Path(final) / 'bo3' / 'source_data'
    for g in sorted(sd.rglob('*.gdt')) if sd.is_dir() else []:
        for m in re.finditer(r'^\t"([^"\n]+)" \( "xmodel\.gdf" \)', g.read_text(encoding='utf8', errors='replace'), re.M):
            out.setdefault(m.group(1), m.group(1))
    return out


def lights(final, name, cache, say):
    from . import experimental, package, rule_sources
    made, not_yet, _rep = experimental.build(cache, name, final, ['lights'], say)
    gdts = [g.read_text(encoding='utf8', errors='replace') for g in (Path(final) / 'bo3' / 'source_data').glob('%s_cw_*.gdt' % name)]
    shipped = package.place_techsets(Path(final) / 'bo3', gdts)
    if shipped:
        say('lights: custom material types brought by the package: %s' % ', '.join(shipped))
    try:          # experimental.build wrote the rule list for 'lights' only: written again for every kind the package has
        kinds = [k for k in ('lights', 'fx', 'probes', 'sky', 'siege') if k == 'lights' or (Path(final) / 'report' / ('%s_report.json' % k)).is_file() or k == 'siege']
        rule_sources.write(final, kinds, say)
    except Exception as e:          # noqa: BLE001
        say('!! report/rules_used.txt not rewritten: %s' % e)
    return made, not_yet


def attached(final, name, cache, say, work):
    """-> (entity bodies, layers, ledger)"""
    from . import mapexport, fill, package, terrain
    d = mapexport.instances(cache)
    rows = d['rows'].get('attached') or []
    names = d['names']
    led = dict(rows=len(rows), written=0, not_in_game=0, no_model={}, fetched=[])
    if not rows:
        say('attached parts: none to add (the attachment tables give no part the game spawns on a dynamic / entity prop)')
        return [], set(), led
    bo3 = _bo3_names(final)
    try:
        nig = set(json.loads((Path(cache) / 'source' / 'models_not_in_game.json').read_text(encoding='utf8')).get('models') or [])
    except (OSError, ValueError):
        nig = set()
    want = sorted({names[int(r[0])] for r in rows} - set(bo3) - nig)
    say('attached parts: %d rows of %d models; %d models are already in the package, %d must be fetched' % (
        len(rows), len({names[int(r[0])] for r in rows}), len({names[int(r[0])] for r in rows} & set(bo3)), len(want)))
    fetch_models(final, name, want, bo3, led, say, work)
    return d, bo3, nig, led


def fetch_models(final, name, want, bo3, led, say, work):
    """the models a patch adds, made from earlier sets / the game files / (hashed names) the running game; bo3 and led['fetched'] /
    led['no_model'] updated (attached parts, clutter)"""
    from . import mapexport, fill, package, terrain
    if want:
        paths = [p for p in [terrain.local('offline_sets')] if p is not None]
        got, why, _notes, texts = fill.take(want, paths, Path(final) / 'bo3', name + '_models_filled', lambda s, dd: package._place(s, dd, True), say)
        package.place_techsets(Path(final) / 'bo3', texts)
        still = [n for n in want if n not in got]
        if still:
            baked = mapexport.baked_prefab_names(still, None, say)
            ask = [x for n in still for x in (baked.get(n) or [n])]
            set_dir, off_why, note = fill.export_offline(ask, '%s_fill_%s' % (name, time.strftime('%m%d_%H%M%S')), Path(work) / 'offline_fill', say)
            say('   ' + note)
            if set_dir is not None:
                more, _w, _n, more_texts = fill.take(still, [set_dir], Path(final) / 'bo3', name + '_models_offline', lambda s, dd: package._place(s, dd, True), say)
                package.place_techsets(Path(final) / 'bo3', more_texts)
                got.update(more)
            back = {f: s for s, fl in baked.items() for f in fl}
            for k, v in off_why.items():
                why[back.get(k, k)] = v
        hashed = [n for n in want if n not in got and n.lower().startswith('xmodel_')]
        if hashed:          # known only by its hash: the running game may hold it under a name (mp_miami police van decals)
            got_h, h_texts = fill.fetch_hashed_live(hashed, Path(final) / 'bo3', name + '_models_hashed', Path(work) / 'hashed_fill', say)
            package.place_techsets(Path(final) / 'bo3', h_texts)
            got.update(got_h)
        bo3.update(got)
        led['fetched'] = sorted(got)
        for n in want:
            if n not in got:
                led['no_model'][n] = why.get(n) or 'not found'


def clutter_step(final, name, cache, say, work, master):
    """(2026-12-08) Cold War's placed clutter (clutter.py) into a finished package: its models fetched like attached parts, one entity per
    instance appended to <map>_cold_war.map exactly as mapexport.cold_war_prefab writes it (same guids, layers); the static model limit's
    play-area cut and what the user hid in the viewer are kept. -> one line for the report"""
    from . import mapexport, clutter, playarea
    doc, line = clutter.build(cache, say)
    say(line)
    if doc is None:
        return 'clutter: NOT added (%s)' % line[3:]
    os.environ['CWBO3_CLUTTER'] = '1'          # the placement list WITH clutter (an export leaves it out by default since 2026-12-09)
    d = mapexport.instances(cache)
    cl = d['clutter']
    start, names = cl['start'], d['names']
    rows = d['rows']['static'][start:]
    say('clutter: %d instances, %d already placed by the map, %d to add (%d models not in the placement list before)' % (
        cl['instances'], cl['already_placed'], len(rows), cl['models_added']))
    for x in cl.get('procedural') or []:
        say('   NOT EXPORTABLE YET: procedural ground cover %s (rules %s): Cold War places it on the GPU from a count per grid cell; its terrain layer is not stored' % (
            x['model'], ', '.join(map(str, x['rules']))))
    if not rows:
        return 'clutter: nothing to add (%s)' % line
    bo3 = _bo3_names(final)
    try:
        nig = set(json.loads((Path(cache) / 'source' / 'models_not_in_game.json').read_text(encoding='utf8')).get('models') or [])
    except (OSError, ValueError):
        nig = set()
    led = dict(rows=len(rows), written=0, not_in_game=0, no_model={}, fetched=[])
    want = sorted({names[int(r[0])] for r in rows} - set(bo3) - nig)
    say('clutter: %d models, %d already in the package, %d must be made' % (len({names[int(r[0])] for r in rows}), len({names[int(r[0])] for r in rows} & set(bo3)), len(want)))
    fetch_models(final, name, want, bo3, led, say, work)
    plan = mapexport.play_area_plan(cache, 'auto')
    cut = plan['cut'] if plan else set()
    # (2026-12-10, the user: "re-calculate ... re-assert priority to include clutter in the play area, remove foliage from afar") the plan is made
    # again WITH the clutter, as a fresh export with the Clutter chip would: clutter near the play area stays, the farthest foliage gives way. The
    # map's own placements that plan cuts and the package still places (an export without clutter filled the map up to the limit) are taken out
    # FIRST, so the map stays under Black Ops 3's static model limit (before: clutter was only added on top, ~17,000 over on Nuketown).
    drop = {str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/%s/%d' % (name, 'static', k))).upper() for k in cut if k < start}
    removed = 0
    for f in [master] + sorted(master.parent.glob('entities/*_cw_script_models.map')):
        removed += _remove_guids(f, drop)
    if removed:
        say('clutter: %d placements of distant foliage taken out of the map to make room (the farthest from the play area first)' % removed)
    if plan and plan['cut']:
        (Path(final) / 'left_out_play_area.txt').write_text(playarea.left_out_text(plan), encoding='utf8')
        say('clutter: left_out_play_area.txt rewritten: %s placements now left out to fit the limit (%s of them foliage)' % (
            format(len(plan['cut']), ','), format(plan.get('foliage_cut', 0), ',')))
    hidden = mapexport.load_exclude(cache, False)
    named = mapexport.named_models(cache)
    num = mapexport.num
    bodies, layers, n_cut, n_hidden, n_nig, no_model = [], set(), 0, 0, 0, {}
    for j, r in enumerate(rows):
        k = start + j
        nm = names[int(r[0])]
        if k in cut:
            n_cut += 1
            continue
        if nm in hidden[0] or (nm, round(float(r[1])), round(float(r[2])), round(float(r[3]))) in hidden[1]:
            n_hidden += 1
            continue
        if nm in nig:
            n_nig += 1
            continue
        model = bo3.get(nm)
        if not model:
            no_model[nm] = no_model.get(nm, 0) + 1
            continue
        p, y, ro = mapexport.quat_to_angles(r[4], r[5], r[6], r[7])
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/%s/%d' % (name, 'static', k))).upper()
        scale = ['"modelscale" "%s"' % num(r[8])] if abs(r[8] - 1.0) > 1e-4 else []
        tn = mapexport.name_at(named, r[1], r[2], r[3]) if named else None
        if tn:          # a model a script reaches by name: as the export writes it
            layer = '000_Global/%s models %s' % (name, tn)
            b = ['guid "{%s}"' % guid, 'layer "%s"' % layer, '"classname" "script_model"', '"angles" "%s %s %s"' % (num(p), num(y), num(ro)), '"model" "%s"' % model,
                 '"origin" "%s %s %s"' % (num(r[1]), num(r[2]), num(r[3]))] + scale + ['"targetname" "%s"' % tn, '"cw_kind" "named for scripts"']
        else:
            layer = clutter.layer(name, nm)
            b = ['guid "{%s}"' % guid, 'layer "%s"' % layer, '"classname" "misc_model"', '"angles" "%s %s %s"' % (num(p), num(y), num(ro)), '"model" "%s"' % model,
                 '"origin" "%s %s %s"' % (num(r[1]), num(r[2]), num(r[3]))] + scale + ['"static" "1"']
        layers.add(layer)
        bodies.append('\n'.join(b))
    added, had = _append(master, bodies, layers, say)
    missing = sum(no_model.values())
    say('clutter: %d of %d added to %s (%d were already there); %d left out to fit the static model limit, %d hidden in the viewer, %d of models the game '
        'does not ship, %d LEFT OUT because their model could not be made%s' % (
            added, len(rows), master.name, had, n_cut, n_hidden, n_nig, missing,
            (': ' + '; '.join('%s x%d (%s)' % (n, c, (led['no_model'].get(n) or '')[:80]) for n, c in list(no_model.items())[:8])) if missing else ''))
    if len(rows) != added + had + n_cut + n_hidden + n_nig + missing:
        say('!! ledger: %d clutter rows, %d written + %d already there + %d cut + %d hidden + %d not in the game + %d without a model: the counts do not add up' % (
            len(rows), added, had, n_cut, n_hidden, n_nig, missing))
    total = _count_static(master)
    say('%sstatic models in the map now: %s (Black Ops 3 compiles at most %s)' % (
        '' if total <= playarea.LIMIT else '!! OVER THE LIMIT: ', format(total, ','), format(playarea.LIMIT, ',')))
    return 'clutter: %d of %d added (%d cut for the static limit, %d without a model), %d already placed by the map; %d distant foliage taken out; %s static models' % (
        added + had, len(rows), n_cut, missing, cl['already_placed'], removed, format(total, ','))


def _blocks(text, nl):
    """the map text as [(entity lines or None, line)]: each top-level entity block with its '// entity' line, other lines alone"""
    out, block, depth = [], None, 0
    for ln in text.split(nl):
        s = ln.strip()
        if depth == 0 and s.startswith('// entity '):
            block = [ln]
            continue
        if s == '{':
            depth += 1
            if depth == 1:
                block = (block or []) + [ln]
                continue
        if depth >= 1:
            block.append(ln)
            if s == '}':
                depth -= 1
                if depth == 0:
                    out.append(block)
                    block = None
            continue
        if block:
            out.append(block)
            block = None
        out.append([ln])
    return out


def _remove_guids(path, guids):
    """takes the entities with these guids out of a .map (line endings kept, '// entity' numbers made consecutive again) -> how many"""
    path = Path(path)
    if not guids or not path.is_file():
        return 0
    raw = path.read_bytes().decode('utf8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    keep, gone, n = [], 0, 0
    for b in _blocks(raw, nl):
        m = next((re.match(r'^guid "\{([^}]+)\}"', x.strip()) for x in b if x.strip().startswith('guid "{')), None)
        if m and m.group(1).upper() in guids:
            gone += 1
            continue
        for x in b:
            if x.strip().startswith('// entity '):
                x = '// entity %d' % n
                n += 1
            keep.append(x)
    if gone:
        path.write_bytes(nl.join(keep).encode('utf8'))
    return gone


def _count_static(master):
    """static models the map places: misc_model + script_model in the models prefab and its script-models prefab"""
    n = 0
    for f in [Path(master)] + sorted(Path(master).parent.glob('entities/*_cw_script_models.map')):
        try:
            t = f.read_text(encoding='utf8', errors='replace')
        except OSError:
            continue
        n += t.count('"classname" "misc_model"') + t.count('"classname" "script_model"')
    return n


def attached_bodies(final, name, cache, d, bo3, nig, led):
    """the entities of the added parts, written exactly as mapexport.cold_war_prefab writes them (same guids, layers, script groups)"""
    from . import mapexport
    names = d['names']
    named = mapexport.named_models(cache)
    bodies, layers = [], set()
    for k, r in enumerate(d['rows'].get('attached') or []):
        nm = names[int(r[0])]
        if nm in nig:
            led['not_in_game'] += 1
            continue
        model = bo3.get(nm)
        if not model:
            continue
        p, y, ro = mapexport.quat_to_angles(r[4], r[5], r[6], r[7])
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/%s/%d' % (name, 'attached', k))).upper()
        tn = mapexport.name_at(named, r[1], r[2], r[3]) if named else None
        ek = r[9] if len(r) > 9 else 'attached'
        group = tn or (mapexport.SPAWNED if ek == 'entity' else None)
        num, scale = mapexport.num, (['"modelscale" "%s"' % mapexport.num(r[8])] if abs(r[8] - 1.0) > 1e-4 else [])
        if group is not None:
            layer = '000_Global/%s %s' % (name, 'spawned by the game (hidden at the start)' if tn is None else 'models ' + tn)
            layers.add(layer)
            b = ['guid "{%s}"' % guid, 'layer "%s"' % layer, '"classname" "script_model"', '"angles" "%s %s %s"' % (num(p), num(y), num(ro)),
                 '"model" "%s"' % model, '"origin" "%s %s %s"' % (num(r[1]), num(r[2]), num(r[3]))] + scale + ['"targetname" "%s"' % group] + (
                ['"script_noteworthy" "%s"' % nm] if tn is None else []) + ['"cw_kind" "%s"' % ('spawned by the game' if tn is None else 'named for scripts')]
        else:
            b = ['guid "{%s}"' % guid, 'layer "000_Global/%s models"' % name, '"classname" "misc_model"', '"angles" "%s %s %s"' % (num(p), num(y), num(ro)),
                 '"model" "%s"' % model, '"origin" "%s %s %s"' % (num(r[1]), num(r[2]), num(r[3]))] + scale + ['"static" "1"']
        bodies.append('\n'.join(b))
    return bodies, layers


def material(final, name, mats, say, work, src=None):
    """materials converted again from the running game, swapped into the GDT that defines them, pictures beside the old ones"""
    from . import convert, world
    final, work = Path(final), Path(work) / 'materials'
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    if src:          # an export made earlier (Greyhound's material text + pictures): the game is not needed
        root, status = Path(src), {}
        say('materials: taken from %s (exported earlier), the game is not read' % src)
    else:
        root, status = world.export_materials_live(mats, work, say)
    out = work / 'converted'
    res = convert.run([str(root)], out / (name + '_patch'), name + '_patch', image_roots=[str(root)])
    gdt_new = next(iter(sorted((out / (name + '_patch')).rglob('*.gdt'))), None)
    if gdt_new is None:
        say('!! MATERIALS NOT CONVERTED AGAIN: the conversion wrote no definitions (%s)' % status)
        return []
    new_text = gdt_new.read_text(encoding='utf8', errors='replace')
    blocks = {m.group(1): m.group(0) for m in re.finditer(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)\r?\n\t\{\r?\n.*?^\t\}\r?\n', new_text, re.M | re.S)}
    done = []
    sd = final / 'bo3' / 'source_data'
    from . import fill
    have = fill.defined(final / 'bo3')          # one name, one definition: a picture any GDT of the package already defines is not added again
    for mname in mats:
        short = mname.split('/', 1)[-1]
        h = 0xcbf29ce484222325
        for b in mname.lower().encode():
            h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
        hashed = 'xmaterial_%x' % (h & ((1 << 60) - 1))          # Greyhound gives a material it has no name for under its hashed name
        rep = next((r for r in res.get('report') or [] if r and r.get('name', '').split('/', 1)[-1] in (short, hashed)), None)
        blk = blocks.get(short)
        if blk is None and hashed in blocks:
            blk = blocks[hashed].replace('\t"%s" ( "material.gdf" )' % hashed, '\t"%s" ( "material.gdf" )' % short, 1)
        if blk is None:
            say('!! %s: NOT converted again (%s)' % (mname, (rep or {}).get('status') or status.get(mname) or 'no definition written'))
            continue
        host = next((g for g in sorted(sd.rglob('*.gdt')) if ('\t"%s" ( "material.gdf" )' % short) in g.read_text(encoding='utf8', errors='replace')), None)
        if host is None:
            say('!! %s: no GDT of the package defines it: nothing swapped' % short)
            continue
        ht = host.read_text(encoding='utf8', errors='replace')
        nl = '\r\n' if '\r\n' in ht else '\n'
        use = host.parent.name if host.parent.name.lower() != name else name
        pic_dir = final / 'bo3' / 'texture_assets' / 'cold_war' / name / ('world' if 'world' in host.name else 'models')
        add_imgs = []
        for img in re.findall(r'^\t\t"\w+" "([^"$][^"]*)"', blk, re.M):          # the image entries the new material names, with their files
            ib = re.search(r'^\t"%s" \( "image\.gdf" \)\r?\n\t\{\r?\n.*?^\t\}\r?\n' % re.escape(img), new_text, re.M | re.S)
            if ib is None or ('image', img.lower()) in have:
                continue
            have.add(('image', img.lower()))
            body = ib.group(0)
            for src in re.findall(r'"baseImage" "([^"]+)"', body):
                f = next(iter(sorted(out.rglob(Path(src.replace('\\\\', '/').replace('\\', '/')).name))), None)
                if f is None:
                    say('!! %s: picture %s not found after the conversion' % (short, src))
                    continue
                pic_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, pic_dir / f.name)
                rel = 'texture_assets\\\\cold_war\\\\%s\\\\%s\\\\%s' % (name, pic_dir.name, f.name)
                body = body.replace('"baseImage" "%s"' % src, '"baseImage" "%s"' % rel)
            add_imgs.append(body)
        old = re.search(r'^\t"%s" \( "material\.gdf" \)\r?\n\t\{\r?\n.*?^\t\}\r?\n' % re.escape(short), ht, re.M | re.S)
        new_blk = blk.replace('\r\n', '\n').replace('\n', nl)
        ht = ht[:old.start()] + new_blk + ''.join(b.replace('\r\n', '\n').replace('\n', nl) for b in add_imgs) + ht[old.end():]
        host.write_text(ht, encoding='utf8', newline='')
        t = re.search(r'"materialType" "([^"]+)"', blk)
        say('material %s: now %s (was %s), %d pictures added  ->  %s' % (short, t.group(1) if t else '?', re.search(r'"materialType" "([^"]+)"', old.group(0)).group(1), len(add_imgs), host.name))
        done.append(short)
    return done


def terrain_floors_on():
    """(2026-12-13) the terrain-under-floors rule is on unless Advanced options > Terrain under floors: Off (CWBO3_TERRAIN_FLOORS=0)"""
    from . import terrain_floors
    return terrain_floors.enabled()


def terrain_again(final, name, cache, say, work, backup, heights=None):
    """the terrain part made again from the running game (every height grid: mp_miami 2026-12-02, the town grid was never read) and swapped into
    the package; the old terrain files are MOVED to the backup folder first. -> one line for the report"""
    from argparse import Namespace
    from . import terrain, mapexport, playarea, package
    from .mapexport import link_tree
    final, backup = Path(final), Path(backup)
    bo3 = final / 'bo3'
    plan = mapexport.play_area_plan(cache, 'auto')
    rect = playarea.terrain_rect(plan)[0] if plan is not None else None          # (2026-12-07) the same rule as the export
    pd = Path(work) / 'terrain'
    if pd.exists():
        shutil.rmtree(pd, ignore_errors=True)
    pd.mkdir(parents=True)
    sn = name + '_terrain'
    rc = terrain.run(Namespace(set=sn, out=str(pd), budget=None, material=None, zip=False, cache=str(cache), collide_rect=rect, heights=heights,
                               contact_from=[bo3]), package, say)          # (2026-12-08) exact where the package's geometry touches the ground
    pkg = pd / (sn + '_bo3_package')
    if not (pkg / 'bo3').is_dir():
        raise RuntimeError('the terrain part made no package (exit %s): the old terrain stays' % rc)
    # the old terrain out of the package (moved, never deleted): its prefab folder, GDTs, pictures and its shader / type files
    old = [bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / 'terrain', bo3 / 'texture_assets' / 'cold_war' / name / 'terrain']
    old += sorted((bo3 / 'source_data' / 'cold_war' / name).glob('*terrain*.gdt'))
    for d in ('shaders_stable', 'shaders_stable_toolsgfx', 'techsetdefs_stable', 'techsetdefs_stable_toolsgfx'):
        old += sorted((bo3 / 'share' / 'raw' / d).rglob('cw_terrain_%s*' % name)) if (bo3 / 'share' / 'raw' / d).is_dir() else []
    old.append(final / 'report' / 'terrain_again')          # (2026-12-04) the report of an earlier patch: link_tree never replaced it
    old.append(final / 'report' / 'terrain')          # (2026-12-07, Gas Station) the export's own terrain report (16 units) stayed beside the new one
    moved = 0
    for f in old:
        if f.exists():
            to = backup / 'terrain_before' / f.relative_to(final)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(to))
            moved += 1
    added, replaced, _same = _replace_tree(pkg / 'bo3', bo3, final, backup / 'terrain_before')
    if replaced:
        say('   %d terrain file(s) outside the terrain folders had other content from an earlier run: replaced (the old ones are in %s)' % (replaced, backup / 'terrain_before'))
    if (pkg / 'report').is_dir():
        _replace_tree(pkg / 'report', final / 'report' / 'terrain_again', final, backup / 'terrain_before')
    rep = {}
    try:
        rep = json.loads((pd / sn / 'terrain_report.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        pass
    pieces = rep.get('pieces') or []
    grids = {}          # (2026-12-08) a grid can have two pieces (the exact drawn copy + its collision copy): count grids, say the pieces
    for p in pieces:
        grids.setdefault(p.get('grid'), p)
    line = 'terrain: made again with %d height grid(s) (%s) in %d piece(s)%s; %s triangles; the old terrain (%d files / folders) moved to %s' % (
        len(grids), ', '.join('%g units a sample' % p.get('units_per_sample', 0) for p in grids.values()), len(pieces),
        ' (exact drawn copy + collision copy)' if any(p.get('drawn') is False for p in pieces) else '', format(rep.get('triangles') or 0, ','), moved,
        backup / 'terrain_before')
    say(line)
    if rep:
        terrain_records(final, rep, backup, say)
    else:
        say('!! the terrain part wrote no terrain_report.json: the package\'s records of the terrain (missing_parts.txt, READ ME.txt, map.json) were NOT updated')
    return line


def _replace_tree(src, dst, final, backup_dir):
    """every file of src into dst (hard link where possible, else a copy). Unlike link_tree, a file already there with OTHER content is moved
    to backup_dir first and replaced: a part made again must not keep an older file (2026-12-04, Nuketown: the terrain report of the first
    patch stayed through two later patches). -> (added, replaced, same)"""
    import filecmp
    added = replaced = same = 0
    for d, _dirs, fs in os.walk(src):
        rel = os.path.relpath(d, src)
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in fs:
            a, b = os.path.join(d, f), os.path.join(dst, rel, f)
            if os.path.exists(b):
                if filecmp.cmp(a, b, shallow=False):
                    same += 1
                    continue
                to = Path(backup_dir) / Path(b).relative_to(final)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(b, str(to))
                replaced += 1
            else:
                added += 1
            try:
                os.link(a, b)
            except OSError:
                shutil.copy2(a, b)
    return added, replaced, same


MISSING_PARTS_TAIL = ('What each part is: models = every placed model; world = walls, floors and other geometry that is not a model; splines = cables, pipes, rails;\n'
                      'terrain = the ground. A part that is missing leaves that part of the map empty in Radiant. Export again with Cold War running on the map;\n'
                      'if the same part fails again, the reason above is what to report.\n')


def terrain_records(final, rep, backup, say):
    """(2026-12-04) after the terrain is made again, the package's own records say what it is NOW: the installer read 'THIS PACKAGE IS NOT THE
    WHOLE MAP: TERRAIN ... STAND-IN' from notes\\missing_parts.txt although the patch had made the terrain with its own shader. Updated (each
    file copied to the backup first): installer\\map.json and report\\map_report.json (parts_not_made, not_exportable_yet), missing_parts.txt
    (rewritten, or moved to the backup when no part is missing any more) and READ ME.txt (headline, terrain lines)."""
    why = rep.get('terrain_material_why_plain')
    part = dict(part='terrain', why='IN THE PACKAGE ONLY AS A STAND-IN: the ground shape is there, with plain materials instead of its own shader: ' + why) if why else None
    items = list(rep.get('not_exportable_yet') or [])
    small = [x for x in items if str(x.get('what', '')).startswith('a terrain picture smaller')]
    terrain_items = [dict(what='terrain: ' + str(x.get('what', '')), why=str(x.get('why', ''))) for x in items if x not in small]
    if small:
        pics = {re.sub(r'^picture \d+ ', '', str(x.get('why', ''))) for x in small}          # the grids share pictures: each counted once
        terrain_items.append(dict(what='terrain: %d terrain pictures smaller than in Cold War' % len(pics),
                                  why='the largest this PC has (Cold War streams the full size while the ground is in view); each one is listed in '
                                      'report\\terrain_again\\terrain_report.json'))
    keep = Path(backup) / 'records_before_terrain'
    remaining = None
    changed = []

    def save_old(p):
        to = keep / p.relative_to(final)
        if not to.exists():
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, to)

    for p in (final / 'installer' / 'map.json', final / 'map.json', final / 'report' / 'map_report.json'):
        if not p.is_file():
            continue
        d = json.loads(p.read_text(encoding='utf8'))
        before = json.dumps(d, sort_keys=True)
        parts = [x for x in d.get('parts_not_made') or [] if x.get('part') != 'terrain'] + ([part] if part else [])
        if 'parts_not_made' in d or part:
            d['parts_not_made'] = parts
        if isinstance(d.get('not_exportable_yet'), list):
            ne = d['not_exportable_yet']
            at = next((i for i, x in enumerate(ne) if str(x.get('what', '')).startswith('terrain:')), len(ne))
            rest = [x for x in ne if not str(x.get('what', '')).startswith('terrain:')]
            d['not_exportable_yet'] = rest[:at] + terrain_items + rest[at:]
        remaining = parts if remaining is None else remaining
        if json.dumps(d, sort_keys=True) != before:
            save_old(p)
            p.write_text(json.dumps(d, indent=1), encoding='utf8')
            changed.append(str(p.relative_to(final)))
    remaining = remaining or ([part] if part else [])
    for p in (final / 'notes' / 'missing_parts.txt', final / 'missing_parts.txt'):
        if not p.is_file():
            continue
        save_old(p)
        if remaining:
            p.write_text('These parts of the Cold War map are NOT in this package:\n\n' + ''.join('%s\n    %s\n\n' % (f['part'].upper(), f['why']) for f in remaining)
                         + MISSING_PARTS_TAIL, encoding='utf8')
        else:
            p.unlink()          # nothing is missing any more: the installer must not warn (the old file is in the backup)
        changed.append(str(p.relative_to(final)))
    rm = final / 'READ ME.txt'
    if rm.is_file():
        t = rm.read_text(encoding='utf8')
        nl = '\r\n' if '\r\n' in t else '\n'
        lines = t.split(nl)
        out, i = [], 0
        names = ', '.join(f['part'] for f in remaining)
        while i < len(lines):
            ln = lines[i]
            m = re.match(r'^!! INCOMPLETE: NOT MADE: ([^.]+)\. (.*)$', ln)
            if m and i < 3:
                rest = m.group(2)
                if names:
                    out.append('!! INCOMPLETE: NOT MADE: %s. %s' % (names, rest))
                elif rest.startswith('All ') and 'not the whole map' in rest:
                    i += 1
                    if i < len(lines) and not lines[i].strip():
                        i += 1          # the blank line after the headline goes with it
                    continue
                else:
                    out.append('!! INCOMPLETE: ' + rest)
                i += 1
                continue
            if ln.startswith('  - terrain: '):
                while i < len(lines) and lines[i].startswith('  - terrain: '):
                    i += 1
                out += ['  - %s: %s' % (x['what'], x['why']) for x in terrain_items]
                continue
            out.append(ln)
            i += 1
        nt = nl.join(out)
        if nt != t:
            save_old(rm)
            rm.write_text(nt, encoding='utf8', newline='')
            changed.append('READ ME.txt')
    if remaining:
        say('!! the package\'s records still name missing parts: %s (notes\\missing_parts.txt)' % ', '.join(f['part'] for f in remaining))
    say('terrain records updated: %s%s' % (', '.join(changed) or 'nothing needed it', (' (the old copies are in %s)' % keep) if changed else ''))
    return changed


def fx_brightness(final, name, say):
    """the effect brightness rules of 2026-12-02 on a finished package: emissive effect materials take Treyarch's value for the same picture
    (or come down by the measured gap), lens flares get Treyarch's distance fades. Each material is changed once: the report remembers it."""
    import re
    from .fxmaterials import Bo3Brightness, takes_scale
    from .fxplace import flare_to_bo3
    rp = final / 'report' / 'fx_materials_report.json'
    rep = json.loads(rp.read_text(encoding='utf8'))
    recs = rep['materials'] if isinstance(rep['materials'], dict) else {r['name']: r for r in rep['materials']}
    bb = Bo3Brightness()
    if bb.pictures is None:
        raise RuntimeError('rules/bo3_fx_picture_brightness.json is missing (tools/build_bo3_fx_brightness.py makes it)')
    gdts = list((final / 'bo3' / 'source_data').rglob('%s_cw_fx_materials.gdt' % name))
    same = gap = kept = 0
    for g in gdts:
        t = g.read_text(encoding='utf8')

        def one(m):
            nonlocal same, gap, kept
            nm, body = m.group(1), m.group(2)
            r = recs.get(nm) or {}
            ty = re.search(r'"materialType" "([^"]*)"', body)
            sv = re.search(r'("scaleRGB" ")([^"]*)(")', body)
            if not (ty and sv and 'emissive' in ty.group(1) and takes_scale(ty.group(1))) or r.get('scaleRGB_treyarch'):
                kept += 1
                return m.group(0)
            v, how = bb.adjust(r.get('picture'), sv.group(2))
            if not how:
                kept += 1
                return m.group(0)
            r['scaleRGB_treyarch'], r['scaleRGB'] = how, v
            same, gap = same + how.startswith('Treyarch'), gap + (not how.startswith('Treyarch'))
            return m.group(0).replace(sv.group(0), sv.group(1) + v + sv.group(3), 1)
        t2 = re.sub(r'(?ms)^\t"([^"\n]+)" \( "material\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}', one, t)
        if t2 != t:
            g.write_text(t2, encoding='utf8')
    rp.write_text(json.dumps(rep, indent=1), encoding='utf8')
    say("fx brightness: %d effect materials take Treyarch's value for the same picture, %d come down by the measured gap, %d unchanged" % (same, gap, kept))
    flares = elems = 0
    # Cold War's grime is scaled exactly once (fxplace.FLARE_GRIME_SCALE, 2026-12-03): a package made before that keeps a list of none,
    # so its flares are scaled here once and listed; a flare already on the list only gets the caps
    from .fxplace import GRIME_SCALED_REPORT, FLARE_GRIME_SCALE, COLOR_SCALED_REPORT, FLARE_COLOR_SCALE
    sp = final / 'report' / 'experimental' / GRIME_SCALED_REPORT
    cp = final / 'report' / 'experimental' / COLOR_SCALED_REPORT          # (2026-12-04) the colour strength, once, like the grime
    try:
        scaled = set(json.loads(sp.read_text(encoding='utf8')).get('flares', []))
    except (OSError, ValueError):
        scaled = set()
    try:
        cscaled = set(json.loads(cp.read_text(encoding='utf8')).get('flares', []))
    except (OSError, ValueError):
        cscaled = set()
    newly = cnewly = 0
    for k in sorted((final / 'bo3' / 'share' / 'raw' / 'lensflares').glob('*.klf')):
        t = k.read_text(encoding='latin1')
        first, cfirst = k.stem not in scaled, k.stem not in cscaled
        t2, ch = flare_to_bo3(t, scale_grime=first, scale_color=cfirst)
        if ch:
            k.write_text(t2, encoding='latin1')
            flares += 1
            elems += len({c[0] for c in ch})
        if first:
            scaled.add(k.stem); newly += 1
        if cfirst:
            cscaled.add(k.stem); cnewly += 1
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(dict(schema='cw-bo3-lensflare-grime-scaled-v1', flares=sorted(scaled),
                                  why='Cold War grime is ~7-10x BO3\'s scale: these flares are scaled; patch.py must not scale them again'), indent=1), encoding='utf8')
    cp.write_text(json.dumps(dict(schema='cw-bo3-lensflare-colour-scaled-v1', scale=FLARE_COLOR_SCALE, flares=sorted(cscaled),
                                  why='Cold War flare colour strength is ~3.5x BO3\'s scale: these flares are scaled; patch.py must not scale them again'), indent=1), encoding='utf8')
    say("lens flares: %d flares (%d elements) changed: Treyarch's distance fades and value ranges; %d had their Cold War lens dirt scaled to BO3's (x%g), "
        "%d their colour strength (x%.3g)" % (flares, elems, newly, FLARE_GRIME_SCALE, cnewly, FLARE_COLOR_SCALE))
    return same, gap, flares


def lods(final, name, cache, say, work, backup, also=()):
    """(2026-12-03, 9:30 pm) every xmodel entry of the package's GDTs and of the GDTs named by --also gets LODBiasPercent from Cold War's
    per-model LOD scale (models.py "LOD distances": BO3 honours it as a factor on every threshold; *LodDist is ignored). Only that one line of
    an entry is added or changed; b 0 (Cold War's default scale) writes nothing; CRLF is kept; a GDT changed by someone else while this ran
    is not written (said). Each level is matched to its Cold War slot by its triangle count (the model report's, else read from the level file)
    for the early-cut report; the scale and distances come from the map's prepared zone (cw_lod_distances.py). Writes report/lod_distances.json,
    report/lod_cut_early.txt and report/lod_not_checked.txt; every clamped model is said. -> one line for the summary"""
    from . import models, vehicles
    final = Path(final)
    also = [Path(a).resolve() for a in also]
    rows, gh = {}, {}
    for f in (final / 'report').rglob('material_report.json'):
        for r in json.loads(f.read_text(encoding='utf8')).get('model_report') or []:
            rows.setdefault(r.get('bo3'), r)
    for f in (final / 'report').rglob('greyhound_export.json'):
        for a in json.loads(f.read_text(encoding='utf8')).get('assets') or []:
            if a.get('output_directory') and a.get('name'):
                gh[a['output_directory']] = a['name']
    own = final / 'bo3' / 'source_data' / 'cold_war' / name
    gdts = (sorted(own.glob('*.gdt')) if own.is_dir() else []) + also
    roots = [final / 'bo3' / 'model_export']          # where the level files are: the package's, then beside each named GDT's source_data
    for g in also:
        p = next((q for q in g.parents if q.name.lower() == 'source_data'), None)
        if p is not None and (p.parent / 'model_export').is_dir():
            roots.append(p.parent / 'model_export')

    def level_file(f):
        rel = f.replace('\\\\', '\\').replace('/', '\\')
        return next((r / rel for r in roots if (r / rel).is_file()), None)
    entries, faces_of = [], {}
    for g in gdts:
        for bo3, files in models.gdt_models(g.read_text(encoding='utf8', errors='replace')):
            if not files or models.WORLD_CHUNK.search(bo3) or bo3.lower().startswith('splm_'):          # made by the export, no Cold War xmodel
                continue
            key = tuple(files)
            r = rows.get(bo3) or {}
            if key not in faces_of:
                if len(r.get('faces') or []) == len(files) and all(x is not None for x in r['faces']):
                    faces_of[key] = list(r['faces'])
                else:
                    faces_of[key] = [models.level_faces(level_file(f)) if level_file(f) else None for f in files]
            folder = files[0].replace('\\\\', '\\').replace('/', '\\').split('\\')[-2]
            src = r.get('source') or folder
            entries.append((g, bo3, files, gh.get(src) or gh.get(folder) or src))
    zone, zwhy = vehicles.zone_for(cache)
    recs, why = models.zone_lods({e[3] for e in entries}, zone, Path(work) / 'lods')
    if not zone:
        why = why or zwhy
    done, early, none, clamped, plan, fixed = {}, [], [], [], {}, []
    for g, bo3, files, gname in entries:
        rec = recs.get(gname)
        if rec is None:
            none.append((g.name, bo3, why or 'the model (%s) is in none of the prepared zones' % gname))
            continue
        b, _w = models.lod_bias(rec.get('lod_scale'))
        fields, flags = models.cut_check([(None, x) for x in faces_of[tuple(files)]], rec)
        if 'lod_check' in fields:          # the levels could not be compared; the bias (the model's own scale) is written all the same
            fields = dict(lod_scale=rec.get('lod_scale'), lod_bias=b, lod_check=fields['lod_check'])
        b = fields.get('lod_bias', b)          # (2026-12-05) with Cold War's size floor: the stronger bias cut_check gives (models.py "LOD distances")
        if b is not None:
            plan.setdefault(g, {})[bo3] = b
        if any(fl.startswith(models.LOD_FLOOR_FIXED) for fl in flags):
            fixed.append((g.name, bo3, next(fl for fl in flags if fl.startswith(models.LOD_FLOOR_FIXED))[len(models.LOD_FLOOR_FIXED) + 2:]))
        done.setdefault(bo3, dict(fields, gdt=g.name, game_name=gname, levels=len(files), faces=faces_of[tuple(files)], source=rec.get('source'),
                                  cold_war=[{k: s.get(k) for k in ('slot', 'far_distance', 'faces')} for s in rec.get('slots') or []]))
        for fl in flags:
            if fl.startswith(models.CUT_EARLY) and bo3 not in {e[1] for e in early}:
                early.append((g.name, bo3, fl[len(models.CUT_EARLY) + 2:]))
            if fl.startswith(models.LOD_BIAS_CLAMPED) and bo3 not in {e[1] for e in clamped}:
                clamped.append((g.name, bo3, fl[len(models.LOD_BIAS_CLAMPED) + 2:]))
    stamp = time.strftime('%Y%m%d_%H%M%S')
    written, untouched = [], []
    for g, p in plan.items():
        st = g.stat()
        with open(g, encoding='utf8', errors='replace', newline='') as fh:          # as it is: an installed GDT can be CRLF (kept)
            text = fh.read()
        new, n = models.set_gdt_bias(text, p)
        if new == text:
            continue
        if g in also:          # a GDT outside the package: copied first (the package's own are in the patch backup)
            b = Path(backup) / '_also' / ('%s.before_lod_bias_%s' % (g.name, stamp))
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(g, b)
            say('backup: %s -> %s' % (g, b))
        now = g.stat()
        if (now.st_mtime_ns, now.st_size) != (st.st_mtime_ns, st.st_size):          # another session wrote it meanwhile: never write over that
            untouched.append(str(g))
            say('!! %s CHANGED WHILE THIS RAN (someone else is editing it): NOT written; run the step again' % g)
            continue
        tmp = g.with_name(g.name + '.tmp_lod_bias')
        with open(tmp, 'w', encoding='utf8', newline='') as fh:
            fh.write(new)
        os.replace(tmp, g)
        written.append('%s (%d models)' % (g, n))
    for w in written:
        say('LODBiasPercent written into %s' % w)
    for c in clamped:
        say('!! %s  %s: %s' % c)
    rep = final / 'report'
    rep.mkdir(parents=True, exist_ok=True)
    (rep / 'lod_distances.json').write_text(json.dumps(dict(zone=zone, note='LODBiasPercent from Cold War\'s LOD scale; BO3 ignores *LodDist (models.py "LOD distances")',
                                                            models=done, clamped=[dict(gdt=a, model=b, why=c) for a, b, c in clamped],
                                                            cut_early=[dict(gdt=a, model=b, why=c) for a, b, c in early],
                                                            cut_fixed=[dict(gdt=a, model=b, why=c) for a, b, c in fixed],
                                                            not_checked=[dict(gdt=a, model=b, why=c) for a, b, c in none], not_written=untouched), indent=1), encoding='utf8')
    for old in (rep / 'lod_distances_missing.txt', rep / 'lod_cut_early.txt', rep / 'lod_not_checked.txt', rep / 'lod_cut_fixed.txt'):
        if old.is_file():
            old.unlink()
    if fixed:
        (rep / 'lod_cut_fixed.txt').write_text("Models Black Ops 3 would cut nearer than Cold War, given a stronger LODBiasPercent so they reach Cold War's distance "
                                               "(every level of each moves out by the same factor)\n\n" + ''.join('%s  %s: %s\n' % x for x in fixed), encoding='utf8')
        say('%d models BO3 would cut nearer than Cold War were given a stronger LODBiasPercent: listed in %s' % (len(fixed), rep / 'lod_cut_fixed.txt'))
    if early:
        (rep / 'lod_cut_early.txt').write_text("Models Black Ops 3 cuts nearer than Cold War (Cold War's coarser levels not written, or its size floor)\n\n" +
                                               ''.join('%s  %s: %s\n' % x for x in early), encoding='utf8')
        say('!! %d MODELS ARE CUT NEARER THAN IN COLD WAR (Cold War\'s coarser levels not written, or its size floor, which BO3 has no field for):' % len(early))
        for x in early[:40]:
            say('   !! %s  %s: %s' % x)
        if len(early) > 40:
            say('   !! ... and %d more: every one is in %s' % (len(early) - 40, rep / 'lod_cut_early.txt'))
    if none:
        (rep / 'lod_not_checked.txt').write_text("Models whose LOD cut could not be compared with Cold War's\n\n" + ''.join('%s  %s: %s\n' % x for x in none), encoding='utf8')
        say('!! %d model entries could not be checked against Cold War (no Cold War LOD record): listed in %s' % (len(none), rep / 'lod_not_checked.txt'))
    if len(entries) != sum(1 for e in entries if e[1] in done) + len(none):
        say('!! ledger: %d model entries in, %d checked + %d not checked: the counts do not add up' % (
            len(entries), sum(1 for e in entries if e[1] in done), len(none)))
    nb = sum(1 for p in plan.values() for b in p.values() if b)
    if any(g in also for g in plan) and written:
        say('the GDTs named by --also changed: Black Ops 3 reads them after gdtdb /update (or the launcher), and the map needs a link')
    return 'LODBiasPercent: %d model entries with a bias (%d to reach Cold War\'s cut, %d clamped), %d GDTs written%s; %d models still cut nearer than in Cold War, %d entries not checked (%s)' % (
        nb, len(fixed), len(clamped), len(written), ', %d NOT written (changed meanwhile)' % len(untouched) if untouched else '', len(early), len(none),
        'zone ' + zone if zone else why)


def vehicle_lights(final, name, cache, say, backup, also=()):
    """(2026-12-03) the effects destructible props play while whole (destructfx.py) into the package's effect prefab and the prefabs named by
    --also-prefab (each copied to backup/_also first). -> one line for the summary"""
    from . import destructfx
    final = Path(final)
    d, line = destructfx.build(cache, say=say)
    say(line)
    if d is None:
        return 'vehicle lights: NOT read (%s)' % line.lstrip('! ')
    rows = d['placements']
    done = []
    prefab = next(iter(sorted((final / 'bo3' / 'map_source' / '_prefabs').rglob('%s_cw_fx.map' % name))), None)
    if prefab is None:
        say('!! VEHICLE LIGHTS NOT PLACED IN THE PACKAGE: it has no effect prefab (%s_cw_fx.map); export the map with effects first' % name)
        done.append('package: NO effect prefab')
    else:
        done.append('package %d' % destructfx.apply_to_prefab(prefab, rows, name, say, fx_root=final / 'bo3' / 'share' / 'raw' / 'fx'))
    for a in also:
        a = Path(a).resolve()
        if not a.is_file():
            say('!! --also-prefab %s does not exist: not changed' % a)
            done.append('%s: NOT found' % a.name)
            continue
        to = Path(backup) / '_also' / a.name
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(a, to)
        root = next((q for q in a.parents if q.name.lower() == 'map_source'), None)
        fx_root = root.parent / 'share' / 'raw' / 'fx' if root is not None else None
        if fx_root is None or not fx_root.is_dir():
            say('!! %s is not inside a game folder (no map_source beside share\\raw\\fx): not changed' % a)
            done.append('%s: NOT changed' % a.name)
            continue
        done.append('%s %d' % (a.name, destructfx.apply_to_prefab(a, rows, name, say, fx_root=fx_root)))
    (final / 'report' / 'vehicle_lights.json').write_text(json.dumps(d, indent=1), encoding='utf8')
    return 'vehicle lights: %d effects on %d destructible props, %d left out (%s)' % (
        len(rows), len({(r['destructible'], tuple(r['entity_origin'])) for r in rows}), len(d.get('left_out') or []), ', '.join(done))


def export_work(final, say):
    """(2026-12-05) An export with a part not made (a terrain stand-in, a failed part) keeps its working files so it can be resumed: about 10 GB
    for a large map (mapexport.run). A patch that makes that part afterwards never released them: Nuketown kept 11.2 GB that nothing used.
    After a patch: the export's own package now has every part and nothing missing -> its working files go, as the finished export would
    have done; still something missing (or a renamed copy was patched) -> said, with the size and the folder. -> a line for the report, or None"""
    from . import mapexport
    out = Path(final).parent
    ptr = out / 'parts' / mapexport.POINTER
    if not ptr.is_file():
        return None
    try:
        work = Path(ptr.read_text(encoding='utf8').strip())
    except OSError:
        return None
    if not str(work).strip() or not work.is_dir():
        return None
    own = Path(final)
    try:          # the export run this folder belongs to (job.json name): a renamed copy beside it does not decide for it
        job = json.loads((out / 'job.json').read_text(encoding='utf8'))
        if job.get('name'):
            own = out / ('%s_bo3_package' % job['name'])
    except (OSError, ValueError):
        pass
    rep = {}
    for f in (own / 'report' / 'map_report.json', own / 'map_report.json'):
        try:
            rep = json.loads(f.read_text(encoding='utf8'))
            break
        except (OSError, ValueError):
            continue
    missing_note = any(p.is_file() for p in (own / 'notes' / 'missing_parts.txt', own / 'missing_parts.txt'))
    whole = bool(rep) and set(rep.get('parts') or {}) == set(mapexport.PARTS) and not rep.get('parts_not_made') and not missing_note
    size = sum(f.stat().st_size for f in work.rglob('*') if f.is_file()) / 1024 ** 3
    if not whole:
        why = ('a part is still missing: %s' % ', '.join(str(x.get('part', x)) if isinstance(x, dict) else str(x) for x in rep['parts_not_made'])
               if rep.get('parts_not_made') else 'missing_parts.txt still names a part' if missing_note
               else 'the export did not make every part' if rep else 'the export\'s package (%s) has no map_report.json' % own.name)
        say('!! the export of this map still keeps its working files so it can be resumed (%s): %.1f GB in %s. Delete that folder when you will '
            'not resume the export.' % (why, size, work))
        return 'export working files KEPT: %.1f GB in %s (%s)' % (size, work, why)
    shutil.rmtree(work, ignore_errors=True)
    if work.is_dir():
        say('!! the export\'s working files could not all be removed (a file is open?): %s' % work)
        return 'export working files: NOT all removed (%s)' % work
    try:
        ptr.unlink()
    except OSError:
        pass
    if work.parent.name in ('_cwwork', 'cwbo3'):
        try:
            work.parent.rmdir()          # the shared short folder, when no other export is using it
        except OSError:
            pass
    say('The export\'s working files were removed: nothing is missing from the package any more (%.1f GB freed, %s).' % (size, work))
    return 'export working files removed (%.1f GB freed)' % size


def run(o, say=print):
    from . import layout, siege
    final = Path(o.package).resolve()
    name = (o.name or final.name.replace('_bo3_package', '')).lower()
    cache = Path(o.cache)
    master = final / 'bo3' / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    if not master.is_file():
        say('!! not a finished map package (no %s)' % master.relative_to(final))
        return 2
    if getattr(o, 'undo', None):          # (2026-12-05) puts back what the repair steps recorded in that backup folder
        from . import repair
        repair.undo(o.undo, say)
        return 0
    asked = [s.strip() for s in (o.steps or ','.join(STEPS[:3])).split(',') if s.strip()]
    if 'umbra_roles' in asked:          # (2026-12-16) the step is taken out: said, never dropped quietly
        from . import umbra_roles
        say('!! STEP umbra_roles IS TAKEN OUT (2026-12-16): ' + umbra_roles.RETIRED + ' Nothing is done for it.')
    steps = [s for s in asked if s in STEPS]
    if 'material' in steps and not o.material:
        steps.remove('material')
    work = Path(o.work) if o.work else final.parent / ('_patch_work_' + time.strftime('%H%M%S'))
    work.mkdir(parents=True, exist_ok=True)
    bk = Path(o.backup) if o.backup else final.parent / ('backup_before_patch_' + time.strftime('%Y%m%d_%H%M%S'))
    _backup(final, bk, say)
    said, prefabs_new = [], []
    gf = ensure_game_files(cache, steps, say)
    if gf:
        said.append(gf)
    if 'lights' in steps:
        try:
            made, nyl = lights(final, name, cache, say)
            prefabs_new += [m for m in made]
            said += ['lights: %s' % (', '.join(made) or 'NOT made')] + ['lights: %s: %s' % (x['what'], x['why']) for x in nyl[:6]]
        except Exception as e:          # noqa: BLE001
            say('!! LIGHTS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('lights: NOT added (%s)' % e)
    att = None
    if 'attached' in steps:
        try:
            att = attached(final, name, cache, say, work)
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! ATTACHED PARTS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('attached parts: NOT added (%s)' % e)
    if 'terrain' in steps:
        try:
            said.append(terrain_again(final, name, cache, say, work, o.backup or (final.parent / ('backup_before_patch_' + time.strftime('%Y%m%d_%H%M%S'))),
                                      getattr(o, 'terrain_heights', None)))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! TERRAIN NOT MADE AGAIN: %s: %s (the old terrain stays)' % (type(e).__name__, e))
            said.append('terrain: NOT made again (%s)' % e)
        if 'terrain_floors' not in steps and terrain_floors_on():          # a terrain made again gets the rule an export gives it
            steps = list(steps) + ['terrain_floors']
    if 'volume_decals' in steps:          # (2026-12-10) voldecals.py: written again with every material it can get (Cold War on the map, or the map's cache)
        try:
            from . import convert, voldecals
            had = any(p.name.lower().endswith(voldecals.PREFAB_SUFFIX) for p in (final / 'bo3' / 'map_source' / '_prefabs').rglob('*.map'))
            try:          # (2026-12-10) the map may already NAME the decal prefab although its file is gone: placed once, never twice
                had = had or (name + voldecals.PREFAB_SUFFIX).lower() in master.read_text(encoding='utf8', errors='replace').lower()
            except OSError:
                pass
            made, nyt, _rep = voldecals.build(cache, name, final, work / 'decals', convert, say)
            if made:          # the export's own follow-up on decal materials: reveal decals with Cold War's soft reveal + their shapes baked (revealbake.py)
                from . import layout, revealbake
                layout.apply(final, name, say)          # sorted first: the follow-up reads the package's sorted GDTs
                revealbake.run(final, name, say)
                # (2026-12-10, a user's package: "1 references point at a file that is not in the package ... zm_nuked_cw_volume_decals.map")
                # the prefab was just MOVED by that sort: the map must name its new place (made named the unsorted one)
                ms = final / 'bo3' / 'map_source'
                made = [('_prefabs/cold_war/%s/decals/%s' % (name, Path(m).name)) if (ms / '_prefabs' / 'cold_war' / name / 'decals' / Path(m).name).is_file() else m
                        for m in made]
            if made and not had:
                prefabs_new += made
            said += ['volume decals: %s%s' % (', '.join(made) or 'NOT made', ' (already placed by the map: written again, complete)' if made and had else '')] + [
                'volume decals: %s: %s' % (x['what'], x['why']) for x in nyt[:6]]
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! VOLUME DECALS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('volume decals: NOT added (%s)' % e)
    if 'terrain_decals' in steps:          # (2026-12-08) terrain_decals.py: road edges, tire tracks ... as straight-down volume decals
        try:
            from . import convert, terrain_decals
            th = getattr(o, 'terrain_heights', None)
            ground = Path(th).parent if th else (work / 'terrain' / '_work')
            had = any(p.name.lower().endswith(terrain_decals.PREFAB_SUFFIX) for p in (final / 'bo3' / 'map_source' / '_prefabs').rglob('*.map'))
            made, nyt, _rep = terrain_decals.build(cache, name, final, work / 'terrain_decals', convert, say, ground=ground)
            if made and not had:
                prefabs_new += made
            said += ['terrain decals: %s%s' % (', '.join(made) or 'NOT made', ' (already placed by the map: written again)' if made and had else '')] + [
                'terrain decals: %s: %s' % (x['what'], x['why']) for x in nyt[:6]]
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! TERRAIN DECALS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('terrain decals: NOT added (%s)' % e)
    if 'skirts' in steps:          # (2026-12-08) skirts.py: the blend of model bases into the terrain (Cold War's skirtBlend*)
        try:
            from . import skirts
            srep, snyt = skirts.apply(final, name, cache, work, say, backup=bk)
            said += ['skirts: %d materials blend into the terrain (%s), %d left as they are' % (len(srep.get('materials') or []), srep.get('type') or srep.get('error'),
                                                                                                len(srep.get('left') or []))] + [
                'skirts: %s: %s' % (x['what'], x['why']) for x in snyt[:6]]
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! SKIRTS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('skirts: NOT added (%s)' % e)
    if 'extras' in steps:          # (2026-12-09) extras.py: Cold War's detail colour + weather grime on the cw_lit_extra types
        try:
            from . import extras
            xrep, xnyt = extras.apply(final, name, cache, work, say, backup=bk)
            said += ['extras: %d materials get detail colour / weather grime, %d left as they are' % (len(xrep.get('materials') or []), len(xrep.get('left') or []))] + [
                'extras: %s: %s' % (x['what'], x['why']) for x in xnyt[:6]]
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! EXTRAS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('extras: NOT added (%s)' % e)
    if 'colour_sets' in steps:          # (2026-12-09) colour_sets.py: per-placement material colours (Cold War's mco overrides) as copies
        try:
            from . import colour_sets
            crep, cnyt = colour_sets.apply(final, name, cache, work, say, backup=bk)
            said += ['colour sets: %d placements repointed to %d model copies' % (crep.get('placements_repointed') or 0, crep.get('models_written') or 0)] + [
                'colour sets: %s: %s' % (x['what'], x['why']) for x in cnyt[:6]]
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! COLOUR SETS NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('colour sets: NOT added (%s)' % e)
    if 'glow_glass' in steps:          # (2026-12-08) glow_glass.py: lamp glass lit from inside its fixture glows like Cold War
        try:
            from . import glow_glass
            grep, _gnyt = glow_glass.apply(final, name, cache, work, say, backup=bk)
            said.append('glass lit from inside: %d materials glow (%s)' % (len(grep.get('materials') or []), ', '.join(m['material'] for m in grep.get('materials') or []) or grep.get('error') or 'none'))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! GLASS LIT FROM INSIDE NOT CHANGED: %s: %s' % (type(e).__name__, e))
            said.append('glass lit from inside: NOT changed (%s)' % e)
    # what the steps wrote in the parts' own places (the lights prefab, fetched model sets, their GDTs) is sorted like the rest
    fix = layout.apply(final, name, say)
    if prefabs_new:
        bodies = []
        for pf in prefabs_new:
            rel = fix(pf)
            guid = str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/' + pf)).upper()
            bodies.append('\n'.join(['guid "{%s}"' % guid, 'layer "000_Global/%s world"' % name, '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % rel, '"origin" "0 0 0"']))
        added, had = _append(master, bodies, set(), say)
        say('new prefab(s): %d placed by %s%s' % (added, master.name, ' (%d were already placed)' % had if had else ''))
    if att and len(att) == 4:
        d, bo3, nig, led = att
        bodies, layers = attached_bodies(final, name, cache, d, bo3, nig, led)
        # (2026-12-09) the named script models live in entities/<map>_cw_script_models.map (entity_budget.split_script_models): one already
        # there is counted as there, not added to the models prefab again; new ones are moved there after the append
        sm_ = master.parent / 'entities' / ('%s_cw_script_models.map' % name)
        in_sm = set(re.findall(r'^guid "\{([^}]+)\}"', sm_.read_text(encoding='utf8', errors='replace'), re.M)) if sm_.is_file() else set()
        fresh_ = [b for b in bodies if (re.search(r'^guid "\{([^}]+)\}"', b, re.M) or [None, None])[1] not in in_sm]
        added, had = _append(master, fresh_, layers, say)
        had += len(bodies) - len(fresh_)
        from . import entity_budget
        entity_budget.split_script_models(master, name, say)
        led['written'] = added + had
        missing = sum(1 for r in d['rows']['attached'] if d['names'][int(r[0])] in led['no_model'])
        say('attached parts: %d of %d added to %s (%d were already there), %d models fetched now; %d rows of %d models the game does not ship; '
            '%d rows LEFT OUT because their model could not be fetched%s' % (
                added, led['rows'], master.name, had, len(led['fetched']), led['not_in_game'], len(nig & {d['names'][int(r[0])] for r in d['rows']['attached']}),
                missing, (': ' + '; '.join('%s (%s)' % (n, w[:80]) for n, w in list(led['no_model'].items())[:8])) if missing else ''))
        if led['rows'] != led['written'] + led['not_in_game'] + missing:
            say('!! ledger: %d rows in, %d written + %d not in the game + %d without a model: the counts do not add up' % (led['rows'], led['written'], led['not_in_game'], missing))
        said.append('attached parts: %d of %d added, %d without a model' % (led['written'], led['rows'], missing))
    if 'clutter' in steps:          # (2026-12-08) clutter.py
        try:
            said.append(clutter_step(final, name, cache, say, work, master))
            layout.apply(final, name, say)          # the models it made came in after the sorting above: sorted now too
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! CLUTTER NOT ADDED: %s: %s' % (type(e).__name__, e))
            said.append('clutter: NOT added (%s)' % e)
    if 'siege' in steps:
        try:
            led = siege.for_package(final, name, cache, say)
            said.append('animated props: %s' % ('NOT made' if led is None else '%s of %s written' % (led.get('written'), led.get('rows'))))
        except Exception as e:          # noqa: BLE001
            say('!! ANIMATED PROPS NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('animated props: NOT made (%s)' % e)
    if 'scenes' in steps:
        try:
            from . import scenes
            led = scenes.for_package(final, name, cache, say)
            if led and (led.get('animated') or led.get('still')):          # the props' set came in after the sorting above: sorted now too
                layout.apply(final, name, say)
            said.append('scenes: %s' % ('NOT made' if led is None else '%s of %s animated, %s still, %s left out' % (
                led.get('animated'), led.get('scenes'), led.get('still'), led.get('left_out'))))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! SCENES NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('scenes: NOT made (%s)' % e)
    if 'terrain_floors' in steps:          # (2026-12-13) terrain_floors.py: the terrain under Cold War's floors lowered, its lift cleared there
        try:
            from . import terrain_floors
            floors_npz, _zone = world_collision(cache, say, work / 'floors')          # (2026-12-17) read fresh, never the map cache's
            rep = terrain_floors.apply(final, name, floors_npz, say, backup=final.parent / ('terrain_floors_backup_' + time.strftime('%Y%m%d_%H%M%S')))
            said.append('terrain under floors: %s' % (('NOT checked (%s)' % rep['not_done']) if rep.get('not_done') else '%d points lowered, lift cleared in %d texels' % (
                sum(v['points_lowered'] for v in rep['files'].values()), sum(rep['lift'].values()))))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! TERRAIN UNDER FLOORS NOT LOWERED: %s: %s' % (type(e).__name__, e))
            said.append('terrain under floors: NOT done (%s)' % e)
    if 'uvs' in steps:          # (2026-12-13) model UVs that are not numbers stop the linker (mp_drive's projector: 377 tangent asserts)
        try:
            from . import uv_repair
            done = uv_repair.repair_tree(final / 'bo3' / 'model_export', say, backup_dir=final.parent / ('uv_backup_' + time.strftime('%Y%m%d_%H%M%S')))
            said.append('UVs: %s' % ('%d corners repaired in %d model levels (originals beside the package, uv_backup_*)' % (sum(done.values()), len(done))
                                     if done else 'every model level has numbers for UVs'))
            # the half-float precision pass runs at the END of the patch (below), after every step that writes models
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! UVS NOT CHECKED: %s: %s' % (type(e).__name__, e))
            said.append('UVs: NOT checked (%s)' % e)
    if 'clipmap' in steps:          # (2026-12-12) the clip map prefab again, as an export makes it (swim water: clip_water + underwater pbg_box)
        try:
            from . import clipmap_prefab, vehicles
            zone, why = vehicles.zone_for(cache)
            if not zone:
                raise RuntimeError('the Cold War name of the map is not known: %s' % why)
            pkg_npz = next(iter(sorted((final / 'installer' / 'collision').glob('*-world-collision.npz')) + sorted((final / 'collision').glob('*-world-collision.npz'))), None)
            cm = clipmap_prefab.make(final, name, zone, work / 'clipmap', say, package_npz=pkg_npz)
            said.append('clip map: %s' % ('%s brushes written%s' % (cm.get('brushes'), '; NOT written: %s' % cm['lost'] if cm.get('lost') else '')
                                          if cm.get('made') else 'NOT made (%s)' % cm.get('why')))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! CLIP MAP NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('clip map: NOT made (%s)' % e)
    if 'shadow_brushes' in steps:          # (2026-12-14) TEST: Cold War's shadow-only boxes as BO3 shadowcaster brushes (shadow_brushes.py)
        try:
            from . import shadow_brushes
            led = shadow_brushes.apply(final, name, say)
            said.append('shadow caster brushes (TEST): %s' % ('NOT made' if led is None else '%s brushes for %s placements (%s exact, %s hulls, %s slabs)' % (
                led.get('brushes'), led.get('placements'), led.get('exact'), led.get('hull'), led.get('slab'))))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! SHADOW CASTER BRUSHES NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('shadow caster brushes (TEST): NOT made (%s)' % e)
    if 'glass' in steps:          # (2026-12-12) TEST: Cold War's window panes (glass entities) placed + glass_clip brushes (glass_entities.py)
        try:
            from . import glass_entities
            led = glass_entities.apply(final, name, cache, say)
            said.append('glass (TEST): %s' % ('NOT made' if led is None else ('%s of %s panes placed as breakable BO3 glass (%s), %s brushes' % (
                led.get('placed'), led.get('glass'), led.get('glass_type'), led.get('brushes')) if led.get('glass_type') else
                '%s of %s panes placed, %s glass_clip brushes' % (led.get('placed'), led.get('glass'), led.get('brushes')))))          # (2026-12-13) breakable mode said "glass_clip"
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! GLASS NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('glass (TEST): NOT made (%s)' % e)
    if 'scene_fx' in steps or 'scenes' in steps:          # the scenes step rewrites the scenes prefab: its effects come back with it
        try:
            from . import scene_fx
            led = scene_fx.for_package(final, name, cache, say)
            said.append('scene effects: %s' % ('NOT made' if led is None else '%s carried by clips, %s spinning, %s still, %s not made' % (
                led.get('attached'), led.get('spinning'), led.get('still'), led.get('not_made'))))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! SCENE EFFECTS NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('scene effects: NOT made (%s)' % e)
    if 'material' in steps:
        try:
            done = material(final, name, [m for m in o.material.split(',') if m], say, work, getattr(o, 'material_from', None))
            said.append('materials converted again: %s' % (', '.join(done) or 'none'))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! MATERIALS NOT CONVERTED AGAIN: %s: %s' % (type(e).__name__, e))
            said.append('materials: NOT converted again (%s)' % e)
    if 'minimap' in steps:
        try:
            from . import minimap, vehicles
            mm = minimap.build(final, name, cache, vehicles.zone_for(cache)[0] or name, say, picture_file=getattr(o, 'minimap_picture', None))
            if mm:          # map.json gets the entry; the package's installer is brought up to date (it reads the entry)
                mj = next((f for f in (final / 'installer' / 'map.json', final / 'map.json') if f.is_file()), None)
                if mj is not None:
                    d = json.loads(mj.read_text(encoding='utf8'))
                    d['maps'][0]['minimap'] = mm
                    mj.write_text(json.dumps(d, indent=1), encoding='utf8')
                ps = next((f for f in (final / 'installer' / 'install.ps1', final / 'install.ps1') if f.is_file()), None)
                if ps is not None:
                    from . import package as _pk
                    ps.write_text(_pk.INSTALL_PS1, encoding='utf8')
                said.append('minimap: %s' % mm['material'])
            else:
                said.append('minimap: NOT made (see above)')
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! MINIMAP NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('minimap: NOT made (%s)' % e)
    if 'sea' in steps:
        try:
            from . import sea
            srep = sea.apply(final, name, say)
            said.append('sea: %s' % (', '.join('%s (%d models)' % (k, v['models']) for k, v in srep['materials'].items()) or 'no water_shore sea'))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! SEA STEP STOPPED: %s: %s' % (type(e).__name__, e))
            said.append('sea: NOT done (%s)' % e)
    if 'lods' in steps:
        try:
            said.append(lods(final, name, cache, say, work, bk, getattr(o, 'also', None) or ()))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! LOD SWITCH DISTANCES NOT WRITTEN: %s: %s' % (type(e).__name__, e))
            said.append('LOD switch distances: NOT written (%s)' % e)
    if 'vehicle_lights' in steps:
        try:
            said.append(vehicle_lights(final, name, cache, say, bk, getattr(o, 'also_prefab', None) or ()))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! VEHICLE LIGHTS NOT WRITTEN: %s: %s' % (type(e).__name__, e))
            said.append('vehicle lights: NOT written (%s)' % e)
    if 'fx_brightness' in steps:
        try:
            s1, s2, nf = fx_brightness(final, name, say)
            said.append("fx brightness: %d materials at Treyarch's value, %d lowered by the gap; %d lens flares fade with distance" % (s1, s2, nf))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! FX BRIGHTNESS NOT DONE: %s: %s' % (type(e).__name__, e))
            said.append('fx brightness: NOT done (%s)' % e)
    if 'gloss_range' in steps:          # (2026-12-16, mp_drive entrance slab wet / plastic) decal materials' gloss from Cold War's roughness
        try:
            from . import gloss_range
            grr = gloss_range.apply_root(final / 'bo3', final, say, backup=bk / 'bo3', name=name)
            said.append('gloss range: %d materials given Cold War\'s gloss%s%s' % (grr['written'],
                        '; %d without a Cold War range left on BO3\'s default' % len(grr['no_range']) if grr['no_range'] else '',
                        '; %d not in the report' % len(grr['not_found']) if grr['not_found'] else ''))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! GLOSS RANGE NOT WRITTEN: %s: %s' % (type(e).__name__, e))
            said.append('gloss range: NOT written (%s)' % e)
    if 'fx_models' in steps:          # (2026-12-15, mp_drive tumbleweed drawn as a dark solid blob) effect-model materials made again
        try:
            from . import fxmodels
            if not cache:
                raise RuntimeError('the map cache is needed (--cache): the effect models\' Cold War materials are read from it')
            frep = fxmodels.refresh_materials(final / 'bo3', name, Path(cache) / 'source' / 'fx_effects', say, backup=bk / 'bo3')
            if frep.get('missing'):
                say('!! FX MODELS NOT MADE AGAIN: %s' % frep['missing'])
                said.append('fx models: NOT done (%s)' % frep['missing'])
            else:
                said.append('fx models: %d materials made again (%s)%s' % (sum(frep['changed'].values()), ', '.join('%s x%d' % kv for kv in sorted(frep['changed'].items())) or 'none changed',
                                                                         '; %d kept (see log)' % len(frep['kept']) if frep['kept'] else ''))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! FX MODELS NOT MADE AGAIN: %s: %s' % (type(e).__name__, e))
            said.append('fx models: NOT done (%s)' % e)
    if 'ropes' in steps:
        try:
            from . import ropes
            rrep = ropes.apply(final, name, cache, say)
            said.append('ropes: %d written%s' % (rrep['ropes'], ('; %s' % '; '.join(rrep['lost'][:3])) if rrep['lost'] else ''))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! ROPES NOT WRITTEN: %s: %s' % (type(e).__name__, e))
            said.append('ropes: NOT written (%s)' % e)
    if 'entities' in steps:
        try:
            from . import entity_translate
            erep = entity_translate.apply(final, name, cache, say)
            if 'sounds' not in steps:          # (2026-12-08) a prefab written anew is all parked: switch on what the package's sounds already cover
                from . import audio
                audio.reapply(final, name, say)
            said.append('entities: %d BO3 entities written%s' % (erep.get('written', 0), ('; %s' % '; '.join(erep['lost'][:4])) if erep.get('lost') else ''))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! MAP ENTITIES NOT TRANSLATED: %s: %s' % (type(e).__name__, e))
            said.append('entities: NOT translated (%s)' % e)
    if 'sounds' in steps:
        try:
            from . import audio
            srep = audio.apply(final, name, cache, say)
            mj = Path(final) / 'map.json'
            if srep.get('map_json') and mj.is_file():          # install.bat adds the alias file to the map's sound zone and the rooms to its ambient file
                doc = json.loads(mj.read_text(encoding='utf8'))
                ms = doc.get('maps') or []
                if ms:
                    ms[0]['sound'] = srep['map_json']
                    mj.write_text(json.dumps(doc, indent=1), encoding='utf8')
            said.append('sounds: %d aliases, %d files, %d rooms; switched on %s%s' % (
                srep.get('aliases', 0), srep.get('files', 0), srep.get('rooms', 0), srep.get('unparked'),
                ('; %d left out (see above)' % len(srep['lost'])) if srep.get('lost') else ''))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! MAP SOUNDS NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('sounds: NOT made (%s)' % e)
    if 'collision' in steps:
        try:
            said.append(collision_step(final, name, cache, say, work))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! COLLISION NOT MADE: %s: %s' % (type(e).__name__, e))
            said.append('collision: NOT made (%s)' % e)
    if 'cookie_limit' in steps:          # (2026-12-07) the lights prefab of the package (and with --installed the installed copy, backed up first)
        try:
            from . import lights as _lights
            done_c = []
            for f in list((final / 'bo3' / 'map_source' / '_prefabs').rglob('%s_cw_lights.map' % name)):
                raw = f.read_bytes()
                txt, gone, before = _lights.cap_spot_cookies(raw.decode('utf8'))
                if gone:
                    f.write_bytes(txt.encode('utf8'))
                    (final / 'report' / 'lights_cookie_limit.txt').write_text(_lights.cookie_limit_report(gone, before), encoding='utf8')
                done_c.append('%s: %d spot cookies, %d lost the cookie' % (f.name, before, len(gone)))
                if getattr(o, 'installed', False) and gone and (final / 'installer' / 'installed_into.txt').is_file():
                    bo3 = Path((final / 'installer' / 'installed_into.txt').read_text(encoding='utf-8-sig').strip())
                    inst = bo3 / 'map_source' / f.relative_to(final / 'bo3' / 'map_source')
                    if inst.is_file():
                        (Path(bk) / 'cookie_limit_installed').mkdir(parents=True, exist_ok=True)
                        shutil.copy2(inst, Path(bk) / 'cookie_limit_installed' / inst.name)
                        r2 = inst.read_bytes().decode('utf8')
                        inst.write_bytes(_lights.cap_spot_cookies(r2)[0].encode('utf8'))
                        done_c.append('installed copy too')
            said.append('cookie limit: ' + ('; '.join(done_c) or 'no lights prefab'))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! COOKIE LIMIT NOT APPLIED: %s: %s' % (type(e).__name__, e))
            said.append('cookie limit: NOT applied (%s)' % e)
    if 'vehicle_poses' in steps:
        try:
            from . import vehicle_poses
            vrep = vehicle_poses.apply(final, name, cache, say, raw_roots=[Path(r) for r in (getattr(o, 'from_', None) or [])])
            said.append('vehicle poses: %d placements posed%s' % (len(vrep['posed']), ('; %d LEFT in the resting pose (see above)' % len(vrep['left'])) if vrep['left'] else ''))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! VEHICLE POSES NOT BAKED: %s: %s' % (type(e).__name__, e))
            said.append('vehicle poses: NOT baked (%s)' % e)
    if 'ramps' in steps:
        try:
            said.append(ramps_step(final, bk, say, getattr(o, 'installed', False)))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! RAMPS NOT PADDED: %s: %s' % (type(e).__name__, e))
            said.append('ramps: NOT padded (%s)' % e)
    if any(s in steps for s in ('dupes', 'names', 'pictures', 'stubs')):
        from . import repair
        try:
            said += repair.run(o, final, name, [s for s in steps if s in ('dupes', 'names', 'pictures', 'stubs')], bk, say)
        except repair.Stop as e:
            say('!! REPAIR STOPPED, nothing more of it written: %s' % e)
            said.append('repair: STOPPED (%s)' % e)
    # (2026-12-13, the user: "ensure that's true for future exports no matter what world piece") BO3 keeps model UVs as half floats: far UVs are
    # moved by whole repeats toward 0 (uv_repair.recentre_tree) LAST, after every step that writes or rewrites model files (lods, vehicle_poses,
    # sea, siege, scenes, clutter, terrain, attached, colour copies ...). Only a patch made of steps that never touch a model skips it. Running it
    # twice moves nothing the second time.
    if ('uvs' in steps or set(steps) - NO_MODEL_STEPS) and os.environ.get('CWBO3_UV_PRECISION', '').strip().lower() not in ('0', 'off', 'no'):
        try:
            from . import colour_sets, uv_repair
            backups = final.parent / ('uv_backup_' + time.strftime('%Y%m%d_%H%M%S'))          # (2026-12-16) both checks in ONE read of each file
            bad_uv, moved = uv_repair.check_tree(final / 'bo3' / 'model_export', colour_sets.gdt_entries(final / 'bo3' / 'source_data', deep=True), say,
                                                 backup_dir=backups, precision_backup_dir=backups / 'precision')
            if bad_uv:          # (2026-12-13, Hybs) UVs that are not numbers stop the linker: repaired after every model-writing patch too
                said.append('UVs that were not numbers: %d corners repaired in %d model files' % (sum(bad_uv.values()), len(bad_uv)))
            said.append('UV precision: %d triangles moved near 0 in %d model files' % (sum(r['moved'] for r in moved.values()), len(moved)))
        except Exception as e:          # noqa: BLE001
            import traceback
            traceback.print_exc()
            say('!! UV PRECISION NOT DONE: %s: %s (far tiles and lines may shear in game; run the patch step uvs again)' % (type(e).__name__, e))
            said.append('UV precision: NOT done (%s)' % e)
    try:          # (2026-12-07, mp_icbm: the collision step wrote collision\ at the top while the package keeps it in installer\, so the
        # injector would have used the OLD package) the package top is tidied as the export does it (tidy.py): loose files to installer / notes / report
        from . import tidy
        tidy.apply(final, say)
    except Exception as e:          # noqa: BLE001 - said
        say('!! the package top was NOT tidied (%s: %s): check that installer\\collision holds the newest collision package' % (type(e).__name__, e))
    try:          # (2026-12-20) Cold War's surface type on every material: without one the linker stops (surface_types.py)
        from . import surface_types
        surface_types.complete(final, say)
    except Exception as e:          # noqa: BLE001 - said; bo3_limits.py G3 writes <none> at install
        say('!! SURFACE TYPES NOT WRITTEN (%s: %s): install.bat writes <none> on them (bullet hits use the default effect)' % (type(e).__name__, e))
    try:          # (2026-12-07) the limits of Black Ops III's tools, on the patched package (bo3_limits.py; install.ps1 runs it too)
        from . import bo3_limits
        lim = bo3_limits.check_package(final)
        if lim:
            bo3_limits.report(lim, say)
            said.append('BO3 tool limits: %d problem(s) that would stop or spoil the link' % len(lim))
        else:
            say('Black Ops III tool limits: nothing in this package breaks a link (sound aliases, zone order)')
    except Exception as e:          # noqa: BLE001 - said; install.ps1 checks again
        say('!! the Black Ops III tool limits were NOT checked: %s: %s' % (type(e).__name__, e))
    broken = layout.check(final, name)
    if broken:
        say('!! %d references point at a file that is not in the package, e.g. %s' % (len(broken), '; '.join('%s -> %s' % r for r in broken[:5])))
        (final / 'report' / 'broken_references.txt').write_text(''.join('%s  ->  %s\n' % r for r in broken), encoding='utf8')
    else:
        say('references: every texture, model and prefab the package names is in it')
    note = final / 'report' / 'patched.txt'
    with open(note, 'a', encoding='utf8') as fh:
        fh.write('%s  cw_bo3.py patch (%s)\n%s\n\n' % (time.strftime('%Y-%m-%d %I:%M %p'), ', '.join(steps), ''.join('  - %s\n' % s for s in said)))
    rm = final / 'READ ME.txt'
    if rm.is_file():
        t = rm.read_text(encoding='utf8')
        stamp = '\nPATCHED %s (without exporting again): %s\n' % (time.strftime('%Y-%m-%d %I:%M %p'), '; '.join(said))
        rm.write_text(t.rstrip('\n') + '\n' + stamp, encoding='utf8')
    shutil.rmtree(work, ignore_errors=True)
    try:          # the export's own kept working files (export_work): released once nothing is missing any more, else said with their size
        line = export_work(final, say)
        if line:
            said.append(line)
    except Exception as e:          # noqa: BLE001 - said; the patch itself is done
        say('!! the export\'s kept working files were not checked: %s: %s' % (type(e).__name__, e))
    try:          # (2026-12-10) an effect sound no step brought is taken out of its effect (an effect naming a missing alias would not link)
        from . import audio as _au
        if _au.empty_fx_placeholders(final, say):
            said.append('effect sounds not brought were left out')
    except Exception as e:          # noqa: BLE001
        say('!! effect sound placeholders could not be checked: %s: %s' % (type(e).__name__, e))
    from . import package          # (2026-12-10) imported here: the module imports it inside its functions
    try:          # (2026-12-10) the custom material types the package's materials use NOW (a step above may have given decals cw_decal_reveal)
        sd = Path(final) / 'bo3' / 'source_data'
        package.place_techsets(Path(final) / 'bo3', [g.read_text(encoding='utf8', errors='replace') for g in sorted(sd.rglob('*.gdt'))] if sd.is_dir() else [])
        t = package.material_types(Path(final) / 'bo3')
        miss = [x['type'] for x in t['not_shipped'] + t['unknown']]
        if miss:
            said.append('!! custom material types still NOT in the package: %s' % ', '.join(miss))
    except Exception as e:          # noqa: BLE001
        say('!! the custom material types were not checked: %s: %s' % (type(e).__name__, e))
    say('PATCHED: ' + ' | '.join(said))
    return 0
