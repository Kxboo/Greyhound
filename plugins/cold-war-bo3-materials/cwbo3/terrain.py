"""Terrain of a Cold War map for Black Ops 3, by the TIN method (the one used for zm_silver, zm_zoo and the other SuperTerrain maps so far).

    cw_bo3.py terrain [--set NAME] [--out DIR] [--budget N] [--zip]        the map loaded in the running game

TIN = a triangulated irregular network: instead of a regular grid the ground is covered with triangles of different sizes, small where it bends
and large where it is flat, fitted to Cold War's own collision heights (one sample every 16 units) until the triangle budget is used up. Black Ops 3
caps colliding terrain triangles (69,162 at compile), which is why a full grid does not fit. The result is a Radiant prefab of terrain patches that
are both drawn and collided, with one material per Cold War surface type (footsteps and bullet marks follow the surface).

FOR NOW this is the only terrain method on offer. What it means, said in the report and on screen:
  - the shape is an approximation: the report gives the height error against Cold War's samples (median, 90 %, 99 %, worst), in game units;
  - NOT EXPORTABLE YET: the terrain's own textures and blending (the materials written are plain, one per surface type), and its small ground cover.

The heights are read from the running game through the Map Kit plug-in beside this one (read-only). The TIN builder ships with this plugin
(cwbo3/tin_builder.py, a self-contained copy of the Terrain Reconstructor's tin_patch_terrain.py); it needs the Python packages scipy and pydelatin:
    python -m pip install pydelatin scipy
When the Python that runs the plugin does not have them, another one can be named, without writing any path into a script:
    CWBO3_TIN_PYTHON (or "tin_python" in tools/local_paths.json, your own file)   a Python that has pydelatin and scipy
    CWBO3_TIN_TOOLS  (or "tin_tools")                                             a folder with a newer tin_patch_terrain.py to use instead
Without the packages the command says NOT EXPORTABLE YET on this install and what to do.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def local(key):
    """CWBO3_<KEY>, else what the Map Kit's offline setup wrote down (siblings.offline_paths; {} with CWBO3_NO_LOCAL_PATHS)"""
    from .siblings import offline_paths
    v = os.environ.get('CWBO3_' + key.upper()) or offline_paths().get(key)
    return Path(v) if v else None


def find_tin():
    """(the TIN builder script or None, python to run it with, why not)"""
    tools = local('tin_tools')
    builder = tools / 'tin_patch_terrain.py' if tools is not None and (tools / 'tin_patch_terrain.py').is_file() else Path(__file__).resolve().parent / 'tin_builder.py'
    tried = []
    for py in (Path(sys.executable), local('tin_python')):
        if py is None or str(py) in tried:
            continue
        tried.append(str(py))
        try:
            ok = subprocess.run([str(py), '-c', 'import pydelatin, scipy'], capture_output=True, text=True).returncode == 0
        except OSError:
            ok = False
        if ok:
            return builder, py, None
    return None, None, ('the TIN builder needs the Python packages pydelatin and scipy. Install them:  python -m pip install pydelatin scipy   '
                        '(or set CWBO3_TIN_PYTHON, or "tin_python" in tools/local_paths.json, to a Python that has them)')


def open_installer(pkg, bo3_folder):
    """The package's own installer, in its own window, on the Black Ops III folder the user chose (Greyhound: Settings > Terrain). It shows its
    numbered steps there and refuses while Radiant or the game is open. -> (started, what to tell the user)"""
    pkg, folder = Path(pkg), Path(str(bo3_folder).strip().strip('"'))
    if folder.name.lower() == 'blackops3.exe':
        folder = folder.parent
    if not (folder / 'BlackOps3.exe').is_file():
        return False, 'NOT installed: there is no BlackOps3.exe in %s. Choose the folder that contains BlackOps3.exe, or run install.bat in the package folder.' % folder
    if os.environ.get('CWBO3_INSTALL_WINDOW') == '0':          # for tests: the same installer without a window, waited for
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(pkg / 'install.ps1'), '-Bo3', str(folder)] +
                           (['-NoDatabase'] if os.environ.get('CWBO3_INSTALL_NODB') == '1' else []), capture_output=True, text=True, errors='replace')
        last = [x for x in (r.stdout or '').splitlines() if x.strip()]
        return r.returncode == 0, 'installer: ' + (last[-1].strip() if last else 'no output')
    subprocess.Popen(['cmd', '/k', 'install.bat', str(folder)], cwd=str(pkg), creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
    return True, 'The installer opened in its own window on %s: it shows its progress there.' % folder


SHADER_DIR = Path(__file__).resolve().parent / 'terrain_shader'
REDUCED = []          # control maps used below their full size in this run (cw_bake_inputs --allow-reduced-controls): reported, never silent


def _script(py, script, args, extra_path=()):
    """run one of the vendored scripts with a Python that does not look beside the script by itself (Greyhound's bundled one does not)"""
    paths = [str(SHADER_DIR)] + [str(x) for x in extra_path]
    code = 'import sys, runpy; sys.path[:0] = %r; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")' % (paths,)
    return subprocess.run([str(py), '-c', code, str(script)] + [str(a) for a in args], capture_output=True, text=True, errors='replace')


def _last(r):
    lines = [ln for ln in ((r.stderr or '') + '\n' + (r.stdout or '')).strip().splitlines() if ln.strip()]
    return (lines[-1] if lines else 'no message')[:260]


def _capture(exe, src_root, lean, say):
    """Greyhound's terrain capture of the loaded map into src_root -> (the _source folder or None, the process result, seconds)"""
    import shutil
    import threading
    shutil.rmtree(src_root, ignore_errors=True)
    say('saving the terrain\'s own textures from the running game (Greyhound, %s)...' % (
        'only what the terrain material needs' if lean else 'the full capture: this is the long one, about 10 minutes'))
    t0, stop = time.time(), threading.Event()

    def beat():
        while not stop.wait(30):
            say('   ... still saving the terrain\'s textures (%d min %02d s so far)' % ((time.time() - t0) // 60, (time.time() - t0) % 60))
    th = threading.Thread(target=beat, daemon=True)
    th.start()
    env = dict(os.environ, CWBO3_AUTO='off')
    env.pop('GREYHOUND_TERRAIN_SHADER_ONLY', None)
    if lean:
        env['GREYHOUND_TERRAIN_SHADER_ONLY'] = '1'
    try:
        r = subprocess.run([str(exe), 'superterrain', '--all', '--export-root', str(src_root)], cwd=str(exe.parent), capture_output=True, text=True, errors='replace', env=env)
    finally:
        stop.set()
        th.join(timeout=5)
    source = next((x for x in Path(src_root).rglob('_source') if x.is_dir()), None) if Path(src_root).is_dir() else None
    secs = time.time() - t0
    say('   time: saving the terrain\'s textures took %d s' % secs)
    return source, r, secs


def _inputs_ok(bake):
    """are these shader inputs whole? (the fixture and every file it names)"""
    try:
        fx = json.loads((Path(bake) / 'fixture.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        return False
    names = [t.get('file') for t in fx.get('textures') or [] if t.get('file')] + ['layers.bin', 'generic.bin', 'scene.bin', 'distortion.bin']
    return bool(fx.get('textures')) and all((Path(bake) / n).is_file() for n in names)


def wrong_tile(bake, kept=None):
    """(2026-12-12, zm_sat grid 3 / Tundra grid 2) saved terrain inputs whose tile is ANOTHER grid's: the reader picked tiles by size and two
    grids of one size got the same one (identical but for the camera-dependent bytes and the picture numbers, which change between captures).
    They are not used: -> why, or '' (the caller reads this grid again from the game with the fixed reader)."""
    import struct
    bake = Path(bake)
    folder = Path(kept).parent if kept else bake.parent
    varying = {120, 124, 144, 148, 168, 180, 196, 208, 224, 236, 300, 304, 308, 312}          # camera / picture numbers: differ between captures
    try:
        t = (bake / 'tile_0.bin').read_bytes()
    except OSError:
        return ''
    for d in sorted(folder.glob('terrain_shader_inputs*')):
        if (kept and d.resolve() == Path(kept).resolve()) or d.resolve() == bake.resolve():
            continue
        try:
            u = (d / 'tile_0.bin').read_bytes()
        except OSError:
            continue
        if len(u) == len(t) and all(t[o:o + 4] == u[o:o + 4] for o in range(0, len(t), 4) if o not in varying):
            # the same tile in two grids: the one whose camera (own origin - bytes 144 / 148) lies OUTSIDE its own grid holds the other's
            if own_camera_inside(bake, t) is False and own_camera_inside(d, u) is not False:
                return 'its saved tile is the one of %s (the reader picked tiles by size, and these grids have one size)' % d.name
    return ''


def own_camera_inside(folder, tile):
    """is the camera a saved tile gives with its own grid's origin inside that grid? (None: not known)"""
    import struct
    try:
        m = json.loads((Path(folder) / 'fixture.json').read_text(encoding='utf8'))['mapping']
        ox, oy = m['origin']
        ext = m['width'] * m['cell']
        cx, cy = ox - struct.unpack_from('<f', tile, 144)[0], oy - struct.unpack_from('<f', tile, 148)[0]
    except (OSError, ValueError, KeyError, struct.error):
        return None
    return ox <= cx <= ox + ext and oy <= cy <= oy + ext


def shader_material(name, work, set_dir, mapkit_vendor, say=print, cache=None, map_hash=None, mapping=0, lift_play=None, lift_grid=None):
    """Cold War's own terrain material for this map, written into the set (which is laid out like the game folder)
    -> (material name, None) or (None, why it could not be made). Unless the map's cache already has the shader inputs, the game must be
    running on the map with the terrain in view."""
    import shutil
    from . import live
    if os.environ.get('CWBO3_TERRAIN_PLAIN'):
        return None, 'CWBO3_TERRAIN_PLAIN is set: plain materials were asked for'
    sfx = '' if not mapping else '_m%d' % mapping          # (2026-11-30) one set of inputs per TerrainGfx mapping (Nuketown: the desert and the town)
    bake = Path(work) / ('terrain_shader_inputs' + sfx)
    kept = Path(cache) / 'source' / ('terrain_shader_inputs' + sfx) if cache else None
    if not _inputs_ok(bake) and kept is not None and _inputs_ok(kept) and os.environ.get('CWBO3_TERRAIN_REREAD') != '1':          # 1. saved for a patch (an export reads them again)
        try:
            same = json.loads((kept / 'saved_for.json').read_text(encoding='utf8')).get('map_hash') in (None, map_hash)
        except (OSError, ValueError):
            same = True
        if same:
            shutil.rmtree(bake, ignore_errors=True)
            shutil.copytree(kept, bake)
            say('the terrain material\'s inputs were saved by an earlier export of this map (in its cache): used again, the game is not read for them')
            bad = wrong_tile(bake, kept)
            if bad:          # (2026-12-12) read again from the game with the fixed reader; the wrong inputs are kept aside, never deleted
                shutil.rmtree(bake, ignore_errors=True)
                aside = kept.parent / ('_wrong_tile_' + kept.name + '_' + time.strftime('%Y%m%d_%H%M%S'))
                os.replace(kept, aside)
                say('!! the saved terrain inputs of this grid are NOT used: %s. Read again from the game (they are kept aside in %s)' % (bad, aside.name))
    if not _inputs_ok(bake):
        exe = live.find_greyhound(None)
        if exe is None:
            try:
                from . import world
                common, _gh = world._mapkit()
                exe = common.GREYHOUND if common.GREYHOUND.exists() else None
            except Exception:          # noqa: BLE001
                exe = None
        if exe is None:
            return None, 'Greyhound.exe was not found'
        src_root = Path(work) / 'terrain_source'
        source = next((x for x in src_root.rglob('_source') if x.is_dir()), None) if src_root.is_dir() else None
        tries = [None] if source is not None else ([False] if os.environ.get('CWBO3_TERRAIN_FULL_CAPTURE') else [True, False])
        why = 'nothing was tried'
        recaptured = False
        for lean in tries:          # 2. the lean capture, 3. the full one when the lean one does not give usable inputs
            if lean is None:
                say('the terrain\'s textures were already saved by an earlier run in this folder: used again')
            else:
                source, r, _secs = _capture(exe, src_root, lean, say)
                if source is None:
                    said = _last(r)
                    if said == 'no message':          # Greyhound writes its console lines to superterrain_cli.log beside it (the console is not the pipe)
                        try:
                            log = [ln for ln in (Path(exe).parent / 'superterrain_cli.log').read_text(encoding='utf8', errors='replace').splitlines() if ln.strip()]
                            said = ('superterrain_cli.log: ' + log[-1])[:260] if log else said
                        except OSError:
                            pass
                    why = 'Greyhound did not save the terrain source (exit %s): %s' % (r.returncode, said)
                    if lean:
                        say('!! the lean terrain capture gave nothing (%s): doing the full capture instead' % why)
                    continue
            shutil.rmtree(bake, ignore_errors=True)
            say('reading the terrain shader\'s inputs from the running game (the terrain must be in view, not a menu)...')
            extra = []
            for attempt in range(4):
                shutil.rmtree(bake, ignore_errors=True)
                r = _script(sys.executable, SHADER_DIR / 'cw_bake_inputs.py', [source, bake, '--mapping', str(mapping)] + extra, extra_path=[mapkit_vendor])
                said = _last(r)
                if r.returncode == 0 or attempt == 3:
                    break
                if 'keep changing' in said or 'is it in view' in said:          # a frame that was being redrawn: try again a moment later
                    say('   the game was redrawing the terrain (%s): trying again' % said)
                    time.sleep(2)
                elif 'was not saved by the source capture' in said and '--fill-missing-controls' not in extra:
                    # (2026-12-16, mp_amerika: control picture 34, a 2048 BC5 the game streams, had no pixels in the capture) a stand-in for now,
                    # filled from the game files below (_layers_from_game_files, the reader a control map that came out smaller already uses);
                    # one the game files cannot fill either stops the terrain shader, said
                    say('   a terrain control picture has no pixels in the capture (%s): taking it from the game files instead' % said)
                    extra = extra + ['--fill-missing-controls']
                elif 'not its full' in said and '--allow-reduced-controls' not in extra:
                    # (2026-11-29 Nuketown) the packages of this install hold only a smaller top mip of a control map and the full one is in the
                    # game's GPU memory, which cannot be read: the largest the game has is used, and that is said where the user looks
                    # (2026-11-29 Nuketown) the running game's package index gave a smaller top mip than Cold War draws; the offline reader found
                    # the full 2048 of the same picture: it is asked next (_layers_from_game_files), and only what it cannot fill is called reduced
                    say('   a terrain control map came out smaller than in Cold War (%s): taking it from the game files instead' % said)
                    extra = extra + ['--allow-reduced-controls']
                else:
                    break
            if r.returncode == 0 and _inputs_ok(bake):
                break
            why = 'the terrain shader\'s inputs could not be read from the game: %s' % _last(r)
            if 'capture and frame disagree' in _last(r) and not recaptured:          # (2026-11-30) the game renumbered its pictures since the capture
                recaptured = True
                say('   %s: capturing the terrain\'s pictures again and baking right after' % _last(r))
                shutil.rmtree(src_root, ignore_errors=True)
                tries.append(False if os.environ.get('CWBO3_TERRAIN_FULL_CAPTURE') else True)
                continue
            if lean:
                say('!! the lean terrain capture did not give usable inputs (%s): doing the full capture instead' % why)
        if not _inputs_ok(bake):
            return None, why
        if kept is not None:          # for the next export of this map: no folder of this PC is kept in it
            try:
                shutil.rmtree(kept, ignore_errors=True)
                shutil.copytree(bake, kept)
                fx = json.loads((kept / 'fixture.json').read_text(encoding='utf8'))
                for k in ('source', 'output_directory'):
                    if isinstance(fx.get(k), str):
                        fx[k] = ''
                (kept / 'fixture.json').write_text(json.dumps(fx), encoding='utf8')
                (kept / 'saved_for.json').write_text(json.dumps(dict(map_hash=map_hash, saved=time.strftime('%Y-%m-%d %H:%M:%S'))), encoding='utf8')
                cap_names = _capture_names(work)          # (2026-12-04) so a later export can still ask the game files for these pictures by name
                if cap_names:
                    (kept / PICTURE_NAMES).write_text(json.dumps({'%x' % k: v for k, v in sorted(cap_names.items())}, indent=0), encoding='utf8')
                else:
                    say('!! the terrain capture named no pictures: the kept inputs have no %s, so a later export cannot fill their gaps from the game files' % PICTURE_NAMES)
                say('the terrain material\'s inputs are saved in the map\'s cache for terrain patches (Update parts) without the game; a new export reads them again')
            except OSError as e:
                say('!! the terrain material\'s inputs could not be saved for terrain patches (%s): a patch of the terrain needs the game' % e)
    try:
        fx = json.loads((bake / 'fixture.json').read_text(encoding='utf8'))
        missing = [t.get('id') for t in fx.get('textures') or [] if t.get('placeholder')]
    except ValueError:
        fx, missing = {}, []
    if missing or any(_smaller(t) for t in fx.get('textures') or []):
        missing = _layers_from_game_files(fx, bake, work, say)
    no_control = [t.get('id') for t in fx.get('textures') or [] if t.get('control') and t.get('placeholder')]
    if no_control:          # (2026-12-16) the shader cannot run without its control pictures: never a stand-in
        return None, ('terrain control picture(s) %s had no pixels in the capture and are not in the game files on this PC either'
                      % ', '.join(map(str, no_control)))
    for t in fx.get('textures') or []:          # what the game files could not fill either: said where the user looks
        if _smaller(t):
            real = t.get('real_dimensions') or [t['width'], t['height']]          # the pixels it really has (a filled picture is stretched to the full size)
            REDUCED.append('picture %s (%s) is %dx%d, not its full %dx%d' % (t.get('id'), t.get('from_game_files') or t.get('source_file'), real[0], real[1],
                                                                         *t['nominal_dimensions'][:2]))
            say('!! A TERRAIN PICTURE IS SMALLER THAN IN COLD WAR: %s, in the running game and in the game files on this PC (Cold War keeps its largest '
                'level in its high-resolution / streamed textures: installing those, or letting the game stream them in before the map is read, gives the full size)' % REDUCED[-1])
    # (2026-12-09) TILE HIDING: a layer with flag 0x400 (layer byte 92) is drawn by Cold War with two turned copies of its pictures, one
    # picked per 50-unit cell by the terrain's distortion picture (research\terrain_draw_shader_20261209: domain shader 35959a670f221d3e,
    # compositions 597cc559470bf334 / 2412b454d35e3f21). The composition translated for Black Ops 3 (60e23a45408923cb) does not do it:
    # such a layer repeats where Cold War's does not. Said, never silent. None of Gas Station, Miami, Nuketown has one.
    try:
        lay = (bake / 'layers.bin').read_bytes()
        hiding = [i // 128 for i in range(0, len(lay) - 127, 128) if any(lay[i:i + 128]) and int.from_bytes(lay[i + 92:i + 96], 'little') & 0x400]
    except OSError:
        hiding = []
    if hiding:
        REDUCED.append('%d of the terrain\'s layers (records %s) use Cold War\'s tile hiding (two turned copies picked by a noise): Black Ops 3 draws '
                       'them plain, so they repeat where Cold War\'s do not' % (len(hiding), ', '.join(map(str, hiding[:12]))))
        say('!! TILE HIDING IS NOT TRANSLATED: %s' % REDUCED[-1])
    res = Path(work) / ('terrain_shader_resources' + sfx)
    t1 = time.time()
    r = _script(sys.executable, SHADER_DIR / 'build_resources.py', [bake / 'fixture.json', res, '--name', name])
    if r.returncode or not (res / 'resources.json').is_file():
        return None, 'the terrain\'s textures could not be packed: %s' % _last(r)
    for ln in (r.stderr or '').splitlines():          # (2026-12-02) what the packer had to give up (pictures halved to fit): said, never only on its stderr
        if ln.startswith('!!'):
            say('   ' + ln)
            REDUCED.append(ln[3:])
    say('   time: packing the terrain\'s textures took %d s' % (time.time() - t1))
    (Path(set_dir) / 'share' / 'raw' / 'shaders_stable').mkdir(parents=True, exist_ok=True)          # the set is laid out like the game folder
    # (2026-12-10, the user: "update lift for the export ... no parallax, how it is in my Nuketown is perfect") the BAKED lift for the material
    # under the play area (terrain_lift.py), the others flat. Advanced options > Terrain lift: On (CWBO3_TERRAIN_LIFT=baked; 'depth' = the older
    # per-pixel lift, a test). A bake that cannot run leaves the ground flat, said.
    extra = []
    import os as _os
    # (2026-12-11, the user: "terrain lift default should be on") ON by default (the baked lift); Advanced options > Terrain lift: Off
    lmode = (_os.environ.get('CWBO3_TERRAIN_LIFT') or 'baked').strip().lower()
    if lmode in ('off', '0', 'no', 'none'):
        extra = ['--lift', 'off']
        say('   terrain lift: OFF (Advanced options > Terrain lift); the ground is flat')
    elif lmode in ('baked', 'on', '1'):
        if lift_play:
            from . import terrain_lift
            t2 = time.time()
            got, lwhy = terrain_lift.make(cache, lift_grid, res, lift_play, Path(work) / ('terrain_liftpage' + sfx + '.png'), Path(work) / ('lift_bake' + sfx), say)
            if got:
                extra = ['--lift', 'baked', '--lift-page', got['png'], '--lift-square', str(got['origin'][0]), str(got['origin'][1]), str(got['units'])]
                say('   time: baking the terrain lift took %d s' % (time.time() - t2))
            else:
                extra = ['--lift', 'off']
                REDUCED.append('the terrain lift was NOT baked (%s): the ground is flat' % lwhy)
                say('!! THE TERRAIN LIFT WAS NOT BAKED: %s. The ground is flat (the rest of the terrain is made).' % lwhy)
        else:
            extra = ['--lift', 'off']          # a grid away from the play area: flat (as the user's Nuketown desert)
    r = _script(sys.executable, SHADER_DIR / 'install_bo3.py', [res, '--map', name, '--bo3', set_dir, '--origin', '0', '0', '--surface', 'dirt', '--replace'] + extra)
    for ln in (r.stdout or '').splitlines():          # (2026-12-09) the ground lift: on by tessellation / as depth / off, and what is ours: said, never only captured
        if ln.startswith('terrain shader:'):
            say('   ' + ln)
    material = name + '_terrain'
    gdt = Path(set_dir) / 'source_data' / 'superterrain' / ('cw_terrain_%s.gdt' % name)
    if r.returncode or not gdt.is_file():
        return None, 'the terrain material could not be written: %s' % _last(r)
    if missing:          # (2026-11-29) also into the report's NOT EXPORTABLE YET (it was said in the log only)
        REDUCED.append('%d of the terrain\'s layer textures (texture ids %s) were not loaded in the game when it was read: those layers draw a flat stand-in; '
                       'walk the map so its ground is on screen and export the terrain again' % (len(missing), ', '.join(str(x) for x in missing[:12])))
        say('!! %d of the terrain\'s layer textures were not loaded in the game when it was read (texture ids %s): those layers draw a flat stand-in. '
            'Walk the map so its ground is on screen and export the terrain again.' % (len(missing), ', '.join(str(x) for x in missing[:12])))
    return material, None


_FETCHED = {}          # (2026-12-10) {pictures folder: ({name: file}, {name: why not})}: what this export already took from the game files
PICTURE_NAMES = 'picture_names.json'          # {picture name hash (hex): name}, kept beside the inputs in the map's cache


def _capture_names(work):
    """{picture name hash (60 bits): name} from the terrain captures under work (the capture names every bound picture, also those the game
    had not loaded; binding ids change between captures, names do not)"""
    names = {}
    for cap in Path(work).rglob('terraingfx.json'):
        try:
            d = json.loads(cap.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue

        def walk(o):
            if isinstance(o, dict):
                if o.get('resolved_name') and o.get('name_hash'):
                    names[int(str(o['name_hash']), 16) & ((1 << 60) - 1)] = o['resolved_name']
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(d)
    return names


def _smaller(t):
    """a fixture picture whose pixels are fewer than Cold War's own size (nominal_dimensions)"""
    nom = t.get('nominal_dimensions')
    real = t.get('real_dimensions') or [t.get('width') or 0, t.get('height') or 0]
    return bool(nom) and not t.get('placeholder') and real[0] * real[1] < nom[0] * nom[1]


def _layers_from_game_files(fx, bake, work, say):
    """(2026-11-29) layer textures the running game did not have loaded (flat stand-ins in the fixture) taken from Cold War's own files, the same
    offline route the models use (gamepictures.fetch). Nuketown: i_t8_micro_rock_basalt_01_n and i_t9_micro_dust_decal_r. -> ids still stand-ins"""
    import shutil
    from . import gamepictures
    names = _capture_names(work)
    try:          # (2026-12-04) inputs taken from the map's cache have no capture beside them: their own name table (written when they were kept)
        for k, v in json.loads((Path(bake) / PICTURE_NAMES).read_text(encoding='utf8')).items():
            names.setdefault(int(k, 16), v)
    except (OSError, ValueError):
        pass
    if not names:
        say('!! the terrain\'s pictures have no names here (no capture and no %s beside the inputs): the game files cannot be asked for '
            'larger copies or for the layers the game had not loaded' % PICTURE_NAMES)
    want = {}
    for t in fx.get('textures') or []:
        if t.get('placeholder') or _smaller(t):
            m = re.search(r'_ximage_([0-9a-f]+)', str(t.get('source_file') or ''))
            n = names.get(int(m.group(1), 16)) if m else None
            if not n and m:          # (2026-12-08) no name known: the reader takes the hash itself (ximage_<hex>); Gas Station's two flat stand-ins came back so
                n = 'ximage_' + m.group(1)
            if n:
                want[t['id']] = n
    left = [t.get('id') for t in fx.get('textures') or [] if t.get('placeholder') and t.get('id') not in want]
    if left:
        say('!! %d terrain layer textures the game did not have loaded have no known name (texture ids %s): they cannot be asked for in the game files' % (len(left), ', '.join(map(str, left))))
    if not want:
        return [t.get('id') for t in fx.get('textures') or [] if t.get('placeholder')]
    # (2026-12-10, Satellite: 3 grids took the same 111 pictures three times, ~2.5 min) taken once per export: a later grid uses what an earlier
    # one took (same working folder), and asks the game files only for names not asked for yet
    out = Path(work) / 'terrain_pictures_from_game_files'
    memo = _FETCHED.setdefault(str(out), ({}, {}))
    ask = sorted(set(want.values()) - set(memo[0]) - set(memo[1]))
    if ask:
        got_new, why_new, line = gamepictures.fetch(ask, out, say)
        memo[0].update(got_new)
        memo[1].update(why_new)
        if line:
            say('   terrain layers: ' + line)
    else:
        say('   terrain layers: the %d pictures this grid needs were taken from the game files for an earlier grid: used again' % len(set(want.values())))
    got, why = memo
    for t in fx.get('textures') or []:
        n = want.get(t.get('id'))
        if n and n in got:
            from PIL import Image
            with Image.open(got[n]) as im:
                size = list(im.size)
            w, h = (t.get('nominal_dimensions') or [t.get('width'), t.get('height')])[:2]
            have = t.get('real_dimensions') or ([0, 0] if t.get('placeholder') else [t.get('width'), t.get('height')])
            if size[0] * size[1] <= have[0] * have[1]:
                say('   terrain picture %s (%s): the game files have it at %dx%d, no larger than the %dx%d the game gave: kept' % (t['id'], n, size[0], size[1], have[0], have[1]))
                continue
            dst = Path(bake) / ('texture_%s.png' % t['id'])
            shutil.copyfile(got[n], dst)
            # packed at Cold War's size (the shader addresses it so); real_dimensions keeps what the pixels really are, for the report
            t.update(file=dst.name, width=w, height=h, placeholder=False, from_game_files=n, real_dimensions=size)
            say('   terrain picture %s (%s) taken from the game files at %dx%d (Cold War: %dx%d)' % (t['id'], n, size[0], size[1], w, h))
        elif n:
            say('!! terrain layer texture %s (%s) is NOT in the game files on this PC either (%s): it stays a flat stand-in' % (t['id'], n, why.get(n, 'no reason given')))
    (Path(bake) / 'fixture.json').write_text(json.dumps(fx), encoding='utf8')
    return [t.get('id') for t in fx.get('textures') or [] if t.get('placeholder')]


def run(o, package, say=print):
    """the terrain command. With --result FILE the outcome is also written as JSON {package, status, problem} (Greyhound's window reads it);
    with --install-to FOLDER the package's installer is opened on that Black Ops III folder when the package is made."""
    REDUCED.clear()
    name = re.sub(r'[^a-z0-9_]+', '_', (o.set or 'cw_terrain_' + time.strftime('%Y%m%d_%H%M%S')).lower()).strip('_') or 'cw_terrain'
    out = Path(o.out).resolve() if o.out else Path.cwd() / name
    o.set, o.out = name, str(out)
    lines = []

    def both(text):
        lines.append(str(text))
        say(text)
    code = _run(o, package, both)
    pkg = out / (name + '_bo3_package')
    made = code == 0 and pkg.is_dir()
    status, problem = '', ''
    if made:
        rep = out / name / 'terrain_report.json'
        r = json.loads(rep.read_text(encoding='utf8')) if rep.is_file() else {}
        e = r.get('height_error_units') or {}
        status = ('TIN terrain (the only method for now, an approximation): %s piece(s), %s triangles in %s patches. Height error against Cold War '
                  'in game units: worst %s (each piece: terrain_report.json). %s' % (
                      len(r.get('pieces') or []) or 1, r.get('triangles'), r.get('patches'), e.get('worst'),
                      ('Material: Cold War\'s own terrain shader with this map\'s textures (%s).' % r.get('terrain_material')) if not r.get('terrain_material_why_plain')
                      else ('THE TERRAIN\'S OWN TEXTURES WERE NOT MADE (%s): plain materials.' % r.get('terrain_material_why_plain'))))
        target = getattr(o, 'install_to', None)
        if target:
            ok, note = open_installer(pkg, target)
            both(note)
            status += ' ' + note
        else:
            status += ' No Black Ops III folder is chosen: run install.bat in the package folder (it asks where to install).'
    else:
        problem = next((ln for ln in lines if 'NOT EXPORTABLE' in ln), lines[-1] if lines else 'the terrain command made no package')
    if getattr(o, 'result', None):
        Path(o.result).parent.mkdir(parents=True, exist_ok=True)
        Path(o.result).write_text(json.dumps(dict(schema='cw-bo3-terrain-result-v1', package=str(pkg) if made else '', status=status, problem=problem), indent=1), encoding='utf8')
    return code


def _run(o, package, say=print):
    name = o.set
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    from . import world          # (2026-12-21) the Map Kit through the one door (world._mapkit), not by its folder name
    try:
        common, _gh = world._mapkit()
        mapkit = Path(common.VENDOR) / 'cw_terrain_surfaces.py'
    except world.WorldError as e:
        say('NOT EXPORTABLE YET on this install: terrain: %s' % e)
        return 2
    if not mapkit.is_file():
        say('NOT EXPORTABLE YET on this install: terrain: the Map Kit has no reader of the running game (%s)' % mapkit)
        return 2
    work = out / '_work'
    work.mkdir(parents=True, exist_ok=True)
    stem = work / 'terrain'
    saved = getattr(o, 'heights', None)
    # (2026-12-12, the user: "I DONT WANT TO KEEP BOOTING THE GAME EVERYTIME") every grid's heights are saved in the map's cache the first time
    # they are read (terrain_grids.save_heights); a later export or terrain patch of the map uses them and never needs the game for them.
    # CWBO3_TERRAIN_REREAD=1 reads the game again.
    hcache = Path(o.cache) / 'source' / 'terrain_heights' if getattr(o, 'cache', None) else None
    if not saved and hcache is not None and (hcache / 'terrain.json').is_file() and os.environ.get('CWBO3_TERRAIN_REREAD') != '1':
        n = 0
        for f in sorted(hcache.iterdir()):
            if f.name.startswith('terrain') and f.suffix in ('.json', '.npy'):
                Path(work / f.name).write_bytes(f.read_bytes())
                n += 1
        say('using the terrain heights saved in the map cache by an earlier export (%d files, every grid): the game is not read for them' % n)
        r = subprocess.CompletedProcess([], 0, '', '')
    elif saved:          # heights saved by an earlier run (its _work/terrain.json with the two .npy beside it): no game needed
        src = Path(saved)
        base = str(src)[:-len('.json')]
        ok = src.is_file() and all(Path(base + x).is_file() for x in ('_heights.npy', '_slots.npy'))
        if not ok:
            say('NOT EXPORTABLE: --heights needs a terrain .json with its _heights.npy and _slots.npy beside it: %s' % src)
            return 2
        for x in ('.json', '_heights.npy', '_slots.npy'):
            Path(str(stem) + x).write_bytes(Path(base + x).read_bytes())
        say('using the terrain heights saved earlier (%s): the game is not read' % src.name)
        r = subprocess.CompletedProcess([], 0, '', '')
    else:
        say('reading the terrain heights from the running game (read-only)...')
        r = subprocess.run([sys.executable, str(mapkit), str(stem)], capture_output=True, text=True, errors='replace')
    if r.returncode or not Path(str(stem) + '.json').is_file():
        say('NOT EXPORTABLE: the terrain could not be read from the game (is Cold War running with a map that has terrain?): ' + (r.stderr or r.stdout).strip()[-240:])
        return 2
    meta = json.loads(Path(str(stem) + '.json').read_text(encoding='utf8'))
    from . import terrain_grids          # (2026-11-30) every height grid, exact holes, collision only in the play area
    return terrain_grids.build(o, name, out, work, stem, meta, saved, mapkit, package, say)
